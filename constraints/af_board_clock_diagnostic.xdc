# Board schematic sheets 05 and 13. Slow asynchronous open-drain bus.
set_property -dict {PACKAGE_PIN F14 IOSTANDARD LVCMOS33 DRIVE 4 SLEW SLOW} [get_ports SI5338_SCL]
set_property -dict {PACKAGE_PIN F13 IOSTANDARD LVCMOS33 DRIVE 4 SLEW SLOW} [get_ports SI5338_SDA]
set_property -dict {PACKAGE_PIN D13 IOSTANDARD LVCMOS33} [get_ports CLK_SEL]
set_false_path -from [get_ports SI5338_SCL] -to [get_pins reader/scl_meta_reg/D]
set_false_path -from [get_ports SI5338_SDA] -to [get_pins reader/sda_meta_reg/D]
set_false_path -from [get_ports CLK_SEL] -to [get_pins select_meta_reg/D]
