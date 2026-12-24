"""Image-space grid metrics; no second rectification or physical pose inference."""
import numpy as np

FIELDS = ('rotation_residual_deg', 'rotation_error_deg', 'row_direction_spread_deg',
          'opposite_rows_angle_deg', 'opposite_cols_angle_deg',
          'opposite_rows_length_pct', 'opposite_cols_length_pct',
          'orthogonality_error_deg', 'orthogonality_error_pct',
          'opposite_rows_length_diff_px', 'opposite_cols_length_diff_px',
          'perspective_difference_px')


def wrap(angle):
    return (angle + 90.) % 180. - 90.


def direction_vector(points):
    centered = points - points.mean(axis=0)
    _, singular, axes = np.linalg.svd(centered, full_matrices=False)
    if singular[0] < 1e-8:
        raise ValueError('网格线退化，无法测量方向')
    return axes[0]


def direction(points):
    vector = direction_vector(points)
    return float(wrap(np.degrees(np.arctan2(vector[1], vector[0]))))


def grid_pose(grid):
    grid = np.asarray(grid, dtype=float)
    if grid.ndim != 3 or grid.shape[2] != 2 or min(grid.shape[:2]) < 2 or not np.isfinite(grid).all():
        raise ValueError('无效网格')
    row_vectors = np.array([direction_vector(line) for line in grid])
    col_vectors = np.array([direction_vector(line) for line in grid.transpose(1, 0, 2)])
    rows = wrap(np.degrees(np.arctan2(row_vectors[:, 1], row_vectors[:, 0])))
    cols = wrap(np.degrees(np.arctan2(col_vectors[:, 1], col_vectors[:, 0])))
    # SVD directions are unit vectors. Absolute dot products are independent of
    # line reversal: 0 for perpendicular lines, 1 for parallel lines. Average
    # individual row/column pairs before expressing the deviation as a percent.
    orthogonality_pct = float(np.mean(np.clip(np.abs(row_vectors @ col_vectors.T), 0., 1.)) * 100)
    # Unoriented lines: circular mean modulo 180, invariant to corner reversal.
    mean = np.mean(np.exp(2j * np.radians(rows)))
    if abs(mean) < 1e-6:
        raise ValueError('网格行方向不确定')
    rotation = float(wrap(np.degrees(np.angle(mean)) / 2))
    def lengths(a, b):
        lengths = [np.linalg.norm(line[-1] - line[0]) for line in (a, b)]
        if min(lengths) < 1e-8:
            raise ValueError('网格边长退化')
        return lengths
    row_lengths = lengths(grid[0], grid[-1])
    col_lengths = lengths(grid[:,0], grid[:,-1])
    row_gap = float(abs(row_lengths[0]-row_lengths[1]))
    col_gap = float(abs(col_lengths[0]-col_lengths[1]))
    return dict(rotation_residual_deg=rotation, rotation_error_deg=abs(rotation),
                row_direction_spread_deg=float(np.sqrt(np.mean(wrap(rows-rotation)**2))),
                opposite_rows_angle_deg=float(abs(wrap(rows[-1]-rows[0]))),
                opposite_cols_angle_deg=float(abs(wrap(cols[-1]-cols[0]))),
                opposite_rows_length_pct=float(row_gap / np.mean(row_lengths) * 100),
                opposite_cols_length_pct=float(col_gap / np.mean(col_lengths) * 100),
                opposite_rows_length_diff_px=row_gap,
                opposite_cols_length_diff_px=col_gap,
                perspective_difference_px=max(row_gap, col_gap),
                orthogonality_error_deg=float(np.mean(90-abs(wrap(rows[:,None]-cols[None,:])))),
                orthogonality_error_pct=orthogonality_pct)


def display_pose(result):
    return (f"\n旋转：网格行角 {result['rotation_residual_deg']:+.2f}°  零度误差 {result['rotation_error_deg']:.2f}°"
            f"  行方向离散 {result['row_direction_spread_deg']:.2f}°"
            f"\n透视：行/列对边夹角 {result['opposite_rows_angle_deg']:.2f}° / {result['opposite_cols_angle_deg']:.2f}°"
            f"  正交差 {result['orthogonality_error_pct']:.2f}%"
            f"\n透视差 {result['perspective_difference_px']:.2f} px"
            f"  上下/左右边长差 {result['opposite_rows_length_diff_px']:.2f} / {result['opposite_cols_length_diff_px']:.2f} px"
            "  （可见网格；行角模180°）")
