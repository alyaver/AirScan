from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from app.analysis.rssi import RssiAnalyzer
from app.config import Settings
from app.main import create_app
from app.storage.models import ScanObservation, SessionMetadata
from app.storage.session_loader import SessionLoader
from app.storage.sessions import TemporarySessionWriter


STARTED_AT = datetime(2026, 12, 12, 3, 30, tzinfo=timezone.utc)
FIRST_SESSION_ID = "7f2a9c2183ce4fa79ebd7dbdc5f8e9a1"
SECOND_SESSION_ID = "d4ea7b4187ed411eacbbf9e72c2a4d51"
REPEATED_BSSID = "AA:BB:CC:DD:EE:FF"


def network(bssid: str, rssi_dbm: int) -> dict[str, object]:
    return {"ssid": "AirScan", "bssid": bssid, "rssi_dbm": rssi_dbm, "channel": 6, "encryption": "Encrypted"}


def observation(scan_id: int, offset: int, networks: list[dict[str, object]]) -> ScanObservation:
    return ScanObservation(recorded_at=STARTED_AT + timedelta(seconds=offset), scan_id=scan_id, networks=networks)


def create_session(data_dir: Path, session_id: str, label: str, observations: list[ScanObservation]) -> None:
    writer = TemporarySessionWriter(data_dir, SessionMetadata(session_id=session_id, label=label, started_at=STARTED_AT, status="active"))
    for item in observations:
        writer.append(item)
    writer.finalize(STARTED_AT + timedelta(minutes=5))


def build_client(data_dir: Path) -> TestClient:
    return TestClient(create_app(Settings(host="127.0.0.1", port=8000, serial_baud_rate=115200, serial_port=None, data_dir=data_dir)))


def populate_sessions(data_dir: Path) -> None:
    create_session(
        data_dir,
        FIRST_SESSION_ID,
        "Baseline",
        [
            observation(1, 1, [network(REPEATED_BSSID, -70)]),
            observation(2, 2, [network(REPEATED_BSSID, -50), network(REPEATED_BSSID, -50)]),
        ],
    )
    create_session(data_dir, SECOND_SESSION_ID, "Police Observed", [observation(1, 3, [network(REPEATED_BSSID, -40)])])


def test_rssi_analysis_returns_reproducible_global_and_per_session_statistics(tmp_path: Path) -> None:
    data_dir = tmp_path / "recording-data"
    populate_sessions(data_dir)
    sessions = (SessionLoader(data_dir).load(FIRST_SESSION_ID), SessionLoader(data_dir).load(SECOND_SESSION_ID))

    metric = RssiAnalyzer().analyze(sessions)[0]

    assert metric.bssid == REPEATED_BSSID
    assert metric.observation_count == 3
    assert metric.session_count == 2
    assert metric.rssi_min_dbm == -70
    assert metric.rssi_max_dbm == -40
    assert metric.rssi_mean_dbm == -160 / 3
    assert metric.rssi_median_dbm == -50
    assert metric.rssi_spread_dbm == 30
    assert [(summary.session_id, summary.observation_count, summary.rssi_median_dbm) for summary in metric.session_summaries] == [
        (FIRST_SESSION_ID, 2, -60.0),
        (SECOND_SESSION_ID, 1, -40),
    ]
    assert [(item.session_id, item.scan_id, item.rssi_dbm) for item in metric.observations] == [
        (FIRST_SESSION_ID, 1, -70),
        (FIRST_SESSION_ID, 2, -50),
        (SECOND_SESSION_ID, 1, -40),
    ]


def test_rssi_api_returns_environmental_limitations_and_rejects_duplicate_requests(tmp_path: Path) -> None:
    data_dir = tmp_path / "recording-data"
    populate_sessions(data_dir)
    client = build_client(data_dir)

    response = client.get("/api/analysis/rssi", params=[("session_id", FIRST_SESSION_ID), ("session_id", SECOND_SESSION_ID)])
    duplicate = client.get("/api/analysis/rssi", params=[("session_id", FIRST_SESSION_ID), ("session_id", FIRST_SESSION_ID)])

    assert response.status_code == 200
    payload = response.json()
    assert "does not directly establish distance or ownership" in payload["evidence_note"]
    assert payload["bssids"][0]["rssi_median_dbm"] == -50.0
    assert payload["bssids"][0]["rssi_spread_dbm"] == 30
    assert [item["scan_id"] for item in payload["bssids"][0]["observations"]] == [1, 2, 1]
    assert duplicate.status_code == 422