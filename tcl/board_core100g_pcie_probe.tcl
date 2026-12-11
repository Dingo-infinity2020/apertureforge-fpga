# Stage B3 Board Probe & Mode Controller for AF000010 (af_board_core100g_pcie)
# Usage:
#   vivado -mode batch -notrace -source board_core100g_pcie_probe.tcl -tclargs <hw_server_url> <bit> <ltx> <action>
# Actions:
#   program_ext    : Program volatile SRAM, enable RS-FEC + ARP + Dynamic Peer Echo (0x018C00), verify 100GbE + PCIe VIO
#   read           : Refresh and print VIO telemetry (no reprogram)
#   pcie_egress_on : Switch app_rx egress to PCIe C2H Bridge with drop-on-full (0x618C00)
#   pcie_egress_off: Restore 100GbE Dynamic Peer Echo mode (0x018C00)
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
    set sw   [get_val status_word]
    set refc [get_val refclk_counts]
    set txu  [get_val txusr_counts]
    set rxu  [get_val rxusr_counts]
    set axic [get_val axiclk_counts]

    set s0   [get_val snap_data_sys_1]
    set uok  [get_val snap_data_sys_2]
    set gpk  [get_val snap_data_sys_3]
    set cpk  [get_val snap_data_sys_4]
    set cby  [get_val snap_data_sys_5]
    set s5   [get_val snap_data_sys_6]
    set s6   [get_val snap_data_sys_7]
    set s7   [get_val snap_data_sys_8]
    set corr [get_val snap_data_sys_9]
    set unc  [get_val snap_data_sys_10]
    set s10  [get_val snap_data_sys_11]
    set s11  [get_val snap_data_sys_12]
    set brin [get_val snap_data_sys_13]
    set brdr [get_val snap_data_sys]
    set brot [get_val snap_pcie_sys_1]
    set brbt [get_val snap_pcie_sys]

    # status_word bitfields
    set pg       [expr {$sw & 0xf}]
    set lv       [expr {($sw >> 12) & 0xffff}]
    set arp_en   [expr {($lv >> 0) & 1}]
    set pcie_eg  [expr {($lv >> 1) & 1}]
    set aln      [expr {($lv >> 4) & 1}]
    set rxs      [expr {($lv >> 5) & 1}]
    set lf       [expr {($lv >> 6) & 1}]
    set rf       [expr {($lv >> 7) & 1}]
    set rsf      [expr {($lv >> 11) & 1}]
    set echo     [expr {($lv >> 14) & 1}]
    set lnk_up   [expr {($sw >> 28) & 1}]
    set axi_rstn [expr {($sw >> 29) & 1}]
    set perstn   [expr {($sw >> 30) & 1}]
    set msi_en   [expr {($sw >> 31) & 1}]

    set am       [expr {($s0 >> 28) & 0xf}]
    set fill     [expr {$s5 & 0xffff}]
    set peak     [expr {($s5 >> 16) & 0xffff}]
    set uerr     [expr {$s7 & 0xffff}]
    set bfcs     [expr {($s7 >> 16) & 0xffff}]
    set arpq     [expr {$s10 & 0xffff}]
    set arpr     [expr {($s10 >> 16) & 0xffff}]
    set gaps     [expr {$s11 & 0xffff}]
    set ooos     [expr {($s11 >> 16) & 0xffff}]

    # Frequencies in MHz (sample window is 10,000,000 cycles of 100 MHz = 0.1 s)
    set ref_mhz  [expr {$refc / 100000.0}]
    set txu_mhz  [expr {$txu  / 100000.0}]
    set axi_mhz  [expr {$axic / 100000.0}]

    puts [format "VIO_%s pg=0x%x ref=%.3fM txu=%.3fM axi=%.3fM aln=%d rxs=%d lf=%d rf=%d rsf=%d am=0x%x echo=%d pcie_eg=%d lnk_up=%d axi_rstn=%d perstn=%d msi=%d uok=%u fill=%u peak=%u uerr=%u bfcs=%u corr=%u unc=%u arp_req=%u arp_rep=%u seq_gap=%u seq_ooo=%u br_in=%u br_drop=%u br_out=%u br_beats=%u" \
        $tag $pg $ref_mhz $txu_mhz $axi_mhz $aln $rxs $lf $rf $rsf $am $echo $pcie_eg $lnk_up $axi_rstn $perstn $msi_en $uok $fill $peak $uerr $bfcs $corr $unc $arpq $arpr $gaps $ooos $brin $brdr $brot $brbt]
}

if {$action eq "program_ext"} {
    # External Dynamic Echo + ARP + RS-FEC ON (0x018C00), PCIe egress OFF
    set_cmd $p_out 018D1E
    after 200
    set_cmd $p_out 018D00
    after 800
    set_cmd $p_out 018C00
    after 600
    dump_vio $vio EXT_READY
} elseif {$action eq "pcie_egress_on"} {
    # Enable PCIe C2H egress (bit 21) + drop-on-full (bit 22) -> 0x618C00, clear counters
    set_cmd $p_out 618D00
    after 200
    set_cmd $p_out 618C00
    after 600
    dump_vio $vio PCIE_EGRESS_ON
} elseif {$action eq "pcie_lpbk_on"} {
    # Enable PCIe H2C->C2H loopback (bit 23) -> 0x818C00
    set_cmd $p_out 818C00
    after 400
    dump_vio $vio PCIE_LPBK_ON
} elseif {$action eq "pcie_egress_off"} {
    set_cmd $p_out 018C00
    after 600
    dump_vio $vio PCIE_EGRESS_OFF
} elseif {$action eq "read"} {
    dump_vio $vio READ
}

close_hw_target
disconnect_hw_server
close_hw_manager
