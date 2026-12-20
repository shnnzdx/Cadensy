# Planner engineering decisions

[Planner home](../README.md) · [Design](../PLANNER_AGENT_DESIGN.md) · [Evidence](../EVALUATION_EVIDENCE.md) · [Current evaluation](../tasks/pa05g3-real-provider-integration.md)

These architecture decision records (ADRs) explain the choices that still shape the first release. Entries through G.1.1 are retrospective summaries of the linked phase records. The G.2 entry records a direction to test. Earlier experiments and superseded proposals remain in the phase archive.

| Phase | Question | Standing |
| --- | --- | --- |
| 00 | [Why separate Chat and Planner?](00-planner-scope.md) | Platform direction |
| PA-01 | [What may a model change?](01-state-and-authority.md) | Implemented boundary |
| PA-02 | [Which evidence can constrain a trip?](02-evidence-and-budgets.md) | Implemented controls |
| PA-03 | [How do group preferences and hard constraints interact?](03-scheduling-and-repair.md) | Implemented with bounded solver use |
| PA-04 | [How do retries and concurrent edits stay safe?](04-publication-and-lifecycle.md) | Controlled product path |
| PA-05E/F | [When is an incomplete draft useful?](05a-editable-drafts.md) | Opt-in draft path |
| PA-05 through G.1.1 | [How did we distinguish a model failure from a graph limit?](05b-evaluation.md) | Observed and hardened |
| PA-05G.2 | [Who should choose additional experiences?](05c-discovery.md) | Implemented behind an opt-in flag |
| PA-05G.3.3 | [How should the model identify places?](05d-compact-semantic-contract.md) | Implemented for discovery planning |
| PA-05G.3.5 | [How should planning resolve visit duration?](05e-duration-provenance.md) | Implemented for discovery planning |
| PA-05H.3.2 | [Preference intelligence, walking and reliable draft formation](05f-preference-intelligence-and-reliability.md) | Owner-approved; dependent offline Draft PR |

## How to explain a decision

Start with a user-visible failure, compare two credible alternatives, explain the constraint that decided the choice, then give a result and its limit. For example, a graph stopped after three model requests despite a six-request cap. Restoring the graph budget exposed turn-four drafts in three cases. This supports separate execution limits. It says little about the quality of open-ended recommendations.

## When to add a record

Add one short file when a choice changes the product boundary, failure behavior, cost model or ownership of a decision. Include the problem, alternatives, decision, downside, evidence and a trigger for reconsideration. Link to code or an experiment. If a later choice supersedes an entry, cross-link both and retain the original evidence. Keep routine fixes and run logs in their existing task records.
