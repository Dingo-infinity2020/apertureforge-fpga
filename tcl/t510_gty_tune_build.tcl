# Build Minimal T510 100GbE GTY TX/RX Equalization Tuning Bitstream (AF516701)
set build [file normalize [lindex $argv 0]]
set source [file join $build source]
if {[version -short] ne "2025.1" || ![file exists [file join $build source_snapshot.json]]} {
    error "A frozen Vivado 2025.1 build is required"
}

create_project t510_gty_tune [file join $build project] -part xczu47dr-ffve1156-2-i
add_files [file join $source rtl t510_gty_tune_top.sv]
add_files -fileset constrs_1 [file join $source constraints t510_gty_tune.xdc]
set_property top t510_gty_tune_top [get_filesets sources_1]

create_ip -name cmac_usplus -vendor xilinx.com -library ip -version 3.1 -module_name t510_cmac_gt_tune
set_property -dict [list \
    CONFIG.CMAC_CAUI4_MODE 1 \
    CONFIG.USER_INTERFACE AXIS \
    CONFIG.CMAC_CORE_SELECT CMACE4_X0Y0 \
    CONFIG.GT_GROUP_SELECT {X0Y4~X0Y7} \
    CONFIG.GT_REF_CLK_FREQ 156.25 \
    CONFIG.INCLUDE_RS_FEC 1 \
    CONFIG.TX_FLOW_CONTROL 0 \
    CONFIG.RX_FLOW_CONTROL 0 \
    CONFIG.ADD_GT_CNRL_STS_PORTS 1 \
] [get_ips t510_cmac_gt_tune]
generate_target all [get_ips t510_cmac_gt_tune]
create_ip_run [get_ips t510_cmac_gt_tune]

create_ip -name vio -vendor xilinx.com -library ip -version 3.0 -module_name t510_gty_tune_vio
set_property -dict [list \
    CONFIG.C_NUM_PROBE_IN 4 \
    CONFIG.C_NUM_PROBE_OUT 4 \
    CONFIG.C_PROBE_IN0_WIDTH 32 \
    CONFIG.C_PROBE_IN1_WIDTH 32 \
    CONFIG.C_PROBE_IN2_WIDTH 32 \
    CONFIG.C_PROBE_IN3_WIDTH 32 \
    CONFIG.C_PROBE_OUT0_WIDTH 20 \
    CONFIG.C_PROBE_OUT0_INIT_VAL 0xC6318 \
    CONFIG.C_PROBE_OUT1_WIDTH 20 \
    CONFIG.C_PROBE_OUT1_INIT_VAL 0x00000 \
    CONFIG.C_PROBE_OUT2_WIDTH 20 \
    CONFIG.C_PROBE_OUT2_INIT_VAL 0x00000 \
    CONFIG.C_PROBE_OUT3_WIDTH 16 \
    CONFIG.C_PROBE_OUT3_INIT_VAL 0x0800 \
] [get_ips t510_gty_tune_vio]
generate_target all [get_ips t510_gty_tune_vio]
create_ip_run [get_ips t510_gty_tune_vio]

launch_runs t510_cmac_gt_tune_synth_1 t510_gty_tune_vio_synth_1 -jobs 8
wait_on_run t510_cmac_gt_tune_synth_1
wait_on_run t510_gty_tune_vio_synth_1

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
report_route_status -file [file join $build reports route.rpt]
report_drc -file [file join $build reports drc.rpt]

set severe_drc [get_drc_violations -quiet -filter {SEVERITY==Error || SEVERITY=="Critical Warning"}]
if {[llength $severe_drc] != 0} {
    foreach v $severe_drc { puts "SEVERE_DRC: $v" }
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
set_property BITSTREAM.CONFIG.USR_ACCESS 0xAF516701 [current_design]
write_debug_probes [file join $build t510_gty_tune.ltx]
write_bitstream [file join $build t510_gty_tune.bit]
puts T510_GTY_TUNE_CANDIDATE_READY
