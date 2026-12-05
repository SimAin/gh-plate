"""Tests for plate.retro.model — push chaining, commit collection from
compares and branch listings, owner attribution, and day bucketing."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from plate.retro import model

NOW = datetime(2026, 6, 19, 12, 0, tzinfo=UTC)  # a Friday


def _iso(days_ago: int) -> str:
    return (NOW - timedelta(days=days_ago)).isoformat().replace("+00:00", "Z")


def commit_ref(days_ago: int, owner: str = "acme") -> tuple[str, str]:
    return (owner, _iso(days_ago))


def opened(days_ago: int, repo: str = "acme/widget") -> dict[str, Any]:
    return {
        "repository_url": f"https://api.github.com/repos/{repo}",
        "created_at": _iso(days_ago),
    }


def closed(days_ago: int, repo: str = "acme/widget") -> dict[str, Any]:
    return {
        "repository_url": f"https://api.github.com/repos/{repo}",
        "closed_at": _iso(days_ago),
    }


def review_ref(days_ago: int, owner: str = "acme") -> tuple[str, str]:
    """One reviews-channel mark, as :func:`model.review_marks` returns them."""
    return (owner, _iso(days_ago))


def reviewed_pr(
    days_ago: list[int],
    repo: str = "acme/widget",
    number: int = 7,
    clipped: bool = False,
) -> dict[str, Any]:
    """One search node: a pull request with the viewer's reviews on it.

    ``clipped`` sets the reviews connection's ``hasPreviousPage`` — reviews by
    this author that ``last:`` could not reach.
    """
    return {
        "number": number,
        "repository": {"nameWithOwner": repo},
        "reviews": {
            "pageInfo": {"hasPreviousPage": clipped},
            "nodes": [{"submittedAt": _iso(day)} for day in days_ago],
        },
    }


def feed_event(days_ago: int, repo: str = "acme/widget") -> dict[str, Any]:
    """A plain feed event — the feed serves commit discovery only."""
    return {
        "type": "PushEvent",
        "repo": {"name": repo},
        "created_at": _iso(days_ago),
    }


def push(
    days_ago: int,
    repo: str = "acme/widget",
    ref: str = "refs/heads/feat/x",
    base: str = "a" * 8,
    head: str = "b" * 8,
) -> dict[str, Any]:
    return {
        "type": "PushEvent",
        "repo": {"name": repo},
        "created_at": _iso(days_ago),
        "payload": {"ref": ref, "before": base, "head": head},
    }


def create(
    days_ago: int,
    repo: str = "acme/widget",
    ref: str | None = "feat/new",
    ref_type: str = "branch",
) -> dict[str, Any]:
    return {
        "type": "CreateEvent",
        "repo": {"name": repo},
        "created_at": _iso(days_ago),
        "payload": {"ref": ref, "ref_type": ref_type},
    }


def compare_commit(
    days_ago: int,
    login: str = "user",
    sha: str = "",
    committer_email: str = "user@example.com",
) -> dict[str, Any]:
    return {
        "sha": sha or f"sha-{days_ago}-{login}",
        "author": {"login": login},
        "commit": {"committer": {"date": _iso(days_ago), "email": committer_email}},
    }


def sections(
    commits: list[tuple[str, str]] | None = None,
    prs: list[dict[str, Any]] | None = None,
    closed_prs: list[dict[str, Any]] | None = None,
    reviews: list[tuple[str, str]] | None = None,
    days: int = 14,
) -> list[model.RetroSection]:
    return model.build_sections(
        reviews or [], commits or [], prs or [], closed_prs or [], days, NOW
    )


def one_owner(
    commits: list[tuple[str, str]] | None = None,
    prs: list[dict[str, Any]] | None = None,
    closed_prs: list[dict[str, Any]] | None = None,
    reviews: list[tuple[str, str]] | None = None,
    days: int = 14,
) -> dict[str, model.RetroChannel]:
    built = sections(commits, prs, closed_prs, reviews, days)
    assert len(built) == 1
    return {channel.label: channel for channel in built[0].channels}


# --- push_groups -----------------------------------------------------------------


def test_push_groups_chain_per_branch_oldest_base_to_newest_head() -> None:
    events = [  # feed order: newest first
        push(0, base="c3", head="c4"),
        push(2, base="c1", head="c2"),
        push(1, repo="acme/other", base="x1", head="x2"),
    ]
    groups = {(g.repo, g.base, g.head): g for g in model.push_groups(events, 14, NOW)}
    assert ("acme/widget", "c1", "c4") in groups
    assert ("acme/other", "x1", "x2") in groups
    chained = groups[("acme/widget", "c1", "c4")]
    assert len(chained.push_stamps) == 2


def test_push_groups_split_by_branch_within_a_repo() -> None:
    events = [
        push(0, ref="refs/heads/feat/a"),
        push(0, ref="refs/heads/feat/b"),
    ]
    assert len(model.push_groups(events, 14, NOW)) == 2


def test_push_groups_drop_out_of_window_and_malformed_pushes() -> None:
    events = [
        push(14),  # outside a 14-day window
        {"type": "PushEvent", "repo": {"name": "acme/widget"}, "payload": {}},
        {"type": "PushEvent", "created_at": _iso(1), "payload": None},
        {"type": "IssuesEvent", "repo": {"name": "acme/widget"}, "created_at": _iso(1)},
    ]
    assert model.push_groups(events, 14, NOW) == []


def test_push_groups_expose_branch_and_compare_range() -> None:
    (group,) = model.push_groups([push(0, ref="refs/heads/feat/x")], 14, NOW)
    assert group.branch == "feat/x"
    assert group.compare_range == ("acme/widget", "a" * 8, "b" * 8)
    assert group.listing_target == ("acme/widget", "feat/x")
    (tag,) = model.push_groups([push(0, ref="refs/tags/v1")], 14, NOW)
    assert tag.branch is None  # nothing to list; the compare still runs
    assert tag.listing_target is None


def test_api_timestamp_uses_z_not_an_offset() -> None:
    assert model.api_timestamp(NOW) == "2026-06-19T12:00:00Z"
    assert model.api_timestamp(model.window_start(7, NOW)) == "2026-06-13T00:00:00Z"


def test_push_groups_see_a_created_branch_with_no_push() -> None:
    (group,) = model.push_groups([create(0, ref="feat/new")], 14, NOW)
    assert group.repo == "acme/widget"
    assert group.branch == "feat/new"
    assert group.compare_range is None  # a CreateEvent carries no shas
    assert group.push_stamps == []


def test_push_groups_merge_a_creation_with_its_later_pushes() -> None:
    events = [  # newest first: the push landed after the branch was created
        push(0, ref="refs/heads/feat/new", base="c1", head="c2"),
        create(1, ref="feat/new"),
    ]
    (group,) = model.push_groups(events, 14, NOW)
    assert group.compare_range == ("acme/widget", "c1", "c2")
    assert len(group.push_stamps) == 1


def test_push_groups_ignore_other_creations() -> None:
    events = [
        create(0, ref="v1", ref_type="tag"),
        create(0, ref=None, ref_type="repository"),
        create(14, ref="feat/old"),  # outside the window
    ]
    assert model.push_groups(events, 14, NOW) == []


# --- collect_commits ---------------------------------------------------------------


def _group(
    days_ago: list[int], repo: str = "acme/widget", ref: str = "refs/heads/feat/x"
) -> model.PushGroup:
    return model.PushGroup(
        repo=repo,
        ref=ref,
        base="a" * 8 if days_ago else None,
        head="b" * 8 if days_ago else None,
        push_stamps=[_iso(d) for d in days_ago],
    )


def test_compare_keeps_only_your_commits_with_their_dates() -> None:
    compare = {
        "commits": [
            compare_commit(1),
            compare_commit(2, login="alice"),
            {"sha": "s", "author": None, "commit": {}},
        ]
    }
    refs, unexpanded = model.collect_commits([_group([0])], [compare], [None], "user")
    assert refs == [("acme", _iso(1))]
    assert unexpanded == 0


def test_commits_github_made_for_you_are_not_counted() -> None:
    # A squash merge: authored by you, committed by GitHub on merge day. The
    # branch commits were already counted; the landing is the closed row's.
    squash = compare_commit(
        0, sha="squash", committer_email=model.GITHUB_COMMITTER_EMAIL
    )
    refs, unexpanded = model.collect_commits(
        [_group([0]), _group([0], ref="refs/heads/main")],
        [{"commits": [compare_commit(2)]}, {"commits": [squash]}],
        [None, [squash]],
        "user",
    )
    assert refs == [("acme", _iso(2))]
    assert unexpanded == 0


def test_a_commit_without_committer_details_still_counts() -> None:
    bare = {"sha": "bare", "author": {"login": "user"}, "commit": {}}
    refs, _ = model.collect_commits(
        [_group([0])], [{"commits": [bare]}], [None], "user"
    )
    assert refs == [("acme", None)]  # dropped later by the date parser, not here


def test_compare_dedupes_shas_across_branches() -> None:
    shared = compare_commit(1, sha="same-sha")
    refs, _ = model.collect_commits(
        [_group([0]), _group([0], ref="refs/heads/feat/y")],
        [{"commits": [shared]}, {"commits": [shared]}],
        [None, None],
        "user",
    )
    assert len(refs) == 1


def test_listing_adds_commits_the_compare_missed_and_dedupes_shared_shas() -> None:
    shared = compare_commit(2, sha="same-sha")
    refs, unexpanded = model.collect_commits(
        [_group([0])],
        [{"commits": [shared]}],
        [
            [
                shared,
                compare_commit(1, sha="listed-only"),
                compare_commit(1, login="alice"),
            ]
        ],
        "user",
    )
    assert refs == [("acme", _iso(2)), ("acme", _iso(1))]
    assert unexpanded == 0


def test_listing_alone_counts_a_created_branch() -> None:
    refs, unexpanded = model.collect_commits(
        [_group([])], [None], [[compare_commit(0)]], "user"
    )
    assert refs == [("acme", _iso(0))]
    assert unexpanded == 0


def test_listing_covers_a_branch_whose_compare_failed() -> None:
    refs, unexpanded = model.collect_commits(
        [_group([0, 3])], [None], [[compare_commit(1)]], "user"
    )
    assert refs == [("acme", _iso(1))]  # the real commits, not one per push
    assert unexpanded == 0


def test_an_empty_listing_does_not_rescue_a_failed_compare() -> None:
    # The branch exists but its tip carries none of your commits (reset by a
    # teammate, unlinked email): still an approximation, still reported.
    refs, unexpanded = model.collect_commits([_group([0, 3])], [None], [[]], "user")
    assert refs == [("acme", _iso(0)), ("acme", _iso(3))]
    assert unexpanded == 2


def test_both_sources_failing_falls_back_to_one_commit_per_push() -> None:
    refs, unexpanded = model.collect_commits([_group([0, 3])], [None], [None], "user")
    assert refs == [("acme", _iso(0)), ("acme", _iso(3))]
    assert unexpanded == 2
    note = model.unexpanded_note(unexpanded)
    assert note is not None and "2 pushes" in note
    assert model.unexpanded_note(0) is None


def test_a_created_branch_nobody_could_list_is_silently_empty() -> None:
    # No pushes were recorded, so there is nothing to approximate or report.
    assert model.collect_commits([_group([])], [None], [None], "user") == ([], 0)


# --- build_sections ----------------------------------------------------------------


def test_channels_come_in_display_order() -> None:
    section = sections(commits=[commit_ref(1)])[0]
    assert [c.label for c in section.channels] == [
        "reviews",
        "commits",
        "opened",
        "closed",
    ]


def test_activity_splits_by_repository_owner() -> None:
    built = sections(
        commits=[commit_ref(1, "acme"), commit_ref(2, "user")],
        prs=[opened(1, "acme/widget")],
        reviews=[review_ref(0, "acme")],
    )
    assert [section.owner for section in built] == ["acme", "user"]
    acme = {c.label: c for c in built[0].channels}
    personal = {c.label: c for c in built[1].channels}
    assert acme["commits"].total == 1
    assert acme["opened"].total == 1
    assert acme["reviews"].total == 1
    assert personal["commits"].total == 1
    assert personal["reviews"].total == 0


def test_sections_order_most_active_first_then_name() -> None:
    built = sections(
        commits=[commit_ref(1, "small")] + [commit_ref(1, "busy")] * 3,
        reviews=[review_ref(1, "also-small")],
    )
    assert [section.owner for section in built] == ["busy", "also-small", "small"]


def test_reviews_bucket_by_day_oldest_first() -> None:
    reviews = one_owner(reviews=[review_ref(0), review_ref(2), review_ref(2)])[
        "reviews"
    ]
    assert len(reviews.counts) == 14
    assert reviews.counts[-1] == 1  # today is the last entry
    assert reviews.counts[-3] == 2
    assert reviews.total == 3


def test_activity_outside_the_window_is_dropped() -> None:
    built = sections(commits=[commit_ref(14)], days=14)
    assert built == []  # a fully quiet owner is dropped
    oldest = one_owner(commits=[commit_ref(13)], days=14)["commits"]
    assert oldest.counts[0] == 1


def test_last_days_edges() -> None:
    labelled = one_owner(
        reviews=[review_ref(0)], commits=[commit_ref(5), commit_ref(9)]
    )
    assert labelled["reviews"].last_days == 0
    assert labelled["commits"].last_days == 5
    assert labelled["opened"].last_days is None


def test_totals_equal_the_sum_of_the_cells_and_the_section_total() -> None:
    built = sections(
        commits=[commit_ref(1), commit_ref(6)],
        prs=[opened(2)],
        closed_prs=[closed(1)],
        reviews=[review_ref(0), review_ref(1)],
    )
    section = built[0]
    for channel in section.channels:
        assert channel.total == sum(channel.counts)
    assert section.total == sum(channel.total for channel in section.channels)


def test_closed_prs_bucket_by_closed_day() -> None:
    channel = one_owner(closed_prs=[closed(0), closed(2)])["closed"]
    assert channel.counts[-1] == 1
    assert channel.counts[-3] == 1
    assert channel.total == 2


def test_closed_pr_opened_before_window_counts_in_closed_only() -> None:
    stale = {**opened(15), **closed(1)}  # opened before a 14-day window
    labelled = one_owner(closed_prs=[stale])
    assert labelled["opened"].total == 0
    assert labelled["closed"].total == 1


def test_pr_opened_and_closed_in_window_counts_once_in_each() -> None:
    item = {**opened(3), **closed(1)}  # both searches return it
    labelled = one_owner(prs=[item], closed_prs=[item])
    assert labelled["opened"].total == 1
    assert labelled["closed"].total == 1


def test_closed_prs_attribute_to_their_repository_owner() -> None:
    built = sections(closed_prs=[closed(1, "acme/widget"), closed(2, "user/personal")])
    assert [section.owner for section in built] == ["acme", "user"]
    for section in built:
        labelled = {c.label: c for c in section.channels}
        assert labelled["closed"].total == 1


def test_malformed_items_are_ignored() -> None:
    commits: list[tuple[str, Any]] = [commit_ref(1), ("acme", None), ("acme", "junk")]
    prs: list[dict[str, Any]] = [{"repository_url": "junk", "created_at": _iso(1)}]
    closed_prs: list[dict[str, Any]] = [
        {"repository_url": "junk", "closed_at": _iso(1)}
    ]
    labelled = one_owner(commits=commits, prs=prs, closed_prs=closed_prs)
    assert labelled["commits"].total == 1
    assert labelled["opened"].total == 0
    assert labelled["closed"].total == 0


def test_no_activity_yields_no_sections() -> None:
    assert sections() == []


def test_window_start_is_midnight_utc_of_the_oldest_day() -> None:
    start = model.window_start(14, NOW)
    assert start == datetime(2026, 6, 6, 0, 0, tzinfo=UTC)
    assert model.window_start(7, NOW).date() == NOW.date() - timedelta(days=6)


# --- reviews: records -> marks ---------------------------------------------------


def test_review_marks_keep_submissions_inside_the_window() -> None:
    marks = model.review_marks([reviewed_pr([0, 13])], 14, NOW)
    assert marks == [("acme", _iso(0)), ("acme", _iso(13))]


def test_review_marks_drop_submissions_before_the_window() -> None:
    # The search bound is padded by a day, so pre-window records do arrive.
    assert model.review_marks([reviewed_pr([14, 20])], 14, NOW) == []


def test_several_submissions_to_one_pr_on_one_day_count_once() -> None:
    # One pass over a PR submits one review per inline comment.
    pr = reviewed_pr([1, 1, 1])
    channel = one_owner(reviews=model.review_marks([pr], 14, NOW))["reviews"]
    assert channel.total == 1
    assert channel.counts[-2] == 1


def test_the_same_pr_on_two_days_counts_twice() -> None:
    channel = one_owner(reviews=model.review_marks([reviewed_pr([1, 3])], 14, NOW))[
        "reviews"
    ]
    assert channel.total == 2
    assert channel.counts[-2] == 1
    assert channel.counts[-4] == 1


def test_two_prs_reviewed_the_same_day_count_separately() -> None:
    pair = [reviewed_pr([1], number=1), reviewed_pr([1], number=2)]
    channel = one_owner(reviews=model.review_marks(pair, 14, NOW))["reviews"]
    assert channel.total == 2
    assert channel.counts[-2] == 2


def test_marks_attribute_to_the_repository_owner() -> None:
    nodes = [
        reviewed_pr([1], repo="acme/widget", number=1),
        reviewed_pr([1], repo="user/toy", number=2),
    ]
    assert model.review_marks(nodes, 14, NOW) == [("acme", _iso(1)), ("user", _iso(1))]


def test_the_same_number_in_two_repos_is_two_pull_requests() -> None:
    nodes = [
        reviewed_pr([1], repo="acme/widget", number=7),
        reviewed_pr([1], repo="acme/gadget", number=7),
    ]
    assert len(model.review_marks(nodes, 14, NOW)) == 2


def test_malformed_review_nodes_are_ignored() -> None:
    nodes: list[dict[str, Any]] = [
        {"number": 1},  # no repository
        {"repository": {"nameWithOwner": "acme/widget"}},  # no number
        {"number": 2, "repository": {"nameWithOwner": "junk"}},  # no owner part
        {"number": 3, "repository": {"nameWithOwner": "acme/widget"}},  # no reviews
        {
            "number": 4,
            "repository": {"nameWithOwner": "acme/widget"},
            "reviews": {"nodes": [{"submittedAt": None}, {}]},
        },
        reviewed_pr([1], number=5),
    ]
    assert model.review_marks(nodes, 14, NOW) == [("acme", _iso(1))]


def test_review_search_since_pads_the_window_start_by_a_day() -> None:
    start = model.window_start(14, NOW)
    assert model.review_search_since(start) == "2026-06-05"  # window starts 06-06


# --- honesty notes ---------------------------------------------------------------


def test_short_feed_always_covers_the_window() -> None:
    assert model.coverage_note([feed_event(1)], 14, NOW, feed_cap=300) is None


def test_capped_feed_reaching_past_the_window_is_covered() -> None:
    events = [feed_event(20)] * 300  # all of them predate a 14-day window
    assert model.coverage_note(events, 14, NOW, feed_cap=300) is None


def test_capped_feed_short_of_the_window_warns() -> None:
    events = [feed_event(3)] * 300  # 300 events, none older than 3 days
    note = model.coverage_note(events, 14, NOW, feed_cap=300)
    assert note is not None
    assert "commit counts" in note
    assert "review" not in note  # the feed does not back the reviews row


def test_one_stray_old_event_does_not_vouch_for_the_window() -> None:
    # The feed is not chronological, so a lone out-of-order event must not
    # be allowed to vouch for the window.
    events = [feed_event(3)] * 299 + [feed_event(90)]
    note = model.coverage_note(events, 14, NOW, feed_cap=300)
    assert note is not None


def test_two_pre_window_events_do_vouch_for_the_window() -> None:
    events = [feed_event(3)] * 298 + [feed_event(90)] * 2
    assert model.coverage_note(events, 14, NOW, feed_cap=300) is None


def test_review_cap_note_warns_when_the_clip_hides_in_window_reviews() -> None:
    crowded = reviewed_pr([1] * 3, clipped=True)  # every review read in-window
    note = model.review_cap_note([crowded], 14, NOW, per_pr=3)
    assert note is not None
    assert "1 pull request may have earlier review days" in note


def test_review_cap_note_silent_when_a_pr_holds_exactly_the_cap() -> None:
    # A full page is not a clip: the connection reached the author's oldest
    # review, so there is nothing behind it to miss.
    full = reviewed_pr([1] * 3, clipped=False)
    assert model.review_cap_note([full], 14, NOW, per_pr=3) is None


def test_review_cap_note_silent_below_the_cap() -> None:
    assert model.review_cap_note([reviewed_pr([1, 2])], 14, NOW, per_pr=3) is None


def test_review_cap_note_silent_when_the_oldest_read_predates_the_window() -> None:
    # Clipped, but the page reaches past the window's start, so no in-window
    # submission can be hiding behind it.
    reaching = reviewed_pr([1, 2, 20], clipped=True)
    assert model.review_cap_note([reaching], 14, NOW, per_pr=3) is None


def test_review_cap_note_silent_when_the_connection_omits_page_info() -> None:
    assert model.review_cap_note([{"reviews": {}}], 14, NOW, per_pr=3) is None


def test_review_cap_note_counts_each_clipped_pull_request() -> None:
    nodes = [
        reviewed_pr([1] * 2, number=1, clipped=True),
        reviewed_pr([1] * 2, number=2, clipped=True),
    ]
    note = model.review_cap_note(nodes, 14, NOW, per_pr=2)
    assert note is not None and "2 pull requests" in note


def test_truncation_note_only_when_search_clipped() -> None:
    note = model.truncation_note("PRs opened", 1000, 1500)
    assert note is not None and "1000 of 1500 PRs opened" in note
    assert model.truncation_note("PRs opened", 30, 30) is None
