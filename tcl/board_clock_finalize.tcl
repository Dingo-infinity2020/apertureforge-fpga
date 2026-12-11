# Configuration-only finalization of our own routed clock observer. No hardware access.
set build [file normalize [lindex $argv 0]]
set checkpoint [file normalize [lindex $argv 1]]
if {[catch {
 open_checkpoint $checkpoint
 if {[get_property TOP [current_design]] ne "af_board_clock_smoke" || [llength [get_ports]]!=1} {error "Unexpected design"}
 if {[get_property PACKAGE_PIN [get_ports SYS_CLK]] ne "AB21" || [get_property IOSTANDARD [get_ports SYS_CLK]] ne "LVCMOS18"} {error "Unexpected pin"}
 set_property BITSTREAM.CONFIG.UNUSEDPIN Pullnone [current_design]
 set_property BITSTREAM.CONFIG.USR_ACCESS 0xAF000001 [current_design]
 report_property -all -file [file join $build reports design_properties.txt] [current_design]
 report_utilization -file [file join $build reports utilization.rpt]
 report_timing_summary -report_unconstrained -file [file join $build reports timing.rpt]
 report_route_status -file [file join $build reports route.rpt]
 report_drc -file [file join $build reports drc.rpt]
 if {[llength [get_drc_violations -quiet -filter {SEVERITY==Error || SEVERITY=="Critical Warning"}]]} {error "Severe DRC"}
 if {[llength [get_cells -hier -quiet -filter IS_BLACKBOX]]} {error "Blackboxes"}
 if {[get_property SLACK [get_timing_paths -delay_type max -max_paths 1]]<0 || [get_property SLACK [get_timing_paths -delay_type min -max_paths 1]]<0} {error "Timing not met"}
 write_debug_probes [file join $build af_board_clock.ltx]
 write_bitstream [file join $build af_board_clock.bit]
 puts AF_BOARD_CLOCK_FINAL_READY_NOT_PROGRAMMED
} message options]} {
 puts stderr "AF_BOARD_CLOCK_FINAL_FAILED $message"
 puts stderr [dict get $options -errorinfo]
 exit 1
}
exit 0
