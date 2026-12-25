# Historical Pattern Eligibility

AirScan profile eligibility is a conservative precondition for a later live-comparison feature. It is **not** a classification result, ownership determination, probability, or law-enforcement attribution.

## Eligible source recordings

Only fully validated finalized sessions with status `completed` and labels `Baseline` or `Police Observed` may supply profile evidence. `Unknown`, `interrupted`, `recovered`, temporary, invalid, and unreadable artifacts are excluded. The existing session loader already rejects temporary and invalid files before analysis.

## Default evidence thresholds

`PatternEligibilityRules` applies these configurable defaults to each BSSID:

- at least **2 contributing sessions**;
- at least **2 scans containing the BSSID**;
- at least **50% scan presence** across all eligible selected-session scans;
- observations across both eligible labels (`Baseline` and `Police Observed`);
- at least one Baseline observation for the same BSSID.

The service returns an explicit decision for every observed BSSID. Patterns below a threshold are excluded and retain concrete exclusion reasons and source session IDs. Presence rate is reported as an observation rate within the selected recordings only; AirScan does not convert that rate into a factual probability or a claim about a network's owner.

## Reproducibility

Eligibility consumes only validated stored observations. Given identical session artifacts and rule values, it produces the same ordered decisions, source session IDs, counts, rates, and exclusion reasons.