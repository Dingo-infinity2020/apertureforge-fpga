# Non-destructive external link probe for AF000006 (no SRAM reprogram, no Flash/Si5338 touch).
set ltx [lindex $argv 0]
set url [lindex $argv 1]

open_hw_manager
connect_hw_server -url $url -allow_non_jtag
open_hw_target
set dev [lindex [get_hw_devices xcku5p*] 0]
current_hw_device $dev
set_property PROBES.FILE $ltx $dev
set_property FULL_PROBES.FILE $ltx $dev
refresh_hw_device $dev
puts "USR_ACCESS=[get_property REGISTER.USR_ACCESS $dev]"

set vio [lindex [get_hw_vios] 0]
set_property INPUT_VALUE_RADIX HEX [get_hw_probes -of_objects $vio -filter {TYPE==vio_input}]
set_property OUTPUT_VALUE_RADIX HEX [get_hw_probes -of_objects $vio -filter {TYPE==vio_output}]
set p_out [get_hw_probes -of_objects $vio -filter {TYPE==vio_output}]

array set P {}
foreach {k nm} {
    pg pg_sys win window_id_reg live live_sys
    refclk refclk_counts txusr txusr_counts rxusr rxusr_counts
    s0 snap_data_sys_1 s13 snap_data_sys_14 s14 snap_data_sys
} {
    set P($k) [get_hw_probes -of_objects $vio -filter "TYPE==vio_input && NAME==$nm"]
}

proc dump {vio tag} {
    global P
    refresh_hw_vio $vio
    foreach k [array names P] {
        set v($k) [expr {"0x[get_property INPUT_VALUE $P($k)]"}]
    }
    set lv $v(live)
    set aln  [expr {($lv >> 2) & 1}]
    set rxs  [expr {($lv >> 3) & 1}]
    set lf   [expr {($lv >> 4) & 1}]
    set rf   [expr {($lv >> 5) & 1}]
    set hber [expr {($lv >> 6) & 1}]
    set mis  [expr {($lv >> 7) & 1}]
    set aerr [expr {($lv >> 8) & 1}]
    set rsf_aln   [expr {($lv >> 9) & 1}]
    set rsf_hiser [expr {($lv >> 10) & 1}]
    set rsf_en    [expr {($lv >> 13) & 1}]
    set blk [format "0x%05x" [expr {$v(s0) & 0xFFFFF}]]
    set modprsl [expr {($v(s0) >> 20) & 1}]
    set intl    [expr {($v(s0) >> 21) & 1}]
    set am  [format "0x%x" [expr {($v(s0) >> 28) & 0xF}]]
    puts "EXT tag=$tag pg=[format 0x%x $v(pg)] modprsl=$modprsl intl=$intl refclk=$v(refclk) txusr=$v(txusr) rxusr=$v(rxusr) aln=$aln rxs=$rxs lf=$lf rf=$rf hber=$hber mis=$mis aerr=$aerr blk=$blk rsf_en=$rsf_en rsf_aln=$rsf_aln am=$am hiser=$rsf_hiser corr=$v(s13) uncor=$v(s14)"
}

proc set_cmd {p_out val} {
    set_property OUTPUT_VALUE [format "%04X" $val] $p_out
    commit_hw_vio $p_out
}

proc reset_link {p_out rsfec} {
    set base [expr {$rsfec | 0x0100}]
    set_cmd $p_out [expr {$base | 0x001E}]
    after 200
    set_cmd $p_out [expr {$base | 0x0014}]
    after 200
    set_cmd $p_out $base
    after 1500
    set_cmd $p_out $rsfec
    after 500
}

dump $vio "as_is"
reset_link $p_out 0x0400
dump $vio "ext_rsfec_on"
reset_link $p_out 0x0000
dump $vio "ext_rsfec_off"
reset_link $p_out 0x0400
dump $vio "ext_rsfec_on_final"

close_hw_target
disconnect_hw_server
close_hw_manager
