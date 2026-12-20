`timescale 1ns / 1ps
`default_nettype none

// ApertureForge Phonon Track (Phase 3 P2): Per-Channel Trigger FSM (Peak, Rise-Time, Width, Raw-Width, Deadtime)
// - Bit-exact match to scripts/phonon_1msps_model.py Ku5pPhononPipelineModel.run_channel().
// - Supports per-sample in_discont: resets that channel's FSM cleanly to ST_IDLE across packet gaps/epoch switches.
module af_phonon_trig_i32 #(
    parameter int N_CHANS = 256,
    parameter int CH_W    = $clog2(N_CHANS)
) (
    input  wire                  clk,
    input  wire                  rst,
    output wire                  init_done,

    // Runtime trigger parameters
    input  wire [7:0]            cfg_peak_win,  // e.g. 16 samples (16 us @ 1 MS/s)
    input  wire [7:0]            cfg_deadtime,  // e.g. 80 samples (80 us @ 1 MS/s)

    // Filtered stream input
    input  wire                  in_valid,
    input  wire signed [31:0]    in_y,
    input  wire                  in_fir_ready,
    input  wire                  in_win_sat,
    input  wire                  in_proj_above_thr,
    input  wire [4:0]            in_win_raw_above_cnt,
    input  wire signed [31:0]    in_thr,
    input  wire [CH_W-1:0]       in_ch,
    input  wire [1:0]            in_line_id,
    input  wire [63:0]           in_sample_idx,
    input  wire                  in_discont = 1'b0,

    // Per-channel trigger event output (to coincidence engine)
    output reg                   ev_valid,
    output reg  [CH_W-1:0]       ev_ch,
    output reg  [1:0]            ev_line_id,
    output reg  [63:0]           ev_trig_idx,
    output reg  [63:0]           ev_peak_idx,
    output reg  signed [31:0]    ev_peak_val,
    output reg  [7:0]            ev_rise_us,
    output reg  [7:0]            ev_width_us,
    output reg  [7:0]            ev_raw_width_us,
    output reg                   ev_sat,

    // Telemetry
    output reg  [31:0]           cnt_triggers
);

    localparam logic [1:0] ST_IDLE        = 2'd0;
    localparam logic [1:0] ST_PEAK_SEARCH = 2'd1;
    localparam logic [1:0] ST_DEADTIME    = 2'd2;

    // Packed per-channel state (187 bits):
    //   [1:0]     state
    //   [9:2]     cnt (win_cnt or dead_cnt)
    //   [17:10]   width_us
    //   [25:18]   raw_width_us
    //   [26]      peak_sat
    //   [58:27]   peak_val (int32)
    //   [122:59]  trig_idx (uint64)
    //   [186:123] peak_idx (uint64)
    localparam int STATE_W = 187;

    (* ram_style = "block" *) reg [STATE_W-1:0] state_ram [0:N_CHANS-1];

    reg            rst_sweeping;
    reg [CH_W-1:0] rst_addr;
    assign init_done = !rst_sweeping;

    // Stage 0: BRAM read aligned
    reg [STATE_W-1:0] s0_rd_raw;
    reg               s0_valid;
    reg signed [31:0] s0_y;
    reg               s0_fir_ready;
    reg               s0_win_sat;
    reg               s0_proj_above;
    reg [4:0]         s0_win_raw_cnt;
    reg signed [31:0] s0_thr;
    reg [CH_W-1:0]    s0_ch;
    reg [1:0]         s0_line_id;
    reg [63:0]        s0_sample_idx;
    reg               s0_discont;

    // Stage 1: DOA_REG aligned
    reg [STATE_W-1:0] s1_state;
    reg               s1_valid;
    reg signed [31:0] s1_y;
    reg               s1_fir_ready;
    reg               s1_win_sat;
    reg               s1_proj_above;
    reg [4:0]         s1_win_raw_cnt;
    reg signed [31:0] s1_thr;
    reg [CH_W-1:0]    s1_ch;
    reg [1:0]         s1_line_id;
    reg [63:0]        s1_sample_idx;
    reg               s1_discont;

    wire [1:0]         cur_state     = s1_state[1:0];
    wire [7:0]         cur_cnt       = s1_state[9:2];
    wire [7:0]         cur_width     = s1_state[17:10];
    wire [7:0]         cur_raw_width = s1_state[25:18];
    wire               cur_peak_sat  = s1_state[26];
    wire signed [31:0] cur_peak_val  = $signed(s1_state[58:27]);
    wire [63:0]        cur_trig_idx  = s1_state[122:59];
    wire [63:0]        cur_peak_idx  = s1_state[186:123];

    // Combinational next-state logic
    logic [1:0]         nxt_state;
    logic [7:0]         nxt_cnt;
    logic [7:0]         nxt_width;
    logic [7:0]         nxt_raw_width;
    logic               nxt_peak_sat;
    logic signed [31:0] nxt_peak_val;
    logic [63:0]        nxt_trig_idx;
    logic [63:0]        nxt_peak_idx;
    logic               fire_ev;
    logic [7:0]         fire_rise_us;

    always_comb begin
        nxt_state     = cur_state;
        nxt_cnt       = cur_cnt;
        nxt_width     = cur_width;
        nxt_raw_width = cur_raw_width;
        nxt_peak_sat  = cur_peak_sat;
        nxt_peak_val  = cur_peak_val;
        nxt_trig_idx  = cur_trig_idx;
        nxt_peak_idx  = cur_peak_idx;
        fire_ev       = 1'b0;
        fire_rise_us  = 8'd0;

        if (s1_discont) begin
            nxt_state     = ST_IDLE;
            nxt_cnt       = 8'd0;
            nxt_width     = 8'd0;
            nxt_raw_width = 8'd0;
            nxt_peak_sat  = 1'b0;
            nxt_peak_val  = 32'sd0;
            nxt_trig_idx  = 64'd0;
            nxt_peak_idx  = 64'd0;
            fire_ev       = 1'b0;
        end else if (s1_fir_ready) begin
            case (cur_state)
                ST_IDLE: begin
                    if (s1_y >= s1_thr) begin
                        nxt_state     = ST_PEAK_SEARCH;
                        nxt_cnt       = 8'd1;
                        nxt_width     = 8'd1;
                        nxt_raw_width = {3'd0, s1_win_raw_cnt};
                        nxt_peak_sat  = s1_win_sat;
                        nxt_peak_val  = s1_y;
                        nxt_trig_idx  = s1_sample_idx;
                        nxt_peak_idx  = s1_sample_idx;
                    end
                end

                ST_PEAK_SEARCH: begin
                    if (s1_y >= s1_thr) begin
                        nxt_width = (cur_width == 8'hFF) ? 8'hFF : (cur_width + 8'd1);
                    end
                    if (s1_proj_above) begin
                        nxt_raw_width = (cur_raw_width == 8'hFF) ? 8'hFF : (cur_raw_width + 8'd1);
                    end
                    if (s1_y > cur_peak_val) begin
                        nxt_peak_val = s1_y;
                        nxt_peak_idx = s1_sample_idx;
                        nxt_peak_sat = cur_peak_sat | s1_win_sat;
                    end
                    if ((cur_cnt + 8'd1) >= cfg_peak_win) begin
                        fire_ev      = 1'b1;
                        fire_rise_us = 8'(nxt_peak_idx - cur_trig_idx);
                        nxt_state    = (cfg_deadtime == 8'd0) ? ST_IDLE : ST_DEADTIME;
                        nxt_cnt      = cfg_deadtime;
                    end else begin
                        nxt_cnt = cur_cnt + 8'd1;
                    end
                end

                ST_DEADTIME: begin
                    if (cur_cnt <= 8'd1) begin
                        nxt_state = ST_IDLE;
                        nxt_cnt   = 8'd0;
                    end else begin
                        nxt_cnt = cur_cnt - 8'd1;
                    end
                end

                default: begin
                    nxt_state = ST_IDLE;
                    nxt_cnt   = 8'd0;
                end
            endcase
        end
    end

    wire [STATE_W-1:0] nxt_state_packed = {
        nxt_peak_idx,
        nxt_trig_idx,
        nxt_peak_val,
        nxt_peak_sat,
        nxt_raw_width,
        nxt_width,
        nxt_cnt,
        nxt_state
    };

    wire               ram_wr_en   = rst_sweeping ? 1'b1 : s1_valid;
    wire [CH_W-1:0]    ram_wr_addr = rst_sweeping ? rst_addr : s1_ch;
    wire [STATE_W-1:0] ram_wr_dat  = rst_sweeping ? {STATE_W{1'b0}} : nxt_state_packed;

    always @(posedge clk) begin
        if (ram_wr_en) begin
            state_ram[ram_wr_addr] <= ram_wr_dat;
        end
        s0_rd_raw <= state_ram[in_ch];
        s1_state  <= s0_rd_raw;
    end

    always @(posedge clk) begin
        if (rst) begin
            rst_sweeping <= 1'b1;
            rst_addr     <= {CH_W{1'b0}};
            s0_valid     <= 1'b0;
            s1_valid     <= 1'b0;
            ev_valid     <= 1'b0;
            cnt_triggers <= 32'd0;
        end else begin
            if (rst_sweeping) begin
                if (rst_addr == CH_W'(N_CHANS - 1)) begin
                    rst_sweeping <= 1'b0;
                end else begin
                    rst_addr <= rst_addr + 1'b1;
                end
            end

            // Stage 0
            s0_valid       <= in_valid & init_done;
            s0_y           <= in_y;
            s0_fir_ready   <= in_fir_ready;
            s0_win_sat     <= in_win_sat;
            s0_proj_above  <= in_proj_above_thr;
            s0_win_raw_cnt <= in_win_raw_above_cnt;
            s0_thr         <= in_thr;
            s0_ch          <= in_ch;
            s0_line_id     <= in_line_id;
            s0_sample_idx  <= in_sample_idx;
            s0_discont     <= in_discont;

            // Stage 1
            s1_valid       <= s0_valid;
            s1_y           <= s0_y;
            s1_fir_ready   <= s0_fir_ready;
            s1_win_sat     <= s0_win_sat;
            s1_proj_above  <= s0_proj_above;
            s1_win_raw_cnt <= s0_win_raw_cnt;
            s1_thr         <= s0_thr;
            s1_ch          <= s0_ch;
            s1_line_id     <= s0_line_id;
            s1_sample_idx  <= s0_sample_idx;
            s1_discont     <= s0_discont;

            // Stage 2: Event register
            ev_valid <= s1_valid & fire_ev;
            if (s1_valid && fire_ev) begin
                ev_ch           <= s1_ch;
                ev_line_id      <= s1_line_id;
                ev_trig_idx     <= cur_trig_idx;
                ev_peak_idx     <= nxt_peak_idx;
                ev_peak_val     <= nxt_peak_val;
                ev_rise_us      <= fire_rise_us;
                ev_width_us     <= nxt_width;
                ev_raw_width_us <= nxt_raw_width;
                ev_sat          <= nxt_peak_sat;
                cnt_triggers    <= cnt_triggers + 32'd1;
            end
        end
    end

endmodule
`default_nettype wire
