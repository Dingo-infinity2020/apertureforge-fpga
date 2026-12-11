# Live board verification for Core 1 + Core 2 Reusable 100GbE IPv4/UDP Base (AF000006).
# Volatile SRAM download only; never touches Flash or Si5338.
set build      [file normalize [lindex $argv 0]]
set bit_path   [file normalize [lindex $argv 1]]
set ltx_path   [file normalize [lindex $argv 2]]
set hw_url     [lindex $argv 3]

if {![file exists $bit_path] || ![file exists $ltx_path]} {
    error "Missing bitstream or probes file"
}

open_hw_manager
connect_hw_server -url $hw_url -allow_non_jtag
open_hw_target

set devs [get_hw_devices xcku5p*]
if {[llength $devs] != 1} {
    error "Expected exactly 1 xcku5p device, found [llength $devs]"
}
set dev [lindex $devs 0]
current_hw_device $dev
refresh_hw_device -update_hw_probes false $dev
set pre_usr [get_property REGISTER.USR_ACCESS $dev]
set idcode  [get_property IDCODE $dev]
puts "BOARD_PRE_PROGRAM part=xcku5p idcode=$idcode pre_usr_access=$pre_usr"

set_property PROGRAM.FILE $bit_path $dev
set_property PROBES.FILE $ltx_path $dev
set_property FULL_PROBES.FILE $ltx_path $dev
program_hw_devices $dev
refresh_hw_device $dev

set post_usr [get_property REGISTER.USR_ACCESS $dev]
puts "BOARD_POST_PROGRAM part=xcku5p idcode=$idcode post_usr_access=$post_usr"
if {[string toupper $post_usr] ne "0XAF000006" && [string toupper $post_usr] ne "AF000006"} {
    error "Expected USR_ACCESS AF000006, got $post_usr"
}

set vios [get_hw_vios]
if {[llength $vios] != 1} {
    error "Expected 1 VIO core, found [llength $vios]"
}
set vio [lindex $vios 0]
set_property INPUT_VALUE_RADIX HEX [get_hw_probes -of_objects $vio -filter {TYPE==vio_input}]
set_property OUTPUT_VALUE_RADIX HEX [get_hw_probes -of_objects $vio -filter {TYPE==vio_output}]
set p_out [get_hw_probes -of_objects $vio -filter {TYPE==vio_output}]
if {[llength $p_out] != 1} {
    error "Expected 1 VIO output probe, found [llength $p_out]"
}

proc set_cmd {vio p_out val} {
    set hex [format "%04X" $val]
    set_property OUTPUT_VALUE $hex $p_out
    commit_hw_vio $p_out
}

proc get_probe {vio name} {
    set p [get_hw_probes -of_objects $vio -filter "TYPE==vio_input && NAME==$name"]
    if {[llength $p] != 1} {
        error "Expected 1 VIO input probe named $name, found [llength $p]"
    }
    return $p
}

array set P {}
foreach {k nm} {
    pg        pg_sys
    win       window_id_reg
    live      live_sys
    refclk    refclk_counts
    txusr     txusr_counts
    rxusr     rxusr_counts
    s0        snap_data_sys_1
    s1        snap_data_sys_2
    s2        snap_data_sys_3
    s3        snap_data_sys_4
    s4        snap_data_sys_5
    s5        snap_data_sys_6
    s6        snap_data_sys_7
    s7        snap_data_sys_8
    s8        snap_data_sys_9
    s9        snap_data_sys_10
    s10       snap_data_sys_11
    s11       snap_data_sys_12
    s12       snap_data_sys_13
    s13       snap_data_sys_14
    s14       snap_data_sys
} {
    set P($k) [get_probe $vio $nm]
}

proc read_sample {vio tag} {
    global P
    refresh_hw_vio $vio
    foreach k [array names P] {
        set v($k) [expr {"0x[get_property INPUT_VALUE $P($k)]"}]
    }
    set fw        "AF000006"
    set pg        [expr {$v(pg) & 0xF}]
    set win       [expr {$v(win) & 0x7FF}]
    set lv        $v(live)
    set utx       [expr {($lv >> 0) & 1}]
    set urx       [expr {($lv >> 1) & 1}]
    set aligned   [expr {($lv >> 2) & 1}]
    set rx_stat   [expr {($lv >> 3) & 1}]
    set lf        [expr {($lv >> 4) & 1}]
    set rf        [expr {($lv >> 5) & 1}]
    set hber      [expr {($lv >> 6) & 1}]
    set mis       [expr {($lv >> 7) & 1}]
    set aerr      [expr {($lv >> 8) & 1}]
    set rsf_aln   [expr {($lv >> 9) & 1}]
    set rsf_hiser [expr {($lv >> 10) & 1}]
    set gen_done  [expr {($lv >> 11) & 1}]
    set rsf_en    [expr {($lv >> 13) & 1}]

    set refclk    $v(refclk)
    set txusr     $v(txusr)
    set rxusr     $v(rxusr)
    set blk       [format "0x%05x" [expr {$v(s0) & 0xFFFFF}]]
    set rsf_am    [format "0x%x" [expr {($v(s0) >> 28) & 0xF}]]

    set tx_pkts   [expr {($v(s2) << 32) | $v(s1)}]
    set rx_pkts   [expr {($v(s4) << 32) | $v(s3)}]
    set rx_bytes  [expr {($v(s6) << 32) | $v(s5)}]
    set cycles    [expr {(($v(s8) & 0xFFFF) << 32) | $v(s7)}]
    set fifo_fill [expr {$v(s9) & 0xFFFF}]
    set fifo_peak [expr {($v(s9) >> 16) & 0xFFFF}]
    set pay_err   $v(s10)
    set seq_err   $v(s11)
    set udp_err   [expr {$v(s12) & 0xFFFF}]
    set bad_fcs   [expr {($v(s12) >> 16) & 0xFFFF}]
    set rsf_corr  $v(s13)
    set rsf_uncor $v(s14)

    puts "SAMPLE tag=$tag fw=$fw win=$win pg=[format 0x%x $pg] utx=$utx urx=$urx refclk=$refclk txusr=$txusr rxusr=$rxusr aligned=$aligned rx_stat=$rx_stat lf=$lf rf=$rf hber=$hber mis=$mis aerr=$aerr blk=$blk rsf_en=$rsf_en rsf_aln=$rsf_aln rsf_am=$rsf_am rsf_hiser=$rsf_hiser gen_done=$gen_done tx_pkts=$tx_pkts rx_pkts=$rx_pkts rx_bytes=$rx_bytes cycles=$cycles fifo_fill=$fifo_fill fifo_peak=$fifo_peak pay_err=$pay_err seq_err=$seq_err udp_err=$udp_err bad_fcs=$bad_fcs rsf_corr=$rsf_corr rsf_uncor=$rsf_uncor"
    return [list $aligned $rx_stat $gen_done $tx_pkts $rx_pkts $pay_err $seq_err $udp_err $bad_fcs $rsf_aln $rsf_uncor]
}

proc configure_link {vio p_out lb_bits rsfec_bit} {
    # UG578 >=25 Gb/s reset sequence on mode/FEC change
    set base [expr {$lb_bits | $rsfec_bit | 0x0100}] ;# hold dp_reset=1
    set_cmd $vio $p_out [expr {$base | 0x001E}] ;# assert gt_tx/rx + core_tx/rx reset
    after 200
    set_cmd $vio $p_out [expr {$base | 0x0014}] ;# release tx resets, keep rx resets
    after 200
    set_cmd $vio $p_out $base                   ;# release rx resets, keep dp_reset=1
    after 500
    set_cmd $vio $p_out [expr {$lb_bits | $rsfec_bit}] ;# release dp_reset
    after 300
}

proc run_timed_bench {vio p_out tag lb_bits rsfec_bit prof_bits duration_sec} {
    # Reset datapath & counters with profile selected
    set base [expr {$lb_bits | $rsfec_bit | $prof_bits}]
    set_cmd $vio $p_out [expr {$base | 0x0100}] ;# dp_reset=1
    after 150
    set_cmd $vio $p_out $base                   ;# dp_reset=0
    after 150
    read_sample $vio "${tag}_pre"

    # Start generator
    set_cmd $vio $p_out [expr {$base | 0x0200}] ;# gen_enable=1

    set elapsed 0
    set step [expr {$duration_sec >= 10 ? 10 : 1}]
    while {$elapsed < $duration_sec + 5} {
        after [expr {$step * 1000}]
        incr elapsed $step
        set res [read_sample $vio "${tag}_t${elapsed}s"]
        set done [lindex $res 2]
        if {$done == 1} {
            break
        }
    }
    # Allow final frames to drain through CMAC + RX FIFO + Checker
    after 400
    set final [read_sample $vio "${tag}_final"]
    # Stop generator
    set_cmd $vio $p_out $base
    return $final
}

# Phase 1: Normal (no cable, 3'b000, RS-FEC OFF)
configure_link $vio $p_out 0x0000 0x0000
after 300
read_sample $vio "normal_no_cable"

# Phase 2: Near-End PMA (3'b010), RS-FEC OFF, 1s MTU 9000
configure_link $vio $p_out 0x0040 0x0000
set r2 [run_timed_bench $vio $p_out "pma_nofec_mtu9000_1s" 0x0040 0x0000 0x1000 1]

# Phase 3: Near-End PMA (3'b010), RS-FEC ON, 1s MTU 9000
configure_link $vio $p_out 0x0040 0x0400
set r3 [run_timed_bench $vio $p_out "pma_rsfec_mtu9000_1s" 0x0040 0x0400 0x1000 1]

# Phase 4: Near-End PMA (3'b010), RS-FEC ON, 1s MTU 1500
set r4 [run_timed_bench $vio $p_out "pma_rsfec_mtu1500_1s" 0x0040 0x0400 0x2000 1]

# Phase 5: Near-End PMA (3'b010), RS-FEC ON, 1s 64B min-size UDP
set r5 [run_timed_bench $vio $p_out "pma_rsfec_64b_1s" 0x0040 0x0400 0x3000 1]

# Phase 6: Core 2 Primary Acceptance: Near-End PMA (3'b010), RS-FEC ON, 60.0s CONTINUOUS MTU 9000
set r6 [run_timed_bench $vio $p_out "pma_rsfec_mtu9000_60s" 0x0040 0x0400 0x0000 60]

# Return cleanly to Normal External Mode (RS-FEC ON, idle)
configure_link $vio $p_out 0x0000 0x0400
read_sample $vio "post_normal_rsfec_ready"

close_hw_target
disconnect_hw_server
close_hw_manager
puts AF_CORE100G_BASE_BOARD_TEST_COMPLETE
