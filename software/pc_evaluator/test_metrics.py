import unittest
import cv2
import numpy as np
from unittest.mock import patch
from metrics import geometry, analyze
from gpu_detection import detect


class MetricsTests(unittest.TestCase):
    def test_perspective_is_not_lens_distortion(self):
        ideal = np.mgrid[0:11, 0:8].T.reshape(-1, 1, 2).astype(float)
        h = np.array([[50., 3., 100.], [2., 50., 100.], [.012, .008, 1.]])
        corners = cv2.perspectiveTransform(ideal, h)
        measured = geometry(corners, (11, 8))
        self.assertLess(measured['straightness_rms_px'], 1e-8)
        self.assertGreater(measured['geometry_score'], 99.99)

    def test_curved_grid_scores_lower(self):
        grid = np.mgrid[0:11, 0:8].T.reshape(-1, 2).astype(float) * 40
        grid[:, 1] += .0005 * (grid[:, 0] - 200)**2
        result = geometry(grid, (11, 8))
        self.assertGreater(result['straightness_rms_px'], 1)
        self.assertLess(result['geometry_score'], 50)

    def test_blank_has_no_score(self):
        result, _ = analyze(np.full((480, 640, 3), 128, np.uint8))
        self.assertFalse(result['detected'])
        self.assertIsNone(result['geometry_score'])

    def test_synthetic_checkerboard(self):
        gray = np.full((540, 720), 200, np.uint8)
        for y in range(9):
            for x in range(12):
                gray[45+y*50:45+(y+1)*50, 60+x*50:60+(x+1)*50] = 255 * ((x+y) % 2)
        result, _ = analyze(cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR))
        self.assertTrue(result['detected'])
        self.assertGreater(result['geometry_score'], 99)

    def test_opencv_corner_layouts_match(self):
        gray = np.full((540, 720), 200, np.uint8)
        for y in range(9):
            for x in range(12):
                gray[45+y*50:45+(y+1)*50, 60+x*50:60+(x+1)*50] = 255 * ((x+y) % 2)
        image = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)
        ok, corners, backend, error = detect(gray, (11, 8))
        self.assertTrue(ok)
        scores = []
        for shape in ((-1, 2), (-1, 1, 2)):
            with patch('metrics.detect', return_value=(ok, corners.reshape(shape).copy(), backend, error)):
                result, _ = analyze(image)
            self.assertTrue(result['detected'])
            scores.append(result['geometry_score'])
        self.assertAlmostEqual(*scores)


if __name__ == '__main__':
    unittest.main()
