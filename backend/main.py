import base64
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, Optional

import anthropic
from dotenv import load_dotenv
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, field_validator

load_dotenv()

app = FastAPI()

# Local dev only — tighten allow_origins to the real frontend URL before shipping.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY from env automatically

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

MIN_PLAYERS = 2
MAX_PLAYERS = 2
MIN_ROUNDS = 1
MAX_ROUNDS = 5
DEFAULT_ROUNDS = 3

DB_PATH = Path(__file__).parent / "history.db"

# Segments are read off the board by printed number, independent of photo rotation
# (see SCORE_PROMPT), so a segment's board quadrant is a fixed lookup rather than
# anything derived from pixel position — a standard board has 20 segments of 18°
# each, and 90° / 18° = 5, so each compass quadrant is exactly 5 consecutive
# segments in the board's standard clockwise order starting at 20.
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


class Dart(BaseModel):
    segment: int | str
    ring: str
    score: int


class AnalyzedDart(Dart):
    # Only meaningful on a fresh Claude reading — never persisted (confirm_round() only
    # writes segment/ring/score), so it doesn't appear on Dart itself, which is also used to
    # reconstruct rounds from SQLite (see get_round_darts()) where no confidence value exists.
    confidence: Literal["high", "medium", "low"]


class ScoreResult(BaseModel):
    darts: list[AnalyzedDart]
    total_score: int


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


# --- SQLite persistence (local file, no external DB server) ---
#
# Sessions are scoped to a single day: the sidebar only ever needs "today's
# games", so stale sessions are purged (not archived) whenever a day boundary
# is crossed rather than kept as permanent history.


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with get_conn() as conn:
        conn.execute(
            f"""
            CREATE TABLE IF NOT EXISTS sessions (
                session_id TEXT PRIMARY KEY,
                created_at TEXT NOT NULL,
                with_report INTEGER NOT NULL,
                rounds_per_match INTEGER NOT NULL DEFAULT {DEFAULT_ROUNDS}
            )
            """
        )
        # Older history.db files predate the rounds_per_match column — CREATE TABLE IF NOT
        # EXISTS above is a no-op against them, so it has to be added on separately.
        existing_columns = {row["name"] for row in conn.execute("PRAGMA table_info(sessions)")}
        if "rounds_per_match" not in existing_columns:
            conn.execute(
                f"ALTER TABLE sessions ADD COLUMN rounds_per_match INTEGER NOT NULL DEFAULT {DEFAULT_ROUNDS}"
            )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS players (
                session_id TEXT NOT NULL,
                slot INTEGER NOT NULL,
                name TEXT NOT NULL,
                PRIMARY KEY (session_id, slot)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS darts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                slot INTEGER NOT NULL,
                round INTEGER NOT NULL,
                segment TEXT NOT NULL,
                ring TEXT NOT NULL,
                score INTEGER NOT NULL
            )
            """
        )
        # Marks a (session, slot, round) as confirmed independent of how many darts
        # were in it — a turn with zero visible darts is a valid, complete turn, but
        # would leave no rows in `darts` and so be indistinguishable from "not played
        # yet" if completion were inferred from `darts` alone.
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS turns (
                session_id TEXT NOT NULL,
                slot INTEGER NOT NULL,
                round INTEGER NOT NULL,
                PRIMARY KEY (session_id, slot, round)
            )
            """
        )


def delete_session(session_id: str) -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM sessions WHERE session_id = ?", (session_id,))
        conn.execute("DELETE FROM players WHERE session_id = ?", (session_id,))
        conn.execute("DELETE FROM darts WHERE session_id = ?", (session_id,))
        conn.execute("DELETE FROM turns WHERE session_id = ?", (session_id,))


def purge_stale_sessions() -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM sessions WHERE date(created_at) != date('now')")
        conn.execute("DELETE FROM players WHERE session_id NOT IN (SELECT session_id FROM sessions)")
        conn.execute("DELETE FROM darts WHERE session_id NOT IN (SELECT session_id FROM sessions)")
        conn.execute("DELETE FROM turns WHERE session_id NOT IN (SELECT session_id FROM sessions)")


init_db()
purge_stale_sessions()


def create_session(session_id: str, player_names: list[str], with_report: bool, rounds_per_match: int) -> None:
    created_at = datetime.now(timezone.utc).isoformat()
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO sessions (session_id, created_at, with_report, rounds_per_match) VALUES (?, ?, ?, ?)",
            (session_id, created_at, int(with_report), rounds_per_match),
        )
        conn.executemany(
            "INSERT INTO players (session_id, slot, name) VALUES (?, ?, ?)",
            [(session_id, slot, name) for slot, name in enumerate(player_names)],
        )


def confirm_round(session_id: str, slot: int, round_num: int, darts: list[Dart]) -> None:
    with get_conn() as conn:
        conn.execute(
            "DELETE FROM darts WHERE session_id = ? AND slot = ? AND round = ?",
            (session_id, slot, round_num),
        )
        conn.executemany(
            "INSERT INTO darts (session_id, slot, round, segment, ring, score) VALUES (?, ?, ?, ?, ?, ?)",
            [(session_id, slot, round_num, str(d.segment), d.ring, d.score) for d in darts],
        )
        conn.execute(
            "INSERT OR IGNORE INTO turns (session_id, slot, round) VALUES (?, ?, ?)",
            (session_id, slot, round_num),
        )


def get_round_scores(session_id: str) -> dict[int, dict[int, int]]:
    """round -> slot -> total score, for every round/slot confirmed so far (0 if no darts in it)."""
    with get_conn() as conn:
        confirmed = conn.execute(
            "SELECT round, slot FROM turns WHERE session_id = ?", (session_id,)
        ).fetchall()
        sums = conn.execute(
            "SELECT round, slot, SUM(score) AS total FROM darts WHERE session_id = ? GROUP BY round, slot",
            (session_id,),
        ).fetchall()
    sum_by_key = {(row["round"], row["slot"]): row["total"] for row in sums}
    scores: dict[int, dict[int, int]] = {}
    for row in confirmed:
        r, s = row["round"], row["slot"]
        scores.setdefault(r, {})[s] = sum_by_key.get((r, s), 0)
    return scores


def get_confirmed_rounds(session_id: str, slot: int) -> list[int]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT round FROM turns WHERE session_id = ? AND slot = ? ORDER BY round",
            (session_id, slot),
        ).fetchall()
    return [row["round"] for row in rows]


def get_round_darts(session_id: str, slot: int) -> dict[int, list[Dart]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT round, segment, ring, score FROM darts WHERE session_id = ? AND slot = ? ORDER BY round, id",
            (session_id, slot),
        ).fetchall()
    darts_by_round: dict[int, list[Dart]] = {}
    for row in rows:
        darts_by_round.setdefault(row["round"], []).append(
            Dart(segment=row["segment"], ring=row["ring"], score=row["score"])
        )
    return darts_by_round


# --- Scoring + winner logic ---


SCORE_TOOL = {
    "name": "record_dartboard_score",
    "description": "Records every dart detected on the dartboard photo.",
    "input_schema": ScoreResult.model_json_schema(),
}


def analyze_dartboard_photo(image_bytes: bytes, content_type: str | None) -> ScoreResult:
    image_b64 = base64.standard_b64encode(image_bytes).decode("utf-8")
    response = client.messages.create(
        model=CLAUDE_MODEL,
        max_tokens=1536,
        output_config=SCORE_OUTPUT_CONFIG,
        tools=[SCORE_TOOL],
        tool_choice={"type": "tool", "name": SCORE_TOOL["name"]},
        messages=[
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": SCORE_PROMPT},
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
    return ScoreResult.model_validate(tool_use_block.input)


def _winner_from_scores(name_score_pairs: list[tuple[str, int]]) -> Optional[WinnerInfo]:
    if not name_score_pairs:
        return None
    max_score = max(score for _, score in name_score_pairs)
    winners = [name for name, score in name_score_pairs if score == max_score]
    return WinnerInfo(names=winners, is_tie=len(winners) > 1)


def build_round_summaries(session_id: str, player_names: list[str], rounds_per_match: int) -> list[RoundSummary]:
    round_scores = get_round_scores(session_id)
    summaries = []
    for round_num in range(1, rounds_per_match + 1):
        scores_by_slot = round_scores.get(round_num, {})
        scores_by_name = {player_names[slot]: score for slot, score in scores_by_slot.items()}
        winner = None
        if len(scores_by_slot) == len(player_names):
            winner = _winner_from_scores(list(scores_by_name.items()))
        summaries.append(RoundSummary(round=round_num, scores=scores_by_name, winner=winner))
    return summaries


def compute_rounds_won(round_summaries: list[RoundSummary]) -> dict[str, int]:
    wins: dict[str, int] = {}
    for summary in round_summaries:
        if summary.winner and not summary.winner.is_tie:
            name = summary.winner.names[0]
            wins[name] = wins.get(name, 0) + 1
    return wins


def compute_current_round(round_summaries: list[RoundSummary]) -> int:
    for summary in round_summaries:
        if summary.winner is None:
            return summary.round
    return len(round_summaries) + 1


def compute_match_winner(round_summaries: list[RoundSummary], rounds_won: dict[str, int]) -> tuple[bool, Optional[WinnerInfo]]:
    match_complete = all(len(s.scores) == 2 for s in round_summaries)
    if not match_complete or not rounds_won:
        return match_complete, None
    max_wins = max(rounds_won.values())
    leaders = [name for name, wins in rounds_won.items() if wins == max_wins]
    return match_complete, WinnerInfo(names=leaders, is_tie=len(leaders) > 1)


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


def load_session(session_id: str) -> Optional[GameSession]:
    with get_conn() as conn:
        session_row = conn.execute(
            "SELECT * FROM sessions WHERE session_id = ?", (session_id,)
        ).fetchone()
        if session_row is None:
            return None
        player_rows = conn.execute(
            "SELECT * FROM players WHERE session_id = ? ORDER BY slot", (session_id,)
        ).fetchall()

    player_names = [row["name"] for row in player_rows]
    with_report = bool(session_row["with_report"])
    rounds_per_match = session_row["rounds_per_match"]
    players = []
    player_reports = []
    for slot, row in enumerate(player_rows):
        darts_by_round = get_round_darts(session_id, slot)
        rounds = [
            RoundResult(round=r, darts=darts_by_round.get(r, []), score=sum(d.score for d in darts_by_round.get(r, [])))
            for r in get_confirmed_rounds(session_id, slot)
        ]
        players.append(PlayerState(name=row["name"], rounds=rounds))
        if with_report:
            player_reports.append(build_player_report(row["name"], rounds))

    round_summaries = build_round_summaries(session_id, player_names, rounds_per_match)
    rounds_won = compute_rounds_won(round_summaries)
    match_complete, winner = compute_match_winner(round_summaries, rounds_won)

    return GameSession(
        session_id=session_id,
        created_at=session_row["created_at"],
        with_report=with_report,
        rounds_per_match=rounds_per_match,
        players=players,
        rounds=round_summaries,
        current_round=compute_current_round(round_summaries),
        rounds_won=rounds_won,
        match_complete=match_complete,
        winner=winner,
        report=MatchReport(players=player_reports) if with_report and match_complete else None,
    )


def list_history() -> list[HistoryEntry]:
    with get_conn() as conn:
        session_rows = conn.execute("SELECT * FROM sessions ORDER BY created_at DESC").fetchall()

    entries = []
    for row in session_rows:
        game = load_session(row["session_id"])
        entries.append(
            HistoryEntry(
                session_id=game.session_id,
                created_at=game.created_at,
                with_report=game.with_report,
                rounds_per_match=game.rounds_per_match,
                player_names=[p.name for p in game.players],
                rounds_won=game.rounds_won,
                match_complete=game.match_complete,
                winner=game.winner,
            )
        )
    return entries


def get_game_or_404(session_id: str) -> GameSession:
    game = load_session(session_id)
    if game is None:
        raise HTTPException(status_code=404, detail="Game session not found")
    return game


def validate_slot_or_400(game: GameSession, slot: int) -> None:
    if not (0 <= slot < len(game.players)):
        raise HTTPException(status_code=400, detail="Invalid player slot")


def validate_round_or_400(round_num: int, rounds_per_match: int) -> None:
    if not (1 <= round_num <= rounds_per_match):
        raise HTTPException(status_code=400, detail=f"Round must be between 1 and {rounds_per_match}")


# --- Routes ---


@app.post("/api/score-dartboard")
async def score_dartboard(file: UploadFile = File(...)):
    try:
        image_bytes = await file.read()
        return analyze_dartboard_photo(image_bytes, file.content_type)
    except Exception as e:
        return {"error": f"Couldn't read the board: {str(e)}"}


@app.post("/api/game/start")
async def start_game(req: StartGameRequest):
    purge_stale_sessions()
    session_id = str(uuid.uuid4())
    create_session(session_id, req.player_names, req.with_report, req.rounds)
    return {"session_id": session_id, "game": load_session(session_id)}


@app.post("/api/game/{session_id}/analyze/{slot}")
async def analyze_turn(session_id: str, slot: int, file: UploadFile = File(...)):
    game = get_game_or_404(session_id)
    validate_slot_or_400(game, slot)
    try:
        image_bytes = await file.read()
        return analyze_dartboard_photo(image_bytes, file.content_type)
    except Exception as e:
        return {"error": f"Couldn't read the board: {str(e)}"}


@app.post("/api/game/{session_id}/confirm/{slot}/{round_num}")
async def confirm_turn(session_id: str, slot: int, round_num: int, req: ConfirmRequest):
    game = get_game_or_404(session_id)
    validate_slot_or_400(game, slot)
    validate_round_or_400(round_num, game.rounds_per_match)
    confirm_round(session_id, slot, round_num, req.darts)
    return {"game": load_session(session_id)}


@app.get("/api/game/{session_id}")
async def get_game(session_id: str):
    return {"game": get_game_or_404(session_id)}


@app.delete("/api/game/{session_id}")
async def delete_game(session_id: str):
    get_game_or_404(session_id)
    delete_session(session_id)
    return {"deleted": session_id}


@app.get("/api/history")
async def get_history():
    purge_stale_sessions()
    return {"sessions": list_history()}


# Run with: uvicorn main:app --reload --port 8000
