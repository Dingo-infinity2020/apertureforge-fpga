`timescale 1ns / 1ps
`default_nettype none

// ApertureForge Phonon Track (Phase 1c):
// Single-RF-Line 1..128-Resonator Versioned FAST_IQ Packetizer (rf_clk 384 MHz -> tx_clk)
// - Packs N_TIME_STEPS = 4 consecutive 1 MS/s epochs x n_tones (1..128 active tones) into a
//   256-bit AXI-Stream packet with exact ICD v1.2 32-byte header (flags[3:0] = 4'h4, sample_fmt = 2).
// - Because N_TIME_STEPS = 4 and 4 complex int32 samples fit per 256-bit beat, ANY n_tones in 1..128
//   yields exactly n_tones payload beats with ZERO padding:
//     n_tones =  16 ->  17 beats (  544 B)
//     n_tones =  64 ->  65 beats (2,080 B)
//     n_tones = 128 -> 129 beats (4,128 B, fits cleanly in 9000 B jumbo MTU)
// - 4 us packetization latency keeps cross-line skew well inside the 20 us KU5P coincidence window.
module t510_fast128_packer #(
    parameter logic [15:0] STREAM_ID    = 16'h0000,
    parameter logic [15:0] CHAN_OFFSET  = 16'h0000,
    parameter integer      N_TIME_STEPS = 4,
    parameter bit          USE_EXT_SYNC = 1'b0
) (
    // RF DSP clock domain (384 MHz)
    input  wire         rf_clk,
    input  wire         rf_rst,
    input  wire         rf_rst_req,
    input  wire         rf_enable = 1'b0,

    input  wire         s_fast_valid,
    input  wire         s_fast_last,
    input  wire [6:0]   s_fast_tone_id,
    input  wire [31:0]  s_fast_i,
    input  wire [31:0]  s_fast_q,
    input  wire [63:0]  s_fast_sample_idx,
    input  wire [7:0]   s_fast_n_tones,

    // TX / Network clock domain (322.265625 MHz or 250 MHz)
    input  wire         tx_clk,
    input  wire         tx_rst,
    input  wire         enable,
    input  wire [15:0]  cfg_epoch,
    input  wire [7:0]   cfg_rf_ch,
    input  wire         ext_pps_en,
    input  wire         ext_pps_in,
    input  wire         ext_clk_locked,

    output reg  [255:0] m_axis_tdata,
    output reg          m_axis_tlast,
    output reg          m_axis_tvalid,
    output reg  [15:0]  m_payload_bytes,
    input  wire         m_axis_tready,

    output reg  [63:0]  stat_tx_packets,
    output reg  [31:0]  stat_fifo_drops,
    output reg  [31:0]  stat_pps_sec
);
    localparam integer AW = 9; // 512 x 256-bit = 4 full 128-tone packets (128 beats each)
    localparam integer DW = 3; // 8-slot descriptor ring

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

    // Async data FIFO (512 x 256-bit BRAM = 4 x RAMB36E2) & 8-slot descriptor ring
    (* ram_style = "block" *) reg [255:0] fifo_mem [0:(1<<AW)-1];
    (* ram_style = "registers" *) reg [71:0] desc_mem [0:(1<<DW)-1]; // {n_tones[7:0], first_sample_idx[63:0]}

    reg [AW:0] wr_bin = '0, rd_bin = '0;
    (* DONT_TOUCH = "TRUE" *) reg [AW:0] wr_gray = '0, rd_gray = '0;
    (* ASYNC_REG = "TRUE", DONT_TOUCH = "TRUE" *) reg [AW:0] rd_gray_s1 = '0, rd_gray_s2 = '0;

    reg [DW:0] wr_pkt_bin = '0, rd_pkt_bin = '0;
    (* DONT_TOUCH = "TRUE" *) reg [DW:0] wr_pkt_gray = '0, rd_pkt_gray = '0;
    (* ASYNC_REG = "TRUE", DONT_TOUCH = "TRUE" *) reg [DW:0] wr_pkt_s1 = '0, wr_pkt_s2 = '0;
    (* ASYNC_REG = "TRUE", DONT_TOUCH = "TRUE" *) reg [DW:0] rd_pkt_s1 = '0, rd_pkt_s2 = '0;

    // Sync reset & enable (bypassed when parent module provides single-point CDC sync)
    wire tx_all_rst;
    wire en_rf;
    generate
        if (USE_EXT_SYNC) begin : gen_ext_sync
            assign tx_all_rst = tx_rst;
            assign en_rf      = rf_enable;
        end else begin : gen_int_sync
            (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg rst_req_m1 = 1'b1, rst_req_tx = 1'b1;
            always_ff @(posedge tx_clk) begin
                if (tx_rst) begin rst_req_m1 <= 1'b1; rst_req_tx <= 1'b1; end
                else        begin rst_req_m1 <= rf_rst_req; rst_req_tx <= rst_req_m1; end
            end
            assign tx_all_rst = tx_rst || rst_req_tx;

            (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg en_rf_m1 = 1'b0, en_rf_r = 1'b0;
            always_ff @(posedge rf_clk) begin
                if (rf_rst) begin en_rf_m1 <= 1'b0; en_rf_r <= 1'b0; end
                else        begin en_rf_m1 <= enable; en_rf_r <= en_rf_m1; end
            end
            assign en_rf = en_rf_r;
        end
    endgenerate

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
    // RF Clock Domain: Pack 64-bit {Q32, I32} samples into 256-bit beats (4 samples/beat)
    // -------------------------------------------------------------------------
    // Register Gray-to-Binary decoded read pointers and FIFO free counts (1-cycle pipeline)
    // for 384 MHz RFDAC0_CLK timing closure. Between packets there are >=255 idle rf_clk cycles.
    reg [AW:0] rd_bin_sync     = '0;
    reg [DW:0] rd_pkt_bin_sync = '0;
    reg [AW:0] wr_data_free_r  = 10'd512;
    reg [DW:0] wr_desc_free_r  = 4'd8;

    reg [255:0] word_buf     = 256'd0;
    reg [1:0]   word_lane    = 2'd0;
    reg [7:0]   step_cnt     = 8'd0;
    reg         pkt_active   = 1'b0;
    reg         pkt_dropping = 1'b0;
    reg [7:0]   pkt_ntones   = 8'd128;
    reg [63:0]  pkt_sidx0    = 64'd0;

    // For N_TIME_STEPS=4, required 256-bit beats = n_tones * 4 / 4 = n_tones
    wire [9:0] req_beats = {2'd0, s_fast_n_tones};

    always_ff @(posedge rf_clk) begin
        if (rf_rst) begin
            wr_bin       <= '0;
            wr_gray      <= '0;
            wr_pkt_bin   <= '0;
            wr_pkt_gray  <= '0;
            rd_gray_s1      <= '0;
            rd_gray_s2      <= '0;
            rd_pkt_s1       <= '0;
            rd_pkt_s2       <= '0;
            rd_bin_sync     <= '0;
            rd_pkt_bin_sync <= '0;
            wr_data_free_r  <= 10'd512;
            wr_desc_free_r  <= 4'd8;
            word_buf     <= 256'd0;
            word_lane    <= 2'd0;
            step_cnt     <= 8'd0;
            pkt_active   <= 1'b0;
            pkt_dropping <= 1'b0;
            pkt_ntones   <= 8'd128;
            pkt_sidx0    <= 64'd0;
            drop_tog_rf  <= 1'b0;
        end else begin
            rd_gray_s1      <= rd_gray;
            rd_gray_s2      <= rd_gray_s1;
            rd_pkt_s1       <= rd_pkt_gray;
            rd_pkt_s2       <= rd_pkt_s1;
            rd_bin_sync     <= gray2bin_a(rd_gray_s2);
            rd_pkt_bin_sync <= gray2bin_d(rd_pkt_s2);
            wr_data_free_r  <= (10'd512) - (wr_bin - rd_bin_sync);
            wr_desc_free_r  <= (4'd8) - (wr_pkt_bin - rd_pkt_bin_sync);

            if (!en_rf) begin
                pkt_active   <= 1'b0;
                pkt_dropping <= 1'b0;
                step_cnt     <= 8'd0;
                word_lane    <= 2'd0;
            end else if (s_fast_valid) begin
                logic start_new;
                logic drop_this;
                logic [255:0] next_word;

                start_new = !pkt_active;
                if (start_new) begin
                    pkt_active <= 1'b1;
                    pkt_ntones <= s_fast_n_tones;
                    pkt_sidx0  <= s_fast_sample_idx;
                    step_cnt   <= 8'd0;
                    word_lane  <= 2'd0;
                    if ((wr_data_free_r < req_beats) || (wr_desc_free_r == 4'd0)) begin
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
                    if (word_lane == 2'd3) begin
                        fifo_mem[wr_bin[AW-1:0]] <= next_word;
                        wr_bin                   <= wr_bin + 1'b1;
                        wr_gray                  <= bin2gray_a(wr_bin + 1'b1);
                        word_lane                <= 2'd0;
                        word_buf                 <= 256'd0;
                    end else begin
                        word_buf  <= next_word;
                        word_lane <= word_lane + 2'd1;
                    end
                end

                if (s_fast_last) begin
                    if (step_cnt == (N_TIME_STEPS - 1)) begin
                        pkt_active   <= 1'b0;
                        pkt_dropping <= 1'b0;
                        step_cnt     <= 8'd0;
                        if ((N_TIME_STEPS == 1) ? !drop_this : !pkt_dropping) begin
                            desc_mem[wr_pkt_bin[DW-1:0]] <= (N_TIME_STEPS == 1)
                                ? {s_fast_n_tones, s_fast_sample_idx}
                                : {pkt_ntones, pkt_sidx0};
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
    // TX Clock Domain: Zero-Bubble 256-bit Versioned FAST_IQ Packet Emitter
    // -------------------------------------------------------------------------
    wire [DW:0] wr_pkt_bin_sync = gray2bin_d(wr_pkt_s2);
    wire        pkt_avail       = (wr_pkt_bin_sync != rd_pkt_bin);

    reg [255:0] rd_word_r   = 256'd0;
    reg         rd_vld_r    = 1'b0;
    reg         in_pkt      = 1'b0;
    reg [8:0]   beat_idx    = 9'd0;
    reg [8:0]   cur_nbeats  = 9'd128;
    reg [31:0]  seq_num     = 32'd0;
    reg [19:0]  pps_sub_cnt = 20'd0;
    reg [31:0]  pps_sec_r   = 32'd0;

    wire [71:0] cur_desc    = desc_mem[rd_pkt_bin[DW-1:0]];
    wire [7:0]  desc_ntones = cur_desc[71:64];
    wire [63:0] desc_sidx   = cur_desc[63:0];

    wire        sel_pps_syn = ext_pps_en ? pps_pending : (pps_sub_cnt == 20'd0);
    wire [15:0] sel_flags   = 16'h0004
                            | (sel_pps_syn    ? 16'h0100 : 16'h0000)
                            | (ext_clk_locked ? 16'h0400 : 16'h0000);

    // Exact ApertureForge ICD v1.2 FAST_IQ Header (32 bytes = Beat 0)
    wire [255:0] sel_hdr = {
        pps_sec_r,              // [255:224] pps_sec
        {8'd0, cfg_rf_ch},      // [223:208] rf_ch_id
        16'd2,                  // [207:192] sample_fmt = 2 (int32 I+Q)
        16'(N_TIME_STEPS),      // [191:176] n_time_steps = 4
        {8'd0, desc_ntones},    // [175:160] n_chans = active tones (1..128)
        CHAN_OFFSET,            // [159:144] chan_offset (0 for line 0, 128 for line 1)
        cfg_epoch,              // [143:128] cfg_epoch
        desc_sidx,              // [127:64]  first sample_idx of packet
        seq_num,                // [63:32]   seq_num
        sel_flags,              // [31:16]   flags (bits[3:0] = 4'h4 FAST_IQ)
        STREAM_ID               // [15:0]    stream_id
    };

    wire out_can_step = !m_axis_tvalid || m_axis_tready;
    wire rd_pop       = out_can_step && in_pkt && rd_vld_r;
    wire want_fetch   = (!rd_vld_r || rd_pop);
    wire [8:0] next_beat_idx = beat_idx + (rd_pop ? 9'd1 : 9'd0);
    wire can_fetch_in_pkt    = in_pkt && (next_beat_idx < cur_nbeats);
    wire can_fetch_pre       = !in_pkt && enable && pkt_avail && !rd_vld_r;

    always_ff @(posedge tx_clk) begin
        if (tx_all_rst) begin
            wr_pkt_s1       <= '0;
            wr_pkt_s2       <= '0;
            rd_bin          <= '0;
            rd_gray         <= '0;
            rd_pkt_bin      <= '0;
            rd_pkt_gray     <= '0;
            rd_word_r       <= 256'd0;
            rd_vld_r        <= 1'b0;
            in_pkt          <= 1'b0;
            beat_idx        <= 9'd0;
            cur_nbeats      <= 9'd128;
            seq_num         <= 32'd0;
            pps_sub_cnt     <= 20'd0;
            pps_sec_r       <= 32'd0;
            pps_pending     <= 1'b0;
            m_axis_tvalid   <= 1'b0;
            m_axis_tlast    <= 1'b0;
            m_axis_tdata    <= 256'd0;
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

            // Prefetch 1 word from BRAM FIFO
            if (want_fetch) begin
                if (can_fetch_pre || can_fetch_in_pkt) begin
                    rd_word_r <= fifo_mem[rd_bin[AW-1:0]];
                    rd_bin    <= rd_bin + 1'b1;
                    rd_gray   <= bin2gray_a(rd_bin + 1'b1);
                    rd_vld_r  <= 1'b1;
                end else if (rd_pop) begin
                    rd_vld_r <= 1'b0;
                end
            end

            if (out_can_step) begin
                if (!in_pkt) begin
                    if (enable && pkt_avail && rd_vld_r) begin
                        // Emit Beat 0 (Header) while rd_word_r already holds Payload Beat 0!
                        m_axis_tdata    <= sel_hdr;
                        m_axis_tlast    <= 1'b0;
                        m_axis_tvalid   <= 1'b1;
                        m_payload_bytes <= 16'd32 + {3'd0, desc_ntones, 5'd0}; // 32 + n_tones * 32
                        cur_nbeats      <= {1'b0, desc_ntones};
                        beat_idx        <= 9'd0;
                        in_pkt          <= 1'b1;
                        rd_pkt_bin      <= rd_pkt_bin + 1'b1;
                        rd_pkt_gray     <= bin2gray_d(rd_pkt_bin + 1'b1);
                        if (ext_pps_en) pps_pending <= 1'b0;
                    end else begin
                        m_axis_tvalid <= 1'b0;
                    end
                end else begin
                    if (rd_vld_r) begin
                        m_axis_tdata  <= rd_word_r;
                        m_axis_tvalid <= 1'b1;
                        if (beat_idx + 9'd1 >= cur_nbeats) begin
                            m_axis_tlast    <= 1'b1;
                            in_pkt          <= 1'b0;
                            beat_idx        <= 9'd0;
                            seq_num         <= seq_num + 32'd1;
                            stat_tx_packets <= stat_tx_packets + 64'd1;
                            if (!ext_pps_en) begin
                                if (pps_sub_cnt == 20'd249999) begin
                                    pps_sub_cnt <= 20'd0;
                                    pps_sec_r   <= pps_sec_r + 32'd1;
                                end else begin
                                    pps_sub_cnt <= pps_sub_cnt + 20'd1;
                                end
                            end
                        end else begin
                            m_axis_tlast <= 1'b0;
                            beat_idx     <= beat_idx + 9'd1;
                        end
                    end else begin
                        m_axis_tvalid <= 1'b0;
                    end
                end
            end
        end
    end
endmodule
`default_nettype wire
