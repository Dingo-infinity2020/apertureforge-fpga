# Phase 3 KU5P Board Programmer & VIO Telemetry Controller for AF000030 (af_board_core100g_pcie_phonon)
# Usage:
#   vivado -mode batch -notrace -nojournal -nolog -source tcl/ku5p_phonon_program_vio.tcl -tclargs <hw_server_url> <bit> <ltx> <action>
# Actions:
#   program_pcie          : Program KU5P volatile SRAM, reset datapath, enable Phonon 2x128 -> PCIe C2H (0x121C400)
#   phonon_reset          : Pulse dp_reset + kids_rst in Phonon PCIe mode (0x121C500 -> 0x121C400, raw_tee=0)
#   phonon_reset_raw_tee  : Pulse dp_reset + kids_rst with Raw FAST_IQ + 0xAF20 dual-output tee enabled (0x921C500 -> 0x921C400)
#   phonon_flush          : Pulse vio_flush_en (bit 26) with raw_tee=0 (0x521C400 -> 0x121C400)
#   phonon_flush_raw_tee  : Pulse vio_flush_en (bit 26) with raw_tee=1 (0xD21C400 -> 0x921C400)
#   pcie_lpbk             : Enable PCIe H2C <-> C2H loopback (0x081C400)
#   read                  : Refresh and print VIO telemetry (no reprogram)
set url    [lindex $argv 0]
set bit    [lindex $argv 1]
set ltx    [lindex $argv 2]
set action [lindex $argv 3]

regsub -nocase {^tcp:} $url "" url
open_hw_manager
connect_hw_server -url $url -allow_non_jtag
set ku_target ""
foreach t [get_hw_targets] {
    open_hw_target $t
    set devs [get_hw_devices -quiet xcku5p*]
    if {[llength $devs] > 0} {
        set ku_target $t
        break
    }
    close_hw_target $t
}
if {$ku_target eq ""} {
    error "No xcku5p device found on $url"
}
set dev [lindex [get_hw_devices xcku5p*] 0]
current_hw_device $dev

if {$action eq "program_pcie"} {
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

proc set_cmd {p_out hexv} {
    set cur [get_property OUTPUT_VALUE $p_out]
    set nch [string length $cur]
    if {$nch < 7} { set nch 7 }
    set val [format "%0${nch}X" [expr {"0x$hexv"}]]
    set_property OUTPUT_VALUE $val $p_out
    commit_hw_vio $p_out
}

proc dump_vio {vio tag} {
    global p_out
    refresh_hw_vio $vio
    set cmd_hex [get_property OUTPUT_VALUE $p_out]
    set cmd_val [expr {"0x$cmd_hex"}]
    set ring_snap_en [expr {($cmd_val >> 28) & 1}]
    set npu_en       [expr {($cmd_val >> 29) & 1}]

    set sw     [get_val status_word]
    set refc   [get_val refclk_counts]
    set txu    [get_val txusr_counts]
    set rxu    [get_val rxusr_counts]
    set axic   [get_val axiclk_counts]

    set s0     [get_val snap_data_sys_1]
    set uok    [get_val snap_data_sys_2]
    set utx    [get_val snap_data_sys_5]
    set s5     [get_val snap_data_sys_6]
    set s7     [get_val snap_data_sys_8]
    set corr   [get_val snap_data_sys_9]
    set unc    [get_val snap_data_sys_10]
    set brin   [get_val snap_data_sys_13]
    set brdr   [get_val snap_data_sys]

    # 12 x 32-bit PCIE/Phonon snapshot (AF000030)
    set brot     [get_val snap_pcie_sys_1]
    set brbt     [get_val snap_pcie_sys_2]
    set ph_samp  [get_val snap_pcie_sys_3]
    set ph_trig  [get_val snap_pcie_sys_4]
    set ph_s_b   [get_val snap_pcie_sys_5]
    set ph_b_g   [get_val snap_pcie_sys_6]
    set ph_bad_c [get_val snap_pcie_sys_7]
    set in_pkts  [get_val snap_pcie_sys_8]
    set dropped  [get_val snap_pcie_sys_9]
    set ph_d_g   [get_val snap_pcie_sys_10]
    set ph_o_o   [get_val snap_pcie_sys_11]
    set ph_e_r   [get_val snap_pcie_sys]

    set ev_single     [expr {$ph_s_b & 0xffff}]
    set ev_burst      [expr {($ph_s_b >> 16) & 0xffff}]
    set bursts        [expr {$ph_b_g & 0xffff}]
    set ev_glitch     [expr {($ph_b_g >> 16) & 0xffff}]
    set bad_pkts      [expr {$ph_bad_c & 0xffff}]
    set cfg_wr        [expr {($ph_bad_c >> 16) & 0xffff}]
    set seq_gaps      [expr {$ph_d_g & 0xffff}]
    set dup_pkts      [expr {($ph_d_g >> 16) & 0xffff}]
    set ooo_pkts      [expr {$ph_o_o & 0xffff}]
    set overload      [expr {($ph_o_o >> 16) & 0xffff}]
    set ph_er_lo      [expr {$ph_e_r & 0xffff}]
    set ph_er_hi      [expr {($ph_e_r >> 16) & 0xffff}]
    if {$ring_snap_en == 1} {
        set ph_snaps_emitted $ph_er_lo
        set raw_tee_drops    0
    } else {
        set ph_snaps_emitted 0
        set raw_tee_drops    $ph_er_lo
    }
    if {$npu_en == 1} {
        set npu_inferences $ph_er_hi
        set epoch_sw       0
    } else {
        set npu_inferences 0
        set epoch_sw       $ph_er_hi
    }

    set pg       [expr {$sw & 0xf}]
    set lv       [expr {($sw >> 12) & 0xffff}]
    set kids_en  [expr {($lv >> 1) & 1}]
    set aln      [expr {($lv >> 4) & 1}]
    set rxs      [expr {($lv >> 5) & 1}]
    set rsf      [expr {($lv >> 11) & 1}]
    set lnk_up   [expr {($sw >> 28) & 1}]
    set axi_rstn [expr {($sw >> 29) & 1}]

    set am       [expr {($s0 >> 28) & 0xf}]
    set peak     [expr {($s5 >> 16) & 0xffff}]
    set uerr     [expr {$s7 & 0xffff}]
    set bfcs     [expr {($s7 >> 16) & 0xffff}]

    set ref_mhz  [expr {$refc / 100000.0}]
    set txu_mhz  [expr {$txu  / 100000.0}]
    set axi_mhz  [expr {$axic / 100000.0}]

    puts [format "VIO_%s pg=0x%x ref=%.3fM txu=%.3fM axi=%.3fM aln=%d rxs=%d rsf=%d am=0x%x kids=%d lnk=%d rstn=%d uok=%u utx=%u peak=%u uerr=%u bfcs=%u corr=%u unc=%u br_in=%u br_drop=%u br_out=%u br_beats=%u ph_pkts=%u ph_samp=%u ph_cfg=%u ph_bad=%u ph_trig=%u ev_single=%u ev_burst=%u ev_glitch=%u bursts=%u ph_drop=%u seq_gaps=%u dup_pkts=%u ooo_pkts=%u overload=%u ring_snap_en=%d npu_en=%d epoch_sw=%u raw_tee_drops=%u ph_snaps_emitted=%u npu_inferences=%u" \
        $tag $pg $ref_mhz $txu_mhz $axi_mhz $aln $rxs $rsf $am $kids_en $lnk_up $axi_rstn $uok $utx $peak $uerr $bfcs $corr $unc $brin $brdr $brot $brbt $in_pkts $ph_samp $cfg_wr $bad_pkts $ph_trig $ev_single $ev_burst $ev_glitch $bursts $dropped $seq_gaps $dup_pkts $ooo_pkts $overload $ring_snap_en $npu_en $epoch_sw $raw_tee_drops $ph_snaps_emitted $npu_inferences]
}

if {$action eq "program_pcie"} {
    set_cmd $p_out 121C51E
    after 200
    set_cmd $p_out 121C500
    after 600
    set_cmd $p_out 121C400
    after 500
    dump_vio $vio PHONON_PCIE_READY
} elseif {$action eq "phonon_reset"} {
    set_cmd $p_out 121C500
    after 150
    set_cmd $p_out 121C400
    after 300
    dump_vio $vio PHONON_RESET
} elseif {$action eq "phonon_reset_raw_tee"} {
    set_cmd $p_out 921C500
    after 150
    set_cmd $p_out 921C400
    after 300
    dump_vio $vio PHONON_RESET_RAW_TEE
} elseif {$action eq "phonon_flush"} {
    set_cmd $p_out 521C400
    after 50
    set_cmd $p_out 121C400
    after 150
    dump_vio $vio PHONON_FLUSH
} elseif {$action eq "phonon_flush_raw_tee"} {
    set_cmd $p_out D21C400
    after 50
    set_cmd $p_out 921C400
    after 150
    dump_vio $vio PHONON_FLUSH_RAW_TEE
} elseif {$action eq "phonon_reset_ring_snap"} {
    set_cmd $p_out 1121C500
    after 150
    set_cmd $p_out 1121C400
    after 300
    dump_vio $vio PHONON_RESET_RING_SNAP
} elseif {$action eq "phonon_flush_ring_snap"} {
    set_cmd $p_out 1521C400
    after 50
    set_cmd $p_out 1121C400
    after 150
    dump_vio $vio PHONON_FLUSH_RING_SNAP
} elseif {$action eq "phonon_reset_ring_snap_npu"} {
    set_cmd $p_out 3121C500
    after 150
    set_cmd $p_out 3121C400
    after 300
    dump_vio $vio PHONON_RESET_RING_SNAP_NPU
} elseif {$action eq "phonon_flush_ring_snap_npu"} {
    set_cmd $p_out 3521C400
    after 50
    set_cmd $p_out 3121C400
    after 150
    dump_vio $vio PHONON_FLUSH_RING_SNAP_NPU
} elseif {$action eq "phonon_reset_raw_tee_npu"} {
    set_cmd $p_out 2921C500
    after 150
    set_cmd $p_out 2921C400
    after 300
    dump_vio $vio PHONON_RESET_RAW_TEE_NPU
} elseif {$action eq "phonon_flush_raw_tee_npu"} {
    set_cmd $p_out 2D21C400
    after 50
    set_cmd $p_out 2921C400
    after 150
    dump_vio $vio PHONON_FLUSH_RAW_TEE_NPU
} elseif {$action eq "pcie_lpbk"} {
    set_cmd $p_out 081C400
    after 200
    dump_vio $vio PCIE_LPBK
} elseif {$action eq "read"} {
    dump_vio $vio READ
} else {
    error "Unknown action: $action"
}

close_hw_target
disconnect_hw_server
close_hw_manager
exit 0
