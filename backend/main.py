import logging
import uuid

from dotenv import load_dotenv
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware

from db import confirm_round, create_session, delete_session, init_db, purge_stale_sessions
from game import get_game_or_404, list_history, load_session, validate_round_or_400, validate_slot_or_400
from models import ConfirmRequest, StartGameRequest
from scoring import MODE_COUNTS, analyze_dartboard_photo

# Every logger.warning() in calibration.py/scoring.py fell through to Python's
# logging.lastResort handler before this — visible in the uvicorn console but
# unpersisted and uncountable. Plan.md Phase 0.1.
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

load_dotenv()

app = FastAPI()

# Local dev only — tighten allow_origins to the real frontend URL before shipping.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

init_db()
purge_stale_sessions()


@app.post("/api/score-dartboard")
async def score_dartboard(file: UploadFile = File(...)):
    try:
        image_bytes = await file.read()
        return analyze_dartboard_photo(image_bytes, file.content_type)
    except Exception as e:
        logger.error("score_dartboard: failed to analyze photo", exc_info=True)
        raise HTTPException(status_code=502, detail=f"Couldn't read the board: {e}")


@app.get("/api/debug/scoring-stats")
async def scoring_stats():
    return dict(MODE_COUNTS)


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
        logger.error("analyze_turn: failed to analyze photo", exc_info=True)
        raise HTTPException(status_code=502, detail=f"Couldn't read the board: {e}")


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
