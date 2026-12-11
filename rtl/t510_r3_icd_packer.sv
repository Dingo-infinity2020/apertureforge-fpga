`timescale 1ns / 1ps
`default_nettype none
// Stage R3: Atomic Whole-Frame Store-and-Forward CDC (rf_clk 384 MHz -> tx_clk 322.265625 MHz)
//           + ICD v1.2 ARRAY_TOD Packetizer (8,032 B = 126 beats, ZERO bubbles, ZERO frame misalignment)
module t510_r3_icd_packer #(
    parameter logic [15:0] STREAM_ID = 16'h0000,
    parameter logic [7:0]  RF_CH_ID  = 8'd0
) (
    input  wire         rf_clk,
    input  wire         rf_rst,
    input  wire [511:0] s_tod_tdata,
    input  wire         s_tod_tvalid,
    input  wire         s_tod_tlast,

    input  wire         tx_clk,
    input  wire         tx_rst,
    input  wire         enable,
    input  wire [15:0]  cfg_epoch,
    output reg  [511:0] m_axis_tdata,
    output reg  [63:0]  m_axis_tkeep,
    output reg          m_axis_tlast,
    output reg          m_axis_tvalid,
    output wire [15:0]  m_payload_bytes,
    input  wire         m_axis_tready,
    output reg  [63:0]  stat_tx_packets,
    output reg  [31:0]  stat_fifo_drops
);
    assign m_payload_bytes = 16'd8032;

    localparam integer AW = 9; // 512 deep x 513-bit = 4 full 125-beat frames
    (* ram_style = "block" *) reg [512:0] fifo_mem [0:(1<<AW)-1];

    reg [AW:0] wr_bin = '0, rd_bin = '0;
    (* DONT_TOUCH = "TRUE" *) reg [AW:0] wr_gray = '0, rd_gray = '0;
    (* ASYNC_REG = "TRUE", DONT_TOUCH = "TRUE" *) reg [AW:0] rd_gray_s1 = '0, rd_gray_s2 = '0;
    (* ASYNC_REG = "TRUE", DONT_TOUCH = "TRUE" *) reg [AW:0] wr_gray_s1 = '0, wr_gray_s2 = '0;

    // Cross-domain reset & enable syncs so both FIFO sides always reset together on dsp_rst
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg en_rf_m1 = 1'b0, en_rf = 1'b0;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg rf_rst_m1 = 1'b1, rf_rst_tx = 1'b1;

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

    wire [AW:0] rd_bin_sync = gray2bin(rd_gray_s2);
    wire [AW:0] wr_used     = wr_bin - rd_bin_sync;
    wire [AW:0] wr_free     = (10'd512) - wr_used;

    reg wr_in_frame   = 1'b0;
    reg wr_drop_frame = 1'b0;

    // Write side (rf_clk): atomic 125-beat whole-frame admission!
    always_ff @(posedge rf_clk) begin
        if (rf_rst) begin
            wr_bin          <= '0;
            wr_gray         <= '0;
            rd_gray_s1      <= '0;
            rd_gray_s2      <= '0;
            en_rf_m1        <= 1'b0;
            en_rf           <= 1'b0;
            wr_in_frame     <= 1'b0;
            wr_drop_frame   <= 1'b0;
            stat_fifo_drops <= 32'd0;
        end else begin
            rd_gray_s1 <= rd_gray;
            rd_gray_s2 <= rd_gray_s1;
            en_rf_m1   <= enable;
            en_rf      <= en_rf_m1;

            if (s_tod_tvalid) begin
                if (!wr_in_frame) begin
                    // Beat 0 of a 125-beat frame: admit entire frame only if enabled & space >= 126
                    if (en_rf && (wr_free >= 10'd126)) begin
                        fifo_mem[wr_bin[AW-1:0]] <= {s_tod_tlast, s_tod_tdata};
                        wr_bin        <= wr_bin + 1'b1;
                        wr_gray       <= bin2gray(wr_bin + 1'b1);
                        wr_in_frame   <= !s_tod_tlast;
                        wr_drop_frame <= 1'b0;
                    end else begin
                        wr_in_frame   <= !s_tod_tlast;
                        wr_drop_frame <= 1'b1;
                        if (en_rf) stat_fifo_drops <= stat_fifo_drops + 32'd1;
                    end
                end else begin
                    if (!wr_drop_frame) begin
                        fifo_mem[wr_bin[AW-1:0]] <= {s_tod_tlast, s_tod_tdata};
                        wr_bin  <= wr_bin + 1'b1;
                        wr_gray <= bin2gray(wr_bin + 1'b1);
                    end
                    if (s_tod_tlast) begin
                        wr_in_frame   <= 1'b0;
                        wr_drop_frame <= 1'b0;
                    end
                end
            end
        end
    end

    // Read side (tx_clk)
    always_ff @(posedge tx_clk) begin
        if (tx_rst) begin
            rf_rst_m1 <= 1'b1;
            rf_rst_tx <= 1'b1;
        end else begin
            rf_rst_m1 <= rf_rst;
            rf_rst_tx <= rf_rst_m1;
        end
    end

    wire tx_all_rst = tx_rst || rf_rst_tx;
    wire fifo_empty = (rd_gray == wr_gray_s2);
    reg [512:0] rd_word;
    reg         rd_vld = 1'b0;
    wire        rd_pop;

    always_ff @(posedge tx_clk) begin
        if (tx_all_rst) begin
            rd_bin     <= '0;
            rd_gray    <= '0;
            wr_gray_s1 <= '0;
            wr_gray_s2 <= '0;
            rd_vld     <= 1'b0;
        end else begin
            wr_gray_s1 <= wr_gray;
            wr_gray_s2 <= wr_gray_s1;
            if (!rd_vld || rd_pop) begin
                if (!fifo_empty) begin
                    rd_word <= fifo_mem[rd_bin[AW-1:0]];
                    rd_bin  <= rd_bin + 1'b1;
                    rd_gray <= bin2gray(rd_bin + 1'b1);
                    rd_vld  <= 1'b1;
                end else begin
                    rd_vld  <= 1'b0;
                end
            end
        end
    end

    reg [7:0]   beat_idx    = 8'd0;
    reg         in_pkt      = 1'b0;
    reg [255:0] prev_hi     = 256'd0;
    reg [31:0]  seq_num     = 32'd0;
    reg [63:0]  sample_idx  = 64'd0;
    reg [15:0]  pps_sub_cnt = 16'd0;
    reg [31:0]  pps_sec     = 32'd0;

    wire [15:0] chan_offset = ({8'd0, RF_CH_ID} * 16'd1000);
    wire        pps_sync    = (pps_sub_cnt == 16'd0);
    wire [15:0] hdr_flags   = 16'h0403 | (pps_sync ? 16'h0100 : 16'h0000);

    wire [255:0] icd_hdr = {
        pps_sec,
        {8'd0, RF_CH_ID},
        16'd2,
        16'd1,
        16'd1000,
        chan_offset,
        cfg_epoch,
        sample_idx,
        seq_num,
        hdr_flags,
        STREAM_ID
    };

    wire [AW:0] wr_bin_sync = gray2bin(wr_gray_s2);
    wire [AW:0] fifo_used   = wr_bin_sync - rd_bin;
    wire        frame_ready = (fifo_used >= 10'd124);

    wire out_can_step = !m_axis_tvalid || m_axis_tready;
    wire need_fifo    = (!in_pkt && enable && rd_vld && frame_ready) || (in_pkt && beat_idx < 8'd125);
    assign rd_pop     = out_can_step && need_fifo && rd_vld && (enable || in_pkt);

    always_ff @(posedge tx_clk) begin
        if (tx_all_rst) begin
            m_axis_tvalid   <= 1'b0;
            m_axis_tlast    <= 1'b0;
            m_axis_tkeep    <= 64'hFFFF_FFFF_FFFF_FFFF;
            in_pkt          <= 1'b0;
            beat_idx        <= 8'd0;
            seq_num         <= 32'd0;
            sample_idx      <= 64'd0;
            pps_sub_cnt     <= 16'd0;
            pps_sec         <= 32'd0;
            stat_tx_packets <= 64'd0;
        end else if (out_can_step) begin
            if (!in_pkt) begin
                if (enable && rd_vld && frame_ready) begin
                    m_axis_tdata  <= {rd_word[255:0], icd_hdr};
                    m_axis_tkeep  <= 64'hFFFF_FFFF_FFFF_FFFF;
                    m_axis_tlast  <= 1'b0;
                    m_axis_tvalid <= 1'b1;
                    prev_hi       <= rd_word[511:256];
                    in_pkt        <= 1'b1;
                    beat_idx      <= 8'd1;
                end else begin
                    m_axis_tvalid <= 1'b0;
                end
            end else if (beat_idx < 8'd125) begin
                if (rd_vld) begin
                    m_axis_tdata  <= {rd_word[255:0], prev_hi};
                    m_axis_tkeep  <= 64'hFFFF_FFFF_FFFF_FFFF;
                    m_axis_tlast  <= 1'b0;
                    m_axis_tvalid <= 1'b1;
                    prev_hi       <= rd_word[511:256];
                    beat_idx      <= beat_idx + 8'd1;
                end else begin
                    m_axis_tvalid <= 1'b0;
                end
            end else begin
                m_axis_tdata    <= {256'd0, prev_hi};
                m_axis_tkeep    <= 64'h0000_0000_FFFF_FFFF;
                m_axis_tlast    <= 1'b1;
                m_axis_tvalid   <= 1'b1;
                in_pkt          <= 1'b0;
                beat_idx        <= 8'd0;
                seq_num         <= seq_num + 32'd1;
                sample_idx      <= sample_idx + 64'd1;
                if (pps_sub_cnt == 16'd9999) begin pps_sub_cnt <= 16'd0; pps_sec <= pps_sec + 32'd1; end else pps_sub_cnt <= pps_sub_cnt + 16'd1;
                stat_tx_packets <= stat_tx_packets + 64'd1;
            end
        end
    end
endmodule
`default_nettype wire
