# Read selected registers through the AF000003 open-drain reader.
# The caller supplies the audited artifact hashes and a private hw_server.
lassign $argv candidate output expected_bit expected_ltx url action profile
if {$action ni {capture program-and-capture} || ![regexp {^localhost:[0-9]+$} $url]} {error "Invalid arguments"}
if {$profile ni {{} expanded} || ($profile eq "expanded" && $action ne "capture")} {error "Invalid capture profile"}
foreach {ext expected} [list bit $expected_bit ltx $expected_ltx] {
    set file [file join $candidate af_board_clock_diagnostic.$ext]
    if {![regexp {^[0-9a-f]{64}$} $expected] || [lindex [exec sha256sum $file] 0] ne $expected} {error "Artifact hash mismatch"}
}
set capture [open [file join $output si5338_reads.tsv] {WRONLY CREAT EXCL}]
puts $capture "snapshot\tregister\tvalue_hex\tsequence\tclk_sel\tlines\terror"

proc read_status {vio} {
    refresh_hw_vio $vio
    set value 0
    set seen 0
    foreach probe [get_hw_probes -of_objects $vio -filter {TYPE==vio_input && PROBE_PORT==6}] {
        set offset [get_property PROBE_PORT_BITS $probe]
        set width [get_property PROBE_PORT_BIT_COUNT $probe]
        set mask [expr {((1 << $width)-1) << $offset}]
        set raw [get_property INPUT_VALUE $probe]
        if {![regexp {^[0-9a-fA-F]+$} $raw] || ($seen & $mask)} {error "Invalid VIO status fragments"}
        set value [expr {$value | ([expr 0x$raw] << $offset)}]
        set seen [expr {$seen | $mask}]
    }
    if {($seen & 0x1ffffffffff) != 0x1ffffffffff} {error "Incomplete VIO status"}
    return $value
}

proc read_register {vio command capture snapshot address} {
    set before [read_status $vio]
    if {$before & 1} {error "I2C reader busy"}
    set seq [expr {(($before >> 25)+1) & 65535}]
    set toggle [expr {1 ^ (($before >> 1) & 1)}]
    set_property OUTPUT_VALUE [format %03x [expr {($address << 1) | $toggle}]] $command
    commit_hw_vio $vio
    for {set i 0} {$i < 20} {incr i} {
        after 5
        set value [read_status $vio]
        if {!(($value & 1)) && (($value >> 25) & 65535) == $seq} {
            break
        }
    }
    if {$i == 20 || (($value >> 17) & 255) != $address || (($value >> 1) & 1) != $toggle} {error "I2C completion mismatch at register $address"}
    set data [expr {($value >> 9) & 255}]
    set err [expr {($value >> 5) & 15}]
    set lines [expr {($value >> 3) & 3}]
    puts $capture [format "%s\t%d\t%02x\t%d\t%d\t%d\t%d" $snapshot $address $data $seq [expr {($value >> 2) & 1}] $lines $err]
    flush $capture
    if {$err != 0 || $lines != 3} {error "I2C read failed at register $address: error=$err lines=$lines"}
    return $data
}

proc capture_reference_windows {vio output} {
    foreach name {window_id sys_count delta0 delta1 delta2} {
        set probe($name) [get_hw_probes -of_objects $vio -filter "TYPE==vio_input && NAME=~*$name* && WIDTH==32"]
        if {[llength $probe($name)] != 1} {error "Ambiguous reference probe: $name"}
    }
    set file [open [file join $output reference_windows.tsv] {WRONLY CREAT EXCL}]
    try {
        puts $file "host_us\twindow_id\tsys_count\tdelta0\tdelta1\tdelta2"
        set previous -1
        set captured 0
        for {set attempt 0} {$attempt < 90 && $captured < 30} {incr attempt} {
            refresh_hw_vio $vio
            foreach name {window_id sys_count delta0 delta1 delta2} {
                set raw [get_property INPUT_VALUE $probe($name)]
                if {![regexp {^[0-9a-fA-F]+$} $raw]} {error "Invalid reference count: $name"}
                set value($name) [expr 0x$raw]
            }
            if {$value(window_id) >= 3 && $value(window_id) != $previous} {
                puts $file "[clock microseconds]\t$value(window_id)\t$value(sys_count)\t$value(delta0)\t$value(delta1)\t$value(delta2)"
                flush $file
                set previous $value(window_id)
                incr captured
            }
            after 200
        }
        if {$captured != 30} {error "Did not capture 30 distinct reference windows"}
    } finally {
        close $file
    }
}

open_hw_manager
connect_hw_server -url $url
set targets [get_hw_targets -quiet]
if {[llength $targets] != 1} {error "Expected one cable"}
current_hw_target [lindex $targets 0]
set_property PARAM.FREQUENCY 1000000 [current_hw_target]
open_hw_target
set device [get_hw_devices -quiet]
if {[llength $device] != 1 || [get_property PART $device] ne "xcku5p" || [get_property IDCODE_HEX $device] ne "04A62093"} {error "Target mismatch"}
refresh_hw_device -update_hw_probes false $device
if {[scan [get_property REGISTER.USR_ACCESS $device] %x current] != 1} {error "Unknown firmware identity"}
set_property PROBES.FILE [file join $candidate af_board_clock_diagnostic.ltx] $device
if {$action eq "program-and-capture"} {
    if {$current != 0xaf000002} {error "Expected AF000002 before SRAM download"}
    set_property PROGRAM.FILE [file join $candidate af_board_clock_diagnostic.bit] $device
    program_hw_devices $device
    puts AF_CLOCK_DIAGNOSTIC_SRAM_PROGRAMMED
}
refresh_hw_device $device
if {[scan [get_property REGISTER.USR_ACCESS $device] %x current] != 1 || $current != 0xaf000003} {error "Expected AF000003"}
if {[get_property {REGISTER.CONFIG_STATUS.BIT[13]_DONE_INTERNAL_SIGNAL_STATUS} $device] != 1} {error "DONE low"}
set vio [get_hw_vios -of_objects $device]
if {[llength $vio] != 1} {error "Unexpected VIO count"}
set_property INPUT_VALUE_RADIX HEX [get_hw_probes -of_objects $vio -filter {TYPE==vio_input}]
set command [get_hw_probes -of_objects $vio -filter {TYPE==vio_output && WIDTH==9}]
if {[llength $command] != 1} {error "Unexpected command interface"}
set_property OUTPUT_VALUE_RADIX HEX $command
set addresses {0 2 3 27 28 29 30 31 32 33 34 36 37 38 39 218 230 241}
if {$profile eq "expanded"} {
    set addresses {0 2 3 4 5 27 28 29 30 31 32 33 34 35 36 37 38 39 40 41 42 218 230 241}
}
foreach snapshot {a b} {
    if {[read_register $vio $command $capture $snapshot 255] & 1} {error "Page is not zero; stopping without changing page"}
    foreach address $addresses {
        read_register $vio $command $capture $snapshot $address
    }
    if {[read_register $vio $command $capture $snapshot 255] & 1} {error "Page changed during snapshot"}
}
close $capture
if {$profile eq "expanded"} {capture_reference_windows $vio $output}
close_hw_target
disconnect_hw_server
close_hw_manager
puts AF_CLOCK_DIAGNOSTIC_CAPTURE_COMPLETE
