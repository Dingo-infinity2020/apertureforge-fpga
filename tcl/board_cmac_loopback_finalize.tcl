# Finalize routed DCP from cx-core100g-loopback-20261209-02 with corrected live_tx_reg_reg CDC bound.
# Read-only input DCP; outputs written to fresh external directory. No hardware commands.
lassign $argv input_dcp build
set build [file normalize $build]
if {[version -short] ne "2025.1" || ![file exists [file join $build source_snapshot.json]]} {
    error "A frozen Vivado 2025.1 build is required"
}

open_checkpoint $input_dcp
set_max_delay -datapath_only 5.000 -from [get_cells live_tx_reg_reg[*]] -to [get_cells live_m1_reg[*]]

foreach {cell count} {CMACE4 1 GTYE4_CHANNEL 4 GTYE4_COMMON 1 IBUFDS_GTE4 1} {
    set actual [llength [get_cells -hier -quiet -filter "REF_NAME==$cell"]]
    if {$actual != $count} {
        error "Unexpected $cell count: got $actual, expected $count"
    }
}
if {[llength [get_cells -hier -quiet -filter IS_BLACKBOX]] != 0} {
    error "Design contains black boxes"
}

file mkdir [file join $build reports]
report_utilization -file [file join $build reports utilization.rpt]
report_timing_summary -report_unconstrained -file [file join $build reports timing.rpt]
report_clocks -file [file join $build reports clocks.rpt]
report_cdc -details -file [file join $build reports cdc.rpt]
report_bus_skew -file [file join $build reports bus_skew.rpt]
report_route_status -file [file join $build reports route.rpt]
report_drc -file [file join $build reports drc.rpt]
report_io -file [file join $build reports io.rpt]

set severe_drc [get_drc_violations -quiet -filter {SEVERITY==Error || SEVERITY=="Critical Warning"}]
if {[llength $severe_drc] != 0} {
    error "Severe DRC violations found: [llength $severe_drc]"
}
foreach type {max min} {
    set slk [get_property SLACK [get_timing_paths -delay_type $type -max_paths 1]]
    if {$slk < 0} {
        error "Timing not met ($type): slack=$slk"
    }
}

set_property BITSTREAM.CONFIG.UNUSEDPIN Pullnone [current_design]
set_property BITSTREAM.CONFIG.USR_ACCESS 0xAF000005 [current_design]
write_debug_probes [file join $build af_board_cmac_loopback.ltx]
write_bitstream [file join $build af_board_cmac_loopback.bit]
puts AF_CMAC_LOOPBACK_CANDIDATE_READY
