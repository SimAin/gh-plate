# plate

[![CI](https://github.com/SimAin/gh-plate/actions/workflows/ci.yml/badge.svg)](https://github.com/SimAin/gh-plate/actions/workflows/ci.yml) [![Licence: MIT](https://img.shields.io/badge/licence-MIT-blue.svg)](./LICENSE)

`plate` prints compact, opinionated status tables for your GitHub work,
straight in the terminal:

- **`plate issues`** — the open issues **assigned to you** in a repository, as
  a tree: *"what's on my plate, and what's rotting?"*
- **`plate prs`** — the open pull requests in a repository, grouped by whose
  turn it is: *"what's waiting on review, and what's mine?"*
- **`plate retro`** — a day-by-day retrospective of your own activity, one
  panel per repository owner.

It follows a deliberate discipline: group by whose turn it is, one health glyph
per row, colour rationed to health, weight encoding attention. It is a glance,
not a dashboard — one command, one table, done. If you want an interactive
panel to live in, [gh-dash](https://github.com/dlvhdr/gh-dash) is that tool;
`plate` is for the thirty seconds before you decide what to do next.

## Requirements

- Python 3.11 or newer.
- The [GitHub CLI](https://cli.github.com) (`gh`), installed and authenticated
  (`gh auth login`). `plate` shells out to `gh` for every GitHub query and
  holds no credentials of its own.
- `git` on your PATH when you run inside a checkout — `plate` reads the
  `origin` remote to work out which repository you mean. Not needed with
  `--repo`, `--owner`, or `plate retro`, which need no checkout.
- For `plate issues --sprint` only: the `read:project` scope
  (`gh auth refresh -s read:project`).

No other dependencies — the package is pure standard library.

## Install

With [uv](https://docs.astral.sh/uv/):

```sh
uv tool install git+https://github.com/SimAin/gh-plate
```

or with [pipx](https://pipx.pypa.io/):

```sh
pipx install git+https://github.com/SimAin/gh-plate
```

Then `plate --help`. To work on the code itself, see [Development](#development).

The distribution is named `gh-plate` (PyPI already has an unrelated `plate`);
the command is still `plate`. If you installed a pre-rename build, uninstall
it first (`uv tool uninstall plate` or `pipx uninstall plate`) — otherwise the
install stops with `Executable already exists: plate`.

## Usage

From inside any cloned GitHub repository:

```sh
plate issues
```

Or target a repo explicitly from anywhere:

```sh
plate issues --repo OWNER/REPO
plate issues --format markdown
plate issues --color never
plate issues --stale-days 30
plate issues --show-key
plate issues --sprint            # the repo's current sprint (see below)
plate issues --owner my-org      # every open issue across an owner (see below)
plate issues --config-path       # where the config file is read from
plate issues --config PATH       # read that config file instead
```

If run outside a git repository without `--repo`, it prints an actionable error.

`--color auto` (the default) honours [`NO_COLOR`](https://no-color.org) and
`FORCE_COLOR` (`0`/`false` disables; `NO_COLOR` wins if both are set), and
skips colour under `TERM=dumb` (the literal value only — an unset `TERM` is
not dumb). `FORCE_COLOR` beats `TERM=dumb`; `--color always`/`never` override
all of them.

### How to read the table

The open issues assigned to you, shown as a **tree**: each issue sits indented
beneath its parent. An ancestor that *isn't* assigned to you is still shown,
**dimmed** with a `·`, so a child never floats parentless (ancestors are
followed three levels up; a deeper tree loses its topmost ones). Groups are ordered
**active-subtree first** — the cluster you're working in now rises as a whole
unit (it floats by the most recent human move anywhere beneath it), while
clusters nobody has moved in a long time sink intact to the bottom.

In a terminal that supports OSC-8 hyperlinks, each `#number` is clickable and
opens the issue on GitHub. Links depend only on stdout being a terminal —
not on `--color` or the colour environment variables.

Colour is reserved for one thing: the health of an issue that's yours.

| Glyph | State | Meaning |
| --- | --- | --- |
| `✓` green | active | a human moved it within `--stale-days` (default 14) |
| `•` gold | stale | no human move in `--stale-days` |
| `·` dim | context | an ancestor not assigned to you, shown for structure |

A **second glyph** beside the health glyph shows whether a pull request links the
issue — the "fix in flight" signal. When several PRs link one issue, the most
significant is shown (`open > draft > merged > closed`):

| Glyph | State | Meaning |
| --- | --- | --- |
| `⇄` | open / draft PR | a fix is in flight (draft is dimmed) |
| `⇄` green | merged | the fix landed but the issue is still open — nudge to close |
| `✗` red | closed | a PR was opened then abandoned — shown for context |

In `--format markdown` the marker carries the PR number and state word
(`⇄ #12 draft`, `⇄ #14 merged`).

The other columns carry the detail (for your own issues; blank on context rows):

- **Age** — time since the last *human* move (`3d`, `4w`, `5mo`, `2y`), rose
  once stale. A move is the issue's opening post, a comment, or a commit,
  review, comment or merge on a PR linked to it — so an issue whose fix is in
  flight stays fresh with no discussion on it, and one whose fix just landed
  reads from the merge. Bot activity never counts, and neither do relabelling,
  reassigning or edits. An issue only bots have touched falls back to its last
  update. Issues sort freshest-first on the same figure. It counts whole
  elapsed days, not calendar days, so a move made late yesterday can still
  read `0d`.
- **Labels** — the raw label set, dimmed, `:emoji:` shortcodes stripped. Whole
  labels are packed into the column with a `+N` count for any that don't fit
  (e.g. `security +1`), so it stays a clean context indicator. `--format
  markdown` shows the full set.
- **Prog** — `completed/total` sub-issues; shown on any parent (including a
  dimmed context epic — the rollup is the useful part).
- **Cmt** — comment count.

`--format markdown` renders the same tree as a nested list.

## PR view (`plate prs`)

`plate prs` prints a compact terminal status table for the **open pull
requests** in a repository — "what's waiting on review, and what's mine?"

```sh
plate prs
```

Or target a repo explicitly from anywhere:

```sh
plate prs --repo OWNER/REPO
plate prs --format markdown
plate prs --color never
plate prs --stale-days 7
plate prs --show-key
plate prs --timeline          # per-PR activity strip (see below)
plate prs --owner my-org      # every open PR across an owner (see below)
plate prs --config-path       # where the config file is read from
plate prs --config PATH       # read that config file instead
```

If run outside a git repository without `--repo`, it prints an actionable error.

### How to read the table

A one-line summary sits above the table (e.g. `12 open · 3 to review ·
1 with conflicts`); zero counts are suppressed. Rows are grouped by whose
turn it is — **yours**, **to review**, then **the rest** — under a labelled
divider that carries the group's count. Colour is reserved for one thing
only: a PR's health. The leading glyph is the headline state, resolved in
priority order:

| Glyph | State | Meaning |
| --- | --- | --- |
| `⚠` | conflict | has merge conflicts |
| `•` | waiting | not ready yet — needs review, CI, or fixes |
| `✓` | ready | approved with CI green |
| `?` | unconfirmed | approved with CI green, but GitHub hasn't confirmed it's conflict-free yet |
| `◦` | draft | still a draft |

Failing CI and requested changes are not headline states — they already show
in the CI (`✗`) and Review (`changes req`) columns, so the leading glyph stays
reserved for what those columns don't cover.

The remaining columns carry the detail:

- **Age** — time since the PR was opened (e.g. `3d`, `4w`) — total time in
  flight. Context only, always dimmed. Age and **Last** count whole elapsed
  days, not calendar days, so a move made late yesterday can still read `0d`.
- **Last** — time since the last *human* move (a commit, review, or comment;
  bot activity never counts). Its weight answers "whose move is next?": full
  weight means the other side moved last and the days are **your** lag (on
  your PR, respond; on a to-review PR, review); dimmed means you moved last —
  nothing to chase. Rose once nobody has touched the PR in `--stale-days`
  (14 by default). The summary line counts these as `N your move`.
- **Review** — `approved`, `changes req`, `pending`, or `you ✓` when you have
  reviewed someone else's PR.
- **CI** — the status-check rollup as ✓ / ✗ / •.
- **Assignee** — other engineers' logins at full weight (who you might chase);
  `me`, bot authors (`dependabot`, `renovate`, `github-actions`, …), and
  unassigned (blank) dimmed back; an open `Release PR` flagged with a soft
  non-health tint.
- **Size** — diff magnitude (`S` ≤50 · `M` ≤250 · `L` ≤1000 · `XL` lines changed;
  touching >20 files rounds up one bucket). Full weight on `to review` rows to
  help pick a quick review before standup; dimmed everywhere else as context.
  *Note on diffs:* generated files and lockfiles count toward the total because
  GitHub does not expose Linguist markings without extra per-file fetches.

Settled PRs in "the rest" are dimmed so your attention lands on what's live.

### The activity strip (`plate prs --timeline`)

`--timeline` adds a sub-line under each row: the last 28 days of human
activity, one cell per day, rightmost = today. Cells are UTC calendar days, so
near midnight an event can land one cell from where your local calendar puts
it.

```
•  #81   feat: lag-days columns …   me    1w    2d  changes req  ✓    5
   ↳     ····················◆◆·●·▲··
```

`◆` commit, `●` comment, `▲` review, `·` quiet day. Your own events are
dimmed; other people's take gold — or the review verdict's colour (rose =
changes requested, green = approved). Bot activity never appears, so a
release-please or renovate PR shows an all-quiet strip. The row already says
who moved last and how long ago (the Last column); the strip adds the shape —
the rhythm and the silence. It needs event history, so the flag opts into a
heavier query; it applies to the repo view only (rejected with `--owner`) and
is ignored with `--format markdown` — `--format json` carries the strip as
data.

In terminals that support OSC 8 hyperlinks (iTerm2, Kitty, WezTerm, VS Code,
and most modern emulators), the PR number is clickable and opens the PR on
GitHub. Piped or redirected output stays plain.

### Owner-wide PRs (`plate prs --owner`)

Like the issues owner view below, `plate prs --owner` answers *"what PRs are
open across everything this owner has?"* — every open pull request across all
of an organization's or user account's repositories, **grouped by repository**
with the **most recently active repo first**. Within each repo, rows keep the
same columns and health glyphs as the repo view; the per-repo divider replaces
the yours/to-review/the-rest grouping, and a PR that is neither yours nor
waiting on your review is dimmed. It needs no checkout, so it runs from
anywhere:

```sh
plate prs --owner my-org         # an organization
plate prs --owner your-login     # a personal account
plate prs --owner work           # a configured alias (see below)
plate prs --owner my-org --mine  # narrow to PRs you authored
plate prs --owner my-org --format markdown
```

The account type (org vs. user) is detected automatically, and the same
[owner aliases](#owner-aliases-configuration) apply (`work → company-org` is
echoed when an alias fires). `--mine` narrows to PRs **you authored** — note
this is narrower than the repo view's "yours" group (author *or* assignee);
see [D9 in `DECISIONS.md`](./DECISIONS.md) for why. It is only meaningful with
`--owner`.

The same honesty notes as the issues owner view apply: archived repos are
excluded, results are sorted most-recently-active first, and a truncation note
reports `showing N of M` whenever `--limit` or GitHub's 1000-results-per-search
cap clipped the table.

## Retro view (`plate retro`)

Where every other view looks at the work, `plate retro` looks at **you**: a
day-by-day retrospective of your own GitHub activity, private repositories
included, **split into one panel per repository owner** so work-org and
personal activity read separately. The glance it exists for: *"I haven't
reviewed anything in two days… ah, because I was heads-down committing —
let's review something today."*

```sh
plate retro              # last 14 days
plate retro --days 21    # 7-30
```

```
── acme-corp · last 14 days ────────────────────────────────────────
               S  S  M  T  W  T  F  S  S  M  T  W  T  F    Σ
   reviews     ·  ·  2  1  ·  3  1  ·  ·  2  1  1  ·  ·   11   last 2d ago
   commits     ·  ·  1  ·  2  ·  ·  ·  ·  ·  4  6  5  3   21   today
   opened      ·  ·  ·  1  ·  ·  ·  ·  ·  ·  ·  1  ·  ·    2   last 2d ago
   closed      ·  ·  1  ·  ·  ·  1  ·  ·  ·  ·  ·  1  ·    3   last 1d ago
── a-user · last 14 days ───────────────────────────────────────────
               S  S  M  T  W  T  F  S  S  M  T  W  T  F    Σ
   reviews     ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·    0   none in 14d
   commits     ·  ·  ·  ·  3  ·  ·  ·  ·  ·  ·  2  ·  1    6   today
   opened      ·  ·  ·  ·  1  ·  ·  ·  ·  ·  ·  ·  ·  ·    1   last 9d ago
   closed      ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  ·  1  ·  ·    1   last 2d ago
```

*(Owners and counts above are synthetic.)*

Owners appear most active first. Columns are days (weekday ruler, weekends
dimmed, today bold, rightmost = today), digits are counts, `Σ` is the window
total, and each row ends with the literal answer to "when did I last…?". The
one tint is the gold nudge on a reviews row that has been quiet for two days
or more. Days are UTC calendar days, so near midnight a count can land on a
different day from your local calendar.

`closed` means "left the plate" — merged and closed-without-merge count
alike. The `opened`/`closed` pair compares **flow rates**, it doesn't track
individual PRs, so the rows don't reconcile within a window: a PR opened
before the window can close inside it, and `closed` can exceed `opened`.
That's the glance the pairing exists for: *"opened 6, closed 1 this window —
something's stuck there."*

`reviews` counts **pull requests attended to, one per PR per day** — not
review submissions, because GitHub records one review per inline comment, so
a single thorough pass would otherwise read as a dozen. Reviewing the same PR
again the next day counts again. Comment-only and dismissed reviews both
count: the row is about the work you did, not about the PR's gate.

Each channel reads the best source that can see private activity — reviews
from a `reviewed-by:` search paired with each PR's own review records, PRs
opened and closed from search, and **commits from your push events expanded
through the compare API, plus a listing of each branch you touched** (the feed
carries no push for a branch's creation and drops some ordinary pushes), so
branch work counts with its real magnitude on the day it happened, not the
day it merged. It needs no checkout and runs from anywhere `gh` is
authenticated.

Honesty notes when a source hits its limits: GitHub keeps only your 300 most
recent events (commit counts for early days may be undercounted), a push
whose history was rewritten can't be expanded (counted as one commit on its
push day), at most 50 reviews are read per pull request, and search caps at
1000 results. Each case prints a note
rather than passing gaps off as rest. `--format markdown` prints a compact
per-owner `channel | total | last` table instead of the grid.

## Sprint view (`--sprint`)

Where the default view is *"what's on my plate?"*, `plate issues --sprint` is
*"what's in our current sprint, and who has it?"* — a **team** view of a repo's
GitHub Projects v2 board, scoped to the **current iteration**. It groups every
issue in the sprint into three buckets — **`yours` → `others` → `unassigned`** —
under a title carrying the sprint name, and adds **Assignee** and **Status**
columns:

```
Issue                            Age  Assignee     Status        Labels   Prog  Cmt
── Sprint 7  ·  current sprint ──────────────────────────────────────────────────────
── yours ──────────────────────
  • ⇄ #142  Wire up the exporter   4w  a-user       In review     …        1/7    0
── others ─────────────────────
  ·   #138  Tidy the config load  13d  a-teammate   In progress   …               1
── unassigned ─────────────────
  ·   #131  Flaky integration te…  2w  —            Backlog       …        0/2    0
```

*(Identifiers above are synthetic. Your real board lives only in your local
config — see below; it is never part of this repo.)*

`yours` rows keep the full health glyph + linked-PR marker; `others`/`unassigned`
are dimmed whole. Each bucket is sorted **active-first** by board Status. Done and
released items are included (a finished sprint item shows its status). It is a
single query — the board is filtered to its current iteration server-side.

This is opt-in per repo: a repo must be mapped to a project board in config
(below).

### Configuring the board

Add a `repos` block to your config file (same file as the special labels below;
run `plate issues --config-path` for its location), keyed by `OWNER/REPO`:

```json
{
  "repos": {
    "an-org/a-repo": {
      "project": "https://github.com/orgs/an-org/projects/1",
      "statusOrder": ["In progress", "In review", "Blocked", "Backlog"]
    }
  }
}
```

- **`project`** (required) — the board URL (`/orgs/OWNER/...` or `/users/OWNER/...`;
  a trailing `/views/N` is fine) or shorthand `OWNER/projects/N`.
- **`statusOrder`** (optional) — your board's statuses listed front-to-back for the
  active-first sort; values must match the board's status names exactly (including
  any emoji prefix). Any status you don't list sorts last.
- **`sprintField`** / **`statusField`** (optional) — default to GitHub's own
  `Iteration` and `Status` field names; set them only if your board renamed them.

This config — with your real org, repo, and project — stays in your local config
file; it is intentionally **not** committed to the repo (the tool ships agnostic).
`gh` must have the `read:project` scope (`gh auth refresh -s read:project`).

## Owner-wide view (`--owner`)

Where the default view is *"what's on my plate in this repo?"*, `plate issues
--owner` is *"what's open across everything this owner has?"* — every open issue
across all of an organization's or user account's repositories, in one table.
Rows are **grouped by repository**, with the **most recently active repo first**;
within each repo the same tree hierarchy applies. Because a personal project's
issues are often unassigned, this view shows **all** open issues by default and
renders **unassigned** ones full-weight — open work you could pick up — while
someone else's issues are dimmed. It needs no checkout, so it runs from anywhere:

```sh
plate issues --owner my-org         # an organization
plate issues --owner your-login     # a personal account
plate issues --owner work           # a configured alias (see below)
plate issues --owner my-org --mine  # narrow to issues assigned to you
plate issues --owner my-org --format markdown
```

The account type (org vs. user) is detected automatically. `--mine` narrows to
your own assignments; it is only meaningful with `--owner` (the default view is
already yours-only).

### Owner aliases (configuration)

Add an `owners` block to your config file (same file as above) to give a short
alias to an org or username you type often:

```json
{
  "owners": {
    "personal": "your-login",
    "work":     "company-org"
  }
}
```

`--owner work` then resolves to `company-org`, and the output shows the mapping
(`work → company-org`) so it's clear what was queried. Lookup is
case-insensitive. Any name **not** in the table falls through as a literal, so
`--owner some-other-org` keeps working with zero config. If an alias happens to
match a real owner's name, the **alias wins** (shadows the literal) — remove the
alias to get the literal back.

### Honesty notes

- **Archived repos are excluded** — an archived repo is done, not live work.
- **GitHub's search API caps any single query at 1000 results.** For a very
  large owner the tool cannot fetch past that ceiling, so it prints a note
  (`showing N of M`) rather than silently presenting a partial table. Use
  `--mine` or `--repo` to narrow.
- **`--limit` is global** across the whole owner (not per repo). Results are
  sorted most-recently-updated first, so truncating by `--limit` keeps the
  issues GitHub saw updated most recently — not quite the **Age** column's
  human move, which the search API has no field to sort on; a truncation note
  reports the count.

## Machine-readable output (`--format json`)

Every view takes `--format json` and prints one JSON object to stdout — the
same data the table shows, for scripts: a cron job that nudges you about stale
work, a status-bar widget with your stale count, a day-over-day diff of the
sprint.

```sh
plate issues --format json | jq '.data.issues[] | select(.is_stale) | .number'
plate prs --owner my-org --format json | jq '.data.summary'
plate retro --days 7 --format json | jq '.data.sections[] | {owner, total}'
```

The object is an envelope around the view's `data`; every key is always
present, null when it doesn't apply to the view:

```json
{
  "schema": 3,
  "command": "issues",
  "view": "assigned",
  "generated_at": "2026-08-28T10:40:00Z",
  "repo": "acme/widget",
  "owner": null,
  "login": "octocat",
  "assignee": "octocat",
  "sprint": null,
  "stale_days": 14,
  "notes": [],
  "data": { "issues": [ { "number": 12, "title": "…", "depth": 0, "..." : "…" } ] }
}
```

- `view` is `assigned` / `owner` / `sprint` for `issues`, `repo` / `owner` for
  `prs`, `retro` for `retro`. `assignee` is the assignee filter in force —
  your login in the `issues` assigned view and `issues --owner --mine`, null
  elsewhere (`prs --mine` filters by author, not assignee) and null if your
  login could not be determined; `sprint` is `{"title": …}` for the sprint
  view (`null` title when there is no active sprint).
- `notes` holds the honesty notes the other formats print to stderr
  (truncation, feed coverage, unexpanded pushes) — in this format they go
  here and nowhere else, so a consumer of stdout sees them. Errors still go to
  stderr with a non-zero exit; no JSON is printed then.
- `data.issues` is a **flat list in display order**; each row carries `repo`,
  `parent_number` and `depth`, which together rebuild the tree, plus a `group`
  (`yours` / `others` / `unassigned`) in the sprint view. A fetched row carries
  its full `assignees` list; a `context: true` row is an ancestor pulled in
  only to draw the tree (`mine` is false, `assignees` and `labels` are empty,
  `age_days` is null — an ancestor is fetched without activity fields, so it has
  no human move to report), so filter on `context == false` when counting your
  work. `data.prs` is the
  rows with a `summary` beside them: in the repo view in the table's order
  (yours, to review, the rest); in the owner view grouped by repo, most
  recently active first, in fetch order within each — the terminal owner
  table's order. For `retro`, `data.days` is the window size and
  `data.sections` is one entry per owner with its channels (`counts` oldest
  → today).
- An empty result is still an envelope with empty lists — check the exit code
  and the array length, not stdout for a sentence.
- Field names match the model's dataclasses and are meant to be stable:
  `schema` is bumped only if an existing key changes meaning or disappears;
  new keys may appear without a bump. **`schema: 3`** is the current version —
  a retro `reviews` count is the number of pull requests you reviewed on
  that day, each counted once per UTC day however many reviews you submitted
  on it, where schema 2 counted review events from the events feed. Schema 2
  changed issue `age_days` from "days since last update" to "days since the
  last human move", which reads `null` on a `context: true` row.

## Special labels (configuration)

By default the label set is shown agnostically — except `blocked`, which is
called out in red. You can name other labels you care about and give each a
*style* in a JSON config file (`$PLATE_CONFIG`, else `~/.config/plate/config.json`
— run `plate issues --config-path` to see the exact location).

```json
{
  "labels": {
    "blocked":    "alert",
    "needs-info": "warn",
    "status:*":   "info",
    "wontfix":    "hide"
  }
}
```

A recognised label is pulled to the front of the Labels cell and shown bright:
`alert` = red, `warn` = gold, `info` = green; `hide` drops the label entirely.
Matching is case-insensitive and supports `*` globs for prefixed schemes. Your
file merges over the built-in default, so you only list what you want to change.

`plate issues` and `plate prs` both read this file on every view — `prs` uses
it only to resolve `--owner` aliases, but a broken file is reported either way.
Both take `--config PATH` to point at another file and `--config-path` to print
the location they resolved; `plate retro` has no config-driven behaviour, so it
takes neither flag and reads no config.

## Development

```sh
git clone https://github.com/SimAin/gh-plate && cd gh-plate
uv sync                    # creates .venv with dev tools
uv run pytest && uv run ruff check && uv run ruff format --check && uv run mypy
```

Architecture, conventions and the module map are in
[`CONTRIBUTING.md`](./CONTRIBUTING.md).

## Design & docs

| File | What it is |
| --- | --- |
| [`CONTEXT.md`](./CONTEXT.md) | Domain vocabulary — what a *human move*, a *sprint view* or a *context row* is, and the words to avoid. |
| [`DECISIONS.md`](./DECISIONS.md) | Decision log with rationale — why the views look the way they do. |
| [`CONTRIBUTING.md`](./CONTRIBUTING.md) | Set-up, checks, conventions, and the module map. |
| [`SECURITY.md`](./SECURITY.md) | How to report a vulnerability privately. |
| [`CHANGELOG.md`](./CHANGELOG.md) | Release history, generated by release-please. |

## History

`plate` started life as `gh-issue-check` (the `issue-check` command); this
repository is that project, renamed. A sibling tool, `gh-pr-status`
(`pr-check`), was folded in as the `prs` view rather than maintained as a
second near-identical CLI (see D8 in [`DECISIONS.md`](./DECISIONS.md)). Both
old commands are gone — a hard switch, recorded in the
[changelog](./CHANGELOG.md); the pre-rename tags are still in the history if
you need the old CLI.

## Licence

[MIT](./LICENSE).
