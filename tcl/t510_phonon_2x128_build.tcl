set_param general.maxThreads 16
# ApertureForge Phonon Track (Phase 2.1, AF510020):
# Build MicroPhase T510 (xczu47dr-ffve1156-2-i) Low-Power 2T2R 2-Line x 128-Resonator @ 1.000 MS/s + 100GbE
# Usage: vivado -mode batch -nojournal -nolog -source tcl/t510_phonon_2x128_build.tcl -tclargs <repo_root> <build_dir>

if {[llength $argv] < 2} {
    error "Usage: -tclargs <repo_root> <build_dir>"
}
set repo_root [file normalize [lindex $argv 0]]
set build     [file normalize [lindex $argv 1]]
if {[version -short] ne "2025.1"} {
    error "Vivado 2025.1 is required"
}

file mkdir $build
create_project t510_phonon_2x128 [file join $build project] -part xczu47dr-ffve1156-2-i -force

# Add RTL sources (100G shell + R4 engine + Coarse PFB/FFT + Phonon 2-line Fast DDC/Packer + Top)
foreach name {
    af_refclk_meter
    af_core100g_udp_rx
    af_core100g_rx_fifo
    af_core100g_app_mon
    af_core100g_arp
    af_core100g_udp_tx
    af_core100g_shell
    t510_rfdc_phonon_engine
    t510_pfb2048_2x_fir
    t510_fft128_sdf
    t510_fft1024_r2c
    t510_ddc_fast128
    t510_fast128_packer
    t510_phonon_2line_top
    t510_board_phonon_2x128_top
} {
    add_files [file join $repo_root rtl $name.sv]
}
add_files [file join $repo_root rtl t510_rfdc_phonon_engine_wrap.v]
add_files -fileset constrs_1 [file join $repo_root constraints t510_phonon_2x128_100g.xdc]

# Real CMAC IP: CMACE4_X0Y0, GT X0Y4~X0Y7 (Bank 128 / QSFP0), 156.25 MHz, AXIS, RS-FEC INCLUDED
create_ip -name cmac_usplus -vendor xilinx.com -library ip -version 3.1 -module_name t510_cmac_rsfec
set_property -dict [list \
    CONFIG.CMAC_CAUI4_MODE 1 \
    CONFIG.USER_INTERFACE AXIS \
    CONFIG.CMAC_CORE_SELECT CMACE4_X0Y0 \
    CONFIG.GT_GROUP_SELECT {X0Y4~X0Y7} \
    CONFIG.GT_REF_CLK_FREQ 156.25 \
    CONFIG.INCLUDE_RS_FEC 1 \
    CONFIG.ADD_GT_CNRL_STS_PORTS 1 \
    CONFIG.TX_FLOW_CONTROL 0 \
    CONFIG.RX_FLOW_CONTROL 0 \
] [get_ips t510_cmac_rsfec]
generate_target all [get_ips t510_cmac_rsfec]
create_ip_run [get_ips t510_cmac_rsfec]

create_bd_design "t510_phonon_2x128_bd"

# 1. Zynq UltraScale+ PS (official MicroPhase T510 preset)
create_bd_cell -type ip -vlnv xilinx.com:ip:zynq_ultra_ps_e:3.5 ps_0
set zynqmp_preset [file join $repo_root tcl T510_zynqmp_config.tcl]
if {![file exists $zynqmp_preset]} {
    set zynqmp_preset "/home/dingjl/apertureforge/build/cx-t510-r4-lp-20261213-05/source/tcl/T510_zynqmp_config.tcl"
}
source $zynqmp_preset
set_property -dict [apply_preset [get_bd_cells ps_0]] [get_bd_cells ps_0]

# 2. Low-Power 2T2R RF Data Converter:
#    - ADC0 (vin0_01, vin0_23 @ 3.072 GSPS real 8-wide) + ADC1 PLL master (245.76 MHz -> 3.072 GSPS, Clock_Dist=2)
#    - ADC2, ADC3 disabled
#    - DAC0 (vout00, vout02 @ 6.144 GSPS 2x IQ->Real NCO 2.304 GHz) + DAC2 PLL master (245.76 MHz -> 6.144 GSPS, Clock_Dist=2)
#    - DAC1 disabled
create_bd_cell -type ip -vlnv xilinx.com:ip:usp_rf_data_converter:2.6 rfdc_0
set_property -dict [list \
    CONFIG.ADC0_Enable {1} CONFIG.ADC0_PLL_Enable {false} CONFIG.ADC0_Clock_Source {1} \
    CONFIG.ADC0_Sampling_Rate {3.072} CONFIG.ADC0_Refclk_Freq {3072.000} CONFIG.ADC0_Multi_Tile_Sync {true} \
    CONFIG.ADC_Slice00_Enable {true} CONFIG.ADC_Data_Type00 {0} CONFIG.ADC_Decimation_Mode00 {1} CONFIG.ADC_Mixer_Type00 {1} CONFIG.ADC_Data_Width00 {8} \
    CONFIG.ADC_Slice02_Enable {true} CONFIG.ADC_Data_Type02 {0} CONFIG.ADC_Decimation_Mode02 {1} CONFIG.ADC_Mixer_Type02 {1} CONFIG.ADC_Data_Width02 {8} \
    CONFIG.ADC1_Enable {1} CONFIG.ADC1_PLL_Enable {true} CONFIG.ADC1_Clock_Source {1} \
    CONFIG.ADC1_Sampling_Rate {3.072} CONFIG.ADC1_Refclk_Freq {245.760} CONFIG.ADC1_Clock_Dist {2} CONFIG.ADC1_Multi_Tile_Sync {true} \
    CONFIG.ADC_Slice10_Enable {true} CONFIG.ADC_Data_Type10 {0} CONFIG.ADC_Decimation_Mode10 {1} CONFIG.ADC_Mixer_Type10 {1} CONFIG.ADC_Data_Width10 {8} \
    CONFIG.ADC_Slice12_Enable {false} \
    CONFIG.ADC2_Enable {0} \
    CONFIG.ADC3_Enable {0} \
    CONFIG.DAC0_Enable {1} CONFIG.DAC0_PLL_Enable {false} CONFIG.DAC0_Clock_Source {6} \
    CONFIG.DAC0_Sampling_Rate {6.144} CONFIG.DAC0_Refclk_Freq {6144.000} CONFIG.DAC0_Multi_Tile_Sync {true} \
    CONFIG.DAC_Slice00_Enable {true} CONFIG.DAC_Data_Type00 {0} CONFIG.DAC_Interpolation_Mode00 {2} CONFIG.DAC_Mixer_Type00 {2} CONFIG.DAC_Mixer_Mode00 {0} CONFIG.DAC_NCO_Freq00 {2.304} CONFIG.DAC_Data_Width00 {16} \
    CONFIG.DAC_Slice02_Enable {true} CONFIG.DAC_Data_Type02 {0} CONFIG.DAC_Interpolation_Mode02 {2} CONFIG.DAC_Mixer_Type02 {2} CONFIG.DAC_Mixer_Mode02 {0} CONFIG.DAC_NCO_Freq02 {2.304} CONFIG.DAC_Data_Width02 {16} \
    CONFIG.DAC1_Enable {1} CONFIG.DAC1_PLL_Enable {false} CONFIG.DAC1_Clock_Source {6} \
    CONFIG.DAC1_Sampling_Rate {6.144} CONFIG.DAC1_Refclk_Freq {6144.000} CONFIG.DAC1_Multi_Tile_Sync {true} \
    CONFIG.DAC_Slice10_Enable {true} CONFIG.DAC_Data_Type10 {0} CONFIG.DAC_Interpolation_Mode10 {2} CONFIG.DAC_Mixer_Type10 {2} CONFIG.DAC_Mixer_Mode10 {0} CONFIG.DAC_Data_Width10 {16} \
    CONFIG.DAC2_Enable {1} CONFIG.DAC2_PLL_Enable {true} CONFIG.DAC2_Clock_Source {6} \
    CONFIG.DAC2_Sampling_Rate {6.144} CONFIG.DAC2_Refclk_Freq {245.760} CONFIG.DAC2_Clock_Dist {2} CONFIG.DAC2_Multi_Tile_Sync {true} \
    CONFIG.DAC_Slice20_Enable {true} CONFIG.DAC_Data_Type20 {0} CONFIG.DAC_Interpolation_Mode20 {2} CONFIG.DAC_Mixer_Type20 {2} CONFIG.DAC_Mixer_Mode20 {0} CONFIG.DAC_Data_Width20 {16} \
] [get_bd_cells rfdc_0]

# 3. Reset controllers & SmartConnect & RF clock BUFG
create_bd_cell -type ip -vlnv xilinx.com:ip:proc_sys_reset:5.0 rst_100m
create_bd_cell -type ip -vlnv xilinx.com:ip:proc_sys_reset:5.0 rst_rf
create_bd_cell -type ip -vlnv xilinx.com:ip:smartconnect:1.0 smc_0
set_property -dict [list CONFIG.NUM_SI {1} CONFIG.NUM_MI {2}] [get_bd_cells smc_0]

create_bd_cell -type ip -vlnv xilinx.com:ip:util_ds_buf:2.2 bufg_rf
set_property -dict [list CONFIG.C_BUF_TYPE {BUFG}] [get_bd_cells bufg_rf]

create_bd_cell -type ip -vlnv xilinx.com:ip:xlconstant:1.1 const_0_256
set_property -dict [list CONFIG.CONST_WIDTH {256} CONFIG.CONST_VAL {0}] [get_bd_cells const_0_256]
create_bd_cell -type ip -vlnv xilinx.com:ip:xlconstant:1.1 const_1_1
set_property -dict [list CONFIG.CONST_WIDTH {1} CONFIG.CONST_VAL {1}] [get_bd_cells const_1_1]

# 4. Phonon CSR/DAC/ADC + Real-Time RF Pulse Modulator Engine (AF510030)
create_bd_cell -type module -reference t510_rfdc_phonon_engine_wrap eng_0

# Clock & Reset wiring
connect_bd_net [get_bd_pins ps_0/pl_clk0] [get_bd_pins ps_0/maxihpm0_lpd_aclk] \
    [get_bd_pins rst_100m/slowest_sync_clk] [get_bd_pins smc_0/aclk] \
    [get_bd_pins rfdc_0/s_axi_aclk] [get_bd_pins eng_0/s_axi_aclk]
connect_bd_net [get_bd_pins ps_0/pl_resetn0] [get_bd_pins rst_100m/ext_reset_in] [get_bd_pins rst_rf/ext_reset_in]
connect_bd_net [get_bd_pins rst_100m/peripheral_aresetn] [get_bd_pins smc_0/aresetn] \
    [get_bd_pins rfdc_0/s_axi_aresetn] [get_bd_pins eng_0/s_axi_aresetn]

# 384 MHz RF fabric clock from DAC0 outclk -> BUFG -> ADC0/ADC1 + DAC0/DAC2 AXIS + eng_0
connect_bd_net [get_bd_pins rfdc_0/clk_dac0] [get_bd_pins bufg_rf/BUFG_I]
connect_bd_net [get_bd_pins bufg_rf/BUFG_O] [get_bd_pins rst_rf/slowest_sync_clk] \
    [get_bd_pins rfdc_0/m0_axis_aclk] [get_bd_pins rfdc_0/m1_axis_aclk] \
    [get_bd_pins rfdc_0/s0_axis_aclk] [get_bd_pins rfdc_0/s1_axis_aclk] [get_bd_pins rfdc_0/s2_axis_aclk] \
    [get_bd_pins eng_0/rf_clk]
connect_bd_net [get_bd_pins rst_rf/peripheral_aresetn] \
    [get_bd_pins rfdc_0/m0_axis_aresetn] [get_bd_pins rfdc_0/m1_axis_aresetn] \
    [get_bd_pins rfdc_0/s0_axis_aresetn] [get_bd_pins rfdc_0/s1_axis_aresetn] [get_bd_pins rfdc_0/s2_axis_aresetn] \
    [get_bd_pins eng_0/rf_rstn]

# AXI control wiring
connect_bd_intf_net [get_bd_intf_pins ps_0/M_AXI_HPM0_LPD] [get_bd_intf_pins smc_0/S00_AXI]
connect_bd_intf_net [get_bd_intf_pins smc_0/M00_AXI] [get_bd_intf_pins rfdc_0/s_axi]
connect_bd_intf_net [get_bd_intf_pins smc_0/M01_AXI] [get_bd_intf_pins eng_0/s_axi]

# AXIS wiring: DAC0/1 & ADC0/1 through eng_0
connect_bd_intf_net [get_bd_intf_pins eng_0/m_dac0] [get_bd_intf_pins rfdc_0/s00_axis]
connect_bd_intf_net [get_bd_intf_pins eng_0/m_dac1] [get_bd_intf_pins rfdc_0/s02_axis]
connect_bd_intf_net [get_bd_intf_pins rfdc_0/m00_axis] [get_bd_intf_pins eng_0/s_adc0]
connect_bd_intf_net [get_bd_intf_pins rfdc_0/m02_axis] [get_bd_intf_pins eng_0/s_adc1]

# Tie off unused DAC1/DAC2 AXIS inputs & keep ADC1_Slice10 tready=1
connect_bd_net [get_bd_pins const_0_256/dout] [get_bd_pins rfdc_0/s10_axis_tdata] [get_bd_pins rfdc_0/s20_axis_tdata]
connect_bd_net [get_bd_pins const_1_1/dout] \
    [get_bd_pins rfdc_0/s10_axis_tvalid] \
    [get_bd_pins rfdc_0/s20_axis_tvalid] \
    [get_bd_pins rfdc_0/m10_axis_tready]

# External RF & GPIO ports
foreach intf {adc1_clk dac2_clk sysref_in vin0_01 vin0_23 vin1_01 vout00 vout02 vout10 vout20} {
    make_bd_intf_pins_external [get_bd_intf_pins rfdc_0/$intf]
}
make_bd_intf_pins_external -name lmk_sync [get_bd_intf_pins ps_0/GPIO_0]
make_bd_pins_external -name clk_main_sel   [get_bd_pins eng_0/clk_main_sel]
make_bd_pins_external -name led_dac_active [get_bd_pins eng_0/led_dac_active]
make_bd_pins_external -name led_cap_done   [get_bd_pins eng_0/led_cap_done]

# Export DSP & status ports from eng_0 to top-level SV
foreach pin {
    rf_clk_out rf_rstn_out adc0_tdata_out adc0_tvalid_out adc1_tdata_out adc1_tvalid_out
    r3_tx_en_out r3_dsp_rst_out r3_cfg_epoch_out r4_ch_mask_out r4_ext_pps_en_out
    r4_ext_clk_lock_out r4_dst_ku5p_out cfg_we_out cfg_ch_sel_out cfg_lane_out
    cfg_slot_out cfg_bin_out cfg_step_out tx_clk_in tx_rst_in
    stat_l0_pkts_in stat_l1_pkts_in stat_total_drops_in cmac_stat_in
    cmac_tx_udp_in stat_total_sat_in
} {
    make_bd_pins_external -name $pin [get_bd_pins eng_0/$pin]
}

# Address map: RFDC @ 0x8000_0000 (256K), Engine @ 0x8008_0000 (512K)
assign_bd_address -offset 0x80000000 -range 0x00040000 -target_address_space [get_bd_addr_spaces ps_0/Data] [get_bd_addr_segs rfdc_0/s_axi/Reg]
assign_bd_address -offset 0x80080000 -range 0x00080000 -target_address_space [get_bd_addr_spaces ps_0/Data] [get_bd_addr_segs eng_0/s_axi/reg0]

validate_bd_design
save_bd_design

# Generate BD HDL wrapper (instantiated by t510_board_phonon_2x128_top)
set wrapper [make_wrapper -files [get_files t510_phonon_2x128_bd.bd] -top]
add_files -norecurse $wrapper
set_property top t510_board_phonon_2x128_top [get_filesets sources_1]
update_compile_order -fileset sources_1

generate_target all [get_files t510_phonon_2x128_bd.bd]

# Pre-stage ROM .mem files into synth_1 run directory
set synth_rom_dir [file join $build project t510_phonon_2x128.runs synth_1 rtl r3_rom]
file mkdir $synth_rom_dir
foreach f [glob [file join $repo_root rtl r3_rom *.mem]] {
    file copy -force $f $synth_rom_dir
}

launch_runs t510_cmac_rsfec_synth_1 -jobs 8
wait_on_run t510_cmac_rsfec_synth_1

launch_runs synth_1 -jobs 8
wait_on_run synth_1
if {![string match *synth_design*Complete* [get_property STATUS [get_runs synth_1]]]} {
    error "Synthesis did not complete"
}

set_property strategy Performance_ExtraTimingOpt [get_runs impl_1]
set_property STEPS.POWER_OPT_DESIGN.IS_ENABLED false [get_runs impl_1]
set_property STEPS.POST_ROUTE_PHYS_OPT_DESIGN.IS_ENABLED true [get_runs impl_1]
set_property STEPS.POST_ROUTE_PHYS_OPT_DESIGN.ARGS.DIRECTIVE AggressiveExplore [get_runs impl_1]
launch_runs impl_1 -jobs 16
wait_on_run impl_1
set impl_status [get_property STATUS [get_runs impl_1]]
if {![string match *Complete* $impl_status]} {
    error "Implementation did not complete: $impl_status"
}

open_run impl_1
set pre_slk [get_property SLACK [get_timing_paths -delay_type max -max_paths 1]]
puts "IMPL1_WNS = $pre_slk"
if {$pre_slk < 0.0 && $pre_slk > -0.25} {
    puts "Running extra post-route phys_opt + tns_cleanup closure pass..."
    phys_opt_design -directive AggressiveExplore
    route_design -tns_cleanup
    set post_slk [get_property SLACK [get_timing_paths -delay_type max -max_paths 1]]
    puts "POST_CLOSURE_WNS = $post_slk"
    if {$post_slk < 0.0 && $post_slk > -0.10} {
        phys_opt_design -directive AggressiveFanoutOpt
        route_design -tns_cleanup
    }
    write_checkpoint -force [file join $build t510_phonon_2x128_closed.dcp]
}

file mkdir [file join $build reports]
report_utilization -file [file join $build reports utilization.rpt]
report_timing_summary -report_unconstrained -file [file join $build reports timing.rpt]
report_clocks -file [file join $build reports clocks.rpt]
report_cdc -details -file [file join $build reports cdc.rpt]
report_drc -file [file join $build reports drc.rpt]
report_power -file [file join $build reports power.rpt]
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
set_property BITSTREAM.CONFIG.USR_ACCESS 0xAF510030 [current_design]
write_bitstream -force [file join $build t510_phonon_2x128.bit]
write_hw_platform -fixed -force -file [file join $build t510_phonon_2x128.xsa]
puts "T510_PHONON_2X128_CANDIDATE_READY"
