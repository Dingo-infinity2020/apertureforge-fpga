`timescale 1ns / 1ps

// ApertureForge Stage B5: KIDs ICD v1.1 256-bit AXI-Stream Unpacker (up to 1024 channels)
// - Parses 32-byte little-endian header (Beat 0) + time-major {int16 I, int16 Q} payload beats.
// - Supports variable n_chans (multiples of 16, up to N_CHANS=1024) and chan_offset.
// - Intercepts online UDP Control Frames (without disturbing data seq_num tracking):
//     * flags == 16'hC001: Per-channel config write (2 x 128-bit entries per 256-bit beat)
//     * flags == 16'hC002: Global 16-tap FIR coefficients write (16 x int16 in 1 beat)
// - Holds s_axis_tready=0 during the 4 us BRAM reset sweep (core_ready=0).
module af_kids_unpack #(
    parameter int N_CHANS = 1024,
    parameter int N_TAPS  = 16,
    parameter int CH_W    = $clog2(N_CHANS)
) (
    input  logic                 clk,
    input  logic                 rst,
    input  logic                 core_ready,

    // 256-bit AXI-Stream ICD v1.0/v1.1 packet input
    input  logic [255:0]         s_axis_tdata,
    input  logic                 s_axis_tvalid,
    output logic                 s_axis_tready,
    input  logic                 s_axis_tlast,
    input  logic                 s_axis_tuser_gap,

    // 1-sample/cycle TDM output
    output logic                 out_valid,
    output logic signed [15:0]   out_i,
    output logic signed [15:0]   out_q,
    output logic [CH_W-1:0]      out_ch,
    output logic [15:0]          out_chan_id,
    output logic [63:0]          out_sample_idx,
    output logic [15:0]          out_cfg_epoch,
    output logic [15:0]          out_stream_id,
    output logic                 out_gap_first,

    // Runtime per-channel config write port (from flags=0xC001)
    output logic                 cfg_wr_en,
    output logic [CH_W-1:0]      cfg_wr_ch,
    output logic signed [15:0]   cfg_wr_i0,
    output logic signed [15:0]   cfg_wr_q0,
    output logic signed [15:0]   cfg_wr_cos,
    output logic signed [15:0]   cfg_wr_sin,
    output logic signed [31:0]   cfg_wr_thr,

    // Runtime global 16-tap FIR coeff write port (from flags=0xC002)
    output logic                 fir_cfg_wr_en,
    output logic signed [15:0]   fir_cfg_coeffs [0:N_TAPS-1],

    // Telemetry
    output logic [31:0]          cnt_in_pkts,
    output logic [31:0]          cnt_in_samples,
    output logic [31:0]          cnt_cfg_writes
);

    localparam logic [15:0] FLAG_CFG_CHAN = 16'hC001;
    localparam logic [15:0] FLAG_CFG_FIR  = 16'hC002;

    typedef enum logic [2:0] {
        S_HDR         = 3'd0,
        S_PAY_WAIT    = 3'd1,
        S_PAY_EMIT    = 3'd2,
        S_CFG_CHAN_LO = 3'd3,
        S_CFG_CHAN_HI = 3'd4,
        S_CFG_FIR     = 3'd5
    } state_t;

    state_t      state;
    logic [15:0] hdr_stream_id;
    logic [63:0] hdr_base_idx;
    logic [15:0] hdr_cfg_epoch;
    logic [15:0] hdr_chan_offset;
    logic [15:0] hdr_n_chans;
    logic        pkt_gap;

    logic        seq_seen;
    logic [31:0] expected_seq;

    logic [255:0] beat_buf;
    logic         beat_is_last;
    logic [2:0]   lane_idx;
    logic [15:0]  cur_ch_rel;
    logic [15:0]  cur_dt;

    always_comb begin
        if (!core_ready) begin
            s_axis_tready = 1'b0;
        end else begin
            case (state)
                S_HDR:         s_axis_tready = 1'b1;
                S_PAY_WAIT:    s_axis_tready = 1'b1;
                S_PAY_EMIT:    s_axis_tready = (lane_idx == 3'd7) && (!beat_is_last);
                S_CFG_CHAN_LO: s_axis_tready = 1'b1;
                S_CFG_CHAN_HI: s_axis_tready = 1'b0;
                S_CFG_FIR:     s_axis_tready = 1'b1;
                default:       s_axis_tready = 1'b0;
            endcase
        end
    end

    logic [31:0] cur_word;
    always_comb begin
        cur_word = beat_buf[lane_idx * 32 +: 32];
    end

    logic [15:0] chan_id_full;
    always_comb begin
        chan_id_full = hdr_chan_offset + cur_ch_rel;
    end

    integer k;
    always_ff @(posedge clk) begin
        if (rst) begin
            state           <= S_HDR;
            hdr_stream_id   <= 16'd0;
            hdr_base_idx    <= 64'd0;
            hdr_cfg_epoch   <= 16'd0;
            hdr_chan_offset <= 16'd0;
            hdr_n_chans     <= 16'(N_CHANS);
            pkt_gap         <= 1'b0;
            seq_seen        <= 1'b0;
            expected_seq    <= 32'd0;
            beat_buf        <= 256'd0;
            beat_is_last    <= 1'b0;
            lane_idx        <= 3'd0;
            cur_ch_rel      <= 16'd0;
            cur_dt          <= 16'd0;
            out_valid       <= 1'b0;
            out_i           <= 16'sd0;
            out_q           <= 16'sd0;
            out_ch          <= '0;
            out_chan_id     <= 16'd0;
            out_sample_idx  <= 64'd0;
            out_cfg_epoch   <= 16'd0;
            out_stream_id   <= 16'd0;
            out_gap_first   <= 1'b0;
            cfg_wr_en       <= 1'b0;
            cfg_wr_ch       <= '0;
            cfg_wr_i0       <= 16'sd0;
            cfg_wr_q0       <= 16'sd0;
            cfg_wr_cos      <= 16'sd0;
            cfg_wr_sin      <= 16'sd0;
            cfg_wr_thr      <= 32'sd0;
            fir_cfg_wr_en   <= 1'b0;
            for (k = 0; k < N_TAPS; k = k + 1) begin
                fir_cfg_coeffs[k] <= 16'sd0;
            end
            cnt_in_pkts     <= 32'd0;
            cnt_in_samples  <= 32'd0;
            cnt_cfg_writes  <= 32'd0;
        end else begin
            out_valid     <= 1'b0;
            cfg_wr_en     <= 1'b0;
            fir_cfg_wr_en <= 1'b0;

            case (state)
                S_HDR: begin
                    if (core_ready && s_axis_tvalid) begin
                        if (s_axis_tdata[31:16] == FLAG_CFG_CHAN) begin
                            if (!s_axis_tlast) state <= S_CFG_CHAN_LO;
                        end else if (s_axis_tdata[31:16] == FLAG_CFG_FIR) begin
                            if (!s_axis_tlast) state <= S_CFG_FIR;
                        end else begin
                            hdr_stream_id   <= s_axis_tdata[15:0];
                            hdr_base_idx    <= s_axis_tdata[127:64];
                            hdr_cfg_epoch   <= s_axis_tdata[143:128];
                            hdr_chan_offset <= s_axis_tdata[159:144];
                            hdr_n_chans     <= (s_axis_tdata[175:160] == 16'd0) ? 16'(N_CHANS) : s_axis_tdata[175:160];
                            pkt_gap         <= s_axis_tuser_gap || (seq_seen && (s_axis_tdata[63:32] != expected_seq));
                            seq_seen        <= 1'b1;
                            expected_seq    <= s_axis_tdata[63:32] + 32'd1;
                            cur_ch_rel      <= 16'd0;
                            cur_dt          <= 16'd0;
                            cnt_in_pkts     <= cnt_in_pkts + 32'd1;
                            if (!s_axis_tlast) begin
                                state <= S_PAY_WAIT;
                            end
                        end
                    end
                end

                S_CFG_CHAN_LO: begin
                    if (s_axis_tvalid) begin
                        beat_buf     <= s_axis_tdata;
                        beat_is_last <= s_axis_tlast;
                        // Entry 0 in [127:0]
                        if (s_axis_tdata[112]) begin
                            cfg_wr_en      <= 1'b1;
                            cfg_wr_ch      <= s_axis_tdata[CH_W-1:0];
                            cfg_wr_i0      <= $signed(s_axis_tdata[31:16]);
                            cfg_wr_q0      <= $signed(s_axis_tdata[47:32]);
                            cfg_wr_cos     <= $signed(s_axis_tdata[63:48]);
                            cfg_wr_sin     <= $signed(s_axis_tdata[79:64]);
                            cfg_wr_thr     <= $signed(s_axis_tdata[111:80]);
                            cnt_cfg_writes <= cnt_cfg_writes + 32'd1;
                        end
                        state <= S_CFG_CHAN_HI;
                    end
                end

                S_CFG_CHAN_HI: begin
                    // Entry 1 in [255:128]
                    if (beat_buf[240]) begin
                        cfg_wr_en      <= 1'b1;
                        cfg_wr_ch      <= beat_buf[128 + CH_W - 1 : 128];
                        cfg_wr_i0      <= $signed(beat_buf[159:144]);
                        cfg_wr_q0      <= $signed(beat_buf[175:160]);
                        cfg_wr_cos     <= $signed(beat_buf[191:176]);
                        cfg_wr_sin     <= $signed(beat_buf[207:192]);
                        cfg_wr_thr     <= $signed(beat_buf[239:208]);
                        cnt_cfg_writes <= cnt_cfg_writes + 32'd1;
                    end
                    if (beat_is_last) begin
                        state <= S_HDR;
                    end else begin
                        state <= S_CFG_CHAN_LO;
                    end
                end

                S_CFG_FIR: begin
                    if (s_axis_tvalid) begin
                        fir_cfg_wr_en <= 1'b1;
                        for (k = 0; k < N_TAPS; k = k + 1) begin
                            fir_cfg_coeffs[k] <= $signed(s_axis_tdata[k * 16 +: 16]);
                        end
                        cnt_cfg_writes <= cnt_cfg_writes + 32'd1;
                        if (s_axis_tlast) begin
                            state <= S_HDR;
                        end
                    end
                end

                S_PAY_WAIT: begin
                    if (s_axis_tvalid) begin
                        beat_buf     <= s_axis_tdata;
                        beat_is_last <= s_axis_tlast;
                        lane_idx     <= 3'd0;
                        state        <= S_PAY_EMIT;
                    end
                end

                S_PAY_EMIT: begin
                    out_valid      <= 1'b1;
                    out_i          <= $signed(cur_word[15:0]);
                    out_q          <= $signed(cur_word[31:16]);
                    out_ch         <= chan_id_full[CH_W-1:0];
                    out_chan_id    <= chan_id_full;
                    out_sample_idx <= hdr_base_idx + {48'd0, cur_dt};
                    out_cfg_epoch  <= hdr_cfg_epoch;
                    out_stream_id  <= hdr_stream_id;
                    out_gap_first  <= (cur_dt == 16'd0) && pkt_gap;
                    cnt_in_samples <= cnt_in_samples + 32'd1;

                    if ((cur_ch_rel + 16'd1) >= hdr_n_chans) begin
                        cur_ch_rel <= 16'd0;
                        cur_dt     <= cur_dt + 16'd1;
                    end else begin
                        cur_ch_rel <= cur_ch_rel + 16'd1;
                    end

                    if (lane_idx == 3'd7) begin
                        if (beat_is_last) begin
                            state <= S_HDR;
                        end else if (s_axis_tvalid) begin
                            beat_buf     <= s_axis_tdata;
                            beat_is_last <= s_axis_tlast;
                            lane_idx     <= 3'd0;
                        end else begin
                            state <= S_PAY_WAIT;
                        end
                    end else begin
                        lane_idx <= lane_idx + 3'd1;
                    end
                end

                default: state <= S_HDR;
            endcase
        end
    end

endmodule
