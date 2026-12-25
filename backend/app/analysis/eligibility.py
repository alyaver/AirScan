"""Conservative, deterministic eligibility rules for future live-comparison profiles.

These rules describe observational evidence only. They do not calculate ownership
probabilities, classify live networks, or infer who operates an access point.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.storage.session_loader import LoadedSession


ELIGIBLE_LABELS = ("Baseline", "Police Observed")


@dataclass(frozen=True)
class PatternEligibilityRules:
    """Minimum reproducible evidence required before a BSSID can form a profile."""

    minimum_sessions: int = 2
    minimum_scans: int = 2
    minimum_presence_rate: float = 0.5
    minimum_label_coverage: int = 2
    require_baseline_comparison: bool = True

    def __post_init__(self) -> None:
        if self.minimum_sessions < 2:
            raise ValueError("Minimum sessions must be at least two.")
        if self.minimum_scans < 2:
            raise ValueError("Minimum scans must be at least two.")
        if not 0 < self.minimum_presence_rate <= 1:
            raise ValueError("Minimum presence rate must be greater than zero and at most one.")
        if self.minimum_label_coverage < 1:
            raise ValueError("Minimum label coverage must be positive.")


@dataclass(frozen=True)
class PatternEligibilityDecision:
    """Traceable inclusion or exclusion decision for one BSSID observation pattern."""

    bssid: str
    source_session_ids: tuple[str, ...]
    source_labels: tuple[str, ...]
    contributing_session_count: int
    contributing_scan_count: int
    selected_scan_count: int
    presence_rate: float
    baseline_comparison_available: bool
    exclusion_reasons: tuple[str, ...]

    @property
    def is_eligible(self) -> bool:
        return not self.exclusion_reasons


@dataclass(frozen=True)
class PatternEligibilityReport:
    """Deterministic profile-input decisions plus excluded source-session reasons."""

    rules: PatternEligibilityRules
    eligible_patterns: tuple[PatternEligibilityDecision, ...]
    excluded_patterns: tuple[PatternEligibilityDecision, ...]
    excluded_session_reasons: tuple[str, ...]


class HistoricalPatternEligibility:
    """Evaluate complete historical BSSID observations against explicit thresholds."""

    def __init__(self, rules: PatternEligibilityRules | None = None) -> None:
        self._rules = rules or PatternEligibilityRules()

    def evaluate(self, sessions: tuple[LoadedSession, ...]) -> PatternEligibilityReport:
        """Return reproducible BSSID decisions without scoring probability."""

        usable_sessions: list[LoadedSession] = []
        excluded_session_reasons: list[str] = []
        for session in sessions:
            metadata = session.metadata
            if metadata.status != "completed":
                excluded_session_reasons.append(f"{metadata.session_id}: status {metadata.status} is not eligible.")
            elif metadata.label not in ELIGIBLE_LABELS:
                excluded_session_reasons.append(f"{metadata.session_id}: label {metadata.label} is not eligible.")
            else:
                usable_sessions.append(session)

        selected_scan_count = sum(len(session.observations) for session in usable_sessions)
        evidence: dict[str, dict[str, object]] = {}
        for session in usable_sessions:
            session_bssids = {
                network.bssid
                for observation in session.observations
                for network in observation.networks
            }
            for bssid in session_bssids:
                record = evidence.setdefault(bssid, {"sessions": set(), "labels": set(), "scans": 0, "baseline": False})
                record["sessions"].add(session.metadata.session_id)
                record["labels"].add(session.metadata.label)
                record["baseline"] = record["baseline"] or session.metadata.label == "Baseline"
            for observation in session.observations:
                for bssid in {network.bssid for network in observation.networks}:
                    evidence[bssid]["scans"] += 1

        decisions = tuple(
            self._decision(bssid, record, selected_scan_count)
            for bssid, record in sorted(evidence.items())
        )
        return PatternEligibilityReport(
            rules=self._rules,
            eligible_patterns=tuple(decision for decision in decisions if decision.is_eligible),
            excluded_patterns=tuple(decision for decision in decisions if not decision.is_eligible),
            excluded_session_reasons=tuple(excluded_session_reasons),
        )

    def _decision(self, bssid: str, record: dict[str, object], selected_scan_count: int) -> PatternEligibilityDecision:
        session_ids = tuple(sorted(record["sessions"]))
        labels = tuple(sorted(record["labels"]))
        scan_count = record["scans"]
        baseline_available = bool(record["baseline"])
        presence_rate = scan_count / selected_scan_count if selected_scan_count else 0.0
        reasons: list[str] = []
        if len(session_ids) < self._rules.minimum_sessions:
            reasons.append(f"Observed in fewer than {self._rules.minimum_sessions} sessions.")
        if scan_count < self._rules.minimum_scans:
            reasons.append(f"Observed in fewer than {self._rules.minimum_scans} scans.")
        if presence_rate < self._rules.minimum_presence_rate:
            reasons.append("Presence rate is below the configured minimum.")
        if len(labels) < self._rules.minimum_label_coverage:
            reasons.append(f"Observed across fewer than {self._rules.minimum_label_coverage} eligible labels.")
        if self._rules.require_baseline_comparison and not baseline_available:
            reasons.append("No Baseline observation is available for comparison.")
        return PatternEligibilityDecision(
            bssid=bssid,
            source_session_ids=session_ids,
            source_labels=labels,
            contributing_session_count=len(session_ids),
            contributing_scan_count=scan_count,
            selected_scan_count=selected_scan_count,
            presence_rate=presence_rate,
            baseline_comparison_available=baseline_available,
            exclusion_reasons=tuple(reasons),
        )