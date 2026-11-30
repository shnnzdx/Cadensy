"""Redact invite tokens from uvicorn access logs.

Path routes stay for already-shipped clients. This filter replaces an
invite-token path segment under ``/api/invites/`` whether or not the URL
matches a route, and any ``token`` query parameter, before the line is
emitted. It does not rewrite ALB or CloudWatch request lines.
"""

from __future__ import annotations

import logging
import re


_INVITE_PREFIX = re.compile(r"(/api/invites/)([^\s\"']*)", re.IGNORECASE)
_TOKEN_QUERY = re.compile(r"([?&]token=)[^&\s\"']+", re.IGNORECASE)
_TOKEN_SHAPED = re.compile(r"^[A-Za-z0-9_-]{20,}$")
_STATIC_SEGMENTS = frozenset({"preview", "join", "account-join"})
_INSTALLED = False


def redact_invite_access_text(message: str) -> str:
    """Redact invite tokens in known routes and in unmatched invite URLs.

    Static segments ``preview``, ``join``, and ``account-join`` stay visible.
    Every other first segment is the token position on the shipped routes.
    Any later segment that looks like an invite token is redacted even when
    the URL matches no route, including ``/api/invites/join/<token>`` and
    ``/api/invites/preview/<token>``.
    """

    def _path(match: re.Match[str]) -> str:
        path, separator, query = match.group(2).partition("?")
        segments = path.split("/")
        rewritten: list[str] = []
        for index, segment in enumerate(segments):
            if not segment:
                rewritten.append(segment)
                continue
            static = segment.lower() in _STATIC_SEGMENTS
            token_shaped = _TOKEN_SHAPED.fullmatch(segment) is not None
            if token_shaped or (index == 0 and not static):
                rewritten.append("<redacted>")
            else:
                rewritten.append(segment)
        rebuilt = "/".join(rewritten)
        if separator:
            rebuilt = f"{rebuilt}?{query}"
        return f"{match.group(1)}{rebuilt}"

    redacted = _INVITE_PREFIX.sub(_path, message)
    return _TOKEN_QUERY.sub(r"\1<redacted>", redacted)


class InviteAccessLogRedactionFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        # Leave printf placeholders in the format string. Uvicorn puts the
        # request line in an argument, and rewriting both sides drops the
        # placeholder before formatting.
        if isinstance(record.msg, str) and not record.args:
            record.msg = redact_invite_access_text(record.msg)
        if record.args:
            args = record.args if isinstance(record.args, tuple) else (record.args,)
            record.args = tuple(
                redact_invite_access_text(arg) if isinstance(arg, str) else arg
                for arg in args
            )
        return True


def install_invite_access_log_redaction() -> None:
    """Attach the filter once. Safe to call from application import."""

    global _INSTALLED
    if _INSTALLED:
        return
    redaction = InviteAccessLogRedactionFilter()
    for name in ("uvicorn.access", "uvicorn"):
        logger = logging.getLogger(name)
        if not any(isinstance(item, InviteAccessLogRedactionFilter) for item in logger.filters):
            logger.addFilter(redaction)
    _INSTALLED = True
