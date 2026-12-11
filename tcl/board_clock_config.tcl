# Build the volatile configuration candidate in a fresh external directory. No hardware commands.
set build [file normalize [lindex $argv 0]]
set source [file join $build source]
if {[version -short] ne "2025.1" || ![file exists [file join $build source_snapshot.json]]} {
    error "A frozen Vivado 2025.1 build is required"
}
create_project af_clock_config [file join $build project] -part xcku5p-ffvb676-1-i
foreach name {af_refclk_meter af_refclk_observer i2c_register_readonly af_board_clock_config} {
    add_files [file join $source rtl $name.sv]
}
foreach name {af_board_refclks af_board_clock_diagnostic} {
    add_files -fileset constrs_1 [file join $source constraints $name.xdc]
}
set_property top af_board_clock_config [get_filesets sources_1]
create_ip -name vio -vendor xilinx.com -library ip -version 3.0 -module_name af_clock_config_vio
set props {CONFIG.C_NUM_PROBE_IN 7 CONFIG.C_NUM_PROBE_OUT 1 CONFIG.C_PROBE_IN6_WIDTH 64 CONFIG.C_PROBE_OUT0_WIDTH 18 CONFIG.C_PROBE_OUT0_INIT_VAL 0x0}
for {set i 0} {$i < 6} {incr i} {lappend props CONFIG.C_PROBE_IN${i}_WIDTH 32}
set_property -dict $props [get_ips af_clock_config_vio]
generate_target all [get_ips af_clock_config_vio]
create_ip_run [get_ips af_clock_config_vio]
launch_runs af_clock_config_vio_synth_1 -jobs 2
wait_on_run af_clock_config_vio_synth_1
launch_runs synth_1 -jobs 4
wait_on_run synth_1
open_run synth_1
foreach {port pad} {CLK_SEL D13 SI5338_SCL F14 SI5338_SDA F13} {
    if {[get_property PACKAGE_PIN [get_ports $port]] ne $pad} {error "Unexpected assignment for $port"}
}
foreach name {scl_meta sda_meta} {
    if {[llength [get_pins -quiet reader/${name}_reg/D]] != 1} {error "Missing sync endpoint $name"}
}
for {set i 0} {$i < 3} {incr i} {
    foreach suffix {input half mon} {
        if {[llength [get_clocks -quiet ref${i}_$suffix]] != 1} {error "Missing reference clock ref${i}_$suffix"}
    }
}
launch_runs impl_1 -to_step route_design -jobs 4
wait_on_run impl_1
if {![string match *route_design*Complete* [get_property STATUS [get_runs impl_1]]]} {error "Route did not complete"}
open_run impl_1
foreach {cell count} {IOBUF 2 IBUFDS_GTE4 3 BUFG_GT 3 GTYE4_CHANNEL 0 GTYE4_COMMON 0} {
    if {[llength [get_cells -hier -quiet -filter "REF_NAME==$cell"]] != $count} {error "Unexpected $cell count"}
}
if {[llength [get_ports]] != 10 || [llength [get_cells -hier -quiet -filter IS_BLACKBOX]]} {error "Port count or black boxes"}
foreach name {scl_buffer sda_buffer} {
    set drivers [get_cells -quiet -of_objects [get_pins -of_objects [get_nets -of_objects [get_pins $name/I]] -filter {DIRECTION == OUT}]]
    if {[llength $drivers] != 1 || [get_property REF_NAME $drivers] ne "GND"} {error "$name can drive high"}
}
file mkdir [file join $build reports]
report_utilization -file [file join $build reports utilization.rpt]
report_timing_summary -report_unconstrained -file [file join $build reports timing.rpt]
report_cdc -details -file [file join $build reports cdc.rpt]
report_bus_skew -file [file join $build reports bus_skew.rpt]
report_route_status -file [file join $build reports route.rpt]
report_drc -file [file join $build reports drc.rpt]
if {[llength [get_drc_violations -quiet -filter {SEVERITY==Error || SEVERITY=="Critical Warning"}]]} {error "Severe DRC"}
foreach type {max min} {
    if {[get_property SLACK [get_timing_paths -delay_type $type -max_paths 1]] < 0} {error "Timing not met: $type"}
}
set_property BITSTREAM.CONFIG.UNUSEDPIN Pullnone [current_design]
set_property BITSTREAM.CONFIG.USR_ACCESS 0xAF000004 [current_design]
write_debug_probes [file join $build af_board_clock_config.ltx]
write_bitstream [file join $build af_board_clock_config.bit]
puts AF_CLOCK_CONFIG_CANDIDATE_READY
