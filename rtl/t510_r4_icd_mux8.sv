`timescale 1ns / 1ps
`default_nettype none
// Stage R4: 8-Channel Store-and-Forward CDC (rf_clk 384 MHz -> tx_clk 322.265625 MHz)
//           + ICD v1.2 ARRAY_TOD Round-Robin Packetizer (80,000 pps / 5.17 Gbps)
// - Each channel ch=0..7 delivers 125 beats x 512-bit (8,000 B = 1,000 resonators x int32 I/Q) @ 10.000 kHz
// - Store-and-forward per-channel async FIFO (256 deep x 513-bit = 2 full frames) guarantees ZERO mid-packet
//   tvalid bubbles into af_core100g_shell / CMAC TX.
// - Dual-mode 1 PPS timestamping:
//     ext_pps_en == 0 (default): internal 10,000-frame free-run second counter
//     ext_pps_en == 1:           external 1 PPS rising edge resets sub-second phase & increments pps_sec
module t510_r4_icd_mux8 #(
    parameter integer      N_CH      = 8,
    parameter logic [15:0] STREAM_ID = 16'h0000, // 0x0000 = Board 0, 0x0001 = Board 1
    parameter logic [7:0]  RF_CH_BASE= 8'd0     // 0 for Board 0 (RF 0..7), 8 for Board 1 (RF 8..15)
) (
    // RF domain (384 MHz)
    input  wire                 rf_clk,
    input  wire                 rf_rst,
    input  wire [N_CH-1:0]      s_tod_tvalid,
    input  wire [N_CH-1:0]      s_tod_tlast,
    input  wire [N_CH*512-1:0]  s_tod_tdata,

    // CMAC TX domain (322.265625 MHz)
    input  wire                 tx_clk,
    input  wire                 tx_rst,
    input  wire                 enable,
    input  wire [7:0]           ch_enable_mask, // bit[c]=1 enables RF channel c (default 8'hFF)
    input  wire [15:0]          cfg_epoch,
    input  wire                 ext_pps_en,     // 0=internal 10kHz free-run, 1=external 1 PPS pin
    input  wire                 ext_pps_in,     // async external 1 PPS input (active high pulse)
    input  wire                 ext_clk_locked, // 1=external 10MHz/LMK PLL1 locked

    output reg  [511:0]         m_axis_tdata,
    output reg  [63:0]          m_axis_tkeep,
    output reg                  m_axis_tlast,
    output reg                  m_axis_tvalid,
    output wire [15:0]          m_payload_bytes,
    input  wire                 m_axis_tready,

    output reg  [63:0]          stat_tx_packets,
    output reg  [31:0]          stat_fifo_drops,
    output reg  [31:0]          stat_pps_sec
);
    assign m_payload_bytes = 16'd8032;

    localparam integer AW = 8; // 256 deep x 513-bit = 2 full 125-beat frames per channel

    function automatic [AW:0] bin2gray(input [AW:0] b);
        bin2gray = b ^ (b >> 1);
    endfunction

    function automatic [AW:0] gray2bin(input [AW:0] g);
        integer k;
        begin
            gray2bin[AW] = g[AW];
            for (k = AW - 1; k >= 0; k = k - 1)
                gray2bin[k] = gray2bin[k + 1] ^ g[k];
        end
    endfunction

    // Synchronize external 1 PPS edge into tx_clk
    (* ASYNC_REG = "TRUE" *) reg pps_m1 = 1'b0, pps_m2 = 1'b0, pps_prev = 1'b0;
    reg pps_pending = 1'b0;
    always_ff @(posedge tx_clk) begin
        if (tx_rst) begin
            pps_m1   <= 1'b0;
            pps_m2   <= 1'b0;
            pps_prev <= 1'b0;
        end else begin
            pps_m1   <= ext_pps_in;
            pps_m2   <= pps_m1;
            pps_prev <= pps_m2;
        end
    end
    wire ext_pps_rise = pps_m2 && !pps_prev;

    // Synchronize enable -> rf_clk and rf_rst -> tx_clk for atomic whole-frame FIFO safety
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg en_rf_m1 = 1'b0, en_rf = 1'b0;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg rf_rst_m1 = 1'b1, rf_rst_tx = 1'b1;
    always_ff @(posedge rf_clk) begin
        if (rf_rst) begin en_rf_m1 <= 1'b0; en_rf <= 1'b0; end
        else begin en_rf_m1 <= enable; en_rf <= en_rf_m1; end
    end
    always_ff @(posedge tx_clk) begin
        if (tx_rst) begin rf_rst_m1 <= 1'b1; rf_rst_tx <= 1'b1; end
        else begin rf_rst_m1 <= rf_rst; rf_rst_tx <= rf_rst_m1; end
    end
    wire tx_all_rst = tx_rst || rf_rst_tx;

    // Per-channel 1D async FIFOs (rf_clk -> tx_clk)
    wire [N_CH-1:0] ch_frame_ready;
    wire [N_CH-1:0] ch_rd_vld;
    wire [512:0]    ch_rd_word [0:N_CH-1];
    wire [N_CH-1:0] ch_drop_pulse;
    reg  [N_CH-1:0] ch_rd_pop;

    genvar ci;
    generate
        for (ci = 0; ci < N_CH; ci = ci + 1) begin : g_ch_fifo
            (* ram_style = "block" *) reg [512:0] fifo_mem [0:(1<<AW)-1];
            reg [AW:0] wr_bin = '0, rd_bin = '0;
            (* DONT_TOUCH = "TRUE" *) reg [AW:0] wr_gray = '0, rd_gray = '0;
            (* ASYNC_REG = "TRUE", DONT_TOUCH = "TRUE" *) reg [AW:0] rd_gray_s1 = '0, rd_gray_s2 = '0;
            (* ASYNC_REG = "TRUE", DONT_TOUCH = "TRUE" *) reg [AW:0] wr_gray_s1 = '0, wr_gray_s2 = '0;

            wire [AW:0] rd_bin_sync = gray2bin(rd_gray_s2);
            wire [AW:0] wr_used     = wr_bin - rd_bin_sync;
            wire [AW:0] wr_free     = (9'd256) - wr_used;

            reg wr_in_frame   = 1'b0;
            reg wr_drop_frame = 1'b0;
            reg drop_q        = 1'b0;
            reg wr_has_room   = 1'b0;
            always_ff @(posedge rf_clk) begin
                if (rf_rst) begin
                    wr_bin        <= '0;
                    wr_gray       <= '0;
                    rd_gray_s1    <= '0;
                    rd_gray_s2    <= '0;
                    wr_in_frame   <= 1'b0;
                    wr_drop_frame <= 1'b0;
                    drop_q        <= 1'b0;
                    wr_has_room   <= 1'b0;
                end else begin
                    rd_gray_s1  <= rd_gray;
                    rd_gray_s2  <= rd_gray_s1;
                    wr_has_room <= en_rf && (wr_free >= 9'd127);
                    drop_q      <= 1'b0;
                    if (s_tod_tvalid[ci]) begin
                        if (!wr_in_frame) begin
                            if (wr_has_room) begin
                                fifo_mem[wr_bin[AW-1:0]] <= {s_tod_tlast[ci], s_tod_tdata[ci*512 +: 512]};
                                wr_bin        <= wr_bin + 1'b1;
                                wr_gray       <= bin2gray(wr_bin + 1'b1);
                                wr_in_frame   <= !s_tod_tlast[ci];
                                wr_drop_frame <= 1'b0;
                            end else begin
                                wr_in_frame   <= !s_tod_tlast[ci];
                                wr_drop_frame <= 1'b1;
                                drop_q        <= en_rf;
                            end
                        end else begin
                            if (!wr_drop_frame) begin
                                fifo_mem[wr_bin[AW-1:0]] <= {s_tod_tlast[ci], s_tod_tdata[ci*512 +: 512]};
                                wr_bin  <= wr_bin + 1'b1;
                                wr_gray <= bin2gray(wr_bin + 1'b1);
                            end
                            if (s_tod_tlast[ci]) begin
                                wr_in_frame   <= 1'b0;
                                wr_drop_frame <= 1'b0;
                            end
                        end
                    end
                end
            end
            assign ch_drop_pulse[ci] = drop_q;

            wire fifo_empty = (rd_gray == wr_gray_s2);
            reg [512:0] rd_word_r;
            reg         rd_vld_r = 1'b0;
            always_ff @(posedge tx_clk) begin
                if (tx_all_rst) begin
                    rd_bin     <= '0;
                    rd_gray    <= '0;
                    wr_gray_s1 <= '0;
                    wr_gray_s2 <= '0;
                    rd_vld_r   <= 1'b0;
                end else begin
                    wr_gray_s1 <= wr_gray;
                    wr_gray_s2 <= wr_gray_s1;
                    if (!rd_vld_r || ch_rd_pop[ci]) begin
                        if (!fifo_empty) begin
                            rd_word_r <= fifo_mem[rd_bin[AW-1:0]];
                            rd_bin    <= rd_bin + 1'b1;
                            rd_gray   <= bin2gray(rd_bin + 1'b1);
                            rd_vld_r  <= 1'b1;
                        end else begin
                            rd_vld_r  <= 1'b0;
                        end
                    end
                end
            end

            wire [AW:0] wr_bin_sync = gray2bin(wr_gray_s2);
            wire [AW:0] fifo_used   = wr_bin_sync - rd_bin;
            reg         frame_rdy_r = 1'b0;
            always_ff @(posedge tx_clk) begin
                if (tx_all_rst) frame_rdy_r <= 1'b0;
                else            frame_rdy_r <= ch_enable_mask[ci] && rd_vld_r && !ch_rd_pop[ci] && (fifo_used >= 9'd124);
            end
            assign ch_rd_vld[ci]      = rd_vld_r;
            assign ch_rd_word[ci]     = rd_word_r;
            assign ch_frame_ready[ci] = frame_rdy_r;
        end
    endgenerate

    // Aggregate drop counter in rf_clk
    always_ff @(posedge rf_clk) begin
        if (rf_rst) begin
            stat_fifo_drops <= 32'd0;
        end else if (|ch_drop_pulse) begin
            stat_fifo_drops <= stat_fifo_drops + 32'd1;
        end
    end

    // Round-Robin Arbiter & Zero-Bubble ICD v1.2 Packer (tx_clk)
    reg [2:0]   rr_ptr      = 3'd0;
    reg [2:0]   cur_ch      = 3'd0;
    reg         in_pkt      = 1'b0;
    reg [7:0]   beat_idx    = 8'd0;
    reg [255:0] prev_hi     = 256'd0;

    reg [31:0]  seq_num     = 32'd0;
    reg [63:0]  ch_sidx [0:N_CH-1];
    reg [15:0]  ch_pps_sub [0:N_CH-1];
    reg [31:0]  pps_sec_r   = 32'd0;

    // Pick next ready & enabled channel starting from rr_ptr
    reg         arb_found;
    reg [2:0]   arb_ch;
    always_comb begin
        integer k;
        logic [2:0] c;
        arb_found = 1'b0;
        arb_ch    = rr_ptr;
        for (k = 0; k < N_CH; k = k + 1) begin
            c = rr_ptr + k[2:0];
            if (!arb_found && ch_frame_ready[c]) begin
                arb_found = 1'b1;
                arb_ch    = c;
            end
        end
    end

    // 1-cycle registered arbiter output (breaks frame_rdy_r -> arb -> BRAM ENARDEN path)
    reg         arb_found_r = 1'b0;
    reg [2:0]   arb_ch_r    = 3'd0;

    wire out_can_step = !m_axis_tvalid || m_axis_tready;

    always_comb begin
        ch_rd_pop = '0;
        if (out_can_step) begin
            if (!in_pkt && enable && arb_found_r) begin
                ch_rd_pop[arb_ch_r] = 1'b1;
            end else if (in_pkt && beat_idx < 8'd125 && ch_rd_vld[cur_ch]) begin
                ch_rd_pop[cur_ch] = 1'b1;
            end
        end
    end

    wire [7:0]  sel_rf_ch   = RF_CH_BASE + {5'd0, arb_ch_r};
    wire [15:0] sel_choff   = ({8'd0, sel_rf_ch} * 16'd1000);
    wire        sel_pps_syn = ext_pps_en ? pps_pending : (ch_pps_sub[arb_ch_r] == 16'd0);
    wire [15:0] sel_flags   = 16'h0003
                            | (sel_pps_syn    ? 16'h0100 : 16'h0000)
                            | (ext_clk_locked ? 16'h0400 : 16'h0000);

    wire [255:0] sel_hdr = {
        pps_sec_r,                   // [255:224] pps_sec
        {8'd0, sel_rf_ch},          // [223:208] rf_ch_id
        16'd2,                      // [207:192] sample_fmt = 2 (int32 I+Q)
        16'd1,                      // [191:176] n_time_steps = 1
        16'd1000,                   // [175:160] n_chans = 1000
        sel_choff,                   // [159:144] chan_offset
        cfg_epoch,                   // [143:128] cfg_epoch
        ch_sidx[arb_ch_r],           // [127:64]  sample_idx
        seq_num,                     // [63:32]   seq_num
        sel_flags,                   // [31:16]   flags
        STREAM_ID                    // [15:0]    stream_id
    };

    always_ff @(posedge tx_clk) begin
        if (tx_all_rst) begin
            m_axis_tvalid   <= 1'b0;
            m_axis_tlast    <= 1'b0;
            m_axis_tkeep    <= 64'hFFFF_FFFF_FFFF_FFFF;
            in_pkt          <= 1'b0;
            arb_found_r     <= 1'b0;
            arb_ch_r        <= 3'd0;
            rr_ptr          <= 3'd0;
            cur_ch          <= 3'd0;
            beat_idx        <= 8'd0;
            seq_num         <= 32'd0;
            pps_sec_r       <= 32'd0;
            pps_pending     <= 1'b0;
            stat_tx_packets <= 64'd0;
            stat_pps_sec    <= 32'd0;
            for (int c = 0; c < N_CH; c = c + 1) begin
                ch_sidx[c]    <= 64'd0;
                ch_pps_sub[c] <= 16'd0;
            end
        end else begin
            if (ext_pps_en && ext_pps_rise) begin
                pps_sec_r   <= pps_sec_r + 32'd1;
                pps_pending <= 1'b1;
            end
            stat_pps_sec <= pps_sec_r;

            if (!in_pkt && !arb_found_r && enable && arb_found) begin
                arb_found_r <= 1'b1;
                arb_ch_r    <= arb_ch;
            end

            if (out_can_step) begin
                if (!in_pkt) begin
                    if (enable && arb_found_r) begin
                        m_axis_tdata  <= {ch_rd_word[arb_ch_r][255:0], sel_hdr};
                        m_axis_tkeep  <= 64'hFFFF_FFFF_FFFF_FFFF;
                        m_axis_tlast  <= 1'b0;
                        m_axis_tvalid <= 1'b1;
                        prev_hi       <= ch_rd_word[arb_ch_r][511:256];
                        cur_ch        <= arb_ch_r;
                        rr_ptr        <= arb_ch_r + 3'd1;
                        in_pkt        <= 1'b1;
                        arb_found_r   <= 1'b0;
                        beat_idx      <= 8'd1;
                        if (ext_pps_en && arb_ch_r == 3'd7) pps_pending <= 1'b0;
                    end else begin
                        m_axis_tvalid <= 1'b0;
                    end
                end else if (beat_idx < 8'd125) begin
                    m_axis_tdata  <= {ch_rd_word[cur_ch][255:0], prev_hi};
                    m_axis_tkeep  <= 64'hFFFF_FFFF_FFFF_FFFF;
                    m_axis_tlast  <= 1'b0;
                    m_axis_tvalid <= 1'b1;
                    prev_hi       <= ch_rd_word[cur_ch][511:256];
                    beat_idx      <= beat_idx + 8'd1;
                end else begin
                    // Final beat 125 (32 bytes = last 4 resonators)
                    m_axis_tdata    <= {256'd0, prev_hi};
                    m_axis_tkeep    <= 64'h0000_0000_FFFF_FFFF;
                    m_axis_tlast    <= 1'b1;
                    m_axis_tvalid   <= 1'b1;
                    in_pkt          <= 1'b0;
                    beat_idx        <= 8'd0;
                    seq_num         <= seq_num + 32'd1;
                    ch_sidx[cur_ch] <= ch_sidx[cur_ch] + 64'd1;
                    if (ch_pps_sub[cur_ch] == 16'd9999) begin
                        ch_pps_sub[cur_ch] <= 16'd0;
                        if (!ext_pps_en && cur_ch == 3'd0) pps_sec_r <= pps_sec_r + 32'd1;
                    end else begin
                        ch_pps_sub[cur_ch] <= ch_pps_sub[cur_ch] + 16'd1;
                    end
                    stat_tx_packets <= stat_tx_packets + 64'd1;
                end
            end
        end
    end
endmodule
`default_nettype wire
