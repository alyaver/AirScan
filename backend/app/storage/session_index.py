"""Read-only discovery of finalized and recoverable recording session artifacts."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from app.storage.models import SessionMetadata
from app.storage.sessions import SESSIONS_DIRECTORY_NAME


@dataclass(frozen=True)
class IndexedSession:
    """Compact metadata for one validated session artifact without observations."""

    path: Path
    metadata: SessionMetadata
    is_temporary: bool


@dataclass(frozen=True)
class SessionIndexIssue:
    """A preserved session artifact that cannot safely be listed as valid metadata."""

    path: Path
    detail: str


@dataclass(frozen=True)
class SessionIndex:
    """Read-only listing of valid session metadata and invalid-artifact issues."""

    sessions: tuple[IndexedSession, ...]
    issues: tuple[SessionIndexIssue, ...]


class SessionIndexService:
    """Discover session artifacts without loading their observations for analysis."""

    def __init__(self, data_dir: Path) -> None:
        self._data_dir = data_dir

    def inspect(self) -> SessionIndex:
        """List valid finalized and temporary sessions newest-first without mutation."""

        directory = self._data_dir / SESSIONS_DIRECTORY_NAME
        if not directory.exists():
            return SessionIndex((), ())

        sessions: list[IndexedSession] = []
        issues: list[SessionIndexIssue] = []
        paths = sorted((*directory.glob("*.json"), *directory.glob("*.json.tmp")))
        for path in paths:
            is_temporary = path.name.endswith(".json.tmp")
            try:
                metadata = _load_session_metadata(path, is_temporary=is_temporary)
            except Exception as error:
                issues.append(SessionIndexIssue(path, str(error)))
            else:
                sessions.append(IndexedSession(path, metadata, is_temporary))

        sessions.sort(key=lambda session: (session.metadata.started_at, session.path.name), reverse=True)
        return SessionIndex(tuple(sessions), tuple(issues))


def _load_session_metadata(path: Path, *, is_temporary: bool) -> SessionMetadata:
    """Validate a session document's top-level metadata without constructing observations."""

    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("Session document must be a JSON object.")
    observations_payload = payload.pop("observations", None)
    if not isinstance(observations_payload, list):
        raise ValueError("Session observations must be a JSON array.")

    metadata = SessionMetadata.model_validate_json(json.dumps(payload))
    if is_temporary and metadata.status != "active":
        raise ValueError("Temporary session files must have active status.")
    if not is_temporary and metadata.status == "active":
        raise ValueError("Finalized session files must not have active status.")
    return metadata