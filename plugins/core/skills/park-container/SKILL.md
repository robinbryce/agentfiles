---
name: park-container
description: Park the current herdr container so it can be closed with confidence and resumed later. Pushes code and config changes to a branch (a side branch when the PR is approved or the repo is protected), copies in-doubt files and agent context into the profile's private context repo under parking-lot/<container>/, asks live agents in the container to hand off, writes a resume doc, then runs the closeout in park mode so no worktree, container directory, herdr workspace or local branch is left. Use when Robin says park this, put this down for a while, shelve or pause a container, or runs /core:park-container. Resume with /core:unpark-container.
argument-hint: "[<container>]"
allowed-tools: Bash(park *) Bash(*/park-container/scripts/park *) Bash(git *) Bash(gh *) Read Write Grep Glob
---

# park-container

```
/core:park-container [<container>]     park the container you are in (or the one named)
```

Glossary: [CONTEXT.md](./CONTEXT.md). Decisions: [DESIGN.md](./DESIGN.md).
Profile overlay: `references/profile-<profile>.md` (from `park where`).
Related: `/core:unpark-container`, `/core:describe-parked`, `/core:archive-parked`.

CLI: `park` (linked into `~/.local/bin` by `park install --apply`; fallback
`${CLAUDE_SKILL_DIR}/scripts/park`, code in `park/`, Python 3.9+ stdlib only).
`park help` lists every verb. Exit codes: 0 ok, 1 error, 2 needs confirmation,
3 agents not handed off, 4 secret-scan or deny-list hit, 5 record too long,
6 closeout would keep something.

The CLI does everything deterministic. You judge files and write the resume
doc. Never move, delete, commit or push anything in the container yourself:
every change goes through `park`, which orders steps so nothing is lost before
it is secured.

## Runbook

Work in a scratch directory **outside the container**, e.g.
`${TMPDIR:-/tmp}/park-<container>/` (a file you write inside the container
root would itself be parked as a container document).

1. **Where.** `park where`. Stop if the profile is not supported, or the
   context repo is missing on an inert profile; say so in one line. Read the
   overlay it names. If you are not inside a container, Robin must name one.

2. **Inventory.** `park inventory --json > <scratch>/inventory.json`, then read
   it. Note `live_agents`, `deny_listed`, every repo's `push_target`, and any
   `relation` of `diverged`.

3. **Live agents.** If `live_agents` is non-empty (your own pane is already
   excluded), run `park handoff-agents`. It sends Esc, asks each agent for a
   handoff file in `<container>/.park/`, waits up to 10 minutes and closes their
   panes. Exit 3 names agents that are blocked at a permission prompt or did not
   hand off: tell Robin which, and stop. Do not answer permission prompts.

4. **Decide.** For every untracked file and every in-doubt ignored file in the
   inventory, judge from its path and, when unsure, its content:
   - code, tests, docs, plans, config that belongs to the repo -> `commit`
   - obviously temporary (scratch output, logs you made, editor droppings) -> `discard`
   - unsure, or useful context that does not belong in the repo -> `copy`
   Dirty tracked files default to `commit`; only override with a reason.
   Rebuildable directories (node_modules, build output, caches) are skipped
   silently, and deny-listed files are never committed or copied, so leave
   both out. Container-root entries (`root_files`) take `copy` or `discard`.

   Canvases: the inventory harvests Artifact URLs from the wif stream, root
   docs, `artifacts/README.md` and auto memory. Also list Robin's Artifacts
   (Artifact tool, `action: "list"`) and add any whose title names the
   container or its issue id. Read the issue's title and state from the
   tracker the overlay names (read-only, never write) for the resume doc.

   Write `<scratch>/decisions.json`:

   ```json
   {"files": {"<repo-dir>/<path>": "commit|copy|discard"},
    "root_files": {"<name>": "copy|discard"},
    "canvases": [{"kind": "horizon|decision-map|delivery|brief|other", "title": "...", "url": "https://claude.ai/..."}],
    "context": "two or three lines for the park commit body: what this work is and where it stopped"}
   ```

   A key may name a directory (`repo/docs/`); the longest matching key wins.

5. **Preserve.** `park preserve --decisions <scratch>/decisions.json`.
   - Exit 2: the plan discards files or forces a side branch. Show Robin the
     plan exactly as printed, ask once, and re-run with `--yes` only on his
     yes. A side branch on a protected repo is a push to that repo: his yes is
     the approval.
   - Exit 4: a secret-scan or deny-list hit. Show the finding; nothing was
     committed or pushed. Stop. Exit 1: show the blockers and stop.
   - It is safe to re-run after any failure: pushed work is detected, copies
     are kept.

6. **Resume doc.** Write `<scratch>/resume.md`:

   ```markdown
   ---
   next: "one line: the very next action on unpark"
   remaining: "S|M|L: what is left, one line"
   ---
   ## Resume prompt
   (at most 25 lines, paste-ready, the wif ## Handoff shape: objective, issue and
   its state, where it stopped, the next action, key docs by path, the PR and
   any side branch to re-check, re-invoke /core:wif)
   ## Locked decisions
   ## Remaining work
   ## Dead ends
   ## Docs
   (plans, status docs, handoffs, ADRs: repo-relative paths or permalinks)
   ## Agent handoffs
   (only when <record>/handoffs/ has files: one ### per agent, merged from them)
   ```

   Draw on the wif stream (`## Now`, `## Handoff`, `## Dead ends`), the
   session, the plan's `handoff.md`, and the handoff files preserve copied to
   `<context repo>/parking-lot/<container>/handoffs/`.

7. **Record.** `park record --resume <scratch>/resume.md`. It writes the
   record's `AGENTS.md` (Worktrees, Canvases and Discarded come from
   `manifest.json`), snapshots the wif stream, scans, commits only the record
   path and pushes. Exit 5: the doc is over 200 lines or the prompt over 25;
   shorten and re-run. Exit 4: a secret in the record; fix the source and re-run.
   - It also captures **external docs**: files outside the container that the
     stream, `resume.md`, handoffs or container docs reference (absolute or
     `~/` paths, markdown links) and that exist only on this machine. They are
     copied to the record's `external/`; docs already pushed get a permalink.
     It appends both to `## Docs` and prints what it captured, linked and
     skipped (deny-listed, binary, over 1 MB, too many files). Relay the
     skipped list to Robin. For anything else worth keeping, run
     `park attach <container> <path>...`; it works after close too.
     `inventory` lists the same docs early as `external_docs`.

8. **Close.** `park close`. It runs the closeout dry run in park mode and stops
   with exit 6 if anything would be kept: show Robin the kept lines and stop
   (the record is already safe). Otherwise it runs the real closeout.

9. **Finish.** Give Robin the record path, the branches pushed (side branches
   called out), and any warnings. When run from inside the container, tell him
   to **exit this session now** so the closeout reaper can remove the last
   worktree, the container directory and the herdr workspace.

## Never

- Commit, push, delete or stash in the container by hand; never `--force`.
- Pass `--yes` without Robin's answer to the printed plan.
- Put file contents, secrets or `.envrc` values in decisions, the resume doc or
  chat. Variable names only.
- Write to the issue tracker.
