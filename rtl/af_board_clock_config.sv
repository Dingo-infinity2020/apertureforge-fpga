// The clock select is observed only. The two I2C pads drive 0 or release.
module af_board_clock_config (
    input wire SYS_CLK,
    input wire [2:0] ref_p, ref_n,
    input wire CLK_SEL,
    inout wire SI5338_SCL, SI5338_SDA
);
    wire [31:0] sys_count, window_id, delta0, delta1, delta2;
    af_refclk_observer observation (
        .SYS_CLK(SYS_CLK), .ref_p(ref_p), .ref_n(ref_n),
        .sys_count(sys_count), .window_id(window_id),
        .delta0(delta0), .delta1(delta1), .delta2(delta2)
    );

    wire scl_i, sda_i, scl_low, sda_low;
    IOBUF scl_buffer (.I(1'b0), .T(!scl_low), .O(scl_i), .IO(SI5338_SCL));
    IOBUF sda_buffer (.I(1'b0), .T(!sda_low), .O(sda_i), .IO(SI5338_SDA));

    wire [17:0] command;
    wire busy, done;
    wire [7:0] read_data;
    wire [3:0] error_code;
    wire [1:0] observed_lines;
    reg start = 0;
    reg write_request = 0;
    reg [7:0] write_data = 0;
    reg seen_toggle = 0;
    reg [7:0] register_address = 0;
    reg [15:0] completions = 0;
    (* ASYNC_REG = "TRUE", SHREG_EXTRACT = "NO" *) reg select_meta = 0, select_sync = 0;

    always @(posedge SYS_CLK) begin
        select_meta <= CLK_SEL;
        select_sync <= select_meta;
        start <= 0;
        if (!start && !busy && command[0] != seen_toggle) begin
            seen_toggle <= command[0];
            register_address <= command[8:1];
            write_request <= command[17];
            write_data <= command[16:9];
            start <= 1;
        end
        if (done) completions <= completions + 1'b1;
    end

    i2c_register_readonly #(.ENABLE_WRITE(1)) reader (
        .clk(SYS_CLK), .reset(1'b0), .start(start), .register_address(register_address),
        .scl_i(scl_i), .sda_i(sda_i), .scl_low(scl_low), .sda_low(sda_low),
        .busy(busy), .done(done), .read_data(read_data), .error_code(error_code),
        .observed_lines(observed_lines), .state_debug(), .write_request(write_request), .write_data(write_data)
    );

    wire [63:0] status = {23'b0, completions, register_address, read_data,
                         error_code, observed_lines, select_sync, seen_toggle, busy};
    af_clock_config_vio observe (
        .clk(SYS_CLK), .probe_in0(32'haf000004), .probe_in1(sys_count),
        .probe_in2(window_id), .probe_in3(delta0), .probe_in4(delta1),
        .probe_in5(delta2), .probe_in6(status), .probe_out0(command)
    );
endmodule
