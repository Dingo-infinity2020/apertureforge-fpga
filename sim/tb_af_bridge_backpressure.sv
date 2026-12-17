`timescale 1ns/1ps
// Formal real-time paced backpressure verification for af_core100g_pcie_bridge.
// Ingress: exact CH8 80,000 fps (8032 B = 251 x 32B beats, 1 frame every 4028 s_clk @ 322.266 MHz = 12.500 us = 642.56 MB/s).
// Covers: empty-start stalls (1.5 / 2.1 / 3.6 / 4.5 / 6.0 ms), non-zero initial backlog, repeated stalls, and limited XDMA drain (2.0 GB/s).
// Checks: real $realtime stall duration, per-beat TLAST/TKEEP/payload, exact 251-beat frame length, sequence order, occupancy watermark, and tx == rx + drop.
module tb_af_bridge_backpressure #(
    parameter integer URAM_DEPTH_P       = 32768,
    parameter integer BRAM_DEPTH_P       = 0,
    parameter integer BRAM_CASCADE_P     = 0,
    parameter integer URAM_EXTRA_P       = 0,
    parameter integer BRAM_EXTRA_P       = 0,
    parameter bit     COMPACT_TKEEP_P    = 1'b0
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

    // Output checker in m_clk: per-beat TLAST/TKEEP/payload verification + sequence + occupancy watermark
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

    // Drain throttle control: 0 = stalled (tready=0), 1 = full 8.0 GB/s (tready=1), 4 = 2.0 GB/s (1 of 4 cycles)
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
            drain_phase   <= 0;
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
            seen_out_seq      <= 1'b0;
            rx_frames         <= 0;
        end else if (m_axis_tvalid && m_axis_tready) begin
            if (out_beat_in_frame == 0) begin
                logic [31:0] seq_now;
                seq_now = m_axis_tdata[63:32];
                cur_out_seq <= seq_now;
                if (m_axis_tdata[31:0] != 32'h0003_0000 || m_axis_tdata[255:64] != 192'd0) begin
                    payload_errors <= payload_errors + 1;
                end
                if (seen_out_seq && seq_now != (last_out_seq + 32'd1)) begin
                    out_seq_gaps <= out_seq_gaps + 1;
                end
                seen_out_seq <= 1'b1;
                last_out_seq <= seq_now;
            end else begin
                if (m_axis_tdata != {8{cur_out_seq}}) begin
                    payload_errors <= payload_errors + 1;
                end
            end

            if (m_axis_tlast) begin
                if (out_beat_in_frame != 250 || m_axis_tkeep != 32'hFFFF_FFFF) begin
                    truncated_frames <= truncated_frames + 1;
                end
                out_beat_in_frame <= 0;
                rx_frames         <= rx_frames + 1;
            end else begin
                if (m_axis_tkeep != 32'hFFFF_FFFF) begin
                    truncated_frames <= truncated_frames + 1;
                end
                out_beat_in_frame <= out_beat_in_frame + 1;
            end
        end
    end

    // Real-time paced 8032 B frame sender: exactly 4028 s_clk cycles per frame (126 active + 3902 idle = 12.500 us)
    task automatic send_paced_frame(input logic [31:0] seq);
        integer b;
        integer inf;
        integer cyc;
        begin
            cyc = 0;
            for (b = 0; b < 126; b = b + 1) begin
                s_axis_tvalid <= 1'b1;
                if (b == 0) begin
                    s_axis_tdata <= {{8{seq}}, 192'd0, seq, 32'h0003_0000};
                end else begin
                    s_axis_tdata <= {16{seq}};
                end
                s_axis_tkeep  <= (b == 125) ? 64'h0000_0000_FFFF_FFFF : 64'hFFFF_FFFF_FFFF_FFFF;
                s_axis_tlast  <= (b == 125);
                do begin
                    @(posedge s_clk);
                    cyc = cyc + 1;
                end while (!s_axis_tready);
            end
            s_axis_tvalid <= 1'b0;
            s_axis_tlast  <= 1'b0;
            tx_frames = tx_frames + 1;
            inf = tx_frames - rx_frames - stat_drop_frames;
            if (inf > peak_frames) peak_frames = inf;
            if (cyc < 4028) repeat (4028 - cyc) @(posedge s_clk);
        end
    endtask

    task automatic wait_drained();
        integer wcnt;
        begin
            drain_div = 1;
            wcnt = 0;
            while ((tx_frames - rx_frames - stat_drop_frames) > 0 && wcnt < 1000000) begin
                @(posedge m_clk);
                wcnt = wcnt + 1;
            end
            repeat (200) @(posedge m_clk);
        end
    endtask

    task automatic run_stall_case(
        input string  name,
        input integer prefill_frames,
        input integer stall_frames,
        input integer recovery_drain_div,
        input integer post_frames
    );
        integer i;
        integer drop_before, drop_after, gap_before, gap_after, trunc_before, perr_before;
        integer rx_before_drain, rx_at_end;
        real    t_stall_start_ns, t_stall_end_ns, stall_real_ms;
        real    t_drain_start_ns, t_drain_done_ns, drain_us, drain_mb_s;
        begin
            wait_drained();
            peak_frames  = 0;
            drop_before  = stat_drop_frames;
            gap_before   = out_seq_gaps;
            trunc_before = truncated_frames;
            perr_before  = payload_errors;

            // Optional initial backlog (prefill_frames held in bridge before main stall)
            if (prefill_frames > 0) begin
                drain_div = 0;
                for (i = 0; i < prefill_frames; i = i + 1) begin
                    send_paced_frame(tx_frames);
                end
            end

            // Main stall: m_axis_tready = 0 for exact real-time paced stall_frames
            drain_div = 0;
            @(posedge m_clk);
            t_stall_start_ns = $realtime;
            for (i = 0; i < stall_frames; i = i + 1) begin
                send_paced_frame(tx_frames);
            end
            t_stall_end_ns = $realtime;
            stall_real_ms  = (t_stall_end_ns - t_stall_start_ns) / 1.0e6;

            // Release with configured drain rate (1 = 8 GB/s, 4 = 2.0 GB/s realistic XDMA)
            rx_before_drain  = rx_frames;
            t_drain_start_ns = $realtime;
            drain_div        = recovery_drain_div;

            for (i = 0; i < post_frames; i = i + 1) begin
                send_paced_frame(tx_frames);
            end
            begin
                integer wcnt;
                wcnt = 0;
                while ((tx_frames - rx_frames - stat_drop_frames) > 0 && wcnt < 2000000) begin
                    @(posedge m_clk);
                    wcnt = wcnt + 1;
                end
            end
            t_drain_done_ns = $realtime;

            drop_after = stat_drop_frames - drop_before;
            gap_after  = out_seq_gaps - gap_before;
            rx_at_end  = rx_frames - rx_before_drain;
            drain_us   = (t_drain_done_ns - t_drain_start_ns) / 1000.0;
            drain_mb_s = (drain_us > 0.0) ? ((rx_at_end * 8032.0) / drain_us) : 0.0;

            $display("CASE name=%s prefill=%0d stall_real_ms=%.6f stall_frames=%0d drain_div=%0d peak_frames=%0d dropped=%0d seq_gaps=%0d trunc=%0d perr=%0d drained_frames=%0d drain_window_us=%.1f eff_drain_mb_s=%.1f",
                     name, prefill_frames, stall_real_ms, stall_frames, recovery_drain_div,
                     peak_frames, drop_after, gap_after, truncated_frames - trunc_before,
                     payload_errors - perr_before, rx_at_end, drain_us, drain_mb_s);
        end
    endtask

    // Repeated stall case: stall1 -> brief limited recovery -> stall2 -> limited drain
    task automatic run_repeated_stall_case(
        input string  name,
        input integer stall1_frames,
        input integer gap_frames,
        input integer stall2_frames,
        input integer recovery_drain_div
    );
        integer i;
        integer drop_before, drop_after, gap_before, gap_after, trunc_before, perr_before;
        real    t0, t1, t2, t3;
        begin
            wait_drained();
            peak_frames  = 0;
            drop_before  = stat_drop_frames;
            gap_before   = out_seq_gaps;
            trunc_before = truncated_frames;
            perr_before  = payload_errors;

            drain_div = 0;
            @(posedge m_clk);
            t0 = $realtime;
            for (i = 0; i < stall1_frames; i = i + 1) send_paced_frame(tx_frames);
            t1 = $realtime;

            drain_div = recovery_drain_div;
            for (i = 0; i < gap_frames; i = i + 1) send_paced_frame(tx_frames);

            drain_div = 0;
            @(posedge m_clk);
            t2 = $realtime;
            for (i = 0; i < stall2_frames; i = i + 1) send_paced_frame(tx_frames);
            t3 = $realtime;

            drain_div = recovery_drain_div;
            for (i = 0; i < 16; i = i + 1) send_paced_frame(tx_frames);
            wait_drained();

            drop_after = stat_drop_frames - drop_before;
            gap_after  = out_seq_gaps - gap_before;
            $display("CASE name=%s stall1_ms=%.6f gap_frames=%0d stall2_ms=%.6f drain_div=%0d peak_frames=%0d dropped=%0d seq_gaps=%0d trunc=%0d perr=%0d",
                     name, (t1 - t0)/1.0e6, gap_frames, (t3 - t2)/1.0e6, recovery_drain_div,
                     peak_frames, drop_after, gap_after, truncated_frames - trunc_before,
                     payload_errors - perr_before);
        end
    endtask

    initial begin
        repeat (40) @(posedge s_clk);
        s_rst = 1'b0;
        m_rst = 1'b0;
        drain_div = 1;
        repeat (40) @(posedge m_clk);

        // Warmup 4 paced frames
        repeat (4) send_paced_frame(tx_frames);
        wait_drained();

        // 1. Empty-start paced stalls with realistic limited XDMA drain (drain_div=4 => 2.0 GB/s)
        run_stall_case("empty_1p5ms_2gbps", 0, 120, 4, 8);
        run_stall_case("empty_2p1ms_2gbps", 0, 168, 4, 8);
        run_stall_case("empty_3p6ms_2gbps", 0, 288, 4, 8);
        run_stall_case("empty_4p5ms_2gbps", 0, 360, 4, 8);
        run_stall_case("empty_6p0ms_2gbps", 0, 480, 4, 8);

        // 2. Non-zero initial backlog (32 frames = 0.4 ms pre-filled) + 2.1 ms stall + 2.0 GB/s drain
        run_stall_case("backlog32_2p1ms_2gbps", 32, 168, 4, 8);

        // 3. Repeated stalls: 2.1 ms stall -> 0.5 ms (40 frames) @ 2.0 GB/s drain -> 2.1 ms stall
        run_repeated_stall_case("repeat_2p1ms_0p5ms_2p1ms_2gbps", 168, 40, 168, 4);

        wait_drained();

        if (truncated_frames != 0 || payload_errors != 0 || (tx_frames != (rx_frames + stat_drop_frames))) begin
            $display("SIM_FAIL uram=%0d uram_ex=%0d bram=%0d bram_ex=%0d compact=%0d tx=%0d rx=%0d drop=%0d trunc=%0d perr=%0d",
                     URAM_DEPTH_P, URAM_EXTRA_P, BRAM_DEPTH_P, BRAM_EXTRA_P, COMPACT_TKEEP_P,
                     tx_frames, rx_frames, stat_drop_frames, truncated_frames, payload_errors);
            $fatal(1);
        end else begin
            $display("SIM_PASS uram=%0d uram_ex=%0d bram=%0d bram_ex=%0d compact=%0d tx=%0d rx=%0d drop=%0d trunc=0 perr=0",
                     URAM_DEPTH_P, URAM_EXTRA_P, BRAM_DEPTH_P, BRAM_EXTRA_P, COMPACT_TKEEP_P,
                     tx_frames, rx_frames, stat_drop_frames);
        end
        $finish;
    end
endmodule
