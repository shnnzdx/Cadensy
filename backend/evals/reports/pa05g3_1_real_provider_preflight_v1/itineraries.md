# PA-05G.3.1 — End-to-End Offline Preflight Itineraries (Mocked Geoapify + DeepSeek)

> Strictly offline (`0` live LLM calls, `0` real provider HTTP calls, `$0.00` spent).
> Mocked provider HTTP payloads validate integration contracts, discovery funnel, routing, and safety—not live provider recall or latency.

## G31-A — Anchored Chicago (`incomplete` / `provisional_draft`)

- **HTTP calls:** geocoding=3, places=6, details=0, routing=4, deepseek=1 (total=14, blocked=0)
- **Discovery funnel:** raw=29 -> unique=9 -> eligible=6 -> shortlist=5
- **Routes:** bound=4, verified=4, missing=0, scheduled_travel_min=37

| Day | Time | Activity | Duration | Duration Source | Incoming Walk | Unknowns |
| --- | --- | --- | --- | --- | --- | --- |
| 2027-05-15 | 10:00-11:45 | Art Institute of Chicago | 105 min | model_estimate | first_stop | price, opening_hours |
| 2027-05-15 | 12:30-13:15 | Millennium Park | 45 min | model_estimate | 6 min walk (verified) | price |
| 2027-05-15 | 14:00-15:15 | The Rookery Building | 75 min | model_estimate | 14 min walk (verified) | price |
| 2027-05-16 | 10:00-11:30 | Chicago Architecture Center | 90 min | model_estimate | first_stop | price, opening_hours |
| 2027-05-16 | 12:15-13:30 | Chicago Cultural Center | 75 min | model_estimate | 8 min walk (verified) | price |
| 2027-05-16 | 14:15-15:00 | Chicago Riverwalk | 45 min | model_estimate | 9 min walk (verified) | price |

## G31-B — Open-ended Lisbon (`incomplete` / `provisional_draft`)

- **HTTP calls:** geocoding=1, places=4, details=0, routing=2, deepseek=1 (total=8, blocked=0)
- **Discovery funnel:** raw=12 -> unique=8 -> eligible=8 -> shortlist=6
- **Routes:** bound=2, verified=2, missing=0, scheduled_travel_min=8

| Day | Time | Activity | Duration | Duration Source | Incoming Walk | Unknowns |
| --- | --- | --- | --- | --- | --- | --- |
| 2027-06-12 | 10:00-11:15 | Alfama Historic Quarter | 75 min | model_estimate | first_stop | price |
| 2027-06-12 | 12:00-12:45 | Miradouro de Santa Luzia | 45 min | model_estimate | 3 min walk (verified) | price |
| 2027-06-13 | 10:00-11:00 | Tasca da Mouraria | 60 min | model_estimate | first_stop | price, opening_hours, dietary_tags |
| 2027-06-13 | 11:45-12:30 | Miradouro da Graca | 45 min | model_estimate | 5 min walk (verified) | price |

## G31-C — Open-ended Paris (Unseen City) (`completed` / `completed`)

- **HTTP calls:** geocoding=1, places=4, details=0, routing=4, deepseek=3 (total=12, blocked=0)
- **Discovery funnel:** raw=11 -> unique=7 -> eligible=7 -> shortlist=7
- **Routes:** bound=4, verified=4, missing=0, scheduled_travel_min=111

| Day | Time | Activity | Duration | Duration Source | Incoming Walk | Unknowns |
| --- | --- | --- | --- | --- | --- | --- |
| 2027-07-10 | 10:00-11:15 | Musee d'Orsay | 75 min | model_estimate | first_stop | price |
| 2027-07-10 | 12:00-13:15 | Sainte-Chapelle | 75 min | model_estimate | 24 min walk (verified) | price |
| 2027-07-10 | 14:00-15:15 | Musee de l'Orangerie | 75 min | model_estimate | 31 min walk (verified) | price |
| 2027-07-11 | 10:00-10:45 | Palais-Royal Colonnades | 45 min | model_estimate | first_stop | price |
| 2027-07-11 | 11:30-12:45 | Saint-Germain-des-Pres Galleries | 75 min | model_estimate | 18 min walk (verified) | price, dietary_tags |
| 2027-07-11 | 13:30-14:15 | Place des Vosges & Le Marais | 45 min | model_estimate | 38 min walk (verified) | price |
