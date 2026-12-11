# M4-01 microtile prototype simulation / OOC synthesis.
set ::m4_mt_root [file normalize [file join [file dirname [info script]] ..]]
set ::m4_mt_build ""

proc m4_mt_prepare {build_dir} {
 global m4_mt_root m4_mt_build
 if {[current_project -quiet] ne ""} {error "Close owned project first"}
 set m4_mt_build [file normalize $build_dir]
 set src [string tolower [string map {\\ /} $m4_mt_root]]
 set dst [string tolower [string map {\\ /} $m4_mt_build]]
 if {$src eq $dst || [string first "$src/" "$dst/"]==0} {error "Build must be outside repository"}
 if {[file exists [file join $m4_mt_build project m4_microtile.xpr]]} {error "Use a fresh build directory"}
 file mkdir [file join $m4_mt_build vectors]
 file mkdir [file join $m4_mt_build reports]
 set f [open [file join $m4_mt_build vectors m4_microtile_config.svh] w]
 puts $f "`define M4_MICROTILE_PASS \"[string map {\\ /} [file join $m4_mt_build vectors m4_microtile_pass.txt]]\""
 close $f
 create_project m4_microtile [file join $m4_mt_build project] -part xcku5p-ffvb676-1-i
 set_property XPM_LIBRARIES {XPM_MEMORY} [current_project]
 add_files [file join $m4_mt_root rtl af_science_microtile.sv]
 add_files -fileset sim_1 [file join $m4_mt_root sim tb_af_science_microtile.sv]
 add_files -fileset constrs_1 [file join $m4_mt_root constraints m4_microtile_ooc.xdc]
 set_property include_dirs [list [file join $m4_mt_build vectors]] [get_filesets sim_1]
 set_property top af_science_microtile [get_filesets sources_1]
 set_property top tb_af_science_microtile [get_filesets sim_1]
 set_property xsim.simulate.runtime all [get_filesets sim_1]
 set_property -dict [list {STEPS.SYNTH_DESIGN.ARGS.MORE OPTIONS} {-mode out_of_context} STEPS.SYNTH_DESIGN.ARGS.DIRECTIVE RuntimeOptimized] [get_runs synth_1]
 update_compile_order -fileset sources_1
 puts "M4_MICROTILE_PREPARE_READY=$m4_mt_build"
}

proc m4_mt_simulate {} {
 global m4_mt_build
 set marker [file join $m4_mt_build vectors m4_microtile_pass.txt]
 if {[file exists $marker]} {file delete $marker}
 launch_simulation -mode behavioral
 if {![file exists $marker]} {error "No fresh microtile marker"}
 file copy -force $marker [file join $m4_mt_build vectors behavioral_simulation_pass.txt]
 close_sim
 puts M4_MICROTILE_SIM_ACCEPTED
}

proc m4_mt_start {} {
 global m4_mt_build
 if {![file exists [file join $m4_mt_build vectors behavioral_simulation_pass.txt]]} {error "SIM first"}
 launch_runs synth_1 -jobs 2
}

proc m4_mt_collect {run} {
 global m4_mt_build
 if {$run ni {synth_1 impl_1}} {error "Invalid run"}
 set r [get_runs $run]
 if {[get_property PROGRESS $r] ne "100%" || [string match *ERROR* [get_property STATUS $r]]} {error "Run incomplete"}
 open_run $run
 if {[llength [get_cells -hier -quiet -filter {IS_BLACKBOX==1 || REF_NAME =~ IBUF* || REF_NAME =~ OBUF*}]]} {error "Blackbox or physical I/O"}
 report_utilization -file [file join $m4_mt_build reports utilization_$run.rpt]
 report_timing_summary -report_unconstrained -file [file join $m4_mt_build reports timing_$run.rpt]
 if {$run eq "impl_1"} {
  report_route_status -file [file join $m4_mt_build reports route_status.rpt]
  report_drc -file [file join $m4_mt_build reports drc.rpt]
  report_cdc -file [file join $m4_mt_build reports cdc.rpt]
 }
 write_checkpoint [file join $m4_mt_build af_science_microtile_$run.dcp]
}
