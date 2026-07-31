# Dartboard Photo Scoring Methodology Used in This Conversation

> **Scope note:** This document describes the operational methodology evidenced by my responses in this chat: what information I used, what shortcuts and assumptions were apparent, and where the results were inconsistent. It does **not** reproduce private internal chain-of-thought. Importantly, I did **not** run a computer-vision pipeline, extract dart-tip pixel coordinates, fit circles/ellipses, perform perspective correction, or calculate polar coordinates during these scoring responses. The scoring was primarily based on direct visual interpretation of each supplied image.

---

## 1. Image Input Handling

### 1.1 What information was available from the images

The images showed a physical dartboard photographed approximately front-on. The useful visible features included:

- the complete or nearly complete circular scoring area;
- the numbered sectors around the board;
- radial wire boundaries separating the 20 sectors;
- the outer double ring;
- the inner triple ring;
- the green outer bull and red inner bull;
- red/orange darts, which contrasted strongly with the board;
- dart shafts and flights;
- shadows cast by darts onto the board;
- the board's surrounding non-scoring backing;
- labels such as the image/round numbers above the board.

The photographs generally had sufficient resolution to visually distinguish the major scoring regions. Lighting was relatively bright, although dart shadows and the three-dimensional angle of the darts occasionally complicated identification of the actual board-entry point.

The board was generally close to frontal, but not mathematically guaranteed to be perpendicular to the camera. I treated it as sufficiently front-facing for visual scoring.

### 1.2 Resolution handling

I did **not** explicitly measure or use image resolution as part of scoring.

Although the supplied images were high enough resolution for detailed visual inspection, I did not implement logic such as:

```text id="ixm3e6"
image_width = W
image_height = H
board_center = (cx, cy)
dart_tip = (x, y)
```

No image-rescaling normalization, crop normalization, or resolution-independent coordinate system was explicitly constructed.

### 1.3 Camera angle

I did not request that you:

- photograph the board from an exact distance;
- centre the camera on the bull;
- keep the optical axis perpendicular to the board;
- provide a calibration marker;
- provide an undistorted reference image;
- photograph each dart separately.

Instead, I accepted the supplied photographs directly.

The photos were visually close enough to frontal that I implicitly treated the board geometry as approximately circular rather than explicitly correcting perspective.

### 1.4 Lighting and shadows

Darts produced visible shadows in several photographs.

I implicitly used the physical dart itself rather than its shadow as the scoring object. However, no explicit shadow-removal algorithm was applied.

This matters because a dart leaning substantially away from the board can have:

- a flight far from its actual scoring location;
- a shaft crossing another sector;
- a shadow crossing multiple sectors.

The scoring point should therefore be the **entry point of the dart into the board**, not the centre of its flight or the visible end of its shaft.

### 1.5 Multiple darts

The images generally contained **five darts simultaneously**.

I attempted to identify all visible darts independently and then returned results in the form:

```text id="o1cmm7"
Dart 1 → scoring region → score
Dart 2 → scoring region → score
...
Total
```

There was no temporal tracking between images.

In other words, I did not identify a persistent physical dart as "Dart 1" across multiple rounds. The numbering in the tables was simply an enumeration of the darts visible in that particular image.

### 1.6 Sequential images

Each new photograph was treated as a new board state.

Previous images helped establish the general appearance and scoring convention of this particular board, but I did not perform image registration such as:

```text id="ahpfcu"
previous_image → align → current_image → detect changed dart positions
```

Nor did I subtract one image from another to locate newly added, removed, or moved darts.

---

## 2. Dartboard Calibration / Reference Detection

### 2.1 Initial scoring reference

At the start, you supplied an explanatory dartboard image showing:

- normal/single areas;
- double ring;
- triple ring;
- outer bull;
- inner bull.

I translated that into the scoring rules:

```text id="6t4v12"
Single = sector value × 1
Double = sector value × 2
Triple = sector value × 3
Outer bull = 25
Inner bull = 50
Miss = 0
```

That reference established the interpretation used throughout the conversation.

### 2.2 Board centre

The bullseye was the implicit centre of the board.

I visually used the central red/green bull assembly as the reference point from which the sectors radiate.

I did **not** calculate an exact centre such as:

```text id="00iczz"
C = (cx, cy)
```

through circle detection, segmentation, or pixel measurement.

The centre was recognized visually from the board itself.

### 2.3 Orientation

The visible number sequence provided orientation.

The board had:

- **20 at the top**;
- 3 at the bottom;
- standard surrounding sector ordering.

Thus the visible numbers and radial wires were sufficient to identify each wedge.

I did not calculate a formal rotation angle.

For example, there was no operation equivalent to:

```text id="dsb371"
theta_offset = angle(center → top-of-20-sector)
```

Instead, orientation was inferred directly from the visible board.

### 2.4 Scale

I did not calculate board radius in pixels.

There was no explicit:

```text id="g5w2fh"
R_board = distance(center, outer_double_boundary)
```

or normalization such as:

```text id="9ckamw"
r_normalized = distance(dart_tip, center) / R_board
```

The ring positions were judged from the visible wires and coloured bands.

### 2.5 Calibration anchors

The following visible features acted as **implicit visual anchors**:

- bullseye;
- radial wires;
- double ring;
- triple ring;
- board circumference;
- printed sector numbers.

These were the primary features that made visual scoring possible.

However, they were not converted into numerical geometry.

### 2.6 Perspective correction

No explicit perspective correction was performed.

Specifically, I did not:

1. detect the board boundary as an ellipse;
2. estimate a homography;
3. rectify the board into a front-facing circle;
4. score darts in rectified coordinates.

Because the photographs were reasonably frontal, I effectively assumed perspective distortion was small enough for visual interpretation.

That is a shortcut rather than a robust calibration procedure.

### 2.7 Standard-layout assumptions

Yes. I implicitly relied on the standard dartboard arrangement where useful.

The visible numbers made the actual board orientation clear, so I was not blindly assuming that 20 was at the top. But knowledge of standard dartboard structure made interpreting the wedges easier.

The standard clockwise sequence is:

```text id="sh1j50"
20, 1, 18, 4, 13, 6, 10, 15, 2, 17,
3, 19, 7, 16, 8, 11, 14, 9, 12, 5
```

I did not explicitly reconstruct this sequence computationally for each image.

---

## 3. Dart Tip Localization

### 3.1 What actually mattered

The critical location is where the dart **enters the board**.

A dart consists visually of approximately:

```text id="jca7ok"
flight → shaft → point/tip → board-entry location
```

Because the dart can lean away from the board, the flight can be substantially displaced from the scoring point.

### 3.2 No pixel-level tip detection

I did **not** calculate dart-tip coordinates.

There was no CV procedure such as:

```text id="krghzo"
red-mask detection
→ connected components
→ dart-axis estimation
→ line fitting
→ board intersection
→ tip coordinate
```

Nor did I manually report coordinates such as:

```text id="mw5f11"
tip = (812, 643)
```

All localization was visual.

### 3.3 Distinguishing flight from scoring location

The red/orange flights were visually prominent, but the scoring location was inferred from the narrower shaft/tip region contacting the board.

Conceptually, the visual interpretation was:

```text id="p4gs7i"
flight
   ↓
shaft direction
   ↓
follow shaft toward board
   ↓
board-entry point
   ↓
classify region containing entry point
```

This distinction was important for darts leaning significantly outward.

### 3.4 Useful visual cues

The useful cues included:

- orientation of the shaft;
- point at which the shaft visually disappears into the board;
- relationship between that point and nearby wires;
- coloured ring immediately underneath the entry point;
- radial wedge containing that point;
- dart shadow, mainly as a secondary depth/orientation cue;
- whether the dart appeared physically outside the scoring circumference.

### 3.5 Darts outside the board

Several darts appeared embedded in the backing or outside the active scoring region.

I classified those as:

```text id="dnq1xa"
Miss = 0
```

even when they were visually close to a printed number.

For example, some responses used descriptions such as:

```text id="ynuup3"
Miss / outside near 14
Miss / outside near 16
Miss / outside board near 5
```

The nearby number was descriptive; it did not contribute points.

### 3.6 Overlap and centre darts

Darts around the bull were especially difficult because the red dart components could overlap the red inner bull.

The correct classification depends on the exact **entry point**, not the visible flight or the portion of the shaft projected across the bull.

This became one of the clearest failure modes in the conversation.

---

## 4. Ring / Segment Classification Logic

### 4.1 Classification hierarchy

For each dart, the practical task was:

```text id="w7lhy6"
1. Find approximate board-entry point.
2. Determine whether it is on the scoring board.
3. Determine sector.
4. Determine radial scoring zone.
5. Apply multiplier/value.
6. Sum all darts.
```

### 4.2 Ring identification

Ring classification was based primarily on the visible coloured bands and wires.

From outside toward the centre:

```text id="j412ss"
Outside board → 0

Outer double ring → 2 × sector

Outer single region → 1 × sector

Triple ring → 3 × sector

Inner single region → 1 × sector

Outer bull → 25

Inner bull → 50
```

The outer double and inner triple bands were narrow, so small localization errors could change the score substantially.

### 4.3 Visual rather than radial classification

I did **not** use explicit radial-distance thresholds.

A robust geometric implementation might calculate:

```text id="u1ztn2"
dx = tip_x - center_x
dy = tip_y - center_y

r = sqrt(dx² + dy²)
theta = atan2(dy, dx)
```

and classify `r` against measured ring radii.

That was **not** what occurred in these responses.

Instead, I visually judged whether the entry point appeared:

- inside the outer coloured ring;
- inside the triple band;
- in a normal single region;
- in the green outer bull;
- in the red inner bull.

### 4.4 Sector identification

Sector numbers were determined primarily from:

- the wedge containing the entry point;
- its radial wire boundaries;
- the corresponding printed number.

This was not simply "use whichever number is physically closest to the flight."

The wedge boundaries matter because a dart can lean into the visual area of an adjacent number while its tip is actually in another wedge.

### 4.5 No explicit angular calculation

I did not calculate sector angle numerically.

For a calibrated implementation, each sector occupies approximately:

```text id="gp2mlz"
360° / 20 = 18°
```

and the dart angle could be mapped into the sector sequence.

That method was not used explicitly here.

### 4.6 Double classification

If the board-entry point visually intersected the outer narrow coloured scoring band, I classified it as:

```text id="qcn8l7"
Dn = 2n
```

Examples returned during the conversation included:

```text id="p9ftov"
D18 = 36
D13 = 26
D9  = 18
D5  = 10
D3  = 6
D2  = 4
```

### 4.7 Triple classification

If the entry point appeared in the narrow inner coloured ring, I classified it as:

```text id="foogyx"
Tn = 3n
```

Examples included:

```text id="x7xixh"
T12 = 36
T1  = 3
```

The triple ring was a particularly error-sensitive region because a small positional difference turns a triple into a single.

### 4.8 Bull classification

The centre contains two scoring regions:

```text id="ihxk62"
Outer bull = 25
Inner bull = 50
```

I visually classified centre darts based on whether the apparent entry point was in the central red region or surrounding green region.

This classification was **not consistently reliable**, as demonstrated later in the conversation.

### 4.9 Arithmetic

After classification, arithmetic was straightforward.

For example:

```text id="ysrj4b"
D9  = 9 × 2  = 18
D13 = 13 × 2 = 26
S10 = 10
D3  = 3 × 2  = 6
```

The major source of error was therefore generally **localization/classification**, not multiplication.

---

## 5. Confidence & Failure Modes

### 5.1 Confidence was not reported explicitly

A significant weakness was that I generally committed to a single classification even when the image contained potential ambiguity.

I did not provide confidence scores such as:

```text id="12thhf"
D13: 95%
S13: 5%
```

or:

```text id="wy2s8m"
Bull classification uncertain:
outer bull ~60%
inner bull ~40%
```

This made uncertain visual judgments appear more definitive than they actually were.

### 5.2 First-board inconsistency

The first dartboard image is an important example.

My initial response gave only:

```text id="iz5hi5"
101
```

without a dart-by-dart breakdown.

When you requested individual scores, I gave:

```text id="xu2xxz"
D12 = 24
S20 = 20
Inner bull = 50
S7 = 7
S2 = 2

Total = 103
```

I explicitly acknowledged that the earlier **101 was incorrect**.

When the **same image** was then presented again, I classified it as:

```text id="u96l9u"
D12 = 24
D20 = 40
Inner bull = 50
D7 = 14
S2 = 2

Total = 130
```

That is a substantial inconsistency.

The changed classifications were:

```text id="lr20l3"
20: S20 → D20
7:  S7  → D7
```

This demonstrates that my early visual method did not reliably determine whether the dart entry point was inside the narrow double ring.

It also shows why dart-by-dart output is valuable: a total alone hides classification mistakes.

### 5.3 Repeated-image bull inconsistency

An even clearer example occurred near the end.

For the board labelled **14**, I initially returned:

```text id="mxcs25"
D9 = 18
D13 = 26
Inner bull = 50
S10 = 10
D3 = 6

Total = 110
```

When effectively the same board image was supplied again, I returned:

```text id="nlx656"
D9 = 18
D13 = 26
Outer bull = 25
S10 = 10
D3 = 6

Total = 85
```

The only changed classification was:

```text id="d2ug27"
Inner bull: 50
        ↓
Outer bull: 25
```

resulting in a **25-point difference on the same visual evidence**.

This is direct evidence that bull classification by visual inspection was not stable enough.

### 5.4 Near-wire darts

A dart very close to a wire creates a binary classification problem:

```text id="l5m2ll"
one side → S10
other side → S6

or

inside double → D18
outside double → S18
```

Without pixel-level inspection of the actual point-wire relationship, the classification can be wrong.

The narrow double/triple rings amplify this problem.

### 5.5 Leaning darts

If a dart is heavily angled, the flight can be several centimetres away in image space from the tip.

A naïve "classify the centre of the red dart shape" approach would therefore be incorrect.

I attempted to infer the entry point from the shaft, but this was visual rather than geometric.

### 5.6 Shadows

A shaft shadow can resemble an extension of the shaft.

This can make the apparent direction of the dart less obvious, particularly when:

- the shaft is dark;
- the board wedge is dark;
- the shadow overlaps a wire.

No explicit shadow segmentation was used.

### 5.7 Wire ambiguity

The scoring rule requires determining which side of a wire contains the dart tip.

My answers did not explicitly distinguish:

```text id="pkbp70"
clearly inside region
```

from:

```text id="l3o1br"
appears on/very close to wire
```

That is a weakness.

### 5.8 No uncertainty escalation

When a classification was visually marginal, I did not ask for:

- a close-up;
- another camera angle;
- a side view;
- a higher-resolution crop.

Instead, I generally selected one score.

For a technical scoring system, that behaviour should be replaced by explicit uncertainty handling.

---

## 6. Consistency Across the Conversation

### 6.1 Initial output style

The first scoring response was simply:

```text id="sg0r47"
Score: 101
```

This was inadequate for validation because there was no way to see how each dart contributed.

### 6.2 Change after your feedback

You then asked:

> "Give me neat score for each dart bro"

After that, I adopted a consistent presentation format:

```text id="iucjy0"
| Dart | Hit | Score |
|------|-----|------:|
| ...  | ... | ...   |

Total = ...
```

This was an important methodological improvement because every result became auditable.

### 6.3 Scoring notation

I began using explicit notation such as:

```text id="0mgsez"
S12 = Single 12
D12 = Double 12
T12 = Triple 12
```

and separate bull classifications.

That notation remained broadly consistent afterward.

### 6.4 Mental model that emerged

The operational model became:

```text id="d3to36"
VISIBLE DART
    ↓
find board-entry end of dart
    ↓
is it inside scoring circumference?
    ├── no → MISS = 0
    └── yes
         ↓
identify wedge from wires/numbers
         ↓
identify radial ring visually
         ↓
S / D / T / outer bull / inner bull
         ↓
convert to points
         ↓
sum all five darts
```

This was the effective workflow, but it remained visual rather than coordinate-based.

### 6.5 What did not improve technically

Despite increasingly structured output, I did **not** introduce:

- automated board detection;
- image rectification;
- tip segmentation;
- coordinate extraction;
- ring-radius measurement;
- sector-angle calculation;
- confidence scores;
- consistency checking against repeated images.

Thus the output formatting became more systematic, but the underlying localization remained approximate.

### 6.6 Missing cross-image consistency validation

The repeated-image contradictions reveal another missing step.

A robust process should have detected:

```text id="v58i4t"
same/sufficiently similar image
→ same dart coordinates
→ same classifications
→ same total
```

I did not perform such a consistency check.

Consequently, the same image could receive different scores in separate turns.

---

## 7. Known Limitations (Self-Assessed)

### 7.1 Weakest link: dart-entry localization

The largest technical weakness is determining the exact point where a dart enters the board.

Everything downstream depends on:

```text id="sg09al"
P_tip = (x, y)
```

If that point is wrong by even a small amount, a dart can switch between:

```text id="6rfapy"
single ↔ double
single ↔ triple
sector A ↔ sector B
outer bull ↔ inner bull
board ↔ miss
```

The conversation demonstrates exactly this problem.

### 7.2 Narrow scoring rings

Double and triple rings are thin relative to the board radius.

Therefore an error of only a few pixels in a high-resolution image can potentially change:

```text id="mma8n0"
S20 = 20
```

into:

```text id="kbv4nx"
D20 = 40
```

or:

```text id="0k59dr"
T20 = 60
```

The first repeated image showed this problem directly with the S20/D20 and S7/D7 inconsistencies.

### 7.3 Bullseye classification

The bull is small, and the dart itself can obscure the relevant region.

The repeated board-14 image produced both:

```text id="3qtna2"
Inner bull = 50
```

and:

```text id="y5oqua"
Outer bull = 25
```

for essentially the same visual input.

That is one of the strongest pieces of evidence that a geometric/pixel-level method is required.

### 7.4 Perspective distortion

Even mild camera perspective turns a circular board into an ellipse in image coordinates.

Without rectification, a simple radial model would be inaccurate:

```text id="5bac3l"
distance(center, tip)
```

is not directly comparable across all directions if the board is perspectively distorted.

I avoided explicit radial calculations, but visual judgment itself is still affected by perspective.

### 7.5 Dart occlusion

The dart can obscure:

- the exact hole;
- a wire;
- the coloured ring;
- the bull boundary.

A single image may therefore contain insufficient evidence for a perfectly reliable score.

### 7.6 Flight location is misleading

The flight is the largest and most visible part of the dart, but it is usually the **least useful point for scoring**.

A reliable system must infer the shaft axis and find its board intersection rather than classify the flight's location.

### 7.7 No explicit wire-side test

A production system should determine whether the tip lies on one side or another of a detected wire.

My visual scoring lacked a formal test such as:

```text id="878wkk"
distance(tip, boundary) < uncertainty_threshold
→ mark classification uncertain
```

### 7.8 No confidence model

Every output was presented as categorical.

A better representation would be:

```text id="pe4nhh"
dart_3:
    primary: D18
    confidence: 0.93
    alternative: S18
    alternative_confidence: 0.07
```

For extremely ambiguous cases:

```text id="zsz9sv"
confidence < threshold
→ request human confirmation
```

### 7.9 No geometric calibration

The scoring responses did not use the more robust pipeline:

```text id="7mace0"
IMAGE
  ↓
detect board
  ↓
detect bull centre
  ↓
detect outer boundary
  ↓
estimate ellipse/homography
  ↓
perspective rectify
  ↓
detect ring boundaries
  ↓
detect radial sector wires
  ↓
detect each dart
  ↓
estimate dart axis
  ↓
find board-entry point
  ↓
convert point to polar coordinates
  ↓
classify sector + ring
  ↓
calculate score
```

Instead, most of these stages were collapsed into human-like visual interpretation.

### 7.10 Recommended geometric representation

For a technical implementation, after perspective rectification, each tip should be represented relative to the board centre:

```text id="wg263x"
dx = x_tip - cx
dy = y_tip - cy

r = sqrt(dx² + dy²)
θ = atan2(dy, dx)
```

Then:

```text id="ewh03j"
θ → sector number
r → scoring ring
```

The ring boundaries should preferably be detected from the **actual photographed board**, rather than hard-coded from nominal dartboard proportions.

### 7.11 Recommended tip detection

Because the darts in these photographs have highly visible red/orange components, colour segmentation could provide candidate dart regions.

However:

```text id="a8dsuj"
red pixels ≠ dart tip
```

because the board itself contains red scoring bands.

A better approach would combine:

```text id="f0me3x"
colour/instance segmentation
+
dart-shape detection
+
shaft line estimation
+
board-plane intersection
```

The flight and shaft together can establish the dart axis. The relevant endpoint is then the end of that axis touching the board.

### 7.12 Recommended classification architecture

A stronger pipeline for this exact image style would be:

```text id="rhx0vq"
Input image
    ↓
Board detector
    ↓
Bull/centre detector
    ↓
Board ellipse detector
    ↓
Perspective rectification
    ↓
Ring + radial-wire detection
    ↓
Dart instance detection
    ↓
For each dart:
    estimate shaft axis
    ↓
    locate board-entry point
    ↓
    transform point into rectified coordinates
    ↓
    compute (r, θ)
    ↓
    classify sector
    ↓
    classify ring
    ↓
    calculate score
    ↓
Confidence validation
    ↓
Total score
```

### 7.13 Important distinction for a separate technical project

The results in this conversation should **not** be interpreted as evidence that a reliable dart-scoring system can simply ask a general vision model:

```text id="wrgfk7"
"Look at this image and score the darts."
```

The conversation demonstrated that holistic visual reasoning can produce plausible results quickly, but it can also produce materially different classifications for the same photograph.

The first repeated board changed from **103 to 130**, primarily through single/double classification changes. Later, effectively the same board changed from **110 to 85** because the centre dart changed from inner bull to outer bull.

Those inconsistencies identify the central engineering requirement:

> **Separate geometric localization from scoring logic.**

Once an accurate tip coordinate and calibrated board geometry are available, the scoring rules are deterministic. The difficult part is not calculating `2 × 18 = 36`; it is proving that the dart's actual board-entry point lies inside **D18** rather than **S18**, **T18**, or an adjacent sector.

For a robust implementation, the pipeline should therefore prioritize:

```text id="yaofml"
accurate board calibration
        +
accurate dart-tip localization
        +
explicit boundary geometry
        +
uncertainty handling
```

rather than relying primarily on holistic visual classification.
