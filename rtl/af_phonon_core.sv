`timescale 1ns / 1ps
`default_nettype none

// ApertureForge Phonon Track (Phase 3 P2+P3): Top-Level KU5P int32 Phonon Recognition & Coincidence Core
// Pipeline: af_phonon_proj_i32 -> af_phonon_fir_i32 -> af_phonon_trig_i32 -> af_phonon_coinc
module af_phonon_core #(
    parameter int N_CHANS     = 256,
    parameter int N_TAPS      = 16,
    parameter int FIR_SHIFT   = 14,
    parameter int MAX_CLUSTER = 256,
    parameter int CH_W        = $clog2(N_CHANS)
) (
    input  wire                  clk,
    input  wire                  rst,
    output wire                  core_ready,

    // Per-channel calibration config port
    input  wire                  cfg_wr_en,
    input  wire [CH_W-1:0]       cfg_wr_ch,
    input  wire signed [31:0]    cfg_wr_i0,
    input  wire signed [31:0]    cfg_wr_q0,
    input  wire signed [15:0]    cfg_wr_cos,
    input  wire signed [15:0]    cfg_wr_sin,
    input  wire signed [31:0]    cfg_wr_thr,

    // Global 16-tap matched filter coefficient write port
    input  wire                  fir_cfg_wr_en,
    input  wire signed [15:0]    fir_cfg_coeffs [0:N_TAPS-1],

    // Runtime trigger & coincidence parameters
    input  wire [7:0]            cfg_peak_win,
    input  wire [7:0]            cfg_deadtime,
    input  wire [15:0]           cfg_coinc_win_us,
    input  wire [7:0]            cfg_coinc_min_hits,
    input  wire [7:0]            cfg_glitch_max_raw_width,
    input  wire                  flush_en,

    // TDM int32 I/Q stream input (up to 256 channels across 2 readout lines)
    input  wire                  in_valid,
    input  wire signed [31:0]    in_i,
    input  wire signed [31:0]    in_q,
    input  wire [CH_W-1:0]       in_ch,
    input  wire [1:0]            in_line_id,
    input  wire [63:0]           in_sample_idx,
    input  wire                  in_discont = 1'b0,

    // 256-bit (32-byte) AXI-Stream classified hardware event output
    output wire [255:0]          m_axis_ev_tdata,
    output wire [31:0]           m_axis_ev_tkeep,
    output wire                  m_axis_ev_tvalid,
    input  wire                  m_axis_ev_tready,
    output wire                  m_axis_ev_tlast,

    // Telemetry
    output wire [31:0]           cnt_sat_samples,
    output wire [31:0]           cnt_triggers,
    output wire [31:0]           cnt_ev_single,
    output wire [31:0]           cnt_ev_burst,
    output wire [31:0]           cnt_ev_glitch,
    output wire [31:0]           cnt_bursts,
    output wire [31:0]           cnt_dropped,
    output wire [31:0]           cnt_overload
);

    wire fir_init_done, trig_init_done;
    assign core_ready = fir_init_done & trig_init_done;

    // 5-stage delay matching af_phonon_proj_i32 latency (s0->s1->s2->s3->out)
    reg [4:0] discont_sr;
    always @(posedge clk) begin
        if (rst) discont_sr <= 5'd0;
        else     discont_sr <= {discont_sr[3:0], in_discont};
    end
    wire p_discont = discont_sr[4];

    // Proj -> FIR
    wire               p_valid;
    wire signed [31:0] p_proj;
    wire               p_sat;
    wire signed [31:0] p_thr;
    wire [CH_W-1:0]    p_ch;
    wire [1:0]         p_line_id;
    wire [63:0]        p_sample_idx;

    af_phonon_proj_i32 #(
        .N_CHANS(N_CHANS)
    ) u_proj (
        .clk             (clk),
        .rst             (rst),
        .cfg_wr_en       (cfg_wr_en),
        .cfg_wr_ch       (cfg_wr_ch),
        .cfg_wr_i0       (cfg_wr_i0),
        .cfg_wr_q0       (cfg_wr_q0),
        .cfg_wr_cos      (cfg_wr_cos),
        .cfg_wr_sin      (cfg_wr_sin),
        .cfg_wr_thr      (cfg_wr_thr),
        .in_valid        (in_valid & core_ready),
        .in_i            (in_i),
        .in_q            (in_q),
        .in_ch           (in_ch),
        .in_line_id      (in_line_id),
        .in_sample_idx   (in_sample_idx),
        .out_valid       (p_valid),
        .out_proj        (p_proj),
        .out_sat         (p_sat),
        .out_thr         (p_thr),
        .out_ch          (p_ch),
        .out_line_id     (p_line_id),
        .out_sample_idx  (p_sample_idx),
        .cnt_sat_samples (cnt_sat_samples)
    );

    // FIR -> Trig
    wire               f_valid;
    wire signed [31:0] f_y;
    wire               f_ready;
    wire               f_win_sat;
    wire               f_proj_above;
    wire [4:0]         f_win_raw_cnt;
    wire signed [31:0] f_thr;
    wire [CH_W-1:0]    f_ch;
    wire [1:0]         f_line_id;
    wire [63:0]        f_sample_idx;
    wire               f_discont;

    af_phonon_fir_i32 #(
        .N_CHANS   (N_CHANS),
        .N_TAPS    (N_TAPS),
        .FIR_SHIFT (FIR_SHIFT)
    ) u_fir (
        .clk                   (clk),
        .rst                   (rst),
        .init_done             (fir_init_done),
        .fir_cfg_wr_en         (fir_cfg_wr_en),
        .fir_cfg_coeffs        (fir_cfg_coeffs),
        .in_valid              (p_valid),
        .in_proj               (p_proj),
        .in_sat                (p_sat),
        .in_thr                (p_thr),
        .in_ch                 (p_ch),
        .in_line_id            (p_line_id),
        .in_sample_idx         (p_sample_idx),
        .in_discont            (p_discont),
        .out_valid             (f_valid),
        .out_y                 (f_y),
        .out_fir_ready         (f_ready),
        .out_win_sat           (f_win_sat),
        .out_proj_above_thr    (f_proj_above),
        .out_win_raw_above_cnt (f_win_raw_cnt),
        .out_thr               (f_thr),
        .out_ch                (f_ch),
        .out_line_id           (f_line_id),
        .out_sample_idx        (f_sample_idx),
        .out_discont           (f_discont)
    );

    // Trig -> Coinc
    wire               t_valid;
    wire [CH_W-1:0]    t_ch;
    wire [1:0]         t_line_id;
    wire [63:0]        t_trig_idx;
    wire [63:0]        t_peak_idx;
    wire signed [31:0] t_peak_val;
    wire [7:0]         t_rise_us;
    wire [7:0]         t_width_us;
    wire [7:0]         t_raw_width_us;
    wire               t_sat;

    af_phonon_trig_i32 #(
        .N_CHANS(N_CHANS)
    ) u_trig (
        .clk                  (clk),
        .rst                  (rst),
        .init_done            (trig_init_done),
        .cfg_peak_win         (cfg_peak_win),
        .cfg_deadtime         (cfg_deadtime),
        .in_valid             (f_valid),
        .in_y                 (f_y),
        .in_fir_ready         (f_ready),
        .in_win_sat           (f_win_sat),
        .in_proj_above_thr    (f_proj_above),
        .in_win_raw_above_cnt (f_win_raw_cnt),
        .in_thr               (f_thr),
        .in_ch                (f_ch),
        .in_line_id           (f_line_id),
        .in_sample_idx        (f_sample_idx),
        .in_discont           (f_discont),
        .ev_valid             (t_valid),
        .ev_ch                (t_ch),
        .ev_line_id           (t_line_id),
        .ev_trig_idx          (t_trig_idx),
        .ev_peak_idx          (t_peak_idx),
        .ev_peak_val          (t_peak_val),
        .ev_rise_us           (t_rise_us),
        .ev_width_us          (t_width_us),
        .ev_raw_width_us      (t_raw_width_us),
        .ev_sat               (t_sat),
        .cnt_triggers         (cnt_triggers)
    );

    // Coincidence & Burst Classifier
    af_phonon_coinc #(
        .N_CHANS     (N_CHANS),
        .MAX_CLUSTER (MAX_CLUSTER)
    ) u_coinc (
        .clk                      (clk),
        .rst                      (rst),
        .cfg_coinc_win_us         (cfg_coinc_win_us),
        .cfg_coinc_min_hits       (cfg_coinc_min_hits),
        .cfg_glitch_max_raw_width (cfg_glitch_max_raw_width),
        .cfg_peak_win             (cfg_peak_win),
        .stream_time_valid        (f_valid),
        .stream_sample_idx        (f_sample_idx),
        .flush_en                 (flush_en),
        .ev_valid                 (t_valid),
        .ev_ch                    (t_ch),
        .ev_line_id               (t_line_id),
        .ev_trig_idx              (t_trig_idx),
        .ev_peak_idx              (t_peak_idx),
        .ev_peak_val              (t_peak_val),
        .ev_rise_us               (t_rise_us),
        .ev_width_us              (t_width_us),
        .ev_raw_width_us          (t_raw_width_us),
        .ev_sat                   (t_sat),
        .m_axis_ev_tdata          (m_axis_ev_tdata),
        .m_axis_ev_tkeep          (m_axis_ev_tkeep),
        .m_axis_ev_tvalid         (m_axis_ev_tvalid),
        .m_axis_ev_tready         (m_axis_ev_tready),
        .m_axis_ev_tlast          (m_axis_ev_tlast),
        .cnt_ev_single            (cnt_ev_single),
        .cnt_ev_burst             (cnt_ev_burst),
        .cnt_ev_glitch            (cnt_ev_glitch),
        .cnt_bursts               (cnt_bursts),
        .cnt_dropped              (cnt_dropped),
        .cnt_overload             (cnt_overload)
    );

endmodule
`default_nettype wire
