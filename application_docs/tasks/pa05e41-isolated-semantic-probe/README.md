# PA-05E.4.1 Isolated Chicago Semantic Planning Probe

The Owner authorized the separately frozen probe after PA-05E.4 acceptance. The one-time run stopped after one model request because the response's reported model identifier did not match the requested identifier. The remaining two attempts were not used. No automatic retries or full L01 execution occurred.

## Result

| Stage | Observed |
| --- | --- |
| Transport and response | 1/1 |
| JSON and schema | 1/1 |
| Semantic validation | 1/1 |
| Required dispositions and dates | 2/2 places, 2/2 dates |
| Duration decisions | 2/2 explicit, both insufficient basis |
| Scheduling-ready | 0/1 |
| Optimizer / provisional draft | Not invoked |
| Travel HTTP / retries / full L01 | 0 / 0 / 0 |
| Reported model match | False |
| Reported tokens | 1080 input, 427 output |

The requested model and frozen message were checked at the HTTP boundary. The execution recorded only the model-match boolean, so the exact returned identifier and whether it denotes an alias are unknown. The model was permitted to estimate durations and instead requested more information. The response described no confirmed prices or opening hours in its structured fields. Manual review found relevant purposes and distinct dates, with duration uncertainty unresolved.

The three-sample screening criteria cannot be evaluated from one sample. Actual billing is unavailable in the returned usage metadata. The local default model differed from the frozen model, so the evaluation adapter explicitly bound the authorized model and the wire gate verified it. The production default was unchanged.

## Evidence and safety

The [sanitized record](../../../backend/evals/reports/pa05e41_semantic_probe_evidence_v1/summary.json) contains counts, stage results and hashes. The original run directory and its one-time marker remain local and must not be reused. The original response text and credentials are not included in the committed evidence.

The execution runner enforces the frozen manifest, an exclusive output directory, one request per reservation, three attempts maximum, zero SDK retries, no tools, and the exact model endpoint and request body. It stops on a reported model mismatch. A new run requires separate review and authorization. Investigate the response identifier and provider alias behavior before considering any further experiment.

## Canonical Flash configuration

The Owner selected `deepseek-flash` for subsequent requests. The official DeepSeek endpoint now normalizes retired Flash identifiers to this name, including existing local environment settings. Custom compatible endpoints retain their explicitly configured model IDs.

The [revised preflight](../../../backend/evals/reports/pa05e41_semantic_probe_preflight_v2/candidate_manifest.json) and [adapter configuration](../../../backend/evals/planner/pa05e41_flash_config.py) use the canonical name. The prior run, frozen manifest and stop decision remain unchanged. The revised candidate is not authorized and no further real request was made.

## V2 runner and preflight

The [V2 runner](../../../backend/evals/planner/pa05e41_semantic_probe_v2.py) uses the canonical adapter and a new `pa05e41_semantic_probe_live_v2` directory. It never reopens V1. It records sanitized requested and response model names from the HTTP boundary. Unexpected or unavailable response identifiers stop the run. The Owner-declared deployed name `DeepSeek-V4.1-Flash-1214` is classified separately from an exact match.

The [V2 manifest and mock results](../../../backend/evals/reports/pa05e41_semantic_probe_v2_preflight/) retain the original prompt, schema, input and parameters. Mock Transport exercises the same runner path as live execution. V1 remains a separate historical sample of one request, with zero scheduling-ready proposals. V2 statistics exclude it.

The V2 candidate remains `PREFLIGHT_ONLY / NOT_AUTHORIZED`. No V2 live directory was created. Three independent real requests require a new Owner authorization and reviewed commit. A timeout consumes a slot and does not trigger a retry.
