`timescale 1ns/1ps
`default_nettype none
`include "m4_beam_config.svh"
module tb_af_beam_l1;
 reg clk=0;always #4 clk=~clk;
 reg rst_n=0,flush=0,wv=0,cv=0,sv=0,mr=0,sp=1;
 reg [10:0] wi=0;reg [31:0] wd=0;reg [63:0] ver=0,ss=0,sg=0;
 reg [127:0] sd=0;reg [15:0] src=0;reg [2:0] snap=0;
 wire wr,cr,sr,mv,fault;wire signed[35:0] xr,xi,yr,yi;
 wire [63:0] ms,mg,mver;wire[2:0] mt;wire[8:0] mc;
 reg [31:0] weights[0:4095];reg [127:0] data[0:6143];reg [143:0] gold[0:23];
 integer cycles=0,outputs=0,phase=0,held=0,blocked=0,switch_wait=0;reg[347:0] held_data;
 af_beam_l1 dut(.clk(clk),.rst_n(rst_n),.flush(flush),.weight_valid(wv),.weight_ready(wr),.weight_input(wi),.weight_data(wd),
  .commit_valid(cv),.commit_ready(cr),.commit_version(ver),
  .s_valid(sv),.s_ready(sr),.s_data(sd),.s_source(src),.s_snapshot(snap),.s_sequence(ss),.s_generation(sg),.s_present(sp),
  .m_valid(mv),.m_ready(mr),.m_xr(xr),.m_xi(xi),.m_yr(yr),.m_yi(yi),.m_sequence(ms),.m_generation(mg),.m_weight_version(mver),.m_snapshot(mt),.m_sources(mc),.fault(fault));
 task automatic load_weights(input integer p);
  integer i;begin
   for(i=0;i<2048;i=i+1)begin @(negedge clk);wv=1;wi=i;wd=weights[p*2048+i];do @(posedge clk);while(!wr);end
   @(negedge clk);wv=0;cv=1;ver=p+101;
   do @(posedge clk);while(!cr);@(negedge clk);cv=0;
  end
 endtask
 task automatic send_block(input integer p,input integer b);
  integer t,s,offset;begin
   for(t=0;t<8;t=t+1)for(s=0;s<256;s=s+1)begin
    @(negedge clk);sv=1;src=s;snap=t;ss=b;sg=p+1;
    offset=(p==0?0:2048)+b*2048+t*256+s;sd=data[offset];sp=p==0?1:(b==0 && s%3!=1);
    do @(posedge clk);while(!sr);@(negedge clk);sv=0;
   end
  end
 endtask
 always @(negedge clk)mr=cycles%19<11;
 always @(posedge clk)begin
  cycles=cycles+1;if(cycles>100000)$fatal(1,"beam timeout");
  if(rst_n && !flush)begin
   if(fault)$fatal(1,"beam metadata fault");
   if(held && (!mv || {yi,yr,xi,xr,ms,mg,mver,mt,mc}!==held_data))$fatal(1,"beam output unstable");
   held=mv&&!mr;held_data={yi,yr,xi,xr,ms,mg,mver,mt,mc};
   if(cv && !cr)switch_wait=switch_wait+1;
   if(cv && cr && dut.block_live)$fatal(1,"coefficient version switched within block");
   if(mv&&!mr)blocked=blocked+1;
   if(mv&&mr)begin
    if({yi,yr,xi,xr}!==gold[outputs])$fatal(1,"beam exact numeric mismatch output=%0d got=%h expected=%h",outputs,{yi,yr,xi,xr},gold[outputs]);
    if(mt!==3'(outputs%8) || ms!==64'(outputs<8?0:(outputs-8)/8) || mg!==64'(phase+1) || mver!==64'(phase+101))$fatal(1,"beam output metadata mismatch");
    if(mc!==(phase==0?9'd256:(outputs<16?9'd171:9'd0)))$fatal(1,"valid source count mismatch count=%0d",mc);
    outputs=outputs+1;
   end
  end else held=0;
 end
 initial begin
  $readmemh(`M4_BEAM_DATA,data);$readmemh(`M4_BEAM_WEIGHTS,weights);$readmemh(`M4_BEAM_GOLD,gold);
  repeat(20)@(negedge clk);rst_n=1;
  load_weights(0);
  // Write inactive bank while old coefficients are being used, then hold a
  // commit request through the rest of the block. Producer must keep flowing.
  fork begin send_block(0,0);end begin wait(dut.block_live);load_weights(1);end join
  wait(outputs==8);if(switch_wait==0)$fatal(1,"no pending mid-block commit tested");
  phase=1;send_block(1,0);send_block(1,1);wait(outputs==24);
  if(blocked==0)$fatal(1,"beam consumer never stalled");
  @(negedge clk);flush=1;@(negedge clk);flush=0;
  if(sr || mv)$fatal(1,"flush retained configured data");
  begin integer fd;fd=$fopen(`M4_BEAM_PASS,"w");$fwrite(fd,"PASS frames=24 antennas=1024 polarizations=2 runtime_weights=1 extreme_sum=1 missing_zero=1 weight_switch=1 pending_commit=1 backpressure=1 flush=1\n");$fclose(fd);end
  $display("AF_BEAM_L1_PASS");$finish;
 end
endmodule
`default_nettype wire
