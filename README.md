# Dartboard Scorer

Photograph a dartboard with darts stuck in it and let Claude's vision API score the throw —
no custom computer vision, just a photo, a structured prompt, and a JSON response you can
correct by hand before it's locked in.

**Live:** [dartsight.vercel.app](https://dartsight.vercel.app) (frontend, Vercel) ·
backend on Railway (`dartboard-production-63a0.up.railway.app`)

## Features

- **Photo-based scoring, via Claude.** Snap a photo of the board after a turn; Claude reads
  each dart's segment (1-20 or bullseye) and ring (single/double/triple/outer bull/inner
  bull/missed), independent of how the photo is rotated or angled.
  *Why:* building/training a custom computer-vision model was explicitly out of scope — a
  vision LLM given a forced tool call whose schema mirrors the app's own `ScoreResult` model
  gets most of the accuracy without any of that cost.

- **Manual correction, always (analyze/confirm split).** Every Claude suggestion is editable —
  segment and ring per dart — before it's confirmed. Nothing is written to the database until
  you approve it.
  *Why:* vision models aren't reliable on thin ring boundaries (double/triple rings are only a
  few millimeters wide in a photo). Rather than chase perfect accuracy, the app treats Claude's
  read as a first draft a human always reviews — so a bad guess never silently corrupts a
  match's score.

- **2-player matches, best of a configurable number of rounds (1-5).** Players alternate turns
  round by round; highest score in a round wins it, and whoever wins the majority of rounds
  wins the match. Ties are supported at both the round and match level.
  *Why:* the round count used to be a single hardcoded constant (5, then 3) shared by every
  match. It's now chosen per match at setup time, because a quick single-round game and a
  longer 5-round session are both reasonable ways to play, and there was no reason to force
  one fixed length on everyone.

- **Live round tracker.** A colored strip above the scoring screen shows both players' names
  and, for each round played so far, who won it (colored dot), that it tied (`=`), or that it
  hasn't been played yet (`—`) — derived entirely from existing match state, no extra
  backend fields.
  *Why:* in a multi-round match it's easy to lose track of who's actually ahead between turns;
  this makes match progress glanceable without opening a separate results screen.

- **Post-match performance report** (optional, toggled per match). After the final round, see
  each player's total darts/score/average, a ring-type breakdown (how many singles, doubles,
  triples, bulls, misses), their most-hit segment, and which quadrant of the board they favor.
  *Why:* a small "insights" payoff at the end of a match, for free — it's computed purely from
  the segment number Claude already returns per dart (no pixel coordinates needed), because a
  standard board's 20 segments divide evenly into 4 compass quadrants of 5 consecutive segments
  each, in a fixed order that doesn't depend on how the photo was rotated.

- **Same-day session sidebar, with per-game delete.** Every match played today shows up in the
  sidebar so you can jump back to an in-progress or finished game; anything older than today is
  hard-deleted automatically, and any game can also be deleted early on demand.
  *Why:* this is a casual, in-person scoring tool, not a long-term stats tracker — keeping only
  "today's games" avoids unbounded database growth and a sidebar that never stops accumulating
  old matches. Deleting the SQLite rows outright (rather than soft-deleting) keeps that
  guarantee simple and honest.

- **Home screen with live session stats.** The sidebar's "New Match" view shows today's date
  and a running games-played count; switching to "Today's Games" shows the actual session list.
  *Why:* a quick landing view (date + count) reads better as a "welcome back" home state than
  jumping straight into a list, while the full list is still one click away.

- **Quick one-off scoring endpoint.** `/api/score-dartboard` scores a single photo with no
  match/session involved.
  *Why:* kept from the original spec for fast prompt/endpoint testing straight from
  `/docs`, without needing to start a whole match first.

## Running it locally

Backend (from `backend/`):
```
python3 -m venv venv && source venv/bin/activate   # first time only
pip install -r requirements.txt                     # first time / after dep changes
cp .env.example .env                                # then paste a real ANTHROPIC_API_KEY into it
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
Copy `frontend/.env.example` to `frontend/.env.local` if you need to point the dev server at a
backend other than `http://localhost:8000`.

## Deployment

- **Frontend** is deployed to Vercel as a static Vite build. `VITE_API_BASE` (a Vercel project
  environment variable) is baked into the JS bundle at build time and must point at the
  backend's bare origin (no path suffix) — changing it requires a redeploy, not just a save.
- **Backend** runs on Railway rather than Vercel. It was tried on Vercel first and crashed on
  every request (`FUNCTION_INVOCATION_FAILED`): Vercel's serverless functions get a fresh,
  read-only filesystem per invocation, which is fundamentally incompatible with this backend's
  design — a single local SQLite file (`backend/history.db`) that's expected to persist across
  requests within the same day. Railway runs the app as one continuous `uvicorn` process with a
  real filesystem, so the existing SQLite persistence works unmodified. `ANTHROPIC_API_KEY` is
  set as a Railway environment variable the same way it is locally.

## Architecture at a glance

- **Backend**: a single FastAPI file (`backend/main.py`), SQLite persistence
  (`backend/history.db`, auto-created, gitignored), no ORM.
- **Frontend**: Vite + React (`frontend/`), component-based, talks to the backend over plain
  `fetch` (`src/api.js`).

See [CLAUDE.md](CLAUDE.md) for the detailed architecture notes, data model, and the reasoning
behind various design decisions (useful if you're extending this rather than just running it).

## Update timeline

Everything below happened in a single day of active development (2026-07-12); dates are
included for reference, not to imply a longer history.

- **Initial build.** Core app: Gemini-based photo scoring, manual segment/ring correction,
  2-player best-of-5 matches, SQLite persistence, same-day session sidebar.
- **2026-07-17 — Migrated scoring from Gemini to Claude.** `analyze_dartboard_photo()` now calls
  the Anthropic API (`claude-opus-4-8`) via a forced tool call instead of Gemini's
  `response_schema` structured-JSON mode; `GEMINI_API_KEY` replaced by `ANTHROPIC_API_KEY`
  throughout. No behavior change from the user's perspective — same analyze/confirm flow,
  same `ScoreResult` shape.
- **12:00 – Title/README pass.** Early documentation cleanup.
- **Rounds tuned down to 3 (fixed).** `ROUNDS_PER_MATCH` lowered from 5 to 3 by request.
- **15:29 — "Frontend Update" (largest single change).** Added in this pass:
  - Live round tracker strip (colored player chips + per-round win indicators).
  - Post-match performance report (ring breakdown, favorite segment, favorite quadrant),
    wiring up the previously-unused `with_report` flag.
  - Per-game delete from the sidebar (`DELETE /api/game/{session_id}`).
  - Rounds-per-match made dynamic and user-chosen (1-5 at setup), replacing the fixed constant,
    with a SQLite migration for the new `rounds_per_match` column.
  - Home screen redesign: sidebar brand/nav ("New Match" / "Today's Games") with a live
    date + games-played stat card, and a restyled New Match card (greeting, two-column
    colored player inputs, "Match Options" section).
  - `CLAUDE.md` and `README.md` brought up to date with all of the above.
- **19:44 — "Backend ENV change."** Diagnosed and fixed a broken production deployment:
  - Frontend's `API_BASE` was hardcoded to `http://localhost:8000`, so the deployed site only
    ever worked on a machine that also happened to be running a local backend — switched to a
    `VITE_API_BASE` environment variable baked in at build time.
  - Backend deployment moved off Vercel (serverless filesystem is incompatible with the
    SQLite-file persistence model) onto Railway, which runs it as a persistent process instead.
- **19:49 — Final env var fix.** Corrected a `VITE_API_BASE` value that mistakenly included
  the `/docs` path instead of the backend's bare origin.
