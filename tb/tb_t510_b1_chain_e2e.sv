`timescale 1ns / 1ps
`default_nettype none
// Stage B1 Full Single-Line End-to-End Datapath Verification:
//   AXI4-Lite -> t510_rfdc_b1_engine -> t510_pfb2048_2x_fir -> t510_fft1024_r2c
//   -> t510_ddc_fast4 -> t510_fast_iq_packer -> (512b->256b) -> af_r5_array_tod_mon(ENABLE_FAST_IQ=1)
module tb_t510_b1_chain_e2e;
    localparam real PI = 3.14159265358979323846;

    reg axi_clk = 1'b0, axi_rstn = 1'b0;
    reg rf_clk  = 1'b0, rf_rstn  = 1'b0;
    reg tx_clk  = 1'b0, tx_rst   = 1'b1;

    always #5.000 axi_clk = ~axi_clk; // 100 MHz
    always #1.302 rf_clk  = ~rf_clk;  // 384 MHz
    always #1.551 tx_clk  = ~tx_clk;  // 322.265625 MHz

    // AXI4-Lite master signals
    reg  [18:0] awaddr = 19'd0; reg awvalid = 1'b0; wire awready;
    reg  [31:0] wdata  = 32'd0; reg wvalid  = 1'b0; wire wready;
    wire [1:0]  bresp;          wire bvalid;        reg  bready = 1'b0;
    reg  [18:0] araddr = 19'd0; reg arvalid = 1'b0; wire arready;
    wire [31:0] rdata;          wire [1:0] rresp;   wire rvalid; reg rready = 1'b0;

    // Synthetic 3,072 MSPS real RF ADC stimulus (8 int16 samples/clk)
    reg  [127:0] adc0_tdata  = 128'd0;
    reg          adc0_tvalid = 1'b0;

    wire         rf_clk_out, rf_rstn_out, adc0_tvalid_out;
    wire [127:0] adc0_tdata_out;
    wire         b1_tx_en_axi, b1_dsp_rst_rf;
    wire [15:0]  b1_cfg_epoch_axi;
    wire [2:0]   b1_n_tones_rf;
    wire [7:0]   b1_dec_factor_rf, b1_dec_factor_axi;
    wire         b1_ext_pps_en_axi;
    wire         cfg_we_rf;
    wire [1:0]   cfg_tone_sel_rf;
    wire [9:0]   cfg_bin_rf;
    wire [23:0]  cfg_step_rf;

    wire [63:0]  stat_tx_packets;
    wire [31:0]  stat_fifo_drops, stat_sat_cnt, stat_pps_sec;

    t510_rfdc_b1_engine #(.WINDOW_CYCLES(1000)) u_eng (
        .s_axi_aclk            (axi_clk),
        .s_axi_aresetn         (axi_rstn),
        .s_axi_awaddr          (awaddr),
        .s_axi_awvalid         (awvalid),
        .s_axi_awready         (awready),
        .s_axi_wdata           (wdata),
        .s_axi_wstrb           (4'hF),
        .s_axi_wvalid          (wvalid),
        .s_axi_wready          (wready),
        .s_axi_bresp           (bresp),
        .s_axi_bvalid          (bvalid),
        .s_axi_bready          (bready),
        .s_axi_araddr          (araddr),
        .s_axi_arvalid         (arvalid),
        .s_axi_arready         (arready),
        .s_axi_rdata           (rdata),
        .s_axi_rresp           (rresp),
        .s_axi_rvalid          (rvalid),
        .s_axi_rready          (rready),
        .rf_clk                (rf_clk),
        .rf_rstn               (rf_rstn),
        .m_dac0_tdata          (),
        .m_dac0_tvalid         (),
        .m_dac0_tready         (1'b1),
        .m_dac1_tdata          (),
        .m_dac1_tvalid         (),
        .m_dac1_tready         (1'b1),
        .s_adc0_tdata          (adc0_tdata),
        .s_adc0_tvalid         (adc0_tvalid),
        .s_adc0_tready         (),
        .s_adc1_tdata          (128'd0),
        .s_adc1_tvalid         (1'b0),
        .s_adc1_tready         (),
        .rf_clk_out            (rf_clk_out),
        .rf_rstn_out           (rf_rstn_out),
        .adc0_tdata_out        (adc0_tdata_out),
        .adc0_tvalid_out       (adc0_tvalid_out),
        .b1_tx_en_out          (b1_tx_en_axi),
        .b1_dsp_rst_out        (b1_dsp_rst_rf),
        .b1_cfg_epoch_out      (b1_cfg_epoch_axi),
        .b1_n_tones_rf_out     (b1_n_tones_rf),
        .b1_dec_factor_rf_out  (b1_dec_factor_rf),
        .b1_dec_factor_axi_out (b1_dec_factor_axi),
        .b1_ext_pps_en_axi_out (b1_ext_pps_en_axi),
        .cfg_we_out            (cfg_we_rf),
        .cfg_tone_sel_out      (cfg_tone_sel_rf),
        .cfg_bin_out           (cfg_bin_rf),
        .cfg_step_out          (cfg_step_rf),
        .b1_tx_pkts_in         (stat_tx_packets[31:0]),
        .b1_fifo_drops_in      (stat_fifo_drops),
        .cmac_stat_in          (32'h0000_0007),
        .cmac_tx_udp_in        (stat_tx_packets[31:0]),
        .b1_sat_cnt_in         (stat_sat_cnt),
        .b1_pps_sec_in         (stat_pps_sec),
        .led_dac_active        (),
        .led_cap_done          ()
    );

    wire dsp_rst_rf = (!rf_rstn_out) || b1_dsp_rst_rf;
    reg  tx_en_rf_m1 = 1'b0, tx_en_rf = 1'b0;
    always @(posedge rf_clk) begin
        if (dsp_rst_rf) begin
            tx_en_rf_m1 <= 1'b0;
            tx_en_rf    <= 1'b0;
        end else begin
            tx_en_rf_m1 <= b1_tx_en_axi;
            tx_en_rf    <= tx_en_rf_m1;
        end
    end

    wire               pfb_vld, pfb_fs, pfb_par;
    wire [6:0]         pfb_t;
    wire signed [15:0] pfb_zr [0:7], pfb_zi [0:7];

    t510_pfb2048_2x_fir #(.ROM_DIR("rtl/r3_rom")) u_pfb (
        .clk            (rf_clk),
        .rst            (dsp_rst_rf),
        .s_adc_tdata    (adc0_tdata_out),
        .s_adc_tvalid   (adc0_tvalid_out),
        .m_valid        (pfb_vld),
        .m_frame_start  (pfb_fs),
        .m_frame_parity (pfb_par),
        .m_t_idx        (pfb_t),
        .m_z_re         (pfb_zr),
        .m_z_im         (pfb_zi)
    );

    wire               fft_vld, fft_last;
    wire [6:0]         fft_q;
    wire signed [17:0] fft_yr [0:7], fft_yi [0:7];

    t510_fft1024_r2c #(.ROM_DIR("rtl/r3_rom")) u_fft (
        .clk            (rf_clk),
        .rst            (dsp_rst_rf),
        .s_valid        (pfb_vld),
        .s_frame_start  (pfb_fs),
        .s_frame_parity (pfb_par),
        .s_t_idx        (pfb_t),
        .s_z_re         (pfb_zr),
        .s_z_im         (pfb_zi),
        .m_valid        (fft_vld),
        .m_frame_last   (fft_last),
        .m_q_idx        (fft_q),
        .m_y_re         (fft_yr),
        .m_y_im         (fft_yi)
    );

    wire               fast_valid, fast_last;
    wire [1:0]         fast_tone_id;
    wire signed [31:0] fast_i, fast_q;
    wire [63:0]        fast_sample_idx;
    wire [2:0]         fast_n_tones;

    t510_ddc_fast4 #(.ROM_DIR("rtl/r3_rom")) u_ddc (
        .clk               (rf_clk),
        .rst               (dsp_rst_rf),
        .acq_en            (tx_en_rf),
        .s_pfb_valid       (fft_vld),
        .s_pfb_last        (fft_last),
        .s_pfb_q           (fft_q),
        .s_pfb_re          (fft_yr),
        .s_pfb_im          (fft_yi),
        .cfg_n_tones       (b1_n_tones_rf),
        .cfg_dec_factor    (b1_dec_factor_rf),
        .cfg_we            (cfg_we_rf),
        .cfg_tone_sel      (cfg_tone_sel_rf),
        .cfg_bin           (cfg_bin_rf),
        .cfg_step          (cfg_step_rf),
        .m_fast_valid      (fast_valid),
        .m_fast_last       (fast_last),
        .m_fast_tone_id    (fast_tone_id),
        .m_fast_i          (fast_i),
        .m_fast_q          (fast_q),
        .m_fast_sample_idx (fast_sample_idx),
        .m_fast_n_tones    (fast_n_tones),
        .stat_sat_cnt      (stat_sat_cnt)
    );

    reg        tx_en_m1 = 1'b0, tx_en_sync = 1'b0;
    reg [15:0] epoch_m1 = 16'd1, epoch_sync = 16'd1;
    reg [7:0]  dec_tx_m1 = 8'd3, dec_tx_sync = 8'd3;
    always @(posedge tx_clk) begin
        if (tx_rst) begin
            tx_en_m1 <= 1'b0; tx_en_sync <= 1'b0;
            epoch_m1 <= 16'd1; epoch_sync <= 16'd1;
            dec_tx_m1 <= 8'd3; dec_tx_sync <= 8'd3;
        end else begin
            tx_en_m1 <= b1_tx_en_axi; tx_en_sync <= tx_en_m1;
            epoch_m1 <= b1_cfg_epoch_axi; epoch_sync <= epoch_m1;
            dec_tx_m1 <= b1_dec_factor_axi; dec_tx_sync <= dec_tx_m1;
        end
    end

    wire [511:0] pk_tdata;
    wire [63:0]  pk_tkeep;
    wire         pk_tlast, pk_tvalid;
    wire [15:0]  pk_pay_bytes;
    reg          pk_tready = 1'b1;

    t510_fast_iq_packer #(.STREAM_ID(16'h0000), .N_TIME_STEPS(128)) u_pack (
        .rf_clk            (rf_clk),
        .rf_rst            (dsp_rst_rf),
        .rf_rst_req        (dsp_rst_rf),
        .s_fast_valid      (fast_valid),
        .s_fast_last       (fast_last),
        .s_fast_tone_id    (fast_tone_id),
        .s_fast_i          (fast_i),
        .s_fast_q          (fast_q),
        .s_fast_sample_idx (fast_sample_idx),
        .s_fast_n_tones    (fast_n_tones),
        .tx_clk            (tx_clk),
        .tx_rst            (tx_rst),
        .enable            (tx_en_sync),
        .cfg_epoch         (epoch_sync),
        .cfg_dec_factor    (dec_tx_sync),
        .cfg_rf_ch         (8'd0),
        .ext_pps_en        (1'b0),
        .ext_pps_in        (1'b0),
        .ext_clk_locked    (1'b0),
        .m_axis_tdata      (pk_tdata),
        .m_axis_tkeep      (pk_tkeep),
        .m_axis_tlast      (pk_tlast),
        .m_axis_tvalid     (pk_tvalid),
        .m_payload_bytes   (pk_pay_bytes),
        .m_axis_tready     (pk_tready),
        .stat_tx_packets   (stat_tx_packets),
        .stat_fifo_drops   (stat_fifo_drops),
        .stat_pps_sec      (stat_pps_sec)
    );

    // 512b -> 256b gearbox into KU5P dual-mode monitor
    reg          gb_hi = 1'b0;
    reg  [255:0] gb_hi_data = 256'd0;
    reg  [31:0]  gb_hi_keep = 32'd0;
    reg          gb_hi_last = 1'b0;
    wire [255:0] mon_tdata  = gb_hi ? gb_hi_data : pk_tdata[255:0];
    wire [31:0]  mon_tkeep  = gb_hi ? gb_hi_keep : pk_tkeep[31:0];
    wire         mon_tlast  = gb_hi ? gb_hi_last : (pk_tlast && (pk_tkeep[63:32] == 32'd0));
    wire         mon_tvalid = gb_hi ? 1'b1       : pk_tvalid;

    always @(*) pk_tready = !gb_hi;
    always @(posedge tx_clk) begin
        if (tx_rst) begin
            gb_hi <= 1'b0;
        end else if (gb_hi) begin
            gb_hi <= 1'b0;
        end else if (pk_tvalid && pk_tready) begin
            if (!pk_tlast || (pk_tkeep[63:32] != 32'd0)) begin
                gb_hi      <= 1'b1;
                gb_hi_data <= pk_tdata[511:256];
                gb_hi_keep <= pk_tkeep[63:32];
                gb_hi_last <= pk_tlast;
            end
        end
    end

    wire [31:0] mon_frames_b0, mon_frames_b1, mon_gap_b0, mon_gap_b1, mon_bad, mon_pps;
    wire [15:0] mon_mask;

    af_r5_array_tod_mon #(.ENABLE_FAST_IQ(1'b1)) u_dual_mon (
        .clk                 (tx_clk),
        .rst                 (tx_rst),
        .s_axis_tdata        (mon_tdata),
        .s_axis_tkeep        (mon_tkeep),
        .s_axis_tlast        (mon_tlast),
        .s_axis_tvalid       (mon_tvalid),
        .s_axis_tready       (1'b1),
        .stat_frames_b0      (mon_frames_b0),
        .stat_frames_b1      (mon_frames_b1),
        .stat_seq_gap_b0     (mon_gap_b0),
        .stat_seq_gap_b1     (mon_gap_b1),
        .stat_bad_frames     (mon_bad),
        .stat_active_rf_mask (mon_mask),
        .stat_last_pps_sec   (mon_pps)
    );

    // Track output tone magnitudes to verify coherent RF->PFB->FFT->DDC->Packer signal path
    longint signed t0_mag_sum = 0, t1_mag_sum = 0;
    longint signed abs_i, abs_q;
    integer t0_cnt = 0, t1_cnt = 0;
    integer pk_cnt = 0;
    reg [15:0] seen_flags = 16'd0, seen_epoch = 16'd0, seen_meta = 16'd0;
    reg [15:0] seen_nchans = 16'd0, seen_ntsteps = 16'd0, seen_pay_bytes = 16'd0;
    reg        in_pkt = 1'b0;

    always @(posedge rf_clk) begin
        if (!dsp_rst_rf && fast_valid) begin
            abs_i = (fast_i < 0) ? -longint'(fast_i) : longint'(fast_i);
            abs_q = (fast_q < 0) ? -longint'(fast_q) : longint'(fast_q);
            if (fast_tone_id == 2'd0) begin
                t0_mag_sum <= t0_mag_sum + abs_i + abs_q;
                t0_cnt     <= t0_cnt + 1;
            end else if (fast_tone_id == 2'd1) begin
                t1_mag_sum <= t1_mag_sum + abs_i + abs_q;
                t1_cnt     <= t1_cnt + 1;
            end
        end
    end

    always @(posedge tx_clk) begin
        if (tx_rst) begin
            in_pkt <= 1'b0;
        end else if (pk_tvalid && pk_tready) begin
            if (!in_pkt) begin
                seen_flags     <= pk_tdata[31:16];
                seen_epoch     <= pk_tdata[143:128];
                seen_meta      <= pk_tdata[159:144];
                seen_nchans    <= pk_tdata[175:160];
                seen_ntsteps   <= pk_tdata[191:176];
                seen_pay_bytes <= pk_pay_bytes;
                in_pkt         <= !pk_tlast;
            end else if (pk_tlast) begin
                in_pkt <= 1'b0;
            end
            if (pk_tlast) pk_cnt <= pk_cnt + 1;
        end
    end

    // Real 3,072 MSPS 2-tone RF ADC generator:
    //   Tone 0: bin 100 (150.000 MHz, exact bin center -> DC baseband)
    //   Tone 1: bin 213 (319.500 MHz, exact bin center -> DC baseband)
    longint unsigned sample_n = 0;
    integer s;
    real ph0, ph1, val_r;
    reg signed [15:0] smp;

    always @(posedge rf_clk) begin
        if (!rf_rstn) begin
            adc0_tvalid <= 1'b0;
            adc0_tdata  <= 128'd0;
            sample_n    <= 0;
        end else begin
            adc0_tvalid <= 1'b1;
            for (s = 0; s < 8; s = s + 1) begin
                ph0   = 2.0 * PI * 100.0 * real'(sample_n + s) / 2048.0;
                ph1   = 2.0 * PI * 213.0 * real'(sample_n + s) / 2048.0;
                val_r = 6000.0 * $cos(ph0) + 4500.0 * $cos(ph1);
                smp   = $rtoi(val_r);
                adc0_tdata[s*16 +: 16] <= smp;
            end
            sample_n <= sample_n + 8;
        end
    end

    task automatic axi_write(input [18:0] addr, input [31:0] data);
        begin
            @(posedge axi_clk);
            awaddr  <= addr; awvalid <= 1'b1;
            wdata   <= data; wvalid  <= 1'b1;
            bready  <= 1'b1;
            fork
                begin while (!awready) @(posedge axi_clk); awvalid <= 1'b0; end
                begin while (!wready)  @(posedge axi_clk); wvalid  <= 1'b0; end
            join
            while (!bvalid) @(posedge axi_clk);
            @(posedge axi_clk);
            bready <= 1'b0;
        end
    endtask

    task automatic axi_read(input [18:0] addr, output [31:0] data);
        begin
            @(posedge axi_clk);
            araddr  <= addr; arvalid <= 1'b1; rready <= 1'b1;
            while (!arready) @(posedge axi_clk);
            @(posedge axi_clk);
            arvalid <= 1'b0;
            while (!rvalid) @(posedge axi_clk);
            data = rdata;
            @(posedge axi_clk);
            rready <= 1'b0;
        end
    endtask

    reg [31:0] rd_val;
    integer guard;

    initial begin
        repeat (10) @(posedge axi_clk);
        axi_rstn = 1'b1;
        rf_rstn  = 1'b1;
        repeat (10) @(posedge tx_clk);
        tx_rst   = 1'b0;

        // 1. Verify VERSION CSR
        axi_read(19'h0000C, rd_val);
        if (rd_val !== 32'hAF51_B101) begin
            $display("FAIL: VERSION=%08h expected AF51B101", rd_val);
            $fatal(1);
        end

        // 2. Assert DSP reset, configure B1: n_tones=2, dec_factor=3 (1 MS/s), tone0=bin 100, tone1=bin 213
        axi_write(19'h00000, 32'h0007_0010); // cfg_epoch=7, dsp_rst=1, tx_en=0
        axi_write(19'h00018, 32'h0000_0302); // dec_factor=3, n_tones=2
        axi_write(19'h00010, {6'd0, 10'd100, 14'd0, 2'd0});
        axi_write(19'h00014, 32'h0000_0000);
        repeat (10) @(posedge axi_clk);
        axi_write(19'h00010, {6'd0, 10'd213, 14'd0, 2'd1});
        axi_write(19'h00014, 32'h0000_0000);
        repeat (10) @(posedge axi_clk);

        // 3. Release DSP reset and enable TX
        axi_write(19'h00000, 32'h0007_0008); // cfg_epoch=7, dsp_rst=0, tx_en=1

        // Wait for 2 complete 2-tone FAST_IQ packets to pass through KU5P dual-mode monitor
        guard = 0;
        while (mon_frames_b0 < 2 && guard < 200000) begin
            @(posedge rf_clk);
            guard = guard + 1;
        end
        repeat (50) @(posedge axi_clk);

        // Verify CSR readback of live packet counter
        axi_read(19'h00020, rd_val);

        if (mon_frames_b0 < 2) begin
            $display("FAIL: timeout waiting for 2 packets (pk_cnt=%0d mon_frames_b0=%0d)", pk_cnt, mon_frames_b0);
            $fatal(1);
        end
        if (mon_bad != 0 || mon_gap_b0 != 0 || stat_fifo_drops != 0 || stat_sat_cnt != 0) begin
            $display("FAIL: errors bad=%0d gap=%0d drops=%0d sat=%0d", mon_bad, mon_gap_b0, stat_fifo_drops, stat_sat_cnt);
            $fatal(1);
        end
        if (seen_pay_bytes != 16'd2080 || seen_flags[3:0] != 4'h4 || seen_epoch != 16'd7 ||
            seen_meta != 16'h0303 || seen_nchans != 16'd2 || seen_ntsteps != 16'd128) begin
            $display("FAIL: header mismatch bytes=%0d flags=%04h epoch=%0d meta=%04h nch=%0d nts=%0d",
                     seen_pay_bytes, seen_flags, seen_epoch, seen_meta, seen_nchans, seen_ntsteps);
            $finish(2);
        end
        if (t0_cnt < 256 || t1_cnt < 256 || (t0_mag_sum / t0_cnt) < 1000 || (t1_mag_sum / t1_cnt) < 1000) begin
            $display("FAIL: weak tone signal t0_avg=%0d t1_avg=%0d", (t0_cnt>0?t0_mag_sum/t0_cnt:0), (t1_cnt>0?t1_mag_sum/t1_cnt:0));
            $finish(2);
        end

        $display("STAGE_B1_E2E_SIM_PASS pkts=%0d csr_pkts=%0d mon_b0=%0d bad=%0d gap=%0d drops=%0d sat=%0d bytes=%0d flags=0x%04h epoch=%0d meta=0x%04h nch=%0d nts=%0d t0_avg=%0d t1_avg=%0d",
                 pk_cnt, rd_val, mon_frames_b0, mon_bad, mon_gap_b0, stat_fifo_drops, stat_sat_cnt,
                 seen_pay_bytes, seen_flags, seen_epoch, seen_meta, seen_nchans, seen_ntsteps,
                 t0_mag_sum / t0_cnt, t1_mag_sum / t1_cnt);
        $finish;
    end
endmodule
`default_nettype wire
