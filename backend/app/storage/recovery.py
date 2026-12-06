"""Explicit discovery and resolution of crash-left temporary recording sessions."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Literal

from app.storage.models import RecoveryStatus, ScanObservation, SessionMetadata
from app.storage.naming import build_session_filename
from app.storage.sessions import SESSIONS_DIRECTORY_NAME, _session_payload


RECOVERY_DIRECTORY_NAME = "recovery"
RecoveryAction = Literal["recover", "keep", "abandon"]


class RecoveryNotFoundError(LookupError):
    """Raised when no valid recoverable temporary session has the requested ID."""


class RecoveryConflictError(RuntimeError):
    """Raised when recovery would overwrite an existing finalized session artifact."""


@dataclass(frozen=True)
class RecoverableSession:
    """Validated crash-left temporary session plus its explicit recovery decision."""

    metadata: SessionMetadata
    observations: tuple[ScanObservation, ...]
    temporary_path: Path
    recovery_status: RecoveryStatus


@dataclass(frozen=True)
class RecoveryIssue:
    """A temporary artifact that remains preserved but cannot safely be recovered."""

    path: Path
    detail: str


@dataclass(frozen=True)
class RecoveryReport:
    """Read-only recovery discovery snapshot."""

    sessions: tuple[RecoverableSession, ...]
    issues: tuple[RecoveryIssue, ...]


class SessionRecoveryService:
    """Discover and explicitly resolve recoverable `.json.tmp` session files."""

    def __init__(self, data_dir: Path, *, clock: Callable[[], datetime] | None = None) -> None:
        self._data_dir = data_dir
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    def inspect(self) -> RecoveryReport:
        """Return all valid recovery candidates and preserved invalid-file issues."""

        sessions: list[RecoverableSession] = []
        issues: list[RecoveryIssue] = []
        directory = self._data_dir / SESSIONS_DIRECTORY_NAME
        if not directory.exists():
            return RecoveryReport((), ())

        for path in sorted(directory.glob("*.json.tmp")):
            try:
                metadata, observations = _load_temporary_session(path)
                sessions.append(
                    RecoverableSession(
                        metadata=metadata,
                        observations=observations,
                        temporary_path=path,
                        recovery_status=self._read_status(metadata.session_id),
                    )
                )
            except Exception as error:
                issues.append(RecoveryIssue(path, str(error)))
        return RecoveryReport(tuple(sessions), tuple(issues))

    def resolve(self, session_id: str, action: RecoveryAction) -> RecoverableSession:
        """Explicitly recover, keep, or abandon one validated temporary artifact."""

        candidate = next(
            (item for item in self.inspect().sessions if item.metadata.session_id == session_id),
            None,
        )
        if candidate is None:
            raise RecoveryNotFoundError(f"No recoverable temporary session exists for {session_id}.")

        if action == "recover":
            return self._recover(candidate)
        status = "pending" if action == "keep" else "discarded"
        decision = RecoveryStatus(
            session_id=session_id,
            status=status,
            detected_at=self._clock(),
            detail=("Kept for manual inspection." if action == "keep" else "Explicitly abandoned by user."),
        )
        self._write_status(decision)
        return RecoverableSession(
            metadata=candidate.metadata,
            observations=candidate.observations,
            temporary_path=candidate.temporary_path,
            recovery_status=decision,
        )

    def _recover(self, candidate: RecoverableSession) -> RecoverableSession:
        ended_at = self._clock()
        metadata = SessionMetadata.model_validate(
            candidate.metadata.model_dump()
            | {
                "ended_at": ended_at,
                "duration_seconds": int((ended_at - candidate.metadata.started_at).total_seconds()),
                "status": "recovered",
            }
        )
        finalized_path = candidate.temporary_path.with_name(
            build_session_filename(metadata.started_at, metadata.session_id)
        )
        if finalized_path.exists():
            raise RecoveryConflictError(f"Finalized session file already exists: {finalized_path}")
        replacement_path = finalized_path.with_name(f"{finalized_path.name}.writing")
        _write_json_snapshot(replacement_path, _session_payload(metadata, list(candidate.observations)), exclusive=True)
        try:
            replacement_path.replace(finalized_path)
        except Exception:
            replacement_path.unlink(missing_ok=True)
            raise
        candidate.temporary_path.unlink()
        decision = RecoveryStatus(
            session_id=metadata.session_id,
            status="recovered",
            detected_at=self._clock(),
            detail=f"Recovered to {finalized_path.name}.",
        )
        self._write_status(decision)
        return RecoverableSession(metadata, candidate.observations, candidate.temporary_path, decision)

    def _read_status(self, session_id: str) -> RecoveryStatus:
        path = self._status_path(session_id)
        if not path.exists():
            return RecoveryStatus(session_id=session_id, status="pending", detected_at=self._clock())
        return RecoveryStatus.model_validate_json(path.read_text(encoding="utf-8"))

    def _write_status(self, status: RecoveryStatus) -> None:
        path = self._status_path(status.session_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        replacement_path = path.with_name(f"{path.name}.writing")
        _write_json_snapshot(replacement_path, status.model_dump(mode="json"))
        replacement_path.replace(path)

    def _status_path(self, session_id: str) -> Path:
        return self._data_dir / RECOVERY_DIRECTORY_NAME / f"{session_id}.json"


def _load_temporary_session(path: Path) -> tuple[SessionMetadata, tuple[ScanObservation, ...]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("Temporary session document must be a JSON object.")
    observations_payload = payload.pop("observations")
    if not isinstance(observations_payload, list):
        raise ValueError("Temporary session observations must be a JSON array.")
    metadata = SessionMetadata.model_validate_json(json.dumps(payload))
    if metadata.status != "active":
        raise ValueError("Temporary session metadata must have active status.")
    observations = tuple(
        ScanObservation.model_validate_json(json.dumps(item)) for item in observations_payload
    )
    if metadata.scan_count != len(observations):
        raise ValueError("Temporary session scan count does not match its observations.")
    return metadata, observations


def _write_json_snapshot(path: Path, payload: object, *, exclusive: bool = False) -> None:
    mode = "x" if exclusive else "w"
    serialized = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
    with path.open(mode, encoding="utf-8", newline="\n") as stream:
        stream.write(serialized)
        stream.flush()
        os.fsync(stream.fileno())