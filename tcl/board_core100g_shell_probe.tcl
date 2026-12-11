# Stage B2 Board Probe & Mode Controller for AF000009 (af_board_core100g_shell)
# Usage:
#   vivado -mode batch -notrace -source board_core100g_shell_probe.tcl -tclargs <hw_server_url> <bit> <ltx> <action>
# Actions:
#   program_ext : Program volatile SRAM, enable RS-FEC + ARP + Dynamic Peer Echo (0x018C00), verify external link
#   read        : Refresh and print VIO telemetry (no reprogram)
#   pma_bench   : Run 1s MTU 9000 + 1s MTU 1500 + 1s 64B NE-PMA loopback regression, then restore external echo mode (0x018C00)
set url    [lindex $argv 0]
set bit    [lindex $argv 1]
set ltx    [lindex $argv 2]
set action [lindex $argv 3]

open_hw_manager
connect_hw_server -url $url -allow_non_jtag
open_hw_target
set dev [lindex [get_hw_devices xcku5p*] 0]
current_hw_device $dev

if {$action eq "program_ext"} {
    set_property PROGRAM.FILE $bit $dev
    set_property PROBES.FILE $ltx $dev
    set_property FULL_PROBES.FILE $ltx $dev
    program_hw_devices $dev
    refresh_hw_device $dev
} else {
    set_property PROBES.FILE $ltx $dev
    set_property FULL_PROBES.FILE $ltx $dev
    refresh_hw_device $dev
}

puts "USR_ACCESS=[get_property REGISTER.USR_ACCESS $dev]"

set vio [lindex [get_hw_vios] 0]
set_property INPUT_VALUE_RADIX HEX [get_hw_probes -of_objects $vio -filter {TYPE==vio_input}]
set_property OUTPUT_VALUE_RADIX HEX [get_hw_probes -of_objects $vio -filter {TYPE==vio_output}]
set p_out [lindex [get_hw_probes -of_objects $vio -filter {TYPE==vio_output}] 0]

# Map VIO input probes robustly by exact name (matching Vivado LTX auto-naming)
array set P {}
foreach p [get_hw_probes -of_objects $vio -filter {TYPE==vio_input}] {
    set nm [get_property NAME $p]
    set P($nm) $p
}

proc get_val {nm} {
    global P
    if {[info exists P($nm)]} {
        return [expr {"0x[get_property INPUT_VALUE $P($nm)]"}]
    }
    return 0
}

proc set_cmd {p_out hex6} {
    set_property OUTPUT_VALUE $hex6 $p_out
    commit_hw_vio $p_out
}

proc dump_vio {vio tag} {
    refresh_hw_vio $vio
    set pg   [get_val pg_sys]
    set lv   [get_val live_sys]
    set refc [get_val refclk_counts]
    set txu  [get_val txusr_counts]
    set rxu  [get_val rxusr_counts]
    # snap_data_sys_1..16 map to slice [0]..[15], and snap_data_sys maps to slice [16]
    set s0   [get_val snap_data_sys_1]
    set g_lo [get_val snap_data_sys_2]
    set g_hi [get_val snap_data_sys_3]
    set c_lo [get_val snap_data_sys_4]
    set c_hi [get_val snap_data_sys_5]
    set b_lo [get_val snap_data_sys_6]
    set b_hi [get_val snap_data_sys_7]
    set cy_lo [get_val snap_data_sys_8]
    set cy_hi [get_val snap_data_sys_9]
    set s9   [get_val snap_data_sys_10]
    set perr [get_val snap_data_sys_11]
    set serr [get_val snap_data_sys_12]
    set s12  [get_val snap_data_sys_13]
    set corr [get_val snap_data_sys_14]
    set unc  [get_val snap_data_sys_15]
    set s15  [get_val snap_data_sys_16]
    set s16  [get_val snap_data_sys]

    # live_sys[15:2] bits -> bit 0 of live_sys probe is live_sys[2] (usr_tx_rst)
    set aln  [expr {($lv >> 2) & 1}]
    set rxs  [expr {($lv >> 3) & 1}]
    set lf   [expr {($lv >> 4) & 1}]
    set rf   [expr {($lv >> 5) & 1}]
    set rsf  [expr {($lv >> 9) & 1}]
    set gdn  [expr {($lv >> 11) & 1}]
    set echo [expr {($lv >> 12) & 1}]
    set fen  [expr {($lv >> 13) & 1}]
    set am   [expr {($s0 >> 28) & 0xf}]
    set fill [expr {$s9 & 0xffff}]
    set peak [expr {($s9 >> 16) & 0xffff}]
    set uerr [expr {$s12 & 0xffff}]
    set bfcs [expr {($s12 >> 16) & 0xffff}]
    set arpq [expr {$s15 & 0xffff}]
    set arpr [expr {($s15 >> 16) & 0xffff}]
    set gaps [expr {$s16 & 0xffff}]
    set ooos [expr {($s16 >> 16) & 0xffff}]
    set gpk  [expr {($g_hi << 32) | $g_lo}]
    set cpk  [expr {($c_hi << 32) | $c_lo}]
    set cby  [expr {($b_hi << 32) | $b_lo}]
    set cyc  [expr {($cy_hi << 32) | $cy_lo}]
    puts [format "VIO_%s pg=0x%x ref=%u txu=%u rxu=%u aln=%d rxs=%d lf=%d rf=%d rsf=%d am=0x%x fen=%d echo=%d gdn=%d gpk=%u cpk=%u cby=%u cyc=%u perr=%u serr=%u fill=%u peak=%u uerr=%u bfcs=%u corr=%u unc=%u arp_req=%u arp_rep=%u seq_gap=%u seq_ooo=%u" \
        $tag $pg $refc $txu $rxu $aln $rxs $lf $rf $rsf $am $fen $echo $gdn $gpk $cpk $cby $cyc $perr $serr $fill $peak $uerr $bfcs $corr $unc $arpq $arpr $gaps $ooos]
}

if {$action eq "program_ext"} {
    # External mode: RS-FEC=1 (bit10), Echo=1 (bit11), ARP=1 (bit15), DynPeer=1 (bit16), strict filter (bit14=0)
    set_cmd $p_out 018D1E
    after 200
    set_cmd $p_out 018D00
    after 800
    set_cmd $p_out 018C00
    after 500
    dump_vio $vio EXT_READY
} elseif {$action eq "pma_bench"} {
    # NE-PMA loopback (bits 7:5 = 010 -> 0x40), RS-FEC=1 (0x0400), Echo=0, ARP=1 (0x8000), DynPeer=0
    foreach {name prof_bits} {MTU9000_1S 0x001000 MTU1500_1S 0x002000 MIN64_1S 0x003000} {
        set base [expr {0x008440 | $prof_bits}]
        set_cmd $p_out [format "%06X" [expr {$base | 0x011E}]]
        after 200
        set_cmd $p_out [format "%06X" [expr {$base | 0x0100}]]
        after 800
        set_cmd $p_out [format "%06X" $base]
        after 200
        # Enable generator (bit9 = 0x0200)
        set_cmd $p_out [format "%06X" [expr {$base | 0x0200}]]
        after 1400
        dump_vio $vio $name
    }
    # Restore External 100GbE Dynamic Echo + ARP + RS-FEC mode (0x018C00)
    set_cmd $p_out 018D1E
    after 200
    set_cmd $p_out 018D00
    after 1500
    set_cmd $p_out 018C00
    after 500
    dump_vio $vio EXT_RESTORED
} else {
    dump_vio $vio SNAP
}

close_hw_target
disconnect_hw_server
close_hw_manager
