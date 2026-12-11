# ApertureForge Stage B6 Exp 4: Real-Routed OOC Scaling Characterization of af_kids_core
# Usage: vivado -mode batch -source tcl/kids_core_ooc_scale.tcl -tclargs <repo_dir> <out_dir> <n_chans> <ram_style>

if {$argc < 4} {
    puts "ERROR: Usage: kids_core_ooc_scale.tcl <repo_dir> <out_dir> <n_chans> <ram_style>"
    exit 1
}

set repo_dir  [lindex $argv 0]
set out_dir   [lindex $argv 1]
set n_chans   [lindex $argv 2]
set ram_style [lindex $argv 3]
set use_uram  [expr {$ram_style eq "ultra" ? 1 : 0}]
set part      "xcku5p-ffvb676-1-i"

file mkdir $out_dir
set_param general.maxThreads 16

read_verilog -sv [list \
    "$repo_dir/rtl/af_kids_unpack.sv" \
    "$repo_dir/rtl/af_kids_proj.sv" \
    "$repo_dir/rtl/af_kids_fir.sv" \
    "$repo_dir/rtl/af_kids_trig.sv" \
    "$repo_dir/rtl/af_kids_core.sv" \
]

# Create 250 MHz (4.000 ns) OOC clock constraint
set xdc_path "$out_dir/ooc_250mhz.xdc"
set fh [open $xdc_path "w"]
puts $fh "create_clock -name clk -period 4.000 \[get_ports clk\]"
close $fh
read_xdc -mode out_of_context $xdc_path

puts "=== \[AF_SCALE\] synth_design N_CHANS=$n_chans RAM_STYLE=$ram_style USE_URAM=$use_uram ==="
synth_design \
    -top af_kids_core \
    -part $part \
    -mode out_of_context \
    -generic N_CHANS=$n_chans \
    -generic USE_URAM=$use_uram

report_utilization -file "$out_dir/post_synth_util.rpt"
report_utilization -hierarchical -hierarchical_depth 2 -file "$out_dir/post_synth_util_hier.rpt"

puts "=== \[AF_SCALE\] opt_design / place_design / route_design ==="
opt_design
place_design
phys_opt_design
route_design

report_utilization -file "$out_dir/post_route_util.rpt"
report_utilization -hierarchical -hierarchical_depth 2 -file "$out_dir/post_route_util_hier.rpt"
report_timing_summary -delay_type min_max -max_paths 10 -file "$out_dir/post_route_timing.rpt"
report_drc -file "$out_dir/post_route_drc.rpt"

set wns [get_property SLACK [lindex [get_timing_paths -max_paths 1 -nworst 1 -setup] 0]]
set whs [get_property SLACK [lindex [get_timing_paths -max_paths 1 -nworst 1 -hold] 0]]
set sf [open "$out_dir/timing_slack.txt" "w"]
puts $sf "N_CHANS=$n_chans"
puts $sf "RAM_STYLE=$ram_style"
puts $sf "USE_URAM=$use_uram"
puts $sf "WNS=$wns"
puts $sf "WHS=$whs"
close $sf

puts "=== \[AF_SCALE_DONE\] N_CHANS=$n_chans RAM_STYLE=$ram_style WNS=$wns WHS=$whs ==="
exit 0
