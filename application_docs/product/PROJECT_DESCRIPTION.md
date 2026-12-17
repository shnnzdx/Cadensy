# Cadensy Project Description

*One plan. Every voice.*

[Current product logic](PRODUCT.md) · [Product strategy & business blueprint](PRODUCT_STRATEGY.md)

Cadensy is an AI-powered **pre-trip group travel coordinator**. It helps friends plan together by bringing personal needs, grounded itinerary generation and collaborative decisions into one shared workspace. It aims to reduce the Organizer's coordination burden while giving every traveler a voice.

Cadensy began as a graduate capstone and continues as an independent pre-launch project. This is a repository-level product summary, not a claim of live feature availability or validated adoption.

## Short description

Cadensy helps groups build, discuss and adapt a shared travel plan before departure, with AI-assisted planning and privacy-aware collaboration.

## Demo pitch

Create a trip, invite friends or Guests, express preferences and constraints, and start from an AI-generated itinerary. Edit together, review alternatives and protect activities the group has agreed on. The application validates important changes; travelers stay in control. This describes the core journey, not a claim that the planned public Interactive Demo exists.

## Problem and target users

Small independent leisure groups often coordinate through scattered chats, maps and documents. One Organizer bears much of the research and reconciliation effort, while less vocal travelers may have important preferences or restrictions. Cadensy aims to reduce that burden and preserve individual needs without unnecessary disclosure. Target audience and benefits are hypotheses awaiting real-user validation.

## Current product behavior

- Organizer creates the trip and invites account users or Guests; members submit dates, budget, pace, interests and structured requirements.
- AI supplies a grounded first draft; humans edit the authoritative itinerary directly. Ordinary edits do not require voting or an AI call.
- Collaborative Workspace V2 uses independent time/activity cards, realtime synchronization, version-aware editing and advisory overlap warnings. Strict-majority activity approval provides durable protection; explicit protected edits and booking markers remain governed by backend rules.
- Final approval refers to the current itinerary version, with validation for final export. Existing Option C participant invitation closure remains terminal even if existing members edit and re-approve.
- Chat suggestions are scoped, advisory and applied through explicit authorized domain actions. Retired Round/Vote/Proposal/Objection/Settlement is not the current product.

## Trust and implementation

AI proposes; rules protect; humans decide. React, FastAPI and PostgreSQL support the shared workspace; provider-backed places, validated candidate identities and the official PydanticAI Chat Runtime ground suggestions. Next-generation Planner engineering is separate from the current generation path until authorized integration. Unknown facts are not verified facts; successful offline evaluation is not proof of production quality.

Private constraints can influence planning without exposing owners or raw details. Sharing is subject to visibility policy; absolute anonymity cannot be promised in small groups. Backend validation, authorization and auditability remain essential.

See [CW V2](../tasks/collaborative-workspace-v2/README.md) and [AI engineering](../../AI_enhanced/next-generation-agent/README.md) for evidence and implementation boundaries.

## Future direction — not yet delivered

- [Preference Experience V2](../tasks/preference-experience-v2/README.md): experience-first single page, shared local experience catalog with compact icons/chips, source-backed local budget guidance and sliders, mandatory hard-constraint confirmation, equal member privacy and two visibility choices. Must-do experiences are deferred.
- Individual preference modeling, whole-trip fairness and bounded incremental replanning when members or requirements change.
- Individual, subgroup and shared experiences in one coordinated trip, including member-level conflict and meeting-point feasibility.
- Priority future Personal Travel Profile (explicit preferences, reuse and AI-suggested learning researched in parallel, user-confirmed updates; no automatic trip/profile overwrite) and separate Guest account binding.
- Authorized read-only viewers after final approval and a simpler user-facing confirmation concept; preserve current invitation and booking protection until changes are designed.
- Interactive demo and later exploration of trip-based monetization.

Current focus is travel planning before departure. Travel Mode and in-trip adaptive assistance are longer-term directions. No flights, hotels, external booking transactions, continuous tracking or payment management are part of the current scope.

## Success

The core test is whether real groups create, coordinate and adopt useful plans with less Organizer effort and better consideration of individual needs. Track feasibility, preference coverage, stability, latency and lifecycle cost without equating coverage with satisfaction. Product and commercial metrics remain candidates until real-user evidence is collected.

## 中文简介

Cadensy 是一款专注于旅行前规划的 AI 多人旅行协调平台。它理解每位成员的偏好和约束，由 AI 提供初始行程，再由旅行者共同编辑、协调和确认。长期方向是在统一旅行计划中兼顾个人、小组与共同体验，并通过个人旅行档案和增量规划降低重复操作与协调成本。上述长期能力不代表已经上线。
