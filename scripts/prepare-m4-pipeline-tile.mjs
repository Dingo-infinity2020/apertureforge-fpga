import fs from 'node:fs';import path from 'node:path';import{execFileSync}from'node:child_process';import{fileURLToPath}from'node:url';
const root=fileURLToPath(new URL('../',import.meta.url)),build=path.resolve(process.argv[2]??''),mode=process.argv[3]??'tile';
const blocks=Number(process.argv[4]??16),pauseMode=process.argv[5]??'once';
if(!['tile','beam','stokes'].includes(mode))throw Error('Mode tile, beam or stokes required');
if(!process.argv[2]||path.dirname(build).toLowerCase()!==path.resolve(process.env.AF_BUILD_ROOT ?? (process.platform==='win32'?'D:/work/build/apertureforge-fpga':path.join(process.env.HOME,'apertureforge/build'))).toLowerCase()||!path.basename(build).startsWith('cx-')||fs.existsSync(build))throw Error('Fresh external cx build required');
const files=[...['af_afp1_header_check','af_packet_parser','af_ring_control','af_ring_store','af_receive_core','af_rx_ingress','af_receive_pipeline','af_science_reader','af_science_tile_stream'].map(s=>'rtl/'+s+'.sv'),
 'sim/tb_af_m4_pipeline_reader.sv','scripts/prepare-m4-pipeline-tile.mjs','scripts/generate-phase2-pipeline-vectors.mjs','scripts/run-vivado-sim-job.mjs',
 'models/packet.mjs','models/ethernet-frame.mjs','tcl/m4_pipeline_tile.tcl','constraints/af_pipeline_ooc.xdc',
 ...(mode!=='tile'?['rtl/af_beam_l1.sv','rtl/af_science_result_fifo.sv']:[]),
 ...(mode==='stokes'?['rtl/af_pol_products.sv','rtl/af_stokes_integrator.sv','rtl/af_stokes_output.sv']:[])];
fs.mkdirSync(build);for(const f of files){const dst=path.join(build,'source',f);fs.mkdirSync(path.dirname(dst),{recursive:true});fs.copyFileSync(path.join(root,f),dst);}
fs.mkdirSync(path.join(build,'vectors'));fs.mkdirSync(path.join(build,'reports'));
execFileSync(process.execPath,[path.join(root,'scripts/phase2-snapshot.mjs'),build,...files],{cwd:root,stdio:'inherit'});
execFileSync(process.execPath,[path.join(build,'source/scripts/generate-phase2-pipeline-vectors.mjs'),path.join(build,'vectors'),'1','3','5','125','burst','256',String(blocks),pauseMode],{stdio:'inherit'});
let tb=fs.readFileSync(path.join(root,'sim/tb_af_m4_pipeline_reader.sv'),'utf8');
for(const re of [/^ wire paused=.*;\r?$/m,/^ reg \[577:0\] load[^\n]+/m]){
 const declaration=tb.match(re)?.[0];if(!declaration)throw Error('Missing template declaration');
 tb=tb.replace(declaration,'').replace(' reg block_ready=1,sample_ready=1;',declaration+'\n reg block_ready=1,sample_ready=1;');
}
tb=tb.replace('`timescale 1ns/1ps','`timescale 1ns/1ps\n`default_nettype none');
const change=(from,to)=>{if(!tb.includes(from))throw Error('Template drift '+from);tb=tb.replace(from,to);};
change('module tb_af_m4_pipeline_reader;','module tb_af_m4_pipeline_tile;');
change('reg block_ready=1,sample_ready=1;',`wire block_ready,sample_ready;
 wire tmv,tmr,tp,tl,tf;wire [127:0] tdata;wire [63:0] tseq,tgen;wire [2:0] tsnap;wire [15:0] tsrc;wire [1:0] occupancy;
 integer fragments=0,overlap_cycles=0;wire [63:0] tile_iw,tile_ow,tile_stalls;
 assign tmr=!paused && tick%13<9;
 af_science_tile_stream tile_stream(.clk(clk),.rst_n(rst_n),.flush(cfgv),
 .block_valid(block_valid),.block_ready(block_ready),.block_sequence(block_sequence),.block_generation(block_generation),.block_mask(block_mask),.block_count(block_count),
 .sample_valid(sample_valid),.sample_ready(sample_ready),.sample_data(sample_data),.sample_source(sample_source),.sample_word(sample_word),.sample_sequence(sample_sequence),.sample_generation(sample_generation),
 .m_valid(tmv),.m_ready(tmr),.m_data(tdata),.m_sequence(tseq),.m_generation(tgen),.m_snapshot(tsnap),.m_source(tsrc),.m_present(tp),.m_last(tl),
 .fault(tf),.input_words(tile_iw),.output_words(tile_ow),.stall_cycles(tile_stalls),.occupancy(occupancy));
 always @(posedge clk)if(running)begin:tile_scoreboard
  integer eb,es,ep,gi;
  if(tf)$fatal(1,"tile stream fault");
  if(occupancy==3)overlap_cycles=overlap_cycles+1;
  if(tmv&&tmr)begin
   eb=fragments/2048;es=fragments%256;ep=(fragments/256)%8;gi=(eb*256+es)*2+ep/4;
   if(tdata!==gold[gi][128*(ep%4)+:128] || tseq!==64'(eb) || tgen!==64'd1 || tsrc!==16'(es) || tsnap!==3'(ep) || !tp || tl!==(fragments%2048==2047))$fatal(1,"pipeline tile fragment mismatch index=%0d",fragments);
   fragments=fragments+1;
  end
 end`);
change('if(finished==BLOCKS)begin','if(finished==BLOCKS && fragments==BLOCKS*2048)begin');
change('if(pause_cycles!=`AF_PIPE_PAUSE_TICKS)', 'if(tile_iw!=WORDS || tile_ow!=BLOCKS*2048)$fatal(1,"tile conservation mismatch");\n    if(pause_cycles!=`AF_PIPE_PAUSE_TICKS)');
change('peak_resident_sources=%0d pause_cycles=%0d\\n','peak_resident_sources=%0d pause_cycles=%0d fragments=%0d overlap_cycles=%0d\\n');
change('fifo_peak,peak_resident,pause_cycles);','fifo_peak,peak_resident,pause_cycles,fragments,overlap_cycles);');
if(mode!=='tile'){
 change('assign tmr=!paused && tick%13<9;',`wire bready,bvalid,brdy,bfault;wire signed[35:0] bxr,bxi,byr,byi;
 reg wv=0,cv=0;reg[10:0] wi=0;reg[31:0] wd=0;wire wr,cr;
 wire[63:0] bsq,bgn,bver;wire[2:0] bsn;wire[8:0] bcnt;
 wire[347:0] packed_beam={bxr,bxi,byr,byi,bsq,bgn,bver,bsn,bcnt};wire[347:0] out_beam;
 wire ov;wire[4:0] oq;integer beam_frames=0;reg[31:0] beam_weights[0:2047];reg[143:0] beam_gold[0:BLOCKS*8-1];
 assign tmr=bready;
 af_beam_l1 beam(.clk(clk),.rst_n(rst_n),.flush(cfgv),.weight_valid(wv),.weight_ready(wr),.weight_input(wi),.weight_data(wd),.commit_valid(cv),.commit_ready(cr),.commit_version(64'd101),
 .s_valid(tmv),.s_ready(bready),.s_data(tdata),.s_source(tsrc),.s_snapshot(tsnap),.s_sequence(tseq),.s_generation(tgen),.s_present(tp),
 .m_valid(bvalid),.m_ready(brdy),.m_xr(bxr),.m_xi(bxi),.m_yr(byr),.m_yi(byi),.m_sequence(bsq),.m_generation(bgn),.m_weight_version(bver),.m_snapshot(bsn),.m_sources(bcnt),.fault(bfault));
 af_science_result_fifo outqueue(.clk(clk),.rst_n(rst_n),.flush(cfgv),.s_valid(bvalid),.s_ready(brdy),.s_data(packed_beam),
 .m_valid(ov),.m_ready(!paused && tick%13<9),.m_data(out_beam),.occupancy(oq));
 always @(posedge clk)if(running)begin
  if(cycles%8192==0)$display("BEAM_PROGRESS cycle=%0d frames=%0d fragments=%0d blocks=%0d tile=%b waiting=%b bvalid=%b brdy=%b oq=%0d ov=%b ready=%b pause=%b cv=%b",cycles,beam_frames,fragments,finished,occupancy,beam.waiting,bvalid,brdy,oq,ov,(!paused && tick%13<9),paused,cv);
  if(bfault)$fatal(1,"beam protocol fault");
  if(ov && !paused && tick%13<9)begin
   if(out_beam[347:204]!==beam_gold[beam_frames] || out_beam[203:140]!==64'(beam_frames/8) || out_beam[139:76]!==64'd1 || out_beam[75:12]!==64'd101 || out_beam[11:9]!==3'(beam_frames%8) || out_beam[8:0]!==9'd256)$fatal(1,"end-to-end beam mismatch frame=%0d got=%h expected=%h",beam_frames,out_beam[347:204],beam_gold[beam_frames]);
   beam_frames=beam_frames+1;
  end
 end`);
 change('$readmemh(`AF_PIPE_LOAD_FILE,load);',`$readmemh("${build.replaceAll('\\','/')}/vectors/beam_weights.mem",beam_weights);
  $readmemh("${build.replaceAll('\\','/')}/vectors/beam_gold.mem",beam_gold);
  $readmemh(\`AF_PIPE_LOAD_FILE,load);`);
 change('@(negedge clk);cfgv=0;wait(online);repeat(4)@(negedge rx_clk);',`@(negedge clk);cfgv=0;wait(online);
  begin integer w;for(w=0;w<2048;w=w+1)begin @(negedge clk);wv=1;wi=w;wd=beam_weights[w];do @(posedge clk);while(!wr);end end
  @(negedge clk);wv=0;cv=1;do @(posedge clk);while(!cr);@(negedge clk);cv=0;
  repeat(4)@(negedge rx_clk);`);
 change('if(finished==BLOCKS && fragments==BLOCKS*2048)begin','if(finished==BLOCKS && fragments==BLOCKS*2048 && beam_frames==BLOCKS*8)begin');
 change('overlap_cycles=%0d\\n','overlap_cycles=%0d beam_frames=%0d\\n');
 change('fragments,overlap_cycles);','fragments,overlap_cycles,beam_frames);');
 const vals=Array.from({length:2048},(_,i)=>[((i*811+93)%65536)-32768,((i*491+777)%65536)-32768]);
 const hex=(v,bits)=>BigInt.asUintN(bits,BigInt(v)).toString(16).padStart(bits/4,'0');
 fs.writeFileSync(path.join(build,'vectors/beam_weights.mem'),vals.map(([r,i])=>hex(i,16)+hex(r,16)).join('\n')+'\n');
 const raw=fs.readFileSync(path.join(build,'vectors/pipeline_gold.mem'),'utf8').trim().split(/\r?\n/).map(h=>Buffer.from(h,'hex').reverse()),expected=[];
 for(let block=0;block<blocks;block++)for(let t=0;t<8;t++){
  const sums=[0n,0n,0n,0n];
  for(let s=0;s<256;s++)for(let local=0;local<8;local++){
   const buf=raw[(block*256+s)*2+Math.floor(t/4)],o=(t%4)*16+local*2;
   const ar=BigInt(buf.readInt8(o)),ai=BigInt(buf.readInt8(o+1)),[wr,wi]=vals[s*8+local].map(BigInt),pol=local%2;
   sums[pol*2]+=ar*wr-ai*wi;sums[pol*2+1]+=ar*wi+ai*wr;
  }
  expected.push(sums.map(s=>hex(s,36)).join(''));
 }
 fs.writeFileSync(path.join(build,'vectors/beam_gold.mem'),expected.join('\n')+'\n');
 if(mode==='stokes'){
  const integrated=[];
  for(let b=0;b<blocks;b++){
   const sum=[0n,0n,0n,0n];
   for(let t=0;t<8;t++){
    const [xr,xi,yr,yi]=expected[b*8+t].match(/.{9}/g).map(h=>BigInt.asIntN(36,BigInt('0x'+h)));
    const products=[xr*xr+xi*xi+yr*yr+yi*yi,xr*xr+xi*xi-yr*yr-yi*yi,2n*(xr*yr+xi*yi),2n*(xr*yi-xi*yr)];
    for(let k=0;k<4;k++)sum[k]+=products[k];
   }
   integrated.push(sum.map(v=>hex(v,84)).join(''));
  }
  fs.writeFileSync(path.join(build,'vectors/stokes_gold.mem'),integrated.join('\n')+'\n');
 }
}
if(mode==='stokes'){
 change('wire ov;wire[4:0] oq;',`wire voltage_ready,svout,sfault;wire[591:0] stokes_data;wire[2:0] stokes_occupancy;
 integer stokes_windows=0;reg[335:0] stokes_gold[0:BLOCKS-1];
 reg holding=0;reg[591:0] held;
 wire ov;wire[4:0] oq;`);
 change('.m_valid(ov),.m_ready(!paused && tick%13<9)', '.m_valid(ov),.m_ready(voltage_ready)');
 change('if(ov && !paused && tick%13<9)', 'if(ov && voltage_ready)');
 change(' af_science_result_fifo outqueue(',` af_stokes_output stokes(.clk(clk),.rst_n(rst_n),.flush(cfgv),.s_valid(ov),.s_ready(voltage_ready),.s_data(out_beam),
 .m_valid(svout),.m_ready(!paused && tick%13<9),.m_data(stokes_data),.fault(sfault),.occupancy(stokes_occupancy));
 always @(posedge clk)begin
  if(!rst_n || cfgv)holding<=0;
  else if(running)begin
   if(sfault)$fatal(1,"end-to-end Stokes continuity fault");
   if(holding && (!svout || stokes_data!==held))$fatal(1,"integrated output changed under backpressure");
   holding<=svout && (paused || tick%13>=9);held<=stokes_data;
   if(svout && !paused && tick%13<9)begin
    if(stokes_windows>=BLOCKS)$fatal(1,"excess Stokes windows");
    if(stokes_data[591:256]!==stokes_gold[stokes_windows] || stokes_data[255:192]!==64'(stokes_windows*8) || stokes_data[191:128]!==64'd1 || stokes_data[127:64]!==64'd101 || stokes_data[63:32]!==32'd8 || stokes_data[31:0]!==32'd2048)$fatal(1,"exact Stokes integral/metadata mismatch window=%0d",stokes_windows);
    stokes_windows=stokes_windows+1;
   end
  end
 end
 af_science_result_fifo outqueue(`);
 change('$readmemh(`AF_PIPE_LOAD_FILE,load);',`$readmemh("${build.replaceAll('\\','/')}/vectors/stokes_gold.mem",stokes_gold);
  $readmemh(\`AF_PIPE_LOAD_FILE,load);`);
 change('beam_frames==BLOCKS*8)begin','beam_frames==BLOCKS*8 && stokes_windows==BLOCKS)begin');
 change('beam_frames=%0d\\n','beam_frames=%0d stokes_windows=%0d\\n');
 change('fragments,overlap_cycles,beam_frames);','fragments,overlap_cycles,beam_frames,stokes_windows);');
}
if(pauseMode==='periodic'){
 change('wire paused=tick>=`AF_PIPE_PAUSE_START_TICKS && tick<`AF_PIPE_PAUSE_START_TICKS+`AF_PIPE_PAUSE_TICKS;',
  'wire paused=tick>=`AF_PIPE_PAUSE_START_TICKS && (tick-`AF_PIPE_PAUSE_START_TICKS)%`AF_PIPE_PAUSE_INTERVAL_TICKS<`AF_PIPE_PAUSE_TICKS;');
 change('if(pause_cycles!=`AF_PIPE_PAUSE_TICKS)','if(pause_windows<BLOCKS/8-1)');
}
change('pause_cycles=%0d fragments=', 'pause_cycles=%0d pause_windows=%0d fragments=');
change('fifo_peak,peak_resident,pause_cycles,fragments,', 'fifo_peak,peak_resident,pause_cycles,pause_windows,fragments,');
if(process.argv[6]==='metrics'){
 change(' integer fragments=0,overlap_cycles=0;',`integer first_reserve[0:BLOCKS-1],desc_tick[0:BLOCKS-1];
 integer reserve_done_min=2147483647,reserve_done_max=0,desc_done_min=2147483647,desc_done_max=0;
 integer measured_blocks=0;reg[63:0] reserve_done_sum=0,desc_done_sum=0;
 initial begin integer n;for(n=0;n<BLOCKS;n=n+1)begin first_reserve[n]=-1;desc_tick[n]=-1;end end
 integer fragments=0,overlap_cycles=0;`);
 change('   if(rf || mf || fault)$fatal',`   if(dut.core.control.cmd_valid && dut.core.control.cmd_ready && dut.core.control.cmd_op==0 && dut.core.control.reason==0)begin
    if(dut.core.control.cmd_sequence>=BLOCKS)$fatal(1,"metrics reservation out of range");
    if(first_reserve[dut.core.control.cmd_sequence]<0)first_reserve[dut.core.control.cmd_sequence]=cycles;
   end
   if(dv && dr)desc_tick[ds]=cycles;
   if(done_valid && done_ready)begin:measure_release
    integer a,b;
    if(first_reserve[done_sequence]<0 || desc_tick[done_sequence]<0)$fatal(1,"release without measured reservation/descriptor");
    a=cycles-first_reserve[done_sequence];b=cycles-desc_tick[done_sequence];
    if(a<reserve_done_min)reserve_done_min=a;if(a>reserve_done_max)reserve_done_max=a;
    if(b<desc_done_min)desc_done_min=b;if(b>desc_done_max)desc_done_max=b;
    reserve_done_sum=reserve_done_sum+a;desc_done_sum=desc_done_sum+b;measured_blocks=measured_blocks+1;
   end
   if(rf || mf || fault)$fatal`);
 change('    $display("AF_M4_PIPELINE_READER_PASS',`    if(measured_blocks!=BLOCKS || reader.read_requests!=reads || reader.data_beats!=reads || reader.sample_beats!=samples)$fatal(1,"reader measurement conservation");
    begin integer mf;mf=$fopen("${build.replaceAll('\\','/')}/vectors/reader_metrics.json","w");
     $fwrite(mf,"{\\"blocks\\":%0d,\\"reads\\":%0d,\\"busy_cycles\\":%0d,\\"sample_backpressure_cycles\\":%0d,\\"reserve_to_done_min_cycles\\":%0d,\\"reserve_to_done_max_cycles\\":%0d,\\"reserve_to_done_sum_cycles\\":%0d,\\"desc_to_done_min_cycles\\":%0d,\\"desc_to_done_max_cycles\\":%0d,\\"desc_to_done_sum_cycles\\":%0d}\\n",measured_blocks,reads,reader.busy_cycles,reader.backpressure_cycles,reserve_done_min,reserve_done_max,reserve_done_sum,desc_done_min,desc_done_max,desc_done_sum);$fclose(mf);
    end
    $display("AF_M4_PIPELINE_READER_PASS`);
}
fs.writeFileSync(path.join(build,'source/sim/tb_af_m4_pipeline_tile.sv'),tb);
fs.writeFileSync(path.join(build,'generated_config.json'),JSON.stringify({mode,generated_testbench:'source/sim/tb_af_m4_pipeline_tile.sv',note:'Derived from frozen reader TB with full raw-word, fragment and optional independent BigInt beam scoreboards'},null,2)+'\n');
fs.writeFileSync(path.join(build,'vectors/m4_pr_config.svh'),'`define M4_PR_PASS "'+build.replaceAll('\\','/')+'/vectors/pipeline_tile_pass.txt"\n');
