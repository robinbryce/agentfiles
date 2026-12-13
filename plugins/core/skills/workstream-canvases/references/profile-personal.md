# Overlay — personal profile

- **Canvas**: a private Artifact.
- **Sources**: the repo's plan directory, `docs/plans/<plan-id>/horizon/` (or `plans/` in small
  projects), on a branch in a worktree when the repo works through PRs.
- **Ids**: `Q` shared with the plan's decision map; `Y` and `X` for the other lanes. No tracker
  prefix.
- **No Artifact tool** (another harness): keep a local store under the plan directory
  (`--store <plan>/horizon/store`) and show the "Needs you" block from `canvases.py footer`.
- **Commit**: the repo's own style. Push without asking unless the branch's PR is currently approved;
  then confirm first, because a push dismisses the approval.
