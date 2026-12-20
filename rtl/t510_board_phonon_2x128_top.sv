`timescale 1ns / 1ps
`default_nettype none
// ApertureForge Phonon Track (Phase 2.1, AF510020):
// MicroPhase T510 (xczu47dr-ffve1156-2-i) Low-Power 2T2R 2-Line x 128-Resonator @ 1.000 MS/s
// - RFDC 2T2R: ADC0 (vin0_01, vin0_23 @ 3.072 GSPS) + ADC1 PLL master + DAC0 (vout00, vout02 @ 6.144 GSPS) + DAC2 PLL master
//   (ADC2/ADC3 and DAC1 powered off for low thermal load)
// - 2 x (2x-Oversampled 2048-pt Coarse PFB -> 1024-pt R2C FFT @ 3.000 MSPS)
// - t510_phonon_2line_top: 2 x 128-Resonator Fast DDC (3:1 -> 1.000 MS/s) + FAST_IQ ICD v1.2 CDC Packers + 2:1 Arbiter
// - 256-bit -> 512-bit AXI-Stream Gearbox -> 100GbE CMAC (CMACE4_X0Y0, RS-FEC, LPM ON, Golden Optical TX EQ)
module t510_board_phonon_2x128_top #(
    parameter string ROM_DIR = "rtl/r3_rom"
) (
    // 50 MHz PL system clock (Bank 89 E10, CMAC init_clk)
    input  wire         SYS_CLK,

    // RFDC external RF & clock ports (2T2R: ADC0 + ADC1 PLL + DAC0 + DAC2 PLL)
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
    // 1. Block Design: PS + 2T2R Low-Power RFDC + CSR/DAC/ADC Engine
    // -------------------------------------------------------------------------
    wire         rf_clk;
    wire         rf_rstn;
    wire [127:0] adc0_tdata, adc1_tdata;
    wire         adc0_tvalid, adc1_tvalid;
    wire         r3_tx_en_axi;
    wire         r3_dsp_rst_rf;
    wire [15:0]  r3_cfg_epoch_axi;
    wire [7:0]   r4_ch_mask_axi;
    wire         r4_ext_pps_en_axi;
    wire         r4_ext_clk_lock_axi;
    wire         r4_dst_ku5p_axi;
    wire         cfg_we_rf;
    wire [3:0]   cfg_ch_sel_rf;
    wire [2:0]   cfg_lane_rf;
    wire [6:0]   cfg_slot_rf;
    wire [9:0]   cfg_bin_rf;
    wire [23:0]  cfg_step_rf;
    wire         led_dac_active;
    wire         led_cap_done;

    wire [63:0]  stat_l0_pkts, stat_l1_pkts;
    wire [31:0]  stat_l0_drops, stat_l1_drops;
    wire [31:0]  stat_l0_sat, stat_l1_sat;
    wire [31:0]  cmac_stat_word;
    wire [63:0]  cmac_tx_udp_pkts;

    // Registered domain-local sums before eng_0 toggle-handshake CDC (eliminates CDC-10)
    reg [31:0] stat_total_drops_tx = 32'd0;
    reg [31:0] stat_total_sat_rf   = 32'd0;
    wire       txusrclk2;
    (* max_fanout = 32 *) reg dp_reset = 1'b1;

    always @(posedge txusrclk2) begin
        if (dp_reset) stat_total_drops_tx <= 32'd0;
        else          stat_total_drops_tx <= stat_l0_drops + stat_l1_drops;
    end
    always @(posedge rf_clk) begin
        if (!rf_rstn) stat_total_sat_rf <= 32'd0;
        else          stat_total_sat_rf <= stat_l0_sat + stat_l1_sat;
    end

    t510_phonon_2x128_bd_wrapper u_bd (
        .adc1_clk_0_clk_n    (adc1_clk_0_clk_n),
        .adc1_clk_0_clk_p    (adc1_clk_0_clk_p),
        .clk_main_sel        (clk_main_sel),
        .dac2_clk_0_clk_n    (dac2_clk_0_clk_n),
        .dac2_clk_0_clk_p    (dac2_clk_0_clk_p),
        .led_cap_done        (led_cap_done),
        .led_dac_active      (led_dac_active),
        .lmk_sync_tri_io     (lmk_sync_tri_io),
        .sysref_in_0_diff_n  (sysref_in_0_diff_n),
        .sysref_in_0_diff_p  (sysref_in_0_diff_p),
        .vin0_01_0_v_n       (vin0_01_0_v_n),
        .vin0_01_0_v_p       (vin0_01_0_v_p),
        .vin0_23_0_v_n       (vin0_23_0_v_n),
        .vin0_23_0_v_p       (vin0_23_0_v_p),
        .vin1_01_0_v_n       (vin1_01_0_v_n),
        .vin1_01_0_v_p       (vin1_01_0_v_p),
        .vout00_0_v_n        (vout00_0_v_n),
        .vout00_0_v_p        (vout00_0_v_p),
        .vout02_0_v_n        (vout02_0_v_n),
        .vout02_0_v_p        (vout02_0_v_p),
        .vout10_0_v_n        (vout10_0_v_n),
        .vout10_0_v_p        (vout10_0_v_p),
        .vout20_0_v_n        (vout20_0_v_n),
        .vout20_0_v_p        (vout20_0_v_p),
        .rf_clk_out          (rf_clk),
        .rf_rstn_out         (rf_rstn),
        .adc0_tdata_out      (adc0_tdata),
        .adc0_tvalid_out     (adc0_tvalid),
        .adc1_tdata_out      (adc1_tdata),
        .adc1_tvalid_out     (adc1_tvalid),
        .r3_tx_en_out        (r3_tx_en_axi),
        .r3_dsp_rst_out      (r3_dsp_rst_rf),
        .r3_cfg_epoch_out    (r3_cfg_epoch_axi),
        .r4_ch_mask_out      (r4_ch_mask_axi),
        .r4_ext_pps_en_out   (r4_ext_pps_en_axi),
        .r4_ext_clk_lock_out (r4_ext_clk_lock_axi),
        .r4_dst_ku5p_out     (r4_dst_ku5p_axi),
        .cfg_we_out          (cfg_we_rf),
        .cfg_ch_sel_out      (cfg_ch_sel_rf),
        .cfg_lane_out        (cfg_lane_rf),
        .cfg_slot_out        (cfg_slot_rf),
        .cfg_bin_out         (cfg_bin_rf),
        .cfg_step_out        (cfg_step_rf),
        .tx_clk_in           (txusrclk2),
        .tx_rst_in           (dp_reset),
        .stat_l0_pkts_in     (stat_l0_pkts),
        .stat_l1_pkts_in     (stat_l1_pkts),
        .stat_total_drops_in (stat_total_drops_tx),
        .cmac_stat_in        (cmac_stat_word),
        .cmac_tx_udp_in      (cmac_tx_udp_pkts),
        .stat_total_sat_in   (stat_total_sat_rf)
    );

    // -------------------------------------------------------------------------
    // 2. 2-Line Coarse PFB/FFT + 2 x 128-Resonator 1.000 MS/s Phonon DSP (rf_clk = 384 MHz)
    // -------------------------------------------------------------------------
    (* max_fanout = 32 *) reg dsp_rst_rf = 1'b1;
    always @(posedge rf_clk) begin
        dsp_rst_rf <= (!rf_rstn) || r3_dsp_rst_rf;
    end

    // Sync AXI control fields into rf_clk
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg [7:0] ch_mask_rf_m1 = 8'h03, ch_mask_rf = 8'h03;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg       tx_en_rf_m1   = 1'b0,  tx_en_rf   = 1'b0;
    always @(posedge rf_clk) begin
        if (!rf_rstn) begin
            ch_mask_rf_m1 <= 8'h03;
            ch_mask_rf    <= 8'h03;
            tx_en_rf_m1   <= 1'b0;
            tx_en_rf      <= 1'b0;
        end else begin
            ch_mask_rf_m1 <= r4_ch_mask_axi;
            ch_mask_rf    <= ch_mask_rf_m1;
            tx_en_rf_m1   <= r3_tx_en_axi;
            tx_en_rf      <= tx_en_rf_m1;
        end
    end

    // Runtime tone count decode from ch_mask_rf[7:2]: 0->128, 1->16, 2->64, >=3->128
    reg [7:0] cfg_n_tones_rf = 8'd128;
    always @(posedge rf_clk) begin
        case (ch_mask_rf[7:2])
            6'd1:    cfg_n_tones_rf <= 8'd16;
            6'd2:    cfg_n_tones_rf <= 8'd64;
            default: cfg_n_tones_rf <= 8'd128;
        endcase
    end

    // Pipeline stage on ADC inputs for clean timing from RFDC
    reg [127:0] adc0_tdata_r = 128'd0, adc1_tdata_r = 128'd0;
    reg         adc0_tvalid_r = 1'b0,  adc1_tvalid_r = 1'b0;
    always @(posedge rf_clk) begin
        if (dsp_rst_rf) begin
            adc0_tdata_r  <= 128'd0;
            adc0_tvalid_r <= 1'b0;
            adc1_tdata_r  <= 128'd0;
            adc1_tvalid_r <= 1'b0;
        end else begin
            adc0_tdata_r  <= adc0_tdata;
            adc0_tvalid_r <= adc0_tvalid;
            adc1_tdata_r  <= adc1_tdata;
            adc1_tvalid_r <= adc1_tvalid;
        end
    end

    // Line 0 Coarse PFB + 1024-pt R2C FFT
    wire               pfb0_vld, pfb0_fs, pfb0_par;
    wire [6:0]         pfb0_t;
    wire signed [15:0] pfb0_zr [0:7], pfb0_zi [0:7];

    t510_pfb2048_2x_fir #(.ROM_DIR(ROM_DIR)) u_pfb_l0 (
        .clk            (rf_clk),
        .rst            (dsp_rst_rf),
        .s_adc_tdata    (adc0_tdata_r),
        .s_adc_tvalid   (adc0_tvalid_r),
        .m_valid        (pfb0_vld),
        .m_frame_start  (pfb0_fs),
        .m_frame_parity (pfb0_par),
        .m_t_idx        (pfb0_t),
        .m_z_re         (pfb0_zr),
        .m_z_im         (pfb0_zi)
    );

    wire               fft0_vld, fft0_last;
    wire [6:0]         fft0_q;
    wire signed [17:0] fft0_yr [0:7], fft0_yi [0:7];

    t510_fft1024_r2c #(.ROM_DIR(ROM_DIR)) u_fft_l0 (
        .clk            (rf_clk),
        .rst            (dsp_rst_rf),
        .s_valid        (pfb0_vld),
        .s_frame_start  (pfb0_fs),
        .s_frame_parity (pfb0_par),
        .s_t_idx        (pfb0_t),
        .s_z_re         (pfb0_zr),
        .s_z_im         (pfb0_zi),
        .m_valid        (fft0_vld),
        .m_frame_last   (fft0_last),
        .m_q_idx        (fft0_q),
        .m_y_re         (fft0_yr),
        .m_y_im         (fft0_yi)
    );

    // Line 1 Coarse PFB + 1024-pt R2C FFT
    wire               pfb1_vld, pfb1_fs, pfb1_par;
    wire [6:0]         pfb1_t;
    wire signed [15:0] pfb1_zr [0:7], pfb1_zi [0:7];

    t510_pfb2048_2x_fir #(.ROM_DIR(ROM_DIR)) u_pfb_l1 (
        .clk            (rf_clk),
        .rst            (dsp_rst_rf),
        .s_adc_tdata    (adc1_tdata_r),
        .s_adc_tvalid   (adc1_tvalid_r),
        .m_valid        (pfb1_vld),
        .m_frame_start  (pfb1_fs),
        .m_frame_parity (pfb1_par),
        .m_t_idx        (pfb1_t),
        .m_z_re         (pfb1_zr),
        .m_z_im         (pfb1_zi)
    );

    wire               fft1_vld, fft1_last;
    wire [6:0]         fft1_q;
    wire signed [17:0] fft1_yr [0:7], fft1_yi [0:7];

    t510_fft1024_r2c #(.ROM_DIR(ROM_DIR)) u_fft_l1 (
        .clk            (rf_clk),
        .rst            (dsp_rst_rf),
        .s_valid        (pfb1_vld),
        .s_frame_start  (pfb1_fs),
        .s_frame_parity (pfb1_par),
        .s_t_idx        (pfb1_t),
        .s_z_re         (pfb1_zr),
        .s_z_im         (pfb1_zi),
        .m_valid        (fft1_vld),
        .m_frame_last   (fft1_last),
        .m_q_idx        (fft1_q),
        .m_y_re         (fft1_yr),
        .m_y_im         (fft1_yi)
    );

    // -------------------------------------------------------------------------
    // 3. 100GbE CMAC (CMACE4_X0Y0, RS-FEC, LPM ON, Golden Optical TX EQ)
    // -------------------------------------------------------------------------
    wire         rxusrclk2, gt_ref_clk_out;
    wire [3:0]   gt_powergoodout;
    wire         usr_tx_reset, usr_rx_reset;
    wire [511:0] rx_axis_tdata, tx_axis_tdata;
    wire [63:0]  rx_axis_tkeep, tx_axis_tkeep;
    wire         rx_axis_tvalid, rx_axis_tlast, rx_axis_tuser;
    wire         tx_axis_tvalid, tx_axis_tlast, tx_axis_tready;
    wire         stat_rx_aligned;

    reg [14:0] por_cnt   = 15'd0;
    (* DONT_TOUCH = "TRUE" *) reg sys_por_r = 1'b1;
    (* DONT_TOUCH = "TRUE" *) reg drp_por_r = 1'b1;
    always @(posedge SYS_CLK) begin
        if (!por_cnt[14]) por_cnt <= por_cnt + 15'd1;
        sys_por_r <= !por_cnt[14];
        drp_por_r <= !por_cnt[14];
    end

    reg stat_rx_aligned_r = 1'b0;
    always @(posedge txusrclk2) stat_rx_aligned_r <= stat_rx_aligned;

    always @(posedge txusrclk2) dp_reset <= usr_tx_reset || usr_rx_reset;

    t510_cmac_rsfec cmac (
        .gt_rxp_in                              (gt_rxp_in),
        .gt_rxn_in                              (gt_rxn_in),
        .gt_txp_out                             (gt_txp_out),
        .gt_txn_out                             (gt_txn_out),
        .gt_txusrclk2                           (txusrclk2),
        .gt_rxusrclk2                           (rxusrclk2),
        .gt_ref_clk_out                         (gt_ref_clk_out),
        .gt_powergoodout                        (gt_powergoodout),
        .gt_loopback_in                         (12'd0),
        .gtwiz_reset_tx_datapath                (1'b0),
        .gtwiz_reset_rx_datapath                (1'b0),
        .sys_reset                              (sys_por_r),
        .gt_ref_clk_p                           (gt_ref_clk_p),
        .gt_ref_clk_n                           (gt_ref_clk_n),
        .init_clk                               (SYS_CLK),
        // Golden GTY TX EQ + LPM ON (verified 300s 0-err on optical QSFP28)
        .gt_drpclk                              (SYS_CLK),
        .gt_eyescanreset                        (4'd0),
        .gt_eyescantrigger                      (4'd0),
        .gt_rxcdrhold                           (4'd0),
        .gt_rxpolarity                          (4'd0),
        .gt_rxrate                              (12'd0),
        .gt_txdiffctrl                          ({4{5'd20}}),
        .gt_txpolarity                          (4'd0),
        .gt_txinhibit                           (4'd0),
        .gt_txpippmen                           (4'd0),
        .gt_txpippmsel                          (4'd0),
        .gt_txpostcursor                        ({4{5'd16}}),
        .gt_txprbsforceerr                      (4'd0),
        .gt_txprecursor                         ({4{5'd0}}),
        .gt_eyescandataerror                    (),
        .gt_txbufstatus                         (),
        .gt_rxdfelpmreset                       (4'd0),
        .gt_rxlpmen                             (4'hF),
        .gt_rxprbscntreset                      (4'd0),
        .gt_rxprbserr                           (),
        .gt_rxprbssel                           (16'd0),
        .gt_rxresetdone                         (),
        .gt_txprbssel                           (16'd0),
        .gt_txresetdone                         (),
        .gt_rxbufstatus                         (),
        .gt_rxrecclkout                         (),
        .rx_clk                                 (txusrclk2),
        .core_rx_reset                          (1'b0),
        .core_tx_reset                          (1'b0),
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
        .core_drp_reset                         (drp_por_r),
        .drp_clk                                (SYS_CLK),
        .drp_addr                               (10'd0),
        .drp_di                                 (16'd0),
        .drp_en                                 (1'b0),
        .drp_we                                 (1'b0)
    );

    // Sync AXI control fields -> txusrclk2
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg        tx_en_m1     = 1'b0,  tx_en_sync    = 1'b0;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg        ext_pps_m1   = 1'b0,  ext_pps_sync  = 1'b0;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg        ext_clk_m1   = 1'b0,  ext_clk_sync  = 1'b0;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg        dst_ku5p_m1  = 1'b0,  dst_ku5p_sync = 1'b0;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg [15:0] epoch_m1     = 16'd1, epoch_sync    = 16'd1;

    always @(posedge txusrclk2) begin
        if (dp_reset) begin
            tx_en_m1     <= 1'b0;  tx_en_sync    <= 1'b0;
            ext_pps_m1   <= 1'b0;  ext_pps_sync  <= 1'b0;
            ext_clk_m1   <= 1'b0;  ext_clk_sync  <= 1'b0;
            dst_ku5p_m1  <= 1'b0;  dst_ku5p_sync <= 1'b0;
            epoch_m1     <= 16'd1; epoch_sync    <= 16'd1;
        end else begin
            tx_en_m1     <= r3_tx_en_axi;        tx_en_sync    <= tx_en_m1;
            ext_pps_m1   <= r4_ext_pps_en_axi;   ext_pps_sync  <= ext_pps_m1;
            ext_clk_m1   <= r4_ext_clk_lock_axi; ext_clk_sync  <= ext_clk_m1;
            dst_ku5p_m1  <= r4_dst_ku5p_axi;     dst_ku5p_sync <= dst_ku5p_m1;
            epoch_m1     <= r3_cfg_epoch_axi;    epoch_sync    <= epoch_m1;
        end
    end

    reg mux_enable_tx = 1'b0;
    always @(posedge txusrclk2) begin
        if (dp_reset) mux_enable_tx <= 1'b0;
        else          mux_enable_tx <= tx_en_sync && stat_rx_aligned_r;
    end

    // -------------------------------------------------------------------------
    // 4. 2-Line x 128-Resonator Phonon DDC + FAST_IQ Packer + 256b->512b Gearbox
    // -------------------------------------------------------------------------
    wire [255:0] ph_tdata;
    wire         ph_tlast, ph_tvalid, ph_tready;
    wire [15:0]  ph_pbytes;

    t510_phonon_2line_top #(
        .ROM_DIR      (ROM_DIR),
        .N_TIME_STEPS (4),
        .OUT_SHIFT    (12)
    ) u_phonon_2line (
        .rf_clk          (rf_clk),
        .rf_rst          (dsp_rst_rf),
        .rf_rst_req      (dsp_rst_rf),
        .acq_en          (tx_en_rf),
        .s0_pfb_valid    (fft0_vld),
        .s0_pfb_last     (fft0_last),
        .s0_pfb_q        (fft0_q),
        .s0_pfb_re       (fft0_yr),
        .s0_pfb_im       (fft0_yi),
        .s1_pfb_valid    (fft1_vld),
        .s1_pfb_last     (fft1_last),
        .s1_pfb_q        (fft1_q),
        .s1_pfb_re       (fft1_yr),
        .s1_pfb_im       (fft1_yi),
        .cfg_n_tones     (cfg_n_tones_rf),
        .cfg_dec_factor  (8'd3),
        .cfg_we          (cfg_we_rf && (cfg_ch_sel_rf[3:1] == 3'd0)),
        .cfg_line_sel    (cfg_ch_sel_rf[0]),
        .cfg_tone_sel    (cfg_slot_rf),
        .cfg_bin         (cfg_bin_rf),
        .cfg_step        (cfg_step_rf),
        .tx_clk          (txusrclk2),
        .tx_rst          (dp_reset),
        .tx_enable       (mux_enable_tx),
        .cfg_epoch       (epoch_sync),
        .ext_pps_en      (ext_pps_sync),
        .ext_pps_in      (1'b0),
        .ext_clk_locked  (ext_clk_sync),
        .m_axis_tdata    (ph_tdata),
        .m_axis_tlast    (ph_tlast),
        .m_axis_tvalid   (ph_tvalid),
        .m_payload_bytes (ph_pbytes),
        .m_axis_tready   (ph_tready),
        .stat_l0_pkts    (stat_l0_pkts),
        .stat_l1_pkts    (stat_l1_pkts),
        .stat_l0_drops   (stat_l0_drops),
        .stat_l1_drops   (stat_l1_drops),
        .stat_l0_sat     (stat_l0_sat),
        .stat_l1_sat     (stat_l1_sat)
    );

    // 256-bit -> 512-bit AXI-Stream Gearbox (registered output stage, zero combinational loop)
    reg          gb_have_lo   = 1'b0;
    reg [255:0]  gb_lo_data   = 256'd0;
    reg [15:0]   gb_lo_bytes  = 16'd0;

    reg          app_tx_tvalid_r    = 1'b0;
    reg [511:0]  app_tx_tdata_r     = 512'd0;
    reg [63:0]   app_tx_tkeep_r     = 64'd0;
    reg          app_tx_tlast_r     = 1'b0;
    reg [15:0]   app_tx_pay_bytes_r = 16'd0;

    wire         app_tx_tready;
    wire         out_can_accept = (!app_tx_tvalid_r) || app_tx_tready;
    assign       ph_tready      = out_can_accept;

    always @(posedge txusrclk2) begin
        if (dp_reset) begin
            gb_have_lo         <= 1'b0;
            gb_lo_data         <= 256'd0;
            gb_lo_bytes        <= 16'd0;
            app_tx_tvalid_r    <= 1'b0;
            app_tx_tdata_r     <= 512'd0;
            app_tx_tkeep_r     <= 64'd0;
            app_tx_tlast_r     <= 1'b0;
            app_tx_pay_bytes_r <= 16'd0;
        end else begin
            if (app_tx_tvalid_r && app_tx_tready) begin
                app_tx_tvalid_r <= 1'b0;
            end
            if (ph_tvalid && ph_tready) begin
                if (!gb_have_lo) begin
                    if (ph_tlast) begin
                        app_tx_tvalid_r    <= 1'b1;
                        app_tx_tdata_r     <= {256'd0, ph_tdata};
                        app_tx_tkeep_r     <= 64'h0000_0000_FFFF_FFFF;
                        app_tx_tlast_r     <= 1'b1;
                        app_tx_pay_bytes_r <= ph_pbytes;
                        gb_have_lo         <= 1'b0;
                    end else begin
                        gb_lo_data  <= ph_tdata;
                        gb_lo_bytes <= ph_pbytes;
                        gb_have_lo  <= 1'b1;
                    end
                end else begin
                    app_tx_tvalid_r    <= 1'b1;
                    app_tx_tdata_r     <= {ph_tdata, gb_lo_data};
                    app_tx_tkeep_r     <= 64'hFFFF_FFFF_FFFF_FFFF;
                    app_tx_tlast_r     <= ph_tlast;
                    app_tx_pay_bytes_r <= gb_lo_bytes;
                    gb_have_lo         <= 1'b0;
                end
            end
        end
    end

    // Packet-Mode Store-and-Forward 512-bit TX FIFO (eliminates 256->512 gearbox bubbles before CMAC TX!)
    wire [511:0] pkt_tx_tdata;
    wire [63:0]  pkt_tx_tkeep;
    wire         pkt_tx_tlast, pkt_tx_tvalid, pkt_tx_tready;
    wire [15:0]  pkt_tx_pay_bytes;

    xpm_fifo_axis #(
        .CDC_SYNC_STAGES     (2),
        .CLOCKING_MODE       ("common_clock"),
        .ECC_MODE            ("no_ecc"),
        .FIFO_DEPTH          (512),
        .FIFO_MEMORY_TYPE    ("block"),
        .PACKET_FIFO         ("true"),
        .PROG_EMPTY_THRESH   (10),
        .PROG_FULL_THRESH    (480),
        .RD_DATA_COUNT_WIDTH (10),
        .RELATED_CLOCKS      (0),
        .SIM_ASSERT_CHK      (0),
        .TDATA_WIDTH         (512),
        .TDEST_WIDTH         (1),
        .TID_WIDTH           (1),
        .TUSER_WIDTH         (16),
        .USE_ADV_FEATURES    ("0000"),
        .WR_DATA_COUNT_WIDTH (10)
    ) u_tx_pkt_fifo (
        .s_aclk             (txusrclk2),
        .s_aresetn          (!dp_reset),
        .s_axis_tdata       (app_tx_tdata_r),
        .s_axis_tkeep       (app_tx_tkeep_r),
        .s_axis_tstrb       (app_tx_tkeep_r),
        .s_axis_tlast       (app_tx_tlast_r),
        .s_axis_tvalid      (app_tx_tvalid_r),
        .s_axis_tready      (app_tx_tready),
        .s_axis_tid         (1'b0),
        .s_axis_tdest       (1'b0),
        .s_axis_tuser       (app_tx_pay_bytes_r),
        .m_aclk             (txusrclk2),
        .m_axis_tdata       (pkt_tx_tdata),
        .m_axis_tkeep       (pkt_tx_tkeep),
        .m_axis_tstrb       (),
        .m_axis_tlast       (pkt_tx_tlast),
        .m_axis_tvalid      (pkt_tx_tvalid),
        .m_axis_tready      (pkt_tx_tready),
        .m_axis_tid         (),
        .m_axis_tdest       (),
        .m_axis_tuser       (pkt_tx_pay_bytes),
        .injectdbiterr_axis (1'b0),
        .injectsbiterr_axis (1'b0),
        .prog_empty_axis    (),
        .prog_full_axis     (),
        .rd_data_count_axis (),
        .wr_data_count_axis (),
        .almost_empty_axis  (),
        .almost_full_axis   (),
        .dbiterr_axis       (),
        .sbiterr_axis       ()
    );

    // -------------------------------------------------------------------------
    // 5. 100GbE UDP/ARP Shell (Host Debug or KU5P Direct)
    // -------------------------------------------------------------------------
    localparam logic [47:0] FPGA_MAC       = 48'h02_AF_51_00_00_11;
    localparam logic [31:0] FPGA_IP_HOST   = 32'h0A_64_01_0B; // 10.100.1.11
    localparam logic [31:0] FPGA_IP_KU5P   = 32'h0A_64_00_0B; // 10.100.0.11
    localparam logic [15:0] FPGA_PORT      = 16'd40001;
    localparam logic [47:0] HOST_MAC       = 48'h10_70_FD_1E_2A_BF;
    localparam logic [31:0] HOST_IP        = 32'h0A_64_01_01; // 10.100.1.1
    localparam logic [47:0] KU5P_MAC       = 48'h02_AF_00_00_00_06;
    localparam logic [31:0] KU5P_IP        = 32'h0A_64_00_06; // 10.100.0.6
    localparam logic [15:0] HOST_PORT      = 16'd40001;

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
        .cfg_local_ip         (dst_ku5p_sync ? FPGA_IP_KU5P : FPGA_IP_HOST),
        .cfg_local_port       (FPGA_PORT),
        .cfg_static_dst_mac   (dst_ku5p_sync ? KU5P_MAC : HOST_MAC),
        .cfg_static_dst_ip    (dst_ku5p_sync ? KU5P_IP  : HOST_IP),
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
        .app_tx_tdata         (pkt_tx_tdata),
        .app_tx_tkeep         (pkt_tx_tkeep),
        .app_tx_tlast         (pkt_tx_tlast),
        .app_tx_tvalid        (pkt_tx_tvalid),
        .app_tx_tready        (pkt_tx_tready),
        .app_tx_payload_bytes (pkt_tx_pay_bytes),
        .app_tx_dst_mac       (app_rx_peer_mac),
        .app_tx_dst_ip        (app_rx_peer_ip),
        .app_tx_dst_port      (app_rx_peer_port),
        .app_tx_dst_ip_sum17  (app_rx_peer_ip_sum17),
        .stat_udp_tx_frames   (cmac_tx_udp_pkts)
    );

    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg [1:0] qsfp_sb_m1 = 2'b11, qsfp_sb_tx = 2'b11;
    always @(posedge txusrclk2) begin
        qsfp_sb_m1 <= {qsfp_0_intl, qsfp_0_modprsl};
        qsfp_sb_tx <= qsfp_sb_m1;
    end
    reg [31:0] cmac_stat_tx = 32'd0;
    always @(posedge txusrclk2) begin
        cmac_stat_tx <= {27'd0, qsfp_sb_tx, !usr_rx_reset, !usr_tx_reset, stat_rx_aligned_r};
    end
    assign cmac_stat_word = cmac_stat_tx;

    reg [25:0] hb_cnt = 26'd0;
    always @(posedge SYS_CLK) hb_cnt <= hb_cnt + 26'd1;

    assign led[0] = led_dac_active;
    assign led[1] = stat_rx_aligned_r;
    assign led[2] = r3_tx_en_axi;
    assign led[3] = hb_cnt[25];
endmodule
`default_nettype wire
