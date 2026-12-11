if {![info exists ::env(XILINXD_LICENSE_FILE)]} {set ::env(XILINXD_LICENSE_FILE) ""}
set ::m4_sf_root [file normalize [file join [file dirname [info script]] ..]]
proc m4_sf_prepare {build} {
 if {[current_project -quiet] ne ""} {error "Close own project first"}
 create_project m4_sf [file join $build project] -part xcku5p-ffvb676-1-i
 set_property XPM_LIBRARIES {XPM_MEMORY XPM_FIFO XPM_CDC} [current_project]
 foreach n {af_afp1_header_check af_packet_parser af_ring_control af_ring_store af_receive_core af_rx_ingress af_receive_pipeline af_science_reader af_science_tile_stream af_beam_l1 af_science_result_fifo af_l1_science_consumer} {add_files [file join $::m4_sf_root rtl $n.sv]}
 add_files -fileset sim_1 [file join $::m4_sf_root sim tb_af_m4_science_faults.sv]
 set_property top af_l1_science_consumer [get_filesets sources_1]
 set_property top tb_af_m4_science_faults [get_filesets sim_1]
 set_property include_dirs [list [file join $build vectors]] [get_filesets sim_1]
 set_property xsim.elaborate.debug_level off [get_filesets sim_1]
 set_property xsim.simulate.runtime all [get_filesets sim_1]
 set_property xsim.simulate.log_all_signals false [get_filesets sim_1]
 update_compile_order -fileset sources_1
 launch_simulation -scripts_only
 set scripts [file join $build project m4_sf.sim sim_1 behav xsim]
 set f [open [file join $build job_spec.json] w];set bin [string map {\\ /} [file join $::env(XILINX_VIVADO) bin]];set lic [string map {\\ /} $::env(XILINXD_LICENSE_FILE)]
 puts $f "{\"script_dir\":\"$scripts\",\"marker\":\"$build/vectors/science_faults_pass.txt\",\"vivado_bin\":\"$bin\",\"license_file\":\"$lic\",\"scope\":\"REAL_RECEIVER_SCIENCE_FAULTS\",\"expected\":{\"frames\":16,\"config_flush\":1,\"all_missing\":1}}";close $f
}
