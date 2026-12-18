set bit_file [file normalize [lindex $argv 0]]
if {$argc != 1 || ![file isfile $bit_file]} {
    error "usage: xsdb tcl/t510_r4_8t8r_bringup.tcl <path-to-t510_board_r4_8t8r_top.bit>"
}
set psu_tcl  "/home/dingjl/apertureforge/build/cx-t510-r4-lp-20261213-06/psu_init.tcl"
connect -url tcp:localhost:3146

puts "=== JTAG TARGETS ==="
puts [targets]

# 1. Reset PSU & Program PL bitstream ONLY on T510 (never touch KU5P!)
targets -set -filter {name =~ "PSU" && jtag_cable_serial =~ "*210279736335A*"}
rst -system
after 500

targets -set -filter {name =~ "PS TAP" && jtag_cable_serial =~ "*210279736335A*"}
fpga -file $bit_file
puts "FPGA_PROGRAMMED_OK"

# 2. Initialize ZynqMP PS via psu_init.tcl
targets -set -filter {name =~ "PSU" && jtag_cable_serial =~ "*210279736335A*"}
source $psu_tcl
psu_init
after 200
psu_post_config
after 200
psu_ps_pl_isolation_removal
psu_ps_pl_reset_config
after 100
configparams force-mem-access 1
puts "PSU_INIT_OK"

set ver [lindex [mrd -value 0x8008000C] 0]
set cap [lindex [mrd -value 0x8008003C] 0]
puts [format "ENG_VERSION = 0x%08X  CAP_INFO = 0x%08X" $ver $cap]
if {($ver != 0xAF510007 && $ver != 0xAF510008) || $cap != 0x08080001} {
    error "unexpected T510 firmware or RFDC capability"
}

# 3. Configure PS GPIO Bank 1 (LMK_RESET, REF_SEL) & Bank 3 (LMK_SYNC)
set dirm1 [lindex [mrd -value 0xFF0A0244] 0]
mwr 0xFF0A0244 [expr {$dirm1 | 0x188}]
set oen1  [lindex [mrd -value 0xFF0A0248] 0]
mwr 0xFF0A0248 [expr {$oen1  | 0x188}]
set d1 [lindex [mrd -value 0xFF0A0044] 0]
mwr 0xFF0A0044 [expr {($d1 & ~0x188) | 0x108}]
after 50
mwr 0xFF0A0044 [expr {($d1 & ~0x188) | 0x100}]
after 50
mwr 0xFF0A02C4 0x1
mwr 0xFF0A02C8 0x1
mwr 0xFF0A004C 0x0

# 4. SPI_1 LMK04828 (245.76 MHz)
set SPI_BASE 0xFF050000
set SPI_CFG_IDLE   [expr {0x4229 | (0x7 << 10)}]
set SPI_CFG_ASSERT [expr {0x4229 | (0xE << 10)}]

proc spi_xfer24 {b0 b1 b2} {
    global SPI_BASE SPI_CFG_IDLE SPI_CFG_ASSERT
    mwr [expr {$SPI_BASE + 0x14}] 0x0
    mwr [expr {$SPI_BASE + 0x00}] $SPI_CFG_IDLE
    mwr [expr {$SPI_BASE + 0x14}] 0x1
    for {set k 0} {$k < 8} {incr k} {
        set sr [lindex [mrd -value [expr {$SPI_BASE + 0x04}]] 0]
        if {($sr & 0x10) == 0} { break }
        mrd -value [expr {$SPI_BASE + 0x20}]
    }
    mwr [expr {$SPI_BASE + 0x00}] $SPI_CFG_ASSERT
    mwr [expr {$SPI_BASE + 0x1C}] $b0
    mwr [expr {$SPI_BASE + 0x1C}] $b1
    mwr [expr {$SPI_BASE + 0x1C}] $b2
    after 2
    set r0 [lindex [mrd -value [expr {$SPI_BASE + 0x20}]] 0]
    set r1 [lindex [mrd -value [expr {$SPI_BASE + 0x20}]] 0]
    set r2 [lindex [mrd -value [expr {$SPI_BASE + 0x20}]] 0]
    mwr [expr {$SPI_BASE + 0x00}] $SPI_CFG_IDLE
    return [expr {$r2 & 0xFF}]
}

proc lmk_write {val} {
    set b0 [expr {($val >> 16) & 0xFF}]
    set b1 [expr {($val >> 8)  & 0xFF}]
    set b2 [expr {$val & 0xFF}]
    spi_xfer24 $b0 $b1 $b2
}

proc lmk_read {reg} {
    set b0 [expr {(($reg >> 8) & 0x1F) | 0x80}]
    set b1 [expr {$reg & 0xFF}]
    return [spi_xfer24 $b0 $b1 0x00]
}

set reg3 [lmk_read 0x003]
set reg6 [lmk_read 0x006]
puts [format "LMK_ID_PRE: reg3=0x%02X reg6=0x%02X" $reg3 $reg6]

set lmk_regs { 0x000090 0x000010 0x000200 0x000306 0x0004D0 0x00055B 0x000600 0x000C51 0x000D04 0x01000C 0x010155 0x010255 0x010300 0x010422 0x010500 0x0106F0 0x010755 0x01080C 0x010955 0x010A55 0x010B00 0x010C22 0x010D00 0x010EF0 0x010F15 0x01100C 0x011155 0x011255 0x011300 0x011402 0x011500 0x0116F0 0x011755 0x01180C 0x011955 0x011A55 0x011B00 0x011C02 0x011D00 0x011EF0 0x011F15 0x01200C 0x012155 0x012255 0x012300 0x012422 0x012500 0x0126F0 0x012705 0x01280C 0x012955 0x012A55 0x012B00 0x012C02 0x012D00 0x012EF0 0x012F55 0x01300C 0x013155 0x013255 0x013300 0x013402 0x013500 0x0136F0 0x013755 0x013825 0x013902 0x013A0C 0x013B00 0x013C00 0x013D08 0x013E03 0x013F00 0x014000 0x014100 0x014200 0x014351 0x0144FF 0x01457F 0x014638 0x01470A 0x014833 0x014940 0x014A0B 0x014B16 0x014C00 0x014D00 0x014EC0 0x014F7F 0x015003 0x015102 0x015200 0x015300 0x01547D 0x015503 0x015600 0x015700 0x01587D 0x015906 0x015A00 0x015BD4 0x015C20 0x015D00 0x015E00 0x015F13 0x016000 0x016101 0x016244 0x016300 0x016400 0x01650C 0x0171AA 0x017202 0x017C15 0x017D33 0x016600 0x016700 0x01680C 0x016959 0x016A20 0x016B00 0x016C00 0x016D00 0x016E3B 0x017300 0x018200 0x018300 0x018400 0x018500 0x018800 0x018900 0x018A00 0x018B00 0x1FFD00 0x1FFE00 0x1FFF53 }
foreach w $lmk_regs {
    lmk_write $w
    after 2
}
# Poll LMK04828 until BOTH PLL1 and PLL2 lock (up to 2.5 s) before starting RFDC tiles
set pll1 0
set pll2 0
for {set attempt 0} {$attempt < 10} {incr attempt} {
    after 250
    set r182 [lmk_read 0x182]
    set r183 [lmk_read 0x183]
    set r6   [lmk_read 0x006]
    set pll1 [expr {($r182 >> 1) & 1}]
    set pll2 [expr {($r183 >> 1) & 1}]
    if {$pll1 == 1 && $pll2 == 1} { break }
}
puts [format "LMK_POST: reg6=0x%02X reg182=0x%02X (PLL1=%d) reg183=0x%02X (PLL2=%d) attempts=%d" $r6 $r182 $pll1 $r183 $pll2 [expr {$attempt + 1}]]
if {$pll1 != 1 || $pll2 != 1} {
    error [format "LMK04828 failed to lock (PLL1=%d PLL2=%d) before RFDC start" $pll1 $pll2]
}

# 5. Pre-configure Gen3 ADC Nyquist Zone 2 (0x154 |= 0x4) + CAL_MODE1 (0x168 = 0x2, NEG_ABS_SUM)
#    before tile start so startup calibration runs in Nyquist Zone 2 instead of Zone 1 (ABS_DIFF).
foreach adc_base {0x80018000 0x80014000 0x8001C000 0x80020000} {
    foreach idx {0 1 2 3} {
        set bbase [expr {$adc_base + 0x2000 + $idx * 0x400}]
        set v154 [lindex [mrd -value [expr {$bbase + 0x154}]] 0]
        mwr [expr {$bbase + 0x154}] [expr {$v154 | 0x4}]
        mwr [expr {$bbase + 0x168}] 0x00000002
    }
}

# Restart ALL 4 DAC tiles + ALL 4 ADC tiles in PLL-master-first order (DAC_T2 -> T0/T1/T3, ADC_T1 -> T0/T2/T3)
foreach {name base} {DAC_T2 0x8000C000 DAC_T0 0x80004000 DAC_T1 0x80008000 DAC_T3 0x80010000 ADC_T1 0x80018000 ADC_T0 0x80014000 ADC_T2 0x8001C000 ADC_T3 0x80020000} {
    mwr [expr {$base + 0x08}] 0x0000000F
    mwr [expr {$base + 0x04}] 0x00000001
    after 100
}
after 300

foreach {name base is_pll_master} {DAC_T2 0x8000C000 1 DAC_T0 0x80004000 0 DAC_T1 0x80008000 0 DAC_T3 0x80010000 0 ADC_T1 0x80018000 1 ADC_T0 0x80014000 0 ADC_T2 0x8001C000 0 ADC_T3 0x80020000 0} {
    set st  [lindex [mrd -value [expr {$base + 0x0C}]] 0]
    set cst [lindex [mrd -value [expr {$base + 0x228}]] 0]
    set req_mask [expr {$is_pll_master ? 0xF : 0x7}]
    puts [format "%-6s: CURRENT_STATE=%2d  COMMON_STATUS=0x%08X  PLL_MASTER=%d" $name $st $cst $is_pll_master]
    if {$st != 15} { error "$name did not start (CURRENT_STATE=$st)" }
    if {($cst & $req_mask) != $req_mask} {
        error [format "%s COMMON_STATUS check failed: 0x%08X (need mask 0x%X)" $name $cst $req_mask]
    }
}

after 250
set rfclk1 [lindex [mrd -value 0x80080008] 0]
after 150
set rfclk2 [lindex [mrd -value 0x80080008] 0]
puts [format "RFCLK_METER: sample1=%u (%.3f MHz)  sample2=%u (%.3f MHz)" $rfclk1 [expr {$rfclk1 / 100000.0}] $rfclk2 [expr {$rfclk2 / 100000.0}]]

# 6. Configure ALL 4 ADC tiles DSA=0dB, Nyquist Zone 2 & CAL_MODE1 (0x168=0x2) and verify ALL 4 sub-blocks (B0..B3)
foreach {adc_name adc_base} {ADC_T0 0x80014000 ADC_T1 0x80018000 ADC_T2 0x8001C000 ADC_T3 0x80020000} {
    foreach off {0x244 0x248 0x24C 0x250} { mwr [expr {$adc_base + $off}] 0x3B }
    mwr [expr {$adc_base + 0x254}] 0x1
    set blk_summary {}
    foreach idx {0 1 2 3} {
        set bbase [expr {$adc_base + 0x2000 + $idx * 0x400}]
        set v154 [lindex [mrd -value [expr {$bbase + 0x154}]] 0]
        mwr [expr {$bbase + 0x154}] [expr {$v154 | 0x4}]
        mwr [expr {$bbase + 0x168}] 0x00000002
        set chk154 [lindex [mrd -value [expr {$bbase + 0x154}]] 0]
        set chk168 [lindex [mrd -value [expr {$bbase + 0x168}]] 0]
        lappend blk_summary [format "B%d(nyq=0x%X,cal=%d)" $idx $chk154 [expr {$chk168 & 0x3}]]
        if {($chk154 & 0x4) != 0x4} {
            error [format "%s B%d Nyquist Zone 2 verify failed: 0x154=0x%08X" $adc_name $idx $chk154]
        }
        if {($chk168 & 0x3) != 2} {
            error [format "%s B%d CAL_MODE1 verify failed: 0x168=0x%08X" $adc_name $idx $chk168]
        }
    }
    puts [format "%s_CAL_VERIFY_OK: %s" $adc_name [join $blk_summary " "]]
}
foreach base {0x80006000 0x80006800 0x8000A000 0x8000A800 0x8000E000 0x8000E800 0x80012000 0x80012800} {
    set v [lindex [mrd -value [expr {$base + 0x198}]] 0]
    mwr [expr {$base + 0x198}] [expr {$v | 0x1}]
    foreach code {600 800 1020} {
        mwr [expr {$base + 0x1C4}] [expr {($code << 6) | 0x1F}]
        mwr [expr {$base + 0x1CC}] 0x1
        mwr [expr {$base + 0x1D0}] [expr {($code << 6) | 0x1F}]
        after 10
    }
}
after 200
set cmac_st [lindex [mrd -value 0x80080028] 0]
set cmac_tx [lindex [mrd -value 0x8008002C] 0]
puts [format "R4_8T8R_CMAC_STATUS: CMAC_STAT=0x%08X (rx_aligned=%d tx_ok=%d rx_ok=%d) CMAC_TX_UDP=%u" \
    $cmac_st [expr {$cmac_st & 1}] [expr {($cmac_st >> 1) & 1}] [expr {($cmac_st >> 2) & 1}] $cmac_tx]
if {($cmac_st & 7) != 7} { error "T510 CMAC not aligned or in reset" }
if {$ver == 0xAF510008} {
    set fec_c [lindex [mrd -value 0x80080054] 0]
    set fec_u [lindex [mrd -value 0x80080058] 0]
    set rdiag [lindex [mrd -value 0x8008005C] 0]
    set amax  [lindex [mrd -value 0x80080060] 0]
    set gteq  [lindex [mrd -value 0x80080064] 0]
    puts [format "R4_8T8R_RX_DIAG: fec_corr=%u fec_uncorr=%u diag=0x%08X align_max_cyc=%u gt_eq=0x%08X" $fec_c $fec_u $rdiag $amax $gteq]
}
set plt [lindex [mrd -value 0xFFA50C00] 0]
set plv [lindex [mrd -value 0xFFA50C04] 0]
puts [format "PL_SYSMON_POST_BRINGUP: temp=%.2fC vccint=%.4fV" [expr {(($plt & 0xFFFF)*509.314/65536.0)-280.23}] [expr {(($plv & 0xFFFF)*3.0/65536.0)}]]
puts "T510_R4_8T8R_BRINGUP_DONE"
