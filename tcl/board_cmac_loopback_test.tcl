# Board-level QSFP0 GT/CMAC PLL lock, reset, and internal loopback test (AF000005).
# Downloads volatile SRAM only; never touches Flash or Si5338.
lassign $argv candidate output bit_sha ltx_sha server_url

set bit [file join $candidate af_board_cmac_loopback.bit]
set ltx [file join $candidate af_board_cmac_loopback.ltx]
if {[lindex [exec sha256sum $bit] 0] ne $bit_sha} {error "BIT digest mismatch"}
if {[lindex [exec sha256sum $ltx] 0] ne $ltx_sha} {error "LTX digest mismatch"}

proc read_vio_state {vio probes_var} {
    upvar 1 $probes_var p
    refresh_hw_vio $vio
    set res [dict create]
    foreach k [array names p] {
        set raw [get_property INPUT_VALUE $p($k)]
        if {![regexp {^[0-9a-fA-F]+$} $raw]} {error "Invalid hex probe $k: $raw"}
        dict set res $k [expr 0x$raw]
    }
    return $res
}

proc write_vio_cmd {vio out_probe val} {
    set_property OUTPUT_VALUE [format %04x $val] $out_probe
    commit_hw_vio $out_probe
}

proc format_state {label st} {
    set live [dict get $st live]
    set pg   [expr {$live & 0xF}]
    set txr  [expr {($live >> 4) & 1}]
    set rxr  [expr {($live >> 5) & 1}]
    set aln  [expr {($live >> 6) & 1}]
    set rxs  [expr {($live >> 7) & 1}]
    set lf   [expr {($live >> 8) & 1}]
    set rf   [expr {($live >> 9) & 1}]
    set hber [expr {($live >> 10) & 1}]
    set mis  [expr {($live >> 11) & 1}]
    set aerr [expr {($live >> 12) & 1}]
    set trdy [expr {($live >> 13) & 1}]
    set sval [expr {($live >> 14) & 1}]
    set scnt [expr {($live >> 16) & 0xFFFF}]
    return [format "%s\twin=%u\trefclk=%u\ttxusr=%u\trxusr=%u\tpg=0x%x\tusr_tx_rst=%d\tusr_rx_rst=%d\taligned=%d\trx_status=%d\tlf=%d\trf=%d\thber=%d\tmis=%d\taerr=%d\ttrdy=%d\tsval=%d\tscnt=%u\tblk=0x%05x\ttx_pkt=%u\trx_pkt=%u\trx_err=%u\tcmac_tx=%u\tcmac_rx=%u\tbad_fcs=%u" \
        $label \
        [dict get $st win] [dict get $st refclk] [dict get $st txusr] [dict get $st rxusr] \
        $pg $txr $rxr $aln $rxs $lf $rf $hber $mis $aerr $trdy $sval $scnt \
        [dict get $st blk] [dict get $st tx_pkt] [dict get $st rx_pkt] [dict get $st rx_err] \
        [dict get $st cmac_tx] [dict get $st cmac_rx] [dict get $st bad_fcs]]
}

set logf [open [file join $output loopback_observations.tsv] {WRONLY CREAT EXCL}]

open_hw_manager
connect_hw_server -url $server_url
set target [get_hw_targets -quiet]
if {[llength $target] != 1} {error "Expected one JTAG target"}
current_hw_target $target
set_property PARAM.FREQUENCY 1000000 $target
open_hw_target

set device [get_hw_devices -quiet]
if {[llength $device] != 1 || [get_property PART $device] ne "xcku5p" || [get_property IDCODE_HEX $device] ne "04A62093"} {
    error "Unexpected JTAG device"
}

# Program volatile SRAM only
set_property PROGRAM.FILE $bit $device
set_property PROBES.FILE $ltx $device
program_hw_devices $device
refresh_hw_device $device

if {[scan [get_property REGISTER.USR_ACCESS $device] %x identity] != 1 || $identity != 0xaf000005} {
    error [format "Unexpected USR_ACCESS: 0x%x" $identity]
}

set vio [get_hw_vios -of_objects $device]
if {[llength $vio] != 1} {error "Expected one VIO"}

set_property INPUT_VALUE_RADIX HEX [get_hw_probes -of_objects $vio -filter {TYPE==vio_input}]
set_property OUTPUT_VALUE_RADIX HEX [get_hw_probes -of_objects $vio -filter {TYPE==vio_output}]

array set p {}
set map {
    win      window_id
    refclk   refclk_delta
    txusr    txusrclk_delta
    rxusr    rxusrclk_delta
    live     live_status_word
    blk      snap_data_sys_1
    tx_pkt   snap_data_sys_3
    rx_pkt   snap_data_sys_4
    rx_err   snap_data_sys_5
    cmac_tx  snap_data_sys_6
    cmac_rx  snap_data_sys_7
    bad_fcs  snap_data_sys
}
foreach {k exact_name} $map {
    set found [get_hw_probes -of_objects $vio -filter "TYPE==vio_input && NAME==$exact_name"]
    if {[llength $found] != 1} {
        error "Ambiguous or missing VIO input probe for $k ($exact_name): $found"
    }
    set p($k) $found
}
set out_cmd [get_hw_probes -of_objects $vio -filter {TYPE==vio_output}]
if {[llength $out_cmd] != 1} {error "Expected one VIO output probe"}

try {
    # Wait for 3 windows (~350 ms) after SRAM download in Normal mode (cmd=0x0000)
    after 500
    for {set i 0} {$i < 5} {incr i} {
        set st [read_vio_state $vio p]
        set line [format_state "normal_$i" $st]
        puts $line
        puts $logf $line
        after 150
    }

    # Helper to run a loopback mode (mode_bits: 1=Near-End PCS, 2=Near-End PMA)
    foreach {mode_name mode_bits} {ne_pcs 1 ne_pma 2} {
        set lb_field [expr {($mode_bits & 7) << 5}]
        # Step 1: Assert sys_reset + gt_reset_rx + test_reset while setting loopback mode
        # (For >=25 Gb/s Near-End PMA, UG578 requires GTRXRESET -> LOOPBACK -> RXPMARESET)
        write_vio_cmd $vio $out_cmd [expr {$lb_field | 0x0105}]
        after 100
        # Step 2: Release sys_reset while keeping gt_reset_rx=1 and test_reset=1
        write_vio_cmd $vio $out_cmd [expr {$lb_field | 0x0104}]
        after 200
        # Step 3: Release gt_reset_rx (triggers full RX reset + RXPMARESET with LOOPBACK active)
        write_vio_cmd $vio $out_cmd [expr {$lb_field | 0x0100}]
        after 500

        set st_align [read_vio_state $vio p]
        set line [format_state "${mode_name}_aligned_check" $st_align]
        puts $line
        puts $logf $line

        # Step 4: Release test_reset, then assert test_enable to send 4096 x 9014-byte frames
        write_vio_cmd $vio $out_cmd [expr {$lb_field | 0x0000}]
        after 150
        write_vio_cmd $vio $out_cmd [expr {$lb_field | 0x0200}]
        after 400

        for {set s 0} {$s < 5} {incr s} {
            set st_run [read_vio_state $vio p]
            set line [format_state "${mode_name}_burst_$s" $st_run]
            puts $line
            puts $logf $line
            after 150
        }

        # Disable test_enable after burst
        write_vio_cmd $vio $out_cmd [expr {$lb_field | 0x0000}]
        after 150
    }

    # Return to safe idle (normal mode, no tx)
    write_vio_cmd $vio $out_cmd 0x0000
    after 200
} finally {
    close $logf
    close_hw_target
    disconnect_hw_server
    close_hw_manager
}

puts AF_CMAC_LOOPBACK_TEST_COMPLETE
