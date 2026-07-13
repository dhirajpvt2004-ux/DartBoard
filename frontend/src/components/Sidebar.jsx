import { useState } from "react";

function outcomeLabel(session) {
  if (!session.match_complete) return "In progress";
  if (session.winner.is_tie) return "Tie";
  return `${session.winner.names[0]} won`;
}

function GamesList({ sessions, activeSessionId, onSelect, onDelete }) {
  if (sessions.length === 0) {
    return <p className="sidebar-empty">No games played yet today.</p>;
  }
  return (
    <ul className="sidebar-list">
      {sessions.map((s) => (
        <li key={s.session_id} className="sidebar-item-row">
          <button
            className={`sidebar-item ${s.session_id === activeSessionId ? "sidebar-item-active" : ""}`}
            onClick={() => onSelect(s.session_id)}
          >
            <div className="sidebar-item-names">{s.player_names.join(" vs ")}</div>
            <div className={`sidebar-item-outcome ${s.match_complete ? "" : "sidebar-item-live"}`}>
              {outcomeLabel(s)}
            </div>
            <div className="sidebar-item-rounds">
              {s.player_names.map((name) => `${name.split(" ")[0]} ${s.rounds_won[name] || 0}`).join(" · ")}
            </div>
          </button>
          <button
            type="button"
            className="btn-icon sidebar-item-delete"
            aria-label="Delete game"
            onClick={() => onDelete(s.session_id)}
          >
            ×
          </button>
        </li>
      ))}
    </ul>
  );
}

export default function Sidebar({ sessions, activeSessionId, onSelect, onNewMatch, onDelete, theme, onToggleTheme, open, onClose }) {
  const [view, setView] = useState("new");
  const today = new Date();

  function handleNewMatchClick() {
    setView("new");
    onNewMatch();
  }

  return (
    <>
      {open && <div className="sidebar-scrim" onClick={onClose} />}
      <aside className={`sidebar ${open ? "sidebar-open" : ""}`}>
        <div className="sidebar-brand">
          <span className="sidebar-brand-icon">🎯</span>
          <span className="sidebar-brand-name">Dartboard Scorer</span>
          <button
            type="button"
            className="btn-icon theme-toggle"
            onClick={onToggleTheme}
            aria-label={theme === "dark" ? "Switch to light theme" : "Switch to dark theme"}
          >
            {theme === "dark" ? "☀️" : "🌙"}
          </button>
        </div>

        <nav className="sidebar-nav">
          <button
            type="button"
            className={`sidebar-nav-item ${view === "new" ? "sidebar-nav-item-active" : ""}`}
            onClick={handleNewMatchClick}
          >
            <span className="sidebar-nav-icon">🏠</span>
            New Match
          </button>
          <button
            type="button"
            className={`sidebar-nav-item ${view === "games" ? "sidebar-nav-item-active" : ""}`}
            onClick={() => setView("games")}
          >
            <span className="sidebar-nav-icon">📅</span>
            Today&rsquo;s Games
          </button>
        </nav>

        {view === "new" ? (
          <div className="sidebar-stat-card">
            <div className="sidebar-stat-label">Today&rsquo;s Session</div>
            <div className="sidebar-stat-date">
              {today.toLocaleDateString(undefined, { year: "numeric", month: "long", day: "numeric" })}
            </div>
            <div className="sidebar-stat-weekday">{today.toLocaleDateString(undefined, { weekday: "long" })}</div>
            <div className="sidebar-stat-row">
              <span>👥</span>
              Games Played
              <span className="sidebar-stat-row-count">{sessions.length}</span>
            </div>
          </div>
        ) : (
          <GamesList sessions={sessions} activeSessionId={activeSessionId} onSelect={onSelect} onDelete={onDelete} />
        )}
      </aside>
    </>
  );
}
