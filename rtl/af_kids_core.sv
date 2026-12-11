`timescale 1ns / 1ps

// ApertureForge Stage B5: KIDs Top-Level Streaming DSP Core (250 MHz Domain, up to 1024 channels)
// ICD v1.0/v1.1 256-bit AXI-Stream I/Q + UDP Control Frame ingress -> Unpack (0xC001/0xC002 intercept)
// -> BRAM Projection -> BRAM 16-tap TDM FIR -> BRAM Per-channel Peak/Deadtime Trigger
// -> Event FIFO -> 256-bit (32-byte) AXI-Stream Event Egress.
module af_kids_core #(
    parameter int N_CHANS        = 1024,
    parameter int N_TAPS         = 16,
    parameter int PEAK_WIN       = 8,
    parameter int DEADTIME       = 24,
    parameter int EV_FIFO_DEPTH  = 256,
    parameter int USE_URAM       = 0
) (
    input  logic         clk,
    input  logic         rst,

    // 256-bit AXI-Stream ICD v1.0/v1.1 I/Q & Control ingress
    input  logic [255:0] s_axis_tdata,
    input  logic         s_axis_tvalid,
    output logic         s_axis_tready,
    input  logic         s_axis_tlast,
    input  logic         s_axis_tuser_gap,

    // 256-bit (32-byte) AXI-Stream KIDs Event egress (1 beat per event, tlast=1)
    output logic [255:0] m_axis_ev_tdata,
    output logic [31:0]  m_axis_ev_tkeep,
    output logic         m_axis_ev_tvalid,
    input  logic         m_axis_ev_tready,
    output logic         m_axis_ev_tlast,

    // Optional external runtime per-channel config write port (muxed with UDP 0xC001)
    input  logic                      cfg_wr_en,
    input  logic [$clog2(N_CHANS)-1:0] cfg_wr_ch,
    input  logic signed [15:0]        cfg_wr_i0,
    input  logic signed [15:0]        cfg_wr_q0,
    input  logic signed [15:0]        cfg_wr_cos,
    input  logic signed [15:0]        cfg_wr_sin,
    input  logic signed [31:0]        cfg_wr_thr,

    // Telemetry counters
    output logic [31:0]  cnt_in_pkts,
    output logic [31:0]  cnt_in_samples,
    output logic [31:0]  cnt_cfg_writes,
    output logic [31:0]  cnt_gap_resets,
    output logic [31:0]  cnt_sat_samples,
    output logic [31:0]  cnt_triggers,
    output logic [31:0]  cnt_deadtime_suppr,
    output logic [31:0]  cnt_ev_dropped
);

    localparam int CH_W  = $clog2(N_CHANS);
    localparam int PTR_W = $clog2(EV_FIFO_DEPTH);

    logic fir_init_done, trig_init_done;
    logic core_ready;
    assign core_ready = fir_init_done && trig_init_done;

    // Unpack -> Proj / FIR
    logic               u_valid, u_gap_first;
    logic signed [15:0] u_i, u_q;
    logic [CH_W-1:0]    u_ch;
    logic [15:0]        u_chan_id, u_cfg_epoch, u_stream_id;
    logic [63:0]        u_sample_idx;

    logic               u_cfg_wr_en;
    logic [CH_W-1:0]    u_cfg_wr_ch;
    logic signed [15:0] u_cfg_wr_i0, u_cfg_wr_q0, u_cfg_wr_cos, u_cfg_wr_sin;
    logic signed [31:0] u_cfg_wr_thr;

    logic               u_fir_cfg_wr_en;
    logic signed [15:0] u_fir_cfg_coeffs [0:N_TAPS-1];

    af_kids_unpack #(
        .N_CHANS (N_CHANS),
        .N_TAPS  (N_TAPS),
        .CH_W    (CH_W)
    ) u_unpack (
        .clk              (clk),
        .rst              (rst),
        .core_ready       (core_ready),
        .s_axis_tdata     (s_axis_tdata),
        .s_axis_tvalid    (s_axis_tvalid),
        .s_axis_tready    (s_axis_tready),
        .s_axis_tlast     (s_axis_tlast),
        .s_axis_tuser_gap (s_axis_tuser_gap),
        .out_valid        (u_valid),
        .out_i            (u_i),
        .out_q            (u_q),
        .out_ch           (u_ch),
        .out_chan_id      (u_chan_id),
        .out_sample_idx   (u_sample_idx),
        .out_cfg_epoch    (u_cfg_epoch),
        .out_stream_id    (u_stream_id),
        .out_gap_first    (u_gap_first),
        .cfg_wr_en        (u_cfg_wr_en),
        .cfg_wr_ch        (u_cfg_wr_ch),
        .cfg_wr_i0        (u_cfg_wr_i0),
        .cfg_wr_q0        (u_cfg_wr_q0),
        .cfg_wr_cos       (u_cfg_wr_cos),
        .cfg_wr_sin       (u_cfg_wr_sin),
        .cfg_wr_thr       (u_cfg_wr_thr),
        .fir_cfg_wr_en    (u_fir_cfg_wr_en),
        .fir_cfg_coeffs   (u_fir_cfg_coeffs),
        .cnt_in_pkts      (cnt_in_pkts),
        .cnt_in_samples   (cnt_in_samples),
        .cnt_cfg_writes   (cnt_cfg_writes)
    );

    // Mux external config write with UDP 0xC001 control frame write
    logic               proj_cfg_wr_en;
    logic [CH_W-1:0]    proj_cfg_wr_ch;
    logic signed [15:0] proj_cfg_wr_i0, proj_cfg_wr_q0, proj_cfg_wr_cos, proj_cfg_wr_sin;
    logic signed [31:0] proj_cfg_wr_thr;

    assign proj_cfg_wr_en  = cfg_wr_en || u_cfg_wr_en;
    assign proj_cfg_wr_ch  = cfg_wr_en ? cfg_wr_ch  : u_cfg_wr_ch;
    assign proj_cfg_wr_i0  = cfg_wr_en ? cfg_wr_i0  : u_cfg_wr_i0;
    assign proj_cfg_wr_q0  = cfg_wr_en ? cfg_wr_q0  : u_cfg_wr_q0;
    assign proj_cfg_wr_cos = cfg_wr_en ? cfg_wr_cos : u_cfg_wr_cos;
    assign proj_cfg_wr_sin = cfg_wr_en ? cfg_wr_sin : u_cfg_wr_sin;
    assign proj_cfg_wr_thr = cfg_wr_en ? cfg_wr_thr : u_cfg_wr_thr;

    // Proj -> FIR
    logic               p_valid, p_sat, p_gap_first;
    logic signed [15:0] p_proj;
    logic signed [31:0] p_thr;
    logic [CH_W-1:0]    p_ch;
    logic [15:0]        p_chan_id, p_cfg_epoch, p_stream_id;
    logic [63:0]        p_sample_idx;

    af_kids_proj #(
        .N_CHANS (N_CHANS),
        .CH_W    (CH_W)
    ) u_proj (
        .clk             (clk),
        .rst             (rst),
        .cfg_wr_en       (proj_cfg_wr_en),
        .cfg_wr_ch       (proj_cfg_wr_ch),
        .cfg_wr_i0       (proj_cfg_wr_i0),
        .cfg_wr_q0       (proj_cfg_wr_q0),
        .cfg_wr_cos      (proj_cfg_wr_cos),
        .cfg_wr_sin      (proj_cfg_wr_sin),
        .cfg_wr_thr      (proj_cfg_wr_thr),
        .in_valid        (u_valid),
        .in_i            (u_i),
        .in_q            (u_q),
        .in_ch           (u_ch),
        .in_chan_id      (u_chan_id),
        .in_sample_idx   (u_sample_idx),
        .in_cfg_epoch    (u_cfg_epoch),
        .in_stream_id    (u_stream_id),
        .in_gap_first    (u_gap_first),
        .out_valid       (p_valid),
        .out_proj        (p_proj),
        .out_sat         (p_sat),
        .out_thr         (p_thr),
        .out_ch          (p_ch),
        .out_chan_id     (p_chan_id),
        .out_sample_idx  (p_sample_idx),
        .out_cfg_epoch   (p_cfg_epoch),
        .out_stream_id   (p_stream_id),
        .out_gap_first   (p_gap_first),
        .cnt_sat_samples (cnt_sat_samples)
    );

    // FIR -> Trig
    logic               f_valid, f_fir_ready, f_win_sat, f_do_reset;
    logic signed [31:0] f_y, f_thr;
    logic [CH_W-1:0]    f_ch;
    logic [15:0]        f_chan_id, f_cfg_epoch, f_stream_id;
    logic [63:0]        f_sample_idx;

    af_kids_fir #(
        .N_CHANS   (N_CHANS),
        .N_TAPS    (N_TAPS),
        .CH_W      (CH_W),
        .USE_URAM (USE_URAM)
    ) u_fir (
        .clk            (clk),
        .rst            (rst),
        .init_done      (fir_init_done),
        .fir_cfg_wr_en  (u_fir_cfg_wr_en),
        .fir_cfg_coeffs (u_fir_cfg_coeffs),
        .in_valid       (p_valid),
        .in_proj        (p_proj),
        .in_sat         (p_sat),
        .in_thr         (p_thr),
        .in_ch          (p_ch),
        .in_chan_id     (p_chan_id),
        .in_sample_idx  (p_sample_idx),
        .in_cfg_epoch   (p_cfg_epoch),
        .in_stream_id   (p_stream_id),
        .in_gap_first   (p_gap_first),
        .out_valid      (f_valid),
        .out_y          (f_y),
        .out_fir_ready  (f_fir_ready),
        .out_win_sat    (f_win_sat),
        .out_do_reset   (f_do_reset),
        .out_thr        (f_thr),
        .out_ch         (f_ch),
        .out_chan_id    (f_chan_id),
        .out_sample_idx (f_sample_idx),
        .out_cfg_epoch  (f_cfg_epoch),
        .out_stream_id  (f_stream_id),
        .cnt_gap_resets (cnt_gap_resets)
    );

    // Trig -> Event FIFO
    logic         ev_push;
    logic [255:0] ev_din;

    af_kids_trig #(
        .N_CHANS   (N_CHANS),
        .CH_W      (CH_W),
        .PEAK_WIN  (PEAK_WIN),
        .DEADTIME  (DEADTIME),
        .USE_URAM (USE_URAM)
    ) u_trig (
        .clk                (clk),
        .rst                (rst),
        .init_done          (trig_init_done),
        .in_valid           (f_valid),
        .in_y               (f_y),
        .in_fir_ready       (f_fir_ready),
        .in_win_sat         (f_win_sat),
        .in_do_reset        (f_do_reset),
        .in_thr             (f_thr),
        .in_ch              (f_ch),
        .in_chan_id         (f_chan_id),
        .in_sample_idx      (f_sample_idx),
        .in_cfg_epoch       (f_cfg_epoch),
        .in_stream_id       (f_stream_id),
        .ev_valid           (ev_push),
        .ev_data            (ev_din),
        .cnt_triggers       (cnt_triggers),
        .cnt_deadtime_suppr (cnt_deadtime_suppr)
    );

    // Simple synchronous FWFT Event FIFO (256 x 256-bit = 8 KB)
    logic [255:0] fifo_mem [0:EV_FIFO_DEPTH-1];
    logic [PTR_W:0] wr_ptr, rd_ptr;
    logic fifo_empty, fifo_full;
    logic ev_pop;

    assign fifo_empty       = (wr_ptr == rd_ptr);
    assign fifo_full        = (wr_ptr[PTR_W] != rd_ptr[PTR_W]) &&
                              (wr_ptr[PTR_W-1:0] == rd_ptr[PTR_W-1:0]);
    assign m_axis_ev_tvalid = !fifo_empty;
    assign m_axis_ev_tdata  = fifo_mem[rd_ptr[PTR_W-1:0]];
    assign m_axis_ev_tkeep  = 32'hffff_ffff;
    assign m_axis_ev_tlast  = 1'b1;
    assign ev_pop           = m_axis_ev_tvalid && m_axis_ev_tready;

    always_ff @(posedge clk) begin
        if (rst) begin
            wr_ptr         <= '0;
            rd_ptr         <= '0;
            cnt_ev_dropped <= 32'd0;
        end else begin
            if (ev_push) begin
                if (!fifo_full) begin
                    fifo_mem[wr_ptr[PTR_W-1:0]] <= ev_din;
                    wr_ptr                      <= wr_ptr + 1'b1;
                end else begin
                    cnt_ev_dropped <= cnt_ev_dropped + 32'd1;
                end
            end
            if (ev_pop) begin
                rd_ptr <= rd_ptr + 1'b1;
            end
        end
    end

endmodule
