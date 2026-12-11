`timescale 1ns / 1ps
`default_nettype none
// Stage R1 Hardware ICD v1.2 Array TOD Generator (T510 ZU47DR)
// Emits 8 RF channels x 1,000 resonators x int32 I/Q (8,032 B UDP payload) at exact 10.000 kHz cadence:
// - At txusrclk2 = 322.265625 MHz, 1 packet every 4,028 cycles => 80,000 pps => 5.17 Gbps wire rate.
// - Beat 0: [255:0] = 32-byte ICD v1.2 header, [511:256] = resonators 0..3 (4 x 8 B)
// - Beats 1..124: 8 resonators/beat (992 resonators)
// - Beat 125 (tlast=1, tkeep=0x0000_0000_FFFF_FFFF): resonators 996..999 (4 x 8 B)
module t510_icd_v12_gen #(
    parameter logic [15:0] STREAM_ID      = 16'h0000,
    parameter integer      PKT_PERIOD_CYC = 4028  // 322.265625 MHz / 80,000 pps
) (
    input  wire         clk,
    input  wire         rst,
    input  wire         enable,
    input  wire [15:0]  cfg_epoch,
    output reg  [511:0] m_axis_tdata,
    output reg  [63:0]  m_axis_tkeep,
    output reg          m_axis_tlast,
    output reg          m_axis_tvalid,
    output wire [15:0]  m_payload_bytes,
    input  wire         m_axis_tready,
    output reg  [63:0]  stat_tx_packets
);
    assign m_payload_bytes = 16'd8032;

    localparam logic [7:0] LAST_BEAT = 8'd125;

    reg        active       = 1'b0;
    reg [7:0]  beat_idx     = 8'd0;
    reg [15:0] gap_cnt      = 16'd0;
    reg [2:0]  rf_ch_id     = 3'd0;
    reg [31:0] seq_num      = 32'd0;
    reg [63:0] sample_idx   = 64'd0;
    reg [15:0] pps_sub_cnt  = 16'd0; // 0..9999 -> 10,000 frames/sec
    reg [31:0] pps_sec      = 32'd0;

    function automatic [63:0] make_iq(input [2:0] rf, input [15:0] k, input [31:0] sidx);
        reg signed [31:0] i_val;
        reg signed [31:0] q_val;
        begin
            i_val = $signed({9'd0, rf, 4'd0, k[11:0], 4'd0}) + $signed({24'd0, sidx[7:0]});
            q_val = -$signed({9'd0, rf, 4'd0, k[11:0], 4'd0}) + $signed({24'd0, sidx[7:0]});
            make_iq = {q_val, i_val};
        end
    endfunction

    wire [15:0] chan_offset = ({13'd0, rf_ch_id} * 16'd1000);
    wire        pps_sync    = (pps_sub_cnt == 16'd0);
    wire [15:0] hdr_flags   = 16'h0403 | (pps_sync ? 16'h0100 : 16'h0000); // CLK_LOCKED | ARRAY_TOD

    wire [255:0] hdr_word = {
        pps_sec,                    // [255:224] byte 28..31
        {13'd0, rf_ch_id},          // [223:208] byte 26..27
        16'd2,                      // [207:192] byte 24..25 sample_fmt = 2 (int32 I+Q)
        16'd1,                      // [191:176] byte 22..23 n_time_steps = 1
        16'd1000,                   // [175:160] byte 20..21 n_chans = 1000
        chan_offset,                // [159:144] byte 18..19 chan_offset
        cfg_epoch,                  // [143:128] byte 16..17 cfg_epoch
        sample_idx,                 // [127:64]  byte 8..15  sample_idx
        seq_num,                    // [63:32]   byte 4..7   seq_num
        hdr_flags,                  // [31:16]   byte 2..3   flags
        STREAM_ID                   // [15:0]    byte 0..1   stream_id
    };

    wire [15:0] k_base = (beat_idx == 8'd0) ? 16'd0 : ({8'd0, beat_idx} * 16'd8 - 16'd4);

    reg [511:0] next_tdata;
    reg [63:0]  next_tkeep;
    reg         next_tlast;
    integer     lane;

    always @(*) begin
        next_tdata = 512'd0;
        next_tkeep = {64{1'b1}};
        next_tlast = 1'b0;
        if (beat_idx == 8'd0) begin
            next_tdata[255:0]   = hdr_word;
            next_tdata[319:256] = make_iq(rf_ch_id, 16'd0, sample_idx[31:0]);
            next_tdata[383:320] = make_iq(rf_ch_id, 16'd1, sample_idx[31:0]);
            next_tdata[447:384] = make_iq(rf_ch_id, 16'd2, sample_idx[31:0]);
            next_tdata[511:448] = make_iq(rf_ch_id, 16'd3, sample_idx[31:0]);
        end else if (beat_idx == LAST_BEAT) begin
            next_tdata[63:0]    = make_iq(rf_ch_id, 16'd996, sample_idx[31:0]);
            next_tdata[127:64]  = make_iq(rf_ch_id, 16'd997, sample_idx[31:0]);
            next_tdata[191:128] = make_iq(rf_ch_id, 16'd998, sample_idx[31:0]);
            next_tdata[255:192] = make_iq(rf_ch_id, 16'd999, sample_idx[31:0]);
            next_tkeep          = 64'h0000_0000_FFFF_FFFF;
            next_tlast          = 1'b1;
        end else begin
            for (lane = 0; lane < 8; lane = lane + 1) begin
                next_tdata[lane*64 +: 64] = make_iq(rf_ch_id, k_base + lane[15:0], sample_idx[31:0]);
            end
        end
    end

    always @(posedge clk) begin
        if (rst) begin
            active          <= 1'b0;
            beat_idx        <= 8'd0;
            gap_cnt         <= 16'd0;
            rf_ch_id        <= 3'd0;
            seq_num         <= 32'd0;
            sample_idx      <= 64'd0;
            pps_sub_cnt     <= 16'd0;
            pps_sec         <= 32'd0;
            m_axis_tdata    <= 512'd0;
            m_axis_tkeep    <= 64'd0;
            m_axis_tlast    <= 1'b0;
            m_axis_tvalid   <= 1'b0;
            stat_tx_packets <= 64'd0;
        end else begin
            if (!active) begin
                m_axis_tvalid <= 1'b0;
                m_axis_tlast  <= 1'b0;
                if (enable) begin
                    if (gap_cnt == 16'd0) begin
                        active        <= 1'b1;
                        beat_idx      <= 8'd1;
                        m_axis_tdata  <= next_tdata; // beat 0
                        m_axis_tkeep  <= next_tkeep;
                        m_axis_tlast  <= 1'b0;
                        m_axis_tvalid <= 1'b1;
                        gap_cnt       <= PKT_PERIOD_CYC[15:0] - 16'd126;
                    end else begin
                        gap_cnt <= gap_cnt - 16'd1;
                    end
                end else begin
                    gap_cnt <= 16'd0;
                end
            end else begin
                if (m_axis_tready) begin
                    if (m_axis_tlast) begin
                        active          <= 1'b0;
                        beat_idx        <= 8'd0;
                        m_axis_tvalid   <= 1'b0;
                        m_axis_tlast    <= 1'b0;
                        stat_tx_packets <= stat_tx_packets + 64'd1;
                        seq_num         <= seq_num + 32'd1;
                        if (rf_ch_id == 3'd7) begin
                            rf_ch_id   <= 3'd0;
                            sample_idx <= sample_idx + 64'd1;
                            if (pps_sub_cnt == 16'd9999) begin
                                pps_sub_cnt <= 16'd0;
                                pps_sec     <= pps_sec + 32'd1;
                            end else begin
                                pps_sub_cnt <= pps_sub_cnt + 16'd1;
                            end
                        end else begin
                            rf_ch_id <= rf_ch_id + 3'd1;
                        end
                    end else begin
                        m_axis_tdata  <= next_tdata;
                        m_axis_tkeep  <= next_tkeep;
                        m_axis_tlast  <= next_tlast;
                        m_axis_tvalid <= 1'b1;
                        beat_idx      <= beat_idx + 8'd1;
                    end
                end
            end
        end
    end
endmodule
`default_nettype wire
