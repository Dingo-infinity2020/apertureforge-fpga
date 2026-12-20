# ApertureForge Phonon Track (Phase 2.1, AF510020):
# MicroPhase T510 (xczu47dr-ffve1156-2-i) 2T2R 2-Line x 128-Resonator @ 1.000 MS/s + 100GbE Constraints

# PL 50 MHz system clock (Bank 89 HDGC, LVCMOS33)
set_property -dict {PACKAGE_PIN E10 IOSTANDARD LVCMOS33} [get_ports SYS_CLK]
create_clock -name board_sys_clk -period 20.000 [get_ports SYS_CLK]

# LMK04828 clock select & sync
set_property -dict {PACKAGE_PIN K11 IOSTANDARD LVCMOS33} [get_ports clk_main_sel]
set_property -dict {PACKAGE_PIN C9  IOSTANDARD LVCMOS33} [get_ports {lmk_sync_tri_io[0]}]
set_false_path -to   [get_ports {clk_main_sel}]
set_false_path -to   [get_ports {lmk_sync_tri_io[0]}]
set_false_path -from [get_ports {lmk_sync_tri_io[0]}]

# Status LEDs (Bank 89, LVCMOS33)
set_property -dict {PACKAGE_PIN A10 IOSTANDARD LVCMOS33} [get_ports {led[0]}]
set_property -dict {PACKAGE_PIN A9  IOSTANDARD LVCMOS33} [get_ports {led[1]}]
set_property -dict {PACKAGE_PIN G10 IOSTANDARD LVCMOS33} [get_ports {led[2]}]
set_property -dict {PACKAGE_PIN H10 IOSTANDARD LVCMOS33} [get_ports {led[3]}]
set_false_path -to [get_ports {led[*]}]

# QSFP0 sideband control & status (Bank 89, LVCMOS33)
set_property -dict {PACKAGE_PIN J12 IOSTANDARD LVCMOS33 SLEW SLOW DRIVE 8} [get_ports qsfp_0_modsell]
set_property -dict {PACKAGE_PIN J11 IOSTANDARD LVCMOS33 SLEW SLOW DRIVE 8} [get_ports qsfp_0_resetl]
set_property -dict {PACKAGE_PIN K12 IOSTANDARD LVCMOS33 SLEW SLOW DRIVE 8} [get_ports qsfp_0_lpmode]
set_property -dict {PACKAGE_PIN K10 IOSTANDARD LVCMOS33 PULLUP true}       [get_ports qsfp_0_modprsl]
set_property -dict {PACKAGE_PIN H11 IOSTANDARD LVCMOS33 PULLUP true}       [get_ports qsfp_0_intl]
set_false_path -from [get_ports {qsfp_0_modprsl qsfp_0_intl}]
set_false_path -to   [get_ports {qsfp_0_modsell qsfp_0_resetl qsfp_0_lpmode}]

# QSFP0 Bank 128 reference clock (156.25 MHz OSC -> M28/M29, MGTREFCLK0_128)
set_property PACKAGE_PIN M28 [get_ports gt_ref_clk_p]
set_property PACKAGE_PIN M29 [get_ports gt_ref_clk_n]

# Gray-code CDC bounds for rf_clk frequency meter
set rf_src [get_cells -hier -regexp {.*meter_rfclk/gray_reg\[[0-9]+\]}]
set rf_dst [get_cells -hier -regexp {.*meter_rfclk/sync1_reg\[[0-9]+\]}]
set_max_delay -datapath_only 2.500 -from $rf_src -to $rf_dst
set_bus_skew 2.500 -from $rf_src -to $rf_dst

# Gray-code CDC bounds for u_phonon_2line/u_pack_l0 & u_pack_l1 (rf_clk 384 MHz <-> txusrclk2 322.265625 MHz)
set r0_src [get_cells -hier -regexp {.*u_phonon_2line/u_pack_l0/rd_gray_reg\[[0-9]+\]}]
set r0_dst [get_cells -hier -regexp {.*u_phonon_2line/u_pack_l0/rd_gray_s1_reg\[[0-9]+\]}]
set_max_delay -datapath_only 2.500 -from $r0_src -to $r0_dst
set_bus_skew 2.500 -from $r0_src -to $r0_dst

set wp0_src [get_cells -hier -regexp {.*u_phonon_2line/u_pack_l0/wr_pkt_gray_reg\[[0-9]+\]}]
set wp0_dst [get_cells -hier -regexp {.*u_phonon_2line/u_pack_l0/wr_pkt_s1_reg\[[0-9]+\]}]
set_max_delay -datapath_only 2.500 -from $wp0_src -to $wp0_dst
set_bus_skew 2.500 -from $wp0_src -to $wp0_dst

set rp0_src [get_cells -hier -regexp {.*u_phonon_2line/u_pack_l0/rd_pkt_gray_reg\[[0-9]+\]}]
set rp0_dst [get_cells -hier -regexp {.*u_phonon_2line/u_pack_l0/rd_pkt_s1_reg\[[0-9]+\]}]
set_max_delay -datapath_only 2.500 -from $rp0_src -to $rp0_dst
set_bus_skew 2.500 -from $rp0_src -to $rp0_dst

set r1_src [get_cells -hier -regexp {.*u_phonon_2line/u_pack_l1/rd_gray_reg\[[0-9]+\]}]
set r1_dst [get_cells -hier -regexp {.*u_phonon_2line/u_pack_l1/rd_gray_s1_reg\[[0-9]+\]}]
set_max_delay -datapath_only 2.500 -from $r1_src -to $r1_dst
set_bus_skew 2.500 -from $r1_src -to $r1_dst

set wp1_src [get_cells -hier -regexp {.*u_phonon_2line/u_pack_l1/wr_pkt_gray_reg\[[0-9]+\]}]
set wp1_dst [get_cells -hier -regexp {.*u_phonon_2line/u_pack_l1/wr_pkt_s1_reg\[[0-9]+\]}]
set_max_delay -datapath_only 2.500 -from $wp1_src -to $wp1_dst
set_bus_skew 2.500 -from $wp1_src -to $wp1_dst

set rp1_src [get_cells -hier -regexp {.*u_phonon_2line/u_pack_l1/rd_pkt_gray_reg\[[0-9]+\]}]
set rp1_dst [get_cells -hier -regexp {.*u_phonon_2line/u_pack_l1/rd_pkt_s1_reg\[[0-9]+\]}]
set_max_delay -datapath_only 2.500 -from $rp1_src -to $rp1_dst
set_bus_skew 2.500 -from $rp1_src -to $rp1_dst

set_max_delay -datapath_only 3.103 -from [get_cells -hier -regexp {.*u_phonon_2line/u_pack_l[01]/desc_mem_reg.*}] -to [get_cells -hier -regexp {.*u_phonon_2line/u_pack_l[01]/(m_axis_tdata|cur_nbeats|m_payload_bytes)_reg.*}]

set_false_path -to [get_cells -hier -regexp {.*u_phonon_2line/u_pack_l[01]/drop_tog_m1_reg}]
set_false_path -to [get_cells -hier -regexp {.*u_phonon_2line/(rst_req_m1|tx_en_rf_m1)_reg}]

# Control & Status 2-FF and Toggle-Handshake CDC bounds (s_axi_aclk <-> rf_clk / txusrclk2)
set_max_delay -datapath_only 4.000 -from [get_cells -hier -regexp {.*reg_ctrl_reg\[[0-6]\]}] -to [get_cells -hier -regexp {.*ctrl_m1_reg\[[0-4]\]}]
set_max_delay -datapath_only 4.000 -from [get_cells -hier -regexp {.*reg_ctrl_reg\[3\]}] -to [get_cells -hier -regexp {.*tx_en_m1_reg}]
set_max_delay -datapath_only 4.000 -from [get_cells -hier -regexp {.*reg_ctrl_reg\[5\]}] -to [get_cells -hier -regexp {.*ext_pps_m1_reg}]
set_max_delay -datapath_only 4.000 -from [get_cells -hier -regexp {.*reg_ctrl_reg\[6\]}] -to [get_cells -hier -regexp {.*ext_clk_m1_reg}]
set_max_delay -datapath_only 4.000 -from [get_cells -hier -regexp {.*reg_ctrl_reg\[7\]}] -to [get_cells -hier -regexp {.*dst_ku5p_m1_reg}]
set_max_delay -datapath_only 4.000 -from [get_cells -hier -regexp {.*(reg_ctrl|reg_cfg_epoch)_reg\[[0-9]+\]}] -to [get_cells -hier -regexp {.*epoch_m1_reg\[[0-9]+\]}]
set_max_delay -datapath_only 4.000 -from [get_cells -hier -regexp {.*cfg_tog_axi_reg}] -to [get_cells -hier -regexp {.*cfg_t1_reg}]
set_max_delay -datapath_only 4.000 -from [get_cells -hier -regexp {.*(reg_cfg_addr|reg_cfg_step)_reg\[[0-9]+\]}] -to [get_cells -hier -regexp {.*cfg_(ch_sel|lane|slot|bin|step)_out_reg\[[0-9]+\]}]
set_max_delay -datapath_only 4.000 -from [get_cells -hier -regexp {.*pulse_tog_axi_reg}] -to [get_cells -hier -regexp {.*pcfg_t1_reg}]
set_max_delay -datapath_only 4.000 -from [get_cells -hier -regexp {.*reg_pulse_(ctrl|period|t0_l0|t0_l1|gain)_reg\[[0-9]+\]}] -to [get_clocks -of [get_nets rf_clk]]
set_max_delay -datapath_only 4.000 -from [get_cells -hier -regexp {.*cap_(busy|done)_rf_reg}] -to [get_cells -hier -regexp {.*st_m1_reg\[[0-1]\]}]
set_max_delay -datapath_only 4.000 -from [get_cells -hier -regexp {.*tx_snap_req_axi_reg}] -to [get_cells -hier -regexp {.*tx_snap_req_m1_reg}]
set_max_delay -datapath_only 4.000 -from [get_cells -hier -regexp {.*tx_snap_ack_tx_reg}] -to [get_cells -hier -regexp {.*tx_snap_ack_m1_reg}]
set_max_delay -datapath_only 4.000 -from [get_cells -hier -regexp {.*tx_snap_data_tx_reg\[[0-9]+\]}] -to [get_cells -hier -regexp {.*tx_snap_data_axi_reg\[[0-9]+\]}]
set_max_delay -datapath_only 4.000 -from [get_cells -hier -regexp {.*rf_snap_req_axi_reg}] -to [get_cells -hier -regexp {.*rf_snap_req_m1_reg}]
set_max_delay -datapath_only 4.000 -from [get_cells -hier -regexp {.*rf_snap_ack_rf_reg}] -to [get_cells -hier -regexp {.*rf_snap_ack_m1_reg}]
set_max_delay -datapath_only 4.000 -from [get_cells -hier -regexp {.*rf_snap_data_rf_reg\[[0-9]+\]}] -to [get_cells -hier -regexp {.*rf_snap_data_axi_reg\[[0-9]+\]}]

set_max_delay -datapath_only 4.000 -from [get_cells -hier -regexp {.*reg_ctrl_reg\[3\]}] -to [get_cells -hier -regexp {.*tx_en_rf_m1_reg}]
set_max_delay -datapath_only 4.000 -from [get_cells -hier -regexp {.*reg_ctrl_reg\[[0-9]+\]}] -to [get_cells -hier -regexp {.*ch_mask_rf_m1_reg\[[0-7]\]}]
