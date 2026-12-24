import unittest
from pathlib import Path
import numpy as np
from metrics import analyze, read_image


class PartialTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder=Path(__file__).parent.parent/'ph'/'效果'/'矫正过后'
        examples=sorted(folder.glob('*.jpg'))
        if not examples:
            examples=[Path(__file__).parent/'package_assets'/'examples'/'corrected.jpg']
        cls.image=read_image(examples[0])

    def test_cropped_board_reports_local_only(self):
        for frame in [self.image[:,:1400],self.image[300:],self.image[300:,:1400]]:
            r,_=analyze(frame)
            self.assertTrue(r['detected'])
            self.assertEqual(r['measurement_scope'],'partial')
            self.assertIsNone(r['geometry_score'])
            self.assertIsNotNone(r['local_geometry_score'])
            self.assertGreaterEqual(min(r['detected_cols'],r['detected_rows']),4)
            self.assertLess(r['visible_corner_fraction'],1)

    def test_strict_mode_still_requires_full_board(self):
        r,_=analyze(self.image[300:,:1400],allow_partial=False)
        self.assertFalse(r['detected'])

    def test_blank_not_measured(self):
        r,_=analyze(np.full((480,640,3),127,np.uint8))
        self.assertFalse(r['detected'])
        self.assertIsNone(r['local_geometry_score'])

    def test_full_board_keeps_full_score(self):
        r,_=analyze(self.image)
        self.assertEqual(r['measurement_scope'],'full')
        self.assertIsNotNone(r['geometry_score'])
        self.assertIsNone(r['local_geometry_score'])


if __name__=='__main__':
    unittest.main()
