`timescale 1ns/1ps
module rotation_uart_rx #(parameter integer BIT_CYCLES=235) (
    input wire clk,rst_n,rx,
    output reg [7:0] data,
    output reg valid,frame_error
);
    (* ASYNC_REG="TRUE" *) reg rx_meta,rx_sync;
    reg [1:0] state;
    reg [15:0] count;
    reg [2:0] bit_index;
    reg [7:0] shift;
    localparam IDLE=0,START=1,DATA=2,STOP=3;
    always @(posedge clk or negedge rst_n) begin
        if(!rst_n) begin rx_meta<=1;rx_sync<=1;end
        else begin rx_meta<=rx;rx_sync<=rx_meta;end
    end
    always @(posedge clk or negedge rst_n) begin
        if(!rst_n) begin
            state<=IDLE;count<=0;bit_index<=0;shift<=0;
            data<=0;valid<=0;frame_error<=0;
        end else begin
            valid<=0;frame_error<=0;
            case(state)
                IDLE: if(!rx_sync) begin state<=START;count<=BIT_CYCLES/2-1;end
                START: if(count!=0) count<=count-1'b1;
                    else if(rx_sync) state<=IDLE;
                    else begin state<=DATA;count<=BIT_CYCLES-1;bit_index<=0;end
                DATA: if(count!=0) count<=count-1'b1;
                    else begin
                        shift[bit_index]<=rx_sync;count<=BIT_CYCLES-1;
                        if(bit_index==7) state<=STOP;
                        else bit_index<=bit_index+1'b1;
                    end
                STOP: if(count!=0) count<=count-1'b1;
                    else begin
                        state<=IDLE;
                        if(rx_sync) begin data<=shift;valid<=1;end
                        else frame_error<=1;
                    end
            endcase
        end
    end
endmodule
