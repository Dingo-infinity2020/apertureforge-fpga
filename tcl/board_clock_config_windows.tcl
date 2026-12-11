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
