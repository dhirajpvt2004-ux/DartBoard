function outcomeLabel(session) {
  if (!session.match_complete) return "In progress";
  if (session.winner.is_tie) return "Tie";
  return `${session.winner.names[0]} won`;
}

export default function Sidebar({ sessions, activeSessionId, onSelect, onNewMatch, onDelete, open, onClose }) {
  return (
    <>
      {open && <div className="sidebar-scrim" onClick={onClose} />}
      <aside className={`sidebar ${open ? "sidebar-open" : ""}`}>
        <div className="sidebar-header">
          <h2>Today&rsquo;s Games</h2>
          <button className="btn btn-primary sidebar-new-btn" onClick={onNewMatch}>
            + New
          </button>
        </div>

        {sessions.length === 0 ? (
          <p className="sidebar-empty">No games played yet today.</p>
        ) : (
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
                    {s.player_names
                      .map((name) => `${name.split(" ")[0]} ${s.rounds_won[name] || 0}`)
                      .join(" · ")}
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
        )}
      </aside>
    </>
  );
}
