// Core 2 Reusable 100GbE IPv4/UDP Egress Framer (322.266 MHz, 512-bit AXI-Stream)
// - Accepts a byte-aligned 512-bit UDP payload stream + payload_bytes on beat 0.
// - Prepends 42-byte Ethernet II + IPv4 (IHL=5, live 16-bit header checksum) + UDP header
//   (UDP checksum=0) and shifts payload by 42 bytes at 1 word/cycle, zero-bubble.
// - Automatically pads Ethernet frames < 60 bytes (excl. FCS) to 60 bytes.
module af_core100g_udp_tx (
    input  wire         clk,
    input  wire         rst,

    // Quasi-static header config (network byte order)
    input  wire [47:0]  cfg_dst_mac,
    input  wire [47:0]  cfg_src_mac,
    input  wire [31:0]  cfg_src_ip,
    input  wire [31:0]  cfg_dst_ip,
    input  wire [15:0]  cfg_src_port,
    input  wire [15:0]  cfg_dst_port,
    input  wire         cfg_dyn_dst_en = 1'b0,

    // Application UDP payload AXI-Stream input
    input  wire [511:0] s_axis_tdata,
    input  wire [63:0]  s_axis_tkeep,
    input  wire         s_axis_tlast,
    input  wire         s_axis_tvalid,
    input  wire [15:0]  s_payload_bytes,  // valid on beat 0 of each packet
    input  wire [47:0]  s_dst_mac = 48'd0,
    input  wire [31:0]  s_dst_ip = 32'd0,
    input  wire [15:0]  s_dst_port = 16'd0,
    input  wire [16:0]  s_dst_ip_sum17 = 17'd0,
    output wire         s_axis_tready,

    // CMAC TX AXI-Stream output
    output logic [511:0] m_axis_tdata = '0,
    output logic [63:0]  m_axis_tkeep = '0,
    output logic         m_axis_tlast = 1'b0,
    output logic         m_axis_tvalid = 1'b0,
    input  wire          m_axis_tready,

    // Statistics
    output logic [63:0]  stat_tx_frames = '0
);

    function automatic logic [15:0] fold20_to_16(input logic [19:0] x);
        logic [16:0] f1;
        logic [16:0] f2;
        f1 = {1'b0, x[15:0]} + {13'd0, x[19:16]};
        f2 = {1'b0, f1[15:0]} + {16'd0, f1[16]};
        return f2[15:0];
    endfunction

    (* max_fanout = 64 *) logic rst_q = 1'b1;
    logic [15:0] csum_src_q  = 16'd0;
    logic [15:0] csum_base_q = 16'd0;
    always_ff @(posedge clk) begin
        rst_q       <= rst;
        // Pre-include +28 (IPv4+UDP header overhead) and pre-fold to 16-bit 1s-complement
        // so Beat 0 uses a single 3:2 CSA + parallel carry-select fold (4 logic levels @ 322 MHz).
        csum_src_q  <= fold20_to_16(20'h04500 + 20'h04000 + 20'h04011 + 20'd28 +
                                    {4'd0, cfg_src_ip[31:16]} + {4'd0, cfg_src_ip[15:0]});
        csum_base_q <= fold20_to_16(20'h04500 + 20'h04000 + 20'h04011 + 20'd28 +
                                    {4'd0, cfg_src_ip[31:16]} + {4'd0, cfg_src_ip[15:0]} +
                                    {4'd0, cfg_dst_ip[31:16]} + {4'd0, cfg_dst_ip[15:0]});
    end

    // Build 42-byte (336-bit) Ethernet + IPv4 + UDP header in AXI little-endian byte order
    function automatic logic [335:0] build_hdr42(
        input logic [47:0] dmac,
        input logic [47:0] smac,
        input logic [31:0] sip,
        input logic [31:0] dip,
        input logic [15:0] sport,
        input logic [15:0] dport,
        input logic [15:0] pay_len,
        input logic [15:0] csum_a,
        input logic [15:0] csum_b,
        input logic        csum_cin
    );
        logic [15:0] ip_len;
        logic [15:0] udp_len;
        logic [15:0] csa_s;
        logic [15:0] csa_c_raw;
        logic [15:0] csa_c_rot;
        logic [16:0] sum0;
        logic [16:0] sum1;
        logic [15:0] sum2;
        logic [15:0] csum_folded;
        logic [15:0] ip_csum;
        logic [335:0] h;

        ip_len    = pay_len + 16'd28;
        udp_len   = pay_len + 16'd8;
        // 3:2 CSA with end-around carry rotation (2^16 == 1 mod 2^16-1), followed by
        // parallel carry-select fold (+0/+1/+2) to keep IPv4 checksum at 2 CARRY8 levels.
        csa_s     = csum_a ^ csum_b ^ pay_len;
        csa_c_raw = (csum_a & csum_b) | (csum_a & pay_len) | (csum_b & pay_len);
        csa_c_rot = {csa_c_raw[14:0], csa_c_raw[15]};
        sum0      = {1'b0, csa_s} + {1'b0, csa_c_rot};
        sum1      = {1'b0, csa_s} + {1'b0, csa_c_rot} + 17'd1;
        sum2      = csa_s + csa_c_rot + 16'd2;
        if (csum_cin) begin
            if (sum1[16])
                csum_folded = (sum1[15:0] == 16'hFFFF) ? 16'h0001 : sum2;
            else
                csum_folded = sum1[15:0];
        end else begin
            csum_folded = sum0[16] ? sum1[15:0] : sum0[15:0];
        end
        ip_csum   = ~csum_folded;

        h = '0;
        // Ethernet header (bytes 0..13)
        h[0*8  +: 8] = dmac[47:40]; h[1*8  +: 8] = dmac[39:32]; h[2*8  +: 8] = dmac[31:24];
        h[3*8  +: 8] = dmac[23:16]; h[4*8  +: 8] = dmac[15:8];  h[5*8  +: 8] = dmac[7:0];
        h[6*8  +: 8] = smac[47:40]; h[7*8  +: 8] = smac[39:32]; h[8*8  +: 8] = smac[31:24];
        h[9*8  +: 8] = smac[23:16]; h[10*8 +: 8] = smac[15:8];  h[11*8 +: 8] = smac[7:0];
        h[12*8 +: 8] = 8'h08;       h[13*8 +: 8] = 8'h00;

        // IPv4 header (bytes 14..33)
        h[14*8 +: 8] = 8'h45;       h[15*8 +: 8] = 8'h00;
        h[16*8 +: 8] = ip_len[15:8]; h[17*8 +: 8] = ip_len[7:0];
        h[18*8 +: 8] = 8'h00;       h[19*8 +: 8] = 8'h00;
        h[20*8 +: 8] = 8'h40;       h[21*8 +: 8] = 8'h00; // DF=1
        h[22*8 +: 8] = 8'd64;       h[23*8 +: 8] = 8'd17; // TTL=64, UDP=17
        h[24*8 +: 8] = ip_csum[15:8]; h[25*8 +: 8] = ip_csum[7:0];
        h[26*8 +: 8] = sip[31:24];  h[27*8 +: 8] = sip[23:16];
        h[28*8 +: 8] = sip[15:8];   h[29*8 +: 8] = sip[7:0];
        h[30*8 +: 8] = dip[31:24];  h[31*8 +: 8] = dip[23:16];
        h[32*8 +: 8] = dip[15:8];   h[33*8 +: 8] = dip[7:0];

        // UDP header (bytes 34..41)
        h[34*8 +: 8] = sport[15:8]; h[35*8 +: 8] = sport[7:0];
        h[36*8 +: 8] = dport[15:8]; h[37*8 +: 8] = dport[7:0];
        h[38*8 +: 8] = udp_len[15:8]; h[39*8 +: 8] = udp_len[7:0];
        h[40*8 +: 8] = 8'h00;       h[41*8 +: 8] = 8'h00; // UDP checksum 0
        return h;
    endfunction

    localparam logic [1:0] ST_IDLE  = 2'd0;
    localparam logic [1:0] ST_BODY  = 2'd1;
    localparam logic [1:0] ST_FLUSH = 2'd2;

    logic [1:0]   state = ST_IDLE;
    logic [335:0] carry_data = '0;   // 42 bytes from top of previous input beat [511:176]
    logic [41:0]  carry_keep = 42'd0;

    wire out_ready = !m_axis_tvalid || m_axis_tready;
    assign s_axis_tready = !rst_q && (state != ST_FLUSH) && out_ready;

    always_ff @(posedge clk) begin
        if (rst_q) begin
            state          <= ST_IDLE;
            carry_data     <= '0;
            carry_keep     <= 42'd0;
            m_axis_tvalid  <= 1'b0;
            m_axis_tlast   <= 1'b0;
            m_axis_tdata   <= '0;
            m_axis_tkeep   <= '0;
            stat_tx_frames <= 64'd0;
        end else if (out_ready) begin
            m_axis_tvalid <= 1'b0;
            m_axis_tlast  <= 1'b0;

            case (state)
                ST_IDLE: begin
                    if (s_axis_tvalid) begin
                        logic [335:0] hdr42;
                        logic [47:0]  eff_dmac;
                        logic [31:0]  eff_dip;
                        logic [15:0]  eff_dport;
                        logic [15:0]  eff_csum_a;
                        logic [15:0]  eff_csum_b;
                        logic         eff_csum_cin;
                        eff_dmac     = cfg_dyn_dst_en ? s_dst_mac  : cfg_dst_mac;
                        eff_dip      = cfg_dyn_dst_en ? s_dst_ip   : cfg_dst_ip;
                        eff_dport    = cfg_dyn_dst_en ? s_dst_port : cfg_dst_port;
                        eff_csum_a   = cfg_dyn_dst_en ? csum_src_q : csum_base_q;
                        eff_csum_b   = cfg_dyn_dst_en ? s_dst_ip_sum17[15:0] : 16'd0;
                        eff_csum_cin = cfg_dyn_dst_en ? s_dst_ip_sum17[16]   : 1'b0;
                        hdr42 = build_hdr42(eff_dmac, cfg_src_mac, cfg_src_ip, eff_dip,
                                            cfg_src_port, eff_dport, s_payload_bytes,
                                            eff_csum_a, eff_csum_b, eff_csum_cin);
                        // Zero-mask unused bytes of s_axis_tdata[175:0] so short padded frames are clean
                        for (int b = 0; b < 22; b++) begin
                            m_axis_tdata[(42+b)*8 +: 8] <= s_axis_tkeep[b] ? s_axis_tdata[b*8 +: 8] : 8'h00;
                        end
                        m_axis_tdata[335:0] <= hdr42;
                        m_axis_tvalid       <= 1'b1;

                        carry_data <= s_axis_tdata[511:176];
                        carry_keep <= s_axis_tkeep[63:22];

                        if (s_axis_tlast) begin
                            if (!s_axis_tkeep[22]) begin
                                // Fits entirely in Beat 0 (<= 22B payload); pad to 60B minimum Ethernet frame
                                m_axis_tkeep   <= {s_axis_tkeep[21:0], 42'h3FF_FFFF_FFFF} | 64'h0FFF_FFFF_FFFF_FFFF;
                                m_axis_tlast   <= 1'b1;
                                stat_tx_frames <= stat_tx_frames + 64'd1;
                                state          <= ST_IDLE;
                            end else begin
                                m_axis_tkeep <= 64'hFFFF_FFFF_FFFF_FFFF;
                                m_axis_tlast <= 1'b0;
                                state        <= ST_FLUSH;
                            end
                        end else begin
                            m_axis_tkeep <= 64'hFFFF_FFFF_FFFF_FFFF;
                            m_axis_tlast <= 1'b0;
                            state        <= ST_BODY;
                        end
                    end
                end

                ST_BODY: begin
                    if (s_axis_tvalid) begin
                        m_axis_tdata[335:0] <= carry_data;
                        for (int b = 0; b < 22; b++) begin
                            m_axis_tdata[(42+b)*8 +: 8] <= s_axis_tkeep[b] ? s_axis_tdata[b*8 +: 8] : 8'h00;
                        end
                        m_axis_tvalid <= 1'b1;
                        carry_data    <= s_axis_tdata[511:176];
                        carry_keep    <= s_axis_tkeep[63:22];

                        if (s_axis_tlast) begin
                            if (!s_axis_tkeep[22]) begin
                                m_axis_tkeep   <= {s_axis_tkeep[21:0], 42'h3FF_FFFF_FFFF};
                                m_axis_tlast   <= 1'b1;
                                stat_tx_frames <= stat_tx_frames + 64'd1;
                                state          <= ST_IDLE;
                            end else begin
                                m_axis_tkeep <= 64'hFFFF_FFFF_FFFF_FFFF;
                                m_axis_tlast <= 1'b0;
                                state        <= ST_FLUSH;
                            end
                        end else begin
                            m_axis_tkeep <= 64'hFFFF_FFFF_FFFF_FFFF;
                            m_axis_tlast <= 1'b0;
                        end
                    end
                end

                ST_FLUSH: begin
                    m_axis_tdata   <= {176'd0, carry_data};
                    m_axis_tkeep   <= {22'd0, carry_keep};
                    m_axis_tlast   <= 1'b1;
                    m_axis_tvalid  <= 1'b1;
                    stat_tx_frames <= stat_tx_frames + 64'd1;
                    state          <= ST_IDLE;
                end

                default: state <= ST_IDLE;
            endcase
        end
    end
endmodule
