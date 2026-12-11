# Authored subset: FNIC-KU5P Rev1.0 schematic PDF pages 2/3 and vendor PIN XDC.
# SYS_CLK: X1 100M_OSC, 1.8 V -> C6 -> FPGA AB21, BANK64 VCCO 1.8 V.
set_property PACKAGE_PIN AB21 [get_ports SYS_CLK]
set_property IOSTANDARD LVCMOS18 [get_ports SYS_CLK]
create_clock -name board_sys_clk -period 10.000 [get_ports SYS_CLK]
