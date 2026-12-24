import unittest
import cv2
import numpy as np
from metrics import geometry, analyze
from pose_metrics import grid_pose, FIELDS, display_pose


class PoseMetricsTests(unittest.TestCase):
    def setUp(self):
        self.grid = np.stack(np.meshgrid(np.arange(11),np.arange(8)),axis=-1).astype(float)*40

    def test_known_rotations_and_reversed_order(self):
        for degrees in [-80,-30,0,25,80]:
            a=np.radians(degrees)
            matrix=np.array([[np.cos(a),-np.sin(a)],[np.sin(a),np.cos(a)]])
            grid=self.grid @ matrix.T + [250,200]
            for points in [grid, grid[::-1,::-1]]:
                r=grid_pose(points)
                self.assertAlmostEqual(r['rotation_residual_deg'],degrees)
                for name in FIELDS[2:]:self.assertAlmostEqual(r[name],0,places=8)

    def test_known_trapezoid(self):
        # x'=x/(1+y/400), y'=y/(1+y/400): top/bottom lengths 400 and 235.294.
        h=np.array([[1.,0,0],[0,1.,0],[0,.0025,1.]])
        points=cv2.perspectiveTransform(self.grid.reshape(-1,1,2),h)
        r=geometry(points,(11,8))
        self.assertAlmostEqual(r['opposite_rows_length_pct'], 2*.7/2.7*100)
        self.assertAlmostEqual(r['opposite_cols_angle_deg'],45)
        self.assertAlmostEqual(r['opposite_rows_angle_deg'],0)
        self.assertLess(r['straightness_rms_px'],1e-8)
        self.assertGreater(r['orthogonality_error_deg'],10)
        self.assertAlmostEqual(r['opposite_rows_length_diff_px'],400-400/1.7)
        self.assertAlmostEqual(r['perspective_difference_px'],400-400/1.7)

    def test_perspective_pixels_follow_image_scale_and_ignore_rotation(self):
        h=np.array([[1.,0,0],[0,1.,0],[0,.0025,1.]])
        grid=cv2.perspectiveTransform(self.grid.reshape(-1,1,2),h).reshape(8,11,2)
        original=grid_pose(grid)['perspective_difference_px']
        a=np.radians(37)
        rotation=np.array([[np.cos(a),-np.sin(a)],[np.sin(a),np.cos(a)]])
        for scale in [.5,1.,2.]:
            transformed=scale*grid @ rotation.T + [100,200]
            self.assertAlmostEqual(grid_pose(transformed)['perspective_difference_px'],scale*original)
            self.assertAlmostEqual(grid_pose(transformed[::-1,::-1])['perspective_difference_px'],scale*original)

    def test_shear_is_not_hidden_by_parallel_edges(self):
        grid=self.grid @ np.array([[1.,.3],[0,1.]]).T
        r=grid_pose(grid)
        self.assertAlmostEqual(r['opposite_rows_angle_deg'],0)
        self.assertAlmostEqual(r['opposite_cols_angle_deg'],0)
        self.assertAlmostEqual(r['orthogonality_error_deg'],np.degrees(np.arctan(.3)))
        self.assertAlmostEqual(r['perspective_difference_px'],0)
        self.assertAlmostEqual(r['orthogonality_error_pct'],100*.3/np.sqrt(1+.3**2))
        self.assertIn('透视',display_pose(r))

    def test_orthogonality_percent_is_invariant_to_rotation_scale_and_reversal(self):
        grid=self.grid @ np.array([[1.,1.],[0,1.]]).T
        expected=100/np.sqrt(2)
        for angle in [0.,37.,-80.]:
            a=np.radians(angle)
            rotation=np.array([[np.cos(a),-np.sin(a)],[np.sin(a),np.cos(a)]])
            transformed=3.7*grid @ rotation.T + [143, -80]
            for sample in [transformed,transformed[::-1,::-1]]:
                result=grid_pose(sample)
                self.assertAlmostEqual(result['orthogonality_error_pct'],expected)
                self.assertIn('70.71%',display_pose(result))

    def test_orthogonality_percent_averages_absolute_local_deviations(self):
        # Symmetric perspective: opposite column tilts must not cancel out.
        grid=self.grid.copy()
        grid[:,:,0]-=200
        grid[:,:,0]*=1+grid[:,:,1]/400
        result=grid_pose(grid)
        self.assertGreater(result['orthogonality_error_pct'],10)
        self.assertLessEqual(result['orthogonality_error_pct'],100)

    def test_missing_detection_has_stable_csv_fields(self):
        r,_=analyze(np.full((200,300,3),127,np.uint8))
        for name in FIELDS:self.assertIsNone(r[name])
        self.assertTrue(set(FIELDS).issubset(geometry(self.grid,(11,8))))

    def test_partial_grid_measures_visible_region(self):
        r=geometry(self.grid[:4,:5],(5,4))
        for name in FIELDS:self.assertAlmostEqual(r[name],0)
