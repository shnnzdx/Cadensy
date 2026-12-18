# PA-05 provider review · 2026-12-17

**Decision: keep Draft #139 open.** Reviewed head [166ef323](https://github.com/shnnzdx/Cadensy/commit/166ef323a9953ddae00c1d164e809986e23ff6d8), with main observed at 86f971e8. This review covers the provider boundary and selected runner guards. It grants no execution approval.

## Evidence and limits

| Path | Request | Result |
| --- | --- | --- |
| [V1](../../../backend/evals/reports/pa05_provider_probe_live_v1/analysis.md) | KEY1 city geocode, then name, 14 categories, city boundary and limit 10 | Both Places calls timed out near 12 s. Timeout subtype unknown. |
| [V2](../../../backend/evals/reports/pa05_provider_probe_v2/analysis.md) | KEY1 free text with destination, limit 5, no type restriction. Separate single-category 500 m discovery. KEY2 walks between verified targets. | Four HTTP 200 responses. Two matching amenities, five discovery features and one positive route reported. |

The original cause remains open. Geometry, category breadth and name filtering changed together. The earlier records lack raw discovery features and provider IDs, so the stricter checks below cannot be certified retrospectively. Keep those records intact.

## Offline changes

- Keep conflicting coordinates or addresses ambiguous even for repeated provider IDs. Block routing across a shared ID. Keep raw IDs out of the location report.
- Distinguish HTTP success from discovery evidence. Require at least one returned place identifier. This does not establish navigability or category relevance.
- Check V1/V2 request shapes and scoped credentials with synthetic transports. Exercise authorized facts, suffix rejection and URL guards through both router paths. The isolated live runner has a separate backup-key policy and date guard. Review them afresh before any future live authorization.

Local subset on a reconstructed checkout, using available dependencies, 51 passed and 2 deselected. No paid calls. The real-runtime wrapper and holdout dry run were excluded.

```bash
cd backend
python -m pytest -q tests/test_pa05_provider_probe.py tests/test_pa05_provider_probe_v2.py tests/test_pa05_research_pipeline.py tests/test_pa05_holdout_live.py -k 'not real_runtime and not holdout_dry_run' --disable-warnings
```

## Next decision

Prototype [Forward Geocoding](https://apidocs.geoapify.com/docs/geocoding/forward-geocoding/) for exact identity behind an offline adapter test. Keep [Places](https://apidocs.geoapify.com/docs/places/) for scoped discovery. No default switch. Share matching logic across sync and async. Preserve evidence source, retrieval time and provider namespace. Require compatible name, destination, address and coordinates. Treat confidence as supporting evidence. A city centroid, competing branches or inconsistent IDs must not authorize routing.

Compare both paths on synthetic destinations, aliases, missing address, unrelated cached places, conflicting branches, empty data, 429, cancellation and timeout. Reuse only verified target-specific cache hits. Stop on ambiguity, avoid automatic fallback and require one bounded request per uncached identity. Reject any increase in false matches or loss of privacy protections. Review date-specific facts independently before considering a separately authorized L01. No changes to production routing, budgets, deadlines or providers.
