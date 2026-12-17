`timescale 1ns / 1ps
`default_nettype none
// Stage A1 / R4: 8-Channel Per-Channel-Clocked Store-and-Forward CDC (ch_rf_clk[c] 384 MHz -> tx_clk 322.265625 MHz)
//                + Pre-FIFO Global Frame Timestamping + ICD v1.2 ARRAY_TOD Round-Robin Packetizer
// - Each channel's write-side FIFO runs on its OWN ch_rf_clk[c] (zero BUFGCE clock skew vs u_ddc).
// - sample_idx is stamped BEFORE the async FIFO in ch_rf_clk[c] and advances unconditionally on every
//   10 kHz frame (even on FIFO drop), while seq_num increments independently per transmitted packet.
module t510_r4_icd_mux8 #(
    parameter integer      N_CH      = 8,
    parameter logic [15:0] STREAM_ID = 16'h0000, // 0x0000 = Board 0, 0x0001 = Board 1
    parameter logic [7:0]  RF_CH_BASE= 8'd0     // 0 for Board 0 (RF 0..7), 8 for Board 1 (RF 8..15)
) (
    // Per-channel RF clock/reset domain (384 MHz, matches each channel's BUFGCE)
    input  wire [N_CH-1:0]      ch_rf_clk,
    input  wire [N_CH-1:0]      ch_rf_rst,
    input  wire [N_CH-1:0]      ch_rst_req,     // always-on rf_clk per-ch reset (held high through BUFGCE wake-up)
    input  wire                 rf_rst,         // global DSP reset for tx_clk domain reset sync
    input  wire [N_CH-1:0]      s_tod_tvalid,
    input  wire [N_CH-1:0]      s_tod_tlast,
    input  wire [N_CH*512-1:0]  s_tod_tdata,

    // CMAC TX domain (322.265625 MHz)
    input  wire                 tx_clk,
    input  wire                 tx_rst,
    input  wire                 enable,         // registered science acquisition enable in tx_clk (decoupled from link_ok)
    input  wire                 link_ok = 1'b1, // registered CMAC rx_aligned in tx_clk (gates packet TX only, never resets sample_idx)
    input  wire [7:0]           ch_enable_mask, // bit[c]=1 enables RF channel c
    input  wire [15:0]          cfg_epoch,
    input  wire [31:0]          window_limit = 32'd0, // software commits while idle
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
    output reg  [31:0]          stat_pps_sec,
    output reg                  align_lost_sticky = 1'b0,
    output reg  [15:0]          align_lost_cnt    = 16'd0,
    output reg  [31:0]          fault_first_sidx  = 32'd0,
    output reg                  fault_sidx_valid  = 1'b0,
    output reg                  dp_rst_seen       = 1'b0,
    output reg  [31:0]          align_lost_max_cycles = 32'd0
);
    assign m_payload_bytes = 16'd8032;

    localparam integer AW = 9; // 512 deep x 513-bit = 4 full 125-beat frames (400 us) per channel (same RAMB36E2 depth)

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

    // Synchronize global rf_rst -> tx_clk (never fabricated by tx_rst)
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg rf_rst_m1 = 1'b0, rf_rst_tx = 1'b0;
    always_ff @(posedge tx_clk) begin
        rf_rst_m1 <= rf_rst;
        rf_rst_tx <= rf_rst_m1;
    end
    wire tx_all_rst = tx_rst || rf_rst_tx;

    // Datapath reset (tx_rst) during an active epoch permanently kills that epoch
    // until software stops (enable=0, rf_rst=1) and starts a NEW cfg_epoch.
    reg        active_epoch_r      = 1'b0;
    reg [15:0] active_epoch_val    = 16'd0;
    reg        epoch_killed_by_rst = 1'b0;
    reg [15:0] killed_epoch        = 16'd0;
    always_ff @(posedge tx_clk) begin
        if (tx_rst) begin
            if ((enable || active_epoch_r) && !epoch_killed_by_rst) begin
                epoch_killed_by_rst <= 1'b1;
                killed_epoch        <= active_epoch_r ? active_epoch_val : cfg_epoch;
                dp_rst_seen         <= 1'b1;
            end
        end else if (rf_rst_tx && !enable) begin
            active_epoch_r <= 1'b0;
            if (epoch_killed_by_rst && (cfg_epoch != killed_epoch)) begin
                epoch_killed_by_rst <= 1'b0;
                dp_rst_seen         <= 1'b0;
            end else if (!epoch_killed_by_rst) begin
                dp_rst_seen         <= 1'b0;
            end
        end else if (enable && !epoch_killed_by_rst) begin
            active_epoch_r   <= 1'b1;
            active_epoch_val <= cfg_epoch;
        end
    end
    wire eff_enable = enable && !epoch_killed_by_rst;

    // Launch into each gated RF clock from one TX flip-flop. The TX
    // packet state machine still sees the immediate same-domain kill.
    reg rf_enable_tx = 1'b0;
    always_ff @(posedge tx_clk)
        rf_enable_tx <= !tx_rst && eff_enable;

    // Per-channel 1D async FIFOs (ch_rf_clk[ci] -> tx_clk) + pre-FIFO 4-deep timestamp ring
    wire [N_CH-1:0] ch_frame_ready;
    wire [N_CH-1:0] ch_rd_vld;
    wire [512:0]    ch_rd_word [0:N_CH-1];
    wire [63:0]     ch_rd_sidx [0:N_CH-1];
    wire [N_CH-1:0] ch_drop_tx_pulse;
    reg  [N_CH-1:0] ch_rd_pop;
    reg  [N_CH-1:0] ch_ts_pop;

    genvar ci;
    generate
        for (ci = 0; ci < N_CH; ci = ci + 1) begin : g_ch_fifo
            (* ram_style = "block" *) reg [512:0] fifo_mem [0:(1<<AW)-1];
            reg [AW:0] wr_bin = '0, rd_bin = '0;
            (* DONT_TOUCH = "TRUE" *) reg [AW:0] wr_gray = '0, rd_gray = '0;
            (* ASYNC_REG = "TRUE", DONT_TOUCH = "TRUE" *) reg [AW:0] rd_gray_s1 = '0, rd_gray_s2 = '0;
            (* ASYNC_REG = "TRUE", DONT_TOUCH = "TRUE" *) reg [AW:0] wr_gray_s1 = '0, wr_gray_s2 = '0;

            // Sync tx_clk enable -> ch_rf_clk[ci]
            (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg en_ch_m1 = 1'b0, en_ch = 1'b0;
            always_ff @(posedge ch_rf_clk[ci]) begin
                if (ch_rf_rst[ci]) begin en_ch_m1 <= 1'b0; en_ch <= 1'b0; end
                else begin en_ch_m1 <= rf_enable_tx; en_ch <= en_ch_m1; end
            end

            // Pre-FIFO 8-slot timestamp ring (max 4 frames in 512-deep data FIFO -> 0 overflow risk)
            reg [63:0] ts_mem [0:7];
            reg [2:0]  wr_frm_cnt = 3'd0;
            reg [2:0]  rd_frm_cnt = 3'd0;
            reg [63:0] ch_frame_idx = 64'd0;
            // Software holds the limit fixed throughout the capture. Clock
            // startup and DAC preload give it time to settle before enable.
            (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *)
            reg [31:0] window_limit_m1 = '0, window_limit_rf = '0;
            always_ff @(posedge ch_rf_clk[ci]) begin
                window_limit_m1 <= window_limit;
                window_limit_rf <= window_limit_m1;
            end

            reg window_done = 1'b0;
            reg last_window_frame = 1'b0;
            always_ff @(posedge ch_rf_clk[ci]) begin
                last_window_frame <= (ch_frame_idx[30:0] == window_limit_rf[30:0]);
                if (ch_rf_rst[ci] || !en_ch) begin
                    window_done <= 1'b0;
                end else if (s_tod_tvalid[ci] && s_tod_tlast[ci]
                             && window_limit_rf[31] && last_window_frame) begin
                    window_done <= 1'b1;
                end
            end

            wire [AW:0] rd_bin_sync = gray2bin(rd_gray_s2);
            wire [AW:0] wr_used     = wr_bin - rd_bin_sync;
            wire [AW:0] wr_free     = 10'd512 - wr_used;

            reg wr_in_frame   = 1'b0;
            reg wr_drop_frame = 1'b0;
            reg drop_tog      = 1'b0;
            reg wr_has_room   = 1'b0;
            wire admit_frame = wr_has_room && !window_done;

            always_ff @(posedge ch_rf_clk[ci]) begin
                if (ch_rf_rst[ci]) begin
                    wr_bin        <= '0;
                    wr_gray       <= '0;
                    rd_gray_s1    <= '0;
                    rd_gray_s2    <= '0;
                    wr_in_frame   <= 1'b0;
                    wr_drop_frame <= 1'b0;
                    drop_tog      <= 1'b0;
                    wr_has_room   <= 1'b0;
                    wr_frm_cnt    <= 3'd0;
                    ch_frame_idx  <= 64'd0;
                end else begin
                    rd_gray_s1  <= rd_gray;
                    rd_gray_s2  <= rd_gray_s1;
                    wr_has_room <= en_ch && (wr_free >= 10'd127);

                    if (!en_ch) begin
                        ch_frame_idx <= 64'd0;
                    end

                    if (s_tod_tvalid[ci]) begin
                        if (!wr_in_frame) begin
                            if (admit_frame) begin
                                fifo_mem[wr_bin[AW-1:0]] <= {s_tod_tlast[ci], s_tod_tdata[ci*512 +: 512]};
                                wr_bin        <= wr_bin + 1'b1;
                                wr_gray       <= bin2gray(wr_bin + 1'b1);
                                ts_mem[wr_frm_cnt] <= ch_frame_idx;
                                wr_frm_cnt    <= wr_frm_cnt + 3'd1;
                                wr_in_frame   <= !s_tod_tlast[ci];
                                wr_drop_frame <= 1'b0;
                            end else begin
                                wr_in_frame   <= !s_tod_tlast[ci];
                                wr_drop_frame <= 1'b1;
                                if (en_ch && !window_done) drop_tog <= ~drop_tog;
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

                        // Advance pre-FIFO frame index unconditionally on every completed 10 kHz frame (even if dropped!)
                        if (s_tod_tlast[ci] && en_ch) begin
                            ch_frame_idx <= ch_frame_idx + 64'd1;
                        end
                    end
                end
            end

            // Sync per-channel continuous reset request (always-on rf_clk) -> tx_clk.
            // Keeps read-side FIFO in reset until AFTER BUFGCE restarts ch_rf_clk[ci] and
            // ch_rf_rst[ci] clears wr_bin/wr_gray to 0, preventing stale-wr_gray prefetch & +96 shift.
            (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg ch_rst_tx_m1 = 1'b1, ch_rst_tx = 1'b1;
            always_ff @(posedge tx_clk) begin
                if (tx_all_rst) begin
                    ch_rst_tx_m1 <= 1'b1;
                    ch_rst_tx    <= 1'b1;
                end else begin
                    ch_rst_tx_m1 <= ch_rst_req[ci];
                    ch_rst_tx    <= ch_rst_tx_m1;
                end
            end
            wire ch_rd_rst = tx_all_rst || ch_rst_tx;

            // Sync drop toggle ch_rf_clk[ci] -> tx_clk
            (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg drop_tog_m1 = 1'b0, drop_tog_m2 = 1'b0, drop_tog_d = 1'b0;
            always_ff @(posedge tx_clk) begin
                if (ch_rd_rst) begin
                    drop_tog_m1 <= 1'b0;
                    drop_tog_m2 <= 1'b0;
                    drop_tog_d  <= 1'b0;
                end else begin
                    drop_tog_m1 <= drop_tog;
                    drop_tog_m2 <= drop_tog_m1;
                    drop_tog_d  <= drop_tog_m2;
                end
            end
            assign ch_drop_tx_pulse[ci] = drop_tog_m2 ^ drop_tog_d;

            wire fifo_empty = (rd_gray == wr_gray_s2);
            reg [512:0] rd_word_r;
            reg         rd_vld_r = 1'b0;
            always_ff @(posedge tx_clk) begin
                if (ch_rd_rst) begin
                    rd_bin     <= '0;
                    rd_gray    <= '0;
                    wr_gray_s1 <= '0;
                    wr_gray_s2 <= '0;
                    rd_vld_r   <= 1'b0;
                    rd_frm_cnt <= 3'd0;
                end else begin
                    wr_gray_s1 <= wr_gray;
                    wr_gray_s2 <= wr_gray_s1;
                    if (ch_ts_pop[ci]) begin
                        rd_frm_cnt <= rd_frm_cnt + 3'd1;
                    end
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
                if (ch_rd_rst) frame_rdy_r <= 1'b0;
                else           frame_rdy_r <= ch_enable_mask[ci] && rd_vld_r && !ch_rd_pop[ci] && (fifo_used >= 10'd124) && (fifo_used <= 10'd512);
            end
            assign ch_rd_vld[ci]      = rd_vld_r;
            assign ch_rd_word[ci]     = rd_word_r;
            assign ch_rd_sidx[ci]     = ts_mem[rd_frm_cnt];
            assign ch_frame_ready[ci] = frame_rdy_r;
        end
    endgenerate

    // Aggregate per-channel drop counter cleanly in tx_clk
    wire [3:0] drop_sum_tx =
        {3'd0, ch_drop_tx_pulse[0]} + {3'd0, ch_drop_tx_pulse[1]} +
        {3'd0, ch_drop_tx_pulse[2]} + {3'd0, ch_drop_tx_pulse[3]} +
        {3'd0, ch_drop_tx_pulse[4]} + {3'd0, ch_drop_tx_pulse[5]} +
        {3'd0, ch_drop_tx_pulse[6]} + {3'd0, ch_drop_tx_pulse[7]};

    always_ff @(posedge tx_clk) begin
        if (tx_all_rst) begin
            stat_fifo_drops <= 32'd0;
        end else if (|drop_sum_tx) begin
            stat_fifo_drops <= stat_fifo_drops + {28'd0, drop_sum_tx};
        end
    end

    // Round-Robin Arbiter & Zero-Bubble ICD v1.2 Packer (tx_clk)
    reg [2:0]   rr_ptr      = 3'd0;
    reg [2:0]   cur_ch      = 3'd0;
    reg         in_pkt      = 1'b0;
    reg [7:0]   beat_idx    = 8'd0;
    reg [255:0] prev_hi     = 256'd0;

    reg [31:0]  seq_num     = 32'd0;
    reg [15:0]  ch_pps_sub [0:N_CH-1];
    reg [31:0]  pps_sec_r   = 32'd0;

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

    reg         arb_found_r = 1'b0;
    reg [2:0]   arb_ch_r    = 3'd0;

    wire out_can_step = !m_axis_tvalid || m_axis_tready;

    always_comb begin
        ch_rd_pop = '0;
        ch_ts_pop = '0;
        if (out_can_step) begin
            if (!in_pkt && eff_enable && link_ok && arb_found_r) begin
                ch_rd_pop[arb_ch_r] = 1'b1;
                ch_ts_pop[arb_ch_r] = 1'b1;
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
        sel_choff,                  // [159:144] chan_offset
        cfg_epoch,                  // [143:128] cfg_epoch
        ch_rd_sidx[arb_ch_r],       // [127:64]  pre-FIFO stamped sample_idx
        seq_num,                    // [63:32]   seq_num
        sel_flags,                  // [31:16]   flags
        STREAM_ID                   // [15:0]    stream_id
    };

    reg         link_ok_d     = 1'b1;
    reg  [31:0] last_sidx_tx  = 32'd0;
    reg  [31:0] align_lost_cur_cycles = 32'd0;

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
            stat_tx_packets   <= 64'd0;
            stat_pps_sec      <= 32'd0;
            link_ok_d         <= link_ok;
            if (tx_rst && (enable || active_epoch_r) && !fault_sidx_valid) begin
                fault_sidx_valid <= 1'b1;
                fault_first_sidx <= last_sidx_tx;
            end
            align_lost_cur_cycles <= 32'd0;
            if (!tx_rst && rf_rst_tx && !enable && (!epoch_killed_by_rst || (cfg_epoch != killed_epoch))) begin
                align_lost_sticky     <= 1'b0;
                align_lost_cnt        <= 16'd0;
                fault_first_sidx      <= 32'd0;
                fault_sidx_valid      <= 1'b0;
                align_lost_max_cycles <= 32'd0;
            end
            last_sidx_tx      <= 32'd0;
            for (int c = 0; c < N_CH; c = c + 1) begin
                ch_pps_sub[c] <= 16'd0;
            end
        end else begin
            link_ok_d <= link_ok;
            if (eff_enable && !link_ok) begin
                if (align_lost_cur_cycles != 32'hFFFF_FFFF) begin
                    align_lost_cur_cycles <= align_lost_cur_cycles + 32'd1;
                    if ((align_lost_cur_cycles + 32'd1) > align_lost_max_cycles)
                        align_lost_max_cycles <= align_lost_cur_cycles + 32'd1;
                end
            end else begin
                align_lost_cur_cycles <= 32'd0;
            end
            if (eff_enable && link_ok_d && !link_ok) begin
                align_lost_sticky <= 1'b1;
                if (align_lost_cnt != 16'hFFFF) align_lost_cnt <= align_lost_cnt + 16'd1;
                if (!fault_sidx_valid) begin
                    fault_sidx_valid <= 1'b1;
                    fault_first_sidx <= last_sidx_tx;
                end
            end else if (eff_enable && |drop_sum_tx && !fault_sidx_valid) begin
                fault_sidx_valid <= 1'b1;
                fault_first_sidx <= last_sidx_tx;
            end
            if (ext_pps_en && ext_pps_rise) begin
                pps_sec_r   <= pps_sec_r + 32'd1;
                pps_pending <= 1'b1;
            end
            stat_pps_sec <= pps_sec_r;

            if (!in_pkt && !arb_found_r && eff_enable && link_ok && arb_found) begin
                arb_found_r <= 1'b1;
                arb_ch_r    <= arb_ch;
            end

            if (out_can_step) begin
                if (!in_pkt) begin
                    if (eff_enable && link_ok && arb_found_r) begin
                        last_sidx_tx  <= ch_rd_sidx[arb_ch_r][31:0];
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
