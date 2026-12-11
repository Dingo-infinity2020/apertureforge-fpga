# Board-independent volatile configuration sequence. The caller provides bus_read/bus_write.
proc require_bits {address mask expected} {
    set actual [bus_read $address]
    if {($actual & $mask) != ($expected & $mask)} {
        error [format "Readback mismatch register %d mask %02x expected %02x actual %02x" $address $mask $expected $actual]
    }
    return $actual
}
proc masked_write {address value mask} {
    set before [bus_read $address]
    set after [expr {($before & (255 ^ $mask)) | ($value & $mask)}]
    if {$before != $after} {bus_write $address $after}
    require_bits $address $mask $value
}
proc select_page {page} {
    masked_write 255 $page 1
}
proc wait_status {mask} {
    set until [expr {[clock milliseconds] + 2000}]
    while {[clock milliseconds] < $until} {
        if {([bus_read 218] & $mask) == 0} {return}
        after 10
    }
    error [format "Si5338 status timeout, mask %02x" $mask]
}
proc take_backup {rows} {
    set saved [dict create]
    set old_page 0
    try {
        foreach row $rows {
            lassign $row page address value mask
            if {$page != $old_page} {select_page $page; set old_page $page}
            dict set saved $page,$address [bus_read $address]
        }
    } finally {
        select_page 0
    }
    foreach address {230 241} {dict set saved 0,$address [bus_read $address]}
    return $saved
}
proc restore_backup {rows saved} {
    select_page 0
    masked_write 230 16 16
    set old_page 0
    foreach row $rows {
        lassign $row page address value mask
        if {$page != $old_page} {select_page $page; set old_page $page}
        masked_write $address [dict get $saved $page,$address] $mask
    }
    select_page 0
    masked_write 241 [dict get $saved 0,241] 255
    masked_write 230 [dict get $saved 0,230] 31
}
proc configure_si5338 {rows saved} {
    masked_write 230 16 16
    masked_write 241 128 128
    set old_page 0
    foreach row $rows {
        lassign $row page address value mask
        if {$page != $old_page} {select_page $page; set old_page $page}
        require_bits $address $mask [dict get $saved $page,$address]
        masked_write $address $value $mask
    }
    select_page 0
    wait_status 4
    masked_write 49 0 128
    bus_write 246 2
    after 25
    masked_write 241 101 255
    # Internal feedback uses the vendor demo's LOS_CLKIN/PLL_LOL/SYS_CAL mask.
    wait_status 21
    masked_write 45 [bus_read 235] 255
    masked_write 46 [bus_read 236] 255
    masked_write 47 [expr {20 | ([bus_read 237] & 3)}] 63
    masked_write 49 128 128
    wait_status 21
    masked_write 230 0 31
    require_bits 218 21 0
}
