import { useEffect, useState } from "react";

import { getRecordingStatus, startRecording } from "../api/client.js";

const SESSION_LABELS = ["Police Observed", "Baseline", "Unknown"];
const INITIAL_STATUS = {
  state: "IDLE",
  metadata: null,
};

export function RecordingStatus() {
  const [status, setStatus] = useState(INITIAL_STATUS);
  const [label, setLabel] = useState("");
  const [notes, setNotes] = useState("");
  const [error, setError] = useState(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const isEditable = status.state === "IDLE";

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

  async function handleSubmit(event) {
    event.preventDefault();
    if (!label) {
      setError("Select a session label before starting recording.");
      return;
    }

    setError(null);
    setIsSubmitting(true);
    try {
      const nextStatus = await startRecording({ label, notes });
      setStatus(nextStatus);
      setLabel(nextStatus.metadata?.label ?? label);
      setNotes(nextStatus.metadata?.notes ?? notes);
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <section aria-labelledby="recording-heading">
      <h2 id="recording-heading">Recording status</h2>
      <p data-testid="recording-state">{status.state === "IDLE" ? "Inactive" : status.state}</p>
      {status.metadata ? (
        <p>
          Recording session <strong>{status.metadata.label}</strong> is active.
        </p>
      ) : (
        <p>Live monitoring is active independently; scan observations are not being saved.</p>
      )}
      <form onSubmit={handleSubmit}>
        <p>
          <label htmlFor="recording-label">
            Session label
            <select
              id="recording-label"
              value={label}
              onChange={(event) => setLabel(event.target.value)}
              disabled={!isEditable || isSubmitting}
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
        <p>
          <label htmlFor="recording-notes">
            Notes (optional)
            <textarea
              id="recording-notes"
              value={notes}
              onChange={(event) => setNotes(event.target.value)}
              disabled={!isEditable || isSubmitting}
              rows="3"
            />
          </label>
        </p>
        <button type="submit" disabled={!isEditable || isSubmitting}>
          {isSubmitting ? "Starting recording…" : "Start recording"}
        </button>
      </form>
      {status.metadata ? (
        <dl>
          <div>
            <dt>Session ID</dt>
            <dd>{status.metadata.session_id}</dd>
          </div>
          <div>
            <dt>Stored notes</dt>
            <dd>{status.metadata.notes || "None"}</dd>
          </div>
        </dl>
      ) : null}
      {error ? <p role="alert">{error}</p> : null}
    </section>
  );
}