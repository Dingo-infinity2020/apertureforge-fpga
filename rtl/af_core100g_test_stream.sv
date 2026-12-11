// Deterministic Ethernet test frames for CMAC bring-up. CMAC appends/verifies FCS.
package af_core100g_test_pattern;
    function automatic logic [511:0] test_word(input logic [31:0] seq,
                                               input logic [7:0] index);
        logic [511:0] data;
        for (int lane = 0; lane < 16; lane++) begin
            data[32*lane +: 32] = seq ^ (32'h9e3779b9 * (lane + 1)) ^ {16'hcafe, index, 8'h00};
        end
        if (index == 0) begin
            // AXI low byte first: locally administered DA/SA and test EtherType 0x88b5.
            data[111:0] = 112'hb588020000000002010000000002;
            data[143:112] = seq;
        end
        return data;
    endfunction
endpackage

module af_core100g_test_tx #(
    parameter integer FRAME_BYTES = 9014,
    parameter logic [31:0] FRAMES = 4096
) (
    input  wire clk, reset, enable,
    output wire [511:0] tdata,
    output wire [63:0] tkeep,
    output wire tlast, tvalid,
    input  wire tready,
    output logic [31:0] packet_count = 0
);
    import af_core100g_test_pattern::*;
    localparam integer WORDS = (FRAME_BYTES + 63) / 64;
    localparam logic [63:0] FINAL_KEEP = '1 >> (64*WORDS - FRAME_BYTES);
    logic [7:0] index = 0;
    logic running = 0;

    assign tvalid = running;
    assign tdata = test_word(packet_count, index);
    assign tlast = index == WORDS-1;
    assign tkeep = tlast ? FINAL_KEEP : '1;

    always_ff @(posedge clk) begin
        if (reset) begin
            packet_count <= 0;
            index <= 0;
            running <= 0;
        end else if (!running) begin
            if (enable && packet_count < FRAMES)
                running <= 1;
        end else if (tready) begin
            if (tlast) begin
                packet_count <= packet_count + 1;
                index <= 0;
                running <= enable && packet_count != FRAMES-1;
            end else begin
                index <= index + 1;
            end
        end
    end
endmodule

module af_core100g_test_rx #(
    parameter integer FRAME_BYTES = 9014
) (
    input  wire clk, reset,
    input  wire [511:0] tdata,
    input  wire [63:0] tkeep,
    input  wire tlast, tvalid, tuser,
    output logic [31:0] packet_count = 0,
    output logic [31:0] error_count = 0
);
    import af_core100g_test_pattern::*;
    localparam integer WORDS = (FRAME_BYTES + 63) / 64;
    localparam logic [63:0] FINAL_KEEP = '1 >> (64*WORDS - FRAME_BYTES);
    logic [7:0] index = 0;
    logic bad_frame = 0;
    wire expected_last = index == WORDS-1;
    wire [63:0] expected_keep = expected_last ? FINAL_KEEP : '1;
    wire [511:0] expected_data = test_word(packet_count, index);
    wire [63:0] bad_byte;
    for (genvar byte_id = 0; byte_id < 64; byte_id++) begin : compare_byte
        assign bad_byte[byte_id] = expected_keep[byte_id] &&
            (tdata[8*byte_id +: 8] != expected_data[8*byte_id +: 8]);
    end
    wire bad_word = tuser || (|bad_byte) || tkeep != expected_keep || tlast != expected_last;

    always_ff @(posedge clk) begin
        if (reset) begin
            packet_count <= 0;
            error_count <= 0;
            index <= 0;
            bad_frame <= 0;
        end else if (tvalid) begin
            if (tlast) begin
                packet_count <= packet_count + 1;
                if (bad_frame || bad_word)
                    error_count <= error_count + 1;
                index <= 0;
                bad_frame <= 0;
            end else begin
                if (!expected_last)
                    index <= index + 1;
                bad_frame <= bad_frame || bad_word;
            end
        end
    end
endmodule
