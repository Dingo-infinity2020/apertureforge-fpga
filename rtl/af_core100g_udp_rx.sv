// Core 2 Reusable 100GbE IPv4/UDP Ingress (322.266 MHz, 512-bit AXI-Stream)
// - Non-stallable CMAC RX input (zero-bubble wire-speed processing).
// - 2-stage pipelined header/checksum parser (s1 -> s2) + 42-byte payload stripper (s3)
//   for comfortable 322.266 MHz timing closure on KU5P.
module af_core100g_udp_rx #(
    parameter logic [15:0] DEFAULT_MAX_MTU = 16'd9000
) (
    input  wire         clk,
    input  wire         rst,

    // Configuration (quasi-static in clk domain)
    input  wire         cfg_filter_en,
    input  wire [47:0]  cfg_dst_mac,
    input  wire [31:0]  cfg_dst_ip,
    input  wire [15:0]  cfg_dst_port,
    input  wire [15:0]  cfg_max_mtu,

    // CMAC RX AXI-Stream (non-stallable)
    input  wire [511:0] s_axis_tdata,
    input  wire [63:0]  s_axis_tkeep,
    input  wire         s_axis_tlast,
    input  wire         s_axis_tvalid,
    input  wire         s_axis_tuser,

    // Stripped UDP payload AXI-Stream (to bounded ingress FIFO)
    output logic [511:0] m_axis_tdata = '0,
    output logic [63:0]  m_axis_tkeep = '0,
    output logic         m_axis_tlast = 1'b0,
    output logic         m_axis_tvalid = 1'b0,
    output logic         m_axis_tuser_err = 1'b0,
    output logic [47:0]  m_meta_src_mac = '0,
    output logic [31:0]  m_meta_src_ip = '0,
    output logic [15:0]  m_meta_src_port = '0,
    output logic [15:0]  m_meta_dst_port = '0,
    output logic [15:0]  m_meta_payload_bytes = '0,

    // Statistics counters (clk domain)
    output logic [63:0]  stat_frames_total = '0,
    output logic [63:0]  stat_udp_ok = '0,
    output logic [31:0]  stat_err_tuser = '0,
    output logic [31:0]  stat_err_proto = '0,
    output logic [31:0]  stat_err_ip_csum = '0,
    output logic [31:0]  stat_err_len = '0,
    output logic [31:0]  stat_err_filter = '0
);

    (* max_fanout = 64 *) logic rst_q = 1'b1;
    always_ff @(posedge clk) rst_q <= rst;

    function automatic logic [15:0] be16(input logic [511:0] w, input int b);
        be16 = {w[b*8 +: 8], w[(b+1)*8 +: 8]};
    endfunction

    function automatic logic [31:0] be32(input logic [511:0] w, input int b);
        be32 = {w[b*8 +: 8], w[(b+1)*8 +: 8], w[(b+2)*8 +: 8], w[(b+3)*8 +: 8]};
    endfunction

    function automatic logic [47:0] be48(input logic [511:0] w, input int b);
        be48 = {w[b*8 +: 8], w[(b+1)*8 +: 8], w[(b+2)*8 +: 8],
                w[(b+3)*8 +: 8], w[(b+4)*8 +: 8], w[(b+5)*8 +: 8]};
    endfunction

    function automatic logic [6:0] popcount64(input logic [63:0] k);
        logic [6:0] c;
        c = 7'd0;
        for (int i = 0; i < 64; i++) c = c + {6'd0, k[i]};
        return c;
    endfunction

    function automatic logic [63:0] keep_from_bytes(input logic [6:0] n);
        logic [63:0] m;
        for (int i = 0; i < 64; i++) m[i] = (i < n);
        return m;
    endfunction

    // Stage 1: Register incoming beat + partial IPv4 checksum + popcount
    logic [511:0] s1_tdata = '0;
    logic         s1_tlast = 1'b0;
    logic         s1_tvalid = 1'b0;
    logic         s1_tuser = 1'b0;
    logic         s1_sof = 1'b0;
    logic [6:0]   s1_beat_bytes = '0;
    logic         s1_keep_bad = 1'b0;
    logic [18:0]  s1_csum_lo = '0;
    logic [18:0]  s1_csum_hi = '0;

    logic         in_frame_s0 = 1'b0;
    wire [64:0]   s0_keep_wide = {1'b0, s_axis_tkeep};
    wire          s0_keep_bad  = (s_axis_tkeep == 64'd0) ||
                                 ((s0_keep_wide & (s0_keep_wide + 65'd1)) != 65'd0) ||
                                 (!s_axis_tlast && !(&s_axis_tkeep));

    always_ff @(posedge clk) begin
        if (rst_q) begin
            in_frame_s0   <= 1'b0;
            s1_tvalid     <= 1'b0;
            s1_tlast      <= 1'b0;
            s1_tuser      <= 1'b0;
            s1_sof        <= 1'b0;
            s1_beat_bytes <= 7'd0;
            s1_keep_bad   <= 1'b0;
            s1_csum_lo    <= 19'd0;
            s1_csum_hi    <= 19'd0;
        end else begin
            s1_tvalid <= s_axis_tvalid;
            if (s_axis_tvalid) begin
                s1_tdata      <= s_axis_tdata;
                s1_tlast      <= s_axis_tlast;
                s1_tuser      <= s_axis_tuser;
                s1_sof        <= !in_frame_s0;
                s1_beat_bytes <= popcount64(s_axis_tkeep);
                s1_keep_bad   <= s0_keep_bad;
                in_frame_s0   <= !s_axis_tlast;

                s1_csum_lo <= {3'd0, be16(s_axis_tdata, 14)} +
                              {3'd0, be16(s_axis_tdata, 16)} +
                              {3'd0, be16(s_axis_tdata, 18)} +
                              {3'd0, be16(s_axis_tdata, 20)} +
                              {3'd0, be16(s_axis_tdata, 22)};
                s1_csum_hi <= {3'd0, be16(s_axis_tdata, 24)} +
                              {3'd0, be16(s_axis_tdata, 26)} +
                              {3'd0, be16(s_axis_tdata, 28)} +
                              {3'd0, be16(s_axis_tdata, 30)} +
                              {3'd0, be16(s_axis_tdata, 32)};
            end
        end
    end

    // Stage 2: Finish IPv4 checksum fold + register all header checks into single-bit FFs
    // Note: ip_sum_20 <= 10*0xFFFF = 0x9FFF6, so ip_fold_1 <= 0xFFFF + 0x9 = 0x10008;
    // therefore ip_fold_2 == 0xFFFF iff ip_fold_1 == 17'h0FFFF (eliminates 2nd 16-bit carry chain).
    wire [19:0] ip_sum_20  = {1'b0, s1_csum_lo} + {1'b0, s1_csum_hi};
    wire [16:0] ip_fold_1  = {1'b0, ip_sum_20[15:0]} + {13'd0, ip_sum_20[19:16]};
    wire        ip_csum_ok = (ip_fold_1 == 17'h0FFFF);

    wire [15:0] eth_type    = be16(s1_tdata, 12);
    wire [7:0]  ip_ver_ihl  = s1_tdata[14*8 +: 8];
    wire [15:0] ip_tot_len  = be16(s1_tdata, 16);
    wire [15:0] ip_frag     = be16(s1_tdata, 20);
    wire [7:0]  ip_proto    = s1_tdata[23*8 +: 8];
    wire [31:0] ip_src      = be32(s1_tdata, 26);
    wire [31:0] ip_dst      = be32(s1_tdata, 30);
    wire [47:0] eth_dst     = be48(s1_tdata, 0);
    wire [47:0] eth_src     = be48(s1_tdata, 6);
    wire [15:0] udp_src     = be16(s1_tdata, 34);
    wire [15:0] udp_dst     = be16(s1_tdata, 36);
    wire [15:0] udp_len     = be16(s1_tdata, 38);

    wire [15:0] eff_max_mtu = (cfg_max_mtu == 16'd0) ? DEFAULT_MAX_MTU : cfg_max_mtu;
    wire        proto_err_w  = (s1_beat_bytes < 7'd42) ||
                               (eth_type != 16'h0800) ||
                               (ip_ver_ihl != 8'h45) ||
                               ((ip_frag & 16'h3FFF) != 16'h0000) ||
                               (ip_proto != 8'd17);
    wire        csum_err_w   = !proto_err_w && !ip_csum_ok;
    wire        len_err_w    = !proto_err_w && (
                               (ip_tot_len < 16'd28) ||
                               (udp_len < 16'd8) ||
                               ({1'b0, ip_tot_len} != ({1'b0, udp_len} + 17'd20)) ||
                               (ip_tot_len > eff_max_mtu));
    wire        filter_err_w = !proto_err_w && cfg_filter_en && (
                               (eth_dst != cfg_dst_mac) ||
                               (ip_dst != cfg_dst_ip) ||
                               (udp_dst != cfg_dst_port));
    wire [15:0] udp_pay_w    = (udp_len >= 16'd8) ? (udp_len - 16'd8) : 16'd0;
    wire [15:0] exp_frm_w    = ip_tot_len + 16'd14;
    wire        sof_tuser_w  = s1_tuser || s1_keep_bad;
    wire        sof_len_w    = len_err_w || (s1_tlast && ({9'd0, s1_beat_bytes} < exp_frm_w));
    wire        sof_ok_w     = !sof_tuser_w && !proto_err_w && !csum_err_w && !sof_len_w && !filter_err_w;

    logic [511:0] s2_tdata = '0;
    logic         s2_tlast = 1'b0;
    logic         s2_tvalid = 1'b0;
    logic         s2_tuser = 1'b0;
    logic         s2_sof = 1'b0;
    logic [6:0]   s2_beat_bytes = '0;
    logic         s2_keep_bad = 1'b0;
    logic         s2_proto_err = 1'b0;
    logic         s2_csum_err = 1'b0;
    logic         s2_len_err = 1'b0;
    logic         s2_filter_err = 1'b0;
    logic         s2_sof_tuser_err = 1'b0;
    logic         s2_sof_len_err = 1'b0;
    logic         s2_sof_ok = 1'b0;
    logic [47:0]  s2_eth_src = '0;
    logic [31:0]  s2_ip_src = '0;
    logic [15:0]  s2_udp_src = '0;
    logic [15:0]  s2_udp_dst = '0;
    logic [15:0]  s2_udp_pay_len = '0;
    logic [15:0]  s2_exp_frm_bytes = '0;
    logic [63:0]  s2_beat0_keep = '0;

    always_ff @(posedge clk) begin
        if (rst_q) begin
            s2_tvalid <= 1'b0;
            s2_tlast  <= 1'b0;
            s2_sof    <= 1'b0;
            s2_sof_ok <= 1'b0;
        end else begin
            s2_tvalid <= s1_tvalid;
            if (s1_tvalid) begin
                s2_tdata         <= s1_tdata;
                s2_tlast         <= s1_tlast;
                s2_tuser         <= s1_tuser;
                s2_sof           <= s1_sof;
                s2_beat_bytes    <= s1_beat_bytes;
                s2_keep_bad      <= s1_keep_bad;
                s2_proto_err     <= proto_err_w;
                s2_csum_err      <= csum_err_w;
                s2_len_err       <= len_err_w;
                s2_filter_err    <= filter_err_w;
                s2_sof_tuser_err <= sof_tuser_w;
                s2_sof_len_err   <= sof_len_w;
                s2_sof_ok        <= sof_ok_w;
                s2_eth_src       <= eth_src;
                s2_ip_src        <= ip_src;
                s2_udp_src       <= udp_src;
                s2_udp_dst       <= udp_dst;
                s2_udp_pay_len   <= udp_pay_w;
                s2_exp_frm_bytes <= exp_frm_w;
                s2_beat0_keep    <= keep_from_bytes((udp_pay_w > 16'd22) ? 7'd22 : udp_pay_w[6:0]);
            end
        end
    end

    // Stage 3: 42-byte payload alignment + flush (all header checks are single-bit FFs now!)
    logic         active_ok = 1'b0;
    logic         err_tuser_q = 1'b0;
    logic         err_proto_q = 1'b0;
    logic         err_csum_q = 1'b0;
    logic         err_len_q = 1'b0;
    logic         err_filter_q = 1'b0;
    logic [15:0]  rx_bytes_acc = 16'd0;
    logic [15:0]  exp_frame_bytes_q = 16'd0;
    logic [15:0]  rem_payload_q = 16'd0;
    logic [175:0] carry_data = '0;
    logic [47:0]  meta_src_mac_q = '0;
    logic [31:0]  meta_src_ip_q = '0;
    logic [15:0]  meta_src_port_q = '0;
    logic [15:0]  meta_dst_port_q = '0;
    logic [15:0]  meta_pay_bytes_q = '0;

    logic         flush_valid = 1'b0;
    logic [175:0] flush_data = '0;
    logic [4:0]   flush_bytes = 5'd0;
    logic         flush_err = 1'b0;
    logic [47:0]  flush_src_mac = '0;
    logic [31:0]  flush_src_ip = '0;
    logic [15:0]  flush_src_port = '0;
    logic [15:0]  flush_dst_port = '0;
    logic [15:0]  flush_pay_bytes = '0;

    logic         defer_valid = 1'b0;
    logic [511:0] defer_data = '0;
    logic [63:0]  defer_keep = '0;
    logic         defer_err = 1'b0;
    logic [47:0]  defer_src_mac = '0;
    logic [31:0]  defer_src_ip = '0;
    logic [15:0]  defer_src_port = '0;
    logic [15:0]  defer_dst_port = '0;
    logic [15:0]  defer_pay_bytes = '0;

    always_ff @(posedge clk) begin
        if (rst_q) begin
            m_axis_tvalid        <= 1'b0;
            m_axis_tlast         <= 1'b0;
            m_axis_tuser_err     <= 1'b0;
            active_ok            <= 1'b0;
            err_tuser_q          <= 1'b0;
            err_proto_q          <= 1'b0;
            err_csum_q           <= 1'b0;
            err_len_q            <= 1'b0;
            err_filter_q         <= 1'b0;
            rx_bytes_acc         <= 16'd0;
            exp_frame_bytes_q    <= 16'd0;
            rem_payload_q        <= 16'd0;
            flush_valid          <= 1'b0;
            defer_valid          <= 1'b0;
            stat_frames_total    <= 64'd0;
            stat_udp_ok          <= 64'd0;
            stat_err_tuser       <= 32'd0;
            stat_err_proto       <= 32'd0;
            stat_err_ip_csum     <= 32'd0;
            stat_err_len         <= 32'd0;
            stat_err_filter      <= 32'd0;
        end else begin
            m_axis_tvalid <= 1'b0;
            m_axis_tlast  <= 1'b0;

            if (flush_valid) begin
                m_axis_tvalid        <= 1'b1;
                m_axis_tdata         <= {336'd0, flush_data};
                m_axis_tkeep         <= keep_from_bytes({2'd0, flush_bytes});
                m_axis_tlast         <= 1'b1;
                m_axis_tuser_err     <= flush_err;
                m_meta_src_mac       <= flush_src_mac;
                m_meta_src_ip        <= flush_src_ip;
                m_meta_src_port      <= flush_src_port;
                m_meta_dst_port      <= flush_dst_port;
                m_meta_payload_bytes <= flush_pay_bytes;
                flush_valid          <= 1'b0;
            end else if (defer_valid) begin
                m_axis_tvalid        <= 1'b1;
                m_axis_tdata         <= defer_data;
                m_axis_tkeep         <= defer_keep;
                m_axis_tlast         <= 1'b1;
                m_axis_tuser_err     <= defer_err;
                m_meta_src_mac       <= defer_src_mac;
                m_meta_src_ip        <= defer_src_ip;
                m_meta_src_port      <= defer_src_port;
                m_meta_dst_port      <= defer_dst_port;
                m_meta_payload_bytes <= defer_pay_bytes;
                defer_valid          <= 1'b0;
            end

            if (s2_tvalid) begin
                if (s2_sof) begin
                    meta_src_mac_q    <= s2_eth_src;
                    meta_src_ip_q     <= s2_ip_src;
                    meta_src_port_q   <= s2_udp_src;
                    meta_dst_port_q   <= s2_udp_dst;
                    meta_pay_bytes_q  <= s2_udp_pay_len;
                    exp_frame_bytes_q <= s2_exp_frm_bytes;
                    rx_bytes_acc      <= {9'd0, s2_beat_bytes};

                    if (s2_tlast) begin
                        stat_frames_total <= stat_frames_total + 64'd1;
                        if (s2_sof_tuser_err) stat_err_tuser   <= stat_err_tuser + 32'd1;
                        if (s2_proto_err)     stat_err_proto   <= stat_err_proto + 32'd1;
                        if (s2_csum_err)      stat_err_ip_csum <= stat_err_ip_csum + 32'd1;
                        if (s2_sof_len_err)   stat_err_len     <= stat_err_len + 32'd1;
                        if (s2_filter_err)    stat_err_filter  <= stat_err_filter + 32'd1;
                        if (s2_sof_ok)        stat_udp_ok      <= stat_udp_ok + 64'd1;

                        active_ok <= 1'b0;
                        if (s2_sof_ok && s2_udp_pay_len > 16'd0) begin
                            if (flush_valid) begin
                                defer_valid     <= 1'b1;
                                defer_data      <= {336'd0, s2_tdata[511:336]};
                                defer_keep      <= s2_beat0_keep;
                                defer_err       <= 1'b0;
                                defer_src_mac   <= s2_eth_src;
                                defer_src_ip    <= s2_ip_src;
                                defer_src_port  <= s2_udp_src;
                                defer_dst_port  <= s2_udp_dst;
                                defer_pay_bytes <= s2_udp_pay_len;
                            end else begin
                                m_axis_tvalid        <= 1'b1;
                                m_axis_tdata         <= {336'd0, s2_tdata[511:336]};
                                m_axis_tkeep         <= s2_beat0_keep;
                                m_axis_tlast         <= 1'b1;
                                m_axis_tuser_err     <= 1'b0;
                                m_meta_src_mac       <= s2_eth_src;
                                m_meta_src_ip        <= s2_ip_src;
                                m_meta_src_port      <= s2_udp_src;
                                m_meta_dst_port      <= s2_udp_dst;
                                m_meta_payload_bytes <= s2_udp_pay_len;
                            end
                        end
                    end else begin
                        active_ok     <= s2_sof_ok && (s2_udp_pay_len > 16'd0);
                        err_tuser_q   <= s2_sof_tuser_err;
                        err_proto_q   <= s2_proto_err;
                        err_csum_q    <= s2_csum_err;
                        err_len_q     <= s2_len_err;
                        err_filter_q  <= s2_filter_err;
                        carry_data    <= s2_tdata[511:336];
                        rem_payload_q <= s2_udp_pay_len;
                    end
                end else begin
                    logic [15:0] next_rx_bytes;
                    logic        cur_tuser_err;
                    logic        cur_len_err;
                    logic        frame_err_now;
                    logic [15:0] emit_now;
                    logic [15:0] rem_after;
                    logic [511:0] shifted_word;

                    next_rx_bytes = rx_bytes_acc + {9'd0, s2_beat_bytes};
                    rx_bytes_acc  <= next_rx_bytes;
                    cur_tuser_err = err_tuser_q || s2_tuser || s2_keep_bad;
                    cur_len_err   = err_len_q || (s2_tlast && (next_rx_bytes < exp_frame_bytes_q));
                    frame_err_now = cur_tuser_err || err_proto_q || err_csum_q || cur_len_err || err_filter_q;

                    err_tuser_q <= cur_tuser_err;
                    err_len_q   <= cur_len_err;

                    shifted_word = {s2_tdata[335:0], carry_data};
                    carry_data   <= s2_tdata[511:336];

                    if (active_ok && (rem_payload_q > 16'd0)) begin
                        emit_now  = (rem_payload_q >= 16'd64) ? 16'd64 : rem_payload_q;
                        rem_after = rem_payload_q - emit_now;
                        rem_payload_q <= rem_after;

                        if (s2_tlast) begin
                            if (rem_after > 16'd0 && !frame_err_now) begin
                                m_axis_tvalid        <= 1'b1;
                                m_axis_tdata         <= shifted_word;
                                m_axis_tkeep         <= 64'hFFFF_FFFF_FFFF_FFFF;
                                m_axis_tlast         <= 1'b0;
                                m_axis_tuser_err     <= 1'b0;
                                m_meta_src_mac       <= meta_src_mac_q;
                                m_meta_src_ip        <= meta_src_ip_q;
                                m_meta_src_port      <= meta_src_port_q;
                                m_meta_dst_port      <= meta_dst_port_q;
                                m_meta_payload_bytes <= meta_pay_bytes_q;

                                flush_valid     <= 1'b1;
                                flush_data      <= s2_tdata[511:336];
                                flush_bytes     <= rem_after[4:0];
                                flush_err       <= 1'b0;
                                flush_src_mac   <= meta_src_mac_q;
                                flush_src_ip    <= meta_src_ip_q;
                                flush_src_port  <= meta_src_port_q;
                                flush_dst_port  <= meta_dst_port_q;
                                flush_pay_bytes <= meta_pay_bytes_q;
                            end else begin
                                m_axis_tvalid        <= 1'b1;
                                m_axis_tdata         <= shifted_word;
                                m_axis_tkeep         <= keep_from_bytes(emit_now[6:0]);
                                m_axis_tlast         <= 1'b1;
                                m_axis_tuser_err     <= frame_err_now;
                                m_meta_src_mac       <= meta_src_mac_q;
                                m_meta_src_ip        <= meta_src_ip_q;
                                m_meta_src_port      <= meta_src_port_q;
                                m_meta_dst_port      <= meta_dst_port_q;
                                m_meta_payload_bytes <= meta_pay_bytes_q;
                            end
                        end else begin
                            if (rem_after == 16'd0) begin
                                m_axis_tvalid        <= 1'b1;
                                m_axis_tdata         <= shifted_word;
                                m_axis_tkeep         <= keep_from_bytes(emit_now[6:0]);
                                m_axis_tlast         <= 1'b1;
                                m_axis_tuser_err     <= frame_err_now;
                                m_meta_src_mac       <= meta_src_mac_q;
                                m_meta_src_ip        <= meta_src_ip_q;
                                m_meta_src_port      <= meta_src_port_q;
                                m_meta_dst_port      <= meta_dst_port_q;
                                m_meta_payload_bytes <= meta_pay_bytes_q;
                                active_ok            <= 1'b0;
                            end else begin
                                m_axis_tvalid        <= 1'b1;
                                m_axis_tdata         <= shifted_word;
                                m_axis_tkeep         <= 64'hFFFF_FFFF_FFFF_FFFF;
                                m_axis_tlast         <= 1'b0;
                                m_axis_tuser_err     <= 1'b0;
                                m_meta_src_mac       <= meta_src_mac_q;
                                m_meta_src_ip        <= meta_src_ip_q;
                                m_meta_src_port      <= meta_src_port_q;
                                m_meta_dst_port      <= meta_dst_port_q;
                                m_meta_payload_bytes <= meta_pay_bytes_q;
                            end
                        end
                    end

                    if (s2_tlast) begin
                        stat_frames_total <= stat_frames_total + 64'd1;
                        if (cur_tuser_err) stat_err_tuser   <= stat_err_tuser + 32'd1;
                        if (err_proto_q)   stat_err_proto   <= stat_err_proto + 32'd1;
                        if (err_csum_q)    stat_err_ip_csum <= stat_err_ip_csum + 32'd1;
                        if (cur_len_err)   stat_err_len     <= stat_err_len + 32'd1;
                        if (err_filter_q)  stat_err_filter  <= stat_err_filter + 32'd1;
                        if (!frame_err_now) stat_udp_ok     <= stat_udp_ok + 64'd1;
                        active_ok <= 1'b0;
                    end
                end
            end
        end
    end
endmodule
