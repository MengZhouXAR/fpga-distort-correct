`timescale 1ns/1ps
`default_nettype none
// Full-resolution composed inverse transform: rotation -> wide lens map ->
// ONE RGB565 bilinear sample. 1024-pixel tiles; 32 KiB source cache.
// 128x8 tiles near horizontal, 64x16 otherwise. Both layouts share the RAM.
// Wider complete DDR bursts amortize controller/row-activation latency.
// Every valid mapped pixel contributes to the source bounding box, including
// its right/bottom interpolation neighbour. Nonlinear maps need this scan;
// an affine four-corner estimate is not sufficient.
module fused_frame_renderer # (parameter WIDTH=1920,HEIGHT=1080,ADDR_WIDTH=28, FIRST_ROW=0, END_ROW=HEIGHT, PIPELINED_PERSPECTIVE=0, INTERLEAVE=0, LANE_INDEX=0, LANES=4)(
 input wire clk,rst_n,start,distortion_enable,
 input wire signed [15:0] cos_q15,sin_q15,
 input wire [ADDR_WIDTH-1:0] dst_base,
 output wire busy,output reg done,error,
 output wire rd_req,input wire rd_ready,output wire [ADDR_WIDTH-1:0] rd_addr,
 output wire [3:0] rd_len,input wire rd_valid,input wire [255:0] rd_data,input wire rd_done,
 output wire wr_req,input wire wr_ready,output wire [ADDR_WIDTH-1:0] wr_addr,
 output wire [3:0] wr_len,output reg [255:0] wr_data,input wire wr_take,wr_done,
 output reg [31:0] frame_cycles,
 // Perspective service runs in clk domain. One outstanding request, in order.
 // Response is a Q15 point in the RECTIFIED plane (before lens map).
 // select/coefficients must describe one frame; select is latched at start.
 input wire perspective_select,output wire perspective_req_valid,
 input wire perspective_req_ready,output wire [11:0] perspective_out_x,perspective_out_y,
 input wire perspective_rsp_valid,output wire perspective_rsp_ready,
 input wire perspective_inside,input wire signed [31:0] perspective_x_q15,perspective_y_q15
);
 localparam IDLE=0,ORIGIN=1,TILE=2,MAP_DRAIN=3,READ_REQ=4,READ_WAIT=5,
  MAP=6,SAMPLE=7,SAMPLE_DRAIN=8,WRITE_PREP=9,WRITE_REQ=10,WRITE_WAIT=11,
  NEXT_TILE=12,FINISH=13,BOX=14,COORD_PREFETCH=15,P_WAIT=16,ORIGIN_SUM=17;
 reg [4:0] state;
 reg signed [16:0] c,s;
 reg lens_enable,use_perspective;
 reg [ADDR_WIDTH-1:0] destination;
 reg [11:0] tx,ty;
 reg [5:0] tile_h;
 reg [11:0] total_pixels,issued,mapped;
 reg [6:0] map_x;
 reg wide_tile;
 wire wide_select=(WIDTH%128==0) && sin_q15>=-8192 && sin_q15<=8192 && !perspective_select;
 wire [11:0] first_y=INTERLEAVE ? (LANE_INDEX<<(wide_select ? 3 : 4)) : FIRST_ROW;
 wire [11:0] row_advance=INTERLEAVE ? (tile_h*LANES) : tile_h;
 wire [7:0] tile_width=wide_tile ? 8'd128 : 8'd64;
 reg [5:0] map_y;
 reg signed [31:0] row_origin_x,row_origin_y,tile_xq,tile_yq;
 reg signed [31:0] scan_x,scan_y,scan_row_x,scan_row_y;
 wire signed [31:0] cw={{15{c[16]}},c},sw={{15{s[16]}},s};
 reg any_pixel;
 reg [11:0] minx,maxx,miny,maxy,bx,by,bottom;
 reg [4:0] cols,col,read_n;
 reg [11:0] read_y;
 reg [9:0] cache_ptr;
 reg [30:0] coordinates[0:1023]; // in_bounds,y,x,fy,fx
 reg [30:0] coord_q;
 reg coord_valid;
 reg [9:0] coord_index;
 reg [11:0] sample_issue;
 reg [5:0] write_row;
 reg [2:0] write_beat;
 reg [255:0] pack;
 // The tile result is logically 1024 RGB565 samples.  Keeping it as one
 // 256-bit RAM makes PDS replicate narrow DRM primitives for partial writes.
 // Sixteen 16-bit banks are independently written by sample index and read
 // in parallel for each 256-bit DDR burst; the small banks stay in LUTRAM.
 (* syn_ramstyle="lut_ram" *) reg [15:0] result_bank0[0:63];
 (* syn_ramstyle="lut_ram" *) reg [15:0] result_bank1[0:63];
 (* syn_ramstyle="lut_ram" *) reg [15:0] result_bank2[0:63];
 (* syn_ramstyle="lut_ram" *) reg [15:0] result_bank3[0:63];
 (* syn_ramstyle="lut_ram" *) reg [15:0] result_bank4[0:63];
 (* syn_ramstyle="lut_ram" *) reg [15:0] result_bank5[0:63];
 (* syn_ramstyle="lut_ram" *) reg [15:0] result_bank6[0:63];
 (* syn_ramstyle="lut_ram" *) reg [15:0] result_bank7[0:63];
 (* syn_ramstyle="lut_ram" *) reg [15:0] result_bank8[0:63];
 (* syn_ramstyle="lut_ram" *) reg [15:0] result_bank9[0:63];
 (* syn_ramstyle="lut_ram" *) reg [15:0] result_bank10[0:63];
 (* syn_ramstyle="lut_ram" *) reg [15:0] result_bank11[0:63];
 (* syn_ramstyle="lut_ram" *) reg [15:0] result_bank12[0:63];
 (* syn_ramstyle="lut_ram" *) reg [15:0] result_bank13[0:63];
 (* syn_ramstyle="lut_ram" *) reg [15:0] result_bank14[0:63];
 (* syn_ramstyle="lut_ram" *) reg [15:0] result_bank15[0:63];
 reg [255:0] result_read;
 // One explicit read address and one read operation per bank. Two separate
 // array reads make PDS replicate each LUTRAM to supply two read ports.
 // One synchronous RAM read port per bank. Prefetch the next beat on take.
 wire [2:0] result_next_beat=write_beat+1'b1;
 wire [5:0] result_read_addr=(write_row<<(wide_tile ? 3 : 2)) + (state==WRITE_PREP ? 3'd0 : result_next_beat);
 wire result_read_enable=state==WRITE_PREP || (state==WRITE_WAIT && wr_take && write_beat<(wide_tile ? 7 : 3));
 reg [15:0] perspective_timeout;
 wire perspective_issue=PIPELINED_PERSPECTIVE && perspective_req_valid && perspective_req_ready;
 wire map_issue=(state==MAP && !use_perspective) ||
                (use_perspective && perspective_rsp_valid &&
                 (PIPELINED_PERSPECTIVE ? (state==MAP || state==MAP_DRAIN) : state==P_WAIT));
 wire signed [31:0] request_x=use_perspective ? perspective_x_q15 : scan_x;
 wire signed [31:0] request_y=use_perspective ? perspective_y_q15 : scan_y;
 wire mapped_valid,mapped_inside;
 wire [10:0] mx,my;
 wire [3:0] mfx,mfy;
 wire [11:0] mx1=mx==WIDTH-1 ? {1'b0,mx} : {1'b0,mx}+1'b1;
 wire [11:0] my1=my==HEIGHT-1 ? {1'b0,my} : {1'b0,my}+1'b1;
 fused_coordinate_mapper #(.WIDTH(WIDTH),.HEIGHT(HEIGHT)) mapper(
  .clk(clk),.rst_n(rst_n),.in_valid(map_issue),
  .in_inside(!use_perspective || perspective_inside),.distortion_enable(lens_enable),
  .x_q15(request_x),.y_q15(request_y),.out_valid(mapped_valid),.out_inside(mapped_inside),
  .src_x(mx),.src_y(my),.fx(mfx),.fy(mfy));
 wire sampled_valid;
 wire [9:0] sampled_index;
 wire [15:0] sampled_pixel;
 fused_tile_sampler #(.WIDTH(WIDTH),.HEIGHT(HEIGHT),.INDEX_WIDTH(10)) sampler(
  .clk(clk),.rst_n(rst_n),.fill_valid(rd_valid && state==READ_WAIT),.fill_addr(cache_ptr),.fill_data(rd_data),
  .wide_layout(wide_tile),.sample_valid(coord_valid),.sample_index(coord_index),.in_bounds(coord_q[30]),
  .src_y(coord_q[29:19]),.src_x(coord_q[18:8]),.fy(coord_q[7:4]),.fx(coord_q[3:0]),.bx(bx),.by(by),
  .out_valid(sampled_valid),.out_index(sampled_index),.out_pixel(sampled_pixel));
 wire [ADDR_WIDTH-1:0] current_read_addr=read_y*(WIDTH/2)+(bx>>1)+(col<<3);
 wire [7:0] boundary_left=8'd128-{1'b0,current_read_addr[9:3]};
 wire [4:0] remaining={1'b0,cols}-{1'b0,col};
 wire [4:0] issue_n=boundary_left<remaining ? boundary_left[4:0] : remaining;
 wire [11:0] row_span=maxy-miny;
 wire [7:0] col_span=maxx[11:4]-minx[11:4];
 // The same four parity RAMs support 256x64 or 128x128 source windows.
 // The complete mapped bounding box is checked before any cache fill.
 wire [5:0] tile_limit=wide_tile ? 6'd8 : 6'd16;
 wire signed [31:0] tile_step_x=(sw<<<(wide_tile ? 3 : 4))*(INTERLEAVE ? LANES : 1);
 wire signed [31:0] tile_step_y=(cw<<<(wide_tile ? 3 : 4))*(INTERLEAVE ? LANES : 1);
 reg [11:0] origin_y;
 // Frame setup only: keep the coefficient products in their own stage.
 // PDS otherwise chains constant multiply, subtraction, variable multiply
 // and the origin accumulator across a single DDR-clock path.
 reg signed [31:0] origin_delta_y;
 (* syn_preserve=1 *) reg signed [31:0] origin_wc,origin_ws,origin_hs,origin_hc;
 wire signed [16:0] input_c={cos_q15[15],cos_q15},input_s={sin_q15[15],sin_q15};
 assign busy=state!=IDLE;
 assign rd_req=state==READ_REQ;
 assign rd_addr=current_read_addr;
 assign rd_len=issue_n-1'b1;
 assign wr_req=state==WRITE_REQ;
 assign wr_addr=destination+(ty+write_row)*(WIDTH/2)+(tx>>1);
 assign wr_len=wide_tile ? 4'd7 : 4'd3;
 assign perspective_req_valid=state==MAP && use_perspective;
 assign perspective_rsp_ready=PIPELINED_PERSPECTIVE ? (state==MAP || state==MAP_DRAIN) : state==P_WAIT;
 assign perspective_out_x=tx+map_x;
 assign perspective_out_y=ty+map_y;
 // RAMs have no reset loops, so PDS can infer block RAM.
 always @(posedge clk) begin
  if(mapped_valid && (state==MAP || state==P_WAIT || state==MAP_DRAIN))
   coordinates[mapped[9:0]]<={mapped_inside,my,mx,mfy,mfx};
  if(state==SAMPLE && sample_issue<total_pixels) coord_q<=coordinates[sample_issue[9:0]];
  if(sampled_valid) begin
   case(sampled_index[3:0])
    4'd0: result_bank0[sampled_index[9:4]]<=sampled_pixel;
    4'd1: result_bank1[sampled_index[9:4]]<=sampled_pixel;
    4'd2: result_bank2[sampled_index[9:4]]<=sampled_pixel;
    4'd3: result_bank3[sampled_index[9:4]]<=sampled_pixel;
    4'd4: result_bank4[sampled_index[9:4]]<=sampled_pixel;
    4'd5: result_bank5[sampled_index[9:4]]<=sampled_pixel;
    4'd6: result_bank6[sampled_index[9:4]]<=sampled_pixel;
    4'd7: result_bank7[sampled_index[9:4]]<=sampled_pixel;
    4'd8: result_bank8[sampled_index[9:4]]<=sampled_pixel;
    4'd9: result_bank9[sampled_index[9:4]]<=sampled_pixel;
    4'd10: result_bank10[sampled_index[9:4]]<=sampled_pixel;
    4'd11: result_bank11[sampled_index[9:4]]<=sampled_pixel;
    4'd12: result_bank12[sampled_index[9:4]]<=sampled_pixel;
    4'd13: result_bank13[sampled_index[9:4]]<=sampled_pixel;
    4'd14: result_bank14[sampled_index[9:4]]<=sampled_pixel;
    default: result_bank15[sampled_index[9:4]]<=sampled_pixel;
   endcase
  end
  wr_data<=result_read;
  if(result_read_enable) result_read<={
   result_bank15[result_read_addr],result_bank14[result_read_addr],
   result_bank13[result_read_addr],result_bank12[result_read_addr],
   result_bank11[result_read_addr],result_bank10[result_read_addr],
   result_bank9[result_read_addr],result_bank8[result_read_addr],
   result_bank7[result_read_addr],result_bank6[result_read_addr],
   result_bank5[result_read_addr],result_bank4[result_read_addr],
   result_bank3[result_read_addr],result_bank2[result_read_addr],
   result_bank1[result_read_addr],result_bank0[result_read_addr]};
 end
 always @(posedge clk or negedge rst_n) begin
  if(!rst_n) begin
   state<=IDLE;done<=0;error<=0;frame_cycles<=0;c<=32768;s<=0;lens_enable<=0;use_perspective<=0;
   wide_tile<=0;origin_y<=0;destination<=0;tx<=0;ty<=0;tile_h<=0;total_pixels<=0;issued<=0;mapped<=0;map_x<=0;map_y<=0;
   origin_delta_y<=0;origin_wc<=0;origin_ws<=0;origin_hs<=0;origin_hc<=0;
   row_origin_x<=0;row_origin_y<=0;tile_xq<=0;tile_yq<=0;scan_x<=0;scan_y<=0;scan_row_x<=0;scan_row_y<=0;
   any_pixel<=0;minx<=0;maxx<=0;miny<=0;maxy<=0;bx<=0;by<=0;bottom<=0;cols<=0;col<=0;read_n<=0;read_y<=0;
   cache_ptr<=0;sample_issue<=0;coord_valid<=0;coord_index<=0;write_row<=0;write_beat<=0;pack<=0;perspective_timeout<=0;
  end else begin
   done<=0;coord_valid<=0;
   if(busy) frame_cycles<=frame_cycles+1'b1;
   if(sampled_valid) pack[sampled_index[3:0]*16+:16]<=sampled_pixel;
   if(mapped_valid && (state==MAP || state==P_WAIT || state==MAP_DRAIN)) begin
    mapped<=mapped+1'b1;
    if(mapped_inside) begin
     any_pixel<=1;
     if(!any_pixel || mx<minx) minx<={1'b0,mx};
     if(!any_pixel || mx1>maxx) maxx<=mx1;
     if(!any_pixel || my<miny) miny<={1'b0,my};
     if(!any_pixel || my1>maxy) maxy<=my1;
    end
   end
   if((!use_perspective && map_issue) || perspective_issue || (!PIPELINED_PERSPECTIVE && use_perspective && map_issue)) begin
    issued<=issued+1'b1;
    if(map_x==tile_width-1) begin
     map_x<=0;map_y<=map_y+1'b1;
     scan_row_x<=scan_row_x-sw;scan_row_y<=scan_row_y+cw;
     scan_x<=scan_row_x-sw;scan_y<=scan_row_y+cw;
    end else begin map_x<=map_x+1'b1;scan_x<=scan_x+cw;scan_y<=scan_y+sw;end
   end
   case(state)
    IDLE: if(start) begin
     wide_tile<=wide_select;origin_y<=first_y;
     origin_delta_y<=HEIGHT/2-$signed({1'b0,first_y});
     destination<=dst_base;lens_enable<=distortion_enable;use_perspective<=perspective_select;
     c<=cos_q15==32767 && sin_q15==0 ? 17'sd32768 : input_c;
     s<=cos_q15==0 && sin_q15==32767 ? 17'sd32768 : input_s;
     error<=0;frame_cycles<=0;tx<=0;ty<=first_y;state<=first_y<END_ROW ? ORIGIN : FINISH;
    end
    ORIGIN: begin
     origin_wc<=(WIDTH/2)*c;origin_ws<=(WIDTH/2)*s;
     origin_hs<=origin_delta_y*s;origin_hc<=origin_delta_y*c;
     state<=ORIGIN_SUM;
    end
    ORIGIN_SUM: begin
     row_origin_x<=((WIDTH/2)<<15)-origin_wc+origin_hs;
     row_origin_y<=((HEIGHT/2)<<15)-origin_ws-origin_hc;
     tile_xq<=((WIDTH/2)<<15)-origin_wc+origin_hs;
     tile_yq<=((HEIGHT/2)<<15)-origin_ws-origin_hc;
     state<=TILE;
    end
    TILE: begin
     tile_h<=END_ROW-ty<tile_limit ? END_ROW-ty : tile_limit;
     total_pixels<=(END_ROW-ty<tile_limit ? END_ROW-ty : tile_limit)*tile_width;
     issued<=0;mapped<=0;map_x<=0;map_y<=0;any_pixel<=0;
     scan_x<=tile_xq;scan_y<=tile_yq;scan_row_x<=tile_xq;scan_row_y<=tile_yq;
     minx<=0;maxx<=0;miny<=0;maxy<=0;sample_issue<=0;write_row<=0;perspective_timeout<=0;state<=MAP;
    end
    MAP: begin
     if(use_perspective && PIPELINED_PERSPECTIVE) begin
      if(perspective_issue && issued==total_pixels-1) state<=MAP_DRAIN;
     end else if(use_perspective) begin
      if(perspective_req_ready) begin state<=P_WAIT;perspective_timeout<=0;end
      else if(perspective_timeout==65535) begin error<=1;state<=FINISH;end
      else perspective_timeout<=perspective_timeout+1'b1;
     end else if(issued==total_pixels-1) state<=MAP_DRAIN;
    end
    P_WAIT: begin
     if(perspective_rsp_valid) begin
      perspective_timeout<=0;state<=issued==total_pixels-1 ? MAP_DRAIN : MAP;
     end else if(perspective_timeout==65535) begin error<=1;state<=FINISH;end
     else perspective_timeout<=perspective_timeout+1'b1;
    end
    MAP_DRAIN: if(mapped==total_pixels) state<=BOX;
    BOX: begin
     bx<={minx[11:4],4'b0000};by<=miny;bottom<=maxy;cols<=col_span+1'b1;
     read_y<=miny;col<=0;cache_ptr<=0;
     if(!any_pixel) begin bx<=0;by<=0;cols<=0;state<=SAMPLE;end
    else if(col_span>=(wide_tile ? 16 : 8) || row_span>=(wide_tile ? 64 : 128)) begin error<=1;state<=FINISH;end
     else state<=READ_REQ;
    end
    READ_REQ: if(rd_ready) begin read_n<=issue_n;cache_ptr<=((read_y-by)<<(wide_tile ? 4 : 3))+col;state<=READ_WAIT;end
    READ_WAIT: begin
     if(rd_valid) cache_ptr<=cache_ptr+1'b1;
     if(rd_done) begin
      if(col+read_n<cols) begin col<=col+read_n;state<=READ_REQ;end
      else if(read_y<bottom) begin read_y<=read_y+1'b1;col<=0;state<=READ_REQ;end
      else state<=SAMPLE;
     end
    end
    SAMPLE: begin
     coord_valid<=1;coord_index<=sample_issue[9:0];sample_issue<=sample_issue+1'b1;
     if(sample_issue==total_pixels-1) state<=SAMPLE_DRAIN;
    end
    SAMPLE_DRAIN: if(sampled_valid && sampled_index==total_pixels-1) state<=WRITE_PREP;
    WRITE_PREP: begin write_beat<=0;state<=WRITE_REQ;end
    WRITE_REQ: if(wr_ready) state<=WRITE_WAIT;
    WRITE_WAIT: begin
     if(wr_take) write_beat<=write_beat+1'b1;
     if(wr_done) begin
      if(write_row==tile_h-1) state<=NEXT_TILE;
      else begin write_row<=write_row+1'b1;state<=WRITE_PREP;end
     end
    end
    NEXT_TILE: begin
     if(tx+tile_width<WIDTH) begin tx<=tx+tile_width;tile_xq<=tile_xq+(cw<<<(wide_tile ? 7 : 6));tile_yq<=tile_yq+(sw<<<(wide_tile ? 7 : 6));state<=TILE;end
    else if(ty+row_advance<END_ROW) begin
     tx<=0;ty<=ty+row_advance;row_origin_x<=row_origin_x-tile_step_x;row_origin_y<=row_origin_y+tile_step_y;
     tile_xq<=row_origin_x-tile_step_x;tile_yq<=row_origin_y+tile_step_y;state<=TILE;
     end else state<=FINISH;
    end
    FINISH: begin done<=1;state<=IDLE;end
    default: begin error<=1;state<=FINISH;end
   endcase
  end
 end
endmodule
`default_nettype wire
