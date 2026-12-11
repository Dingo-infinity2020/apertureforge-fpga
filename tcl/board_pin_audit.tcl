set build [file normalize [lindex $argv 0]]
set checkpoint [file normalize [lindex $argv 1]]
open_checkpoint $checkpoint
foreach name {AB21 K7 K6 P7 P6 D2 M2 F7 N5} {
 set pin [get_package_pins -quiet $name]
 if {[llength $pin]!=1} {error "Package pin missing: $name"}
 report_property -all -file [file join $build pin_$name.txt] $pin
}
report_property -all -file [file join $build design_properties.txt] [current_design]
puts AF_PACKAGE_PIN_AUDIT_COMPLETE
exit 0
