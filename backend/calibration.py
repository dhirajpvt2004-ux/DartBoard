import math
from typing import Optional

import cv2
import numpy as np

from models import BoardCalibration

# HSV thresholds for the red/green ring paint (double ring, triple ring, and the two bull
# circles). These are reasonable starting points, NOT tuned against real photos yet — expect
# to adjust against actual camera/lighting conditions (indoor bulb vs. daylight vs. flash all
# shift hue/saturation). Red wraps around hue 0/180 in OpenCV's HSV, hence two ranges.
RED_LOW1 = np.array([0, 70, 50])
RED_HIGH1 = np.array([10, 255, 255])
RED_LOW2 = np.array([170, 70, 50])
RED_HIGH2 = np.array([180, 255, 255])
GREEN_LOW = np.array([40, 40, 40])
GREEN_HIGH = np.array([85, 255, 255])

# Filters camera noise / small false-positive blobs (stray colored objects in the background),
# not real ring arcs — real ring contours are always much larger than this in a normal photo.
MIN_CONTOUR_AREA = 200

_MORPH_KERNEL = np.ones((7, 7), np.uint8)

# Anthropic's Messages API resizes images internally if the long edge exceeds ~1568px — so a
# tip pixel coordinate Claude reports is relative to whatever resolution it actually processed,
# not necessarily the original file. If calibration ran on the full-resolution original while
# Claude silently saw a downscaled copy, every distance-from-center computed afterward would be
# wrong (this was caught for real: a genuine dartboard photo produced tip coordinates that
# landed nowhere near their true position once compared against full-res calibration). Resizing
# ourselves to this same threshold *before* both calibration and the tip-detection call
# guarantees both operate on the identical pixel grid, since Claude won't resize further.
MAX_DIMENSION = 1568


def _decode(image_bytes: bytes) -> Optional[np.ndarray]:
    arr = np.frombuffer(image_bytes, dtype=np.uint8)
    return cv2.imdecode(arr, cv2.IMREAD_COLOR)


def resize_for_analysis(image_bytes: bytes) -> bytes:
    """Downscale to MAX_DIMENSION on the long edge if needed, so calibration and Claude's tip
    coordinates are always computed against the exact same image. Always re-encodes as JPEG
    (even when no resize was needed) so the caller can rely on a fixed, known content type
    instead of tracking whether resizing actually happened."""
    image = _decode(image_bytes)
    if image is None:
        return image_bytes
    height, width = image.shape[:2]
    scale = min(1.0, MAX_DIMENSION / max(height, width))
    if scale < 1:
        image = cv2.resize(image, (round(width * scale), round(height * scale)), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 92])
    return buf.tobytes() if ok else image_bytes


def _enclosing_circle(contour) -> tuple[float, float, float]:
    (x, y), r = cv2.minEnclosingCircle(contour)
    return x, y, r


def calibrate_board(image_bytes: bytes) -> Optional[BoardCalibration]:
    """Computed fresh per photo (no baseline/session state) by detecting the double/triple
    ring bands and bull circles directly via HSV color, rather than assuming a fixed spec
    ratio from the board's outer physical edge — see PLAN_geometric_scoring (Rev 2), Phase 1.

    Returns None if the ring pattern can't be confidently resolved (bad lighting, motion blur,
    heavy dart occlusion) — callers should fall back to the legacy full-judgment prompt for
    that photo rather than block scoring on a failed calibration.
    """
    image = _decode(image_bytes)
    if image is None:
        return None

    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    red_mask = cv2.inRange(hsv, RED_LOW1, RED_HIGH1) | cv2.inRange(hsv, RED_LOW2, RED_HIGH2)
    green_mask = cv2.inRange(hsv, GREEN_LOW, GREEN_HIGH)
    ring_mask = red_mask | green_mask

    # Bridges the thin wire gaps between adjacent red/green wedges, and small occlusions from
    # dart shafts, so each ring reads as one solid shape instead of many small arc fragments.
    ring_mask = cv2.morphologyEx(ring_mask, cv2.MORPH_CLOSE, _MORPH_KERNEL, iterations=2)

    contours, hierarchy = cv2.findContours(ring_mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    if hierarchy is None:
        return None
    hierarchy = hierarchy[0]

    # RETR_CCOMP gives a 2-level hierarchy: top-level (outer) boundaries, and their holes (if
    # any) as children. In a real photo, background clutter (wall decorations, other colored
    # objects) reliably produces a long tail of small top-level contours alongside the 3 real
    # ring shapes — so picking "the 3 smallest by radius" is wrong; real photos have plenty of
    # noise blobs smaller than the actual bull disc. Instead: the double and triple ring outer
    # boundaries are unmistakable as the two LARGEST top-level contours by radius (each spans a
    # large fraction of the board; nothing else in a normal photo comes close) and both must
    # have a hole (their inner boundary) — establish the board center from those two first,
    # then find the bull disc as whatever remaining contour sits closest to that center, not by
    # radius alone.
    top_level = [
        (i, cnt)
        for i, cnt in enumerate(contours)
        if hierarchy[i][3] == -1 and cv2.contourArea(cnt) >= MIN_CONTOUR_AREA
    ]
    if len(top_level) < 3:
        return None

    annuli = [item for item in top_level if hierarchy[item[0]][2] != -1]
    if len(annuli) < 2:
        return None
    annuli.sort(key=lambda item: _enclosing_circle(item[1])[2], reverse=True)
    double_idx, double_cnt = annuli[0]
    triple_idx, triple_cnt = annuli[1]

    double_x, double_y, double_outer_r = _enclosing_circle(double_cnt)
    triple_x, triple_y, triple_outer_r = _enclosing_circle(triple_cnt)
    if triple_outer_r >= double_outer_r:
        return None
    bull_x, bull_y = (double_x + triple_x) / 2, (double_y + triple_y) / 2

    # Bull disc: whatever remaining top-level contour (no hole, not one of the two annuli
    # above) sits closest to the established center and is meaningfully smaller than the
    # triple ring — filters out background noise even if it happens to be a similar size.
    bull_candidates = [item for item in top_level if item[0] not in (double_idx, triple_idx)]
    outer_bull_r = None
    best_dist = None
    for _, cnt in bull_candidates:
        x, y, r = _enclosing_circle(cnt)
        if r >= triple_outer_r * 0.5:
            continue
        dist = math.hypot(x - bull_x, y - bull_y)
        if dist < triple_outer_r * 0.5 and (best_dist is None or dist < best_dist):
            best_dist = dist
            outer_bull_r = r
    if outer_bull_r is None:
        return None

    def hole_radius(parent_idx: int, fallback: float) -> float:
        # Take the LARGEST child contour by radius, not just the first one — dart flights
        # (bright orange plastic) fall inside the red HSV range too, so a ring's hole often
        # contains extra small noise fragments alongside the true inner boundary.
        child_idx = hierarchy[parent_idx][2]
        best_r = None
        while child_idx != -1:
            _, _, r = _enclosing_circle(contours[child_idx])
            if best_r is None or r > best_r:
                best_r = r
            child_idx = hierarchy[child_idx][0]  # next sibling
        return best_r if best_r is not None else fallback

    triple_inner_r = hole_radius(triple_idx, fallback=outer_bull_r)
    double_inner_r = hole_radius(double_idx, fallback=triple_outer_r)

    # inner_bull is the solid red-only disc at the center — the combined red|green mask can't
    # distinguish it from outer_bull (both included), so it's measured separately against a
    # red-only mask, taking the smallest red blob concentric with the bull center found above.
    red_only = cv2.morphologyEx(red_mask, cv2.MORPH_CLOSE, _MORPH_KERNEL, iterations=2)
    red_contours, _ = cv2.findContours(red_only, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    inner_bull_r = outer_bull_r * 0.5  # sane fallback if red-only detection comes up empty
    best_dist = None
    for cnt in red_contours:
        if cv2.contourArea(cnt) < MIN_CONTOUR_AREA / 4:
            continue
        x, y, r = _enclosing_circle(cnt)
        if r >= outer_bull_r:
            continue
        dist = math.hypot(x - bull_x, y - bull_y)
        if dist < outer_bull_r * 0.3 and (best_dist is None or dist < best_dist):
            best_dist = dist
            inner_bull_r = r

    if not (inner_bull_r < outer_bull_r < triple_inner_r < triple_outer_r < double_inner_r < double_outer_r):
        # Radii out of expected order — untrustworthy fit, don't hand back bad calibration.
        return None

    return BoardCalibration(
        cx=bull_x,
        cy=bull_y,
        inner_bull_r=inner_bull_r,
        outer_bull_r=outer_bull_r,
        triple_inner_r=triple_inner_r,
        triple_outer_r=triple_outer_r,
        double_inner_r=double_inner_r,
        double_outer_r=double_outer_r,
    )
