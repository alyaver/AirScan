import { useEffect, useState } from "react";

import { getFrequencyAnalysis, getRepeatedBssids, getRepeatedSsids, getRssiAnalysis, getSessions } from "../api/client.js";
import { useSessionInspection } from "../sessionInspection.js";

function formatTimestamp(value) {
  const timestamp = new Date(value);
  return Number.isNaN(timestamp.getTime()) ? "Unknown" : timestamp.toLocaleString();
}

function formatSignal(value) {
  return `${value.toFixed(1)} dBm`;
}

function ssidName(ssid, isHidden) {
  return isHidden ? "Hidden network" : ssid;
}

function formatRate(rate) {
  return `${(rate * 100).toFixed(1)}%`;
}

function formatRateDifference(rate) {
  return `${rate >= 0 ? "+" : ""}${(rate * 100).toFixed(1)} pts`;
}

export function SessionComparison() {
  const { requestSessionInspection: onInspectSession } = useSessionInspection();
  const [sessions, setSessions] = useState([]);
  const [selectedIds, setSelectedIds] = useState([]);
  const [analysis, setAnalysis] = useState(null);
  const [analysisKind, setAnalysisKind] = useState(null);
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
    setAnalysisKind(null);
    setSelectedIds((current) => (
      current.includes(sessionId)
        ? current.filter((id) => id !== sessionId)
        : [...current, sessionId]
    ));
  }

  async function analyze(kind) {
    setError(null);
    setIsAnalyzing(true);
    try {
      const nextAnalysis = kind === "ssid"
        ? await getRepeatedSsids(selectedIds)
        : kind === "rssi"
          ? await getRssiAnalysis(selectedIds)
          : kind === "frequency"
            ? await getFrequencyAnalysis(selectedIds)
          : await getRepeatedBssids(selectedIds);
      setAnalysis(nextAnalysis);
      setAnalysisKind(kind);
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setIsAnalyzing(false);
    }
  }

  const selectedCount = selectedIds.length;
  const metrics = analysisKind === "ssid" ? analysis?.ssids ?? [] : analysis?.bssids ?? [];
  const allSessionCount = metrics.filter((metric) => metric.session_count === selectedCount).length;
  const partialSessionCount = metrics.filter((metric) => metric.session_count < selectedCount).length;
  const frequencyComparisonCount = analysisKind === "frequency"
    ? metrics.filter((metric) => metric.police_observed_minus_baseline_scan_rate !== null).length
    : 0;
  const lowSampleLabelCount = analysisKind === "frequency"
    ? new Set(metrics.flatMap((metric) => metric.label_frequencies.filter((frequency) => frequency.is_low_sample).map((frequency) => frequency.label))).size
    : 0;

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
            <button className="button button-primary" type="button" onClick={() => analyze("bssid")} disabled={selectedCount < 2 || isAnalyzing}>
              {isAnalyzing ? "Comparing…" : "Compare BSSIDs"}
            </button>
            <button className="button button-quiet" type="button" onClick={() => analyze("ssid")} disabled={selectedCount < 2 || isAnalyzing}>Compare SSIDs</button>
            <button className="button button-quiet" type="button" onClick={() => analyze("rssi")} disabled={selectedCount < 1 || isAnalyzing}>Analyze RSSI</button>
            <button className="button button-quiet" type="button" onClick={() => analyze("frequency")} disabled={selectedCount < 2 || isAnalyzing}>Compare frequencies</button>
            {selectedCount < 2 ? <span className="muted">Select {2 - selectedCount} more session{selectedCount === 1 ? "" : "s"}.</span> : null}
          </div>
        </>
      ) : null}

      {analysis && metrics.length === 0 ? (
        <p className="empty-state">{analysisKind === "rssi" || analysisKind === "frequency" ? "No BSSID observations were found in the selected recordings." : `No ${analysisKind === "ssid" ? "SSID" : "BSSID"} was observed repeatedly across the selected recordings.`}</p>
      ) : null}
      {analysis && metrics.length > 0 ? (
        <div className="comparison-results">
          <div className="comparison-summary">
            <div><span>{analysisKind === "rssi" || analysisKind === "frequency" ? "Observed BSSIDs" : `Repeated ${analysisKind === "ssid" ? "SSIDs" : "BSSIDs"}`}</span><strong>{metrics.length}</strong></div>
            <div><span>{analysisKind === "frequency" ? "Baseline / Police comparisons" : "In every selection"}</span><strong>{analysisKind === "frequency" ? frequencyComparisonCount : allSessionCount}</strong></div>
            <div><span>{analysisKind === "frequency" ? "Low-sample labels" : "In some selections"}</span><strong>{analysisKind === "frequency" ? lowSampleLabelCount : partialSessionCount}</strong></div>
          </div>
          {analysisKind === "frequency" ? (
            <>
              <p className="comparison-note frequency-evidence-note">{analysis.evidence_note}</p>
              <div className="table-wrap">
                <table>
                  <thead><tr><th scope="col">BSSID</th><th scope="col">Baseline</th><th scope="col">Police Observed</th><th scope="col">Police − Baseline</th><th scope="col">Source sessions</th></tr></thead>
                  <tbody>
                    {metrics.map((metric) => {
                      const baseline = metric.label_frequencies.find((frequency) => frequency.label === "Baseline");
                      const policeObserved = metric.label_frequencies.find((frequency) => frequency.label === "Police Observed");
                      return (
                        <tr key={metric.bssid}>
                          <td>{metric.bssid}</td>
                          <td>{baseline ? (
                            <div className="label-frequency-evidence">
                              <strong>{formatRate(baseline.scan_presence_rate)} scans</strong>
                              <small>{baseline.scan_presence_count} / {baseline.selected_scan_count} scans · {formatRate(baseline.session_presence_rate)} sessions ({baseline.containing_session_count} / {baseline.selected_session_count})</small>
                              {baseline.is_low_sample ? <span className="low-sample-flag">Low sample</span> : null}
                            </div>
                          ) : "Not selected"}</td>
                          <td>{policeObserved ? (
                            <div className="label-frequency-evidence">
                              <strong>{formatRate(policeObserved.scan_presence_rate)} scans</strong>
                              <small>{policeObserved.scan_presence_count} / {policeObserved.selected_scan_count} scans · {formatRate(policeObserved.session_presence_rate)} sessions ({policeObserved.containing_session_count} / {policeObserved.selected_session_count})</small>
                              {policeObserved.is_low_sample ? <span className="low-sample-flag">Low sample</span> : null}
                            </div>
                          ) : "Not selected"}</td>
                          <td>{metric.police_observed_minus_baseline_scan_rate === null ? "Both labels required" : <><strong>{formatRateDifference(metric.police_observed_minus_baseline_scan_rate)}</strong><br /><small>session {formatRateDifference(metric.police_observed_minus_baseline_session_rate)}</small></>}</td>
                          <td>{metric.label_frequencies.map((frequency) => (
                            <span className="session-evidence" key={frequency.label}>
                              {frequency.label}: {frequency.containing_session_ids.length
                                ? frequency.containing_session_ids.map((sessionId) => <button className="source-session-button" key={sessionId} type="button" onClick={() => onInspectSession(sessionId)}>Inspect {frequency.label} session {sessionId}</button>)
                                : "none"}
                            </span>
                          ))}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </>
          ) : analysisKind === "rssi" ? (
            <>
              <p className="comparison-note rssi-evidence-note">{analysis.evidence_note}</p>
              <div className="table-wrap">
                <table>
                  <thead><tr><th scope="col">BSSID</th><th scope="col">Coverage</th><th scope="col">Readings</th><th scope="col">Range</th><th scope="col">Mean / median</th><th scope="col">Spread</th><th scope="col">Session summaries</th></tr></thead>
                  <tbody>
                    {metrics.map((metric) => (
                      <tr key={metric.bssid}>
                        <td>{metric.bssid}</td>
                        <td><span className={`coverage-badge ${metric.session_count === selectedCount ? "coverage-all" : "coverage-partial"}`}>{metric.session_count} / {selectedCount} sessions</span></td>
                        <td>{metric.observation_count}</td>
                        <td>{metric.rssi_min_dbm} to {metric.rssi_max_dbm} dBm</td>
                        <td>{formatSignal(metric.rssi_mean_dbm)}<br /><small>median {formatSignal(metric.rssi_median_dbm)}</small></td>
                        <td>{metric.rssi_spread_dbm} dBm</td>
                        <td>{metric.session_summaries.map((summary) => <span className="session-evidence" key={summary.session_id}>{summary.label}: {summary.observation_count} readings, median {formatSignal(summary.rssi_median_dbm)} <button className="source-session-button" type="button" onClick={() => onInspectSession(summary.session_id)}>Inspect {summary.label} session {summary.session_id}</button></span>)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          ) : analysisKind === "ssid" ? (
            <>
              <p className="comparison-note">{analysis.evidence_note} Hidden SSIDs are kept separate by BSSID. A name omitted here may still have appeared once in a selected recording.</p>
              <div className="table-wrap">
                <table>
                  <thead><tr><th scope="col">SSID</th><th scope="col">Coverage</th><th scope="col">Scans</th><th scope="col">Distinct BSSIDs</th><th scope="col">BSSID evidence</th><th scope="col">Session evidence</th></tr></thead>
                  <tbody>
                    {metrics.map((metric) => (
                      <tr key={`${metric.ssid}-${metric.bssids.join("-")}`}>
                        <td>{ssidName(metric.ssid, metric.is_hidden)}{metric.is_hidden ? <small className="hidden-network-note">BSSID-isolated</small> : null}</td>
                        <td><span className={`coverage-badge ${metric.session_count === selectedCount ? "coverage-all" : "coverage-partial"}`}>{metric.session_count} / {selectedCount} sessions</span></td>
                        <td>{metric.scan_count}</td>
                        <td>{metric.distinct_bssid_count}</td>
                        <td>{metric.bssids.map((bssid) => <span className="session-evidence" key={bssid}>{bssid}</span>)}</td>
                        <td>{metric.session_frequencies.map((frequency) => <span className="session-evidence" key={frequency.session_id}>{frequency.label}: {frequency.scan_count} scans <button className="source-session-button" type="button" onClick={() => onInspectSession(frequency.session_id)}>Inspect {frequency.label} session {frequency.session_id}</button></span>)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          ) : (
            <>
              <p className="comparison-note">Only BSSIDs seen in more than one completed scan are returned. A BSSID omitted here may still have appeared once in a selected recording.</p>
              <div className="table-wrap">
                <table>
                  <thead><tr><th scope="col">BSSID</th><th scope="col">Coverage</th><th scope="col">Scans</th><th scope="col">Channels</th><th scope="col">Signal</th><th scope="col">Session evidence</th></tr></thead>
                  <tbody>
                    {metrics.map((metric) => (
                      <tr key={metric.bssid}>
                        <td>{metric.bssid}</td>
                        <td><span className={`coverage-badge ${metric.session_count === selectedCount ? "coverage-all" : "coverage-partial"}`}>{metric.session_count} / {selectedCount} sessions</span></td>
                        <td>{metric.scan_count}</td>
                        <td>{metric.channels.join(", ")}</td>
                        <td>{metric.rssi_min_dbm} to {metric.rssi_max_dbm} dBm<br /><small>mean {formatSignal(metric.rssi_mean_dbm)}</small></td>
                        <td>{metric.session_frequencies.map((frequency) => <span className="session-evidence" key={frequency.session_id}>{frequency.label}: {frequency.scan_count} scans <button className="source-session-button" type="button" onClick={() => onInspectSession(frequency.session_id)}>Inspect {frequency.label} session {frequency.session_id}</button></span>)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </div>
      ) : null}
      {error ? <p className="alert" role="alert">{error}</p> : null}
    </section>
  );
}
