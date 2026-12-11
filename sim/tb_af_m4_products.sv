`timescale 1ns/1ps
`default_nettype none
`include "m4_products_config.svh"
module tb_af_m4_products;
 reg clk=0;always #4 clk=~clk;reg rst_n=0,flush=0,sv=0,ready=0;
 wire sr,pv,pr,ov,fault;reg[143:0] sd=0;reg[63:0] seq=0;reg[2:0] snap=0;reg[8:0] cnt=0;
 wire signed[73:0] pi,pq,pu,ppv;wire[63:0] ps,pg,pw;wire[2:0] pt;wire[8:0] pc;
 wire signed[83:0] oi,oq,ou,ovv;wire[63:0] first,gen,version;wire[31:0] validframes,sources;
 reg[143:0] inputs[0:23];reg[303:0] products[0:23];reg[335:0] sums[0:2];
 integer cycles=0,frames=0,windows=0;reg negative=0;
 af_pol_products prod(.clk(clk),.rst_n(rst_n),.flush(flush),.s_valid(sv),.s_ready(sr),
 .s_xr(sd[143:108]),.s_xi(sd[107:72]),.s_yr(sd[71:36]),.s_yi(sd[35:0]),.s_sequence(seq),.s_generation(64'd9),.s_weight_version(64'd17),.s_snapshot(snap),.s_sources(cnt),
 .m_valid(pv),.m_ready(pr),.m_i(pi),.m_q(pq),.m_u(pu),.m_v(ppv),.m_sequence(ps),.m_generation(pg),.m_weight_version(pw),.m_snapshot(pt),.m_sources(pc));
 af_stokes_integrator integ(.clk(clk),.rst_n(rst_n),.flush(flush),.s_valid(pv),.s_ready(pr),.s_i(pi),.s_q(pq),.s_u(pu),.s_v(ppv),
 .s_sequence(ps),.s_generation(pg),.s_weight_version(pw),.s_snapshot(pt),.s_sources(pc),
 .m_valid(ov),.m_ready(ready),.m_i(oi),.m_q(oq),.m_u(ou),.m_v(ovv),.m_first_spectrum(first),.m_generation(gen),.m_weight_version(version),.m_valid_frames(validframes),.m_source_sum(sources),.fault(fault));
 always @(negedge clk)ready=cycles%41<4;
 always @(posedge clk)begin
  cycles=cycles+1;if(cycles>10000)$fatal(1,"products timeout");
  if(rst_n&&!flush&&!negative)begin
   if(fault)$fatal(1,"integration continuity fault");
   if(pv&&pr)begin
    if({{2{pi[73]}},pi,{2{pq[73]}},pq,{2{pu[73]}},pu,{2{ppv[73]}},ppv}!==products[frames])$fatal(1,"exact Stokes mismatch frame=%0d",frames);
    frames=frames+1;
   end
   if(ov&&ready)begin
    if({oi,oq,ou,ovv}!==sums[windows] || first!==64'(windows*8) || gen!=9 || version!=17 || validframes!==(windows==2?0:8) || sources!==(windows==2?0:2048))$fatal(1,"exact integral/metadata mismatch window=%0d",windows);
    windows=windows+1;
   end
  end
 end
 initial begin
  $readmemh(`M4_PRODUCTS_INPUT,inputs);$readmemh(`M4_PRODUCTS_PRODUCTS,products);$readmemh(`M4_PRODUCTS_SUM,sums);
  repeat(20)@(negedge clk);rst_n=1;
  begin integer n;for(n=0;n<24;n=n+1)begin @(negedge clk);sv=1;sd=inputs[n];seq=n/8;snap=n%8;cnt=n<16?256:0;do @(posedge clk);while(!sr);@(negedge clk);sv=0;end end
  wait(windows==3);if(frames!=24)$fatal(1,"product count mismatch");
  negative=1;
  @(negedge clk);sv=1;sd=inputs[8];seq=3;snap=0;cnt=256;
  do @(posedge clk);while(!sr);@(negedge clk);sv=0;wait(integ.count==1);
  @(negedge clk);sv=1;seq=3;snap=2; // one missing spectrum must not silently extend the window
  do @(posedge clk);while(!sr);@(negedge clk);sv=0;wait(fault);
  if(ov)$fatal(1,"noncontiguous integral was published");
  @(negedge clk);flush=1;@(negedge clk);flush=0;
  if(fault||ov)$fatal(1,"flush did not clear integration fault");
  @(negedge clk);sv=1;seq=4;snap=0;
  do @(posedge clk);while(!sr);@(negedge clk);sv=0;wait(integ.count==1);
  @(negedge clk);flush=1;@(negedge clk);flush=0;
  repeat(10)@(negedge clk);if(ov||integ.count!=0)$fatal(1,"partial integral survived flush");
  begin integer fd;fd=$fopen(`M4_PRODUCTS_PASS,"w");$fwrite(fd,"PASS frames=24 windows=3 stokes=4 extreme_36bit=1 missing_exposure=1 backpressure=1 noncontiguous_rejected=1 partial_flush=1\n");$fclose(fd);end
  $display("AF_PRODUCTS_PASS");$finish;
 end
endmodule
`default_nettype wire
