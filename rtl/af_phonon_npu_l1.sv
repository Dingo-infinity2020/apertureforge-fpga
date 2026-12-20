`timescale 1ns / 1ps
`default_nettype none

// ApertureForge Phonon Track (Task 2):
// Hybrid L1 KU5P INT8 1D-CNN Phonon NPU (af_phonon_npu_l1.sv)
//
// Exact bit-accurate match to scripts/train_phonon_npu_qat.py::hw_int8_infer_single():
//   - Input : (2, 64) signed int8 [ch0 = tangent x_t, ch1 = radial y_t]
//   - Conv1 : 2 -> 8,  k=7, s=2 -> (8, 29),  ReLU + (acc >>> shift1) + clamp [0, 127]
//   - Conv2 : 8 -> 16, k=5, s=2 -> (16, 13), ReLU + (acc >>> shift2) + clamp [0, 127]
//   - Conv3 : 16 -> 16, k=3, s=2 -> (16, 6), ReLU + (acc >>> shift3) + clamp [0, 127]
//   - Pool  : GlobalAvgPool ((sum * 43) >> 8) || GlobalMaxPool -> (32,) int8 [0, 127]
//   - FC_cls: 32 -> 4 (int32 logits -> argmax npu_class[1:0], npu_conf[2:0] = clamp((top1-top2)>>conf_shift, 0, 7))
//   - FC_amp: 32 -> 1 (int32 -> clamp(acc >> shift_amp, 0, 65535))
//
// Architecture:
//   - Shared 64-lane INT8xINT8 multiplier array (64 DSP48E2) + 16x4 adder tree
//   - 1-URAM288 64 us (x_t, y_t) ring buffer for 256 channels (16,384 x 16-bit)
//   - H2C 0xC010 weight hot-update loader (1,860 B = 59 beats of 256-bit AXI-Stream)
//   - Bypassable via npu_en (when npu_en=0, 1-cycle zero-overhead pass-through)
//   - Single-window inference latency: ~340 cycles = 1.36 us @ 250 MHz (< 1.5 us target)
module af_phonon_npu_l1 #(
    parameter int N_CHANS = 256,
    parameter int CH_W    = $clog2(N_CHANS)
) (
    input  wire                   clk,
    input  wire                   rst,
    input  wire                   npu_en,       // 0 = bypass (Phase 3 compatible), 1 = active L1 NPU

    // H2C 0xC010 weight hot-update stream (256-bit AXI-Stream, non-blocking)
    input  wire                   w_axis_tvalid,
    input  wire [255:0]           w_axis_tdata,
    input  wire                   w_axis_tlast,

    // Continuous dual-line (x_t, y_t) ring write taps from L0 af_phonon_proj_i32
    input  wire                   s0_valid,
    input  wire [CH_W-2:0]        s0_ch,        // 0..127 (line 0)
    input  wire [5:0]             s0_sidx_lo,   // sample_idx[5:0]
    input  wire signed [31:0]     s0_proj,
    input  wire signed [31:0]     s0_rad,

    input  wire                   s1_valid,
    input  wire [CH_W-2:0]        s1_ch,        // 0..127 (line 1)
    input  wire [5:0]             s1_sidx_lo,   // sample_idx[5:0]
    input  wire signed [31:0]     s1_proj,
    input  wire signed [31:0]     s1_rad,

    // Inference request (from trigger / merger)
    input  wire                   req_valid,
    output wire                   req_ready,
    input  wire [CH_W-1:0]        req_ch,       // global channel 0..255
    input  wire [5:0]             req_start_lo, // (trig_idx - 16) mod 64

    // Inference result (1-cycle pulse)
    output reg                    res_valid,
    output reg  [1:0]             res_class,
    output reg  [2:0]             res_conf,
    output reg  [15:0]            res_amp,
    output reg  signed [31:0]     res_logit0,
    output reg  signed [31:0]     res_logit1,
    output reg  signed [31:0]     res_logit2,
    output reg  signed [31:0]     res_logit3,
    output reg  [15:0]            res_cycles,

    // Telemetry
    output reg                    weights_loaded,
    output reg  [31:0]            cnt_inferences,
    output reg  [31:0]            cnt_weight_updates
);
    // -------------------------------------------------------------------------
    // 1. Configurable Shift Registers & Weight/Bias Storage (1,680 i8 + 45 i32)
    // -------------------------------------------------------------------------
    reg [3:0] cfg_shift1     = 4'd6;
    reg [3:0] cfg_shift2     = 4'd6;
    reg [3:0] cfg_shift3     = 4'd6;
    reg [3:0] cfg_shift_amp  = 4'd6;
    reg [4:0] cfg_conf_shift = 5'd10;
    reg [4:0] cfg_in_shift   = 5'd0; // shift applied to s0_proj/s0_rad before int8 clamp

    // Flat beat-aligned weight register file (59 beats x 256-bit = 1,888 B; 1 single beat-indexed write port -> zero 32-way mux explosion!)
    reg [255:0] w_beat_mem [0:58];

    wire signed [7:0]  W1    [0:111]; // [oc][ic][k] = oc*14 + ic*7 + k (bytes 0..111)
    wire signed [7:0]  W2    [0:639]; // [oc][ic][k] = oc*40 + ic*5 + k (bytes 112..751)
    wire signed [7:0]  W3    [0:767]; // [oc][ic][k] = oc*48 + ic*3 + k (bytes 752..1519)
    wire signed [7:0]  W_cls [0:127]; // [k][i]      = k*32 + i         (bytes 1520..1647)
    wire signed [7:0]  W_amp [0:31];  // [i]                            (bytes 1648..1679)
    wire signed [31:0] b1    [0:7];   // bytes 1680..1711
    wire signed [31:0] b2    [0:15];  // bytes 1712..1775
    wire signed [31:0] b3    [0:15];  // bytes 1776..1839
    wire signed [31:0] b_cls [0:3];   // bytes 1840..1855
    wire signed [31:0] b_amp;         // bytes 1856..1859

    genvar gw;
    generate
        for (gw = 0; gw < 112; gw = gw + 1) begin : g_w1
            assign W1[gw] = $signed(w_beat_mem[gw / 32][(gw % 32)*8 +: 8]);
        end
        for (gw = 0; gw < 640; gw = gw + 1) begin : g_w2
            localparam int O2 = gw + 112;
            assign W2[gw] = $signed(w_beat_mem[O2 / 32][(O2 % 32)*8 +: 8]);
        end
        for (gw = 0; gw < 768; gw = gw + 1) begin : g_w3
            localparam int O3 = gw + 752;
            assign W3[gw] = $signed(w_beat_mem[O3 / 32][(O3 % 32)*8 +: 8]);
        end
        for (gw = 0; gw < 128; gw = gw + 1) begin : g_wcls
            localparam int OC = gw + 1520;
            assign W_cls[gw] = $signed(w_beat_mem[OC / 32][(OC % 32)*8 +: 8]);
        end
        for (gw = 0; gw < 32; gw = gw + 1) begin : g_wamp
            localparam int OA = gw + 1648;
            assign W_amp[gw] = $signed(w_beat_mem[OA / 32][(OA % 32)*8 +: 8]);
        end
        for (gw = 0; gw < 8; gw = gw + 1) begin : g_b1
            localparam int OB1 = gw * 4 + 1680;
            assign b1[gw] = $signed(w_beat_mem[OB1 / 32][(OB1 % 32)*8 +: 32]);
        end
        for (gw = 0; gw < 16; gw = gw + 1) begin : g_b2
            localparam int OB2 = gw * 4 + 1712;
            assign b2[gw] = $signed(w_beat_mem[OB2 / 32][(OB2 % 32)*8 +: 32]);
        end
        for (gw = 0; gw < 16; gw = gw + 1) begin : g_b3
            localparam int OB3 = gw * 4 + 1776;
            assign b3[gw] = $signed(w_beat_mem[OB3 / 32][(OB3 % 32)*8 +: 32]);
        end
        for (gw = 0; gw < 4; gw = gw + 1) begin : g_bcls
            localparam int OBC = gw * 4 + 1840;
            assign b_cls[gw] = $signed(w_beat_mem[OBC / 32][(OBC % 32)*8 +: 32]);
        end
    endgenerate
    assign b_amp = $signed(w_beat_mem[58][31:0]);

    // H2C 0xC010 Weight Loader FSM
    reg       w_in_pkt;
    reg [5:0] w_beat_idx;

    always_ff @(posedge clk) begin
        if (rst) begin
            w_in_pkt           <= 1'b0;
            w_beat_idx         <= 6'd0;
            weights_loaded     <= 1'b0;
            cnt_weight_updates <= 32'd0;
            cfg_shift1         <= 4'd6;
            cfg_shift2         <= 4'd6;
            cfg_shift3         <= 4'd6;
            cfg_shift_amp      <= 4'd6;
            cfg_conf_shift     <= 5'd10;
            cfg_in_shift       <= 5'd0;
        end else if (w_axis_tvalid) begin
            if (!w_in_pkt) begin
                if (w_axis_tdata[15:0] == 16'hC010) begin
                    cfg_shift1     <= w_axis_tdata[19:16];
                    cfg_shift2     <= w_axis_tdata[27:24];
                    cfg_shift3     <= w_axis_tdata[35:32];
                    cfg_shift_amp  <= w_axis_tdata[43:40];
                    cfg_conf_shift <= w_axis_tdata[52:48];
                    cfg_in_shift   <= w_axis_tdata[60:56];
                    w_beat_idx     <= 6'd0;
                    w_in_pkt       <= !w_axis_tlast;
                end
            end else begin
                if (w_beat_idx <= 6'd58)
                    w_beat_mem[w_beat_idx] <= w_axis_tdata;
                w_beat_idx <= w_beat_idx + 6'd1;
                if (w_axis_tlast) begin
                    w_in_pkt           <= 1'b0;
                    weights_loaded     <= 1'b1;
                    cnt_weight_updates <= cnt_weight_updates + 32'd1;
                end
            end
        end
    end

    // -------------------------------------------------------------------------
    // 2. 1-URAM288 Dual-Line 64 us Ring Buffer (256 ch x 64 x 16-bit)
    //    Split into 2 banks (line 0: 128x64x16b, line 1: 128x64x16b) so both
    //    lines write simultaneously every cycle without port conflict!
    // -------------------------------------------------------------------------
    function automatic logic signed [7:0] quant_i8(input logic signed [31:0] v, input logic [4:0] sh);
        logic signed [31:0] sv;
        sv = v >>> sh;
        if (sv > 32'sd127)       quant_i8 = 8'sd127;
        else if (sv < -32'sd128) quant_i8 = -8'sd128;
        else                     quant_i8 = sv[7:0];
    endfunction

    localparam int LINE_CH   = N_CHANS / 2;
    localparam int LINE_MEM  = LINE_CH * 64; // 8,192 x 16-bit = 128 Kbit per line
    localparam int LADDR_W   = $clog2(LINE_MEM); // 13 bits

    (* ram_style = "ultra" *) reg [15:0] ring_l0 [0:LINE_MEM-1];
    (* ram_style = "ultra" *) reg [15:0] ring_l1 [0:LINE_MEM-1];

    wire [LADDR_W-1:0] wr_a0 = {s0_ch, s0_sidx_lo};
    wire [LADDR_W-1:0] wr_a1 = {s1_ch, s1_sidx_lo};
    wire [15:0] wr_d0 = {quant_i8(s0_rad, cfg_in_shift), quant_i8(s0_proj, cfg_in_shift)};
    wire [15:0] wr_d1 = {quant_i8(s1_rad, cfg_in_shift), quant_i8(s1_proj, cfg_in_shift)};

    wire               ring_rd_en;
    wire [LADDR_W-1:0] ring_rd_addr;
    reg  [15:0]        ring_rd_q0, ring_rd_q1;

    always_ff @(posedge clk) begin
        if (s0_valid) ring_l0[wr_a0] <= wr_d0;
        if (s1_valid) ring_l1[wr_a1] <= wr_d1;
        if (ring_rd_en) begin
            ring_rd_q0 <= ring_l0[ring_rd_addr];
            ring_rd_q1 <= ring_l1[ring_rd_addr];
        end
    end

    // -------------------------------------------------------------------------
    // 3. Local Activation Buffers & 64-Lane Pipelined INT8 MAC Engine
    // -------------------------------------------------------------------------
    reg signed [7:0] win_x [0:63];
    reg signed [7:0] win_y [0:63];
    reg signed [7:0] act1  [0:7][0:28];   // (8, 29)
    reg signed [7:0] act2  [0:15][0:12];  // (16, 13)
    reg signed [7:0] act3  [0:15][0:5];   // (16, 6)
    reg signed [7:0] feat  [0:31];        // 16 avg + 16 max

    // 64-lane multiplier inputs (combinational per FSM step) -> 1-cycle registered products
    logic signed [7:0]  mac_a [0:63];
    logic signed [7:0]  mac_b [0:63];
    reg   signed [15:0] mac_p [0:63];

    // 16 groups of 4-lane registered sums (Stage G: cuts 18-level timing path to <=6 levels @ 250 MHz)
    reg signed [18:0] grp_sum_q [0:15];
    integer gi;
    always_ff @(posedge clk) begin
        for (gi = 0; gi < 16; gi = gi + 1) begin
            grp_sum_q[gi] <= $signed({{3{mac_p[gi*4+0][15]}}, mac_p[gi*4+0]}) +
                             $signed({{3{mac_p[gi*4+1][15]}}, mac_p[gi*4+1]}) +
                             $signed({{3{mac_p[gi*4+2][15]}}, mac_p[gi*4+2]}) +
                             $signed({{3{mac_p[gi*4+3][15]}}, mac_p[gi*4+3]});
        end
    end

    function automatic logic signed [7:0] relu_shift_i8(input logic signed [31:0] acc, input logic [3:0] sh);
        logic signed [31:0] sv;
        if (acc <= 32'sd0) begin
            relu_shift_i8 = 8'sd0;
        end else begin
            sv = acc >>> sh;
            if (sv > 32'sd127) relu_shift_i8 = 8'sd127;
            else               relu_shift_i8 = sv[7:0];
        end
    endfunction

    // -------------------------------------------------------------------------
    // 4. NPU Control FSM
    // -------------------------------------------------------------------------
    localparam [3:0] ST_IDLE     = 4'd0;
    localparam [3:0] ST_LOAD     = 4'd1; // 65 cycles: read 64 samples from URAM ring
    localparam [3:0] ST_CONV1    = 4'd2; // 29 * 2 + 1 = 59 cycles
    localparam [3:0] ST_CONV2    = 4'd3; // 13 * 10 + 1 = 131 cycles
    localparam [3:0] ST_CONV3    = 4'd4; // 6 * 12 + 1 = 73 cycles
    localparam [3:0] ST_POOL     = 4'd5; // 7 cycles
    localparam [3:0] ST_FC       = 4'd6; // 5 + 4 = 9 cycles
    localparam [3:0] ST_ARGMAX   = 4'd7; // 1 cycle: balanced 4-way top-2 compare
    localparam [3:0] ST_OUT      = 4'd8; // 1 cycle: margin + shift + register output

    reg [3:0]         st;
    reg               cur_line;
    reg [CH_W-2:0]    cur_ch_loc;
    reg [5:0]         cur_start_lo;
    reg [6:0]         ld_cnt;       // 0..64
    reg [4:0]         t_idx;        // time index for Conv1(0..28), Conv2(0..12), Conv3(0..5), Pool(0..5), FC(0..4)
    reg [3:0]         sub_idx;      // sub-step within t_idx
    reg [1:0]         drain_cnt;    // 4-cycle pipeline drain between layers (S -> M -> G -> A -> W)
    reg               s_vld;        // Stage S: 1-cycle registered MAC operand mux valid
    reg               s_last;
    reg [4:0]         s_t;
    reg [3:0]         s_st;
    reg signed [7:0]  mac_a_q [0:63];
    reg signed [7:0]  mac_b_q [0:63];
    reg               pipe_vld;     // Stage M: 2-cycle delayed MAC product valid
    reg               pipe_last;
    reg [4:0]         pipe_t;
    reg [3:0]         pipe_st;
    reg               g_vld;        // Stage G: 3-cycle delayed grp_sum_q valid
    reg               g_last;
    reg [4:0]         g_t;
    reg [3:0]         g_st;
    reg               wb_vld;       // Stage W: 4-cycle delayed ReLU+shift writeback valid
    reg [4:0]         wb_t;
    reg [3:0]         wb_st;
    reg signed [31:0] wb_acc [0:15];
    reg signed [31:0] fc_s0_q, fc_s1_q;
    reg [1:0]         arg_best_c;
    reg signed [31:0] arg_best_v;
    reg signed [31:0] arg_second_v;
    reg [15:0]        cyc_cnt;

    reg signed [31:0] acc [0:15];
    reg signed [15:0] pool_sum [0:15];
    reg signed [7:0]  pool_max [0:15];
    reg signed [31:0] fc_logits [0:3];
    reg signed [31:0] fc_amp_acc;

    assign req_ready = (st == ST_IDLE);

    wire [5:0] rd_sidx = cur_start_lo + ld_cnt[5:0];
    assign ring_rd_en   = (st == ST_LOAD) && (ld_cnt < 7'd64);
    assign ring_rd_addr = {cur_ch_loc, rd_sidx};

    // Combinational 64-lane operand mux (strictly indexed, zero dynamic multiply)
    integer oc_i, j_i;
    always_comb begin
        for (oc_i = 0; oc_i < 64; oc_i = oc_i + 1) begin
            mac_a[oc_i] = 8'sd0;
            mac_b[oc_i] = 8'sd0;
        end

        case (st)
            ST_CONV1: begin
                if (t_idx < 5'd29) begin
                    // sub_idx=0 -> k=0..3; sub_idx=1 -> k=4..6 (j=3 zero)
                    for (oc_i = 0; oc_i < 8; oc_i = oc_i + 1) begin
                        for (j_i = 0; j_i < 4; j_i = j_i + 1) begin
                            automatic int k = (sub_idx[0] ? 4 : 0) + j_i;
                            if (k < 7) begin
                                // Group 2*oc_i -> ic=0 (tangent win_x)
                                mac_a[(2*oc_i)*4 + j_i]     = win_x[2*t_idx + k];
                                mac_b[(2*oc_i)*4 + j_i]     = W1[oc_i*14 + k];
                                // Group 2*oc_i+1 -> ic=1 (radial win_y)
                                mac_a[(2*oc_i + 1)*4 + j_i] = win_y[2*t_idx + k];
                                mac_b[(2*oc_i + 1)*4 + j_i] = W1[oc_i*14 + 7 + k];
                            end
                        end
                    end
                end
            end

            ST_CONV2: begin
                if (t_idx < 5'd13) begin
                    // sub_idx = 0..9 -> k = sub_idx >> 1 (0..4), ig = sub_idx[0] (0..1 -> ic=4*ig+j)
                    automatic int k  = sub_idx >> 1;
                    automatic int ig = sub_idx[0];
                    for (oc_i = 0; oc_i < 16; oc_i = oc_i + 1) begin
                        for (j_i = 0; j_i < 4; j_i = j_i + 1) begin
                            mac_a[oc_i*4 + j_i] = act1[ig*4 + j_i][2*t_idx + k];
                            mac_b[oc_i*4 + j_i] = W2[oc_i*40 + (ig*4 + j_i)*5 + k];
                        end
                    end
                end
            end

            ST_CONV3: begin
                if (t_idx < 5'd6) begin
                    // sub_idx = 0..11 -> k = sub_idx >> 2 (0..2), ig = sub_idx[1:0] (0..3 -> ic=4*ig+j)
                    automatic int k  = sub_idx >> 2;
                    automatic int ig = sub_idx[1:0];
                    for (oc_i = 0; oc_i < 16; oc_i = oc_i + 1) begin
                        for (j_i = 0; j_i < 4; j_i = j_i + 1) begin
                            mac_a[oc_i*4 + j_i] = act2[ig*4 + j_i][2*t_idx + k];
                            mac_b[oc_i*4 + j_i] = W3[oc_i*48 + (ig*4 + j_i)*3 + k];
                        end
                    end
                end
            end

            ST_FC: begin
                if (t_idx < 5'd5) begin
                    // 32 MACs in groups 0..7
                    for (oc_i = 0; oc_i < 32; oc_i = oc_i + 1) begin
                        mac_a[oc_i] = feat[oc_i];
                        if (t_idx < 5'd4)
                            mac_b[oc_i] = W_cls[t_idx*32 + oc_i];
                        else
                            mac_b[oc_i] = W_amp[oc_i];
                    end
                end
            end

            default: ;
        endcase
    end

    // Stage S (operand mux register) + Stage M (pure 8x8 multiplier -> 64 DSP48E2 / fast LUT)
    integer mi;
    always_ff @(posedge clk) begin
        for (mi = 0; mi < 64; mi = mi + 1) begin
            mac_a_q[mi] <= mac_a[mi];
            mac_b_q[mi] <= mac_b[mi];
            mac_p[mi]   <= mac_a_q[mi] * mac_b_q[mi];
        end
    end

    // Main sequential FSM + accumulator + argmax
    integer ai;
    always_ff @(posedge clk) begin
        if (rst) begin
            st             <= ST_IDLE;
            res_valid      <= 1'b0;
            res_class      <= 2'd0;
            res_conf       <= 3'd0;
            res_amp        <= 16'd0;
            res_logit0     <= 32'sd0;
            res_logit1     <= 32'sd0;
            res_logit2     <= 32'sd0;
            res_logit3     <= 32'sd0;
            res_cycles     <= 16'd0;
            cnt_inferences <= 32'd0;
            s_vld          <= 1'b0;
            s_last         <= 1'b0;
            s_t            <= 5'd0;
            s_st           <= ST_IDLE;
            pipe_vld       <= 1'b0;
            pipe_last      <= 1'b0;
            pipe_t         <= 5'd0;
            pipe_st        <= ST_IDLE;
            g_vld          <= 1'b0;
            g_last         <= 1'b0;
            g_t            <= 5'd0;
            g_st           <= ST_IDLE;
            wb_vld         <= 1'b0;
            wb_t           <= 5'd0;
            wb_st          <= ST_IDLE;
            arg_best_c     <= 2'd0;
            arg_best_v     <= 32'sd0;
            arg_second_v   <= 32'sd0;
            drain_cnt      <= 2'd0;
            cyc_cnt        <= 16'd0;
            ld_cnt         <= 7'd0;
            t_idx          <= 5'd0;
            sub_idx        <= 4'd0;
        end else begin
            res_valid <= 1'b0;
            if (st != ST_IDLE) cyc_cnt <= cyc_cnt + 16'd1;

            // Pipeline control propagation: Issue -> S(s_*) -> M(pipe_*) -> G(g_*) -> A/W(wb_*)
            s_vld     <= 1'b0;
            pipe_vld  <= s_vld;
            pipe_last <= s_last;
            pipe_t    <= s_t;
            pipe_st   <= s_st;
            g_vld     <= pipe_vld;
            g_last    <= pipe_last;
            g_t       <= pipe_t;
            g_st      <= pipe_st;
            wb_vld    <= 1'b0;

            // -----------------------------------------------------------------
            // Stage W: ReLU + Shift + Activation / FC Writeback (<=5 LUT levels)
            // -----------------------------------------------------------------
            if (wb_vld) begin
                case (wb_st)
                    ST_CONV1: begin
                        for (ai = 0; ai < 8; ai = ai + 1)
                            act1[ai][wb_t] <= relu_shift_i8(wb_acc[ai], cfg_shift1);
                    end
                    ST_CONV2: begin
                        for (ai = 0; ai < 16; ai = ai + 1)
                            act2[ai][wb_t] <= relu_shift_i8(wb_acc[ai], cfg_shift2);
                    end
                    ST_CONV3: begin
                        for (ai = 0; ai < 16; ai = ai + 1)
                            act3[ai][wb_t] <= relu_shift_i8(wb_acc[ai], cfg_shift3);
                    end
                    ST_FC: begin
                        if (wb_t < 5'd4)
                            fc_logits[wb_t[1:0]] <= b_cls[wb_t[1:0]] + fc_s0_q + fc_s1_q;
                        else
                            fc_amp_acc <= b_amp + fc_s0_q + fc_s1_q;
                    end
                    default: ;
                endcase
            end

            // -----------------------------------------------------------------
            // Stage A: Accumulator Update (consumes registered grp_sum_q)
            // -----------------------------------------------------------------
            if (g_vld) begin
                case (g_st)
                    ST_CONV1: begin
                        for (ai = 0; ai < 8; ai = ai + 1) begin
                            automatic logic signed [31:0] nxt =
                                acc[ai] +
                                $signed({{13{grp_sum_q[2*ai][18]}}, grp_sum_q[2*ai]}) +
                                $signed({{13{grp_sum_q[2*ai+1][18]}}, grp_sum_q[2*ai+1]});
                            if (g_last) begin
                                wb_acc[ai] <= nxt;
                                acc[ai]    <= b1[ai];
                            end else begin
                                acc[ai] <= nxt;
                            end
                        end
                        if (g_last) begin
                            wb_vld <= 1'b1;
                            wb_st  <= ST_CONV1;
                            wb_t   <= g_t;
                        end
                    end

                    ST_CONV2: begin
                        for (ai = 0; ai < 16; ai = ai + 1) begin
                            automatic logic signed [31:0] nxt =
                                acc[ai] + $signed({{13{grp_sum_q[ai][18]}}, grp_sum_q[ai]});
                            if (g_last) begin
                                wb_acc[ai] <= nxt;
                                acc[ai]    <= b2[ai];
                            end else begin
                                acc[ai] <= nxt;
                            end
                        end
                        if (g_last) begin
                            wb_vld <= 1'b1;
                            wb_st  <= ST_CONV2;
                            wb_t   <= g_t;
                        end
                    end

                    ST_CONV3: begin
                        for (ai = 0; ai < 16; ai = ai + 1) begin
                            automatic logic signed [31:0] nxt =
                                acc[ai] + $signed({{13{grp_sum_q[ai][18]}}, grp_sum_q[ai]});
                            if (g_last) begin
                                wb_acc[ai] <= nxt;
                                acc[ai]    <= b3[ai];
                            end else begin
                                acc[ai] <= nxt;
                            end
                        end
                        if (g_last) begin
                            wb_vld <= 1'b1;
                            wb_st  <= ST_CONV3;
                            wb_t   <= g_t;
                        end
                    end

                    ST_FC: begin
                        fc_s0_q <= $signed({{13{grp_sum_q[0][18]}}, grp_sum_q[0]}) +
                                   $signed({{13{grp_sum_q[1][18]}}, grp_sum_q[1]}) +
                                   $signed({{13{grp_sum_q[2][18]}}, grp_sum_q[2]}) +
                                   $signed({{13{grp_sum_q[3][18]}}, grp_sum_q[3]});
                        fc_s1_q <= $signed({{13{grp_sum_q[4][18]}}, grp_sum_q[4]}) +
                                   $signed({{13{grp_sum_q[5][18]}}, grp_sum_q[5]}) +
                                   $signed({{13{grp_sum_q[6][18]}}, grp_sum_q[6]}) +
                                   $signed({{13{grp_sum_q[7][18]}}, grp_sum_q[7]});
                        wb_vld  <= 1'b1;
                        wb_st   <= ST_FC;
                        wb_t    <= g_t;
                    end

                    default: ;
                endcase
            end

            // -----------------------------------------------------------------
            // FSM Issue Stage
            // -----------------------------------------------------------------
            case (st)
                ST_IDLE: begin
                    if (req_valid) begin
                        if (!npu_en) begin
                            // 1-cycle zero-overhead bypass (Phase 3 compatible)
                            res_valid  <= 1'b1;
                            res_class  <= 2'd0;
                            res_conf   <= 3'd0;
                            res_amp    <= 16'd0;
                            res_logit0 <= 32'sd0;
                            res_logit1 <= 32'sd0;
                            res_logit2 <= 32'sd0;
                            res_logit3 <= 32'sd0;
                            res_cycles <= 16'd1;
                        end else begin
                            cur_line     <= req_ch[CH_W-1];
                            cur_ch_loc   <= req_ch[CH_W-2:0];
                            cur_start_lo <= req_start_lo;
                            ld_cnt       <= 7'd0;
                            cyc_cnt      <= 16'd1;
                            st           <= ST_LOAD;
                        end
                    end
                end

                ST_LOAD: begin
                    // Cycle ld_cnt=0..63 issues URAM reads; cycle ld_cnt=1..64 captures
                    if (ld_cnt > 7'd0) begin
                        automatic logic [15:0] qv = cur_line ? ring_rd_q1 : ring_rd_q0;
                        win_x[ld_cnt - 7'd1] <= $signed(qv[7:0]);
                        win_y[ld_cnt - 7'd1] <= $signed(qv[15:8]);
                    end
                    if (ld_cnt == 7'd64) begin
                        for (ai = 0; ai < 8; ai = ai + 1) acc[ai] <= b1[ai];
                        t_idx   <= 5'd0;
                        sub_idx <= 4'd0;
                        st      <= ST_CONV1;
                    end else begin
                        ld_cnt <= ld_cnt + 7'd1;
                    end
                end

                ST_CONV1: begin
                    if (t_idx < 5'd29) begin
                        s_vld  <= 1'b1;
                        s_st   <= ST_CONV1;
                        s_t    <= t_idx;
                        s_last <= (sub_idx == 4'd1);
                        if (sub_idx == 4'd1) begin
                            sub_idx <= 4'd0;
                            t_idx   <= t_idx + 5'd1;
                        end else begin
                            sub_idx <= sub_idx + 4'd1;
                        end
                    end else if (drain_cnt < 2'd3) begin
                        drain_cnt <= drain_cnt + 2'd1;
                    end else begin
                        // 4 drain cycles completed (S -> M -> G -> A -> W), init Conv2
                        for (ai = 0; ai < 16; ai = ai + 1) acc[ai] <= b2[ai];
                        t_idx     <= 5'd0;
                        sub_idx   <= 4'd0;
                        drain_cnt <= 2'd0;
                        st        <= ST_CONV2;
                    end
                end

                ST_CONV2: begin
                    if (t_idx < 5'd13) begin
                        s_vld  <= 1'b1;
                        s_st   <= ST_CONV2;
                        s_t    <= t_idx;
                        s_last <= (sub_idx == 4'd9);
                        if (sub_idx == 4'd9) begin
                            sub_idx <= 4'd0;
                            t_idx   <= t_idx + 5'd1;
                        end else begin
                            sub_idx <= sub_idx + 4'd1;
                        end
                    end else if (drain_cnt < 2'd3) begin
                        drain_cnt <= drain_cnt + 2'd1;
                    end else begin
                        for (ai = 0; ai < 16; ai = ai + 1) acc[ai] <= b3[ai];
                        t_idx     <= 5'd0;
                        sub_idx   <= 4'd0;
                        drain_cnt <= 2'd0;
                        st        <= ST_CONV3;
                    end
                end

                ST_CONV3: begin
                    if (t_idx < 5'd6) begin
                        s_vld  <= 1'b1;
                        s_st   <= ST_CONV3;
                        s_t    <= t_idx;
                        s_last <= (sub_idx == 4'd11);
                        if (sub_idx == 4'd11) begin
                            sub_idx <= 4'd0;
                            t_idx   <= t_idx + 5'd1;
                        end else begin
                            sub_idx <= sub_idx + 4'd1;
                        end
                    end else if (drain_cnt < 2'd3) begin
                        drain_cnt <= drain_cnt + 2'd1;
                    end else begin
                        for (ai = 0; ai < 16; ai = ai + 1) begin
                            pool_sum[ai] <= 16'sd0;
                            pool_max[ai] <= 8'sd0;
                        end
                        t_idx     <= 5'd0;
                        drain_cnt <= 2'd0;
                        st        <= ST_POOL;
                    end
                end

                ST_POOL: begin
                    if (t_idx < 5'd6) begin
                        for (ai = 0; ai < 16; ai = ai + 1) begin
                            pool_sum[ai] <= pool_sum[ai] + $signed({{8{act3[ai][t_idx][7]}}, act3[ai][t_idx]});
                            if (t_idx == 5'd0 || (act3[ai][t_idx] > pool_max[ai]))
                                pool_max[ai] <= act3[ai][t_idx];
                        end
                        t_idx <= t_idx + 5'd1;
                    end else begin
                        // Compute GlobalAvgPool = min(127, (sum * 43) >> 8) and pack feat[0..31]
                        for (ai = 0; ai < 16; ai = ai + 1) begin
                            automatic logic signed [31:0] avg_v = ($signed({{16{pool_sum[ai][15]}}, pool_sum[ai]}) * 32'sd43) >>> 8;
                            feat[ai]      <= (avg_v > 32'sd127) ? 8'sd127 : avg_v[7:0];
                            feat[16 + ai] <= pool_max[ai];
                        end
                        t_idx <= 5'd0;
                        st    <= ST_FC;
                    end
                end

                ST_FC: begin
                    if (t_idx < 5'd5) begin
                        s_vld  <= 1'b1;
                        s_st   <= ST_FC;
                        s_t    <= t_idx;
                        s_last <= 1'b1;
                        t_idx  <= t_idx + 5'd1;
                    end else if (drain_cnt < 2'd3) begin
                        drain_cnt <= drain_cnt + 2'd1;
                    end else begin
                        drain_cnt <= 2'd0;
                        st        <= ST_ARGMAX;
                    end
                end

                ST_ARGMAX: begin
                    // Balanced 2-level top-2 tournament (breaks 21-level argmax+margin chain)
                    automatic logic               p01_gt = (fc_logits[1] > fc_logits[0]);
                    automatic logic [1:0]         hi01_c = p01_gt ? 2'd1 : 2'd0;
                    automatic logic signed [31:0] hi01_v = p01_gt ? fc_logits[1] : fc_logits[0];
                    automatic logic signed [31:0] lo01_v = p01_gt ? fc_logits[0] : fc_logits[1];

                    automatic logic               p23_gt = (fc_logits[3] > fc_logits[2]);
                    automatic logic [1:0]         hi23_c = p23_gt ? 2'd3 : 2'd2;
                    automatic logic signed [31:0] hi23_v = p23_gt ? fc_logits[3] : fc_logits[2];
                    automatic logic signed [31:0] lo23_v = p23_gt ? fc_logits[2] : fc_logits[3];

                    if (hi23_v > hi01_v) begin
                        arg_best_c   <= hi23_c;
                        arg_best_v   <= hi23_v;
                        arg_second_v <= (lo23_v > hi01_v) ? lo23_v : hi01_v;
                    end else begin
                        arg_best_c   <= hi01_c;
                        arg_best_v   <= hi01_v;
                        arg_second_v <= (hi23_v > lo01_v) ? hi23_v : lo01_v;
                    end
                    st <= ST_OUT;
                end

                ST_OUT: begin
                    automatic logic signed [31:0] margin = arg_best_v - arg_second_v;
                    automatic logic signed [31:0] conf_s = (margin <= 32'sd0) ? 32'sd0 : (margin >>> cfg_conf_shift);
                    automatic logic signed [31:0] amp_s  = (fc_amp_acc <= 32'sd0) ? 32'sd0 : (fc_amp_acc >>> cfg_shift_amp);

                    res_valid      <= 1'b1;
                    res_class      <= arg_best_c;
                    res_conf       <= (conf_s > 32'sd7) ? 3'd7 : conf_s[2:0];
                    res_amp        <= (amp_s > 32'sd65535) ? 16'd65535 : amp_s[15:0];
                    res_logit0     <= fc_logits[0];
                    res_logit1     <= fc_logits[1];
                    res_logit2     <= fc_logits[2];
                    res_logit3     <= fc_logits[3];
                    res_cycles     <= cyc_cnt;
                    cnt_inferences <= cnt_inferences + 32'd1;
                    st             <= ST_IDLE;
                end

                default: st <= ST_IDLE;
            endcase
        end
    end
endmodule
`default_nettype wire
