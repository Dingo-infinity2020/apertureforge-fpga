set_param general.maxThreads 16

set repo [file normalize [lindex $argv 0]]
set out_dir [file normalize [lindex $argv 1]]
file mkdir $out_dir

create_project -in_memory -part xczu47dr-ffve1156-2-i

read_verilog -sv [file join $repo rtl/t510_ddc_fast128.sv]
read_verilog -sv [file join $repo rtl/t510_fast128_packer.sv]
read_verilog -sv [file join $repo rtl/t510_phonon_2line_top.sv]

set xdc_file [file join $out_dir ooc_clocks.xdc]
set fh [open $xdc_file w]
puts $fh "create_clock -name rf_clk -period 2.604 \[get_ports rf_clk\]"
puts $fh "create_clock -name tx_clk -period 3.103 \[get_ports tx_clk\]"
puts $fh "set_clock_groups -asynchronous -group \[get_clocks rf_clk\] -group \[get_clocks tx_clk\]"
close $fh
read_xdc $xdc_file

# Pass absolute ROM_DIR so Vivado finds rtl/r3_rom/*.mem regardless of cwd
set rom_dir [file join $repo rtl/r3_rom]
synth_design -top t510_phonon_2line_top -part xczu47dr-ffve1156-2-i -mode out_of_context -generic ROM_DIR=$rom_dir

report_utilization -file [file join $out_dir util_ooc.rpt]
report_utilization -hierarchical -hierarchical_depth 3 -file [file join $out_dir util_hier_ooc.rpt]
report_timing_summary -delay_type max -report_unconstrained -max_paths 10 -file [file join $out_dir timing_ooc.rpt]
report_clock_utilization -file [file join $out_dir clock_ooc.rpt]

puts "OOC_SYNTH_DONE: $out_dir"
exit 0
