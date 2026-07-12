import { useEffect, useState } from "react";
import Sidebar from "./components/Sidebar";
import SetupScreen from "./components/SetupScreen";
import TurnScreen from "./components/TurnScreen";
import MatchResults from "./components/MatchResults";
import RoundTracker from "./components/RoundTracker";
import { startGame, getGame, getHistory, deleteGame } from "./api";
import { getNextTurn } from "./utils";
import "./App.css";

function App() {
  const [sessionId, setSessionId] = useState(null);
  const [game, setGame] = useState(null);
  const [sessions, setSessions] = useState([]);
  const [sidebarOpen, setSidebarOpen] = useState(false);

  useEffect(() => {
    refreshHistory();
  }, []);

  async function refreshHistory() {
    try {
      const { sessions } = await getHistory();
      setSessions(sessions);
    } catch {
      // Sidebar staying empty on a fetch failure isn't worth surfacing an error for.
    }
  }

  async function handleStart(playerNames, withReport, rounds) {
    const { session_id, game } = await startGame(playerNames, withReport, rounds);
    setSessionId(session_id);
    setGame(game);
    setSidebarOpen(false);
    refreshHistory();
  }

  function handleConfirmed(updatedGame) {
    setGame(updatedGame);
    refreshHistory();
  }

  async function handleSelectSession(id) {
    const { game } = await getGame(id);
    setSessionId(id);
    setGame(game);
    setSidebarOpen(false);
  }

  function handleNewMatch() {
    setSessionId(null);
    setGame(null);
    setSidebarOpen(false);
  }

  async function handleDeleteSession(id) {
    if (!window.confirm("Delete this game? This can't be undone.")) return;
    await deleteGame(id);
    if (id === sessionId) handleNewMatch();
    refreshHistory();
  }

  let screen;
  if (!game) {
    screen = <SetupScreen onStart={handleStart} />;
  } else if (game.match_complete) {
    screen = <MatchResults game={game} onNewMatch={handleNewMatch} />;
  } else {
    const { round, slot } = getNextTurn(game);
    screen = (
      <TurnScreen
        key={`${sessionId}-${round}-${slot}`}
        sessionId={sessionId}
        round={round}
        roundsPerMatch={game.rounds_per_match}
        slot={slot}
        playerName={game.players[slot].name}
        onConfirmed={handleConfirmed}
      />
    );
  }

  return (
    <div className="app-shell">
      <header className="topbar">
        <button className="btn-icon sidebar-toggle" onClick={() => setSidebarOpen((v) => !v)} aria-label="Toggle sidebar">
          ☰
        </button>
        <h1>🎯 Dartboard Scorer</h1>
      </header>

      <div className="app-body">
        <Sidebar
          sessions={sessions}
          activeSessionId={sessionId}
          onSelect={handleSelectSession}
          onNewMatch={handleNewMatch}
          onDelete={handleDeleteSession}
          open={sidebarOpen}
          onClose={() => setSidebarOpen(false)}
        />
        <main className="main-content">
          <div className="main-content-inner">
            {game && <RoundTracker game={game} />}
            {screen}
          </div>
        </main>
      </div>
    </div>
  );
}

export default App;
