"""Repeated-SSID metrics that retain BSSID evidence and isolate hidden networks."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime

from app.storage.session_loader import LoadedSession


@dataclass(frozen=True)
class SsidSessionFrequency:
    """One selected session's scan-level evidence for an SSID grouping."""

    session_id: str
    label: str
    scan_count: int
    first_observed_at: datetime
    last_observed_at: datetime


@dataclass(frozen=True)
class SsidMetric:
    """Traceable repeated SSID evidence that does not claim device identity."""

    ssid: str
    is_hidden: bool
    scan_count: int
    session_count: int
    distinct_bssid_count: int
    bssids: tuple[str, ...]
    has_multiple_bssids: bool
    first_observed_at: datetime
    last_observed_at: datetime
    labels: tuple[str, ...]
    session_frequencies: tuple[SsidSessionFrequency, ...]


class RepeatedSsidAnalyzer:
    """Aggregate SSID recurrence while retaining the BSSID evidence behind a name."""

    def analyze(self, sessions: tuple[LoadedSession, ...]) -> tuple[SsidMetric, ...]:
        """Return deterministic metrics for names found in at least two scans.

        Empty SSIDs are isolated by BSSID rather than merged into one ambiguous
        hidden-network bucket.
        """

        evidence: dict[str, dict[str, object]] = defaultdict(
            lambda: {
                "ssid": "",
                "is_hidden": False,
                "scan_timestamps": [],
                "session_evidence": defaultdict(lambda: {"timestamps": [], "label": ""}),
                "bssids": set(),
            }
        )
        for session in sessions:
            for observation in session.observations:
                grouped_networks: dict[str, list[object]] = defaultdict(list)
                for network in observation.networks:
                    key = network.ssid if network.ssid else f"\0{network.bssid}"
                    grouped_networks[key].append(network)
                for key, networks in grouped_networks.items():
                    item = evidence[key]
                    first_network = networks[0]
                    item["ssid"] = first_network.ssid  # type: ignore[union-attr]
                    item["is_hidden"] = not bool(first_network.ssid)  # type: ignore[union-attr]
                    item["scan_timestamps"].append(observation.recorded_at)  # type: ignore[index]
                    session_item = item["session_evidence"][session.metadata.session_id]  # type: ignore[index]
                    session_item["timestamps"].append(observation.recorded_at)
                    session_item["label"] = session.metadata.label
                    item["bssids"].update(network.bssid for network in networks)  # type: ignore[index]

        metrics = [self._metric(item) for item in evidence.values()]
        repeated = [metric for metric in metrics if metric.scan_count >= 2]
        return tuple(sorted(repeated, key=lambda metric: (-metric.session_count, -metric.scan_count, metric.ssid, metric.bssids)))

    @staticmethod
    def _metric(item: dict[str, object]) -> SsidMetric:
        timestamps: list[datetime] = item["scan_timestamps"]  # type: ignore[assignment]
        session_evidence: dict[str, dict[str, object]] = item["session_evidence"]  # type: ignore[assignment]
        bssids: tuple[str, ...] = tuple(sorted(item["bssids"]))  # type: ignore[arg-type]
        session_frequencies = tuple(
            sorted(
                (
                    SsidSessionFrequency(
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
        return SsidMetric(
            ssid=item["ssid"],  # type: ignore[arg-type]
            is_hidden=item["is_hidden"],  # type: ignore[arg-type]
            scan_count=len(timestamps),
            session_count=len(session_frequencies),
            distinct_bssid_count=len(bssids),
            bssids=bssids,
            has_multiple_bssids=len(bssids) > 1,
            first_observed_at=min(timestamps),
            last_observed_at=max(timestamps),
            labels=tuple(sorted({frequency.label for frequency in session_frequencies})),
            session_frequencies=session_frequencies,
        )