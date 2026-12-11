from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from app.analysis.bssids import RepeatedBssidAnalyzer
from app.config import Settings
from app.main import create_app
from app.storage.models import ScanObservation, SessionMetadata
from app.storage.session_loader import SessionLoader
from app.storage.sessions import TemporarySessionWriter


STARTED_AT = datetime(2026, 12, 8, 3, 30, tzinfo=timezone.utc)
FIRST_SESSION_ID = "7f2a9c2183ce4fa79ebd7dbdc5f8e9a1"
SECOND_SESSION_ID = "d4ea7b4187ed411eacbbf9e72c2a4d51"
REPEATED_BSSID = "AA:BB:CC:DD:EE:FF"
UNIQUE_BSSID = "11:22:33:44:55:66"


def observation(scan_id: int, offset: int, networks: list[dict[str, object]]) -> ScanObservation:
    return ScanObservation(recorded_at=STARTED_AT + timedelta(seconds=offset), scan_id=scan_id, networks=networks)


def network(bssid: str, rssi_dbm: int, channel: int) -> dict[str, object]:
    return {
        "ssid": "AirScan",
        "bssid": bssid,
        "rssi_dbm": rssi_dbm,
        "channel": channel,
        "encryption": "Encrypted",
    }


def create_session(
    data_dir: Path,
    session_id: str,
    label: str,
    observations: list[ScanObservation],
) -> None:
    writer = TemporarySessionWriter(
        data_dir,
        SessionMetadata(session_id=session_id, label=label, started_at=STARTED_AT, status="active"),
    )
    for item in observations:
        writer.append(item)
    writer.finalize(STARTED_AT + timedelta(minutes=5))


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


def populate_sessions(data_dir: Path) -> None:
    create_session(
        data_dir,
        FIRST_SESSION_ID,
        "Baseline",
        [
            observation(1, 1, [network(REPEATED_BSSID, -60, 1), network(UNIQUE_BSSID, -80, 11)]),
            observation(2, 2, [network(REPEATED_BSSID, -50, 6), network(REPEATED_BSSID, -50, 6)]),
        ],
    )
    create_session(
        data_dir,
        SECOND_SESSION_ID,
        "Police Observed",
        [
            observation(1, 3, [network(REPEATED_BSSID, -40, 6)]),
            observation(2, 4, []),
        ],
    )


def test_repeated_bssid_analysis_distinguishes_scans_sessions_and_traceable_evidence(tmp_path: Path) -> None:
    data_dir = tmp_path / "recording-data"
    populate_sessions(data_dir)
    sessions = (
        SessionLoader(data_dir).load(FIRST_SESSION_ID),
        SessionLoader(data_dir).load(SECOND_SESSION_ID),
    )

    metrics = RepeatedBssidAnalyzer().analyze(sessions)

    assert len(metrics) == 1
    metric = metrics[0]
    assert metric.bssid == REPEATED_BSSID
    assert metric.scan_count == 3
    assert metric.session_count == 2
    assert metric.labels == ("Baseline", "Police Observed")
    assert metric.channels == (1, 6)
    assert metric.rssi_min_dbm == -60
    assert metric.rssi_max_dbm == -40
    assert metric.rssi_mean_dbm == -50
    assert metric.first_observed_at == STARTED_AT + timedelta(seconds=1)
    assert metric.last_observed_at == STARTED_AT + timedelta(seconds=3)
    assert [(item.session_id, item.scan_count) for item in metric.session_frequencies] == [
        (FIRST_SESSION_ID, 2),
        (SECOND_SESSION_ID, 1),
    ]


def test_repeated_bssid_api_is_deterministic_and_does_not_count_missing_or_duplicate_network_rows(tmp_path: Path) -> None:
    data_dir = tmp_path / "recording-data"
    populate_sessions(data_dir)
    client = build_client(data_dir)

    response = client.get(
        "/api/analysis/bssids",
        params=[("session_id", FIRST_SESSION_ID), ("session_id", SECOND_SESSION_ID)],
    )
    duplicate_request = client.get(
        "/api/analysis/bssids",
        params=[("session_id", FIRST_SESSION_ID), ("session_id", FIRST_SESSION_ID)],
    )

    assert response.status_code == 200
    assert response.json()["session_ids"] == [FIRST_SESSION_ID, SECOND_SESSION_ID]
    assert response.json()["bssids"] == [
        {
            "bssid": REPEATED_BSSID,
            "scan_count": 3,
            "session_count": 2,
            "first_observed_at": "2026-12-08T03:30:01Z",
            "last_observed_at": "2026-12-08T03:30:03Z",
            "labels": ["Baseline", "Police Observed"],
            "channels": [1, 6],
            "rssi_min_dbm": -60,
            "rssi_max_dbm": -40,
            "rssi_mean_dbm": -50.0,
            "session_frequencies": [
                {
                    "session_id": FIRST_SESSION_ID,
                    "label": "Baseline",
                    "scan_count": 2,
                    "first_observed_at": "2026-12-08T03:30:01Z",
                    "last_observed_at": "2026-12-08T03:30:02Z",
                },
                {
                    "session_id": SECOND_SESSION_ID,
                    "label": "Police Observed",
                    "scan_count": 1,
                    "first_observed_at": "2026-12-08T03:30:03Z",
                    "last_observed_at": "2026-12-08T03:30:03Z",
                },
            ],
        }
    ]
    assert duplicate_request.status_code == 422


def test_repeated_bssid_api_returns_empty_for_selected_sessions_without_repeated_bssids(tmp_path: Path) -> None:
    data_dir = tmp_path / "recording-data"
    create_session(data_dir, FIRST_SESSION_ID, "Unknown", [observation(1, 1, [network(UNIQUE_BSSID, -70, 11)])])

    response = build_client(data_dir).get("/api/analysis/bssids", params={"session_id": FIRST_SESSION_ID})

    assert response.status_code == 200
    assert response.json()["bssids"] == []