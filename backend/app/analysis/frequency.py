"""Label-aware BSSID presence-rate comparisons for selected finalized sessions."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from app.storage.session_loader import LoadedSession


LOW_SAMPLE_SESSION_COUNT = 2


@dataclass(frozen=True)
class LabelFrequency:
    """One label's selected sample and BSSID presence evidence."""

    label: str
    selected_session_count: int
    selected_scan_count: int
    containing_session_count: int
    containing_session_ids: tuple[str, ...]
    scan_presence_count: int
    scan_presence_rate: float
    session_presence_rate: float
    is_low_sample: bool


@dataclass(frozen=True)
class FrequencyMetric:
    """Presence-rate comparison for a BSSID without an ownership conclusion."""

    bssid: str
    label_frequencies: tuple[LabelFrequency, ...]
    police_observed_minus_baseline_scan_rate: float | None
    police_observed_minus_baseline_session_rate: float | None


class FrequencyAnalyzer:
    """Compare scan and session presence rates across selected recording labels."""

    def analyze(self, sessions: tuple[LoadedSession, ...]) -> tuple[FrequencyMetric, ...]:
        """Return one deterministic metric per BSSID observed in selected sessions."""

        label_samples: dict[str, dict[str, object]] = defaultdict(
            lambda: {"session_ids": [], "scan_count": 0}
        )
        evidence: dict[str, dict[str, dict[str, object]]] = defaultdict(
            lambda: defaultdict(lambda: {"session_ids": set(), "scan_count": 0})
        )

        for session in sessions:
            label_sample = label_samples[session.metadata.label]
            label_sample["session_ids"].append(session.metadata.session_id)  # type: ignore[index]
            label_sample["scan_count"] += len(session.observations)  # type: ignore[operator]
            for observation in session.observations:
                for bssid in {network.bssid for network in observation.networks}:
                    label_evidence = evidence[bssid][session.metadata.label]
                    label_evidence["session_ids"].add(session.metadata.session_id)  # type: ignore[index]
                    label_evidence["scan_count"] += 1  # type: ignore[operator]

        metrics = [self._metric(bssid, label_samples, per_label) for bssid, per_label in evidence.items()]
        return tuple(sorted(metrics, key=lambda metric: metric.bssid))

    @staticmethod
    def _metric(
        bssid: str,
        label_samples: dict[str, dict[str, object]],
        per_label: dict[str, dict[str, object]],
    ) -> FrequencyMetric:
        label_frequencies = tuple(
            FrequencyAnalyzer._label_frequency(label, label_samples[label], per_label.get(label))
            for label in sorted(label_samples)
        )
        frequencies_by_label = {frequency.label: frequency for frequency in label_frequencies}
        baseline = frequencies_by_label.get("Baseline")
        police_observed = frequencies_by_label.get("Police Observed")
        return FrequencyMetric(
            bssid=bssid,
            label_frequencies=label_frequencies,
            police_observed_minus_baseline_scan_rate=(
                police_observed.scan_presence_rate - baseline.scan_presence_rate
                if baseline is not None and police_observed is not None
                else None
            ),
            police_observed_minus_baseline_session_rate=(
                police_observed.session_presence_rate - baseline.session_presence_rate
                if baseline is not None and police_observed is not None
                else None
            ),
        )

    @staticmethod
    def _label_frequency(
        label: str,
        sample: dict[str, object],
        evidence: dict[str, object] | None,
    ) -> LabelFrequency:
        session_ids: list[str] = sample["session_ids"]  # type: ignore[assignment]
        selected_scan_count: int = sample["scan_count"]  # type: ignore[assignment]
        containing_session_ids = tuple(sorted(evidence["session_ids"])) if evidence else ()  # type: ignore[arg-type]
        scan_presence_count = evidence["scan_count"] if evidence else 0  # type: ignore[index]
        return LabelFrequency(
            label=label,
            selected_session_count=len(session_ids),
            selected_scan_count=selected_scan_count,
            containing_session_count=len(containing_session_ids),
            containing_session_ids=containing_session_ids,
            scan_presence_count=scan_presence_count,
            scan_presence_rate=scan_presence_count / selected_scan_count if selected_scan_count else 0.0,
            session_presence_rate=len(containing_session_ids) / len(session_ids) if session_ids else 0.0,
            is_low_sample=len(session_ids) < LOW_SAMPLE_SESSION_COUNT,
        )