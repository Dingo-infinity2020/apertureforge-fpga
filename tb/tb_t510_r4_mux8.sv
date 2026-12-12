`timescale 1ns / 1ps
module tb_t510_r4_mux8;
    reg rf_clk = 0, tx_clk = 0;
    always #1.302 rf_clk = ~rf_clk; // 384 MHz
    always #1.551 tx_clk = ~tx_clk; // 322.265625 MHz

    reg rf_rst = 1, tx_rst = 1;
    reg [7:0] ch_rst = 8'hFF;
    reg [7:0] s_vld = 8'h00, s_last = 8'h00;
    reg [8*512-1:0] s_data = '0;
    reg m_tready = 1'b1;

    wire [511:0] m_tdata;
    wire [63:0]  m_tkeep;
    wire         m_tlast, m_tvalid;
    wire [15:0]  m_pbytes;
    wire [63:0]  stat_pkts;
    wire [31:0]  stat_drops, stat_pps;

    t510_r4_icd_mux8 dut (
        .ch_rf_clk({8{rf_clk}}), .ch_rf_rst(ch_rst), .rf_rst(rf_rst),
        .s_tod_tvalid(s_vld), .s_tod_tlast(s_last), .s_tod_tdata(s_data),
        .tx_clk(tx_clk), .tx_rst(tx_rst),
        .enable(1'b1), .ch_enable_mask(8'hFF), .cfg_epoch(16'd4),
        .ext_pps_en(1'b0), .ext_pps_in(1'b0), .ext_clk_locked(1'b1),
        .m_axis_tdata(m_tdata), .m_axis_tkeep(m_tkeep), .m_axis_tlast(m_tlast),
        .m_axis_tvalid(m_tvalid), .m_payload_bytes(m_pbytes), .m_axis_tready(m_tready),
        .stat_tx_packets(stat_pkts), .stat_fifo_drops(stat_drops), .stat_pps_sec(stat_pps)
    );

    task automatic send_epoch(input integer frm_tag);
        integer b, c;
        begin
            for (b = 0; b < 125; b = b + 1) begin
                @(posedge rf_clk);
                s_vld  <= 8'hFF;
                s_last <= (b == 124) ? 8'hFF : 8'h00;
                for (c = 0; c < 8; c = c + 1) begin
                    s_data[c*512 +: 512] <= {16{(c[15:0] << 8) | b[15:0]}};
                end
            end
            @(posedge rf_clk);
            s_vld  <= 8'h00;
            s_last <= 8'h00;
        end
    endtask

    integer frm;
    integer beat_cnt = 0, pkt_cnt = 0, bubbles = 0, errors = 0;
    reg in_frame = 0;
    reg seen_ch0_sidx5 = 0;

    initial begin
        #50; rf_rst = 0; ch_rst = 8'h00; tx_rst = 0;
        #50;
        // Phase 1: 2 normal epochs (sidx 0, 1 -> 16 packets, 0 drops)
        for (frm = 0; frm < 2; frm = frm + 1) begin
            send_epoch(frm);
            repeat (1600) @(posedge rf_clk);
        end

        // Phase 2: Backpressure m_tready=0 and send 3 epochs (sidx 2, 3 stored; sidx 4 DROPPED!)
        m_tready = 1'b0;
        repeat (20) @(posedge rf_clk);
        send_epoch(2);
        repeat (50) @(posedge rf_clk);
        send_epoch(3);
        repeat (50) @(posedge rf_clk);
        send_epoch(4); // must be dropped on all 8 channels (stat_drops += 8), yet ch_frame_idx advances to 5!
        repeat (50) @(posedge rf_clk);

        // Release backpressure, drain sidx 2 & 3, then send sidx 5 and verify sidx==5 (skipping dropped 4!)
        m_tready = 1'b1;
        repeat (4000) @(posedge rf_clk);
        send_epoch(5);
        repeat (3000) @(posedge tx_clk);

        if (stat_pkts != 40 || stat_drops != 8 || !seen_ch0_sidx5 || bubbles != 0 || errors != 0) begin
            $display("R4_MUX8_SIM_FAIL pkts=%0d(exp40) drops=%0d(exp8) seen_sidx5=%0d bubbles=%0d errors=%0d",
                stat_pkts, stat_drops, seen_ch0_sidx5, bubbles, errors);
            $fatal(1);
        end
        $display("R4_MUX8_SIM_PASS pkts=%0d drops=%0d seen_ch0_sidx5=%0d bubbles=%0d",
            stat_pkts, stat_drops, seen_ch0_sidx5, bubbles);
        $finish;
    end

    always @(posedge tx_clk) begin
        if (!tx_rst) begin
            if (m_tvalid && m_tready) begin
                if (!in_frame) begin
                    if (m_tdata[223:208] == 16'd0) begin
                        $display("CH0_PKT seq=%0d sidx=%0d choff=%0d",
                            m_tdata[63:32], m_tdata[127:64], m_tdata[159:144]);
                        if (m_tdata[127:64] == 64'd5) seen_ch0_sidx5 <= 1'b1;
                        if (m_tdata[127:64] == 64'd4) begin
                            $display("ERROR_DROPPED_SIDX4_APPEARED");
                            errors <= errors + 1;
                        end
                    end
                end
                in_frame <= ~m_tlast;
                beat_cnt <= m_tlast ? 0 : (beat_cnt + 1);
                if (m_tlast) begin
                    if (beat_cnt != 125 || m_tkeep != 64'h0000_0000_FFFF_FFFF) begin
                        $display("ERROR_BAD_PKT beats=%0d tkeep=0x%h", beat_cnt+1, m_tkeep);
                        errors <= errors + 1;
                    end
                    pkt_cnt <= pkt_cnt + 1;
                end
            end else if (!m_tvalid && in_frame) begin
                bubbles <= bubbles + 1;
                $display("ERROR_MID_PACKET_BUBBLE at pkt=%0d beat=%0d", pkt_cnt, beat_cnt);
            end
        end
    end
endmodule
