`timescale 1ns/1ps
// Complete real feedback: denoise -> tone statistics -> denoise strength.
module tb_dark_preservation;
    localparam W=256,H=144,HT=288,VT=148,N=W*H,FRAMES=96;
    reg clk=0,rst=0,vs=1,hs=0,de=0;
    reg [23:0] rgb=0;
    always #3.367 clk=~clk;
    wire nv,nh,nd,ov,oh,od,stats,reject;
    wire [7:0] nr,ng,nb,r,g,b,mean;
    wire [10:0] q;
    lowlight_denoise #(.TOTAL_WIDTH(HT)) noise_control(
        .clk(clk),.rst_n(rst),.enable(1'b1),.gamma_position(q),
        .vs_in(vs),.hs_in(hs),.de_in(de),.r_in(rgb[23:16]),.g_in(rgb[15:8]),.b_in(rgb[7:0]),
        .vs_out(nv),.hs_out(nh),.de_out(nd),.r_out(nr),.g_out(ng),.b_out(nb));
    adaptive_gamma #(.EXPECTED_PIXELS(N)) tone_control(
        .clk(clk),.rst_n(rst),.enable(1'b1),
        .vs_in(nv),.hs_in(nh),.de_in(nd),.r_in(nr),.g_in(ng),.b_in(nb),
        .vs_out(ov),.hs_out(oh),.de_out(od),.r_out(r),.g_out(g),.b_out(b),
        .mode_active(),.gamma_q8_active(q),.mean_luma(mean),.stats_valid(stats),.frame_rejected(reject));
    reg [23:0] image[0:N-1],expected[0:N-1];
    integer x,y,f,checked=0,dumped=0,fd,samples=0;
    always @(posedge clk)if(rst)begin
        if(stats)samples=samples+1;
        if(reject)$fatal(1,"Dark feedback complete frame rejected");
        #1;
        if(od)begin
            if(checked>=(FRAMES-1)*N)begin
                if({r,g,b}!==expected[dumped])$fatal(1,"Dark denoise/tone pixel mismatch index=%0d got=%h expected=%h q=%0d",dumped,{r,g,b},expected[dumped],q);
                $fdisplay(fd,"%06h",{r,g,b});dumped=dumped+1;
            end
            checked=checked+1;
        end
    end
    initial begin
        $readmemh("verification/lowlight/input.hex",image);
        $readmemh("verification/lowlight/new_output.hex",expected);
        fd=$fopen("verification/exposure/dark_rtl.hex","w");
        repeat(4)@(negedge clk);rst=1;
        for(f=0;f<FRAMES;f=f+1)for(y=0;y<VT;y=y+1)for(x=0;x<HT;x=x+1)begin
            @(negedge clk);vs=y!=0;hs=x>=W;de=y>=2 && y<H+2 && x<W;
            rgb=de?image[(y-2)*W+x]:24'd0;
        end
        @(negedge clk);vs=1;de=0;hs=0;rgb=0;
        repeat(HT+20)@(negedge clk);
        $fclose(fd);
        if(checked!=FRAMES*N || dumped!=N || samples!=FRAMES-1 || q!=0)$fatal(1,"Incomplete dark regression checked=%0d dumped=%0d samples=%0d q=%0d",checked,dumped,samples,q);
        $display("PASS dark preservation denoise-then-tone feedback 256x144 frames=%0d pixels=%0d final_position=%0d",FRAMES,checked,q);
        $finish;
    end
    initial begin #40000000;$fatal(1,"Dark preservation timeout");end
endmodule
