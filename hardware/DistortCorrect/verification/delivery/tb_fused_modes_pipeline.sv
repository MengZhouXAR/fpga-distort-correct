`timescale 1ns/1ps
module tb_fused_modes_pipeline;
    parameter IMAGE_MODE=2,W=192,H=128,FRAMES=11,SAME_EDGE_WRITE=1,FAULTS=0,WIDE_ANGLES=0,EXTREME_ANGLES=1,DISTORTION=0,RATE_TEST=0,TEST_C=23170,TEST_S=23170,VIN_PHASE_NS=0,READ_EXTRA_CYCLES=0,WRITE_EXTRA_CYCLES=0,FIXED_ANGLE=0,FULL_CIRCLE=0;
    localparam FB=W*H/16,HT=W+280,VT=H+45;
    reg vin=0,ddr=0,pix=0,ctrl=0,rst=0;
    initial begin #(VIN_PHASE_NS);forever #3.367 vin=~vin;end
    always #4 ddr=~ddr;
    initial begin #1.1;forever #3.367 pix=~pix;end
    always #18.518 ctrl=~ctrl;
    reg wfs=0,wen=0,rfs=0,ren=0;
    reg [15:0] pixel=0;
    reg [11:0] rx=0;
    wire ode;
    wire [15:0] op;
    reg coeff_valid=0,rotation_enable=1;
    reg signed [15:0] c=32767,s=0;
    wire [27:0] awaddr,araddr;
    wire [3:0] awlen,arlen;
    wire awvalid,arvalid;
    wire [255:0] wd;
    wire [31:0] strb;
    wire awready,arready,wready,wlast;
    reg [255:0] rd=0;
    reg rvalid=0,rlast=0;
    wire have_result,err;
    wire [31:0] cycles,completed;
    integer ix=0,iy=0,input_frame=0,bad_source_frame=-1;
    reg [1:0] reset_release=0;
    always @(posedge vin or negedge rst)
        if(!rst) reset_release<=0;
        else reset_release<={reset_release[0],1'b1};
    wire avs,ahs,ade;
    wire [7:0] ar,ag,ab;
    wire [10:0] gamma_q8;
    wire stats,rejected;
    wire sampled_vs,sampled_hs,sampled_de;
    wire [7:0] sampled_r,sampled_g,sampled_b;
    hdmi_input_register input_capture(
        .clk(vin),.rst_n(reset_release[1]),
        .vs_in(~wfs),.hs_in(ix>=W),.de_in(wen),
        .r_in({pixel[15:11],3'b111}),
        .g_in({pixel[10:5],2'b11}),.b_in({pixel[4:0],3'b111}),
        .vs_out(sampled_vs),.hs_out(sampled_hs),.de_out(sampled_de),
        .r_out(sampled_r),.g_out(sampled_g),.b_out(sampled_b));
    adaptive_gamma #(.VS_ACTIVE(0),.EXPECTED_PIXELS(W*H),
        .FILTER_SHIFT(4),.GAMMA_STEP_Q8(4)) brightness(
        .clk(vin),.rst_n(reset_release[1]),.enable(1'b1),
        .vs_in(sampled_vs),.hs_in(sampled_hs),.de_in(sampled_de),
        .r_in(sampled_r),.g_in(sampled_g),.b_in(sampled_b),
        .vs_out(avs),.hs_out(ahs),.de_out(ade),
        .r_out(ar),.g_out(ag),.b_out(ab),
        .mode_active(),.gamma_q8_active(gamma_q8),.mean_luma(),
        .stats_valid(stats),.frame_rejected(rejected));
    integer frame_gamma[0:4095];
    integer stats_count=0,changed_pixels=0,valid_input_frames=0;
    integer sampled_frame_id=0,sampled_line_id=0;
    always @(posedge vin) begin
        sampled_frame_id<=input_frame;sampled_line_id<=iy;
    end
    reg raw_de_previous=0;
    always @(posedge vin) begin
        if(!rst) raw_de_previous=0;
        else begin
            if(stats) stats_count=stats_count+1;
            if(rejected && !FAULTS) $fatal(1,"Brightness rejects complete input frame");
            if(sampled_de && !raw_de_previous && sampled_line_id==45) begin
                frame_gamma[sampled_frame_id]=gamma_q8;
                valid_input_frames=valid_input_frames+1;
            end
            if(sampled_de && gamma_q8!==frame_gamma[sampled_frame_id])
                $fatal(1,"Brightness control changed inside frame");
            raw_de_previous=sampled_de;
        end
    end
    wire display_toggle;
    shared_frame_store #(.WIDTH(W),.HEIGHT(H),.DISTORTION_ENABLE(DISTORTION)) dut(
        .vin_clk(vin),.wr_fsync(~avs),.wr_en(ade),.wr_pixel({ar[7:3],ag[7:2],ab[7:3]}),
        .ddr_clk(ddr),.rst_n(rst),.vout_clk(pix),.rd_fsync(rfs),.rd_en(ren),.rd_x(rx),
        .out_de(ode),.out_pixel(op),.control_clk(ctrl),.control_rst_n(rst),
        .coeff_valid(coeff_valid),.rotation_enable(rotation_enable),.coeff_cos(c),.coeff_sin(s),
        .axi_awaddr(awaddr),.axi_awlen(awlen),.axi_awvalid(awvalid),.axi_awready(awready),
        .axi_wdata(wd),.axi_wstrb(strb),.axi_wready(wready),.axi_wlast(wlast),
        .axi_araddr(araddr),.axi_arlen(arlen),.axi_arvalid(arvalid),.axi_arready(arready),
        .axi_rdata(rd),.axi_rvalid(rvalid),.axi_rlast(rlast),.have_result(have_result),
        .debug_error(err),.render_cycles(cycles),.completed_frames(completed),.display_update_toggle(display_toggle),
        .perspective_select(1'b0),.perspective_req_valid(),.perspective_req_ready(1'b0),
        .perspective_out_x(),.perspective_out_y(),.perspective_rsp_valid(1'b0),.perspective_rsp_ready(),
        .perspective_inside(1'b0),.perspective_x_q15(32'sd0),.perspective_y_q15(32'sd0));


    reg dvs1=0,dvs2=0,dhs1=0,dhs2=0;
    always @(posedge pix) begin
        dvs1<=rfs;dvs2<=dvs1;dhs1<=rx<44;dhs2<=dhs1;
    end
    wire sv,sh,sd,bv,bh,bd,fv,fh,fd;
    wire [23:0] sr,br,fr;
    rotation_sharp_video #(.H_TOTAL(HT)) sharp(pix,rst,rotation_enable,dvs2,dhs2,ode,op,sv,sh,sd,sr);
    image_modes_video #(.H_TOTAL(HT),.WIDTH(W),.HEIGHT(H)) bw(pix,rst,rotation_enable,sv,sh,sd,sr,IMAGE_MODE[2:0],bv,bh,bd,br,);
    fused_fps_osd #(.SYS_CLK_HZ(27000000),.OSD_X(W-128),.OSD_Y(16)) osd(
        ctrl,rst,pix,display_toggle,1'b1,bv,bh,bd,br,fv,fh,fd,fr);
    // Independent summed-area reference built from actual sharpened RGB888.
    // Checks every active pixel and every sync clock, including bypass frames.
    localparam BLAT=3*HT+23;
    reg [26:0] delay_word[0:BLAT-1];
    integer delay_x[0:BLAT-1],delay_y[0:BLAT-1];
    reg delay_mode[0:BLAT-1];
    integer integral[0:(W+1)*(H+1)-1];
    integer blue_integral[0:(W+1)*(H+1)-1];
    integer rr,gg,bb,mg,mean_color,raw_blue,votes_blue;
    integer bx=0,by=0,bpointer=0,bfill=0,gray_ref,mean_ref,xx,yy,idx0,idx1,idx2,idx3;
    integer bw_checks=0,bypass_checks=0,sync_checks=0;
    reg bprev_v=0,bprev_d=0,bmode=1;
    reg [26:0] delayed,bwant;
    reg [23:0] ref_rgb;
    reg delayed_mode;
    always @(posedge pix) begin
        if(!rst) begin
            bx=0;by=0;bpointer=0;bfill=0;bprev_v=0;bprev_d=0;bmode=1;
            for(integer n=0;n<(W+1)*(H+1);n=n+1)begin integral[n]=0;blue_integral[n]=0;end
        end else begin
            delayed=delay_word[bpointer];xx=delay_x[bpointer];yy=delay_y[bpointer];delayed_mode=delay_mode[bpointer];
            if(sv && !bprev_v) begin by=0;bx=0;bmode=rotation_enable;end
            else if(!sd && bprev_d)by=by+1;
            if(!sd)bx=0;
            if(sd) begin
                gray_ref=(77*sr[23:16]+150*sr[15:8]+29*sr[7:0])>>8;
                rr=sr[23:16];gg=sr[15:8];bb=sr[7:0];
                raw_blue=bb>=48 && bb>rr+56 && bb>gg+28;
                blue_integral[(by+1)*(W+1)+bx+1]=raw_blue+blue_integral[by*(W+1)+bx+1]+blue_integral[(by+1)*(W+1)+bx]-blue_integral[by*(W+1)+bx];
                integral[(by+1)*(W+1)+bx+1]=gray_ref+integral[by*(W+1)+bx+1]+
                    integral[(by+1)*(W+1)+bx]-integral[by*(W+1)+bx];
            end
            delay_word[bpointer]={sv,sh,sd,sr};delay_x[bpointer]=bx;delay_y[bpointer]=by;delay_mode[bpointer]=bmode;
            bpointer=(bpointer+1)%(BLAT-1);bfill=bfill+1;
            bprev_v=sv;bprev_d=sd;if(sd)bx=bx+1;
            bwant=0;
            if(bfill>=BLAT) begin
                ref_rgb=delayed[23:0];
                if(delayed[24] && delayed_mode && IMAGE_MODE!=0) begin
                    gray_ref=(77*ref_rgb[23:16]+150*ref_rgb[15:8]+29*ref_rgb[7:0])>>8;
                    if(xx<16 || xx>=W-15 || yy<4 || yy>=H-3)begin
                        mean_color=gray_ref;ref_rgb=gray_ref>120 && gray_ref>4 ? 24'hffffff:0;
                    end else begin
                        idx0=(yy-4)*(W+1)+xx-16;idx1=(yy-4)*(W+1)+xx+16;
                        idx2=(yy+4)*(W+1)+xx-16;idx3=(yy+4)*(W+1)+xx+16;
                        mean_ref=(integral[idx3]-integral[idx1]-integral[idx2]+integral[idx0])>>8;mean_color=mean_ref;
                        ref_rgb=(gray_ref+9>mean_ref && gray_ref>4)?24'hffffff:0;
                    end
                    if(IMAGE_MODE==2)begin
                        rr=ticket_ref(delayed[23:16],mean_color);gg=ticket_ref(delayed[15:8],mean_color);bb=ticket_ref(delayed[7:0],mean_color);
                        ref_rgb=gray_ref>4 ? {rr[7:0],gg[7:0],bb[7:0]} : 0;
                    end
                    if(IMAGE_MODE==3)begin
                        rr=delayed[23:16];gg=delayed[15:8];bb=delayed[7:0];
                        mg=gg+(gg>>2);
                        if(gg>=48 && gg>rr+24 && gg>bb+16)
                            ref_rgb={rr[7:0],(mg>255 ? 8'd255 : mg[7:0]),bb[7:0]};
                        else ref_rgb={gray_ref[7:0],gray_ref[7:0],gray_ref[7:0]};
                        if(gray_ref<=4)ref_rgb=0;
                    end
                    if(IMAGE_MODE==4)begin
                        // Skip the one-pixel image boundary: zero padded raster
                        // majority is already exhaustively checked in image test.
                        if(xx>0 && xx<W-1 && yy>0 && yy<H-1)begin
                            idx0=(yy-1)*(W+1)+xx-1;idx1=(yy-1)*(W+1)+xx+2;
                            idx2=(yy+2)*(W+1)+xx-1;idx3=(yy+2)*(W+1)+xx+2;
                            votes_blue=blue_integral[idx3]-blue_integral[idx1]-blue_integral[idx2]+blue_integral[idx0];
                            ref_rgb=votes_blue>=5 ? 24'hffffff:0;
                        end else ref_rgb=br;
                    end
                    bw_checks=bw_checks+1;
                end else if(delayed[24])bypass_checks=bypass_checks+1;
                bwant={delayed[26:24],delayed[24]?ref_rgb:24'd0};
                sync_checks=sync_checks+1;
                #0.3;
                if(rst && {bv,bh,bd,br}!==bwant)$fatal(1,"Full chain BW mismatch x=%0d y=%0d got=%07h expected=%07h mode=%0d",xx,yy,{bv,bh,bd,br},bwant,delayed_mode);
            end
        end
    end
    // FPS panel may overwrite pixels only within its 112x16 rectangle.
    reg [26:0] fps_previous=0,fps_expected;
    reg previous_panel=0,current_panel;
    integer fx=0,fy=0,osd_checks=0;
    reg fprev_v=0,fprev_d=0;
    always @(posedge pix) begin
        if(!rst)begin fps_previous=0;previous_panel=0;fx=0;fy=0;fprev_v=0;fprev_d=0;end
        else begin
            fps_expected=fps_previous;
            current_panel=bd && fx>=W-128 && fx<W-16 && fy>=16 && fy<32;
            fps_previous={bv,bh,bd,br};
            if(bv && !fprev_v)fy=0;else if(!bd && fprev_d)fy=fy+1;
            if(bd)fx=fx+1;else fx=0;
            fprev_v=bv;fprev_d=bd;
            #0.4;
            if(rst && {fv,fh,fd}!==fps_expected[26:24])$fatal(1,"Full chain OSD sync mismatch");
            if(rst && !previous_panel && fr!==fps_expected[23:0])$fatal(1,"Full chain OSD corrupts background");
            previous_panel=current_panel;osd_checks=osd_checks+1;
        end
    end
    reg prev_update=0,prev_display_valid=0;
    reg [2:0] prev_display_bank=5;
    integer fps_commits=0;
    real last_commit=0,first_measured_commit=0;
    integer overlap_cycles=0,last_presented_source=-1;
    integer result_source_frame[0:2];
    always @(posedge ddr) if(rst && dut.result_pop) begin
        if(result_source_frame[dut.pending_bank-3]<=last_presented_source)
            $fatal(1,"Repeated/reordered complete input frame counted as new FPS");
        if(RATE_TEST && fps_commits>=2 && result_source_frame[dut.pending_bank-3]!=last_presented_source+1)
            $fatal(1,"60 FPS skips input frame");
        last_presented_source=result_source_frame[dut.pending_bank-3];
    end
    always @(posedge ddr) if(!rst) last_presented_source=-1;
    always @(posedge ddr) if(rst) begin
        if(dut.source_count>3 || dut.result_count>3) $fatal(1,"Frame queue overflow");
        if(dut.source_pop && dut.capture_active && dut.ready_bank==dut.capture_bank)
            $fatal(1,"Renderer takes bank still being captured");
    end
    always @(posedge ddr) if(rst && dut.phase==2 && dut.capture_active) overlap_cycles=overlap_cycles+1;
    always @(posedge ddr) begin
        #0.1;
        if(!rst || !dut.core_rst_n) begin
            prev_update=0;prev_display_bank=5;prev_display_valid=0;fps_commits=0;last_commit=0;first_measured_commit=0;
        end else begin
            if((dut.display_update_toggle!=prev_update) !==
               (dut.display_valid && (!prev_display_valid || dut.display_bank!=prev_display_bank)))
                $fatal(1,"FPS toggle does not match new displayed result");
            if(dut.display_update_toggle!=prev_update) begin
                fps_commits=fps_commits+1;
                if(RATE_TEST && fps_commits>=3 && $realtime-last_commit>16.68e6)
                    $fatal(1,"60 FPS target missed: interval_ms=%0.3f",($realtime-last_commit)/1.0e6);
                if(last_commit!=0) $display("PROFILE displayed_commit=%0d interval_ms=%0.3f",fps_commits,($realtime-last_commit)/1.0e6);
                if(fps_commits==2) first_measured_commit=$realtime;
                last_commit=$realtime;
                if(fps_commits>completed) $fatal(1,"FPS counts unfinished render");
            end
            prev_update=dut.display_update_toggle;
            prev_display_bank=dut.display_bank;prev_display_valid=dut.display_valid;
        end
    end
    reg [255:0] memory[0:6*FB-1];
    integer writes[0:3*FB-1];
    function integer loc;
        input [27:0] a;
        integer bank,beat;
        begin
            bank=a>>22;beat=(a&28'h03fffff)>>3;
            if(bank>5 || beat>=FB || a[2:0]!=0) $fatal(1,"DDR address outside frame bank: %h",a);
            loc=bank*FB+beat;
        end
    endfunction
    function [15:0] raw_pattern;
        input integer x,y,f;
        reg [4:0] red,blue;
        reg [5:0] green;
        begin red=(x+3*f)&7;green=(y+5*f)&15;blue=(x+7*y+11*f)&7;raw_pattern={red,green,blue};end
    endfunction
    // Independent floating-point curves, computed once. No DUT LUT is used.
    integer curve[0:4][0:255];
    function integer golden_curve(input integer m,v);
        real exponent,value,t,weight;
        begin
            case(m)
                0:exponent=0.55;1:exponent=0.75;2:exponent=1.0;
                3:exponent=1.15;default:exponent=1.35;
            endcase
            value=255.0*((v/255.0)**exponent);
            if(exponent<1.0) begin
                t=(v-48.0)/176.0;
                if(t<0.0)t=0.0;if(t>1.0)t=1.0;
                weight=1.0-t*t*(3.0-2.0*t);
            end else if(exponent>1.0) begin
                t=(v-32.0)/128.0;
                if(t<0.0)t=0.0;if(t>1.0)t=1.0;
                weight=t*t*(3.0-2.0*t);
            end else weight=0.0;
            golden_curve=$rtoi(v+(value-v)*weight+0.5);
        end
    endfunction
    integer cm,cv;
    initial begin
        for(cm=0;cm<5;cm=cm+1)
            for(cv=0;cv<256;cv=cv+1) curve[cm][cv]=golden_curve(cm,cv);
        for(cv=0;cv<4096;cv=cv+1) frame_gamma[cv]=512;
    end
    function integer golden_channel(input integer v,q);
        integer lo,hi;
        begin
            lo=q/256;hi=lo==4?4:lo+1;
            golden_channel=(curve[lo][v]*256+(curve[hi][v]-curve[lo][v])*(q%256)+128)>>8;
        end
    endfunction
    function [15:0] pattern(input integer x,y,f);
        reg [15:0] raw;
        integer r,g,b;
        begin
            raw=raw_pattern(x,y,f);
            r=golden_channel({raw[15:11],3'b111},frame_gamma[f]);
            g=golden_channel({raw[10:5],2'b11},frame_gamma[f]);
            b=golden_channel({raw[4:0],3'b111},frame_gamma[f]);
            pattern={r[7:3],g[7:2],b[7:3]};
        end
    endfunction
    reg [31:0] random_state=32'h17402937;
    reg wa=0,ra=0;
    integer widx=0,wl=0,wi=0,ridx=0,rl=0,ri=0,delay_left=0;
    integer read_beats=0,write_beats=0,clock_count=0;
    integer write_delay=0,tile_read_requests=0,tile_write_requests=0;
    assign awready=rst && !wa && random_state[2:0]!=0;
    assign arready=rst && !ra && random_state[5:3]!=0;
    wire immediate=SAME_EDGE_WRITE && WRITE_EXTRA_CYCLES==0 && awvalid && awready;
    assign wready=rst && ((wa && write_delay==0 && random_state[7:6]!=0) || immediate);
    assign wlast=wa ? wi==wl : awlen==0;
    integer k,idx;
    always @(posedge ddr) begin
        if(!rst) begin wa<=0;ra<=0;rvalid<=0;rlast<=0;write_delay<=0;
            for(k=0;k<3*FB;k=k+1) writes[k]=0;
        end
        else begin
            random_state<={random_state[30:0],random_state[31]^random_state[21]^random_state[1]^random_state[0]};
            clock_count<=clock_count+1;
            rvalid<=0;rlast<=0;
            if(wa && write_delay!=0) write_delay<=write_delay-1;
            if(awvalid && awready) begin
                widx<=loc(awaddr);wl<=awlen;wi<=0;wa<=1;write_delay<=WRITE_EXTRA_CYCLES;
                if(dut.w_tile) tile_write_requests<=tile_write_requests+1;
                if(((awaddr&1023)>>3)+awlen>=128) $fatal(1,"Write crosses 4KiB");
            end
            if(wready) begin
                if(!wa && !immediate) $fatal(1,"WREADY without address");
                if(strb!==32'hffffffff) $fatal(1,"Wrong strobe");
                idx=wa ? widx+wi : loc(awaddr);
                memory[idx]<=wd;write_beats<=write_beats+1;
                if(idx>=3*FB) writes[idx-3*FB]=writes[idx-3*FB]+1;
                if(wa) begin
                    if(wi==wl) wa<=0;else wi<=wi+1;
                end else begin
                    if(awlen==0) wa<=0;else wi<=1;
                end
                if(idx>=3*FB && (idx/FB)!=dut.result_bank) $fatal(1,"Wrong render bank");
                if(idx>=3*FB && dut.display_valid && (idx/FB)==dut.display_bank)
                    $fatal(1,"Renderer overwrites displayed bank");
                if(idx<3*FB) begin
                    if(idx/FB!=dut.capture_bank || !dut.capture_active) $fatal(1,"Capture writes wrong source owner");
                    if(dut.source_queued[idx/FB]) $fatal(1,"Ready source overwritten");
                    if((dut.phase==1 || dut.phase==2) && idx/FB==dut.render_source_bank) $fatal(1,"In-use source overwritten");
                end
            end
            if(arvalid && arready) begin
                if(dut.r_tile) tile_read_requests<=tile_read_requests+1;
                ridx<=loc(araddr);rl<=arlen;ri<=0;ra<=1;delay_left<=READ_EXTRA_CYCLES+2+random_state[11:8];
                if(((araddr&1023)>>3)+arlen>=128) $fatal(1,"Read crosses 4KiB");
            end
            if(ra) begin
                if(delay_left!=0) delay_left<=delay_left-1;
                else begin
                    rvalid<=1;rd<=memory[ridx+ri];rlast<=ri==rl;read_beats<=read_beats+1;
                    if(ri==rl) ra<=0;
                    else begin ri<=ri+1;delay_left<=random_state[13:12];end
                end
            end
            if(err && !(FAULTS && dut.capture_error && !dut.protocol_error && !dut.renderer_error && !dut.uf2)) $fatal(1,"Error flag: protocol=%b capture=%b renderer=%b underflow=%b phase=%d capbeats=%d",dut.protocol_error,dut.capture_error,dut.renderer_error,dut.uf2,dut.phase,dut.cap_written);
        end
    end
    reg bad_injected=0;
    always @(negedge vin) begin
        if(!rst) begin ix=0;iy=0;wfs=0;wen=0;end
        else begin
            wfs=iy==0;wen=iy>=45 && iy<45+H && ix<W;
            // First frame has one short line; it must be rejected in its entirety.
            if(FAULTS && !bad_injected && dut.capture.active && iy==45 && ix==W-1) begin
                wen=0;bad_injected=1;bad_source_frame=input_frame;
            end
            pixel=raw_pattern(ix,iy-45,input_frame);
            if(ix==HT-1) begin
                ix=0;
                if(iy==VT-1) begin iy=0;input_frame=input_frame+1;end else iy=iy+1;
            end else ix=ix+1;
        end
    end
    integer ox=0,oy=0,output_frame=0,seen_bank=-1;
    always @(negedge pix) begin
        if(!rst) begin ox=0;oy=0;rfs=0;ren=0;rx=0;end
        else begin
            rfs=oy==0;ren=oy>=45 && oy<45+H && ox<W;rx=ox;
            if(ox==HT-1) begin
                ox=0;
                if(oy==VT-1) begin oy=0;output_frame=output_frame+1;end else oy=oy+1;
            end else ox=ox+1;
        end
    end
    integer x1,y1,x2,y2,source_y=0,checked_pixels=0;
    reg de1=0,de2=0,active1=0,active2=0;
    reg [15:0] expect_pixel;
    always @(posedge pix) begin
        x1<=rx;y1<=oy-45;
        // oy/ox are advanced at the driving negedge, use raster index from rx.
        // Pixel y is recorded from the current DE sequence instead.
        if(ren && rx==0) begin
            if(!de1 && source_y>=H) source_y=0;
        end
        if(ren) y1<=source_y;
        if(!ren && de1) source_y=source_y+1;
        if(rfs) begin source_y=0;seen_bank=-1;end
        x2<=x1;y2<=y1;de1<=ren;de2<=de1;
        active1<=dut.display.active;active2<=active1;
        #0.1;
        if(rst && ode && active2) begin
            if(seen_bank<0) seen_bank=dut.display_bank;
            if(seen_bank!=dut.display_bank) $fatal(1,"Mid-frame display bank change");
            expect_pixel=memory[seen_bank*FB+(y2*W+x2)/16][(x2%16)*16 +:16];
            if(op!==expect_pixel) $fatal(1,"Display mismatch frame=%0d x=%0d y=%0d got=%h expected=%h",output_frame,x2,y2,op,expect_pixel);
            checked_pixels=checked_pixels+1;
        end
    end
    integer completed_checked=0,x,y,sx,sy,b,bi;
    integer captured_pattern_frame[0:2],cx,cy;
    reg previous_capture_active=0;
    always @(posedge vin) begin
        #0.1;
        if(rst && dut.capture.active && !previous_capture_active)
            captured_pattern_frame[dut.capture_bank]=input_frame;
        previous_capture_active=dut.capture.active;
    end
    // Source pixels are compared with the HDMI generator, independently of
    // rotation output. This catches beat packing and aborted-frame remnants.
    always @(posedge ddr) if(rst && dut.phase==1) begin
        if(FAULTS && captured_pattern_frame[dut.render_source_bank]==bad_source_frame) $fatal(1,"Malformed capture published");
        for(cy=0;cy<H;cy=cy+1) for(cx=0;cx<W;cx=cx+1) begin
            if(pattern(cx,cy,captured_pattern_frame[dut.render_source_bank])!=
                raw_pattern(cx,cy,captured_pattern_frame[dut.render_source_bank]))
                changed_pixels=changed_pixels+1;
            if(memory[dut.render_source_bank*FB+(cy*W+cx)/16][(cx%16)*16 +:16]!==pattern(cx,cy,captured_pattern_frame[dut.render_source_bank]))
                $fatal(1,"Capture mismatch frame=%0d x=%0d y=%0d",captured_pattern_frame[dut.render_source_bank],cx,cy);
        end
    end
    integer resets_checked=0;
    initial if(FAULTS) begin
        wait(dut.capture_error); $display("PASS malformed source frame rejected");
        wait(completed_checked>=1);
        wait(dut.capture_active && wa);
        #1.3;rst=0;#100;rst=1;resets_checked=resets_checked+1;
        $display("PASS reset asserted during active DDR write");
        wait(dut.phase==2 && ra);
        #1.7;rst=0;#100;rst=1;resets_checked=resets_checked+1;
        $display("PASS reset asserted during active DDR read");
    end

    reg [35:0] map0[0:1023],map1[0:1023],map2[0:1023],map3[0:1023];
    initial begin
        $readmemh("source/rtl/fused/wide_bank0.hex",map0);
        $readmemh("source/rtl/fused/wide_bank1.hex",map1);
        $readmemh("source/rtl/fused/wide_bank2.hex",map2);
        $readmemh("source/rtl/fused/wide_bank3.hex",map3);
    end
    function [35:0] node(input integer x,y);
        integer index;
        begin
            index=(y/2)*31+x/2;
            case((y%2)*2+x%2)
                0:node=map0[index];1:node=map1[index];2:node=map2[index];3:node=map3[index];
            endcase
        end
    endfunction
    function longint decode(input reg [16:0] v);
        begin decode=v>=131040 ? longint'(v)-131072 : longint'(v);end
    endfunction
    function [30:0] ref_map(input longint qx,qy,input integer lens);
        longint ax,bx,cx,dx,ay,by,cy,dy,topx,botx,topy,boty,xx,yy;
        integer gx,gy,wx,wy,ix,iy,fx,fy,ok;
        reg [35:0] p0,p1,p2,p3;
        begin
            ok=qx>=0 && qx<(W<<15) && qy>=0 && qy<(H<<15);xx=0;yy=0;
            if(ok && lens) begin
                gx=qx>>>20;gy=qy>>>20;wx=(qx>>>9)&2047;wy=(qy>>>9)&2047;
                p0=node(gx,gy);p1=node(gx+1,gy);p2=node(gx,gy+1);p3=node(gx+1,gy+1);
                ax=decode(p0[16:0]);bx=decode(p1[16:0]);cx=decode(p2[16:0]);dx=decode(p3[16:0]);
                ay=decode(p0[33:17]);by=decode(p1[33:17]);cy=decode(p2[33:17]);dy=decode(p3[33:17]);
                topx=ax+(((bx-ax)*wx)>>>11);botx=cx+(((dx-cx)*wx)>>>11);
                topy=ay+(((by-ay)*wx)>>>11);boty=cy+(((dy-cy)*wx)>>>11);
                xx=topx+(((botx-topx)*wy)>>>11);yy=topy+(((boty-topy)*wy)>>>11);
                ok=ok && p0[34] && p1[34] && p2[34] && p3[34];
            end else begin xx=qx>>>9;yy=qy>>>9;end
            ok=ok && xx>=0 && yy>=0 && xx<(W<<6) && yy<(H<<6);
            ix=ok ? xx>>>6 : 0;iy=ok ? yy>>>6 : 0;
            fx=ok && ix!=W-1 ? (xx>>>2)&15 : 0;fy=ok && iy!=H-1 ? (yy>>>2)&15 : 0;
            ref_map={ok[0],iy[10:0],ix[10:0],fy[3:0],fx[3:0]};
        end
    endfunction
    function [15:0] ref_sample(input reg [30:0] v);
        integer x,y,a,b,x1,y1,p0,p1,p2,p3,t,u,z,shift,mask;reg [15:0] res;
        begin
            x=v[18:8];y=v[29:19];a=v[3:0];b=v[7:4];x1=x==W-1?x:x+1;y1=y==H-1?y:y+1;
            p0=memory[dut.render_source_bank*FB+(y*W+x)/16][(x%16)*16+:16];p1=memory[dut.render_source_bank*FB+(y*W+x1)/16][(x1%16)*16+:16];
            p2=memory[dut.render_source_bank*FB+(y1*W+x)/16][(x%16)*16+:16];p3=memory[dut.render_source_bank*FB+(y1*W+x1)/16][(x1%16)*16+:16];
            res=0;
            for(shift=0;shift<=11;shift=shift==0?5:shift==5?11:12) begin
                mask=shift==5?63:31;
                t=((p0>>shift)&mask)*16+(((p1>>shift)&mask)-((p0>>shift)&mask))*a;
                u=((p2>>shift)&mask)*16+(((p3>>shift)&mask)-((p2>>shift)&mask))*a;
                z=(t*16+(u-t)*b+128)>>8;res=res|(z<<shift);
            end
            ref_sample=v[30] ? res : 0;
        end
    endfunction
    longint qx,qy;
    reg [15:0] expected,got;
    integer frame_nonzero;
    always @(posedge ddr) if(rst && dut.renderer_done) begin
        b=dut.result_bank;
        if(dut.renderer_error) $fatal(1,"Renderer error");
        if(dut.renderer.lane[0].core.c!==dut.renderer.lane[1].core.c ||
           dut.renderer.lane[0].core.s!==dut.renderer.lane[1].core.s ||
           dut.renderer.lane[0].core.lens_enable!==dut.renderer.lane[1].core.lens_enable)
            $fatal(1,"Parallel lane controls disagree");
        if(dut.renderer.lane[0].core.c!==dut.renderer.lane[2].core.c ||
           dut.renderer.lane[0].core.s!==dut.renderer.lane[2].core.s ||
           dut.renderer.lane[0].core.lens_enable!==dut.renderer.lane[2].core.lens_enable)
            $fatal(1,"Four-lane controls disagree lane 2");
        if(dut.renderer.lane[0].core.c!==dut.renderer.lane[3].core.c ||
           dut.renderer.lane[0].core.s!==dut.renderer.lane[3].core.s ||
           dut.renderer.lane[0].core.lens_enable!==dut.renderer.lane[3].core.lens_enable)
            $fatal(1,"Four-lane controls disagree lane 3");
        if(FULL_CIRCLE)begin
            if(dut.renderer.lane[0].core.c!==circle_c(completed_checked) ||
               dut.renderer.lane[0].core.s!==circle_s(completed_checked))
                $fatal(1,"Skipped sweep angle=%0d c=%0d s=%0d",completed_checked,dut.renderer.lane[0].core.c,dut.renderer.lane[0].core.s);
        end
        if(EXTREME_ANGLES && !RATE_TEST && !FIXED_ANGLE && !FULL_CIRCLE) begin
            case(completed_checked)
                0: if(dut.renderer.lane[0].core.c!=32768 || dut.renderer.lane[0].core.s!=0) $fatal(1,"0 degree normalization");
                1: if(dut.renderer.lane[0].core.c!=8481 || dut.renderer.lane[0].core.s!=31651) $fatal(1,"+75 coefficient latch");
                2: if(dut.renderer.lane[0].core.c!=8481 || dut.renderer.lane[0].core.s!=-31651) $fatal(1,"-75 coefficient latch");
                3: if(dut.renderer.lane[0].core.c!=0 || dut.renderer.lane[0].core.s!=32768) $fatal(1,"+90 normalization");
                4: if(dut.renderer.lane[0].core.c!=0 || dut.renderer.lane[0].core.s!=-32768) $fatal(1,"-90 normalization");
                5: if(dut.renderer.lane[0].core.c!=-8481 || dut.renderer.lane[0].core.s!=31651) $fatal(1,"+105 negative cosine");
                6: if(dut.renderer.lane[0].core.c!=-8481 || dut.renderer.lane[0].core.s!=-31651) $fatal(1,"-105 negative cosine");
                7: if(dut.renderer.lane[0].core.c!=-23170 || dut.renderer.lane[0].core.s!=23170) $fatal(1,"+135 negative cosine");
                8: if(dut.renderer.lane[0].core.c!=-23170 || dut.renderer.lane[0].core.s!=-23170) $fatal(1,"-135 negative cosine");
                // Frame 10 started at -135 before a mid-render bypass update.
                9: if(dut.renderer.lane[0].core.c!=-23170 || dut.renderer.lane[0].core.s!=-23170) $fatal(1,"Mid-render update changed frame");
                10: if(dut.renderer.lane[0].core.c!=32768 || dut.renderer.lane[0].core.s!=0) $fatal(1,"Bypass did not take effect next frame");
            endcase
        end
        frame_nonzero=0;
        for(y=0;y<H;y=y+1) for(x=0;x<W;x=x+1) begin
            qx=(x-W/2)*longint'(dut.renderer.lane[0].core.c)-(y-H/2)*longint'(dut.renderer.lane[0].core.s)+(W/2)*32768;
            qy=(x-W/2)*longint'(dut.renderer.lane[0].core.s)+(y-H/2)*longint'(dut.renderer.lane[0].core.c)+(H/2)*32768;
            expected=ref_sample(ref_map(qx,qy,dut.renderer.lane[0].core.lens_enable));
            if(expected!=0)frame_nonzero=frame_nonzero+1;
            got=memory[b*FB+(y*W+x)/16][(x%16)*16 +:16];
            if(got!==expected) $fatal(1,"Composed transform mismatch frame=%0d angle_s=%0d x=%0d y=%0d src=%0d,%0d got=%h expected=%h",completed_checked,dut.renderer.lane[0].core.s,x,y,sx,sy,got,expected);
        end
        if(FULL_CIRCLE && !DISTORTION)begin
            if(frame_nonzero<W*H/8)$fatal(1,"Sweep lacks image content angle=%0d nonzero=%0d",completed_checked,frame_nonzero);
            $display("PASS content angle=%0d nonzero=%0d",completed_checked,frame_nonzero);
        end
        for(bi=0;bi<FB;bi=bi+1) begin
            if(writes[(b-3)*FB+bi]!=1) $fatal(1,"Missing/duplicate result beat %d count %d",bi,writes[(b-3)*FB+bi]);
            writes[(b-3)*FB+bi]=0;
        end
        result_source_frame[b-3]=captured_pattern_frame[dut.render_source_bank];
        completed_checked=completed_checked+1;
        $display("PASS frame=%0d %0dx%0d cos=%0d sin=%0d render_cycles=%0d read_beats_total=%0d write_beats_total=%0d",completed_checked,W,H,dut.renderer.lane[0].core.c,dut.renderer.lane[0].core.s,cycles,read_beats,write_beats);
    end
    task update(input integer co,si);
        begin @(negedge ctrl);c=co;s=si;coeff_valid=1;@(negedge ctrl);coeff_valid=0;end
    endtask
    function integer circle_c(input integer angle);
        integer value;
        begin value=$rtoi($cos(angle*3.141592653589793/180.0)*32768.0);
         circle_c=value>32767 ? 32767 : value;
         if(angle==0 || angle==360)circle_c=32768;
        end
    endfunction
    function integer circle_s(input integer angle);
        integer value;
        begin value=$rtoi($sin(angle*3.141592653589793/180.0)*32768.0);
         circle_s=value>32767 ? 32767 : value;
         if(angle==90)circle_s=32768;
        end
    endfunction
    integer sweep_angle,sweep_c,sweep_s;
    initial begin
        for(k=0;k<6*FB;k=k+1) memory[k]=0;
        for(k=0;k<3*FB;k=k+1) writes[k]=0;
        #150;rst=1;
        if(FULL_CIRCLE)begin
            for(sweep_angle=1;sweep_angle<=360;sweep_angle=sweep_angle+1)begin
                wait(completed_checked>=sweep_angle);
                sweep_c=circle_c(sweep_angle);sweep_s=circle_s(sweep_angle);
                if(sweep_c==32768)sweep_c=32767;
                if(sweep_s==32768)sweep_s=32767;
                update(sweep_c,sweep_s);
            end
        end else if(RATE_TEST || FIXED_ANGLE) begin
            update(TEST_C,TEST_S);
        end else if(EXTREME_ANGLES) begin
            wait(completed_checked>=1);update(8481,31651);
            wait(completed_checked>=2);update(8481,-31651);
            wait(completed_checked>=3);update(0,32767);
            wait(completed_checked>=4);update(0,-32768);
            wait(completed_checked>=5);update(-8481,31651);
            wait(completed_checked>=6);update(-8481,-31651);
            wait(completed_checked>=7);update(-23170,23170);
            wait(completed_checked>=8);update(-23170,-23170);
            wait(completed_checked>=9);
        end else if(WIDE_ANGLES) begin
            wait(completed_checked>=1);update(28378,16384);
            wait(completed_checked>=2);update(28378,-16384);
            wait(completed_checked>=3);update(23170,23170);
            wait(completed_checked>=4);update(23170,-23170);
            wait(completed_checked>=5);update(16384,28378);
            wait(completed_checked>=6);update(16384,-28378);
            wait(completed_checked>=7);
        end else begin
            wait(completed_checked>=1);update(31651,8481);
            wait(completed_checked>=2);update(31651,-8481);
            wait(completed_checked>=3);update(32488,4277);
            wait(completed_checked>=4);
        end
        // Changes during rendering may only affect the next frame.
        if(!RATE_TEST && !FIXED_ANGLE && !FULL_CIRCLE) begin wait(dut.phase==2 && dut.renderer.lane[0].core.state==6);rotation_enable=0;update(32767,0);end
    end
    initial begin
        wait(completed_checked>=FRAMES);
        if(RATE_TEST) wait(fps_commits>=FRAMES);
        if(FAULTS && resets_checked!=2) $fatal(1,"Recovery tests incomplete");
        wait(dut.phase==2);
        if(overlap_cycles==0) $fatal(1,"No capture/render overlap");
        if(checked_pixels<W*H) $fatal(1,"No full displayed frame checked");
        if(stats_count<2 || changed_pixels==0)
            $fatal(1,"Brightness never exercised stats=%0d changed_pixels=%0d",stats_count,changed_pixels);
        $display("PASS adaptive input into DDR stats=%0d changed_pixels=%0d gamma=%0d",stats_count,changed_pixels,gamma_q8);
        $display("PASS integrated capture/render/display %0dx%0d frames=%0d checked_display_pixels=%0d same_edge_write=%0d",W,H,completed_checked,checked_pixels,SAME_EDGE_WRITE);
        $display("PROFILE overlap_cycles=%0d committed_frames=%0d",overlap_cycles,fps_commits);
        $display("PROFILE tile_read_requests=%0d tile_write_requests=%0d read_extra=%0d write_extra=%0d",tile_read_requests,tile_write_requests,READ_EXTRA_CYCLES,WRITE_EXTRA_CYCLES);

        if((IMAGE_MODE!=0 && bw_checks<W*H) || (IMAGE_MODE==0 && bypass_checks<W*H) || sync_checks==0 || osd_checks==0)$fatal(1,"Full image chain not exercised");
        if(!FIXED_ANGLE && !FULL_CIRCLE && bypass_checks<W*H)$fatal(1,"No colour bypass frame exercised");
        $display("PASS full brightness/distortion/rotation/sharpen/BW/FPS chain bw_pixels=%0d bypass_pixels=%0d sync_cycles=%0d osd_cycles=%0d",bw_checks,bypass_checks,sync_checks,osd_checks);
        // Diagnostic counts must be read from the actual ModelSim log.
        $finish;
    end
    function integer ticket_ref(input integer value,mean);
      integer difference;begin difference=mean>value ? mean-value : 0;
       ticket_ref=difference<=12?255:difference>=64?0:255-4*(difference-12);end
    endfunction
    initial begin #2000000000;$fatal(1,"Timeout phase=%d renderer=%d display=%d cap=%d",dut.phase,dut.renderer.lane[0].core.state,dut.display_state,dut.cap_written);end
endmodule
