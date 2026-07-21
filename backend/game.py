from typing import Optional

from fastapi import HTTPException

from db import get_confirmed_rounds, get_conn, get_round_darts, get_round_scores
from models import (
    GameSession,
    HistoryEntry,
    MatchReport,
    PlayerState,
    RoundResult,
    RoundSummary,
    WinnerInfo,
)
from reports import build_player_report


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
