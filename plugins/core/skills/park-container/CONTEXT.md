# park — parking herdr containers

The language of the `park-container`, `unpark-container`, `describe-parked`
and `archive-parked` skills and the `park` CLI under them. They exist so a
workstream can be put down for a while with nothing left on disk, and picked
up later from a record that is enough on its own.

## Language

**Container**:
A herdr task directory, `<scope root>/.worktrees-herdr/<container>/`, made by
`herdr-task`. It holds one git worktree (rarely a standalone clone) per repo,
plus loose files at its root. Its name is also the wif Stream id.
_Avoid_: task (in prose), workspace, worktree (a Container *holds* worktrees)

**Context repo**:
The profile's private git repo that holds parked agent context, one per
profile, cloned at the profile's scope. Park commits to it only under
`parking-lot/<container>/`, straight to its default branch.
_Avoid_: notes repo, archive repo

**Parking lot**:
`<context repo>/parking-lot/`: every Parking record, the conventions file
`AGENTS.md`, and `archive/` for records hidden by archive-parked.

**Parking record**:
`parking-lot/<container>/`: everything park keeps that has no other home. The
resume doc `AGENTS.md`, its machine-readable twin `manifest.json`, the wif
stream snapshot `stream.md`, mirrored root files under `container/`, in-doubt
files and stash patches under `repos/<dir>/`, agent handoffs under
`handoffs/`, and External docs under `external/`. Forgetting one is `git rm -r`.
_Avoid_: snapshot, backup

**Resume doc**:
The record's `AGENTS.md`: flat frontmatter (`status`, `parked_at`, `next`,
`remaining`, ...) and fixed sections, at most 200 lines, led by a Resume
prompt of at most 25 lines that unpark puts into the wif stream's `## Handoff`.

**Park commit**:
A commit park made to preserve local changes, subject
`park(<container>): preserve local work`, trailer `Parked-Container:
<container>` (find them with `git log --grep`). It goes to the branch the
changes were on, or to a Side branch.

**Side branch**:
`robin/<container>-park`, where a park commit goes when a standing rule
forbids pushing the work branch: its PR is approved, or the repo is
protected. The work branch is reset to its PR head; unpark re-applies the
side commit as uncommitted changes.

**Decisions**:
The JSON the model writes after inventory: per file `commit`, `copy` or
`discard`, plus canvases and commit-body context. Anything it leaves out gets
the default (dirty tracked: commit; untracked or ignored in doubt: copy).

**External doc**:
A file outside the Container that the wif stream, the resume doc, an agent
handoff or a captured container doc references, by absolute or `~/` path or
markdown link. If it exists only on this machine, park copies it into the
record's `external/`: no repo, untracked or ignored, modified, or committed but
not pushed. If its last commit is on a remote ref, the record keeps a
permalink instead. Unpark copies it back only when the original path is
absent. `park attach` adds more to an existing record.
_Avoid_: outside file, sibling doc

**Discard**:
A file park deletes without keeping it anywhere. Every discard is listed in
the plan and the record, and needs Robin's confirmation. Rebuildable
directories (dependencies, build output, caches) are not discards.

**Parked**:
A container torn down by park-container that has a Parking record with
`status: parked`. Also the wif stream status for it: torn down into the
parking lot, recoverable by unpark-container.
_Avoid_: paused, shelved (say parked)

**Unparked**:
A record whose container unpark re-created. It keeps the record (`status:
unparked`, `unparked_at`); parking again overwrites it in place.
