import { useRef, useState } from "react";
import { RING_OPTIONS, SEGMENT_OPTIONS, computeScore } from "../utils";
import { analyzeTurn, confirmTurn } from "../api";

export default function TurnScreen({ sessionId, slot, round, roundsPerMatch, playerName, onConfirmed }) {
  const [file, setFile] = useState(null);
  const [previewUrl, setPreviewUrl] = useState(null);
  const [darts, setDarts] = useState(null);
  const [analyzing, setAnalyzing] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [status, setStatus] = useState("");
  const [warnings, setWarnings] = useState([]);
  const cameraInputRef = useRef(null);
  const galleryInputRef = useRef(null);

  function handleFileChange(e) {
    const selected = e.target.files[0];
    if (!selected) return;
    setFile(selected);
    setPreviewUrl(URL.createObjectURL(selected));
    setDarts(null);
    setStatus("");
    setWarnings([]);
  }

  async function handleAnalyze() {
    setAnalyzing(true);
    setStatus("Reading the board…");
    setWarnings([]);
    try {
      const result = await analyzeTurn(sessionId, slot, file);
      if (result.error) {
        setStatus(`${result.error} You can also enter the scores manually below.`);
        return;
      }
      setDarts(result.darts.map((d) => ({ ...d, score: computeScore(d.segment, d.ring) })));
      setWarnings(result.warnings || []);
      setStatus("Check the darts below and correct anything that looks wrong.");
    } catch (err) {
      setStatus("Couldn't reach the backend. Is it running? You can also enter the scores manually below.");
    } finally {
      setAnalyzing(false);
    }
  }

  function handleManualEntry() {
    setDarts([{ segment: 20, ring: "single", score: 20 }]);
    setStatus("Add each dart manually below.");
  }

  function updateDart(index, field, value) {
    setDarts((prev) =>
      prev.map((d, i) => {
        if (i !== index) return d;
        // Clearing confidence/near_boundary here is deliberate: once the human has edited a
        // dart, Claude's original certainty (and the geometric near-boundary flag, which was
        // computed from the AI's tip coordinates) is no longer meaningful — the row now
        // reflects a manual read, not the AI's.
        const next = { ...d, [field]: value, confidence: undefined, near_boundary: undefined };
        next.score = computeScore(next.segment, next.ring);
        return next;
      })
    );
  }

  function addDart() {
    setDarts((prev) => [...(prev || []), { segment: 20, ring: "single", score: 20 }]);
  }

  function removeDart(index) {
    setDarts((prev) => prev.filter((_, i) => i !== index));
  }

  async function handleConfirm() {
    setConfirming(true);
    try {
      const total = darts.reduce((sum, d) => sum + d.score, 0);
      const { game } = await confirmTurn(sessionId, slot, round, darts, total);
      onConfirmed(game);
    } catch (err) {
      setStatus("Couldn't save this turn. Try again.");
    } finally {
      setConfirming(false);
    }
  }

  const total = darts ? darts.reduce((sum, d) => sum + d.score, 0) : 0;

  return (
    <div className="card turn-card">
      <div className="turn-header">
        <span className="turn-round-badge">
          Round {round} of {roundsPerMatch}
        </span>
        <h2>{playerName}&rsquo;s Throw</h2>
      </div>

      <div className="turn-photo-actions">
        <button type="button" className="btn btn-secondary" onClick={() => cameraInputRef.current?.click()}>
          📷 Take Photo
        </button>
        <button type="button" className="btn btn-secondary" onClick={() => galleryInputRef.current?.click()}>
          🖼️ Choose from Gallery
        </button>
      </div>
      {/* capture="environment" is what forces mobile browsers straight into the camera app,
          skipping their native "Camera / Photo Library" chooser — kept only on this input so
          the gallery button below still opens that chooser instead of the camera. */}
      <input
        ref={cameraInputRef}
        type="file"
        accept="image/*"
        capture="environment"
        onChange={handleFileChange}
        className="turn-file-input-hidden"
      />
      <input ref={galleryInputRef} type="file" accept="image/*" onChange={handleFileChange} className="turn-file-input-hidden" />
      <p className="turn-capture-hint">
        For the most reliable read: shoot straight-on from a consistent distance, with the
        board roughly level in frame — angled or tilted photos are more likely to misread.
      </p>

      {previewUrl && <img className="turn-preview" src={previewUrl} alt="Dartboard photo preview" />}

      {!darts && (
        <div className="turn-actions">
          {file && (
            <button className="btn btn-primary" onClick={handleAnalyze} disabled={analyzing}>
              {analyzing ? "Scoring…" : "Score It"}
            </button>
          )}
          <button type="button" className="btn btn-secondary" onClick={handleManualEntry}>
            Enter scores manually
          </button>
        </div>
      )}

      {status && <p className="turn-status">{status}</p>}

      {warnings.map((w, i) => (
        <p key={i} className="turn-warning">
          ⚠ {w}
        </p>
      ))}

      {darts && (
        <div className="darts-editor">
          <table className="darts-table">
            <thead>
              <tr>
                <th>Segment</th>
                <th>Ring</th>
                <th>Score</th>
                <th>Confidence</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {darts.map((dart, i) => (
                <tr key={i}>
                  <td>
                    <select value={dart.segment} onChange={(e) => updateDart(i, "segment", e.target.value)}>
                      {SEGMENT_OPTIONS.map((opt) => (
                        <option key={opt} value={opt}>
                          {opt}
                        </option>
                      ))}
                    </select>
                  </td>
                  <td>
                    <select value={dart.ring} onChange={(e) => updateDart(i, "ring", e.target.value)}>
                      {RING_OPTIONS.map((opt) => (
                        <option key={opt} value={opt}>
                          {opt.replace("_", " ")}
                        </option>
                      ))}
                    </select>
                  </td>
                  <td className="darts-score">{dart.score}</td>
                  <td>
                    {dart.confidence && (
                      <span
                        className={`confidence-badge confidence-${dart.confidence}`}
                        title="Claude's confidence in this read — double-check low/medium darts against the photo"
                      >
                        {dart.confidence}
                      </span>
                    )}
                    {dart.near_boundary && (
                      <span
                        className="boundary-badge"
                        title="This tip's computed position sits close to a ring boundary — worth double-checking against the photo"
                      >
                        ⚠ boundary
                      </span>
                    )}
                  </td>
                  <td>
                    <button type="button" className="btn-icon" onClick={() => removeDart(i)} aria-label="Remove dart">
                      ×
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>

          <button type="button" className="btn btn-secondary" onClick={addDart}>
            + Add dart
          </button>

          <div className="turn-total">
            Total: <span>{total}</span>
          </div>

          <button className="btn btn-primary" onClick={handleConfirm} disabled={confirming}>
            {confirming ? "Saving…" : "Confirm & Continue"}
          </button>
        </div>
      )}
    </div>
  );
}
