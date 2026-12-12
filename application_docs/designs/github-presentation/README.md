# GitHub Presentation & Release Notes

*One plan. Every voice.*

This is the canonical public GitHub presentation standard for Cadensy. Read it before changing README files, diagrams, repository metadata, social preview or release notes. It does not grant authorization to merge, release, deploy, spend money or modify infrastructure.

## Identity

| Field | Approved value |
| --- | --- |
| Name | Cadensy |
| Website | https://app.cadensy.top |
| Description | AI-powered group travel coordination. Shared itineraries, grounded AI assistance, and collaborative decisions. |
| Tagline | One plan. Every voice. |
| Principle | AI proposes. Rules protect. Humans decide. |
| Primary language | English |
| Topics | ai-agent, travel-planning, group-travel, collaboration, pydantic-ai, deepseek, fastapi, react, postgresql, aws, ecs-fargate, agent-evaluation, engineering-harness, real-time-collaboration |

Do not equate public visibility with open-source licensing; do not add a license without Owner approval. Never invent users, adoption, performance, cost savings or verification evidence.

## Presentation

- Use a minimal editorial style adapted from Lieflat Charts; do not copy its templates or assets. Prefer hierarchy, whitespace, short prose, native tables and Mermaid. No decorative icons, gradients, shadows or generated product screenshots.
- Root README is product-first. Keep AI, application, AWS and Harness documents focused on their own scopes and preserve canonical operational links. Do not duplicate technical contracts or rewrite historical evidence.
- Use the Owner-selected original `application_docs/assets/github/brand/hero.webp`; adapt the same artwork to a 1280 × 640 social preview without stretching or replacing it. Product screenshots and GIFs are deferred.
- Use [shared design tokens](../../../shared/design-tokens.css): Deep Blue `#254963`, Glacier `#39788D`, Accent `#8FAFB9`, Mist `#E8F0F3`, Terracotta `#C98870`; neutral `#F7F9FA`, links `#6F919E`, human-control fill `#FBF1EC`. Typography: Instrument Serif for display, DM Sans for interface where supported.
- Mermaid: thin lines, simple nodes, meaningful role colors, dashed feedback/asynchronous or supporting relationships, solid direct edges, logical rather than invented physical boundaries, concise figure captions. Check both GitHub light and dark themes. Verify relative links and code/evidence claims.

## Release writing

Title format: `Cadensy vX.Y.Z — Release Theme`. Lead with product value, then engineering changes, verification scope, exact deployment provenance, limitations and evidence links. Historical records and tags must be preserved. Existing release title normalization is presentation-only; retain original bodies, digests, tags, commit pins and dates.

| Version | Recommended title |
| --- | --- |
| v0.4.1 | Cadensy v0.4.1 — Frontend Experience |
| v0.4.0 | Cadensy v0.4.0 — Lean Architecture |
| v0.3.5 | Cadensy v0.3.5 — Governed Collaboration |
| v0.3.0 | Cadensy v0.3.0 — PydanticAI Migration |
| v0.2.0 | Cadensy v0.2.0 — Durable AI Conversations |

### Template for future releases

Copy the template, remove irrelevant sections and replace every placeholder with verified information before publishing.

```markdown
# Cadensy vX.Y.Z — Release Theme

*One sentence explaining the user-facing or engineering value.*

## Highlights

- Product changes and their benefit.
- Engineering improvements and trade-offs.

## Verification

| Check | Result |
| --- | --- |
| Matching source CI | PASS / FAIL / NOT RUN / UNKNOWN + evidence link |
| Local acceptance | Scope, result and evidence link |
| Production smoke | Scope, result and evidence link |
| Real-provider acceptance | Scope, result and evidence link |

## Deployment provenance

- Tagged source: exact commit
- Deployed component source(s): exact commit or NOT DEPLOYED
- Image digests, task definitions and schema revision where applicable
- Release runs and recorded health/rollback evidence
- Known limitations, deferred work and unpromoted changes

## Engineering records

- Links to canonical task, delivery and verification evidence.

---

One plan. Every voice.
```

A merge, green CI, tag, artifact publication, migration, deployment and production observation are distinct facts. Mark missing checks NOT RUN or UNKNOWN. Separate deterministic tests, synthetic browser acceptance and real-provider validation. Distinguish measured and projected cost. Never expose credentials or raw private data. Verify the actual release state instead of inferring it from dated documents.

See [workflow inventory](../../../.github/workflows/README.md), [delivery records](../../delivery-records/README.md) and [releases](https://github.com/shnnzdx/Cadensy/releases). Metadata and social preview require separate settings operations; merging this guide does not configure them.
