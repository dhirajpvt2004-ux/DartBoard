// Mirrors backend MIN_ROUNDS/MAX_ROUNDS/DEFAULT_ROUNDS (main.py) — the number of rounds is
// chosen per match at setup time (StartGameRequest.rounds), not a fixed constant.
export const MIN_ROUNDS = 1;
export const MAX_ROUNDS = 5;
export const DEFAULT_ROUNDS = 3;

export const RING_OPTIONS = ["single", "double", "triple", "outer_bull", "inner_bull", "missed"];

export const SEGMENT_OPTIONS = [...Array.from({ length: 20 }, (_, i) => i + 1), "bullseye"];

// Mirrors backend QUADRANT_SEGMENTS / SEGMENT_TO_QUADRANT (main.py) — display-only,
// the same fixed segment-number-to-quadrant mapping the report is computed from.
export const QUADRANT_SEGMENTS = {
  NE: [20, 1, 18, 4, 13],
  SE: [6, 10, 15, 2, 17],
  SW: [3, 19, 7, 16, 8],
  NW: [11, 14, 9, 12, 5],
};

export const QUADRANT_LABELS = {
  NE: "Top-Right",
  SE: "Bottom-Right",
  SW: "Bottom-Left",
  NW: "Top-Left",
};

export const RING_LABELS = {
  single: "Single",
  double: "Double",
  triple: "Triple",
  outer_bull: "Outer bull",
  inner_bull: "Inner bull",
  missed: "Missed",
};

// Player 1 (slot 0) is blue, player 2 (slot 1) is red, matching the round tracker.
export const PLAYER_COLORS = ["blue", "red"];

export function computeScore(segment, ring) {
  if (ring === "missed") return 0;
  if (ring === "outer_bull") return 25;
  if (ring === "inner_bull") return 50;
  const segNum = parseInt(segment, 10) || 0;
  const multiplier = ring === "double" ? 2 : ring === "triple" ? 3 : 1;
  return segNum * multiplier;
}

// Whose turn is it right now, purely derived from server state — no client-side
// turn bookkeeping to drift out of sync with what's actually been confirmed.
export function getNextTurn(game) {
  if (!game || game.match_complete) return null;
  const round = game.current_round;
  const summary = game.rounds[round - 1];
  const donePlayerNames = Object.keys(summary.scores);
  const slot = game.players.findIndex((p) => !donePlayerNames.includes(p.name));
  return { round, slot };
}
