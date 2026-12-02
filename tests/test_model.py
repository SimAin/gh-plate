"""Tests for plate.issues.model — the pure domain/tree layer."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from plate.issues import model

NOW = datetime(2026, 6, 22, tzinfo=UTC)

# The repo assumed to be "queried" throughout — passed as build_index's
# ``repo`` kwarg via the index() helper below, and used as the fallback repo
# for any make_issue() payload that doesn't set its own "repository" field.
REPO = "an-org/a-repo"


def _ts(days: int | None) -> str | None:
    if days is None:
        return None
    return (NOW - timedelta(days=days)).isoformat().replace("+00:00", "Z")


def make_issue(
    number: int,
    *,
    title: str = "Issue",
    updated_days_ago: int | None = 0,
    labels: list[str] | None = None,
    labels_total: int | None = None,
    comments: int = 0,
    sub_total: int = 0,
    sub_completed: int = 0,
    parent: dict[str, Any] | None = None,
    prs: list[dict[str, Any]] | None = None,
    repo: str | None = None,
    assignees: list[str] | None = None,
    created_days_ago: int | None = None,
    author: dict[str, Any] | None = None,
    comment_events: list[tuple[int, dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    issue: dict[str, Any] = {
        "number": number,
        "title": title,
        "url": f"https://github.com/an-org/a-repo/issues/{number}",
        "updatedAt": _ts(updated_days_ago),
        "labels": {"nodes": [{"name": name} for name in (labels or [])]},
        "comments": {"totalCount": comments},
        "subIssuesSummary": {"total": sub_total, "completed": sub_completed},
        "closedByPullRequestsReferences": {"nodes": prs or []},
    }
    # None means "payload omits totalCount" (fixtures predating the field) — the
    # tail then defaults to 0, matching the real absent-field behaviour.
    if labels_total is not None:
        issue["labels"]["totalCount"] = labels_total
    if parent is not None:
        issue["parent"] = parent
    # None means "payload doesn't carry this field at all" (the real
    # yours-view query today) — distinct from an explicit empty list/absent
    # repo, which still isn't the same as "field present but empty".
    if repo is not None:
        issue["repository"] = {"nameWithOwner": repo}
    if assignees is not None:
        issue["assignees"] = {"nodes": [{"login": a} for a in assignees]}
    # The ActivityFields fragment's shape. Left out, the payload carries no
    # activity fields, so a test setting only updated_days_ago exercises the
    # updatedAt fallback.
    if created_days_ago is not None:
        issue["createdAt"] = _ts(created_days_ago)
        issue["author"] = author
    if comment_events is not None:
        issue["comments"]["nodes"] = [
            {"createdAt": _ts(days), "author": who} for days, who in comment_events
        ]
    return issue


def k(number: int, repo: str = REPO) -> model.IssueKey:
    """Shorthand for an :data:`model.IssueKey` in the default test repo."""
    return (repo, number)


def index(
    issues: list[dict[str, Any]],
    stale_days: int = 14,
    repo: str = REPO,
    login: str | None = None,
) -> dict[model.IssueKey, model.IssueRow]:
    return model.build_index(
        issues, now=NOW, stale_days=stale_days, repo=repo, login=login
    )


# --- normalization -----------------------------------------------------------


def test_emoji_shortcodes_stripped_from_owned_labels() -> None:
    idx = index([make_issue(1, labels=[":cockroach: bug", ":scroll: epic"])])
    assert idx[k(1)].labels == ["bug", "epic"]


def test_hyphenated_emoji_shortcodes_stripped_from_owned_labels() -> None:
    idx = index([make_issue(1, labels=[":e-mail: correspondence", ":t-rex: legacy"])])
    assert idx[k(1)].labels == ["correspondence", "legacy"]


def test_labels_hidden_counts_unfetched_tail() -> None:
    # 14 total, 10 fetched -> 4 never fetched (the +N tail)
    fetched = [f"l{i}" for i in range(10)]
    idx = index([make_issue(1, labels=fetched, labels_total=14)])
    assert idx[k(1)].labels_hidden == 4


def test_labels_hidden_defaults_to_zero_without_total_count() -> None:
    # payloads/fixtures without totalCount keep the old behaviour (no tail)
    idx = index([make_issue(1, labels=["bug", "epic"])])
    assert idx[k(1)].labels_hidden == 0


def test_age_and_staleness() -> None:
    idx = index([make_issue(1, updated_days_ago=3), make_issue(2, updated_days_ago=40)])
    assert (idx[k(1)].age_days, idx[k(1)].is_stale) == (3, False)
    assert (idx[k(2)].age_days, idx[k(2)].is_stale) == (40, True)


def test_stale_days_threshold_is_inclusive() -> None:
    idx = index([make_issue(1, updated_days_ago=14)], stale_days=14)
    assert idx[k(1)].is_stale is True


def test_missing_timestamp_is_not_stale() -> None:
    idx = index([make_issue(1, updated_days_ago=None)])
    assert idx[k(1)].age_days is None
    assert idx[k(1)].is_stale is False


def test_progress_text_only_when_children_present() -> None:
    idx = index([make_issue(1, sub_total=8, sub_completed=3), make_issue(2)])
    assert model.progress_text(idx[k(1)]) == "3/8"
    assert model.progress_text(idx[k(2)]) == ""


def test_issue_state_two_branches() -> None:
    idx = index([make_issue(1, updated_days_ago=1), make_issue(2, updated_days_ago=99)])
    assert model.issue_state(idx[k(1)]) == model.ACTIVE
    assert model.issue_state(idx[k(2)]) == model.STALE


# --- linked PRs ("fix in flight") --------------------------------------------


HUMAN = {"login": "alice", "__typename": "User"}
BOT = {"login": "stale-bot", "__typename": "Bot"}


def _pr(
    number: int,
    state: str,
    *,
    draft: bool = False,
    commits: list[tuple[int, str]] | None = None,
    reviews: list[tuple[int, dict[str, Any]]] | None = None,
    comments: list[tuple[int, dict[str, Any]]] | None = None,
    merged: tuple[int, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """A linked-PR node, shaped as ``attach_linked_pr_activity`` grafts it.

    Each activity source is ``(days_ago, who)``; ``commits``, ``reviews`` and
    ``comments`` take a list, oldest first, because the query fetches five of
    each. A commit names its author by bare login — the query selects ``author
    { user { login } }`` there, with no ``__typename`` to read.
    """
    pr: dict[str, Any] = {"number": number, "state": state, "isDraft": draft}
    if commits is not None:
        pr["commits"] = {
            "nodes": [
                {
                    "commit": {
                        "committedDate": _ts(days),
                        "author": {"user": {"login": login}},
                    }
                }
                for days, login in commits
            ]
        }
    if reviews is not None:
        pr["reviews"] = {
            "nodes": [
                {"submittedAt": _ts(days), "author": who} for days, who in reviews
            ]
        }
    if comments is not None:
        pr["comments"] = {
            "nodes": [{"createdAt": _ts(days), "author": who} for days, who in comments]
        }
    if merged is not None:
        days, who = merged
        pr["mergedAt"], pr["mergedBy"] = _ts(days), who
    return pr


def test_dominant_pr_prefers_open_over_merged_over_closed() -> None:
    issue = make_issue(
        1,
        prs=[
            _pr(10, "CLOSED"),
            _pr(11, "MERGED"),
            _pr(12, "OPEN"),  # ready open beats both
        ],
    )
    assert model.dominant_pr(issue) == (model.PR_OPEN, 12)


def test_dominant_pr_open_draft_distinguished() -> None:
    issue = make_issue(1, prs=[_pr(10, "OPEN", draft=True)])
    assert model.dominant_pr(issue) == (model.PR_DRAFT, 10)


def test_dominant_pr_draft_beats_merged() -> None:
    # A live (if draft) fix is more interesting than one that already landed.
    issue = make_issue(1, prs=[_pr(11, "MERGED"), _pr(10, "OPEN", draft=True)])
    assert model.dominant_pr(issue) == (model.PR_DRAFT, 10)


def test_dominant_pr_none_when_unlinked() -> None:
    assert model.dominant_pr(make_issue(1)) == (None, None)


def test_pr_state_flows_to_owned_row_but_not_context() -> None:
    epic = make_issue(10, title="Epic")  # ancestor, no PRs of its own here
    idx = index([make_issue(11, parent=epic, prs=[_pr(20, "MERGED")])])
    assert idx[k(11)].pr_state == model.PR_MERGED
    assert idx[k(11)].pr_number == 20
    assert idx[k(10)].pr_state is None  # context ancestor carries no PR marker


# --- staleness: the human move (D17) ------------------------------------------


def test_bot_relabel_does_not_freshen_an_undiscussed_issue() -> None:
    # The scenario D17 exists for: a human opened this 40 days ago, nobody has
    # said a word since, and a bot relabelled it yesterday (bumping updatedAt).
    issue = make_issue(1, updated_days_ago=1, created_days_ago=40, author=HUMAN)
    row = index([issue])[k(1)]
    assert (row.age_days, row.is_stale) == (40, True)


def test_human_comment_is_a_move() -> None:
    issue = make_issue(
        1, created_days_ago=40, author=HUMAN, comment_events=[(3, HUMAN)]
    )
    row = index([issue])[k(1)]
    assert (row.age_days, row.is_stale) == (3, False)


def test_bot_comment_does_not_hide_an_earlier_human_comment() -> None:
    # Why the fragment fetches five comments, not one: the stale-bot nudge on
    # top must not bury the human reply beneath it.
    issue = make_issue(
        1,
        updated_days_ago=1,
        created_days_ago=40,
        author=HUMAN,
        comment_events=[(5, HUMAN), (1, BOT)],
    )
    assert index([issue])[k(1)].age_days == 5


def test_bot_comment_alone_leaves_the_issue_as_old_as_its_opening_post() -> None:
    issue = make_issue(
        1,
        updated_days_ago=1,
        created_days_ago=40,
        author=HUMAN,
        comment_events=[(1, BOT)],
    )
    row = index([issue])[k(1)]
    assert (row.age_days, row.is_stale) == (40, True)


def test_fix_in_flight_on_a_linked_pr_is_a_move() -> None:
    # No discussion on the issue at all, but someone pushed to its fix today.
    # Pushing to a PR never bumps the issue's own updatedAt, which is exactly
    # why the old reading called this issue stale.
    issue = make_issue(
        1,
        updated_days_ago=30,
        created_days_ago=30,
        author=HUMAN,
        prs=[_pr(41, "OPEN", commits=[(0, "alice")])],
    )
    row = index([issue])[k(1)]
    assert (row.age_days, row.is_stale) == (0, False)


def test_linked_pr_review_and_comment_are_moves() -> None:
    reviewed = make_issue(
        1,
        created_days_ago=30,
        author=HUMAN,
        prs=[_pr(41, "OPEN", reviews=[(2, HUMAN)])],
    )
    discussed = make_issue(
        2,
        created_days_ago=30,
        author=HUMAN,
        prs=[_pr(42, "OPEN", comments=[(4, HUMAN)])],
    )
    idx = index([reviewed, discussed])
    assert (idx[k(1)].age_days, idx[k(2)].age_days) == (2, 4)


def test_merged_linked_pr_still_counts_as_a_move() -> None:
    # Recency is recency; the merged-but-issue-open nudge is the PR marker's job.
    issue = make_issue(
        1,
        created_days_ago=30,
        author=HUMAN,
        prs=[_pr(41, "MERGED", commits=[(2, "alice")])],
    )
    row = index([issue])[k(1)]
    assert (row.age_days, row.pr_state) == (2, model.PR_MERGED)


def test_bot_activity_on_a_linked_pr_is_not_a_move() -> None:
    issue = make_issue(
        1,
        created_days_ago=40,
        author=HUMAN,
        prs=[_pr(41, "OPEN", commits=[(1, "dependabot[bot]")], reviews=[(1, BOT)])],
    )
    assert index([issue])[k(1)].age_days == 40


def test_latest_source_wins_across_issue_and_linked_prs() -> None:
    issue = make_issue(
        1,
        created_days_ago=60,
        author=HUMAN,
        comment_events=[(20, HUMAN)],
        prs=[
            _pr(41, "CLOSED", commits=[(15, "alice")]),
            _pr(42, "OPEN", reviews=[(9, HUMAN)]),
        ],
    )
    assert index([issue])[k(1)].age_days == 9


def test_bot_reply_on_a_linked_pr_does_not_bury_the_human_one() -> None:
    # The regression that `last: 1` on a linked PR's comments allowed: a human
    # replied on the fix yesterday, a bot replied after them, and the bot was
    # the entire window — so the issue jumped from 1d to 40d and stale, making
    # *activity* read as staleness. Five comments keep the human reply in view.
    issue = make_issue(
        1,
        updated_days_ago=0,
        created_days_ago=40,
        author=HUMAN,
        prs=[_pr(41, "OPEN", comments=[(1, HUMAN), (0, BOT)])],
    )
    row = index([issue])[k(1)]
    assert (row.age_days, row.is_stale) == (1, False)


def test_bot_review_on_a_linked_pr_does_not_bury_the_human_one() -> None:
    # The same hole on the reviews connection — coverage bots submit reviews.
    issue = make_issue(
        1,
        created_days_ago=40,
        author=HUMAN,
        prs=[_pr(41, "OPEN", reviews=[(3, HUMAN), (0, BOT)])],
    )
    assert index([issue])[k(1)].age_days == 3


def test_a_bot_push_on_a_linked_pr_does_not_bury_the_human_commit() -> None:
    # The same hole on the commits connection, and the last one closed: an
    # autofix workflow pushing after yesterday's human commit was the entire
    # `last: 1` window, so the commit contributed nothing and the issue read
    # back to its opening post — 40d and stale, the day after a person worked
    # on the fix.
    issue = make_issue(
        1,
        created_days_ago=40,
        author=HUMAN,
        prs=[_pr(41, "OPEN", commits=[(1, "alice"), (0, "github-actions[bot]")])],
    )
    row = index([issue])[k(1)]
    assert (row.age_days, row.is_stale) == (1, False)


def test_merging_the_fix_is_a_move() -> None:
    # The most decisive move on an issue: its fix landed. Without mergedAt the
    # row read back to the PR's last commit, which can be weeks earlier.
    issue = make_issue(
        1,
        updated_days_ago=2,
        created_days_ago=60,
        author=HUMAN,
        prs=[_pr(41, "MERGED", commits=[(30, "alice")], merged=(2, HUMAN))],
    )
    row = index([issue])[k(1)]
    assert (row.age_days, row.is_stale) == (2, False)


def test_a_bot_merge_is_not_a_move() -> None:
    # A merge queue or auto-merge app landing it is not a person moving.
    issue = make_issue(
        1,
        created_days_ago=40,
        author=HUMAN,
        prs=[_pr(41, "MERGED", commits=[(30, "alice")], merged=(1, BOT))],
    )
    assert index([issue])[k(1)].age_days == 30


def test_a_pr_ref_without_grafted_activity_contributes_nothing() -> None:
    # A ref as the search returns it, before the second fetch fills it in (or
    # from a fixture predating it): it must fall through to the issue's own
    # comments, not read as a PR with no activity.
    issue = make_issue(
        1,
        created_days_ago=40,
        author=HUMAN,
        comment_events=[(6, HUMAN)],
        prs=[{"id": "PR_1", "number": 41, "state": "OPEN", "isDraft": False}],
    )
    assert index([issue])[k(1)].age_days == 6


def test_no_human_activity_falls_back_to_updated_at() -> None:
    # A bot opened it and only bots have spoken: nothing human to anchor on, so
    # the row reads updatedAt — the same accepted hole D11 leaves for PRs.
    issue = make_issue(
        1,
        updated_days_ago=2,
        created_days_ago=90,
        author=BOT,
        comment_events=[(2, BOT)],
    )
    assert index([issue])[k(1)].age_days == 2


def test_context_ancestor_carries_no_age_and_never_floats_its_subtree() -> None:
    # The epic's updatedAt bumped today (a sub-issue changed), but it is fetched
    # without activity fields, so it has no human move to offer. Its cluster
    # must rank on #11's 30 days, below the standalone #3 at 10.
    epic = make_issue(10, title="Epic", updated_days_ago=0)
    idx = index(
        [
            make_issue(
                11, parent=epic, updated_days_ago=30, created_days_ago=30, author=HUMAN
            ),
            make_issue(3, updated_days_ago=10, created_days_ago=10, author=HUMAN),
        ]
    )
    assert (idx[k(10)].age_days, idx[k(10)].is_stale) == (None, False)
    assert [n.row.number for n in model.build_forest(idx)] == [3, 10]


def test_ordering_follows_the_human_move_not_updated_at() -> None:
    # #1 was bot-bumped yesterday but no human has moved it in 30 days; #2 had
    # a human comment 10 days ago. Active-first must put #2 first.
    bumped = make_issue(1, updated_days_ago=1, created_days_ago=30, author=HUMAN)
    discussed = make_issue(
        2,
        updated_days_ago=10,
        created_days_ago=30,
        author=HUMAN,
        comment_events=[(10, HUMAN)],
    )
    forest = model.build_forest(index([bumped, discussed]))
    assert [n.row.number for n in forest] == [2, 1]


# --- index: owned issues + context ancestors ---------------------------------


def test_index_materializes_unowned_ancestor_as_context() -> None:
    epic = make_issue(
        10,
        title="Epic",
        sub_total=3,
        sub_completed=1,
        labels=["a", "b"],
        labels_total=9,
    )
    idx = index([make_issue(11, parent=epic)])
    assert set(idx) == {k(10), k(11)}
    assert idx[k(11)].mine is True
    assert idx[k(10)].mine is False  # ancestor not assigned to me
    assert idx[k(10)].labels == []  # context nodes carry no labels
    assert idx[k(10)].labels_hidden == 0  # ...and never grow a +N tail
    assert idx[k(10)].sub_total == 3  # but do carry their rollup
    assert idx[k(11)].parent_number == 10


def test_owned_parent_is_not_overwritten_by_context() -> None:
    # #10 is both assigned to me AND the parent of #11 -> stays mine.
    epic_ctx = make_issue(10, title="Epic")
    idx = index(
        [make_issue(10, title="Epic", sub_total=2), make_issue(11, parent=epic_ctx)]
    )
    assert idx[k(10)].mine is True
    assert idx[k(10)].sub_total == 2


def test_two_level_ancestor_chain_is_walked() -> None:
    grandparent = make_issue(100, title="Program")
    parent = make_issue(10, title="Epic", parent=grandparent)
    idx = index([make_issue(11, parent=parent)])
    assert set(idx) == {k(11), k(10), k(100)}
    assert idx[k(10)].parent_number == 100
    assert idx[k(100)].parent_number is None


# --- index: repo-qualified identity -------------------------------------------


def test_index_keeps_same_number_distinct_across_repos() -> None:
    idx = index([make_issue(12, repo="repo-a"), make_issue(12, repo="repo-b")])
    assert set(idx) == {("repo-a", 12), ("repo-b", 12)}
    assert idx[("repo-a", 12)].repo == "repo-a"
    assert idx[("repo-b", 12)].repo == "repo-b"


def test_row_repo_falls_back_to_queried_repo_when_payload_omits_repository() -> None:
    idx = index([make_issue(1)], repo="fallback-org/fallback-repo")
    assert idx[k(1, repo="fallback-org/fallback-repo")].repo == (
        "fallback-org/fallback-repo"
    )


def test_cross_repo_ancestor_is_not_materialized_and_child_becomes_root() -> None:
    # The ancestor lives in a different repo than the owned child -- hierarchy
    # in this tool is repository-local, so it must not be pulled in as context,
    # and the walk must not continue further up past it either.
    epic = make_issue(10, title="Epic", repo="other-org/other-repo")
    idx = index([make_issue(11, parent=epic)])  # child defaults to REPO
    assert set(idx) == {k(11)}
    # A cross-repo parent is nulled at row construction: a bare number from
    # another repo must never survive into a repo-qualified index.
    assert idx[k(11)].parent_number is None

    forest = model.build_forest(idx)
    assert [n.row.number for n in forest] == [11]
    assert forest[0].children == []


def test_cross_repo_parent_number_cannot_link_to_unrelated_same_number_issue() -> None:
    # REPO happens to contain its own (unrelated, owned) #10, while #11's real
    # parent is #10 in *another* repo. #11 must be a root -- linking it under
    # REPO#10 would be a false hierarchy from exactly the number-collision
    # class repo-qualified identity exists to eliminate.
    cross_repo_epic = make_issue(10, title="Epic", repo="other-org/other-repo")
    idx = index(
        [
            make_issue(10, title="Unrelated local #10"),
            make_issue(11, parent=cross_repo_epic),
        ]
    )
    assert set(idx) == {k(10), k(11)}
    assert idx[k(11)].parent_number is None

    forest = model.build_forest(idx)
    assert sorted(n.row.number for n in forest) == [10, 11]  # both roots
    assert all(n.children == [] for n in forest)


def test_materialized_ancestor_with_cross_repo_parent_records_no_parent() -> None:
    # The context ancestor #10 is same-repo (so it *is* materialized), but its
    # own parent lives elsewhere -- the ancestor row must not carry that bare
    # number either; the same collision hazard exists one level up.
    grandparent = make_issue(100, title="Program", repo="other-org/other-repo")
    parent = make_issue(10, title="Epic", parent=grandparent)
    idx = index([make_issue(11, parent=parent)])
    assert set(idx) == {k(11), k(10)}
    assert idx[k(10)].parent_number is None


def test_assignees_parsed_from_payload() -> None:
    idx = index([make_issue(1, assignees=["alice", "bob"])])
    assert idx[k(1)].assignees == ["alice", "bob"]


def test_assignees_default_to_empty_when_absent() -> None:
    idx = index([make_issue(1)])  # no "assignees" key at all
    assert idx[k(1)].assignees == []


# --- owner-view classification (mine / context set independently) ------------


def test_ancestors_are_context_rows_and_fetched_are_not() -> None:
    epic = make_issue(10, title="Epic")
    idx = index([make_issue(11, parent=epic)])
    assert idx[k(10)].context is True and idx[k(10)].mine is False
    assert idx[k(11)].context is False and idx[k(11)].mine is True


def test_build_index_login_none_marks_all_fetched_mine() -> None:
    # The yours-view query already filtered to my assignments, so a fetched row
    # is mine even if the (clipped) assignees list doesn't happen to contain me.
    idx = index([make_issue(1, assignees=["someone-else"])])  # login defaults None
    assert idx[k(1)].mine is True


def test_build_index_login_computes_mine_from_assignees() -> None:
    idx = index(
        [make_issue(1, assignees=["me"]), make_issue(2, assignees=["other"])],
        login="me",
    )
    assert idx[k(1)].mine is True
    assert idx[k(2)].mine is False
    assert idx[k(2)].assignees == ["other"]  # fetched rows keep their assignees


def test_row_class_resolves_all_four_classes() -> None:
    epic = make_issue(10, title="Epic")
    idx = index(
        [
            make_issue(1, assignees=["me"]),
            make_issue(2, assignees=["other"]),
            make_issue(3, assignees=[]),
            make_issue(11, parent=epic, assignees=["me"]),
        ],
        login="me",
    )
    assert model.row_class(idx[k(1)]) == model.ROW_MINE
    assert model.row_class(idx[k(2)]) == model.ROW_OTHERS
    assert model.row_class(idx[k(3)]) == model.ROW_UNASSIGNED
    assert model.row_class(idx[k(10)]) == model.ROW_CONTEXT  # materialized ancestor


def test_cross_repo_guard_stops_walk_even_if_grandparent_would_match() -> None:
    # #100 is (were it reached) in the same repo as the owned child, but the
    # walk must stop at the first mismatch (#10) and never even look at it.
    grandparent = make_issue(100, title="Program")
    parent = make_issue(
        10, title="Epic", repo="other-org/other-repo", parent=grandparent
    )
    idx = index([make_issue(11, parent=parent)])
    assert set(idx) == {k(11)}


# --- forest: shape and ordering ----------------------------------------------


def test_forest_roots_sorted_active_first() -> None:
    forest = model.build_forest(
        index([make_issue(3, updated_days_ago=5), make_issue(1, updated_days_ago=100)])
    )
    assert [n.row.number for n in forest] == [3, 1]


def test_group_floats_by_freshest_member_not_parent_age() -> None:
    # Context parent #10 is itself stale (40d) but its child #11 is fresh (1d);
    # a standalone #3 is 10d. The #10 group must outrank #3 via its fresh child.
    parent = make_issue(10, title="Epic", updated_days_ago=40)
    forest = model.build_forest(
        index(
            [
                make_issue(11, parent=parent, updated_days_ago=1),
                make_issue(3, updated_days_ago=10),
            ]
        )
    )
    assert [n.row.number for n in forest] == [10, 3]
    flat = [n.row.number for n in model.flatten(forest)]
    assert flat == [10, 11, 3]  # child nested under its parent
    assert forest[0].children[0].row.number == 11
    assert forest[0].depth == 0 and forest[0].children[0].depth == 1


def test_children_sorted_active_first_within_parent() -> None:
    parent = make_issue(10, title="Epic", updated_days_ago=5)
    forest = model.build_forest(
        index(
            [
                make_issue(11, parent=parent, updated_days_ago=2),
                make_issue(12, parent=parent, updated_days_ago=40),
            ]
        )
    )
    (root,) = forest
    assert [c.row.number for c in root.children] == [11, 12]


def test_subtree_of_only_undated_nodes_sorts_last() -> None:
    # A standalone dated issue (#3) must outrank a subtree with no timestamps.
    parent = make_issue(10, title="Epic", updated_days_ago=None)
    forest = model.build_forest(
        index(
            [
                make_issue(11, parent=parent, updated_days_ago=None),
                make_issue(3, updated_days_ago=100),
            ]
        )
    )
    assert [n.row.number for n in forest] == [3, 10]


# --- group_by_repo -------------------------------------------------------------


def test_group_by_repo_orders_by_freshest_member_and_builds_correct_trees() -> None:
    # repo-x's group-floating parent is stale (40d) but its child is fresh (1d),
    # so repo-x (min age 1) must outrank repo-y (min age 10).
    epic = make_issue(10, title="Epic", repo="repo-x", updated_days_ago=40)
    idx = index(
        [
            make_issue(11, repo="repo-x", parent=epic, updated_days_ago=1),
            make_issue(20, repo="repo-y", updated_days_ago=10),
        ]
    )
    sections = model.group_by_repo(idx)
    assert [name for name, _ in sections] == ["repo-x", "repo-y"]

    repo_x_forest = sections[0][1]
    assert [n.row.number for n in repo_x_forest] == [10]
    assert repo_x_forest[0].children[0].row.number == 11

    repo_y_forest = sections[1][1]
    assert [n.row.number for n in repo_y_forest] == [20]


def test_group_by_repo_ties_broken_alphabetically() -> None:
    idx = index(
        [
            make_issue(1, repo="repo-b", updated_days_ago=5),
            make_issue(2, repo="repo-a", updated_days_ago=5),
        ]
    )
    sections = model.group_by_repo(idx)
    assert [name for name, _ in sections] == ["repo-a", "repo-b"]


def test_group_by_repo_all_undated_repo_sorts_last() -> None:
    idx = index(
        [
            make_issue(1, repo="repo-a", updated_days_ago=None),
            make_issue(2, repo="repo-b", updated_days_ago=5),
        ]
    )
    sections = model.group_by_repo(idx)
    assert [name for name, _ in sections] == ["repo-b", "repo-a"]


# --- sprint view -------------------------------------------------------------


def make_item(
    number: int,
    *,
    repo: str = "an-org/a-repo",
    typename: str = "Issue",
    title: str = "Item",
    assignees: list[str] | None = None,
    status: str | None = "Backlog",
    iteration: str | None = "Sprint 7",
    updated_days_ago: int | None = 0,
    sub_total: int = 0,
    sub_completed: int = 0,
    prs: list[dict[str, Any]] | None = None,
    created_days_ago: int | None = None,
    author: dict[str, Any] | None = None,
) -> dict[str, Any]:
    content: dict[str, Any] = {"__typename": typename}
    if typename == "Issue":
        content.update(
            {
                "number": number,
                "title": title,
                "url": f"https://github.com/{repo}/issues/{number}",
                "updatedAt": _ts(updated_days_ago),
                "state": "OPEN",
                "repository": {"nameWithOwner": repo},
                "assignees": {"nodes": [{"login": a} for a in (assignees or [])]},
                "labels": {"nodes": []},
                "comments": {"totalCount": 0},
                "subIssuesSummary": {"total": sub_total, "completed": sub_completed},
                "parent": None,
                "closedByPullRequestsReferences": {"nodes": prs or []},
            }
        )
        if created_days_ago is not None:
            content["createdAt"] = _ts(created_days_ago)
            content["author"] = author
    item: dict[str, Any] = {"content": content}
    item["status"] = {"name": status} if status is not None else None
    item["iteration"] = {"title": iteration} if iteration is not None else None
    return item


def sprint(items: list[dict[str, Any]], *, login: str = "me", **kwargs: Any):
    return model.build_sprint_view(
        items,
        login=login,
        repo=kwargs.pop("repo", "an-org/a-repo"),
        now=NOW,
        stale_days=kwargs.pop("stale_days", 14),
        status_order=kwargs.pop("status_order", ()),
    )


def test_sprint_buckets_by_assignee() -> None:
    view = sprint(
        [
            make_item(1, assignees=["me"]),
            make_item(2, assignees=["other"]),
            make_item(3, assignees=[]),
            make_item(4, assignees=["other", "me"]),  # multi-assignee incl. me
        ]
    )
    assert [r.number for r in view.yours] == [4, 1]  # both mine, by number desc
    assert [r.number for r in view.others] == [2]
    assert [r.number for r in view.unassigned] == [3]


def test_strip_emoji_keeps_words() -> None:
    assert model.strip_emoji("🚀 Shipping") == "Shipping"
    assert model.strip_emoji("Backlog") == "Backlog"


def test_normalize_status_strips_emoji_and_casefolds() -> None:
    assert model.normalize_status("🚀 Priority") == "priority"
    assert model.normalize_status("PRIORITY") == "priority"
    assert model.normalize_status("priority") == "priority"


def test_status_rank_matches_configured_order_after_emoji_strip_and_casefold() -> None:
    # A user configures statusOrder as displayed ("Priority"); the raw board
    # name carries an emoji ("🚀 Priority") and different casing shows up too —
    # both must resolve to the same rank as an exact match would.
    order = ["Priority", "Backlog"]
    assert model.status_rank("🚀 Priority", order) == 0
    assert model.status_rank("PRIORITY", order) == 0
    assert model.status_rank("priority", order) == 0
    assert model.status_rank("Backlog", order) == 1
    assert model.status_rank("Mystery", order) == len(order)
    assert model.status_rank(None, order) == len(order)


def test_sprint_sorts_active_first_by_status_order() -> None:
    order = ["In progress", "In review", "Backlog"]
    view = sprint(
        [
            make_item(1, assignees=["me"], status="Backlog"),
            make_item(2, assignees=["me"], status="In progress"),
            make_item(3, assignees=["me"], status="In review"),
            make_item(4, assignees=["me"], status="Mystery"),  # unlisted -> last
        ],
        status_order=order,
    )
    assert [r.number for r in view.yours] == [2, 3, 1, 4]


def test_sprint_sorts_active_first_when_status_order_configured_as_displayed() -> None:
    # statusOrder is configured against what the terminal shows ("Priority"),
    # while the board's raw Status value still carries the emoji ("🚀 Priority").
    view = sprint(
        [
            make_item(1, assignees=["me"], status="Backlog"),
            make_item(2, assignees=["me"], status="🚀 Priority"),
        ],
        status_order=["Priority", "Backlog"],
    )
    assert [r.number for r in view.yours] == [2, 1]
    assert view.yours[0].status == "🚀 Priority"  # raw status preserved on the row


def test_sprint_drops_other_repos_and_non_issues() -> None:
    view = sprint(
        [
            make_item(1, assignees=["me"]),
            make_item(2, assignees=["me"], repo="an-org/other"),  # wrong repo
            make_item(3, typename="PullRequest"),  # not an issue
        ]
    )
    assert [r.number for r in view.yours] == [1]
    assert view.others == [] and view.unassigned == []


def test_sprint_title_from_first_item_and_status_preserved() -> None:
    view = sprint([make_item(1, assignees=["me"], status="🚀 Shipping")])
    assert view.title == "Sprint 7"
    assert view.yours[0].status == "🚀 Shipping"  # raw, emoji kept


def test_sprint_title_survives_repo_filter() -> None:
    # An active sprint whose only items are in another repo: no rows, but the
    # title is still known (so the CLI can say "empty sprint", not "no sprint").
    view = sprint([make_item(1, assignees=["me"], repo="an-org/other")])
    assert view.is_empty
    assert view.title == "Sprint 7"


def test_sprint_no_active_sprint_has_no_title() -> None:
    # No active iteration: the board's @current filter returns nothing at all.
    view = sprint([])
    assert view.is_empty
    assert view.title is None


def test_sprint_drops_items_missing_iteration_value() -> None:
    # Belt-and-braces (#2): an item without an iteration value wasn't matched by
    # the ``@current`` filter, so it must not render as the current sprint.
    view = sprint(
        [
            make_item(1, assignees=["me"], iteration="Sprint 7"),
            make_item(2, assignees=["me"], iteration=None),
        ]
    )
    assert [r.number for r in view.yours] == [1]


def test_sprint_empty_when_no_matching_items() -> None:
    view = sprint([make_item(1, typename="PullRequest")])
    assert view.is_empty


def test_sprint_staleness_reads_the_human_move() -> None:
    # The board query spreads the same ActivityFields, so a bot-bumped issue
    # reads stale on the sprint board exactly as it does in the issue views.
    view = sprint(
        [
            make_item(
                1,
                assignees=["me"],
                updated_days_ago=1,
                created_days_ago=40,
                author=HUMAN,
                prs=[_pr(9, "OPEN")],
            ),
            make_item(
                2,
                assignees=["me"],
                updated_days_ago=40,
                created_days_ago=40,
                author=HUMAN,
                prs=[_pr(10, "OPEN", commits=[(1, "alice")])],
            ),
        ]
    )
    rows = {row.number: row for row in view.yours}
    assert (rows[1].age_days, rows[1].is_stale) == (40, True)
    assert (rows[2].age_days, rows[2].is_stale) == (1, False)


# --- untrusted text -------------------------------------------------------------

HOSTILE_TITLE = (
    "Boring\x1b[2J\x1b[H title \x1b]8;;https://evil.example\x1b\\here\x1b]8;;\x1b\\"
)
HOSTILE_LABEL = "\x1b[31mbug\x1b[0m"


def test_issue_titles_and_labels_carry_no_control_characters() -> None:
    from plate.issues import render

    idx = index([make_issue(1, title=HOSTILE_TITLE, labels=[HOSTILE_LABEL, "ok"])])
    row = idx[(REPO, 1)]
    assert row.title == "Boring title here"
    assert row.labels == ["bug", "ok"]
    out = render.terminal_tree(model.build_forest(idx), use_color=False)
    assert "\x1b" not in out and "\x07" not in out
    assert "\x1b" not in render.markdown_tree(model.build_forest(idx))


def test_sprint_board_fields_carry_no_control_characters() -> None:
    view = sprint(
        [
            make_item(
                1,
                title=HOSTILE_TITLE,
                status="\x1b[31mIn progress\x1b[0m",
                iteration="Sprint\x1b[2J 7",
                assignees=["me"],
            )
        ]
    )
    assert view.title == "Sprint 7"
    assert view.yours[0].status == "In progress"
    assert "\x1b" not in view.yours[0].title
