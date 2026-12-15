from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.storage.models import SessionMetadata
from app.storage.session_index import SessionIndexService
from app.storage.sessions import TemporarySessionWriter


OLDER_STARTED_AT = datetime(2026, 12, 6, 3, 30, tzinfo=timezone.utc)
NEWER_STARTED_AT = OLDER_STARTED_AT + timedelta(hours=1)
OLDER_SESSION_ID = "7f2a9c2183ce4fa79ebd7dbdc5f8e9a1"
NEWER_SESSION_ID = "d4ea7b4187ed411eacbbf9e72c2a4d51"


def create_finalized_session(data_dir: Path, session_id: str, started_at: datetime, label: str) -> Path:
    writer = TemporarySessionWriter(
        data_dir,
        SessionMetadata(session_id=session_id, label=label, started_at=started_at, status="active"),
    )
    return writer.finalize(started_at + timedelta(minutes=5))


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


def test_session_index_returns_empty_when_the_sessions_directory_is_missing(tmp_path: Path) -> None:
    assert SessionIndexService(tmp_path / "recording-data").inspect().sessions == ()
    assert build_client(tmp_path / "recording-data").get("/api/sessions").json() == {
        "sessions": [],
        "issues": [],
    }


def test_session_index_lists_valid_finalized_and_temporary_sessions_newest_first(tmp_path: Path) -> None:
    data_dir = tmp_path / "recording-data"
    older_path = create_finalized_session(data_dir, OLDER_SESSION_ID, OLDER_STARTED_AT, "Baseline")
    temporary_writer = TemporarySessionWriter(
        data_dir,
        SessionMetadata(
            session_id=NEWER_SESSION_ID,
            label="Unknown",
            started_at=NEWER_STARTED_AT,
            status="active",
        ),
    )

    index = SessionIndexService(data_dir).inspect()
    response = build_client(data_dir).get("/api/sessions")

    assert [session.metadata.session_id for session in index.sessions] == [NEWER_SESSION_ID, OLDER_SESSION_ID]
    assert index.sessions[0].is_temporary is True
    assert index.sessions[1].path == older_path
    assert response.status_code == 200
    assert response.json()["sessions"] == [
        {
            "session_id": NEWER_SESSION_ID,
            "filename": temporary_writer.path.name,
            "label": "Unknown",
            "started_at": "2026-12-06T04:30:00Z",
            "ended_at": None,
            "duration_seconds": None,
            "scan_count": 0,
            "unique_bssid_count": 0,
            "status": "active",
            "is_temporary": True,
        },
        {
            "session_id": OLDER_SESSION_ID,
            "filename": older_path.name,
            "label": "Baseline",
            "started_at": "2026-12-06T03:30:00Z",
            "ended_at": "2026-12-06T03:35:00Z",
            "duration_seconds": 300,
            "scan_count": 0,
            "unique_bssid_count": 0,
            "status": "completed",
            "is_temporary": False,
        },
    ]
    assert response.json()["issues"] == []


def test_session_index_reports_invalid_finalized_and_temporary_artifacts_without_crashing(tmp_path: Path) -> None:
    data_dir = tmp_path / "recording-data"
    sessions_dir = data_dir / "sessions"
    sessions_dir.mkdir(parents=True)
    (sessions_dir / "invalid.json").write_text("{not json", encoding="utf-8")
    (sessions_dir / "invalid.json.tmp").write_text("[]", encoding="utf-8")

    response = build_client(data_dir).get("/api/sessions")

    assert response.status_code == 200
    assert response.json()["sessions"] == []
    assert [issue["filename"] for issue in response.json()["issues"]] == [
        "invalid.json",
        "invalid.json.tmp",
    ]