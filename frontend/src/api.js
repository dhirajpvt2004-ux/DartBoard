// VITE_API_BASE is baked in at build time (Vite convention) — set it in the frontend's
// deployment platform (e.g. Vercel project settings) to the deployed backend's URL and
// redeploy. Falls back to the local backend for `npm run dev`.
const API_BASE = import.meta.env.VITE_API_BASE || "http://localhost:8000";

async function asJson(response) {
  const data = await response.json();
  if (!response.ok) throw new Error(data.detail || "Request failed");
  return data;
}

export function startGame(playerNames, withReport, rounds) {
  return fetch(`${API_BASE}/api/game/start`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ player_names: playerNames, with_report: withReport, rounds }),
  }).then(asJson);
}

export function analyzeTurn(sessionId, slot, file) {
  const body = new FormData();
  body.append("file", file);
  return fetch(`${API_BASE}/api/game/${sessionId}/analyze/${slot}`, {
    method: "POST",
    body,
  }).then(asJson);
}

export function confirmTurn(sessionId, slot, round, darts, totalScore) {
  return fetch(`${API_BASE}/api/game/${sessionId}/confirm/${slot}/${round}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ darts, total_score: totalScore }),
  }).then(asJson);
}

export function getGame(sessionId) {
  return fetch(`${API_BASE}/api/game/${sessionId}`).then(asJson);
}

export function getHistory() {
  return fetch(`${API_BASE}/api/history`).then(asJson);
}

export function deleteGame(sessionId) {
  return fetch(`${API_BASE}/api/game/${sessionId}`, { method: "DELETE" }).then(asJson);
}
