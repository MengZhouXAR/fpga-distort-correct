import unittest
from unittest.mock import MagicMock, patch
import numpy as np
from app import Session
from capture_card import CaptureSettings, orient_frame


class OrientationTests(unittest.TestCase):
    def test_asymmetric_pixels_keep_top_bottom_and_left_right(self):
        frame = np.arange(36, dtype=np.uint8).reshape(3, 4, 3)
        original = frame.copy()
        np.testing.assert_array_equal(orient_frame(frame), original)
        np.testing.assert_array_equal(frame, original)

    def test_preview_and_analysis_share_upright_pixels(self):
        frame = np.arange(36, dtype=np.uint8).reshape(3, 4, 3)
        cap = MagicMock()
        cap.isOpened.return_value = True
        cap.get.return_value = 30
        cap.read.side_effect = [(True, frame), (False, None)]
        def analyze(image, *args, **kwargs):
            np.testing.assert_array_equal(image, frame)
            return {}, image.copy(), None
        with patch('app.open_card', return_value=cap), patch('app.analyze', side_effect=analyze):
            session = Session(0, 'capture_card', (11, 8), 1.,
                              CaptureSettings())
            for thread in session.threads:
                thread.join(5)
                self.assertFalse(thread.is_alive())
            np.testing.assert_array_equal(session.previews.get_nowait(), frame)
            result, overlay, source, corners = session.results.get_nowait()
            np.testing.assert_array_equal(overlay, frame)
            np.testing.assert_array_equal(source, frame)
            self.assertIsNone(corners)


if __name__ == '__main__':
    unittest.main()
