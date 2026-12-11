`timescale 1ns/1ps
`default_nettype none
`include "m4_tile_stream_config.svh"
module tb_af_science_tile_stream;
 reg clk=0;always #4 clk=~clk;
 reg rst_n=0,flush=0,bv=0,sv=0,mr=0;
 wire br,sr,mv;reg [63:0] bs=0,bg=0,ss=0,sg=0;
 reg [255:0] mask=0;reg [8:0] count=0;reg [511:0] sd=0;
 reg [15:0] source=0;reg [1:0] word_index=0;
 wire [127:0] md;wire [63:0] ms,mg;wire [2:0] snap;
 wire [15:0] src;wire present,last,fault;wire [1:0] occ;
 wire [63:0] iw,ow,stalls;
 integer cycles=0,outputs=0,both=0,phase=0,held=0;reg [127:0] held_data;
 function automatic [255:0] getmask(input integer block);
  case(block%4)0:getmask={256{1'b1}};1:getmask={128{2'b01}};2:getmask=0;default:getmask=256'h8000000000000000000000000000000000000000000000000000000000000003;endcase
 endfunction
 function automatic [127:0] pattern(input integer block,input integer s,input integer w,input integer bank);
  pattern={32'(block*17+s),32'(w*4+bank),32'(s*97+block),32'hdac01234^(32'(block+s+w+bank))};
 endfunction
 af_science_tile_stream dut(.clk(clk),.rst_n(rst_n),.flush(flush),
  .block_valid(bv),.block_ready(br),.block_sequence(bs),.block_generation(bg),.block_mask(mask),.block_count(count),
  .sample_valid(sv),.sample_ready(sr),.sample_data(sd),.sample_source(source),.sample_word(word_index),.sample_sequence(ss),.sample_generation(sg),
  .m_valid(mv),.m_ready(mr),.m_data(md),.m_sequence(ms),.m_generation(mg),.m_snapshot(snap),.m_source(src),.m_present(present),.m_last(last),
  .fault(fault),.input_words(iw),.output_words(ow),.stall_cycles(stalls),.occupancy(occ));
 task automatic sendblock(input integer block);
  integer s,w,k,n;reg [255:0] bm;
  begin bm=getmask(block);n=0;for(s=0;s<256;s=s+1)n=n+bm[s];
   @(negedge clk);bv=1;bs=block;bg=phase+1;mask=bm;count=n;
   do @(posedge clk);while(!br);@(negedge clk);bv=0;
   for(s=0;s<256;s=s+1)if(bm[s])for(w=0;w<2;w=w+1)begin
    sv=1;source=s;word_index=w;ss=block;sg=phase+1;
    for(k=0;k<4;k=k+1)sd[k*128+:128]=pattern(block,s,w,k);
    do @(posedge clk);while(!sr);@(negedge clk);sv=0;
   end
  end
 endtask
 always @(negedge clk)if(rst_n && !flush)mr=(cycles>1800 && cycles%13<9);
 always @(posedge clk)begin:checks
  integer eb,es,ep;reg [255:0] em;
  cycles=cycles+1;if(cycles>200000)$fatal(1,"tile stream timeout");
  if(rst_n && !flush)begin
   if(fault)$fatal(1,"tile protocol fault");
   if(occ==3)both=both+1;
   if(held && (!mv || md!==held_data))$fatal(1,"output changed under backpressure");
   held=mv && !mr;held_data=md;
   if(mv && mr)begin
    eb=outputs/2048;es=outputs%256;ep=(outputs/256)%8;em=getmask(eb);
    if(ms!==64'(eb) || mg!==64'(phase+1) || src!==16'(es) || snap!==3'(ep) || present!==em[es] || last!==(outputs%2048==2047))$fatal(1,"tile metadata/order mismatch output=%0d",outputs);
    if(md!==(em[es]?pattern(eb,es,ep/4,ep%4):128'b0))$fatal(1,"full fragment mismatch output=%0d",outputs);
    outputs=outputs+1;
   end
  end else held=0;
 end
 initial begin
  repeat(20)@(negedge clk);rst_n=1;
  fork begin integer b;for(b=0;b<8;b=b+1)sendblock(b);end
   begin wait(outputs==8*2048);end join
  if(!both || stalls==0)$fatal(1,"no concurrent ownership or producer stalls");
  wait(occ==0); // Exercise flush after data reached RAM, while consumer is stalled.
  @(negedge clk);mr=0;rst_n=0;repeat(4)@(negedge clk);rst_n=1;
  phase=1;outputs=0;cycles=0;both=0;
  sendblock(0);repeat(4)@(negedge clk);flush=1;
  @(negedge clk);flush=0;
  if(occ!=0 || mv)$fatal(1,"flush retained ownership/output");
  fork begin sendblock(0);sendblock(1);end begin wait(outputs==4096);end join
  wait(occ==0);
  begin integer fd;fd=$fopen(`M4_TILE_STREAM_PASS,"w");$fwrite(fd,"PASS blocks=10 final_fragments=4096 flush=1 missing_zero=1 overlap=1 backpressure=1\n");$fclose(fd);end
  $display("AF_TILE_STREAM_PASS");$finish;
 end
endmodule
`default_nettype wire
