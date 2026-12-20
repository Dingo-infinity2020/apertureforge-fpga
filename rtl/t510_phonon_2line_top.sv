`timescale 1ns / 1ps
`default_nettype none

// ApertureForge Phonon Track (Phase 1c):
// T510 2-Readout-Line x 128-Resonator (256 ch total) @ 1.000 MS/s High-Speed DDC + FAST_IQ Top
// - Instantiates 2 independent t510_ddc_fast128 engines (Line 0: ch 0..127, Line 1: ch 128..255)
//   running at rf_clk = 384.000 MHz, each consuming its own 3.000 MSPS coarse PFB stream.
// - Instantiates 2 t510_fast128_packer CDC packetizers (rf_clk -> tx_clk) with exact ICD v1.2 headers:
//     Line 0: STREAM_ID=0, CHAN_OFFSET=0
//     Line 1: STREAM_ID=1, CHAN_OFFSET=128
// - Packet-atomic round-robin 2:1 AXI-Stream arbiter merges both lines onto a single 256-bit stream
//   that plugs directly into KU5P af_phonon_stream_top (or T510 100GbE UDP TX).
module t510_phonon_2line_top #(
    parameter string  ROM_DIR      = "rtl/r3_rom",
    parameter integer N_TIME_STEPS = 4,
    parameter integer OUT_SHIFT    = 12
) (
    // RF DSP clock domain (384.000 MHz)
    input  wire                 rf_clk,
    input  wire                 rf_rst,
    input  wire                 rf_rst_req,
    input  wire                 acq_en,

    // Line 0 coarse PFB input (8 bins/clk @ 384 MHz -> 3.000 MSPS)
    input  wire                 s0_pfb_valid,
    input  wire                 s0_pfb_last,
    input  wire [6:0]           s0_pfb_q,
    input  wire signed [17:0]   s0_pfb_re [0:7],
    input  wire signed [17:0]   s0_pfb_im [0:7],

    // Line 1 coarse PFB input (8 bins/clk @ 384 MHz -> 3.000 MSPS)
    input  wire                 s1_pfb_valid,
    input  wire                 s1_pfb_last,
    input  wire [6:0]           s1_pfb_q,
    input  wire signed [17:0]   s1_pfb_re [0:7],
    input  wire signed [17:0]   s1_pfb_im [0:7],

    // Runtime DDC config (rf_clk)
    input  wire [7:0]           cfg_n_tones,     // 1..128 per line
    input  wire [7:0]           cfg_dec_factor,  // 3 => 1.000 MS/s
    input  wire                 cfg_we,
    input  wire                 cfg_line_sel,    // 0 = Line 0, 1 = Line 1
    input  wire [6:0]           cfg_tone_sel,    // 0..127
    input  wire [9:0]           cfg_bin,         // 0..1023
    input  wire [23:0]          cfg_step,

    // TX / Network clock domain (322.265625 MHz or 250 MHz)
    input  wire                 tx_clk,
    input  wire                 tx_rst,
    input  wire                 tx_enable,
    input  wire [15:0]          cfg_epoch,
    input  wire                 ext_pps_en,
    input  wire                 ext_pps_in,
    input  wire                 ext_clk_locked,

    // Merged 256-bit AXI-Stream FAST_IQ output
    output wire [255:0]         m_axis_tdata,
    output wire                 m_axis_tlast,
    output wire                 m_axis_tvalid,
    output wire [15:0]          m_payload_bytes,
    input  wire                 m_axis_tready,

    // Telemetry
    output wire [63:0]          stat_l0_pkts,
    output wire [63:0]          stat_l1_pkts,
    output wire [31:0]          stat_l0_drops,
    output wire [31:0]          stat_l1_drops,
    output wire [31:0]          stat_l0_sat,
    output wire [31:0]          stat_l1_sat
);
    // Single-point CDC synchronizers shared across both lines (eliminates CDC-11 fanout)
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg rst_req_m1 = 1'b1, rst_req_tx = 1'b1;
    always_ff @(posedge tx_clk) begin
        if (tx_rst) begin rst_req_m1 <= 1'b1; rst_req_tx <= 1'b1; end
        else        begin rst_req_m1 <= rf_rst_req; rst_req_tx <= rst_req_m1; end
    end
    wire tx_all_rst = tx_rst || rst_req_tx;

    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg tx_en_rf_m1 = 1'b0, tx_en_rf = 1'b0;
    always_ff @(posedge rf_clk) begin
        if (rf_rst) begin tx_en_rf_m1 <= 1'b0; tx_en_rf <= 1'b0; end
        else        begin tx_en_rf_m1 <= tx_enable; tx_en_rf <= tx_en_rf_m1; end
    end

    // Line 0 DDC -> Packer
    wire               l0_vld, l0_last;
    wire [6:0]         l0_tid;
    wire signed [31:0] l0_i, l0_q;
    wire [63:0]        l0_sidx;
    wire [7:0]         l0_nt;

    t510_ddc_fast128 #(
        .ROM_DIR   (ROM_DIR),
        .OUT_SHIFT (OUT_SHIFT)
    ) u_ddc_l0 (
        .clk               (rf_clk),
        .rst               (rf_rst),
        .acq_en            (acq_en),
        .s_pfb_valid       (s0_pfb_valid),
        .s_pfb_last        (s0_pfb_last),
        .s_pfb_q           (s0_pfb_q),
        .s_pfb_re          (s0_pfb_re),
        .s_pfb_im          (s0_pfb_im),
        .cfg_n_tones       (cfg_n_tones),
        .cfg_dec_factor    (cfg_dec_factor),
        .cfg_we            (cfg_we && !cfg_line_sel),
        .cfg_tone_sel      (cfg_tone_sel),
        .cfg_bin           (cfg_bin),
        .cfg_step          (cfg_step),
        .m_fast_valid      (l0_vld),
        .m_fast_last       (l0_last),
        .m_fast_tone_id    (l0_tid),
        .m_fast_i          (l0_i),
        .m_fast_q          (l0_q),
        .m_fast_sample_idx (l0_sidx),
        .m_fast_n_tones    (l0_nt),
        .stat_sat_cnt      (stat_l0_sat)
    );

    wire [255:0] p0_tdata;
    wire         p0_tlast, p0_tvalid, p0_tready;
    wire [15:0]  p0_pbytes;

    t510_fast128_packer #(
        .STREAM_ID    (16'h0000),
        .CHAN_OFFSET  (16'h0000),
        .N_TIME_STEPS (N_TIME_STEPS),
        .USE_EXT_SYNC (1'b1)
    ) u_pack_l0 (
        .rf_clk            (rf_clk),
        .rf_rst            (rf_rst),
        .rf_rst_req        (1'b0),
        .rf_enable         (tx_en_rf),
        .s_fast_valid      (l0_vld),
        .s_fast_last       (l0_last),
        .s_fast_tone_id    (l0_tid),
        .s_fast_i          (l0_i),
        .s_fast_q          (l0_q),
        .s_fast_sample_idx (l0_sidx),
        .s_fast_n_tones    (l0_nt),
        .tx_clk            (tx_clk),
        .tx_rst            (tx_all_rst),
        .enable            (tx_enable),
        .cfg_epoch         (cfg_epoch),
        .cfg_rf_ch         (8'd0),
        .ext_pps_en        (ext_pps_en),
        .ext_pps_in        (ext_pps_in),
        .ext_clk_locked    (ext_clk_locked),
        .m_axis_tdata      (p0_tdata),
        .m_axis_tlast      (p0_tlast),
        .m_axis_tvalid     (p0_tvalid),
        .m_payload_bytes   (p0_pbytes),
        .m_axis_tready     (p0_tready),
        .stat_tx_packets   (stat_l0_pkts),
        .stat_fifo_drops   (stat_l0_drops),
        .stat_pps_sec      ()
    );

    // Line 1 DDC -> Packer
    wire               l1_vld, l1_last;
    wire [6:0]         l1_tid;
    wire signed [31:0] l1_i, l1_q;
    wire [63:0]        l1_sidx;
    wire [7:0]         l1_nt;

    t510_ddc_fast128 #(
        .ROM_DIR   (ROM_DIR),
        .OUT_SHIFT (OUT_SHIFT)
    ) u_ddc_l1 (
        .clk               (rf_clk),
        .rst               (rf_rst),
        .acq_en            (acq_en),
        .s_pfb_valid       (s1_pfb_valid),
        .s_pfb_last        (s1_pfb_last),
        .s_pfb_q           (s1_pfb_q),
        .s_pfb_re          (s1_pfb_re),
        .s_pfb_im          (s1_pfb_im),
        .cfg_n_tones       (cfg_n_tones),
        .cfg_dec_factor    (cfg_dec_factor),
        .cfg_we            (cfg_we && cfg_line_sel),
        .cfg_tone_sel      (cfg_tone_sel),
        .cfg_bin           (cfg_bin),
        .cfg_step          (cfg_step),
        .m_fast_valid      (l1_vld),
        .m_fast_last       (l1_last),
        .m_fast_tone_id    (l1_tid),
        .m_fast_i          (l1_i),
        .m_fast_q          (l1_q),
        .m_fast_sample_idx (l1_sidx),
        .m_fast_n_tones    (l1_nt),
        .stat_sat_cnt      (stat_l1_sat)
    );

    wire [255:0] p1_tdata;
    wire         p1_tlast, p1_tvalid, p1_tready;
    wire [15:0]  p1_pbytes;

    t510_fast128_packer #(
        .STREAM_ID    (16'h0001),
        .CHAN_OFFSET  (16'd128),
        .N_TIME_STEPS (N_TIME_STEPS),
        .USE_EXT_SYNC (1'b1)
    ) u_pack_l1 (
        .rf_clk            (rf_clk),
        .rf_rst            (rf_rst),
        .rf_rst_req        (1'b0),
        .rf_enable         (tx_en_rf),
        .s_fast_valid      (l1_vld),
        .s_fast_last       (l1_last),
        .s_fast_tone_id    (l1_tid),
        .s_fast_i          (l1_i),
        .s_fast_q          (l1_q),
        .s_fast_sample_idx (l1_sidx),
        .s_fast_n_tones    (l1_nt),
        .tx_clk            (tx_clk),
        .tx_rst            (tx_all_rst),
        .enable            (tx_enable),
        .cfg_epoch         (cfg_epoch),
        .cfg_rf_ch         (8'd1),
        .ext_pps_en        (ext_pps_en),
        .ext_pps_in        (ext_pps_in),
        .ext_clk_locked    (ext_clk_locked),
        .m_axis_tdata      (p1_tdata),
        .m_axis_tlast      (p1_tlast),
        .m_axis_tvalid     (p1_tvalid),
        .m_payload_bytes   (p1_pbytes),
        .m_axis_tready     (p1_tready),
        .stat_tx_packets   (stat_l1_pkts),
        .stat_fifo_drops   (stat_l1_drops),
        .stat_pps_sec      ()
    );

    // Packet-atomic 2:1 round-robin arbiter in tx_clk
    reg arb_lock = 1'b0;
    reg arb_sel  = 1'b0; // 0 = Line 0, 1 = Line 1
    reg arb_prio = 1'b0;

    wire grant_sel = arb_lock ? arb_sel :
                     (arb_prio ? (p1_tvalid ? 1'b1 : 1'b0)
                               : (p0_tvalid ? 1'b0 : 1'b1));

    assign m_axis_tvalid   = grant_sel ? p1_tvalid : p0_tvalid;
    assign m_axis_tdata    = grant_sel ? p1_tdata  : p0_tdata;
    assign m_axis_tlast    = grant_sel ? p1_tlast  : p0_tlast;
    assign m_payload_bytes = grant_sel ? p1_pbytes : p0_pbytes;

    assign p0_tready = (!grant_sel) && m_axis_tready;
    assign p1_tready = ( grant_sel) && m_axis_tready;

    always_ff @(posedge tx_clk) begin
        if (tx_rst) begin
            arb_lock <= 1'b0;
            arb_sel  <= 1'b0;
            arb_prio <= 1'b0;
        end else if (m_axis_tvalid && m_axis_tready) begin
            if (m_axis_tlast) begin
                arb_lock <= 1'b0;
                arb_prio <= ~grant_sel;
            end else begin
                arb_lock <= 1'b1;
                arb_sel  <= grant_sel;
            end
        end
    end
endmodule
`default_nettype wire
