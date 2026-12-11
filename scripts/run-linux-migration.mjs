// Owned, frozen Linux Vivado jobs. No timeout, process termination, or hardware access.
import fs from 'node:fs';
import path from 'node:path';
import {spawn,execFileSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {createHash} from 'node:crypto';
const [mode,kind,arg]=process.argv.slice(2);
const root=fileURLToPath(new URL('../',import.meta.url));
const allowed=path.resolve(process.env.AF_BUILD_ROOT??path.join(process.env.HOME,'apertureforge/build'));
const build=path.resolve(arg??'');
if(process.platform!=='linux'||!arg||path.dirname(build)!==allowed||!path.basename(build).startsWith('cx-'))throw Error('Owned external Linux cx build required');
const prepare={beam:'prepare-m4-beam-l1.mjs',pipeline:'prepare-m4-pipeline-tile.mjs',stokes:'prepare-m4-pipeline-tile.mjs',metrics:'prepare-m4-pipeline-tile.mjs',output:'prepare-m4-products.mjs',products:'prepare-m4-products.mjs',faults:'prepare-m4-science-faults.mjs',cmac:'prepare-m4-cmac-beam.mjs',cmac_stokes:'prepare-m4-cmac-stokes.mjs',serial:'prepare-m4-cmac-beam.mjs'}[kind];
if(!prepare)throw Error('Kind beam|pipeline|stokes|metrics|output|products|faults|cmac|cmac_stokes|serial required');
const stateFile=path.join(build,'migration_job_status.json');
if(mode==='--start'){
 if(fs.existsSync(build))throw Error('Fresh build required');
 execFileSync(process.execPath,[path.join(root,'scripts',prepare),build,...(['pipeline','stokes','metrics'].includes(kind)?[kind==='pipeline'?'beam':'stokes','128','periodic',...(kind==='metrics'?['metrics']:[])]:kind==='output'?['output']:[])],{cwd:root,stdio:'inherit'});
 if(kind==='serial')execFileSync(process.execPath,[path.join(root,'scripts/prepare-m4-serial-beam.mjs'),build],{cwd:root,stdio:'inherit'});
 const files=['scripts/run-linux-migration.mjs','tcl/linux_migration.tcl'];
 const hashes={};
 for(const f of files){const data=fs.readFileSync(path.join(root,f));const dest=path.join(build,'migration_source',f);fs.mkdirSync(path.dirname(dest),{recursive:true});fs.writeFileSync(dest,data);hashes[f]=createHash('sha256').update(data).digest('hex');}
 fs.writeFileSync(path.join(build,'migration_source_snapshot.json'),JSON.stringify({schema:1,sha256:hashes},null,2)+'\n',{flag:'wx'});
 const child=spawn(process.execPath,[path.join(build,'migration_source/scripts/run-linux-migration.mjs'),'--worker',kind,build],{detached:true,stdio:'ignore'});child.unref();
 console.log(JSON.stringify({build,kind,worker_pid:child.pid}));
}else if(mode==='--worker'){
 if(fs.existsSync(stateFile))throw Error('Job already started');
 let state={kind,worker_pid:process.pid,started_utc:new Date().toISOString(),scope:['cmac','cmac_stokes'].includes(kind)?'CMAC_SCIENCE_SYNTH_ROUTE':kind==='serial'?'CMAC_GT_SERIAL_BEAM':'RTL_SIMULATION'};
 const record=extra=>{state={...state,...extra,observed_utc:new Date().toISOString()};const temp=stateFile+'.tmp';fs.writeFileSync(temp,JSON.stringify(state,null,2)+'\n');fs.renameSync(temp,stateFile);};
 const run=async(command,args,phase)=>{
  const out=fs.openSync(path.join(build,phase+'.stdout.txt'),'wx'),err=fs.openSync(path.join(build,phase+'.stderr.txt'),'wx');
  try{const child=spawn(command,args,{cwd:build,stdio:['ignore',out,err]});record({status:'RUNNING',phase,phase_pid:child.pid});const code=await new Promise((resolve,reject)=>{child.on('error',reject);child.on('exit',resolve);});if(code!==0)throw Error(phase+' exit '+code);}
  finally{fs.closeSync(out);fs.closeSync(err);}
 };
 try{
  await run(process.env.AF_VIVADO_PATH??'/usr/local/bin/vivado-2025.1',['-mode','batch','-source',path.join(build,'migration_source/tcl/linux_migration.tcl'),'-tclargs',build,kind],'vivado');
  const transcript=fs.readFileSync(path.join(build,'vivado.stdout.txt'),'utf8');
  if(!transcript.includes('AF_LINUX_BATCH_COMPLETE kind='+kind))throw Error('Missing batch completion marker');
  if(!['cmac','cmac_stokes'].includes(kind)){
   const job=kind==='serial'?path.join(build,'serial_beam_verification'):build;
   await run(process.execPath,[path.join(job,'source/scripts/run-vivado-sim-job.mjs'),'--worker',job],'simulation_worker');
   const sim=JSON.parse(fs.readFileSync(path.join(job,'job_status.json'),'utf8'));if(sim.status!=='COMPLETE')throw Error('Simulation incomplete');
   record({acceptance:sim.acceptance,metrics:sim.metrics});
  }
  record({status:'COMPLETE',phase:'done',phase_pid:null});
 }catch(error){record({status:'FAILED',phase_pid:null,error:String(error)});process.exitCode=1;}
}else throw Error('Usage --start|--worker kind external-build');
