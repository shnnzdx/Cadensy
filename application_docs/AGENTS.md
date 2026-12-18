# Application documentation rules

The root [AGENTS](../AGENTS.md) is authoritative. Small pre-launch project: keep documentation proportional.

- **One task, one home:** a living README under [tasks/](tasks/) for design, decisions, investigations, implementation, QA and delivery. Split only substantial evidence or independent contracts. Planner-specific development tasks, architecture records and document-level acceptance evidence belong in the [Planner AI engineering archive](../AI_enhanced/next-generation-agent/README.md), not here.
- **Current contracts first:** maintain [product](product/), [architecture](architecture/), [analytics](analytics/) and shared [designs](designs/); link instead of duplicating.
- **Progressive disclosure:** read [application index](README.md), root handoff, relevant contract and source/tests; avoid loading historical archives by default.
- **Archive, not duplicate:** preserve dated evidence and original code pins; mark superseded material historical. [Maintenance](maintenance/README.md) owns continuation and known issues.
- **Evidence, not bureaucracy:** record meaningful decisions, scope, SHA/PR/run IDs, failures and uncertainty. Distinguish implementation, QA, merge, artifact, migration, deployment and independent observation. Skipped checks are not passes. Design or merge does not authorize operations.

Keep this root limited to README.md and AGENTS.md. AI engineering belongs in [AI_enhanced](../AI_enhanced/README.md), AWS operations in [AWS](../AWS/README.md), executable verification in [harness](../harness/README.md). Preserve session/navigation/Plan ownership. Never store secrets or raw private user data. Verify links after moves.
