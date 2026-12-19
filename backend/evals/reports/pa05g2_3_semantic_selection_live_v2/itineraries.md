# PA-05G.2.3 — Actual Arm B vs Real Arm C Itineraries

## G23-A — Anchored Chicago

### G23-A — Arm B (Deterministic Baseline)

| Date | Start | End | Activity | Role | Duration | Source | Uncertainty | Route | Unknowns |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2027-05-15 | 09:00 | 10:30 | Millennium Park | optional | 90 min | model_estimate | medium | first_stop | none |
| 2027-05-15 | 12:45 | 14:15 | Art Institute of Chicago | required | 90 min | model_estimate | medium | none | price |
| 2027-05-16 | 09:00 | 10:30 | Chicago Architecture Center | required | 90 min | model_estimate | medium | first_stop | price |
| 2027-05-16 | 13:45 | 15:15 | Chicago Riverwalk Promenade | optional | 90 min | model_estimate | medium | none | none |
| 2027-05-16 | 15:25 | 16:55 | Museum of Contemporary Art Chicago | optional | 90 min | model_estimate | medium | none | none |

### G23-A — Arm C (Real deepseek-flash)

| Date | Start | End | Activity | Role | Duration | Source | Uncertainty | Route | Unknowns |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2027-05-15 | 10:00 | 12:30 | Art Institute of Chicago | required | 150 min | model_estimate | medium | first_stop | price |
| 2027-05-15 | 13:00 | 13:45 | Revival Food Hall | optional | 45 min | model_estimate | high | none | dietary_tags |
| 2027-05-15 | 14:10 | 14:55 | Millennium Park | optional | 45 min | model_estimate | medium | none | none |
| 2027-05-15 | 15:30 | 15:55 | Marquette Building Lobby | optional | 25 min | model_estimate | high | none | none |
| 2027-05-16 | 10:00 | 11:30 | Chicago Architecture Center | required | 90 min | model_estimate | medium | first_stop | price |
| 2027-05-16 | 12:00 | 13:00 | Chicago Riverwalk Promenade | optional | 60 min | model_estimate | medium | none | none |
| 2027-05-16 | 14:30 | 15:45 | Museum of Contemporary Art Chicago | optional | 75 min | model_estimate | high | none | none |

**Internal semantic proposal themes & purposes (sanitized; distinct from traveler-visible projection):**
- `2027-05-15` — Theme: *Art Institute deep dive with Loop [private] and [private] nearby*; Unfilled slots: ['Mid-afternoon rest/coffee break back at the hotel area', 'Evening dinner — open choice, no venue booked']
  - `chi:art_institute` (p3, est=150m/medium): Required anchor: self-paced museum visit covering the collection highlights, with [private]-friendly galleries
  - `chi:millennium_park` (p2, est=45m/medium): Short outdoor [private] and public-art walk right beside the museum, easy to trim if energy is low
  - `chi:marquette_building` (p1, est=25m/high): Quick landmark [private] stop in the Loop to see historic lobby detail
  - `chi:revival_food_hall` (p2, est=45m/high): Local-food lunch option near the museum; flexible timing and vendor choice
- `2027-05-16` — Theme: *Chicago [private] Center, riverfront [private], and [private] along the water*; Unfilled slots: ['Lunch near the riverfront — open choice, no venue booked', 'Late-afternoon open time before departure']
  - `chi:arch_center` (p3, est=90m/medium): Required anchor: self-paced [private] Center exhibits and scale model to ground the city's building history
  - `chi:chicago_riverwalk` (p2, est=60m/medium): Waterfront [private] and [private] walk directly beside the Center, paced loosely
  - `chi:mca_museum` (p1, est=75m/high): Optional contemporary art and [private] stop if the group wants a second museum; can be dropped for a slower afternoon
  - `chi:river_cruise_fixed` (p1, est=Nonem/None): Optional [private] river cruise; fixed-length tour with unverified duration and price, so held as a flexible alternative rather than a scheduled commitment

## G23-B — Open-ended Lisbon

### G23-B — Arm B (Deterministic Baseline)

| Date | Start | End | Activity | Role | Duration | Source | Uncertainty | Route | Unknowns |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2027-06-12 | 09:00 | 10:30 | Miradouro de Santa Luzia | optional | 90 min | model_estimate | medium | first_stop | opening_hours |
| 2027-06-12 | 12:00 | 13:30 | Mouraria Traditional Tasca Corner | optional | 90 min | model_estimate | medium | none | dietary_tags |
| 2027-06-13 | 09:00 | 10:30 | Alfama Historic Lanes & Viewpoints | optional | 90 min | model_estimate | medium | first_stop | opening_hours |
| 2027-06-13 | 11:00 | 12:30 | Principe Real Petiscos & Pastry Walk | optional | 90 min | model_estimate | medium | none | dietary_tags |

### G23-B — Arm C (Real deepseek-flash)

| Date | Start | End | Activity | Role | Duration | Source | Uncertainty | Route | Unknowns |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2027-06-12 | 09:30 | 11:30 | Alfama Historic Lanes & Viewpoints | optional | 120 min | model_estimate | medium | first_stop | opening_hours |
| 2027-06-12 | 12:00 | 12:30 | Miradouro de Santa Luzia | optional | 30 min | model_estimate | medium | none | opening_hours |
| 2027-06-12 | 13:00 | 14:15 | Mouraria Traditional Tasca Corner | optional | 75 min | model_estimate | high | none | dietary_tags |
| 2027-06-12 | 17:00 | 17:40 | Miradouro da Graca | optional | 40 min | model_estimate | medium | none | opening_hours |
| 2027-06-13 | 11:00 | 12:40 | Principe Real Petiscos & Pastry Walk | optional | 100 min | model_estimate | high | first_stop | dietary_tags |
| 2027-06-13 | 13:00 | 14:10 | Time Out Market Lisboa | optional | 70 min | model_estimate | high | none | price, dietary_tags |
| 2027-06-13 | 15:30 | 17:20 | LX Factory Creative Courtyard | optional | 110 min | model_estimate | medium | none | price |

**Internal semantic proposal themes & purposes (sanitized; distinct from traveler-visible projection):**
- `2027-06-12` — Theme: *Alfama & Mouraria: historic lanes, viewpoints and a traditional tasca*; Unfilled slots: ['Mid-afternoon rest / cafe break back at the accommodation (no venue booked)', 'Evening dinner left open — relaxed, unplanned choice near the stay']
  - `lis:alfama_lanes` (p3, est=120m/medium): Slow self-guided wander through Alfama's historic lanes for [private] and neighborhood atmosphere
  - `lis:miradouro_santa_luzia` (p2, est=30m/medium): Short [private] stop at a classic Alfama viewpoint terrace
  - `lis:mouraria_tasca` (p3, est=75m/high): Relaxed local-food lunch at a traditional tasca near the historic lanes
  - `lis:miradouro_graca` (p1, est=40m/medium): Late-afternoon viewpoint for photos over the city, close to the day's other stops
- `2027-06-13` — Theme: *Principe Real tastes and a creative courtyard afternoon*; Unfilled slots: ['Slow morning start before the first stop (no venue booked)', 'Evening left open for a relaxed final dinner']
  - `lis:principe_real_food` (p3, est=100m/high): Petiscos and pastry grazing walk through Principe Real for [private] and [private]
  - `lis:timeout_market` (p2, est=70m/high): Flexible market lunch with many local-food stalls to choose from
  - `lis:lx_factory` (p2, est=110m/medium): Unhurried afternoon in the creative courtyard — [private], art and coffee; the day's only longer transfer

## G23-C — Lisbon Counterfactual Profile A (Architecture/History/Art)

### G23-C — Arm B (Deterministic Baseline)

| Date | Start | End | Activity | Role | Duration | Source | Uncertainty | Route | Unknowns |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2027-06-12 | 09:00 | 10:30 | Baixa Pombaline Architecture Walk | optional | 90 min | model_estimate | medium | first_stop | opening_hours |
| 2027-06-12 | 12:00 | 13:30 | Mouraria Traditional Tasca Corner | optional | 90 min | model_estimate | medium | none | dietary_tags |
| 2027-06-13 | 10:00 | 11:30 | Carmo Archaeological Convent | optional | 90 min | model_estimate | medium | first_stop | none |
| 2027-06-13 | 13:45 | 15:15 | Miradouro de Santa Luzia | optional | 90 min | model_estimate | medium | none | opening_hours |

### G23-C — Arm C (Real deepseek-flash)

| Date | Start | End | Activity | Role | Duration | Source | Uncertainty | Route | Unknowns |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2027-06-12 | 10:00 | 11:15 | Carmo Archaeological Convent | optional | 75 min | model_estimate | medium | first_stop | none |
| 2027-06-12 | 12:00 | 13:00 | Baixa Pombaline Architecture Walk | optional | 60 min | model_estimate | medium | none | opening_hours |
| 2027-06-12 | 15:00 | 16:45 | Alfama Historic Lanes & Viewpoints | optional | 105 min | model_estimate | high | none | opening_hours |
| 2027-06-12 | 17:30 | 18:00 | Miradouro de Santa Luzia | optional | 30 min | model_estimate | medium | none | opening_hours |
| 2027-06-12 | 18:40 | 19:55 | Mouraria Traditional Tasca Corner | optional | 75 min | model_estimate | high | none | dietary_tags |
| 2027-06-13 | 10:00 | 11:30 | National Tile Museum | optional | 90 min | model_estimate | medium | first_stop | price |
| 2027-06-13 | 14:00 | 15:40 | Calouste Gulbenkian Museum | optional | 100 min | model_estimate | medium | none | none |
| 2027-06-13 | 17:00 | 18:00 | LX Factory Creative Courtyard | optional | 60 min | model_estimate | high | none | price |
| 2027-06-13 | 18:40 | 19:55 | Time Out Market Lisboa | optional | 75 min | model_estimate | high | none | price, dietary_tags |

**Internal semantic proposal themes & purposes (sanitized; distinct from traveler-visible projection):**
- `2027-06-12` — Theme: *Historic core: Carmo convent ruins, Pombaline Baixa and Alfama lanes at an unhurried pace*; Unfilled slots: ['Midday lunch break near Baixa — venue not chosen, keep ~60 min open', 'Late-afternoon rest / hotel return before dinner']
  - `lis:carmo_convent` (p3, est=75m/medium): Morning anchor for [private], [private] and art: Gothic convent ruins and archaeological collection, taken slowly
  - `lis:baixa_pombaline` (p2, est=60m/medium): Self-guided [private] walk through the rebuilt Pombaline grid, reading facades and squares at a relaxed pace
  - `lis:alfama_lanes` (p3, est=105m/high): Afternoon wandering of the medieval Alfama street pattern and viewpoints; opening hours unverified so keep it flexible
  - `lis:miradouro_santa_luzia` (p2, est=30m/medium): Short terrace stop over Alfama rooftops for photography and a breather between lanes
  - `lis:mouraria_tasca` (p1, est=75m/high): Casual local-food tasca stop in the old neighborhood; dietary support unverified, so treat as a soft option
- `2027-06-13` — Theme: *Art and azulejo day: tile heritage, a museum collection, and a slow creative neighborhood*; Unfilled slots: ['Midday lunch and rest window between the two museums — venue not chosen', 'Buffer time for travel between area:5 and area:3']
  - `lis:tile_museum` (p3, est=90m/medium): Morning focus on azulejo art and [private] in a self-paced museum visit; ticket price unverified
  - `lis:gulbenkian_museum` (p3, est=100m/medium): Afternoon art and [private] collection in a calm garden setting, paced for a relaxed day
  - `lis:lx_factory` (p1, est=60m/high): Optional late-afternoon creative courtyard for art, photography and a drink; drop if energy is low
  - `lis:timeout_market` (p1, est=75m/high): Flexible food-hall dinner option with varied stalls; prices and dietary support unverified

## G23-D — Lisbon Counterfactual Profile B (Local Food/Photography/Neighborhoods)

### G23-D — Arm B (Deterministic Baseline)

| Date | Start | End | Activity | Role | Duration | Source | Uncertainty | Route | Unknowns |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2027-06-12 | 09:00 | 10:30 | Baixa Pombaline Architecture Walk | optional | 90 min | model_estimate | medium | first_stop | opening_hours |
| 2027-06-12 | 12:00 | 13:30 | Mouraria Traditional Tasca Corner | optional | 90 min | model_estimate | medium | none | dietary_tags |
| 2027-06-13 | 09:00 | 10:30 | Miradouro de Santa Luzia | optional | 90 min | model_estimate | medium | first_stop | opening_hours |
| 2027-06-13 | 13:15 | 14:45 | Carmo Archaeological Convent | optional | 90 min | model_estimate | medium | none | none |

### G23-D — Arm C (Real deepseek-flash)

| Date | Start | End | Activity | Role | Duration | Source | Uncertainty | Route | Unknowns |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2027-06-12 | 09:30 | 11:30 | Alfama Historic Lanes & Viewpoints | optional | 120 min | model_estimate | medium | first_stop | opening_hours |
| 2027-06-12 | 12:00 | 12:30 | Miradouro de Santa Luzia | optional | 30 min | model_estimate | medium | none | opening_hours |
| 2027-06-12 | 13:00 | 14:15 | Mouraria Traditional Tasca Corner | optional | 75 min | model_estimate | high | none | dietary_tags |
| 2027-06-12 | 17:30 | 18:15 | Miradouro da Graca | optional | 45 min | model_estimate | medium | none | opening_hours |
| 2027-06-13 | 10:00 | 11:15 | Baixa Pombaline Architecture Walk | optional | 75 min | model_estimate | medium | first_stop | opening_hours |
| 2027-06-13 | 11:30 | 12:30 | Carmo Archaeological Convent | optional | 60 min | model_estimate | medium | none | none |
| 2027-06-13 | 15:30 | 17:00 | Principe Real Petiscos & Pastry Walk | optional | 90 min | model_estimate | high | none | dietary_tags |

**Internal semantic proposal themes & purposes (sanitized; distinct from traveler-visible projection):**
- `2027-06-12` — Theme: *Alfama & the historic hill: lanes, viewpoints and a traditional tasca*; Unfilled slots: ['Mid-afternoon rest / cafe break back at the accommodation (no venue booked)', 'Evening dinner kept open — choose on the day near the hotel']
  - `lis:alfama_lanes` (p3, est=120m/medium): Slow self-guided wander through Alfama's lanes for [private] and neighborhood atmosphere
  - `lis:miradouro_santa_luzia` (p2, est=30m/medium): [private] stop at a classic tiled viewpoint terrace
  - `lis:mouraria_tasca` (p3, est=75m/high): Local-food lunch at a traditional tasca corner near Mouraria
  - `lis:miradouro_graca` (p2, est=45m/medium): Late-afternoon viewpoint for golden-hour [private] over the city
- `2027-06-13` — Theme: *Baixa & Chiado architecture, then a relaxed Principe Real food wander*; Unfilled slots: ['Lunch kept open between Chiado and Principe Real (no venue booked)', 'Late-afternoon rest / free time before departure']
  - `lis:baixa_pombaline` (p2, est=75m/medium): Self-paced architecture walk through the Baixa Pombaline grid
  - `lis:carmo_convent` (p2, est=60m/medium): Visit the Carmo convent ruins for history and architecture interest
  - `lis:principe_real_food` (p3, est=90m/high): Afternoon petiscos and pastry wander in Principe Real for [private] and [private]
