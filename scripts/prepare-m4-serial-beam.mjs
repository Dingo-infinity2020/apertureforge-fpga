// Real GT/CMAC peer test against the same top used for hardware implementation.
import fs from'node:fs';import path from'node:path';import{execFileSync}from'node:child_process';import{createHash}from'node:crypto';import{fileURLToPath}from'node:url';
const root=fileURLToPath(new URL('../',import.meta.url)),build=path.resolve(process.argv[2]??''),job=path.join(build,'serial_beam_verification');
const parent=path.resolve(process.env.AF_BUILD_ROOT ?? (process.platform==='win32'?'D:/work/build/apertureforge-fpga':path.join(process.env.HOME,'apertureforge/build')));
if(path.dirname(build).toLowerCase()!==parent.toLowerCase()||!path.basename(build).startsWith('cx-')||!fs.existsSync(path.join(build,'source_snapshot.json'))||fs.existsSync(job))throw Error('Fresh supplemental directory in owned frozen build required');
const files=['sim/tb_af_cmac_receive_shell.sv','tcl/phase2_cmac_sim.tcl','tcl/phase2_cmac_serial_run.tcl','scripts/prepare-m4-serial-beam.mjs','scripts/generate-phase2-pipeline-vectors.mjs','scripts/run-vivado-sim-job.mjs','models/packet.mjs','models/ethernet-frame.mjs'];
fs.mkdirSync(job);for(const f of files){const d=path.join(job,'source',f);fs.mkdirSync(path.dirname(d),{recursive:true});fs.copyFileSync(path.join(root,f),d);}
fs.mkdirSync(path.join(job,'vectors'));
execFileSync(process.execPath,[path.join(root,'scripts/phase2-snapshot.mjs'),job,...files],{cwd:root,stdio:'inherit'});
execFileSync(process.execPath,[path.join(job,'source/scripts/generate-phase2-pipeline-vectors.mjs'),path.join(job,'vectors'),'1','3','5','125','burst','256','16','once'],{stdio:'inherit'});
let tb=fs.readFileSync(path.join(root,'sim/tb_af_cmac_receive_shell.sv'),'utf8');
const replace=(from,to)=>{if(!tb.includes(from))throw Error('Serial TB drift '+from);tb=tb.replace(from,to);};
replace(' wire rx_clk,peer_clk;',` reg wv=0,cv=0;reg [10:0] wi=0;reg [31:0] wd=0;wire wr,cr,science_valid,science_fault;wire [347:0] science_data;
 reg [31:0] beam_weights[0:2047];reg[143:0] beam_gold[0:127];integer beam_frames=0;
 wire rx_clk,peer_clk;`);
replace('af_cmac_receive_shell #(','af_cmac_beam_l1_shell #(');
replace(' .init_clk(init_clk),.gt_ref_clk_p(ref_clk)',` .weight_valid(wv),.weight_ready(wr),.weight_input(wi),.weight_data(wd),.commit_valid(cv),.commit_ready(cr),.commit_version(64'd101),
 .science_valid(science_valid),.science_ready(!paused && tick%13<9),.science_data(science_data),.science_fault(science_fault),
 .init_clk(init_clk),.gt_ref_clk_p(ref_clk)`);
for(const pin of ['desc_ready','read_valid','read_slot','read_source','read_word','data_ready','done_valid','done_sequence','done_generation']){
 const re=new RegExp('\\.'+pin+'\\([^)]*\\),?');if(!re.test(tb))throw Error('Missing consumer pin '+pin);tb=tb.replace(re,'');
}
// Move pause declaration ahead of all instances; no implicit nets are permitted.
const pause=tb.match(/ wire paused=[\s\S]*?;\r?\n/)?.[0];if(!pause)throw Error('Pause declaration absent');
tb=tb.replace(pause,'').replace(' af_cmac_beam_l1_shell #',pause+' af_cmac_beam_l1_shell #');
const a=tb.indexOf(' always @(negedge clk)if(running)begin'),z=tb.indexOf(' always @(posedge clk)begin',a);if(a<0||z<0)throw Error('Consumer process absent');tb=tb.slice(0,a)+tb.slice(z);
const i=tb.indexOf('   if(rdv&&rdr)begin'),j=tb.indexOf('   if(finished==BLOCKS)begin',i);if(i<0||j<0)throw Error('Scoreboard range absent');
tb=tb.slice(0,i)+`   if(dut.read_valid && rdr)qin=qin+1;
   if(mdv && dut.data_ready)begin if(qout>=WORDS || md!==gold[qout])$fatal(1,"raw serial ring mismatch word=%0d",qout);qout=qout+1;end
   if(dut.done_valid && done_ready)finished=finished+1;
   if(science_fault)$fatal(1,"science fault in real serial shell");
   if(science_valid && !paused && tick%13<9)begin
    if(science_data[347:204]!==beam_gold[beam_frames] || science_data[203:140]!==64'(beam_frames/8) || science_data[139:76]!==64'd1 || science_data[75:12]!==64'd101 || science_data[11:9]!==3'(beam_frames%8) || science_data[8:0]!==9'd256)$fatal(1,"serial exact beam mismatch frame=%0d",beam_frames);
    beam_frames=beam_frames+1;
   end
`+tb.slice(j);
replace('if(finished==BLOCKS)begin','if(finished==BLOCKS && beam_frames==BLOCKS*8)begin');
replace('pause_windows=%0d\\n','pause_windows=%0d beam_frames=%0d\\n');replace('pause_cycles,pause_windows);$fclose','pause_cycles,pause_windows,beam_frames);$fclose');
replace('  $readmemh(`AF_PIPE_LOAD_FILE,load);',`  $readmemh("${job.replaceAll('\\','/')}/vectors/beam_weights.mem",beam_weights);
  $readmemh("${job.replaceAll('\\','/')}/vectors/beam_gold.mem",beam_gold);
  $readmemh(\`AF_PIPE_LOAD_FILE,load);`);
replace('@(negedge clk);cfgv=0;wait(online);repeat(4)@(negedge rx_clk);',`@(negedge clk);cfgv=0;wait(online);
  begin integer w;for(w=0;w<2048;w=w+1)begin @(negedge clk);wv=1;wi=w;wd=beam_weights[w];do @(posedge clk);while(!wr);end end
  @(negedge clk);wv=0;cv=1;do @(posedge clk);while(!cr);@(negedge clk);cv=0;
  repeat(4)@(negedge rx_clk);`);
tb=tb.replace('`include "af_pipeline_config.svh"','`include "'+job.replaceAll('\\','/')+'/vectors/af_pipeline_config.svh"');
fs.writeFileSync(path.join(job,'source/sim/tb_af_cmac_receive_shell.sv'),tb);
const raw=fs.readFileSync(path.join(job,'vectors/pipeline_gold.mem'),'utf8').trim().split(/\r?\n/).map(s=>Buffer.from(s,'hex').reverse());
const weights=Array.from({length:2048},(_,i)=>[((i*811+93)%65536)-32768,((i*491+777)%65536)-32768]);
const hex=(v,n)=>BigInt.asUintN(n,BigInt(v)).toString(16).padStart(n/4,'0'),gold=[];
for(let b=0;b<16;b++)for(let t=0;t<8;t++){
 const acc=[0n,0n,0n,0n];for(let s=0;s<256;s++)for(let local=0;local<8;local++){
  const d=raw[(b*256+s)*2+Math.floor(t/4)],off=(t%4)*16+local*2,[wr,wi]=weights[s*8+local].map(BigInt),ar=BigInt(d.readInt8(off)),ai=BigInt(d.readInt8(off+1)),p=local%2;
  acc[p*2]+=ar*wr-ai*wi;acc[p*2+1]+=ar*wi+ai*wr;
 }gold.push(acc.map(v=>hex(v,36)).join(''));
}
fs.writeFileSync(path.join(job,'vectors/beam_weights.mem'),weights.map(([r,i])=>hex(i,16)+hex(r,16)).join('\n')+'\n');
fs.writeFileSync(path.join(job,'vectors/beam_gold.mem'),gold.join('\n')+'\n');
let tcl=fs.readFileSync(path.join(root,'tcl/phase2_cmac_sim.tcl'),'utf8').replace('"CMAC_GT_SERIAL"','"CMAC_GT_SERIAL_BEAM"').replace('"read_words":%d','"read_words":%d,"beam_frames":128');
fs.writeFileSync(path.join(job,'source/tcl/phase2_cmac_sim.tcl'),tcl);
const hash=f=>createHash('sha256').update(fs.readFileSync(f)).digest('hex');
fs.writeFileSync(path.join(job,'generated_config.json'),JSON.stringify({scope:'Real af_cmac_beam_l1_shell and real CMAC/GT transmitter',modified_testbench_sha256:hash(path.join(job,'source/sim/tb_af_cmac_receive_shell.sv')),modified_sim_tcl_sha256:hash(path.join(job,'source/tcl/phase2_cmac_sim.tcl')),beam_weights_sha256:hash(path.join(job,'vectors/beam_weights.mem')),beam_oracle_sha256:hash(path.join(job,'vectors/beam_gold.mem')),nf:1,packets:4096,beam_frames:128},null,2)+'\n');
