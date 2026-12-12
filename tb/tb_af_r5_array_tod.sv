`timescale 1ns / 1ps
module tb_af_r5_array_tod;
    reg clk = 1'b0;
    always #2.0 clk = ~clk; // 250 MHz

    reg         rst = 1'b1;
    reg [255:0] s_tdata  = 256'd0;
    reg [31:0]  s_tkeep  = 32'hFFFF_FFFF;
    reg         s_tlast  = 1'b0;
    reg         s_tvalid = 1'b0;
    reg         s_tready = 1'b1;

    wire [31:0] stat_frames_b0, stat_frames_b1;
    wire [31:0] stat_seq_gap_b0, stat_seq_gap_b1;
    wire [31:0] stat_bad_frames, stat_last_pps_sec;
    wire [15:0] stat_active_rf_mask;

    af_r5_array_tod_mon dut (
        .clk                (clk),
        .rst                (rst),
        .s_axis_tdata       (s_tdata),
        .s_axis_tkeep       (s_tkeep),
        .s_axis_tlast       (s_tlast),
        .s_axis_tvalid      (s_tvalid),
        .s_axis_tready      (s_tready),
        .stat_frames_b0     (stat_frames_b0),
        .stat_frames_b1     (stat_frames_b1),
        .stat_seq_gap_b0    (stat_seq_gap_b0),
        .stat_seq_gap_b1    (stat_seq_gap_b1),
        .stat_bad_frames    (stat_bad_frames),
        .stat_active_rf_mask(stat_active_rf_mask),
        .stat_last_pps_sec  (stat_last_pps_sec)
    );

    // Random backpressure on tready
    integer rng = 12345;
    always @(posedge clk) begin
        if (rst) s_tready <= 1'b1;
        else     s_tready <= (($random(rng) & 3) != 0); // ~75% ready
    end

    task automatic send_tod_frame(
        input [15:0] stream_id,
        input [31:0] seq_num,
        input [15:0] rf_ch,
        input [31:0] pps_sec,
        input integer n_beats
    );
        integer b;
        begin
            for (b = 0; b < n_beats; b = b + 1) begin
                s_tvalid <= 1'b1;
                s_tkeep  <= 32'hFFFF_FFFF;
                s_tlast  <= (b == n_beats - 1);
                if (b == 0) begin
                    s_tdata <= {
                        pps_sec,
                        rf_ch,
                        16'd2,
                        16'd1,
                        16'd1000,
                        (rf_ch * 16'd1000),
                        16'd1,
                        64'd100,
                        seq_num,
                        16'h0503,
                        stream_id
                    };
                end else begin
                    s_tdata <= {8{32'hA500_0000 + b[31:0]}};
                end
                do @(posedge clk); while (!s_tready);
            end
            s_tvalid <= 1'b0;
            s_tlast  <= 1'b0;
            @(posedge clk);
        end
    endtask

    integer c;
    initial begin
        repeat (5) @(posedge clk);
        rst <= 1'b0;
        @(posedge clk);

        // Send 8 frames from Board 0 (rf_ch 0..7) interleaved with 8 frames from Board 1 (rf_ch 8..15)
        // Inject 1 seq gap on Board 1 at c==4
        for (c = 0; c < 8; c = c + 1) begin
            send_tod_frame(16'd0, c[31:0], c[15:0], 32'd42, 251);
            send_tod_frame(16'd1, (c >= 4) ? (c[31:0] + 32'd2) : c[31:0], (8 + c), 32'd42, 251);
        end

        // Inject 1 truncated bad frame (200 beats instead of 251)
        send_tod_frame(16'd0, 32'd8, 16'd0, 32'd43, 200);

        repeat (5) @(posedge clk);
        $display("R5_MON_SIM: b0=%0d b1=%0d gap0=%0d gap1=%0d bad=%0d mask=0x%04x pps=%0d",
                 stat_frames_b0, stat_frames_b1, stat_seq_gap_b0, stat_seq_gap_b1,
                 stat_bad_frames, stat_active_rf_mask, stat_last_pps_sec);
        if (stat_frames_b0 !== 32'd8 || stat_frames_b1 !== 32'd8 ||
            stat_seq_gap_b0 !== 32'd0 || stat_seq_gap_b1 !== 32'd1 ||
            stat_bad_frames !== 32'd1 || stat_active_rf_mask !== 16'hFFFF ||
            stat_last_pps_sec !== 32'd42) begin
            $fatal(1, "R5_MON_SIM FAILED");
        end
        $display("R5_MON_SIM PASS");
        $finish;
    end
endmodule
