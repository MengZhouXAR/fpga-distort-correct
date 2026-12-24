`timescale 1ns/1ps
`ifndef BW_MODE_PACKET_V
`define BW_MODE_PACKET_V
// Additional command only: A5 5A 04 mode 00 00 00 checksum.
// All 8 bytes must sum to zero modulo 256. Old angle packets are untouched.
module image_mode_packet #(parameter TIMEOUT=270000)(
 input wire clk,rst_n,input wire [7:0] byte_data,
 input wire byte_valid,frame_error,
 output reg enabled,output reg mode_valid,packet_error,output reg [2:0] selected_mode);
 reg [2:0] position;
 reg [7:0] checksum,opcode,mode;
 reg reserved_bad;
 reg [18:0] timer;
 always @(posedge clk or negedge rst_n) begin
  if(!rst_n)begin enabled<=0;selected_mode<=0;mode_valid<=0;packet_error<=0;
   position<=0;checksum<=0;opcode<=0;mode<=0;reserved_bad<=0;timer<=0;end
  else begin
   mode_valid<=0;packet_error<=0;
   if(frame_error || (position!=0 && !byte_valid && timer==TIMEOUT-1))begin
    position<=0;timer<=0;packet_error<=1;
   end else if(byte_valid)begin
    timer<=0;
    case(position)
     0:if(byte_data==8'hA5)begin position<=1;checksum<=byte_data;end
     1:if(byte_data==8'h5A)begin position<=2;checksum<=checksum+byte_data;end
       else if(byte_data!=8'hA5)position<=0;
     2:begin opcode<=byte_data;checksum<=checksum+byte_data;position<=3;reserved_bad<=0;end
     3:begin mode<=byte_data;checksum<=checksum+byte_data;position<=4;end
     4,5,6:begin reserved_bad<=reserved_bad||(byte_data!=0);checksum<=checksum+byte_data;position<=position+1'b1;end
     7:begin
      position<=0;
      if(opcode==4)begin
       if((checksum+byte_data)==8'd0 && !reserved_bad && mode<=4)begin
        enabled<=mode!=0;selected_mode<=mode[2:0];mode_valid<=1;
       end else packet_error<=1;
      end
     end
    endcase
   end else if(position!=0)timer<=timer+1'b1;
  end
 end
endmodule
// Backward-compatible two-state client interface.
module bw_mode_packet #(parameter TIMEOUT=270000)(
 input wire clk,rst_n,input wire [7:0] byte_data,input wire byte_valid,frame_error,
 output wire enabled,mode_valid,packet_error);
 image_mode_packet #(.TIMEOUT(TIMEOUT)) core(clk,rst_n,byte_data,byte_valid,frame_error,
  enabled,mode_valid,packet_error,);
endmodule
`endif
