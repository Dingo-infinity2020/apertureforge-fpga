# M4-01 true receive-pipeline + science-reader integration simulation.
set ::m4_pr_root [file normalize [file join [file dirname [info script]] ..]]
set ::m4_pr_build ""

proc m4_pr_prepare {build_dir} {
 global m4_pr_root m4_pr_build
 if {[current_project -quiet] ne ""} {error "Close owned project first"}
 set m4_pr_build [file normalize $build_dir]
 set src [string tolower [string map {\\ /} $m4_pr_root]]
 set dst [string tolower [string map {\\ /} $m4_pr_build]]
 if {$src eq $dst || [string first "$src/" "$dst/"]==0} {error "Build must be outside repository"}
 if {[file exists [file join $m4_pr_build project m4_pipeline_reader.xpr]]} {error "Use a fresh build directory"}
 set cfg [file join $m4_pr_build vectors af_pipeline_config.svh]
 if {![file exists $cfg]} {error "Generate L1 pipeline vectors first"}
 set f [open [file join $m4_pr_build vectors m4_pr_config.svh] w]
 puts $f "`define M4_PR_PASS \"[string map {\\ /} [file join $m4_pr_build vectors m4_pr_pass.txt]]\""
 close $f
 file mkdir [file join $m4_pr_build reports]
 create_project m4_pipeline_reader [file join $m4_pr_build project] -part xcku5p-ffvb676-1-i
 foreach n {af_afp1_header_check af_packet_parser af_ring_control af_ring_store af_receive_core af_rx_ingress af_receive_pipeline af_science_reader} {
  add_files [file join $m4_pr_root rtl $n.sv]
 }
 add_files -fileset sim_1 [file join $m4_pr_root sim tb_af_m4_pipeline_reader.sv]
 add_files -fileset constrs_1 [file join $m4_pr_root constraints af_pipeline_ooc.xdc]
 set_property include_dirs [list [file join $m4_pr_build vectors]] [get_filesets sim_1]
 set_property top af_receive_pipeline [get_filesets sources_1]
 set_property top tb_af_m4_pipeline_reader [get_filesets sim_1]
 set_property xsim.simulate.runtime all [get_filesets sim_1]
 update_compile_order -fileset sources_1
 puts "M4_PR_PREPARE_READY=$m4_pr_build"
}

proc m4_pr_simulate {} {
 global m4_pr_build
 set marker [file join $m4_pr_build vectors m4_pr_pass.txt]
 if {[file exists $marker]} {file delete $marker}
 launch_simulation -mode behavioral
 if {![file exists $marker]} {error "No fresh pipeline-reader marker"}
 file copy -force $marker [file join $m4_pr_build vectors behavioral_simulation_pass.txt]
 close_sim
 puts M4_PR_SIM_ACCEPTED
}
