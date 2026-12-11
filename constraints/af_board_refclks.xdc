# Explicit authored pin/clock/Gray constraints; no unsupported Tcl control flow in XDC.
set_property -dict {PACKAGE_PIN AB21 IOSTANDARD LVCMOS18} [get_ports SYS_CLK]
create_clock -name board_sys_clk -period 10.000 [get_ports SYS_CLK]
set_property PACKAGE_PIN K7 [get_ports {ref_p[0]}]
set_property PACKAGE_PIN K6 [get_ports {ref_n[0]}]
set_property LOC GTYE4_COMMON_X0Y3 [get_cells {observation/channels[0].ref_input}]
set_property BEL IBUFDS0_GTYE4 [get_cells {observation/channels[0].ref_input}]
create_clock -name ref0_input -period 2.000 [get_ports {ref_p[0]}]
create_generated_clock -name ref0_half -source [get_ports {ref_p[0]}] -divide_by 2 [get_pins {observation/channels[0].ref_input/ODIV2}]
create_generated_clock -name ref0_mon -source [get_pins {observation/channels[0].ref_input/ODIV2}] -divide_by 8 [get_pins {observation/channels[0].monitor_buf/O}]
set src0 [get_cells -hier -regexp {.*channels\[0\]\.meter/gray_reg\[[0-9]+\]}]
set dst0 [get_cells -hier -regexp {.*channels\[0\]\.meter/sync1_reg\[[0-9]+\]}]
set_max_delay -datapath_only 2.000 -from $src0 -to $dst0
set_bus_skew 2.000 -from $src0 -to $dst0
set_property PACKAGE_PIN P7 [get_ports {ref_p[1]}]
set_property PACKAGE_PIN P6 [get_ports {ref_n[1]}]
set_property LOC GTYE4_COMMON_X0Y2 [get_cells {observation/channels[1].ref_input}]
set_property BEL IBUFDS0_GTYE4 [get_cells {observation/channels[1].ref_input}]
create_clock -name ref1_input -period 2.000 [get_ports {ref_p[1]}]
create_generated_clock -name ref1_half -source [get_ports {ref_p[1]}] -divide_by 2 [get_pins {observation/channels[1].ref_input/ODIV2}]
create_generated_clock -name ref1_mon -source [get_pins {observation/channels[1].ref_input/ODIV2}] -divide_by 8 [get_pins {observation/channels[1].monitor_buf/O}]
set src1 [get_cells -hier -regexp {.*channels\[1\]\.meter/gray_reg\[[0-9]+\]}]
set dst1 [get_cells -hier -regexp {.*channels\[1\]\.meter/sync1_reg\[[0-9]+\]}]
set_max_delay -datapath_only 2.000 -from $src1 -to $dst1
set_bus_skew 2.000 -from $src1 -to $dst1
set_property PACKAGE_PIN V7 [get_ports {ref_p[2]}]
set_property PACKAGE_PIN V6 [get_ports {ref_n[2]}]
set_property LOC GTYE4_COMMON_X0Y1 [get_cells {observation/channels[2].ref_input}]
set_property BEL IBUFDS0_GTYE4 [get_cells {observation/channels[2].ref_input}]
create_clock -name ref2_input -period 2.000 [get_ports {ref_p[2]}]
create_generated_clock -name ref2_half -source [get_ports {ref_p[2]}] -divide_by 2 [get_pins {observation/channels[2].ref_input/ODIV2}]
create_generated_clock -name ref2_mon -source [get_pins {observation/channels[2].ref_input/ODIV2}] -divide_by 8 [get_pins {observation/channels[2].monitor_buf/O}]
set src2 [get_cells -hier -regexp {.*channels\[2\]\.meter/gray_reg\[[0-9]+\]}]
set dst2 [get_cells -hier -regexp {.*channels\[2\]\.meter/sync1_reg\[[0-9]+\]}]
set_max_delay -datapath_only 2.000 -from $src2 -to $dst2
set_bus_skew 2.000 -from $src2 -to $dst2
