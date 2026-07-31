from typing import Optional

from models import BestRound, PlayerReport, RoundResult

# The quadrant a segment belongs to is a fixed lookup table — a standard board has
# 20 segments of 18° each, and 90° / 18° = 5, so each compass quadrant is exactly 5
# consecutive segments in the board's standard clockwise order starting at 20. In
# legacy mode the segment number itself comes from Claude reading the printed digit
# (see scoring.SCORE_PROMPT), independent of photo rotation. In geometric mode
# (SCORING_MODE=geometric) the segment number is computed from
# atan2(tip - center) + cal.rotation_offset (see geometry.classify_segment(),
# boardref.derive_calibration()) — a per-photo value measured from the board's own reference
# points, not a fixed assumption — so the quadrant report there is downstream of that
# per-photo rotation measurement rather than independent of photo rotation the way it is
# under legacy.
QUADRANT_SEGMENTS = {
    "NE": [20, 1, 18, 4, 13],
    "SE": [6, 10, 15, 2, 17],
    "SW": [3, 19, 7, 16, 8],
    "NW": [11, 14, 9, 12, 5],
}
SEGMENT_TO_QUADRANT = {seg: quad for quad, segs in QUADRANT_SEGMENTS.items() for seg in segs}

# Mirrors frontend/src/utils.js's QUADRANT_LABELS — kept lowercase here since these are
# interpolated mid-sentence in build_style_summary() rather than shown as standalone labels.
QUADRANT_LABELS = {
    "NE": "top-right",
    "SE": "bottom-right",
    "SW": "bottom-left",
    "NW": "top-left",
}

# Canonical order for ring_breakdown — always populated with all six keys (see
# build_player_report) so two players' breakdowns line up for comparison even when one of
# them never hit a given ring type, rather than only listing rings that actually occurred.
RING_TYPES = ["single", "double", "triple", "outer_bull", "inner_bull", "missed"]

# Human-readable phrasing per ring type, for the style_summary sentence — "missed" is
# deliberately excluded since favorite_ring only considers scoring rings.
RING_STYLE_LABELS = {
    "single": "reliable single hits",
    "double": "double-ring precision",
    "triple": "high-risk triple shots",
    "outer_bull": "the outer bull",
    "inner_bull": "bullseye strikes",
}


def build_style_summary(
    accuracy_rate: float,
    favorite_ring: Optional[str],
    favorite_quadrant: Optional[str],
) -> str:
    parts = [f"{accuracy_rate}% of darts landed in a scoring area"]
    if favorite_ring:
        parts.append(f"most often as {RING_STYLE_LABELS[favorite_ring]}")
    if favorite_quadrant:
        parts.append(f"favoring the {QUADRANT_LABELS[favorite_quadrant]} of the board")
    return ", ".join(parts) + "."


def build_player_report(name: str, rounds: list[RoundResult]) -> PlayerReport:
    darts = [dart for round_result in rounds for dart in round_result.darts]

    ring_breakdown = {ring: 0 for ring in RING_TYPES}
    quadrant_breakdown: dict[str, int] = {}
    segment_counts: dict[int, int] = {}
    bullseye_count = 0

    for dart in darts:
        ring_breakdown[dart.ring] = ring_breakdown.get(dart.ring, 0) + 1
        if dart.ring == "missed":
            # Plan.md Phase 1.9 — a miss still carries a segment number (whichever
            # wedge it landed just outside of), but it never scored there, so it
            # shouldn't vote for a favorite segment/quadrant.
            continue
        try:
            segment = int(dart.segment)
        except (TypeError, ValueError):
            bullseye_count += 1
            continue
        segment_counts[segment] = segment_counts.get(segment, 0) + 1
        quadrant = SEGMENT_TO_QUADRANT.get(segment)
        if quadrant:
            quadrant_breakdown[quadrant] = quadrant_breakdown.get(quadrant, 0) + 1

    total_darts = len(darts)
    total_score = sum(dart.score for dart in darts)
    favorite_segment = max(segment_counts, key=segment_counts.get) if segment_counts else None
    favorite_quadrant = max(quadrant_breakdown, key=quadrant_breakdown.get) if quadrant_breakdown else None

    scored_darts = total_darts - ring_breakdown["missed"]
    accuracy_rate = round(scored_darts / total_darts * 100, 1) if total_darts else 0.0

    scoring_ring_counts = {ring: count for ring, count in ring_breakdown.items() if ring != "missed" and count > 0}
    favorite_ring = max(scoring_ring_counts, key=scoring_ring_counts.get) if scoring_ring_counts else None

    best_round = None
    if rounds:
        top_round = max(rounds, key=lambda r: r.score)
        best_round = BestRound(round=top_round.round, score=top_round.score)

    return PlayerReport(
        name=name,
        total_darts=total_darts,
        total_score=total_score,
        average_score=round(total_score / total_darts, 1) if total_darts else 0.0,
        ring_breakdown=ring_breakdown,
        quadrant_breakdown=quadrant_breakdown,
        bullseye_count=bullseye_count,
        favorite_segment=favorite_segment,
        favorite_quadrant=favorite_quadrant,
        accuracy_rate=accuracy_rate,
        favorite_ring=favorite_ring,
        best_round=best_round,
        style_summary=build_style_summary(accuracy_rate, favorite_ring, favorite_quadrant),
    )
