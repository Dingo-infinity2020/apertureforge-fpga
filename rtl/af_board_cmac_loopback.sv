`default_nettype none
// Board-level QSFP0 GT/CMAC PLL lock, reset, and internal loopback verification (AF000005).
// Uses SYS_CLK (AB21, 100 MHz) for init_clk/DRP/VIO and K7/K6 (161.1328125 MHz) for Bank 227 GT refclk.
// Does not touch Si5338 I2C or external board control pins; UNUSEDPIN=Pullnone preserves Si5338 RAM state.
module af_board_cmac_loopback #(
    parameter integer WINDOW_CYCLES = 10000000,
    parameter integer FRAME_BYTES   = 9014,
    parameter logic [31:0] FRAMES   = 4096
) (
    input  wire       SYS_CLK,
    input  wire       gt_ref_clk_p,
    input  wire       gt_ref_clk_n,
    input  wire [3:0] gt_rxp_in,
    input  wire [3:0] gt_rxn_in,
    output wire [3:0] gt_txp_out,
    output wire [3:0] gt_txn_out
);
    // -------------------------------------------------------------------------
    // VIO command register (SYS_CLK domain, power-on init 0x0000)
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
    wire        vio_test_reset    = vio_cmd_r[8];
    wire        vio_test_enable   = vio_cmd_r[9];
    wire        vio_force_tx_rfi  = vio_cmd_r[10];
    wire        vio_force_tx_idle = vio_cmd_r[11];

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
    // Real CMAC IP (CMACE4_X0Y0, GT X0Y12~X0Y15, 161.1328125 MHz, AXIS, no RS-FEC)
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

    // Synchronize VIO test/control bits into txusrclk2 domain
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg test_rst_m1 = 1'b1, test_rst_sync = 1'b1;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg test_en_m1  = 1'b0, test_en_sync  = 1'b0;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg tx_rfi_m1   = 1'b0, tx_rfi_sync   = 1'b0;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg tx_idle_m1  = 1'b0, tx_idle_sync  = 1'b0;

    always @(posedge txusrclk2) begin
        test_rst_m1   <= vio_test_reset;
        test_rst_sync <= test_rst_m1;
        test_en_m1    <= vio_test_enable;
        test_en_sync  <= test_en_m1;
        tx_rfi_m1     <= vio_force_tx_rfi;
        tx_rfi_sync   <= tx_rfi_m1;
        tx_idle_m1    <= vio_force_tx_idle;
        tx_idle_sync  <= tx_idle_m1;
    end

    // IEEE 802.3ba link-up handshake: send RFI until RX aligned, then enable TX.
    wire link_up        = stat_rx_aligned && stat_rx_status;
    wire ctl_tx_send_rfi  = (!stat_rx_aligned) || tx_rfi_sync;
    wire ctl_tx_send_idle = stat_rx_aligned && tx_idle_sync && !tx_rfi_sync;
    wire ctl_tx_enable    = stat_rx_aligned && !tx_rfi_sync && !tx_idle_sync;
    wire stream_reset     = usr_tx_reset || usr_rx_reset || test_rst_sync;
    wire stream_enable    = test_en_sync && link_up && ctl_tx_enable;

    af_cmac cmac (
        .gt_rxp_in                (gt_rxp_in),
        .gt_rxn_in                (gt_rxn_in),
        .gt_txp_out               (gt_txp_out),
        .gt_txn_out               (gt_txn_out),
        .gt_txusrclk2             (txusrclk2),
        .gt_rxusrclk2             (rxusrclk2),
        .gt_ref_clk_out           (gt_ref_clk_out),
        .gt_powergoodout          (gt_powergoodout),
        .gt_loopback_in           ({4{vio_loopback_mode}}),
        .gtwiz_reset_tx_datapath  (vio_gt_reset_tx),
        .gtwiz_reset_rx_datapath  (vio_gt_reset_rx),
        .sys_reset                (vio_sys_reset),
        .gt_ref_clk_p             (gt_ref_clk_p),
        .gt_ref_clk_n             (gt_ref_clk_n),
        .init_clk                 (SYS_CLK),

        .rx_clk                   (txusrclk2),
        .core_rx_reset            (vio_core_rx_reset),
        .core_tx_reset            (vio_core_tx_reset),
        .usr_rx_reset             (usr_rx_reset),
        .usr_tx_reset             (usr_tx_reset),

        .rx_axis_tvalid           (rx_axis_tvalid),
        .rx_axis_tdata            (rx_axis_tdata),
        .rx_axis_tkeep            (rx_axis_tkeep),
        .rx_axis_tlast            (rx_axis_tlast),
        .rx_axis_tuser            (rx_axis_tuser),

        .tx_axis_tready           (tx_axis_tready),
        .tx_axis_tvalid           (tx_axis_tvalid),
        .tx_axis_tdata            (tx_axis_tdata),
        .tx_axis_tkeep            (tx_axis_tkeep),
        .tx_axis_tlast            (tx_axis_tlast),
        .tx_axis_tuser            (1'b0),
        .tx_preamblein            (56'd0),

        .stat_rx_aligned          (stat_rx_aligned),
        .stat_rx_aligned_err      (stat_rx_aligned_err),
        .stat_rx_bad_code         (stat_rx_bad_code),
        .stat_rx_bad_fcs          (stat_rx_bad_fcs),
        .stat_rx_packet_bad_fcs   (stat_rx_packet_bad_fcs),
        .stat_rx_block_lock       (stat_rx_block_lock),
        .stat_rx_hi_ber           (stat_rx_hi_ber),
        .stat_rx_local_fault      (stat_rx_local_fault),
        .stat_rx_misaligned       (stat_rx_misaligned),
        .stat_rx_remote_fault     (stat_rx_remote_fault),
        .stat_rx_status           (stat_rx_status),
        .stat_rx_total_good_packets (stat_rx_total_good_packets),
        .stat_tx_total_good_packets (stat_tx_total_good_packets),

        .ctl_rx_enable            (1'b1),
        .ctl_rx_force_resync      (1'b0),
        .ctl_rx_test_pattern      (1'b0),
        .ctl_rx_check_etype_gcp   (1'b0), .ctl_rx_check_etype_gpp   (1'b0),
        .ctl_rx_check_etype_pcp   (1'b0), .ctl_rx_check_etype_ppp   (1'b0),
        .ctl_rx_check_mcast_gcp   (1'b0), .ctl_rx_check_mcast_gpp   (1'b0),
        .ctl_rx_check_mcast_pcp   (1'b0), .ctl_rx_check_mcast_ppp   (1'b0),
        .ctl_rx_check_opcode_gcp  (1'b0), .ctl_rx_check_opcode_gpp  (1'b0),
        .ctl_rx_check_opcode_pcp  (1'b0), .ctl_rx_check_opcode_ppp  (1'b0),
        .ctl_rx_check_sa_gcp      (1'b0), .ctl_rx_check_sa_gpp      (1'b0),
        .ctl_rx_check_sa_pcp      (1'b0), .ctl_rx_check_sa_ppp      (1'b0),
        .ctl_rx_check_ucast_gcp   (1'b0), .ctl_rx_check_ucast_gpp   (1'b0),
        .ctl_rx_check_ucast_pcp   (1'b0), .ctl_rx_check_ucast_ppp   (1'b0),
        .ctl_rx_enable_gcp        (1'b0), .ctl_rx_enable_gpp        (1'b0),
        .ctl_rx_enable_pcp        (1'b0), .ctl_rx_enable_ppp        (1'b0),
        .ctl_rx_pause_ack         (9'd0), .ctl_rx_pause_enable      (9'd0),

        .ctl_tx_enable            (ctl_tx_enable),
        .ctl_tx_test_pattern      (1'b0),
        .ctl_tx_send_idle         (ctl_tx_send_idle),
        .ctl_tx_send_rfi          (ctl_tx_send_rfi),
        .ctl_tx_send_lfi          (1'b0),
        .ctl_tx_pause_enable      (9'd0),
        .ctl_tx_pause_quanta0     (16'd0), .ctl_tx_pause_quanta1    (16'd0),
        .ctl_tx_pause_quanta2     (16'd0), .ctl_tx_pause_quanta3    (16'd0),
        .ctl_tx_pause_quanta4     (16'd0), .ctl_tx_pause_quanta5    (16'd0),
        .ctl_tx_pause_quanta6     (16'd0), .ctl_tx_pause_quanta7    (16'd0),
        .ctl_tx_pause_quanta8     (16'd0),
        .ctl_tx_pause_refresh_timer0 (16'd0), .ctl_tx_pause_refresh_timer1 (16'd0),
        .ctl_tx_pause_refresh_timer2 (16'd0), .ctl_tx_pause_refresh_timer3 (16'd0),
        .ctl_tx_pause_refresh_timer4 (16'd0), .ctl_tx_pause_refresh_timer5 (16'd0),
        .ctl_tx_pause_refresh_timer6 (16'd0), .ctl_tx_pause_refresh_timer7 (16'd0),
        .ctl_tx_pause_refresh_timer8 (16'd0),
        .ctl_tx_pause_req         (9'd0),
        .ctl_tx_resend_pause      (1'b0),

        .core_drp_reset           (1'b0),
        .drp_clk                  (SYS_CLK),
        .drp_addr                 (10'd0),
        .drp_di                   (16'd0),
        .drp_en                   (1'b0),
        .drp_we                   (1'b0)
    );

    // -------------------------------------------------------------------------
    // Deterministic 9014-byte test frame TX & RX checker (txusrclk2 domain)
    // -------------------------------------------------------------------------
    wire [31:0] tx_pkt_count;
    wire [31:0] rx_pkt_count;
    wire [31:0] rx_err_count;

    af_core100g_test_tx #(
        .FRAME_BYTES(FRAME_BYTES),
        .FRAMES     (FRAMES)
    ) test_tx (
        .clk          (txusrclk2),
        .reset        (stream_reset),
        .enable       (stream_enable),
        .tdata        (tx_axis_tdata),
        .tkeep        (tx_axis_tkeep),
        .tlast        (tx_axis_tlast),
        .tvalid       (tx_axis_tvalid),
        .tready       (tx_axis_tready),
        .packet_count (tx_pkt_count)
    );

    af_core100g_test_rx #(
        .FRAME_BYTES(FRAME_BYTES)
    ) test_rx (
        .clk          (txusrclk2),
        .reset        (stream_reset),
        .tdata        (rx_axis_tdata),
        .tkeep        (rx_axis_tkeep),
        .tlast        (rx_axis_tlast),
        .tvalid       (rx_axis_tvalid),
        .tuser        (rx_axis_tuser),
        .packet_count (rx_pkt_count),
        .error_count  (rx_err_count)
    );

    reg [31:0] cmac_tx_good_cnt = 32'd0;
    reg [31:0] cmac_rx_good_cnt = 32'd0;
    reg [31:0] cmac_bad_fcs_cnt = 32'd0;

    always @(posedge txusrclk2) begin
        if (stream_reset) begin
            cmac_tx_good_cnt <= 32'd0;
            cmac_rx_good_cnt <= 32'd0;
            cmac_bad_fcs_cnt <= 32'd0;
        end else begin
            if (stat_tx_total_good_packets) cmac_tx_good_cnt <= cmac_tx_good_cnt + 32'd1;
            if (stat_rx_total_good_packets) cmac_rx_good_cnt <= cmac_rx_good_cnt + 32'd1;
            if (stat_rx_packet_bad_fcs || (|stat_rx_bad_fcs) || (|stat_rx_bad_code))
                cmac_bad_fcs_cnt <= cmac_bad_fcs_cnt + 32'd1;
        end
    end

    // -------------------------------------------------------------------------
    // Frequency meters (Gray-coded CDC -> SYS_CLK)
    // -------------------------------------------------------------------------
    wire [31:0] refclk_delta;
    wire [31:0] txusrclk_delta;
    wire [31:0] rxusrclk_delta;

    af_refclk_meter meter_refclk (
        .sample_clk   (SYS_CLK),
        .measured_clk (gt_ref_clk_out),
        .sample       (sample_window),
        .delta        (refclk_delta)
    );

    af_refclk_meter meter_txusr (
        .sample_clk   (SYS_CLK),
        .measured_clk (txusrclk2),
        .sample       (sample_window),
        .delta        (txusrclk_delta)
    );

    af_refclk_meter meter_rxusr (
        .sample_clk   (SYS_CLK),
        .measured_clk (rxusrclk2),
        .sample       (sample_window),
        .delta        (rxusrclk_delta)
    );

    // -------------------------------------------------------------------------
    // Live single-bit status synchronizers (always responsive even if txusrclk2 stops)
    // -------------------------------------------------------------------------
    (* DONT_TOUCH = "TRUE" *) reg [7:0] live_tx_reg = 8'd0;
    always @(posedge txusrclk2) begin
        live_tx_reg <= {
            tx_axis_tready,
            stat_rx_aligned_err,
            stat_rx_misaligned,
            stat_rx_hi_ber,
            stat_rx_remote_fault,
            stat_rx_local_fault,
            stat_rx_status,
            stat_rx_aligned
        };
    end

    wire [13:0] live_raw = {
        live_tx_reg,
        usr_rx_reset,
        usr_tx_reset,
        gt_powergoodout
    };
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg [13:0] live_m1 = 14'd0, live_sync = 14'd0;

    always @(posedge SYS_CLK) begin
        live_m1   <= live_raw;
        live_sync <= live_m1;
    end

    // -------------------------------------------------------------------------
    // Atomic toggle-handshake snapshot CDC (txusrclk2 -> SYS_CLK)
    // -------------------------------------------------------------------------
    localparam integer SNAP_W = 20 + 32*6;
    reg               snap_req_sys  = 1'b0;
    reg               snap_pending  = 1'b0;
    reg               snap_valid    = 1'b0;
    reg [15:0]        snap_count    = 16'd0;
    (* DONT_TOUCH = "TRUE" *) reg [SNAP_W-1:0] snap_data_tx  = {SNAP_W{1'b0}};
    (* DONT_TOUCH = "TRUE" *) reg [SNAP_W-1:0] snap_data_sys = {SNAP_W{1'b0}};

    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg snap_req_m1 = 1'b0, snap_req_tx = 1'b0;
    reg snap_ack_tx = 1'b0;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg snap_ack_m1 = 1'b0, snap_ack_sys = 1'b0;

    always @(posedge txusrclk2) begin
        snap_req_m1 <= snap_req_sys;
        snap_req_tx <= snap_req_m1;
        if (snap_req_tx != snap_ack_tx) begin
            snap_data_tx <= {
                cmac_bad_fcs_cnt,
                cmac_rx_good_cnt,
                cmac_tx_good_cnt,
                rx_err_count,
                rx_pkt_count,
                tx_pkt_count,
                stat_rx_block_lock
            };
            snap_ack_tx <= snap_req_tx;
        end
    end

    always @(posedge SYS_CLK) begin
        snap_ack_m1  <= snap_ack_tx;
        snap_ack_sys <= snap_ack_m1;
        if (snap_pending) begin
            if (snap_ack_sys == snap_req_sys) begin
                snap_data_sys <= snap_data_tx;
                snap_pending  <= 1'b0;
                snap_valid    <= 1'b1;
                snap_count    <= snap_count + 16'd1;
            end
        end else if (sample_window) begin
            snap_req_sys <= ~snap_req_sys;
            snap_pending <= 1'b1;
        end
    end

    wire [19:0] snap_block_lock      = snap_data_sys[19:0];
    wire [31:0] snap_tx_pkt_count    = snap_data_sys[51:20];
    wire [31:0] snap_rx_pkt_count    = snap_data_sys[83:52];
    wire [31:0] snap_rx_err_count    = snap_data_sys[115:84];
    wire [31:0] snap_cmac_tx_good    = snap_data_sys[147:116];
    wire [31:0] snap_cmac_rx_good    = snap_data_sys[179:148];
    wire [31:0] snap_cmac_bad_fcs    = snap_data_sys[211:180];

    wire [31:0] live_status_word = {snap_count, snap_ack_sys, snap_valid, live_sync};

    af_cmac_loopback_vio vio (
        .clk        (SYS_CLK),
        .probe_in0  (32'haf000005),
        .probe_in1  (window_id),
        .probe_in2  (refclk_delta),
        .probe_in3  (txusrclk_delta),
        .probe_in4  (rxusrclk_delta),
        .probe_in5  (live_status_word),
        .probe_in6  ({12'd0, snap_block_lock}),
        .probe_in7  (snap_tx_pkt_count),
        .probe_in8  (snap_rx_pkt_count),
        .probe_in9  (snap_rx_err_count),
        .probe_in10 (snap_cmac_tx_good),
        .probe_in11 (snap_cmac_rx_good),
        .probe_in12 (snap_cmac_bad_fcs),
        .probe_out0 (vio_cmd)
    );
endmodule
`default_nettype wire
