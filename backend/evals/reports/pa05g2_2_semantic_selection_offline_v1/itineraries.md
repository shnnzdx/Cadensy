# PA-05G.2.2 Arm B vs Scripted Arm C Itineraries

### Case 1 (Chicago) — Arm B Deterministic (DraftProgression)

| Day | Theme | Time | Activity | Role | Duration | Source | Uncertainty | Unknowns |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2027-05-15 | — | 09:00 | Millennium Park | optional | 90 min | model_estimate | medium | none |
| 2027-05-15 | — | 12:45 | Art Institute of Chicago | required | 90 min | model_estimate | medium | price |
| 2027-05-16 | — | 09:00 | Chicago Architecture Center | required | 90 min | model_estimate | medium | price |
| 2027-05-16 | — | 13:45 | Chicago Riverwalk Promenade | optional | 90 min | model_estimate | medium | none |
| 2027-05-16 | — | 15:25 | Museum of Contemporary Art Chicago | optional | 90 min | model_estimate | medium | none |

### Case 1 (Chicago) — Scripted Arm C Semantic Runtime

| Day | Theme | Time | Activity | Role | Duration | Source | Uncertainty | Unknowns |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2027-05-15 | — | 09:00 | Millennium Park | optional | 75 min | model_estimate | low | none |
| 2027-05-15 | — | 12:15 | Art Institute of Chicago | required | 150 min | model_estimate | medium | price |
| 2027-05-16 | — | 09:00 | Chicago Architecture Center | required | 120 min | model_estimate | medium | price |
| 2027-05-16 | — | 14:00 | Chicago Riverwalk Promenade | optional | 60 min | model_estimate | low | none |

### Case 2 (Lisbon) — Arm B Deterministic (DraftProgression)

| Day | Theme | Time | Activity | Role | Duration | Source | Uncertainty | Unknowns |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2027-06-12 | — | 09:00 | Miradouro de Santa Luzia | optional | 90 min | model_estimate | medium | opening_hours |
| 2027-06-12 | — | 12:00 | Mouraria Traditional Tasca Corner | optional | 90 min | model_estimate | medium | dietary_tags |
| 2027-06-13 | — | 09:00 | Alfama Historic Lanes & Viewpoints | optional | 90 min | model_estimate | medium | opening_hours |
| 2027-06-13 | — | 11:00 | Principe Real Petiscos & Pastry Walk | optional | 90 min | model_estimate | medium | dietary_tags |

### Case 2 (Lisbon) — Scripted Arm C Semantic Runtime

| Day | Theme | Time | Activity | Role | Duration | Source | Uncertainty | Unknowns |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2027-06-12 | — | 09:00 | Alfama Historic Lanes & Viewpoints | optional | 105 min | model_estimate | medium | opening_hours |
| 2027-06-12 | — | 14:15 | Miradouro de Santa Luzia | optional | 45 min | model_estimate | low | opening_hours |
| 2027-06-13 | — | 11:00 | Principe Real Petiscos & Pastry Walk | optional | 90 min | model_estimate | medium | dietary_tags |
| 2027-06-13 | — | 14:00 | LX Factory Creative Courtyard | optional | 120 min | model_estimate | medium | price |
