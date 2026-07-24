# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A dartboard scoring app: users photograph a dartboard with darts stuck in it, and Claude's
vision API scores the throw(s). Matches are 2 players, best of a per-match configurable number
of rounds (1-5, default 3, chosen at setup) — highest score each round wins it, and majority of
rounds wins the match. Manual score correction after every photo, a same-day-only session sidebar (no long-term history) with
per-game delete, a round-by-round win tracker, and an optional post-match performance report
(ring accuracy + which board quadrant a player favors). By default (`SCORING_MODE=legacy`),
scoring is done entirely by sending the photo + a structured prompt to the Claude API and
parsing its forced tool-call response — no custom computer vision. An opt-in
`SCORING_MODE=geometric` path exists behind an env var (not validated against real photos yet,
not the default) that adds classical, non-ML OpenCV ring-boundary detection alongside Claude —
see the Architecture section for details; this doesn't cross the "no custom-*trained* CV model"
line under Key Constraints. (Originally built on Gemini; migrated to Claude — see git history
if you need the old Gemini-specific implementation details.)

## Commands

Backend (run from `backend/`):
```
python3 -m venv venv && source venv/bin/activate   # first time only
pip install -r requirements.txt                     # first time / after dep changes
cp .env.example .env                                # then paste a real ANTHROPIC_API_KEY into it
uvicorn main:app --reload --port 8000
```
`requirements.txt` includes `opencv-python-headless`/`numpy` for the geometric scoring path
(see Architecture) even though it's off by default — set `SCORING_MODE=geometric` in the
environment to try it: `SCORING_MODE=geometric uvicorn main:app --reload --port 8000`.
Test the API directly at `http://localhost:8000/docs` (FastAPI's auto-generated Swagger UI)
before touching the frontend — fastest feedback loop for prompt/endpoint changes.

There is no backend test suite or linter configured. Sanity-check backend changes with:
```
python3 -m py_compile models.py db.py scoring.py geometry.py calibration.py reports.py game.py main.py
```
A separate accuracy eval harness lives at `evals/run_eval.py` (run from the repo root, not
`backend/`) — see the Architecture section's `evals/` bullet. It's scaffolded but unpopulated
until real photos + ground truth are added under `evals/photos/` and `evals/ground_truth.json`.

Frontend (run from `frontend/`) is a Vite + React app, not a static file server:
```
npm install       # first time / after dep changes
npm run dev       # dev server, defaults to http://localhost:5173 (or pass --port)
npm run build     # production build, output in dist/
npm run lint      # oxlint (config in .oxlintrc.json — react + oxc plugins)
```
There is no frontend test suite configured; `npm run build` is the fastest way to catch a
broken import or JSX error without opening a browser.

## Architecture

**Backend is a FastAPI app split by concern across a handful of modules** in `backend/`
(no package/`src` nesting — flat files, imported by bare module name, e.g. `from db import
...`). This used to be a single `main.py`; it was deliberately split once the file grew large
enough (~700 lines) that finding things in it got slower than navigating separate files — the
same "keep it simple until complexity demands otherwise" reasoning that originally kept it as
one file now argues for the split. Don't re-merge these back into one file without the user
asking again, and don't add further module boundaries preemptively — split further only when a
module visibly outgrows a screenful of code, same standard used to decide the original split.

- `models.py` — every Pydantic model (`Dart`, `AnalyzedDart`, `ScoreResult`, `GameSession`,
  `PlayerReport`, request bodies, etc.) plus the small validated constants request models
  depend on (`MIN_PLAYERS`/`MAX_PLAYERS`/`MIN_ROUNDS`/`MAX_ROUNDS`/`DEFAULT_ROUNDS`). No logic,
  no I/O — just shape definitions, importable by every other module without risk of a circular
  import.
- `db.py` — all raw `sqlite3` access: `get_conn()`, `init_db()`, `purge_stale_sessions()`,
  `delete_session()`, `create_session()`, `confirm_round()`, and the read helpers
  (`get_round_scores()`, `get_confirmed_rounds()`, `get_round_darts()`). `DB_PATH` lives here.
  Nothing above this layer writes SQL directly.
- `scoring.py` — the only module that calls the Claude API: `client = anthropic.Anthropic()`,
  `SCORE_PROMPT`, `CLAUDE_MODEL`, `SCORE_OUTPUT_CONFIG`, `SCORE_TOOL`, and
  `analyze_dartboard_photo()`. See below for what's tuned here and why, and for the
  `SCORING_MODE=legacy|geometric` split.
- `geometry.py` — pure math, no image/API/DB dependency: `classify_ring()` (ring is a function
  of distance-from-center only), `compute_score()`, `is_near_boundary()`. See geometric scoring
  below.
- `calibration.py` — `calibrate_board()`, OpenCV (classical, non-ML) HSV ring-color detection
  used only by the geometric scoring path. See below.
- `reports.py` — everything behind the post-match performance report: `QUADRANT_SEGMENTS` /
  `SEGMENT_TO_QUADRANT` / `QUADRANT_LABELS` / `RING_TYPES` / `RING_STYLE_LABELS`,
  `build_style_summary()`, `build_player_report()`.
- `game.py` — match/round orchestration that ties the above together: round-winner logic
  (`build_round_summaries()`, `compute_rounds_won()`, `compute_current_round()`,
  `compute_match_winner()`), `load_session()` (assembles the full `GameSession` response from
  `db.py` + `reports.py`), `list_history()`, and the small `get_game_or_404()` /
  `validate_slot_or_400()` / `validate_round_or_400()` request-validation helpers.
- `main.py` — FastAPI app setup (CORS, `load_dotenv()`, `init_db()`/`purge_stale_sessions()` at
  startup) and route handlers only. Every route is a thin wrapper: validate via `game.py`
  helpers, delegate to `db.py`/`scoring.py`/`game.py`, return. If you're looking for business
  logic and it's not obviously here, it's one level down in `game.py` or `reports.py`.

- `analyze_dartboard_photo()` (in `scoring.py`) is the only place that calls the Claude API. It uses
  `anthropic.Anthropic()` (reads `ANTHROPIC_API_KEY` from env) and
  `client.messages.create(model=CLAUDE_MODEL, max_tokens=1536, output_config=SCORE_OUTPUT_CONFIG,
  tools=[SCORE_TOOL], tool_choice={"type": "tool", "name": ...}, messages=[...])`. `CLAUDE_MODEL`
  is `"claude-opus-4-8"`; `SCORE_OUTPUT_CONFIG = {"effort": "max"}` — the ceiling, since a bad
  read means a wasted photo and a re-shoot. Extended/adaptive `thinking` is deliberately *not*
  set: it was tested empirically (a forced `tool_choice` with `thinking={"type": "adaptive"}` on
  a prompt engineered to need multi-step reasoning) and no thinking block was ever produced —
  thinking does not actually activate alongside a forced tool_choice on this model, so adding it
  here would be dead configuration, not a real quality lever. `effort` is the one lever that does
  still apply under a forced tool_choice. The image is base64-encoded (`base64.standard_b64encode`)
  and sent as an `image` content block alongside the text prompt — unlike Gemini's
  `Part.from_bytes()`, Claude's Messages API takes images as base64 data URIs, not raw bytes.
  There is no `response_schema`/structured-JSON-mode equivalent for a single flag on Claude;
  instead, `SCORE_TOOL["input_schema"]` is `ScoreResult.model_json_schema()` (the pydantic model's
  JSON schema, generated automatically — single source of truth, not hand-duplicated) and
  `tool_choice` forces that exact tool to be called every time. The result is read from
  `response.content`'s `tool_use` block's `.input` dict and validated via
  `ScoreResult.model_validate()` (not `_json()`, since `.input` is already a parsed dict, not a
  JSON string). Sampling params like `temperature` are intentionally omitted — Claude Opus 4.8
  rejects non-default sampling parameters outright (400), unlike Gemini's `temperature=0`
  determinism knob. `SCORE_PROMPT` has been tuned to: disambiguate single/double/triple
  rings, ignore background objects, read segment numbers directly (rotation/angle
  independent), score by the dart's *tip* rather than its shaft/flight (which can visually lean
  into a neighboring segment or ring even though the tip landed elsewhere), separate individual
  tips when darts are clustered close together, use approximate ring-radius ratios (double ring
  ~95-100% of the board radius, triple ring ~58-63%) as a calibration reference, and never omit a
  genuinely visible dart even under uncertainty (the analyze/confirm split downstream is what
  absorbs uncertainty — see below). There is no "N darts minimum" gate; that used to exist and
  blocked scoring on any normal 3-4 dart photo, it was removed.
- **Per-dart confidence is a fresh-read-only field, not a persisted one.** `ScoreResult.darts` is
  `list[AnalyzedDart]` — `AnalyzedDart(Dart)` adds a required `confidence: Literal["high",
  "medium", "low"]` that Claude must self-report per dart (the prompt asks it to flag real
  uncertainty honestly rather than default to "high", since the whole point is telling the human
  reviewer which darts need a closer look before confirming). `Dart` itself (used everywhere else
  — `RoundResult`, `ConfirmRequest`, `PlayerState`, and `get_round_darts()`'s reconstruction from
  SQLite) has no `confidence` field, because `confirm_round()` only ever persists
  segment/ring/score — there's nowhere for a confidence value to live once a turn is confirmed,
  and it wouldn't mean anything after the human has already reviewed/corrected the dart anyway.
  The frontend (`TurnScreen.jsx`) shows the badge only for the fresh AI reading and clears it the
  moment the user edits that dart's segment or ring, since a corrected value no longer reflects
  Claude's original certainty.
- **Geometric scoring (`SCORING_MODE=geometric`, opt-in via env var, default is `legacy`)** —
  an alternative to asking Claude to judge ring *and segment* placement directly. Both ring
  (distance from center) and segment (angle from center) are pure geometry once a tip's pixel
  coordinates are known, so both are computed deterministically instead of judged — Claude is
  asked only to locate each tip, which tested as the one thing it's actually reliable at (see
  below). In this mode: (1) `resize_for_analysis()` downscales the photo to ≤1568px on the long
  edge *before* anything else and both calibration and the Claude call run on those same resized
  bytes — this is load-bearing, not cosmetic: the Anthropic API resizes large images internally
  before its vision processing, so a tip coordinate Claude reports is relative to whatever
  resolution it actually saw, not the original file; computing calibration against the original
  full-resolution image while Claude's coordinates referred to a smaller internal copy silently
  produced nonsense (every tip landing in "missed") until this was caught against a real photo.
  (2) `calibration.calibrate_board()` runs HSV red/green ring-color detection (classical OpenCV —
  `cv2.inRange`/`findContours`/`minEnclosingCircle`, no training/model/dataset, so this doesn't
  violate the "no custom CV model" constraint below) fresh on *every* photo — no baseline
  empty-board capture, no stored per-session state. Real photos have background clutter (wall
  decor, dart flights — bright orange plastic falls inside the red HSV range too) that produces
  many small noise contours alongside the 3 real ring shapes; naively picking "the 3 smallest
  contours by radius" picks noise instead of the real bull disc. The actual approach: the double
  and triple ring outer boundaries are unmistakable as the two *largest* contours with a hole
  (their inner boundary) — establish board center from those two first, then find the bull disc
  as whichever remaining contour sits closest to that center, and take a ring boundary's
  hole-radius as the *largest* child contour, not just the first one (dart-flight noise
  fragments can appear as smaller sibling holes). Returns `None` if it can't confidently resolve
  the pattern — that turn silently falls back to the legacy full-judgment path rather than
  blocking scoring. (3) Claude is asked via `GEOMETRIC_SCORE_PROMPT`/`TIP_TOOL` for only
  `tip_x`/`tip_y` + confidence — no segment, no ring. `geometry.classify_ring()` computes ring;
  `geometry.classify_segment()` computes segment via `SEGMENT_ORDER` (clockwise from 20 at top)
  and a `ROTATION_OFFSET` currently fixed at 0° (assumes a reasonably upright, non-tilted photo
  — not yet tested against a rotated one). **This is a reversal of the original plan's core
  assumption** ("segment reading is Claude's strength, keep it as Claude's job") — tested against
  a real photo with known ground truth and found to be wrong: Claude's own segment guesses were
  wrong on 3 of 4 non-bullseye darts, while angle-based classification using the SAME
  Claude-reported tip coordinates got all 4 right. (4) `geometry.is_near_boundary()` flags a tip
  within `NEAR_BOUNDARY_TOLERANCE` (3%) of a *ring* boundary radius, OR within
  `SEGMENT_BOUNDARY_TOLERANCE_DEGREES` (3°) of a *segment* wedge boundary — both cases are where
  small tip-coordinate noise (real call-to-call variance is ~5-15px) can flip the computed
  result, confirmed against the same real photo: 3 of 4 non-bullseye darts sat within 0.3-2.4° of
  a wedge line, genuinely borderline throws, not a bug — flagged for review rather than silently
  trusted either way. This is deliberately a second, code-computed signal, independent of
  Claude's self-reported `confidence`. Surfaced in `TurnScreen.jsx` as a small "⚠ boundary" badge
  next to the confidence badge, cleared on manual edit same as confidence.
  **`AnalyzedDart.tip_x`/`tip_y`/`near_boundary` are transient, in-request-only fields, same as
  `confidence`** — never persisted (`Dart`, used everywhere after `confirm_round()`, has none of
  them), and NOT the same thing as the "no dart-level x/y coordinate anywhere in this app" line
  under Key Constraints below, which describes what's *persisted* — the quadrant report still
  has zero pixel-position dependency. **Important schema-isolation detail:** `SCORE_TOOL`'s
  `input_schema` is generated from `LegacyScoreResult`/`LegacyAnalyzedDart` (a stripped model
  with no tip fields), NOT `ScoreResult`/`AnalyzedDart` — if the legacy tool schema were built
  from the field-set that includes `tip_x`/`tip_y`, Claude would see them as fillable properties
  and volunteer coordinate guesses even under the legacy prompt, which never asks it to reason
  about pixels at all (this actually happened during initial testing — caught via a live API
  smoke test comparing legacy-mode output before/after adding the tip fields). Validated once
  against one real photo with known ground truth (not yet a systematic test set, not flipped to
  the default) — see `PLAN_geometric_scoring` (shared in chat, not checked into the repo) for the
  original plan, and the project memory for the real-photo findings that revised it.
- **`calibrate_board()`'s `None`-return paths each log a `logger.warning()` with the specific
  reason** (decode failure, too few ring contours, no bull disc resolved, radii out of expected
  order, etc.) — reason-tagged rather than photo-id-tagged, since there's no stable photo
  identifier outside a game session and the standalone `/api/score-dartboard` endpoint has none
  at all. This turns "geometric mode's calibration is silently falling back to legacy" from a
  guess into a countable-from-logs failure rate per reason (see `Plan.md`'s accuracy-improvement
  plan, shared in chat, not checked into the repo).
- **Tilt detection (not correction) via `BoardCalibration.tilt_ratio`.** `calibrate_board()` fits
  an ellipse (`cv2.fitEllipse`) to the outer double-ring contour and records the minor/major axis
  ratio as `tilt_ratio` (1.0 = reads as a perfect circle, i.e. camera square-on to the board;
  lower = more perspective foreshortening). In `_analyze_dartboard_photo_geometric()`, if
  `tilt_ratio` falls below `calibration.TILT_WARNING_ASPECT_RATIO_THRESHOLD` (provisional, not
  yet tuned against real photos — same unvalidated status as the HSV thresholds), the returned
  `ScoreResult.warnings` (a new plain `list[str]`, empty in legacy mode) gets a "this photo looks
  tilted, try shooting straight-on" message, rendered in `TurnScreen.jsx` as a `.turn-warning`
  banner. This is deliberately detection-only — `classify_ring()`/`classify_segment()` still
  assume a true circle, so a flagged photo's ring/segment reads aren't corrected, just flagged for
  the human same as `near_boundary`/`confidence` already are. Full perspective *correction*
  (fitting the transform and rectifying tip coordinates before classification) was scoped but
  deliberately not built — it requires `BoardCalibration` to carry a transform (today it's pure
  scalars: `cx`/`cy` + six radii) and a center-finding rewrite (today's center is just the
  midpoint of the double and triple ring's independently-fit `minEnclosingCircle` centers, which
  is itself biased under real tilt, not a fix) — real engineering effort that should only be
  spent once eval data (see below) shows the cheap warning isn't enough.
  `TurnScreen.jsx` also now shows a small always-on capture-guidance hint (`.turn-capture-hint`)
  near the file input, independent of any per-photo warning.
- **`geometry.NEAR_BOUNDARY_MIN_PX` is an absolute-pixel floor under `NEAR_BOUNDARY_TOLERANCE`'s
  percentage-of-radius design.** A pure percentage under-flags borderline hits on the two
  smallest-radius boundaries (`inner_bull_r`/`outer_bull_r`): documented call-to-call tip noise is
  ~5-15px regardless of which ring a tip lands near, but 3% of a small bull radius can be under
  2px — tighter than the noise itself. `is_near_boundary()` now takes
  `max(boundary_radius * NEAR_BOUNDARY_TOLERANCE, NEAR_BOUNDARY_MIN_PX)` per boundary, so the
  tolerance band is never narrower than the noise it exists to catch, at exactly the ring worth
  the most points (`inner_bull` = 50).
- **Crop-and-zoom precision refinement (`scoring._refine_tip()`)** is a second Claude pass over
  any dart the first pass flags uncertain — `near_boundary` (geometry-computed) or non-`"high"`
  `confidence` (Claude's own self-report). Rather than re-asking the same question on the same
  downscaled photo, `calibration.crop_around_point()` crops a small region of the **original,
  pre-resize upload** around the first pass's coordinate (radius = a fraction,
  `ZOOM_CROP_RADIUS_FRACTION`, of the calibrated double-ring radius — scales with however large
  the board appears in a given photo's framing, not a fixed pixel constant) and upscales it to
  `ZOOM_TARGET_SIZE`. This is what actually recovers precision: the first pass only ever sees the
  photo downscaled to `MAX_DIMENSION`, so a crop of the untouched original has real extra detail
  to offer, not just a bigger-looking copy of the same information. Claude is asked to relocate
  the same tip within that crop `ZOOM_ENSEMBLE_CALLS` times (default 3, odd so a median is always
  unambiguous) via `ZOOM_TIP_PROMPT`/`ZOOM_TIP_TOOL`/`ZoomedTip` (a minimal single-dart,
  crop-local schema — no confidence/segment, since this call exists purely to sharpen a
  coordinate, not re-judge anything else); the median of however many calls succeed is mapped
  back through the crop's offset/scale and the original resize's `scale` into the same
  resized-image coordinate space `classify_ring()`/`classify_segment()` already operate in, and
  ring/segment/score are recomputed from the refined coordinate. If the ensemble's individual
  readings disagree by more than `ZOOM_DISAGREEMENT_PX` (measured in the crop's own fixed pixel
  frame, so comparable across photos of any original resolution), the dart stays flagged
  `near_boundary` regardless of what the recomputed ring/segment says — persistent disagreement
  after zooming in is itself a signal worth surfacing, not something a median should paper over.
  `AnalyzedDart.zoom_refined` marks whether a dart went through this pass (transient/debug field,
  same never-persisted status as `tip_x`/`tip_y`). **Cost:** this is `ZOOM_ENSEMBLE_CALLS` extra
  Claude calls per uncertain dart, only in `SCORING_MODE=geometric` — an unambiguous high-
  confidence dart nowhere near a boundary costs nothing extra; a turn where most darts are
  borderline could cost several times its baseline API spend. `evals/run_eval.py`'s docstring
  flags this cost note for anyone running it repeatedly against a real photo set.
- **`evals/` is a scaffolded (not yet populated) accuracy eval harness** for comparing legacy vs.
  geometric scoring against hand-labeled ground truth — `evals/ground_truth.json` (currently
  empty `typical`/`stress` bucket lists — see `Plan.md` for why real photos are split this way:
  `typical` for deciding the eventual default, `stress` for validating fixes against deliberately
  tilted/cluttered photos) plus `evals/run_eval.py`, which calls `scoring.py`'s internal
  `_analyze_dartboard_photo_legacy`/`_analyze_dartboard_photo_geometric` directly against every
  listed photo and reports, per bucket: ring/segment/full match rate (aggregate and per ring
  type), tip-localization pixel error where ground truth includes `tip_x`/`tip_y`, each mode's
  uncertainty-flag precision/recall against actual mismatches, and geometric mode's
  fallback-to-legacy rate. Photo-to-ground-truth dart matching falls back to a
  descending-score pairing when tip coordinates aren't available on both sides — a known,
  documented scaffold limitation (see the function's docstring), not something to trust as exact
  once real data is in place. `evals/photos/{typical,stress}/` are gitignored (real captured
  photos, not source, same treatment as `backend/history.db`); `run_eval.py` and
  `ground_truth.json` itself are tracked. Running it with zero ground-truth entries (the current
  state) just reports that plainly rather than fabricating a result.
- **Persistence is SQLite**, one file at `backend/history.db` (gitignored, auto-created by
  `init_db()` on import). Four tables: `sessions`, `players` (one row per session per slot,
  `slot` is the player's index — currently always 0 or 1), `darts` (one row per dart per
  confirmed round-turn, has a `round` column), and `turns` (marks a `(session_id, slot,
  round)` as confirmed regardless of dart count — needed because a turn with zero visible
  darts leaves no rows in `darts`, and completion can't be inferred from an absent row).
  There is no ORM — all access is raw `sqlite3` via `get_conn()`, opened fresh per call.
  The player schema is slot-based rather than hardcoded to two named columns specifically so
  player count could be varied later without a migration — it was briefly built out to 2-4
  players before being reverted to a fixed 2 (`MIN_PLAYERS` / `MAX_PLAYERS` in `models.py`);
  don't reintroduce a player-count selector without the user asking again.
- **Sessions are same-day only, not permanent history.** `purge_stale_sessions()` hard-deletes
  any session (and its players/darts/turns rows) whose `created_at` date isn't today — called
  at process startup, on every `POST /api/game/start`, and on every `GET /api/history`. This
  is intentionally destructive: there is no archive, no "view last week's games." The sidebar
  and `/api/history` only ever need today's games, so that's the only thing kept. A user can
  also explicitly hard-delete any single session early via `DELETE /api/game/{session_id}`
  (`delete_session()`) — same destructive semantics, just triggered on demand instead of by
  day rollover, for trimming a sidebar that's gotten cluttered.
- **A match is turn-based across both players, best of a per-match `rounds_per_match` — not
  concurrent.** A session is created via `POST /api/game/start` with a `player_names` list
  (validated to exactly `MIN_PLAYERS`/`MAX_PLAYERS`, currently both 2), a `with_report` flag
  (see performance report below), and a `rounds` field (validated to `MIN_ROUNDS`-`MAX_ROUNDS`,
  currently 1-5, defaulting to `DEFAULT_ROUNDS` = 3) chosen via a dropdown on `SetupScreen`.
  Unlike `MIN_PLAYERS`/`MAX_PLAYERS`, round count is genuinely per-match, not a fixed global:
  it's persisted as the `rounds_per_match` column on the `sessions` row (added via an
  `ALTER TABLE ... ADD COLUMN` migration in `init_db()` for pre-existing `history.db` files,
  defaulting existing rows to `DEFAULT_ROUNDS`) and threaded through `GameSession`/
  `HistoryEntry`/`StartGameRequest` — every place that used to reference a global
  `ROUNDS_PER_MATCH` constant now takes `rounds_per_match` as a parameter instead
  (`build_round_summaries()`, `validate_round_or_400()`, etc.). The frontend mirrors
  `MIN_ROUNDS`/`MAX_ROUNDS`/`DEFAULT_ROUNDS` in `utils.js` and reads the chosen count back off
  `game.rounds_per_match` (see `RoundTracker.jsx`, `TurnScreen.jsx`) rather than a constant.
  For each round, each player's turn: `POST /api/game/{session_id}/analyze/{slot}` sends a
  photo to Claude and returns a *suggested* score — this does NOT persist anything. The
  frontend then lets the user manually correct the suggestion (segment/ring per dart,
  recomputing score client-side) before calling
  `POST /api/game/{session_id}/confirm/{slot}/{round_num}`, which is what actually writes to
  SQLite. This two-step analyze/confirm split is intentional: manual correction always happens
  before a score is locked in, so round/match winner computation never uses an uncorrected
  Claude guess.
- All round/winner state is derived, not stored redundantly: `build_round_summaries()` computes
  each round's per-player scores and round winner straight from `darts`/`turns`;
  `compute_rounds_won()` tallies non-tied round wins per player name; `compute_current_round()`
  returns the first round not yet finished by both players (or `rounds_per_match + 1` once the
  match is done); `compute_match_winner()` requires every round to have both players' scores
  before declaring a match winner (majority of round wins; a tie in rounds-won is a tied match).
- **Performance report** (`build_player_report()` / `MatchReport`): when a session was started
  with `with_report=True`, `load_session()` computes a per-player report once the match is
  complete, built from that player's `rounds: list[RoundResult]` (not a flattened dart list —
  `best_round` needs per-round scores, so `build_player_report(name, rounds)` flattens internally
  rather than taking pre-flattened darts). Fields: total darts/score/average; `ring_breakdown`
  (always all six ring types with a 0 count for any that never occurred — `RING_TYPES` is the
  canonical key order, so two players' breakdowns line up for direct comparison instead of one
  omitting keys the other has); `bullseye_count`; `favorite_segment`/`favorite_quadrant` (ties
  broken arbitrarily by dict iteration order — a known, undisclosed limitation, not something
  this pass fixed); `accuracy_rate` (% of darts that weren't `"missed"`); `favorite_ring` (the
  most-hit *scoring* ring type, i.e. excluding misses — a proxy for aiming style: mostly singles
  vs. going for triples); `best_round` (`BestRound{round, score}`, or `None` if the player somehow
  has no rounds); and `style_summary`, a single deterministic sentence assembled by
  `build_style_summary()` from `accuracy_rate` + `favorite_ring` + `favorite_quadrant` (template
  strings over real computed numbers, not an LLM-generated summary — keeps the report's "insight"
  line auditable and exactly as accurate as the underlying stats). The quadrant mapping
  (`QUADRANT_SEGMENTS` / `SEGMENT_TO_QUADRANT` / `QUADRANT_LABELS`) is a fixed lookup table, not
  anything derived from pixel position — segments are already read off the board by printed
  number independent of photo rotation (see `SCORE_PROMPT`), and a standard board's 20 segments
  (18° each) divide evenly into 4 compass quadrants of exactly 5 consecutive segments apiece in
  the board's standard clockwise order starting at 20. There's no dart-level x/y coordinate
  anywhere in this app — the quadrant a dart counts toward is entirely a function of its segment
  number. The frontend mirrors `QUADRANT_SEGMENTS`/`QUADRANT_LABELS` in `utils.js` purely for
  display labels — if the mapping ever changes, update both. `PerformanceReport.jsx` renders
  `style_summary` as a highlighted callout above the per-player stat line, followed by the
  accuracy rate, bullseye count (previously computed but never actually rendered — now fixed),
  ring breakdown, favorite segment/quadrant, and best round.
- `GET /api/game/{session_id}` and `GET /api/history` both read through `load_session()` /
  `list_history()` — there's no separate "history" data model, a finished session and a live
  in-progress session are the same row, just with `match_complete`/`winner`/`report` filled in
  once the match is done.
- `POST /api/score-dartboard` is a separate, standalone single-photo scoring endpoint
  (no session, no persistence) — kept from the original v1 spec for quick one-off testing
  via `/docs`.

**Frontend is a Vite + React app** (`frontend/`, component-based, no vanilla-JS state
machine anymore). Key pieces:
- `src/api.js` — thin fetch wrapper around every backend endpoint; `API_BASE` reads
  `import.meta.env.VITE_API_BASE` (a Vite build-time env var, set in `.env`/`.env.example` or
  the deployment platform's project settings) and falls back to `http://localhost:8000` for
  `npm run dev`. `frontend/.env.example` currently points at a deployed Railway backend URL —
  the backend has been deployed there out-of-band (no Railway config/Procfile checked into
  this repo), so treat that URL as informational, not something this repo provisions or
  manages.
- `src/utils.js` — `computeScore()` (client-side score calc mirroring the backend's rules),
  `getNextTurn(game)` (derives whose turn/round is next purely from the `GameSession`
  response — no separate client-side turn counter to drift out of sync with the server),
  plus display-only constants that mirror backend fixed values: `QUADRANT_SEGMENTS` /
  `QUADRANT_LABELS` (must match `reports.py`'s quadrant table), `RING_LABELS`, and
  `PLAYER_COLORS` (`["blue", "red"]` — slot 0 is always blue, slot 1 always red; this is a
  hardcoded convention, not a user-configurable color picker, and was deliberately kept that
  way when last touched).
- `src/App.jsx` — top-level layout (topbar + sidebar + main content) and screen selection:
  `SetupScreen` (no game) → `TurnScreen` (current round/slot, keyed by `${sessionId}-${round}-${slot}`
  so React remounts fresh state each turn) → `MatchResults` (once `game.match_complete`).
  Whenever a game is active, `RoundTracker` renders above the current screen.
- `src/components/RoundTracker.jsx` — a persistent glanceable strip above the active
  screen: colored player chips on either side and an R1/R2/.../R`ROUNDS_PER_MATCH` box in the
  middle showing which player won each round so far (colored dot), a tie (`=`), or not-yet-played
  (`—`) — all derived from `game.rounds`/`game.players`, no extra backend state needed.
- `src/components/PerformanceReport.jsx` — renders `game.report` (see backend section above)
  on the results screen when `game.with_report` is true; per player shows dart/score totals,
  ring breakdown, most-hit segment, and the favorite-quadrant headline stat.
- `src/components/Sidebar.jsx` — lists today's sessions from `/api/history`, refetched after
  every start/confirm/delete. Each entry has a delete (`×`) button (confirmed via
  `window.confirm`) that calls `DELETE /api/game/{session_id}`; deleting the currently-open
  session drops the user back to the setup screen. Collapses to a slide-in drawer under
  800px width.
- No service worker / offline install in this rewrite — the old vanilla app's cache-first
  service worker (caching `index.html`/`app.js`/`style.css` by static path) doesn't translate
  to Vite's content-hashed build output, and would go stale exactly the way the old one did.
  A correct PWA setup here would need `vite-plugin-pwa` (precaches the real hashed manifest at
  build time); not added since it wasn't asked for. `public/manifest.json` and icons are still
  present for tab/icon metadata but there's no install prompt without a service worker.

## Key constraints from the project spec

- The Anthropic API key must only ever live in the backend's `.env` — never in frontend
  code. CORS is wide open (`allow_origins=["*"]`) for local dev; tighten before any
  deployment.
- Manual score correction in the UI is considered essential, not optional — vision
  models aren't reliable on thin ring boundaries, so don't remove or bypass the
  analyze/confirm split described above.
- Out of scope for now: user accounts and a custom-*trained* CV model — the geometric scoring
  path's OpenCV usage (`calibration.py`) is classical, non-ML image processing (HSV masking,
  contour/circle fitting), no training/dataset/weights involved, so it doesn't cross this line.
  Deployment is now
  partially acted on — the backend has been deployed to Railway (out-of-band; no Railway
  config/IaC lives in this repo) and the frontend points at it via `VITE_API_BASE` — but CORS
  is still wide open (`allow_origins=["*"]`) and there's no auth, so treat this as a dev/demo
  deployment, not a hardened one. Multi-round play *is* in scope now — it was previously
  listed as out of scope until explicitly requested, and later evolved further: round count
  is no longer a single tuned constant, it's chosen per match (`MIN_ROUNDS`-`MAX_ROUNDS`,
  currently 1-5) and stored per-session as `rounds_per_match` — see the `GameSession`
  architecture bullet above before assuming there's still one global round count to tweak.
- History is intentionally same-day-only and destructive on rollover or explicit delete (see
  `purge_stale_sessions()` / `delete_session()` above) — don't reintroduce permanent
  cross-day history without the user asking again, since that was a deliberate scope
  decision, not an oversight.
- Player colors (blue/red) and the quadrant-based performance report were both added by
  explicit request and are intentionally simple: no color picker, no per-dart coordinates,
  no persistent cross-match analytics — just a fixed 2-color convention and a same-match
  segment-number-derived report.
