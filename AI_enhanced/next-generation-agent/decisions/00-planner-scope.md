# 00 · Why give planning its own execution path?

[Decision index](README.md) · [Planner design](../PLANNER_AGENT_DESIGN.md)

**Adopted.** A question about a trip can be answered from a small set of authorized facts. A request to build a shared itinerary can span several dates, uncertain prices and competing preferences. It needs intermediate decisions that can be inspected and revised.

## Choice

Keep the existing application and shared domain authority. Chat uses PydanticAI. Planner uses LangChain and LangGraph for the tool loop and middleware. The application owns travel rules, evidence and permissions. A common entry point can route to different capabilities.

A single chat loop would reduce integration work but make a scheduling failure harder to isolate from a conversational answer. A fixed sequence of searches works for predictable inputs but wastes calls when an activity is already resolved or needs clarification. Retain bounded model discretion over those decisions.

## Cost and evidence

Two execution stacks mean separate adapter tests and accounting. Keep their shared interfaces in application terms. The original decisions D01–D09 document the scope. PA-01 made the Planner boundary executable. Neither record demonstrates framework superiority.

[Research](../phases/00_RESEARCH_AND_DECISIONS.md) · [Foundation](../phases/PA-01_FOUNDATION.md)

**Revisit when** measured maintenance or latency costs exceed the benefit of separate runtimes. Compare the same tasks and permissions before a migration.
