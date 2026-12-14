`default_nettype none
// Minimal T510 100GbE GTY TX/RX Equalization Tuning Top (USR_ACCESS = 0xAF516701)
// - MicroPhase AntSDR T510 (xczu47dr-ffve1156-2-i), QSFP0 Bank 128 (GT X0Y4~X0Y7, 156.25 MHz)
// - Exposes per-lane gt_txdiffctrl[19:0], gt_txprecursor[19:0], gt_txpostcursor[19:0],
//   gt_rxlpmen[3:0], gt_rxdfelpmreset[3:0] via VIO for live optical module eye-tuning.
// - Volatile SRAM only; UNUSEDPIN=Pullnone.
module t510_gty_tune_top (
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
    assign qsfp_0_modsell = 1'b0;
    assign qsfp_0_resetl  = 1'b1;
    assign qsfp_0_lpmode  = 1'b0;

    wire [19:0] vio_txdiffctrl;
    wire [19:0] vio_txprecursor;
    wire [19:0] vio_txpostcursor;
    wire [15:0] vio_ctrl;

    (* DONT_TOUCH = "TRUE" *) reg [19:0] txdiffctrl_r   = 20'hC6318; // 4 x 5'd24
    (* DONT_TOUCH = "TRUE" *) reg [19:0] txprecursor_r  = 20'h00000;
    (* DONT_TOUCH = "TRUE" *) reg [19:0] txpostcursor_r = 20'h00000;
    (* DONT_TOUCH = "TRUE" *) reg [15:0] ctrl_r         = 16'h0800;  // rsfec_en=1

    always @(posedge SYS_CLK) begin
        txdiffctrl_r   <= vio_txdiffctrl;
        txprecursor_r  <= vio_txprecursor;
        txpostcursor_r <= vio_txpostcursor;
        ctrl_r         <= vio_ctrl;
    end

    wire [3:0] vio_rxlpmen       = ctrl_r[3:0];
    wire [3:0] vio_rxdfelpmreset = ctrl_r[7:4];
    wire       vio_sys_reset     = ctrl_r[8];
    wire       vio_gt_reset_tx   = ctrl_r[9];
    wire       vio_gt_reset_rx   = ctrl_r[10];
    wire       vio_rsfec_en      = ctrl_r[11];
    wire       vio_cnt_clr       = ctrl_r[12];

    wire       gt_ref_clk_out;
    wire       txusrclk2;
    wire       rxusrclk2;
    wire [3:0] gt_powergoodout;
    wire [3:0] gt_txresetdone;
    wire [3:0] gt_rxresetdone;
    wire       usr_tx_reset;
    wire       usr_rx_reset;

    wire       stat_rx_aligned;
    wire       stat_rx_status;
    wire       stat_rx_rsfec_am_lock0, stat_rx_rsfec_am_lock1;
    wire       stat_rx_rsfec_am_lock2, stat_rx_rsfec_am_lock3;
    wire       stat_rx_rsfec_corrected_cw_inc, stat_rx_rsfec_uncorrected_cw_inc;

    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg [1:0] rsfec_sync = 2'b11;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg [1:0] clr_sync   = 2'b00;
    always @(posedge rxusrclk2) begin
        rsfec_sync <= {rsfec_sync[0], vio_rsfec_en};
        clr_sync   <= {clr_sync[0], vio_cnt_clr};
    end

    reg [31:0] rsfec_corr_cnt = 32'd0;
    reg [31:0] rsfec_unc_cnt  = 32'd0;
    always @(posedge rxusrclk2) begin
        if (usr_rx_reset || clr_sync[1]) begin
            rsfec_corr_cnt <= 32'd0;
            rsfec_unc_cnt  <= 32'd0;
        end else begin
            if (stat_rx_rsfec_corrected_cw_inc)   rsfec_corr_cnt <= rsfec_corr_cnt + 32'd1;
            if (stat_rx_rsfec_uncorrected_cw_inc) rsfec_unc_cnt  <= rsfec_unc_cnt  + 32'd1;
        end
    end

    wire [31:0] live_status_rx = {
        10'd0,
        qsfp_0_intl,
        qsfp_0_modprsl,
        gt_rxresetdone,
        gt_txresetdone,
        gt_powergoodout,
        stat_rx_rsfec_am_lock3,
        stat_rx_rsfec_am_lock2,
        stat_rx_rsfec_am_lock1,
        stat_rx_rsfec_am_lock0,
        usr_rx_reset,
        usr_tx_reset,
        stat_rx_status,
        stat_rx_aligned
    };

    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg [31:0] status_sys_m1 = 32'd0, status_sys = 32'd0;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg [31:0] corr_sys_m1   = 32'd0, corr_sys   = 32'd0;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg [31:0] unc_sys_m1    = 32'd0, unc_sys    = 32'd0;
    always @(posedge SYS_CLK) begin
        status_sys_m1 <= live_status_rx;
        status_sys    <= status_sys_m1;
        corr_sys_m1   <= rsfec_corr_cnt;
        corr_sys      <= corr_sys_m1;
        unc_sys_m1    <= rsfec_unc_cnt;
        unc_sys       <= unc_sys_m1;
    end

    t510_cmac_gt_tune cmac (
        .gt_rxp_in                              (gt_rxp_in),
        .gt_rxn_in                              (gt_rxn_in),
        .gt_txp_out                             (gt_txp_out),
        .gt_txn_out                             (gt_txn_out),
        .gt_txusrclk2                           (txusrclk2),
        .gt_rxusrclk2                           (rxusrclk2),
        .gt_loopback_in                         (12'd0),
        .gt_rxrecclkout                         (),
        .gt_powergoodout                        (gt_powergoodout),
        .gt_ref_clk_out                         (gt_ref_clk_out),
        .gtwiz_reset_tx_datapath                (vio_gt_reset_tx),
        .gtwiz_reset_rx_datapath                (vio_gt_reset_rx),
        .sys_reset                              (vio_sys_reset),
        .gt_ref_clk_p                           (gt_ref_clk_p),
        .gt_ref_clk_n                           (gt_ref_clk_n),
        .init_clk                               (SYS_CLK),
        .gt_drpclk                              (SYS_CLK),
        .gt_eyescanreset                        (4'd0),
        .gt_eyescantrigger                      (4'd0),
        .gt_rxcdrhold                           (4'd0),
        .gt_rxpolarity                          (4'd0),
        .gt_rxrate                              (12'd0),
        .gt_txdiffctrl                          (txdiffctrl_r),
        .gt_txpolarity                          (4'd0),
        .gt_txinhibit                           (4'd0),
        .gt_txpippmen                           (4'd0),
        .gt_txpippmsel                          (4'd0),
        .gt_txpostcursor                        (txpostcursor_r),
        .gt_txprbsforceerr                      (4'd0),
        .gt_txprecursor                         (txprecursor_r),
        .gt_eyescandataerror                    (),
        .gt_txbufstatus                         (),
        .gt_rxdfelpmreset                       (vio_rxdfelpmreset),
        .gt_rxlpmen                             (vio_rxlpmen),
        .gt_rxprbscntreset                      (4'd0),
        .gt_rxprbserr                           (),
        .gt_rxprbssel                           (16'd0),
        .gt_rxresetdone                         (gt_rxresetdone),
        .gt_txprbssel                           (16'd0),
        .gt_txresetdone                         (gt_txresetdone),
        .gt_rxbufstatus                         (),
        .rx_clk                                 (rxusrclk2),
        .rx_axis_tvalid                         (),
        .rx_axis_tdata                          (),
        .rx_axis_tlast                          (),
        .rx_axis_tkeep                          (),
        .rx_axis_tuser                          (),
        .rx_otn_bip8_0                          (),
        .rx_otn_bip8_1                          (),
        .rx_otn_bip8_2                          (),
        .rx_otn_bip8_3                          (),
        .rx_otn_bip8_4                          (),
        .rx_otn_data_0                          (),
        .rx_otn_data_1                          (),
        .rx_otn_data_2                          (),
        .rx_otn_data_3                          (),
        .rx_otn_data_4                          (),
        .rx_otn_ena                             (),
        .rx_otn_lane0                           (),
        .rx_otn_vlmarker                        (),
        .rx_preambleout                         (),
        .usr_rx_reset                           (usr_rx_reset),
        .user_rx_reset                          (),
        .core_rx_reset                          (1'b0),
        .core_tx_reset                          (1'b0),
        .tx_axis_tready                         (),
        .tx_axis_tvalid                         (1'b0),
        .tx_axis_tdata                          (512'd0),
        .tx_axis_tlast                          (1'b0),
        .tx_axis_tkeep                          (64'd0),
        .tx_axis_tuser                          (1'b0),
        .tx_ovfout                              (),
        .tx_unfout                              (),
        .tx_preamblein                          (56'd0),
        .usr_tx_reset                           (usr_tx_reset),
        .core_drp_reset                         (1'b0),
        .drp_clk                                (SYS_CLK),
        .drp_addr                               (10'd0),
        .drp_di                                 (16'd0),
        .drp_en                                 (1'b0),
        .drp_do                                 (),
        .drp_rdy                                (),
        .drp_we                                 (1'b0),
        .ctl_tx_enable                          (stat_rx_aligned),
        .ctl_tx_test_pattern                    (1'b0),
        .ctl_tx_send_idle                       (1'b0),
        .ctl_tx_send_rfi                        (!stat_rx_aligned),
        .ctl_tx_send_lfi                        (1'b0),
        .ctl_rx_enable                          (1'b1),
        .ctl_rx_force_resync                    (1'b0),
        .ctl_rx_test_pattern                    (1'b0),
        .ctl_tx_rsfec_enable                    (rsfec_sync[1]),
        .ctl_rx_rsfec_enable                    (rsfec_sync[1]),
        .ctl_rx_rsfec_enable_correction         (rsfec_sync[1]),
        .ctl_rx_rsfec_enable_indication         (rsfec_sync[1]),
        .ctl_rsfec_ieee_error_indication_mode   (1'b0),
        .stat_rx_aligned                        (stat_rx_aligned),
        .stat_rx_aligned_err                    (),
        .stat_rx_bad_code                       (),
        .stat_rx_bad_fcs                        (),
        .stat_rx_bad_preamble                   (),
        .stat_rx_bad_sfd                        (),
        .stat_rx_bip_err_0                      (),
        .stat_rx_bip_err_1                      (),
        .stat_rx_bip_err_2                      (),
        .stat_rx_bip_err_3                      (),
        .stat_rx_bip_err_4                      (),
        .stat_rx_bip_err_5                      (),
        .stat_rx_bip_err_6                      (),
        .stat_rx_bip_err_7                      (),
        .stat_rx_bip_err_8                      (),
        .stat_rx_bip_err_9                      (),
        .stat_rx_bip_err_10                     (),
        .stat_rx_bip_err_11                     (),
        .stat_rx_bip_err_12                     (),
        .stat_rx_bip_err_13                     (),
        .stat_rx_bip_err_14                     (),
        .stat_rx_bip_err_15                     (),
        .stat_rx_bip_err_16                     (),
        .stat_rx_bip_err_17                     (),
        .stat_rx_bip_err_18                     (),
        .stat_rx_bip_err_19                     (),
        .stat_rx_block_lock                     (),
        .stat_rx_broadcast                      (),
        .stat_rx_fragment                       (),
        .stat_rx_framing_err_0                  (),
        .stat_rx_framing_err_1                  (),
        .stat_rx_framing_err_2                  (),
        .stat_rx_framing_err_3                  (),
        .stat_rx_framing_err_4                  (),
        .stat_rx_framing_err_5                  (),
        .stat_rx_framing_err_6                  (),
        .stat_rx_framing_err_7                  (),
        .stat_rx_framing_err_8                  (),
        .stat_rx_framing_err_9                  (),
        .stat_rx_framing_err_10                 (),
        .stat_rx_framing_err_11                 (),
        .stat_rx_framing_err_12                 (),
        .stat_rx_framing_err_13                 (),
        .stat_rx_framing_err_14                 (),
        .stat_rx_framing_err_15                 (),
        .stat_rx_framing_err_16                 (),
        .stat_rx_framing_err_17                 (),
        .stat_rx_framing_err_18                 (),
        .stat_rx_framing_err_19                 (),
        .stat_rx_framing_err_valid_0            (),
        .stat_rx_framing_err_valid_1            (),
        .stat_rx_framing_err_valid_2            (),
        .stat_rx_framing_err_valid_3            (),
        .stat_rx_framing_err_valid_4            (),
        .stat_rx_framing_err_valid_5            (),
        .stat_rx_framing_err_valid_6            (),
        .stat_rx_framing_err_valid_7            (),
        .stat_rx_framing_err_valid_8            (),
        .stat_rx_framing_err_valid_9            (),
        .stat_rx_framing_err_valid_10           (),
        .stat_rx_framing_err_valid_11           (),
        .stat_rx_framing_err_valid_12           (),
        .stat_rx_framing_err_valid_13           (),
        .stat_rx_framing_err_valid_14           (),
        .stat_rx_framing_err_valid_15           (),
        .stat_rx_framing_err_valid_16           (),
        .stat_rx_framing_err_valid_17           (),
        .stat_rx_framing_err_valid_18           (),
        .stat_rx_framing_err_valid_19           (),
        .stat_rx_got_signal_os                  (),
        .stat_rx_hi_ber                         (),
        .stat_rx_inrangeerr                     (),
        .stat_rx_internal_local_fault           (),
        .stat_rx_jabber                         (),
        .stat_rx_local_fault                    (),
        .stat_rx_mf_err                         (),
        .stat_rx_mf_len_err                     (),
        .stat_rx_mf_repeat_err                  (),
        .stat_rx_misaligned                     (),
        .stat_rx_multicast                      (),
        .stat_rx_oversize                       (),
        .stat_rx_packet_1024_1518_bytes         (),
        .stat_rx_packet_128_255_bytes           (),
        .stat_rx_packet_1519_1522_bytes         (),
        .stat_rx_packet_1523_1548_bytes         (),
        .stat_rx_packet_1549_2047_bytes         (),
        .stat_rx_packet_2048_4095_bytes         (),
        .stat_rx_packet_256_511_bytes           (),
        .stat_rx_packet_4096_8191_bytes         (),
        .stat_rx_packet_512_1023_bytes          (),
        .stat_rx_packet_64_bytes                (),
        .stat_rx_packet_65_127_bytes            (),
        .stat_rx_packet_8192_9215_bytes         (),
        .stat_rx_packet_bad_fcs                 (),
        .stat_rx_packet_large                   (),
        .stat_rx_packet_small                   (),
        .stat_rx_received_local_fault           (),
        .stat_rx_remote_fault                   (),
        .stat_rx_rsfec_am_lock0                 (stat_rx_rsfec_am_lock0),
        .stat_rx_rsfec_am_lock1                 (stat_rx_rsfec_am_lock1),
        .stat_rx_rsfec_am_lock2                 (stat_rx_rsfec_am_lock2),
        .stat_rx_rsfec_am_lock3                 (stat_rx_rsfec_am_lock3),
        .stat_rx_rsfec_corrected_cw_inc         (stat_rx_rsfec_corrected_cw_inc),
        .stat_rx_rsfec_cw_inc                   (),
        .stat_rx_rsfec_err_count0_inc           (),
        .stat_rx_rsfec_err_count1_inc           (),
        .stat_rx_rsfec_err_count2_inc           (),
        .stat_rx_rsfec_err_count3_inc           (),
        .stat_rx_rsfec_hi_ser                   (),
        .stat_rx_rsfec_lane_alignment_status    (),
        .stat_rx_rsfec_lane_fill_0              (),
        .stat_rx_rsfec_lane_fill_1              (),
        .stat_rx_rsfec_lane_fill_2              (),
        .stat_rx_rsfec_lane_fill_3              (),
        .stat_rx_rsfec_lane_mapping             (),
        .stat_rx_rsfec_uncorrected_cw_inc       (stat_rx_rsfec_uncorrected_cw_inc),
        .stat_rx_status                         (stat_rx_status),
        .stat_rx_stomped_fcs                    (),
        .stat_rx_synced                         (),
        .stat_rx_synced_err                     (),
        .stat_rx_test_pattern_mismatch          (),
        .stat_rx_toolong                        (),
        .stat_rx_total_bytes                    (),
        .stat_rx_total_good_bytes               (),
        .stat_rx_total_good_packets             (),
        .stat_rx_total_packets                  (),
        .stat_rx_truncated                      (),
        .stat_rx_undersize                      (),
        .stat_rx_unicast                        (),
        .stat_rx_vlan                           (),
        .stat_rx_pcsl_demuxed                   (),
        .stat_rx_pcsl_number_0                  (),
        .stat_rx_pcsl_number_1                  (),
        .stat_rx_pcsl_number_2                  (),
        .stat_rx_pcsl_number_3                  (),
        .stat_rx_pcsl_number_4                  (),
        .stat_rx_pcsl_number_5                  (),
        .stat_rx_pcsl_number_6                  (),
        .stat_rx_pcsl_number_7                  (),
        .stat_rx_pcsl_number_8                  (),
        .stat_rx_pcsl_number_9                  (),
        .stat_rx_pcsl_number_10                 (),
        .stat_rx_pcsl_number_11                 (),
        .stat_rx_pcsl_number_12                 (),
        .stat_rx_pcsl_number_13                 (),
        .stat_rx_pcsl_number_14                 (),
        .stat_rx_pcsl_number_15                 (),
        .stat_rx_pcsl_number_16                 (),
        .stat_rx_pcsl_number_17                 (),
        .stat_rx_pcsl_number_18                 (),
        .stat_rx_pcsl_number_19                 (),
        .stat_tx_bad_fcs                        (),
        .stat_tx_broadcast                      (),
        .stat_tx_frame_error                    (),
        .stat_tx_local_fault                    (),
        .stat_tx_multicast                      (),
        .stat_tx_packet_1024_1518_bytes         (),
        .stat_tx_packet_128_255_bytes           (),
        .stat_tx_packet_1519_1522_bytes         (),
        .stat_tx_packet_1523_1548_bytes         (),
        .stat_tx_packet_1549_2047_bytes         (),
        .stat_tx_packet_2048_4095_bytes         (),
        .stat_tx_packet_256_511_bytes           (),
        .stat_tx_packet_4096_8191_bytes         (),
        .stat_tx_packet_512_1023_bytes          (),
        .stat_tx_packet_64_bytes                (),
        .stat_tx_packet_65_127_bytes            (),
        .stat_tx_packet_8192_9215_bytes         (),
        .stat_tx_packet_large                   (),
        .stat_tx_packet_small                   (),
        .stat_tx_total_bytes                    (),
        .stat_tx_total_good_bytes               (),
        .stat_tx_total_good_packets             (),
        .stat_tx_total_packets                  (),
        .stat_tx_unicast                        (),
        .stat_tx_vlan                           ()
    );

    t510_gty_tune_vio u_vio (
        .clk        (SYS_CLK),
        .probe_in0  (status_sys),
        .probe_in1  (corr_sys),
        .probe_in2  (unc_sys),
        .probe_in3  (32'hAF51_6701),
        .probe_out0 (vio_txdiffctrl),
        .probe_out1 (vio_txprecursor),
        .probe_out2 (vio_txpostcursor),
        .probe_out3 (vio_ctrl)
    );

    assign led = {status_sys[0], status_sys[1], &status_sys[11:8], !qsfp_0_modprsl};
endmodule
`default_nettype wire
