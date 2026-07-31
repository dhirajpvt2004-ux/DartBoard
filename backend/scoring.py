import base64
import logging
import math
import os
import statistics
from typing import Optional

import anthropic
from dotenv import load_dotenv

import boardref
import geometry
from calibration import ZOOM_CROP_RADIUS_FRACTION, crop_around_point, resize_for_analysis
from models import AnalyzedDart, BoardAndTips, LegacyScoreResult, ScoreResult, ZoomedTip

logger = logging.getLogger(__name__)

# Plan.md Phase 0.2 — before Phase 3 replaced HSV calibration with Claude-reported board
# reference points (see boardref.py), this also tracked how often geometric mode's calibration
# fell back to legacy. That path no longer exists (boardref.derive_calibration() never fails —
# see its docstring), so "geometric_ok" now just counts every geometric-mode call.
# Exposed at GET /api/debug/scoring-stats. Process-local (resets on restart), which is fine for
# the purpose: a running tally for a dev/eval session, not a durable metric store.
MODE_COUNTS = {"geometric_ok": 0, "legacy": 0}

# Loaded here (not just in main.py) so the Anthropic client below always sees
# ANTHROPIC_API_KEY regardless of import order — main.py imports this module before
# calling load_dotenv() itself, and anthropic.Anthropic() reads the env var once at
# construction time, not lazily per-request.
load_dotenv()

client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY from env automatically

# "legacy" (default) asks Claude to judge ring/segment/score directly, same as always.
# "geometric" asks Claude only for each dart's tip pixel coordinates, then computes
# ring/score deterministically via geometry.classify_ring() against a per-photo HSV-calibrated
# grid (calibration.py) — see PLAN_geometric_scoring (Rev 2). Not validated against real sample
# photos yet (none exist in this repo); this flag exists so it can be tried live without
# committing to it as the default. Falls back to legacy per-photo if calibration fails.
SCORING_MODE = os.getenv("SCORING_MODE", "legacy")

SCORE_PROMPT = """You are analyzing a photograph of a standard dartboard with darts stuck in it.

Only count darts that are actually visible, sticking in the board — do not invent darts that
aren't there, and ignore anything in the background (people, walls, posters, furniture, or any
other object) that isn't the dartboard itself.

The board may be photographed at a slight angle or rotation. Determine a dart's segment by
which wedge its entry point sits in, bounded by the wire lines radiating from the center — then
confirm that wedge fans out toward the printed number you expect. Do not simply pick the printed
number nearest the dart: a dart near the center can be closest to one number while its entry
point sits in a different wedge.

Score every dart by where its metal TIP enters the board surface — never by the angle of its
shaft or flight (feathers). The tip itself is buried in the board and is never directly visible,
so you must infer the entry point. Use this procedure, in strict order of preference:
1. SHAFT TRACE (most accurate): if the metal shaft is visible as a bar between the flight and
   the board surface, follow the shaft's axis to where it meets the board.
2. SHADOW BASE: if the dart points toward the camera and the shaft is foreshortened to almost
   nothing, find where the dart's drop shadow converges with the dart on the board surface.
3. AXIS EXTRAPOLATION (last resort): if neither the shaft nor a shadow is usable, extrapolate
   the flight's long axis toward the board and use the far endpoint of that axis.
Never assign a segment or ring from the flight's position directly — the flight sits well behind
the true entry point along the dart's axis. When two or more darts are stuck close together,
identify each dart's tip individually — do not merge two nearby darts into one, and do not let
one dart's shaft or flight obscure another dart's tip underneath or behind it.

For every visible dart, determine:
- segment: the number it landed in (1-20), or "bullseye" if it's in the center circle
- ring: exactly one of "single", "double", "triple", "outer_bull", "inner_bull", or "missed"
    - "single" = the large single-color (black or white) wedge areas
    - the thin colored (red/green) band nearest the board's outer edge is "double"; the thin
      colored band nearer the center, just outside the bullseye, is "triple". Decide which band
      a dart is in by looking at the band immediately next to its entry point — is the entry
      point sitting on that colored band, just inside it, or just outside it? Do not estimate
      the dart's distance from the bullseye as a fraction of the board radius; the board is
      photographed at an angle and that fraction is unreliable.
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
#
# Plan.md Phase 2.1 — the previous version of this prompt told Claude *which point matters*
# ("locate the tip") without giving it a *procedure for finding it*. The tip is buried in the
# board and never directly visible in any photo, so with no method Claude falls back on the
# flight centroid: a biased estimator displaced 30-50mm behind the true entry point along the
# dart's axis (see calibration.ZOOM_CROP_RADIUS_FRACTION's Phase 1.5 note — the exact failure
# mode that showed up in the crop-radius bug). This version gives an explicit, ranked procedure
# (shaft trace > shadow base > axis extrapolation) and asks which one Claude actually used, so
# "extrapolated" — the least reliable of the three — is itself a machine-readable uncertainty
# signal, not just a hope that "confidence" self-reporting alone catches it.
#
# Plan.md Phase 3.2 — also asks for board reference points (bull center + 4 edge labels), used
# by boardref.derive_calibration() to replace calibration.py's deleted HSV/contour detection.
# This costs zero additional API calls (same call that already returns tips) and asks for
# exactly the two things a calibration needs — center and rotation — that holistic vision
# reported reliably throughout this project's testing, unlike ring/segment judgment.
GEOMETRIC_SCORE_PROMPT = """You are analyzing a photograph of a standard dartboard with darts stuck in it.

Ignore everything that is not the dartboard: people, walls, posters, furniture, wall
decorations, other darts lying loose. Report only darts currently stuck in the board or its
surrounding backing.

===== PART 1: BOARD REFERENCE POINTS =====

Report all five of these. They are used to calibrate the board's geometry, so approximate
answers are still useful — never omit one.

- bull_x, bull_y: the center of the small concentric bullseye assembly (a red disc inside a
  green ring). This is the highest-contrast feature on the board. If a dart occludes part of
  it, estimate the center of the full circle.

- label_20, label_6, label_3, label_11: the center of each of these four printed numbers on
  the board face, as {"x": ..., "y": ...}. On a standard board these four sit at the top,
  right, bottom, and left of the number ring (in that clockwise order). Report the center of
  the printed glyph(s), not the wedge it labels. If a number is partly occluded or cut off by
  the frame edge, estimate where its center would be.

===== PART 2: DART TIPS =====

For each dart, report the pixel coordinate where its metal tip ENTERS the board surface. The
tip itself is buried in the board and is never directly visible, so you must infer the entry
point. Use this procedure, in strict order of preference:

METHOD 1 — SHAFT TRACE (most accurate; use whenever possible).
If the metal shaft is visible as a bar between the flight and the board surface, follow the
shaft's axis to the point where it meets the board and report that intersection.

METHOD 2 — SHADOW BASE.
If the dart points toward the camera and the shaft is foreshortened to almost nothing, look
for the dart's drop shadow on the board surface. The shadow and the dart converge at the entry
point. Report where they meet.

METHOD 3 — AXIS EXTRAPOLATION (last resort).
If neither the shaft nor a shadow is usable, extrapolate the flight's long axis toward the
board and report the far endpoint of that axis.

NEVER report the center of the flight. The flight sits 30-50mm behind the tip along the dart's
axis, so its position in the image is displaced away from the true entry point — far enough to
change the score by a factor of two or three. If you find yourself about to report a coordinate
that lands on colored plastic rather than on the board surface, you are reporting the flight.
Re-read the methods above.

When darts are clustered, resolve each entry point separately. A dart's shaft or flight
crossing in front of another dart does not move that dart's entry point. Report darts that
landed outside the scoring area too — an entry point on the numbers ring or the backing is
still a valid coordinate.

For each dart, report:
- tip_x, tip_y: the pixel coordinates of the dart's entry point in this image, measured from
  the top-left corner (x increases rightward, y increases downward). Give your best estimate
  in whole pixels based on the image as shown to you.
- method: "shaft", "shadow", or "extrapolated" — which of the three methods above you actually
  used for this dart.
- confidence: your own honest certainty in this dart's tip-location reading —
    - "high" only if method was "shaft" or "shadow" and the entry point was directly visible
    - "medium" if you had to estimate slightly, or the tip is partially occluded or blurry
    - "low" if method was "extrapolated", or the tip is heavily occluded by another dart or
      badly blurred
  A human reviews every dart afterward, so flag real uncertainty honestly rather than defaulting
  to "high" — this is what tells the reviewer which darts need a closer look, so it is only
  useful if it's accurate.

Base every judgment strictly on what's visible in the image. If a dart's exact tip position is
genuinely hard to tell, give your single best estimate from the clearest visual evidence
available — never leave a visible dart out of the results. A human reviews and corrects every
value afterward, so a reasonable best guess is always more useful than an omission.

Call the record_board_and_tips tool with all reference points and every dart."""

BOARD_AND_TIPS_TOOL = {
    "name": "record_board_and_tips",
    "description": "Records the board's reference points (bull center and 4 edge labels) and the tip pixel coordinates of every dart detected on the dartboard photo.",
    "input_schema": BoardAndTips.model_json_schema(),
}

# How many independent zoom-crop calls are made per uncertain dart before taking the median —
# odd number so there's always an unambiguous middle value, no tie-breaking needed. This is the
# main cost/latency knob for the precision-refinement pass below: each call is cheap (a small
# single-dart crop, not the full board), but it's still `ZOOM_ENSEMBLE_CALLS` extra round trips
# per flagged dart. Turn it down (to 1, skipping ensembling entirely) if latency matters more
# than squeezing out the last bit of coordinate noise for a given deployment.
ZOOM_ENSEMBLE_CALLS = 3

# Plan.md Phase 1.4 — minimum surviving samples before trusting the ensemble median. With
# fewer than this, a spread_px computed over the tiny surviving set (e.g. 0.0 over a single
# sample) can't be distinguished from genuine 3-way agreement, so a turn where most calls
# errored out could otherwise produce output identical to real consensus.
MIN_ZOOM_SAMPLES = 2

# If the ensemble's individual crop-local readings disagree by more than this many pixels (in
# the fixed ZOOM_TARGET_SIZE crop frame, so comparable across photos regardless of original
# resolution), the dart stays flagged near_boundary even if the median coordinate's recomputed
# ring/segment lands cleanly away from any boundary — persistent disagreement after zooming in
# is itself a signal the tip is genuinely hard to pin down, not something the median should paper
# over silently.
ZOOM_DISAGREEMENT_PX = 20.0

# Plan.md Phase 2.2 — dropped the old "report the one closest to the center" instruction (see
# ZOOM_CROP_RADIUS_FRACTION's Phase 1.5 note): that instruction is circular when the crop center
# is itself the first pass's possibly-wrong estimate, and it's exactly what let a first-pass
# flight-centroid error "win" the ensemble instead of getting corrected. Repeats the shaft/shadow
# procedure since this call has no memory of the first prompt.
ZOOM_TIP_PROMPT = """This is a zoomed-in crop of a dartboard photo. One dart's entry point is
somewhere in this crop — it was roughly located in an earlier pass over the full photo, but
that first estimate may be off by a significant distance, so do not assume the correct answer
is at the center of this crop.

Locate the point where that dart's metal tip ENTERS the board surface, as precisely as this
crop allows.

The tip is buried in the board and not directly visible. Find it by:
1. Following the metal shaft's axis to where it meets the board surface, or
2. Finding where the dart's drop shadow converges with the dart itself.

Do NOT report the center of the colored plastic flight. The flight sits well behind the entry
point along the dart's axis. If your coordinate lands on plastic rather than on the board
surface, it is wrong.

If more than one dart is visible in this crop, report the one whose shaft geometry is most
fully visible within the crop.

tip_x, tip_y: pixel coordinates within THIS cropped image, measured from its top-left corner
(x increases rightward, y increases downward).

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
    darts = []
    for dart in legacy_result.darts:
        data = dart.model_dump()
        # Plan.md Phase 1.2 — geometry.compute_score() is deterministic given (segment, ring),
        # same as geometric mode already does; legacy mode used to pass Claude's own arithmetic
        # through unverified. Recompute and log any mismatch instead of silently trusting it.
        recomputed = geometry.compute_score(data["segment"], data["ring"])
        if recomputed != data["score"]:
            logger.warning(
                "legacy: Claude reported score=%s for segment=%s ring=%s, recomputed=%s — using recomputed",
                data["score"], data["segment"], data["ring"], recomputed,
            )
        data["score"] = recomputed
        darts.append(AnalyzedDart(**data))
    return ScoreResult(darts=darts, total_score=sum(d.score for d in darts))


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
    if len(samples) < MIN_ZOOM_SAMPLES:
        # Plan.md Phase 1.4 — with fewer than MIN_ZOOM_SAMPLES survivors, a bare median (and a
        # single-sample spread_px of 0.0) can't distinguish "genuine agreement" from "most of
        # the ensemble errored out and one call happened to succeed." Discard the refinement
        # rather than let that look like consensus.
        logger.warning(
            "_refine_tip: only %d/%d zoom samples survived, discarding refinement",
            len(samples), ZOOM_ENSEMBLE_CALLS,
        )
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

    # Plan.md Phase 3 — calibration no longer comes from HSV/contour detection on the photo
    # (calibration.calibrate_board(), deleted); it's derived from board reference points Claude
    # reports in the same call as the dart tips (boardref.derive_calibration()). This never
    # returns None — an inconsistent set of reference points is recorded in
    # cal.approximated instead (see below), so the fallback-to-legacy path this used to need is
    # gone entirely.
    raw = _call_claude(GEOMETRIC_SCORE_PROMPT, BOARD_AND_TIPS_TOOL, resized_bytes, content_type)
    parsed = BoardAndTips.model_validate(raw)
    cal = boardref.derive_calibration(parsed.board)
    tips = parsed.darts

    warnings = []
    if "rotation_consistency" in cal.approximated:
        warnings.append(
            "This photo's board reference points look inconsistent — for a more reliable "
            "read, try taking the next photo straight-on with all four edge numbers visible."
        )

    darts = []
    total_score = 0
    for tip in tips:
        tip_x, tip_y = tip.tip_x, tip.tip_y
        ring, segment = _classify_tip(tip_x, tip_y, cal)
        # Plan.md Phase 1.3/3.3 — a suspect calibration (see boardref.derive_calibration()'s
        # `approximated` list, e.g. an inconsistent label layout) means every ring/segment call
        # in this turn is suspect, not just tips that happen to land near a boundary
        # geometrically.
        near_boundary = geometry.is_near_boundary(tip_x, tip_y, cal) or bool(cal.approximated)
        zoom_refined = False

        # Any uncertainty signal — geometry-computed (near_boundary), Claude's own self-reported
        # confidence, or method == "extrapolated" (Plan.md Phase 2.1 — the least reliable of the
        # three tip-finding methods, a direct signal on its own regardless of what confidence
        # says) — earns a second, higher-detail look before being finalized. An unambiguous
        # "high"-confidence shaft/shadow read nowhere near a boundary doesn't need it: the extra
        # API calls should go where they can actually change the answer.
        if near_boundary or tip.confidence != "high" or tip.method == "extrapolated":
            orig_x, orig_y = tip_x, tip_y
            refined = _refine_tip(original_bytes, tip_x, tip_y, scale, cal)
            if refined is not None:
                tip_x, tip_y, still_disagreeing = refined
                ring, segment = _classify_tip(tip_x, tip_y, cal)
                # Re-OR bool(cal.approximated) here too — otherwise a dart that got refined
                # loses the "guessed ring boundary" force from the initial near_boundary
                # computation above (caught via a live eval run: with an approximated radius,
                # only 4/5 darts stayed flagged instead of 5/5).
                near_boundary = geometry.is_near_boundary(tip_x, tip_y, cal) or still_disagreeing or bool(cal.approximated)
                zoom_refined = True

                # Plan.md Phase 1.6 — a large first-pass-to-refined displacement is direct
                # evidence the first pass was unreliable, and it's free to compute. This is
                # what would have caught the flight-centroid-substitution failure mode (1.5)
                # even without the crop-radius fix, by surfacing it for review instead of
                # silently trusting whichever estimate the median landed on.
                jump_px = math.hypot(tip_x - orig_x, tip_y - orig_y)
                if jump_px > cal.double_outer_r * 0.05:
                    near_boundary = True
                    logger.warning(
                        "large refinement jump: dart moved %.1fpx (%.1f%% of double_outer_r) "
                        "after zoom refinement — flagging for review",
                        jump_px,
                        jump_px / cal.double_outer_r * 100,
                    )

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
    MODE_COUNTS["geometric_ok"] += 1
    logger.info("scoring mode tally: %s", MODE_COUNTS)
    return ScoreResult(darts=darts, total_score=total_score, warnings=warnings)


def analyze_dartboard_photo(image_bytes: bytes, content_type: str | None) -> ScoreResult:
    if SCORING_MODE == "geometric":
        return _analyze_dartboard_photo_geometric(image_bytes, content_type)
    MODE_COUNTS["legacy"] += 1
    logger.info("scoring mode tally: %s", MODE_COUNTS)
    return _analyze_dartboard_photo_legacy(image_bytes, content_type)
