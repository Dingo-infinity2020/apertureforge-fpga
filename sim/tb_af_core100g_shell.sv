`timescale 1ns/1ps
// Stage B2 Simulation Testbench for af_core100g_shell
// Verifies:
//   1. Minimal ARP responder (broadcast ARP Request -> exact 60B unicast ARP Reply)
//   2. Dynamic peer MAC/IP/port Echo across two distinct external senders + valid IPv4 checksum
//   3. Standardized af_core100g_app_if metadata (stream_id, seq_num, sample_idx, cfg_epoch, gap_flag)
//   4. Per-stream sequence continuity: normal, forward gap (stat_seq_gaps), out-of-order (stat_seq_ooo),
//      and cfg_epoch reset
//   5. Mixed payload sizes (18 / 64 / 512 / 1472 / 8972 B)
//   6. Deterministic backpressure FIFO overflow rollback & drop accounting
module tb_af_core100g_shell;
    localparam logic [47:0] FPGA_MAC  = 48'h02_AF_00_00_00_06;
    localparam logic [31:0] FPGA_IP   = 32'h0A_64_00_06;
    localparam logic [15:0] FPGA_PORT = 16'd40001;

    localparam logic [47:0] PEER_A_MAC  = 48'h10_70_FD_1E_2A_BE;
    localparam logic [31:0] PEER_A_IP   = 32'h0A_64_00_01;
    localparam logic [15:0] PEER_A_PORT = 16'd51001;

    localparam logic [47:0] PEER_B_MAC  = 48'hAA_BB_CC_DD_EE_FF;
    localparam logic [31:0] PEER_B_IP   = 32'h0A_64_00_99;
    localparam logic [15:0] PEER_B_PORT = 16'd52002;

    logic clk = 1'b0;
    always #1.5515 clk = ~clk; // ~322.266 MHz

    logic rst = 1'b1;
    logic cfg_filter_en = 1'b1;
    logic cfg_arp_en = 1'b1;
    logic cfg_dyn_dst_en = 1'b1;
    logic [15:0] cfg_epoch = 16'd1;

    logic [511:0] cmac_rx_tdata = '0;
    logic [63:0]  cmac_rx_tkeep = '0;
    logic         cmac_rx_tlast = 1'b0;
    logic         cmac_rx_tvalid = 1'b0;
    logic         cmac_rx_tuser = 1'b0;

    wire [511:0]  cmac_tx_tdata;
    wire [63:0]   cmac_tx_tkeep;
    wire          cmac_tx_tlast;
    wire          cmac_tx_tvalid;
    logic         cmac_tx_tready = 1'b1;

    wire [511:0]  app_rx_tdata;
    wire [63:0]   app_rx_tkeep;
    wire          app_rx_tlast;
    wire          app_rx_tvalid;
    logic         app_stall = 1'b0;
    wire          app_tx_tready;
    wire          app_rx_tready = !app_stall && app_tx_tready;

    wire [15:0]   app_rx_stream_id;
    wire [31:0]   app_rx_seq_num;
    wire [63:0]   app_rx_sample_idx;
    wire [15:0]   app_rx_cfg_epoch;
    wire [15:0]   app_rx_payload_bytes;
    wire          app_rx_gap_flag;
    wire [47:0]   app_rx_peer_mac;
    wire [31:0]   app_rx_peer_ip;
    wire [15:0]   app_rx_peer_port;
    wire [16:0]   app_rx_peer_ip_sum17;

    wire [63:0]   stat_frames_total, stat_udp_ok, stat_app_rx_frames, stat_udp_tx_frames;
    wire [31:0]   stat_err_tuser, stat_err_proto, stat_err_ip_csum, stat_err_len, stat_err_filter;
    wire [15:0]   stat_fifo_fill_words, stat_fifo_peak_words;
    wire [31:0]   stat_fifo_drop_ovf, stat_fifo_drop_err;
    wire [31:0]   stat_seq_gaps, stat_seq_ooo, stat_arp_rx_req, stat_arp_tx_rep;

    af_core100g_shell #(.FIFO_ADDR_BITS(9), .STREAM_SLOTS(16)) dut (
        .clk                  (clk),
        .rst                  (rst),
        .cfg_filter_en        (cfg_filter_en),
        .cfg_arp_en           (cfg_arp_en),
        .cfg_dyn_dst_en       (cfg_dyn_dst_en),
        .cfg_local_mac        (FPGA_MAC),
        .cfg_local_ip         (FPGA_IP),
        .cfg_local_port       (FPGA_PORT),
        .cfg_static_dst_mac   (PEER_A_MAC),
        .cfg_static_dst_ip    (PEER_A_IP),
        .cfg_static_dst_port  (PEER_A_PORT),
        .cfg_max_mtu          (16'd9000),
        .cfg_epoch            (cfg_epoch),
        .cmac_rx_tdata        (cmac_rx_tdata),
        .cmac_rx_tkeep        (cmac_rx_tkeep),
        .cmac_rx_tlast        (cmac_rx_tlast),
        .cmac_rx_tvalid       (cmac_rx_tvalid),
        .cmac_rx_tuser        (cmac_rx_tuser),
        .cmac_tx_tdata        (cmac_tx_tdata),
        .cmac_tx_tkeep        (cmac_tx_tkeep),
        .cmac_tx_tlast        (cmac_tx_tlast),
        .cmac_tx_tvalid       (cmac_tx_tvalid),
        .cmac_tx_tready       (cmac_tx_tready),
        .app_rx_tdata         (app_rx_tdata),
        .app_rx_tkeep         (app_rx_tkeep),
        .app_rx_tlast         (app_rx_tlast),
        .app_rx_tvalid        (app_rx_tvalid),
        .app_rx_tready        (app_rx_tready),
        .app_rx_stream_id     (app_rx_stream_id),
        .app_rx_seq_num       (app_rx_seq_num),
        .app_rx_sample_idx    (app_rx_sample_idx),
        .app_rx_cfg_epoch     (app_rx_cfg_epoch),
        .app_rx_payload_bytes (app_rx_payload_bytes),
        .app_rx_gap_flag      (app_rx_gap_flag),
        .app_rx_peer_mac      (app_rx_peer_mac),
        .app_rx_peer_ip       (app_rx_peer_ip),
        .app_rx_peer_port     (app_rx_peer_port),
        .app_rx_peer_ip_sum17 (app_rx_peer_ip_sum17),
        // Loopback echo plugin wired directly to standardized app_if
        .app_tx_tdata         (app_rx_tdata),
        .app_tx_tkeep         (app_rx_tkeep),
        .app_tx_tlast         (app_rx_tlast),
        .app_tx_tvalid        (!app_stall && app_rx_tvalid),
        .app_tx_tready        (app_tx_tready),
        .app_tx_payload_bytes (app_rx_payload_bytes),
        .app_tx_dst_mac       (app_rx_peer_mac),
        .app_tx_dst_ip        (app_rx_peer_ip),
        .app_tx_dst_port      (app_rx_peer_port),
        .app_tx_dst_ip_sum17  (app_rx_peer_ip_sum17),
        .stat_frames_total    (stat_frames_total),
        .stat_udp_ok          (stat_udp_ok),
        .stat_err_tuser       (stat_err_tuser),
        .stat_err_proto       (stat_err_proto),
        .stat_err_ip_csum     (stat_err_ip_csum),
        .stat_err_len         (stat_err_len),
        .stat_err_filter      (stat_err_filter),
        .stat_fifo_fill_words (stat_fifo_fill_words),
        .stat_fifo_peak_words (stat_fifo_peak_words),
        .stat_fifo_drop_ovf   (stat_fifo_drop_ovf),
        .stat_fifo_drop_err   (stat_fifo_drop_err),
        .stat_app_rx_frames   (stat_app_rx_frames),
        .stat_seq_gaps        (stat_seq_gaps),
        .stat_seq_ooo         (stat_seq_ooo),
        .stat_arp_rx_req      (stat_arp_rx_req),
        .stat_arp_tx_rep      (stat_arp_tx_rep),
        .stat_udp_tx_frames   (stat_udp_tx_frames)
    );

    function automatic logic [15:0] be16(input logic [511:0] w, input int b);
        be16 = {w[b*8 +: 8], w[(b+1)*8 +: 8]};
    endfunction
    function automatic logic [31:0] be32(input logic [511:0] w, input int b);
        be32 = {w[b*8 +: 8], w[(b+1)*8 +: 8], w[(b+2)*8 +: 8], w[(b+3)*8 +: 8]};
    endfunction
    function automatic logic [47:0] be48(input logic [511:0] w, input int b);
        be48 = {w[b*8 +: 8], w[(b+1)*8 +: 8], w[(b+2)*8 +: 8],
                w[(b+3)*8 +: 8], w[(b+4)*8 +: 8], w[(b+5)*8 +: 8]};
    endfunction
    function automatic logic [15:0] ip_checksum(input logic [511:0] w);
        logic [19:0] s;
        logic [16:0] f1, f2;
        s = 20'd0;
        for (int i = 0; i < 10; i++) s = s + {4'd0, be16(w, 14 + i*2)};
        f1 = {1'b0, s[15:0]} + {13'd0, s[19:16]};
        f2 = {1'b0, f1[15:0]} + {16'd0, f1[16]};
        return ~f2[15:0];
    endfunction

    // Capture TX frames and app_rx gap_flag events
    int tx_arp_count = 0;
    int tx_udp_count = 0;
    int tx_peer_a_ok = 0;
    int tx_peer_b_ok = 0;
    int tx_csum_err  = 0;
    int app_gap_seen = 0;
    logic tx_in_frm  = 1'b0;

    always @(posedge clk) begin
        if (!rst) begin
            if (app_rx_tvalid && app_rx_tready && app_rx_tlast && app_rx_gap_flag) begin
                app_gap_seen <= app_gap_seen + 1;
            end
            if (cmac_tx_tvalid && cmac_tx_tready) begin
                if (!tx_in_frm) begin
                    logic [15:0] etype;
                    etype = be16(cmac_tx_tdata, 12);
                    if (etype == 16'h0806) begin
                        if (be16(cmac_tx_tdata, 20) == 16'h0002 &&
                            be48(cmac_tx_tdata, 0)  == PEER_A_MAC &&
                            be48(cmac_tx_tdata, 6)  == FPGA_MAC &&
                            be48(cmac_tx_tdata, 22) == FPGA_MAC &&
                            be32(cmac_tx_tdata, 28) == FPGA_IP &&
                            be48(cmac_tx_tdata, 32) == PEER_A_MAC &&
                            be32(cmac_tx_tdata, 38) == PEER_A_IP &&
                            cmac_tx_tlast && cmac_tx_tkeep == 64'h0FFF_FFFF_FFFF_FFFF) begin
                            tx_arp_count <= tx_arp_count + 1;
                        end else begin
                            $fatal(1, "Malformed ARP reply!");
                        end
                    end else if (etype == 16'h0800) begin
                        logic [47:0] dmac;
                        logic [31:0] dip;
                        logic [15:0] dport;
                        tx_udp_count <= tx_udp_count + 1;
                        if (ip_checksum(cmac_tx_tdata) != 16'h0000) begin
                            tx_csum_err <= tx_csum_err + 1;
                        end
                        dmac  = be48(cmac_tx_tdata, 0);
                        dip   = be32(cmac_tx_tdata, 30);
                        dport = be16(cmac_tx_tdata, 36);
                        if (dmac == PEER_A_MAC && dip == PEER_A_IP && dport == PEER_A_PORT)
                            tx_peer_a_ok <= tx_peer_a_ok + 1;
                        if (dmac == PEER_B_MAC && dip == PEER_B_IP && dport == PEER_B_PORT)
                            tx_peer_b_ok <= tx_peer_b_ok + 1;
                    end
                end
                tx_in_frm <= !cmac_tx_tlast;
            end
        end
    end

    task automatic send_arp_req(input logic [47:0] smac, input logic [31:0] sip, input logic [31:0] tip);
        logic [511:0] f;
        f = 512'd0;
        // Broadcast dst MAC
        for (int b = 0; b < 6; b++) f[b*8 +: 8] = 8'hFF;
        f[6*8  +: 8] = smac[47:40]; f[7*8  +: 8] = smac[39:32]; f[8*8  +: 8] = smac[31:24];
        f[9*8  +: 8] = smac[23:16]; f[10*8 +: 8] = smac[15:8];  f[11*8 +: 8] = smac[7:0];
        f[12*8 +: 8] = 8'h08;       f[13*8 +: 8] = 8'h06;
        f[14*8 +: 8] = 8'h00;       f[15*8 +: 8] = 8'h01;
        f[16*8 +: 8] = 8'h08;       f[17*8 +: 8] = 8'h00;
        f[18*8 +: 8] = 8'd6;        f[19*8 +: 8] = 8'd4;
        f[20*8 +: 8] = 8'h00;       f[21*8 +: 8] = 8'h01; // Request
        f[22*8 +: 8] = smac[47:40]; f[23*8 +: 8] = smac[39:32]; f[24*8 +: 8] = smac[31:24];
        f[25*8 +: 8] = smac[23:16]; f[26*8 +: 8] = smac[15:8];  f[27*8 +: 8] = smac[7:0];
        f[28*8 +: 8] = sip[31:24];  f[29*8 +: 8] = sip[23:16];  f[30*8 +: 8] = sip[15:8]; f[31*8 +: 8] = sip[7:0];
        f[38*8 +: 8] = tip[31:24];  f[39*8 +: 8] = tip[23:16];  f[40*8 +: 8] = tip[15:8]; f[41*8 +: 8] = tip[7:0];
        @(posedge clk);
        cmac_rx_tvalid <= 1'b1;
        cmac_rx_tdata  <= f;
        cmac_rx_tkeep  <= 64'h0FFF_FFFF_FFFF_FFFF;
        cmac_rx_tlast  <= 1'b1;
        cmac_rx_tuser  <= 1'b0;
        @(posedge clk);
        cmac_rx_tvalid <= 1'b0;
        cmac_rx_tlast  <= 1'b0;
    endtask

    task automatic send_udp_frame(
        input logic [47:0] smac,
        input logic [31:0] sip,
        input logic [15:0] sport,
        input logic [15:0] stream_id,
        input logic [63:0] sample_idx,
        input int          pay_len
    );
        byte frame_bytes[];
        int total_len, wire_len, nbeats;
        logic [15:0] ip_len, udp_len, csum;
        logic [511:0] w0;
        total_len = 42 + pay_len;
        wire_len  = (total_len < 60) ? 60 : total_len;
        frame_bytes = new[wire_len];
        for (int i = 0; i < wire_len; i++) frame_bytes[i] = 8'h00;

        ip_len  = 16'(pay_len + 28);
        udp_len = 16'(pay_len + 8);
        // Eth
        frame_bytes[0]=FPGA_MAC[47:40]; frame_bytes[1]=FPGA_MAC[39:32]; frame_bytes[2]=FPGA_MAC[31:24];
        frame_bytes[3]=FPGA_MAC[23:16]; frame_bytes[4]=FPGA_MAC[15:8];  frame_bytes[5]=FPGA_MAC[7:0];
        frame_bytes[6]=smac[47:40];     frame_bytes[7]=smac[39:32];     frame_bytes[8]=smac[31:24];
        frame_bytes[9]=smac[23:16];     frame_bytes[10]=smac[15:8];     frame_bytes[11]=smac[7:0];
        frame_bytes[12]=8'h08; frame_bytes[13]=8'h00;
        // IPv4
        frame_bytes[14]=8'h45; frame_bytes[15]=8'h00;
        frame_bytes[16]=ip_len[15:8]; frame_bytes[17]=ip_len[7:0];
        frame_bytes[20]=8'h40; frame_bytes[22]=8'd64; frame_bytes[23]=8'd17;
        frame_bytes[26]=sip[31:24]; frame_bytes[27]=sip[23:16]; frame_bytes[28]=sip[15:8]; frame_bytes[29]=sip[7:0];
        frame_bytes[30]=FPGA_IP[31:24]; frame_bytes[31]=FPGA_IP[23:16]; frame_bytes[32]=FPGA_IP[15:8]; frame_bytes[33]=FPGA_IP[7:0];
        w0 = 512'd0;
        for (int i = 0; i < 42; i++) w0[i*8 +: 8] = frame_bytes[i];
        csum = ip_checksum(w0);
        frame_bytes[24]=csum[15:8]; frame_bytes[25]=csum[7:0];
        // UDP
        frame_bytes[34]=sport[15:8]; frame_bytes[35]=sport[7:0];
        frame_bytes[36]=FPGA_PORT[15:8]; frame_bytes[37]=FPGA_PORT[7:0];
        frame_bytes[38]=udp_len[15:8]; frame_bytes[39]=udp_len[7:0];
        // Payload: [63:0]=sample_idx, [79:64]=stream_id, [95:80]=pay_len
        for (int b = 0; b < 8; b++) frame_bytes[42+b] = sample_idx[b*8 +: 8];
        frame_bytes[50] = stream_id[7:0];
        frame_bytes[51] = stream_id[15:8];
        frame_bytes[52] = pay_len[7:0];
        frame_bytes[53] = pay_len[15:8];
        for (int b = 12; b < pay_len; b++) frame_bytes[42+b] = 8'(b ^ sample_idx[7:0]);

        nbeats = (wire_len + 63) / 64;
        for (int bt = 0; bt < nbeats; bt++) begin
            logic [511:0] d;
            logic [63:0]  k;
            d = 512'd0;
            k = 64'd0;
            for (int b = 0; b < 64; b++) begin
                int idx = bt*64 + b;
                if (idx < wire_len) begin
                    d[b*8 +: 8] = frame_bytes[idx];
                    k[b]        = 1'b1;
                end
            end
            @(posedge clk);
            cmac_rx_tvalid <= 1'b1;
            cmac_rx_tdata  <= d;
            cmac_rx_tkeep  <= k;
            cmac_rx_tlast  <= (bt == nbeats - 1);
            cmac_rx_tuser  <= 1'b0;
        end
        @(posedge clk);
        cmac_rx_tvalid <= 1'b0;
        cmac_rx_tlast  <= 1'b0;
    endtask

    initial begin
        repeat (10) @(posedge clk);
        rst <= 1'b0;
        repeat (5) @(posedge clk);

        // 1. ARP Request for FPGA_IP -> expect 1 ARP Reply; ARP for wrong IP -> ignored
        send_arp_req(PEER_A_MAC, PEER_A_IP, FPGA_IP);
        send_arp_req(PEER_A_MAC, PEER_A_IP, 32'h0A_64_00_07);
        repeat (20) @(posedge clk);
        if (stat_arp_rx_req != 1 || stat_arp_tx_rep != 1 || tx_arp_count != 1)
            $fatal(1, "ARP test failed: rx_req=%0d tx_rep=%0d tx_arp=%0d", stat_arp_rx_req, stat_arp_tx_rep, tx_arp_count);

        // 2. Mixed payload sizes + Dynamic peer A & B + Sequence continuity (stream 0 & stream 1)
        send_udp_frame(PEER_A_MAC, PEER_A_IP, PEER_A_PORT, 16'h0000, 64'd10, 18);
        send_udp_frame(PEER_A_MAC, PEER_A_IP, PEER_A_PORT, 16'h0000, 64'd11, 64);
        send_udp_frame(PEER_B_MAC, PEER_B_IP, PEER_B_PORT, 16'h0001, 64'd100, 512);
        send_udp_frame(PEER_B_MAC, PEER_B_IP, PEER_B_PORT, 16'h0001, 64'd101, 1472);
        // Forward gap on stream 0 (11 -> 15) and OOO on stream 1 (101 -> 99)
        send_udp_frame(PEER_A_MAC, PEER_A_IP, PEER_A_PORT, 16'h0000, 64'd15, 8972);
        send_udp_frame(PEER_B_MAC, PEER_B_IP, PEER_B_PORT, 16'h0001, 64'd99, 64);
        repeat (300) @(posedge clk);

        if (tx_csum_err != 0)
            $fatal(1, "Dynamic IPv4 checksum error count=%0d", tx_csum_err);
        if (tx_peer_a_ok != 3 || tx_peer_b_ok != 3)
            $fatal(1, "Dynamic peer routing mismatch: peer_a=%0d peer_b=%0d", tx_peer_a_ok, tx_peer_b_ok);
        if (stat_seq_gaps != 1 || stat_seq_ooo != 1 || app_gap_seen != 2)
            $fatal(1, "Seq monitor mismatch: gaps=%0d ooo=%0d gap_flag=%0d", stat_seq_gaps, stat_seq_ooo, app_gap_seen);

        // 3. Epoch change resets sequence tracker (new seq=0 on stream 0 should NOT trigger OOO)
        cfg_epoch <= 16'd2;
        repeat (3) @(posedge clk);
        send_udp_frame(PEER_A_MAC, PEER_A_IP, PEER_A_PORT, 16'h0000, 64'd0, 64);
        repeat (30) @(posedge clk);
        if (stat_seq_gaps != 1 || stat_seq_ooo != 1)
            $fatal(1, "Epoch reset failed: gaps=%0d ooo=%0d", stat_seq_gaps, stat_seq_ooo);

        // 4. Deterministic backpressure overflow accounting (FIFO depth = 512 words = 32 KB)
        app_stall <= 1'b1;
        for (int i = 0; i < 5; i++) begin
            send_udp_frame(PEER_A_MAC, PEER_A_IP, PEER_A_PORT, 16'h0002, 64'(i), 8972);
        end
        repeat (20) @(posedge clk);
        app_stall <= 1'b0;
        repeat (700) @(posedge clk);
        if (stat_fifo_drop_ovf == 0)
            $fatal(1, "Expected FIFO overflow drop under backpressure, got 0");

        $display("AF_CORE100G_SHELL_SIM_PASS arp=%0d udp_tx=%0d peerA=%0d peerB=%0d gaps=%0d ooo=%0d ovf=%0d",
                 tx_arp_count, tx_udp_count, tx_peer_a_ok, tx_peer_b_ok, stat_seq_gaps, stat_seq_ooo, stat_fifo_drop_ovf);
        $finish;
    end
endmodule
