---
name: wif
description: Work-in-flight tracker for Robin's many concurrent workstreams across herdr worktrees and Claude profiles (justgames, personal, forestrie, home). Answers "which stream am I in, what is this session for, what was the last prompt for, where does it sit in the stream, and what else is open" from an on-disk Ledger kept per account and scope. Use when Robin asks where things stand, what is in flight, what the current goal or next step is, to set a session goal, to note a followup / tangent / reminder mid-stream, to hand off or clear a session, to adopt a worktree, to register a canvas (Artifact page) on the stream, to restore a parked stream (`/core:park-container` parks, `/core:unpark-container` recovers; only Robin parks), or runs it under /loop as a tick. Also use when a session starts in a herdr container and the goal is unclear.
argument-hint: "[status|start|mark|note|tangent|remind|scan|tick|handoff|adopt|canvas|restore|install|where]"
allowed-tools: Bash(wif *) Bash(*/skills/wif/scripts/wif *) Bash(git *) Bash(gh pr *) Bash(ls *) Bash(cat *) Read Grep Glob
---

# wif — work in flight

```
/core:wif [status]                 dashboard (default; run as `wif show --refs md`)
/core:wif start "<session goal>"   bind this session to the stream here; set its goal
/core:wif mark ...                 override an inferred goal/intent; set position/next/status
/core:wif note|tangent|remind ...  capture a side thought without acting on it
                                   (tangent --as <task> --issue ENG-N: the container
                                   name it becomes and the Linear issue that tracks it)
/core:wif scan [--prs]             rebuild the index from disk (gh lookups opt-in, cached 6h)
/core:wif tick                     loop body: scan, print only what changed, check rotation
/core:wif handoff                  land the plane: fold session → stream, write kickoff, advise /clear
/core:wif adopt <task> [-s parked] create a stream for an untracked container
/core:wif canvas <kind> <url> ["title"]   register a canvas on the stream (same URL updates); --list [--json]
/core:wif restore <snapshot.md> [--force]  install a parked stream file (used by /core:unpark-container)
/core:wif where                    what account/scope/stream this directory resolves to
/core:wif install [--apply]        merge hooks + statusline into every profile's settings.json
```

Glossary: [CONTEXT.md](./CONTEXT.md). Decisions: [DESIGN.md](./DESIGN.md).
Formats: [references/stream-format.md](./references/stream-format.md).
Dashboard spec: [references/dashboard.md](./references/dashboard.md).
Handoff protocol: [references/handoff-protocol.md](./references/handoff-protocol.md).

CLI: `wif` (linked into `~/.local/bin` by install; entry point
`${CLAUDE_SKILL_DIR}/scripts/wif`, code in `wif/`,
Python 3.9+ stdlib only). `wif help` lists every subcommand and its flags.

## 0. First action, every invocation

Run `wif show --refs md` (fallback: the absolute script path above) and print
its output verbatim as the first thing in your reply. `--refs md` renders PR
numbers and the scope's Linear issue ids as markdown links; your reply is
rendered as markdown, so they become clickable. Never drop the flag and never
"tidy" the links. (Plain is the default because Robin's own `wif show`, in a
pane or via `!`, prints raw text.) If the header says `PRs cached/none`, run
`wif scan --prs --quiet` first and show again: a bare `#1669` in a container
with several repos can only be linked from the PR cache (6h TTL). Not a
dynamic `!` injection on purpose: a denied shell command would abort the whole
skill instead of just the dashboard.

## 1. Posture

- **The Ledger is the memory; your context is the cache.** Never answer "where
  are we" from recollection. Read the dashboard above (or run `wif show`).
- **Infer first, ask never.** Session goal and prompt intent are inferred;
  Robin corrects with `mark`. Do not ask Robin to state a goal.
- **One Account, one Scope.** If the dashboard says the scope is not served
  by this account, say so in one line and record nothing. Never touch another
  config dir's Ledger.
- **Reuse conventions, don't invent.** Durable handoff text goes where it
  already goes: a plan dir's `handoff.md`, `/save-status`, auto memory. The
  stream file *points* at those; it does not duplicate them.
- **Scan and show never mutate streams.** Scan rebuilds `index.json`, prunes
  old session files and proposes flags (`stale`, `dirty`, `unpushed`,
  `unpublished`, `no-remote`, `landed?`, `over-cap`, `bad-status`). Streams
  are written only by `mark`, `adopt`, `note` and the hook on the first
  prompt in a container (no other hook event creates one). A closed
  (archived) stream is never recreated by hooks; `wif adopt` re-opens it.
- **Keep it short.** Dashboard ≤ 40 lines, stream file ≤ 120 lines, kickoff ≤ 25.

## 2. Inference duties (every session in a stream, with or without /core:wif)

The hooks inject one `[wif]` line per prompt. On seeing it:

- **Session goal unset** and this prompt states what the session is for →
  `wif mark -g "<one line>" --session ${CLAUDE_SESSION_ID}`. Do it silently
  as part of the turn; do not announce it.
- **This prompt starts a new unit of work** (new question, new slice, new
  file set) → `wif mark -i "<one line>" --session ${CLAUDE_SESSION_ID}`.
  Follow-ups ("yes", "fix that", "and the tests") inherit; do nothing.
- **A slice boundary is reached** (tests green, PR opened, decision locked) →
  `wif mark -p "<slice n/m — what>" -n "<next action>"`.
- **Something is deployed or rolled** (a worker, a contract, a config) → the position
  names what runs where: `wif mark -p "<env> on <sha|tag> (<component>, <version id>)"`.
  A stream that deployed from a branch records that the environment is ahead of or
  behind `main`, so a later session does not redeploy an older tag over it.
- Robin says "remind me", "followup", "tangent", "note that", "park that
  thought" → the matching `wif note|tangent|remind` command, verbatim text.
  For a tangent always pass `--as <task>`: the name of the herdr container
  (and so the stream) it would become — lowercase kebab-case, ≤ 40 chars,
  `eng-NNNN-<two-or-three words>` when a Linear issue exists, else
  `<topic>-<subject>-<kind>` like the existing containers
  (`basketball-la-lakers-alias`, `pr-1643-rotd-rr`). You name better than the
  CLI's stopword fallback; pick it from the meaning, not the words. Relay the
  command's `task:` tail (the one-line `herdr-task … && wif adopt …`) in your
  reply.
- **A tangent normally needs a Linear issue, and only you have the context
  to write a good one.** In a scope with a Linear team (justgames → `ENG`,
  forestrie → `FOR`; personal and home have none) create the issue in the same
  turn, before recording the tangent, unless Robin says "no issue" or the
  idea is tooling outside Linear's remit (dotfiles, agentfiles, wif itself).
  Mechanism: `core:linear-direct-api` and the profile's Linear rule — resolve
  the key through direnv from the scope root, never print it, confirm
  `viewer` once per session; if the scope has no key, record the tangent
  without `--issue` and say so in one line.
  1. **Draft from the conversation**, not from the words alone: title ≤ 70
     chars, imperative; description = the idea in Robin's words, then
     **Context** (what in this stream surfaced it: files, PR, SHA, the
     failing case), **Discovered from** `<stream id>` plus its own issue when
     the stream has one, **Acceptance criteria** (2–4 falsifiable bullets).
  2. Team = the parent stream's issue's team, else the scope's team.
     Project = the parent issue's project when it has one, else none.
     Mutation `issueCreate` via `curl … -d @req.json` (write the JSON to a
     file; inline mutation bodies get blocked). Read back `identifier` and
     `url`.
  3. `wif tangent --as eng-NNNN-<two-or-three words> --issue ENG-NNNN "<text>"`.
     The id leads the task name, rides the note, and `wif adopt` copies it
     into the new stream's `issue:` and `## Handoff`. No `-p` is needed: the
     parent defaults to this stream.
  4. Show the title, the first description line and the issue URL in your
     reply, with the one-line command. If the issue already exists, pass
     `--issue` and skip 1–2; to attach one later:
     `wif tangent --issue ENG-NNNN --for "<substring>"`.
- A note has been acted on (followup became the intent, reminder fired,
  tangent rejected) → `wif note --done "<substring>"`. `note`, `tangent`,
  `remind` and `--done` all take `--stream <id> [--scope S]` to address a
  stream from any directory. A tangent that was promoted needs nothing:
  `wif adopt` clears it.
- The stream's Linear issue becomes known (created, or named by Robin) →
  `wif mark --issue ENG-NNNN`; the `[wif]` line then carries it.

## 3. `/core:wif` and `/core:wif status`

Print nothing beyond the dashboard unless something needs Robin's decision:
due reminders, `landed?` proposals, `over-cap` streams, or a stream without a
goal. For each, one line with the command that resolves it.

When `candidates` shows a `last → task:` line, add one short block after the
dashboard recommending the context to create: the one-line
`herdr-task <task> <repos> && wif adopt <task> -g '<text>'` command from the
dashboard (the repo set is the parent stream's; a `HERDR_REPOS_*` collection
name is used when one matches exactly — say if a different set fits the
tangent better). Nothing else is needed: `wif adopt <task>` clears the
`[tangent as=<task>]` note on the stream it was discovered from, records that
stream as `parent`, takes the tangent text as the goal unless `-g` is given,
and seeds `## Handoff` (objective, parent pointers, memory bridge) for the
first session's SessionStart hook. If the name is marked `derived`, propose a
better one in the convention above and give the
`wif tangent --as <task> --for "<substring>"` line that pins it. If the
container already exists, say so and give only the `wif adopt` step.

## 4. `/core:wif start "<goal>"`

`wif mark -g "<goal>" --session ${CLAUDE_SESSION_ID}` (creates the stream if
the cwd is a herdr container). In a plain repo checkout, first `wif adopt .`.
If the goal names a tangent recorded on another stream, say which one and
suggest `-p <parent>` so the two stay linked.

## 5. `/core:wif tick` (for `/loop /core:wif tick`, self-paced)

1. `wif scan --quiet` (add `--prs` at most once per 6h; the cache enforces it;
   `--fresh`, inside a container, refetches only that container's PRs now,
   with review facts — what `/core:review-feedback` uses).
2. `wif show --changes --refs md` — print exactly that output, nothing more.
3. `wif ctx` — if it says ROTATE, run the handoff protocol (§6) now, then
   tell Robin to `/clear`; do not keep ticking in a session past 60%.
4. Schedule the next wake: 20–30 min idle; sooner only if a due reminder or a
   CI/PR state you are explicitly waiting on changes faster. Mark `noop` when
   the last line was `no changes` (a due reminder in the header does not make
   a tick non-noop; it repeats until acted on). The first tick only records a
   baseline.

## 6. `/core:wif handoff`

Follow [references/handoff-protocol.md](./references/handoff-protocol.md).
Summary: update `## Now` (goal / approach / done / failing, ≤ 20 lines) and
`next`/`position`; write the kickoff into `## Handoff` (≤ 25 lines); write
durable facts to the existing convention and set `handoff_doc`; update auto
memory; print the kickoff and the stay-vs-new-workspace advice from
[herdr-session-handoff](../../../../rules/herdr-session-handoff.md). Then
`wif mark -s landed` only when the `landed?` flag shows (every PR merged,
nothing dirty or unpushed, remote ref verifiable) or every PR is explicitly
parked.

## 7. `/core:wif adopt`, `/core:wif install`, `/core:wif where`

Pass-throughs to the CLI. `install` without `--apply` is a dry run that
prints the settings diff; run it that way first and show Robin the diff.
Run `install` from the agentfiles checkout
(`~/agentfiles/plugins/core/skills/wif/scripts/wif install`), never from the
plugin cache: the cache path changes on every plugin update.
Removing a worktree is `/core:worktrees-closeout`'s job. Close its stream
with `wif mark -s closed` inside the container, or from anywhere with
`wif mark --stream <id> [--scope S] -s closed` (also the fix for a
`backing missing` stream). Either moves the stream file to `archive/`, and
hooks stop recording there until `wif adopt`.
