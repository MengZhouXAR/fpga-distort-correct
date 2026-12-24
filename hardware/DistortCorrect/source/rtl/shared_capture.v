`timescale 1ns/1ps
`default_nettype none
// One complete source frame per request. The frame-store owner chooses a
// free source bank and requests the next frame after this capture drains.
module shared_capture #(parameter WIDTH=1920, HEIGHT=1080)(
    input wire pix_clk, rst_n, frame_start, in_de,
    input wire [15:0] in_pixel,
    input wire request_toggle,
    output reg done_toggle, output reg bad_frame,
    input wire ddr_clk,
    output wire beat_valid, input wire beat_ready,
    output wire [255:0] beat_data, output wire empty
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
    (* ASYNC_REG="TRUE" *) reg rq1,rq2;
    reg accepted,active,fs_q,de_q;
    reg [11:0] x,y;
    reg [255:0] pack;
    wire fifo_ready;
    wire push=active && in_de && x[3:0]==15;
    wire [255:0] packed_word={in_pixel,pack[239:0]};
    shared_async_fifo #(.WIDTH(256),.ABITS(9)) fifo(
        .wclk(pix_clk),.wrst_n(pixel_rst_n),.wvalid(push),.wready(fifo_ready),
        .wdata(packed_word),.wfree(),.wr_empty(),
        .rclk(ddr_clk),.rrst_n(core_rst_n),.rvalid(beat_valid),
        .rready(beat_ready),.rdata(beat_data),.rd_empty(empty));
    always @(posedge pix_clk or negedge pixel_rst_n) begin
        if(!pixel_rst_n) begin
            rq1<=0;rq2<=0;accepted<=0;done_toggle<=0;active<=0;
            fs_q<=0;de_q<=0;x<=0;y<=0;bad_frame<=0;pack<=0;
        end else begin
            rq1<=request_toggle;rq2<=rq1;fs_q<=frame_start;de_q<=in_de;
            if(frame_start && !fs_q) begin
                if(active) begin active<=0;bad_frame<=1;done_toggle<=accepted;end
                else if(rq2!=accepted) begin
                    accepted<=rq2;active<=1;x<=0;y<=0;bad_frame<=0;
                end
            end else if(active) begin
                if(in_de) begin
                    pack[x[3:0]*16 +: 16]<=in_pixel;
                    x<=x+1'b1;
                    if(x>=WIDTH || y>=HEIGHT || (push && !fifo_ready)) begin
                        active<=0;bad_frame<=1;done_toggle<=accepted;
                    end else if(x==WIDTH-1 && y==HEIGHT-1) begin
                        active<=0;done_toggle<=accepted;
                    end
                end else if(de_q) begin
                    if(x!=WIDTH) begin active<=0;bad_frame<=1;done_toggle<=accepted;end
                    x<=0;y<=y+1'b1;
                end
            end
        end
    end
endmodule
`default_nettype wire
