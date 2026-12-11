`timescale 1ns/1ps
`include "m4_microtile_config.svh"
module tb_af_science_microtile;
 localparam SOURCES=256,WORDS=2,TOTAL=SOURCES*WORDS,WW=$clog2(WORDS+1),SW=$clog2(WORDS*4);
 reg clk=0;always #4 clk=~clk;
 reg rst_n=0;
 reg sample_valid=0;wire sample_ready;reg [511:0] sample_data=0;reg [15:0] sample_source=0;reg [WW-1:0] sample_word=0;
 reg [63:0] sample_sequence=0,sample_generation=0;
 wire tile_valid;reg tile_ready=0;wire [63:0] tile_sequence,tile_generation;
 reg read_valid=0;reg [SW-1:0] read_snapshot=0;reg [7:0] read_source=0;wire [127:0] read_data;
 af_science_microtile dut(.clk(clk),.rst_n(rst_n),.sample_valid(sample_valid),.sample_ready(sample_ready),.sample_data(sample_data),
  .sample_source(sample_source),.sample_word(sample_word),.sample_sequence(64'd42),.sample_generation(64'd5),
  .tile_valid(tile_valid),.tile_ready(tile_ready),.tile_sequence(tile_sequence),.tile_generation(tile_generation),
  .read_valid(read_valid),.read_snapshot(read_snapshot),.read_source(read_source),.read_data(read_data));
 function automatic [127:0] frag(input [15:0] source,input [7:0] word,input [7:0] k);
  frag={96'd0,source,word,k};
 endfunction
 integer i,src,word,k,s;
 integer checked=0;
 initial begin
  repeat(5)@(negedge clk);rst_n=1;
  for(src=0;src<SOURCES;src=src+1)for(word=0;word<WORDS;word=word+1)begin
   @(negedge clk);
   sample_valid=1;sample_source=src;sample_word=word[WW-1:0];
   sample_data={frag(src,word,3),frag(src,word,2),frag(src,word,1),frag(src,word,0)};
   while(1)begin @(posedge clk);if(sample_ready)break;end
  end
  @(negedge clk);sample_valid=0;
  while(!tile_valid)@(negedge clk);
  if(tile_sequence!==64'd42 || tile_generation!==64'd5)$fatal(1,"tile metadata mismatch");
  for(s=0;s<WORDS*4;s=s+1)for(src=0;src<SOURCES;src=src+1)begin
   @(negedge clk);read_valid=1;read_snapshot=s;read_source=src[7:0];
   @(posedge clk);@(posedge clk);@(negedge clk);
   if(read_data!==frag(src,s/4,s%4))$fatal(1,"microtile mismatch snap=%0d src=%0d got=%h exp=%h",s,src,read_data,frag(src,s/4,s%4));
   checked=checked+1;
  end
  @(negedge clk);read_valid=0;tile_ready=1;@(posedge clk);@(negedge clk);tile_ready=0;
  if(tile_valid)$fatal(1,"tile_valid did not clear");
  begin integer fd;fd=$fopen(`M4_MICROTILE_PASS,"w");
   $fwrite(fd,"PASS words=%0d snapshots=%0d reads=%0d bytes=%0d\n",TOTAL,WORDS*4,checked,(WORDS*4)*SOURCES*16);
   $fclose(fd);
  end
  $display("AF_MICROTILE_PASS reads=%0d",checked);$finish;
 end
endmodule
