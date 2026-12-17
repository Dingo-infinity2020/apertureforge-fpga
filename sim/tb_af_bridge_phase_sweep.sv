`timescale 1ns/1ps
// Burst-phase and stall-duration margin sweep for KU5P 0xAF000016 af_core100g_pcie_bridge (hybrid_4p5ms).
// Models:
//   1. Realistic T510 8T8R 10 kHz bursty ingress: 8 frames back-to-back (126 x 64B beats each = 8032 B)
//      every 100.000 us (32,226 s_clk cycles @ 322.266 MHz), swept across 8 burst phases (0..99 us).
//   2. Uniform 80,000 fps ingress reference (1 frame every 12.500 us = 4,028 s_clk cycles).
//   3. Non-zero initial backlog (16 frames = 1 sync read() chunk of 128,512 B) under worst burst phase.
// Reports for every scenario: stall_us, phase_us, mode, backlog, tx_frames, rx_frames, drop_frames,
// peak_frames, trunc_frames, payload_errs, seq_gaps, full_drain_clean.
module tb_af_bridge_phase_sweep #(
    parameter integer URAM_DEPTH_P       = 32768,
    parameter integer BRAM_DEPTH_P       = 32768,
    parameter integer BRAM_CASCADE_P     = 4,
    parameter integer URAM_EXTRA_P       = 16384,
    parameter integer BRAM_EXTRA_P       = 8192,
    parameter bit     COMPACT_TKEEP_P    = 1'b1
);
    // Clocks: s_clk = 322.266 MHz (3.10303 ns -> half = 1.5515 ns), m_clk = 250.000 MHz (4.000 ns -> half = 2.000 ns)
    logic s_clk = 1'b0;
    logic m_clk = 1'b0;
    always #1.5515 s_clk = ~s_clk;
    always #2.0000 m_clk = ~m_clk;

    logic         s_rst = 1'b1;
    logic         m_rst = 1'b1;
    logic         cfg_enable = 1'b1;
    logic         cfg_drop_on_full = 1'b1;

    logic [511:0] s_axis_tdata = '0;
    logic [63:0]  s_axis_tkeep = '0;
    logic         s_axis_tlast = 1'b0;
    logic         s_axis_tvalid = 1'b0;
    wire          s_axis_tready;

    wire [63:0]   stat_in_frames;
    wire [31:0]   stat_drop_frames;

    wire [255:0]  m_axis_tdata;
    wire [31:0]   m_axis_tkeep;
    wire          m_axis_tlast;
    wire          m_axis_tvalid;
    logic         m_axis_tready = 1'b1;

    wire [63:0]   stat_out_frames;
    wire [63:0]   stat_out_beats;

    af_core100g_pcie_bridge #(
        .FIFO_DEPTH          (1024),
        .URAM_DEPTH          (URAM_DEPTH_P),
        .BRAM_DEPTH          (BRAM_DEPTH_P),
        .BRAM_CASCADE_HEIGHT (BRAM_CASCADE_P),
        .URAM_EXTRA_DEPTH    (URAM_EXTRA_P),
        .BRAM_EXTRA_DEPTH    (BRAM_EXTRA_P),
        .COMPACT_TKEEP       (COMPACT_TKEEP_P),
        .MAX_FRAME_BEATS_256 (256)
    ) dut (
        .s_clk            (s_clk),
        .s_rst            (s_rst),
        .cfg_enable       (cfg_enable),
        .cfg_drop_on_full (cfg_drop_on_full),
        .s_axis_tdata     (s_axis_tdata),
        .s_axis_tkeep     (s_axis_tkeep),
        .s_axis_tlast     (s_axis_tlast),
        .s_axis_tvalid    (s_axis_tvalid),
        .s_axis_tready    (s_axis_tready),
        .stat_in_frames   (stat_in_frames),
        .stat_drop_frames (stat_drop_frames),
        .m_clk            (m_clk),
        .m_rst            (m_rst),
        .m_axis_tdata     (m_axis_tdata),
        .m_axis_tkeep     (m_axis_tkeep),
        .m_axis_tlast     (m_axis_tlast),
        .m_axis_tvalid    (m_axis_tvalid),
        .m_axis_tready    (m_axis_tready),
        .stat_out_frames  (stat_out_frames),
        .stat_out_beats   (stat_out_beats)
    );

    integer      out_beat_in_frame = 0;
    integer      truncated_frames  = 0;
    integer      payload_errors    = 0;
    integer      out_seq_gaps      = 0;
    logic [31:0] cur_out_seq       = 32'd0;
    logic [31:0] last_out_seq      = 32'd0;
    logic        seen_out_seq      = 1'b0;
    integer      tx_frames         = 0;
    integer      rx_frames         = 0;
    integer      peak_frames       = 0;

    // Drain throttle: 0 = stalled, 1 = 8.0 GB/s, 4 = 2.0 GB/s
    integer      drain_div         = 1;
    integer      drain_phase       = 0;
    always @(posedge m_clk) begin
        if (m_rst) begin
            drain_phase   <= 0;
            m_axis_tready <= 1'b0;
        end else if (drain_div == 0) begin
            drain_phase   <= 0;
            m_axis_tready <= 1'b0;
        end else if (drain_div == 1) begin
            m_axis_tready <= 1'b1;
        end else begin
            if (drain_phase + 1 >= drain_div) begin
                drain_phase   <= 0;
                m_axis_tready <= 1'b1;
            end else begin
                drain_phase   <= drain_phase + 1;
                m_axis_tready <= 1'b0;
            end
        end
    end

    always @(posedge m_clk) begin
        if (m_rst) begin
            out_beat_in_frame <= 0;
            truncated_frames  <= 0;
            payload_errors    <= 0;
            out_seq_gaps      <= 0;
            cur_out_seq       <= 32'd0;
            last_out_seq      <= 32'd0;
            seen_out_seq      <= 1'b0;
            rx_frames         <= 0;
            peak_frames       <= 0;
        end else begin
            if ((tx_frames - rx_frames - integer'(stat_drop_frames)) > peak_frames)
                peak_frames <= tx_frames - rx_frames - integer'(stat_drop_frames);

            if (m_axis_tvalid && m_axis_tready) begin
                if (out_beat_in_frame == 0) begin
                    logic [31:0] seq_now;
                    seq_now = m_axis_tdata[63:32];
                    cur_out_seq <= seq_now;
                    if (m_axis_tdata[31:0] != 32'h0003_0000 || m_axis_tdata[255:64] != 192'd0)
                        payload_errors <= payload_errors + 1;
                    if (seen_out_seq && (seq_now != last_out_seq + 32'd1))
                        out_seq_gaps <= out_seq_gaps + 1;
                    last_out_seq <= seq_now;
                    seen_out_seq <= 1'b1;
                end else begin
                    if (m_axis_tdata != {8{cur_out_seq}})
                        payload_errors <= payload_errors + 1;
                end
                if (m_axis_tlast) begin
                    if (out_beat_in_frame != 250 || m_axis_tkeep != 32'hFFFF_FFFF)
                        truncated_frames <= truncated_frames + 1;
                    out_beat_in_frame <= 0;
                    rx_frames <= rx_frames + 1;
                end else begin
                    if (m_axis_tkeep != 32'hFFFF_FFFF)
                        truncated_frames <= truncated_frames + 1;
                    out_beat_in_frame <= out_beat_in_frame + 1;
                end
            end
        end
    end

    task automatic reset_dut();
        begin
            s_rst = 1'b1;
            m_rst = 1'b1;
            s_axis_tvalid = 1'b0;
            s_axis_tlast  = 1'b0;
            s_axis_tkeep  = 64'd0;
            s_axis_tdata  = 512'd0;
            drain_div     = 1;
            tx_frames     = 0;
            repeat (32) @(posedge s_clk);
            s_rst = 1'b0;
            m_rst = 1'b0;
            repeat (16) @(posedge s_clk);
        end
    endtask

    task automatic send_frame(input logic [31:0] seq, output integer cyc_used);
        integer b;
        integer inf;
        begin
            cyc_used = 0;
            for (b = 0; b < 126; b = b + 1) begin
                s_axis_tvalid <= 1'b1;
                if (b == 0)
                    s_axis_tdata <= {{8{seq}}, 192'd0, seq, 32'h0003_0000};
                else
                    s_axis_tdata <= {16{seq}};
                s_axis_tkeep <= (b == 125) ? 64'h0000_0000_FFFF_FFFF : 64'hFFFF_FFFF_FFFF_FFFF;
                s_axis_tlast <= (b == 125);
                do begin
                    @(posedge s_clk);
                    cyc_used = cyc_used + 1;
                end while (!s_axis_tready);
            end
            s_axis_tvalid <= 1'b0;
            s_axis_tlast  <= 1'b0;
            tx_frames = tx_frames + 1;
            inf = tx_frames - rx_frames - integer'(stat_drop_frames);
            if (inf > peak_frames) peak_frames = inf;
        end
    endtask

    task automatic run_scenario(
        input string  label,
        input bit     bursty,
        input real    phase_us,
        input integer backlog_frames,
        input real    stall_us,
        input integer rec_div
    );
        logic [31:0] seq;
        integer i, ch, n_pre_ticks, n_post_ticks, n_stall_ticks, f_cyc, tick_cyc;
        real stall_ns, phase_ns;
        integer total_ticks;
        integer drop_i, wcnt;
        bit clean;
        begin
            reset_dut();
            seq = 32'd0;
            stall_ns = stall_us * 1000.0;
            phase_ns = phase_us * 1000.0;

            if (backlog_frames > 0) begin
                drain_div = 0;
                for (i = 0; i < backlog_frames; i = i + 1) begin
                    send_frame(seq, f_cyc);
                    seq = seq + 32'd1;
                end
            end else begin
                drain_div = rec_div;
            end

            n_pre_ticks   = 2;
            n_stall_ticks = integer'(stall_us / 100.0) + 2;
            n_post_ticks  = 25;
            total_ticks   = n_pre_ticks + n_stall_ticks + n_post_ticks;

            fork
                begin : prod
                    if (bursty) begin
                        for (i = 0; i < total_ticks; i = i + 1) begin
                            tick_cyc = 0;
                            for (ch = 0; ch < 8; ch = ch + 1) begin
                                send_frame(seq, f_cyc);
                                tick_cyc = tick_cyc + f_cyc;
                                seq = seq + 32'd1;
                            end
                            // Exact 100.000 us = 32,226 s_clk cycles @ 322.266 MHz
                            if (tick_cyc < 32226)
                                repeat (32226 - tick_cyc) @(posedge s_clk);
                        end
                    end else begin
                        for (i = 0; i < total_ticks * 8; i = i + 1) begin
                            send_frame(seq, f_cyc);
                            seq = seq + 32'd1;
                            // Exact 12.500 us = 4,028 s_clk cycles @ 322.266 MHz
                            if (f_cyc < 4028)
                                repeat (4028 - f_cyc) @(posedge s_clk);
                        end
                    end
                end

                begin : stall_ctl
                    if (backlog_frames == 0) begin
                        #(n_pre_ticks * 100000.0 + phase_ns);
                        drain_div = 0;
                    end else begin
                        #(phase_ns);
                        drain_div = 0;
                    end
                    #(stall_ns);
                    drain_div = rec_div;
                end
            join

            // Wait for full drain
            wcnt = 0;
            while (((rx_frames + integer'(stat_drop_frames)) < tx_frames) && (wcnt < 500000)) begin
                @(posedge m_clk);
                wcnt = wcnt + 1;
            end
            repeat (256) @(posedge m_clk);

            drop_i = integer'(stat_drop_frames);
            clean = (tx_frames == (rx_frames + drop_i)) && (truncated_frames == 0) && (payload_errors == 0) && (out_beat_in_frame == 0);
            $display(
                "SWEEP label=%s mode=%s phase_us=%0.1f backlog=%0d stall_us=%0.1f rec_div=%0d tx=%0d rx=%0d drop=%0d peak=%0d trunc=%0d perr=%0d seq_gaps=%0d clean_drain=%0d",
                label,
                (bursty ? "burst10k" : "uniform"),
                phase_us,
                backlog_frames,
                stall_us,
                rec_div,
                tx_frames,
                rx_frames,
                drop_i,
                peak_frames,
                truncated_frames,
                payload_errors,
                out_seq_gaps,
                clean
            );
            if (!clean) begin
                $display("FATAL_UNCLEAN_DRAIN label=%s", label);
                $fatal(1);
            end
        end
    endtask

    real phases[0:7];
    integer pi;

    initial begin
        phases[0] = 0.0;
        phases[1] = 2.0;
        phases[2] = 5.0;
        phases[3] = 25.0;
        phases[4] = 50.0;
        phases[5] = 75.0;
        phases[6] = 95.0;
        phases[7] = 99.0;

        // 1) Worst-phase (p99) lossless boundary & first-drop scan (10 kHz x 8-frame T510 bursts, 2 GB/s drain)
        run_scenario("burst_4350_p99",  1'b1, 99.0, 0, 4350.0, 4);
        run_scenario("burst_4390_p99",  1'b1, 99.0, 0, 4390.0, 4);
        run_scenario("burst_4400_p99",  1'b1, 99.0, 0, 4400.0, 4);
        run_scenario("burst_4410_p99",  1'b1, 99.0, 0, 4410.0, 4);
        run_scenario("burst_4420_p99",  1'b1, 99.0, 0, 4420.0, 4);
        run_scenario("burst_4450_p5",   1'b1,  5.0, 0, 4450.0, 4);
        run_scenario("burst_4450_p99",  1'b1, 99.0, 0, 4450.0, 4);

        // 2) Full 6-phase sweep at exact Epoch 450 worst gap (4483.0 us)
        run_scenario("burst_4483_p0",   1'b1,  0.0, 0, 4483.0, 4);
        run_scenario("burst_4483_p5",   1'b1,  5.0, 0, 4483.0, 4);
        run_scenario("burst_4483_p25",  1'b1, 25.0, 0, 4483.0, 4);
        run_scenario("burst_4483_p50",  1'b1, 50.0, 0, 4483.0, 4);
        run_scenario("burst_4483_p75",  1'b1, 75.0, 0, 4483.0, 4);
        run_scenario("burst_4483_p99",  1'b1, 99.0, 0, 4483.0, 4);

        // 3) Above-boundary drop & full-frame clean-drain verification
        run_scenario("burst_4500_p99",  1'b1, 99.0, 0, 4500.0, 4);
        run_scenario("burst_4600_p99",  1'b1, 99.0, 0, 4600.0, 4);

        // 4) Uniform 12.5 us ingress comparison
        run_scenario("unif_4450",       1'b0,  0.0, 0, 4450.0, 4);
        run_scenario("unif_4483",       1'b0,  0.0, 0, 4483.0, 4);
        run_scenario("unif_4500",       1'b0,  0.0, 0, 4500.0, 4);

        // 5) Non-zero initial backlog (16 frames = 1 sync read() chunk of 128,512 B) under worst phase
        run_scenario("bk16_4150_p99",   1'b1, 99.0, 16, 4150.0, 4);
        run_scenario("bk16_4200_p99",   1'b1, 99.0, 16, 4200.0, 4);
        run_scenario("bk16_4250_p99",   1'b1, 99.0, 16, 4250.0, 4);

        $display("PHASE_SWEEP_ALL_DONE");
        $finish;
    end
endmodule
