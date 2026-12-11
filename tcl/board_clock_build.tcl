# Builds a reviewable SRAM candidate only; never opens Hardware Manager.
set build [file normalize [lindex $argv 0]]
set root [file normalize [file join [file dirname [info script]] ..]]
if {[catch {
 if {[version -short] ne "2025.1"} {error "Use Vivado 2025.1"}
 create_project af_board_clock [file join $build project] -part xcku5p-ffvb676-1-i
 add_files [file join $root rtl af_board_clock_smoke.sv]
 add_files -fileset constrs_1 [file join $root constraints af_board_clock_smoke.xdc]
 set_property top af_board_clock_smoke [get_filesets sources_1]
 create_ip -name vio -vendor xilinx.com -library ip -version 3.0 -module_name af_clock_vio
 set_property -dict [list CONFIG.C_NUM_PROBE_IN 2 CONFIG.C_NUM_PROBE_OUT 0 CONFIG.C_PROBE_IN0_WIDTH 32 CONFIG.C_PROBE_IN1_WIDTH 32] [get_ips af_clock_vio]
 generate_target all [get_ips af_clock_vio]
 create_ip_run [get_ips af_clock_vio]
 launch_runs af_clock_vio_synth_1 -jobs 2
 wait_on_run af_clock_vio_synth_1
 if {[get_property PROGRESS [get_runs af_clock_vio_synth_1]] ne "100%"} {error "VIO synthesis incomplete"}
 launch_runs synth_1 -jobs 2
 wait_on_run synth_1
 if {[get_property PROGRESS [get_runs synth_1]] ne "100%"} {error "Synthesis incomplete"}
 launch_runs impl_1 -to_step route_design -jobs 4
 wait_on_run impl_1
 if {[get_property PROGRESS [get_runs impl_1]] ne "100%"} {error "Implementation incomplete"}
 open_run impl_1
 if {[llength [get_cells -hier -quiet -filter IS_BLACKBOX]]} {error "Blackboxes found"}
 if {[llength [get_ports]]!=1 || [get_property PACKAGE_PIN [get_ports SYS_CLK]] ne "AB21"} {error "Unexpected package interface"}
 report_utilization -file [file join $build reports utilization.rpt]
 report_timing_summary -report_unconstrained -file [file join $build reports timing.rpt]
 report_route_status -file [file join $build reports route.rpt]
 report_drc -file [file join $build reports drc.rpt]
 set severe [get_drc_violations -quiet -filter {SEVERITY==Error || SEVERITY=="Critical Warning"}]
 if {[llength $severe]} {error "Severe DRC"}
 if {[get_property SLACK [get_timing_paths -delay_type max -max_paths 1]]<0 || [get_property SLACK [get_timing_paths -delay_type min -max_paths 1]]<0} {error "Timing not met"}
 set_property BITSTREAM.CONFIG.USR_ACCESS 0xAF000001 [current_design]
 write_debug_probes [file join $build af_board_clock.ltx]
 write_bitstream [file join $build af_board_clock.bit]
 puts AF_BOARD_CLOCK_CANDIDATE_READY_NOT_PROGRAMMED
} message options]} {
 puts stderr "AF_BOARD_CLOCK_BUILD_FAILED $message"
 puts stderr [dict get $options -errorinfo]
 exit 1
}
exit 0
