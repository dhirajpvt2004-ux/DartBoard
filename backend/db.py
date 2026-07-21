import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from models import DEFAULT_ROUNDS, Dart

# --- SQLite persistence (local file, no external DB server) ---
#
# Sessions are scoped to a single day: the sidebar only ever needs "today's
# games", so stale sessions are purged (not archived) whenever a day boundary
# is crossed rather than kept as permanent history.

DB_PATH = Path(__file__).parent / "history.db"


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
