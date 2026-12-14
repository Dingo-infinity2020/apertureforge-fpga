`timescale 1ns / 1ps
`default_nettype none

module tb_a_recovery_start;
    localparam string ROM_DIR = "rtl/r3_rom";

    // Clocks & resets
    reg s_axi_aclk    = 1'b0; // 100 MHz (10 ns)
    reg s_axi_aresetn = 1'b0;
    reg rf_clk_raw    = 1'b0; // 384 MHz (~2.604 ns, use 2.6 ns)
    reg rf_rstn       = 1'b0;
    reg tx_clk        = 1'b0; // 322.265625 MHz (~3.103 ns, use 3.1 ns)
    reg dp_reset      = 1'b1;

    always #5.000 s_axi_aclk = ~s_axi_aclk;
    always #1.302 rf_clk_raw = ~rf_clk_raw;
    always #1.551 tx_clk     = ~tx_clk;

    wire rf_clk = rf_clk_raw;

    // AXI4-Lite Master signals
    reg  [18:0] s_axi_awaddr  = 19'd0;
    reg         s_axi_awvalid = 1'b0;
    wire        s_axi_awready;
    reg  [31:0] s_axi_wdata   = 32'd0;
    reg  [3:0]  s_axi_wstrb   = 4'hF;
    reg         s_axi_wvalid  = 1'b0;
    wire        s_axi_wready;
    wire [1:0]  s_axi_bresp;
    wire        s_axi_bvalid;
    reg         s_axi_bready  = 1'b0;
    reg  [18:0] s_axi_araddr  = 19'd0;
    reg         s_axi_arvalid = 1'b0;
    wire        s_axi_arready;
    wire [31:0] s_axi_rdata;
    wire [1:0]  s_axi_rresp;
    wire        s_axi_rvalid;
    reg         s_axi_rready  = 1'b0;

    // Engine <-> DSP / Mux signals
    wire [255:0] m_dac0_tdata, m_dac1_tdata;
    wire         m_dac0_tvalid, m_dac1_tvalid;
    reg  [127:0] adc_tdata  [0:7];
    reg  [7:0]   adc_tvalid = 8'h00;

    wire         rf_clk_out, rf_rstn_out;
    wire [127:0] adc0_tdata_eng, adc1_tdata_eng;
    wire         adc0_tvalid_eng, adc1_tvalid_eng;
    wire         r3_tx_en_axi, r3_dsp_rst_rf;
    wire [15:0]  r3_cfg_epoch_axi;
    wire [7:0]   r4_ch_mask_axi;
    wire         r4_ext_pps_en_axi, r4_ext_clk_lock_axi, r4_dst_ku5p_axi;
    wire         cfg_we_rf;
    wire [3:0]   cfg_ch_sel_rf;
    wire [2:0]   cfg_lane_rf;
    wire [6:0]   cfg_slot_rf;
    wire [9:0]   cfg_bin_rf;
    wire [23:0]  cfg_step_rf;

    wire [63:0]  stat_r4_tx_packets;
    wire [31:0]  stat_r4_fifo_drops, stat_r4_pps_sec;

    t510_rfdc_r4_engine #(
        .WINDOW_CYCLES(1000)
    ) u_eng (
        .s_axi_aclk          (s_axi_aclk),
        .s_axi_aresetn       (s_axi_aresetn),
        .s_axi_awaddr        (s_axi_awaddr),
        .s_axi_awvalid       (s_axi_awvalid),
        .s_axi_awready       (s_axi_awready),
        .s_axi_wdata         (s_axi_wdata),
        .s_axi_wstrb         (s_axi_wstrb),
        .s_axi_wvalid        (s_axi_wvalid),
        .s_axi_wready        (s_axi_wready),
        .s_axi_bresp         (s_axi_bresp),
        .s_axi_bvalid        (s_axi_bvalid),
        .s_axi_bready        (s_axi_bready),
        .s_axi_araddr        (s_axi_araddr),
        .s_axi_arvalid       (s_axi_arvalid),
        .s_axi_arready       (s_axi_arready),
        .s_axi_rdata         (s_axi_rdata),
        .s_axi_rresp         (s_axi_rresp),
        .s_axi_rvalid        (s_axi_rvalid),
        .s_axi_rready        (s_axi_rready),
        .rf_clk              (rf_clk),
        .rf_rstn             (rf_rstn),
        .m_dac0_tdata        (m_dac0_tdata),
        .m_dac0_tvalid       (m_dac0_tvalid),
        .m_dac0_tready       (1'b1),
        .m_dac1_tdata        (m_dac1_tdata),
        .m_dac1_tvalid       (m_dac1_tvalid),
        .m_dac1_tready       (1'b1),
        .s_adc0_tdata        (adc_tdata[0]),
        .s_adc0_tvalid       (adc_tvalid[0]),
        .s_adc0_tready       (),
        .s_adc1_tdata        (adc_tdata[1]),
        .s_adc1_tvalid       (adc_tvalid[1]),
        .s_adc1_tready       (),
        .rf_clk_out          (rf_clk_out),
        .rf_rstn_out         (rf_rstn_out),
        .adc0_tdata_out      (adc0_tdata_eng),
        .adc0_tvalid_out     (adc0_tvalid_eng),
        .adc1_tdata_out      (adc1_tdata_eng),
        .adc1_tvalid_out     (adc1_tvalid_eng),
        .r3_tx_en_out        (r3_tx_en_axi),
        .r3_dsp_rst_out      (r3_dsp_rst_rf),
        .r3_cfg_epoch_out    (r3_cfg_epoch_axi),
        .r4_ch_mask_out      (r4_ch_mask_axi),
        .r4_ext_pps_en_out   (r4_ext_pps_en_axi),
        .r4_ext_clk_lock_out (r4_ext_clk_lock_axi),
        .r4_dst_ku5p_out     (r4_dst_ku5p_axi),
        .cfg_we_out          (cfg_we_rf),
        .cfg_ch_sel_out      (cfg_ch_sel_rf),
        .cfg_lane_out        (cfg_lane_rf),
        .cfg_slot_out        (cfg_slot_rf),
        .cfg_bin_out         (cfg_bin_rf),
        .cfg_step_out        (cfg_step_rf),
        .r3_tx_pkts_in       (stat_r4_tx_packets[31:0]),
        .r3_fifo_drops_in    (stat_r4_fifo_drops),
        .cmac_stat_in        (32'h0000_0007),
        .cmac_tx_udp_in      (stat_r4_tx_packets[31:0]),
        .r4_pps_sec_in       (stat_r4_pps_sec),
        .led_dac_active      (),
        .led_cap_done        ()
    );

    // Exact clock-gate, reset, relay, and 8-ch DSP structure from t510_board_r4_top.sv
    wire dsp_rst_rf = (!rf_rstn) || r3_dsp_rst_rf;

    reg [7:0] ch_mask_rf_m1 = 8'h00, ch_mask_rf = 8'h00;
    reg       tx_en_rf_m1   = 1'b0,  tx_en_rf   = 1'b0;
    always @(posedge rf_clk) begin
        if (!rf_rstn) begin
            ch_mask_rf_m1 <= 8'h00;
            ch_mask_rf    <= 8'h00;
            tx_en_rf_m1   <= 1'b0;
            tx_en_rf      <= 1'b0;
        end else begin
            ch_mask_rf_m1 <= r4_ch_mask_axi;
            ch_mask_rf    <= ch_mask_rf_m1;
            tx_en_rf_m1   <= r3_tx_en_axi;
            tx_en_rf      <= tx_en_rf_m1;
        end
    end

    wire [7:0]       rf_clk_ch_all;
    wire [7:0]       dsp_rst_ch_all;
    wire [7:0]       dsp_rst_s1_all;
    wire [7:0]       tod_tvalid_all;
    wire [7:0]       tod_tlast_all;
    wire [8*512-1:0] tod_tdata_all;
    wire [7:0]       obs_ch_ce_q;
    wire [7:0]       obs_ch_run_q;
    wire [7:0]       obs_acq_en_ch;

    genvar ch;
    generate
        for (ch = 0; ch < 8; ch = ch + 1) begin : g_rf_ch
            reg        ch_ce_q    = 1'b0;
            reg [3:0]  ch_rst_cnt = 4'd0;
            reg [2:0]  ch_off_cnt = 3'd0;
            reg        ch_run_q   = 1'b0;
            wire       rf_clk_ch;

            always @(posedge rf_clk) begin
                if (dsp_rst_rf) begin
                    ch_ce_q    <= 1'b0;
                    ch_rst_cnt <= 4'd0;
                    ch_off_cnt <= 3'd0;
                    ch_run_q   <= 1'b0;
                end else if (ch_mask_rf[ch]) begin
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
                        if (ch_off_cnt != 3'h7)
                            ch_off_cnt <= ch_off_cnt + 3'd1;
                        else
                            ch_ce_q <= 1'b0;
                    end
                end
            end

            BUFGCE #(.CE_TYPE("SYNC")) u_bufgce_ch (
                .I  (rf_clk_raw),
                .CE (ch_ce_q),
                .O  (rf_clk_ch)
            );

            reg         dsp_rst_s1    = 1'b1;
            reg         dsp_rst_ch    = 1'b1;
            reg         acq_en_s1     = 1'b0, acq_en_ch     = 1'b0;
            reg [127:0] adc_tdata_s1  = 128'd0, adc_tdata_ch  = 128'd0;
            reg         adc_tvalid_s1 = 1'b0,   adc_tvalid_ch = 1'b0;
            reg         cfg_we_s1     = 1'b0, cfg_we_ch     = 1'b0;
            reg [2:0]   cfg_lane_s1   = 3'd0, cfg_lane_ch   = 3'd0;
            reg [6:0]   cfg_slot_s1   = 7'd0, cfg_slot_ch   = 7'd0;
            reg [9:0]   cfg_bin_s1    = 10'd0, cfg_bin_ch   = 10'd0;
            reg [23:0]  cfg_step_s1   = 24'd0, cfg_step_ch  = 24'd0;

            always @(posedge rf_clk) begin
                dsp_rst_s1    <= dsp_rst_rf || (!ch_run_q);
                acq_en_s1     <= tx_en_rf && ch_run_q;
                adc_tdata_s1  <= (ch == 0) ? adc0_tdata_eng : ((ch == 1) ? adc1_tdata_eng : adc_tdata[ch]);
                adc_tvalid_s1 <= (ch == 0) ? adc0_tvalid_eng : ((ch == 1) ? adc1_tvalid_eng : adc_tvalid[ch]);
                cfg_we_s1     <= cfg_we_rf && ((cfg_ch_sel_rf == 4'hF) || (cfg_ch_sel_rf == ch[3:0]));
                cfg_lane_s1   <= cfg_lane_rf;
                cfg_slot_s1   <= cfg_slot_rf;
                cfg_bin_s1    <= cfg_bin_rf;
                cfg_step_s1   <= cfg_step_rf;
            end
            always @(posedge rf_clk_ch) begin
                dsp_rst_ch    <= dsp_rst_s1;
                acq_en_ch     <= acq_en_s1;
                adc_tdata_ch  <= adc_tdata_s1;
                adc_tvalid_ch <= adc_tvalid_s1;
                cfg_we_ch     <= cfg_we_s1;
                cfg_lane_ch   <= cfg_lane_s1;
                cfg_slot_ch   <= cfg_slot_s1;
                cfg_bin_ch    <= cfg_bin_s1;
                cfg_step_ch   <= cfg_step_s1;
            end

            wire               pfb_vld, pfb_fs, pfb_par;
            wire [6:0]         pfb_t;
            wire signed [15:0] pfb_zr [0:7], pfb_zi [0:7];

            t510_pfb2048_2x_fir #(.ROM_DIR(ROM_DIR)) u_pfb (
                .clk            (rf_clk_ch),
                .rst            (dsp_rst_ch),
                .s_adc_tdata    (adc_tdata_ch),
                .s_adc_tvalid   (adc_tvalid_ch),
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

            t510_fft1024_r2c #(.ROM_DIR(ROM_DIR)) u_fft (
                .clk            (rf_clk_ch),
                .rst            (dsp_rst_ch),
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

            wire [511:0] tod_tdata_c;
            wire         tod_tvalid_c, tod_tlast_c;

            t510_ddc1000_tdm #(.ROM_DIR(ROM_DIR)) u_ddc (
                .clk          (rf_clk_ch),
                .rst          (dsp_rst_ch),
                .acq_en       (acq_en_ch),
                .s_pfb_valid  (fft_vld),
                .s_pfb_last   (fft_last),
                .s_pfb_q      (fft_q),
                .s_pfb_re     (fft_yr),
                .s_pfb_im     (fft_yi),
                .cfg_we       (cfg_we_ch),
                .cfg_lane     (cfg_lane_ch),
                .cfg_slot     (cfg_slot_ch),
                .cfg_bin      (cfg_bin_ch),
                .cfg_step     (cfg_step_ch),
                .m_tod_tdata  (tod_tdata_c),
                .m_tod_tvalid (tod_tvalid_c),
                .m_tod_tlast  (tod_tlast_c)
            );

            assign rf_clk_ch_all[ch]            = rf_clk_ch;
            assign dsp_rst_ch_all[ch]           = dsp_rst_ch;
            assign dsp_rst_s1_all[ch]           = dsp_rst_s1;
            assign tod_tdata_all[ch*512 +: 512] = tod_tdata_c;
            assign tod_tvalid_all[ch]           = tod_tvalid_c;
            assign tod_tlast_all[ch]            = tod_tlast_c;
            assign obs_ch_ce_q[ch]              = ch_ce_q;
            assign obs_ch_run_q[ch]             = ch_run_q;
            assign obs_acq_en_ch[ch]            = acq_en_ch;
        end
    endgenerate

    // tx_clk domain sync & mux8
    reg        tx_en_m1   = 1'b0, tx_en_sync   = 1'b0;
    reg [7:0]  ch_mask_m1 = 8'hFF, ch_mask_sync = 8'hFF;
    reg [15:0] epoch_m1   = 16'd1, epoch_sync   = 16'd1;
    reg        mux_enable_tx = 1'b0;
    always @(posedge tx_clk) begin
        if (dp_reset) begin
            tx_en_m1 <= 1'b0; tx_en_sync <= 1'b0;
            ch_mask_m1 <= 8'hFF; ch_mask_sync <= 8'hFF;
            epoch_m1 <= 16'd1; epoch_sync <= 16'd1;
            mux_enable_tx <= 1'b0;
        end else begin
            tx_en_m1 <= r3_tx_en_axi; tx_en_sync <= tx_en_m1;
            ch_mask_m1 <= r4_ch_mask_axi; ch_mask_sync <= ch_mask_m1;
            epoch_m1 <= r3_cfg_epoch_axi; epoch_sync <= epoch_m1;
            mux_enable_tx <= tx_en_sync;
        end
    end

    wire [511:0] app_tx_tdata;
    wire [63:0]  app_tx_tkeep;
    wire         app_tx_tlast, app_tx_tvalid;
    wire [15:0]  app_tx_pay_bytes;

    t510_r4_icd_mux8 #(
        .N_CH(8),
        .STREAM_ID(16'h0000),
        .RF_CH_BASE(8'd0)
    ) u_mux8 (
        .ch_rf_clk       (rf_clk_ch_all),
        .ch_rf_rst       (dsp_rst_ch_all),
        .ch_rst_req      (dsp_rst_s1_all),
        .rf_rst          (dsp_rst_rf),
        .s_tod_tvalid    (tod_tvalid_all),
        .s_tod_tlast     (tod_tlast_all),
        .s_tod_tdata     (tod_tdata_all),
        .tx_clk          (tx_clk),
        .tx_rst          (dp_reset),
        .enable          (mux_enable_tx),
        .ch_enable_mask  (ch_mask_sync),
        .cfg_epoch       (epoch_sync),
        .ext_pps_en      (1'b0),
        .ext_pps_in      (1'b0),
        .ext_clk_locked  (1'b1),
        .m_axis_tdata    (app_tx_tdata),
        .m_axis_tkeep    (app_tx_tkeep),
        .m_axis_tlast    (app_tx_tlast),
        .m_axis_tvalid   (app_tx_tvalid),
        .m_payload_bytes (app_tx_pay_bytes),
        .m_axis_tready   (1'b1),
        .stat_tx_packets (stat_r4_tx_packets),
        .stat_fifo_drops (stat_r4_fifo_drops),
        .stat_pps_sec    (stat_r4_pps_sec)
    );

    // Cycle counters & observers
    longint unsigned rf_cyc = 0;
    always @(posedge rf_clk) rf_cyc <= rf_cyc + 1;

    // Track ch_ce_q rising edges & acq_en_ch rising edges
    reg [7:0] prev_ce = 8'h00;
    reg [7:0] prev_acq = 8'h00;
    reg [7:0] prev_tod = 8'h00;
    longint unsigned ce_rise_cyc [0:7];
    longint unsigned acq_rise_cyc [0:7];
    longint unsigned tod_first_cyc [0:7];
    reg [7:0] tod_seen = 8'h00;
    reg       ce_dip_obs = 1'b0;
    reg       track_ce_dip = 1'b0;

    always @(posedge rf_clk) begin
        for (int c = 0; c < 8; c++) begin
            if (!prev_ce[c] && obs_ch_ce_q[c]) ce_rise_cyc[c] <= rf_cyc;
            if (!prev_acq[c] && obs_acq_en_ch[c]) acq_rise_cyc[c] <= rf_cyc;
            if (!prev_tod[c] && tod_tvalid_all[c] && !tod_seen[c]) begin
                tod_first_cyc[c] <= rf_cyc;
                tod_seen[c] <= 1'b1;
            end
        end
        if (track_ce_dip && (obs_ch_ce_q != 8'hFF)) ce_dip_obs <= 1'b1;
        prev_ce  <= obs_ch_ce_q;
        prev_acq <= obs_acq_en_ch;
        prev_tod <= tod_tvalid_all;
    end

    // Packet header monitor on tx_clk
    reg in_pkt_mon = 1'b0;
    int pkt_count = 0;
    int epoch0_mask = 0;
    int epoch1_mask = 0;
    int partial_mask = 0;
    always @(posedge tx_clk) begin
        if (dp_reset) begin
            in_pkt_mon <= 1'b0;
        end else if (app_tx_tvalid) begin
            if (!in_pkt_mon) begin
                logic [7:0]  ch_id;
                logic [63:0] sidx;
                logic [31:0] seq;
                logic [15:0] ep;
                ch_id = app_tx_tdata[215:208];
                sidx  = app_tx_tdata[127:64];
                seq   = app_tx_tdata[63:32];
                ep    = app_tx_tdata[143:128];
                pkt_count <= pkt_count + 1;
                if (sidx == 64'd0) epoch0_mask[ch_id[2:0]] <= 1'b1;
                if (sidx == 64'd1) epoch1_mask[ch_id[2:0]] <= 1'b1;
                if (sidx >= 64'd2) partial_mask[ch_id[2:0]] <= 1'b1;
                if (pkt_count < 24) begin
                    $display("[PKT] t=%0t seq=%0d ch=%0d sidx=%0d epoch=%0d", $time, seq, ch_id, sidx, ep);
                end
            end
            in_pkt_mon <= !app_tx_tlast;
        end
    end

    // AXI4-Lite helper tasks
    task automatic axi_write(input [18:0] addr, input [31:0] data);
        begin
            @(posedge s_axi_aclk);
            s_axi_awaddr  <= addr;
            s_axi_awvalid <= 1'b1;
            s_axi_wdata   <= data;
            s_axi_wvalid  <= 1'b1;
            s_axi_bready  <= 1'b1;
            fork
                begin
                    wait (s_axi_awready);
                    @(posedge s_axi_aclk);
                    s_axi_awvalid <= 1'b0;
                end
                begin
                    wait (s_axi_wready);
                    @(posedge s_axi_aclk);
                    s_axi_wvalid <= 1'b0;
                end
            join
            wait (s_axi_bvalid);
            @(posedge s_axi_aclk);
            s_axi_bready <= 1'b0;
        end
    endtask

    task automatic axi_read(input [18:0] addr, output [31:0] data);
        begin
            @(posedge s_axi_aclk);
            s_axi_araddr  <= addr;
            s_axi_arvalid <= 1'b1;
            s_axi_rready  <= 1'b1;
            wait (s_axi_arready);
            @(posedge s_axi_aclk);
            s_axi_arvalid <= 1'b0;
            wait (s_axi_rvalid);
            data = s_axi_rdata;
            @(posedge s_axi_aclk);
            s_axi_rready <= 1'b0;
        end
    endtask

    task automatic prog_lut(input [3:0] ch_sel, input [2:0] lane, input [6:0] slot, input [9:0] bin, input [23:0] step);
        reg [31:0] addr_reg;
        begin
            addr_reg = {2'd0, ch_sel, bin, 6'd0, slot, lane};
            axi_write(19'h00010, addr_reg);
            axi_write(19'h00014, {8'd0, step});
            repeat (12) @(posedge rf_clk);
        end
    endtask

    function automatic [31:0] make_ctrl(input logic tx_en, input logic dsp_rst, input logic [7:0] mask, input logic [15:0] epoch);
        make_ctrl = {epoch, mask, 3'b100, dsp_rst, tx_en, 3'b001};
    endfunction

    int n_pass = 0, n_fail = 0;
    reg [31:0] rdata;
    logic [33:0] lut_val;

    initial begin
        $dumpfile("tb_a_recovery_start.vcd");
        $dumpvars(1, tb_a_recovery_start.obs_ch_ce_q, tb_a_recovery_start.obs_ch_run_q,
                     tb_a_recovery_start.obs_acq_en_ch, tb_a_recovery_start.dsp_rst_rf,
                     tb_a_recovery_start.tod_tvalid_all);

        for (int c = 0; c < 8; c++) begin
            adc_tdata[c] = 128'h0100_0000_0100_0000_0100_0000_0100_0000;
        end
        adc_tvalid = 8'hFF;

        repeat (20) @(posedge s_axi_aclk);
        s_axi_aresetn = 1'b1;
        rf_rstn       = 1'b1;
        dp_reset      = 1'b0;
        repeat (20) @(posedge s_axi_aclk);

        axi_read(19'h0000C, rdata);
        $display("[INIT] VERSION=0x%08x", rdata);

        // =====================================================================
        // SCENARIO 1: Counterexample - old ctrl_idle -> staggered -> ctrl_rst -> ctrl_tx
        // =====================================================================
        $display("=== SCENARIO 1: Old ctrl_rst-after-staggered counterexample ===");
        axi_write(19'h00000, make_ctrl(1'b0, 1'b0, 8'h00, 16'd1));
        for (int c = 0; c < 8; c++) begin
            axi_write(19'h00000, make_ctrl(1'b0, 1'b0, (8'h01 << c) | ((8'h01 << c) - 8'h01), 16'd1));
            repeat (30) @(posedge rf_clk);
        end
        // Old script now wrote ctrl_rst (dsp_rst=1) then ctrl_tx (dsp_rst=0, mask=0xFF, tx_en=1)
        axi_write(19'h00000, make_ctrl(1'b0, 1'b1, 8'hFF, 16'd1));
        repeat (16) @(posedge rf_clk);
        if (obs_ch_ce_q !== 8'h00) begin
            $display("FAIL S1: expected ch_ce_q=0x00 during ctrl_rst, got 0x%02x", obs_ch_ce_q);
            n_fail++;
        end
        axi_write(19'h00000, make_ctrl(1'b1, 1'b0, 8'hFF, 16'd1));
        repeat (30) @(posedge rf_clk);
        // All 8 channels should have risen on the exact same cycle!
        begin
            bit all_same = 1'b1;
            for (int c = 1; c < 8; c++) begin
                if (ce_rise_cyc[c] != ce_rise_cyc[0]) all_same = 1'b0;
            end
            $display("[S1] After ctrl_rst->ctrl_tx: ce_rise_cyc[0..7]=%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d (all_same=%0d)",
                     ce_rise_cyc[0], ce_rise_cyc[1], ce_rise_cyc[2], ce_rise_cyc[3],
                     ce_rise_cyc[4], ce_rise_cyc[5], ce_rise_cyc[6], ce_rise_cyc[7], all_same);
            if (all_same && obs_ch_ce_q == 8'hFF) begin
                $display("PASS S1: Counterexample reproduced (ctrl_rst wiped ch_ce_q and caused 8-ch simultaneous cold-start)");
                n_pass++;
            end else begin
                $display("FAIL S1: Counterexample did not reproduce");
                n_fail++;
            end
        end

        // =====================================================================
        // SCENARIO 2: Clock-off LUT write counterexample
        // =====================================================================
        $display("=== SCENARIO 2: Clock-off LUT write counterexample ===");
        axi_write(19'h00000, make_ctrl(1'b0, 1'b1, 8'h00, 16'd1)); // global reset, clocks off
        repeat (16) @(posedge rf_clk);
        axi_write(19'h00000, make_ctrl(1'b0, 1'b0, 8'h01, 16'd1)); // only ch0 clock on, ch1 off
        repeat (40) @(posedge rf_clk);
        prog_lut(4'd1, 3'd0, 7'd0, 10'd77, 24'hDEAD01);
        lut_val = g_rf_ch[1].u_ddc.cfg_l0[0];
        if (lut_val !== {10'd77, 24'hDEAD01} && obs_ch_ce_q[1] == 1'b0) begin
            $display("PASS S2: Clock-off LUT write to ch1 safely ignored (ch_ce_q[1]=0, cfg_l0[0]=0x%09x)", lut_val);
            n_pass++;
        end else begin
            $display("FAIL S2: Clock-off LUT write unexpectedly succeeded (0x%09x)", lut_val);
            n_fail++;
        end

        // =====================================================================
        // SCENARIO 3: Fixed Start Sequence (Reset -> Staggered Clock & LUT -> Unified Start)
        // =====================================================================
        $display("=== SCENARIO 3: Fixed staggered warm-up + distinct LUT + unified start ===");
        axi_write(19'h00000, make_ctrl(1'b0, 1'b1, 8'h00, 16'd2)); // Step A: global reset
        repeat (20) @(posedge rf_clk);
        axi_write(19'h00000, make_ctrl(1'b0, 1'b0, 8'h00, 16'd2)); // Step B: release reset, clocks still off
        repeat (20) @(posedge rf_clk);

        // Step C: Staggered clock enable + warm-up + distinct per-channel LUT programming
        for (int c = 0; c < 8; c++) begin
            reg [7:0] m;
            m = (8'h01 << c) | ((8'h01 << c) - 8'h01);
            axi_write(19'h00000, make_ctrl(1'b0, 1'b0, m, 16'd2));
            repeat (40) @(posedge rf_clk);
            prog_lut(c[3:0], 3'd0, 7'd0, 10'(10 + c), 24'(24'h010000 + c * 24'h001111));
        end
        // Verify staggered rising edges & distinct LUT contents
        begin
            bit staggered_ok = 1'b1;
            for (int c = 1; c < 8; c++) begin
                if (ce_rise_cyc[c] <= ce_rise_cyc[c-1]) staggered_ok = 1'b0;
            end
            $display("[S3] Staggered ce_rise_cyc[0..7]=%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d (strictly_increasing=%0d)",
                     ce_rise_cyc[0], ce_rise_cyc[1], ce_rise_cyc[2], ce_rise_cyc[3],
                     ce_rise_cyc[4], ce_rise_cyc[5], ce_rise_cyc[6], ce_rise_cyc[7], staggered_ok);
            if (!staggered_ok || obs_ch_ce_q !== 8'hFF || obs_ch_run_q !== 8'hFF) begin
                $display("FAIL S3a: staggered clock enable failed (ce=0x%02x run=0x%02x)", obs_ch_ce_q, obs_ch_run_q);
                n_fail++;
            end else if (g_rf_ch[0].u_ddc.cfg_l0[0] !== {10'd10, 24'h010000} ||
                         g_rf_ch[3].u_ddc.cfg_l0[0] !== {10'd13, 24'h013333} ||
                         g_rf_ch[7].u_ddc.cfg_l0[0] !== {10'd17, 24'h017777}) begin
                $display("FAIL S3b: distinct per-channel LUT verification failed");
                n_fail++;
            end else begin
                $display("PASS S3a/b: Staggered BUFGCE enable + distinct per-ch LUTs verified");
                n_pass++;
            end
        end

        // Step D: Unified simultaneous acquisition WITHOUT dsp_rst!
        tod_seen = 8'h00;
        ce_dip_obs = 1'b0;
        track_ce_dip = 1'b1;
        pkt_count = 0;
        epoch0_mask = 0;
        epoch1_mask = 0;

        axi_write(19'h00000, make_ctrl(1'b1, 1'b0, 8'hFF, 16'd2));
        // Run ~90,000 rf_clk cycles (~235 us) to emit 2 full 10 kHz epochs (300*128 = 38,400 cyc/epoch)
        repeat (90000) @(posedge rf_clk);
        track_ce_dip = 1'b0;

        begin
            automatic bit acq_same = 1'b1;
            automatic bit tod_aligned = (tod_seen == 8'hFF);
            longint unsigned tod_min = tod_first_cyc[0], tod_max = tod_first_cyc[0];
            for (int c = 1; c < 8; c++) begin
                if (acq_rise_cyc[c] != acq_rise_cyc[0]) acq_same = 1'b0;
                if (tod_first_cyc[c] < tod_min) tod_min = tod_first_cyc[c];
                if (tod_first_cyc[c] > tod_max) tod_max = tod_first_cyc[c];
            end
            if ((tod_max - tod_min) >= 1024) tod_aligned = 1'b0;
            $display("[S3] ce_dip=%0d acq_rise[0..7]=%0d..%0d (same=%0d) tod_first[0..7]=%0d..%0d (span=%0d cyc, aligned=%0d) epoch0_mask=0x%02x epoch1_mask=0x%02x drops=%0d",
                     ce_dip_obs, acq_rise_cyc[0], acq_rise_cyc[7], acq_same,
                     tod_min, tod_max, (tod_max - tod_min), tod_aligned,
                     epoch0_mask, epoch1_mask, stat_r4_fifo_drops);
            if (!ce_dip_obs && acq_same && tod_aligned && epoch0_mask == 8'hFF && epoch1_mask == 8'hFF && stat_r4_fifo_drops == 0) begin
                $display("PASS S3c: Unified 8-ch simultaneous start (acq_en cycle=%0d, tod span=%0d cyc < 1024, 0 BUFGCE dip, 0 drops)", acq_rise_cyc[0], (tod_max - tod_min));
                n_pass++;
            end else begin
                $display("FAIL S3c: Unified start alignment/packet check failed");
                n_fail++;
            end
        end

        // =====================================================================
        // SCENARIO 4: Missing-channel counterexample (ch5 masked off)
        // =====================================================================
        $display("=== SCENARIO 4: Missing-channel counterexample (ch_mask=0xDF) ===");
        partial_mask = 0;
        axi_write(19'h00000, make_ctrl(1'b1, 1'b0, 8'hDF, 16'd2));
        repeat (45000) @(posedge rf_clk);
        if (obs_ch_ce_q == 8'hDF && (partial_mask & 8'h20) == 0 && (partial_mask & 8'hDF) == 8'hDF) begin
            $display("PASS S4: Missing-channel counterexample verified (ch_ce_q=0x%02x, rx_mask=0x%02x, ch5 absent)", obs_ch_ce_q, partial_mask);
            n_pass++;
        end else begin
            $display("FAIL S4: Missing-channel check failed (ce=0x%02x partial=0x%02x)", obs_ch_ce_q, partial_mask);
            n_fail++;
        end

        // =====================================================================
        // SCENARIO 5: Reset re-entry (stop -> global reset -> re-stagger -> restart)
        // =====================================================================
        $display("=== SCENARIO 5: Reset re-entry ===");
        axi_write(19'h00000, make_ctrl(1'b0, 1'b1, 8'h00, 16'd3));
        repeat (30) @(posedge rf_clk);
        axi_write(19'h00000, make_ctrl(1'b0, 1'b0, 8'h00, 16'd3));
        repeat (20) @(posedge rf_clk);
        for (int c = 0; c < 8; c++) begin
            axi_write(19'h00000, make_ctrl(1'b0, 1'b0, (8'h01 << c) | ((8'h01 << c) - 8'h01), 16'd3));
            repeat (40) @(posedge rf_clk);
        end
        tod_seen = 8'h00;
        epoch0_mask = 0;
        axi_write(19'h00000, make_ctrl(1'b1, 1'b0, 8'hFF, 16'd3));
        repeat (45000) @(posedge rf_clk);
        begin
            automatic bit tod_aligned2 = (tod_seen == 8'hFF);
            longint unsigned tmin2 = tod_first_cyc[0], tmax2 = tod_first_cyc[0];
            for (int c = 1; c < 8; c++) begin
                if (tod_first_cyc[c] < tmin2) tmin2 = tod_first_cyc[c];
                if (tod_first_cyc[c] > tmax2) tmax2 = tod_first_cyc[c];
            end
            if ((tmax2 - tmin2) >= 1024) tod_aligned2 = 1'b0;
            if (tod_aligned2 && epoch0_mask == 8'hFF && stat_r4_fifo_drops == 0) begin
                $display("PASS S5: Reset re-entry verified (all 8 ch restarted aligned, tod span=%0d cyc < 1024, epoch=3, drops=0)", (tmax2 - tmin2));
                n_pass++;
            end else begin
                $display("FAIL S5: Reset re-entry failed (tod_seen=0x%02x span=%0d epoch0=0x%02x drops=%0d)", tod_seen, (tmax2 - tmin2), epoch0_mask, stat_r4_fifo_drops);
                n_fail++;
            end
        end

        $display("SUMMARY: PASS=%0d FAIL=%0d", n_pass, n_fail);
        if (n_fail != 0) $fatal(1, "tb_a_recovery_start FAILED");
        $finish;
    end
endmodule
