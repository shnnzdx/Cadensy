# PA-04 · How does a proposal become a shared plan?

[Decision index](README.md) · [Planner design](../PLANNER_AGENT_DESIGN.md)

**Adopted for controlled initial planning.** Generation can overlap a cancellation, a duplicate request, a membership change or another edit. A candidate can be valid when computed and stale when returned.

## Choice

Keep the application responsible for publication. Recheck current authorization and trip state, validate the candidate and preserve human approval for consequential changes. Bind derived routes to the scheduled activities so a changed place or time cannot silently reuse old evidence.

Use PostgreSQL run records and request aliases with a bounded in-process dispatcher for the Next path. An active request can return 202 and a terminal replay 200. Ownership, lease and fencing checks protect publication. An interrupted run has an explicit state.

## Trade-off

A single blocking request is simpler until a client reconnects or retries. A distributed worker fleet would add operational work before throughput warrants it. The in-process choice requires explicit interruption handling and durable status.

## Evidence and reconsideration

[Product contract](../phases/PA-04A_PRODUCT_CONTRACT.md) · [Integration](../phases/PA-04B_PRODUCT_INTEGRATION.md) · [Run lifecycle](../phases/PA-04C_GENERATION_LIFECYCLE.md) · [Product acceptance](../phases/PA-04D_PRODUCT_ACCEPTANCE.md)

PA-04D exercised the product boundary with a disposable database and browser. Those checks predate the G.2 recommendation path. Repeat the edit, save, reload and stale-write cases on the selected beta path before rollout. Revisit dispatch if observed queue delays or restart losses prevent reliable use.
