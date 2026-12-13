`timescale 1ns / 1ps
`default_nettype none
// Stage R3: 1,000-Resonator TDM Fine DDC (8 lanes x 125 slots @ 384 MHz -> 10.000 kHz TOD)
// 100% 1D generate-block BRAMs & LUTRAMs (zero 3D RAM arrays -> optimal Vivado BRAM inference)
module t510_ddc1000_tdm #(
    parameter string ROM_DIR = "rtl/r3_rom"
) (
    input  wire                 clk,
    input  wire                 rst,
    input  wire                 acq_en = 1'b1,

    // Coarse PFB output (8 complex bins/clk, 128 clks/frame @ 3.000 MSPS)
    input  wire                 s_pfb_valid,
    input  wire                 s_pfb_last,
    input  wire [6:0]           s_pfb_q,
    input  wire signed [17:0]   s_pfb_re [0:7],
    input  wire signed [17:0]   s_pfb_im [0:7],

    // Optional live resonator config write port (res_idx = slot*8 + lane)
    input  wire                 cfg_we,
    input  wire [2:0]           cfg_lane,
    input  wire [6:0]           cfg_slot,
    input  wire [9:0]           cfg_bin,
    input  wire [23:0]          cfg_step,

    // 10.000 kHz decimated TOD burst: 125 beats x 512-bit (8 resonators x {Q32, I32})
    output reg  [511:0]         m_tod_tdata,
    output reg                  m_tod_tvalid,
    output reg                  m_tod_tlast
);
    // Shared 300-tap Blackman window ROM
    (* rom_style = "distributed" *) reg [15:0] win_rom [0:299];
    initial begin
        $readmemh({ROM_DIR, "/ddc_win300.mem"}, win_rom);
    end

    // Per-lane config RAMs (128 x 34-bit: [33:24]=bin_idx, [23:0]=nco_step)
    (* ram_style = "distributed" *) reg [33:0] cfg_l0 [0:127];
    (* ram_style = "distributed" *) reg [33:0] cfg_l1 [0:127];
    (* ram_style = "distributed" *) reg [33:0] cfg_l2 [0:127];
    (* ram_style = "distributed" *) reg [33:0] cfg_l3 [0:127];
    (* ram_style = "distributed" *) reg [33:0] cfg_l4 [0:127];
    (* ram_style = "distributed" *) reg [33:0] cfg_l5 [0:127];
    (* ram_style = "distributed" *) reg [33:0] cfg_l6 [0:127];
    (* ram_style = "distributed" *) reg [33:0] cfg_l7 [0:127];

    initial begin
        $readmemh({ROM_DIR, "/res_cfg_lane0.mem"}, cfg_l0);
        $readmemh({ROM_DIR, "/res_cfg_lane1.mem"}, cfg_l1);
        $readmemh({ROM_DIR, "/res_cfg_lane2.mem"}, cfg_l2);
        $readmemh({ROM_DIR, "/res_cfg_lane3.mem"}, cfg_l3);
        $readmemh({ROM_DIR, "/res_cfg_lane4.mem"}, cfg_l4);
        $readmemh({ROM_DIR, "/res_cfg_lane5.mem"}, cfg_l5);
        $readmemh({ROM_DIR, "/res_cfg_lane6.mem"}, cfg_l6);
        $readmemh({ROM_DIR, "/res_cfg_lane7.mem"}, cfg_l7);
    end

    // Pack 8 incoming PFB bins into one 288-bit word for clean 1D SDP BRAM writes
    wire [287:0] pfb_wr_word;
    genvar pi;
    generate
        for (pi = 0; pi < 8; pi = pi + 1) begin : g_pfb_pack
            assign pfb_wr_word[pi*36 +: 36] = {s_pfb_im[pi], s_pfb_re[pi]};
        end
    endgenerate

    // Frame ping-pong & TDM slot controller (125 slots per 3.000 MSPS frame)
    reg       pfb_wr_pp = 1'b0;
    reg       tdm_act   = 1'b0;
    reg       tdm_pp    = 1'b0;
    reg [6:0] tdm_slot  = 7'd0;
    reg [8:0] dec_cnt   = 9'd0;
    reg [8:0] tdm_dec   = 9'd0;

    always_ff @(posedge clk) begin
        if (rst) begin
            pfb_wr_pp <= 1'b0;
            tdm_act   <= 1'b0;
            tdm_pp    <= 1'b0;
            tdm_slot  <= 7'd0;
            dec_cnt   <= 9'd0;
            tdm_dec   <= 9'd0;
        end else begin
            if (cfg_we) begin
                case (cfg_lane)
                    3'd0: cfg_l0[cfg_slot] <= {cfg_bin, cfg_step};
                    3'd1: cfg_l1[cfg_slot] <= {cfg_bin, cfg_step};
                    3'd2: cfg_l2[cfg_slot] <= {cfg_bin, cfg_step};
                    3'd3: cfg_l3[cfg_slot] <= {cfg_bin, cfg_step};
                    3'd4: cfg_l4[cfg_slot] <= {cfg_bin, cfg_step};
                    3'd5: cfg_l5[cfg_slot] <= {cfg_bin, cfg_step};
                    3'd6: cfg_l6[cfg_slot] <= {cfg_bin, cfg_step};
                    3'd7: cfg_l7[cfg_slot] <= {cfg_bin, cfg_step};
                endcase
            end

            if (!acq_en && !(tdm_act && (tdm_dec == 9'd299))) begin
                pfb_wr_pp <= 1'b0;
                tdm_act   <= 1'b0;
                tdm_pp    <= 1'b0;
                tdm_slot  <= 7'd0;
                dec_cnt   <= 9'd0;
                tdm_dec   <= 9'd0;
            end else if (!acq_en) begin
                // Finish in-progress final decimation burst so m_tod_tlast is always emitted cleanly
                if (tdm_slot == 7'd124) begin
                    tdm_act  <= 1'b0;
                    tdm_slot <= 7'd0;
                    dec_cnt  <= 9'd0;
                    tdm_dec  <= 9'd0;
                end else begin
                    tdm_slot <= tdm_slot + 7'd1;
                end
            end else begin
                if (tdm_act) begin
                    if (tdm_slot == 7'd124)
                        tdm_act <= 1'b0;
                    else
                        tdm_slot <= tdm_slot + 7'd1;
                end
                if (s_pfb_valid && s_pfb_last) begin
                    tdm_act   <= 1'b1;
                    tdm_pp    <= pfb_wr_pp;
                    tdm_slot  <= 7'd0;
                    tdm_dec   <= dec_cnt;
                    pfb_wr_pp <= ~pfb_wr_pp;
                    dec_cnt   <= (dec_cnt == 9'd299) ? 9'd0 : (dec_cnt + 9'd1);
                end
            end
        end
    end

    // Shared pipeline control stages
    reg        d1_vld, d2_vld, d2a_vld, d2b_vld, d3_vld, d4_vld, d5_vld, d6_vld, d6_last;
    reg        d1_pp;
    reg [6:0]  d1_slot, d2_slot, d2a_slot, d2b_slot, d3_slot, d4_slot, d5_slot;
    reg [8:0]  d1_dec,  d2_dec,  d2a_dec,  d2b_dec,  d3_dec,  d4_dec,  d5_dec;
    reg signed [15:0] d1_win, d2_win, d2a_win, d2b_win, d3_win, d4_win;

    always_ff @(posedge clk) begin
        d1_vld  <= rst ? 1'b0 : tdm_act;
        d1_pp   <= tdm_pp;
        d1_slot <= tdm_slot;
        d1_dec  <= tdm_dec;
        d1_win  <= $signed(win_rom[tdm_dec]);

        d2_vld  <= rst ? 1'b0 : d1_vld;
        d2_slot <= d1_slot;
        d2_dec  <= d1_dec;
        d2_win  <= d1_win;

        d2a_vld  <= rst ? 1'b0 : d2_vld;
        d2a_slot <= d2_slot;
        d2a_dec  <= d2_dec;
        d2a_win  <= d2_win;

        d2b_vld  <= rst ? 1'b0 : d2a_vld;
        d2b_slot <= d2a_slot;
        d2b_dec  <= d2a_dec;
        d2b_win  <= d2a_win;

        d3_vld  <= rst ? 1'b0 : d2b_vld;
        d3_slot <= d2b_slot;
        d3_dec  <= d2b_dec;
        d3_win  <= d2b_win;

        d4_vld  <= rst ? 1'b0 : d3_vld;
        d4_slot <= d3_slot;
        d4_dec  <= d3_dec;
        d4_win  <= d3_win;

        d5_vld  <= rst ? 1'b0 : d4_vld;
        d5_slot <= d4_slot;
        d5_dec  <= d4_dec;

        d6_vld  <= (!rst) && d5_vld && (d5_dec == 9'd299);
        d6_last <= (!rst) && d5_vld && (d5_dec == 9'd299) && (d5_slot == 7'd124);

        m_tod_tvalid <= rst ? 1'b0 : d6_vld;
        m_tod_tlast  <= rst ? 1'b0 : d6_last;
    end

    // Mux per-lane config words
    wire [33:0] cf_word [0:7];
    assign cf_word[0] = cfg_l0[tdm_slot];
    assign cf_word[1] = cfg_l1[tdm_slot];
    assign cf_word[2] = cfg_l2[tdm_slot];
    assign cf_word[3] = cfg_l3[tdm_slot];
    assign cf_word[4] = cfg_l4[tdm_slot];
    assign cf_word[5] = cfg_l5[tdm_slot];
    assign cf_word[6] = cfg_l6[tdm_slot];
    assign cf_word[7] = cfg_l7[tdm_slot];

    // 8 independent parallel lanes (100% 1D BRAMs & LUTRAMs inside generate block!)
    genvar li;
    generate
        for (li = 0; li < 8; li = li + 1) begin : g_lane
            // 1D PFB ping-pong buffer: 256 x 288-bit SDP BRAM (4 BRAM36 per lane)
            (* ram_style = "block" *) reg [287:0] pfb_mem [0:255];
            // 1D NCO sin/cos ROM: 1024 x 32-bit BRAM18
            (* rom_style = "block" *) reg [31:0]  nco_lut [0:1023];
            // 1D NCO phase RAM: 128 x 24-bit LUTRAM
            (* ram_style = "distributed" *) reg [23:0] phase_mem [0:127];
            // 1D Accumulator RAMs: 128 x 48-bit BRAM18
            (* ram_style = "block" *) reg signed [47:0] acc_i_mem [0:127];
            (* ram_style = "block" *) reg signed [47:0] acc_q_mem [0:127];

            initial begin
                $readmemh({ROM_DIR, "/nco_lut1024.mem"}, nco_lut);
                for (int si = 0; si < 128; si = si + 1) begin
                    phase_mem[si] = 24'd0;
                    acc_i_mem[si] = 48'sd0;
                    acc_q_mem[si] = 48'sd0;
                end
            end

            // Stage 1: Synchronous read of phase_mem & cfg (breaks LUTRAM->CARRY8->LUTRAM path)
            // Safe because tdm_slot increments 0..124 sequentially, so d1_slot != tdm_slot always.
            reg [9:0]  d1_bin;
            reg [23:0] d1_cur_ph;
            reg [23:0] d1_step;
            always_ff @(posedge clk) begin
                if (!rst && tdm_act) begin
                    d1_bin    <= cf_word[li][33:24];
                    d1_cur_ph <= phase_mem[tdm_slot];
                    d1_step   <= cf_word[li][23:0];
                end
                if (!rst && d1_vld) begin
                    phase_mem[d1_slot] <= d1_cur_ph + d1_step;
                end
            end

            // Stage 2 + 2a: Read 288b PFB word & NCO LUT with native BRAM DOA_REG=1
            reg [287:0] pfb_rd_word, pfb_rd_word_r2;
            reg [2:0]   d2_bsel, d2a_bsel;
            reg [31:0]  d2_sc, d2a_sc;
            always_ff @(posedge clk) begin
                if (!rst && s_pfb_valid)
                    pfb_mem[{pfb_wr_pp, s_pfb_q}] <= pfb_wr_word;
                if (!rst && d1_vld) begin
                    pfb_rd_word <= pfb_mem[{d1_pp, d1_bin[9:3]}];
                    d2_bsel     <= d1_bin[2:0];
                    d2_sc       <= nco_lut[d1_cur_ph[23:14]];
                end
                pfb_rd_word_r2 <= pfb_rd_word;
                d2a_bsel       <= d2_bsel;
                d2a_sc         <= d2_sc;
            end

            wire [35:0]       d2_bin_iq = pfb_rd_word_r2[d2a_bsel*36 +: 36];
            wire signed [17:0] d2_yr    = $signed(d2_bin_iq[17:0]);
            wire signed [17:0] d2_yi    = $signed(d2_bin_iq[35:18]);
            wire signed [15:0] d2_cos   = $signed(d2a_sc[15:0]);
            wire signed [15:0] d2_sin   = $signed(d2a_sc[31:16]);

            // Stage 2b: Pipeline register after 8:1 bin mux & NCO LUT (breaks BRAM->DSP path)
            reg signed [17:0] d2b_yr, d2b_yi;
            reg signed [15:0] d2b_cos, d2b_sin;
            always_ff @(posedge clk) begin
                d2b_yr  <= d2_yr;
                d2b_yi  <= d2_yi;
                d2b_cos <= d2_cos;
                d2b_sin <= d2_sin;
            end

            // Stage 3: Complex mixer products
            (* use_dsp = "yes" *) reg signed [34:0] m_rr, m_ii, m_ri, m_ir;
            always_ff @(posedge clk) begin
                m_rr <= d2b_yr * d2b_cos;
                m_ii <= d2b_yi * d2b_sin;
                m_ri <= d2b_yr * d2b_sin;
                m_ir <= d2b_yi * d2b_cos;
            end

            // Stage 4: Mixer sum & read previous accumulator
            reg signed [20:0] mix_i, mix_q;
            reg signed [47:0] prev_i, prev_q;
            always_ff @(posedge clk) begin
                logic signed [35:0] ci, cq;
                ci = m_rr - m_ii;
                cq = m_ri + m_ir;
                mix_i  <= ci[35:15];
                mix_q  <= cq[35:15];
                prev_i <= acc_i_mem[d3_slot];
                prev_q <= acc_q_mem[d3_slot];
            end

            // Stage 5: Window multiply
            reg signed [37:0] wprod_i, wprod_q;
            reg signed [47:0] d5_prev_i, d5_prev_q;
            always_ff @(posedge clk) begin
                wprod_i   <= mix_i * d4_win;
                wprod_q   <= mix_q * d4_win;
                d5_prev_i <= (d4_dec == 9'd0) ? 48'sd0 : prev_i;
                d5_prev_q <= (d4_dec == 9'd0) ? 48'sd0 : prev_q;
            end

            // Stage 6 + 6b: Accumulate (DSP PREG) & registered TOD output beat
            reg [31:0] tod_i_r, tod_q_r;
            always_ff @(posedge clk) begin
                if (!rst && d5_vld) begin
                    logic signed [47:0] ni, nq;
                    ni = d5_prev_i + {{10{wprod_i[37]}}, wprod_i};
                    nq = d5_prev_q + {{10{wprod_q[37]}}, wprod_q};
                    acc_i_mem[d5_slot] <= ni;
                    acc_q_mem[d5_slot] <= nq;
                    tod_i_r <= ni[43:12];
                    tod_q_r <= nq[43:12];
                end
                m_tod_tdata[li*64 +: 32]      <= tod_i_r;
                m_tod_tdata[li*64 + 32 +: 32] <= tod_q_r;
            end
        end
    endgenerate
endmodule
`default_nettype wire
