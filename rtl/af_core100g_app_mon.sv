// Stage B2 Standardized Application Ingress Boundary & Sequence Continuity Monitor
// (322.266 MHz, 512-bit AXI-Stream)
// - Sits between af_core100g_rx_fifo and the pluggable application slot (KIDs / Radio / Echo / Bench).
// - Extracts standard per-frame metadata on beat 0 and holds it steady across the entire frame:
//     stream_id[15:0], seq_num[31:0], sample_idx[63:0], cfg_epoch[15:0], payload_bytes[15:0],
//     gap_flag (asserted for the whole frame when seq_num is discontinuous),
//     peer_mac[47:0], peer_ip[31:0], peer_port[15:0], peer_ip_sum17[16:0].
// - Tracks per-stream sequence continuity across 16 concurrent stream slots (stream_id[3:0]).
//   Forward jumps increment stat_seq_gaps; backward/duplicate jumps increment stat_seq_ooo.
//   Changing cfg_epoch cleanly resets stream continuity tracking for the new configuration epoch.
module af_core100g_app_mon #(
    parameter integer STREAM_SLOTS = 16
) (
    input  wire         clk,
    input  wire         rst,
    input  wire [15:0]  cfg_epoch,

    // From af_core100g_rx_fifo
    input  wire [511:0] s_axis_tdata,
    input  wire [63:0]  s_axis_tkeep,
    input  wire         s_axis_tlast,
    input  wire         s_axis_tvalid,
    input  wire [15:0]  s_meta_payload_bytes,
    input  wire [95:0]  s_meta_peer, // {src_mac[47:0], src_ip[31:0], src_port[15:0]}
    output wire         s_axis_tready,

    // Standardized Application Ingress Interface (af_core100g_app_if)
    output logic [511:0] app_rx_tdata = '0,
    output logic [63:0]  app_rx_tkeep = '0,
    output logic         app_rx_tlast = 1'b0,
    output logic         app_rx_tvalid = 1'b0,
    input  wire          app_rx_tready,

    output logic [15:0]  app_rx_stream_id = '0,
    output logic [31:0]  app_rx_seq_num = '0,
    output logic [63:0]  app_rx_sample_idx = '0,
    output logic [15:0]  app_rx_cfg_epoch = '0,
    output logic [15:0]  app_rx_payload_bytes = '0,
    output logic         app_rx_gap_flag = 1'b0,
    output logic [47:0]  app_rx_peer_mac = '0,
    output logic [31:0]  app_rx_peer_ip = '0,
    output logic [15:0]  app_rx_peer_port = '0,
    output logic [16:0]  app_rx_peer_ip_sum17 = '0,

    // Diagnostics
    output logic [63:0]  stat_app_rx_frames = '0,
    output logic [31:0]  stat_seq_gaps = '0,
    output logic [31:0]  stat_seq_ooo = '0
);

    localparam integer SLOT_BITS = $clog2(STREAM_SLOTS);

    (* max_fanout = 64 *) logic rst_q = 1'b1;
    logic [15:0] prev_epoch = 16'd0;
    wire         epoch_changed = (cfg_epoch != prev_epoch);

    logic [STREAM_SLOTS-1:0] slot_seen = '0;
    logic [31:0]             slot_exp_seq [0:STREAM_SLOTS-1];
    logic                    in_frame = 1'b0;

    wire out_ready = !app_rx_tvalid || app_rx_tready;
    assign s_axis_tready = !rst_q && out_ready;

    // Beat-0 standard header extraction (matches af_core100g_udp_pattern & host-100gbe-udp-stress.c):
    //   [63:0]  = sample_idx (lower 32 bits = seq_num)
    //   [79:64] = stream_id
    wire [63:0] b0_sample_idx = s_axis_tdata[63:0];
    wire [31:0] b0_seq_num    = s_axis_tdata[31:0];
    wire [15:0] b0_stream_id  = s_axis_tdata[79:64];
    wire [SLOT_BITS-1:0] b0_slot = b0_stream_id[SLOT_BITS-1:0];

    wire [47:0] s_peer_mac  = s_meta_peer[95:48];
    wire [31:0] s_peer_ip   = s_meta_peer[47:16];
    wire [15:0] s_peer_port = s_meta_peer[15:0];
    wire [16:0] s_peer_ip_sum17 = {1'b0, s_peer_ip[31:16]} + {1'b0, s_peer_ip[15:0]};

    always_ff @(posedge clk) begin
        rst_q <= rst;
        if (rst_q) begin
            prev_epoch           <= cfg_epoch;
            slot_seen            <= '0;
            in_frame             <= 1'b0;
            app_rx_tvalid        <= 1'b0;
            app_rx_tlast         <= 1'b0;
            app_rx_tdata         <= '0;
            app_rx_tkeep         <= '0;
            app_rx_stream_id     <= '0;
            app_rx_seq_num       <= '0;
            app_rx_sample_idx    <= '0;
            app_rx_cfg_epoch     <= cfg_epoch;
            app_rx_payload_bytes <= '0;
            app_rx_gap_flag      <= 1'b0;
            app_rx_peer_mac      <= '0;
            app_rx_peer_ip       <= '0;
            app_rx_peer_port     <= '0;
            app_rx_peer_ip_sum17 <= '0;
            stat_app_rx_frames   <= 64'd0;
            stat_seq_gaps        <= 32'd0;
            stat_seq_ooo         <= 32'd0;
            for (int i = 0; i < STREAM_SLOTS; i++) begin
                slot_exp_seq[i] <= 32'd0;
            end
        end else begin
            if (epoch_changed) begin
                prev_epoch <= cfg_epoch;
                slot_seen  <= '0;
            end

            if (out_ready) begin
                app_rx_tvalid <= s_axis_tvalid;
                if (s_axis_tvalid) begin
                    app_rx_tdata <= s_axis_tdata;
                    app_rx_tkeep <= s_axis_tkeep;
                    app_rx_tlast <= s_axis_tlast;
                    in_frame     <= !s_axis_tlast;

                    if (!in_frame) begin
                        logic        seen_now;
                        logic [31:0] exp_now;
                        logic        is_gap;
                        logic        is_ooo;

                        seen_now = slot_seen[b0_slot] && !epoch_changed;
                        exp_now  = slot_exp_seq[b0_slot];
                        is_gap   = seen_now && (b0_seq_num > exp_now);
                        is_ooo   = seen_now && (b0_seq_num < exp_now);

                        app_rx_stream_id     <= b0_stream_id;
                        app_rx_seq_num       <= b0_seq_num;
                        app_rx_sample_idx    <= b0_sample_idx;
                        app_rx_cfg_epoch     <= cfg_epoch;
                        app_rx_payload_bytes <= s_meta_payload_bytes;
                        app_rx_gap_flag      <= is_gap || is_ooo;
                        app_rx_peer_mac      <= s_peer_mac;
                        app_rx_peer_ip       <= s_peer_ip;
                        app_rx_peer_port     <= s_peer_port;
                        app_rx_peer_ip_sum17 <= s_peer_ip_sum17;
                        stat_app_rx_frames   <= stat_app_rx_frames + 64'd1;

                        slot_seen[b0_slot] <= 1'b1;
                        if (!seen_now || (b0_seq_num >= exp_now)) begin
                            slot_exp_seq[b0_slot] <= b0_seq_num + 32'd1;
                        end
                        if (is_gap) stat_seq_gaps <= stat_seq_gaps + 32'd1;
                        if (is_ooo) stat_seq_ooo  <= stat_seq_ooo + 32'd1;
                    end
                end
            end
        end
    end
endmodule
