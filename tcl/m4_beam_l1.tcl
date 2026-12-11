if {![info exists ::env(XILINXD_LICENSE_FILE)]} {set ::env(XILINXD_LICENSE_FILE) ""}
set ::m4_bl_root [file normalize [file join [file dirname [info script]] ..]]
proc m4_bl_prepare {build} {
 if {[current_project -quiet] ne ""} {error "Close owned project first"}
 create_project m4_bl [file join $build project] -part xcku5p-ffvb676-1-i
 set_property XPM_LIBRARIES {XPM_MEMORY} [current_project]
 add_files [file join $::m4_bl_root rtl af_beam_l1.sv]
 add_files -fileset sim_1 [file join $::m4_bl_root sim tb_af_beam_l1.sv]
 set_property include_dirs [list [file join $build vectors]] [get_filesets sim_1]
 set_property top af_beam_l1 [get_filesets sources_1]
 set_property top tb_af_beam_l1 [get_filesets sim_1]
 set f [open [file join $build vectors clock.xdc] w];puts $f {create_clock -name clk -period 8.000 [get_ports clk]};close $f
 add_files -fileset constrs_1 [file join $build vectors clock.xdc]
 set_property -dict [list {STEPS.SYNTH_DESIGN.ARGS.MORE OPTIONS} {-mode out_of_context}] [get_runs synth_1]
 set_property xsim.elaborate.debug_level off [get_filesets sim_1]
 set_property xsim.simulate.runtime all [get_filesets sim_1]
 set_property xsim.simulate.log_all_signals false [get_filesets sim_1]
 update_compile_order -fileset sources_1
 launch_simulation -scripts_only
 set scripts [file join $build project m4_bl.sim sim_1 behav xsim]
 set f [open [file join $build job_spec.json] w]
 set bin [string map {\\ /} [file join $::env(XILINX_VIVADO) bin]]
 set license [string map {\\ /} $::env(XILINXD_LICENSE_FILE)]
 puts $f "{\"script_dir\":\"$scripts\",\"marker\":\"$build/vectors/beam_pass.txt\",\"vivado_bin\":\"$bin\",\"license_file\":\"$license\",\"scope\":\"BEAM_L1_EXACT\",\"expected\":{\"frames\":24,\"antennas\":1024,\"polarizations\":2}}"
 close $f
}
