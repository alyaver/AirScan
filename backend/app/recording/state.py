"""Thread-safe recording lifecycle state independent from live scanning."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from threading import Lock


class RecordingState(str, Enum):
    """The explicit lifecycle of one user-controlled recording session."""

    IDLE = "IDLE"
    STARTING = "STARTING"
    RECORDING = "RECORDING"
    STOPPING = "STOPPING"
    FINALIZING = "FINALIZING"
    INTERRUPTED = "INTERRUPTED"
    ERROR = "ERROR"


class InvalidRecordingTransitionError(RuntimeError):
    """Raised when a lifecycle operation is not valid in the current state."""


@dataclass(frozen=True)
class RecordingStateDetails:
    """Atomic recording lifecycle snapshot for future API and storage workflows."""

    state: RecordingState
    session_id: str | None
    started_at: datetime | None
    detail: str | None


class RecordingStateMachine:
    """Own the lifecycle and identity of at most one recording session.

    This component deliberately does not receive scans, create session writers,
    or observe serial events directly. Future workflow code must explicitly call
    it at lifecycle boundaries, keeping live monitoring independent from whether
    recording is active.
    """

    def __init__(self) -> None:
        self._state = RecordingState.IDLE
        self._session_id: str | None = None
        self._started_at: datetime | None = None
        self._detail: str | None = None
        self._lock = Lock()

    def details(self) -> RecordingStateDetails:
        """Return an atomic, immutable lifecycle snapshot."""

        with self._lock:
            return self._details_unlocked()

    def begin_start(self, session_id: str, started_at: datetime) -> RecordingStateDetails:
        """Reserve the sole active-session identity before storage is initialized."""

        if not session_id:
            raise ValueError("Recording session ID must not be empty.")
        _require_utc_timestamp(started_at)

        with self._lock:
            self._require_state(RecordingState.IDLE, "start recording")
            self._state = RecordingState.STARTING
            self._session_id = session_id
            self._started_at = started_at
            self._detail = None
            return self._details_unlocked()

    def mark_recording(self) -> RecordingStateDetails:
        """Mark a successfully initialized session ready to accept observations."""

        with self._lock:
            self._require_state(RecordingState.STARTING, "begin recording")
            self._state = RecordingState.RECORDING
            return self._details_unlocked()

    def request_stop(self) -> RecordingStateDetails:
        """Set the stop boundary before pending observations are finalized."""

        with self._lock:
            if self._state not in (RecordingState.RECORDING, RecordingState.INTERRUPTED):
                raise InvalidRecordingTransitionError(
                    f"Cannot stop recording while recording state is {self._state.value}."
                )
            self._state = RecordingState.STOPPING
            return self._details_unlocked()

    def resume(self) -> RecordingStateDetails:
        """Resume the preserved session identity after its serial connection returns."""

        with self._lock:
            self._require_state(RecordingState.INTERRUPTED, "resume recording")
            self._state = RecordingState.RECORDING
            self._detail = None
            return self._details_unlocked()

    def begin_finalization(self) -> RecordingStateDetails:
        """Mark that all pending recording work is being durably finalized."""

        with self._lock:
            self._require_state(RecordingState.STOPPING, "finalize recording")
            self._state = RecordingState.FINALIZING
            return self._details_unlocked()

    def complete(self) -> RecordingStateDetails:
        """Clear the active identity after successful finalization."""

        with self._lock:
            self._require_state(RecordingState.FINALIZING, "complete recording")
            self._clear_unlocked()
            return self._details_unlocked()

    def interrupt(self, detail: str) -> RecordingStateDetails:
        """Preserve the active identity after disconnect or backend shutdown."""

        if not detail:
            raise ValueError("Recording interruption detail must not be empty.")

        with self._lock:
            self._require_in_progress("interrupt recording")
            self._state = RecordingState.INTERRUPTED
            self._detail = detail
            return self._details_unlocked()

    def fail(self, detail: str) -> RecordingStateDetails:
        """Preserve the active identity after a non-recoverable recording failure."""

        if not detail:
            raise ValueError("Recording error detail must not be empty.")

        with self._lock:
            self._require_in_progress("fail recording")
            self._state = RecordingState.ERROR
            self._detail = detail
            return self._details_unlocked()

    def reset_terminal_state(self) -> RecordingStateDetails:
        """Clear an interrupted or failed identity after its outcome is handled."""

        with self._lock:
            if self._state not in (RecordingState.INTERRUPTED, RecordingState.ERROR):
                raise InvalidRecordingTransitionError(
                    f"Cannot reset recording while state is {self._state.value}."
                )
            self._clear_unlocked()
            return self._details_unlocked()

    def _require_state(self, expected: RecordingState, operation: str) -> None:
        if self._state != expected:
            raise InvalidRecordingTransitionError(
                f"Cannot {operation} while recording state is {self._state.value}."
            )

    def require_recording(self) -> RecordingStateDetails:
        """Return the active snapshot only while observations may be recorded."""

        with self._lock:
            self._require_state(RecordingState.RECORDING, "record a scan")
            return self._details_unlocked()

    def active_recording(self) -> RecordingStateDetails | None:
        """Return the active identity, or ``None`` outside the recording state."""

        with self._lock:
            if self._state is not RecordingState.RECORDING:
                return None
            return self._details_unlocked()

    def _require_in_progress(self, operation: str) -> None:
        if self._state not in {
            RecordingState.STARTING,
            RecordingState.RECORDING,
            RecordingState.STOPPING,
            RecordingState.FINALIZING,
        }:
            raise InvalidRecordingTransitionError(
                f"Cannot {operation} while recording state is {self._state.value}."
            )

    def _clear_unlocked(self) -> None:
        self._state = RecordingState.IDLE
        self._session_id = None
        self._started_at = None
        self._detail = None

    def _details_unlocked(self) -> RecordingStateDetails:
        return RecordingStateDetails(
            state=self._state,
            session_id=self._session_id,
            started_at=self._started_at,
            detail=self._detail,
        )


def _require_utc_timestamp(value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() != timezone.utc.utcoffset(value):
        raise ValueError("Recording start timestamp must use the UTC offset.")