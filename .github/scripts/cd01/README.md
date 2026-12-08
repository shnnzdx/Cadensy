# CD01 release tooling

Repository-level Python helpers invoked by GitHub Actions for task-definition preparation, migration/release evidence validation and infrastructure inventory. They are executable tooling, not application business logic or AWS documentation.

- `prepare_*.py`: ECS task-definition preparation and release profiles.
- `validate_*.py`: dispatch, release evidence and infrastructure checks.
- `collect_pr06b_production_inventory.py`: inventory collection.
- `fixtures/`: example recovery input.

See the [workflow inventory](../../workflows/README.md) and [AWS operator index](../../../AWS/README.md). Do not execute production operations from this directory without separate authorization. The container-side migration scripts in `backend/scripts/cd01/` are intentionally not relocated.

Older immutable commits contain the same host-side helpers at `scripts/cd01/`. Release jobs retain deterministic legacy-path compatibility after the existing immutable checkout/ancestry validation. Missing or ambiguous locations fail closed. Do not reuse a new source SHA merely because of this path-only relocation; release evidence and digests remain bound to the reviewed source.
