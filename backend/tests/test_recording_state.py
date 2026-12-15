from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.recording.state import (
    InvalidRecordingTransitionError,
    RecordingState,
    RecordingStateMachine,
)


SESSION_ID = "7f2a9c2183ce4fa79ebd7dbdc5f8e9a1"
STARTED_AT = datetime(2026, 11, 28, 18, 30, 5, tzinfo=timezone.utc)


def start_recording(state_machine: RecordingStateMachine) -> None:
    state_machine.begin_start(SESSION_ID, STARTED_AT)
    state_machine.mark_recording()


def test_state_machine_transitions_through_one_completed_recording_lifecycle() -> None:
    state_machine = RecordingStateMachine()

    assert state_machine.details().state is RecordingState.IDLE
    assert state_machine.begin_start(SESSION_ID, STARTED_AT).state is RecordingState.STARTING
    assert state_machine.details().session_id == SESSION_ID
    assert state_machine.details().started_at == STARTED_AT
    assert state_machine.mark_recording().state is RecordingState.RECORDING
    assert state_machine.request_stop().state is RecordingState.STOPPING
    assert state_machine.begin_finalization().state is RecordingState.FINALIZING

    completed = state_machine.complete()

    assert completed.state is RecordingState.IDLE
    assert completed.session_id is None
    assert completed.started_at is None
    assert completed.detail is None


def test_repeated_start_is_rejected_without_replacing_active_session_identity() -> None:
    state_machine = RecordingStateMachine()
    state_machine.begin_start(SESSION_ID, STARTED_AT)

    with pytest.raises(InvalidRecordingTransitionError, match="Cannot start recording"):
        state_machine.begin_start("d4ea7b4187ed411eacbbf9e72c2a4d51", STARTED_AT)

    details = state_machine.details()
    assert details.state is RecordingState.STARTING
    assert details.session_id == SESSION_ID


@pytest.mark.parametrize("operation", ["request_stop", "begin_finalization", "complete"])
def test_idle_rejects_stop_and_finalization_operations(operation: str) -> None:
    state_machine = RecordingStateMachine()

    with pytest.raises(InvalidRecordingTransitionError):
        getattr(state_machine, operation)()

    assert state_machine.details().state is RecordingState.IDLE


def test_stop_during_finalization_is_rejected_and_identity_remains_available() -> None:
    state_machine = RecordingStateMachine()
    start_recording(state_machine)
    state_machine.request_stop()
    state_machine.begin_finalization()

    with pytest.raises(InvalidRecordingTransitionError, match="Cannot stop recording"):
        state_machine.request_stop()

    details = state_machine.details()
    assert details.state is RecordingState.FINALIZING
    assert details.session_id == SESSION_ID


@pytest.mark.parametrize("detail", ["Serial device disconnected.", "Backend shutdown."])
def test_disconnect_or_shutdown_interrupts_recording_without_losing_session_identity(detail: str) -> None:
    state_machine = RecordingStateMachine()
    start_recording(state_machine)

    interrupted = state_machine.interrupt(detail)

    assert interrupted.state is RecordingState.INTERRUPTED
    assert interrupted.session_id == SESSION_ID
    assert interrupted.started_at == STARTED_AT
    assert interrupted.detail == detail
    assert state_machine.request_stop().state is RecordingState.STOPPING
    assert state_machine.begin_finalization().state is RecordingState.FINALIZING
    completed = state_machine.complete()
    assert completed.state is RecordingState.IDLE
    assert completed.session_id is None


def test_start_timestamp_and_terminal_details_must_be_valid() -> None:
    state_machine = RecordingStateMachine()

    with pytest.raises(ValueError, match="UTC"):
        state_machine.begin_start(SESSION_ID, datetime(2026, 11, 28, 18, 30, 5))
    with pytest.raises(ValueError, match="must not be empty"):
        state_machine.begin_start("", STARTED_AT)

    state_machine.begin_start(SESSION_ID, STARTED_AT)
    with pytest.raises(ValueError, match="must not be empty"):
        state_machine.interrupt("")
    with pytest.raises(ValueError, match="must not be empty"):
        state_machine.fail("")


def test_failure_retains_session_identity_until_explicit_reset() -> None:
    state_machine = RecordingStateMachine()
    start_recording(state_machine)

    failed = state_machine.fail("Session writer could not persist an observation.")

    assert failed.state is RecordingState.ERROR
    assert failed.session_id == SESSION_ID
    assert failed.detail == "Session writer could not persist an observation."
    assert state_machine.reset_terminal_state().state is RecordingState.IDLE


def test_new_backend_state_machine_does_not_assume_an_active_session_after_restart() -> None:
    previous_process = RecordingStateMachine()
    start_recording(previous_process)

    restarted_process = RecordingStateMachine()

    assert previous_process.details().state is RecordingState.RECORDING
    assert restarted_process.details().state is RecordingState.IDLE
    assert restarted_process.details().session_id is None