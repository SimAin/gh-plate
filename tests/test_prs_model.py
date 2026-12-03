"""Tests for plate.prs.model — the pure PR domain layer.

Ported from gh-pr-status's tests/test_cli.py, keeping the model-level
assertions (bot detection, state priority, review/check mapping, grouping
flags, age/staleness, comment count, summary counts). Render-only assertions
(colour, terminal/markdown layout) belong with the render sub-issue.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from plate.prs import model

HUMAN = {"login": "alice", "__typename": "User"}
BOT = {"login": "some-ci[bot]", "__typename": "Bot"}


def pr(
    number: int,
    title: str,
    assignees: list[str] | None = None,
    is_draft: bool = False,
    review_decision: str | None = None,
    comments: int = 0,
    latest_reviews: list[dict[str, object]] | None = None,
    author: str | None = None,
    created_at: str | None = None,
    updated_at: str | None = None,
    mergeable: str | None = None,
    rollup: str | None = None,
    author_type: str = "User",
    last_commit: tuple[str, str | None] | None = None,
    last_review: tuple[str, str] | None = None,
    last_comment: tuple[str, str] | None = None,
    review_author_type: str = "User",
    comment_author_type: str = "User",
    commit_events: list[tuple[str, str | None]] | None = None,
    review_events: list[tuple[str, dict[str, object]]] | None = None,
    comment_events: list[tuple[str, dict[str, object]]] | None = None,
) -> dict[str, object]:
    """A PR node in the GraphQL shape the fetch layer produces.

    ``last_commit``/``last_review``/``last_comment`` are ``(timestamp, login)``
    pairs for a channel holding one event; a ``last_commit`` login of None
    models a commit with no linked GitHub user.

    ``commit_events``/``review_events``/``comment_events`` give a channel its
    whole window instead, **oldest first**, as ``last: 5`` returns it. Commits
    name their author by bare login (the query selects no ``__typename``
    there); reviews and comments take an actor dict, so ``HUMAN`` and ``BOT``
    can be mixed in one window.
    """
    commit_window = (
        commit_events
        if commit_events is not None
        else [last_commit]
        if last_commit
        else []
    )
    commit_nodes: list[dict[str, object]] = [
        {
            "commit": {
                "committedDate": timestamp,
                "author": {"user": {"login": login} if login else None},
            }
        }
        for timestamp, login in commit_window
    ] or [{"commit": {}}]
    # The rollup rides on the head commit — the last node, as GitHub returns it.
    head = commit_nodes[-1]["commit"]
    assert isinstance(head, dict)
    head["statusCheckRollup"] = {"state": rollup} if rollup else None
    review_window = (
        review_events
        if review_events is not None
        else [
            (
                last_review[0],
                {"login": last_review[1], "__typename": review_author_type},
            )
        ]
        if last_review
        else []
    )
    comment_window = (
        comment_events
        if comment_events is not None
        else [
            (
                last_comment[0],
                {"login": last_comment[1], "__typename": comment_author_type},
            )
        ]
        if last_comment
        else []
    )
    return {
        "number": number,
        "url": f"https://github.com/acme/widget/pull/{number}",
        "title": title,
        "isDraft": is_draft,
        "assignees": {"nodes": [{"login": login} for login in assignees or []]},
        "reviewDecision": review_decision,
        "latestReviews": {"nodes": latest_reviews or []},
        "reviewRequests": {"nodes": []},
        "author": {"login": author, "__typename": author_type} if author else None,
        "createdAt": created_at,
        "updatedAt": updated_at,
        "mergeable": mergeable,
        "totalCommentsCount": comments,
        "reviews": {
            "nodes": [
                {"submittedAt": timestamp, "author": actor}
                for timestamp, actor in review_window
            ]
        },
        "comments": {
            "nodes": [
                {"createdAt": timestamp, "author": actor}
                for timestamp, actor in comment_window
            ]
        },
        "commits": {"nodes": commit_nodes},
    }


def review(login: str, state: str) -> dict[str, object]:
    return {"author": {"login": login}, "state": state}


# A real release-please title for this repo (see model._RELEASE_PR_RE).
RELEASE_TITLE = "chore(main): release 0.5.0"


def test_normalizes_flags_comments_and_release() -> None:
    rows = model.normalize_rows(
        [
            pr(1, "Mine", ["user"], comments=2),
            pr(2, "Needs review", ["alice"], review_decision=None, comments=3),
            pr(3, RELEASE_TITLE, review_decision="APPROVED"),
        ],
        "user",
    )

    assert rows[0].is_mine
    assert not rows[0].is_to_review
    assert rows[0].comments_count == 2
    assert not rows[1].is_mine
    assert rows[1].is_to_review
    assert rows[1].comments_count == 3
    assert rows[2].is_release_pr


def test_authored_pr_is_mine_even_without_assignee() -> None:
    rows = model.normalize_rows(
        [
            pr(1, "Authored, unassigned", author="user"),
            pr(2, "Someone else's, unassigned", author="alice"),
        ],
        "user",
    )

    assert rows[0].is_mine
    assert not rows[0].is_to_review
    assert not rows[1].is_mine
    assert rows[1].is_to_review


def test_sort_priority() -> None:
    rows = model.normalize_rows(
        [
            pr(1, "Assigned to someone", ["alice"], review_decision="APPROVED"),
            pr(2, "Unassigned approved", review_decision="APPROVED"),
            pr(3, "To review", ["alice"]),
            pr(4, "Mine", ["user"]),
        ],
        "user",
    )

    sorted_numbers = [row.number for row in sorted(rows, key=model.sort_key)]
    assert sorted_numbers == [4, 3, 1, 2]


def test_release_pr_detection_matches_version_suffix_not_ordinary_prs() -> None:
    # The chosen pattern must catch release-please's scoped, version-suffixed
    # title and the older literal "chore: release main", while leaving ordinary
    # chore PRs alone.
    assert model.is_release_pr("chore(main): release 0.5.0")
    assert model.is_release_pr("chore(main): release 1.2.3")
    assert model.is_release_pr("chore: release main")
    assert not model.is_release_pr("chore: update dependencies")
    assert not model.is_release_pr("feat: release the changelog tooling")
    assert not model.is_release_pr(None)


def test_assignees_keep_raw_logins() -> None:
    # The "me" swap is the renderers' job; the model (and so the JSON output)
    # keeps logins a script can filter on.
    rows = model.normalize_rows(
        [
            pr(1, "Just me", ["user"]),
            pr(2, "Shared", ["user", "alice"], author="user"),
            pr(3, "Nobody", []),
        ],
        "user",
    )

    assert rows[0].assignees == ["user"]
    assert rows[1].assignees == ["user", "alice"]
    assert rows[2].assignees == []


def test_pr_state_priority() -> None:
    def state(**kwargs: Any) -> str:
        row = model.normalize_rows([pr(1, "x", ["user"], **kwargs)], "user")[0]
        return model.pr_state(row)

    assert state(is_draft=True) == "draft"
    assert state(mergeable="CONFLICTING") == "conflict"
    assert state(review_decision="APPROVED", rollup="SUCCESS") == "ready"
    assert state() == "waiting"
    # UNKNOWN mergeability must not upgrade to "ready" — GitHub is still
    # recomputing, so the merge-this-now claim is unconfirmed.
    assert (
        state(review_decision="APPROVED", rollup="SUCCESS", mergeable="UNKNOWN")
        == "unknown"
    )
    # For a PR that is waiting anyway, UNKNOWN changes nothing.
    assert state(mergeable="UNKNOWN") == "waiting"
    # Failing CI / requested changes are shown in their columns, not as a
    # headline state.
    assert state(rollup="FAILURE") == "waiting"
    assert state(review_decision="CHANGES_REQUESTED") == "waiting"


def test_review_status_mapping() -> None:
    def status(decision: str | None) -> str:
        return model.normalize_rows([pr(1, "x", review_decision=decision)], "s")[
            0
        ].review_status

    assert status("APPROVED") == "approved"
    assert status("CHANGES_REQUESTED") == "pending (changes requested)"
    assert status(None) == "pending"


def test_i_approved_from_latest_reviews() -> None:
    rows = model.normalize_rows(
        [
            pr(
                1,
                "I reviewed someone else's PR",
                ["alice"],
                review_decision=None,
                latest_reviews=[review("user", "APPROVED")],
            ),
        ],
        "user",
    )

    assert rows[0].i_approved
    assert not rows[0].is_mine


def _iso(now: datetime, days_ago: int) -> str:
    return (now - timedelta(days=days_ago)).isoformat().replace("+00:00", "Z")


def test_age_is_days_since_created() -> None:
    now = datetime(2026, 6, 19, tzinfo=UTC)
    rows = model.normalize_rows(
        [pr(1, "Week old", ["alice"], created_at=_iso(now, 7))],
        "user",
        now=now,
    )
    assert rows[0].age_days == 7


def test_staleness_anchors_on_last_human_activity_not_updated_at() -> None:
    now = datetime(2026, 6, 19, tzinfo=UTC)
    rows = model.normalize_rows(
        [
            # Label churn bumped updatedAt yesterday, but the last human move
            # was 30 days ago — the PR is stale.
            pr(
                1,
                "Churned but cold",
                ["alice"],
                updated_at=_iso(now, 1),
                last_commit=(_iso(now, 30), "alice"),
            ),
            # A fresh human move keeps it live regardless of tenure.
            pr(
                2,
                "Old but alive",
                ["alice"],
                created_at=_iso(now, 60),
                last_review=(_iso(now, 2), "alice"),
            ),
        ],
        "user",
        now=now,
        stale_days=14,
    )
    assert rows[0].is_stale
    assert rows[0].last_activity_days == 30
    assert not rows[1].is_stale
    assert rows[1].last_activity_days == 2


def test_last_activity_is_the_max_across_channels() -> None:
    now = datetime(2026, 6, 19, tzinfo=UTC)
    rows = model.normalize_rows(
        [
            pr(
                1,
                "All three channels",
                ["alice"],
                last_commit=(_iso(now, 7), "user"),
                last_review=(_iso(now, 2), "alice"),
                last_comment=(_iso(now, 4), "user"),
            ),
        ],
        "user",
        now=now,
    )
    # The review (2d, alice) wins; the per-channel lags are all kept.
    assert rows[0].last_activity_days == 2
    assert rows[0].last_activity_mine is False
    assert rows[0].last_commit_days == 7
    assert rows[0].last_review_days == 2
    assert rows[0].last_comment_days == 4


def test_last_activity_direction_is_viewer_relative() -> None:
    now = datetime(2026, 6, 19, tzinfo=UTC)
    rows = model.normalize_rows(
        [
            pr(1, "You moved last", ["alice"], last_commit=(_iso(now, 1), "user")),
            pr(2, "They moved last", ["alice"], last_review=(_iso(now, 1), "alice")),
        ],
        "user",
        now=now,
    )
    assert rows[0].last_activity_mine is True
    assert rows[1].last_activity_mine is False


def test_bot_events_never_count_as_activity() -> None:
    now = datetime(2026, 6, 19, tzinfo=UTC)
    rows = model.normalize_rows(
        [
            # A bot comment yesterday must not mask alice's 5-day-old review.
            pr(
                1,
                "Bot chatter",
                ["alice"],
                last_review=(_iso(now, 5), "alice"),
                last_comment=(_iso(now, 1), "some-ci[bot]"),
            ),
            # Typed as Bot without the login convention: same treatment.
            pr(
                2,
                "Typed bot",
                ["alice"],
                last_review=(_iso(now, 5), "alice"),
                last_comment=(_iso(now, 1), "quiet-ci"),
                comment_author_type="Bot",
            ),
        ],
        "user",
        now=now,
    )
    for row in rows:
        assert row.last_activity_days == 5
        assert row.last_activity_mine is False
        assert row.last_comment_days is None


def test_a_bot_comment_does_not_bury_the_human_one() -> None:
    # A human replied yesterday, a bot after them: the comment channel must
    # read the human rather than fall back to the 30-day-old commit.
    now = datetime(2026, 6, 19, tzinfo=UTC)
    rows = model.normalize_rows(
        [
            pr(
                1,
                "Bot replied last",
                ["alice"],
                last_commit=(_iso(now, 30), "user"),
                comment_events=[(_iso(now, 1), HUMAN), (_iso(now, 0), BOT)],
            )
        ],
        "user",
        now=now,
    )
    assert rows[0].last_comment_days == 1
    assert rows[0].last_activity_days == 1
    # alice, not the bot and not the viewer: their move, so the lag is yours.
    assert rows[0].last_activity_mine is False
    assert rows[0].is_stale is False


def test_a_bot_review_does_not_bury_the_human_one() -> None:
    # The same hole on the reviews connection — coverage bots submit reviews.
    now = datetime(2026, 6, 19, tzinfo=UTC)
    rows = model.normalize_rows(
        [
            pr(
                1,
                "Coverage bot reviewed last",
                ["alice"],
                last_commit=(_iso(now, 30), "user"),
                review_events=[(_iso(now, 3), HUMAN), (_iso(now, 0), BOT)],
            )
        ],
        "user",
        now=now,
    )
    assert rows[0].last_review_days == 3
    assert rows[0].last_activity_days == 3
    assert rows[0].last_activity_mine is False


def test_a_bot_push_does_not_bury_the_human_commit() -> None:
    # The same hole on the commits connection: autofix and release tooling
    # push as readily as a CI bot comments.
    now = datetime(2026, 6, 19, tzinfo=UTC)
    rows = model.normalize_rows(
        [
            pr(
                1,
                "Autofix pushed last",
                ["alice"],
                last_review=(_iso(now, 30), "alice"),
                commit_events=[
                    (_iso(now, 1), "user"),
                    (_iso(now, 0), "pre-commit-ci[bot]"),
                ],
            )
        ],
        "user",
        now=now,
    )
    assert rows[0].last_commit_days == 1
    assert rows[0].last_activity_days == 1
    # You pushed, so the days are not a lag of yours.
    assert rows[0].last_activity_mine is True
    assert rows[0].is_stale is False


def test_the_latest_human_commit_wins_over_a_later_node_with_an_older_date() -> None:
    # Commits arrive in branch order, not date order, so a rebase or a
    # cherry-pick can put an older committedDate after a newer one. Reading the
    # last non-bot node called this PR stale and credited bob, the day after
    # alice pushed to it.
    now = datetime(2026, 6, 19, tzinfo=UTC)
    rows = model.normalize_rows(
        [
            pr(
                1,
                "Rebased onto an older commit",
                ["alice"],
                commit_events=[
                    (_iso(now, 1), "alice"),
                    (_iso(now, 32), "bob"),
                    (_iso(now, 0), "github-actions[bot]"),
                ],
            )
        ],
        "bob",
        now=now,
    )
    assert rows[0].last_commit_days == 1
    # alice moved last, not the viewer: crediting bob would flip this to True.
    assert rows[0].last_activity_mine is False
    assert rows[0].is_stale is False


def test_a_tie_on_committed_date_credits_the_later_commit() -> None:
    # A rebase stamps several commits with one committer date. The one further
    # along the branch is the move, so bob, who pushed it, must not be told
    # that someone else moved last.
    now = datetime(2026, 6, 19, tzinfo=UTC)
    tied = _iso(now, 2)
    payload = pr(
        1,
        "Rebased onto one committer date",
        ["alice"],
        commit_events=[(tied, "alice"), (tied, "bob")],
    )
    bob = model.normalize_rows([payload], "bob", now=now)[0]
    alice = model.normalize_rows([payload], "alice", now=now)[0]
    assert bob.last_commit_days == 2
    # Only bob being credited satisfies both: keeping alice flips them.
    assert bob.last_activity_mine is True
    assert alice.last_activity_mine is False


def test_an_all_bot_window_still_empties_its_channel() -> None:
    # Five bot events are still no human move, so the wider window must
    # leave the updatedAt fallback — and its missing direction — intact.
    now = datetime(2026, 6, 19, tzinfo=UTC)
    rows = model.normalize_rows(
        [
            pr(
                1,
                "Update all deps",
                author="app/renovate",
                updated_at=_iso(now, 4),
                commit_events=[
                    (_iso(now, days), "renovate[bot]") for days in (8, 7, 6, 5, 4)
                ],
                comment_events=[(_iso(now, days), BOT) for days in (6, 5, 4)],
            )
        ],
        "user",
        now=now,
    )
    assert rows[0].last_commit_days is None
    assert rows[0].last_comment_days is None
    assert rows[0].last_activity_days == 4
    assert rows[0].last_activity_mine is None


def test_bot_only_pr_falls_back_to_updated_at_with_no_direction() -> None:
    now = datetime(2026, 6, 19, tzinfo=UTC)
    rows = model.normalize_rows(
        [
            pr(
                1,
                "Update all deps",
                author="app/renovate",
                updated_at=_iso(now, 5),
                last_commit=(_iso(now, 5), "renovate[bot]"),
            ),
        ],
        "user",
        now=now,
    )
    assert rows[0].last_activity_days == 5
    assert rows[0].last_activity_mine is None


def test_commit_without_linked_user_counts_but_claims_no_direction() -> None:
    now = datetime(2026, 6, 19, tzinfo=UTC)
    rows = model.normalize_rows(
        [pr(1, "Orphan commit", ["alice"], last_commit=(_iso(now, 3), None))],
        "user",
        now=now,
    )
    assert rows[0].last_activity_days == 3
    assert rows[0].last_activity_mine is None


def test_no_viewer_means_no_direction_claim() -> None:
    now = datetime(2026, 6, 19, tzinfo=UTC)
    rows = model.normalize_rows(
        [pr(1, "x", ["alice"], last_review=(_iso(now, 1), "alice"))],
        None,
        now=now,
    )
    assert rows[0].last_activity_days == 1
    assert rows[0].last_activity_mine is None


def test_bot_detection_matrix() -> None:
    rows = model.normalize_rows(
        [
            pr(1, "Bump lib from 1.0 to 1.1", author="app/dependabot"),
            pr(2, "Update all deps", author="app/renovate"),
            pr(3, "Auto-format", author="github-actions[bot]"),
            pr(4, "Typed as Bot", author="some-ci", author_type="Bot"),
            pr(5, "Human, not a bot", author="dependabotfan"),
        ],
        "user",
    )

    assert rows[0].bot_name == "dependabot"
    assert rows[1].bot_name == "renovate"
    assert rows[2].bot_name == "github-actions"
    assert rows[3].bot_name == "some-ci"
    assert rows[4].bot_name is None


def test_check_state_follows_githubs_rollup() -> None:
    # GitHub's rollup state on the head commit is the verdict the UI shows;
    # the model maps it 1:1 instead of re-aggregating checks.
    cases = {
        "SUCCESS": "success",
        "FAILURE": "failure",
        "ERROR": "failure",
        "PENDING": "pending",
        "EXPECTED": "pending",
        None: "none",
    }
    for rollup, expected in cases.items():
        rows = model.normalize_rows([pr(1, "x", rollup=rollup)], "user")
        assert rows[0].check_state == expected


def test_check_state_reads_the_head_commit_not_the_oldest_fetched() -> None:
    # Reading nodes[0] of the window reports a superseded commit's verdict.
    now = datetime(2026, 6, 19, tzinfo=UTC)
    payload = pr(
        1,
        "Pushed a fix",
        ["alice"],
        rollup="SUCCESS",
        commit_events=[(_iso(now, 2), "alice"), (_iso(now, 1), "alice")],
    )
    nodes = payload["commits"]["nodes"]  # type: ignore[index]
    nodes[0]["commit"]["statusCheckRollup"] = {"state": "FAILURE"}
    rows = model.normalize_rows([payload], "user", now=now)
    assert rows[0].check_state == "success"


def test_conflict_flag() -> None:
    rows = model.normalize_rows(
        [
            pr(1, "Clean", ["alice"], mergeable="MERGEABLE"),
            pr(2, "Conflicting", ["alice"], mergeable="CONFLICTING"),
        ],
        "user",
    )

    assert not rows[0].has_conflicts
    assert rows[1].has_conflicts
    assert model.pr_state(rows[1]) == "conflict"


def test_grouping_flags() -> None:
    rows = model.normalize_rows(
        [
            pr(1, "Mine", ["user"]),
            pr(2, "To review", ["alice"]),
            pr(3, "Someone else's, settled", ["bob"], review_decision="APPROVED"),
        ],
        "user",
    )

    assert model.sort_group(rows[0]) == 0
    assert model.sort_group(rows[1]) == 1
    assert model.sort_group(rows[2]) == 2


def test_summary_counts() -> None:
    rows = model.normalize_rows(
        [
            pr(1, "Mine", ["user"]),
            pr(2, "To review", ["alice"]),
            pr(3, "Conflicting", ["alice"], mergeable="CONFLICTING"),
            pr(4, "Failing", ["bob"], review_decision="APPROVED", rollup="FAILURE"),
        ],
        "user",
    )

    counts = model.summary_counts(rows)
    assert counts.open == 4
    assert counts.to_review == 2
    assert counts.conflicts == 1
    assert counts.failing_ci == 1


def test_summary_counts_zeroes_when_nothing_pending() -> None:
    rows = model.normalize_rows([pr(1, "Mine", ["user"])], "user")
    counts = model.summary_counts(rows)
    assert counts == model.PrSummary(
        open=1, to_review=0, conflicts=0, failing_ci=0, your_move=0
    )


def test_your_move_counts_their_last_move_on_yours_and_to_review_only() -> None:
    now = datetime(2026, 6, 19, tzinfo=UTC)
    rows = model.normalize_rows(
        [
            # Mine, alice reviewed last -> my move.
            pr(1, "Mine", ["user"], last_review=(_iso(now, 2), "alice")),
            # Mine, I pushed last -> waiting on them.
            pr(2, "Mine too", ["user"], last_commit=(_iso(now, 1), "user")),
            # To review, author pushed last -> my move.
            pr(3, "To review", ["alice"], last_commit=(_iso(now, 3), "alice")),
            # The rest (settled): their move, but not mine to make.
            pr(
                4,
                "Settled",
                ["bob"],
                review_decision="APPROVED",
                last_commit=(_iso(now, 1), "bob"),
            ),
        ],
        "user",
        now=now,
    )
    assert [model.your_move(row) for row in rows] == [True, False, True, False]
    assert model.summary_counts(rows).your_move == 2


def test_comment_count_is_the_badge_figure() -> None:
    rows = model.normalize_rows([pr(1, "Mine", ["user"], comments=9)], "user")
    assert rows[0].comments_count == 9


# --- repo field (owner view) --------------------------------------------------


def _with_repo(node: dict[str, object], repo: str) -> dict[str, object]:
    """An owner-search node: the PR payload plus its own repository field."""
    return {**node, "repository": {"nameWithOwner": repo}}


def test_repo_read_from_nodes_own_repository_field() -> None:
    rows = model.normalize_rows(
        [_with_repo(pr(1, "Owner-search node"), "acme/widget")], "user"
    )
    assert rows[0].repo == "acme/widget"


def test_repo_falls_back_to_the_queried_repo() -> None:
    # Repo-view nodes carry no repository field; the call site passes the repo.
    rows = model.normalize_rows([pr(1, "Repo-view node")], "user", repo="acme/widget")
    assert rows[0].repo == "acme/widget"


def test_nodes_own_repository_wins_over_fallback() -> None:
    rows = model.normalize_rows(
        [_with_repo(pr(1, "x"), "acme/other")], "user", repo="acme/widget"
    )
    assert rows[0].repo == "acme/other"


# --- group_by_repo ------------------------------------------------------------


def test_group_by_repo_sections_in_first_appearance_order() -> None:
    # Fetch order is sort:updated-desc, so first appearance = most recently
    # active; the grouping must preserve exactly that order across repos.
    rows = model.normalize_rows(
        [
            _with_repo(pr(5, "freshest"), "acme/repo-b"),
            _with_repo(pr(3, "older"), "acme/repo-a"),
            _with_repo(pr(4, "old too"), "acme/repo-b"),
            _with_repo(pr(1, "oldest"), "acme/repo-c"),
        ],
        "user",
    )
    sections = model.group_by_repo(rows)
    assert [repo for repo, _ in sections] == [
        "acme/repo-b",
        "acme/repo-a",
        "acme/repo-c",
    ]


def test_group_by_repo_rows_keep_fetch_order_within_a_repo() -> None:
    rows = model.normalize_rows(
        [
            _with_repo(pr(5, "first fetched"), "acme/repo-b"),
            _with_repo(pr(3, "elsewhere"), "acme/repo-a"),
            _with_repo(pr(9, "second fetched"), "acme/repo-b"),
        ],
        "user",
    )
    sections = dict(model.group_by_repo(rows))
    assert [row.number for row in sections["acme/repo-b"]] == [5, 9]


def test_group_by_repo_empty_rows_yield_no_sections() -> None:
    assert model.group_by_repo([]) == []


# --- timeline buckets -----------------------------------------------------------


NOW = datetime(2026, 6, 19, 12, 0, tzinfo=UTC)


def commit_event(timestamp: str, login: str | None) -> dict[str, object]:
    return {
        "__typename": "PullRequestCommit",
        "commit": {
            "committedDate": timestamp,
            "author": {"user": {"login": login} if login else None},
        },
    }


def review_event(
    timestamp: str, login: str, state: str = "COMMENTED", author_type: str = "User"
) -> dict[str, object]:
    return {
        "__typename": "PullRequestReview",
        "submittedAt": timestamp,
        "state": state,
        "author": {"login": login, "__typename": author_type},
    }


def comment_event(
    timestamp: str, login: str, author_type: str = "User"
) -> dict[str, object]:
    return {
        "__typename": "IssueComment",
        "createdAt": timestamp,
        "author": {"login": login, "__typename": author_type},
    }


def buckets(events: list[dict[str, object]]) -> list[model.DayEvent | None] | None:
    node = {**pr(1, "x", ["alice"]), "timelineItems": {"nodes": events}}
    return model.normalize_rows([node], "user", now=NOW)[0].timeline


def test_timeline_none_when_not_fetched() -> None:
    rows = model.normalize_rows([pr(1, "x")], "user", now=NOW)
    assert rows[0].timeline is None


def test_timeline_buckets_by_day_oldest_first() -> None:
    line = buckets(
        [commit_event(_iso(NOW, 3), "alice"), comment_event(_iso(NOW, 0), "user")]
    )
    assert line is not None
    assert len(line) == model.TIMELINE_DAYS
    assert line[-1] == model.DayEvent(kind="comment", review_state=None, mine=True)
    assert line[-4] == model.DayEvent(kind="commit", review_state=None, mine=False)
    assert sum(1 for event in line if event) == 2


def test_timeline_window_edges() -> None:
    too_old = buckets([commit_event(_iso(NOW, model.TIMELINE_DAYS), "alice")])
    assert too_old is not None
    assert all(event is None for event in too_old)
    oldest_kept = buckets([commit_event(_iso(NOW, model.TIMELINE_DAYS - 1), "alice")])
    assert oldest_kept is not None
    assert oldest_kept[0] is not None


def test_timeline_day_precedence_review_beats_commit_beats_comment() -> None:
    same_day = _iso(NOW, 2)
    line = buckets(
        [
            comment_event(same_day, "alice"),
            review_event(same_day, "alice", state="CHANGES_REQUESTED"),
            commit_event(same_day, "alice"),
        ]
    )
    assert line is not None
    event = line[-3]
    assert event is not None
    assert event.kind == "review"
    assert event.review_state == "CHANGES_REQUESTED"


def test_timeline_same_rank_tie_keeps_the_later_event() -> None:
    earlier = (NOW - timedelta(days=1, hours=2)).isoformat().replace("+00:00", "Z")
    later = (NOW - timedelta(days=1, hours=1)).isoformat().replace("+00:00", "Z")
    line = buckets(
        [
            review_event(later, "alice", state="APPROVED"),
            review_event(earlier, "alice", state="CHANGES_REQUESTED"),
        ]
    )
    assert line is not None
    event = line[-2]
    assert event is not None
    assert event.review_state == "APPROVED"


def test_timeline_bot_events_are_skipped() -> None:
    line = buckets(
        [
            comment_event(_iso(NOW, 1), "some-ci[bot]"),
            review_event(_iso(NOW, 1), "quiet-ci", author_type="Bot"),
        ]
    )
    assert line is not None
    assert all(event is None for event in line)


def test_timeline_direction_is_viewer_relative() -> None:
    line = buckets(
        [
            commit_event(_iso(NOW, 2), "user"),
            commit_event(_iso(NOW, 1), "alice"),
            commit_event(_iso(NOW, 0), None),
        ]
    )
    assert line is not None
    assert line[-3] is not None and line[-3].mine is True
    assert line[-2] is not None and line[-2].mine is False
    assert line[-1] is not None and line[-1].mine is None


def test_clean_title_neutralises_control_characters() -> None:
    hostile = "Add\x1b[2J feature \x1b]8;;https://evil.example\x1b\\x\x1b]8;;\x1b\\\x07"
    out = model.clean_title(hostile)
    assert "\x1b" not in out and "\x07" not in out
    assert out.startswith("Add") and "feature" in out


def test_clean_title_cuts_by_display_width() -> None:
    from plate.core.render import visible_length

    title = "支" * 40  # 40 glyphs, 80 display columns
    out = model.clean_title(title, max_length=20)
    assert out == "支" * 9 + "…"  # 18 columns of title + the ellipsis
    assert visible_length(out) <= 20


def test_pr_size_boundaries() -> None:
    # S: <= 50
    assert model.pr_size(additions=0, deletions=0, changed_files=1) == "S"
    assert model.pr_size(additions=30, deletions=20, changed_files=5) == "S"
    assert model.pr_size(additions=50, deletions=0, changed_files=20) == "S"

    # M: 51 .. 250
    assert model.pr_size(additions=51, deletions=0, changed_files=1) == "M"
    assert model.pr_size(additions=150, deletions=100, changed_files=10) == "M"
    assert model.pr_size(additions=250, deletions=0, changed_files=10) == "M"

    # L: 251 .. 1000
    assert model.pr_size(additions=251, deletions=0, changed_files=1) == "L"
    assert model.pr_size(additions=500, deletions=500, changed_files=15) == "L"
    assert model.pr_size(additions=1000, deletions=0, changed_files=15) == "L"

    # XL: > 1000
    assert model.pr_size(additions=1001, deletions=0, changed_files=1) == "XL"
    assert model.pr_size(additions=5000, deletions=2000, changed_files=5) == "XL"


def test_pr_size_file_count_roundup() -> None:
    # When changed_files > 20, bucket rounds up: S->M, M->L, L->XL, XL->XL
    assert model.pr_size(additions=30, deletions=10, changed_files=21) == "M"
    assert model.pr_size(additions=150, deletions=50, changed_files=25) == "L"
    assert model.pr_size(additions=500, deletions=200, changed_files=30) == "XL"
    assert model.pr_size(additions=1200, deletions=100, changed_files=40) == "XL"

    # Boundary at exactly 20 files: no round-up
    assert model.pr_size(additions=30, deletions=10, changed_files=20) == "S"
    assert model.pr_size(additions=150, deletions=50, changed_files=20) == "M"
