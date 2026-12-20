`timescale 1ns / 1ps
`default_nettype none

// ApertureForge Phonon Track (Phase 1): Per-Channel int32 Baseline Removal & Tangent Projection
// - Supports up to N_CHANS=256 (2 readout lines x 128 resonators) at 250 MHz TDM.
// - Bit-exact match to scripts/phonon_1msps_model.py:
//     proj = sat_s32(round_shift_right((I - I0) * cos_q15 + (Q - Q0) * sin_q15, 15))
module af_phonon_proj_i32 #(
    parameter int N_CHANS = 256,
    parameter int CH_W    = $clog2(N_CHANS)
) (
    input  wire                  clk,
    input  wire                  rst,

    // Runtime per-channel configuration write port
    input  wire                  cfg_wr_en,
    input  wire [CH_W-1:0]       cfg_wr_ch,
    input  wire signed [31:0]    cfg_wr_i0,
    input  wire signed [31:0]    cfg_wr_q0,
    input  wire signed [15:0]    cfg_wr_cos,
    input  wire signed [15:0]    cfg_wr_sin,
    input  wire signed [31:0]    cfg_wr_thr,

    // TDM int32 I/Q sample input
    input  wire                  in_valid,
    input  wire signed [31:0]    in_i,
    input  wire signed [31:0]    in_q,
    input  wire [CH_W-1:0]       in_ch,
    input  wire [1:0]            in_line_id,
    input  wire [63:0]           in_sample_idx,

    // Projected int32 scalar outputs (tangent x_t + orthogonal radial y_t)
    output reg                   out_valid,
    output reg  signed [31:0]    out_proj,
    output reg  signed [31:0]    out_rad,
    output reg                   out_sat,
    output reg  signed [31:0]    out_thr,
    output reg  [CH_W-1:0]       out_ch,
    output reg  [1:0]            out_line_id,
    output reg  [63:0]           out_sample_idx,

    // Telemetry
    output reg  [31:0]           cnt_sat_samples
);

    // Simple Dual-Port BRAM: {thr[31:0], sin[15:0], cos[15:0], q0[31:0], i0[31:0]} = 128 bits
    (* ram_style = "block" *) reg [127:0] cfg_ram [0:N_CHANS-1];

    integer init_i;
    initial begin
        for (init_i = 0; init_i < N_CHANS; init_i = init_i + 1) begin
            cfg_ram[init_i] = {32'sd25000, 16'sd0, 16'sd32767, 32'sd0, 32'sd0};
        end
    end

    // 2-stage registered BRAM read (DOA_REG)
    reg [127:0] s0_cfg_raw, s1_cfg;
    always @(posedge clk) begin
        if (cfg_wr_en) begin
            cfg_ram[cfg_wr_ch] <= {cfg_wr_thr, cfg_wr_sin, cfg_wr_cos, cfg_wr_q0, cfg_wr_i0};
        end
        s0_cfg_raw <= cfg_ram[in_ch];
        s1_cfg     <= s0_cfg_raw;
    end

    wire signed [31:0] rd_i0  = $signed(s1_cfg[31:0]);
    wire signed [31:0] rd_q0  = $signed(s1_cfg[63:32]);
    wire signed [15:0] rd_cos = $signed(s1_cfg[79:64]);
    wire signed [15:0] rd_sin = $signed(s1_cfg[95:80]);
    wire signed [31:0] rd_thr = $signed(s1_cfg[127:96]);

    // Stage 0: aligned with BRAM address
    reg                s0_valid;
    reg signed [31:0]  s0_i, s0_q;
    reg [CH_W-1:0]     s0_ch;
    reg [1:0]          s0_line_id;
    reg [63:0]         s0_sample_idx;

    // Stage 1: aligned with BRAM DOA_REG
    reg                s1_valid;
    reg signed [31:0]  s1_i, s1_q;
    reg [CH_W-1:0]     s1_ch;
    reg [1:0]          s1_line_id;
    reg [63:0]         s1_sample_idx;

    // Stage 2: 33-bit baseline subtraction
    reg                s2_valid;
    reg signed [32:0]  s2_di, s2_dq;
    reg signed [15:0]  s2_cos, s2_sin;
    reg signed [31:0]  s2_thr;
    reg [CH_W-1:0]     s2_ch;
    reg [1:0]          s2_line_id;
    reg [63:0]         s2_sample_idx;

    // Stage 3: 50-bit signed DSP multiply-add (tangent + orthogonal radial)
    reg                s3_valid;
    reg signed [49:0]  s3_prod;
    reg signed [49:0]  s3_rad_prod;
    reg signed [31:0]  s3_thr;
    reg [CH_W-1:0]     s3_ch;
    reg [1:0]          s3_line_id;
    reg [63:0]         s3_sample_idx;

    // Stage 3 combinational round-shift and int32 clamp
    logic signed [49:0] s3_rounded, s3_rad_rounded;
    logic signed [49:0] s3_shifted, s3_rad_shifted;
    logic signed [31:0] s3_clamped, s3_rad_clamped;
    logic               s3_proj_sat;

    always_comb begin
        s3_rounded = s3_prod + 50'sd16384; // + (1 << 14) for round_shift_right(..., 15)
        s3_shifted = s3_rounded >>> 15;
        if (s3_shifted > 50'sd2147483647) begin
            s3_clamped  = 32'sd2147483647;
            s3_proj_sat = 1'b1;
        end else if (s3_shifted < -50'sd2147483648) begin
            s3_clamped  = -32'sd2147483648;
            s3_proj_sat = 1'b1;
        end else begin
            s3_clamped  = s3_shifted[31:0];
            s3_proj_sat = 1'b0;
        end

        s3_rad_rounded = s3_rad_prod + 50'sd16384;
        s3_rad_shifted = s3_rad_rounded >>> 15;
        if (s3_rad_shifted > 50'sd2147483647) begin
            s3_rad_clamped = 32'sd2147483647;
        end else if (s3_rad_shifted < -50'sd2147483648) begin
            s3_rad_clamped = -32'sd2147483648;
        end else begin
            s3_rad_clamped = s3_rad_shifted[31:0];
        end
    end

    always @(posedge clk) begin
        if (rst) begin
            s0_valid        <= 1'b0;
            s1_valid        <= 1'b0;
            s2_valid        <= 1'b0;
            s3_valid        <= 1'b0;
            out_valid       <= 1'b0;
            cnt_sat_samples <= 32'd0;
        end else begin
            // Stage 0
            s0_valid      <= in_valid;
            s0_i          <= in_i;
            s0_q          <= in_q;
            s0_ch         <= in_ch;
            s0_line_id    <= in_line_id;
            s0_sample_idx <= in_sample_idx;

            // Stage 1
            s1_valid      <= s0_valid;
            s1_i          <= s0_i;
            s1_q          <= s0_q;
            s1_ch         <= s0_ch;
            s1_line_id    <= s0_line_id;
            s1_sample_idx <= s0_sample_idx;

            // Stage 2: Baseline subtraction
            s2_valid      <= s1_valid;
            s2_di         <= $signed({s1_i[31], s1_i}) - $signed({rd_i0[31], rd_i0});
            s2_dq         <= $signed({s1_q[31], s1_q}) - $signed({rd_q0[31], rd_q0});
            s2_cos        <= rd_cos;
            s2_sin        <= rd_sin;
            s2_thr        <= rd_thr;
            s2_ch         <= s1_ch;
            s2_line_id    <= s1_line_id;
            s2_sample_idx <= s1_sample_idx;

            // Stage 3: Multiply-accumulate (50-bit signed)
            s3_valid      <= s2_valid;
            s3_prod       <= ($signed({{17{s2_di[32]}}, s2_di}) * $signed({{34{s2_cos[15]}}, s2_cos})) +
                             ($signed({{17{s2_dq[32]}}, s2_dq}) * $signed({{34{s2_sin[15]}}, s2_sin}));
            s3_rad_prod   <= ($signed({{17{s2_dq[32]}}, s2_dq}) * $signed({{34{s2_cos[15]}}, s2_cos})) -
                             ($signed({{17{s2_di[32]}}, s2_di}) * $signed({{34{s2_sin[15]}}, s2_sin}));
            s3_thr        <= s2_thr;
            s3_ch         <= s2_ch;
            s3_line_id    <= s2_line_id;
            s3_sample_idx <= s2_sample_idx;

            // Stage 4: Output register
            out_valid      <= s3_valid;
            out_proj       <= s3_clamped;
            out_rad        <= s3_rad_clamped;
            out_sat        <= s3_proj_sat;
            out_thr        <= s3_thr;
            out_ch         <= s3_ch;
            out_line_id    <= s3_line_id;
            out_sample_idx <= s3_sample_idx;

            if (s3_valid && s3_proj_sat) begin
                cnt_sat_samples <= cnt_sat_samples + 32'd1;
            end
        end
    end

endmodule
`default_nettype wire
