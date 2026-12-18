`timescale 1ns / 1ps
`default_nettype none

// ApertureForge Phonon Track (Phase 1b): 256-bit AXI-Stream FAST_IQ int32 Unpacker & Control Interceptor
// - Consumes 32-byte little-endian versioned FAST_IQ packets (flags[3:0] == 4'h4) carrying
//   time-major {int32 I, int32 Q} samples (4 complex samples per 256-bit beat) across 2 readout lines.
// - Header (Beat 0, 256 bits, aligned 1:1 with real T510 ICD v1.2 / af_kids_unpack / t510_fast_iq_packer):
//     [15:0]    stream_id   ([1:0] = line_id: 0 or 1)
//     [31:16]   flags       (low nibble 4'h4 = FAST_IQ int32; 16'hC001/C002/C003 = runtime control)
//     [63:32]   seq_num     (uint32)
//     [127:64]  base_idx    (uint64, 1 us sample index of first time step in packet)
//     [143:128] cfg_epoch   (uint16)
//     [159:144] chan_offset (uint16, global channel base, e.g. 0 for line 0, 128 for line 1)
//     [175:160] n_chans     (uint16, active resonators in packet, 1..128)
//     [191:176] n_tsteps    (uint16, consecutive time steps in packet)
//     [207:192] sample_fmt  (uint16, 2 = int32 I+Q)
//     [223:208] rf_ch_id    (uint16)
//     [255:224] pps_sec     (uint32)
// - Runtime UDP Control Frames (intercepted without touching data pipeline):
//     * flags == 16'hC001: Per-channel int32 calibration write (2 x 128-bit entries per 256-bit beat):
//         entry[15:0]   = ch_id (uint16; 16'hFFFF = skip/padding entry)
//         entry[31:16]  = cos_q15 (int16)
//         entry[47:32]  = sin_q15 (int16)
//         entry[63:48]  = reserved
//         entry[95:64]  = i0 (int32)
//         entry[127:96] = q0 (int32)
//         WAIT: thr also needed -> use 1 full 256-bit beat per channel config (clean, zero packing hacks):
//         beat[15:0]    = ch_id
//         beat[31:16]   = cos_q15
//         beat[47:32]   = sin_q15
//         beat[63:48]   = reserved
//         beat[95:64]   = i0 (int32)
//         beat[127:96]  = q0 (int32)
//         beat[159:128] = thr (int32)
//     * flags == 16'hC002: Global 16-tap signed int16 FIR coefficients (1 beat = 16 x 16b)
//     * flags == 16'hC003: Trigger & coincidence runtime parameters (1 beat):
//         beat[7:0]   = peak_win
//         beat[15:8]  = deadtime
//         beat[31:16] = coinc_win_us
//         beat[39:32] = coinc_min_hits
//         beat[47:40] = glitch_max_raw_width
module af_phonon_unpack_i32 #(
    parameter int N_CHANS = 256,
    parameter int N_TAPS  = 16,
    parameter int CH_W    = $clog2(N_CHANS)
) (
    input  wire                  clk,
    input  wire                  rst,
    input  wire                  core_ready,

    // 256-bit AXI-Stream FAST_IQ / Control ingress
    input  wire [255:0]          s_axis_tdata,
    input  wire                  s_axis_tvalid,
    output wire                  s_axis_tready,
    input  wire                  s_axis_tlast,

    // 1-sample/cycle TDM output to af_phonon_core
    output reg                   out_valid,
    output reg  signed [31:0]    out_i,
    output reg  signed [31:0]    out_q,
    output reg  [CH_W-1:0]       out_ch,
    output reg  [1:0]            out_line_id,
    output reg  [63:0]           out_sample_idx,

    // Runtime per-channel config write (from 0xC001)
    output reg                   cfg_wr_en,
    output reg  [CH_W-1:0]       cfg_wr_ch,
    output reg  signed [31:0]    cfg_wr_i0,
    output reg  signed [31:0]    cfg_wr_q0,
    output reg  signed [15:0]    cfg_wr_cos,
    output reg  signed [15:0]    cfg_wr_sin,
    output reg  signed [31:0]    cfg_wr_thr,

    // Runtime 16-tap FIR coeff write (from 0xC002)
    output reg                   fir_cfg_wr_en,
    output reg  signed [15:0]    fir_cfg_coeffs [0:N_TAPS-1],

    // Runtime trigger/coincidence params (from 0xC003, with safe defaults)
    output reg  [7:0]            cfg_peak_win,
    output reg  [7:0]            cfg_deadtime,
    output reg  [15:0]           cfg_coinc_win_us,
    output reg  [7:0]            cfg_coinc_min_hits,
    output reg  [7:0]            cfg_glitch_max_raw_width,

    // Telemetry
    output reg  [31:0]           cnt_in_pkts,
    output reg  [31:0]           cnt_in_samples,
    output reg  [31:0]           cnt_cfg_writes,
    output reg  [31:0]           cnt_bad_pkts
);

    localparam logic [15:0] FLAG_CFG_CHAN  = 16'hC001;
    localparam logic [15:0] FLAG_CFG_FIR   = 16'hC002;
    localparam logic [15:0] FLAG_CFG_COINC = 16'hC003;

    localparam logic [2:0] S_HDR       = 3'd0;
    localparam logic [2:0] S_PAY_WAIT  = 3'd1;
    localparam logic [2:0] S_PAY_EMIT  = 3'd2;
    localparam logic [2:0] S_CFG_CHAN  = 3'd3;
    localparam logic [2:0] S_CFG_FIR   = 3'd4;
    localparam logic [2:0] S_CFG_COINC = 3'd5;
    localparam logic [2:0] S_DROP_PKT  = 3'd6;

    reg [2:0]   state;
    reg [1:0]   hdr_line_id;
    reg [63:0]  hdr_base_idx;
    reg [15:0]  hdr_chan_offset;
    reg [15:0]  hdr_n_chans;
    reg [15:0]  hdr_n_tsteps;

    reg [255:0] beat_buf;
    reg         beat_is_last;
    reg [1:0]   slot_idx; // 0..3 (4 complex int32 I/Q samples per 256-bit beat)
    reg [15:0]  cur_ch_in_step;
    reg [15:0]  cur_step;

    assign s_axis_tready = core_ready && (state != S_PAY_EMIT);

    wire [15:0] in_flags       = s_axis_tdata[31:16];
    wire [1:0]  in_line        = s_axis_tdata[1:0];
    wire [63:0] in_base_idx    = s_axis_tdata[127:64];
    wire [15:0] in_chan_offset = s_axis_tdata[159:144];
    wire [15:0] in_n_chans     = s_axis_tdata[175:160];
    wire [15:0] in_n_tsteps    = s_axis_tdata[191:176];

    // Current slot I/Q from beat_buf
    wire signed [31:0] slot_i = $signed(beat_buf[slot_idx*64 +: 32]);
    wire signed [31:0] slot_q = $signed(beat_buf[slot_idx*64 + 32 +: 32]);
    wire [15:0]        global_ch = hdr_chan_offset + cur_ch_in_step;

    integer k;
    always @(posedge clk) begin
        if (rst) begin
            state                    <= S_HDR;
            out_valid                <= 1'b0;
            cfg_wr_en                <= 1'b0;
            fir_cfg_wr_en            <= 1'b0;
            cfg_peak_win             <= 8'd16;
            cfg_deadtime             <= 8'd80;
            cfg_coinc_win_us         <= 16'd20;
            cfg_coinc_min_hits       <= 8'd3;
            cfg_glitch_max_raw_width <= 8'd2;
            cnt_in_pkts              <= 32'd0;
            cnt_in_samples           <= 32'd0;
            cnt_cfg_writes           <= 32'd0;
            cnt_bad_pkts             <= 32'd0;
        end else begin
            out_valid     <= 1'b0;
            cfg_wr_en     <= 1'b0;
            fir_cfg_wr_en <= 1'b0;

            case (state)
                S_HDR: begin
                    if (s_axis_tvalid && s_axis_tready) begin
                        if (in_flags == FLAG_CFG_CHAN) begin
                            state <= s_axis_tlast ? S_HDR : S_CFG_CHAN;
                        end else if (in_flags == FLAG_CFG_FIR) begin
                            state <= s_axis_tlast ? S_HDR : S_CFG_FIR;
                        end else if (in_flags == FLAG_CFG_COINC) begin
                            state <= s_axis_tlast ? S_HDR : S_CFG_COINC;
                        end else if ((in_flags[3:0] == 4'h4) && (in_n_chans > 16'd0) && (in_n_tsteps > 16'd0)) begin
                            hdr_line_id     <= in_line;
                            hdr_base_idx    <= in_base_idx;
                            hdr_chan_offset <= in_chan_offset;
                            hdr_n_chans     <= in_n_chans;
                            hdr_n_tsteps    <= in_n_tsteps;
                            cur_ch_in_step  <= 16'd0;
                            cur_step        <= 16'd0;
                            cnt_in_pkts     <= cnt_in_pkts + 32'd1;
                            state           <= s_axis_tlast ? S_HDR : S_PAY_WAIT;
                        end else begin
                            cnt_bad_pkts <= cnt_bad_pkts + 32'd1;
                            state        <= s_axis_tlast ? S_HDR : S_DROP_PKT;
                        end
                    end
                end

                S_PAY_WAIT: begin
                    if (s_axis_tvalid && s_axis_tready) begin
                        beat_buf     <= s_axis_tdata;
                        beat_is_last <= s_axis_tlast;
                        slot_idx     <= 2'd0;
                        state        <= S_PAY_EMIT;
                    end
                end

                S_PAY_EMIT: begin
                    if (cur_step < hdr_n_tsteps) begin
                        out_valid      <= 1'b1;
                        out_i          <= slot_i;
                        out_q          <= slot_q;
                        out_ch         <= global_ch[CH_W-1:0];
                        out_line_id    <= hdr_line_id;
                        out_sample_idx <= hdr_base_idx + {48'd0, cur_step};
                        cnt_in_samples <= cnt_in_samples + 32'd1;

                        if ((cur_ch_in_step + 16'd1) >= hdr_n_chans) begin
                            cur_ch_in_step <= 16'd0;
                            cur_step       <= cur_step + 16'd1;
                        end else begin
                            cur_ch_in_step <= cur_ch_in_step + 16'd1;
                        end
                    end

                    if (slot_idx == 2'd3) begin
                        state <= beat_is_last ? S_HDR : S_PAY_WAIT;
                    end else begin
                        slot_idx <= slot_idx + 2'd1;
                    end
                end

                S_CFG_CHAN: begin
                    if (s_axis_tvalid && s_axis_tready) begin
                        cfg_wr_en      <= 1'b1;
                        cfg_wr_ch      <= s_axis_tdata[CH_W-1:0];
                        cfg_wr_cos     <= $signed(s_axis_tdata[31:16]);
                        cfg_wr_sin     <= $signed(s_axis_tdata[47:32]);
                        cfg_wr_i0      <= $signed(s_axis_tdata[95:64]);
                        cfg_wr_q0      <= $signed(s_axis_tdata[127:96]);
                        cfg_wr_thr     <= $signed(s_axis_tdata[159:128]);
                        cnt_cfg_writes <= cnt_cfg_writes + 32'd1;
                        if (s_axis_tlast) state <= S_HDR;
                    end
                end

                S_CFG_FIR: begin
                    if (s_axis_tvalid && s_axis_tready) begin
                        fir_cfg_wr_en  <= 1'b1;
                        for (k = 0; k < N_TAPS; k = k + 1) begin
                            fir_cfg_coeffs[k] <= $signed(s_axis_tdata[k*16 +: 16]);
                        end
                        cnt_cfg_writes <= cnt_cfg_writes + 32'd1;
                        if (s_axis_tlast) state <= S_HDR;
                    end
                end

                S_CFG_COINC: begin
                    if (s_axis_tvalid && s_axis_tready) begin
                        cfg_peak_win             <= s_axis_tdata[7:0];
                        cfg_deadtime             <= s_axis_tdata[15:8];
                        cfg_coinc_win_us         <= s_axis_tdata[31:16];
                        cfg_coinc_min_hits       <= s_axis_tdata[39:32];
                        cfg_glitch_max_raw_width <= s_axis_tdata[47:40];
                        cnt_cfg_writes           <= cnt_cfg_writes + 32'd1;
                        if (s_axis_tlast) state <= S_HDR;
                    end
                end

                S_DROP_PKT: begin
                    if (s_axis_tvalid && s_axis_tready && s_axis_tlast) begin
                        state <= S_HDR;
                    end
                end

                default: state <= S_HDR;
            endcase
        end
    end

endmodule
`default_nettype wire
