`default_nettype none
// Stage R1 T510 (xczu47dr-ffve1156-2-i) Single-Port 100GbE + ICD v1.2 Array TOD Generator (AF510001)
// - MicroPhase AntSDR T510, QSFP0 Bank 128 (CMACE4_X0Y0, GT X0Y4~X0Y7, B128_CLK M28/M29 @ 156.25 MHz)
// - PL SYS_CLK = 50 MHz (E10, LVCMOS33) -> WINDOW_CYCLES = 5,000,000 (100 ms)
// - Modes via VIO vio_cmd[23:0] (init 0x018C00 -> arp_en=1, dyn_peer=1, echo_mode=1, rsfec_en=1):
//     [21]=1: ICD v1.2 Array TOD hardware stream (8 RF ch x 1,000 resonators x int32 I/Q = 8,032 B @ 10 kHz = 5.17 Gbps)
//     [21]=0, [11]=1: Dynamic UDP Echo (ARP + echo to Ubuntu 81 enp23s0f1np1)
//     [21]=0, [11]=0: Core 2 Hardware-Timed Bench
// - Volatile SRAM only; UNUSEDPIN=Pullnone.
module t510_board_core100g_r1 #(
    parameter integer WINDOW_CYCLES = 5000000
) (
    input  wire       SYS_CLK,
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
    output wire [3:0] led
);
    assign qsfp_0_modsell = 1'b1;
    assign qsfp_0_resetl  = 1'b1;
    assign qsfp_0_lpmode  = 1'b0;

    wire [23:0] vio_cmd;
    (* DONT_TOUCH = "TRUE" *) reg [23:0] vio_cmd_r = 24'h01_8C00;
    always @(posedge SYS_CLK) vio_cmd_r <= vio_cmd;

    wire        vio_sys_reset     = vio_cmd_r[0];
    wire        vio_gt_reset_tx   = vio_cmd_r[1];
    wire        vio_gt_reset_rx   = vio_cmd_r[2];
    wire        vio_core_tx_reset = vio_cmd_r[3];
    wire        vio_core_rx_reset = vio_cmd_r[4];
    wire [2:0]  vio_loopback_mode = vio_cmd_r[7:5];
    wire        vio_dp_reset      = vio_cmd_r[8];
    wire        vio_gen_enable    = vio_cmd_r[9];
    wire        vio_rsfec_enable  = vio_cmd_r[10];
    wire        vio_echo_mode     = vio_cmd_r[11];
    wire [1:0]  vio_run_profile   = vio_cmd_r[13:12];
    wire        vio_filter_dis    = vio_cmd_r[14];
    wire        vio_arp_en        = vio_cmd_r[15];
    wire        vio_dyn_peer      = vio_cmd_r[16];
    wire [3:0]  vio_epoch         = vio_cmd_r[20:17];
    wire        vio_icd_v12_en    = vio_cmd_r[21];

    // 100 ms measurement window in 50 MHz SYS_CLK domain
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

    // CMAC signals
    wire         gt_ref_clk_out;
    wire         txusrclk2;
    wire         rxusrclk2;
    wire [3:0]   gt_powergoodout;
    wire         usr_tx_reset;
    wire         usr_rx_reset;

    wire [511:0] rx_axis_tdata, tx_axis_tdata;
    wire [63:0]  rx_axis_tkeep, tx_axis_tkeep;
    wire         rx_axis_tvalid, rx_axis_tlast, rx_axis_tuser;
    wire         tx_axis_tvalid, tx_axis_tlast, tx_axis_tready;

    wire         stat_rx_aligned, stat_rx_aligned_err;
    wire [2:0]   stat_rx_bad_code, stat_rx_bad_fcs;
    wire         stat_rx_packet_bad_fcs;
    wire [19:0]  stat_rx_block_lock;
    wire         stat_rx_hi_ber, stat_rx_local_fault, stat_rx_misaligned;
    wire         stat_rx_remote_fault, stat_rx_status;
    wire         stat_rx_total_good_packets, stat_tx_total_good_packets;

    wire         stat_rx_rsfec_am_lock0, stat_rx_rsfec_am_lock1;
    wire         stat_rx_rsfec_am_lock2, stat_rx_rsfec_am_lock3;
    wire         stat_rx_rsfec_hi_ser, stat_rx_rsfec_lane_alignment_status;
    wire         stat_rx_rsfec_corrected_cw_inc, stat_rx_rsfec_uncorrected_cw_inc;

    // Synchronize VIO control bits into txusrclk2 domain
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg [13:0] ctrl_m1   = 14'h018C;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg [13:0] ctrl_sync = 14'h018C;
    always @(posedge txusrclk2) begin
        ctrl_m1   <= {vio_icd_v12_en, vio_epoch, vio_dyn_peer, vio_arp_en, vio_filter_dis,
                      vio_run_profile, vio_echo_mode, vio_rsfec_enable, vio_gen_enable, vio_dp_reset};
        ctrl_sync <= ctrl_m1;
    end

    wire       dp_rst_sync     = ctrl_sync[0];
    wire       gen_en_sync     = ctrl_sync[1];
    wire       rsfec_en_sync   = ctrl_sync[2];
    wire       echo_mode_sync  = ctrl_sync[3];
    wire [1:0] profile_sync    = ctrl_sync[5:4];
    wire       filter_dis_sync = ctrl_sync[6];
    wire       arp_en_sync     = ctrl_sync[7];
    wire       dyn_peer_sync   = ctrl_sync[8];
    wire [3:0] epoch_sync      = ctrl_sync[12:9];
    wire       icd_v12_en_sync = ctrl_sync[13];

    wire link_up        = stat_rx_aligned && stat_rx_status;
    wire ctl_tx_send_rfi  = !stat_rx_aligned;
    wire ctl_tx_enable    = stat_rx_aligned;
    (* max_fanout = 32 *) reg dp_reset = 1'b1;
    always @(posedge txusrclk2) dp_reset <= usr_tx_reset || usr_rx_reset || dp_rst_sync;

    t510_cmac_rsfec cmac (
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
        .core_drp_reset                         (vio_sys_reset),
        .drp_clk                                (SYS_CLK),
        .drp_addr                               (10'd0),
        .drp_di                                 (16'd0),
        .drp_en                                 (1'b0),
        .drp_we                                 (1'b0)
    );

    // T510 Board 0 direct-attach debug network (Ubuntu 81 enp23s0f1np1 = 10.100.1.1, MAC 10:70:fd:1e:2a:bf)
    localparam logic [47:0] FPGA_MAC  = 48'h02_AF_51_00_00_11;
    localparam logic [31:0] FPGA_IP   = 32'h0A_64_01_0B; // 10.100.1.11
    localparam logic [15:0] FPGA_PORT = 16'd40001;
    localparam logic [47:0] HOST_MAC  = 48'h10_70_FD_1E_2A_BF;
    localparam logic [31:0] HOST_IP   = 32'h0A_64_01_01; // 10.100.1.1
    localparam logic [15:0] HOST_PORT = 16'd40001;
    localparam logic [15:0] STREAM_ID = 16'h0000;

    reg [15:0] cfg_pay_bytes = 16'd8972;
    reg [47:0] cfg_max_cycles = 48'd322_265_625;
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

    // Bench generator & checker
    wire [511:0] gen_tdata;
    wire [63:0]  gen_tkeep;
    wire         gen_tlast, gen_tvalid;
    wire [15:0]  gen_pay_bytes;
    wire [63:0]  gen_tx_pkts, gen_tx_bytes;
    wire [47:0]  gen_active_cycles;
    wire         gen_done;
    wire         chk_tready;
    wire [63:0]  chk_rx_pkts, chk_rx_bytes;
    wire [31:0]  chk_pay_err, chk_seq_err;

    // ICD v1.2 Array TOD generator
    wire [511:0] icd_tdata;
    wire [63:0]  icd_tkeep;
    wire         icd_tlast, icd_tvalid;
    wire [15:0]  icd_pay_bytes;
    wire [63:0]  icd_tx_pkts;

    t510_icd_v12_gen #(
        .STREAM_ID      (STREAM_ID),
        .PKT_PERIOD_CYC (4028)
    ) u_icd_gen (
        .clk             (txusrclk2),
        .rst             (dp_reset),
        .enable          (icd_v12_en_sync && link_up),
        .cfg_epoch       ({12'd0, epoch_sync}),
        .m_axis_tdata    (icd_tdata),
        .m_axis_tkeep    (icd_tkeep),
        .m_axis_tlast    (icd_tlast),
        .m_axis_tvalid   (icd_tvalid),
        .m_payload_bytes (icd_pay_bytes),
        .m_axis_tready   (icd_v12_en_sync && app_tx_tready),
        .stat_tx_packets (icd_tx_pkts)
    );

    assign app_rx_tready = icd_v12_en_sync ? 1'b1 : (echo_mode_sync ? app_tx_tready : chk_tready);

    assign app_tx_tdata  = icd_v12_en_sync ? icd_tdata     : (echo_mode_sync ? app_rx_tdata         : gen_tdata);
    assign app_tx_tkeep  = icd_v12_en_sync ? icd_tkeep     : (echo_mode_sync ? app_rx_tkeep         : gen_tkeep);
    assign app_tx_tlast  = icd_v12_en_sync ? icd_tlast     : (echo_mode_sync ? app_rx_tlast         : gen_tlast);
    assign app_tx_tvalid = icd_v12_en_sync ? icd_tvalid    : (echo_mode_sync ? app_rx_tvalid        : gen_tvalid);
    wire [15:0] app_tx_pay_bytes = icd_v12_en_sync ? icd_pay_bytes : (echo_mode_sync ? app_rx_payload_bytes : gen_pay_bytes);

    af_core100g_shell #(.FIFO_ADDR_BITS(9), .STREAM_SLOTS(16)) u_shell (
        .clk                  (txusrclk2),
        .rst                  (dp_reset),
        .cfg_filter_en        (!filter_dis_sync),
        .cfg_arp_en           (arp_en_sync),
        .cfg_dyn_dst_en       (!icd_v12_en_sync && echo_mode_sync && dyn_peer_sync),
        .cfg_local_mac        (FPGA_MAC),
        .cfg_local_ip         (FPGA_IP),
        .cfg_local_port       (FPGA_PORT),
        .cfg_static_dst_mac   ((icd_v12_en_sync || echo_mode_sync) ? HOST_MAC  : FPGA_MAC),
        .cfg_static_dst_ip    ((icd_v12_en_sync || echo_mode_sync) ? HOST_IP   : FPGA_IP),
        .cfg_static_dst_port  ((icd_v12_en_sync || echo_mode_sync) ? HOST_PORT : FPGA_PORT),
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
        .app_tx_tdata         (app_tx_tdata),
        .app_tx_tkeep         (app_tx_tkeep),
        .app_tx_tlast         (app_tx_tlast),
        .app_tx_tvalid        (app_tx_tvalid),
        .app_tx_tready        (app_tx_tready),
        .app_tx_payload_bytes (app_tx_pay_bytes),
        .app_tx_dst_mac       (app_rx_peer_mac),
        .app_tx_dst_ip        (app_rx_peer_ip),
        .app_tx_dst_port      (app_rx_peer_port),
        .app_tx_dst_ip_sum17  (app_rx_peer_ip_sum17),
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
        .enable                (!icd_v12_en_sync && gen_en_sync && link_up && !echo_mode_sync),
        .cfg_payload_bytes     (cfg_pay_bytes),
        .cfg_stream_id         (16'hAF51),
        .cfg_max_frames        (64'd0),
        .cfg_max_cycles        (cfg_max_cycles),
        .m_axis_tdata          (gen_tdata),
        .m_axis_tkeep          (gen_tkeep),
        .m_axis_tlast          (gen_tlast),
        .m_axis_tvalid         (gen_tvalid),
        .m_payload_bytes       (gen_pay_bytes),
        .m_axis_tready         (!icd_v12_en_sync && !echo_mode_sync && app_tx_tready),
        .stat_tx_packets       (gen_tx_pkts),
        .stat_tx_payload_bytes (gen_tx_bytes),
        .stat_active_cycles    (gen_active_cycles),
        .stat_done             (gen_done)
    );

    af_core100g_udp_chk u_udp_chk (
        .clk                   (txusrclk2),
        .rst                   (dp_reset),
        .cfg_stream_id         (16'hAF51),
        .s_axis_tdata          (app_rx_tdata),
        .s_axis_tkeep          (app_rx_tkeep),
        .s_axis_tlast          (app_rx_tlast),
        .s_axis_tvalid         (!icd_v12_en_sync && !echo_mode_sync && app_rx_tvalid),
        .s_meta_payload_bytes  (app_rx_payload_bytes),
        .s_axis_tready         (chk_tready),
        .cfg_bp_div            (4'd0),
        .stat_rx_packets       (chk_rx_pkts),
        .stat_rx_payload_bytes (chk_rx_bytes),
        .stat_payload_err      (chk_pay_err),
        .stat_seq_err          (chk_seq_err),
        .stat_last_seq         ()
    );

    reg [15:0] cmac_bad_fcs_cnt = 16'd0;
    reg [31:0] rsfec_corr_cw_cnt = 32'd0;
    reg [31:0] rsfec_uncorr_cw_cnt = 32'd0;
    always @(posedge txusrclk2) begin
        if (dp_reset) begin
            cmac_bad_fcs_cnt    <= 16'd0;
            rsfec_corr_cw_cnt   <= 32'd0;
            rsfec_uncorr_cw_cnt <= 32'd0;
        end else begin
            if (stat_rx_packet_bad_fcs && cmac_bad_fcs_cnt != 16'hFFFF)
                cmac_bad_fcs_cnt <= cmac_bad_fcs_cnt + 16'd1;
            if (stat_rx_rsfec_corrected_cw_inc)
                rsfec_corr_cw_cnt <= rsfec_corr_cw_cnt + 32'd1;
            if (stat_rx_rsfec_uncorrected_cw_inc)
                rsfec_uncorr_cw_cnt <= rsfec_uncorr_cw_cnt + 32'd1;
        end
    end

    wire [15:0] udp_err_sum = udp_err_tuser[15:0] + udp_err_proto[15:0] + udp_err_csum[15:0] +
                              udp_err_len[15:0] + udp_err_filter[15:0] +
                              fifo_drop_ovf[15:0] + fifo_drop_err[15:0];

    wire [31:0] refclk_counts, txusr_counts, rxusr_counts;
    af_refclk_meter meter_refclk (.sample_clk(SYS_CLK), .measured_clk(gt_ref_clk_out), .sample(sample_window), .delta(refclk_counts));
    af_refclk_meter meter_txusr  (.sample_clk(SYS_CLK), .measured_clk(txusrclk2),      .sample(sample_window), .delta(txusr_counts));
    af_refclk_meter meter_rxusr  (.sample_clk(SYS_CLK), .measured_clk(rxusrclk2),      .sample(sample_window), .delta(rxusr_counts));

    localparam integer SNAP_W = 17 * 32;
    reg snap_req_sys = 1'b0;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg snap_req_m1 = 1'b0, snap_req_tx = 1'b0;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg [1:0] qsfp_sb_m1 = 2'b11, qsfp_sb_tx = 2'b11;
    reg snap_ack_tx = 1'b0;
    (* DONT_TOUCH = "TRUE" *) reg [SNAP_W-1:0] snap_data_tx = {SNAP_W{1'b0}};

    wire [63:0] active_tx_pkts = icd_v12_en_sync ? icd_tx_pkts : (echo_mode_sync ? udp_tx_frames : gen_tx_pkts);
    wire [63:0] active_rx_pkts = echo_mode_sync ? udp_rx_ok : chk_rx_pkts;

    always @(posedge txusrclk2) begin
        snap_req_m1 <= snap_req_sys;
        snap_req_tx <= snap_req_m1;
        qsfp_sb_m1  <= {qsfp_0_intl, qsfp_0_modprsl};
        qsfp_sb_tx  <= qsfp_sb_m1;
        if (snap_req_tx != snap_ack_tx) begin
            snap_ack_tx  <= snap_req_tx;
            snap_data_tx <= {
                {seq_ooo[15:0], seq_gaps[15:0]},                        // [16]
                {arp_tx_rep[15:0], arp_rx_req[15:0]},                   // [15]
                rsfec_uncorr_cw_cnt,                                    // [14]
                rsfec_corr_cw_cnt,                                      // [13]
                {cmac_bad_fcs_cnt, udp_err_sum},                        // [12]
                chk_seq_err,                                            // [11]
                chk_pay_err,                                            // [10]
                {fifo_peak_words, fifo_fill_words},                     // [9]
                {16'd0, gen_active_cycles[47:32]},                      // [8]
                gen_active_cycles[31:0],                                // [7]
                chk_rx_bytes[63:32],                                    // [6]
                chk_rx_bytes[31:0],                                     // [5]
                active_rx_pkts[63:32],                                  // [4]
                active_rx_pkts[31:0],                                   // [3]
                active_tx_pkts[63:32],                                  // [2]
                active_tx_pkts[31:0],                                   // [1]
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
        snap_ack_m1   <= snap_ack_tx;
        snap_ack_sys  <= snap_ack_m1;
        snap_ack_prev <= snap_ack_sys;
        if (snap_ack_sys != snap_ack_prev) begin
            snap_data_sys <= snap_data_tx;
        end
        if (sample_window && (snap_req_sys == snap_ack_sys)) begin
            snap_req_sys <= ~snap_req_sys;
        end
    end

    (* DONT_TOUCH = "TRUE" *) reg [15:0] live_tx = 16'd0;
    always @(posedge txusrclk2) begin
        live_tx <= {
            rsfec_en_sync,
            echo_mode_sync,
            icd_v12_en_sync,
            stat_rx_rsfec_hi_ser,
            stat_rx_rsfec_lane_alignment_status,
            stat_rx_aligned_err,
            stat_rx_misaligned,
            stat_rx_hi_ber,
            stat_rx_remote_fault,
            stat_rx_local_fault,
            stat_rx_status,
            stat_rx_aligned,
            usr_rx_reset,
            usr_tx_reset,
            dyn_peer_sync,
            arp_en_sync
        };
    end

    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg [15:0] live_m1 = 16'd0, live_sys = 16'd0;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg [3:0]  pg_m1 = 4'd0, pg_sys = 4'd0;
    always @(posedge SYS_CLK) begin
        live_m1  <= live_tx;
        live_sys <= live_m1;
        pg_m1    <= gt_powergoodout;
        pg_sys   <= pg_m1;
    end

    wire [31:0] status_word = {
        vio_cmd_r[13:12],       // [31:30] profile
        live_sys[15:2],         // [29:16]
        snap_ack_sys,           // [15]
        window_id[10:0],        // [14:4]
        pg_sys                  // [3:0]
    };

    // Board status LEDs
    assign led[0] = live_sys[4];        // stat_rx_aligned
    assign led[1] = live_sys[5];        // stat_rx_status
    assign led[2] = window_id[2];       // ~1.25 Hz heartbeat
    assign led[3] = live_sys[13];       // icd_v12_en_sync

    t510_core100g_r1_vio vio_inst (
        .clk        (SYS_CLK),
        .probe_in0  (32'hAF51_0001),
        .probe_in1  (status_word),
        .probe_in2  (refclk_counts),
        .probe_in3  (txusr_counts),
        .probe_in4  (rxusr_counts),
        .probe_in5  (snap_data_sys[0*32  +: 32]),
        .probe_in6  (snap_data_sys[1*32  +: 32]),
        .probe_in7  (snap_data_sys[2*32  +: 32]),
        .probe_in8  (snap_data_sys[3*32  +: 32]),
        .probe_in9  (snap_data_sys[4*32  +: 32]),
        .probe_in10 (snap_data_sys[5*32  +: 32]),
        .probe_in11 (snap_data_sys[6*32  +: 32]),
        .probe_in12 (snap_data_sys[7*32  +: 32]),
        .probe_in13 (snap_data_sys[8*32  +: 32]),
        .probe_in14 (snap_data_sys[9*32  +: 32]),
        .probe_in15 (snap_data_sys[10*32 +: 32]),
        .probe_in16 (snap_data_sys[11*32 +: 32]),
        .probe_in17 (snap_data_sys[12*32 +: 32]),
        .probe_in18 (snap_data_sys[13*32 +: 32]),
        .probe_in19 (snap_data_sys[14*32 +: 32]),
        .probe_in20 (snap_data_sys[15*32 +: 32]),
        .probe_in21 (snap_data_sys[16*32 +: 32]),
        .probe_out0 (vio_cmd)
    );
endmodule
`default_nettype wire
