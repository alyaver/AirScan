from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from app.recording.session import RecordingSessionCoordinator, RecordingUnavailableError
from app.recording.state import RecordingState
from app.serial.state import ConnectionStateTracker
from app.serial.protocol import ScanResultMessage
from app.storage.consistency import inspect_storage_consistency
from app.storage.models import ScanObservation


SESSION_ID = "7f2a9c2183ce4fa79ebd7dbdc5f8e9a1"
STARTED_AT = datetime(2026, 11, 29, 18, 30, 5, tzinfo=timezone.utc)


def observation(scan_id: int, recorded_at: datetime) -> ScanObservation:
    return ScanObservation(recorded_at=recorded_at, scan_id=scan_id, networks=[])


def connected_tracker() -> ConnectionStateTracker:
    tracker = ConnectionStateTracker()
    tracker.record_lifecycle("connected", "COM7")
    return tracker


def build_coordinator(tmp_path: Path, tracker: ConnectionStateTracker | None = None) -> RecordingSessionCoordinator:
    return RecordingSessionCoordinator(
        tmp_path / "recording-data",
        tracker or connected_tracker(),
        clock=lambda: STARTED_AT,
        session_id_factory=lambda: SESSION_ID,
    )


def test_start_requires_an_active_scanning_connection(tmp_path: Path) -> None:
    coordinator = build_coordinator(tmp_path, ConnectionStateTracker())

    with pytest.raises(RecordingUnavailableError, match="active scanning device"):
        coordinator.start("Baseline")

    assert coordinator.state_machine.details().state is RecordingState.IDLE
    assert not (tmp_path / "recording-data").exists()


@pytest.mark.parametrize("label", ["Police Observed", "Baseline", "Unknown"])
def test_start_accepts_each_approved_label_and_persists_metadata(label: str, tmp_path: Path) -> None:
    result = build_coordinator(tmp_path).start(label, notes="Test session")

    assert result.metadata.session_id == SESSION_ID
    assert result.metadata.label == label
    assert result.metadata.notes == "Test session"
    assert result.metadata.started_at == STARTED_AT
    assert result.metadata.scan_count == 0
    assert result.metadata.unique_bssid_count == 0
    assert result.metadata.status == "active"
    assert result.temporary_session_path.exists()
    assert result.temporary_session_path.name.endswith(".json.tmp")
    assert not result.master_path.exists()


def test_start_rejects_invalid_label_without_creating_storage(tmp_path: Path) -> None:
    coordinator = build_coordinator(tmp_path)

    with pytest.raises(ValueError, match="Session label"):
        coordinator.start("Invalid")  # type: ignore[arg-type]

    assert coordinator.state_machine.details().state is RecordingState.IDLE
    assert not (tmp_path / "recording-data").exists()


def test_start_twice_does_not_create_a_second_session(tmp_path: Path) -> None:
    coordinator = build_coordinator(tmp_path)
    first = coordinator.start("Baseline")

    with pytest.raises(RuntimeError, match="Cannot start recording"):
        coordinator.start("Unknown")

    assert coordinator.metadata == first.metadata
    assert list((tmp_path / "recording-data" / "sessions").glob("*.json.tmp")) == [
        first.temporary_session_path
    ]


def test_pre_start_and_boundary_scans_are_not_recorded_but_later_scans_reach_both_writers(
    tmp_path: Path,
) -> None:
    coordinator = build_coordinator(tmp_path)
    result = coordinator.start("Baseline")

    assert coordinator.record_scan(observation(1, STARTED_AT)) is False
    assert coordinator.record_scan(
        observation(2, datetime(2026, 11, 29, 18, 30, 6, tzinfo=timezone.utc))
    ) is True

    assert result.temporary_session_path.read_text(encoding="utf-8").count('"scan_id":2') == 1
    assert '"scan_id":1' not in result.temporary_session_path.read_text(encoding="utf-8")
    assert result.master_path.read_text(encoding="utf-8").count('"scan_id":2') == 1
    assert '"scan_id":1' not in result.master_path.read_text(encoding="utf-8")


def test_scans_are_not_recorded_after_state_leaves_recording(tmp_path: Path) -> None:
    coordinator = build_coordinator(tmp_path)
    coordinator.start("Baseline")
    coordinator.state_machine.request_stop()

    assert coordinator.record_scan(
        observation(1, datetime(2026, 11, 29, 18, 30, 6, tzinfo=timezone.utc))
    ) is False


def test_stop_immediately_after_start_finalizes_an_empty_session_and_preserves_live_connection(
    tmp_path: Path,
) -> None:
    tracker = connected_tracker()
    coordinator = build_coordinator(tmp_path, tracker)
    start_result = coordinator.start("Baseline")

    stop_result = coordinator.stop()

    assert stop_result.finalized_session_path.exists()
    assert start_result.temporary_session_path.exists() is False
    assert stop_result.metadata.status == "completed"
    assert stop_result.metadata.scan_count == 0
    assert stop_result.metadata.unique_bssid_count == 0
    assert coordinator.state_machine.details().state is RecordingState.IDLE
    assert coordinator.metadata is None
    assert coordinator.session_writer is None
    assert coordinator.master_writer is None
    assert tracker.details().state.value == "CONNECTED_IDLE"
    tracker.record_message(
        ScanResultMessage(
            protocol_version=1,
            message_type="scan_result",
            device_timestamp_ms=1,
            scan_id=1,
            networks=[],
        )
    )
    assert tracker.live_scan().scan_count == 1


def test_stop_creates_consistent_finalized_master_and_session_records(tmp_path: Path) -> None:
    coordinator = build_coordinator(tmp_path)
    coordinator.start("Police Observed", notes="Observed nearby")
    recorded_at = datetime(2026, 11, 29, 18, 30, 6, tzinfo=timezone.utc)

    assert coordinator.record_scan(observation(1, recorded_at)) is True
    stop_result = coordinator.stop()
    report = inspect_storage_consistency(tmp_path / "recording-data")

    assert stop_result.metadata.label == "Police Observed"
    assert stop_result.metadata.notes == "Observed nearby"
    assert stop_result.metadata.scan_count == 1
    assert report.is_consistent is True
    assert report.sessions[0].session_path == stop_result.finalized_session_path
    assert report.sessions[0].master_record_count == 1
    assert coordinator.record_scan(
        observation(2, datetime(2026, 11, 29, 18, 30, 7, tzinfo=timezone.utc))
    ) is False


def test_repeated_stop_returns_a_controlled_transition_error(tmp_path: Path) -> None:
    coordinator = build_coordinator(tmp_path)
    coordinator.start("Baseline")
    coordinator.stop()

    with pytest.raises(RuntimeError, match="Cannot stop recording"):
        coordinator.stop()


def test_finalization_failure_preserves_recovery_session_and_error_identity(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    coordinator = build_coordinator(tmp_path)
    start_result = coordinator.start("Baseline")
    coordinator.record_scan(observation(1, datetime(2026, 11, 29, 18, 30, 6, tzinfo=timezone.utc)))

    def fail_finalize(_: datetime) -> Path:
        raise OSError("simulated finalization failure")

    assert coordinator.session_writer is not None
    monkeypatch.setattr(coordinator.session_writer, "finalize", fail_finalize)

    with pytest.raises(OSError, match="simulated finalization failure"):
        coordinator.stop()

    details = coordinator.state_machine.details()
    assert details.state is RecordingState.ERROR
    assert details.session_id == SESSION_ID
    assert start_result.temporary_session_path.exists()
    assert coordinator.session_writer is not None
    assert coordinator.master_writer is not None
    assert coordinator.record_scan(
        observation(2, datetime(2026, 11, 29, 18, 30, 7, tzinfo=timezone.utc))
    ) is False


def test_interrupt_preserves_temporary_session_and_resumes_the_same_identity(tmp_path: Path) -> None:
    tracker = connected_tracker()
    coordinator = build_coordinator(tmp_path, tracker)
    start_result = coordinator.start("Baseline")
    first_observation = observation(1, datetime(2026, 11, 29, 18, 30, 6, tzinfo=timezone.utc))

    assert coordinator.record_scan(first_observation) is True
    assert coordinator.interrupt("Serial device disconnected.") is True
    assert coordinator.state_machine.details().state is RecordingState.INTERRUPTED
    assert coordinator.state_machine.details().session_id == SESSION_ID
    assert coordinator.record_scan(
        observation(2, datetime(2026, 11, 29, 18, 30, 7, tzinfo=timezone.utc))
    ) is False
    assert coordinator.metadata is not None
    assert coordinator.metadata.interruptions[0].detail == "Serial device disconnected."
    assert start_result.temporary_session_path.exists()

    tracker.record_lifecycle("connected", "COM7")
    assert coordinator.resume_if_available() is True
    assert coordinator.state_machine.details().state is RecordingState.RECORDING
    assert coordinator.state_machine.details().session_id == SESSION_ID
    assert coordinator.record_scan(
        observation(3, datetime(2026, 11, 29, 18, 30, 8, tzinfo=timezone.utc))
    ) is True
    assert coordinator.metadata is not None
    assert coordinator.metadata.scan_count == 2
    assert len(coordinator.metadata.interruptions) == 1


def test_stop_while_interrupted_finalizes_without_creating_gap_scans(tmp_path: Path) -> None:
    coordinator = build_coordinator(tmp_path)
    start_result = coordinator.start("Unknown")
    coordinator.record_scan(observation(1, datetime(2026, 11, 29, 18, 30, 6, tzinfo=timezone.utc)))

    assert coordinator.interrupt("Backend shutdown.") is True
    stop_result = coordinator.stop()

    assert stop_result.metadata.status == "interrupted"
    assert stop_result.metadata.scan_count == 1
    assert stop_result.metadata.interruptions[0].detail == "Backend shutdown."
    assert start_result.temporary_session_path.exists() is False
    assert stop_result.finalized_session_path.exists()
    assert inspect_storage_consistency(tmp_path / "recording-data").is_consistent is True
