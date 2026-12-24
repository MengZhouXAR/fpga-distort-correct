`ifndef FUSED_FPS_OSD_V
`define FUSED_FPS_OSD_V
`timescale 1ns/1ps
// Count newly committed complete render results, never repeated HDMI frames.
// 27 MHz oscillator defines seconds; RGB888/HS/VS/DE all delay 2 clocks.
// A later HDMI scan underrun is not subtracted: this measures result updates.
// No framebuffer, multiplier, divider or block RAM is required for this OSD.
`default_nettype none
module fused_fps_osd #(
    parameter integer SYS_CLK_HZ=27000000,
    parameter integer OSD_X=1792, OSD_Y=16
)(
    input wire sys_clk,rst_n,pix_clk,
    input wire frame_toggle,enable,
    input wire vs_in,hs_in,de_in,
    input wire [23:0] rgb_in,
    output reg vs_out,hs_out,de_out,
    output reg [23:0] rgb_out
);
    (* ASYNC_REG="TRUE" *) reg [1:0] sys_reset;
    reg [25:0] second_counter;
    reg second_toggle;
    always @(posedge sys_clk or negedge rst_n)
      if(!rst_n) sys_reset<=0;
      else sys_reset<={sys_reset[0],1'b1};
    always @(posedge sys_clk or negedge sys_reset[1]) begin
      if(!sys_reset[1]) begin second_counter<=0;second_toggle<=0;end
      else if(second_counter==SYS_CLK_HZ-1) begin
        second_counter<=0;second_toggle<=~second_toggle;
      end else second_counter<=second_counter+1'b1;
    end
    (* ASYNC_REG="TRUE" *) reg [2:0] second_sync;
    wire second_tick=second_sync[2]^second_sync[1];
    (* ASYNC_REG="TRUE" *) reg [2:0] frame_sync;
    wire new_frame=frame_sync[2]^frame_sync[1];
    reg [3:0] count_tens,count_ones;
    reg [3:0] measured_tens,measured_ones;
    wire good_new_frame=new_frame;
    wire saturated=(count_tens==9 && count_ones==9);
    wire [3:0] next_ones=(!good_new_frame || saturated)?count_ones:
                                ((count_ones==9)?4'd0:count_ones+1'b1);
    wire [3:0] next_tens=(good_new_frame && !saturated && count_ones==9)?
                                count_tens+1'b1:count_tens;
    always @(posedge pix_clk or negedge rst_n) begin
      if(!rst_n) begin
        second_sync<=0;frame_sync<=0;count_tens<=0;count_ones<=0;
        measured_tens<=0;measured_ones<=0;
      end else begin
        second_sync<={second_sync[1:0],second_toggle};
        // Source holds each toggle until the next result, many pixel clocks later.
        frame_sync<={frame_sync[1:0],frame_toggle};
        if(second_tick) begin
          measured_tens<=next_tens;measured_ones<=next_ones;
          count_tens<=0;count_ones<=0;
        end else begin count_tens<=next_tens;count_ones<=next_ones;end
      end
    end

    reg vs_prev,de_prev,show_osd;
    reg [11:0] x,y;
    reg [3:0] shown_tens,shown_ones;
    always @(posedge pix_clk or negedge rst_n) begin
      if(!rst_n) begin
        vs_prev<=0;de_prev<=0;x<=0;y<=0;show_osd<=0;shown_tens<=0;shown_ones<=0;
      end else begin
        vs_prev<=vs_in;de_prev<=de_in;
        if(!de_in) x<=0;else x<=x+1'b1;
        if(vs_in && !vs_prev) begin
          y<=0;show_osd<=enable;
          // Only change text during vertical blanking.
          shown_tens<=second_tick?next_tens:measured_tens;
          shown_ones<=second_tick?next_ones:measured_ones;
        end else if(de_prev && !de_in) y<=y+1'b1;
      end
    end
    function [34:0] glyph;
      input reg [3:0] code;
      begin
        case(code)
          0:glyph={5'b01110,5'b10001,5'b10011,5'b10101,5'b11001,5'b10001,5'b01110};
          1:glyph={5'b00100,5'b01100,5'b00100,5'b00100,5'b00100,5'b00100,5'b01110};
          2:glyph={5'b01110,5'b10001,5'b00001,5'b00010,5'b00100,5'b01000,5'b11111};
          3:glyph={5'b11110,5'b00001,5'b00001,5'b01110,5'b00001,5'b00001,5'b11110};
          4:glyph={5'b00010,5'b00110,5'b01010,5'b10010,5'b11111,5'b00010,5'b00010};
          5:glyph={5'b11111,5'b10000,5'b10000,5'b11110,5'b00001,5'b00001,5'b11110};
          6:glyph={5'b01110,5'b10000,5'b10000,5'b11110,5'b10001,5'b10001,5'b01110};
          7:glyph={5'b11111,5'b00001,5'b00010,5'b00100,5'b01000,5'b01000,5'b01000};
          8:glyph={5'b01110,5'b10001,5'b10001,5'b01110,5'b10001,5'b10001,5'b01110};
          9:glyph={5'b01110,5'b10001,5'b10001,5'b01111,5'b00001,5'b00001,5'b01110};
          10:glyph={5'b11111,5'b10000,5'b10000,5'b11110,5'b10000,5'b10000,5'b10000}; // F
          11:glyph={5'b11110,5'b10001,5'b10001,5'b11110,5'b10000,5'b10000,5'b10000}; // P
          12:glyph={5'b01111,5'b10000,5'b10000,5'b01110,5'b00001,5'b00001,5'b11110}; // S
          13:glyph={5'b00000,5'b00100,5'b00100,5'b00000,5'b00100,5'b00100,5'b00000}; // :
          default:glyph=0;
        endcase
      end
    endfunction
    wire [11:0] dx=x-OSD_X,dy=y-OSD_Y;
    reg [3:0] char_code;
    always @* begin
      case(dx[6:4])
        0:char_code=10;1:char_code=11;2:char_code=12;3:char_code=13;
        5:char_code=shown_tens;6:char_code=shown_ones;
        default:char_code=14;
      endcase
    end
    wire [34:0] bitmap=glyph(char_code);
    reg [4:0] font_row;
    always @* begin
      case(dy[3:1])
        0:font_row=bitmap[34:30];1:font_row=bitmap[29:25];2:font_row=bitmap[24:20];
        3:font_row=bitmap[19:15];4:font_row=bitmap[14:10];5:font_row=bitmap[9:5];
        6:font_row=bitmap[4:0];default:font_row=0;
      endcase
    end
    reg panel_q,ink_valid_q,vs_q,hs_q,de_q;
    reg [2:0] col_q;
    reg [4:0] row_q;
    reg [23:0] rgb_q;
    reg ink_q;
    always @* begin
      case(col_q)
        0:ink_q=row_q[4];1:ink_q=row_q[3];2:ink_q=row_q[2];
        3:ink_q=row_q[1];4:ink_q=row_q[0];default:ink_q=0;
      endcase
    end
    always @(posedge pix_clk or negedge rst_n) begin
      if(!rst_n) begin
        panel_q<=0;ink_valid_q<=0;vs_q<=0;hs_q<=0;de_q<=0;col_q<=0;row_q<=0;rgb_q<=0;
        vs_out<=0;hs_out<=0;de_out<=0;rgb_out<=0;
      end else begin
        panel_q<=show_osd && de_in && x>=OSD_X && x<OSD_X+112 && y>=OSD_Y && y<OSD_Y+16;
        ink_valid_q<=dx[3:1]<5 && dy<14;
        row_q<=font_row;col_q<=dx[3:1];
        rgb_q<=rgb_in;vs_q<=vs_in;hs_q<=hs_in;de_q<=de_in;
        vs_out<=vs_q;hs_out<=hs_q;de_out<=de_q;
        rgb_out<=panel_q?((ink_valid_q && ink_q)?24'hffffff:24'h000000):rgb_q;
      end
    end
endmodule
`default_nettype wire

`endif
