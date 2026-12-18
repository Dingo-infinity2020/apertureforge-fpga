# Vivado 2025.1 Out-of-Context (OOC) Synthesis & 250 MHz Timing/Resource Check
# Target: FNIC-KU5P (xcku5p-ffvb676-1-i), af_phonon_dual_stream_top (2 x 128 ch @ 1.000 MS/s = 256 MS/s)
set repo_root [file normalize [file join [file dirname [info script]] ..]]
set out_dir [expr {[info exists ::env(AF_OOC_OUT_DIR)] ? $::env(AF_OOC_OUT_DIR) : "/home/dingjl/apertureforge/build/ooc-ku5p-phonon-dual-20261218-01"}]
file mkdir $out_dir

set_part xcku5p-ffvb676-1-i
read_verilog -sv [list \
    "$repo_root/rtl/af_phonon_proj_i32.sv" \
    "$repo_root/rtl/af_phonon_fir_i32.sv" \
    "$repo_root/rtl/af_phonon_trig_i32.sv" \
    "$repo_root/rtl/af_phonon_coinc.sv" \
    "$repo_root/rtl/af_phonon_unpack_i32.sv" \
    "$repo_root/rtl/af_phonon_dual_stream_top.sv" \
]

# 250 MHz clock constraint (4.000 ns)
set xdc_file "$out_dir/ooc_250mhz.xdc"
set fp [open $xdc_file w]
puts $fp "create_clock -name clk -period 4.000 \[get_ports clk\]"
close $fp
read_xdc $xdc_file

synth_design -top af_phonon_dual_stream_top -part xcku5p-ffvb676-1-i -mode out_of_context

report_utilization -file "$out_dir/util_ooc.rpt"
report_timing_summary -delay_type max -max_paths 10 -file "$out_dir/timing_ooc.rpt"
write_checkpoint -force "$out_dir/af_phonon_dual_stream_top_ooc.dcp"

puts "OOC_SYNTH_DONE: $out_dir"
exit 0
