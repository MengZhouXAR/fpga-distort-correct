`timescale 1ns / 1ps
// Load brightness with the existing top source, even with an older GUI list.
`include "adaptive/adaptive_gamma_lut.v"
`include "adaptive/adaptive_gamma.v"
`include "adaptive/lowlight_denoise.v"
`include "adaptive/hdmi_input_register.v"
// Load OSD with the existing top source; independent of the GUI file list.
`include "fused/fused_fps_osd.v"
`include "enhance/bw_structure_video.v"
`include "enhance/bw_mode_packet.v"
module HDMI_IN_DDR3_HDMI_OUT_top#(
	parameter MEM_ROW_ADDR_WIDTH   = 15         ,
	parameter MEM_COL_ADDR_WIDTH   = 10         ,
	parameter MEM_BADDR_WIDTH      = 3          ,
	parameter MEM_DQ_WIDTH         =  32        ,
	parameter MEM_DQS_WIDTH        =  32/8,
    parameter DISTORTION_ENABLE  =  1'b1,
    parameter SHARPEN             =  1'b1,
    parameter ADAPTIVE_BRIGHTNESS =  1'b1,
    parameter BLUE_PLATE_ENABLE   =  1'b1,
`ifdef ROTATE_BOARD_TEST
	parameter ROTATE_960          =  1'b1
`else
	parameter ROTATE_960          =  1'b0
`endif
)(
	input                                sys_clk              ,//27Mhz
    input                                clk_p ,
    input                                clk_n ,
    input                                rst_in ,
    input                                uart_rx,
    output                               uart_tx,

//DDR
    output                               mem_rst_n                 ,
    output                               mem_ck                    ,
    output                               mem_ck_n                  ,
    output                               mem_cke                   ,
    output                               mem_cs_n                  ,
    output                               mem_ras_n                 ,
    output                               mem_cas_n                 ,
    output                               mem_we_n                  ,
    output                               mem_odt                   ,
    output      [MEM_ROW_ADDR_WIDTH-1:0] mem_a                     ,
    output      [MEM_BADDR_WIDTH-1:0]    mem_ba                    ,
    inout       [MEM_DQ_WIDTH/8-1:0]     mem_dqs                   ,
    inout       [MEM_DQ_WIDTH/8-1:0]     mem_dqs_n                 ,
    inout       [MEM_DQ_WIDTH-1:0]       mem_dq                    ,
    output      [MEM_DQ_WIDTH/8-1:0]     mem_dm                    ,
    output                               heart_beat_led            ,
    output                               ddr_init_done             ,
    output                               init_over_rx              ,
//MS72xx       
    output                               rstn_out                  ,
    output                               hd_scl                ,
    inout                                hd_sda                ,
    output                               hdmi_int_led              ,//HDMI_OUT鍒濆鍖栧畬鎴?
    //HDMI_in
    input             pixclk_in    ,                            
    input             vs_in    , 
    input             hs_in    , 
    input             de_in    ,
    input     [7:0]   r_in    , 
    input     [7:0]   g_in    , 
    input     [7:0]   b_in    , 
//HDMI_OUT
    output                               pix_clk                   ,//pixclk                           
    output    reg                           vs_out                    , 
    output    reg                           hs_out                    , 
    output    reg                           de_out                    ,
    output    reg    [7:0]                  r_out                     , 
    output    reg    [7:0]                  g_out                     , 
    output    reg    [7:0]                  b_out         
);
/////////////////////////////////////////////////////////////////////////////////////
// ENABLE_DDR
    parameter CTRL_ADDR_WIDTH = MEM_ROW_ADDR_WIDTH + MEM_BADDR_WIDTH + MEM_COL_ADDR_WIDTH;//28
    parameter TH_1S = 27'd33000000;
/////////////////////////////////////////////////////////////////////////////////////
    reg  [15:0]                 rstn_1ms            ;
    wire[15:0]                  o_rgb565            ;
    wire locked,cfg_clk,rx_init_done,init_over,de_o;
    wire pll_lock,phy_pll_lock,gpll_lock,rst_gpll_lock,ddrphy_cpd_lock;
    wire angle_ctrl_rst_n;

//axi bus   
    wire [CTRL_ADDR_WIDTH-1:0]  axi_awaddr                 ;
    wire                        axi_awuser_ap              ;
    wire [3:0]                  axi_awuser_id              ;
    wire [3:0]                  axi_awlen                  ;
    wire                        axi_awready                ;
    wire                        axi_awvalid                ;
    wire [MEM_DQ_WIDTH*8-1:0]   axi_wdata                  ;
    wire [MEM_DQ_WIDTH*8/8-1:0] axi_wstrb                  ;
    wire                        axi_wready                 ;
    wire [3:0]                  axi_wusero_id              ;
    wire                        axi_wusero_last            ;
    wire [CTRL_ADDR_WIDTH-1:0]  axi_araddr                 ;
    wire                        axi_aruser_ap              ;
    wire [3:0]                  axi_aruser_id              ;
    wire [3:0]                  axi_arlen                  ;
    wire                        axi_arready                ;
    wire                        axi_arvalid                ;
    wire [MEM_DQ_WIDTH*8-1:0]   axi_rdata                   ;
    wire                        axi_rvalid                  ;
    wire [3:0]                  axi_rid                    ;
    wire                        axi_rlast                  ;
    reg  [26:0]                 cnt                        ;
    reg  [15:0]                 cnt_1                      ;
    reg                         legacy_heart_beat_led     ;
    reg  [24:0]                 sys_heartbeat_count = 25'd0;
    reg  [25:0]                 core_heartbeat_count = 26'd0;
/////////////////////////////////////////////////////////////////////////////////////
//PLL
pll pll_gen_clk (
    .clkin1   (  sys_clk    ),//27MHz
    .clkout0  (  pix_clk    ),//148.5

    .lock (  locked     )
);


cfg_pll cfg_pll_inst (
  .clkout0(cfg_clk),    // output
  .lock(),          // output
  .clkin1(sys_clk)       // input
);




ms72xx_ctl ms72xx_ctl(
    .clk         (  cfg_clk    ), //input       clk,
    .rst_n       (  rstn_out   ), //input       rstn,
           
    .init_over_rx(  rx_init_done),                 
    .init_over   (  init_over  ), //output      init_over,
    .iic_scl     (  hd_scl    ), //output      iic_scl,
    .iic_sda     (  hd_sda    )  //inout       iic_sda
);
    wire ddr_ready_i, core_clk;
    wire [15:0] hdmi_data_in;
    wire frame_ready,store_error,rotation_enabled;
    wire display_update_toggle;
    assign heart_beat_led=sys_heartbeat_count[24];
    assign ddr_init_done=ddr_ready_i;
    assign init_over_rx=frame_ready;
    assign hdmi_int_led=store_error;
    always @(posedge sys_clk) sys_heartbeat_count<=sys_heartbeat_count+1'b1;

    always @(posedge cfg_clk)
    begin
    	if(!locked)
    	    rstn_1ms <= 16'd0;
    	else
    	begin
    		if(rstn_1ms == 16'h2710)
    		    rstn_1ms <= rstn_1ms;
    		else
    		    rstn_1ms <= rstn_1ms + 1'b1;
    	end
    end
    



    reg    rstn_d0;
    reg    rstn_d1;




    assign rstn_out = (rstn_1ms == 16'h2710);


 wire [1:0] angle_request_gray=2'b00;
 wire angle_coeff_valid;
 wire signed [15:0] angle_coeff_cos,angle_coeff_sin;
 wire raw_angle_coeff_valid;
 wire bw_requested;
 wire [2:0] image_mode_requested;
 wire [2:0] image_mode_pixel;
 wire geometry_perspective;
 wire [1:0] geometry_command;
 wire signed [15:0] raw_angle_coeff_cos,raw_angle_coeff_sin;
 assign uart_tx=1'b1;
 generate if (ROTATE_960) begin : uart_rotation
     reg [1:0] ready_sync=0;
     always @(posedge sys_clk or negedge ddr_ready_i)
         if (!ddr_ready_i) ready_sync<=0;
         else ready_sync<={ready_sync[0],1'b1};
     assign angle_ctrl_rst_n=ready_sync[1];
     wire [7:0] uart_data;
     wire uart_valid,uart_error;
     rotation_uart_rx receiver (
         .clk(sys_clk),.rst_n(angle_ctrl_rst_n),.rx(uart_rx),
         .data(uart_data),.valid(uart_valid),.frame_error(uart_error));
     rotation_uart_packet decoder (
         .clk(sys_clk),.rst_n(angle_ctrl_rst_n),
         .byte_data(uart_data),.byte_valid(uart_valid),.frame_error(uart_error),
         .cos_q15(raw_angle_coeff_cos),.sin_q15(raw_angle_coeff_sin),
         .command(geometry_command),.coeff_valid(raw_angle_coeff_valid),.packet_error());
     image_mode_packet bw_decoder(
         .clk(sys_clk),.rst_n(angle_ctrl_rst_n),.byte_data(uart_data),
         .byte_valid(uart_valid),.frame_error(uart_error),
         .enabled(bw_requested),.mode_valid(),.packet_error(),.selected_mode(image_mode_requested));
     geometry_control geometry (
         .clk(sys_clk),.rst_n(angle_ctrl_rst_n),.key_n(rst_in),
         .packet_valid(raw_angle_coeff_valid),.command(geometry_command),
         .raw_cos(raw_angle_coeff_cos),.raw_sin(raw_angle_coeff_sin),
         .show_processed(rotation_enabled),.perspective_select(geometry_perspective),
         .coeff_cos(angle_coeff_cos),.coeff_sin(angle_coeff_sin),.coeff_valid(angle_coeff_valid));
 end else begin : uart_loopback
     assign bw_requested=1'b0;
     assign image_mode_requested=3'd0;
     assign angle_ctrl_rst_n=1'b0;
     assign angle_coeff_valid=1'b0;
     assign angle_coeff_cos=16'sd32767;
     assign angle_coeff_sin=16'sd0;
     assign rotation_enabled=1'b1;
     assign geometry_perspective=1'b0;assign geometry_command=2'd1;
     assign raw_angle_coeff_valid=1'b0;
     assign raw_angle_coeff_cos=16'sd32767;
     assign raw_angle_coeff_sin=16'sd0;
 end endgenerate
// Full-resolution input. No 2x downsampling or output upscaling.
// Brightness is measured and corrected before RGB565 quantization and DDR.
// Input capture, two denoise line memories, and four tone stages carry
// VS/HS/DE and RGB together without extra DDR traffic. KEY0 controls geometry.
(* ASYNC_REG="TRUE" *) reg [1:0] input_reset_release;
always @(posedge pixclk_in or negedge ddr_ready_i)
    if(!ddr_ready_i) input_reset_release<=2'b00;
    else input_reset_release<={input_reset_release[0],1'b1};
wire input_rst_n=input_reset_release[1];
wire sampled_vs,sampled_hs,sampled_de;
wire [7:0] sampled_r,sampled_g,sampled_b;
hdmi_input_register input_capture(
    .clk(pixclk_in),.rst_n(input_rst_n),
    .vs_in(vs_in),.hs_in(hs_in),.de_in(de_in),
    .r_in(r_in),.g_in(g_in),.b_in(b_in),
    .vs_out(sampled_vs),.hs_out(sampled_hs),.de_out(sampled_de),
    .r_out(sampled_r),.g_out(sampled_g),.b_out(sampled_b));
wire adaptive_vs,adaptive_hs,adaptive_de;
wire [7:0] adaptive_r,adaptive_g,adaptive_b;
wire clean_vs,clean_hs,clean_de;
wire [7:0] clean_r,clean_g,clean_b;
wire [10:0] brightness_position;
lowlight_denoise #(.TOTAL_WIDTH(2200),.VS_ACTIVE(1'b0)) noise_control(
    .clk(pixclk_in),.rst_n(input_rst_n),.enable(ADAPTIVE_BRIGHTNESS),
    .gamma_position(brightness_position),
    .vs_in(sampled_vs),.hs_in(sampled_hs),.de_in(sampled_de),
    .r_in(sampled_r),.g_in(sampled_g),.b_in(sampled_b),
    .vs_out(clean_vs),.hs_out(clean_hs),.de_out(clean_de),
    .r_out(clean_r),.g_out(clean_g),.b_out(clean_b));
adaptive_gamma #(.VS_ACTIVE(1'b0),.EXPECTED_PIXELS(24'd2073600),
                 .FILTER_SHIFT(3),.GAMMA_STEP_Q8(11'd8)) input_brightness(
    .clk(pixclk_in),.rst_n(input_rst_n),.enable(ADAPTIVE_BRIGHTNESS),
    .vs_in(clean_vs),.hs_in(clean_hs),.de_in(clean_de),
    .r_in(clean_r),.g_in(clean_g),.b_in(clean_b),
    .vs_out(adaptive_vs),.hs_out(adaptive_hs),.de_out(adaptive_de),
    .r_out(adaptive_r),.g_out(adaptive_g),.b_out(adaptive_b),
    .mode_active(),.gamma_q8_active(brightness_position),.mean_luma(),
    .stats_valid(),.frame_rejected());
assign hdmi_data_in={adaptive_r[7:3],adaptive_g[7:2],adaptive_b[7:3]};
(* ASYNC_REG="TRUE" *) reg [1:0] output_reset_release;
always @(posedge pix_clk or negedge ddr_ready_i)
    if(!ddr_ready_i) output_reset_release<=2'b00;
    else output_reset_release<={output_reset_release[0],1'b1};
wire output_rst_n=output_reset_release[1];
wire    vs_reg;
wire    hs_reg;
wire    rd_en ;
wire [11:0] act_x;
wire [11:0] act_y;

// KEY0 short: original/processed; hold 0.8s: rotation/calibrated yaw.
// Both transformations share the same four-lane sampler and external DDR banks.
assign axi_awuser_id=4'd0;
assign axi_aruser_id=4'd0;
shared_frame_store #(.DISTORTION_ENABLE(DISTORTION_ENABLE),.INTERNAL_PERSPECTIVE(1)) frame_store(
    .vin_clk(pixclk_in),.wr_fsync(~adaptive_vs),.wr_en(adaptive_de),.wr_pixel(hdmi_data_in),
    .ddr_clk(core_clk),.rst_n(ddr_ready_i),
    .vout_clk(pix_clk),.rd_fsync(vs_reg),.rd_en(rd_en),.rd_x(act_x),
    .out_de(de_o),.out_pixel(o_rgb565),
    .control_clk(sys_clk),.control_rst_n(angle_ctrl_rst_n),
    .coeff_valid(angle_coeff_valid),.rotation_enable(rotation_enabled),
    .coeff_cos(angle_coeff_cos),.coeff_sin(angle_coeff_sin),
    .axi_awaddr(axi_awaddr),.axi_awlen(axi_awlen),.axi_awvalid(axi_awvalid),
    .axi_awready(axi_awready),.axi_wdata(axi_wdata),.axi_wstrb(axi_wstrb),
    .axi_wready(axi_wready),.axi_wlast(axi_wusero_last),
    .axi_araddr(axi_araddr),.axi_arlen(axi_arlen),.axi_arvalid(axi_arvalid),
    .axi_arready(axi_arready),.axi_rdata(axi_rdata),.axi_rvalid(axi_rvalid),
    .axi_rlast(axi_rlast),.have_result(frame_ready),.debug_error(store_error),
    .render_cycles(),.completed_frames(),.display_update_toggle(display_update_toggle),
    .perspective_select(geometry_perspective),.perspective_req_valid(),.perspective_req_ready(1'b0),
    .perspective_out_x(),.perspective_out_y(),.perspective_rsp_valid(1'b0),.perspective_rsp_ready(),
    .perspective_inside(1'b0),.perspective_x_q15(32'sd0),.perspective_y_q15(32'sd0));

   /*  always@(posedge pix_clk) begin
        r_out<=8'hff;
        g_out<=8'hff;
        b_out<=8'h00; 
        vs_out<=vs_o;
        hs_out<=hs_o;
        de_out<=de_re;
     end*/
//assign pix_clk = pixclk_in;
reg vs_d1,vs_d2,hs_d1,hs_d2;
wire sharp_vs,sharp_hs,sharp_de;
wire [23:0] sharp_rgb;
rotation_sharp_video #(.H_TOTAL(2200)) sharp_video(
    .clk(pix_clk),.rst_n(output_rst_n),.enable(SHARPEN && rotation_enabled),
    .vs_in(vs_d2),.hs_in(hs_d2),.de_in(de_o),.pixel_in(o_rgb565),
    .vs_out(sharp_vs),.hs_out(sharp_hs),.de_out(sharp_de),.rgb_out(sharp_rgb));
wire bw_vs,bw_hs,bw_de;
wire [23:0] bw_rgb;
image_mode_cdc image_modes_cdc(.src_clk(sys_clk),.src_rst_n(angle_ctrl_rst_n),
    .src_mode(image_mode_requested),.dst_clk(pix_clk),.dst_rst_n(output_rst_n),.dst_mode(image_mode_pixel));
image_modes_video #(.H_TOTAL(2200),.WIDTH(1920),.HEIGHT(1080),.ENABLE_PLATE(BLUE_PLATE_ENABLE)) bw_enhance(
    .clk(pix_clk),.rst_n(output_rst_n),.enable_async(rotation_enabled),.mode_async(image_mode_pixel),
    .vs_in(sharp_vs),.hs_in(sharp_hs),.de_in(sharp_de),.rgb_in(sharp_rgb),
    .vs_out(bw_vs),.hs_out(bw_hs),.de_out(bw_de),.rgb_out(bw_rgb),.mode_active());
wire fps_vs,fps_hs,fps_de;
wire [23:0] fps_rgb;
fused_fps_osd #(.SYS_CLK_HZ(27000000),.OSD_X(1792),.OSD_Y(16)) fps_osd(
    .sys_clk(sys_clk),.rst_n(output_rst_n),.pix_clk(pix_clk),
    .frame_toggle(display_update_toggle),.enable(1'b1),
    .vs_in(bw_vs),.hs_in(bw_hs),.de_in(bw_de),.rgb_in(bw_rgb),
    .vs_out(fps_vs),.hs_out(fps_hs),.de_out(fps_de),.rgb_out(fps_rgb));
always  @(posedge pix_clk)begin
        vs_d1<=vs_reg;vs_d2<=vs_d1;
        hs_d1<=hs_reg;hs_d2<=hs_d1;


        vs_out       <=  fps_vs;
        hs_out       <=  fps_hs;
        de_out       <=  fps_de;
        r_out        <=  fps_rgb[23:16];
        g_out        <=  fps_rgb[15:8];
        b_out        <=  fps_rgb[7:0];

end
/////////////////////////////////////////////////////////////////////////////////////
//浜х敓visa鏃跺簭 
wire                        hs         ;
wire                        vs         ;
wire                        de         ;
//MODE_1080p
parameter V_TOTAL = 12'd1125;
parameter V_FP = 12'd4;
parameter V_BP = 12'd36;
parameter V_SYNC = 12'd5;
parameter V_ACT = 12'd1080;
parameter H_TOTAL = 12'd2200;
parameter H_FP = 12'd88;
parameter H_BP = 12'd148;
parameter H_SYNC = 12'd44;
parameter H_ACT = 12'd1920;
parameter HV_OFFSET = 12'd0;
parameter   X_WIDTH = 4'd12;
parameter   Y_WIDTH = 4'd12; 
sync_vg #(
    .X_BITS               (  X_WIDTH              ), 
    .Y_BITS               (  Y_WIDTH              ),
    .V_TOTAL              (  V_TOTAL              ),//                        
    .V_FP                 (  V_FP                 ),//                        
    .V_BP                 (  V_BP                 ),//                        
    .V_SYNC               (  V_SYNC               ),//                        
    .V_ACT                (  V_ACT                ),//                        
    .H_TOTAL              (  H_TOTAL              ),//                        
    .H_FP                 (  H_FP                 ),//                        
    .H_BP                 (  H_BP                 ),//                        
    .H_SYNC               (  H_SYNC               ),//                        
    .H_ACT                (  H_ACT                ) //                        

) sync_vg                                         
(                                                 
    .clk                  (  pix_clk               ),//input                   clk,                                 
    .rstn                 (  output_rst_n                   ),//input                   rstn,                            
    .vs_out               (  vs_reg                   ),//output reg              vs_out,                                                                                                                                      
    .hs_out               (  hs_reg                   ),//output reg              hs_out,            
    .de_out               (  rd_en                   ),//output reg              de_out,             
    .x_act                (  act_x                ),//output reg [X_BITS-1:0] x_out,             
    .y_act                (  act_y                ) //output reg [Y_BITS:0]   y_out,             
); 


////////////////////////////////////////////////////////////////////////////////////////////

wire clk_125Mhz ;

GTP_INBUFGDS #(
    .IOSTANDARD("DEFAULT"),
    .TERM_DIFF("ON")
) u_gtp (
    .O(clk_125Mhz), // OUTPUT  
    .I(clk_p), // INPUT  
    .IB(clk_n) // INPUT  
);

//ddr    
        ddr3_test u_ddr3_test_h (
             .ref_clk                   (clk_125Mhz            ),
             .resetn                    (rstn_out           ),// input
             .ddr_init_done             (ddr_ready_i        ),// output

             .pll_lock                  (pll_lock           ),// output

             .core_clk                  (core_clk),                                  // output

             .phy_pll_lock              (phy_pll_lock),                          // output
             .gpll_lock                 (gpll_lock),                                // output
             .rst_gpll_lock             (rst_gpll_lock),                        // output
             .ddrphy_cpd_lock           (ddrphy_cpd_lock),                    // output
             //.ddr_init_done             (ddr_init_done),                        // output


             .axi_awaddr                (axi_awaddr         ),// input [27:0]
             .axi_awuser_ap             (1'b0               ),// input
             .axi_awuser_id             (axi_awuser_id      ),// input [3:0]
             .axi_awlen                 (axi_awlen          ),// input [3:0]
             .axi_awready               (axi_awready        ),// output
             .axi_awvalid               (axi_awvalid        ),// input
             .axi_wdata                 (axi_wdata          ),
             .axi_wstrb                 (axi_wstrb          ),// input [31:0]
             .axi_wready                (axi_wready         ),// output
             .axi_wusero_id             (                   ),// output [3:0]
             .axi_wusero_last           (axi_wusero_last    ),// output
             .axi_araddr                (axi_araddr         ),// input [27:0]
             .axi_aruser_ap             (1'b0               ),// input
             .axi_aruser_id             (axi_aruser_id      ),// input [3:0]
             .axi_arlen                 (axi_arlen          ),// input [3:0]
             .axi_arready               (axi_arready        ),// output
             .axi_arvalid               (axi_arvalid        ),// input
             .axi_rdata                 (axi_rdata          ),// output [255:0]
             .axi_rid                   (axi_rid            ),// output [3:0]
             .axi_rlast                 (axi_rlast          ),// output
             .axi_rvalid                (axi_rvalid         ),// output

             .apb_clk                   (1'b0               ),// input
             .apb_rst_n                 (1'b1               ),// input
             .apb_sel                   (1'b0               ),// input
             .apb_enable                (1'b0               ),// input
             .apb_addr                  (8'b0               ),// input [7:0]
             .apb_write                 (1'b0               ),// input
             .apb_ready                 (                   ), // output
             .apb_wdata                 (16'b0              ),// input [15:0]
             .apb_rdata                 (                   ),// output [15:0]
//             .apb_int                   (                   ),// output

             .mem_rst_n                 (mem_rst_n          ),// output
             .mem_ck                    (mem_ck             ),// output
             .mem_ck_n                  (mem_ck_n           ),// output
             .mem_cke                   (mem_cke            ),// output
             .mem_cs_n                  (mem_cs_n           ),// output
             .mem_ras_n                 (mem_ras_n          ),// output
             .mem_cas_n                 (mem_cas_n          ),// output
             .mem_we_n                  (mem_we_n           ),// output
             .mem_odt                   (mem_odt            ),// output
             .mem_a                     (mem_a              ),// output [14:0]
             .mem_ba                    (mem_ba             ),// output [2:0]
             .mem_dqs                   (mem_dqs            ),// inout [3:0]
             .mem_dqs_n                 (mem_dqs_n          ),// inout [3:0]
             .mem_dq                    (mem_dq             ),// inout [31:0]
             .mem_dm                    (mem_dm             ),// output [3:0]
             //debug

  .dbg_gate_start(1'b0),                      // input
  .dbg_cpd_start(1'b0),                        // input
  .dbg_ddrphy_rst_n(1'b1),                  // input
  .dbg_gpll_scan_rst(1'b0),                // input
  .samp_position_dyn_adj(1'b0),        // input
  .init_samp_position_even(32'd0),    // input [31:0]
  .init_samp_position_odd(32'd0),      // input [31:0]
  .wrcal_position_dyn_adj(1'b0),      // input
  .init_wrcal_position(32'd0),            // input [31:0]
  .force_read_clk_ctrl(1'b0),            // input
  .init_slip_step(16'd0),                      // input [15:0]
  .init_read_clk_ctrl(12'd0),              // input [11:0]
  .debug_calib_ctrl(),                  // output [33:0]
  .dbg_slice_status(),                  // output [67:0]
  .dbg_slice_state(),                    // output [87:0]
  .debug_data(),                              // output [275:0]
  .dbg_dll_upd_state(),                // output [1:0]
  .debug_gpll_dps_phase(),          // output [8:0]
  .dbg_rst_dps_state(),                // output [2:0]
  .dbg_tran_err_rst_cnt(),          // output [5:0]
  .dbg_ddrphy_init_fail(),          // output
  .debug_cpd_offset_adj(1'b0),          // input
  .debug_cpd_offset_dir(1'b0),          // input
  .debug_cpd_offset(10'd0),                  // input [9:0]
  .debug_dps_cnt_dir0(),              // output [9:0]
  .debug_dps_cnt_dir1(),              // output [9:0]
  .ck_dly_en(1'b0),                                // input
  .init_ck_dly_step(8'h0),                  // input [7:0]
  .ck_dly_set_bin(),                      // output [7:0]
  .align_error(),                            // output
  .debug_rst_state(),                    // output [3:0]
  .debug_cpd_state()                     // output [3:0]
       );

//蹇冭烦淇″彿
     always@(posedge core_clk) begin
        if (!ddr_ready_i)
            cnt <= 27'd0;
        else if ( cnt >= TH_1S )
            cnt <= 27'd0;
        else
            cnt <= cnt + 27'd1;
     end

     always @(posedge core_clk)
        begin
        if (!ddr_ready_i)
            legacy_heart_beat_led <= 1'd1;
        else if ( cnt >= TH_1S )
            legacy_heart_beat_led <= ~legacy_heart_beat_led;
    end
                 
/////////////////////////////////////////////////////////////////////////////////////
endmodule
