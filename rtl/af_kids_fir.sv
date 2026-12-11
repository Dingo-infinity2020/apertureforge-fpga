`timescale 1ns / 1ps

// ApertureForge Stage B6: KIDs 16-Tap TDM Matched Filter (FIR, up to 4,096 channels)
// - Parameterizable RAM_STYLE ("block" for BRAM36, "ultra" for URAM288) with dedicated 2-stage
//   registered read (DOA_REG) for 0-LUTRAM inference and high-frequency 250 MHz closure.
// - Automatic N_CHANS-cycle reset sweep on rst deassertion.
// - Runtime-writable 16-tap FIR coefficients via UDP 0xC002 control frames.
module af_kids_fir #(
    parameter int N_CHANS  = 1024,
    parameter int N_TAPS   = 16,
    parameter int CH_W     = $clog2(N_CHANS),
    parameter int USE_URAM = 0
) (
    input  logic                 clk,
    input  logic                 rst,
    output logic                 init_done,

    // Runtime global 16-tap FIR coeff write port
    input  logic                 fir_cfg_wr_en,
    input  logic signed [15:0]   fir_cfg_coeffs [0:N_TAPS-1],

    // Projected sample input
    input  logic                 in_valid,
    input  logic signed [15:0]   in_proj,
    input  logic                 in_sat,
    input  logic signed [31:0]   in_thr,
    input  logic [CH_W-1:0]      in_ch,
    input  logic [15:0]          in_chan_id,
    input  logic [63:0]          in_sample_idx,
    input  logic [15:0]          in_cfg_epoch,
    input  logic [15:0]          in_stream_id,
    input  logic                 in_gap_first,

    // Filtered output
    output logic                 out_valid,
    output logic signed [31:0]   out_y,
    output logic                 out_fir_ready,
    output logic                 out_win_sat,
    output logic                 out_do_reset,
    output logic signed [31:0]   out_thr,
    output logic [CH_W-1:0]      out_ch,
    output logic [15:0]          out_chan_id,
    output logic [63:0]          out_sample_idx,
    output logic [15:0]          out_cfg_epoch,
    output logic [15:0]          out_stream_id,

    // Telemetry
    output logic [31:0]          cnt_gap_resets
);

    localparam int HIST_W  = (N_TAPS - 1) * 16; // 240 bits
    localparam int SAT_W   = N_TAPS - 1;        // 15 bits
    localparam int STATE_W = HIST_W + SAT_W + 6 + 16 + 1; // 278 bits

    // Runtime-configurable FIR coeffs (initialized to Stage B4 tau=3.5 matched filter)
    logic signed [15:0] fir_coeffs [0:N_TAPS-1];

    // Reset sweep FSM
    logic            rst_sweeping;
    logic [CH_W-1:0] rst_addr;
    assign init_done = !rst_sweeping;

    // Stage 0: aligned with RAM read
    logic [STATE_W-1:0]   s0_rd_raw;
    logic                 s0_valid;
    logic signed [15:0]   s0_proj;
    logic                 s0_sat;
    logic signed [31:0]   s0_thr;
    logic [CH_W-1:0]      s0_ch;
    logic [15:0]          s0_chan_id;
    logic [63:0]          s0_sample_idx;
    logic [15:0]          s0_cfg_epoch;
    logic [15:0]          s0_stream_id;
    logic                 s0_gap_first;

    // Stage 1: aligned with DOA_REG (s1_rd_state)
    logic [STATE_W-1:0]   s1_rd_state;
    logic                 s1_valid;
    logic signed [15:0]   s1_proj;
    logic                 s1_sat;
    logic signed [31:0]   s1_thr;
    logic [CH_W-1:0]      s1_ch;
    logic [15:0]          s1_chan_id;
    logic [63:0]          s1_sample_idx;
    logic [15:0]          s1_cfg_epoch;
    logic [15:0]          s1_stream_id;
    logic                 s1_gap_first;

    // Unpack Stage 1 RAM word
    wire [HIST_W-1:0] rd_hist       = s1_rd_state[HIST_W-1:0];
    wire [SAT_W-1:0]  rd_sat_hist   = s1_rd_state[HIST_W +: SAT_W];
    wire [5:0]        rd_warmup     = s1_rd_state[HIST_W + SAT_W +: 6];
    wire [15:0]       rd_last_epoch = s1_rd_state[HIST_W + SAT_W + 6 +: 16];
    wire              rd_epoch_seen = s1_rd_state[HIST_W + SAT_W + 22];

    // Combinational next-state for Stage 1 -> Stage 2 RMW writeback
    logic               cur_epoch_changed;
    logic               cur_do_reset;
    logic [5:0]         cur_warmup_next;
    logic [N_TAPS-1:0]  cur_sat_next;
    logic [HIST_W-1:0]  next_hist;
    logic [STATE_W-1:0] next_state_word;

    always_comb begin
        cur_epoch_changed = rd_epoch_seen && (rd_last_epoch != s1_cfg_epoch);
        cur_do_reset      = s1_gap_first || cur_epoch_changed;
        if (cur_do_reset) begin
            cur_warmup_next = 6'd1;
        end else if (rd_warmup < 6'(N_TAPS)) begin
            cur_warmup_next = rd_warmup + 6'd1;
        end else begin
            cur_warmup_next = 6'(N_TAPS);
        end
        cur_sat_next    = {rd_sat_hist, s1_sat};
        next_hist       = {rd_hist[HIST_W-17:0], s1_proj};
        next_state_word = {1'b1, s1_cfg_epoch, cur_warmup_next, cur_sat_next[SAT_W-1:0], next_hist};
    end

    // Dedicated SDP RAM block (2-stage output register for clean BRAM36 / URAM288 DOA_REG inference)
    wire               ram_we    = rst_sweeping || s1_valid;
    wire [CH_W-1:0]    ram_waddr = rst_sweeping ? rst_addr : s1_ch;
    wire [STATE_W-1:0] ram_wdata = rst_sweeping ? '0 : next_state_word;

    generate
        if (USE_URAM != 0) begin : gen_uram
            (* ram_style = "ultra" *) logic [STATE_W-1:0] state_ram [0:N_CHANS-1];
            always_ff @(posedge clk) begin
                if (ram_we) begin
                    state_ram[ram_waddr] <= ram_wdata;
                end
                s0_rd_raw   <= state_ram[in_ch];
                s1_rd_state <= s0_rd_raw;
            end
        end else begin : gen_bram
            (* ram_style = "block" *) logic [STATE_W-1:0] state_ram [0:N_CHANS-1];
            always_ff @(posedge clk) begin
                if (ram_we) begin
                    state_ram[ram_waddr] <= ram_wdata;
                end
                s0_rd_raw   <= state_ram[in_ch];
                s1_rd_state <= s0_rd_raw;
            end
        end
    endgenerate

    // Stage 2: Captured 16 taps
    logic                 s2_valid;
    logic signed [15:0]   s2_taps [0:N_TAPS-1];
    logic                 s2_fir_ready, s2_win_sat, s2_do_reset;
    logic signed [31:0]   s2_thr;
    logic [CH_W-1:0]      s2_ch;
    logic [15:0]          s2_chan_id;
    logic [63:0]          s2_sample_idx;
    logic [15:0]          s2_cfg_epoch;
    logic [15:0]          s2_stream_id;

    // Stage 3: 16 parallel signed multiplications (16 DSP48E2)
    logic                 s3_valid;
    logic signed [31:0]   s3_prod [0:N_TAPS-1];
    logic                 s3_fir_ready, s3_win_sat, s3_do_reset;
    logic signed [31:0]   s3_thr;
    logic [CH_W-1:0]      s3_ch;
    logic [15:0]          s3_chan_id;
    logic [63:0]          s3_sample_idx;
    logic [15:0]          s3_cfg_epoch;
    logic [15:0]          s3_stream_id;

    // Stage 4: Adder tree level 1 (16 -> 4)
    logic                 s4_valid;
    logic signed [35:0]   s4_sum [0:3];
    logic                 s4_fir_ready, s4_win_sat, s4_do_reset;
    logic signed [31:0]   s4_thr;
    logic [CH_W-1:0]      s4_ch;
    logic [15:0]          s4_chan_id;
    logic [63:0]          s4_sample_idx;
    logic [15:0]          s4_cfg_epoch;
    logic [15:0]          s4_stream_id;

    // Stage 5: Final sum & arithmetic shift >> 12
    logic signed [37:0]   s4_total;
    always_comb begin
        s4_total = $signed(s4_sum[0]) + $signed(s4_sum[1]) +
                   $signed(s4_sum[2]) + $signed(s4_sum[3]);
    end

    integer k;
    always_ff @(posedge clk) begin
        if (rst) begin
            rst_sweeping   <= 1'b1;
            rst_addr       <= '0;
            s0_valid       <= 1'b0;
            s1_valid       <= 1'b0;
            s2_valid       <= 1'b0;
            s3_valid       <= 1'b0;
            s4_valid       <= 1'b0;
            out_valid      <= 1'b0;
            cnt_gap_resets <= 32'd0;

            // Default Stage B4 tau=3.5 matched-filter coefficients
            fir_coeffs[0]  <= 16'sd113;
            fir_coeffs[1]  <= 16'sd151;
            fir_coeffs[2]  <= 16'sd201;
            fir_coeffs[3]  <= 16'sd267;
            fir_coeffs[4]  <= 16'sd355;
            fir_coeffs[5]  <= 16'sd473;
            fir_coeffs[6]  <= 16'sd629;
            fir_coeffs[7]  <= 16'sd837;
            fir_coeffs[8]  <= 16'sd1114;
            fir_coeffs[9]  <= 16'sd1482;
            fir_coeffs[10] <= 16'sd1972;
            fir_coeffs[11] <= 16'sd2624;
            fir_coeffs[12] <= 16'sd3492;
            fir_coeffs[13] <= 16'sd4647;
            fir_coeffs[14] <= 16'sd6184;
            fir_coeffs[15] <= 16'sd8229;
        end else begin
            // Reset sweep
            if (rst_sweeping) begin
                if (rst_addr == CH_W'(N_CHANS - 1)) begin
                    rst_sweeping <= 1'b0;
                end else begin
                    rst_addr <= rst_addr + 1'b1;
                end
            end

            // Runtime FIR coefficient update (0xC002)
            if (fir_cfg_wr_en) begin
                for (k = 0; k < N_TAPS; k = k + 1) begin
                    fir_coeffs[k] <= fir_cfg_coeffs[k];
                end
            end

            // Stage 0
            s0_valid      <= in_valid;
            s0_proj       <= in_proj;
            s0_sat        <= in_sat;
            s0_thr        <= in_thr;
            s0_ch         <= in_ch;
            s0_chan_id    <= in_chan_id;
            s0_sample_idx <= in_sample_idx;
            s0_cfg_epoch  <= in_cfg_epoch;
            s0_stream_id  <= in_stream_id;
            s0_gap_first  <= in_gap_first;

            // Stage 1
            s1_valid      <= s0_valid;
            s1_proj       <= s0_proj;
            s1_sat        <= s0_sat;
            s1_thr        <= s0_thr;
            s1_ch         <= s0_ch;
            s1_chan_id    <= s0_chan_id;
            s1_sample_idx <= s0_sample_idx;
            s1_cfg_epoch  <= s0_cfg_epoch;
            s1_stream_id  <= s0_stream_id;
            s1_gap_first  <= s0_gap_first;

            // Stage 2: Capture 16 taps from RAM word + new sample
            s2_valid      <= s1_valid;
            s2_thr        <= s1_thr;
            s2_ch         <= s1_ch;
            s2_chan_id    <= s1_chan_id;
            s2_sample_idx <= s1_sample_idx;
            s2_cfg_epoch  <= s1_cfg_epoch;
            s2_stream_id  <= s1_stream_id;
            s2_do_reset   <= cur_do_reset;
            s2_fir_ready  <= (!cur_do_reset) && (cur_warmup_next >= 6'(N_TAPS));
            s2_win_sat    <= |cur_sat_next;

            if (s1_valid) begin
                if (cur_do_reset) begin
                    if (s1_ch == '0) begin
                        cnt_gap_resets <= cnt_gap_resets + 32'd1;
                    end
                    s2_taps[0] <= s1_proj;
                    for (k = 1; k < N_TAPS; k = k + 1) begin
                        s2_taps[k] <= 16'sd0;
                    end
                end else begin
                    s2_taps[0] <= s1_proj;
                    for (k = 1; k < N_TAPS; k = k + 1) begin
                        s2_taps[k] <= signed'(rd_hist[(k-1)*16 +: 16]);
                    end
                end
            end

            // Stage 3: 16 parallel multiplications
            s3_valid      <= s2_valid;
            s3_fir_ready  <= s2_fir_ready;
            s3_win_sat    <= s2_win_sat;
            s3_do_reset   <= s2_do_reset;
            s3_thr        <= s2_thr;
            s3_ch         <= s2_ch;
            s3_chan_id    <= s2_chan_id;
            s3_sample_idx <= s2_sample_idx;
            s3_cfg_epoch  <= s2_cfg_epoch;
            s3_stream_id  <= s2_stream_id;
            for (k = 0; k < N_TAPS; k = k + 1) begin
                s3_prod[k] <= s2_taps[k] * fir_coeffs[k];
            end

            // Stage 4: Adder tree level 1 (4 groups of 4)
            s4_valid      <= s3_valid;
            s4_fir_ready  <= s3_fir_ready;
            s4_win_sat    <= s3_win_sat;
            s4_do_reset   <= s3_do_reset;
            s4_thr        <= s3_thr;
            s4_ch         <= s3_ch;
            s4_chan_id    <= s3_chan_id;
            s4_sample_idx <= s3_sample_idx;
            s4_cfg_epoch  <= s3_cfg_epoch;
            s4_stream_id  <= s3_stream_id;
            s4_sum[0] <= $signed(s3_prod[0])  + $signed(s3_prod[1])  + $signed(s3_prod[2])  + $signed(s3_prod[3]);
            s4_sum[1] <= $signed(s3_prod[4])  + $signed(s3_prod[5])  + $signed(s3_prod[6])  + $signed(s3_prod[7]);
            s4_sum[2] <= $signed(s3_prod[8])  + $signed(s3_prod[9])  + $signed(s3_prod[10]) + $signed(s3_prod[11]);
            s4_sum[3] <= $signed(s3_prod[12]) + $signed(s3_prod[13]) + $signed(s3_prod[14]) + $signed(s3_prod[15]);

            // Stage 5: Final sum and arithmetic right shift by 13
            out_valid      <= s4_valid;
            out_y          <= s4_fir_ready ? 32'(s4_total >>> 13) : 32'sd0;
            out_fir_ready  <= s4_fir_ready;
            out_win_sat    <= s4_win_sat;
            out_do_reset   <= s4_do_reset;
            out_thr        <= s4_thr;
            out_ch         <= s4_ch;
            out_chan_id    <= s4_chan_id;
            out_sample_idx <= s4_sample_idx;
            out_cfg_epoch  <= s4_cfg_epoch;
            out_stream_id  <= s4_stream_id;
        end
    end

endmodule
