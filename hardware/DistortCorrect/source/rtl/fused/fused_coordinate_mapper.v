`timescale 1ns/1ps
`default_nettype none
// Inverse rotation/perspective gives a Q15 point in the RECTIFIED plane.
// Interpolate the inverse lens map at that fractional point, then sample RGB
// only once. Coordinate interpolation does not filter image pixels.
module fused_coordinate_mapper #(
 parameter WIDTH=1920,HEIGHT=1080,
 parameter BANK0_FILE="source/rtl/fused/wide_bank0.hex",
 parameter BANK1_FILE="source/rtl/fused/wide_bank1.hex",
 parameter BANK2_FILE="source/rtl/fused/wide_bank2.hex",
 parameter BANK3_FILE="source/rtl/fused/wide_bank3.hex"
)(input wire clk,rst_n,in_valid,in_inside,distortion_enable,
 input wire signed [31:0] x_q15,y_q15,
 output reg out_valid,out_inside,
 output reg [10:0] src_x,src_y,output reg [3:0] fx,fy);
 wire domain_ok=in_inside && x_q15>=0 && x_q15<(WIDTH<<15) &&
                                      y_q15>=0 && y_q15<(HEIGHT<<15);
 wire rom_valid;
 wire [143:0] cell_data;
 sparse_map_grid32_rom #(.BANK0_FILE(BANK0_FILE),.BANK1_FILE(BANK1_FILE),
  .BANK2_FILE(BANK2_FILE),.BANK3_FILE(BANK3_FILE)) map_rom(
  .clk(clk),.en(in_valid && domain_ok && distortion_enable && rst_n),
  .cell_x(x_q15[25:20]),.cell_y(y_q15[25:20]),
  .valid(rom_valid),.cell_data(cell_data));
 function signed [18:0] decode;
  input reg [16:0] raw;
  begin decode=raw>=17'd131040 ? $signed({2'b11,raw}) : $signed({2'b00,raw});end
 endfunction
 reg [10:0] wx,wy0,wy1,wy2,wy3;
 wire signed [18:0] hx0,hx1,hy0,hy1,mx,my;
 fused_coord_lerp hx_top(clk,rst_n,decode(cell_data[16:0]),decode(cell_data[52:36]),wx,hx0);
 fused_coord_lerp hx_bot(clk,rst_n,decode(cell_data[88:72]),decode(cell_data[124:108]),wx,hx1);
 fused_coord_lerp hy_top(clk,rst_n,decode(cell_data[33:17]),decode(cell_data[69:53]),wx,hy0);
 fused_coord_lerp hy_bot(clk,rst_n,decode(cell_data[105:89]),decode(cell_data[141:125]),wx,hy1);
 fused_coord_lerp vx(clk,rst_n,hx0,hx1,wy3,mx);
 fused_coord_lerp vy(clk,rst_n,hy0,hy1,wy3,my);
 reg [6:0] de_pipe,inside_pipe,enable_pipe;
 reg [5:0] map_pipe;
 reg signed [18:0] bypass_x[0:6],bypass_y[0:6];
 wire nodes_ok=rom_valid && cell_data[34] && cell_data[70] && cell_data[106] && cell_data[142];
 wire signed [18:0] final_x=enable_pipe[6] ? mx : bypass_x[6];
 wire signed [18:0] final_y=enable_pipe[6] ? my : bypass_y[6];
 wire final_ok=inside_pipe[6] && (!enable_pipe[6] || map_pipe[5]) &&
  final_x>=0 && final_y>=0 && final_x<(WIDTH<<6) && final_y<(HEIGHT<<6);
 integer i;
 always @(posedge clk or negedge rst_n) begin
  if(!rst_n) begin
   wx<=0;wy0<=0;wy1<=0;wy2<=0;wy3<=0;
   de_pipe<=0;inside_pipe<=0;enable_pipe<=0;map_pipe<=0;
   out_valid<=0;out_inside<=0;src_x<=0;src_y<=0;fx<=0;fy<=0;
   for(i=0;i<7;i=i+1) begin bypass_x[i]<=0;bypass_y[i]<=0;end
  end else begin
   wx<=x_q15[19:9];wy0<=y_q15[19:9];wy1<=wy0;wy2<=wy1;wy3<=wy2;
   de_pipe<={de_pipe[5:0],in_valid};inside_pipe<={inside_pipe[5:0],domain_ok};
   enable_pipe<={enable_pipe[5:0],distortion_enable};map_pipe<={map_pipe[4:0],nodes_ok};
   bypass_x[0]<=x_q15>>>9;bypass_y[0]<=y_q15>>>9;
   for(i=1;i<7;i=i+1) begin bypass_x[i]<=bypass_x[i-1];bypass_y[i]<=bypass_y[i-1];end
   out_valid<=de_pipe[6];out_inside<=final_ok;
   src_x<=final_ok ? final_x[16:6] : 11'd0;
   src_y<=final_ok ? final_y[16:6] : 11'd0;
   fx<=final_ok && final_x[16:6]!=WIDTH-1 ? final_x[5:2] : 4'd0;
   fy<=final_ok && final_y[16:6]!=HEIGHT-1 ? final_y[5:2] : 4'd0;
  end
 end
endmodule

// Preserve Q6 at each lerp; 11 weight bits retain rotated subpixel position.
// Separate subtract, multiply and add stages for DDR-clock timing.
module fused_coord_lerp(input wire clk,rst_n,
 input wire signed [18:0] a,b,input wire [10:0] weight,
 output reg signed [18:0] result);
 reg signed [19:0] delta;
 reg signed [11:0] w;
 reg signed [31:0] product;
 reg signed [18:0] base0,base1;
 always @(posedge clk or negedge rst_n) begin
  if(!rst_n) begin delta<=0;w<=0;product<=0;base0<=0;base1<=0;result<=0;end
  else begin
   delta<=$signed({b[18],b})-$signed({a[18],a});w<=$signed({1'b0,weight});base0<=a;
   product<=delta*w;base1<=base0;
   result<=$signed({{13{base1[18]}},base1})+(product>>>11);
  end
 end
endmodule
`default_nettype wire
