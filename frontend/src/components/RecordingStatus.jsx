import { useEffect, useState } from "react";

import { getRecordingStatus, startRecording, stopRecording } from "../api/client.js";
import { createLiveSocket } from "../api/websocket.js";

const SESSION_LABELS = ["Police Observed", "Baseline", "Unknown"];
const INITIAL_STATUS = {
  state: "IDLE",
  metadata: null,
  elapsed_seconds: null,
};

function formatDuration(seconds) {
  if (!Number.isInteger(seconds) || seconds < 0) {
    return "0:00:00";
  }

  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  const remainingSeconds = seconds % 60;
  return `${hours}:${String(minutes).padStart(2, "0")}:${String(remainingSeconds).padStart(2, "0")}`;
}

export function RecordingStatus() {
  const [status, setStatus] = useState(INITIAL_STATUS);
  const [label, setLabel] = useState("");
  const [notes, setNotes] = useState("");
  const [error, setError] = useState(null);
  const [pendingAction, setPendingAction] = useState(null);
  const isEditable = status.state === "IDLE";
  const isRecording = status.state === "RECORDING";
  const isInterrupted = status.state === "INTERRUPTED";
  const canStop = isRecording || isInterrupted;
  const isPending = pendingAction !== null;

  useEffect(() => {
    let active = true;

    getRecordingStatus()
      .then((nextStatus) => {
        if (!active) {
          return;
        }
        setStatus(nextStatus);
        setLabel(nextStatus.metadata?.label ?? "");
        setNotes(nextStatus.metadata?.notes ?? "");
      })
      .catch(() => {
        if (active) {
          setError("Could not load recording status from the local backend.");
        }
      });

    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    let active = true;
    const socket = createLiveSocket({
      onOpen: () => {},
      onClose: () => {},
      onError: () => {},
      onMessage: (messageEvent) => {
        if (!active) {
          return;
        }
        try {
          const event = JSON.parse(messageEvent.data);
          if (event.event_type === "recording_status" && event.recording) {
            setStatus(event.recording);
            setLabel(event.recording.metadata?.label ?? "");
            setNotes(event.recording.metadata?.notes ?? "");
          }
        } catch {
          // Recording REST controls remain available if an unrelated live event is malformed.
        }
      },
    });

    return () => {
      active = false;
      socket.close();
    };
  }, []);

  useEffect(() => {
    if (status.state !== "RECORDING") {
      return undefined;
    }

    const interval = window.setInterval(() => {
      getRecordingStatus()
        .then(setStatus)
        .catch(() => {
          // The visible active state remains usable while the next refresh retries.
        });
    }, 1000);

    return () => window.clearInterval(interval);
  }, [status.state]);

  async function handleSubmit(event) {
    event.preventDefault();
    if (!label) {
      setError("Select a session label before starting recording.");
      return;
    }

    setError(null);
    setPendingAction("start");
    try {
      const nextStatus = await startRecording({ label, notes });
      setStatus(nextStatus);
      setLabel(nextStatus.metadata?.label ?? label);
      setNotes(nextStatus.metadata?.notes ?? notes);
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setPendingAction(null);
    }
  }

  async function handleStop() {
    const previousStatus = status;
    setError(null);
    setPendingAction("stop");
    setStatus((currentStatus) => ({ ...currentStatus, state: "FINALIZING" }));
    try {
      const nextStatus = await stopRecording();
      setStatus(nextStatus);
      if (nextStatus.state === "IDLE") {
        setLabel("");
        setNotes("");
      }
    } catch (requestError) {
      setStatus(previousStatus);
      setError(requestError.message);
    } finally {
      setPendingAction(null);
    }
  }

  return (
    <section className="panel recording-panel" aria-labelledby="recording-heading">
      <div className="panel-heading">
        <div>
          <p className="panel-kicker">Session capture</p>
          <h2 id="recording-heading">Recording status</h2>
        </div>
        <p className={`recording-state recording-state-${status.state.toLowerCase()}`} data-testid="recording-state">
          {status.state === "IDLE" ? "Inactive" : status.state}
        </p>
      </div>
      {status.state === "FINALIZING" ? (
        <p>Finalizing recording session…</p>
      ) : isInterrupted ? (
        <p>
          Recording was interrupted. The current session will resume if the serial device reconnects, or
          you can stop it now to preserve the interrupted session.
        </p>
      ) : status.metadata ? (
        <p>
          Recording session <strong>{status.metadata.label}</strong> is active.
        </p>
      ) : (
        <p>Live monitoring is active independently; scan observations are not being saved.</p>
      )}
      <form className="recording-form" onSubmit={handleSubmit}>
        <p className="field">
          <label htmlFor="recording-label">
            Session label
            <select
              id="recording-label"
              value={label}
              onChange={(event) => setLabel(event.target.value)}
              disabled={!isEditable || isPending}
              required
            >
              <option value="">Select a label</option>
              {SESSION_LABELS.map((sessionLabel) => (
                <option key={sessionLabel} value={sessionLabel}>
                  {sessionLabel}
                </option>
              ))}
            </select>
          </label>
        </p>
        <p className="field">
          <label htmlFor="recording-notes">
            Notes (optional)
            <textarea
              id="recording-notes"
              value={notes}
              onChange={(event) => setNotes(event.target.value)}
              disabled={!isEditable || isPending}
              rows="3"
            />
          </label>
        </p>
        <button className="button button-primary" type="submit" disabled={!isEditable || isPending}>
          {pendingAction === "start" ? "Starting recording…" : "Start recording"}
        </button>
      </form>
      {canStop || status.state === "FINALIZING" ? (
        <button className="button button-danger" type="button" onClick={handleStop} disabled={!canStop || isPending}>
          {pendingAction === "stop" ? "Finalizing recording…" : "Stop recording"}
        </button>
      ) : null}
      {status.metadata ? (
        <dl className="recording-details">
          <div>
            <dt>Session ID</dt>
            <dd>{status.metadata.session_id}</dd>
          </div>
          <div>
            <dt>Stored notes</dt>
            <dd>{status.metadata.notes || "None"}</dd>
          </div>
          <div>
            <dt>Recording duration</dt>
            <dd data-testid="recording-duration">{formatDuration(status.elapsed_seconds)}</dd>
          </div>
          <div>
            <dt>Scans collected</dt>
            <dd data-testid="recording-scan-count">{status.metadata.scan_count}</dd>
          </div>
          <div>
            <dt>Unique BSSIDs observed</dt>
            <dd data-testid="recording-unique-bssid-count">{status.metadata.unique_bssid_count}</dd>
          </div>
        </dl>
      ) : null}
      {error ? <p className="alert" role="alert">{error}</p> : null}
    </section>
  );
}