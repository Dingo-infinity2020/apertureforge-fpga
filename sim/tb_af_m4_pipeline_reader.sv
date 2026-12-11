`timescale 1ns/1ps
`include "af_pipeline_config.svh"
`include "m4_pr_config.svh"
module tb_af_m4_pipeline_reader;
 localparam BLOCKS=`AF_PIPE_BLOCKS,PACKETS=BLOCKS*256,WPP=`AF_PIPE_WPP,SW=$clog2(`AF_PIPE_SLOTS),RWW=$clog2(WPP+1),WORDS=`AF_PIPE_WORDS;
 reg clk=0;always #(`AF_PIPE_CLOCK_PS/2000.0)clk=~clk;
 reg rx_clk=0;always #1.551515 rx_clk=~rx_clk;
 reg rst_n=0,running=0,cfgv=0;reg [511:0] sd=0;reg [63:0] sk=0;reg sv=0,sl=0,se=0;
 integer cycles=0,origin=0,rx_beats=0,results=0,finished=0,samples=0,reads=0,pause_cycles=0,peak_resident=0;
 integer packet=0,k=0,index=0;
 wire [63:0] tick=running?cycles-origin:0;
 wire cfgr,online,active,fault,ro,mo,rf,mf;wire [63:0] generation;
 wire rv,rc,rwf,dv;wire [15:0] re,rsrc;wire [3:0] reason;wire [63:0] rseq,rgen,ds,dg;wire [SW-1:0] slot;wire [255:0] mask;wire [8:0] count;
 wire dr,rdv,rdr,mdr,mdv,done_valid,done_ready;wire [511:0] md;wire [SW-1:0] rslot;wire [15:0] rsource;wire [RWW-1:0] rword;
 wire [63:0] done_sequence,done_generation;
 wire block_valid;wire [63:0] block_sequence,block_generation;wire [SW-1:0] block_slot;wire [255:0] block_mask;wire [8:0] block_count;
 wire sample_valid;wire [511:0] sample_data;wire [15:0] sample_source;wire [RWW-1:0] sample_word;wire [63:0] sample_sequence,sample_generation;wire [SW-1:0] sample_slot;
 reg block_ready=1,sample_ready=1;
 wire [63:0] requests,reserved,committed,aborted,rejected,consumed,discarded,canceled,resident,pending,written,denied,successes,failures;
 wire [63:0] started,queued,bad,no_space,resyncs,timeouts,oversize,errors,idelivered,idiscarded;wire [12:0] fifo_words,fifo_peak;
 af_receive_pipeline #(.SLOTS(`AF_PIPE_SLOTS),.WORDS_PER_PACKET(WPP),.DESC_DEPTH(`AF_PIPE_DESC_DEPTH)) dut(
  .rx_clk(rx_clk),.clk(clk),.rst_n(rst_n),.now_tick(tick),.s_data(sd),.s_keep(sk),.s_valid(sv),.s_last(sl),.s_error(se),
  .cfg_valid(cfgv),.cfg_ready(cfgr),.ready_for_data(online),.cfg_epoch(32'd7),.cfg_config(32'd11),.cfg_period_ticks(32'(`AF_PIPE_PERIOD_TICKS)),
  .cfg_first_sequence(64'd0),.cfg_first_deadline(64'(`AF_PIPE_FIRST_DEADLINE_TICKS)),.cfg_blocks(64'(BLOCKS)),
  .cfg_first_frequency(32'd2540),.cfg_adc_stride(32'd49152),.cfg_epoch_adc(64'd9007199254740993),.cfg_destination(16'd127),.cfg_frequencies(16'(`AF_PIPE_NF)),.cfg_t_log2(2'(`AF_PIPE_TLOG)),
  .cfg_mac(48'h020000000001),.cfg_ip(32'h0a000001),.cfg_port(16'd7148),.cfg_mtu(16'd9000),.active(active),.cfg_fault(fault),.generation(generation),
  .result_valid(rv),.result_ready(1'b1),.result_commit(rc),.result_write_fault(rwf),.result_errors(re),.result_source(rsrc),.result_reason(reason),.result_sequence(rseq),.result_generation(rgen),
  .desc_valid(dv),.desc_ready(dr),.desc_sequence(ds),.desc_generation(dg),.desc_slot(slot),.desc_mask(mask),.desc_count(count),
  .read_valid(rdv),.read_ready(rdr),.read_slot(rslot),.read_source(rsource),.read_word(rword),.data_valid(mdv),.data_ready(mdr),.data_out(md),
  .done_valid(done_valid),.done_ready(done_ready),.done_sequence(done_sequence),.done_generation(done_generation),
  .ring_requests(requests),.ring_reserved(reserved),.ring_committed(committed),.ring_aborted(aborted),.ring_rejected(rejected),
  .ring_consumed(consumed),.ring_discarded(discarded),.ring_canceled(canceled),.ring_resident(resident),.ring_pending(pending),
  .words_written(written),.writes_denied(denied),.results_committed(successes),.results_rejected(failures),
  .rx_online(ro),.ingress_m_online(mo),.rx_fault(rf),.ingress_m_fault(mf),.rx_started(started),.rx_queued(queued),.rx_bad(bad),.rx_no_space(no_space),
  .rx_resync_tails(resyncs),.rx_timeouts(timeouts),.rx_oversize(oversize),.rx_error_frames(errors),.rx_data_words(fifo_words),.rx_peak_words(fifo_peak),
  .ingress_delivered(idelivered),.ingress_discarded(idiscarded));
 af_science_reader #(.SOURCES(256),.WORDS(WPP),.SLOT_W(SW)) reader(
  .clk(clk),.rst_n(rst_n),.desc_valid(dv),.desc_ready(dr),.desc_sequence(ds),.desc_generation(dg),.desc_slot(slot),.desc_mask(mask),.desc_count(count),
  .block_valid(block_valid),.block_ready(block_ready),.block_sequence(block_sequence),.block_generation(block_generation),.block_slot(block_slot),.block_mask(block_mask),.block_count(block_count),
  .read_valid(rdv),.read_ready(rdr),.read_slot(rslot),.read_source(rsource),.read_word(rword),
  .data_valid(mdv),.data_ready(mdr),.data_in(md),
  .sample_valid(sample_valid),.sample_ready(sample_ready),.sample_data(sample_data),.sample_source(sample_source),.sample_word(sample_word),.sample_sequence(sample_sequence),.sample_generation(sample_generation),.sample_slot(sample_slot),
  .done_valid(done_valid),.done_ready(done_ready),.done_sequence(done_sequence),.done_generation(done_generation),
  .read_requests(),.data_beats(),.sample_beats(),.skipped_sources(),.busy_cycles(),.backpressure_cycles());
 reg [577:0] load[0:`AF_PIPE_BEATS-1];reg [511:0] gold[0:WORDS-1];
 realtime next_launch,first_launch,previous_launch=-1.0;
 wire paused=tick>=`AF_PIPE_PAUSE_START_TICKS && tick<`AF_PIPE_PAUSE_START_TICKS+`AF_PIPE_PAUSE_TICKS;
 reg was_paused=0;integer pause_run=0,pause_windows=0;
 always @(posedge rx_clk)if(running && sv)rx_beats=rx_beats+1;
 always @(posedge clk)begin
  cycles=cycles+1;if(cycles>600000+BLOCKS*`AF_PIPE_PERIOD_TICKS)$fatal(1,"reader pipeline timeout results=%0d finished=%0d samples=%0d",results,finished,samples);
  if(running)begin
   if(dut.core.store.m_valid===1'bx)$fatal(1,"store m_valid X cycle=%0d rvld=%b rrdy=%b wfire=%b wok=%b pv=%b pr=%b coll=%b raddr=%h waddr=%h rstate=%0d rslot=%0d rsrc=%0d rword=%0d rem=%0d mask0=%b",cycles,rdv,rdr,dut.core.write_fire,dut.core.write_ok,dut.core.pv,dut.core.pr,dut.core.collision,dut.core.store.r_address,dut.core.store.w_address,reader.state,reader.slot_q,reader.source_index,reader.word_index,reader.remaining_sources,reader.mask_q[0]);
   if(rf || mf || fault)$fatal(1,"pipeline fault");
   if(paused)begin pause_cycles=pause_cycles+1;pause_run=pause_run+1;end
   else if(was_paused)begin
    if(pause_run!=`AF_PIPE_PAUSE_TICKS)$fatal(1,"pause window was not 20us");
    pause_windows=pause_windows+1;pause_run=0;
   end
   was_paused=paused;
   if(resident>peak_resident)peak_resident=resident;
   if(rv)begin
    if(!rc || rwf || re!=0 || reason!=0 || rgen!=1 || rseq!=(results/256))$fatal(1,"pipeline transaction result=%0d seq=%0d reason=%0d errors=%h no_space=%0d queued=%0d started=%0d resident=%0d pending=%0d reader_state=%0d tag=%0d core_out=%0d finished=%0d samples=%0d reads=%0d rvld=%b rrdy=%b slot=%0d cslot=%0d clive=%b rem=%0d si=%0d wi=%0d mask0=%b wfire=%b wok=%b pv=%b pr=%b coll=%b mvalid=%b adv=%b store_rr=%b store_wr=%b wvalid=%b",results,rseq,reason,re,no_space,queued,started,resident,pending,reader.state,reader.tag_count,dut.core.outstanding,finished,samples,reads,rdv,rdr,rslot,dut.core.consumer_slot,dut.core.consumer_live,reader.remaining_sources,reader.source_index,reader.word_index,reader.mask_q[0],dut.core.write_fire,dut.core.write_ok,dut.core.pv,dut.core.pr,dut.core.collision,dut.core.store.m_valid,dut.core.store.advance,dut.core.store_rr,dut.core.store_wr,dut.core.store.w_valid);
    results=results+1;
   end
   if(rdv&&rdr)begin
    reads=reads+1;
    if(rsource>=256 || rword>=WPP)$fatal(1,"reader read address out of range");
   end
   if(sample_valid&&sample_ready)begin
    if(samples>=WORDS)$fatal(1,"too many reader samples");
    if(sample_data!==gold[samples])$fatal(1,"reader full-word mismatch sample=%0d",samples);
    if(sample_source!==((samples/WPP)%256) || sample_word!==(samples%WPP))$fatal(1,"reader tag mismatch sample=%0d src=%0d word=%0d",samples,sample_source,sample_word);
    if(sample_sequence!==(samples/(256*WPP)) || sample_generation!==1)$fatal(1,"reader metadata mismatch sample=%0d seq=%0d gen=%0d",samples,sample_sequence,sample_generation);
    samples=samples+1;
   end
   if(block_valid&&block_ready)begin
    if(block_mask!=={256{1'b1}} || block_count!=256 || block_sequence!=finished || block_generation!=1)$fatal(1,"reader block header mismatch block=%0d seq=%0d count=%0d",finished,block_sequence,block_count);
   end
   if(done_valid&&done_ready)begin
    if(done_sequence!=finished || done_generation!=1)$fatal(1,"reader done metadata mismatch");
    finished=finished+1;
   end
   if(finished==BLOCKS)begin
    #1;
    if(results!=PACKETS || rx_beats!=`AF_PIPE_BEATS || samples!=WORDS || reads!=WORDS || written!=WORDS || committed!=PACKETS || consumed!=PACKETS ||
     queued!=PACKETS || started!=PACKETS || idelivered!=PACKETS || idiscarded!=0 || bad!=0 || no_space!=0 || timeouts!=0 || oversize!=0 || errors!=0 ||
     resident!=0 || pending!=0 || denied!=0 || rejected!=0 || aborted!=0 || discarded!=0 || canceled!=0 || failures!=0 || active)$fatal(1,"reader pipeline terminal mismatch results=%0d samples=%0d reads=%0d written=%0d queued=%0d",results,samples,reads,written,queued);
    if(pause_cycles!=`AF_PIPE_PAUSE_TICKS)$fatal(1,"pause window mismatch cycles=%0d",pause_cycles);
    if(requests!=reserved+committed+aborted+rejected || reserved!=committed+aborted+canceled+pending || committed!=consumed+discarded+resident)$fatal(1,"pipeline conservation");
    begin integer fd;fd=$fopen(`M4_PR_PASS,"w");
     $fwrite(fd,"PASS packets=%0d words=%0d reads=%0d blocks=%0d end_to_end_cycles=%0d ingress_peak_words=%0d peak_resident_sources=%0d pause_cycles=%0d\n",results,samples,reads,finished,cycles-origin,fifo_peak,peak_resident,pause_cycles);
     $fclose(fd);
    end
    $display("AF_M4_PIPELINE_READER_PASS packets=%0d words=%0d reads=%0d",results,samples,reads);$finish;
   end
  end
 end
 initial begin
  $readmemh(`AF_PIPE_LOAD_FILE,load);$readmemh(`AF_PIPE_GOLD_FILE,gold);
  repeat(35)@(negedge clk);rst_n=1;
  @(negedge clk);cfgv=1;do @(posedge clk);while(!cfgr);
  @(negedge clk);cfgv=0;wait(online);repeat(4)@(negedge rx_clk);
  sv=1;sl=1;sk=1;sd=0;se=1;@(negedge rx_clk);sv=0;sl=0;se=0;
  @(negedge clk);origin=cycles;running=1;
  @(negedge rx_clk);first_launch=$realtime+`AF_PIPE_PERIOD_PS/1000.0;index=0;
  for(packet=0;packet<PACKETS;packet=packet+1)begin
   if(`AF_PIPE_BURST)next_launch=first_launch+real'(packet/256)*(`AF_PIPE_PERIOD_PS/1000.0)+real'(packet%256)*(`AF_PIPE_LINE_PACKET_PS/1000.0);
   else next_launch=first_launch+real'(packet)*(`AF_PIPE_PACKET_INTERVAL_PS/1000.0);
   if(next_launch<previous_launch)$fatal(1,"source schedule moved backwards");
   previous_launch=next_launch;
   while($realtime<next_launch)@(negedge rx_clk);
   for(k=0;k<`AF_PIPE_BEATS_PER_PACKET;k=k+1)begin
    sv=1;{se,sl,sk,sd}=load[index];index=index+1;@(negedge rx_clk);
   end
   sv=0;sl=0;se=0;
  end
 end
endmodule
