"""S0 保留原线性映射；S1 使用实测分段补偿，均不代表角度反馈。"""
import math
from gimbal_calibration import s1_angle_to_pwm

# 控制值增大为正；S1 当前相机安装用于绕光轴旋转。
AXIS_DIRECTIONS = (1, 1)


def move_in_sequence(port, axes, commands, duration_ms, cancel, progress, on_sent=None):
    """按命令时间逐轴等待；没有硬件到位反馈。关闭窗口取消后续轴。"""
    for axis, text in zip(axes, commands):
        if cancel.is_set():
            return False
        send_commands(port, [text])
        if on_sent is not None:
            on_sent(axis, text)
        progress(f'{("倾斜", "旋转")[axis]}目标已发送，等待运动完成')
        if cancel.wait(duration_ms / 1000 + .2):
            return False
    return True


def command(axis, angle, direction=1, duration=1000, limit=135):
    """angle 是相对固定中位的目标角度，绝不与上次指令或当前位置累加。"""
    if axis not in (0, 1):
        raise ValueError('仅支持倾斜和旋转')
    if direction not in (-1, 1):
        raise ValueError('请先选择该轴的方向')
    angle, limit = float(angle), float(limit)
    if not math.isfinite(limit) or not 0 < limit <= 135:
        raise ValueError('活动范围须在 0~135° 之间')
    if not math.isfinite(angle) or abs(angle) > limit:
        raise ValueError(f'角度须在 ±{limit:g}° 内')
    if isinstance(duration, bool) or int(duration) != duration or not 100 <= duration <= 9999:
        raise ValueError('运动时间须为 100~9999 毫秒整数')
    effective_angle = direction * angle
    pulse = (s1_angle_to_pwm(effective_angle) if axis == 1 else
             round(1500 + effective_angle * 1000 / 135))
    return f'#{axis:03d}P{pulse:04d}T{duration:04d}!'


def send_commands(port, commands):
    """逐条写入；写失败不重试，避免重复运动。不声称设备已执行。"""
    for text in commands:
        data = text.encode('ascii')
        if port.write(data) != len(data):
            raise IOError('串口未完整写入；设备可能已执行部分指令，请检查位置')
