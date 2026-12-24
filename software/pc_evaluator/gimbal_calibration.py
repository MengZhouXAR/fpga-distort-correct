"""S1 roll calibration, 2026-10-20; relative image rotation, not encoder feedback.

Measured while approaching each target from PWM 1500. Outside the measured
range, use the nearest end segment as an explicitly unvalidated estimate.
See 云台角度对照表_20261020.md for setup, accuracy and source photographs.
"""
import math

CALIBRATION_ID = 'S1-roll-20261020'
# (relative angle in degrees, PWM in microseconds), after zero-bias removal.
S1_ANGLE_PWM = (
    (-90.3, 885), (-60.4, 1087), (-44.5, 1190), (-29.6, 1291),
    (0.0, 1500), (29.1, 1704), (45.1, 1807), (60.4, 1909),
    (89.8, 2112),
)


def s1_angle_to_pwm(angle):
    """Invert the measured table; round only the final PWM, never the angle."""
    angle = float(angle)
    if not math.isfinite(angle) or not -135 <= angle <= 135:
        raise ValueError('S1 角度须在 ±135° 内')
    points = S1_ANGLE_PWM
    segment = (points[0], points[1])
    if angle >= points[-1][0]:
        segment = (points[-2], points[-1])
    else:
        for left, right in zip(points, points[1:]):
            if angle <= right[0]:
                segment = (left, right)
                break
    (a0, p0), (a1, p1) = segment
    pulse = round(p0 + (angle - a0) * (p1 - p0) / (a1 - a0))
    if not 500 <= pulse <= 2500:
        raise ValueError('S1 换算后的 PWM 超出 500~2500 μs')
    return pulse
