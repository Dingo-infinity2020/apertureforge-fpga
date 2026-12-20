`timescale 1ns / 1ps
`default_nettype none

// ApertureForge Phonon Track (Phase 3 P2): 16-Tap TDM int32 Matched Filter (250 MHz, up to 256 ch)
// - Stores per-channel 15-sample int32 history + 15-bit sat mask + 15-bit raw_above_thr mask + 5-bit fill count.
// - Tracks unfiltered raw_above_thr count across the 16-tap FIR window to enable zero-cost 1-us glitch discrimination.
// - Supports per-sample in_discont: when asserted, resets that channel's filled count, sat_hist, and raw_hist
//   so stale pre-gap samples never leak across packet gaps or epoch switches (fir_ready stays 0 for N_TAPS-1 samples).
// - Bit-exact match to scripts/phonon_1msps_model.py.
module af_phonon_fir_i32 #(
    parameter int N_CHANS   = 256,
    parameter int N_TAPS    = 16,
    parameter int FIR_SHIFT = 14,
    parameter int CH_W      = $clog2(N_CHANS)
) (
    input  wire                  clk,
    input  wire                  rst,
    output wire                  init_done,

    // Runtime global 16-tap signed int16 FIR coefficient write port
    input  wire                  fir_cfg_wr_en,
    input  wire signed [15:0]    fir_cfg_coeffs [0:N_TAPS-1],

    // Projected sample input
    input  wire                  in_valid,
    input  wire signed [31:0]    in_proj,
    input  wire                  in_sat,
    input  wire signed [31:0]    in_thr,
    input  wire [CH_W-1:0]       in_ch,
    input  wire [1:0]            in_line_id,
    input  wire [63:0]           in_sample_idx,
    input  wire                  in_discont = 1'b0,

    // Filtered output + unfiltered glitch-discrimination features
    output reg                   out_valid,
    output reg  signed [31:0]    out_y,
    output reg                   out_fir_ready,
    output reg                   out_win_sat,
    output reg                   out_proj_above_thr,
    output reg  [4:0]            out_win_raw_above_cnt,
    output reg  signed [31:0]    out_thr,
    output reg  [CH_W-1:0]       out_ch,
    output reg  [1:0]            out_line_id,
    output reg  [63:0]           out_sample_idx,
    output reg                   out_discont
);

    localparam int HIST_W  = (N_TAPS - 1) * 32; // 480 bits
    localparam int SAT_W   = N_TAPS - 1;        // 15 bits
    localparam int RAW_W   = N_TAPS - 1;        // 15 bits
    localparam int STATE_W = HIST_W + SAT_W + RAW_W + 5; // 515 bits

    // Default 1 MS/s matched filter coeffs (tau_rise=2.0 us, tau_decay=35.0 us, Q14 sum)
    reg signed [15:0] fir_coeffs [0:N_TAPS-1];

    // BRAM state storage
    (* ram_style = "block" *) reg [STATE_W-1:0] state_ram [0:N_CHANS-1];

    // Reset sweep FSM
    reg            rst_sweeping;
    reg [CH_W-1:0] rst_addr;
    assign init_done = !rst_sweeping;

    // Stage 0: BRAM read aligned
    reg [STATE_W-1:0] s0_rd_raw;
    reg               s0_valid;
    reg signed [31:0] s0_proj;
    reg               s0_sat;
    reg signed [31:0] s0_thr;
    reg [CH_W-1:0]    s0_ch;
    reg [1:0]         s0_line_id;
    reg [63:0]        s0_sample_idx;
    reg               s0_discont;

    // Stage 1: DOA_REG aligned
    reg [STATE_W-1:0] s1_state;
    reg               s1_valid;
    reg signed [31:0] s1_proj;
    reg               s1_sat;
    reg signed [31:0] s1_thr;
    reg [CH_W-1:0]    s1_ch;
    reg [1:0]         s1_line_id;
    reg [63:0]        s1_sample_idx;
    reg               s1_discont;

    // Unpack Stage 1 state
    wire [HIST_W-1:0] s1_hist_flat = s1_state[HIST_W-1:0];
    wire [SAT_W-1:0]  s1_sat_hist  = s1_state[HIST_W + SAT_W - 1 : HIST_W];
    wire [RAW_W-1:0]  s1_raw_hist  = s1_state[HIST_W + SAT_W + RAW_W - 1 : HIST_W + SAT_W];
    wire [4:0]        s1_filled    = s1_state[STATE_W-1 : HIST_W + SAT_W + RAW_W];

    // Invalidate pre-gap history when s1_discont is asserted
    wire [4:0]       eff_filled   = s1_discont ? 5'd0           : s1_filled;
    wire [SAT_W-1:0] eff_sat_hist = s1_discont ? {SAT_W{1'b0}}  : s1_sat_hist;
    wire [RAW_W-1:0] eff_raw_hist = s1_discont ? {RAW_W{1'b0}}  : s1_raw_hist;

    wire s1_proj_above = (s1_proj >= s1_thr);
    wire [4:0] s1_nxt_filled = (eff_filled < 5'(N_TAPS)) ? (eff_filled + 5'd1) : 5'(N_TAPS);
    wire       s1_fir_ready  = (s1_nxt_filled >= 5'(N_TAPS));
    wire       s1_win_sat    = s1_sat | (|eff_sat_hist);

    // Popcount of {eff_raw_hist, s1_proj_above} (16 bits -> 0..16)
    logic [4:0] s1_raw_popcnt;
    integer pc_i;
    always_comb begin
        s1_raw_popcnt = {4'd0, s1_proj_above};
        for (pc_i = 0; pc_i < RAW_W; pc_i = pc_i + 1) begin
            s1_raw_popcnt = s1_raw_popcnt + {4'd0, eff_raw_hist[pc_i]};
        end
    end

    // Assemble next BRAM state (shift newest sample into tap 0, dropping oldest)
    wire [HIST_W-1:0] s1_nxt_hist = {s1_hist_flat[HIST_W-33:0], s1_proj};
    wire [SAT_W-1:0]  s1_nxt_sat  = {eff_sat_hist[SAT_W-2:0], s1_sat};
    wire [RAW_W-1:0]  s1_nxt_raw  = {eff_raw_hist[RAW_W-2:0], s1_proj_above};
    wire [STATE_W-1:0] s1_nxt_state = {s1_nxt_filled, s1_nxt_raw, s1_nxt_sat, s1_nxt_hist};

    // Dedicated BRAM write/read block
    wire              ram_wr_en   = rst_sweeping ? 1'b1 : s1_valid;
    wire [CH_W-1:0]   ram_wr_addr = rst_sweeping ? rst_addr : s1_ch;
    wire [STATE_W-1:0] ram_wr_dat = rst_sweeping ? {STATE_W{1'b0}} : s1_nxt_state;

    always @(posedge clk) begin
        if (ram_wr_en) begin
            state_ram[ram_wr_addr] <= ram_wr_dat;
        end
        s0_rd_raw <= state_ram[in_ch];
        s1_state  <= s0_rd_raw;
    end

    // Stage 2: 16 parallel int32 x int16 multiplies -> 48-bit products
    reg               s2_valid;
    reg signed [47:0] s2_prod [0:N_TAPS-1];
    reg               s2_fir_ready;
    reg               s2_win_sat;
    reg               s2_proj_above;
    reg [4:0]         s2_raw_popcnt;
    reg signed [31:0] s2_thr;
    reg [CH_W-1:0]    s2_ch;
    reg [1:0]         s2_line_id;
    reg [63:0]        s2_sample_idx;
    reg               s2_discont;

    // Stage 3: 4 partial sums of 4 taps -> 50-bit
    reg               s3_valid;
    reg signed [49:0] s3_psum [0:3];
    reg               s3_fir_ready;
    reg               s3_win_sat;
    reg               s3_proj_above;
    reg [4:0]         s3_raw_popcnt;
    reg signed [31:0] s3_thr;
    reg [CH_W-1:0]    s3_ch;
    reg [1:0]         s3_line_id;
    reg [63:0]        s3_sample_idx;
    reg               s3_discont;

    // Stage 4: Final 52-bit sum + round-shift + clamp
    reg               s4_valid;
    reg signed [51:0] s4_acc;
    reg               s4_fir_ready;
    reg               s4_win_sat;
    reg               s4_proj_above;
    reg [4:0]         s4_raw_popcnt;
    reg signed [31:0] s4_thr;
    reg [CH_W-1:0]    s4_ch;
    reg [1:0]         s4_line_id;
    reg [63:0]        s4_sample_idx;
    reg               s4_discont;

    logic signed [51:0] s4_rounded;
    logic signed [51:0] s4_shifted;
    logic signed [31:0] s4_clamped;
    logic               s4_y_sat;

    localparam logic signed [51:0] ROUND_BIAS = (FIR_SHIFT > 0) ? (52'sd1 <<< (FIR_SHIFT - 1)) : 52'sd0;

    always_comb begin
        s4_rounded = s4_acc + ROUND_BIAS;
        s4_shifted = s4_rounded >>> FIR_SHIFT;
        if (s4_shifted > 52'sd2147483647) begin
            s4_clamped = 32'sd2147483647;
            s4_y_sat   = 1'b1;
        end else if (s4_shifted < -52'sd2147483648) begin
            s4_clamped = -32'sd2147483648;
            s4_y_sat   = 1'b1;
        end else begin
            s4_clamped = s4_shifted[31:0];
            s4_y_sat   = 1'b0;
        end
    end

    integer k;
    always @(posedge clk) begin
        if (rst) begin
            rst_sweeping <= 1'b1;
            rst_addr     <= {CH_W{1'b0}};
            s0_valid     <= 1'b0;
            s1_valid     <= 1'b0;
            s2_valid     <= 1'b0;
            s3_valid     <= 1'b0;
            s4_valid     <= 1'b0;
            out_valid    <= 1'b0;
            out_discont  <= 1'b0;
            // Initialize to uniform 1024 (sum=16384) until runtime config loads exact matched filter
            for (k = 0; k < N_TAPS; k = k + 1) begin
                fir_coeffs[k] <= 16'sd1024;
            end
        end else begin
            if (rst_sweeping) begin
                if (rst_addr == CH_W'(N_CHANS - 1)) begin
                    rst_sweeping <= 1'b0;
                end else begin
                    rst_addr <= rst_addr + 1'b1;
                end
            end

            if (fir_cfg_wr_en) begin
                for (k = 0; k < N_TAPS; k = k + 1) begin
                    fir_coeffs[k] <= fir_cfg_coeffs[k];
                end
            end

            // Stage 0
            s0_valid      <= in_valid & init_done;
            s0_proj       <= in_proj;
            s0_sat        <= in_sat;
            s0_thr        <= in_thr;
            s0_ch         <= in_ch;
            s0_line_id    <= in_line_id;
            s0_sample_idx <= in_sample_idx;
            s0_discont    <= in_discont;

            // Stage 1
            s1_valid      <= s0_valid;
            s1_proj       <= s0_proj;
            s1_sat        <= s0_sat;
            s1_thr        <= s0_thr;
            s1_ch         <= s0_ch;
            s1_line_id    <= s0_line_id;
            s1_sample_idx <= s0_sample_idx;
            s1_discont    <= s0_discont;

            // Stage 2: 16 tap multiplications (tap 0 = newest s1_proj, tap 1..15 = s1_hist_flat)
            s2_valid      <= s1_valid;
            s2_prod[0]    <= $signed({{16{s1_proj[31]}}, s1_proj}) * $signed({{32{fir_coeffs[0][15]}}, fir_coeffs[0]});
            for (k = 1; k < N_TAPS; k = k + 1) begin
                s2_prod[k] <= $signed({{16{s1_hist_flat[(k-1)*32 + 31]}}, s1_hist_flat[(k-1)*32 +: 32]}) *
                              $signed({{32{fir_coeffs[k][15]}}, fir_coeffs[k]});
            end
            s2_fir_ready  <= s1_fir_ready;
            s2_win_sat    <= s1_win_sat;
            s2_proj_above <= s1_proj_above;
            s2_raw_popcnt <= s1_raw_popcnt;
            s2_thr        <= s1_thr;
            s2_ch         <= s1_ch;
            s2_line_id    <= s1_line_id;
            s2_sample_idx <= s1_sample_idx;
            s2_discont    <= s1_discont;

            // Stage 3: 4 partial sums
            s3_valid      <= s2_valid;
            for (k = 0; k < 4; k = k + 1) begin
                s3_psum[k] <= $signed({{2{s2_prod[k*4+0][47]}}, s2_prod[k*4+0]}) +
                              $signed({{2{s2_prod[k*4+1][47]}}, s2_prod[k*4+1]}) +
                              $signed({{2{s2_prod[k*4+2][47]}}, s2_prod[k*4+2]}) +
                              $signed({{2{s2_prod[k*4+3][47]}}, s2_prod[k*4+3]});
            end
            s3_fir_ready  <= s2_fir_ready;
            s3_win_sat    <= s2_win_sat;
            s3_proj_above <= s2_proj_above;
            s3_raw_popcnt <= s2_raw_popcnt;
            s3_thr        <= s2_thr;
            s3_ch         <= s2_ch;
            s3_line_id    <= s2_line_id;
            s3_sample_idx <= s2_sample_idx;
            s3_discont    <= s2_discont;

            // Stage 4: Final sum
            s4_valid      <= s3_valid;
            s4_acc        <= $signed({{2{s3_psum[0][49]}}, s3_psum[0]}) +
                             $signed({{2{s3_psum[1][49]}}, s3_psum[1]}) +
                             $signed({{2{s3_psum[2][49]}}, s3_psum[2]}) +
                             $signed({{2{s3_psum[3][49]}}, s3_psum[3]});
            s4_fir_ready  <= s3_fir_ready;
            s4_win_sat    <= s3_win_sat;
            s4_proj_above <= s3_proj_above;
            s4_raw_popcnt <= s3_raw_popcnt;
            s4_thr        <= s3_thr;
            s4_ch         <= s3_ch;
            s4_line_id    <= s3_line_id;
            s4_sample_idx <= s3_sample_idx;
            s4_discont    <= s3_discont;

            // Stage 5: Output register
            out_valid             <= s4_valid;
            out_y                 <= s4_clamped;
            out_fir_ready         <= s4_fir_ready;
            out_win_sat           <= s4_win_sat | s4_y_sat;
            out_proj_above_thr    <= s4_proj_above;
            out_win_raw_above_cnt <= s4_raw_popcnt;
            out_thr               <= s4_thr;
            out_ch                <= s4_ch;
            out_line_id           <= s4_line_id;
            out_sample_idx        <= s4_sample_idx;
            out_discont           <= s4_discont;
        end
    end

endmodule
`default_nettype wire
