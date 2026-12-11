`timescale 1ns/1ps
// Self-checking simulation for Core 2 Reusable 100GbE IPv4/UDP Datapath:
//   af_core100g_udp_gen -> af_core100g_udp_tx -> [fault/ready injector]
//   -> af_core100g_udp_rx -> af_core100g_rx_fifo -> af_core100g_udp_chk
module tb_af_core100g_udp_datapath;
    logic clk = 1'b0;
    always #1.5515 clk = ~clk; // ~322.266 MHz

    logic rst = 1'b1;
    logic gen_en = 1'b0;
    logic [15:0] cfg_pay_bytes = 16'd8972;
    logic [15:0] cfg_stream_id = 16'h100E;
    logic [63:0] cfg_max_frames = 64'd0;
    logic [47:0] cfg_max_cycles = 48'd0;
    logic        cfg_filter_en = 1'b1;
    logic [3:0]  cfg_bp_div = 4'd0;

    localparam logic [47:0] DST_MAC  = 48'h02_00_00_00_00_02;
    localparam logic [47:0] SRC_MAC  = 48'h02_00_00_00_00_01;
    localparam logic [31:0] SRC_IP   = 32'hC0_A8_64_01; // 192.168.100.1
    localparam logic [31:0] DST_IP   = 32'hC0_A8_64_02; // 192.168.100.2
    localparam logic [15:0] SRC_PORT = 16'd40000;
    localparam logic [15:0] DST_PORT = 16'd40001;

    // Gen -> UDP TX
    wire [511:0] gen_tdata;
    wire [63:0]  gen_tkeep;
    wire         gen_tlast, gen_tvalid, gen_tready;
    wire [15:0]  gen_pay_bytes;
    wire [63:0]  gen_tx_pkts, gen_tx_bytes;
    wire [47:0]  gen_cycles;
    wire         gen_done;

    af_core100g_udp_gen u_gen (
        .clk(clk), .rst(rst), .enable(gen_en),
        .cfg_payload_bytes(cfg_pay_bytes),
        .cfg_stream_id(cfg_stream_id),
        .cfg_max_frames(cfg_max_frames),
        .cfg_max_cycles(cfg_max_cycles),
        .m_axis_tdata(gen_tdata), .m_axis_tkeep(gen_tkeep),
        .m_axis_tlast(gen_tlast), .m_axis_tvalid(gen_tvalid),
        .m_payload_bytes(gen_pay_bytes), .m_axis_tready(gen_tready),
        .stat_tx_packets(gen_tx_pkts), .stat_tx_payload_bytes(gen_tx_bytes),
        .stat_active_cycles(gen_cycles), .stat_done(gen_done)
    );

    // UDP TX -> Wire
    wire [511:0] wire_tdata;
    wire [63:0]  wire_tkeep;
    wire         wire_tlast, wire_tvalid;
    logic        wire_tready = 1'b1;
    wire [63:0]  tx_frames;

    af_core100g_udp_tx u_tx (
        .clk(clk), .rst(rst),
        .cfg_dst_mac(DST_MAC), .cfg_src_mac(SRC_MAC),
        .cfg_src_ip(SRC_IP), .cfg_dst_ip(DST_IP),
        .cfg_src_port(SRC_PORT), .cfg_dst_port(DST_PORT),
        .s_axis_tdata(gen_tdata), .s_axis_tkeep(gen_tkeep),
        .s_axis_tlast(gen_tlast), .s_axis_tvalid(gen_tvalid),
        .s_payload_bytes(gen_pay_bytes), .s_axis_tready(gen_tready),
        .m_axis_tdata(wire_tdata), .m_axis_tkeep(wire_tkeep),
        .m_axis_tlast(wire_tlast), .m_axis_tvalid(wire_tvalid),
        .m_axis_tready(wire_tready),
        .stat_tx_frames(tx_frames)
    );

    // Fault injection between TX and RX
    logic        inj_flip_ip_csum = 1'b0;
    logic        inj_bad_ethertype = 1'b0;
    logic        inj_bad_dport = 1'b0;
    logic        inj_tuser = 1'b0;
    logic        inj_flip_payload = 1'b0;
    logic        inj_drop_frame = 1'b0;
    logic        wire_sof = 1'b1;

    always_ff @(posedge clk) begin
        if (rst) wire_sof <= 1'b1;
        else if (wire_tvalid && wire_tready) wire_sof <= wire_tlast;
    end

    logic [511:0] rx_in_tdata;
    always_comb begin
        rx_in_tdata = wire_tdata;
        if (wire_sof) begin
            if (inj_flip_ip_csum)  rx_in_tdata[24*8] ^= 1'b1;
            if (inj_bad_ethertype) rx_in_tdata[12*8 +: 8] = 8'h86;
            if (inj_bad_dport)     rx_in_tdata[37*8] ^= 1'b1;
            if (inj_flip_payload)  rx_in_tdata[60*8] ^= 1'b1;
        end
    end

    wire rx_in_tvalid = wire_tvalid && wire_tready && !inj_drop_frame;
    wire rx_in_tuser  = inj_tuser && wire_tlast;

    // UDP RX -> Bounded FIFO
    wire [511:0] rx_tdata;
    wire [63:0]  rx_tkeep;
    wire         rx_tlast, rx_tvalid, rx_tuser_err;
    wire [31:0]  rx_src_ip;
    wire [15:0]  rx_src_port, rx_dst_port, rx_pay_bytes;
    wire [63:0]  rx_frames_total, rx_udp_ok;
    wire [31:0]  rx_err_tuser, rx_err_proto, rx_err_csum, rx_err_len, rx_err_filter;

    af_core100g_udp_rx u_rx (
        .clk(clk), .rst(rst),
        .cfg_filter_en(cfg_filter_en),
        .cfg_dst_mac(DST_MAC), .cfg_dst_ip(DST_IP), .cfg_dst_port(DST_PORT),
        .cfg_max_mtu(16'd9000),
        .s_axis_tdata(rx_in_tdata), .s_axis_tkeep(wire_tkeep),
        .s_axis_tlast(wire_tlast), .s_axis_tvalid(rx_in_tvalid), .s_axis_tuser(rx_in_tuser),
        .m_axis_tdata(rx_tdata), .m_axis_tkeep(rx_tkeep),
        .m_axis_tlast(rx_tlast), .m_axis_tvalid(rx_tvalid), .m_axis_tuser_err(rx_tuser_err),
        .m_meta_src_ip(rx_src_ip), .m_meta_src_port(rx_src_port),
        .m_meta_dst_port(rx_dst_port), .m_meta_payload_bytes(rx_pay_bytes),
        .stat_frames_total(rx_frames_total), .stat_udp_ok(rx_udp_ok),
        .stat_err_tuser(rx_err_tuser), .stat_err_proto(rx_err_proto),
        .stat_err_ip_csum(rx_err_csum), .stat_err_len(rx_err_len),
        .stat_err_filter(rx_err_filter)
    );

    wire [511:0] fifo_tdata;
    wire [63:0]  fifo_tkeep;
    wire         fifo_tlast, fifo_tvalid, fifo_tready;
    wire [15:0]  fifo_pay_bytes;
    wire [15:0]  fifo_fill, fifo_peak;
    wire [31:0]  fifo_drop_ovf, fifo_drop_err;

    af_core100g_rx_fifo #(.ADDR_BITS(9)) u_fifo (
        .clk(clk), .rst(rst),
        .s_axis_tdata(rx_tdata), .s_axis_tkeep(rx_tkeep),
        .s_axis_tlast(rx_tlast), .s_axis_tvalid(rx_tvalid),
        .s_axis_tuser_err(rx_tuser_err), .s_meta_payload_bytes(rx_pay_bytes),
        .m_axis_tdata(fifo_tdata), .m_axis_tkeep(fifo_tkeep),
        .m_axis_tlast(fifo_tlast), .m_axis_tvalid(fifo_tvalid),
        .m_meta_payload_bytes(fifo_pay_bytes), .m_axis_tready(fifo_tready),
        .stat_fill_words(fifo_fill), .stat_peak_words(fifo_peak),
        .stat_drop_overflow(fifo_drop_ovf), .stat_drop_err(fifo_drop_err)
    );

    wire [63:0] chk_pkts, chk_bytes, chk_last_seq;
    wire [31:0] chk_pay_err, chk_seq_err;

    af_core100g_udp_chk u_chk (
        .clk(clk), .rst(rst),
        .cfg_stream_id(cfg_stream_id),
        .s_axis_tdata(fifo_tdata), .s_axis_tkeep(fifo_tkeep),
        .s_axis_tlast(fifo_tlast), .s_axis_tvalid(fifo_tvalid),
        .s_meta_payload_bytes(fifo_pay_bytes), .s_axis_tready(fifo_tready),
        .cfg_bp_div(cfg_bp_div),
        .stat_rx_packets(chk_pkts), .stat_rx_payload_bytes(chk_bytes),
        .stat_payload_err(chk_pay_err), .stat_seq_err(chk_seq_err),
        .stat_last_seq(chk_last_seq)
    );

    task automatic reset_dut();
        begin
            gen_en            = 1'b0;
            inj_flip_ip_csum  = 1'b0;
            inj_bad_ethertype = 1'b0;
            inj_bad_dport     = 1'b0;
            inj_tuser         = 1'b0;
            inj_flip_payload  = 1'b0;
            inj_drop_frame    = 1'b0;
            cfg_bp_div        = 4'd0;
            wire_tready       = 1'b1;
            rst               = 1'b1;
            repeat (8) @(posedge clk);
            rst               = 1'b0;
            repeat (4) @(posedge clk);
        end
    endtask

    task automatic run_burst(input logic [15:0] pay_len, input int n_frames);
        begin
            cfg_pay_bytes  = pay_len;
            cfg_max_frames = n_frames;
            cfg_max_cycles = 48'd0;
            repeat (2) @(posedge clk);
            gen_en         = 1'b1;
            wait (gen_done);
            gen_en         = 1'b0;
            repeat (200) @(posedge clk);
        end
    endtask

    int lengths[9] = '{16, 18, 22, 23, 63, 64, 65, 1472, 8972};

    initial begin
        // 1. Test MTU 9000 (8972B UDP payload) x 16 frames with CMAC-like periodic TX backpressure
        reset_dut();
        fork
            begin
                run_burst(16'd8972, 16);
            end
            begin
                // Simulate CMAC throttling (~60% duty cycle)
                for (int c = 0; c < 4000; c++) begin
                    @(posedge clk);
                    wire_tready <= ((c % 5) < 3);
                end
                wire_tready <= 1'b1;
            end
        join
        if (chk_pkts !== 64'd16 || chk_bytes !== 64'd16 * 64'd8972 ||
            chk_pay_err !== 32'd0 || chk_seq_err !== 32'd0 ||
            rx_udp_ok !== 64'd16 || fifo_drop_ovf !== 32'd0 || fifo_drop_err !== 32'd0) begin
            $fatal(1, "FAIL_MTU9000: chk_pkts=%0d chk_bytes=%0d pay_err=%0d seq_err=%0d udp_ok=%0d ovf=%0d derr=%0d",
                   chk_pkts, chk_bytes, chk_pay_err, chk_seq_err, rx_udp_ok, fifo_drop_ovf, fifo_drop_err);
        end
        $display("PASS_MTU9000: 16 x 8972B UDP frames OK, fifo_peak=%0d", fifo_peak);

        // 2. Test all boundary payload lengths (16..8972B) back-to-back
        for (int idx = 0; idx < 9; idx++) begin
            reset_dut();
            run_burst(lengths[idx][15:0], 8);
            if (chk_pkts !== 64'd8 || chk_bytes !== 64'd8 * lengths[idx] ||
                chk_pay_err !== 32'd0 || chk_seq_err !== 32'd0 || rx_udp_ok !== 64'd8) begin
                $fatal(1, "FAIL_LEN_%0d: chk_pkts=%0d chk_bytes=%0d pay_err=%0d seq_err=%0d udp_ok=%0d",
                       lengths[idx], chk_pkts, chk_bytes, chk_pay_err, chk_seq_err, rx_udp_ok);
            end
            $display("PASS_LEN_%0d: 8 frames OK, peak=%0d", lengths[idx], fifo_peak);
        end

        // 3. Test error injection: IPv4 checksum, EtherType, dst port, tuser, payload bit flip
        reset_dut();
        inj_flip_ip_csum = 1'b1;
        run_burst(16'd1472, 2);
        if (rx_err_csum !== 32'd2 || rx_udp_ok !== 64'd0 || chk_pkts !== 64'd0)
            $fatal(1, "FAIL_INJ_CSUM: err_csum=%0d udp_ok=%0d chk_pkts=%0d", rx_err_csum, rx_udp_ok, chk_pkts);
        $display("PASS_INJ_CSUM");

        reset_dut();
        inj_bad_ethertype = 1'b1;
        run_burst(16'd1472, 2);
        if (rx_err_proto !== 32'd2 || rx_udp_ok !== 64'd0 || chk_pkts !== 64'd0)
            $fatal(1, "FAIL_INJ_PROTO: err_proto=%0d udp_ok=%0d chk_pkts=%0d", rx_err_proto, rx_udp_ok, chk_pkts);
        $display("PASS_INJ_PROTO");

        reset_dut();
        inj_bad_dport = 1'b1;
        run_burst(16'd1472, 2);
        if (rx_err_filter !== 32'd2 || rx_udp_ok !== 64'd0 || chk_pkts !== 64'd0)
            $fatal(1, "FAIL_INJ_FILTER: err_filter=%0d udp_ok=%0d chk_pkts=%0d", rx_err_filter, rx_udp_ok, chk_pkts);
        $display("PASS_INJ_FILTER");

        reset_dut();
        inj_tuser = 1'b1;
        run_burst(16'd1472, 2);
        if (rx_err_tuser !== 32'd2 || fifo_drop_err !== 32'd2 || chk_pkts !== 64'd0)
            $fatal(1, "FAIL_INJ_TUSER: err_tuser=%0d fifo_drop_err=%0d chk_pkts=%0d", rx_err_tuser, fifo_drop_err, chk_pkts);
        $display("PASS_INJ_TUSER");

        reset_dut();
        inj_flip_payload = 1'b1;
        run_burst(16'd1472, 2);
        if (chk_pkts !== 64'd2 || chk_pay_err !== 32'd2)
            $fatal(1, "FAIL_INJ_PAYLOAD: chk_pkts=%0d chk_pay_err=%0d", chk_pkts, chk_pay_err);
        $display("PASS_INJ_PAYLOAD");

        // 4. Test bounded FIFO overflow under heavy downstream backpressure + atomic recovery + seq gap detection
        reset_dut();
        cfg_bp_div = 4'd7; // consumer drains at 1/8 speed -> 512-word FIFO must overflow on 8 x 8972B frames
        run_burst(16'd8972, 8);
        cfg_bp_div = 4'd0;
        repeat (600) @(posedge clk);
        // Send 2 more frames (seq 8, 9) at full speed to verify clean recovery & seq-gap detection
        cfg_max_frames = 64'd10;
        gen_en = 1'b1;
        repeat (3) @(posedge clk);
        wait (gen_done);
        gen_en = 1'b0;
        repeat (350) @(posedge clk);
        if (fifo_drop_ovf == 32'd0 || chk_pay_err !== 32'd0 || chk_seq_err == 32'd0 ||
            (chk_pkts + fifo_drop_ovf) !== 64'd10) begin
            $fatal(1, "FAIL_FIFO_OVF: chk_pkts=%0d drop_ovf=%0d pay_err=%0d seq_err=%0d peak=%0d",
                   chk_pkts, fifo_drop_ovf, chk_pay_err, chk_seq_err, fifo_peak);
        end
        $display("PASS_FIFO_OVF: chk_pkts=%0d drop_ovf=%0d seq_err=%0d pay_err=%0d peak=%0d",
                 chk_pkts, fifo_drop_ovf, chk_seq_err, chk_pay_err, fifo_peak);

        $display("ALL_CORE2_UDP_DATAPATH_SIM_PASS");
        $finish;
    end
endmodule
