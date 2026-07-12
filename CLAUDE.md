# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A dartboard scoring app: users photograph a dartboard with darts stuck in it, and Gemini's
vision API scores the throw(s). Matches are 2 players, best of 5 rounds — highest score
each round wins it, and majority of rounds wins the match. Manual score correction after
every photo, and a same-day-only session sidebar (no long-term history). No custom computer
vision — all scoring is done by sending the photo + a structured prompt to the Gemini API
and parsing its JSON response.

## Commands

Backend (run from `backend/`):
```
python3 -m venv venv && source venv/bin/activate   # first time only
pip install -r requirements.txt                     # first time / after dep changes
cp .env.example .env                                # then paste a real GEMINI_API_KEY into it
uvicorn main:app --reload --port 8000
```
Test the API directly at `http://localhost:8000/docs` (FastAPI's auto-generated Swagger UI)
before touching the frontend — fastest feedback loop for prompt/endpoint changes.

There is no test suite or linter configured yet. Sanity-check backend changes with:
```
python3 -m py_compile main.py
```

Frontend (run from `frontend/`) is a Vite + React app, not a static file server:
```
npm install       # first time / after dep changes
npm run dev       # dev server, defaults to http://localhost:5173 (or pass --port)
npm run build     # production build, output in dist/
```

## Architecture

**Backend is a single file** (`backend/main.py`, FastAPI). Keep it that way unless
complexity clearly demands splitting — this was an explicit project constraint, not
an accident.

- `analyze_dartboard_photo()` is the only place that calls the Gemini API. It uses
  `genai.Client()` (reads `GEMINI_API_KEY` from env) and
  `client.models.generate_content(model=GEMINI_MODEL, contents=[...], config=types.GenerateContentConfig(...))`.
  The image is passed as raw bytes via `types.Part.from_bytes()` — no manual base64 encoding
  needed. `GEMINI_MODEL` is `"gemini-flash-latest"` (an alias that always resolves to the
  current stable flash model) — deliberately *not* a dated model name like
  `gemini-2.5-flash`, which was pinned before and went dead ("no longer available to new
  users") even though it still appeared in `client.models.list()`. If Gemini calls start
  404ing again, check whether the pinned alias itself has been deprecated upstream first,
  before assuming it's a prompt or code bug.
  The call passes `response_mime_type="application/json"` and `response_schema=ScoreResult`
  (the pydantic model, passed directly) plus `temperature=0` — this forces genuinely valid,
  deterministic JSON structurally, rather than asking nicely and regex-stripping markdown
  fences afterward. `SCORE_PROMPT` has been tuned to: disambiguate single/double/triple
  rings, ignore background objects, read segment numbers directly (rotation/angle
  independent) rather than assuming a fixed orientation, and never omit a genuinely visible
  dart even under uncertainty (the analyze/confirm split downstream is what absorbs
  uncertainty — see below). There is no "N darts minimum" gate; that used to exist and
  blocked scoring on any normal 3-4 dart photo, it was removed.
- **Persistence is SQLite**, one file at `backend/history.db` (gitignored, auto-created by
  `init_db()` on import). Four tables: `sessions`, `players` (one row per session per slot,
  `slot` is the player's index — currently always 0 or 1), `darts` (one row per dart per
  confirmed round-turn, has a `round` column 1-5), and `turns` (marks a `(session_id, slot,
  round)` as confirmed regardless of dart count — needed because a turn with zero visible
  darts leaves no rows in `darts`, and completion can't be inferred from an absent row).
  There is no ORM — all access is raw `sqlite3` via `get_conn()`, opened fresh per call.
  The player schema is slot-based rather than hardcoded to two named columns specifically so
  player count could be varied later without a migration — it was briefly built out to 2-4
  players before being reverted to a fixed 2 (`MIN_PLAYERS` / `MAX_PLAYERS` in `main.py`);
  don't reintroduce a player-count selector without the user asking again.
- **Sessions are same-day only, not permanent history.** `purge_stale_sessions()` hard-deletes
  any session (and its players/darts/turns rows) whose `created_at` date isn't today — called
  at process startup, on every `POST /api/game/start`, and on every `GET /api/history`. This
  is intentionally destructive: there is no archive, no "view last week's games." The sidebar
  and `/api/history` only ever need today's games, so that's the only thing kept.
- **A match is turn-based across both players, best of `ROUNDS_PER_MATCH` (5) rounds — not
  concurrent.** A session is created via `POST /api/game/start` with a `player_names` list
  (validated to exactly `MIN_PLAYERS`/`MAX_PLAYERS`, currently both 2). For each round, each
  player's turn: `POST /api/game/{session_id}/analyze/{slot}` sends a photo to Gemini and
  returns a *suggested* score — this does NOT persist anything. The frontend then lets the
  user manually correct the suggestion (segment/ring per dart, recomputing score client-side)
  before calling `POST /api/game/{session_id}/confirm/{slot}/{round_num}`, which is what
  actually writes to SQLite. This two-step analyze/confirm split is intentional: manual
  correction always happens before a score is locked in, so round/match winner computation
  never uses an uncorrected Gemini guess.
- All round/winner state is derived, not stored redundantly: `build_round_summaries()` computes
  each round's per-player scores and round winner straight from `darts`/`turns`;
  `compute_rounds_won()` tallies non-tied round wins per player name; `compute_current_round()`
  returns the first round not yet finished by both players (or `ROUNDS_PER_MATCH + 1` once the
  match is done); `compute_match_winner()` requires all 5 rounds to have both players' scores
  before declaring a match winner (majority of round wins; a tie in rounds-won is a tied match).
- `GET /api/game/{session_id}` and `GET /api/history` both read through `load_session()` /
  `list_history()` — there's no separate "history" data model, a finished session and a live
  in-progress session are the same row, just with `match_complete`/`winner` filled in once all
  5 rounds are done.
- `POST /api/score-dartboard` is a separate, standalone single-photo scoring endpoint
  (no session, no persistence) — kept from the original v1 spec for quick one-off testing
  via `/docs`.

**Frontend is a Vite + React app** (`frontend/`, component-based, no vanilla-JS state
machine anymore). Key pieces:
- `src/api.js` — thin fetch wrapper around every backend endpoint; `API_BASE` is hardcoded
  to `http://localhost:8000`, update it when pointing at a deployed backend.
- `src/utils.js` — `computeScore()` (client-side score calc mirroring the backend's rules),
  `getNextTurn(game)` (derives whose turn/round is next purely from the `GameSession`
  response — no separate client-side turn counter to drift out of sync with the server).
- `src/App.jsx` — top-level layout (topbar + sidebar + main content) and screen selection:
  `SetupScreen` (no game) → `TurnScreen` (current round/slot, keyed by `${sessionId}-${round}-${slot}`
  so React remounts fresh state each turn) → `MatchResults` (once `game.match_complete`).
- `src/components/Sidebar.jsx` — lists today's sessions from `/api/history`, refetched after
  every start/confirm. Collapses to a slide-in drawer under 800px width.
- No service worker / offline install in this rewrite — the old vanilla app's cache-first
  service worker (caching `index.html`/`app.js`/`style.css` by static path) doesn't translate
  to Vite's content-hashed build output, and would go stale exactly the way the old one did.
  A correct PWA setup here would need `vite-plugin-pwa` (precaches the real hashed manifest at
  build time); not added since it wasn't asked for. `public/manifest.json` and icons are still
  present for tab/icon metadata but there's no install prompt without a service worker.

## Key constraints from the project spec

- The Gemini API key must only ever live in the backend's `.env` — never in frontend
  code. CORS is wide open (`allow_origins=["*"]`) for local dev; tighten before any
  deployment.
- Manual score correction in the UI is considered essential, not optional — vision
  models aren't reliable on thin ring boundaries, so don't remove or bypass the
  analyze/confirm split described above.
- Out of scope for now: user accounts, a custom-trained CV model, and deployment
  (frontend/backend hosting choices exist in the original spec doc but haven't been acted
  on — everything currently runs local-only). Multi-round play (best of 5) *is* in scope now
  — it was previously listed as out of scope until explicitly requested.
- History is intentionally same-day-only and destructive on rollover (see
  `purge_stale_sessions()` above) — don't reintroduce permanent cross-day history without
  the user asking again, since that was a deliberate scope decision, not an oversight.
