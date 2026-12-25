import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { getSession, getSessions } from "../api/client.js";
import { useSessionInspection } from "../sessionInspection.js";

const INITIAL_INDEX = { sessions: [], issues: [] };
const LABEL_OPTIONS = ["All labels", "Baseline", "Police Observed", "Unknown"];
const STATUS_OPTIONS = ["All statuses", "completed", "interrupted", "recovered", "temporary"];

function formatTimestamp(value) {
  if (!value) {
    return "Not finalized";
  }

  const timestamp = new Date(value);
  return Number.isNaN(timestamp.getTime()) ? "Unknown" : timestamp.toLocaleString();
}

function formatDuration(seconds) {
  if (!Number.isInteger(seconds) || seconds < 0) {
    return "—";
  }

  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  const remainingSeconds = seconds % 60;
  return `${hours}:${String(minutes).padStart(2, "0")}:${String(remainingSeconds).padStart(2, "0")}`;
}

function networkName(ssid) {
  return ssid === "" ? "Hidden network" : ssid;
}

export function PastSessions() {
  const { requestedSessionId } = useSessionInspection();
  const [index, setIndex] = useState(INITIAL_INDEX);
  const [selectedSession, setSelectedSession] = useState(null);
  const [selectedScanId, setSelectedScanId] = useState(null);
  const [error, setError] = useState(null);
  const [isLoading, setIsLoading] = useState(true);
  const [isLoadingSession, setIsLoadingSession] = useState(false);
  const [labelFilter, setLabelFilter] = useState("All labels");
  const [statusFilter, setStatusFilter] = useState("All statuses");
  const [fromDate, setFromDate] = useState("");
  const [toDate, setToDate] = useState("");
  const detailRef = useRef(null);

  async function loadIndex() {
    setError(null);
    setIsLoading(true);
    try {
      setIndex(await getSessions());
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setIsLoading(false);
    }
  }

  useEffect(() => {
    let isCurrent = true;

    getSessions()
      .then((nextIndex) => {
        if (isCurrent) {
          setIndex(nextIndex);
        }
      })
      .catch((requestError) => {
        if (isCurrent) {
          setError(requestError.message);
        }
      })
      .finally(() => {
        if (isCurrent) {
          setIsLoading(false);
        }
      });

    return () => {
      isCurrent = false;
    };
  }, []);

  const openSession = useCallback(async (sessionId) => {
    setError(null);
    setIsLoadingSession(true);
    try {
      const session = await getSession(sessionId);
      setSelectedSession(session);
      setSelectedScanId(session.observations[0]?.scan_id ?? null);
      detailRef.current?.scrollIntoView?.({ behavior: "smooth", block: "start" });
      detailRef.current?.focus({ preventScroll: true });
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setIsLoadingSession(false);
    }
  }, []);

  useEffect(() => {
    if (requestedSessionId && selectedSession?.metadata.session_id !== requestedSessionId) {
      // This request comes from comparison evidence; loading it is the intended external synchronization.
      // eslint-disable-next-line react-hooks/set-state-in-effect
      openSession(requestedSessionId);
    }
  }, [openSession, requestedSessionId, selectedSession]);

  const selectedObservation = useMemo(
    () => selectedSession?.observations.find((observation) => observation.scan_id === selectedScanId) ?? null,
    [selectedScanId, selectedSession],
  );
  const filteredSessions = useMemo(() => index.sessions.filter((session) => {
    const sessionDate = session.started_at.slice(0, 10);
    const displayStatus = session.is_temporary ? "temporary" : session.status;
    return (labelFilter === "All labels" || session.label === labelFilter)
      && (statusFilter === "All statuses" || displayStatus === statusFilter)
      && (!fromDate || sessionDate >= fromDate)
      && (!toDate || sessionDate <= toDate);
  }), [fromDate, index.sessions, labelFilter, statusFilter, toDate]);

  function clearFilters() {
    setLabelFilter("All labels");
    setStatusFilter("All statuses");
    setFromDate("");
    setToDate("");
  }

  const hasFilters = labelFilter !== "All labels" || statusFilter !== "All statuses" || fromDate || toDate;

  return (
    <section className="panel sessions-panel" aria-labelledby="sessions-heading">
      <div className="panel-heading">
        <div>
          <p className="panel-kicker">Recorded history</p>
          <h2 id="sessions-heading">Past sessions</h2>
        </div>
        <div className="sessions-heading-actions">
          <span className="count-badge">{filteredSessions.length} of {index.sessions.length} shown</span>
          <button className="button button-quiet" type="button" onClick={loadIndex} disabled={isLoading}>
            {isLoading ? "Refreshing…" : "Refresh"}
          </button>
        </div>
      </div>

      {isLoading ? <p className="empty-state">Loading recorded sessions…</p> : null}
      {!isLoading && index.sessions.length === 0 ? (
        <p className="empty-state">No recorded sessions have been finalized yet.</p>
      ) : null}

      {index.sessions.length > 0 ? (
        <>
          <div className="session-filters" aria-label="Session history filters">
            <label>
              Label
              <select value={labelFilter} onChange={(event) => setLabelFilter(event.target.value)}>
                {LABEL_OPTIONS.map((label) => <option key={label} value={label}>{label}</option>)}
              </select>
            </label>
            <label>
              Status
              <select value={statusFilter} onChange={(event) => setStatusFilter(event.target.value)}>
                {STATUS_OPTIONS.map((status) => <option key={status} value={status}>{status === "temporary" ? "Temporary artifact" : status}</option>)}
              </select>
            </label>
            <label>
              From date
              <input type="date" value={fromDate} onChange={(event) => setFromDate(event.target.value)} />
            </label>
            <label>
              To date
              <input type="date" value={toDate} onChange={(event) => setToDate(event.target.value)} />
            </label>
            {hasFilters ? <button className="button button-quiet" type="button" onClick={clearFilters}>Clear filters</button> : null}
          </div>
          {filteredSessions.length === 0 ? <p className="empty-state">No sessions match the selected history filters.</p> : null}
          {filteredSessions.length > 0 ? (
            <div className="sessions-layout">
              <div className="session-list" aria-label="Recorded sessions">
                {filteredSessions.map((session) => {
              const isSelected = selectedSession?.metadata.session_id === session.session_id;
              return (
                <article className={`session-list-item ${isSelected ? "session-list-item-selected" : ""}`} key={session.session_id}>
                  <div className="session-list-main">
                    <div>
                      <h3>{session.label}</h3>
                      <p>{formatTimestamp(session.started_at)}</p>
                    </div>
                    <span className={`session-status session-status-${session.is_temporary ? "temporary" : session.status}`}>
                      {session.is_temporary ? "Recovery needed" : session.status}
                    </span>
                  </div>
                  <p className="session-list-stats">
                    {session.scan_count} scans · {session.unique_bssid_count} BSSIDs · {formatDuration(session.duration_seconds)}
                  </p>
                  {session.is_temporary ? (
                    <p className="session-list-note">Resolve this item in Session recovery before opening it.</p>
                  ) : (
                    <button className="button button-quiet" type="button" onClick={() => openSession(session.session_id)} disabled={isLoadingSession}>
                      {isSelected ? "Open" : "View session"}
                    </button>
                  )}
                </article>
              );
            })}
              </div>

              <div className="session-detail" aria-live="polite" ref={detailRef} tabIndex="-1">
            {isLoadingSession ? <p className="empty-state">Loading selected recording…</p> : null}
            {!isLoadingSession && !selectedSession ? (
              <p className="empty-state">Choose a completed session to inspect its scans and captured networks.</p>
            ) : null}
            {!isLoadingSession && selectedSession ? (
              <>
                <div className="session-detail-heading">
                  <div>
                    <p className="panel-kicker">Selected recording</p>
                    <h3>{selectedSession.metadata.label}</h3>
                  </div>
                  <span className={`session-status session-status-${selectedSession.metadata.status}`}>
                    {selectedSession.metadata.status}
                  </span>
                </div>
                <dl className="session-details">
                  <div><dt>Started</dt><dd>{formatTimestamp(selectedSession.metadata.started_at)}</dd></div>
                  <div><dt>Ended</dt><dd>{formatTimestamp(selectedSession.metadata.ended_at)}</dd></div>
                  <div><dt>Duration</dt><dd>{formatDuration(selectedSession.metadata.duration_seconds)}</dd></div>
                  <div><dt>Scans</dt><dd>{selectedSession.metadata.scan_count}</dd></div>
                  <div><dt>Unique BSSIDs</dt><dd>{selectedSession.metadata.unique_bssid_count}</dd></div>
                  <div><dt>Interruptions</dt><dd>{selectedSession.metadata.interruptions.length}</dd></div>
                </dl>
                <p className="session-notes"><strong>Notes:</strong> {selectedSession.metadata.notes || "None"}</p>

                {selectedSession.observations.length === 0 ? (
                  <p className="empty-state">This session finalized without any completed scans.</p>
                ) : (
                  <>
                    <h3 className="session-section-heading">Captured scans</h3>
                    <div className="table-wrap">
                      <table>
                        <thead><tr><th scope="col">Scan</th><th scope="col">Recorded</th><th scope="col">Networks</th><th scope="col">Inspect</th></tr></thead>
                        <tbody>
                          {selectedSession.observations.map((observation) => (
                            <tr key={observation.scan_id}>
                              <td>{observation.scan_id}</td>
                              <td>{formatTimestamp(observation.recorded_at)}</td>
                              <td>{observation.networks.length}</td>
                              <td><button className="button button-quiet" type="button" onClick={() => setSelectedScanId(observation.scan_id)} disabled={selectedScanId === observation.scan_id}>View networks</button></td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>

                    {selectedObservation ? (
                      <div className="selected-scan">
                        <div className="session-detail-heading">
                          <h3>Scan {selectedObservation.scan_id} networks</h3>
                          <span className="count-badge">{selectedObservation.networks.length} detected</span>
                        </div>
                        {selectedObservation.networks.length === 0 ? (
                          <p className="empty-state">No networks were found in this completed scan.</p>
                        ) : (
                          <div className="table-wrap">
                            <table>
                              <thead><tr><th scope="col">SSID</th><th scope="col">BSSID</th><th scope="col">RSSI</th><th scope="col">Channel</th><th scope="col">Encryption</th></tr></thead>
                              <tbody>
                                {selectedObservation.networks.map((network) => (
                                  <tr key={network.bssid}>
                                    <td title={networkName(network.ssid)}>{networkName(network.ssid)}</td>
                                    <td>{network.bssid}</td>
                                    <td>{network.rssi_dbm} dBm</td>
                                    <td>{network.channel}</td>
                                    <td>{network.encryption}</td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          </div>
                        )}
                      </div>
                    ) : null}
                  </>
                )}
              </>
            ) : null}
              </div>
            </div>
          ) : null}
        </>
      ) : null}

      {index.issues.map((issue) => <p className="alert" key={issue.filename} role="alert">Could not validate {issue.filename}: {issue.detail}</p>)}
      {error ? <p className="alert" role="alert">{error}</p> : null}
    </section>
  );
}