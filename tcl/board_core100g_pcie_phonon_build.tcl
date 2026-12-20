# Build Phase 2.1 KU5P Top: 100GbE Shell + PCIe Gen3 x8 XDMA + Dual-Stream 2x128 @ 1.000 MS/s Phonon Core (AF000020)
# Usage: vivado -mode batch -source tcl/board_core100g_pcie_phonon_build.tcl -tclargs <repo_root> <build_dir>
set_param general.maxThreads 8
set source [file normalize [lindex $argv 0]]
set build  [file normalize [lindex $argv 1]]
if {[version -short] ne "2025.1"} {
    error "Vivado 2025.1 is required"
}
file mkdir $build

create_project -force af_core100g_phonon [file join $build project] -part xcku5p-ffvb676-1-i

foreach name {af_refclk_meter af_core100g_udp_rx af_core100g_rx_fifo af_core100g_app_mon af_core100g_arp af_core100g_udp_tx af_core100g_shell af_core100g_udp_bench af_core100g_pcie_bridge af_phonon_unpack_i32 af_phonon_proj_i32 af_phonon_fir_i32 af_phonon_trig_i32 af_phonon_coinc af_phonon_ring_snap af_phonon_npu_l1 af_phonon_dual_stream_top af_board_core100g_pcie_phonon} {
    add_files [file join $source rtl $name.sv]
}
add_files -fileset constrs_1 [file join $source constraints af_board_core100g_pcie_phonon.xdc]
set_property top af_board_core100g_pcie_phonon [get_filesets sources_1]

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

# 3. VIO IP in SYS_CLK domain (32 x 32-bit inputs, 1 x 30-bit output init 0x00018C00)
create_ip -name vio -vendor xilinx.com -library ip -version 3.0 -module_name af_core100g_kids_vio
set props [list CONFIG.C_NUM_PROBE_IN 32 CONFIG.C_NUM_PROBE_OUT 1 CONFIG.C_PROBE_OUT0_WIDTH 30 CONFIG.C_PROBE_OUT0_INIT_VAL 0x00018C00]
for {set i 0} {$i < 32} {incr i} {
    lappend props CONFIG.C_PROBE_IN${i}_WIDTH 32
}
set_property -dict $props [get_ips af_core100g_kids_vio]
generate_target all [get_ips af_core100g_kids_vio]
create_ip_run [get_ips af_core100g_kids_vio]

launch_runs af_cmac_rsfec_synth_1 af_xdma_stream_synth_1 af_core100g_kids_vio_synth_1 -jobs 8
foreach r {af_cmac_rsfec_synth_1 af_xdma_stream_synth_1 af_core100g_kids_vio_synth_1} {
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
puts "KU5P_PHONON_PRE_WNS = $pre_wns"
if {$pre_wns < 0} {
    puts "INFO: Post-impl WNS=$pre_wns, running extra AggressiveExplore phys_opt/route pass..."
    phys_opt_design -directive AggressiveExplore
    route_design -directive AggressiveExplore
    phys_opt_design -directive AggressiveExplore
    set mid_wns [get_property SLACK [get_timing_paths -delay_type max -max_paths 1]]
    if {$mid_wns < 0} {
        puts "INFO: Mid-pass WNS=$mid_wns, running tns_cleanup + AlternateReplication..."
        route_design -tns_cleanup
        phys_opt_design -directive AlternateReplication
        route_design -tns_cleanup
    }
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
set_property BITSTREAM.CONFIG.USR_ACCESS 0xAF000034 [current_design]
write_debug_probes -force [file join $build af_board_core100g_pcie_phonon.ltx]
write_bitstream -force [file join $build af_board_core100g_pcie_phonon.bit]
puts AF_CORE100G_PHONON_CANDIDATE_READY
exit 0
