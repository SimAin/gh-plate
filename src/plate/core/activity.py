"""The human-activity signal, shared by every domain that measures staleness.

Pure payload reading — no subprocess, no I/O. Lives in ``core`` because both
the PR and issue domains answer the same question ("when did a person last
move this?") off the same GraphQL shapes, and the boundary test forbids them
importing each other.

The one rule all of it serves: a bot never counts as a human move. Dependency
bumps, pre-commit autofixes and stale-bot nudges all bump ``updatedAt``, which
is why ``updatedAt`` is a poor staleness proxy.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from typing import Any

from plate.core.text import parse_timestamp


def connection_nodes(value: Any) -> list[dict[str, Any]]:
    """The node dicts of a GraphQL connection ({"nodes": [...]}) or plain list."""
    if isinstance(value, dict):
        value = value.get("nodes")
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def is_bot_actor(author: Any) -> bool:
    """Whether an ``author``/actor dict is a bot.

    Detection uses GitHub's own author type plus the two login conventions
    bots appear under (`app/name` from gh, `name[bot]` from the REST side),
    so Renovate, github-actions, pre-commit-ci etc. all get the same
    treatment Dependabot did — and a human named "dependabotfan" does not.
    """
    if not isinstance(author, dict):
        return False
    login = author.get("login")
    if not isinstance(login, str) or not login:
        return False
    return (
        author.get("__typename") == "Bot"
        or login.startswith("app/")
        or login.endswith("[bot]")
    )


def latest_human_event(candidates: Iterable[tuple[Any, Any]]) -> datetime | None:
    """The most recent timestamp among ``(timestamp, author)`` pairs, bots dropped.

    ``None`` when nothing human survives — no candidates at all, every author a
    bot, or every timestamp unparseable. The fallback is the caller's choice.
    An author of ``None`` counts as human: GitHub sends no user for an author
    it cannot resolve to an account, such as a commit email linked to none.
    """
    latest: datetime | None = None
    for timestamp, author in candidates:
        if is_bot_actor(author):
            continue
        moment = parse_timestamp(timestamp)
        if moment is None:
            continue
        if latest is None or moment > latest:
            latest = moment
    return latest
