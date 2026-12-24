`timescale 1ns/1ps
`default_nettype none
// Synchronous block-RAM read, held output. Gray pointers advance only on
// consumption, so wr_empty also accounts for the prefetched output word.
module shared_async_fifo #(parameter WIDTH=256, ABITS=9)(
    input wire wclk, wrst_n, wvalid, output wire wready,
    input wire [WIDTH-1:0] wdata,
    output wire [ABITS:0] wfree, output wire wr_empty,
    input wire rclk, rrst_n, output reg rvalid,
    input wire rready, output reg [WIDTH-1:0] rdata,
    output wire rd_empty
);
    reg [WIDTH-1:0] mem[0:(1<<ABITS)-1];
    reg [ABITS:0] wb,wg,rb,rg;
    (* ASYNC_REG="TRUE" *) reg [ABITS:0] rg1,rg2,wg1,wg2;
    wire [ABITS:0] wn=wb+1'b1, rn=rb+1'b1;
    wire [ABITS:0] rng=(rn>>1)^rn;
    wire next_available=rng!=wg2;
    wire full=wg=={~rg2[ABITS:ABITS-1],rg2[ABITS-2:0]};
    wire empty=rg==wg2;
    function [ABITS:0] ungray;
        input [ABITS:0] g;
        integer k;
        begin
            ungray[ABITS]=g[ABITS];
            for(k=ABITS-1;k>=0;k=k-1) ungray[k]=ungray[k+1]^g[k];
        end
    endfunction
    assign wready=!full;
    assign wfree=(1<<ABITS)-(wb-ungray(rg2));
    assign wr_empty=(wg==rg2);
    assign rd_empty=empty && !rvalid;
    always @(posedge wclk) if(wrst_n && wvalid && wready) mem[wb[ABITS-1:0]]<=wdata;
    always @(posedge wclk or negedge wrst_n)
        if(!wrst_n) begin wb<=0;wg<=0;rg1<=0;rg2<=0;end
        else begin
            rg1<=rg;rg2<=rg1;
            if(wvalid && wready) begin wb<=wn;wg<=(wn>>1)^wn;end
        end
    // No reset on the RAM data register: preserve block-RAM inference.
    always @(posedge rclk)
        if(rvalid && rready && next_available) rdata<=mem[rn[ABITS-1:0]];
        else if(!rvalid && !empty) rdata<=mem[rb[ABITS-1:0]];
    always @(posedge rclk or negedge rrst_n)
        if(!rrst_n) begin rb<=0;rg<=0;wg1<=0;wg2<=0;rvalid<=0;end
        else begin
            wg1<=wg;wg2<=wg1;
            if(rvalid && rready) begin rb<=rn;rg<=rng;rvalid<=next_available;end
            else if(!rvalid && !empty) rvalid<=1;
        end
endmodule
`default_nettype wire
