`timescale 1ns / 1ps
`default_nettype none
// Single-stage Radix-2 DIF SDF Butterfly (width W, delay D = 2^(S-1))
module t510_r2sdf_stage #(
    parameter integer W       = 18,
    parameter integer LOG2_D  = 6,       // D = 64, 32, 16, 8, 4, 2, 1
    parameter integer TW_STEP = 1,       // Stride into 64-entry W_128 ROM (1, 2, 4, 8, 16, 32, 0)
    parameter string  ROM_DIR = "rtl/r3_rom"
) (
    input  wire                 clk,
    input  wire                 rst,
    input  wire                 in_valid,
    input  wire [6:0]           in_cnt,  // 0..127 aligned to frame start
    input  wire signed [W-1:0]  in_re,
    input  wire signed [W-1:0]  in_im,

    output reg                  out_valid,
    (* MAX_FANOUT = 8 *) output reg [6:0] out_cnt,
    output reg  signed [W-1:0]  out_re,
    output reg  signed [W-1:0]  out_im
);
    localparam integer D = (1 << LOG2_D);
    localparam integer PW = (LOG2_D > 0) ? LOG2_D : 1;

    (* rom_style = "distributed" *) reg [31:0] tw_rom [0:63];
    initial begin
        $readmemh({ROM_DIR, "/tw128.mem"}, tw_rom);
    end

    // Shift register / circular delay buffer of depth D
    reg signed [W-1:0] dly_re [0:D-1];
    reg signed [W-1:0] dly_im [0:D-1];
    wire [PW-1:0] dptr = (LOG2_D > 0) ? in_cnt[PW-1:0] : 1'b0;
    wire          phase = in_cnt[LOG2_D]; // 0 = fill/drain diff, 1 = butterfly

    reg signed [W-1:0] bf_re, bf_im;
    reg                bf_vld;
    reg                bf_mul;
    reg [5:0]          bf_tw_idx;
    reg [6:0] bf_cnt;

    generate
        if (LOG2_D >= 2) begin : g_sync_dly
            // Stage 0: Synchronous delay-line read (breaks RAMS64E -> CARRY8 -> RAMS64E path)
            // Safe because D >= 4 guarantees rd_ptr(t) != wr_ptr(t-1)
            reg signed [W-1:0] old_re_r, old_im_r;
            reg signed [W-1:0] in_re_d1, in_im_d1;
            reg                in_vld_d1;
            reg [6:0]          in_cnt_d1;
            reg [PW-1:0]       dptr_d1;
            reg                phase_d1;

            wire signed [W:0] sum_re  = old_re_r + in_re_d1;
            wire signed [W:0] sum_im  = old_im_r + in_im_d1;
            wire signed [W:0] diff_re = old_re_r - in_re_d1;
            wire signed [W:0] diff_im = old_im_r - in_im_d1;

            always_ff @(posedge clk) begin
                old_re_r  <= dly_re[dptr];
                old_im_r  <= dly_im[dptr];
                in_re_d1  <= in_re;
                in_im_d1  <= in_im;
                in_vld_d1 <= rst ? 1'b0 : in_valid;
                in_cnt_d1 <= in_cnt;
                dptr_d1   <= dptr;
                phase_d1  <= phase;

                if (rst) begin
                    bf_vld <= 1'b0;
                end else if (in_vld_d1) begin
                    if (!phase_d1) begin
                        dly_re[dptr_d1] <= in_re_d1;
                        dly_im[dptr_d1] <= in_im_d1;
                        bf_re           <= old_re_r;
                        bf_im           <= old_im_r;
                        bf_mul          <= 1'b1;
                        bf_tw_idx       <= (dptr_d1 * TW_STEP) & 6'h3F;
                    end else begin
                        dly_re[dptr_d1] <= diff_re[W:1];
                        dly_im[dptr_d1] <= diff_im[W:1];
                        bf_re           <= sum_re[W:1];
                        bf_im           <= sum_im[W:1];
                        bf_mul          <= 1'b0;
                        bf_tw_idx       <= 6'd0;
                    end
                    bf_vld <= 1'b1;
                    bf_cnt <= in_cnt_d1;
                end else begin
                    bf_vld <= 1'b0;
                end
            end
        end else begin : g_comb_dly
            wire signed [W-1:0] old_re = dly_re[dptr];
            wire signed [W-1:0] old_im = dly_im[dptr];

            wire signed [W:0] sum_re  = old_re + in_re;
            wire signed [W:0] sum_im  = old_im + in_im;
            wire signed [W:0] diff_re = old_re - in_re;
            wire signed [W:0] diff_im = old_im - in_im;

            always_ff @(posedge clk) begin
                if (rst) begin
                    bf_vld <= 1'b0;
                end else if (in_valid) begin
                    if (!phase) begin
                        dly_re[dptr] <= in_re;
                        dly_im[dptr] <= in_im;
                        bf_re        <= old_re;
                        bf_im        <= old_im;
                        bf_mul       <= 1'b1;
                        bf_tw_idx    <= (dptr * TW_STEP) & 6'h3F;
                    end else begin
                        dly_re[dptr] <= diff_re[W:1];
                        dly_im[dptr] <= diff_im[W:1];
                        bf_re        <= sum_re[W:1];
                        bf_im        <= sum_im[W:1];
                        bf_mul       <= 1'b0;
                        bf_tw_idx    <= 6'd0;
                    end
                    bf_vld <= 1'b1;
                    bf_cnt <= in_cnt;
                end else begin
                    bf_vld <= 1'b0;
                end
            end
        end
    endgenerate

    // Twiddle multiply (pipelined 2 cycles) — zero-DSP for TW_STEP==0 & TW_STEP==32 (W^0=1, W^32=-j),
    // and native DSP48E2 CE gating (if m1_mul) on all other stages (cuts DSP switching power by 50%)
    generate
        if (TW_STEP == 0) begin : g_no_tw
            always_ff @(posedge clk) begin
                out_valid <= rst ? 1'b0 : bf_vld;
                out_cnt   <= bf_cnt;
                out_re    <= bf_re;
                out_im    <= bf_im;
            end
        end else if (TW_STEP == 32) begin : g_tw_negj
            // Exact trivial multiply by W^0=1 or W^32=-j (2-cycle pipeline matched, 0 DSPs!)
            reg signed [W-1:0] s1_re, s1_im, s2_re, s2_im;
            reg                s1_vld, s2_vld;
            reg [6:0]          s1_cnt, s2_cnt;
            always_ff @(posedge clk) begin
                s1_vld <= rst ? 1'b0 : bf_vld;
                s1_cnt <= bf_cnt;
                if (bf_mul && bf_tw_idx[5]) begin
                    s1_re <= bf_im;
                    s1_im <= -bf_re;
                end else begin
                    s1_re <= bf_re;
                    s1_im <= bf_im;
                end
                s2_vld <= rst ? 1'b0 : s1_vld;
                s2_cnt <= s1_cnt;
                s2_re  <= s1_re;
                s2_im  <= s1_im;

                out_valid <= rst ? 1'b0 : s2_vld;
                out_cnt   <= s2_cnt;
                out_re    <= s2_re;
                out_im    <= s2_im;
            end
        end else if (TW_STEP == 16) begin : g_tw16_2dsp
            // Exact 2-DSP multiply for W^0=1, W^16=(1-j)/sqrt2, W^32=-j, W^48=(-1-j)/sqrt2
            localparam signed [15:0] INV_SQRT2 = 16'sd23170;
            reg signed [W-1:0]  m1_re, m1_im;
            reg signed [W:0]    m1_sum, m1_diff;
            reg                 m1_vld, m1_mul;
            reg [1:0]           m1_quad;
            reg [6:0]           m1_cnt;

            reg signed [W+16:0] p_sum, p_diff;
            reg signed [W-1:0]  m2_re, m2_im;
            reg                 m2_vld, m2_mul;
            reg [1:0]           m2_quad;
            reg [6:0]           m2_cnt;

            always_ff @(posedge clk) begin
                m1_vld  <= rst ? 1'b0 : bf_vld;
                m1_mul  <= bf_mul;
                m1_quad <= bf_tw_idx[5:4];
                m1_cnt  <= bf_cnt;
                m1_re   <= bf_re;
                m1_im   <= bf_im;
                if (bf_vld && bf_mul && bf_tw_idx[4]) begin
                    m1_sum  <= bf_re + bf_im;
                    m1_diff <= bf_im - bf_re;
                end

                m2_vld  <= rst ? 1'b0 : m1_vld;
                m2_mul  <= m1_mul;
                m2_quad <= m1_quad;
                m2_cnt  <= m1_cnt;
                m2_re   <= m1_re;
                m2_im   <= m1_im;
                if (m1_vld && m1_mul && m1_quad[0]) begin
                    p_sum  <= m1_sum  * INV_SQRT2;
                    p_diff <= m1_diff * INV_SQRT2;
                end

                out_valid <= rst ? 1'b0 : m2_vld;
                out_cnt   <= m2_cnt;
                if (!m2_mul || m2_quad == 2'd0) begin
                    out_re <= m2_re;
                    out_im <= m2_im;
                end else if (m2_quad == 2'd2) begin
                    out_re <= m2_im;
                    out_im <= -m2_re;
                end else if (m2_quad == 2'd1) begin
                    // (re + j*im)*(1 - j)/sqrt2 = ((re+im) + j*(im-re))/sqrt2
                    out_re <= p_sum[W+14:15];
                    out_im <= p_diff[W+14:15];
                end else begin
                    // (re + j*im)*(-1 - j)/sqrt2 = ((im-re) - j*(re+im))/sqrt2
                    out_re <= p_diff[W+14:15];
                    out_im <= -p_sum[W+14:15];
                end
            end
        end else begin : g_tw
            reg signed [W-1:0]  m1_re, m1_im;
            reg signed [W-1:0]  m1_tw_re, m1_tw_im;
            reg signed [15:0]   m1_wr, m1_wi;
            reg                 m1_vld, m1_mul;
            reg [6:0] m1_cnt;

            reg signed [W+16:0] p_rr, p_ii, p_ri, p_ir;
            reg signed [W-1:0]  m2_re, m2_im;
            reg                 m2_vld, m2_mul;
            reg [6:0] m2_cnt;

            always_ff @(posedge clk) begin
                m1_vld <= rst ? 1'b0 : bf_vld;
                m1_mul <= bf_mul;
                m1_cnt <= bf_cnt;
                m1_re  <= bf_re;
                m1_im  <= bf_im;
                if (bf_vld && bf_mul) begin
                    m1_tw_re <= bf_re;
                    m1_tw_im <= bf_im;
                    m1_wr    <= $signed(tw_rom[bf_tw_idx][15:0]);
                    m1_wi    <= $signed(tw_rom[bf_tw_idx][31:16]);
                end

                m2_vld <= rst ? 1'b0 : m1_vld;
                m2_mul <= m1_mul;
                m2_cnt <= m1_cnt;
                m2_re  <= m1_re;
                m2_im  <= m1_im;
                if (m1_vld && m1_mul) begin
                    p_rr <= m1_tw_re * m1_wr;
                    p_ii <= m1_tw_im * m1_wi;
                    p_ri <= m1_tw_re * m1_wi;
                    p_ir <= m1_tw_im * m1_wr;
                end

                out_valid <= rst ? 1'b0 : m2_vld;
                out_cnt   <= m2_cnt;
                if (m2_mul) begin
                    logic signed [W+17:0] cr, ci;
                    cr = p_rr - p_ii;
                    ci = p_ri + p_ir;
                    out_re <= cr[W+14:15];
                    out_im <= ci[W+14:15];
                end else begin
                    out_re <= m2_re;
                    out_im <= m2_im;
                end
            end
        end
    endgenerate
endmodule

// 128-point Complex DIF SDF FFT (7 stages + bit-reversal to natural order)
(* KEEP_HIERARCHY = "TRUE" *) module t510_fft128_sdf #(
    parameter integer W       = 18,
    parameter string  ROM_DIR = "rtl/r3_rom"
) (
    input  wire                 clk,
    input  wire                 rst,
    input  wire                 in_valid,
    input  wire [6:0]           in_cnt,
    input  wire signed [W-1:0]  in_re,
    input  wire signed [W-1:0]  in_im,

    output reg                  out_valid,
    output reg  [6:0]           out_k,      // Natural order 0..127
    output reg  signed [W-1:0]  out_re,
    output reg  signed [W-1:0]  out_im
);
    // Notice: each stage shifts output frame start by D + pipe_lat!
    // We simply maintain a local 7-bit phase counter per stage synchronized to frame start.
    // Even cleaner: track frame_start pulse alongside data so stage counters never drift!
    wire                v0 = in_valid;
    wire [6:0]          c0 = in_cnt;
    wire signed [W-1:0] r0 = in_re, i0 = in_im;

    wire                v1, v2, v3, v4, v5, v6, v7;
    wire [6:0]          c1, c2, c3, c4, c5, c6, c7;
    wire signed [W-1:0] r1, r2, r3, r4, r5, r6, r7;
    wire signed [W-1:0] i1, i2, i3, i4, i5, i6, i7;

    // Stage 6 (D=64): output starts at in_cnt=64 (phase=1), so next stage's cnt = (c1 - 64) & 127!
    // Each stage LOG2_D only inspects bits [LOG2_D:0] of in_cnt; subtracting 64+32+...+2^(LOG2_D+1)
    // does not alter bits [LOG2_D:0], so c0 passes directly with ZERO inter-stage logic!
    // Total delay offset across all 7 stages is 64+32+16+8+4+2+1 = 127 -> raw_idx = (c7 - 127) = c7 + 1.
    t510_r2sdf_stage #(.W(W), .LOG2_D(6), .TW_STEP(1),  .ROM_DIR(ROM_DIR)) u_s6 (.clk(clk), .rst(rst), .in_valid(v0), .in_cnt(c0), .in_re(r0), .in_im(i0), .out_valid(v1), .out_cnt(c1), .out_re(r1), .out_im(i1));
    t510_r2sdf_stage #(.W(W), .LOG2_D(5), .TW_STEP(2),  .ROM_DIR(ROM_DIR)) u_s5 (.clk(clk), .rst(rst), .in_valid(v1), .in_cnt(c1), .in_re(r1), .in_im(i1), .out_valid(v2), .out_cnt(c2), .out_re(r2), .out_im(i2));
    t510_r2sdf_stage #(.W(W), .LOG2_D(4), .TW_STEP(4),  .ROM_DIR(ROM_DIR)) u_s4 (.clk(clk), .rst(rst), .in_valid(v2), .in_cnt(c2), .in_re(r2), .in_im(i2), .out_valid(v3), .out_cnt(c3), .out_re(r3), .out_im(i3));
    t510_r2sdf_stage #(.W(W), .LOG2_D(3), .TW_STEP(8),  .ROM_DIR(ROM_DIR)) u_s3 (.clk(clk), .rst(rst), .in_valid(v3), .in_cnt(c3), .in_re(r3), .in_im(i3), .out_valid(v4), .out_cnt(c4), .out_re(r4), .out_im(i4));
    t510_r2sdf_stage #(.W(W), .LOG2_D(2), .TW_STEP(16), .ROM_DIR(ROM_DIR)) u_s2 (.clk(clk), .rst(rst), .in_valid(v4), .in_cnt(c4), .in_re(r4), .in_im(i4), .out_valid(v5), .out_cnt(c5), .out_re(r5), .out_im(i5));
    t510_r2sdf_stage #(.W(W), .LOG2_D(1), .TW_STEP(32), .ROM_DIR(ROM_DIR)) u_s1 (.clk(clk), .rst(rst), .in_valid(v5), .in_cnt(c5), .in_re(r5), .in_im(i5), .out_valid(v6), .out_cnt(c6), .out_re(r6), .out_im(i6));
    t510_r2sdf_stage #(.W(W), .LOG2_D(0), .TW_STEP(0),  .ROM_DIR(ROM_DIR)) u_s0 (.clk(clk), .rst(rst), .in_valid(v6), .in_cnt(c6), .in_re(r6), .in_im(i6), .out_valid(v7), .out_cnt(c7), .out_re(r7), .out_im(i7));

    wire [6:0] raw_idx = c7 + 7'd1;
    wire [6:0] bitrev_k = {raw_idx[0], raw_idx[1], raw_idx[2], raw_idx[3], raw_idx[4], raw_idx[5], raw_idx[6]};

    // Wait 127 cycles for pipeline fill before enabling ping-pong write
    reg [7:0]  fill_cnt = 8'd0;
    reg        wr_pp    = 1'b0;
    reg        rd_act   = 1'b0;
    reg        rd_pp    = 1'b0;
    reg [6:0]  rd_k     = 7'd0;

    (* ram_style = "distributed" *) reg [2*W-1:0] reorder_mem [0:255];

    always_ff @(posedge clk) begin
        if (rst) begin
            fill_cnt  <= 8'd0;
            wr_pp     <= 1'b0;
            rd_act    <= 1'b0;
            rd_pp     <= 1'b0;
            rd_k      <= 7'd0;
            out_valid <= 1'b0;
        end else begin
            // Read side first so a new frame ending on the same cycle overrides rd_act/rd_k cleanly
            if (rd_act) begin
                {out_im, out_re} <= reorder_mem[{rd_pp, rd_k}];
                out_valid <= 1'b1;
                out_k     <= rd_k;
                if (rd_k == 7'd127)
                    rd_act <= 1'b0;
                else
                    rd_k <= rd_k + 7'd1;
            end else begin
                out_valid <= 1'b0;
            end

            if (v7) begin
                if (fill_cnt < 8'd127) begin
                    fill_cnt <= fill_cnt + 8'd1;
                end else begin
                    reorder_mem[{wr_pp, bitrev_k}] <= {i7, r7};
                    if (raw_idx == 7'd127) begin
                        rd_act <= 1'b1;
                        rd_pp  <= wr_pp;
                        rd_k   <= 7'd0;
                        wr_pp  <= ~wr_pp;
                    end
                end
            end
        end
    end
endmodule
`default_nettype wire
