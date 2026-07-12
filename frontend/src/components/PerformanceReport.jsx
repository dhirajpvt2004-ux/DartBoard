import { PLAYER_COLORS, QUADRANT_LABELS, QUADRANT_SEGMENTS, RING_LABELS } from "../utils";

export default function PerformanceReport({ report }) {
  return (
    <div className="performance-report">
      <h3>Performance Report</h3>

      {report.players.map((player, slot) => {
        const quadrantTotal = Object.values(player.quadrant_breakdown).reduce((a, b) => a + b, 0);
        const favoriteQuadrantCount = player.favorite_quadrant
          ? player.quadrant_breakdown[player.favorite_quadrant]
          : 0;
        const favoriteQuadrantPct = quadrantTotal ? Math.round((favoriteQuadrantCount / quadrantTotal) * 100) : 0;

        return (
          <div key={player.name} className="player-report">
            <div className={`player-report-name player-chip-${PLAYER_COLORS[slot]}`}>
              <span className="player-chip-dot" />
              {player.name}
            </div>

            <div className="player-report-stats">
              <span>{player.total_darts} darts</span>
              <span>{player.total_score} pts</span>
              <span>{player.average_score} avg/dart</span>
            </div>

            <div className="player-report-line">
              {Object.entries(player.ring_breakdown)
                .map(([ring, count]) => `${RING_LABELS[ring] || ring} ${count}`)
                .join(" · ")}
            </div>

            {player.favorite_segment != null && (
              <div className="player-report-line">Most-hit segment: {player.favorite_segment}</div>
            )}

            {player.favorite_quadrant && (
              <div className="player-report-line">
                Favors the {QUADRANT_LABELS[player.favorite_quadrant]} quadrant (
                {QUADRANT_SEGMENTS[player.favorite_quadrant].join(", ")}) — {favoriteQuadrantCount} of{" "}
                {quadrantTotal} darts ({favoriteQuadrantPct}%)
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}
