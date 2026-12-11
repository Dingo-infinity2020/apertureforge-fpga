`timescale 1ns / 1ps

// ApertureForge Stage B5: KIDs Per-Channel Trigger, Peak Search, Deadtime & 32-Byte Event Packer
// - Upgraded to Simple Dual-Port BRAM (1024 x 206-bit = 6 BRAM36) supporting up to 1024 channels.
// - Automatic N_CHANS-cycle BRAM reset sweep on rst deassertion (4.096 us @ 250 MHz for 1024 ch).
// - 4-stage pipeline (BRAM read + DOA_REG + RMW FSM + event clamp/pack) for clean 250 MHz closure.
// - Bit-exact match to scripts/kids0_ref_model.py and scripts/kids1_1024ch_ref_model.py.
module af_kids_trig #(
    parameter int N_CHANS      = 1024,
    parameter int CH_W         = $clog2(N_CHANS),
    parameter int PEAK_WIN     = 8,
    parameter int DEADTIME     = 24,
    parameter logic [15:0] MAGIC_VER = 16'hAF10,
    parameter int USE_URAM     = 0
) (
    input  logic                 clk,
    input  logic                 rst,
    output logic                 init_done,

    // Filtered sample input
    input  logic                 in_valid,
    input  logic signed [31:0]   in_y,
    input  logic                 in_fir_ready,
    input  logic                 in_win_sat,
    input  logic                 in_do_reset,
    input  logic signed [31:0]   in_thr,
    input  logic [CH_W-1:0]      in_ch,
    input  logic [15:0]          in_chan_id,
    input  logic [63:0]          in_sample_idx,
    input  logic [15:0]          in_cfg_epoch,
    input  logic [15:0]          in_stream_id,

    // 256-bit (32-byte) event pulse output (into downstream FIFO)
    output logic                 ev_valid,
    output logic [255:0]         ev_data,

    // Telemetry
    output logic [31:0]          cnt_triggers,
    output logic [31:0]          cnt_deadtime_suppr
);

    localparam logic [1:0] ST_IDLE        = 2'd0;
    localparam logic [1:0] ST_PEAK_SEARCH = 2'd1;
    localparam logic [1:0] ST_DEADTIME    = 2'd2;

    // Packed per-channel state layout (206 bits -> 6 x BRAM36 for N_CHANS=1024):
    //   [1:0]     t_state
    //   [9:2]     t_cnt
    //   [41:10]   t_peak_val (int32)
    //   [105:42]  t_peak_idx (uint64)
    //   [137:106] t_peak_pre (int32)
    //   [169:138] t_peak_post (int32)
    //   [170]     t_peak_sat
    //   [171]     t_peak_pg
    //   [172]     t_capture_post
    //   [204:173] prev_y (int32)
    //   [205]     post_gap_pending
    localparam int STATE_W = 206;

    // Reset sweep FSM
    logic            rst_sweeping;
    logic [CH_W-1:0] rst_addr;
    assign init_done = !rst_sweeping;

    // Stage 0: BRAM read + input register
    logic [STATE_W-1:0]   s0_rd_raw;
    logic                 s0_valid;
    logic signed [31:0]   s0_y;
    logic                 s0_fir_ready;
    logic                 s0_win_sat;
    logic                 s0_do_reset;
    logic signed [31:0]   s0_thr;
    logic [CH_W-1:0]      s0_ch;
    logic [15:0]          s0_chan_id;
    logic [63:0]          s0_sample_idx;
    logic [15:0]          s0_cfg_epoch;
    logic [15:0]          s0_stream_id;

    // Stage 1: BRAM output register (DOA_REG) + aligned metadata
    logic [STATE_W-1:0]   s1_state;
    logic                 s1_valid;
    logic signed [31:0]   s1_y;
    logic                 s1_fir_ready;
    logic                 s1_win_sat;
    logic                 s1_do_reset;
    logic signed [31:0]   s1_thr;
    logic [CH_W-1:0]      s1_ch;
    logic [15:0]          s1_chan_id;
    logic [63:0]          s1_sample_idx;
    logic [15:0]          s1_cfg_epoch;
    logic [15:0]          s1_stream_id;

    // Unpack Stage 1 state
    logic [1:0]         cur_state;
    logic [7:0]         cur_cnt;
    logic signed [31:0] cur_peak_val;
    logic [63:0]        cur_peak_idx;
    logic signed [31:0] cur_peak_pre;
    logic signed [31:0] cur_peak_post;
    logic               cur_peak_sat;
    logic               cur_peak_pg;
    logic               cur_capture_post;
    logic signed [31:0] cur_prev_y;
    logic               cur_post_gap_pending;

    assign cur_state            = s1_state[1:0];
    assign cur_cnt              = s1_state[9:2];
    assign cur_peak_val         = signed'(s1_state[41:10]);
    assign cur_peak_idx         = s1_state[105:42];
    assign cur_peak_pre         = signed'(s1_state[137:106]);
    assign cur_peak_post        = signed'(s1_state[169:138]);
    assign cur_peak_sat         = s1_state[170];
    assign cur_peak_pg          = s1_state[171];
    assign cur_capture_post     = s1_state[172];
    assign cur_prev_y           = signed'(s1_state[204:173]);
    assign cur_post_gap_pending = s1_state[205];

    // Combinational next-state computation for Stage 1 -> Stage 2 RMW write
    logic [1:0]         nxt_state;
    logic [7:0]         nxt_cnt;
    logic signed [31:0] nxt_peak_val;
    logic [63:0]        nxt_peak_idx;
    logic signed [31:0] nxt_peak_pre;
    logic signed [31:0] nxt_peak_post;
    logic               nxt_peak_sat;
    logic               nxt_peak_pg;
    logic               nxt_capture_post;
    logic signed [31:0] nxt_prev_y;
    logic               nxt_post_gap_pending;

    logic               fire_ev_comb;
    logic               dt_suppr_comb;
    logic [15:0]        fire_qflags_comb;
    logic [STATE_W-1:0] nxt_state_packed;

    always_comb begin
        nxt_state            = cur_state;
        nxt_cnt              = cur_cnt;
        nxt_peak_val         = cur_peak_val;
        nxt_peak_idx         = cur_peak_idx;
        nxt_peak_pre         = cur_peak_pre;
        nxt_peak_post        = cur_peak_post;
        nxt_peak_sat         = cur_peak_sat;
        nxt_peak_pg          = cur_peak_pg;
        nxt_capture_post     = cur_capture_post;
        nxt_prev_y           = cur_prev_y;
        nxt_post_gap_pending = cur_post_gap_pending;

        fire_ev_comb     = 1'b0;
        dt_suppr_comb    = 1'b0;
        fire_qflags_comb = 16'd0;

        if (s1_do_reset) begin
            nxt_state            = ST_IDLE;
            nxt_cnt              = 8'd0;
            nxt_post_gap_pending = 1'b1;
            nxt_prev_y           = s1_y;
        end else begin
            nxt_prev_y = s1_y;
            if (s1_fir_ready) begin
                case (cur_state)
                    ST_IDLE: begin
                        if (s1_y >= s1_thr) begin
                            nxt_state            = ST_PEAK_SEARCH;
                            nxt_cnt              = 8'd1;
                            nxt_peak_val         = s1_y;
                            nxt_peak_idx         = s1_sample_idx;
                            nxt_peak_pre         = cur_prev_y;
                            nxt_peak_post        = s1_y;
                            nxt_peak_sat         = s1_win_sat;
                            nxt_peak_pg          = cur_post_gap_pending;
                            nxt_capture_post     = 1'b1;
                            nxt_post_gap_pending = 1'b0;
                        end
                    end

                    ST_PEAK_SEARCH: begin
                        nxt_peak_post    = cur_capture_post ? s1_y : cur_peak_post;
                        nxt_capture_post = 1'b0;
                        nxt_peak_sat     = cur_peak_sat | s1_win_sat;
                        if (s1_y > cur_peak_val) begin
                            nxt_peak_val     = s1_y;
                            nxt_peak_idx     = s1_sample_idx;
                            nxt_peak_pre     = cur_prev_y;
                            nxt_peak_post    = s1_y;
                            nxt_capture_post = 1'b1;
                        end
                        if ((cur_cnt + 8'd1) >= 8'(PEAK_WIN)) begin
                            fire_ev_comb     = 1'b1;
                            fire_qflags_comb = {14'd0, cur_peak_pg, nxt_peak_sat};
                            nxt_state        = ST_DEADTIME;
                            nxt_cnt          = 8'd0;
                        end else begin
                            nxt_cnt          = cur_cnt + 8'd1;
                        end
                    end

                    ST_DEADTIME: begin
                        if ((s1_y >= s1_thr) && (cur_prev_y < s1_thr)) begin
                            dt_suppr_comb = 1'b1;
                        end
                        if ((cur_cnt + 8'd1) >= 8'(DEADTIME)) begin
                            nxt_state = ST_IDLE;
                            nxt_cnt   = 8'd0;
                        end else begin
                            nxt_cnt   = cur_cnt + 8'd1;
                        end
                    end

                    default: begin
                        nxt_state = ST_IDLE;
                        nxt_cnt   = 8'd0;
                    end
                endcase
            end
        end

        nxt_state_packed = {
            nxt_post_gap_pending,
            nxt_prev_y,
            nxt_capture_post,
            nxt_peak_pg,
            nxt_peak_sat,
            nxt_peak_post,
            nxt_peak_pre,
            nxt_peak_idx,
            nxt_peak_val,
            nxt_cnt,
            nxt_state
        };
    end

    // SDP BRAM write port (separate always_ff without reset for clean BRAM36 inference)
    logic               ram_wr_en;
    logic [CH_W-1:0]    ram_wr_addr;
    logic [STATE_W-1:0] ram_wr_data;

    assign ram_wr_en   = rst_sweeping || s1_valid;
    assign ram_wr_addr = rst_sweeping ? rst_addr : s1_ch;
    assign ram_wr_data = rst_sweeping ? '0 : nxt_state_packed;

    generate
        if (USE_URAM != 0) begin : gen_uram
            (* ram_style = "ultra" *) logic [STATE_W-1:0] state_ram [0:N_CHANS-1];
            always_ff @(posedge clk) begin
                if (ram_wr_en) begin
                    state_ram[ram_wr_addr] <= ram_wr_data;
                end
                s0_rd_raw <= state_ram[in_ch];
                s1_state  <= s0_rd_raw;
            end
        end else begin : gen_bram
            (* ram_style = "block" *) logic [STATE_W-1:0] state_ram [0:N_CHANS-1];
            always_ff @(posedge clk) begin
                if (ram_wr_en) begin
                    state_ram[ram_wr_addr] <= ram_wr_data;
                end
                s0_rd_raw <= state_ram[in_ch];
                s1_state  <= s0_rd_raw;
            end
        end
    endgenerate

    // Stage 2: Event staging register (breaks BRAM+compare from clamp+pack)
    logic               s2_ev_fire;
    logic signed [31:0] s2_peak_val;
    logic [63:0]        s2_peak_idx;
    logic signed [31:0] s2_peak_pre;
    logic signed [31:0] s2_peak_post;
    logic [15:0]        s2_qflags;
    logic [15:0]        s2_cfg_epoch;
    logic [15:0]        s2_chan_id;
    logic [15:0]        s2_stream_id;

    logic [31:0]        ev_seq;

    // Helpers for Stage 3 event packing
    function automatic logic signed [15:0] clamp_s16(input logic signed [31:0] v);
        if (v > 32'sd32767)       clamp_s16 = 16'sd32767;
        else if (v < -32'sd32768) clamp_s16 = -16'sd32768;
        else                      clamp_s16 = v[15:0];
    endfunction

    function automatic logic signed [15:0] clamp_sub_q12(input logic signed [31:0] v);
        if (v > 32'sd2048)        clamp_sub_q12 = 16'sd2048;
        else if (v < -32'sd2048)  clamp_sub_q12 = -16'sd2048;
        else                      clamp_sub_q12 = v[15:0];
    endfunction

    logic signed [31:0] sub_raw;
    logic signed [15:0] sub_q12, pre_hi, post_hi;

    always_comb begin
        sub_raw = (s2_peak_post - s2_peak_pre) >>> 5;
        sub_q12 = clamp_sub_q12(sub_raw);
        pre_hi  = clamp_s16(s2_peak_pre >>> 3);
        post_hi = clamp_s16(s2_peak_post >>> 3);
    end

    always_ff @(posedge clk) begin
        if (rst) begin
            rst_sweeping       <= 1'b1;
            rst_addr           <= '0;
            s0_valid           <= 1'b0;
            s0_y               <= 32'sd0;
            s0_fir_ready       <= 1'b0;
            s0_win_sat         <= 1'b0;
            s0_do_reset        <= 1'b0;
            s0_thr             <= 32'sd0;
            s0_ch              <= '0;
            s0_chan_id         <= 16'd0;
            s0_sample_idx      <= 64'd0;
            s0_cfg_epoch       <= 16'd0;
            s0_stream_id       <= 16'd0;

            s1_valid           <= 1'b0;
            s1_y               <= 32'sd0;
            s1_fir_ready       <= 1'b0;
            s1_win_sat         <= 1'b0;
            s1_do_reset        <= 1'b0;
            s1_thr             <= 32'sd0;
            s1_ch              <= '0;
            s1_chan_id         <= 16'd0;
            s1_sample_idx      <= 64'd0;
            s1_cfg_epoch       <= 16'd0;
            s1_stream_id       <= 16'd0;

            s2_ev_fire         <= 1'b0;
            s2_peak_val        <= 32'sd0;
            s2_peak_idx        <= 64'd0;
            s2_peak_pre        <= 32'sd0;
            s2_peak_post       <= 32'sd0;
            s2_qflags          <= 16'd0;
            s2_cfg_epoch       <= 16'd0;
            s2_chan_id         <= 16'd0;
            s2_stream_id       <= 16'd0;

            ev_seq             <= 32'd0;
            ev_valid           <= 1'b0;
            ev_data            <= 256'd0;
            cnt_triggers       <= 32'd0;
            cnt_deadtime_suppr <= 32'd0;
        end else begin
            // Reset sweep
            if (rst_sweeping) begin
                if (rst_addr == CH_W'(N_CHANS - 1)) begin
                    rst_sweeping <= 1'b0;
                end else begin
                    rst_addr <= rst_addr + 1'b1;
                end
            end

            // Stage 0
            s0_valid      <= in_valid;
            s0_y          <= in_y;
            s0_fir_ready  <= in_fir_ready;
            s0_win_sat    <= in_win_sat;
            s0_do_reset   <= in_do_reset;
            s0_thr        <= in_thr;
            s0_ch         <= in_ch;
            s0_chan_id    <= in_chan_id;
            s0_sample_idx <= in_sample_idx;
            s0_cfg_epoch  <= in_cfg_epoch;
            s0_stream_id  <= in_stream_id;

            // Stage 1
            s1_valid      <= s0_valid;
            s1_y          <= s0_y;
            s1_fir_ready  <= s0_fir_ready;
            s1_win_sat    <= s0_win_sat;
            s1_do_reset   <= s0_do_reset;
            s1_thr        <= s0_thr;
            s1_ch         <= s0_ch;
            s1_chan_id    <= s0_chan_id;
            s1_sample_idx <= s0_sample_idx;
            s1_cfg_epoch  <= s0_cfg_epoch;
            s1_stream_id  <= s0_stream_id;

            // Stage 2: capture fired event + deadtime telemetry
            s2_ev_fire <= s1_valid && fire_ev_comb;
            if (s1_valid && fire_ev_comb) begin
                s2_peak_val  <= nxt_peak_val;
                s2_peak_idx  <= nxt_peak_idx;
                s2_peak_pre  <= nxt_peak_pre;
                s2_peak_post <= nxt_peak_post;
                s2_qflags    <= fire_qflags_comb;
                s2_cfg_epoch <= s1_cfg_epoch;
                s2_chan_id   <= s1_chan_id;
                s2_stream_id <= s1_stream_id;
            end
            if (s1_valid && dt_suppr_comb) begin
                cnt_deadtime_suppr <= cnt_deadtime_suppr + 32'd1;
            end

            // Stage 3: pack 32-byte (256-bit) little-endian ICD v1.0/v1.1 event record
            ev_valid <= s2_ev_fire;
            if (s2_ev_fire) begin
                ev_data <= {
                    ev_seq,
                    s2_stream_id,
                    post_hi,
                    pre_hi,
                    sub_q12,
                    s2_peak_val,
                    s2_peak_idx,
                    s2_qflags,
                    s2_cfg_epoch,
                    s2_chan_id,
                    MAGIC_VER
                };
                ev_seq       <= ev_seq + 32'd1;
                cnt_triggers <= cnt_triggers + 32'd1;
            end
        end
    end

endmodule
