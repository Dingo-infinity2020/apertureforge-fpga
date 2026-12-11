`timescale 1ns / 1ps
module t510_rfdc_r2_engine_wrap (
    (* X_INTERFACE_INFO = "xilinx.com:signal:clock:1.0 s_axi_aclk CLK" *)
    (* X_INTERFACE_PARAMETER = "ASSOCIATED_BUSIF s_axi, ASSOCIATED_RESET s_axi_aresetn" *)
    input  wire         s_axi_aclk,
    (* X_INTERFACE_INFO = "xilinx.com:signal:reset:1.0 s_axi_aresetn RST" *)
    (* X_INTERFACE_PARAMETER = "POLARITY ACTIVE_LOW" *)
    input  wire         s_axi_aresetn,
    input  wire [18:0]  s_axi_awaddr,
    input  wire         s_axi_awvalid,
    output wire         s_axi_awready,
    input  wire [31:0]  s_axi_wdata,
    input  wire [3:0]   s_axi_wstrb,
    input  wire         s_axi_wvalid,
    output wire         s_axi_wready,
    output wire [1:0]   s_axi_bresp,
    output wire         s_axi_bvalid,
    input  wire         s_axi_bready,
    input  wire [18:0]  s_axi_araddr,
    input  wire         s_axi_arvalid,
    output wire         s_axi_arready,
    output wire [31:0]  s_axi_rdata,
    output wire [1:0]   s_axi_rresp,
    output wire         s_axi_rvalid,
    input  wire         s_axi_rready,

    (* X_INTERFACE_INFO = "xilinx.com:signal:clock:1.0 rf_clk CLK" *)
    (* X_INTERFACE_PARAMETER = "ASSOCIATED_BUSIF m_dac0:m_dac1:s_adc0:s_adc1, ASSOCIATED_RESET rf_rstn, FREQ_HZ 384000000" *)
    input  wire         rf_clk,
    (* X_INTERFACE_INFO = "xilinx.com:signal:reset:1.0 rf_rstn RST" *)
    (* X_INTERFACE_PARAMETER = "POLARITY ACTIVE_LOW" *)
    input  wire         rf_rstn,
    output wire [255:0] m_dac0_tdata,
    output wire         m_dac0_tvalid,
    input  wire         m_dac0_tready,
    output wire [255:0] m_dac1_tdata,
    output wire         m_dac1_tvalid,
    input  wire         m_dac1_tready,
    input  wire [127:0] s_adc0_tdata,
    input  wire         s_adc0_tvalid,
    output wire         s_adc0_tready,
    input  wire [127:0] s_adc1_tdata,
    input  wire         s_adc1_tvalid,
    output wire         s_adc1_tready,

    output wire         led_dac_active,
    output wire         led_cap_done,
    output wire         clk_main_sel
);
    assign clk_main_sel = 1'b0; // Select onboard 10 MHz TCXO into LMK04828

    t510_rfdc_r2_engine #(.WINDOW_CYCLES(10000000)) u_eng (
        .s_axi_aclk     (s_axi_aclk),
        .s_axi_aresetn  (s_axi_aresetn),
        .s_axi_awaddr   (s_axi_awaddr),
        .s_axi_awvalid  (s_axi_awvalid),
        .s_axi_awready  (s_axi_awready),
        .s_axi_wdata    (s_axi_wdata),
        .s_axi_wstrb    (s_axi_wstrb),
        .s_axi_wvalid   (s_axi_wvalid),
        .s_axi_wready   (s_axi_wready),
        .s_axi_bresp    (s_axi_bresp),
        .s_axi_bvalid   (s_axi_bvalid),
        .s_axi_bready   (s_axi_bready),
        .s_axi_araddr   (s_axi_araddr),
        .s_axi_arvalid  (s_axi_arvalid),
        .s_axi_arready  (s_axi_arready),
        .s_axi_rdata    (s_axi_rdata),
        .s_axi_rresp    (s_axi_rresp),
        .s_axi_rvalid   (s_axi_rvalid),
        .s_axi_rready   (s_axi_rready),
        .rf_clk         (rf_clk),
        .rf_rstn        (rf_rstn),
        .m_dac0_tdata   (m_dac0_tdata),
        .m_dac0_tvalid  (m_dac0_tvalid),
        .m_dac0_tready  (m_dac0_tready),
        .m_dac1_tdata   (m_dac1_tdata),
        .m_dac1_tvalid  (m_dac1_tvalid),
        .m_dac1_tready  (m_dac1_tready),
        .s_adc0_tdata   (s_adc0_tdata),
        .s_adc0_tvalid  (s_adc0_tvalid),
        .s_adc0_tready  (s_adc0_tready),
        .s_adc1_tdata   (s_adc1_tdata),
        .s_adc1_tvalid  (s_adc1_tvalid),
        .s_adc1_tready  (s_adc1_tready),
        .led_dac_active (led_dac_active),
        .led_cap_done   (led_cap_done)
    );
endmodule
