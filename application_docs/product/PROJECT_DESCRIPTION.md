# Cadensy Project Description

Cadensy is an AI-powered coordination system for group travel. It helps groups turn different preferences, budgets, constraints, and planning rhythms into one shared itinerary that everyone can agree on.

Unlike a simple itinerary generator, Cadensy focuses on the decision process behind group planning. It keeps trip facts, member preferences, constraints, comments, and proposed changes connected to the current plan, so the group can revise the itinerary without restarting the whole planning conversation.

The system combines a React trip workspace, a FastAPI backend, PostgreSQL persistence, provider-backed place data, and AI-assisted planning/chat flows. AI helps explain, generate, and repair plans, while deterministic backend rules decide whether a proposed change should be applied directly, sent to a vote, reopened for discussion, or confirmed by affected members.

## Planned V2 direction

[Collaboration V2](../tasks/governed-realtime-collaboration/README.md) targets shared direct editing, item-level majority consensus, private hard-constraint protection and audited Organizer changes. The description below and legacy decision examples above describe existing behavior, not a claim that V2 is deployed. External positioning remains Owner's decision.

## Short Description

Cadensy is an AI-powered group travel coordination system that helps travelers build, discuss, and adapt one shared trip plan.

## Demo Pitch

Cadensy turns group travel planning from scattered discussion into a shared decision workflow. Members can express preferences and constraints, the system builds a living itinerary around them, and AI-assisted plan changes stay grounded in backend validation before the group approves them.

## Problem Fit

Group trips often fail at the coordination layer: one person collects opinions, another remembers constraints, and decisions get buried across chats. Cadensy gives those moving pieces a shared home so planning can stay collaborative without becoming chaotic.

## AI Safety Notes

Cadensy treats AI as an assistant, not the final authority. The model can suggest and explain plan changes, but backend services validate candidate places, protect private constraints, classify decision paths, and require user approval before the current plan changes.

## Privacy Boundary

Cadensy separates private constraint handling from group-facing explanations. Sensitive requirement wording can influence planning and validation without being copied into shared updates, keeping the group informed without exposing details members did not intend to publish.

## Data Grounding

AI suggestions are grounded in the current trip state, saved preferences, validated place candidates, and provider-backed venue data. This keeps recommendations tied to real planning context instead of letting the assistant invent standalone itinerary ideas.

## Place Data Strategy

Cadensy uses provider-backed place results and cached venue records so planning can work with real candidates instead of fictional attractions. The cache improves repeat lookups while still allowing fresh destination coverage when the existing place library is not enough.

## Replacement Suggestions

When the assistant proposes replacing a venue, candidates should come from validated backend place results rather than free-form model imagination. This keeps replacement suggestions tied to the trip destination, current plan context, and real venue identities.

## Planner Role

The planner turns trip facts, member preferences, and real place candidates into a starting itinerary that the group can inspect and refine. Its job is to create a usable shared plan, not to make every later decision on behalf of the travelers.

## Decision Flow

Plan changes move through a structured path instead of a free-form chat promise. Simple updates can become notices, contested changes can become voting rounds, settled decisions can be reopened, and booked or hard-constrained items can require confirmation from affected members.

## Change Request Flow

When a traveler asks to adjust the plan, Cadensy turns the request into a structured proposal before anything changes. The assistant can gather options and explain tradeoffs, while backend validation decides whether the proposal is safe to present for apply, vote, or confirmation.

## Collaboration Model

Cadensy keeps humans in the decision loop. The assistant can reduce planning effort by preparing structured options, while the group still chooses what to accept and the backend records how each meaningful change was handled.

## Auditability

Every meaningful plan update is designed to leave context behind: what changed, why it changed, and which decision path handled it. This makes the itinerary easier to trust because the group can understand the reasoning instead of only seeing the final result.

## Success Metrics

Cadensy is successful when groups reach an agreed itinerary faster, accept useful plan suggestions with fewer conflicts, and continue adapting the same current plan instead of moving decisions back into scattered group chats.

## User Value

Cadensy helps travelers avoid losing important constraints in long message threads. The shared plan stays visible, editable, and connected to the reasons behind each decision, so the group can keep moving without asking one person to manually coordinate every tradeoff.

## Frontend Experience

The trip workspace brings the current plan, map context, comments, member updates, and assistant drawer into one place. This makes planning feel like editing a shared product surface instead of switching between a chatbot, a spreadsheet, and a map.

## Backend Reliability

The backend keeps AI-assisted changes tied to explicit rules, validated place data, and structured decision records. This makes the system easier to debug because a proposed update can be traced through tools, validation, classification, and final user approval.

## Implementation Focus

The project emphasizes practical coordination over generic content generation. AI outputs are connected to trip state, place data, and backend decision rules, so suggestions can become traceable product actions instead of isolated chat messages.

## 中文简介

Cadensy 是一款面向团体旅行的 AI 协调系统，帮助不同偏好、预算、限制和旅行节奏的成员共同制定一个可以持续调整、让所有人都能接受的共享行程。
