# One SRAM load followed by audited, logged Si5338 RAM initialization.
lassign $argv candidate output expected_bit expected_ltx expected_plan url
if {![regexp {^localhost:[0-9]+$} $url]} {error "Expected a private local hardware server"}
proc require_sha {file expected} {
    if {![regexp {^[0-9a-f]{64}$} $expected] || [lindex [exec sha256sum $file] 0] ne $expected} {error "Digest mismatch: $file"}
}
foreach {ext digest} [list bit $expected_bit ltx $expected_ltx] {
    require_sha [file join $candidate af_board_clock_config.$ext] $digest
}
set table [file join $output plan.tsv]
require_sha $table $expected_plan
set file [open $table r]
set rows {}
foreach line [split [string trim [read $file]] \n] {
    if {![regexp {^(0|1)\t([0-9]+)\t([0-9]+)\t([0-9]+)$} $line -> page address value mask]
        || $address > 254 || $value > 255 || $mask < 1 || $mask > 255
        || ($page==0 && $address>=218 && !($address==242 && $mask==2))
        || ($page==1 && $address>91) || ($page==0 && $address==27 && ($mask&127))} {error "Unexpected plan row"}
    lappend rows [list $page $address $value $mask]
}
close $file
if {[llength $rows] != 235} {error "Incorrect table length"}
source [file join [file dirname [info script]] si5338_config_sequence.tcl]

proc status_word {} {
    refresh_hw_vio $::vio
    set raw [get_property INPUT_VALUE $::status_probe]
    if {![regexp {^[0-9a-fA-F]+$} $raw]} {error "Invalid debug status"}
    return [expr 0x$raw]
}
proc bus_transfer {write address data} {
    set status [status_word]
    if {($status & 1) || ($status & 4) || (($status >> 3) & 3) != 3} {error "Busy bus or wrong clock input selection"}
    set next [expr {(($status >> 25)+1) & 65535}]
    set toggle [expr {1 ^ (($status >> 1) & 1)}]
    set_property OUTPUT_VALUE [format %05x [expr {($write << 17) | ($data << 9) | ($address << 1) | $toggle}]] $::command
    commit_hw_vio $::vio
    for {set i 0} {$i < 20} {incr i} {
        after 2
        set status [status_word]
        if {!($status & 1) && (($status >> 25) & 65535) == $next} {break}
    }
    set error_code [expr {($status >> 5) & 15}]
    set result [expr {($status >> 9) & 255}]
    puts $::bus_log [list $next $write $address $data $result $error_code [format %x $status]]
    flush $::bus_log
    if {$i==20 || (($status >> 17) & 255)!=$address || (($status >> 1) & 1)!=$toggle || $error_code || (($status >> 3)&3)!=3} {
        error "I2C transaction failed for register $address"
    }
    return $result
}
proc bus_read {address} {bus_transfer 0 $address 0}
proc bus_write {address value} {bus_transfer 1 $address $value}

open_hw_manager
connect_hw_server -url $url
set targets [get_hw_targets -quiet]
if {[llength $targets]!=1} {error "Expected one JTAG target"}
current_hw_target [lindex $targets 0]
set_property PARAM.FREQUENCY 1000000 [current_hw_target]
open_hw_target
set device [get_hw_devices -quiet]
if {[llength $device]!=1 || [get_property PART $device] ne "xcku5p" || [get_property IDCODE_HEX $device] ne "04A62093"} {error "Unexpected device"}
refresh_hw_device -update_hw_probes false $device
if {[scan [get_property REGISTER.USR_ACCESS $device] %x identity]!=1 || $identity!=0xaf000003} {error "Expected AF000003 before programming"}
set_property PROGRAM.FILE [file join $candidate af_board_clock_config.bit] $device
set_property PROBES.FILE [file join $candidate af_board_clock_config.ltx] $device
program_hw_devices $device
puts AF_CLOCK_CONFIG_SRAM_PROGRAMMED
refresh_hw_device $device
if {[scan [get_property REGISTER.USR_ACCESS $device] %x identity]!=1 || $identity!=0xaf000004 || [get_property {REGISTER.CONFIG_STATUS.BIT[13]_DONE_INTERNAL_SIGNAL_STATUS} $device]!=1} {error "AF000004 identity or DONE mismatch"}
set vio [get_hw_vios -of_objects $device]
if {[llength $vio]!=1} {error "Expected one VIO"}
set status_probe [get_hw_probes -of_objects $vio -filter {TYPE==vio_input && PROBE_PORT==6 && WIDTH==64}]
set command [get_hw_probes -of_objects $vio -filter {TYPE==vio_output && WIDTH==18}]
if {[llength $command]!=1 || [llength $status_probe]!=1} {error "Unexpected probe layout"}
set_property INPUT_VALUE_RADIX HEX [get_hw_probes -of_objects $vio -filter {TYPE==vio_input}]
set_property OUTPUT_VALUE_RADIX HEX $command
set bus_log [open [file join $output transactions.txt] {WRONLY CREAT EXCL}]
require_bits 255 1 0
foreach {a v} {0 1 2 38 3 16 4 0 5 0 27 112 28 131 29 0 35 0} {require_bits $a 255 $v}
set saved [take_backup $rows]
set file [open [file join $output backup.tcldict] {WRONLY CREAT EXCL}]
puts $file $saved
close $file
puts AF_CLOCK_CONFIG_BACKUP_COMPLETE
if {[catch {configure_si5338 $rows $saved} failure]} {
    if {[catch {restore_backup $rows $saved} recovery]} {error "Configuration failed: $failure; register restoration incomplete: $recovery"}
    puts AF_CLOCK_CONFIG_REGISTERS_RESTORED
    error "Configuration failed: $failure"
}
puts AF_CLOCK_CONFIG_RAM_APPLIED
source [file join [file dirname [info script]] board_clock_config_windows.tcl]
# Discard the partially enabled window and let the next complete window latch.
after 300
capture_reference_windows $vio $output
require_bits 255 1 0
require_bits 218 21 0
require_bits 230 31 0
close $bus_log
close_hw_target
disconnect_hw_server
close_hw_manager
puts AF_CLOCK_CONFIG_CAPTURE_COMPLETE
