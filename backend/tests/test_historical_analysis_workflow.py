from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.storage.models import ScanObservation, SessionMetadata
from app.storage.sessions import TemporarySessionWriter


STARTED_AT = datetime(2026, 12, 21, 12, tzinfo=timezone.utc)
BASELINE_ID = "7f2a9c2183ce4fa79ebd7dbdc5f8e9a1"
POLICE_ID = "d4ea7b4187ed411eacbbf9e72c2a4d51"
COMMON_BSSID = "AA:BB:CC:DD:EE:FF"


def _write_session(data_dir: Path, session_id: str, label: str, rssi_values: list[int]) -> None:
    writer = TemporarySessionWriter(data_dir, SessionMetadata(session_id=session_id, label=label, started_at=STARTED_AT, status="active"))
    for scan_id, rssi_dbm in enumerate(rssi_values, start=1):
        writer.append(ScanObservation(
            recorded_at=STARTED_AT + timedelta(seconds=scan_id),
            scan_id=scan_id,
            networks=[{"ssid": "Shared network", "bssid": COMMON_BSSID, "rssi_dbm": rssi_dbm, "channel": 6, "encryption": "Encrypted"}],
        ))
    writer.finalize(STARTED_AT + timedelta(minutes=1))


def test_historical_analysis_workflow_returns_traceable_observational_evidence(tmp_path: Path) -> None:
    data_dir = tmp_path / "recording-data"
    _write_session(data_dir, BASELINE_ID, "Baseline", [-60, -55])
    _write_session(data_dir, POLICE_ID, "Police Observed", [-50, -45])
    client = TestClient(create_app(Settings(host="127.0.0.1", port=8000, serial_baud_rate=115200, serial_port=None, data_dir=data_dir)))
    parameters = [("session_id", BASELINE_ID), ("session_id", POLICE_ID)]

    index = client.get("/api/sessions").json()
    bssids = client.get("/api/analysis/bssids", params=parameters).json()
    ssids = client.get("/api/analysis/ssids", params=parameters).json()
    rssi = client.get("/api/analysis/rssi", params=parameters).json()
    frequency = client.get("/api/analysis/frequency", params=parameters).json()

    assert {item["session_id"] for item in index["sessions"]} == {BASELINE_ID, POLICE_ID}
    assert bssids["bssids"][0]["session_frequencies"][0]["session_id"] == BASELINE_ID
    assert ssids["ssids"][0]["bssids"] == [COMMON_BSSID]
    assert "do not identify a unique device" in ssids["evidence_note"]
    assert rssi["bssids"][0]["session_summaries"][1]["session_id"] == POLICE_ID
    assert "does not directly establish distance or ownership" in rssi["evidence_note"]
    assert frequency["bssids"][0]["label_frequencies"][0]["containing_session_ids"] == [BASELINE_ID]
    assert "not evidence that a network is owned" in frequency["evidence_note"]