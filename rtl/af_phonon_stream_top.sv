`timescale 1ns / 1ps
`default_nettype none

// ApertureForge Phonon Track (Phase 3 P2+P3): Plug-and-Play 256-bit AXI-Stream KU5P Phonon Subsystem
// Combines af_phonon_unpack_i32 (FAST_IQ + 0xC001/C002/C003/C004 control) -> af_phonon_core (0xAF20 events).
module af_phonon_stream_top #(
    parameter int N_CHANS     = 256,
    parameter int N_TAPS      = 16,
    parameter int FIR_SHIFT   = 14,
    parameter int MAX_CLUSTER = 256
) (
    input  wire                  clk,
    input  wire                  rst,
    input  wire                  flush_en,
    output wire                  core_ready,

    // 256-bit AXI-Stream FAST_IQ / Control ingress (from 100GbE UDP RX)
    input  wire [255:0]          s_axis_tdata,
    input  wire                  s_axis_tvalid,
    output wire                  s_axis_tready,
    input  wire                  s_axis_tlast,

    // 256-bit AXI-Stream 0xAF20 classified hardware event egress (to PCIe XDMA bridge)
    output wire [255:0]          m_axis_ev_tdata,
    output wire [31:0]           m_axis_ev_tkeep,
    output wire                  m_axis_ev_tvalid,
    input  wire                  m_axis_ev_tready,
    output wire                  m_axis_ev_tlast,

    // Telemetry
    output wire [31:0]           cnt_in_pkts,
    output wire [31:0]           cnt_in_samples,
    output wire [31:0]           cnt_cfg_writes,
    output wire [31:0]           cnt_bad_pkts,
    output wire [31:0]           cnt_sat_samples,
    output wire [31:0]           cnt_triggers,
    output wire [31:0]           cnt_ev_single,
    output wire [31:0]           cnt_ev_burst,
    output wire [31:0]           cnt_ev_glitch,
    output wire [31:0]           cnt_bursts,
    output wire [31:0]           cnt_dropped,
    output wire [31:0]           cnt_seq_gaps,
    output wire [31:0]           cnt_dup_pkts,
    output wire [31:0]           cnt_ooo_pkts,
    output wire [31:0]           cnt_epoch_switches,
    output wire [31:0]           cnt_overload
);

    localparam int CH_W = $clog2(N_CHANS);

    wire               u_valid;
    wire signed [31:0] u_i, u_q;
    wire [CH_W-1:0]    u_ch;
    wire [1:0]         u_line_id;
    wire [63:0]        u_sample_idx;
    wire               u_discont;

    wire               cfg_wr_en;
    wire [CH_W-1:0]    cfg_wr_ch;
    wire signed [31:0] cfg_wr_i0, cfg_wr_q0, cfg_wr_thr;
    wire signed [15:0] cfg_wr_cos, cfg_wr_sin;

    wire               fir_cfg_wr_en;
    wire signed [15:0] fir_cfg_coeffs [0:N_TAPS-1];

    wire [7:0]         cfg_peak_win;
    wire [7:0]         cfg_deadtime;
    wire [15:0]        cfg_coinc_win_us;
    wire [7:0]         cfg_coinc_min_hits;
    wire [7:0]         cfg_glitch_max_raw_width;
    wire               cfg_flush_pulse;

    af_phonon_unpack_i32 #(
        .N_CHANS (N_CHANS),
        .N_TAPS  (N_TAPS)
    ) u_unpack (
        .clk                      (clk),
        .rst                      (rst),
        .core_ready               (core_ready),
        .s_axis_tdata             (s_axis_tdata),
        .s_axis_tvalid            (s_axis_tvalid),
        .s_axis_tready            (s_axis_tready),
        .s_axis_tlast             (s_axis_tlast),
        .out_valid                (u_valid),
        .out_i                    (u_i),
        .out_q                    (u_q),
        .out_ch                   (u_ch),
        .out_line_id              (u_line_id),
        .out_sample_idx           (u_sample_idx),
        .out_discont              (u_discont),
        .cfg_wr_en                (cfg_wr_en),
        .cfg_wr_ch                (cfg_wr_ch),
        .cfg_wr_i0                (cfg_wr_i0),
        .cfg_wr_q0                (cfg_wr_q0),
        .cfg_wr_cos               (cfg_wr_cos),
        .cfg_wr_sin               (cfg_wr_sin),
        .cfg_wr_thr               (cfg_wr_thr),
        .fir_cfg_wr_en            (fir_cfg_wr_en),
        .fir_cfg_coeffs           (fir_cfg_coeffs),
        .cfg_peak_win             (cfg_peak_win),
        .cfg_deadtime             (cfg_deadtime),
        .cfg_coinc_win_us         (cfg_coinc_win_us),
        .cfg_coinc_min_hits       (cfg_coinc_min_hits),
        .cfg_glitch_max_raw_width (cfg_glitch_max_raw_width),
        .cfg_flush_pulse          (cfg_flush_pulse),
        .cnt_in_pkts              (cnt_in_pkts),
        .cnt_in_samples           (cnt_in_samples),
        .cnt_cfg_writes           (cnt_cfg_writes),
        .cnt_bad_pkts             (cnt_bad_pkts),
        .cnt_seq_gaps             (cnt_seq_gaps),
        .cnt_dup_pkts             (cnt_dup_pkts),
        .cnt_ooo_pkts             (cnt_ooo_pkts),
        .cnt_epoch_switches       (cnt_epoch_switches),
        .first_seq                (),
        .last_seq                 (),
        .first_sidx               (),
        .last_sidx                ()
    );

    af_phonon_core #(
        .N_CHANS     (N_CHANS),
        .N_TAPS      (N_TAPS),
        .FIR_SHIFT   (FIR_SHIFT),
        .MAX_CLUSTER (MAX_CLUSTER)
    ) u_core (
        .clk                      (clk),
        .rst                      (rst),
        .core_ready               (core_ready),
        .cfg_wr_en                (cfg_wr_en),
        .cfg_wr_ch                (cfg_wr_ch),
        .cfg_wr_i0                (cfg_wr_i0),
        .cfg_wr_q0                (cfg_wr_q0),
        .cfg_wr_cos               (cfg_wr_cos),
        .cfg_wr_sin               (cfg_wr_sin),
        .cfg_wr_thr               (cfg_wr_thr),
        .fir_cfg_wr_en            (fir_cfg_wr_en),
        .fir_cfg_coeffs           (fir_cfg_coeffs),
        .cfg_peak_win             (cfg_peak_win),
        .cfg_deadtime             (cfg_deadtime),
        .cfg_coinc_win_us         (cfg_coinc_win_us),
        .cfg_coinc_min_hits       (cfg_coinc_min_hits),
        .cfg_glitch_max_raw_width (cfg_glitch_max_raw_width),
        .flush_en                 (flush_en | cfg_flush_pulse),
        .in_valid                 (u_valid),
        .in_i                     (u_i),
        .in_q                     (u_q),
        .in_ch                    (u_ch),
        .in_line_id               (u_line_id),
        .in_sample_idx            (u_sample_idx),
        .in_discont               (u_discont),
        .m_axis_ev_tdata          (m_axis_ev_tdata),
        .m_axis_ev_tkeep          (m_axis_ev_tkeep),
        .m_axis_ev_tvalid         (m_axis_ev_tvalid),
        .m_axis_ev_tready         (m_axis_ev_tready),
        .m_axis_ev_tlast          (m_axis_ev_tlast),
        .cnt_sat_samples          (cnt_sat_samples),
        .cnt_triggers             (cnt_triggers),
        .cnt_ev_single            (cnt_ev_single),
        .cnt_ev_burst             (cnt_ev_burst),
        .cnt_ev_glitch            (cnt_ev_glitch),
        .cnt_bursts               (cnt_bursts),
        .cnt_dropped              (cnt_dropped),
        .cnt_overload             (cnt_overload)
    );

endmodule
`default_nettype wire
