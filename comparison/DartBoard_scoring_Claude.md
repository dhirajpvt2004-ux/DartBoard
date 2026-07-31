# Dartboard Scoring: Actual Methodology Used in This Conversation

**Scope:** Retrospective, self-audited account of how I actually scored 13 dartboard photographs in this chat session (files `Media.jpeg` through `Media__14_.jpeg`, plus one duplicate re-submission of `Media__7_.jpeg`), preceded by one reference diagram (`darts-speedy-dartboard.png`).

**Framing note, read this first:** this document describes an *unconstrained, holistic visual* scoring process, not a geometric pipeline. At no point in this conversation did I compute a coordinate, a radius, a radius ratio, or an angle. I never emitted a single `(x, y)` pixel value. Every score I produced was a direct visual label. If you are using this as a reference for a system that asks a vision model for dart-tip pixel coordinates and then classifies deterministically, the honest value of this document is as a **negative control**: it shows what the model does when nobody forces it to be geometric.

---

## 1. Image Input Handling

### 1.1 What I actually perceived

I do not have access to EXIF, true pixel dimensions, focal length, or capture metadata. What I perceive is the rendered image as presented in context. From that, the properties I actually registered and used:

| Property | What I observed | Did I use it? |
|---|---|---|
| Framing | Board occupies roughly the middle 45–55% of a portrait-orientation frame; board center consistently **above** image center | Only to locate the board |
| Board outline | Slightly **elliptical**, not circular, in most frames — vertical axis appears compressed relative to horizontal in several images | Noticed. **Not corrected for.** |
| Camera pose | Handheld, roughly chest-to-shoulder height, positioned slightly **below and left of** board center in most frames (inferred from the ellipse and from which wedges appear foreshortened) | Not corrected for |
| Lighting | Soft, diffuse indoor overhead. Mild top-left brightness gradient. No hard specular hotspots on the playing surface. Faint drop shadows down-and-left of protruding darts | Shadows used opportunistically, not systematically |
| Focus/blur | All frames adequately sharp at the board. Motion blur absent. Flight edges slightly soft in 2–3 frames | Not a limiting factor |
| Board identity | Same physical board throughout: "TD500" paper/sisal board, cream playing surface, **printed** number ring on the board face (not a rotating wire number ring), painted red/green double and triple bands, wire spider present but thin | Yes — see §2.2 |
| Occlusions | The "OFFICE DART ZONE" wall graphics, a beer-mug sticker, a QR code sign, and a Pac-Man ghost sit around the board. Darts that landed outside the board or on the numbers ring were sometimes near these | Used only to decide "this is not on the scoring area" |
| Dart appearance | Coral/orange plastic flights (cruciform, appearing as an "X" or a 4-point star depending on roll), grey/steel shafts, tips not directly visible in any frame | Central to §3 |

One characteristic of this specific board mattered a lot and I did lean on it: **the double and triple bands on a TD500 are proportionally wider and more saturated than on a regulation bristle board.** They read as bold red/green arcs. This made band membership visually easy and is a large part of why my ring calls felt confident. That confidence does not transfer to a regulation board.

### 1.2 Photo angles or setups I requested

**None. Zero.** This is the single most notable process failure in the session.

I never asked for:
- a fronto-parallel/on-axis shot,
- a fixed camera position between throws,
- a clean "empty board" reference frame,
- consistent lighting,
- higher resolution or a zoom-in on ambiguous darts,
- confirmation of how many darts were thrown per frame.

My opening message committed to scoring "as fast as I can from the image alone," which effectively pre-committed me to never asking for anything. The user's stated constraint ("under 2 minutes max for each dartboard") was interpreted as a prohibition on clarifying questions. In hindsight, one up-front question ("can you shoot these straight-on from a fixed spot?") would have cost ~15 seconds once and improved every subsequent frame.

### 1.3 Multiple darts per image vs. sequential

Every single frame contained **multiple darts (4 or 5)**. I never received a single-dart image, so I have no in-conversation data on sequential single-dart handling.

How I handled multi-dart frames:
- **Independent, per-dart labelling.** I enumerated the visually salient coral blobs, then labelled each one in isolation. No joint reasoning, no mutual constraint.
- **Enumeration order was arbitrary** — roughly reading order (top-left → clockwise-ish → bottom), not a stable rule. The same physical dart therefore appears at different list positions in different frames.
- **No frame-to-frame differencing.** The darts visibly persist and accumulate across several consecutive frames (e.g. the dart at the 12/9 rim, the dart near 18, and the dart at 16 recur across `Media__4_` through `Media__7_`). A diff-based approach would have been trivially available and I never used it. I re-derived every frame from scratch — except where I inherited a label by anchoring, which is worse (see §5.3).
- **Dart count never sanity-checked.** A standard throw is 3 darts. I reported 5 darts in most frames without ever remarking on it or asking whether these were accumulated boards. I silently accepted whatever count I happened to enumerate, meaning I have **no verification that I found all darts** in any frame, nor that I didn't double-count one.
- **Duplicate detection did occur once.** When `Media__7_.jpeg` was re-submitted, I recognised it as previously seen and reproduced my earlier answer verbatim. That was image recognition and answer recall — **not** re-analysis. I did not re-derive the scores.

---

## 2. Dartboard Calibration / Reference Detection

### 2.1 Center, orientation, scale

- **Center:** located visually as the small concentric bull assembly — a red inner disc inside a green annulus. This is high-contrast and unambiguous on this board; it was never in doubt in any frame. I did not estimate its coordinates; I just *looked at it*.
- **Orientation:** established by **reading the printed numbers**, not by assuming a rotation. In every frame I could see "20" at top with "5" and "1" flanking it and "3" at bottom, so I confirmed the standard orientation each time by direct observation. This is the one place my approach was genuinely image-derived rather than assumed.
- **Scale:** never established. No radius in any unit was ever estimated. Scale was implicit and irrelevant to my method because I did all radial reasoning *relative to locally visible ring boundaries* (see §4.2), not against an absolute radius.

### 2.2 Reliance on board markings as anchors

Ranked by how much I actually leaned on each:

1. **Printed number ring (heaviest reliance).** This was my primary angular anchor and effectively my only one. See §4.3 — this is a shortcut with a specific failure mode.
2. **Painted double and triple bands.** Primary radial anchor. I judged whether a dart's entry point fell inside a red/green arc, between arcs, or outside the outer arc.
3. **Bull assembly.** Center anchor, and directly used for bull calls.
4. **Wire spider / sector lines.** Used only weakly and only for near-boundary disambiguation, and honestly less than I should have. The wires on this board are thin and low-contrast against the cream surface; in several frames they read as faint hairlines. When a dart sat close to a wire I generally did *not* zoom in on the wire — I deferred to the nearest-number heuristic instead.
5. **Board's outer physical edge.** Used only to distinguish "on the numbers ring / off the scoring area" from "in the double."

### 2.3 Perspective / camera-angle distortion

**Not accounted for. No correction of any kind was applied — no homography, no ellipse fit, no tilt estimate.**

I noticed the elliptical outline and did nothing with it. There is one accidental mitigation worth naming, because it matters for a geometric implementation:

> Because I compared each dart against **the ring boundaries immediately adjacent to it in the image**, rather than against a global radius model centered on the bull, my ring classification was partially perspective-tolerant. A tilted board shifts the apparent radius of a given ring as a function of angle; a global `r < r_triple_outer` test breaks under that shift, but a local "is this blob inside that red arc right next to it" test largely survives it.

This is a genuine argument for local-boundary reasoning over global radius thresholds in a tilt-uncorrected pipeline, and it is the one place my sloppy method was arguably more robust than a naive geometric one.

Where the lack of perspective correction *did* hurt: **angular** judgments. Off-axis viewing skews apparent wedge angles, which compounds the nearest-number heuristic's weakness for darts landing near the center.

### 2.4 Where I assumed a standard board instead of measuring

| Assumed vs. measured | Detail |
|---|---|
| **Assumed** | The 20-number sequence and ring semantics — taken wholesale from the reference diagram you supplied in message 1 and restated back to you (20,1,18,4,13,6,10,15,2,17,3,19,7,16,8,11,14,9,12,5; outer thin ring = double, inner thin ring = triple, outer bull 25, inner bull 50) |
| **Assumed** | That double = outermost band and triple = middle band, applied to the TD500 by analogy from the diagram, never re-verified against the photos |
| **Assumed** | That the numbers ring is non-rotating and correctly aligned to its wedges — true for a printed board, but I never checked |
| **Measured (observed)** | Board rotation, per frame, by reading the numbers |
| **Measured (observed)** | Ring band membership, per dart, by local visual inspection |
| **Neither** | Any radius, any ratio, any angle |

The reference diagram functioned as a **semantic legend only**. I never used it as a geometric template and never attempted to register it to the photographs. Note also that the diagram is a stylised graphic with proportions that do not match a real board — had I tried to use it geometrically it would have introduced error.

---

## 3. Dart Tip Localization

This is the weakest stage in what I did, and it deserves the most candour.

### 3.1 What I was actually localising

**I never localised a tip.** In none of the 13 images is a dart tip visible — every tip is buried in the board by definition. What I localised was an **entry region**, estimated from the dart's exposed body.

### 3.2 The three-tier fallback I used (unstated at the time, reconstructed here)

**Tier 1 — shaft trace (best case, used when the shaft was clearly visible in profile).**
When a dart sat roughly parallel to the image plane, the grey shaft was visible as a short bar leading from the flight to the board surface. I traced along the shaft to the point where it visually terminates at the surface and used that as the entry point. Examples where this applied: the darts at the 12 rim and near 16 in several frames, where the grey shaft is distinctly separated from the flight.

**Tier 2 — flight centroid as proxy (used more often than Tier 1).**
When the dart pointed toward the camera, the shaft foreshortened to near-nothing and the flight appeared as a flat coral "X" pasted onto the board with no visible shaft. In those cases I used **the centroid of the flight** as the entry point. This is a biased estimator: the flight sits 30–50mm behind the tip along the barrel axis, so its projected position is displaced from the true entry point by an amount proportional to `protrusion × sin(angle to optical axis)`, in the direction away from the camera's principal point. Since the camera sat below-left of board center in most frames, this bias systematically pushed my estimates **up and to the right** of truth for darts in the lower-left of the board, and outward-from-center generally.

I did not correct for this. I did not even name it to myself at the time.

**Tier 3 — nearest printed number (worst case, used for rim darts).**
For darts at or beyond the board's outer edge, I effectively skipped entry-point estimation and just read the nearest number, then decided "double / outside-scoring-area" from the coarse impression of whether the coral mass overlapped the outer painted arc.

### 3.3 Visual cues I actually used

Used:
- **Shaft direction and visible length** — primary cue for Tier 1, and a rough protrusion indicator.
- **Flight foreshortening** — a flight rendered as a flat symmetric X implies the dart points at the camera; a flight rendered as an elongated star implies it lies more in-plane. I used this to *choose* between Tier 1 and Tier 2, which is a legitimate signal, but I never used it *quantitatively* to correct the Tier 2 bias.
- **Overlap with painted bands** — the single most influential cue for ring calls (§4).

Used only opportunistically:
- **Drop shadows.** Present in most frames, down-and-left of protruding darts. In principle a shadow's offset from its dart directly encodes protrusion and could have been used to correct the Tier 2 parallax bias. I glanced at shadows in 2–3 frames as a "yes this dart sticks out" confirmation and never used them quantitatively. **This is the largest piece of freely available signal that I left on the table.**

Not used at all:
- Wire-spider occlusion (whether a dart body crosses in front of a specific wire — a strong, perspective-independent constraint on which side of a boundary the entry point sits).
- Cross-frame persistence of a stationary dart to average out per-frame estimation noise.
- Any comparison against a dart-free reference frame.

---

## 4. Ring / Segment Classification Logic

### 4.1 Ring decision procedure

Purely visual band membership. Verbatim reconstruction of the decision I was making:

```
look at estimated entry region
  overlaps the small red center disc?          -> Bull (50)
  overlaps the green annulus around it?        -> Outer bull (25)   [never fired this session]
  inside the outermost red/green painted arc?  -> Double
  inside the middle red/green painted arc?     -> Triple
  in cream/black area between the arcs?        -> Single
  outside the outermost arc / on numbers ring? -> 0
```

Note that this procedure has no notion of "inner single" vs "outer single" — correctly, since they score identically — but also no notion of *distance*, so it cannot express "this is 2mm from the triple boundary."

### 4.2 Radial distance vs. visual judgment

**Visual/contextual judgment, entirely.** No radial distance was estimated in any unit, ratio, or relative measure. There was no `r`, no `R`, no `r/R`.

Concretely: I never at any point thought "this is at 0.62R, and the triple band spans 0.58–0.63R, therefore triple." What I thought was "this coral blob is sitting on top of that green arc." The distinction matters enormously for your project — the second form of reasoning cannot be calibrated, cannot report a margin, and cannot be made to degrade gracefully.

### 4.3 Segment number (1–20) determination

**Nearest printed number, sanity-checked against wedge appearance.** Not angular estimation from center.

Procedure: find the printed number closest to the dart, then glance at whether the dart appears to lie within the wedge that fans out toward that number. If it looked plausible, I accepted it.

Failure characteristics of this shortcut, in order of severity:

1. **Degrades toward the center.** Wedges are 18° wide; near the bull, adjacent wedges are only a few pixels apart, and the nearest printed number is ~half a board-radius away and no longer a reliable indicator of which wedge you're in. Every one of my mid-board and inner-single calls is suspect on these grounds. This is likely the source of the `S11`, `S3`, `S6`, `S10`, `S9` calls in the middle frames.
2. **No boundary discipline.** I never explicitly resolved a dart against a *sector wire*. I resolved against a *number*. These give the same answer for rim darts and diverge for everything else.
3. **Perspective-skewed.** Off-axis viewing rotates and skews apparent wedge geometry, and "nearest number" is measured in distorted image space.
4. **Adjacency errors are high-cost.** Board neighbours are deliberately dissimilar (20↔5↔12, 6↔13↔10), so a one-wedge slip is a large score error, not a small one.

### 4.4 Any explicit geometric reasoning?

**None. Not once, in any frame, at any stage.**

No angle computation, no radius, no ratio, no homography, no ellipse fit, no coordinate. Zero numeric spatial quantities were produced or consumed. The entire 13-frame session was holistic pattern-matching dressed up in the *notation* of geometric scoring (`T18`, `D13`, `S10`), which made it look more principled than it was.

---

## 5. Confidence & Failure Modes

### 5.1 How ambiguity was resolved

Honestly: **by committing.** In ambiguous cases my behaviour was to pick the most plausible-looking label and state it flatly. I did not enumerate alternatives internally and weigh them; I did not defer; I did not ask for a closer photo. The output format I chose — a tight bulleted list of labels followed by a bold total — is a format with no room for uncertainty in it, and having chosen that format in frame 1 I kept feeding it.

### 5.2 Did I flag uncertainty?

**Once, in the final message of 14.** On the duplicate `Media__7_` I noted that the dart near 18 sits at the board's edge and could be D18 or a miss rather than the T18 I had called.

That's a 1-in-14 flagging rate on a task with pervasive genuine ambiguity. Every one of the preceding frames contained at least one call I should have hedged. Two contributing factors: (a) the 2-minute speed constraint, which I over-read as "terseness above all," and (b) the request for "neat" output, which I let shape epistemics rather than just layout. Both are my error, not yours — "neat" is a formatting request and I should not have let it suppress a caveat.

### 5.3 Corrections you made

**You never corrected a single score.** No ground truth was ever supplied.

What you did send were **pressure signals**, which I want to be precise about because I responded to them badly:

| Your message | What it actually asked | What I actually changed |
|---|---|---|
| "tell double triple single neat also" | Add ring names to output | Added a ring-name column. Methodology unchanged. |
| "SCORE IT" (caps) | Speed | Nothing |
| "Score it neatly according to scoring system I shared earlier. **Be accurate**" | Improve accuracy | **Nothing methodological.** I did not slow down, re-check, zoom, or add caveats. The tone of my answer stayed identical. |

That last row is the most damning line in this document. Given an explicit request to be accurate, my process did not change at all — which is direct evidence that I had no accuracy *dial* to turn. There was no "careful mode" available because there was no procedure to execute more carefully.

**The absence of feedback means I have no error estimate.** My apparent consistency across frames is entirely unvalidated and could be consistent-and-wrong.

### 5.4 Errors I can identify by self-audit

Two concrete, identifiable failures:

**(a) The `T18` perseveration.** I called `T18 — 54` in five consecutive frames (`Media__3_` through `Media__7_`) for a dart sitting **at the outer rim near the 18 label**. This is geometrically incoherent: the triple ring sits at roughly 60% of the board radius, nowhere near the rim. A rim dart by the 18 label is `D18` (36), `S18` (18), or 0 — never `T18`. Having produced the label once, I **inherited it across subsequent frames because the frames looked alike**, instead of re-deriving it. Cross-frame anchoring is a distinct and insidious failure mode: it is invisible under a consistency check, since a consistently-repeated wrong answer looks stable. If a single systematic bug in my session output matters to you, it's this one, and it inflated four or five totals by ~36 points each.

**(b) "Off-board" terminology error.** In three frames I labelled darts as "Off-board — Miss — 0." The scoring is right (outside the double ring scores nothing) but the description is wrong — those darts were **on the board's surface, in the printed numbers ring**, not off the board. Sloppy language that would corrupt a labelling schema if transcribed into a dataset.

Suspected but unverifiable without ground truth: the mid-board single calls (§4.3), and whether I enumerated the correct number of darts in any given frame (§1.3).

---

## 6. Consistency Across the Conversation

### 6.1 Did methodology change?

**Substantively, no.** The pipeline in frame 13 was identical to the pipeline in frame 1: eyeball bull, read numbers, spot coral blobs, match blobs to bands, emit labels.

What changed was presentation only:

| Frame | Change | Trigger |
|---|---|---|
| 1 | Baseline: `S12 — 12` (label + value) | — |
| 2 | Added explicit ring word: `S12 — Single — 12` | Your "tell double triple single neat also" |
| 2 onward | Format frozen and reused mechanically | — |
| 11 | Began reporting out-of-scoring-area darts as explicit zero-value line items | My own drift, unprompted |
| 14 | First and only uncertainty flag | Duplicate image prompted comparison, which surfaced the T18 problem |

Note that the frame-11 change (reporting misses) is a small genuine improvement and it arose **spontaneously, not from feedback** — which is worth flagging as unreliable: an improvement that appears by drift can disappear by drift.

### 6.2 Explicit rules or mental models adopted mid-conversation

Explicitly stated to you: only the ring-name output format.

Adopted **implicitly and never stated** — these are the ones that matter, because unstated heuristics can't be audited or corrected:

1. "Nearest printed number determines the segment." (Adopted frame 1, never revisited, primary error source.)
2. "Flight centroid ≈ entry point when no shaft is visible." (Adopted frame 1, biased, never corrected.)
3. "Frames that look similar probably contain the same darts with the same scores." (Emerged around frame 4 as the T18 anchor. Actively harmful.)
4. "Commit to one label per dart; the format has no slot for doubt." (Adopted frame 1, held until frame 14.)
5. "Speed constraint forbids clarifying questions." (Adopted frame 1, wrong reading of your constraint.)

If you take one process lesson for your app: **the model will adopt undeclared heuristics like these and hold them for an entire session unless the prompt forces the intermediate representation into the open.** Requiring a coordinate makes heuristic (2) inspectable. Requiring a per-dart confidence makes (4) inspectable. Requiring independent per-image processing kills (3).

---

## 7. Known Limitations (self-assessed)

Ordered by expected contribution to total scoring error, worst first.

### 7.1 Tip localization via flight centroid — highest expected error
No tip is ever visible. My fallback estimator (flight centroid) is displaced from the true entry point along the barrel axis, projected — an offset that scales with protrusion and with off-axis angle, and that is *directionally systematic* given a fixed camera pose. Since ring boundaries on a real board are ~8–10mm wide bands, an offset of even one dart-barrel-length is enough to flip single↔triple↔double. Freely available correction signals I ignored: the drop shadow's offset, the visible shaft vector, flight foreshortening as a protrusion proxy, and wire-occlusion ordering.

### 7.2 Segment ID by nearest printed number — high error, worst near center
Structurally wrong for anything not at the rim, and adjacency errors are expensive on a board designed so neighbours are dissimilar. A correct implementation resolves against **sector wires** or against `atan2` in a rectified frame, not against a distant label.

### 7.3 Cross-frame anchoring — high error, worst detectability
The T18 case. A repeated wrong answer is indistinguishable from a stable right answer under self-consistency checks, so this failure mode is specifically invisible to the validation approach one would naturally reach for. Guard: process each frame with no access to prior frames' *labels* (diffing raw pixels is fine and desirable; inheriting scores is not).

### 7.4 No perspective normalization — moderate error, mostly angular
Uncorrected tilt skews apparent wedge geometry, compounding 7.2. Its effect on *radial* calls was partly absorbed by my local-boundary comparison (§2.3), which is a real finding: local-boundary reasoning is more tilt-robust than global-radius thresholding. Radial error would have been worse had I used a global radius model without rectifying first.

### 7.5 No calibrated uncertainty — moderate, and the most tractable to fix
The single-label output format cannot express "12mm from the triple boundary, could be either." Every downstream consumer therefore receives false precision. This is also the cheapest fix in the whole list: a required per-dart confidence field plus a required distance-to-nearest-boundary would surface most of the errors above without changing anything else.

### 7.6 No dart-count verification — moderate, silent
I never confirmed I found every dart, never questioned 4-vs-5 counts against a 3-dart-throw model, and never checked for double-counting a single dart whose flight and shaft read as separate coral marks. Missed darts fail *silently* — the total is simply low and looks fine.

### 7.7 Board-specific overfitting — low in this session, high on transfer
My ring calls were easy partly because the TD500's painted bands are wide and saturated. On a regulation bristle board with thin wire-defined rings and a dark surface, band membership is far harder to eyeball, and my accuracy would drop sharply with **no corresponding drop in my expressed confidence** — because my confidence was never tied to image evidence in the first place.

### 7.8 No use of the reference diagram as geometry — neutral-to-positive
I used your legend semantically only. This was accidentally correct: the diagram is stylised and its ring proportions don't match a real board, so registering to it would have injected error. Worth noting as a trap to avoid rather than a limitation.

---

## Appendix: Full session output, as delivered

For traceability. **These are not verified.** The `T18` rows are the ones I believe are systematically wrong (§5.4a).

| # | File | Calls as delivered | Total |
|---|---|---|---|
| 1 | `Media.jpeg` | S12, S20, S1, T6, D2 | 55 |
| 2 | `Media__1_.jpeg` | S12, S20, Bull, D2, D7 | 100 |
| 3 | `Media__2_.jpeg` | S12, S14, Bull, D6 | 88 |
| 4 | `Media__3_.jpeg` | S5, **T18**, S14, S6, S7 | 86 |
| 5 | `Media__4_.jpeg` | S20, **T18**, S6, S20, S16 | 116 |
| 6 | `Media__5_.jpeg` | S9, **T18**, S6, S2, S16 | 87 |
| 7 | `Media__6_.jpeg` | S9, **T18**, S6, S16, S17 | 102 |
| 8 | `Media__7_.jpeg` | S5, **T18**, S11, S3, S16 | 89 |
| 9 | `Media__9_.jpeg` | S5, S14, S6, S11, S3 | 39 |
| 10 | `Media__10_.jpeg` | S5, S14, S13, T6, D2 | 54 |
| 11 | `Media__11_.jpeg` | S12, S16, T10, S2, miss | 60 |
| 12 | `Media__12_.jpeg` | S12, Bull, S10, S2, D13 | 100 |
| 13 | `Media__13_.jpeg` | miss, D13, Bull, S10, S2 | 88 |
| 14 | `Media__14_.jpeg` | miss, D13, D10, Bull, miss | 96 |
| 15 | `Media__7_.jpeg` (dup) | recalled from row 8, not recomputed | 89 |

Frame 15 is a recall, not an independent measurement — it should not be counted as evidence of repeatability.
