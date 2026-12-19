# PA-05G.3.6 live review

The Owner authorized one sequential three-case run on 2026-12-19. The [one-shot marker](live_started.json) records execution at `564fd590e6a1f57fbeafbd9c58af32da0822b4da` using the [frozen manifest](frozen_manifest.json). No retry or second run was performed.

## Results

| Case | Duration recommendations | Scheduled | Verified route legs | Model calls | Validation |
| --- | --- | --- | --- | --- | --- |
| Chicago | 7 | 7 | 5/5 | 3 | Provisional, unknown hours and constraint review |
| Lisbon | 6 | 4 | 2/2 | 2 | Provisional, unknown hours |
| Paris | 8 | 6 | 4/4 | 2 | Provisional, unknown hours |

All three installed drafts. Chicago preserved both required anchors. No category or trusted duration was used in the final readiness counts. The model provided durations on the first accepted skeleton in each case, so the bounded duration repair path was not exercised live.

All three remain incomplete under independent validation. The [itineraries](itineraries.md) are review-only. Prices and opening hours remain unverified. The Chicago run reached its model-call cap; Lisbon and Paris terminated normally. No false completion is established.

The run recorded 38 HTTP attempts, including 7 model calls, 5 geocoding, 14 places and 12 routing requests. Conservative reported-token model cost was USD 0.0135894 against the USD 0.20 cap. Provider credit charges were not measured. The [summary](summary.json) records zero privacy violations and zero blocked attempts.

## Quality and limits

G.3.4 installed no drafts in its three cases. G.3.6 installed three provisional drafts with 11 verified route legs. The comparison is a single run per version and cannot establish a causal quality improvement.

Lisbon and Paris scheduled fewer activities than the model proposed. Their longest verified walks were 28 and 37 minutes respectively. Chicago retained a required-constraint review finding. Some model purposes make price or proximity claims that the validator does not verify. Review those claims before using the drafts as travel guidance.

The observed start-time patterns and idle gaps remain a separate product-quality question. No scheduling objective was changed. Further live runs require fresh authorization.

The [evidence analysis](evidence_analysis.md) records per-city latency, the Chicago constraint review, unsupported claims and travel-adjusted gap bounds. The [full itineraries](itineraries.md) retain daily activities, durations, incoming walks and unknown facts.
