"""Issue-domain GitHub fetches: the Issues search and Projects v2 board GraphQL.

Builds on :mod:`plate.core.gh` for the shared ``gh``/``git`` plumbing
(:func:`~plate.core.gh.run_command`, :class:`~plate.core.gh.PlateError`) — this
module owns everything issue-and-sprint specific: the search queries,
pagination, and board-field validation. No other issues-domain module shells
out.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from plate.core import gh
from plate.core.text import compact_text

from .model import normalize_status, strip_emoji

# ``ActivityFields`` is everything the human-move signal reads off an issue
# (D17): its opening post and latest comments, plus each linked PR's last
# commit, review and comment — the same three activity sources D11 reads off a
# PR. The Issues search and the board query both spread it, so staleness reads
# the same however an issue reached the view. GraphQL fragments are per
# document, so each query string carries its own copy of this text.
#
# Five issue comments, not one: a single bot comment (a stale-bot nudge, a CI
# report) would otherwise hide the human comment beneath it, and the issue
# would read as old as its opening post. The linked PRs keep D11's
# ``last: 1``: they have three sources between them, and any deeper nesting
# multiplies across up to ten PRs per issue. ``totalCount`` rides along for
# the Cmt column.
_ACTIVITY_FRAGMENT = """
fragment ActivityFields on Issue {
  createdAt
  author { login __typename }
  comments(last: 5) {
    totalCount
    nodes { createdAt author { login __typename } }
  }
  closedByPullRequestsReferences(first: 10, includeClosedPrs: true) {
    nodes {
      number state isDraft
      commits(last: 1) { nodes { commit { committedDate author { user { login } } } } }
      reviews(last: 1) { nodes { submittedAt author { login __typename } } }
      comments(last: 1) { nodes { createdAt author { login __typename } } }
    }
  }
}
"""

# One repo-wide query, filtered to the current user server-side. Sub-issue
# fields (``parent``, ``subIssuesSummary``) are GraphQL-only — they are not in
# the ``gh issue list --json`` REST field set — which is why this is GraphQL
# from day one. ``gh.search_paginated_with_viewer`` sets ``$pageSize`` (at most
# 100) and paginates via ``endCursor``.
#
# ``viewer { login }`` is a root field beside ``search``: the search string
# filters with ``assignee:@me`` while the concrete login (which the owner and
# sprint views need for yours/others grouping) comes back in the same round
# trip — no separate ``gh api user`` call, no cache, no staleness.
#
# The ``parent`` chain is fetched three levels deep so the tree view can place
# each owned issue under its (possibly un-owned) ancestors from this single
# query. Trees deeper than that lose their topmost ancestors — fine for the
# shallow epic→task hierarchies this targets.
#
# ``repository { nameWithOwner }`` is on ``NodeFields`` — every node, owned
# issue *and* ancestor alike — because a parent can live in a different repo
# than its child (GitHub's native sub-issues allow cross-repo hierarchy). The
# owner-wide view (issue #43) spans repos by construction, so every node needs
# a repo-qualified identity, and the model's hierarchy guard needs it on
# ancestors too, to detect a parent living outside the repo(s) being viewed.
# Inert on today's single-repo view: every node already shares one repo, so
# this field changes nothing observable yet.
#
# ``assignees(first: 10)`` is fetched on owned issues only, not on
# ``NodeFields`` — context ancestors are pulled in for breadcrumbs, not for
# who holds them, the same reasoning that already keeps ``labels``/PR refs
# owned-only. The owner-wide view renders them; every view carries them in
# ``IssueRow.assignees`` and so in ``--format json``.
#
# ``closedByPullRequestsReferences`` (with ``includeClosedPrs``) gives the
# "fix in flight" signal — the PRs linked to an issue, with state + draft flag.
# It is fetched only on owned issues, not on context ancestors, which carry no
# PR marker. ``includeClosedPrs: true`` deliberately returns closed/merged PRs
# too so the renderer can distinguish a live fix from a landed or dead one. It
# lives in ``ActivityFields`` (above) with the issue's comments.
ISSUE_QUERY = (
    _ACTIVITY_FRAGMENT
    + """
fragment NodeFields on Issue {
  number
  title
  url
  updatedAt
  subIssuesSummary { total completed }
  repository { nameWithOwner }
}
query($q: String!, $pageSize: Int!, $endCursor: String) {
  viewer { login }
  search(query: $q, type: ISSUE, first: $pageSize, after: $endCursor) {
    issueCount
    pageInfo { hasNextPage endCursor }
    nodes {
      ... on Issue {
        ...NodeFields
        ...ActivityFields
        labels(first: 10) { totalCount nodes { name } }
        assignees(first: 10) { nodes { login } }
        parent {
          ...NodeFields
          parent {
            ...NodeFields
            parent { ...NodeFields }
          }
        }
      }
    }
  }
}
"""
)


def _search_issues(
    query_str: str, limit: int, error_context: str
) -> tuple[list[dict[str, Any]], int, str | None]:
    """Run :data:`ISSUE_QUERY` against ``query_str``, paginating as needed.

    A thin delegate to :func:`plate.core.gh.search_paginated_with_viewer`
    (the shared cursor loop), binding the issue-domain GraphQL document.
    Shared by :func:`fetch_assigned_issues` (repo-scoped) and
    :func:`fetch_owner_issues` (owner-scoped) — both are the same Issues
    search under ``ISSUE_QUERY``, differing only in the qualifiers they
    build. ``error_context`` is interpolated into the failure message
    (e.g. a repo or an owner name).

    Returns ``(issues, total, viewer)`` where ``total`` is the server's own
    count (used only for the truncation note) — see :func:`fetch_owner_issues`
    for why this can exceed what pagination ever delivers — and ``viewer`` is
    the authenticated login from the document's ``viewer { login }`` root.
    """
    return gh.search_paginated_with_viewer(ISSUE_QUERY, query_str, limit, error_context)


def fetch_assigned_issues(
    repo: str, limit: int, *, assignee: str = "@me"
) -> tuple[list[dict[str, Any]], int, str | None]:
    """Open issues assigned to ``assignee`` in ``repo``, paginating as needed.

    ``assignee`` defaults to GitHub's ``@me`` search token, so no concrete
    login is needed up front — the viewer's login comes back in the same
    round trip instead. An explicit login (a future ``--assignee``) slots in
    unchanged as ``assignee:LOGIN``.

    Returns ``(issues, total_assigned, viewer)`` where ``total_assigned`` is
    the server's own count (used only for the truncation note) and ``viewer``
    is the authenticated login.
    """
    query_str = f"repo:{repo} is:issue is:open assignee:{assignee}"
    return _search_issues(query_str, limit, repo)


def owner_search_query(
    owner: str, owner_type: str, *, assignee: str | None = None
) -> str:
    """The GitHub Issues search string for every open issue across ``owner``.

    ``owner_type`` (``"organization"`` or ``"user"`` — the same vocabulary as
    ``config.ProjectConfig.owner_type``) picks the qualifier: an organization
    is searched with ``org:OWNER``, a user account with ``user:OWNER``. When
    ``assignee`` is given (``@me`` for the ``--mine`` flag, or a concrete
    login), an ``assignee:`` term narrows the search to issues assigned to
    them, mirroring :func:`fetch_assigned_issues`'s single-repo query but
    scoped to every repo the owner has instead of one.

    ``archived:false`` excludes archived repos by design — an archived repo
    is done, and its issues are not live work for an owner-wide "what needs
    attention" view. ``sort:updated-desc`` makes the result deterministic and,
    when the owner has more issues than fit in one page or under ``--limit``,
    drops the least recently *updated* rather than an arbitrary subset. It is
    the nearest the search API gets to the active-first ethos (D1, D6): the
    human move staleness reads (D17) is not a field anything can sort on, so an
    issue kept fresh only by its linked PR's commits sorts late here and is
    among the first dropped.
    """
    qualifier = "org" if owner_type == "organization" else "user"
    query_str = f"{qualifier}:{owner} is:issue is:open archived:false sort:updated-desc"
    if assignee:
        query_str += f" assignee:{assignee}"
    return query_str


def fetch_owner_issues(
    owner: str, owner_type: str, limit: int, *, assignee: str | None = None
) -> tuple[list[dict[str, Any]], int, str | None]:
    """Open issues across every repo ``owner`` has, paginating as needed.

    Builds the search string via :func:`owner_search_query` and delegates to
    :func:`_search_issues` — the same ``ISSUE_QUERY`` shape as the single-repo
    view, just scoped to an owner instead of one ``repo:``.

    Returns ``(issues, total, viewer)``. ``viewer`` is the authenticated
    login from the query's ``viewer { login }`` root — the owner view needs
    it for yours/others grouping even when ``assignee`` is unset. ``total``
    is the server's own count. GitHub's search API caps any single query at
    1000 results, so for a large owner ``total`` can exceed what pagination
    can ever retrieve — it is not only ever the true count clipped by
    ``limit``. The CLI compares ``len(issues) < total`` to report "showing X
    of Y" honestly regardless of which ceiling — ``limit`` or GitHub's own
    1000-result cap — did the truncating.
    """
    query_str = owner_search_query(owner, owner_type, assignee=assignee)
    return _search_issues(query_str, limit, owner)


# Sprint view: one Projects v2 board, filtered server-side to its *current*
# iteration. The board's ``items(query:)`` argument takes the same filter syntax
# as the board search bar, and ``<field>:@current`` resolves the active iteration
# from its dates GitHub-side — so we fetch only the current sprint (a handful of
# items) in one page, with no client-side date math. ``content`` carries the full
# Issue (the same fields the yours-view uses) and ``fieldValueByName`` reads the
# board's Status + Iteration values. The board can span repos, so the model
# filters items to the requested repo; PR/draft items are dropped there too.
# ``viewer { login }`` rides along as a second root field — the sprint view
# groups yours/others by the concrete login, fetched here in the same round
# trip instead of via a separate ``gh api user`` call.
def _sprint_query(
    owner: str, owner_type: str, number: int, sprint_field: str, status_field: str
) -> str:
    root = "organization" if owner_type == "organization" else "user"
    # ``json.dumps`` yields a valid GraphQL string literal (quoted + escaped), so
    # an owner or field name containing a quote can't break out of the query. The
    # number is an int, safe to interpolate directly.
    owner_lit = json.dumps(owner)
    status_lit = json.dumps(status_field)
    sprint_lit = json.dumps(sprint_field)
    return f"""{_ACTIVITY_FRAGMENT}
query($q: String!, $endCursor: String) {{
  viewer {{ login }}
  {root}(login: {owner_lit}) {{
    projectV2(number: {number}) {{
      items(first: 100, after: $endCursor, query: $q) {{
        pageInfo {{ hasNextPage endCursor }}
        nodes {{
          content {{
            __typename
            ... on Issue {{
              number title url updatedAt state
              repository {{ nameWithOwner }}
              assignees(first: 10) {{ nodes {{ login }} }}
              labels(first: 10) {{ totalCount nodes {{ name }} }}
              ...ActivityFields
              subIssuesSummary {{ total completed }}
              parent {{ number }}
            }}
          }}
          status: fieldValueByName(name: {status_lit}) {{
            ... on ProjectV2ItemFieldSingleSelectValue {{ name }}
          }}
          iteration: fieldValueByName(name: {sprint_lit}) {{
            ... on ProjectV2ItemFieldIterationValue {{ title }}
          }}
        }}
      }}
    }}
  }}
}}
"""


def sprint_filter(sprint_field: str) -> str:
    """The board ``items(query:)`` token for the current sprint.

    The board filter language keys off the iteration field's name (lowercased);
    for GitHub's default ``Iteration`` field this is ``iteration:@current``.
    """
    token = sprint_field.strip().lower() or "iteration"
    return f"{token}:@current"


# A hard cap on sprint items fetched. A correct ``@current`` filter returns a
# single iteration's worth of work (tens of items), so this is never reached in
# practice — it is a backstop so a *broken* server-side filter (one that matches
# the whole board) can never paginate unbounded. Generous enough not to clip any
# real sprint.
SPRINT_ITEM_CAP = 1000


def _raise_for_graphql_errors(errors: list[dict[str, Any]]) -> None:
    """Raise a friendly error for a missing ``read:project`` scope, else raw dump."""
    for error in errors:
        message = str(error.get("message", ""))
        if error.get("type") == "INSUFFICIENT_SCOPES" or "read:project" in message:
            raise gh.PlateError(
                "Your gh token lacks the read:project scope needed for --sprint. "
                "Run: gh auth refresh -s read:project"
            )
    raise gh.PlateError("GraphQL error: " + json.dumps(errors))


def fetch_sprint_items(
    owner: str,
    owner_type: str,
    number: int,
    sprint_field: str,
    status_field: str,
) -> tuple[list[dict[str, Any]], str | None]:
    """Current-sprint items of a Projects v2 board, paginating as needed.

    Returns ``(items, viewer)`` — ``viewer`` is the authenticated login from
    the query's ``viewer { login }`` root, taken from whichever page carries
    it (every page does; last one wins).
    """
    query_str = _sprint_query(owner, owner_type, number, sprint_field, status_field)
    q = sprint_filter(sprint_field)
    root_key = "organization" if owner_type == "organization" else "user"
    items: list[dict[str, Any]] = []
    viewer: str | None = None
    cursor: str | None = None

    while True:
        args = [
            "gh",
            "api",
            "graphql",
            "-f",
            f"query={query_str}",
            "-f",
            f"q={q}",
        ]
        if cursor:
            args += ["-f", f"endCursor={cursor}"]

        result = gh.run_command(args)
        if result.returncode != 0:
            raise gh.PlateError(
                f"gh failed to fetch project {owner}/{number}:\n{result.stderr.strip()}"
            )
        try:
            payload = json.loads(result.stdout)
        except json.JSONDecodeError as exc:
            raise gh.PlateError(f"Could not parse gh response: {exc}") from exc
        if payload.get("errors"):
            _raise_for_graphql_errors(payload["errors"])

        data = payload.get("data") or {}
        viewer_node = data.get("viewer")
        if isinstance(viewer_node, dict):
            login = viewer_node.get("login")
            if isinstance(login, str) and login:
                viewer = login
        root = data.get(root_key) or {}
        project = root.get("projectV2")
        if project is None:
            raise gh.PlateError(
                f"No project #{number} found for {owner} "
                "(check the project URL and that `gh` has read:project scope)."
            )
        connection = project.get("items") or {}
        items.extend(node for node in (connection.get("nodes") or []) if node)

        if len(items) >= SPRINT_ITEM_CAP:
            return items[:SPRINT_ITEM_CAP], viewer
        page = connection.get("pageInfo") or {}
        cursor = page.get("endCursor")
        if not page.get("hasNextPage") or not cursor:
            return items, viewer


# Board-field validation. Before fetching sprint items we ask the board what
# fields it actually has and check the configured names against them. This turns
# three silent failure modes into instant, actionable errors:
#   * a misconfigured ``sprintField`` no longer makes ``items(query:)`` filter
#     nothing and dump the whole board as "the current sprint" (#2);
#   * a multi-word iteration field name — the exact case ``sprintField`` exists
#     for — is rejected here rather than silently emitting a broken filter token
#     (#4). The board filter language only quotes *values* (``status:"In
#     progress"``), never the qualifier/field-name, so ``sprint cycle:@current``
#     can't be expressed; we say so instead of guessing;
#   * a misspelled ``statusOrder`` entry no longer silently drops out of the
#     active-first sort — it is checked against the status field's real
#     options up front (#7).
ITERATION_DATATYPE = "ITERATION"
SINGLE_SELECT_DATATYPE = "SINGLE_SELECT"
_DATATYPE_LABELS = {
    ITERATION_DATATYPE: "iteration",
    SINGLE_SELECT_DATATYPE: "single-select",
}


def _fields_query(owner: str, owner_type: str, number: int) -> str:
    """GraphQL for a board's field names + data types (one cheap query).

    Single-select fields (the Status field, typically) also carry their
    ``options`` — the board's real values, used to validate a configured
    ``statusOrder`` up front (see :func:`validate_board_fields`). ``options``
    is a plain list on ``ProjectV2SingleSelectField`` (confirmed via the
    GitHub GraphQL schema: no pagination arguments), so no ``first`` is
    needed.
    """
    root = "organization" if owner_type == "organization" else "user"
    owner_lit = json.dumps(owner)
    return f"""
query {{
  {root}(login: {owner_lit}) {{
    projectV2(number: {number}) {{
      fields(first: 50) {{
        nodes {{
          __typename
          ... on ProjectV2FieldCommon {{ name dataType }}
          ... on ProjectV2SingleSelectField {{ options {{ name }} }}
        }}
      }}
    }}
  }}
}}
"""


def fetch_project_fields(
    owner: str, owner_type: str, number: int
) -> list[dict[str, Any]]:
    """The board's fields as ``[{"name", "dataType", ...}, ...]`` (I/O; see
    :func:`~plate.core.gh.run_command`).

    Single-select fields additionally carry an ``"options"`` key (a list of
    ``{"name": ...}``) — the field's real values, in board order.
    """
    query_str = _fields_query(owner, owner_type, number)
    root_key = "organization" if owner_type == "organization" else "user"
    result = gh.run_command(["gh", "api", "graphql", "-f", f"query={query_str}"])
    if result.returncode != 0:
        raise gh.PlateError(
            f"gh failed to fetch fields for project {owner}/{number}:\n"
            f"{result.stderr.strip()}"
        )
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise gh.PlateError(f"Could not parse gh response: {exc}") from exc
    if payload.get("errors"):
        _raise_for_graphql_errors(payload["errors"])

    root = (payload.get("data") or {}).get(root_key) or {}
    project = root.get("projectV2")
    if project is None:
        raise gh.PlateError(
            f"No project #{number} found for {owner} "
            "(check the project URL and that `gh` has read:project scope)."
        )
    nodes = (project.get("fields") or {}).get("nodes") or []
    return [node for node in nodes if isinstance(node, dict)]


def _names_of_type(fields: list[dict[str, Any]], data_type: str) -> list[str]:
    """The board's field names of a given ``dataType`` (for error listings)."""
    return [
        field["name"]
        for field in fields
        if field.get("dataType") == data_type and isinstance(field.get("name"), str)
    ]


def _format_names(names: list[str]) -> str:
    # Board field/option names are board-admin text — clean them like any title.
    return ", ".join(f'"{compact_text(name)}"' for name in names) if names else "none"


def _require_field(
    fields: list[dict[str, Any]], configured: str, data_type: str, config_key: str
) -> None:
    """Assert a configured field name matches a board field of ``data_type``.

    Case-insensitive match; raises :class:`~plate.core.gh.PlateError` naming
    what was configured, whether it is missing or the wrong type, and listing
    the board's real fields of the wanted type so the user can fix config by
    inspection.
    """
    kind = _DATATYPE_LABELS[data_type]
    available = _names_of_type(fields, data_type)
    wanted = configured.strip().lower()
    match = next(
        (
            field
            for field in fields
            if isinstance(field.get("name"), str)
            and field["name"].strip().lower() == wanted
        ),
        None,
    )
    if match is None:
        raise gh.PlateError(
            f'Configured {config_key} "{configured}" is not a field on this '
            f"board. Its {kind} field(s): {_format_names(available)}."
        )
    if match.get("dataType") != data_type:
        actual = match.get("dataType") or "unknown"
        raise gh.PlateError(
            f'Configured {config_key} "{configured}" is a {actual} field, not '
            f"{kind}. This board's {kind} field(s): {_format_names(available)}."
        )


def _single_select_options(fields: list[dict[str, Any]], field_name: str) -> list[str]:
    """The real option names (emoji intact) of the single-select field named
    ``field_name``, board order. Empty if the field isn't found or carries no
    ``options`` (e.g. the fields payload predates this query's options clause).
    """
    wanted = field_name.strip().lower()
    for candidate in fields:
        name = candidate.get("name")
        if isinstance(name, str) and name.strip().lower() == wanted:
            options = candidate.get("options") or []
            return [
                option["name"]
                for option in options
                if isinstance(option, dict) and isinstance(option.get("name"), str)
            ]
    return []


def _validate_status_order(
    fields: list[dict[str, Any]], status_field: str, status_order: Sequence[str]
) -> None:
    """Check each configured ``statusOrder`` entry against the status field's
    real options.

    Compared via :func:`plate.issues.model.normalize_status` — the same
    emoji-strip + case-fold the active-first sort applies (see
    ``model.status_rank``) — so an entry written as displayed ("Priority")
    matches a board option that carries an emoji ("🚀 Priority"). The listed
    real options are shown emoji-stripped too, since that's what the user sees
    on screen, not the board's raw GraphQL value.
    """
    options = _single_select_options(fields, status_field)
    normalized_options = {normalize_status(option) for option in options}
    displayed = _format_names([strip_emoji(option) for option in options])
    for entry in status_order:
        if normalize_status(entry) not in normalized_options:
            raise gh.PlateError(
                f'Configured statusOrder entry "{entry}" does not match any '
                f'option of the "{status_field}" field. Its options: '
                f"{displayed}."
            )


def validate_board_fields(
    fields: list[dict[str, Any]],
    sprint_field: str,
    status_field: str,
    status_order: Sequence[str] = (),
) -> None:
    """Validate the configured sprint/status fields against the board's fields.

    Pure (no I/O): the caller fetches ``fields`` via :func:`fetch_project_fields`
    and passes them in, so this is unit-tested directly. Raises the first
    :class:`~plate.core.gh.PlateError` found; returns ``None`` when the config
    is sound. ``status_order``, when given, is validated too (see
    :func:`_validate_status_order`) — a misspelled entry fails fast here
    instead of silently degrading the active-first sort at render time.
    """
    _require_field(fields, sprint_field, ITERATION_DATATYPE, "sprintField")
    # The field exists and is an iteration field — but if its name is multi-word
    # the board filter can't reference it (only values may be quoted, not the
    # qualifier), so ``sprint_filter`` would emit a token the board misparses.
    # Reject it here with an actionable message instead of a silent broken query.
    if len(sprint_field.split()) > 1:
        raise gh.PlateError(
            f'Configured sprintField "{sprint_field}" has spaces, and GitHub\'s '
            "board filter cannot reference a multi-word field name as a single "
            f'qualifier (it would emit "{sprint_filter(sprint_field)}", which the '
            "board reads as two terms and ignores). Only single-word iteration "
            "field names are supported: rename the board's iteration field to a "
            'single word (e.g. "Sprint" or "Iteration") and set sprintField to '
            "match."
        )
    _require_field(fields, status_field, SINGLE_SELECT_DATATYPE, "statusField")
    if status_order:
        _validate_status_order(fields, status_field, status_order)
