// L1/T8: two owned raw microtiles. Missing sources read as zero, never stale RAM.
// Header transfers ownership; last accepted output releases it. Flush invalidates
// all ownership without clearing RAM. One outstanding synchronous RAM read.
`default_nettype none
module af_science_tile_stream #(
 parameter integer SOURCES=256,WORDS=2,WW=$clog2(WORDS+1),CW=$clog2(SOURCES+1),
 parameter integer SNAPS=4*WORDS,SW=$clog2(SNAPS),AW=$clog2(SOURCES*WORDS)
)(
 input wire clk,rst_n,flush,
 input wire block_valid,output wire block_ready,
 input wire [63:0] block_sequence,block_generation,
 input wire [SOURCES-1:0] block_mask,input wire [CW-1:0] block_count,
 input wire sample_valid,output wire sample_ready,input wire [511:0] sample_data,
 input wire [15:0] sample_source,input wire [WW-1:0] sample_word,
 input wire [63:0] sample_sequence,sample_generation,
 output reg m_valid,input wire m_ready,output reg [127:0] m_data,
 output reg [63:0] m_sequence,m_generation,output reg [SW-1:0] m_snapshot,
 output reg [15:0] m_source,output reg m_present,m_last,
 output reg fault,output reg [63:0] input_words,output_words,stall_cycles,
 output wire [1:0] occupancy
);
 reg [1:0] busy,complete;
 reg wr_bank,rd_bank,filling,pending;
 reg [SOURCES-1:0] masks[0:1];reg [63:0] seqs[0:1],gens[0:1];
 reg [31:0] remaining;
 reg [SW-1:0] snap;reg [15:0] src;
 reg [SW-1:0] pending_snap;reg [15:0] pending_src;
 reg pending_present,pending_last;
 wire live=rst_n && !flush;
 assign block_ready=live && !filling && !busy[wr_bank];
 assign sample_ready=live && filling;
 assign occupancy=busy;
 wire accept=sample_valid && sample_ready;
 wire issue=live && complete[rd_bank] && !pending && !m_valid;
 wire [AW:0] wa_full=sample_word*SOURCES+sample_source;
 wire [AW:0] ra_full=(snap>>2)*SOURCES+src;
 wire [AW:0] wa=wa_full,ra=ra_full;
 wire [127:0] ram_out[0:7];
 genvar t,b;
 generate for(t=0;t<2;t=t+1)begin:tile
  for(b=0;b<4;b=b+1)begin:bank
   xpm_memory_sdpram #(.ADDR_WIDTH_A(AW),.ADDR_WIDTH_B(AW),
    .AUTO_SLEEP_TIME(0),.BYTE_WRITE_WIDTH_A(128),.CASCADE_HEIGHT(0),
    .CLOCKING_MODE("common_clock"),.ECC_MODE("no_ecc"),.MEMORY_INIT_FILE("none"),
    .MEMORY_INIT_PARAM("0"),.MEMORY_OPTIMIZATION("true"),.MEMORY_PRIMITIVE("block"),
    .MEMORY_SIZE(SOURCES*WORDS*128),.MESSAGE_CONTROL(0),.READ_DATA_WIDTH_B(128),
    .READ_LATENCY_B(1),.READ_RESET_VALUE_B("0"),.RST_MODE_B("SYNC"),
    .SIM_ASSERT_CHK(1),.USE_EMBEDDED_CONSTRAINT(0),.USE_MEM_INIT(0),
    .WAKEUP_TIME("disable_sleep"),.WRITE_DATA_WIDTH_A(128),.WRITE_MODE_B("no_change")) mem(
    .clka(clk),.clkb(clk),.ena(accept && wr_bank==t),.wea(1'b1),
    .addra(wa[AW-1:0]),.dina(sample_data[b*128+:128]),
    .enb(issue && masks[rd_bank][src] && rd_bank==t && snap[1:0]==b),
    .addrb(ra[AW-1:0]),.doutb(ram_out[t*4+b]),.regceb(1'b1),.rstb(1'b0),
    .sleep(1'b0),.injectsbiterra(1'b0),.injectdbiterra(1'b0),.dbiterrb(),.sbiterrb());
  end
 end endgenerate
 always @(posedge clk)begin
  if(!rst_n || flush)begin
   busy<=0;complete<=0;wr_bank<=0;rd_bank<=0;filling<=0;remaining<=0;
   snap<=0;src<=0;pending<=0;m_valid<=0;m_data<=0;m_sequence<=0;m_generation<=0;
   m_snapshot<=0;m_source<=0;m_present<=0;m_last<=0;fault<=0;
   pending_snap<=0;pending_src<=0;pending_present<=0;pending_last<=0;
   input_words<=0;output_words<=0;stall_cycles<=0;
   masks[0]<=0;masks[1]<=0;seqs[0]<=0;seqs[1]<=0;gens[0]<=0;gens[1]<=0;
  end else begin
   if(block_valid && !block_ready || sample_valid && !sample_ready)stall_cycles<=stall_cycles+1;
   if(block_valid && block_ready)begin
    busy[wr_bank]<=1;masks[wr_bank]<=block_mask;
    seqs[wr_bank]<=block_sequence;gens[wr_bank]<=block_generation;
    remaining<=block_count*WORDS;
    if(block_count==0)begin complete[wr_bank]<=1;wr_bank<=!wr_bank;end
    else filling<=1;
   end
   if(accept)begin
    input_words<=input_words+1;
    if(sample_source>=SOURCES || sample_word>=WORDS ||
     sample_sequence!=seqs[wr_bank] || sample_generation!=gens[wr_bank] || !masks[wr_bank][sample_source])fault<=1;
    remaining<=remaining-1;
    if(remaining==1)begin complete[wr_bank]<=1;filling<=0;wr_bank<=!wr_bank;end
   end
   if(issue)begin
    pending<=1;pending_snap<=snap;pending_src<=src;
    pending_present<=masks[rd_bank][src];pending_last<=snap==SNAPS-1 && src==SOURCES-1;
    if(src==SOURCES-1)begin src<=0;snap<=snap+1;end else src<=src+1;
   end
   if(pending)begin
    pending<=0;m_valid<=1;m_data<=pending_present?ram_out[rd_bank*4+pending_snap[1:0]]:128'b0;
    m_snapshot<=pending_snap;m_source<=pending_src;m_present<=pending_present;m_last<=pending_last;
    m_sequence<=seqs[rd_bank];m_generation<=gens[rd_bank];
   end
   if(m_valid && m_ready)begin
    m_valid<=0;output_words<=output_words+1;
    if(m_last)begin busy[rd_bank]<=0;complete[rd_bank]<=0;rd_bank<=!rd_bank;snap<=0;src<=0;end
   end
  end
 end
endmodule
`default_nettype wire
