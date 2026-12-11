// Core 2 Deterministic UDP Application Payload Generator & Checker (322.266 MHz, 512-bit)
// - Generates configurable UDP payload sizes (default 8972 B for IP MTU 9000) with
//   16-byte app header: {seq[63:0], stream_id[15:0], payload_bytes[15:0], magic[31:0]=0xAF020001}
//   and deterministic per-word XOR pattern across all remaining payload bytes.
// - Pipelined comparators and registered limit flags for 322.266 MHz timing closure on KU5P.
package af_core100g_udp_pattern;
    localparam logic [31:0] APP_MAGIC = 32'hAF02_0001;

    function automatic logic [511:0] udp_payload_word(
        input logic [63:0] seq,
        input logic [15:0] payload_bytes,
        input logic [15:0] stream_id,
        input logic [8:0]  word_idx
    );
        logic [511:0] w;
        for (int lane = 0; lane < 16; lane++) begin
            w[32*lane +: 32] = seq[31:0] ^ seq[63:32] ^
                               (32'h9e3779b9 * (lane + 1)) ^
                               {16'h5a3c, 7'd0, word_idx};
        end
        if (word_idx == 9'd0) begin
            w[63:0]    = seq;
            w[79:64]   = stream_id;
            w[95:80]   = payload_bytes;
            w[127:96]  = APP_MAGIC;
        end
        return w;
    endfunction
endpackage

module af_core100g_udp_gen (
    input  wire         clk,
    input  wire         rst,
    input  wire         enable,
    input  wire [15:0]  cfg_payload_bytes,
    input  wire [15:0]  cfg_stream_id,
    input  wire [63:0]  cfg_max_frames,
    input  wire [47:0]  cfg_max_cycles,

    output wire [511:0] m_axis_tdata,
    output wire [63:0]  m_axis_tkeep,
    output wire         m_axis_tlast,
    output wire         m_axis_tvalid,
    output wire [15:0]  m_payload_bytes,
    input  wire         m_axis_tready,

    output logic [63:0] stat_tx_packets = '0,
    output logic [63:0] stat_tx_payload_bytes = '0,
    output logic [47:0] stat_active_cycles = '0,
    output logic        stat_done = 1'b0
);
    import af_core100g_udp_pattern::*;

    function automatic logic [63:0] keep_from_bytes(input logic [6:0] n);
        logic [63:0] m;
        for (int i = 0; i < 64; i++) m[i] = (i < n);
        return m;
    endfunction

    (* max_fanout = 64 *) logic rst_q = 1'b1;
    logic [15:0] eff_pay_q = 16'd8972;
    logic [8:0]  eff_last_word_q = 9'd140;
    logic [63:0] eff_last_keep_q = 64'h0000_0000_0000_0FFF;
    logic        time_limit_hit_q = 1'b0;
    logic        frame_limit_hit_q = 1'b0;

    wire [15:0] eff_pay_w = (cfg_payload_bytes < 16'd16) ? 16'd8972 : cfg_payload_bytes;
    wire [15:0] eff_words_w = (eff_pay_w + 16'd63) >> 6;
    wire [6:0]  eff_rem_w   = (eff_pay_w[5:0] == 6'd0) ? 7'd64 : {1'b0, eff_pay_w[5:0]};

    logic        running = 1'b0;
    logic [8:0]  word_idx = 9'd0;
    logic [15:0] cur_pay_bytes = 16'd8972;
    logic [8:0]  cur_last_word = 9'd140;
    logic [63:0] cur_last_keep = 64'h0000_0000_0000_0FFF;

    wire can_start_next = enable && !time_limit_hit_q && !frame_limit_hit_q;

    assign m_axis_tvalid   = running;
    assign m_axis_tdata    = udp_payload_word(stat_tx_packets, cur_pay_bytes, cfg_stream_id, word_idx);
    assign m_axis_tlast    = (word_idx == cur_last_word);
    assign m_axis_tkeep    = m_axis_tlast ? cur_last_keep : 64'hFFFF_FFFF_FFFF_FFFF;
    assign m_payload_bytes = cur_pay_bytes;

    always_ff @(posedge clk) begin
        rst_q           <= rst;
        eff_pay_q       <= eff_pay_w;
        eff_last_word_q <= eff_words_w[8:0] - 9'd1;
        eff_last_keep_q <= keep_from_bytes(eff_rem_w);

        if (rst_q) begin
            running               <= 1'b0;
            word_idx              <= 9'd0;
            cur_pay_bytes         <= 16'd8972;
            cur_last_word         <= 9'd140;
            cur_last_keep         <= 64'h0000_0000_0000_0FFF;
            stat_tx_packets       <= 64'd0;
            stat_tx_payload_bytes <= 64'd0;
            stat_active_cycles    <= 48'd0;
            stat_done             <= 1'b0;
            time_limit_hit_q      <= 1'b0;
            frame_limit_hit_q     <= 1'b0;
        end else begin
            time_limit_hit_q  <= (cfg_max_cycles != 48'd0) && (stat_active_cycles >= cfg_max_cycles);
            frame_limit_hit_q <= (cfg_max_frames != 64'd0) && (stat_tx_packets >= cfg_max_frames);

            if (enable && !stat_done) begin
                if (running || can_start_next) begin
                    stat_active_cycles <= stat_active_cycles + 48'd1;
                end
            end

            if (!running) begin
                if (can_start_next) begin
                    running       <= 1'b1;
                    word_idx      <= 9'd0;
                    cur_pay_bytes <= eff_pay_q;
                    cur_last_word <= eff_last_word_q;
                    cur_last_keep <= eff_last_keep_q;
                    stat_done     <= 1'b0;
                end else if (enable && (time_limit_hit_q || frame_limit_hit_q)) begin
                    stat_done <= 1'b1;
                end
            end else if (m_axis_tready) begin
                if (m_axis_tlast) begin
                    logic next_frame_hit;
                    next_frame_hit = (cfg_max_frames != 64'd0) && ((stat_tx_packets + 64'd1) >= cfg_max_frames);
                    stat_tx_packets       <= stat_tx_packets + 64'd1;
                    stat_tx_payload_bytes <= stat_tx_payload_bytes + {48'd0, cur_pay_bytes};
                    word_idx              <= 9'd0;
                    frame_limit_hit_q     <= next_frame_hit;
                    if (enable && !time_limit_hit_q && !next_frame_hit) begin
                        running       <= 1'b1;
                        cur_pay_bytes <= eff_pay_q;
                        cur_last_word <= eff_last_word_q;
                        cur_last_keep <= eff_last_keep_q;
                    end else begin
                        running   <= 1'b0;
                        stat_done <= enable;
                    end
                end else begin
                    word_idx <= word_idx + 9'd1;
                end
            end
        end
    end
endmodule

module af_core100g_udp_chk (
    input  wire         clk,
    input  wire         rst,
    input  wire [15:0]  cfg_stream_id,

    input  wire [511:0] s_axis_tdata,
    input  wire [63:0]  s_axis_tkeep,
    input  wire         s_axis_tlast,
    input  wire         s_axis_tvalid,
    input  wire [15:0]  s_meta_payload_bytes,
    output wire         s_axis_tready,

    input  wire [3:0]   cfg_bp_div,

    output logic [63:0] stat_rx_packets = '0,
    output logic [63:0] stat_rx_payload_bytes = '0,
    output logic [31:0] stat_payload_err = '0,
    output logic [31:0] stat_seq_err = '0,
    output logic [63:0] stat_last_seq = '0
);
    import af_core100g_udp_pattern::*;

    function automatic logic [63:0] keep_from_bytes(input logic [6:0] n);
        logic [63:0] m;
        for (int i = 0; i < 64; i++) m[i] = (i < n);
        return m;
    endfunction

    (* max_fanout = 64 *) logic rst_q = 1'b1;
    always_ff @(posedge clk) rst_q <= rst;

    logic [3:0] bp_cnt = 4'd0;
    assign s_axis_tready = !rst_q && ((cfg_bp_div == 4'd0) || (bp_cnt == 4'd0));

    // Stage 1: Capture incoming beat & compute expected word (no 64-bit seq compare here)
    logic         s1_valid = 1'b0;
    logic         s1_last  = 1'b0;
    logic         s1_sof   = 1'b0;
    logic [511:0] s1_tdata = '0;
    logic [63:0]  s1_tkeep = '0;
    logic [511:0] s1_exp_data = '0;
    logic [63:0]  s1_exp_keep = '0;
    logic         s1_exp_last = 1'b0;
    logic         s1_meta_mismatch = 1'b0;
    logic [15:0]  s1_pay_bytes = '0;
    logic [63:0]  s1_seq = '0;

    logic [8:0]   word_idx = 9'd0;
    logic [63:0]  cur_seq = 64'd0;
    logic [15:0]  cur_pay_bytes = 16'd0;
    logic [8:0]   cur_last_word = 9'd0;
    logic [63:0]  cur_last_keep = '0;

    wire fire = s_axis_tvalid && s_axis_tready;

    wire [63:0] beat0_seq       = s_axis_tdata[63:0];
    wire [15:0] beat0_stream_id = s_axis_tdata[79:64];
    wire [15:0] beat0_pay_bytes = s_axis_tdata[95:80];
    wire [31:0] beat0_magic     = s_axis_tdata[127:96];
    wire [15:0] beat0_words     = (beat0_pay_bytes + 16'd63) >> 6;
    wire [6:0]  beat0_rem       = (beat0_pay_bytes[5:0] == 6'd0) ? 7'd64 : {1'b0, beat0_pay_bytes[5:0]};

    wire [63:0] use_seq       = (word_idx == 9'd0) ? beat0_seq       : cur_seq;
    wire [15:0] use_pay_bytes = (word_idx == 9'd0) ? beat0_pay_bytes : cur_pay_bytes;
    wire [8:0]  use_last_word = (word_idx == 9'd0) ? (beat0_words[8:0] - 9'd1) : cur_last_word;
    wire [63:0] use_last_keep = (word_idx == 9'd0) ? keep_from_bytes(beat0_rem) : cur_last_keep;

    // Stage 2: Byte-level comparison + local registered 64-bit seq check
    logic [63:0] bad_byte;
    always_comb begin
        for (int b = 0; b < 64; b++) begin
            bad_byte[b] = s1_exp_keep[b] && (s1_tdata[8*b +: 8] != s1_exp_data[8*b +: 8]);
        end
    end
    wire s1_word_bad = (|bad_byte) || (s1_tkeep != s1_exp_keep) || (s1_last != s1_exp_last) || s1_meta_mismatch;

    logic [63:0] expected_seq = 64'd0;
    logic        frame_bad_q = 1'b0;
    logic        frame_seq_bad_q = 1'b0;

    always_ff @(posedge clk) begin
        if (rst_q) begin
            bp_cnt                <= 4'd0;
            word_idx              <= 9'd0;
            expected_seq          <= 64'd0;
            cur_seq               <= 64'd0;
            cur_pay_bytes         <= 16'd0;
            cur_last_word         <= 9'd0;
            cur_last_keep         <= '0;
            s1_valid              <= 1'b0;
            s1_sof                <= 1'b0;
            frame_bad_q           <= 1'b0;
            frame_seq_bad_q       <= 1'b0;
            stat_rx_packets       <= 64'd0;
            stat_rx_payload_bytes <= 64'd0;
            stat_payload_err      <= 32'd0;
            stat_seq_err          <= 32'd0;
            stat_last_seq         <= 64'd0;
        end else begin
            if (cfg_bp_div == 4'd0 || bp_cnt >= cfg_bp_div)
                bp_cnt <= 4'd0;
            else
                bp_cnt <= bp_cnt + 4'd1;

            s1_valid <= fire;
            if (fire) begin
                s1_tdata         <= s_axis_tdata;
                s1_tkeep         <= s_axis_tkeep;
                s1_last          <= s_axis_tlast;
                s1_sof           <= (word_idx == 9'd0);
                s1_exp_data      <= udp_payload_word(use_seq, use_pay_bytes, cfg_stream_id, word_idx);
                s1_exp_last      <= (word_idx == use_last_word);
                s1_exp_keep      <= (word_idx == use_last_word) ? use_last_keep : 64'hFFFF_FFFF_FFFF_FFFF;
                s1_pay_bytes     <= use_pay_bytes;
                s1_seq           <= use_seq;
                s1_meta_mismatch <= (word_idx == 9'd0) &&
                                    ((beat0_magic != APP_MAGIC) ||
                                     (beat0_stream_id != cfg_stream_id) ||
                                     (beat0_pay_bytes != s_meta_payload_bytes) ||
                                     (beat0_pay_bytes < 16'd16));

                if (word_idx == 9'd0) begin
                    cur_seq       <= beat0_seq;
                    cur_pay_bytes <= beat0_pay_bytes;
                    cur_last_word <= beat0_words[8:0] - 9'd1;
                    cur_last_keep <= keep_from_bytes(beat0_rem);
                end

                if (s_axis_tlast)
                    word_idx <= 9'd0;
                else
                    word_idx <= word_idx + 9'd1;
            end

            if (s1_valid) begin
                logic seq_bad_now;
                seq_bad_now = s1_sof && (s1_seq != expected_seq);
                if (s1_sof) begin
                    expected_seq <= s1_seq + 64'd1;
                end

                if (s1_last) begin
                    stat_rx_packets       <= stat_rx_packets + 64'd1;
                    stat_rx_payload_bytes <= stat_rx_payload_bytes + {48'd0, s1_pay_bytes};
                    stat_last_seq         <= s1_seq;
                    if (frame_bad_q || s1_word_bad)
                        stat_payload_err <= stat_payload_err + 32'd1;
                    if (frame_seq_bad_q || seq_bad_now)
                        stat_seq_err <= stat_seq_err + 32'd1;
                    frame_bad_q     <= 1'b0;
                    frame_seq_bad_q <= 1'b0;
                end else begin
                    frame_bad_q     <= frame_bad_q || s1_word_bad;
                    frame_seq_bad_q <= frame_seq_bad_q || seq_bad_now;
                end
            end
        end
    end
endmodule
