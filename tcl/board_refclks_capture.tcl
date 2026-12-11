# Read-only repeat of current AF000002, no program or data writes.
set candidate [file normalize [lindex $argv 0]]
set output [file normalize [lindex $argv 1]]
set expected_bit [lindex $argv 2];set expected_ltx [lindex $argv 3]
proc check_sha {file expected} {
 if {![regexp {^[0-9a-f]{64}$} $expected] || [lindex [exec /usr/bin/sha256sum $file] 0] ne $expected} {error "Approved artifact hash mismatch"}
}
proc read_probe32 {core pattern} {
 set probes [get_hw_probes -quiet $pattern -of_objects $core]
 if {[llength $probes]!=1} {error "Probe ambiguous: $pattern"}
 set raw [get_property INPUT_VALUE [lindex $probes 0]]
 if {[scan $raw %x value]!=1} {error "Probe value invalid: $pattern"}
 return $value
}
if {[catch {
 check_sha [file join $candidate af_board_refclks.bit] $expected_bit
 check_sha [file join $candidate af_board_refclks.ltx] $expected_ltx
 open_hw_manager
 connect_hw_server -url localhost:3126
 set targets [get_hw_targets -quiet]
 if {[llength $targets]!=1} {error "Expected one cable"}
 current_hw_target [lindex $targets 0]
 set_property PARAM.FREQUENCY 1000000 [current_hw_target]
 open_hw_target
 set devices [get_hw_devices -quiet]
 if {[llength $devices]!=1} {error "Expected one device"}
 set device [lindex $devices 0]
 if {[get_property PART $device] ne "xcku5p" || [get_property IDCODE_HEX $device] ne "04A62093"} {error "Device identity changed"}
 set_property PROBES.FILE [file join $candidate af_board_refclks.ltx] $device
 refresh_hw_device $device
 scan [get_property REGISTER.USR_ACCESS $device] %x identity
 if {$identity!=0xaf000002} {error "Expected current AF000002 observer; capture only, never program"}
 set cores [get_hw_vios -of_objects $device]
 if {[llength $cores]!=1} {error "Expected one VIO"}
 set vio [lindex $cores 0]
 set file [open [file join $output reference_repeat.tsv] w]
 puts $file "host_us\twindow_id\tsys_count\tdelta0\tdelta1\tdelta2"
 set previous_window -1;set captured 0
 for {set attempt 0} {$attempt<150 && $captured<30} {incr attempt} {
  refresh_hw_vio $vio
  set window [read_probe32 $vio *window_id*]
  if {$window>=3 && $window!=$previous_window} {
   set sys [read_probe32 $vio *sys_count*]
   set a [read_probe32 $vio *delta0*];set b [read_probe32 $vio *delta1*];set c [read_probe32 $vio *delta2*]
   puts $file "[clock microseconds]\t$window\t$sys\t$a\t$b\t$c"
   flush $file;set previous_window $window;incr captured
  }
  after 200
 }
 close $file
 if {$captured!=30} {error "SYS window clock not advancing"}
 close_hw_target
 disconnect_hw_server
 close_hw_manager
 puts AF_REFCLK_REPEAT_COMPLETE
} message options]} {
 puts stderr "AF_REFCLK_OBSERVATION_FAILED $message"
 puts stderr [dict get $options -errorinfo]
 exit 1
}
exit 0
