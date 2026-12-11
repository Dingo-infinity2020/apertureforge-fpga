// Preserve the real network shell; connect its consumer pins to real science RTL.
import fs from'node:fs';import{fileURLToPath}from'node:url';import path from'node:path';
const root=fileURLToPath(new URL('../',import.meta.url));
let s=fs.readFileSync(path.join(root,'rtl/af_cmac_receive_shell.sv'),'utf8').replaceAll('\r\n','\n');
s=s.replace('module af_cmac_receive_shell #(','module af_cmac_beam_l1_shell #(').replace('WORDS_PER_PACKET=20','WORDS_PER_PACKET=2');
const pins=['desc_ready','read_valid','read_slot','read_source','read_word','data_ready','done_valid','done_sequence','done_generation'];
const declarations=[];
for(const pin of pins){const re=new RegExp('^ input wire([^\\n]*\\b'+pin+'),\\r?$','m'),match=s.match(re);if(!match)throw Error('Interface drift '+pin);declarations.push(' wire'+match[1]+';');s=s.replace(re,'');}
s=s.replace(' output wire [2:0] mac_bad_fcs\n',' output wire [2:0] mac_bad_fcs,\n input wire weight_valid,output wire weight_ready,input wire [10:0] weight_input,input wire [31:0] weight_data,\n input wire commit_valid,output wire commit_ready,input wire [63:0] commit_version,\n output wire science_valid,input wire science_ready,output wire [347:0] science_data,output wire science_fault\n');
// Normalize CRLF before header insertion matching.
if(!s.includes('input wire weight_valid')){
 s=s.replace(' output wire [2:0] mac_bad_fcs\r\n',' output wire [2:0] mac_bad_fcs,\r\n input wire weight_valid,output wire weight_ready,input wire [10:0] weight_input,input wire [31:0] weight_data,\r\n input wire commit_valid,output wire commit_ready,input wire [63:0] commit_version,\r\n output wire science_valid,input wire science_ready,output wire [347:0] science_data,output wire science_fault\r\n');
}
if(!s.includes('input wire weight_valid'))throw Error('MAC header drift');
if(!s.includes(');\n wire [511:0] mac_data'))throw Error('Shell declaration insertion point absent');
s=s.replace(');\n wire [511:0] mac_data',');\n'+declarations.join('\n')+'\n wire [511:0] mac_data');
s=s.replace('endmodule',`
 af_l1_science_consumer #(.SLOT_W(SW)) science(.clk(clk),.rst_n(rst_n),.flush(cfg_valid),
 .desc_valid(desc_valid),.desc_ready(desc_ready),.desc_sequence(desc_sequence),.desc_generation(desc_generation),.desc_slot(desc_slot),.desc_mask(desc_mask),.desc_count(desc_count),
 .read_valid(read_valid),.read_ready(read_ready),.read_slot(read_slot),.read_source(read_source),.read_word(read_word),
 .data_valid(data_valid),.data_ready(data_ready),.data_out(data_out),
 .done_valid(done_valid),.done_ready(done_ready),.done_sequence(done_sequence),.done_generation(done_generation),
 .weight_valid(weight_valid),.weight_ready(weight_ready),.weight_input(weight_input),.weight_data(weight_data),
 .commit_valid(commit_valid),.commit_ready(commit_ready),.commit_version(commit_version),
 .m_valid(science_valid),.m_ready(science_ready),.m_data(science_data),.fault(science_fault),.reads(),.output_occupancy());
endmodule`);
fs.writeFileSync(path.join(root,'rtl/af_cmac_beam_l1_shell.sv'),'`default_nettype none\n'+s+'\n`default_nettype wire\n');
let tcl=fs.readFileSync(path.join(root,'tcl/phase2_cmac_shell.tcl'),'utf8');
tcl=tcl.replace('if {$words_per_packet ni {20 24}}','if {$words_per_packet != 2}').replace('Supported shell storage points: 20 or 24 words','L1 science shell requires 2 words');
tcl=tcl.replace('af_cmac_rx af_cmac_receive_shell}', 'af_cmac_rx af_science_reader af_science_tile_stream af_beam_l1 af_science_result_fifo af_l1_science_consumer af_cmac_beam_l1_shell}');
tcl=tcl.replace('set_property top af_cmac_receive_shell','set_property top af_cmac_beam_l1_shell').replace('XPM_CDC XPM_FIFO','XPM_CDC XPM_FIFO XPM_MEMORY');
fs.writeFileSync(path.join(root,'tcl/m4_cmac_beam.tcl'),tcl);
