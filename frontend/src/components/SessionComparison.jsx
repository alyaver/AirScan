import { useEffect, useMemo, useState } from "react";

import { getRepeatedBssids, getSessions } from "../api/client.js";

function formatTimestamp(value) {
  const timestamp = new Date(value);
  return Number.isNaN(timestamp.getTime()) ? "Unknown" : timestamp.toLocaleString();
}

function formatSignal(value) {
  return `${value.toFixed(1)} dBm`;
}

export function SessionComparison() {
  const [sessions, setSessions] = useState([]);
  const [selectedIds, setSelectedIds] = useState([]);
  const [analysis, setAnalysis] = useState(null);
  const [error, setError] = useState(null);
  const [isLoading, setIsLoading] = useState(true);
  const [isAnalyzing, setIsAnalyzing] = useState(false);

  useEffect(() => {
    async function loadSessions() {
      setError(null);
      setIsLoading(true);
      try {
        const index = await getSessions();
        setSessions(index.sessions.filter((session) => !session.is_temporary));
      } catch (requestError) {
        setError(requestError.message);
      } finally {
        setIsLoading(false);
      }
    }

    loadSessions();
  }, []);

  function toggleSelection(sessionId) {
    setAnalysis(null);
    setSelectedIds((current) => (
      current.includes(sessionId)
        ? current.filter((id) => id !== sessionId)
        : [...current, sessionId]
    ));
  }

  async function analyze() {
    setError(null);
    setIsAnalyzing(true);
    try {
      setAnalysis(await getRepeatedBssids(selectedIds));
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setIsAnalyzing(false);
    }
  }

  const selectedCount = selectedIds.length;
  const allSessionBssids = useMemo(
    () => analysis?.bssids.filter((metric) => metric.session_count === selectedCount) ?? [],
    [analysis, selectedCount],
  );
  const partialSessionBssids = useMemo(
    () => analysis?.bssids.filter((metric) => metric.session_count < selectedCount) ?? [],
    [analysis, selectedCount],
  );

  return (
    <section className="panel comparison-panel" aria-labelledby="comparison-heading">
      <div className="panel-heading">
        <div>
          <p className="panel-kicker">Cross-session evidence</p>
          <h2 id="comparison-heading">Session comparison</h2>
        </div>
        <span className="count-badge">{selectedCount} selected</span>
      </div>
      <p className="comparison-intro">Select finalized recordings to identify BSSIDs observed repeatedly. A BSSID is a device-level access-point identifier; repeated SSIDs alone are weaker evidence.</p>

      {isLoading ? <p className="empty-state">Loading finalized recordings for comparison…</p> : null}
      {!isLoading && sessions.length < 2 ? <p className="empty-state">At least two finalized sessions are needed for comparison.</p> : null}
      {!isLoading && sessions.length >= 2 ? (
        <>
          <div className="comparison-session-list" aria-label="Sessions available for comparison">
            {sessions.map((session) => (
              <label className="comparison-session-option" key={session.session_id}>
                <input
                  type="checkbox"
                  checked={selectedIds.includes(session.session_id)}
                  onChange={() => toggleSelection(session.session_id)}
                />
                <span>
                  <strong>{session.label}</strong>
                  <small>{formatTimestamp(session.started_at)} · {session.scan_count} scans · {session.unique_bssid_count} BSSIDs</small>
                </span>
              </label>
            ))}
          </div>
          <div className="comparison-actions">
            <button className="button button-primary" type="button" onClick={analyze} disabled={selectedCount < 2 || isAnalyzing}>
              {isAnalyzing ? "Comparing…" : "Compare BSSIDs"}
            </button>
            {selectedCount < 2 ? <span className="muted">Select {2 - selectedCount} more session{selectedCount === 1 ? "" : "s"}.</span> : null}
          </div>
        </>
      ) : null}

      {analysis && analysis.bssids.length === 0 ? (
        <p className="empty-state">No BSSID was observed repeatedly across the selected recordings.</p>
      ) : null}
      {analysis && analysis.bssids.length > 0 ? (
        <div className="comparison-results">
          <div className="comparison-summary">
            <div><span>Repeated BSSIDs</span><strong>{analysis.bssids.length}</strong></div>
            <div><span>In every selection</span><strong>{allSessionBssids.length}</strong></div>
            <div><span>In some selections</span><strong>{partialSessionBssids.length}</strong></div>
          </div>
          <p className="comparison-note">Only BSSIDs seen in more than one completed scan are returned. A BSSID omitted here may still have appeared once in a selected recording.</p>
          <div className="table-wrap">
            <table>
              <thead><tr><th scope="col">BSSID</th><th scope="col">Coverage</th><th scope="col">Scans</th><th scope="col">Channels</th><th scope="col">Signal</th><th scope="col">Session evidence</th></tr></thead>
              <tbody>
                {analysis.bssids.map((metric) => (
                  <tr key={metric.bssid}>
                    <td>{metric.bssid}</td>
                    <td><span className={`coverage-badge ${metric.session_count === selectedCount ? "coverage-all" : "coverage-partial"}`}>{metric.session_count} / {selectedCount} sessions</span></td>
                    <td>{metric.scan_count}</td>
                    <td>{metric.channels.join(", ")}</td>
                    <td>{metric.rssi_min_dbm} to {metric.rssi_max_dbm} dBm<br /><small>mean {formatSignal(metric.rssi_mean_dbm)}</small></td>
                    <td>{metric.session_frequencies.map((frequency) => <span className="session-evidence" key={frequency.session_id}>{frequency.label}: {frequency.scan_count} scans</span>)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ) : null}
      {error ? <p className="alert" role="alert">{error}</p> : null}
    </section>
  );
}