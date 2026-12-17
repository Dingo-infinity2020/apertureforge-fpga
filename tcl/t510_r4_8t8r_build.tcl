set_param general.maxThreads 16
# Stage R4 True 8T8R MicroPhase T510 (xczu47dr-ffve1156-2-i) Build Script (AF510005)
# Supports staged checkpoints per A1 Vivado 2025.1 build-acceleration plan:
#   argv[0]: frozen build directory (must contain source_snapshot.json)
#   argv[1]: optional stage: "synth" | "place" | "route" | "all" (default: "all")
set build [file normalize [lindex $argv 0]]
set stage "all"
if {$argc >= 2 && [lindex $argv 1] ne ""} {
    set stage [lindex $argv 1]
}
set source [file join $build source]
if {[version -short] ne "2025.1" || ![file exists [file join $build source_snapshot.json]]} {
    error "A frozen Vivado 2025.1 build is required"
}

set rpt_dir [file join $build reports]
set dcp_dir [file join $build checkpoints]
file mkdir $rpt_dir
file mkdir $dcp_dir

proc log_ts {msg} {
    set now [clock format [clock seconds] -format "%Y-%m-%d %H:%M:%S"]
    puts "=== \[$now\] $msg ==="
}

set t_start [clock seconds]
log_ts "Start T510 8T8R build (stage=$stage, maxThreads=[get_param general.maxThreads])"

set xpr_path [file join $build project t510_r4_8t8r.xpr]
if {$stage eq "synth" || $stage eq "all" || ![file exists $xpr_path]} {
    create_project -force t510_r4_8t8r [file join $build project] -part xczu47dr-ffve1156-2-i
    set_property XPM_LIBRARIES {XPM_MEMORY XPM_CDC XPM_FIFO} [current_project]

    foreach name {af_refclk_meter af_core100g_udp_rx af_core100g_rx_fifo af_core100g_app_mon af_core100g_arp af_core100g_udp_tx af_core100g_shell t510_rfdc_r4_8t8r_engine t510_pfb2048_2x_fir t510_fft128_sdf t510_fft1024_r2c t510_ddc1000_tdm t510_r4_icd_mux8 t510_board_r4_8t8r_top} {
        add_files [file join $source rtl $name.sv]
    }
    add_files [file join $source rtl t510_rfdc_r4_8t8r_engine_wrap.v]
    add_files -fileset constrs_1 [file join $source constraints t510_r4_8t8r_100g.xdc]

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
        CONFIG.ADD_GT_CNRL_STS_PORTS 1 \
    ] [get_ips t510_cmac_rsfec]
    generate_target all [get_ips t510_cmac_rsfec]
    create_ip_run [get_ips t510_cmac_rsfec]

    create_bd_design "t510_rfdc_r4_8t8r_bd"

    # 1. Zynq UltraScale+ PS (official MicroPhase T510 preset)
    create_bd_cell -type ip -vlnv xilinx.com:ip:zynq_ultra_ps_e:3.5 ps_0
    source [file join $source tcl T510_zynqmp_config.tcl]
    set_property -dict [apply_preset [get_bd_cells ps_0]] [get_bd_cells ps_0]

    # 2. RF Data Converter: ALL 8 ADCs (Tiles 224..227, 3.072 GSPS) + ALL 8 DACs (Tiles 228..231, 6.144 GSPS, 2x IQ->Real, NCO 2.304 GHz)
    #    ADC1 PLL (245.76 MHz) distributes to ADC0..3; DAC2 PLL (245.76 MHz) distributes to DAC0..3
    create_bd_cell -type ip -vlnv xilinx.com:ip:usp_rf_data_converter:2.6 rfdc_0
    set_property -dict [list \
        CONFIG.ADC0_Enable {1} CONFIG.ADC0_PLL_Enable {false} CONFIG.ADC0_Clock_Source {1} \
        CONFIG.ADC0_Sampling_Rate {3.072} CONFIG.ADC0_Refclk_Freq {3072.000} CONFIG.ADC0_Multi_Tile_Sync {true} \
        CONFIG.ADC_Slice00_Enable {true} CONFIG.ADC_Data_Type00 {0} CONFIG.ADC_Decimation_Mode00 {1} CONFIG.ADC_Mixer_Type00 {1} CONFIG.ADC_Data_Width00 {8} \
        CONFIG.ADC_Slice02_Enable {true} CONFIG.ADC_Data_Type02 {0} CONFIG.ADC_Decimation_Mode02 {1} CONFIG.ADC_Mixer_Type02 {1} CONFIG.ADC_Data_Width02 {8} \
        CONFIG.ADC1_Enable {1} CONFIG.ADC1_PLL_Enable {true} CONFIG.ADC1_Clock_Source {1} \
        CONFIG.ADC1_Sampling_Rate {3.072} CONFIG.ADC1_Refclk_Freq {245.760} CONFIG.ADC1_Clock_Dist {2} CONFIG.ADC1_Multi_Tile_Sync {true} \
        CONFIG.ADC_Slice10_Enable {true} CONFIG.ADC_Data_Type10 {0} CONFIG.ADC_Decimation_Mode10 {1} CONFIG.ADC_Mixer_Type10 {1} CONFIG.ADC_Data_Width10 {8} \
        CONFIG.ADC_Slice12_Enable {true} CONFIG.ADC_Data_Type12 {0} CONFIG.ADC_Decimation_Mode12 {1} CONFIG.ADC_Mixer_Type12 {1} CONFIG.ADC_Data_Width12 {8} \
        CONFIG.ADC2_Enable {1} CONFIG.ADC2_PLL_Enable {false} CONFIG.ADC2_Clock_Source {1} \
        CONFIG.ADC2_Sampling_Rate {3.072} CONFIG.ADC2_Refclk_Freq {3072.000} CONFIG.ADC2_Multi_Tile_Sync {true} \
        CONFIG.ADC_Slice20_Enable {true} CONFIG.ADC_Data_Type20 {0} CONFIG.ADC_Decimation_Mode20 {1} CONFIG.ADC_Mixer_Type20 {1} CONFIG.ADC_Data_Width20 {8} \
        CONFIG.ADC_Slice22_Enable {true} CONFIG.ADC_Data_Type22 {0} CONFIG.ADC_Decimation_Mode22 {1} CONFIG.ADC_Mixer_Type22 {1} CONFIG.ADC_Data_Width22 {8} \
        CONFIG.ADC3_Enable {1} CONFIG.ADC3_PLL_Enable {false} CONFIG.ADC3_Clock_Source {1} \
        CONFIG.ADC3_Sampling_Rate {3.072} CONFIG.ADC3_Refclk_Freq {3072.000} CONFIG.ADC3_Multi_Tile_Sync {true} \
        CONFIG.ADC_Slice30_Enable {true} CONFIG.ADC_Data_Type30 {0} CONFIG.ADC_Decimation_Mode30 {1} CONFIG.ADC_Mixer_Type30 {1} CONFIG.ADC_Data_Width30 {8} \
        CONFIG.ADC_Slice32_Enable {true} CONFIG.ADC_Data_Type32 {0} CONFIG.ADC_Decimation_Mode32 {1} CONFIG.ADC_Mixer_Type32 {1} CONFIG.ADC_Data_Width32 {8} \
        CONFIG.DAC0_Enable {1} CONFIG.DAC0_PLL_Enable {false} CONFIG.DAC0_Clock_Source {6} \
        CONFIG.DAC0_Sampling_Rate {6.144} CONFIG.DAC0_Refclk_Freq {6144.000} CONFIG.DAC0_Multi_Tile_Sync {true} \
        CONFIG.DAC_Slice00_Enable {true} CONFIG.DAC_Data_Type00 {0} CONFIG.DAC_Interpolation_Mode00 {2} CONFIG.DAC_Mixer_Type00 {2} CONFIG.DAC_Mixer_Mode00 {0} CONFIG.DAC_NCO_Freq00 {2.304} CONFIG.DAC_Data_Width00 {16} \
        CONFIG.DAC_Slice02_Enable {true} CONFIG.DAC_Data_Type02 {0} CONFIG.DAC_Interpolation_Mode02 {2} CONFIG.DAC_Mixer_Type02 {2} CONFIG.DAC_Mixer_Mode02 {0} CONFIG.DAC_NCO_Freq02 {2.304} CONFIG.DAC_Data_Width02 {16} \
        CONFIG.DAC1_Enable {1} CONFIG.DAC1_PLL_Enable {false} CONFIG.DAC1_Clock_Source {6} \
        CONFIG.DAC1_Sampling_Rate {6.144} CONFIG.DAC1_Refclk_Freq {6144.000} CONFIG.DAC1_Multi_Tile_Sync {true} \
        CONFIG.DAC_Slice10_Enable {true} CONFIG.DAC_Data_Type10 {0} CONFIG.DAC_Interpolation_Mode10 {2} CONFIG.DAC_Mixer_Type10 {2} CONFIG.DAC_Mixer_Mode10 {0} CONFIG.DAC_NCO_Freq10 {2.304} CONFIG.DAC_Data_Width10 {16} \
        CONFIG.DAC_Slice12_Enable {true} CONFIG.DAC_Data_Type12 {0} CONFIG.DAC_Interpolation_Mode12 {2} CONFIG.DAC_Mixer_Type12 {2} CONFIG.DAC_Mixer_Mode12 {0} CONFIG.DAC_NCO_Freq12 {2.304} CONFIG.DAC_Data_Width12 {16} \
        CONFIG.DAC2_Enable {1} CONFIG.DAC2_PLL_Enable {true} CONFIG.DAC2_Clock_Source {6} \
        CONFIG.DAC2_Sampling_Rate {6.144} CONFIG.DAC2_Refclk_Freq {245.760} CONFIG.DAC2_Clock_Dist {2} CONFIG.DAC2_Multi_Tile_Sync {true} \
        CONFIG.DAC_Slice20_Enable {true} CONFIG.DAC_Data_Type20 {0} CONFIG.DAC_Interpolation_Mode20 {2} CONFIG.DAC_Mixer_Type20 {2} CONFIG.DAC_Mixer_Mode20 {0} CONFIG.DAC_NCO_Freq20 {2.304} CONFIG.DAC_Data_Width20 {16} \
        CONFIG.DAC_Slice22_Enable {true} CONFIG.DAC_Data_Type22 {0} CONFIG.DAC_Interpolation_Mode22 {2} CONFIG.DAC_Mixer_Type22 {2} CONFIG.DAC_Mixer_Mode22 {0} CONFIG.DAC_NCO_Freq22 {2.304} CONFIG.DAC_Data_Width22 {16} \
        CONFIG.DAC3_Enable {1} CONFIG.DAC3_PLL_Enable {false} CONFIG.DAC3_Clock_Source {6} \
        CONFIG.DAC3_Sampling_Rate {6.144} CONFIG.DAC3_Refclk_Freq {6144.000} CONFIG.DAC3_Multi_Tile_Sync {true} \
        CONFIG.DAC_Slice30_Enable {true} CONFIG.DAC_Data_Type30 {0} CONFIG.DAC_Interpolation_Mode30 {2} CONFIG.DAC_Mixer_Type30 {2} CONFIG.DAC_Mixer_Mode30 {0} CONFIG.DAC_NCO_Freq30 {2.304} CONFIG.DAC_Data_Width30 {16} \
        CONFIG.DAC_Slice32_Enable {true} CONFIG.DAC_Data_Type32 {0} CONFIG.DAC_Interpolation_Mode32 {2} CONFIG.DAC_Mixer_Type32 {2} CONFIG.DAC_Mixer_Mode32 {0} CONFIG.DAC_NCO_Freq32 {2.304} CONFIG.DAC_Data_Width32 {16} \
    ] [get_bd_cells rfdc_0]

    # 3. Reset controllers, SmartConnect, RF clock BUFG
    create_bd_cell -type ip -vlnv xilinx.com:ip:proc_sys_reset:5.0 rst_100m
    create_bd_cell -type ip -vlnv xilinx.com:ip:proc_sys_reset:5.0 rst_rf
    create_bd_cell -type ip -vlnv xilinx.com:ip:smartconnect:1.0 smc_0
    set_property -dict [list CONFIG.NUM_SI {1} CONFIG.NUM_MI {2}] [get_bd_cells smc_0]

    create_bd_cell -type ip -vlnv xilinx.com:ip:util_ds_buf:2.2 bufg_rf
    set_property -dict [list CONFIG.C_BUF_TYPE {BUFG}] [get_bd_cells bufg_rf]

    create_bd_cell -type ip -vlnv xilinx.com:ip:xlconstant:1.1 const_1_1
    set_property -dict [list CONFIG.CONST_WIDTH {1} CONFIG.CONST_VAL {1}] [get_bd_cells const_1_1]

    # 4. Stage R4 True 8T8R CSR/DAC/ADC Engine
    create_bd_cell -type module -reference t510_rfdc_r4_8t8r_engine_wrap eng_0

    connect_bd_net [get_bd_pins ps_0/pl_clk0] [get_bd_pins ps_0/maxihpm0_lpd_aclk] \
        [get_bd_pins rst_100m/slowest_sync_clk] [get_bd_pins smc_0/aclk] \
        [get_bd_pins rfdc_0/s_axi_aclk] [get_bd_pins eng_0/s_axi_aclk]
    connect_bd_net [get_bd_pins ps_0/pl_resetn0] [get_bd_pins rst_100m/ext_reset_in] [get_bd_pins rst_rf/ext_reset_in]
    connect_bd_net [get_bd_pins rst_100m/peripheral_aresetn] [get_bd_pins smc_0/aresetn] \
        [get_bd_pins rfdc_0/s_axi_aresetn] [get_bd_pins eng_0/s_axi_aresetn]

    # 384 MHz RF fabric clock from DAC0 outclk -> BUFG -> all 4 ADC + all 4 DAC AXIS + eng_0
    connect_bd_net [get_bd_pins rfdc_0/clk_dac0] [get_bd_pins bufg_rf/BUFG_I]
    create_bd_port -dir O -type clk rf_clk_raw
    connect_bd_net [get_bd_pins rfdc_0/clk_dac0] [get_bd_ports rf_clk_raw]
    connect_bd_net [get_bd_pins bufg_rf/BUFG_O] [get_bd_pins rst_rf/slowest_sync_clk] \
        [get_bd_pins rfdc_0/m0_axis_aclk] [get_bd_pins rfdc_0/m1_axis_aclk] \
        [get_bd_pins rfdc_0/m2_axis_aclk] [get_bd_pins rfdc_0/m3_axis_aclk] \
        [get_bd_pins rfdc_0/s0_axis_aclk] [get_bd_pins rfdc_0/s1_axis_aclk] \
        [get_bd_pins rfdc_0/s2_axis_aclk] [get_bd_pins rfdc_0/s3_axis_aclk] \
        [get_bd_pins eng_0/rf_clk]
    connect_bd_net [get_bd_pins rst_rf/peripheral_aresetn] \
        [get_bd_pins rfdc_0/m0_axis_aresetn] [get_bd_pins rfdc_0/m1_axis_aresetn] \
        [get_bd_pins rfdc_0/m2_axis_aresetn] [get_bd_pins rfdc_0/m3_axis_aresetn] \
        [get_bd_pins rfdc_0/s0_axis_aresetn] [get_bd_pins rfdc_0/s1_axis_aresetn] \
        [get_bd_pins rfdc_0/s2_axis_aresetn] [get_bd_pins rfdc_0/s3_axis_aresetn] \
        [get_bd_pins eng_0/rf_rstn]

    connect_bd_intf_net [get_bd_intf_pins ps_0/M_AXI_HPM0_LPD] [get_bd_intf_pins smc_0/S00_AXI]
    connect_bd_intf_net [get_bd_intf_pins smc_0/M00_AXI] [get_bd_intf_pins rfdc_0/s_axi]
    connect_bd_intf_net [get_bd_intf_pins smc_0/M01_AXI] [get_bd_intf_pins eng_0/s_axi]

    # ALL 8 DAC AXIS channels wired from eng_0 -> rfdc_0 (Tiles 228..231, XS13..XS20)
    connect_bd_intf_net [get_bd_intf_pins eng_0/m_dac0] [get_bd_intf_pins rfdc_0/s00_axis]
    connect_bd_intf_net [get_bd_intf_pins eng_0/m_dac1] [get_bd_intf_pins rfdc_0/s02_axis]
    connect_bd_intf_net [get_bd_intf_pins eng_0/m_dac2] [get_bd_intf_pins rfdc_0/s10_axis]
    connect_bd_intf_net [get_bd_intf_pins eng_0/m_dac3] [get_bd_intf_pins rfdc_0/s12_axis]
    connect_bd_intf_net [get_bd_intf_pins eng_0/m_dac4] [get_bd_intf_pins rfdc_0/s20_axis]
    connect_bd_intf_net [get_bd_intf_pins eng_0/m_dac5] [get_bd_intf_pins rfdc_0/s22_axis]
    connect_bd_intf_net [get_bd_intf_pins eng_0/m_dac6] [get_bd_intf_pins rfdc_0/s30_axis]
    connect_bd_intf_net [get_bd_intf_pins eng_0/m_dac7] [get_bd_intf_pins rfdc_0/s32_axis]

    # ADC0/1 through eng_0, ADC2..7 exported directly
    connect_bd_intf_net [get_bd_intf_pins rfdc_0/m00_axis] [get_bd_intf_pins eng_0/s_adc0]
    connect_bd_intf_net [get_bd_intf_pins rfdc_0/m02_axis] [get_bd_intf_pins eng_0/s_adc1]
    connect_bd_net [get_bd_pins const_1_1/dout] \
        [get_bd_pins rfdc_0/m10_axis_tready] [get_bd_pins rfdc_0/m12_axis_tready] \
        [get_bd_pins rfdc_0/m20_axis_tready] [get_bd_pins rfdc_0/m22_axis_tready] \
        [get_bd_pins rfdc_0/m30_axis_tready] [get_bd_pins rfdc_0/m32_axis_tready]

    make_bd_pins_external -name adc2_tdata  [get_bd_pins rfdc_0/m10_axis_tdata]
    make_bd_pins_external -name adc2_tvalid [get_bd_pins rfdc_0/m10_axis_tvalid]
    make_bd_pins_external -name adc3_tdata  [get_bd_pins rfdc_0/m12_axis_tdata]
    make_bd_pins_external -name adc3_tvalid [get_bd_pins rfdc_0/m12_axis_tvalid]
    make_bd_pins_external -name adc4_tdata  [get_bd_pins rfdc_0/m20_axis_tdata]
    make_bd_pins_external -name adc4_tvalid [get_bd_pins rfdc_0/m20_axis_tvalid]
    make_bd_pins_external -name adc5_tdata  [get_bd_pins rfdc_0/m22_axis_tdata]
    make_bd_pins_external -name adc5_tvalid [get_bd_pins rfdc_0/m22_axis_tvalid]
    make_bd_pins_external -name adc6_tdata  [get_bd_pins rfdc_0/m30_axis_tdata]
    make_bd_pins_external -name adc6_tvalid [get_bd_pins rfdc_0/m30_axis_tvalid]
    make_bd_pins_external -name adc7_tdata  [get_bd_pins rfdc_0/m32_axis_tdata]
    make_bd_pins_external -name adc7_tvalid [get_bd_pins rfdc_0/m32_axis_tvalid]

    # ALL 8 ADC + ALL 8 DAC analog RF ports
    foreach intf {adc1_clk dac2_clk sysref_in vin0_01 vin0_23 vin1_01 vin1_23 vin2_01 vin2_23 vin3_01 vin3_23 vout00 vout02 vout10 vout12 vout20 vout22 vout30 vout32} {
        make_bd_intf_pins_external [get_bd_intf_pins rfdc_0/$intf]
    }
    make_bd_intf_pins_external -name lmk_sync [get_bd_intf_pins ps_0/GPIO_0]
    make_bd_pins_external -name clk_main_sel   [get_bd_pins eng_0/clk_main_sel]
    make_bd_pins_external -name led_dac_active [get_bd_pins eng_0/led_dac_active]
    make_bd_pins_external -name led_cap_done   [get_bd_pins eng_0/led_cap_done]

    foreach pin {rf_clk_out rf_rstn_out adc0_tdata_out adc0_tvalid_out adc1_tdata_out adc1_tvalid_out r3_tx_en_out r3_dsp_rst_out r3_cfg_epoch_out window_limit_out r4_ch_mask_out r4_ext_pps_en_out r4_ext_clk_lock_out r4_dst_ku5p_out cfg_we_out cfg_ch_sel_out cfg_lane_out cfg_slot_out cfg_bin_out cfg_step_out r3_tx_pkts_in r3_fifo_drops_in cmac_stat_in cmac_tx_udp_in r4_pps_sec_in status_tx_clk align_lost_sticky_in align_lost_cnt_in fault_first_sidx_in fault_sidx_valid_in dp_reset_in rx_fec_corr_in rx_fec_uncorr_in rx_diag_stat_in align_lost_max_cyc_in gt_eq_ctrl_out} {
        make_bd_pins_external -name $pin [get_bd_pins eng_0/$pin]
    }

    assign_bd_address -offset 0x80000000 -range 0x00040000 -target_address_space [get_bd_addr_spaces ps_0/Data] [get_bd_addr_segs rfdc_0/s_axi/Reg]
    assign_bd_address -offset 0x80080000 -range 0x00080000 -target_address_space [get_bd_addr_spaces ps_0/Data] [get_bd_addr_segs eng_0/s_axi/reg0]

    validate_bd_design
    save_bd_design

    set wrapper [make_wrapper -files [get_files t510_rfdc_r4_8t8r_bd.bd] -top]
    add_files -norecurse $wrapper
    set_property top t510_board_r4_8t8r_top [get_filesets sources_1]
    update_compile_order -fileset sources_1
    generate_target all [get_files t510_rfdc_r4_8t8r_bd.bd]

    set synth_rom_dir [file join $build project t510_r4_8t8r.runs synth_1 rtl r3_rom]
    file mkdir $synth_rom_dir
    foreach f [glob [file join $source rtl r3_rom *.mem]] {
        file copy -force $f $synth_rom_dir
    }

    set t_cmac0 [clock seconds]
    log_ts "Stage 1a: CMAC OOC synthesis"
    launch_runs t510_cmac_rsfec_synth_1 -jobs 8
    wait_on_run t510_cmac_rsfec_synth_1
    log_ts "Stage 1a done in [expr {[clock seconds] - $t_cmac0}] s"

    set t_syn0 [clock seconds]
    log_ts "Stage 1b: Top-level synthesis (GATED_CLOCK_CONVERSION=auto)"
    set_property STEPS.SYNTH_DESIGN.ARGS.GATED_CLOCK_CONVERSION auto [get_runs synth_1]
    launch_runs synth_1 -jobs 8
    wait_on_run synth_1
    if {![string match *synth_design*Complete* [get_property STATUS [get_runs synth_1]]]} {
        error "synth_1 failed: [get_property STATUS [get_runs synth_1]]"
    }
    log_ts "Stage 1b done in [expr {[clock seconds] - $t_syn0}] s"

    # Post-synthesis mid-check (clocks, CDC, utilization, timing)
    open_run synth_1
    report_utilization    -file [file join $rpt_dir synth_utilization.rpt]
    report_clocks         -file [file join $rpt_dir synth_clocks.rpt]
    report_cdc            -file [file join $rpt_dir synth_cdc.rpt]
    report_timing_summary -file [file join $rpt_dir synth_timing.rpt]
    write_checkpoint -force [file join $dcp_dir post_synth.dcp]
    close_design
    log_ts "Post-synth reports & checkpoint saved"
} else {
    open_project $xpr_path
}

if {$stage eq "synth"} {
    log_ts "Stopping after synth stage as requested (total [expr {[clock seconds] - $t_start}] s)"
    close_project
    exit 0
}

# Stage 2: Implementation up to place_design (mid-check per A1 Vivado plan)
if {$stage eq "place" || $stage eq "all"} {
    set t_pl0 [clock seconds]
    log_ts "Stage 2: opt_design + power_opt_design + place_design (mid-check)"
    set_property STEPS.OPT_DESIGN.ARGS.DIRECTIVE Explore [get_runs impl_1]
    set_property STEPS.POWER_OPT_DESIGN.IS_ENABLED true [get_runs impl_1]
    set_property STEPS.PLACE_DESIGN.ARGS.DIRECTIVE Explore [get_runs impl_1]
    set_property STEPS.PHYS_OPT_DESIGN.IS_ENABLED true [get_runs impl_1]
    set_property STEPS.PHYS_OPT_DESIGN.ARGS.DIRECTIVE Explore [get_runs impl_1]
    set_property STEPS.ROUTE_DESIGN.ARGS.DIRECTIVE Explore [get_runs impl_1]
    launch_runs impl_1 -to_step place_design -jobs 8
    wait_on_run impl_1
    set pl_dcp [file join $build project t510_r4_8t8r.runs impl_1 t510_board_r4_8t8r_top_placed.dcp]
    set pl_st [get_property STATUS [get_runs impl_1]]
    if {![file exists $pl_dcp] || [string match *ERROR* $pl_st] || [string match *Failed* $pl_st]} {
        error "impl_1 place_design failed: $pl_st"
    }
    log_ts "Stage 2 (to place_design) done in [expr {[clock seconds] - $t_pl0}] s"

    open_checkpoint [file join $build project t510_r4_8t8r.runs impl_1 t510_board_r4_8t8r_top_placed.dcp]
    report_timing_summary -file [file join $rpt_dir placed_timing.rpt]
    report_design_analysis -congestion -file [file join $rpt_dir placed_congestion.rpt]
    file copy -force [file join $build project t510_r4_8t8r.runs impl_1 t510_board_r4_8t8r_top_placed.dcp] [file join $dcp_dir post_place.dcp]
    close_design
    log_ts "Post-place reports & checkpoint saved"
}

if {$stage eq "place"} {
    log_ts "Stopping after place_design mid-check as requested (total [expr {[clock seconds] - $t_start}] s)"
    close_project
    exit 0
}

# Stage 3: Continue from place_design -> phys_opt_design -> route_design -> closure -> signoff -> bitstream
set t_rt0 [clock seconds]
log_ts "Stage 3: phys_opt_design + route_design"
launch_runs impl_1 -to_step route_design -jobs 8
wait_on_run impl_1
set rt_dcp [file join $build project t510_r4_8t8r.runs impl_1 t510_board_r4_8t8r_top_routed.dcp]
set rt_st [get_property STATUS [get_runs impl_1]]
if {![file exists $rt_dcp] || [string match *ERROR* $rt_st]} {
    error "impl_1 route_design failed: $rt_st"
}
log_ts "Stage 3 (phys_opt + route) done in [expr {[clock seconds] - $t_rt0}] s"

open_run impl_1

# Post-route setup/hold closure passes (identical sign-off bar to verified R4 LP)
set pre_slk [get_property SLACK [get_timing_paths -max_paths 1 -setup]]
if {$pre_slk ne "" && $pre_slk < 0.0} {
    log_ts "Post-route setup closure pass 1 (WNS=$pre_slk ns)"
    phys_opt_design -directive AggressiveExplore
    route_design -tns_cleanup
    set pre_slk [get_property SLACK [get_timing_paths -max_paths 1 -setup]]
    if {$pre_slk ne "" && $pre_slk < 0.0} {
        log_ts "Post-route setup closure pass 2 (WNS=$pre_slk ns)"
        phys_opt_design -placement_opt
        route_design -directive AggressiveExplore
        set pre_slk [get_property SLACK [get_timing_paths -max_paths 1 -setup]]
        if {$pre_slk ne "" && $pre_slk < 0.0} {
            log_ts "Post-route setup closure pass 3 (WNS=$pre_slk ns)"
            phys_opt_design -directive AggressiveFanoutOpt
            route_design -tns_cleanup
        }
    }
}

set pre_min_slk [get_property SLACK [get_timing_paths -max_paths 1 -hold]]
if {$pre_min_slk ne "" && $pre_min_slk < 0.0} {
    log_ts "Post-route hold closure pass (WHS=$pre_min_slk ns)"
    phys_opt_design -hold_fix
    route_design -directive Explore
}

write_checkpoint -force [file join $dcp_dir post_route.dcp]
report_timing_summary -file [file join $rpt_dir timing.rpt]
report_utilization    -file [file join $rpt_dir utilization.rpt]
report_power          -file [file join $rpt_dir power.rpt]
report_drc            -file [file join $rpt_dir drc.rpt]
report_cdc            -file [file join $rpt_dir cdc.rpt]
report_clocks         -file [file join $rpt_dir clocks.rpt]
report_io             -file [file join $rpt_dir io.rpt]
report_route_status   -file [file join $rpt_dir route_status.rpt]
report_cdc -details   -file [file join $rpt_dir cdc_details.rpt]
report_bus_skew       -file [file join $rpt_dir bus_skew.rpt]
check_timing -verbose -file [file join $rpt_dir check_timing.rpt]

set wns [get_property SLACK [get_timing_paths -max_paths 1 -setup]]
set whs [get_property SLACK [get_timing_paths -max_paths 1 -hold]]
log_ts "FINAL ROUTED TIMING: WNS=$wns ns, WHS=$whs ns"

if {$wns eq "" || $whs eq "" || $wns < 0.0 || $whs < 0.0} {
    log_ts "TIMING_STILL_NEGATIVE_SKIP_BITSTREAM (WNS=$wns, WHS=$whs)"
    close_design
    close_project
    exit 2
}

set t_bit0 [clock seconds]
set bit_path [file join $build t510_board_r4_8t8r_top.bit]
set xsa_path [file join $build t510_board_r4_8t8r_top.xsa]
write_bitstream -force $bit_path
log_ts "Bitstream written in [expr {[clock seconds] - $t_bit0}] s"
if {[catch {write_hw_platform -fixed -include_bit -force -file $xsa_path} xsa_error]} {
    log_ts "Optional XSA export failed: $xsa_error"
}
close_design
close_project
