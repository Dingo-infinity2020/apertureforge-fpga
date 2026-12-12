// Stage A2.3b AXI-Stream TLAST Batch Coalescer with Idle Flush (250 MHz XDMA C2H)
// - Merges up to BATCH_FRAMES complete frames into a single XDMA ST-C2H transfer (one TLAST)
//   so xdma.ko takes 1 MSI-X interrupt per BATCH_FRAMES (e.g., 16 x 8032 B = 128,512 B)
//   instead of 1 interrupt per frame (which capped single-frame ST-C2H at ~23.2 kpps).
// - Uses a 1-beat hold register on frame-end beats (frames 0..BATCH_FRAMES-2) with registered
//   continue/flush decisions so m_axis_tvalid and m_axis_tlast are strictly AXI-Stream stable.
// - If no next frame arrives within IDLE_FLUSH_CYCLES (e.g., 250,000 cycles = 1 ms @ 250 MHz),
//   the held final beat is flushed cleanly with m_axis_tlast=1 and zero dummy bytes.
module af_axis_tlast_coalescer #(
    parameter integer BATCH_FRAMES      = 16,
    parameter integer IDLE_FLUSH_CYCLES = 250000
) (
    input  wire         clk,
    input  wire         rst,

    input  wire [255:0] s_axis_tdata,
    input  wire [31:0]  s_axis_tkeep,
    input  wire         s_axis_tlast,
    input  wire         s_axis_tvalid,
    output wire         s_axis_tready,

    output wire [255:0] m_axis_tdata,
    output wire [31:0]  m_axis_tkeep,
    output wire         m_axis_tlast,
    output wire         m_axis_tvalid,
    input  wire         m_axis_tready
);
    generate
        if (BATCH_FRAMES <= 1) begin : g_bypass
            assign m_axis_tdata  = s_axis_tdata;
            assign m_axis_tkeep  = s_axis_tkeep;
            assign m_axis_tlast  = s_axis_tlast;
            assign m_axis_tvalid = s_axis_tvalid;
            assign s_axis_tready = m_axis_tready;
        end else begin : g_coalesce
            logic         hold_valid = 1'b0;
            logic         hold_cont  = 1'b0;
            logic         hold_flush = 1'b0;
            logic [255:0] hold_data  = 256'd0;
            logic [31:0]  hold_keep  = 32'd0;
            logic [7:0]   batch_cnt  = 8'd0;
            logic [23:0]  idle_cnt   = 24'd0;

            wire is_batch_end = (batch_cnt == 8'(BATCH_FRAMES - 1));
            wire capture_hold = !hold_valid && s_axis_tlast && !is_batch_end;

            // Upstream ready:
            // - While holding a frame-end beat, pause upstream until held beat is emitted.
            // - On frame-end of frames 0..BATCH_FRAMES-2, absorb immediately into hold register.
            // - Otherwise pass through m_axis_tready directly.
            assign s_axis_tready = !rst && (hold_valid ? 1'b0 : (capture_hold ? 1'b1 : m_axis_tready));

            // Downstream outputs:
            // - While holding: assert tvalid only after registered cont/flush decision is set.
            // - Otherwise: forward non-held beats directly (final frame of batch passes tlast=1).
            assign m_axis_tvalid = !rst && (hold_valid ? (hold_cont || hold_flush)
                                                       : (s_axis_tvalid && !capture_hold));
            assign m_axis_tdata  = hold_valid ? hold_data : s_axis_tdata;
            assign m_axis_tkeep  = hold_valid ? hold_keep : s_axis_tkeep;
            assign m_axis_tlast  = hold_valid ? hold_flush : s_axis_tlast;

            always_ff @(posedge clk) begin
                if (rst) begin
                    hold_valid <= 1'b0;
                    hold_cont  <= 1'b0;
                    hold_flush <= 1'b0;
                    hold_data  <= 256'd0;
                    hold_keep  <= 32'd0;
                    batch_cnt  <= 8'd0;
                    idle_cnt   <= 24'd0;
                end else if (hold_valid) begin
                    if (hold_cont || hold_flush) begin
                        if (m_axis_tready) begin
                            hold_valid <= 1'b0;
                            hold_cont  <= 1'b0;
                            hold_flush <= 1'b0;
                            idle_cnt   <= 24'd0;
                            batch_cnt  <= hold_flush ? 8'd0 : (batch_cnt + 8'd1);
                        end
                    end else begin
                        if (s_axis_tvalid) begin
                            hold_cont <= 1'b1;
                        end else if (idle_cnt >= 24'(IDLE_FLUSH_CYCLES - 1)) begin
                            hold_flush <= 1'b1;
                        end else begin
                            idle_cnt <= idle_cnt + 24'd1;
                        end
                    end
                end else if (s_axis_tvalid && s_axis_tready && s_axis_tlast) begin
                    if (is_batch_end) begin
                        batch_cnt <= 8'd0;
                    end else begin
                        hold_valid <= 1'b1;
                        hold_cont  <= 1'b0;
                        hold_flush <= 1'b0;
                        hold_data  <= s_axis_tdata;
                        hold_keep  <= s_axis_tkeep;
                        idle_cnt   <= 24'd0;
                    end
                end
            end
        end
    endgenerate
endmodule
