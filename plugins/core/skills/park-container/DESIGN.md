# park — design record

Status: v1 built (2026-12-27); D-19 external docs added (2026-12-28). Glossary: [CONTEXT.md](./CONTEXT.md).
The design was settled in a grilling session; ids (`D-n` decisions, `A-n`
working assumptions) are the ones code comments cite. Profile-specific
values live in code (`park/profile.py`) and the overlays in `references/`.

## Lifecycle

```
herdr-task <container> <repos>     create (exists)
  ... work ...
/core:park-container               push, copy, record, then closeout in park mode
  => no worktree, container dir, herdr workspace or local branch
/core:describe-parked              what is parked, next step, remaining work
/core:archive-parked               hide records parked more than 28 days
/core:unpark-container <c>         re-create branches, worktrees, files and the stream handoff
```

Principle: code and config changes are preserved on a pushed branch; agent
context with no natural home is committed to the profile's private context
repo; everything else is discarded and re-created on demand.

## Decisions (settled)

| # | Decision | Chosen | Rejected |
|---|----------|--------|----------|
| D-1 | Open-PR worktrees | parkable: closeout gains a park mode that removes a clean worktree whose HEAD equals its PR head | keep refusing open-PR worktrees |
| D-2 | wif `parked` | redefined: torn down into the parking lot, recoverable by unpark; stream stays in `streams/` with a `park:` backing | a separate status; archiving the stream |
| D-3 | Where park commits go | the current branch; `robin/<container>-park` when the PR is approved or the repo is protected | always a side branch; refusing |
| D-4 | Record model | three-level `AGENTS.md` (repo router, parking-lot conventions, per-container resume doc) | one flat file; wif Ledger only (machine-local) |
| D-5 | Canvases | harvest every known place into the record; canvas skills register in the wif stream's `## Canvases` | a canvas registry service |
| D-6 | Unpark keeps the record | `status: unparked` + timestamp; a re-park overwrites in place, git keeps history | delete on unpark |
| D-7 | Confirmation | only for lossy steps: any discard, or a forced side branch; exit 2 prints the plan and changes nothing | confirm every park; never confirm |
| D-8 | Hand-edited `.envrc` | record exported variable names (never values), then delete | copy it; keep the container |
| D-9 | Secrets | gitleaks on every park commit and record, plus a filename deny-list; fail closed when gitleaks is missing | deny-list only |
| D-10 | Profiles | one profile live in v1; others written but inert until their context repo exists; home out of scope | all live at once |
| D-11 | Packaging | four thin skills over one stdlib CLI, `park` | one skill with sub-commands; a plugin binary |
| D-13 | Issue tracker | read-only | writing park state to issues |
| D-14, D-17, D-18 | Live agents | interrupt (Esc), ask each for a handoff file in `<container>/.park/`, wait, close the pane; stop naming any blocked or silent agent | killing agents; letting them write the shared stream |
| D-15 | Drift on unpark | PR merged: recreate from the default branch and flag; PR closed with branch gone: `refs/pull/<n>/head`; default advanced: report, never rebase | auto-rebase; refuse |
| D-16 | Acceptance | fixture suite (temp repos, bare origins, fake gh/herdr/wif/gitleaks) plus real trial parks | manual testing only |
| D-19 | Docs outside the container | `record` copies referenced local-only docs to `external/<scope-relative path>` (`~/...`, `_root/...` otherwise), following one more level; pushed docs get a permalink; unpark restores when absent, never overwrites; `park attach` adds more later | listing paths only (lost on teardown); copying pushed docs too |

## Routine defaults (changeable)

- **Order of operations in preserve.** Plan (no change) -> confirm -> copy
  into the record -> scan the record -> stage, deny-list and gitleaks every
  repo -> commit, push and verify each (`git ls-remote`) -> only then revert,
  delete and drop stashes. A hit at any scan step changes nothing in the
  repos and pushes nothing anywhere.
- **Idempotence.** State is re-derived from git and the record on every run:
  a HEAD already on a remote ref is not pushed again; a HEAD that is a park
  commit (trailer) is pushed, not re-committed; copies already in the record
  stay. `manifest.json` is rewritten after each repo's push.
- **Push target** (A-6). Current branch normally. Detached HEAD or the default
  branch: a new branch `robin/<issue>-<slug>` when an issue is known, else
  `robin/<container>`. Approved PR, protected repo, or a PR state that cannot be
  read: the side branch (forced, park-owned). Extra worktrees (dir differs from
  the repo name) get `-<dir>` in either name so names never collide. A branch
  behind origin is fast-forwarded first; a diverged one blocks.
- **Side-branch mechanics** (A-8). Commit on the work branch, push
  `HEAD:refs/heads/<side>`, verify, then `reset --hard` to the PR head (else
  `origin/<branch>`, else the parent) so the worktree is clean at the PR head.
  The manifest records `park_commit {sha, branch, side, base}`; unpark runs
  `cherry-pick -n base..sha`.
- **File classes** (A-20, A-26). Dirty tracked: commit. Untracked: copy.
  Ignored: rebuildable classes (dependency dirs, build output, caches,
  `.direnv`, `*.pyc`, ...) skipped silently; the rest copied. Files over 1 MB
  and directories of more than 200 files are not copied (discards). Ignored
  files are not deleted by preserve; worktree removal does that.
- **Deny-list** (D-9). `.env*` (so `.envrc`), `*.pem`, `*.key`, `creds/`,
  `break-glass*`, plus `.dev.vars*`, `*.p12`, `*.pfx`, ssh `id_*` keys and
  `.netrc`. Never committed or copied; a deny-listed file with local changes
  to a tracked file blocks until decided `discard`.
- **Blockers** (exit 1 or 4, nothing changed): live agents still in the
  container, a diverged branch, no origin, a dirty submodule (its inner
  changes would be lost), a rebase/merge in progress, a nested git checkout
  in an untracked directory, decisions that ask to commit or copy a
  deny-listed file.
- **Stashes** (A-21). Stashes live in the common git dir, shared by every
  worktree of a repo; only those whose subject names a container branch
  (`WIP on <branch>:`, `On <branch>:`) are exported to
  `repos/<dir>/stash-<n>.patch` and dropped.
- **Container root.** Generated `.envrc`, `.direnv/` and `.closeout.json` are
  left for closeout. `.DS_Store` is deleted. `.park/handoff-*.md` go to the
  record's `handoffs/`. Everything else is copied to `container/` (or
  discarded by decision) and deleted, so closeout finds an empty directory. A
  root directory holding a nested git checkout is left in place, so closeout
  keeps the container and says so.
- **Context-repo commits** (A-2, A-24). `git add -A -- <record>` then
  `git commit -- <record>` (pathspec: other dirty or staged files in the clone
  are untouched), `pull --rebase --autostash`, push, retried on a race.
  Refuses when the clone is not on its default branch.
- **Live agents.** Agents whose cwd is under the container, minus this
  session's pane (`$HERDR_PANE_ID`, else `herdr pane current`). A prompt counts
  as delivered only when the agent's `state_change_seq` moves (the
  herdr-dispatch guard), retried three times. A blocked agent stops the step
  before any agent is touched. Several herdr sessions with none chosen count
  as unreadable (exit 3).
- **Canvases.** `## Canvases` lines in the wif stream first, then Artifact
  URLs in the stream body, container-root docs, any `artifacts/README.md` at
  depth <= 4, and auto-memory files that mention the container or its issue.
  Kind from nearby words (horizon, decision, delivery/tracker, brief), else
  `other`. The model adds matches from the Artifact list by title.
- **Unpark** reads `manifest.json` only. Extra worktrees and clones are made
  before `herdr-task`, which then builds the primary worktrees (attaching to
  the restored branch), the generated `.envrc` and the workspace. Files are
  copied back without overwriting. A marker `<container>/.park/unpark.json`
  makes a partial unpark re-runnable and is removed at the end. It starts no
  agents (A-25).
- **External docs** (D-19). After writing `stream.md`, `record` scans the
  stream (frontmatter and body) and the resume doc for absolute and `~/` paths
  under `$HOME` or the scope root. It also reads markdown link targets (`](x)`)
  in `handoffs/*` and `container/*` (relative ones resolve against the
  original container location) and in `repos/<dir>/**/*.md` (against the
  original repo location). `#anchor`, `?query`, `:line[:col]`, `:L1-L2`,
  trailing punctuation and URLs are dropped; globs and `<placeholder>` paths
  are ignored. Silently out of scope: the container, the parking lot,
  everything under `$CLAUDE_CONFIG_DIR` except auto-memory notes
  (`projects/<slug>/memory/*.md`, which are in scope), `~/.config`, `.git/`,
  and directories that hold the container or the context repo. Skipped and
  reported: deny-listed (a warning; this includes `.ssh`, `.aws`, `.gnupg`,
  `.docker`, `.kube`, `.password-store` at any depth and `.mcp.json`),
  rebuildable, binary (NUL in the
  first 8 KB), over 1 MB, directories of more than 200 files or that are a git
  checkout, and anything past 100 captured files.
  - **Classification.** No repo, untracked, ignored, modified, or last commit
    on no remote-tracking ref: copied. Otherwise pushed: a
    `https://github.com/<owner>/<repo>/blob/<sha>/<path>` permalink, or
    `<slug>@<sha>:<path>` off GitHub (slug from the raw `remote.origin.url`).
    Each repo is fetched with `--prune` once before its refs are trusted, so a
    branch deleted on the remote does not count; when origin cannot be
    reached the doc is copied.
  - **Following.** Captured `.md`, `.txt`, `.rst`, `.adoc` and `.org` docs are
    read for references one level further (two in all), cycle-safe by real
    path. A referenced directory stands for its files.
  - **Manifest and resume doc.** The manifest gains `external` (`original` in
    `~/` form, `record_path`, `state`, `repo`, `sha256`) and `external_refs`
    (`original`, `state`, `permalink`), merged by `original`, so a re-record
    keeps what `attach` added. An unchanged sha256 is not rewritten.
    `## Docs` keeps the model's lines and appends one auto line per doc.
    When they would push `AGENTS.md` over 200 lines they go to
    `external/INDEX.md`, and Docs links that file instead.
  - **Scan and undo.** The record scan (deny-list, gitleaks) covers
    `external/`. A hit undoes this run's copies and manifest change, and
    nothing is committed.
  - **`park attach <c> <path>... [--depth 1]`.** Works on `parking-lot/<c>`
    or `archive/<c>` with or without the container. It pulls first, captures
    the named paths and their references to `--depth` levels, refreshes the
    Docs auto lines, scans, commits only that record path and pushes. A named
    deny-listed path exits 4.
  - **Unpark.** Each `external` entry goes back to its original path when
    that path is absent. Present and identical: skipped. Present and
    different: left, and both paths reported. A missing repo checkout: skipped,
    so a later clone is not blocked by a stray directory. Nothing is ever
    overwritten.
  - **Inventory.** `external_docs` previews the same walk from the live stream,
    the container-root docs, `.park/` handoffs and untracked `.md` files in the
    worktrees. It copies nothing.
- **The CLI never calls the issue tracker.** The model reads the issue (title,
  state) per the overlay and puts it in the resume doc, as wif does.
- Tunables for tests: `PARK_SCOPE_ROOT`, `PARK_CONTEXT_REPO`, `PARK_HOSTNAME`,
  `PARK_POLL`, `PARK_PROMPT_TRIES`, `PARK_PROMPT_POLLS`, `PARK_PROMPT_STEP`,
  `PARK_ESC_SETTLE`.

## Interfaces it depends on

- `herdr-task-done <c> --root <scope> --park <record> [--dry-run]`: park-mode
  closeout; park parses `kept N:` and `done -- N removed, M kept`.
- `wif restore <snapshot.md> [--force]`, `wif mark --stream <c> -s active
  --backing herdr:<dir> --handoff-file <path>`, and the stream's `## Canvases`.
- `herdr agent list|get|send-keys|prompt`, `herdr pane close|current`,
  `herdr session list`; `gh pr list|view`; gitleaks 8.x (`git --staged` / `dir`
  from 8.19, `protect --staged` / `detect --no-git` before).
