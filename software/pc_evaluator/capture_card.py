"""Windows 视频采集卡配置；设备必须通过系统视频驱动提供图像。"""
from dataclasses import dataclass
import math
import cv2

BACKENDS = {'DirectShow': cv2.CAP_DSHOW, 'MSMF': cv2.CAP_MSMF, '自动': cv2.CAP_ANY}


@dataclass(frozen=True)
class CaptureSettings:
    backend: str = 'DirectShow'
    width: int = 1920
    height: int = 1080
    fps: int = 60
    pixel_format: str = 'MJPG'

    def __post_init__(self):
        if self.backend not in BACKENDS or self.pixel_format != 'MJPG':
            raise ValueError('不支持的驱动或像素格式')
        if not (0 < self.width <= 7680 and 0 < self.height <= 4320 and 0 < self.fps <= 240):
            raise ValueError('采集参数超出范围')


def orient_frame(frame):
    # MJPG 解码后已经是正常行序，额外垂直翻转会使画面上下颠倒。
    return frame


def open_card(device, settings):
    if not isinstance(device, int) or device < 0:
        raise ValueError('设备编号需为非负整数')
    cap = cv2.VideoCapture(device, BACKENDS[settings.backend])
    try:
        if not cap.isOpened():
            raise ValueError('无法打开采集卡：检查设备编号，关闭 OBS/相机等占用软件，或切换驱动')
        # DirectShow 修改帧率会重建流且丢掉 FOURCC；修改尺寸也可能重新协商。
        # 先设帧率和尺寸，最后固定为 MJPG，避免格式被后续设置覆盖。
        cap.set(cv2.CAP_PROP_FPS, settings.fps)
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, settings.width)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, settings.height)
        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*settings.pixel_format))
        cap.set(cv2.CAP_PROP_CONVERT_RGB, 1)
        return cap
    except Exception:
        cap.release()
        raise


def capture_mode(cap, frame, settings):
    """从首帧和驱动读取协商结果；set() 成功不代表驱动接受了请求模式。"""
    def reported(prop):
        try:
            value = float(cap.get(prop))
            return value if math.isfinite(value) and value > 0 else None
        except (TypeError, ValueError, cv2.error):
            return None

    code = reported(cv2.CAP_PROP_FOURCC)
    fourcc = ''.join(chr((int(code) >> (8*i)) & 255) for i in range(4)) if code else ''
    if len(fourcc) != 4 or not all(32 <= ord(c) < 127 for c in fourcc):
        fourcc = None
    try:
        backend = cap.getBackendName()
    except (AttributeError, cv2.error):
        backend = None
    if not isinstance(backend, str) or not backend:
        backend = settings.backend
    height, width = frame.shape[:2]
    fps = reported(cv2.CAP_PROP_FPS)
    warnings = []
    if (width, height) != (settings.width, settings.height):
        warnings.append('实际分辨率与请求不一致')
    if fourcc is None:
        warnings.append('驱动未报告格式，无法确认所选格式是否生效')
    elif fourcc != settings.pixel_format:
        warnings.append(f'所选 {settings.pixel_format} 未生效，驱动返回 {fourcc}')
    if fps is not None and abs(fps - settings.fps) > max(1., settings.fps * .02):
        warnings.append('驱动报告帧率与请求不一致')
    return dict(capture_backend_actual=backend,
                requested_width=settings.width, requested_height=settings.height,
                requested_fps=settings.fps, requested_format=settings.pixel_format,
                actual_width=width, actual_height=height,
                driver_format=fourcc, driver_reported_fps=fps,
                capture_mode_warning='；'.join(warnings))


def describe_capture_mode(device, mode):
    fps = mode['driver_reported_fps']
    fps_text = f'{fps:g} fps（非实测）' if fps is not None else '未知'
    text = (f"采集卡 {device} · {mode['capture_backend_actual']} · "
            f"请求 {mode['requested_width']}×{mode['requested_height']}@{mode['requested_fps']} / {mode['requested_format']}\n"
            f"实际图像 {mode['actual_width']}×{mode['actual_height']} · "
            f"驱动格式 {mode['driver_format'] or '未知'} · 驱动报告 {fps_text}")
    if mode['capture_mode_warning']:
        text += '\n注意：' + mode['capture_mode_warning']
    return text
