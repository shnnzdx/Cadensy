"""Retention-only background scheduler for Durable Conversation purge.

Legacy decision round settlement and proposal expiration were retired in v0.4.0.
This module keeps only bounded, SKIP LOCKED conversation retention cleanup:
  - In-process hourly loop (disabled when ``DISABLE_SCHEDULER=1`` or when
    ``CADENSY_CONVERSATION_PURGE_ENABLED`` is not enabled).
  - Direct CLI entrypoint: ``python -m app.jobs.scheduler`` or
    ``python -m app.jobs.conversation_purge``.
"""

from __future__ import annotations

import asyncio
import logging
import os

from ..db.session import SessionLocal
from . import conversation_purge

log = logging.getLogger("tripsync.scheduler")

INTERVAL_SECONDS = int(os.getenv("CONVERSATION_PURGE_INTERVAL_SECONDS", "3600"))
_CONVERSATION_PURGE_GATE = "CADENSY_CONVERSATION_PURGE_ENABLED"
_TRUE_VALUES = {"1", "true", "yes", "on"}


def _conversation_purge_enabled() -> bool:
    return os.getenv(_CONVERSATION_PURGE_GATE, "0").strip().lower() in _TRUE_VALUES


def run_once() -> dict[str, dict[str, int]]:
    """Run one bounded conversation retention pass when enabled."""
    if not _conversation_purge_enabled():
        return {}
    with SessionLocal.begin() as db:
        counters = conversation_purge.run_once(db)
    if counters["expired"] or counters["purged"]:
        log.info(
            "Conversation retention pass: expired=%d purged=%d overdue=%d",
            counters["expired"],
            counters["purged"],
            counters["overdue"],
        )
    return {"conversation_purge": counters}


async def _loop() -> None:
    while True:
        try:
            await asyncio.to_thread(run_once)
        except Exception:
            log.exception("Conversation retention pass failed; retrying on next interval")
        await asyncio.sleep(INTERVAL_SECONDS)


def start(app) -> asyncio.Task:
    """Attach the retention-only loop to FastAPI lifespan."""
    task = asyncio.create_task(_loop())
    app.state.settle_task = task
    return task


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    print(run_once())
