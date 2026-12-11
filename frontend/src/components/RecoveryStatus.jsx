import { useEffect, useState } from "react";

import { getRecoverableSessions, resolveRecoverableSession } from "../api/client.js";

const INITIAL_REPORT = { sessions: [], issues: [] };

export function RecoveryStatus() {
  const [report, setReport] = useState(INITIAL_REPORT);
  const [error, setError] = useState(null);
  const [pendingSessionId, setPendingSessionId] = useState(null);

  async function load() {
    try {
      setReport(await getRecoverableSessions());
    } catch (requestError) {
      setError(requestError.message);
    }
  }

  useEffect(() => {
    let active = true;
    getRecoverableSessions()
      .then((nextReport) => {
        if (active) {
          setReport(nextReport);
        }
      })
      .catch((requestError) => {
        if (active) {
          setError(requestError.message);
        }
      });

    return () => {
      active = false;
    };
  }, []);

  async function handleAction(sessionId, action) {
    setError(null);
    setPendingSessionId(sessionId);
    try {
      await resolveRecoverableSession({ sessionId, action });
      await load();
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setPendingSessionId(null);
    }
  }

  return (
    <section className="panel recovery-panel" aria-labelledby="recovery-heading">
      <div className="panel-heading">
        <div>
          <p className="panel-kicker">Storage integrity</p>
          <h2 id="recovery-heading">Session recovery</h2>
        </div>
        <span className={`count-badge ${report.sessions.length + report.issues.length > 0 ? "count-badge-warning" : ""}`}>
          {report.sessions.length + report.issues.length} pending
        </span>
      </div>
      {report.sessions.length === 0 && report.issues.length === 0 ? (
        <p className="empty-state">No recoverable recording sessions were found.</p>
      ) : null}
      {report.sessions.map((session) => {
        const pending = pendingSessionId === session.session_id;
        return (
          <article className="recovery-item" key={session.session_id}>
            <h3>{session.label}</h3>
            <p>
              Session {session.session_id} has {session.scan_count} scans, {session.unique_bssid_count} unique
              BSSIDs, and {session.interruption_count} recorded interruptions.
            </p>
            <p>Recovery status: {session.recovery_status}</p>
            {session.detail ? <p>{session.detail}</p> : null}
            <div className="recovery-actions">
              <button className="button button-primary" type="button" disabled={pending} onClick={() => handleAction(session.session_id, "recover")}>
              Recover session
              </button>
              <button className="button button-quiet" type="button" disabled={pending} onClick={() => handleAction(session.session_id, "keep")}>
              Keep for inspection
              </button>
              <button className="button button-danger" type="button" disabled={pending} onClick={() => handleAction(session.session_id, "abandon")}>
              Abandon session
              </button>
            </div>
          </article>
        );
      })}
      {report.issues.map((issue) => (
        <p className="alert" key={issue.filename} role="alert">
          Could not validate {issue.filename}: {issue.detail}
        </p>
      ))}
      {error ? <p className="alert" role="alert">{error}</p> : null}
    </section>
  );
}