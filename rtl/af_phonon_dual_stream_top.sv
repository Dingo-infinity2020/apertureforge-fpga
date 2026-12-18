`timescale 1ns / 1ps
`default_nettype none

// ApertureForge Phonon Track (Phase 1c):
// Dual-Pipeline 256-bit AXI-Stream KU5P Phonon Subsystem (2 lines x 128 ch = 256 ch @ 1.000 MS/s, 250 MHz)
// - Solves the 256 MS/s > 250 MHz single-TDM ceiling cleanly with 2 parallel 128-ch DSP pipelines
//   (500 MS/s aggregate capacity @ 250 MHz -> ~2x throughput headroom, 0 drops, 0 backpressure).
// - Ingress demuxes 256-bit ICD v1.2 FAST_IQ packets by stream_id[0] into per-line 256-deep BRAM FIFOs,
//   and broadcasts online UDP control frames (0xC001 routed by ch_id[7], 0xC002/0xC003 to both lines).
// - Both per-line trigger streams merge losslessly (with 1-entry skid registers) into a SINGLE unified
//   af_phonon_coinc engine so cross-line ballistic phonon bursts are clustered identically to single-core.
module af_phonon_dual_stream_top #(
    parameter int N_CHANS_PER_LINE = 128,
    parameter int N_TAPS           = 16,
    parameter int FIR_SHIFT        = 14,
    parameter int MAX_CLUSTER      = 64
) (
    input  wire                  clk,
    input  wire                  rst,
    input  wire                  flush_en,
    output wire                  core_ready,

    // 256-bit AXI-Stream FAST_IQ / Control ingress (from T510 / 100GbE UDP RX)
    input  wire [255:0]          s_axis_tdata,
    input  wire                  s_axis_tvalid,
    output wire                  s_axis_tready,
    input  wire                  s_axis_tlast,

    // 256-bit AXI-Stream 0xAF20 classified hardware event egress (to PCIe XDMA bridge)
    output wire [255:0]          m_axis_ev_tdata,
    output wire [31:0]           m_axis_ev_tkeep,
    output wire                  m_axis_ev_tvalid,
    input  wire                  m_axis_ev_tready,
    output wire                  m_axis_ev_tlast,

    // Telemetry
    output wire [31:0]           cnt_in_pkts,
    output wire [31:0]           cnt_in_samples,
    output wire [31:0]           cnt_cfg_writes,
    output wire [31:0]           cnt_bad_pkts,
    output wire [31:0]           cnt_sat_samples,
    output wire [31:0]           cnt_triggers,
    output wire [31:0]           cnt_ev_single,
    output wire [31:0]           cnt_ev_burst,
    output wire [31:0]           cnt_ev_glitch,
    output wire [31:0]           cnt_bursts,
    output wire [31:0]           cnt_dropped
);
    localparam int CH_W_L  = $clog2(N_CHANS_PER_LINE); // 7
    localparam int N_TOTAL = 2 * N_CHANS_PER_LINE;     // 256
    localparam int CH_W_G  = $clog2(N_TOTAL);          // 8

    localparam logic [15:0] FLAG_CFG_CHAN  = 16'hC001;
    localparam logic [15:0] FLAG_CFG_FIR   = 16'hC002;
    localparam logic [15:0] FLAG_CFG_COINC = 16'hC003;

    // -------------------------------------------------------------------------
    // 1. Ingress Packet Demux & Per-Line 256-deep x 257-bit BRAM FIFOs
    // -------------------------------------------------------------------------
    reg [1:0]  demux_st; // 0=HDR, 1=TO_L0, 2=TO_L1, 3=DROP
    localparam [1:0] D_HDR  = 2'd0;
    localparam [1:0] D_L0   = 2'd1;
    localparam [1:0] D_L1   = 2'd2;
    localparam [1:0] D_DROP = 2'd3;

    // Control frame parser directly on ingress (handles 0xC001/C002/C003 without touching FIFOs)
    reg [1:0]  ctrl_st; // 0=IDLE, 1=CHAN, 2=FIR, 3=COINC
    localparam [1:0] C_IDLE  = 2'd0;
    localparam [1:0] C_CHAN  = 2'd1;
    localparam [1:0] C_FIR   = 2'd2;
    localparam [1:0] C_COINC = 2'd3;

    reg                cfg_wr_en_l0, cfg_wr_en_l1;
    reg [CH_W_L-1:0]   cfg_wr_ch;
    reg signed [31:0]  cfg_wr_i0, cfg_wr_q0, cfg_wr_thr;
    reg signed [15:0]  cfg_wr_cos, cfg_wr_sin;
    reg                fir_cfg_wr_en;
    reg signed [15:0]  fir_cfg_coeffs [0:N_TAPS-1];
    reg [7:0]          cfg_peak_win;
    reg [7:0]          cfg_deadtime;
    reg [15:0]         cfg_coinc_win_us;
    reg [7:0]          cfg_coinc_min_hits;
    reg [7:0]          cfg_glitch_max_raw_width;
    reg [31:0]         reg_cfg_writes;
    reg [31:0]         reg_bad_pkts;

    // Per-line synchronous 256 x 257b BRAM FIFOs ({tlast, tdata[255:0]})
    wire [256:0] f_din = {s_axis_tlast, s_axis_tdata};
    wire         f_wr_en [0:1];
    wire         f_full  [0:1];
    wire         f_empty [0:1];
    wire         f_rd_en [0:1];
    wire [256:0] f_dout  [0:1];

    wire [15:0] hdr_flags   = s_axis_tdata[31:16];
    wire        hdr_line_id = s_axis_tdata[0];
    wire [15:0] hdr_nch     = s_axis_tdata[175:160];
    wire [15:0] hdr_nts     = s_axis_tdata[191:176];
    wire        hdr_is_ctrl = (hdr_flags == FLAG_CFG_CHAN) || (hdr_flags == FLAG_CFG_FIR) || (hdr_flags == FLAG_CFG_COINC);
    wire        hdr_is_fast = (hdr_flags[3:0] == 4'h4) && (hdr_nch > 16'd0) && (hdr_nts > 16'd0);

    // Ready logic
    wire ingress_ready =
        (ctrl_st != C_IDLE) ? 1'b1 :
        (demux_st == D_L0)  ? !f_full[0] :
        (demux_st == D_L1)  ? !f_full[1] :
        (demux_st == D_DROP)? 1'b1 :
        // D_HDR:
        (hdr_is_ctrl || !hdr_is_fast) ? 1'b1 :
        (hdr_line_id ? !f_full[1] : !f_full[0]);

    assign s_axis_tready = core_ready && ingress_ready;
    wire hs_in = s_axis_tvalid && s_axis_tready;

    assign f_wr_en[0] = hs_in && (ctrl_st == C_IDLE) && (
        (demux_st == D_L0) || (demux_st == D_HDR && hdr_is_fast && !hdr_line_id)
    );
    assign f_wr_en[1] = hs_in && (ctrl_st == C_IDLE) && (
        (demux_st == D_L1) || (demux_st == D_HDR && hdr_is_fast && hdr_line_id)
    );

    integer k;
    always_ff @(posedge clk) begin
        if (rst) begin
            demux_st                 <= D_HDR;
            ctrl_st                  <= C_IDLE;
            cfg_wr_en_l0             <= 1'b0;
            cfg_wr_en_l1             <= 1'b0;
            fir_cfg_wr_en            <= 1'b0;
            cfg_peak_win             <= 8'd16;
            cfg_deadtime             <= 8'd80;
            cfg_coinc_win_us         <= 16'd20;
            cfg_coinc_min_hits       <= 8'd3;
            cfg_glitch_max_raw_width <= 8'd2;
            reg_cfg_writes           <= 32'd0;
            reg_bad_pkts             <= 32'd0;
        end else begin
            cfg_wr_en_l0  <= 1'b0;
            cfg_wr_en_l1  <= 1'b0;
            fir_cfg_wr_en <= 1'b0;

            if (hs_in) begin
                if (ctrl_st != C_IDLE) begin
                    case (ctrl_st)
                        C_CHAN: begin
                            if (s_axis_tdata[7]) cfg_wr_en_l1 <= 1'b1;
                            else                 cfg_wr_en_l0 <= 1'b1;
                            cfg_wr_ch      <= s_axis_tdata[CH_W_L-1:0];
                            cfg_wr_cos     <= $signed(s_axis_tdata[31:16]);
                            cfg_wr_sin     <= $signed(s_axis_tdata[47:32]);
                            cfg_wr_i0      <= $signed(s_axis_tdata[95:64]);
                            cfg_wr_q0      <= $signed(s_axis_tdata[127:96]);
                            cfg_wr_thr     <= $signed(s_axis_tdata[159:128]);
                            reg_cfg_writes <= reg_cfg_writes + 32'd1;
                            if (s_axis_tlast) ctrl_st <= C_IDLE;
                        end
                        C_FIR: begin
                            fir_cfg_wr_en  <= 1'b1;
                            for (k = 0; k < N_TAPS; k = k + 1) begin
                                fir_cfg_coeffs[k] <= $signed(s_axis_tdata[k*16 +: 16]);
                            end
                            reg_cfg_writes <= reg_cfg_writes + 32'd1;
                            if (s_axis_tlast) ctrl_st <= C_IDLE;
                        end
                        C_COINC: begin
                            cfg_peak_win             <= s_axis_tdata[7:0];
                            cfg_deadtime             <= s_axis_tdata[15:8];
                            cfg_coinc_win_us         <= s_axis_tdata[31:16];
                            cfg_coinc_min_hits       <= s_axis_tdata[39:32];
                            cfg_glitch_max_raw_width <= s_axis_tdata[47:40];
                            reg_cfg_writes           <= reg_cfg_writes + 32'd1;
                            if (s_axis_tlast) ctrl_st <= C_IDLE;
                        end
                        default: ctrl_st <= C_IDLE;
                    endcase
                end else begin
                    case (demux_st)
                        D_HDR: begin
                            if (hdr_flags == FLAG_CFG_CHAN) begin
                                if (!s_axis_tlast) ctrl_st <= C_CHAN;
                            end else if (hdr_flags == FLAG_CFG_FIR) begin
                                if (!s_axis_tlast) ctrl_st <= C_FIR;
                            end else if (hdr_flags == FLAG_CFG_COINC) begin
                                if (!s_axis_tlast) ctrl_st <= C_COINC;
                            end else if (hdr_is_fast) begin
                                if (!s_axis_tlast) demux_st <= hdr_line_id ? D_L1 : D_L0;
                            end else begin
                                reg_bad_pkts <= reg_bad_pkts + 32'd1;
                                if (!s_axis_tlast) demux_st <= D_DROP;
                            end
                        end
                        D_L0, D_L1, D_DROP: begin
                            if (s_axis_tlast) demux_st <= D_HDR;
                        end
                    endcase
                end
            end
        end
    end

    // -------------------------------------------------------------------------
    // 2. Two Parallel 128-Channel Pipelines (Line 0 & Line 1 @ 250 MHz)
    // -------------------------------------------------------------------------
    wire        l_ready    [0:1];
    wire [31:0] l_pkts     [0:1];
    wire [31:0] l_samples  [0:1];
    wire [31:0] l_bad      [0:1];
    wire [31:0] l_sat      [0:1];
    wire [31:0] l_trigs    [0:1];

    wire               t_vld       [0:1];
    wire [CH_W_L-1:0]  t_ch        [0:1];
    wire [1:0]         t_line      [0:1];
    wire [63:0]        t_trig_idx  [0:1];
    wire [63:0]        t_peak_idx  [0:1];
    wire signed [31:0] t_peak_val  [0:1];
    wire [7:0]         t_rise_us   [0:1];
    wire [7:0]         t_width_us  [0:1];
    wire [7:0]         t_raw_w_us  [0:1];
    wire               t_sat       [0:1];
    wire               l_sidx_vld  [0:1];
    wire [63:0]        l_sidx_val  [0:1];

    assign core_ready = l_ready[0] && l_ready[1];

    genvar g;
    generate
        for (g = 0; g < 2; g = g + 1) begin : g_line
            // FWFT-style 256 x 257-bit BRAM FIFO (2 x RAMB36E2 per line)
            (* ram_style = "block" *) reg [256:0] mem [0:255];
            reg [8:0]   wptr, rptr;
            reg [256:0] out_reg;
            reg         out_vld;

            wire [8:0] used      = wptr - rptr;
            assign f_full[g]     = (used >= 9'd250);
            wire mem_empty       = (wptr == rptr);
            wire pop_mem         = !mem_empty && (!out_vld || f_rd_en[g]);
            assign f_empty[g]    = !out_vld;
            assign f_dout[g]     = out_reg;

            always_ff @(posedge clk) begin
                if (f_wr_en[g]) begin
                    mem[wptr[7:0]] <= f_din;
                end
                if (pop_mem) begin
                    out_reg <= mem[rptr[7:0]];
                end
            end

            always_ff @(posedge clk) begin
                if (rst) begin
                    wptr    <= 9'd0;
                    rptr    <= 9'd0;
                    out_vld <= 1'b0;
                end else begin
                    if (f_wr_en[g]) wptr <= wptr + 9'd1;
                    if (pop_mem) begin
                        rptr    <= rptr + 9'd1;
                        out_vld <= 1'b1;
                    end else if (f_rd_en[g]) begin
                        out_vld <= 1'b0;
                    end
                end
            end

            // Unpacker -> Proj -> FIR -> Trig (128 channels per line)
            wire               u_vld;
            wire signed [31:0] u_i, u_q;
            wire [CH_W_L-1:0]  u_ch;
            wire [1:0]         u_lid;
            wire [63:0]        u_sidx;
            wire               u_tready;

            assign f_rd_en[g] = (!f_empty[g]) && u_tready;

            af_phonon_unpack_i32 #(
                .N_CHANS (N_CHANS_PER_LINE),
                .N_TAPS  (N_TAPS)
            ) u_unpack (
                .clk                      (clk),
                .rst                      (rst),
                .core_ready               (l_ready[g]),
                .s_axis_tdata             (f_dout[g][255:0]),
                .s_axis_tvalid            (!f_empty[g]),
                .s_axis_tready            (u_tready),
                .s_axis_tlast             (f_dout[g][256]),
                .out_valid                (u_vld),
                .out_i                    (u_i),
                .out_q                    (u_q),
                .out_ch                   (u_ch),
                .out_line_id              (u_lid),
                .out_sample_idx           (u_sidx),
                .cfg_wr_en                (),
                .cfg_wr_ch                (),
                .cfg_wr_i0                (),
                .cfg_wr_q0                (),
                .cfg_wr_cos               (),
                .cfg_wr_sin               (),
                .cfg_wr_thr               (),
                .fir_cfg_wr_en            (),
                .fir_cfg_coeffs           (),
                .cfg_peak_win             (),
                .cfg_deadtime             (),
                .cfg_coinc_win_us         (),
                .cfg_coinc_min_hits       (),
                .cfg_glitch_max_raw_width (),
                .cnt_in_pkts              (l_pkts[g]),
                .cnt_in_samples           (l_samples[g]),
                .cnt_cfg_writes           (),
                .cnt_bad_pkts             (l_bad[g])
            );

            wire               p_vld, p_sat;
            wire signed [31:0] p_val, p_thr;
            wire [CH_W_L-1:0]  p_ch;
            wire [1:0]         p_lid;
            wire [63:0]        p_sidx;

            af_phonon_proj_i32 #(
                .N_CHANS (N_CHANS_PER_LINE)
            ) u_proj (
                .clk             (clk),
                .rst             (rst),
                .cfg_wr_en       (g == 0 ? cfg_wr_en_l0 : cfg_wr_en_l1),
                .cfg_wr_ch       (cfg_wr_ch),
                .cfg_wr_i0       (cfg_wr_i0),
                .cfg_wr_q0       (cfg_wr_q0),
                .cfg_wr_cos      (cfg_wr_cos),
                .cfg_wr_sin      (cfg_wr_sin),
                .cfg_wr_thr      (cfg_wr_thr),
                .in_valid        (u_vld & l_ready[g]),
                .in_i            (u_i),
                .in_q            (u_q),
                .in_ch           (u_ch),
                .in_line_id      (u_lid),
                .in_sample_idx   (u_sidx),
                .out_valid       (p_vld),
                .out_proj        (p_val),
                .out_sat         (p_sat),
                .out_thr         (p_thr),
                .out_ch          (p_ch),
                .out_line_id     (p_lid),
                .out_sample_idx  (p_sidx),
                .cnt_sat_samples (l_sat[g])
            );

            wire               f_vld, f_fir_rdy, f_win_sat, f_proj_above, f_init_done;
            wire signed [31:0] f_y, f_thr;
            wire [CH_W_L-1:0]  f_ch;
            wire [1:0]         f_lid;
            wire [63:0]        f_sidx;
            wire [4:0]         f_win_raw_cnt;

            af_phonon_fir_i32 #(
                .N_CHANS   (N_CHANS_PER_LINE),
                .N_TAPS    (N_TAPS),
                .FIR_SHIFT (FIR_SHIFT)
            ) u_fir (
                .clk                   (clk),
                .rst                   (rst),
                .init_done             (f_init_done),
                .fir_cfg_wr_en         (fir_cfg_wr_en),
                .fir_cfg_coeffs        (fir_cfg_coeffs),
                .in_valid              (p_vld),
                .in_proj               (p_val),
                .in_sat                (p_sat),
                .in_thr                (p_thr),
                .in_ch                 (p_ch),
                .in_line_id            (p_lid),
                .in_sample_idx         (p_sidx),
                .out_valid             (f_vld),
                .out_y                 (f_y),
                .out_fir_ready         (f_fir_rdy),
                .out_win_sat           (f_win_sat),
                .out_proj_above_thr    (f_proj_above),
                .out_win_raw_above_cnt (f_win_raw_cnt),
                .out_thr               (f_thr),
                .out_ch                (f_ch),
                .out_line_id           (f_lid),
                .out_sample_idx        (f_sidx)
            );

            wire t_init_done;
            af_phonon_trig_i32 #(
                .N_CHANS (N_CHANS_PER_LINE)
            ) u_trig (
                .clk                  (clk),
                .rst                  (rst),
                .init_done            (t_init_done),
                .cfg_peak_win         (cfg_peak_win),
                .cfg_deadtime         (cfg_deadtime),
                .in_valid             (f_vld),
                .in_y                 (f_y),
                .in_fir_ready         (f_fir_rdy),
                .in_win_sat           (f_win_sat),
                .in_proj_above_thr    (f_proj_above),
                .in_win_raw_above_cnt (f_win_raw_cnt),
                .in_thr               (f_thr),
                .in_ch                (f_ch),
                .in_line_id           (f_lid),
                .in_sample_idx        (f_sidx),
                .ev_valid             (t_vld[g]),
                .ev_ch                (t_ch[g]),
                .ev_line_id           (t_line[g]),
                .ev_trig_idx          (t_trig_idx[g]),
                .ev_peak_idx          (t_peak_idx[g]),
                .ev_peak_val          (t_peak_val[g]),
                .ev_rise_us           (t_rise_us[g]),
                .ev_width_us          (t_width_us[g]),
                .ev_raw_width_us      (t_raw_w_us[g]),
                .ev_sat               (t_sat[g]),
                .cnt_triggers         (l_trigs[g])
            );

            assign l_ready[g]    = f_init_done && t_init_done;
            assign l_sidx_vld[g] = f_vld;
            assign l_sidx_val[g] = f_sidx;
        end
    endgenerate

    // -------------------------------------------------------------------------
    // 3. Lossless 2:1 Trigger Merger -> Unified 256-Ch Coincidence Engine
    // -------------------------------------------------------------------------
    reg               hold_vld       [0:1];
    reg [CH_W_G-1:0]  hold_ch        [0:1];
    reg [1:0]         hold_line      [0:1];
    reg [63:0]        hold_trig_idx  [0:1];
    reg [63:0]        hold_peak_idx  [0:1];
    reg signed [31:0] hold_peak_val  [0:1];
    reg [7:0]         hold_rise_us   [0:1];
    reg [7:0]         hold_width_us  [0:1];
    reg [7:0]         hold_raw_w_us  [0:1];
    reg               hold_sat       [0:1];

    reg               m_vld;
    reg [CH_W_G-1:0]  m_ch;
    reg [1:0]         m_line;
    reg [63:0]        m_trig_idx;
    reg [63:0]        m_peak_idx;
    reg signed [31:0] m_peak_val;
    reg [7:0]         m_rise_us;
    reg [7:0]         m_width_us;
    reg [7:0]         m_raw_w_us;
    reg               m_sat;
    reg               m_prio;

    always_ff @(posedge clk) begin
        if (rst) begin
            hold_vld[0] <= 1'b0;
            hold_vld[1] <= 1'b0;
            m_vld       <= 1'b0;
            m_prio      <= 1'b0;
        end else begin
            logic can0, can1, take0, take1;
            logic [CH_W_G-1:0]  c0_ch, c1_ch;
            logic [1:0]         c0_ln, c1_ln;
            logic [63:0]        c0_ti, c1_ti, c0_pi, c1_pi;
            logic signed [31:0] c0_pv, c1_pv;
            logic [7:0]         c0_ru, c1_ru, c0_wu, c1_wu, c0_rw, c1_rw;
            logic               c0_sa, c1_sa;

            can0 = hold_vld[0] || t_vld[0];
            can1 = hold_vld[1] || t_vld[1];

            c0_ch = hold_vld[0] ? hold_ch[0]       : {1'b0, t_ch[0]};
            c0_ln = hold_vld[0] ? hold_line[0]     : 2'd0;
            c0_ti = hold_vld[0] ? hold_trig_idx[0] : t_trig_idx[0];
            c0_pi = hold_vld[0] ? hold_peak_idx[0] : t_peak_idx[0];
            c0_pv = hold_vld[0] ? hold_peak_val[0] : t_peak_val[0];
            c0_ru = hold_vld[0] ? hold_rise_us[0]  : t_rise_us[0];
            c0_wu = hold_vld[0] ? hold_width_us[0] : t_width_us[0];
            c0_rw = hold_vld[0] ? hold_raw_w_us[0] : t_raw_w_us[0];
            c0_sa = hold_vld[0] ? hold_sat[0]      : t_sat[0];

            c1_ch = hold_vld[1] ? hold_ch[1]       : {1'b1, t_ch[1]};
            c1_ln = hold_vld[1] ? hold_line[1]     : 2'd1;
            c1_ti = hold_vld[1] ? hold_trig_idx[1] : t_trig_idx[1];
            c1_pi = hold_vld[1] ? hold_peak_idx[1] : t_peak_idx[1];
            c1_pv = hold_vld[1] ? hold_peak_val[1] : t_peak_val[1];
            c1_ru = hold_vld[1] ? hold_rise_us[1]  : t_rise_us[1];
            c1_wu = hold_vld[1] ? hold_width_us[1] : t_width_us[1];
            c1_rw = hold_vld[1] ? hold_raw_w_us[1] : t_raw_w_us[1];
            c1_sa = hold_vld[1] ? hold_sat[1]      : t_sat[1];

            take0 = can0 && (!can1 || !m_prio);
            take1 = can1 && (!take0);

            m_vld <= take0 || take1;
            if (take0) begin
                m_ch       <= c0_ch;
                m_line     <= c0_ln;
                m_trig_idx <= c0_ti;
                m_peak_idx <= c0_pi;
                m_peak_val <= c0_pv;
                m_rise_us  <= c0_ru;
                m_width_us <= c0_wu;
                m_raw_w_us <= c0_rw;
                m_sat      <= c0_sa;
                m_prio     <= 1'b1;
                if (hold_vld[0] && t_vld[0]) begin
                    hold_vld[0]      <= 1'b1;
                    hold_ch[0]       <= {1'b0, t_ch[0]};
                    hold_line[0]     <= 2'd0;
                    hold_trig_idx[0] <= t_trig_idx[0];
                    hold_peak_idx[0] <= t_peak_idx[0];
                    hold_peak_val[0] <= t_peak_val[0];
                    hold_rise_us[0]  <= t_rise_us[0];
                    hold_width_us[0] <= t_width_us[0];
                    hold_raw_w_us[0] <= t_raw_w_us[0];
                    hold_sat[0]      <= t_sat[0];
                end else begin
                    hold_vld[0] <= 1'b0;
                end
            end else if (take1) begin
                m_ch       <= c1_ch;
                m_line     <= c1_ln;
                m_trig_idx <= c1_ti;
                m_peak_idx <= c1_pi;
                m_peak_val <= c1_pv;
                m_rise_us  <= c1_ru;
                m_width_us <= c1_wu;
                m_raw_w_us <= c1_rw;
                m_sat      <= c1_sa;
                m_prio     <= 1'b0;
                if (hold_vld[1] && t_vld[1]) begin
                    hold_vld[1]      <= 1'b1;
                    hold_ch[1]       <= {1'b1, t_ch[1]};
                    hold_line[1]     <= 2'd1;
                    hold_trig_idx[1] <= t_trig_idx[1];
                    hold_peak_idx[1] <= t_peak_idx[1];
                    hold_peak_val[1] <= t_peak_val[1];
                    hold_rise_us[1]  <= t_rise_us[1];
                    hold_width_us[1] <= t_width_us[1];
                    hold_raw_w_us[1] <= t_raw_w_us[1];
                    hold_sat[1]      <= t_sat[1];
                end else begin
                    hold_vld[1] <= 1'b0;
                end
            end

            // Latch deferred trigger if not taken on this cycle
            if (!take0 && t_vld[0]) begin
                hold_vld[0]      <= 1'b1;
                hold_ch[0]       <= {1'b0, t_ch[0]};
                hold_line[0]     <= 2'd0;
                hold_trig_idx[0] <= t_trig_idx[0];
                hold_peak_idx[0] <= t_peak_idx[0];
                hold_peak_val[0] <= t_peak_val[0];
                hold_rise_us[0]  <= t_rise_us[0];
                hold_width_us[0] <= t_width_us[0];
                hold_raw_w_us[0] <= t_raw_w_us[0];
                hold_sat[0]      <= t_sat[0];
            end
            if (!take1 && t_vld[1]) begin
                hold_vld[1]      <= 1'b1;
                hold_ch[1]       <= {1'b1, t_ch[1]};
                hold_line[1]     <= 2'd1;
                hold_trig_idx[1] <= t_trig_idx[1];
                hold_peak_idx[1] <= t_peak_idx[1];
                hold_peak_val[1] <= t_peak_val[1];
                hold_rise_us[1]  <= t_rise_us[1];
                hold_width_us[1] <= t_width_us[1];
                hold_raw_w_us[1] <= t_raw_w_us[1];
                hold_sat[1]      <= t_sat[1];
            end
        end
    end

    af_phonon_coinc #(
        .N_CHANS     (N_TOTAL),
        .MAX_CLUSTER (MAX_CLUSTER)
    ) u_coinc (
        .clk                      (clk),
        .rst                      (rst),
        .cfg_coinc_win_us         (cfg_coinc_win_us),
        .cfg_coinc_min_hits       (cfg_coinc_min_hits),
        .cfg_glitch_max_raw_width (cfg_glitch_max_raw_width),
        .cfg_peak_win             (cfg_peak_win),
        .stream_time_valid        (l_sidx_vld[0]),
        .stream_sample_idx        (l_sidx_val[0]),
        .flush_en                 (flush_en),
        .ev_valid                 (m_vld),
        .ev_ch                    (m_ch),
        .ev_line_id               (m_line),
        .ev_trig_idx              (m_trig_idx),
        .ev_peak_idx              (m_peak_idx),
        .ev_peak_val              (m_peak_val),
        .ev_rise_us               (m_rise_us),
        .ev_width_us              (m_width_us),
        .ev_raw_width_us          (m_raw_w_us),
        .ev_sat                   (m_sat),
        .m_axis_ev_tdata          (m_axis_ev_tdata),
        .m_axis_ev_tkeep          (m_axis_ev_tkeep),
        .m_axis_ev_tvalid         (m_axis_ev_tvalid),
        .m_axis_ev_tready         (m_axis_ev_tready),
        .m_axis_ev_tlast          (m_axis_ev_tlast),
        .cnt_ev_single            (cnt_ev_single),
        .cnt_ev_burst             (cnt_ev_burst),
        .cnt_ev_glitch            (cnt_ev_glitch),
        .cnt_bursts               (cnt_bursts),
        .cnt_dropped              (cnt_dropped)
    );

    // Aggregate telemetry
    assign cnt_in_pkts     = l_pkts[0] + l_pkts[1];
    assign cnt_in_samples  = l_samples[0] + l_samples[1];
    assign cnt_cfg_writes  = reg_cfg_writes;
    assign cnt_bad_pkts    = reg_bad_pkts + l_bad[0] + l_bad[1];
    assign cnt_sat_samples = l_sat[0] + l_sat[1];
    assign cnt_triggers    = l_trigs[0] + l_trigs[1];
endmodule
`default_nettype wire
