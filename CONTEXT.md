# gh-plate

A terminal dashboard over GitHub issues and pull requests. It answers one
question — *what is mine to move next?* — for a single repository or a whole
owner. Reading the screen is the product, so this language is about attention
and signal rather than storage.

## Views and scope

**Repo view**:
A view scoped to a single repository.

**Owner view**:
Every open item across one owner's repositories, divided into per-repository
sections.
_Avoid_: org view, global view

**Sprint view**:
The current iteration of a repository's project board — every issue in it, not
just yours — grouped by who holds each one and sorted by board status.
_Avoid_: iteration view, milestone view

**Retro**:
A backward-looking summary of your own activity over a recent window, split by
owner.
_Avoid_: report, digest, stats

**Window**:
The retro's lookback period, counted in days back from now.

**Channel**:
One stream of your activity that a retro counts over its window: pull
requests reviewed, commits, PRs opened, PRs closed. Activity read off a
single PR comes from *activity sources*, not channels.
_Avoid_: stream, feed, category

## Structure on screen

**Row**:
One issue or PR as a single line on screen.

**Section**:
A per-repository (issues, PRs) or per-owner (retro) division of a view.
_Avoid_: group, bucket

**Group**:
One band of the single stacked attention order a view sorts into — yours
always first, the settled rest last, with the bands in between depending on
the view. Grouping is an ordering, never a mode the viewer switches between.
_Avoid_: section, tab, filter

**Row class**:
Which of four attention weights a row reads at: mine, unassigned, others, or
context.

**Context row**:
An ancestor shown only so a child never floats parentless. It carries no data
of its own.
_Avoid_: placeholder, stub, phantom, synthetic row

**Note**:
A caveat attached to a view as a whole — something it could not see or count
in full — rather than to any one row.
_Avoid_: warning, footer, message

## Signal and attention

**Weight**:
The rendering intensity of a row or cell — full or dim — encoding how much
attention it deserves.
_Avoid_: emphasis, brightness, bold

**Health**:
The good, waiting or bad reading of a signal, shown in green, gold or rose.
Colour is rationed to health; whose attention a row needs is carried by weight
instead.
_Avoid_: status, severity

**Human move**:
The most recent action a person took on an item. On a PR, the latest across
its activity sources. On an issue, the latest of its opening post, a human
comment, or human activity on a PR linked to it, its merge included — so an
issue carrying a fix in flight has moved, even with no discussion on it at all,
and one whose fix has landed moved when it landed. Relabelling,
reassigning and editing are not moves.
_Avoid_: last activity, touch, update, bump

**Stale**:
No human move for long enough to matter. Bot activity never counts towards a
move. An item only bots have ever touched falls back to its last-updated
timestamp and claims no direction. The reading is the same for issues and PRs.
_Avoid_: old, inactive, untouched, abandoned

**Activity source**:
One kind of human move read off a PR: its commits, its reviews, its comments
or its merge.
_Avoid_: channel, signal, event type

**State**:
A verdict this tool reaches itself by combining signals.

**Status**:
GitHub's own verdict on something, carried through — re-spelled for display at
most, never recomputed.

**Headline state**:
The single leading glyph for a PR, reserved for what the columns do not
already show. Failing checks and requested changes are deliberately excluded,
because their own columns already carry them.
_Avoid_: status, summary, badge

**Size bucket**:
A PR's coarse magnitude — S, M, L or XL — from the size of its diff, rounded up
when it touches many files.

## Ownership and obligation

**Mine**:
An item you are expected to move. For an issue, that means assigned to you;
for a PR, authored by you *or* assigned to you. The `--mine` fetch filter
answers a narrower, different question: assignee for issues, author alone for
PRs.
_Avoid_: owned, involved, my stuff

**Unassigned**:
Open work nobody holds. It reads at full weight alongside yours, because in a
personal project unassigned work is still yours to pick up.

**To review**:
A PR that is not yours, is published rather than draft, and is not already
approved — so your review is what it is waiting for.
_Avoid_: incoming, needs review, assigned to me

**Your move**:
A PR, yours or to-review, on which another human moved last, so the next
action is yours.
_Avoid_: blocked, waiting on me, overdue

## Work in flight

**Linked PR**:
A PR referenced by an open issue — the fix in flight. When an issue links
several, live work outranks a landed or dead attempt: open, then draft, then
merged, then closed.
_Avoid_: attached PR, fix PR

**Release PR**:
An automated release PR, recognised by its release-flavoured conventional
commit title.

**Bot actor**:
A non-human author or committer. A bot never counts as activity.
_Avoid_: automation, app, machine user
