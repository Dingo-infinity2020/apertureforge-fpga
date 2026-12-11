`timescale 1ns / 1ps

// ApertureForge Stage B6: KIDs Per-Channel Baseline Removal & Phase Projection (up to 4,096 channels)
// - Parameterizable RAM_STYLE ("block" for BRAM36, "ultra" for URAM288) with dedicated 2-stage
//   registered read (DOA_REG) for clean 0-LUTRAM inference and high-frequency 250 MHz closure.
// - Bit-exact match to scripts/kids0_ref_model.py and scripts/kids1_1024ch_ref_model.py.
module af_kids_proj #(
    parameter int N_CHANS = 1024,
    parameter int CH_W    = $clog2(N_CHANS)
) (
    input  logic                 clk,
    input  logic                 rst,

    // Runtime config write port (from UDP 0xC001 control frames or external)
    input  logic                 cfg_wr_en,
    input  logic [CH_W-1:0]      cfg_wr_ch,
    input  logic signed [15:0]   cfg_wr_i0,
    input  logic signed [15:0]   cfg_wr_q0,
    input  logic signed [15:0]   cfg_wr_cos,
    input  logic signed [15:0]   cfg_wr_sin,
    input  logic signed [31:0]   cfg_wr_thr,

    // Unpacked sample input
    input  logic                 in_valid,
    input  logic signed [15:0]   in_i,
    input  logic signed [15:0]   in_q,
    input  logic [CH_W-1:0]      in_ch,
    input  logic [15:0]          in_chan_id,
    input  logic [63:0]          in_sample_idx,
    input  logic [15:0]          in_cfg_epoch,
    input  logic [15:0]          in_stream_id,
    input  logic                 in_gap_first,

    // Projected scalar output
    output logic                 out_valid,
    output logic signed [15:0]   out_proj,
    output logic                 out_sat,
    output logic signed [31:0]   out_thr,
    output logic [CH_W-1:0]      out_ch,
    output logic [15:0]          out_chan_id,
    output logic [63:0]          out_sample_idx,
    output logic [15:0]          out_cfg_epoch,
    output logic [15:0]          out_stream_id,
    output logic                 out_gap_first,

    // Telemetry
    output logic [31:0]          cnt_sat_samples
);

    // Simple Dual-Port BRAM: {thr[31:0], sin[15:0], cos[15:0], q0[15:0], i0[15:0]} = 96 bits
    (* ram_style = "block" *) logic [95:0] cfg_ram [0:N_CHANS-1];

    integer init_i;
    initial begin
        for (init_i = 0; init_i < N_CHANS; init_i = init_i + 1) begin
            cfg_ram[init_i] = {32'sd10000, 16'sh0000, 16'sh7fff, 16'sh0000, 16'sh0000};
        end
        if (N_CHANS >= 16) begin
            cfg_ram[0]  = {32'sd10000, 16'sh1321, 16'sh7e8f, 16'sh0299, 16'shfc40};
            cfg_ram[1]  = {32'sd10000, 16'sh421a, 16'sh6d9b, 16'sh023a, 16'shfcb8};
            cfg_ram[2]  = {32'sd10000, 16'sh6704, 16'sh4bf7, 16'sh01db, 16'shfd30};
            cfg_ram[3]  = {32'sd10000, 16'sh7c3f, 16'sh1ec3, 16'sh017c, 16'shfda8};
            cfg_ram[4]  = {32'sd10000, 16'sh7e8f, 16'shecdf, 16'sh011d, 16'shfe20};
            cfg_ram[5]  = {32'sd10000, 16'sh6d9b, 16'shbde6, 16'sh00be, 16'shfe98};
            cfg_ram[6]  = {32'sd10000, 16'sh4bf7, 16'sh98fc, 16'sh005f, 16'shff10};
            cfg_ram[7]  = {32'sd10000, 16'sh1ec3, 16'sh83c1, 16'sh0000, 16'shff88};
            cfg_ram[8]  = {32'sd10000, 16'shecdf, 16'sh8171, 16'shffa1, 16'sh0000};
            cfg_ram[9]  = {32'sd10000, 16'shbde6, 16'sh9265, 16'shff42, 16'sh0078};
            cfg_ram[10] = {32'sd10000, 16'sh98fc, 16'shb409, 16'shfee3, 16'sh00f0};
            cfg_ram[11] = {32'sd10000, 16'sh83c1, 16'she13d, 16'shfe84, 16'sh0168};
            cfg_ram[12] = {32'sd10000, 16'sh8171, 16'sh1321, 16'shfe25, 16'sh01e0};
            cfg_ram[13] = {32'sd10000, 16'sh9265, 16'sh421a, 16'shfdc6, 16'sh0258};
            cfg_ram[14] = {32'sd10000, 16'shb409, 16'sh6704, 16'shfd67, 16'sh02d0};
            cfg_ram[15] = {32'sd10000, 16'she13d, 16'sh7c3f, 16'shfd08, 16'sh0348};
        end
    end

    // Dedicated SDP RAM read/write block (2-stage output register for BRAM/URAM DOA_REG)
    logic [95:0] s0_cfg_raw, s1_cfg;
    always_ff @(posedge clk) begin
        if (cfg_wr_en) begin
            cfg_ram[cfg_wr_ch] <= {cfg_wr_thr, cfg_wr_sin, cfg_wr_cos, cfg_wr_q0, cfg_wr_i0};
        end
        s0_cfg_raw <= cfg_ram[in_ch];
        s1_cfg     <= s0_cfg_raw;
    end

    wire signed [15:0] rd_i0  = signed'(s1_cfg[15:0]);
    wire signed [15:0] rd_q0  = signed'(s1_cfg[31:16]);
    wire signed [15:0] rd_cos = signed'(s1_cfg[47:32]);
    wire signed [15:0] rd_sin = signed'(s1_cfg[63:48]);
    wire signed [31:0] rd_thr = signed'(s1_cfg[95:64]);

    // Stage 0: aligned with RAM read
    logic                 s0_valid;
    logic signed [15:0]   s0_i, s0_q;
    logic [CH_W-1:0]      s0_ch;
    logic [15:0]          s0_chan_id;
    logic [63:0]          s0_sample_idx;
    logic [15:0]          s0_cfg_epoch;
    logic [15:0]          s0_stream_id;
    logic                 s0_gap_first;

    // Stage 1: aligned with DOA_REG (s1_cfg)
    logic                 s1_valid;
    logic signed [15:0]   s1_i, s1_q;
    logic [CH_W-1:0]      s1_ch;
    logic [15:0]          s1_chan_id;
    logic [63:0]          s1_sample_idx;
    logic [15:0]          s1_cfg_epoch;
    logic [15:0]          s1_stream_id;
    logic                 s1_gap_first;

    // Stage 2: Baseline subtract & raw input saturation detect
    logic                 s2_valid;
    logic signed [16:0]   s2_di, s2_dq;
    logic signed [15:0]   s2_cos, s2_sin;
    logic signed [31:0]   s2_thr;
    logic                 s2_in_sat;
    logic [CH_W-1:0]      s2_ch;
    logic [15:0]          s2_chan_id;
    logic [63:0]          s2_sample_idx;
    logic [15:0]          s2_cfg_epoch;
    logic [15:0]          s2_stream_id;
    logic                 s2_gap_first;

    // Stage 3: DSP multiply-add
    logic                 s3_valid;
    logic signed [33:0]   s3_prod;
    logic signed [31:0]   s3_thr;
    logic                 s3_in_sat;
    logic [CH_W-1:0]      s3_ch;
    logic [15:0]          s3_chan_id;
    logic [63:0]          s3_sample_idx;
    logic [15:0]          s3_cfg_epoch;
    logic [15:0]          s3_stream_id;
    logic                 s3_gap_first;

    logic signed [33:0]   s3_shifted;
    logic signed [15:0]   s3_clamped;
    logic                 s3_proj_sat;

    always_comb begin
        s3_shifted = s3_prod >>> 15;
        if (s3_shifted > 34'sd32767) begin
            s3_clamped  = 16'sd32767;
            s3_proj_sat = 1'b1;
        end else if (s3_shifted < -34'sd32768) begin
            s3_clamped  = -16'sd32768;
            s3_proj_sat = 1'b1;
        end else begin
            s3_clamped  = s3_shifted[15:0];
            s3_proj_sat = 1'b0;
        end
    end

    always_ff @(posedge clk) begin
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
            s0_chan_id    <= in_chan_id;
            s0_sample_idx <= in_sample_idx;
            s0_cfg_epoch  <= in_cfg_epoch;
            s0_stream_id  <= in_stream_id;
            s0_gap_first  <= in_gap_first;

            // Stage 1
            s1_valid      <= s0_valid;
            s1_i          <= s0_i;
            s1_q          <= s0_q;
            s1_ch         <= s0_ch;
            s1_chan_id    <= s0_chan_id;
            s1_sample_idx <= s0_sample_idx;
            s1_cfg_epoch  <= s0_cfg_epoch;
            s1_stream_id  <= s0_stream_id;
            s1_gap_first  <= s0_gap_first;

            // Stage 2: Baseline subtraction
            s2_valid      <= s1_valid;
            s2_di         <= $signed({s1_i[15], s1_i}) - $signed({rd_i0[15], rd_i0});
            s2_dq         <= $signed({s1_q[15], s1_q}) - $signed({rd_q0[15], rd_q0});
            s2_cos        <= rd_cos;
            s2_sin        <= rd_sin;
            s2_thr        <= rd_thr;
            s2_in_sat     <= (s1_i == 16'sd32767) || (s1_i == -16'sd32768) ||
                             (s1_q == 16'sd32767) || (s1_q == -16'sd32768);
            s2_ch         <= s1_ch;
            s2_chan_id    <= s1_chan_id;
            s2_sample_idx <= s1_sample_idx;
            s2_cfg_epoch  <= s1_cfg_epoch;
            s2_stream_id  <= s1_stream_id;
            s2_gap_first  <= s1_gap_first;

            // Stage 3: DSP48E2 multiply-add
            s3_valid      <= s2_valid;
            s3_prod       <= (s2_di * s2_cos) + (s2_dq * s2_sin);
            s3_thr        <= s2_thr;
            s3_in_sat     <= s2_in_sat;
            s3_ch         <= s2_ch;
            s3_chan_id    <= s2_chan_id;
            s3_sample_idx <= s2_sample_idx;
            s3_cfg_epoch  <= s2_cfg_epoch;
            s3_stream_id  <= s2_stream_id;
            s3_gap_first  <= s2_gap_first;

            // Stage 4: Shift, clamp, saturation telemetry
            out_valid      <= s3_valid;
            out_proj       <= s3_clamped;
            out_sat        <= s3_in_sat || s3_proj_sat;
            out_thr        <= s3_thr;
            out_ch         <= s3_ch;
            out_chan_id    <= s3_chan_id;
            out_sample_idx <= s3_sample_idx;
            out_cfg_epoch  <= s3_cfg_epoch;
            out_stream_id  <= s3_stream_id;
            out_gap_first  <= s3_gap_first;

            if (s3_valid && (s3_in_sat || s3_proj_sat)) begin
                cnt_sat_samples <= cnt_sat_samples + 32'd1;
            end
        end
    end

endmodule
