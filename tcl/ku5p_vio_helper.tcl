# Usage: vivado -mode batch -nojournal -nolog -source tcl/ku5p_vio_helper.tcl -tclargs [set|read] [val_hex] [dp_reset_pulse]
# Repo-tracked KU5P VIO helper with BSCAN constant-zero bit-slip retry guard.
set mode [lindex $argv 0]
set val_hex [lindex $argv 1]
set do_pulse [lindex $argv 2]

open_hw_manager
connect_hw_server -url localhost:3146 -allow_non_jtag
open_hw_target [get_hw_targets *210279918483A*]
set dev [lindex [get_hw_devices xcku5p*] 0]
current_hw_device $dev
set_property PROBES.FILE {/home/dingjl/apertureforge/build/cx-ku5p-r5-b1-20261213-01/af_board_r5_array_tod.ltx} $dev
refresh_hw_device $dev
set usr_acc [get_property REGISTER.USR_ACCESS $dev]
set v [lindex [get_hw_vios] 0]
set p_cmd [get_hw_probes -of_objects $v *vio_cmd*]

if {$mode eq "set"} {
    set_property OUTPUT_VALUE $val_hex $p_cmd
    commit_hw_vio $p_cmd
    if {$do_pulse eq "1"} {
        set v_int [scan $val_hex %x]
        set v_rst [format %07x [expr {$v_int | 0x100}]]
        set_property OUTPUT_VALUE $v_rst $p_cmd
        commit_hw_vio $p_cmd
        after 100
        set_property OUTPUT_VALUE $val_hex $p_cmd
        commit_hw_vio $p_cmd
        after 250
    } else {
        after 250
    }
}

# In af_board_r5_array_tod.sv, snap_data_sys_1[27:22] are hardwired to 6'd0.
# Non-zero bits[27:22] mathematically indicate a transient JTAG/BSCAN shift glitch
# (not a real CMAC unlock, whose bits[27:22] remain 0); retry up to 3 times.
set p_locks [get_hw_probes -of_objects $v *snap_data_sys_1]
set p_locks_exact ""
foreach p $p_locks {
    if {[get_property NAME $p] eq "snap_data_sys_1"} {
        set p_locks_exact $p
        break
    }
}
for {set attempt 1} {$attempt <= 3} {incr attempt} {
    refresh_hw_vio $v
    if {$p_locks_exact ne ""} {
        set lv_hex [get_property INPUT_VALUE $p_locks_exact]
        if {[scan $lv_hex %x lv_int] == 1} {
            if {($lv_int & 0x0FC00000) == 0} {
                break
            }
            puts "VIO_BSCAN_SLIP_RETRY attempt=$attempt snap_data_sys_1=0x$lv_hex"
            after 150
        }
    } else {
        break
    }
}

puts "JSON_START"
puts "USR_ACCESS=$usr_acc"
foreach p [get_hw_probes -of_objects $v] {
    set nm [get_property NAME $p]
    if {[string match "<const*" $nm]} { continue }
    set iv ""
    set ov ""
    catch { set iv [get_property INPUT_VALUE $p] }
    catch { set ov [get_property OUTPUT_VALUE $p] }
    if {$iv ne ""} {
        puts "IN:$nm=$iv"
    } elseif {$ov ne ""} {
        puts "OUT:$nm=$ov"
    }
}
puts "JSON_END"
close_hw_target
disconnect_hw_server
exit
