# Dartboard Scorer

Photograph a dartboard with darts stuck in it and let Gemini's vision API score the throw —
no custom computer vision, just a photo, a structured prompt, and a JSON response you can
correct by hand before it's locked in.

## Features

- **Photo-based scoring.** Snap a photo of the board after a turn; Gemini reads each dart's
  segment (1-20 or bullseye) and ring (single/double/triple/outer bull/inner bull/missed),
  independent of how the photo is rotated or angled.
- **Manual correction, always.** Every Gemini suggestion is editable — segment and ring per
  dart — before it's confirmed. Nothing is written to history until you approve it, since
  vision models aren't reliable on thin ring boundaries.
- **2-player, best-of-3 matches.** Players alternate turns round by round; highest score in a
  round wins it, and whoever wins the majority of rounds wins the match. Ties are supported at
  both the round and match level.
- **Live round tracker.** A colored strip above the scoring screen shows both players' names
  and, for each round played so far, who won it (or that it tied) — updated after every
  confirmed turn.
- **Post-match performance report** (optional, toggled per match). After the final round,
  see each player's total score/average, a breakdown of ring hits (how many singles, doubles,
  triples, bulls, misses), their most-hit segment, and which quadrant of the board they favor.
- **Same-day session sidebar.** Every match played today shows up in the sidebar so you can
  jump back to an in-progress or finished game. History isn't kept past the day it was played,
  and any game can be deleted from the sidebar early if it's cluttering the list.
- **Quick one-off scoring endpoint.** `/api/score-dartboard` scores a single photo with no
  match/session involved, handy for testing straight from the API docs.

## Running it

Backend (from `backend/`):
```
python3 -m venv venv && source venv/bin/activate   # first time only
pip install -r requirements.txt                     # first time / after dep changes
cp .env.example .env                                # then paste a real GEMINI_API_KEY into it
uvicorn main:app --reload --port 8000
```
The API docs (Swagger UI) are at `http://localhost:8000/docs`.

Frontend (from `frontend/`):
```
npm install       # first time / after dep changes
npm run dev       # dev server, http://localhost:5173 by default
npm run build     # production build, output in dist/
npm run lint      # oxlint
```

Everything runs local-only — there's no deployment configuration or user accounts, by design.

## Architecture at a glance

- **Backend**: a single FastAPI file (`backend/main.py`), SQLite persistence
  (`backend/history.db`, auto-created, gitignored), no ORM.
- **Frontend**: Vite + React (`frontend/`), component-based, talks to the backend over plain
  `fetch` (`src/api.js`).

See [CLAUDE.md](CLAUDE.md) for the detailed architecture notes, data model, and the reasoning
behind various design decisions (useful if you're extending this rather than just running it).
