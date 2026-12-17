`timescale 1ns / 1ps
`default_nettype none
// Stage R4 True 8T8R RFDC Engine (AF510008): MicroPhase T510 (xczu47dr-ffve1156-2-i)
// 8 Independent Physical DAC Waveform RAMs (8 x 64 KB = 512 KB in URAM288, 2048 x 256-bit/ch)
// + Per-channel DAC enable & CW mask + Paged AXI read/write with CDC timeout guard
// + Preserves verified 8-ch low-power RX control, ADC0/1 debug capture BRAM, and 100GbE telemetry
//
// Register Map (base 0x8008_0000, 512 KB window):
//   0x00000: CTRL        [0]=dac_play_en, [1]=cap_arm, [2]=dac_dc_cw_en (global legacy OR),
//                        [3]=r3_tx_en, [4]=r3_dsp_rst, [5]=ext_pps_en, [6]=ext_clk_lock,
//                        [7]=dst_ku5p, [15:8]=r4_ch_mask (RX BUFGCE soft-start),
//                        [31:16]=cfg_epoch (0->1)
//   0x00004: STATUS      [0]=cap_done, [1]=cap_busy, [2]=dac_ram_cdc_timeout (W1C via bit 2),
//                        [15:8]=dac_active_mask_rf, [31:16]=cap_count
//   0x00008: RFCLK       measured rf_clk cycles per 100 ms (38,400,000 = 384 MHz)
//   0x0000C: VERSION     32'hAF51_0007
//   0x00010: R3_CFG_ADDR [9:0]=res_idx (0..999), [25:16]=bin_idx (0..1023), [29:26]=ch_sel (0..7, 0xF=all)
//   0x00014: R3_CFG_STEP [23:0]=nco_step (write pulses live resonator config update)
//   0x00020: R3_STAT_PKT r3_tx_packets[31:0]
//   0x00024: R3_STAT_DRP r3_fifo_drops[31:0]
//   0x00028: CMAC_STAT   [0]=rx_aligned, [1]=!usr_tx_reset, [2]=!usr_rx_reset, [3]=qsfp_modprsl, [4]=qsfp_intl
//   0x0002C: CMAC_TX_UDP cmac_tx_udp_pkts[31:0]
//   0x00030: R4_PPS_SEC  r4_pps_sec[31:0]
//   0x00034: DAC_CTRL    [7:0]=dac_ch_mask (per-channel TX enable, default 0x00 for safe soft-start),
//                        [15:8]=dac_cw_mask (per-channel DC CW test tone enable)
//   0x00038: DAC_BANK    [2:0]=dac_bank_sel (0..7, selects channel mapped to 0x10000..0x1FFFF)
//   0x0003C: CAP_INFO    32'h0808_0001 (8 TX, 8 RX, 64 KB/ch independent URAM)
//   0x00040: CFG_WR_CNT  committed rf_clk cfg_we_out pulse count (readback verification)
//   0x00044: DAC_RD_IDX  live dac_rd_addr[10:0] sampled into AXI domain
//   0x10000..0x1FFFF:    Paged DAC waveform URAM window (64 KB for channel DAC_BANK[2:0])
//   0x20000..0x2FFFF:    Legacy DAC1 waveform URAM window (64 KB, always channel 1)
//   0x40000..0x5FFFF:    ADC0 capture BRAM (128 KB)
//   0x60000..0x7FFFF:    ADC1 capture BRAM (128 KB)
module t510_rfdc_r4_8t8r_engine #(
    parameter integer WINDOW_CYCLES = 10000000
) (
    input  wire         s_axi_aclk,
    input  wire         s_axi_aresetn,
    input  wire [18:0]  s_axi_awaddr,
    input  wire         s_axi_awvalid,
    output reg          s_axi_awready,
    input  wire [31:0]  s_axi_wdata,
    input  wire [3:0]   s_axi_wstrb,
    input  wire         s_axi_wvalid,
    output reg          s_axi_wready,
    output wire [1:0]   s_axi_bresp,
    output reg          s_axi_bvalid,
    input  wire         s_axi_bready,
    input  wire [18:0]  s_axi_araddr,
    input  wire         s_axi_arvalid,
    output reg          s_axi_arready,
    output reg  [31:0]  s_axi_rdata,
    output wire [1:0]   s_axi_rresp,
    output reg          s_axi_rvalid,
    input  wire         s_axi_rready,

    input  wire         rf_clk,
    input  wire         rf_rstn,
    output reg  [255:0] m_dac0_tdata,
    output wire         m_dac0_tvalid,
    input  wire         m_dac0_tready,
    output reg  [255:0] m_dac1_tdata,
    output wire         m_dac1_tvalid,
    input  wire         m_dac1_tready,
    output reg  [255:0] m_dac2_tdata,
    output wire         m_dac2_tvalid,
    input  wire         m_dac2_tready,
    output reg  [255:0] m_dac3_tdata,
    output wire         m_dac3_tvalid,
    input  wire         m_dac3_tready,
    output reg  [255:0] m_dac4_tdata,
    output wire         m_dac4_tvalid,
    input  wire         m_dac4_tready,
    output reg  [255:0] m_dac5_tdata,
    output wire         m_dac5_tvalid,
    input  wire         m_dac5_tready,
    output reg  [255:0] m_dac6_tdata,
    output wire         m_dac6_tvalid,
    input  wire         m_dac6_tready,
    output reg  [255:0] m_dac7_tdata,
    output wire         m_dac7_tvalid,
    input  wire         m_dac7_tready,

    input  wire [127:0] s_adc0_tdata,
    input  wire         s_adc0_tvalid,
    output wire         s_adc0_tready,
    input  wire [127:0] s_adc1_tdata,
    input  wire         s_adc1_tvalid,
    output wire         s_adc1_tready,

    // Exported to Stage R4 DSP & 100GbE shell
    output wire         rf_clk_out,
    output wire         rf_rstn_out,
    output wire [127:0] adc0_tdata_out,
    output wire         adc0_tvalid_out,
    output wire [127:0] adc1_tdata_out,
    output wire         adc1_tvalid_out,
    output wire         r3_tx_en_out,
    output wire         r3_dsp_rst_out,
    output wire [15:0]  r3_cfg_epoch_out,
    output wire [31:0]  window_limit_out,
    output wire [7:0]   r4_ch_mask_out,
    output wire         r4_ext_pps_en_out,
    output wire         r4_ext_clk_lock_out,
    output wire         r4_dst_ku5p_out,
    output reg          cfg_we_out,
    output reg  [3:0]   cfg_ch_sel_out,
    output reg  [2:0]   cfg_lane_out,
    output reg  [6:0]   cfg_slot_out,
    output reg  [9:0]   cfg_bin_out,
    output reg  [23:0]  cfg_step_out,

    // Status from Stage R4 Mux8 & CMAC, registered in status_tx_clk.
    input  wire         status_tx_clk,
    input  wire [31:0]  r3_tx_pkts_in,
    input  wire [31:0]  r3_fifo_drops_in,
    input  wire [31:0]  cmac_stat_in,
    input  wire [31:0]  cmac_tx_udp_in,
    input  wire [31:0]  r4_pps_sec_in,
    input  wire         align_lost_sticky_in = 1'b0,
    input  wire [15:0]  align_lost_cnt_in    = 16'd0,
    input  wire [31:0]  fault_first_sidx_in  = 32'd0,
    input  wire         fault_sidx_valid_in  = 1'b0,
    input  wire         dp_reset_in          = 1'b0,
    input  wire [31:0]  rx_fec_corr_in       = 32'd0,
    input  wire [31:0]  rx_fec_uncorr_in     = 32'd0,
    input  wire [31:0]  rx_diag_stat_in      = 32'd0,
    input  wire [31:0]  align_lost_max_cyc_in= 32'd0,
    output wire [31:0]  gt_eq_ctrl_out,

    output wire         led_dac_active,
    output wire         led_cap_done
);
    assign s_axi_bresp   = 2'b00;
    assign s_axi_rresp   = 2'b00;
    assign m_dac0_tvalid = 1'b1;
    assign m_dac1_tvalid = 1'b1;
    assign m_dac2_tvalid = 1'b1;
    assign m_dac3_tvalid = 1'b1;
    assign m_dac4_tvalid = 1'b1;
    assign m_dac5_tvalid = 1'b1;
    assign m_dac6_tvalid = 1'b1;
    assign m_dac7_tvalid = 1'b1;
    assign s_adc0_tready = 1'b1;
    assign s_adc1_tready = 1'b1;

    assign rf_clk_out      = rf_clk;
    assign rf_rstn_out     = rf_rstn;
    assign adc0_tdata_out  = s_adc0_tdata;
    assign adc0_tvalid_out = s_adc0_tvalid;
    assign adc1_tdata_out  = s_adc1_tdata;
    assign adc1_tvalid_out = s_adc1_tvalid;

    // -------------------------------------------------------------------------
    // 1. 100 ms rf_clk frequency meter
    // -------------------------------------------------------------------------
    reg [31:0] sys_timer = 32'd0;
    wire       sample_win = (sys_timer == WINDOW_CYCLES - 1);
    always @(posedge s_axi_aclk) begin
        if (!s_axi_aresetn) sys_timer <= 32'd0;
        else if (sample_win) sys_timer <= 32'd0;
        else sys_timer <= sys_timer + 32'd1;
    end

    wire [31:0] rfclk_counts;
    af_refclk_meter meter_rfclk (
        .sample_clk   (s_axi_aclk),
        .measured_clk (rf_clk),
        .sample       (sample_win),
        .delta        (rfclk_counts)
    );

    // -------------------------------------------------------------------------
    // 2. Control & Config Registers (AXI-Lite domain)
    // -------------------------------------------------------------------------
    reg [31:0] reg_ctrl      = 32'd0;
    reg [31:0] reg_window_limit = 32'd0;
    reg [31:0] reg_gt_eq_ctrl   = 32'd0;
    assign window_limit_out = reg_window_limit;
    assign gt_eq_ctrl_out    = reg_gt_eq_ctrl;
    reg [31:0] reg_cfg_addr  = 32'd0;
    reg [31:0] reg_cfg_step  = 32'd0;
    reg [15:0] reg_dac_ctrl  = 16'd0; // [7:0]=dac_ch_mask, [15:8]=dac_cw_mask
    reg [2:0]  reg_dac_bank  = 3'd0;
    reg        cfg_tog_axi   = 1'b0;
    reg [15:0] cap_count_axi = 16'd0;
    reg        cdc_to_sticky = 1'b0;

    assign r3_tx_en_out        = reg_ctrl[3];
    assign r3_cfg_epoch_out    = (reg_ctrl[31:16] == 16'd0) ? 16'd1 : reg_ctrl[31:16];
    assign r4_ch_mask_out      = reg_ctrl[15:8];
    assign r4_ext_pps_en_out   = reg_ctrl[5];
    assign r4_ext_clk_lock_out = reg_ctrl[6];
    assign r4_dst_ku5p_out     = reg_ctrl[7];

    // Sync CTRL, DAC_CTRL & cfg_tog -> rf_clk
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg [4:0]  ctrl_m1 = 5'd0, ctrl_rf = 5'd0;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg [15:0] dac_ctrl_m1 = 16'd0, dac_ctrl_rf = 16'd0;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg        cfg_t1 = 1'b0, cfg_t2 = 1'b0, cfg_t3 = 1'b0;
    reg        cap_arm_prev_rf = 1'b0;
    reg [31:0] cfg_wr_cnt_rf   = 32'd0;

    always @(posedge rf_clk) begin
        if (!rf_rstn) begin
            ctrl_m1         <= 5'd0;
            ctrl_rf         <= 5'd0;
            dac_ctrl_m1     <= 16'd0;
            dac_ctrl_rf     <= 16'd0;
            cap_arm_prev_rf <= 1'b0;
            cfg_t1          <= 1'b0;
            cfg_t2          <= 1'b0;
            cfg_t3          <= 1'b0;
            cfg_we_out      <= 1'b0;
            cfg_lane_out    <= 3'd0;
            cfg_slot_out    <= 7'd0;
            cfg_bin_out     <= 10'd0;
            cfg_step_out    <= 24'd0;
            cfg_ch_sel_out  <= 4'hF;
            cfg_wr_cnt_rf   <= 32'd0;
        end else begin
            ctrl_m1         <= reg_ctrl[4:0];
            ctrl_rf         <= ctrl_m1;
            dac_ctrl_m1     <= reg_dac_ctrl;
            dac_ctrl_rf     <= dac_ctrl_m1;
            cap_arm_prev_rf <= ctrl_rf[1];
            cfg_t1          <= cfg_tog_axi;
            cfg_t2          <= cfg_t1;
            cfg_t3          <= cfg_t2;
            cfg_we_out      <= (cfg_t2 ^ cfg_t3);
            if (cfg_t2 ^ cfg_t3) begin
                cfg_lane_out   <= reg_cfg_addr[2:0];
                cfg_slot_out   <= reg_cfg_addr[9:3];
                cfg_bin_out    <= reg_cfg_addr[25:16];
                cfg_step_out   <= reg_cfg_step[23:0];
                cfg_ch_sel_out <= reg_cfg_addr[29:26];
                cfg_wr_cnt_rf  <= cfg_wr_cnt_rf + 32'd1;
            end
        end
    end

    wire       dac_play_rf    = ctrl_rf[0];
    wire       cap_start_rf   = ctrl_rf[1] && !cap_arm_prev_rf;
    wire       dac_cw_glob_rf = ctrl_rf[2];
    wire [7:0] dac_ch_mask_rf = dac_ctrl_rf[7:0];
    wire [7:0] dac_cw_mask_rf = dac_ctrl_rf[15:8];
    assign r3_dsp_rst_out     = ctrl_rf[4];

    (* MAX_FANOUT = 32 *) reg rf_rstn_r = 1'b0;
    always @(posedge rf_clk) begin
        rf_rstn_r <= rf_rstn;
    end

    // Unified DAC phase counter: resets to 0 when dac_play_rf==0 so all enabled channels start in lockstep
    reg [10:0] dac_rd_addr = 11'd0;
    always @(posedge rf_clk) begin
        if (!rf_rstn_r || !dac_play_rf)
            dac_rd_addr <= 11'd0;
        else
            dac_rd_addr <= dac_rd_addr + 11'd1;
    end

    // -------------------------------------------------------------------------
    // 3. 8 Independent 64 KB DAC Waveform Memories (32 x URAM288, single-clock rf_clk)
    //    AXI <-> rf_clk 2-FF toggle CDC bridge for Port A write & readback
    // -------------------------------------------------------------------------
    reg        u_req_tog_axi = 1'b0;
    reg        u_req_we_axi  = 1'b0;
    reg [2:0]  u_req_ch_axi  = 3'd0;
    reg [10:0] u_req_ad_axi  = 11'd0;
    reg [2:0]  u_req_bk_axi  = 3'd0;
    reg [31:0] u_req_wd_axi  = 32'd0;

    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg u_req_m1 = 1'b0, u_req_rf = 1'b0;
    reg        u_req_prev_rf = 1'b0;
    reg        u_ack_tog_rf  = 1'b0;
    reg [1:0]  u_rd_wait_rf  = 2'd0;
    reg        u_rd_pend_rf  = 1'b0;
    reg [2:0]  u_lat_ch_rf   = 3'd0;
    reg [2:0]  u_lat_bk_rf   = 3'd0;
    reg [10:0] u_lat_ad_rf   = 11'd0;
    reg [31:0] u_lat_wd_rf   = 32'd0;
    reg        u_do_wr_rf    = 1'b0;
    reg [31:0] u_rdata_rf    = 32'd0;

    wire [255:0] dac_rf_q   [0:7];
    wire [31:0]  dac_pa_q   [0:7][0:7];

    genvar ch_i, bk_i;
    generate
        for (ch_i = 0; ch_i < 8; ch_i = ch_i + 1) begin : gen_dac_ch
            for (bk_i = 0; bk_i < 4; bk_i = bk_i + 1) begin : gen_uram_bank
                wire [63:0] qa_s2, qb_s2;
                wire we_bank = u_do_wr_rf && (u_lat_ch_rf == ch_i[2:0]) && (u_lat_bk_rf[2:1] == bk_i[1:0]);
                wire [7:0] wea_bytes = we_bank ? (u_lat_bk_rf[0] ? 8'hF0 : 8'h0F) : 8'h00;

                xpm_memory_tdpram #(
                    .ADDR_WIDTH_A        (11),
                    .ADDR_WIDTH_B        (11),
                    .AUTO_SLEEP_TIME     (0),
                    .BYTE_WRITE_WIDTH_A  (8),
                    .BYTE_WRITE_WIDTH_B  (64),
                    .CASCADE_HEIGHT      (0),
                    .CLOCKING_MODE       ("common_clock"),
                    .ECC_MODE            ("no_ecc"),
                    .MEMORY_INIT_FILE    ("none"),
                    .MEMORY_INIT_PARAM   ("0"),
                    .MEMORY_OPTIMIZATION ("true"),
                    .MEMORY_PRIMITIVE    ("ultra"),
                    .MEMORY_SIZE         (2048 * 64),
                    .MESSAGE_CONTROL     (0),
                    .READ_DATA_WIDTH_A   (64),
                    .READ_DATA_WIDTH_B   (64),
                    .READ_LATENCY_A      (2),
                    .READ_LATENCY_B      (2),
                    .READ_RESET_VALUE_A  ("0"),
                    .READ_RESET_VALUE_B  ("0"),
                    .RST_MODE_A          ("SYNC"),
                    .RST_MODE_B          ("SYNC"),
                    .SIM_ASSERT_CHK      (0),
                    .USE_EMBEDDED_CONSTRAINT(0),
                    .USE_MEM_INIT        (0),
                    .WAKEUP_TIME         ("disable_sleep"),
                    .WRITE_DATA_WIDTH_A  (64),
                    .WRITE_DATA_WIDTH_B  (64),
                    .WRITE_MODE_A        ("no_change"),
                    .WRITE_MODE_B        ("no_change")
                ) u_uram (
                    .clka           (rf_clk),
                    .clkb           (rf_clk),
                    .ena            (1'b1),
                    .enb            (1'b1),
                    .wea            (wea_bytes),
                    .web            (1'b0),
                    .addra          (u_lat_ad_rf),
                    .addrb          (dac_rd_addr),
                    .dina           ({u_lat_wd_rf, u_lat_wd_rf}),
                    .dinb           (64'd0),
                    .douta          (qa_s2),
                    .doutb          (qb_s2),
                    .regcea         (1'b1),
                    .regceb         (1'b1),
                    .rsta           (1'b0),
                    .rstb           (1'b0),
                    .sleep          (1'b0),
                    .injectdbiterra (1'b0),
                    .injectdbiterrb (1'b0),
                    .injectsbiterra (1'b0),
                    .injectsbiterrb (1'b0),
                    .dbiterra       (),
                    .dbiterrb       (),
                    .sbiterra       (),
                    .sbiterrb       ()
                );

                assign dac_pa_q[ch_i][bk_i*2 + 0]     = qa_s2[31:0];
                assign dac_pa_q[ch_i][bk_i*2 + 1]     = qa_s2[63:32];
                assign dac_rf_q[ch_i][bk_i*64 +: 64]  = qb_s2;
            end
        end
    endgenerate

    always @(posedge rf_clk) begin
        if (!rf_rstn_r) begin
            u_req_m1      <= 1'b0;
            u_req_rf      <= 1'b0;
            u_req_prev_rf <= 1'b0;
            u_ack_tog_rf  <= 1'b0;
            u_rd_wait_rf  <= 2'd0;
            u_rd_pend_rf  <= 1'b0;
            u_do_wr_rf    <= 1'b0;
            u_lat_ch_rf   <= 3'd0;
            u_lat_bk_rf   <= 3'd0;
            u_lat_ad_rf   <= 11'd0;
            u_lat_wd_rf   <= 32'd0;
            u_rdata_rf    <= 32'd0;
        end else begin
            u_req_m1   <= u_req_tog_axi;
            u_req_rf   <= u_req_m1;
            u_do_wr_rf <= 1'b0;

            if (u_req_rf != u_req_prev_rf) begin
                u_req_prev_rf <= u_req_rf;
                u_lat_ch_rf   <= u_req_ch_axi;
                u_lat_bk_rf   <= u_req_bk_axi;
                u_lat_ad_rf   <= u_req_ad_axi;
                u_lat_wd_rf   <= u_req_wd_axi;
                if (u_req_we_axi) begin
                    u_do_wr_rf   <= 1'b1;
                    u_ack_tog_rf <= u_req_rf;
                end else begin
                    u_rd_pend_rf <= 1'b1;
                    u_rd_wait_rf <= 2'd0;
                end
            end else if (u_rd_pend_rf) begin
                // Cycle 0: u_lat_ad_rf stable -> URAM reads into qa_s1
                // Cycle 1: qa_s1 -> qa_s2 (OREG_A)
                // Cycle 2: capture qa_s2 into u_rdata_rf and ack
                if (u_rd_wait_rf == 2'd2) begin
                    u_rdata_rf   <= dac_pa_q[u_lat_ch_rf][u_lat_bk_rf];
                    u_rd_pend_rf <= 1'b0;
                    u_ack_tog_rf <= u_req_prev_rf;
                end else begin
                    u_rd_wait_rf <= u_rd_wait_rf + 2'd1;
                end
            end
        end
    end

    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg u_ack_m1 = 1'b0, u_ack_axi = 1'b0;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg rf_rstn_m1 = 1'b0, rf_rstn_axi = 1'b0;
    always @(posedge s_axi_aclk) begin
        if (!s_axi_aresetn) begin
            u_ack_m1    <= 1'b0;
            u_ack_axi   <= 1'b0;
            rf_rstn_m1  <= 1'b0;
            rf_rstn_axi <= 1'b0;
        end else begin
            u_ack_m1    <= u_ack_tog_rf;
            u_ack_axi   <= u_ack_m1;
            rf_rstn_m1  <= rf_rstn;
            rf_rstn_axi <= rf_rstn_m1;
        end
    end

    // Per-channel DAC output mux (100% independent gating, zero crosstalk, safe soft-start)
    localparam logic [255:0] CW_DC_WORD = {8{16'sd0, 16'sd16384}};
    wire [7:0] dac_active_rf;
    wire [255:0] dac_out_next [0:7];

    generate
        for (ch_i = 0; ch_i < 8; ch_i = ch_i + 1) begin : gen_dac_out
            wire ch_cw   = dac_ch_mask_rf[ch_i] && (dac_cw_glob_rf || dac_cw_mask_rf[ch_i]);
            wire ch_play = dac_ch_mask_rf[ch_i] && dac_play_rf;
            assign dac_active_rf[ch_i] = ch_cw || ch_play;
            assign dac_out_next[ch_i]  = ch_cw   ? CW_DC_WORD :
                                         ch_play ? dac_rf_q[ch_i] : 256'd0;
        end
    endgenerate

    always @(posedge rf_clk) begin
        if (!rf_rstn_r) begin
            m_dac0_tdata <= 256'd0;
            m_dac1_tdata <= 256'd0;
            m_dac2_tdata <= 256'd0;
            m_dac3_tdata <= 256'd0;
            m_dac4_tdata <= 256'd0;
            m_dac5_tdata <= 256'd0;
            m_dac6_tdata <= 256'd0;
            m_dac7_tdata <= 256'd0;
        end else begin
            m_dac0_tdata <= dac_out_next[0];
            m_dac1_tdata <= dac_out_next[1];
            m_dac2_tdata <= dac_out_next[2];
            m_dac3_tdata <= dac_out_next[3];
            m_dac4_tdata <= dac_out_next[4];
            m_dac5_tdata <= dac_out_next[5];
            m_dac6_tdata <= dac_out_next[6];
            m_dac7_tdata <= dac_out_next[7];
        end
    end

    // -------------------------------------------------------------------------
    // 4. ADC0/1 Debug Capture BRAM (preserved from R4)
    // -------------------------------------------------------------------------
    reg         cap_busy_rf = 1'b0;
    reg         cap_done_rf = 1'b0;
    reg [12:0]  adc_wr_addr = 13'd0;
    reg [127:0] adc0_d_s1   = 128'd0;
    reg [127:0] adc1_d_s1   = 128'd0;
    reg [127:0] adc0_d_r    = 128'd0;
    reg [127:0] adc1_d_r    = 128'd0;
    reg         adc_we_r    = 1'b0;
    reg [12:0]  adc_wa_r    = 13'd0;

    always @(posedge rf_clk) begin
        adc0_d_s1 <= s_adc0_tdata;
        adc1_d_s1 <= s_adc1_tdata;
        adc0_d_r  <= adc0_d_s1;
        adc1_d_r  <= adc1_d_s1;
    end

    always @(posedge rf_clk) begin
        if (!rf_rstn) begin
            cap_busy_rf <= 1'b0;
            cap_done_rf <= 1'b0;
            adc_wr_addr <= 13'd0;
            adc_we_r    <= 1'b0;
            adc_wa_r    <= 13'd0;
        end else begin
            adc_we_r <= 1'b0;
            if (cap_start_rf) begin
                cap_busy_rf <= 1'b1;
                cap_done_rf <= 1'b0;
                adc_wr_addr <= 13'd0;
            end else if (cap_busy_rf) begin
                adc_we_r <= 1'b1;
                adc_wa_r <= adc_wr_addr;
                if (adc_wr_addr == 13'd8191) begin
                    cap_busy_rf <= 1'b0;
                    cap_done_rf <= 1'b1;
                end else begin
                    adc_wr_addr <= adc_wr_addr + 13'd1;
                end
            end
        end
    end

    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg [1:0]  st_m1 = 2'd0, st_axi = 2'd0;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg [7:0]  dac_act_m1 = 8'd0, dac_act_axi = 8'd0;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg [31:0] cfg_cnt_m1 = 32'd0, cfg_cnt_axi = 32'd0;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg [10:0] dac_idx_m1 = 11'd0, dac_idx_axi = 11'd0;
    reg cap_done_prev_axi = 1'b0;

    always @(posedge s_axi_aclk) begin
        if (!s_axi_aresetn) begin
            st_m1             <= 2'd0;
            st_axi            <= 2'd0;
            dac_act_m1        <= 8'd0;
            dac_act_axi       <= 8'd0;
            cfg_cnt_m1        <= 32'd0;
            cfg_cnt_axi       <= 32'd0;
            dac_idx_m1        <= 11'd0;
            dac_idx_axi       <= 11'd0;
            cap_done_prev_axi <= 1'b0;
            cap_count_axi     <= 16'd0;
        end else begin
            st_m1             <= {cap_busy_rf, cap_done_rf};
            st_axi            <= st_m1;
            dac_act_m1        <= dac_active_rf;
            dac_act_axi       <= dac_act_m1;
            cfg_cnt_m1        <= cfg_wr_cnt_rf;
            cfg_cnt_axi       <= cfg_cnt_m1;
            dac_idx_m1        <= dac_rd_addr;
            dac_idx_axi       <= dac_idx_m1;
            cap_done_prev_axi <= st_axi[0];
            if (st_axi[0] && !cap_done_prev_axi)
                cap_count_axi <= cap_count_axi + 16'd1;
        end
    end

    assign led_dac_active = |dac_act_axi;
    assign led_cap_done   = st_axi[0];

    reg [18:0] ar_addr_r = 19'd0;
    wire [31:0] adc0_axi_q [0:3];
    wire [31:0] adc1_axi_q [0:3];

    genvar g;
    generate
        for (g = 0; g < 4; g = g + 1) begin : gen_adc_banks
            (* ram_style = "block" *) reg [31:0] mem_adc0 [0:8191];
            (* ram_style = "block" *) reg [31:0] mem_adc1 [0:8191];
            reg [31:0] qa0 = 32'd0, qa1 = 32'd0;

            always @(posedge rf_clk) begin
                if (adc_we_r) begin
                    mem_adc0[adc_wa_r] <= adc0_d_r[g*32 +: 32];
                    mem_adc1[adc_wa_r] <= adc1_d_r[g*32 +: 32];
                end
            end
            always @(posedge s_axi_aclk) begin
                qa0 <= mem_adc0[ar_addr_r[16:4]];
                qa1 <= mem_adc1[ar_addr_r[16:4]];
            end
            assign adc0_axi_q[g] = qa0;
            assign adc1_axi_q[g] = qa1;
        end
    endgenerate

    // The AXI CSR view is a coherent snapshot of a holding register in tx_clk.
    // Publish only when the previous copy has been acknowledged. The toggle
    // synchronizer gives the held bus at least two AXI clocks to settle.
    // Configuration INIT aligns the toggles. Keep this channel running across
    // datapath and software resets so the mux's sticky fault remains visible.
    reg [338:0] status_hold_tx = '0, status_snapshot_axi = '0;
    reg status_req_tx = 1'b0, status_ack_axi = 1'b0;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *)
    reg [2:0] status_req_sync_axi = 3'b000;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *)
    reg [1:0] status_ack_sync_tx = 2'b00;

    always @(posedge status_tx_clk) begin
        status_ack_sync_tx <= {status_ack_sync_tx[0], status_ack_axi};
        if (status_req_tx == status_ack_sync_tx[1]) begin
            status_hold_tx <= {r3_tx_pkts_in, r3_fifo_drops_in, cmac_stat_in,
                               cmac_tx_udp_in, r4_pps_sec_in, align_lost_sticky_in,
                               align_lost_cnt_in, fault_first_sidx_in,
                               fault_sidx_valid_in, dp_reset_in,
                               rx_fec_corr_in, rx_fec_uncorr_in,
                               rx_diag_stat_in, align_lost_max_cyc_in};
            status_req_tx <= ~status_req_tx;
        end
    end

    always @(posedge s_axi_aclk) begin
        status_req_sync_axi <= {status_req_sync_axi[1:0], status_req_tx};
        if (status_req_sync_axi[2] != status_ack_axi) begin
            status_snapshot_axi <= status_hold_tx;
            status_ack_axi <= status_req_sync_axi[2];
        end
    end

    wire [31:0] s_pkts_axi, s_drps_axi, s_csta_axi, s_cudp_axi, s_pps_axi;
    wire [31:0] s_fsix_axi, s_rfec_corr_axi, s_rfec_uncorr_axi, s_rdiag_axi, s_amax_axi;
    wire [15:0] s_acnt_axi;
    wire s_algn_axi, s_fvld_axi, s_dpr_axi;
    assign {s_pkts_axi, s_drps_axi, s_csta_axi, s_cudp_axi, s_pps_axi,
            s_algn_axi, s_acnt_axi, s_fsix_axi, s_fvld_axi, s_dpr_axi,
            s_rfec_corr_axi, s_rfec_uncorr_axi, s_rdiag_axi, s_amax_axi} = status_snapshot_axi;

    // -------------------------------------------------------------------------
    // 5. AXI4-Lite Write & Read FSMs (serialized with URAM CDC guard)
    // -------------------------------------------------------------------------
    reg [18:0] aw_addr_r  = 19'd0;
    reg [31:0] w_data_r   = 32'd0;
    reg        aw_seen    = 1'b0;
    reg        w_seen     = 1'b0;
    reg        wr_wait_u  = 1'b0;
    reg        rd_wait_u  = 1'b0;
    reg [7:0]  cdc_to_cnt = 8'd0;
    reg [1:0]  rd_pipe    = 2'b00;

    wire u_busy    = wr_wait_u || rd_wait_u;
    wire do_write  = aw_seen && w_seen && !s_axi_bvalid && !u_busy;
    wire wr_csr    = do_write && (aw_addr_r[18:16] == 3'd0);
    wire wr_dac_pg = do_write && (aw_addr_r[18:16] == 3'd1);
    wire wr_dac_c1 = do_write && (aw_addr_r[18:16] == 3'd2);
    wire rd_accept = s_axi_arvalid && s_axi_arready;

    always @(posedge s_axi_aclk) begin
        if (!s_axi_aresetn) begin
            s_axi_awready <= 1'b0;
            s_axi_wready  <= 1'b0;
            s_axi_bvalid  <= 1'b0;
            s_axi_arready <= 1'b0;
            s_axi_rvalid  <= 1'b0;
            s_axi_rdata   <= 32'd0;
            aw_seen       <= 1'b0;
            w_seen        <= 1'b0;
            aw_addr_r     <= 19'd0;
            w_data_r      <= 32'd0;
            ar_addr_r     <= 19'd0;
            rd_pipe       <= 2'b00;
            wr_wait_u     <= 1'b0;
            rd_wait_u     <= 1'b0;
            cdc_to_cnt    <= 8'd0;
            cdc_to_sticky <= 1'b0;
            u_req_tog_axi <= 1'b0;
            u_req_we_axi  <= 1'b0;
            u_req_ch_axi  <= 3'd0;
            u_req_ad_axi  <= 11'd0;
            u_req_bk_axi  <= 3'd0;
            u_req_wd_axi  <= 32'd0;
            reg_ctrl      <= 32'd0;
            reg_window_limit <= 32'd0;
            reg_gt_eq_ctrl   <= 32'd0;
            reg_cfg_addr  <= 32'd0;
            reg_cfg_step  <= 32'd0;
            reg_dac_ctrl  <= 16'd0;
            reg_dac_bank  <= 3'd0;
            cfg_tog_axi   <= 1'b0;
        end else begin
            // Write channel handshake
            s_axi_awready <= !aw_seen && s_axi_awvalid && !s_axi_bvalid && !u_busy;
            s_axi_wready  <= !w_seen  && s_axi_wvalid  && !s_axi_bvalid && !u_busy;
            if (s_axi_awvalid && s_axi_awready) begin
                aw_addr_r <= s_axi_awaddr;
                aw_seen   <= 1'b1;
            end
            if (s_axi_wvalid && s_axi_wready) begin
                w_data_r <= s_axi_wdata;
                w_seen   <= 1'b1;
            end

            // Read channel handshake (block new read while URAM CDC is busy)
            s_axi_arready <= (rd_pipe == 2'b00) && !s_axi_rvalid && s_axi_arvalid && !u_busy && !do_write;

            if (s_axi_bvalid && s_axi_bready)
                s_axi_bvalid <= 1'b0;
            if (s_axi_rvalid && s_axi_rready)
                s_axi_rvalid <= 1'b0;

            if (wr_wait_u) begin
                if (u_ack_axi == u_req_tog_axi) begin
                    wr_wait_u    <= 1'b0;
                    s_axi_bvalid <= 1'b1;
                end else if (cdc_to_cnt == 8'hFF) begin
                    wr_wait_u     <= 1'b0;
                    cdc_to_sticky <= 1'b1;
                    s_axi_bvalid  <= 1'b1;
                end else begin
                    cdc_to_cnt <= cdc_to_cnt + 8'd1;
                end
            end else if (rd_wait_u) begin
                if (u_ack_axi == u_req_tog_axi) begin
                    rd_wait_u    <= 1'b0;
                    s_axi_rdata  <= u_rdata_rf;
                    s_axi_rvalid <= 1'b1;
                end else if (cdc_to_cnt == 8'hFF) begin
                    rd_wait_u     <= 1'b0;
                    cdc_to_sticky <= 1'b1;
                    s_axi_rdata   <= 32'hDEAD_C0DE;
                    s_axi_rvalid  <= 1'b1;
                end else begin
                    cdc_to_cnt <= cdc_to_cnt + 8'd1;
                end
            end else begin
                if (do_write) begin
                    aw_seen <= 1'b0;
                    w_seen  <= 1'b0;
                    if (wr_dac_pg || wr_dac_c1) begin
                        if (!rf_rstn_axi || (u_req_tog_axi != u_ack_axi)) begin
                            cdc_to_sticky <= 1'b1;
                            s_axi_bvalid  <= 1'b1;
                        end else begin
                            u_req_we_axi  <= 1'b1;
                            u_req_ch_axi  <= wr_dac_c1 ? 3'd1 : reg_dac_bank;
                            u_req_ad_axi  <= aw_addr_r[15:5];
                            u_req_bk_axi  <= aw_addr_r[4:2];
                            u_req_wd_axi  <= w_data_r;
                            u_req_tog_axi <= ~u_ack_axi;
                            wr_wait_u     <= 1'b1;
                            cdc_to_cnt    <= 8'd0;
                        end
                    end else begin
                        if (wr_csr) begin
                            case (aw_addr_r[6:2])
                                5'h00: begin
                                    reg_ctrl <= w_data_r;
                                end
                                5'h01: if (w_data_r[2]) cdc_to_sticky <= 1'b0;
                                5'h04: reg_cfg_addr <= w_data_r;
                                5'h05: begin
                                    reg_cfg_step <= w_data_r;
                                    cfg_tog_axi  <= ~cfg_tog_axi;
                                end
                                5'h0D: reg_dac_ctrl <= w_data_r[15:0]; // 0x00034
                                5'h0E: reg_dac_bank <= w_data_r[2:0];  // 0x00038
                                // 0x00050: [31] enable, [30:0] inclusive last sample_idx.
                                5'h14: if (!reg_ctrl[3]) reg_window_limit <= w_data_r;
                                5'h19: reg_gt_eq_ctrl <= w_data_r; // 0x00064
                                default: ;
                            endcase
                        end
                        s_axi_bvalid <= 1'b1;
                    end
                end else if (rd_accept) begin
                    ar_addr_r <= s_axi_araddr;
                    if (s_axi_araddr[18:16] == 3'd1 || s_axi_araddr[18:16] == 3'd2) begin
                        if (!rf_rstn_axi || (u_req_tog_axi != u_ack_axi)) begin
                            cdc_to_sticky <= 1'b1;
                            s_axi_rdata   <= 32'hDEAD_C0DE;
                            s_axi_rvalid  <= 1'b1;
                        end else begin
                            u_req_we_axi  <= 1'b0;
                            u_req_ch_axi  <= (s_axi_araddr[18:16] == 3'd2) ? 3'd1 : reg_dac_bank;
                            u_req_ad_axi  <= s_axi_araddr[15:5];
                            u_req_bk_axi  <= s_axi_araddr[4:2];
                            u_req_tog_axi <= ~u_ack_axi;
                            rd_wait_u     <= 1'b1;
                            cdc_to_cnt    <= 8'd0;
                        end
                    end else begin
                        rd_pipe <= 2'b01;
                    end
                end else if (rd_pipe == 2'b01) begin
                    rd_pipe <= 2'b10;
                end else if (rd_pipe == 2'b10) begin
                    rd_pipe      <= 2'b00;
                    s_axi_rvalid <= 1'b1;
                    case (ar_addr_r[18:16])
                        3'd0: begin
                            case (ar_addr_r[6:2])
                                5'h00: s_axi_rdata <= reg_ctrl;
                                5'h01: s_axi_rdata <= {cap_count_axi, dac_act_axi, 5'd0, cdc_to_sticky, st_axi};
                                5'h02: s_axi_rdata <= rfclk_counts;
                                5'h03: s_axi_rdata <= 32'hAF51_0008;
                                5'h04: s_axi_rdata <= reg_cfg_addr;
                                5'h05: s_axi_rdata <= reg_cfg_step;
                                5'h08: s_axi_rdata <= s_pkts_axi;
                                5'h09: s_axi_rdata <= s_drps_axi;
                                5'h0A: s_axi_rdata <= s_csta_axi;
                                5'h0B: s_axi_rdata <= s_cudp_axi;
                                5'h0C: s_axi_rdata <= s_pps_axi;
                                5'h0D: s_axi_rdata <= {16'd0, reg_dac_ctrl};
                                5'h0E: s_axi_rdata <= {29'd0, reg_dac_bank};
                                5'h0F: s_axi_rdata <= 32'h0808_0001;
                                5'h10: s_axi_rdata <= cfg_cnt_axi;
                                5'h11: s_axi_rdata <= {21'd0, dac_idx_axi};
                                5'h12: s_axi_rdata <= {s_acnt_axi, 12'd0, s_csta_axi[0], s_fvld_axi, s_dpr_axi, s_algn_axi};
                                5'h13: s_axi_rdata <= s_fsix_axi;
                                5'h14: s_axi_rdata <= reg_window_limit;
                                5'h15: s_axi_rdata <= s_rfec_corr_axi;
                                5'h16: s_axi_rdata <= s_rfec_uncorr_axi;
                                5'h17: s_axi_rdata <= s_rdiag_axi;
                                5'h18: s_axi_rdata <= s_amax_axi;
                                5'h19: s_axi_rdata <= reg_gt_eq_ctrl;
                                default: s_axi_rdata <= 32'd0;
                            endcase
                        end
                        3'd4, 3'd5: s_axi_rdata <= adc0_axi_q[ar_addr_r[3:2]];
                        3'd6, 3'd7: s_axi_rdata <= adc1_axi_q[ar_addr_r[3:2]];
                        default: s_axi_rdata <= 32'd0;
                    endcase
                end
            end
        end
    end
endmodule
`default_nettype wire
