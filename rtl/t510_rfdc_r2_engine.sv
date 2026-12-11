`timescale 1ns / 1ps
`default_nettype none
// Stage R2 Dual-Channel RFDC Loopback Engine (AF510002, MicroPhase T510 xczu47dr)
// - Single 512 KB AXI4-Lite slave (100 MHz PS domain) + 384 MHz RFDC AXIS domain:
//     0x00000: CTRL    [0]=dac_play_en, [1]=cap_arm (rising edge), [2]=dac_dc_cw_en
//     0x00004: STATUS  [0]=cap_done, [1]=cap_busy, [15:2]=0, [31:16]=cap_count
//     0x00008: RFCLK   measured rf_clk cycles per 100 ms (10,000,000 axi_aclk cycles -> 38,400,000 = 384 MHz)
//     0x0000C: VERSION 32'hAF51_0002
//     0x10000..0x1FFFF (64 KB):  DAC0 waveform BRAM (2,048 x 256b = 16,384 complex I/Q @ 3.072 GSPS)
//     0x20000..0x2FFFF (64 KB):  DAC1 waveform BRAM (2,048 x 256b = 16,384 complex I/Q @ 3.072 GSPS)
//     0x40000..0x5FFFF (128 KB): ADC0 capture  BRAM (8,192 x 128b = 65,536 real samples @ 3.072 GSPS)
//     0x60000..0x7FFFF (128 KB): ADC1 capture  BRAM (8,192 x 128b = 65,536 real samples @ 3.072 GSPS)
module t510_rfdc_r2_engine #(
    parameter integer WINDOW_CYCLES = 10000000 // 100 ms @ 100 MHz s_axi_aclk
) (
    // AXI4-Lite Slave (100 MHz PS domain)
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

    // RFDC AXIS domain (384 MHz)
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

    output wire         led_dac_active,
    output wire         led_cap_done
);
    assign s_axi_bresp   = 2'b00;
    assign s_axi_rresp   = 2'b00;
    assign m_dac0_tvalid = 1'b1;
    assign m_dac1_tvalid = 1'b1;
    assign s_adc0_tready = 1'b1;
    assign s_adc1_tready = 1'b1;

    // -------------------------------------------------------------------------
    // 100 ms rf_clk frequency meter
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
    // Control & Status Registers (AXI-Lite domain)
    // -------------------------------------------------------------------------
    reg [31:0] reg_ctrl = 32'd0;
    reg [15:0] cap_count_axi = 16'd0;

    // Synchronize CTRL -> rf_clk
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg [2:0] ctrl_m1 = 3'd0, ctrl_rf = 3'd0;
    reg cap_arm_prev_rf = 1'b0;
    always @(posedge rf_clk) begin
        if (!rf_rstn) begin
            ctrl_m1         <= 3'd0;
            ctrl_rf         <= 3'd0;
            cap_arm_prev_rf <= 1'b0;
        end else begin
            ctrl_m1         <= reg_ctrl[2:0];
            ctrl_rf         <= ctrl_m1;
            cap_arm_prev_rf <= ctrl_rf[1];
        end
    end

    wire dac_play_rf  = ctrl_rf[0];
    wire cap_start_rf = ctrl_rf[1] && !cap_arm_prev_rf;
    wire dac_cw_rf    = ctrl_rf[2];

    // -------------------------------------------------------------------------
    // Banked Dual-Clock BRAMs (zero asymmetric inference issues)
    //   DAC0/DAC1: 8 sub-banks x (2,048 x 32b) -> Port A 32b WR/RD, Port B 256b RD
    //   ADC0/ADC1: 4 sub-banks x (8,192 x 32b) -> Port B 128b WR,   Port A 32b RD
    // -------------------------------------------------------------------------
    reg [18:0] aw_addr_r = 19'd0;
    reg [31:0] w_data_r  = 32'd0;
    reg        aw_seen   = 1'b0;
    reg        w_seen    = 1'b0;
    wire       do_write  = aw_seen && w_seen && !s_axi_bvalid;

    wire       wr_csr    = do_write && (aw_addr_r[18:16] == 3'd0);
    wire       wr_dac0   = do_write && (aw_addr_r[18:16] == 3'd1);
    wire       wr_dac1   = do_write && (aw_addr_r[18:16] == 3'd2);

    // AXI-Lite Read pipeline (2-cycle BRAM read latency)
    reg [18:0] ar_addr_r  = 19'd0;
    reg [1:0]  rd_pipe    = 2'b00;
    wire       rd_accept  = s_axi_arvalid && s_axi_arready;

    // DAC playback counter (rf_clk)
    reg [10:0] dac_rd_addr = 11'd0;
    always @(posedge rf_clk) begin
        if (!rf_rstn || !dac_play_rf)
            dac_rd_addr <= 11'd0;
        else
            dac_rd_addr <= dac_rd_addr + 11'd1;
    end

    // ADC capture state machine (rf_clk)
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

    // Sync status rf_clk -> s_axi_aclk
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

    // DAC0 & DAC1 8x(2048x32b) BRAM banks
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

    // Full-scale/2 DC I=16384, Q=0 -> pure NCO CW tone at 2.304 GHz when dac_cw_rf=1
    localparam logic [255:0] CW_DC_WORD = {8{16'sd0, 16'sd16384}};
    always @(posedge rf_clk) begin
        if (!rf_rstn) begin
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

    // ADC0 & ADC1 4x(8192x32b) BRAM banks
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
    // AXI4-Lite Write & Read FSM
    // -------------------------------------------------------------------------
    always @(posedge s_axi_aclk) begin
        if (!s_axi_aresetn) begin
            s_axi_awready <= 1'b0;
            s_axi_wready  <= 1'b0;
            s_axi_bvalid  <= 1'b0;
            aw_seen       <= 1'b0;
            w_seen        <= 1'b0;
            reg_ctrl      <= 32'd0;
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
                if (wr_csr && aw_addr_r[3:2] == 2'd0)
                    reg_ctrl <= w_data_r;
                aw_seen      <= 1'b0;
                w_seen       <= 1'b0;
                s_axi_bvalid <= 1'b1;
            end else if (s_axi_bvalid && s_axi_bready) begin
                s_axi_bvalid <= 1'b0;
            end
        end
    end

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
                        case (ar_addr_r[3:2])
                            2'd0: s_axi_rdata <= reg_ctrl;
                            2'd1: s_axi_rdata <= {cap_count_axi, 14'd0, st_axi};
                            2'd2: s_axi_rdata <= rfclk_counts;
                            2'd3: s_axi_rdata <= 32'hAF51_0002;
                        endcase
                    end
                    3'd1: s_axi_rdata <= dac0_axi_q[ar_addr_r[4:2]];
                    3'd2: s_axi_rdata <= dac1_axi_q[ar_addr_r[4:2]];
                    3'd4, 3'd5: s_axi_rdata <= adc0_axi_q[ar_addr_r[3:2]];
                    3'd6, 3'd7: s_axi_rdata <= adc1_axi_q[ar_addr_r[3:2]];
                    default: s_axi_rdata <= 32'hDEAD_BEEF;
                endcase
            end else if (s_axi_rvalid && s_axi_rready) begin
                s_axi_rvalid <= 1'b0;
            end
        end
    end
endmodule
`default_nettype wire
