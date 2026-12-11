import fs from 'node:fs';import path from 'node:path';import{execFileSync}from'node:child_process';
import{fileURLToPath}from'node:url';
const root=fileURLToPath(new URL('../',import.meta.url)),arg=process.argv[2],build=path.resolve(arg??'');
if(!arg||path.dirname(build).toLowerCase()!==path.resolve(process.env.AF_BUILD_ROOT ?? (process.platform==='win32'?'D:/work/build/apertureforge-fpga':path.join(process.env.HOME,'apertureforge/build'))).toLowerCase()||!path.basename(build).startsWith('cx-')||fs.existsSync(build))throw Error('Fresh external cx build required');
const files=['rtl/af_science_tile_stream.sv','sim/tb_af_science_tile_stream.sv','tcl/m4_tile_stream.tcl','scripts/prepare-m4-tile-stream.mjs','scripts/run-vivado-sim-job.mjs'];
fs.mkdirSync(build);for(const f of files){const dst=path.join(build,'source',f);fs.mkdirSync(path.dirname(dst),{recursive:true});fs.copyFileSync(path.join(root,f),dst);}
fs.mkdirSync(path.join(build,'vectors'));fs.mkdirSync(path.join(build,'reports'));
fs.writeFileSync(path.join(build,'vectors/m4_tile_stream_config.svh'),'`define M4_TILE_STREAM_PASS "'+build.replaceAll('\\','/')+'/vectors/tile_stream_pass.txt"\n');
execFileSync(process.execPath,[path.join(root,'scripts/phase2-snapshot.mjs'),build,...files],{cwd:root,stdio:'inherit'});
console.log(build);
