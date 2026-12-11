if {![info exists ::env(XILINXD_LICENSE_FILE)]} {set ::env(XILINXD_LICENSE_FILE) ""}
set ::m4_pt_root [file normalize [file join [file dirname [info script]] ..]]
proc m4_pt_prepare {build {mode tile}} {
 if {[current_project -quiet] ne ""} {error "Close owned project first"}
 create_project m4_pt [file join $build project] -part xcku5p-ffvb676-1-i
 set_property XPM_LIBRARIES {XPM_MEMORY} [current_project]
 foreach n {af_afp1_header_check af_packet_parser af_ring_control af_ring_store af_receive_core af_rx_ingress af_receive_pipeline af_science_reader af_science_tile_stream} {add_files [file join $::m4_pt_root rtl $n.sv]}
 if {$mode in {beam stokes}} {foreach n {af_beam_l1 af_science_result_fifo} {add_files [file join $::m4_pt_root rtl $n.sv]}}
 if {$mode eq "stokes"} {foreach n {af_pol_products af_stokes_integrator af_stokes_output} {add_files [file join $::m4_pt_root rtl $n.sv]}}
 add_files -fileset sim_1 [file join $::m4_pt_root sim tb_af_m4_pipeline_tile.sv]
 add_files -fileset constrs_1 [file join $::m4_pt_root constraints af_pipeline_ooc.xdc]
 set_property top af_receive_pipeline [get_filesets sources_1]
 set_property top tb_af_m4_pipeline_tile [get_filesets sim_1]
 set_property include_dirs [list [file join $build vectors]] [get_filesets sim_1]
 set_property xsim.elaborate.debug_level off [get_filesets sim_1]
 set_property xsim.simulate.runtime all [get_filesets sim_1]
 set_property xsim.simulate.log_all_signals false [get_filesets sim_1]
 update_compile_order -fileset sources_1
 launch_simulation -scripts_only
 set scripts [file join $build project m4_pt.sim sim_1 behav xsim]
 set f [open [file join $build job_spec.json] w]
 set bin [string map {\\ /} [file join $::env(XILINX_VIVADO) bin]]
 set license [string map {\\ /} $::env(XILINXD_LICENSE_FILE)]
 set cfgfile [open [file join $build vectors af_pipeline_config.svh] r];set cfg [read $cfgfile];close $cfgfile
 if {![regexp {`define AF_PIPE_BLOCKS ([0-9]+)} $cfg -> blocks]} {error "Missing block count"}
 set scope [expr {$mode eq "beam" ? "REAL_RECEIVER_BEAM" : "REAL_RECEIVER_TILE"}]
 if {$mode eq "stokes"} {set scope REAL_RECEIVER_STOKES_K8}
 puts $f "{\"script_dir\":\"$scripts\",\"marker\":\"$build/vectors/pipeline_tile_pass.txt\",\"vivado_bin\":\"$bin\",\"license_file\":\"$license\",\"scope\":\"$scope\",\"expected\":{\"packets\":[expr {$blocks*256}],\"fragments\":[expr {$blocks*2048}]}}"
 close $f
}
