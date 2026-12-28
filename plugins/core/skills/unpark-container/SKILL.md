---
name: unpark-container
description: Re-create a herdr container parked by /core:park-container from its parking record - branches, worktrees, clones, the files park copied, the wif stream and its resume prompt - and report what drifted while it was parked (PR merged or closed, branch moved, default branch ahead). Starts no agents. Use when Robin says unpark, resume or pick up a parked container, or runs /core:unpark-container <container>.
argument-hint: "<container>"
allowed-tools: Bash(park *) Bash(*/park-container/scripts/park *) Bash(git *) Bash(gh *) Read Write Grep Glob
---

# unpark-container

```
/core:unpark-container <container>
```

CLI: `park` on PATH, else `${CLAUDE_SKILL_DIR}/../park-container/scripts/park`.
Glossary and design: `../park-container/CONTEXT.md`, `../park-container/DESIGN.md`.

1. No name given, or unsure of it: `park list --all` and ask Robin which.
2. `park unpark <container> --dry-run`; show the per-repo plan in a few lines.
3. `park unpark <container>`. It pulls the context repo, moves an archived
   record back, restores branches (from origin, else the side branch, else
   `refs/pull/<n>/head`), adds extra worktrees and clones, restores the wif
   stream when this machine's Ledger lacks it, runs `herdr-task`, re-applies
   side-branch park commits as **uncommitted** changes, copies files back
   (never overwriting), restores the record's external docs to their original
   paths outside the container when those paths are absent, puts the resume
   prompt into the stream's `## Handoff`, marks the record `unparked` and
   pushes. Re-running after a failure is safe.
   - Exit 1 "already exists": the container directory is there and is not a
     partial unpark. Tell Robin; do not delete it.
4. Relay from its output, in this order:
   - the **Resume prompt**, verbatim;
   - drift: any `MERGED while parked` (remaining work needs a re-check),
     `CLOSED` or `refs/pull` warnings, branches moved or behind the default
     branch, and any `CONFLICT` re-applying a park commit;
   - canvases (kind, title, URL);
   - `.envrc` variable names to re-add (values were never kept) and stash
     patches left in the record (`git apply` them by hand if wanted);
   - the `-- External docs` report: what it restored, what it skipped (the
     original is present and identical, or its repo checkout is missing), and
     every `CONFLICT`. A conflict means the original changed since park: unpark
     left it as it was, so give Robin both paths to compare. Never copy over it.
   Re-applied side-branch changes must not be pushed to an approved PR or a
   protected repo without Robin's OK.
5. Tell Robin to start a session in the container with the profile launcher;
   wif's SessionStart hook hands it the resume prompt. Start no agents.
