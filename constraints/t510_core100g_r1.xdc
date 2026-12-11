# Stage R1 MicroPhase T510 (xczu47dr-ffve1156-2-i) 100GbE + ICD v1.2 Constraints (AF510001)
# Verified from ANTSDR_T510_Public.pdf + 0_pl_led.xdc + 4_qsfp28_test.zip

# PL 50 MHz system clock (Bank 89 HDGC, LVCMOS33)
set_property -dict {PACKAGE_PIN E10 IOSTANDARD LVCMOS33} [get_ports SYS_CLK]
create_clock -name board_sys_clk -period 20.000 [get_ports SYS_CLK]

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

# Explicit CDC bounds
set_max_delay -datapath_only 3.000 -from [get_cells snap_data_tx_reg*] -to [get_cells snap_data_sys_reg*]
set_max_delay -datapath_only 3.000 -from [get_cells {vio_cmd_r_reg[*] snap_req_sys_reg}] -to [get_cells {ctrl_m1_reg[*] snap_req_m1_reg}]
set_max_delay -datapath_only 5.000 -from [get_cells {snap_ack_tx_reg}] -to [get_cells {snap_ack_m1_reg}]
set_max_delay -datapath_only 5.000 -from [get_cells {live_tx_reg[*]}] -to [get_cells {live_m1_reg[*]}]
set_false_path -to [get_cells {pg_m1_reg[*]}]
