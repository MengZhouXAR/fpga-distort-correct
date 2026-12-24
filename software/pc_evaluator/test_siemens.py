import json
import math
from pathlib import Path
import tempfile
import time
import tkinter as tk
import unittest
import zipfile
from types import SimpleNamespace

import cv2
import numpy as np

from siemens_engine import (CANONICAL_SIZE, detect_siemens_stars,
                            analyze_siemens_frame, export_siemens_measurement,
                            measure_star)

# Only test fixtures use the old chart layout. The detector has no template.
STAR_LAYOUT = (
    {"x": 860, "y": 570, "radius": 410},
    {"x": 1400, "y": 185, "radius": 135},
    {"x": 250, "y": 1000, "radius": 155},
)


def synthetic_star_frame(sigma=1.5, cycles=32, size=512):
    y, x = np.mgrid[:size, :size]
    center = (size / 2, size / 2)
    angle = np.arctan2(y - center[1], x - center[0])
    image = np.where(np.sin(cycles * angle) >= 0, 220, 36).astype(np.uint8)
    image[np.hypot(x - center[0], y - center[1]) > size * .43] = 128
    image = cv2.GaussianBlur(image, (0, 0), sigma)
    return image, center, size * .43


def synthetic_chart():
    width, height = CANONICAL_SIZE
    y, x = np.mgrid[:height, :width]
    chart = np.full((height, width), 245, np.uint8)
    for spec, cycles in zip(STAR_LAYOUT, (56, 44, 52)):
        angle = np.arctan2(y - spec['y'], x - spec['x'])
        pattern = np.where(np.sin(cycles * angle) >= 0, 220, 35).astype(np.uint8)
        mask = np.hypot(x - spec['x'], y - spec['y']) <= spec['radius'] * .88
        chart[mask] = pattern[mask]
    chart = cv2.GaussianBlur(chart, (0, 0), 1.5)
    frame = np.full((height + 100, width + 100, 3), 55, np.uint8)
    frame[50:50 + height, 50:50 + width] = cv2.cvtColor(chart, cv2.COLOR_GRAY2BGR)
    return frame


def arbitrary_stars():
    """No card border; stars are deliberately unrelated to the old layout."""
    y, x = np.mgrid[:720, :1120]
    image = np.full((720, 1120), 100, np.uint8)
    specs = [(190, 175, 105, 28), (890, 180, 125, 36),
             (400, 520, 140, 40), (875, 530, 90, 24)]
    for cx, cy, radius, cycles in specs:
        angle = np.arctan2(y - cy, x - cx)
        mask = np.hypot(x - cx, y - cy) < radius
        pattern = np.where(np.sin(cycles * angle + .37) > 0, 225, 30)
        image[mask] = pattern[mask]
    return cv2.GaussianBlur(image, (0, 0), 1), specs


class SiemensTests(unittest.TestCase):
    def test_detects_arbitrary_positions_counts_rotations_and_scales(self):
        image, specs = arbitrary_stars()
        for angle, scale in [(0, 1.), (23, .8), (90, .8)]:
            with self.subTest(angle=angle, scale=scale):
                # Rotate the entire field onto a roomy canvas, not a template.
                transform = cv2.getRotationMatrix2D((560, 360), angle, scale)
                transform[:, 2] += (120, 240)
                frame = cv2.warpAffine(image, transform, (1360, 1200), borderValue=100)
                detected = detect_siemens_stars(frame)
                self.assertEqual(len(detected), len(specs))
                for x, y, radius, cycles in specs:
                    expected = transform @ np.array([x, y, 1.])
                    star = min(detected, key=lambda s: np.linalg.norm(np.asarray(s['center']) - expected))
                    self.assertLess(np.linalg.norm(np.asarray(star['center']) - expected), 3.)
                    self.assertAlmostEqual(star['radius_px'], radius * scale, delta=radius * scale * .06)

    def test_single_star_without_card_border_and_frequency_units(self):
        image, center, radius = synthetic_star_frame(sigma=2.)
        result = analyze_siemens_frame(image, encoding='linear')
        self.assertFalse(result['card_rectified'])
        self.assertEqual(len(result['stars']), 1)
        star = result['stars'][0]
        self.assertLess(np.linalg.norm(np.asarray(star['overlay_center']) - center), 2.)
        expected = math.sqrt(2 * math.log(2)) / (2 * math.pi * 2.)
        self.assertAlmostEqual(star['mtf50_cpp'], expected, delta=expected * .15)

    def test_rejects_bars_text_wheel_noise_and_clipped_star(self):
        image = np.full((600, 800), 128, np.uint8)
        for x in range(40, 250, 8):
            cv2.line(image, (x, 60), (x, 280), 240, 3)
        cv2.putText(image, 'MTF ABC 123456', (60, 400), cv2.FONT_HERSHEY_SIMPLEX, 1.2, 240, 2)
        y, x = np.mgrid[:600, :800]
        mask = np.hypot(x - 540, y - 200) < 120
        wheel = np.where(np.sin(4 * np.arctan2(y - 200, x - 540)) > 0, 220, 30)
        image[mask] = wheel[mask]
        rng = np.random.default_rng(42)
        noise = rng.integers(0, 256, (480, 640), dtype=np.uint8)
        star, _, _ = synthetic_star_frame()
        for frame in (image, noise, star[:300, :300], np.full((480, 640), 128, np.uint8)):
            with self.subTest(shape=frame.shape, mean=float(frame.mean())):
                self.assertEqual(detect_siemens_stars(frame), [])
                with self.assertRaisesRegex(ValueError, '未检测到完整西门子星'):
                    analyze_siemens_frame(frame)

    def test_gaussian_blur_lowers_mtf50(self):
        values = []
        for sigma in (1.5, 2.0):
            image, center, radius = synthetic_star_frame(sigma=sigma)
            result = measure_star(image, center, radius, cycles=32)
            expected = math.sqrt(2 * math.log(2)) / (2 * math.pi * sigma)
            self.assertAlmostEqual(result['mtf50_cpp'], expected, delta=expected * .08)
            values.append(result['mtf50_cpp'])
        self.assertGreater(values[0], values[1])

    def test_one_click_analysis_finds_three_stars_and_exports(self):
        frame = synthetic_chart()
        result = analyze_siemens_frame(frame, encoding='linear')
        self.assertTrue(result['card_rectified'])
        self.assertEqual(len(result['stars']), 3)
        self.assertTrue(all(star['mtf50_cpp'] is not None for star in result['stars']))
        self.assertEqual(result['encoding'], 'linear')

        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / 'siemens.zip'
            export_siemens_measurement(target, result, frame)
            with zipfile.ZipFile(target) as archive:
                self.assertIsNone(archive.testzip())
                self.assertIn('siemens_stars.csv', archive.namelist())
                self.assertIn('siemens_curves.csv', archive.namelist())
                data = json.loads(archive.read('measurement.json'))
                self.assertEqual(len(data['stars']), 3)
                self.assertNotIn('overlay', data)
                self.assertIn('overlay.png', archive.namelist())
                self.assertIn('rectified.png', archive.namelist())

    def test_panel_runs_siemens_measurement_on_snapshot(self):
        from sfr_panel import SfrPanel

        frame = synthetic_chart()
        root = tk.Tk()
        root.withdraw()
        app = SimpleNamespace(root=root, raw_frame=frame,
                              live_unavailable=lambda: False,
                              session=SimpleNamespace(source='synthetic chart'))
        panel = SfrPanel(app)
        try:
            panel.show()
            panel.top.attributes('-alpha', 0)
            root.update()
            panel.measure_siemens()
            deadline = time.monotonic() + 10
            while panel.busy and time.monotonic() < deadline:
                root.update()
                time.sleep(.02)
            self.assertFalse(panel.busy)
            self.assertEqual(panel.mode, 'siemens', panel.status.get())
            self.assertEqual(len(panel.result['stars']), 3)
            self.assertEqual(panel.result['source'], 'synthetic chart')
            self.assertEqual(panel.display_frame.shape, frame.shape)
            self.assertEqual(len(panel.result['stars']), 3)
        finally:
            panel.close()
            root.destroy()


if __name__ == '__main__':
    unittest.main()
