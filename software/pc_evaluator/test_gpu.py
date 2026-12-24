"""需要通过项目根目录 gpu_runtime/Scripts/python.exe 执行。"""
import unittest
import numpy as np
import cv2
from gpu_metrics import CudaSharpness


class CudaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gpu = CudaSharpness()

    def test_cpu_gpu_equivalence_including_image_edges(self):
        rng = np.random.default_rng(19)
        for shape in [(2, 2), (3, 9), (91, 123), (1080, 1920)]:
            gray = rng.integers(0, 256, shape, dtype=np.uint8)
            for mask in [np.ones(shape, np.uint8), (rng.random(shape) > .5).astype(np.uint8)]:
                mask[0, 0] = 1
                expected = cv2.Laplacian(gray, cv2.CV_64F)[mask > 0].var()
                actual = self.gpu.variance(gray, mask)
                self.assertAlmostEqual(actual, expected, delta=max(1e-8, expected * 1e-10))

    def test_empty_region_is_rejected(self):
        with self.assertRaises(ValueError):
            self.gpu.variance(np.zeros((8, 8), np.uint8), np.zeros((8, 8), np.uint8))

    def test_uniform_image_has_no_gpu_corner_candidates(self):
        from gpu_detection import CudaCandidates
        region, count = CudaCandidates().region(np.full((100, 160), 127, np.uint8), 88)
        self.assertIsNone(region)
        self.assertEqual(count, 0)


if __name__ == '__main__':
    unittest.main()
