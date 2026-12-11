"""Repeated-BSSID metrics across explicitly selected validated sessions."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from statistics import fmean

from app.storage.session_loader import LoadedSession


@dataclass(frozen=True)
class BssidSessionFrequency:
    """One selected session's scan-level evidence for a BSSID."""

    session_id: str
    label: str
    scan_count: int
    first_observed_at: datetime
    last_observed_at: datetime


@dataclass(frozen=True)
class BssidMetric:
    """Traceable frequency and signal summary for one repeatedly observed BSSID."""

    bssid: str
    scan_count: int
    session_count: int
    first_observed_at: datetime
    last_observed_at: datetime
    labels: tuple[str, ...]
    channels: tuple[int, ...]
    rssi_min_dbm: int
    rssi_max_dbm: int
    rssi_mean_dbm: float
    session_frequencies: tuple[BssidSessionFrequency, ...]


class RepeatedBssidAnalyzer:
    """Aggregate BSSID evidence without treating repeated network rows as extra scans."""

    def analyze(self, sessions: tuple[LoadedSession, ...]) -> tuple[BssidMetric, ...]:
        """Return deterministic metrics for BSSIDs found in at least two scans."""

        evidence: dict[str, dict[str, object]] = defaultdict(
            lambda: {
                "scan_timestamps": [],
                "session_evidence": defaultdict(lambda: {"timestamps": [], "label": ""}),
                "channels": set(),
                "rssis": [],
            }
        )
        for session in sessions:
            for observation in session.observations:
                networks_by_bssid = {network.bssid: network for network in observation.networks}
                for bssid, network in networks_by_bssid.items():
                    item = evidence[bssid]
                    item["scan_timestamps"].append(observation.recorded_at)  # type: ignore[index]
                    session_item = item["session_evidence"][session.metadata.session_id]  # type: ignore[index]
                    session_item["timestamps"].append(observation.recorded_at)
                    session_item["label"] = session.metadata.label
                    item["channels"].add(network.channel)  # type: ignore[index]
                    item["rssis"].append(network.rssi_dbm)  # type: ignore[index]

        metrics = [self._metric(bssid, item) for bssid, item in evidence.items()]
        repeated = [metric for metric in metrics if metric.scan_count >= 2]
        return tuple(sorted(repeated, key=lambda metric: (-metric.session_count, -metric.scan_count, metric.bssid)))

    @staticmethod
    def _metric(bssid: str, item: dict[str, object]) -> BssidMetric:
        timestamps: list[datetime] = item["scan_timestamps"]  # type: ignore[assignment]
        session_evidence: dict[str, dict[str, object]] = item["session_evidence"]  # type: ignore[assignment]
        channels: set[int] = item["channels"]  # type: ignore[assignment]
        rssis: list[int] = item["rssis"]  # type: ignore[assignment]
        session_frequencies = tuple(
            sorted(
                (
                    BssidSessionFrequency(
                        session_id=session_id,
                        label=session_item["label"],  # type: ignore[arg-type]
                        scan_count=len(session_item["timestamps"]),  # type: ignore[arg-type]
                        first_observed_at=min(session_item["timestamps"]),  # type: ignore[arg-type]
                        last_observed_at=max(session_item["timestamps"]),  # type: ignore[arg-type]
                    )
                    for session_id, session_item in session_evidence.items()
                ),
                key=lambda frequency: frequency.session_id,
            )
        )
        return BssidMetric(
            bssid=bssid,
            scan_count=len(timestamps),
            session_count=len(session_frequencies),
            first_observed_at=min(timestamps),
            last_observed_at=max(timestamps),
            labels=tuple(sorted({frequency.label for frequency in session_frequencies})),
            channels=tuple(sorted(channels)),
            rssi_min_dbm=min(rssis),
            rssi_max_dbm=max(rssis),
            rssi_mean_dbm=fmean(rssis),
            session_frequencies=session_frequencies,
        )