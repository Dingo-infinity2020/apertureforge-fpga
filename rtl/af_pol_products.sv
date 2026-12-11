// Linear X/Y convention: I=XX+YY, Q=XX-YY, U=2Re(XY*), V=-2Im(XY*).
// Exact integer products of 36-bit components; all outputs are signed 74 bits.
`default_nettype none
module af_pol_products(
 input wire clk,rst_n,flush,input wire s_valid,output wire s_ready,
 input wire signed[35:0] s_xr,s_xi,s_yr,s_yi,
 input wire[63:0] s_sequence,s_generation,s_weight_version,input wire[2:0] s_snapshot,input wire[8:0] s_sources,
 output reg m_valid,input wire m_ready,output reg signed[73:0] m_i,m_q,m_u,m_v,
 output reg[63:0] m_sequence,m_generation,m_weight_version,output reg[2:0] m_snapshot,output reg[8:0] m_sources
);
 reg pv;reg signed[71:0] xxr,xxi,yyr,yyi,xryr,xiyi,xryi,xiyr;
 reg[63:0] seq,gen,version;reg[2:0] snapshot;reg[8:0] sources;
 wire advance=!m_valid||m_ready;
 assign s_ready=rst_n&&!flush&&(!pv||advance);
 always @(posedge clk)begin
  if(!rst_n||flush)begin
   pv<=0;m_valid<=0;xxr<=0;xxi<=0;yyr<=0;yyi<=0;xryr<=0;xiyi<=0;xryi<=0;xiyr<=0;
   seq<=0;gen<=0;version<=0;snapshot<=0;sources<=0;
   m_i<=0;m_q<=0;m_u<=0;m_v<=0;m_sequence<=0;m_generation<=0;m_weight_version<=0;m_snapshot<=0;m_sources<=0;
  end else begin
   if(advance)begin
    m_valid<=pv;
    if(pv)begin
     m_i<=$signed(xxr)+$signed(xxi)+$signed(yyr)+$signed(yyi);
     m_q<=$signed(xxr)+$signed(xxi)-$signed(yyr)-$signed(yyi);
     m_u<=($signed(xryr)+$signed(xiyi))<<<1;
     m_v<=($signed(xryi)-$signed(xiyr))<<<1;
     m_sequence<=seq;m_generation<=gen;m_weight_version<=version;m_snapshot<=snapshot;m_sources<=sources;
    end
   end
   if(s_ready)begin
    pv<=s_valid;
    if(s_valid)begin
     xxr<=s_xr*s_xr;xxi<=s_xi*s_xi;yyr<=s_yr*s_yr;yyi<=s_yi*s_yi;
     xryr<=s_xr*s_yr;xiyi<=s_xi*s_yi;xryi<=s_xr*s_yi;xiyr<=s_xi*s_yr;
     seq<=s_sequence;gen<=s_generation;version<=s_weight_version;snapshot<=s_snapshot;sources<=s_sources;
    end
   end
  end
 end
endmodule
`default_nettype wire
