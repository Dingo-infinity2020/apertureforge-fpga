`timescale 1ns / 1ps
module tb_t510_r4_mux8;
    reg rf_clk = 0, tx_clk = 0;
    always #1.302 rf_clk = ~rf_clk; // 384 MHz
    always #1.551 tx_clk = ~tx_clk; // 322.265625 MHz

    reg dsp_rst_rf = 1, tx_rst = 1;
    reg [7:0] ch_mask = 8'hFF;

    // Exact model of t510_board_r4_top per-channel BUFGCE soft-start + 2-stage reset relay
    wire [7:0] ch_rf_clk;
    wire [7:0] ch_rf_rst;
    wire [7:0] ch_rst_req;
    genvar gc;
    generate
        for (gc = 0; gc < 8; gc = gc + 1) begin : g_clk
            reg       ch_ce_q    = 1'b0;
            reg       ch_ce_sync = 1'b0;
            reg [3:0] ch_rst_cnt = 4'd0;
            reg [2:0] ch_off_cnt = 3'd0;
            reg       ch_run_q   = 1'b0;
            reg       rst_s1     = 1'b1;
            reg       rst_ch     = 1'b1;

            always @(posedge rf_clk) begin
                if (dsp_rst_rf) begin
                    ch_ce_q    <= 1'b0;
                    ch_rst_cnt <= 4'd0;
                    ch_off_cnt <= 3'd0;
                    ch_run_q   <= 1'b0;
                end else if (ch_mask[gc]) begin
                    ch_ce_q    <= 1'b1;
                    ch_off_cnt <= 3'd0;
                    if (ch_rst_cnt != 4'hF) begin
                        ch_rst_cnt <= ch_rst_cnt + 4'd1;
                        ch_run_q   <= 1'b0;
                    end else begin
                        ch_run_q   <= 1'b1;
                    end
                end else begin
                    ch_rst_cnt <= 4'd0;
                    ch_run_q   <= 1'b0;
                    if (ch_ce_q) begin
                        if (ch_off_cnt != 3'h7) ch_off_cnt <= ch_off_cnt + 3'd1;
                        else                       ch_ce_q    <= 1'b0;
                    end
                end
                rst_s1 <= dsp_rst_rf || (!ch_run_q);
            end
            always @(negedge rf_clk) ch_ce_sync <= ch_ce_q;
            assign ch_rf_clk[gc] = rf_clk & ch_ce_sync;
            always @(posedge ch_rf_clk[gc]) rst_ch <= rst_s1;
            assign ch_rf_rst[gc]  = rst_ch;
            assign ch_rst_req[gc] = rst_s1;
        end
    endgenerate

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
        .ch_rf_clk(ch_rf_clk), .ch_rf_rst(ch_rf_rst), .ch_rst_req(ch_rst_req), .rf_rst(dsp_rst_rf),
        .s_tod_tvalid(s_vld), .s_tod_tlast(s_last), .s_tod_tdata(s_data),
        .tx_clk(tx_clk), .tx_rst(tx_rst),
        .enable(1'b1), .ch_enable_mask(ch_mask), .cfg_epoch(16'd4),
        .ext_pps_en(1'b0), .ext_pps_in(1'b0), .ext_clk_locked(1'b1),
        .m_axis_tdata(m_tdata), .m_axis_tkeep(m_tkeep), .m_axis_tlast(m_tlast),
        .m_axis_tvalid(m_tvalid), .m_payload_bytes(m_pbytes), .m_axis_tready(m_tready),
        .stat_tx_packets(stat_pkts), .stat_fifo_drops(stat_drops), .stat_pps_sec(stat_pps)
    );

    task automatic send_epoch(input integer frm_tag, input [7:0] active_mask);
        integer b, c;
        begin
            for (b = 0; b < 125; b = b + 1) begin
                @(posedge rf_clk);
                s_vld  <= active_mask;
                s_last <= (b == 124) ? active_mask : 8'h00;
                for (c = 0; c < 8; c = c + 1) begin
                    // Upper 8 bits = (frm_tag[3:0] << 4) | c[3:0], lower 8 bits = beat index b (0..124)
                    s_data[c*512 +: 512] <= {32{frm_tag[3:0], c[3:0], b[7:0]}};
                end
            end
            @(posedge rf_clk);
            s_vld  <= 8'h00;
            s_last <= 8'h00;
        end
    endtask

    integer frm, r;
    integer beat_cnt = 0, pkt_cnt = 0, bubbles = 0, errors = 0, align_checks = 0;
    reg in_frame = 0;
    reg [15:0] cur_rfch = 0;
    reg [3:0]  cur_tag = 0;
    reg seen_ch0_sidx5 = 0;
    reg check_align = 0;

    initial begin
        #50; tx_rst = 0; dsp_rst_rf = 0;
        repeat (40) @(posedge rf_clk);
        check_align = 1'b1;

        // Phase 1: 2 normal epochs (sidx 0, 1 -> 16 packets, 0 drops)
        for (frm = 0; frm < 2; frm = frm + 1) begin
            send_epoch(frm + 1, 8'hFF);
            repeat (1600) @(posedge rf_clk);
        end

        // Phase 2: Backpressure m_tready=0 and send 3 epochs (sidx 2, 3 stored; sidx 4 DROPPED!)
        m_tready = 1'b0;
        repeat (20) @(posedge rf_clk);
        send_epoch(3, 8'hFF);
        repeat (50) @(posedge rf_clk);
        send_epoch(4, 8'hFF);
        repeat (50) @(posedge rf_clk);
        send_epoch(5, 8'hFF); // dropped on all 8 channels (stat_drops += 8), ch_frame_idx advances to 5
        repeat (50) @(posedge rf_clk);

        m_tready = 1'b1;
        repeat (4000) @(posedge rf_clk);
        send_epoch(6, 8'hFF);
        repeat (3000) @(posedge tx_clk);

        if (stat_pkts != 40 || stat_drops != 8 || !seen_ch0_sidx5 || bubbles != 0 || errors != 0) begin
            $display("R4_MUX8_PHASE12_FAIL pkts=%0d(exp40) drops=%0d(exp8) seen_sidx5=%0d bubbles=%0d errors=%0d",
                stat_pkts, stat_drops, seen_ch0_sidx5, bubbles, errors);
            $fatal(1);
        end

        // Phase 3: 3 repeated BUFGCE-gated dsp_rst_rf pulses (regression for +96 / +12-beat shift bug)
        for (r = 0; r < 3; r = r + 1) begin
            dsp_rst_rf = 1'b1;
            repeat (30) @(posedge rf_clk);
            dsp_rst_rf = 1'b0;
            // Wait idle after reset release: MUST emit 0 phantom packets!
            repeat (400) @(posedge rf_clk);
            if (stat_pkts != 0) begin
                $display("ERROR_PHANTOM_PKTS_AFTER_RST round=%0d stat_pkts=%0d", r, stat_pkts);
                errors = errors + 1;
            end
            send_epoch(7 + r, 8'hFF);
            repeat (2000) @(posedge rf_clk);
            send_epoch(10 + r, 8'hFF);
            repeat (2000) @(posedge rf_clk);
            if (stat_pkts != 16) begin
                $display("ERROR_BAD_PKTS_AFTER_RST round=%0d stat_pkts=%0d(exp16)", r, stat_pkts);
                errors = errors + 1;
            end
        end

        // Phase 4: Per-channel ch_mask disable/re-enable (ch1 off -> on without global dsp_rst_rf)
        ch_mask = 8'hFD; // disable ch1
        repeat (40) @(posedge rf_clk);
        send_epoch(13, 8'hFD);
        repeat (2000) @(posedge rf_clk);
        ch_mask = 8'hFF; // re-enable ch1
        repeat (40) @(posedge rf_clk);
        send_epoch(14, 8'hFF);
        repeat (2000) @(posedge rf_clk);

        if (bubbles != 0 || errors != 0 || align_checks < 80) begin
            $display("R4_MUX8_SIM_FAIL pkts=%0d drops=%0d bubbles=%0d errors=%0d align_checks=%0d",
                stat_pkts, stat_drops, bubbles, errors, align_checks);
            $fatal(1);
        end
        $display("R4_MUX8_SIM_PASS pkts=%0d drops=%0d seen_ch0_sidx5=%0d bubbles=%0d align_checks=%0d",
            stat_pkts, stat_drops, seen_ch0_sidx5, bubbles, align_checks);
        $finish;
    end

    always @(posedge tx_clk) begin
        if (!tx_rst && !dsp_rst_rf) begin
            if (m_tvalid && m_tready) begin
                if (!in_frame) begin
                    cur_rfch <= m_tdata[223:208];
                    cur_tag  <= m_tdata[271:268];
                    if (m_tdata[223:208] == 16'd0) begin
                        $display("CH0_PKT seq=%0d sidx=%0d choff=%0d beat0=0x%04x",
                            m_tdata[63:32], m_tdata[127:64], m_tdata[159:144], m_tdata[271:256]);
                        if (m_tdata[127:64] == 64'd5) seen_ch0_sidx5 <= 1'b1;
                        if (m_tdata[127:64] == 64'd4) begin
                            $display("ERROR_DROPPED_SIDX4_APPEARED");
                            errors <= errors + 1;
                        end
                    end
                    if (check_align) begin
                        // Beat 0 upper 256b MUST carry beat index 0x00 and matching channel nibble
                        if (m_tdata[263:256] !== 8'd0 || m_tdata[267:264] !== m_tdata[211:208]) begin
                            $display("ERROR_BEAT0_SHIFT ch=%0d got=0x%04x (exp beat=0x00)",
                                m_tdata[223:208], m_tdata[271:256]);
                            errors <= errors + 1;
                        end
                    end
                end else if (check_align) begin
                    // beat_cnt 1..124: lo 256b = beat_cnt-1, hi 256b = beat_cnt
                    // beat_cnt 125:    lo 256b = 124
                    if (m_tdata[7:0] !== (beat_cnt - 1)) begin
                        $display("ERROR_BEAT_SHIFT ch=%0d beat=%0d lo_beat=%0d(exp %0d)",
                            cur_rfch, beat_cnt, m_tdata[7:0], beat_cnt - 1);
                        errors <= errors + 1;
                    end
                    if (beat_cnt < 125 && m_tdata[263:256] !== beat_cnt[7:0]) begin
                        $display("ERROR_BEAT_SHIFT_HI ch=%0d beat=%0d hi_beat=%0d(exp %0d)",
                            cur_rfch, beat_cnt, m_tdata[263:256], beat_cnt);
                        errors <= errors + 1;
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
                    align_checks <= align_checks + 1;
                end
            end else if (!m_tvalid && in_frame) begin
                bubbles <= bubbles + 1;
                $display("ERROR_MID_PACKET_BUBBLE at pkt=%0d beat=%0d", pkt_cnt, beat_cnt);
            end
        end else begin
            in_frame <= 1'b0;
            beat_cnt <= 0;
        end
    end
endmodule
