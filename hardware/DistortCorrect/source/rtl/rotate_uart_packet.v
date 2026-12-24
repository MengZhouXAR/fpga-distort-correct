`timescale 1ns/1ps
module rotation_uart_packet #(parameter integer TIMEOUT_CYCLES=54000) (
    input wire clk,rst_n,
    input wire [7:0] byte_data,
    input wire byte_valid,frame_error,
    output reg signed [15:0] cos_q15,sin_q15,
    output reg [1:0] command,
    output reg coeff_valid,packet_error
);
    // The host supplies matched unit-circle Q15 coefficients for any rotation.
    // Signed 17-bit absolute value also handles sin(-90) == -32768.
    reg [2:0] index;
    reg [31:0] age;
    reg [7:0] checksum;
    reg command_ok;
    reg [1:0] pending_command;
    reg signed [15:0] pending_cos,pending_sin;
    wire signed [16:0] pending_s={pending_sin[15],pending_sin};
    wire signed [16:0] pending_abs_s=pending_s<0 ? -pending_s : pending_s;
    wire [7:0] sum_next=checksum+byte_data;
    always @(posedge clk or negedge rst_n) begin
        if(!rst_n) begin
            index<=0;age<=0;checksum<=0;command_ok<=0;
            pending_cos<=0;pending_sin<=0;command<=1;pending_command<=1;
            cos_q15<=32767;sin_q15<=0;coeff_valid<=0;packet_error<=0;
        end else begin
            coeff_valid<=0;packet_error<=0;
            if(frame_error) begin index<=0;age<=0;packet_error<=1;end
            else if(byte_valid) begin
                age<=0;
                case(index)
                    0: if(byte_data==8'hA5) begin index<=1;checksum<=8'hA5;end
                    1: if(byte_data==8'h5A) begin index<=2;checksum<=8'hFF;end
                       else if(byte_data!=8'hA5) index<=0;
                    2: begin command_ok<=byte_data>=1 && byte_data<=3;pending_command<=byte_data[1:0];checksum<=sum_next;index<=3;end
                    3: begin pending_cos[7:0]<=byte_data;checksum<=sum_next;index<=4;end
                    4: begin pending_cos[15:8]<=byte_data;checksum<=sum_next;index<=5;end
                    5: begin pending_sin[7:0]<=byte_data;checksum<=sum_next;index<=6;end
                    6: begin pending_sin[15:8]<=byte_data;checksum<=sum_next;index<=7;end
                    7: begin
                        index<=0;
                        if(command_ok && sum_next==0 &&
                           (pending_command!=2 || (pending_cos>=16'sd28378 && pending_abs_s<=17'sd16384))) begin
                            command<=pending_command;cos_q15<=pending_cos;sin_q15<=pending_sin;coeff_valid<=1;
                        end else packet_error<=1;
                    end
                endcase
            end else if(index!=0) begin
                if(age>=TIMEOUT_CYCLES-1) begin index<=0;age<=0;packet_error<=1;end
                else age<=age+1'b1;
            end
        end
    end
endmodule
