`timescale 1ns / 1ps
`default_nettype none

// Continuous frame-adaptive RGB gamma.
// Measure frame mean, low-pass filter it, slew a Q8 gamma position, then
// interpolate between adjacent LUT curves. One pixel is accepted per clock.
module adaptive_gamma #(
    parameter VS_ACTIVE = 1'b0,
    parameter [23:0] EXPECTED_PIXELS = 24'd2073600,
    parameter integer FILTER_SHIFT = 3,
    parameter [10:0] GAMMA_STEP_Q8 = 11'd8
)(
    input wire clk, input wire rst_n, input wire enable,
    input wire vs_in, input wire hs_in, input wire de_in,
    input wire [7:0] r_in, g_in, b_in,
    output reg vs_out, hs_out, de_out,
    output reg [7:0] r_out, g_out, b_out,
    output reg [2:0] mode_active,
    output reg [10:0] gamma_q8_active,
    output reg [7:0] mean_luma,
    output reg stats_valid,
    output reg frame_rejected
);
    localparam [10:0] GAMMA_NEUTRAL_Q8 = 11'd512;
    localparam [10:0] GAMMA_MAX_Q8 = 11'd1024;

    reg vs_d, seen_sync, enable_active;
    reg [31:0] luma_sum;
    reg [23:0] pixel_count;
    reg [23:0] highlight_count;
    reg overflow;
    wire frame_start = (vs_in == VS_ACTIVE) && (vs_d != VS_ACTIVE);
    // DE is authoritative; VS polarity must not be allowed to suppress pixels.
    wire valid_pixel = de_in;

    wire [9:0] luma_weighted = {2'b0,r_in} + {1'b0,g_in,1'b0}
                              + {2'b0,b_in} + 10'd2;
    wire [7:0] luma = luma_weighted[9:2];
    wire highlight_pixel = (luma >= 8'd192) || (r_in >= 8'd248) ||
                           (g_in >= 8'd248) || (b_in >= 8'd248);

    // Eight-cycle unsigned divider, used only during vertical blanking.
    reg [31:0] remainder, divisor;
    reg [7:0] quotient;
    reg [31:0] highlight_remainder;
    reg [7:0] highlight_quotient;
    wire highlight_subtract = highlight_remainder >= divisor;
    wire [7:0] highlight_next = {highlight_quotient[6:0],highlight_subtract};
    reg [15:0] filtered_highlight_q8;
    wire signed [16:0] highlight_error =
        $signed({1'b0,highlight_next,8'b0}) - $signed({1'b0,filtered_highlight_q8});
    wire signed [16:0] highlight_filtered_next =
        $signed({1'b0,filtered_highlight_q8}) + (highlight_error >>> FILTER_SHIFT);
    reg [3:0] divide_left;
    wire subtract_ok = remainder >= divisor;
    wire [7:0] quotient_next = {quotient[6:0], subtract_ok};

    // Q8.8 exponential moving average, default 1/8 per accepted frame.
    reg [15:0] filtered_luma_q8;
    wire signed [16:0] filter_error =
        $signed({1'b0,quotient_next,8'b0}) - $signed({1'b0,filtered_luma_q8});
    wire signed [16:0] filtered_luma_next_signed =
        $signed({1'b0,filtered_luma_q8}) + (filter_error >>> FILTER_SHIFT);
    wire [15:0] filtered_luma_next = filtered_luma_next_signed[15:0];
    wire [8:0] filtered_luma_round9 = {1'b0,filtered_luma_q8[15:8]}
                                      + filtered_luma_q8[7];
    wire [7:0] filtered_luma_rounded = filtered_luma_round9[8]
                                       ? 8'hff : filtered_luma_round9[7:0];

    // Mean 32/80/128/176/224 maps continuously to LUT positions 0/1/2/3/4.
    function [10:0] luma_to_gamma_q8;
        input [7:0] y;
        reg [12:0] scaled;
        begin
            if (y <= 8'd32)
                luma_to_gamma_q8 = 11'd0;
            else if (y >= 8'd224)
                luma_to_gamma_q8 = GAMMA_MAX_Q8;
            else begin
                // (y-32)*256/48 = (y-32)*16/3, rounded.
                scaled = ({5'd0,(y-8'd32)} << 4) + 13'd1;
                luma_to_gamma_q8 = scaled / 3;
            end
        end
    endfunction

    // Highlight occupancy can demand real darkening, even when a dark
    // background holds down the mean. Q8 occupancy anchors are 16/255
    // (6.3%, neutral) and 48/255 (18.8%, strongest contrast curve).
    // Shift/add only; this path is registered before the control comparison.
    wire [10:0] highlight_floor = (filtered_highlight_q8 >= 16'd12288)
        ? GAMMA_MAX_Q8 : ((filtered_highlight_q8 > 16'd4096)
        ? 11'd256 + {1'b0,filtered_highlight_q8[13:4]}
        : filtered_highlight_q8[13:3]);
    // Frame-control pipeline: rounding -> mapping -> highlight guard ->
    // slew comparisons -> commit. Keep these off the one-cycle feedback path.
    // Only control latency changes; the RGB/sync pipeline stays four clocks.
    reg adapt_pending;
    reg [3:0] adapt_valid;
    reg [7:0] rounded_luma_q;
    reg [10:0] highlight_floor_q1, highlight_floor_q2;
    reg [10:0] mean_target_q, target_gamma_q;
    reg [10:0] slew_target_q;
    reg slew_up_q, slew_down_q;
    wire [10:0] slewed_gamma_next = slew_up_q
        ? gamma_q8_active + GAMMA_STEP_Q8
        : (slew_down_q ? gamma_q8_active - GAMMA_STEP_Q8 : slew_target_q);
    wire [2:0] lut_mode_lo = (gamma_q8_active >= GAMMA_MAX_Q8)
                             ? 3'd4 : {1'b0,gamma_q8_active[9:8]};
    wire [2:0] lut_mode_hi = (gamma_q8_active >= GAMMA_MAX_Q8)
                             ? 3'd4 : lut_mode_lo + 3'd1;
    wire [7:0] lut_fraction = (gamma_q8_active >= GAMMA_MAX_Q8)
                              ? 8'd0 : gamma_q8_active[7:0];

    wire [7:0] lut_r_lo, lut_g_lo, lut_b_lo;
    wire [7:0] lut_r_hi, lut_g_hi, lut_b_hi;
    adaptive_gamma_lut lut_r0(.mode(lut_mode_lo), .value(r_in), .mapped(lut_r_lo));
    adaptive_gamma_lut lut_g0(.mode(lut_mode_lo), .value(g_in), .mapped(lut_g_lo));
    adaptive_gamma_lut lut_b0(.mode(lut_mode_lo), .value(b_in), .mapped(lut_b_lo));
    adaptive_gamma_lut lut_r1(.mode(lut_mode_hi), .value(r_in), .mapped(lut_r_hi));
    adaptive_gamma_lut lut_g1(.mode(lut_mode_hi), .value(g_in), .mapped(lut_g_hi));
    adaptive_gamma_lut lut_b1(.mode(lut_mode_hi), .value(b_in), .mapped(lut_b_hi));

    // Four clocks: LUT -> signed difference -> product -> rounded addition.
    // Three 9x9 products; no image/line buffer is added. Sync and raw bypass
    // traverse the same four registers. Actual timing is checked by PDS.
    reg vs_s1, hs_s1, de_s1, enable_s1;
    reg [7:0] raw_r_s1, raw_g_s1, raw_b_s1;
    reg [7:0] lut_r_lo_s1, lut_g_lo_s1, lut_b_lo_s1;
    reg [7:0] lut_r_hi_s1, lut_g_hi_s1, lut_b_hi_s1;
    reg [7:0] lut_fraction_s1;
    reg [2:0] sync_s2,sync_s3;
    reg enable_s2,enable_s3;
    reg [23:0] raw_s2,raw_s3;
    reg [7:0] base_r_s2,base_g_s2,base_b_s2,base_r_s3,base_g_s3,base_b_s3;
    reg signed [8:0] delta_r_s2,delta_g_s2,delta_b_s2;
    reg [7:0] fraction_s2;
    reg signed [17:0] product_r_s3,product_g_s3,product_b_s3;
    wire signed [17:0] mixed_r=$signed({2'b0,base_r_s3,8'b0})+product_r_s3+18'sd128;
    wire signed [17:0] mixed_g=$signed({2'b0,base_g_s3,8'b0})+product_g_s3+18'sd128;
    wire signed [17:0] mixed_b=$signed({2'b0,base_b_s3,8'b0})+product_b_s3+18'sd128;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            vs_s1 <= !VS_ACTIVE; hs_s1 <= 1'b0; de_s1 <= 1'b0;
            enable_s1 <= 1'b0;
            raw_r_s1 <= 8'd0; raw_g_s1 <= 8'd0; raw_b_s1 <= 8'd0;
            lut_r_lo_s1 <= 8'd0; lut_g_lo_s1 <= 8'd0; lut_b_lo_s1 <= 8'd0;
            lut_r_hi_s1 <= 8'd0; lut_g_hi_s1 <= 8'd0; lut_b_hi_s1 <= 8'd0;
            lut_fraction_s1 <= 8'd0;
        end else begin
            vs_s1 <= vs_in; hs_s1 <= hs_in; de_s1 <= valid_pixel;
            enable_s1 <= enable_active;
            raw_r_s1 <= r_in; raw_g_s1 <= g_in; raw_b_s1 <= b_in;
            lut_r_lo_s1 <= lut_r_lo; lut_g_lo_s1 <= lut_g_lo; lut_b_lo_s1 <= lut_b_lo;
            lut_r_hi_s1 <= lut_r_hi; lut_g_hi_s1 <= lut_g_hi; lut_b_hi_s1 <= lut_b_hi;
            lut_fraction_s1 <= lut_fraction;
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if(!rst_n) begin
            sync_s2<={!VS_ACTIVE,2'b00};sync_s3<={!VS_ACTIVE,2'b00};
            enable_s2<=0;enable_s3<=0;raw_s2<=0;raw_s3<=0;
            base_r_s2<=0;base_g_s2<=0;base_b_s2<=0;
            base_r_s3<=0;base_g_s3<=0;base_b_s3<=0;
            delta_r_s2<=0;delta_g_s2<=0;delta_b_s2<=0;fraction_s2<=0;
            product_r_s3<=0;product_g_s3<=0;product_b_s3<=0;
        end else begin
            sync_s2<={vs_s1,hs_s1,de_s1};sync_s3<=sync_s2;
            enable_s2<=enable_s1;enable_s3<=enable_s2;
            raw_s2<={raw_r_s1,raw_g_s1,raw_b_s1};raw_s3<=raw_s2;
            base_r_s2<=lut_r_lo_s1;base_g_s2<=lut_g_lo_s1;base_b_s2<=lut_b_lo_s1;
            base_r_s3<=base_r_s2;base_g_s3<=base_g_s2;base_b_s3<=base_b_s2;
            delta_r_s2<=$signed({1'b0,lut_r_hi_s1})-$signed({1'b0,lut_r_lo_s1});
            delta_g_s2<=$signed({1'b0,lut_g_hi_s1})-$signed({1'b0,lut_g_lo_s1});
            delta_b_s2<=$signed({1'b0,lut_b_hi_s1})-$signed({1'b0,lut_b_lo_s1});
            fraction_s2<=lut_fraction_s1;
            product_r_s3<=delta_r_s2*$signed({1'b0,fraction_s2});
            product_g_s3<=delta_g_s2*$signed({1'b0,fraction_s2});
            product_b_s3<=delta_b_s2*$signed({1'b0,fraction_s2});
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            vs_out <= !VS_ACTIVE; hs_out <= 1'b0; de_out <= 1'b0;
            r_out <= 8'd0; g_out <= 8'd0; b_out <= 8'd0;
        end else begin
            {vs_out,hs_out,de_out}<=sync_s3;
            r_out<=sync_s3[0]?(enable_s3?mixed_r[15:8]:raw_s3[23:16]):8'd0;
            g_out<=sync_s3[0]?(enable_s3?mixed_g[15:8]:raw_s3[15:8]):8'd0;
            b_out<=sync_s3[0]?(enable_s3?mixed_b[15:8]:raw_s3[7:0]):8'd0;
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            vs_d <= !VS_ACTIVE; seen_sync <= 1'b0;
            enable_active <= 1'b0; mode_active <= 3'd2;
            gamma_q8_active <= GAMMA_NEUTRAL_Q8;
            filtered_luma_q8 <= 16'd32768;
            luma_sum <= 32'd0; pixel_count <= 24'd0; overflow <= 1'b0;
            highlight_count <= 24'd0; highlight_remainder <= 32'd0;
            highlight_quotient <= 8'd0; filtered_highlight_q8 <= 16'd0;
            remainder <= 32'd0; divisor <= 32'd0; quotient <= 8'd0;
            divide_left <= 4'd0; adapt_pending <= 1'b0;
            adapt_valid <= 4'd0; rounded_luma_q <= 8'd128;
            highlight_floor_q1 <= 0; highlight_floor_q2 <= 0;
            mean_target_q <= GAMMA_NEUTRAL_Q8; target_gamma_q <= GAMMA_NEUTRAL_Q8;
            slew_target_q <= GAMMA_NEUTRAL_Q8; slew_up_q <= 0; slew_down_q <= 0;
            mean_luma <= 8'd128; stats_valid <= 1'b0; frame_rejected <= 1'b0;
        end else begin
            vs_d <= vs_in;
            stats_valid <= 1'b0;
            frame_rejected <= 1'b0;
            adapt_pending <= 1'b0;
            // Cancel an unfinished control update if active pixels arrive or
            // another VS starts. Never finish it in a later horizontal blank.
            if (frame_start || valid_pixel) adapt_valid <= 4'd0;
            else adapt_valid <= {adapt_valid[2:0],adapt_pending};
            if (frame_start) begin
                seen_sync <= 1'b1;
                enable_active <= enable;
                luma_sum <= 32'd0;
                pixel_count <= 24'd0;
                highlight_count <= 24'd0;
                overflow <= 1'b0;
                divide_left <= 4'd0;
                if (seen_sync && !overflow && (pixel_count != 0) &&
                    ((EXPECTED_PIXELS == 0) || (pixel_count == EXPECTED_PIXELS))) begin
                    remainder <= luma_sum;
                    // 255*count fits 32 bits, even for maximum 24-bit count.
                    highlight_remainder <= {highlight_count,8'b0} - {8'b0,highlight_count};
                    highlight_quotient <= 8'd0;
                    divisor <= {1'b0,pixel_count,7'b0};
                    quotient <= 8'd0;
                    divide_left <= 4'd8;
                end else if (seen_sync) begin
                    frame_rejected <= 1'b1;
                end
            end else begin
                if (valid_pixel && seen_sync) begin
                    if (pixel_count == 24'hffffff)
                        overflow <= 1'b1;
                    else begin
                        pixel_count <= pixel_count + 24'd1;
                        if (highlight_pixel) highlight_count <= highlight_count + 24'd1;
                        luma_sum <= luma_sum + {24'd0,luma};
                    end
                end
                if (divide_left != 0) begin
                    if (subtract_ok) remainder <= remainder - divisor;
                    if (highlight_subtract) highlight_remainder <= highlight_remainder - divisor;
                    highlight_quotient <= highlight_next;
                    divisor <= {1'b0,divisor[31:1]};
                    quotient <= quotient_next;
                    divide_left <= divide_left - 4'd1;
                    if (divide_left == 1) begin
                        mean_luma <= quotient_next;
                        filtered_luma_q8 <= filtered_luma_next;
                        filtered_highlight_q8 <= highlight_filtered_next[15:0];
                        adapt_pending <= 1'b1;
                        stats_valid <= 1'b1;
                    end
                end
                // Real 1080p vertical blanking has ample room for all stages.
                // Abort on DE rather than changing gamma inside active video.
                if (!valid_pixel) begin
                    if (adapt_pending) begin
                        rounded_luma_q <= filtered_luma_rounded;
                        highlight_floor_q1 <= highlight_floor;
                    end
                    if (adapt_valid[0]) begin
                        mean_target_q <= luma_to_gamma_q8(rounded_luma_q);
                        highlight_floor_q2 <= highlight_floor_q1;
                    end
                    if (adapt_valid[1])
                        target_gamma_q <= (mean_target_q > highlight_floor_q2)
                            ? mean_target_q : highlight_floor_q2;
                    if (adapt_valid[2]) begin
                        slew_target_q <= target_gamma_q;
                        slew_up_q <= target_gamma_q > gamma_q8_active + GAMMA_STEP_Q8;
                        slew_down_q <= gamma_q8_active > target_gamma_q + GAMMA_STEP_Q8;
                    end
                    if (adapt_valid[3]) begin
                        gamma_q8_active <= slewed_gamma_next;
                        if (slewed_gamma_next >= GAMMA_MAX_Q8)
                            mode_active <= 3'd4;
                        else
                            mode_active <= slewed_gamma_next[10:8] + {2'b0,slewed_gamma_next[7]};
                    end
                end
            end
        end
    end
endmodule
`default_nettype wire
