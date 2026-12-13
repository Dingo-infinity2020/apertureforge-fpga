`timescale 1ns / 1ps
`default_nettype none
// Stage B1 Single-Channel RFDC + 1..4-Tone 1 MS/s Fast I/Q Engine (AF51B101)
// Single 512 KB AXI4-Lite slave (100 MHz PS domain) + 384 MHz RFDC AXIS domain:
//   0x00000: CTRL        [0]=dac_play_en, [1]=cap_arm, [2]=dac_dc_cw_en,
//                        [3]=b1_tx_en, [4]=b1_dsp_rst, [31:16]=cfg_epoch (0->1)
//   0x00004: STATUS      [0]=cap_done, [1]=cap_busy, [15:2]=0, [31:16]=cap_count
//   0x00008: RFCLK       measured rf_clk cycles per 100 ms (38,400,000 = 384 MHz)
//   0x0000C: VERSION     32'hAF51_B101
//   0x00010: B1_CFG_ADDR [1:0]=tone_sel (0..3), [25:16]=bin_idx (0..1023)
//   0x00014: B1_CFG_STEP [23:0]=nco_step (write pulses live tone config update)
//   0x00018: B1_CFG      [2:0]=n_tones (1..4, default 1), [15:8]=dec_factor (default 3 => 1 MS/s),
//                        [16]=ext_pps_en (default 0)
//   0x00020: B1_STAT_PKT b1_tx_packets[31:0]
//   0x00024: B1_STAT_DRP b1_fifo_drops[31:0]
//   0x00028: CMAC_STAT   [0]=rx_aligned, [1]=!usr_tx_reset, [2]=!usr_rx_reset, [3]=qsfp_modprsl, [4]=qsfp_intl
//   0x0002C: CMAC_TX_UDP cmac_tx_udp_pkts[31:0]
//   0x00030: B1_STAT_SAT b1_sat_cnt[31:0]
//   0x00034: B1_STAT_PPS b1_pps_sec[31:0]
//   0x10000..0x1FFFF:    DAC0 waveform BRAM (64 KB)
//   0x20000..0x2FFFF:    DAC1 waveform BRAM (64 KB)
//   0x40000..0x5FFFF:    ADC0 capture  BRAM (128 KB)
//   0x60000..0x7FFFF:    ADC1 capture  BRAM (128 KB)
module t510_rfdc_b1_engine #(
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
    input  wire [127:0] s_adc0_tdata,
    input  wire         s_adc0_tvalid,
    output wire         s_adc0_tready,
    input  wire [127:0] s_adc1_tdata,
    input  wire         s_adc1_tvalid,
    output wire         s_adc1_tready,

    // Exported to Stage B1 DSP & 100GbE shell
    output wire         rf_clk_out,
    output wire         rf_rstn_out,
    output wire [127:0] adc0_tdata_out,
    output wire         adc0_tvalid_out,
    output wire         b1_tx_en_out,
    output wire         b1_dsp_rst_out,
    output wire [15:0]  b1_cfg_epoch_out,
    output wire [2:0]   b1_n_tones_rf_out,
    output wire [7:0]   b1_dec_factor_rf_out,
    output wire [7:0]   b1_dec_factor_axi_out,
    output wire         b1_ext_pps_en_axi_out,
    output reg          cfg_we_out,
    output reg  [1:0]   cfg_tone_sel_out,
    output reg  [9:0]   cfg_bin_out,
    output reg  [23:0]  cfg_step_out,

    // Status from Stage B1 DDC/Packer & CMAC
    input  wire [31:0]  b1_tx_pkts_in,
    input  wire [31:0]  b1_fifo_drops_in,
    input  wire [31:0]  cmac_stat_in,
    input  wire [31:0]  cmac_tx_udp_in,
    input  wire [31:0]  b1_sat_cnt_in,
    input  wire [31:0]  b1_pps_sec_in,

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
    reg [31:0] reg_ctrl     = 32'd0;
    reg [31:0] reg_cfg_addr = 32'd0;
    reg [31:0] reg_cfg_step = 32'd0;
    reg [31:0] reg_b1_cfg   = 32'h0000_0301; // dec_factor=3 (1 MS/s), n_tones=1
    reg        cfg_tog_axi  = 1'b0;
    reg [15:0] cap_count_axi = 16'd0;

    assign b1_tx_en_out          = reg_ctrl[3];
    assign b1_cfg_epoch_out      = (reg_ctrl[31:16] == 16'd0) ? 16'd1 : reg_ctrl[31:16];
    assign b1_dec_factor_axi_out = (reg_b1_cfg[15:8] == 8'd0) ? 8'd1 : reg_b1_cfg[15:8];
    assign b1_ext_pps_en_axi_out = reg_b1_cfg[16];

    // Sync CTRL, B1_CFG & cfg_tog -> rf_clk
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg [4:0]  ctrl_m1  = 5'd0,  ctrl_rf  = 5'd0;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg [2:0]  nt_m1    = 3'd1,  nt_rf    = 3'd1;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg [7:0]  dec_m1   = 8'd3,  dec_rf   = 8'd3;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg        cfg_t1   = 1'b0,  cfg_t2   = 1'b0, cfg_t3 = 1'b0;
    reg cap_arm_prev_rf = 1'b0;

    always @(posedge rf_clk) begin
        if (!rf_rstn) begin
            ctrl_m1          <= 5'd0;
            ctrl_rf          <= 5'd0;
            nt_m1            <= 3'd1;
            nt_rf            <= 3'd1;
            dec_m1           <= 8'd3;
            dec_rf           <= 8'd3;
            cap_arm_prev_rf  <= 1'b0;
            cfg_t1           <= 1'b0;
            cfg_t2           <= 1'b0;
            cfg_t3           <= 1'b0;
            cfg_we_out       <= 1'b0;
            cfg_tone_sel_out <= 2'd0;
            cfg_bin_out      <= 10'd0;
            cfg_step_out     <= 24'd0;
        end else begin
            ctrl_m1          <= reg_ctrl[4:0];
            ctrl_rf          <= ctrl_m1;
            nt_m1            <= reg_b1_cfg[2:0];
            nt_rf            <= nt_m1;
            dec_m1           <= reg_b1_cfg[15:8];
            dec_rf           <= dec_m1;
            cap_arm_prev_rf  <= ctrl_rf[1];
            cfg_t1           <= cfg_tog_axi;
            cfg_t2           <= cfg_t1;
            cfg_t3           <= cfg_t2;
            cfg_we_out       <= (cfg_t2 ^ cfg_t3);
            if (cfg_t2 ^ cfg_t3) begin
                cfg_tone_sel_out <= reg_cfg_addr[1:0];
                cfg_bin_out      <= reg_cfg_addr[25:16];
                cfg_step_out     <= reg_cfg_step[23:0];
            end
        end
    end

    wire dac_play_rf  = ctrl_rf[0];
    wire cap_start_rf = ctrl_rf[1] && !cap_arm_prev_rf;
    wire dac_cw_rf    = ctrl_rf[2];
    assign b1_dsp_rst_out       = ctrl_rf[4];
    assign b1_n_tones_rf_out    = nt_rf;
    assign b1_dec_factor_rf_out = dec_rf;

    // Banked Dual-Clock BRAMs (DAC0/1 + ADC0/1)
    reg [18:0] aw_addr_r = 19'd0;
    reg [31:0] w_data_r  = 32'd0;
    reg        aw_seen   = 1'b0;
    reg        w_seen    = 1'b0;
    wire       do_write  = aw_seen && w_seen && !s_axi_bvalid;

    wire       wr_csr    = do_write && (aw_addr_r[18:16] == 3'd0);
    wire       wr_dac0   = do_write && (aw_addr_r[18:16] == 3'd1);
    wire       wr_dac1   = do_write && (aw_addr_r[18:16] == 3'd2);

    reg [18:0] ar_addr_r  = 19'd0;
    reg [1:0]  rd_pipe    = 2'b00;
    wire       rd_accept  = s_axi_arvalid && s_axi_arready;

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

    reg        cap_busy_rf = 1'b0;
    reg        cap_done_rf = 1'b0;
    reg [12:0] adc_wr_addr = 13'd0;
    reg [127:0] adc0_d_r   = 128'd0;
    reg [127:0] adc1_d_r   = 128'd0;
    reg         adc_we_r   = 1'b0;
    reg [12:0]  adc_wa_r   = 13'd0;

    always @(posedge rf_clk) begin
        if (!rf_rstn) begin
            cap_busy_rf <= 1'b0;
            cap_done_rf <= 1'b0;
            adc_wr_addr <= 13'd0;
            adc_we_r    <= 1'b0;
            adc_wa_r    <= 13'd0;
        end else begin
            adc0_d_r <= s_adc0_tdata;
            adc1_d_r <= s_adc1_tdata;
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

            always @(posedge s_axi_aclk) begin
                if (wr_dac0 && (aw_addr_r[4:2] == g[2:0]))
                    mem_dac0[aw_addr_r[15:5]] <= w_data_r;
                if (wr_dac1 && (aw_addr_r[4:2] == g[2:0]))
                    mem_dac1[aw_addr_r[15:5]] <= w_data_r;
                q0_a <= mem_dac0[ar_addr_r[15:5]];
                q1_a <= mem_dac1[ar_addr_r[15:5]];
            end
            always @(posedge rf_clk) begin
                q0_b <= mem_dac0[dac_rd_addr];
                q1_b <= mem_dac1[dac_rd_addr];
            end
            assign dac0_axi_q[g]          = q0_a;
            assign dac1_axi_q[g]          = q1_a;
            assign dac0_rf_q[g*32 +: 32]  = q0_b;
            assign dac1_rf_q[g*32 +: 32]  = q1_b;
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
            m_dac0_tdata <= dac0_rf_q;
            m_dac1_tdata <= dac1_rf_q;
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

    // Sample external status into s_axi_aclk (async diagnostic counters)
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg [31:0] s_pkts_m1, s_pkts_axi;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg [31:0] s_drps_m1, s_drps_axi;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg [31:0] s_csta_m1, s_csta_axi;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg [31:0] s_cudp_m1, s_cudp_axi;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg [31:0] s_sat_m1,  s_sat_axi;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg [31:0] s_pps_m1,  s_pps_axi;
    always @(posedge s_axi_aclk) begin
        s_pkts_m1  <= b1_tx_pkts_in;    s_pkts_axi <= s_pkts_m1;
        s_drps_m1  <= b1_fifo_drops_in; s_drps_axi <= s_drps_m1;
        s_csta_m1  <= cmac_stat_in;     s_csta_axi <= s_csta_m1;
        s_cudp_m1  <= cmac_tx_udp_in;   s_cudp_axi <= s_cudp_m1;
        s_sat_m1   <= b1_sat_cnt_in;    s_sat_axi  <= s_sat_m1;
        s_pps_m1   <= b1_pps_sec_in;    s_pps_axi  <= s_pps_m1;
    end

    // AXI4-Lite Write FSM
    always @(posedge s_axi_aclk) begin
        if (!s_axi_aresetn) begin
            s_axi_awready <= 1'b0;
            s_axi_wready  <= 1'b0;
            s_axi_bvalid  <= 1'b0;
            aw_seen       <= 1'b0;
            w_seen        <= 1'b0;
            reg_ctrl      <= 32'd0;
            reg_cfg_addr  <= 32'd0;
            reg_cfg_step  <= 32'd0;
            reg_b1_cfg    <= 32'h0000_0301;
            cfg_tog_axi   <= 1'b0;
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
                    case (aw_addr_r[5:2])
                        4'h0: reg_ctrl     <= w_data_r;
                        4'h4: reg_cfg_addr <= w_data_r;
                        4'h5: begin
                            reg_cfg_step <= w_data_r;
                            cfg_tog_axi  <= ~cfg_tog_axi;
                        end
                        4'h6: reg_b1_cfg   <= w_data_r;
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
                        case (ar_addr_r[5:2])
                            4'h0: s_axi_rdata <= reg_ctrl;
                            4'h1: s_axi_rdata <= {cap_count_axi, 14'd0, st_axi};
                            4'h2: s_axi_rdata <= rfclk_counts;
                            4'h3: s_axi_rdata <= 32'hAF51_B101;
                            4'h4: s_axi_rdata <= reg_cfg_addr;
                            4'h5: s_axi_rdata <= reg_cfg_step;
                            4'h6: s_axi_rdata <= reg_b1_cfg;
                            4'h8: s_axi_rdata <= s_pkts_axi;
                            4'h9: s_axi_rdata <= s_drps_axi;
                            4'hA: s_axi_rdata <= s_csta_axi;
                            4'hB: s_axi_rdata <= s_cudp_axi;
                            4'hC: s_axi_rdata <= s_sat_axi;
                            4'hD: s_axi_rdata <= s_pps_axi;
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
