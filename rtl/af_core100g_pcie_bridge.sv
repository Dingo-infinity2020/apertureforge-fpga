// Stage B3 / A2.3 Async 100GbE-to-PCIe XDMA C2H Bridge (512-bit @ 322.266 MHz -> 256-bit @ 250 MHz)
// - Accepts standardized af_core100g_app_if RX stream (512-bit @ s_clk).
// - Downsizes 512-bit beats to 256-bit beats (lower 256b first, then upper 256b if tkeep[32] is set).
// - Crosses asynchronously from s_clk (322.266 MHz) to m_clk (250 MHz XDMA axi_aclk) via xpm_fifo_axis.
// - Stage A2.3 whole-frame admission: in drop-on-full mode (cfg_drop_on_full=1), admission is decided
//   strictly at frame start using prog_full_axis (headroom >= MAX_FRAME_BEATS_256 + 16), guaranteeing
//   that an admitted frame is never truncated mid-frame and a dropped frame is discarded cleanly in full.
module af_core100g_pcie_bridge #(
    parameter integer FIFO_DEPTH          = 1024, // 1024 x 256-bit = 32 KB BRAM async FIFO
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

    // Diagnostics in s_clk domain
    output logic [63:0] stat_in_frames = '0,
    output logic [31:0] stat_drop_frames = '0,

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
    // 512-bit -> 256-bit width converter with whole-frame admission in s_clk domain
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

    // Whole-frame admission rule:
    // - Never start dropping mid-frame (in_frame == 1).
    // - At frame boundary (!in_frame), drop the entire frame if cfg_drop_on_full is set
    //   and FIFO lacks guaranteed headroom for a full frame (fifo_prog_full || !fifo_s_tready).
    // - Once drop_active is asserted, drain until s_axis_tlast regardless of FIFO state.
    wire can_accept_new = !s_rst_q && cfg_enable && !hi_pending;
    wire drop_now       = can_accept_new &&
                          (drop_active || (!in_frame && cfg_drop_on_full && (fifo_prog_full || !fifo_s_tready)));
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
            // If tlast and no bytes in upper half (tkeep[32]==0), tlast goes on lower half!
            fifo_s_tlast  = s_axis_tlast && !s_axis_tkeep[32];
        end else begin
            fifo_s_tvalid = 1'b0;
            fifo_s_tdata  = 256'd0;
            fifo_s_tkeep  = 32'd0;
            fifo_s_tlast  = 1'b0;
        end
    end

    always_ff @(posedge s_clk) begin
        if (s_rst_q) begin
            hi_pending       <= 1'b0;
            hi_data          <= '0;
            hi_keep          <= '0;
            hi_last          <= 1'b0;
            in_frame         <= 1'b0;
            drop_active      <= 1'b0;
            stat_in_frames   <= 64'd0;
            stat_drop_frames <= 32'd0;
        end else begin
            if (hi_pending) begin
                if (fifo_s_tready) begin
                    hi_pending <= 1'b0;
                end
            end else if (s_axis_tvalid && s_axis_tready) begin
                if (drop_now) begin
                    in_frame <= 1'b0;
                    if (s_axis_tlast) begin
                        drop_active      <= 1'b0;
                        stat_drop_frames <= stat_drop_frames + 32'd1;
                    end else begin
                        drop_active <= 1'b1;
                    end
                end else begin
                    // Accepted lower half into FIFO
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
    // Independent-Clock Async AXI-Stream FIFO (s_clk 322.266 MHz -> m_clk 250 MHz)
    // -------------------------------------------------------------------------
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
        .prog_full_axis   (fifo_prog_full),
        .rd_data_count_axis(),
        .sbiterr_axis     (),
        .wr_data_count_axis(),
        .injectdbiterr_axis(1'b0),
        .injectsbiterr_axis(1'b0)
    );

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
