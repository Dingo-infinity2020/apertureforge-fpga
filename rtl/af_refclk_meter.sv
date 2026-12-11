// Registered Gray crossing; only synchronized Gray values enter the SYS_CLK domain.
module af_refclk_meter(input wire sample_clk,input wire measured_clk,input wire sample,
 output reg[31:0] delta=0);
 reg[31:0] binary=0;
 (* DONT_TOUCH="TRUE" *) reg[31:0] gray=0;
 wire[31:0] next_binary=binary+1'b1;
 always @(posedge measured_clk)begin binary<=next_binary;gray<=next_binary^(next_binary>>1);end
 (* ASYNC_REG="TRUE" *) reg[31:0] sync1=0,sync2=0;
 reg[31:0] previous=0;
 function automatic[31:0] decode(input[31:0] value);
  integer n;begin for(n=0;n<32;n=n+1)decode[n]=^(value>>n);end
 endfunction
 always @(posedge sample_clk)begin
  sync1<=gray;sync2<=sync1;
  if(sample)begin delta<=decode(sync2)-previous;previous<=decode(sync2);end
 end
endmodule
