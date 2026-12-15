from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.storage.models import ScanObservation, SessionMetadata
from app.storage.session_loader import (
    SessionLoadTemporaryError,
    SessionLoadTooLargeError,
    SessionLoader,
)
from app.storage.sessions import TemporarySessionWriter


STARTED_AT = datetime(2026, 12, 7, 3, 30, tzinfo=timezone.utc)
FIRST_SESSION_ID = "7f2a9c2183ce4fa79ebd7dbdc5f8e9a1"
SECOND_SESSION_ID = "d4ea7b4187ed411eacbbf9e72c2a4d51"


def build_observation(scan_id: int, *, bssid: str = "aa:bb:cc:dd:ee:ff") -> ScanObservation:
    return ScanObservation(
        recorded_at=STARTED_AT + timedelta(seconds=scan_id),
        scan_id=scan_id,
        networks=[
            {
                "ssid": f"AirScan {scan_id}",
                "bssid": bssid,
                "rssi_dbm": -50,
                "channel": 6,
                "encryption": "Encrypted",
            }
        ],
    )


def create_finalized_session(data_dir: Path, session_id: str, observations: list[ScanObservation]) -> Path:
    writer = TemporarySessionWriter(
        data_dir,
        SessionMetadata(session_id=session_id, label="Baseline", started_at=STARTED_AT, status="active"),
    )
    for observation in observations:
        writer.append(observation)
    return writer.finalize(STARTED_AT + timedelta(minutes=5))


def build_client(data_dir: Path) -> TestClient:
    return TestClient(
        create_app(
            Settings(
                host="127.0.0.1",
                port=8000,
                serial_baud_rate=115200,
                serial_port=None,
                data_dir=data_dir,
            )
        )
    )


def test_session_loader_loads_only_the_requested_valid_finalized_session(tmp_path: Path) -> None:
    data_dir = tmp_path / "recording-data"
    create_finalized_session(data_dir, FIRST_SESSION_ID, [build_observation(1), build_observation(2)])
    create_finalized_session(data_dir, SECOND_SESSION_ID, [build_observation(3, bssid="11:22:33:44:55:66")])

    loaded = SessionLoader(data_dir).load(FIRST_SESSION_ID)
    response = build_client(data_dir).get(f"/api/sessions/{FIRST_SESSION_ID}")

    assert loaded.metadata.session_id == FIRST_SESSION_ID
    assert [observation.scan_id for observation in loaded.observations] == [1, 2]
    assert response.status_code == 200
    assert response.json()["metadata"]["session_id"] == FIRST_SESSION_ID
    assert [observation["scan_id"] for observation in response.json()["observations"]] == [1, 2]


def test_session_loader_returns_controlled_errors_for_missing_temporary_and_malformed_sessions(tmp_path: Path) -> None:
    data_dir = tmp_path / "recording-data"
    temporary_writer = TemporarySessionWriter(
        data_dir,
        SessionMetadata(session_id=FIRST_SESSION_ID, label="Unknown", started_at=STARTED_AT, status="active"),
    )
    malformed_path = create_finalized_session(data_dir, SECOND_SESSION_ID, [build_observation(1)])
    malformed = json.loads(malformed_path.read_text(encoding="utf-8"))
    malformed["observations"][0]["scan_id"] = 0
    malformed_path.write_text(json.dumps(malformed), encoding="utf-8", newline="\n")
    client = build_client(data_dir)

    with pytest.raises(SessionLoadTemporaryError):
        SessionLoader(data_dir).load(FIRST_SESSION_ID)
    missing = client.get("/api/sessions/8ab1c2d3e4f546789abcdeff00112233")
    temporary = client.get(f"/api/sessions/{FIRST_SESSION_ID}")
    invalid = client.get(f"/api/sessions/{SECOND_SESSION_ID}")

    assert temporary_writer.path.exists()
    assert missing.status_code == 404
    assert temporary.status_code == 409
    assert "recovery workflow" in temporary.json()["detail"]
    assert invalid.status_code == 422
    assert "scan_id" in invalid.json()["detail"]


def test_session_loader_enforces_a_bounded_size_and_loads_a_large_synthetic_session(tmp_path: Path) -> None:
    data_dir = tmp_path / "recording-data"
    observations = [
        build_observation(scan_id, bssid=f"AA:BB:CC:DD:{scan_id // 256:02X}:{scan_id % 256:02X}")
        for scan_id in range(1, 501)
    ]
    session_path = create_finalized_session(data_dir, FIRST_SESSION_ID, observations)

    loaded = SessionLoader(data_dir).load(FIRST_SESSION_ID)

    assert len(loaded.observations) == 500
    with pytest.raises(SessionLoadTooLargeError):
        SessionLoader(data_dir, max_session_bytes=session_path.stat().st_size - 1).load(FIRST_SESSION_ID)


def test_session_loader_rejects_ambiguous_and_mismatched_finalized_artifacts(tmp_path: Path) -> None:
    data_dir = tmp_path / "recording-data"
    first_path = create_finalized_session(data_dir, FIRST_SESSION_ID, [build_observation(1)])
    duplicate_path = first_path.with_name(f"duplicate_{FIRST_SESSION_ID}.json")
    duplicate_path.write_text(first_path.read_text(encoding="utf-8"), encoding="utf-8", newline="\n")

    ambiguous = build_client(data_dir).get(f"/api/sessions/{FIRST_SESSION_ID}")

    assert ambiguous.status_code == 409
    duplicate_path.unlink()
    mismatched_payload = json.loads(first_path.read_text(encoding="utf-8"))
    mismatched_payload["session_id"] = SECOND_SESSION_ID
    first_path.write_text(json.dumps(mismatched_payload), encoding="utf-8", newline="\n")

    mismatched = build_client(data_dir).get(f"/api/sessions/{FIRST_SESSION_ID}")

    assert mismatched.status_code == 422
    assert "does not match its metadata" in mismatched.json()["detail"]