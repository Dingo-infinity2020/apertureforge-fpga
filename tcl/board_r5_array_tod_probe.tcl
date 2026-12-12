# Stage R5 Board Probe & Mode Controller for AF000014 (af_board_r5_array_tod)
# Usage:
#   vivado -mode batch -notrace -source board_r5_array_tod_probe.tcl -tclargs <hw_server_url> <bit> <ltx> <action>
# Actions:
#   program_r5_pcie  : Program volatile SRAM, enable 100GbE -> 128KB Bridge -> PCIe C2H (drop_full=1, filter_dis=0, 0x0618C00)
#   r5_pcie_strict   : Switch to strict IP/MAC filter + lossless backpressure (drop_full=0, filter_dis=0, 0x0218C00)
#   r5_pcie_promisc  : Switch to filter_dis=1 + drop_full=1 for multi-board/direct T510 debug (0x061CC00)
#   r5_pcie_reset    : Pulse dp_reset in R5 PCIe mode (0x0618D00 -> 0x0618C00)
#   echo_on          : Restore 100GbE Dynamic Peer Echo mode (0x0018C00)
#   read             : Refresh and print VIO telemetry (no reprogram)
set url    [lindex $argv 0]
set bit    [lindex $argv 1]
set ltx    [lindex $argv 2]
set action [lindex $argv 3]

open_hw_manager
connect_hw_server -url $url -allow_non_jtag
open_hw_target [lindex [get_hw_targets *210279918483A*] 0]
set dev [lindex [get_hw_devices xcku5p*] 0]
current_hw_device $dev

if {$action eq "program_r5_pcie"} {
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

proc set_cmd {p_out hex7} {
    set_property OUTPUT_VALUE $hex7 $p_out
    commit_hw_vio $p_out
}

proc dump_vio {vio tag} {
    refresh_hw_vio $vio
    set sw     [get_val status_word]
    set refc   [get_val refclk_counts]
    set txu    [get_val txusr_counts]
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

    set brot   [get_val snap_pcie_sys_1]
    set brbt   [get_val snap_pcie_sys_2]
    set r5_b0  [get_val snap_pcie_sys_9]
    set r5_b1  [get_val snap_pcie_sys_10]
    set r5_gap [get_val snap_pcie_sys_11]
    set r5_mb  [get_val snap_pcie_sys_12]
    set r5_pps [get_val snap_pcie_sys]

    set r5_gap0 [expr {$r5_gap & 0xffff}]
    set r5_gap1 [expr {($r5_gap >> 16) & 0xffff}]
    set r5_bad  [expr {$r5_mb & 0xffff}]
    set r5_mask [expr {($r5_mb >> 16) & 0xffff}]

    set pg       [expr {$sw & 0xf}]
    set lv       [expr {($sw >> 12) & 0xffff}]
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

    puts [format "VIO_%s pg=0x%x ref=%.3fM txu=%.3fM axi=%.3fM aln=%d rxs=%d rsf=%d am=0x%x lnk=%d rstn=%d uok=%u utx=%u peak=%u uerr=%u bfcs=%u corr=%u unc=%u br_in=%u br_drop=%u br_out=%u br_beats=%u r5_b0=%u r5_b1=%u r5_gap0=%u r5_gap1=%u r5_bad=%u r5_mask=0x%04x r5_pps=%u"         $tag $pg $ref_mhz $txu_mhz $axi_mhz $aln $rxs $rsf $am $lnk_up $axi_rstn $uok $utx $peak $uerr $bfcs $corr $unc $brin $brdr $brot $brbt $r5_b0 $r5_b1 $r5_gap0 $r5_gap1 $r5_bad $r5_mask $r5_pps]
}

if {$action eq "program_r5_pcie"} {
    set_cmd $p_out 0618D1E
    after 200
    set_cmd $p_out 0618D00
    after 800
    set_cmd $p_out 0618C00
    after 600
    dump_vio $vio R5_PCIE_READY
} elseif {$action eq "r5_pcie_strict"} {
    set_cmd $p_out 0218D00
    after 200
    set_cmd $p_out 0218C00
    after 400
    dump_vio $vio R5_PCIE_STRICT
} elseif {$action eq "r5_pcie_promisc"} {
    set_cmd $p_out 061CD00
    after 200
    set_cmd $p_out 061CC00
    after 400
    dump_vio $vio R5_PCIE_PROMISC
} elseif {$action eq "r5_pcie_reset"} {
    set_cmd $p_out 0618D00
    after 200
    set_cmd $p_out 0618C00
    after 400
    dump_vio $vio R5_PCIE_CLEAN
} elseif {$action eq "echo_on"} {
    set_cmd $p_out 0018C00
    after 400
    dump_vio $vio ECHO_READY
} elseif {$action eq "read"} {
    dump_vio $vio READ
}

close_hw_target
disconnect_hw_server
close_hw_manager
