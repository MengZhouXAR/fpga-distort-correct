"""One-shot Siemens-star MTF measurement.

The existing SFR adapter measures one ISO slanted edge with MTF Mapper.  This
module is deliberately separate: a Siemens star is measured from the angular
fundamental of several concentric rings, so passing it to the slanted-edge
engine would produce an invalid result.

The chart used by the project is a printed, bar-modulated chart.  Results are
therefore labelled as fundamental-modulation MTF and are intended for a
repeatable engineering comparison.  A sinusoidal chart is preferred for a
formal calibration.
"""

from __future__ import annotations

import csv
import json
import math
import time
import zipfile
from pathlib import Path

import cv2
import numpy as np


CANONICAL_SIZE = (1600, 1200)  # optional card rectification, not star positions


def _gray(frame: np.ndarray) -> np.ndarray:
    if frame is None or not isinstance(frame, np.ndarray) or frame.size == 0:
        raise ValueError("没有可测量的图像")
    if frame.ndim == 2:
        return frame.astype(np.float32, copy=False)
    if frame.ndim == 3 and frame.shape[2] == 4:
        frame = cv2.cvtColor(frame, cv2.COLOR_BGRA2BGR)
    if frame.ndim != 3 or frame.shape[2] != 3:
        raise ValueError("图像必须是灰度图或 BGR 彩色图")
    return cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY).astype(np.float32)


def _srgb_to_linear(frame: np.ndarray) -> np.ndarray:
    """Decode sRGB values before geometric resampling or contrast analysis."""
    encoded = np.asarray(frame, dtype=np.float32) / 255.
    linear = np.where(encoded <= .04045, encoded / 12.92,
                      ((encoded + .055) / 1.055) ** 2.4)
    return linear * 255.


def _linear_gray(frame: np.ndarray) -> np.ndarray:
    """Convert a linear-light BGR frame to linear-light grayscale."""
    values = np.asarray(frame, dtype=np.float32)
    if values.ndim == 2:
        return values
    return (0.114 * values[..., 0] + 0.587 * values[..., 1] +
            0.299 * values[..., 2])


def _linear_to_srgb(frame: np.ndarray) -> np.ndarray:
    """Encode a linear-light image for display and image export."""
    linear = np.clip(np.asarray(frame, dtype=np.float32) / 255., 0., 1.)
    encoded = np.where(linear <= .0031308, linear * 12.92,
                       1.055 * np.power(linear, 1 / 2.4) - .055)
    return np.clip(np.rint(encoded * 255.), 0, 255).astype(np.uint8)


def _ordered_quad(points: np.ndarray) -> np.ndarray:
    points = np.asarray(points, dtype=np.float32).reshape(-1, 2)
    if len(points) != 4:
        raise ValueError("卡片边界不是四边形")
    total = points.sum(axis=1)
    diff = points[:, 0] - points[:, 1]
    ordered = np.array(
        [points[np.argmin(total)], points[np.argmax(diff)],
         points[np.argmax(total)], points[np.argmin(diff)]],
        dtype=np.float32,
    )
    # Nearly duplicate points make a perspective transform unstable.
    if abs(cv2.contourArea(ordered.reshape(-1, 1, 2))) < 100:
        raise ValueError("卡片边界无效")
    return ordered


def find_card_quad(gray: np.ndarray) -> np.ndarray | None:
    """Find the large bright rectangular chart in a camera frame.

    Several conservative thresholds are tried because exposure and the table
    behind the card vary.  Failure is allowed: stars can also be detected
    directly without the card boundary.
    """
    gray = np.asarray(gray, dtype=np.uint8)
    h, w = gray.shape[:2]
    image_area = float(h * w)
    candidates: list[tuple[float, np.ndarray]] = []
    blurred = cv2.GaussianBlur(gray, (5, 5), 0)
    thresholds = [180, 200, 220]
    try:
        thresholds.append(int(cv2.threshold(blurred, 0, 255,
                                            cv2.THRESH_BINARY + cv2.THRESH_OTSU)[0]))
    except cv2.error:
        pass
    for threshold in sorted(set(max(80, min(250, t)) for t in thresholds)):
        _, binary = cv2.threshold(blurred, threshold, 255, cv2.THRESH_BINARY)
        kernel_size = max(3, int(round(min(h, w) * .009)) | 1)
        binary = cv2.morphologyEx(binary, cv2.MORPH_CLOSE,
                                  np.ones((kernel_size, kernel_size), np.uint8))
        contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL,
                                       cv2.CHAIN_APPROX_SIMPLE)
        for contour in contours:
            area = cv2.contourArea(contour)
            if area < image_area * .20:
                continue
            perimeter = cv2.arcLength(contour, True)
            if perimeter <= 0:
                continue
            approx = cv2.approxPolyDP(contour, .025 * perimeter, True)
            if len(approx) != 4 or not cv2.isContourConvex(approx):
                continue
            try:
                quad = _ordered_quad(approx.reshape(4, 2))
            except ValueError:
                continue
            # A bright image background is not a detected card boundary.
            if (quad[:, 0].min() < 2 or quad[:, 0].max() > w - 3 or
                    quad[:, 1].min() < 2 or quad[:, 1].max() > h - 3):
                continue
            side = [np.linalg.norm(quad[(i + 1) % 4] - quad[i]) for i in range(4)]
            if min(side) < min(h, w) * .25:
                continue
            ratio = max(side[0], side[2]) / max(1., min(side[0], side[2]))
            # The chart is close to 4:3; retain moderately skewed views too.
            if ratio > 2.5:
                continue
            candidates.append((float(area), quad))
    if not candidates:
        return None
    return max(candidates, key=lambda item: item[0])[1]


def rectify_chart(frame: np.ndarray, size: tuple[int, int] = CANONICAL_SIZE):
    """Return ``(rectified, homography, card_detected, quad)``."""
    gray = _gray(frame).astype(np.uint8)
    quad = find_card_quad(gray)
    width, height = size
    if quad is None:
        # No card edge is visible (for example a crop from a capture card).
        # Keep the frame untouched; detect the actual stars in the image.
        return frame.copy(), None, False, None
    horizontal = np.linalg.norm(quad[1] - quad[0]) + np.linalg.norm(quad[2] - quad[3])
    vertical = np.linalg.norm(quad[3] - quad[0]) + np.linalg.norm(quad[2] - quad[1])
    if vertical > horizontal and width > height:
        width, height = height, width
    destination = np.float32([[0, 0], [width - 1, 0],
                              [width - 1, height - 1], [0, height - 1]])
    matrix = cv2.getPerspectiveTransform(quad, destination)
    rectified = cv2.warpPerspective(frame, matrix, (width, height),
                                     flags=cv2.INTER_LINEAR)
    return rectified, matrix, True, quad


def _sample_ring(gray: np.ndarray, center: tuple[float, float],
                 radius: float, count: int = 2048) -> np.ndarray:
    """Bilinearly sample one angular ring."""
    cx, cy = center
    angles = np.arange(count, dtype=np.float32) * (2 * np.pi / count)
    x = (cx + radius * np.cos(angles)).astype(np.float32)[None, :]
    y = (cy + radius * np.sin(angles)).astype(np.float32)[None, :]
    return cv2.remap(gray, x, y, cv2.INTER_LINEAR,
                     borderMode=cv2.BORDER_REPLICATE).ravel().astype(np.float32)


def _ellipse_normalizer(ellipse: tuple) -> tuple[np.ndarray, float, float]:
    """Map an observed ellipse to a circle without changing its pixel area."""
    center, axes, angle = ellipse
    a, b = np.asarray(axes, dtype=float) / 2.
    radius = float(math.sqrt(a * b))
    theta = math.radians(angle)
    rotation = np.array([[math.cos(theta), math.sin(theta)],
                         [-math.sin(theta), math.cos(theta)]])
    linear = np.diag([radius / a, radius / b]) @ rotation
    origin = float(math.ceil(radius * 1.08) + 3)
    matrix = np.eye(3)
    matrix[:2, :2] = linear
    matrix[:2, 2] = origin - linear @ np.asarray(center)
    return matrix, radius, origin


def _fit_star_boundary(p: np.ndarray, q: np.ndarray,
                       center: np.ndarray, radius: float):
    """Robustly fit the outside ends of converging spokes, not a fixed ROI."""
    outer = np.where((np.linalg.norm(p - center, axis=1) >
                      np.linalg.norm(q - center, axis=1))[:, None], p, q)
    distance = np.linalg.norm(outer - center, axis=1)
    outer = outer[(distance > radius * .70) & (distance < radius * 1.30)]
    if len(outer) < 18:
        return None
    for _ in range(5):
        ellipse = cv2.fitEllipse(outer.astype(np.float32).reshape(-1, 1, 2))
        ec, axes, angle = ellipse
        if min(axes) <= 0 or max(axes) / min(axes) > 2.2:
            return None
        matrix, fitted_radius, _ = _ellipse_normalizer(ellipse)
        normalized = (outer - ec) @ matrix[:2, :2].T / fitted_radius
        errors = np.abs(np.linalg.norm(normalized, axis=1) - 1)
        keep = errors < max(.025, float(np.median(errors)) * 2.5)
        if np.count_nonzero(keep) < 18:
            return None
        if np.all(keep):
            break
        outer = outer[keep]
    ellipse = cv2.fitEllipse(outer.astype(np.float32).reshape(-1, 1, 2))
    ec, axes, angle = ellipse
    if (np.linalg.norm(np.asarray(ec) - center) > radius * .35 or
            min(axes) < radius or max(axes) > radius * 2.7):
        return None
    # A partial arc can give a convincing ellipse fit. Require actual spokes
    # in at least three quadrants before accepting the whole star boundary.
    angles = np.arctan2(outer[:, 1] - ec[1], outer[:, 0] - ec[0])
    sectors = np.unique(((angles % (2 * np.pi)) * (16 / (2 * np.pi))).astype(int))
    if len(sectors) < 11:
        return None
    return ellipse, len(outer)


def detect_siemens_stars(gray: np.ndarray) -> list[dict]:
    """Find stars anywhere using spoke convergence and angular modulation.

    No card layout, expected centers, or expected star count are used.  Line
    extensions vote for radial origins; nearby origins on a split star are
    merged, then an ellipse is fitted to the outer spoke endpoints.  Text,
    parallel bars and color wheels must also pass a high-frequency ring check.
    """
    gray = np.asarray(gray, dtype=np.uint8)
    scale = min(1., 1000. / max(gray.shape))
    small = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    h, w = small.shape
    found = cv2.createLineSegmentDetector(cv2.LSD_REFINE_STD).detect(small)[0]
    if found is None:
        return []
    lines = found.reshape(-1, 4)
    p, q = lines[:, :2], lines[:, 2:]
    length = np.linalg.norm(q - p, axis=1)
    keep = (length >= 7) & (length < max(h, w) * .65)
    p, q, length = p[keep], q[keep], length[keep]
    if len(p) < 24:
        return []
    # Bound work on highly textured camera frames.
    order = np.argsort(length)[-6000:]
    p, q, length = p[order], q[order], length[order]
    direction = (q - p) / length[:, None]
    mid = (p + q) * .5
    normal = np.column_stack((-direction[:, 1], direction[:, 0]))
    rhs = np.sum(normal * mid, axis=1)
    votes = np.zeros((h, w), np.float32)
    for m, d, extent in zip(mid, direction, length):
        a = tuple(np.rint(m - 4 * extent * d).astype(int))
        b = tuple(np.rint(m + 4 * extent * d).astype(int))
        clipped, a, b = cv2.clipLine((0, 0, w, h), a, b)
        if not clipped:
            continue
        count = max(abs(a[0] - b[0]), abs(a[1] - b[1])) + 1
        x = np.rint(np.linspace(a[0], b[0], count)).astype(int)
        y = np.rint(np.linspace(a[1], b[1], count)).astype(int)
        votes[y, x] += 1
    votes = cv2.GaussianBlur(votes, (0, 0), 1.5)
    groups = []
    for _ in range(64):
        _, strength, _, point = cv2.minMaxLoc(votes)
        if strength < 2.5:
            break
        cv2.circle(votes, point, 12, 0, -1)
        center = np.asarray(point, dtype=float)
        for _ in range(6):
            distance = np.abs(normal @ center - rhs)
            near = ((distance < 2.5) &
                    (np.linalg.norm(mid - center, axis=1) < length * 4))
            if np.count_nonzero(near) < 24:
                break
            # Nearly parallel lines do not define a center (line-pair patches).
            if np.linalg.cond(normal[near].T @ normal[near]) > 12:
                break
            center = np.linalg.lstsq(normal[near], rhs[near], rcond=None)[0]
        near = ((np.abs(normal @ center - rhs) < 2.) &
                (np.linalg.norm(mid - center, axis=1) < length * 4))
        if np.count_nonzero(near) < 24:
            continue
        if np.linalg.cond(normal[near].T @ normal[near]) > 12:
            continue
        radii = np.maximum(np.linalg.norm(p[near] - center, axis=1),
                           np.linalg.norm(q[near] - center, axis=1))
        radius = float(np.percentile(radii, 80))
        if radius < 24 or radius > min(h, w) * .65:
            continue
        angles = np.arctan2(mid[near, 1] - center[1], mid[near, 0] - center[0])
        sectors = np.unique(((angles % (2 * np.pi)) * (16 / (2 * np.pi))).astype(int))
        if len(sectors) < 6:
            continue
        group = next((g for g in groups if
                      np.linalg.norm(g['center'] - center) < min(g['radius'], radius) * .25), None)
        if group is None:
            groups.append(dict(center=center, radius=radius, near=near.copy(),
                               strength=float(strength), origins=[center]))
        else:
            group['near'] |= near
            if all(np.linalg.norm(c - center) > radius * .02 for c in group['origins']):
                group['origins'].append(center)
    candidates = []
    for group in groups:
        near = group['near']
        fitted = _fit_star_boundary(p[near], q[near], group['center'], group['radius'])
        if fitted is None:
            continue
        ellipse, support = fitted
        ec, axes, angle = ellipse
        # Reject clipped stars instead of sampling replicated border pixels.
        points = cv2.ellipse2Poly(tuple(np.rint(ec).astype(int)),
                                 tuple(np.rint(np.asarray(axes) / 2).astype(int)),
                                 int(round(angle)), 0, 360, 5)
        if (points[:, 0].min() < 1 or points[:, 0].max() >= w - 1 or
                points[:, 1].min() < 1 or points[:, 1].max() >= h - 1):
            continue
        matrix, radius, origin = _ellipse_normalizer(ellipse)
        patch = cv2.warpPerspective(small.astype(np.float32), matrix,
                                    (int(origin * 2 + 1), int(origin * 2 + 1)))
        checks = []
        for fraction in (.5, .65, .8):
            ring = _sample_ring(patch, (origin, origin), radius * fraction, 2048)
            spectrum = np.abs(np.fft.rfft(ring - np.mean(ring))) ** 2
            peak = 12 + int(np.argmax(spectrum[12:241]))
            purity = float(spectrum[peak] / max(float(np.sum(spectrum[2:])), 1e-6))
            contrast = float(np.std(ring))
            checks.append(contrast > 6 and purity > .055)
        if sum(checks) < 2:
            continue
        center = np.asarray(ec) / scale
        full_axes = np.asarray(axes) / scale
        split = any(np.linalg.norm(a - b) > group['radius'] * .045
                    for a in group['origins'] for b in group['origins'])
        candidates.append(dict(center=center.tolist(), axes=full_axes.tolist(),
                               angle=float(angle), radius_px=radius / scale,
                               detection_score=group['strength'], support=int(support),
                               split_origin=bool(split)))
    # Suppress duplicate fits to the same star, while allowing any star count.
    selected = []
    for candidate in sorted(candidates, key=lambda c: -c['detection_score']):
        if any(np.linalg.norm(np.asarray(candidate['center']) - s['center']) <
               min(candidate['radius_px'], s['radius_px']) * .6 for s in selected):
            continue
        selected.append(candidate)
    # Names describe actual image position. The nearest star to image center
    # is listed first; it need not occupy the central part of the image.
    if selected:
        center_index = min(range(len(selected)), key=lambda i: np.linalg.norm(
            np.asarray(selected[i]['center']) - np.array([gray.shape[1], gray.shape[0]]) / 2))
        primary = selected.pop(center_index)
        selected.sort(key=lambda s: (s['center'][1], s['center'][0]))
        selected.insert(0, primary)
        used = {}
        for index, candidate in enumerate(selected):
            dx, dy = ((np.asarray(candidate['center']) -
                       np.array([gray.shape[1], gray.shape[0]]) / 2) /
                      np.array([gray.shape[1], gray.shape[0]]))
            if abs(dx) < .15 and abs(dy) < .15:
                name = '中央'
            elif abs(dx) < .15:
                name = '上方' if dy < 0 else '下方'
            elif abs(dy) < .15:
                name = '左侧' if dx < 0 else '右侧'
            else:
                name = ('左' if dx < 0 else '右') + ('上' if dy < 0 else '下')
            used[name] = used.get(name, 0) + 1
            candidate['label'] = name if used[name] == 1 else f'{name}{used[name]}'
            candidate['index'] = index + 1
    return selected


def _ring_profile(gray: np.ndarray, center: tuple[float, float],
                  radius: float, count: int) -> np.ndarray:
    """Average three neighbouring rings to reduce pixel phase noise."""
    delta = max(.5, radius * .004)
    profiles = [_sample_ring(gray, center, radius + offset, count)
                for offset in (-delta, 0., delta)]
    return np.mean(profiles, axis=0)


def _dominant_cycles(profile: np.ndarray, minimum: int = 4,
                     maximum: int | None = None) -> tuple[int, float]:
    profile = np.asarray(profile, dtype=np.float32)
    centered = profile - float(np.mean(profile))
    spectrum = np.abs(np.fft.rfft(centered))
    maximum = min(maximum or (len(spectrum) - 1), len(spectrum) - 1)
    minimum = max(2, min(minimum, maximum - 1))
    if maximum <= minimum:
        raise ValueError("西门子星角向采样不足")
    band = spectrum[minimum:maximum + 1]
    index = minimum + int(np.argmax(band))
    noise = float(np.median(band)) + 1e-6
    return index, float(spectrum[index] / noise)


def _crossing(frequency: np.ndarray, curve: np.ndarray,
              target: float) -> float | None:
    for index in range(len(curve) - 1):
        a, b = float(curve[index]), float(curve[index + 1])
        if a >= target and b < target:
            if abs(b - a) < 1e-9:
                return float(frequency[index])
            fraction = (target - a) / (b - a)
            return float(frequency[index] + fraction *
                         (frequency[index + 1] - frequency[index]))
    return None


def measure_star(gray: np.ndarray, center: tuple[float, float], radius: float,
                 cycles: int | None = None, label: str = "",
                 source_transform: np.ndarray | None = None) -> dict:
    """Measure one bar or sinusoidal Siemens star.

    ``frequency`` is cycles/pixel in the supplied rectified image.  The
    fundamental modulation is normalized to the low-frequency outer rings.
    """
    gray = np.asarray(gray, dtype=np.float32)
    h, w = gray.shape[:2]
    cx, cy = map(float, center)
    if radius < 20 or not (0 <= cx < w and 0 <= cy < h):
        raise ValueError("西门子星尺寸过小或中心超出图像")
    count = max(2048, min(8192, int(2 ** math.ceil(math.log2(max(2048, radius * 8))))))
    fractions = np.linspace(.12, .90, 64, dtype=np.float32)
    profiles = []
    detected = []
    quality = []
    for fraction in fractions:
        profile = _ring_profile(gray, (cx, cy), float(radius * fraction), count)
        profiles.append(profile)
        if cycles is None:
            try:
                peak, ratio = _dominant_cycles(profile, 4, min(300, count // 4))
            except ValueError:
                peak, ratio = 0, 0.
            detected.append(peak)
            quality.append(ratio)
    if cycles is None:
        # Use the outer-middle rings: the inner circle and the paper boundary
        # must not decide the bar count.
        selected = [p for p, f in zip(detected, fractions)
                    if .48 <= float(f) <= .82 and p > 0]
        if not selected:
            raise ValueError("未检测到西门子星角向周期")
        cycles = int(round(float(np.median(selected))))
    cycles = int(cycles)
    if cycles < 2 or cycles >= count // 4:
        raise ValueError("西门子星周期数无效")

    modulation = []
    frequencies = []
    for profile, fraction in zip(profiles, fractions):
        centered = profile - float(np.mean(profile))
        spectrum = np.fft.rfft(centered)
        amplitude = 2. * abs(spectrum[cycles]) / len(profile)
        dc = max(abs(float(np.mean(profile))), 1.)
        modulation.append(float(amplitude / dc))
        ring_radius = float(radius * fraction)
        if source_transform is None:
            circumference = 2. * np.pi * ring_radius
        else:
            angles = np.linspace(0, 2 * np.pi, 1024, endpoint=False,
                                 dtype=np.float32)
            path = np.column_stack((cx + ring_radius * np.cos(angles),
                                    cy + ring_radius * np.sin(angles))).astype(np.float32)
            source_path = cv2.perspectiveTransform(
                path[None, :, :], np.linalg.inv(source_transform))[0]
            circumference = float(cv2.arcLength(source_path.reshape(-1, 1, 2), True))
        frequencies.append(float(cycles / max(circumference, 1e-6)))
    modulation = np.asarray(modulation, dtype=np.float32)
    frequencies = np.asarray(frequencies, dtype=np.float32)
    # Outer rings represent the lowest frequencies.  Ignore the outermost
    # few samples because the printed star edge and crop boundary contaminate
    # them.  This also works for both bar and sinusoidal stars.
    baseline_mask = (fractions >= .70) & (fractions <= .84)
    baseline = float(np.median(modulation[baseline_mask]))
    warnings: list[str] = []
    if baseline <= 1e-4:
        raise ValueError("西门子星低频对比度过低")
    curve = modulation / baseline
    order = np.argsort(frequencies)
    frequencies = frequencies[order]
    curve = curve[order]
    # Small median-like smoothing without adding a SciPy dependency.
    smooth = curve.copy()
    if len(curve) >= 3:
        smooth[1:-1] = .25 * curve[:-2] + .5 * curve[1:-1] + .25 * curve[2:]
    if float(np.max(curve)) > 1.15:
        warnings.append("低频归一化有波动，可能受纸张反光、曝光或裁切影响")
    if float(np.max(modulation)) < .03:
        warnings.append("星标对比度较低，结果只适合相对比较")
    mtf50 = _crossing(frequencies, smooth, .5)
    mtf20 = _crossing(frequencies, smooth, .2)
    mtf10 = _crossing(frequencies, smooth, .1)
    thresholds = [value for value in (mtf50, mtf20, mtf10) if value is not None]
    if any(b < a for a, b in zip(thresholds, thresholds[1:])):
        warnings.append('曲线交点顺序异常，无法可靠提取 MTF50/20/10；请检查分隔带、对焦与反光')
        mtf50 = mtf20 = mtf10 = None
    if mtf50 is None:
        warnings.append("曲线未在有效频率范围内降到 MTF50")
    if mtf10 is None:
        warnings.append("曲线未在有效频率范围内降到 MTF10")
    return {
        "label": label,
        "valid": bool(mtf50 is not None or mtf20 is not None),
        "center_x": float(cx),
        "center_y": float(cy),
        "radius_px": float(radius),
        "cycles": cycles,
        "baseline_modulation": baseline,
        "mtf50_cpp": mtf50,
        "mtf20_cpp": mtf20,
        "mtf10_cpp": mtf10,
        "frequencies_cpp": frequencies.tolist(),
        "mtf": smooth.tolist(),
        "warnings": warnings,
    }


def _project_point(matrix: np.ndarray | None, point: tuple[float, float]):
    if matrix is None:
        return point
    value = cv2.perspectiveTransform(
        np.asarray([[point]], dtype=np.float32), np.linalg.inv(matrix)
    )[0, 0]
    return float(value[0]), float(value[1])


def _draw_overlay(frame: np.ndarray, result: dict) -> np.ndarray:
    overlay = frame.copy()
    display_names = {"中央": "Center", "右上": "Upper-right", "左下": "Lower-left"}
    for star in result["stars"]:
        polygon = np.round(star["overlay_polygon"]).astype(np.int32).reshape(-1, 1, 2)
        color = (40, 190, 40) if star["valid"] else (0, 120, 255)
        cv2.polylines(overlay, [polygon], True, color, 3, cv2.LINE_AA)
        cx, cy = map(int, np.round(star["overlay_center"]))
        value = star.get("mtf50_cpp")
        name = display_names.get(star['label'], f'Star {star.get("index", "")}')
        text = f'{name}  MTF50 '
        text += "N/A" if value is None else f"{value:.4f} c/p"
        cv2.putText(overlay, text, (max(5, cx - 130), max(25, cy - int(star["overlay_radius"]) - 8)),
                    cv2.FONT_HERSHEY_SIMPLEX, .65, color, 2, cv2.LINE_AA)
        cv2.circle(overlay, (cx, cy), 5, color, -1, cv2.LINE_AA)
    return overlay


def analyze_siemens_frame(frame: np.ndarray, encoding: str = "sRGB") -> dict:
    """Detect actual star positions and boundaries, then measure one snapshot."""
    started = time.perf_counter()
    if encoding not in ("sRGB", "linear"):
        raise ValueError("亮度编码必须为 sRGB 或 linear")
    # Find the chart in the captured image, then resample in linear light so
    # perspective correction itself does not reduce measured contrast.
    encoded_rectified, matrix, card_detected, quad = rectify_chart(frame)
    if encoding == "sRGB":
        linear_frame = _srgb_to_linear(frame)
        if matrix is None:
            rectified = linear_frame
        else:
            rectified = cv2.warpPerspective(
                linear_frame, matrix,
                (encoded_rectified.shape[1], encoded_rectified.shape[0]),
                flags=cv2.INTER_LINEAR)
        source_gray = _linear_gray(linear_frame)
    else:
        rectified = encoded_rectified
        source_gray = _gray(frame)
    detections = detect_siemens_stars(_gray(encoded_rectified))
    stars: list[dict] = []
    for detection in detections:
        center = tuple(detection['center'])
        axes = detection['axes']
        ellipse = (center, tuple(axes), detection['angle'])
        local_matrix, radius, origin = _ellipse_normalizer(ellipse)
        source_matrix = local_matrix @ (matrix if matrix is not None else np.eye(3))
        # Combine card and local ellipse transforms, so the measured pixels
        # undergo one interpolation from the original linear-light snapshot.
        patch = cv2.warpPerspective(source_gray, source_matrix,
                                    (int(origin * 2 + 1), int(origin * 2 + 1)))
        try:
            measured = measure_star(patch, (origin, origin), radius,
                                    label=detection['label'],
                                    source_transform=source_matrix)
        except ValueError as exc:
            measured = {
                "label": detection['label'], "valid": False, "cycles": None,
                "baseline_modulation": 0., "mtf50_cpp": None,
                "mtf20_cpp": None, "mtf10_cpp": None,
                "frequencies_cpp": [], "mtf": [], "warnings": [str(exc)],
            }
        measured.update(center_x=float(center[0]), center_y=float(center[1]),
                        radius_px=float(radius), ellipse_axes_px=list(axes),
                        ellipse_angle_deg=detection['angle'], index=detection['index'],
                        detection_score=detection['detection_score'],
                        detection_support=detection['support'])
        if detection['split_origin']:
            measured['warnings'].append('辐条汇聚点存在偏移或分隔带，曲线可能受图卡结构或残余畸变影响')
        measured["card_rectified"] = bool(card_detected)
        overlay_center = _project_point(matrix, center)
        angles = np.linspace(0, 2 * np.pi, 128, dtype=np.float32)
        circle = np.column_stack((origin + radius * np.cos(angles),
                                  origin + radius * np.sin(angles))).astype(np.float32)
        projected = cv2.perspectiveTransform(circle[None, :, :],
                                              np.linalg.inv(source_matrix))[0]
        measured["overlay_center"] = overlay_center
        measured["overlay_polygon"] = projected.tolist()
        measured["overlay_radius"] = float(np.mean(np.linalg.norm(projected - np.asarray(overlay_center), axis=1)))
        stars.append(measured)
    if not stars:
        raise ValueError("未检测到完整西门子星；请让星标更大、更清晰并完整入镜，避免反光。不会按固定位置生成结果。")
    result = {
        "engine": "built-in Siemens star fundamental MTF",
        "method": "angular fundamental modulation",
        "detection_method": "radial edge convergence and fitted star boundary",
        "chart_type": "bar-modulated Siemens star",
        "encoding": encoding,
        "units": "cycles/pixel in source frame (ring-average under card perspective)",
        "card_rectified": bool(card_detected),
        "card_quad": quad.tolist() if quad is not None else None,
        "stars": stars,
        "analysis_ms": (time.perf_counter() - started) * 1000.,
        "warnings": [
            "方波西门子星按基波调制度归一化；结果适合同条件相对比较",
            "正式标准 MTF 建议使用已标定的正弦星或斜边图卡",
        ],
    }
    result["overlay"] = _draw_overlay(frame, result)
    result["rectified"] = (_linear_to_srgb(rectified) if encoding == "sRGB"
                           else np.clip(rectified, 0, 255).astype(np.uint8))
    return result


def export_siemens_measurement(path, result: dict, frame: np.ndarray):
    """Write a self-contained ZIP containing numeric data and review images."""
    rows = []
    for star in result.get("stars", []):
        rows.append({
            "label": star.get("label", ""),
            "valid": star.get("valid", False),
            "center_x": star.get("center_x", ""),
            "center_y": star.get("center_y", ""),
            "radius_px": star.get("radius_px", ""),
            "cycles": star.get("cycles", ""),
            "baseline_modulation": star.get("baseline_modulation", ""),
            "mtf50_cpp": star.get("mtf50_cpp", ""),
            "mtf20_cpp": star.get("mtf20_cpp", ""),
            "mtf10_cpp": star.get("mtf10_cpp", ""),
            "warnings": "；".join(star.get("warnings", [])),
        })
    table = []
    if rows:
        import io
        output = io.StringIO(newline="")
        writer = csv.DictWriter(output, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
        table.append(output.getvalue().encode("utf-8-sig"))
    curve_rows = []
    for star in result.get("stars", []):
        for frequency, mtf in zip(star.get("frequencies_cpp", []), star.get("mtf", [])):
            curve_rows.append({"label": star.get("label", ""),
                               "frequency_cpp": frequency, "mtf": mtf})
    curve_table = None
    if curve_rows:
        import io
        output = io.StringIO(newline="")
        writer = csv.DictWriter(output, fieldnames=("label", "frequency_cpp", "mtf"))
        writer.writeheader()
        writer.writerows(curve_rows)
        curve_table = output.getvalue().encode("utf-8-sig")
    json_result = {k: v for k, v in result.items()
                   if k not in ("overlay", "rectified")}
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("measurement.json",
                         json.dumps(json_result, ensure_ascii=False, indent=2))
        if table:
            archive.writestr("siemens_stars.csv", table[0])
        if curve_table:
            archive.writestr("siemens_curves.csv", curve_table)
        archive.writestr("frame.png", cv2.imencode(".png", frame)[1].tobytes())
        if result.get("overlay") is not None:
            archive.writestr("overlay.png", cv2.imencode(".png", result["overlay"])[1].tobytes())
        if result.get("rectified") is not None:
            archive.writestr("rectified.png", cv2.imencode(".png", result["rectified"])[1].tobytes())
