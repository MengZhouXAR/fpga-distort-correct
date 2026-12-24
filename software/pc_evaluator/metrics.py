"""棋盘格几何评估。评分是可配置工程参考分，不是比赛官方分。"""
from time import perf_counter
import cv2
import numpy as np
from gpu_metrics import sharpness
from gpu_detection import detect
from pose_metrics import grid_pose, FIELDS


def read_image(path):
    image = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError(f"无法读取图像: {path}")
    return image


def line_errors(points):
    centered = points - points.mean(axis=0)
    _, _, axes = np.linalg.svd(centered, full_matrices=False)
    return np.abs(centered @ axes[1])


def geometry(corners, pattern, tolerance_pct=1.0):
    cols, rows = pattern
    grid = np.asarray(corners, dtype=np.float64).reshape(rows, cols, 2)
    distances = np.concatenate([line_errors(row) for row in grid] +
                               [line_errors(col) for col in grid.transpose(1, 0, 2)])
    spacing = float(np.median(np.concatenate([
        np.linalg.norm(np.diff(grid, axis=0), axis=2).ravel(),
        np.linalg.norm(np.diff(grid, axis=1), axis=2).ravel()])))
    if spacing <= 0 or tolerance_pct <= 0:
        raise ValueError("无效的角点间距或评分阈值")
    rms = float(np.sqrt(np.mean(distances ** 2)))
    normalized = rms / spacing * 100
    ideal = np.mgrid[0:cols, 0:rows].T.reshape(-1, 2).astype(np.float64)
    actual = grid.reshape(-1, 2)
    h, _ = cv2.findHomography(ideal, actual, 0)
    if h is None:
        raise ValueError("棋盘格几何退化")
    fitted = cv2.perspectiveTransform(ideal.reshape(-1, 1, 2), h).reshape(-1, 2)
    return dict(straightness_rms_px=rms, straightness_p95_px=float(np.percentile(distances, 95)),
                straightness_max_px=float(distances.max()), spacing_px=spacing,
                straightness_pct=normalized,
                homography_rms_px=float(np.sqrt(np.mean(np.sum((fitted - actual)**2, axis=1)))),
                geometry_score=float(np.clip(100 * (1 - normalized / tolerance_pct), 0, 100)),
                **grid_pose(grid))


def draw_detection(image, corners, pattern, enabled=True):
    """Draw the original combined checkerboard-corner annotation on a copy."""
    overlay = image.copy()
    if corners is None or not enabled:
        return overlay
    points = np.ascontiguousarray(corners, dtype=np.float32).reshape(-1, 1, 2)
    cv2.drawChessboardCorners(overlay, pattern, points, True)
    hull = cv2.convexHull(points).astype(np.int32)
    cv2.polylines(overlay, [hull], True, (0, 200, 255), 2)
    return overlay


def analyze(image, pattern=(11, 8), tolerance_pct=1.0, allow_partial=True, *, return_corners=False):
    if min(pattern) < 3 or max(pattern) > 50:
        raise ValueError("内角点行列数须在 3~50 之间")
    if not np.isfinite(tolerance_pct) or tolerance_pct <= 0:
        raise ValueError("评分阈值必须为有限正数")
    start = perf_counter()
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    height, width = gray.shape
    scale = min(1., 960 / width)
    small = cv2.resize(gray, (round(width * scale), round(height * scale)))
    ok, corners, detector_backend, detector_error = detect(small, pattern)
    measured_pattern = pattern
    scope = 'full' if ok else 'none'
    if not ok and allow_partial and min(pattern) >= 4:
        found, local, meta = cv2.findChessboardCornersSBWithMeta(
            small, (4, 4), cv2.CALIB_CB_NORMALIZE_IMAGE | cv2.CALIB_CB_LARGER)
        if found and meta is not None:
            local_pattern = (meta.shape[1], meta.shape[0])
            fits = (all(a <= b for a,b in zip(local_pattern, pattern)) or
                    all(a <= b for a,b in zip(local_pattern[::-1], pattern)))
            if fits and min(local_pattern) >= 4 and len(local) == meta.size and np.isfinite(local).all():
                ok, corners, measured_pattern, scope = True, local, local_pattern, 'partial'
                detector_backend += ' / CPU 局部网格'
    result = dict(detected=bool(ok), width=width, height=height,
                  measurement_scope=scope, detected_cols=measured_pattern[0] if ok else 0,
                  detected_rows=measured_pattern[1] if ok else 0,
                  visible_corner_fraction=(len(corners)/(pattern[0]*pattern[1])) if ok else 0.,
                  local_geometry_score=None,
                  geometry_score=None, straightness_rms_px=None, straightness_p95_px=None,
                  straightness_max_px=None, spacing_px=None, straightness_pct=None,
                  homography_rms_px=None, laplacian_variance=None, board_coverage_pct=None,
                  compute_backend='未计算清晰度', gpu_error='',
                  detector_backend=detector_backend, detector_error=detector_error,
                  mtf50=None, hardware_latency_ms=None, tolerance_pct=tolerance_pct)
    result.update(dict.fromkeys(FIELDS))
    overlay = image.copy()
    if ok:
        corners = np.ascontiguousarray(corners, dtype=np.float32).reshape(-1, 1, 2)
        # 还原像素中心，再在原始分辨率细化，所有误差均以原图像素报告。
        corners[:, :, 0] = (corners[:, :, 0] + .5) * width / small.shape[1] - .5
        corners[:, :, 1] = (corners[:, :, 1] + .5) * height / small.shape[0] - .5
        corners = cv2.cornerSubPix(gray, corners, (5, 5), (-1, -1),
                                  (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_MAX_ITER, 30, .01))
        result.update(geometry(corners, measured_pattern, tolerance_pct))
        if scope == 'partial':
            result['local_geometry_score'] = result['geometry_score']
            result['geometry_score'] = None
        hull = cv2.convexHull(corners).astype(np.int32)
        mask = np.zeros_like(gray)
        cv2.fillConvexPoly(mask, hull, 255)
        result['board_coverage_pct'] = float(np.count_nonzero(mask) / mask.size * 100)
        (result['laplacian_variance'], result['compute_backend'], result['gpu_error']) = sharpness(gray, mask)
        overlay = draw_detection(image, corners, measured_pattern)
    result['analysis_ms'] = (perf_counter() - start) * 1000
    if return_corners:
        return result, overlay, corners if ok else None
    return result, overlay
