from __future__ import annotations

from pathlib import Path
from time import sleep

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.recording.session import RecordingSessionCoordinator
from app.serial.manager import SerialPortManager
from app.serial.state import ConnectionStateTracker


class FakePort:
    def __init__(self, device: str, description: str, hwid: str) -> None:
        self.device = device
        self.description = description
        self.hwid = hwid
        self.manufacturer = "Espressif"
        self.product = "USB JTAG/serial debug unit"
        self.serial_number = "ABC123"


class FakeConnection:
    def __init__(self) -> None:
        self.is_open = True
        self.close_calls = 0

    def close(self) -> None:
        self.close_calls += 1
        self.is_open = False

    def read_until(self, _: bytes) -> bytes:
        return b""


def build_client(manager: SerialPortManager) -> TestClient:
    app = create_app(
        Settings(
            host="127.0.0.1",
            port=8000,
            serial_baud_rate=115200,
            serial_port=None,
            data_dir=Path("data"),
        ),
        serial_manager=manager,
    )
    return TestClient(app)


def test_serial_ports_endpoint_lists_detected_ports_in_device_order() -> None:
    manager = SerialPortManager(
        baud_rate=115200,
        port_lister=lambda: [
            FakePort("COM7", "Second device", "USB VID:PID=0002"),
            FakePort("COM3", "First device", "USB VID:PID=0001"),
        ],
    )

    response = build_client(manager).get("/api/serial/ports")

    assert response.status_code == 200
    assert response.json() == {
        "ports": [
            {
                "device": "COM3",
                "description": "First device",
                "hardware_id": "USB VID:PID=0001",
                "manufacturer": "Espressif",
                "product": "USB JTAG/serial debug unit",
                "serial_number": "ABC123",
            },
            {
                "device": "COM7",
                "description": "Second device",
                "hardware_id": "USB VID:PID=0002",
                "manufacturer": "Espressif",
                "product": "USB JTAG/serial debug unit",
                "serial_number": "ABC123",
            },
        ]
    }


def test_serial_connection_endpoint_opens_one_selected_port_only_once() -> None:
    connections: list[FakeConnection] = []

    def serial_factory(**_: object) -> FakeConnection:
        connection = FakeConnection()
        connections.append(connection)
        return connection

    manager = SerialPortManager(baud_rate=115200, serial_factory=serial_factory)
    client = build_client(manager)

    first_response = client.put("/api/serial/connection", json={"port": "COM7"})
    second_response = client.put("/api/serial/connection", json={"port": "COM7"})

    assert first_response.status_code == 200
    assert first_response.json() == {
        "selected_port": "COM7",
        "connected": True,
        "baud_rate": 115200,
    }
    assert second_response.status_code == 200
    assert len(connections) == 1


def test_configured_serial_port_connects_on_backend_startup_and_closes_on_shutdown() -> None:
    connection = FakeConnection()
    manager = SerialPortManager(
        baud_rate=115200,
        serial_factory=lambda **_: connection,
    )
    application = create_app(
        Settings(
            host="127.0.0.1",
            port=8000,
            serial_baud_rate=115200,
            serial_port="COM7",
            data_dir=Path("data"),
        ),
        serial_manager=manager,
    )

    with TestClient(application) as client:
        response = client.get("/api/serial/connection")

        assert response.json() == {
            "selected_port": "COM7",
            "connected": True,
            "baud_rate": 115200,
        }

    assert connection.close_calls == 1


def test_serial_reconnect_resumes_the_same_interrupted_recording_session(tmp_path: Path) -> None:
    connections: list[FakeConnection] = []

    def serial_factory(**_: object) -> FakeConnection:
        connection = FakeConnection()
        connections.append(connection)
        return connection

    tracker = ConnectionStateTracker()
    manager = SerialPortManager(baud_rate=115200, serial_factory=serial_factory)
    coordinator = RecordingSessionCoordinator(tmp_path / "recording-data", tracker)
    application = create_app(
        Settings(
            host="127.0.0.1",
            port=8000,
            serial_baud_rate=115200,
            serial_port="COM7",
            data_dir=tmp_path / "recording-data",
        ),
        serial_manager=manager,
        connection_state=tracker,
        recording_coordinator=coordinator,
    )

    with TestClient(application) as client:
        started = client.post("/api/recording/start", json={"label": "Baseline"}).json()
        manager.close()
        interrupted = client.get("/api/recording").json()
        manager.reconnect()
        resumed = client.get("/api/recording").json()

        assert interrupted["state"] == "INTERRUPTED"
        assert interrupted["session_id"] == started["session_id"]
        assert resumed["state"] == "RECORDING"
        assert resumed["session_id"] == started["session_id"]
        assert resumed["metadata"]["interruptions"][0]["detail"] == "Serial device disconnected."

    assert len(connections) == 2


def test_startup_keeps_backend_available_when_configured_serial_port_cannot_open() -> None:
    def serial_factory(**_: object) -> FakeConnection:
        raise OSError("Access is denied.")

    manager = SerialPortManager(baud_rate=115200, serial_factory=serial_factory)
    application = create_app(
        Settings(
            host="127.0.0.1",
            port=8000,
            serial_baud_rate=115200,
            serial_port="COM7",
            data_dir=Path("data"),
        ),
        serial_manager=manager,
    )

    with TestClient(application) as client:
        health_response = client.get("/api/health")
        connection_response = client.get("/api/serial/connection")

    assert health_response.status_code == 200
    assert connection_response.json() == {
        "selected_port": "COM7",
        "connected": False,
        "baud_rate": 115200,
    }


def test_startup_does_not_open_a_port_when_none_is_configured() -> None:
    def serial_factory(**_: object) -> FakeConnection:
        raise AssertionError("Startup must not auto-select a serial port.")

    manager = SerialPortManager(baud_rate=115200, serial_factory=serial_factory)
    application = create_app(
        Settings(
            host="127.0.0.1",
            port=8000,
            serial_baud_rate=115200,
            serial_port=None,
            data_dir=Path("data"),
        ),
        serial_manager=manager,
    )

    with TestClient(application) as client:
        response = client.get("/api/serial/connection")

    assert response.json() == {
        "selected_port": None,
        "connected": False,
        "baud_rate": 115200,
    }


def test_selecting_another_port_closes_the_previous_connection() -> None:
    connections: list[FakeConnection] = []

    def serial_factory(**_: object) -> FakeConnection:
        connection = FakeConnection()
        connections.append(connection)
        return connection

    manager = SerialPortManager(baud_rate=115200, serial_factory=serial_factory)
    client = build_client(manager)

    client.put("/api/serial/connection", json={"port": "COM7"})
    response = client.put("/api/serial/connection", json={"port": "COM8"})

    assert response.status_code == 200
    assert response.json()["selected_port"] == "COM8"
    assert len(connections) == 2
    assert connections[0].close_calls == 1


def test_connection_endpoint_returns_controlled_error_when_port_cannot_open() -> None:
    def serial_factory(**_: object) -> FakeConnection:
        raise OSError("Access is denied.")

    manager = SerialPortManager(baud_rate=115200, serial_factory=serial_factory)

    response = build_client(manager).put(
        "/api/serial/connection",
        json={"port": "COM7"},
    )

    assert response.status_code == 409
    assert response.json() == {
        "detail": "Could not open serial port COM7: Access is denied."
    }


def test_disconnect_closes_the_port_and_keeps_the_selection() -> None:
    connection = FakeConnection()
    manager = SerialPortManager(
        baud_rate=115200,
        serial_factory=lambda **_: connection,
    )
    client = build_client(manager)

    client.put("/api/serial/connection", json={"port": "COM7"})
    disconnect_response = client.delete("/api/serial/connection")
    state_response = client.get("/api/serial/connection")

    assert disconnect_response.status_code == 204
    assert connection.close_calls == 1
    assert state_response.json() == {
        "selected_port": "COM7",
        "connected": False,
        "baud_rate": 115200,
    }


def test_connect_starts_the_reader_and_forwards_complete_lines() -> None:
    class ReadableConnection(FakeConnection):
        def __init__(self) -> None:
            super().__init__()
            self.chunks = [b'{"message_type":"heartbeat"', b'}\n']

        def read_until(self, _: bytes) -> bytes:
            return self.chunks.pop(0) if self.chunks else b""

    lines: list[str] = []
    connection = ReadableConnection()
    manager = SerialPortManager(
        baud_rate=115200,
        serial_factory=lambda **_: connection,
        line_handler=lines.append,
    )

    manager.connect("COM7")
    for _ in range(20):
        if lines:
            break
        sleep(0.01)
    manager.close()

    assert lines == ['{"message_type":"heartbeat"}']


def test_reader_disconnect_marks_the_serial_connection_closed() -> None:
    class DisconnectingConnection(FakeConnection):
        def read_until(self, _: bytes) -> bytes:
            raise OSError("device disconnected")

    connection = DisconnectingConnection()
    manager = SerialPortManager(
        baud_rate=115200,
        serial_factory=lambda **_: connection,
    )

    manager.connect("COM7")
    for _ in range(20):
        if not manager.connection_details().connected:
            break
        sleep(0.01)

    assert manager.connection_details().connected is False
    assert connection.close_calls == 1


def test_reconnect_reopens_the_retained_selected_port() -> None:
    connections: list[FakeConnection] = []

    def serial_factory(**_: object) -> FakeConnection:
        connection = FakeConnection()
        connections.append(connection)
        return connection

    manager = SerialPortManager(baud_rate=115200, serial_factory=serial_factory)
    manager.connect("COM7")
    manager.close()

    details = manager.reconnect()

    assert details.selected_port == "COM7"
    assert details.connected is True
    assert len(connections) == 2