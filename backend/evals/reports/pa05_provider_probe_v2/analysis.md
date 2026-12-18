# Provider Probe V2

The Owner authorized up to four Geoapify requests and confirmed KEY2 project quota. The probe ran once at code SHA `9010f7e980ce36ae8699739110db85447c056c9b`. It made four HTTP requests, zero LLM calls and no key rotations.

| Stage | Result | Observation |
| --- | --- | --- |
| Forward geocoding | PASS | Both public entities matched by name, city, street address, coordinates and amenity type. Each had one matching candidate. |
| Places discovery | PASS | One category, 500 m circle, limit 5. Five features returned. |
| Routing | PASS | KEY2 returned one route with positive distance and duration. |
| HTTP diagnostics | PASS | All four responses were HTTP 200. Times were 1,081, 952, 610 and 297 ms respectively. |
| Privacy regression | PASS | The authorized public fact template passed; the appended private value remained blocked. |

[HTTP and identity evidence](report.json) contains no request URLs, credentials or raw exception text. [Zero-paid evidence](zero_paid.json) records the guard checks and 55 passing targeted tests. MockTransport covers ConnectTimeout, ReadTimeout, WriteTimeout and PoolTimeout in sync and async clients. Timeout settings remain 12 seconds.

The alternative lookup demonstrates feasibility for these two entities. It does not establish why V1's named Places requests timed out. V2 used forward geocoding and a single-category spatial discovery request with a different query shape. The original timeout cause remains OPEN. The public fact guard accepts only exact templates derived from explicitly public requirements and continues to check protected constraints, credentials and identifiers. Other queries retain the normal guard.

No complete L01 run, provider responsibility change, model call, retry, merge or deployment occurred. Actual provider billing is unknown.
