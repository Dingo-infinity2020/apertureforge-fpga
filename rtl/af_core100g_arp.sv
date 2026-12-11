// Stage B2 Minimal Ethernet II ARP Responder (322.266 MHz, 512-bit AXI-Stream)
// - Passively snoops CMAC RX beat 0 for valid IPv4-over-Ethernet ARP Requests targeting cfg_local_ip.
// - Emits a standards-compliant 60-byte ARP Reply (1 beat, tlast=1, zero-padded bytes 42..59).
// - Fully registered pipeline (s1 -> reply) for effortless 322.266 MHz timing closure.
module af_core100g_arp (
    input  wire         clk,
    input  wire         rst,
    input  wire         cfg_arp_en,
    input  wire [47:0]  cfg_local_mac,
    input  wire [31:0]  cfg_local_ip,

    // Non-stallable snoop of CMAC RX
    input  wire [511:0] s_axis_tdata,
    input  wire [63:0]  s_axis_tkeep,
    input  wire         s_axis_tlast,
    input  wire         s_axis_tvalid,
    input  wire         s_axis_tuser,

    // Stallable 1-beat ARP Reply TX AXI-Stream
    output logic [511:0] m_axis_tdata = '0,
    output logic [63:0]  m_axis_tkeep = '0,
    output logic         m_axis_tlast = 1'b0,
    output logic         m_axis_tvalid = 1'b0,
    input  wire          m_axis_tready,

    // Diagnostics
    output logic [31:0]  stat_arp_rx_req = '0,
    output logic [31:0]  stat_arp_tx_rep = '0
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

    // Stage 1: Detect SOF ARP request on CMAC RX
    logic        in_frame = 1'b0;
    logic        req_valid_s1 = 1'b0;
    logic [47:0] req_sha_s1 = '0;
    logic [31:0] req_spa_s1 = '0;

    wire [47:0] rx_dmac  = be48(s_axis_tdata, 0);
    wire [15:0] rx_etype = be16(s_axis_tdata, 12);
    wire [15:0] rx_htype = be16(s_axis_tdata, 14);
    wire [15:0] rx_ptype = be16(s_axis_tdata, 16);
    wire [7:0]  rx_hlen  = s_axis_tdata[18*8 +: 8];
    wire [7:0]  rx_plen  = s_axis_tdata[19*8 +: 8];
    wire [15:0] rx_oper  = be16(s_axis_tdata, 20);
    wire [47:0] rx_sha   = be48(s_axis_tdata, 22);
    wire [31:0] rx_spa   = be32(s_axis_tdata, 28);
    wire [31:0] rx_tpa   = be32(s_axis_tdata, 38);

    wire is_arp_req = cfg_arp_en &&
                      s_axis_tvalid && !in_frame && s_axis_tlast && !s_axis_tuser &&
                      s_axis_tkeep[41] &&
                      ((rx_dmac == 48'hFFFF_FFFF_FFFF) || (rx_dmac == cfg_local_mac)) &&
                      (rx_etype == 16'h0806) &&
                      (rx_htype == 16'h0001) &&
                      (rx_ptype == 16'h0800) &&
                      (rx_hlen  == 8'd6) &&
                      (rx_plen  == 8'd4) &&
                      (rx_oper  == 16'h0001) &&
                      (rx_tpa   == cfg_local_ip);

    function automatic logic [511:0] build_arp_reply(
        input logic [47:0] local_mac,
        input logic [31:0] local_ip,
        input logic [47:0] target_mac,
        input logic [31:0] target_ip
    );
        logic [511:0] f;
        f = 512'd0;
        // Ethernet header (bytes 0..13)
        f[0*8  +: 8] = target_mac[47:40]; f[1*8  +: 8] = target_mac[39:32];
        f[2*8  +: 8] = target_mac[31:24]; f[3*8  +: 8] = target_mac[23:16];
        f[4*8  +: 8] = target_mac[15:8];  f[5*8  +: 8] = target_mac[7:0];
        f[6*8  +: 8] = local_mac[47:40];  f[7*8  +: 8] = local_mac[39:32];
        f[8*8  +: 8] = local_mac[31:24];  f[9*8  +: 8] = local_mac[23:16];
        f[10*8 +: 8] = local_mac[15:8];   f[11*8 +: 8] = local_mac[7:0];
        f[12*8 +: 8] = 8'h08;             f[13*8 +: 8] = 8'h06; // ARP
        // ARP payload (bytes 14..41)
        f[14*8 +: 8] = 8'h00; f[15*8 +: 8] = 8'h01; // HTYPE Ethernet
        f[16*8 +: 8] = 8'h08; f[17*8 +: 8] = 8'h00; // PTYPE IPv4
        f[18*8 +: 8] = 8'd6;  f[19*8 +: 8] = 8'd4;  // HLEN=6, PLEN=4
        f[20*8 +: 8] = 8'h00; f[21*8 +: 8] = 8'h02; // OPER Reply (2)
        // SHA (local_mac) + SPA (local_ip)
        f[22*8 +: 8] = local_mac[47:40];  f[23*8 +: 8] = local_mac[39:32];
        f[24*8 +: 8] = local_mac[31:24];  f[25*8 +: 8] = local_mac[23:16];
        f[26*8 +: 8] = local_mac[15:8];   f[27*8 +: 8] = local_mac[7:0];
        f[28*8 +: 8] = local_ip[31:24];   f[29*8 +: 8] = local_ip[23:16];
        f[30*8 +: 8] = local_ip[15:8];    f[31*8 +: 8] = local_ip[7:0];
        // THA (target_mac) + TPA (target_ip)
        f[32*8 +: 8] = target_mac[47:40]; f[33*8 +: 8] = target_mac[39:32];
        f[34*8 +: 8] = target_mac[31:24]; f[35*8 +: 8] = target_mac[23:16];
        f[36*8 +: 8] = target_mac[15:8];  f[37*8 +: 8] = target_mac[7:0];
        f[38*8 +: 8] = target_ip[31:24];  f[39*8 +: 8] = target_ip[23:16];
        f[40*8 +: 8] = target_ip[15:8];   f[41*8 +: 8] = target_ip[7:0];
        return f;
    endfunction

    // Pending 1-deep reply queue + output register
    logic        pend_valid = 1'b0;
    logic [47:0] pend_sha = '0;
    logic [31:0] pend_spa = '0;

    always_ff @(posedge clk) begin
        if (rst_q) begin
            in_frame        <= 1'b0;
            req_valid_s1    <= 1'b0;
            req_sha_s1      <= '0;
            req_spa_s1      <= '0;
            pend_valid      <= 1'b0;
            pend_sha        <= '0;
            pend_spa        <= '0;
            m_axis_tvalid   <= 1'b0;
            m_axis_tlast    <= 1'b0;
            m_axis_tkeep    <= '0;
            m_axis_tdata    <= '0;
            stat_arp_rx_req <= 32'd0;
            stat_arp_tx_rep <= 32'd0;
        end else begin
            if (s_axis_tvalid) begin
                in_frame <= !s_axis_tlast;
            end

            req_valid_s1 <= is_arp_req;
            if (is_arp_req) begin
                req_sha_s1      <= rx_sha;
                req_spa_s1      <= rx_spa;
                stat_arp_rx_req <= stat_arp_rx_req + 32'd1;
            end

            // Output handshake
            if (m_axis_tvalid && m_axis_tready) begin
                stat_arp_tx_rep <= stat_arp_tx_rep + 32'd1;
                if (pend_valid) begin
                    m_axis_tdata  <= build_arp_reply(cfg_local_mac, cfg_local_ip, pend_sha, pend_spa);
                    m_axis_tkeep  <= 64'h0FFF_FFFF_FFFF_FFFF; // 60 bytes
                    m_axis_tlast  <= 1'b1;
                    m_axis_tvalid <= 1'b1;
                    pend_valid    <= 1'b0;
                end else if (req_valid_s1) begin
                    m_axis_tdata  <= build_arp_reply(cfg_local_mac, cfg_local_ip, req_sha_s1, req_spa_s1);
                    m_axis_tkeep  <= 64'h0FFF_FFFF_FFFF_FFFF;
                    m_axis_tlast  <= 1'b1;
                    m_axis_tvalid <= 1'b1;
                end else begin
                    m_axis_tvalid <= 1'b0;
                    m_axis_tlast  <= 1'b0;
                end
            end else if (!m_axis_tvalid) begin
                if (pend_valid) begin
                    m_axis_tdata  <= build_arp_reply(cfg_local_mac, cfg_local_ip, pend_sha, pend_spa);
                    m_axis_tkeep  <= 64'h0FFF_FFFF_FFFF_FFFF;
                    m_axis_tlast  <= 1'b1;
                    m_axis_tvalid <= 1'b1;
                    pend_valid    <= 1'b0;
                end else if (req_valid_s1) begin
                    m_axis_tdata  <= build_arp_reply(cfg_local_mac, cfg_local_ip, req_sha_s1, req_spa_s1);
                    m_axis_tkeep  <= 64'h0FFF_FFFF_FFFF_FFFF;
                    m_axis_tlast  <= 1'b1;
                    m_axis_tvalid <= 1'b1;
                end
            end else if (req_valid_s1 && !pend_valid) begin
                pend_valid <= 1'b1;
                pend_sha   <= req_sha_s1;
                pend_spa   <= req_spa_s1;
            end
        end
    end
endmodule
