from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.recording.session import RecordingSessionCoordinator
from app.serial.state import ConnectionStateTracker


def build_client(tmp_path: Path, *, connected: bool = True) -> TestClient:
    tracker = ConnectionStateTracker()
    if connected:
        tracker.record_lifecycle("connected", "COM7")
    coordinator = RecordingSessionCoordinator(tmp_path / "recording-data", tracker)
    application = create_app(
        Settings(
            host="127.0.0.1",
            port=8000,
            serial_baud_rate=115200,
            serial_port=None,
            data_dir=tmp_path / "recording-data",
        ),
        connection_state=tracker,
        recording_coordinator=coordinator,
    )
    return TestClient(application)


def test_recording_status_is_idle_before_a_session_starts(tmp_path: Path) -> None:
    response = build_client(tmp_path).get("/api/recording")

    assert response.status_code == 200
    assert response.json() == {
        "state": "IDLE",
        "session_id": None,
        "started_at": None,
        "detail": None,
        "metadata": None,
        "elapsed_seconds": None,
    }


@pytest.mark.parametrize("label", ["Police Observed", "Baseline", "Unknown"])
def test_recording_start_accepts_each_approved_label_and_stores_optional_notes(
    tmp_path: Path,
    label: str,
) -> None:
    client = build_client(tmp_path)

    response = client.post(
        "/api/recording/start",
        json={"label": label, "notes": "Session note"},
    )

    assert response.status_code == 201
    payload = response.json()
    assert payload["state"] == "RECORDING"
    assert payload["metadata"]["label"] == label
    assert payload["metadata"]["notes"] == "Session note"
    assert payload["metadata"]["session_id"] == payload["session_id"]
    assert payload["metadata"]["status"] == "active"
    assert payload["metadata"]["scan_count"] == 0
    assert payload["metadata"]["unique_bssid_count"] == 0
    assert payload["elapsed_seconds"] is not None
    assert client.get("/api/recording").json() == payload


def test_recording_start_allows_empty_notes_and_rejects_missing_or_invalid_labels(tmp_path: Path) -> None:
    client = build_client(tmp_path)

    missing_response = client.post("/api/recording/start", json={"notes": "No label"})
    invalid_response = client.post("/api/recording/start", json={"label": "Other", "notes": ""})
    success_response = client.post("/api/recording/start", json={"label": "Baseline"})

    assert missing_response.status_code == 422
    assert invalid_response.status_code == 422
    assert success_response.status_code == 201
    assert success_response.json()["metadata"]["notes"] == ""


def test_recording_start_returns_controlled_errors_for_unavailable_or_duplicate_sessions(
    tmp_path: Path,
) -> None:
    unavailable_response = build_client(tmp_path, connected=False).post(
        "/api/recording/start",
        json={"label": "Baseline"},
    )
    client = build_client(tmp_path / "duplicate")
    first_response = client.post("/api/recording/start", json={"label": "Baseline"})
    duplicate_response = client.post("/api/recording/start", json={"label": "Unknown"})

    assert unavailable_response.status_code == 409
    assert unavailable_response.json()["detail"] == "Recording requires an active scanning device connection."
    assert first_response.status_code == 201
    assert duplicate_response.status_code == 409
    assert duplicate_response.json()["detail"] == "Cannot start recording while recording state is RECORDING."


def test_recording_stop_finalizes_an_active_session_without_changing_connection_state(tmp_path: Path) -> None:
    client = build_client(tmp_path)
    start_response = client.post("/api/recording/start", json={"label": "Police Observed"})

    stop_response = client.post("/api/recording/stop")

    assert start_response.status_code == 201
    assert stop_response.status_code == 200
    assert stop_response.json() == {
        "state": "IDLE",
        "session_id": None,
        "started_at": None,
        "detail": None,
        "metadata": None,
        "elapsed_seconds": None,
    }
    assert client.get("/api/serial/state").json()["state"] == "CONNECTED_IDLE"
    assert client.get("/api/recording").json() == stop_response.json()


def test_recording_stop_rejects_idle_and_duplicate_requests(tmp_path: Path) -> None:
    client = build_client(tmp_path)

    idle_response = client.post("/api/recording/stop")
    client.post("/api/recording/start", json={"label": "Baseline"})
    first_stop_response = client.post("/api/recording/stop")
    duplicate_response = client.post("/api/recording/stop")

    assert idle_response.status_code == 409
    assert idle_response.json()["detail"] == "Cannot stop recording while recording state is IDLE."
    assert first_stop_response.status_code == 200
    assert duplicate_response.status_code == 409
    assert duplicate_response.json()["detail"] == "Cannot stop recording while recording state is IDLE."


def test_recording_status_reports_counters_for_accepted_serial_scan_results(tmp_path: Path) -> None:
    client = build_client(tmp_path)
    client.post("/api/recording/start", json={"label": "Baseline"})
    parser = client.app.state.protocol_parser

    parser.parse_line(
        '{"protocol_version":1,"message_type":"scan_result","scan_id":1,'
        '"device_timestamp_ms":1,"networks":[{"ssid":"AirScan",'
        '"bssid":"aa:bb:cc:dd:ee:ff","rssi_dbm":-50,"channel":6,'
        '"encryption":"Encrypted"}]}'
    )
    parser.parse_line(
        '{"protocol_version":1,"message_type":"scan_result","scan_id":2,'
        '"device_timestamp_ms":2,"networks":[{"ssid":"AirScan",'
        '"bssid":"aa:bb:cc:dd:ee:ff","rssi_dbm":-48,"channel":6,'
        '"encryption":"Encrypted"},{"ssid":"Guest",'
        '"bssid":"11:22:33:44:55:66","rssi_dbm":-70,"channel":11,'
        '"encryption":"Open"}]}'
    )

    payload = client.get("/api/recording").json()

    assert payload["state"] == "RECORDING"
    assert payload["metadata"]["scan_count"] == 2
    assert payload["metadata"]["unique_bssid_count"] == 2
    assert payload["elapsed_seconds"] is not None

    assert client.post("/api/recording/stop").status_code == 200
    next_session = client.post("/api/recording/start", json={"label": "Unknown"})

    assert next_session.status_code == 201
    assert next_session.json()["metadata"]["scan_count"] == 0
    assert next_session.json()["metadata"]["unique_bssid_count"] == 0


def test_serial_disconnect_interrupts_active_recording_without_creating_another_session(tmp_path: Path) -> None:
    client = build_client(tmp_path)
    started = client.post("/api/recording/start", json={"label": "Baseline"}).json()

    client.app.state.serial_manager.close()
    interrupted = client.get("/api/recording").json()

    assert interrupted["state"] == "INTERRUPTED"
    assert interrupted["session_id"] == started["session_id"]
    assert interrupted["metadata"]["interruptions"] == [
        {
            "occurred_at": interrupted["metadata"]["interruptions"][0]["occurred_at"],
            "detail": "Serial device disconnected.",
        }
    ]
    assert client.post("/api/recording/start", json={"label": "Unknown"}).status_code == 409