import math

from models import BoardCalibration

# How close (as a fraction of the relevant boundary radius) a tip can be to a ring boundary
# before it's flagged for manual review regardless of Claude's self-reported confidence — this
# is exactly the situation where a small tip-coordinate error would flip a triple/double read
# into a single, or vice versa.
NEAR_BOUNDARY_TOLERANCE = 0.03

# A pure percentage shrinks below real coordinate noise for the two smallest-radius boundaries
# (inner_bull_r/outer_bull_r): documented call-to-call tip noise is ~5-15px regardless of which
# ring a tip lands near (the noise doesn't scale down just because the bull is small), but 3% of
# a small bull radius can be under 2px — tighter than the noise itself, which silently
# under-flags borderline bullseye hits at exactly the highest-value ring (inner_bull = 50 pts).
# This floor guarantees the tolerance band is never narrower than the noise it exists to catch.
NEAR_BOUNDARY_MIN_PX = 8.0

# Clockwise segment order starting at top-dead-center (segment 20, straight up). Confirmed
# against a real photo (see project memory) that segment reading — not just ring — was
# actually the dominant error source: Claude's own segment guesses were wrong on 3 of 4
# non-bullseye darts on a real test photo, while angle-based classification using this table
# against the same (accurate) tip coordinates got all 4 right with zero rotation tuning. Only
# validated on one photo taken close to straight-on (board not visibly tilted/rotated) —
# ROTATION_OFFSET=0 assumes the photo is reasonably upright; a meaningfully rotated/tilted
# photo could still need a nonzero offset or a different approach entirely. Not yet re-tested
# against a rotated photo.
SEGMENT_ORDER = [20, 1, 18, 4, 13, 6, 10, 15, 2, 17, 3, 19, 7, 16, 8, 11, 14, 9, 12, 5]
ROTATION_OFFSET = 0.0


def classify_segment(x: float, y: float, cal: BoardCalibration) -> int:
    dx, dy = x - cal.cx, y - cal.cy
    angle = (math.degrees(math.atan2(dx, -dy)) - ROTATION_OFFSET) % 360
    index = int(angle // 18) % 20
    return SEGMENT_ORDER[index]


# How close (in degrees) a tip's angle can be to a wedge (segment) boundary before flagging
# for review — confirmed necessary against a real photo: 3 of 4 non-bullseye darts sat within
# 0.3-2.4° of the 18°-wide wedge boundary, and normal call-to-call tip-coordinate noise
# (~5-15px) was enough to flip the computed segment across that line. This isn't a coordinate
# bug — those darts were genuinely thrown close to a wedge edge — so it's flagged for human
# review rather than silently trusted either way, same philosophy as NEAR_BOUNDARY_TOLERANCE.
SEGMENT_BOUNDARY_TOLERANCE_DEGREES = 3.0


def _is_near_segment_boundary(x: float, y: float, cal: BoardCalibration) -> bool:
    dx, dy = x - cal.cx, y - cal.cy
    angle = (math.degrees(math.atan2(dx, -dy)) - ROTATION_OFFSET) % 360
    dist_to_boundary = min(angle % 18, 18 - (angle % 18))
    return dist_to_boundary <= SEGMENT_BOUNDARY_TOLERANCE_DEGREES


def classify_ring(x: float, y: float, cal: BoardCalibration) -> str:
    """Ring classification is a pure function of distance from center — no angle needed.
    Segment (which needs angle) stays Claude's job; see scoring.py."""
    dist = math.hypot(x - cal.cx, y - cal.cy)
    if dist <= cal.inner_bull_r:
        return "inner_bull"
    if dist <= cal.outer_bull_r:
        return "outer_bull"
    if dist <= cal.triple_inner_r:
        return "single"
    if dist <= cal.triple_outer_r:
        return "triple"
    if dist <= cal.double_inner_r:
        return "single"
    if dist <= cal.double_outer_r:
        return "double"
    return "missed"


def is_near_boundary(x: float, y: float, cal: BoardCalibration) -> bool:
    """True if the tip is close to either a ring (radial) or segment (angular) boundary —
    both are cases where small coordinate noise can flip the computed result, so both are
    surfaced under one flag for the human reviewer rather than as separate signals."""
    dist = math.hypot(x - cal.cx, y - cal.cy)
    ring_boundaries = [
        cal.inner_bull_r,
        cal.outer_bull_r,
        cal.triple_inner_r,
        cal.triple_outer_r,
        cal.double_inner_r,
        cal.double_outer_r,
    ]
    near_ring_boundary = any(abs(dist - b) <= max(b * NEAR_BOUNDARY_TOLERANCE, NEAR_BOUNDARY_MIN_PX) for b in ring_boundaries)
    return near_ring_boundary or (dist > cal.outer_bull_r and _is_near_segment_boundary(x, y, cal))


def compute_score(segment: int | str, ring: str) -> int:
    """Mirrors frontend/src/utils.js's computeScore() — keep both in sync if this changes."""
    if ring == "missed":
        return 0
    if ring == "outer_bull":
        return 25
    if ring == "inner_bull":
        return 50
    try:
        seg_num = int(segment)
    except (TypeError, ValueError):
        seg_num = 0
    multiplier = 2 if ring == "double" else 3 if ring == "triple" else 1
    return seg_num * multiplier
