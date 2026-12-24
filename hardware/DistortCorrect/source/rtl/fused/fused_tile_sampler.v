`timescale 1ns/1ps
`default_nettype none
// 256x64 or 128x128 source pixels, 32 KiB total. Four parity banks provide all four
// neighbours per clock WITHOUT four copies of the source cache.
module fused_tile_sampler # (parameter WIDTH=1920,HEIGHT=1080,INDEX_WIDTH=9)(
 input wire clk,rst_n,fill_valid,input wire [9:0] fill_addr,input wire [255:0] fill_data,
 input wire wide_layout,
 input wire sample_valid,input wire [INDEX_WIDTH-1:0] sample_index,
 input wire in_bounds,input wire [10:0] src_x,src_y,input wire [11:0] bx,by,
 input wire [3:0] fx,fy,
 output wire out_valid,output wire [INDEX_WIDTH-1:0] out_index,output wire [15:0] out_pixel);
 // Explicit 512x128 parity banks: no replicated sampling read ports.
 // Layout selects a stride of 16 beats x 64 rows or 8 beats x 128 rows.
 reg [127:0] bank0[0:511],bank1[0:511],bank2[0:511],bank3[0:511];
 wire [8:0] fill_slot=wide_layout ? {fill_addr[9:5],fill_addr[3:0]} : {fill_addr[9:4],fill_addr[2:0]};
 wire fill_odd=wide_layout ? fill_addr[4] : fill_addr[3];
 wire [127:0] evens={fill_data[239:224],fill_data[207:192],fill_data[175:160],fill_data[143:128],
                    fill_data[111:96],fill_data[79:64],fill_data[47:32],fill_data[15:0]};
 wire [127:0] odds ={fill_data[255:240],fill_data[223:208],fill_data[191:176],fill_data[159:144],
                    fill_data[127:112],fill_data[95:80],fill_data[63:48],fill_data[31:16]};
 wire [7:0] lx=in_bounds ? src_x-bx : 8'd0;
 wire [6:0] ly=in_bounds ? src_y-by : 7'd0;
 wire [7:0] xe={1'b0,lx[7:1]}+lx[0],xo={1'b0,lx[7:1]};
 wire [6:0] ye={1'b0,ly[6:1]}+ly[0],yo={1'b0,ly[6:1]};
 wire [9:0] a0=(ye<<(wide_layout ? 4 : 3))+(xe>>3),a1=(ye<<(wide_layout ? 4 : 3))+(xo>>3);
 wire [9:0] a2=(yo<<(wide_layout ? 4 : 3))+(xe>>3),a3=(yo<<(wide_layout ? 4 : 3))+(xo>>3);
 wire cache_read_ok=!(a0[9]||a1[9]||a2[9]||a3[9]);
 reg [127:0] q0,q1,q2,q3;
 reg [2:0] le,lo;
 reg [1:0] parity;
 reg valid_q,inside_q,edge_x,edge_y;
 reg [3:0] fx_q,fy_q;
 reg [INDEX_WIDTH-1:0] index_q,indices[0:8];
 reg [8:0] inside_pipe;
 wire [15:0] raw_v0=q0[le*16+:16],raw_v1=q1[lo*16+:16],raw_v2=q2[le*16+:16],raw_v3=q3[lo*16+:16];
 // Split wide word selection from parity and source-edge handling.
 // This adds latency, not transactions or a cache replica.
 reg [15:0] v0,v1,v2,v3;
 reg [1:0] parity_m;
 reg edge_x_m,edge_y_m,inside_m,valid_m;
 reg [3:0] fx_m,fy_m;
 always @(posedge clk or negedge rst_n)begin
  if(!rst_n)begin
   v0<=0;v1<=0;v2<=0;v3<=0;parity_m<=0;
   edge_x_m<=0;edge_y_m<=0;inside_m<=0;valid_m<=0;fx_m<=0;fy_m<=0;
  end else begin
   v0<=raw_v0;v1<=raw_v1;v2<=raw_v2;v3<=raw_v3;parity_m<=parity;
   edge_x_m<=edge_x;edge_y_m<=edge_y;inside_m<=inside_q;valid_m<=valid_q;
   fx_m<=fx_q;fy_m<=fy_q;
  end
 end
 reg [15:0] p00,p10,p01,p11;
 always @* begin
  case(parity_m)
   0: begin p00=v0;p10=v1;p01=v2;p11=v3;end
   1: begin p00=v1;p10=v0;p01=v3;p11=v2;end
   2: begin p00=v2;p10=v3;p01=v0;p11=v1;end
   3: begin p00=v3;p10=v2;p01=v1;p11=v0;end
   default: begin p00=0;p10=0;p01=0;p11=0;end
  endcase
  if(edge_x_m) begin p10=p00;p11=p01;end
  if(edge_y_m) begin p01=p00;p11=p10;end
  if(!inside_m) begin p00=0;p10=0;p01=0;p11=0;end
 end
 // Split the physical RAM -> pixel mux -> lerp/APM path. Preserve the
 // four neighbours, fractions and valid together; throughput is still 1/clk.
 reg [15:0] p00_q,p10_q,p01_q,p11_q;
 reg [3:0] fx_filter_q,fy_filter_q;
 reg filter_valid_q;
 always @(posedge clk or negedge rst_n) begin
  if(!rst_n) begin
   p00_q<=0;p10_q<=0;p01_q<=0;p11_q<=0;
   fx_filter_q<=0;fy_filter_q<=0;filter_valid_q<=0;
  end else begin
   p00_q<=p00;p10_q<=p10;p01_q<=p01;p11_q<=p11;
   fx_filter_q<=fx_m;fy_filter_q<=fy_m;filter_valid_q<=valid_m;
  end
 end
 wire [15:0] interpolated;
 rgb565_bilinear_q4 filter(clk,rst_n,filter_valid_q,p00_q,p10_q,p01_q,p11_q,fx_filter_q,fy_filter_q,out_valid,interpolated);
 assign out_index=indices[8];
 assign out_pixel=inside_pipe[8] ? interpolated : 16'd0;
 integer i;
 always @(posedge clk) begin
  if(fill_valid) begin
   if(!fill_odd) begin bank0[fill_slot]<=evens;bank1[fill_slot]<=odds;end
   else begin bank2[fill_slot]<=evens;bank3[fill_slot]<=odds;end
  end
  if(sample_valid) begin
   if(cache_read_ok) begin q0<=bank0[a0[8:0]];q1<=bank1[a1[8:0]];q2<=bank2[a2[8:0]];q3<=bank3[a3[8:0]];end
   else begin q0<=0;q1<=0;q2<=0;q3<=0;end
  end
 end
 always @(posedge clk or negedge rst_n) begin
  if(!rst_n) begin
   le<=0;lo<=0;parity<=0;valid_q<=0;inside_q<=0;edge_x<=0;edge_y<=0;fx_q<=0;fy_q<=0;index_q<=0;
   inside_pipe<=0;for(i=0;i<9;i=i+1) indices[i]<=0;
  end else begin
   valid_q<=sample_valid;inside_q<=in_bounds;le<=xe[2:0];lo<=xo[2:0];parity<={ly[0],lx[0]};
   edge_x<=src_x==WIDTH-1;edge_y<=src_y==HEIGHT-1;fx_q<=fx;fy_q<=fy;index_q<=sample_index;
   inside_pipe<={inside_pipe[7:0],inside_q};indices[0]<=index_q;
   for(i=1;i<9;i=i+1) indices[i]<=indices[i-1];
  end
 end
endmodule
`default_nettype wire
