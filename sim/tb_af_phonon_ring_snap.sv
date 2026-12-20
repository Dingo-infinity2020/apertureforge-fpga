`timescale 1ns/1ps
`default_nettype none

module tb_af_phonon_ring_snap;
    reg clk = 1'b0;
    always #2 clk = ~clk; // 250 MHz

    reg         rst = 1'b1;
    reg         enable = 1'b1;
    reg         flush_en = 1'b0;

    reg         s0_valid = 1'b0;
    reg  [6:0]  s0_ch = 7'd0;
    reg  [63:0] s0_sample_idx = 64'd0;
    reg  [31:0] s0_i = 32'd0;
    reg  [31:0] s0_q = 32'd0;

    reg         s1_valid = 1'b0;
    reg  [6:0]  s1_ch = 7'd0;
    reg  [63:0] s1_sample_idx = 64'd0;
    reg  [31:0] s1_i = 32'd0;
    reg  [31:0] s1_q = 32'd0;

    reg         trig_valid = 1'b0;
    reg  [7:0]  trig_ch = 8'd0;
    reg  [63:0] trig_sample_idx = 64'd0;
    reg  [7:0]  trig_ev_class = 8'd0;
    reg  [15:0] trig_burst_id = 16'd0;

    wire [255:0] m_tdata;
    wire [31:0]  m_tkeep;
    wire         m_tvalid;
    reg          m_tready = 1'b1;
    wire         m_tlast;

    wire [31:0] cnt_emitted, cnt_merged, cnt_ovf, cnt_late, cnt_bp_abort;

    af_phonon_ring_snap #(
        .N_SNAP_CH_PER_LINE (16),
        .RING_BITS          (9),
        .PRE_US             (64),
        .POST_US            (288),
        .MAX_MERGED_US      (448),
        .QUEUE_BITS         (4) // 16-entry queue for easy overflow testing
    ) dut (
        .clk                (clk),
        .rst                (rst),
        .enable             (enable),
        .flush_en           (flush_en),
        .s0_valid           (s0_valid),
        .s0_ch              (s0_ch),
        .s0_sample_idx      (s0_sample_idx),
        .s0_i               (s0_i),
        .s0_q               (s0_q),
        .s1_valid           (s1_valid),
        .s1_ch              (s1_ch),
        .s1_sample_idx      (s1_sample_idx),
        .s1_i               (s1_i),
        .s1_q               (s1_q),
        .trig_valid         (trig_valid),
        .trig_ch            (trig_ch),
        .trig_sample_idx    (trig_sample_idx),
        .trig_ev_class      (trig_ev_class),
        .trig_burst_id      (trig_burst_id),
        .m_axis_tdata       (m_tdata),
        .m_axis_tkeep       (m_tkeep),
        .m_axis_tvalid      (m_tvalid),
        .m_axis_tready      (m_tready),
        .m_axis_tlast       (m_tlast),
        .cnt_snaps_emitted  (cnt_emitted),
        .cnt_snaps_merged   (cnt_merged),
        .cnt_snaps_ovf_drop (cnt_ovf),
        .cnt_snaps_late_drop(cnt_late),
        .cnt_snaps_bp_abort (cnt_bp_abort)
    );

    // Deterministic sample value encoder: I = (line<<24)|(ch<<16)|sample_idx[15:0], Q = ~I
    function automatic [31:0] enc_i(input int line, input int ch, input longint sidx);
        enc_i = ((line & 1) << 24) | ((ch & 127) << 16) | (sidx & 16'hFFFF);
    endfunction

    task automatic push_sample_both(input int ch, input longint sidx);
        begin
            @(posedge clk);
            s0_valid      <= 1'b1;
            s0_ch         <= ch[6:0];
            s0_sample_idx <= sidx;
            s0_i          <= enc_i(0, ch, sidx);
            s0_q          <= ~enc_i(0, ch, sidx);
            s1_valid      <= 1'b1;
            s1_ch         <= ch[6:0];
            s1_sample_idx <= sidx;
            s1_i          <= enc_i(1, ch, sidx);
            s1_q          <= ~enc_i(1, ch, sidx);
            @(posedge clk);
            s0_valid      <= 1'b0;
            s1_valid      <= 1'b0;
        end
    endtask

    task automatic fire_trig(input int line, input int ch, input longint tidx, input int cls, input int bid);
        begin
            @(posedge clk);
            trig_valid      <= 1'b1;
            trig_ch         <= {line[0], ch[6:0]};
            trig_sample_idx <= tidx;
            trig_ev_class   <= cls[7:0];
            trig_burst_id   <= bid[15:0];
            @(posedge clk);
            trig_valid      <= 1'b0;
        end
    endtask

    // Output checker monitor
    int pkt_count = 0;
    int err_count = 0;
    reg        in_pkt = 1'b0;
    int        exp_line = 0;
    int        exp_ch = 0;
    longint    exp_sidx = 0;
    int        exp_rem = 0;
    int        last_nsamp = 0;
    reg        last_merged = 1'b0;
    reg        last_flush_trunc = 1'b0;

    always @(posedge clk) begin
        if (rst) begin
            in_pkt <= 1'b0;
        end else if (m_tvalid && m_tready) begin
            if (!in_pkt) begin
                if (m_tdata[15:0] !== 16'hAF30) begin
                    $display("[FAIL] Bad magic 0x%04x", m_tdata[15:0]);
                    err_count = err_count + 1;
                end
                exp_line         = m_tdata[31:24];
                exp_ch           = m_tdata[47:32] & 16'h007F;
                exp_rem          = m_tdata[63:48];
                exp_sidx         = m_tdata[127:64];
                last_nsamp       = m_tdata[63:48];
                last_merged      = m_tdata[224];
                last_flush_trunc = m_tdata[225];
                in_pkt           <= 1'b1;
            end else begin
                // Check 4 samples in beat
                for (int k = 0; k < 4; k++) begin
                    logic [31:0] got_i, got_q, ei, eq;
                    got_i = m_tdata[k*64 +: 32];
                    got_q = m_tdata[k*64 + 32 +: 32];
                    ei    = enc_i(exp_line, exp_ch, exp_sidx);
                    eq    = ~ei;
                    if (got_i !== ei || got_q !== eq) begin
                        $display("[FAIL] Pkt %0d sample mismatch at sidx=%0d: got (%08x,%08x) exp (%08x,%08x)",
                                 pkt_count, exp_sidx, got_i, got_q, ei, eq);
                        err_count = err_count + 1;
                    end
                    exp_sidx = exp_sidx + 1;
                    exp_rem  = exp_rem - 1;
                end
                if (m_tlast) begin
                    in_pkt    <= 1'b0;
                    pkt_count <= pkt_count + 1;
                end
            end
        end
    end

    int i;
    initial begin
        repeat (10) @(posedge clk);
        rst <= 1'b0;
        repeat (4) @(posedge clk);

        // -----------------------------------------------------------------
        // TEST 1: Normal 64 pre + 288 post = 352 us snapshot with 20 us trigger latency
        // -----------------------------------------------------------------
        for (i = 0; i < 120; i++) push_sample_both(3, i);
        // Trigger at trig_idx=100 arriving at cur_idx=119 (20 us FIR+peak latency)
        fire_trig(0, 3, 100, 1, 1);
        for (i = 120; i < 400; i++) push_sample_both(3, i);
        repeat (1100) @(posedge clk);
        if (pkt_count != 1 || last_nsamp != 352 || last_merged !== 1'b0) begin
            $display("[FAIL] TEST 1: pkt_count=%0d nsamp=%0d merged=%0d", pkt_count, last_nsamp, last_merged);
            err_count = err_count + 1;
        end else begin
            $display("[PASS] TEST 1: Normal 352 us snapshot (64 pre + 288 post, 20 us latency) bit-exact");
        end

        // -----------------------------------------------------------------
        // TEST 2: Overlapping triggers on Line 1 ch 5 -> merged window (408 us <= 448 us)
        // -----------------------------------------------------------------
        for (i = 400; i < 520; i++) push_sample_both(5, i);
        fire_trig(1, 5, 500, 1, 2);
        // Second overlapping trigger at 556 (within 500+288)
        for (i = 520; i < 570; i++) push_sample_both(5, i);
        fire_trig(1, 5, 556, 2, 2);
        for (i = 570; i < 900; i++) push_sample_both(5, i);
        repeat (1300) @(posedge clk);
        if (pkt_count != 2 || last_nsamp != 408 || last_merged !== 1'b1 || cnt_merged != 1) begin
            $display("[FAIL] TEST 2: pkt_count=%0d nsamp=%0d merged=%0d cnt_merged=%0d",
                     pkt_count, last_nsamp, last_merged, cnt_merged);
            err_count = err_count + 1;
        end else begin
            $display("[PASS] TEST 2: Overlapping triggers merged cleanly (nsamp=408, cnt_merged=1)");
        end

        // -----------------------------------------------------------------
        // TEST 3: Late trigger (pre-trigger already wrapped > 512 us) -> explicit late drop
        // -----------------------------------------------------------------
        fire_trig(0, 3, 150, 1, 3); // cur_idx=899, start_idx=86 -> diff=813 >= 496 -> late drop
        repeat (10) @(posedge clk);
        if (cnt_late != 1) begin
            $display("[FAIL] TEST 3: expected cnt_late=1, got %0d", cnt_late);
            err_count = err_count + 1;
        end else begin
            $display("[PASS] TEST 3: Late trigger dropped explicitly (cnt_late=1)");
        end

        // -----------------------------------------------------------------
        // TEST 4: Queue overflow (18 triggers while stalled) -> explicit ovf_drop
        // -----------------------------------------------------------------
        m_tready <= 1'b0;
        for (i = 900; i < 980; i++) begin
            for (int c = 0; c < 16; c++) push_sample_both(c, i);
        end
        // Fire 18 distinct triggers (1 goes active in ST_WAIT, 16 fill queue, 1 overflows!)
        for (int c = 0; c < 16; c++) fire_trig(0, c, 964, 1, 4);
        fire_trig(1, 0, 964, 1, 4);
        fire_trig(1, 1, 964, 1, 4);
        repeat (10) @(posedge clk);
        if (cnt_ovf < 1) begin
            $display("[FAIL] TEST 4: expected cnt_ovf>=1, got %0d", cnt_ovf);
            err_count = err_count + 1;
        end else begin
            $display("[PASS] TEST 4: Queue overflow explicitly counted (cnt_ovf=%0d)", cnt_ovf);
        end

        // -----------------------------------------------------------------
        // TEST 5: Backpressure release + flush_en drain without deadlock
        // -----------------------------------------------------------------
        m_tready <= 1'b1;
        flush_en <= 1'b1;
        repeat (5000) @(posedge clk);
        flush_en <= 1'b0;
        if (err_count == 0 && pkt_count >= 10) begin
            $display("[PASS] TEST 5: Backpressure + flush drain deadlock-free (total pkts=%0d, emitted=%0d)",
                     pkt_count, cnt_emitted);
        end else begin
            $display("[FAIL] TEST 5: err_count=%0d pkt_count=%0d", err_count, pkt_count);
            err_count = err_count + 1;
        end

        if (err_count == 0) begin
            $display("AF_PHONON_RING_SNAP_XSIM_PASS");
        end else begin
            $display("AF_PHONON_RING_SNAP_XSIM_FAIL (errors=%0d)", err_count);
        end
        $finish;
    end
endmodule
`default_nettype wire
