# Stage R2 MicroPhase T510 (xczu47dr-ffve1156-2-i) RFDC Dual-Channel Loopback Constraints (AF510002)
set_property -dict {PACKAGE_PIN K11 IOSTANDARD LVCMOS33} [get_ports clk_main_sel]
set_property -dict {PACKAGE_PIN C9  IOSTANDARD LVCMOS33} [get_ports {lmk_sync_tri_io[0]}]
set_property -dict {PACKAGE_PIN A10 IOSTANDARD LVCMOS33} [get_ports led_dac_active]
set_property -dict {PACKAGE_PIN A9  IOSTANDARD LVCMOS33} [get_ports led_cap_done]

set_false_path -to   [get_ports {clk_main_sel led_dac_active led_cap_done}]
set_false_path -to   [get_ports {lmk_sync_tri_io[0]}]
set_false_path -from [get_ports {lmk_sync_tri_io[0]}]

# Gray-code CDC bounds for rf_clk frequency meter
set rf_src [get_cells -hier -regexp {.*meter_rfclk/gray_reg\[[0-9]+\]}]
set rf_dst [get_cells -hier -regexp {.*meter_rfclk/sync1_reg\[[0-9]+\]}]
set_max_delay -datapath_only 2.500 -from $rf_src -to $rf_dst
set_bus_skew 2.500 -from $rf_src -to $rf_dst

# Control & Status 2-FF CDC bounds
set_max_delay -datapath_only 4.000 -from [get_cells -hier -regexp {.*reg_ctrl_reg\[[0-2]\]}] -to [get_cells -hier -regexp {.*ctrl_m1_reg\[[0-2]\]}]
set_max_delay -datapath_only 4.000 -from [get_cells -hier -regexp {.*cap_(busy|done)_rf_reg}] -to [get_cells -hier -regexp {.*st_m1_reg\[[0-1]\]}]
