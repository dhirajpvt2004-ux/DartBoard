# DartSight Scoring Accuracy — Grounded Technical Performance Audit

Scope: `SCORING_MODE=legacy` and `SCORING_MODE=geometric` as implemented in
`backend/scoring.py`, `backend/geometry.py`, `backend/calibration.py`, `backend/models.py`,
cross-checked against `CLAUDE.md`'s claims and `evals/` state. No `Plan.md` file exists in
this repository — it was shared in chat only; `CLAUDE.md` itself says as much ("shared in
chat, not checked into the repo") everywhere it's referenced, and `git log --all` confirms
no such file was ever committed. Every claim below is checked against the code as it
currently stands, not against what comments say it does.

---

## 1. Legacy Mode — What's Actually Being Judged

`SCORE_PROMPT` (`scoring.py:39-86`) asks Claude to determine, per dart, **all four** of:
`segment` (1-20 or `"bullseye"`), `ring` (one of 6 categories), `score`, and `confidence` —
entirely by holistic visual judgment on the photo as sent. There is **no code-side
verification of any of these fields in legacy mode** — no calibration, no geometry, no
independent cross-check. Legacy mode's only uncertainty signal is Claude's own
self-reported `confidence`, with nothing validating that self-report against anything else.
This is architecturally different from geometric mode, which has `near_boundary` as a
second, code-computed signal independent of Claude's self-report (`geometry.py:74-88`) —
legacy mode structurally cannot have this, not because of a missing feature but because it
never computes anything to check confidence against.

**A previously-undocumented resize asymmetry:** `analyze_dartboard_photo()` (`scoring.py:336-339`)
calls `_analyze_dartboard_photo_legacy(image_bytes, content_type)` directly with the **raw,
unresized upload** when `SCORING_MODE=legacy` (the default). `resize_for_analysis()` is never
invoked in this path. Only geometric mode's fallback branch (`scoring.py:284`) passes
already-resized bytes into the legacy function — the top-level default dispatch does not.
Practically: legacy mode hands Claude whatever resolution the phone produced (often
3000-4000px+), and only the Anthropic API's own internal resize (also capped around 1568px
per `calibration.py:33-41`'s comment) ever downsamples it. Functionally this likely converges
to a similar effective resolution as geometric mode's deliberate `MAX_DIMENSION=1568` resize
once the photo exceeds that threshold, but the two paths get there differently (our own
`cv2.resize(..., INTER_AREA)` vs. whatever Anthropic's infrastructure does internally) — a
low-confidence, unverified difference, not a bug, but worth knowing this isn't actually
identical preprocessing between modes.

### Failure-mode partition (holistic judgment vs. prompt/schema issue)

**Purely holistic-judgment failure** (the majority case): ring and segment are 100%
Claude-judged in legacy mode with zero grounding in anything measured from the specific
photo. `SCORE_PROMPT` gives Claude *text* describing expected ring-radius ratios ("double
ring ~95-100%", "triple ring ~58-63%" — `scoring.py:60-65`) as a static hint, not a
calibration computed from that image. If Claude's visual sense of these proportions is
systematically off on a given photo (odd board proportions, unusual paint scheme, an angle
that visually foreshortens the triple ring), there is nothing in legacy mode that can catch
or correct it — this is a pure "the model's holistic judgment was wrong" failure with no
prompt/schema fix available short of re-prompting.

**Confirmed non-issue — schema isolation is real, not just documented as real.** I
independently verified `CLAUDE.md`'s schema-isolation claim rather than taking it at face
value:
- `SCORE_TOOL["input_schema"]` (`scoring.py:97-104`) is built from
  `LegacyScoreResult.model_json_schema()`, and `LegacyAnalyzedDart(Dart)` (`models.py:50-56`)
  adds only `confidence` — no `tip_x`/`tip_y`/`near_boundary` fields exist on that class at
  all, so they cannot appear in the generated JSON Schema Claude is constrained against.
- Defense-in-depth even if that constraint were ever imperfectly enforced upstream: none of
  `models.py`'s classes set `model_config = {"extra": "forbid"}`, so Pydantic's default
  behavior is to silently **drop** unrecognized keys on `.model_validate()`. Even in a
  hypothetical where Claude's raw JSON included stray `tip_x`/`tip_y` keys,
  `LegacyScoreResult.model_validate(raw)` (`scoring.py:218`) would discard them, and
  `AnalyzedDart(**dart.model_dump())` (`scoring.py:219`) only ever sees fields that survived
  onto `LegacyAnalyzedDart` (segment/ring/score/confidence). This is a genuinely
  double-enforced isolation, not a single point of failure.

---

## 2. Geometric Mode — Calibration Fragility

Walking `calibrate_board()` (`calibration.py:143-293`) step by step, identifying what
specific photo conditions break each stage, and whether the failure is logged or silent.

**Logging status, checked precisely:** all **six** early-`return None` paths now log a
reason-tagged `logger.warning()` (`calibration.py:154, 168, 188, 196, 208, 232, 271` — the
decode failure, zero ring contours, <3 top-level contours, <2 annuli, triple-not-smaller-
than-double, no bull disc, and radii-out-of-order cases). None of the six are silent at the
Python level. **But** — there is no `logging.basicConfig()` anywhere in this app (`main.py`
has none), so these rely on Python's default `logging.lastResort` handler, which does print
WARNING+ to stderr with zero configuration. Functionally they *are* visible in the uvicorn
console, but they are not persisted, not aggregated, and not correlated to a specific photo
(by design, per `CLAUDE.md`'s own reason-tagged-not-photo-id-tagged rationale) — "a
measurable failure rate" currently means "someone manually greps server stderr," not an
actual counter anywhere in the app.

**Step-by-step fragility, by specific condition:**

1. **HSV masking** (`RED_LOW1/HIGH1`, `RED_LOW2/HIGH2`, `GREEN_LOW/HIGH`,
   `calibration.py:20-25`) — breaks under non-standard lighting (warm/yellow indoor bulbs
   shifting green hue outside the 40-85 band; low-saturation/dim conditions dropping red
   below the `S>70` floor), faded/worn board paint (lower saturation), backlighting/glare, or
   a board using a non-standard ring color scheme (the app's own prompt hedges with "usually
   green"/"usually red" — `scoring.py:66-67` — the geometric path has no such hedge; a
   blue/black double-ring board would produce zero red/green contours and hit the
   `hierarchy is None` return).
2. **`MORPH_CLOSE` bridging** (`calibration.py:164`, fixed `7x7` kernel) — this fixed pixel
   size is only self-consistent *because* `resize_for_analysis()` always normalizes to
   `MAX_DIMENSION` first — a genuine positive property, not a coincidence. Could still
   over-bridge (merging a nearby real-world red object, e.g. wall decor, into the ring mask)
   or under-bridge (unusually wide wire gaps from a worn board, or wedge-boundary
   foreshortening under tilt).
3. **`RETR_CCOMP` two-level hierarchy assumption** — `CLAUDE.md` extensively documents the
   *clutter* failure mode (extra noise contours). A **distinct, previously-undocumented**
   failure mode is **occlusion-driven fragmentation**: a dart shaft crossing a thin ring band
   can locally sever that ring's contour into multiple disjoint top-level arcs instead of one
   closed annulus with a hole. This is not "more noise contours to filter out" — it can
   destroy the true double/triple ring's qualifying shape entirely, so the largest-two-with-
   a-hole heuristic (`calibration.py:194-203`) could then lock onto a fragment or an entirely
   wrong pair. Nothing in the code distinguishes "fragmented by occlusion" from "this is
   correctly identified" — there's no cross-check.
4. **Bull-disc search** (`calibration.py:220-233`, closest-remaining-contour within
   `triple_outer_r * 0.5`) — this is structurally most fragile in exactly the highest-stakes
   region: a genuinely well-played turn with darts clustered in or near the bull is exactly
   the scenario where the bull disc itself gets occluded by dart shafts, fragmenting it below
   `MIN_CONTOUR_AREA` or distorting its `minEnclosingCircle` radius via an eccentric occluded
   shape. **The calibration is least reliable precisely where scoring accuracy matters most
   (50-point inner bull) and precisely when a player is playing well enough to cluster darts
   there.**
5. **`inner_bull_r`'s red-only fallback is a genuinely different, more insidious failure
   mode than the other six.** `calibration.py:256` — `inner_bull_r = outer_bull_r * 0.5` — if
   the red-only contour search comes up empty (non-standard inner-bull color, or the
   inner bull occluded by a dart tip precisely where a good throw lands), this substitutes a
   **silent proportional guess** with **no `logger.warning()` call at all**, unlike every
   other approximation in this function. `calibrate_board()` still returns a "successful"
   `BoardCalibration` in this case — the caller has no way to know `inner_bull_r` was guessed
   rather than measured from the photo. This degrades calibration quality while looking like
   success, rather than failing loudly or falling back. This is worth fixing before anything
   else in this section, since it's the one failure mode that currently defeats the "turn
   silent failures into a countable rate" goal the other six logging calls achieve.

**Resize/coordinate-consistency regression check — confirmed not reintroduced.** I traced
the actual coordinate math rather than trusting the comment. In
`_analyze_dartboard_photo_geometric` (`scoring.py:272-333`): `resized_bytes, scale =
resize_for_analysis(image_bytes)` (`scoring.py:277`), then **both** `calibrate_board(resized_bytes)`
(`scoring.py:280`) **and** the tip-detection Claude call (`scoring.py:286`) operate on the
identical `resized_bytes` — the documented past bug (calibration against full-res while
Claude saw a smaller internal copy) cannot recur through this path, because both consumers
share one resized buffer. The only place original-resolution bytes re-enter is
`_refine_tip()`'s crop (`scoring.py:231-269`), which explicitly converts resized-space
coordinates to original-space (`resized_x / scale`, `scoring.py:246`) before cropping, and
maps the crop-local Claude answer back through `crop_scale` then `scale`
(`scoring.py:267-269`) before it's handed to `_classify_tip()`/`is_near_boundary()`, both of
which expect resized-space coordinates matching `cal`. I verified this round-trip is
dimensionally consistent (original→resized is a multiply by `scale`, resized→original is a
divide) — no coordinate-space bug was reintroduced by the crop-and-zoom addition.

One incidental positive: if `resize_for_analysis()` can't decode the bytes at all (returns
`(image_bytes, 1.0)` unchanged, `calibration.py:59-61`), `calibrate_board()` will also fail to
decode the same bytes and return `None`, triggering fallback to
`_analyze_dartboard_photo_legacy` with those same undecodable-by-OpenCV bytes
(`scoring.py:284`) — reasonable, not a bug: Claude's API may still accept formats (e.g. HEIC)
that `cv2.imdecode` can't handle without extra codecs, so this fallback doesn't block
scoring on a format OpenCV alone can't read.

---

## 3. ROTATION_OFFSET and Segment Math

`ROTATION_OFFSET = 0.0` (`geometry.py:29`), used identically in both `classify_segment()`
(`geometry.py:32-36`) and `_is_near_segment_boundary()` (`geometry.py:48-52`).

**Quantified: how much tilt/rotation flips a segment.** Wedges are 18° wide
(`SEGMENT_ORDER` has 20 entries, `geometry.py:28`). If the true in-photo wedge rotation is θ
degrees away from the code's assumed 0°, every computed angle is systematically offset by θ
in the code's coordinate frame:
- A dart truly at a wedge's dead center (9° from either true boundary) is still classified
  correctly as long as `|θ| < 9°` — comfortable margin for a reasonably upright photo.
- A dart truly **at** a physical wedge boundary gets misclassified for **any** `θ ≠ 0`,
  since the code's classification depends on which side of its *assumed* (unshifted)
  boundary the raw angle falls on.
- More precisely, and more importantly: `_is_near_segment_boundary()`'s ±3° flag
  (`SEGMENT_BOUNDARY_TOLERANCE_DEGREES = 3.0`, `geometry.py:45`) is checked against the
  code's *assumed* boundary locations, not the true (possibly θ-shifted) ones. Once `θ`
  exceeds roughly 3°, the flag itself starts **missing** genuinely-near-true-boundary darts,
  because it's checking proximity to the wrong angular location. **Any board rotation
  beyond ~3° in the photo silently degrades both the segment classification and the safety
  net meant to catch classification errors, simultaneously** — this is a compounding failure,
  not two independent ones.

**Is the one documented real-photo finding evidence of a structural tendency, or noise?**
`CLAUDE.md` reports 3 of 4 non-bullseye darts sitting within 0.3-2.4° of a wedge boundary on
the one real test photo. Taken at face value that's a 75% near-boundary rate; a uniform
random distribution of tip angles would put roughly 33% of darts within a 3°-of-each-side
band on an 18° wedge (6°/18°). 75% vs. an expected ~33% is suggestive that competent players'
throws cluster near sector boundaries more than chance would predict (dart strategy commonly
aims at specific wedge-pair boundaries, e.g. 20/1 or 19/3, when grouping for a triple) — but
**n=4 from one photo cannot statistically distinguish "real tendency" from "this specific
photo happened to land that way."** Treat it as a plausible hypothesis worth testing at
scale, not a proven property, exactly as `CLAUDE.md` itself already hedges it.

**Is there any signal in `calibration.py` that could replace the `ROTATION_OFFSET=0`
assumption?** No. `_ellipse_tilt_ratio()` (`calibration.py:131-140`) discards `cv2.fitEllipse`'s
third return value — the ellipse's fitted **angle** — which is unrelated to wedge rotation
in any case: it describes the tilt axis's orientation (which way the board leans toward/away
from the camera), not which numbered wedge sits at top. `calibrate_board()` extracts no
wedge-phase signal at all (no wire-pattern detection, no printed-number OCR, no
alternating-color-wedge phase detection). The honest answer is: **nothing currently computed
could substitute for the 0° assumption** — building that detector would be new surface, not
a tweak to something already half-built.

---

## 4. Boundary Detection & Zoom Refinement Pass

### `is_near_boundary()` tolerance vs. real board proportions

Using the app's own stated ring-radius ratios (`scoring.py:60-65`: double ring ≈100% of
`double_outer_r` by definition, triple ring ≈58-63%) and a representative calibrated
`double_outer_r` in resized-space (illustrative only — no calibration data exists yet, see
§5) of ~700px: `outer_bull_r` (~9% of a 170mm-radius board per standard dimensions) ≈ 63px,
`inner_bull_r` (~3.7%) ≈ 26px.

- At `double_outer_r`≈700px: 3% tolerance ≈ 21px — comfortably above the documented ~5-15px
  noise.
- At `triple_outer_r`≈420-440px: 3% tolerance ≈ 12-13px — squarely within the noise band,
  reasonably matched.
- At `outer_bull_r`≈63px: 3% tolerance ≈ 1.9px; at `inner_bull_r`≈26px: 3% ≈ 0.8px — **both
  far below the 5-15px noise floor before `NEAR_BOUNDARY_MIN_PX` existed.**

`NEAR_BOUNDARY_MIN_PX = 8.0` (`geometry.py:17`, `is_near_boundary()` at `geometry.py:87`)
fixes the direction of this problem but **only reaches the low end of the documented noise
range, not the high end.** If real noise commonly reaches 15px (the documented upper bound),
an 8px floor still under-flags roughly half of noise-driven boundary crossings at the two
bull rings, even after the fix. Raising it toward 12-15px would track the documented ceiling
more faithfully — **but this floor now has a second consequence it didn't have before this
session's refinement pass was added: `near_boundary` directly gates `_refine_tip()`
(`scoring.py:311`), so raising `NEAR_BOUNDARY_MIN_PX` doesn't just widen a UI hint, it
proportionally increases how many darts trigger the expensive zoom-refinement pass.** This
tension (§4 recommendation vs. §6 cost) needs to be resolved jointly, not independently.

### Segment-boundary tolerance — a new finding, not previously documented anywhere

Angular error from a fixed pixel displacement scales as `noise_px / r` (radians) — it is
**not constant across radii**, unlike the ring-boundary check. Converting the same ~15px
noise figure at different radii:
- At `r ≈ 700px` (near double ring): `15/700` rad ≈ **1.2°** — comfortably under the 3° flag.
- At `r ≈ 420px` (near triple ring): `15/420` rad ≈ **2.0°** — still under, reasonably matched.
- At `r ≈ 70-150px` (singles area just outside `outer_bull_r`): `15/70` rad ≈ **12.3°**,
  `15/150` rad ≈ **5.7°** — **both well above the fixed 3° flag.**

**`SEGMENT_BOUNDARY_TOLERANCE_DEGREES = 3.0` (`geometry.py:45`) is reasonably matched to
noise for darts near the outer rings, but structurally under-tolerant for darts landing in
the single area close to the bullseye — exactly where the same absolute pixel noise
translates into a much larger angular swing.** This is a distinct, previously-undocumented
gap from the ring-boundary tolerance issue above: it means a segment misclassification near
the bull's outer edge can go completely unflagged even though it's more likely to occur
there than near the board's rim.

### Zoom-refinement constants — unlike the tilt/HSV thresholds, these have *zero* documented empirical basis

`ZOOM_ENSEMBLE_CALLS = 3`, `ZOOM_DISAGREEMENT_PX = 20.0` (`scoring.py:158, 166`),
`ZOOM_TARGET_SIZE = 640`, `ZOOM_CROP_RADIUS_FRACTION = 0.08` (`calibration.py:74, 81`) were
all introduced this session and have never been run against a real photo. Unlike
`TILT_WARNING_ASPECT_RATIO_THRESHOLD` (`calibration.py:128`, explicitly commented
"provisional, not tuned against real photos yet") or the HSV thresholds (same explicit
caveat, `calibration.py:16-19`), `CLAUDE.md`'s description of the zoom pass does not apply
the same "provisional" framing to these four constants — a real documentation
inconsistency, since these are at least as unvalidated as the ones that do carry the
caveat. `ZOOM_DISAGREEMENT_PX = 20.0` in particular has no measurement behind it at all —
there is no data on what real call-to-call disagreement looks like *on a zoomed crop*
specifically (the ~5-15px figure was measured on the full, non-cropped board photo).

**A specific, code-level gap in the ensemble logic:** `_refine_tip()` (`scoring.py:252-259`)
loops `range(ZOOM_ENSEMBLE_CALLS)` and appends a sample only on success, swallowing
individual failures via a bare `except Exception` (`scoring.py:258-259`) without ever
retrying or requiring a minimum sample count. If 2 of 3 calls fail, `median()` runs on a
single sample, and `spread_px = max(math.hypot(sx-median_x, sy-median_y) for sx,sy in
samples)` (`scoring.py:265`) is trivially `0.0` for a one-element list — so
`still_disagreeing` (`scoring.py:269`) is **always `False`** in that regime. **The code
cannot distinguish "3-way agreement, genuinely reliable" from "1 sample survived because 2
API calls errored out, zero corroboration" — both produce an unflagged, confident-looking
result.** This is a real robustness gap worth closing (e.g. requiring ≥2 surviving samples
before trusting `still_disagreeing=False`, or flagging low-sample-count refinements
explicitly) before leaning further on this pass for precision.

**Confirmed: the documented persistence behavior is implemented correctly.** In
`_analyze_dartboard_photo_geometric` (`scoring.py:314-317`):
```python
tip_x, tip_y, still_disagreeing = refined
ring, segment = _classify_tip(tip_x, tip_y, cal)
near_boundary = geometry.is_near_boundary(tip_x, tip_y, cal) or still_disagreeing
```
`near_boundary` is explicitly OR'd with `still_disagreeing` — if ensemble disagreement
exceeds `ZOOM_DISAGREEMENT_PX`, the dart stays flagged regardless of what the recomputed
geometry says, exactly as `CLAUDE.md` documents. I traced this line by line and it does what
it claims — modulo the single-sample gap noted immediately above.

---

## 5. Eval Harness Readiness

**Stated plainly: `evals/ground_truth.json` is empty.** Both `typical` and `stress` buckets
are `[]` (confirmed by reading the file directly). `git log -p --all -- evals/ground_truth.json`
shows it was created in this exact empty state in commit `69bc324` ("Some final Updates")
and has never been touched since — there is no history of it being populated and later
cleared. `evals/photos/typical/` and `evals/photos/stress/` each contain only a `.gitkeep`
placeholder — zero photos.

**This blocks any quantified accuracy comparison.** I did not run `evals/run_eval.py`
against real data because there is none to run it against — running it in its current state
correctly and honestly prints "No ground-truth entries found... nothing to measure yet." I
am not going to estimate ring/segment/full-match rates, tip-localization error, or
fallback-to-legacy rates, because there is no artifact in this repository that supports any
such number. **Every accuracy claim in `CLAUDE.md` about geometric mode's behavior — the "3
of 4 non-bullseye darts wrong" segment finding, the "3 of 4 sat within 0.3-2.4° of a wedge
line" boundary finding, the coordinate-space-mismatch bug discovery — traces to one single
real photo, not a systematic test.** `CLAUDE.md` itself says this consistently ("validated
once against one real photo," "not yet a systematic test set") — that phrasing is accurate
and should be trusted over any temptation to treat these findings as settled properties of
the system.

**A concrete, actionable gap this audit surfaced:** `git show --stat a4b64b9` (the commit
titled "OpenCV updation for maths," which also introduced the "3 of 4" prose into
`CLAUDE.md`) shows it added `backend/sources/Media (11).jpeg` — a 2655×3540 JPEG, 1.1MB. This
is almost certainly **the** real photo behind every empirical claim in `CLAUDE.md`'s
geometric-scoring section. It still exists in the repo today, but **it was never copied into
`evals/photos/` and has no corresponding `evals/ground_truth.json` entry** — the one piece of
real evidence this whole feature rests on is sitting disconnected from the eval harness built
specifically to validate it. Wiring this one photo in (hand-labeling its darts' true
segment/ring, and ideally tip pixel coordinates) is a near-zero-cost first step that would
convert the app's single existing anecdote into the first real, reproducible eval-harness
entry — before capturing the full 15-20 photo set `CLAUDE.md`/the (unchecked-in) plan
describe.

---

## 6. Cost vs. Precision Tradeoff

**Call counts, traced directly from the code, not estimated:**
- Legacy mode: exactly 1 `_call_claude()` invocation per turn, regardless of dart count
  (`scoring.py:216-220`).
- Geometric mode, calibration fails: 1 OpenCV pass (no API cost) + falls back to legacy's 1
  call — same API cost as legacy, wasted local compute only.
- Geometric mode, calibration succeeds: 1 base tip-detection call
  (`scoring.py:286`), **plus, for every dart where `near_boundary or tip.confidence !=
  "high"` (`scoring.py:311`), up to `ZOOM_ENSEMBLE_CALLS` (3) additional calls
  unconditionally** — the loop in `_refine_tip()` (`scoring.py:253`) always attempts all 3,
  it does not short-circuit on early agreement.

**Worst case for a typical turn is not an edge case — it's close to what the one real data
point suggests is typical.** For 4 darts, if all 4 are flagged: `1 + 3×4 = 13` calls, a
**13× multiplier** over legacy's single call. Using the *documented* real-photo finding (3 of
4 non-bullseye darts were near-boundary) rather than a hypothetical worst case: a realistic
4-dart turn matching that one data point would be `1 + 3×3 = 10` calls — a **~10× multiplier
that isn't a pessimistic edge case, it's the closest thing to a measured expectation this
repo currently has.** This is a materially different framing than "worst case, rarely hit" —
if that one photo is at all representative of how competent players actually throw
(clustering near wedge and ring boundaries), a ~10× per-turn cost is closer to the median
case than the tail.

Every zoom call reuses `_call_claude()` with the **same** `CLAUDE_MODEL` and
`SCORE_OUTPUT_CONFIG = {"effort": "max"}` (`scoring.py:255`, same function as the base call)
— the smaller cropped image (640×640 JPEG vs. a full board photo) likely reduces image-token
cost per call, but every zoom call still runs at the same maximum-effort output tier as the
original multi-dart judgment call, for a task (locate one point in a small crop) that is
categorically narrower. I'm not going to invent a specific dollar figure here — no
token/pricing data was measured — but the qualitative point stands: cost isn't scaling down
with task narrowness the way it plausibly could.

**Given the stated priority is precision over cost, is there a case for lowering the trigger
threshold or raising `ZOOM_ENSEMBLE_CALLS` further?** Weak case, for a specific reason: §4
already found that the *current* `near_boundary` trigger is itself miscalibrated in two
directions (the 8px floor under-covers the documented 15px noise ceiling at the bull rings;
the fixed 3° segment tolerance under-covers noise near the bull entirely) — **lowering the
trigger threshold (making it fire on smaller boundary proximity) before fixing those
miscalibrations amounts to spending more API calls on a signal that isn't well-tuned yet.**
The more defensible "more precision" move, in priority order:
1. Fix `NEAR_BOUNDARY_MIN_PX` toward the documented 15px ceiling and give
   `SEGMENT_BOUNDARY_TOLERANCE_DEGREES` a radius-dependent (not fixed-degree) form — both are
   directly grounded in the one number this repo already trusts elsewhere, unlike a fresh
   "flag more" guess.
2. Fix the single-sample robustness gap in `_refine_tip()` (§4) — a turn where 2 of 3 zoom
   calls silently fail currently produces the exact same "resolved, not disagreeing" output
   as a genuine 3-way agreement. Raising `ZOOM_ENSEMBLE_CALLS` from 3 to 5 before fixing this
   spends more calls without fixing the actual robustness hole.
3. Only after both of those: consider raising `ZOOM_ENSEMBLE_CALLS` itself — diminishing
   returns on median stability (3→5 buys much less than 1→3 did) for linear extra cost.

---

## 7. Prioritized Fixes

Ranked by (measured-or-traceable impact) × (fix cost), with the technical reason tied to
actual code behavior. No numeric priority list exists in a tracked `Plan.md` to compare
against — the closest artifact is `CLAUDE.md`'s own architecture narrative, which is what
these are cross-referenced against instead.

1. **Wire the one existing real photo (`backend/sources/Media (11).jpeg`) into
   `evals/ground_truth.json`.** Near-zero cost, and it's the single highest-leverage action
   available: every other finding in this audit — including every existing claim in
   `CLAUDE.md` — is currently unfalsifiable because there's no reproducible artifact behind
   it. This should happen *before* any of the numbered items below, because several of them
   (particularly #2 and #3) are much easier to validate correctly once there's at least one
   real, run-able eval entry instead of zero.
2. **Log the silent `inner_bull_r` fallback** (`calibration.py:256`) — currently the one
   calibration approximation that returns a "successful" result while silently degrading
   accuracy at the highest-point ring, with no warning and no way for a caller to know it
   happened. This is a pure logging addition, not a behavior change, and it's inconsistent
   with the app's own stated goal (every other `calibrate_board()` failure is already
   reason-tagged) not to have it.
3. **Raise `NEAR_BOUNDARY_MIN_PX` toward the documented 15px noise ceiling, and make
   `SEGMENT_BOUNDARY_TOLERANCE_DEGREES` scale with radius instead of being a fixed 3°** — both
   are grounded directly in the one real noise figure this repo already trusts, and fixing
   them is a prerequisite (§6) to any decision about tuning the zoom-refinement trigger
   further, not an independent nice-to-have.
4. **Close the single-sample robustness gap in `_refine_tip()`** (`scoring.py:252-269`) —
   require a minimum surviving sample count (e.g. ≥2) before treating `still_disagreeing` as
   meaningful, since a median of 1 currently looks identical to a confident 3-way agreement.
5. **Apply the "provisional, not tuned against real photos" caveat consistently** to
   `ZOOM_ENSEMBLE_CALLS`/`ZOOM_DISAGREEMENT_PX`/`ZOOM_TARGET_SIZE`/`ZOOM_CROP_RADIUS_FRACTION`
   in `CLAUDE.md` — currently only the tilt and HSV thresholds carry this framing, even
   though the zoom constants have strictly less empirical grounding (zero, vs. "one photo").
   Documentation-only, but matters given how much weight `CLAUDE.md`'s narrative carries in
   this project.
6. **Perspective/tilt correction and rotation-offset auto-detection remain correctly
   deprioritized.** Nothing in this audit changes that — both require the eval harness (item
   #1) populated with enough real photos to justify the engineering cost, and neither has
   changed in feasibility since `CLAUDE.md` last described them as deliberately deferred.
   §3 does add one new fact worth carrying forward once that eval work starts: rotation
   tolerance failure and boundary-flag failure compound past ~3° of true rotation, so a
   rotation-tolerance validation check (reject/flag outside a few degrees) is cheap insurance
   worth having *before* full auto-detection, not after.
