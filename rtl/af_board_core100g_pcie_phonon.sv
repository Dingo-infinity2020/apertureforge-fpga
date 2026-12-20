`default_nettype none
// ApertureForge Phonon Track (Phase 2.1):
// Single-Port 100GbE + PCIe Gen3 x8 XDMA + Dual-Stream 2x128 @ 1.000 MS/s Phonon Real-Time Recognition (AF000020)
// - FNIC-KU5P (xcku5p-ffvb676-1-i)
// - 100GbE Ingress/Egress A: CMACE4_X0Y0 (Bank 227, QSFP0, RS-FEC, PAUSE OFF) + af_core100g_shell
// - PCIe Egress B: PCIE40E4_X0Y0 (Bank 225+224, Gen3 x8, XDMA AXI-Stream 1x C2H + 1x H2C @ 250 MHz)
// - Phonon Dual-Stream Core (af_phonon_dual_stream_top @ 250 MHz, 500 MS/s aggregate capacity):
//     ICD v1.2 FAST_IQ 256-bit int32 I/Q -> 2x parallel 128-ch (Proj + 16-tap Matched FIR + Trig)
//     -> Unified 256-ch Cross-Line Ballistic Phonon Coincidence Engine -> 32-Byte 0xAF20 Events
// - Runtime-selectable modes via VIO (vio_cmd[25:0], backwards-compatible with AF000012):
//     * vio_cmd[24]=0: 100GbE Echo / Bench / Raw 100GbE->PCIe / H2C<->C2H
//     * vio_cmd[24]=1, vio_cmd[25]=1: 100GbE FAST_IQ -> Phonon Core -> Async Return FIFO -> 100GbE UDP TX (32B 0xAF20 events)
//     * vio_cmd[24]=1, vio_cmd[25]=0: 100GbE FAST_IQ -> Phonon Core -> PCIe XDMA C2H (/dev/xdma0_c2h_0, 32B 0xAF20 events)
module af_board_core100g_pcie_phonon #(
    parameter integer WINDOW_CYCLES = 10000000
) (
    input  wire       SYS_CLK,
    // QSFP0 100GbE
    input  wire       gt_ref_clk_p,
    input  wire       gt_ref_clk_n,
    input  wire [3:0] gt_rxp_in,
    input  wire [3:0] gt_rxn_in,
    output wire [3:0] gt_txp_out,
    output wire [3:0] gt_txn_out,
    output wire       qsfp_0_modsell,
    output wire       qsfp_0_resetl,
    output wire       qsfp_0_lpmode,
    input  wire       qsfp_0_modprsl,
    input  wire       qsfp_0_intl,
    // PCIe Gen3 x8
    input  wire       pcie_refclk_p,
    input  wire       pcie_refclk_n,
    input  wire       pcie_reset_n,
    input  wire [7:0] pcie_rx_p,
    input  wire [7:0] pcie_rx_n,
    output wire [7:0] pcie_tx_p,
    output wire [7:0] pcie_tx_n
);
    assign qsfp_0_modsell = 1'b1;
    assign qsfp_0_resetl  = 1'b1;
    assign qsfp_0_lpmode  = 1'b0;

    // VIO command register (SYS_CLK domain, 30-bit, init 0x00018C00)
    wire [29:0] vio_cmd;
    (* DONT_TOUCH = "TRUE" *) reg [29:0] vio_cmd_r = 30'h0001_8C00;
    (* DONT_TOUCH = "TRUE" *) reg        vio_pcie_rst_sys = 1'b0;
    (* DONT_TOUCH = "TRUE" *) reg        cmac_drp_rst_sys = 1'b0;
    always @(posedge SYS_CLK) begin
        vio_cmd_r        <= vio_cmd;
        vio_pcie_rst_sys <= vio_cmd[8] || vio_cmd[0];
        cmac_drp_rst_sys <= vio_cmd[0];
    end

    wire        vio_sys_reset       = vio_cmd_r[0];
    wire        vio_gt_reset_tx     = vio_cmd_r[1];
    wire        vio_gt_reset_rx     = vio_cmd_r[2];
    wire        vio_core_tx_reset   = vio_cmd_r[3];
    wire        vio_core_rx_reset   = vio_cmd_r[4];
    wire [2:0]  vio_loopback_mode   = vio_cmd_r[7:5];
    wire        vio_dp_reset        = vio_cmd_r[8];
    wire        vio_gen_enable      = vio_cmd_r[9];
    wire        vio_rsfec_enable    = vio_cmd_r[10];
    wire        vio_echo_mode       = vio_cmd_r[11];
    wire [1:0]  vio_run_profile     = vio_cmd_r[13:12];
    wire        vio_filter_dis      = vio_cmd_r[14];
    wire        vio_arp_en          = vio_cmd_r[15];
    wire        vio_dyn_peer        = vio_cmd_r[16];
    wire [3:0]  vio_epoch           = vio_cmd_r[20:17];
    wire        vio_pcie_egress_en  = vio_cmd_r[21];
    wire        vio_pcie_drop_full  = vio_cmd_r[22];
    wire        vio_pcie_h2c_lpbk   = vio_cmd_r[23];
    wire        vio_kids_en         = vio_cmd_r[24];
    wire        vio_kids_udp_ret    = vio_cmd_r[25];
    wire        vio_flush_en        = vio_cmd_r[26];
    wire        vio_raw_tee_en      = vio_cmd_r[27];
    wire        vio_ring_snap_en    = vio_cmd_r[28];
    wire        vio_npu_en          = vio_cmd_r[29];

    // 100 ms measurement window in SYS_CLK domain
    reg [31:0] sys_timer = 32'd0;
    reg [31:0] window_id = 32'd0;
    wire       sample_window = (sys_timer == WINDOW_CYCLES - 1);
    always @(posedge SYS_CLK) begin
        if (sample_window) begin
            sys_timer <= 32'd0;
            window_id <= window_id + 32'd1;
        end else begin
            sys_timer <= sys_timer + 32'd1;
        end
    end

    // -------------------------------------------------------------------------
    // 1. CMAC 100GbE (Bank 227, QSFP0, RS-FEC)
    // -------------------------------------------------------------------------
    wire         gt_ref_clk_out, txusrclk2, rxusrclk2;
    wire [3:0]   gt_powergoodout;
    wire         usr_tx_reset, usr_rx_reset;
    wire [511:0] rx_axis_tdata, tx_axis_tdata;
    wire [63:0]  rx_axis_tkeep, tx_axis_tkeep;
    wire         rx_axis_tvalid, rx_axis_tlast, rx_axis_tuser;
    wire         tx_axis_tvalid, tx_axis_tlast, tx_axis_tready;

    wire         stat_rx_aligned, stat_rx_aligned_err, stat_rx_packet_bad_fcs;
    wire [2:0]   stat_rx_bad_code, stat_rx_bad_fcs;
    wire [19:0]  stat_rx_block_lock;
    wire         stat_rx_hi_ber, stat_rx_local_fault, stat_rx_misaligned;
    wire         stat_rx_remote_fault, stat_rx_status;
    wire         stat_rx_total_good_packets, stat_tx_total_good_packets;
    wire         stat_rx_rsfec_am_lock0, stat_rx_rsfec_am_lock1;
    wire         stat_rx_rsfec_am_lock2, stat_rx_rsfec_am_lock3;
    wire         stat_rx_rsfec_hi_ser, stat_rx_rsfec_lane_alignment_status;
    wire         stat_rx_rsfec_corrected_cw_inc, stat_rx_rsfec_uncorrected_cw_inc;

    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg [16:0] ctrl_m1 = 17'h0018C;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg [16:0] ctrl_sync = 17'h0018C;
    always @(posedge txusrclk2) begin
        ctrl_m1   <= {vio_kids_udp_ret, vio_kids_en, vio_pcie_drop_full, vio_pcie_egress_en,
                      vio_epoch, vio_dyn_peer, vio_arp_en, vio_filter_dis, vio_run_profile,
                      vio_echo_mode, vio_rsfec_enable, vio_gen_enable, vio_dp_reset};
        ctrl_sync <= ctrl_m1;
    end

    wire       dp_rst_sync       = ctrl_sync[0];
    wire       gen_en_sync       = ctrl_sync[1];
    wire       rsfec_en_sync     = ctrl_sync[2];
    wire       echo_mode_sync    = ctrl_sync[3];
    wire [1:0] profile_sync      = ctrl_sync[5:4];
    wire       filter_dis_sync   = ctrl_sync[6];
    wire       arp_en_sync       = ctrl_sync[7];
    wire       dyn_peer_sync     = ctrl_sync[8];
    wire [3:0] epoch_sync        = ctrl_sync[12:9];
    wire       pcie_egress_sync  = ctrl_sync[13];
    wire       pcie_drop_sync    = ctrl_sync[14];
    wire       kids_en_sync      = ctrl_sync[15];
    wire       kids_udp_ret_sync = ctrl_sync[16];

    wire link_up        = stat_rx_aligned && stat_rx_status;
    wire ctl_tx_send_rfi  = !stat_rx_aligned;
    wire ctl_tx_enable    = stat_rx_aligned;
    (* max_fanout = 32 *) reg dp_reset = 1'b1;
    always @(posedge txusrclk2) dp_reset <= usr_tx_reset || usr_rx_reset || dp_rst_sync;

    af_cmac_rsfec cmac (
        .gt_rxp_in                              (gt_rxp_in),
        .gt_rxn_in                              (gt_rxn_in),
        .gt_txp_out                             (gt_txp_out),
        .gt_txn_out                             (gt_txn_out),
        .gt_txusrclk2                           (txusrclk2),
        .gt_rxusrclk2                           (rxusrclk2),
        .gt_ref_clk_out                         (gt_ref_clk_out),
        .gt_powergoodout                        (gt_powergoodout),
        .gt_loopback_in                         ({4{vio_loopback_mode}}),
        .gtwiz_reset_tx_datapath                (vio_gt_reset_tx),
        .gtwiz_reset_rx_datapath                (vio_gt_reset_rx),
        .sys_reset                              (vio_sys_reset),
        .gt_ref_clk_p                           (gt_ref_clk_p),
        .gt_ref_clk_n                           (gt_ref_clk_n),
        .init_clk                               (SYS_CLK),
        .rx_clk                                 (txusrclk2),
        .core_rx_reset                          (vio_core_rx_reset),
        .core_tx_reset                          (vio_core_tx_reset),
        .usr_rx_reset                           (usr_rx_reset),
        .usr_tx_reset                           (usr_tx_reset),
        .rx_axis_tvalid                         (rx_axis_tvalid),
        .rx_axis_tdata                          (rx_axis_tdata),
        .rx_axis_tkeep                          (rx_axis_tkeep),
        .rx_axis_tlast                          (rx_axis_tlast),
        .rx_axis_tuser                          (rx_axis_tuser),
        .tx_axis_tready                         (tx_axis_tready),
        .tx_axis_tvalid                         (tx_axis_tvalid),
        .tx_axis_tdata                          (tx_axis_tdata),
        .tx_axis_tkeep                          (tx_axis_tkeep),
        .tx_axis_tlast                          (tx_axis_tlast),
        .tx_axis_tuser                          (1'b0),
        .tx_preamblein                          (56'd0),
        .ctl_rx_enable                          (1'b1),
        .ctl_rx_force_resync                    (1'b0),
        .ctl_rx_test_pattern                    (1'b0),
        .ctl_tx_enable                          (ctl_tx_enable),
        .ctl_tx_send_rfi                        (ctl_tx_send_rfi),
        .ctl_tx_send_lfi                        (1'b0),
        .ctl_tx_send_idle                       (1'b0),
        .ctl_tx_test_pattern                    (1'b0),
        .ctl_tx_rsfec_enable                    (rsfec_en_sync),
        .ctl_rx_rsfec_enable                    (rsfec_en_sync),
        .ctl_rsfec_ieee_error_indication_mode   (rsfec_en_sync),
        .ctl_rx_rsfec_enable_correction         (rsfec_en_sync),
        .ctl_rx_rsfec_enable_indication         (rsfec_en_sync),
        .stat_rx_aligned                        (stat_rx_aligned),
        .stat_rx_aligned_err                    (stat_rx_aligned_err),
        .stat_rx_bad_code                       (stat_rx_bad_code),
        .stat_rx_bad_fcs                        (stat_rx_bad_fcs),
        .stat_rx_packet_bad_fcs                 (stat_rx_packet_bad_fcs),
        .stat_rx_block_lock                     (stat_rx_block_lock),
        .stat_rx_hi_ber                         (stat_rx_hi_ber),
        .stat_rx_local_fault                    (stat_rx_local_fault),
        .stat_rx_misaligned                     (stat_rx_misaligned),
        .stat_rx_remote_fault                   (stat_rx_remote_fault),
        .stat_rx_status                         (stat_rx_status),
        .stat_rx_total_good_packets             (stat_rx_total_good_packets),
        .stat_tx_total_good_packets             (stat_tx_total_good_packets),
        .stat_rx_rsfec_am_lock0                 (stat_rx_rsfec_am_lock0),
        .stat_rx_rsfec_am_lock1                 (stat_rx_rsfec_am_lock1),
        .stat_rx_rsfec_am_lock2                 (stat_rx_rsfec_am_lock2),
        .stat_rx_rsfec_am_lock3                 (stat_rx_rsfec_am_lock3),
        .stat_rx_rsfec_hi_ser                   (stat_rx_rsfec_hi_ser),
        .stat_rx_rsfec_lane_alignment_status    (stat_rx_rsfec_lane_alignment_status),
        .stat_rx_rsfec_corrected_cw_inc         (stat_rx_rsfec_corrected_cw_inc),
        .stat_rx_rsfec_uncorrected_cw_inc       (stat_rx_rsfec_uncorrected_cw_inc),
        .core_drp_reset                         (cmac_drp_rst_sys),
        .drp_clk                                (SYS_CLK),
        .drp_addr                               (10'd0),
        .drp_di                                 (16'd0),
        .drp_en                                 (1'b0),
        .drp_we                                 (1'b0)
    );

    // -------------------------------------------------------------------------
    // 2. Single-Port 100GbE Universal Base Shell
    // -------------------------------------------------------------------------
    localparam logic [47:0] FPGA_MAC  = 48'h02_AF_00_00_00_06;
    localparam logic [31:0] FPGA_IP   = 32'h0A_64_00_06;
    localparam logic [15:0] FPGA_PORT = 16'd40001;
    localparam logic [47:0] HOST_MAC  = 48'h10_70_FD_1E_2A_BE;
    localparam logic [31:0] HOST_IP   = 32'h0A_64_00_01;
    localparam logic [15:0] HOST_PORT = 16'd40001;
    localparam logic [15:0] STREAM_ID = 16'hAF20;

    reg [15:0] cfg_pay_bytes = 16'd8972;
    reg [47:0] cfg_max_cycles = 48'd19_335_937_500;
    always @(*) begin
        case (profile_sync)
            2'b00: begin cfg_pay_bytes = 16'd8972; cfg_max_cycles = 48'd19_335_937_500; end
            2'b01: begin cfg_pay_bytes = 16'd8972; cfg_max_cycles = 48'd322_265_625;    end
            2'b10: begin cfg_pay_bytes = 16'd1472; cfg_max_cycles = 48'd322_265_625;    end
            2'b11: begin cfg_pay_bytes = 16'd18;   cfg_max_cycles = 48'd322_265_625;    end
        endcase
    end

    wire [511:0] app_rx_tdata, app_tx_tdata;
    wire [63:0]  app_rx_tkeep, app_tx_tkeep;
    wire         app_rx_tlast, app_rx_tvalid, app_rx_tready;
    wire         app_tx_tlast, app_tx_tvalid, app_tx_tready;
    wire [15:0]  app_rx_stream_id, app_rx_cfg_epoch, app_rx_payload_bytes;
    wire [31:0]  app_rx_seq_num;
    wire [63:0]  app_rx_sample_idx;
    wire         app_rx_gap_flag;
    wire [47:0]  app_rx_peer_mac;
    wire [31:0]  app_rx_peer_ip;
    wire [15:0]  app_rx_peer_port;
    wire [16:0]  app_rx_peer_ip_sum17;

    wire [63:0]  udp_rx_frames_total, udp_rx_ok, app_rx_frames, udp_tx_frames;
    wire [31:0]  udp_err_tuser, udp_err_proto, udp_err_csum, udp_err_len, udp_err_filter;
    wire [15:0]  fifo_fill_words, fifo_peak_words;
    wire [31:0]  fifo_drop_ovf, fifo_drop_err;
    wire [31:0]  seq_gaps, seq_ooo, arp_rx_req, arp_tx_rep;

    wire [511:0] gen_tdata;
    wire [63:0]  gen_tkeep;
    wire         gen_tlast, gen_tvalid;
    wire [15:0]  gen_pay_bytes;
    wire [63:0]  gen_tx_pkts, gen_tx_bytes;
    wire [47:0]  gen_active_cycles;
    wire         gen_done;

    wire         chk_tready, bridge_s_tready;
    wire [63:0]  chk_rx_pkts, chk_rx_bytes;
    wire [31:0]  chk_pay_err, chk_seq_err;

    wire [255:0] kids_ret_tx_tdata;
    wire         kids_ret_tx_tvalid, kids_ret_tx_tready;

    (* MAX_FANOUT = 32 *) reg tx_src_echo_r     = 1'b1;
    (* MAX_FANOUT = 32 *) reg tx_src_kids_ret_r = 1'b0;
    (* MAX_FANOUT = 16 *) reg cfg_dyn_dst_r     = 1'b1;
    (* MAX_FANOUT = 32 *) reg to_bridge_r       = 1'b0;
    always @(posedge txusrclk2) begin
        to_bridge_r       <= pcie_egress_sync || kids_en_sync;
        tx_src_kids_ret_r <= kids_en_sync && kids_udp_ret_sync;
        tx_src_echo_r     <= !(pcie_egress_sync || kids_en_sync) && echo_mode_sync;
        cfg_dyn_dst_r     <= !(pcie_egress_sync || kids_en_sync) && echo_mode_sync && dyn_peer_sync;
    end

    assign app_rx_tready = to_bridge_r ? bridge_s_tready :
                           (tx_src_echo_r ? app_tx_tready : chk_tready);

    assign kids_ret_tx_tready = tx_src_kids_ret_r && app_tx_tready;
    assign app_tx_tdata  = tx_src_kids_ret_r ? {256'd0, kids_ret_tx_tdata} :
                           (tx_src_echo_r ? app_rx_tdata : gen_tdata);
    assign app_tx_tkeep  = tx_src_kids_ret_r ? 64'h0000_0000_FFFF_FFFF :
                           (tx_src_echo_r ? app_rx_tkeep : gen_tkeep);
    assign app_tx_tlast  = tx_src_kids_ret_r ? 1'b1 :
                           (tx_src_echo_r ? app_rx_tlast : gen_tlast);
    assign app_tx_tvalid = tx_src_kids_ret_r ? kids_ret_tx_tvalid :
                           (tx_src_echo_r ? app_rx_tvalid : gen_tvalid);
    wire [15:0] app_tx_pay_bytes = tx_src_kids_ret_r ? 16'd32 :
                                   (tx_src_echo_r ? app_rx_payload_bytes : gen_pay_bytes);

    // 1-stage zero-bubble AXI-Stream skid buffer before u_shell/u_udp_tx:
    // decouples tx_src_* mux + pay_bytes from u_udp_tx IPv4 header checksum carry chain.
    localparam int TX_SKID_W = 512 + 64 + 1 + 16 + 48 + 32 + 16 + 17;
    wire [TX_SKID_W-1:0] tx_skid_in = {
        app_tx_tdata, app_tx_tkeep, app_tx_tlast, app_tx_pay_bytes,
        app_rx_peer_mac, app_rx_peer_ip, app_rx_peer_port, app_rx_peer_ip_sum17
    };
    reg                  tx_skid_m_valid = 1'b0;
    reg [TX_SKID_W-1:0]  tx_skid_m_data  = '0;
    reg                  tx_skid_s_valid = 1'b0;
    reg [TX_SKID_W-1:0]  tx_skid_s_data  = '0;
    wire                 app_tx_s_tready;

    assign app_tx_tready = !tx_skid_s_valid;

    always @(posedge txusrclk2) begin
        if (dp_reset) begin
            tx_skid_m_valid <= 1'b0;
            tx_skid_s_valid <= 1'b0;
        end else begin
            if (!tx_skid_m_valid || app_tx_s_tready) begin
                if (tx_skid_s_valid) begin
                    tx_skid_m_valid <= 1'b1;
                    tx_skid_m_data  <= tx_skid_s_data;
                    tx_skid_s_valid <= 1'b0;
                end else begin
                    tx_skid_m_valid <= app_tx_tvalid;
                    if (app_tx_tvalid)
                        tx_skid_m_data <= tx_skid_in;
                end
            end else if (app_tx_tvalid && !tx_skid_s_valid) begin
                tx_skid_s_valid <= 1'b1;
                tx_skid_s_data  <= tx_skid_in;
            end
        end
    end

    wire [511:0] app_tx_s_tdata;
    wire [63:0]  app_tx_s_tkeep;
    wire         app_tx_s_tlast;
    wire [15:0]  app_tx_s_pay_bytes;
    wire [47:0]  app_tx_s_dst_mac;
    wire [31:0]  app_tx_s_dst_ip;
    wire [15:0]  app_tx_s_dst_port;
    wire [16:0]  app_tx_s_dst_ip_sum17;
    assign {
        app_tx_s_tdata, app_tx_s_tkeep, app_tx_s_tlast, app_tx_s_pay_bytes,
        app_tx_s_dst_mac, app_tx_s_dst_ip, app_tx_s_dst_port, app_tx_s_dst_ip_sum17
    } = tx_skid_m_data;

    af_core100g_shell #(.FIFO_ADDR_BITS(9), .STREAM_SLOTS(16)) u_shell (
        .clk                  (txusrclk2),
        .rst                  (dp_reset),
        .cfg_filter_en        (!filter_dis_sync),
        .cfg_arp_en           (arp_en_sync),
        .cfg_dyn_dst_en       (cfg_dyn_dst_r),
        .cfg_local_mac        (FPGA_MAC),
        .cfg_local_ip         (FPGA_IP),
        .cfg_local_port       (FPGA_PORT),
        .cfg_static_dst_mac   ((echo_mode_sync || tx_src_kids_ret_r) ? HOST_MAC  : FPGA_MAC),
        .cfg_static_dst_ip    ((echo_mode_sync || tx_src_kids_ret_r) ? HOST_IP   : FPGA_IP),
        .cfg_static_dst_port  ((echo_mode_sync || tx_src_kids_ret_r) ? HOST_PORT : FPGA_PORT),
        .cfg_max_mtu          (16'd9000),
        .cfg_epoch            ({12'd0, epoch_sync}),
        .cmac_rx_tdata        (rx_axis_tdata),
        .cmac_rx_tkeep        (rx_axis_tkeep),
        .cmac_rx_tlast        (rx_axis_tlast),
        .cmac_rx_tvalid       (rx_axis_tvalid),
        .cmac_rx_tuser        (rx_axis_tuser),
        .cmac_tx_tdata        (tx_axis_tdata),
        .cmac_tx_tkeep        (tx_axis_tkeep),
        .cmac_tx_tlast        (tx_axis_tlast),
        .cmac_tx_tvalid       (tx_axis_tvalid),
        .cmac_tx_tready       (tx_axis_tready),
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
        .app_tx_tdata         (app_tx_s_tdata),
        .app_tx_tkeep         (app_tx_s_tkeep),
        .app_tx_tlast         (app_tx_s_tlast),
        .app_tx_tvalid        (tx_skid_m_valid),
        .app_tx_tready        (app_tx_s_tready),
        .app_tx_payload_bytes (app_tx_s_pay_bytes),
        .app_tx_dst_mac       (app_tx_s_dst_mac),
        .app_tx_dst_ip        (app_tx_s_dst_ip),
        .app_tx_dst_port      (app_tx_s_dst_port),
        .app_tx_dst_ip_sum17  (app_tx_s_dst_ip_sum17),
        .stat_frames_total    (udp_rx_frames_total),
        .stat_udp_ok          (udp_rx_ok),
        .stat_err_tuser       (udp_err_tuser),
        .stat_err_proto       (udp_err_proto),
        .stat_err_ip_csum     (udp_err_csum),
        .stat_err_len         (udp_err_len),
        .stat_err_filter      (udp_err_filter),
        .stat_fifo_fill_words (fifo_fill_words),
        .stat_fifo_peak_words (fifo_peak_words),
        .stat_fifo_drop_ovf   (fifo_drop_ovf),
        .stat_fifo_drop_err   (fifo_drop_err),
        .stat_app_rx_frames   (app_rx_frames),
        .stat_seq_gaps        (seq_gaps),
        .stat_seq_ooo         (seq_ooo),
        .stat_arp_rx_req      (arp_rx_req),
        .stat_arp_tx_rep      (arp_tx_rep),
        .stat_udp_tx_frames   (udp_tx_frames)
    );

    af_core100g_udp_gen u_udp_gen (
        .clk                   (txusrclk2),
        .rst                   (dp_reset),
        .enable                (gen_en_sync && link_up && !tx_src_echo_r && !to_bridge_r),
        .cfg_payload_bytes     (cfg_pay_bytes),
        .cfg_stream_id         (STREAM_ID),
        .cfg_max_frames        (64'd0),
        .cfg_max_cycles        (cfg_max_cycles),
        .m_axis_tdata          (gen_tdata),
        .m_axis_tkeep          (gen_tkeep),
        .m_axis_tlast          (gen_tlast),
        .m_axis_tvalid         (gen_tvalid),
        .m_payload_bytes       (gen_pay_bytes),
        .m_axis_tready         (!tx_src_echo_r && !to_bridge_r && app_tx_tready),
        .stat_tx_packets       (gen_tx_pkts),
        .stat_tx_payload_bytes (gen_tx_bytes),
        .stat_active_cycles    (gen_active_cycles),
        .stat_done             (gen_done)
    );

    af_core100g_udp_chk u_udp_chk (
        .clk                   (txusrclk2),
        .rst                   (dp_reset),
        .cfg_stream_id         (STREAM_ID),
        .s_axis_tdata          (app_rx_tdata),
        .s_axis_tkeep          (app_rx_tkeep),
        .s_axis_tlast          (app_rx_tlast),
        .s_axis_tvalid         (!to_bridge_r && !tx_src_echo_r && app_rx_tvalid),
        .s_meta_payload_bytes  (app_rx_payload_bytes),
        .s_axis_tready         (chk_tready),
        .cfg_bp_div            (4'd0),
        .stat_rx_packets       (chk_rx_pkts),
        .stat_rx_payload_bytes (chk_rx_bytes),
        .stat_payload_err      (chk_pay_err),
        .stat_seq_err          (chk_seq_err),
        .stat_last_seq         ()
    );

    // -------------------------------------------------------------------------
    // 3. PCIe Gen3 x8 XDMA AXI-Stream (250 MHz) + Dual-Stream Phonon Recognition Core
    // -------------------------------------------------------------------------
    wire pcie_sys_clk, pcie_sys_clk_gt, pcie_sys_rst_n;
    IBUFDS_GTE4 #(
        .REFCLK_EN_TX_PATH (1'b0),
        .REFCLK_HROW_CK_SEL(2'b00),
        .REFCLK_ICNTL_RX   (2'b00)
    ) u_pcie_refclk_ibuf (
        .I(pcie_refclk_p), .IB(pcie_refclk_n), .CEB(1'b0),
        .O(pcie_sys_clk_gt), .ODIV2(pcie_sys_clk)
    );
    IBUF u_pcie_rst_ibuf (.I(pcie_reset_n), .O(pcie_sys_rst_n));

    wire         user_lnk_up, axi_aclk, axi_aresetn, msi_enable;
    wire [2:0]   msi_vector_width;
    wire [0:0]   usr_irq_ack;

    wire [255:0] br_c2h_tdata, xdma_c2h_tdata, xdma_h2c_tdata;
    wire [31:0]  br_c2h_tkeep, xdma_c2h_tkeep, xdma_h2c_tkeep;
    wire         br_c2h_tlast, br_c2h_tvalid, br_c2h_tready;
    wire         xdma_c2h_tlast, xdma_c2h_tvalid, xdma_c2h_tready;
    wire         xdma_h2c_tlast, xdma_h2c_tvalid, xdma_h2c_tready;

    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg [7:0] pcie_ctrl_m1 = 8'd0, pcie_ctrl_sync = 8'd0;
    always @(posedge axi_aclk) begin
        pcie_ctrl_m1   <= {vio_npu_en, vio_ring_snap_en, vio_raw_tee_en, vio_flush_en, vio_pcie_rst_sys, vio_kids_udp_ret, vio_kids_en, vio_pcie_h2c_lpbk};
        pcie_ctrl_sync <= pcie_ctrl_m1;
    end
    wire pcie_h2c_lpbk_axi = pcie_ctrl_sync[0];
    wire kids_en_axi       = pcie_ctrl_sync[1];
    wire kids_udp_ret_axi  = pcie_ctrl_sync[2];
    (* max_fanout = 32 *) reg kids_rst_axi      = 1'b1;
    (* max_fanout = 16 *) reg raw_tee_en_axi    = 1'b0;
    (* max_fanout = 16 *) reg ring_snap_en_axi  = 1'b0;
    (* max_fanout = 16 *) reg npu_en_axi        = 1'b0;
    always @(posedge axi_aclk) begin
        kids_rst_axi     <= pcie_ctrl_sync[3];
        raw_tee_en_axi   <= pcie_ctrl_sync[5] && !pcie_ctrl_sync[6];
        ring_snap_en_axi <= pcie_ctrl_sync[6];
        npu_en_axi       <= pcie_ctrl_sync[7];
    end
    wire flush_en_axi      = pcie_ctrl_sync[4];

    wire bridge_m_rst = kids_udp_ret_axi ? kids_rst_axi : (!axi_aresetn || kids_rst_axi);

    wire [63:0] br_in_frames, br_out_frames, br_out_beats;
    wire [31:0] br_drop_frames;

    af_core100g_pcie_bridge #(.FIFO_DEPTH(1024)) u_pcie_bridge (
        .s_clk            (txusrclk2),
        .s_rst            (dp_reset),
        .cfg_enable       (to_bridge_r),
        .cfg_drop_on_full (pcie_drop_sync),
        .s_axis_tdata     (app_rx_tdata),
        .s_axis_tkeep     (app_rx_tkeep),
        .s_axis_tlast     (app_rx_tlast),
        .s_axis_tvalid    (to_bridge_r && app_rx_tvalid),
        .s_axis_tready    (bridge_s_tready),
        .stat_in_frames   (br_in_frames),
        .stat_drop_frames (br_drop_frames),
        .m_clk            (axi_aclk),
        .m_rst            (bridge_m_rst),
        .m_axis_tdata     (br_c2h_tdata),
        .m_axis_tkeep     (br_c2h_tkeep),
        .m_axis_tlast     (br_c2h_tlast),
        .m_axis_tvalid    (br_c2h_tvalid),
        .m_axis_tready    (br_c2h_tready),
        .stat_out_frames  (br_out_frames),
        .stat_out_beats   (br_out_beats)
    );

    // Dual-Stream 2x128 @ 1.000 MS/s Phonon Real-Time Recognition Core (250 MHz, 500 MS/s capacity)
    wire         phonon_core_ready;
    wire         kids_s_tready;
    wire [255:0] kids_ev_tdata, kids_snap_tdata;
    wire [31:0]  kids_ev_tkeep, kids_snap_tkeep;
    wire         kids_ev_tvalid, kids_ev_tready, kids_ev_tlast;
    wire         kids_snap_tvalid, kids_snap_tready, kids_snap_tlast;
    wire [31:0]  ph_in_pkts, ph_in_samples, ph_cfg_writes, ph_bad_pkts, ph_sat_samples;
    wire [31:0]  ph_triggers, ph_ev_single, ph_ev_burst, ph_ev_glitch, ph_bursts, ph_dropped;
    wire [31:0]  ph_overload, ph_seq_gaps, ph_dup_pkts, ph_ooo_pkts, ph_epoch_switches;
    wire [31:0]  ph_snaps_emitted, ph_snaps_merged, ph_snaps_ovf_drop, ph_snaps_late_drop, ph_snaps_bp_abort;
    wire [31:0]  ph_npu_inferences, ph_npu_weight_updates;

    // 2:1 Packet-Atomic Ingress Arbiter into u_phonon_core (250 MHz axi_aclk):
    //   - Source 0: br_c2h_*   (100GbE UDP RX from T510)
    //   - Source 1: xdma_h2c_* (Host PCIe H2C for 0xC001/0xC002/0xC003 runtime config & live-silicon HIL)
    // Priority at packet boundary goes to xdma_h2c so host config frames never starve behind 100GbE traffic.
    reg arb_lock = 1'b0;
    reg arb_sel  = 1'b0; // 0 = br_c2h (100GbE), 1 = xdma_h2c (PCIe H2C)

    wire         arb_cur_sel  = arb_lock ? arb_sel : (xdma_h2c_tvalid ? 1'b1 : 1'b0);
    wire         arb_tvalid   = kids_en_axi && !pcie_h2c_lpbk_axi &&
                                (arb_cur_sel ? xdma_h2c_tvalid : br_c2h_tvalid);
    wire [255:0] arb_tdata    = arb_cur_sel ? xdma_h2c_tdata : br_c2h_tdata;
    wire         arb_tlast    = arb_cur_sel ? xdma_h2c_tlast : br_c2h_tlast;

    always @(posedge axi_aclk) begin
        if (kids_rst_axi || !kids_en_axi || pcie_h2c_lpbk_axi) begin
            arb_lock <= 1'b0;
            arb_sel  <= 1'b0;
        end else if (arb_tvalid && kids_s_tready) begin
            if (arb_tlast) begin
                arb_lock <= 1'b0;
            end else begin
                arb_lock <= 1'b1;
                arb_sel  <= arb_cur_sel;
            end
        end
    end

    af_phonon_dual_stream_top #(
        .N_CHANS_PER_LINE (128),
        .N_TAPS           (16),
        .MAX_CLUSTER      (256)
    ) u_phonon_core (
        .clk                   (axi_aclk),
        .rst                   (kids_rst_axi),
        .flush_en              (flush_en_axi),
        .npu_en                (npu_en_axi),
        .ring_snap_en          (ring_snap_en_axi),
        .core_ready            (phonon_core_ready),
        .s_axis_tdata          (arb_tdata),
        .s_axis_tvalid         (arb_tvalid),
        .s_axis_tready         (kids_s_tready),
        .s_axis_tlast          (arb_tlast),
        .m_axis_ev_tdata       (kids_ev_tdata),
        .m_axis_ev_tkeep       (kids_ev_tkeep),
        .m_axis_ev_tvalid      (kids_ev_tvalid),
        .m_axis_ev_tready      (kids_ev_tready),
        .m_axis_ev_tlast       (kids_ev_tlast),
        .m_axis_snap_tdata     (kids_snap_tdata),
        .m_axis_snap_tkeep     (kids_snap_tkeep),
        .m_axis_snap_tvalid    (kids_snap_tvalid),
        .m_axis_snap_tready    (kids_snap_tready),
        .m_axis_snap_tlast     (kids_snap_tlast),
        .cnt_in_pkts           (ph_in_pkts),
        .cnt_in_samples        (ph_in_samples),
        .cnt_cfg_writes        (ph_cfg_writes),
        .cnt_bad_pkts          (ph_bad_pkts),
        .cnt_sat_samples       (ph_sat_samples),
        .cnt_triggers          (ph_triggers),
        .cnt_ev_single         (ph_ev_single),
        .cnt_ev_burst          (ph_ev_burst),
        .cnt_ev_glitch         (ph_ev_glitch),
        .cnt_bursts            (ph_bursts),
        .cnt_dropped           (ph_dropped),
        .cnt_overload          (ph_overload),
        .cnt_seq_gaps          (ph_seq_gaps),
        .cnt_dup_pkts          (ph_dup_pkts),
        .cnt_ooo_pkts          (ph_ooo_pkts),
        .cnt_epoch_switches    (ph_epoch_switches),
        .cnt_snaps_emitted     (ph_snaps_emitted),
        .cnt_snaps_merged      (ph_snaps_merged),
        .cnt_snaps_ovf_drop    (ph_snaps_ovf_drop),
        .cnt_snaps_late_drop   (ph_snaps_late_drop),
        .cnt_snaps_bp_abort    (ph_snaps_bp_abort),
        .cnt_npu_inferences    (ph_npu_inferences),
        .cnt_npu_weight_updates(ph_npu_weight_updates)
    );

    // -------------------------------------------------------------------------
    // Optional Raw FAST_IQ + 0xAF20 Event Dual-Output Tee (vio_cmd[27])
    // Tees 100GbE FAST_IQ packets into a 16384-beat packet-safe URAM FIFO
    // (CASCADE_HEIGHT=2, ~1.92 ms @ 500 kpps) with atomic packet-level
    // drop-on-full so it NEVER backpressures u_phonon_core.
    // Batches up to 96 FAST_IQ packets (52,224 B < 64 KB XDMA ST-C2H limit)
    // per C2H EOP (TLAST) to keep XDMA poll_mode=0 MSI-X rate ~5.2 kHz, and
    // flushes partial batches on idle (65 us) or flush_en_axi with zero deadlock.
    // -------------------------------------------------------------------------
    wire [255:0] raw_tee_m_tdata;
    wire         raw_tee_m_tlast, raw_tee_m_tvalid, raw_tee_m_tready;
    wire         raw_tee_s_tready;
    wire [12:0]  raw_tee_wr_cnt;

    wire br_c2h_fire = kids_en_axi && !pcie_h2c_lpbk_axi && !kids_udp_ret_axi &&
                       br_c2h_tvalid && br_c2h_tready;

    reg        raw_tee_in_pkt   = 1'b0;
    reg        raw_tee_drop_cur = 1'b0;
    reg [31:0] ph_raw_tee_drops = 32'd0;

    wire raw_tee_start_drop = !raw_tee_in_pkt && ((raw_tee_wr_cnt > 13'd3600) || !raw_tee_s_tready);
    wire raw_tee_push       = raw_tee_en_axi && br_c2h_fire &&
                              !(raw_tee_in_pkt ? raw_tee_drop_cur : raw_tee_start_drop);

    // 1-cycle input pipeline register to break BRAM -> LUT -> URAM setup path
    reg         raw_tee_push_q  = 1'b0;
    reg [255:0] raw_tee_tdata_q = 256'd0;
    reg         raw_tee_tlast_q = 1'b0;

    always @(posedge axi_aclk) begin
        if (kids_rst_axi || !raw_tee_en_axi) begin
            raw_tee_in_pkt   <= 1'b0;
            raw_tee_drop_cur <= 1'b0;
            raw_tee_push_q   <= 1'b0;
            raw_tee_tlast_q  <= 1'b0;
            if (kids_rst_axi) ph_raw_tee_drops <= 32'd0;
        end else begin
            raw_tee_push_q  <= raw_tee_push;
            raw_tee_tdata_q <= br_c2h_tdata;
            raw_tee_tlast_q <= br_c2h_tlast;
            if (br_c2h_fire) begin
                if (!raw_tee_in_pkt) begin
                    if (raw_tee_start_drop) begin
                        ph_raw_tee_drops <= ph_raw_tee_drops + 32'd1;
                        if (!br_c2h_tlast) begin
                            raw_tee_in_pkt   <= 1'b1;
                            raw_tee_drop_cur <= 1'b1;
                        end
                    end else if (!br_c2h_tlast) begin
                        raw_tee_in_pkt   <= 1'b1;
                        raw_tee_drop_cur <= 1'b0;
                    end
                end else if (br_c2h_tlast) begin
                    raw_tee_in_pkt   <= 1'b0;
                    raw_tee_drop_cur <= 1'b0;
                end
            end
        end
    end

    xpm_fifo_axis #(
        .CASCADE_HEIGHT      (2),
        .CDC_SYNC_STAGES     (2),
        .CLOCKING_MODE       ("common_clock"),
        .ECC_MODE            ("no_ecc"),
        .FIFO_DEPTH          (4096),
        .FIFO_MEMORY_TYPE    ("ultra"),
        .PACKET_FIFO         ("true"),
        .PROG_EMPTY_THRESH   (10),
        .PROG_FULL_THRESH    (3600),
        .RD_DATA_COUNT_WIDTH (13),
        .RELATED_CLOCKS      (0),
        .SIM_ASSERT_CHK      (0),
        .TDATA_WIDTH         (256),
        .TDEST_WIDTH         (1),
        .TID_WIDTH           (1),
        .TUSER_WIDTH         (1),
        .USE_ADV_FEATURES    ("0004"),
        .WR_DATA_COUNT_WIDTH (13)
    ) u_raw_tee_fifo (
        .s_aclk             (axi_aclk),
        .s_aresetn          (!kids_rst_axi && raw_tee_en_axi),
        .s_axis_tdata       (raw_tee_tdata_q),
        .s_axis_tkeep       (32'hFFFF_FFFF),
        .s_axis_tstrb       (32'hFFFF_FFFF),
        .s_axis_tlast       (raw_tee_tlast_q),
        .s_axis_tvalid      (raw_tee_push_q),
        .s_axis_tready      (raw_tee_s_tready),
        .s_axis_tid         (1'b0),
        .s_axis_tdest       (1'b0),
        .s_axis_tuser       (1'b0),
        .m_aclk             (axi_aclk),
        .m_axis_tdata       (raw_tee_m_tdata),
        .m_axis_tkeep       (),
        .m_axis_tstrb       (),
        .m_axis_tlast       (raw_tee_m_tlast),
        .m_axis_tvalid      (raw_tee_m_tvalid),
        .m_axis_tready      (raw_tee_m_tready),
        .m_axis_tid         (),
        .m_axis_tdest       (),
        .m_axis_tuser       (),
        .injectdbiterr_axis (1'b0),
        .injectsbiterr_axis (1'b0),
        .prog_empty_axis    (),
        .prog_full_axis     (),
        .rd_data_count_axis (),
        .wr_data_count_axis (raw_tee_wr_cnt),
        .almost_empty_axis  (),
        .almost_full_axis   (),
        .dbiterr_axis       (),
        .sbiterr_axis       ()
    );

    // Deadlock-free complete-batch EOP controller for raw_tee (250 MHz axi_aclk)
    // 16384-beat URAM FIFO (CASCADE_HEIGHT=2, ~1.92 ms @ 500 kpps, 96-pkt = 52,224 B < 64 KB EOP batches)
    reg [10:0] raw_tee_pkt_cnt  = 11'd0;
    reg [15:0] raw_idle_cnt     = 16'd0;
    reg        raw_burst_active = 1'b0;
    reg [7:0]  raw_burst_rem    = 8'd0;

    wire raw_tee_pkt_in  = raw_tee_push_q && raw_tee_s_tready && raw_tee_tlast_q;
    wire raw_tee_m_fire  = raw_tee_m_tvalid && raw_tee_m_tready;
    wire raw_tee_pkt_out = raw_tee_m_fire && raw_tee_m_tlast;
    wire raw_tee_batch_tlast = raw_tee_m_tlast && (raw_burst_rem <= 8'd1);
    wire raw_tee_m_tvalid_gated = raw_tee_en_axi && raw_burst_active && raw_tee_m_tvalid;

    wire raw_batch_start = !raw_burst_active && (raw_tee_pkt_cnt != 11'd0) &&
                           ((raw_tee_pkt_cnt >= 11'd96) ||
                            (raw_idle_cnt >= 16'd16384) || flush_en_axi);

    always @(posedge axi_aclk) begin
        if (kids_rst_axi || !raw_tee_en_axi) begin
            raw_tee_pkt_cnt  <= 11'd0;
            raw_idle_cnt     <= 16'd0;
            raw_burst_active <= 1'b0;
            raw_burst_rem    <= 8'd0;
        end else begin
            case ({raw_tee_pkt_in, raw_tee_pkt_out})
                2'b10: raw_tee_pkt_cnt <= raw_tee_pkt_cnt + 11'd1;
                2'b01: raw_tee_pkt_cnt <= raw_tee_pkt_cnt - 11'd1;
                default: ;
            endcase

            if (raw_tee_push_q) begin
                raw_idle_cnt <= 16'd0;
            end else if (raw_tee_pkt_cnt != 11'd0) begin
                if (raw_idle_cnt < 16'd16384)
                    raw_idle_cnt <= raw_idle_cnt + 16'd1;
            end else begin
                raw_idle_cnt <= 16'd0;
            end

            if (raw_batch_start) begin
                raw_burst_active <= 1'b1;
                raw_burst_rem    <= (raw_tee_pkt_cnt >= 11'd96) ? 8'd96 : raw_tee_pkt_cnt[7:0];
            end else if (raw_burst_active && raw_tee_pkt_out) begin
                if (raw_burst_rem <= 8'd1) begin
                    raw_burst_active <= 1'b0;
                    raw_burst_rem    <= 8'd0;
                end else begin
                    raw_burst_rem    <= raw_burst_rem - 8'd1;
                end
            end
        end
    end

    // 1-beat lookahead coalescer for 0xAF20 events (packs back-to-back bursts into 1 EOP <= 64 events)
    reg         ev_hold_v    = 1'b0;
    reg [255:0] ev_hold_d    = 256'd0;
    reg [31:0]  ev_hold_k    = 32'd0;
    reg [5:0]   ev_batch_cnt = 6'd0;

    // Inter-EOP cooldown (16.384 us @ 250 MHz when raw_tee_en_axi=1) so XDMA 64 KB AIO
    // descriptors complete cleanly on every EOP without multi-descriptor overlap.
    reg [12:0] c2h_eop_gap_cnt = 13'd0;
    wire       c2h_gap_active  = (c2h_eop_gap_cnt != 13'd0);

    // Packet-atomic C2H egress arbiter:
    //   Priority 1 (2'd0): 0xAF20 Events
    //   Priority 2 (2'd1): 0xAF30 Triggered Ring Snapshots (vio_cmd[28])
    //   Priority 3 (2'd2): Legacy Raw FAST_IQ Tee (vio_cmd[27])
    reg       c2h_mux_lock = 1'b0;
    reg [1:0] c2h_mux_sel  = 2'd0;

    wire ev_out_tlast  = !kids_ev_tvalid || (ev_batch_cnt == 6'd63);
    wire snap_vld_g    = ring_snap_en_axi && kids_snap_tvalid;
    wire [1:0] c2h_cur_sel = c2h_mux_lock ? c2h_mux_sel :
                             (ev_hold_v ? 2'd0 :
                             (snap_vld_g ? 2'd1 :
                             (raw_tee_m_tvalid_gated ? 2'd2 : 2'd0)));
    wire c2h_ph_tvalid = !c2h_gap_active && (
        (c2h_cur_sel == 2'd0) ? ev_hold_v :
        (c2h_cur_sel == 2'd1) ? snap_vld_g : raw_tee_m_tvalid_gated
    );
    wire [255:0] c2h_ph_tdata = (c2h_cur_sel == 2'd0) ? ev_hold_d :
                                (c2h_cur_sel == 2'd1) ? kids_snap_tdata : raw_tee_m_tdata;
    wire [31:0]  c2h_ph_tkeep = (c2h_cur_sel == 2'd0) ? ev_hold_k :
                                (c2h_cur_sel == 2'd1) ? kids_snap_tkeep : 32'hFFFF_FFFF;
    wire c2h_ph_tlast  = (c2h_cur_sel == 2'd0) ? ev_out_tlast :
                         (c2h_cur_sel == 2'd1) ? kids_snap_tlast : raw_tee_batch_tlast;
    wire ev_out_fire   = kids_en_axi && !kids_udp_ret_axi && !pcie_h2c_lpbk_axi &&
                         !c2h_gap_active && (c2h_cur_sel == 2'd0) && ev_hold_v && xdma_c2h_tready;

    always @(posedge axi_aclk) begin
        if (kids_rst_axi || !kids_en_axi || kids_udp_ret_axi || pcie_h2c_lpbk_axi) begin
            ev_hold_v       <= 1'b0;
            ev_batch_cnt    <= 6'd0;
            c2h_mux_lock    <= 1'b0;
            c2h_mux_sel     <= 2'd0;
            c2h_eop_gap_cnt <= 13'd0;
        end else begin
            // 1-beat lookahead skid for 0xAF20 events
            if (!ev_hold_v || ev_out_fire) begin
                ev_hold_v <= kids_ev_tvalid;
                if (kids_ev_tvalid) begin
                    ev_hold_d <= kids_ev_tdata;
                    ev_hold_k <= kids_ev_tkeep;
                end
            end
            if (ev_out_fire) begin
                ev_batch_cnt <= ev_out_tlast ? 6'd0 : (ev_batch_cnt + 6'd1);
            end

            // Inter-EOP cooldown & packet-atomic C2H mux lock
            if (c2h_gap_active) begin
                c2h_eop_gap_cnt <= c2h_eop_gap_cnt - 13'd1;
            end else if (c2h_ph_tvalid && xdma_c2h_tready) begin
                if (c2h_ph_tlast) begin
                    c2h_mux_lock    <= 1'b0;
                    c2h_eop_gap_cnt <= raw_tee_en_axi ? 13'd4096 : 13'd0;
                end else begin
                    c2h_mux_lock    <= 1'b1;
                    c2h_mux_sel     <= c2h_cur_sel;
                end
            end
        end
    end

    // Async Return FIFO: 250 MHz (axi_aclk) 256-bit 0xAF20 Events -> 322.266 MHz (txusrclk2) 100GbE UDP TX
    wire kids_ret_s_tready;
    xpm_fifo_axis #(
        .CDC_SYNC_STAGES     (2),
        .CLOCKING_MODE       ("independent_clock"),
        .ECC_MODE            ("no_ecc"),
        .FIFO_DEPTH          (256),
        .FIFO_MEMORY_TYPE    ("block"),
        .PACKET_FIFO         ("false"),
        .PROG_EMPTY_THRESH   (10),
        .PROG_FULL_THRESH    (240),
        .RD_DATA_COUNT_WIDTH (9),
        .RELATED_CLOCKS      (0),
        .SIM_ASSERT_CHK      (0),
        .TDATA_WIDTH         (256),
        .TDEST_WIDTH         (1),
        .TID_WIDTH           (1),
        .TUSER_WIDTH         (1),
        .USE_ADV_FEATURES    ("0000"),
        .WR_DATA_COUNT_WIDTH (9)
    ) u_kids_ret_fifo (
        .s_aclk           (axi_aclk),
        .s_aresetn        (!kids_rst_axi),
        .s_axis_tdata     (kids_ev_tdata),
        .s_axis_tkeep     (32'hFFFF_FFFF),
        .s_axis_tstrb     (32'hFFFF_FFFF),
        .s_axis_tlast     (1'b1),
        .s_axis_tvalid    (kids_en_axi && kids_udp_ret_axi && kids_ev_tvalid),
        .s_axis_tready    (kids_ret_s_tready),
        .s_axis_tid       (1'b0),
        .s_axis_tdest     (1'b0),
        .s_axis_tuser     (1'b0),
        .m_aclk           (txusrclk2),
        .m_axis_tdata     (kids_ret_tx_tdata),
        .m_axis_tkeep     (),
        .m_axis_tstrb     (),
        .m_axis_tlast     (),
        .m_axis_tvalid    (kids_ret_tx_tvalid),
        .m_axis_tready    (kids_ret_tx_tready),
        .m_axis_tid       (),
        .m_axis_tdest     (),
        .m_axis_tuser     (),
        .injectdbiterr_axis(1'b0),
        .injectsbiterr_axis(1'b0),
        .prog_empty_axis  (),
        .prog_full_axis   (),
        .rd_data_count_axis(),
        .wr_data_count_axis(),
        .almost_empty_axis(),
        .almost_full_axis (),
        .dbiterr_axis     (),
        .sbiterr_axis     ()
    );

    assign kids_ev_tready   = kids_udp_ret_axi ? kids_ret_s_tready :
                              (!pcie_h2c_lpbk_axi && (!ev_hold_v || ev_out_fire));
    assign kids_snap_tready = kids_en_axi && !kids_udp_ret_axi && !pcie_h2c_lpbk_axi &&
                              ring_snap_en_axi && !c2h_gap_active &&
                              (c2h_cur_sel == 2'd1) && xdma_c2h_tready;
    assign raw_tee_m_tready = kids_en_axi && !kids_udp_ret_axi && !pcie_h2c_lpbk_axi &&
                              raw_tee_en_axi && raw_burst_active && !c2h_gap_active &&
                              (c2h_cur_sel == 2'd2) && xdma_c2h_tready;

    assign br_c2h_tready    = kids_en_axi ?
                              (!pcie_h2c_lpbk_axi && (arb_lock ? !arb_sel : !xdma_h2c_tvalid) && kids_s_tready) :
                              (pcie_h2c_lpbk_axi ? 1'b0 : xdma_c2h_tready);

    assign xdma_c2h_tdata   = pcie_h2c_lpbk_axi ? xdma_h2c_tdata  :
                              (kids_en_axi ? c2h_ph_tdata : br_c2h_tdata);
    assign xdma_c2h_tkeep   = pcie_h2c_lpbk_axi ? xdma_h2c_tkeep  :
                              (kids_en_axi ? c2h_ph_tkeep : br_c2h_tkeep);
    assign xdma_c2h_tlast   = pcie_h2c_lpbk_axi ? xdma_h2c_tlast  :
                              (kids_en_axi ? c2h_ph_tlast : br_c2h_tlast);
    assign xdma_c2h_tvalid  = pcie_h2c_lpbk_axi ? xdma_h2c_tvalid :
                              (kids_en_axi ? (!kids_udp_ret_axi && c2h_ph_tvalid) : br_c2h_tvalid);
    assign xdma_h2c_tready  = pcie_h2c_lpbk_axi ? xdma_c2h_tready :
                              (kids_en_axi ? ((!arb_lock || arb_sel) && kids_s_tready) : 1'b1);

    af_xdma_stream u_xdma (
        .sys_clk                  (pcie_sys_clk),
        .sys_clk_gt               (pcie_sys_clk_gt),
        .sys_rst_n                (pcie_sys_rst_n),
        .user_lnk_up              (user_lnk_up),
        .pci_exp_txp              (pcie_tx_p),
        .pci_exp_txn              (pcie_tx_n),
        .pci_exp_rxp              (pcie_rx_p),
        .pci_exp_rxn              (pcie_rx_n),
        .axi_aclk                 (axi_aclk),
        .axi_aresetn              (axi_aresetn),
        .usr_irq_req              (1'b0),
        .usr_irq_ack              (usr_irq_ack),
        .msi_enable               (msi_enable),
        .msi_vector_width         (msi_vector_width),
        .s_axis_c2h_tdata_0       (xdma_c2h_tdata),
        .s_axis_c2h_tlast_0       (xdma_c2h_tlast),
        .s_axis_c2h_tvalid_0      (xdma_c2h_tvalid),
        .s_axis_c2h_tready_0      (xdma_c2h_tready),
        .s_axis_c2h_tkeep_0       (xdma_c2h_tkeep),
        .m_axis_h2c_tdata_0       (xdma_h2c_tdata),
        .m_axis_h2c_tlast_0       (xdma_h2c_tlast),
        .m_axis_h2c_tvalid_0      (xdma_h2c_tvalid),
        .m_axis_h2c_tready_0      (xdma_h2c_tready),
        .m_axis_h2c_tkeep_0       (xdma_h2c_tkeep),
        .cfg_mgmt_addr            (19'd0),
        .cfg_mgmt_write           (1'b0),
        .cfg_mgmt_write_data      (32'd0),
        .cfg_mgmt_byte_enable     (4'd0),
        .cfg_mgmt_read            (1'b0),
        .cfg_mgmt_read_data       (),
        .cfg_mgmt_read_write_done ()
    );

    // -------------------------------------------------------------------------
    // 4. Telemetry, Clock Meters & VIO (SYS_CLK domain)
    // -------------------------------------------------------------------------
    reg [15:0] cmac_bad_fcs_cnt = 16'd0;
    reg [31:0] rsfec_corr_cw_cnt = 32'd0, rsfec_uncorr_cw_cnt = 32'd0;
    always @(posedge txusrclk2) begin
        if (dp_reset) begin
            cmac_bad_fcs_cnt <= 16'd0; rsfec_corr_cw_cnt <= 32'd0; rsfec_uncorr_cw_cnt <= 32'd0;
        end else begin
            if (stat_rx_packet_bad_fcs && cmac_bad_fcs_cnt != 16'hFFFF) cmac_bad_fcs_cnt <= cmac_bad_fcs_cnt + 16'd1;
            if (stat_rx_rsfec_corrected_cw_inc)   rsfec_corr_cw_cnt   <= rsfec_corr_cw_cnt + 32'd1;
            if (stat_rx_rsfec_uncorrected_cw_inc) rsfec_uncorr_cw_cnt <= rsfec_uncorr_cw_cnt + 32'd1;
        end
    end

    wire [15:0] udp_err_sum = udp_err_tuser[15:0] + udp_err_proto[15:0] + udp_err_csum[15:0] +
                              udp_err_len[15:0] + udp_err_filter[15:0] + fifo_drop_ovf[15:0] + fifo_drop_err[15:0];

    wire [31:0] refclk_counts, txusr_counts, rxusr_counts, axiclk_counts;
    af_refclk_meter meter_refclk (.sample_clk(SYS_CLK), .measured_clk(gt_ref_clk_out), .sample(sample_window), .delta(refclk_counts));
    af_refclk_meter meter_txusr  (.sample_clk(SYS_CLK), .measured_clk(txusrclk2),      .sample(sample_window), .delta(txusr_counts));
    af_refclk_meter meter_rxusr  (.sample_clk(SYS_CLK), .measured_clk(rxusrclk2),      .sample(sample_window), .delta(rxusr_counts));
    af_refclk_meter meter_axiclk (.sample_clk(SYS_CLK), .measured_clk(axi_aclk),       .sample(sample_window), .delta(axiclk_counts));

    // CMAC domain snapshot CDC (14 x 32-bit)
    localparam integer SNAP_W = 14 * 32;
    reg snap_req_sys = 1'b0;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg snap_req_m1 = 1'b0, snap_req_tx = 1'b0;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg [1:0] qsfp_sb_m1 = 2'b11, qsfp_sb_tx = 2'b11;
    reg snap_ack_tx = 1'b0;
    (* DONT_TOUCH = "TRUE" *) reg [SNAP_W-1:0] snap_data_tx = {SNAP_W{1'b0}};
    always @(posedge txusrclk2) begin
        snap_req_m1 <= snap_req_sys; snap_req_tx <= snap_req_m1;
        qsfp_sb_m1  <= {qsfp_0_intl, qsfp_0_modprsl}; qsfp_sb_tx <= qsfp_sb_m1;
        if (snap_req_tx != snap_ack_tx) begin
            snap_ack_tx  <= snap_req_tx;
            snap_data_tx <= {
                br_drop_frames,                                         // [13]
                br_in_frames[31:0],                                     // [12]
                {seq_ooo[15:0], seq_gaps[15:0]},                        // [11]
                {arp_tx_rep[15:0], arp_rx_req[15:0]},                   // [10]
                rsfec_uncorr_cw_cnt,                                    // [9]
                rsfec_corr_cw_cnt,                                      // [8]
                {cmac_bad_fcs_cnt, udp_err_sum},                        // [7]
                {chk_seq_err[15:0], chk_pay_err[15:0]},                 // [6]
                {fifo_peak_words, fifo_fill_words},                     // [5]
                udp_tx_frames[31:0],                                    // [4]
                chk_rx_pkts[31:0],                                      // [3]
                gen_tx_pkts[31:0],                                      // [2]
                udp_rx_ok[31:0],                                        // [1]
                {stat_rx_rsfec_am_lock3, stat_rx_rsfec_am_lock2,
                 stat_rx_rsfec_am_lock1, stat_rx_rsfec_am_lock0,
                 6'd0, qsfp_sb_tx, stat_rx_block_lock}                  // [0]
            };
        end
    end

    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg snap_ack_m1 = 1'b0, snap_ack_sys = 1'b0;
    reg snap_ack_prev = 1'b0;
    reg [SNAP_W-1:0] snap_data_sys = {SNAP_W{1'b0}};
    always @(posedge SYS_CLK) begin
        snap_ack_m1 <= snap_ack_tx; snap_ack_sys <= snap_ack_m1; snap_ack_prev <= snap_ack_sys;
        if (snap_ack_sys != snap_ack_prev) snap_data_sys <= snap_data_tx;
        if (sample_window && (snap_req_sys == snap_ack_sys)) snap_req_sys <= ~snap_req_sys;
    end

    // 250 MHz (PCIe + Phonon) domain snapshot CDC (12 x 32-bit = 384-bit)
    localparam integer PCIE_SNAP_W = 12 * 32;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg pcie_snap_req_m1 = 1'b0, pcie_snap_req_axi = 1'b0;
    reg pcie_snap_ack_axi = 1'b0;
    (* DONT_TOUCH = "TRUE" *) reg [PCIE_SNAP_W-1:0] snap_pcie_axi = {PCIE_SNAP_W{1'b0}};
    always @(posedge axi_aclk) begin
        pcie_snap_req_m1  <= snap_req_sys;
        pcie_snap_req_axi <= pcie_snap_req_m1;
        if (pcie_snap_req_axi != pcie_snap_ack_axi) begin
            pcie_snap_ack_axi <= pcie_snap_req_axi;
            snap_pcie_axi     <= {
                (ring_snap_en_axi || npu_en_axi) ?
                    {ph_npu_inferences[15:0], ph_snaps_emitted[15:0]} :
                    {ph_epoch_switches[15:0], ph_raw_tee_drops[15:0]},  // [11] -> probe_in31
                {ph_overload[15:0], ph_ooo_pkts[15:0]},                 // [10] -> probe_in30
                {ph_dup_pkts[15:0], ph_seq_gaps[15:0]},                 // [9]  -> probe_in29
                ph_dropped,                                             // [8]  -> probe_in28 (full 32-bit)
                ph_in_pkts,                                             // [7]  -> probe_in27 (full 32-bit)
                {ph_cfg_writes[15:0], ph_bad_pkts[15:0]},               // [6]  -> probe_in26
                {ph_ev_glitch[15:0], ph_bursts[15:0]},                  // [5]  -> probe_in25
                {ph_ev_burst[15:0], ph_ev_single[15:0]},                // [4]  -> probe_in24
                ph_triggers,                                            // [3]  -> probe_in23
                ph_in_samples,                                          // [2]  -> probe_in22
                br_out_beats[31:0],                                     // [1]  -> probe_in21
                br_out_frames[31:0]                                     // [0]  -> probe_in20
            };
        end
    end
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg pcie_snap_ack_m1 = 1'b0, pcie_snap_ack_sys = 1'b0;
    reg pcie_snap_ack_prev = 1'b0;
    reg [PCIE_SNAP_W-1:0] snap_pcie_sys = {PCIE_SNAP_W{1'b0}};
    always @(posedge SYS_CLK) begin
        pcie_snap_ack_m1 <= pcie_snap_ack_axi; pcie_snap_ack_sys <= pcie_snap_ack_m1; pcie_snap_ack_prev <= pcie_snap_ack_sys;
        if (pcie_snap_ack_sys != pcie_snap_ack_prev) snap_pcie_sys <= snap_pcie_axi;
    end

    (* DONT_TOUCH = "TRUE" *) reg [15:0] live_tx = 16'd0;
    always @(posedge txusrclk2) begin
        live_tx <= {
            rsfec_en_sync, echo_mode_sync, gen_done, stat_rx_rsfec_hi_ser,
            stat_rx_rsfec_lane_alignment_status, stat_rx_aligned_err, stat_rx_misaligned,
            stat_rx_hi_ber, stat_rx_remote_fault, stat_rx_local_fault, stat_rx_status,
            stat_rx_aligned, usr_rx_reset, usr_tx_reset, kids_en_sync, arp_en_sync
        };
    end
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg [15:0] live_m1 = 16'd0, live_sys = 16'd0;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg [3:0]  pg_m1 = 4'd0, pg_sys = 4'd0;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg [6:0]  pcie_stat_m1 = 7'd0, pcie_stat_sys = 7'd0;
    always @(posedge SYS_CLK) begin
        live_m1 <= live_tx; live_sys <= live_m1;
        pg_m1   <= gt_powergoodout; pg_sys <= pg_m1;
        pcie_stat_m1 <= {msi_vector_width, msi_enable, pcie_sys_rst_n, axi_aresetn, user_lnk_up};
        pcie_stat_sys <= pcie_stat_m1;
    end

    wire [31:0] status_word = {
        pcie_stat_sys[3:0],
        live_sys[15:0],
        window_id[7:0],
        pg_sys
    };

    af_core100g_kids_vio vio_inst (
        .clk        (SYS_CLK),
        .probe_in0  (32'hAF00_0030),
        .probe_in1  (status_word),
        .probe_in2  (refclk_counts),
        .probe_in3  (txusr_counts),
        .probe_in4  (rxusr_counts),
        .probe_in5  (axiclk_counts),
        .probe_in6  (snap_data_sys[0*32  +: 32]),
        .probe_in7  (snap_data_sys[1*32  +: 32]),
        .probe_in8  (snap_data_sys[2*32  +: 32]),
        .probe_in9  (snap_data_sys[3*32  +: 32]),
        .probe_in10 (snap_data_sys[4*32  +: 32]),
        .probe_in11 (snap_data_sys[5*32  +: 32]),
        .probe_in12 (snap_data_sys[6*32  +: 32]),
        .probe_in13 (snap_data_sys[7*32  +: 32]),
        .probe_in14 (snap_data_sys[8*32  +: 32]),
        .probe_in15 (snap_data_sys[9*32  +: 32]),
        .probe_in16 (snap_data_sys[10*32 +: 32]),
        .probe_in17 (snap_data_sys[11*32 +: 32]),
        .probe_in18 (snap_data_sys[12*32 +: 32]),
        .probe_in19 (snap_data_sys[13*32 +: 32]),
        .probe_in20 (snap_pcie_sys[0*32  +: 32]),
        .probe_in21 (snap_pcie_sys[1*32  +: 32]),
        .probe_in22 (snap_pcie_sys[2*32  +: 32]),
        .probe_in23 (snap_pcie_sys[3*32  +: 32]),
        .probe_in24 (snap_pcie_sys[4*32  +: 32]),
        .probe_in25 (snap_pcie_sys[5*32  +: 32]),
        .probe_in26 (snap_pcie_sys[6*32  +: 32]),
        .probe_in27 (snap_pcie_sys[7*32  +: 32]),
        .probe_in28 (snap_pcie_sys[8*32  +: 32]),
        .probe_in29 (snap_pcie_sys[9*32  +: 32]),
        .probe_in30 (snap_pcie_sys[10*32 +: 32]),
        .probe_in31 (snap_pcie_sys[11*32 +: 32]),
        .probe_out0 (vio_cmd)
    );
endmodule
`default_nettype wire
