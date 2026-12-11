# Program volatile SRAM with AF000008 (PCIe Gen3 x8 XDMA Smoke) and probe VIO.
# Zero Flash / Si5338 NVM writes; zero sudo required.
set bit [lindex $argv 0]
set ltx [lindex $argv 1]
set url [lindex $argv 2]

open_hw_manager
connect_hw_server -url $url -allow_non_jtag
open_hw_target
set dev [lindex [get_hw_devices xcku5p*] 0]
current_hw_device $dev

if {$bit ne "-"} {
    set_property PROGRAM.FILE $bit $dev
    set_property PROBES.FILE $ltx $dev
    set_property FULL_PROBES.FILE $ltx $dev
    program_hw_devices $dev
    after 1500
} else {
    set_property PROBES.FILE $ltx $dev
    set_property FULL_PROBES.FILE $ltx $dev
}
refresh_hw_device $dev
puts "USR_ACCESS=[get_property REGISTER.USR_ACCESS $dev]"

set vio [lindex [get_hw_vios] 0]
set_property INPUT_VALUE_RADIX HEX [get_hw_probes -of_objects $vio -filter {TYPE==vio_input}]

set probes [get_hw_probes -of_objects $vio -filter {TYPE==vio_input}]
foreach p $probes {
    puts "PROBE_NAME=[get_property NAME $p]"
}

for {set i 0} {$i < 5} {incr i} {
    refresh_hw_vio $vio
    set vals {}
    foreach p $probes {
        lappend vals "[get_property NAME $p]=0x[get_property INPUT_VALUE $p]"
    }
    puts "SAMPLE_$i [join $vals { }]"
    after 300
}

puts "AF_PCIE_XDMA_SMOKE_PROBE_COMPLETE"
close_hw_target
disconnect_hw_server
close_hw_manager
