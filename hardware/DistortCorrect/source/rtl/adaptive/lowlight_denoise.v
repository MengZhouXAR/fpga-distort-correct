`timescale 1ns/1ps
`default_nettype none
// Cross median BEFORE adaptive brightness. One pixel/clock, two line RAMs.
// Per-channel median of N,S,W,E,C; invalid neighbors repeat the center.
// Darkest frame: 3/4 median + 1/4 original. Normal light: original.
module lowlight_denoise #(
    parameter integer TOTAL_WIDTH=2200,
    parameter VS_ACTIVE=1'b0
)(
    input wire clk,rst_n,enable,
    input wire [10:0] gamma_position,
    input wire vs_in,hs_in,de_in,
    input wire [7:0] r_in,g_in,b_in,
    output reg vs_out,hs_out,de_out,
    output reg [7:0] r_out,g_out,b_out
);
    reg [26:0] row0;
    wire [26:0] row1,row2;
    lowlight_line_delay #(.H(TOTAL_WIDTH),.VS_ACTIVE(VS_ACTIVE)) line1(
        clk,rst_n,{vs_in,hs_in,de_in,r_in,g_in,b_in},row1);
    lowlight_line_delay #(.H(TOTAL_WIDTH-1),.VS_ACTIVE(VS_ACTIVE)) line2(
        clk,rst_n,row1,row2);
    reg [26:0] left0,left1,left2,older1;
    reg [26:0] north,south,west,east,center;
    reg [2:0] sync2,sync3,sync4,sync5;
    reg [23:0] center2,center3,center4;
    reg [3:0] amount2,amount3,amount4;
    reg [3:0] frame_amount;
    reg vs_d;
    wire [10:0] lift=gamma_position<11'd512 ? 11'd512-gamma_position : 11'd0;
    wire [12:0] triple_lift={1'b0,lift,1'b0}+{2'b0,lift};
    wire [3:0] desired_amount=enable ? triple_lift[10:7] : 4'd0;
    reg [7:0] lo_ns[0:2],hi_ns[0:2],lo_we[0:2],hi_we[0:2];
    reg [7:0] middle_a[0:2],middle_b[0:2],median[0:2];
    reg signed [13:0] mixed[0:2];
    wire [23:0] n=north[24] ? north[23:0] : center[23:0];
    wire [23:0] s=south[24] ? south[23:0] : center[23:0];
    wire [23:0] w=west[24] ? west[23:0] : center[23:0];
    wire [23:0] e=east[24] ? east[23:0] : center[23:0];
    function [7:0] median3;
        input reg [7:0] a,b,c;
        begin
            if(a>b) median3=b>c ? b : (a>c ? c : a);
            else median3=a>c ? a : (b>c ? c : b);
        end
    endfunction
    integer j;
    always @(posedge clk or negedge rst_n) begin
        if(!rst_n) begin
            row0<={!VS_ACTIVE,26'd0};
            left0<={!VS_ACTIVE,26'd0};left1<={!VS_ACTIVE,26'd0};left2<={!VS_ACTIVE,26'd0};older1<={!VS_ACTIVE,26'd0};
            north<={!VS_ACTIVE,26'd0};south<={!VS_ACTIVE,26'd0};west<={!VS_ACTIVE,26'd0};east<={!VS_ACTIVE,26'd0};center<={!VS_ACTIVE,26'd0};
            vs_d<=!VS_ACTIVE;frame_amount<=0;
            amount2<=0;amount3<=0;amount4<=0;
            sync2<={!VS_ACTIVE,2'd0};sync3<={!VS_ACTIVE,2'd0};sync4<={!VS_ACTIVE,2'd0};sync5<={!VS_ACTIVE,2'd0};
            center2<=0;center3<=0;center4<=0;
            vs_out<=!VS_ACTIVE;hs_out<=0;de_out<=0;r_out<=0;g_out<=0;b_out<=0;
            for(j=0;j<3;j=j+1)begin
                lo_ns[j]<=0;hi_ns[j]<=0;lo_we[j]<=0;hi_we[j]<=0;
                middle_a[j]<=0;middle_b[j]<=0;median[j]<=0;mixed[j]<=0;
            end
        end else begin
            row0<={vs_in,hs_in,de_in,r_in,g_in,b_in};
            left0<=row0;left1<=row1;left2<=row2;older1<=left1;
            north<=left2;south<=left0;west<=older1;east<=row1;center<=left1;
            // Lock strength at the CENTER's VS, not at the next raw frame.
            vs_d<=center[26];
            if(center[26]==VS_ACTIVE && vs_d!=VS_ACTIVE)frame_amount<=desired_amount;
            // Stage 1: sort opposite neighbors, independently for R/G/B.
            for(j=0;j<3;j=j+1)begin
                lo_ns[j]<=n[8*j+:8]<s[8*j+:8] ? n[8*j+:8] : s[8*j+:8];
                hi_ns[j]<=n[8*j+:8]>s[8*j+:8] ? n[8*j+:8] : s[8*j+:8];
                lo_we[j]<=w[8*j+:8]<e[8*j+:8] ? w[8*j+:8] : e[8*j+:8];
                hi_we[j]<=w[8*j+:8]>e[8*j+:8] ? w[8*j+:8] : e[8*j+:8];
            end
            sync2<=center[26:24];center2<=center[23:0];amount2<=frame_amount;
            // Stage 2: retain the two middle values of the four neighbors.
            for(j=0;j<3;j=j+1)begin
                middle_a[j]<=lo_ns[j]>lo_we[j] ? lo_ns[j] : lo_we[j];
                middle_b[j]<=hi_ns[j]<hi_we[j] ? hi_ns[j] : hi_we[j];
            end
            sync3<=sync2;center3<=center2;amount3<=amount2;
            // Stage 3: center completes the exact five-sample median.
            for(j=0;j<3;j=j+1)median[j]<=median3(middle_a[j],middle_b[j],center3[8*j+:8]);
            sync4<=sync3;center4<=center3;amount4<=amount3;
            // Stage 4: convex blend, rounded; coefficient is 0..12 / 16.
            for(j=0;j<3;j=j+1)
                mixed[j]<=$signed({2'd0,center4[8*j+:8],4'd0})+
                    ($signed({1'b0,median[j]})-$signed({1'b0,center4[8*j+:8]}))*$signed({1'b0,amount4})+14'sd8;
            sync5<=sync4;
            // Stage 5: exactly TOTAL_WIDTH+7 clocks, identical sync and bypass.
            {vs_out,hs_out,de_out}<=sync5;
            b_out<=sync5[0] ? mixed[0][11:4] : 8'd0;
            g_out<=sync5[0] ? mixed[1][11:4] : 8'd0;
            r_out<=sync5[0] ? mixed[2][11:4] : 8'd0;
        end
    end
endmodule

// Prefetch a different address; output register gives an exact H-clock delay.
// No RAM reset and no read-during-write ambiguity. Cascading H then H-1
// compensates the sampling register and gives exactly two raster lines.
module lowlight_line_delay #(
    parameter integer H=2200,
    parameter VS_ACTIVE=1'b0
)(input wire clk,rst_n,input wire [26:0] din,output reg [26:0] dout);
    localparam A=$clog2(H);
    reg [26:0] memory[0:H-1];
    reg [A-1:0] pointer;
    wire [A-1:0] next_pointer=pointer==H-1 ? {A{1'b0}} : pointer+1'b1;
    reg [26:0] prefetch;
    reg [A:0] filled;
    always @(posedge clk) begin
        if(rst_n) begin
            memory[pointer]<=din;
            prefetch<=memory[next_pointer];
        end
    end
    always @(posedge clk or negedge rst_n) begin
        if(!rst_n) begin pointer<=0;filled<=0;dout<={!VS_ACTIVE,26'd0};end
        else begin
            pointer<=next_pointer;
            if(filled<H)filled<=filled+1'b1;
            dout<=filled>=H ? prefetch : {!VS_ACTIVE,26'd0};
        end
    end
endmodule
`default_nettype wire
