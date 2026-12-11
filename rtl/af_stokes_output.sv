// Beam packet -> exact Stokes -> K8 integration -> bounded four-result queue.
// Packet: {I84,Q84,U84,V84,first_spectrum64,generation64,weight_version64,
//          valid_frames32,source_sum32}. No normalization/rounding is applied.
`default_nettype none
module af_stokes_output(
 input wire clk,rst_n,flush,input wire s_valid,output wire s_ready,input wire[347:0] s_data,
 output wire m_valid,input wire m_ready,output wire[591:0] m_data,
 output wire fault,output wire[2:0] occupancy
);
 wire pv,pr,iv,ir;wire signed[73:0] pi,pq,pu,pv_stokes;
 wire[63:0] ps,pg,pw;wire[2:0] pt;wire[8:0] pc;
 wire signed[83:0] ii,iq,iu,iv_stokes;
 wire[63:0] first,gen,version;wire[31:0] frames,sources;
 af_pol_products products(.clk(clk),.rst_n(rst_n),.flush(flush),.s_valid(s_valid),.s_ready(s_ready),
  .s_xr(s_data[347:312]),.s_xi(s_data[311:276]),.s_yr(s_data[275:240]),.s_yi(s_data[239:204]),
  .s_sequence(s_data[203:140]),.s_generation(s_data[139:76]),.s_weight_version(s_data[75:12]),.s_snapshot(s_data[11:9]),.s_sources(s_data[8:0]),
  .m_valid(pv),.m_ready(pr),.m_i(pi),.m_q(pq),.m_u(pu),.m_v(pv_stokes),.m_sequence(ps),.m_generation(pg),.m_weight_version(pw),.m_snapshot(pt),.m_sources(pc));
 af_stokes_integrator #(.K(8)) integration(.clk(clk),.rst_n(rst_n),.flush(flush),.s_valid(pv),.s_ready(pr),
  .s_i(pi),.s_q(pq),.s_u(pu),.s_v(pv_stokes),.s_sequence(ps),.s_generation(pg),.s_weight_version(pw),.s_snapshot(pt),.s_sources(pc),
  .m_valid(iv),.m_ready(ir),.m_i(ii),.m_q(iq),.m_u(iu),.m_v(iv_stokes),.m_first_spectrum(first),.m_generation(gen),.m_weight_version(version),.m_valid_frames(frames),.m_source_sum(sources),.fault(fault));
 af_science_result_fifo #(.WIDTH(592),.DEPTH(4)) output_queue(.clk(clk),.rst_n(rst_n),.flush(flush),
  .s_valid(iv),.s_ready(ir),.s_data({ii,iq,iu,iv_stokes,first,gen,version,frames,sources}),
  .m_valid(m_valid),.m_ready(m_ready),.m_data(m_data),.occupancy(occupancy));
endmodule
`default_nettype wire
