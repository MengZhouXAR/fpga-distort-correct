`timescale 1ns/1ps
module tb_lowlight_tone;
    reg clk=0;
    always #5 clk=~clk;
    reg rst_n=0, enable=1, vs=1, hs=0, de=0;
    reg [7:0] r=0,g=0,b=0;
    wire vo,ho,dout;
    wire [7:0] ro,go,bo,mean;
    wire [2:0] mode;
    wire [10:0] gamma_q8;
    wire stats,reject;
    adaptive_gamma #(.EXPECTED_PIXELS(64),.FILTER_SHIFT(3),.GAMMA_STEP_Q8(8)) dut(
        .clk(clk),.rst_n(rst_n),.enable(enable),
        .vs_in(vs),.hs_in(hs),.de_in(de),.r_in(r),.g_in(g),.b_in(b),
        .vs_out(vo),.hs_out(ho),.de_out(dout),.r_out(ro),.g_out(go),.b_out(bo),
        .mode_active(mode),.gamma_q8_active(gamma_q8),.mean_luma(mean),
        .stats_valid(stats),.frame_rejected(reject));

    wire vo2,ho2,de2;
    wire [7:0] r2,g2,b2,mean2;
    wire [2:0] mode2;
    wire [10:0] gamma_q82;
    wire stats2,reject2;
    adaptive_gamma #(.VS_ACTIVE(1),.EXPECTED_PIXELS(64),.FILTER_SHIFT(3),.GAMMA_STEP_Q8(8)) positive_vs(
        .clk(clk),.rst_n(rst_n),.enable(enable),
        .vs_in(~vs),.hs_in(hs),.de_in(de),.r_in(r),.g_in(g),.b_in(b),
        .vs_out(vo2),.hs_out(ho2),.de_out(de2),.r_out(r2),.g_out(g2),.b_out(b2),
        .mode_active(mode2),.gamma_q8_active(gamma_q82),.mean_luma(mean2),
        .stats_valid(stats2),.frame_rejected(reject2));

    reg [2:0] lm;
    reg [7:0] lv;
    wire [7:0] ly;
    adaptive_gamma_lut lut(.mode(lm),.value(lv),.mapped(ly));

    integer checks=0, stat_events=0, reject_events=0;
    integer i,j,last_y;
    integer prev_gamma,delta,max_delta=0;
    integer dark_start,dark_end,bright_end;
    integer drive_gamma;
    integer exp_r=0,exp_g=0,exp_b=0;
    reg exp_vs=1,exp_hs=0,exp_de=0;
    integer exp_r2=0,exp_g2=0,exp_b2=0,exp_r3=0,exp_g3=0,exp_b3=0;
    reg [2:0] exp_sync2=3'b100,exp_sync3=3'b100;
    reg drive_enable;
    real exponent;

    function integer bright_curve(input integer m,v);
        integer j,x0,x1,y0,y1;
        integer knot[0:8];
        begin
            if(m==3) begin
                knot[0]=0;knot[1]=32;knot[2]=56;knot[3]=80;knot[4]=104;
                knot[5]=136;knot[6]=176;knot[7]=220;knot[8]=255;
            end else begin
                knot[0]=0;knot[1]=32;knot[2]=48;knot[3]=64;knot[4]=80;
                knot[5]=112;knot[6]=160;knot[7]=216;knot[8]=255;
            end
            j=v/32;if(j>7)j=7;x0=j*32;x1=j==7?255:x0+32;
            y0=knot[j];y1=knot[j+1];
            bright_curve=y0+((y1-y0)*(v-x0)+(x1-x0)/2)/(x1-x0);
        end
    endfunction
    function integer golden;
        input integer m,v;
        real gam,x,t,w;
        begin
            case(m)
                0:gam=0.55; 1:gam=0.75; 2:gam=1.0;
                3:gam=1.15; 4:gam=1.35; default:gam=1.0;
            endcase
            x=255.0*((v/255.0)**gam);
            if(gam<1.0) begin
                t=(v-48.0)/176.0;
                if(t<0.0) t=0.0; if(t>1.0) t=1.0;
                w=1.0-t*t*(3.0-2.0*t);
            end else if(gam>1.0) begin
                t=(v-32.0)/128.0;
                if(t<0.0) t=0.0; if(t>1.0) t=1.0;
                w=t*t*(3.0-2.0*t);
            end else w=0.0;
            golden=$rtoi(v+(x-v)*w+0.5);
            if(m==0)golden=(3*255*v+(255+2*v)/2)/(255+2*v);
            if(m==1)golden=(7*255*v+(4*255+3*v)/2)/(4*255+3*v);
            if(m==3 || m==4)golden=bright_curve(m,v);
        end
    endfunction

    function integer blended;
        input integer q,v;
        integer lo,hi,frac,a,b,mix;
        begin
            if(q>=1024) begin lo=4;hi=4;frac=0; end
            else begin lo=q/256;hi=lo+1;frac=q%256; end
            a=golden(lo,v);b=golden(hi,v);
            mix=a*256+(b-a)*frac+128;
            blended=mix/256;
        end
    endfunction

    task tick;
        input integer rr,gg,bb;
        input dd,vv,hh;
        begin
            @(negedge clk);r=rr;g=gg;b=bb;de=dd;vs=vv;hs=hh;
            drive_gamma=gamma_q8;
            drive_enable=dut.enable_active;
            @(posedge clk);#1;
            checks=checks+1;
            if(rst_n) begin
                if({vo,ho,dout} !== exp_sync3)
                    $fatal(1,"sync mismatch at check %0d",checks);
                if(dout) begin
                    if(ro !== exp_r3 || go !== exp_g3 || bo !== exp_b3)
                        $fatal(1,"pipelined pixel mismatch rgb=%0d/%0d/%0d expected=%0d/%0d/%0d",
                               ro,go,bo,exp_r3,exp_g3,exp_b3);
                end else if({ro,go,bo} !== 24'd0)
                    $fatal(1,"blanking not black");
                if({ho2,de2,r2,g2,b2,mode2,gamma_q82,mean2,stats2,reject2} !==
                   {ho,dout,ro,go,bo,mode,gamma_q8,mean,stats,reject} || vo2 !== ~vo)
                    $fatal(1,"VS polarity mismatch");
                delta = (gamma_q8>=prev_gamma)?(gamma_q8-prev_gamma):(prev_gamma-gamma_q8);
                if(delta>8) $fatal(1,"gamma slew exceeded: %0d -> %0d",prev_gamma,gamma_q8);
                if(delta>max_delta) max_delta=delta;
                prev_gamma=gamma_q8;
                if(stats) stat_events=stat_events+1;
                if(reject) reject_events=reject_events+1;
            end
            exp_sync3=exp_sync2;exp_sync2={exp_vs,exp_hs,exp_de};
            exp_r3=exp_r2;exp_g3=exp_g2;exp_b3=exp_b2;
            exp_r2=exp_r;exp_g2=exp_g;exp_b2=exp_b;
            exp_vs=vv;exp_hs=hh;exp_de=dd;
            exp_r=dd?(drive_enable?blended(drive_gamma,rr):rr):0;
            exp_g=dd?(drive_enable?blended(drive_gamma,gg):gg):0;
            exp_b=dd?(drive_enable?blended(drive_gamma,bb):bb):0;
        end
    endtask

    task boundary;
        begin
            tick(0,0,0,0,0,0);
            repeat(20) tick(0,0,0,0,0,1);
            tick(0,0,0,0,1,0);
        end
    endtask

    task gray_frame;
        input integer value;
        integer n;
        begin
            for(n=0;n<64;n=n+1) begin
                tick(value,value,value,1,1,n[0]);
                if(n%8==7) tick(0,0,0,0,1,1);
            end
            boundary;
            if(mean !== value) $fatal(1,"mean %0d expected %0d",mean,value);
        end
    endtask

    initial begin
        for(i=0;i<8;i=i+1) begin
            lm=i;last_y=0;
            for(j=0;j<256;j=j+1) begin
                lv=j;#1;
                if(ly !== golden(i,j)) $fatal(1,"LUT mismatch %0d %0d",i,j);
                if(ly<last_y) $fatal(1,"nonmonotone LUT");
                last_y=ly;
            end
        end
        $display("PASS: all 1280 gamma entries and 768 fallback entries");

        repeat(2) @(negedge clk);
        rst_n=1;prev_gamma=512;
        boundary;
        repeat(4) gray_frame(128);
        if(gamma_q8!==512) $fatal(1,"neutral scene moved gamma: %0d",gamma_q8);

        dark_start=gamma_q8;
        repeat(24) gray_frame(16);
        dark_end=gamma_q8;
        if(dark_end>=dark_start || dark_start-dark_end>192)
            $fatal(1,"dark adaptation is not slow/monotonic: %0d -> %0d",dark_start,dark_end);

        repeat(24) gray_frame(240);
        bright_end=gamma_q8;
        if(bright_end<=dark_end || bright_end-dark_end>192)
            $fatal(1,"bright adaptation is not slow/monotonic: %0d -> %0d",dark_end,bright_end);
        if(max_delta>8 || max_delta==0) $fatal(1,"bad slew limit %0d",max_delta);
        $display("PASS: filtered continuous adaptation, max frame step=%0d/256",max_delta);

        // Oscillate around the old discrete threshold. The continuous control
        // may drift gently, but it must never jump or alternate between LUTs.
        for(i=0;i<40;i=i+1) begin
            if(i[0]) gray_frame(127); else gray_frame(129);
        end
        $display("PASS: no threshold switching under 127/129 luma oscillation");

        // Colored frame verifies weighted mean and independent RGB blending.
        for(i=0;i<64;i=i+1) tick(i*4,255-i*4,64,1,1,i[0]);
        boundary;
        if(mean!==112) $fatal(1,"colored mean mismatch %0d",mean);

        // Empty, short and long frames are rejected and cannot cause jumps.
        i=stat_events;
        boundary;
        if(stat_events!=i) $fatal(1,"empty frame accepted");
        for(j=0;j<63;j=j+1) tick(0,0,0,1,1,0);
        boundary;
        if(stat_events!=i) $fatal(1,"short frame accepted");
        for(j=0;j<65;j=j+1) tick(255,255,255,1,1,0);
        boundary;
        if(stat_events!=i) $fatal(1,"long frame accepted");
        if(reject_events<3) $fatal(1,"missing rejection notifications");
        $display("PASS: RGB interpolation, exact mean, malformed-frame rejection, both VS polarities");

        // Enable changes at frame edges; bypass traverses all four stages.
        enable=0;boundary;
        for(j=0;j<64;j=j+1) tick(j*4,255-j*4,37,1,1,j[0]);
        boundary;enable=1;boundary;gray_frame(80);
        $display("PASS: four-clock sync/RGB alignment and frame-latched bypass");

        @(negedge clk);rst_n=0;#1;
        if(dout!==0 || gamma_q8!==512 || mode!==2) $fatal(1,"async reset failed");
        $display("ALL TESTS PASSED: %0d cycles, %0d accepted, %0d rejected",checks,stat_events,reject_events);
        $finish;
    end
    initial begin #3000000;$fatal(1,"timeout");end
endmodule
