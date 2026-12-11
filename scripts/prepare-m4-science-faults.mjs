import fs from'node:fs';import path from'node:path';import{execFileSync}from'node:child_process';import{fileURLToPath}from'node:url';
import{encode}from'../models/packet.mjs';import{wrapEthernet,axisBeats}from'../models/ethernet-frame.mjs';
const root=fileURLToPath(new URL('../',import.meta.url)),build=path.resolve(process.argv[2]??'');
if(!process.argv[2]||path.dirname(build).toLowerCase()!==path.resolve(process.env.AF_BUILD_ROOT ?? (process.platform==='win32'?'D:/work/build/apertureforge-fpga':path.join(process.env.HOME,'apertureforge/build'))).toLowerCase()||!path.basename(build).startsWith('cx-')||fs.existsSync(build))throw Error('Fresh cx build required');
const modules=['af_afp1_header_check','af_packet_parser','af_ring_control','af_ring_store','af_receive_core','af_rx_ingress','af_receive_pipeline','af_science_reader','af_science_tile_stream','af_beam_l1','af_science_result_fifo','af_l1_science_consumer'];
const files=[...modules.map(n=>'rtl/'+n+'.sv'),'sim/tb_af_m4_science_faults.sv','scripts/prepare-m4-science-faults.mjs','scripts/run-vivado-sim-job.mjs','tcl/m4_science_faults.tcl','models/packet.mjs','models/ethernet-frame.mjs'];
fs.mkdirSync(build);for(const f of files){const d=path.join(build,'source',f);fs.mkdirSync(path.dirname(d),{recursive:true});fs.copyFileSync(path.join(root,f),d);}
const vec=path.join(build,'vectors');fs.mkdirSync(vec);fs.mkdirSync(path.join(build,'reports'));
const net={destination_mac:'020000000001',source_mac:'020000000002',destination_ip:'0a000001',source_ip:'0a000002',source_port:7148,destination_port:7148,mtu:9000};
const weights=Array.from({length:2048},(_,i)=>[((i*811+93)%65536)-32768,((i*491+777)%65536)-32768]);
const hex=(v,n)=>BigInt.asUintN(n,BigInt(v)).toString(16).padStart(Math.ceil(n/4),'0'),wire=[],bodies=[];
for(let phase=0;phase<2;phase++){
 const samples=[];
 for(let s=0;s<256;s++){
  const b=Buffer.alloc(128);let i=0;for(let t=0;t<8;t++)for(let l=0;l<8;l++){b.writeInt8((phase*19+t+s+l*7)%256-128,i++);b.writeInt8(127-(phase*13+t*3+s*7+l)%256,i++);}samples.push(b);
 }
 bodies.push(samples);
 const order=Array.from({length:256},(_,i)=>(i*73)%256).filter(s=>phase===0||s!==17);if(phase===1)order.push(20);
 for(const s of order){
  const frame=wrapEthernet(encode({epoch:7+phase,config:11+phase,source:s,destination:127,first_frequency:2540,frequencies:1,spectra:8,inputs:8,first_spectrum:0n,first_adc_sample:9007199254740993n,sequence:0n},samples[s]),net);
  for(const beat of axisBeats(frame,512))wire.push(hex(BigInt('0x'+Buffer.from(beat.data_hex,'hex').reverse().toString('hex'))|(BigInt('0x'+beat.keep_hex)<<512n)|(BigInt(beat.last)<<576n)|(phase===1&&s===23&&beat.last?1n<<577n:0n),578));
 }
}
const gold=[];for(let phase=1;phase<3;phase++)for(let t=0;t<8;t++){
 const sum=[0n,0n,0n,0n];if(phase===1)for(let s=0;s<256;s++)if(s!==17&&s!==23)for(let l=0;l<8;l++){
  const b=bodies[1][s],a=BigInt(b.readInt8(t*16+l*2)),c=BigInt(b.readInt8(t*16+l*2+1)),[r,i]=weights[s*8+l].map(BigInt),p=l%2;sum[2*p]+=a*r-c*i;sum[2*p+1]+=a*i+c*r;
 }gold.push(sum.map(v=>hex(v,36)).join(''));
}
fs.writeFileSync(path.join(vec,'load.mem'),wire.join('\n')+'\n');fs.writeFileSync(path.join(vec,'gold.mem'),gold.join('\n')+'\n');fs.writeFileSync(path.join(vec,'weights.mem'),weights.map(([r,i])=>hex(i,16)+hex(r,16)).join('\n')+'\n');
fs.writeFileSync(path.join(vec,'m4_faults_config.svh'),['LOAD','GOLD','WEIGHTS'].map(n=>'`define M4_FAULTS_'+n+' "'+path.join(vec,n.toLowerCase()+'.mem').replaceAll('\\','/')+'"').join('\n')+'\n`define M4_FAULTS_PASS "'+build.replaceAll('\\','/')+'/vectors/science_faults_pass.txt"\n');
execFileSync(process.execPath,[path.join(root,'scripts/phase2-snapshot.mjs'),build,...files],{cwd:root,stdio:'inherit'});
