# Read live KU5P JTAG SYSMON telemetry (Die Temperature, VCCINT, VCCBRAM, VCCAUX)
set label  [expr {$argc >= 1 ? [lindex $argv 0] : "SAMPLE"}]
set n_samp [expr {$argc >= 2 ? [lindex $argv 1] : 5}]

open_hw_manager
connect_hw_server -url localhost:3146
open_hw_target
set dev [lindex [get_hw_devices xcku5p*] 0]
current_hw_device $dev
refresh_hw_device $dev

set sm [lindex [get_hw_sysmons -of_objects $dev] 0]
set temp_sum 0.0
set vccint_sum 0.0
set vccbram_sum 0.0
set vccaux_sum 0.0

for {set i 0} {$i < $n_samp} {incr i} {
    refresh_hw_sysmon $sm
    set t  [get_property TEMPERATURE $sm]
    set vi [get_property VCCINT $sm]
    set vb [get_property VCCBRAM $sm]
    set va [get_property VCCAUX $sm]
    puts "SYSMON_${label}\[$i\] temp_c=$t vccint=$vi vccbram=$vb vccaux=$va"
    set temp_sum    [expr {$temp_sum + double($t)}]
    set vccint_sum  [expr {$vccint_sum + double($vi)}]
    set vccbram_sum [expr {$vccbram_sum + double($vb)}]
    set vccaux_sum  [expr {$vccaux_sum + double($va)}]
    after 200
}

puts [format "SYSMON_%s_AVG temp_c=%.2f vccint=%.4f vccbram=%.4f vccaux=%.4f" \
    $label \
    [expr {$temp_sum / $n_samp}] \
    [expr {$vccint_sum / $n_samp}] \
    [expr {$vccbram_sum / $n_samp}] \
    [expr {$vccaux_sum / $n_samp}]]

close_hw_target
disconnect_hw_server
close_hw_manager
exit 0
