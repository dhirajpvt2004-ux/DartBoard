import { useState } from "react";
import { MIN_ROUNDS, MAX_ROUNDS, DEFAULT_ROUNDS, PLAYER_COLORS } from "../utils";

const ROUND_OPTIONS = Array.from({ length: MAX_ROUNDS - MIN_ROUNDS + 1 }, (_, i) => MIN_ROUNDS + i);
const PLAYER_LABELS = ["Player 1", "Player 2"];

function PersonIcon() {
  return (
    <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <circle cx="12" cy="8" r="4" />
      <path d="M4 20c0-4 4-6 8-6s8 2 8 6" />
    </svg>
  );
}

export default function SetupScreen({ onStart }) {
  const [names, setNames] = useState(["Player 1", "Player 2"]);
  const [withReport, setWithReport] = useState(true);
  const [rounds, setRounds] = useState(DEFAULT_ROUNDS);
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState("");

  async function handleSubmit(e) {
    e.preventDefault();
    setError("");
    setStarting(true);
    try {
      await onStart(
        names.map((n, i) => n.trim() || `Player ${i + 1}`),
        withReport,
        rounds
      );
    } catch (err) {
      setError("Couldn't start the match. Is the backend running?");
    } finally {
      setStarting(false);
    }
  }

  return (
    <>
      <div className="setup-greeting">
        <h1>Welcome back! 👋</h1>
        <p>Let&rsquo;s play some darts.</p>
      </div>

      <div className="card setup-card">
        <div className="setup-card-header">
          <span className="setup-card-icon">🎯</span>
          <div>
            <h2>New Match</h2>
            <p className="setup-subtitle">Create a new match and start scoring.</p>
          </div>
        </div>

        <form onSubmit={handleSubmit}>
          <div className="setup-players">
            {names.map((name, i) => (
              <label key={i} className={`setup-player-field setup-player-${PLAYER_COLORS[i]}`}>
                <span className="setup-player-label">{PLAYER_LABELS[i]}</span>
                <span className="setup-player-input">
                  <span className="setup-player-input-icon">
                    <PersonIcon />
                  </span>
                  <input
                    type="text"
                    placeholder={`Enter ${PLAYER_LABELS[i].toLowerCase()} name`}
                    value={name}
                    onChange={(e) => {
                      const next = [...names];
                      next[i] = e.target.value;
                      setNames(next);
                    }}
                  />
                </span>
              </label>
            ))}
          </div>

          <h3 className="setup-section-title">Match Options</h3>

          <div className="setup-options">
            <label className="field setup-rounds-field">
              Number of rounds
              <select value={rounds} onChange={(e) => setRounds(Number(e.target.value))}>
                {ROUND_OPTIONS.map((n) => (
                  <option key={n} value={n}>
                    {n} (Best of {n})
                  </option>
                ))}
              </select>
            </label>

            <label className="checkbox-field setup-report-field">
              <input type="checkbox" checked={withReport} onChange={(e) => setWithReport(e.target.checked)} />
              <span>
                Generate detailed report at the end
                <span className="setup-report-hint">Include round-by-round summary and match result.</span>
              </span>
            </label>
          </div>

          <button className="btn btn-primary setup-submit" type="submit" disabled={starting}>
            {starting ? "Starting…" : "🚀 Start Match"}
          </button>

          {error && <p className="error-text">{error}</p>}
        </form>
      </div>
    </>
  );
}
