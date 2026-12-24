`timescale 1ns/1ps
`include "fused/fused_parallel_renderer.v"
`default_nettype none
// Source banks 0/1/2 and result banks 3/4/5 live in external DDR.
// FIFO queues preserve complete-frame order. Explicit ownership excludes any
// bank being captured, rendered, queued, or scanned from the free bank pool.
// Capture, rendering and display advance independently; no partial publication.
// Bank spacing is 2^22 DDR 32-bit WORDS, following the board's DDR IP.
// The IP has neither WVALID input nor RREADY input. It requests write data
// with WREADY and identifies the last write beat with WUSERO_LAST.
module shared_frame_store #(
    parameter WIDTH=1920,HEIGHT=1080,ADDR_WIDTH=28,DISTORTION_ENABLE=1,INTERNAL_PERSPECTIVE=0
)(
    input wire vin_clk,wr_fsync,wr_en,input wire [15:0] wr_pixel,
    input wire ddr_clk,rst_n,
    input wire vout_clk,rd_fsync,rd_en,input wire [11:0] rd_x,
    output wire out_de,output wire [15:0] out_pixel,
    input wire control_clk,control_rst_n,coeff_valid,rotation_enable,
    input wire signed [15:0] coeff_cos,coeff_sin,
    output wire [ADDR_WIDTH-1:0] axi_awaddr,output wire [3:0] axi_awlen,
    output wire axi_awvalid,input wire axi_awready,
    output wire [255:0] axi_wdata,output wire [31:0] axi_wstrb,
    input wire axi_wready,axi_wlast,
    output wire [ADDR_WIDTH-1:0] axi_araddr,output wire [3:0] axi_arlen,
    output wire axi_arvalid,input wire axi_arready,
    input wire [255:0] axi_rdata,input wire axi_rvalid,axi_rlast,
    output reg have_result,output wire debug_error,
    output wire [31:0] render_cycles,output reg [31:0] completed_frames,
    output reg display_update_toggle, // DDR-domain toggle: one complete new result committed
    input wire perspective_select,output wire perspective_req_valid,
    input wire perspective_req_ready,output wire [11:0] perspective_out_x,perspective_out_y,
    input wire perspective_rsp_valid,output wire perspective_rsp_ready,
    input wire perspective_inside,input wire signed [31:0] perspective_x_q15,perspective_y_q15
);
    // Assert asynchronously; release only after two local clock edges.
    (* ASYNC_REG="TRUE" *) reg [1:0] core_release;
    always @(posedge ddr_clk or negedge rst_n)
        if(!rst_n) core_release<=2'b00;
        else core_release<={ core_release[0],1'b1 };
    wire core_rst_n=core_release[1];
    localparam FRAME_BEATS=WIDTH*HEIGHT/16;
    localparam CAPTURE=0,START_RENDER=1,RENDER=2,WAIT_DISPLAY=3;
    reg [1:0] phase;
    reg capture_request;
    reg [2:0] result_bank,display_bank;
    reg display_valid;
    reg capture_active;
    reg [1:0] capture_bank,render_source_bank;
    reg [1:0] source_queue[0:2],result_queue[0:2];
    reg [1:0] source_head,source_tail,source_count,result_head,result_tail,result_count;
    reg [2:0] source_queued,result_queued;
    wire source_ready=source_count!=0;
    wire [1:0] ready_bank=source_queue[source_head];
    wire pending=result_count!=0;
    wire [2:0] pending_bank={1'b0,result_queue[result_head]}+3;
    reg source_free_valid,result_free_valid;
    reg [1:0] source_free_bank;
    reg [2:0] result_free_bank;
    integer bank_scan;
    reg [2:0] source_used,result_used;
    function [1:0] advance;
        input reg [1:0] pointer;
        begin advance=pointer==2 ? 0 : pointer+1'b1;end
    endfunction
    always @* begin
        source_used=source_queued;result_used=result_queued;
        if(capture_active) source_used[capture_bank]=1'b1;
        if(phase==START_RENDER || phase==RENDER) begin
            source_used[render_source_bank]=1'b1;
            result_used[result_bank-3]=1'b1;
        end
        if(display_valid) result_used[display_bank-3]=1'b1;
        source_free_valid=0;result_free_valid=0;source_free_bank=0;result_free_bank=3;
        for(bank_scan=0;bank_scan<3;bank_scan=bank_scan+1) begin
            if(!source_used[bank_scan] && !source_free_valid) begin
                source_free_valid=1;source_free_bank=bank_scan;
            end
            if(!result_used[bank_scan] && !result_free_valid) begin
                result_free_valid=1;result_free_bank=bank_scan+3;
            end
        end
    end
    wire capture_done,capture_bad,cap_valid,cap_empty;
    wire [255:0] cap_data;
    (* ASYNC_REG="TRUE" *) reg cd1,cd2,cb1,cb2;
    reg [2:0] cap_settle;
    wire cap_finished=cd2==capture_request && cap_settle==7;
    wire cap_take;
    shared_capture #(.WIDTH(WIDTH),.HEIGHT(HEIGHT)) capture(
        .pix_clk(vin_clk),.rst_n(rst_n),.frame_start(wr_fsync),.in_de(wr_en),
        .in_pixel(wr_pixel),.request_toggle(capture_request),
        .done_toggle(capture_done),.bad_frame(capture_bad),.ddr_clk(ddr_clk),
        .beat_valid(cap_valid),.beat_ready(cap_take),.beat_data(cap_data),.empty(cap_empty));
    wire update_valid,update_perspective;
    reg latest_perspective;
    wire signed [15:0] update_cos,update_sin;
    reg signed [15:0] latest_cos,latest_sin;
    (* ASYNC_REG="TRUE" *) reg enable1,enable2;
    rotate_coeff_cdc coefficients(
        .src_clk(control_clk),.src_rst_n(control_rst_n),.src_valid(coeff_valid),
        .src_perspective(perspective_select),.src_cos(coeff_cos),.src_sin(coeff_sin),.dst_clk(ddr_clk),.dst_rst_n(core_rst_n),
        .dst_perspective(update_perspective),.dst_valid(update_valid),.dst_cos(update_cos),.dst_sin(update_sin));
    wire tile_rd_req,tile_rd_ready,tile_rd_valid,tile_rd_done;
    wire [ADDR_WIDTH-1:0] tile_rd_addr,tile_wr_addr;
    wire [3:0] tile_rd_len,tile_wr_len;
    wire [255:0] tile_wr_data;
    wire tile_wr_req,tile_wr_ready,tile_wr_take;
    reg tile_wr_done;
    wire renderer_done,renderer_error,renderer_busy;
    wire [ADDR_WIDTH-1:0] destination=result_bank<<22;
    fused_parallel_renderer #(.WIDTH(WIDTH),.HEIGHT(HEIGHT),.ADDR_WIDTH(ADDR_WIDTH),.INTERNAL_PERSPECTIVE(INTERNAL_PERSPECTIVE)) renderer(
        .clk(ddr_clk),.rst_n(core_rst_n),.start(phase==START_RENDER),
        .distortion_enable(DISTORTION_ENABLE && enable2),
        .cos_q15(enable2 ? latest_cos : 16'sd32767),
        .sin_q15(enable2 ? latest_sin : 16'sd0),.dst_base(destination),
        .busy(renderer_busy),.done(renderer_done),.error(renderer_error),
        .rd_req(tile_rd_req),.rd_ready(tile_rd_ready),.rd_addr(tile_rd_addr),.rd_len(tile_rd_len),
        .rd_valid(tile_rd_valid),.rd_data(axi_rdata),.rd_done(tile_rd_done),
        .wr_req(tile_wr_req),.wr_ready(tile_wr_ready),.wr_addr(tile_wr_addr),.wr_len(tile_wr_len),
        .wr_data(tile_wr_data),.wr_take(tile_wr_take),.wr_done(tile_wr_done),.frame_cycles(render_cycles),
        .perspective_select(INTERNAL_PERSPECTIVE ? (latest_perspective && enable2) : perspective_select),.perspective_req_valid(perspective_req_valid),
        .perspective_req_ready(perspective_req_ready),.perspective_out_x(perspective_out_x),.perspective_out_y(perspective_out_y),
        .perspective_rsp_valid(perspective_rsp_valid),.perspective_rsp_ready(perspective_rsp_ready),
        .perspective_inside(perspective_inside),.perspective_x_q15(perspective_x_q15),.perspective_y_q15(perspective_y_q15));

    wire frame_request,pixel_ack,display_ready,display_empty,underflow;
    wire [10:0] display_free;
    reg prepare_ack;
    (* ASYNC_REG="TRUE" *) reg fr1,fr2,pa1,pa2;
    reg display_epoch;
    localparam DISP_WAIT=0,DISP_DRAIN=1,DISP_ACK=2,DISP_RUN=3;
    reg [1:0] display_state;
    reg [17:0] display_issue;
    wire display_push;
    shared_display display(
        .pix_clk(vout_clk),.rst_n(rst_n),.frame_start(rd_fsync),.in_de(rd_en),.in_x(rd_x),
        .frame_request(frame_request),.start_ack(pixel_ack),.prepare_ack(prepare_ack),
        .frame_valid(display_valid),.ddr_clk(ddr_clk),
        .beat_valid(display_push),.beat_data(axi_rdata),.beat_ready(display_ready),
        .beat_free(display_free),.empty(display_empty),
        .out_de(out_de),.out_pixel(out_pixel),.underflow(underflow));
    (* ASYNC_REG="TRUE" *) reg uf1,uf2;
    reg protocol_error,capture_error;
    assign debug_error=protocol_error || capture_error || renderer_error || uf2;

    // Ordered outstanding reads hide DDR command latency. Each renderer lane
    // retains its cache until its response completes; display FIFO space is
    // reserved before issuing every display burst (the DDR has no RREADY).
    localparam R_IDLE=0,R_ADDR=1,R_DATA=2;
    reg [1:0] rstate;
    reg r_tile;
    reg [ADDR_WIDTH-1:0] raddr;
    reg [3:0] rlen,rcount;
    reg read_kind[0:7];
    reg [3:0] read_length[0:7];
    reg [2:0] read_head,read_tail;
    reg [3:0] read_count;
    reg [8:0] display_reserved;
    wire read_accept=axi_arvalid && axi_arready;
    wire response_valid=read_count!=0 && axi_rvalid;
    wire response_tile=read_kind[read_head];
    wire response_last=response_valid && rcount==read_length[read_head];
    wire drain_safe=display_reserved==0 && display_empty;
    wire display_req=display_state==DISP_RUN && fr2==display_epoch &&
        display_valid && display_issue<FRAME_BEATS && display_free>={2'b0,display_reserved}+11'd16;
    wire schedule_display=rstate==R_IDLE && read_count<7 && display_req;
    assign tile_rd_ready=rstate==R_IDLE && read_count<7 && !display_req;
    assign axi_arvalid=rstate==R_ADDR;
    assign axi_araddr=raddr;
    assign axi_arlen=rlen;
    assign tile_rd_valid=response_valid && response_tile;
    assign tile_rd_done=tile_rd_valid && response_last;
    assign display_push=response_valid && !response_tile;

    // Ping-pong staging: fill one complete capture burst while the other
    // burst is written. A ready slot stays owned until its last DDR beat.
    // AW still starts only after all data are staged: no WVALID is available.
    reg [255:0] cap_stage[0:31];
    reg [1:0] cap_stage_ready;
    reg cap_fill_slot,cap_drain_slot,cap_write_slot;
    reg [4:0] cap_stage_len[0:1];
    reg [4:0] cap_count;
    reg [17:0] cap_written;
    reg [255:0] cap_wdata;
    reg wbusy,aw_pending,w_tile;
    // The DDR IP has no WVALID: stage the complete 4/8-beat renderer burst
    // BEFORE asserting AW. The renderer advances during prefetch only; DDR
    // pauses cannot change the staged head. FF storage cuts RAM/lane mux -> IP.
    reg tile_prefetch;
    reg [2:0] tile_fill_count,tile_response_index;
    reg tile_issue_done,tile_response_valid;
    reg [255:0] tile_wdata0,tile_wdata1,tile_wdata2,tile_wdata3;
    reg [255:0] tile_wdata4,tile_wdata5,tile_wdata6,tile_wdata7;
    reg [ADDR_WIDTH-1:0] waddr;
    reg [3:0] wlen,wcount;
    wire cap_cmd=capture_active && cap_stage_ready[cap_drain_slot];
    wire write_take=wbusy && axi_wready;
    wire write_end=write_take && wcount==wlen;
    assign cap_take=capture_active && !cap_stage_ready[cap_fill_slot];
    assign tile_wr_ready=!wbusy && !tile_prefetch && !cap_cmd;
    assign tile_wr_take=tile_prefetch && !tile_issue_done;
    assign axi_awvalid=wbusy && aw_pending;
    assign axi_awaddr=waddr;
    assign axi_awlen=wlen;
    assign axi_wdata=w_tile ? tile_wdata0 : cap_wdata;
    assign axi_wstrb=32'hffffffff;
    always @(posedge ddr_clk) begin
        if(cap_take && cap_valid) cap_stage[{cap_fill_slot,cap_count[3:0]}]<=cap_data;
        if(!wbusy && !tile_prefetch && cap_cmd) cap_wdata<=cap_stage[{cap_drain_slot,4'b0000}];
        else if(write_take && !w_tile && wcount!=wlen)
            cap_wdata<=cap_stage[{cap_write_slot,4'b0000}+wcount+1'b1];
    end

    // Data registers deliberately have no reset and cannot infer new DRM:
    // every slot is filled before AW, and the tail shifts on each accepted beat.
    always @(posedge ddr_clk) begin
        if(tile_response_valid) begin
            case(tile_response_index)
                0:tile_wdata0<=tile_wr_data;
                1:tile_wdata1<=tile_wr_data;
                2:tile_wdata2<=tile_wr_data;
                3:tile_wdata3<=tile_wr_data;
                4:tile_wdata4<=tile_wr_data;
                5:tile_wdata5<=tile_wr_data;
                6:tile_wdata6<=tile_wr_data;
                7:tile_wdata7<=tile_wr_data;
            endcase
        end else if(write_take && w_tile) begin
            tile_wdata0<=tile_wdata1;tile_wdata1<=tile_wdata2;
            tile_wdata2<=tile_wdata3;tile_wdata3<=tile_wdata4;
            tile_wdata4<=tile_wdata5;tile_wdata5<=tile_wdata6;tile_wdata6<=tile_wdata7;
        end
    end

    wire capture_complete=capture_active && cap_finished && cap_empty &&
        cap_count==0 && cap_stage_ready==0 && !wbusy && !tile_prefetch;
    wire source_push=capture_complete && !cb2 && cap_written==FRAME_BEATS;
    wire source_pop=phase==CAPTURE && source_ready && result_free_valid;
    wire result_push=phase==RENDER && renderer_done && !renderer_error;
    wire result_pop=fr2==display_epoch && display_state==DISP_DRAIN &&
        drain_safe && pending;
    always @(posedge ddr_clk or negedge core_rst_n) begin
        if(!core_rst_n) begin
            phase<=CAPTURE;capture_request<=1;
            capture_active<=1;capture_bank<=0;render_source_bank<=0;cd1<=0;cd2<=0;cb1<=0;cb2<=0;cap_settle<=0;
            latest_cos<=32767;latest_sin<=0;latest_perspective<=0;enable1<=1;enable2<=1;
            result_bank<=3;display_bank<=5;display_valid<=0;
            source_head<=0;source_tail<=0;source_count<=0;source_queued<=0;
            result_head<=0;result_tail<=0;result_count<=0;result_queued<=0;
            have_result<=0;completed_frames<=0;display_update_toggle<=0;
            fr1<=0;fr2<=0;pa1<=0;pa2<=0;display_epoch<=0;prepare_ack<=0;
            display_state<=DISP_WAIT;display_issue<=0;uf1<=0;uf2<=0;
            rstate<=R_IDLE;r_tile<=0;raddr<=0;rlen<=0;rcount<=0;
            read_head<=0;read_tail<=0;read_count<=0;display_reserved<=0;
            cap_count<=0;cap_written<=0;wbusy<=0;aw_pending<=0;w_tile<=0;waddr<=0;wlen<=0;wcount<=0;
            cap_stage_ready<=0;cap_fill_slot<=0;cap_drain_slot<=0;cap_write_slot<=0;
            cap_stage_len[0]<=0;cap_stage_len[1]<=0;
            tile_prefetch<=0;tile_fill_count<=0;tile_issue_done<=0;tile_response_valid<=0;tile_response_index<=0;
            tile_wr_done<=0;protocol_error<=0;capture_error<=0;
        end else begin
            cd1<=capture_done;cd2<=cd1;cb1<=capture_bad;cb2<=cb1;
            enable1<=rotation_enable;enable2<=enable1;
            fr1<=frame_request;fr2<=fr1;pa1<=pixel_ack;pa2<=pa1;uf1<=underflow;uf2<=uf1;
            tile_wr_done<=0;
            tile_response_valid<=tile_wr_take;
            if(tile_wr_take)tile_response_index<=tile_fill_count;
            if(update_valid) begin latest_cos<=update_cos;latest_sin<=update_sin;latest_perspective<=update_perspective;end
            if(cd2==capture_request) begin if(cap_settle!=7) cap_settle<=cap_settle+1'b1;end
            else cap_settle<=0;

            if(fr2!=display_epoch) begin
                display_epoch<=fr2;display_state<=DISP_DRAIN;
            end else case(display_state)
                DISP_DRAIN: if(drain_safe) begin
                    // No old-bank read transaction remains when releasing it.
                    if(pending) begin
                        display_bank<=pending_bank;display_valid<=1;
                        display_update_toggle<=~display_update_toggle;
                    end
                    prepare_ack<=display_epoch;display_state<=DISP_ACK;
                end
                DISP_ACK: if(pa2==display_epoch) begin display_issue<=0;display_state<=DISP_RUN;end
                default: ;
            endcase

            case(rstate)
                R_IDLE: if(read_count<7 && display_req) begin
                    r_tile<=0;raddr<=(display_bank<<22)+(display_issue<<3);
                    rlen<=15;rstate<=R_ADDR;display_issue<=display_issue+16;
                end else if(read_count<7 && tile_rd_req) begin
                    r_tile<=1;raddr<=(render_source_bank<<22)+tile_rd_addr;rlen<=tile_rd_len;rstate<=R_ADDR;
                end
                R_ADDR: if(axi_arready) rstate<=R_IDLE;
                default: rstate<=R_IDLE;
            endcase
            if(axi_rvalid && read_count==0) protocol_error<=1;
            if(read_accept) begin
                read_kind[read_tail]<=r_tile;read_length[read_tail]<=rlen;
                read_tail<=read_tail+1'b1;
            end
            if(response_valid) begin
                if(axi_rlast!=(rcount==read_length[read_head])) protocol_error<=1;
                if(!response_tile && !display_ready) protocol_error<=1;
                if(response_last) begin rcount<=0;read_head<=read_head+1'b1;end
                else rcount<=rcount+1'b1;
            end
            case({read_accept,response_last})
                2'b10:read_count<=read_count+1'b1;
                2'b01:read_count<=read_count-1'b1;
                default:;
            endcase
            case({schedule_display,display_push})
                2'b10:display_reserved<=display_reserved+16;
                2'b01:display_reserved<=display_reserved-1'b1;
                2'b11:display_reserved<=display_reserved+15;
                default:;
            endcase

            if(cap_take && cap_valid) begin
                if(cap_count==15) begin
                    cap_stage_ready[cap_fill_slot]<=1;cap_stage_len[cap_fill_slot]<=16;
                    cap_fill_slot<=!cap_fill_slot;cap_count<=0;
                end else cap_count<=cap_count+1'b1;
            end else if(capture_active && cap_finished && cap_empty && cap_count!=0) begin
                // Only aborted or non-burst-aligned captures need a short tail.
                cap_stage_ready[cap_fill_slot]<=1;cap_stage_len[cap_fill_slot]<=cap_count;
                cap_fill_slot<=!cap_fill_slot;cap_count<=0;
            end
            if(tile_prefetch) begin
                // Publish AW only after the entire burst has been captured.
                // Any WREADY pattern is safe, including AW and W on one edge.
                if(tile_wr_take)begin
                    if(tile_fill_count==wlen)tile_issue_done<=1;
                    else tile_fill_count<=tile_fill_count+1'b1;
                end
                if(tile_response_valid && tile_response_index==wlen)begin
                    tile_prefetch<=0;wbusy<=1;aw_pending<=1;
                end
            end else if(!wbusy) begin
                if(cap_cmd) begin
                    wbusy<=1;aw_pending<=1;w_tile<=0;
                    waddr<=(capture_bank<<22)+(cap_written<<3);
                    wlen<=cap_stage_len[cap_drain_slot]-1'b1;wcount<=0;cap_write_slot<=cap_drain_slot;
                end else if(tile_wr_req) begin
                    tile_prefetch<=1;tile_fill_count<=0;tile_issue_done<=0;w_tile<=1;
                    waddr<=tile_wr_addr;wlen<=tile_wr_len;wcount<=0;
                end
            end else begin
                if(aw_pending && axi_awready) aw_pending<=0;
                if(write_take) begin
                    if(aw_pending && !axi_awready) protocol_error<=1;
                    if(axi_wlast!=(wcount==wlen)) protocol_error<=1;
                    if(write_end) begin
                        wbusy<=0;aw_pending<=0;
                        if(w_tile) tile_wr_done<=1;
                        else begin
                            cap_written<=cap_written+wlen+1'b1;
                            cap_stage_ready[cap_write_slot]<=0;cap_drain_slot<=!cap_drain_slot;
                        end
                    end else wcount<=wcount+1'b1;
                end
            end
            // Queue updates handle simultaneous producer/consumer events.
            case({source_push,source_pop})
                2'b10:source_count<=source_count+1'b1;
                2'b01:source_count<=source_count-1'b1;
                default:;
            endcase
            source_queued<=(source_queued | (source_push ? (3'b001<<capture_bank) : 3'b000)) &
                ~(source_pop ? (3'b001<<ready_bank) : 3'b000);
            if(source_push) begin
                source_queue[source_tail]<=capture_bank;source_tail<=advance(source_tail);
            end
            if(source_pop) source_head<=advance(source_head);
            case({result_push,result_pop})
                2'b10:result_count<=result_count+1'b1;
                2'b01:result_count<=result_count-1'b1;
                default:;
            endcase
            result_queued<=(result_queued | (result_push ? (3'b001<<(result_bank-3)) : 3'b000)) &
                ~(result_pop ? (3'b001<<(pending_bank-3)) : 3'b000);
            if(result_push) begin
                result_queue[result_tail]<=result_bank-3;result_tail<=advance(result_tail);
            end
            if(result_pop) result_head<=advance(result_head);

            // Never request the next input frame until the previous FIFO and
            // its final DDR write have completely drained.
            if(capture_complete) begin
                if(cb2 || cap_written!=FRAME_BEATS) begin
                    capture_error<=1;capture_request<=!capture_request;cap_written<=0;cap_settle<=0;
                end else capture_active<=0;
            end else if(!capture_active && source_free_valid) begin
                capture_bank<=source_free_bank;capture_active<=1;
                capture_request<=!capture_request;cap_written<=0;cap_settle<=0;
            end
            case(phase)
                CAPTURE: if(source_pop) begin
                    render_source_bank<=ready_bank;result_bank<=result_free_bank;phase<=START_RENDER;
                end
                START_RENDER: phase<=RENDER;
                RENDER: if(renderer_done) begin
                    phase<=CAPTURE;
                    if(!renderer_error) begin
                        have_result<=1;completed_frames<=completed_frames+1'b1;
                    end
                end
                default:phase<=CAPTURE;
            endcase
        end
    end
endmodule
`default_nettype wire
