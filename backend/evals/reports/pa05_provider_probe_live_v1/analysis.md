# Minimal live provider probe

The Owner confirmed sufficient Geoapify quota and supplied a redacted project screenshot showing 1 credit used and a daily limit of 3,000. The screenshot identifies KEY1 locally. It does not independently establish KEY2's balance.

The probe ran once at code SHA `5825f4aa0759fa88f7a2a29a80bd21ff5352524f`. It made six HTTP requests and no LLM calls. No retries or key rotation occurred.

| Stage | Result | Evidence |
| --- | --- | --- |
| Geocoding | PASS | Two HTTP 200 responses, 801 ms and 1,341 ms |
| Places | FAIL | Both named requests timed out after approximately 12 seconds each |
| Details | NOT_RUN | No verified place ID |
| Routing | BLOCKED | Two verified locations were required. KEY2 routing was not tested |
| Search | PASS | HTTP 200, five results including an official domain, 544 ms |
| Fetch | PASS | HTTP 200, 3,000-character excerpt with visitor information, 11,983 ms |

The Places timeouts do not establish whether the provider had matching records. No category-filter or entity-matching conclusion can be drawn from these timed-out requests. The observed failure layer is the HTTP request path; the cause within the network or provider remains unknown. Search and Fetch success applies to the tested public query and page only.

The earlier [preflight](../pa05_provider_probe_preflight_v1/) recorded a public Chicago Architecture Center fact-query privacy-filter false positive and successful blocking of a synthetic private query. That finding remains open. No runtime changes or complete L01 evaluation were made.

Actual provider billing and post-probe balances are unknown. The [HTTP record](report.json) contains timings and outcomes without request URLs, credentials or response bodies.
