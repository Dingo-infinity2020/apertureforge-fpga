if {![info exists ::env(XILINXD_LICENSE_FILE)]} {set ::env(XILINXD_LICENSE_FILE) ""}
set ::m4_ts_root [file normalize [file join [file dirname [info script]] ..]]
proc m4_ts_prepare {build} {
 if {[current_project -quiet] ne ""} {error "Owned project must be closed before preparing"}
 set ::m4_ts_build [file normalize $build]
 create_project m4_ts [file join $build project] -part xcku5p-ffvb676-1-i
 set_property XPM_LIBRARIES {XPM_MEMORY} [current_project]
 add_files [file join $::m4_ts_root rtl af_science_tile_stream.sv]
 add_files -fileset sim_1 [file join $::m4_ts_root sim tb_af_science_tile_stream.sv]
 set_property include_dirs [list [file join $build vectors]] [get_filesets sim_1]
 set_property top af_science_tile_stream [get_filesets sources_1]
 set_property top tb_af_science_tile_stream [get_filesets sim_1]
 set xdc [open [file join $build vectors clock.xdc] w]
 puts $xdc {create_clock -name clk -period 8.000 [get_ports clk]}
 close $xdc
 add_files -fileset constrs_1 [file join $build vectors clock.xdc]
 set_property -dict [list {STEPS.SYNTH_DESIGN.ARGS.MORE OPTIONS} {-mode out_of_context}] [get_runs synth_1]
 set_property xsim.elaborate.debug_level off [get_filesets sim_1]
 set_property xsim.simulate.runtime all [get_filesets sim_1]
 set_property xsim.simulate.log_all_signals false [get_filesets sim_1]
 update_compile_order -fileset sources_1
 launch_simulation -scripts_only
 set scripts [file join $build project m4_ts.sim sim_1 behav xsim]
 set f [open [file join $build job_spec.json] w]
 set bin [string map {\\ /} [file join $::env(XILINX_VIVADO) bin]]
 set license [string map {\\ /} $::env(XILINXD_LICENSE_FILE)]
 puts $f "{\"script_dir\":\"$scripts\",\"marker\":\"$build/vectors/tile_stream_pass.txt\",\"vivado_bin\":\"$bin\",\"license_file\":\"$license\",\"scope\":\"SCIENCE_TILE_STREAM\",\"expected\":{\"blocks\":10,\"flush\":1,\"missing_zero\":1,\"overlap\":1,\"backpressure\":1}}"
 close $f
}
