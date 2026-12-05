"""The ``retro`` subcommand: a retrospective of your own GitHub activity.

Thin wiring layer: parse the flags, fetch the activity sources, hand
them to the model to bucket by owner and the renderer to format. Needs no
repo and no checkout — it runs from anywhere ``gh`` is authenticated.
"""

from __future__ import annotations

import argparse
from datetime import UTC, datetime

from plate.core import config, flags, gh, jsonout
from plate.core.gh import PlateError
from plate.core.render import color_enabled, print_notes

from . import github, render
from .model import (
    DEFAULT_DAYS,
    MAX_DAYS,
    MIN_DAYS,
    api_timestamp,
    build_sections,
    collect_commits,
    coverage_note,
    push_groups,
    review_cap_note,
    review_marks,
    review_search_since,
    truncation_note,
    unexpanded_note,
    window_start,
)


def _days_in_range(value: str) -> int:
    parsed = int(value)
    if not MIN_DAYS <= parsed <= MAX_DAYS:
        raise argparse.ArgumentTypeError(
            f"must be between {MIN_DAYS} and {MAX_DAYS}, got '{value}'"
        )
    return parsed


def add_parser(subparsers: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Register the ``retro`` subparser (with its flags) on ``subparsers``."""
    retro = subparsers.add_parser(
        "retro",
        help="A day-by-day retrospective of your own GitHub activity — "
        "reviews, commits, PRs opened and closed — split by repository owner.",
        description="A day-by-day retrospective of your own GitHub activity "
        "(reviews, commits, PRs opened and closed), private repositories "
        "included, "
        "split into one panel per repository owner so work and personal "
        "activity read separately. Needs no repository checkout.",
        parents=[flags.output()],
    )
    retro.add_argument(
        "--days",
        type=_days_in_range,
        default=DEFAULT_DAYS,
        help=f"Window size in days ({MIN_DAYS}-{MAX_DAYS}). "
        f"Defaults to {DEFAULT_DAYS}.",
    )


def run(args: argparse.Namespace, _cfg: config.Config) -> int:
    # No config-driven behaviour here; the parameter keeps the runner signature
    # uniform for plate.cli's registry.
    login = gh.current_login()
    if login is None:
        raise PlateError(
            "Could not determine your GitHub login (is `gh` authenticated?).\n"
            "The retro view reads your own activity and cannot run without it."
        )

    now = datetime.now(UTC)
    start = window_start(args.days, now)
    since_date = start.date().isoformat()
    # The retro is the slowest view — a couple of dozen calls — so the
    # fetches paint a stderr status line; clear it before anything prints.
    try:
        events = github.fetch_events(login)
        groups = push_groups(events, args.days, now)
        compares = github.fetch_compares([group.compare_range for group in groups])
        listings = github.fetch_branch_commits(
            [group.listing_target for group in groups], login, api_timestamp(start)
        )
        commit_refs, unexpanded = collect_commits(groups, compares, listings, login)
        reviewed, reviewed_total = github.fetch_reviews(
            login, review_search_since(start)
        )
        opened_items, opened_total = github.fetch_opened(login, since_date)
        closed_items, closed_total = github.fetch_closed(login, since_date)
    finally:
        gh.progress_clear()
    review_refs = review_marks(reviewed, args.days, now)
    sections = build_sections(
        review_refs, commit_refs, opened_items, closed_items, args.days, now
    )
    notes = [
        note
        for note in (
            truncation_note("PRs reviewed", len(reviewed), reviewed_total),
            truncation_note("PRs opened", len(opened_items), opened_total),
            truncation_note("PRs closed", len(closed_items), closed_total),
            coverage_note(events, args.days, now, github.EVENTS_FEED_CAP),
            review_cap_note(reviewed, args.days, now, github.REVIEWS_PER_PR),
            unexpanded_note(unexpanded),
        )
        if note
    ]

    if args.format == "json":
        return jsonout.emit(
            command="retro",
            view="retro",
            now=now,
            login=login,
            notes=notes,
            data={"days": args.days, "sections": sections},
        )

    # The notes print on every path, empty result included: a window that
    # renders nothing because the caps clipped everything in it is exactly
    # when the reader needs to be told the count is partial.
    if not sections:
        print(f"No activity found in the last {args.days} days.")
    elif args.format == "markdown":
        print(render.markdown_table(sections, args.days))
    else:
        print(render.panel(sections, args.days, now, color_enabled(args.color)))

    print_notes(notes)
    return 0
