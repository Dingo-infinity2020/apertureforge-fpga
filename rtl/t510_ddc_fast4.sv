`timescale 1ns / 1ps
`default_nettype none
// Stage B1: Single-RF-Line 1..4-Tone High-Speed DDC (384 MHz, 3.000 MSPS PFB -> 1.000 MS/s int32 I/Q)
// - Reuses the existing 1,024-bin 3.000 MSPS coarse PFB output (8 bins/clk, 128 clks/frame).
// - Supports 1..4 active tones with independent bin_idx[9:0] and nco_step[23:0].
// - Causal 32-tap linear-phase anti-aliasing FIR (490 kHz Kaiser beta=7.5, int16 taps from B0 model):
//   passband ripple 0.018 dB (0..280 kHz), alias rejection 74.20 dB (>=720 kHz), exact fixed-point
//   int21 x int16 -> int48 MAC with symmetric rounding + int32 saturation and saturation counter.
// - 4 parallel FIR lanes finish all 4 tones x 32 taps in 35 cycles (total 46 cycles / 128 available).
module t510_ddc_fast4 #(
    parameter string  ROM_DIR   = "rtl/r3_rom",
    parameter integer N_TAPS    = 32,
    parameter integer OUT_SHIFT = 12   // 16 = 1:1 with int18 input; 12 = 4 fractional bits (matches R3/R4)
) (
    input  wire                 clk,
    input  wire                 rst,
    input  wire                 acq_en,

    // Coarse PFB output (8 complex bins/clk, 128 clks/frame @ 3.000 MSPS)
    input  wire                 s_pfb_valid,
    input  wire                 s_pfb_last,
    input  wire [6:0]           s_pfb_q,
    input  wire signed [17:0]   s_pfb_re [0:7],
    input  wire signed [17:0]   s_pfb_im [0:7],

    // Runtime configuration (synchronous to clk)
    input  wire [2:0]           cfg_n_tones,    // 1..4 (clamped to 1..4)
    input  wire [7:0]           cfg_dec_factor, // 3 => 1.000 MS/s, 30 => 100.0 kS/s (clamped >= 1)
    input  wire                 cfg_we,
    input  wire [1:0]           cfg_tone_sel,
    input  wire [9:0]           cfg_bin,
    input  wire [23:0]          cfg_step,

    // Decimated int32 I/Q output stream (1..4 sequential beats per epoch @ 1.000 MS/s)
    output reg                  m_fast_valid,
    output reg                  m_fast_last,
    output reg  [1:0]           m_fast_tone_id,
    output reg  signed [31:0]   m_fast_i,
    output reg  signed [31:0]   m_fast_q,
    output reg  [63:0]          m_fast_sample_idx,
    output reg  [2:0]           m_fast_n_tones,
    output reg  [31:0]          stat_sat_cnt
);
    // Shared 1024-entry NCO sin/cos ROM ([15:0]=cos Q1.15, [31:16]=sin Q1.15)
    (* rom_style = "block" *) reg [31:0] nco_lut [0:1023];
    // Shared 32-tap causal anti-aliasing FIR coefficient ROM (signed int16, shift=16 unity gain)
    (* rom_style = "distributed" *) reg signed [15:0] fir_coeff [0:N_TAPS-1];

    initial begin
        $readmemh({ROM_DIR, "/nco_lut1024.mem"}, nco_lut);
        $readmemh({ROM_DIR, "/ddc_fast32_490khz.mem"}, fir_coeff);
    end

    // Per-tone configuration & NCO phase
    reg [9:0]  tone_bin   [0:3];
    reg [23:0] tone_step  [0:3];
    reg [23:0] tone_phase [0:3];

    // Circular history buffers: 4 tones x 32 samples x {mix_q[20:0], mix_i[20:0]}
    (* ram_style = "distributed" *) reg signed [20:0] hist_i_0 [0:31];
    (* ram_style = "distributed" *) reg signed [20:0] hist_q_0 [0:31];
    (* ram_style = "distributed" *) reg signed [20:0] hist_i_1 [0:31];
    (* ram_style = "distributed" *) reg signed [20:0] hist_q_1 [0:31];
    (* ram_style = "distributed" *) reg signed [20:0] hist_i_2 [0:31];
    (* ram_style = "distributed" *) reg signed [20:0] hist_q_2 [0:31];
    (* ram_style = "distributed" *) reg signed [20:0] hist_i_3 [0:31];
    (* ram_style = "distributed" *) reg signed [20:0] hist_q_3 [0:31];

    initial begin
        for (int k = 0; k < 4; k = k + 1) begin
            tone_bin[k]   = 10'd0;
            tone_step[k]  = 24'd0;
            tone_phase[k] = 24'd0;
        end
        for (int t = 0; t < 32; t = t + 1) begin
            hist_i_0[t] = 21'sd0; hist_q_0[t] = 21'sd0;
            hist_i_1[t] = 21'sd0; hist_q_1[t] = 21'sd0;
            hist_i_2[t] = 21'sd0; hist_q_2[t] = 21'sd0;
            hist_i_3[t] = 21'sd0; hist_q_3[t] = 21'sd0;
        end
    end

    // Clamp runtime parameters cleanly
    wire [2:0] eff_n_tones = (cfg_n_tones == 3'd0) ? 3'd1 :
                             (cfg_n_tones >  3'd4) ? 3'd4 : cfg_n_tones;
    wire [7:0] eff_dec     = (cfg_dec_factor == 8'd0) ? 8'd1 : cfg_dec_factor;

    // Step 1: Capture the 4 target PFB bins on the fly during each 128-clock frame
    reg signed [17:0] cap_re [0:3];
    reg signed [17:0] cap_im [0:3];
    reg signed [17:0] snap_re [0:3];
    reg signed [17:0] snap_im [0:3];

    // Micro-sequencer states
    localparam [2:0] ST_IDLE   = 3'd0;
    localparam [2:0] ST_MIX    = 3'd1;
    localparam [2:0] ST_MIX_D1 = 3'd2;
    localparam [2:0] ST_MIX_D2 = 3'd3;
    localparam [2:0] ST_MIX_D3 = 3'd4;
    localparam [2:0] ST_FIR    = 3'd5;
    localparam [2:0] ST_FIR_D1 = 3'd6;
    localparam [2:0] ST_EMIT   = 3'd7;

    reg [2:0]  st          = ST_IDLE;
    reg [1:0]  mix_k       = 2'd0;
    reg [4:0]  hist_wr_ptr = 5'd0;
    reg [7:0]  dec_cnt     = 8'd0;
    reg        do_fir_r    = 1'b0;
    reg [2:0]  lat_ntones  = 3'd4;
    reg [5:0]  fir_tap     = 6'd0;
    reg [1:0]  emit_k      = 2'd0;
    reg [63:0] sample_idx  = 64'd0;

    // History clear counter on reset
    reg        clear_hist  = 1'b0;
    reg [4:0]  clear_ptr   = 5'd0;

    // NCO mixer pipeline (time-shared across 4 tones: BRAM -> DOA_REG (m1a) -> DSP48E2 (m2))
    reg        m1_vld, m1a_vld, m2_vld;
    reg [1:0]  m1_k,   m1a_k,   m2_k;
    reg signed [17:0] m1_yr, m1_yi, m1a_yr, m1a_yi;
    reg [31:0]        m1_sc, m1a_sc;
    (* use_dsp = "yes" *) reg signed [34:0] p_rr, p_ii, p_ri, p_ir;

    // 4-lane parallel FIR MAC registers
    reg               f1_vld;
    reg               f1_first;
    reg signed [15:0] f1_coeff;
    reg signed [20:0] f1_xi [0:3];
    reg signed [20:0] f1_xq [0:3];
    (* use_dsp = "yes" *) reg signed [37:0] f2_pi [0:3];
    (* use_dsp = "yes" *) reg signed [37:0] f2_pq [0:3];
    reg               f2_vld;
    reg               f2_first;
    reg signed [47:0] acc_i [0:3];
    reg signed [47:0] acc_q [0:3];

    // Symmetric rounding + signed 32-bit saturation helper
    function automatic [32:0] round_sat_s32(input signed [47:0] acc_val);
        logic signed [47:0] biased;
        logic signed [47:0] shifted;
        logic               sat;
        logic signed [31:0] clamped;
        begin
            if (OUT_SHIFT > 0) begin
                biased  = acc_val + (acc_val[47] ? ((48'sd1 <<< (OUT_SHIFT - 1)) - 48'sd1)
                                                 :  (48'sd1 <<< (OUT_SHIFT - 1)));
                shifted = biased >>> OUT_SHIFT;
            end else begin
                shifted = acc_val;
            end
            if (shifted > 48'sd2147483647) begin
                clamped = 32'sd2147483647;
                sat     = 1'b1;
            end else if (shifted < -48'sd2147483648) begin
                clamped = -32'sd2147483648;
                sat     = 1'b1;
            end else begin
                clamped = shifted[31:0];
                sat     = 1'b0;
            end
            round_sat_s32 = {sat, clamped};
        end
    endfunction

    // Address into circular history buffer: newest sample is at hist_wr_ptr, tap 0 reads newest
    wire [4:0] fir_rd_ptr = hist_wr_ptr - fir_tap[4:0];

    // Tone table writes remain active even while dsp_rst is held high (pre-start config)
    always_ff @(posedge clk) begin
        if (cfg_we) begin
            tone_bin[cfg_tone_sel]  <= cfg_bin;
            tone_step[cfg_tone_sel] <= cfg_step;
        end
    end

    always_ff @(posedge clk) begin
        if (rst) begin
            st                <= ST_IDLE;
            mix_k             <= 2'd0;
            hist_wr_ptr       <= 5'd0;
            dec_cnt           <= 8'd0;
            do_fir_r          <= 1'b0;
            lat_ntones        <= 3'd4;
            fir_tap           <= 6'd0;
            emit_k            <= 2'd0;
            sample_idx        <= 64'd0;
            m1_vld            <= 1'b0;
            m1a_vld           <= 1'b0;
            m2_vld            <= 1'b0;
            f1_vld            <= 1'b0;
            f2_vld            <= 1'b0;
            m_fast_valid      <= 1'b0;
            m_fast_last       <= 1'b0;
            m_fast_tone_id    <= 2'd0;
            m_fast_i          <= 32'sd0;
            m_fast_q          <= 32'sd0;
            m_fast_sample_idx <= 64'd0;
            m_fast_n_tones    <= 3'd4;
            stat_sat_cnt      <= 32'd0;
            clear_hist        <= 1'b1;
            clear_ptr         <= 5'd0;
            for (int k = 0; k < 4; k = k + 1) begin
                tone_phase[k] <= 24'd0;
                cap_re[k]     <= 18'sd0;
                cap_im[k]     <= 18'sd0;
                snap_re[k]    <= 18'sd0;
                snap_im[k]    <= 18'sd0;
                acc_i[k]      <= 48'sd0;
                acc_q[k]      <= 48'sd0;
            end
        end else begin
            // Default output strobes
            m_fast_valid <= 1'b0;
            m_fast_last  <= 1'b0;
            m1_vld       <= 1'b0;
            m1a_vld      <= 1'b0;
            m2_vld       <= 1'b0;
            f1_vld       <= 1'b0;
            f2_vld       <= 1'b0;

            // Runtime config writes handled in dedicated reset-independent always_ff below

            // Sweep-clear history RAM right after reset (32 cycles)
            if (clear_hist) begin
                hist_i_0[clear_ptr] <= 21'sd0; hist_q_0[clear_ptr] <= 21'sd0;
                hist_i_1[clear_ptr] <= 21'sd0; hist_q_1[clear_ptr] <= 21'sd0;
                hist_i_2[clear_ptr] <= 21'sd0; hist_q_2[clear_ptr] <= 21'sd0;
                hist_i_3[clear_ptr] <= 21'sd0; hist_q_3[clear_ptr] <= 21'sd0;
                if (clear_ptr == 5'd31) begin
                    clear_hist <= 1'b0;
                end else begin
                    clear_ptr <= clear_ptr + 5'd1;
                end
            end

            // On-the-fly PFB bin capture
            if (acq_en && s_pfb_valid) begin
                for (int k = 0; k < 4; k = k + 1) begin
                    if (s_pfb_q == tone_bin[k][9:3]) begin
                        cap_re[k] <= s_pfb_re[tone_bin[k][2:0]];
                        cap_im[k] <= s_pfb_im[tone_bin[k][2:0]];
                    end
                end
            end

            // NCO mixer pipeline stage 1a: BRAM DOA_REG / operand align (breaks RAMB36E2 -> DSP48E2 path at 384 MHz)
            if (m1_vld) begin
                m1a_vld <= 1'b1;
                m1a_k   <= m1_k;
                m1a_yr  <= m1_yr;
                m1a_yi  <= m1_yi;
                m1a_sc  <= m1_sc;
            end

            // NCO mixer pipeline stage 2: complex products (clean FF -> DSP48E2)
            if (m1a_vld) begin
                m2_vld <= 1'b1;
                m2_k   <= m1a_k;
                p_rr   <= m1a_yr * $signed(m1a_sc[15:0]);
                p_ii   <= m1a_yi * $signed(m1a_sc[31:16]);
                p_ri   <= m1a_yr * $signed(m1a_sc[31:16]);
                p_ir   <= m1a_yi * $signed(m1a_sc[15:0]);
            end

            // NCO mixer pipeline stage 3: combine & write to circular history buffer
            if (m2_vld && !clear_hist) begin
                logic signed [35:0] ci, cq;
                logic signed [20:0] mi, mq;
                ci = p_rr - p_ii;
                cq = p_ri + p_ir;
                mi = ci[35:15];
                mq = cq[35:15];
                case (m2_k)
                    2'd0: begin hist_i_0[hist_wr_ptr] <= mi; hist_q_0[hist_wr_ptr] <= mq; end
                    2'd1: begin hist_i_1[hist_wr_ptr] <= mi; hist_q_1[hist_wr_ptr] <= mq; end
                    2'd2: begin hist_i_2[hist_wr_ptr] <= mi; hist_q_2[hist_wr_ptr] <= mq; end
                    2'd3: begin hist_i_3[hist_wr_ptr] <= mi; hist_q_3[hist_wr_ptr] <= mq; end
                endcase
            end

            // FIR pipeline stage 2: 4-lane parallel multiply
            if (f1_vld) begin
                f2_vld   <= 1'b1;
                f2_first <= f1_first;
                for (int k = 0; k < 4; k = k + 1) begin
                    f2_pi[k] <= f1_xi[k] * f1_coeff;
                    f2_pq[k] <= f1_xq[k] * f1_coeff;
                end
            end

            // FIR pipeline stage 3: 4-lane parallel accumulate
            if (f2_vld) begin
                for (int k = 0; k < 4; k = k + 1) begin
                    if (f2_first) begin
                        acc_i[k] <= {{10{f2_pi[k][37]}}, f2_pi[k]};
                        acc_q[k] <= {{10{f2_pq[k][37]}}, f2_pq[k]};
                    end else begin
                        acc_i[k] <= acc_i[k] + {{10{f2_pi[k][37]}}, f2_pi[k]};
                        acc_q[k] <= acc_q[k] + {{10{f2_pq[k][37]}}, f2_pq[k]};
                    end
                end
            end

            if (!acq_en && st == ST_IDLE) begin
                dec_cnt <= 8'd0;
            end

            case (st)
                ST_IDLE: begin
                    if (acq_en && !clear_hist && s_pfb_valid && s_pfb_last) begin
                        for (int k = 0; k < 4; k = k + 1) begin
                            if (s_pfb_q == tone_bin[k][9:3]) begin
                                snap_re[k] <= s_pfb_re[tone_bin[k][2:0]];
                                snap_im[k] <= s_pfb_im[tone_bin[k][2:0]];
                            end else begin
                                snap_re[k] <= cap_re[k];
                                snap_im[k] <= cap_im[k];
                            end
                        end
                        hist_wr_ptr <= hist_wr_ptr + 5'd1;
                        if (dec_cnt + 8'd1 >= eff_dec) begin
                            dec_cnt  <= 8'd0;
                            do_fir_r <= 1'b1;
                        end else begin
                            dec_cnt  <= dec_cnt + 8'd1;
                            do_fir_r <= 1'b0;
                        end
                        lat_ntones <= eff_n_tones;
                        mix_k      <= 2'd0;
                        st         <= ST_MIX;
                    end
                end

                ST_MIX: begin
                    m1_vld <= 1'b1;
                    m1_k   <= mix_k;
                    m1_yr  <= snap_re[mix_k];
                    m1_yi  <= snap_im[mix_k];
                    m1_sc  <= nco_lut[tone_phase[mix_k][23:14]];
                    tone_phase[mix_k] <= tone_phase[mix_k] + tone_step[mix_k];
                    if (mix_k == 2'd3) begin
                        st <= ST_MIX_D1;
                    end else begin
                        mix_k <= mix_k + 2'd1;
                    end
                end

                ST_MIX_D1: begin
                    st <= ST_MIX_D2;
                end

                ST_MIX_D2: begin
                    st <= ST_MIX_D3;
                end

                ST_MIX_D3: begin
                    if (do_fir_r) begin
                        fir_tap <= 6'd0;
                        st      <= ST_FIR;
                    end else begin
                        st      <= ST_IDLE;
                    end
                end

                ST_FIR: begin
                    f1_vld   <= 1'b1;
                    f1_first <= (fir_tap == 6'd0);
                    f1_coeff <= fir_coeff[fir_tap[4:0]];
                    f1_xi[0] <= hist_i_0[fir_rd_ptr]; f1_xq[0] <= hist_q_0[fir_rd_ptr];
                    f1_xi[1] <= hist_i_1[fir_rd_ptr]; f1_xq[1] <= hist_q_1[fir_rd_ptr];
                    f1_xi[2] <= hist_i_2[fir_rd_ptr]; f1_xq[2] <= hist_q_2[fir_rd_ptr];
                    f1_xi[3] <= hist_i_3[fir_rd_ptr]; f1_xq[3] <= hist_q_3[fir_rd_ptr];
                    if (fir_tap == (N_TAPS - 1)) begin
                        st <= ST_FIR_D1;
                    end else begin
                        fir_tap <= fir_tap + 6'd1;
                    end
                end

                ST_FIR_D1: begin
                    if (!f1_vld && !f2_vld) begin
                        emit_k <= 2'd0;
                        st     <= ST_EMIT;
                    end
                end

                ST_EMIT: begin
                    logic [32:0] ri, rq;
                    ri = round_sat_s32(acc_i[emit_k]);
                    rq = round_sat_s32(acc_q[emit_k]);
                    m_fast_valid      <= 1'b1;
                    m_fast_last       <= ({1'b0, emit_k} + 3'd1 == lat_ntones);
                    m_fast_tone_id    <= emit_k;
                    m_fast_i          <= ri[31:0];
                    m_fast_q          <= rq[31:0];
                    m_fast_sample_idx <= sample_idx;
                    m_fast_n_tones    <= lat_ntones;
                    if (ri[32] || rq[32]) begin
                        stat_sat_cnt <= stat_sat_cnt + 32'd1;
                    end
                    if ({1'b0, emit_k} + 3'd1 == lat_ntones) begin
                        sample_idx <= sample_idx + 64'd1;
                        st         <= ST_IDLE;
                    end else begin
                        emit_k <= emit_k + 2'd1;
                    end
                end

                default: st <= ST_IDLE;
            endcase
        end
    end
endmodule
`default_nettype wire
