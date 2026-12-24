"""Shutter uses original pixels, unique filenames and no file dialog/device."""
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

import cv2
import numpy as np
from app import App
from capture_card import CaptureSettings
from photo_storage import write_snapshot


class PhotoTests(unittest.TestCase):
    def make_app(self):
        frame = np.random.default_rng(42).integers(0, 256, (72, 128, 3), dtype=np.uint8)
        return SimpleNamespace(raw_frame=frame, live_unavailable=lambda: False,
            session=SimpleNamespace(source=0, kind='capture_card',
                capture_metadata={'driver_format': 'MJPG', 'driver_reported_fps': 60}),
            status=MagicMock())

    def test_auto_photo_preserves_pixels_and_never_overwrites(self):
        app = self.make_app()
        with tempfile.TemporaryDirectory() as folder, \
                patch('app.photo_directory', return_value=Path(folder) / '照片'), \
                patch('app.filedialog.asksaveasfilename') as dialog:
            original = app.raw_frame.copy()
            first = App.take_photo(app)
            app.raw_frame[:] = 0
            second = App.take_photo(app)
            dialog.assert_not_called()
            self.assertNotEqual(first, second)
            self.assertEqual(app.last_photo, second)
            self.assertEqual(len(list(first.parent.glob('*.png'))), 2)
            np.testing.assert_array_equal(cv2.imdecode(np.fromfile(first, np.uint8), 1), original)
            np.testing.assert_array_equal(cv2.imdecode(np.fromfile(second, np.uint8), 1), app.raw_frame)
            info = json.loads(first.with_suffix('.capture.json').read_text(encoding='utf-8'))
            self.assertEqual(info['driver_format'], 'MJPG')
            self.assertEqual((info['saved_width'], info['saved_height']), (128, 72))
            with self.assertRaises(FileExistsError):
                write_snapshot(first, app.raw_frame, {}, exclusive=True)
            np.testing.assert_array_equal(cv2.imdecode(np.fromfile(first, np.uint8), 1), original)

    def test_no_photo_for_stale_input_or_missing_frame(self):
        app = self.make_app()
        with patch('app.photo_directory') as folder:
            app.live_unavailable = lambda: True
            self.assertIsNone(App.take_photo(app))
            app.live_unavailable = lambda: False
            app.raw_frame = None
            self.assertIsNone(App.take_photo(app))
            folder.assert_not_called()
            self.assertFalse(hasattr(app, 'last_photo'))

    def test_save_failure_has_no_success_notification(self):
        app = self.make_app()
        with tempfile.TemporaryDirectory() as folder, \
                patch('app.photo_directory', return_value=Path(folder)), \
                patch('app.write_snapshot', side_effect=OSError('disk full')):
            self.assertIsNone(App.take_photo(app))
            self.assertIn('保存失败', app.status.set.call_args.args[0])
            self.assertFalse(hasattr(app, 'last_photo'))

    def test_sidecar_failure_reports_saved_png(self):
        app = self.make_app()
        with tempfile.TemporaryDirectory() as folder, \
                patch('app.photo_directory', return_value=Path(folder)), \
                patch('photo_storage.Path.write_text', side_effect=OSError('sidecar denied')):
            path = App.take_photo(app)
            self.assertTrue(path.is_file())
            self.assertIn('采集参数保存失败', app.status.set.call_args.args[0])

    def test_default_capture_requests_60fps(self):
        self.assertEqual(CaptureSettings().fps, 60)


if __name__ == '__main__':
    unittest.main()
