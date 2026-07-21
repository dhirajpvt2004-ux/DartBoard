import base64
import os

import anthropic
from dotenv import load_dotenv

import geometry
from calibration import calibrate_board, resize_for_analysis
from models import AnalyzedDart, LegacyScoreResult, ScoreResult, TipDetectionResult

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


def _analyze_dartboard_photo_geometric(image_bytes: bytes, content_type: str | None) -> ScoreResult:
    # Resize once, up front, and use the resized bytes for BOTH calibration and the Claude
    # call below — otherwise Claude's tip coordinates and our calibrated radii would be
    # computed against different resolutions (see resize_for_analysis()'s docstring).
    image_bytes = resize_for_analysis(image_bytes)
    content_type = "image/jpeg"

    cal = calibrate_board(image_bytes)
    if cal is None:
        # Couldn't confidently resolve the ring pattern in this photo (bad lighting, motion
        # blur, heavy occlusion) — fall back rather than block scoring on this turn.
        return _analyze_dartboard_photo_legacy(image_bytes, content_type)

    raw = _call_claude(GEOMETRIC_SCORE_PROMPT, TIP_TOOL, image_bytes, content_type)
    tips = TipDetectionResult.model_validate(raw)

    darts = []
    total_score = 0
    for tip in tips.darts:
        ring = geometry.classify_ring(tip.tip_x, tip.tip_y, cal)
        # Angle is meaningless at the bullseye — segment there is always "bullseye", not a
        # numbered wedge, regardless of what classify_segment()'s angle math would return.
        segment = "bullseye" if ring in ("inner_bull", "outer_bull") else geometry.classify_segment(tip.tip_x, tip.tip_y, cal)
        score = geometry.compute_score(segment, ring)
        total_score += score
        darts.append(
            AnalyzedDart(
                segment=segment,
                ring=ring,
                score=score,
                confidence=tip.confidence,
                tip_x=tip.tip_x,
                tip_y=tip.tip_y,
                near_boundary=geometry.is_near_boundary(tip.tip_x, tip.tip_y, cal),
            )
        )
    return ScoreResult(darts=darts, total_score=total_score)


def analyze_dartboard_photo(image_bytes: bytes, content_type: str | None) -> ScoreResult:
    if SCORING_MODE == "geometric":
        return _analyze_dartboard_photo_geometric(image_bytes, content_type)
    return _analyze_dartboard_photo_legacy(image_bytes, content_type)
