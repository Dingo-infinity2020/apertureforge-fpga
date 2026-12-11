// Stage B2 Reusable Single-Port 100GbE Universal Base Shell (322.266 MHz, 512-bit AXI-Stream)
// - Shared network shell for Radio, KIDs, PCIe DMA bridge, or built-in Echo/Bench plugins.
// - Combines:
//     * af_core100g_udp_rx  (wire-speed IPv4/UDP parser + source MAC/IP/port extraction)
//     * af_core100g_rx_fifo (bounded 32 KB packet-atomic commit/rollback FIFO)
//     * af_core100g_app_mon (standardized af_core100g_app_if + 16-stream seq continuity/gap_flag)
//     * af_core100g_arp     (minimal Ethernet II ARP responder)
//     * af_core100g_udp_tx  (static or dynamic per-packet peer UDP framer)
//     * Packet-atomic ARP/UDP TX arbiter + 2-entry CMAC TX skid buffer
module af_core100g_shell #(
    parameter integer FIFO_ADDR_BITS = 9,
    parameter integer STREAM_SLOTS   = 16
) (
    input  wire         clk,
    input  wire         rst,

    // Runtime configuration (quasi-static in clk domain)
    input  wire         cfg_filter_en,
    input  wire         cfg_arp_en,
    input  wire         cfg_dyn_dst_en,
    input  wire [47:0]  cfg_local_mac,
    input  wire [31:0]  cfg_local_ip,
    input  wire [15:0]  cfg_local_port,
    input  wire [47:0]  cfg_static_dst_mac,
    input  wire [31:0]  cfg_static_dst_ip,
    input  wire [15:0]  cfg_static_dst_port,
    input  wire [15:0]  cfg_max_mtu,
    input  wire [15:0]  cfg_epoch,

    // CMAC RX AXI-Stream (non-stallable)
    input  wire [511:0] cmac_rx_tdata,
    input  wire [63:0]  cmac_rx_tkeep,
    input  wire         cmac_rx_tlast,
    input  wire         cmac_rx_tvalid,
    input  wire         cmac_rx_tuser,

    // CMAC TX AXI-Stream (stallable)
    output wire [511:0] cmac_tx_tdata,
    output wire [63:0]  cmac_tx_tkeep,
    output wire         cmac_tx_tlast,
    output wire         cmac_tx_tvalid,
    input  wire         cmac_tx_tready,

    // Standardized Application Ingress Interface (af_core100g_app_if RX)
    output wire [511:0] app_rx_tdata,
    output wire [63:0]  app_rx_tkeep,
    output wire         app_rx_tlast,
    output wire         app_rx_tvalid,
    input  wire         app_rx_tready,
    output wire [15:0]  app_rx_stream_id,
    output wire [31:0]  app_rx_seq_num,
    output wire [63:0]  app_rx_sample_idx,
    output wire [15:0]  app_rx_cfg_epoch,
    output wire [15:0]  app_rx_payload_bytes,
    output wire         app_rx_gap_flag,
    output wire [47:0]  app_rx_peer_mac,
    output wire [31:0]  app_rx_peer_ip,
    output wire [15:0]  app_rx_peer_port,
    output wire [16:0]  app_rx_peer_ip_sum17,

    // Standardized Application Egress Interface (af_core100g_app_if TX)
    input  wire [511:0] app_tx_tdata,
    input  wire [63:0]  app_tx_tkeep,
    input  wire         app_tx_tlast,
    input  wire         app_tx_tvalid,
    output wire         app_tx_tready,
    input  wire [15:0]  app_tx_payload_bytes,
    input  wire [47:0]  app_tx_dst_mac,
    input  wire [31:0]  app_tx_dst_ip,
    input  wire [15:0]  app_tx_dst_port,
    input  wire [16:0]  app_tx_dst_ip_sum17,

    // Observability & Diagnostics
    output wire [63:0]  stat_frames_total,
    output wire [63:0]  stat_udp_ok,
    output wire [31:0]  stat_err_tuser,
    output wire [31:0]  stat_err_proto,
    output wire [31:0]  stat_err_ip_csum,
    output wire [31:0]  stat_err_len,
    output wire [31:0]  stat_err_filter,
    output wire [15:0]  stat_fifo_fill_words,
    output wire [15:0]  stat_fifo_peak_words,
    output wire [31:0]  stat_fifo_drop_ovf,
    output wire [31:0]  stat_fifo_drop_err,
    output wire [63:0]  stat_app_rx_frames,
    output wire [31:0]  stat_seq_gaps,
    output wire [31:0]  stat_seq_ooo,
    output wire [31:0]  stat_arp_rx_req,
    output wire [31:0]  stat_arp_tx_rep,
    output wire [63:0]  stat_udp_tx_frames
);

    // -------------------------------------------------------------------------
    // 1. UDP RX -> Bounded Packet-Atomic FIFO -> App Monitor (af_core100g_app_if)
    // -------------------------------------------------------------------------
    wire [511:0] udp_rx_tdata;
    wire [63:0]  udp_rx_tkeep;
    wire         udp_rx_tlast, udp_rx_tvalid, udp_rx_tuser_err;
    wire [47:0]  udp_rx_src_mac;
    wire [31:0]  udp_rx_src_ip;
    wire [15:0]  udp_rx_src_port;
    wire [15:0]  udp_rx_pay_bytes;

    af_core100g_udp_rx u_udp_rx (
        .clk                  (clk),
        .rst                  (rst),
        .cfg_filter_en        (cfg_filter_en),
        .cfg_dst_mac          (cfg_local_mac),
        .cfg_dst_ip           (cfg_local_ip),
        .cfg_dst_port         (cfg_local_port),
        .cfg_max_mtu          (cfg_max_mtu),
        .s_axis_tdata         (cmac_rx_tdata),
        .s_axis_tkeep         (cmac_rx_tkeep),
        .s_axis_tlast         (cmac_rx_tlast),
        .s_axis_tvalid        (cmac_rx_tvalid),
        .s_axis_tuser         (cmac_rx_tuser),
        .m_axis_tdata         (udp_rx_tdata),
        .m_axis_tkeep         (udp_rx_tkeep),
        .m_axis_tlast         (udp_rx_tlast),
        .m_axis_tvalid        (udp_rx_tvalid),
        .m_axis_tuser_err     (udp_rx_tuser_err),
        .m_meta_src_mac       (udp_rx_src_mac),
        .m_meta_src_ip        (udp_rx_src_ip),
        .m_meta_src_port      (udp_rx_src_port),
        .m_meta_dst_port      (),
        .m_meta_payload_bytes (udp_rx_pay_bytes),
        .stat_frames_total    (stat_frames_total),
        .stat_udp_ok          (stat_udp_ok),
        .stat_err_tuser       (stat_err_tuser),
        .stat_err_proto       (stat_err_proto),
        .stat_err_ip_csum     (stat_err_ip_csum),
        .stat_err_len         (stat_err_len),
        .stat_err_filter      (stat_err_filter)
    );

    wire [511:0] fifo_tdata;
    wire [63:0]  fifo_tkeep;
    wire         fifo_tlast, fifo_tvalid, fifo_tready;
    wire [15:0]  fifo_pay_bytes;
    wire [95:0]  fifo_peer;

    af_core100g_rx_fifo #(.ADDR_BITS(FIFO_ADDR_BITS)) u_rx_fifo (
        .clk                  (clk),
        .rst                  (rst),
        .s_axis_tdata         (udp_rx_tdata),
        .s_axis_tkeep         (udp_rx_tkeep),
        .s_axis_tlast         (udp_rx_tlast),
        .s_axis_tvalid        (udp_rx_tvalid),
        .s_axis_tuser_err     (udp_rx_tuser_err),
        .s_meta_payload_bytes (udp_rx_pay_bytes),
        .s_meta_peer          ({udp_rx_src_mac, udp_rx_src_ip, udp_rx_src_port}),
        .m_axis_tdata         (fifo_tdata),
        .m_axis_tkeep         (fifo_tkeep),
        .m_axis_tlast         (fifo_tlast),
        .m_axis_tvalid        (fifo_tvalid),
        .m_meta_payload_bytes (fifo_pay_bytes),
        .m_meta_peer          (fifo_peer),
        .m_axis_tready        (fifo_tready),
        .stat_fill_words      (stat_fifo_fill_words),
        .stat_peak_words      (stat_fifo_peak_words),
        .stat_drop_overflow   (stat_fifo_drop_ovf),
        .stat_drop_err        (stat_fifo_drop_err)
    );

    af_core100g_app_mon #(.STREAM_SLOTS(STREAM_SLOTS)) u_app_mon (
        .clk                  (clk),
        .rst                  (rst),
        .cfg_epoch            (cfg_epoch),
        .s_axis_tdata         (fifo_tdata),
        .s_axis_tkeep         (fifo_tkeep),
        .s_axis_tlast         (fifo_tlast),
        .s_axis_tvalid        (fifo_tvalid),
        .s_meta_payload_bytes (fifo_pay_bytes),
        .s_meta_peer          (fifo_peer),
        .s_axis_tready        (fifo_tready),
        .app_rx_tdata         (app_rx_tdata),
        .app_rx_tkeep         (app_rx_tkeep),
        .app_rx_tlast         (app_rx_tlast),
        .app_rx_tvalid        (app_rx_tvalid),
        .app_rx_tready        (app_rx_tready),
        .app_rx_stream_id     (app_rx_stream_id),
        .app_rx_seq_num       (app_rx_seq_num),
        .app_rx_sample_idx    (app_rx_sample_idx),
        .app_rx_cfg_epoch     (app_rx_cfg_epoch),
        .app_rx_payload_bytes (app_rx_payload_bytes),
        .app_rx_gap_flag      (app_rx_gap_flag),
        .app_rx_peer_mac      (app_rx_peer_mac),
        .app_rx_peer_ip       (app_rx_peer_ip),
        .app_rx_peer_port     (app_rx_peer_port),
        .app_rx_peer_ip_sum17 (app_rx_peer_ip_sum17),
        .stat_app_rx_frames   (stat_app_rx_frames),
        .stat_seq_gaps        (stat_seq_gaps),
        .stat_seq_ooo         (stat_seq_ooo)
    );

    // -------------------------------------------------------------------------
    // 2. Minimal ARP Responder (snoops CMAC RX)
    // -------------------------------------------------------------------------
    wire [511:0] arp_tx_tdata;
    wire [63:0]  arp_tx_tkeep;
    wire         arp_tx_tlast, arp_tx_tvalid, arp_tx_tready;

    af_core100g_arp u_arp (
        .clk             (clk),
        .rst             (rst),
        .cfg_arp_en      (cfg_arp_en),
        .cfg_local_mac   (cfg_local_mac),
        .cfg_local_ip    (cfg_local_ip),
        .s_axis_tdata    (cmac_rx_tdata),
        .s_axis_tkeep    (cmac_rx_tkeep),
        .s_axis_tlast    (cmac_rx_tlast),
        .s_axis_tvalid   (cmac_rx_tvalid),
        .s_axis_tuser    (cmac_rx_tuser),
        .m_axis_tdata    (arp_tx_tdata),
        .m_axis_tkeep    (arp_tx_tkeep),
        .m_axis_tlast    (arp_tx_tlast),
        .m_axis_tvalid   (arp_tx_tvalid),
        .m_axis_tready   (arp_tx_tready),
        .stat_arp_rx_req (stat_arp_rx_req),
        .stat_arp_tx_rep (stat_arp_tx_rep)
    );

    // -------------------------------------------------------------------------
    // 3. UDP TX Framer (static or dynamic per-packet destination)
    // -------------------------------------------------------------------------
    wire [511:0] utx_tdata;
    wire [63:0]  utx_tkeep;
    wire         utx_tlast, utx_tvalid, utx_tready;

    af_core100g_udp_tx u_udp_tx (
        .clk             (clk),
        .rst             (rst),
        .cfg_dst_mac     (cfg_static_dst_mac),
        .cfg_src_mac     (cfg_local_mac),
        .cfg_src_ip      (cfg_local_ip),
        .cfg_dst_ip      (cfg_static_dst_ip),
        .cfg_src_port    (cfg_local_port),
        .cfg_dst_port    (cfg_static_dst_port),
        .cfg_dyn_dst_en  (cfg_dyn_dst_en),
        .s_axis_tdata    (app_tx_tdata),
        .s_axis_tkeep    (app_tx_tkeep),
        .s_axis_tlast    (app_tx_tlast),
        .s_axis_tvalid   (app_tx_tvalid),
        .s_payload_bytes (app_tx_payload_bytes),
        .s_dst_mac       (app_tx_dst_mac),
        .s_dst_ip        (app_tx_dst_ip),
        .s_dst_port      (app_tx_dst_port),
        .s_dst_ip_sum17  (app_tx_dst_ip_sum17),
        .s_axis_tready   (app_tx_tready),
        .m_axis_tdata    (utx_tdata),
        .m_axis_tkeep    (utx_tkeep),
        .m_axis_tlast    (utx_tlast),
        .m_axis_tvalid   (utx_tvalid),
        .m_axis_tready   (utx_tready),
        .stat_tx_frames  (stat_udp_tx_frames)
    );

    // -------------------------------------------------------------------------
    // 4. Packet-Atomic ARP/UDP TX Arbiter + 2-entry CMAC TX Skid Buffer
    // -------------------------------------------------------------------------
    logic         tx_udp_in_flight = 1'b0;
    logic         skid_in_tready_q = 1'b0;

    wire          sel_arp       = !tx_udp_in_flight && arp_tx_tvalid;
    wire [511:0]  arb_tx_tdata  = sel_arp ? arp_tx_tdata  : utx_tdata;
    wire [63:0]   arb_tx_tkeep  = sel_arp ? arp_tx_tkeep  : utx_tkeep;
    wire          arb_tx_tlast  = sel_arp ? arp_tx_tlast  : utx_tlast;
    wire          arb_tx_tvalid = sel_arp ? arp_tx_tvalid : utx_tvalid;

    assign arp_tx_tready = sel_arp && skid_in_tready_q;
    assign utx_tready    = !sel_arp && skid_in_tready_q;

    logic [511:0] skid_main_tdata = 512'd0;
    logic [63:0]  skid_main_tkeep = 64'd0;
    logic         skid_main_tlast = 1'b0;
    logic         skid_main_valid = 1'b0;

    logic [511:0] skid_buf_tdata  = 512'd0;
    logic [63:0]  skid_buf_tkeep  = 64'd0;
    logic         skid_buf_tlast  = 1'b0;
    logic         skid_buf_valid  = 1'b0;

    always_ff @(posedge clk) begin
        if (rst) begin
            tx_udp_in_flight <= 1'b0;
            skid_main_valid  <= 1'b0;
            skid_buf_valid   <= 1'b0;
            skid_in_tready_q <= 1'b0;
        end else begin
            if (!sel_arp && utx_tvalid && utx_tready) begin
                tx_udp_in_flight <= !utx_tlast;
            end

            if (!skid_main_valid || cmac_tx_tready) begin
                if (skid_buf_valid) begin
                    skid_main_tdata <= skid_buf_tdata;
                    skid_main_tkeep <= skid_buf_tkeep;
                    skid_main_tlast <= skid_buf_tlast;
                    skid_main_valid <= 1'b1;
                    skid_buf_valid  <= 1'b0;
                end else if (arb_tx_tvalid && skid_in_tready_q) begin
                    skid_main_tdata <= arb_tx_tdata;
                    skid_main_tkeep <= arb_tx_tkeep;
                    skid_main_tlast <= arb_tx_tlast;
                    skid_main_valid <= 1'b1;
                end else begin
                    skid_main_valid <= 1'b0;
                end
            end else if (arb_tx_tvalid && skid_in_tready_q) begin
                skid_buf_tdata <= arb_tx_tdata;
                skid_buf_tkeep <= arb_tx_tkeep;
                skid_buf_tlast <= arb_tx_tlast;
                skid_buf_valid <= 1'b1;
            end
            skid_in_tready_q <= (!skid_main_valid || cmac_tx_tready) ||
                                (!skid_buf_valid && !(arb_tx_tvalid && skid_in_tready_q));
        end
    end

    assign cmac_tx_tdata  = skid_main_tdata;
    assign cmac_tx_tkeep  = skid_main_tkeep;
    assign cmac_tx_tlast  = skid_main_tlast;
    assign cmac_tx_tvalid = skid_main_valid;
endmodule
