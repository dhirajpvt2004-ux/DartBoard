"""Ground-truth accuracy eval harness for legacy vs. geometric scoring — Plan.md Phase 1.

Runs BOTH scoring modes (regardless of the running server's SCORING_MODE env var — this
calls scoring.py's internal per-mode functions directly) against every photo listed in
ground_truth.json, and reports per bucket:
  - exact ring-match rate, exact segment-match rate, full (ring+segment) match rate
  - the same broken down per ring type (see Plan.md: an aggregate rate is close to
    meaningless when triples/bulls are single digits out of ~50-80 total darts)
  - tip-localization error in pixels, for photos where ground truth includes tip_x/tip_y
    (isolates "Claude mislocated the tip" from "calibration/geometry got it wrong given
    an accurate tip" — the plan's main correction to the original eval design)
  - flag precision/recall: how well each mode's own uncertainty signal (confidence for
    legacy, near_boundary for geometric) predicts an actual mismatch
  - geometric mode's fallback-to-legacy rate (detected via tip_x being absent on every
    dart — calibrate_board() returned None for that photo)

Cost note: geometric mode now runs a crop-and-zoom precision pass (scoring.py's _refine_tip())
on any dart its first pass flags uncertain (near_boundary or non-"high" confidence), each of
which is scoring.ZOOM_ENSEMBLE_CALLS (default 3) additional Claude calls. A bucket of photos with
many borderline darts costs meaningfully more than one API call per photo — this is real API
spend, not free to run repeatedly.

Usage:
    python3 evals/run_eval.py

With zero ground-truth entries (the default, freshly-scaffolded state) this reports that
plainly and exits — it does not fabricate numbers. To get real signal: add 15-20 photos
under evals/photos/typical/ and evals/photos/stress/ (see CLAUDE.md/Plan.md for what each
bucket is for), and add a matching entry per photo to ground_truth.json:

    {
      "typical": [
        {
          "photo": "photos/typical/photo1.jpg",
          "darts": [
            {"segment": 20, "ring": "triple", "tip_x": 812, "tip_y": 340},
            {"segment": "bullseye", "ring": "inner_bull"}
          ]
        }
      ],
      "stress": [ ... same shape ... ]
    }

tip_x/tip_y are optional per dart — include them (hand-annotated pixel coordinates of
the dart's tip in that exact photo file) to unlock the tip-localization-error metric for
that dart; omit them and everything else still works, just without that one metric.
"""

import json
import sys
from pathlib import Path

EVALS_DIR = Path(__file__).parent
BACKEND_DIR = EVALS_DIR.parent / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from geometry import compute_score  # noqa: E402
from scoring import _analyze_dartboard_photo_geometric, _analyze_dartboard_photo_legacy  # noqa: E402

RING_TYPES = ["single", "double", "triple", "outer_bull", "inner_bull", "missed"]
BUCKETS = ["typical", "stress"]


def load_ground_truth() -> dict:
    path = EVALS_DIR / "ground_truth.json"
    return json.loads(path.read_text())


def match_darts(predicted: list, truth: list) -> list[tuple]:
    """Pair predicted AnalyzedDart objects against ground-truth dart dicts for one photo.

    If every truth dart AND every predicted dart carries tip coordinates, pairs are matched
    by nearest tip distance — correct, since dart order isn't guaranteed to match between a
    fresh Claude read and however the ground truth happened to be listed. Otherwise (legacy
    mode has no tip coordinates at all; geometric mode's fell back to legacy; or the ground
    truth wasn't tip-annotated for this photo) falls back to matching by descending score,
    which can mispair two darts that scored the same. This is a known scaffold limitation —
    revisit with a proper annotation tool once real eval data shows how often it matters;
    it is NOT something to silently trust as exact.

    Returns a list of (predicted_dart_or_None, truth_dart_or_None) pairs — either side is
    None when the counts don't match (a missed or a phantom dart), which is itself a
    failure mode worth surfacing rather than silently dropping.
    """
    remaining_truth = list(truth)
    remaining_pred = list(predicted)
    pairs = []

    have_tips = bool(truth) and all(d.get("tip_x") is not None for d in truth) and all(
        getattr(p, "tip_x", None) is not None for p in predicted
    )

    if have_tips:
        for p in list(remaining_pred):
            if not remaining_truth:
                break
            best = min(
                remaining_truth,
                key=lambda t: (t["tip_x"] - p.tip_x) ** 2 + (t["tip_y"] - p.tip_y) ** 2,
            )
            pairs.append((p, best))
            remaining_truth.remove(best)
            remaining_pred.remove(p)
    else:
        pred_sorted = sorted(remaining_pred, key=lambda d: -d.score)
        truth_sorted = sorted(remaining_truth, key=lambda t: -compute_score(t["segment"], t["ring"]))
        for p, t in zip(pred_sorted, truth_sorted):
            pairs.append((p, t))
        remaining_pred = pred_sorted[len(truth_sorted):]
        remaining_truth = truth_sorted[len(pred_sorted):]

    for p in remaining_pred:
        pairs.append((p, None))
    for t in remaining_truth:
        pairs.append((None, t))

    return pairs


def is_fallback(darts: list) -> bool | None:
    """True if geometric mode silently fell back to legacy for this photo (calibrate_board()
    returned None) — detected via every dart lacking tip_x, since the legacy path never sets
    it. Returns None (unknown) rather than guessing when there are zero darts to check."""
    if not darts:
        return None
    return all(d.tip_x is None for d in darts)


class Tally:
    def __init__(self):
        self.total_pairs = 0
        self.ring_matches = 0
        self.segment_matches = 0
        self.full_matches = 0
        self.missed_darts = 0  # ground truth had a dart, prediction had none
        self.phantom_darts = 0  # prediction had a dart, ground truth had none
        self.per_ring = {r: {"count": 0, "ring_match": 0} for r in RING_TYPES}
        self.tip_errors = []  # pixel distances, geometric mode only
        self.flagged_and_wrong = 0
        self.flagged_and_right = 0
        self.unflagged_and_wrong = 0
        self.unflagged_and_right = 0
        self.fallback_count = 0
        self.fallback_known = 0

    def record_pair(self, predicted, truth, flagged: bool):
        self.total_pairs += 1
        if truth is None:
            self.phantom_darts += 1
            return
        if predicted is None:
            self.missed_darts += 1
            self.per_ring[truth["ring"]]["count"] += 1
            return

        ring_ok = predicted.ring == truth["ring"]
        segment_ok = str(predicted.segment) == str(truth["segment"])
        full_ok = ring_ok and segment_ok

        self.ring_matches += ring_ok
        self.segment_matches += segment_ok
        self.full_matches += full_ok
        self.per_ring[truth["ring"]]["count"] += 1
        self.per_ring[truth["ring"]]["ring_match"] += ring_ok

        if truth.get("tip_x") is not None and getattr(predicted, "tip_x", None) is not None:
            self.tip_errors.append(((predicted.tip_x - truth["tip_x"]) ** 2 + (predicted.tip_y - truth["tip_y"]) ** 2) ** 0.5)

        if flagged and not full_ok:
            self.flagged_and_wrong += 1
        elif flagged and full_ok:
            self.flagged_and_right += 1
        elif not flagged and not full_ok:
            self.unflagged_and_wrong += 1
        else:
            self.unflagged_and_right += 1

    def record_fallback(self, fell_back: bool | None):
        if fell_back is None:
            return
        self.fallback_known += 1
        self.fallback_count += int(fell_back)

    def summarize(self, label: str) -> str:
        graded = self.total_pairs - self.phantom_darts - self.missed_darts
        lines = [f"  [{label}]"]
        if graded == 0:
            lines.append("    no matched dart pairs to score")
        else:
            lines.append(f"    darts graded: {graded}  (missed: {self.missed_darts}, phantom: {self.phantom_darts})")
            lines.append(
                f"    ring match: {self.ring_matches}/{graded} ({self.ring_matches / graded:.0%})   "
                f"segment match: {self.segment_matches}/{graded} ({self.segment_matches / graded:.0%})   "
                f"full match: {self.full_matches}/{graded} ({self.full_matches / graded:.0%})"
            )
            for ring in RING_TYPES:
                c = self.per_ring[ring]["count"]
                if c == 0:
                    continue
                lines.append(f"      {ring:11s} n={c:<3d} ring-match={self.per_ring[ring]['ring_match'] / c:.0%}")
            if self.tip_errors:
                mean_err = sum(self.tip_errors) / len(self.tip_errors)
                lines.append(f"    tip-localization error: mean {mean_err:.1f}px over {len(self.tip_errors)} annotated darts")
            flagged_total = self.flagged_and_wrong + self.flagged_and_right
            wrong_total = self.flagged_and_wrong + self.unflagged_and_wrong
            if flagged_total or wrong_total:
                precision = self.flagged_and_wrong / flagged_total if flagged_total else float("nan")
                recall = self.flagged_and_wrong / wrong_total if wrong_total else float("nan")
                lines.append(
                    f"    uncertainty-flag quality: precision={precision:.0%} recall={recall:.0%} "
                    f"(of {flagged_total} flagged darts, {self.flagged_and_wrong} were actually wrong; "
                    f"of {wrong_total} actually-wrong darts, {self.flagged_and_wrong} were flagged)"
                )
        if self.fallback_known:
            lines.append(f"    fallback-to-legacy rate: {self.fallback_count}/{self.fallback_known} photos")
        return "\n".join(lines)


def is_legacy_flagged(dart) -> bool:
    return dart is not None and dart.confidence in ("low", "medium")


def is_geometric_flagged(dart) -> bool:
    return dart is not None and bool(dart.near_boundary)


def main():
    ground_truth = load_ground_truth()
    total_entries = sum(len(ground_truth.get(b, [])) for b in BUCKETS)
    if total_entries == 0:
        print(
            "No ground-truth entries found in evals/ground_truth.json — nothing to measure yet.\n"
            "Add photos under evals/photos/typical/ and evals/photos/stress/ plus matching\n"
            "entries in ground_truth.json (see this script's module docstring for the schema),\n"
            "then re-run."
        )
        return

    for bucket in BUCKETS:
        entries = ground_truth.get(bucket, [])
        print(f"\n=== {bucket} ({len(entries)} photo(s)) ===")
        if not entries:
            print("  (no photos in this bucket yet)")
            continue

        legacy_tally = Tally()
        geometric_tally = Tally()

        for entry in entries:
            photo_path = EVALS_DIR / entry["photo"]
            if not photo_path.exists():
                print(f"  ! skipping {entry['photo']} — file not found")
                continue
            image_bytes = photo_path.read_bytes()
            truth_darts = entry["darts"]

            legacy_result = _analyze_dartboard_photo_legacy(image_bytes, "image/jpeg")
            for predicted, truth in match_darts(legacy_result.darts, truth_darts):
                legacy_tally.record_pair(predicted, truth, is_legacy_flagged(predicted))

            geometric_result = _analyze_dartboard_photo_geometric(image_bytes, "image/jpeg")
            geometric_tally.record_fallback(is_fallback(geometric_result.darts))
            for predicted, truth in match_darts(geometric_result.darts, truth_darts):
                geometric_tally.record_pair(predicted, truth, is_geometric_flagged(predicted))

        print(legacy_tally.summarize("legacy"))
        print(geometric_tally.summarize("geometric"))


if __name__ == "__main__":
    main()
