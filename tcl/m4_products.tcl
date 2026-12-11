if {![info exists ::env(XILINXD_LICENSE_FILE)]} {set ::env(XILINXD_LICENSE_FILE) ""}
set ::m4_pp_root [file normalize [file join [file dirname [info script]] ..]]
proc m4_pp_prepare {build {mode core}} {
 if {[current_project -quiet] ne ""} {error "Close own project first"}
 create_project m4_pp [file join $build project] -part xcku5p-ffvb676-1-i
 foreach n {af_pol_products af_stokes_integrator} {add_files [file join $::m4_pp_root rtl $n.sv]}
 set tb tb_af_m4_products
 if {$mode eq "output"} {
  foreach n {af_science_result_fifo af_stokes_output} {add_files [file join $::m4_pp_root rtl $n.sv]}
  set tb tb_af_stokes_output
 }
 add_files -fileset sim_1 [file join $::m4_pp_root sim $tb.sv]
 set_property top af_pol_products [get_filesets sources_1]
 set_property top $tb [get_filesets sim_1]
 set_property include_dirs [list [file join $build vectors]] [get_filesets sim_1]
 set_property xsim.elaborate.debug_level off [get_filesets sim_1]
 set_property xsim.simulate.runtime all [get_filesets sim_1]
 set_property xsim.simulate.log_all_signals false [get_filesets sim_1]
 update_compile_order -fileset sources_1
 launch_simulation -scripts_only
 set scripts [file join $build project m4_pp.sim sim_1 behav xsim]
 set f [open [file join $build job_spec.json] w];set bin [string map {\\ /} [file join $::env(XILINX_VIVADO) bin]];set lic [string map {\\ /} $::env(XILINXD_LICENSE_FILE)]
 set frames 24;set windows 3;set scope EXACT_POL_PRODUCTS_INTEGRAL
 if {$mode eq "output"} {set frames 88;set windows 11;set scope STOKES_FINITE_OUTPUT_QUEUE}
 puts $f "{\"script_dir\":\"$scripts\",\"marker\":\"$build/vectors/products_pass.txt\",\"vivado_bin\":\"$bin\",\"license_file\":\"$lic\",\"scope\":\"$scope\",\"expected\":{\"frames\":$frames,\"windows\":$windows,\"stokes\":4}}";close $f
}
