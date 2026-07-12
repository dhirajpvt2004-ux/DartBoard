import PerformanceReport from "./PerformanceReport";

function winnerBannerText(game) {
  if (!game.match_complete) return "Match in progress";
  if (game.winner.is_tie) return "It's a tie!";
  return `${game.winner.names[0]} wins the match!`;
}

export default function MatchResults({ game, onNewMatch }) {
  const names = game.players.map((p) => p.name);

  return (
    <div className="card results-card">
      <div className={`winner-banner ${game.match_complete && !game.winner.is_tie ? "winner-banner-decided" : ""}`}>
        {winnerBannerText(game)}
      </div>

      <table className="rounds-table">
        <thead>
          <tr>
            <th>Round</th>
            {names.map((name) => (
              <th key={name}>{name}</th>
            ))}
            <th>Winner</th>
          </tr>
        </thead>
        <tbody>
          {game.rounds.map((round) => (
            <tr key={round.round}>
              <td>{round.round}</td>
              {names.map((name) => (
                <td key={name}>{round.scores[name] ?? "—"}</td>
              ))}
              <td>
                {round.winner ? (round.winner.is_tie ? "Tie" : round.winner.names[0]) : "—"}
              </td>
            </tr>
          ))}
          <tr className="rounds-table-total">
            <td>Rounds won</td>
            {names.map((name) => (
              <td key={name}>{game.rounds_won[name] || 0}</td>
            ))}
            <td></td>
          </tr>
        </tbody>
      </table>

      {game.with_report && game.report && <PerformanceReport report={game.report} />}

      <button className="btn btn-primary" onClick={onNewMatch}>
        New Match
      </button>
    </div>
  );
}
