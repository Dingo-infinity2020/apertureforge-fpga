`timescale 1ns/1ps
module tb_i2c_register_write;
    reg clk=0, start=0;
    always #5 clk=~clk;
    wire scl_low, sda_low, busy, done;
    wire [3:0] error_code;
    tri1 scl, sda;
    reg ack_low=0;
    reg nack_data=0;
    integer accepted=0;
    assign scl=scl_low ? 1'b0 : 1'bz;
    assign sda=sda_low || ack_low ? 1'b0 : 1'bz;
    i2c_register_readonly #(.ENABLE_WRITE(1)) master (
        .clk, .reset(1'b0), .start, .register_address(8'h23),
        .scl_i(scl), .sda_i(sda), .scl_low, .sda_low, .busy, .done,
        .read_data(), .error_code, .observed_lines(), .state_debug(),
        .write_request(1'b1), .write_data(8'h80)
    );
    task automatic read_byte(input logic [7:0] expected, input logic ack);
        logic [7:0] value;
        for(int i=7;i>=0;i--) begin @(posedge scl); value[i]=sda; end
        if (value!==expected) $fatal(1,"Unexpected byte %h expected %h",value,expected);
        @(negedge scl); ack_low=ack;
        @(posedge scl); @(negedge scl); ack_low=0;
    endtask
    initial forever begin
        @(negedge sda);
        if(scl===1'b1) begin
            read_byte(8'he0,1);
            read_byte(8'h23,1);
            read_byte(8'h80,!nack_data);
            @(posedge scl);
            if (sda!==0) $fatal(1,"STOP must start with SDA low");
            @(posedge sda);
            if (scl!==1) $fatal(1,"Expected STOP after third byte");
            accepted++;
        end
    end
    task automatic transfer(input bit reject_data);
        @(negedge clk); nack_data=reject_data; start=1;
        @(negedge clk); start=0;
        wait(done); @(negedge clk);
        if (busy || scl_low || sda_low || error_code !== (reject_data ? 4'd4 : 4'd0))
            $fatal(1,"Write completion or idle line mismatch");
    endtask
    initial begin
        repeat (10) @(negedge clk);
        transfer(0); transfer(1);
        if(accepted!=2) $fatal(1,"Missing write transactions");
        $display("PASS write_ack=1 write_nack=1");
        $finish;
    end
    initial begin #3000000; $fatal(1,"Write test timed out"); end
endmodule
