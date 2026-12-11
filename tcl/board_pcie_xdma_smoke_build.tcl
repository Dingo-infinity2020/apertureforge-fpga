# Build ApertureForge PCIe Gen3 x8 XDMA Smoke + 64KB BRAM (AF000008) in a fresh directory.
# Offline build only: no Hardware Manager or board commands.
set build [file normalize [lindex $argv 0]]
set source [file join $build source]
if {[version -short] ne "2025.1" || ![file exists [file join $build source_snapshot.json]]} {
    error "A frozen Vivado 2025.1 build is required"
}

create_project af_pcie_xdma_smoke [file join $build project] -part xcku5p-ffvb676-1-i

foreach name {af_refclk_meter af_board_pcie_xdma_smoke} {
    add_files [file join $source rtl $name.sv]
}
add_files -fileset constrs_1 [file join $source constraints af_board_pcie_xdma_smoke.xdc]
set_property top af_board_pcie_xdma_smoke [get_filesets sources_1]

# 1. XDMA Gen3 x8 (PCIE40E4_X0Y0, Bank 225+224, lane_order=Top, 256-bit AXI-MM @ 250 MHz)
create_ip -name xdma -vendor xilinx.com -library ip -version 4.2 -module_name af_xdma_smoke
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
    CONFIG.xdma_axi_intf_mm {AXI_Memory_Mapped} \
    CONFIG.axilite_master_en {false} \
    CONFIG.dedicate_perst {true} \
    CONFIG.ref_clk_freq {100_MHz} \
] [get_ips af_xdma_smoke]
generate_target all [get_ips af_xdma_smoke]
create_ip_run [get_ips af_xdma_smoke]

# 2. AXI BRAM Controller (256-bit, 64KB)
create_ip -name axi_bram_ctrl -vendor xilinx.com -library ip -version 4.1 -module_name af_xdma_bram_ctrl
set_property -dict [list \
    CONFIG.DATA_WIDTH {256} \
    CONFIG.ID_WIDTH {4} \
    CONFIG.MEM_DEPTH {2048} \
    CONFIG.SINGLE_PORT_BRAM {1} \
] [get_ips af_xdma_bram_ctrl]
generate_target all [get_ips af_xdma_bram_ctrl]
create_ip_run [get_ips af_xdma_bram_ctrl]

# 3. 64KB Block Memory (2048 x 256-bit)
create_ip -name blk_mem_gen -vendor xilinx.com -library ip -version 8.4 -module_name af_xdma_bram
set_property -dict [list \
    CONFIG.Memory_Type {Single_Port_RAM} \
    CONFIG.Use_Byte_Write_Enable {true} \
    CONFIG.Byte_Size {8} \
    CONFIG.Write_Width_A {256} \
    CONFIG.Read_Width_A {256} \
    CONFIG.Write_Depth_A {2048} \
    CONFIG.Enable_A {Use_ENA_Pin} \
    CONFIG.Use_RSTA_Pin {true} \
] [get_ips af_xdma_bram]
generate_target all [get_ips af_xdma_bram]
create_ip_run [get_ips af_xdma_bram]

# 4. VIO Observer (SYS_CLK domain, 6 x 32-bit inputs)
create_ip -name vio -vendor xilinx.com -library ip -version 3.0 -module_name af_pcie_smoke_vio
set_property -dict [list \
    CONFIG.C_NUM_PROBE_IN 6 \
    CONFIG.C_NUM_PROBE_OUT 0 \
    CONFIG.C_PROBE_IN0_WIDTH 32 \
    CONFIG.C_PROBE_IN1_WIDTH 32 \
    CONFIG.C_PROBE_IN2_WIDTH 32 \
    CONFIG.C_PROBE_IN3_WIDTH 32 \
    CONFIG.C_PROBE_IN4_WIDTH 32 \
    CONFIG.C_PROBE_IN5_WIDTH 32 \
] [get_ips af_pcie_smoke_vio]
generate_target all [get_ips af_pcie_smoke_vio]
create_ip_run [get_ips af_pcie_smoke_vio]

launch_runs af_xdma_smoke_synth_1 af_xdma_bram_ctrl_synth_1 af_xdma_bram_synth_1 af_pcie_smoke_vio_synth_1 -jobs 8
foreach r {af_xdma_smoke_synth_1 af_xdma_bram_ctrl_synth_1 af_xdma_bram_synth_1 af_pcie_smoke_vio_synth_1} {
    wait_on_run $r
}

launch_runs synth_1 -jobs 8
wait_on_run synth_1
if {![string match *synth_design*Complete* [get_property STATUS [get_runs synth_1]]]} {
    error "Synthesis did not complete"
}

open_run synth_1
foreach {port pad} {SYS_CLK AB21 pcie_refclk_p AB7 pcie_refclk_n AB6 pcie_reset_n T19} {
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
foreach {cell count} {PCIE40E4 1 GTYE4_CHANNEL 8 IBUFDS_GTE4 1} {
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
    error "Severe DRC violations found: [llength $severe_drc]"
}
foreach type {max min} {
    set slk [get_property SLACK [get_timing_paths -delay_type $type -max_paths 1]]
    if {$slk < 0} {
        error "Timing not met ($type): slack=$slk"
    }
}

set_property BITSTREAM.CONFIG.UNUSEDPIN Pullnone [current_design]
set_property BITSTREAM.CONFIG.USR_ACCESS 0xAF000008 [current_design]
write_debug_probes [file join $build af_board_pcie_xdma_smoke.ltx]
write_bitstream [file join $build af_board_pcie_xdma_smoke.bit]
puts AF_PCIE_XDMA_SMOKE_CANDIDATE_READY
