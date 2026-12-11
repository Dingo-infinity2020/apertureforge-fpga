`timescale 1ns / 1ps
module tb_t510_r3_dsp;
    localparam string ROM_DIR = "/home/dingjl/apertureforge/workspaces/codex-linux-20261209-01/rtl/r3_rom";

    reg rf_clk = 1'b0;
    reg tx_clk = 1'b0;
    always #1.302 rf_clk = ~rf_clk; // 384.0 MHz
    always #1.551 tx_clk = ~tx_clk; // 322.265 MHz

    reg rf_rst = 1'b1;
    reg tx_rst = 1'b1;

    reg  [127:0] s_adc_tdata  = 128'd0;
    reg          s_adc_tvalid = 1'b0;

    wire               pfb_vld, pfb_fs, pfb_par;
    wire [6:0]         pfb_t;
    wire signed [15:0] pfb_zr [0:7], pfb_zi [0:7];

    t510_pfb2048_2x_fir #(.ROM_DIR(ROM_DIR)) u_fir (
        .clk(rf_clk), .rst(rf_rst),
        .s_adc_tdata(s_adc_tdata), .s_adc_tvalid(s_adc_tvalid),
        .m_valid(pfb_vld), .m_frame_start(pfb_fs), .m_frame_parity(pfb_par),
        .m_t_idx(pfb_t), .m_z_re(pfb_zr), .m_z_im(pfb_zi)
    );

    wire               fft_vld, fft_last;
    wire [6:0]         fft_q;
    wire signed [17:0] fft_yr [0:7], fft_yi [0:7];

    t510_fft1024_r2c #(.ROM_DIR(ROM_DIR)) u_fft (
        .clk(rf_clk), .rst(rf_rst),
        .s_valid(pfb_vld), .s_frame_start(pfb_fs), .s_frame_parity(pfb_par),
        .s_t_idx(pfb_t), .s_z_re(pfb_zr), .s_z_im(pfb_zi),
        .m_valid(fft_vld), .m_frame_last(fft_last), .m_q_idx(fft_q),
        .m_y_re(fft_yr), .m_y_im(fft_yi)
    );

    wire [511:0] tod_tdata;
    wire         tod_tvalid, tod_tlast;

    t510_ddc1000_tdm #(.ROM_DIR(ROM_DIR)) u_ddc (
        .clk(rf_clk), .rst(rf_rst),
        .s_pfb_valid(fft_vld), .s_pfb_last(fft_last), .s_pfb_q(fft_q),
        .s_pfb_re(fft_yr), .s_pfb_im(fft_yi),
        .cfg_we(1'b0), .cfg_lane(3'd0), .cfg_slot(7'd0), .cfg_bin(10'd0), .cfg_step(24'd0),
        .m_tod_tdata(tod_tdata), .m_tod_tvalid(tod_tvalid), .m_tod_tlast(tod_tlast)
    );

    wire [511:0] m_axis_tdata;
    wire [63:0]  m_axis_tkeep;
    wire         m_axis_tlast, m_axis_tvalid;
    wire [15:0]  m_payload_bytes;
    wire [63:0]  stat_tx_packets;
    wire [31:0]  stat_fifo_drops;

    t510_r3_icd_packer #(.STREAM_ID(16'h0000), .RF_CH_ID(8'd0)) u_pack (
        .rf_clk(rf_clk), .rf_rst(rf_rst),
        .s_tod_tdata(tod_tdata), .s_tod_tvalid(tod_tvalid), .s_tod_tlast(tod_tlast),
        .tx_clk(tx_clk), .tx_rst(tx_rst),
        .enable(1'b1), .cfg_epoch(16'h0001),
        .m_axis_tdata(m_axis_tdata), .m_axis_tkeep(m_axis_tkeep),
        .m_axis_tlast(m_axis_tlast), .m_axis_tvalid(m_axis_tvalid),
        .m_payload_bytes(m_payload_bytes), .m_axis_tready(1'b1),
        .stat_tx_packets(stat_tx_packets), .stat_fifo_drops(stat_fifo_drops)
    );

    // Inject 3 tones matching default res_cfg:
    //   res 0   = 1556.000000 MHz -> f_alias = 1516.000000 MHz
    //   res 500 = 1556 + 500*(1496/999) = 2304.7487487 MHz -> f_alias = 767.2512513 MHz
    //   res 999 = 3052.000000 MHz -> f_alias = 20.000000 MHz
    real fs = 3072.0e6;
    real f0 = 1516.0e6;
    real f1 = 3072.0e6 - (1556.0e6 + 500.0 * (1496.0e6 / 999.0));
    real f2 = 20.0e6;
    real pi2 = 6.283185307179586;

    longint samp_idx = 0;
    integer k;
    always @(posedge rf_clk) begin
        if (rf_rst) begin
            s_adc_tvalid <= 1'b0;
            samp_idx <= 0;
        end else begin
            s_adc_tvalid <= 1'b1;
            for (k = 0; k < 8; k = k + 1) begin
                real t;
                real v;
                shortint s16;
                t = real'(samp_idx + k) / fs;
                v = 6000.0 * $cos(pi2 * f0 * t) + 6000.0 * $cos(pi2 * f1 * t) + 6000.0 * $cos(pi2 * f2 * t);
                s16 = shortint'($rtoi(v));
                s_adc_tdata[k*16 +: 16] <= s16;
            end
            samp_idx <= samp_idx + 8;
        end
    end

    // Monitor ICD v1.2 packets on tx_clk and dump packet #2 payload to file for Python verification
    integer pkt_cnt = 0;
    integer beat_cnt = 0;
    integer fd;
    integer b;
    initial fd = $fopen("/home/dingjl/apertureforge/build/cx-t510-r3-sim-20261210-01/sim_pkts.hex", "w");

    always @(posedge tx_clk) begin
        if (!tx_rst && m_axis_tvalid) begin
            if (pkt_cnt == 2) begin
                $fwrite(fd, "%0128x %016x %0d\n", m_axis_tdata, m_axis_tkeep, m_axis_tlast);
            end
            if (m_axis_tlast) begin
                $display("t=%0t ns PKT %0d DONE: beats=%0d last_tkeep=0x%016x drops=%0d", $time,
                         pkt_cnt, beat_cnt + 1, m_axis_tkeep, stat_fifo_drops);
                if (beat_cnt + 1 != 126 || m_axis_tkeep != 64'h0000_0000_FFFF_FFFF) begin
                    $display("FAIL: bad packet framing!");
                    $finish;
                end
                pkt_cnt = pkt_cnt + 1;
                beat_cnt = 0;
                if (pkt_cnt == 4) begin
                    $fclose(fd);
                    $display("SIM_PKTS_DONE total=%0d drops=%0d", pkt_cnt, stat_fifo_drops);
                    $finish;
                end
            end else begin
                beat_cnt = beat_cnt + 1;
            end
        end
    end

    initial begin
        #50;
        rf_rst = 1'b0;
        tx_rst = 1'b0;
        // 4 packets @ 10 kHz = 400 us -> ~420 us timeout
        #460000;
        $display("TIMEOUT: pkt_cnt=%0d", pkt_cnt);
        $finish;
    end
endmodule
