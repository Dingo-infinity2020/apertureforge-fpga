`timescale 1ns / 1ps
`default_nettype none
// ApertureForge Phonon Track (Phase 3, AF510030):
// T510 RFDC + Real-Time us-Scale RF Pulse Envelope Modulator + Clean Toggle-Handshake CDC CSR Engine
// Single 512 KB AXI4-Lite slave (100 MHz PS domain) + 384 MHz RFDC AXIS domain + txusrclk2 snapshot CDC:
//   0x00000: CTRL              [0]=dac_play_en, [1]=cap_arm, [2]=dac_dc_cw_en,
//                              [3]=r3_tx_en, [4]=r3_dsp_rst, [5]=ext_pps_en, [6]=ext_clk_lock,
//                              [7]=dst_ku5p, [15:8]=ch_mask, [31:16]=cfg_epoch (0->1)
//   0x00004: STATUS            [0]=cap_done, [1]=cap_busy, [15:2]=0, [31:16]=cap_count
//   0x00008: RFCLK             measured rf_clk cycles per 100 ms (38,400,000 = 384 MHz)
//   0x0000C: VERSION           32'hAF51_0030
//   0x00010: R3_CFG_ADDR       [2:0]=lane, [9:3]=slot, [25:16]=bin, [29:26]=ch_sel
//   0x00014: R3_CFG_STEP       [23:0]=nco_step (write pulses live resonator config update)
//   0x00020: R3_STAT_PKT       (stat_l0_pkts + stat_l1_pkts)[31:0]
//   0x00024: R3_STAT_DRP       stat_total_drops[31:0]
//   0x00028: CMAC_STAT         [0]=rx_aligned, [1]=!usr_tx_reset, [2]=!usr_rx_reset, [3]=qsfp_modprsl, [4]=qsfp_intl
//   0x0002C: CMAC_TX_UDP       cmac_tx_udp_pkts[31:0]
//   0x00030: STAT_TOTAL_SAT    stat_total_sat[31:0] (backwards compatible with legacy 0x30)
//   0x00040: PULSE_CTRL        [0]=en, [1]=glitch_mode, [15:8]=rise_us (1..16),
//                              [19:16]=decay_shift (1..10, tau~2^shift us), [27:20]=glitch_width_us
//                              (write atomically commits 0x40..0x50 to rf_clk via toggle CDC)
//   0x00044: PULSE_PERIOD_US   repetition period in us (0 = disabled)
//   0x00048: PULSE_T0_L0_US    DAC0 pulse trigger phase within period (us)
//   0x0004C: PULSE_T0_L1_US    DAC1 pulse trigger phase within period (us)
//   0x00050: PULSE_GAIN        [15:0]=g_base_u15 (0..32767), [31:16]=pulse_amp_s16 (signed Q15)
//   0x00054: STAT_RF_PULSES_L0 32-bit count of RF pulses launched on DAC0
//   0x00058: STAT_RF_PULSES_L1 32-bit count of RF pulses launched on DAC1
//   0x00060: STAT_L0_PKTS_LO   stat_l0_pkts[31:0]
//   0x00064: STAT_L0_PKTS_HI   stat_l0_pkts[63:32]
//   0x00068: STAT_L1_PKTS_LO   stat_l1_pkts[31:0]
//   0x0006C: STAT_L1_PKTS_HI   stat_l1_pkts[63:32]
//   0x00070: STAT_CMAC_UDP_LO  cmac_tx_udp_pkts[31:0]
//   0x00074: STAT_CMAC_UDP_HI  cmac_tx_udp_pkts[63:32]
//   0x10000..0x1FFFF:          DAC0 waveform BRAM (64 KB)
//   0x20000..0x2FFFF:          DAC1 waveform BRAM (64 KB)
//   0x40000..0x5FFFF:          ADC0 capture  BRAM (128 KB)
//   0x60000..0x7FFFF:          ADC1 capture  BRAM (128 KB)
module t510_rfdc_phonon_engine #(
    parameter integer WINDOW_CYCLES = 10000000,
    parameter integer US_TICKS      = 384,
    parameter integer SNAP_PERIOD   = 100000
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
    input  wire [127:0] s_adc0_tdata,
    input  wire         s_adc0_tvalid,
    output wire         s_adc0_tready,
    input  wire [127:0] s_adc1_tdata,
    input  wire         s_adc1_tvalid,
    output wire         s_adc1_tready,

    // Exported to Phonon DSP & 100GbE shell
    output wire         rf_clk_out,
    output wire         rf_rstn_out,
    output wire [127:0] adc0_tdata_out,
    output wire         adc0_tvalid_out,
    output wire [127:0] adc1_tdata_out,
    output wire         adc1_tvalid_out,
    output wire         r3_tx_en_out,
    output wire         r3_dsp_rst_out,
    output wire [15:0]  r3_cfg_epoch_out,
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

    // Clean CDC status inputs (tx_clk domain + rf_clk domain)
    input  wire         tx_clk_in,
    input  wire         tx_rst_in,
    input  wire [63:0]  stat_l0_pkts_in,
    input  wire [63:0]  stat_l1_pkts_in,
    input  wire [31:0]  stat_total_drops_in,
    input  wire [31:0]  cmac_stat_in,
    input  wire [63:0]  cmac_tx_udp_in,
    input  wire [31:0]  stat_total_sat_in,

    output wire         led_dac_active,
    output wire         led_cap_done
);
    assign s_axi_bresp     = 2'b00;
    assign s_axi_rresp     = 2'b00;
    assign m_dac0_tvalid   = 1'b1;
    assign m_dac1_tvalid   = 1'b1;
    assign s_adc0_tready   = 1'b1;
    assign s_adc1_tready   = 1'b1;

    assign rf_clk_out      = rf_clk;
    assign rf_rstn_out     = rf_rstn;
    assign adc0_tdata_out  = s_adc0_tdata;
    assign adc0_tvalid_out = s_adc0_tvalid;
    assign adc1_tdata_out  = s_adc1_tdata;
    assign adc1_tvalid_out = s_adc1_tvalid;

    // 100 ms rf_clk frequency meter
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

    // Control & Config Registers (AXI-Lite domain)
    reg [31:0] reg_ctrl         = 32'd0;
    reg [15:0] reg_cfg_epoch    = 16'd1; // Registered in s_axi_aclk (eliminates CDC-10)
    reg [31:0] reg_cfg_addr     = 32'd0;
    reg [31:0] reg_cfg_step     = 32'd0;
    reg        cfg_tog_axi      = 1'b0;
    reg [15:0] cap_count_axi    = 16'd0;

    // Real-time RF pulse modulator config registers (AXI-Lite domain)
    reg [31:0] reg_pulse_ctrl   = 32'd0;
    reg [31:0] reg_pulse_period = 32'd0;
    reg [31:0] reg_pulse_t0_l0  = 32'd0;
    reg [31:0] reg_pulse_t0_l1  = 32'd0;
    reg [31:0] reg_pulse_gain   = 32'h0000_7FFF; // amp=0, g_base=32767
    reg        pulse_tog_axi    = 1'b0;

    assign r3_tx_en_out        = reg_ctrl[3];
    assign r3_cfg_epoch_out    = reg_cfg_epoch;
    assign r4_ch_mask_out      = reg_ctrl[15:8];
    assign r4_ext_pps_en_out   = reg_ctrl[5];
    assign r4_ext_clk_lock_out = reg_ctrl[6];
    assign r4_dst_ku5p_out     = reg_ctrl[7];

    // Sync CTRL, cfg_tog, and pulse_tog -> rf_clk
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg [4:0] ctrl_m1 = 5'd0, ctrl_rf = 5'd0;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg cfg_t1 = 1'b0, cfg_t2 = 1'b0, cfg_t3 = 1'b0;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg pcfg_t1 = 1'b0, pcfg_t2 = 1'b0, pcfg_t3 = 1'b0;
    reg cap_arm_prev_rf = 1'b0;

    // Latched pulse config in rf_clk
    reg        pulse_en_rf     = 1'b0;
    reg        pulse_glitch_rf = 1'b0;
    reg [7:0]  pulse_rise_rf   = 8'd2;
    reg [15:0] pulse_rstep_rf  = 16'd16384;
    reg [3:0]  pulse_dshift_rf = 4'd5;
    reg [7:0]  pulse_gw_rf     = 8'd1;
    reg [31:0] pulse_period_rf = 32'd0;
    reg [31:0] pulse_t0_l0_rf  = 32'd0;
    reg [31:0] pulse_t0_l1_rf  = 32'd0;
    reg [15:0] pulse_gbase_rf  = 16'd32767;
    reg signed [15:0] pulse_amp_rf = 16'sd0;

    function automatic [15:0] calc_rise_step(input [7:0] r_us);
        case (r_us)
            8'd0, 8'd1: calc_rise_step = 16'd32767;
            8'd2:       calc_rise_step = 16'd16384;
            8'd3:       calc_rise_step = 16'd10923;
            8'd4:       calc_rise_step = 16'd8192;
            8'd5:       calc_rise_step = 16'd6554;
            8'd6:       calc_rise_step = 16'd5461;
            8'd7:       calc_rise_step = 16'd4681;
            8'd8:       calc_rise_step = 16'd4096;
            8'd9:       calc_rise_step = 16'd3641;
            8'd10:      calc_rise_step = 16'd3277;
            8'd11:      calc_rise_step = 16'd2979;
            8'd12:      calc_rise_step = 16'd2731;
            8'd13:      calc_rise_step = 16'd2521;
            8'd14:      calc_rise_step = 16'd2341;
            8'd15:      calc_rise_step = 16'd2185;
            default:    calc_rise_step = 16'd2048;
        endcase
    endfunction

    always @(posedge rf_clk) begin
        if (!rf_rstn) begin
            ctrl_m1         <= 5'd0;
            ctrl_rf         <= 5'd0;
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
            pcfg_t1         <= 1'b0;
            pcfg_t2         <= 1'b0;
            pcfg_t3         <= 1'b0;
            pulse_en_rf     <= 1'b0;
            pulse_glitch_rf <= 1'b0;
            pulse_rise_rf   <= 8'd2;
            pulse_rstep_rf  <= 16'd16384;
            pulse_dshift_rf <= 4'd5;
            pulse_gw_rf     <= 8'd1;
            pulse_period_rf <= 32'd0;
            pulse_t0_l0_rf  <= 32'd0;
            pulse_t0_l1_rf  <= 32'd0;
            pulse_gbase_rf  <= 16'd32767;
            pulse_amp_rf    <= 16'sd0;
        end else begin
            ctrl_m1         <= reg_ctrl[4:0];
            ctrl_rf         <= ctrl_m1;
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
            end
            pcfg_t1 <= pulse_tog_axi;
            pcfg_t2 <= pcfg_t1;
            pcfg_t3 <= pcfg_t2;
            if (pcfg_t2 ^ pcfg_t3) begin
                pulse_en_rf     <= reg_pulse_ctrl[0];
                pulse_glitch_rf <= reg_pulse_ctrl[1];
                pulse_rise_rf   <= (reg_pulse_ctrl[15:8] == 8'd0) ? 8'd1 : reg_pulse_ctrl[15:8];
                pulse_rstep_rf  <= calc_rise_step(reg_pulse_ctrl[15:8]);
                pulse_dshift_rf <= (reg_pulse_ctrl[19:16] == 4'd0) ? 4'd5 : reg_pulse_ctrl[19:16];
                pulse_gw_rf     <= (reg_pulse_ctrl[27:20] == 8'd0) ? 8'd1 : reg_pulse_ctrl[27:20];
                pulse_period_rf <= reg_pulse_period;
                pulse_t0_l0_rf  <= reg_pulse_t0_l0;
                pulse_t0_l1_rf  <= reg_pulse_t0_l1;
                pulse_gbase_rf  <= reg_pulse_gain[15:0];
                pulse_amp_rf    <= reg_pulse_gain[31:16];
            end
        end
    end

    wire dac_play_rf  = ctrl_rf[0];
    wire cap_start_rf = ctrl_rf[1] && !cap_arm_prev_rf;
    wire dac_cw_rf    = ctrl_rf[2];
    assign r3_dsp_rst_out = ctrl_rf[4];

    // Banked Dual-Clock BRAMs (DAC0/1 + ADC0/1)
    reg [18:0] aw_addr_r = 19'd0;
    reg [31:0] w_data_r  = 32'd0;
    reg        aw_seen   = 1'b0;
    reg        w_seen    = 1'b0;
    wire       do_write  = aw_seen && w_seen && !s_axi_bvalid;

    wire       wr_csr    = do_write && (aw_addr_r[18:16] == 3'd0);
    wire       wr_dac0   = do_write && (aw_addr_r[18:16] == 3'd1);
    wire       wr_dac1   = do_write && (aw_addr_r[18:16] == 3'd2);

    reg [18:0] ar_addr_r = 19'd0;
    reg [1:0]  rd_pipe   = 2'b00;
    wire       rd_accept = s_axi_arvalid && s_axi_arready;

    (* MAX_FANOUT = 32 *) reg rf_rstn_r = 1'b0;
    always @(posedge rf_clk) begin
        rf_rstn_r <= rf_rstn;
    end

    reg [10:0] dac_rd_addr = 11'd0;
    always @(posedge rf_clk) begin
        if (!rf_rstn_r || !dac_play_rf)
            dac_rd_addr <= 11'd0;
        else
            dac_rd_addr <= dac_rd_addr + 11'd1;
    end

    // -------------------------------------------------------------------------
    // Real-Time us-Scale RF Pulse Envelope Modulator (rf_clk = 384 MHz)
    // -------------------------------------------------------------------------
    localparam [1:0] ENV_IDLE  = 2'd0;
    localparam [1:0] ENV_RISE  = 2'd1;
    localparam [1:0] ENV_HOLD  = 2'd2;
    localparam [1:0] ENV_DECAY = 2'd3;

    reg [9:0]  us_div        = 10'd0;
    reg        us_tick       = 1'b0;
    reg [31:0] period_cnt    = 32'd0;

    reg [1:0]  env_st_l0     = ENV_IDLE, env_st_l1 = ENV_IDLE;
    reg [15:0] env_q15_l0    = 16'd0,    env_q15_l1 = 16'd0;
    reg [7:0]  env_cnt_l0    = 8'd0,     env_cnt_l1 = 8'd0;
    reg [31:0] stat_rf_pulses_l0 = 32'd0, stat_rf_pulses_l1 = 32'd0;

    wire pulse_active_rf = dac_play_rf && pulse_en_rf && (pulse_period_rf != 32'd0);

    always @(posedge rf_clk) begin
        if (!rf_rstn_r || r3_dsp_rst_out) begin
            us_div            <= 10'd0;
            us_tick           <= 1'b0;
            period_cnt        <= 32'd0;
            env_st_l0         <= ENV_IDLE;
            env_st_l1         <= ENV_IDLE;
            env_q15_l0        <= 16'd0;
            env_q15_l1        <= 16'd0;
            env_cnt_l0        <= 8'd0;
            env_cnt_l1        <= 8'd0;
            stat_rf_pulses_l0 <= 32'd0;
            stat_rf_pulses_l1 <= 32'd0;
        end else if (!pulse_active_rf) begin
            us_div     <= 10'd0;
            us_tick    <= 1'b0;
            period_cnt <= 32'd0;
            env_st_l0  <= ENV_IDLE;
            env_st_l1  <= ENV_IDLE;
            env_q15_l0 <= 16'd0;
            env_q15_l1 <= 16'd0;
            env_cnt_l0 <= 8'd0;
            env_cnt_l1 <= 8'd0;
        end else begin
            if (us_div == (US_TICKS - 1)) begin
                us_div  <= 10'd0;
                us_tick <= 1'b1;
            end else begin
                us_div  <= us_div + 10'd1;
                us_tick <= 1'b0;
            end

            if (us_tick) begin
                if (period_cnt + 32'd1 >= pulse_period_rf)
                    period_cnt <= 32'd0;
                else
                    period_cnt <= period_cnt + 32'd1;

                // --- DAC0 (Line 0) envelope ---
                if (period_cnt == pulse_t0_l0_rf) begin
                    stat_rf_pulses_l0 <= stat_rf_pulses_l0 + 32'd1;
                    if (pulse_glitch_rf) begin
                        env_st_l0  <= ENV_HOLD;
                        env_cnt_l0 <= pulse_gw_rf;
                        env_q15_l0 <= 16'd32767;
                    end else if (pulse_rise_rf <= 8'd1) begin
                        env_st_l0  <= ENV_DECAY;
                        env_q15_l0 <= 16'd32767;
                    end else begin
                        env_st_l0  <= ENV_RISE;
                        env_cnt_l0 <= 8'd1;
                        env_q15_l0 <= pulse_rstep_rf;
                    end
                end else begin
                    case (env_st_l0)
                        ENV_RISE: begin
                            if (env_cnt_l0 + 8'd1 >= pulse_rise_rf) begin
                                env_q15_l0 <= 16'd32767;
                                env_st_l0  <= ENV_DECAY;
                            end else begin
                                env_cnt_l0 <= env_cnt_l0 + 8'd1;
                                if ({1'b0, env_q15_l0} + {1'b0, pulse_rstep_rf} >= 17'd32767)
                                    env_q15_l0 <= 16'd32767;
                                else
                                    env_q15_l0 <= env_q15_l0 + pulse_rstep_rf;
                            end
                        end
                        ENV_HOLD: begin
                            if (env_cnt_l0 <= 8'd1) begin
                                env_q15_l0 <= 16'd0;
                                env_st_l0  <= ENV_IDLE;
                            end else begin
                                env_cnt_l0 <= env_cnt_l0 - 8'd1;
                            end
                        end
                        ENV_DECAY: begin
                            if (env_q15_l0 <= 16'd16) begin
                                env_q15_l0 <= 16'd0;
                                env_st_l0  <= ENV_IDLE;
                            end else begin
                                env_q15_l0 <= env_q15_l0 - ((env_q15_l0 >> pulse_dshift_rf) == 16'd0 ? 16'd1 : (env_q15_l0 >> pulse_dshift_rf));
                            end
                        end
                        default: env_q15_l0 <= 16'd0;
                    endcase
                end

                // --- DAC1 (Line 1) envelope ---
                if (period_cnt == pulse_t0_l1_rf) begin
                    stat_rf_pulses_l1 <= stat_rf_pulses_l1 + 32'd1;
                    if (pulse_glitch_rf) begin
                        env_st_l1  <= ENV_HOLD;
                        env_cnt_l1 <= pulse_gw_rf;
                        env_q15_l1 <= 16'd32767;
                    end else if (pulse_rise_rf <= 8'd1) begin
                        env_st_l1  <= ENV_DECAY;
                        env_q15_l1 <= 16'd32767;
                    end else begin
                        env_st_l1  <= ENV_RISE;
                        env_cnt_l1 <= 8'd1;
                        env_q15_l1 <= pulse_rstep_rf;
                    end
                end else begin
                    case (env_st_l1)
                        ENV_RISE: begin
                            if (env_cnt_l1 + 8'd1 >= pulse_rise_rf) begin
                                env_q15_l1 <= 16'd32767;
                                env_st_l1  <= ENV_DECAY;
                            end else begin
                                env_cnt_l1 <= env_cnt_l1 + 8'd1;
                                if ({1'b0, env_q15_l1} + {1'b0, pulse_rstep_rf} >= 17'd32767)
                                    env_q15_l1 <= 16'd32767;
                                else
                                    env_q15_l1 <= env_q15_l1 + pulse_rstep_rf;
                            end
                        end
                        ENV_HOLD: begin
                            if (env_cnt_l1 <= 8'd1) begin
                                env_q15_l1 <= 16'd0;
                                env_st_l1  <= ENV_IDLE;
                            end else begin
                                env_cnt_l1 <= env_cnt_l1 - 8'd1;
                            end
                        end
                        ENV_DECAY: begin
                            if (env_q15_l1 <= 16'd16) begin
                                env_q15_l1 <= 16'd0;
                                env_st_l1  <= ENV_IDLE;
                            end else begin
                                env_q15_l1 <= env_q15_l1 - ((env_q15_l1 >> pulse_dshift_rf) == 16'd0 ? 16'd1 : (env_q15_l1 >> pulse_dshift_rf));
                            end
                        end
                        default: env_q15_l1 <= 16'd0;
                    endcase
                end
            end
        end
    end

    // Gain pipeline (2 stages @ 384 MHz)
    reg signed [32:0] mod_prod_l0 = 33'sd0, mod_prod_l1 = 33'sd0;
    reg [15:0]        gain_q15_l0 = 16'd32767, gain_q15_l1 = 16'd32767;
    always @(posedge rf_clk) begin
        reg signed [18:0] sum0, sum1;
        mod_prod_l0 <= $signed({1'b0, env_q15_l0}) * pulse_amp_rf;
        mod_prod_l1 <= $signed({1'b0, env_q15_l1}) * pulse_amp_rf;
        sum0 = $signed({3'b000, pulse_gbase_rf}) + $signed(mod_prod_l0[32:15]);
        sum1 = $signed({3'b000, pulse_gbase_rf}) + $signed(mod_prod_l1[32:15]);
        if (sum0 < 19'sd0)          gain_q15_l0 <= 16'd0;
        else if (sum0 > 19'sd32767) gain_q15_l0 <= 16'd32767;
        else                        gain_q15_l0 <= sum0[15:0];
        if (sum1 < 19'sd0)          gain_q15_l1 <= 16'd0;
        else if (sum1 > 19'sd32767) gain_q15_l1 <= 16'd32767;
        else                        gain_q15_l1 <= sum1[15:0];
    end

    // ADC capture state machine
    reg        cap_busy_rf = 1'b0;
    reg        cap_done_rf = 1'b0;
    reg [12:0] adc_wr_addr = 13'd0;
    reg [127:0] adc0_d_s1  = 128'd0;
    reg [127:0] adc1_d_s1  = 128'd0;
    reg [127:0] adc0_d_r   = 128'd0;
    reg [127:0] adc1_d_r   = 128'd0;
    reg         adc_we_r   = 1'b0;
    reg [12:0]  adc_wa_r   = 13'd0;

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
            end else if (cap_busy_rf && s_adc0_tvalid) begin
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

    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg [1:0] st_m1 = 2'd0, st_axi = 2'd0;
    reg cap_done_prev_axi = 1'b0;
    always @(posedge s_axi_aclk) begin
        if (!s_axi_aresetn) begin
            st_m1             <= 2'd0;
            st_axi            <= 2'd0;
            cap_done_prev_axi <= 1'b0;
            cap_count_axi     <= 16'd0;
        end else begin
            st_m1             <= {cap_busy_rf, cap_done_rf};
            st_axi            <= st_m1;
            cap_done_prev_axi <= st_axi[0];
            if (st_axi[0] && !cap_done_prev_axi)
                cap_count_axi <= cap_count_axi + 16'd1;
        end
    end

    assign led_dac_active = reg_ctrl[0] | reg_ctrl[2];
    assign led_cap_done   = st_axi[0];

    wire [255:0] dac0_rf_q, dac1_rf_q;
    wire [31:0]  dac0_axi_q [0:7];
    wire [31:0]  dac1_axi_q [0:7];

    genvar g;
    generate
        for (g = 0; g < 8; g = g + 1) begin : gen_dac_banks
            (* ram_style = "block" *) reg [31:0] mem_dac0 [0:2047];
            (* ram_style = "block" *) reg [31:0] mem_dac1 [0:2047];
            reg [31:0] q0_a = 32'd0, q1_a = 32'd0;
            reg [31:0] q0_b = 32'd0, q1_b = 32'd0;
            reg [31:0] q0_b_d = 32'd0, q1_b_d = 32'd0;

            always @(posedge s_axi_aclk) begin
                if (wr_dac0 && (aw_addr_r[4:2] == g[2:0]))
                    mem_dac0[aw_addr_r[15:5]] <= w_data_r;
                if (wr_dac1 && (aw_addr_r[4:2] == g[2:0]))
                    mem_dac1[aw_addr_r[15:5]] <= w_data_r;
                q0_a <= mem_dac0[ar_addr_r[15:5]];
                q1_a <= mem_dac1[ar_addr_r[15:5]];
            end
            always @(posedge rf_clk) begin
                q0_b   <= mem_dac0[dac_rd_addr];
                q1_b   <= mem_dac1[dac_rd_addr];
                q0_b_d <= q0_b;
                q1_b_d <= q1_b;
            end
            assign dac0_axi_q[g]         = q0_a;
            assign dac1_axi_q[g]         = q1_a;
            assign dac0_rf_q[g*32 +: 32] = q0_b_d;
            assign dac1_rf_q[g*32 +: 32] = q1_b_d;
        end
    endgenerate

    // 4-stage pipelined RF envelope multiplier (AREG/BREG + MREG + PREG + saturate) for 512 MHz timing closure
    wire [255:0] dac0_mod_q, dac1_mod_q;
    generate
        for (g = 0; g < 16; g = g + 1) begin : gen_dac_mod
            reg signed [15:0] a0_r = 16'sd0, a1_r = 16'sd0;
            reg signed [16:0] g0_r = 17'sd0, g1_r = 17'sd0;
            (* use_dsp = "yes" *) reg signed [32:0] m0_r = 33'sd0, m1_r = 33'sd0;
            (* use_dsp = "yes" *) reg signed [32:0] p0   = 33'sd0, p1   = 33'sd0;
            reg signed [15:0] y0 = 16'sd0, y1 = 16'sd0;
            always @(posedge rf_clk) begin
                reg signed [17:0] r0, r1;
                a0_r <= $signed(dac0_rf_q[g*16 +: 16]);
                a1_r <= $signed(dac1_rf_q[g*16 +: 16]);
                g0_r <= $signed({1'b0, gain_q15_l0});
                g1_r <= $signed({1'b0, gain_q15_l1});
                m0_r <= a0_r * g0_r;
                m1_r <= a1_r * g1_r;
                p0   <= m0_r + 33'sd16384;
                p1   <= m1_r + 33'sd16384;
                r0 = p0 >>> 15;
                r1 = p1 >>> 15;
                if (r0 > 18'sd32767)       y0 <= 16'sd32767;
                else if (r0 < -18'sd32768) y0 <= -16'sd32768;
                else                       y0 <= r0[15:0];
                if (r1 > 18'sd32767)       y1 <= 16'sd32767;
                else if (r1 < -18'sd32768) y1 <= -16'sd32768;
                else                       y1 <= r1[15:0];
            end
            assign dac0_mod_q[g*16 +: 16] = y0;
            assign dac1_mod_q[g*16 +: 16] = y1;
        end
    endgenerate

    localparam logic [255:0] CW_DC_WORD = {8{16'sd0, 16'sd16384}};
    always @(posedge rf_clk) begin
        if (!rf_rstn_r) begin
            m_dac0_tdata <= 256'd0;
            m_dac1_tdata <= 256'd0;
        end else if (dac_cw_rf) begin
            m_dac0_tdata <= CW_DC_WORD;
            m_dac1_tdata <= CW_DC_WORD;
        end else if (dac_play_rf) begin
            m_dac0_tdata <= pulse_en_rf ? dac0_mod_q : dac0_rf_q;
            m_dac1_tdata <= pulse_en_rf ? dac1_mod_q : dac1_rf_q;
        end else begin
            m_dac0_tdata <= 256'd0;
            m_dac1_tdata <= 256'd0;
        end
    end

    wire [31:0] adc0_axi_q [0:3];
    wire [31:0] adc1_axi_q [0:3];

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

    // -------------------------------------------------------------------------
    // Clean Toggle-Handshake Snapshot CDCs (zero multi-bit CDC-10/11 violations!)
    // -------------------------------------------------------------------------
    reg [31:0] snap_timer = 32'd0;
    wire       snap_tick  = (snap_timer == SNAP_PERIOD - 1);
    always @(posedge s_axi_aclk) begin
        if (!s_axi_aresetn) snap_timer <= 32'd0;
        else if (snap_tick) snap_timer <= 32'd0;
        else                snap_timer <= snap_timer + 32'd1;
    end

    // A) tx_clk -> s_axi_aclk snapshot (256 bits)
    localparam integer TX_SNAP_W = 256;
    reg tx_snap_req_axi = 1'b0;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg tx_snap_req_m1 = 1'b0, tx_snap_req_tx = 1'b0;
    reg tx_snap_ack_tx = 1'b0;
    (* DONT_TOUCH = "TRUE" *) reg [TX_SNAP_W-1:0] tx_snap_data_tx = {TX_SNAP_W{1'b0}};
    always @(posedge tx_clk_in) begin
        if (tx_rst_in) begin
            tx_snap_req_m1  <= 1'b0;
            tx_snap_req_tx  <= 1'b0;
            tx_snap_ack_tx  <= 1'b0;
            tx_snap_data_tx <= {TX_SNAP_W{1'b0}};
        end else begin
            tx_snap_req_m1 <= tx_snap_req_axi;
            tx_snap_req_tx <= tx_snap_req_m1;
            if (tx_snap_req_tx != tx_snap_ack_tx) begin
                tx_snap_ack_tx  <= tx_snap_req_tx;
                tx_snap_data_tx <= {
                    cmac_tx_udp_in,      // [255:192]
                    stat_l1_pkts_in,     // [191:128]
                    stat_l0_pkts_in,     // [127:64]
                    cmac_stat_in,        // [63:32]
                    stat_total_drops_in  // [31:0]
                };
            end
        end
    end

    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg tx_snap_ack_m1 = 1'b0, tx_snap_ack_axi = 1'b0;
    reg tx_snap_ack_prev = 1'b0;
    reg [TX_SNAP_W-1:0] tx_snap_data_axi = {TX_SNAP_W{1'b0}};
    always @(posedge s_axi_aclk) begin
        if (!s_axi_aresetn) begin
            tx_snap_req_axi  <= 1'b0;
            tx_snap_ack_m1   <= 1'b0;
            tx_snap_ack_axi  <= 1'b0;
            tx_snap_ack_prev <= 1'b0;
            tx_snap_data_axi <= {TX_SNAP_W{1'b0}};
        end else begin
            tx_snap_ack_m1   <= tx_snap_ack_tx;
            tx_snap_ack_axi  <= tx_snap_ack_m1;
            tx_snap_ack_prev <= tx_snap_ack_axi;
            if (tx_snap_ack_axi != tx_snap_ack_prev)
                tx_snap_data_axi <= tx_snap_data_tx;
            if (snap_tick && (tx_snap_req_axi == tx_snap_ack_axi))
                tx_snap_req_axi <= ~tx_snap_req_axi;
        end
    end

    wire [31:0] s_drps_axi = tx_snap_data_axi[31:0];
    wire [31:0] s_csta_axi = tx_snap_data_axi[63:32];
    wire [63:0] s_l0_axi   = tx_snap_data_axi[127:64];
    wire [63:0] s_l1_axi   = tx_snap_data_axi[191:128];
    wire [63:0] s_cudp_axi = tx_snap_data_axi[255:192];
    wire [31:0] s_pkts_axi = s_l0_axi[31:0] + s_l1_axi[31:0];

    // B) rf_clk -> s_axi_aclk snapshot (96 bits)
    localparam integer RF_SNAP_W = 96;
    reg rf_snap_req_axi = 1'b0;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg rf_snap_req_m1 = 1'b0, rf_snap_req_rf = 1'b0;
    reg rf_snap_ack_rf = 1'b0;
    (* DONT_TOUCH = "TRUE" *) reg [RF_SNAP_W-1:0] rf_snap_data_rf = {RF_SNAP_W{1'b0}};
    always @(posedge rf_clk) begin
        if (!rf_rstn) begin
            rf_snap_req_m1  <= 1'b0;
            rf_snap_req_rf  <= 1'b0;
            rf_snap_ack_rf  <= 1'b0;
            rf_snap_data_rf <= {RF_SNAP_W{1'b0}};
        end else begin
            rf_snap_req_m1 <= rf_snap_req_axi;
            rf_snap_req_rf <= rf_snap_req_m1;
            if (rf_snap_req_rf != rf_snap_ack_rf) begin
                rf_snap_ack_rf  <= rf_snap_req_rf;
                rf_snap_data_rf <= {
                    stat_rf_pulses_l1, // [95:64]
                    stat_rf_pulses_l0, // [63:32]
                    stat_total_sat_in  // [31:0]
                };
            end
        end
    end

    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg rf_snap_ack_m1 = 1'b0, rf_snap_ack_axi = 1'b0;
    reg rf_snap_ack_prev = 1'b0;
    reg [RF_SNAP_W-1:0] rf_snap_data_axi = {RF_SNAP_W{1'b0}};
    always @(posedge s_axi_aclk) begin
        if (!s_axi_aresetn) begin
            rf_snap_req_axi  <= 1'b0;
            rf_snap_ack_m1   <= 1'b0;
            rf_snap_ack_axi  <= 1'b0;
            rf_snap_ack_prev <= 1'b0;
            rf_snap_data_axi <= {RF_SNAP_W{1'b0}};
        end else begin
            rf_snap_ack_m1   <= rf_snap_ack_rf;
            rf_snap_ack_axi  <= rf_snap_ack_m1;
            rf_snap_ack_prev <= rf_snap_ack_axi;
            if (rf_snap_ack_axi != rf_snap_ack_prev)
                rf_snap_data_axi <= rf_snap_data_rf;
            if (snap_tick && (rf_snap_req_axi == rf_snap_ack_axi))
                rf_snap_req_axi <= ~rf_snap_req_axi;
        end
    end

    wire [31:0] s_sat_axi      = rf_snap_data_axi[31:0];
    wire [31:0] s_rf_pls_l0_ax = rf_snap_data_axi[63:32];
    wire [31:0] s_rf_pls_l1_ax = rf_snap_data_axi[95:64];

    // AXI4-Lite Write FSM
    always @(posedge s_axi_aclk) begin
        if (!s_axi_aresetn) begin
            s_axi_awready    <= 1'b0;
            s_axi_wready     <= 1'b0;
            s_axi_bvalid     <= 1'b0;
            aw_seen          <= 1'b0;
            w_seen           <= 1'b0;
            reg_ctrl         <= 32'd0;
            reg_cfg_epoch    <= 16'd1;
            reg_cfg_addr     <= 32'd0;
            reg_cfg_step     <= 32'd0;
            cfg_tog_axi      <= 1'b0;
            reg_pulse_ctrl   <= 32'd0;
            reg_pulse_period <= 32'd0;
            reg_pulse_t0_l0  <= 32'd0;
            reg_pulse_t0_l1  <= 32'd0;
            reg_pulse_gain   <= 32'h0000_7FFF;
            pulse_tog_axi    <= 1'b0;
        end else begin
            s_axi_awready <= !aw_seen && s_axi_awvalid && !s_axi_bvalid;
            s_axi_wready  <= !w_seen  && s_axi_wvalid  && !s_axi_bvalid;
            if (s_axi_awvalid && s_axi_awready) begin
                aw_addr_r <= s_axi_awaddr;
                aw_seen   <= 1'b1;
            end
            if (s_axi_wvalid && s_axi_wready) begin
                w_data_r <= s_axi_wdata;
                w_seen   <= 1'b1;
            end
            if (do_write) begin
                if (wr_csr) begin
                    case (aw_addr_r[7:2])
                        6'h00: begin
                            reg_ctrl      <= w_data_r;
                            reg_cfg_epoch <= (w_data_r[31:16] == 16'd0) ? 16'd1 : w_data_r[31:16];
                        end
                        6'h04: reg_cfg_addr <= w_data_r;
                        6'h05: begin
                            reg_cfg_step <= w_data_r;
                            cfg_tog_axi  <= ~cfg_tog_axi;
                        end
                        6'h10: begin
                            reg_pulse_ctrl <= w_data_r;
                            pulse_tog_axi  <= ~pulse_tog_axi;
                        end
                        6'h11: reg_pulse_period <= w_data_r;
                        6'h12: reg_pulse_t0_l0  <= w_data_r;
                        6'h13: reg_pulse_t0_l1  <= w_data_r;
                        6'h14: reg_pulse_gain   <= w_data_r;
                        default: ;
                    endcase
                end
                aw_seen      <= 1'b0;
                w_seen       <= 1'b0;
                s_axi_bvalid <= 1'b1;
            end else if (s_axi_bvalid && s_axi_bready) begin
                s_axi_bvalid <= 1'b0;
            end
        end
    end

    // AXI4-Lite Read FSM
    always @(posedge s_axi_aclk) begin
        if (!s_axi_aresetn) begin
            s_axi_arready <= 1'b0;
            s_axi_rvalid  <= 1'b0;
            s_axi_rdata   <= 32'd0;
            rd_pipe       <= 2'b00;
            ar_addr_r     <= 19'd0;
        end else begin
            s_axi_arready <= (rd_pipe == 2'b00) && !s_axi_rvalid && s_axi_arvalid;
            if (rd_accept) begin
                ar_addr_r <= s_axi_araddr;
                rd_pipe   <= 2'b01;
            end else if (rd_pipe == 2'b01) begin
                rd_pipe <= 2'b10;
            end else if (rd_pipe == 2'b10) begin
                rd_pipe      <= 2'b00;
                s_axi_rvalid <= 1'b1;
                case (ar_addr_r[18:16])
                    3'd0: begin
                        case (ar_addr_r[7:2])
                            6'h00: s_axi_rdata <= reg_ctrl;
                            6'h01: s_axi_rdata <= {cap_count_axi, 14'd0, st_axi};
                            6'h02: s_axi_rdata <= rfclk_counts;
                            6'h03: s_axi_rdata <= 32'hAF51_0030;
                            6'h04: s_axi_rdata <= reg_cfg_addr;
                            6'h05: s_axi_rdata <= reg_cfg_step;
                            6'h08: s_axi_rdata <= s_pkts_axi;
                            6'h09: s_axi_rdata <= s_drps_axi;
                            6'h0A: s_axi_rdata <= s_csta_axi;
                            6'h0B: s_axi_rdata <= s_cudp_axi[31:0];
                            6'h0C: s_axi_rdata <= s_sat_axi;
                            6'h10: s_axi_rdata <= reg_pulse_ctrl;
                            6'h11: s_axi_rdata <= reg_pulse_period;
                            6'h12: s_axi_rdata <= reg_pulse_t0_l0;
                            6'h13: s_axi_rdata <= reg_pulse_t0_l1;
                            6'h14: s_axi_rdata <= reg_pulse_gain;
                            6'h15: s_axi_rdata <= s_rf_pls_l0_ax;
                            6'h16: s_axi_rdata <= s_rf_pls_l1_ax;
                            6'h18: s_axi_rdata <= s_l0_axi[31:0];
                            6'h19: s_axi_rdata <= s_l0_axi[63:32];
                            6'h1A: s_axi_rdata <= s_l1_axi[31:0];
                            6'h1B: s_axi_rdata <= s_l1_axi[63:32];
                            6'h1C: s_axi_rdata <= s_cudp_axi[31:0];
                            6'h1D: s_axi_rdata <= s_cudp_axi[63:32];
                            default: s_axi_rdata <= 32'd0;
                        endcase
                    end
                    3'd1: s_axi_rdata <= dac0_axi_q[ar_addr_r[4:2]];
                    3'd2: s_axi_rdata <= dac1_axi_q[ar_addr_r[4:2]];
                    3'd4, 3'd5: s_axi_rdata <= adc0_axi_q[ar_addr_r[3:2]];
                    3'd6, 3'd7: s_axi_rdata <= adc1_axi_q[ar_addr_r[3:2]];
                    default: s_axi_rdata <= 32'd0;
                endcase
            end else if (s_axi_rvalid && s_axi_rready) begin
                s_axi_rvalid <= 1'b0;
            end
        end
    end
endmodule
`default_nettype wire
