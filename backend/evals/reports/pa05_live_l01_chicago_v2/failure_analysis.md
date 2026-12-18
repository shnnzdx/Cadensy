# L01 Chicago live retest

The Owner authorized one L01 retest with a USD 0.50 budget. It ran once at clean code SHA `7852ca60a089da4ec82ba2bb930699c9de6c3b81`. The original v1 report remains unchanged. No L02 or L03 run occurred.

| Measure | Retest |
| --- | --- |
| Runtime result | Incomplete, no draft, MISSING_DRAFT |
| Independent factual accuracy | Unknown, no proposed itinerary to verify |
| USD 180 budget compliance | Unknown |
| Two-day itinerary and travel value | No usable itinerary |
| Runtime elapsed | 79.403 seconds |
| Main and summary attempts | 12 and 0 |
| Places, routes, search and fetch | 6, 0, 1 and 1 logical requests |
| Reported input and output | 106,343 and 755 tokens |
| Cache-hit and cache-miss input | 72,192 and 34,151 tokens |
| Estimated model cost | USD 0.005792–0.011584 |
| Provider billing | Unknown |

The isolated evaluation assigns KEY1 to Places, Details and Geocoding, KEY2 to Routing, and KEY0 to one fallback after an authentication or rate-limit error. No fallback was recorded. No route was requested, so this run did not verify KEY2 or routing availability. The account's remaining credits were not independently verified. Search and Fetch can each cost USD 0.00075 per successful standalone request at [published rates](https://api-docs.deepseek.com/quick_start/pricing/). Actual billing is unknown.

The trace records two nonempty place searches, three empty searches, and one place-budget rejection. Web search returned results, page extraction was unavailable, and the place details result was web-only and unlocated. The model reached its 12-attempt limit without creating a draft. These observations do not establish that a particular key or provider caused the failure.

The [v1 report](../pa05_live_l01_chicago_v1/failure_analysis.md) also had no draft. These single stochastic executions cannot establish a causal improvement. Independent source checks from v1 remain available there. No further trial was run.
