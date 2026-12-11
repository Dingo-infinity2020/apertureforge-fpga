`timescale 1ns/1ps
`default_nettype none
`include "m4_faults_config.svh"
module tb_af_m4_science_faults;
 reg clk=0,rx_clk=0;always #4 clk=~clk;always #1.551515 rx_clk=~rx_clk;
 reg rst_n=0,cfgv=0,sv=0,sl=0,se=0;reg[511:0] sd=0;reg[63:0] sk=0;
 reg[31:0] epoch=7,config_id=11;reg[63:0] deadline=0;
 integer cycles=0,phase=0,outputs=0,index=0,held=0;reg allow_out=0;reg[347:0] held_data;
 wire cfgr,online,active,fault;wire[63:0] generation;
 wire dv,dr,rdv,rdr,mdv,mdr,done,done_ready;wire[63:0] ds,dg,done_s,done_g;wire[2:0] slot,rslot;wire[255:0] mask;wire[8:0] cnt;wire[15:0] rsrc;wire[1:0] rw;wire[511:0] data;
 wire ov,ofault;wire[347:0] out;wire[4:0] occupancy;
 reg wv=0,cv=0;reg[10:0] wi=0;reg[31:0] wd=0;wire wr,cr;
 wire[63:0] resident,pending,committed,rejected,consumed;wire[63:0] bad_packets;
 reg[577:0] load[0:2047];reg[143:0] gold[0:15];reg[31:0] weights[0:2047];
 wire ready=allow_out && cycles%17<11;
 af_receive_pipeline #(.SLOTS(5),.WORDS_PER_PACKET(2),.DESC_DEPTH(256)) receiver(
 .rx_clk(rx_clk),.clk(clk),.rst_n(rst_n),.now_tick(64'(cycles)),.s_data(sd),.s_keep(sk),.s_valid(sv),.s_last(sl),.s_error(se),
 .cfg_valid(cfgv),.cfg_ready(cfgr),.ready_for_data(online),.cfg_epoch(epoch),.cfg_config(config_id),.cfg_period_ticks(32'd12800),
 .cfg_first_frequency(32'd2540),.cfg_adc_stride(32'd49152),.cfg_first_sequence(64'd0),.cfg_first_deadline(deadline),.cfg_blocks(64'd1),.cfg_epoch_adc(64'd9007199254740993),
 .cfg_destination(16'd127),.cfg_frequencies(16'd1),.cfg_t_log2(2'd3),.cfg_mac(48'h020000000001),.cfg_ip(32'h0a000001),.cfg_port(16'd7148),.cfg_mtu(16'd9000),
 .active(active),.cfg_fault(fault),.generation(generation),.result_ready(1'b1),
 .desc_valid(dv),.desc_ready(dr),.desc_sequence(ds),.desc_generation(dg),.desc_slot(slot),.desc_mask(mask),.desc_count(cnt),
 .read_valid(rdv),.read_ready(rdr),.read_slot(rslot),.read_source(rsrc),.read_word(rw),.data_valid(mdv),.data_ready(mdr),.data_out(data),
 .done_valid(done),.done_ready(done_ready),.done_sequence(done_s),.done_generation(done_g),
 .ring_resident(resident),.ring_pending(pending),.ring_committed(committed),.ring_rejected(rejected),.ring_consumed(consumed),.rx_bad(bad_packets));
 af_l1_science_consumer consumer(.clk(clk),.rst_n(rst_n),.flush(cfgv),
 .desc_valid(dv),.desc_ready(dr),.desc_sequence(ds),.desc_generation(dg),.desc_slot(slot),.desc_mask(mask),.desc_count(cnt),
 .read_valid(rdv),.read_ready(rdr),.read_slot(rslot),.read_source(rsrc),.read_word(rw),.data_valid(mdv),.data_ready(mdr),.data_out(data),
 .done_valid(done),.done_ready(done_ready),.done_sequence(done_s),.done_generation(done_g),
 .weight_valid(wv),.weight_ready(wr),.weight_input(wi),.weight_data(wd),.commit_valid(cv),.commit_ready(cr),.commit_version(64'(phase+101)),
 .m_valid(ov),.m_ready(ready),.m_data(out),.fault(ofault),.reads(),.output_occupancy(occupancy));
 task automatic configure(input integer p);
  integer i;begin
   @(negedge clk);cfgv=1;epoch=7+p;config_id=11+p;deadline=cycles+30000;
   do @(posedge clk);while(!cfgr);@(negedge clk);cfgv=0;wait(online);
   // Consume ingress startup resync without publishing science data.
   @(negedge rx_clk);sv=1;sl=1;se=1;sk=1;sd=0;@(negedge rx_clk);sv=0;sl=0;se=0;
   for(i=0;i<2048;i=i+1)begin @(negedge clk);wv=1;wi=i;wd=weights[i];do @(posedge clk);while(!wr);end
   @(negedge clk);wv=0;cv=1;do @(posedge clk);while(!cr);@(negedge clk);cv=0;
  end
 endtask
 task automatic send_packets;
  integer p,k;begin for(p=0;p<256;p=p+1)begin
   for(k=0;k<4;k=k+1)begin @(negedge rx_clk);sv=1;{se,sl,sk,sd}=load[index];index=index+1;end
   @(negedge rx_clk);sv=0;sl=0;se=0;repeat(3)@(negedge rx_clk);
  end end
 endtask
 always @(posedge clk)begin
  cycles=cycles+1;if(cycles>200000)$fatal(1,"fault scenarios timeout phase=%0d outputs=%0d",phase,outputs);
  if(rst_n && !cfgv)begin
   if(fault || ofault)$fatal(1,"fault scenario internal fault");
   if(held && (!ov || out!==held_data))$fatal(1,"output changed under hold");
   held=ov&&!ready;held_data=out;
   if(ov && ready)begin
    if(phase==0 || outputs>=16)$fatal(1,"stale or excess science output");
    if(out[347:204]!==gold[outputs] || out[203:140]!==64'd0 || out[139:76]!==64'(phase+1) || out[75:12]!==64'(phase+101) || out[11:9]!==3'(outputs%8) || out[8:0]!==(phase==1?9'd254:9'd0))$fatal(1,"fault science result mismatch phase=%0d output=%0d count=%0d",phase,outputs,out[8:0]);
    outputs=outputs+1;
   end
  end else held=0;
 end
 initial begin
  $readmemh(`M4_FAULTS_LOAD,load);$readmemh(`M4_FAULTS_GOLD,gold);$readmemh(`M4_FAULTS_WEIGHTS,weights);
  repeat(35)@(negedge clk);rst_n=1;
  configure(0);send_packets;wait(occupancy!=0);
  // Switch session while an old science result and old tile are still owned.
  phase=1;configure(1);send_packets;wait(occupancy!=0);
  repeat(2500)@(negedge clk);allow_out=1;wait(outputs==8);wait(!active && resident==0 && pending==0);
  if(bad_packets==0 || rejected==0)$fatal(1,"bad frame/duplicate negative tests did not occur");
  @(negedge clk);allow_out=0;phase=2;configure(2); // No valid packets: expire to an all-missing zero image.
  allow_out=1;wait(outputs==16);wait(!active && resident==0 && pending==0);
  begin integer fd;fd=$fopen(`M4_FAULTS_PASS,"w");$fwrite(fd,"PASS frames=16 missing_sources=2 bad_frame=1 duplicate=1 all_missing=1 config_flush=1 pause_cycles=2500\n");$fclose(fd);end
  $display("AF_SCIENCE_FAULTS_PASS");$finish;
 end
endmodule
`default_nettype wire
