import { PLAYER_COLORS } from "../utils";

function roundIndicator(summary, players) {
  if (!summary || !summary.winner) {
    return <span key={summary?.round} className="round-dot round-dot-pending">—</span>;
  }
  if (summary.winner.is_tie) {
    return (
      <span key={summary.round} className="round-dot round-dot-tie" title="Tied round">
        =
      </span>
    );
  }
  const slot = players.findIndex((p) => p.name === summary.winner.names[0]);
  const color = PLAYER_COLORS[slot] || "blue";
  return (
    <span key={summary.round} className={`round-dot round-dot-${color}`} title={summary.winner.names[0]}>
      ●
    </span>
  );
}

export default function RoundTracker({ game }) {
  const players = game.players;
  const roundsPerMatch = game.rounds_per_match;

  return (
    <div className="round-tracker">
      <div className={`player-chip player-chip-${PLAYER_COLORS[0]}`}>
        <span className="player-chip-dot" />
        {players[0]?.name}
      </div>

      <div className="round-tracker-box">
        <div className="round-tracker-labels">
          {Array.from({ length: roundsPerMatch }, (_, i) => (
            <span key={i}>R{i + 1}</span>
          ))}
        </div>
        <div className="round-tracker-dots">
          {Array.from({ length: roundsPerMatch }, (_, i) => roundIndicator(game.rounds[i], players))}
        </div>
        <div className="round-tracker-legend">
          {players.map((p, slot) => (
            <span key={p.name} className="round-tracker-legend-item">
              <span className={`player-chip-dot player-chip-dot-${PLAYER_COLORS[slot]}`} />
              {p.name}
            </span>
          ))}
        </div>
      </div>

      <div className={`player-chip player-chip-${PLAYER_COLORS[1]}`}>
        <span className="player-chip-dot" />
        {players[1]?.name}
      </div>
    </div>
  );
}
