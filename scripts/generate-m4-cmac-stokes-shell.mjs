// Deterministic extension of the accepted voltage shell; never changes that shell.
import fs from'node:fs';import{fileURLToPath}from'node:url';import path from'node:path';
const root=fileURLToPath(new URL('../',import.meta.url));
let s=fs.readFileSync(path.join(root,'rtl/af_cmac_beam_l1_shell.sv'),'utf8').replaceAll('\r\n','\n');
const change=(a,b)=>{if(!s.includes(a))throw Error('Voltage shell drift '+a);s=s.replace(a,b);};
change('module af_cmac_beam_l1_shell','module af_cmac_stokes_l1_shell');
change('output wire [347:0] science_data','output wire [591:0] science_data');
change(');\n',');\n wire voltage_valid,voltage_ready,beam_fault,stokes_fault;wire[347:0] voltage_data;\n');
change('.m_valid(science_valid),.m_ready(science_ready),.m_data(science_data),.fault(science_fault)',
 '.m_valid(voltage_valid),.m_ready(voltage_ready),.m_data(voltage_data),.fault(beam_fault)');
change('endmodule',` af_stokes_output stokes(.clk(clk),.rst_n(rst_n),.flush(cfg_valid),.s_valid(voltage_valid),.s_ready(voltage_ready),.s_data(voltage_data),
 .m_valid(science_valid),.m_ready(science_ready),.m_data(science_data),.fault(stokes_fault),.occupancy());
 assign science_fault=beam_fault||stokes_fault;
endmodule`);
fs.writeFileSync(path.join(root,'rtl/af_cmac_stokes_l1_shell.sv'),s);
let tcl=fs.readFileSync(path.join(root,'tcl/m4_cmac_beam.tcl'),'utf8');
tcl=tcl.replace('af_cmac_beam_l1_shell}', 'af_pol_products af_stokes_integrator af_stokes_output af_cmac_stokes_l1_shell}').replace('set_property top af_cmac_beam_l1_shell','set_property top af_cmac_stokes_l1_shell');
fs.writeFileSync(path.join(root,'tcl/m4_cmac_stokes.tcl'),tcl);
