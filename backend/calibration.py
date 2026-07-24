import logging
import math
from typing import Optional

import cv2
import numpy as np

from models import BoardCalibration

# Reason-tagged (not per-photo — this app has no stable photo id outside a game session,
# and score-dartboard's standalone endpoint has none at all) so a failure *rate per reason*
# is countable from logs alone, per Plan.md Phase 0: turns "geometric mode isn't helping"
# from a vibe into a measurable number.
logger = logging.getLogger(__name__)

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


def resize_for_analysis(image_bytes: bytes) -> tuple[bytes, float]:
    """Downscale to MAX_DIMENSION on the long edge if needed, so calibration and Claude's tip
    coordinates are always computed against the exact same image. Always re-encodes as JPEG
    (even when no resize was needed) so the caller can rely on a fixed, known content type
    instead of tracking whether resizing actually happened.

    Returns (resized_bytes, scale) where scale = resized_size / original_size (<=1.0) — callers
    that need to map a coordinate from this resized image back to the original upload (e.g. to
    crop a higher-detail region for a follow-up precision pass) divide by this scale rather than
    re-decoding both images to compare dimensions themselves."""
    image = _decode(image_bytes)
    if image is None:
        return image_bytes, 1.0
    height, width = image.shape[:2]
    scale = min(1.0, MAX_DIMENSION / max(height, width))
    if scale < 1:
        image = cv2.resize(image, (round(width * scale), round(height * scale)), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 92])
    return (buf.tobytes(), scale) if ok else (image_bytes, 1.0)


# Target square size (px) a precision-zoom crop is resized to before being sent back to Claude —
# see crop_around_point(). Comfortably under MAX_DIMENSION (so Claude never re-resizes it out
# from under us, same reasoning as MAX_DIMENSION itself) while being large enough that a tip
# occupies a much bigger fraction of the frame than it did in the full board photo.
ZOOM_TARGET_SIZE = 640

# Half-width of a precision-zoom crop, as a fraction of the calibrated double-ring outer radius
# — deliberately a fraction of the board's own detected size rather than a fixed pixel constant,
# so it scales with however large/small the board happens to appear in a given photo's framing.
# Generous enough to comfortably contain the true tip given ~5-15px of first-pass coordinate
# noise, tight enough that the tip still fills a meaningful fraction of the zoomed crop.
ZOOM_CROP_RADIUS_FRACTION = 0.08


def crop_around_point(
    original_bytes: bytes, orig_x: float, orig_y: float, radius_px: float
) -> Optional[tuple[bytes, float, float, float]]:
    """Crop a square region of `original_bytes` (the pre-resize upload — see resize_for_analysis)
    centered at (orig_x, orig_y), clamped to image bounds, then upscale it to ZOOM_TARGET_SIZE for
    a follow-up, higher-precision Claude tip call. This is the mechanism that actually recovers
    detail: the full-photo pass only ever sees the image downscaled to MAX_DIMENSION, so a crop
    of the untouched original around a rough coordinate has real extra pixels to offer, not just
    a bigger-looking copy of the same information.

    Returns (jpeg_bytes, crop_left, crop_top, crop_scale) — a tip_x/tip_y Claude reports WITHIN
    the returned crop maps back to original-image coordinates via
    `crop_left + tip_x / crop_scale`, `crop_top + tip_y / crop_scale`. Returns None if the
    original bytes can't be decoded (caller should keep the pre-zoom coordinate rather than fail
    the whole turn over a refinement step)."""
    image = _decode(original_bytes)
    if image is None:
        return None
    height, width = image.shape[:2]
    left = int(max(0, min(width - 1, orig_x - radius_px)))
    top = int(max(0, min(height - 1, orig_y - radius_px)))
    right = int(max(left + 1, min(width, orig_x + radius_px)))
    bottom = int(max(top + 1, min(height, orig_y + radius_px)))
    crop = image[top:bottom, left:right]
    crop_h, crop_w = crop.shape[:2]
    crop_scale = ZOOM_TARGET_SIZE / max(crop_h, crop_w)
    resized = cv2.resize(crop, (round(crop_w * crop_scale), round(crop_h * crop_scale)), interpolation=cv2.INTER_CUBIC)
    ok, buf = cv2.imencode(".jpg", resized, [cv2.IMWRITE_JPEG_QUALITY, 92])
    if not ok:
        return None
    return buf.tobytes(), float(left), float(top), crop_scale


def _enclosing_circle(contour) -> tuple[float, float, float]:
    (x, y), r = cv2.minEnclosingCircle(contour)
    return x, y, r


# Below this minor/major axis ratio (1.0 = perfect circle), a photo is flagged as tilted
# enough to be worth a UI warning (Plan.md Phase 2a-lite). Provisional — not tuned against
# real photos yet, same status as the HSV thresholds above. This only *detects* tilt for a
# "try a straighter shot" hint; it deliberately does NOT attempt to correct/rectify the
# perspective (that's Phase 2a-full, explicitly deferred until eval data shows 2a-lite's
# warning isn't enough — see Plan.md).
TILT_WARNING_ASPECT_RATIO_THRESHOLD = 0.85


def _ellipse_tilt_ratio(contour) -> float:
    """Minor/major axis ratio of an ellipse fit to the board's outer (double-ring) contour —
    1.0 means the contour reads as a circle (camera square-on to the board); lower values mean
    more perspective foreshortening. Returns 1.0 (i.e. "no tilt signal") if the contour has too
    few points for cv2.fitEllipse (needs >=5) rather than guessing."""
    if len(contour) < 5:
        return 1.0
    (_, _), (axis_a, axis_b), _ = cv2.fitEllipse(contour)
    major, minor = max(axis_a, axis_b), min(axis_a, axis_b)
    return minor / major if major > 0 else 1.0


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
        logger.warning("calibrate_board: failed to decode image bytes")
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
        logger.warning("calibrate_board: no ring-colored contours found at all")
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
        logger.warning(
            "calibrate_board: only %d top-level ring contour(s) found, need >=3 (double/triple/bull)",
            len(top_level),
        )
        return None

    annuli = [item for item in top_level if hierarchy[item[0]][2] != -1]
    if len(annuli) < 2:
        logger.warning(
            "calibrate_board: only %d contour(s) with a hole found, need >=2 for double+triple rings",
            len(annuli),
        )
        return None
    annuli.sort(key=lambda item: _enclosing_circle(item[1])[2], reverse=True)
    double_idx, double_cnt = annuli[0]
    triple_idx, triple_cnt = annuli[1]

    double_x, double_y, double_outer_r = _enclosing_circle(double_cnt)
    triple_x, triple_y, triple_outer_r = _enclosing_circle(triple_cnt)
    if triple_outer_r >= double_outer_r:
        logger.warning(
            "calibrate_board: second-largest annulus (r=%.1f) isn't smaller than the largest (r=%.1f) — "
            "ring identification unreliable",
            triple_outer_r,
            double_outer_r,
        )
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
        logger.warning("calibrate_board: could not resolve a bull-disc contour near the established center")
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
        logger.warning(
            "calibrate_board: resolved radii out of expected order "
            "(inner_bull=%.1f outer_bull=%.1f triple_inner=%.1f triple_outer=%.1f double_inner=%.1f double_outer=%.1f)",
            inner_bull_r,
            outer_bull_r,
            triple_inner_r,
            triple_outer_r,
            double_inner_r,
            double_outer_r,
        )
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
        tilt_ratio=_ellipse_tilt_ratio(double_cnt),
    )
