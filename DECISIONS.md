# Decision log

Design decisions for `plate`, with the reasoning behind each. Most were recorded during
the planning exploration that preceded each view; the README describes what shipped.

---

## D1 — Grouping is one stacked order, not a mode switch

**Decision:** Rows are grouped `yours` → `needs triage` → `the rest`, stacked top to
bottom. There is no `--triage` flag that flips which group leads.

**Why:** The question "maintainer triaging inbound vs. IC working assigned issues" came
up as a possible mode switch. The answer: one stacked order — mine on top,
your-next-move second, the settled rest last. It serves both roles because the
stack already puts each role's priority where it looks first.

---

## D2 — Label-agnostic

**Decision:** Show the raw label set in a dimmed, truncated column. Assume no label
naming conventions (`priority:*`, `type:*`, `status:blocked`, etc.).

**Why:** Issues are only as structured as a repo's labels, and conventions vary. Staying
agnostic works in any repo immediately. An opt-in label→semantics mapping was
considered and deferred — not worth the config surface for v1.

**Consequence:** The headline glyph cannot rely on a `blocked` / `needs-info` label, so
that state is dropped. The remaining neglect-vs-activity axis is the right one for
issues regardless. (Interacts with D3's untriaged definition, which is purely
structural — "zero labels" — and so survives agnosticism.)

---

## D3 — Hierarchy is core from day one

**Decision:** Parent/child issue relationships are part of the core data model and
triage logic from the first version — not a later increment.

**Why:** The team uses parent/child issue relationships enough that a flat view would
misrepresent reality — an epic and its children would read as N independent things
needing attention when they are one unit.

**Consequence:** Forces the GraphQL data layer (see D4) and the "tree as signal, not
layout" model: default view shows units of attention (top-level issues + independently
actionable children), with children rolled up via `subIssuesSummary` into a `Prog`
column. Full subtree state aggregation is explicitly *not* done (too expensive); the
`Prog` count plus an untriaged-suppression heuristic stand in for it.

---

## D4 — Native sub-issues only

**Decision:** Read GitHub's native (GA) sub-issue relationships via GraphQL. Ignore
legacy markdown task-list checkboxes (`- [ ] #123`) and project-board parent fields.

**Why:** Native sub-issues are the modern, canonical mechanism and what the team uses.
Task-list parsing is messy and project-board fields are a different system.

**Consequence:** The cheap single `gh issue list --json` REST call is abandoned —
sub-issue relationships are not in its field set. `issue-check` uses one repo-wide
GraphQL query from the start. `subIssuesSummary { total, completed }` gives the `Prog`
rollup without recursing the tree; `parent { number, title }` gives breadcrumbs.

---

## D5 — Configurable "special" labels (a deliberate, opt-in break from D2)

**Decision:** Specific labels can be named in a user config file and given a
*style* (`alert` / `warn` / `info` / `hide`). The renderer promotes a recognised
label to the front of the Labels cell and colours it bright (or, for `hide`,
drops it). Ships with one default — `blocked` → `alert` — which the file
overrides or extends.

**Why:** D2 (label-agnostic) keeps the tool working in any repo with no config.
But some labels (`blocked`, `needs-info`) carry real "this is stuck / needs
attention" signal worth calling out. Rather than hardcode label *meanings* (which
D2 rightly refuses), the meaning lives in **user config**: opt-in, per-user, easy
to update. The default behaviour stays agnostic apart from the one obvious case.

**Consequence:** A new `config.py` reads JSON (stdlib-only, preserving zero deps
and the 3.11 floor) from `$ISSUE_CHECK_CONFIG` or `~/.config/issue-check/config.json`.
Matching is case-insensitive with `*` globs (`status:*`). The model/render layers
stay pure — the resolver is passed in from the CLI. Colour is now spent in the
Labels cell as well as on health: an accepted, intentional widening of the colour
budget, justified because the signal is one the user explicitly asked to surface.

---

## D6 — Sprint view from a Projects v2 board (per-repo, server-side current iteration)

**Decision:** A second view, `issue-check --sprint`, renders one repo's GitHub
Projects v2 board scoped to its **current iteration** — a *team* view (every issue in
the sprint, not just mine), grouped `yours` → `others` → `unassigned`, sorted
active-first by board Status. The repo→project mapping lives in a per-repo `repos`
block in the existing global config; the default view is unchanged.

**Why:** A team uses a project board as a sprint board, and "what's in our current
sprint, and who has it?" is a distinct question from the default "what's on my plate?"
The board is the source of truth for sprint membership and status, so the view reads
it directly rather than re-deriving a sprint from issue fields. Scope is per-repo
(config, not hardcoded) because only some repos have such a board.

**Why server-side `iteration:@current`:** The board holds thousands of historical
items across past iterations and has no REST sub-issue data. Probing the live board
showed `projectV2.items(query:)` accepts the board's own filter syntax and that
`iteration:@current` resolves the active iteration from its dates GitHub-side — so the
view is **one cheap query** for ~15 items, with no client-side date math and no
scan of the full board. Including Done/closed items is then free (board items carry no
state filter). This mirrors D4's "let the API do the work" stance.

**Consequence:** `github.fetch_sprint_items` is a second impure entry point;
`model.build_sprint_view` (pure) buckets + sorts; `render.sprint_table` /
`sprint_markdown` reuse the existing primitives; `config` parses the `repos` block and
project URLs. A board can span repos, so items are filtered to the requested repo
client-side, and PR/draft board items are dropped (issue-centric view). The Assignee
column — cut from the default view as all-"me" — returns here as signal.

---

## D7 — Owner-wide view (`--owner`): one owner-scoped search, repo sections, repository-local hierarchy

**Decision:** A third view, `issue-check --owner NAME`, renders every open issue
across all of an owner's repositories in one table, grouped into per-repository
sections (most recently active repo first), each section a normal issue tree. The
flag is `--owner`, not the issue's original `--org`: a personal account owns repos
too, and the view must cover both. The account type (organization vs. user) is
resolved by one `gh api users/NAME` call, which doubles as up-front validation.
The view shows **all** open issues by default, with `--mine` as opt-in to narrow to
your assignments; `--owner` needs no checkout and never calls `current_repo`.

**Why:** "What's open across everything this owner has?" is a distinct question
from the default per-repo "what's on my plate?" and the per-repo `--sprint` team
view. Generalizing the issue's `--org` sketch to `--owner` costs nothing and covers
personal accounts, which own repos just like orgs do; resolving the account type is
required anyway to pick the right search qualifier, so folding validation into that
same call is free. Defaulting to *all* open issues (not just mine) is deliberate:
personal-project issues are frequently unassigned, and an owner-wide view that hid
them would misrepresent the backlog — so unassigned rows render full-weight (open
work you could pick up) while others' rows are dimmed.

**Why one owner-scoped search:** rather than enumerate the owner's repos and query
each, the view issues a single owner-scoped GraphQL Issues search (`org:` / `user:`
+ `archived:false sort:updated-desc`), reusing the yours-view query shape. This is
D4/D6's "let the API do the work" again — zero per-repo requests. Archived repos are
excluded by design (done, not live work). GitHub's search API caps any query at 1000
results, so `total` can exceed what pagination retrieves; the CLI compares
`len(issues) < total` and prints a note ("showing N of M") whichever ceiling —
`--limit` or the 1000-result cap — did the truncating, so a partial result is
**never** silent (#43 acceptance criterion). `sort:updated-desc` means truncation
drops the *least* recently active issues, keeping the view active-first (D1, D6).

**Consequence:** Identity is repo-qualified `(repo, number)`, and hierarchy is
repository-local: a cross-repo parent is not materialised — its child renders as a
root in its own repo's section rather than nesting under a tree from elsewhere.
Rows are classified by assignment — yours (your login among the assignees),
someone else's (dimmed whole), unassigned (kept full-weight) — while `context`
(a structural ancestor) becomes its own axis rather than the inverse of `mine`. Config gains an `owners` alias table (alias →
owner name, case-insensitive, literal fallthrough, alias-shadows-literal); an alias
that fired is shown in the output (`work → company-org`). Built on four groundwork
PRs kept small and independently reviewable: repo-qualified model identity +
`group_by_repo` (#44), the owner-scoped search + `resolve_owner_type` (#45), the
`owners` config block + `resolve_owner` (#46), and the owner renderers (#47); this
view is the CLI wiring that ties them together.

---

## D8 — `core`/domain package split, enforced by a boundary test (issue #50)

**Decision:** The package is renamed `plate` and restructured into `plate/core/`
(shared, domain-agnostic plumbing: `gh.py`, `render.py`, `config.py`) plus one
directory per domain — today `plate/issues/` (`model.py`, `github.py`,
`render.py`, `cli.py`), with `plate/prs/` planned to sit beside it (issue #53).
The rule: a domain package may import `plate.core`, but never another domain
package, and `plate.core` never imports a domain package back. This is not a
convention left to reviewers to catch — `tests/test_boundaries.py` walks the
AST of every file under each domain directory and under `plate/core/` and
fails with the offending file + import if the rule is ever broken, discovering
new domain directories automatically (by scanning `src/plate/` for package
dirs other than `core`) so a future `plate/prs/` is covered with zero changes
to the test.

**Why:** This is the founding constraint of the `gh-pr-status` absorption epic
(#50): the plan is to fold a sibling PR-status tool into this repo as a second
domain (`plate/prs/`) rather than maintain two near-identical CLIs. That only
works if the two domains stay genuinely independent — sharing `git`/`gh`
plumbing and presentation primitives, never reaching into each other's models
or renderers. Deciding and enforcing the boundary now, while there is still
only one domain, is cheaper than retrofitting it once `plate/prs/` exists and
some shortcut has already grown a cross-domain import. `gh-issue-check` is
renamed to `plate` because the tool's identity is no longer "the issue
checker" once a second domain sits beside it. The rename is a hard switch —
no `issue-check` alias: rollback is git history plus versioned releases, and
the tool's consumers are known personally (epic #50, decision 2 as revised).

**Consequence:** `github.py` splits into `core/gh.py` (the shared
`run_command` subprocess chokepoint, `PlateError`, and repo/login/owner-type
resolution — nothing issue-specific) and `issues/github.py` (the Issues search
and Projects v2 board GraphQL, built on `core/gh.py`). `render.py` splits into
`core/render.py` (ANSI/width primitives with no opinion on what they're
rendering) and `issues/render.py` (the issue tree, sprint table, and
owner-wide view). `config.py` moves wholesale into `core/` since config is
domain-agnostic today; `model.py` moves wholesale into `issues/` since it's
entirely issue-shaped. `cli.py` splits into a thin top-level `plate/cli.py`
(parser assembly + dispatch only) and `issues/cli.py` (the `issues`
subcommand's flags and `run()` logic), following the subcommand skeleton
landed just before this split. `IssueCheckError` is renamed `PlateError` since
it is no longer issue-specific — every domain's failures surface through it.

---

## D9 — Owner-wide PR view: `--mine` means `author:LOGIN` (issue #54)

**Decision:** `plate prs --owner OWNER` lists every open PR across an owner's
repositories (mirroring D7's issues view: one owner-scoped search, per-repo
sections most-recently-active first, `archived:false sort:updated-desc`, the
1000-cap and `--limit` truncation notes). Its `--mine` flag narrows with the
single search qualifier **`author:LOGIN`** — "PRs you authored", not
"PRs you're involved in" and not the repo view's author-or-assignee "mine".

**Why `author:`:** PRs are authored artifacts — unlike issues (where work is
*assigned*, so D7's `--mine` is `assignee:LOGIN`), a PR's primary owner is the
person who opened it, so "my PRs across an owner" most naturally means
authored-by-me. The alternatives both lose:

- **`involves:LOGIN`** is too broad — it also matches PRs you merely commented
  on or were mentioned in, which is "PRs I've touched", not "my PRs".
- **The repo view's author-or-assignee "mine"** can't be expressed as a single
  search qualifier: GitHub search qualifiers AND together, so
  `author:X assignee:X` means *both*, and expressing the OR would take two
  separate searches merged client-side — double the request cost (and two
  1000-result ceilings to reconcile) for a rare need.

**Consequence:** The repo view's yours-grouping keeps its author-or-assignee
definition — the two answer different questions ("which of these rows is mine
to move?" vs. "fetch only mine, owner-wide"), so the asymmetry is deliberate.
The search pagination loop moved from `plate/issues/github.py` into
`plate/core/gh.py` as `search_paginated` (D8-legitimate: shared infra, not a
view change); the PR domain gets its own `PR_OWNER_QUERY` /
`owner_search_query` / `fetch_owner_prs` as parallel code, never importing
from `plate.issues`. The viewer's login comes from `gh.current_login()` at the
CLI layer (a top-level `search` query has no `viewer` root worth coupling to),
and `PrRow` gains a `repo` field read from each node's
`repository.nameWithOwner` so `group_by_repo` can section the flat list.

---

## D10 — Display width via stdlib `unicodedata`, no `wcwidth` dependency (issue #9)

**Decision:** The width math behind every table (`visible_length`, `truncate`,
`format_cell`) measures **display columns**, not code points, computed with a
small `char_width` helper over the stdlib: combining marks and the zero-width
code points (ZWJ, variation selectors, zero-width space) count 0, East Asian
`W`/`F` (CJK and modern emoji) count 2, everything else counts 1. No new
dependency and no vendored width table.

**Why:** Emoji- and CJK-prefixed titles are common, and code-point counting
shifted every column to their right — ragged tables in exactly the repos most
likely to adopt the tool (issue #9). The zero-dependency stance (D5/D8's 3.11
stdlib-only floor) rules out `wcwidth`; a vendored table is maintenance the
stdlib already carries. `east_asian_width` gets CJK and East-Asian-Wide emoji
right for one small function.

**Consequence:** Fixing the three `core/render.py` primitives fixes every view,
since all renderers funnel through them; `truncate` now budgets and slices in
columns, reserving one for the `…` and never splitting a double-width glyph.
**Known limitation, accepted:** multi-emoji ZWJ sequences (family emoji, etc.)
can still overcount versus some terminals — the same limit as `wcwidth`; no
grapheme clustering is attempted. The Status-cell `strip_emoji` workaround
stays (it serves statusOrder matching, #7); its retirement is a follow-up.

---

## D11 — PR Age/Last columns: whose move is it, carried by weight (issue #79)

**Decision:** The PR views' `Age` column is redefined to **days since
`createdAt`** (total time in flight — context, always dim), and a new 4-wide
**`Last`** column shows **days since the last *human* activity**, taken as the
max across three activity sources: `commits(last: 5)` (whose head node is
already fetched for the CI rollup), `reviews(last: 5)` and `comments(last: 5)`,
each contributing its latest non-bot event by timestamp. Direction
is viewer-relative and carried by **weight, not colour**: `Last` renders full
weight when the other side moved last (the days are *your* lag — respond on
your PR, review on a to-review PR) and dim when you moved last. Rose still
outranks weight for stale, and staleness now anchors on the last human move
rather than `updatedAt`. Bot actors (the D-bot conventions plus GitHub's own
`Bot` type) never count as activity; a bot-only PR falls back to `updatedAt`,
dim, with no direction claimed. The summary line gains `N your move`; the
markdown table carries both columns with direction in the Signal column.

**Why:** `updatedAt` was a blunt staleness proxy — it bumps on label churn and
is directionless: `2d` on your PR reads identically whether a reviewer
requested changes 2 days ago (you owe a response) or you pushed a fix (they
owe a review). The two questions worth answering are "how long since the last
move?" and "whose move is next?" — together, the waiting-on signal.
`reviews` is deliberately not `latestOpinionatedReviews`: a comment-only
review (an inline-feedback batch) is real activity. Weight over a new hue keeps
the colour budget rationed to health; a `2d ⇠them` text variant was mocked and
rejected as +5 columns on a table already flagged as tight.

**Correction — one node per source was the wrong window:** the three sources
were first fetched `last: 1`, on the reasoning that a source's trailing event
*is* its signal. It isn't, when a bot lands on top of a human: the bot is
excluded, the source then contributes nothing at all, and `Last` falls back to
an *older* source, so the PR reads older the day after a person worked on it —
activity reading as staleness. Five nodes per source fix it, each contributing
the latest non-bot event in its window along with that actor's login, which the
whose-move direction needs. Selected **by timestamp, not by position**: commits
arrive in branch order, so a rebase or a cherry-pick can leave an older
`committedDate` after a newer one, and reading the last non-bot node then
credits the wrong person and calls a PR stale that someone pushed to yesterday.
The CI rollup is the exception that stays positional — the branch head is
wherever the history ends, whatever its date — so `check_state` reads the last
node of the window. A source is empty only when its whole window is bots,
leaving the bot-only fallback intact. Five cost what one did: 6 points for a
100-PR page on both queries, 7 with `--timeline`.

**Consequence:** Both queries gain `createdAt` and the two extra activity
connections (same round trip); `PrRow` gains `last_activity_days` /
`last_activity_mine` (`None` = no direction claimed: bot-only fallback,
missing commit author login, or unknown viewer) plus the per-channel lags
(`last_commit_days` / `last_review_days` / `last_comment_days`) — kept even
though the views render only their max, so a smarter court heuristic (the
accepted "ping problem": your own nudge comment flips `Last` to dim) needs no
refetch. **Known caveats, accepted:** `committedDate` survives rebases with
old dates; timeline-only events (force-pushes, review requests) are not
counted — `timelineItems` was rejected as heavier for marginal coverage; and a
PR whose five latest events in a source are all bots reads that source as
empty, as the equivalent issue does under D17.

---

## D12 — `--timeline`: a strip-only sub-line, opt-in payload (issue #80)

**Decision:** `plate prs --timeline` adds one sub-line per row: a 28-day
activity strip (one cell per UTC day, rightmost = today) starting at the Title
column, bound to its row by a dim `↳` under the PR number. Vocabulary: `◆`
commit, `●` comment, `▲` review, `·` quiet day; your own events dim, other
people's gold — or the review verdict's colour (rose = changes requested,
green = approved). Within a day, one glyph wins by review > commit > comment
precedence (rank ties go to the later event). The events connection
(`timelineItems(last: 30)`, three item types) is added to the query **only
when the flag is set**; flag-off output and query are unchanged. Repo view,
terminal format only: `--format markdown` ignores the flag (documented in
``--help``), `--owner` rejects it. Bots are skipped via the shared
`is_bot_actor`, so a bot-only PR shows an all-quiet strip; muted rows dim
their sub-line whole.

**Why:** The Age/Last columns (D11) say who moved last and how long ago; the
strip answers the question they can't — "what has the rhythm been, and where's
the silence?" **Strip-only** is the load-bearing choice: earlier drafts paired
the strip with a plain-language annotation ("alice requested changes 2d ago"),
but the text duplicated D11's columns and every rendering of it fought the
table's idioms — dim text dissolved among dim columns, full weight scanned as
another PR row. Deleting it fixed what styling couldn't. A 14-wide `Activity`
*column* was also sketched and rejected: it pushed the table to 122 columns.
An opt-in flag pays the heavier fetch only when asked — the same
view-costs-what-it-shows stance as D6's single board query.

**Consequence:** The PR query becomes a template with an `__EXTRA_FIELDS__`
slot; `PR_QUERY` (slot empty) stays byte-identical to before, and
`PR_TIMELINE_QUERY` fills it with the events connection. `PrRow` gains
`timeline` (day buckets, oldest first, None when not fetched); `DayEvent`
carries kind/review-state/viewer-relative direction. **Accepted limits:** a
very chatty PR's 30-event fetch may not reach the window's left edge (older
days render falsely quiet), day buckets are UTC (a late-evening local commit
can land on "tomorrow"), and `committedDate` carries rebased-old dates as in
D11.

---

## D13 — `plate retro`: your own activity, split by owner, on the sources that can see it (issue #81)

**Decision:** A third domain, `plate/retro/`, renders a day-by-day panel of
the viewer's own activity — **reviews / commits / PRs opened** — over a 14-day
window (`--days`, bounded 7-30), as **one self-contained panel per repository
owner** (most active first), so a work org and personal repos read separately.
It is a **subcommand, not a `prs` flag**: different data, different subject
(you, not the work), different tense (retrospective), and it needs no
checkout — repo resolution is never touched. Each channel reads the best
source that can see private activity: reviews from a **PR search paired with
each PR's own review records** (amended by issue #129 — originally the REST
events feed), PRs opened from **issue search** (`is:pr author:LOGIN
created:>=`), and
commits from the feed's **push events expanded through the compare API** —
one `base...head` range per (repo, branch) chain, fetched in parallel,
keeping only commits the viewer authored, deduped by sha, bucketed by their
real committer dates. **Amended (issue #112):** the feed is not a complete
push log — a branch-creating push emits only a `CreateEvent`, and ordinary
`PushEvent`s get dropped (4 of 15 merges to one `main` in a day) — so every
(repo, branch) the feed saw pushed *or created* is also **listed directly**
(`repos/{repo}/commits?sha=BRANCH&author=LOGIN&since=WINDOW_START`) and
unioned with the compare by sha. The listing sees the creation push and
anything after the last recorded push; the compare sees a branch deleted
after merge. At least one extra request per branch, as a second parallel
fan-out after the compares. The listing returns everything *reachable* from
the branch tip, not just what you pushed — so your commits that landed there
via someone else's merge now count, and so would every squash or rebase
merge of yours reachable from any touched branch: a new sha on **merge day**,
the day this channel is designed not to move on, duplicating work already
counted on the branch and a landing the `closed` row already shows. So
**commits GitHub committed for you are skipped** on both paths (committer
`noreply@github.com` — squash, rebase and merge commits); the cost is that
commits made in the github.com file editor share that committer and drop
too. Still blind: a branch created, merged and deleted inside the window
with no recorded push is zero unless its target branch is also in scope.

**Why not the obvious sources — both probed live and rejected:**

- **GraphQL `contributionsCollection`** (the issue's original spec): its
  itemized connections expose *public* activity only — private work collapses
  into an opaque `restrictedContributionsCount` even for the authenticated
  user querying themselves (probed: totals 0, restricted 69, on an account
  whose work is all private). A retro blind to private work is an empty panel.
- **Commit search** (`search/commits`): sees private repos, but indexes
  **default branches only** — probed: 8 in-window pushes to work feature
  branches, 0 in-window search results. Branch work would stay invisible
  until merge, which defeats "I did a bunch of commits *today*".
- A pushes-per-day channel (no expansion) was built first and rejected in
  review: pushes flatten magnitude, and magnitude is the point.

**Panel:** per owner — divider, weekday ruler (weekends dim, today bold),
digits per active day with dim `·` for quiet ones (cells cap at 99, the `Σ`
totals column doesn't), and a per-row `today` / `last Nd ago` / `none in Nd`
annotation. The one tint is the gold nudge on a reviews row quiet ≥ 2 days —
the motivating glance; commits/opened are nobody's duty and stay dim.
Markdown gets a `## OWNER` heading + `channel | total | last` table per
section.

**Consequence & accepted limits:** the boundary test covers the new domain
automatically (it imports only `plate.core`; the compare fan-out uses a
stdlib thread pool). Commits inherit the events feed's caps (300 events / 90
days): when a capped feed can't reach the window's start, a stderr note says
early days may be undercounted rather than passing them off as rest. A branch that can be neither compared (rewritten history) nor
listed (deleted) falls back to one commit per push on the push's day —
counted, and reported via its own note.
Commits with an email not linked to the GitHub account don't match the
author filter and are dropped; rebase-rewritten shas can count twice across
branches. Day buckets are UTC.

**Amended (issue #129): reviews leave the feed, and count pull requests
attended to.** Counting `PullRequestReviewEvent`s out of the feed made the
feed's memory the channel's memory, and the feed is not a review record. Three
failures, all measured live: at a busy account's volume 300 events is a few
days, so reviews before that were simply missing (observed 2 of 11 over a
fortnight); a `PullRequestReviewEvent` is also emitted when **you dismiss
someone else's review**, and nothing checked the review's author, so 3 of 26
events in one feed were other people's work counted as yours; and a dismissal
is stamped with the dismissal's date, not the review's, so even a review of
yours landed on the wrong day. Reviews now take the commits channel's shape —
**discover, then count from the record**: one GraphQL round trip runs
`search(reviewed-by:LOGIN is:pr updated:>=…)` with each node's own
`reviews(author: LOGIN, last: 50)` records, and the window is applied to each
submission's `submittedAt`. The `updated:` bound is **padded a day** back: a
review does bump the PR's `updatedAt`, but measured over 60 PRs the bump can
trail the submission by seconds, which would drop a review submitted just
after midnight on the window's first day. The search is discovery only, so
over-reaching costs nothing. **No `states` filter — a dismissed review still
counts**: dismissal is about the PR's gate, not about whether the work was
done.

**The unit is one mark per pull request per UTC day**, not per submission.
GitHub records one `COMMENTED` review per inline comment — one observed pass
submitted three reviews two seconds apart on one PR, and across 100 PRs this
account averaged 3.6 submissions each — so counting submissions would let a
thorough pass read as a dozen reviews. The row exists for the gold nudge
("am I keeping up with my share of the review queue"), and what moves a queue
is pull requests attended to. The same PR on two days counts twice. The
alternatives (per submission, verdicts only) were weighed and set aside; this
is a maintainer call, not a derivation.

**The coverage check was wrong too, and is fixed here.** It compared the
window's start against the single oldest `created_at` in the feed, and the
feed is not chronological (two interleaved id sequences) — one stray event
from July among late-September ones made a four-day feed look three months
deep, so the note that should have flagged the undercount never fired. A
capped feed now counts as covering the window only when **at least two**
events predate it, and the note names commits only.

**Consequence:** one more search per run, with its own 1000-result truncation
note; the nested `reviews` connection cannot be paged from a search, so 50
reviews are read per PR. Whether that cap cost anything is the connection's
own `hasPreviousPage`, not a full-looking page — a PR holding exactly 50
reviews reports `false` — and the note fires only when a clipped PR's reviews
all fall inside the window, since unread reviews are older than every read
one. The notes print on the empty path too: a window that renders nothing
because the caps clipped everything in it is when the reader most needs
telling. `--format json` goes to **schema 3**: the reviews channel's
`counts` and `total` keep their shape but change meaning (submissions → pull
requests per day), which is what D15 reserves a bump for. **Accepted limit:**
whether `reviewed-by:` returns a PR whose only review by you was later
dismissed is unverified — this account has no dismissed reviews to test
against. If it does not, such a PR goes uncounted; the feed is no longer
consulted to catch it.

---

## D14 — Retro `closed` channel: all closed, `closedAt` buckets, flow not tracking (issue #91)

**Decision:** A fourth retro channel, `closed`, follows `opened` in
`CHANNEL_ORDER`: PRs the viewer authored that left the plate — **merged and
closed-without-merge alike** — from one extra issue search
(`is:pr is:closed closed:>=`), bucketed by the UTC day of each item's
`closed_at`, attributed to owners via `repository_url` exactly like
`opened`. The channel answers "left my plate", not "succeeded": hiding
unmerged closes would make an abandoned PR look like one still waiting. The
row stays dim under any quiet-length (no gold nudge — closing PRs isn't a
social duty), and the markdown totals table picks it up for free.

**Rows don't reconcile within a window — by design.** A PR opened 20 days
ago can close today, so `closed` can exceed `opened`; the channels compare
flow rates, not track individual PRs (noted in the README so it doesn't come
back as a bug report). The model takes opened and closed items as **separate
inputs**: a PR opened *and* closed inside the window comes back from both
searches, and merging the lists would double-count it in each row.

**Consequence & accepted limits:** one more search per run, with its own
1000-result truncation note. The search matches `is:closed` *at query time*,
so a PR closed in the window and later reopened drops out of the row between
runs — back on the plate, no longer counted as left. A merged/abandoned
split is deferred (issue #91's "Later" menu).

---

## D15 — `--format json`: one envelope, flat rows, notes inside (issue #16)

**Decision:** every view takes `--format json` and prints a single object:
a shared **envelope** (`schema`, `command`, `view`, `generated_at`, `repo`,
`owner`, `login`, `assignee`, `sprint`, `stale_days`, `notes`) around a
per-view `data`. The envelope is built in `core/jsonout.py`; each domain's
`cli` supplies `data` straight from its model dataclasses (`plain` turns them
into dicts), so the JSON shape *is* the model — no second schema to keep in
step. Every envelope key is always present (null when the scope doesn't
apply), and `assignee`/`sprint` are there from day one so `--assignee` (#17)
and sprint selection (#20) fill keys rather than add them.

**Why flat rows, not the tree:** the issues views render a forest, but a
script wants `jq '.data.issues[] | select(.is_stale)'`, not a recursive
descent. Rows are emitted in **display order** with `depth`, and already carry
`parent_number` and `repo`, so the hierarchy is recoverable without being
imposed. The same one shape serves the assigned and owner views (sections
collapse into the list; `repo` is on every row); the sprint view adds `group`.
PR rows come in the table's yours / to-review / the-rest order beside the
`summary`.

**Why notes go in the envelope and not to stderr:** the honesty notes exist
so a number is never silently approximate. A consumer of stdout never sees
stderr, so in this format they travel as `notes` — and *only* there, to avoid
double-reporting when a human runs it. Errors are unchanged: a message on
stderr and a non-zero exit, no JSON.

**Consequence & accepted limits:** an empty result is an envelope with empty
lists, not a sentence — scripts check the exit code and the array length.
`--timeline` is honoured in JSON (the strip is data); `--show-key` and
`--color` are ignored. Row fields are the dataclass fields verbatim,
including internal-looking ones (`original_index`); `schema` is bumped only
when an existing key changes meaning or disappears, never for additions.
First invoked by D17, which took `schema` to 2 when issue `age_days` changed
what it measures.

---

## D16 — PR Size column: buckets, review weighting, and no per-file fetch (issue #121)

**Decision:** add a one-character `Size` column to `plate prs` (`S` / `M` / `L` / `XL`), derived from diff magnitude (`additions + deletions` with `changedFiles` as tie-breaker). S sits at ≤50, M at ≤250, L at ≤1000, XL above; touching >20 files rounds up one bucket. The column renders between `Assignee` and `Age`, styled at full weight on `to review` rows and dimmed everywhere else. Markdown carries the bucket word; JSON carries raw `additions`, `deletions`, `changed_files`, and `size`.

**Why weight by group:** size is a decision aid for choosing what to review next (e.g. before standup). On `yours` and `the rest`, size is context and dims back, adhering to the tool's attention discipline.

**The "no per-file fetch" trade:** GitHub's GraphQL PR node exposes `additions`, `deletions`, and `changedFiles` without extra queries, keeping the repo and owner views to a single round trip. Filtering generated files (linguist-generated lockfiles, assets) would require per-file pagination, multiplying API requests. Accepting that generated files inflate the diff preserves single-round-trip performance, and release PRs are already tinted as Release PRs so context remains clear.

---

## D17 — Issue staleness anchors on the last human move, as PR staleness does (D11)

**Decision:** An issue's `Age` column, its stale glyph and its active-first
ordering all read one figure: days since its last **human move** — its opening
post, a comment on it, or activity on a linked PR (that PR's commits, reviews,
comments or **merge**). Every linked PR counts, whatever its state. Bot actors
never count, and neither do relabelling, reassigning or edits. An issue with
nothing human visible falls back to `updatedAt`, as a bot-only PR does under
D11. The Issues search and the sprint board query share one `ActivityFields`
fragment and one second fetch, so every issue view answers the same.

**Why:** none of D11's reasoning for moving PR staleness off `updatedAt` — it
bumps on label churn and is directionless — depended on the item being a PR.
Left alone, `stale` meant two things in one tool: a bot relabelling a
40-day-old, undiscussed issue made it read active, while the same bump on a PR
changed nothing. On a live owner view of 80 open issues, 26 read younger under
`updatedAt` than under their last human move, by up to 79 days.

**The issue-shaped parts:** issues have no commits or reviews of their own, so
D11's definition does not transfer whole.

- **The opening post counts.** Without it, an undiscussed issue with no linked
  PR has no human move at all and falls back to `updatedAt` — the very
  bot-relabel case this decision exists to fix.
- **Linked-PR activity counts, merge included.** An issue whose fix someone
  pushed to today is not stale, even with no word on the issue itself, and
  `mergedAt`/`mergedBy` are scalars, so counting the merge is free. Rejected:
  comment-only (cheaper, but calls actively-fixed issues stale), and human
  timeline events such as assignment and reopening (D11 rejected
  `timelineItems` as heavy for marginal coverage, and label churn is the noise
  being removed).
- **Five of each activity source, not one.** With `last: 1` a single bot event
  is the whole window and contributes nothing, so a bot answering a human makes
  the issue jump from `1d` to `40d` and stale — *activity* reading as
  staleness. On a linked PR that is the norm: autofix and release tooling push
  as readily as CI bots comment. For 84 PRs, five events per source cost the
  same 3 points as one.

**Two fetches, not one — the cost that forced it:** nesting each linked PR's
three activity connections in the Issues search multiplied them across 10 PRs ×
100 issues per page and took a page from **3 points to 34** — the whole
31-point surcharge charged even where not one issue had a linked PR, true of
all 85 open issues measured. Batched instead into a second `nodes(ids:)`
request on the node `id` the search already returns: **4 points** per issue
page, **3** for a *full* 100-PR batch, nothing when nothing is linked. One
shared predicate limits it to PRs linked to issues the view will render, so a
board spanning repos cannot make this repo's sprint pay for, or fail on, work
it was never going to show. A transient 5xx retries under the policy the search
runs on, the batch resent whole rather than shrunk — nothing to make cheaper at
3 points. Past that it is not best-effort: if it fails the view fails, because
splitting one query into two must not quietly turn a hard failure into a wrong
age.

**Consequence:** `is_bot_actor` and `connection_nodes` move from
`plate.prs.model` into a new `plate.core.activity` beside `latest_human_event`
(D8-legitimate shared infra, not a view change). `Age` changes meaning from
"since last update" to "since last human move", and with it the tree's
active-first order and the owner view's section order, so `schema` goes to
**2** under D15 — the first bump since the envelope existed. Context ancestors are
fetched without activity fields and carry no age at all (`age_days: null` in
`--format json`): their `updatedAt` bumps whenever a sub-issue changes, which
folded into a subtree minimum floated every context-headed cluster. No `Last`
column, unlike D11: issues have no whose-move direction to show, and column
load on narrow terminals is still an open question.

**Known caveats, accepted:** an issue whose five latest events are all bots, on
every source of every linked PR, reads as old as its last visible human move;
`committedDate` survives rebases with old dates (as in D11); and `--limit`
truncation still selects on `updatedAt`, the search API having no field to sort
the human move on, so an issue kept fresh only by its linked PR is among the
first dropped.

---

## Standing decisions carried from the architecture discussion

- **Standalone, not a shared package.** The GraphQL fetch layer is specific enough
  that little is worth centralising into a shared package. Revisit only if a
  sibling tool ever appears.
- **`--tree` renderer deferred.** Data model supports it; renderer ships after the
  flat rolled-up view.
- **Linked-PR signal deferred.** High value but needs timeline/GraphQL; ship as opt-in.

---

## Open (not yet decided)

- Column load: are 👍 and Cmt always-on, or opt-in? (Nine columns is tight on narrow
  terminals.)
- Breadcrumb in Title cell vs. a dim trailing parent tag.
- Column drop order under narrow-terminal truncation.
