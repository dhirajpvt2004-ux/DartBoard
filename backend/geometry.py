import math

from models import BoardCalibration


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
# against the same (accurate) tip coordinates got all 4 right with zero rotation tuning.
#
# HALF_WEDGE_OFFSET = -9.0 (Plan.md Phase 1.1). classify_segment() computes
# index = int(angle // 18), and SEGMENT_ORDER[0] = 20 — with offset 0 that places
# segment 20's wedge at [0°, 18°) from top-dead-center, but on a real board 20 is
# *centered* on top-dead-center: its wedge spans [-9°, +9°). Offset 0 rotated the
# whole segment map by +9°, misclassifying any tip in the counter-clockwise half of
# its true wedge as the neighboring segment. Verified directly against this photo's
# ground truth (evals/ground_truth.json): with offset 0, 2 of 5 darts computed the
# wrong segment (9 instead of 12, 15 instead of 2); with offset -9.0, all 5 matched,
# and the total (130) matches the hand-verified score. `_is_near_segment_boundary()`
# below reads the same expression, so it's corrected by this same constant — under
# offset 0 it fired at wedge *centres* (angle % 18 ≈ 0 there), not at the wires,
# which is backwards from its intent.
#
# Plan.md Phase 3.3 — this used to be the full ROTATION_OFFSET applied against an assumed
# "segment 20 is straight up in the image" convention. Now cal.rotation_offset (computed in
# boardref.derive_calibration() from where label_20 actually sits relative to the bull, per
# photo) carries that assumption instead, folding this same -9.0 half-wedge correction on top
# of the measured angle. This constant is now just the half-wedge piece, kept as a named
# constant (rather than an inline -9.0 in boardref.py) so both places that need it can't drift
# apart.
SEGMENT_ORDER = [20, 1, 18, 4, 13, 6, 10, 15, 2, 17, 3, 19, 7, 16, 8, 11, 14, 9, 12, 5]
HALF_WEDGE_OFFSET = -9.0


def classify_segment(x: float, y: float, cal: BoardCalibration) -> int:
    dx, dy = x - cal.cx, y - cal.cy
    angle = (math.degrees(math.atan2(dx, -dy)) - cal.rotation_offset) % 360
    index = int(angle // 18) % 20
    return SEGMENT_ORDER[index]


# How close (in degrees) a tip's angle can be to a wedge (segment) boundary before flagging
# for review — small call-to-call tip-coordinate noise (~5-15px) can flip the computed segment
# across a wedge line for a dart genuinely thrown close to a wire, so it's flagged for human
# review rather than silently trusted either way, same philosophy as NEAR_BOUNDARY_TOLERANCE.
# (An earlier version of this comment claimed "3 of 4 non-bullseye darts sat within 0.3-2.4° of
# the wedge boundary" as evidence for this constant — that measurement was taken under the
# ROTATION_OFFSET=0 bug fixed above, where angle % 18 ≈ 0 fires at wedge *centres*, not wires.
# Those darts sat near centres, not boundaries; re-measure the real flag rate against
# ROTATION_OFFSET=-9.0 before drawing conclusions about how often this actually fires.)
SEGMENT_BOUNDARY_TOLERANCE_DEGREES = 3.0


def _is_near_segment_boundary(x: float, y: float, cal: BoardCalibration) -> bool:
    dx, dy = x - cal.cx, y - cal.cy
    angle = (math.degrees(math.atan2(dx, -dy)) - cal.rotation_offset) % 360
    dist_to_boundary = min(angle % 18, 18 - (angle % 18))
    return dist_to_boundary <= SEGMENT_BOUNDARY_TOLERANCE_DEGREES


def classify_ring(x: float, y: float, cal: BoardCalibration) -> str:
    """Ring classification is a pure function of distance from center — no angle needed."""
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
