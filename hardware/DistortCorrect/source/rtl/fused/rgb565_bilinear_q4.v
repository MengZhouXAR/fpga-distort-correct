`timescale 1ns/1ps
// Four neighbours, 16 fractional steps per axis, one output per clock.
// Keep horizontal fractional bits; round only once after the vertical lerp.
// Seven clocks: horizontal 3 + vertical 3 + RGB565 rounding 1.
module rgb565_bilinear_q4(
 input wire clk,rst_n,in_valid,
 input wire [15:0] p00,p10,p01,p11,
 input wire [3:0] fx,fy,
 output reg out_valid,
 output reg [15:0] out_pixel
);
 wire [8:0] rt,rb,bt,bb;
 wire [9:0] gt,gb;
 wire [12:0] rq,bq;
 wire [13:0] gq;
 reg [3:0] fy0,fy1,fy2;
 reg [5:0] valid_pipe;
 rgb565_lerp_q4_pipe #(5) hr0(clk,rst_n,p00[15:11],p10[15:11],fx,rt);
 rgb565_lerp_q4_pipe #(5) hr1(clk,rst_n,p01[15:11],p11[15:11],fx,rb);
 rgb565_lerp_q4_pipe #(6) hg0(clk,rst_n,p00[10:5],p10[10:5],fx,gt);
 rgb565_lerp_q4_pipe #(6) hg1(clk,rst_n,p01[10:5],p11[10:5],fx,gb);
 rgb565_lerp_q4_pipe #(5) hb0(clk,rst_n,p00[4:0],p10[4:0],fx,bt);
 rgb565_lerp_q4_pipe #(5) hb1(clk,rst_n,p01[4:0],p11[4:0],fx,bb);
 rgb565_lerp_q4_pipe #(9) vr(clk,rst_n,rt,rb,fy2,rq);
 rgb565_lerp_q4_pipe #(10) vg(clk,rst_n,gt,gb,fy2,gq);
 rgb565_lerp_q4_pipe #(9) vb(clk,rst_n,bt,bb,fy2,bq);
 wire [13:0] r_round={1'b0,rq}+14'd128;
 wire [14:0] g_round={1'b0,gq}+15'd128;
 wire [13:0] b_round={1'b0,bq}+14'd128;
 always @(posedge clk or negedge rst_n) begin
  if(!rst_n) begin
   fy0<=0;fy1<=0;fy2<=0;valid_pipe<=0;out_valid<=0;out_pixel<=0;
  end else begin
   fy0<=fy;fy1<=fy0;fy2<=fy1;
   valid_pipe<={valid_pipe[4:0],in_valid};out_valid<=valid_pipe[5];
   out_pixel<={r_round[12:8],g_round[13:8],b_round[12:8]};
  end
 end
endmodule

// All products are at most signed 11x5, suitable for small APM operations.
module rgb565_lerp_q4_pipe #(parameter integer WIDTH=5)(
 input wire clk,rst_n,
 input wire [WIDTH-1:0] a,b,
 input wire [3:0] weight,
 output reg [WIDTH+3:0] result
);
 reg signed [WIDTH:0] delta_q;
 reg signed [4:0] weight_q;
 reg signed [WIDTH+5:0] product_q;
 reg [WIDTH-1:0] base0,base1;
 always @(posedge clk or negedge rst_n) begin
  if(!rst_n) begin
   delta_q<=0;weight_q<=0;product_q<=0;base0<=0;base1<=0;result<=0;
  end else begin
   delta_q<=$signed({1'b0,b})-$signed({1'b0,a});
   weight_q<=$signed({1'b0,weight});base0<=a;
   product_q<=delta_q*weight_q;base1<=base0;
   result<=$signed({2'b00,base1,4'b0000})+product_q;
  end
 end
endmodule
