`timescale 1ns/1ps
`default_nettype none
// Capture the external pixel bus before gamma LUTs and frame statistics.
// All video signals have the same one-clock latency; no image storage.
module hdmi_input_register (
    input wire clk, rst_n,
    input wire vs_in, hs_in, de_in,
    input wire [7:0] r_in, g_in, b_in,
    output reg vs_out, hs_out, de_out,
    output reg [7:0] r_out, g_out, b_out
);
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            vs_out <= 1'b1; hs_out <= 1'b0; de_out <= 1'b0;
            r_out <= 8'd0; g_out <= 8'd0; b_out <= 8'd0;
        end else begin
            vs_out <= vs_in; hs_out <= hs_in; de_out <= de_in;
            r_out <= r_in; g_out <= g_in; b_out <= b_in;
        end
    end
endmodule
`default_nettype wire
