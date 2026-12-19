# PA-05G.3.6 evidence analysis

This is a review of the saved [summary](summary.json) and [itineraries](itineraries.md). The execution implementation is recorded in [live_started.json](live_started.json). No live results were regenerated for this analysis.

## Timing and validation

| City | First draft | End to end | After first draft | Unknown prices | Unknown hours findings |
| --- | --- | --- | --- | --- | --- |
| Chicago | 48.694 s | 53.286 s | 4.592 s | 7 | 3 |
| Lisbon | 19.464 s | 20.399 s | 0.935 s | 4 | 2 |
| Paris | 33.300 s | 34.238 s | 0.938 s | 6 | 4 |

All drafts are provisional. Chicago records REQUIRED_CONSTRAINT_REVIEW alongside three UNKNOWN_OPENING_HOURS findings. The public required budget ceiling is USD 240 per person. The saved progression records required_price_missing twice and all seven scheduled prices are unknown. The budget cannot be verified from the retained price evidence. The privacy projection collapses constraint and budget findings to REQUIRED_CONSTRAINT_REVIEW and removes constraint evaluations. The exact underlying code and any additional protected constraint findings cannot be recovered from this report. No budget violation is established. Lisbon and Paris record two and four unknown-hours findings respectively.

## Unsupported statements

These are model purposes or free-time notes. The route records verify only the scheduled incoming legs.

| City | Statement | Evidence limit |
| --- | --- | --- |
| Chicago | Iarca is free, 150 m from the Art Institute, and low cost | Price and distance to the Art Institute are unverified. The verified incoming leg is from the preceding stop. |
| Chicago | Pritzker is nearby; Grant Park links the museum to the lakefront; Crown Fountain is on the way back through the park | The recorded legs do not establish the claimed geographic relationships or return route. |
| Chicago | Lunch near the museum or riverfront | The unbooked notes have no verified venue or proximity. |
| Lisbon | Museu Miguel Bombarda is free | Price is unverified. This proposed activity was not scheduled. |
| Lisbon | Verso Coffee is in the neighborhood; open lunch near the miradouro | The note does not identify a verified lunch venue. The incoming walk does not establish the broader proximity claim. |
| Paris | La Fab. has a fee | Price is unverified. |
| Paris | Gallery cluster and lunch near the cluster | No lunch venue or cluster proximity was verified. The proposed Galerie Keller cluster statement was not scheduled. |

The Paris purpose for Ateliers d’Artistes explicitly asks for opening-hours confirmation. No opening hours are established by that statement. No model walking-time assertion is verified merely by the presence of a purpose. The recorded incoming walks are the route evidence.

## Gaps between scheduled activities

Minutes below use the displayed verified walk, rounded up to whole minutes. Each row is the next activity's start minus the previous activity's end, less the incoming walk. Overnight and time outside the first and last activities are excluded.

| Date | From → to | Gap | Walk | Remaining |
| --- | --- | --- | --- | --- |
| May 15 | Art Institute → Grant Park | 60 | 17 | 43 |
| May 15 | Grant Park → Millennium Park | 75 | 9 | 66 |
| May 15 | Millennium Park → Crown Fountain | 100 | 4 | 96 |
| May 16 | Chicago [private] Center → Iarca | 120 | 15 | 105 |
| May 16 | Iarca → Pritzker | 15 | 1 | 14 |
| June 12 | Miradouro → Verso Coffee | 45 | 18 | 27 |
| June 12 | Verso Coffee → Jardim do Caracol da Penha | 195 | 28 | 167 |
| July 10 | Centre Paris Anim’ Musidora → L’aiguillage | 300 | 15 | 285 |
| July 10 | L’aiguillage → La Fab. | 15 | 7 | 8 |
| July 11 | Ateliers d’Artistes de Belleville → Espace Louise Michel | 165 | 15 | 150 |
| July 11 | Espace Louise Michel → Ellia art gallery | 90 | 37 | 53 |

Free-time notes have labels and durations without exact boundaries. The lower bound below subtracts all recorded free minutes once from the daily sum of remaining gaps, floored at zero. This can over-credit notes outside the inter-activity interval. The upper bound assumes none overlap. Neither bound allocates free time to a particular gap.

| Date | After travel | Recorded free minutes | Unexplained range |
| --- | --- | --- | --- |
| May 15 | 205 | 180 | 25–205 |
| May 16 | 119 | 150 | 0–119 |
| June 12 | 194 | 165 | 29–194 |
| June 13 | 0 | 150 | 0 |
| July 10 | 293 | 105 | 188–293 |
| July 11 | 203 | 90 | 113–203 |

July 10 and 11 retain substantial unexplained time even under the most generous free-time allocation. Exact gap attribution requires time-bounded free notes. No scheduling objective was changed.
