`timescale 1ns/1ps
// Continuous piecewise calibration. Integer calibration anchors are unchanged.
// Q12 fractional interpolation uses a serial divider and shift/add multiplier:
// no frame RAM, DSP multiplier or combinational division. Latest pending wins.
module rotation_angle_calibration (
 input wire clk,rst_n,
 input wire signed [15:0] raw_cos,raw_sin,
 input wire raw_valid,
 output reg signed [15:0] cal_cos,cal_sin,
 output reg cal_valid
);
    function signed [7:0] calibrated_angle;
        input [5:0] m;
        input       neg;
        begin
            if (!neg) begin
                case (m)
                    0: calibrated_angle = -8'sd1;
                    1: calibrated_angle =  8'sd0;
                    2: calibrated_angle =  8'sd1;
                    3: calibrated_angle =  8'sd2;
                    4: calibrated_angle =  8'sd4;
                    5: calibrated_angle =  8'sd5;
                    6: calibrated_angle =  8'sd6;
                    7: calibrated_angle =  8'sd7;
                    8: calibrated_angle =  8'sd8;
                    9: calibrated_angle =  8'sd9;
                   10: calibrated_angle =  8'sd10;
                   11: calibrated_angle =  8'sd11;
                   12: calibrated_angle =  8'sd12;
                   13: calibrated_angle =  8'sd14;
                   14: calibrated_angle =  8'sd15;
                   15: calibrated_angle =  8'sd16;
                   16: calibrated_angle =  8'sd17;
                   17: calibrated_angle =  8'sd18;
                   18: calibrated_angle =  8'sd19;
                   19: calibrated_angle =  8'sd20;
                   20: calibrated_angle =  8'sd21;
                   21: calibrated_angle =  8'sd22;
                   22: calibrated_angle =  8'sd23;
                   23: calibrated_angle =  8'sd25;
                   24: calibrated_angle =  8'sd26;
                   25: calibrated_angle =  8'sd27;
                   26: calibrated_angle =  8'sd28;
                   27: calibrated_angle =  8'sd29;
                   default: calibrated_angle = 8'sd30;
                endcase
            end else begin
                case (m)
                    0: calibrated_angle = -8'sd1;
                    1: calibrated_angle = -8'sd2;
                    2: calibrated_angle = -8'sd3;
                    3: calibrated_angle = -8'sd4;
                    4: calibrated_angle = -8'sd5;
                    5: calibrated_angle = -8'sd6;
                    6: calibrated_angle = -8'sd7;
                    7: calibrated_angle = -8'sd9;
                    8: calibrated_angle = -8'sd10;
                    9: calibrated_angle = -8'sd11;
                   10: calibrated_angle = -8'sd12;
                   11: calibrated_angle = -8'sd13;
                   12: calibrated_angle = -8'sd14;
                   13: calibrated_angle = -8'sd15;
                   14: calibrated_angle = -8'sd16;
                   15: calibrated_angle = -8'sd17;
                   16: calibrated_angle = -8'sd18;
                   17: calibrated_angle = -8'sd20;
                   18: calibrated_angle = -8'sd21;
                   19: calibrated_angle = -8'sd22;
                   20: calibrated_angle = -8'sd23;
                   21: calibrated_angle = -8'sd24;
                   22: calibrated_angle = -8'sd25;
                   23: calibrated_angle = -8'sd26;
                   24: calibrated_angle = -8'sd27;
                   25: calibrated_angle = -8'sd28;
                   default: calibrated_angle = -8'sd30;
                endcase
            end
        end
    endfunction

    function signed [15:0] cos_q15;
        input [5:0] a;
        begin
            case (a)
                0: cos_q15 = 16'sd32767;
                1: cos_q15 = 16'sd32763;
                2: cos_q15 = 16'sd32748;
                3: cos_q15 = 16'sd32723;
                4: cos_q15 = 16'sd32688;
                5: cos_q15 = 16'sd32644;
                6: cos_q15 = 16'sd32589;
                7: cos_q15 = 16'sd32524;
                8: cos_q15 = 16'sd32449;
                9: cos_q15 = 16'sd32365;
               10: cos_q15 = 16'sd32270;
               11: cos_q15 = 16'sd32166;
               12: cos_q15 = 16'sd32052;
               13: cos_q15 = 16'sd31928;
               14: cos_q15 = 16'sd31795;
               15: cos_q15 = 16'sd31652;
               16: cos_q15 = 16'sd31499;
               17: cos_q15 = 16'sd31336;
               18: cos_q15 = 16'sd31164;
               19: cos_q15 = 16'sd30983;
               20: cos_q15 = 16'sd30792;
               21: cos_q15 = 16'sd30592;
               22: cos_q15 = 16'sd30382;
               23: cos_q15 = 16'sd30163;
               24: cos_q15 = 16'sd29935;
               25: cos_q15 = 16'sd29698;
               26: cos_q15 = 16'sd29452;
               27: cos_q15 = 16'sd29196;
               28: cos_q15 = 16'sd28933;
               29: cos_q15 = 16'sd28660;
               30: cos_q15 = 16'sd28378;
               default: cos_q15 = 16'sd32767;
            endcase
        end
    endfunction

    function signed [15:0] sin_q15;
        input [5:0] a;
        begin
            case (a)
                0: sin_q15 = 16'sd0;
                1: sin_q15 = 16'sd572;
                2: sin_q15 = 16'sd1144;
                3: sin_q15 = 16'sd1715;
                4: sin_q15 = 16'sd2286;
                5: sin_q15 = 16'sd2856;
                6: sin_q15 = 16'sd3425;
                7: sin_q15 = 16'sd3994;
                8: sin_q15 = 16'sd4561;
                9: sin_q15 = 16'sd5126;
               10: sin_q15 = 16'sd5690;
               11: sin_q15 = 16'sd6253;
               12: sin_q15 = 16'sd6813;
               13: sin_q15 = 16'sd7371;
               14: sin_q15 = 16'sd7928;
               15: sin_q15 = 16'sd8481;
               16: sin_q15 = 16'sd9032;
               17: sin_q15 = 16'sd9581;
               18: sin_q15 = 16'sd10126;
               19: sin_q15 = 16'sd10668;
               20: sin_q15 = 16'sd11208;
               21: sin_q15 = 16'sd11743;
               22: sin_q15 = 16'sd12275;
               23: sin_q15 = 16'sd12804;
               24: sin_q15 = 16'sd13328;
               25: sin_q15 = 16'sd13849;
               26: sin_q15 = 16'sd14365;
               27: sin_q15 = 16'sd14877;
               28: sin_q15 = 16'sd15384;
               29: sin_q15 = 16'sd15886;
               30: sin_q15 = 16'sd16384;
               default: sin_q15 = 16'sd0;
            endcase
        end
    endfunction


 function signed [15:0] mapped_cos;
  input [5:0] n; input neg;
  reg signed [7:0] a;
  begin a=calibrated_angle(n,neg);mapped_cos=cos_q15(a<0 ? -a : a);end
 endfunction
 function signed [15:0] mapped_sin;
  input [5:0] n; input neg;
  reg signed [7:0] a;
  begin a=calibrated_angle(n,neg);mapped_sin=a<0 ? -sin_q15(-a) : sin_q15(a);end
 endfunction
 function signed [16:0] ext_c;
  input [5:0] n; input neg;
  begin ext_c=mapped_cos(n,neg);end
 endfunction
 function signed [16:0] ext_s;
  input [5:0] n; input neg;
  begin ext_s=mapped_sin(n,neg);end
 endfunction
 localparam IDLE=0,SEARCH=1,DIVIDE=2,MULTIPLY=3,RESULT=4;
 reg [2:0] state;
 reg pending,pending_neg,negative;
 reg [15:0] pending_mag,magnitude;
 reg [5:0] index;
 reg [3:0] bit_count;
 reg [11:0] fraction;
 reg [16:0] remainder,denominator;
 wire [17:0] doubled={remainder,1'b0};
 wire quotient_bit=doubled>={1'b0,denominator};
 reg signed [15:0] base_c,base_s;
 reg signed [16:0] delta_c,delta_s;
 reg signed [29:0] product_c,product_s;
 wire [15:0] incoming_mag=raw_sin[15] ? (~raw_sin+16'd1) : raw_sin;
 wire [5:0] upper=index+6'd1;
 always @(posedge clk or negedge rst_n) begin
  if(!rst_n) begin
   state<=IDLE;pending<=0;pending_neg<=0;pending_mag<=0;
   negative<=0;magnitude<=0;index<=0;bit_count<=0;fraction<=0;
   remainder<=0;denominator<=1;base_c<=0;base_s<=0;
   delta_c<=0;delta_s<=0;product_c<=0;product_s<=0;
   cal_cos<=32767;cal_sin<=0;cal_valid<=0;
  end else begin
   cal_valid<=0;
   if(raw_valid) begin pending<=1;pending_mag<=incoming_mag;pending_neg<=raw_sin[15];end
   case(state)
    IDLE: if(raw_valid || pending) begin
     magnitude<=raw_valid ? incoming_mag : pending_mag;
     negative<=raw_valid ? raw_sin[15] : pending_neg;
     pending<=0;index<=0;state<=SEARCH;
    end
    SEARCH: begin
     if(magnitude>=16'd16384) begin
      cal_cos<=mapped_cos(30,negative);cal_sin<=mapped_sin(30,negative);
      cal_valid<=1;state<=IDLE;
     end else if(magnitude<sin_q15(upper)) begin
      base_c<=mapped_cos(index,negative);base_s<=mapped_sin(index,negative);
      delta_c<=ext_c(upper,negative)-
                ext_c(index,negative);
      delta_s<=ext_s(upper,negative)-
                ext_s(index,negative);
      remainder<=magnitude-sin_q15(index);
      denominator<=sin_q15(upper)-sin_q15(index);
      fraction<=0;bit_count<=0;state<=DIVIDE;
     end else index<=upper;
    end
    DIVIDE: begin
     remainder<=quotient_bit ? doubled-denominator : doubled;
     fraction<={fraction[10:0],quotient_bit};
     if(bit_count==11) begin
      bit_count<=0;product_c<=0;product_s<=0;state<=MULTIPLY;
     end else bit_count<=bit_count+1'b1;
    end
    MULTIPLY: begin
     product_c<=(product_c<<<1)+(fraction[11] ? delta_c : 17'sd0);
     product_s<=(product_s<<<1)+(fraction[11] ? delta_s : 17'sd0);
     fraction<={fraction[10:0],1'b0};
     if(bit_count==11) state<=RESULT;
     else bit_count<=bit_count+1'b1;
    end
    RESULT: begin
     cal_cos<=base_c+((product_c+30'sd2048)>>>12);
     cal_sin<=base_s+((product_s+30'sd2048)>>>12);
     cal_valid<=1;state<=IDLE;
    end
    default:state<=IDLE;
   endcase
  end
 end
endmodule
