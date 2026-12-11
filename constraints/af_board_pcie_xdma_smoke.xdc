# ApertureForge PCIe Gen3 x8 XDMA Smoke Constraints (AF000008, FNIC-KU5P xcku5p-ffvb676-1-i)
# Pinout verified against vendor/fnic-ku5p-demo-20261209/.../6_corrundum/.../fpga.xdc and Vivado package pins.

set_property -dict {PACKAGE_PIN AB21 IOSTANDARD LVCMOS18} [get_ports SYS_CLK]
create_clock -name board_sys_clk -period 10.000 [get_ports SYS_CLK]

# PCIe 100 MHz RefClk (MGTREFCLK0P/N_224) & Dedicated PERSTN0 (IO_T3U_N12_PERSTN0_65)
set_property PACKAGE_PIN AB7 [get_ports pcie_refclk_p]
set_property PACKAGE_PIN AB6 [get_ports pcie_refclk_n]
create_clock -name pcie_refclk -period 10.000 [get_ports pcie_refclk_p]

set_property -dict {PACKAGE_PIN T19 IOSTANDARD LVCMOS12 PULLUP true} [get_ports pcie_reset_n]
set_false_path -from [get_ports pcie_reset_n]

# PCIe Gen3 x8 lanes (Bank 225 X0Y7..X0Y4 + Bank 224 X0Y3..X0Y0, lane_order=Top)
set_property PACKAGE_PIN P2  [get_ports {pcie_rx_p[0]}]
set_property PACKAGE_PIN P1  [get_ports {pcie_rx_n[0]}]
set_property PACKAGE_PIN R5  [get_ports {pcie_tx_p[0]}]
set_property PACKAGE_PIN R4  [get_ports {pcie_tx_n[0]}]

set_property PACKAGE_PIN T2  [get_ports {pcie_rx_p[1]}]
set_property PACKAGE_PIN T1  [get_ports {pcie_rx_n[1]}]
set_property PACKAGE_PIN U5  [get_ports {pcie_tx_p[1]}]
set_property PACKAGE_PIN U4  [get_ports {pcie_tx_n[1]}]

set_property PACKAGE_PIN V2  [get_ports {pcie_rx_p[2]}]
set_property PACKAGE_PIN V1  [get_ports {pcie_rx_n[2]}]
set_property PACKAGE_PIN W5  [get_ports {pcie_tx_p[2]}]
set_property PACKAGE_PIN W4  [get_ports {pcie_tx_n[2]}]

set_property PACKAGE_PIN Y2  [get_ports {pcie_rx_p[3]}]
set_property PACKAGE_PIN Y1  [get_ports {pcie_rx_n[3]}]
set_property PACKAGE_PIN AA5 [get_ports {pcie_tx_p[3]}]
set_property PACKAGE_PIN AA4 [get_ports {pcie_tx_n[3]}]

set_property PACKAGE_PIN AB2 [get_ports {pcie_rx_p[4]}]
set_property PACKAGE_PIN AB1 [get_ports {pcie_rx_n[4]}]
set_property PACKAGE_PIN AC5 [get_ports {pcie_tx_p[4]}]
set_property PACKAGE_PIN AC4 [get_ports {pcie_tx_n[4]}]

set_property PACKAGE_PIN AD2 [get_ports {pcie_rx_p[5]}]
set_property PACKAGE_PIN AD1 [get_ports {pcie_rx_n[5]}]
set_property PACKAGE_PIN AD7 [get_ports {pcie_tx_p[5]}]
set_property PACKAGE_PIN AD6 [get_ports {pcie_tx_n[5]}]

set_property PACKAGE_PIN AE4 [get_ports {pcie_rx_p[6]}]
set_property PACKAGE_PIN AE3 [get_ports {pcie_rx_n[6]}]
set_property PACKAGE_PIN AE9 [get_ports {pcie_tx_p[6]}]
set_property PACKAGE_PIN AE8 [get_ports {pcie_tx_n[6]}]

set_property PACKAGE_PIN AF2 [get_ports {pcie_rx_p[7]}]
set_property PACKAGE_PIN AF1 [get_ports {pcie_rx_n[7]}]
set_property PACKAGE_PIN AF7 [get_ports {pcie_tx_p[7]}]
set_property PACKAGE_PIN AF6 [get_ports {pcie_tx_n[7]}]

# Explicit Gray-code CDC bounds for the axi_aclk meter
set ax_src [get_cells -hier -regexp {.*meter_axi_aclk/gray_reg\[[0-9]+\]}]
set ax_dst [get_cells -hier -regexp {.*meter_axi_aclk/sync1_reg\[[0-9]+\]}]
set_max_delay -datapath_only 3.500 -from $ax_src -to $ax_dst
set_bus_skew 3.500 -from $ax_src -to $ax_dst

# Explicit CDC bounds for snapshot & status
set_max_delay -datapath_only 3.500 -from [get_cells snap_beats_axi_reg*] -to [get_cells snap_beats_sys_reg*]
set_max_delay -datapath_only 3.500 -from [get_cells snap_req_sys_reg]    -to [get_cells snap_req_m1_reg]
set_max_delay -datapath_only 3.500 -from [get_cells snap_ack_axi_reg]    -to [get_cells snap_ack_m1_reg]
set_false_path -to [get_cells {stat_m1_reg[*]}]
