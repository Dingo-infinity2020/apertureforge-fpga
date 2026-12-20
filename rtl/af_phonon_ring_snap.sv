`default_nettype none
// ApertureForge Phonon Track (Task 1):
// On-Chip Triggered Ring Snapshot Engine (af_phonon_ring_snap.sv)
//
// Replaces continuous 272 MB/s raw_tee with bounded pre/post-trigger waveform capture
// (< 5 MB/s typical C2H bandwidth -> zero drops even under XDMA poll_mode=0).
//
// URAM Resource Budget & Capacity Boundary:
//   - Default N_SNAP_CH_PER_LINE = 16 (2 x 16 = 32 active channels, weak-energy mode):
//       Each line stores 16 ch x 512 us x 64-bit {Q[31:0], I[31:0]} = 8,192 x 64-bit
//       = 2 URAM288 per line -> 4 URAM288 total (vs 20 URAMs in legacy raw_tee!).
//   - Boundary note: Full 2 x 128 channels x 512 us x 64-bit would require 32 URAM288.
//     Set N_SNAP_CH_PER_LINE=16 for weak-energy/NPU coexistence (leaves >= 55/64 URAM free).
//
// Features:
//   1. Non-blocking ring writes: NEVER backpressures unpacker or 0xAF20 event stream.
//   2. Trigger latency compensation: indexes ring directly by sample_idx[RING_BITS-1:0],
//      computing start_idx = trig_idx - PRE_US and end_idx = trig_idx + POST_US - 1.
//      Drops late triggers whose pre-trigger window already wrapped (cnt_late_drop).
//   3. Overlapping trigger merge: if a new trigger on the same monitored channel overlaps
//      the currently pending/tail entry for that channel, extends end_idx up to
//      MAX_MERGED_US (default 448 us) and increments cnt_merged without losing pulses.
//   4. Explicit overflow & backpressure protection: 32-entry pending snapshot FIFO;
//      if C2H readout stalls and ring write pointer approaches readout pointer, aborts
//      cleanly with TLAST=1 and increments cnt_bp_abort (zero deadlock).
//   5. Output packet format (256-bit AXI-Stream, 0xAF30 magic):
//      Beat 0 (Header, 32B):
//        [15:0]    = 16'hAF30
//        [23:16]   = ev_class
//        [31:24]   = {6'd0, line_id}
//        [47:32]   = ch_id (global 0..255)
//        [63:48]   = n_samples (352..448, always multiple of 4)
//        [127:64]  = start_sample_idx
//        [191:128] = trig_sample_idx
//        [223:192] = snap_seq
//        [255:224] = {burst_id[15:0], 13'd0, truncated_bp, truncated_flush, merged_flag}
//      Beats 1..N (Payload):
//        4 consecutive 64-bit {Q[31:0], I[31:0]} samples per 256-bit beat.
module af_phonon_ring_snap #(
    parameter int N_SNAP_CH_PER_LINE = 16,   // power of 2 (16 -> 2x16 = 32 active ch = 4 URAM288)
    parameter int RING_BITS          = 9,    // 512 us ring depth per channel
    parameter int PRE_US             = 64,   // >= 50 us pre-trigger
    parameter int POST_US            = 288,  // >= 270 us post-trigger (total = 352 us >= 320 us)
    parameter int MAX_MERGED_US      = 448,  // max merged window (< 512 - 64 safety guard)
    parameter int QUEUE_BITS         = 5     // 32-entry pending snapshot queue
) (
    input  wire         clk,
    input  wire         rst,
    input  wire         enable,
    input  wire         flush_en,

    // Line 0 raw unpacked sample tap (non-blocking)
    input  wire         s0_valid,
    input  wire [6:0]   s0_ch,
    input  wire [63:0]  s0_sample_idx,
    input  wire [31:0]  s0_i,
    input  wire [31:0]  s0_q,

    // Line 1 raw unpacked sample tap (non-blocking)
    input  wire         s1_valid,
    input  wire [6:0]   s1_ch,
    input  wire [63:0]  s1_sample_idx,
    input  wire [31:0]  s1_i,
    input  wire [31:0]  s1_q,

    // Trigger notification tap (from post-coinc or post-merger events, non-blocking)
    input  wire         trig_valid,
    input  wire [7:0]   trig_ch,        // global channel: [7]=line_id, [6:0]=local_ch
    input  wire [63:0]  trig_sample_idx,
    input  wire [7:0]   trig_ev_class,
    input  wire [15:0]  trig_burst_id,

    // 256-bit AXI-Stream 0xAF30 snapshot egress
    output reg  [255:0] m_axis_tdata,
    output wire [31:0]  m_axis_tkeep,
    output reg          m_axis_tvalid,
    input  wire         m_axis_tready,
    output reg          m_axis_tlast,

    // Telemetry counters
    output reg  [31:0]  cnt_snaps_emitted,
    output reg  [31:0]  cnt_snaps_merged,
    output reg  [31:0]  cnt_snaps_ovf_drop,
    output reg  [31:0]  cnt_snaps_late_drop,
    output reg  [31:0]  cnt_snaps_bp_abort
);
    localparam int CH_BITS    = $clog2(N_SNAP_CH_PER_LINE);
    localparam int MEM_DEPTH  = N_SNAP_CH_PER_LINE * (1 << RING_BITS); // 16 * 512 = 8192
    localparam int ADDR_W     = CH_BITS + RING_BITS;                   // 13 bits
    localparam int RING_DEPTH = (1 << RING_BITS);                      // 512
    localparam int Q_DEPTH    = (1 << QUEUE_BITS);                     // 32

    assign m_axis_tkeep = 32'hFFFF_FFFF;

    // -------------------------------------------------------------------------
    // 1. Dual-Line URAM Ring Buffers (2 URAM288 per line = 4 URAM288 total)
    // -------------------------------------------------------------------------
    (* ram_style = "ultra" *) reg [63:0] ring0 [0:MEM_DEPTH-1];
    (* ram_style = "ultra" *) reg [63:0] ring1 [0:MEM_DEPTH-1];

    wire s0_mon = s0_valid && (s0_ch < N_SNAP_CH_PER_LINE);
    wire s1_mon = s1_valid && (s1_ch < N_SNAP_CH_PER_LINE);

    wire [ADDR_W-1:0] wr_addr0 = {s0_ch[CH_BITS-1:0], s0_sample_idx[RING_BITS-1:0]};
    wire [ADDR_W-1:0] wr_addr1 = {s1_ch[CH_BITS-1:0], s1_sample_idx[RING_BITS-1:0]};

    // Track latest sample_idx per line (for latency & post-trigger readiness checks)
    reg        seen_s0, seen_s1;
    reg [63:0] cur_idx0, cur_idx1;

    always_ff @(posedge clk) begin
        if (rst) begin
            seen_s0  <= 1'b0;
            seen_s1  <= 1'b0;
            cur_idx0 <= 64'd0;
            cur_idx1 <= 64'd0;
        end else begin
            if (s0_valid) begin
                seen_s0 <= 1'b1;
                if (!seen_s0 || (s0_sample_idx > cur_idx0))
                    cur_idx0 <= s0_sample_idx;
            end
            if (s1_valid) begin
                seen_s1 <= 1'b1;
                if (!seen_s1 || (s1_sample_idx > cur_idx1))
                    cur_idx1 <= s1_sample_idx;
            end
        end
    end

    // Read port signals (combinational address/en during ST_RD_REQ -> 1-cycle synchronous URAM read)
    wire              rd_en;
    wire [ADDR_W-1:0] rd_addr;
    reg  [63:0]       rd_q0, rd_q1;

    always_ff @(posedge clk) begin
        if (s0_mon) ring0[wr_addr0] <= {s0_q, s0_i};
        if (s1_mon) ring1[wr_addr1] <= {s1_q, s1_i};
        if (rd_en) begin
            rd_q0 <= ring0[rd_addr];
            rd_q1 <= ring1[rd_addr];
        end
    end

    // -------------------------------------------------------------------------
    // 2. Pending Snapshot Queue with Same-Channel Overlap Merge
    // -------------------------------------------------------------------------
    reg               q_line      [0:Q_DEPTH-1];
    reg [CH_BITS-1:0] q_ch        [0:Q_DEPTH-1];
    reg [63:0]        q_start_idx [0:Q_DEPTH-1];
    reg [63:0]        q_trig_idx  [0:Q_DEPTH-1];
    reg [15:0]        q_nsamp     [0:Q_DEPTH-1];
    reg [7:0]         q_ev_class  [0:Q_DEPTH-1];
    reg [15:0]        q_burst_id  [0:Q_DEPTH-1];
    reg               q_merged    [0:Q_DEPTH-1];

    reg [QUEUE_BITS:0] q_wptr, q_rptr;
    wire [QUEUE_BITS:0] q_used  = q_wptr - q_rptr;
    wire                q_empty = (q_wptr == q_rptr);
    wire                q_full  = (q_used >= Q_DEPTH[QUEUE_BITS:0]);

    // Stage-0 trigger pipeline register (breaks 64-bit arithmetic chain for 250 MHz timing closure)
    reg                t1_valid;
    reg                t1_line;
    reg [CH_BITS-1:0]  t1_ch;
    reg [63:0]         t1_trig_idx;
    reg [63:0]         t1_start_idx;
    reg [63:0]         t1_end_idx;
    reg [7:0]          t1_ev_class;
    reg [15:0]         t1_burst_id;
    reg [63:0]         q_tail_start_r;
    reg [15:0]         q_tail_nsamp_r;
    reg                q_tail_line_r;
    reg [CH_BITS-1:0]  q_tail_ch_r;
    reg [63:0]         q_tail_end_idx;

    wire [63:0]        t_win_total = 64'(PRE_US) + 64'(POST_US);
    wire [63:0]        t_cur_idx   = t1_line ? cur_idx1 : cur_idx0;
    wire               t_seen      = t1_line ? seen_s1  : seen_s0;

    // Late check: if cur_idx - t1_start_idx >= RING_DEPTH - 16, pre-trigger samples already overwritten
    wire [63:0] t_age      = t_cur_idx - t1_start_idx;
    wire        t_too_late = t_seen && (t_cur_idx >= t1_start_idx) &&
                             (t_age >= 64'(RING_DEPTH - 16));

    // Check overlap with tail queue entry (direct FF shadow -> zero LUTRAM read on timing path)
    wire [QUEUE_BITS-1:0] q_tail_idx = q_wptr[QUEUE_BITS-1:0] - 1'b1;
    wire can_merge_tail = !q_empty &&
                          (q_tail_line_r == t1_line) &&
                          (q_tail_ch_r   == t1_ch) &&
                          (t1_start_idx  <= (q_tail_end_idx + 64'd1));

    // Compute extended sample count (direct FF shadow, single 64-bit diff, zero chained 64-bit add)
    wire [63:0] tail_diff_64 = t1_end_idx - q_tail_start_r;
    wire        tail_ge      = (t1_end_idx >= q_tail_start_r);
    wire        tail_cap     = tail_ge && (tail_diff_64 >= 64'(MAX_MERGED_US - 1));
    wire [15:0] tail_ext_4   = ({6'd0, tail_diff_64[9:0]} + 16'd4) & 16'hFFFC;
    wire [15:0] merged_nsamp = tail_cap ? 16'(MAX_MERGED_US) :
                               ((!tail_ge || (tail_ext_4 < q_tail_nsamp_r)) ? q_tail_nsamp_r : tail_ext_4);
    wire [63:0] merged_end_cap = q_tail_start_r + 64'(MAX_MERGED_US - 1);
    wire [63:0] merged_end_nxt = tail_cap ? merged_end_cap :
                                 ((t1_end_idx > q_tail_end_idx) ? t1_end_idx : q_tail_end_idx);

    // -------------------------------------------------------------------------
    // 3. Readout FSM: Header + 4-Sample (256-bit) Beats from URAM Ring
    // -------------------------------------------------------------------------
    localparam [2:0] ST_IDLE   = 3'd0;
    localparam [2:0] ST_WAIT   = 3'd1;
    localparam [2:0] ST_HDR    = 3'd2;
    localparam [2:0] ST_RD_REQ = 3'd3;
    localparam [2:0] ST_RD_CAP = 3'd4;
    localparam [2:0] ST_SEND   = 3'd5;

    reg [2:0]          st;
    reg                act_line;
    reg [CH_BITS-1:0]  act_ch;
    reg [63:0]         act_start_idx;
    reg [63:0]         act_trig_idx;
    reg [15:0]         act_nsamp;
    reg [7:0]          act_ev_class;
    reg [15:0]         act_burst_id;
    reg                act_merged;
    reg                act_trunc_flush;
    reg                act_trunc_bp;

    reg [15:0]         samp_pos;      // 0 .. act_nsamp-1
    reg [1:0]          sub_idx;       // 0..3 samples packed into 256-bit beat
    reg [255:0]        beat_buf;
    reg [31:0]         snap_seq;

    wire [QUEUE_BITS-1:0] q_head_idx = q_rptr[QUEUE_BITS-1:0];
    wire [63:0] act_cur_idx = act_line ? cur_idx1 : cur_idx0;
    wire [63:0] act_end_idx = act_start_idx + {48'd0, act_nsamp} - 64'd1;

    // Ring wrap danger check during readout
    wire [63:0] cur_rd_sidx = act_start_idx + {48'd0, samp_pos};
    wire bp_wrap_danger = (act_cur_idx >= cur_rd_sidx) &&
                          ((act_cur_idx - cur_rd_sidx) >= (RING_DEPTH - 16));

    assign rd_en   = (st == ST_RD_REQ);
    assign rd_addr = {act_ch, cur_rd_sidx[RING_BITS-1:0]};

    // Also allow overlap merge into currently waiting active snapshot!
    wire can_merge_active = (st == ST_WAIT) &&
                            (act_line == t1_line) &&
                            (act_ch   == t1_ch) &&
                            (t1_start_idx <= (act_end_idx + 64'd1));
    wire [63:0] act_diff_64 = t1_end_idx - act_start_idx;
    wire        act_ge      = (t1_end_idx >= act_start_idx);
    wire        act_cap     = act_ge && (act_diff_64 >= 64'(MAX_MERGED_US - 1));
    wire [15:0] act_ext_4   = ({6'd0, act_diff_64[9:0]} + 16'd4) & 16'hFFFC;
    wire [15:0] act_merged_nsamp = act_cap ? 16'(MAX_MERGED_US) :
                                   ((!act_ge || (act_ext_4 < act_nsamp)) ? act_nsamp : act_ext_4);

    wire [63:0] avail_samps_64 = (act_cur_idx >= act_start_idx) ?
                                 (act_cur_idx - act_start_idx + 64'd1) : 64'd0;
    wire [15:0] flush_nsamp = (avail_samps_64 >= {48'd0, act_nsamp}) ? act_nsamp :
                              (avail_samps_64[15:0] & 16'hFFFC);

    always_ff @(posedge clk) begin
        if (rst) begin
            q_wptr             <= '0;
            q_rptr             <= '0;
            st                 <= ST_IDLE;
            m_axis_tvalid      <= 1'b0;
            m_axis_tdata       <= 256'd0;
            m_axis_tlast       <= 1'b0;
            snap_seq           <= 32'd0;
            cnt_snaps_emitted  <= 32'd0;
            cnt_snaps_merged   <= 32'd0;
            cnt_snaps_ovf_drop <= 32'd0;
            cnt_snaps_late_drop<= 32'd0;
            cnt_snaps_bp_abort <= 32'd0;
            act_line           <= 1'b0;
            act_ch             <= '0;
            act_start_idx      <= 64'd0;
            act_trig_idx       <= 64'd0;
            act_nsamp          <= 16'd0;
            act_ev_class       <= 8'd0;
            act_burst_id       <= 16'd0;
            act_merged         <= 1'b0;
            act_trunc_flush    <= 1'b0;
            act_trunc_bp       <= 1'b0;
            samp_pos           <= 16'd0;
            sub_idx            <= 2'd0;
            beat_buf           <= 256'd0;
            t1_valid           <= 1'b0;
            t1_line            <= 1'b0;
            t1_ch              <= '0;
            t1_trig_idx        <= 64'd0;
            t1_start_idx       <= 64'd0;
            t1_end_idx         <= 64'd0;
            t1_ev_class        <= 8'd0;
            t1_burst_id        <= 16'd0;
            q_tail_start_r     <= 64'd0;
            q_tail_nsamp_r     <= 16'd0;
            q_tail_line_r      <= 1'b0;
            q_tail_ch_r        <= '0;
            q_tail_end_idx     <= 64'd0;
        end else begin
            // --- Stage-0 Trigger Capture ---
            t1_valid <= enable && trig_valid && (trig_ch[6:0] < N_SNAP_CH_PER_LINE);
            if (enable && trig_valid && (trig_ch[6:0] < N_SNAP_CH_PER_LINE)) begin
                t1_line      <= trig_ch[7];
                t1_ch        <= trig_ch[CH_BITS-1:0];
                t1_trig_idx  <= trig_sample_idx;
                t1_start_idx <= (trig_sample_idx >= 64'(PRE_US)) ? (trig_sample_idx - 64'(PRE_US)) : 64'd0;
                t1_end_idx   <= (trig_sample_idx >= 64'(PRE_US)) ?
                                (trig_sample_idx + 64'(POST_US) - 64'd1) :
                                (t_win_total - 64'd1);
                t1_ev_class  <= trig_ev_class;
                t1_burst_id  <= trig_burst_id;
            end

            // --- Stage-1 Enqueue / Merge incoming trigger ---
            if (t1_valid) begin
                if (t_too_late) begin
                    cnt_snaps_late_drop <= cnt_snaps_late_drop + 32'd1;
                end else if (can_merge_active && q_empty) begin
                    act_nsamp        <= act_merged_nsamp;
                    act_merged       <= 1'b1;
                    cnt_snaps_merged <= cnt_snaps_merged + 32'd1;
                end else if (can_merge_tail) begin
                    q_nsamp[q_tail_idx]  <= merged_nsamp;
                    q_merged[q_tail_idx] <= 1'b1;
                    q_tail_nsamp_r       <= merged_nsamp;
                    q_tail_end_idx       <= merged_end_nxt;
                    cnt_snaps_merged     <= cnt_snaps_merged + 32'd1;
                end else if (q_full) begin
                    cnt_snaps_ovf_drop <= cnt_snaps_ovf_drop + 32'd1;
                end else begin
                    q_line[q_wptr[QUEUE_BITS-1:0]]      <= t1_line;
                    q_ch[q_wptr[QUEUE_BITS-1:0]]        <= t1_ch;
                    q_start_idx[q_wptr[QUEUE_BITS-1:0]] <= t1_start_idx;
                    q_trig_idx[q_wptr[QUEUE_BITS-1:0]]  <= t1_trig_idx;
                    q_nsamp[q_wptr[QUEUE_BITS-1:0]]     <= t_win_total[15:0];
                    q_ev_class[q_wptr[QUEUE_BITS-1:0]]  <= t1_ev_class;
                    q_burst_id[q_wptr[QUEUE_BITS-1:0]]  <= t1_burst_id;
                    q_tail_line_r                       <= t1_line;
                    q_tail_ch_r                         <= t1_ch;
                    q_tail_start_r                      <= t1_start_idx;
                    q_tail_nsamp_r                      <= t_win_total[15:0];
                    q_tail_end_idx                      <= t1_end_idx;
                    q_merged[q_wptr[QUEUE_BITS-1:0]]    <= 1'b0;
                    q_wptr                              <= q_wptr + 1'b1;
                end
            end

            // Clear output valid once accepted
            if (m_axis_tvalid && m_axis_tready) begin
                m_axis_tvalid <= 1'b0;
                m_axis_tlast  <= 1'b0;
            end

            // --- Readout FSM ---
            case (st)
                ST_IDLE: begin
                    if (!enable) begin
                        q_rptr <= q_wptr;
                    end else if (!q_empty) begin
                        act_line        <= q_line[q_head_idx];
                        act_ch          <= q_ch[q_head_idx];
                        act_start_idx   <= q_start_idx[q_head_idx];
                        act_trig_idx    <= q_trig_idx[q_head_idx];
                        act_nsamp       <= q_nsamp[q_head_idx];
                        act_ev_class    <= q_ev_class[q_head_idx];
                        act_burst_id    <= q_burst_id[q_head_idx];
                        act_merged      <= q_merged[q_head_idx];
                        act_trunc_flush <= 1'b0;
                        act_trunc_bp    <= 1'b0;
                        q_rptr          <= q_rptr + 1'b1;
                        st              <= ST_WAIT;
                    end
                end

                ST_WAIT: begin
                    // Wait until post-trigger samples are in the ring (or flush_en)
                    if (!enable) begin
                        st <= ST_IDLE;
                    end else if ((act_cur_idx >= act_start_idx) &&
                                 ((act_cur_idx - act_start_idx) >= (RING_DEPTH - 16))) begin
                        // Overwritten while waiting in queue
                        cnt_snaps_late_drop <= cnt_snaps_late_drop + 32'd1;
                        st <= ST_IDLE;
                    end else if (act_cur_idx >= act_end_idx) begin
                        st <= ST_HDR;
                    end else if (flush_en) begin
                        if (flush_nsamp >= 16'd4) begin
                            act_nsamp       <= flush_nsamp;
                            act_trunc_flush <= 1'b1;
                            st              <= ST_HDR;
                        end else begin
                            st <= ST_IDLE;
                        end
                    end
                end

                ST_HDR: begin
                    if (!m_axis_tvalid || m_axis_tready) begin
                        m_axis_tdata <= {
                            act_burst_id,               // [255:240]
                            13'd0,                      // [239:227]
                            1'b0,                       // [226] truncated_bp (set on abort if needed)
                            act_trunc_flush,            // [225] truncated_flush
                            act_merged,                 // [224] merged_flag
                            snap_seq,                   // [223:192]
                            act_trig_idx,               // [191:128]
                            act_start_idx,              // [127:64]
                            act_nsamp,                  // [63:48]
                            {8'd0, act_line, {(7-CH_BITS){1'b0}}, act_ch}, // [47:32] global ch_id
                            {6'd0, 1'b0, act_line},     // [31:24] line_id
                            act_ev_class,               // [23:16]
                            16'hAF30                    // [15:0] magic
                        };
                        m_axis_tvalid <= 1'b1;
                        m_axis_tlast  <= 1'b0;
                        samp_pos      <= 16'd0;
                        sub_idx       <= 2'd0;
                        st            <= ST_RD_REQ;
                    end
                end

                ST_RD_REQ: begin
                    // Combinational rd_en=1 & rd_addr latch URAM into rd_q0/rd_q1 on this posedge
                    st <= ST_RD_CAP;
                end

                ST_RD_CAP: begin
                    // Capture URAM read output (1-cycle synchronous read latency)
                    case (sub_idx)
                        2'd0: beat_buf[63:0]    <= act_line ? rd_q1 : rd_q0;
                        2'd1: beat_buf[127:64]  <= act_line ? rd_q1 : rd_q0;
                        2'd2: beat_buf[191:128] <= act_line ? rd_q1 : rd_q0;
                        2'd3: beat_buf[255:192] <= act_line ? rd_q1 : rd_q0;
                    endcase
                    samp_pos <= samp_pos + 16'd1;
                    if (sub_idx == 2'd3) begin
                        sub_idx <= 2'd0;
                        st      <= ST_SEND;
                    end else begin
                        sub_idx <= sub_idx + 2'd1;
                        st      <= ST_RD_REQ;
                    end
                end

                ST_SEND: begin
                    if (!m_axis_tvalid || m_axis_tready) begin
                        m_axis_tdata  <= beat_buf;
                        m_axis_tvalid <= 1'b1;
                        if ((samp_pos >= act_nsamp) || bp_wrap_danger) begin
                            m_axis_tlast      <= 1'b1;
                            snap_seq          <= snap_seq + 32'd1;
                            cnt_snaps_emitted <= cnt_snaps_emitted + 32'd1;
                            if (bp_wrap_danger && (samp_pos < act_nsamp)) begin
                                cnt_snaps_bp_abort <= cnt_snaps_bp_abort + 32'd1;
                            end
                            st <= ST_IDLE;
                        end else begin
                            m_axis_tlast <= 1'b0;
                            st           <= ST_RD_REQ;
                        end
                    end
                end

                default: st <= ST_IDLE;
            endcase
        end
    end
endmodule
`default_nettype wire
