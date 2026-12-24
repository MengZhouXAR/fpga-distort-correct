"""Image enhancement mode packets used by the BW FPGA build.

The packet is deliberately kept separate from the geometry packet: changing an
image mode must never overwrite the current rotation or perspective target.
"""
from dataclasses import dataclass


MODE_LABELS = {
    0: '关闭后级增强',
    1: '文档黑白（BW）',
    2: '车票去底色',
    3: 'PCB 色彩分离增强',
    4: '蓝牌二值定位',
}


@dataclass(frozen=True)
class ImageModeCommand:
    mode: int
    label: str
    packet: bytes


def encode_image_mode(mode):
    """Encode the 8-byte A5 5A 04 mode packet used by the BW RTL."""
    if isinstance(mode, bool):
        raise ValueError('图像挡位必须为 0~4')
    try:
        mode = int(mode)
    except (TypeError, ValueError, OverflowError):
        raise ValueError('图像挡位必须为 0~4') from None
    if mode not in MODE_LABELS:
        raise ValueError('图像挡位必须为 0~4')
    body = bytes((0xA5, 0x5A, 0x04, mode, 0x00, 0x00, 0x00))
    packet = body + bytes(((-sum(body)) & 0xFF,))
    return ImageModeCommand(mode, MODE_LABELS[mode], packet)
