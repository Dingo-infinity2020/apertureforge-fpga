`timescale 1ns / 1ps
`default_nettype none
// Stage R3: 2x-Oversampled 2048-pt Real Polyphase FIR (4 taps, Blackman-Harris)
//           + Conflict-Free 8x128 Ping-Pong Transpose RAM (z[128*p + t], p=0..7)
// - Input:  8 real int16 samples/clk @ 384 MHz (3.072 GSPS)
// - Frame:  128 clocks (1024 new samples = hop M/2 -> 3.000 MSPS/bin)
// - Output: 8 complex int16 samples/clk in stride-128 order: m_z_re[p], m_z_im[p] = z[128*p + t]
module t510_pfb2048_2x_fir #(
    parameter string ROM_DIR = "rtl/r3_rom",
    parameter bit PIPELINE_TAP_SUM = 0
) (
    input  wire                 clk,
    input  wire                 rst,
    input  wire [127:0]         s_adc_tdata,
    input  wire                 s_adc_tvalid,

    output reg                  m_valid,
    output reg                  m_frame_start,
    output reg                  m_frame_parity,
    output reg  [6:0]           m_t_idx,
    output reg  signed [15:0]   m_z_re [0:7],
    output reg  signed [15:0]   m_z_im [0:7]
);
    // 4-tap prototype ROMs: each 128 deep x 256-bit ([127:0]=even half, [255:128]=odd half)
    (* rom_style = "block" *) reg [255:0] tap_rom0 [0:127];
    (* rom_style = "block" *) reg [255:0] tap_rom1 [0:127];
    (* rom_style = "block" *) reg [255:0] tap_rom2 [0:127];
    (* rom_style = "block" *) reg [255:0] tap_rom3 [0:127];

    initial begin
        $readmemh({ROM_DIR, "/pfb_tap0.mem"}, tap_rom0);
        $readmemh({ROM_DIR, "/pfb_tap1.mem"}, tap_rom1);
        $readmemh({ROM_DIR, "/pfb_tap2.mem"}, tap_rom2);
        $readmemh({ROM_DIR, "/pfb_tap3.mem"}, tap_rom3);
    end

    (* MAX_FANOUT = 64 *) reg rst_p1 = 1'b1, rst_r = 1'b1;
    reg [127:0] s0_adc_tdata = 128'd0;
    reg         s0_adc_tvalid = 1'b0;
    always_ff @(posedge clk) begin
        rst_p1        <= rst;
        rst_r         <= rst_p1;
        s0_adc_tdata  <= s_adc_tdata;
        s0_adc_tvalid <= s_adc_tvalid && !rst_r;
    end

    reg [6:0] wr_t       = 7'd0;
    reg [2:0] wr_slot    = 3'd0;
    reg [3:0] warm_cnt   = 4'd0;
    reg       frame_par  = 1'b0;

    // 8 separate 1D BRAMs (128 x 128-bit each) for history ring
    wire [127:0] s1_h [0:7];
    genvar hg;
    generate
        for (hg = 0; hg < 8; hg = hg + 1) begin : g_hist_bram
            (* ram_style = "block" *) reg [127:0] mem [0:127];
            reg [127:0] q_r;
            always_ff @(posedge clk) begin
                if (s0_adc_tvalid) begin
                    if (wr_slot == hg[2:0]) begin
                        mem[wr_t] <= s0_adc_tdata;
                        q_r       <= s0_adc_tdata;
                    end else begin
                        q_r       <= mem[wr_t];
                    end
                end
            end
            assign s1_h[hg] = q_r;
        end
    endgenerate

    // Stage 1: Control + ROM read
    reg         s1_vld;
    reg [6:0]   s1_t;
    reg [2:0]   s1_slot;
    reg         s1_par;
    reg [255:0] s1_c0, s1_c1, s1_c2, s1_c3;

    always_ff @(posedge clk) begin
        s1_c0 <= tap_rom0[wr_t];
        s1_c1 <= tap_rom1[wr_t];
        s1_c2 <= tap_rom2[wr_t];
        s1_c3 <= tap_rom3[wr_t];
        if (rst_r) begin
            wr_t     <= 7'd0;
            wr_slot  <= 3'd0;
            warm_cnt <= 4'd0;
            frame_par<= 1'b0;
            s1_vld   <= 1'b0;
        end else if (s0_adc_tvalid) begin
            s1_t    <= wr_t;
            s1_slot <= wr_slot;
            s1_par  <= frame_par;
            s1_vld  <= (warm_cnt >= 4'd7);

            if (wr_t == 7'd127) begin
                wr_t      <= 7'd0;
                wr_slot   <= wr_slot + 3'd1;
                frame_par <= ~frame_par;
                if (warm_cnt < 4'd8) warm_cnt <= warm_cnt + 4'd1;
            end else begin
                wr_t <= wr_t + 7'd1;
            end
        end else begin
            s1_vld <= 1'b0;
        end
    end

    // Stage 1b: Pipeline register after BRAM/ROM & 8:1 slot mux (breaks BRAM->DSP path)
    wire [2:0] sl_m7 = s1_slot - 3'd7;
    wire [2:0] sl_m6 = s1_slot - 3'd6;
    wire [2:0] sl_m5 = s1_slot - 3'd5;
    wire [2:0] sl_m4 = s1_slot - 3'd4;
    wire [2:0] sl_m3 = s1_slot - 3'd3;
    wire [2:0] sl_m2 = s1_slot - 3'd2;
    wire [2:0] sl_m1 = s1_slot - 3'd1;
    wire [2:0] sl_0  = s1_slot;

    reg         s1b_vld;
    reg [6:0]   s1b_t;
    reg         s1b_par;
    reg [127:0] s1b_he0, s1b_he1, s1b_he2, s1b_he3;
    reg [127:0] s1b_ho0, s1b_ho1, s1b_ho2, s1b_ho3;
    reg [255:0] s1b_c0, s1b_c1, s1b_c2, s1b_c3;

    always_ff @(posedge clk) begin
        s1b_vld <= rst_r ? 1'b0 : s1_vld;
        s1b_t   <= s1_t;
        s1b_par <= s1_par;
        s1b_he0 <= s1_h[sl_m7];
        s1b_he1 <= s1_h[sl_m5];
        s1b_he2 <= s1_h[sl_m3];
        s1b_he3 <= s1_h[sl_m1];
        s1b_ho0 <= s1_h[sl_m6];
        s1b_ho1 <= s1_h[sl_m4];
        s1b_ho2 <= s1_h[sl_m2];
        s1b_ho3 <= s1_h[sl_0 ];
        s1b_c0  <= s1_c0;
        s1b_c1  <= s1_c1;
        s1b_c2  <= s1_c2;
        s1b_c3  <= s1_c3;
    end

    // Stage 2: Multiply 4 taps x 8 lanes x 2 halves (clean FF -> DSP48E2)
    reg         s2_vld;
    reg [6:0]   s2_t;
    reg         s2_par;
    reg signed [31:0] pe0 [0:7], pe1 [0:7], pe2 [0:7], pe3 [0:7];
    reg signed [31:0] po0 [0:7], po1 [0:7], po2 [0:7], po3 [0:7];

    always_ff @(posedge clk) begin
        s2_vld <= rst_r ? 1'b0 : s1b_vld;
        s2_t   <= s1b_t;
        s2_par <= s1b_par;
        for (int ln = 0; ln < 8; ln = ln + 1) begin
            pe0[ln] <= $signed(s1b_he0[ln*16 +: 16]) * $signed(s1b_c0[ln*16 +: 16]);
            pe1[ln] <= $signed(s1b_he1[ln*16 +: 16]) * $signed(s1b_c1[ln*16 +: 16]);
            pe2[ln] <= $signed(s1b_he2[ln*16 +: 16]) * $signed(s1b_c2[ln*16 +: 16]);
            pe3[ln] <= $signed(s1b_he3[ln*16 +: 16]) * $signed(s1b_c3[ln*16 +: 16]);

            po0[ln] <= $signed(s1b_ho0[ln*16 +: 16]) * $signed(s1b_c0[128 + ln*16 +: 16]);
            po1[ln] <= $signed(s1b_ho1[ln*16 +: 16]) * $signed(s1b_c1[128 + ln*16 +: 16]);
            po2[ln] <= $signed(s1b_ho2[ln*16 +: 16]) * $signed(s1b_c2[128 + ln*16 +: 16]);
            po3[ln] <= $signed(s1b_ho3[ln*16 +: 16]) * $signed(s1b_c3[128 + ln*16 +: 16]);
        end
    end

    // Stage 3: Sum 4 taps & scale (>>> 16) -> 8 real even + 8 real odd -> pack into 8 complex z
    reg         s3_vld;
    reg [6:0]   s3_t;
    reg         s3_par;
    reg signed [15:0] s3_ye [0:7];
    reg signed [15:0] s3_yo [0:7];

    // At 384 MHz, split the inferred three-DSP adder chain with a
    // register between pair sums and the final sum. Preserve every bit
    // of each signed pair until the original output slice is taken.
    if (PIPELINE_TAP_SUM) begin : g_pipelined_tap_sum
        reg pair_vld, pair_par;
        reg [6:0] pair_t;
        reg signed [32:0] pe01 [0:7], pe23 [0:7];
        reg signed [32:0] po01 [0:7], po23 [0:7];

        always_ff @(posedge clk) begin
            pair_vld <= !rst_r && s2_vld;
            pair_t   <= s2_t;
            pair_par <= s2_par;
            s3_vld   <= !rst_r && pair_vld;
            s3_t     <= pair_t;
            s3_par   <= pair_par;
            for (int ln = 0; ln < 8; ln = ln + 1) begin
                logic signed [33:0] se, so;
                pe01[ln] <= pe0[ln] + pe1[ln];
                pe23[ln] <= pe2[ln] + pe3[ln];
                po01[ln] <= po0[ln] + po1[ln];
                po23[ln] <= po2[ln] + po3[ln];
                se = pe01[ln] + pe23[ln];
                so = po01[ln] + po23[ln];
                s3_ye[ln] <= se[31:16];
                s3_yo[ln] <= so[31:16];
            end
        end
    end else begin : g_original_tap_sum
        always_ff @(posedge clk) begin
            s3_vld <= rst_r ? 1'b0 : s2_vld;
            s3_t   <= s2_t;
            s3_par <= s2_par;
            for (int ln = 0; ln < 8; ln = ln + 1) begin
                logic signed [33:0] se, so;
                se = (pe0[ln] + pe1[ln]) + (pe2[ln] + pe3[ln]);
                so = (po0[ln] + po1[ln]) + (po2[ln] + po3[ln]);
                s3_ye[ln] <= se[31:16];
                s3_yo[ln] <= so[31:16];
            end
        end
    end

    // Stage 4: Conflict-Free Ping-Pong Transpose RAM (8 banks x 256 deep x 32-bit {im16, re16})
    // bank(n) = n[9:7] ^ n[2:0]; addr(n) = {pp_bank, n[6:0]}
    // 8 separate 1D BRAMs for ping-pong transpose

    reg       wr_pp      = 1'b0;
    reg       rd_active  = 1'b0;
    reg       rd_pp      = 1'b0;
    reg       rd_par     = 1'b0;
    reg [6:0] rd_t       = 7'd0;

    // Write 8 complex samples simultaneously:
    //   c=0..3: n_lo = 4*s3_t + c       -> z_re = s3_ye[2*c], z_im = s3_ye[2*c+1]
    //   c=0..3: n_hi = 512 + 4*s3_t + c -> z_re = s3_yo[2*c], z_im = s3_yo[2*c+1]
    reg [7:0]  wr_addr_b [0:7];
    reg [31:0] wr_data_b [0:7];
    reg [7:0]  wr_en_b;

    always_comb begin
        integer c;
        logic [9:0] n_lo, n_hi;
        logic [2:0] b_lo, b_hi;
        wr_en_b = 8'h00;
        for (c = 0; c < 8; c = c + 1) begin
            wr_addr_b[c] = 8'd0;
            wr_data_b[c] = 32'd0;
        end
        if (s3_vld) begin
            for (c = 0; c < 4; c = c + 1) begin
                n_lo = {1'b0, s3_t, c[1:0]};
                n_hi = {1'b1, s3_t, c[1:0]};
                b_lo = n_lo[9:7] ^ n_lo[2:0];
                b_hi = n_hi[9:7] ^ n_hi[2:0];
                wr_en_b[b_lo]   = 1'b1;
                wr_addr_b[b_lo] = {wr_pp, n_lo[6:0]};
                wr_data_b[b_lo] = {s3_ye[2*c + 1], s3_ye[2*c]};
                wr_en_b[b_hi]   = 1'b1;
                wr_addr_b[b_hi] = {wr_pp, n_hi[6:0]};
                wr_data_b[b_hi] = {s3_yo[2*c + 1], s3_yo[2*c]};
            end
        end
    end

    // Read 8 banks at {rd_pp, rd_t}, then un-permute bank = p ^ rd_t[2:0] -> p = bank ^ rd_t[2:0]
    wire [31:0] rd_raw [0:7];
    genvar xg;
    generate
        for (xg = 0; xg < 8; xg = xg + 1) begin : g_xpose_bram
            (* ram_style = "block" *) reg [31:0] mem [0:255];
            reg [31:0] q_r;
            always_ff @(posedge clk) begin
                if (wr_en_b[xg])
                    mem[wr_addr_b[xg]] <= wr_data_b[xg];
                q_r <= mem[{rd_pp, rd_t}];
            end
            assign rd_raw[xg] = q_r;
        end
    endgenerate

    reg        rd_vld_d1;
    reg        rd_fs_d1;
    reg        rd_par_d1;
    reg [6:0]  rd_t_d1;

    always_ff @(posedge clk) begin
        if (rst_r) begin
            wr_pp     <= 1'b0;
            rd_active <= 1'b0;
            rd_pp     <= 1'b0;
            rd_par    <= 1'b0;
            rd_t      <= 7'd0;
            rd_vld_d1 <= 1'b0;
            m_valid   <= 1'b0;
        end else begin
            if (s3_vld && s3_t == 7'd127) begin
                rd_active <= 1'b1;
                rd_pp     <= wr_pp;
                rd_par    <= s3_par;
                rd_t      <= 7'd0;
                wr_pp     <= ~wr_pp;
            end else if (rd_active) begin
                if (rd_t == 7'd127)
                    rd_active <= 1'b0;
                else
                    rd_t <= rd_t + 7'd1;
            end
            rd_vld_d1 <= rd_active;
            rd_fs_d1  <= rd_active && (rd_t == 7'd0);
            rd_par_d1 <= rd_par;
            rd_t_d1   <= rd_t;

            // Un-permute: p -> bank = p ^ rd_t_d1[2:0]
            m_valid        <= rd_vld_d1;
            m_frame_start  <= rd_fs_d1;
            m_frame_parity <= rd_par_d1;
            m_t_idx        <= rd_t_d1;
            for (int bi = 0; bi < 8; bi = bi + 1) begin
                logic [2:0] bsel;
                bsel = bi[2:0] ^ rd_t_d1[2:0];
                m_z_re[bi] <= rd_raw[bsel][15:0];
                m_z_im[bi] <= rd_raw[bsel][31:16];
            end
        end
    end
endmodule
`default_nettype wire
