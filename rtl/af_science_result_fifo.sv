// Finite synchronous output queue. No implicit drop or overwrite on full.
`default_nettype none
module af_science_result_fifo #(parameter integer WIDTH=348,DEPTH=16,AW=$clog2(DEPTH))(
 input wire clk,rst_n,flush,input wire s_valid,output wire s_ready,input wire [WIDTH-1:0] s_data,
 output wire m_valid,input wire m_ready,output wire [WIDTH-1:0] m_data,
 output wire [AW:0] occupancy
);
 (* ram_style="distributed" *) reg [WIDTH-1:0] mem[0:DEPTH-1];
 reg [AW-1:0] wp,rp;reg [AW:0] count;
 wire live=rst_n && !flush;
 assign s_ready=live && count<DEPTH;assign m_valid=live && count!=0;
 assign m_data=mem[rp];assign occupancy=count;
 wire push=s_valid&&s_ready,pop=m_valid&&m_ready;
 always @(posedge clk)begin
  if(!rst_n || flush)begin wp<=0;rp<=0;count<=0;end
  else begin
   if(push)begin mem[wp]<=s_data;wp<=wp+1;end
   if(pop)rp<=rp+1;
   case({push,pop})2'b10:count<=count+1;2'b01:count<=count-1;default:begin end endcase
  end
 end
endmodule
`default_nettype wire
