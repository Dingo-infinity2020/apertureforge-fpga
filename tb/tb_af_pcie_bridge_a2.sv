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

    wire [255:0] m_tdata;
    wire [31:0]  m_tkeep;
    wire         m_tlast, m_tvalid;
    reg          m_tready = 1;

    wire [63:0] stat_in_frames, stat_out_frames, stat_out_beats;
    wire [31:0] stat_drop_frames;

    af_core100g_pcie_bridge #(
        .FIFO_DEPTH(1024),
        .MAX_FRAME_BEATS_256(256)
    ) dut (
        .s_clk(s_clk), .s_rst(s_rst),
        .cfg_enable(1'b1), .cfg_drop_on_full(1'b1),
        .s_axis_tdata(s_tdata), .s_axis_tkeep(s_tkeep),
        .s_axis_tlast(s_tlast), .s_axis_tvalid(s_tvalid), .s_axis_tready(s_tready),
        .stat_in_frames(stat_in_frames), .stat_drop_frames(stat_drop_frames),
        .m_clk(m_clk), .m_rst(m_rst),
        .m_axis_tdata(m_tdata), .m_axis_tkeep(m_tkeep),
        .m_axis_tlast(m_tlast), .m_axis_tvalid(m_tvalid), .m_axis_tready(m_tready),
        .stat_out_frames(stat_out_frames), .stat_out_beats(stat_out_beats)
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

    integer out_beat = 0;
    integer cur_fid = -1;
    integer half_frame_errs = 0;
    integer beat_content_errs = 0;

    always @(posedge m_clk) begin
        if (!m_rst && m_tvalid && m_tready) begin
            if (out_beat == 0) begin
                cur_fid = m_tdata[31:16];
            end else if (m_tdata[31:16] != cur_fid[15:0]) begin
                beat_content_errs <= beat_content_errs + 1;
                $display("ERR_SPLICED_FRAME beat=%0d exp_fid=%0d got_fid=%0d", out_beat, cur_fid, m_tdata[31:16]);
            end
            if (m_tdata[15:0] != out_beat[15:0]) begin
                beat_content_errs <= beat_content_errs + 1;
                $display("ERR_BEAT_IDX fid=%0d exp=%0d got=%0d", cur_fid, out_beat, m_tdata[15:0]);
            end
            if (m_tlast) begin
                if (out_beat != 250 || m_tkeep != 32'hFFFF_FFFF) begin
                    half_frame_errs <= half_frame_errs + 1;
                    $display("ERR_HALF_FRAME fid=%0d beats=%0d tkeep=0x%h", cur_fid, out_beat + 1, m_tkeep);
                end
                out_beat <= 0;
            end else begin
                out_beat <= out_beat + 1;
            end
        end
    end

    integer f;
    initial begin
        #100; s_rst = 0; m_rst = 0;
        repeat (40) @(posedge s_clk);

        send_8032b_frame(0);
        send_8032b_frame(1);
        repeat (800) @(posedge m_clk);

        m_tready = 1'b0;
        repeat (10) @(posedge s_clk);
        for (f = 2; f < 9; f = f + 1) begin
            send_8032b_frame(f);
        end

        m_tready = 1'b1;
        repeat (2000) @(posedge m_clk);
        for (f = 9; f < 12; f = f + 1) begin
            send_8032b_frame(f);
        end
        repeat (1500) @(posedge m_clk);

        if (stat_drop_frames == 0 || stat_in_frames + stat_drop_frames != 12 ||
            stat_out_frames != stat_in_frames || stat_out_beats != stat_out_frames * 251 ||
            half_frame_errs != 0 || beat_content_errs != 0) begin
            $display("A2_BRIDGE_SIM_FAIL in=%0d drop=%0d out=%0d beats=%0d half_err=%0d content_err=%0d",
                stat_in_frames, stat_drop_frames, stat_out_frames, stat_out_beats, half_frame_errs, beat_content_errs);
            $fatal(1);
        end
        $display("A2_BRIDGE_SIM_PASS in=%0d drop=%0d out=%0d beats=%0d half_err=0 content_err=0",
            stat_in_frames, stat_drop_frames, stat_out_frames, stat_out_beats);
        $finish;
    end
endmodule
