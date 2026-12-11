import fs from'node:fs';import path from'node:path';import{execFileSync}from'node:child_process';import{fileURLToPath}from'node:url';
const root=fileURLToPath(new URL('../',import.meta.url)),build=path.resolve(process.argv[2]??'');
if(!process.argv[2]||path.dirname(build).toLowerCase()!==path.resolve(process.env.AF_BUILD_ROOT ?? (process.platform==='win32'?'D:/work/build/apertureforge-fpga':path.join(process.env.HOME,'apertureforge/build'))).toLowerCase()||!path.basename(build).startsWith('cx-')||fs.existsSync(build))throw Error('Fresh cx build required');
const files=['rtl/af_beam_l1.sv','sim/tb_af_beam_l1.sv','tcl/m4_beam_l1.tcl','scripts/prepare-m4-beam-l1.mjs','scripts/run-vivado-sim-job.mjs'];
fs.mkdirSync(build);for(const f of files){const d=path.join(build,'source',f);fs.mkdirSync(path.dirname(d),{recursive:true});fs.copyFileSync(path.join(root,f),d);}
const vec=path.join(build,'vectors');fs.mkdirSync(vec);fs.mkdirSync(path.join(build,'reports'));
const hex=(v,bits)=>BigInt.asUintN(bits,BigInt(v)).toString(16).padStart(bits/4,'0');
const weight=(phase,i)=>phase===0?[-32768,-32768]:[((i*811+93)%65536)-32768,((i*491+777)%65536)-32768];
const value=(phase,block,t,source,local)=>phase===0?[-128,-128]:[((block*13+t*7+source*3+local*17)%256)-128,127-(block*5+t+source*7+local*11)%256];
const masks=(phase,block,s)=>phase===0||block===0?s%3!==1:false;
// Three independently scheduled blocks: extreme range, variable weights, all missing.
const data=[],gold=[],weights=[];
for(let phase=0;phase<2;phase++)for(let i=0;i<2048;i++){const[r,j]=weight(phase,i);weights.push(hex(j,16)+hex(r,16));}
for(let phase=0;phase<2;phase++)for(let block=0;block<(phase?2:1);block++)for(let t=0;t<8;t++){
 const acc=[0n,0n,0n,0n];
 for(let s=0;s<256;s++){
  let bits=0n;
  for(let local=0;local<8;local++){
   const[zr,zi]=value(phase,block,t,s,local),[wr,wi]=weight(phase,s*8+local);
   const valid=phase===0?true:masks(phase,block,s);
   const p=local%2;
   if(valid){acc[2*p]+=BigInt(zr)*BigInt(wr)-BigInt(zi)*BigInt(wi);acc[2*p+1]+=BigInt(zr)*BigInt(wi)+BigInt(zi)*BigInt(wr);}
   bits|=BigInt.asUintN(8,BigInt(zr))<<BigInt(local*16);bits|=BigInt.asUintN(8,BigInt(zi))<<BigInt(local*16+8);
  }
  data.push(hex(bits,128));
 }
 for(const a of acc)if(a<-(1n<<35n)||a>=(1n<<35n))throw Error('36-bit oracle overflow');
 gold.push([...acc].reverse().map(a=>hex(a,36)).join(''));
}
for(const[n,a]of[['data',data],['weights',weights],['gold',gold]])fs.writeFileSync(path.join(vec,n+'.mem'),a.join('\n')+'\n');
fs.writeFileSync(path.join(vec,'m4_beam_config.svh'),['DATA','WEIGHTS','GOLD'].map(n=>'`define M4_BEAM_'+n+' "'+path.join(vec,n.toLowerCase()+'.mem').replaceAll('\\','/')+'"').join('\n')+'\n`define M4_BEAM_PASS "'+build.replaceAll('\\','/')+'/vectors/beam_pass.txt"\n');
execFileSync(process.execPath,[path.join(root,'scripts/phase2-snapshot.mjs'),build,...files],{cwd:root,stdio:'inherit'});
