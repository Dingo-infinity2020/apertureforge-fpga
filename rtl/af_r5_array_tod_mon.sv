`timescale 1ns / 1ps
`default_nettype none
// Stage R5: Zero-Stall Passive ICD v1.2 ARRAY_TOD Monitor (250 MHz PCIe C2H Domain)
// - Snoops the 256-bit AXI-Stream between af_core100g_pcie_bridge and XDMA C2H without adding latency or stalling.
// - Validates 8,032-byte (251-beat x 256b) dual-board (stream_id 0 & 1, rf_ch 0..15) ICD v1.2 ARRAY_TOD frames:
//     Header (beat 0, 32 B):
//       [15:0]    stream_id     (0 = T510 Board 0, 1 = T510 Board 1)
//       [31:16]   flags         (bits[1:0] == 2'b11 for ARRAY_TOD)
//       [63:32]   seq_num       (monotonically incrementing per board)
//       [127:64]  sample_idx
//       [143:128] cfg_epoch
//       [159:144] chan_offset   (rf_ch * 1000)
//       [175:160] n_chans       (1000)
//       [191:176] n_time_steps  (1)
//       [207:192] sample_fmt    (2 = int32 I+Q)
//       [223:208] rf_ch_id      (0..15)
//       [255:224] pps_sec
module af_r5_array_tod_mon #(
    parameter bit ENABLE_FAST_IQ = 1'b0  // 0 = strict Stage A only; 1 = dual-mode Stage A + Stage B1 FAST_IQ
) (
    input  wire         clk,
    input  wire         rst,

    // Passive snoop of 256-bit AXI-Stream handshake
    input  wire [255:0] s_axis_tdata,
    input  wire [31:0]  s_axis_tkeep,
    input  wire         s_axis_tlast,
    input  wire         s_axis_tvalid,
    input  wire         s_axis_tready,

    output reg  [31:0]  stat_frames_b0     = 32'd0,
    output reg  [31:0]  stat_frames_b1     = 32'd0,
    output reg  [31:0]  stat_seq_gap_b0    = 32'd0,
    output reg  [31:0]  stat_seq_gap_b1    = 32'd0,
    output reg  [31:0]  stat_bad_frames    = 32'd0,
    output reg  [15:0]  stat_active_rf_mask= 16'h0000,
    output reg  [31:0]  stat_last_pps_sec  = 32'd0
);
    wire fire = s_axis_tvalid && s_axis_tready;

    reg        in_frame   = 1'b0;
    reg [8:0]  beat_cnt   = 9'd0;
    reg        hdr_ok_r   = 1'b0;
    reg        hdr_b1_r   = 1'b0;
    reg [3:0]  hdr_rfch_r = 4'd0;
    reg [31:0] hdr_seq_r  = 32'd0;
    reg [31:0] hdr_pps_r  = 32'd0;
    reg [8:0]  exp_last_r = 9'd250;

    reg        seen_b0    = 1'b0;
    reg        seen_b1    = 1'b0;
    reg [31:0] exp_seq_b0 = 32'd0;
    reg [31:0] exp_seq_b1 = 32'd0;

    wire [15:0] h_stream_id = s_axis_tdata[15:0];
    wire [15:0] h_flags     = s_axis_tdata[31:16];
    wire [31:0] h_seq_num   = s_axis_tdata[63:32];
    wire [15:0] h_n_chans   = s_axis_tdata[175:160];
    wire [15:0] h_n_tsteps  = s_axis_tdata[191:176];
    wire [15:0] h_fmt       = s_axis_tdata[207:192];
    wire [15:0] h_rf_ch     = s_axis_tdata[223:208];
    wire [31:0] h_pps_sec   = s_axis_tdata[255:224];

    wire h_valid_tod = (h_flags[3:0] == 4'h3)
                    && (h_n_chans == 16'd1000)
                    && (h_n_tsteps == 16'd1)
                    && (h_fmt == 16'd2)
                    && (h_stream_id <= 16'd1)
                    && (h_rf_ch < 16'd16);

    wire h_valid_fast = ENABLE_FAST_IQ
                     && (h_flags[3:0] == 4'h4)
                     && (h_n_chans >= 16'd1) && (h_n_chans <= 16'd4)
                     && (h_n_tsteps == 16'd128)
                     && (h_fmt == 16'd2)
                     && (h_stream_id <= 16'd1)
                     && (h_rf_ch < 16'd16);

    wire h_valid_any = h_valid_tod || h_valid_fast;
    wire [8:0] h_exp_last_beat = h_valid_fast ? {1'b0, h_n_chans[2:0], 5'd0} : 9'd250;

    always_ff @(posedge clk) begin
        if (rst) begin
            in_frame            <= 1'b0;
            beat_cnt            <= 9'd0;
            hdr_ok_r            <= 1'b0;
            hdr_b1_r            <= 1'b0;
            hdr_rfch_r          <= 4'd0;
            hdr_seq_r           <= 32'd0;
            hdr_pps_r           <= 32'd0;
            exp_last_r          <= 9'd250;
            seen_b0             <= 1'b0;
            seen_b1             <= 1'b0;
            exp_seq_b0          <= 32'd0;
            exp_seq_b1          <= 32'd0;
            stat_frames_b0      <= 32'd0;
            stat_frames_b1      <= 32'd0;
            stat_seq_gap_b0     <= 32'd0;
            stat_seq_gap_b1     <= 32'd0;
            stat_bad_frames     <= 32'd0;
            stat_active_rf_mask <= 16'h0000;
            stat_last_pps_sec   <= 32'd0;
        end else if (fire) begin
            if (!in_frame) begin
                // Beat 0 = 32-byte ICD v1.2 header
                if (s_axis_tlast) begin
                    // 1-beat frame cannot be 8,032 B ARRAY_TOD
                    stat_bad_frames <= stat_bad_frames + 32'd1;
                    in_frame        <= 1'b0;
                    beat_cnt        <= 9'd0;
                end else begin
                    in_frame   <= 1'b1;
                    beat_cnt   <= 9'd1;
                    hdr_ok_r   <= h_valid_any && (s_axis_tkeep == 32'hFFFF_FFFF);
                    exp_last_r <= h_exp_last_beat;
                    hdr_b1_r   <= h_stream_id[0];
                    hdr_rfch_r <= h_rf_ch[3:0];
                    hdr_seq_r  <= h_seq_num;
                    hdr_pps_r  <= h_pps_sec;
                end
            end else begin
                if (s_axis_tlast) begin
                    // 8,032 B = 251 beats -> beat_cnt == 250 on tlast with full 32B tkeep
                    if (hdr_ok_r && (beat_cnt == exp_last_r) && (s_axis_tkeep == 32'hFFFF_FFFF)) begin
                        stat_active_rf_mask[hdr_rfch_r] <= 1'b1;
                        stat_last_pps_sec               <= hdr_pps_r;
                        if (!hdr_b1_r) begin
                            stat_frames_b0 <= stat_frames_b0 + 32'd1;
                            if (seen_b0 && (hdr_seq_r != exp_seq_b0))
                                stat_seq_gap_b0 <= stat_seq_gap_b0 + 32'd1;
                            seen_b0    <= 1'b1;
                            exp_seq_b0 <= hdr_seq_r + 32'd1;
                        end else begin
                            stat_frames_b1 <= stat_frames_b1 + 32'd1;
                            if (seen_b1 && (hdr_seq_r != exp_seq_b1))
                                stat_seq_gap_b1 <= stat_seq_gap_b1 + 32'd1;
                            seen_b1    <= 1'b1;
                            exp_seq_b1 <= hdr_seq_r + 32'd1;
                        end
                    end else begin
                        stat_bad_frames <= stat_bad_frames + 32'd1;
                    end
                    in_frame <= 1'b0;
                    beat_cnt <= 9'd0;
                end else begin
                    if (beat_cnt != 9'h1FF)
                        beat_cnt <= beat_cnt + 9'd1;
                end
            end
        end
    end
endmodule
`default_nettype wire
