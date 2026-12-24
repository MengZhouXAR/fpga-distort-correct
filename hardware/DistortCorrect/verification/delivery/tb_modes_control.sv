`timescale 1ns/1ps
module tb_modes_control;
 reg clk=0,pix=0,rst=0,dst_rst=0;
 always #5 clk=~clk;always #3.37 pix=~pix;
 reg [7:0] data=0;reg valid=0,ferr=0;
 wire enabled,mvalid,error;wire [2:0] mode,pmode;
 integer successes=0,failures=0;
 image_mode_packet #(.TIMEOUT(32)) packet(clk,rst,data,valid,ferr,enabled,mvalid,error,mode);
 image_mode_cdc cdc(clk,rst,mode,pix,dst_rst,pmode);
 always @(posedge clk)begin #1;if(mvalid)successes=successes+1;if(error)failures=failures+1;end
 task byte_send(input [7:0] b);begin
  @(negedge clk);data=b;valid=1;@(negedge clk);valid=0;
 end endtask
 task send(input [7:0] op,m,res,input bad);reg [7:0] check;begin
  check=-(8'hA5+8'h5A+op+m+res);if(bad)check=check+1;
  byte_send('hA5);byte_send('h5A);byte_send(op);byte_send(m);
  byte_send(res);byte_send(0);byte_send(0);byte_send(check);
 end endtask
 integer i,old,err;
 initial begin
  repeat(5)@(negedge clk);rst=1;dst_rst=1;repeat(30)@(negedge clk);
  if(mode!=0||pmode!=0||enabled)$fatal(1,"default mode");
  for(i=0;i<5;i=i+1)begin
   old=successes;send(4,i,0,0);repeat(30)@(negedge clk);
   if(mode!==i[2:0]||pmode!==i[2:0]||successes!=old+1||enabled!=(i!=0))$fatal(1,"mode %0d",i);
  end
  old=successes;err=failures;
  send(4,2,0,1);send(4,2,1,0);send(4,5,0,0);send(2,0,0,0);
  if(mode!=4||successes!=old||failures!=err+3)$fatal(1,"bad packet isolation");
  byte_send('hA5);byte_send('h5A);repeat(40)@(negedge clk);
  if(failures!=err+4)$fatal(1,"timeout");
  byte_send('hA5);@(negedge clk);ferr=1;@(negedge clk);ferr=0;
  byte_send('hA5);send(4,3,0,0);repeat(30)@(negedge clk);
  if(mode!=3||pmode!=3)$fatal(1,"resync after framing error / repeated A5");
  // Request changes faster than the CDC handshake. Last request must win.
  force cdc.src_mode=3'd0;@(negedge clk);force cdc.src_mode=3'd4;
  @(negedge clk);force cdc.src_mode=3'd2;repeat(30)@(negedge clk);
  if(pmode!=2)$fatal(1,"CDC latest value lost");
  release cdc.src_mode;repeat(30)@(negedge clk);
  if(pmode!=3)$fatal(1,"CDC recovery");
  // Both request phases: display-only reset must recover selected mode.
  for(i=0;i<10;i=i+1)begin
   @(negedge pix);dst_rst=0;repeat(3+i)@(negedge pix);
   dst_rst=1;repeat(30)@(negedge clk);
   if(pmode!=3)$fatal(1,"independent display reset recovery %0d",i);
  end
  rst=0;repeat(5)@(negedge clk);rst=1;dst_rst=1;repeat(30)@(negedge clk);
  if(mode!=0||pmode!=0||enabled)$fatal(1,"reset");
  $display("PASS protocol modes0..4 CRC/reserved/timeout/framing/isolation + asynchronous CDC/latest/reset");$finish;
 end
 initial begin #1000000;$fatal(1,"timeout");end
endmodule

module tb_modes_frames;
 parameter HT=96,W=64,H=24,VT=40,PLATE=1;
 localparam TOTAL=HT*VT,LAT=3*HT+23,FRAMES=9;
 reg clk=0,rst=0,en=1,vs=0,hs=0,de=0;reg [23:0] rgb=0;
 reg [2:0] mode=0;wire ovs,ohs,ode;wire [23:0] out;wire active;
 always #3.37 clk=~clk;
 image_modes_video #(.H_TOTAL(HT),.WIDTH(W),.HEIGHT(H),.ENABLE_PLATE(PLATE)) dut(clk,rst,en,vs,hs,de,rgb,mode,ovs,ohs,ode,out,active);
 reg [2:0] target[0:FRAMES-1];
 reg [26:0] expect_sync[0:FRAMES*TOTAL-1];
 reg [23:0] expect_rgb[0:FRAMES*TOTAL-1];
 reg check_rgb[0:FRAMES*TOTAL-1];
 integer i,f,x,y,src,checked=0,sm;
 reg [23:0] want;reg enable_f;
 initial begin
  target[0]=0;target[1]=1;target[2]=2;target[3]=3;target[4]=4;
  target[5]=3;target[6]=7;target[7]=2;target[8]=0;
  repeat(5)@(negedge clk);rst=1;
  for(i=0;i<FRAMES*TOTAL+LAT;i=i+1)begin
   if(i<FRAMES*TOTAL)begin
    f=i/TOTAL;y=(i%TOTAL)/HT;x=i%HT;
    if(i%TOTAL==0)begin mode=target[f];en=(f!=5);end
    // Change request in the active frame: no output pixel may change mode.
    if(i%TOTAL==12*HT+30)begin mode=target[(f+1)%FRAMES];en=((f+1)%FRAMES!=5);end
    vs=(y==0);hs=x>=W+8;de=(y>=4&&y<H+4&&x>=8&&x<W+8);rgb=24'h204080;
    expect_sync[i]={vs,hs,de,24'd0};check_rgb[i]=de&&y>=12&&y<24&&x>=40&&x<56;
    sm=target[f];enable_f=(f!=5);
    if(!enable_f)want=24'h204080;
    else case(sm)
     1:want=24'hffffff;
     2:want=24'hbbffff;
     3:want=24'h3d3d3d;
     4:want=PLATE ? 24'hffffff : 24'h000000;
     default:want=24'h204080;
    endcase
    expect_rgb[i]=want;
   end else begin vs=0;hs=0;de=0;rgb=0;end
   @(posedge clk);#1;src=i-(LAT-1);
   if(src>=0&&src<FRAMES*TOTAL)begin
    if({ovs,ohs,ode}!==expect_sync[src][26:24])$fatal(1,"sync cycle %0d",src);
    if(check_rgb[src])begin
     if(out!==expect_rgb[src])$fatal(1,"frame switch src=%0d frame=%0d got=%h want=%h",src,src/TOTAL,out,expect_rgb[src]);
     checked=checked+1;
    end
   end
   @(negedge clk);
  end
  if(checked<1000)$fatal(1,"insufficient frame coverage");
  $display("PASS multi-frame modes0..4 invalid-mode and KEY0 bypass latch; sync cycles=%0d RGB samples=%0d",FRAMES*TOTAL,checked);$finish;
 end
 initial begin #100000000;$fatal(1,"timeout");end
endmodule
