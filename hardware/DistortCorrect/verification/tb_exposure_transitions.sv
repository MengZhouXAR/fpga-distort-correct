`timescale 1ns/1ps
// No force/release: drive complete frames through the actual statistics loop.
module tb_exposure_transitions;
    reg clk=0,rst=0,vs=1,hs=0,de=0;
    reg [23:0] rgb=0;
    always #5 clk=~clk;
    wire vo,ho,od,stats,reject;
    wire [7:0] r,g,b,mean;
    wire [10:0] q;
    adaptive_gamma #(.EXPECTED_PIXELS(64)) dut(
        .clk(clk),.rst_n(rst),.enable(1'b1),
        .vs_in(vs),.hs_in(hs),.de_in(de),
        .r_in(rgb[23:16]),.g_in(rgb[15:8]),.b_in(rgb[7:0]),
        .vs_out(vo),.hs_out(ho),.de_out(od),.r_out(r),.g_out(g),.b_out(b),
        .mode_active(),.gamma_q8_active(q),.mean_luma(mean),
        .stats_valid(stats),.frame_rejected(reject));
    reg [7:0] lut[0:1279];
    reg [26:0] pipe[0:3];
    integer eq=512,fy=32768,fh=0,checked=0,cycles=0,accepted=0;
    integer s,n,f,y,sy,sh,my,mh,target,floor_q,j,value;
    reg [23:0] expected;
    function [7:0] channel(input integer x,pos);
        integer lo,hi,frac;
        begin
            lo=pos/256;hi=lo<4?lo+1:4;frac=lo<4?pos%256:0;
            channel=(lut[lo*256+x]*256+(lut[hi*256+x]-lut[lo*256+x])*frac+128)>>8;
        end
    endfunction
    always @(posedge clk) if(rst)begin
        if(de && q!==eq)$fatal(1,"In-frame adaptation mismatch scene=%0d frame=%0d got=%0d expected=%0d",s,f,q,eq);
        if(stats)accepted=accepted+1;
        if(reject)$fatal(1,"Complete transition frame rejected");
        expected=de?{channel(rgb[23:16],q),channel(rgb[15:8],q),channel(rgb[7:0],q)}:24'd0;
        pipe[0]<={vs,hs,de,expected};
        pipe[1]<=pipe[0];pipe[2]<=pipe[1];pipe[3]<=pipe[2];
        #1;
        if(cycles>=3)begin
            if({vo,ho,od,r,g,b}!==pipe[3])$fatal(1,"Transition RGB/sync mismatch");
            if(od)checked=checked+1;
        end
        cycles=cycles+1;
    end
    task blank(input v);
        begin @(negedge clk);vs=v;de=0;rgb=0;hs=0;end
    endtask
    task boundary;
        begin blank(0);repeat(20)blank(0);blank(1);end
    endtask
    initial begin
        $readmemh("verification/exposure/lut.hex",lut);
        for(j=0;j<4;j=j+1)pipe[j]={1'b1,26'd0};
        repeat(4)@(negedge clk);rst=1;boundary;
        // Dark -> neutral -> bright object against dark background -> dark
        // -> dark with a small lamp -> neutral. All changes are frame driven.
        for(s=0;s<6;s=s+1)begin
            for(f=0;f<240;f=f+1)begin
                sy=0;sh=0;
                for(n=0;n<64;n=n+1)begin
                    case(s)
                        0,3:value=20;
                        1,5:value=128;
                        2:value=n<32?220:20;
                        4:value=n<2?255:20;
                    endcase
                    sy=sy+value;sh=sh+(value>=192);
                    @(negedge clk);vs=1;de=1;rgb={value[7:0],value[7:0],value[7:0]};hs=n[0];
                end
                repeat(4)blank(1);
                my=sy/64;mh=sh*255/64;
                fy=fy+((my*256-fy)>>>3);fh=fh+((mh*256-fh)>>>3);
                y=(fy+128)/256;
                target=y<=32?0:y>=224?1024:((y-32)*16+1)/3;
                floor_q=fh>=12288?1024:fh>4096?256+fh/16:fh/8;
                if(floor_q>target)target=floor_q;
                if(target>eq+8)eq=eq+8;
                else if(eq>target+8)eq=eq-8;
                else eq=target;
                boundary;
                if(q!==eq || mean!==my)$fatal(1,"Closed-loop transition mismatch scene=%0d frame=%0d q=%0d expected=%0d mean=%0d expected=%0d",s,f,q,eq,mean,my);
            end
            case(s)
                0,3:if(q!=0 || channel(20,q)<=20)$fatal(1,"Dark lift was lost after scene transition");
                1,5:if(q!=512 || channel(128,q)!=128)$fatal(1,"Neutral did not recover");
                2:if(q!=1024 || channel(160,q)>=160)$fatal(1,"Bright-background suppression inactive");
                4:if(q>=512 || channel(20,q)<=20)$fatal(1,"Small lamp disabled dark lift");
            endcase
            $display("PASS exposure transition scene=%0d position=%0d sample20=%0d sample160=%0d",s,q,channel(20,q),channel(160,q));
        end
        repeat(8)blank(1);
        if(accepted!=1440 || checked!=1440*64)$fatal(1,"Incomplete transition coverage");
        $display("PASS exposure transitions dark neutral bright dark small-lamp neutral frames=%0d pixels=%0d latency=4",accepted,checked);
        $finish;
    end
    initial begin #2000000;$fatal(1,"Transition timeout");end
endmodule
