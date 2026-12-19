# PA-05E · Planning duration provenance

## Decision

For discovery-enabled drafts, resolve a stored user duration first, then a trusted place duration, then a valid model recommendation, then a conservative category estimate. A stored duration is labeled `user_provided` for trip-store evidence and `place_fact` for other verified evidence. Protected commitments retain their own timing and conflict checks.

The category estimate is labeled `category_estimate` with high uncertainty. It is editable and recomputed during independent validation. It never enters the place evidence store. Missing fixed durations and ambiguous categories remain unresolved.

## Scope

Structured evidence can identify museums, art galleries, architecture exteriors, public landmarks, viewpoints, parks, historic neighborhoods, restaurants, cafes and public markets. A reliably identified large museum uses 120 minutes. Other reference values live in the duration resolver.

Fixed tours, cruises, performances, reservations, appointments and transport remain protected. Broad categories such as buildings, entertainment, catering and marketplaces do not establish a safe subtype. Conflicting types also remain unresolved.

The decision extends the existing optimizer and validator. It does not establish opening hours, prices, availability or verified visit lengths.

Waiting for published lengths prevents ordinary self-paced drafts. A universal default would also schedule unsupported or timed activities. Category estimates trade precision for a reviewable starting point. Reconsider the reference values when measured user edits or better structured evidence become available.
