set build [file normalize [lindex $argv 0]]
set kind [lindex $argv 1]
set root [file normalize [file join [file dirname [info script]] ..]]
if {[catch {
 if {[version -short] ne "2025.1"} {error "Vivado 2025.1 required"}
 create_project af_refclks [file join $build project] -part xcku5p-ffvb676-1-i
 foreach name {af_refclk_meter af_refclk_observer} {add_files [file join $root rtl $name.sv]}
 if {$kind eq "sim"} {
  set_property top af_refclk_observer [get_filesets sources_1]
  add_files -fileset sim_1 [file join $root sim tb_af_refclk_observer.sv]
  set_property top tb_af_refclk_observer [get_filesets sim_1]
  set_property include_dirs [list [file join $build vectors]] [get_filesets sim_1]
  set_property xsim.elaborate.debug_level off [get_filesets sim_1]
  set_property xsim.simulate.runtime all [get_filesets sim_1]
  set_property xsim.simulate.log_all_signals false [get_filesets sim_1]
  launch_simulation -scripts_only
  set scripts [file join $build project af_refclks.sim sim_1 behav xsim]
  set f [open [file join $build job_spec.json] w]
  set bin [string map {\\ /} [file join $::env(XILINX_VIVADO) bin]]
  set license "";if {[info exists ::env(XILINXD_LICENSE_FILE)]} {set license [string map {\\ /} $::env(XILINXD_LICENSE_FILE)]}
  puts $f "{\"script_dir\":\"$scripts\",\"marker\":\"$build/vectors/refclk_pass.txt\",\"vivado_bin\":\"$bin\",\"license_file\":\"$license\",\"scope\":\"VENDOR_REFCLK_DIVIDER_CDC\",\"expected\":{\"windows\":10,\"divider\":16,\"absent\":1,\"stopped\":1,\"restarted\":1}}"
  close $f
  puts AF_REFCLK_SIM_SCRIPTS_READY
 } elseif {$kind eq "build"} {
  add_files [file join $root rtl af_board_refclks.sv]
  add_files -fileset constrs_1 [file join $root constraints af_board_refclks.xdc]
  set_property top af_board_refclks [get_filesets sources_1]
  create_ip -name vio -vendor xilinx.com -library ip -version 3.0 -module_name af_ref_vio
  set props [list CONFIG.C_NUM_PROBE_IN 6 CONFIG.C_NUM_PROBE_OUT 0]
  for {set n 0} {$n<6} {incr n} {lappend props CONFIG.C_PROBE_IN${n}_WIDTH 32}
  set_property -dict $props [get_ips af_ref_vio]
  generate_target all [get_ips af_ref_vio]
  create_ip_run [get_ips af_ref_vio]
  launch_runs af_ref_vio_synth_1 -jobs 2
  wait_on_run af_ref_vio_synth_1
  launch_runs synth_1 -jobs 2
  wait_on_run synth_1
  if {[get_property PROGRESS [get_runs synth_1]] ne "100%" || [string match *ERROR* [get_property STATUS [get_runs synth_1]]]} {error "Synthesis failed"}
  open_run synth_1
  set positives {K7 P7 V7};set negatives {K6 P6 V6}
  for {set n 0} {$n<3} {incr n} {
   if {[get_property PACKAGE_PIN [get_ports [format {ref_p[%d]} $n]]] ne [lindex $positives $n] || [get_property PACKAGE_PIN [get_ports [format {ref_n[%d]} $n]]] ne [lindex $negatives $n]} {error "Pin constraints did not load"}
   foreach suffix {input half mon} {if {[llength [get_clocks -quiet ref${n}_$suffix]]!=1} {error "Reference clocks did not load"}}
   set src [get_cells -hier -regexp [format {.*channels\[%d\]\.meter/gray_reg\[[0-9]+\]} $n]]
   set dst [get_cells -hier -regexp [format {.*channels\[%d\]\.meter/sync1_reg\[[0-9]+\]} $n]]
   if {[llength $src]!=32 || [llength $dst]!=32} {error "Gray crossing endpoints missing"}
  }
  puts AF_REFCLK_CONSTRAINTS_VERIFIED
  launch_runs impl_1 -to_step route_design -jobs 4
  wait_on_run impl_1
  if {[get_property PROGRESS [get_runs impl_1]] ne "100%" || [string match *ERROR* [get_property STATUS [get_runs impl_1]]]} {error "Implementation failed"}
  open_run impl_1
  if {[llength [get_cells -hier -quiet -filter IS_BLACKBOX]]} {error "Blackboxes"}
  foreach {ref required} {IBUFDS_GTE4 3 BUFG_GT 3 GTYE4_CHANNEL 0 GTYE4_COMMON 0} {
   if {[llength [get_cells -hier -quiet -filter "REF_NAME==$ref"]]!=$required} {error "Unexpected $ref count"}
  }
  if {[llength [get_ports]]!=7} {error "Unexpected external interface"}
  report_utilization -file [file join $build reports utilization.rpt]
  report_timing_summary -report_unconstrained -file [file join $build reports timing.rpt]
  report_clocks -file [file join $build reports clocks.rpt]
  report_cdc -details -file [file join $build reports cdc.rpt]
  report_bus_skew -file [file join $build reports bus_skew.rpt]
  report_route_status -file [file join $build reports route.rpt]
  report_drc -file [file join $build reports drc.rpt]
  if {[llength [get_drc_violations -quiet -filter {SEVERITY==Error || SEVERITY=="Critical Warning"}]]} {error "Severe DRC"}
  if {[get_property SLACK [get_timing_paths -delay_type max -max_paths 1]]<0 || [get_property SLACK [get_timing_paths -delay_type min -max_paths 1]]<0} {error "Timing not met"}
  set_property BITSTREAM.CONFIG.UNUSEDPIN Pullnone [current_design]
  set_property BITSTREAM.CONFIG.USR_ACCESS 0xAF000002 [current_design]
  report_property -all -file [file join $build reports design_properties.txt] [current_design]
  write_debug_probes [file join $build af_board_refclks.ltx]
  write_bitstream [file join $build af_board_refclks.bit]
  puts AF_REFCLK_CANDIDATE_READY_NOT_PROGRAMMED
 } else {error "Kind sim|build required"}
} message options]} {
 puts stderr "AF_REFCLK_FAILED $message"
 puts stderr [dict get $options -errorinfo]
 exit 1
}
exit 0
