# Overlay — no profile, or an unknown one

- **Canvas**: a private Artifact where the tool exists; otherwise a local store under the plan
  directory with the "Needs you" block from `canvases.py footer`.
- **Sources**: the plan directory under the active `CLAUDE.md`'s `plans_root`, else the repo's
  `docs/plans/<plan-id>/horizon/`. If neither resolves, ask Robin where it should go rather than
  inventing a place.
- **Ids**: `Q`, `Y`, `X`, with `Q` shared with any decision map.
- **Commit**: the repo's own style; push without asking unless the branch's PR is currently approved.
