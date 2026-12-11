# Execute ONLY after explicit approval of the exact BIT/LTX hashes.
# JTAG SRAM only. No flash, clock-chip, PCIe, DDR or external-output operations.
set candidate [file normalize [lindex $argv 0]]
set output [file normalize [lindex $argv 1]]
set expected_bit [lindex $argv 2]
set expected_ltx [lindex $argv 3]
proc verify_sha {file expected} {
 if {![regexp {^[0-9a-f]{64}$} $expected]} {error "Explicit SHA256 required"}
 if {[lindex [exec /usr/bin/sha256sum $file] 0] ne $expected} {error "Artifact changed: $file"}
}
if {[catch {
 verify_sha [file join $candidate af_board_clock.bit] $expected_bit
 verify_sha [file join $candidate af_board_clock.ltx] $expected_ltx
 open_hw_manager
 connect_hw_server -url localhost:3123
 set targets [get_hw_targets -quiet]
 if {[llength $targets]!=1} {error "Expected one cable"}
 current_hw_target [lindex $targets 0]
 set_property PARAM.FREQUENCY 1000000 [current_hw_target]
 open_hw_target
 set devices [get_hw_devices -quiet]
 if {[llength $devices]!=1} {error "Expected one device"}
 set device [lindex $devices 0]
 if {[get_property PART $device] ne "xcku5p" || [get_property IDCODE_HEX $device] ne "04A62093"} {error "Device identity mismatch"}
 set_property PROGRAM.FILE [file join $candidate af_board_clock.bit] $device
 set_property PROBES.FILE [file join $candidate af_board_clock.ltx] $device
 program_hw_devices $device
 puts AF_BOARD_CLOCK_SRAM_PROGRAMMED
 refresh_hw_device $device
 if {[get_property {REGISTER.CONFIG_STATUS.BIT[13]_DONE_INTERNAL_SIGNAL_STATUS} $device]!=1} {error "DONE low after program"}
 scan [get_property REGISTER.USR_ACCESS $device] %x identity
 if {$identity!=0xaf000001} {error "Firmware USR_ACCESS mismatch"}
 set cores [get_hw_vios -of_objects $device]
 if {[llength $cores]!=1} {error "Expected one VIO"}
 set vio [lindex $cores 0]
 set probes [get_hw_probes -quiet *counter* -of_objects $vio]
 if {[llength $probes]!=1} {error "Expected one counter probe"}
 set probe [lindex $probes 0]
 set file [open [file join $output clock_samples.tsv] w]
 puts $file "host_us\tcounter_hex\tfirmware_id"
 set previous -1
 for {set n 0} {$n<3} {incr n} {
  refresh_hw_vio $vio
  set value [get_property INPUT_VALUE $probe]
  scan $value %x count
  if {$n>0 && $count==$previous} {error "Clock counter did not advance"}
  puts $file "[clock microseconds]\t$value\taf000001"
  flush $file
  set previous $count
  after 500
 }
 close $file
 close_hw_target
 disconnect_hw_server
 close_hw_manager
 puts AF_BOARD_CLOCK_OBSERVED_PASS
} message options]} {
 puts stderr "AF_BOARD_CLOCK_OBSERVE_FAILED $message"
 puts stderr [dict get $options -errorinfo]
 exit 1
}
exit 0
