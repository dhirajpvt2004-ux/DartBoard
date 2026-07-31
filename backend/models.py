from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

MIN_PLAYERS = 2
MAX_PLAYERS = 2
MIN_ROUNDS = 1
MAX_ROUNDS = 5
DEFAULT_ROUNDS = 3


class Dart(BaseModel):
    segment: int | str
    ring: str
    score: int


class AnalyzedDart(Dart):
    # Only meaningful on a fresh Claude reading — never persisted (confirm_round() only
    # writes segment/ring/score), so it doesn't appear on Dart itself, which is also used to
    # reconstruct rounds from SQLite (see get_round_darts()) where no confidence value exists.
    confidence: Literal["high", "medium", "low"]
    # Populated only in SCORING_MODE=geometric (see scoring.py) — the tip pixel coordinates
    # geometry.classify_ring() used to compute `ring`/`score` above, kept here purely for
    # frontend display/debugging. Never persisted, same transient boundary as `confidence`.
    tip_x: Optional[float] = None
    tip_y: Optional[float] = None
    # True if the tip's distance from center fell within geometry.NEAR_BOUNDARY_TOLERANCE of a
    # ring boundary — flagged independently of Claude's self-reported `confidence` because a
    # boundary-straddling tip is exactly the case where a small coordinate error flips
    # triple/double vs. single. Only ever set in geometric mode.
    near_boundary: Optional[bool] = None
    # True if this dart's tip coordinate went through the crop-and-zoom precision refinement
    # pass (see scoring.py's _refine_tip()) — i.e. the first-pass reading was uncertain enough
    # (near_boundary or non-"high" confidence) to warrant a second, higher-detail look. Debug/
    # transparency only, same transient status as tip_x/tip_y — never persisted.
    zoom_refined: Optional[bool] = None


class ScoreResult(BaseModel):
    darts: list[AnalyzedDart]
    total_score: int
    # Photo-level (not per-dart) advisories — currently only the geometric path's tilt check
    # populates this (see scoring.py), legacy mode always returns it empty. Kept as a general
    # string list rather than a dedicated bool field since it's meant for direct display in the
    # UI, and future photo-level checks (e.g. a rotation warning) can append to the same list.
    warnings: list[str] = Field(default_factory=list)


class LegacyAnalyzedDart(Dart):
    # Exact shape of what SCORE_TOOL asks Claude for in legacy mode — deliberately excludes
    # tip_x/tip_y/near_boundary. Those fields exist on AnalyzedDart for the geometric path's
    # API response shape, but if the *tool schema Claude is forced to fill* included them,
    # Claude would see them as available properties and volunteer pixel-coordinate guesses
    # even under the legacy prompt, which never asks it to reason about coordinates at all.
    confidence: Literal["high", "medium", "low"]


class LegacyScoreResult(BaseModel):
    # No total_score field (Plan.md Phase 1.2) — scoring.py recomputes each dart's score
    # (and the total) deterministically via geometry.compute_score() rather than trusting
    # Claude's arithmetic, so asking Claude for a number that gets thrown away would waste
    # tokens and invite a silent mismatch instead of a logged one.
    darts: list[LegacyAnalyzedDart]


class DetectedTip(BaseModel):
    # No segment field — Claude's own segment guesses were tested against a real photo and
    # were wrong on 3 of 4 non-bullseye darts, while angle-based classification (using these
    # same tip coordinates) got all 4 right (see geometry.classify_segment()). Segment is
    # computed geometrically now, same as ring — Claude is asked only for what it's actually
    # accurate at: locating the tip.
    tip_x: float
    tip_y: float
    # Which of GEOMETRIC_SCORE_PROMPT's three tip-finding methods Claude actually used
    # (Plan.md Phase 2.1) — a direct report of estimator quality, since the tip is never
    # directly visible (it's buried in the board) and has to be inferred. "extrapolated" is
    # the least reliable of the three (the flight's axis projected forward, rather than a
    # directly-observed shaft/shadow convergence point), so scoring.py treats it as an
    # automatic uncertainty trigger alongside near_boundary and non-"high" confidence.
    method: Literal["shaft", "shadow", "extrapolated"]
    confidence: Literal["high", "medium", "low"]


class LabelPoint(BaseModel):
    x: float
    y: float


class BoardReference(BaseModel):
    # Plan.md Phase 3.2 — replaces per-photo HSV/contour calibration (calibration.py's deleted
    # calibrate_board()) with reference points Claude already reports reliably: the bull center
    # and the four edge-of-number-ring labels at (nominally) top/right/bottom/left. See
    # boardref.derive_calibration() for how these become a BoardCalibration.
    bull_x: float
    bull_y: float
    label_20: LabelPoint
    label_6: LabelPoint
    label_3: LabelPoint
    label_11: LabelPoint


class BoardAndTips(BaseModel):
    board: BoardReference
    darts: list[DetectedTip]


class ZoomedTip(BaseModel):
    # Single-dart, crop-local precision follow-up to DetectedTip — see scoring.py's
    # ZOOM_TIP_PROMPT. No confidence/segment field: this call exists purely to sharpen a
    # coordinate the first pass already flagged as uncertain, not to re-judge anything else.
    tip_x: float
    tip_y: float


class BoardCalibration(BaseModel):
    cx: float
    cy: float
    inner_bull_r: float
    outer_bull_r: float
    triple_inner_r: float
    triple_outer_r: float
    double_inner_r: float
    double_outer_r: float
    # Plan.md Phase 3.3 — replaces the module-level geometry.ROTATION_OFFSET constant (which
    # assumed segment 20 sits straight up in every photo) with a per-photo value computed from
    # where Claude actually reported label_20 relative to the bull center. geometry.
    # classify_segment()/_is_near_segment_boundary() read this instead of the module constant,
    # so a rotated photo is handled correctly instead of assumed away.
    rotation_offset: float = -9.0
    # Which aspects of this calibration are approximated rather than directly measured/checked
    # (Plan.md Phase 1.3, repurposed under Phase 3's board-reference calibration) — e.g.
    # "rotation_consistency" when boardref.py's cross-axis label consistency check fails. A
    # non-empty list means at least one aspect of this calibration is suspect, so every dart in
    # the turn gets near_boundary forced on (see scoring.py) rather than trusting it blindly.
    approximated: list[str] = Field(default_factory=list)


class WinnerInfo(BaseModel):
    names: list[str]
    is_tie: bool


class RoundResult(BaseModel):
    round: int
    darts: list[Dart]
    score: int


class PlayerState(BaseModel):
    name: str
    rounds: list[RoundResult]


class RoundSummary(BaseModel):
    round: int
    scores: dict[str, int]
    winner: Optional[WinnerInfo] = None


class BestRound(BaseModel):
    round: int
    score: int


class PlayerReport(BaseModel):
    name: str
    total_darts: int
    total_score: int
    average_score: float
    ring_breakdown: dict[str, int]
    quadrant_breakdown: dict[str, int]
    bullseye_count: int
    favorite_segment: Optional[int] = None
    favorite_quadrant: Optional[str] = None
    accuracy_rate: float
    favorite_ring: Optional[str] = None
    best_round: Optional[BestRound] = None
    style_summary: str


class MatchReport(BaseModel):
    players: list[PlayerReport]


class GameSession(BaseModel):
    session_id: str
    created_at: str
    with_report: bool
    rounds_per_match: int
    players: list[PlayerState]
    rounds: list[RoundSummary]
    current_round: int
    rounds_won: dict[str, int]
    match_complete: bool
    winner: Optional[WinnerInfo] = None
    report: Optional[MatchReport] = None


class HistoryEntry(BaseModel):
    session_id: str
    created_at: str
    with_report: bool
    rounds_per_match: int
    player_names: list[str]
    rounds_won: dict[str, int]
    match_complete: bool
    winner: Optional[WinnerInfo] = None


class StartGameRequest(BaseModel):
    player_names: list[str]
    with_report: bool = True
    rounds: int = DEFAULT_ROUNDS

    @field_validator("player_names")
    @classmethod
    def validate_player_count(cls, v: list[str]) -> list[str]:
        if not (MIN_PLAYERS <= len(v) <= MAX_PLAYERS):
            raise ValueError(f"Must have exactly {MIN_PLAYERS} players")
        return v

    @field_validator("rounds")
    @classmethod
    def validate_rounds(cls, v: int) -> int:
        if not (MIN_ROUNDS <= v <= MAX_ROUNDS):
            raise ValueError(f"Rounds must be between {MIN_ROUNDS} and {MAX_ROUNDS}")
        return v


class ConfirmRequest(BaseModel):
    darts: list[Dart]
    total_score: int
