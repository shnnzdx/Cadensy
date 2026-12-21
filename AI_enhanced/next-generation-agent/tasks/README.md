# Planner engineering task records

[Planner archive](../README.md) · [Design](../PLANNER_AGENT_DESIGN.md) · [Architect handoff](../HANDOFF.md)

## Current evaluation

[PA-05H.3.2 — Preference intelligence, walking semantics and reliable draft formation](pa05h3-2-planner-input-and-reliability.md) · Owner-approved offline implementation; [frontend integration contract](pa05h3-2-preference-contract.md). Dependent Draft PR for Architect review.

[PA-05H.3.1 — Failure attribution and offline reproduction](pa05h3-1-failure-attribution-and-offline-reproduction.md) · Draft implementation for Architect review; no new live authorization.

[PA-05G.3.2 — Three-city live evaluation](pa05g3-real-provider-integration.md) · One Owner-authorized attempt. Check the execution record before launch.

## Completed integration and selection work

[PA-05G.3.1 — Provider integration](pa05g3-real-provider-integration.md) · [Merged in #174](https://github.com/shnnzdx/Cadensy/pull/174) with an offline three-city preflight.

[PA-05G.2.1–G.2.4 — Candidate discovery, semantic selection, and draft experience](pa05g2-discovery-and-shortlisting.md) · Completed through G.2.4. See the [decision record](../decisions/05c-discovery.md).

## Earlier real-model evaluation

[PA-05G.1 and G.1.1](../../../application_docs/tasks/pa05g1-real-model-draft-first/README.md) · [Evidence and limits](../EVALUATION_EVIDENCE.md) · [Decision history](../decisions/README.md)

## Earlier duration experiment

[PA-05E.4.2 — Visit duration decisions](pa05e42-duration-decision-ablation.md) · Isolated screening complete. [Evidence through E.4.2](../EVALUATION_EVIDENCE.md).

## Earlier experiments

[PA-05E.1 — Controlled draft progression](pa05e1-controlled-draft-progression.md) · Original offline contract. Subsequent results are recorded in the evidence index.

## Historical tasks

These are the original Planner-specific engineering tasks relocated from `application_docs/tasks/` to their canonical AI engineering home. Phase records retain the chronological closeouts. Relative links were rebased; historical status statements, code pins, and evidence are preserved.

| Task | Phase record |
| --- | --- |
| [PA-03C integrity closeout](pa03c-integrity-closeout.md) | [Group Intelligence](../phases/PA-03C_GROUP_INTELLIGENCE.md) |
| [PA-03D adaptive repair](pa03d-adaptive-repair.md) | [Adaptive Repair](../phases/PA-03D_ADAPTIVE_REPAIR.md) |
| [PA-04A product contract](pa04a-product-contract.md) | [Product Contract](../phases/PA-04A_PRODUCT_CONTRACT.md) |
| [PA-04B product integration](pa04b-product-integration.md) | [Product Integration](../phases/PA-04B_PRODUCT_INTEGRATION.md) |
| [PA-04C generation lifecycle](pa04c-generation-lifecycle.md) | [Generation Lifecycle](../phases/PA-04C_GENERATION_LIFECYCLE.md) |
| [PA-04D product acceptance](pa04d-product-acceptance.md) | [Integrated Product Acceptance](../phases/PA-04D_PRODUCT_ACCEPTANCE.md) |

PA-04D original acceptance evidence: [manifest](pa04d-product-acceptance-evidence/acceptance.json), [redacted runtime trace](pa04d-product-acceptance-evidence/runtime-trace.jsonl), [active generation capture](pa04d-product-acceptance-evidence/active-generation.png), [solo workspace capture](pa04d-product-acceptance-evidence/solo-workspace.png). All four original evidence blobs are preserved byte-for-byte. Original task paths are recoverable at [the Main archive cut](https://github.com/shnnzdx/Cadensy/tree/8bac11d6d4f7d515a829cd83dfa7824e67a05cc8/application_docs/tasks).

Keep Planner development task and acceptance documents here. Application-wide contracts and non-Planner tasks stay in [application documentation](../../../application_docs/README.md). Runtime and raw evaluation artifacts remain at their source paths.
