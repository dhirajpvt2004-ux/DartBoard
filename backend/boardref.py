import logging
import math

import geometry
from models import BoardCalibration, BoardReference

logger = logging.getLogger(__name__)

# Plan.md Phase 3.4 — the physical TD500 paper/sisal board this app has been photographed
# against throughout (see CLAUDE.md and project memory, 2026-07-31). Two independent
# measurements were averaged rather than picking one: a hand ruler reading of this specific
# board, and the official WDF/regulation dartboard spec (170mm double-outer;
# 162/107/99/15.9/6.35mm for the other five) — the two were already close (e.g. triple-outer
# ratio matched to 3 decimal places), with the biggest gap on the bull radii, where a ruler is
# easiest to misjudge by a millimeter or two. The ruler numbers alone were separately
# cross-checked against a direct pixel measurement of the actual triple-ring band in
# evals/photos/typical/photo1.jpg (measured ~20-25px wide at this photo's scale, matching what
# these ratios predict, while the deleted HSV calibration had measured that same band at 65px —
# a wrong-contour detection error these ratios exposed), so there's real photo-specific
# verification behind this, not just spec-sheet trust.
#
# Averaged radius from board center, mm (ruler reading, official spec):
#   double outer = (167, 170) -> 168.5   double inner = (158, 162) -> 160.0
#   triple outer = (105, 107) -> 106.0   triple inner = ( 96,  99) ->  97.5
#   outer bull   = ( 18, 15.9) -> 16.95   inner bull   = (  7, 6.35) ->  6.675
DOUBLE_INNER_RATIO = 160.0 / 168.5
TRIPLE_OUTER_RATIO = 106.0 / 168.5
TRIPLE_INNER_RATIO = 97.5 / 168.5
OUTER_BULL_RATIO = 16.95 / 168.5
INNER_BULL_RATIO = 6.675 / 168.5

# Printed-number center radius / double-ring outer radius. Unlike the five ratios above, this
# one wasn't hand-measured with a ruler (the user didn't have a way to measure to the center of
# a printed digit) — it's derived from evals/photos/typical/photo1.jpg's own pixel geometry
# instead: a ratio of two radii on the SAME photo is scale-independent, so no physical
# measurement is actually needed for it. Measured as (distance from bull center to the "20"
# label's glyph center) / (double_outer_r), both in that photo's resize_for_analysis() pixel
# space: 432.6 / 368.8 = 1.173. Slightly less certain than the other five ratios (single-photo,
# hand-cropped pixel estimate rather than a ruler) — revisit with a ruler measurement (bull
# center to the middle of a printed number) if segment classification ever looks systematically
# off near the number ring.
LABEL_R_RATIO = 1.173

# Plan.md Phase 3.3 — on a true (non-tilted, non-misread) board, the four labels sit at fixed
# angular offsets from label_20. On this board's standard clockwise layout starting at 20 (see
# geometry.SEGMENT_ORDER), 6 is 5 wedges (90°) clockwise of 20, 3 is 10 wedges (180°) clockwise
# of 20, and 11 is 15 wedges (270°) clockwise of 20 — equivalently, label_3 sits ~180° from
# label_20, and label_11 sits ~180° from label_6, matching the plan's framing of the check. A
# deviation beyond this tolerance means a mislabeled point or a badly tilted photo, not a
# trustworthy calibration.
ROTATION_CONSISTENCY_TOLERANCE_DEGREES = 8.0


def _angle_deg(cx: float, cy: float, x: float, y: float) -> float:
    """Angle in degrees, clockwise from straight up (0°), same convention as
    geometry.classify_segment()'s atan2(dx, -dy)."""
    return math.degrees(math.atan2(x - cx, -(y - cy))) % 360


def _angular_distance(a: float, b: float) -> float:
    """Smallest distance between two angles (degrees), wrapping correctly across 0°/360° —
    e.g. _angular_distance(359, 2) is 3, not 357. Works on raw (unwrapped) differences too,
    so callers can pass a - b directly without pre-normalizing into any particular range."""
    return abs((a - b + 180) % 360 - 180)


def derive_calibration(board: BoardReference) -> BoardCalibration:
    """Plan.md Phase 3.3 — derives a full BoardCalibration from Claude-reported reference
    points instead of HSV/contour detection (calibration.py's now-deleted calibrate_board()).

    Center = the bull coordinate directly (no averaged-circle-center bias). Rotation = measured
    from where label_20 actually sits relative to the bull, not assumed to be straight up in the
    image. Scale = the mean bull-to-label distance across all four labels. Unlike
    calibrate_board(), this never fails to produce a calibration — a bad/inconsistent set of
    reference points is instead recorded in the returned BoardCalibration.approximated list
    (see the cross-axis consistency check below), which forces near_boundary on every dart in
    the turn (see scoring.py) rather than blocking the turn or falling back to legacy.
    """
    cx, cy = board.bull_x, board.bull_y

    angle_20 = _angle_deg(cx, cy, board.label_20.x, board.label_20.y)
    angle_6 = _angle_deg(cx, cy, board.label_6.x, board.label_6.y)
    angle_3 = _angle_deg(cx, cy, board.label_3.x, board.label_3.y)
    angle_11 = _angle_deg(cx, cy, board.label_11.x, board.label_11.y)

    dev_6 = _angular_distance(angle_6 - angle_20, 90)
    dev_3 = _angular_distance(angle_3 - angle_20, 180)
    dev_11 = _angular_distance(angle_11 - angle_20, 270)
    max_deviation = max(dev_6, dev_3, dev_11)

    approximated: list[str] = []
    if max_deviation > ROTATION_CONSISTENCY_TOLERANCE_DEGREES:
        logger.warning(
            "derive_calibration: label positions %.1f° off the expected 90°/180°/270° "
            "spacing from label_20 (6=%.1f° 3=%.1f° 11=%.1f° off) — forcing near_boundary "
            "on every dart this turn",
            max_deviation, dev_6, dev_3, dev_11,
        )
        approximated.append("rotation_consistency")

    # Plan.md Phase 1.1's fix folded in here: segment 20's wedge is centered on label_20's own
    # angle, not offset from it, so the half-wedge shift is still needed on top of the measured
    # angle to land the wedge boundary in the right place.
    rotation_offset = (angle_20 + geometry.HALF_WEDGE_OFFSET) % 360

    label_r = sum(
        math.hypot(lx - cx, ly - cy)
        for lx, ly in (
            (board.label_20.x, board.label_20.y),
            (board.label_6.x, board.label_6.y),
            (board.label_3.x, board.label_3.y),
            (board.label_11.x, board.label_11.y),
        )
    ) / 4

    double_outer_r = label_r / LABEL_R_RATIO

    return BoardCalibration(
        cx=cx,
        cy=cy,
        inner_bull_r=double_outer_r * INNER_BULL_RATIO,
        outer_bull_r=double_outer_r * OUTER_BULL_RATIO,
        triple_inner_r=double_outer_r * TRIPLE_INNER_RATIO,
        triple_outer_r=double_outer_r * TRIPLE_OUTER_RATIO,
        double_inner_r=double_outer_r * DOUBLE_INNER_RATIO,
        double_outer_r=double_outer_r,
        rotation_offset=rotation_offset,
        approximated=approximated,
    )
