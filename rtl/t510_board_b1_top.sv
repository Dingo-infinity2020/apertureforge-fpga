`timescale 1ns / 1ps
`default_nettype none
// Stage B1 Top-Level (AF51B101): MicroPhase T510 (xczu47dr-ffve1156-2-i)
// Single RF Line (ADC0 <-> DAC0) 2x-Oversampled 2048-pt Coarse PFB (3.000 MSPS)
// + 1..4-Tone 32-tap Causal Fine DDC (1.000 MS/s) -> Versioned FAST_IQ (flags=0x4) 100GbE UDP Stream
module t510_board_b1_top #(
    parameter string ROM_DIR = "rtl/r3_rom"
) (
    // 50 MHz PL system clock (Bank 89 E10, CMAC init_clk)
    input  wire         SYS_CLK,

    // RFDC external RF & clock ports
    input  wire         adc1_clk_0_clk_n,
    input  wire         adc1_clk_0_clk_p,
    input  wire         dac2_clk_0_clk_n,
    input  wire         dac2_clk_0_clk_p,
    input  wire         sysref_in_0_diff_n,
    input  wire         sysref_in_0_diff_p,
    input  wire         vin0_01_0_v_n,
    input  wire         vin0_01_0_v_p,
    input  wire         vin0_23_0_v_n,
    input  wire         vin0_23_0_v_p,
    input  wire         vin1_01_0_v_n,
    input  wire         vin1_01_0_v_p,
    output wire         vout00_0_v_n,
    output wire         vout00_0_v_p,
    output wire         vout02_0_v_n,
    output wire         vout02_0_v_p,
    output wire         vout10_0_v_n,
    output wire         vout10_0_v_p,
    output wire         vout20_0_v_n,
    output wire         vout20_0_v_p,

    // LMK04828 sync & clock select
    inout  wire [0:0]   lmk_sync_tri_io,
    output wire         clk_main_sel,

    // QSFP28 Port 0 (Bank 128, CMACE4_X0Y0, 156.25 MHz M28/M29)
    input  wire         gt_ref_clk_p,
    input  wire         gt_ref_clk_n,
    input  wire [3:0]   gt_rxp_in,
    input  wire [3:0]   gt_rxn_in,
    output wire [3:0]   gt_txp_out,
    output wire [3:0]   gt_txn_out,
    output wire         qsfp_0_modsell,
    output wire         qsfp_0_resetl,
    output wire         qsfp_0_lpmode,
    input  wire         qsfp_0_modprsl,
    input  wire         qsfp_0_intl,

    // Status LEDs (Bank 89 A10, A9, G10, H10)
    output wire [3:0]   led
);
    assign qsfp_0_modsell = 1'b0;
    assign qsfp_0_resetl  = 1'b1;
    assign qsfp_0_lpmode  = 1'b0;

    // -------------------------------------------------------------------------
    // 1. Block Design: PS + RFDC + Stage B1 CSR/DAC/ADC Engine
    // -------------------------------------------------------------------------
    wire         rf_clk;
    wire         rf_rstn;
    wire [127:0] adc0_tdata;
    wire         adc0_tvalid;
    wire         b1_tx_en_axi;
    wire         b1_dsp_rst_rf;
    wire [15:0]  b1_cfg_epoch_axi;
    wire [2:0]   b1_n_tones_rf;
    wire [7:0]   b1_dec_factor_rf;
    wire [7:0]   b1_dec_factor_axi;
    wire         b1_ext_pps_en_axi;
    wire         cfg_we_rf;
    wire [1:0]   cfg_tone_sel_rf;
    wire [9:0]   cfg_bin_rf;
    wire [23:0]  cfg_step_rf;
    wire         led_dac_active;
    wire         led_cap_done;

    wire [63:0]  stat_b1_tx_packets;
    wire [31:0]  stat_b1_fifo_drops;
    wire [31:0]  stat_b1_sat_cnt;
    wire [31:0]  stat_b1_pps_sec;
    wire [31:0]  cmac_stat_word;
    wire [31:0]  cmac_tx_udp_pkts;

    t510_rfdc_b1_bd_wrapper u_bd (
        .adc1_clk_0_clk_n      (adc1_clk_0_clk_n),
        .adc1_clk_0_clk_p      (adc1_clk_0_clk_p),
        .clk_main_sel          (clk_main_sel),
        .dac2_clk_0_clk_n      (dac2_clk_0_clk_n),
        .dac2_clk_0_clk_p      (dac2_clk_0_clk_p),
        .led_cap_done          (led_cap_done),
        .led_dac_active        (led_dac_active),
        .lmk_sync_tri_io       (lmk_sync_tri_io),
        .sysref_in_0_diff_n    (sysref_in_0_diff_n),
        .sysref_in_0_diff_p    (sysref_in_0_diff_p),
        .vin0_01_0_v_n         (vin0_01_0_v_n),
        .vin0_01_0_v_p         (vin0_01_0_v_p),
        .vin0_23_0_v_n         (vin0_23_0_v_n),
        .vin0_23_0_v_p         (vin0_23_0_v_p),
        .vin1_01_0_v_n         (vin1_01_0_v_n),
        .vin1_01_0_v_p         (vin1_01_0_v_p),
        .vout00_0_v_n          (vout00_0_v_n),
        .vout00_0_v_p          (vout00_0_v_p),
        .vout02_0_v_n          (vout02_0_v_n),
        .vout02_0_v_p          (vout02_0_v_p),
        .vout10_0_v_n          (vout10_0_v_n),
        .vout10_0_v_p          (vout10_0_v_p),
        .vout20_0_v_n          (vout20_0_v_n),
        .vout20_0_v_p          (vout20_0_v_p),
        .rf_clk_out            (rf_clk),
        .rf_rstn_out           (rf_rstn),
        .adc0_tdata_out        (adc0_tdata),
        .adc0_tvalid_out       (adc0_tvalid),
        .b1_tx_en_out          (b1_tx_en_axi),
        .b1_dsp_rst_out        (b1_dsp_rst_rf),
        .b1_cfg_epoch_out      (b1_cfg_epoch_axi),
        .b1_n_tones_rf_out     (b1_n_tones_rf),
        .b1_dec_factor_rf_out  (b1_dec_factor_rf),
        .b1_dec_factor_axi_out (b1_dec_factor_axi),
        .b1_ext_pps_en_axi_out (b1_ext_pps_en_axi),
        .cfg_we_out            (cfg_we_rf),
        .cfg_tone_sel_out      (cfg_tone_sel_rf),
        .cfg_bin_out           (cfg_bin_rf),
        .cfg_step_out          (cfg_step_rf),
        .b1_tx_pkts_in         (stat_b1_tx_packets[31:0]),
        .b1_fifo_drops_in      (stat_b1_fifo_drops),
        .cmac_stat_in          (cmac_stat_word),
        .cmac_tx_udp_in        (cmac_tx_udp_pkts),
        .b1_sat_cnt_in         (stat_b1_sat_cnt),
        .b1_pps_sec_in         (stat_b1_pps_sec)
    );

    // -------------------------------------------------------------------------
    // 2. Stage B1 Single-Line DSP Chain (rf_clk = 384 MHz):
    //    ADC0 -> 2x-Oversampled 2048-pt PFB -> 1024-pt R2C FFT -> 1..4-Tone 1 MS/s Fast DDC
    // -------------------------------------------------------------------------
    wire dsp_rst_rf = (!rf_rstn) || b1_dsp_rst_rf;

    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg tx_en_rf_m1 = 1'b0, tx_en_rf = 1'b0;
    always @(posedge rf_clk) begin
        if (dsp_rst_rf) begin
            tx_en_rf_m1 <= 1'b0;
            tx_en_rf    <= 1'b0;
        end else begin
            tx_en_rf_m1 <= b1_tx_en_axi;
            tx_en_rf    <= tx_en_rf_m1;
        end
    end

    wire                pfb_vld, pfb_fs, pfb_par;
    wire [6:0]          pfb_t;
    wire signed [15:0]  pfb_zr [0:7], pfb_zi [0:7];

    t510_pfb2048_2x_fir #(.ROM_DIR(ROM_DIR)) u_pfb (
        .clk            (rf_clk),
        .rst            (dsp_rst_rf),
        .s_adc_tdata    (adc0_tdata),
        .s_adc_tvalid   (adc0_tvalid),
        .m_valid        (pfb_vld),
        .m_frame_start  (pfb_fs),
        .m_frame_parity (pfb_par),
        .m_t_idx        (pfb_t),
        .m_z_re         (pfb_zr),
        .m_z_im         (pfb_zi)
    );

    wire                fft_vld, fft_last;
    wire [6:0]          fft_q;
    wire signed [17:0]  fft_yr [0:7], fft_yi [0:7];

    t510_fft1024_r2c #(.ROM_DIR(ROM_DIR)) u_fft (
        .clk            (rf_clk),
        .rst            (dsp_rst_rf),
        .s_valid        (pfb_vld),
        .s_frame_start  (pfb_fs),
        .s_frame_parity (pfb_par),
        .s_t_idx        (pfb_t),
        .s_z_re         (pfb_zr),
        .s_z_im         (pfb_zi),
        .m_valid        (fft_vld),
        .m_frame_last   (fft_last),
        .m_q_idx        (fft_q),
        .m_y_re         (fft_yr),
        .m_y_im         (fft_yi)
    );

    wire                fast_valid, fast_last;
    wire [1:0]          fast_tone_id;
    wire signed [31:0]  fast_i, fast_q;
    wire [63:0]         fast_sample_idx;
    wire [2:0]          fast_n_tones;

    t510_ddc_fast4 #(.ROM_DIR(ROM_DIR)) u_ddc_fast4 (
        .clk               (rf_clk),
        .rst               (dsp_rst_rf),
        .acq_en            (tx_en_rf),
        .s_pfb_valid       (fft_vld),
        .s_pfb_last        (fft_last),
        .s_pfb_q           (fft_q),
        .s_pfb_re          (fft_yr),
        .s_pfb_im          (fft_yi),
        .cfg_n_tones       (b1_n_tones_rf),
        .cfg_dec_factor    (b1_dec_factor_rf),
        .cfg_we            (cfg_we_rf),
        .cfg_tone_sel      (cfg_tone_sel_rf),
        .cfg_bin           (cfg_bin_rf),
        .cfg_step          (cfg_step_rf),
        .m_fast_valid      (fast_valid),
        .m_fast_last       (fast_last),
        .m_fast_tone_id    (fast_tone_id),
        .m_fast_i          (fast_i),
        .m_fast_q          (fast_q),
        .m_fast_sample_idx (fast_sample_idx),
        .m_fast_n_tones    (fast_n_tones),
        .stat_sat_cnt      (stat_b1_sat_cnt)
    );

    // -------------------------------------------------------------------------
    // 3. 100GbE CMAC (CMACE4_X0Y0, RS-FEC) + af_core100g_shell + FAST_IQ Packer
    // -------------------------------------------------------------------------
    wire         txusrclk2, rxusrclk2, gt_ref_clk_out;
    wire [3:0]   gt_powergoodout;
    wire         usr_tx_reset, usr_rx_reset;
    wire [511:0] rx_axis_tdata, tx_axis_tdata;
    wire [63:0]  rx_axis_tkeep, tx_axis_tkeep;
    wire         rx_axis_tvalid, rx_axis_tlast, rx_axis_tuser;
    wire         tx_axis_tvalid, tx_axis_tlast, tx_axis_tready;
    wire         stat_rx_aligned;

    reg [14:0] por_cnt = 15'd0;
    wire       sys_por = !por_cnt[14];
    always @(posedge SYS_CLK) begin
        if (!por_cnt[14]) por_cnt <= por_cnt + 15'd1;
    end

    reg stat_rx_aligned_r = 1'b0;
    always @(posedge txusrclk2) stat_rx_aligned_r <= stat_rx_aligned;

    wire dp_reset = usr_tx_reset | usr_rx_reset;

    t510_cmac_rsfec u_cmac (
        .gt_rxp_in                              (gt_rxp_in),
        .gt_rxn_in                              (gt_rxn_in),
        .gt_txp_out                             (gt_txp_out),
        .gt_txn_out                             (gt_txn_out),
        .gt_txusrclk2                           (txusrclk2),
        .gt_loopback_in                         (12'd0),
        .gt_rxrecclkout                         (),
        .gt_powergoodout                        (gt_powergoodout),
        .gt_ref_clk_out                         (gt_ref_clk_out),
        .gtwiz_reset_tx_datapath                (1'b0),
        .gtwiz_reset_rx_datapath                (1'b0),
        .sys_reset                              (sys_por),
        .gt_ref_clk_p                           (gt_ref_clk_p),
        .gt_ref_clk_n                           (gt_ref_clk_n),
        .init_clk                               (SYS_CLK),
        .rx_clk                                 (txusrclk2),
        .gt_rxusrclk2                           (rxusrclk2),
        .usr_rx_reset                           (usr_rx_reset),
        .usr_tx_reset                           (usr_tx_reset),
        .core_rx_reset                          (1'b0),
        .core_tx_reset                          (1'b0),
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
        .ctl_tx_enable                          (stat_rx_aligned_r),
        .ctl_tx_send_rfi                        (!stat_rx_aligned_r),
        .ctl_tx_send_lfi                        (1'b0),
        .ctl_tx_send_idle                       (1'b0),
        .ctl_tx_test_pattern                    (1'b0),
        .ctl_tx_rsfec_enable                    (1'b1),
        .ctl_rx_rsfec_enable                    (1'b1),
        .ctl_rsfec_ieee_error_indication_mode   (1'b1),
        .ctl_rx_rsfec_enable_correction         (1'b1),
        .ctl_rx_rsfec_enable_indication         (1'b1),
        .stat_rx_aligned                        (stat_rx_aligned),
        .core_drp_reset                         (sys_por),
        .drp_clk                                (SYS_CLK),
        .drp_addr                               (10'd0),
        .drp_di                                 (16'd0),
        .drp_en                                 (1'b0),
        .drp_we                                 (1'b0)
    );

    // Sync AXI control/config -> txusrclk2
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg        tx_en_m1     = 1'b0,  tx_en_sync     = 1'b0;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg [15:0] epoch_m1     = 16'd1, epoch_sync     = 16'd1;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg [7:0]  dec_tx_m1    = 8'd3,  dec_tx_sync    = 8'd3;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg        pps_en_tx_m1 = 1'b0,  pps_en_tx_sync = 1'b0;
    always @(posedge txusrclk2) begin
        if (dp_reset) begin
            tx_en_m1       <= 1'b0;
            tx_en_sync     <= 1'b0;
            epoch_m1       <= 16'd1;
            epoch_sync     <= 16'd1;
            dec_tx_m1      <= 8'd3;
            dec_tx_sync    <= 8'd3;
            pps_en_tx_m1   <= 1'b0;
            pps_en_tx_sync <= 1'b0;
        end else begin
            tx_en_m1       <= b1_tx_en_axi;
            tx_en_sync     <= tx_en_m1;
            epoch_m1       <= b1_cfg_epoch_axi;
            epoch_sync     <= epoch_m1;
            dec_tx_m1      <= b1_dec_factor_axi;
            dec_tx_sync    <= dec_tx_m1;
            pps_en_tx_m1   <= b1_ext_pps_en_axi;
            pps_en_tx_sync <= pps_en_tx_m1;
        end
    end

    wire [511:0] app_tx_tdata;
    wire [63:0]  app_tx_tkeep;
    wire         app_tx_tlast, app_tx_tvalid, app_tx_tready;
    wire [15:0]  app_tx_pay_bytes;

    t510_fast_iq_packer #(
        .STREAM_ID    (16'h0000),
        .N_TIME_STEPS (128)
    ) u_pack (
        .rf_clk            (rf_clk),
        .rf_rst            (dsp_rst_rf),
        .rf_rst_req        (dsp_rst_rf),
        .s_fast_valid      (fast_valid),
        .s_fast_last       (fast_last),
        .s_fast_tone_id    (fast_tone_id),
        .s_fast_i          (fast_i),
        .s_fast_q          (fast_q),
        .s_fast_sample_idx (fast_sample_idx),
        .s_fast_n_tones    (fast_n_tones),
        .tx_clk            (txusrclk2),
        .tx_rst            (dp_reset),
        .enable            (tx_en_sync && stat_rx_aligned_r),
        .cfg_epoch         (epoch_sync),
        .cfg_dec_factor    (dec_tx_sync),
        .cfg_rf_ch         (8'd0),
        .ext_pps_en        (pps_en_tx_sync),
        .ext_pps_in        (1'b0),
        .ext_clk_locked    (1'b0),
        .m_axis_tdata      (app_tx_tdata),
        .m_axis_tkeep      (app_tx_tkeep),
        .m_axis_tlast      (app_tx_tlast),
        .m_axis_tvalid     (app_tx_tvalid),
        .m_payload_bytes   (app_tx_pay_bytes),
        .m_axis_tready     (app_tx_tready),
        .stat_tx_packets   (stat_b1_tx_packets),
        .stat_fifo_drops   (stat_b1_fifo_drops),
        .stat_pps_sec      (stat_b1_pps_sec)
    );

    localparam logic [47:0] FPGA_MAC  = 48'h02_AF_51_00_00_11;
    localparam logic [31:0] FPGA_IP   = 32'h0A_64_01_0B; // 10.100.1.11
    localparam logic [15:0] FPGA_PORT = 16'd40001;
    localparam logic [47:0] HOST_MAC  = 48'h10_70_FD_1E_2A_BF;
    localparam logic [31:0] HOST_IP   = 32'h0A_64_01_01; // 10.100.1.1
    localparam logic [15:0] HOST_PORT = 16'd40001;

    wire [511:0] app_rx_tdata;
    wire [63:0]  app_rx_tkeep;
    wire         app_rx_tlast, app_rx_tvalid;
    wire [47:0]  app_rx_peer_mac;
    wire [31:0]  app_rx_peer_ip;
    wire [15:0]  app_rx_peer_port;
    wire [16:0]  app_rx_peer_ip_sum17;

    af_core100g_shell #(.FIFO_ADDR_BITS(9), .STREAM_SLOTS(16)) u_shell (
        .clk                  (txusrclk2),
        .rst                  (dp_reset),
        .cfg_filter_en        (1'b1),
        .cfg_arp_en           (1'b1),
        .cfg_dyn_dst_en       (1'b0),
        .cfg_local_mac        (FPGA_MAC),
        .cfg_local_ip         (FPGA_IP),
        .cfg_local_port       (FPGA_PORT),
        .cfg_static_dst_mac   (HOST_MAC),
        .cfg_static_dst_ip    (HOST_IP),
        .cfg_static_dst_port  (HOST_PORT),
        .cfg_max_mtu          (16'd9000),
        .cfg_epoch            (epoch_sync),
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
        .app_rx_tready        (1'b1),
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
        .stat_udp_tx_frames   (cmac_tx_udp_pkts)
    );

    assign cmac_stat_word = {27'd0, qsfp_0_intl, qsfp_0_modprsl, !usr_rx_reset, !usr_tx_reset, stat_rx_aligned_r};

    reg [25:0] hb_cnt = 26'd0;
    always @(posedge SYS_CLK) hb_cnt <= hb_cnt + 26'd1;

    assign led[0] = led_dac_active;
    assign led[1] = stat_rx_aligned_r;
    assign led[2] = b1_tx_en_axi;
    assign led[3] = hb_cnt[25];
endmodule
`default_nettype wire
