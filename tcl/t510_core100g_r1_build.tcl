# Build Stage R1 MicroPhase T510 (xczu47dr-ffve1156-2-i) 100GbE + ICD v1.2 Generator (AF510001)
set build [file normalize [lindex $argv 0]]
set source [file join $build source]
if {[version -short] ne "2025.1" || ![file exists [file join $build source_snapshot.json]]} {
    error "A frozen Vivado 2025.1 build is required"
}

create_project t510_core100g_r1 [file join $build project] -part xczu47dr-ffve1156-2-i

foreach name {af_refclk_meter af_core100g_udp_rx af_core100g_rx_fifo af_core100g_app_mon af_core100g_arp af_core100g_udp_tx af_core100g_shell af_core100g_udp_bench t510_icd_v12_gen t510_board_core100g_r1} {
    add_files [file join $source rtl $name.sv]
}
add_files -fileset constrs_1 [file join $source constraints t510_core100g_r1.xdc]
set_property top t510_board_core100g_r1 [get_filesets sources_1]

# Real CMAC IP: CMACE4_X0Y0, GT X0Y4~X0Y7 (Bank 128 / QSFP0), 156.25 MHz, AXIS, RS-FEC INCLUDED
create_ip -name cmac_usplus -vendor xilinx.com -library ip -version 3.1 -module_name t510_cmac_rsfec
set_property -dict [list \
    CONFIG.CMAC_CAUI4_MODE 1 \
    CONFIG.USER_INTERFACE AXIS \
    CONFIG.CMAC_CORE_SELECT CMACE4_X0Y0 \
    CONFIG.GT_GROUP_SELECT {X0Y4~X0Y7} \
    CONFIG.GT_REF_CLK_FREQ 156.25 \
    CONFIG.INCLUDE_RS_FEC 1 \
    CONFIG.TX_FLOW_CONTROL 0 \
    CONFIG.RX_FLOW_CONTROL 0 \
] [get_ips t510_cmac_rsfec]
generate_target all [get_ips t510_cmac_rsfec]
create_ip_run [get_ips t510_cmac_rsfec]

# VIO IP in 50 MHz SYS_CLK domain (22 x 32-bit inputs, 1 x 24-bit output init 0x018C00)
create_ip -name vio -vendor xilinx.com -library ip -version 3.0 -module_name t510_core100g_r1_vio
set props [list CONFIG.C_NUM_PROBE_IN 22 CONFIG.C_NUM_PROBE_OUT 1 CONFIG.C_PROBE_OUT0_WIDTH 24 CONFIG.C_PROBE_OUT0_INIT_VAL 0x018C00]
for {set i 0} {$i < 22} {incr i} {
    lappend props CONFIG.C_PROBE_IN${i}_WIDTH 32
}
set_property -dict $props [get_ips t510_core100g_r1_vio]
generate_target all [get_ips t510_core100g_r1_vio]
create_ip_run [get_ips t510_core100g_r1_vio]

launch_runs t510_cmac_rsfec_synth_1 t510_core100g_r1_vio_synth_1 -jobs 8
wait_on_run t510_cmac_rsfec_synth_1
wait_on_run t510_core100g_r1_vio_synth_1

launch_runs synth_1 -jobs 8
wait_on_run synth_1
if {![string match *synth_design*Complete* [get_property STATUS [get_runs synth_1]]]} {
    error "Synthesis did not complete"
}

open_run synth_1
foreach {port pad} {SYS_CLK E10 gt_ref_clk_p M28 gt_ref_clk_n M29 qsfp_0_modsell J12 qsfp_0_resetl J11 qsfp_0_lpmode K12 qsfp_0_modprsl K10 qsfp_0_intl H11} {
    if {[get_property PACKAGE_PIN [get_ports $port]] ne $pad} {
        error "Unexpected pin assignment for $port"
    }
}

set_property strategy Performance_ExplorePostRoutePhysOpt [get_runs impl_1]
launch_runs impl_1 -jobs 8
wait_on_run impl_1
set impl_status [get_property STATUS [get_runs impl_1]]
if {![string match *Complete* $impl_status]} {
    error "Implementation did not complete: $impl_status"
}

open_run impl_1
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
report_route_status -file [file join $build reports route.rpt]
report_drc -file [file join $build reports drc.rpt]
report_io -file [file join $build reports io.rpt]

set severe_drc [get_drc_violations -quiet -filter {SEVERITY==Error || SEVERITY=="Critical Warning"}]
if {[llength $severe_drc] != 0} {
    puts "SEVERE_DRC_LIST:"
    foreach v $severe_drc { puts "  $v" }
    error "Severe DRC violations found: [llength $severe_drc]"
}
foreach type {max min} {
    set slk [get_property SLACK [get_timing_paths -delay_type $type -max_paths 1]]
    if {$slk < 0} {
        error "Timing not met ($type): slack=$slk"
    }
}

set_property BITSTREAM.GENERAL.COMPRESS TRUE [current_design]
set_property BITSTREAM.CONFIG.UNUSEDPIN Pullnone [current_design]
set_property BITSTREAM.CONFIG.USR_ACCESS 0xAF510001 [current_design]
write_debug_probes [file join $build t510_board_core100g_r1.ltx]
write_bitstream [file join $build t510_board_core100g_r1.bit]
puts T510_CORE100G_R1_CANDIDATE_READY
