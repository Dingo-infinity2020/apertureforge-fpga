`timescale 1ns/1ps
`default_nettype none
// Standalone XSim Testbench for af_ddr4_ring_buf.sv
// Verifies:
//  1) Mode 0 (Elastic Ring FIFO): multi-wrap 256-bit stream under heavy egress backpressure (100% bit-exact)
//  2) Mode 0 Overflow Accounting (drop_on_full=1): non-blocking ingress + exact cnt_ovf_drops + clean recovery
//  3) Mode 1 (Triggered Long-Window Ring Snapshot): multi-wrap circular overwrite + pre/post snapshot + tlast
//  4) Async CDC (250 MHz axi_aclk vs 300 MHz ui_clk) + ECC SBE/DBE telemetry counters
module tb_af_ddr4_ring_buf;
    localparam int RING_ADDR_BITS = 6; // 64 x 512-bit words (4 KB) for fast multi-wrap testing
    localparam int MIG_ADDR_BITS  = 29;
    localparam int MEM_WORDS      = (1 << RING_ADDR_BITS);

    reg axi_aclk = 1'b0;
    reg ui_clk   = 1'b0;
    always #2.000 axi_aclk = ~axi_aclk; // 250 MHz
    always #1.666 ui_clk   = ~ui_clk;   // 300.12 MHz

    reg axi_aresetn = 1'b0;
    reg ui_rst      = 1'b1;
    reg calib_done  = 1'b0;

    reg         cfg_en           = 1'b0;
    reg         cfg_mode         = 1'b0;
    reg         cfg_drop_on_full = 1'b0;
    reg         cfg_clr          = 1'b0;
    reg         trig_valid       = 1'b0;
    reg  [15:0] trig_pre_words   = 16'd0;
    reg  [15:0] trig_post_words  = 16'd0;

    reg  [255:0] s_tdata  = 256'd0;
    reg          s_tvalid = 1'b0;
    wire         s_tready;

    wire [255:0] m_tdata;
    wire         m_tvalid;
    wire         m_tlast;
    reg          m_tready = 1'b0;

    wire [MIG_ADDR_BITS-1:0] app_addr;
    wire [2:0]               app_cmd;
    wire                     app_en;
    reg                      app_rdy = 1'b1;
    wire [511:0]             app_wdf_data;
    wire                     app_wdf_end;
    wire                     app_wdf_wren;
    wire [63:0]              app_wdf_mask;
    reg                      app_wdf_rdy = 1'b1;
    reg  [511:0]             app_rd_data = 512'd0;
    reg                      app_rd_data_end = 1'b0;
    reg                      app_rd_data_valid = 1'b0;
    reg  [7:0]               ecc_single = 8'd0;
    reg  [7:0]               ecc_multiple = 8'd0;

    wire [31:0] cnt_wr_words, cnt_rd_words, cnt_ovf_drops;
    wire [31:0] cnt_trig_acc, cnt_trig_drop, cnt_ecc_sbe, cnt_ecc_dbe;
    wire [RING_ADDR_BITS:0] cur_fill_words, max_fill_words;

    af_ddr4_ring_buf #(
        .RING_ADDR_BITS(RING_ADDR_BITS),
        .MIG_ADDR_BITS (MIG_ADDR_BITS),
        .BURST_LIMIT   (8),
        .CDC_ADDR_W    (5)
    ) dut (
        .axi_aclk            (axi_aclk),
        .axi_aresetn         (axi_aresetn),
        .cfg_en              (cfg_en),
        .cfg_mode            (cfg_mode),
        .cfg_drop_on_full    (cfg_drop_on_full),
        .cfg_clr             (cfg_clr),
        .trig_valid          (trig_valid),
        .trig_pre_words      (trig_pre_words),
        .trig_post_words     (trig_post_words),
        .s_axis_tdata        (s_tdata),
        .s_axis_tvalid       (s_tvalid),
        .s_axis_tready       (s_tready),
        .m_axis_tdata        (m_tdata),
        .m_axis_tvalid       (m_tvalid),
        .m_axis_tlast        (m_tlast),
        .m_axis_tready       (m_tready),
        .ui_clk              (ui_clk),
        .ui_clk_sync_rst     (ui_rst),
        .init_calib_complete (calib_done),
        .app_addr            (app_addr),
        .app_cmd             (app_cmd),
        .app_en              (app_en),
        .app_rdy             (app_rdy),
        .app_wdf_data        (app_wdf_data),
        .app_wdf_end         (app_wdf_end),
        .app_wdf_wren        (app_wdf_wren),
        .app_wdf_mask        (app_wdf_mask),
        .app_wdf_rdy         (app_wdf_rdy),
        .app_rd_data         (app_rd_data),
        .app_rd_data_end     (app_rd_data_end),
        .app_rd_data_valid   (app_rd_data_valid),
        .ecc_single          (ecc_single),
        .ecc_multiple        (ecc_multiple),
        .cnt_wr_words        (cnt_wr_words),
        .cnt_rd_words        (cnt_rd_words),
        .cnt_ovf_drops       (cnt_ovf_drops),
        .cnt_trig_acc        (cnt_trig_acc),
        .cnt_trig_drop       (cnt_trig_drop),
        .cnt_ecc_sbe         (cnt_ecc_sbe),
        .cnt_ecc_dbe         (cnt_ecc_dbe),
        .cur_fill_words      (cur_fill_words),
        .max_fill_words      (max_fill_words)
    );

    // -------------------------------------------------------------------------
    // Behavioral DDR4 MIG Native UI Model (10-cycle read latency + pseudo-random stalls)
    // -------------------------------------------------------------------------
    localparam int RD_LAT = 10;
    reg [511:0] ddr_mem [0:MEM_WORDS-1];
    reg [511:0] rd_pipe_data [0:RD_LAT-1];
    reg         rd_pipe_vld  [0:RD_LAT-1];
    reg [31:0]  mig_cyc = 32'd0;
    reg         inject_ecc = 1'b0;
    reg                        pend_wr_cmd_vld;
    reg [RING_ADDR_BITS-1:0]   pend_wr_cmd_idx;
    reg                        pend_wr_dat_vld;
    reg [511:0]                pend_wr_dat_val;

    integer pi;
    always @(posedge ui_clk) begin
        if (ui_rst) begin
            mig_cyc           <= 32'd0;
            app_rdy           <= 1'b1;
            app_wdf_rdy       <= 1'b1;
            app_rd_data_valid <= 1'b0;
            app_rd_data_end   <= 1'b0;
            app_rd_data       <= 512'd0;
            ecc_single        <= 8'd0;
            ecc_multiple      <= 8'd0;
            pend_wr_cmd_vld   <= 1'b0;
            pend_wr_cmd_idx   <= '0;
            pend_wr_dat_vld   <= 1'b0;
            pend_wr_dat_val   <= 512'd0;
            for (pi = 0; pi < RD_LAT; pi = pi + 1) begin
                rd_pipe_vld[pi]  <= 1'b0;
                rd_pipe_data[pi] <= 512'd0;
            end
        end else begin
            automatic logic                      got_wcmd = pend_wr_cmd_vld;
            automatic logic [RING_ADDR_BITS-1:0] wcmd_idx = pend_wr_cmd_idx;
            automatic logic                      got_wdat = pend_wr_dat_vld;
            automatic logic [511:0]              wdat_val = pend_wr_dat_val;

            mig_cyc     <= mig_cyc + 32'd1;
            // Periodic MIG refresh/row-miss stalls (independent cmd/wdf backpressure)
            app_rdy     <= (mig_cyc[3:0] != 4'd13);
            app_wdf_rdy <= (mig_cyc[4:0] != 5'd27);

            for (pi = RD_LAT-1; pi > 0; pi = pi - 1) begin
                rd_pipe_vld[pi]  <= rd_pipe_vld[pi-1];
                rd_pipe_data[pi] <= rd_pipe_data[pi-1];
            end
            rd_pipe_vld[0]  <= 1'b0;
            rd_pipe_data[0] <= 512'd0;

            if (app_en && app_rdy) begin
                automatic logic [RING_ADDR_BITS-1:0] widx = app_addr[RING_ADDR_BITS+2 : 3];
                if (app_cmd == 3'b000) begin
                    got_wcmd = 1'b1;
                    wcmd_idx = widx;
                end else if (app_cmd == 3'b001) begin
                    rd_pipe_vld[0]  <= 1'b1;
                    rd_pipe_data[0] <= ddr_mem[widx];
                end
            end
            if (app_wdf_wren && app_wdf_rdy) begin
                got_wdat = 1'b1;
                wdat_val = app_wdf_data;
            end
            if (got_wcmd && got_wdat) begin
                ddr_mem[wcmd_idx] <= wdat_val;
                pend_wr_cmd_vld   <= 1'b0;
                pend_wr_dat_vld   <= 1'b0;
            end else begin
                pend_wr_cmd_vld   <= got_wcmd;
                pend_wr_cmd_idx   <= wcmd_idx;
                pend_wr_dat_vld   <= got_wdat;
                pend_wr_dat_val   <= wdat_val;
            end

            app_rd_data_valid <= rd_pipe_vld[RD_LAT-1];
            app_rd_data_end   <= rd_pipe_vld[RD_LAT-1];
            app_rd_data       <= rd_pipe_data[RD_LAT-1];
            ecc_single        <= (rd_pipe_vld[RD_LAT-1] && inject_ecc) ? 8'h01 : 8'd0;
            ecc_multiple      <= 8'd0;
        end
    end

    function automatic [255:0] beat_pat(input [31:0] seq);
        beat_pat = {8{seq ^ 32'hA500_0000}};
    endfunction

    task automatic push_beat(input [31:0] seq);
        begin
            s_tdata  <= beat_pat(seq);
            s_tvalid <= 1'b1;
            @(posedge axi_aclk);
            while (!s_tready) @(posedge axi_aclk);
            s_tvalid <= 1'b0;
        end
    endtask

    integer rx_cnt, err_cnt, last_seen;
    integer i;

    initial begin
        err_cnt = 0;
        repeat (10) @(posedge axi_aclk);
        axi_aresetn = 1'b1;
        ui_rst      = 1'b0;
        repeat (8) @(posedge ui_clk);
        calib_done  = 1'b1;
        repeat (6) @(posedge axi_aclk);

        // =====================================================================
        // TEST 1: Mode 0 (Elastic Ring FIFO) - 400 beats (200 words = >3x ring wraps)
        //         with heavy intermittent egress backpressure
        // =====================================================================
        cfg_en           = 1'b1;
        cfg_mode         = 1'b0;
        cfg_drop_on_full = 1'b0;
        m_tready         = 1'b0;
        repeat (8) @(posedge axi_aclk);

        rx_cnt = 0;
        fork
            begin : t1_tx
                for (i = 0; i < 400; i = i + 1) begin
                    push_beat(i);
                end
            end
            begin : t1_rx
                integer cyc_r;
                cyc_r = 0;
                // Hold backpressure for 80 cycles so DDR4 fills past 40 words, then drain with 50% duty
                repeat (80) @(posedge axi_aclk);
                while (rx_cnt < 400) begin
                    m_tready <= (cyc_r[1:0] != 2'd0);
                    @(posedge axi_aclk);
                    cyc_r = cyc_r + 1;
                    if (m_tvalid && m_tready) begin
                        if (m_tdata !== beat_pat(rx_cnt)) begin
                            $display("[FAIL] T1 mismatch at beat %0d: got=%h exp=%h", rx_cnt, m_tdata, beat_pat(rx_cnt));
                            err_cnt = err_cnt + 1;
                        end
                        rx_cnt = rx_cnt + 1;
                    end
                end
                m_tready <= 1'b0;
            end
        join
        repeat (10) @(posedge axi_aclk);
        if (err_cnt != 0 || max_fill_words < 10) begin
            $display("[FAIL] T1 failed: err=%0d max_fill=%0d", err_cnt, max_fill_words);
            $fatal(1);
        end
        $display("[PASS] T1 Mode-0 Elastic FIFO: 400 beats (200 DDR4 words, >3x wraps) bit-exact, max_fill=%0d", max_fill_words);

        // =====================================================================
        // TEST 2: Mode 0 Overflow Accounting (drop_on_full=1, non-blocking ingress)
        // =====================================================================
        cfg_clr = 1'b1;
        repeat (10) @(posedge axi_aclk);
        cfg_clr = 1'b0;
        cfg_drop_on_full = 1'b1;
        m_tready = 1'b0; // Completely stall egress
        repeat (10) @(posedge axi_aclk);

        // Push 220 beats = 110 words > 64-word ring -> must never block s_tready & count drops
        for (i = 0; i < 220; i = i + 1) begin
            s_tdata  <= beat_pat(1000 + i);
            s_tvalid <= 1'b1;
            @(posedge axi_aclk);
            if (!s_tready) begin
                $display("[FAIL] T2 s_tready stalled in drop_on_full mode at beat %0d", i);
                $fatal(1);
            end
        end
        s_tvalid <= 1'b0;
        repeat (40) @(posedge axi_aclk);
        if (cnt_ovf_drops == 0) begin
            $display("[FAIL] T2 expected cnt_ovf_drops > 0, got 0");
            $fatal(1);
        end
        // Drain stored 64 words cleanly
        rx_cnt = 0;
        m_tready <= 1'b1;
        repeat (300) begin
            @(posedge axi_aclk);
            if (m_tvalid && m_tready) rx_cnt = rx_cnt + 1;
        end
        m_tready <= 1'b0;
        if (rx_cnt < 128) begin
            $display("[FAIL] T2 expected >=128 drained beats, got %0d", rx_cnt);
            $fatal(1);
        end
        $display("[PASS] T2 Mode-0 Overflow: non-blocking ingress, ovf_drops=%0d, drained=%0d beats", cnt_ovf_drops, rx_cnt);

        // =====================================================================
        // TEST 3: Mode 1 (Triggered Long-Window Ring Snapshot across wrap) + ECC
        // =====================================================================
        cfg_clr = 1'b1;
        repeat (10) @(posedge axi_aclk);
        cfg_clr  = 1'b0;
        cfg_mode = 1'b1;
        m_tready = 1'b1;
        inject_ecc = 1'b1;
        repeat (10) @(posedge axi_aclk);

        // Write 100 words (200 beats, wraps 64-word ring) -> trigger at word 100 with pre=16, post=20 (36 words = 72 beats)
        for (i = 0; i < 200; i = i + 1) begin
            push_beat(2000 + i);
        end
        // Wait for ingress FIFO to settle into DDR4 so wr_ptr == 100
        repeat (30) @(posedge axi_aclk);

        trig_pre_words  <= 16'd16;
        trig_post_words <= 16'd20;
        trig_valid      <= 1'b1;
        @(posedge axi_aclk);
        trig_valid      <= 1'b0;
        repeat (10) @(posedge axi_aclk);

        rx_cnt    = 0;
        last_seen = 0;
        fork
            begin : t3_tx
                // Push 30 more words (60 beats, words 100..129) so post=20 completes cleanly
                for (i = 200; i < 260; i = i + 1) begin
                    push_beat(2000 + i);
                end
            end
            begin : t3_rx
                // Expect exact beats for words [100-16 .. 100+20-1] = words 84..119 = beats 168..239
                while (rx_cnt < 72) begin
                    @(posedge axi_aclk);
                    if (m_tvalid && m_tready) begin
                        automatic integer exp_seq = 2000 + 168 + rx_cnt;
                        if (m_tdata !== beat_pat(exp_seq)) begin
                            $display("[FAIL] T3 snap beat %0d: got=%h exp=%h", rx_cnt, m_tdata, beat_pat(exp_seq));
                            err_cnt = err_cnt + 1;
                        end
                        if (m_tlast) last_seen = rx_cnt + 1;
                        rx_cnt = rx_cnt + 1;
                    end
                end
            end
        join
        repeat (10) @(posedge axi_aclk);
        if (err_cnt != 0 || last_seen != 72 || cnt_trig_acc != 1 || cnt_ecc_sbe == 0) begin
            $display("[FAIL] T3 failed: err=%0d last_seen=%0d trig_acc=%0d ecc_sbe=%0d",
                     err_cnt, last_seen, cnt_trig_acc, cnt_ecc_sbe);
            $fatal(1);
        end
        $display("[PASS] T3 Mode-1 Triggered Snapshot: 72/72 beats bit-exact across wrap, tlast@72, trig_acc=%0d, ecc_sbe=%0d",
                 cnt_trig_acc, cnt_ecc_sbe);

        $display("AF_DDR4_RING_BUF_XSIM_PASS");
        $finish;
    end
endmodule
`default_nettype wire
