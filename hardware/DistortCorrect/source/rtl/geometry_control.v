`timescale 1ns/1ps
`default_nettype none
// KEY0 short RELEASE compares raw/processed; hold 0.8s switches rotation/yaw.
// UART 01 changes the active mode's angle; 02/03 also select yaw/rotation.
module geometry_control #(parameter CLK_HZ=27000000,DEBOUNCE_MS=20,LONG_MS=800)(
 input wire clk,rst_n,key_n,packet_valid,input wire [1:0] command,
 input wire signed [15:0] raw_cos,raw_sin,
 output reg show_processed,perspective_select,output reg coeff_valid,
 output wire signed [15:0] coeff_cos,coeff_sin
);
 localparam DB_LIMIT=(CLK_HZ/1000)*DEBOUNCE_MS-1;
 localparam LONG_LIMIT=(CLK_HZ/1000)*LONG_MS-1;
 (* ASYNC_REG="TRUE" *) reg key_meta,key_sync;
 reg stable,long_sent;
 reg [21:0] debounce;
 reg [25:0] duration;
 wire key_change=key_sync!=stable && debounce==DB_LIMIT;
 wire long_press=!stable && !long_sent && duration==LONG_LIMIT;
 wire wants_perspective=command==2 || (command==1 && perspective_select);
 wire signed [16:0] sin_ext={raw_sin[15],raw_sin};
 wire signed [16:0] sin_mag=sin_ext<0 ? -sin_ext : sin_ext;
 wire yaw_allowed=raw_cos>=16'sd28378 && sin_mag<=17'sd16384;
 wire yaw_update=packet_valid && wants_perspective && yaw_allowed;
 wire rotation_update=packet_valid && !wants_perspective;
 wire signed [15:0] calibrated_cos,calibrated_sin;
 wire calibrated_valid;
 reg signed [15:0] rotation_cos,rotation_sin,yaw_cos,yaw_sin;
 rotation_angle_calibration calibration(
  .clk(clk),.rst_n(rst_n),.raw_cos(raw_cos),.raw_sin(raw_sin),.raw_valid(yaw_update),
  .cal_cos(calibrated_cos),.cal_sin(calibrated_sin),.cal_valid(calibrated_valid));
 assign coeff_cos=perspective_select ? yaw_cos : rotation_cos;
 assign coeff_sin=perspective_select ? yaw_sin : rotation_sin;
 always @(posedge clk or negedge rst_n) begin
  if(!rst_n) begin
   key_meta<=1;key_sync<=1;stable<=1;long_sent<=0;debounce<=0;duration<=0;
   show_processed<=1;perspective_select<=0;coeff_valid<=0;
   rotation_cos<=32767;rotation_sin<=0;
   // Calibrated command zero is -1 degree; do not assume perfect installation.
   yaw_cos<=32763;yaw_sin<=-16'sd572;
  end else begin
   key_meta<=key_n;key_sync<=key_meta;coeff_valid<=0;
   if(key_sync==stable) debounce<=0;
   else if(key_change) begin
    stable<=key_sync;debounce<=0;
    if(!key_sync) begin duration<=0;long_sent<=0;end
    else begin if(!long_sent) show_processed<=!show_processed;duration<=0;end
   end else debounce<=debounce+1'b1;
   if(!stable && !long_sent && !key_change) duration<=duration+1'b1;
   if(long_press) begin
    perspective_select<=!perspective_select;coeff_valid<=1;show_processed<=1;long_sent<=1;
   end
   if(rotation_update) begin
    rotation_cos<=raw_cos;rotation_sin<=raw_sin;coeff_valid<=1;
    if(command==3) begin perspective_select<=0;show_processed<=1;end
   end
   // Select at command acceptance; a late calibration result cannot steal
   // the mode back after a later rotation command or a long key press.
   if(yaw_update && command==2) begin
    perspective_select<=1;show_processed<=1;coeff_valid<=1;
   end
   if(calibrated_valid) begin
    yaw_cos<=calibrated_cos;yaw_sin<=calibrated_sin;
    if(perspective_select && !rotation_update && !long_press) coeff_valid<=1;
   end
  end
 end
endmodule
`default_nettype wire
