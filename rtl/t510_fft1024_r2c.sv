`timescale 1ns / 1ps
`default_nettype none
// Stage R3: 1024-pt Complex SSR=8 FFT (Radix-8 DIF + W_1024 Twiddle + 8x 128-pt SDF)
//           + Real-to-Complex Unpack (2048-pt Real FFT positive bins Y[0..1023])
//           + 2x-Oversampling Frame-Parity Sign Flip (-1)^(m*k)
module t510_fft1024_r2c #(
    parameter string ROM_DIR = "rtl/r3_rom"
) (
    input  wire                 clk,
    input  wire                 rst,
    input  wire                 s_valid,
    input  wire                 s_frame_start,
    input  wire                 s_frame_parity,
    input  wire [6:0]           s_t_idx,
    input  wire signed [15:0]   s_z_re [0:7],
    input  wire signed [15:0]   s_z_im [0:7],

    // 8 unpacked complex bins/clk: Y[8*m_q_idx + r], r=0..7 (128 clks/frame = 1024 bins)
    output reg                  m_valid,
    output reg                  m_frame_last,
    output reg  [6:0]           m_q_idx,
    output reg  signed [17:0]   m_y_re [0:7],
    output reg  signed [17:0]   m_y_im [0:7]
);
    localparam signed [15:0] INV_SQRT2 = 16'sd23170;
    localparam signed [15:0] NEG_INV_SQRT2 = -INV_SQRT2; // round(32768 / sqrt(2))

    // =========================================================================
    // 1. Pipelined 8-point Radix-8 DIF DFT (4 pipeline stages, /8 total scale)
    // =========================================================================
    // Stage R1: a_i = (x_i + x_{i+4})/2, b_i = (x_i - x_{i+4})/2
    reg                r1_vld;
    reg [6:0]          r1_t;
    reg signed [16:0]  a_re [0:3], a_im [0:3];
    reg signed [16:0]  b_re [0:3], b_im [0:3];

    always_ff @(posedge clk) begin
        r1_vld <= rst ? 1'b0 : s_valid;
        r1_t   <= s_t_idx;
        for (int i = 0; i < 4; i = i + 1) begin
            a_re[i] <= s_z_re[i] + s_z_re[i+4];
            a_im[i] <= s_z_im[i] + s_z_im[i+4];
            b_re[i] <= s_z_re[i] - s_z_re[i+4];
            b_im[i] <= s_z_im[i] - s_z_im[i+4];
        end
    end

    // Stage R2a: Pre-add register for W_8^1 / W_8^3 (splits 7-level DSP48E2 pre-add+mult at 384 MHz)
    reg                r2a_vld;
    reg [6:0]          r2a_t;
    reg signed [16:0]  r2a_ar [0:3], r2a_ai [0:3];
    reg signed [16:0]  r2a_br0, r2a_bi0, r2a_br2, r2a_bi2;
    reg signed [17:0]  r2a_s1r, r2a_s1i, r2a_s3r, r2a_s3i;

    always_ff @(posedge clk) begin
        r2a_vld <= rst ? 1'b0 : r1_vld;
        r2a_t   <= r1_t;
        for (int i = 0; i < 4; i = i + 1) begin
            r2a_ar[i] <= a_re[i];
            r2a_ai[i] <= a_im[i];
        end
        r2a_br0 <= b_re[0];
        r2a_bi0 <= b_im[0];
        r2a_br2 <=  b_im[2];
        r2a_bi2 <= -b_re[2];
        // b1 * (1-j)/sqrt2: re = (br+bi)/sqrt2, im = (bi-br)/sqrt2
        r2a_s1r <= $signed({b_re[1][16], b_re[1]}) + $signed({b_im[1][16], b_im[1]});
        r2a_s1i <= $signed({b_im[1][16], b_im[1]}) - $signed({b_re[1][16], b_re[1]});
        // b3 * (-1-j)/sqrt2: re = (bi-br)/sqrt2, im = (-br-bi)/sqrt2
        r2a_s3r <= $signed({b_im[3][16], b_im[3]}) - $signed({b_re[3][16], b_re[3]});
        r2a_s3i <= $signed({b_re[3][16], b_re[3]}) + $signed({b_im[3][16], b_im[3]});
    end

    // Stage R2b: Apply W_8^i multiply to registered pre-sums (clean FF -> DSP48E2)
    reg                r2_vld;
    reg [6:0]          r2_t;
    reg signed [16:0]  r2_ar [0:3], r2_ai [0:3];
    reg signed [16:0]  r2_br0, r2_bi0, r2_br2, r2_bi2;
    reg signed [33:0]  p_b1r, p_b1i, p_b3r, p_b3i;

    always_ff @(posedge clk) begin
        r2_vld <= rst ? 1'b0 : r2a_vld;
        r2_t   <= r2a_t;
        for (int i = 0; i < 4; i = i + 1) begin
            r2_ar[i] <= r2a_ar[i];
            r2_ai[i] <= r2a_ai[i];
        end
        r2_br0 <= r2a_br0;
        r2_bi0 <= r2a_bi0;
        r2_br2 <= r2a_br2;
        r2_bi2 <= r2a_bi2;
        p_b1r  <= r2a_s1r * INV_SQRT2;
        p_b1i  <= r2a_s1i * INV_SQRT2;
        p_b3r  <= r2a_s3r * INV_SQRT2;
        p_b3i  <= r2a_s3i * NEG_INV_SQRT2;
    end

    // Stage R3: Second 4-pt butterfly layer
    reg                r3_vld;
    reg [6:0]          r3_t;
    reg signed [17:0]  c_re [0:3], c_im [0:3];
    reg signed [17:0]  d_re [0:3], d_im [0:3];

    wire signed [16:0] b1r = p_b1r[31:15];
    wire signed [16:0] b1i = p_b1i[31:15];
    wire signed [16:0] b3r = p_b3r[31:15];
    wire signed [16:0] b3i = p_b3i[31:15];

    always_ff @(posedge clk) begin
        r3_vld <= rst ? 1'b0 : r2_vld;
        r3_t   <= r2_t;
        c_re[0] <= r2_ar[0] + r2_ar[2];
        c_im[0] <= r2_ai[0] + r2_ai[2];
        c_re[1] <= r2_ar[1] + r2_ar[3];
        c_im[1] <= r2_ai[1] + r2_ai[3];
        c_re[2] <= r2_ar[0] - r2_ar[2];
        c_im[2] <= r2_ai[0] - r2_ai[2];
        // c3 = -j * (a1 - a3)
        c_re[3] <=  (r2_ai[1] - r2_ai[3]);
        c_im[3] <= -(r2_ar[1] - r2_ar[3]);

        d_re[0] <= r2_br0 + r2_br2;
        d_im[0] <= r2_bi0 + r2_bi2;
        d_re[1] <= b1r + b3r;
        d_im[1] <= b1i + b3i;
        d_re[2] <= r2_br0 - r2_br2;
        d_im[2] <= r2_bi0 - r2_bi2;
        // d3 = -j * (b1' - b3')
        d_re[3] <=  (b1i - b3i);
        d_im[3] <= -(b1r - b3r);
    end

    // Stage R4: Final Radix-8 outputs U[0..7] (scaled by /2 -> 18-bit signed) + read W_1024 ROM
    (* rom_style = "block" *) reg [223:0] tw1024_rom [0:127];
    initial begin
        $readmemh({ROM_DIR, "/tw1024.mem"}, tw1024_rom);
    end

    reg                r4_vld;
    reg [6:0]          r4_t;
    reg signed [17:0]  u_re [0:7], u_im [0:7];
    reg [223:0]        r4_tw;

    always_ff @(posedge clk) begin
        r4_vld  <= rst ? 1'b0 : r3_vld;
        r4_t    <= r3_t;
        r4_tw   <= tw1024_rom[r3_t];
        u_re[0] <= (c_re[0] + c_re[1]) >>> 1; u_im[0] <= (c_im[0] + c_im[1]) >>> 1;
        u_re[4] <= (c_re[0] - c_re[1]) >>> 1; u_im[4] <= (c_im[0] - c_im[1]) >>> 1;
        u_re[2] <= (c_re[2] + c_re[3]) >>> 1; u_im[2] <= (c_im[2] + c_im[3]) >>> 1;
        u_re[6] <= (c_re[2] - c_re[3]) >>> 1; u_im[6] <= (c_im[2] - c_im[3]) >>> 1;
        u_re[1] <= (d_re[0] + d_re[1]) >>> 1; u_im[1] <= (d_im[0] + d_im[1]) >>> 1;
        u_re[5] <= (d_re[0] - d_re[1]) >>> 1; u_im[5] <= (d_im[0] - d_im[1]) >>> 1;
        u_re[3] <= (d_re[2] + d_re[3]) >>> 1; u_im[3] <= (d_im[2] + d_im[3]) >>> 1;
        u_re[7] <= (d_re[2] - d_re[3]) >>> 1; u_im[7] <= (d_im[2] - d_im[3]) >>> 1;
    end

    // =========================================================================
    // 2. Inter-Stage Twiddle Multiply W_1024^(r*t) for r=1..7 (2 cycles)
    // =========================================================================
    reg                t1_vld, t2_vld;
    reg [6:0]          t1_t;
    (* DONT_TOUCH = "TRUE" *) reg [6:0] t2_t [0:7];
    reg signed [17:0]  t1_u0r, t1_u0i;
    reg signed [34:0]  tw_rr [1:7], tw_ii [1:7], tw_ri [1:7], tw_ir [1:7];
    reg signed [17:0]  utw_re [0:7], utw_im [0:7];

    always_ff @(posedge clk) begin
        t1_vld <= rst ? 1'b0 : r4_vld;
        t1_t   <= r4_t;
        t1_u0r <= u_re[0];
        t1_u0i <= u_im[0];
        for (int i = 1; i < 8; i = i + 1) begin
            logic signed [15:0] wr, wi;
            wr = $signed(r4_tw[(i-1)*32 +: 16]);
            wi = $signed(r4_tw[(i-1)*32 + 16 +: 16]);
            tw_rr[i] <= u_re[i] * wr;
            tw_ii[i] <= u_im[i] * wi;
            tw_ri[i] <= u_re[i] * wi;
            tw_ir[i] <= u_im[i] * wr;
        end

        t2_vld    <= rst ? 1'b0 : t1_vld;
        for (int i = 0; i < 8; i = i + 1) t2_t[i] <= t1_t;
        utw_re[0] <= t1_u0r;
        utw_im[0] <= t1_u0i;
        for (int i = 1; i < 8; i = i + 1) begin
            logic signed [35:0] cr, ci;
            cr = tw_rr[i] - tw_ii[i];
            ci = tw_ri[i] + tw_ir[i];
            utw_re[i] <= cr[32:15];
            utw_im[i] <= ci[32:15];
        end
    end

    // =========================================================================
    // 3. 8 Parallel 128-pt Complex SDF FFTs (Z[8*q + r], q=0..127 natural order)
    // =========================================================================
    wire [7:0]         f128_vld;
    wire [6:0]         f128_q [0:7];
    wire signed [17:0] f128_re [0:7], f128_im [0:7];

    genvar g;
    generate
        for (g = 0; g < 8; g = g + 1) begin : g_fft128
            t510_fft128_sdf #(.W(18), .ROM_DIR(ROM_DIR)) u_f128 (
                .clk      (clk),
                .rst      (rst),
                .in_valid (t2_vld),
                .in_cnt   (t2_t[g]),
                .in_re    (utw_re[g]),
                .in_im    (utw_im[g]),
                .out_valid(f128_vld[g]),
                .out_k    (f128_q[g]),
                .out_re   (f128_re[g]),
                .out_im   (f128_im[g])
            );
        end
    endgenerate

    // =========================================================================
    // 4. Real-to-Complex Unpack Ping-Pong RAM (8 banks x 256 x 36-bit)
    //    Reads Z[8q+r] and Z[(1024 - (8q+r)) & 1023] simultaneously!
    // =========================================================================
    // Use dual-port RAM per bank so bank 0 & bank 4 can serve both k and (1024-k) in 1 cycle
    (* rom_style = "block" *) reg [255:0] tw2048_rom [0:127];
    initial begin
        $readmemh({ROM_DIR, "/tw2048.mem"}, tw2048_rom);
    end

    reg       z_wr_pp    = 1'b0;
    reg       z_wr_par   = 1'b0;
    reg       u_rd_act   = 1'b0;
    reg       u_rd_pp    = 1'b0;
    reg       u_rd_par   = 1'b0;
    reg [6:0] u_rd_q     = 7'd0;

    wire [6:0] q_conj_r0 = (7'd0 - u_rd_q);
    wire [6:0] q_conj_rn = (7'd127 - u_rd_q);

    wire [35:0] zk_raw [0:7];
    wire [35:0] zb_out [0:7];
    wire [35:0] zc_raw [0:7];

    genvar zg;
    generate
        for (zg = 0; zg < 8; zg = zg + 1) begin : g_zmem
            (* ram_style = "block" *) reg [35:0] mem_a [0:255];
            (* ram_style = "block" *) reg [35:0] mem_b [0:255];
            reg [35:0] qa_r, qb_r, qa_r2, qb_r2;
            wire [6:0] rd_q_b = (zg == 0) ? q_conj_r0 : q_conj_rn;
            always_ff @(posedge clk) begin
                if (f128_vld[0]) begin
                    mem_a[{z_wr_pp, f128_q[0]}] <= {f128_im[zg], f128_re[zg]};
                    mem_b[{z_wr_pp, f128_q[0]}] <= {f128_im[zg], f128_re[zg]};
                end
                qa_r  <= mem_a[{u_rd_pp, u_rd_q}];
                qb_r  <= mem_b[{u_rd_pp, rd_q_b}];
                qa_r2 <= qa_r; // Enables native BRAM18E2 DOA_REG=1
                qb_r2 <= qb_r;
            end
            assign zk_raw[zg] = qa_r2;
            assign zb_out[zg] = qb_r2;
        end
    endgenerate
    assign zc_raw[0] = zb_out[0];
    assign zc_raw[1] = zb_out[7];
    assign zc_raw[2] = zb_out[6];
    assign zc_raw[3] = zb_out[5];
    assign zc_raw[4] = zb_out[4];
    assign zc_raw[5] = zb_out[3];
    assign zc_raw[6] = zb_out[2];
    assign zc_raw[7] = zb_out[1];

    reg [255:0] tw2k_word, tw2k_word_r2;
    reg        u1_vld, u1_par, u1a_vld, u1a_par;
    reg [6:0]  u1_q, u1a_q;

    always_ff @(posedge clk) begin
        if (rst) begin
            z_wr_pp  <= 1'b0;
            z_wr_par <= 1'b0;
            u_rd_act <= 1'b0;
            u_rd_pp  <= 1'b0;
            u_rd_par <= 1'b0;
            u_rd_q   <= 7'd0;
            u1_vld   <= 1'b0;
            u1a_vld  <= 1'b0;
        end else begin
            if (u_rd_act) begin
                if (u_rd_q == 7'd127)
                    u_rd_act <= 1'b0;
                else
                    u_rd_q <= u_rd_q + 7'd1;
            end
            if (f128_vld[0] && f128_q[0] == 7'd127) begin
                u_rd_act <= 1'b1;
                u_rd_pp  <= z_wr_pp;
                u_rd_par <= z_wr_par;
                u_rd_q   <= 7'd0;
                z_wr_pp  <= ~z_wr_pp;
                z_wr_par <= ~z_wr_par;
            end
            u1_vld       <= u_rd_act;
            u1_par       <= u_rd_par;
            u1_q         <= u_rd_q;
            tw2k_word    <= tw2048_rom[u_rd_q];
            u1a_vld      <= u1_vld;
            u1a_par      <= u1_par;
            u1a_q        <= u1_q;
            tw2k_word_r2 <= tw2k_word;
        end
    end

    // Stage U1b: Pre-adder & BRAM/ROM output pipeline register (breaks BRAM -> DSP path)
    reg                u1b_vld, u1b_par;
    reg [6:0]          u1b_q;
    reg signed [17:0]  u1b_er [0:7], u1b_ei [0:7], u1b_or [0:7], u1b_oi [0:7];
    reg [255:0]        u1b_tw2k;

    always_ff @(posedge clk) begin
        u1b_vld  <= rst ? 1'b0 : u1a_vld;
        u1b_par  <= u1a_par;
        u1b_q    <= u1a_q;
        u1b_tw2k <= tw2k_word_r2;
        for (int i = 0; i < 8; i = i + 1) begin
            logic signed [17:0] zkr, zki, zcr, zci;
            logic signed [18:0] er, ei, or_, oi_;
            zkr = $signed(zk_raw[i][17:0]);
            zki = $signed(zk_raw[i][35:18]);
            zcr = $signed(zc_raw[i][17:0]);
            zci = $signed(zc_raw[i][35:18]);
            er  = zkr + zcr;
            ei  = zki - zci;
            or_ =  (zki + zci);
            oi_ = -(zkr - zcr);
            u1b_er[i] <= er[18:1];
            u1b_ei[i] <= ei[18:1];
            u1b_or[i] <= or_[18:1];
            u1b_oi[i] <= oi_[18:1];
        end
    end

    // Stage U2: Multiply O * W_2048^k (clean FF -> DSP48E2)
    reg                u2_vld, u2_par;
    reg [6:0]          u2_q;
    reg signed [17:0]  e_re [0:7], e_im [0:7];
    reg signed [34:0]  o_rr [0:7], o_ii [0:7], o_ri [0:7], o_ir [0:7];

    always_ff @(posedge clk) begin
        u2_vld <= rst ? 1'b0 : u1b_vld;
        u2_par <= u1b_par;
        u2_q   <= u1b_q;
        for (int i = 0; i < 8; i = i + 1) begin
            logic signed [15:0] wr, wi;
            e_re[i] <= u1b_er[i];
            e_im[i] <= u1b_ei[i];
            wr = $signed(u1b_tw2k[i*32 +: 16]);
            wi = $signed(u1b_tw2k[i*32 + 16 +: 16]);
            o_rr[i] <= u1b_or[i] * wr;
            o_ii[i] <= u1b_oi[i] * wi;
            o_ri[i] <= u1b_or[i] * wi;
            o_ir[i] <= u1b_oi[i] * wr;
        end
    end

    // Stage U2b: Complex product combine (breaks DSP -> adder -> negator chain)
    reg                u2b_vld, u2b_par;
    reg [6:0]          u2b_q;
    reg signed [17:0]  u2b_er [0:7], u2b_ei [0:7], u2b_wr [0:7], u2b_wi [0:7];

    always_ff @(posedge clk) begin
        u2b_vld <= rst ? 1'b0 : u2_vld;
        u2b_par <= u2_par;
        u2b_q   <= u2_q;
        for (int i = 0; i < 8; i = i + 1) begin
            logic signed [35:0] wr_o, wi_o;
            wr_o = o_rr[i] - o_ii[i];
            wi_o = o_ri[i] + o_ir[i];
            u2b_er[i] <= e_re[i];
            u2b_ei[i] <= e_im[i];
            u2b_wr[i] <= $signed(wr_o[32:15]);
            u2b_wi[i] <= $signed(wi_o[32:15]);
        end
    end

    // Stage U3: Y[k] = E + W*O, apply (-1)^(m*k) parity flip for odd bins (i[0] == 1)
    always_ff @(posedge clk) begin
        m_valid      <= rst ? 1'b0 : u2b_vld;
        m_frame_last <= u2b_vld && (u2b_q == 7'd127);
        m_q_idx      <= u2b_q;
        for (int i = 0; i < 8; i = i + 1) begin
            logic signed [18:0] yr, yi;
            yr = u2b_er[i] + u2b_wr[i];
            yi = u2b_ei[i] + u2b_wi[i];
            if (u2b_par && i[0]) begin
                m_y_re[i] <= -yr[17:0];
                m_y_im[i] <= -yi[17:0];
            end else begin
                m_y_re[i] <= yr[17:0];
                m_y_im[i] <= yi[17:0];
            end
        end
    end
endmodule
`default_nettype wire
