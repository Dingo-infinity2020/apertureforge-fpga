`timescale 1ns/1ps
`default_nettype none
// ApertureForge Task 3+: Generic DDR4 Ring Buffer Controller (af_ddr4_ring_buf.sv)
// - Bridges 256-bit axi_aclk (250 MHz) streams to FNIC-KU5P DDR4 MIG 512-bit Native UI (300 MHz).
// - Dual-mode shared hardware base for Phonon & 8T8R:
//     * cfg_mode = 0: Continuous Elastic Ring FIFO (up to 4 GB / ~14.7 s @ 272 MB/s zero-drop pool)
//     * cfg_mode = 1: Triggered Long-Window Ring Snapshot (non-blocking circular recorder + pre/post readout)
// - Pure SystemVerilog Gray-code async CDC FIFOs (synthesizes cleanly to BRAM/LUTRAM, zero XPM sim dependency).

module af_ddr4_async_fifo #(
    parameter int DATA_W = 512,
    parameter int ADDR_W = 5   // 32 entries
) (
    input  wire              wr_clk,
    input  wire              wr_rst,
    input  wire              wr_en,
    input  wire [DATA_W-1:0] wr_data,
    output wire              wr_full,
    output wire [ADDR_W:0]   wr_level,

    input  wire              rd_clk,
    input  wire              rd_rst,
    input  wire              rd_en,
    output wire [DATA_W-1:0] rd_data,
    output wire              rd_empty,
    output wire [ADDR_W:0]   rd_level
);
    localparam int DEPTH = (1 << ADDR_W);
    (* ram_style = "distributed" *) reg [DATA_W-1:0] mem [0:DEPTH-1];

    reg [ADDR_W:0] wr_bin, wr_gray;
    reg [ADDR_W:0] rd_bin, rd_gray;

    (* ASYNC_REG = "TRUE" *) reg [ADDR_W:0] rd_gray_w1, rd_gray_w2;
    (* ASYNC_REG = "TRUE" *) reg [ADDR_W:0] wr_gray_r1, wr_gray_r2;

    function automatic [ADDR_W:0] bin2gray(input [ADDR_W:0] b);
        bin2gray = b ^ (b >> 1);
    endfunction

    function automatic [ADDR_W:0] gray2bin(input [ADDR_W:0] g);
        integer k;
        begin
            gray2bin[ADDR_W] = g[ADDR_W];
            for (k = ADDR_W - 1; k >= 0; k = k - 1)
                gray2bin[k] = gray2bin[k + 1] ^ g[k];
        end
    endfunction

    wire [ADDR_W:0] wr_bin_next  = wr_bin + {{ADDR_W{1'b0}}, (wr_en && !wr_full)};
    wire [ADDR_W:0] wr_gray_next = bin2gray(wr_bin_next);
    wire [ADDR_W:0] rd_bin_next  = rd_bin + {{ADDR_W{1'b0}}, (rd_en && !rd_empty)};
    wire [ADDR_W:0] rd_gray_next = bin2gray(rd_bin_next);

    assign wr_full  = (wr_gray == {~rd_gray_w2[ADDR_W:ADDR_W-1], rd_gray_w2[ADDR_W-2:0]});
    assign rd_empty = (rd_gray == wr_gray_r2);
    assign rd_data  = mem[rd_bin[ADDR_W-1:0]];

    wire [ADDR_W:0] rd_bin_in_wr = gray2bin(rd_gray_w2);
    wire [ADDR_W:0] wr_bin_in_rd = gray2bin(wr_gray_r2);
    assign wr_level = wr_bin - rd_bin_in_wr;
    assign rd_level = wr_bin_in_rd - rd_bin;

    always_ff @(posedge wr_clk) begin
        if (wr_rst) begin
            wr_bin     <= '0;
            wr_gray    <= '0;
            rd_gray_w1 <= '0;
            rd_gray_w2 <= '0;
        end else begin
            if (wr_en && !wr_full)
                mem[wr_bin[ADDR_W-1:0]] <= wr_data;
            wr_bin     <= wr_bin_next;
            wr_gray    <= wr_gray_next;
            rd_gray_w1 <= rd_gray;
            rd_gray_w2 <= rd_gray_w1;
        end
    end

    always_ff @(posedge rd_clk) begin
        if (rd_rst) begin
            rd_bin     <= '0;
            rd_gray    <= '0;
            wr_gray_r1 <= '0;
            wr_gray_r2 <= '0;
        end else begin
            rd_bin     <= rd_bin_next;
            rd_gray    <= rd_gray_next;
            wr_gray_r1 <= wr_gray;
            wr_gray_r2 <= wr_gray_r1;
        end
    end
endmodule

module af_ddr4_ring_buf #(
    parameter int RING_ADDR_BITS = 26, // 2^26 x 64 B = 4 GB (override smaller in XSim)
    parameter int MIG_ADDR_BITS  = 29, // MIG Native UI address width (64-bit word units, +8 per 512-bit beat)
    parameter int BURST_LIMIT    = 8,  // Max consecutive writes/reads before arbitration turn
    parameter int CDC_ADDR_W     = 5   // 32-entry 512-bit CDC FIFOs
) (
    // AXI-Stream domain (250 MHz axi_aclk)
    input  wire                     axi_aclk,
    input  wire                     axi_aresetn,

    // Control (axi_aclk domain)
    input  wire                     cfg_en,           // Enable ring buffer
    input  wire                     cfg_mode,         // 0=Elastic FIFO, 1=Triggered Ring Snapshot
    input  wire                     cfg_drop_on_full, // Mode 0: 1=never backpressure ingress, drop & count
    input  wire                     cfg_clr,          // Synchronous clear pointers & counters

    // Trigger interface (Mode 1, axi_aclk domain, 1-cycle pulse)
    input  wire                     trig_valid,
    input  wire [15:0]              trig_pre_words,   // 512-bit words before trigger
    input  wire [15:0]              trig_post_words,  // 512-bit words after trigger

    // Ingress 256-bit AXI-Stream (packed 2 beats -> 1x 512-bit DDR4 word)
    input  wire [255:0]             s_axis_tdata,
    input  wire                     s_axis_tvalid,
    output wire                     s_axis_tready,

    // Egress 256-bit AXI-Stream (unpacked 1x 512-bit DDR4 word -> 2 beats)
    output wire [255:0]             m_axis_tdata,
    output wire                     m_axis_tvalid,
    output wire                     m_axis_tlast,     // Asserted on final beat of a Mode-1 snapshot
    input  wire                     m_axis_tready,

    // MIG Native UI domain (300 MHz c0_ddr4_ui_clk)
    input  wire                     ui_clk,
    input  wire                     ui_clk_sync_rst,
    input  wire                     init_calib_complete,
    output reg  [MIG_ADDR_BITS-1:0] app_addr,
    output reg  [2:0]               app_cmd,
    output reg                      app_en,
    input  wire                     app_rdy,
    output reg  [511:0]             app_wdf_data,
    output reg                      app_wdf_end,
    output reg                      app_wdf_wren,
    output wire [63:0]              app_wdf_mask,
    input  wire                     app_wdf_rdy,
    input  wire [511:0]             app_rd_data,
    input  wire                     app_rd_data_end,
    input  wire                     app_rd_data_valid,
    input  wire [7:0]               ecc_single,
    input  wire [7:0]               ecc_multiple,

    // Status & telemetry (ui_clk domain, sample via CDC/VIO)
    output reg  [31:0]              cnt_wr_words,
    output reg  [31:0]              cnt_rd_words,
    output reg  [31:0]              cnt_ovf_drops,
    output reg  [31:0]              cnt_trig_acc,
    output reg  [31:0]              cnt_trig_drop,
    output reg  [31:0]              cnt_ecc_sbe,
    output reg  [31:0]              cnt_ecc_dbe,
    output reg  [RING_ADDR_BITS:0]  cur_fill_words,
    output reg  [RING_ADDR_BITS:0]  max_fill_words
);
    assign app_wdf_mask = 64'd0;
    wire axi_rst = !axi_aresetn;

    // -------------------------------------------------------------------------
    // 1. Control & Trigger CDC (axi_aclk -> ui_clk)
    // -------------------------------------------------------------------------
    (* ASYNC_REG = "TRUE" *) reg [3:0] ctrl_m1, ctrl_ui;
    always_ff @(posedge ui_clk) begin
        if (ui_clk_sync_rst) begin
            ctrl_m1 <= 4'd0;
            ctrl_ui <= 4'd0;
        end else begin
            ctrl_m1 <= {cfg_clr, cfg_drop_on_full, cfg_mode, cfg_en};
            ctrl_ui <= ctrl_m1;
        end
    end
    wire en_ui           = ctrl_ui[0];
    wire mode_ui         = ctrl_ui[1];
    wire drop_on_full_ui = ctrl_ui[2];
    wire clr_ui          = ctrl_ui[3];

    // Trigger pulse toggle-sync + payload latch (axi_aclk -> ui_clk)
    reg        trig_tog_axi;
    reg [15:0] trig_pre_lat, trig_post_lat;
    always_ff @(posedge axi_aclk) begin
        if (axi_rst || cfg_clr) begin
            trig_tog_axi  <= 1'b0;
            trig_pre_lat  <= 16'd0;
            trig_post_lat <= 16'd0;
        end else if (trig_valid && cfg_en && cfg_mode) begin
            trig_tog_axi  <= ~trig_tog_axi;
            trig_pre_lat  <= trig_pre_words;
            trig_post_lat <= trig_post_words;
        end
    end

    (* ASYNC_REG = "TRUE" *) reg trig_t1, trig_t2, trig_t3;
    always_ff @(posedge ui_clk) begin
        if (ui_clk_sync_rst || clr_ui) begin
            trig_t1 <= 1'b0;
            trig_t2 <= 1'b0;
            trig_t3 <= 1'b0;
        end else begin
            trig_t1 <= trig_tog_axi;
            trig_t2 <= trig_t1;
            trig_t3 <= trig_t2;
        end
    end
    wire trig_pulse_ui = (trig_t2 ^ trig_t3);

    // -------------------------------------------------------------------------
    // 2. Ingress 256->512 Packer + Async FIFO (axi_aclk -> ui_clk)
    // -------------------------------------------------------------------------
    reg          in_half;
    reg  [255:0] in_lo;
    wire         in_fifo_full;
    wire         in_fifo_empty;
    wire [511:0] in_fifo_rd_data;
    wire [CDC_ADDR_W:0] in_wr_lvl, in_rd_lvl;

    wire in_can_push = !in_fifo_full;
    wire in_drop_en  = (cfg_mode || cfg_drop_on_full);
    assign s_axis_tready = cfg_en && (in_drop_en || !in_half || in_can_push);

    wire in_fire     = s_axis_tvalid && s_axis_tready;
    wire in_pack_vld = in_fire && in_half;
    wire in_fifo_wr  = in_pack_vld && in_can_push;

    reg [31:0] axi_pack_drops;
    always_ff @(posedge axi_aclk) begin
        if (axi_rst || cfg_clr) begin
            in_half        <= 1'b0;
            in_lo          <= 256'd0;
            axi_pack_drops <= 32'd0;
        end else if (in_fire) begin
            if (!in_half) begin
                in_lo   <= s_axis_tdata;
                in_half <= 1'b1;
            end else begin
                in_half <= 1'b0;
                if (!in_can_push)
                    axi_pack_drops <= axi_pack_drops + 32'd1;
            end
        end
    end

    wire in_fifo_rd_en;
    af_ddr4_async_fifo #(.DATA_W(512), .ADDR_W(CDC_ADDR_W)) u_in_fifo (
        .wr_clk  (axi_aclk),
        .wr_rst  (axi_rst || cfg_clr),
        .wr_en   (in_fifo_wr),
        .wr_data ({s_axis_tdata, in_lo}),
        .wr_full (in_fifo_full),
        .wr_level(in_wr_lvl),
        .rd_clk  (ui_clk),
        .rd_rst  (ui_clk_sync_rst || clr_ui),
        .rd_en   (in_fifo_rd_en),
        .rd_data (in_fifo_rd_data),
        .rd_empty(in_fifo_empty),
        .rd_level(in_rd_lvl)
    );

    // -------------------------------------------------------------------------
    // 3. Egress Async FIFO (ui_clk -> axi_aclk, 513-bit = {snap_last, data512})
    //    + 512->256 Unpacker
    // -------------------------------------------------------------------------
    wire         out_fifo_full;
    wire         out_fifo_empty;
    wire [512:0] out_fifo_rd_data;
    wire [CDC_ADDR_W:0] out_wr_lvl, out_rd_lvl;
    wire         out_fifo_wr_en;
    wire [512:0] out_fifo_wr_data;
    wire         out_fifo_rd_en;

    af_ddr4_async_fifo #(.DATA_W(513), .ADDR_W(CDC_ADDR_W)) u_out_fifo (
        .wr_clk  (ui_clk),
        .wr_rst  (ui_clk_sync_rst || clr_ui),
        .wr_en   (out_fifo_wr_en),
        .wr_data (out_fifo_wr_data),
        .wr_full (out_fifo_full),
        .wr_level(out_wr_lvl),
        .rd_clk  (axi_aclk),
        .rd_rst  (axi_rst || cfg_clr),
        .rd_en   (out_fifo_rd_en),
        .rd_data (out_fifo_rd_data),
        .rd_empty(out_fifo_empty),
        .rd_level(out_rd_lvl)
    );

    reg out_half;
    assign m_axis_tvalid  = !out_fifo_empty;
    assign m_axis_tdata   = out_half ? out_fifo_rd_data[511:256] : out_fifo_rd_data[255:0];
    assign m_axis_tlast   = out_half && out_fifo_rd_data[512];
    assign out_fifo_rd_en = !out_fifo_empty && m_axis_tready && out_half;

    always_ff @(posedge axi_aclk) begin
        if (axi_rst || cfg_clr) begin
            out_half <= 1'b0;
        end else if (m_axis_tvalid && m_axis_tready) begin
            out_half <= ~out_half;
        end
    end

    // -------------------------------------------------------------------------
    // 4. MIG Native UI Ring Arbiter & Mode-0 / Mode-1 Engine (ui_clk domain)
    // -------------------------------------------------------------------------
    localparam logic [RING_ADDR_BITS:0] RING_CAP = (1 << RING_ADDR_BITS);
    localparam int OUT_FIFO_DEPTH = (1 << CDC_ADDR_W);

    // Ring pointers in 512-bit word units (extra MSB for full/empty distinction)
    reg [RING_ADDR_BITS:0] wr_ptr;
    reg [RING_ADDR_BITS:0] rd_ptr;

    // Mode-1 snapshot state
    reg                    snap_wait_post;
    reg                    snap_active;
    reg [RING_ADDR_BITS:0] snap_wr_target;
    reg [RING_ADDR_BITS:0] snap_rd_ptr;
    reg [15:0]             snap_rem_words;

    // Track in-flight MIG reads & last-word flag FIFO (up to 32 outstanding reads)
    reg [5:0]  rd_inflight;
    reg [31:0] rd_last_fifo;
    reg [4:0]  rd_last_wptr, rd_last_rptr;

    // Burst arbitration state
    reg        arb_prefer_rd;
    reg [3:0]  burst_cnt;

    wire [RING_ADDR_BITS:0] fifo_used = wr_ptr - rd_ptr;
    wire ring_full_m0  = (fifo_used >= RING_CAP);
    wire ring_empty_m0 = (fifo_used == '0);

    // Reserve space in egress FIFO for all in-flight reads + 1 new read
    wire out_has_room = (({1'b0, out_wr_lvl} + {1'b0, rd_inflight}) < (OUT_FIFO_DEPTH - 2));

    wire can_wr_mig = en_ui && init_calib_complete && !in_fifo_empty &&
                      (mode_ui || !ring_full_m0 || drop_on_full_ui);
    wire wr_is_drop = !mode_ui && ring_full_m0 && drop_on_full_ui;

    wire can_rd_m0  = en_ui && init_calib_complete && !mode_ui && !ring_empty_m0 && out_has_room && (rd_inflight < 6'd28);
    wire can_rd_m1  = en_ui && init_calib_complete &&  mode_ui && snap_active && (snap_rem_words != 16'd0) && out_has_room && (rd_inflight < 6'd28);
    wire can_rd_mig = can_rd_m0 || can_rd_m1;

    wire cmd_can_issue = (!app_en || app_rdy) && (!app_wdf_wren || app_wdf_rdy);
    wire want_wr_cmd   = can_wr_mig && !wr_is_drop && cmd_can_issue;
    wire want_rd_cmd   = can_rd_mig && cmd_can_issue;

    wire do_wr_cmd = want_wr_cmd && (!want_rd_cmd || !arb_prefer_rd);
    wire do_rd_cmd = want_rd_cmd && (!want_wr_cmd ||  arb_prefer_rd);

    // Pop ingress FIFO either on actual MIG write or on explicit drop-on-full
    assign in_fifo_rd_en = do_wr_cmd || (can_wr_mig && wr_is_drop);

    // Push MIG read returns directly into egress CDC FIFO
    assign out_fifo_wr_en   = app_rd_data_valid && !out_fifo_full;
    assign out_fifo_wr_data = {rd_last_fifo[rd_last_rptr], app_rd_data};

    // Helper: map RING_ADDR_BITS word index -> MIG_ADDR_BITS (each 512-bit word = 8 x 64-bit MIG addr)
    function automatic [MIG_ADDR_BITS-1:0] word_to_mig_addr(input [RING_ADDR_BITS-1:0] w);
        reg [MIG_ADDR_BITS-1:0] tmp;
        begin
            tmp = '0;
            tmp[RING_ADDR_BITS+2 : 3] = w;
            word_to_mig_addr = tmp;
        end
    endfunction

    always_ff @(posedge ui_clk) begin
        if (ui_clk_sync_rst || clr_ui) begin
            app_en          <= 1'b0;
            app_cmd         <= 3'd0;
            app_addr        <= '0;
            app_wdf_wren    <= 1'b0;
            app_wdf_end     <= 1'b0;
            app_wdf_data    <= 512'd0;
            wr_ptr          <= '0;
            rd_ptr          <= '0;
            snap_wait_post  <= 1'b0;
            snap_active     <= 1'b0;
            snap_wr_target  <= '0;
            snap_rd_ptr     <= '0;
            snap_rem_words  <= 16'd0;
            rd_inflight     <= 6'd0;
            rd_last_fifo    <= 32'd0;
            rd_last_wptr    <= 5'd0;
            rd_last_rptr    <= 5'd0;
            arb_prefer_rd   <= 1'b0;
            burst_cnt       <= 4'd0;
            cnt_wr_words    <= 32'd0;
            cnt_rd_words    <= 32'd0;
            cnt_ovf_drops   <= 32'd0;
            cnt_trig_acc    <= 32'd0;
            cnt_trig_drop   <= 32'd0;
            cnt_ecc_sbe     <= 32'd0;
            cnt_ecc_dbe     <= 32'd0;
            cur_fill_words  <= '0;
            max_fill_words  <= '0;
        end else begin
            if (app_en && app_rdy)
                app_en <= 1'b0;
            if (app_wdf_wren && app_wdf_rdy) begin
                app_wdf_wren <= 1'b0;
                app_wdf_end  <= 1'b0;
            end

            // Track MIG read return + ECC
            if (app_rd_data_valid) begin
                cnt_rd_words <= cnt_rd_words + 32'd1;
                rd_last_rptr <= rd_last_rptr + 5'd1;
                if (|ecc_single)   cnt_ecc_sbe <= cnt_ecc_sbe + 32'd1;
                if (|ecc_multiple) cnt_ecc_dbe <= cnt_ecc_dbe + 32'd1;
            end

            // Update in-flight read count
            case ({do_rd_cmd, app_rd_data_valid})
                2'b10:   rd_inflight <= rd_inflight + 6'd1;
                2'b01:   rd_inflight <= rd_inflight - 6'd1;
                default: ;
            endcase

            // Mode-1 trigger capture
            if (mode_ui && trig_pulse_ui) begin
                if (!snap_wait_post && !snap_active) begin
                    automatic logic [15:0] tot = trig_pre_lat + trig_post_lat;
                    if (tot != 16'd0) begin
                        snap_rd_ptr    <= wr_ptr - (RING_ADDR_BITS+1)'(trig_pre_lat);
                        snap_wr_target <= wr_ptr + (RING_ADDR_BITS+1)'(trig_post_lat);
                        snap_rem_words <= tot;
                        snap_wait_post <= (trig_post_lat != 16'd0);
                        snap_active    <= (trig_post_lat == 16'd0);
                        cnt_trig_acc   <= cnt_trig_acc + 32'd1;
                    end
                end else begin
                    cnt_trig_drop <= cnt_trig_drop + 32'd1;
                end
            end

            // Mode-1 post-trigger readiness check (signed difference handles wrap)
            if (snap_wait_post && ($signed(wr_ptr - snap_wr_target) >= 0)) begin
                snap_wait_post <= 1'b0;
                snap_active    <= 1'b1;
            end

            // Drop-on-full accounting
            if (can_wr_mig && wr_is_drop) begin
                cnt_ovf_drops <= cnt_ovf_drops + 32'd1;
            end

            // Execute MIG Write or Read Command
            if (do_wr_cmd) begin
                app_en       <= 1'b1;
                app_cmd      <= 3'b000; // WRITE
                app_addr     <= word_to_mig_addr(wr_ptr[RING_ADDR_BITS-1:0]);
                app_wdf_wren <= 1'b1;
                app_wdf_end  <= 1'b1;
                app_wdf_data <= in_fifo_rd_data;
                wr_ptr       <= wr_ptr + {{RING_ADDR_BITS{1'b0}}, 1'b1};
                cnt_wr_words <= cnt_wr_words + 32'd1;
                if (burst_cnt + 4'd1 >= BURST_LIMIT[3:0]) begin
                    burst_cnt     <= 4'd0;
                    arb_prefer_rd <= 1'b1;
                end else begin
                    burst_cnt <= burst_cnt + 4'd1;
                end
            end else if (do_rd_cmd) begin
                app_en  <= 1'b1;
                app_cmd <= 3'b001; // READ
                if (!mode_ui) begin
                    app_addr                   <= word_to_mig_addr(rd_ptr[RING_ADDR_BITS-1:0]);
                    rd_ptr                     <= rd_ptr + {{RING_ADDR_BITS{1'b0}}, 1'b1};
                    rd_last_fifo[rd_last_wptr] <= 1'b0;
                end else begin
                    app_addr                   <= word_to_mig_addr(snap_rd_ptr[RING_ADDR_BITS-1:0]);
                    snap_rd_ptr                <= snap_rd_ptr + {{RING_ADDR_BITS{1'b0}}, 1'b1};
                    snap_rem_words             <= snap_rem_words - 16'd1;
                    rd_last_fifo[rd_last_wptr] <= (snap_rem_words == 16'd1);
                    if (snap_rem_words == 16'd1)
                        snap_active <= 1'b0;
                end
                rd_last_wptr <= rd_last_wptr + 5'd1;
                if (burst_cnt + 4'd1 >= BURST_LIMIT[3:0]) begin
                    burst_cnt     <= 4'd0;
                    arb_prefer_rd <= 1'b0;
                end else begin
                    burst_cnt <= burst_cnt + 4'd1;
                end
            end else begin
                burst_cnt <= 4'd0;
            end

            // Fill watermark telemetry (Mode 0)
            cur_fill_words <= mode_ui ? '0 : fifo_used;
            if (!mode_ui && (fifo_used > max_fill_words))
                max_fill_words <= fifo_used;
        end
    end
endmodule
`default_nettype wire
