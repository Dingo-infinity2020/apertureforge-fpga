// Read-only experiment collector; writes compact repository evidence, starts no tools.
import fs from'node:fs';import path from'node:path';import{createHash}from'node:crypto';import{fileURLToPath}from'node:url';
const root=fileURLToPath(new URL('../',import.meta.url)),base='D:/work/build/apertureforge-fpga';
const read=p=>fs.existsSync(p)?fs.readFileSync(p,'utf8'):'';
const sha=p=>fs.existsSync(p)?createHash('sha256').update(fs.readFileSync(p)).digest('hex'):null;
const artifact=p=>({path:p,sha256:sha(p)});
function collect(id,sub='',accepted=true,reason=null){
 const build=path.join(base,id),job=path.join(build,sub),statusText=read(path.join(job,'job_status.json')),state=statusText?JSON.parse(statusText):null;
 const specText=read(path.join(job,'job_spec.json')),spec=specText?JSON.parse(specText):null;
 const marker=spec?read(spec.marker).trim():'';
 const fresh=!!(state?.started_utc&&spec&&fs.existsSync(spec.marker)&&fs.statSync(spec.marker).mtimeMs>=Date.parse(state.started_utc)&&fs.statSync(spec.marker).mtimeMs<=Date.parse(state.observed_utc)+2000);
 const snapText=read(path.join(build,'source_snapshot.json')),snapshot=snapText?JSON.parse(snapText):null;
 const sources=Object.entries(snapshot?.source_sha256??{}).filter(([f])=>f.startsWith('rtl/')).map(([f,h])=>({file:f,expected:h,
  frozen_verified:createHash('sha256').update(read(path.join(build,'source',f)).replaceAll('\r\n','\n')).digest('hex')===h,
  current_matches:createHash('sha256').update(read(path.join(root,f)).replaceAll('\r\n','\n')).digest('hex')===h}));
 const util=read(path.join(build,'reports/utilization_impl_1.rpt')),timing=read(path.join(build,'reports/timing_impl_1.rpt'));
 const n=re=>{const m=util.match(re);return m?Number(m[1].replaceAll(',','')):null;};
 const timingRow=timing.match(/WNS\(ns\)[^\n]*\n[^\n]*\n\s*([^\n]+)/)?.[1].trim().split(/\s+/).map(Number);
 const stdout=read(path.join(job,'simulate.stdout.txt'));
 return {build,job:sub||null,retained:accepted,rejected_reason:reason,
  source_snapshot:artifact(path.join(build,'source_snapshot.json')),rtl_identity:sources,
  simulation:{status:state?.status??'NOT_RUN',scope:state?.verification_scope??null,passed:!!(accepted&&state?.status==='COMPLETE'&&fresh&&marker===state.acceptance),
   marker_fresh:fresh,acceptance:state?.acceptance??null,metrics:state?.metrics??null,error:state?.error??null,
   started_utc:state?.started_utc,observed_utc:state?.observed_utc,
   last_progress:stdout.split(/\r?\n/).filter(s=>/AF_SERIAL_(TIME|PROGRESS)/.test(s)).at(-1)??null,
   artifacts:['job_status.json','generated_config.json','compile.stdout.txt','elaborate.stdout.txt','simulate.stdout.txt'].filter(f=>fs.existsSync(path.join(job,f))).map(f=>artifact(path.join(job,f))),marker:spec?artifact(spec.marker):null},
  routed:timingRow?{status:'REPORTS_COLLECTED',lut:n(/\|\s*CLB LUTs\*?\s*\|\s*([\d,]+)/),ff:n(/\|\s*CLB Registers\s*\|\s*([\d,]+)/),
   bram36:n(/\|\s*Block RAM Tile\s*\|\s*([\d.]+)/),uram:n(/\|\s*URAM\s*\|\s*([\d,]+)/),dsp:n(/\|\s*DSPs\s*\|\s*([\d,]+)/),
   wns_ns:timingRow[0],whs_ns:timingRow[4],wpws_ns:timingRow[8]}:{status:'NOT_COLLECTED'},
  report_artifacts:['utilization_synth_1.rpt','timing_synth_1.rpt','utilization_impl_1.rpt','timing_impl_1.rpt','cdc_impl_1.rpt','drc.rpt','route_status.rpt','bus_skew.rpt'].filter(f=>fs.existsSync(path.join(build,'reports',f))).map(f=>artifact(path.join(build,'reports',f)))};
}
const data={schema:1,date:new Date().toISOString(),agent:'Codex',baseline:'e4e40a7cea5586a17be2c537470fbbe9db25da97',tool:'Vivado 2025.1',part:'xcku5p-ffvb676-1-i',
 scope:'M4-01 shared L1 path and first 1024-antenna dual-pol one-beam closure; not all M4',collector:artifact(fileURLToPath(import.meta.url)),
 tile:collect('cx-m4-tile-stream-20261106-01'),pipeline_tile:collect('cx-m4-pipeline-tile-20261106-01'),
 beam_unit:collect('cx-m4-beam-l1-20261106-03'),beam_pipeline:collect('cx-m4-pipeline-beam-20261106-04'),beam_soak:collect('cx-m4-pipeline-beam-20261106-05'),products:collect('cx-m4-products-20261106-02'),faults:collect('cx-m4-science-faults-20261106-01'),
 real_cmac_standard:collect('cx-m4-cmac-beam-20261106-02'),real_cmac_serial:collect('cx-m4-cmac-beam-fast-20261106-02','serial_beam_verification'),
 rejected:[collect('cx-m4-pipeline-beam-20261106-01','',false,'Generated TB declaration syntax failed compile'),
  collect('cx-m4-pipeline-beam-20261106-02','',false,'Implicit paused net in TB blocked output; not hardware capacity failure'),
  collect('cx-m4-pipeline-beam-20261106-03','',false,'Diagnostic repeat confirms TB paused=z; retained only as failure evidence'),
  collect('cx-m4-cmac-beam-fast-20261106-01','serial_beam_verification',false,'Generated wrapper used consumer signals before explicit declarations; replacement 02 has default_nettype none')],
 limits:['Stokes and K8 integration independently simulated; not yet connected to real CMAC science shell. Current integrated output is exact wide integer beam voltage',
  'No FFTT/EPIC or expanded L/beam capacity claim','No SDF, board, DDR, JTAG, PCIe, driver or RFSoC development',
  'External host output packet format and science scale/epoch/frequency header still require final contract',
  'M4-01/02 and M4 overall are not declared complete while final acceptance gates remain open']};
fs.writeFileSync(path.join(root,'reports/m4-cx-science-progress.json'),JSON.stringify(data,null,2)+'\n');
console.log(JSON.stringify({tile:data.tile.simulation.status,beam_unit:data.beam_unit.simulation.status,pipeline:data.beam_pipeline.simulation.status,faults:data.faults.simulation.status,serial:data.real_cmac_serial.simulation.status,standard_routed:data.real_cmac_standard.routed}));
