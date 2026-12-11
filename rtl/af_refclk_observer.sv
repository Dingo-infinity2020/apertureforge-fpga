// Passive /16 reference-clock observation. No GT channel, PLL, I2C or output pad.
module af_refclk_observer #(parameter integer WINDOW_CYCLES=10000000)(
 input wire SYS_CLK,input wire[2:0] ref_p,ref_n,
 output reg[31:0] sys_count=0,window_id=0,
 output wire[31:0] delta0,delta1,delta2);
 reg[31:0] timer=0;
 wire sample=timer==WINDOW_CYCLES-1;
 always @(posedge SYS_CLK)begin
  sys_count<=sys_count+1'b1;
  if(sample)begin timer<=0;window_id<=window_id+1'b1;end else timer<=timer+1'b1;
 end
 wire[31:0] deltas[0:2];
 genvar n;
 generate for(n=0;n<3;n=n+1)begin:channels
  wire div2,monitor_clk;
  // 00 bypasses; 01 divides by TWO, verified against the 2025.1 primitive model.
  IBUFDS_GTE4 #(.REFCLK_HROW_CK_SEL(2'b01),.REFCLK_EN_TX_PATH(1'b0),.REFCLK_ICNTL_RX(2'b00))
   ref_input(.I(ref_p[n]),.IB(ref_n[n]),.CEB(1'b0),.O(),.ODIV2(div2));
  BUFG_GT #(.SIM_DEVICE("ULTRASCALE_PLUS")) monitor_buf(.I(div2),.O(monitor_clk),
   .CE(1'b1),.CEMASK(1'b0),.CLR(1'b0),.CLRMASK(1'b0),.DIV(3'b111));
  af_refclk_meter meter(.sample_clk(SYS_CLK),.measured_clk(monitor_clk),.sample(sample),.delta(deltas[n]));
 end endgenerate
 assign delta0=deltas[0];assign delta1=deltas[1];assign delta2=deltas[2];
endmodule
