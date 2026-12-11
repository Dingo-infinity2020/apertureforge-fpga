// Core 2 Bounded Packet-Atomic Ingress FIFO (322.266 MHz, 512-bit AXI-Stream)
// - Non-stallable input from af_core100g_udp_rx; stallable AXI-Stream output to application.
// - Commit-on-good-tlast, rollback-on-overflow or s_axis_tuser_err:
//   downstream NEVER sees partial or corrupted packets.
// - Tracks exact fill level, peak fill level (words), and dropped frame counters.
module af_core100g_rx_fifo #(
    parameter integer ADDR_BITS = 9  // 512 words = 32 KB (~3.6 x MTU 9000 frames)
) (
    input  wire         clk,
    input  wire         rst,

    // Non-stallable input
    input  wire [511:0] s_axis_tdata,
    input  wire [63:0]  s_axis_tkeep,
    input  wire         s_axis_tlast,
    input  wire         s_axis_tvalid,
    input  wire         s_axis_tuser_err,
    input  wire [15:0]  s_meta_payload_bytes,
    input  wire [95:0]  s_meta_peer = 96'd0,

    // Stallable output (1-word/cycle zero-bubble via FWFT skid)
    output logic [511:0] m_axis_tdata = '0,
    output logic [63:0]  m_axis_tkeep = '0,
    output logic         m_axis_tlast = 1'b0,
    output logic         m_axis_tvalid = 1'b0,
    output logic [15:0]  m_meta_payload_bytes = '0,
    output logic [95:0]  m_meta_peer = '0,
    input  wire          m_axis_tready,

    // Diagnostics
    output logic [15:0]  stat_fill_words = '0,
    output logic [15:0]  stat_peak_words = '0,
    output logic [31:0]  stat_drop_overflow = '0,
    output logic [31:0]  stat_drop_err = '0
);

    localparam integer DEPTH = (1 << ADDR_BITS);
    localparam integer WORD_W = 512 + 64 + 1 + 16 + 96; // 689 bits

    (* ram_style = "block" *) logic [WORD_W-1:0] mem [0:DEPTH-1];

    logic [ADDR_BITS:0] wr_ptr = '0;           // speculative write pointer
    logic [ADDR_BITS:0] wr_commit_ptr = '0;    // committed write pointer visible to reader
    logic [ADDR_BITS:0] frame_start_ptr = '0;  // rollback point for current frame
    logic               frame_drop_ovf = 1'b0;
    logic               frame_drop_err = 1'b0;
    logic [ADDR_BITS:0] rd_ptr = '0;

    // Occupancy calculations (uncommitted + committed vs read pointer)
    wire [ADDR_BITS:0] used_spec   = wr_ptr - rd_ptr;
    wire               fifo_full   = (used_spec >= DEPTH[ADDR_BITS:0]);
    wire [ADDR_BITS:0] used_commit = wr_commit_ptr - rd_ptr;
    wire               fifo_empty  = (wr_commit_ptr == rd_ptr);

    // 2-stage FWFT output pipeline (BRAM read -> skid -> m_axis) for 322 MHz timing
    logic              r1_valid = 1'b0;
    logic [WORD_W-1:0] r1_word  = '0;
    logic              skid_valid = 1'b0;
    logic [WORD_W-1:0] skid_word  = '0;

    wire m_fire = m_axis_tvalid && m_axis_tready;
    wire can_issue_read = !fifo_empty && (!r1_valid || !skid_valid || !m_axis_tvalid || m_axis_tready);
    // Conservative: issue a new BRAM read whenever we have space in the 2-entry output queue
    wire [1:0] out_count = {1'b0, m_axis_tvalid} + {1'b0, skid_valid} + {1'b0, r1_valid};
    wire       issue_rd  = !fifo_empty && ((out_count < 2'd2) || (out_count == 2'd2 && m_fire));

    wire [WORD_W-1:0] wr_word = {s_meta_peer, s_meta_payload_bytes, s_axis_tlast, s_axis_tkeep, s_axis_tdata};

    (* max_fanout = 64 *) logic rst_q = 1'b1;
    always_ff @(posedge clk) rst_q <= rst;

    always_ff @(posedge clk) begin
        if (rst_q) begin
            wr_ptr               <= '0;
            wr_commit_ptr        <= '0;
            frame_start_ptr      <= '0;
            frame_drop_ovf       <= 1'b0;
            frame_drop_err       <= 1'b0;
            rd_ptr               <= '0;
            r1_valid             <= 1'b0;
            skid_valid           <= 1'b0;
            m_axis_tvalid        <= 1'b0;
            m_axis_tlast         <= 1'b0;
            m_axis_tdata         <= '0;
            m_axis_tkeep         <= '0;
            m_meta_payload_bytes <= '0;
            m_meta_peer          <= '0;
            stat_fill_words      <= 16'd0;
            stat_peak_words      <= 16'd0;
            stat_drop_overflow   <= 32'd0;
            stat_drop_err        <= 32'd0;
        end else begin
            // ---- Write side (commit/rollback on tlast) ----
            if (s_axis_tvalid) begin
                logic drop_ovf_now;
                logic drop_err_now;
                drop_ovf_now = frame_drop_ovf || fifo_full;
                drop_err_now = frame_drop_err || s_axis_tuser_err;

                if (!drop_ovf_now) begin
                    mem[wr_ptr[ADDR_BITS-1:0]] <= wr_word;
                end

                if (s_axis_tlast) begin
                    if (!drop_ovf_now && !drop_err_now) begin
                        wr_commit_ptr   <= wr_ptr + 1'b1;
                        wr_ptr          <= wr_ptr + 1'b1;
                        frame_start_ptr <= wr_ptr + 1'b1;
                    end else begin
                        wr_ptr <= frame_start_ptr;
                        if (drop_ovf_now) stat_drop_overflow <= stat_drop_overflow + 32'd1;
                        else              stat_drop_err      <= stat_drop_err + 32'd1;
                    end
                    frame_drop_ovf <= 1'b0;
                    frame_drop_err <= 1'b0;
                end else begin
                    if (!drop_ovf_now) begin
                        wr_ptr <= wr_ptr + 1'b1;
                    end
                    frame_drop_ovf <= drop_ovf_now;
                    frame_drop_err <= drop_err_now;
                end
            end

            // ---- Fill & Peak tracking ----
            stat_fill_words <= {{(16-(ADDR_BITS+1)){1'b0}}, used_commit};
            if ({{(16-(ADDR_BITS+1)){1'b0}}, used_commit} > stat_peak_words) begin
                stat_peak_words <= {{(16-(ADDR_BITS+1)){1'b0}}, used_commit};
            end

            // ---- Read side (BRAM -> r1 -> skid -> m_axis) ----
            if (issue_rd) begin
                r1_word  <= mem[rd_ptr[ADDR_BITS-1:0]];
                r1_valid <= 1'b1;
                rd_ptr   <= rd_ptr + 1'b1;
            end else begin
                r1_valid <= 1'b0;
            end

            // Advance m_axis and skid cleanly
            if (!m_axis_tvalid || m_fire) begin
                if (skid_valid) begin
                    {m_meta_peer, m_meta_payload_bytes, m_axis_tlast, m_axis_tkeep, m_axis_tdata} <= skid_word;
                    m_axis_tvalid <= 1'b1;
                    if (r1_valid) begin
                        skid_word  <= r1_word;
                        skid_valid <= 1'b1;
                    end else begin
                        skid_valid <= 1'b0;
                    end
                end else if (r1_valid) begin
                    {m_meta_peer, m_meta_payload_bytes, m_axis_tlast, m_axis_tkeep, m_axis_tdata} <= r1_word;
                    m_axis_tvalid <= 1'b1;
                end else begin
                    m_axis_tvalid <= 1'b0;
                end
            end else if (r1_valid) begin
                // m_axis is stalled; park r1 into skid
                skid_word  <= r1_word;
                skid_valid <= 1'b1;
            end
        end
    end
endmodule
