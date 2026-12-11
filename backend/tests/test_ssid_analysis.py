from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from app.analysis.ssids import RepeatedSsidAnalyzer
from app.config import Settings
from app.main import create_app
from app.storage.models import ScanObservation, SessionMetadata
from app.storage.session_loader import SessionLoader
from app.storage.sessions import TemporarySessionWriter


STARTED_AT = datetime(2026, 12, 9, 3, 30, tzinfo=timezone.utc)
FIRST_SESSION_ID = "7f2a9c2183ce4fa79ebd7dbdc5f8e9a1"
SECOND_SESSION_ID = "d4ea7b4187ed411eacbbf9e72c2a4d51"
HOME_BSSID = "AA:BB:CC:DD:EE:FF"
HOME_SECOND_BSSID = "11:22:33:44:55:66"
HIDDEN_BSSID = "22:33:44:55:66:77"
HIDDEN_OTHER_BSSID = "33:44:55:66:77:88"


def network(ssid: str, bssid: str) -> dict[str, object]:
    return {"ssid": ssid, "bssid": bssid, "rssi_dbm": -50, "channel": 6, "encryption": "Encrypted"}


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
            observation(1, 1, [network("Home", HOME_BSSID), network("", HIDDEN_BSSID)]),
            observation(2, 2, [network("Home", HOME_SECOND_BSSID), network("", HIDDEN_BSSID)]),
        ],
    )
    create_session(
        data_dir,
        SECOND_SESSION_ID,
        "Police Observed",
        [
            observation(1, 3, [network("Home", HOME_BSSID), network("", HIDDEN_OTHER_BSSID)]),
            observation(2, 4, []),
        ],
    )


def test_repeated_ssid_analysis_retains_distinct_bssids_and_isolates_hidden_ssids(tmp_path: Path) -> None:
    data_dir = tmp_path / "recording-data"
    populate_sessions(data_dir)
    sessions = (SessionLoader(data_dir).load(FIRST_SESSION_ID), SessionLoader(data_dir).load(SECOND_SESSION_ID))

    metrics = RepeatedSsidAnalyzer().analyze(sessions)

    assert [(metric.ssid, metric.is_hidden, metric.scan_count) for metric in metrics] == [("Home", False, 3), ("", True, 2)]
    home, hidden = metrics
    assert home.distinct_bssid_count == 2
    assert home.bssids == (HOME_SECOND_BSSID, HOME_BSSID)
    assert home.has_multiple_bssids is True
    assert home.session_count == 2
    assert [(item.session_id, item.scan_count) for item in home.session_frequencies] == [(FIRST_SESSION_ID, 2), (SECOND_SESSION_ID, 1)]
    assert hidden.bssids == (HIDDEN_BSSID,)
    assert hidden.distinct_bssid_count == 1
    assert hidden.session_count == 1


def test_repeated_ssid_api_explains_weaker_evidence_and_does_not_merge_hidden_bssids(tmp_path: Path) -> None:
    data_dir = tmp_path / "recording-data"
    populate_sessions(data_dir)

    response = build_client(data_dir).get(
        "/api/analysis/ssids",
        params=[("session_id", FIRST_SESSION_ID), ("session_id", SECOND_SESSION_ID)],
    )

    assert response.status_code == 200
    payload = response.json()
    assert "weaker evidence" in payload["evidence_note"]
    assert [item["ssid"] for item in payload["ssids"]] == ["Home", ""]
    assert payload["ssids"][0]["bssids"] == [HOME_SECOND_BSSID, HOME_BSSID]
    assert payload["ssids"][0]["has_multiple_bssids"] is True
    assert payload["ssids"][1]["is_hidden"] is True
    assert payload["ssids"][1]["bssids"] == [HIDDEN_BSSID]


def test_repeated_ssid_analysis_omits_names_seen_in_only_one_scan(tmp_path: Path) -> None:
    data_dir = tmp_path / "recording-data"
    create_session(data_dir, FIRST_SESSION_ID, "Unknown", [observation(1, 1, [network("One Time", HOME_BSSID)])])

    response = build_client(data_dir).get("/api/analysis/ssids", params={"session_id": FIRST_SESSION_ID})

    assert response.status_code == 200
    assert response.json()["ssids"] == []