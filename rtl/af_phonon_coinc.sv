`timescale 1ns / 1ps
`default_nettype none

// ApertureForge Phonon Track (Phase 3 P3): Real-Time Multi-Channel Coincidence & Phonon Burst Classifier
// - Upgraded to MAX_CLUSTER=256 and IN_FIFO_AW=9 (512-deep FWFT BRAM ingress FIFO) so a full
//   256-channel simultaneous burst never splits or drops.
// - Explicit cnt_overload if >MAX_CLUSTER events arrive within the same coincidence window
//   (no silent 64+1 cluster splitting).
// - Exact inclusive window boundary: (head_trig_idx - cl_t0) <= cfg_coinc_win_us belongs to cluster.
// - BRAM-backed cluster buffer with 1-cycle prefetch for clean 250 MHz timing and full backpressure safety.
module af_phonon_coinc #(
    parameter int N_CHANS     = 256,
    parameter int CH_W        = $clog2(N_CHANS),
    parameter int MAX_CLUSTER = 256,
    parameter int IN_FIFO_AW  = 9,  // 512-entry BRAM ingress FIFO
    parameter logic [15:0] MAGIC_VER = 16'hAF20
) (
    input  wire                  clk,
    input  wire                  rst,

    // Runtime coincidence & glitch classification parameters
    input  wire [15:0]           cfg_coinc_win_us,         // e.g. 20
    input  wire [7:0]            cfg_coinc_min_hits,       // e.g. 3
    input  wire [7:0]            cfg_glitch_max_raw_width, // e.g. 2
    input  wire [7:0]            cfg_peak_win,             // e.g. 16 (for timeout margin)

    // Current stream time tracker & end-of-run flush
    input  wire                  stream_time_valid,
    input  wire [63:0]           stream_sample_idx,
    input  wire                  flush_en,

    // Per-channel trigger event input
    input  wire                  ev_valid,
    input  wire [CH_W-1:0]       ev_ch,
    input  wire [1:0]            ev_line_id,
    input  wire [63:0]           ev_trig_idx,
    input  wire [63:0]           ev_peak_idx,
    input  wire signed [31:0]    ev_peak_val,
    input  wire [7:0]            ev_rise_us,
    input  wire [7:0]            ev_width_us,
    input  wire [7:0]            ev_raw_width_us,
    input  wire                  ev_sat,
    input  wire [1:0]            ev_npu_class = 2'd0,
    input  wire [2:0]            ev_npu_conf  = 3'd0,

    // 256-bit (32-byte) AXI-Stream classified hardware event output
    output reg  [255:0]          m_axis_ev_tdata,
    output wire [31:0]           m_axis_ev_tkeep,
    output reg                   m_axis_ev_tvalid,
    input  wire                  m_axis_ev_tready,
    output wire                  m_axis_ev_tlast,

    // Telemetry
    output reg  [31:0]           cnt_ev_single,
    output reg  [31:0]           cnt_ev_burst,
    output reg  [31:0]           cnt_ev_glitch,
    output reg  [31:0]           cnt_bursts,
    output reg  [31:0]           cnt_dropped,
    output reg  [31:0]           cnt_overload
);

    localparam logic [7:0] CLASS_SINGLE_EVENT = 8'd1;
    localparam logic [7:0] CLASS_PHONON_BURST = 8'd2;
    localparam logic [7:0] CLASS_FAST_GLITCH  = 8'd3;

    assign m_axis_ev_tkeep = 32'hFFFF_FFFF;
    assign m_axis_ev_tlast = 1'b1;

    // Pack trigger event into flat vector for ingress FIFO & cluster buffer
    // {npu_conf(3), npu_class(2), sat(1), raw_w(8), width(8), rise(8), peak_val(32), peak_idx(64), trig_idx(64), line(2), ch(CH_W)}
    localparam int EV_W = 3 + 2 + 1 + 8 + 8 + 8 + 32 + 64 + 64 + 2 + CH_W;

    wire [EV_W-1:0] ev_in_packed = {
        ev_npu_conf,
        ev_npu_class,
        ev_sat,
        ev_raw_width_us,
        ev_width_us,
        ev_rise_us,
        ev_peak_val,
        ev_peak_idx,
        ev_trig_idx,
        ev_line_id,
        ev_ch
    };

    // -------------------------------------------------------------------------
    // 1. FWFT BRAM Ingress FIFO (512 deep, absorbs bursts during cluster drain)
    // -------------------------------------------------------------------------
    localparam int IN_FIFO_DEPTH = (1 << IN_FIFO_AW);
    (* ram_style = "block" *) reg [EV_W-1:0] in_fifo [0:IN_FIFO_DEPTH-1];
    reg [IN_FIFO_AW:0] in_wr_ptr, in_rd_ptr;
    reg [EV_W-1:0]     in_out_reg;
    reg                in_out_vld;

    wire [IN_FIFO_AW:0] in_used = in_wr_ptr - in_rd_ptr;
    wire in_mem_empty  = (in_wr_ptr == in_rd_ptr);
    wire in_fifo_full  = (in_used >= (IN_FIFO_AW+1)'(IN_FIFO_DEPTH - 2));
    wire in_fifo_empty = !in_out_vld;
    wire in_all_empty  = !in_out_vld && in_mem_empty;
    wire [EV_W-1:0] fifo_head = in_out_reg;

    wire [CH_W-1:0] head_ch       = fifo_head[CH_W-1:0];
    wire [63:0]     head_trig_idx = fifo_head[CH_W+2 +: 64];

    // Track latest stream time
    reg [63:0] latest_sample_idx;
    always @(posedge clk) begin
        if (rst) begin
            latest_sample_idx <= 64'd0;
        end else if (stream_time_valid && (stream_sample_idx > latest_sample_idx)) begin
            latest_sample_idx <= stream_sample_idx;
        end
    end

    // -------------------------------------------------------------------------
    // 2. Active Cluster BRAM Buffer (up to MAX_CLUSTER=256 hits) & Drain FSM
    // -------------------------------------------------------------------------
    localparam int CL_AW = $clog2(MAX_CLUSTER);
    (* ram_style = "block" *) reg [EV_W-1:0] cl_buf [0:MAX_CLUSTER-1];
    reg [CL_AW:0]     cl_count;
    reg [CL_AW:0]     cl_drain_idx;
    reg               cl_active;
    reg [63:0]        cl_t0;
    reg [63:0]        cl_win_end_ts;
    reg [63:0]        cl_expire_ts;
    reg [16:0]        expire_margin_q;
    reg [N_CHANS-1:0] cl_hit_mask;
    reg [15:0]        cl_hit_count;
    reg               cl_is_burst;
    reg [15:0]        cl_burst_id;
    reg [15:0]        next_burst_id;

    always @(posedge clk) begin
        if (rst) begin
            expire_margin_q <= 17'd40;
        end else begin
            expire_margin_q <= {1'b0, cfg_coinc_win_us} + {9'd0, cfg_peak_win} + 17'd4;
        end
    end

    localparam logic [1:0] FSM_COLLECT  = 2'd0;
    localparam logic [1:0] FSM_DRAIN_RD = 2'd1;
    localparam logic [1:0] FSM_DRAIN    = 2'd2;
    reg [1:0] fsm;

    // Expiration & window checks use pre-registered cluster end timestamps (breaks 16-level chain)
    wire cluster_timed_out = cl_active && (latest_sample_idx >= cl_expire_ts);
    wire head_outside_win  = cl_active && !in_fifo_empty && (head_trig_idx > cl_win_end_ts);
    wire cluster_at_cap    = cl_active && (cl_count >= (CL_AW+1)'(MAX_CLUSTER));
    wire trigger_drain     = cl_active && (head_outside_win || cluster_timed_out || (flush_en && in_all_empty));

    // Pop from ingress FIFO in COLLECT when not triggering drain
    wire fifo_pop    = (fsm == FSM_COLLECT) && !in_fifo_empty && !trigger_drain;
    wire in_pop_mem  = !in_mem_empty && (!in_out_vld || fifo_pop);
    wire in_push_mem = ev_valid && !in_fifo_full;

    always @(posedge clk) begin
        if (in_push_mem) begin
            in_fifo[in_wr_ptr[IN_FIFO_AW-1:0]] <= ev_in_packed;
        end
        if (in_pop_mem) begin
            in_out_reg <= in_fifo[in_rd_ptr[IN_FIFO_AW-1:0]];
        end
    end

    // Cluster BRAM write & registered read
    wire cl_wr_en = fifo_pop && (!cl_active || !cluster_at_cap);
    wire [CL_AW-1:0] cl_wr_addr = (!cl_active) ? {CL_AW{1'b0}} : cl_count[CL_AW-1:0];

    reg [EV_W-1:0] dr_item_reg;
    reg            cl_rd_en;
    reg [CL_AW-1:0] cl_rd_addr;

    always_comb begin
        cl_rd_en   = 1'b0;
        cl_rd_addr = {CL_AW{1'b0}};
        if (fsm == FSM_COLLECT && trigger_drain) begin
            cl_rd_en   = 1'b1;
            cl_rd_addr = {CL_AW{1'b0}};
        end else if (fsm == FSM_DRAIN_RD) begin
            // Hold
            cl_rd_en   = 1'b0;
        end else if (fsm == FSM_DRAIN && (!m_axis_ev_tvalid || m_axis_ev_tready) &&
                     ((cl_drain_idx + 1'b1) < cl_count)) begin
            cl_rd_en   = 1'b1;
            cl_rd_addr = cl_drain_idx[CL_AW-1:0] + 1'b1;
        end
    end

    always @(posedge clk) begin
        if (cl_wr_en) begin
            cl_buf[cl_wr_addr] <= fifo_head;
        end
        if (cl_rd_en) begin
            dr_item_reg <= cl_buf[cl_rd_addr];
        end
    end

    // Drain item unpack from registered BRAM output
    wire [EV_W-1:0]     dr_item     = dr_item_reg;
    wire [CH_W-1:0]     dr_ch       = dr_item[0 +: CH_W];
    wire [1:0]          dr_line     = dr_item[CH_W +: 2];
    wire [63:0]         dr_trig_idx = dr_item[CH_W+2 +: 64];
    wire [63:0]         dr_peak_idx = dr_item[CH_W+66 +: 64];
    wire signed [31:0]  dr_peak_val = $signed(dr_item[CH_W+130 +: 32]);
    wire [7:0]          dr_rise_us  = dr_item[CH_W+162 +: 8];
    wire [7:0]          dr_width_us = dr_item[CH_W+170 +: 8];
    wire [7:0]          dr_raw_w     = dr_item[CH_W+178 +: 8];
    wire                dr_sat       = dr_item[CH_W+186];
    wire [1:0]          dr_npu_class = dr_item[CH_W+187 +: 2];
    wire [2:0]          dr_npu_conf  = dr_item[CH_W+189 +: 3];

    logic [7:0]   dr_class;
    logic [15:0]  dr_dt_us;
    logic [15:0]  dr_ch16;
    logic [255:0] dr_pkt;

    always_comb begin
        if (cl_is_burst) begin
            dr_class = CLASS_PHONON_BURST;
        end else if ((dr_raw_w <= cfg_glitch_max_raw_width) || dr_sat) begin
            dr_class = CLASS_FAST_GLITCH;
        end else begin
            dr_class = CLASS_SINGLE_EVENT;
        end
        dr_dt_us = (dr_trig_idx >= cl_t0) ? 16'(dr_trig_idx - cl_t0) : 16'd0;
        dr_ch16  = {{(16-CH_W){1'b0}}, dr_ch};
        dr_pkt   = {
            dr_peak_idx[39:0],            // [255:216] peak_idx low 40b
            dr_raw_w,                     // [215:208] raw_width_us
            dr_width_us,                  // [207:200] width_us
            dr_rise_us,                   // [199:192] rise_us
            dr_dt_us,                     // [191:176] dt_from_first_us
            cl_hit_count,                 // [175:160] coinc_hits
            dr_peak_val,                  // [159:128] peak_val (int32)
            dr_trig_idx,                  // [127:64]  trig_idx (uint64)
            cl_burst_id,                  // [63:48]   burst_id
            dr_ch16,                                     // [47:32]   ch_id
            {dr_sat, dr_npu_conf, dr_npu_class, dr_line},// [31:24]   sat + npu_conf[2:0] + npu_class[1:0] + line_id
            dr_class,                                    // [23:16]   ev_class
            MAGIC_VER                     // [15:0]    0xAF20
        };
    end

    always @(posedge clk) begin
        if (rst) begin
            in_wr_ptr        <= '0;
            in_rd_ptr        <= '0;
            in_out_vld       <= 1'b0;
            fsm              <= FSM_COLLECT;
            cl_active        <= 1'b0;
            cl_count         <= '0;
            cl_drain_idx     <= '0;
            cl_t0            <= 64'd0;
            cl_win_end_ts    <= 64'd0;
            cl_expire_ts     <= 64'd0;
            cl_hit_mask      <= '0;
            cl_hit_count     <= 16'd0;
            cl_is_burst      <= 1'b0;
            cl_burst_id      <= 16'd0;
            next_burst_id    <= 16'd1;
            m_axis_ev_tvalid <= 1'b0;
            m_axis_ev_tdata  <= 256'd0;
            cnt_ev_single    <= 32'd0;
            cnt_ev_burst     <= 32'd0;
            cnt_ev_glitch    <= 32'd0;
            cnt_bursts       <= 32'd0;
            cnt_dropped      <= 32'd0;
            cnt_overload     <= 32'd0;
        end else begin
            // Ingress FIFO pointers
            if (ev_valid) begin
                if (!in_fifo_full) begin
                    in_wr_ptr <= in_wr_ptr + 1'b1;
                end else begin
                    cnt_dropped <= cnt_dropped + 32'd1;
                end
            end

            if (in_pop_mem) begin
                in_rd_ptr  <= in_rd_ptr + 1'b1;
                in_out_vld <= 1'b1;
            end else if (fifo_pop) begin
                in_out_vld <= 1'b0;
            end

            // Output AXI-Stream handshake clear
            if (m_axis_ev_tvalid && m_axis_ev_tready) begin
                m_axis_ev_tvalid <= 1'b0;
            end

            case (fsm)
                FSM_COLLECT: begin
                    if (trigger_drain) begin
                        // Finalize cluster decision & enter drain (beat 0 already pre-read by cl_rd_en)
                        if (cl_hit_count >= {8'd0, cfg_coinc_min_hits}) begin
                            cl_is_burst   <= 1'b1;
                            cl_burst_id   <= next_burst_id;
                            next_burst_id <= (next_burst_id == 16'hFFFF) ? 16'd1 : (next_burst_id + 16'd1);
                            cnt_bursts    <= cnt_bursts + 32'd1;
                        end else begin
                            cl_is_burst <= 1'b0;
                            cl_burst_id <= 16'd0;
                        end
                        cl_drain_idx <= '0;
                        fsm          <= FSM_DRAIN;
                    end else if (fifo_pop) begin
                        if (!cl_active) begin
                            cl_active            <= 1'b1;
                            cl_t0                <= head_trig_idx;
                            cl_win_end_ts        <= head_trig_idx + {48'd0, cfg_coinc_win_us};
                            cl_expire_ts         <= head_trig_idx + {47'd0, expire_margin_q};
                            cl_count             <= {{CL_AW{1'b0}}, 1'b1};
                            cl_hit_mask          <= '0;
                            cl_hit_mask[head_ch] <= 1'b1;
                            cl_hit_count         <= 16'd1;
                        end else if (cluster_at_cap) begin
                            // Explicit overload: do NOT silently split cluster
                            cnt_overload <= cnt_overload + 32'd1;
                        end else begin
                            cl_count <= cl_count + 1'b1;
                            if (!cl_hit_mask[head_ch]) begin
                                cl_hit_mask[head_ch] <= 1'b1;
                                cl_hit_count         <= cl_hit_count + 16'd1;
                            end
                        end
                    end
                end

                FSM_DRAIN: begin
                    if (!m_axis_ev_tvalid || m_axis_ev_tready) begin
                        if (cl_drain_idx < cl_count) begin
                            m_axis_ev_tvalid <= 1'b1;
                            m_axis_ev_tdata  <= dr_pkt;
                            cl_drain_idx     <= cl_drain_idx + 1'b1;
                            if (dr_class == CLASS_PHONON_BURST) begin
                                cnt_ev_burst <= cnt_ev_burst + 32'd1;
                            end else if (dr_class == CLASS_FAST_GLITCH) begin
                                cnt_ev_glitch <= cnt_ev_glitch + 32'd1;
                            end else begin
                                cnt_ev_single <= cnt_ev_single + 32'd1;
                            end
                        end else begin
                            // Drain complete; reset cluster
                            cl_active    <= 1'b0;
                            cl_count     <= '0;
                            cl_hit_mask  <= '0;
                            cl_hit_count <= 16'd0;
                            fsm          <= FSM_COLLECT;
                        end
                    end
                end

                default: fsm <= FSM_COLLECT;
            endcase
        end
    end

endmodule
`default_nettype wire
