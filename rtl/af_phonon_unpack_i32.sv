`timescale 1ns / 1ps
`default_nettype none

// ApertureForge Phonon Track (Phase 3 P2): 256-bit AXI-Stream FAST_IQ int32 Unpacker & Control Interceptor
// - Strictly validates header fields (flags, sample_fmt==2, stream_id, n_chans, n_tsteps, chan_offset,
//   divisibility by 4, payload beat count == expected_beats on exact tlast) BEFORE committing any sample
//   or packet counter (atomic packet staging in 256x256-bit BRAM).
// - Detects per-line seq_num gaps, duplicates (dropped), out-of-order/late packets (dropped),
//   base_idx discontinuities, and cfg_epoch switches, asserting out_discont on step 0 of the resuming
//   packet so downstream FIR & Trigger FSMs invalidate stale pre-gap history.
// - Runtime UDP Control Frames:
//     * 16'hC001: Per-channel int32 calibration write (1+ payload beats)
//     * 16'hC002: Global 16-tap signed int16 FIR coefficients (exact 1 payload beat)
//     * 16'hC003: Trigger & coincidence runtime parameters (exact 1 payload beat)
//     * 16'hC004: End-of-window flush pulse (1-beat header-only or 1 payload beat)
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
    output reg                   out_discont,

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
    output reg                   cfg_flush_pulse,

    // Telemetry
    output reg  [31:0]           cnt_in_pkts,
    output reg  [31:0]           cnt_in_samples,
    output reg  [31:0]           cnt_cfg_writes,
    output reg  [31:0]           cnt_bad_pkts,
    output reg  [31:0]           cnt_seq_gaps,
    output reg  [31:0]           cnt_dup_pkts,
    output reg  [31:0]           cnt_ooo_pkts,
    output reg  [31:0]           cnt_epoch_switches,
    output reg  [31:0]           first_seq,
    output reg  [31:0]           last_seq,
    output reg  [63:0]           first_sidx,
    output reg  [63:0]           last_sidx
);

    localparam logic [15:0] FLAG_CFG_CHAN  = 16'hC001;
    localparam logic [15:0] FLAG_CFG_FIR   = 16'hC002;
    localparam logic [15:0] FLAG_CFG_COINC = 16'hC003;
    localparam logic [15:0] FLAG_CFG_FLUSH = 16'hC004;

    localparam logic [3:0] S_HDR        = 4'd0;
    localparam logic [3:0] S_PAY_BUF    = 4'd1;
    localparam logic [3:0] S_PAY_RD     = 4'd2;
    localparam logic [3:0] S_PAY_EMIT   = 4'd3;
    localparam logic [3:0] S_CFG_CHAN   = 4'd4;
    localparam logic [3:0] S_CFG_FIR    = 4'd5;
    localparam logic [3:0] S_CFG_COINC  = 4'd6;
    localparam logic [3:0] S_CFG_FLUSH  = 4'd7;
    localparam logic [3:0] S_DROP_PKT   = 4'd8;

    reg [3:0]   state;

    // Atomic packet staging buffer (256 x 256-bit = 8 KB = 2x RAMB36E2)
    (* ram_style = "block" *) reg [255:0] pkt_buf [0:255];
    reg [8:0]   buf_wr_cnt;
    reg [8:0]   buf_rd_idx;
    reg [255:0] beat_buf;
    reg [255:0] ram_rd_data;
    reg         ram_rd_en;
    reg [7:0]   ram_rd_addr;

    // Header latched fields
    reg [1:0]   hdr_line_id;
    reg [31:0]  hdr_seq_num;
    reg [63:0]  hdr_base_idx;
    reg [15:0]  hdr_cfg_epoch;
    reg [15:0]  hdr_chan_offset;
    reg [15:0]  hdr_n_chans;
    reg [15:0]  hdr_n_tsteps;
    reg [8:0]   hdr_exp_beats;
    reg         pkt_discont;

    reg [1:0]   slot_idx; // 0..3 (4 complex int32 I/Q samples per 256-bit beat)
    reg [15:0]  cur_ch_in_step;
    reg [15:0]  cur_step;

    // Per-line continuity tracking (line 0 & line 1)
    reg         line_seen       [0:1];
    reg [31:0]  line_last_seq   [0:1];
    reg [31:0]  line_exp_seq    [0:1];
    reg [15:0]  line_last_epoch [0:1];
    reg [63:0]  line_exp_sidx   [0:1];

    assign s_axis_tready = core_ready && (state != S_PAY_RD) && (state != S_PAY_EMIT);

    // Header field decode
    wire [15:0] in_stream_id   = s_axis_tdata[15:0];
    wire [15:0] in_flags       = s_axis_tdata[31:16];
    wire [31:0] in_seq_num     = s_axis_tdata[63:32];
    wire [63:0] in_base_idx    = s_axis_tdata[127:64];
    wire [15:0] in_cfg_epoch   = s_axis_tdata[143:128];
    wire [15:0] in_chan_offset = s_axis_tdata[159:144];
    wire [15:0] in_n_chans     = s_axis_tdata[175:160];
    wire [15:0] in_n_tsteps    = s_axis_tdata[191:176];
    wire [15:0] in_sample_fmt  = s_axis_tdata[207:192];

    (* use_dsp = "no" *) wire [12:0] in_total_samps = {5'd0, in_n_chans[7:0]} * {8'd0, in_n_tsteps[4:0]};
    wire [10:0] in_exp_beats11 = in_total_samps[12:2];
    wire [16:0] in_ch_end      = {1'b0, in_chan_offset} + {1'b0, in_n_chans};

    wire hdr_fast_valid =
        (in_flags[3:0] == 4'h4) &&
        ((in_flags & ~16'h0504) == 16'd0) &&
        (in_sample_fmt == 16'd2) &&
        (in_stream_id[15:1] == 15'd0) &&
        (in_n_chans >= 16'd1) &&
        (in_n_chans <= 16'(N_CHANS)) &&
        (in_n_tsteps >= 16'd1) &&
        (in_n_tsteps <= 16'd16) &&
        (in_total_samps[1:0] == 2'b00) &&
        (in_exp_beats11 >= 11'd1) &&
        (in_exp_beats11 <= 11'd256) &&
        (in_ch_end <= 17'd256) &&
        !s_axis_tlast;

    // BRAM write/read port
    wire pay_wr_en = (state == S_PAY_BUF) && s_axis_tvalid && s_axis_tready && (buf_wr_cnt < hdr_exp_beats);
    always @(posedge clk) begin
        if (pay_wr_en) begin
            pkt_buf[buf_wr_cnt[7:0]] <= s_axis_tdata;
        end
        if (ram_rd_en) begin
            ram_rd_data <= pkt_buf[ram_rd_addr];
        end
    end

    // Prefetch control for zero-bubble emit
    always_comb begin
        ram_rd_en   = 1'b0;
        ram_rd_addr = 8'd0;
        if (state == S_PAY_BUF && s_axis_tvalid && s_axis_tready && s_axis_tlast &&
            ((buf_wr_cnt + 9'd1) == hdr_exp_beats)) begin
            // Pre-read beat 0 while transitioning to S_PAY_RD
            ram_rd_en   = 1'b1;
            ram_rd_addr = 8'd0;
        end else if (state == S_PAY_EMIT && slot_idx == 2'd2 && ((buf_rd_idx + 9'd1) < hdr_exp_beats)) begin
            // Pre-read next beat so ram_rd_data is ready on slot_idx == 3
            ram_rd_en   = 1'b1;
            ram_rd_addr = buf_rd_idx[7:0] + 8'd1;
        end
    end

    // Current slot I/Q from beat_buf
    wire signed [31:0] slot_i = $signed(beat_buf[slot_idx*64 +: 32]);
    wire signed [31:0] slot_q = $signed(beat_buf[slot_idx*64 + 32 +: 32]);
    wire [15:0]        global_ch = hdr_chan_offset + cur_ch_in_step;

    // Sequence diff evaluation on packet commit
    wire        ln = hdr_line_id[0];
    wire signed [31:0] seq_diff = $signed(hdr_seq_num - line_exp_seq[ln]);

    integer k;
    always @(posedge clk) begin
        if (rst) begin
            state                    <= S_HDR;
            out_valid                <= 1'b0;
            out_discont              <= 1'b0;
            cfg_wr_en                <= 1'b0;
            fir_cfg_wr_en            <= 1'b0;
            cfg_flush_pulse          <= 1'b0;
            cfg_peak_win             <= 8'd16;
            cfg_deadtime             <= 8'd80;
            cfg_coinc_win_us         <= 16'd20;
            cfg_coinc_min_hits       <= 8'd3;
            cfg_glitch_max_raw_width <= 8'd2;
            cnt_in_pkts              <= 32'd0;
            cnt_in_samples           <= 32'd0;
            cnt_cfg_writes           <= 32'd0;
            cnt_bad_pkts             <= 32'd0;
            cnt_seq_gaps             <= 32'd0;
            cnt_dup_pkts             <= 32'd0;
            cnt_ooo_pkts             <= 32'd0;
            cnt_epoch_switches       <= 32'd0;
            first_seq                <= 32'd0;
            last_seq                 <= 32'd0;
            first_sidx               <= 64'd0;
            last_sidx                <= 64'd0;
            buf_wr_cnt               <= 9'd0;
            buf_rd_idx               <= 9'd0;
            pkt_discont              <= 1'b0;
            line_seen[0]             <= 1'b0;
            line_seen[1]             <= 1'b0;
            line_last_seq[0]         <= 32'd0;
            line_last_seq[1]         <= 32'd0;
            line_exp_seq[0]          <= 32'd0;
            line_exp_seq[1]          <= 32'd0;
            line_last_epoch[0]       <= 16'd0;
            line_last_epoch[1]       <= 16'd0;
            line_exp_sidx[0]         <= 64'd0;
            line_exp_sidx[1]         <= 64'd0;
        end else begin
            out_valid       <= 1'b0;
            out_discont     <= 1'b0;
            cfg_wr_en       <= 1'b0;
            fir_cfg_wr_en   <= 1'b0;
            cfg_flush_pulse <= 1'b0;

            case (state)
                S_HDR: begin
                    if (s_axis_tvalid && s_axis_tready) begin
                        if (in_flags == FLAG_CFG_CHAN) begin
                            if (s_axis_tlast) begin
                                cnt_bad_pkts <= cnt_bad_pkts + 32'd1;
                                state        <= S_HDR;
                            end else begin
                                state <= S_CFG_CHAN;
                            end
                        end else if (in_flags == FLAG_CFG_FIR) begin
                            if (s_axis_tlast) begin
                                cnt_bad_pkts <= cnt_bad_pkts + 32'd1;
                                state        <= S_HDR;
                            end else begin
                                state <= S_CFG_FIR;
                            end
                        end else if (in_flags == FLAG_CFG_COINC) begin
                            if (s_axis_tlast) begin
                                cnt_bad_pkts <= cnt_bad_pkts + 32'd1;
                                state        <= S_HDR;
                            end else begin
                                state <= S_CFG_COINC;
                            end
                        end else if (in_flags == FLAG_CFG_FLUSH) begin
                            if (s_axis_tlast) begin
                                cfg_flush_pulse <= 1'b1;
                                cnt_cfg_writes  <= cnt_cfg_writes + 32'd1;
                                state           <= S_HDR;
                            end else begin
                                state <= S_CFG_FLUSH;
                            end
                        end else if (hdr_fast_valid) begin
                            hdr_line_id     <= in_stream_id[1:0];
                            hdr_seq_num     <= in_seq_num;
                            hdr_base_idx    <= in_base_idx;
                            hdr_cfg_epoch   <= in_cfg_epoch;
                            hdr_chan_offset <= in_chan_offset;
                            hdr_n_chans     <= in_n_chans;
                            hdr_n_tsteps    <= in_n_tsteps;
                            hdr_exp_beats   <= in_exp_beats11[8:0];
                            buf_wr_cnt      <= 9'd0;
                            state           <= S_PAY_BUF;
                        end else begin
                            cnt_bad_pkts <= cnt_bad_pkts + 32'd1;
                            state        <= s_axis_tlast ? S_HDR : S_DROP_PKT;
                        end
                    end
                end

                S_PAY_BUF: begin
                    if (s_axis_tvalid && s_axis_tready) begin
                        if (s_axis_tlast) begin
                            if ((buf_wr_cnt + 9'd1) == hdr_exp_beats) begin
                                // Structurally valid packet: evaluate seq / epoch / base_idx
                                if (!line_seen[ln]) begin
                                    line_seen[ln]       <= 1'b1;
                                    line_last_seq[ln]   <= hdr_seq_num;
                                    line_exp_seq[ln]    <= hdr_seq_num + 32'd1;
                                    line_last_epoch[ln] <= hdr_cfg_epoch;
                                    line_exp_sidx[ln]   <= hdr_base_idx + {48'd0, hdr_n_tsteps};
                                    pkt_discont         <= 1'b1;
                                    if (cnt_in_pkts == 32'd0) begin
                                        first_seq  <= hdr_seq_num;
                                        first_sidx <= hdr_base_idx;
                                    end
                                    last_seq       <= hdr_seq_num;
                                    last_sidx      <= hdr_base_idx + {48'd0, hdr_n_tsteps} - 64'd1;
                                    cnt_in_pkts    <= cnt_in_pkts + 32'd1;
                                    buf_rd_idx     <= 9'd0;
                                    cur_ch_in_step <= 16'd0;
                                    cur_step       <= 16'd0;
                                    if (hdr_exp_beats == 9'd1) begin
                                        beat_buf <= s_axis_tdata;
                                        slot_idx <= 2'd0;
                                        state    <= S_PAY_EMIT;
                                    end else begin
                                        state    <= S_PAY_RD;
                                    end
                                end else if (hdr_cfg_epoch != line_last_epoch[ln]) begin
                                    cnt_epoch_switches  <= cnt_epoch_switches + 32'd1;
                                    line_last_seq[ln]   <= hdr_seq_num;
                                    line_exp_seq[ln]    <= hdr_seq_num + 32'd1;
                                    line_last_epoch[ln] <= hdr_cfg_epoch;
                                    line_exp_sidx[ln]   <= hdr_base_idx + {48'd0, hdr_n_tsteps};
                                    pkt_discont         <= 1'b1;
                                    last_seq            <= hdr_seq_num;
                                    last_sidx           <= hdr_base_idx + {48'd0, hdr_n_tsteps} - 64'd1;
                                    cnt_in_pkts         <= cnt_in_pkts + 32'd1;
                                    buf_rd_idx          <= 9'd0;
                                    cur_ch_in_step      <= 16'd0;
                                    cur_step            <= 16'd0;
                                    if (hdr_exp_beats == 9'd1) begin
                                        beat_buf <= s_axis_tdata;
                                        slot_idx <= 2'd0;
                                        state    <= S_PAY_EMIT;
                                    end else begin
                                        state    <= S_PAY_RD;
                                    end
                                end else if (hdr_seq_num == line_last_seq[ln]) begin
                                    cnt_dup_pkts <= cnt_dup_pkts + 32'd1;
                                    state        <= S_HDR;
                                end else if (seq_diff < 32'sd0) begin
                                    cnt_ooo_pkts <= cnt_ooo_pkts + 32'd1;
                                    state        <= S_HDR;
                                end else begin
                                    if (seq_diff > 32'sd0) begin
                                        cnt_seq_gaps <= cnt_seq_gaps + 32'd1;
                                    end
                                    pkt_discont         <= (seq_diff > 32'sd0) || (hdr_base_idx != line_exp_sidx[ln]);
                                    line_last_seq[ln]   <= hdr_seq_num;
                                    line_exp_seq[ln]    <= hdr_seq_num + 32'd1;
                                    line_exp_sidx[ln]   <= hdr_base_idx + {48'd0, hdr_n_tsteps};
                                    last_seq            <= hdr_seq_num;
                                    last_sidx           <= hdr_base_idx + {48'd0, hdr_n_tsteps} - 64'd1;
                                    cnt_in_pkts         <= cnt_in_pkts + 32'd1;
                                    buf_rd_idx          <= 9'd0;
                                    cur_ch_in_step      <= 16'd0;
                                    cur_step            <= 16'd0;
                                    if (hdr_exp_beats == 9'd1) begin
                                        beat_buf <= s_axis_tdata;
                                        slot_idx <= 2'd0;
                                        state    <= S_PAY_EMIT;
                                    end else begin
                                        state    <= S_PAY_RD;
                                    end
                                end
                            end else begin
                                // Truncated packet: reject atomically
                                cnt_bad_pkts <= cnt_bad_pkts + 32'd1;
                                state        <= S_HDR;
                            end
                        end else begin
                            if ((buf_wr_cnt + 9'd1) >= hdr_exp_beats) begin
                                // Oversized packet (missing tlast at expected end): drop rest
                                cnt_bad_pkts <= cnt_bad_pkts + 32'd1;
                                state        <= S_DROP_PKT;
                            end else begin
                                buf_wr_cnt <= buf_wr_cnt + 9'd1;
                            end
                        end
                    end
                end

                S_PAY_RD: begin
                    // ram_rd_data now holds beat 0 (note: if hdr_exp_beats==1, pkt_buf[0] was just written
                    // on the prior cycle, so handle 1-beat packet safely by latching ram_rd_data? Wait:
                    // on a 1-beat packet, pay_wr_en wrote pkt_buf[0] on the same edge as ram_rd_en read it!
                    // To avoid read-during-write ambiguity on 1-beat packets, latch s_axis_tdata directly
                    // when hdr_exp_beats==1 or just read on S_PAY_RD! Let's handle beat_buf cleanly below.)
                    beat_buf <= ram_rd_data;
                    slot_idx <= 2'd0;
                    state    <= S_PAY_EMIT;
                end

                S_PAY_EMIT: begin
                    if (cur_step < hdr_n_tsteps) begin
                        out_valid      <= 1'b1;
                        out_i          <= slot_i;
                        out_q          <= slot_q;
                        out_ch         <= global_ch[CH_W-1:0];
                        out_line_id    <= hdr_line_id;
                        out_sample_idx <= hdr_base_idx + {48'd0, cur_step};
                        out_discont    <= pkt_discont && (cur_step == 16'd0);
                        cnt_in_samples <= cnt_in_samples + 32'd1;

                        if ((cur_ch_in_step + 16'd1) >= hdr_n_chans) begin
                            cur_ch_in_step <= 16'd0;
                            cur_step       <= cur_step + 16'd1;
                        end else begin
                            cur_ch_in_step <= cur_ch_in_step + 16'd1;
                        end
                    end

                    if (slot_idx == 2'd3) begin
                        if ((buf_rd_idx + 9'd1) >= hdr_exp_beats) begin
                            state <= S_HDR;
                        end else begin
                            buf_rd_idx <= buf_rd_idx + 9'd1;
                            beat_buf   <= ram_rd_data;
                            slot_idx   <= 2'd0;
                        end
                    end else begin
                        slot_idx <= slot_idx + 2'd1;
                    end
                end

                S_CFG_CHAN: begin
                    if (s_axis_tvalid && s_axis_tready) begin
                        if (s_axis_tdata[15:0] == 16'hFFFF) begin
                            // Padding entry: no-op
                        end else if (s_axis_tdata[15:0] < 16'(N_CHANS)) begin
                            cfg_wr_en      <= 1'b1;
                            cfg_wr_ch      <= s_axis_tdata[CH_W-1:0];
                            cfg_wr_cos     <= $signed(s_axis_tdata[31:16]);
                            cfg_wr_sin     <= $signed(s_axis_tdata[47:32]);
                            cfg_wr_i0      <= $signed(s_axis_tdata[95:64]);
                            cfg_wr_q0      <= $signed(s_axis_tdata[127:96]);
                            cfg_wr_thr     <= $signed(s_axis_tdata[159:128]);
                            cnt_cfg_writes <= cnt_cfg_writes + 32'd1;
                        end else begin
                            cnt_bad_pkts <= cnt_bad_pkts + 32'd1;
                        end
                        if (s_axis_tlast) state <= S_HDR;
                    end
                end

                S_CFG_FIR: begin
                    if (s_axis_tvalid && s_axis_tready) begin
                        if (s_axis_tlast) begin
                            fir_cfg_wr_en  <= 1'b1;
                            for (k = 0; k < N_TAPS; k = k + 1) begin
                                fir_cfg_coeffs[k] <= $signed(s_axis_tdata[k*16 +: 16]);
                            end
                            cnt_cfg_writes <= cnt_cfg_writes + 32'd1;
                            state          <= S_HDR;
                        end else begin
                            cnt_bad_pkts <= cnt_bad_pkts + 32'd1;
                            state        <= S_DROP_PKT;
                        end
                    end
                end

                S_CFG_COINC: begin
                    if (s_axis_tvalid && s_axis_tready) begin
                        if (s_axis_tlast) begin
                            cfg_peak_win             <= s_axis_tdata[7:0];
                            cfg_deadtime             <= s_axis_tdata[15:8];
                            cfg_coinc_win_us         <= s_axis_tdata[31:16];
                            cfg_coinc_min_hits       <= s_axis_tdata[39:32];
                            cfg_glitch_max_raw_width <= s_axis_tdata[47:40];
                            cnt_cfg_writes           <= cnt_cfg_writes + 32'd1;
                            state                    <= S_HDR;
                        end else begin
                            cnt_bad_pkts <= cnt_bad_pkts + 32'd1;
                            state        <= S_DROP_PKT;
                        end
                    end
                end

                S_CFG_FLUSH: begin
                    if (s_axis_tvalid && s_axis_tready) begin
                        if (s_axis_tlast) begin
                            cfg_flush_pulse <= 1'b1;
                            cnt_cfg_writes  <= cnt_cfg_writes + 32'd1;
                            state           <= S_HDR;
                        end else begin
                            cnt_bad_pkts <= cnt_bad_pkts + 32'd1;
                            state        <= S_DROP_PKT;
                        end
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
