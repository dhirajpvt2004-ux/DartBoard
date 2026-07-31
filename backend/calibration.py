from typing import Optional

import cv2
import numpy as np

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
# Plan.md Phase 1.5 — 0.08 (roughly 13mm on a 170mm-radius board) is too small for the dominant
# tip-localization error mode: flight-centroid substitution, where the reported point sits
# 30-50mm behind the true tip along the barrel axis. When that error exceeds the crop radius,
# the true tip isn't in the crop at all, and the old ZOOM_TIP_PROMPT's "report the one closest
# to the center" instruction guaranteed Claude reported the flight — the only feature actually
# present — with confident-looking ensemble agreement on the wrong point. Raised to 0.20 so the
# crop reliably contains both the flight and the true entry point; the crop is upscaled to
# ZOOM_TARGET_SIZE regardless, so containing the answer beats magnifying the wrong region.
ZOOM_CROP_RADIUS_FRACTION = 0.20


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

