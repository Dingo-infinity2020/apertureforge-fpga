module af_board_refclks(input wire SYS_CLK,input wire[2:0] ref_p,ref_n);
 (* KEEP="TRUE" *) wire[31:0] sys_count,window_id,delta0,delta1,delta2;
 af_refclk_observer observation(.SYS_CLK(SYS_CLK),.ref_p(ref_p),.ref_n(ref_n),
  .sys_count(sys_count),.window_id(window_id),.delta0(delta0),.delta1(delta1),.delta2(delta2));
 af_ref_vio observe(.clk(SYS_CLK),.probe_in0(32'haf000002),.probe_in1(sys_count),
  .probe_in2(window_id),.probe_in3(delta0),.probe_in4(delta1),.probe_in5(delta2));
endmodule
