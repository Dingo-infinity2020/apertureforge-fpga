# Stage R3 MicroPhase T510 (xczu47dr-ffve1156-2-i) RFDC + 1000-Res PFB/DDC + 100GbE Constraints (AF510003)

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

# Gray-code CDC bounds for Stage R3 ICD packer async FIFO (rf_clk 384 MHz <-> txusrclk2 322.265625 MHz)
set p_wsrc [get_cells -hier -regexp {.*u_pack/wr_gray_reg\[[0-9]+\]}]
set p_wdst [get_cells -hier -regexp {.*u_pack/wr_gray_s1_reg\[[0-9]+\]}]
set_max_delay -datapath_only 2.500 -from $p_wsrc -to $p_wdst
set_bus_skew 2.500 -from $p_wsrc -to $p_wdst

set p_rsrc [get_cells -hier -regexp {.*u_pack/rd_gray_reg\[[0-9]+\]}]
set p_rdst [get_cells -hier -regexp {.*u_pack/rd_gray_s1_reg\[[0-9]+\]}]
set_max_delay -datapath_only 2.500 -from $p_rsrc -to $p_rdst
set_bus_skew 2.500 -from $p_rsrc -to $p_rdst

# Control & Status 2-FF CDC bounds (s_axi_aclk <-> rf_clk / txusrclk2)
set_max_delay -datapath_only 4.000 -from [get_cells -hier -regexp {.*reg_ctrl_reg\[[0-4]\]}] -to [get_cells -hier -regexp {.*ctrl_m1_reg\[[0-4]\]}]
set_max_delay -datapath_only 4.000 -from [get_cells -hier -regexp {.*reg_ctrl_reg\[3\]}] -to [get_cells -hier -regexp {.*tx_en_m1_reg}]
set_max_delay -datapath_only 4.000 -from [get_cells -hier -regexp {.*reg_ctrl_reg\[[0-9]+\]}] -to [get_cells -hier -regexp {.*epoch_m1_reg\[[0-9]+\]}]
set_max_delay -datapath_only 4.000 -from [get_cells -hier -regexp {.*cfg_tog_axi_reg}] -to [get_cells -hier -regexp {.*cfg_t1_reg}]
set_max_delay -datapath_only 4.000 -from [get_cells -hier -regexp {.*(reg_cfg_addr|reg_cfg_step)_reg\[[0-9]+\]}] -to [get_cells -hier -regexp {.*cfg_(lane|slot|bin|step)_out_reg\[[0-9]+\]}]
set_max_delay -datapath_only 4.000 -from [get_cells -hier -regexp {.*cap_(busy|done)_rf_reg}] -to [get_cells -hier -regexp {.*st_m1_reg\[[0-1]\]}]
set_false_path -to [get_cells -hier -regexp {.*s_(pkts|drps|csta|cudp)_m1_reg\[[0-9]+\]}]

set_false_path -to [get_cells -hier -regexp {.*(en_rf_m1|rf_rst_m1)_reg}]
