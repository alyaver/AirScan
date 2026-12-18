"""Deterministic RSSI summaries and source observations for selected sessions."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from statistics import fmean, median

from app.storage.session_loader import LoadedSession


@dataclass(frozen=True)
class RssiObservationEvidence:
    """One scan-level RSSI reading with enough provenance for inspection."""

    session_id: str
    label: str
    scan_id: int
    recorded_at: datetime
    rssi_dbm: int


@dataclass(frozen=True)
class RssiSessionSummary:
    """RSSI summary for one BSSID inside one selected session."""

    session_id: str
    label: str
    observation_count: int
    rssi_min_dbm: int
    rssi_max_dbm: int
    rssi_mean_dbm: float
    rssi_median_dbm: float
    rssi_spread_dbm: int


@dataclass(frozen=True)
class RssiMetric:
    """Overall and per-session RSSI evidence for one observed BSSID."""

    bssid: str
    observation_count: int
    session_count: int
    rssi_min_dbm: int
    rssi_max_dbm: int
    rssi_mean_dbm: float
    rssi_median_dbm: float
    rssi_spread_dbm: int
    session_summaries: tuple[RssiSessionSummary, ...]
    observations: tuple[RssiObservationEvidence, ...]


class RssiAnalyzer:
    """Summarize validated scan-level RSSI readings without inferring distance."""

    def analyze(self, sessions: tuple[LoadedSession, ...]) -> tuple[RssiMetric, ...]:
        """Return deterministic per-BSSID readings and summaries for selected sessions."""

        evidence: dict[str, list[RssiObservationEvidence]] = defaultdict(list)
        for session in sessions:
            for observation in session.observations:
                networks_by_bssid = {network.bssid: network for network in observation.networks}
                for bssid, network in networks_by_bssid.items():
                    evidence[bssid].append(
                        RssiObservationEvidence(
                            session_id=session.metadata.session_id,
                            label=session.metadata.label,
                            scan_id=observation.scan_id,
                            recorded_at=observation.recorded_at,
                            rssi_dbm=network.rssi_dbm,
                        )
                    )

        metrics = [self._metric(bssid, readings) for bssid, readings in evidence.items()]
        return tuple(sorted(metrics, key=lambda metric: (-metric.session_count, -metric.observation_count, metric.bssid)))

    @staticmethod
    def _metric(bssid: str, readings: list[RssiObservationEvidence]) -> RssiMetric:
        ordered_readings = tuple(sorted(readings, key=lambda item: (item.recorded_at, item.session_id, item.scan_id)))
        session_readings: dict[str, list[RssiObservationEvidence]] = defaultdict(list)
        for reading in ordered_readings:
            session_readings[reading.session_id].append(reading)
        session_summaries = tuple(
            RssiAnalyzer._session_summary(session_id, values)
            for session_id, values in sorted(session_readings.items())
        )
        rssis = [reading.rssi_dbm for reading in ordered_readings]
        return RssiMetric(
            bssid=bssid,
            observation_count=len(ordered_readings),
            session_count=len(session_summaries),
            rssi_min_dbm=min(rssis),
            rssi_max_dbm=max(rssis),
            rssi_mean_dbm=fmean(rssis),
            rssi_median_dbm=median(rssis),
            rssi_spread_dbm=max(rssis) - min(rssis),
            session_summaries=session_summaries,
            observations=ordered_readings,
        )

    @staticmethod
    def _session_summary(session_id: str, readings: list[RssiObservationEvidence]) -> RssiSessionSummary:
        rssis = [reading.rssi_dbm for reading in readings]
        return RssiSessionSummary(
            session_id=session_id,
            label=readings[0].label,
            observation_count=len(readings),
            rssi_min_dbm=min(rssis),
            rssi_max_dbm=max(rssis),
            rssi_mean_dbm=fmean(rssis),
            rssi_median_dbm=median(rssis),
            rssi_spread_dbm=max(rssis) - min(rssis),
        )