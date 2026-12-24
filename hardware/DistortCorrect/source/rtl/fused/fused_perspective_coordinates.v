`ifndef FUSED_PERSPECTIVE_COORDINATES_V
`define FUSED_PERSPECTIVE_COORDINATES_V
`timescale 1ns/1ps
`default_nettype none
module fused_perspective_coordinates #(parameter WIDTH=1920,HEIGHT=1080,FOCAL=WIDTH*5/8)(
 input wire clk,rst_n,build,input wire signed [15:0] cos_q15,sin_q15,
 output wire building,output reg done,error,
 input wire [3:0] req,input wire [47:0] out_x,out_y,
 output wire [3:0] valid,in_bounds,output wire [127:0] x_q15,y_q15
);
 localparam IDLE=0,PREP=1,XDIV=2,YSET=3,YDIV=4,SAVE=5,NEXT=6;
 reg [2:0] state;
 reg signed [16:0] c,s;
 reg [10:0] x;
 reg signed [31:0] den_signed;
 reg [31:0] den;
 reg [63:0] dividend,quotient;
 reg [32:0] remainder;
 reg [5:0] count;
 reg negative;
 reg signed [63:0] xoffset;
 wire signed [31:0] dx2=$signed({1'b0,x,1'b0})-(WIDTH-1);
 wire signed [47:0] den_product=dx2*s;
 wire signed [47:0] centre_den=(2*FOCAL)*c;
 wire signed [63:0] xnumerator=$signed(dx2)*FOCAL;
 wire [32:0] shifted_rem={remainder[31:0],dividend[63]};
 wire subtract=shifted_rem>={1'b0,den};
 wire [32:0] next_rem=subtract ? shifted_rem-{1'b0,den} : shifted_rem;
 wire [63:0] next_quot={quotient[62:0],subtract};
 wire signed [63:0] source_x_q16=xoffset+((WIDTH-1)*64'sd32768);
 wire signed [63:0] source_x_q4=source_x_q16>>>12;
 // valid + unsigned vertical Q16 scale + unsigned horizontal Q4 coordinate.
 wire [35:0] table_word={source_x_q4>=0 && source_x_q4<(WIDTH<<4) && den_signed>0,
                         quotient[19:0],source_x_q4[14:0]};
 assign building=state!=IDLE;
 always @(posedge clk or negedge rst_n) begin
  if(!rst_n) begin
   state<=IDLE;done<=0;error<=0;c<=32768;s<=0;x<=0;
   den_signed<=0;den<=0;dividend<=0;quotient<=0;remainder<=0;
   count<=0;negative<=0;xoffset<=0;
  end else begin
   done<=0;
   case(state)
    IDLE:if(build) begin
     c<=cos_q15==32767 && sin_q15==0 ? 17'sd32768 : {cos_q15[15],cos_q15};
     s<={sin_q15[15],sin_q15};x<=0;error<=0;state<=PREP;
    end
    PREP:begin
     den_signed<=centre_den-den_product;den<=centre_den-den_product;
     dividend<=(xnumerator<0 ? -xnumerator : xnumerator)<<31;
     negative<=dx2<0;quotient<=0;remainder<=0;count<=63;state<=XDIV;
    end
    XDIV:begin
     dividend<={dividend[62:0],1'b0};remainder<=next_rem;quotient<=next_quot;
     if(count==0) begin xoffset<=negative ? -$signed(next_quot) : $signed(next_quot);state<=YSET;end
     else count<=count-1'b1;
    end
    YSET:begin dividend<=$unsigned(centre_den)<<16;quotient<=0;remainder<=0;count<=63;state<=YDIV;end
    YDIV:begin
     dividend<={dividend[62:0],1'b0};remainder<=next_rem;quotient<=next_quot;
     if(count==0) state<=SAVE;else count<=count-1'b1;
    end
    SAVE:begin if(den_signed<=0 || quotient>20'hfffff) error<=1;state<=NEXT;end
    NEXT:if(x==WIDTH-1) begin state<=IDLE;done<=1;end else begin x<=x+1'b1;state<=PREP;end
    default:begin error<=1;state<=IDLE;done<=1;end
   endcase
  end
 end
 wire [35:0] column[0:3];
 genvar bank;
 generate for(bank=0;bank<2;bank=bank+1) begin: tables
  // Exactly two synchronous RAM ports, no memory reset, no asynchronous read.
  reg [35:0] mem[0:2047];
  reg [35:0] qa,qb;
  always @(posedge clk) begin
   if(state==SAVE) mem[x]<=table_word;
   else if(req[bank*2]) qa<=mem[out_x[bank*24+:11]];
  end
  always @(posedge clk) begin
   if(req[bank*2+1]) qb<=mem[out_x[bank*24+12+:11]];
  end
  assign column[bank*2]=qa;
  assign column[bank*2+1]=qb;
 end endgenerate
 genvar lane;
 generate for(lane=0;lane<4;lane=lane+1) begin: projection
  reg v0,v1,v2,ok1,ok2;
  reg signed [12:0] dy0;
  reg signed [33:0] product;
  reg [14:0] x1,x2;
  reg signed [31:0] y2;
  always @(posedge clk or negedge rst_n) begin
   if(!rst_n) begin v0<=0;v1<=0;v2<=0;ok1<=0;ok2<=0;dy0<=0;product<=0;x1<=0;x2<=0;y2<=0;end
   else begin
    v0<=req[lane];
    dy0<=$signed({1'b0,out_y[lane*12+:12],1'b0})-(HEIGHT-1);
    v1<=v0;product<=dy0*$signed({1'b0,column[lane][34:15]});
    x1<=column[lane][14:0];ok1<=column[lane][35];
    v2<=v1;x2<=x1;ok2<=ok1;y2<=((HEIGHT-1)<<14)+(product>>>2);
   end
  end
  assign valid[lane]=v2;
  assign in_bounds[lane]=ok2;
  assign x_q15[lane*32+:32]={6'b0,x2,11'b0};
  assign y_q15[lane*32+:32]=y2;
 end endgenerate
endmodule
`default_nettype wire
`endif
