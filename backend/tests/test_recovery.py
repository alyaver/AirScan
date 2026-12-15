from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.storage.models import ScanObservation, SessionMetadata
from app.storage.recovery import SessionRecoveryService
from app.storage.sessions import TemporarySessionWriter


STARTED_AT = datetime(2026, 12, 6, 3, 30, tzinfo=timezone.utc)
RECOVERED_AT = STARTED_AT + timedelta(minutes=5)
SESSION_ID = "7f2a9c2183ce4fa79ebd7dbdc5f8e9a1"


def create_temporary_session(data_dir: Path) -> Path:
    writer = TemporarySessionWriter(
        data_dir,
        SessionMetadata(
            session_id=SESSION_ID,
            label="Baseline",
            notes="Recovered after a simulated crash.",
            started_at=STARTED_AT,
            status="active",
        ),
    )
    writer.append(
        ScanObservation(
            recorded_at=STARTED_AT + timedelta(seconds=1),
            scan_id=1,
            networks=[
                {
                    "ssid": "AirScan",
                    "bssid": "aa:bb:cc:dd:ee:ff",
                    "rssi_dbm": -50,
                    "channel": 6,
                    "encryption": "Encrypted",
                }
            ],
        )
    )
    return writer.path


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


def test_recovery_service_discovers_preserved_temporary_sessions_and_invalid_artifacts(tmp_path: Path) -> None:
    data_dir = tmp_path / "recording-data"
    temporary_path = create_temporary_session(data_dir)
    invalid_path = temporary_path.with_name("invalid.json.tmp")
    invalid_path.write_text("{not json", encoding="utf-8")

    report = SessionRecoveryService(data_dir, clock=lambda: RECOVERED_AT).inspect()

    assert len(report.sessions) == 1
    assert report.sessions[0].metadata.session_id == SESSION_ID
    assert report.sessions[0].observations[0].scan_id == 1
    assert report.sessions[0].recovery_status.status == "pending"
    assert report.sessions[0].temporary_path == temporary_path
    assert len(report.issues) == 1
    assert report.issues[0].path == invalid_path
    assert temporary_path.exists()
    assert invalid_path.exists()


def test_recovery_service_recovers_observations_into_a_finalized_recovered_session(tmp_path: Path) -> None:
    data_dir = tmp_path / "recording-data"
    temporary_path = create_temporary_session(data_dir)
    service = SessionRecoveryService(data_dir, clock=lambda: RECOVERED_AT)

    recovered = service.resolve(SESSION_ID, "recover")
    finalized_path = temporary_path.with_suffix("")
    payload = json.loads(finalized_path.read_text(encoding="utf-8"))

    assert recovered.metadata.status == "recovered"
    assert recovered.metadata.duration_seconds == 300
    assert recovered.recovery_status.status == "recovered"
    assert temporary_path.exists() is False
    assert finalized_path.exists()
    assert payload["status"] == "recovered"
    assert payload["observations"][0]["scan_id"] == 1
    assert json.loads((data_dir / "recovery" / f"{SESSION_ID}.json").read_text(encoding="utf-8"))["status"] == "recovered"


def test_recovery_service_keeps_or_abandons_without_deleting_the_temporary_artifact(tmp_path: Path) -> None:
    data_dir = tmp_path / "recording-data"
    temporary_path = create_temporary_session(data_dir)
    service = SessionRecoveryService(data_dir, clock=lambda: RECOVERED_AT)

    kept = service.resolve(SESSION_ID, "keep")
    abandoned = service.resolve(SESSION_ID, "abandon")

    assert kept.recovery_status.status == "pending"
    assert kept.recovery_status.detail == "Kept for manual inspection."
    assert abandoned.recovery_status.status == "discarded"
    assert abandoned.recovery_status.detail == "Explicitly abandoned by user."
    assert temporary_path.exists()


def test_recovery_api_lists_and_resolves_temporary_sessions_explicitly(tmp_path: Path) -> None:
    data_dir = tmp_path / "recording-data"
    temporary_path = create_temporary_session(data_dir)
    client = build_client(data_dir)

    listing = client.get("/api/recovery/sessions")
    invalid = client.post(f"/api/recovery/sessions/{SESSION_ID}", json={"action": "delete"})
    kept = client.post(f"/api/recovery/sessions/{SESSION_ID}", json={"action": "keep"})
    recovered = client.post(f"/api/recovery/sessions/{SESSION_ID}", json={"action": "recover"})
    final_listing = client.get("/api/recovery/sessions")

    assert listing.status_code == 200
    assert listing.json()["sessions"][0]["session_id"] == SESSION_ID
    assert listing.json()["sessions"][0]["recovery_status"] == "pending"
    assert invalid.status_code == 422
    assert kept.status_code == 200
    assert kept.json()["detail"] == "Kept for manual inspection."
    assert recovered.status_code == 200
    assert recovered.json()["recovery_status"] == "recovered"
    assert temporary_path.exists() is False
    assert final_listing.json()["sessions"] == []