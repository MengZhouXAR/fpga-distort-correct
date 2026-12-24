`timescale 1ns/1ps
`default_nettype none

// KEY0 debounce and display-mode toggle.
// The board's KEY0 is an externally pulled-up, active-low mechanical key.
// The input is synchronized into the pixel clock domain before debouncing.
module key0_display_toggle #(
    parameter integer CLK_HZ      = 148500000,
    parameter integer DEBOUNCE_MS = 20
) (
    input  wire clk,
    input  wire rst_n,
    input  wire key0_n,
    output reg  show_processed
);
    // Keep the default at approximately 20 ms for the existing 148.5 MHz
    // pixel clock.  The parameters also make the small block easy to unit
    // test at a much slower simulation clock without changing RTL behavior.
    localparam integer DEBOUNCE_CYCLES = (CLK_HZ / 1000) * DEBOUNCE_MS;
    localparam [21:0] DEBOUNCE_LIMIT = DEBOUNCE_CYCLES - 1;

    (* ASYNC_REG = "TRUE" *) reg key0_meta;
    (* ASYNC_REG = "TRUE" *) reg key0_sync;
    reg key0_stable;
    reg [21:0] debounce_count;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            key0_meta      <= 1'b1;
            key0_sync      <= 1'b1;
            key0_stable    <= 1'b1;
            debounce_count <= 22'd0;
            // Power-up/reset default: show the fully processed frame.
            show_processed <= 1'b1;
        end else begin
            // KEY0 input synchronizer.
            key0_meta <= key0_n;
            key0_sync <= key0_meta;

            // KEY0 debounce: accept a new level only after it remains stable
            // for approximately DEBOUNCE_MS.  The stable-high to stable-low
            // transition is the one-shot active-low press event.
            if (key0_sync == key0_stable) begin
                debounce_count <= 22'd0;
            end else if (debounce_count == DEBOUNCE_LIMIT) begin
                if (key0_stable && !key0_sync)
                    show_processed <= ~show_processed;
                key0_stable    <= key0_sync;
                debounce_count <= 22'd0;
            end else begin
                debounce_count <= debounce_count + 1'b1;
            end
        end
    end
endmodule

`default_nettype wire
