`timescale 1ns / 1ps
`default_nettype none

// ApertureForge Phonon Track (Phase 1c):
// Single-RF-Line 1..128-Resonator High-Speed TDM DDC (384 MHz, 3.000 MSPS PFB -> 1.000 MS/s int32 I/Q)
// - Reuses the existing T510 1,024-bin 3.000 MSPS coarse PFB output (8 bins/clk, 128 clks/frame).
// - Stage 0: Ping-pong SDP BRAM (256 x 288b = 4 x RAMB36E2) captures all 1,024 PFB bins cleanly.
// - Stage 1: 128-slot TDM NCO Mixer (1 resonator/clk = 128 clks/frame, 4 x DSP48E2, 1 x RAMB36E2 LUT).
//            Writes mixed int21 I/Q into 16-bank x 512 x 42b SDP BRAMs (16 x RAMB36E2, depth 64/ch,
//            providing 32 frames of overwrite margin -> zero bank or hazard conflicts).
// - Stage 2: Conflict-free 16-bank parallel 32-tap causal linear-phase FIR (32 x DSP48E2, 2 clks/ch =
//            256 clks / 384 clks available at dec_factor=3 -> 1.000 MS/s).
//            Bit-exact match to t510_ddc_fast4.sv (490 kHz Kaiser beta=7.5, 74.20 dB alias rejection).
// - Total per RF line: 36 DSP48E2, 21 RAMB36E2 (~0.84% DSP, ~1.94% BRAM of ZU47DR).
module t510_ddc_fast128 #(
    parameter string  ROM_DIR   = "rtl/r3_rom",
    parameter integer N_TAPS    = 32,
    parameter integer OUT_SHIFT = 12   // 16 = 1:1 with int18 input; 12 = 4 fractional bits (matches fast4/R4)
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
    input  wire [7:0]           cfg_n_tones,    // 1..128 (clamped to 1..128)
    input  wire [7:0]           cfg_dec_factor, // 3 => 1.000 MS/s, 30 => 100.0 kS/s (clamped >= 3)
    input  wire                 cfg_we,
    input  wire [6:0]           cfg_tone_sel,   // 0..127
    input  wire [9:0]           cfg_bin,        // 0..1023
    input  wire [23:0]          cfg_step,       // 24-bit NCO phase increment

    // Decimated int32 I/Q output stream (1..128 sequential beats per epoch @ 1.000 MS/s)
    output reg                  m_fast_valid,
    output reg                  m_fast_last,
    output reg  [6:0]           m_fast_tone_id,
    output reg  signed [31:0]   m_fast_i,
    output reg  signed [31:0]   m_fast_q,
    output reg  [63:0]          m_fast_sample_idx,
    output reg  [7:0]           m_fast_n_tones,
    output reg  [31:0]          stat_sat_cnt
);
    // Shared 1024-entry NCO sin/cos ROM ([15:0]=cos Q1.15, [31:16]=sin Q1.15)
    (* rom_style = "block" *) reg [31:0] nco_lut [0:1023];
    // Shared 32-tap causal anti-aliasing FIR coefficient ROM (signed int16, shift=16 unity gain)
    (* rom_style = "distributed" *) reg signed [15:0] fir_coeff [0:N_TAPS-1];

    // Per-tone config RAM (128 x 34b: {bin[9:0], step[23:0]}) and NCO phase RAM (128 x 24b)
    (* ram_style = "distributed" *) reg [33:0] cfg_ram   [0:127];
    (* ram_style = "distributed" *) reg [23:0] phase_ram [0:127];

    // Ping-pong PFB frame buffer (2 x 128 x 288b -> 4 x RAMB36E2 SDP)
    (* ram_style = "block" *) reg [287:0] pfb_mem [0:255];

    initial begin
        $readmemh({ROM_DIR, "/nco_lut1024.mem"}, nco_lut);
        $readmemh({ROM_DIR, "/ddc_fast32_490khz.mem"}, fir_coeff);
        for (int k = 0; k < 128; k = k + 1) begin
            cfg_ram[k]   = {10'(k), 24'd0};
            phase_ram[k] = 24'd0;
        end
    end

    // Pack 8 incoming PFB bins into one 288-bit word
    wire [287:0] pfb_wr_word;
    genvar pi;
    generate
        for (pi = 0; pi < 8; pi = pi + 1) begin : g_pfb_pack
            assign pfb_wr_word[pi*36 +: 36] = {s_pfb_im[pi], s_pfb_re[pi]};
        end
    endgenerate

    // Clamp runtime parameters cleanly
    wire [7:0] eff_n_tones = (cfg_n_tones == 8'd0) ? 8'd1 :
                             (cfg_n_tones >  8'd128) ? 8'd128 : cfg_n_tones;
    wire [7:0] eff_dec     = (cfg_dec_factor < 8'd3) ? 8'd3 : cfg_dec_factor;

    // Symmetric rounding + signed 32-bit saturation helper (bit-exact with t510_ddc_fast4)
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

    // Config RAM write remains active even while rst is held high (pre-start config)
    always_ff @(posedge clk) begin
        if (cfg_we) begin
            cfg_ram[cfg_tone_sel] <= {cfg_bin, cfg_step};
        end
    end

    // Reset sweep for 512-entry history banks & 128-entry phase RAM (512 clocks = 1.33 us)
    reg       clear_hist = 1'b0;
    reg [8:0] clear_ptr  = 9'd0;

    // Frame ping-pong & Stage 1 NCO mixer sequencer
    reg       pfb_wr_pp    = 1'b0;
    reg       mix_act      = 1'b0;
    reg       mix_pp       = 1'b0;
    reg [6:0] mix_ch       = 7'd0;
    reg [5:0] wr_ptr       = 6'd0;
    reg [5:0] mix_wr_ptr   = 6'd0;
    reg [7:0] dec_cnt      = 8'd0;
    reg       mix_fire_fir = 1'b0;
    reg [7:0] mix_lat_nt   = 8'd128;

    // Stage 1 NCO Mixer pipeline (m0..m5)
    reg         m0_vld, m1_vld, m2_vld, m3_vld, m4_vld, m5_vld;
    reg         m0_pp;
    reg [6:0]   m0_ch, m1_ch, m2_ch, m3_ch, m4_ch, m5_ch;
    reg [2:0]   m1_lane, m2_lane;
    reg [5:0]   m0_wr_ptr, m1_wr_ptr, m2_wr_ptr, m3_wr_ptr, m4_wr_ptr, m5_wr_ptr;
    reg         m0_fire, m1_fire, m2_fire, m3_fire, m4_fire, m5_fire;
    reg [7:0]   m0_nt, m1_nt, m2_nt, m3_nt, m4_nt, m5_nt;
    reg [33:0]  m0_cword;
    reg [23:0]  m0_ph;
    reg [287:0] m1_pfb_word, m2_pfb_word;
    reg [31:0]  m1_nco_sc, m2_nco_sc, m3_nco_sc;
    reg signed [17:0] m3_yr, m3_yi;
    (* use_dsp = "yes" *) reg signed [34:0] p_rr, p_ii, p_ri, p_ir;
    reg signed [20:0] m5_mi, m5_mq;

    // Single-port write into phase_ram (clean LUTRAM inference, zero FF/mux explosion at 384 MHz)
    wire        phase_we    = (clear_hist && (clear_ptr < 9'd128)) || m0_vld;
    wire [6:0]  phase_waddr = clear_hist ? clear_ptr[6:0] : m0_ch;
    wire [23:0] phase_wdata = clear_hist ? 24'd0          : (m0_ph + m0_cword[23:0]);
    always_ff @(posedge clk) begin
        if (phase_we) begin
            phase_ram[phase_waddr] <= phase_wdata;
        end
    end

    // History BRAM write bus (from Stage 1 m5 or reset clear sweep)
    wire        hist_wr_en_any = clear_hist || m5_vld;
    wire [3:0]  hist_wr_bank   = m5_wr_ptr[3:0];
    wire [8:0]  hist_wr_addr   = clear_hist ? clear_ptr : {m5_ch, m5_wr_ptr[5:4]};
    wire [20:0] hist_wr_i      = clear_hist ? 21'd0     : m5_mi;
    wire [20:0] hist_wr_q      = clear_hist ? 21'd0     : m5_mq;

    // Stage 2 FIR sequencer (2 clocks/channel: half=0 taps 0..15, half=1 taps 16..31)
    reg       fir_act      = 1'b0;
    reg [6:0] fir_ch       = 7'd0;
    reg       fir_half     = 1'b0;
    reg [5:0] fir_base_ptr = 6'd0;
    reg [7:0] fir_lat_nt   = 8'd128;

    // 16 conflict-free SDP BRAM banks (split I/Q 512 x 21b -> clean RAMB18E2 inference per bank)
    wire [8:0]         bank_rd_addr [0:15];
    wire [20:0]        bank_rd_i    [0:15];
    wire [20:0]        bank_rd_q    [0:15];
    wire signed [15:0] bank_coeff   [0:15];

    genvar b;
    generate
        for (b = 0; b < 16; b = b + 1) begin : g_hist_bank
            (* ram_style = "block" *) reg [20:0] mem_i [0:511];
            (* ram_style = "block" *) reg [20:0] mem_q [0:511];
            reg [20:0] dout_i_r;
            reg [20:0] dout_q_r;

            wire [3:0] k_b      = fir_base_ptr[3:0] - b[3:0];
            wire [1:0] borrow_b = (b[3:0] > fir_base_ptr[3:0]) ? 2'd1 : 2'd0;
            wire [1:0] quad_b   = fir_base_ptr[5:4] - {1'b0, fir_half} - borrow_b;

            assign bank_rd_addr[b] = {fir_ch, quad_b};
            assign bank_coeff[b]   = fir_coeff[{fir_half, k_b}];
            assign bank_rd_i[b]    = dout_i_r;
            assign bank_rd_q[b]    = dout_q_r;

            wire bank_we = clear_hist || (m5_vld && (hist_wr_bank == b[3:0]));

            always_ff @(posedge clk) begin
                if (bank_we) begin
                    mem_i[hist_wr_addr] <= hist_wr_i;
                    mem_q[hist_wr_addr] <= hist_wr_q;
                end
                dout_i_r <= mem_i[bank_rd_addr[b]];
                dout_q_r <= mem_q[bank_rd_addr[b]];
            end
        end
    endgenerate

    // Stage 2 FIR pipeline registers (f1..f8)
    reg               f1_vld, f2_vld, f3_vld, f4_vld, f5_vld, f6_vld, f7_vld;
    reg [6:0]         f1_ch, f2_ch, f3_ch, f4_ch, f5_ch, f6_ch, f7_ch;
    reg               f1_half, f2_half, f3_half, f4_half, f5_half, f6_half;
    reg               f1_last, f2_last, f3_last, f4_last, f5_last, f6_last, f7_last;
    reg [7:0]         f1_nt, f2_nt, f3_nt, f4_nt, f5_nt, f6_nt, f7_nt;

    reg signed [15:0] f1_coeff [0:15];
    reg signed [15:0] f2_coeff [0:15];
    reg signed [20:0] f2_xi    [0:15];
    reg signed [20:0] f2_xq    [0:15];

    (* use_dsp = "yes" *) reg signed [37:0] f3_pi [0:15];
    (* use_dsp = "yes" *) reg signed [37:0] f3_pq [0:15];

    reg signed [38:0] f4_si [0:7];
    reg signed [38:0] f4_sq [0:7];
    reg signed [39:0] f5_si [0:3];
    reg signed [39:0] f5_sq [0:3];
    reg signed [40:0] f6_si [0:1];
    reg signed [40:0] f6_sq [0:1];

    reg signed [47:0] sum_lo_i, sum_lo_q;
    reg signed [47:0] f7_acc_i, f7_acc_q;
    reg [63:0]        sample_idx = 64'd0;
    reg               sat_inc_r  = 1'b0;

    // PFB ping-pong write (always_ff with no reset on BRAM array)
    always_ff @(posedge clk) begin
        if (acq_en && s_pfb_valid) begin
            pfb_mem[{pfb_wr_pp, s_pfb_q}] <= pfb_wr_word;
        end
    end

    always_ff @(posedge clk) begin
        if (rst) begin
            clear_hist        <= 1'b1;
            clear_ptr         <= 9'd0;
            pfb_wr_pp         <= 1'b0;
            mix_act           <= 1'b0;
            mix_pp            <= 1'b0;
            mix_ch            <= 7'd0;
            wr_ptr            <= 6'd0;
            mix_wr_ptr        <= 6'd0;
            dec_cnt           <= 8'd0;
            mix_fire_fir      <= 1'b0;
            mix_lat_nt        <= 8'd128;
            m0_vld            <= 1'b0;
            m1_vld            <= 1'b0;
            m2_vld            <= 1'b0;
            m3_vld            <= 1'b0;
            m4_vld            <= 1'b0;
            m5_vld            <= 1'b0;
            fir_act           <= 1'b0;
            fir_ch            <= 7'd0;
            fir_half          <= 1'b0;
            fir_base_ptr      <= 6'd0;
            fir_lat_nt        <= 8'd128;
            f1_vld            <= 1'b0;
            f2_vld            <= 1'b0;
            f3_vld            <= 1'b0;
            f4_vld            <= 1'b0;
            f5_vld            <= 1'b0;
            f6_vld            <= 1'b0;
            f7_vld            <= 1'b0;
            sum_lo_i          <= 48'sd0;
            sum_lo_q          <= 48'sd0;
            f7_acc_i          <= 48'sd0;
            f7_acc_q          <= 48'sd0;
            sample_idx        <= 64'd0;
            m_fast_valid      <= 1'b0;
            m_fast_last       <= 1'b0;
            m_fast_tone_id    <= 7'd0;
            m_fast_i          <= 32'sd0;
            m_fast_q          <= 32'sd0;
            m_fast_sample_idx <= 64'd0;
            m_fast_n_tones    <= 8'd128;
            stat_sat_cnt      <= 32'd0;
            sat_inc_r         <= 1'b0;
        end else begin
            m_fast_valid <= 1'b0;
            m_fast_last  <= 1'b0;
            sat_inc_r    <= 1'b0;
            if (sat_inc_r) begin
                stat_sat_cnt <= stat_sat_cnt + 32'd1;
            end
            m0_vld       <= 1'b0;
            m1_vld       <= 1'b0;
            m2_vld       <= 1'b0;
            m3_vld       <= 1'b0;
            m4_vld       <= 1'b0;
            m5_vld       <= 1'b0;
            f1_vld       <= 1'b0;
            f2_vld       <= 1'b0;
            f3_vld       <= 1'b0;
            f4_vld       <= 1'b0;
            f5_vld       <= 1'b0;
            f6_vld       <= 1'b0;
            f7_vld       <= 1'b0;

            // Reset sweep: clear all 16 history BRAM banks (512 entries) and 128 NCO phases
            if (clear_hist) begin
                if (clear_ptr == 9'd511) begin
                    clear_hist <= 1'b0;
                end else begin
                    clear_ptr <= clear_ptr + 9'd1;
                end
            end

            // -----------------------------------------------------------------
            // Stage 1: TDM NCO Mixer (128 clocks per 3.000 MSPS frame)
            // m0: Read cfg_ram + phase_ram (breaks LUTRAM -> BRAM/adder path at 384 MHz)
            // -----------------------------------------------------------------
            if (mix_act) begin
                m0_vld    <= 1'b1;
                m0_pp     <= mix_pp;
                m0_ch     <= mix_ch;
                m0_wr_ptr <= mix_wr_ptr;
                m0_nt     <= mix_lat_nt;
                m0_fire   <= mix_fire_fir && ({1'b0, mix_ch} + 8'd1 == mix_lat_nt);
                m0_cword  <= cfg_ram[mix_ch];
                m0_ph     <= phase_ram[mix_ch];

                if ({1'b0, mix_ch} + 8'd1 >= mix_lat_nt) begin
                    mix_act <= 1'b0;
                end else begin
                    mix_ch <= mix_ch + 7'd1;
                end
            end

            // m1: Issue PFB BRAM & NCO ROM reads (phase_ram writeback happens in parallel)
            if (m0_vld) begin
                m1_vld      <= 1'b1;
                m1_ch       <= m0_ch;
                m1_lane     <= m0_cword[26:24];
                m1_wr_ptr   <= m0_wr_ptr;
                m1_nt       <= m0_nt;
                m1_fire     <= m0_fire;
                m1_pfb_word <= pfb_mem[{m0_pp, m0_cword[33:27]}];
                m1_nco_sc   <= nco_lut[m0_ph[23:14]];
            end

            // Frame completion from coarse PFB (takes priority on back-to-back q==127 edge)
            if (!acq_en && !mix_act) begin
                dec_cnt <= 8'd0;
            end
            if (acq_en && !clear_hist && s_pfb_valid && s_pfb_last) begin
                pfb_wr_pp  <= ~pfb_wr_pp;
                mix_pp     <= pfb_wr_pp;
                mix_act    <= 1'b1;
                mix_ch     <= 7'd0;
                wr_ptr     <= wr_ptr + 6'd1;
                mix_wr_ptr <= wr_ptr + 6'd1;
                mix_lat_nt <= eff_n_tones;
                if (dec_cnt + 8'd1 >= eff_dec) begin
                    dec_cnt      <= 8'd0;
                    mix_fire_fir <= 1'b1;
                end else begin
                    dec_cnt      <= dec_cnt + 8'd1;
                    mix_fire_fir <= 1'b0;
                end
            end

            // m2: BRAM output register (breaks BRAM -> mux/DSP path at 384 MHz)
            if (m1_vld) begin
                m2_vld      <= 1'b1;
                m2_ch       <= m1_ch;
                m2_lane     <= m1_lane;
                m2_wr_ptr   <= m1_wr_ptr;
                m2_nt       <= m1_nt;
                m2_fire     <= m1_fire;
                m2_pfb_word <= m1_pfb_word;
                m2_nco_sc   <= m1_nco_sc;
            end

            // m3: 8:1 bin mux & operand register
            if (m2_vld) begin
                m3_vld    <= 1'b1;
                m3_ch     <= m2_ch;
                m3_wr_ptr <= m2_wr_ptr;
                m3_nt     <= m2_nt;
                m3_fire   <= m2_fire;
                m3_nco_sc <= m2_nco_sc;
                m3_yr     <= $signed(m2_pfb_word[m2_lane*36 +: 18]);
                m3_yi     <= $signed(m2_pfb_word[m2_lane*36 + 18 +: 18]);
            end

            // m4: 4 x DSP48E2 complex multiply
            if (m3_vld) begin
                m4_vld    <= 1'b1;
                m4_ch     <= m3_ch;
                m4_wr_ptr <= m3_wr_ptr;
                m4_nt     <= m3_nt;
                m4_fire   <= m3_fire;
                p_rr      <= m3_yr * $signed(m3_nco_sc[15:0]);
                p_ii      <= m3_yi * $signed(m3_nco_sc[31:16]);
                p_ri      <= m3_yr * $signed(m3_nco_sc[31:16]);
                p_ir      <= m3_yi * $signed(m3_nco_sc[15:0]);
            end

            // m5: Combine & write to circular history bank (wr_bank = m5_wr_ptr[3:0])
            if (m4_vld) begin
                logic signed [35:0] ci, cq;
                ci        = p_rr - p_ii;
                cq        = p_ri + p_ir;
                m5_vld    <= 1'b1;
                m5_ch     <= m4_ch;
                m5_wr_ptr <= m4_wr_ptr;
                m5_nt     <= m4_nt;
                m5_fire   <= m4_fire;
                m5_mi     <= ci[35:15];
                m5_mq     <= cq[35:15];
            end

            // Trigger Stage 2 FIR right after the last channel of the decimated frame writes to BRAM
            if (m5_vld && m5_fire) begin
                fir_act      <= 1'b1;
                fir_ch       <= 7'd0;
                fir_half     <= 1'b0;
                fir_base_ptr <= m5_wr_ptr;
                fir_lat_nt   <= m5_nt;
            end

            // -----------------------------------------------------------------
            // Stage 2: 16-Bank Parallel 32-Tap FIR (2 clocks per resonator)
            // -----------------------------------------------------------------
            if (fir_act) begin
                f1_vld  <= 1'b1;
                f1_ch   <= fir_ch;
                f1_half <= fir_half;
                f1_nt   <= fir_lat_nt;
                f1_last <= fir_half && ({1'b0, fir_ch} + 8'd1 == fir_lat_nt);
                for (int k = 0; k < 16; k = k + 1) begin
                    f1_coeff[k] <= bank_coeff[k];
                end

                if (!fir_half) begin
                    fir_half <= 1'b1;
                end else begin
                    fir_half <= 1'b0;
                    if ({1'b0, fir_ch} + 8'd1 >= fir_lat_nt) begin
                        fir_act <= 1'b0;
                    end else begin
                        fir_ch <= fir_ch + 7'd1;
                    end
                end
            end

            // f2: BRAM DOA_REG alignment
            if (f1_vld) begin
                f2_vld  <= 1'b1;
                f2_ch   <= f1_ch;
                f2_half <= f1_half;
                f2_last <= f1_last;
                f2_nt   <= f1_nt;
                for (int k = 0; k < 16; k = k + 1) begin
                    f2_xi[k]    <= $signed(bank_rd_i[k]);
                    f2_xq[k]    <= $signed(bank_rd_q[k]);
                    f2_coeff[k] <= f1_coeff[k];
                end
            end

            // f3: 16 parallel complex multiplies (32 x DSP48E2)
            if (f2_vld) begin
                f3_vld  <= 1'b1;
                f3_ch   <= f2_ch;
                f3_half <= f2_half;
                f3_last <= f2_last;
                f3_nt   <= f2_nt;
                for (int k = 0; k < 16; k = k + 1) begin
                    f3_pi[k] <= f2_xi[k] * f2_coeff[k];
                    f3_pq[k] <= f2_xq[k] * f2_coeff[k];
                end
            end

            // f4: Adder tree level 1 (16 -> 8)
            if (f3_vld) begin
                f4_vld  <= 1'b1;
                f4_ch   <= f3_ch;
                f4_half <= f3_half;
                f4_last <= f3_last;
                f4_nt   <= f3_nt;
                for (int k = 0; k < 8; k = k + 1) begin
                    f4_si[k] <= f3_pi[2*k] + f3_pi[2*k+1];
                    f4_sq[k] <= f3_pq[2*k] + f3_pq[2*k+1];
                end
            end

            // f5: Adder tree level 2 (8 -> 4)
            if (f4_vld) begin
                f5_vld  <= 1'b1;
                f5_ch   <= f4_ch;
                f5_half <= f4_half;
                f5_last <= f4_last;
                f5_nt   <= f4_nt;
                for (int k = 0; k < 4; k = k + 1) begin
                    f5_si[k] <= f4_si[2*k] + f4_si[2*k+1];
                    f5_sq[k] <= f4_sq[2*k] + f4_sq[2*k+1];
                end
            end

            // f6: Adder tree level 3 (4 -> 2)
            if (f5_vld) begin
                f6_vld  <= 1'b1;
                f6_ch   <= f5_ch;
                f6_half <= f5_half;
                f6_last <= f5_last;
                f6_nt   <= f5_nt;
                for (int k = 0; k < 2; k = k + 1) begin
                    f6_si[k] <= f5_si[2*k] + f5_si[2*k+1];
                    f6_sq[k] <= f5_sq[2*k] + f5_sq[2*k+1];
                end
            end

            // f7: Combine half=0 + half=1 into full 32-tap 48-bit accumulator
            if (f6_vld) begin
                logic signed [47:0] half_i, half_q;
                half_i = {{7{f6_si[0][40]}}, f6_si[0]} + {{7{f6_si[1][40]}}, f6_si[1]};
                half_q = {{7{f6_sq[0][40]}}, f6_sq[0]} + {{7{f6_sq[1][40]}}, f6_sq[1]};
                if (!f6_half) begin
                    sum_lo_i <= half_i;
                    sum_lo_q <= half_q;
                end else begin
                    f7_vld   <= 1'b1;
                    f7_ch    <= f6_ch;
                    f7_last  <= f6_last;
                    f7_nt    <= f6_nt;
                    f7_acc_i <= sum_lo_i + half_i;
                    f7_acc_q <= sum_lo_q + half_q;
                end
            end

            // f8: Round + saturate to int32 and emit
            if (f7_vld) begin
                logic [32:0] ri, rq;
                ri = round_sat_s32(f7_acc_i);
                rq = round_sat_s32(f7_acc_q);
                m_fast_valid      <= 1'b1;
                m_fast_last       <= f7_last;
                m_fast_tone_id    <= f7_ch;
                m_fast_i          <= ri[31:0];
                m_fast_q          <= rq[31:0];
                m_fast_sample_idx <= sample_idx;
                m_fast_n_tones    <= f7_nt;
                if (ri[32] || rq[32]) begin
                    sat_inc_r <= 1'b1;
                end
                if (f7_last) begin
                    sample_idx <= sample_idx + 64'd1;
                end
            end
        end
    end
endmodule
`default_nettype wire
