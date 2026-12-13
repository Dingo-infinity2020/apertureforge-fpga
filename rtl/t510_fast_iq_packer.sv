`timescale 1ns / 1ps
`default_nettype none
// Stage B1: Single-RF-Line Versioned FAST_IQ Packetizer (rf_clk 384 MHz -> tx_clk 322.265625 MHz)
// - Packs N_TIME_STEPS = 128 consecutive 1 MS/s epochs x n_tones (1..4 active tones, zero empty slots)
//   into a 512-bit AXI-Stream packet with a 32-byte versioned ICD header (flags[3:0] = 4'h4).
// - Legacy Stage A monitors/decoders (which require flags[1:0] == 2'b11, n_chans == 1000, n_tsteps == 1)
//   explicitly reject Stage B FAST_IQ packets, keeping Stage A golden regression 100% isolated.
// - Total packet size = 32 + n_tones * 128 * 8 bytes (exact multiple of 32 B, zero padding):
//     n_tones=1: 1,056 B (17 x 512b beats, last tkeep=32 B)
//     n_tones=2: 2,080 B (33 x 512b beats, last tkeep=32 B)
//     n_tones=3: 3,104 B (49 x 512b beats, last tkeep=32 B)
//     n_tones=4: 4,128 B (65 x 512b beats, last tkeep=32 B)
module t510_fast_iq_packer #(
    parameter logic [15:0] STREAM_ID    = 16'h0000,
    parameter integer      N_TIME_STEPS = 128
) (
    // RF DSP clock domain (384 MHz)
    input  wire         rf_clk,
    input  wire         rf_rst,
    input  wire         rf_rst_req, // always-on rf_clk reset (held through BUFGCE wake-up)

    input  wire         s_fast_valid,
    input  wire         s_fast_last,
    input  wire [1:0]   s_fast_tone_id,
    input  wire [31:0]  s_fast_i,
    input  wire [31:0]  s_fast_q,
    input  wire [63:0]  s_fast_sample_idx,
    input  wire [2:0]   s_fast_n_tones,

    // CMAC TX clock domain (322.265625 MHz)
    input  wire         tx_clk,
    input  wire         tx_rst,
    input  wire         enable,
    input  wire [15:0]  cfg_epoch,
    input  wire [7:0]   cfg_dec_factor,
    input  wire [7:0]   cfg_rf_ch,
    input  wire         ext_pps_en,
    input  wire         ext_pps_in,
    input  wire         ext_clk_locked,

    output reg  [511:0] m_axis_tdata,
    output reg  [63:0]  m_axis_tkeep,
    output reg          m_axis_tlast,
    output reg          m_axis_tvalid,
    output reg  [15:0]  m_payload_bytes,
    input  wire         m_axis_tready,

    output reg  [63:0]  stat_tx_packets,
    output reg  [31:0]  stat_fifo_drops,
    output reg  [31:0]  stat_pps_sec
);
    localparam integer AW = 8; // 256 x 512-bit = 4 full 4-tone packets (64 beats each)
    localparam integer DW = 3; // 8-slot packet descriptor ring

    function automatic [AW:0] bin2gray_a(input [AW:0] b);
        bin2gray_a = b ^ (b >> 1);
    endfunction

    function automatic [AW:0] gray2bin_a(input [AW:0] g);
        integer k;
        begin
            gray2bin_a[AW] = g[AW];
            for (k = AW - 1; k >= 0; k = k - 1)
                gray2bin_a[k] = gray2bin_a[k + 1] ^ g[k];
        end
    endfunction

    function automatic [DW:0] bin2gray_d(input [DW:0] b);
        bin2gray_d = b ^ (b >> 1);
    endfunction

    function automatic [DW:0] gray2bin_d(input [DW:0] g);
        integer k;
        begin
            gray2bin_d[DW] = g[DW];
            for (k = DW - 1; k >= 0; k = k - 1)
                gray2bin_d[k] = gray2bin_d[k + 1] ^ g[k];
        end
    endfunction

    // Async data FIFO (256 x 512-bit BRAM) & 8-slot descriptor ring
    (* ram_style = "block" *) reg [511:0] fifo_mem [0:(1<<AW)-1];
    reg [66:0] desc_mem [0:(1<<DW)-1]; // {n_tones[2:0], first_sample_idx[63:0]}

    reg [AW:0] wr_bin = '0, rd_bin = '0;
    (* DONT_TOUCH = "TRUE" *) reg [AW:0] wr_gray = '0, rd_gray = '0;
    (* ASYNC_REG = "TRUE", DONT_TOUCH = "TRUE" *) reg [AW:0] rd_gray_s1 = '0, rd_gray_s2 = '0;

    reg [DW:0] wr_pkt_bin = '0, rd_pkt_bin = '0;
    (* DONT_TOUCH = "TRUE" *) reg [DW:0] wr_pkt_gray = '0, rd_pkt_gray = '0;
    (* ASYNC_REG = "TRUE", DONT_TOUCH = "TRUE" *) reg [DW:0] wr_pkt_s1 = '0, wr_pkt_s2 = '0;
    (* ASYNC_REG = "TRUE", DONT_TOUCH = "TRUE" *) reg [DW:0] rd_pkt_s1 = '0, rd_pkt_s2 = '0;

    // Sync reset & enable
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg rst_req_m1 = 1'b1, rst_req_tx = 1'b1;
    always_ff @(posedge tx_clk) begin
        if (tx_rst) begin rst_req_m1 <= 1'b1; rst_req_tx <= 1'b1; end
        else        begin rst_req_m1 <= rf_rst_req; rst_req_tx <= rst_req_m1; end
    end
    wire tx_all_rst = tx_rst || rst_req_tx;

    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg en_rf_m1 = 1'b0, en_rf = 1'b0;
    always_ff @(posedge rf_clk) begin
        if (rf_rst) begin en_rf_m1 <= 1'b0; en_rf <= 1'b0; end
        else        begin en_rf_m1 <= enable; en_rf <= en_rf_m1; end
    end

    // External 1 PPS edge sync in tx_clk
    (* ASYNC_REG = "TRUE" *) reg pps_m1 = 1'b0, pps_m2 = 1'b0, pps_prev = 1'b0;
    reg pps_pending = 1'b0;
    always_ff @(posedge tx_clk) begin
        if (tx_rst) begin pps_m1 <= 1'b0; pps_m2 <= 1'b0; pps_prev <= 1'b0; end
        else        begin pps_m1 <= ext_pps_in; pps_m2 <= pps_m1; pps_prev <= pps_m2; end
    end
    wire ext_pps_rise = pps_m2 && !pps_prev;

    // Drop pulse toggle CDC (rf_clk -> tx_clk)
    reg drop_tog_rf = 1'b0;
    (* ASYNC_REG = "TRUE" *) reg drop_tog_m1 = 1'b0, drop_tog_m2 = 1'b0, drop_tog_prev = 1'b0;
    always_ff @(posedge tx_clk) begin
        if (tx_all_rst) begin drop_tog_m1 <= 1'b0; drop_tog_m2 <= 1'b0; drop_tog_prev <= 1'b0; end
        else            begin drop_tog_m1 <= drop_tog_rf; drop_tog_m2 <= drop_tog_m1; drop_tog_prev <= drop_tog_m2; end
    end
    wire drop_pulse_tx = drop_tog_m2 ^ drop_tog_prev;

    // -------------------------------------------------------------------------
    // RF Clock Domain: Pack 64-bit {Q32, I32} samples into 512-bit beats
    // -------------------------------------------------------------------------
    wire [AW:0] rd_bin_sync     = gray2bin_a(rd_gray_s2);
    wire [AW:0] wr_data_free    = (9'd256) - (wr_bin - rd_bin_sync);
    wire [DW:0] rd_pkt_bin_sync = gray2bin_d(rd_pkt_s2);
    wire [DW:0] wr_desc_free    = (4'd8) - (wr_pkt_bin - rd_pkt_bin_sync);

    reg [511:0] word_buf     = 512'd0;
    reg [2:0]   word_lane    = 3'd0;
    reg [7:0]   step_cnt     = 8'd0;
    reg         pkt_active   = 1'b0;
    reg         pkt_dropping = 1'b0;
    reg [2:0]   pkt_ntones   = 3'd4;
    reg [63:0]  pkt_sidx0    = 64'd0;

    wire [8:0] req_beats = {2'd0, s_fast_n_tones, 4'd0}; // n_tones * 16 beats

    always_ff @(posedge rf_clk) begin
        if (rf_rst) begin
            wr_bin       <= '0;
            wr_gray      <= '0;
            wr_pkt_bin   <= '0;
            wr_pkt_gray  <= '0;
            rd_gray_s1   <= '0;
            rd_gray_s2   <= '0;
            rd_pkt_s1    <= '0;
            rd_pkt_s2    <= '0;
            word_buf     <= 512'd0;
            word_lane    <= 3'd0;
            step_cnt     <= 8'd0;
            pkt_active   <= 1'b0;
            pkt_dropping <= 1'b0;
            pkt_ntones   <= 3'd4;
            pkt_sidx0    <= 64'd0;
            drop_tog_rf  <= 1'b0;
        end else begin
            rd_gray_s1 <= rd_gray;
            rd_gray_s2 <= rd_gray_s1;
            rd_pkt_s1  <= rd_pkt_gray;
            rd_pkt_s2  <= rd_pkt_s1;

            if (!en_rf) begin
                pkt_active   <= 1'b0;
                pkt_dropping <= 1'b0;
                step_cnt     <= 8'd0;
                word_lane    <= 3'd0;
            end else if (s_fast_valid) begin
                logic start_new;
                logic drop_this;
                logic [511:0] next_word;

                start_new = !pkt_active;
                if (start_new) begin
                    pkt_active <= 1'b1;
                    pkt_ntones <= s_fast_n_tones;
                    pkt_sidx0  <= s_fast_sample_idx;
                    step_cnt   <= 8'd0;
                    word_lane  <= 3'd0;
                    if ((wr_data_free < req_beats) || (wr_desc_free == 4'd0)) begin
                        pkt_dropping <= 1'b1;
                        drop_this     = 1'b1;
                        drop_tog_rf  <= ~drop_tog_rf;
                    end else begin
                        pkt_dropping <= 1'b0;
                        drop_this     = 1'b0;
                    end
                end else begin
                    drop_this = pkt_dropping;
                end

                if (!drop_this) begin
                    next_word = word_buf;
                    next_word[word_lane*64 +: 64] = {s_fast_q, s_fast_i};
                    if (word_lane == 3'd7) begin
                        fifo_mem[wr_bin[AW-1:0]] <= next_word;
                        wr_bin                   <= wr_bin + 1'b1;
                        wr_gray                  <= bin2gray_a(wr_bin + 1'b1);
                        word_lane                <= 3'd0;
                        word_buf                 <= 512'd0;
                    end else begin
                        word_buf  <= next_word;
                        word_lane <= word_lane + 3'd1;
                    end
                end

                if (s_fast_last) begin
                    if (step_cnt == (N_TIME_STEPS - 1)) begin
                        pkt_active   <= 1'b0;
                        pkt_dropping <= 1'b0;
                        step_cnt     <= 8'd0;
                        if (!drop_this) begin
                            desc_mem[wr_pkt_bin[DW-1:0]] <= {start_new ? s_fast_n_tones : pkt_ntones,
                                                             start_new ? s_fast_sample_idx : pkt_sidx0};
                            wr_pkt_bin  <= wr_pkt_bin + 1'b1;
                            wr_pkt_gray <= bin2gray_d(wr_pkt_bin + 1'b1);
                        end
                    end else begin
                        step_cnt <= step_cnt + 8'd1;
                    end
                end
            end
        end
    end

    // -------------------------------------------------------------------------
    // TX Clock Domain: Zero-Bubble 512-bit Versioned FAST_IQ Packet Emitter
    // -------------------------------------------------------------------------
    wire [DW:0] wr_pkt_bin_sync = gray2bin_d(wr_pkt_s2);
    wire        pkt_avail       = (wr_pkt_bin_sync != rd_pkt_bin);

    reg [511:0] rd_word_r   = 512'd0;
    reg         rd_vld_r    = 1'b0;
    reg         in_pkt      = 1'b0;
    reg [6:0]   beat_idx    = 7'd0;
    reg [6:0]   cur_nbeats  = 7'd64;
    reg [255:0] prev_hi     = 256'd0;
    reg [31:0]  seq_num     = 32'd0;
    reg [15:0]  pps_sub_cnt = 16'd0;
    reg [31:0]  pps_sec_r   = 32'd0;

    wire [66:0] cur_desc    = desc_mem[rd_pkt_bin[DW-1:0]];
    wire [2:0]  desc_ntones = cur_desc[66:64];
    wire [63:0] desc_sidx   = cur_desc[63:0];
    wire [3:0]  tone_mask   = (desc_ntones == 3'd1) ? 4'b0001 :
                              (desc_ntones == 3'd2) ? 4'b0011 :
                              (desc_ntones == 3'd3) ? 4'b0111 : 4'b1111;

    wire        sel_pps_syn = ext_pps_en ? pps_pending : (pps_sub_cnt == 16'd0);
    wire [15:0] sel_flags   = 16'h0004
                            | (sel_pps_syn    ? 16'h0100 : 16'h0000)
                            | (ext_clk_locked ? 16'h0400 : 16'h0000);

    wire [255:0] sel_hdr = {
        pps_sec_r,                       // [255:224] pps_sec
        {8'd0, cfg_rf_ch},               // [223:208] rf_ch_id
        16'd2,                           // [207:192] sample_fmt = 2 (int32 I+Q)
        16'(N_TIME_STEPS),               // [191:176] n_time_steps = 128
        {13'd0, desc_ntones},            // [175:160] n_chans = active tones (1..4)
        {cfg_dec_factor, 4'd0, tone_mask}, // [159:144] meta: dec_factor[15:8], tone_mask[3:0]
        cfg_epoch,                       // [143:128] cfg_epoch
        desc_sidx,                       // [127:64]  first sample_idx of packet
        seq_num,                         // [63:32]   seq_num
        sel_flags,                       // [31:16]   flags (bits[3:0] = 4'h4 FAST_IQ)
        STREAM_ID                        // [15:0]    stream_id
    };

    wire out_can_step = !m_axis_tvalid || m_axis_tready;

    // 1-word prefetch in tx_clk (safe because pkt_avail guarantees all payload beats are in fifo_mem)
    wire rd_pop = out_can_step && (
        (!in_pkt && enable && pkt_avail && rd_vld_r) ||
        (in_pkt && (beat_idx < cur_nbeats) && rd_vld_r)
    );
    wire fifo_has_data = pkt_avail || (in_pkt && (beat_idx < cur_nbeats));

    always_ff @(posedge tx_clk) begin
        if (tx_all_rst) begin
            wr_pkt_s1       <= '0;
            wr_pkt_s2       <= '0;
            rd_bin          <= '0;
            rd_gray         <= '0;
            rd_pkt_bin      <= '0;
            rd_pkt_gray     <= '0;
            rd_word_r       <= 512'd0;
            rd_vld_r        <= 1'b0;
            in_pkt          <= 1'b0;
            beat_idx        <= 7'd0;
            cur_nbeats      <= 7'd64;
            prev_hi         <= 256'd0;
            seq_num         <= 32'd0;
            pps_sub_cnt     <= 16'd0;
            pps_sec_r       <= 32'd0;
            pps_pending     <= 1'b0;
            m_axis_tvalid   <= 1'b0;
            m_axis_tlast    <= 1'b0;
            m_axis_tkeep    <= 64'hFFFF_FFFF_FFFF_FFFF;
            m_axis_tdata    <= 512'd0;
            m_payload_bytes <= 16'd4128;
            stat_tx_packets <= 64'd0;
            stat_fifo_drops <= 32'd0;
            stat_pps_sec    <= 32'd0;
        end else begin
            wr_pkt_s1 <= wr_pkt_gray;
            wr_pkt_s2 <= wr_pkt_s1;

            if (drop_pulse_tx) begin
                stat_fifo_drops <= stat_fifo_drops + 32'd1;
            end
            if (ext_pps_en && ext_pps_rise) begin
                pps_sec_r   <= pps_sec_r + 32'd1;
                pps_pending <= 1'b1;
            end
            stat_pps_sec <= pps_sec_r;

            // Prefetch next 512-bit word from BRAM FIFO
            if (!rd_vld_r || rd_pop) begin
                if (fifo_has_data) begin
                    // Avoid over-prefetching beyond current committed packet boundary
                    if ((!in_pkt && pkt_avail) || (in_pkt && (beat_idx + (rd_pop ? 7'd1 : 7'd0) < cur_nbeats))) begin
                        rd_word_r <= fifo_mem[rd_bin[AW-1:0]];
                        rd_bin    <= rd_bin + 1'b1;
                        rd_gray   <= bin2gray_a(rd_bin + 1'b1);
                        rd_vld_r  <= 1'b1;
                    end else begin
                        rd_vld_r  <= 1'b0;
                    end
                end else begin
                    rd_vld_r <= 1'b0;
                end
            end

            if (out_can_step) begin
                if (!in_pkt) begin
                    if (enable && pkt_avail && rd_vld_r) begin
                        m_axis_tdata    <= {rd_word_r[255:0], sel_hdr};
                        m_axis_tkeep    <= 64'hFFFF_FFFF_FFFF_FFFF;
                        m_axis_tlast    <= 1'b0;
                        m_axis_tvalid   <= 1'b1;
                        m_payload_bytes <= 16'd32 + {3'd0, desc_ntones, 10'd0};
                        prev_hi         <= rd_word_r[511:256];
                        cur_nbeats      <= {desc_ntones, 4'd0}; // 16, 32, 48, or 64
                        beat_idx        <= 7'd1;
                        in_pkt          <= 1'b1;
                        rd_pkt_bin      <= rd_pkt_bin + 1'b1;
                        rd_pkt_gray     <= bin2gray_d(rd_pkt_bin + 1'b1);
                        if (ext_pps_en) pps_pending <= 1'b0;
                    end else begin
                        m_axis_tvalid <= 1'b0;
                    end
                end else if (beat_idx < cur_nbeats) begin
                    if (rd_vld_r) begin
                        m_axis_tdata  <= {rd_word_r[255:0], prev_hi};
                        m_axis_tkeep  <= 64'hFFFF_FFFF_FFFF_FFFF;
                        m_axis_tlast  <= 1'b0;
                        m_axis_tvalid <= 1'b1;
                        prev_hi       <= rd_word_r[511:256];
                        beat_idx      <= beat_idx + 7'd1;
                    end else begin
                        m_axis_tvalid <= 1'b0;
                    end
                end else begin
                    // Final beat: upper 256b of last payload word (32 valid bytes)
                    m_axis_tdata    <= {256'd0, prev_hi};
                    m_axis_tkeep    <= 64'h0000_0000_FFFF_FFFF;
                    m_axis_tlast    <= 1'b1;
                    m_axis_tvalid   <= 1'b1;
                    in_pkt          <= 1'b0;
                    beat_idx        <= 7'd0;
                    seq_num         <= seq_num + 32'd1;
                    stat_tx_packets <= stat_tx_packets + 64'd1;
                    if (!ext_pps_en) begin
                        if (pps_sub_cnt == 16'd7812) begin
                            pps_sub_cnt <= 16'd0;
                            pps_sec_r   <= pps_sec_r + 32'd1;
                        end else begin
                            pps_sub_cnt <= pps_sub_cnt + 16'd1;
                        end
                    end
                end
            end
        end
    end
endmodule
`default_nettype wire
