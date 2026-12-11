# Independent packet generator/checker timing probe. No MAC or board operations.
set build [file dirname [file normalize [info script]]]
if {[version -short] ne "2025.1"} {error "Vivado 2025.1 required"}
set top [lindex $argv 0]
if {$top ni {af_core100g_test_tx af_core100g_test_rx}} {error "Unexpected test stream top"}
read_verilog -sv [file join $build source rtl af_core100g_test_stream.sv]
synth_design -top $top -mode out_of_context -part xcku5p-ffvb676-1-i
create_clock -period 3.1030303 -name axis_clk [get_ports clk]
report_utilization -file [file join $build $top-utilization.rpt]
report_timing_summary -report_unconstrained -file [file join $build $top-timing.rpt]
puts AF_CORE100G_STREAM_SYNTH_COMPLETE
