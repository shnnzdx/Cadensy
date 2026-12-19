# PA-05G.3.4 live review

This review uses the one-shot sanitized [summary](summary.json). No city produced an installed itinerary. The dated entries below are semantic proposals only, without scheduled times or verified routes.

## Traveler assessment

All three are **Unusable** as schedules. Each requires substantial manual work to choose durations, place stops on a timeline and verify transfers. The proposals provide ideas for review. No start times, incoming travel durations, walking burden or confirmed visit facts are available.

| City | Strongest proposed idea | Weakest proposed idea | Missing experience or fact | Scheduling concern |
| --- | --- | --- | --- | --- |
| Chicago | Both requested anchors appear in the proposals. | Iarca is an optional gallery with unverified relevance. | A usable schedule connecting the two anchors and public photography stops. | No transfer or visit time was installed. |
| Lisbon | The viewpoint and garden support a relaxed neighborhood visit. | Favela Lx is a backup café alongside other coffee and meal proposals. | More evidence for neighborhood exploration and opening hours. | Several food stops compete with unbooked exploration time. |
| Paris | Independent galleries support the requested art interest. | The first arts center has unverified suitability for a public visit. | A distinct architecture visit and verified public access. | Gallery clustering and walking burden remain untested. |

These judgments concern the recorded proposals and shortlist. No actual schedule exists to rank as a scheduling decision or to measure editing effort precisely.

## Decision and remaining issues

Recommend **C — one narrowly scoped backend correction** before PA-05H.

1. **Duration readiness** blocks frontend integration. All 20 proposed activities omitted estimated minutes. Geoapify place conversion supplies no duration and the scheduling readiness check requires a known duration or an acceptable model estimate. This strongly explains the missing drafts, although the exact progression events were not persisted. Clarify the self-paced estimate requirement at the semantic boundary while preserving unknown fixed durations. Verify with offline tests before any separately authorized experiment.
2. **Premature finalization** blocks frontend integration. Chicago and Lisbon used a brief call, a skeleton call and an outcome call within the three-call budget. Paris submitted an outcome immediately after the skeleton. No draft or route was installed. Review the existing duration-missing feedback and ensure the model receives actionable readiness guidance before finalization within the existing budget. The actual tool replies were not retained, so the reason the model finalized is uncertain.
3. **Candidate diversity and provider latency** affect quality. Lisbon had 7 catering entries among 12 candidates, Paris had 10 entertainment entries, and Chicago and Paris each reported two provider timeouts. These do not explain the missing drafts by themselves. Review candidate variety and public access after draft progression works. This is nonblocking for frontend integration once drafts are reliable.

Provider coverage and entity resolution remain uncertain beyond the recorded results. Both Chicago anchors resolved and were proposed. Tool contract adherence improved for JSON and schema, while duration selection remained insufficient. No invalid-argument recovery, scheduling, route acquisition or full validation was demonstrated. Privacy gates reported zero violations. No evidence establishes an optimizer defect or a fundamental architecture failure.

## Comparison

| Metric | G.3.2 | G.3.4 |
| --- | --- | --- |
| Installed drafts | 0/3 | 0/3 |
| External attempts | 25 | 28 |
| Model calls | 6 | 9 |
| Input tokens | 43,853 | 41,384 |
| Output tokens | 12,288 | 2,913 |
| Output ceiling hits | 6 | 0 |
| Routing requests | 0 | 0 |
| Conservative model USD | 0.0279015 | 0.0159108 |
| Sum of case seconds | 120.677 | 102.162 |
| Invalid JSON recovery attempts | historical diagnostics unavailable | 0 |

All three first skeleton submissions passed JSON, schema and initial-reference checks. Only Paris submitted a skeleton on the first model turn. Chicago and Lisbon first requested the brief. Provider responses and model behavior can differ between runs, so this does not establish the historical failure mechanism.

## Per-city evidence

### G31-A — Anchored Chicago

Raw / unique / eligible / shortlist 60 / 45 / 23 / 12. Provider errors 2 ({"timeout": 2}).
HTTP geocoding / places / details / routing / model 3 / 6 / 0 / 0 / 3. Case 47.655 s, first draft unavailable. Input / output 13724 / 921, USD 0.0052224.
Outcome incomplete, budget_exhausted; validation MISSING_DRAFT. Privacy violations 0. Bound / verified / missing route legs 0 / 0 / 0 because no schedule exists. Travel time and longest walk are unknown.
Required anchors resolved The Art Institute of Chicago, Chicago Architecture Center. Both were proposed but neither installed.
Category distribution {"heritage": 1, "entertainment": 5, "building": 4, "natural": 1, "leisure": 1}. Geographic groups near anchor 6, area:3 3, area:2 1, area:4 1, area:1 1.

Public shortlist

Grant Park; Art of Imagination; Field Museum; Iarca; Crown Fountain; Pritzker Military Museum & Library; Bridgeport Art Center; Chess Studio; Millennium Park; Chicago Art Department; Intuit Art Museum; Ukrainian Institute of Modern Art.

#### Model attempts

| Turn | HTTP | Tool | Input / output | Finish | Argument chars | Parse / schema / references |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 200 | get_trip_planning_brief | 4056 / 27 | tool_calls | 2 | valid / not_checked / not_checked |
| 2 | 200 | update_planning_skeleton | 4362 / 548 | tool_calls | 1631 | valid / valid / all_in_initial_context |
| 3 | 200 | submit_planner_outcome | 5306 / 346 | tool_calls | 1035 | valid / not_checked / not_checked |

#### Unscheduled semantic proposals

| Intended date | Public place | Priority | Estimated minutes | Purpose |
| --- | --- | --- | --- | --- |
| 2027-05-15 | The Art Institute of Chicago | 3 | unknown | Required anchor: explore the Art Institute collection |
| 2027-05-15 | Grant Park | 2 | unknown | Walk through Grant Park between art and [private] |
| 2027-05-15 | Millennium Park | 2 | unknown | Scenic Millennium Park stroll and [private] |
| 2027-05-15 | Crown Fountain | 1 | unknown | Optional photo stop at Crown Fountain if timing fits |
| 2027-05-16 | Chicago Architecture Center | 3 | unknown | Required anchor: Chicago [private] Center exhibits |
| 2027-05-16 | Iarca | 1 | unknown | Optional nearby gallery stop for art interest |

Proposed free time and unresolved needs

- 2027-05-15 · meal_open / midday / unspecified min
- 2027-05-15 · buffer / afternoon / unspecified min
- 2027-05-16 · meal_open / midday / unspecified min
- 2027-05-16 · flexible_exploration / afternoon / unspecified min

No shortlist activity was scheduled. Omission reasons were not recorded for the uninstalled draft.

### G31-B — Open-ended Lisbon

Raw / unique / eligible / shortlist 60 / 57 / 54 / 12. Provider errors 0 ({}).
HTTP geocoding / places / details / routing / model 1 / 4 / 0 / 0 / 3. Case 20.364 s, first draft unavailable. Input / output 13427 / 947, USD 0.0051645.
Outcome incomplete, budget_exhausted; validation MISSING_DRAFT. Privacy violations 0. Bound / verified / missing route legs 0 / 0 / 0 because no schedule exists. Travel time and longest walk are unknown.
Required anchors resolved none required. Anchor preservation is not applicable.
Category distribution {"highway": 1, "catering": 7, "access": 1, "entertainment": 1, "fee": 1, "leisure": 1}. Geographic groups area:2 10, area:1 1, area:4 1.

Public shortlist

Miradouro Sophia de Mello Breyner Andresen; Verso Coffee; Jardim do Caracol da Penha; Museu Miguel Bombarda; Ola Nepal House; Farol; Martinho da Arcada; Jardim Botânico de Lisboa; Pepe & Oliva; Favela Lx; Tapada das Necessidades; O germano.

#### Model attempts

| Turn | HTTP | Tool | Input / output | Finish | Argument chars | Parse / schema / references |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 200 | get_trip_planning_brief | 3861 / 47 | tool_calls | 2 | valid / not_checked / not_checked |
| 2 | 200 | update_planning_skeleton | 4156 / 645 | tool_calls | 2041 | valid / valid / all_in_initial_context |
| 3 | 200 | submit_planner_outcome | 5410 / 255 | tool_calls | 870 | valid / not_checked / not_checked |

#### Unscheduled semantic proposals

| Intended date | Public place | Priority | Estimated minutes | Purpose |
| --- | --- | --- | --- | --- |
| 2027-06-12 | Miradouro Sophia de Mello Breyner Andresen | 2 | unknown | Start with an unhurried neighborhood viewpoint and [private] stop |
| 2027-06-12 | Verso Coffee | 2 | unknown | Coffee break near the first area; check opening hours before relying on it |
| 2027-06-12 | Farol | 2 | unknown | Local-food lunch or dinner anchor; verify hours and dietary fit |
| 2027-06-12 | Favela Lx | 1 | unknown | Optional café stop for coffee and a relaxed neighborhood pause |
| 2027-06-13 | Jardim Botânico de Lisboa | 2 | unknown | Slow garden and heritage visit; confirm opening hours and admission |
| 2027-06-13 | Museu Miguel Bombarda | 1 | unknown | Optional small museum stop if hours and interest align |
| 2027-06-13 | O germano | 2 | unknown | Portuguese local-food meal to close the trip; verify hours and dietary fit |
| 2027-06-13 | Martinho da Arcada | 1 | unknown | Backup café stop for a flexible break or alternative meal |

Proposed free time and unresolved needs

- 2027-06-12 · flexible_exploration / afternoon / 90 min
- 2027-06-12 · buffer / between stops / 30 min
- 2027-06-13 · flexible_exploration / midday / 75 min
- 2027-06-13 · rest / afternoon / 45 min

No shortlist activity was scheduled. Omission reasons were not recorded for the uninstalled draft.

### G31-C — Open-ended Paris (Unseen City)

Raw / unique / eligible / shortlist 30 / 29 / 24 / 12. Provider errors 2 ({"timeout": 2}).
HTTP geocoding / places / details / routing / model 1 / 4 / 0 / 0 / 3. Case 34.143 s, first draft unavailable. Input / output 14233 / 1045, USD 0.0055239.
Outcome incomplete, normal_completion; validation MISSING_DRAFT. Privacy violations 0. Bound / verified / missing route legs 0 / 0 / 0 because no schedule exists. Travel time and longest walk are unknown.
Required anchors resolved none required. Anchor preservation is not applicable.
Category distribution {"entertainment": 10, "building": 2}. Geographic groups area:1 7, area:2 5.

Public shortlist

Centre Paris Anim’ Musidora; Centre Paris Anim' Bessie Smith (ex Reuilly); Maison des ensembles; Espace Louise Michel; La Manufacture 111; La Fab.; 2.13pm; L'aiguillage; Ateliers d’Artistes de Belleville; Galerie Keller; Ellia art gallery; L Galerie.

#### Model attempts

| Turn | HTTP | Tool | Input / output | Finish | Argument chars | Parse / schema / references |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 200 | update_planning_skeleton | 3860 / 625 | tool_calls | 1838 | valid / valid / all_in_initial_context |
| 2 | 200 | submit_planner_outcome | 5020 / 303 | tool_calls | 1049 | valid / not_checked / not_checked |
| 3 | 200 | text | 5353 / 117 | stop | — | none |

#### Unscheduled semantic proposals

| Intended date | Public place | Priority | Estimated minutes | Purpose |
| --- | --- | --- | --- | --- |
| 2027-07-10 | Centre Paris Anim’ Musidora | 2 | unknown | Explore a neighborhood arts centre with art and [private] links |
| 2027-07-10 | L'aiguillage | 2 | unknown | Visit an independent gallery for a focused art stop |
| 2027-07-10 | La Fab. | 2 | unknown | Add a gallery visit near the first-day cluster |
| 2027-07-11 | La Manufacture 111 | 2 | unknown | Visit an arts centre with art, culture and [private] descriptors |
| 2027-07-11 | Galerie Keller | 2 | unknown | Explore a wheelchair-accessible gallery in the second area |
| 2027-07-11 | Ellia art gallery | 2 | unknown | Add an independent gallery stop for art-focused browsing |

Proposed free time and unresolved needs

- 2027-07-10 · meal_open / midday / 60 min
- 2027-07-10 · flexible_exploration / afternoon / 60 min
- 2027-07-10 · Unfilled: Confirm opening hours and visit duration for P01, P08 and P06
- 2027-07-11 · meal_open / midday / 60 min
- 2027-07-11 · rest / afternoon / 45 min
- 2027-07-11 · Unfilled: Confirm opening hours and visit duration for P05, P10 and P11

No shortlist activity was scheduled. Omission reasons were not recorded for the uninstalled draft.
