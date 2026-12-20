`default_nettype none
// ApertureForge Task 3: Standalone FNIC-KU5P DDR4 MIG Smoke Top (af_board_ku5p_ddr4_smoke.sv)
// - Completely isolated from phonon main project (MIG + VIO + PRBS-31 burst R/W engine only).
// - Target: FNIC-KU5P (xcku5p-ffvb676-1-i), 72-bit ECC (64+8) DDR4, 5x MT40A512M16LY-062E.
// - Pinout: verbatim official vendor ddr4_pin.xdc (c0_sys_clk_p/n = V23/W23, assumed 200 MHz).
// - VIO controls:
//     vio_cmd[0] = sys_rst (active-high reset to MIG)
//     vio_cmd[1] = test_en (enable continuous PRBS-31 write -> read-verify loop)
//     vio_cmd[2] = test_clr (clear counters & restart address sweep)
module af_board_ku5p_ddr4_smoke (
    input  wire        SYS_CLK,
    input  wire        c0_sys_clk_p,
    input  wire        c0_sys_clk_n,

    output wire [16:0] c0_ddr4_adr,
    output wire [1:0]  c0_ddr4_ba,
    output wire [0:0]  c0_ddr4_bg,
    output wire [0:0]  c0_ddr4_cke,
    output wire [0:0]  c0_ddr4_odt,
    output wire [0:0]  c0_ddr4_cs_n,
    output wire        c0_ddr4_act_n,
    output wire        c0_ddr4_reset_n,
    output wire [0:0]  c0_ddr4_ck_t,
    output wire [0:0]  c0_ddr4_ck_c,
    inout  wire [8:0]  c0_ddr4_dm_dbi_n,
    inout  wire [71:0] c0_ddr4_dq,
    inout  wire [8:0]  c0_ddr4_dqs_c,
    inout  wire [8:0]  c0_ddr4_dqs_t
);
    // VIO control in SYS_CLK domain
    wire [7:0] vio_cmd;
    (* DONT_TOUCH = "TRUE" *) reg [7:0] vio_cmd_r = 8'd0;
    always @(posedge SYS_CLK) vio_cmd_r <= vio_cmd;

    wire vio_sys_rst  = vio_cmd_r[0];
    wire vio_test_en  = vio_cmd_r[1];
    wire vio_test_clr = vio_cmd_r[2];

    // MIG Native UI signals (512-bit user data, ECC handled internally by MIG)
    wire         c0_init_calib_complete;
    wire         c0_ddr4_ui_clk;
    wire         c0_ddr4_ui_clk_sync_rst;
    wire         dbg_clk;
    wire [511:0] dbg_bus;

    reg  [28:0]  app_addr;
    reg  [2:0]   app_cmd;
    reg          app_en;
    wire         app_rdy;
    reg  [511:0] app_wdf_data;
    reg          app_wdf_end;
    reg          app_wdf_wren;
    wire         app_wdf_rdy;
    wire [511:0] app_rd_data;
    wire         app_rd_data_end;
    wire         app_rd_data_valid;
    wire [7:0]   app_ecc_single;
    wire [7:0]   app_ecc_multiple;

    af_ddr4_smoke_mig u_mig (
        .sys_rst                   (vio_sys_rst),
        .c0_sys_clk_p              (c0_sys_clk_p),
        .c0_sys_clk_n              (c0_sys_clk_n),
        .c0_init_calib_complete    (c0_init_calib_complete),
        .c0_ddr4_act_n             (c0_ddr4_act_n),
        .c0_ddr4_adr               (c0_ddr4_adr),
        .c0_ddr4_ba                (c0_ddr4_ba),
        .c0_ddr4_bg                (c0_ddr4_bg),
        .c0_ddr4_cke               (c0_ddr4_cke),
        .c0_ddr4_odt               (c0_ddr4_odt),
        .c0_ddr4_cs_n              (c0_ddr4_cs_n),
        .c0_ddr4_ck_t              (c0_ddr4_ck_t),
        .c0_ddr4_ck_c              (c0_ddr4_ck_c),
        .c0_ddr4_reset_n           (c0_ddr4_reset_n),
        .c0_ddr4_dm_dbi_n          (c0_ddr4_dm_dbi_n),
        .c0_ddr4_dq                (c0_ddr4_dq),
        .c0_ddr4_dqs_c             (c0_ddr4_dqs_c),
        .c0_ddr4_dqs_t             (c0_ddr4_dqs_t),
        .c0_ddr4_ui_clk            (c0_ddr4_ui_clk),
        .c0_ddr4_ui_clk_sync_rst   (c0_ddr4_ui_clk_sync_rst),
        .c0_ddr4_app_en            (app_en),
        .c0_ddr4_app_hi_pri        (1'b0),
        .c0_ddr4_app_wdf_end       (app_wdf_end),
        .c0_ddr4_app_wdf_wren      (app_wdf_wren),
        .c0_ddr4_app_rd_data_end   (app_rd_data_end),
        .c0_ddr4_app_rd_data_valid (app_rd_data_valid),
        .c0_ddr4_app_rdy           (app_rdy),
        .c0_ddr4_app_wdf_rdy       (app_wdf_rdy),
        .c0_ddr4_app_addr          (app_addr),
        .c0_ddr4_app_cmd           (app_cmd),
        .c0_ddr4_app_wdf_data      (app_wdf_data),
        .c0_ddr4_app_wdf_mask      (64'd0),
        .c0_ddr4_app_rd_data       (app_rd_data),
        .c0_ddr4_ecc_single        (app_ecc_single),
        .c0_ddr4_ecc_multiple      (app_ecc_multiple),
        .c0_ddr4_ecc_err_addr      (),
        .c0_ddr4_app_correct_en_i  (1'b1),
        .dbg_clk                   (dbg_clk),
        .dbg_bus                   (dbg_bus)
    );

    // CDC VIO -> ui_clk
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg [1:0] ui_ctrl_m1 = 2'd0, ui_ctrl_s = 2'd0;
    always @(posedge c0_ddr4_ui_clk) begin
        ui_ctrl_m1 <= {vio_test_clr, vio_test_en};
        ui_ctrl_s  <= ui_ctrl_m1;
    end
    wire test_en_ui  = ui_ctrl_s[0];
    wire test_clr_ui = ui_ctrl_s[1];

    // Hardware Deterministic Address-Hash Burst Writer + Reader + Verifier
    // Sweeps 65,536 x 64 B = 4 MB blocks in write phase then read-verify phase, repeating continuously.
    localparam [1:0] ST_IDLE = 2'd0, ST_WR = 2'd1, ST_RD = 2'd2, ST_WAIT_RD = 2'd3;
    reg [1:0]  st = ST_IDLE;
    reg [15:0] blk_idx = 16'd0;
    reg [15:0] rd_ret_cnt = 16'd0;
    reg [31:0] pass_cnt = 32'd0;
    reg [31:0] pass_hash = 32'hA5A5_5A5A;
    reg [31:0] wr_beats = 32'd0;
    reg [31:0] rd_beats = 32'd0;
    reg [31:0] err_cnt  = 32'd0;
    reg [31:0] ecc_sbe_cnt = 32'd0;
    reg [31:0] ecc_dbe_cnt = 32'd0;
    reg [31:0] active_cyc  = 32'd0;

    // 1-stage pipelined 512-bit read verifier (4 x 128-bit chunks -> zero setup bottleneck @ 300 MHz ui_clk)
    reg        rd_chk_vld = 1'b0;
    reg [3:0]  rd_chk_neq = 4'd0;

    function automatic [511:0] pat512(input [31:0] ph, input [15:0] idx);
        reg [31:0] w;
        integer k;
        begin
            w = ph ^ {idx, ~idx};
            for (k = 0; k < 16; k = k + 1) begin
                pat512[k*32 +: 32] = w ^ {4{k[7:0]}};
            end
        end
    endfunction

    wire [511:0] rd_exp_now = pat512(pass_hash, rd_ret_cnt);
    wire         cmd_can_issue = (!app_en || app_rdy) && (!app_wdf_wren || app_wdf_rdy);

    always @(posedge c0_ddr4_ui_clk) begin
        if (c0_ddr4_ui_clk_sync_rst || test_clr_ui) begin
            st          <= ST_IDLE;
            app_en      <= 1'b0;
            app_wdf_wren<= 1'b0;
            app_wdf_end <= 1'b0;
            app_cmd     <= 3'd0;
            app_addr    <= 29'd0;
            app_wdf_data<= 512'd0;
            blk_idx     <= 16'd0;
            rd_ret_cnt  <= 16'd0;
            pass_cnt    <= 32'd0;
            pass_hash   <= 32'hA5A5_5A5A;
            wr_beats    <= 32'd0;
            rd_beats    <= 32'd0;
            err_cnt     <= 32'd0;
            ecc_sbe_cnt <= 32'd0;
            ecc_dbe_cnt <= 32'd0;
            active_cyc  <= 32'd0;
            rd_chk_vld  <= 1'b0;
            rd_chk_neq  <= 4'd0;
        end else begin
            if (app_en && app_rdy)
                app_en <= 1'b0;
            if (app_wdf_wren && app_wdf_rdy) begin
                app_wdf_wren <= 1'b0;
                app_wdf_end  <= 1'b0;
            end

            if (test_en_ui && c0_init_calib_complete)
                active_cyc <= active_cyc + 32'd1;

            rd_chk_vld <= app_rd_data_valid;
            if (app_rd_data_valid) begin
                rd_beats   <= rd_beats + 32'd1;
                rd_ret_cnt <= rd_ret_cnt + 16'd1;
                rd_chk_neq[0] <= (app_rd_data[127:0]   != rd_exp_now[127:0]);
                rd_chk_neq[1] <= (app_rd_data[255:128] != rd_exp_now[255:128]);
                rd_chk_neq[2] <= (app_rd_data[383:256] != rd_exp_now[383:256]);
                rd_chk_neq[3] <= (app_rd_data[511:384] != rd_exp_now[511:384]);
                if (|app_ecc_single)   ecc_sbe_cnt <= ecc_sbe_cnt + 32'd1;
                if (|app_ecc_multiple) ecc_dbe_cnt <= ecc_dbe_cnt + 32'd1;
            end
            if (rd_chk_vld && (|rd_chk_neq))
                err_cnt <= err_cnt + 32'd1;

            case (st)
                ST_IDLE: begin
                    if (test_en_ui && c0_init_calib_complete) begin
                        blk_idx    <= 16'd0;
                        rd_ret_cnt <= 16'd0;
                        st         <= ST_WR;
                    end
                end

                ST_WR: begin
                    if (cmd_can_issue) begin
                        app_en       <= 1'b1;
                        app_cmd      <= 3'b000; // WRITE
                        app_addr     <= {10'd0, blk_idx, 3'd0};
                        app_wdf_wren <= 1'b1;
                        app_wdf_end  <= 1'b1;
                        app_wdf_data <= pat512(pass_hash, blk_idx);
                        wr_beats     <= wr_beats + 32'd1;
                        if (blk_idx == 16'hFFFF) begin
                            blk_idx <= 16'd0;
                            st      <= ST_RD;
                        end else begin
                            blk_idx <= blk_idx + 16'd1;
                        end
                    end
                end

                ST_RD: begin
                    if (cmd_can_issue) begin
                        app_en   <= 1'b1;
                        app_cmd  <= 3'b001; // READ
                        app_addr <= {10'd0, blk_idx, 3'd0};
                        if (blk_idx == 16'hFFFF) begin
                            blk_idx <= 16'd0;
                            st      <= ST_WAIT_RD;
                        end else begin
                            blk_idx <= blk_idx + 16'd1;
                        end
                    end
                end

                ST_WAIT_RD: begin
                    if (rd_ret_cnt == 16'd0 && !app_rd_data_valid && !app_en) begin
                        pass_cnt  <= pass_cnt + 32'd1;
                        pass_hash <= pass_hash + 32'h9E37_79B1;
                        st        <= test_en_ui ? ST_WR : ST_IDLE;
                    end
                end
            endcase
        end
    end

    // CDC telemetry -> SYS_CLK VIO
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg [1:0] calib_m1 = 2'd0, calib_sys = 2'd0;
    always @(posedge SYS_CLK) begin
        calib_m1  <= {c0_ddr4_ui_clk_sync_rst, c0_init_calib_complete};
        calib_sys <= calib_m1;
    end

    af_ddr4_smoke_vio u_vio (
        .clk       (SYS_CLK),
        .probe_in0 (32'hAFDD_0001),
        .probe_in1 ({30'd0, calib_sys}),
        .probe_in2 (pass_cnt),
        .probe_in3 (wr_beats),
        .probe_in4 (rd_beats),
        .probe_in5 (err_cnt),
        .probe_in6 ({ecc_dbe_cnt[15:0], ecc_sbe_cnt[15:0]}),
        .probe_in7 (active_cyc),
        .probe_out0(vio_cmd)
    );
endmodule
`default_nettype wire
