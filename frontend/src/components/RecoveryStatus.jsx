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
    <section aria-labelledby="recovery-heading">
      <h2 id="recovery-heading">Session recovery</h2>
      {report.sessions.length === 0 && report.issues.length === 0 ? (
        <p>No recoverable recording sessions were found.</p>
      ) : null}
      {report.sessions.map((session) => {
        const pending = pendingSessionId === session.session_id;
        return (
          <article key={session.session_id}>
            <h3>{session.label}</h3>
            <p>
              Session {session.session_id} has {session.scan_count} scans, {session.unique_bssid_count} unique
              BSSIDs, and {session.interruption_count} recorded interruptions.
            </p>
            <p>Recovery status: {session.recovery_status}</p>
            {session.detail ? <p>{session.detail}</p> : null}
            <button type="button" disabled={pending} onClick={() => handleAction(session.session_id, "recover")}>
              Recover session
            </button>
            <button type="button" disabled={pending} onClick={() => handleAction(session.session_id, "keep")}>
              Keep for inspection
            </button>
            <button type="button" disabled={pending} onClick={() => handleAction(session.session_id, "abandon")}>
              Abandon session
            </button>
          </article>
        );
      })}
      {report.issues.map((issue) => (
        <p key={issue.filename} role="alert">
          Could not validate {issue.filename}: {issue.detail}
        </p>
      ))}
      {error ? <p role="alert">{error}</p> : null}
    </section>
  );
}