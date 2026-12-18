# Minimal Live Provider Probe preflight

## Outcome

The live probe is BLOCKED. No provider HTTP requests or LLM calls were made. The Owner authorized execution conditional on sufficient existing Geoapify quota. The available evidence does not establish remaining credits or key restrictions. A Free plan and the presence of keys do not establish the remaining balance.

[Geoapify project statistics](https://myprojects.geoapify.com/help/) require authenticated MyProjects access. [Keys in one project share quota](https://myprojects.geoapify.com/help/api-keys/). No authenticated account view or shared project was available.

## Zero-network results

- FAIL: the public Chicago Architecture Center opening-hours search was blocked with SENSITIVE_DATA_BLOCKED. The control without member interests reached provider selection, confirming a false positive from the interest filter. No provider was attached in either check.
- PASS: the exact public place-name lookup guard accepted the explicitly public name.
- PASS: the guard blocked a synthetic private value appended to the public query. This covers the tested value only.
- BLOCKED: quota verification requires current authenticated usage and limits.

## Live stages

Geocoding, Places, Details, Routing, DeepSeek Search and Fetch are all NOT_RUN. HTTP counts are zero. Provider status, latency and result quality are unknown. No authentication or rate-limit conclusion can be drawn.

## Next action

The Owner can provide a redacted MyProjects usage and quota view showing sufficient remaining credits and applicable key restrictions. No API keys or passwords are needed. Review the public fact-query false positive with the Architect before deciding whether to proceed. No runtime change was made in this closeout.

The approved probe remains limited to eight HTTP requests and zero model calls, with no retries or key rotation. Stop on authentication or rate-limit errors. Route only after both places are verified. The original L01 reports remain unchanged.

Reproduce the zero-network check from backend with `python -m evals.planner.pa05_provider_probe_preflight`.
