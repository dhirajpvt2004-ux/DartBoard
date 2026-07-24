import base64
import logging
import math
import os
import statistics
from typing import Optional

import anthropic
from dotenv import load_dotenv

import geometry
from calibration import (
    TILT_WARNING_ASPECT_RATIO_THRESHOLD,
    ZOOM_CROP_RADIUS_FRACTION,
    calibrate_board,
    crop_around_point,
    resize_for_analysis,
)
from models import AnalyzedDart, LegacyScoreResult, ScoreResult, TipDetectionResult, ZoomedTip

logger = logging.getLogger(__name__)

# Loaded here (not just in main.py) so the Anthropic client below always sees
# ANTHROPIC_API_KEY regardless of import order — main.py imports this module before
# calling load_dotenv() itself, and anthropic.Anthropic() reads the env var once at
# construction time, not lazily per-request.
load_dotenv()

client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY from env automatically

# "legacy" (default) asks Claude to judge ring/segment/score directly, same as always.
# "geometric" asks Claude only for each dart's tip pixel coordinates + segment, then computes
# ring/score deterministically via geometry.classify_ring() against a per-photo HSV-calibrated
# grid (calibration.py) — see PLAN_geometric_scoring (Rev 2). Not validated against real sample
# photos yet (none exist in this repo); this flag exists so it can be tried live without
# committing to it as the default. Falls back to legacy per-photo if calibration fails.
SCORING_MODE = os.getenv("SCORING_MODE", "legacy")

SCORE_PROMPT = """You are analyzing a photograph of a standard dartboard with darts stuck in it.

Only count darts that are actually visible, sticking in the board — do not invent darts that
aren't there, and ignore anything in the background (people, walls, posters, furniture, or any
other object) that isn't the dartboard itself.

The board may be photographed at a slight angle or rotation. Read each dart's position from the
printed segment numbers on the board (1-20) rather than assuming a fixed orientation — the
printed numbers are the source of truth regardless of how the photo is rotated or tilted.

Score every dart by where its metal TIP pierces the board — never by the angle of its shaft or
flight (feathers). A dart's shaft and flight often visually lean across a neighboring segment or
ring even though the tip itself landed elsewhere; always trace each dart down to the tip before
assigning its segment or ring. When two or more darts are stuck close together, identify each
dart's tip individually — do not merge two nearby darts into one, and do not let one dart's
shaft or flight obscure another dart's tip underneath or behind it.

For every visible dart, determine:
- segment: the number it landed in (1-20), or "bullseye" if it's in the center circle
- ring: exactly one of "single", "double", "triple", "outer_bull", "inner_bull", or "missed"
    - "single" = the large single-color (black or white) wedge areas
    - the thin colored (red/green) ring nearer the edge of the board is "double" — on a
      regulation board this ring sits at roughly 95-100% of the distance from the center to the
      board's outer edge
    - the thin colored (red/green) ring nearer the center (just outside the bullseye) is
      "triple" — it sits at roughly 58-63% of the distance from the center to the board's outer
      edge, noticeably closer in than the double ring
    - "outer_bull" = the outer bullseye ring (usually green); "inner_bull" = the inner bullseye
      circle (usually red)
    - "missed" = stuck in the board but outside all scoring wedges (e.g. in the wire or backing)
- score: the point value (double = 2x segment, triple = 3x segment, outer_bull = 25,
  inner_bull = 50, missed = 0)
- confidence: your own honest certainty in this dart's segment and ring reading —
    - "high" if the tip's location is visually unambiguous
    - "medium" if the tip is partially occluded, blurry, or close to a ring boundary, but you
      still have a clear best guess
    - "low" if the tip is heavily occluded by another dart, badly blurred, or genuinely sitting
      right on a ring boundary
  A human reviews every dart afterward, so flag real uncertainty honestly rather than defaulting
  to "high" — this is what tells the reviewer which darts need a closer look, so it is only
  useful if it's accurate.

Base every judgment strictly on what's visible in the image. If a dart's exact ring or segment is
genuinely hard to tell, give your single best estimate from the clearest visual evidence available
— never leave a visible dart out of the results. A human reviews and corrects every value
afterward, so a reasonable best guess is always more useful than an omission.

Call the record_dartboard_score tool with every dart you observe."""

CLAUDE_MODEL = "claude-opus-4-8"

# Thinking never actually activates alongside a forced tool_choice (verified empirically —
# no thinking block is produced even on prompts engineered to require multi-step reasoning),
# so it's intentionally omitted here rather than added as dead weight. `effort` is the one
# quality lever that still applies under a forced tool_choice, so it's set to the ceiling: a
# human reviews every reading anyway, but a wrong read is still a wasted photo and a re-shoot.
SCORE_OUTPUT_CONFIG = {"effort": "max"}

SCORE_TOOL = {
    "name": "record_dartboard_score",
    "description": "Records every dart detected on the dartboard photo.",
    # LegacyScoreResult, not ScoreResult — see its docstring. Using ScoreResult here would
    # expose tip_x/tip_y/near_boundary as fillable properties and Claude would volunteer
    # coordinate guesses even though the legacy prompt never asks it to reason about pixels.
    "input_schema": LegacyScoreResult.model_json_schema(),
}

# Ring AND segment are both dropped from what Claude is asked for in geometric mode — both are
# computed deterministically (geometry.classify_ring()/classify_segment()) from the tip
# coordinate instead. Originally this prompt still asked Claude for segment (keeping Rev 2's
# assumption that segment reading was Claude's reliable strength), but testing against a real
# photo disproved that: Claude's own segment guesses were wrong on 3 of 4 non-bullseye darts,
# while angle-based classification using the SAME tip coordinates got all 4 right. Tip location
# is the one thing Claude is asked to do now — it's the one thing that tested as reliable.
GEOMETRIC_SCORE_PROMPT = """You are analyzing a photograph of a standard dartboard with darts stuck in it.

Only count darts that are actually visible, sticking in the board — do not invent darts that
aren't there, and ignore anything in the background (people, walls, posters, furniture, or any
other object) that isn't the dartboard itself.

Locate every dart's metal TIP — never its shaft or flight (feathers). A dart's shaft and flight
often visually lean across a neighboring wedge or ring even though the tip itself landed
elsewhere; always trace each dart down to the tip before reporting its position. When two or
more darts are stuck close together, identify each dart's tip individually — do not merge two
nearby darts into one, and do not let one dart's shaft or flight obscure another dart's tip
underneath or behind it.

For every visible dart, determine:
- tip_x, tip_y: the approximate pixel coordinates of the dart's TIP in this image, measured
  from the top-left corner (x increases rightward, y increases downward). Give your best
  estimate in whole pixels based on the image as shown to you.
- confidence: your own honest certainty in this dart's tip-location reading —
    - "high" if the tip's location is visually unambiguous
    - "medium" if the tip is partially occluded, blurry, or hard to pinpoint exactly, but you
      still have a clear best guess
    - "low" if the tip is heavily occluded by another dart or badly blurred
  A human reviews every dart afterward, so flag real uncertainty honestly rather than defaulting
  to "high" — this is what tells the reviewer which darts need a closer look, so it is only
  useful if it's accurate.

Base every judgment strictly on what's visible in the image. If a dart's exact tip position is
genuinely hard to tell, give your single best estimate from the clearest visual evidence
available — never leave a visible dart out of the results. A human reviews and corrects every
value afterward, so a reasonable best guess is always more useful than an omission.

Call the record_dart_tips tool with every dart you observe."""

TIP_TOOL = {
    "name": "record_dart_tips",
    "description": "Records the tip pixel coordinates and segment of every dart detected on the dartboard photo.",
    "input_schema": TipDetectionResult.model_json_schema(),
}

# How many independent zoom-crop calls are made per uncertain dart before taking the median —
# odd number so there's always an unambiguous middle value, no tie-breaking needed. This is the
# main cost/latency knob for the precision-refinement pass below: each call is cheap (a small
# single-dart crop, not the full board), but it's still `ZOOM_ENSEMBLE_CALLS` extra round trips
# per flagged dart. Turn it down (to 1, skipping ensembling entirely) if latency matters more
# than squeezing out the last bit of coordinate noise for a given deployment.
ZOOM_ENSEMBLE_CALLS = 3

# If the ensemble's individual crop-local readings disagree by more than this many pixels (in
# the fixed ZOOM_TARGET_SIZE crop frame, so comparable across photos regardless of original
# resolution), the dart stays flagged near_boundary even if the median coordinate's recomputed
# ring/segment lands cleanly away from any boundary — persistent disagreement after zooming in
# is itself a signal the tip is genuinely hard to pin down, not something the median should paper
# over silently.
ZOOM_DISAGREEMENT_PX = 20.0

ZOOM_TIP_PROMPT = """This is a zoomed-in crop of a dartboard photo, centered on one dart's tip
that was already roughly located in an earlier pass over the full photo. Locate that SAME dart's
tip as precisely as possible within this crop.

If more than one dart tip is visible in this crop, report the one closest to the center of the
image — that's the dart this crop was made for.

tip_x, tip_y: precise pixel coordinates of that dart's metal tip within THIS cropped image,
measured from the top-left corner of the crop (x increases rightward, y increases downward).

Call the record_zoomed_tip tool with your answer."""

ZOOM_TIP_TOOL = {
    "name": "record_zoomed_tip",
    "description": "Records the precise tip pixel coordinates of the one dart this zoomed crop was made for.",
    "input_schema": ZoomedTip.model_json_schema(),
}


def _call_claude(prompt: str, tool: dict, image_bytes: bytes, content_type: str | None):
    image_b64 = base64.standard_b64encode(image_bytes).decode("utf-8")
    response = client.messages.create(
        model=CLAUDE_MODEL,
        max_tokens=1536,
        output_config=SCORE_OUTPUT_CONFIG,
        tools=[tool],
        tool_choice={"type": "tool", "name": tool["name"]},
        messages=[
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": content_type or "image/jpeg",
                            "data": image_b64,
                        },
                    },
                ],
            }
        ],
    )
    tool_use_block = next(block for block in response.content if block.type == "tool_use")
    return tool_use_block.input


def _analyze_dartboard_photo_legacy(image_bytes: bytes, content_type: str | None) -> ScoreResult:
    raw = _call_claude(SCORE_PROMPT, SCORE_TOOL, image_bytes, content_type)
    legacy_result = LegacyScoreResult.model_validate(raw)
    darts = [AnalyzedDart(**dart.model_dump()) for dart in legacy_result.darts]
    return ScoreResult(darts=darts, total_score=legacy_result.total_score)


def _classify_tip(x: float, y: float, cal) -> tuple[str, int | str]:
    ring = geometry.classify_ring(x, y, cal)
    # Angle is meaningless at the bullseye — segment there is always "bullseye", not a numbered
    # wedge, regardless of what classify_segment()'s angle math would return.
    segment = "bullseye" if ring in ("inner_bull", "outer_bull") else geometry.classify_segment(x, y, cal)
    return ring, segment


def _refine_tip(
    original_bytes: bytes, resized_x: float, resized_y: float, scale: float, cal
) -> Optional[tuple[float, float, bool]]:
    """Second, higher-detail look at one dart's tip — crops a small region of the ORIGINAL
    (pre-resize) upload around the first pass's coordinate, upscales it, and asks Claude to
    relocate the same tip within that crop `ZOOM_ENSEMBLE_CALLS` times, taking the median. This
    is only worth the extra API calls for darts the first pass already flagged as uncertain (see
    caller) — see calibration.crop_around_point()'s docstring for why a crop of the untouched
    original recovers real detail rather than just re-asking the same question on the same image.

    Returns (refined_x, refined_y, still_disagreeing) in the SAME resized-image coordinate space
    as the rest of this module's geometry calls, or None if the crop/all zoom calls failed — the
    caller should keep the pre-refinement coordinate in that case rather than fail the turn.
    """
    radius_orig = (cal.double_outer_r * ZOOM_CROP_RADIUS_FRACTION) / scale
    crop_result = crop_around_point(original_bytes, resized_x / scale, resized_y / scale, radius_orig)
    if crop_result is None:
        logger.warning("_refine_tip: couldn't crop the original photo, keeping pre-refinement coordinate")
        return None
    crop_bytes, crop_left, crop_top, crop_scale = crop_result

    samples = []
    for _ in range(ZOOM_ENSEMBLE_CALLS):
        try:
            raw = _call_claude(ZOOM_TIP_PROMPT, ZOOM_TIP_TOOL, crop_bytes, "image/jpeg")
            zoomed = ZoomedTip.model_validate(raw)
            samples.append((zoomed.tip_x, zoomed.tip_y))
        except Exception:
            logger.warning("_refine_tip: one zoom-ensemble call failed, continuing with fewer samples", exc_info=True)
    if not samples:
        return None

    median_x = statistics.median(s[0] for s in samples)
    median_y = statistics.median(s[1] for s in samples)
    spread_px = max(math.hypot(sx - median_x, sy - median_y) for sx, sy in samples)

    refined_orig_x = crop_left + median_x / crop_scale
    refined_orig_y = crop_top + median_y / crop_scale
    return refined_orig_x * scale, refined_orig_y * scale, spread_px > ZOOM_DISAGREEMENT_PX


def _analyze_dartboard_photo_geometric(image_bytes: bytes, content_type: str | None) -> ScoreResult:
    # Keep the untouched upload around for _refine_tip()'s crops — the resized copy below is
    # what calibration and the first tip-detection pass use (they must agree with each other,
    # see resize_for_analysis()'s docstring), but a refinement crop wants the original detail.
    original_bytes = image_bytes
    resized_bytes, scale = resize_for_analysis(image_bytes)
    content_type = "image/jpeg"

    cal = calibrate_board(resized_bytes)
    if cal is None:
        # Couldn't confidently resolve the ring pattern in this photo (bad lighting, motion
        # blur, heavy occlusion) — fall back rather than block scoring on this turn.
        return _analyze_dartboard_photo_legacy(resized_bytes, content_type)

    raw = _call_claude(GEOMETRIC_SCORE_PROMPT, TIP_TOOL, resized_bytes, content_type)
    tips = TipDetectionResult.model_validate(raw)

    # Detection only (Plan.md Phase 2a-lite) — no perspective correction is attempted, this
    # just tells the human the photo itself is a bad candidate for the geometric path's
    # circle-based ring math before they spend time correcting a possibly-off read.
    warnings = []
    if cal.tilt_ratio < TILT_WARNING_ASPECT_RATIO_THRESHOLD:
        warnings.append(
            "This photo looks tilted relative to the board — for a more reliable read, "
            "try taking the next photo straight-on."
        )

    darts = []
    total_score = 0
    for tip in tips.darts:
        tip_x, tip_y = tip.tip_x, tip.tip_y
        ring, segment = _classify_tip(tip_x, tip_y, cal)
        near_boundary = geometry.is_near_boundary(tip_x, tip_y, cal)
        zoom_refined = False

        # Either uncertainty signal — geometry-computed (near_boundary) or Claude's own
        # self-reported confidence — earns a second, higher-detail look before being finalized.
        # An unambiguous "high"-confidence tip nowhere near a boundary doesn't need it: the extra
        # API calls should go where they can actually change the answer.
        if near_boundary or tip.confidence != "high":
            refined = _refine_tip(original_bytes, tip_x, tip_y, scale, cal)
            if refined is not None:
                tip_x, tip_y, still_disagreeing = refined
                ring, segment = _classify_tip(tip_x, tip_y, cal)
                near_boundary = geometry.is_near_boundary(tip_x, tip_y, cal) or still_disagreeing
                zoom_refined = True

        score = geometry.compute_score(segment, ring)
        total_score += score
        darts.append(
            AnalyzedDart(
                segment=segment,
                ring=ring,
                score=score,
                confidence=tip.confidence,
                tip_x=tip_x,
                tip_y=tip_y,
                near_boundary=near_boundary,
                zoom_refined=zoom_refined,
            )
        )
    return ScoreResult(darts=darts, total_score=total_score, warnings=warnings)


def analyze_dartboard_photo(image_bytes: bytes, content_type: str | None) -> ScoreResult:
    if SCORING_MODE == "geometric":
        return _analyze_dartboard_photo_geometric(image_bytes, content_type)
    return _analyze_dartboard_photo_legacy(image_bytes, content_type)
