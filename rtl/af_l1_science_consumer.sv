// Full-size L1/T8 science consumer: committed ring -> two raw microtiles ->
// one arbitrary-weight dual-pol beam -> finite 16-entry result queue.
`default_nettype none
module af_l1_science_consumer #(parameter integer SLOT_W=3)(
 input wire clk,rst_n,flush,
 input wire desc_valid,output wire desc_ready,input wire [63:0] desc_sequence,desc_generation,
 input wire [SLOT_W-1:0] desc_slot,input wire [255:0] desc_mask,input wire [8:0] desc_count,
 output wire read_valid,input wire read_ready,output wire [SLOT_W-1:0] read_slot,
 output wire [15:0] read_source,output wire [1:0] read_word,
 input wire data_valid,output wire data_ready,input wire [511:0] data_out,
 output wire done_valid,input wire done_ready,output wire [63:0] done_sequence,done_generation,
 input wire weight_valid,output wire weight_ready,input wire [10:0] weight_input,input wire [31:0] weight_data,
 input wire commit_valid,output wire commit_ready,input wire [63:0] commit_version,
 output wire m_valid,input wire m_ready,output wire [347:0] m_data,
 output wire fault,output wire [63:0] reads,output wire [4:0] output_occupancy
);
 wire bv,br,sv,sr;wire [63:0] bs,bg,ss,sg;wire [SLOT_W-1:0] bslot,sslot;
 wire [255:0] mask;wire [8:0] cnt;wire [511:0] sd;wire [15:0] src;wire [1:0] word_index;
 wire tv,tr,tp,tl,tf;wire [127:0] td;wire [63:0] ts,tg;wire [2:0] snap;wire [15:0] source;
 wire ov,orr,bf;wire signed[35:0] xr,xi,yr,yi;wire[63:0] os,og,version;wire[2:0] ot;wire[8:0] oc;
 af_science_reader #(.WORDS(2),.SLOT_W(SLOT_W)) reader(.clk(clk),.rst_n(rst_n && !flush),
  .desc_valid(desc_valid),.desc_ready(desc_ready),.desc_sequence(desc_sequence),.desc_generation(desc_generation),.desc_slot(desc_slot),.desc_mask(desc_mask),.desc_count(desc_count),
  .block_valid(bv),.block_ready(br),.block_sequence(bs),.block_generation(bg),.block_slot(bslot),.block_mask(mask),.block_count(cnt),
  .read_valid(read_valid),.read_ready(read_ready),.read_slot(read_slot),.read_source(read_source),.read_word(read_word),
  .data_valid(data_valid),.data_ready(data_ready),.data_in(data_out),
  .sample_valid(sv),.sample_ready(sr),.sample_data(sd),.sample_source(src),.sample_word(word_index),.sample_sequence(ss),.sample_generation(sg),.sample_slot(sslot),
  .done_valid(done_valid),.done_ready(done_ready),.done_sequence(done_sequence),.done_generation(done_generation),
  .read_requests(reads),.data_beats(),.sample_beats(),.skipped_sources(),.busy_cycles(),.backpressure_cycles());
 af_science_tile_stream tiles(.clk(clk),.rst_n(rst_n),.flush(flush),
  .block_valid(bv),.block_ready(br),.block_sequence(bs),.block_generation(bg),.block_mask(mask),.block_count(cnt),
  .sample_valid(sv),.sample_ready(sr),.sample_data(sd),.sample_source(src),.sample_word(word_index),.sample_sequence(ss),.sample_generation(sg),
  .m_valid(tv),.m_ready(tr),.m_data(td),.m_sequence(ts),.m_generation(tg),.m_snapshot(snap),.m_source(source),.m_present(tp),.m_last(tl),
  .fault(tf),.input_words(),.output_words(),.stall_cycles(),.occupancy());
 af_beam_l1 beam(.clk(clk),.rst_n(rst_n),.flush(flush),
  .weight_valid(weight_valid),.weight_ready(weight_ready),.weight_input(weight_input),.weight_data(weight_data),
  .commit_valid(commit_valid),.commit_ready(commit_ready),.commit_version(commit_version),
  .s_valid(tv),.s_ready(tr),.s_data(td),.s_source(source),.s_snapshot(snap),.s_sequence(ts),.s_generation(tg),.s_present(tp),
  .m_valid(ov),.m_ready(orr),.m_xr(xr),.m_xi(xi),.m_yr(yr),.m_yi(yi),.m_sequence(os),.m_generation(og),.m_weight_version(version),.m_snapshot(ot),.m_sources(oc),.fault(bf));
 af_science_result_fifo result_fifo(.clk(clk),.rst_n(rst_n),.flush(flush),
  .s_valid(ov),.s_ready(orr),.s_data({xr,xi,yr,yi,os,og,version,ot,oc}),
  .m_valid(m_valid),.m_ready(m_ready),.m_data(m_data),.occupancy(output_occupancy));
 assign fault=tf || bf;
endmodule
`default_nettype wire
