# Core 1 + Core 2 Reusable 100GbE IPv4/UDP Base Constraints (AF000007, FNIC-KU5P xcku5p-ffvb676-1-i)
set_property -dict {PACKAGE_PIN AB21 IOSTANDARD LVCMOS18} [get_ports SYS_CLK]
create_clock -name board_sys_clk -period 10.000 [get_ports SYS_CLK]

# QSFP0 sideband control & status (from vendor 6_corrundum fpga.xdc, Bank 65 LVCMOS33)
set_property -dict {PACKAGE_PIN G10 IOSTANDARD LVCMOS33 SLEW SLOW DRIVE 8} [get_ports qsfp_0_modsell]
set_property -dict {PACKAGE_PIN G9  IOSTANDARD LVCMOS33 SLEW SLOW DRIVE 8} [get_ports qsfp_0_resetl]
set_property -dict {PACKAGE_PIN F9  IOSTANDARD LVCMOS33 SLEW SLOW DRIVE 8} [get_ports qsfp_0_lpmode]
set_property -dict {PACKAGE_PIN F10 IOSTANDARD LVCMOS33 PULLUP true}       [get_ports qsfp_0_modprsl]
set_property -dict {PACKAGE_PIN E11 IOSTANDARD LVCMOS33 PULLUP true}       [get_ports qsfp_0_intl]
set_false_path -from [get_ports {qsfp_0_modprsl qsfp_0_intl}]
set_false_path -to   [get_ports {qsfp_0_modsell qsfp_0_resetl qsfp_0_lpmode}]

# QSFP0 Bank 227 reference clock (Si5338 CLK0 -> K7/K6, 161.1328125 MHz)
set_property PACKAGE_PIN K7 [get_ports gt_ref_clk_p]
set_property PACKAGE_PIN K6 [get_ports gt_ref_clk_n]
set_property LOC GTYE4_COMMON_X0Y3 [get_cells cmac/inst/IBUFDS_GTE4_GTREFCLK_INST]
set_property BEL IBUFDS0_GTYE4 [get_cells cmac/inst/IBUFDS_GTE4_GTREFCLK_INST]

# Explicit Gray-code CDC bounds for the 3 clock meters
set ref_src [get_cells -hier -regexp {.*meter_refclk/gray_reg\[[0-9]+\]}]
set ref_dst [get_cells -hier -regexp {.*meter_refclk/sync1_reg\[[0-9]+\]}]
set_max_delay -datapath_only 2.500 -from $ref_src -to $ref_dst
set_bus_skew 2.500 -from $ref_src -to $ref_dst

set txu_src [get_cells -hier -regexp {.*meter_txusr/gray_reg\[[0-9]+\]}]
set txu_dst [get_cells -hier -regexp {.*meter_txusr/sync1_reg\[[0-9]+\]}]
set_max_delay -datapath_only 2.500 -from $txu_src -to $txu_dst
set_bus_skew 2.500 -from $txu_src -to $txu_dst

set rxu_src [get_cells -hier -regexp {.*meter_rxusr/gray_reg\[[0-9]+\]}]
set rxu_dst [get_cells -hier -regexp {.*meter_rxusr/sync1_reg\[[0-9]+\]}]
set_max_delay -datapath_only 2.500 -from $rxu_src -to $rxu_dst
set_bus_skew 2.500 -from $rxu_src -to $rxu_dst

# Explicit CDC bounds with mandatory -from and -to for -datapath_only
set_max_delay -datapath_only 3.000 -from [get_cells snap_data_tx_reg*] -to [get_cells snap_data_sys_reg*]
set_max_delay -datapath_only 3.000 -from [get_cells {vio_cmd_r_reg[*] snap_req_sys_reg}] -to [get_cells {ctrl_m1_reg[*] snap_req_m1_reg}]
set_max_delay -datapath_only 5.000 -from [get_cells {snap_ack_tx_reg}] -to [get_cells {snap_ack_m1_reg}]
set_max_delay -datapath_only 5.000 -from [get_cells {live_tx_reg[*]}] -to [get_cells {live_m1_reg[*]}]
set_false_path -to [get_cells {pg_m1_reg[*]}]
