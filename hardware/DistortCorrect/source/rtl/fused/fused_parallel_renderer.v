`ifndef FUSED_PARALLEL_RENDERER_V
`define FUSED_PARALLEL_RENDERER_V
`include "source/rtl/fused/fused_perspective_coordinates.v"
`timescale 1ns/1ps
`default_nettype none
// Four interleaved tile-row streams use the FULL image coordinate system.
// Rotated corners no longer leave two lanes idle while the central strips run.
// Each core retains its own map/cache/result RAM. DDR and optional perspective
// service are shared by fair burst arbitration, locked until the last beat.
module fused_parallel_renderer #(
 parameter WIDTH=1920,HEIGHT=1080,ADDR_WIDTH=28,
 parameter INTERNAL_PERSPECTIVE=0,
 parameter STRIP_ROWS=((HEIGHT+63)/64)*16
)(
 input wire clk,rst_n,start,distortion_enable,
 input wire signed [15:0] cos_q15,sin_q15,
 input wire [ADDR_WIDTH-1:0] dst_base,
 output reg busy,done,output wire error,
 output wire rd_req,input wire rd_ready,output wire [ADDR_WIDTH-1:0] rd_addr,
 output wire [3:0] rd_len,input wire rd_valid,input wire [255:0] rd_data,input wire rd_done,
 output wire wr_req,input wire wr_ready,output wire [ADDR_WIDTH-1:0] wr_addr,
 output wire [3:0] wr_len,output wire [255:0] wr_data,input wire wr_take,wr_done,
 output reg [31:0] frame_cycles,
 input wire perspective_select,output wire perspective_req_valid,
 input wire perspective_req_ready,output wire [11:0] perspective_out_x,perspective_out_y,
 input wire perspective_rsp_valid,output wire perspective_rsp_ready,
 input wire perspective_inside,input wire signed [31:0] perspective_x_q15,perspective_y_q15
);
 wire frame_start=start && !busy;
 reg launch_q,setup_pending,waiting_build,build_q,table_valid,setup_error;
 reg signed [15:0] frame_c,frame_s,table_c,table_s;
 reg frame_p,frame_lens;
 reg [ADDR_WIDTH-1:0] frame_dst;
 wire launch=INTERNAL_PERSPECTIVE ? launch_q : frame_start;
 wire table_done,table_error;
 wire [3:0] lookup_valid,lookup_inside;
 wire [47:0] lookup_x,lookup_y;
 wire [127:0] lookup_qx,lookup_qy;
 wire [3:0] cd,ce,cb,rr,rg,rv,rf,wr,wg,wt,wf,pv,pg,psr;
 wire [ADDR_WIDTH-1:0] ra[0:3],wa[0:3];
 wire [3:0] rl[0:3],wl[0:3];
 wire [255:0] wd[0:3];
 wire [11:0] px[0:3],py[0:3];
 wire [31:0] cc[0:3];
 reg [3:0] finished;
 reg w_active,p_active;
 reg [1:0] read_owners[0:7];
 reg [2:0] read_head,read_tail;
 reg [3:0] read_count;
 wire r_active=read_count!=0;
 wire [1:0] read_owner=read_owners[read_head];
 reg [1:0] r_owner,r_turn,w_owner,w_turn,p_owner,p_turn;
 function [1:0] pick;
  input reg [3:0] requests;
  input reg [1:0] turn;
  integer k;reg found;reg [1:0] candidate;
  begin pick=turn;found=0;
   for(k=0;k<4;k=k+1) begin
    candidate=turn+k;
    if(!found && requests[candidate]) begin pick=candidate;found=1;end
   end
  end
 endfunction
 wire [1:0] rs=pick(rr,r_turn),ws=pick(wr,w_turn),ps=pick(pv,p_turn);
 assign rd_req=read_count<8 && |rr;
 assign rd_addr=ra[rs];assign rd_len=rl[rs];
 assign wr_req=!w_active && |wr;
 assign wr_addr=wa[ws];assign wr_len=wl[ws];
 assign wr_data=wd[w_active ? w_owner : ws];
 assign perspective_req_valid=!INTERNAL_PERSPECTIVE && !p_active && |pv;
 assign perspective_out_x=px[ps];assign perspective_out_y=py[ps];
 assign perspective_rsp_ready=p_active && psr[p_owner];
 assign error=(|ce) || (INTERNAL_PERSPECTIVE && setup_error);
 generate if(INTERNAL_PERSPECTIVE) begin: internal_coordinates
  fused_perspective_coordinates #(.WIDTH(WIDTH),.HEIGHT(HEIGHT)) columns(
   .clk(clk),.rst_n(rst_n),.build(build_q),.cos_q15(frame_c),.sin_q15(frame_s),
   .building(),.done(table_done),.error(table_error),.req(pv),.out_x(lookup_x),.out_y(lookup_y),
   .valid(lookup_valid),.in_bounds(lookup_inside),.x_q15(lookup_qx),.y_q15(lookup_qy));
 end else begin: external_coordinates
  assign table_done=1'b0;assign table_error=1'b0;
  assign lookup_valid=4'b0;assign lookup_inside=4'b0;assign lookup_qx=128'b0;assign lookup_qy=128'b0;
 end endgenerate
 genvar n;
 generate for(n=0;n<4;n=n+1) begin: lane
  assign rg[n]=rd_req && rd_ready && rs==n;
  assign rv[n]=r_active && read_owner==n && rd_valid;
  assign rf[n]=r_active && read_owner==n && rd_done;
  assign wg[n]=wr_req && wr_ready && ws==n;
  assign wt[n]=w_active && w_owner==n && wr_take;
  assign wf[n]=w_active && w_owner==n && wr_done;
  assign pg[n]=INTERNAL_PERSPECTIVE ? 1'b1 : (perspective_req_valid && perspective_req_ready && ps==n);
  assign lookup_x[n*12+:12]=px[n];assign lookup_y[n*12+:12]=py[n];
  fused_frame_renderer #(.WIDTH(WIDTH),.HEIGHT(HEIGHT),.ADDR_WIDTH(ADDR_WIDTH),
   .PIPELINED_PERSPECTIVE(INTERNAL_PERSPECTIVE),.INTERLEAVE(1),.LANE_INDEX(n),.END_ROW(HEIGHT)) core(
   .clk(clk),.rst_n(rst_n),.start(launch),.distortion_enable(INTERNAL_PERSPECTIVE ? frame_lens : distortion_enable),
   .cos_q15(INTERNAL_PERSPECTIVE ? frame_c : cos_q15),.sin_q15(INTERNAL_PERSPECTIVE ? frame_s : sin_q15),.dst_base(INTERNAL_PERSPECTIVE ? frame_dst : dst_base),
   .busy(cb[n]),.done(cd[n]),.error(ce[n]),.frame_cycles(cc[n]),
   .rd_req(rr[n]),.rd_ready(rg[n]),.rd_addr(ra[n]),.rd_len(rl[n]),
   .rd_valid(rv[n]),.rd_data(rd_data),.rd_done(rf[n]),
   .wr_req(wr[n]),.wr_ready(wg[n]),.wr_addr(wa[n]),.wr_len(wl[n]),
   .wr_data(wd[n]),.wr_take(wt[n]),.wr_done(wf[n]),
   .perspective_select(INTERNAL_PERSPECTIVE ? frame_p : perspective_select),.perspective_req_valid(pv[n]),
   .perspective_req_ready(pg[n]),.perspective_out_x(px[n]),.perspective_out_y(py[n]),
   .perspective_rsp_valid(INTERNAL_PERSPECTIVE ? lookup_valid[n] : (p_active && p_owner==n && perspective_rsp_valid)),
   .perspective_rsp_ready(psr[n]),.perspective_inside(INTERNAL_PERSPECTIVE ? lookup_inside[n] : perspective_inside),
   .perspective_x_q15(INTERNAL_PERSPECTIVE ? $signed(lookup_qx[n*32+:32]) : perspective_x_q15),.perspective_y_q15(INTERNAL_PERSPECTIVE ? $signed(lookup_qy[n*32+:32]) : perspective_y_q15));
 end endgenerate
 always @(posedge clk or negedge rst_n) begin
  if(!rst_n) begin
   busy<=0;done<=0;finished<=0;frame_cycles<=0;
   read_head<=0;read_tail<=0;read_count<=0;r_owner<=0;r_turn<=0;w_active<=0;w_owner<=0;w_turn<=0;
   p_active<=0;p_owner<=0;p_turn<=0;
   launch_q<=0;setup_pending<=0;waiting_build<=0;build_q<=0;table_valid<=0;setup_error<=0;
   frame_c<=32767;frame_s<=0;table_c<=0;table_s<=0;frame_p<=0;frame_lens<=0;frame_dst<=0;
  end else begin
   done<=0;launch_q<=0;build_q<=0;
   if(INTERNAL_PERSPECTIVE && frame_start) begin
    busy<=1;finished<=0;frame_cycles<=0;setup_error<=0;
    frame_c<=cos_q15;frame_s<=sin_q15;frame_p<=perspective_select;
    frame_lens<=distortion_enable;frame_dst<=dst_base;setup_pending<=1;
   end
   if(INTERNAL_PERSPECTIVE && setup_pending) begin
    setup_pending<=0;
    if(frame_p && (!table_valid || frame_c!=table_c || frame_s!=table_s)) begin
     build_q<=1;waiting_build<=1;table_valid<=0;
    end else launch_q<=1;
   end
   if(INTERNAL_PERSPECTIVE && waiting_build && table_done) begin
    waiting_build<=0;
    if(table_error) begin setup_error<=1;busy<=0;done<=1;end
    else begin table_valid<=1;table_c<=frame_c;table_s<=frame_s;launch_q<=1;end
   end
   if(launch) begin busy<=1;finished<=0;if(!INTERNAL_PERSPECTIVE) frame_cycles<=0;end
   else if(busy) begin
    frame_cycles<=frame_cycles+1'b1;finished<=finished|cd;
    if(&(finished|cd)) begin busy<=0;done<=1;p_active<=0;end
   end
   if(rd_req && rd_ready) begin
    read_owners[read_tail]<=rs;read_tail<=read_tail+1'b1;r_turn<=rs+1'b1;
   end
   if(r_active && rd_done) read_head<=read_head+1'b1;
   case({rd_req && rd_ready,r_active && rd_done})
    2'b10:read_count<=read_count+1'b1;
    2'b01:read_count<=read_count-1'b1;
    default:;
   endcase
   if(wr_req && wr_ready) begin w_active<=1;w_owner<=ws;w_turn<=ws+1'b1;end
   if(w_active && wr_done) w_active<=0;
   if(perspective_req_valid && perspective_req_ready) begin p_active<=1;p_owner<=ps;p_turn<=ps+1'b1;end
   if(p_active && perspective_rsp_valid && perspective_rsp_ready) p_active<=0;
  end
 end
endmodule
`default_nettype wire
`endif
