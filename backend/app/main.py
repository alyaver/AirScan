"""FastAPI entry point for the local AirScan backend."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from queue import Empty
from typing import Any, AsyncIterator

from fastapi import FastAPI, HTTPException, Query, Response, WebSocket, WebSocketDisconnect, status
from pydantic import BaseModel, Field

from app.config import Settings, get_settings
from app.analysis.bssids import BssidMetric, BssidSessionFrequency, RepeatedBssidAnalyzer
from app.analysis.frequency import FrequencyAnalyzer, FrequencyMetric, LabelFrequency
from app.analysis.rssi import RssiAnalyzer, RssiMetric, RssiObservationEvidence, RssiSessionSummary
from app.analysis.ssids import RepeatedSsidAnalyzer, SsidMetric, SsidSessionFrequency
from app.live.events import LiveEventBroker
from app.recording.session import RecordingSessionCoordinator, RecordingUnavailableError
from app.recording.state import InvalidRecordingTransitionError, RecordingState
from app.serial.manager import (
    SerialConnectionDetails,
    SerialConnectionError,
    SerialPortDetails,
    SerialPortManager,
)
from app.serial.protocol import NetworkObservation, ProtocolMessage, ProtocolParser, ScanResultMessage
from app.serial.state import ConnectionState, ConnectionStateTracker
from app.storage.models import ScanObservation, SessionId, SessionLabel, SessionMetadata
from app.storage.recovery import (
    RecoveryConflictError,
    RecoveryNotFoundError,
    RecoveryReport,
    SessionRecoveryService,
)
from app.storage.session_index import SessionIndex, SessionIndexService
from app.storage.session_loader import (
    LoadedSession,
    SessionLoadAmbiguityError,
    SessionLoader,
    SessionLoadNotFoundError,
    SessionLoadTemporaryError,
    SessionLoadTooLargeError,
    SessionLoadValidationError,
)


class HealthResponse(BaseModel):
    """Minimal response used to verify that the backend is available."""

    status: str
    service: str
    host: str
    port: int


class SerialPortResponse(BaseModel):
    """A serial port detected on the local computer."""

    device: str
    description: str
    hardware_id: str
    manufacturer: str | None
    product: str | None
    serial_number: str | None


class SerialPortsResponse(BaseModel):
    """The currently detected serial ports."""

    ports: list[SerialPortResponse]


class SerialConnectionResponse(BaseModel):
    """The local serial-port selection and connection state."""

    selected_port: str | None
    connected: bool
    baud_rate: int


class SerialConnectionRequest(BaseModel):
    """A port chosen by the local user."""

    port: str = Field(min_length=1, max_length=256)


class SerialDeviceStateResponse(BaseModel):
    """Current ESP32 USB serial/device state, never Wi-Fi association state."""

    state: ConnectionState
    selected_port: str | None
    device_id: str | None
    firmware_version: str | None
    last_message_at: datetime | None
    last_scan_at: datetime | None
    last_error: str | None


class ProtocolDiagnosticsResponse(BaseModel):
    """Counts of accepted and rejected serial protocol lines."""

    accepted_messages: int
    malformed_json: int
    invalid_messages: int
    unsupported_versions: int
    unknown_message_types: int
    duplicate_scan_ids: int


class ReaderDiagnosticsResponse(BaseModel):
    """Health counters for the active or most recently stopped serial reader."""

    running: bool
    received_lines: int
    decode_errors: int
    handler_errors: int
    read_errors: int


class DeviceStatusResponse(SerialDeviceStateResponse):
    """Device/transport state plus parser and serial-reader diagnostics."""

    parser: ProtocolDiagnosticsResponse
    reader: ReaderDiagnosticsResponse | None


class LatestScanResponse(BaseModel):
    """Most recent successful scan or terminal scan error in memory."""

    scan_id: int | None
    completed_at: datetime | None
    networks: list[NetworkObservation]
    error_code: str | None
    error_message: str | None


class LiveScanResponse(BaseModel):
    """Immediate frontend snapshot of current connection and scan observations."""

    connection_state: ConnectionState
    last_scan_at: datetime | None
    networks: list[NetworkObservation]
    scan_count: int
    error: str | None


class RecordingStartRequest(BaseModel):
    """User-selected metadata for one explicitly started recording session."""

    label: SessionLabel
    notes: str = ""


class RecordingStatusResponse(BaseModel):
    """Current recording lifecycle and active metadata, independent of live scans."""

    state: RecordingState
    session_id: str | None
    started_at: datetime | None
    detail: str | None
    metadata: SessionMetadata | None
    elapsed_seconds: int | None


class RecoverySessionResponse(BaseModel):
    """One user-visible temporary session that requires an explicit recovery decision."""

    session_id: str
    label: SessionLabel
    started_at: datetime
    scan_count: int
    unique_bssid_count: int
    interruption_count: int
    recovery_status: str
    detail: str | None


class RecoveryIssueResponse(BaseModel):
    """A retained temporary artifact that cannot currently be validated."""

    filename: str
    detail: str


class RecoveryReportResponse(BaseModel):
    """All recoverable crash artifacts and non-destructive validation issues."""

    sessions: list[RecoverySessionResponse]
    issues: list[RecoveryIssueResponse]


class RecoveryActionRequest(BaseModel):
    """An explicit action for one discovered recovery artifact."""

    action: str


class SessionSummaryResponse(BaseModel):
    """Compact metadata for one previously recorded session artifact."""

    session_id: str
    filename: str
    label: SessionLabel
    started_at: datetime
    ended_at: datetime | None
    duration_seconds: int | None
    scan_count: int
    unique_bssid_count: int
    status: str
    is_temporary: bool


class SessionIndexIssueResponse(BaseModel):
    """A retained session artifact that could not be validated for listing."""

    filename: str
    detail: str


class SessionIndexResponse(BaseModel):
    """All discoverable session summaries and non-fatal invalid-artifact issues."""

    sessions: list[SessionSummaryResponse]
    issues: list[SessionIndexIssueResponse]


class SessionLoadResponse(BaseModel):
    """One validated finalized session and all of its observations for analysis."""

    metadata: SessionMetadata
    observations: list[ScanObservation]


class BssidSessionFrequencyResponse(BaseModel):
    """One selected session's scan evidence for an analyzed BSSID."""

    session_id: str
    label: SessionLabel
    scan_count: int
    first_observed_at: datetime
    last_observed_at: datetime


class BssidMetricResponse(BaseModel):
    """Frequency, provenance, channel, and signal summary for a repeated BSSID."""

    bssid: str
    scan_count: int
    session_count: int
    first_observed_at: datetime
    last_observed_at: datetime
    labels: list[SessionLabel]
    channels: list[int]
    rssi_min_dbm: int
    rssi_max_dbm: int
    rssi_mean_dbm: float
    session_frequencies: list[BssidSessionFrequencyResponse]


class RepeatedBssidAnalysisResponse(BaseModel):
    """Repeated BSSID evidence across the explicitly requested session artifacts."""

    session_ids: list[str]
    bssids: list[BssidMetricResponse]


class SsidSessionFrequencyResponse(BaseModel):
    """One selected session's scan evidence for an analyzed SSID grouping."""

    session_id: str
    label: SessionLabel
    scan_count: int
    first_observed_at: datetime
    last_observed_at: datetime


class SsidMetricResponse(BaseModel):
    """SSID recurrence evidence, explicitly weaker than a BSSID device match."""

    ssid: str
    is_hidden: bool
    scan_count: int
    session_count: int
    distinct_bssid_count: int
    bssids: list[str]
    has_multiple_bssids: bool
    first_observed_at: datetime
    last_observed_at: datetime
    labels: list[SessionLabel]
    session_frequencies: list[SsidSessionFrequencyResponse]


class RepeatedSsidAnalysisResponse(BaseModel):
    """Repeated SSID evidence across selected finalized sessions, not device identity."""

    session_ids: list[str]
    ssids: list[SsidMetricResponse]
    evidence_note: str


class RssiObservationEvidenceResponse(BaseModel):
    """One validated scan-level signal reading supporting an RSSI metric."""

    session_id: str
    label: SessionLabel
    scan_id: int
    recorded_at: datetime
    rssi_dbm: int


class RssiSessionSummaryResponse(BaseModel):
    """One source session's reproducible RSSI summary for a BSSID."""

    session_id: str
    label: SessionLabel
    observation_count: int
    rssi_min_dbm: int
    rssi_max_dbm: int
    rssi_mean_dbm: float
    rssi_median_dbm: float
    rssi_spread_dbm: int


class RssiMetricResponse(BaseModel):
    """RSSI distribution and scan-level evidence for one BSSID."""

    bssid: str
    observation_count: int
    session_count: int
    rssi_min_dbm: int
    rssi_max_dbm: int
    rssi_mean_dbm: float
    rssi_median_dbm: float
    rssi_spread_dbm: int
    session_summaries: list[RssiSessionSummaryResponse]
    observations: list[RssiObservationEvidenceResponse]


class RssiAnalysisResponse(BaseModel):
    """Selected-session RSSI metrics with explicit environmental limitations."""

    session_ids: list[str]
    bssids: list[RssiMetricResponse]
    evidence_note: str


class LabelFrequencyResponse(BaseModel):
    """Selected-label sample size and BSSID presence rate evidence."""

    label: SessionLabel
    selected_session_count: int
    selected_scan_count: int
    containing_session_count: int
    containing_session_ids: list[str]
    scan_presence_count: int
    scan_presence_rate: float
    session_presence_rate: float
    is_low_sample: bool


class FrequencyMetricResponse(BaseModel):
    """One BSSID's label-specific scan/session presence-rate comparison."""

    bssid: str
    label_frequencies: list[LabelFrequencyResponse]
    police_observed_minus_baseline_scan_rate: float | None
    police_observed_minus_baseline_session_rate: float | None


class FrequencyAnalysisResponse(BaseModel):
    """BSSID presence-rate comparisons with samples and ownership limitations."""

    session_ids: list[str]
    bssids: list[FrequencyMetricResponse]
    low_sample_session_count: int
    evidence_note: str


def _live_event_payload(
    event_type: str,
    connection_state: ConnectionStateTracker,
) -> dict[str, Any]:
    """Create one JSON-ready event from an atomic tracker snapshot."""

    details = connection_state.details()
    live = connection_state.live_scan()
    latest_scan = connection_state.latest_scan()
    return {
        "event_type": event_type,
        "connection": SerialDeviceStateResponse(**details.__dict__).model_dump(mode="json"),
        "live": LiveScanResponse(**live.__dict__).model_dump(mode="json"),
        "latest_scan": LatestScanResponse(**latest_scan.__dict__).model_dump(mode="json"),
    }


def create_app(
    settings: Settings | None = None,
    serial_manager: SerialPortManager | None = None,
    protocol_parser: ProtocolParser | None = None,
    connection_state: ConnectionStateTracker | None = None,
    live_event_broker: LiveEventBroker | None = None,
    recording_coordinator: RecordingSessionCoordinator | None = None,
) -> FastAPI:
    """Create the local AirScan API application."""

    resolved_settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        """Open only an explicitly configured port and always release it on exit."""

        manager: SerialPortManager = application.state.serial_manager
        application.state.recovery_report = application.state.recovery_service.inspect()
        if resolved_settings.serial_port:
            try:
                manager.connect(resolved_settings.serial_port)
            except SerialConnectionError:
                # The lifecycle tracker exposes the failure while the local API
                # remains available for inspection or a later reconnect request.
                pass

        try:
            yield
        finally:
            application.state.recording_coordinator.interrupt("Backend shutdown.")
            manager.close()

    application = FastAPI(
        title="AirScan Local Backend",
        version="0.1.0",
        docs_url="/docs",
        redoc_url=None,
        lifespan=lifespan,
    )
    application.state.settings = resolved_settings
    application.state.connection_state = connection_state or ConnectionStateTracker()
    application.state.live_event_broker = live_event_broker or LiveEventBroker()
    application.state.recording_coordinator = recording_coordinator or RecordingSessionCoordinator(
        resolved_settings.data_dir,
        application.state.connection_state,
    )
    application.state.recovery_service = SessionRecoveryService(resolved_settings.data_dir)
    application.state.session_index_service = SessionIndexService(resolved_settings.data_dir)
    application.state.session_loader = SessionLoader(resolved_settings.data_dir)
    application.state.repeated_bssid_analyzer = RepeatedBssidAnalyzer()
    application.state.repeated_ssid_analyzer = RepeatedSsidAnalyzer()
    application.state.rssi_analyzer = RssiAnalyzer()
    application.state.frequency_analyzer = FrequencyAnalyzer()

    def publish_live_event(
        event_type: str,
        _details: object,
        _live: object,
        _latest_scan: object,
    ) -> None:
        application.state.live_event_broker.publish(
            _live_event_payload(event_type, application.state.connection_state)
        )

    def recording_status_response() -> RecordingStatusResponse:
        """Create the current typed recording lifecycle snapshot."""

        coordinator: RecordingSessionCoordinator = application.state.recording_coordinator
        details = coordinator.state_machine.details()
        return RecordingStatusResponse(
            **details.__dict__,
            metadata=coordinator.metadata,
            elapsed_seconds=coordinator.elapsed_seconds,
        )

    def publish_recording_status() -> None:
        """Publish a bounded recording update without coupling it to serial ingestion."""

        application.state.live_event_broker.publish(
            {
                "event_type": "recording_status",
                "recording": recording_status_response().model_dump(mode="json"),
            }
        )

    application.state.connection_state.set_event_handler(publish_live_event)

    def handle_serial_lifecycle(
        event: str,
        selected_port: str | None,
        error: Exception | None,
    ) -> None:
        """Keep serial and recording lifecycles coordinated without fabricating scans."""

        application.state.connection_state.record_lifecycle(event, selected_port, error)
        coordinator: RecordingSessionCoordinator = application.state.recording_coordinator
        if event == "connected":
            coordinator.resume_if_available()
        elif event == "disconnected":
            coordinator.interrupt("Serial device disconnected.")
        elif event == "error":
            detail = str(error) if error is not None else "Serial connection failed."
            coordinator.interrupt(f"Serial connection error: {detail}")
        publish_recording_status()

    def handle_protocol_message(message: ProtocolMessage) -> None:
        """Update live state, then persist accepted successful scans when recording is active."""

        application.state.connection_state.record_message(message)
        if isinstance(message, ScanResultMessage):
            accepted = application.state.recording_coordinator.record_scan(
                ScanObservation(
                    recorded_at=datetime.now(timezone.utc),
                    scan_id=message.scan_id,
                    networks=message.networks,
                )
            )
            if accepted:
                publish_recording_status()

    application.state.protocol_parser = protocol_parser or ProtocolParser(
        message_handler=handle_protocol_message
    )
    application.state.serial_manager = serial_manager or SerialPortManager(
        baud_rate=resolved_settings.serial_baud_rate,
        selected_port=resolved_settings.serial_port,
        line_handler=application.state.protocol_parser.parse_line,
        lifecycle_handler=handle_serial_lifecycle,
    )
    application.state.serial_manager.set_lifecycle_handler(handle_serial_lifecycle)

    @application.get("/api/health", response_model=HealthResponse, tags=["system"])
    def health() -> HealthResponse:
        """Return backend availability and non-sensitive local configuration."""

        return HealthResponse(
            status="ok",
            service="airscan-backend",
            host=resolved_settings.host,
            port=resolved_settings.port,
        )

    @application.get(
        "/api/recording",
        response_model=RecordingStatusResponse,
        tags=["recording"],
    )
    def recording_status() -> RecordingStatusResponse:
        """Return recording state and active metadata without changing recording."""

        coordinator: RecordingSessionCoordinator = application.state.recording_coordinator
        return recording_status_response()

    @application.get(
        "/api/sessions",
        response_model=SessionIndexResponse,
        tags=["sessions"],
    )
    def sessions() -> SessionIndexResponse:
        """List finalized and recoverable session metadata without loading observations."""

        service: SessionIndexService = application.state.session_index_service
        return _session_index_response(service.inspect())

    @application.get(
        "/api/sessions/{session_id}",
        response_model=SessionLoadResponse,
        tags=["sessions"],
    )
    def session(session_id: SessionId) -> SessionLoadResponse:
        """Load one finalized session's validated observations for later analysis."""

        loader: SessionLoader = application.state.session_loader
        try:
            return _session_load_response(loader.load(session_id))
        except SessionLoadNotFoundError as error:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
        except SessionLoadTemporaryError as error:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
        except SessionLoadAmbiguityError as error:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
        except SessionLoadTooLargeError as error:
            raise HTTPException(status_code=status.HTTP_413_CONTENT_TOO_LARGE, detail=str(error)) from error
        except SessionLoadValidationError as error:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)) from error

    @application.get(
        "/api/analysis/bssids",
        response_model=RepeatedBssidAnalysisResponse,
        tags=["analysis"],
    )
    def repeated_bssids(
        session_id: list[SessionId] = Query(min_length=1),
    ) -> RepeatedBssidAnalysisResponse:
        """Analyze repeated BSSIDs across the selected finalized session artifacts."""

        if len(set(session_id)) != len(session_id):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Each analysis session ID must be requested at most once.",
            )
        loader: SessionLoader = application.state.session_loader
        try:
            loaded_sessions = tuple(loader.load(identifier) for identifier in session_id)
        except SessionLoadNotFoundError as error:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
        except (SessionLoadTemporaryError, SessionLoadAmbiguityError) as error:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
        except SessionLoadTooLargeError as error:
            raise HTTPException(status_code=status.HTTP_413_CONTENT_TOO_LARGE, detail=str(error)) from error
        except SessionLoadValidationError as error:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)) from error

        analyzer: RepeatedBssidAnalyzer = application.state.repeated_bssid_analyzer
        return RepeatedBssidAnalysisResponse(
            session_ids=session_id,
            bssids=[_bssid_metric_response(metric) for metric in analyzer.analyze(loaded_sessions)],
        )

    @application.get(
        "/api/analysis/ssids",
        response_model=RepeatedSsidAnalysisResponse,
        tags=["analysis"],
    )
    def repeated_ssids(
        session_id: list[SessionId] = Query(min_length=1),
    ) -> RepeatedSsidAnalysisResponse:
        """Analyze repeated SSIDs while preserving distinct BSSID evidence."""

        if len(set(session_id)) != len(session_id):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Each analysis session ID must be requested at most once.",
            )
        loader: SessionLoader = application.state.session_loader
        try:
            loaded_sessions = tuple(loader.load(identifier) for identifier in session_id)
        except SessionLoadNotFoundError as error:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
        except (SessionLoadTemporaryError, SessionLoadAmbiguityError) as error:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
        except SessionLoadTooLargeError as error:
            raise HTTPException(status_code=status.HTTP_413_CONTENT_TOO_LARGE, detail=str(error)) from error
        except SessionLoadValidationError as error:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)) from error

        analyzer: RepeatedSsidAnalyzer = application.state.repeated_ssid_analyzer
        return RepeatedSsidAnalysisResponse(
            session_ids=session_id,
            ssids=[_ssid_metric_response(metric) for metric in analyzer.analyze(loaded_sessions)],
            evidence_note="SSID matches are weaker evidence than BSSID matches and do not identify a unique device.",
        )

    @application.get(
        "/api/analysis/rssi",
        response_model=RssiAnalysisResponse,
        tags=["analysis"],
    )
    def rssi_analysis(
        session_id: list[SessionId] = Query(min_length=1),
    ) -> RssiAnalysisResponse:
        """Summarize validated RSSI evidence without inferring distance or ownership."""

        if len(set(session_id)) != len(session_id):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Each analysis session ID must be requested at most once.",
            )
        loader: SessionLoader = application.state.session_loader
        try:
            loaded_sessions = tuple(loader.load(identifier) for identifier in session_id)
        except SessionLoadNotFoundError as error:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
        except (SessionLoadTemporaryError, SessionLoadAmbiguityError) as error:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
        except SessionLoadTooLargeError as error:
            raise HTTPException(status_code=status.HTTP_413_CONTENT_TOO_LARGE, detail=str(error)) from error
        except SessionLoadValidationError as error:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)) from error

        analyzer: RssiAnalyzer = application.state.rssi_analyzer
        return RssiAnalysisResponse(
            session_ids=session_id,
            bssids=[_rssi_metric_response(metric) for metric in analyzer.analyze(loaded_sessions)],
            evidence_note=(
                "RSSI is affected by the environment, antenna orientation, obstruction, and multipath; "
                "it does not directly establish distance or ownership."
            ),
        )

    @application.get(
        "/api/analysis/frequency",
        response_model=FrequencyAnalysisResponse,
        tags=["analysis"],
    )
    def frequency_analysis(
        session_id: list[SessionId] = Query(min_length=1),
    ) -> FrequencyAnalysisResponse:
        """Compare BSSID observation frequency by selected session label, not ownership."""

        if len(set(session_id)) != len(session_id):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Each analysis session ID must be requested at most once.",
            )
        loader: SessionLoader = application.state.session_loader
        try:
            loaded_sessions = tuple(loader.load(identifier) for identifier in session_id)
        except SessionLoadNotFoundError as error:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
        except (SessionLoadTemporaryError, SessionLoadAmbiguityError) as error:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
        except SessionLoadTooLargeError as error:
            raise HTTPException(status_code=status.HTTP_413_CONTENT_TOO_LARGE, detail=str(error)) from error
        except SessionLoadValidationError as error:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)) from error

        analyzer: FrequencyAnalyzer = application.state.frequency_analyzer
        return FrequencyAnalysisResponse(
            session_ids=session_id,
            bssids=[_frequency_metric_response(metric) for metric in analyzer.analyze(loaded_sessions)],
            low_sample_session_count=2,
            evidence_note=(
                "These are observation frequencies within the selected recordings, not evidence that a network is owned "
                "by any group. Label samples with fewer than two sessions are flagged as low sample."
            ),
        )

    @application.post(
        "/api/recording/start",
        response_model=RecordingStatusResponse,
        status_code=status.HTTP_201_CREATED,
        tags=["recording"],
    )
    def start_recording(request: RecordingStartRequest) -> RecordingStatusResponse:
        """Persist approved label and optional notes when a recording session starts."""

        coordinator: RecordingSessionCoordinator = application.state.recording_coordinator
        try:
            coordinator.start(request.label, request.notes)
        except (RecordingUnavailableError, InvalidRecordingTransitionError) as error:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error

        response = recording_status_response()
        publish_recording_status()
        return response

    @application.get(
        "/api/recovery/sessions",
        response_model=RecoveryReportResponse,
        tags=["recovery"],
    )
    def recoverable_sessions() -> RecoveryReportResponse:
        """List preserved crash-left temporary sessions without changing any artifact."""

        service: SessionRecoveryService = application.state.recovery_service
        application.state.recovery_report = service.inspect()
        return _recovery_report_response(application.state.recovery_report)

    @application.post(
        "/api/recovery/sessions/{session_id}",
        response_model=RecoverySessionResponse,
        tags=["recovery"],
    )
    def resolve_recoverable_session(
        session_id: str,
        request: RecoveryActionRequest,
    ) -> RecoverySessionResponse:
        """Explicitly recover, keep, or abandon one temporary session artifact."""

        if request.action not in {"recover", "keep", "abandon"}:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Recovery action must be recover, keep, or abandon.",
            )
        service: SessionRecoveryService = application.state.recovery_service
        try:
            recovered = service.resolve(session_id, request.action)
        except RecoveryNotFoundError as error:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
        except RecoveryConflictError as error:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
        application.state.recovery_report = service.inspect()
        return _recovery_session_response(recovered)

    @application.post(
        "/api/recording/stop",
        response_model=RecordingStatusResponse,
        tags=["recording"],
    )
    def stop_recording() -> RecordingStatusResponse:
        """Finalize the active recording session without stopping live monitoring."""

        coordinator: RecordingSessionCoordinator = application.state.recording_coordinator
        try:
            coordinator.stop()
        except InvalidRecordingTransitionError as error:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error

        response = recording_status_response()
        publish_recording_status()
        return response

    @application.get(
        "/api/serial/ports",
        response_model=SerialPortsResponse,
        tags=["serial"],
    )
    def serial_ports() -> SerialPortsResponse:
        """List serial ports without opening or claiming a device."""

        manager: SerialPortManager = application.state.serial_manager
        return SerialPortsResponse(
            ports=[SerialPortResponse(**port.__dict__) for port in manager.list_ports()]
        )

    @application.get(
        "/api/serial/connection",
        response_model=SerialConnectionResponse,
        tags=["serial"],
    )
    def serial_connection() -> SerialConnectionResponse:
        """Return the selected serial port and current local connection state."""

        manager: SerialPortManager = application.state.serial_manager
        return SerialConnectionResponse(**manager.connection_details().__dict__)

    @application.get(
        "/api/serial/state",
        response_model=SerialDeviceStateResponse,
        tags=["serial"],
    )
    def serial_state() -> SerialDeviceStateResponse:
        """Return USB serial/device activity; this does not describe Wi-Fi association."""

        tracker: ConnectionStateTracker = application.state.connection_state
        return SerialDeviceStateResponse(**tracker.details().__dict__)

    @application.get(
        "/api/device/status",
        response_model=DeviceStatusResponse,
        tags=["device"],
    )
    def device_status() -> DeviceStatusResponse:
        """Return device activity and non-fatal serial parser/reader diagnostics."""

        tracker: ConnectionStateTracker = application.state.connection_state
        parser: ProtocolParser = application.state.protocol_parser
        manager: SerialPortManager = application.state.serial_manager
        reader_statistics = manager.reader_statistics()
        return DeviceStatusResponse(
            **tracker.details().__dict__,
            parser=ProtocolDiagnosticsResponse(**parser.statistics().__dict__),
            reader=(
                ReaderDiagnosticsResponse(**reader_statistics.__dict__)
                if reader_statistics is not None
                else None
            ),
        )

    @application.get(
        "/api/scans/latest",
        response_model=LatestScanResponse,
        tags=["scans"],
    )
    def latest_scan() -> LatestScanResponse:
        """Return the most recent accepted terminal scan, without persistent history."""

        tracker: ConnectionStateTracker = application.state.connection_state
        return LatestScanResponse(**tracker.latest_scan().__dict__)

    @application.get(
        "/api/live",
        response_model=LiveScanResponse,
        tags=["live"],
    )
    def live_scan() -> LiveScanResponse:
        """Return the current snapshot immediately; never wait for another scan."""

        tracker: ConnectionStateTracker = application.state.connection_state
        return LiveScanResponse(**tracker.live_scan().__dict__)

    @application.websocket("/api/live")
    async def live_scan_events(websocket: WebSocket) -> None:
        """Push current and subsequent live snapshots without blocking serial ingestion."""

        await websocket.accept()
        broker: LiveEventBroker = application.state.live_event_broker
        subscription = broker.subscribe()
        try:
            await websocket.send_json(
                _live_event_payload("snapshot", application.state.connection_state)
            )
            while True:
                try:
                    event = await asyncio.to_thread(subscription.get, True, 0.1)
                except Empty:
                    # Yield periodically so a disconnected client can cancel this task.
                    continue
                await websocket.send_json(event)
        except WebSocketDisconnect:
            pass
        finally:
            broker.unsubscribe(subscription)

    @application.put(
        "/api/serial/connection",
        response_model=SerialConnectionResponse,
        tags=["serial"],
    )
    def connect_serial_port(request: SerialConnectionRequest) -> SerialConnectionResponse:
        """Select, open, and begin reading one serial port."""

        manager: SerialPortManager = application.state.serial_manager
        try:
            connection = manager.connect(request.port)
        except SerialConnectionError as error:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=str(error),
            ) from error

        return SerialConnectionResponse(**connection.__dict__)

    @application.post(
        "/api/serial/reconnect",
        response_model=SerialConnectionResponse,
        tags=["serial"],
    )
    def reconnect_serial_port() -> SerialConnectionResponse:
        """Explicitly retry the retained selected port after a disconnect or error."""

        manager: SerialPortManager = application.state.serial_manager
        try:
            connection = manager.reconnect()
        except SerialConnectionError as error:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=str(error),
            ) from error

        return SerialConnectionResponse(**connection.__dict__)

    @application.delete(
        "/api/serial/connection",
        status_code=status.HTTP_204_NO_CONTENT,
        tags=["serial"],
    )
    def disconnect_serial_port() -> Response:
        """Close the selected serial port without changing the selection."""

        manager: SerialPortManager = application.state.serial_manager
        manager.close()
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    return application


def _recovery_session_response(session: Any) -> RecoverySessionResponse:
    """Convert a validated storage recovery candidate into its public API shape."""

    return RecoverySessionResponse(
        session_id=session.metadata.session_id,
        label=session.metadata.label,
        started_at=session.metadata.started_at,
        scan_count=session.metadata.scan_count,
        unique_bssid_count=session.metadata.unique_bssid_count,
        interruption_count=len(session.metadata.interruptions),
        recovery_status=session.recovery_status.status,
        detail=session.recovery_status.detail,
    )


def _session_index_response(index: SessionIndex) -> SessionIndexResponse:
    """Convert storage session discovery without exposing local filesystem paths."""

    return SessionIndexResponse(
        sessions=[
            SessionSummaryResponse(
                session_id=session.metadata.session_id,
                filename=session.path.name,
                label=session.metadata.label,
                started_at=session.metadata.started_at,
                ended_at=session.metadata.ended_at,
                duration_seconds=session.metadata.duration_seconds,
                scan_count=session.metadata.scan_count,
                unique_bssid_count=session.metadata.unique_bssid_count,
                status=session.metadata.status,
                is_temporary=session.is_temporary,
            )
            for session in index.sessions
        ],
        issues=[
            SessionIndexIssueResponse(filename=issue.path.name, detail=issue.detail)
            for issue in index.issues
        ],
    )


def _session_load_response(session: LoadedSession) -> SessionLoadResponse:
    """Convert a validated storage session without exposing its local path."""

    return SessionLoadResponse(metadata=session.metadata, observations=list(session.observations))


def _bssid_metric_response(metric: BssidMetric) -> BssidMetricResponse:
    """Convert deterministic analysis evidence into the public API shape."""

    return BssidMetricResponse(
        bssid=metric.bssid,
        scan_count=metric.scan_count,
        session_count=metric.session_count,
        first_observed_at=metric.first_observed_at,
        last_observed_at=metric.last_observed_at,
        labels=list(metric.labels),
        channels=list(metric.channels),
        rssi_min_dbm=metric.rssi_min_dbm,
        rssi_max_dbm=metric.rssi_max_dbm,
        rssi_mean_dbm=metric.rssi_mean_dbm,
        session_frequencies=[
            BssidSessionFrequencyResponse(
                session_id=frequency.session_id,
                label=frequency.label,
                scan_count=frequency.scan_count,
                first_observed_at=frequency.first_observed_at,
                last_observed_at=frequency.last_observed_at,
            )
            for frequency in metric.session_frequencies
        ],
    )


def _ssid_metric_response(metric: SsidMetric) -> SsidMetricResponse:
    """Convert SSID recurrence evidence without implying a device identity."""

    return SsidMetricResponse(
        ssid=metric.ssid,
        is_hidden=metric.is_hidden,
        scan_count=metric.scan_count,
        session_count=metric.session_count,
        distinct_bssid_count=metric.distinct_bssid_count,
        bssids=list(metric.bssids),
        has_multiple_bssids=metric.has_multiple_bssids,
        first_observed_at=metric.first_observed_at,
        last_observed_at=metric.last_observed_at,
        labels=list(metric.labels),
        session_frequencies=[
            SsidSessionFrequencyResponse(
                session_id=frequency.session_id,
                label=frequency.label,
                scan_count=frequency.scan_count,
                first_observed_at=frequency.first_observed_at,
                last_observed_at=frequency.last_observed_at,
            )
            for frequency in metric.session_frequencies
        ],
    )


def _rssi_metric_response(metric: RssiMetric) -> RssiMetricResponse:
    """Convert deterministic RSSI evidence into the public API shape."""

    return RssiMetricResponse(
        bssid=metric.bssid,
        observation_count=metric.observation_count,
        session_count=metric.session_count,
        rssi_min_dbm=metric.rssi_min_dbm,
        rssi_max_dbm=metric.rssi_max_dbm,
        rssi_mean_dbm=metric.rssi_mean_dbm,
        rssi_median_dbm=metric.rssi_median_dbm,
        rssi_spread_dbm=metric.rssi_spread_dbm,
        session_summaries=[_rssi_session_summary_response(summary) for summary in metric.session_summaries],
        observations=[_rssi_observation_evidence_response(observation) for observation in metric.observations],
    )


def _rssi_session_summary_response(summary: RssiSessionSummary) -> RssiSessionSummaryResponse:
    """Convert one per-session RSSI distribution without exposing storage paths."""

    return RssiSessionSummaryResponse(**summary.__dict__)


def _rssi_observation_evidence_response(observation: RssiObservationEvidence) -> RssiObservationEvidenceResponse:
    """Convert one scan-level RSSI reading for traceable frontend inspection."""

    return RssiObservationEvidenceResponse(**observation.__dict__)


def _frequency_metric_response(metric: FrequencyMetric) -> FrequencyMetricResponse:
    """Convert label-aware BSSID rates and source-session evidence for the API."""

    return FrequencyMetricResponse(
        bssid=metric.bssid,
        label_frequencies=[_label_frequency_response(frequency) for frequency in metric.label_frequencies],
        police_observed_minus_baseline_scan_rate=metric.police_observed_minus_baseline_scan_rate,
        police_observed_minus_baseline_session_rate=metric.police_observed_minus_baseline_session_rate,
    )


def _label_frequency_response(frequency: LabelFrequency) -> LabelFrequencyResponse:
    """Convert one selected-label presence-rate sample without exposing file paths."""

    payload = dict(frequency.__dict__)
    payload["containing_session_ids"] = list(frequency.containing_session_ids)
    return LabelFrequencyResponse(**payload)


def _recovery_report_response(report: RecoveryReport) -> RecoveryReportResponse:
    """Convert recovery discovery details without exposing local filesystem paths."""

    return RecoveryReportResponse(
        sessions=[_recovery_session_response(session) for session in report.sessions],
        issues=[RecoveryIssueResponse(filename=issue.path.name, detail=issue.detail) for issue in report.issues],
    )


app = create_app()