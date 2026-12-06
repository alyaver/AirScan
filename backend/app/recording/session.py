"""Explicit recording-session start and stop orchestration."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
from typing import Callable

from app.recording.state import RecordingState, RecordingStateMachine
from app.serial.state import ConnectionState, ConnectionStateTracker
from app.storage.jsonl import MasterJsonlWriter
from app.storage.models import (
    MasterScanRecord,
    ScanObservation,
    SessionInterruption,
    SessionLabel,
    SessionMetadata,
)
from app.storage.naming import generate_session_id
from app.storage.sessions import TemporarySessionWriter


class RecordingUnavailableError(RuntimeError):
    """Raised when recording is requested without an active scanning device."""


@dataclass(frozen=True)
class RecordingStartResult:
    """Validated identity and metadata returned after a session starts."""

    metadata: SessionMetadata
    temporary_session_path: Path
    master_path: Path


@dataclass(frozen=True)
class RecordingStopResult:
    """Finalized metadata and artifact path returned after a successful stop."""

    metadata: SessionMetadata
    finalized_session_path: Path


class RecordingSessionCoordinator:
    """Own one recording session without changing independent live scan state."""

    _SCANNING_STATES = {ConnectionState.CONNECTED_IDLE, ConnectionState.CONNECTED_SCANNING}
    _VALID_LABELS = {"Police Observed", "Baseline", "Unknown"}

    def __init__(
        self,
        data_dir: Path,
        connection_state: ConnectionStateTracker,
        state_machine: RecordingStateMachine | None = None,
        *,
        clock: Callable[[], datetime] | None = None,
        session_id_factory: Callable[[], str] = generate_session_id,
    ) -> None:
        self._data_dir = data_dir
        self._connection_state = connection_state
        self._state_machine = state_machine or RecordingStateMachine()
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._session_id_factory = session_id_factory
        self._master_writer: MasterJsonlWriter | None = None
        self._session_writer: TemporarySessionWriter | None = None
        self._metadata: SessionMetadata | None = None
        self._lock = RLock()

    @property
    def state_machine(self) -> RecordingStateMachine:
        """Return the lifecycle owner used by this coordinator."""

        return self._state_machine

    @property
    def metadata(self) -> SessionMetadata | None:
        """Return active metadata with counters persisted by the session writer."""

        with self._lock:
            return self._session_writer.metadata if self._session_writer is not None else self._metadata

    @property
    def elapsed_seconds(self) -> int | None:
        """Return the active session's elapsed whole seconds from the backend clock."""

        with self._lock:
            started_at = self._state_machine.details().started_at
            if started_at is None:
                return None
            return max(0, int((self._clock() - started_at).total_seconds()))

    @property
    def session_writer(self) -> TemporarySessionWriter | None:
        """Return the active temporary-session writer for later stop handling."""

        with self._lock:
            return self._session_writer

    @property
    def master_writer(self) -> MasterJsonlWriter | None:
        """Return the active master writer for later stop handling."""

        with self._lock:
            return self._master_writer

    def start(self, label: SessionLabel, notes: str = "") -> RecordingStartResult:
        """Create exactly one active session after confirming scanning is available."""

        if label not in self._VALID_LABELS:
            raise ValueError("Session label must be Police Observed, Baseline, or Unknown.")
        if not isinstance(notes, str):
            raise TypeError("Session notes must be a string.")

        with self._lock:
            connection = self._connection_state.details()
            if connection.state not in self._SCANNING_STATES:
                raise RecordingUnavailableError(
                    "Recording requires an active scanning device connection."
                )

            started_at = self._clock()
            session_id = self._session_id_factory()
            self._state_machine.begin_start(session_id, started_at)
            try:
                metadata = SessionMetadata(
                    session_id=session_id,
                    label=label,
                    notes=notes,
                    started_at=started_at,
                    status="active",
                )
                session_writer = TemporarySessionWriter(self._data_dir, metadata)
                master_writer = MasterJsonlWriter(self._data_dir)
            except Exception as error:
                self._state_machine.fail(str(error) or "Could not initialize recording storage.")
                self._state_machine.reset_terminal_state()
                raise

            self._metadata = metadata
            self._session_writer = session_writer
            self._master_writer = master_writer
            self._state_machine.mark_recording()
            return RecordingStartResult(
                metadata=metadata,
                temporary_session_path=session_writer.path,
                master_path=master_writer.path,
            )

    def record_scan(self, observation: ScanObservation) -> bool:
        """Persist one post-start observation to both active recording writers.

        A scan at or before the session start boundary is live-only and returns
        ``False``. A later scan is written to both storage locations and returns
        ``True``.
        """

        if not isinstance(observation, ScanObservation):
            raise TypeError("Recording accepts ScanObservation instances only.")

        with self._lock:
            active = self._state_machine.active_recording()
            if active is None:
                return False
            if active.started_at is None or observation.recorded_at <= active.started_at:
                return False
            if self._metadata is None or self._session_writer is None or self._master_writer is None:
                raise RuntimeError("Recording state is active without initialized storage writers.")

            self._session_writer.append(observation)
            self._master_writer.append(
                MasterScanRecord(session_id=self._metadata.session_id, **observation.model_dump())
            )
            return True

    def interrupt(self, detail: str) -> bool:
        """Preserve the current temporary session after a serial or process interruption."""

        with self._lock:
            if self._state_machine.details().state is not RecordingState.RECORDING:
                return False
            if self._session_writer is None:
                raise RuntimeError("Recording state is active without an initialized session writer.")

            self._session_writer.record_interruption(
                SessionInterruption(occurred_at=self._clock(), detail=detail)
            )
            self._state_machine.interrupt(detail)
            return True

    def resume_if_available(self) -> bool:
        """Resume the preserved session only when the serial device is usable again."""

        with self._lock:
            if self._state_machine.details().state is not RecordingState.INTERRUPTED:
                return False
            if self._connection_state.details().state not in self._SCANNING_STATES:
                return False
            self._state_machine.resume()
            return True

    def stop(self) -> RecordingStopResult:
        """Stop accepting scans, atomically finalize the session, and return to idle.

        The shared coordinator lock makes the transition a scan boundary: any
        append that already holds the lock completes before stopping begins, and
        every later call to :meth:`record_scan` observes a non-recording state.
        A finalization failure intentionally leaves the temporary session file
        and writer references available for the later recovery workflow.
        """

        with self._lock:
            interrupted = self._state_machine.details().state is RecordingState.INTERRUPTED
            self._state_machine.request_stop()
            self._state_machine.begin_finalization()
            if self._session_writer is None:
                raise RuntimeError("Recording state is finalizing without an active session writer.")

            try:
                finalized_session_path = (
                    self._session_writer.finalize(self._clock(), status="interrupted")
                    if interrupted
                    else self._session_writer.finalize(self._clock())
                )
            except Exception as error:
                self._state_machine.fail(str(error) or "Could not finalize recording session.")
                raise

            metadata = self._session_writer.metadata
            self._state_machine.complete()
            self._metadata = None
            self._session_writer = None
            self._master_writer = None
            return RecordingStopResult(
                metadata=metadata,
                finalized_session_path=finalized_session_path,
            )
