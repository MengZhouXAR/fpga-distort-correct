`timescale 1ns/1ps
`default_nettype none
// Three-phase blanking handshake: request -> drain/prepare -> pixel ACK.
// DDR MUST NOT send the next frame before pixel ACK, otherwise flushing
// the old frame could accidentally discard the first beats of the new one.
module shared_display(
    input wire pix_clk,rst_n,frame_start,in_de,
    input wire [11:0] in_x,
    output reg frame_request, output reg start_ack,
    input wire prepare_ack, input wire frame_valid,
    input wire ddr_clk,beat_valid,input wire [255:0] beat_data,
    output wire beat_ready,output wire [10:0] beat_free,output wire empty,
    output reg out_de,output reg [15:0] out_pixel,
    output reg underflow
);
    // Assert asynchronously; release only after two local clock edges.
    (* ASYNC_REG="TRUE" *) reg [1:0] pixel_release;
    always @(posedge pix_clk or negedge rst_n)
        if(!rst_n) pixel_release<=2'b00;
        else pixel_release<={ pixel_release[0],1'b1 };
    wire pixel_rst_n=pixel_release[1];
    // Assert asynchronously; release only after two local clock edges.
    (* ASYNC_REG="TRUE" *) reg [1:0] core_release;
    always @(posedge ddr_clk or negedge rst_n)
        if(!rst_n) core_release<=2'b00;
        else core_release<={ core_release[0],1'b1 };
    wire core_rst_n=core_release[1];
    (* ASYNC_REG="TRUE" *) reg prep1,prep2,valid1,valid2;
    reg fs_q,flushing,active,de1;
    reg [15:0] pixel1;
    wire valid,read_empty;
    wire [255:0] data;
    wire pop=flushing || (active && in_de && in_x[3:0]==15);
    shared_async_fifo #(.WIDTH(256),.ABITS(10)) fifo(
        .wclk(ddr_clk),.wrst_n(core_rst_n),.wvalid(beat_valid),.wready(beat_ready),
        .wdata(beat_data),.wfree(beat_free),.wr_empty(empty),
        .rclk(pix_clk),.rrst_n(pixel_rst_n),.rvalid(valid),.rready(pop),
        .rdata(data),.rd_empty(read_empty));
    always @(posedge pix_clk or negedge pixel_rst_n) begin
        if(!pixel_rst_n) begin
            frame_request<=0;start_ack<=0;prep1<=0;prep2<=0;valid1<=0;valid2<=0;fs_q<=0;
            flushing<=0;active<=0;de1<=0;out_de<=0;pixel1<=0;out_pixel<=0;underflow<=0;
        end else begin
            prep1<=prepare_ack;prep2<=prep1;valid1<=frame_valid;valid2<=valid1;fs_q<=frame_start;
            de1<=in_de;out_de<=de1;out_pixel<=pixel1;
            pixel1<=active && valid ? data[in_x[3:0]*16 +:16] : 16'd0;
            if(frame_start && !fs_q) begin
                frame_request<=!frame_request;flushing<=1;active<=0;
            end else if(flushing && prep2==frame_request) begin
                flushing<=0;start_ack<=frame_request;active<=valid2;
            end else if(active && in_de && !valid) begin
                // Never shift all following pixels after a missing beat.
                // Blank the remainder and recover at the next frame boundary.
                underflow<=1;active<=0;
            end
        end
    end
endmodule
`default_nettype wire
