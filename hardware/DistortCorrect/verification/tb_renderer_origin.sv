`timescale 1ns/1ps
// Compare the real renderer's pipelined origin against the previous expression.
// No forced internal signals; reset/start/coefficient inputs drive every case.
module tb_renderer_origin;
    reg clk=0,rst_n=0,start=0,check=0;
    reg signed [15:0] ci=0,si=0;
    always #4 clk=~clk;
    integer angle,n,seed=32'h13572468,checked=0;
    real rad;
    genvar lane;
    generate for(lane=0;lane<4;lane=lane+1)begin:g
        fused_frame_renderer #(.WIDTH(1920),.HEIGHT(1080),.INTERLEAVE(1),.LANE_INDEX(lane),.LANES(4)) dut(
            .clk(clk),.rst_n(rst_n),.start(start),.distortion_enable(1'b1),
            .cos_q15(ci),.sin_q15(si),.dst_base(28'd0),
            .busy(),.done(),.error(),.rd_req(),.rd_ready(1'b0),.rd_addr(),.rd_len(),
            .rd_valid(1'b0),.rd_data(256'd0),.rd_done(1'b0),
            .wr_req(),.wr_ready(1'b0),.wr_addr(),.wr_len(),.wr_data(),
            .wr_take(1'b0),.wr_done(1'b0),.frame_cycles(),
            .perspective_select(1'b0),.perspective_req_valid(),.perspective_req_ready(1'b0),
            .perspective_out_x(),.perspective_out_y(),.perspective_rsp_valid(1'b0),
            .perspective_rsp_ready(),.perspective_inside(1'b0),
            .perspective_x_q15(32'sd0),.perspective_y_q15(32'sd0));
        reg signed [16:0] ec,es;
        reg signed [31:0] ex,ey;
        reg [11:0] oy;
        always @(posedge check)begin
            ec=ci==32767 && si==0 ? 17'sd32768 : {ci[15],ci};
            es=ci==0 && si==32767 ? 17'sd32768 : {si[15],si};
            oy=lane << ((si>=-8192 && si<=8192)?3:4);
            ex=(960<<15)-960*ec+(540-$signed({1'b0,oy}))*es;
            ey=(540<<15)-960*es-(540-$signed({1'b0,oy}))*ec;
            if(dut.state!==5'd2 || dut.row_origin_x!==ex || dut.tile_xq!==ex ||
               dut.row_origin_y!==ey || dut.tile_yq!==ey)
                $fatal(1,"Origin mismatch lane=%0d c=%0d s=%0d state=%0d got=(%0d,%0d) expected=(%0d,%0d)",
                    lane,ci,si,dut.state,dut.row_origin_x,dut.row_origin_y,ex,ey);
        end
    end endgenerate
    task run_case;
        begin
            @(negedge clk);rst_n=0;start=0;check=0;
            repeat(2)@(negedge clk);
            rst_n=1;start=1;
            @(negedge clk);start=0;
            repeat(2)@(negedge clk);
            check=1;
            @(negedge clk);check=0;checked=checked+4;
        end
    endtask
    initial begin
        for(angle=0;angle<360;angle=angle+1)begin
            rad=angle*3.141592653589793/180.0;
            ci=$rtoi(32767*$cos(rad));si=$rtoi(32767*$sin(rad));run_case;
        end
        for(n=0;n<1024;n=n+1)begin
            ci=$random(seed);si=$random(seed);run_case;
        end
        ci=32767;si=0;run_case;
        ci=0;si=32767;run_case;
        ci=-32768;si=-32768;run_case;
        ci=32767;si=-8192;run_case;
        ci=32767;si=-8193;run_case;
        ci=32767;si=8192;run_case;
        ci=32767;si=8193;run_case;
        $display("PASS renderer origin equivalence: %0d lane cases, 360 angles, signed random and tile-boundary coefficients; setup=3 clocks",checked);
        $finish;
    end
    initial begin #1000000;$fatal(1,"Origin test timeout");end
endmodule
