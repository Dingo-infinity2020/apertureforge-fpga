// M4-01 prototype: deinterleave four 128-bit fragments per 512-bit source word
// into a 32KiB time/frequency microtile (8 snapshots x 256 sources x 16B for L1/T8).
// Four XPM SDPRAM banks force block RAM mapping (one write and one read port each).
module af_science_microtile #(
 parameter integer SOURCES=256,WORDS=2,
 parameter integer WW=$clog2(WORDS+1),SNAP_W=$clog2(WORDS*4)
)(
 input wire clk,rst_n,
 input wire sample_valid,output wire sample_ready,
 input wire [511:0] sample_data,input wire [15:0] sample_source,input wire [WW-1:0] sample_word,
 input wire [63:0] sample_sequence,sample_generation,
 output reg tile_valid,input wire tile_ready,
 output reg [63:0] tile_sequence,tile_generation,
 input wire read_valid,input wire [SNAP_W-1:0] read_snapshot,input wire [7:0] read_source,
 output wire [127:0] read_data
);
 localparam integer TOTAL=SOURCES*WORDS;
 localparam integer AW=$clog2(TOTAL);
 reg [AW:0] fill_count;
 wire [AW-1:0] write_address=sample_word*SOURCES+sample_source;
 wire [SNAP_W-1:0] snap_word=read_snapshot[SNAP_W-1:2];
 wire [1:0] snap_bank=read_snapshot[1:0];
 wire [AW-1:0] read_address=snap_word*SOURCES+read_source;
 wire write_enable=sample_valid && sample_ready;
 wire [127:0] dout0,dout1,dout2,dout3;
 assign sample_ready=!tile_valid && fill_count<TOTAL;
 assign read_data=snap_bank==0?dout0:snap_bank==1?dout1:snap_bank==2?dout2:dout3;
 genvar b;
 generate
  for(b=0;b<4;b=b+1)begin:bank
   wire [127:0] dout;
   xpm_memory_sdpram #(
    .ADDR_WIDTH_A(AW),.ADDR_WIDTH_B(AW),.AUTO_SLEEP_TIME(0),.BYTE_WRITE_WIDTH_A(128),
    .CASCADE_HEIGHT(0),.CLOCKING_MODE("common_clock"),.ECC_MODE("no_ecc"),
    .MEMORY_INIT_FILE("none"),.MEMORY_INIT_PARAM("0"),.MEMORY_OPTIMIZATION("true"),
    .MEMORY_PRIMITIVE("block"),.MEMORY_SIZE(TOTAL*128),.MESSAGE_CONTROL(0),
    .READ_DATA_WIDTH_B(128),.READ_LATENCY_B(1),.READ_RESET_VALUE_B("0"),
    .RST_MODE_B("SYNC"),.SIM_ASSERT_CHK(0),.USE_EMBEDDED_CONSTRAINT(0),
    .USE_MEM_INIT(0),.WAKEUP_TIME("disable_sleep"),.WRITE_DATA_WIDTH_A(128),
    .WRITE_MODE_B("no_change")
   ) bank_mem(
    .dbiterrb(),.doutb(dout),.sbiterrb(),
    .addra(write_address),.clka(clk),.dina(sample_data[128*b+:128]),.ena(write_enable),
    .injectsbiterra(1'b0),.injectdbiterra(1'b0),.sleep(1'b0),.wea(1'b1),
    .addrb(read_address),.clkb(clk),.enb(read_valid && snap_bank==b),.regceb(1'b1),.rstb(1'b0)
   );
   if(b==0)assign dout0=dout;
   if(b==1)assign dout1=dout;
   if(b==2)assign dout2=dout;
   if(b==3)assign dout3=dout;
  end
 endgenerate
 always @(posedge clk)begin
  if(!rst_n)begin tile_valid<=0;tile_sequence<=0;tile_generation<=0;fill_count<=0;end
  else begin
   if(write_enable)begin
    fill_count<=fill_count+1;
    if(fill_count==TOTAL-1)begin tile_valid<=1;tile_sequence<=sample_sequence;tile_generation<=sample_generation;end
   end
   if(tile_valid && tile_ready)begin tile_valid<=0;fill_count<=0;end
  end
 end
endmodule
