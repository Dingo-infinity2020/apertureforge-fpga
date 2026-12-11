# Fresh Linux rebuilds only; never opens hardware or reuses Windows products.
set build [file normalize [lindex $argv 0]]
set kind [lindex $argv 1]
if {[catch {
 if {[version -short] ne "2025.1"} {error "Vivado 2025.1 required"}
 if {[llength [get_parts -quiet xcku5p-ffvb676-1-i]] != 1} {error "KU5P part unavailable"}
 puts "AF_LINUX_ENV version=[version -short] part=xcku5p-ffvb676-1-i kind=$kind"
 switch -- $kind {
  beam {source [file join $build source tcl m4_beam_l1.tcl];m4_bl_prepare $build}
  pipeline {source [file join $build source tcl m4_pipeline_tile.tcl];m4_pt_prepare $build beam}
  stokes - metrics {source [file join $build source tcl m4_pipeline_tile.tcl];m4_pt_prepare $build stokes}
  products {source [file join $build source tcl m4_products.tcl];m4_pp_prepare $build}
  output {source [file join $build source tcl m4_products.tcl];m4_pp_prepare $build output}
  faults {source [file join $build source tcl m4_science_faults.tcl];m4_sf_prepare $build}
  serial {
   source [file join $build source tcl m4_cmac_beam.tcl]
   af_cmac_shell_prepare $build 2 1
   source [file join $build serial_beam_verification source tcl phase2_cmac_sim.tcl]
   af_cmac_sim_generate $build
  }
  cmac - cmac_stokes {
   set shell_tcl m4_cmac_beam.tcl
   if {$kind eq "cmac_stokes"} {set shell_tcl m4_cmac_stokes.tcl}
   source [file join $build source tcl $shell_tcl]
   af_cmac_shell_prepare $build 2 0
   af_cmac_shell_start_ip
   wait_on_run af_cmac_synth_1
   af_cmac_shell_start
   wait_on_run synth_1
   af_cmac_shell_collect synth_1
   launch_runs impl_1 -to_step route_design -jobs 4
   wait_on_run impl_1
   af_cmac_shell_collect impl_1
   puts "AF_LINUX_ROUTED status=[get_property STATUS [get_runs impl_1]] progress=[get_property PROGRESS [get_runs impl_1]]"
  }
  default {error "Unknown migration kind"}
 }
 puts "AF_LINUX_BATCH_COMPLETE kind=$kind"
} message options]} {
 puts stderr "AF_LINUX_BATCH_FAILED: $message"
 puts stderr [dict get $options -errorinfo]
 exit 1
}
exit 0
