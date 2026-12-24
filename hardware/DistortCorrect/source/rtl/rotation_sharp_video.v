`timescale 1ns/1ps
`default_nettype none
// Mild five-tap sharpening, after full-resolution rotation. No multipliers.
// Two raster-line delays preserve RGB and HS/VS/DE together. Border pixels
// bypass sharpening; correction is limited to +/-12 RGB888 levels.
module rotation_sharp_video #(parameter integer H_TOTAL=2200)(
 input wire clk,rst_n,enable,
 input wire vs_in,hs_in,de_in,input wire [15:0] pixel_in,
 output reg vs_out,hs_out,de_out,output reg [23:0] rgb_out
);
 wire [18:0] input_word={vs_in,hs_in,de_in,pixel_in};
 wire [18:0] middle,upper;
 rotation_raster_delay #(H_TOTAL) line1(clk,rst_n,input_word,middle);
 // Cascade consumes middle one clock later: subtract that clock from RAM delay.
 rotation_raster_delay #(H_TOTAL-1) line2(clk,rst_n,middle,upper);
 reg [18:0] bottom,mid1,mid2,up1,down1;
 reg en1,en2,frame_enable,vs_prev;
 function [23:0] expand;
  input reg [15:0] p;
  begin expand={p[15:11],p[15:13],p[10:5],p[10:9],p[4:0],p[4:2]};end
 endfunction
 function [7:0] luma;
  input reg [23:0] p;
  reg [9:0] sum;
  begin sum={2'b0,p[23:16]}+{1'b0,p[15:8],1'b0}+{2'b0,p[7:0]};luma=sum[9:2];end
 endfunction
 wire [23:0] center=expand(mid1[15:0]),west=expand(mid2[15:0]);
 wire [23:0] east=expand(middle[15:0]),north=expand(up1[15:0]),south=expand(down1[15:0]);
 reg [9:0] center4[0:3],neighbours[0:3];
 reg signed [10:0] detail[0:3];
 reg signed [5:0] correction[0:2];
 reg [23:0] c0,c1,c2;
 reg [2:0] sync0,sync1,sync2;
 reg use0,use1;
 integer i;
 function signed [5:0] limit_detail;
  input reg signed [10:0] d;
  reg signed [10:0] magnitude;
  begin
   magnitude=(d<0) ? -d : d;
   magnitude=(magnitude+11'sd4)>>>3;
   if(magnitude>12) magnitude=12;
   limit_detail=(d<0) ? -magnitude : magnitude;
  end
 endfunction
 function [7:0] saturate;
  input reg [7:0] c;input reg signed [5:0] amount;
  reg signed [9:0] result;
  begin
   result=$signed({2'b00,c})+amount;
   saturate=(result<0) ? 8'd0 : ((result>255) ? 8'd255 : result[7:0]);
  end
 endfunction
 always @(posedge clk or negedge rst_n) begin
  if(!rst_n) begin
   bottom<=0;mid1<=0;mid2<=0;up1<=0;down1<=0;
   en1<=0;en2<=0;frame_enable<=0;vs_prev<=0;
   c0<=0;c1<=0;c2<=0;sync0<=0;sync1<=0;sync2<=0;use0<=0;use1<=0;
   vs_out<=0;hs_out<=0;de_out<=0;rgb_out<=0;
   for(i=0;i<4;i=i+1) begin center4[i]<=0;neighbours[i]<=0;detail[i]<=0;end
   for(i=0;i<3;i=i+1) correction[i]<=0;
  end else begin
   bottom<=input_word;mid1<=middle;mid2<=mid1;up1<=upper;down1<=bottom;
   en1<=enable;en2<=en1;vs_prev<=mid1[18];
   if(mid1[18] && !vs_prev) frame_enable<=en2;
   c0<=center;sync0<=mid1[18:16];
   use0<=frame_enable && mid1[16] && mid2[16] && middle[16] && up1[16] && down1[16];
   for(i=0;i<3;i=i+1) begin
    center4[i]<={center[i*8 +:8],2'b00};
    neighbours[i]<={2'b00,west[i*8 +:8]}+{2'b00,east[i*8 +:8]}+
                   {2'b00,north[i*8 +:8]}+{2'b00,south[i*8 +:8]};
   end
   center4[3]<={luma(center),2'b00};
   neighbours[3]<={2'b00,luma(west)}+{2'b00,luma(east)}+{2'b00,luma(north)}+{2'b00,luma(south)};
   for(i=0;i<4;i=i+1) detail[i]<=$signed({1'b0,center4[i]})-$signed({1'b0,neighbours[i]});
   c1<=c0;sync1<=sync0;use1<=use0;
   for(i=0;i<3;i=i+1)
    correction[i]<=use1 && (detail[3]>=32 || detail[3]<=-32) ? limit_detail(detail[i]) : 6'sd0;
   c2<=c1;sync2<=sync1;
   for(i=0;i<3;i=i+1) rgb_out[i*8 +:8]<=saturate(c2[i*8 +:8],correction[i]);
   {vs_out,hs_out,de_out}<=sync2;
  end
 end
endmodule

// Prefetch the NEXT ring address so inferred RAM never reads and writes
// the same address. The extra output register makes the delay exactly H.
// RAM contents need no reset; the fill counter hides unwritten words.
module rotation_raster_delay #(parameter integer H=2200)(
 input wire clk,rst_n,input wire [18:0] din,output reg [18:0] dout
);
 localparam integer A=$clog2(H);
 reg [18:0] memory[0:H-1];
 reg [A-1:0] pointer;
 wire [A-1:0] next_pointer=(pointer==H-1) ? {A{1'b0}} : pointer+1'b1;
 reg [18:0] prefetch;
 reg [A:0] filled;
 always @(posedge clk) begin
  if(rst_n) begin memory[pointer]<=din;prefetch<=memory[next_pointer];end
 end
 always @(posedge clk or negedge rst_n) begin
  if(!rst_n) begin pointer<=0;filled<=0;dout<=0;end
  else begin
   pointer<=next_pointer;
   if(filled<H) filled<=filled+1'b1;
   dout<=filled>=H ? prefetch : 19'd0;
  end
 end
endmodule
`default_nettype wire
