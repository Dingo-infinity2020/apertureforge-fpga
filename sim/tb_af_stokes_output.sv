`timescale 1ns/1ps
`default_nettype none
`include "m4_products_config.svh"
module tb_af_stokes_output;
 reg clk=0;always #4 clk=~clk;
 reg rst_n=0,flush=0,sv=0;wire sr,mv,fault;wire[591:0] md;wire[2:0] occupancy;
 reg[347:0] sd=0;reg[143:0] inputs[0:23];reg[335:0] sums[0:2];
 integer cycle=0,phase=0,windows=0,stalls=0,peak=0;reg holding=0;reg[591:0] held;
 wire ready=phase==0?(cycle>=800 && cycle%11<4):phase==2;
 af_stokes_output dut(.clk(clk),.rst_n(rst_n),.flush(flush),.s_valid(sv),.s_ready(sr),.s_data(sd),.m_valid(mv),.m_ready(ready),.m_data(md),.fault(fault),.occupancy(occupancy));
 always @(posedge clk)begin
  cycle=cycle+1;if(cycle>20000)$fatal(1,"Stokes output timeout");
  if(!rst_n||flush)holding<=0;
  else begin
   if(fault)$fatal(1,"unexpected Stokes output fault");
   if(sv&&!sr)stalls=stalls+1;
   if(occupancy>peak)peak=occupancy;
   if(holding && (!mv || md!==held))$fatal(1,"output packet unstable under stall");
   holding<=mv&&!ready;held<=md;
   if(mv&&ready)begin
    if(phase==0)begin
     if(windows>=10 || md[591:256]!==sums[windows%3] || md[255:192]!==64'(windows*8) || md[191:128]!==64'd9 || md[127:64]!==64'd17 || md[63:32]!==32'(windows%3==2?0:8) || md[31:0]!==32'(windows%3==2?0:2048))$fatal(1,"queue exact data/metadata mismatch %0d",windows);
    end else if(phase==2)begin
     if(md[591:256]!==sums[0] || md[255:192]!==64'd0 || md[191:128]!==64'd10 || md[127:64]!==64'd18 || md[63:32]!==32'd8 || md[31:0]!==32'd2048)$fatal(1,"flush leaked old generation");
    end else $fatal(1,"unexpected output during flush phase");
    windows=windows+1;
   end
  end
 end
 task send(input integer n,input integer generation,input integer version);
  begin
   @(negedge clk);sv=1;sd={inputs[n%24],64'(n/8),64'(generation),64'(version),3'(n%8),9'(n%24<16?256:0)};
   do @(posedge clk);while(!sr);@(negedge clk);sv=0;
  end
 endtask
 initial begin
  $readmemh(`M4_PRODUCTS_INPUT,inputs);$readmemh(`M4_PRODUCTS_SUM,sums);
  repeat(20)@(negedge clk);rst_n=1;
  begin integer n;for(n=0;n<80;n=n+1)send(n,9,17);end
  wait(windows==10);if(peak!=4 || stalls<20)$fatal(1,"full output queue/backpressure not exercised");
  @(negedge clk);phase=1;
  begin integer n;for(n=0;n<24;n=n+1)send(n,9,17);end
  wait(occupancy>=2);@(negedge clk);flush=1;@(negedge clk);flush=0;
  repeat(10)@(negedge clk);if(mv || occupancy!=0)$fatal(1,"queued results survived flush");
  phase=2;begin integer n;for(n=0;n<8;n=n+1)send(n,10,18);end
  wait(windows==11);
  begin integer fd;fd=$fopen(`M4_PRODUCTS_PASS,"w");$fwrite(fd,"PASS frames=88 windows=11 stokes=4 queue_full=1 upstream_stall=1 output_stable=1 queued_flush=1 generation_clean=1\n");$fclose(fd);end
  $finish;
 end
endmodule
`default_nettype wire
