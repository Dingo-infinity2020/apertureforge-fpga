import fs from'node:fs';import path from'node:path';import{execFileSync}from'node:child_process';import{fileURLToPath}from'node:url';
const root=fileURLToPath(new URL('../',import.meta.url)),build=path.resolve(process.argv[2]??'');
const mode=process.argv[3]??'core';if(!['core','output'].includes(mode))throw Error('Mode core|output required');
if(!process.argv[2]||path.dirname(build).toLowerCase()!==path.resolve(process.env.AF_BUILD_ROOT ?? (process.platform==='win32'?'D:/work/build/apertureforge-fpga':path.join(process.env.HOME,'apertureforge/build'))).toLowerCase()||!path.basename(build).startsWith('cx-')||fs.existsSync(build))throw Error('Fresh cx build required');
const files=['rtl/af_pol_products.sv','rtl/af_stokes_integrator.sv','sim/tb_af_m4_products.sv','scripts/prepare-m4-products.mjs','scripts/run-vivado-sim-job.mjs','tcl/m4_products.tcl'];
if(mode==='output')files.push('rtl/af_stokes_output.sv','rtl/af_science_result_fifo.sv','sim/tb_af_stokes_output.sv');
fs.mkdirSync(build);for(const f of files){const d=path.join(build,'source',f);fs.mkdirSync(path.dirname(d),{recursive:true});fs.copyFileSync(path.join(root,f),d);}
const vec=path.join(build,'vectors');fs.mkdirSync(vec);fs.mkdirSync(path.join(build,'reports'));
const hex=(v,n)=>BigInt.asUintN(n,BigInt(v)).toString(16).padStart(n/4,'0'),input=[],products=[],sums=[];
for(let block=0;block<3;block++){
 const sum=[0n,0n,0n,0n];
 for(let t=0;t<8;t++){
  const z=block===0?[-(1n<<35n),-(1n<<35n),-(1n<<35n),-(1n<<35n)]:block===1?[BigInt(389+t*29),BigInt(-777+t*13),BigInt(-417+t*17),BigInt(511-t*23)]:[0n,0n,0n,0n];
  const[a,b,c,d]=z,xx=a*a+b*b,yy=c*c+d*d,p=[xx+yy,xx-yy,2n*(a*c+b*d),2n*(a*d-b*c)];
  input.push(z.map(v=>hex(v,36)).join(''));products.push(p.map(v=>hex(v,76)).join('')); // 2 pad bits per value simplify packed ROM.
  for(let k=0;k<4;k++)sum[k]+=p[k];
 }sums.push(sum.map(v=>hex(v,84)).join(''));
}
for(const[n,v]of[['input',input],['products',products],['sum',sums]])fs.writeFileSync(path.join(vec,n+'.mem'),v.join('\n')+'\n');
fs.writeFileSync(path.join(vec,'m4_products_config.svh'),['INPUT','PRODUCTS','SUM'].map(n=>'`define M4_PRODUCTS_'+n+' "'+path.join(vec,n.toLowerCase()+'.mem').replaceAll('\\','/')+'"').join('\n')+'\n`define M4_PRODUCTS_PASS "'+build.replaceAll('\\','/')+'/vectors/products_pass.txt"\n');
execFileSync(process.execPath,[path.join(root,'scripts/phase2-snapshot.mjs'),build,...files],{cwd:root,stdio:'inherit'});
