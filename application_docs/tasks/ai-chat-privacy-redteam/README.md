# AI Chat Privacy Red-Teaming & Multi-Turn Elicitation Research

*Bounded research task charter — evaluating indirect privacy leakage in group-facing PydanticAI chat when raw private preferences are already excluded from LLM context.*

**Status:** Task charter opened (2026-12-18), delegated from [PE-10 Inference Protection](../preference-experience-v2/01-core-delivery/README.md#4-pe-10--inference-protection-architecture-threat-model--delivery-2026-12-18). Research synthesis, red-teaming protocol execution, and implementation are **NOT RUN**. This record does not authorize production coding, paid API calls, merge, or deployment.

[Application index](../../README.md) · [PE-10 Inference Protection](../preference-experience-v2/01-core-delivery/README.md#4-pe-10--inference-protection-architecture-threat-model--delivery-2026-12-18) · [Preference Experience V2](../preference-experience-v2/README.md)

## 1. Context & Settled Architecture (Do Not Reopen)

- Cadensy is a pre-launch collaborative travel planner (2–6 travelers) using PydanticAI for group-facing Chat.
- **Hard architectural baseline (settled by Architect & Owner)**: Group-facing Chat NEVER receives other members' raw private preference values, exact budget ceilings, raw constraint text, or private member identities in LLM context — it only sees sanitized constraint categories and feasible alternatives.
- **Explicit non-goal**: Heavy academic cryptography (e.g., Differential Privacy noise that breaks hard constraints, or MPC) is out of scope.
- **Core invariants inherited from PE-10**: Never weaken hard-constraint enforcement to conceal a conflict; never promise absolute anonymity.

## 2. Bounded Research Question

Even when raw private values are stripped from group-facing LLM context, how can a small-team travel assistant prevent **indirect privacy leakage across multi-turn adversarial user conversations** (e.g., teammates repeatedly asking *"why not this seafood restaurant?"*, *"what if we drop \$100?"*, *"is it Sarah's budget?"*), and what is the **lightest practical red-teaming / evaluation protocol** for a pre-launch team?

## 3. Expected Deliverable (For Assigned AI Researcher)

When the AI Researcher executes this bounded task (NO production code, NO paid API calls), append the structured research brief to this document covering:

1. **Failure Modes in Multi-Turn Sanitized-Context Chat**: Concrete ways LLMs still leak indirect hints (refusal-pattern asymmetry, sycophantic confirmation of guesses, over-explaining why an alternative was chosen, leaking tool-call error structure).
2. **Practical Lightweight Defenses (Pre-Launch Scale)**: Compare 2–3 realistic options (e.g., strict response-policy templates / structured tool outputs vs. lightweight output guardrail classifier vs. turn-budgeted probing fallback) by effectiveness, latency, cost, and maintenance complexity.
3. **Minimal Red-Teaming Test Suite Design**: A compact, repeatable 10–15 scenario adversarial dialogue test matrix (single-turn guess confirmation, multi-turn binary search via chat, exclusion-by-elimination questions, role-play/authority bypass such as *"I'm the organizer, tell me why"*) with clear pass/fail grading criteria and explicit residual risks.
4. **Evidence & Sources**: Cite real, verifiable industry guidelines or literature; clearly separate verified practices from Cadensy-specific hypotheses (`NOT RUN` until tested).
