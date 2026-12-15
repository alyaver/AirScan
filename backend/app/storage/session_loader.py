"""Bounded, validated loading of one finalized session for historical analysis."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from app.storage.models import ScanObservation, SessionMetadata
from app.storage.sessions import SESSIONS_DIRECTORY_NAME


DEFAULT_MAX_SESSION_BYTES = 16 * 1024 * 1024


class SessionLoadNotFoundError(LookupError):
    """Raised when no finalized artifact exists for the requested session ID."""


class SessionLoadTemporaryError(RuntimeError):
    """Raised when a requested session remains a recoverable temporary artifact."""


class SessionLoadAmbiguityError(RuntimeError):
    """Raised when more than one finalized artifact claims the same session ID."""


class SessionLoadValidationError(ValueError):
    """Raised when a requested session artifact cannot be safely loaded."""


class SessionLoadTooLargeError(ValueError):
    """Raised when a session artifact exceeds the configured bounded load size."""


@dataclass(frozen=True)
class LoadedSession:
    """One fully validated finalized recording session ready for analysis."""

    path: Path
    metadata: SessionMetadata
    observations: tuple[ScanObservation, ...]


class SessionLoader:
    """Load only one requested finalized session without touching unrelated artifacts."""

    def __init__(self, data_dir: Path, *, max_session_bytes: int = DEFAULT_MAX_SESSION_BYTES) -> None:
        if max_session_bytes <= 0:
            raise ValueError("Maximum session size must be positive.")
        self._data_dir = data_dir
        self._max_session_bytes = max_session_bytes

    def load(self, session_id: str) -> LoadedSession:
        """Load a fully validated finalized session identified by its stable session ID."""

        directory = self._data_dir / SESSIONS_DIRECTORY_NAME
        finalized_paths = tuple(directory.glob(f"*_{session_id}.json")) if directory.exists() else ()
        temporary_paths = tuple(directory.glob(f"*_{session_id}.json.tmp")) if directory.exists() else ()
        if len(finalized_paths) > 1:
            raise SessionLoadAmbiguityError(
                f"Multiple finalized session files exist for {session_id}."
            )
        if not finalized_paths:
            if temporary_paths:
                raise SessionLoadTemporaryError(
                    f"Session {session_id} is temporary; resolve it through the recovery workflow first."
                )
            raise SessionLoadNotFoundError(f"No finalized session exists for {session_id}.")

        path = finalized_paths[0]
        try:
            loaded = _load_finalized_session(path, self._max_session_bytes)
        except SessionLoadTooLargeError:
            raise
        except Exception as error:
            raise SessionLoadValidationError(
                f"Could not load finalized session {session_id} from {path.name}: {error}"
            ) from error
        if loaded.metadata.session_id != session_id:
            raise SessionLoadValidationError(
                f"Finalized session filename {path.name} does not match its metadata session ID."
            )
        return loaded


def _load_finalized_session(path: Path, max_session_bytes: int) -> LoadedSession:
    """Read and validate one bounded finalized-session document."""

    if path.stat().st_size > max_session_bytes:
        raise SessionLoadTooLargeError(
            f"Session file {path.name} exceeds the {max_session_bytes}-byte load limit."
        )
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("Session document must be a JSON object.")
    observations_payload = payload.pop("observations", None)
    if not isinstance(observations_payload, list):
        raise ValueError("Session observations must be a JSON array.")

    metadata = SessionMetadata.model_validate_json(json.dumps(payload))
    if metadata.status == "active":
        raise ValueError("Finalized session files must not have active status.")
    observations = tuple(
        ScanObservation.model_validate_json(json.dumps(observation))
        for observation in observations_payload
    )
    _validate_observation_summary(metadata, observations)
    return LoadedSession(path, metadata, observations)


def _validate_observation_summary(
    metadata: SessionMetadata,
    observations: tuple[ScanObservation, ...],
) -> None:
    """Verify persisted session counters and scan IDs agree with loaded observations."""

    if metadata.scan_count != len(observations):
        raise ValueError("Session scan count does not match its observations.")
    scan_ids = [observation.scan_id for observation in observations]
    if len(set(scan_ids)) != len(scan_ids):
        raise ValueError("Session observations contain duplicate scan IDs.")
    unique_bssid_count = len(
        {
            network.bssid
            for observation in observations
            for network in observation.networks
        }
    )
    if metadata.unique_bssid_count != unique_bssid_count:
        raise ValueError("Session unique BSSID count does not match its observations.")