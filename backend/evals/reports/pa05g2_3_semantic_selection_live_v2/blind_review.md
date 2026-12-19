# PA-05G.2.3 — Blind Owner Itinerary Review (X vs Y)

_Arm labels are omitted from this view. Answer mapping is stored separately in `summary.json` under `blind_mapping`._

## G23-A — Anchored Chicago

### G23-A — Option X

| Date | Start | End | Activity | Role | Duration | Source | Uncertainty | Route | Unknowns |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2027-05-15 | 09:00 | 10:30 | Millennium Park | optional | 90 min | model_estimate | medium | first_stop | none |
| 2027-05-15 | 12:45 | 14:15 | Art Institute of Chicago | required | 90 min | model_estimate | medium | none | price |
| 2027-05-16 | 09:00 | 10:30 | Chicago Architecture Center | required | 90 min | model_estimate | medium | first_stop | price |
| 2027-05-16 | 13:45 | 15:15 | Chicago Riverwalk Promenade | optional | 90 min | model_estimate | medium | none | none |
| 2027-05-16 | 15:25 | 16:55 | Museum of Contemporary Art Chicago | optional | 90 min | model_estimate | medium | none | none |

### G23-A — Option Y

| Date | Start | End | Activity | Role | Duration | Source | Uncertainty | Route | Unknowns |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2027-05-15 | 10:00 | 12:30 | Art Institute of Chicago | required | 150 min | model_estimate | medium | first_stop | price |
| 2027-05-15 | 13:00 | 13:45 | Revival Food Hall | optional | 45 min | model_estimate | high | none | dietary_tags |
| 2027-05-15 | 14:10 | 14:55 | Millennium Park | optional | 45 min | model_estimate | medium | none | none |
| 2027-05-15 | 15:30 | 15:55 | Marquette Building Lobby | optional | 25 min | model_estimate | high | none | none |
| 2027-05-16 | 10:00 | 11:30 | Chicago Architecture Center | required | 90 min | model_estimate | medium | first_stop | price |
| 2027-05-16 | 12:00 | 13:00 | Chicago Riverwalk Promenade | optional | 60 min | model_estimate | medium | none | none |
| 2027-05-16 | 14:30 | 15:45 | Museum of Contemporary Art Chicago | optional | 75 min | model_estimate | high | none | none |

## G23-B — Open-ended Lisbon

### G23-B — Option X

| Date | Start | End | Activity | Role | Duration | Source | Uncertainty | Route | Unknowns |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2027-06-12 | 09:30 | 11:30 | Alfama Historic Lanes & Viewpoints | optional | 120 min | model_estimate | medium | first_stop | opening_hours |
| 2027-06-12 | 12:00 | 12:30 | Miradouro de Santa Luzia | optional | 30 min | model_estimate | medium | none | opening_hours |
| 2027-06-12 | 13:00 | 14:15 | Mouraria Traditional Tasca Corner | optional | 75 min | model_estimate | high | none | dietary_tags |
| 2027-06-12 | 17:00 | 17:40 | Miradouro da Graca | optional | 40 min | model_estimate | medium | none | opening_hours |
| 2027-06-13 | 11:00 | 12:40 | Principe Real Petiscos & Pastry Walk | optional | 100 min | model_estimate | high | first_stop | dietary_tags |
| 2027-06-13 | 13:00 | 14:10 | Time Out Market Lisboa | optional | 70 min | model_estimate | high | none | price, dietary_tags |
| 2027-06-13 | 15:30 | 17:20 | LX Factory Creative Courtyard | optional | 110 min | model_estimate | medium | none | price |

### G23-B — Option Y

| Date | Start | End | Activity | Role | Duration | Source | Uncertainty | Route | Unknowns |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2027-06-12 | 09:00 | 10:30 | Miradouro de Santa Luzia | optional | 90 min | model_estimate | medium | first_stop | opening_hours |
| 2027-06-12 | 12:00 | 13:30 | Mouraria Traditional Tasca Corner | optional | 90 min | model_estimate | medium | none | dietary_tags |
| 2027-06-13 | 09:00 | 10:30 | Alfama Historic Lanes & Viewpoints | optional | 90 min | model_estimate | medium | first_stop | opening_hours |
| 2027-06-13 | 11:00 | 12:30 | Principe Real Petiscos & Pastry Walk | optional | 90 min | model_estimate | medium | none | dietary_tags |

## G23-C — Lisbon Counterfactual Profile A (Architecture/History/Art)

### G23-C — Option X

| Date | Start | End | Activity | Role | Duration | Source | Uncertainty | Route | Unknowns |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2027-06-12 | 09:00 | 10:30 | Baixa Pombaline Architecture Walk | optional | 90 min | model_estimate | medium | first_stop | opening_hours |
| 2027-06-12 | 12:00 | 13:30 | Mouraria Traditional Tasca Corner | optional | 90 min | model_estimate | medium | none | dietary_tags |
| 2027-06-13 | 10:00 | 11:30 | Carmo Archaeological Convent | optional | 90 min | model_estimate | medium | first_stop | none |
| 2027-06-13 | 13:45 | 15:15 | Miradouro de Santa Luzia | optional | 90 min | model_estimate | medium | none | opening_hours |

### G23-C — Option Y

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

## G23-D — Lisbon Counterfactual Profile B (Local Food/Photography/Neighborhoods)

### G23-D — Option X

| Date | Start | End | Activity | Role | Duration | Source | Uncertainty | Route | Unknowns |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2027-06-12 | 09:30 | 11:30 | Alfama Historic Lanes & Viewpoints | optional | 120 min | model_estimate | medium | first_stop | opening_hours |
| 2027-06-12 | 12:00 | 12:30 | Miradouro de Santa Luzia | optional | 30 min | model_estimate | medium | none | opening_hours |
| 2027-06-12 | 13:00 | 14:15 | Mouraria Traditional Tasca Corner | optional | 75 min | model_estimate | high | none | dietary_tags |
| 2027-06-12 | 17:30 | 18:15 | Miradouro da Graca | optional | 45 min | model_estimate | medium | none | opening_hours |
| 2027-06-13 | 10:00 | 11:15 | Baixa Pombaline Architecture Walk | optional | 75 min | model_estimate | medium | first_stop | opening_hours |
| 2027-06-13 | 11:30 | 12:30 | Carmo Archaeological Convent | optional | 60 min | model_estimate | medium | none | none |
| 2027-06-13 | 15:30 | 17:00 | Principe Real Petiscos & Pastry Walk | optional | 90 min | model_estimate | high | none | dietary_tags |

### G23-D — Option Y

| Date | Start | End | Activity | Role | Duration | Source | Uncertainty | Route | Unknowns |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2027-06-12 | 09:00 | 10:30 | Baixa Pombaline Architecture Walk | optional | 90 min | model_estimate | medium | first_stop | opening_hours |
| 2027-06-12 | 12:00 | 13:30 | Mouraria Traditional Tasca Corner | optional | 90 min | model_estimate | medium | none | dietary_tags |
| 2027-06-13 | 09:00 | 10:30 | Miradouro de Santa Luzia | optional | 90 min | model_estimate | medium | first_stop | opening_hours |
| 2027-06-13 | 13:15 | 14:45 | Carmo Archaeological Convent | optional | 90 min | model_estimate | medium | none | none |
