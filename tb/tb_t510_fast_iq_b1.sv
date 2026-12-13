`timescale 1ns / 1ps
`default_nettype none
// Stage B1 xsim Verification:
//   1. Causal 32-tap fixed-point FIR impulse response (exact bit-level match)
//   2. 1.000 MS/s (dec=3) passband gain vs 750 kHz out-of-band alias rejection (>70 dB)
//   3. End-to-end t510_ddc_fast4 -> t510_fast_iq_packer (n_tones=4 & n_tones=1) with backpressure
//   4. Legacy af_r5_array_tod_mon explicit rejection of Stage B flags=0x0004 packets
module tb_t510_fast_iq_b1;
    localparam real RF_HALF_NS = 1.302; // ~384 MHz
    localparam real TX_HALF_NS = 1.551; // ~322.265625 MHz

    reg rf_clk = 1'b0;
    reg tx_clk = 1'b0;
    always #RF_HALF_NS rf_clk = ~rf_clk;
    always #TX_HALF_NS tx_clk = ~tx_clk;

    reg rf_rst = 1'b1;
    reg tx_rst = 1'b1;
    reg acq_en = 1'b0;
    reg tx_en  = 1'b0;

    // PFB stimulus
    reg                 s_pfb_valid = 1'b0;
    reg                 s_pfb_last  = 1'b0;
    reg [6:0]           s_pfb_q     = 7'd0;
    reg signed [17:0]   s_pfb_re [0:7];
    reg signed [17:0]   s_pfb_im [0:7];

    // DDC config
    reg [2:0]  cfg_n_tones    = 3'd4;
    reg [7:0]  cfg_dec_factor = 8'd3;
    reg        cfg_we         = 1'b0;
    reg [1:0]  cfg_tone_sel   = 2'd0;
    reg [9:0]  cfg_bin        = 10'd0;
    reg [23:0] cfg_step       = 24'd0;

    // DDC outputs
    wire               fast_valid;
    wire               fast_last;
    wire [1:0]         fast_tone_id;
    wire signed [31:0] fast_i;
    wire signed [31:0] fast_q;
    wire [63:0]        fast_sample_idx;
    wire [2:0]         fast_n_tones;
    wire [31:0]        stat_sat_cnt;

    t510_ddc_fast4 #(
        .ROM_DIR  ("rtl/r3_rom"),
        .N_TAPS   (32),
        .OUT_SHIFT(12)
    ) dut_ddc (
        .clk              (rf_clk),
        .rst              (rf_rst),
        .acq_en           (acq_en),
        .s_pfb_valid      (s_pfb_valid),
        .s_pfb_last       (s_pfb_last),
        .s_pfb_q          (s_pfb_q),
        .s_pfb_re         (s_pfb_re),
        .s_pfb_im         (s_pfb_im),
        .cfg_n_tones      (cfg_n_tones),
        .cfg_dec_factor   (cfg_dec_factor),
        .cfg_we           (cfg_we),
        .cfg_tone_sel     (cfg_tone_sel),
        .cfg_bin          (cfg_bin),
        .cfg_step         (cfg_step),
        .m_fast_valid     (fast_valid),
        .m_fast_last      (fast_last),
        .m_fast_tone_id   (fast_tone_id),
        .m_fast_i         (fast_i),
        .m_fast_q         (fast_q),
        .m_fast_sample_idx(fast_sample_idx),
        .m_fast_n_tones   (fast_n_tones),
        .stat_sat_cnt     (stat_sat_cnt)
    );

    // Packer outputs
    wire [511:0] m_axis_tdata;
    wire [63:0]  m_axis_tkeep;
    wire         m_axis_tlast;
    wire         m_axis_tvalid;
    wire [15:0]  m_payload_bytes;
    reg          bp_ready = 1'b1;
    wire         m_axis_tready;
    wire [63:0]  stat_tx_packets;
    wire [31:0]  stat_fifo_drops;
    wire [31:0]  stat_pps_sec;

    t510_fast_iq_packer #(
        .STREAM_ID   (16'h0000),
        .N_TIME_STEPS(128)
    ) dut_packer (
        .rf_clk           (rf_clk),
        .rf_rst           (rf_rst),
        .rf_rst_req       (rf_rst),
        .s_fast_valid     (fast_valid),
        .s_fast_last      (fast_last),
        .s_fast_tone_id   (fast_tone_id),
        .s_fast_i         (fast_i),
        .s_fast_q         (fast_q),
        .s_fast_sample_idx(fast_sample_idx),
        .s_fast_n_tones   (fast_n_tones),
        .tx_clk           (tx_clk),
        .tx_rst           (tx_rst),
        .enable           (tx_en),
        .cfg_epoch        (16'h00B1),
        .cfg_dec_factor   (cfg_dec_factor),
        .cfg_rf_ch        (8'd0),
        .ext_pps_en       (1'b0),
        .ext_pps_in       (1'b0),
        .ext_clk_locked   (1'b1),
        .m_axis_tdata     (m_axis_tdata),
        .m_axis_tkeep     (m_axis_tkeep),
        .m_axis_tlast     (m_axis_tlast),
        .m_axis_tvalid    (m_axis_tvalid),
        .m_payload_bytes  (m_payload_bytes),
        .m_axis_tready    (m_axis_tready),
        .stat_tx_packets  (stat_tx_packets),
        .stat_fifo_drops  (stat_fifo_drops),
        .stat_pps_sec     (stat_pps_sec)
    );

    // Downsize 512b -> 256b into legacy af_r5_array_tod_mon to verify explicit rejection
    reg         mon_hi_pend = 1'b0;
    assign m_axis_tready = !mon_hi_pend && bp_ready;
    reg [255:0] mon_hi_data = 256'd0;
    reg [31:0]  mon_hi_keep = 32'd0;
    reg         mon_hi_last = 1'b0;
    wire [255:0] mon_tdata  = mon_hi_pend ? mon_hi_data : m_axis_tdata[255:0];
    wire [31:0]  mon_tkeep  = mon_hi_pend ? mon_hi_keep : m_axis_tkeep[31:0];
    wire         mon_tlast  = mon_hi_pend ? mon_hi_last : (m_axis_tlast && !m_axis_tkeep[32]);
    wire         mon_tvalid = mon_hi_pend ? 1'b1 : (m_axis_tvalid && m_axis_tready);

    always_ff @(posedge tx_clk) begin
        if (tx_rst) begin
            mon_hi_pend <= 1'b0;
        end else if (mon_hi_pend) begin
            mon_hi_pend <= 1'b0;
        end else if (m_axis_tvalid && m_axis_tready && m_axis_tkeep[32]) begin
            mon_hi_pend <= 1'b1;
            mon_hi_data <= m_axis_tdata[511:256];
            mon_hi_keep <= m_axis_tkeep[63:32];
            mon_hi_last <= m_axis_tlast;
        end
    end

    wire [31:0] mon_frames_b0, mon_frames_b1, mon_gap_b0, mon_gap_b1, mon_bad_frames;
    wire [15:0] mon_active_mask;
    wire [31:0] mon_last_pps;

    wire [31:0] dmon_frames_b0, dmon_frames_b1, dmon_gap_b0, dmon_gap_b1, dmon_bad_frames;
    wire [15:0] dmon_active_mask;
    wire [31:0] dmon_last_pps;

    af_r5_array_tod_mon #(.ENABLE_FAST_IQ(1'b1)) u_dual_mon (
        .clk                (tx_clk),
        .rst                (tx_rst),
        .s_axis_tdata       (mon_tdata),
        .s_axis_tkeep       (mon_tkeep),
        .s_axis_tlast       (mon_tlast),
        .s_axis_tvalid      (mon_tvalid),
        .s_axis_tready      (1'b1),
        .stat_frames_b0     (dmon_frames_b0),
        .stat_frames_b1     (dmon_frames_b1),
        .stat_seq_gap_b0    (dmon_gap_b0),
        .stat_seq_gap_b1    (dmon_gap_b1),
        .stat_bad_frames    (dmon_bad_frames),
        .stat_active_rf_mask(dmon_active_mask),
        .stat_last_pps_sec  (dmon_last_pps)
    );

    af_r5_array_tod_mon #(.ENABLE_FAST_IQ(1'b0)) u_legacy_mon (
        .clk                (tx_clk),
        .rst                (tx_rst),
        .s_axis_tdata       (mon_tdata),
        .s_axis_tkeep       (mon_tkeep),
        .s_axis_tlast       (mon_tlast),
        .s_axis_tvalid      (mon_tvalid),
        .s_axis_tready      (1'b1),
        .stat_frames_b0     (mon_frames_b0),
        .stat_frames_b1     (mon_frames_b1),
        .stat_seq_gap_b0    (mon_gap_b0),
        .stat_seq_gap_b1    (mon_gap_b1),
        .stat_bad_frames    (mon_bad_frames),
        .stat_active_rf_mask(mon_active_mask),
        .stat_last_pps_sec  (mon_last_pps)
    );

    // Reference FIR coefficients loaded from the same .mem file
    reg signed [15:0] ref_coeff [0:31];
    initial $readmemh("rtl/r3_rom/ddc_fast32_490khz.mem", ref_coeff);

    // Helper task: send one 128-clock PFB frame with per-tone values at bins 10, 21, 500, 1023
    task automatic send_pfb_frame(
        input signed [17:0] r0, input signed [17:0] i0,
        input signed [17:0] r1, input signed [17:0] i1,
        input signed [17:0] r2, input signed [17:0] i2,
        input signed [17:0] r3, input signed [17:0] i3
    );
        integer q, l;
        begin
            for (q = 0; q < 128; q = q + 1) begin
                @(posedge rf_clk);
                s_pfb_valid <= 1'b1;
                s_pfb_last  <= (q == 127);
                s_pfb_q     <= q[6:0];
                for (l = 0; l < 8; l = l + 1) begin
                    s_pfb_re[l] <= 18'sd0;
                    s_pfb_im[l] <= 18'sd0;
                end
                if (q == 1)   begin s_pfb_re[2] <= r0; s_pfb_im[2] <= i0; end // bin 10
                if (q == 2)   begin s_pfb_re[5] <= r1; s_pfb_im[5] <= i1; end // bin 21
                if (q == 62)  begin s_pfb_re[4] <= r2; s_pfb_im[4] <= i2; end // bin 500
                if (q == 127) begin s_pfb_re[7] <= r3; s_pfb_im[7] <= i3; end // bin 1023 (last beat!)
            end
            @(posedge rf_clk);
            s_pfb_valid <= 1'b0;
            s_pfb_last  <= 1'b0;
        end
    endtask

    // Packet monitor in tx_clk
    integer rx_pkts = 0;
    integer rx_beats = 0;
    integer rx_bytes = 0;
    integer errors = 0;
    integer pkt_errors = 0;
    reg [255:0] last_hdr;
    reg [31:0]  exp_seq = 32'd0;
    reg [63:0]  exp_sidx = 64'd0;
    reg         have_first_pkt = 1'b0;

    // Backpressure pattern generator (never backpressure when mon_hi_pend is high so 256b downsizer stays 1:1)
    reg [7:0] bp_lfsr = 8'h5A;
    always_ff @(posedge tx_clk) begin
        if (tx_rst) begin
            bp_ready      <= 1'b1;
            bp_lfsr       <= 8'h5A;
        end else begin
            bp_lfsr <= {bp_lfsr[6:0], bp_lfsr[7] ^ bp_lfsr[5] ^ bp_lfsr[4] ^ bp_lfsr[3]};
            // Ensure downsizer has 1 idle cycle between 512b beats when splitting 512->256
            bp_ready <= (bp_lfsr[1:0] != 2'b00);
        end
    end

    always_ff @(posedge tx_clk) begin
        if (tx_rst) begin
            rx_pkts        <= 0;
            rx_beats       <= 0;
            rx_bytes       <= 0;
            exp_seq        <= 32'd0;
            exp_sidx       <= 64'd0;
            have_first_pkt <= 1'b0;
        end else if (m_axis_tvalid && m_axis_tready) begin
            integer beat_bytes;
            beat_bytes = (m_axis_tkeep == 64'hFFFF_FFFF_FFFF_FFFF) ? 64 :
                         (m_axis_tkeep == 64'h0000_0000_FFFF_FFFF) ? 32 : -1;
            if (beat_bytes < 0) begin
                $display("ERROR: unexpected tkeep=%h", m_axis_tkeep);
                pkt_errors <= pkt_errors + 1;
            end
            if (rx_beats == 0) begin
                last_hdr <= m_axis_tdata[255:0];
            end
            if (m_axis_tlast) begin
                logic [15:0] h_flags, h_nch, h_ntsteps, h_fmt, h_epoch;
                logic [31:0] h_seq;
                logic [63:0] h_sidx;
                integer total_b, exp_b;
                total_b   = rx_bytes + beat_bytes;
                h_flags   = last_hdr[31:16];
                h_seq     = last_hdr[63:32];
                h_sidx    = last_hdr[127:64];
                h_epoch   = last_hdr[143:128];
                h_nch     = last_hdr[175:160];
                h_ntsteps = last_hdr[191:176];
                h_fmt     = last_hdr[207:192];
                exp_b     = 32 + h_nch * h_ntsteps * 8;
                if (h_flags[3:0] !== 4'h4 || h_ntsteps !== 16'd128 || h_fmt !== 16'd2 || h_epoch !== 16'h00B1) begin
                    $display("ERROR: bad FAST_IQ hdr flags=%h nch=%0d ntsteps=%0d fmt=%0d epoch=%h",
                             h_flags, h_nch, h_ntsteps, h_fmt, h_epoch);
                    pkt_errors <= pkt_errors + 1;
                end
                if (total_b !== exp_b) begin
                    $display("ERROR: pkt %0d bytes=%0d expected=%0d (nch=%0d)", rx_pkts, total_b, exp_b, h_nch);
                    pkt_errors <= pkt_errors + 1;
                end
                if (h_seq !== exp_seq) begin
                    $display("ERROR: pkt %0d seq=%0d expected=%0d", rx_pkts, h_seq, exp_seq);
                    pkt_errors <= pkt_errors + 1;
                end
                if (have_first_pkt && (h_sidx !== exp_sidx)) begin
                    $display("ERROR: pkt %0d sidx=%0d expected=%0d", rx_pkts, h_sidx, exp_sidx);
                    pkt_errors <= pkt_errors + 1;
                end
                $display("PKT_OK idx=%0d seq=%0d sidx=%0d nch=%0d bytes=%0d flags=0x%04h",
                         rx_pkts, h_seq, h_sidx, h_nch, total_b, h_flags);
                rx_pkts        <= rx_pkts + 1;
                exp_seq        <= h_seq + 32'd1;
                exp_sidx       <= h_sidx + 64'd128;
                have_first_pkt <= 1'b1;
                rx_beats       <= 0;
                rx_bytes       <= 0;
            end else begin
                rx_beats <= rx_beats + 1;
                rx_bytes <= rx_bytes + beat_bytes;
            end
        end
    end

    // Capture DDC outputs for Test 1 (impulse) and Test 2 (alias rejection)
    integer imp_idx = 0;
    integer imp_errs = 0;
    reg     check_impulse = 1'b0;
    reg     check_alias   = 1'b0;
    real    dc_sum_sq     = 0.0;
    real    alias_sum_sq  = 0.0;
    integer alias_cnt     = 0;

    always_ff @(posedge rf_clk) begin
        if (fast_valid) begin
            if (check_impulse && fast_tone_id == 2'd0 && imp_idx < 32) begin
                // Input impulse = 16384; NCO cos(0)=32767 -> mix_i = (16384*32767)>>>15 = 16383
                // Expected rounded output at OUT_SHIFT=12: round(16383 * ref_coeff[imp_idx] / 4096)
                longint prod, biased, exp_v, diff;
                prod   = longint'(16383) * longint'(ref_coeff[imp_idx]);
                biased = prod + ((prod < 0) ? 2047 : 2048);
                exp_v  = biased >>> 12;
                diff   = longint'(fast_i) - exp_v;
                if (diff != 0 || fast_q != 0) begin
                    $display("IMP_ERR tap=%0d got=(%0d,%0d) exp=(%0d,0)", imp_idx, fast_i, fast_q, exp_v);
                    imp_errs = imp_errs + 1;
                end
                imp_idx = imp_idx + 1;
            end
            if (check_alias) begin
                if (fast_tone_id == 2'd0) begin
                    dc_sum_sq = dc_sum_sq + real'(fast_i)*real'(fast_i) + real'(fast_q)*real'(fast_q);
                end else if (fast_tone_id == 2'd1) begin
                    alias_sum_sq = alias_sum_sq + real'(fast_i)*real'(fast_i) + real'(fast_q)*real'(fast_q);
                    alias_cnt = alias_cnt + 1;
                end
            end
        end
    end

    integer n;
    real alias_rej_db;

    initial begin
        for (int l = 0; l < 8; l = l + 1) begin
            s_pfb_re[l] = 18'sd0;
            s_pfb_im[l] = 18'sd0;
        end

        // Release resets
        repeat (20) @(posedge rf_clk);
        rf_rst <= 1'b0;
        tx_rst <= 1'b0;
        repeat (40) @(posedge rf_clk); // allow 32-cycle history clear to complete

        // Configure 4 tones: bins 10, 21, 500, 1023 (all nco_step=0 for exact filter test)
        cfg_we <= 1'b1;
        cfg_tone_sel <= 2'd0; cfg_bin <= 10'd10;   cfg_step <= 24'd0; @(posedge rf_clk);
        cfg_tone_sel <= 2'd1; cfg_bin <= 10'd21;   cfg_step <= 24'd0; @(posedge rf_clk);
        cfg_tone_sel <= 2'd2; cfg_bin <= 10'd500;  cfg_step <= 24'd0; @(posedge rf_clk);
        cfg_tone_sel <= 2'd3; cfg_bin <= 10'd1023; cfg_step <= 24'd0; @(posedge rf_clk);
        cfg_we <= 1'b0;
        @(posedge rf_clk);

        // ---------------------------------------------------------------------
        // TEST 1: Causal 32-tap FIR impulse response (dec=1, n_tones=1)
        // ---------------------------------------------------------------------
        cfg_dec_factor <= 8'd1;
        cfg_n_tones    <= 3'd1;
        acq_en         <= 1'b1;
        check_impulse  <= 1'b1;
        send_pfb_frame(18'sd16384, 18'sd0, 18'sd0, 18'sd0, 18'sd0, 18'sd0, 18'sd0, 18'sd0);
        for (n = 0; n < 35; n = n + 1) begin
            send_pfb_frame(18'sd0, 18'sd0, 18'sd0, 18'sd0, 18'sd0, 18'sd0, 18'sd0, 18'sd0);
        end
        repeat (80) @(posedge rf_clk);
        check_impulse <= 1'b0;
        if (imp_idx != 32 || imp_errs != 0) begin
            $display("ERROR: TEST 1 impulse failed imp_idx=%0d imp_errs=%0d", imp_idx, imp_errs);
            errors = errors + 1;
        end else begin
            $display("TEST1_IMPULSE_EXACT_PASS taps=32 errs=0");
        end

        // Reset before Test 2 & 3
        acq_en <= 1'b0;
        rf_rst <= 1'b1;
        tx_rst <= 1'b1;
        repeat (20) @(posedge rf_clk);
        rf_rst <= 1'b0;
        tx_rst <= 1'b0;
        repeat (40) @(posedge rf_clk);

        // ---------------------------------------------------------------------
        // TEST 2 & 3: dec=3 (1.000 MS/s), n_tones=4 (2 packets = 256 epochs = 768 PFB frames)
        //   Tone 0 (bin 10):   DC in-band (+32768)
        //   Tone 1 (bin 21):   750 kHz out-of-band alias (+32768 * exp(j*pi/2*n))
        //   Tone 2 (bin 500):  DC (-16384)
        //   Tone 3 (bin 1023): DC (+8192) on final PFB beat q=127!
        // ---------------------------------------------------------------------
        cfg_dec_factor <= 8'd3;
        cfg_n_tones    <= 3'd4;
        acq_en         <= 1'b1;
        tx_en          <= 1'b1;

        for (n = 0; n < 768; n = n + 1) begin
            logic signed [17:0] a_re, a_im;
            case (n & 3)
                0: begin a_re =  18'sd32768; a_im =  18'sd0;     end
                1: begin a_re =  18'sd0;     a_im =  18'sd32768; end
                2: begin a_re = -18'sd32768; a_im =  18'sd0;     end
                3: begin a_re =  18'sd0;     a_im = -18'sd32768; end
            endcase
            if (n == 48) check_alias <= 1'b1; // after 32-tap FIR settles
            send_pfb_frame(18'sd32768, 18'sd0, a_re, a_im, -18'sd16384, 18'sd0, 18'sd8192, 18'sd0);
        end
        check_alias <= 1'b0;

        // Switch dynamically to n_tones=1 for 1 more packet (128 epochs = 384 PFB frames)
        cfg_n_tones <= 3'd1;
        for (n = 0; n < 384; n = n + 1) begin
            send_pfb_frame(18'sd16384, 18'sd0, 18'sd0, 18'sd0, 18'sd0, 18'sd0, 18'sd0, 18'sd0);
        end

        // Wait for all 3 packets to drain through tx_clk under backpressure
        repeat (1000) @(posedge tx_clk);

        alias_rej_db = 10.0 * $log10((dc_sum_sq + 1e-12) / (alias_sum_sq + 1e-12));
        $display("TEST2_ALIAS_REJ_750KHZ db=%0.2f samples=%0d", alias_rej_db, alias_cnt);
        if (alias_rej_db < 70.0) begin
            $display("ERROR: alias rejection %.2f dB < 70.0 dB", alias_rej_db);
            errors = errors + 1;
        end

        if (rx_pkts != 3 || stat_tx_packets != 64'd3 || stat_fifo_drops != 32'd0 || stat_sat_cnt != 32'd0) begin
            $display("ERROR: pkt/stat mismatch rx_pkts=%0d tx_pkts=%0d drops=%0d sat=%0d",
                     rx_pkts, stat_tx_packets, stat_fifo_drops, stat_sat_cnt);
            errors = errors + 1;
        end

        // Verify legacy Stage A monitor explicitly rejected all 3 Stage B packets
        if (mon_frames_b0 != 32'd0 || mon_bad_frames != 32'd3) begin
            $display("ERROR: legacy monitor failed to reject Stage B: frames_b0=%0d bad=%0d",
                     mon_frames_b0, mon_bad_frames);
            errors = errors + 1;
        end else begin
            $display("TEST4_LEGACY_MON_REJECT_PASS frames_b0=%0d bad_frames=%0d",
                     mon_frames_b0, mon_bad_frames);
        end
        if (dmon_frames_b0 != 32'd3 || dmon_bad_frames != 32'd0 || dmon_gap_b0 != 32'd0) begin
            $display("ERROR: dual-mode monitor failed Stage B: frames_b0=%0d bad=%0d gap=%0d",
                     dmon_frames_b0, dmon_bad_frames, dmon_gap_b0);
            errors = errors + 1;
        end else begin
            $display("TEST5_DUAL_MON_ACCEPT_PASS frames_b0=%0d bad_frames=%0d gap=%0d",
                     dmon_frames_b0, dmon_bad_frames, dmon_gap_b0);
        end

        if (errors + pkt_errors == 0) begin
            $display("STAGE_B1_SIM_PASS pkts=%0d drops=0 sat=0 alias_rej_db=%0.2f legacy_rejected=%0d",
                     rx_pkts, alias_rej_db, mon_bad_frames);
        end else begin
            $display("STAGE_B1_SIM_FAIL errors=%0d pkt_errors=%0d", errors, pkt_errors);
            $fatal(1);
        end
        $finish;
    end
endmodule
`default_nettype wire
