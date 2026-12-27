# Stream file format

Path: `${CLAUDE_CONFIG_DIR}/wif/<scope>/streams/<id>.md`. Markdown with a
flat YAML frontmatter (every value a double-quoted scalar; the parser
handles nothing fancier). Cap: 120 lines total — `over-cap` is a dashboard flag.

```
---
id: "eng-2486-declare-undeclarables"     # herdr task name, or <repo>--<branch>
scope: "justgames"
status: "active"                          # active|parked|blocked|landed|closed
goal: "one line: what done looks like for the whole stream"
next: "one line: the very next action"
position: "slice 2/3 — review fixes"      # plan slice when a plan dir exists, else free text
parent: "ENG-2486"                        # optional grouping key (issue / plan id / topic)
backing: "herdr:/abs/path/.worktrees-herdr/<task>"   # or repo:/abs/path, or park:/abs/path/to/parking-record (parked)
issue: "ENG-2700"                         # optional; identifier (a URL given to --issue is normalised)
prs: "#1581"                              # optional, free text; scan keeps the real list in index.json
handoff_doc: "/abs/path/docs/plans/plan-2610-03-x/handoff.md"   # where durable handoff text lives
last_session: "<session id>"              # hook-maintained; the handoff carry-forward source
created: "2026-10-21"
updated: "2026-10-21"
---
## Now
goal: …          (ACE four fields; ≤ 20 lines; rewritten, not appended, at handoff)
approach: …
done: …
failing: …
## Notes
- [followup] 2026-10-21 check hockey CMS rows after merge
- [tangent as=drift-report-linter] 2026-10-21 generic drift-report linter could be its own stream
- [tangent as=eng-2700-split-out issue=ENG-2700] 2026-10-25 split the thing out
- [reminder due=2026-10-23] 2026-10-21 ping reviewer
- [reminder due=landed] 2026-10-21 close ENG-2486 in Linear
## Canvases
- horizon | Billing horizon | https://claude.ai/artifact/…
## Handoff
(paste-ready kickoff prompt, ≤ 25 lines; the SessionStart hook injects this)
## Dead ends
- 2026-10-21 tried X; fails because Y
```

Rules
- A tangent carries `as=<task>`: the herdr container / stream name it becomes
  (`wif tangent --as`, else derived from the text at record time; re-pin with
  `wif tangent --as <task> --for "<substring>"`), and optionally
  `issue=<ID>`: the Linear issue that tracks it (`--issue ENG-N` or a Linear
  issue URL, normalised to the identifier; re-pin with
  `wif tangent --issue ENG-N --for "<substring>"`). A pinned issue leads the
  derived name (`eng-2700-…`). A bare `[tangent]` from before these fields is
  still read; its name is derived at show time. `wif adopt <task>` copies the
  issue into the new stream's `issue:` (unless `--issue` was given) and into
  the seeded `## Handoff`.
- `Now` is rewritten at each handoff and should shrink or hold. Growth is drift.
- `Notes` lines are removed with `wif note --done "<substring>"` when acted on
  (a followup that became an intent, a reminder that fired). A tangent is
  removed by `wif adopt <task>` itself: adopting a container named `<task>`
  deletes the first `[tangent as=<task>]` note on any open stream in scope,
  sets the new stream's `parent` to that stream (unless `-p` was given) and
  its `goal` to the note text (unless `-g` was given or a goal exists).
- `## Handoff` is seeded by `wif adopt` when it is empty and the stream was
  born from a tangent or under `-p <existing stream>`: `objective:`,
  `discovered from:`/`parent:` with the container path, `parent goal:`,
  `parent handoff:` (its `handoff_doc`), `memory bridge:` (only when the
  parent container's memory dir has a `MEMORY.md`), `re-invoke: /core:wif`.
  ≤ 12 lines. A stream with no parent stream but a goal (a fresh
  `herdr-task -g`) is seeded with `objective:`, `issue:`, `parent:` (a plain
  label), `container:` with its repos (`worktree:` for a plain checkout), `first step:` (work toward `next`)
  and `re-invoke: /core:wif`; no goal, no seed. Nothing is seeded when the adopt closes the stream. A non-empty Handoff is never
  overwritten.
- The SessionStart hook injects `Handoff` (30 lines max) and `Now` (20 lines max).
- Closing: `wif mark -s closed` moves the file to `../archive/`; hooks then
  ignore the container until `wif adopt` re-opens it. From outside the
  container (or once its backing is gone), name it:
  `wif mark --stream <id> [--scope S] -s closed`.
- Values are double-quoted with `\` and `"` escaped; newlines are flattened
  to spaces. Keep every value on one line.

`backing` has three forms: `herdr:<container dir>`, `repo:<checkout dir>` and
`park:<parking record dir>`. A `parked` stream has a `park:` backing: its
container was torn down by `/core:park-container` and its context lives in a git
parking record; `/core:unpark-container` restores it. Scan does not report a
`parked` + `park:` stream as an orphan, and `wif ls` shows its backing as `parked`.

`## Canvases` lists claude.ai Artifact pages for the stream, one per line,
`- <kind> | <title> | <url>`. Kinds are free text; documented: `horizon`,
`decision-map`, `delivery`, `brief`. `wif canvas` adds a line or, when the URL
is already listed, updates it.

## Session file

`${CLAUDE_CONFIG_DIR}/wif/<scope>/sessions/<session_id>.json`, hook-written:

```json
{"session_id":"…","scope":"justgames","stream":"<id>","started":"…","ended":null,
 "goal":"session goal or null",
 "ring":[{"t":"…","prompt":"first line of prompt","intent":"model-inferred or pinned","pinned":false,"outcome":"first line of reply"}]}
```

`ring` keeps the last 10. `ended` and `end_reason` are set by SessionEnd and
cleared again when the session resumes. A sidecar `<session_id>.ctx.json` is
written by the statusline whenever the cwd is bindable:
`{"used_pct":63,"model":"Fable","cost_usd":1.5,"t":"…","stream":"<id>"}`.
A `<id>.md.lock` file next to each stream is the advisory write lock.

## Index

`index.json` is derived by `wif scan` and never hand-edited. Per container:
task, path, shape (`normal|direct|docs|norepos|empty|repo`), repos (branch,
dirty, ahead/behind, remote ref, last commit, origin), memory dirs, herdr
workspace status, cached PRs, stream status, and flags (`stale`, `dirty`,
`unpushed`, `unpublished`, `no-remote`, `landed?`, `over-cap`, `bad-status`).
Plus `orphan_streams` (stream file whose backing is gone), `unbound_memory`,
`pr_failures` and `pruned_sessions`.
