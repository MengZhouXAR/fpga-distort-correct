"""Dual-serial targets and optional open-loop following; no position feedback."""
from dataclasses import dataclass, replace
from contextlib import contextmanager
import math
import time

from arm_control import command, send_commands
from fpga_geometry import encode_geometry_angle
from gimbal_calibration import S1_ANGLE_PWM, s1_angle_to_pwm

MODE_AXES = {'rotation': 1, 'perspective': 0}
# Geometry packets are small (8 bytes at 115200 8N1). 200 Hz keeps the FPGA
# angle staircase below a quarter degree during a 90 degree / 2 second move,
# while the absolute deadline schedule still drops stale ticks under load.
FOLLOW_HZ = 200
GIMBAL_STREAM_HZ = 20
GIMBAL_LOOKAHEAD_MS = 100
GIMBAL_STREAM_COMMAND_MS = 100


def motion_duration(start, target, speed):
    """Time from the actual angular travel; do not silently speed up long moves."""
    try:
        start, target, speed = float(start), float(target), float(speed)
    except (TypeError, ValueError, OverflowError):
        raise ValueError('角度和速度须为有效数字') from None
    if not all(math.isfinite(v) for v in (start, target, speed)) or not .5 <= speed <= 180:
        raise ValueError('速度须为 0.5~180 度/秒')
    travel = abs(target - start)
    duration = max(100, round(travel / speed * 1000))
    if duration > 9999:
        raise ValueError(f'本次移动 {travel:g}° 超过单条指令9999ms；速度至少设为 {math.ceil(travel / 9.999 * 10) / 10:g}°/秒')
    return duration


@contextmanager
def precise_waits():
    """Scoped Windows timer resolution; no busy spin or permanent global change."""
    timer = None
    try:
        import ctypes
        if hasattr(ctypes, 'WinDLL'):
            winmm = ctypes.WinDLL('winmm')
            if winmm.timeBeginPeriod(1) == 0:
                timer = winmm
    except (OSError, AttributeError):
        pass
    try:
        yield
    finally:
        if timer is not None:
            timer.timeEndPeriod(1)


@dataclass
class FollowStats:
    packets: int = 0
    skipped_slots: int = 0
    elapsed_s: float = 0.0
    max_gap_ms: float = 0.0
    arm_commands: int = 0
    arm_max_gap_ms: float = 0.0

    def summary(self):
        if self.elapsed_s <= 0:
            return '无跟随更新'
        summary = (f'FPGA约 {(self.packets - 1) / self.elapsed_s:.0f} 包/秒，'
                   f'最大间隔 {self.max_gap_ms:.1f}ms')
        if self.arm_commands > 1:
            summary += (f'；云台约 {(self.arm_commands - 1) / self.elapsed_s:.0f} 条/秒，'
                        f'最大间隔 {self.arm_max_gap_ms:.1f}ms')
        return summary


@dataclass(frozen=True)
class MotionPlan:
    mode: str
    angle: float
    duration_ms: int
    polarity: int
    start: object
    smooth: bool
    arm_text: str
    fpga_target: object
    sync_offset_ms: int = 0
    arm_stream: bool = False
    arm_commands: tuple = ()


def make_plan(mode, target, duration_ms, polarity=1, start=None, smooth=False,
              sync_offset_ms=0, arm_stream=False):
    # Build/validate both complete commands before either device receives bytes.
    fpga = encode_geometry_angle(target, mode, polarity)
    if isinstance(duration_ms, bool) or not 100 <= int(duration_ms) <= 9999 or int(duration_ms) != duration_ms:
        raise ValueError('运动时间须为 100~9999 毫秒整数')
    target = float(target)
    if (isinstance(sync_offset_ms, bool) or int(sync_offset_ms) != sync_offset_ms
            or not -500 <= sync_offset_ms <= 500):
        raise ValueError('跟随时间偏移须为 -500~500 毫秒整数')
    duration_ms = int(duration_ms)
    if smooth:
        if start is None:
            raise ValueError('跟随需要已知起点：请先关闭跟随、联动回零一次')
        encode_geometry_angle(start, mode, polarity)
        start = float(start)
    return MotionPlan(mode, target, duration_ms, polarity, start, bool(smooth),
                      command(MODE_AXES[mode], target, duration=duration_ms), fpga,
                      int(sync_offset_ms), bool(arm_stream))


def make_home_plan(mode, duration_ms, polarity=1):
    plan = make_plan(mode, 0, duration_ms, polarity)
    commands = (command(0, 0, duration=duration_ms),
                command(1, 0, duration=duration_ms))
    return replace(plan, arm_text=''.join(commands), arm_commands=commands)


def _send_arm_target(port, plan, cancel):
    if not plan.arm_commands:
        send_commands(port, (plan.arm_text,))
        return True
    # Use the same known path as the independent page: complete one axis move
    # before issuing the next, so the controller cannot replace a pending move.
    for index, frame in enumerate(plan.arm_commands):
        if cancel.is_set():
            return False
        send_commands(port, (frame,))
        port.flush()
        if index + 1 < len(plan.arm_commands):
            if cancel.wait(plan.duration_ms / 1000 + .2):
                return False
    return True


def estimated_angle(plan, fraction):
    """Estimate linear PWM motion, not linear degrees, for the calibrated S1.

    No knowledge of the servo's acceleration, backlash, or actual position.
    The final requested angle remains explicit and independent of PWM rounding.
    """
    fraction = max(0.0, min(1.0, fraction))
    if fraction == 0:
        return plan.start
    if fraction == 1:
        return plan.angle
    if plan.mode == 'perspective':
        return plan.start + (plan.angle - plan.start) * fraction
    p0, p1 = s1_angle_to_pwm(plan.start), s1_angle_to_pwm(plan.angle)
    pulse = p0 + (p1 - p0) * fraction
    left, right = S1_ANGLE_PWM[0], S1_ANGLE_PWM[1]
    if pulse >= S1_ANGLE_PWM[-1][1]:
        left, right = S1_ANGLE_PWM[-2:]
    else:
        for left, right in zip(S1_ANGLE_PWM, S1_ANGLE_PWM[1:]):
            if pulse <= right[1]:
                break
    a0, p0 = left
    a1, p1 = right
    return max(-135.0, min(135.0, a0 + (pulse - p0) * (a1 - a0) / (p1 - p0)))


def execute_plan(port, link, plan, cancel, progress=lambda text: None, now=time.perf_counter, stats=None):
    with precise_waits():
        return _execute_plan(port, link, plan, cancel, progress, now, stats or FollowStats())


def _execute_plan(port, link, plan, cancel, progress, now, stats):
    """Run the selected servo command strategy and optional FPGA following.

    Elapsed wall-clock time drives the estimate, so a delayed write never queues
    outdated intermediate packets. A write failure/cancel never resends a servo
    move. Cancellation stops future updates, not the already-sent servo motion.
    """
    if cancel.is_set():
        return False
    initial = (encode_geometry_angle(plan.start, plan.mode, plan.polarity)
               if plan.smooth else plan.fpga_target)
    link.send(initial)
    if cancel.is_set():
        return False
    if plan.arm_stream and plan.smooth:
        first_angle = estimated_angle(plan, GIMBAL_LOOKAHEAD_MS / plan.duration_ms)
        send_commands(port, (command(MODE_AXES[plan.mode], first_angle,
                                     duration=GIMBAL_STREAM_COMMAND_MS),))
        stats.arm_commands = 1
    else:
        if not _send_arm_target(port, plan, cancel):
            return False
    started = now()
    duration = plan.duration_ms / 1000
    if plan.smooth:
        last_packet = initial.packet
        next_progress = 0
        period = 1 / FOLLOW_HZ
        next_tick = started + period
        arm_period = 1 / GIMBAL_STREAM_HZ
        next_arm_tick = started + arm_period
        last_sent = started
        last_arm_sent = started
        stats.packets = 1
        # Positive = advance FPGA estimate, negative = delay it. A negative
        # offset continues following after the servo's nominal end time.
        offset = plan.sync_offset_ms / 1000
        follow_end = duration + max(0, -offset)
        while True:
            elapsed = now() - started
            if elapsed >= follow_end:
                break
            if cancel.is_set():
                return False
            if plan.arm_stream and elapsed < duration and now() >= next_arm_tick:
                arm_angle = estimated_angle(
                    plan, (elapsed + GIMBAL_LOOKAHEAD_MS / 1000) / duration)
                send_commands(port, (command(MODE_AXES[plan.mode], arm_angle,
                                             duration=GIMBAL_STREAM_COMMAND_MS),))
                arm_sent = now()
                stats.arm_max_gap_ms = max(stats.arm_max_gap_ms,
                                           (arm_sent - last_arm_sent) * 1000)
                stats.arm_commands += 1
                last_arm_sent = arm_sent
                arm_slots = math.floor((arm_sent - started) / arm_period) + 1
                next_arm_tick = started + arm_slots * arm_period
            # Never send immediately after a late write and never replay missed
            # ticks. Absolute deadlines avoid accumulating USB/write time drift.
            if now() < next_tick:
                if cancel.wait(min(next_tick - now(), max(0, follow_end - elapsed))):
                    return False
                continue
            angle = estimated_angle(plan, (elapsed + offset) / duration)
            target = encode_geometry_angle(angle, plan.mode, plan.polarity)
            if target.packet != last_packet:
                link.send(target, streaming=True)
                sent = now()
                stats.max_gap_ms = max(stats.max_gap_ms, (sent - last_sent) * 1000)
                stats.packets += 1
                last_sent = sent
                last_packet = target.packet
            if elapsed >= next_progress:
                progress(f'跟随 {angle:+.1f}° → {plan.angle:+g}°（估计值）')
                next_progress = elapsed + .2
            previous_tick = next_tick
            next_tick = max(next_tick + period, started + (math.floor((now() - started) / period) + 1) * period)
            stats.skipped_slots += max(0, round((next_tick - previous_tick) / period) - 1)
        if cancel.is_set():
            return False
        if plan.arm_stream:
            send_commands(port, (command(MODE_AXES[plan.mode], plan.angle,
                                         duration=GIMBAL_STREAM_COMMAND_MS),))
            arm_sent = now()
            stats.arm_max_gap_ms = max(stats.arm_max_gap_ms,
                                       (arm_sent - last_arm_sent) * 1000)
            stats.arm_commands += 1
        link.send(plan.fpga_target, streaming=True)
        stats.packets += 1
        stats.max_gap_ms = max(stats.max_gap_ms, (now() - last_sent) * 1000)
        stats.elapsed_s = now() - started
        if plan.arm_stream and cancel.wait(GIMBAL_STREAM_COMMAND_MS / 1000):
            return False
    else:
        progress(f'两端目标 {plan.angle:+g}° 已发送，等待运动时间结束')
        if cancel.wait(duration):
            return False
    return not cancel.wait(.2)

