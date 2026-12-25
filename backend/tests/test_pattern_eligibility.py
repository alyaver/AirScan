from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.analysis.eligibility import HistoricalPatternEligibility, PatternEligibilityRules
from app.storage.models import ScanObservation, SessionMetadata
from app.storage.session_loader import LoadedSession


STARTED_AT = datetime(2026, 12, 20, 12, tzinfo=timezone.utc)
BASELINE_ID = "7f2a9c2183ce4fa79ebd7dbdc5f8e9a1"
POLICE_ID = "d4ea7b4187ed411eacbbf9e72c2a4d51"
INTERRUPTED_ID = "31d2c4b5a6e74890b1c2d3e4f5a6b7c8"
COMMON = "AA:BB:CC:DD:EE:FF"
POLICE_ONLY = "11:22:33:44:55:66"


def loaded(session_id: str, label: str, status: str, bssids: list[str]) -> LoadedSession:
    ended_at = STARTED_AT + timedelta(minutes=1)
    metadata = SessionMetadata(
        session_id=session_id,
        label=label,
        started_at=STARTED_AT,
        ended_at=ended_at,
        duration_seconds=60,
        scan_count=len(bssids),
        unique_bssid_count=len(set(bssids)),
        status=status,
    )
    observations = tuple(
        ScanObservation(
            recorded_at=STARTED_AT + timedelta(seconds=index + 1),
            scan_id=index + 1,
            networks=[{"ssid": "AirScan", "bssid": bssid, "rssi_dbm": -50, "channel": 6, "encryption": "Encrypted"}],
        )
        for index, bssid in enumerate(bssids)
    )
    return LoadedSession(path=Path(f"{session_id}.json"), metadata=metadata, observations=observations)


def test_eligibility_admits_only_patterns_repeated_across_baseline_and_police_observed_sessions() -> None:
    report = HistoricalPatternEligibility().evaluate((
        loaded(BASELINE_ID, "Baseline", "completed", [COMMON, COMMON]),
        loaded(POLICE_ID, "Police Observed", "completed", [COMMON, POLICE_ONLY]),
    ))

    assert [decision.bssid for decision in report.eligible_patterns] == [COMMON]
    decision = report.eligible_patterns[0]
    assert decision.source_session_ids == (BASELINE_ID, POLICE_ID)
    assert decision.presence_rate == 0.75
    assert decision.baseline_comparison_available is True
    police_only = next(item for item in report.excluded_patterns if item.bssid == POLICE_ONLY)
    assert "Observed in fewer than 2 sessions." in police_only.exclusion_reasons
    assert "No Baseline observation is available for comparison." in police_only.exclusion_reasons


def test_eligibility_excludes_interrupted_sources_and_low_evidence_patterns() -> None:
    report = HistoricalPatternEligibility().evaluate((
        loaded(BASELINE_ID, "Baseline", "completed", [COMMON]),
        loaded(INTERRUPTED_ID, "Police Observed", "interrupted", [COMMON, COMMON]),
    ))

    assert report.eligible_patterns == ()
    assert report.excluded_session_reasons == (f"{INTERRUPTED_ID}: status interrupted is not eligible.",)
    assert report.excluded_patterns[0].bssid == COMMON
    assert "Observed in fewer than 2 sessions." in report.excluded_patterns[0].exclusion_reasons


@pytest.mark.parametrize("arguments", [{"minimum_sessions": 1}, {"minimum_scans": 1}, {"minimum_presence_rate": 0}, {"minimum_label_coverage": 0}])
def test_eligibility_rules_reject_weak_or_invalid_thresholds(arguments: dict[str, int]) -> None:
    with pytest.raises(ValueError):
        PatternEligibilityRules(**arguments)