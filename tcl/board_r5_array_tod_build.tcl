# Build Stage R5 Top: 100GbE Shell + 128KB Async Bridge + R5 Dual-T510 16k-Ch ARRAY_TOD Monitor + PCIe Gen3 x8 XDMA + KIDs 4096-Ch (AF000014)
# Offline build only: no Hardware Manager or board commands.
set build [file normalize [lindex $argv 0]]
set source [file join $build source]
if {[version -short] ne "2025.1" || ![file exists [file join $build source_snapshot.json]]} {
    error "A frozen Vivado 2025.1 build is required"
}

create_project af_r5_array_tod [file join $build project] -part xcku5p-ffvb676-1-i

foreach name {af_refclk_meter af_core100g_udp_rx af_core100g_rx_fifo af_core100g_app_mon af_core100g_arp af_core100g_udp_tx af_core100g_shell af_core100g_udp_bench af_core100g_pcie_bridge af_axis_tlast_coalescer af_kids_unpack af_kids_proj af_kids_fir af_kids_trig af_kids_core af_r5_array_tod_mon af_board_r5_array_tod} {
    add_files [file join $source rtl $name.sv]
}
add_files -fileset constrs_1 [file join $source constraints af_board_core100g_pcie_kids.xdc]
set_property top af_board_r5_array_tod [get_filesets sources_1]
set generics_list {}
if {[llength $argv] >= 2} {
    set enable_fast_iq [lindex $argv 1]
    lappend generics_list "ENABLE_FAST_IQ=${enable_fast_iq}"
}
set bridge_bram_depth 0
set bridge_bram_cascade 0
set bridge_uram_extra 0
set bridge_bram_extra 0
set bridge_compact_keep 0
set usr_access_override ""
if {[llength $argv] >= 3} {
    set bridge_bram_depth [lindex $argv 2]
    lappend generics_list "BRIDGE_BRAM_DEPTH=${bridge_bram_depth}"
}
if {[llength $argv] >= 4} {
    set bridge_bram_cascade [lindex $argv 3]
    lappend generics_list "BRIDGE_BRAM_CASCADE=${bridge_bram_cascade}"
}
if {[llength $argv] >= 5} {
    set bridge_uram_extra [lindex $argv 4]
    lappend generics_list "BRIDGE_URAM_EXTRA=${bridge_uram_extra}"
}
if {[llength $argv] >= 6} {
    set bridge_bram_extra [lindex $argv 5]
    lappend generics_list "BRIDGE_BRAM_EXTRA=${bridge_bram_extra}"
}
if {[llength $argv] >= 7} {
    set bridge_compact_keep [lindex $argv 6]
    lappend generics_list "BRIDGE_COMPACT_KEEP=${bridge_compact_keep}"
}
if {[llength $argv] >= 8} {
    set usr_access_override [lindex $argv 7]
}
if {[llength $generics_list] > 0} {
    set_property generic $generics_list [get_filesets sources_1]
}

# 1. Real CMAC IP: CMACE4_X0Y0, Bank 227 (GT X0Y12~X0Y15, QSFP0), RS-FEC ON, PAUSE OFF
create_ip -name cmac_usplus -vendor xilinx.com -library ip -version 3.1 -module_name af_cmac_rsfec
set_property -dict [list \
    CONFIG.CMAC_CAUI4_MODE 1 \
    CONFIG.USER_INTERFACE AXIS \
    CONFIG.CMAC_CORE_SELECT CMACE4_X0Y0 \
    CONFIG.GT_GROUP_SELECT {X0Y12~X0Y15} \
    CONFIG.GT_REF_CLK_FREQ 161.1328125 \
    CONFIG.INCLUDE_RS_FEC 1 \
    CONFIG.TX_FLOW_CONTROL 0 \
    CONFIG.RX_FLOW_CONTROL 0 \
] [get_ips af_cmac_rsfec]
generate_target all [get_ips af_cmac_rsfec]
create_ip_run [get_ips af_cmac_rsfec]

# 2. Real XDMA Gen3 x8 IP in AXI_Stream mode (PCIE40E4_X0Y0, Bank 225+224, lane_order=Top, 256-bit @ 250 MHz)
create_ip -name xdma -vendor xilinx.com -library ip -version 4.2 -module_name af_xdma_stream
set_property -dict [list \
    CONFIG.pl_link_cap_max_link_width {X8} \
    CONFIG.pl_link_cap_max_link_speed {8.0_GT/s} \
    CONFIG.pcie_blk_locn {X0Y0} \
    CONFIG.select_quad {GTY_Quad_225} \
    CONFIG.en_gt_selection {true} \
    CONFIG.lane_order {Top} \
    CONFIG.axisten_freq {250} \
    CONFIG.axi_data_width {256_bit} \
    CONFIG.pf0_device_id {9038} \
    CONFIG.xdma_rnum_chnl {1} \
    CONFIG.xdma_wnum_chnl {1} \
    CONFIG.xdma_axi_intf_mm {AXI_Stream} \
    CONFIG.axilite_master_en {false} \
    CONFIG.dedicate_perst {true} \
    CONFIG.ref_clk_freq {100_MHz} \
] [get_ips af_xdma_stream]
generate_target all [get_ips af_xdma_stream]
create_ip_run [get_ips af_xdma_stream]

# 3. VIO IP in SYS_CLK domain (28 x 32-bit inputs, 1 x 26-bit output init 0x0018C00)
create_ip -name vio -vendor xilinx.com -library ip -version 3.0 -module_name af_r5_array_tod_vio
set props [list CONFIG.C_NUM_PROBE_IN 33 CONFIG.C_NUM_PROBE_OUT 1 CONFIG.C_PROBE_OUT0_WIDTH 26 CONFIG.C_PROBE_OUT0_INIT_VAL 0x0018C00]
for {set i 0} {$i < 33} {incr i} {
    lappend props CONFIG.C_PROBE_IN${i}_WIDTH 32
}
set_property -dict $props [get_ips af_r5_array_tod_vio]
generate_target all [get_ips af_r5_array_tod_vio]
create_ip_run [get_ips af_r5_array_tod_vio]

launch_runs af_cmac_rsfec_synth_1 af_xdma_stream_synth_1 af_r5_array_tod_vio_synth_1 -jobs 8
foreach r {af_cmac_rsfec_synth_1 af_xdma_stream_synth_1 af_r5_array_tod_vio_synth_1} {
    wait_on_run $r
}

launch_runs synth_1 -jobs 8
wait_on_run synth_1
if {![string match *synth_design*Complete* [get_property STATUS [get_runs synth_1]]]} {
    error "Synthesis did not complete"
}

open_run synth_1
foreach {port pad} {SYS_CLK AB21 gt_ref_clk_p K7 gt_ref_clk_n K6 qsfp_0_modsell G10 qsfp_0_resetl G9 qsfp_0_lpmode F9 qsfp_0_modprsl F10 qsfp_0_intl E11 pcie_refclk_p AB7 pcie_refclk_n AB6 pcie_reset_n T19} {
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
set pre_wns [get_property SLACK [get_timing_paths -delay_type max -max_paths 1]]
if {$pre_wns < 0} {
    puts "INFO: Post-impl WNS=$pre_wns, running extra AggressiveExplore phys_opt/route pass..."
    phys_opt_design -directive AggressiveExplore
    route_design -directive AggressiveExplore
    phys_opt_design -directive AggressiveExplore
}
foreach {cell count} {CMACE4 1 PCIE40E4 1 GTYE4_CHANNEL 12 IBUFDS_GTE4 2} {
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
report_power -file [file join $build reports power.rpt]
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
if {$usr_access_override ne ""} {
    set_property BITSTREAM.CONFIG.USR_ACCESS $usr_access_override [current_design]
} elseif {$bridge_uram_extra > 0 || $bridge_bram_extra > 0} {
    set_property BITSTREAM.CONFIG.USR_ACCESS 0xAF000016 [current_design]
} elseif {$bridge_bram_depth > 0} {
    set_property BITSTREAM.CONFIG.USR_ACCESS 0xAF000015 [current_design]
} else {
    set_property BITSTREAM.CONFIG.USR_ACCESS 0xAF000014 [current_design]
}
write_debug_probes [file join $build af_board_r5_array_tod.ltx]
write_bitstream [file join $build af_board_r5_array_tod.bit]
puts AF_R5_ARRAY_TOD_CANDIDATE_READY
