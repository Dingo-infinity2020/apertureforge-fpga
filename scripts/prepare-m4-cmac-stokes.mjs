import fs from'node:fs';import path from'node:path';import{execFileSync}from'node:child_process';import{fileURLToPath}from'node:url';
const root=fileURLToPath(new URL('../',import.meta.url)),build=path.resolve(process.argv[2]??'');
if(!process.argv[2]||path.dirname(build).toLowerCase()!==path.resolve(process.env.AF_BUILD_ROOT ?? (process.platform==='win32'?'D:/work/build/apertureforge-fpga':path.join(process.env.HOME,'apertureforge/build'))).toLowerCase()||!path.basename(build).startsWith('cx-')||fs.existsSync(build))throw Error('Fresh cx build required');
const files=[...['af_afp1_header_check','af_packet_parser','af_ring_control','af_ring_store','af_receive_core','af_rx_ingress','af_receive_pipeline','af_science_reader','af_science_tile_stream','af_beam_l1','af_science_result_fifo','af_l1_science_consumer','af_cmac_rx','af_pol_products','af_stokes_integrator','af_stokes_output','af_cmac_stokes_l1_shell'].map(n=>'rtl/'+n+'.sv'),
 'constraints/af_cmac_shell_ooc.xdc','tcl/m4_cmac_stokes.tcl','scripts/prepare-m4-cmac-stokes.mjs','scripts/generate-m4-cmac-stokes-shell.mjs'];
fs.mkdirSync(build);for(const f of files){const d=path.join(build,'source',f);fs.mkdirSync(path.dirname(d),{recursive:true});fs.copyFileSync(path.join(root,f),d);}
fs.mkdirSync(path.join(build,'reports'));
execFileSync(process.execPath,[path.join(root,'scripts/phase2-snapshot.mjs'),build,...files],{cwd:root,stdio:'inherit'});
