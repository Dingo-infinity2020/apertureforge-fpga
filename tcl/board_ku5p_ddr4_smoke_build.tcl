# Standalone FNIC-KU5P DDR4 MIG Smoke Build (Task 3)
# Usage: vivado -mode batch -source tcl/board_ku5p_ddr4_smoke_build.tcl -tclargs <repo_root> <build_dir>
# NOTE: Offline synth/impl/DRC verification ONLY. Do NOT flash board until c0_sys_clk (V23/W23 = 200 MHz)
#       is confirmed by user and explicit flash authorization is granted.
set_param general.maxThreads 8
set source [file normalize [lindex $argv 0]]
set build  [file normalize [lindex $argv 1]]
if {[version -short] ne "2025.1"} {
    error "Vivado 2025.1 is required"
}
file mkdir $build

create_project -force af_ku5p_ddr4_smoke [file join $build project] -part xcku5p-ffvb676-1-i

add_files [file join $source rtl af_board_ku5p_ddr4_smoke.sv]
add_files -fileset constrs_1 [file join $source constraints fnic_ku5p_ddr4_smoke.xdc]
set_property top af_board_ku5p_ddr4_smoke [get_filesets sources_1]

# 1. DDR4 MIG IP: 72-bit ECC (64+8), 5x MT40A512M16LY-075 (2400 MT/s built-in part, conservative for -062E), 200 MHz differential refclk (V23/W23)
create_ip -name ddr4 -vendor xilinx.com -library ip -version 2.2 -module_name af_ddr4_smoke_mig
set_property -dict [list \
    CONFIG.C0.DDR4_TimePeriod {833} \
    CONFIG.C0.DDR4_InputClockPeriod {4998} \
    CONFIG.C0.DDR4_MemoryPart {MT40A512M16LY-075} \
    CONFIG.C0.DDR4_DataWidth {72} \
    CONFIG.C0.DDR4_Ecc {true} \
    CONFIG.C0.DDR4_AxiSelection {false} \
    CONFIG.C0.DDR4_CasLatency {20} \
    CONFIG.C0.DDR4_CasWriteLatency {12} \
    CONFIG.C0.DDR4_DataMask {NO_DM_DBI_RD} \
] [get_ips af_ddr4_smoke_mig]
generate_target all [get_ips af_ddr4_smoke_mig]
create_ip_run [get_ips af_ddr4_smoke_mig]

# 2. VIO IP (8 x 32-bit inputs, 1 x 8-bit output init 0x00)
create_ip -name vio -vendor xilinx.com -library ip -version 3.0 -module_name af_ddr4_smoke_vio
set_property -dict [list \
    CONFIG.C_NUM_PROBE_IN {8} \
    CONFIG.C_NUM_PROBE_OUT {1} \
    CONFIG.C_PROBE_OUT0_WIDTH {8} \
    CONFIG.C_PROBE_OUT0_INIT_VAL {0x00} \
    CONFIG.C_PROBE_IN0_WIDTH {32} \
    CONFIG.C_PROBE_IN1_WIDTH {32} \
    CONFIG.C_PROBE_IN2_WIDTH {32} \
    CONFIG.C_PROBE_IN3_WIDTH {32} \
    CONFIG.C_PROBE_IN4_WIDTH {32} \
    CONFIG.C_PROBE_IN5_WIDTH {32} \
    CONFIG.C_PROBE_IN6_WIDTH {32} \
    CONFIG.C_PROBE_IN7_WIDTH {32} \
] [get_ips af_ddr4_smoke_vio]
generate_target all [get_ips af_ddr4_smoke_vio]
create_ip_run [get_ips af_ddr4_smoke_vio]

launch_runs af_ddr4_smoke_mig_synth_1 af_ddr4_smoke_vio_synth_1 -jobs 8
foreach r {af_ddr4_smoke_mig_synth_1 af_ddr4_smoke_vio_synth_1} {
    wait_on_run $r
}

launch_runs synth_1 -jobs 8
wait_on_run synth_1
if {![string match *synth_design*Complete* [get_property STATUS [get_runs synth_1]]]} {
    error "DDR4 smoke synthesis did not complete"
}

launch_runs impl_1 -jobs 8
wait_on_run impl_1
if {![string match *Complete* [get_property STATUS [get_runs impl_1]]]} {
    error "DDR4 smoke implementation did not complete"
}

open_run impl_1
file mkdir [file join $build reports]
report_utilization -file [file join $build reports utilization.rpt]
report_timing_summary -report_unconstrained -file [file join $build reports timing.rpt]
report_drc -file [file join $build reports drc.rpt]
report_io -file [file join $build reports io.rpt]

set wns [get_property SLACK [get_timing_paths -delay_type max -max_paths 1]]
set whs [get_property SLACK [get_timing_paths -delay_type min -max_paths 1]]
set severe_drc [get_drc_violations -quiet -filter {SEVERITY==Error || SEVERITY=="Critical Warning"}]
puts "KU5P_DDR4_SMOKE_WNS = $wns  WHS = $whs  SEVERE_DRC = [llength $severe_drc]"
if {[llength $severe_drc] != 0} {
    error "Severe DRC violations found: [llength $severe_drc]"
}
if {$wns < 0 || $whs < 0} {
    error "Timing not met: WNS=$wns WHS=$whs"
}

set_property BITSTREAM.CONFIG.UNUSEDPIN Pullnone [current_design]
set_property BITSTREAM.CONFIG.USR_ACCESS 0xAFDD0001 [current_design]
write_debug_probes -force [file join $build af_board_ku5p_ddr4_smoke.ltx]
write_bitstream -force [file join $build af_board_ku5p_ddr4_smoke.bit]
puts AF_KU5P_DDR4_SMOKE_ROUTED_PASS
exit 0
