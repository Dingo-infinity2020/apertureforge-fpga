# Stage R4 MicroPhase T510 (xczu47dr-ffve1156-2-i) 8-RF-Channel 8,000-Resonator PFB/DDC + 100GbE Constraints (AF510004)

# PL 50 MHz system clock (Bank 89 HDGC, LVCMOS33)
set_property -dict {PACKAGE_PIN E10 IOSTANDARD LVCMOS33} [get_ports SYS_CLK]
create_clock -name board_sys_clk -period 20.000 [get_ports SYS_CLK]

# LMK04828 clock select & sync
set_property -dict {PACKAGE_PIN K11 IOSTANDARD LVCMOS33} [get_ports clk_main_sel]
set_property -dict {PACKAGE_PIN C9  IOSTANDARD LVCMOS33} [get_ports {lmk_sync_tri_io[0]}]
set_false_path -to   [get_ports {clk_main_sel}]
set_false_path -to   [get_ports {lmk_sync_tri_io[0]}]
set_false_path -from [get_ports {lmk_sync_tri_io[0]}]

# Status LEDs (Bank 89, LVCMOS33)
set_property -dict {PACKAGE_PIN A10 IOSTANDARD LVCMOS33} [get_ports {led[0]}]
set_property -dict {PACKAGE_PIN A9  IOSTANDARD LVCMOS33} [get_ports {led[1]}]
set_property -dict {PACKAGE_PIN G10 IOSTANDARD LVCMOS33} [get_ports {led[2]}]
set_property -dict {PACKAGE_PIN H10 IOSTANDARD LVCMOS33} [get_ports {led[3]}]
set_false_path -to [get_ports {led[*]}]

# QSFP0 sideband control & status (Bank 89, LVCMOS33)
set_property -dict {PACKAGE_PIN J12 IOSTANDARD LVCMOS33 SLEW SLOW DRIVE 8} [get_ports qsfp_0_modsell]
set_property -dict {PACKAGE_PIN J11 IOSTANDARD LVCMOS33 SLEW SLOW DRIVE 8} [get_ports qsfp_0_resetl]
set_property -dict {PACKAGE_PIN K12 IOSTANDARD LVCMOS33 SLEW SLOW DRIVE 8} [get_ports qsfp_0_lpmode]
set_property -dict {PACKAGE_PIN K10 IOSTANDARD LVCMOS33 PULLUP true}       [get_ports qsfp_0_modprsl]
set_property -dict {PACKAGE_PIN H11 IOSTANDARD LVCMOS33 PULLUP true}       [get_ports qsfp_0_intl]
set_false_path -from [get_ports {qsfp_0_modprsl qsfp_0_intl}]
set_false_path -to   [get_ports {qsfp_0_modsell qsfp_0_resetl qsfp_0_lpmode}]

# QSFP0 Bank 128 reference clock (156.25 MHz OSC -> M28/M29, MGTREFCLK0_128)
set_property PACKAGE_PIN M28 [get_ports gt_ref_clk_p]
set_property PACKAGE_PIN M29 [get_ports gt_ref_clk_n]

# Gray-code CDC bounds for rf_clk frequency meter
set rf_src [get_cells -hier -regexp {.*meter_rfclk/gray_reg\[[0-9]+\]}]
set rf_dst [get_cells -hier -regexp {.*meter_rfclk/sync1_reg\[[0-9]+\]}]
set_max_delay -datapath_only 2.500 -from $rf_src -to $rf_dst
set_bus_skew 2.500 -from $rf_src -to $rf_dst

# Gray-code CDC bounds for Stage R4 8-channel async FIFOs (rf_clk 384 MHz <-> txusrclk2 322.265625 MHz)
set wsrc_all [get_cells -hier -regexp {.*u_mux8/g_ch_fifo\[[0-7]\]\.wr_gray_reg\[[0-9]+\]}]
set wdst_all [get_cells -hier -regexp {.*u_mux8/g_ch_fifo\[[0-7]\]\.wr_gray_s1_reg\[[0-9]+\]}]
set_max_delay -datapath_only 2.500 -from $wsrc_all -to $wdst_all

set rsrc_all [get_cells -hier -regexp {.*u_mux8/g_ch_fifo\[[0-7]\]\.rd_gray_reg\[[0-9]+\]}]
set rdst_all [get_cells -hier -regexp {.*u_mux8/g_ch_fifo\[[0-7]\]\.rd_gray_s1_reg\[[0-9]+\]}]
set_max_delay -datapath_only 2.500 -from $rsrc_all -to $rdst_all

set_bus_skew 2.500 -from [get_cells -hier -regexp {.*u_mux8/g_ch_fifo\[0\]\.wr_gray_reg\[[0-9]+\]}] -to [get_cells -hier -regexp {.*u_mux8/g_ch_fifo\[0\]\.wr_gray_s1_reg\[[0-9]+\]}]
set_bus_skew 2.500 -from [get_cells -hier -regexp {.*u_mux8/g_ch_fifo\[0\]\.rd_gray_reg\[[0-9]+\]}] -to [get_cells -hier -regexp {.*u_mux8/g_ch_fifo\[0\]\.rd_gray_s1_reg\[[0-9]+\]}]
set_bus_skew 2.500 -from [get_cells -hier -regexp {.*u_mux8/g_ch_fifo\[1\]\.wr_gray_reg\[[0-9]+\]}] -to [get_cells -hier -regexp {.*u_mux8/g_ch_fifo\[1\]\.wr_gray_s1_reg\[[0-9]+\]}]
set_bus_skew 2.500 -from [get_cells -hier -regexp {.*u_mux8/g_ch_fifo\[1\]\.rd_gray_reg\[[0-9]+\]}] -to [get_cells -hier -regexp {.*u_mux8/g_ch_fifo\[1\]\.rd_gray_s1_reg\[[0-9]+\]}]
set_bus_skew 2.500 -from [get_cells -hier -regexp {.*u_mux8/g_ch_fifo\[2\]\.wr_gray_reg\[[0-9]+\]}] -to [get_cells -hier -regexp {.*u_mux8/g_ch_fifo\[2\]\.wr_gray_s1_reg\[[0-9]+\]}]
set_bus_skew 2.500 -from [get_cells -hier -regexp {.*u_mux8/g_ch_fifo\[2\]\.rd_gray_reg\[[0-9]+\]}] -to [get_cells -hier -regexp {.*u_mux8/g_ch_fifo\[2\]\.rd_gray_s1_reg\[[0-9]+\]}]
set_bus_skew 2.500 -from [get_cells -hier -regexp {.*u_mux8/g_ch_fifo\[3\]\.wr_gray_reg\[[0-9]+\]}] -to [get_cells -hier -regexp {.*u_mux8/g_ch_fifo\[3\]\.wr_gray_s1_reg\[[0-9]+\]}]
set_bus_skew 2.500 -from [get_cells -hier -regexp {.*u_mux8/g_ch_fifo\[3\]\.rd_gray_reg\[[0-9]+\]}] -to [get_cells -hier -regexp {.*u_mux8/g_ch_fifo\[3\]\.rd_gray_s1_reg\[[0-9]+\]}]
set_bus_skew 2.500 -from [get_cells -hier -regexp {.*u_mux8/g_ch_fifo\[4\]\.wr_gray_reg\[[0-9]+\]}] -to [get_cells -hier -regexp {.*u_mux8/g_ch_fifo\[4\]\.wr_gray_s1_reg\[[0-9]+\]}]
set_bus_skew 2.500 -from [get_cells -hier -regexp {.*u_mux8/g_ch_fifo\[4\]\.rd_gray_reg\[[0-9]+\]}] -to [get_cells -hier -regexp {.*u_mux8/g_ch_fifo\[4\]\.rd_gray_s1_reg\[[0-9]+\]}]
set_bus_skew 2.500 -from [get_cells -hier -regexp {.*u_mux8/g_ch_fifo\[5\]\.wr_gray_reg\[[0-9]+\]}] -to [get_cells -hier -regexp {.*u_mux8/g_ch_fifo\[5\]\.wr_gray_s1_reg\[[0-9]+\]}]
set_bus_skew 2.500 -from [get_cells -hier -regexp {.*u_mux8/g_ch_fifo\[5\]\.rd_gray_reg\[[0-9]+\]}] -to [get_cells -hier -regexp {.*u_mux8/g_ch_fifo\[5\]\.rd_gray_s1_reg\[[0-9]+\]}]
set_bus_skew 2.500 -from [get_cells -hier -regexp {.*u_mux8/g_ch_fifo\[6\]\.wr_gray_reg\[[0-9]+\]}] -to [get_cells -hier -regexp {.*u_mux8/g_ch_fifo\[6\]\.wr_gray_s1_reg\[[0-9]+\]}]
set_bus_skew 2.500 -from [get_cells -hier -regexp {.*u_mux8/g_ch_fifo\[6\]\.rd_gray_reg\[[0-9]+\]}] -to [get_cells -hier -regexp {.*u_mux8/g_ch_fifo\[6\]\.rd_gray_s1_reg\[[0-9]+\]}]
set_bus_skew 2.500 -from [get_cells -hier -regexp {.*u_mux8/g_ch_fifo\[7\]\.wr_gray_reg\[[0-9]+\]}] -to [get_cells -hier -regexp {.*u_mux8/g_ch_fifo\[7\]\.wr_gray_s1_reg\[[0-9]+\]}]
set_bus_skew 2.500 -from [get_cells -hier -regexp {.*u_mux8/g_ch_fifo\[7\]\.rd_gray_reg\[[0-9]+\]}] -to [get_cells -hier -regexp {.*u_mux8/g_ch_fifo\[7\]\.rd_gray_s1_reg\[[0-9]+\]}]

# Control & Status 2-FF CDC bounds (s_axi_aclk <-> rf_clk / txusrclk2)
set_max_delay -datapath_only 4.000 -from [get_cells -hier -regexp {.*reg_ctrl_reg\[[0-6]\]}] -to [get_cells -hier -regexp {.*ctrl_m1_reg\[[0-4]\]}]
set_max_delay -datapath_only 4.000 -from [get_cells -hier -regexp {.*reg_ctrl_reg\[3\]}] -to [get_cells -hier -regexp {.*tx_en_m1_reg}]
set_max_delay -datapath_only 4.000 -from [get_cells -hier -regexp {.*reg_ctrl_reg\[5\]}] -to [get_cells -hier -regexp {.*ext_pps_m1_reg}]
set_max_delay -datapath_only 4.000 -from [get_cells -hier -regexp {.*reg_ctrl_reg\[6\]}] -to [get_cells -hier -regexp {.*ext_clk_m1_reg}]
set_max_delay -datapath_only 4.000 -from [get_cells -hier -regexp {.*reg_ctrl_reg\[7\]}] -to [get_cells -hier -regexp {.*dst_ku5p_m1_reg}]
set_max_delay -datapath_only 4.000 -from [get_cells -hier -regexp {.*reg_ctrl_reg\[[0-9]+\]}] -to [get_cells -hier -regexp {.*ch_mask_m1_reg\[[0-7]\]}]
set_max_delay -datapath_only 4.000 -from [get_cells -hier -regexp {.*reg_ctrl_reg\[[0-9]+\]}] -to [get_cells -hier -regexp {.*epoch_m1_reg\[[0-9]+\]}]
set_max_delay -datapath_only 4.000 -from [get_cells -hier -regexp {.*cfg_tog_axi_reg}] -to [get_cells -hier -regexp {.*cfg_t1_reg}]
set_max_delay -datapath_only 4.000 -from [get_cells -hier -regexp {.*(reg_cfg_addr|reg_cfg_step)_reg\[[0-9]+\]}] -to [get_cells -hier -regexp {.*cfg_(ch_sel|lane|slot|bin|step)_out_reg\[[0-9]+\]}]
set_max_delay -datapath_only 4.000 -from [get_cells -hier -regexp {.*cap_(busy|done)_rf_reg}] -to [get_cells -hier -regexp {.*st_m1_reg\[[0-1]\]}]
# Capture-window configuration is held from idle until the next full stop.
set_max_delay -datapath_only 4.000 -from [get_cells -hier -regexp {.*reg_window_limit_reg\[[0-9]+\](_replica.*)?$}] -to [get_cells -hier -regexp {.*window_limit_m1_reg\[[0-9]+\]$}]

# Bundled status transfer. Payload is held until the AXI-domain acknowledge.
set status_src [get_cells -hier -regexp {.*status_hold_tx_reg\[[0-9]+\](_replica.*)?$}]
set status_dst [get_cells -hier -regexp {.*status_snapshot_axi_reg\[[0-9]+\]$}]
set_max_delay -datapath_only 10.000 -from $status_src -to $status_dst
set_bus_skew 5.000 -from $status_src -to $status_dst
set_max_delay -datapath_only 4.000 -from [get_cells -hier -regexp {.*status_req_tx_reg$}] -to [get_cells -hier -regexp {.*status_req_sync_axi_reg\[0\]$}]
set_max_delay -datapath_only 4.000 -from [get_cells -hier -regexp {.*status_ack_axi_reg$}] -to [get_cells -hier -regexp {.*status_ack_sync_tx_reg\[0\]$}]

set_false_path -to [get_cells -hier -regexp {.*(en_ch_m1|drop_tog_m1|rf_rst_m1|ch_rst_tx_m1)_reg}]
set_max_delay -datapath_only 4.000 -from [get_cells -hier -regexp {.*reg_ctrl_reg\[3\]}] -to [get_cells -hier -regexp {.*tx_en_rf_m1_reg}]
set_false_path -from [get_pins -hier -filter {NAME =~ "*u_mux8/g_ch_fifo*ts_mem_reg*/CLK"}] -to [get_clocks -of [get_nets txusrclk2]]

# Soft Pblocks for the 8 independent RF DSP channels (keep each channel localized near its ADC/half-die)

# Per-channel BUFGCE soft-start CDC & phase-matched CLOCK_DELAY_GROUP with bufg_rf
set_max_delay -datapath_only 4.000 -from [get_cells -hier -regexp {.*reg_ctrl_reg\[[0-9]+\]}] -to [get_cells -hier -regexp {.*ch_mask_rf_m1_reg\[[0-7]\]}]
# Prevent opt_design Phase 6 BUFG optimization from sweeping bufg_rf (keeps rf_clk and u_bufgce_ch[0..7] at equal 2-buffer depth)
set_property DONT_TOUCH true [get_cells -hier -filter {NAME =~ "*bufg_rf*/*BUFG*" && IS_PRIMITIVE}]
set_property CLOCK_DELAY_GROUP grp_rf_clk [get_nets -of [get_pins -hier -filter {NAME =~ "*bufg_rf*/*BUFG*/O" || NAME =~ "*u_bufgce_ch/O"}]]
# Co-locate all 9 sibling BUFGCEs (bufg_rf + u_bufgce_ch[0..7]) in CLOCKREGION_X4Y3 (where BUFGCE_X0Y72..Y95 reside) to match pre-BUFGCE insertion delay
create_pblock pblock_rf_bufgce
resize_pblock pblock_rf_bufgce -add {CLOCKREGION_X4Y3:CLOCKREGION_X4Y3}
set_property IS_SOFT false [get_pblocks pblock_rf_bufgce]
add_cells_to_pblock pblock_rf_bufgce [get_cells -hier -filter {(NAME =~ "*bufg_rf*/*BUFG*" || NAME =~ "*u_bufgce_ch") && IS_PRIMITIVE}]

# Quasi-static software per-channel BUFGCE soft-start enable (CE_TYPE=SYNC is glitch-free; toggled only during bring-up)
set_false_path -from [get_cells -hier -regexp {.*ch_ce_q_reg.*}] -to [get_pins -hier -filter {NAME =~ "*u_bufgce_ch/CE"}]

# Stage R4 True 8T8R (AF510005) URAM CDC & per-channel DAC control bounds
set_max_delay -datapath_only 4.000 -from [get_cells -hier -regexp {.*reg_dac_ctrl_reg\[[0-9]+\]}] -to [get_cells -hier -regexp {.*dac_ctrl_m1_reg\[[0-9]+\]}]
set_max_delay -datapath_only 4.000 -from [get_cells -hier -regexp {.*u_req_tog_axi_reg}] -to [get_cells -hier -regexp {.*u_req_m1_reg}]
set_max_delay -datapath_only 4.000 -from [get_cells -hier -regexp {.*u_ack_tog_rf_reg}] -to [get_cells -hier -regexp {.*u_ack_m1_reg}]
set_max_delay -datapath_only 4.000 -from [get_cells -hier -regexp {.*u_req_(ch|bk|ad|wd|we)_axi_reg.*}] -to [get_cells -hier -regexp {.*u_lat_(ch|bk|ad|wd)_rf_reg.*}]
set_max_delay -datapath_only 4.000 -from [get_cells -hier -regexp {.*u_req_we_axi_reg}] -to [get_cells -hier -regexp {.*(u_do_wr_rf|u_rd_pend_rf|u_rd_wait_rf|u_ack_tog_rf)_reg.*}]
set_max_delay -datapath_only 4.000 -from [get_cells -hier -regexp {.*u_rdata_rf_reg\[[0-9]+\]}] -to [get_cells -hier -regexp {.*s_axi_rdata_reg\[[0-9]+\]}]
set_false_path -to [get_cells -hier -regexp {.*(dac_act_m1|cfg_cnt_m1|dac_idx_m1)_reg\[[0-9]+\]}]
set_false_path -to [get_cells -hier -regexp {.*rf_rstn_m1_reg}]

# Stage R4 AF510008 CMAC RX diagnostics & quasi-static GTY EQ control CDC
set_max_delay -datapath_only 4.000 -from [get_cells -hier -regexp {.*reg_gt_eq_ctrl_reg\[[0-9]+\]}] -to [get_cells -hier -regexp {.*gt_eq_(sys|tx)_m1_reg\[[0-9]+\]}]
set_false_path -to [get_cells -hier -regexp {.*diag_rst_m1_reg}]
set_false_path -to [get_cells -hier -regexp {.*gt_rxbuf_m1_reg\[[0-9]+\]}]
