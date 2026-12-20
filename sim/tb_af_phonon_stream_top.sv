`timescale 1ns / 1ps
`default_nettype none

// End-to-end 256-bit AXI-Stream testbench for af_phonon_stream_top
// Feeds real 256-bit control frames (0xC001/C002/C003), malformed packet counterexample,
// and FAST_IQ int32 data packets (flags=0x0004) across 2 readout lines (256 channels @ 1 MS/s).
module tb_af_phonon_stream_top;

    reg          clk = 1'b0;
    reg          rst = 1'b1;
    reg          flush_en = 1'b0;
    wire         core_ready;

    always #2.0 clk = ~clk; // 250 MHz

    reg  [255:0] s_axis_tdata  = 256'd0;
    reg          s_axis_tvalid = 1'b0;
    wire         s_axis_tready;
    reg          s_axis_tlast  = 1'b0;

    wire [255:0] m_axis_ev_tdata;
    wire [31:0]  m_axis_ev_tkeep;
    wire         m_axis_ev_tvalid;
    reg          m_axis_ev_tready = 1'b1;
    wire         m_axis_ev_tlast;

    wire [31:0]  cnt_in_pkts, cnt_in_samples, cnt_cfg_writes, cnt_bad_pkts;
    wire [31:0]  cnt_sat_samples, cnt_triggers, cnt_ev_single, cnt_ev_burst;
    wire [31:0]  cnt_ev_glitch, cnt_bursts, cnt_dropped;

    af_phonon_stream_top #(
        .N_CHANS     (256),
        .N_TAPS      (16),
        .FIR_SHIFT   (14),
        .MAX_CLUSTER (64)
    ) dut (
        .clk              (clk),
        .rst              (rst),
        .flush_en         (flush_en),
        .core_ready       (core_ready),
        .s_axis_tdata     (s_axis_tdata),
        .s_axis_tvalid    (s_axis_tvalid),
        .s_axis_tready    (s_axis_tready),
        .s_axis_tlast     (s_axis_tlast),
        .m_axis_ev_tdata  (m_axis_ev_tdata),
        .m_axis_ev_tkeep  (m_axis_ev_tkeep),
        .m_axis_ev_tvalid (m_axis_ev_tvalid),
        .m_axis_ev_tready (m_axis_ev_tready),
        .m_axis_ev_tlast  (m_axis_ev_tlast),
        .cnt_in_pkts      (cnt_in_pkts),
        .cnt_in_samples   (cnt_in_samples),
        .cnt_cfg_writes   (cnt_cfg_writes),
        .cnt_bad_pkts     (cnt_bad_pkts),
        .cnt_sat_samples  (cnt_sat_samples),
        .cnt_triggers     (cnt_triggers),
        .cnt_ev_single    (cnt_ev_single),
        .cnt_ev_burst     (cnt_ev_burst),
        .cnt_ev_glitch    (cnt_ev_glitch),
        .cnt_bursts       (cnt_bursts),
        .cnt_dropped      (cnt_dropped)
    );

    integer fd_in, fd_out;
    integer rc, ev_rx_cnt = 0;
    integer cyc = 0;
    reg [255:0] beat_data;
    integer     beat_last;

    always @(posedge clk) begin
        cyc <= cyc + 1;
        m_axis_ev_tready <= (cyc % 4 != 0);
        if (!rst && m_axis_ev_tvalid && m_axis_ev_tready) begin
            $fwrite(fd_out, "%064x\n", m_axis_ev_tdata);
            ev_rx_cnt = ev_rx_cnt + 1;
        end
    end

    initial begin
        fd_in  = $fopen("axis_beats.hex", "r");
        fd_out = $fopen("hw_events.hex", "w");
        if (fd_in == 0 || fd_out == 0) begin
            $display("ERROR: failed to open axis_beats.hex or hw_events.hex");
            $fatal(1);
        end

        repeat (5) @(posedge clk);
        rst <= 1'b0;
        wait (core_ready == 1'b1);
        @(posedge clk);

        while (!$feof(fd_in)) begin
            rc = $fscanf(fd_in, "%h %d\n", beat_data, beat_last);
            if (rc == 2) begin
                s_axis_tdata  <= beat_data;
                s_axis_tlast  <= beat_last[0];
                s_axis_tvalid <= 1'b1;
                @(posedge clk);
                while (!s_axis_tready) begin
                    @(posedge clk);
                end
            end
        end
        s_axis_tvalid <= 1'b0;
        s_axis_tlast  <= 1'b0;
        $fclose(fd_in);

        @(posedge clk);
        @(posedge clk);
        wait (s_axis_tready == 1'b1);
        repeat (64) @(posedge clk);
        flush_en <= 1'b1;
        repeat (256) @(posedge clk);
        flush_en <= 1'b0;
        repeat (32) @(posedge clk);

        $display("STREAM_TB_SUMMARY pkts=%0d samples=%0d cfg=%0d bad=%0d trig=%0d single=%0d burst=%0d glitch=%0d bursts=%0d dropped=%0d rx_ev=%0d",
                 cnt_in_pkts, cnt_in_samples, cnt_cfg_writes, cnt_bad_pkts,
                 cnt_triggers, cnt_ev_single, cnt_ev_burst, cnt_ev_glitch,
                 cnt_bursts, cnt_dropped, ev_rx_cnt);
        $fclose(fd_out);
        $finish;
    end

endmodule
`default_nettype wire
