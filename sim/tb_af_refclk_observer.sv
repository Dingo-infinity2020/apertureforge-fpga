`timescale 1ns/1ps
`include "board_refclk_config.svh"
module tb_af_refclk_observer;
 reg clk=0;always #5 clk=~clk;
 reg[2:0] rp=0;wire[2:0] rn=~rp;reg run0=1,run2=0;
 always #3.125 rp[0]=run0?~rp[0]:0; // 160 MHz -> /16 -> 1000 per 100us
 always #5 rp[1]=~rp[1]; // 100 MHz -> 625 per 100us
 always #4 rp[2]=run2?~rp[2]:0; // stopped, then 125 MHz -> 781.25 per 100us
 wire[31:0] sys_count,window_id,d0,d1,d2;
 integer prior=0;
 af_refclk_observer #(.WINDOW_CYCLES(10000)) dut(.SYS_CLK(clk),.ref_p(rp),.ref_n(rn),
  .sys_count(sys_count),.window_id(window_id),.delta0(d0),.delta1(d1),.delta2(d2));
 always @(negedge clk)if(window_id!=prior)begin
  prior=window_id;
  if(window_id>=3 && window_id<=5)begin
   if(d0<998 || d0>1002 || d1<623 || d1>627 || d2!=0)$fatal(1,"divide/CDC/absent mismatch window=%0d %0d %0d %0d",window_id,d0,d1,d2);
  end
  if(window_id==5)begin run0=0;run2=1;end
  if(window_id>=8)begin
   if(d0!=0 || d1<623 || d1>627 || d2<779 || d2>783)$fatal(1,"stop/restart mismatch %0d %0d %0d",d0,d1,d2);
  end
  if(window_id==10)begin
   begin integer fd;fd=$fopen(`BOARD_REFCLK_PASS,"w");$fwrite(fd,"PASS windows=10 divider=16 absent=1 stopped=1 restarted=1 vendor_primitives=1\n");$fclose(fd);end
   $finish;
  end
 end
 initial begin #1100000;$fatal(1,"observer timeout");end
endmodule
