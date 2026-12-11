// Board-only clock observer. SYS_CLK is the sole package pin; no external outputs.
module af_board_clock_smoke(input wire SYS_CLK);
 reg [31:0] counter=0;
 always @(posedge SYS_CLK)counter<=counter+1'b1;
 af_clock_vio observe(.clk(SYS_CLK),.probe_in0(32'haf000001),.probe_in1(counter));
endmodule
