`timescale 1ns / 1ps
`default_nettype none
// Stage R4 Top-Level (AF510004): MicroPhase T510 (xczu47dr-ffve1156-2-i)
// 8 RF Channels (ADC0..ADC7, 3.072 GSPS) x 2x-Oversampled 2048-pt Coarse PFB (3.000 MSPS)
// + 8 x 1,000-Resonator TDM Fine DDC (8,000 Resonators @ 10.000 kHz)
// -> Store-and-Forward 8-Channel Round-Robin CDC + ICD v1.2 Packer -> 100GbE CMAC (80,000 pps / 5.17 Gbps)
module t510_board_r4_top #(
    parameter string ROM_DIR = "rtl/r3_rom"
) (
    // 50 MHz PL system clock (Bank 89 E10, CMAC init_clk)
    input  wire         SYS_CLK,

    // RFDC external RF & clock ports (All 4 ADC tiles = 8 ADCs, 3 DAC tiles)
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
    input  wire         vin1_23_0_v_n,
    input  wire         vin1_23_0_v_p,
    input  wire         vin2_01_0_v_n,
    input  wire         vin2_01_0_v_p,
    input  wire         vin2_23_0_v_n,
    input  wire         vin2_23_0_v_p,
    input  wire         vin3_01_0_v_n,
    input  wire         vin3_01_0_v_p,
    input  wire         vin3_23_0_v_n,
    input  wire         vin3_23_0_v_p,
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
    // 1. Block Design: PS + 8-ADC RFDC + Stage R4 CSR/DAC/ADC Engine
    // -------------------------------------------------------------------------
    wire         rf_clk_raw;
    wire         rf_clk;
    wire         rf_rstn;
    wire [127:0] adc_tdata [0:7];
    wire         adc_tvalid[0:7];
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

    wire [63:0]  stat_r4_tx_packets;
    wire [31:0]  stat_r4_fifo_drops;
    wire [31:0]  stat_r4_pps_sec;
    wire [31:0]  cmac_stat_word;
    wire [31:0]  cmac_tx_udp_pkts;

    t510_rfdc_r4_bd_wrapper u_bd (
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
        .vin1_23_0_v_n       (vin1_23_0_v_n),
        .vin1_23_0_v_p       (vin1_23_0_v_p),
        .vin2_01_0_v_n       (vin2_01_0_v_n),
        .vin2_01_0_v_p       (vin2_01_0_v_p),
        .vin2_23_0_v_n       (vin2_23_0_v_n),
        .vin2_23_0_v_p       (vin2_23_0_v_p),
        .vin3_01_0_v_n       (vin3_01_0_v_n),
        .vin3_01_0_v_p       (vin3_01_0_v_p),
        .vin3_23_0_v_n       (vin3_23_0_v_n),
        .vin3_23_0_v_p       (vin3_23_0_v_p),
        .vout00_0_v_n        (vout00_0_v_n),
        .vout00_0_v_p        (vout00_0_v_p),
        .vout02_0_v_n        (vout02_0_v_n),
        .vout02_0_v_p        (vout02_0_v_p),
        .vout10_0_v_n        (vout10_0_v_n),
        .vout10_0_v_p        (vout10_0_v_p),
        .vout20_0_v_n        (vout20_0_v_n),
        .vout20_0_v_p        (vout20_0_v_p),
        .rf_clk_raw          (rf_clk_raw),
        .rf_clk_out          (rf_clk),
        .rf_rstn_out         (rf_rstn),
        .adc0_tdata_out      (adc_tdata[0]),
        .adc0_tvalid_out     (adc_tvalid[0]),
        .adc1_tdata_out      (adc_tdata[1]),
        .adc1_tvalid_out     (adc_tvalid[1]),
        .adc2_tdata          (adc_tdata[2]),
        .adc2_tvalid         (adc_tvalid[2]),
        .adc3_tdata          (adc_tdata[3]),
        .adc3_tvalid         (adc_tvalid[3]),
        .adc4_tdata          (adc_tdata[4]),
        .adc4_tvalid         (adc_tvalid[4]),
        .adc5_tdata          (adc_tdata[5]),
        .adc5_tvalid         (adc_tvalid[5]),
        .adc6_tdata          (adc_tdata[6]),
        .adc6_tvalid         (adc_tvalid[6]),
        .adc7_tdata          (adc_tdata[7]),
        .adc7_tvalid         (adc_tvalid[7]),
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
        .r3_tx_pkts_in       (stat_r4_tx_packets[31:0]),
        .r3_fifo_drops_in    (stat_r4_fifo_drops),
        .cmac_stat_in        (cmac_stat_word),
        .cmac_tx_udp_in      (cmac_tx_udp_pkts),
        .r4_pps_sec_in       (stat_r4_pps_sec)
    );

    // -------------------------------------------------------------------------
    // 2. Stage R4 8-Channel Parallel DSP Array (rf_clk = 384 MHz)
    //    8 x (2x-Oversampled 2048-pt PFB -> 1024-pt R2C FFT -> 1000-Res TDM DDC)
    // -------------------------------------------------------------------------
    wire dsp_rst_rf = (!rf_rstn) || r3_dsp_rst_rf;

    // Synchronize r4_ch_mask_axi & r3_tx_en_axi into rf_clk for staggered BUFGCE soft-start + unified synchronous acquisition
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg [7:0] ch_mask_rf_m1 = 8'h00, ch_mask_rf = 8'h00;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg       tx_en_rf_m1   = 1'b0,  tx_en_rf   = 1'b0;
    always @(posedge rf_clk) begin
        if (!rf_rstn) begin
            ch_mask_rf_m1 <= 8'h00;
            ch_mask_rf    <= 8'h00;
            tx_en_rf_m1   <= 1'b0;
            tx_en_rf      <= 1'b0;
        end else begin
            ch_mask_rf_m1 <= r4_ch_mask_axi;
            ch_mask_rf    <= ch_mask_rf_m1;
            tx_en_rf_m1   <= r3_tx_en_axi;
            tx_en_rf      <= tx_en_rf_m1;
        end
    end

    wire [7:0]       rf_clk_ch_all;
    wire [7:0]       dsp_rst_ch_all;
    wire [7:0]       dsp_rst_s1_all;
    wire [7:0]       tod_tvalid_all;
    wire [7:0]       tod_tlast_all;
    wire [8*512-1:0] tod_tdata_all;

    genvar ch;
    generate
        for (ch = 0; ch < 8; ch = ch + 1) begin : g_rf_ch
            // Per-channel BUFGCE clock gate (parallel to bufg_rf, zero cascade skew, 0 W when disabled)
            reg        ch_ce_q    = 1'b0;
            reg [3:0]  ch_rst_cnt = 4'd0;
            reg [2:0]  ch_off_cnt = 3'd0;
            reg        ch_run_q   = 1'b0;
            wire       rf_clk_ch;

            always @(posedge rf_clk) begin
                if (dsp_rst_rf) begin
                    ch_ce_q    <= 1'b0;
                    ch_rst_cnt <= 4'd0;
                    ch_off_cnt <= 3'd0;
                    ch_run_q   <= 1'b0;
                end else if (ch_mask_rf[ch]) begin
                    ch_ce_q    <= 1'b1;
                    ch_off_cnt <= 3'd0;
                    if (ch_rst_cnt != 4'hF) begin
                        ch_rst_cnt <= ch_rst_cnt + 4'd1;
                        ch_run_q   <= 1'b0;
                    end else begin
                        ch_run_q   <= 1'b1;
                    end
                end else begin
                    ch_rst_cnt <= 4'd0;
                    ch_run_q   <= 1'b0;
                    if (ch_ce_q) begin
                        if (ch_off_cnt != 3'h7)
                            ch_off_cnt <= ch_off_cnt + 3'd1;
                        else
                            ch_ce_q <= 1'b0;
                    end
                end
            end

            BUFGCE #(.CE_TYPE("SYNC")) u_bufgce_ch (
                .I  (rf_clk_raw),
                .CE (ch_ce_q),
                .O  (rf_clk_ch)
            );

            // 2-stage per-channel relay registers to break die-wide ctrl/reset/cfg flight time
            // (bufg_rf is protected by DONT_TOUCH and shares CLOCK_DELAY_GROUP grp_rf_clk with u_bufgce_ch)
            reg         dsp_rst_s1    = 1'b1;
            (* max_fanout = 32 *) reg dsp_rst_ch = 1'b1;
            reg         acq_en_s1     = 1'b0, acq_en_ch     = 1'b0;
            reg [127:0] adc_tdata_s1  = 128'd0, adc_tdata_ch  = 128'd0;
            reg         adc_tvalid_s1 = 1'b0,   adc_tvalid_ch = 1'b0;
            reg         cfg_we_s1     = 1'b0, cfg_we_ch     = 1'b0;
            reg [2:0]   cfg_lane_s1   = 3'd0, cfg_lane_ch   = 3'd0;
            reg [6:0]   cfg_slot_s1   = 7'd0, cfg_slot_ch   = 7'd0;
            reg [9:0]   cfg_bin_s1    = 10'd0, cfg_bin_ch    = 10'd0;
            reg [23:0]  cfg_step_s1   = 24'd0, cfg_step_ch   = 24'd0;

            always @(posedge rf_clk) begin
                dsp_rst_s1    <= dsp_rst_rf || (!ch_run_q);
                acq_en_s1     <= tx_en_rf && ch_run_q;
                adc_tdata_s1  <= adc_tdata[ch];
                adc_tvalid_s1 <= adc_tvalid[ch];
                cfg_we_s1     <= cfg_we_rf && ((cfg_ch_sel_rf == 4'hF) || (cfg_ch_sel_rf == ch[3:0]));
                cfg_lane_s1   <= cfg_lane_rf;
                cfg_slot_s1   <= cfg_slot_rf;
                cfg_bin_s1    <= cfg_bin_rf;
                cfg_step_s1   <= cfg_step_rf;
            end
            always @(posedge rf_clk_ch) begin
                dsp_rst_ch    <= dsp_rst_s1;
                acq_en_ch     <= acq_en_s1;
                adc_tdata_ch  <= adc_tdata_s1;
                adc_tvalid_ch <= adc_tvalid_s1;
                cfg_we_ch     <= cfg_we_s1;
                cfg_lane_ch   <= cfg_lane_s1;
                cfg_slot_ch   <= cfg_slot_s1;
                cfg_bin_ch    <= cfg_bin_s1;
                cfg_step_ch   <= cfg_step_s1;
            end

            wire               pfb_vld, pfb_fs, pfb_par;
            wire [6:0]         pfb_t;
            wire signed [15:0] pfb_zr [0:7], pfb_zi [0:7];

            t510_pfb2048_2x_fir #(.ROM_DIR(ROM_DIR)) u_pfb (
                .clk            (rf_clk_ch),
                .rst            (dsp_rst_ch),
                .s_adc_tdata    (adc_tdata_ch),
                .s_adc_tvalid   (adc_tvalid_ch),
                .m_valid        (pfb_vld),
                .m_frame_start  (pfb_fs),
                .m_frame_parity (pfb_par),
                .m_t_idx        (pfb_t),
                .m_z_re         (pfb_zr),
                .m_z_im         (pfb_zi)
            );

            wire               fft_vld, fft_last;
            wire [6:0]         fft_q;
            wire signed [17:0] fft_yr [0:7], fft_yi [0:7];

            t510_fft1024_r2c #(.ROM_DIR(ROM_DIR)) u_fft (
                .clk            (rf_clk_ch),
                .rst            (dsp_rst_ch),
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

            wire [511:0] tod_tdata_c;
            wire         tod_tvalid_c, tod_tlast_c;

            t510_ddc1000_tdm #(.ROM_DIR(ROM_DIR)) u_ddc (
                .clk          (rf_clk_ch),
                .rst          (dsp_rst_ch),
                .acq_en       (acq_en_ch),
                .s_pfb_valid  (fft_vld),
                .s_pfb_last   (fft_last),
                .s_pfb_q      (fft_q),
                .s_pfb_re     (fft_yr),
                .s_pfb_im     (fft_yi),
                .cfg_we       (cfg_we_ch),
                .cfg_lane     (cfg_lane_ch),
                .cfg_slot     (cfg_slot_ch),
                .cfg_bin      (cfg_bin_ch),
                .cfg_step     (cfg_step_ch),
                .m_tod_tdata  (tod_tdata_c),
                .m_tod_tvalid (tod_tvalid_c),
                .m_tod_tlast  (tod_tlast_c)
            );

            assign rf_clk_ch_all[ch]            = rf_clk_ch;
            assign dsp_rst_ch_all[ch]           = dsp_rst_ch;
            assign dsp_rst_s1_all[ch]           = dsp_rst_s1;
            assign tod_tdata_all[ch*512 +: 512] = tod_tdata_c;
            assign tod_tvalid_all[ch]           = tod_tvalid_c;
            assign tod_tlast_all[ch]            = tod_tlast_c;
        end
    endgenerate

    // -------------------------------------------------------------------------
    // 3. 100GbE CMAC (CMACE4_X0Y0, RS-FEC) + 8-Channel Store-and-Forward ICD v1.2 Mux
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

    (* max_fanout = 32 *) reg dp_reset = 1'b1;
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
        .sys_reset                              (sys_por),
        .gt_ref_clk_p                           (gt_ref_clk_p),
        .gt_ref_clk_n                           (gt_ref_clk_n),
        .init_clk                               (SYS_CLK),
        // Golden GTY TX EQ verified 30s 0-err on optical QSFP28 (cx-t510-gty-tune-20261214-01)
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
        .gt_rxlpmen                             (4'd0),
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
        .core_drp_reset                         (sys_por),
        .drp_clk                                (SYS_CLK),
        .drp_addr                               (10'd0),
        .drp_di                                 (16'd0),
        .drp_en                                 (1'b0),
        .drp_we                                 (1'b0)
    );

    // Sync AXI control fields -> txusrclk2
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg        tx_en_m1     = 1'b0, tx_en_sync     = 1'b0;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg        ext_pps_m1   = 1'b0, ext_pps_sync   = 1'b0;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg        ext_clk_m1   = 1'b0, ext_clk_sync   = 1'b0;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg        dst_ku5p_m1  = 1'b0, dst_ku5p_sync  = 1'b0;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg [7:0]  ch_mask_m1   = 8'hFF, ch_mask_sync  = 8'hFF;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg [15:0] epoch_m1     = 16'd1, epoch_sync    = 16'd1;

    always @(posedge txusrclk2) begin
        if (dp_reset) begin
            tx_en_m1     <= 1'b0;  tx_en_sync   <= 1'b0;
            ext_pps_m1   <= 1'b0;  ext_pps_sync <= 1'b0;
            ext_clk_m1   <= 1'b0;  ext_clk_sync <= 1'b0;
            dst_ku5p_m1  <= 1'b0;  dst_ku5p_sync <= 1'b0;
            ch_mask_m1   <= 8'hFF; ch_mask_sync <= 8'hFF;
            epoch_m1     <= 16'd1; epoch_sync   <= 16'd1;
        end else begin
            tx_en_m1     <= r3_tx_en_axi;        tx_en_sync   <= tx_en_m1;
            ext_pps_m1   <= r4_ext_pps_en_axi;   ext_pps_sync <= ext_pps_m1;
            ext_clk_m1   <= r4_ext_clk_lock_axi; ext_clk_sync <= ext_clk_m1;
            dst_ku5p_m1  <= r4_dst_ku5p_axi;     dst_ku5p_sync <= dst_ku5p_m1;
            ch_mask_m1   <= r4_ch_mask_axi;      ch_mask_sync <= ch_mask_m1;
            epoch_m1     <= r3_cfg_epoch_axi;    epoch_sync   <= epoch_m1;
        end
    end

    wire [511:0] app_tx_tdata;
    wire [63:0]  app_tx_tkeep;
    wire         app_tx_tlast, app_tx_tvalid, app_tx_tready;
    wire [15:0]  app_tx_pay_bytes;

    // Register mux enable cleanly in txusrclk2 (eliminates combinational CDC-10 before synchronizers)
    reg mux_enable_tx = 1'b0;
    always @(posedge txusrclk2) begin
        if (dp_reset) mux_enable_tx <= 1'b0;
        else          mux_enable_tx <= tx_en_sync && stat_rx_aligned_r;
    end

    t510_r4_icd_mux8 #(
        .N_CH       (8),
        .STREAM_ID  (16'h0000),
        .RF_CH_BASE (8'd0)
    ) u_mux8 (
        .ch_rf_clk       (rf_clk_ch_all),
        .ch_rf_rst       (dsp_rst_ch_all),
        .ch_rst_req      (dsp_rst_s1_all),
        .rf_rst          (dsp_rst_rf),
        .s_tod_tvalid    (tod_tvalid_all),
        .s_tod_tlast     (tod_tlast_all),
        .s_tod_tdata     (tod_tdata_all),
        .tx_clk          (txusrclk2),
        .tx_rst          (dp_reset),
        .enable          (mux_enable_tx),
        .ch_enable_mask  (ch_mask_sync),
        .cfg_epoch       (epoch_sync),
        .ext_pps_en      (ext_pps_sync),
        .ext_pps_in      (1'b0), // Free-run 10 kHz 1-sec tick until external 1 PPS SMA is attached
        .ext_clk_locked  (ext_clk_sync),
        .m_axis_tdata    (app_tx_tdata),
        .m_axis_tkeep    (app_tx_tkeep),
        .m_axis_tlast    (app_tx_tlast),
        .m_axis_tvalid   (app_tx_tvalid),
        .m_payload_bytes (app_tx_pay_bytes),
        .m_axis_tready   (app_tx_tready),
        .stat_tx_packets (stat_r4_tx_packets),
        .stat_fifo_drops (stat_r4_fifo_drops),
        .stat_pps_sec    (stat_r4_pps_sec)
    );

    localparam logic [47:0] FPGA_MAC       = 48'h02_AF_51_00_00_11;
    localparam logic [31:0] FPGA_IP_HOST   = 32'h0A_64_01_0B; // 10.100.1.11 (A1 host-debug subnet)
    localparam logic [31:0] FPGA_IP_KU5P   = 32'h0A_64_00_0B; // 10.100.0.11 (A2/A3 KU5P-direct subnet)
    localparam logic [15:0] FPGA_PORT      = 16'd40001;
    localparam logic [47:0] HOST_MAC       = 48'h10_70_FD_1E_2A_BF;
    localparam logic [31:0] HOST_IP        = 32'h0A_64_01_01; // 10.100.1.1 (Ubuntu 81 enp23s0f1np1)
    localparam logic [47:0] KU5P_MAC       = 48'h02_AF_00_00_00_06;
    localparam logic [31:0] KU5P_IP        = 32'h0A_64_00_06; // 10.100.0.6 (KU5P AF000014 direct)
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
    assign led[2] = r3_tx_en_axi;
    assign led[3] = hb_cnt[25];
endmodule
`default_nettype wire
