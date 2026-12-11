`timescale 1ns/1ps
module tb_af_core100g_test_stream;
    logic clk = 0, reset = 1, enable = 0;
    always #1.552 clk = !clk;
    wire [511:0] data;
    wire [63:0] keep;
    wire last, valid;
    logic ready = 0;
    wire [31:0] tx_count, rx_count, err_count;
    logic [511:0] received_data;
    logic [63:0] received_keep;
    logic received_error;
    int words = 0;
    int frame_word = 0;
    logic prior_stall = 0;
    logic [576:0] held;

    af_core100g_test_tx #(.FRAMES(8)) tx (
        .clk, .reset, .enable, .tdata(data), .tkeep(keep), .tlast(last),
        .tvalid(valid), .tready(ready), .packet_count(tx_count)
    );
    af_core100g_test_rx rx (
        .clk, .reset, .tdata(received_data), .tkeep(received_keep), .tlast(last),
        .tvalid(valid && ready), .tuser(received_error),
        .packet_count(rx_count), .error_count(err_count)
    );

    always_comb begin
        received_data = data;
        received_keep = keep;
        received_error = tx_count == 5 && last;
        if (tx_count == 2 && frame_word == 73) received_data[37] = !data[37];
        if (tx_count == 4 && last) received_keep[0] = 0;
        if (tx_count == 6 && last) received_data[511] = !data[511]; // padding ignored
    end

    always @(posedge clk) begin
        if (!reset && prior_stall && (!valid || {data, keep, last} !== held))
            $fatal(1, "AXI payload changed during stall");
        prior_stall <= !reset && valid && !ready;
        held <= {data, keep, last};
        if (valid && ready) begin
            if (last !== (frame_word == 140)) $fatal(1, "Unexpected frame length");
            if (keep !== (last ? 64'h003fffffffffffff : 64'hffffffffffffffff)) $fatal(1, "Unexpected keep mask");
            if (frame_word == 0 && (data[111:96] !== 16'hb588 || data[143:112] !== tx_count))
                $fatal(1, "Incorrect frame header");
            frame_word <= last ? 0 : frame_word + 1;
            words <= words + 1;
        end
    end

    initial begin
        repeat (4) @(negedge clk);
        reset = 0;
        enable = 1;
        for (int cycle = 0; cycle < 5000 && rx_count < 8; cycle++) begin
            ready = cycle % 19 >= 4;
            @(negedge clk);
        end
        if (tx_count != 8 || rx_count != 8 || err_count != 3 || words != 1128)
            $fatal(1, "Unexpected counters TX=%d RX=%d errors=%d words=%d", tx_count, rx_count, err_count, words);
        repeat (4) @(negedge clk);
        if (valid) $fatal(1, "TX exceeded configured frame count");
        begin
            int marker;
            marker = $fopen("simulation_pass.txt", "w");
            $fdisplay(marker, "PASS packets=8 words=1128 detected_faults=3");
            $fclose(marker);
        end
        $display("PASS packets=8 words=1128 detected_faults=3");
        $finish;
    end
endmodule
