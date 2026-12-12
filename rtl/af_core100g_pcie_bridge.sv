// Stage B3 / A2.3 / A2.3b Async 100GbE-to-PCIe XDMA C2H Bridge
// (512-bit @ 322.266 MHz -> 256-bit @ 250 MHz)
// - Accepts standardized af_core100g_app_if RX stream (512-bit @ s_clk).
// - Downsizes 512-bit beats to 256-bit beats (lower 256b first, then upper 256b if tkeep[32] is set).
// - Crosses asynchronously from s_clk (322.266 MHz) to m_clk (250 MHz XDMA axi_aclk) via BRAM xpm_fifo_axis.
// - Stage A2.3b: When URAM_DEPTH > 0 (e.g. 32768 x 256b = 1 MB = 130 frames), adds a common-clock
//   UltraRAM xpm_fifo_axis in m_clk with whole-frame admission at SOF (headroom >= MAX_FRAME_BEATS_256 + 16),
//   guaranteeing zero mid-frame truncation and 8x deeper burst absorption.
module af_core100g_pcie_bridge #(
    parameter integer FIFO_DEPTH          = 1024, // Async BRAM CDC FIFO depth (x 256-bit)
    parameter integer URAM_DEPTH          = 0,    // Optional m_clk URAM FIFO depth (0=disabled, 32768=1 MB)
    parameter integer MAX_FRAME_BEATS_256 = 256   // 8032 B Array TOD frame = 251 x 32 B beats
) (
    // 100GbE Shell Clock Domain (322.266 MHz)
    input  wire         s_clk,
    input  wire         s_rst,
    input  wire         cfg_enable,
    input  wire         cfg_drop_on_full,

    input  wire [511:0] s_axis_tdata,
    input  wire [63:0]  s_axis_tkeep,
    input  wire         s_axis_tlast,
    input  wire         s_axis_tvalid,
    output wire         s_axis_tready,

    // Diagnostics
    output logic [63:0] stat_in_frames = '0,
    output wire  [31:0] stat_drop_frames,

    // PCIe XDMA Clock Domain (250 MHz)
    input  wire         m_clk,
    input  wire         m_rst,
    output wire [255:0] m_axis_tdata,
    output wire [31:0]  m_axis_tkeep,
    output wire         m_axis_tlast,
    output wire         m_axis_tvalid,
    input  wire         m_axis_tready,

    // Diagnostics in m_clk domain
    output logic [63:0] stat_out_frames = '0,
    output logic [63:0] stat_out_beats = '0
);

    localparam integer PROG_FULL_TH =
        (FIFO_DEPTH > (MAX_FRAME_BEATS_256 + 32)) ? (FIFO_DEPTH - MAX_FRAME_BEATS_256 - 16)
                                                  : (FIFO_DEPTH / 2);

    (* max_fanout = 64 *) logic s_rst_q = 1'b1;
    always_ff @(posedge s_clk) s_rst_q <= s_rst;

    // -------------------------------------------------------------------------
    // 512-bit -> 256-bit width converter in s_clk domain
    // (When URAM_DEPTH == 0, whole-frame admission runs here in s_clk;
    //  when URAM_DEPTH > 0, whole-frame admission runs in m_clk before the 1 MB URAM.)
    // -------------------------------------------------------------------------
    logic         hi_pending = 1'b0;
    logic [255:0] hi_data = '0;
    logic [31:0]  hi_keep = '0;
    logic         hi_last = 1'b0;

    logic         in_frame    = 1'b0;
    logic         drop_active = 1'b0;

    wire          fifo_s_tready;
    wire          fifo_prog_full;
    logic [255:0] fifo_s_tdata;
    logic [31:0]  fifo_s_tkeep;
    logic         fifo_s_tlast;
    logic         fifo_s_tvalid;

    wire s_drop_enable  = (URAM_DEPTH == 0) ? cfg_drop_on_full : 1'b0;
    wire can_accept_new = !s_rst_q && cfg_enable && !hi_pending;
    wire drop_now       = can_accept_new &&
                          (drop_active || (!in_frame && s_drop_enable && (fifo_prog_full || !fifo_s_tready)));
    wire accept_to_fifo = can_accept_new && !drop_now && fifo_s_tready;

    assign s_axis_tready = !s_rst_q && (!cfg_enable ? 1'b0 : (accept_to_fifo || drop_now));

    always_comb begin
        if (hi_pending) begin
            fifo_s_tvalid = 1'b1;
            fifo_s_tdata  = hi_data;
            fifo_s_tkeep  = hi_keep;
            fifo_s_tlast  = hi_last;
        end else if (accept_to_fifo && s_axis_tvalid) begin
            fifo_s_tvalid = 1'b1;
            fifo_s_tdata  = s_axis_tdata[255:0];
            fifo_s_tkeep  = s_axis_tkeep[31:0];
            fifo_s_tlast  = s_axis_tlast && !s_axis_tkeep[32];
        end else begin
            fifo_s_tvalid = 1'b0;
            fifo_s_tdata  = 256'd0;
            fifo_s_tkeep  = 32'd0;
            fifo_s_tlast  = 1'b0;
        end
    end

    logic [31:0] s_drop_frames = 32'd0;

    always_ff @(posedge s_clk) begin
        if (s_rst_q) begin
            hi_pending     <= 1'b0;
            hi_data        <= '0;
            hi_keep        <= '0;
            hi_last        <= 1'b0;
            in_frame       <= 1'b0;
            drop_active    <= 1'b0;
            stat_in_frames <= 64'd0;
            s_drop_frames  <= 32'd0;
        end else begin
            if (hi_pending) begin
                if (fifo_s_tready) begin
                    hi_pending <= 1'b0;
                end
            end else if (s_axis_tvalid && s_axis_tready) begin
                if (drop_now) begin
                    in_frame <= 1'b0;
                    if (s_axis_tlast) begin
                        drop_active   <= 1'b0;
                        s_drop_frames <= s_drop_frames + 32'd1;
                    end else begin
                        drop_active <= 1'b1;
                    end
                end else begin
                    if (s_axis_tlast) begin
                        in_frame       <= 1'b0;
                        stat_in_frames <= stat_in_frames + 64'd1;
                    end else begin
                        in_frame       <= 1'b1;
                    end
                    if (!s_axis_tlast || s_axis_tkeep[32]) begin
                        hi_pending <= 1'b1;
                        hi_data    <= s_axis_tdata[511:256];
                        hi_keep    <= s_axis_tkeep[63:32];
                        hi_last    <= s_axis_tlast;
                    end
                end
            end
        end
    end

    // -------------------------------------------------------------------------
    // Stage 1: Independent-Clock Async BRAM FIFO (s_clk 322.266 MHz -> m_clk 250 MHz)
    // -------------------------------------------------------------------------
    wire [255:0] cdc_m_tdata;
    wire [31:0]  cdc_m_tkeep;
    wire         cdc_m_tlast;
    wire         cdc_m_tvalid;
    wire         cdc_m_tready;

    xpm_fifo_axis #(
        .CDC_SYNC_STAGES     (2),
        .CLOCKING_MODE       ("independent_clock"),
        .ECC_MODE            ("no_ecc"),
        .FIFO_DEPTH          (FIFO_DEPTH),
        .FIFO_MEMORY_TYPE    ("block"),
        .PACKET_FIFO         ("false"),
        .PROG_EMPTY_THRESH   (10),
        .PROG_FULL_THRESH    (PROG_FULL_TH),
        .RD_DATA_COUNT_WIDTH ($clog2(FIFO_DEPTH) + 1),
        .RELATED_CLOCKS      (0),
        .SIM_ASSERT_CHK      (0),
        .TDATA_WIDTH         (256),
        .TDEST_WIDTH         (1),
        .TID_WIDTH           (1),
        .TUSER_WIDTH         (1),
        .USE_ADV_FEATURES    ("0002"),
        .WR_DATA_COUNT_WIDTH ($clog2(FIFO_DEPTH) + 1)
    ) u_async_fifo (
        .s_aclk           (s_clk),
        .s_aresetn        (!s_rst_q),
        .s_axis_tdata     (fifo_s_tdata),
        .s_axis_tkeep     (fifo_s_tkeep),
        .s_axis_tstrb     (32'hFFFF_FFFF),
        .s_axis_tlast     (fifo_s_tlast),
        .s_axis_tvalid    (fifo_s_tvalid),
        .s_axis_tready    (fifo_s_tready),
        .s_axis_tid       (1'b0),
        .s_axis_tdest     (1'b0),
        .s_axis_tuser     (1'b0),
        .m_aclk           (m_clk),
        .m_axis_tdata     (cdc_m_tdata),
        .m_axis_tkeep     (cdc_m_tkeep),
        .m_axis_tstrb     (),
        .m_axis_tlast     (cdc_m_tlast),
        .m_axis_tvalid    (cdc_m_tvalid),
        .m_axis_tready    (cdc_m_tready),
        .m_axis_tid       (),
        .m_axis_tdest     (),
        .m_axis_tuser     (),
        .almost_empty_axis(),
        .almost_full_axis (),
        .dbiterr_axis     (),
        .prog_empty_axis  (),
        .prog_full_axis   (fifo_prog_full),
        .rd_data_count_axis(),
        .sbiterr_axis     (),
        .wr_data_count_axis(),
        .injectdbiterr_axis(1'b0),
        .injectsbiterr_axis(1'b0)
    );

    // -------------------------------------------------------------------------
    // Stage 2: Optional Deep Common-Clock URAM FIFO in m_clk (250 MHz)
    // -------------------------------------------------------------------------
    generate
        if (URAM_DEPTH <= 0) begin : g_no_uram
            assign m_axis_tdata     = cdc_m_tdata;
            assign m_axis_tkeep     = cdc_m_tkeep;
            assign m_axis_tlast     = cdc_m_tlast;
            assign m_axis_tvalid    = cdc_m_tvalid;
            assign cdc_m_tready     = m_axis_tready;
            assign stat_drop_frames = s_drop_frames;
        end else begin : g_uram
            localparam integer URAM_PROG_FULL_TH =
                (URAM_DEPTH > (MAX_FRAME_BEATS_256 + 32)) ? (URAM_DEPTH - MAX_FRAME_BEATS_256 - 16)
                                                          : (URAM_DEPTH / 2);

            (* max_fanout = 64 *) logic m_rst_q = 1'b1;
            (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) logic drop_m1 = 1'b0, drop_m2 = 1'b0;
            always_ff @(posedge m_clk) begin
                m_rst_q <= m_rst;
                drop_m1 <= cfg_drop_on_full;
                drop_m2 <= drop_m1;
            end

            wire uram_s_tready;
            wire uram_prog_full;
            logic m_in_frame    = 1'b0;
            logic m_drop_active = 1'b0;
            logic m_drop_tog    = 1'b0;

            wire m_drop_now   = !m_rst_q &&
                                (m_drop_active || (!m_in_frame && drop_m2 && (uram_prog_full || !uram_s_tready)));
            wire m_accept_now = !m_rst_q && !m_drop_now && uram_s_tready;

            assign cdc_m_tready = !m_rst_q && (m_accept_now || m_drop_now);
            wire   uram_s_tvalid = m_accept_now && cdc_m_tvalid;

            always_ff @(posedge m_clk) begin
                if (m_rst_q) begin
                    m_in_frame    <= 1'b0;
                    m_drop_active <= 1'b0;
                    m_drop_tog    <= 1'b0;
                end else if (cdc_m_tvalid && cdc_m_tready) begin
                    if (m_drop_now) begin
                        m_in_frame <= 1'b0;
                        if (cdc_m_tlast) begin
                            m_drop_active <= 1'b0;
                            m_drop_tog    <= ~m_drop_tog;
                        end else begin
                            m_drop_active <= 1'b1;
                        end
                    end else begin
                        m_in_frame <= !cdc_m_tlast;
                    end
                end
            end

            // Clean 1-bit toggle CDC back to s_clk (322.266 MHz) so stat_drop_frames stays in s_clk domain
            (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) logic s_dtog_m1 = 1'b0, s_dtog_m2 = 1'b0;
            logic s_dtog_prev = 1'b0;
            logic [31:0] s_uram_drop_frames = 32'd0;
            always_ff @(posedge s_clk) begin
                if (s_rst_q) begin
                    s_dtog_m1          <= 1'b0;
                    s_dtog_m2          <= 1'b0;
                    s_dtog_prev        <= 1'b0;
                    s_uram_drop_frames <= 32'd0;
                end else begin
                    s_dtog_m1   <= m_drop_tog;
                    s_dtog_m2   <= s_dtog_m1;
                    s_dtog_prev <= s_dtog_m2;
                    if (s_dtog_m2 != s_dtog_prev) begin
                        s_uram_drop_frames <= s_uram_drop_frames + 32'd1;
                    end
                end
            end

            assign stat_drop_frames = s_uram_drop_frames;

            xpm_fifo_axis #(
                .CDC_SYNC_STAGES     (2),
                .CLOCKING_MODE       ("common_clock"),
                .ECC_MODE            ("no_ecc"),
                .FIFO_DEPTH          (URAM_DEPTH),
                .FIFO_MEMORY_TYPE    ("ultra"),
                .PACKET_FIFO         ("false"),
                .PROG_EMPTY_THRESH   (10),
                .PROG_FULL_THRESH    (URAM_PROG_FULL_TH),
                .RD_DATA_COUNT_WIDTH ($clog2(URAM_DEPTH) + 1),
                .RELATED_CLOCKS      (0),
                .SIM_ASSERT_CHK      (0),
                .TDATA_WIDTH         (256),
                .TDEST_WIDTH         (1),
                .TID_WIDTH           (1),
                .TUSER_WIDTH         (1),
                .USE_ADV_FEATURES    ("0002"),
                .WR_DATA_COUNT_WIDTH ($clog2(URAM_DEPTH) + 1)
            ) u_uram_fifo (
                .s_aclk           (m_clk),
                .s_aresetn        (!m_rst_q),
                .s_axis_tdata     (cdc_m_tdata),
                .s_axis_tkeep     (cdc_m_tkeep),
                .s_axis_tstrb     (32'hFFFF_FFFF),
                .s_axis_tlast     (cdc_m_tlast),
                .s_axis_tvalid    (uram_s_tvalid),
                .s_axis_tready    (uram_s_tready),
                .s_axis_tid       (1'b0),
                .s_axis_tdest     (1'b0),
                .s_axis_tuser     (1'b0),
                .m_aclk           (m_clk),
                .m_axis_tdata     (m_axis_tdata),
                .m_axis_tkeep     (m_axis_tkeep),
                .m_axis_tstrb     (),
                .m_axis_tlast     (m_axis_tlast),
                .m_axis_tvalid    (m_axis_tvalid),
                .m_axis_tready    (m_axis_tready),
                .m_axis_tid       (),
                .m_axis_tdest     (),
                .m_axis_tuser     (),
                .almost_empty_axis(),
                .almost_full_axis (),
                .dbiterr_axis     (),
                .prog_empty_axis  (),
                .prog_full_axis   (uram_prog_full),
                .rd_data_count_axis(),
                .sbiterr_axis     (),
                .wr_data_count_axis(),
                .injectdbiterr_axis(1'b0),
                .injectsbiterr_axis(1'b0)
            );
        end
    endgenerate

    // -------------------------------------------------------------------------
    // Output statistics in m_clk (250 MHz XDMA) domain
    // -------------------------------------------------------------------------
    always_ff @(posedge m_clk) begin
        if (m_rst) begin
            stat_out_frames <= 64'd0;
            stat_out_beats  <= 64'd0;
        end else if (m_axis_tvalid && m_axis_tready) begin
            stat_out_beats <= stat_out_beats + 64'd1;
            if (m_axis_tlast) begin
                stat_out_frames <= stat_out_frames + 64'd1;
            end
        end
    end
endmodule
