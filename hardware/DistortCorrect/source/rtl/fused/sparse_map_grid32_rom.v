`timescale 1ns/1ps
// Four parity banks of SHARED nodes, not four duplicated nodes per cell.
// This reduces the inferred ROM from 2048x144 bits to four 1024x36 banks.
// Each bank is read once per clock. Low parity bits select corner ordering.
module sparse_map_grid32_rom #(
 parameter BANK0_FILE="map_grid32_q6_cells_144.hex.bank0.hex",
 parameter BANK1_FILE="map_grid32_q6_cells_144.hex.bank1.hex",
 parameter BANK2_FILE="map_grid32_q6_cells_144.hex.bank2.hex",
 parameter BANK3_FILE="map_grid32_q6_cells_144.hex.bank3.hex"
)(input wire clk,en,input wire [5:0] cell_x,cell_y,
 output reg valid,output reg [143:0] cell_data);
 reg [35:0] bank0[0:1023],bank1[0:1023],bank2[0:1023],bank3[0:1023];
 reg [35:0] b0,b1,b2,b3;
 reg [1:0] parity;
 wire [9:0] x_even={5'd0,cell_x[5:1]}+cell_x[0];
 wire [9:0] x_odd={5'd0,cell_x[5:1]};
 wire [9:0] y_even=({5'd0,cell_y[5:1]}+cell_y[0])*10'd31;
 wire [9:0] y_odd={5'd0,cell_y[5:1]}*10'd31;
 initial begin
  // PDS 2022.2 does not synthesize a readmemh file name produced by
  // Verilog string concatenation. Keep four explicit parameters instead.
  $readmemh(BANK0_FILE,bank0);
  $readmemh(BANK1_FILE,bank1);
  $readmemh(BANK2_FILE,bank2);
  $readmemh(BANK3_FILE,bank3);
 end
 always @(posedge clk) begin
  valid<=en && cell_x<60 && cell_y<34;
  if(en && cell_x<60 && cell_y<34) begin
   b0<=bank0[y_even+x_even]; b1<=bank1[y_even+x_odd];
   b2<=bank2[y_odd+x_even]; b3<=bank3[y_odd+x_odd];
   parity<={cell_y[0],cell_x[0]};
  end
 end
 always @* begin
  case(parity)
   0: cell_data={b3,b2,b1,b0};
   1: cell_data={b2,b3,b0,b1};
   2: cell_data={b1,b0,b3,b2};
   3: cell_data={b0,b1,b2,b3};
   default: cell_data=0;
  endcase
 end
endmodule
