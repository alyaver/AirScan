from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from app.analysis.frequency import FrequencyAnalyzer
from app.config import Settings
from app.main import create_app
from app.storage.models import ScanObservation, SessionMetadata
from app.storage.session_loader import SessionLoader
from app.storage.sessions import TemporarySessionWriter


STARTED_AT = datetime(2026, 12, 13, 3, 30, tzinfo=timezone.utc)
BASELINE_FIRST_ID = "7f2a9c2183ce4fa79ebd7dbdc5f8e9a1"
BASELINE_SECOND_ID = "d4ea7b4187ed411eacbbf9e72c2a4d51"
POLICE_FIRST_ID = "31d2c4b5a6e74890b1c2d3e4f5a6b7c8"
POLICE_SECOND_ID = "41e2c4b5a6e74890b1c2d3e4f5a6b7c8"
COMMON_BSSID = "AA:BB:CC:DD:EE:FF"
POLICE_ONLY_BSSID = "11:22:33:44:55:66"


def network(bssid: str) -> dict[str, object]:
    return {"ssid": "AirScan", "bssid": bssid, "rssi_dbm": -50, "channel": 6, "encryption": "Encrypted"}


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
    create_session(data_dir, BASELINE_FIRST_ID, "Baseline", [observation(1, 1, [network(COMMON_BSSID)]), observation(2, 2, [])])
    create_session(data_dir, BASELINE_SECOND_ID, "Baseline", [observation(1, 3, [network(COMMON_BSSID)]), observation(2, 4, [])])
    create_session(data_dir, POLICE_FIRST_ID, "Police Observed", [observation(1, 5, [network(COMMON_BSSID), network(POLICE_ONLY_BSSID)]), observation(2, 6, [network(POLICE_ONLY_BSSID)])])
    create_session(data_dir, POLICE_SECOND_ID, "Police Observed", [observation(1, 7, [network(COMMON_BSSID)]), observation(2, 8, [])])


def test_frequency_analysis_compares_balanced_label_rates_and_retains_source_sessions(tmp_path: Path) -> None:
    data_dir = tmp_path / "recording-data"
    populate_sessions(data_dir)
    sessions = tuple(SessionLoader(data_dir).load(session_id) for session_id in [BASELINE_FIRST_ID, BASELINE_SECOND_ID, POLICE_FIRST_ID, POLICE_SECOND_ID])

    metrics = {metric.bssid: metric for metric in FrequencyAnalyzer().analyze(sessions)}
    common = metrics[COMMON_BSSID]
    police_only = metrics[POLICE_ONLY_BSSID]
    baseline, police = common.label_frequencies

    assert common.bssid == COMMON_BSSID
    assert baseline.label == "Baseline"
    assert baseline.selected_session_count == 2
    assert baseline.selected_scan_count == 4
    assert baseline.scan_presence_count == 2
    assert baseline.scan_presence_rate == 0.5
    assert baseline.session_presence_rate == 1.0
    assert police.scan_presence_rate == 0.5
    assert common.police_observed_minus_baseline_scan_rate == 0.0
    assert common.police_observed_minus_baseline_session_rate == 0.0
    assert police_only.bssid == POLICE_ONLY_BSSID
    assert police_only.label_frequencies[0].scan_presence_count == 0
    assert police_only.label_frequencies[1].containing_session_ids == (POLICE_FIRST_ID,)


def test_frequency_api_flags_low_samples_and_rejects_duplicate_requests(tmp_path: Path) -> None:
    data_dir = tmp_path / "recording-data"
    populate_sessions(data_dir)
    client = build_client(data_dir)

    response = client.get("/api/analysis/frequency", params=[("session_id", BASELINE_FIRST_ID), ("session_id", POLICE_FIRST_ID)])
    duplicate = client.get("/api/analysis/frequency", params=[("session_id", BASELINE_FIRST_ID), ("session_id", BASELINE_FIRST_ID)])

    assert response.status_code == 200
    payload = response.json()
    assert payload["low_sample_session_count"] == 2
    assert "not evidence that a network is owned" in payload["evidence_note"]
    assert all(item["is_low_sample"] is True for item in payload["bssids"][0]["label_frequencies"])
    police_only = next(item for item in payload["bssids"] if item["bssid"] == POLICE_ONLY_BSSID)
    assert police_only["label_frequencies"][1]["containing_session_ids"] == [POLICE_FIRST_ID]
    assert duplicate.status_code == 422