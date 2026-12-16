"""Per-process PostgreSQL LISTEN fan-out for safe SSE invalidations."""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from threading import Event, Lock, Thread

import psycopg
from sqlalchemy.engine import make_url

from .notifications import REALTIME_CHANNEL
from .scopes import normalize_scopes


@dataclass(frozen=True)
class Invalidation:
    trip_id: str
    scopes: tuple[str, ...] = ("trip",)

    def __post_init__(self) -> None:
        object.__setattr__(self, "scopes", normalize_scopes(self.scopes))


class RealtimeHub:
    """Local, bounded scoped invalidations with a short same-Trip coalescing window."""

    def __init__(self) -> None:
        self._subscriptions: dict[str, set[asyncio.Queue[Invalidation]]] = {}
        self._pending: dict[str, Invalidation] = {}
        self._flush_handles: dict[str, asyncio.TimerHandle] = {}
        self._coalesce_seconds = 0.01

    async def subscribe(self, trip_id: str) -> asyncio.Queue[Invalidation]:
        queue: asyncio.Queue[Invalidation] = asyncio.Queue(maxsize=1)
        self._subscriptions.setdefault(trip_id, set()).add(queue)
        return queue

    async def unsubscribe(self, trip_id: str, queue: asyncio.Queue[Invalidation]) -> None:
        subscribers = self._subscriptions.get(trip_id)
        if subscribers is None:
            return
        subscribers.discard(queue)
        if not subscribers:
            self._subscriptions.pop(trip_id, None)
            self._pending.pop(trip_id, None)
            handle = self._flush_handles.pop(trip_id, None)
            if handle is not None:
                handle.cancel()

    async def publish(self, invalidation: Invalidation) -> None:
        if not self._subscriptions.get(invalidation.trip_id):
            return
        pending = self._pending.get(invalidation.trip_id)
        if pending is not None:
            scopes = normalize_scopes((*pending.scopes, *invalidation.scopes))
            invalidation = Invalidation(invalidation.trip_id, scopes)
        self._pending[invalidation.trip_id] = invalidation
        if invalidation.trip_id not in self._flush_handles:
            loop = asyncio.get_running_loop()
            self._flush_handles[invalidation.trip_id] = loop.call_later(
                self._coalesce_seconds, self._flush_trip, invalidation.trip_id
            )

    def _flush_trip(self, trip_id: str) -> None:
        self._flush_handles.pop(trip_id, None)
        invalidation = self._pending.pop(trip_id, None)
        if invalidation is None:
            return
        for queue in tuple(self._subscriptions.get(trip_id, ())):
            try:
                queue.put_nowait(invalidation)
            except asyncio.QueueFull:
                # Replace the one queued value with the safe union. This is
                # synchronous on the owning event loop, so get/merge/put cannot
                # interleave with a consumer between these operations.
                try:
                    pending = queue.get_nowait()
                except asyncio.QueueEmpty:
                    queue.put_nowait(invalidation)
                else:
                    merged = normalize_scopes((*pending.scopes, *invalidation.scopes))
                    queue.put_nowait(Invalidation(trip_id, merged))

    async def publish_all(self) -> None:
        for trip_id in tuple(self._subscriptions):
            await self.publish(Invalidation(trip_id))


def _psycopg_connection_string(sqlalchemy_url: str) -> str:
    url = make_url(sqlalchemy_url)
    if url.get_backend_name() != "postgresql":
        raise ValueError("Realtime collaboration requires PostgreSQL")
    return url.set(drivername="postgresql").render_as_string(hide_password=False)


class PostgresTripListener:
    """Exactly one LISTEN thread/connection per backend process, with reconnect invalidation."""

    def __init__(self, connection_string: str, hub: RealtimeHub, *, reconnect_delay: float = 0.5) -> None:
        self._connection_string = connection_string
        self._hub = hub
        self._reconnect_delay = reconnect_delay
        self._thread: Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stopping = Event()
        self._connection_lock = Lock()
        self._connection: psycopg.Connection | None = None
        self.connected = asyncio.Event()

    @classmethod
    def from_sqlalchemy_url(cls, sqlalchemy_url: str, hub: RealtimeHub) -> "PostgresTripListener":
        return cls(_psycopg_connection_string(sqlalchemy_url), hub)

    async def start(self) -> None:
        if self._thread is None:
            self._loop = asyncio.get_running_loop()
            self._stopping.clear()
            self._thread = Thread(
                target=self._run,
                name="cadensy-pg-realtime-listener",
                daemon=True,
            )
            self._thread.start()

    async def stop(self) -> None:
        thread, self._thread = self._thread, None
        self._stopping.set()
        with self._connection_lock:
            if self._connection is not None:
                self._connection.close()
        self.connected.clear()
        if thread is None:
            return
        await asyncio.to_thread(thread.join, 2)

    def _run(self) -> None:
        reconnected = False
        while not self._stopping.is_set():
            try:
                with psycopg.connect(self._connection_string, autocommit=True) as connection:
                    with self._connection_lock:
                        self._connection = connection
                    connection.execute(f"LISTEN {REALTIME_CHANNEL}")
                    self._call_loop(self.connected.set)
                    if reconnected:
                        self._call_loop(self._create_publish_all_task)
                    reconnected = True
                    while not self._stopping.is_set():
                        for notification in connection.notifies(timeout=0.25, stop_after=1):
                            invalidation = self._parse(notification.payload)
                            if invalidation is None:
                                # The payload cannot identify a Trip safely;
                                # recover every live subscriber broadly.
                                self._call_loop(self._create_publish_all_task)
                            else:
                                self._call_loop(self._create_publish_task, invalidation)
            except Exception:
                # Publish the disconnected phase before the backoff. If the
                # database accepts a reconnect quickly, clearing only after
                # the delay can make the state transition unobservable on the
                # event loop when clear/set callbacks run in one loop turn.
                self._call_loop(self.connected.clear)
                self._stopping.wait(self._reconnect_delay)
            finally:
                with self._connection_lock:
                    self._connection = None
                self._call_loop(self.connected.clear)

    def _call_loop(self, callback, *args) -> None:
        if self._loop is not None and not self._loop.is_closed():
            self._loop.call_soon_threadsafe(callback, *args)

    def _create_publish_task(self, invalidation: Invalidation) -> None:
        asyncio.create_task(self._hub.publish(invalidation))

    def _create_publish_all_task(self) -> None:
        asyncio.create_task(self._hub.publish_all())

    @staticmethod
    def _parse(payload: str) -> Invalidation | None:
        try:
            decoded = json.loads(payload)
            trip_id = decoded["trip_id"]
            scopes = decoded.get("scopes", ("trip",))
        except (TypeError, ValueError, KeyError):
            return None
        if not isinstance(decoded, dict) or not isinstance(trip_id, str) or not trip_id:
            return None
        return Invalidation(trip_id=trip_id, scopes=normalize_scopes(scopes))
