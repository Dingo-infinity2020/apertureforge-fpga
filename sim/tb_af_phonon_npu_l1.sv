`timescale 1ns/1ps
`default_nettype none

module tb_af_phonon_npu_l1;
    reg clk = 1'b0;
    always #2 clk = ~clk; // 250 MHz

    reg         rst = 1'b1;
    reg         npu_en = 1'b1;

    reg         w_tvalid = 1'b0;
    reg [255:0] w_tdata  = 256'd0;
    reg         w_tlast  = 1'b0;

    reg                s0_valid = 1'b0;
    reg [6:0]          s0_ch    = 7'd0;
    reg [5:0]          s0_sidx  = 6'd0;
    reg signed [31:0]  s0_proj  = 32'sd0;
    reg signed [31:0]  s0_rad   = 32'sd0;

    reg                s1_valid = 1'b0;
    reg [6:0]          s1_ch    = 7'd0;
    reg [5:0]          s1_sidx  = 6'd0;
    reg signed [31:0]  s1_proj  = 32'sd0;
    reg signed [31:0]  s1_rad   = 32'sd0;

    reg                req_valid    = 1'b0;
    wire               req_ready;
    reg [7:0]          req_ch       = 8'd0;
    reg [5:0]          req_start_lo = 6'd0;

    wire               res_valid;
    wire [1:0]         res_class;
    wire [2:0]         res_conf;
    wire [15:0]        res_amp;
    wire signed [31:0] res_logit0, res_logit1, res_logit2, res_logit3;
    wire [15:0]        res_cycles;
    wire               weights_loaded;
    wire [31:0]        cnt_inferences, cnt_weight_updates;

    af_phonon_npu_l1 #(.N_CHANS(256)) dut (
        .clk                (clk),
        .rst                (rst),
        .npu_en             (npu_en),
        .w_axis_tvalid      (w_tvalid),
        .w_axis_tdata       (w_tdata),
        .w_axis_tlast       (w_tlast),
        .s0_valid           (s0_valid),
        .s0_ch              (s0_ch),
        .s0_sidx_lo         (s0_sidx),
        .s0_proj            (s0_proj),
        .s0_rad             (s0_rad),
        .s1_valid           (s1_valid),
        .s1_ch              (s1_ch),
        .s1_sidx_lo         (s1_sidx),
        .s1_proj            (s1_proj),
        .s1_rad             (s1_rad),
        .req_valid          (req_valid),
        .req_ready          (req_ready),
        .req_ch             (req_ch),
        .req_start_lo       (req_start_lo),
        .res_valid          (res_valid),
        .res_class          (res_class),
        .res_conf           (res_conf),
        .res_amp            (res_amp),
        .res_logit0         (res_logit0),
        .res_logit1         (res_logit1),
        .res_logit2         (res_logit2),
        .res_logit3         (res_logit3),
        .res_cycles         (res_cycles),
        .weights_loaded     (weights_loaded),
        .cnt_inferences     (cnt_inferences),
        .cnt_weight_updates (cnt_weight_updates)
    );

    reg [255:0] w_beats [0:63];
    integer     n_w_beats;

    // 64 test vectors x 64 samples of {y_rad[7:0], x_tan[7:0]}
    reg [15:0]  vec_iq [0:4095];
    integer     fd_out;
    integer     i, v, s;

    initial begin
        $readmemh("weights_c010.hex", w_beats);
        $readmemh("vectors_iq.hex", vec_iq);
        fd_out = $fopen("npu_xsim_results.txt", "w");

        repeat (10) @(posedge clk);
        rst <= 1'b0;
        repeat (4) @(posedge clk);

        // 1. Stream 60 beats of 0xC010 weight hot-update (beat 0 header + 59 payload beats)
        n_w_beats = 60;
        for (i = 0; i < n_w_beats; i = i + 1) begin
            @(posedge clk);
            w_tvalid <= 1'b1;
            w_tdata  <= w_beats[i];
            w_tlast  <= (i == n_w_beats - 1);
        end
        @(posedge clk);
        w_tvalid <= 1'b0;
        w_tlast  <= 1'b0;
        repeat (4) @(posedge clk);

        if (!weights_loaded || cnt_weight_updates != 32'd1) begin
            $display("[FAIL] Weight loader failed: loaded=%0d updates=%0d", weights_loaded, cnt_weight_updates);
            $finish;
        end
        $display("[INFO] 0xC010 weights loaded (updates=%0d)", cnt_weight_updates);

        // 2. Test bypass mode (npu_en=0) -> 1-cycle zero-overhead pass-through
        npu_en <= 1'b0;
        @(posedge clk);
        req_valid    <= 1'b1;
        req_ch       <= 8'd5;
        req_start_lo <= 6'd0;
        @(posedge clk);
        req_valid    <= 1'b0;
        @(posedge clk);
        if (!res_valid || res_cycles != 16'd1 || res_class != 2'd0) begin
            $display("[FAIL] Bypass check failed: valid=%0d cyc=%0d cls=%0d", res_valid, res_cycles, res_class);
            $finish;
        end
        $display("[PASS] Bypass mode (npu_en=0) verified (latency=1 cyc)");

        // 3. Test 64 diverse windows (alternating line 0 & line 1, non-zero ring wrap offsets!)
        npu_en <= 1'b1;
        repeat (2) @(posedge clk);

        for (v = 0; v < 64; v = v + 1) begin
            automatic int line = v & 1;
            automatic int ch   = (v * 3) & 127;
            automatic int off  = (v * 7) & 63;

            // Load 64 samples into ring_l0 or ring_l1 with wrap-around offset
            for (s = 0; s < 64; s = s + 1) begin
                automatic logic signed [7:0] xv = $signed(vec_iq[v*64 + s][7:0]);
                automatic logic signed [7:0] yv = $signed(vec_iq[v*64 + s][15:8]);
                automatic logic [5:0] idx_lo = 6'(off + s);
                @(posedge clk);
                if (line == 0) begin
                    s0_valid <= 1'b1;
                    s0_ch    <= ch[6:0];
                    s0_sidx  <= idx_lo;
                    s0_proj  <= {{24{xv[7]}}, xv};
                    s0_rad   <= {{24{yv[7]}}, yv};
                    s1_valid <= 1'b0;
                end else begin
                    s1_valid <= 1'b1;
                    s1_ch    <= ch[6:0];
                    s1_sidx  <= idx_lo;
                    s1_proj  <= {{24{xv[7]}}, xv};
                    s1_rad   <= {{24{yv[7]}}, yv};
                    s0_valid <= 1'b0;
                end
            end
            @(posedge clk);
            s0_valid <= 1'b0;
            s1_valid <= 1'b0;

            // Trigger NPU inference
            wait (req_ready == 1'b1);
            @(posedge clk);
            req_valid    <= 1'b1;
            req_ch       <= {line[0], ch[6:0]};
            req_start_lo <= off[5:0];
            @(posedge clk);
            req_valid    <= 1'b0;

            // Wait for res_valid
            @(posedge clk);
            while (!res_valid) @(posedge clk);

            $fwrite(fd_out, "%0d %0d %0d %0d %0d %0d %0d %0d %0d\n",
                    v, res_class, res_conf, res_amp,
                    res_logit0, res_logit1, res_logit2, res_logit3, res_cycles);
        end

        $fclose(fd_out);
        $display("AF_PHONON_NPU_L1_XSIM_DONE (inferences=%0d)", cnt_inferences);
        $finish;
    end
endmodule
`default_nettype wire
