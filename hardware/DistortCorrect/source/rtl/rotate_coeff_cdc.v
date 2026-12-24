`timescale 1ns/1ps
// Both domains share asynchronous reset assertion. The payload is held until ACK.
module rotate_coeff_cdc (
    input wire src_clk,src_rst_n,
    input wire src_valid,
    input wire src_perspective,
    input wire signed [15:0] src_cos,src_sin,
    input wire dst_clk,dst_rst_n,
    output reg dst_valid,
    output reg dst_perspective,
    output reg signed [15:0] dst_cos,dst_sin
);
    reg request,acknowledge;
    reg ack_meta,ack_sync,req_meta,req_sync;
    reg pending;
    reg [32:0] latest,held;
    always @(posedge src_clk or negedge src_rst_n) begin
        if(!src_rst_n) begin
            request<=0;ack_meta<=0;ack_sync<=0;pending<=0;
            latest<=33'h07fff0000;held<=33'h07fff0000;
        end else begin
            ack_meta<=acknowledge;ack_sync<=ack_meta;
            if(src_valid) begin latest<={src_perspective,src_cos,src_sin};pending<=1;end
            if(request==ack_sync && (src_valid || pending)) begin
                held<=src_valid ? {src_perspective,src_cos,src_sin} : latest;
                request<=!request;pending<=0;
            end
        end
    end
    always @(posedge dst_clk or negedge dst_rst_n) begin
        if(!dst_rst_n) begin
            req_meta<=0;req_sync<=0;acknowledge<=0;dst_valid<=0;
            dst_cos<=32767;dst_sin<=0;dst_perspective<=0;
        end else begin
            req_meta<=request;req_sync<=req_meta;dst_valid<=0;
            if(req_sync!=acknowledge) begin
                {dst_perspective,dst_cos,dst_sin}<=held;dst_valid<=1;acknowledge<=req_sync;
            end
        end
    end
endmodule
