import threading
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from collections import deque
import numpy as np
from app import App, Session


class PreviewTests(unittest.TestCase):
    def test_capture_preview_does_not_wait_for_analysis(self):
        entered, release = threading.Event(), threading.Event()
        cap = MagicMock()
        cap.isOpened.return_value = True
        cap.get.return_value = 30
        frame = np.zeros((48, 64, 3), np.uint8)
        cap.read.side_effect = [(True, frame), (False, None)]

        def slow_analyze(*args, **kwargs):
            entered.set()
            release.wait(5)
            return {}, frame, None

        with patch('app.open_card', return_value=cap), patch('app.analyze', side_effect=slow_analyze):
            s = Session(0, 'capture_card', (11, 8), 1.)
            try:
                self.assertTrue(entered.wait(3))
                self.assertTrue(s.results.empty())
                np.testing.assert_array_equal(s.previews.get_nowait(), frame)
            finally:
                release.set()
                for t in s.threads:
                    t.join(5)
            self.assertTrue(all(not t.is_alive() for t in s.threads))

    def test_preview_fits_viewport_without_minimum_upscale(self):
        label = MagicMock()
        label.winfo_width.return_value = 400
        label.winfo_height.return_value = 200
        app = SimpleNamespace(preview=label, preview_times=deque(maxlen=60))
        sizes = []
        with patch('app.ImageTk.PhotoImage', side_effect=lambda pic: sizes.append(pic.size)):
            for _ in range(10):
                App.render_preview(app, np.zeros((1080, 1920, 3), np.uint8))
        self.assertEqual(len(set(sizes)), 1)
        self.assertLessEqual(sizes[0][0], 400)
        self.assertLessEqual(sizes[0][1], 200)


if __name__ == '__main__':
    unittest.main()
