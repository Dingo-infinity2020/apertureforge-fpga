// One full 1024-antenna dual-pol beam, L1/T8. Arbitrary runtime I/Q16
// coefficients, two banks, atomic version switch only between whole T8 blocks.
// Four antennas (8 pol inputs) per 128-bit fragment; exact 36-bit sums.
`default_nettype none
module af_beam_l1(
 input wire clk,rst_n,flush,
 input wire weight_valid,output wire weight_ready,input wire [10:0] weight_input,
 input wire [31:0] weight_data,input wire commit_valid,output wire commit_ready,
 input wire [63:0] commit_version,
 input wire s_valid,output wire s_ready,input wire [127:0] s_data,
 input wire [15:0] s_source,input wire [2:0] s_snapshot,
 input wire [63:0] s_sequence,s_generation,input wire s_present,
 output reg m_valid,input wire m_ready,
 output reg signed [35:0] m_xr,m_xi,m_yr,m_yi,
 output reg [63:0] m_sequence,m_generation,m_weight_version,
 output reg [2:0] m_snapshot,output reg [8:0] m_sources,
 output reg fault
);
 reg bank,configured,block_live,waiting;
 reg [2047:0] loaded;
 reg [63:0] version,frame_seq,frame_gen;reg [2:0] frame_snap;
 reg [8:0] sources;
 wire live=rst_n && !flush;
 assign weight_ready=live;
 assign commit_ready=live && !block_live && !waiting && !m_valid && (&loaded);
 assign s_ready=live && configured && !waiting && !(commit_valid && commit_ready);
 wire fire=s_valid && s_ready;
 wire [31:0] wr[0:7];
 reg [127:0] data_q;
 reg [4:0] valid_q,first_q,last_q;
 reg signed [24:0] pr[0:7],pi[0:7];
 reg signed [25:0] pair_r[0:3],pair_i[0:3];
 reg signed [26:0] sum_xr,sum_xi,sum_yr,sum_yi;
 reg signed [35:0] acc_xr,acc_xi,acc_yr,acc_yi;
 genvar g;
 generate for(g=0;g<8;g=g+1)begin:coefficient
  xpm_memory_sdpram #(.ADDR_WIDTH_A(9),.ADDR_WIDTH_B(9),.AUTO_SLEEP_TIME(0),
   .BYTE_WRITE_WIDTH_A(32),.CASCADE_HEIGHT(0),.CLOCKING_MODE("common_clock"),
   .ECC_MODE("no_ecc"),.MEMORY_INIT_FILE("none"),.MEMORY_INIT_PARAM("0"),
   .MEMORY_OPTIMIZATION("true"),.MEMORY_PRIMITIVE("block"),.MEMORY_SIZE(512*32),
   .MESSAGE_CONTROL(0),.READ_DATA_WIDTH_B(32),.READ_LATENCY_B(1),.READ_RESET_VALUE_B("0"),
   .RST_MODE_B("SYNC"),.SIM_ASSERT_CHK(1),.USE_EMBEDDED_CONSTRAINT(0),.USE_MEM_INIT(0),
   .WAKEUP_TIME("disable_sleep"),.WRITE_DATA_WIDTH_A(32),.WRITE_MODE_B("no_change")) mem(
   .clka(clk),.clkb(clk),.ena(weight_valid && weight_ready && weight_input[2:0]==g),
   .wea(1'b1),.addra({!bank,weight_input[10:3]}),.dina(weight_data),
   .enb(fire),.addrb({bank,s_source[7:0]}),.doutb(wr[g]),.regceb(1'b1),.rstb(1'b0),
   .sleep(1'b0),.injectsbiterra(1'b0),.injectdbiterra(1'b0),.dbiterrb(),.sbiterrb());
 end endgenerate
 integer j;
 always @(posedge clk)begin
  if(!rst_n || flush)begin
   bank<=0;configured<=0;block_live<=0;waiting<=0;loaded<=0;version<=0;
   data_q<=0;valid_q<=0;first_q<=0;last_q<=0;frame_seq<=0;frame_gen<=0;frame_snap<=0;sources<=0;
   acc_xr<=0;acc_xi<=0;acc_yr<=0;acc_yi<=0;m_valid<=0;
   m_xr<=0;m_xi<=0;m_yr<=0;m_yi<=0;m_sequence<=0;m_generation<=0;m_weight_version<=0;m_snapshot<=0;m_sources<=0;fault<=0;
   sum_xr<=0;sum_xi<=0;sum_yr<=0;sum_yi<=0;
   for(j=0;j<8;j=j+1)begin pr[j]<=0;pi[j]<=0;end
   for(j=0;j<4;j=j+1)begin pair_r[j]<=0;pair_i[j]<=0;end
  end else begin
   if(weight_valid && weight_ready)loaded[weight_input]<=1;
   if(commit_valid && commit_ready)begin bank<=!bank;configured<=1;version<=commit_version;loaded<=0;end
   valid_q<={valid_q[3:0],fire};first_q<={first_q[3:0],fire && s_source==0};last_q<={last_q[3:0],fire && s_source==255};
   if(fire)begin
    data_q<=s_present?s_data:128'b0;
    if(s_source==0)begin
     frame_seq<=s_sequence;frame_gen<=s_generation;frame_snap<=s_snapshot;sources<=s_present?1:0;
     if(s_snapshot==0)block_live<=1;
    end else begin
     sources<=sources+s_present;
     if(s_sequence!=frame_seq || s_generation!=frame_gen || s_snapshot!=frame_snap)fault<=1;
    end
    if(s_source==255)waiting<=1;
   end
   if(valid_q[0])for(j=0;j<8;j=j+1)begin
    pr[j]<=$signed(data_q[j*16+:8])*$signed(wr[j][15:0])-$signed(data_q[j*16+8+:8])*$signed(wr[j][31:16]);
    pi[j]<=$signed(data_q[j*16+:8])*$signed(wr[j][31:16])+$signed(data_q[j*16+8+:8])*$signed(wr[j][15:0]);
   end
   if(valid_q[1])for(j=0;j<4;j=j+1)begin
    pair_r[j]<=$signed(pr[j])+$signed(pr[j+4]);pair_i[j]<=$signed(pi[j])+$signed(pi[j+4]);
   end
   if(valid_q[2])begin
    sum_xr<=$signed(pair_r[0])+$signed(pair_r[2]);sum_xi<=$signed(pair_i[0])+$signed(pair_i[2]);
    sum_yr<=$signed(pair_r[1])+$signed(pair_r[3]);sum_yi<=$signed(pair_i[1])+$signed(pair_i[3]);
   end
   if(valid_q[3])begin
    acc_xr<=(first_q[3]?36'sd0:acc_xr)+sum_xr;acc_xi<=(first_q[3]?36'sd0:acc_xi)+sum_xi;
    acc_yr<=(first_q[3]?36'sd0:acc_yr)+sum_yr;acc_yi<=(first_q[3]?36'sd0:acc_yi)+sum_yi;
    if(last_q[3])begin
     m_xr<=(first_q[3]?36'sd0:acc_xr)+sum_xr;m_xi<=(first_q[3]?36'sd0:acc_xi)+sum_xi;
     m_yr<=(first_q[3]?36'sd0:acc_yr)+sum_yr;m_yi<=(first_q[3]?36'sd0:acc_yi)+sum_yi;
     m_sequence<=frame_seq;m_generation<=frame_gen;m_snapshot<=frame_snap;m_weight_version<=version;m_sources<=sources;m_valid<=1;
    end
   end
   if(m_valid && m_ready)begin m_valid<=0;waiting<=0;if(m_snapshot==7)block_live<=0;end
  end
 end
endmodule
`default_nettype wire
