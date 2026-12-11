// Consecutive fixed K-frame windows. No silent gap filling, no mixed generation
// or coefficient versions within a window. Flush discards partial accumulation.
`default_nettype none
module af_stokes_integrator #(parameter integer K=8)(
 input wire clk,rst_n,flush,input wire s_valid,output wire s_ready,
 input wire signed[73:0] s_i,s_q,s_u,s_v,
 input wire[63:0] s_sequence,s_generation,s_weight_version,input wire[2:0] s_snapshot,input wire[8:0] s_sources,
 output reg m_valid,input wire m_ready,output reg signed[83:0] m_i,m_q,m_u,m_v,
 output reg[63:0] m_first_spectrum,m_generation,m_weight_version,
 output reg[31:0] m_valid_frames,m_source_sum,output reg fault
);
 initial begin
  if(K<1 || K>1024)$fatal(1,"84-bit integrator requires 1<=K<=1024; widen accumulator before larger K");
 end
 reg[31:0] count,valid_frames,source_sum;
 reg signed[83:0] ai,aq,au,av;
 reg[63:0] first_spectrum,expected_spectrum,gen,version;
 wire[63:0] spectrum={s_sequence[60:0],s_snapshot};
 assign s_ready=rst_n&&!flush&&!fault&&(!m_valid||m_ready);
 always @(posedge clk)begin
  if(!rst_n||flush)begin
   count<=0;valid_frames<=0;source_sum<=0;ai<=0;aq<=0;au<=0;av<=0;first_spectrum<=0;expected_spectrum<=0;gen<=0;version<=0;
   m_valid<=0;m_i<=0;m_q<=0;m_u<=0;m_v<=0;m_first_spectrum<=0;m_generation<=0;m_weight_version<=0;m_valid_frames<=0;m_source_sum<=0;fault<=0;
  end else begin
   if(m_valid&&m_ready)m_valid<=0;
   if(s_valid&&s_ready)begin
    if(s_sequence[63:61]!=0 || count!=0 && (spectrum!=expected_spectrum || s_generation!=gen || s_weight_version!=version))fault<=1;
    else begin
     if(count==0)begin first_spectrum<=spectrum;gen<=s_generation;version<=s_weight_version;end
     expected_spectrum<=spectrum+1;
     ai<=(count==0?84'sd0:ai)+s_i;aq<=(count==0?84'sd0:aq)+s_q;
     au<=(count==0?84'sd0:au)+s_u;av<=(count==0?84'sd0:av)+s_v;
     valid_frames<=(count==0?32'd0:valid_frames)+(s_sources!=0);
     source_sum<=(count==0?32'd0:source_sum)+s_sources;
     if(count==K-1)begin
      count<=0;m_valid<=1;
      m_i<=(count==0?84'sd0:ai)+s_i;m_q<=(count==0?84'sd0:aq)+s_q;
      m_u<=(count==0?84'sd0:au)+s_u;m_v<=(count==0?84'sd0:av)+s_v;
      m_first_spectrum<=count==0?spectrum:first_spectrum;
      m_generation<=s_generation;m_weight_version<=s_weight_version;
      m_valid_frames<=(count==0?32'd0:valid_frames)+(s_sources!=0);
      m_source_sum<=(count==0?32'd0:source_sum)+s_sources;
     end else count<=count+1;
    end
   end
  end
 end
endmodule
`default_nettype wire
