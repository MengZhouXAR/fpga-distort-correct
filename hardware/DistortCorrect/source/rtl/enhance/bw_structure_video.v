`timescale 1ns/1ps
`ifndef BW_STRUCTURE_VIDEO_V
`define BW_STRUCTURE_VIDEO_V
// Exact CYCLES register delays. The wide centre path keeps the inferred
// block-RAM implementation; the narrow line and mask paths request Pango
// LUT RAM explicitly so they do not consume the nearly-full DRM pool.
module bw_raster_delay #(parameter BITS=8,CYCLES=2200)(
 input wire clk,rst_n,input wire [BITS-1:0] din,output reg [BITS-1:0] dout);
 localparam DEPTH=CYCLES-1,AW=$clog2(DEPTH);
 reg [BITS-1:0] memory[0:DEPTH-1];
 reg [AW-1:0] pointer;
 wire [AW-1:0] next_pointer=(pointer==DEPTH-1)?0:pointer+1'b1;
 wire [BITS-1:0] read_data=memory[next_pointer];
 reg [BITS-1:0] prefetch;
 reg [AW:0] filled;
 always @(posedge clk) if(rst_n) memory[pointer]<=din;
 always @(posedge clk) if(rst_n) prefetch<=read_data;
 always @(posedge clk or negedge rst_n) begin
  if(!rst_n) begin pointer<=0;filled<=0;dout<=0;end
  else begin
   pointer<=next_pointer;
   if(filled<DEPTH)filled<=filled+1'b1;
   dout<=(filled>=DEPTH)?prefetch:{BITS{1'b0}};
  end
 end
endmodule

module bw_lut_raster_delay #(parameter BITS=8,CYCLES=2200)(
 input wire clk,rst_n,input wire [BITS-1:0] din,output reg [BITS-1:0] dout);
 // Three read stages replace the old flat asynchronous 2200-deep mux.
 // Read one address ahead of write, then register banks, select, output.
 localparam DEPTH=CYCLES-2,AW=($clog2(DEPTH)<6?6:$clog2(DEPTH)),BANKS=(DEPTH+63)/64;
 reg [AW-1:0] write_pointer,read_pointer;
 reg [AW-1:0] read_bank;
 wire [BITS-1:0] bank_data[0:BANKS-1];
 reg [BITS-1:0] selected;
 reg [AW+1:0] filled;
 genvar bank;
 generate for(bank=0;bank<BANKS;bank=bank+1)begin:banks
  (* syn_ramstyle="lut_ram" *) reg [BITS-1:0] memory[0:63];
  reg [BITS-1:0] bank_q;
  always @(posedge clk)begin
   if(rst_n && (write_pointer>>6)==bank) memory[write_pointer[5:0]]<=din;
   bank_q<=memory[read_pointer[5:0]];
  end
  assign bank_data[bank]=bank_q;
 end endgenerate
 always @(posedge clk)selected<=bank_data[read_bank];
 always @(posedge clk or negedge rst_n)begin
  if(!rst_n)begin write_pointer<=0;read_pointer<=1;read_bank<=0;filled<=0;dout<=0;end
  else begin
   write_pointer<=write_pointer==DEPTH-1 ? 0 : write_pointer+1'b1;
   read_pointer<=read_pointer==DEPTH-1 ? 0 : read_pointer+1'b1;
   read_bank<=read_pointer>>6;
   if(filled<CYCLES-1)filled<=filled+1'b1;
   dout<=filled>=CYCLES-1 ? selected : {BITS{1'b0}};
  end
 end
endmodule

module bw_mask_raster_delay #(parameter CYCLES=2200)(
 input wire clk,rst_n,input wire din,output wire dout);
 bw_lut_raster_delay #(.BITS(1),.CYCLES(CYCLES)) core(clk,rst_n,din,dout);
endmodule
// 32 columns x 8 rows box mean, offset 9. One RGB888 pixel each clock.
// Uses only line delays and integer adders; no frame store or DDR traffic.
// Full RGB888 bypass shares exactly the same video timing as B&W.
module image_modes_video #(parameter H_TOTAL=2200,WIDTH=1920,HEIGHT=1080,
 parameter OFFSET=9,DEFAULT_ENABLE=1,ENABLE_PLATE=1,DEFAULT_MODE=0)(
 input wire clk,rst_n,enable_async,vs_in,hs_in,de_in,
 input wire [23:0] rgb_in,
 input wire [2:0] mode_async,
 output reg vs_out,hs_out,de_out,output reg [23:0] rgb_out,
 output wire mode_active);
 (* ASYNC_REG="TRUE" *) reg [1:0] enable_sync;
 reg enable_frame,vs_prev,de_prev;
 reg [2:0] mode_frame,mode_output;
 reg centre_vs_prev;
 // mode_async is a held bus delivered by image_mode_cdc in the top level.
 // Latch at input VS, then transfer at the matching delayed VS. No per-pixel
 // mode RAM is needed, and changes cannot split a frame into different modes.
 reg [11:0] x,y;
 wire border=(x<16)||(x>=WIDTH-15)||(y<4)||(y>=HEIGHT-3);
 wire [15:0] r={8'd0,rgb_in[23:16]},g={8'd0,rgb_in[15:8]},b={8'd0,rgb_in[7:0]};
 reg [15:0] wr,wg,wb,sum_rg,sum_b;
 reg [7:0] gray;
 reg [28:0] meta0,meta1,meta2;
 assign mode_active=enable_frame;
 always @(posedge clk or negedge rst_n) begin
  if(!rst_n) begin
   enable_sync<={2{DEFAULT_ENABLE[0]}};enable_frame<=DEFAULT_ENABLE[0];
   vs_prev<=0;de_prev<=0;x<=0;y<=0;mode_frame<=DEFAULT_MODE;
   wr<=0;wg<=0;wb<=0;sum_rg<=0;sum_b<=0;gray<=0;
   meta0<=0;meta1<=0;meta2<=0;
  end else begin
   enable_sync<={enable_sync[0],enable_async};vs_prev<=vs_in;de_prev<=de_in;
   if(vs_in&&!vs_prev)begin enable_frame<=enable_sync[1];mode_frame<=mode_async<=4 ? mode_async : 3'd0;x<=0;y<=0;end
   else begin
    if(de_in)x<=x+1'b1;else x<=0;
    if(!de_in&&de_prev)y<=y+1'b1;
   end
   // BT.601 weights, explicit shift/add so no multiplier is needed.
   wr<=(r<<6)+(r<<3)+(r<<2)+r;
   wg<=(g<<7)+(g<<4)+(g<<2)+(g<<1);
   wb<=(b<<4)+(b<<3)+(b<<2)+b;
   sum_rg<=wr+wg;sum_b<=wb;
   gray<=(sum_rg+sum_b)>>8;
   meta0<={enable_frame,border,vs_in,hs_in,de_in,rgb_in};
   meta1<=meta0;meta2<=meta1;
  end
 end
 wire [7:0] tap[0:7];
 assign tap[0]=meta2[24]?gray:8'd0;
 genvar j;
 generate for(j=1;j<8;j=j+1)begin:rows
  bw_lut_raster_delay #(.BITS(8),.CYCLES(H_TOTAL)) row_delay(
    .clk(clk),.rst_n(rst_n),.din(tap[j-1]),.dout(tap[j]));
 end endgenerate
 reg [8:0] pair0,pair1,pair2,pair3;
 reg [9:0] quad0,quad1;
 reg [10:0] column;
 reg [10:0] history[0:31];
 reg [15:0] window_sum;
 integer k;
 always @(posedge clk or negedge rst_n) begin
  if(!rst_n)begin
   pair0<=0;pair1<=0;pair2<=0;pair3<=0;quad0<=0;quad1<=0;column<=0;window_sum<=0;
   for(k=0;k<32;k=k+1)history[k]<=0;
  end else begin
   pair0<={1'b0,tap[0]}+tap[1];pair1<={1'b0,tap[2]}+tap[3];
   pair2<={1'b0,tap[4]}+tap[5];pair3<={1'b0,tap[6]}+tap[7];
   quad0<={1'b0,pair0}+pair1;quad1<={1'b0,pair2}+pair3;
   column<={1'b0,quad0}+quad1;
   window_sum<=window_sum+column-history[31];
   history[0]<=column;
   for(k=1;k<32;k=k+1)history[k]<=history[k-1];
  end
 end
 // Current window ends at (x,y), centre is (x-15,y-3). Four
 // adder stages precede threshold. Delay all colour/timing/meta identically.
 wire [36:0] centre;
 bw_raster_delay #(.BITS(37),.CYCLES(3*H_TOTAL+15+4)) centre_delay(
  .clk(clk),.rst_n(rst_n),.din({gray,meta2}),.dout(centre));
 wire [7:0] centre_gray=centre[36:29];
 wire white=centre[27]?(centre_gray>120):
      (({1'b0,centre_gray}+OFFSET)>{1'b0,window_sum[15:8]});
 // Preserve geometric black borders (otherwise 0 > mean-9 turns them white).
 wire bw_white=white&&(centre_gray>4);
 // Ticket background suppression: independently whiten channels relative to
 // the existing local luminance mean. Keeps strong coloured stamps/text.
 function [7:0] ticket_channel;
  input [7:0] value,mean;
  reg [8:0] difference;
  begin
   difference=mean>value ? {1'b0,mean}-{1'b0,value} : 9'd0;
   ticket_channel=difference<=12 ? 8'd255 : difference>=64 ? 8'd0 : 8'd255-((difference-9'd12)<<2);
  end
 endfunction
 wire [7:0] cr=centre[23:16],cg=centre[15:8],cb=centre[7:0];
 wire [8:0] er={1'b0,cr},eg={1'b0,cg},eb={1'b0,cb};
 // PCB preview: select confident green, suppress low-light chroma noise.
 // Retain R/B detail; boost only G by 25% with an explicit 9-bit add.
 // Non-green stays at ordinary luminance: no red/blue gain or hard contrast.
 wire green=(cg>=8'd48)&&(eg>er+9'd24)&&(eg>eb+9'd16);
 wire [8:0] pcb_green_sum=eg+{3'b000,cg[7:2]};
 wire [7:0] pcb_green=pcb_green_sum[8] ? 8'd255 : pcb_green_sum[7:0];
 wire [23:0] pcb_rgb=green ? {cr,pcb_green,cb} : {centre_gray,centre_gray,centre_gray};
 wire [7:0] mean=centre[27] ? centre_gray : window_sum[15:8];
 wire [23:0] ticket_rgb={ticket_channel(cr,mean),ticket_channel(cg,mean),ticket_channel(cb,mean)};
 // Simple blue-plate demonstration, not OCR or a general object detector.
 // RGB blue dominance -> 3x3 majority. Only one-bit line stores are added;
 // white plate characters become black holes in the white blue-background mask.
 wire plate_pixel;
 generate if(ENABLE_PLATE)begin:plate
  wire [8:0] pr={1'b0,meta2[23:16]},pg={1'b0,meta2[15:8]},pb={1'b0,meta2[7:0]};
  wire raw_mask=meta2[24] && pb>=9'd48 && pb>pr+9'd56 && pb>pg+9'd28;
  wire [2:0] mtap;
  assign mtap[0]=raw_mask;
  bw_mask_raster_delay #(.CYCLES(H_TOTAL)) mask_row1(clk,rst_n,mtap[0],mtap[1]);
  bw_mask_raster_delay #(.CYCLES(H_TOTAL)) mask_row2(clk,rst_n,mtap[1],mtap[2]);
  reg [2:0] h0,h1,h2;
  reg [3:0] votes;
  reg clean;
  function [1:0] pop3;
   input [2:0] bits;
   begin pop3={1'b0,bits[0]}+{1'b0,bits[1]}+{1'b0,bits[2]};end
  endfunction
  always @(posedge clk or negedge rst_n)begin
   if(!rst_n)begin h0<=0;h1<=0;h2<=0;votes<=0;clean<=0;end
   else begin
    h0<={h0[1:0],mtap[0]};h1<={h1[1:0],mtap[1]};h2<={h2[1:0],mtap[2]};
    votes<={2'b0,pop3(h0)}+{2'b0,pop3(h1)}+{2'b0,pop3(h2)};
    clean<=votes>=5;
   end
  end
  bw_mask_raster_delay #(.CYCLES(2*H_TOTAL+15)) align_mask(clk,rst_n,clean,plate_pixel);
 end else begin:no_plate
  assign plate_pixel=1'b0;
 end endgenerate
 reg [23:0] selected_rgb;
 always @* begin
  case(mode_output)
   1:selected_rgb={24{bw_white}};
   2:selected_rgb=centre_gray>4 ? ticket_rgb : 24'd0;
   3:selected_rgb=centre_gray>4 ? pcb_rgb : 24'd0;
   4:selected_rgb={24{plate_pixel}};
   default:selected_rgb=centre[23:0];
  endcase
 end
 always @(posedge clk or negedge rst_n) begin
  if(!rst_n)begin
   vs_out<=0;hs_out<=0;de_out<=0;rgb_out<=0;mode_output<=DEFAULT_MODE;centre_vs_prev<=0;
  end else begin
   centre_vs_prev<=centre[26];
   if(centre[26]&&!centre_vs_prev)mode_output<=mode_frame;
   vs_out<=centre[26];hs_out<=centre[25];de_out<=centre[24];
   rgb_out<=centre[24]?(centre[28]?selected_rgb:centre[23:0]):24'd0;
  end
 end
endmodule

// Legacy interface retained for existing B&W tests and other projects.
module bw_structure_video #(parameter H_TOTAL=2200,WIDTH=1920,HEIGHT=1080,
 parameter OFFSET=9,DEFAULT_ENABLE=1)(
 input wire clk,rst_n,enable_async,vs_in,hs_in,de_in,input wire [23:0] rgb_in,
 output wire vs_out,hs_out,de_out,output wire [23:0] rgb_out,output wire mode_active);
 image_modes_video #(.H_TOTAL(H_TOTAL),.WIDTH(WIDTH),.HEIGHT(HEIGHT),
  .OFFSET(OFFSET),.DEFAULT_ENABLE(DEFAULT_ENABLE),.ENABLE_PLATE(0),.DEFAULT_MODE(1)) core(
  .clk(clk),.rst_n(rst_n),.enable_async(enable_async),.mode_async(3'd1),
  .vs_in(vs_in),.hs_in(hs_in),.de_in(de_in),.rgb_in(rgb_in),
  .vs_out(vs_out),.hs_out(hs_out),.de_out(de_out),.rgb_out(rgb_out),.mode_active(mode_active));
endmodule

// Bundled-data handshake. The payload is held until the destination has
// sampled it; rapid commands coalesce into the newest requested mode.
// Refresh after every ACK so either clock domain may reset independently.
module image_mode_cdc(
 input wire src_clk,src_rst_n,input wire [2:0] src_mode,
 input wire dst_clk,dst_rst_n,output reg [2:0] dst_mode);
 reg req,ack;reg [2:0] held;
 (* ASYNC_REG="TRUE" *)reg [1:0] ack_sync,req_sync;
 always @(posedge src_clk or negedge src_rst_n)begin
  if(!src_rst_n)begin req<=0;ack_sync<=0;held<=0;end
  else begin
   ack_sync<={ack_sync[0],ack};
   if(req==ack_sync[1])begin
    held<=src_mode;req<=!req;
   end
  end
 end
 always @(posedge dst_clk or negedge dst_rst_n)begin
  if(!dst_rst_n)begin req_sync<=0;ack<=0;dst_mode<=0;end
  else begin
   req_sync<={req_sync[0],req};
   if(req_sync[1]!=ack)begin dst_mode<=held;ack<=req_sync[1];end
  end
 end
endmodule
`endif
