set build_dir [file normalize [lindex $argv 0]]
set mode      [lindex $argv 1]
set hex_cmd   [expr {[llength $argv] >= 3 ? [lindex $argv 2] : ""}]

set target_url "localhost:3146/xilinx_tcf/Digilent/210279736335A"
set bit_file   [file join $build_dir t510_board_core100g_r1.bit]
set ltx_file   [file join $build_dir t510_board_core100g_r1.ltx]

open_hw_manager
connect_hw_server -url localhost:3146 -allow_non_jtag
open_hw_target $target_url

set dev [get_hw_devices xczu47dr_0]
current_hw_device $dev
set_property PROBES.FILE $ltx_file $dev
set_property FULL_PROBES.FILE $ltx_file $dev

if {$mode eq "program"} {
    set_property PROGRAM.FILE $bit_file $dev
    program_hw_devices $dev
    after 1500
}

refresh_hw_device $dev
set vio [lindex [get_hw_vios -of_objects $dev] 0]
set_property INPUT_VALUE_RADIX HEX [get_hw_probes -of_objects $vio -filter {TYPE==vio_input}]
set_property OUTPUT_VALUE_RADIX HEX [get_hw_probes -of_objects $vio -filter {TYPE==vio_output}]
set p_out [lindex [get_hw_probes -of_objects $vio -filter {TYPE==vio_output}] 0]

if {$mode eq "set_cmd" && $hex_cmd ne ""} {
    set_property OUTPUT_VALUE $hex_cmd $p_out
    commit_hw_vio $p_out
    after 300
}

refresh_hw_vio $vio
foreach p [get_hw_probes -of_objects $vio -filter {TYPE==vio_input}] {
    puts "PROBE [get_property NAME $p] = 0x[get_property INPUT_VALUE $p]"
}
puts "VIO_CMD [get_property NAME $p_out] = 0x[get_property OUTPUT_VALUE $p_out]"

close_hw_target $target_url
close_hw_manager
exit
