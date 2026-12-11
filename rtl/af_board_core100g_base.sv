`default_nettype none
// Core 1 + Core 2 Reusable 100GbE IPv4/UDP Base Top (AF000006)
// - FNIC-KU5P (xcku5p-ffvb676-1-i), QSFP0 Bank 227 (CMACE4_X0Y0, GT X0Y12~X0Y15, CLK0 K7/K6)
// - Real CMAC IP with INCLUDE_RS_FEC=1 (runtime toggleable RS-FEC ON/OFF via VIO)
// - Full-line-rate 322.266 MHz 512-bit IPv4/UDP RX + bounded 32KB atomic FIFO + TX framer
// - Supports:
//     * Core 2 hardware-timed continuous benchmarks (60s MTU 9000, 1s MTU 9000, 1s MTU 1500, 1s 64B)
//     * Core 1/2 external ConnectX-5 UDP echo/bypass mode (mode=1)
// - Does not touch Si5338 I2C or Flash; UNUSEDPIN=Pullnone preserves Si5338 RAM state.
module af_board_core100g_base #(
    parameter integer WINDOW_CYCLES = 10000000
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
    input  wire       qsfp_0_intl
);
    // QSFP0 optical/AOC sideband control (SFF-8661, FNIC-KU5P Bank 65 LVCMOS33):
    //   ModSelL = 1 (I2C idle), ResetL = 1 (out of reset), LPMode = 0 (high-power TX active)
    assign qsfp_0_modsell = 1'b1;
    assign qsfp_0_resetl  = 1'b1;
    assign qsfp_0_lpmode  = 1'b0;
    // -------------------------------------------------------------------------
    // VIO command register (SYS_CLK domain, power-on init 0x0000)
    //   [0]     sys_reset
    //   [1]     gt_reset_tx
    //   [2]     gt_reset_rx
    //   [3]     core_tx_reset
    //   [4]     core_rx_reset
    //   [7:5]   gt_loopback_mode (000=Normal/Ext, 001=NE-PCS, 010=NE-PMA)
    //   [8]     dp_reset (datapath + counter reset)
    //   [9]     gen_enable (start Core 2 generator)
    //   [10]    rsfec_enable (0=RS-FEC OFF, 1=RS-FEC ON)
    //   [11]    echo_mode (0=Gen/Chk bench, 1=RX-FIFO->TX UDP Echo for external NIC)
    //   [13:12] run_profile:
    //             00 = 60.0s MTU 9000 (8972B UDP payload, 19,335,937,500 cycles)
    //             01 =  1.0s MTU 9000 (8972B UDP payload,    322,265,625 cycles)
    //             10 =  1.0s MTU 1500 (1472B UDP payload,    322,265,625 cycles)
    //             11 =  1.0s 64B min  (  18B UDP payload,    322,265,625 cycles)
    //   [14]    rx_filter_disable (0=strict MAC/IP/port filter, 1=promiscuous UDP)
    //   [15]    reserved
    // -------------------------------------------------------------------------
    wire [15:0] vio_cmd;
    (* DONT_TOUCH = "TRUE" *) reg [15:0] vio_cmd_r = 16'd0;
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

    // -------------------------------------------------------------------------
    // 100 ms measurement window in SYS_CLK domain
    // -------------------------------------------------------------------------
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
    // CMAC signals
    // -------------------------------------------------------------------------
    wire         gt_ref_clk_out;
    wire         txusrclk2;
    wire         rxusrclk2;
    wire [3:0]   gt_powergoodout;
    wire         usr_tx_reset;
    wire         usr_rx_reset;

    wire [511:0] rx_axis_tdata;
    wire [63:0]  rx_axis_tkeep;
    wire         rx_axis_tvalid;
    wire         rx_axis_tlast;
    wire         rx_axis_tuser;

    wire [511:0] tx_axis_tdata;
    wire [63:0]  tx_axis_tkeep;
    wire         tx_axis_tvalid;
    wire         tx_axis_tlast;
    wire         tx_axis_tready;

    wire         stat_rx_aligned;
    wire         stat_rx_aligned_err;
    wire [2:0]   stat_rx_bad_code;
    wire [2:0]   stat_rx_bad_fcs;
    wire         stat_rx_packet_bad_fcs;
    wire [19:0]  stat_rx_block_lock;
    wire         stat_rx_hi_ber;
    wire         stat_rx_local_fault;
    wire         stat_rx_misaligned;
    wire         stat_rx_remote_fault;
    wire         stat_rx_status;
    wire         stat_rx_total_good_packets;
    wire         stat_tx_total_good_packets;

    // RS-FEC status
    wire         stat_rx_rsfec_am_lock0;
    wire         stat_rx_rsfec_am_lock1;
    wire         stat_rx_rsfec_am_lock2;
    wire         stat_rx_rsfec_am_lock3;
    wire         stat_rx_rsfec_hi_ser;
    wire         stat_rx_rsfec_lane_alignment_status;
    wire         stat_rx_rsfec_corrected_cw_inc;
    wire         stat_rx_rsfec_uncorrected_cw_inc;

    // Synchronize VIO control bits into txusrclk2 domain (2-FF ASYNC_REG)
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg [6:0] ctrl_m1 = 7'd0;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg [6:0] ctrl_sync = 7'd0;

    always @(posedge txusrclk2) begin
        ctrl_m1   <= {vio_filter_dis, vio_run_profile, vio_echo_mode, vio_rsfec_enable, vio_gen_enable, vio_dp_reset};
        ctrl_sync <= ctrl_m1;
    end

    wire       dp_rst_sync     = ctrl_sync[0];
    wire       gen_en_sync     = ctrl_sync[1];
    wire       rsfec_en_sync   = ctrl_sync[2];
    wire       echo_mode_sync  = ctrl_sync[3];
    wire [1:0] profile_sync    = ctrl_sync[5:4];
    wire       filter_dis_sync = ctrl_sync[6];

    // IEEE 802.3ba link-up handshake: send RFI until RX aligned, then enable TX.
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

        // Runtime-selectable RS-FEC (Clause 91)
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

    // -------------------------------------------------------------------------
    // Core 2 Reusable 100GbE IPv4/UDP Datapath (322.266 MHz txusrclk2 domain)
    // -------------------------------------------------------------------------
    localparam logic [47:0] FPGA_MAC  = 48'h02_AF_00_00_00_06;
    localparam logic [31:0] FPGA_IP   = 32'h0A_64_00_06; // 10.100.0.6
    localparam logic [15:0] FPGA_PORT = 16'd40001;
    localparam logic [47:0] HOST_MAC  = 48'h10_70_FD_1E_2A_BE; // ConnectX-5 ens9f0np0
    localparam logic [31:0] HOST_IP   = 32'h0A_64_00_01;       // 10.100.0.1
    localparam logic [15:0] HOST_PORT = 16'd40001;
    localparam logic [15:0] STREAM_ID = 16'hAF06;

    // Select run profile (payload size & hardware timed duration)
    reg [15:0] cfg_pay_bytes = 16'd8972;
    reg [47:0] cfg_max_cycles = 48'd19_335_937_500; // 60.0s @ 322.265625 MHz
    always @(*) begin
        case (profile_sync)
            2'b00: begin cfg_pay_bytes = 16'd8972; cfg_max_cycles = 48'd19_335_937_500; end // 60s MTU 9000
            2'b01: begin cfg_pay_bytes = 16'd8972; cfg_max_cycles = 48'd322_265_625;    end //  1s MTU 9000
            2'b10: begin cfg_pay_bytes = 16'd1472; cfg_max_cycles = 48'd322_265_625;    end //  1s MTU 1500
            2'b11: begin cfg_pay_bytes = 16'd18;   cfg_max_cycles = 48'd322_265_625;    end //  1s 64B min
        endcase
    end

    // Ingress: CMAC RX -> UDP RX -> Bounded 32KB Atomic FIFO
    wire [511:0] udp_rx_tdata;
    wire [63:0]  udp_rx_tkeep;
    wire         udp_rx_tlast, udp_rx_tvalid, udp_rx_tuser_err;
    wire [15:0]  udp_rx_pay_bytes;
    wire [63:0]  udp_rx_frames_total, udp_rx_ok;
    wire [31:0]  udp_err_tuser, udp_err_proto, udp_err_csum, udp_err_len, udp_err_filter;

    af_core100g_udp_rx u_udp_rx (
        .clk                  (txusrclk2),
        .rst                  (dp_reset),
        .cfg_filter_en        (!filter_dis_sync),
        .cfg_dst_mac          (FPGA_MAC),
        .cfg_dst_ip           (FPGA_IP),
        .cfg_dst_port         (FPGA_PORT),
        .cfg_max_mtu          (16'd9000),
        .s_axis_tdata         (rx_axis_tdata),
        .s_axis_tkeep         (rx_axis_tkeep),
        .s_axis_tlast         (rx_axis_tlast),
        .s_axis_tvalid        (rx_axis_tvalid),
        .s_axis_tuser         (rx_axis_tuser),
        .m_axis_tdata         (udp_rx_tdata),
        .m_axis_tkeep         (udp_rx_tkeep),
        .m_axis_tlast         (udp_rx_tlast),
        .m_axis_tvalid        (udp_rx_tvalid),
        .m_axis_tuser_err     (udp_rx_tuser_err),
        .m_meta_src_ip        (),
        .m_meta_src_port      (),
        .m_meta_dst_port      (),
        .m_meta_payload_bytes (udp_rx_pay_bytes),
        .stat_frames_total    (udp_rx_frames_total),
        .stat_udp_ok          (udp_rx_ok),
        .stat_err_tuser       (udp_err_tuser),
        .stat_err_proto       (udp_err_proto),
        .stat_err_ip_csum     (udp_err_csum),
        .stat_err_len         (udp_err_len),
        .stat_err_filter      (udp_err_filter)
    );

    wire [511:0] fifo_tdata;
    wire [63:0]  fifo_tkeep;
    wire         fifo_tlast, fifo_tvalid;
    wire [15:0]  fifo_pay_bytes;
    wire [15:0]  fifo_fill_words, fifo_peak_words;
    wire [31:0]  fifo_drop_ovf, fifo_drop_err;

    wire         chk_tready;
    wire         tx_in_tready;
    wire         fifo_tready = echo_mode_sync ? tx_in_tready : chk_tready;

    af_core100g_rx_fifo #(.ADDR_BITS(9)) u_rx_fifo (
        .clk                  (txusrclk2),
        .rst                  (dp_reset),
        .s_axis_tdata         (udp_rx_tdata),
        .s_axis_tkeep         (udp_rx_tkeep),
        .s_axis_tlast         (udp_rx_tlast),
        .s_axis_tvalid        (udp_rx_tvalid),
        .s_axis_tuser_err     (udp_rx_tuser_err),
        .s_meta_payload_bytes (udp_rx_pay_bytes),
        .m_axis_tdata         (fifo_tdata),
        .m_axis_tkeep         (fifo_tkeep),
        .m_axis_tlast         (fifo_tlast),
        .m_axis_tvalid        (fifo_tvalid),
        .m_meta_payload_bytes (fifo_pay_bytes),
        .m_axis_tready        (fifo_tready),
        .stat_fill_words      (fifo_fill_words),
        .stat_peak_words      (fifo_peak_words),
        .stat_drop_overflow   (fifo_drop_ovf),
        .stat_drop_err        (fifo_drop_err)
    );

    // Core 2 Generator & Checker
    wire [511:0] gen_tdata;
    wire [63:0]  gen_tkeep;
    wire         gen_tlast, gen_tvalid;
    wire [15:0]  gen_pay_bytes;
    wire [63:0]  gen_tx_pkts, gen_tx_bytes;
    wire [47:0]  gen_active_cycles;
    wire         gen_done;

    af_core100g_udp_gen u_udp_gen (
        .clk                   (txusrclk2),
        .rst                   (dp_reset),
        .enable                (gen_en_sync && link_up && !echo_mode_sync),
        .cfg_payload_bytes     (cfg_pay_bytes),
        .cfg_stream_id         (STREAM_ID),
        .cfg_max_frames        (64'd0),
        .cfg_max_cycles        (cfg_max_cycles),
        .m_axis_tdata          (gen_tdata),
        .m_axis_tkeep          (gen_tkeep),
        .m_axis_tlast          (gen_tlast),
        .m_axis_tvalid         (gen_tvalid),
        .m_payload_bytes       (gen_pay_bytes),
        .m_axis_tready         (!echo_mode_sync && tx_in_tready),
        .stat_tx_packets       (gen_tx_pkts),
        .stat_tx_payload_bytes (gen_tx_bytes),
        .stat_active_cycles    (gen_active_cycles),
        .stat_done             (gen_done)
    );

    wire [63:0] chk_rx_pkts, chk_rx_bytes;
    wire [31:0] chk_pay_err, chk_seq_err;

    af_core100g_udp_chk u_udp_chk (
        .clk                   (txusrclk2),
        .rst                   (dp_reset),
        .cfg_stream_id         (STREAM_ID),
        .s_axis_tdata          (fifo_tdata),
        .s_axis_tkeep          (fifo_tkeep),
        .s_axis_tlast          (fifo_tlast),
        .s_axis_tvalid         (!echo_mode_sync && fifo_tvalid),
        .s_meta_payload_bytes  (fifo_pay_bytes),
        .s_axis_tready         (chk_tready),
        .cfg_bp_div            (4'd0),
        .stat_rx_packets       (chk_rx_pkts),
        .stat_rx_payload_bytes (chk_rx_bytes),
        .stat_payload_err      (chk_pay_err),
        .stat_seq_err          (chk_seq_err),
        .stat_last_seq         ()
    );

    // Egress Mux: Generator (bench mode) or RX-FIFO (echo mode) -> UDP TX -> CMAC TX
    wire [511:0] tx_in_tdata     = echo_mode_sync ? fifo_tdata     : gen_tdata;
    wire [63:0]  tx_in_tkeep     = echo_mode_sync ? fifo_tkeep     : gen_tkeep;
    wire         tx_in_tlast     = echo_mode_sync ? fifo_tlast     : gen_tlast;
    wire         tx_in_tvalid    = echo_mode_sync ? fifo_tvalid    : gen_tvalid;
    wire [15:0]  tx_in_pay_bytes = echo_mode_sync ? fifo_pay_bytes : gen_pay_bytes;

    // 2-entry full-throughput AXI-Stream skid buffer between u_udp_tx and CMAC TX.
    // Breaks the CMACE4 tx_axis_tready combinational path into u_udp_tx / u_rx_fifo.
    wire [511:0] utx_tdata;
    wire [63:0]  utx_tkeep;
    wire         utx_tlast, utx_tvalid;
    reg          utx_tready_q = 1'b0;

    af_core100g_udp_tx u_udp_tx (
        .clk             (txusrclk2),
        .rst             (dp_reset),
        .cfg_dst_mac     (echo_mode_sync ? HOST_MAC  : FPGA_MAC),
        .cfg_src_mac     (FPGA_MAC),
        .cfg_src_ip      (FPGA_IP),
        .cfg_dst_ip      (echo_mode_sync ? HOST_IP   : FPGA_IP),
        .cfg_src_port    (FPGA_PORT),
        .cfg_dst_port    (echo_mode_sync ? HOST_PORT : FPGA_PORT),
        .s_axis_tdata    (tx_in_tdata),
        .s_axis_tkeep    (tx_in_tkeep),
        .s_axis_tlast    (tx_in_tlast),
        .s_axis_tvalid   (tx_in_tvalid),
        .s_payload_bytes (tx_in_pay_bytes),
        .s_axis_tready   (tx_in_tready),
        .m_axis_tdata    (utx_tdata),
        .m_axis_tkeep    (utx_tkeep),
        .m_axis_tlast    (utx_tlast),
        .m_axis_tvalid   (utx_tvalid),
        .m_axis_tready   (utx_tready_q),
        .stat_tx_frames  ()
    );

    reg [511:0] skid_main_tdata = 512'd0;
    reg [63:0]  skid_main_tkeep = 64'd0;
    reg         skid_main_tlast = 1'b0;
    reg         skid_main_valid = 1'b0;

    reg [511:0] skid_buf_tdata  = 512'd0;
    reg [63:0]  skid_buf_tkeep  = 64'd0;
    reg         skid_buf_tlast  = 1'b0;
    reg         skid_buf_valid  = 1'b0;

    always @(posedge txusrclk2) begin
        if (dp_reset) begin
            skid_main_valid <= 1'b0;
            skid_buf_valid  <= 1'b0;
            utx_tready_q    <= 1'b0;
        end else begin
            if (!skid_main_valid || tx_axis_tready) begin
                if (skid_buf_valid) begin
                    skid_main_tdata <= skid_buf_tdata;
                    skid_main_tkeep <= skid_buf_tkeep;
                    skid_main_tlast <= skid_buf_tlast;
                    skid_main_valid <= 1'b1;
                    skid_buf_valid  <= 1'b0;
                end else if (utx_tvalid && utx_tready_q) begin
                    skid_main_tdata <= utx_tdata;
                    skid_main_tkeep <= utx_tkeep;
                    skid_main_tlast <= utx_tlast;
                    skid_main_valid <= 1'b1;
                end else begin
                    skid_main_valid <= 1'b0;
                end
            end else if (utx_tvalid && utx_tready_q) begin
                skid_buf_tdata <= utx_tdata;
                skid_buf_tkeep <= utx_tkeep;
                skid_buf_tlast <= utx_tlast;
                skid_buf_valid <= 1'b1;
            end
            utx_tready_q <= (!skid_main_valid || tx_axis_tready) || (!skid_buf_valid && !(utx_tvalid && utx_tready_q));
        end
    end

    assign tx_axis_tdata  = skid_main_tdata;
    assign tx_axis_tkeep  = skid_main_tkeep;
    assign tx_axis_tlast  = skid_main_tlast;
    assign tx_axis_tvalid = skid_main_valid;

    // CMAC & RS-FEC error/codeword counters in txusrclk2 domain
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

    // -------------------------------------------------------------------------
    // Clock frequency meters (100 ms windows in SYS_CLK domain)
    // -------------------------------------------------------------------------
    wire [31:0] refclk_counts;
    wire [31:0] txusr_counts;
    wire [31:0] rxusr_counts;

    af_refclk_meter meter_refclk (
        .sample_clk(SYS_CLK), .measured_clk(gt_ref_clk_out),
        .sample(sample_window), .delta(refclk_counts)
    );
    af_refclk_meter meter_txusr (
        .sample_clk(SYS_CLK), .measured_clk(txusrclk2),
        .sample(sample_window), .delta(txusr_counts)
    );
    af_refclk_meter meter_rxusr (
        .sample_clk(SYS_CLK), .measured_clk(rxusrclk2),
        .sample(sample_window), .delta(rxusr_counts)
    );

    // -------------------------------------------------------------------------
    // Atomic toggle-handshake snapshot CDC (txusrclk2 -> SYS_CLK)
    // 15 x 32-bit = 480 bits captured coherently on every 100 ms window
    // -------------------------------------------------------------------------
    localparam integer SNAP_W = 15 * 32;

    reg snap_req_sys = 1'b0;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg snap_req_m1 = 1'b0, snap_req_tx = 1'b0;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg [1:0] qsfp_sb_m1 = 2'b11, qsfp_sb_tx = 2'b11;
    reg snap_ack_tx = 1'b0;
    (* DONT_TOUCH = "TRUE" *) reg [SNAP_W-1:0] snap_data_tx = {SNAP_W{1'b0}};

    always @(posedge txusrclk2) begin
        snap_req_m1 <= snap_req_sys;
        snap_req_tx <= snap_req_m1;
        qsfp_sb_m1  <= {qsfp_0_intl, qsfp_0_modprsl};
        qsfp_sb_tx  <= qsfp_sb_m1;
        if (snap_req_tx != snap_ack_tx) begin
            snap_ack_tx  <= snap_req_tx;
            snap_data_tx <= {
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
                chk_rx_pkts[63:32],                                     // [4]
                chk_rx_pkts[31:0],                                      // [3]
                gen_tx_pkts[63:32],                                     // [2]
                gen_tx_pkts[31:0],                                      // [1]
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

    // Live single-bit status signals synchronized into SYS_CLK
    (* DONT_TOUCH = "TRUE" *) reg [15:0] live_tx = 16'd0;
    always @(posedge txusrclk2) begin
        live_tx <= {
            rsfec_en_sync,
            echo_mode_sync,
            gen_done,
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
            2'b00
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
        live_sys[15:2],         // [29:16] rsfec_en, echo_mode, gen_done, rsfec_hiser, rsfec_align, aerr, mis, hber, rf, lf, rx_stat, aligned, usr_rx_rst, usr_tx_rst
        snap_ack_sys,           // [15]
        window_id[10:0],        // [14:4]
        pg_sys                  // [3:0]
    };

    // -------------------------------------------------------------------------
    // VIO IP in SYS_CLK domain (20 x 32-bit inputs, 1 x 16-bit output)
    // -------------------------------------------------------------------------
    af_core100g_base_vio vio_inst (
        .clk        (SYS_CLK),
        .probe_in0  (32'hAF00_0007),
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
        .probe_out0 (vio_cmd)
    );
endmodule
`default_nettype wire
