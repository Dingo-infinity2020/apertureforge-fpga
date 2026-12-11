`default_nettype none
// ApertureForge PCIe Gen3 x8 XDMA Smoke + 64KB BRAM Loopback + VIO Observer (AF000008)
// - FNIC-KU5P (xcku5p-ffvb676-1-i), PCIE40E4_X0Y0, Bank 225+224 (GTY X0Y7..X0Y0, lane_order=Top)
// - 100 MHz PCIe RefClk on AB7/AB6 (MGTREFCLK0P/N_224), PERSTN0 on T19 (LVCMOS12 PULLUP)
// - 1x H2C + 1x C2H AXI-MM 256-bit @ 250 MHz connected to 64KB on-chip BRAM
// - VIO (SYS_CLK 100 MHz domain) observes user_lnk_up, axi_aresetn, perstn, msi_enable,
//   pcie_refclk (~100 MHz), axi_aclk (~250 MHz), and AXI write/read beat counters.
// - Does not touch Si5338 I2C or Flash; UNUSEDPIN=Pullnone preserves board state.
module af_board_pcie_xdma_smoke #(
    parameter integer WINDOW_CYCLES = 10000000
) (
    input  wire       SYS_CLK,
    input  wire       pcie_refclk_p,
    input  wire       pcie_refclk_n,
    input  wire       pcie_reset_n,
    input  wire [7:0] pcie_rx_p,
    input  wire [7:0] pcie_rx_n,
    output wire [7:0] pcie_tx_p,
    output wire [7:0] pcie_tx_n
);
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
    // PCIe RefClk IBUFDS_GTE4 + PERSTN0 IBUF
    // -------------------------------------------------------------------------
    wire pcie_sys_clk;
    wire pcie_sys_clk_gt;
    wire pcie_sys_rst_n;

    IBUFDS_GTE4 #(
        .REFCLK_EN_TX_PATH (1'b0),
        .REFCLK_HROW_CK_SEL(2'b00),
        .REFCLK_ICNTL_RX   (2'b00)
    ) u_pcie_refclk_ibuf (
        .I     (pcie_refclk_p),
        .IB    (pcie_refclk_n),
        .CEB   (1'b0),
        .O     (pcie_sys_clk_gt),
        .ODIV2 (pcie_sys_clk)
    );

    IBUF u_pcie_rst_ibuf (
        .I (pcie_reset_n),
        .O (pcie_sys_rst_n)
    );

    // -------------------------------------------------------------------------
    // XDMA Gen3 x8 IP (PCIE40E4_X0Y0, 256-bit AXI-MM @ 250 MHz, Device ID 0x9038)
    // -------------------------------------------------------------------------
    wire         user_lnk_up;
    wire         axi_aclk;
    wire         axi_aresetn;
    wire         msi_enable;
    wire [2:0]   msi_vector_width;
    wire [0:0]   usr_irq_ack;

    wire [3:0]   m_axi_awid, m_axi_bid, m_axi_arid, m_axi_rid;
    wire [63:0]  m_axi_awaddr, m_axi_araddr;
    wire [7:0]   m_axi_awlen, m_axi_arlen;
    wire [2:0]   m_axi_awsize, m_axi_arsize, m_axi_awprot, m_axi_arprot;
    wire [1:0]   m_axi_awburst, m_axi_arburst, m_axi_bresp, m_axi_rresp;
    wire         m_axi_awlock, m_axi_arlock;
    wire [3:0]   m_axi_awcache, m_axi_arcache;
    wire         m_axi_awvalid, m_axi_awready;
    wire [255:0] m_axi_wdata, m_axi_rdata;
    wire [31:0]  m_axi_wstrb;
    wire         m_axi_wlast, m_axi_wvalid, m_axi_wready;
    wire         m_axi_bvalid, m_axi_bready;
    wire         m_axi_arvalid, m_axi_arready;
    wire         m_axi_rlast, m_axi_rvalid, m_axi_rready;

    af_xdma_smoke u_xdma (
        .sys_clk                  (pcie_sys_clk),
        .sys_clk_gt               (pcie_sys_clk_gt),
        .sys_rst_n                (pcie_sys_rst_n),
        .user_lnk_up              (user_lnk_up),
        .pci_exp_txp              (pcie_tx_p),
        .pci_exp_txn              (pcie_tx_n),
        .pci_exp_rxp              (pcie_rx_p),
        .pci_exp_rxn              (pcie_rx_n),
        .axi_aclk                 (axi_aclk),
        .axi_aresetn              (axi_aresetn),
        .usr_irq_req              (1'b0),
        .usr_irq_ack              (usr_irq_ack),
        .msi_enable               (msi_enable),
        .msi_vector_width         (msi_vector_width),
        .m_axi_awid               (m_axi_awid),
        .m_axi_awaddr             (m_axi_awaddr),
        .m_axi_awlen              (m_axi_awlen),
        .m_axi_awsize             (m_axi_awsize),
        .m_axi_awburst            (m_axi_awburst),
        .m_axi_awprot             (m_axi_awprot),
        .m_axi_awvalid            (m_axi_awvalid),
        .m_axi_awready            (m_axi_awready),
        .m_axi_awlock             (m_axi_awlock),
        .m_axi_awcache            (m_axi_awcache),
        .m_axi_wdata              (m_axi_wdata),
        .m_axi_wstrb              (m_axi_wstrb),
        .m_axi_wlast              (m_axi_wlast),
        .m_axi_wvalid             (m_axi_wvalid),
        .m_axi_wready             (m_axi_wready),
        .m_axi_bid                (m_axi_bid),
        .m_axi_bresp              (m_axi_bresp),
        .m_axi_bvalid             (m_axi_bvalid),
        .m_axi_bready             (m_axi_bready),
        .m_axi_arid               (m_axi_arid),
        .m_axi_araddr             (m_axi_araddr),
        .m_axi_arlen              (m_axi_arlen),
        .m_axi_arsize             (m_axi_arsize),
        .m_axi_arburst            (m_axi_arburst),
        .m_axi_arprot             (m_axi_arprot),
        .m_axi_arvalid            (m_axi_arvalid),
        .m_axi_arready            (m_axi_arready),
        .m_axi_arlock             (m_axi_arlock),
        .m_axi_arcache            (m_axi_arcache),
        .m_axi_rid                (m_axi_rid),
        .m_axi_rdata              (m_axi_rdata),
        .m_axi_rresp              (m_axi_rresp),
        .m_axi_rlast              (m_axi_rlast),
        .m_axi_rvalid             (m_axi_rvalid),
        .m_axi_rready             (m_axi_rready),
        .cfg_mgmt_addr            (19'd0),
        .cfg_mgmt_write           (1'b0),
        .cfg_mgmt_write_data      (32'd0),
        .cfg_mgmt_byte_enable     (4'd0),
        .cfg_mgmt_read            (1'b0),
        .cfg_mgmt_read_data       (),
        .cfg_mgmt_read_write_done ()
    );

    // -------------------------------------------------------------------------
    // 64 KB AXI BRAM Slave (2048 x 256-bit) for H2C/C2H DMA loopback verification
    // -------------------------------------------------------------------------
    wire         bram_rst_a, bram_clk_a, bram_en_a;
    wire [31:0]  bram_we_a;
    wire [15:0]  bram_addr_a;
    wire [255:0] bram_wrdata_a, bram_rddata_a;

    af_xdma_bram_ctrl u_bram_ctrl (
        .s_axi_aclk    (axi_aclk),
        .s_axi_aresetn (axi_aresetn),
        .s_axi_awid    (m_axi_awid),
        .s_axi_awaddr  (m_axi_awaddr[15:0]),
        .s_axi_awlen   (m_axi_awlen),
        .s_axi_awsize  (m_axi_awsize),
        .s_axi_awburst (m_axi_awburst),
        .s_axi_awlock  (m_axi_awlock),
        .s_axi_awcache (m_axi_awcache),
        .s_axi_awprot  (m_axi_awprot),
        .s_axi_awvalid (m_axi_awvalid),
        .s_axi_awready (m_axi_awready),
        .s_axi_wdata   (m_axi_wdata),
        .s_axi_wstrb   (m_axi_wstrb),
        .s_axi_wlast   (m_axi_wlast),
        .s_axi_wvalid  (m_axi_wvalid),
        .s_axi_wready  (m_axi_wready),
        .s_axi_bid     (m_axi_bid),
        .s_axi_bresp   (m_axi_bresp),
        .s_axi_bvalid  (m_axi_bvalid),
        .s_axi_bready  (m_axi_bready),
        .s_axi_arid    (m_axi_arid),
        .s_axi_araddr  (m_axi_araddr[15:0]),
        .s_axi_arlen   (m_axi_arlen),
        .s_axi_arsize  (m_axi_arsize),
        .s_axi_arburst (m_axi_arburst),
        .s_axi_arlock  (m_axi_arlock),
        .s_axi_arcache (m_axi_arcache),
        .s_axi_arprot  (m_axi_arprot),
        .s_axi_arvalid (m_axi_arvalid),
        .s_axi_arready (m_axi_arready),
        .s_axi_rid     (m_axi_rid),
        .s_axi_rdata   (m_axi_rdata),
        .s_axi_rresp   (m_axi_rresp),
        .s_axi_rlast   (m_axi_rlast),
        .s_axi_rvalid  (m_axi_rvalid),
        .s_axi_rready  (m_axi_rready),
        .bram_rst_a    (bram_rst_a),
        .bram_clk_a    (bram_clk_a),
        .bram_en_a     (bram_en_a),
        .bram_we_a     (bram_we_a),
        .bram_addr_a   (bram_addr_a),
        .bram_wrdata_a (bram_wrdata_a),
        .bram_rddata_a (bram_rddata_a)
    );

    af_xdma_bram u_bram (
        .clka      (bram_clk_a),
        .rsta      (bram_rst_a),
        .ena       (bram_en_a),
        .wea       (bram_we_a),
        .addra     (bram_addr_a[15:5]),
        .dina      (bram_wrdata_a),
        .douta     (bram_rddata_a),
        .rsta_busy ()
    );

    // -------------------------------------------------------------------------
    // AXI beat counters & clock meters
    // -------------------------------------------------------------------------
    reg [31:0] axi_wr_beats = 32'd0;
    reg [31:0] axi_rd_beats = 32'd0;
    always @(posedge axi_aclk) begin
        if (!axi_aresetn) begin
            axi_wr_beats <= 32'd0;
            axi_rd_beats <= 32'd0;
        end else begin
            if (m_axi_wvalid && m_axi_wready) axi_wr_beats <= axi_wr_beats + 32'd1;
            if (m_axi_rvalid && m_axi_rready) axi_rd_beats <= axi_rd_beats + 32'd1;
        end
    end

    wire [31:0] axiclk_counts;
    af_refclk_meter meter_axi_aclk (
        .sample_clk(SYS_CLK), .measured_clk(axi_aclk),
        .sample(sample_window), .delta(axiclk_counts)
    );

    // Synchronize status bits into SYS_CLK
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg [6:0] stat_m1 = 7'd0, stat_sys = 7'd0;
    always @(posedge SYS_CLK) begin
        stat_m1  <= {msi_vector_width, msi_enable, pcie_sys_rst_n, axi_aresetn, user_lnk_up};
        stat_sys <= stat_m1;
    end

    // Snapshot CDC for AXI beat counters (axi_aclk -> SYS_CLK)
    reg snap_req_sys = 1'b0;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg snap_req_m1 = 1'b0, snap_req_axi = 1'b0;
    reg snap_ack_axi = 1'b0;
    (* DONT_TOUCH = "TRUE" *) reg [63:0] snap_beats_axi = 64'd0;
    always @(posedge axi_aclk) begin
        snap_req_m1  <= snap_req_sys;
        snap_req_axi <= snap_req_m1;
        if (snap_req_axi != snap_ack_axi) begin
            snap_ack_axi   <= snap_req_axi;
            snap_beats_axi <= {axi_rd_beats, axi_wr_beats};
        end
    end

    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg snap_ack_m1 = 1'b0, snap_ack_sys = 1'b0;
    reg snap_ack_prev = 1'b0;
    reg [63:0] snap_beats_sys = 64'd0;
    always @(posedge SYS_CLK) begin
        snap_ack_m1   <= snap_ack_axi;
        snap_ack_sys  <= snap_ack_m1;
        snap_ack_prev <= snap_ack_sys;
        if (snap_ack_sys != snap_ack_prev) snap_beats_sys <= snap_beats_axi;
        if (sample_window && (snap_req_sys == snap_ack_sys)) snap_req_sys <= ~snap_req_sys;
    end

    wire [31:0] status_word = {
        window_id[15:0],     // [31:16]
        8'd0,                // [15:8]
        snap_ack_sys,        // [7]
        stat_sys             // [6:0]: [6:4]=msi_vec_w, [3]=msi_en, [2]=perstn, [1]=axi_aresetn, [0]=user_lnk_up
    };

    af_pcie_smoke_vio vio_inst (
        .clk       (SYS_CLK),
        .probe_in0 (32'hAF00_0008),
        .probe_in1 (status_word),
        .probe_in2 (window_id),
        .probe_in3 (axiclk_counts),
        .probe_in4 (snap_beats_sys[31:0]),
        .probe_in5 (snap_beats_sys[63:32])
    );
endmodule
`default_nettype wire
