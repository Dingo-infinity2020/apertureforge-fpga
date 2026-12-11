import fs from'node:fs';import path from'node:path';import{execFileSync}from'node:child_process';import{fileURLToPath}from'node:url';
const root=fileURLToPath(new URL('../',import.meta.url)),kind=process.argv[2],build=path.resolve(process.argv[3]??'');
const allowed=path.resolve(process.env.AF_BUILD_ROOT??(process.platform==='win32'?'D:/work/build/apertureforge-fpga':path.join(process.env.HOME,'apertureforge/build')));
if(!['sim','build'].includes(kind)||path.dirname(build)!==allowed||!path.basename(build).startsWith('cx-')||fs.existsSync(build))throw Error('Fresh external cx build and kind sim|build required');
const files=['rtl/af_refclk_meter.sv','rtl/af_refclk_observer.sv','rtl/af_board_refclks.sv','sim/tb_af_refclk_observer.sv','constraints/af_board_refclks.xdc','tcl/board_refclks.tcl','scripts/prepare-board-refclks.mjs','scripts/run-vivado-sim-job.mjs'];
fs.mkdirSync(build);for(const f of files){const d=path.join(build,'source',f);fs.mkdirSync(path.dirname(d),{recursive:true});fs.copyFileSync(path.join(root,f),d);}
fs.mkdirSync(path.join(build,'reports'));fs.mkdirSync(path.join(build,'vectors'));
fs.writeFileSync(path.join(build,'vectors/board_refclk_config.svh'),'`define BOARD_REFCLK_PASS "'+build.replaceAll('\\','/')+'/vectors/refclk_pass.txt"\n');
fs.writeFileSync(path.join(build,'configuration.json'),JSON.stringify({kind,identity:'AF000002',prescale:16,window_cycles:10000000,nominal_sys_hz:100000000,input_constraint_max_hz:500000000,write_clock_chip:false,external_outputs:0},null,2)+'\n');
execFileSync(process.execPath,[path.join(root,'scripts/phase2-snapshot.mjs'),build,...files],{cwd:root,stdio:'inherit'});
