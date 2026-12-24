"""Explicit geometry commands, independent of the gimbal PWM mapping."""
from dataclasses import dataclass
import math
import struct

MODE_LIMITS = {'rotation': 135, 'perspective': 30}
MODE_OPCODES = {'rotation': 3, 'perspective': 2}
MODE_LABELS = {'rotation': '旋转', 'perspective': '透视'}


@dataclass(frozen=True)
class GeometryCommand:
    mode: str
    angle_deg: float
    map_deg: float
    cos_q15: int
    sin_q15: int
    packet: bytes


def encode_geometry_angle(angle, mode='rotation', polarity=1):
    if mode not in MODE_LIMITS:
        raise ValueError('请选择旋转或透视模式')
    if type(polarity) is not int or polarity not in (-1, 1):
        raise ValueError('方向必须为正向或反向')
    if isinstance(angle, bool):
        raise ValueError('角度须为有效数字')
    try:
        angle = float(angle)
    except (ValueError, TypeError, OverflowError):
        raise ValueError('角度须为有效数字') from None
    limit = MODE_LIMITS[mode]
    if not math.isfinite(angle) or abs(angle) > limit:
        raise ValueError(f'{MODE_LABELS[mode]}角度须在 ±{limit}° 内')
    mapped = angle * polarity
    radians = math.radians(mapped)
    c = max(-32768, min(32767, round(math.cos(radians) * 32768)))
    s = max(-32768, min(32767, round(math.sin(radians) * 32768)))
    body = bytes((0xA5, 0x5A, MODE_OPCODES[mode])) + struct.pack('<hh', c, s)
    packet = body + bytes(((-sum(body)) & 255,))
    return GeometryCommand(mode, angle, mapped, c, s, packet)


def geometry_status(target):
    return (f'{MODE_LABELS[target.mode]}：指令 {target.angle_deg:+g}°，'
            f'发送 {target.map_deg:+g}°；已发送，无 FPGA 回执')
