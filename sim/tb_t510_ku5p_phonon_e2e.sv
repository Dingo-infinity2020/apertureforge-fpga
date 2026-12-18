`timescale 1ns / 1ps
`default_nettype none

// End-to-End Co-Simulation Testbench:
//   T510 t510_phonon_2line_top (384 MHz RF -> 250 MHz TX, 2 x 128 ch @ 1.000 MS/s)
//     ---> 256-bit ICD v1.2 FAST_IQ AXI-Stream --->
//   KU5P af_phonon_stream_top (250 MHz, 256 ch real-time proj/FIR/trig/coinc -> 0xAF20 events)
module tb_t510_ku5p_phonon_e2e;
    localparam int N_LINES   = 2;
    localparam int N_PER_L   = 128;
    localparam int N_CHANS   = 256;

    // Clocks: rf_clk = 384 MHz (~2.604 ns), tx_clk = 250 MHz (4.000 ns)
    reg rf_clk = 1'b0;
    reg tx_clk = 1'b0;
    always #1.302 rf_clk = ~rf_clk;
    always #2.000 tx_clk = ~tx_clk;

    reg rf_rst     = 1'b1;
    reg rf_rst_req = 1'b1;
    reg tx_rst     = 1'b1;
    reg acq_en     = 1'b0;
    reg tx_enable  = 1'b0;

    // PFB inputs (Line 0 & Line 1)
    reg               s0_pfb_valid = 1'b0;
    reg               s0_pfb_last  = 1'b0;
    reg [6:0]         s0_pfb_q     = 7'd0;
    reg signed [17:0] s0_pfb_re [0:7];
    reg signed [17:0] s0_pfb_im [0:7];

    reg               s1_pfb_valid = 1'b0;
    reg               s1_pfb_last  = 1'b0;
    reg [6:0]         s1_pfb_q     = 7'd0;
    reg signed [17:0] s1_pfb_re [0:7];
    reg signed [17:0] s1_pfb_im [0:7];

    // T510 DDC runtime config
    reg [7:0]  cfg_n_tones    = 8'd128;
    reg [7:0]  cfg_dec_factor = 8'd3;
    reg        cfg_we         = 1'b0;
    reg        cfg_line_sel   = 1'b0;
    reg [6:0]  cfg_tone_sel   = 7'd0;
    reg [9:0]  cfg_bin        = 10'd0;
    reg [23:0] cfg_step       = 24'd0;

    // T510 -> KU5P 256-bit AXI-Stream
    wire [255:0] t510_tdata;
    wire         t510_tlast;
    wire         t510_tvalid;
    wire [15:0]  t510_pbytes;
    wire         t510_tready;

    wire [63:0] stat_l0_pkts, stat_l1_pkts;
    wire [31:0] stat_l0_drops, stat_l1_drops;
    wire [31:0] stat_l0_sat, stat_l1_sat;

    t510_phonon_2line_top #(
        .ROM_DIR      ("rtl/r3_rom"),
        .N_TIME_STEPS (4),
        .OUT_SHIFT    (12)
    ) u_t510 (
        .rf_clk          (rf_clk),
        .rf_rst          (rf_rst),
        .rf_rst_req      (rf_rst_req),
        .acq_en          (acq_en),
        .s0_pfb_valid    (s0_pfb_valid),
        .s0_pfb_last     (s0_pfb_last),
        .s0_pfb_q        (s0_pfb_q),
        .s0_pfb_re       (s0_pfb_re),
        .s0_pfb_im       (s0_pfb_im),
        .s1_pfb_valid    (s1_pfb_valid),
        .s1_pfb_last     (s1_pfb_last),
        .s1_pfb_q        (s1_pfb_q),
        .s1_pfb_re       (s1_pfb_re),
        .s1_pfb_im       (s1_pfb_im),
        .cfg_n_tones     (cfg_n_tones),
        .cfg_dec_factor  (cfg_dec_factor),
        .cfg_we          (cfg_we),
        .cfg_line_sel    (cfg_line_sel),
        .cfg_tone_sel    (cfg_tone_sel),
        .cfg_bin         (cfg_bin),
        .cfg_step        (cfg_step),
        .tx_clk          (tx_clk),
        .tx_rst          (tx_rst),
        .tx_enable       (tx_enable),
        .cfg_epoch       (16'd1),
        .ext_pps_en      (1'b0),
        .ext_pps_in      (1'b0),
        .ext_clk_locked  (1'b1),
        .m_axis_tdata    (t510_tdata),
        .m_axis_tlast    (t510_tlast),
        .m_axis_tvalid   (t510_tvalid),
        .m_payload_bytes (t510_pbytes),
        .m_axis_tready   (t510_tready),
        .stat_l0_pkts    (stat_l0_pkts),
        .stat_l1_pkts    (stat_l1_pkts),
        .stat_l0_drops   (stat_l0_drops),
        .stat_l1_drops   (stat_l1_drops),
        .stat_l0_sat     (stat_l0_sat),
        .stat_l1_sat     (stat_l1_sat)
    );

    // Control frame injection mux into KU5P
    reg         ctrl_mode   = 1'b1;
    reg [255:0] ctrl_tdata  = 256'd0;
    reg         ctrl_tvalid = 1'b0;
    reg         ctrl_tlast  = 1'b0;
    wire        ku5p_s_tready;

    wire [255:0] ku5p_s_tdata  = ctrl_mode ? ctrl_tdata  : t510_tdata;
    wire         ku5p_s_tvalid = ctrl_mode ? ctrl_tvalid : t510_tvalid;
    wire         ku5p_s_tlast  = ctrl_mode ? ctrl_tlast  : t510_tlast;
    assign t510_tready         = ctrl_mode ? 1'b0        : ku5p_s_tready;

    reg          flush_en = 1'b0;
    wire         core_ready;
    wire [255:0] ev_tdata;
    wire         ev_tvalid;
    wire         ev_tlast;
    reg          ev_tready = 1'b1;

    wire [31:0] cnt_in_pkts, cnt_in_samples, cnt_cfg_writes, cnt_bad_pkts;
    wire [31:0] cnt_trig_total, cnt_single_ev, cnt_burst_ev, cnt_glitch_ev;
    wire [31:0] cnt_bursts_total, cnt_dropped_ev;

    af_phonon_dual_stream_top #(
        .N_CHANS_PER_LINE (N_PER_L),
        .N_TAPS           (16)
    ) u_ku5p (
        .clk              (tx_clk),
        .rst              (tx_rst),
        .flush_en         (flush_en),
        .core_ready       (core_ready),
        .s_axis_tdata     (ku5p_s_tdata),
        .s_axis_tvalid    (ku5p_s_tvalid),
        .s_axis_tready    (ku5p_s_tready),
        .s_axis_tlast     (ku5p_s_tlast),
        .m_axis_ev_tdata  (ev_tdata),
        .m_axis_ev_tkeep  (),
        .m_axis_ev_tvalid (ev_tvalid),
        .m_axis_ev_tready (ev_tready),
        .m_axis_ev_tlast  (ev_tlast),
        .cnt_in_pkts      (cnt_in_pkts),
        .cnt_in_samples   (cnt_in_samples),
        .cnt_cfg_writes   (cnt_cfg_writes),
        .cnt_bad_pkts     (cnt_bad_pkts),
        .cnt_sat_samples  (),
        .cnt_triggers     (cnt_trig_total),
        .cnt_ev_single    (cnt_single_ev),
        .cnt_ev_burst     (cnt_burst_ev),
        .cnt_ev_glitch    (cnt_glitch_ev),
        .cnt_bursts       (cnt_bursts_total),
        .cnt_dropped      (cnt_dropped_ev)
    );

    // Event logger
    integer ev_fd;
    integer ev_cnt = 0;
    always @(posedge tx_clk) begin
        if (!tx_rst && ev_tvalid && ev_tready) begin
            $fwrite(ev_fd, "%064x\n", ev_tdata);
            ev_cnt <= ev_cnt + 1;
        end
    end

    // Stimulus files
    integer cfg_fd, ctrl_fd, pfb_fd;
    integer rc;
    integer line_i, tone_i, bin_i, step_i;
    integer n_frames, fr, q_idx, lane_i;
    integer l0_re_v, l0_im_v, l1_re_v, l1_im_v;
    reg [255:0] beat_d;
    integer     beat_l;

    // Compact PFB frame memory (only the 128 active bins/line need non-zero values; rest 0)
    // Stimulus file format for pfb_stim.txt:
    //   Line 1: N_FRAMES (3.000 MSPS frames)
    //   For each frame: 128 lines of: bin_idx l0_re l0_im l1_re l1_im
    reg signed [17:0] frame_l0_re [0:1023];
    reg signed [17:0] frame_l0_im [0:1023];
    reg signed [17:0] frame_l1_re [0:1023];
    reg signed [17:0] frame_l1_im [0:1023];
    integer b_idx;

    initial begin
        for (lane_i = 0; lane_i < 8; lane_i = lane_i + 1) begin
            s0_pfb_re[lane_i] = 18'sd0; s0_pfb_im[lane_i] = 18'sd0;
            s1_pfb_re[lane_i] = 18'sd0; s1_pfb_im[lane_i] = 18'sd0;
        end
        for (b_idx = 0; b_idx < 1024; b_idx = b_idx + 1) begin
            frame_l0_re[b_idx] = 18'sd0; frame_l0_im[b_idx] = 18'sd0;
            frame_l1_re[b_idx] = 18'sd0; frame_l1_im[b_idx] = 18'sd0;
        end

        ev_fd = $fopen("e2e_events_out.hex", "w");

        // Release resets
        repeat (20) @(posedge rf_clk);
        rf_rst     = 1'b0;
        rf_rst_req = 1'b0;
        repeat (10) @(posedge tx_clk);
        tx_rst     = 1'b0;

        // Wait for T510 history clear sweep (512 rf_clks) and KU5P core_ready
        repeat (550) @(posedge rf_clk);
        wait (core_ready == 1'b1);
        @(posedge tx_clk);

        // 1. Load T510 DDC per-resonator bin & NCO step table
        cfg_fd = $fopen("t510_ddc_cfg.txt", "r");
        while (!$feof(cfg_fd)) begin
            rc = $fscanf(cfg_fd, "%d %d %d %d\n", line_i, tone_i, bin_i, step_i);
            if (rc == 4) begin
                @(posedge rf_clk);
                cfg_we       <= 1'b1;
                cfg_line_sel <= line_i[0];
                cfg_tone_sel <= tone_i[6:0];
                cfg_bin      <= bin_i[9:0];
                cfg_step     <= step_i[23:0];
            end
        end
        @(posedge rf_clk);
        cfg_we <= 1'b0;
        $fclose(cfg_fd);

        // 2. Send KU5P online UDP control frames (0xC002 FIR, 0xC003 coinc, 0xC001 256-ch cal)
        ctrl_fd = $fopen("ku5p_ctrl_beats.hex", "r");
        while (!$feof(ctrl_fd)) begin
            rc = $fscanf(ctrl_fd, "%h %d\n", beat_d, beat_l);
            if (rc == 2) begin
                @(posedge tx_clk);
                ctrl_tdata  <= beat_d;
                ctrl_tlast  <= beat_l[0];
                ctrl_tvalid <= 1'b1;
                @(posedge tx_clk);
                while (!ku5p_s_tready) @(posedge tx_clk);
                ctrl_tvalid <= 1'b0;
            end
        end
        $fclose(ctrl_fd);

        // Switch KU5P ingress to live T510 FAST_IQ stream
        repeat (10) @(posedge tx_clk);
        ctrl_mode <= 1'b0;
        tx_enable <= 1'b1;
        repeat (10) @(posedge rf_clk);
        acq_en    <= 1'b1;

        // 3. Stream 3.000 MSPS coarse PFB frames into T510 (128 rf_clks/frame)
        pfb_fd = $fopen("t510_pfb_stim.txt", "r");
        rc = $fscanf(pfb_fd, "%d\n", n_frames);
        for (fr = 0; fr < n_frames; fr = fr + 1) begin
            for (tone_i = 0; tone_i < 128; tone_i = tone_i + 1) begin
                rc = $fscanf(pfb_fd, "%d %d %d %d %d\n", bin_i, l0_re_v, l0_im_v, l1_re_v, l1_im_v);
                frame_l0_re[bin_i] = l0_re_v[17:0];
                frame_l0_im[bin_i] = l0_im_v[17:0];
                frame_l1_re[bin_i] = l1_re_v[17:0];
                frame_l1_im[bin_i] = l1_im_v[17:0];
            end
            for (q_idx = 0; q_idx < 128; q_idx = q_idx + 1) begin
                @(posedge rf_clk);
                s0_pfb_valid <= 1'b1;
                s0_pfb_last  <= (q_idx == 127);
                s0_pfb_q     <= q_idx[6:0];
                s1_pfb_valid <= 1'b1;
                s1_pfb_last  <= (q_idx == 127);
                s1_pfb_q     <= q_idx[6:0];
                s0_pfb_re[0] <= frame_l0_re[q_idx*8 + 0]; s0_pfb_im[0] <= frame_l0_im[q_idx*8 + 0];
                s0_pfb_re[1] <= frame_l0_re[q_idx*8 + 1]; s0_pfb_im[1] <= frame_l0_im[q_idx*8 + 1];
                s0_pfb_re[2] <= frame_l0_re[q_idx*8 + 2]; s0_pfb_im[2] <= frame_l0_im[q_idx*8 + 2];
                s0_pfb_re[3] <= frame_l0_re[q_idx*8 + 3]; s0_pfb_im[3] <= frame_l0_im[q_idx*8 + 3];
                s0_pfb_re[4] <= frame_l0_re[q_idx*8 + 4]; s0_pfb_im[4] <= frame_l0_im[q_idx*8 + 4];
                s0_pfb_re[5] <= frame_l0_re[q_idx*8 + 5]; s0_pfb_im[5] <= frame_l0_im[q_idx*8 + 5];
                s0_pfb_re[6] <= frame_l0_re[q_idx*8 + 6]; s0_pfb_im[6] <= frame_l0_im[q_idx*8 + 6];
                s0_pfb_re[7] <= frame_l0_re[q_idx*8 + 7]; s0_pfb_im[7] <= frame_l0_im[q_idx*8 + 7];
                s1_pfb_re[0] <= frame_l1_re[q_idx*8 + 0]; s1_pfb_im[0] <= frame_l1_im[q_idx*8 + 0];
                s1_pfb_re[1] <= frame_l1_re[q_idx*8 + 1]; s1_pfb_im[1] <= frame_l1_im[q_idx*8 + 1];
                s1_pfb_re[2] <= frame_l1_re[q_idx*8 + 2]; s1_pfb_im[2] <= frame_l1_im[q_idx*8 + 2];
                s1_pfb_re[3] <= frame_l1_re[q_idx*8 + 3]; s1_pfb_im[3] <= frame_l1_im[q_idx*8 + 3];
                s1_pfb_re[4] <= frame_l1_re[q_idx*8 + 4]; s1_pfb_im[4] <= frame_l1_im[q_idx*8 + 4];
                s1_pfb_re[5] <= frame_l1_re[q_idx*8 + 5]; s1_pfb_im[5] <= frame_l1_im[q_idx*8 + 5];
                s1_pfb_re[6] <= frame_l1_re[q_idx*8 + 6]; s1_pfb_im[6] <= frame_l1_im[q_idx*8 + 6];
                s1_pfb_re[7] <= frame_l1_re[q_idx*8 + 7]; s1_pfb_im[7] <= frame_l1_im[q_idx*8 + 7];
            end
        end
        @(posedge rf_clk);
        s0_pfb_valid <= 1'b0;
        s0_pfb_last  <= 1'b0;
        s1_pfb_valid <= 1'b0;
        s1_pfb_last  <= 1'b0;
        $fclose(pfb_fd);

        // Drain T510 -> KU5P pipeline and flush coincidence buffer
        repeat (4000) @(posedge tx_clk);
        flush_en <= 1'b1;
        repeat (500) @(posedge tx_clk);
        flush_en <= 1'b0;
        repeat (100) @(posedge tx_clk);

        $display("E2E_SUMMARY l0_pkts=%0d l1_pkts=%0d l0_drops=%0d l1_drops=%0d l0_sat=%0d l1_sat=%0d ku5p_pkts=%0d ku5p_samples=%0d ku5p_cfg=%0d ku5p_bad=%0d trig=%0d single=%0d burst=%0d glitch=%0d bursts=%0d dropped=%0d rx_ev=%0d",
                 stat_l0_pkts, stat_l1_pkts, stat_l0_drops, stat_l1_drops, stat_l0_sat, stat_l1_sat,
                 cnt_in_pkts, cnt_in_samples, cnt_cfg_writes, cnt_bad_pkts,
                 cnt_trig_total, cnt_single_ev, cnt_burst_ev, cnt_glitch_ev,
                 cnt_bursts_total, cnt_dropped_ev, ev_cnt);

        $fclose(ev_fd);
        $finish;
    end
endmodule
`default_nettype wire
