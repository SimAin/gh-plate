"""Tests for plate.core.activity — the shared human-activity signal."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from plate.core.activity import connection_nodes, is_bot_actor, latest_human_event

HUMAN = {"login": "alice", "__typename": "User"}


def test_connection_nodes_reads_a_connection_or_a_plain_list() -> None:
    node = {"a": 1}
    assert connection_nodes({"nodes": [node, "junk", None]}) == [node]
    assert connection_nodes([node, 3]) == [node]


@pytest.mark.parametrize("value", [None, "nodes", {}, {"nodes": None}, 7])
def test_connection_nodes_tolerates_any_other_shape(value: object) -> None:
    assert connection_nodes(value) == []


@pytest.mark.parametrize(
    "author",
    [
        {"login": "renovate", "__typename": "Bot"},
        {"login": "dependabot[bot]"},
        {"login": "app/github-actions"},
    ],
)
def test_is_bot_actor_recognises_every_bot_convention(author: dict) -> None:
    assert is_bot_actor(author) is True


@pytest.mark.parametrize(
    "author",
    [HUMAN, {"login": "dependabotfan"}, {"login": ""}, {}, None, "app/x"],
)
def test_is_bot_actor_rejects_humans_and_junk(author: object) -> None:
    assert is_bot_actor(author) is False


def test_latest_human_event_takes_the_newest_human_and_skips_later_bots() -> None:
    events = [
        ("2026-06-01T00:00:00Z", HUMAN),
        ("2026-06-10T00:00:00Z", HUMAN),
        ("2026-06-20T00:00:00Z", {"login": "ci[bot]"}),
    ]
    assert latest_human_event(events) == datetime(2026, 6, 10, tzinfo=UTC)


def test_latest_human_event_counts_an_unknown_author_as_human() -> None:
    # An author GitHub cannot resolve to an account (a commit email linked to
    # none) arrives as None. The PR view counts those as people; the issue view
    # must agree, or the same commit would move one view and not the other.
    assert latest_human_event([("2026-06-01T00:00:00Z", None)]) == datetime(
        2026, 6, 1, tzinfo=UTC
    )


@pytest.mark.parametrize(
    "events",
    [
        [],
        [("2026-06-01T00:00:00Z", {"login": "ci[bot]"})],
        [(None, HUMAN), ("not a date", HUMAN), ("", HUMAN)],
    ],
)
def test_latest_human_event_is_none_when_nothing_human_survives(
    events: list[tuple[object, object]],
) -> None:
    assert latest_human_event(events) is None
