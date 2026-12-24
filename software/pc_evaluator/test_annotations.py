"""Original annotations use the analyzed frame and preserve source pixels."""
import tkinter as tk
import unittest
from unittest.mock import patch
import numpy as np
import cv2
from app import App
from metrics import draw_detection, analyze, read_image
from display_monitors import Monitor
from pathlib import Path


class AnnotationTests(unittest.TestCase):
    def test_drawing_controls(self):
        frame = np.zeros((120, 160, 3), np.uint8)
        points = np.array([(x, y) for y in (20, 60, 100) for x in (20, 60, 100)], np.float32)
        expected = frame.copy()
        cv2.drawChessboardCorners(expected, (3, 3), points.reshape(-1, 1, 2), True)
        cv2.polylines(expected, [cv2.convexHull(points).astype(np.int32)], True, (0, 200, 255), 2)
        np.testing.assert_array_equal(draw_detection(frame, points, (3, 3)), expected)
        self.assertTrue(expected.any())
        np.testing.assert_array_equal(draw_detection(frame, points, (3, 3), False), frame)
        np.testing.assert_array_equal(draw_detection(frame, None, (0, 0)), frame)
        self.assertFalse(frame.any())

    def test_switches_redraw_matching_frame_without_reanalysis(self):
        root = tk.Tk(); root.attributes('-alpha', 0)
        app = App(root, auto_connect=False)
        try:
            root.update()
            frame = read_image(Path(__file__).parent/'package_assets/examples/corrected.jpg')
            result, overlay, corners = analyze(frame, return_corners=True)
            self.assertIsNotNone(corners)
            app.current = (result, overlay)
            app.annotation_frame, app.annotation_corners = frame, corners
            app.raw_frame = np.zeros_like(frame)  # A newer preview must not receive old corners.
            original = frame.copy()
            app.show_annotations.set(True)
            expected = draw_detection(frame, corners, (result['detected_cols'], result['detected_rows']))
            np.testing.assert_array_equal(app.display_frame, expected)
            np.testing.assert_array_equal(app.display_frame, overlay)
            app.show_annotations.set(False)
            np.testing.assert_array_equal(app.display_frame, app.raw_frame)
            np.testing.assert_array_equal(frame, original)
            self.assertIs(app.current[0], result)
            self.assertNotIn('corners', App.csv_record(result))
        finally:
            app.close()

    def test_monitor_selection_and_negative_coordinates(self):
        choices = [Monitor('主屏', 0, 0, 1920, 1080, True),
                   Monitor('副屏', -1920, 0, 1920, 1080)]
        root = tk.Tk(); root.attributes('-alpha', 0)
        with patch('display_window.monitors', return_value=choices):
            app = App(root, auto_connect=False)
        try:
            root.update()
            self.assertEqual(app.display.monitor_choice.get(), choices[1].label)
            self.assertTrue(app.display.fullscreen)
            self.assertFalse(root.attributes('-fullscreen'))
            self.assertEqual((app.display.window.winfo_rootx(), app.display.window.winfo_rooty(),
                              app.display.window.winfo_width(), app.display.window.winfo_height()),
                             (-1920, 0, 1920, 1080))
            app.display.set_fullscreen(False); root.update()
            # Tk accepts +negative coordinates as absolute virtual-desktop positions.
            self.assertLess(app.display.window.winfo_x(), 0)
            app.display.monitor_choice.set(choices[0].label)
            app.display.place_on_monitor(); root.update()
            self.assertTrue(app.display.fullscreen)
            self.assertGreaterEqual(app.display.window.winfo_x(), 0)
            self.assertEqual((app.display.window.winfo_rootx(), app.display.window.winfo_rooty(),
                              app.display.window.winfo_width(), app.display.window.winfo_height()),
                             (0, 0, 1920, 1080))
            app.display.hide(); root.update()
            app.display.show(); root.update()
            self.assertTrue(app.display.fullscreen)
            self.assertEqual(app.display.monitor_choice.get(), choices[0].label)
            self.assertEqual((app.display.window.winfo_width(), app.display.window.winfo_height()),
                             (1920, 1080))
        finally:
            app.close()


if __name__ == '__main__':
    unittest.main()
