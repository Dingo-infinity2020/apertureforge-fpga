`timescale 1ns / 1ps
`default_nettype none

module tb_t510_8t8r;
    reg         s_axi_aclk    = 1'b0;
    reg         s_axi_aresetn = 1'b0;
    reg         rf_clk        = 1'b0;
    reg         rf_rstn       = 1'b0;

    // 100 MHz AXI clock, 384 MHz RF clock (~2.604 ns)
    always #5.000  s_axi_aclk = ~s_axi_aclk;
    reg         rf_clk_en     = 1'b1;
    always #1.302  if (rf_clk_en) rf_clk = ~rf_clk;

    reg  [18:0] s_axi_awaddr  = 19'd0;
    reg         s_axi_awvalid = 1'b0;
    wire        s_axi_awready;
    reg  [31:0] s_axi_wdata   = 32'd0;
    reg  [3:0]  s_axi_wstrb   = 4'hF;
    reg         s_axi_wvalid  = 1'b0;
    wire        s_axi_wready;
    wire [1:0]  s_axi_bresp;
    wire        s_axi_bvalid;
    reg         s_axi_bready  = 1'b0;
    reg  [18:0] s_axi_araddr  = 19'd0;
    reg         s_axi_arvalid = 1'b0;
    wire        s_axi_arready;
    wire [31:0] s_axi_rdata;
    wire [1:0]  s_axi_rresp;
    wire        s_axi_rvalid;
    reg         s_axi_rready  = 1'b0;

    wire [255:0] m_dac_tdata  [0:7];
    wire [7:0]   m_dac_tvalid;
    wire         cfg_we_out;
    wire [3:0]   cfg_ch_sel_out;
    wire [2:0]   cfg_lane_out;
    wire [6:0]   cfg_slot_out;
    wire [9:0]   cfg_bin_out;
    wire [23:0]  cfg_step_out;
    wire         led_dac_active, led_cap_done;


    // ---- Stage R4 Mux8 decoupled acquisition & link_ok testbench signals ----
    reg         tx_clk_m        = 1'b0;
    always #1.551 tx_clk_m      = ~tx_clk_m;
    reg         tx_rst_m        = 1'b1;
    reg         rf_rst_m        = 1'b1;
    reg  [7:0]  ch_rf_rst_m     = 8'hFF;
    reg  [7:0]  ch_rst_req_m    = 8'hFF;
    reg         mux_en_m        = 1'b0;
    reg         mux_link_ok_m   = 1'b1;
    reg  [7:0]  mux_ch_mask_m   = 8'hFF;
    wire [31:0] test_window_limit;
    reg  [15:0] mux_epoch_m     = 16'd1;
    reg  [7:0]  tod_vld_m       = 8'd0;
    reg  [7:0]  tod_last_m      = 8'd0;
    reg  [8*512-1:0] tod_data_m = {8*512{1'b0}};
    wire [511:0] m_ax_tdata_m;
    wire [63:0]  m_ax_tkeep_m;
    wire         m_ax_tlast_m, m_ax_tvalid_m;
    wire [15:0]  m_ax_pay_m;
    reg          m_ax_tready_m  = 1'b1;
    wire [63:0]  m_stat_pkts_m;
    wire [31:0]  m_stat_drps_m, m_stat_pps_m;
    wire         m_align_lost_m, m_fault_vld_m, m_dp_rst_seen;
    wire [15:0]  m_align_cnt_m;
    wire [31:0]  m_fault_sidx_m, m_align_max_cyc_m;
    reg  [31:0]  tb_rx_fec_corr = 32'd0, tb_rx_fec_uncorr = 32'd0, tb_rx_diag_stat = 32'd0;
    wire [31:0]  tb_gt_eq_ctrl;

    t510_r4_icd_mux8 #(.N_CH(8), .STREAM_ID(16'h0000), .RF_CH_BASE(8'd0)) u_mux8_tb (
        .ch_rf_clk        ({8{rf_clk}}),
        .ch_rf_rst        (ch_rf_rst_m),
        .ch_rst_req       (ch_rst_req_m),
        .rf_rst           (rf_rst_m),
        .s_tod_tvalid     (tod_vld_m),
        .s_tod_tlast      (tod_last_m),
        .s_tod_tdata      (tod_data_m),
        .tx_clk           (tx_clk_m),
        .tx_rst           (tx_rst_m),
        .enable           (mux_en_m),
        .link_ok          (mux_link_ok_m),
        .ch_enable_mask   (mux_ch_mask_m),
        .cfg_epoch        (mux_epoch_m),
        .window_limit     (test_window_limit),
        .ext_pps_en       (1'b0),
        .ext_pps_in       (1'b0),
        .ext_clk_locked   (1'b1),
        .m_axis_tdata     (m_ax_tdata_m),
        .m_axis_tkeep     (m_ax_tkeep_m),
        .m_axis_tlast     (m_ax_tlast_m),
        .m_axis_tvalid    (m_ax_tvalid_m),
        .m_payload_bytes  (m_ax_pay_m),
        .m_axis_tready    (m_ax_tready_m),
        .stat_tx_packets  (m_stat_pkts_m),
        .stat_fifo_drops  (m_stat_drps_m),
        .stat_pps_sec     (m_stat_pps_m),
        .align_lost_sticky(m_align_lost_m),
        .align_lost_cnt   (m_align_cnt_m),
        .fault_first_sidx (m_fault_sidx_m),
        .fault_sidx_valid (m_fault_vld_m),
        .dp_rst_seen           (m_dp_rst_seen),
        .align_lost_max_cycles (m_align_max_cyc_m)
    );

    task automatic send_8ch_frame(input [31:0] tag_val);
        integer b, c;
        begin
            for (b = 0; b < 125; b = b + 1) begin
                @(posedge rf_clk);
                tod_vld_m  <= 8'hFF;
                tod_last_m <= (b == 124) ? 8'hFF : 8'h00;
                for (c = 0; c < 8; c = c + 1) begin
                    tod_data_m[c*512 +: 512] <= {16{tag_val + c[31:0] + b[31:0]}};
                end
            end
            @(posedge rf_clk);
            tod_vld_m  <= 8'h00;
            tod_last_m <= 8'h00;
        end
    endtask

    integer rx_pkt_cnt = 0;
    integer rx_beat_cnt = 0;
    integer rx_ch_sidx [0:7];
    integer rx_ch_epoch [0:7];
    integer rx_half_pkt_errs = 0;
    always @(posedge tx_clk_m) begin
        if (tx_rst_m || rf_rst_m) begin
            rx_pkt_cnt  <= 0;
            rx_beat_cnt <= 0;
        end else if (m_ax_tvalid_m && m_ax_tready_m) begin
            if (rx_beat_cnt == 0) begin
                // Header beat: [143:128]=epoch, [127:64]=sample_idx, [223:208]=rf_ch_id
                rx_ch_epoch[m_ax_tdata_m[210:208]] <= m_ax_tdata_m[143:128];
                rx_ch_sidx[m_ax_tdata_m[210:208]]  <= m_ax_tdata_m[95:64];
                if (m_ax_tlast_m) rx_half_pkt_errs <= rx_half_pkt_errs + 1;
                rx_beat_cnt <= 1;
            end else if (m_ax_tlast_m) begin
                if (rx_beat_cnt != 125) rx_half_pkt_errs <= rx_half_pkt_errs + 1;
                rx_beat_cnt <= 0;
                rx_pkt_cnt  <= rx_pkt_cnt + 1;
            end else begin
                rx_beat_cnt <= rx_beat_cnt + 1;
            end
        end
    end

    t510_rfdc_r4_8t8r_engine #(.WINDOW_CYCLES(1000)) dut (
        .s_axi_aclk          (s_axi_aclk),
        .s_axi_aresetn       (s_axi_aresetn),
        .s_axi_awaddr        (s_axi_awaddr),
        .s_axi_awvalid       (s_axi_awvalid),
        .s_axi_awready       (s_axi_awready),
        .s_axi_wdata         (s_axi_wdata),
        .s_axi_wstrb         (s_axi_wstrb),
        .s_axi_wvalid        (s_axi_wvalid),
        .s_axi_wready        (s_axi_wready),
        .s_axi_bresp         (s_axi_bresp),
        .s_axi_bvalid        (s_axi_bvalid),
        .s_axi_bready        (s_axi_bready),
        .s_axi_araddr        (s_axi_araddr),
        .s_axi_arvalid       (s_axi_arvalid),
        .s_axi_arready       (s_axi_arready),
        .s_axi_rdata         (s_axi_rdata),
        .s_axi_rresp         (s_axi_rresp),
        .s_axi_rvalid        (s_axi_rvalid),
        .s_axi_rready        (s_axi_rready),
        .rf_clk              (rf_clk),
        .rf_rstn             (rf_rstn),
        .m_dac0_tdata        (m_dac_tdata[0]), .m_dac0_tvalid(m_dac_tvalid[0]), .m_dac0_tready(1'b1),
        .m_dac1_tdata        (m_dac_tdata[1]), .m_dac1_tvalid(m_dac_tvalid[1]), .m_dac1_tready(1'b1),
        .m_dac2_tdata        (m_dac_tdata[2]), .m_dac2_tvalid(m_dac_tvalid[2]), .m_dac2_tready(1'b1),
        .m_dac3_tdata        (m_dac_tdata[3]), .m_dac3_tvalid(m_dac_tvalid[3]), .m_dac3_tready(1'b1),
        .m_dac4_tdata        (m_dac_tdata[4]), .m_dac4_tvalid(m_dac_tvalid[4]), .m_dac4_tready(1'b1),
        .m_dac5_tdata        (m_dac_tdata[5]), .m_dac5_tvalid(m_dac_tvalid[5]), .m_dac5_tready(1'b1),
        .m_dac6_tdata        (m_dac_tdata[6]), .m_dac6_tvalid(m_dac_tvalid[6]), .m_dac6_tready(1'b1),
        .m_dac7_tdata        (m_dac_tdata[7]), .m_dac7_tvalid(m_dac_tvalid[7]), .m_dac7_tready(1'b1),
        .s_adc0_tdata        (128'd0), .s_adc0_tvalid(1'b1), .s_adc0_tready(),
        .s_adc1_tdata        (128'd0), .s_adc1_tvalid(1'b1), .s_adc1_tready(),
        .rf_clk_out          (), .rf_rstn_out(),
        .adc0_tdata_out      (), .adc0_tvalid_out(),
        .adc1_tdata_out      (), .adc1_tvalid_out(),
        .r3_tx_en_out        (), .r3_dsp_rst_out(),
        .r3_cfg_epoch_out    (), .window_limit_out(test_window_limit), .r4_ch_mask_out(),
        .r4_ext_pps_en_out   (), .r4_ext_clk_lock_out(),
        .r4_dst_ku5p_out     (),
        .cfg_we_out          (cfg_we_out),
        .cfg_ch_sel_out      (cfg_ch_sel_out),
        .cfg_lane_out        (cfg_lane_out),
        .cfg_slot_out        (cfg_slot_out),
        .cfg_bin_out         (cfg_bin_out),
        .cfg_step_out        (cfg_step_out),
        .r3_tx_pkts_in       (m_stat_pkts_m[31:0]),
        .r3_fifo_drops_in    (32'd0),
        .cmac_stat_in        (32'h0000_0007),
        .cmac_tx_udp_in      (32'd0),
        .r4_pps_sec_in       (32'd0),
        .align_lost_sticky_in(m_align_lost_m),
        .align_lost_cnt_in   (m_align_cnt_m),
        .fault_first_sidx_in (m_fault_sidx_m),
        .fault_sidx_valid_in (m_fault_vld_m),
        .status_tx_clk       (tx_clk_m),
        .dp_reset_in          (m_dp_rst_seen),
        .rx_fec_corr_in       (tb_rx_fec_corr),
        .rx_fec_uncorr_in     (tb_rx_fec_uncorr),
        .rx_diag_stat_in      (tb_rx_diag_stat),
        .align_lost_max_cyc_in(m_align_max_cyc_m),
        .gt_eq_ctrl_out       (tb_gt_eq_ctrl),
        .led_dac_active      (led_dac_active),
        .led_cap_done        (led_cap_done)
    );

    integer errs = 0;

    task automatic axi_write(input [18:0] addr, input [31:0] data);
        begin
            @(posedge s_axi_aclk);
            s_axi_awaddr  <= addr;
            s_axi_awvalid <= 1'b1;
            s_axi_wdata   <= data;
            s_axi_wvalid  <= 1'b1;
            s_axi_bready  <= 1'b1;
            fork
                begin
                    while (!(s_axi_awvalid && s_axi_awready)) @(posedge s_axi_aclk);
                    s_axi_awvalid <= 1'b0;
                end
                begin
                    while (!(s_axi_wvalid && s_axi_wready)) @(posedge s_axi_aclk);
                    s_axi_wvalid <= 1'b0;
                end
            join
            while (!s_axi_bvalid) @(posedge s_axi_aclk);
            @(posedge s_axi_aclk);
            s_axi_bready <= 1'b0;
        end
    endtask

    task automatic axi_read(input [18:0] addr, output [31:0] data);
        begin
            @(posedge s_axi_aclk);
            s_axi_araddr  <= addr;
            s_axi_arvalid <= 1'b1;
            s_axi_rready  <= 1'b1;
            while (!(s_axi_arvalid && s_axi_arready)) @(posedge s_axi_aclk);
            s_axi_arvalid <= 1'b0;
            while (!s_axi_rvalid) @(posedge s_axi_aclk);
            data = s_axi_rdata;
            @(posedge s_axi_aclk);
            s_axi_rready <= 1'b0;
        end
    endtask

    function automatic [31:0] pat_word(input integer ch, input integer row, input integer bk);
        pat_word = {4'hA, ch[3:0], row[11:0], bk[3:0], (ch[3:0] ^ row[3:0] ^ bk[3:0]), 4'h5};
    endfunction

    integer ch, row, bk, cyc;
    reg [31:0] rval;
    reg [255:0] exp_word;
    reg [255:0] prev_ch6;
    integer swap_caught, miss_caught, offset_caught;

    initial begin
        #50;
        s_axi_aresetn = 1'b1;
        rf_rstn       = 1'b1;
        repeat (20) @(posedge s_axi_aclk);

        // 1. Check VERSION & CAP_INFO
        axi_read(19'h0000C, rval);
        if (rval !== 32'hAF51_0008) begin $display("FAIL: VERSION=%08x", rval); errs = errs + 1; end
        axi_read(19'h0003C, rval);
        if (rval !== 32'h0808_0001) begin $display("FAIL: CAP_INFO=%08x", rval); errs = errs + 1; end

        // 2. Write distinct per-channel waveforms (rows 0..15, all 8 banks) into all 8 URAM channels and verify readback
        for (ch = 0; ch < 8; ch = ch + 1) begin
            axi_write(19'h00038, ch[31:0]);
            for (row = 0; row < 16; row = row + 1) begin
                for (bk = 0; bk < 8; bk = bk + 1) begin
                    axi_write(19'h10000 + (row << 5) + (bk << 2), pat_word(ch, row, bk));
                end
            end
        end
        for (ch = 0; ch < 8; ch = ch + 1) begin
            axi_write(19'h00038, ch[31:0]);
            for (row = 0; row < 16; row = row + 1) begin
                for (bk = 0; bk < 8; bk = bk + 1) begin
                    axi_read(19'h10000 + (row << 5) + (bk << 2), rval);
                    if (rval !== pat_word(ch, row, bk)) begin
                        $display("FAIL: URAM readback ch=%0d row=%0d bk=%0d got=%08x exp=%08x",
                                 ch, row, bk, rval, pat_word(ch, row, bk));
                        errs = errs + 1;
                    end
                end
            end
        end
        axi_read(19'h20000 + (3 << 5) + (5 << 2), rval);
        if (rval !== pat_word(1, 3, 5)) begin
            $display("FAIL: Legacy 0x20000 alias got=%08x exp=%08x", rval, pat_word(1, 3, 5));
            errs = errs + 1;
        end
        $display("PASS_STEP1: 8-ch independent URAM write/readback + legacy alias verified");

        // 3. Safe startup check: dac_play_en=1 with default dac_ch_mask=0x00 -> all 8 DACs output 0
        axi_write(19'h00000, 32'h0001_0001);
        repeat (30) @(posedge rf_clk);
        for (ch = 0; ch < 8; ch = ch + 1) begin
            if (m_dac_tdata[ch] !== 256'd0) begin
                $display("FAIL: Safe startup ch=%0d non-zero=%064x", ch, m_dac_tdata[ch]);
                errs = errs + 1;
            end
        end
        axi_write(19'h00000, 32'h0001_0000);
        repeat (15) @(posedge rf_clk);
        $display("PASS_STEP2: Safe zero-output startup verified");

        // 4. Staggered per-channel DAC enable & unified lockstep start
        axi_write(19'h00034, 32'h0000_0001);
        axi_write(19'h00000, 32'h0001_0001);
        begin : blk_s4
            integer seen_ch0;
            seen_ch0 = 0;
            for (cyc = 0; cyc < 2200; cyc = cyc + 1) begin
                @(posedge rf_clk);
                if (m_dac_tdata[0] !== 256'd0) seen_ch0 = 1;
                for (ch = 1; ch < 8; ch = ch + 1) begin
                    if (m_dac_tdata[ch] !== 256'd0) begin
                        $display("FAIL: ch%0d leaked when mask=0x01", ch);
                        errs = errs + 1;
                    end
                end
            end
            if (!seen_ch0) begin $display("FAIL: ch0 not active"); errs = errs + 1; end
        end

        axi_write(19'h00000, 32'h0001_0000);
        axi_write(19'h00034, 32'h0000_00FF);
        repeat (20) @(posedge rf_clk);
        axi_write(19'h00000, 32'h0002_0001);

        for (bk = 0; bk < 8; bk = bk + 1) exp_word[bk*32 +: 32] = pat_word(0, 0, bk);
        cyc = 0;
        while (m_dac_tdata[0] !== exp_word && cyc < 2200) begin
            @(posedge rf_clk);
            cyc = cyc + 1;
        end
        if (cyc >= 2200) begin $display("FAIL: Never saw row 0 on ch0"); errs = errs + 1; end

        for (row = 0; row < 16; row = row + 1) begin
            for (ch = 0; ch < 8; ch = ch + 1) begin
                for (bk = 0; bk < 8; bk = bk + 1) exp_word[bk*32 +: 32] = pat_word(ch, row, bk);
                if (m_dac_tdata[ch] !== exp_word) begin
                    $display("FAIL: Lockstep mismatch ch=%0d row=%0d got=%064x exp=%064x", ch, row, m_dac_tdata[ch], exp_word);
                    errs = errs + 1;
                end
            end
            if (row == 4) prev_ch6 = m_dac_tdata[6];
            if (row == 5) begin
                swap_caught   = (m_dac_tdata[2] !== m_dac_tdata[3]) ? 1 : 0;
                offset_caught = (m_dac_tdata[6] !== prev_ch6) ? 1 : 0;
                if (!swap_caught || !offset_caught) begin
                    $display("FAIL: Fault distinguishability failed swap=%0d offset=%0d", swap_caught, offset_caught);
                    errs = errs + 1;
                end
            end
            @(posedge rf_clk);
        end
        $display("PASS_STEP3: All 8 DACs synchronized lockstep playback + swap/offset distinguishability verified");

        // 5. Single-channel safe mute without disturbing remaining 7 channels
        axi_write(19'h00034, 32'h0000_00EF);
        repeat (25) @(posedge rf_clk);
        begin : blk_s5
            integer seen_ch0, seen_ch7, ch4_leak;
            seen_ch0 = 0; seen_ch7 = 0; ch4_leak = 0;
            for (cyc = 0; cyc < 2200; cyc = cyc + 1) begin
                @(posedge rf_clk);
                if (m_dac_tdata[4] !== 256'd0) ch4_leak = 1;
                if (m_dac_tdata[0] !== 256'd0) seen_ch0 = 1;
                if (m_dac_tdata[7] !== 256'd0) seen_ch7 = 1;
            end
            miss_caught = (ch4_leak == 0) ? 1 : 0;
            if (!miss_caught) begin $display("FAIL: ch4 did not mute"); errs = errs + 1; end
            if (!seen_ch0 || !seen_ch7) begin
                $display("FAIL: other channels stopped when muting ch4 (ch0=%0d ch7=%0d)", seen_ch0, seen_ch7);
                errs = errs + 1;
            end
        end
        $display("PASS_STEP4: Single-channel safe mute verified");

        // 6. Per-channel resonator cfg_we commit counter verification
        for (ch = 0; ch < 8; ch = ch + 1) begin
            axi_write(19'h00010, (ch << 26) | (100 + ch));
            axi_write(19'h00014, 32'h0010_0000 + ch);
        end
        repeat (20) @(posedge s_axi_aclk);
        axi_read(19'h00040, rval);
        if (rval !== 32'd8) begin
            $display("FAIL: CFG_WR_CNT got=%0d exp=8", rval);
            errs = errs + 1;
        end
        $display("PASS_STEP5: Per-channel cfg_we commit counter verified (CFG_WR_CNT=8)");

        // 7. Reset & CDC timeout guard test
        rf_rstn = 1'b0;
        repeat (5) @(posedge s_axi_aclk);
        axi_read(19'h10000, rval);
        if (rval !== 32'hDEAD_C0DE) begin
            $display("FAIL: CDC timeout guard got=%08x exp=DEAD_C0DE", rval);
            errs = errs + 1;
        end
        axi_read(19'h00004, rval);
        if (!rval[2]) begin
            $display("FAIL: CDC timeout sticky bit not set STATUS=%08x", rval);
            errs = errs + 1;
        end
        axi_write(19'h00004, 32'h0000_0004);
        rf_rstn = 1'b1;
        repeat (10) @(posedge s_axi_aclk);
        axi_read(19'h00004, rval);
        if (rval[2]) begin
            $display("FAIL: CDC timeout sticky bit did not clear STATUS=%08x", rval);
            errs = errs + 1;
        end
        axi_write(19'h00038, 32'd0);
        axi_read(19'h10000, rval);
        if (rval !== pat_word(0, 0, 0)) begin
            $display("FAIL: Post-reset URAM recovery got=%08x exp=%08x", rval, pat_word(0, 0, 0));
            errs = errs + 1;
        end
        $display("PASS_STEP6: Reset + AXI CDC timeout guard + W1C recovery verified");

        // 8. CDC-1 timeout via stalled rf_clk, late-ack isolation, and next-transaction recovery
        rf_clk_en = 1'b0;
        axi_write(19'h00038, 32'd2);
        axi_read(19'h10000, rval);
        if (rval !== 32'hDEAD_C0DE) begin
            $display("FAIL: CDC stalled-clk timeout got=%08x exp=DEAD_C0DE", rval);
            errs = errs + 1;
        end
        // While late ack is still pending, another transaction must be rejected cleanly
        axi_read(19'h10000, rval);
        if (rval !== 32'hDEAD_C0DE) begin
            $display("FAIL: CDC pending-late-ack guard got=%08x exp=DEAD_C0DE", rval);
            errs = errs + 1;
        end
        // Resume rf_clk so late ack settles, clear sticky, then execute next transaction
        rf_clk_en = 1'b1;
        repeat (30) @(posedge s_axi_aclk);
        axi_write(19'h00004, 32'h0000_0004);
        axi_write(19'h10000, 32'hCAFE_BEEF);
        axi_read(19'h10000, rval);
        if (rval !== 32'hCAFE_BEEF) begin
            $display("FAIL: CDC post-late-ack transaction got=%08x exp=CAFE_BEEF", rval);
            errs = errs + 1;
        end
        $display("PASS_STEP7: CDC-1 stalled-clk timeout + late-ack isolation + next-tx recovery verified");

        // 9. Mux8 decoupled acquisition & link_ok test (drop/recovery, half-packet, backpressure, new epoch)
        tx_rst_m = 1'b1; rf_rst_m = 1'b1; ch_rf_rst_m = 8'hFF; ch_rst_req_m = 8'hFF;
        mux_en_m = 1'b0; mux_link_ok_m = 1'b1; m_ax_tready_m = 1'b1; mux_epoch_m = 16'd1;
        repeat (20) @(posedge tx_clk_m);
        tx_rst_m = 1'b0; rf_rst_m = 1'b0; ch_rf_rst_m = 8'h00; ch_rst_req_m = 8'h00;
        repeat (10) @(posedge tx_clk_m);
        mux_en_m = 1'b1;
        repeat (10) @(posedge rf_clk);

        // 9a: Send 2 normal 8-ch frames (sidx 0 and 1 -> 16 packets)
        send_8ch_frame(32'h100);
        send_8ch_frame(32'h200);
        repeat (2500) @(posedge tx_clk_m);
        if (m_stat_pkts_m !== 64'd16 || rx_ch_sidx[0] !== 1 || rx_ch_sidx[7] !== 1) begin
            $display("FAIL: Mux8 baseline pkts=%0d ch0_sidx=%0d ch7_sidx=%0d", m_stat_pkts_m, rx_ch_sidx[0], rx_ch_sidx[7]);
            errs = errs + 1;
        end

        // 9b: Mid-packet link_ok drop + sustained link loss causing FIFO overflow
        // Send frame sidx=2, then immediately drop link_ok mid-packet while source sends sidx=3,4,5
        send_8ch_frame(32'h300);
        repeat (30) @(posedge tx_clk_m);
        mux_link_ok_m = 1'b0;
        send_8ch_frame(32'h400); // sidx=3 (fits in 512-deep FIFO)
        send_8ch_frame(32'h500); // sidx=4 (fits)
        send_8ch_frame(32'h600); // sidx=5 (fits)
        send_8ch_frame(32'h640); // sidx=6 (fits or overflows depending on partial drain)
        send_8ch_frame(32'h680); // sidx=7 (guarantees overflow of 4-frame AW=9 FIFO)
        repeat (100) @(posedge tx_clk_m);
        if (!m_align_lost_m || m_align_cnt_m < 1 || !m_fault_vld_m || m_stat_drps_m == 0 || m_align_max_cyc_m < 100) begin
            $display("FAIL: Mux8 link-loss fault flags align=%0d cnt=%0d fvld=%0d drps=%0d maxcyc=%0d", m_align_lost_m, m_align_cnt_m, m_fault_vld_m, m_stat_drps_m, m_align_max_cyc_m);
            errs = errs + 1;
        end

        // Recover link_ok, drain buffered frames, then send sidx=8; verify sample_idx did NOT reset to 0 and has detectable gap
        mux_link_ok_m = 1'b1;
        repeat (5000) @(posedge tx_clk_m);
        send_8ch_frame(32'h700);
        repeat (1500) @(posedge tx_clk_m);
        if (rx_ch_sidx[0] !== 8 || rx_ch_sidx[7] !== 8 || rx_half_pkt_errs !== 0) begin
            $display("FAIL: Mux8 post-recovery ch0_sidx=%0d ch7_sidx=%0d half_errs=%0d", rx_ch_sidx[0], rx_ch_sidx[7], rx_half_pkt_errs);
            errs = errs + 1;
        end

        // 9c: Backpressure overflow (m_axis_tready=0) must advance sample_idx and increment drops
        m_ax_tready_m = 1'b0;
        send_8ch_frame(32'h800); // sidx=9
        send_8ch_frame(32'h900); // sidx=10
        send_8ch_frame(32'hA00); // sidx=11
        send_8ch_frame(32'hB00); // sidx=12
        send_8ch_frame(32'hB80); // sidx=13
        m_ax_tready_m = 1'b1;
        repeat (5000) @(posedge tx_clk_m);
        send_8ch_frame(32'hC00); // sidx=14
        repeat (1500) @(posedge tx_clk_m);
        if (rx_ch_sidx[0] !== 14 || rx_ch_sidx[7] !== 14 || rx_half_pkt_errs !== 0) begin
            $display("FAIL: Mux8 backpressure ch0_sidx=%0d ch7_sidx=%0d half_errs=%0d", rx_ch_sidx[0], rx_ch_sidx[7], rx_half_pkt_errs);
            errs = errs + 1;
        end

        // 9d: Explicit stop & new epoch=2 restart -> sample_idx resets to 0 cleanly
        rval = m_stat_drps_m;
        cyc = m_fault_sidx_m;
        mux_en_m = 1'b0; rf_rst_m = 1'b1; ch_rf_rst_m = 8'hFF; ch_rst_req_m = 8'hFF;
        mux_epoch_m = 16'd2;
        repeat (20) @(posedge tx_clk_m);
        rf_rst_m = 1'b0; ch_rf_rst_m = 8'h00; ch_rst_req_m = 8'h00;
        repeat (10) @(posedge tx_clk_m);
        mux_en_m = 1'b1;
        repeat (10) @(posedge rf_clk);
        send_8ch_frame(32'hD00);
        repeat (1400) @(posedge tx_clk_m);
        if (rx_ch_sidx[0] !== 0 || rx_ch_epoch[0] !== 2 || m_align_lost_m !== 1'b0) begin
            $display("FAIL: Mux8 new-epoch sidx=%0d epoch=%0d align_lost=%0d", rx_ch_sidx[0], rx_ch_epoch[0], m_align_lost_m);
            errs = errs + 1;
        end
        $display("PASS_STEP8: Mux8 decoupled sample_idx + link-loss gap + half-pkt + backpressure + new-epoch verified (drops=%0d, fault_sidx=%0d)", rval, cyc);

        // 10. STEP 9: dp_reset (tx_rst) kills current epoch cleanly at packet boundary & mid-packet; requires new epoch
        // 9a: Start epoch=55 cleanly, send 2 frames (16 pkts), then inject packet-boundary tx_rst_m
        mux_en_m = 1'b0; rf_rst_m = 1'b1; ch_rf_rst_m = 8'hFF; ch_rst_req_m = 8'hFF;
        mux_epoch_m = 16'd55; mux_link_ok_m = 1'b1; m_ax_tready_m = 1'b1;
        repeat (20) @(posedge tx_clk_m);
        rf_rst_m = 1'b0; ch_rf_rst_m = 8'h00; ch_rst_req_m = 8'h00;
        repeat (10) @(posedge tx_clk_m);
        mux_en_m = 1'b1;
        repeat (10) @(posedge rf_clk);
        send_8ch_frame(32'hE00);
        send_8ch_frame(32'hE10);
        repeat (2500) @(posedge tx_clk_m);
        if (m_stat_pkts_m !== 64'd16) begin
            $display("FAIL: STEP9a pre-rst pkts=%0d exp=16", m_stat_pkts_m);
            errs = errs + 1;
        end
        // Inject packet-boundary tx_rst_m while mux_en_m=1, epoch=55
        tx_rst_m = 1'b1;
        repeat (4) @(posedge tx_clk_m);
        tx_rst_m = 1'b0;
        repeat (20) @(posedge tx_clk_m);
        // Input keeps advancing, link_ok=1, same epoch=55 -> must NOT transmit!
        send_8ch_frame(32'hE20);
        repeat (1500) @(posedge tx_clk_m);
        if (m_stat_pkts_m !== 64'd0 || m_ax_tvalid_m !== 1'b0 || !m_fault_vld_m) begin
            $display("FAIL: STEP9a same-epoch resumed after boundary dp_reset pkts=%0d tvalid=%0d fvld=%0d", m_stat_pkts_m, m_ax_tvalid_m, m_fault_vld_m);
            errs = errs + 1;
        end
        // Even toggling mux_en_m=0->1 without changing epoch=55 must remain blocked
        mux_en_m = 1'b0; repeat (10) @(posedge tx_clk_m);
        mux_en_m = 1'b1; repeat (10) @(posedge rf_clk);
        send_8ch_frame(32'hE30);
        repeat (1500) @(posedge tx_clk_m);
        if (m_stat_pkts_m !== 64'd0 || m_ax_tvalid_m !== 1'b0) begin
            $display("FAIL: STEP9a same-epoch toggle resumed pkts=%0d tvalid=%0d", m_stat_pkts_m, m_ax_tvalid_m);
            errs = errs + 1;
        end

        // 9b: Start epoch=56 cleanly, inject mid-packet tx_rst_m, verify no partial/stitched packet
        mux_en_m = 1'b0; rf_rst_m = 1'b1; ch_rf_rst_m = 8'hFF; ch_rst_req_m = 8'hFF;
        mux_epoch_m = 16'd56;
        repeat (20) @(posedge tx_clk_m);
        rf_rst_m = 1'b0; ch_rf_rst_m = 8'h00; ch_rst_req_m = 8'h00;
        repeat (10) @(posedge tx_clk_m);
        mux_en_m = 1'b1;
        repeat (10) @(posedge rf_clk);
        send_8ch_frame(32'hF00);
        // Wait until mid-packet (m_ax_tvalid_m && !m_ax_tlast_m)
        while (!(m_ax_tvalid_m && !m_ax_tlast_m)) @(posedge tx_clk_m);
        repeat (10) @(posedge tx_clk_m);
        tx_rst_m = 1'b1;
        repeat (4) @(posedge tx_clk_m);
        tx_rst_m = 1'b0;
        repeat (20) @(posedge tx_clk_m);
        send_8ch_frame(32'hF10);
        repeat (1500) @(posedge tx_clk_m);
        if (m_stat_pkts_m !== 64'd0 || m_ax_tvalid_m !== 1'b0) begin
            $display("FAIL: STEP9b mid-packet dp_reset resumed pkts=%0d tvalid=%0d", m_stat_pkts_m, m_ax_tvalid_m);
            errs = errs + 1;
        end

        // 9c: New epoch=57 starts cleanly with sample_idx=0 and zero half-packet errors
        rx_half_pkt_errs = 0;
        mux_en_m = 1'b0; rf_rst_m = 1'b1; ch_rf_rst_m = 8'hFF; ch_rst_req_m = 8'hFF;
        mux_epoch_m = 16'd57;
        repeat (20) @(posedge tx_clk_m);
        rf_rst_m = 1'b0; ch_rf_rst_m = 8'h00; ch_rst_req_m = 8'h00;
        repeat (10) @(posedge tx_clk_m);
        mux_en_m = 1'b1;
        repeat (10) @(posedge rf_clk);
        send_8ch_frame(32'hF20);
        repeat (1500) @(posedge tx_clk_m);
        if (m_stat_pkts_m !== 64'd8 || rx_ch_sidx[0] !== 0 || rx_ch_epoch[0] !== 57 || rx_half_pkt_errs !== 0 || m_fault_vld_m !== 1'b0) begin
            $display("FAIL: STEP9c new-epoch=57 pkts=%0d sidx=%0d epoch=%0d half_errs=%0d fvld=%0d", m_stat_pkts_m, rx_ch_sidx[0], rx_ch_epoch[0], rx_half_pkt_errs, m_fault_vld_m);
            errs = errs + 1;
        end
        $display("PASS_STEP9: dp_reset (boundary + mid-packet) kills same-epoch TX + clean new-epoch=57 verified");

        // STEP 10: Top-level sync delay & multi-cycle dp_reset (epoch_sync=1 during reset), same-epoch DSP reset, 0x48/0x4C preservation, and clean epoch=59
        // 10a: Short 1-cycle dp_reset pulse in epoch=55 + same-epoch DSP rf_rst_m -> blocked & fault_sidx preserved
        mux_en_m = 1'b0; rf_rst_m = 1'b1; ch_rf_rst_m = 8'hFF; ch_rst_req_m = 8'hFF;
        mux_epoch_m = 16'd55;
        repeat (20) @(posedge tx_clk_m);
        rf_rst_m = 1'b0; ch_rf_rst_m = 8'h00; ch_rst_req_m = 8'h00;
        repeat (10) @(posedge tx_clk_m);
        mux_en_m = 1'b1;
        repeat (10) @(posedge rf_clk);
        send_8ch_frame(32'hF30);
        send_8ch_frame(32'hF40);
        repeat (1200) @(posedge tx_clk_m);
        @(negedge tx_clk_m);
        tx_rst_m = 1'b1;
        @(negedge tx_clk_m);
        tx_rst_m = 1'b0;
        repeat (10) @(posedge tx_clk_m);
        // Same-epoch DSP reset (rf_rst_m=1 while mux_epoch_m=55)
        mux_en_m = 1'b0; rf_rst_m = 1'b1; ch_rf_rst_m = 8'hFF; ch_rst_req_m = 8'hFF;
        repeat (10) @(posedge tx_clk_m);
        rf_rst_m = 1'b0; ch_rf_rst_m = 8'h00; ch_rst_req_m = 8'h00;
        repeat (10) @(posedge tx_clk_m);
        mux_en_m = 1'b1;
        repeat (10) @(posedge rf_clk);
        send_8ch_frame(32'hF50);
        repeat (1500) @(posedge tx_clk_m);
        axi_read(19'h00048, rval);
        if (m_stat_pkts_m !== 64'd0 || m_ax_tvalid_m !== 1'b0 || !m_fault_vld_m || rval[2] !== 1'b1) begin
            $display("FAIL: STEP10a short dp_reset + same-epoch DSP reset resumed pkts=%0d tvalid=%0d fvld=%0d reg48=%08x", m_stat_pkts_m, m_ax_tvalid_m, m_fault_vld_m, rval);
            errs = errs + 1;
        end
        axi_read(19'h0004C, rval);
        if (rval !== 32'd1) begin
            $display("FAIL: STEP10a reg4C expected fault_first_sidx=1 got %0d", rval);
            errs = errs + 1;
        end

        // 10b: 24-cycle multi-cycle dp_reset while epoch forced to 16'd1 (top-level reset clobber simulation) + same-epoch DSP reset
        mux_en_m = 1'b0; rf_rst_m = 1'b1; ch_rf_rst_m = 8'hFF; ch_rst_req_m = 8'hFF;
        mux_epoch_m = 16'd58;
        repeat (20) @(posedge tx_clk_m);
        rf_rst_m = 1'b0; ch_rf_rst_m = 8'h00; ch_rst_req_m = 8'h00;
        repeat (10) @(posedge tx_clk_m);
        mux_en_m = 1'b1;
        repeat (10) @(posedge rf_clk);
        send_8ch_frame(32'hF60);
        send_8ch_frame(32'hF70);
        repeat (1200) @(posedge tx_clk_m);
        tx_rst_m = 1'b1;
        @(posedge tx_clk_m);
        mux_en_m = 1'b0;
        mux_epoch_m = 16'd1; // Simulate top-level forcing epoch=1 during multi-cycle reset
        repeat (23) @(posedge tx_clk_m);
        tx_rst_m = 1'b0;
        mux_epoch_m = 16'd58;
        repeat (10) @(posedge tx_clk_m);
        if (!m_fault_vld_m) begin
            $display("FAIL: STEP10b fault_sidx_valid cleared by 24-cycle dp_reset");
            errs = errs + 1;
        end
        // Same-epoch DSP reset in epoch=58 must keep fault_sidx_valid=1 and keep blocking TX
        rf_rst_m = 1'b1; ch_rf_rst_m = 8'hFF; ch_rst_req_m = 8'hFF;
        repeat (10) @(posedge tx_clk_m);
        rf_rst_m = 1'b0; ch_rf_rst_m = 8'h00; ch_rst_req_m = 8'h00;
        repeat (10) @(posedge tx_clk_m);
        axi_read(19'h00048, rval);
        if (!m_fault_vld_m || rval[2] !== 1'b1) begin
            $display("FAIL: STEP10b fault_sidx_valid cleared by same-epoch DSP reset reg48=%08x", rval);
            errs = errs + 1;
        end
        axi_read(19'h0004C, rval);
        if (rval !== 32'd1) begin
            $display("FAIL: STEP10b reg4C fault_first_sidx=%0d expected 1", rval);
            errs = errs + 1;
        end
        mux_en_m = 1'b1;
        repeat (10) @(posedge rf_clk);
        send_8ch_frame(32'hF80);
        repeat (1500) @(posedge tx_clk_m);
        if (m_stat_pkts_m !== 64'd0 || m_ax_tvalid_m !== 1'b0) begin
            $display("FAIL: STEP10b same-epoch=58 resumed after 24-cycle dp_reset + DSP reset pkts=%0d tvalid=%0d", m_stat_pkts_m, m_ax_tvalid_m);
            errs = errs + 1;
        end

        // 10c: Clean new epoch=59 starts from seq=0, sample_idx=0, zero half-packet errors
        rx_half_pkt_errs = 0;
        mux_en_m = 1'b0; rf_rst_m = 1'b1; ch_rf_rst_m = 8'hFF; ch_rst_req_m = 8'hFF;
        mux_epoch_m = 16'd59;
        repeat (20) @(posedge tx_clk_m);
        rf_rst_m = 1'b0; ch_rf_rst_m = 8'h00; ch_rst_req_m = 8'h00;
        repeat (10) @(posedge tx_clk_m);
        mux_en_m = 1'b1;
        repeat (10) @(posedge rf_clk);
        send_8ch_frame(32'hF90);
        repeat (1500) @(posedge tx_clk_m);
        axi_read(19'h00048, rval);
        if (m_stat_pkts_m !== 64'd8 || rx_ch_sidx[0] !== 0 || rx_ch_epoch[0] !== 59 || rx_half_pkt_errs !== 0 || m_fault_vld_m !== 1'b0 || rval[2] !== 1'b0) begin
            $display("FAIL: STEP10c new-epoch=59 pkts=%0d sidx=%0d epoch=%0d half_errs=%0d fvld=%0d reg48=%08x", m_stat_pkts_m, rx_ch_sidx[0], rx_ch_epoch[0], rx_half_pkt_errs, m_fault_vld_m, rval);
            errs = errs + 1;
        end
        $display("PASS_STEP10: 1-cycle & 24-cycle dp_reset + epoch=1 clobber + same-epoch DSP reset blocked + clean epoch=59 verified");

        // A three-timestamp limit admits every channel of the last timestamp.
        mux_en_m = 1'b0; rf_rst_m = 1'b1; ch_rf_rst_m = 8'hFF; ch_rst_req_m = 8'hFF;
        mux_epoch_m = 16'd60;
        axi_write(19'h00050, 32'h8000_0002);
        repeat (20) @(posedge tx_clk_m);
        rf_rst_m = 1'b0; ch_rf_rst_m = 8'h00; ch_rst_req_m = 8'h00;
        repeat (10) @(posedge tx_clk_m);
        mux_en_m = 1'b1;
        repeat (10) @(posedge rf_clk);
        axi_write(19'h00000, 32'h003C_FF89);
        // The capture configuration cannot be replaced while TX is enabled.
        axi_write(19'h00050, 32'h8000_0010);
        axi_read(19'h00050, rval);
        if (rval !== 32'h8000_0002) begin
            $display("FAIL: STEP11 limit changed while active: %08x", rval);
            errs = errs + 1;
        end
        repeat (6) begin
            send_8ch_frame(32'hFA0);
            repeat (1500) @(posedge tx_clk_m);
        end
        axi_read(19'h00020, rval);
        if (m_stat_pkts_m !== 64'd24 || rval !== 32'd24 || m_stat_drps_m !== 0 || m_fault_vld_m !== 0) begin
            $display("FAIL: STEP11 packets=%0d csr=%0d drops=%0d fault=%0d", m_stat_pkts_m, rval, m_stat_drps_m, m_fault_vld_m);
            errs = errs + 1;
        end
        $display("PASS_STEP11: source stops at 3 complete eight-channel timestamps");

        // STEP 12: Verify AF510008 CMAC RX diagnostic CSRs (0x54..0x60) & GT_EQ_CTRL (0x64)
        tb_rx_fec_corr   = 32'h0000_1234;
        tb_rx_fec_uncorr = 32'h0000_0005;
        tb_rx_diag_stat  = 32'h1403_00FF;
        axi_write(19'h00064, 32'h8005_1401); // LPM=1 + TX EQ override
        repeat (30) @(posedge tx_clk_m);
        axi_read(19'h00054, rval);
        if (rval !== 32'h0000_1234) begin $display("FAIL: STEP12 0x54=%08x", rval); errs = errs + 1; end
        axi_read(19'h00058, rval);
        if (rval !== 32'h0000_0005) begin $display("FAIL: STEP12 0x58=%08x", rval); errs = errs + 1; end
        axi_read(19'h0005C, rval);
        if (rval !== 32'h1403_00FF) begin $display("FAIL: STEP12 0x5C=%08x", rval); errs = errs + 1; end
        axi_read(19'h00064, rval);
        if (rval !== 32'h8005_1401 || tb_gt_eq_ctrl !== 32'h8005_1401) begin
            $display("FAIL: STEP12 0x64=%08x out=%08x", rval, tb_gt_eq_ctrl);
            errs = errs + 1;
        end
        axi_write(19'h00064, 32'h0000_0000);
        $display("PASS_STEP12: AF510008 CMAC RX diag CSRs (0x54..0x60) & GT_EQ_CTRL (0x64) verified");

        if (errs == 0) begin
            $display("T510_8T8R_SIM_PASS (0 errors)");
        end else begin
            $display("T510_8T8R_SIM_FAIL (%0d errors)", errs);
            $fatal(1);
        end
        $finish;
    end
endmodule
`default_nettype wire
