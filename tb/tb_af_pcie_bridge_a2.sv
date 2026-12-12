`timescale 1ns / 1ps
module tb_af_pcie_bridge_a2;
    reg s_clk = 0, m_clk = 0;
    always #1.551 s_clk = ~s_clk; // 322.265625 MHz
    always #2.000 m_clk = ~m_clk; // 250 MHz

    reg s_rst = 1, m_rst = 1;
    reg [511:0] s_tdata = '0;
    reg [63:0]  s_tkeep = '0;
    reg         s_tlast = 0, s_tvalid = 0;
    wire        s_tready;

    wire [255:0] br_tdata;
    wire [31:0]  br_tkeep;
    wire         br_tlast, br_tvalid, br_tready;

    wire [255:0] m_tdata;
    wire [31:0]  m_tkeep;
    wire         m_tlast, m_tvalid;
    reg          m_tready = 1;

    wire [63:0] stat_in_frames, stat_out_frames, stat_out_beats;
    wire [31:0] stat_drop_frames;

    // Test URAM-mode bridge (FIFO_DEPTH=512 CDC BRAM + URAM_DEPTH=1024 URAM)
    af_core100g_pcie_bridge #(
        .FIFO_DEPTH(512),
        .URAM_DEPTH(1024),
        .MAX_FRAME_BEATS_256(256)
    ) dut_bridge (
        .s_clk(s_clk), .s_rst(s_rst),
        .cfg_enable(1'b1), .cfg_drop_on_full(1'b1),
        .s_axis_tdata(s_tdata), .s_axis_tkeep(s_tkeep),
        .s_axis_tlast(s_tlast), .s_axis_tvalid(s_tvalid), .s_axis_tready(s_tready),
        .stat_in_frames(stat_in_frames), .stat_drop_frames(stat_drop_frames),
        .m_clk(m_clk), .m_rst(m_rst),
        .m_axis_tdata(br_tdata), .m_axis_tkeep(br_tkeep),
        .m_axis_tlast(br_tlast), .m_axis_tvalid(br_tvalid), .m_axis_tready(br_tready),
        .stat_out_frames(stat_out_frames), .stat_out_beats(stat_out_beats)
    );

    // Chain TLAST coalescer (BATCH_FRAMES=4, IDLE_FLUSH_CYCLES=64 for fast sim)
    af_axis_tlast_coalescer #(
        .BATCH_FRAMES(4),
        .IDLE_FLUSH_CYCLES(64)
    ) dut_coal (
        .clk(m_clk), .rst(m_rst),
        .s_axis_tdata(br_tdata), .s_axis_tkeep(br_tkeep),
        .s_axis_tlast(br_tlast), .s_axis_tvalid(br_tvalid), .s_axis_tready(br_tready),
        .m_axis_tdata(m_tdata), .m_axis_tkeep(m_tkeep),
        .m_axis_tlast(m_tlast), .m_axis_tvalid(m_tvalid), .m_axis_tready(m_tready)
    );

    task automatic send_8032b_frame(input integer fid);
        integer b;
        begin
            for (b = 0; b < 126; b = b + 1) begin
                s_tvalid <= 1'b1;
                s_tlast  <= (b == 125);
                s_tkeep  <= (b == 125) ? 64'h0000_0000_FFFF_FFFF : 64'hFFFF_FFFF_FFFF_FFFF;
                s_tdata[255:0]   <= {224'hCAFE_BABE, fid[15:0], 16'(2*b)};
                s_tdata[511:256] <= {224'hDEAD_BEEF, fid[15:0], 16'(2*b+1)};
                @(posedge s_clk);
                while (!s_tready) @(posedge s_clk);
            end
            s_tvalid <= 1'b0;
            s_tlast  <= 1'b0;
            @(posedge s_clk);
        end
    endtask

    integer out_beat_in_frame = 0;
    integer frames_in_batch   = 0;
    integer total_rx_frames   = 0;
    integer total_rx_batches  = 0;
    integer full_batches      = 0;
    integer flush_batches     = 0;
    integer cur_fid           = -1;
    integer half_frame_errs   = 0;
    integer beat_content_errs = 0;

    always @(posedge m_clk) begin
        if (!m_rst && m_tvalid && m_tready) begin
            if (out_beat_in_frame == 0) begin
                cur_fid = m_tdata[31:16];
            end else if (m_tdata[31:16] != cur_fid[15:0]) begin
                beat_content_errs <= beat_content_errs + 1;
                $display("ERR_SPLICED_FRAME beat=%0d exp_fid=%0d got_fid=%0d", out_beat_in_frame, cur_fid, m_tdata[31:16]);
            end
            if (m_tdata[15:0] != out_beat_in_frame[15:0]) begin
                beat_content_errs <= beat_content_errs + 1;
                $display("ERR_BEAT_IDX fid=%0d exp=%0d got=%0d", cur_fid, out_beat_in_frame, m_tdata[15:0]);
            end

            if (out_beat_in_frame == 250) begin
                if (m_tkeep != 32'hFFFF_FFFF) begin
                    half_frame_errs <= half_frame_errs + 1;
                end
                total_rx_frames <= total_rx_frames + 1;
                out_beat_in_frame <= 0;
                if (m_tlast) begin
                    total_rx_batches <= total_rx_batches + 1;
                    if (frames_in_batch == 3)
                        full_batches <= full_batches + 1;
                    else
                        flush_batches <= flush_batches + 1;
                    frames_in_batch <= 0;
                end else begin
                    frames_in_batch <= frames_in_batch + 1;
                end
            end else begin
                if (m_tlast) begin
                    half_frame_errs <= half_frame_errs + 1;
                    $display("ERR_EARLY_TLAST fid=%0d beat=%0d", cur_fid, out_beat_in_frame);
                end
                out_beat_in_frame <= out_beat_in_frame + 1;
            end
        end
    end

    integer f;
    initial begin
        #100; s_rst = 0; m_rst = 0;
        repeat (40) @(posedge s_clk);

        // Phase 1: 4 back-to-back frames -> must emit 1 full batch (4 frames, 1 TLAST)
        for (f = 0; f < 4; f = f + 1) send_8032b_frame(f);
        repeat (1500) @(posedge m_clk);

        // Phase 2: 2 trailing frames -> must idle-flush after 64 cycles (2 frames, 1 TLAST)
        send_8032b_frame(4);
        send_8032b_frame(5);
        repeat (1200) @(posedge m_clk);

        // Phase 3: Stall m_tready and burst 10 frames to overflow 1024-deep URAM -> whole-frame drops only
        m_tready = 1'b0;
        repeat (10) @(posedge s_clk);
        for (f = 6; f < 16; f = f + 1) send_8032b_frame(f);
        repeat (500) @(posedge m_clk);

        // Phase 4: Release m_tready (with periodic stalls) and send 2 more frames
        m_tready = 1'b1;
        repeat (2500) @(posedge m_clk);
        send_8032b_frame(16);
        send_8032b_frame(17);
        repeat (1500) @(posedge m_clk);

        if (stat_drop_frames == 0 ||
            stat_out_frames + stat_drop_frames != 18 ||
            total_rx_frames != stat_out_frames ||
            stat_out_beats != stat_out_frames * 251 ||
            full_batches < 1 || flush_batches < 1 ||
            half_frame_errs != 0 || beat_content_errs != 0) begin
            $display("A23B_BRIDGE_SIM_FAIL in=%0d drop=%0d out=%0d rx=%0d batches=%0d (full=%0d flush=%0d) half_err=%0d content_err=%0d",
                stat_in_frames, stat_drop_frames, stat_out_frames, total_rx_frames,
                total_rx_batches, full_batches, flush_batches, half_frame_errs, beat_content_errs);
            $fatal(1);
        end
        $display("A23B_BRIDGE_SIM_PASS in=%0d drop=%0d out=%0d rx=%0d batches=%0d (full=%0d flush=%0d) beats=%0d half_err=0 content_err=0",
            stat_in_frames, stat_drop_frames, stat_out_frames, total_rx_frames,
            total_rx_batches, full_batches, flush_batches, stat_out_beats);
        $finish;
    end
endmodule
