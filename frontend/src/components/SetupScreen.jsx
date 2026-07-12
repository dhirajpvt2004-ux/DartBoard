import { useState } from "react";
import { ROUNDS_PER_MATCH } from "../utils";

export default function SetupScreen({ onStart }) {
  const [names, setNames] = useState(["Player 1", "Player 2"]);
  const [withReport, setWithReport] = useState(true);
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState("");

  async function handleSubmit(e) {
    e.preventDefault();
    setError("");
    setStarting(true);
    try {
      await onStart(
        names.map((n, i) => n.trim() || `Player ${i + 1}`),
        withReport
      );
    } catch (err) {
      setError("Couldn't start the match. Is the backend running?");
    } finally {
      setStarting(false);
    }
  }

  return (
    <div className="card setup-card">
      <h2>New Match</h2>
      <p className="setup-subtitle">Best of {ROUNDS_PER_MATCH} rounds &mdash; highest score each round wins it.</p>

      <form onSubmit={handleSubmit}>
        {names.map((name, i) => (
          <label key={i} className="field">
            Player {i + 1} name
            <input
              type="text"
              value={name}
              onChange={(e) => {
                const next = [...names];
                next[i] = e.target.value;
                setNames(next);
              }}
            />
          </label>
        ))}

        <label className="checkbox-field">
          <input type="checkbox" checked={withReport} onChange={(e) => setWithReport(e.target.checked)} />
          Generate detailed report at the end
        </label>

        <button className="btn btn-primary setup-submit" type="submit" disabled={starting}>
          {starting ? "Starting…" : "Start Match"}
        </button>

        {error && <p className="error-text">{error}</p>}
      </form>
    </div>
  );
}
