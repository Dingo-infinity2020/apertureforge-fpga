`timescale 1ns / 1ps
`default_nettype none

// ApertureForge Phonon Track (Phase 3 P2+P3):
// Dual-Pipeline 256-bit AXI-Stream KU5P Phonon Subsystem (2 lines x 128 ch = 256 ch @ 1.000 MS/s, 250 MHz)
// - Two parallel 128-ch DSP pipelines (500 MS/s aggregate capacity @ 250 MHz -> ~2x throughput headroom).
// - Ingress strictly validates control frames (0xC001/C002/C003/C004) and demuxes valid FAST_IQ packets
//   by stream_id[0] into per-line 256-deep BRAM FIFOs; each line's af_phonon_unpack_i32 enforces atomic
//   beat-count, seq/dup/ooo/epoch continuity, and propagates in_discont to invalidate FIR & Trig across gaps.
// - Per-line 256-deep BRAM trigger FIFOs + time-ordered 2:1 merger (ordered by trig_idx, gated by dual-line
//   watermark min(wm_l0, wm_l1)) feed a unified MAX_CLUSTER=256 af_phonon_coinc engine.
module af_phonon_dual_stream_top #(
    parameter int N_CHANS_PER_LINE = 128,
    parameter int N_TAPS           = 16,
    parameter int FIR_SHIFT        = 14,
    parameter int MAX_CLUSTER      = 256
) (
    input  wire                  clk,
    input  wire                  rst,
    input  wire                  flush_en,
    input  wire                  npu_en       = 1'b0,
    input  wire                  ring_snap_en = 1'b0,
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

    // Optional 256-bit AXI-Stream 0xAF30 Triggered Ring Snapshot egress (Task 1)
    output wire [255:0]          m_axis_snap_tdata,
    output wire [31:0]           m_axis_snap_tkeep,
    output wire                  m_axis_snap_tvalid,
    input  wire                  m_axis_snap_tready = 1'b1,
    output wire                  m_axis_snap_tlast,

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
    output wire [31:0]           cnt_dropped,
    output wire [31:0]           cnt_seq_gaps,
    output wire [31:0]           cnt_dup_pkts,
    output wire [31:0]           cnt_ooo_pkts,
    output wire [31:0]           cnt_epoch_switches,
    output wire [31:0]           cnt_overload,
    output wire [31:0]           cnt_snaps_emitted,
    output wire [31:0]           cnt_snaps_merged,
    output wire [31:0]           cnt_snaps_ovf_drop,
    output wire [31:0]           cnt_snaps_late_drop,
    output wire [31:0]           cnt_snaps_bp_abort,
    output wire [31:0]           cnt_npu_inferences,
    output wire [31:0]           cnt_npu_weight_updates
);
    localparam int CH_W_L  = $clog2(N_CHANS_PER_LINE); // 7
    localparam int N_TOTAL = 2 * N_CHANS_PER_LINE;     // 256
    localparam int CH_W_G  = $clog2(N_TOTAL);          // 8

    localparam logic [15:0] FLAG_CFG_CHAN  = 16'hC001;
    localparam logic [15:0] FLAG_CFG_FIR   = 16'hC002;
    localparam logic [15:0] FLAG_CFG_COINC = 16'hC003;
    localparam logic [15:0] FLAG_CFG_FLUSH = 16'hC004;
    localparam logic [15:0] FLAG_CFG_NPU_W = 16'hC010;

    // -------------------------------------------------------------------------
    // 1. Ingress Packet Demux & Per-Line 256-deep x 257-bit BRAM FIFOs
    // -------------------------------------------------------------------------
    reg [1:0]  demux_st; // 0=HDR, 1=TO_L0, 2=TO_L1, 3=DROP
    localparam [1:0] D_HDR  = 2'd0;
    localparam [1:0] D_L0   = 2'd1;
    localparam [1:0] D_L1   = 2'd2;
    localparam [1:0] D_DROP = 2'd3;

    // Control frame parser directly on ingress (handles 0xC001/C002/C003/C004/C010 without touching FIFOs)
    reg [2:0]  ctrl_st;
    localparam [2:0] C_IDLE  = 3'd0;
    localparam [2:0] C_CHAN  = 3'd1;
    localparam [2:0] C_FIR   = 3'd2;
    localparam [2:0] C_COINC = 3'd3;
    localparam [2:0] C_FLUSH = 3'd4;
    localparam [2:0] C_DROP  = 3'd5;
    localparam [2:0] C_NPU_W = 3'd6;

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
    reg                cfg_flush_latched;
    reg [31:0]         reg_cfg_writes;
    reg [31:0]         reg_bad_pkts;

    // Per-line synchronous 256 x 257b BRAM FIFOs ({tlast, tdata[255:0]})
    wire [256:0] f_din = {s_axis_tlast, s_axis_tdata};
    wire         f_wr_en [0:1];
    wire         f_full  [0:1];
    wire         f_empty [0:1];
    wire         f_rd_en [0:1];
    wire [256:0] f_dout  [0:1];

    wire [15:0] hdr_stream_id  = s_axis_tdata[15:0];
    wire [15:0] hdr_flags      = s_axis_tdata[31:16];
    wire        hdr_line_id    = s_axis_tdata[0];
    wire [15:0] hdr_chan_off   = s_axis_tdata[159:144];
    wire [15:0] hdr_nch        = s_axis_tdata[175:160];
    wire [15:0] hdr_nts        = s_axis_tdata[191:176];
    wire [15:0] hdr_sample_fmt = s_axis_tdata[207:192];

    wire hdr_is_npu_w = (s_axis_tdata[15:0] == FLAG_CFG_NPU_W) || (hdr_flags == FLAG_CFG_NPU_W);
    wire hdr_is_ctrl = (hdr_flags == FLAG_CFG_CHAN) || (hdr_flags == FLAG_CFG_FIR) ||
                       (hdr_flags == FLAG_CFG_COINC) || (hdr_flags == FLAG_CFG_FLUSH) || hdr_is_npu_w;
    wire hdr_is_fast =
        (hdr_flags[3:0] == 4'h4) &&
        ((hdr_flags & ~16'h0504) == 16'd0) &&
        (hdr_sample_fmt == 16'd2) &&
        (hdr_stream_id[15:1] == 15'd0) &&
        (hdr_nch >= 16'd1) && (hdr_nch <= 16'(N_CHANS_PER_LINE)) &&
        (hdr_nts >= 16'd1) && (hdr_nts <= 16'd16) &&
        (({1'b0, hdr_chan_off} + {1'b0, hdr_nch}) <= 17'(N_TOTAL)) &&
        !s_axis_tlast;

    // Ready logic
    wire ingress_ready =
        (ctrl_st != C_IDLE) ? 1'b1 :
        (demux_st == D_L0)  ? !f_full[0] :
        (demux_st == D_L1)  ? !f_full[1] :
        (demux_st == D_DROP)? 1'b1 :
        // D_HDR: decouple s_axis_tready from s_axis_tdata/tlast to break BRAM->LUT->BRAM loop
        (!f_full[0] && !f_full[1]);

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
            cfg_flush_latched        <= 1'b0;
            reg_cfg_writes           <= 32'd0;
            reg_bad_pkts             <= 32'd0;
        end else begin
            cfg_wr_en_l0  <= 1'b0;
            cfg_wr_en_l1  <= 1'b0;
            fir_cfg_wr_en <= 1'b0;

            if (hs_in) begin
                // Any new data packet clears latched 0xC004 flush
                if (ctrl_st == C_IDLE && demux_st == D_HDR && hdr_is_fast) begin
                    cfg_flush_latched <= 1'b0;
                end

                if (ctrl_st != C_IDLE) begin
                    case (ctrl_st)
                        C_CHAN: begin
                            if (s_axis_tdata[15:0] == 16'hFFFF) begin
                                // Padding entry: no-op
                            end else if (s_axis_tdata[15:0] < 16'(N_TOTAL)) begin
                                if (s_axis_tdata[CH_W_L]) cfg_wr_en_l1 <= 1'b1;
                                else                      cfg_wr_en_l0 <= 1'b1;
                                cfg_wr_ch      <= s_axis_tdata[CH_W_L-1:0];
                                cfg_wr_cos     <= $signed(s_axis_tdata[31:16]);
                                cfg_wr_sin     <= $signed(s_axis_tdata[47:32]);
                                cfg_wr_i0      <= $signed(s_axis_tdata[95:64]);
                                cfg_wr_q0      <= $signed(s_axis_tdata[127:96]);
                                cfg_wr_thr     <= $signed(s_axis_tdata[159:128]);
                                reg_cfg_writes <= reg_cfg_writes + 32'd1;
                            end else begin
                                reg_bad_pkts <= reg_bad_pkts + 32'd1;
                            end
                            if (s_axis_tlast) ctrl_st <= C_IDLE;
                        end
                        C_FIR: begin
                            if (s_axis_tlast) begin
                                fir_cfg_wr_en  <= 1'b1;
                                for (k = 0; k < N_TAPS; k = k + 1) begin
                                    fir_cfg_coeffs[k] <= $signed(s_axis_tdata[k*16 +: 16]);
                                end
                                reg_cfg_writes <= reg_cfg_writes + 32'd1;
                                ctrl_st        <= C_IDLE;
                            end else begin
                                reg_bad_pkts <= reg_bad_pkts + 32'd1;
                                ctrl_st      <= C_DROP;
                            end
                        end
                        C_COINC: begin
                            if (s_axis_tlast) begin
                                cfg_peak_win             <= s_axis_tdata[7:0];
                                cfg_deadtime             <= s_axis_tdata[15:8];
                                cfg_coinc_win_us         <= s_axis_tdata[31:16];
                                cfg_coinc_min_hits       <= s_axis_tdata[39:32];
                                cfg_glitch_max_raw_width <= s_axis_tdata[47:40];
                                reg_cfg_writes           <= reg_cfg_writes + 32'd1;
                                ctrl_st                  <= C_IDLE;
                            end else begin
                                reg_bad_pkts <= reg_bad_pkts + 32'd1;
                                ctrl_st      <= C_DROP;
                            end
                        end
                        C_FLUSH: begin
                            if (s_axis_tlast) begin
                                cfg_flush_latched <= 1'b1;
                                reg_cfg_writes    <= reg_cfg_writes + 32'd1;
                                ctrl_st           <= C_IDLE;
                            end else begin
                                reg_bad_pkts <= reg_bad_pkts + 32'd1;
                                ctrl_st      <= C_DROP;
                            end
                        end
                        C_NPU_W: begin
                            if (s_axis_tlast) begin
                                reg_cfg_writes <= reg_cfg_writes + 32'd1;
                                ctrl_st        <= C_IDLE;
                            end
                        end
                        C_DROP: begin
                            if (s_axis_tlast) ctrl_st <= C_IDLE;
                        end
                        default: ctrl_st <= C_IDLE;
                    endcase
                end else begin
                    case (demux_st)
                        D_HDR: begin
                            if (hdr_is_npu_w) begin
                                if (s_axis_tlast) reg_bad_pkts <= reg_bad_pkts + 32'd1;
                                else              ctrl_st      <= C_NPU_W;
                            end else if (hdr_flags == FLAG_CFG_CHAN) begin
                                if (s_axis_tlast) reg_bad_pkts <= reg_bad_pkts + 32'd1;
                                else              ctrl_st      <= C_CHAN;
                            end else if (hdr_flags == FLAG_CFG_FIR) begin
                                if (s_axis_tlast) reg_bad_pkts <= reg_bad_pkts + 32'd1;
                                else              ctrl_st      <= C_FIR;
                            end else if (hdr_flags == FLAG_CFG_COINC) begin
                                if (s_axis_tlast) reg_bad_pkts <= reg_bad_pkts + 32'd1;
                                else              ctrl_st      <= C_COINC;
                            end else if (hdr_flags == FLAG_CFG_FLUSH) begin
                                if (s_axis_tlast) begin
                                    cfg_flush_latched <= 1'b1;
                                    reg_cfg_writes    <= reg_cfg_writes + 32'd1;
                                end else begin
                                    ctrl_st <= C_FLUSH;
                                end
                            end else if (hdr_is_fast) begin
                                demux_st <= hdr_line_id ? D_L1 : D_L0;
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
    wire [31:0] l_gaps     [0:1];
    wire [31:0] l_dups     [0:1];
    wire [31:0] l_ooos     [0:1];
    wire [31:0] l_epochs   [0:1];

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
    wire               l_u_vld     [0:1];
    wire               l_u_tready  [0:1];

    assign core_ready = l_ready[0] && l_ready[1];

    genvar g;
    generate
        for (g = 0; g < 2; g = g + 1) begin : g_line
            // FWFT-style 256 x 257-bit BRAM FIFO + decoupled FF output stage (isolates BRAM Tcko from u_unpack)
            (* ram_style = "block" *) reg [256:0] mem [0:255];
            reg [8:0]   wptr, rptr;
            reg [256:0] out_reg;
            reg         out_vld;
            (* dont_touch = "true" *) reg [256:0] pipe_reg;
            reg         pipe_vld;

            wire [8:0] used      = wptr - rptr;
            assign f_full[g]     = (used >= 9'd250);
            wire mem_empty       = (wptr == rptr);
            wire pipe_take       = out_vld && (!pipe_vld || f_rd_en[g]);
            wire pop_mem         = !mem_empty && (!out_vld || pipe_take);
            assign f_empty[g]    = !pipe_vld;
            assign f_dout[g]     = pipe_reg;

            always_ff @(posedge clk) begin
                if (f_wr_en[g]) begin
                    mem[wptr[7:0]] <= f_din;
                end
                if (pop_mem) begin
                    out_reg <= mem[rptr[7:0]];
                end
                if (pipe_take) begin
                    pipe_reg <= out_reg;
                end
            end

            always_ff @(posedge clk) begin
                if (rst) begin
                    wptr     <= 9'd0;
                    rptr     <= 9'd0;
                    out_vld  <= 1'b0;
                    pipe_vld <= 1'b0;
                end else begin
                    if (f_wr_en[g]) wptr <= wptr + 9'd1;
                    if (pop_mem) begin
                        rptr    <= rptr + 9'd1;
                        out_vld <= 1'b1;
                    end else if (pipe_take) begin
                        out_vld <= 1'b0;
                    end
                    if (pipe_take) begin
                        pipe_vld <= 1'b1;
                    end else if (f_rd_en[g]) begin
                        pipe_vld <= 1'b0;
                    end
                end
            end

            // Unpacker -> Proj -> FIR -> Trig (128 channels per line)
            wire               u_vld;
            wire signed [31:0] u_i, u_q;
            wire [CH_W_L-1:0]  u_ch;
            wire [1:0]         u_lid;
            wire [63:0]        u_sidx;
            wire               u_discont;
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
                .out_discont              (u_discont),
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
                .cfg_flush_pulse          (),
                .cnt_in_pkts              (l_pkts[g]),
                .cnt_in_samples           (l_samples[g]),
                .cnt_cfg_writes           (),
                .cnt_bad_pkts             (l_bad[g]),
                .cnt_seq_gaps             (l_gaps[g]),
                .cnt_dup_pkts             (l_dups[g]),
                .cnt_ooo_pkts             (l_ooos[g]),
                .cnt_epoch_switches       (l_epochs[g]),
                .first_seq                (),
                .last_seq                 (),
                .first_sidx               (),
                .last_sidx                ()
            );

            // 5-stage delay matching af_phonon_proj_i32 latency
            reg [4:0] discont_sr;
            always_ff @(posedge clk) begin
                if (rst) discont_sr <= 5'd0;
                else     discont_sr <= {discont_sr[3:0], u_discont};
            end
            wire p_discont = discont_sr[4];

            wire               p_vld, p_sat;
            wire signed [31:0] p_val, p_rad, p_thr;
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
                .out_rad         (p_rad),
                .out_sat         (p_sat),
                .out_thr         (p_thr),
                .out_ch          (p_ch),
                .out_line_id     (p_lid),
                .out_sample_idx  (p_sidx),
                .cnt_sat_samples (l_sat[g])
            );

            wire               f_vld, f_fir_rdy, f_win_sat, f_proj_above, f_init_done, f_discont;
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
                .in_discont            (p_discont),
                .out_valid             (f_vld),
                .out_y                 (f_y),
                .out_fir_ready         (f_fir_rdy),
                .out_win_sat           (f_win_sat),
                .out_proj_above_thr    (f_proj_above),
                .out_win_raw_above_cnt (f_win_raw_cnt),
                .out_thr               (f_thr),
                .out_ch                (f_ch),
                .out_line_id           (f_lid),
                .out_sample_idx        (f_sidx),
                .out_discont           (f_discont)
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
                .in_discont           (f_discont),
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
            assign l_u_vld[g]    = u_vld;
            assign l_u_tready[g] = u_tready;
        end
    endgenerate

    // -------------------------------------------------------------------------
    // 3. Per-Line 256-Deep Trigger FIFOs & Time-Ordered 2:1 Merger
    // -------------------------------------------------------------------------
    localparam int EV_W = 1 + 8 + 8 + 8 + 32 + 64 + 64 + 2 + CH_W_G; // 195 bits

    wire [EV_W-1:0] tf_din   [0:1];
    wire            tf_empty [0:1];
    wire [EV_W-1:0] tf_dout  [0:1];
    wire            tf_pop   [0:1];
    reg  [31:0]     tf_drops [0:1];

    assign tf_din[0] = {
        t_sat[0], t_raw_w_us[0], t_width_us[0], t_rise_us[0],
        t_peak_val[0], t_peak_idx[0], t_trig_idx[0], 2'd0, {1'b0, t_ch[0]}
    };
    assign tf_din[1] = {
        t_sat[1], t_raw_w_us[1], t_width_us[1], t_rise_us[1],
        t_peak_val[1], t_peak_idx[1], t_trig_idx[1], 2'd1, {1'b1, t_ch[1]}
    };

    wire [1:0] tf_all_empty;
    generate
        for (g = 0; g < 2; g = g + 1) begin : g_tfifo
            (* ram_style = "block" *) reg [EV_W-1:0] tf_mem [0:255];
            reg [8:0]      tf_wptr, tf_rptr;
            reg [EV_W-1:0] tf_ram_q;
            reg            tf_ram_vld;
            reg [EV_W-1:0] tf_head_reg;
            reg            tf_head_vld;

            wire [8:0] tf_used      = tf_wptr - tf_rptr;
            wire       tf_full      = (tf_used >= 9'd254);
            wire       tf_mem_empty = (tf_wptr == tf_rptr);
            // Decouple BRAM read enable from 64-bit merger comparator (tf_pop) for 250 MHz timing closure
            wire       tf_load_head = tf_ram_vld && !tf_head_vld;
            wire       tf_pop_mem   = !tf_mem_empty && (!tf_ram_vld || tf_load_head);
            wire       tf_push_mem  = t_vld[g] && !tf_full;

            assign tf_empty[g]     = !tf_head_vld;
            assign tf_all_empty[g] = tf_mem_empty && !tf_ram_vld && !tf_head_vld;
            assign tf_dout[g]      = tf_head_reg;

            always_ff @(posedge clk) begin
                if (tf_push_mem) tf_mem[tf_wptr[7:0]] <= tf_din[g];
                if (tf_pop_mem)  tf_ram_q             <= tf_mem[tf_rptr[7:0]];
            end

            always_ff @(posedge clk) begin
                if (rst) begin
                    tf_wptr     <= 9'd0;
                    tf_rptr     <= 9'd0;
                    tf_ram_vld  <= 1'b0;
                    tf_head_vld <= 1'b0;
                    tf_head_reg <= '0;
                    tf_drops[g] <= 32'd0;
                end else begin
                    if (t_vld[g]) begin
                        if (!tf_full) tf_wptr     <= tf_wptr + 9'd1;
                        else          tf_drops[g] <= tf_drops[g] + 32'd1;
                    end
                    if (tf_pop_mem) begin
                        tf_rptr    <= tf_rptr + 9'd1;
                        tf_ram_vld <= 1'b1;
                    end else if (tf_load_head) begin
                        tf_ram_vld <= 1'b0;
                    end
                    if (tf_load_head) begin
                        tf_head_reg <= tf_ram_q;
                        tf_head_vld <= 1'b1;
                    end else if (tf_pop[g]) begin
                        tf_head_vld <= 1'b0;
                    end
                end
            end
        end
    endgenerate

    // Dual-line watermark tracking
    reg        seen_l [0:1];
    reg [63:0] wm_l   [0:1];
    always_ff @(posedge clk) begin
        if (rst) begin
            seen_l[0] <= 1'b0;
            seen_l[1] <= 1'b0;
            wm_l[0]   <= 64'd0;
            wm_l[1]   <= 64'd0;
        end else begin
            if (l_sidx_vld[0]) begin
                seen_l[0] <= 1'b1;
                if (!seen_l[0] || l_sidx_val[0] > wm_l[0]) wm_l[0] <= l_sidx_val[0];
            end
            if (l_sidx_vld[1]) begin
                seen_l[1] <= 1'b1;
                if (!seen_l[1] || l_sidx_val[1] > wm_l[1]) wm_l[1] <= l_sidx_val[1];
            end
        end
    end

    wire flush_eff = flush_en || cfg_flush_latched;

    // Wait for both line ingress FIFOs + unpackers + Proj/FIR/Trig pipelines (14 cyc) to drain before flush
    wire pipes_active = !f_empty[0] || !f_empty[1] || !l_u_tready[0] || !l_u_tready[1] ||
                        l_u_vld[0] || l_u_vld[1] || l_sidx_vld[0] || l_sidx_vld[1] ||
                        t_vld[0] || t_vld[1];
    reg [4:0] flush_drain_cnt;
    always_ff @(posedge clk) begin
        if (rst || !flush_eff || pipes_active) begin
            flush_drain_cnt <= 5'd0;
        end else if (flush_drain_cnt < 5'd24) begin
            flush_drain_cnt <= flush_drain_cnt + 5'd1;
        end
    end
    wire flush_pipes_drained = flush_eff && (flush_drain_cnt == 5'd24);

    wire [63:0] head0_tidx = tf_dout[0][CH_W_G+2 +: 64];
    wire [63:0] head1_tidx = tf_dout[1][CH_W_G+2 +: 64];
    wire [63:0] order_margin = {56'd0, cfg_peak_win} + 64'd4;

    wire can0  = !tf_empty[0];
    wire can1  = !tf_empty[1];
    wire safe0 = !seen_l[1] || flush_pipes_drained || (wm_l[1] > (head0_tidx + order_margin));
    wire safe1 = !seen_l[0] || flush_pipes_drained || (wm_l[0] > (head1_tidx + order_margin));

    wire npu_req_ready;
    reg  npu_hold_v;
    reg  [EV_W-1:0] npu_hold_ev;

    wire can_issue = npu_req_ready && !npu_hold_v;
    wire take0 = can_issue && ((can0 && can1) ? (head0_tidx <= head1_tidx) : (can0 && safe0));
    wire take1 = can_issue && ((can0 && can1) ? (head1_tidx <  head0_tidx) : (can1 && safe1));

    assign tf_pop[0] = take0;
    assign tf_pop[1] = take1;

    wire            npu_res_valid;
    wire [1:0]      npu_res_class;
    wire [2:0]      npu_res_conf;
    wire [15:0]     npu_res_amp;

    // 0xC010 NPU weight stream tap
    wire npu_w_tvalid = hs_in && ((ctrl_st == C_NPU_W) || (ctrl_st == C_IDLE && demux_st == D_HDR && hdr_is_npu_w));
    wire [255:0] npu_w_tdata = (ctrl_st == C_IDLE && demux_st == D_HDR && hdr_flags == FLAG_CFG_NPU_W && s_axis_tdata[15:0] != FLAG_CFG_NPU_W) ?
                               {s_axis_tdata[255:16], 16'hC010} : s_axis_tdata;

    wire [EV_W-1:0] take_ev      = take0 ? tf_dout[0] : tf_dout[1];
    wire [CH_W_G-1:0] take_ch    = take_ev[0 +: CH_W_G];
    wire [63:0] take_trig_idx    = take_ev[CH_W_G+2 +: 64];
    wire [5:0]  take_start_lo    = take_trig_idx[5:0] - 6'd16;

    always_ff @(posedge clk) begin
        if (rst) begin
            npu_hold_v  <= 1'b0;
            npu_hold_ev <= '0;
        end else begin
            if (take0 || take1) begin
                npu_hold_v  <= 1'b1;
                npu_hold_ev <= take_ev;
            end else if (npu_res_valid) begin
                npu_hold_v <= 1'b0;
            end
        end
    end

    af_phonon_npu_l1 #(
        .N_CHANS (N_TOTAL)
    ) u_npu_l1 (
        .clk                (clk),
        .rst                (rst),
        .npu_en             (npu_en),
        .w_axis_tvalid      (npu_w_tvalid),
        .w_axis_tdata       (npu_w_tdata),
        .w_axis_tlast       (s_axis_tlast),
        .s0_valid           (g_line[0].p_vld),
        .s0_ch              (g_line[0].p_ch),
        .s0_sidx_lo         (g_line[0].p_sidx[5:0]),
        .s0_proj            (g_line[0].p_val),
        .s0_rad             (g_line[0].p_rad),
        .s1_valid           (g_line[1].p_vld),
        .s1_ch              (g_line[1].p_ch),
        .s1_sidx_lo         (g_line[1].p_sidx[5:0]),
        .s1_proj            (g_line[1].p_val),
        .s1_rad             (g_line[1].p_rad),
        .req_valid          (take0 || take1),
        .req_ready          (npu_req_ready),
        .req_ch             (take_ch),
        .req_start_lo       (take_start_lo),
        .res_valid          (npu_res_valid),
        .res_class          (npu_res_class),
        .res_conf           (npu_res_conf),
        .res_amp            (npu_res_amp),
        .res_logit0         (),
        .res_logit1         (),
        .res_logit2         (),
        .res_logit3         (),
        .res_cycles         (),
        .weights_loaded     (),
        .cnt_inferences     (cnt_npu_inferences),
        .cnt_weight_updates (cnt_npu_weight_updates)
    );

    wire [CH_W_G-1:0]  m_ch       = npu_hold_ev[0 +: CH_W_G];
    wire [1:0]         m_line     = npu_hold_ev[CH_W_G +: 2];
    wire [63:0]        m_trig_idx = npu_hold_ev[CH_W_G+2 +: 64];
    wire [63:0]        m_peak_idx = npu_hold_ev[CH_W_G+66 +: 64];
    wire signed [31:0] m_peak_val = $signed(npu_hold_ev[CH_W_G+130 +: 32]);
    wire [7:0]         m_rise_us  = npu_hold_ev[CH_W_G+162 +: 8];
    wire [7:0]         m_width_us = npu_hold_ev[CH_W_G+170 +: 8];
    wire [7:0]         m_raw_w_us = npu_hold_ev[CH_W_G+178 +: 8];
    wire               m_sat      = npu_hold_ev[CH_W_G+186];

    // Unified dual-line watermark for coincidence timeout: min(wm_l0, wm_l1) when both active
    wire        coinc_wm_vld = seen_l[0] || seen_l[1];
    wire [63:0] coinc_wm_val =
        (seen_l[0] && seen_l[1]) ? ((wm_l[0] <= wm_l[1]) ? wm_l[0] : wm_l[1]) :
        seen_l[0]                ? wm_l[0] : wm_l[1];

    // Only assert flush to coinc once pipelines, per-line trigger FIFOs, and NPU stage are all empty
    wire coinc_flush_en = flush_pipes_drained && tf_all_empty[0] && tf_all_empty[1] && !npu_hold_v;

    wire [31:0] coinc_dropped;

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
        .stream_time_valid        (coinc_wm_vld),
        .stream_sample_idx        (coinc_wm_val),
        .flush_en                 (coinc_flush_en),
        .ev_valid                 (npu_res_valid),
        .ev_ch                    (m_ch),
        .ev_line_id               (m_line),
        .ev_trig_idx              (m_trig_idx),
        .ev_peak_idx              (m_peak_idx),
        .ev_peak_val              (m_peak_val),
        .ev_rise_us               (m_rise_us),
        .ev_width_us              (m_width_us),
        .ev_raw_width_us          (m_raw_w_us),
        .ev_sat                   (m_sat),
        .ev_npu_class             (npu_res_class),
        .ev_npu_conf              (npu_res_conf),
        .m_axis_ev_tdata          (m_axis_ev_tdata),
        .m_axis_ev_tkeep          (m_axis_ev_tkeep),
        .m_axis_ev_tvalid         (m_axis_ev_tvalid),
        .m_axis_ev_tready         (m_axis_ev_tready),
        .m_axis_ev_tlast          (m_axis_ev_tlast),
        .cnt_ev_single            (cnt_ev_single),
        .cnt_ev_burst             (cnt_ev_burst),
        .cnt_ev_glitch            (cnt_ev_glitch),
        .cnt_bursts               (cnt_bursts),
        .cnt_dropped              (coinc_dropped),
        .cnt_overload             (cnt_overload)
    );

    // -------------------------------------------------------------------------
    // 4. On-Chip Triggered Ring Snapshot Engine (Task 1, 4 URAM288, non-blocking)
    // -------------------------------------------------------------------------
    af_phonon_ring_snap #(
        .N_SNAP_CH_PER_LINE (16),
        .RING_BITS          (9),
        .PRE_US             (64),
        .POST_US            (288),
        .MAX_MERGED_US      (448),
        .QUEUE_BITS         (5)
    ) u_ring_snap (
        .clk                (clk),
        .rst                (rst),
        .enable             (ring_snap_en),
        .flush_en           (flush_eff),
        .s0_valid           (g_line[0].u_vld),
        .s0_ch              (g_line[0].u_ch),
        .s0_sample_idx      (g_line[0].u_sidx),
        .s0_i               (g_line[0].u_i),
        .s0_q               (g_line[0].u_q),
        .s1_valid           (g_line[1].u_vld),
        .s1_ch              (g_line[1].u_ch),
        .s1_sample_idx      (g_line[1].u_sidx),
        .s1_i               (g_line[1].u_i),
        .s1_q               (g_line[1].u_q),
        .trig_valid         (m_axis_ev_tvalid && m_axis_ev_tready),
        .trig_ch            (m_axis_ev_tdata[39:32]),
        .trig_sample_idx    (m_axis_ev_tdata[127:64]),
        .trig_ev_class      (m_axis_ev_tdata[23:16]),
        .trig_burst_id      (m_axis_ev_tdata[63:48]),
        .m_axis_tdata       (m_axis_snap_tdata),
        .m_axis_tkeep       (m_axis_snap_tkeep),
        .m_axis_tvalid      (m_axis_snap_tvalid),
        .m_axis_tready      (m_axis_snap_tready),
        .m_axis_tlast       (m_axis_snap_tlast),
        .cnt_snaps_emitted  (cnt_snaps_emitted),
        .cnt_snaps_merged   (cnt_snaps_merged),
        .cnt_snaps_ovf_drop (cnt_snaps_ovf_drop),
        .cnt_snaps_late_drop(cnt_snaps_late_drop),
        .cnt_snaps_bp_abort (cnt_snaps_bp_abort)
    );

    // Aggregate telemetry
    assign cnt_in_pkts        = l_pkts[0] + l_pkts[1];
    assign cnt_in_samples     = l_samples[0] + l_samples[1];
    assign cnt_cfg_writes     = reg_cfg_writes;
    assign cnt_bad_pkts       = reg_bad_pkts + l_bad[0] + l_bad[1];
    assign cnt_sat_samples    = l_sat[0] + l_sat[1];
    assign cnt_triggers       = l_trigs[0] + l_trigs[1];
    assign cnt_dropped        = coinc_dropped + tf_drops[0] + tf_drops[1];
    assign cnt_seq_gaps       = l_gaps[0] + l_gaps[1];
    assign cnt_dup_pkts       = l_dups[0] + l_dups[1];
    assign cnt_ooo_pkts       = l_ooos[0] + l_ooos[1];
    assign cnt_epoch_switches = l_epochs[0] + l_epochs[1];
endmodule
`default_nettype wire
