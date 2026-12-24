import threading
import time
import unittest
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
import cv2
import numpy as np
from capture_card import CaptureSettings, open_card, capture_mode, describe_capture_mode
from app import App, Session


class CaptureCardTests(unittest.TestCase):
    def test_explicit_device_backend_and_mode(self):
        cap = MagicMock()
        cap.isOpened.return_value = True
        with patch('capture_card.cv2.VideoCapture', return_value=cap) as factory:
            self.assertIs(open_card(2, CaptureSettings('MSMF', 1280, 720, 60, 'MJPG')), cap)
        factory.assert_called_once_with(2, cv2.CAP_MSMF)
        for prop, value in [(cv2.CAP_PROP_FRAME_WIDTH, 1280),
                            (cv2.CAP_PROP_FRAME_HEIGHT, 720), (cv2.CAP_PROP_FPS, 60),
                            (cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*'MJPG'))]:
            cap.set.assert_any_call(prop, value)

    def test_failed_open_releases_handle(self):
        cap = MagicMock()
        cap.isOpened.return_value = False
        with patch('capture_card.cv2.VideoCapture', return_value=cap):
            with self.assertRaises(ValueError):
                open_card(0, CaptureSettings())
        cap.release.assert_called_once()

    def test_format_survives_directshow_stream_rebuilds(self):
        class RebuildingCapture:
            """模拟 DShow：改帧率/尺寸重建流时恢复默认格式；FOURCC 保留当前尺寸。"""
            def __init__(self):
                self.width, self.height = 640, 480
                self.pending_width = self.pending_height = None
                self.fps, self.format = 25, 'YUY2'

            def isOpened(self):
                return True

            def set(self, prop, value):
                if prop == cv2.CAP_PROP_FPS and self.fps != value:
                    self.fps, self.format = value, 'YUY2'
                elif prop == cv2.CAP_PROP_FRAME_WIDTH:
                    self.pending_width = value
                elif prop == cv2.CAP_PROP_FRAME_HEIGHT:
                    self.pending_height = value
                elif prop == cv2.CAP_PROP_FOURCC:
                    self.format = ''.join(chr((int(value) >> (8*i)) & 255) for i in range(4))
                if self.pending_width is not None and self.pending_height is not None:
                    self.width, self.height = self.pending_width, self.pending_height
                    self.pending_width = self.pending_height = None
                    self.format = 'YUY2'
                return True

        cap = RebuildingCapture()
        with patch('capture_card.cv2.VideoCapture', return_value=cap):
            open_card(0, CaptureSettings('DirectShow', 1920, 1080, 30))
        self.assertEqual((cap.width, cap.height, cap.fps, cap.format), (1920, 1080, 30, 'MJPG'))

    def test_reports_silent_driver_fallback_and_unknown_format(self):
        cap = MagicMock()
        cap.getBackendName.return_value = 'DSHOW'
        cap.get.side_effect = lambda prop: (cv2.VideoWriter_fourcc(*'YUY2')
                                            if prop == cv2.CAP_PROP_FOURCC else 15.)
        settings = CaptureSettings(pixel_format='MJPG')
        frame = np.zeros((480, 640, 3), np.uint8)
        mode = capture_mode(cap, frame, settings)
        self.assertEqual(mode['driver_format'], 'YUY2')
        self.assertEqual(mode['capture_backend_actual'], 'DSHOW')
        self.assertIn('分辨率', mode['capture_mode_warning'])
        self.assertIn('MJPG 未生效', mode['capture_mode_warning'])
        self.assertIn('帧率', mode['capture_mode_warning'])
        cap.get.return_value = 0
        cap.get.side_effect = lambda prop: float('nan')
        mode = capture_mode(cap, frame, settings)
        self.assertIsNone(mode['driver_format'])
        self.assertIsNone(mode['driver_reported_fps'])
        self.assertIn('无法确认', mode['capture_mode_warning'])
        self.assertIn('驱动格式 未知', describe_capture_mode(1, mode))

    def test_raw_export_preserves_pixels_and_records_actual_mode(self):
        frame = np.random.default_rng(7).integers(0, 256, (48, 64, 3), dtype=np.uint8)
        original = frame.copy()
        session = SimpleNamespace(source=1, kind='capture_card', live=True,
                                  capture_metadata={'driver_format': 'MJPG', 'actual_width': 64})
        app = SimpleNamespace(raw_frame=frame, live_unavailable=lambda: False,
                              session=session, status=MagicMock())
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / '原始帧.png'
            def select_path(**kwargs):
                frame[:] = 0  # 保存对话框等待期间，新帧不能改变已经取得的快照。
                session.capture_metadata = {'driver_format': 'YUY2'}
                return str(target)
            with patch('app.filedialog.asksaveasfilename', side_effect=select_path), \
                    patch('app.messagebox.showerror') as error:
                App.save_raw(app)
            error.assert_not_called()
            saved = cv2.imdecode(np.fromfile(target, np.uint8), cv2.IMREAD_COLOR)
            np.testing.assert_array_equal(saved, original)
            metadata = json.loads(target.with_suffix('.capture.json').read_text(encoding='utf-8'))
            self.assertEqual(metadata['driver_format'], 'MJPG')
            self.assertEqual((metadata['saved_width'], metadata['saved_height']), (64, 48))
            self.assertIn('without flipping', metadata['frame_processing'])

    def test_session_reports_actual_size_and_disconnect(self):
        cap = MagicMock()
        cap.isOpened.return_value = True
        cap.get.return_value = 25
        cap.read.side_effect = [(True, np.zeros((480, 640, 3), np.uint8)), (False, None)]
        with patch('app.open_card', return_value=cap) as opener:
            session = Session(1, 'capture_card', (11, 8), 1., CaptureSettings())
            for thread in session.threads:
                thread.join(10)
            self.assertTrue(all(not thread.is_alive() for thread in session.threads))
        self.assertEqual(opener.call_args.args[0], 1)
        self.assertIn('实际图像 640×480', session.capture_info)
        self.assertIn('25 fps', session.capture_info)
        messages = []
        while not session.messages.empty():
            messages.append(session.messages.get_nowait())
        self.assertIn('采集断开或读取失败', messages)
        result, _, _, _ = session.results.get_nowait()
        self.assertEqual(result['width'], 640)
        self.assertEqual(result['requested_width'], 1920)
        self.assertEqual(result['actual_width'], 640)
        self.assertIn('分辨率', result['capture_mode_warning'])
        cap.release.assert_called_once()

    def test_stale_or_stopped_capture_is_invalid(self):
        s = SimpleNamespace(live=True, stop=threading.Event(), done=threading.Event(),
                            last_received=time.perf_counter())
        app = SimpleNamespace(session=s)
        self.assertFalse(App.live_unavailable(app))
        s.last_received -= 4
        self.assertTrue(App.live_unavailable(app))
        s.last_received = time.perf_counter()
        s.stop.set()
        self.assertTrue(App.live_unavailable(app))

    def test_invalid_settings(self):
        with self.assertRaises(ValueError):
            CaptureSettings(fps=0)
        for pixel_format in ('invalid', '自动', 'YUY2'):
            with self.subTest(pixel_format=pixel_format), self.assertRaises(ValueError):
                CaptureSettings(pixel_format=pixel_format)


if __name__ == '__main__':
    unittest.main()
