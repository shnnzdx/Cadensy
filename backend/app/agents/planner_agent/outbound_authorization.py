"""Recheck detached product facts before each external operation."""

from contextvars import ContextVar

from .group_alternatives import _brief_state

current_provider_authorization = ContextVar("planner_provider_authorization", default=None)


def provider_request_hook(request):
    guard = current_provider_authorization.get()
    if guard is not None:
        guard.check()


async def async_provider_request_hook(request):
    guard = current_provider_authorization.get()
    if guard is not None:
        await guard.acheck()


class PlannerInputChangedError(RuntimeError):
    """The run's authorized input is no longer current."""


class OutboundAuthorization:
    def __init__(self, reader, workspace, lifecycle):
        self.reader, self.workspace, self.lifecycle = reader, workspace, lifecycle
        self.expected = _brief_state(workspace.brief)

    def check(self):
        self.lifecycle.check_active()
        try:
            current = self.reader.read_trip_brief(trip_id=self.workspace.trip_id,
                actor_membership_id=self.workspace.actor_membership_id)
            valid = _brief_state(current) == self.expected
        except Exception:
            valid = False
        if not valid:
            self.workspace.snapshot_stale = True
            raise PlannerInputChangedError("Planning authorization changed.")

    async def acheck(self):
        await self.lifecycle.run_sync_db(self.check)

    def protect(self, provider):
        return _AuthorizedProvider(provider, self) if provider is not None else None


class _AuthorizedProvider:
    """Keep provider interfaces intact and check immediately before dispatch."""

    _methods = frozenset({"lookup_exact", "alookup_exact", "search_places", "asearch_places",
        "get_place_details", "aget_place_details", "get_route", "aget_route",
        "search", "asearch", "extract", "aextract"})

    def __init__(self, provider, authorization):
        self._provider, self._authorization = provider, authorization

    def __getattr__(self, name):
        value = getattr(self._provider, name)
        if name not in self._methods or not callable(value):
            return value
        if name.startswith("a"):
            async def invoke_async(*args, **kwargs):
                await self._authorization.acheck()
                token = current_provider_authorization.set(self._authorization)
                try:
                    return await value(*args, **kwargs)
                finally:
                    current_provider_authorization.reset(token)
            return invoke_async
        def invoke(*args, **kwargs):
            self._authorization.check()
            token = current_provider_authorization.set(self._authorization)
            try:
                return value(*args, **kwargs)
            finally:
                current_provider_authorization.reset(token)
        return invoke
