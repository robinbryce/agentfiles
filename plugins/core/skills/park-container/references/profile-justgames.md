# Overlay — justgames profile (live)

- **Scope root**: `~/Dev/justgames/code`; containers at `.worktrees-herdr/<container>/`.
- **Context repo**: `~/Dev/justgames/code/just-robin`, remote
  `git@github.com:SentientDogs/just-robin.git` (private). Cloned on first use when
  missing. Records go to `parking-lot/<container>/` on its default branch; other
  files in that clone are personal notes and are never swept into a park commit.
- **Issue**: Linear `ENG-<n>`, read from the wif stream's `issue:` or the container
  name (`eng-<n>-...`). Read its title and state for the resume doc through
  `core:linear-direct-api` with this profile's key rule. Never write to Linear.
- **Protected repo**: `flip-contracts`. Every park commit there goes to the side
  branch and needs Robin's yes to the printed plan, because any push to it needs
  his approval. Until the closeout's submodule false positive is fixed, a
  flip-contracts worktree with initialised submodules may be kept by closeout
  (exit 6): report it and stop.
- **Standing push rule**: never push to a PR whose review is approved; park reads
  `reviewDecision` again right before each push and uses the side branch.
- **Canvases**: private claude.ai Artifacts (horizon, decision map, delivery
  tracker, brief). They hold confidential design detail: list them in the record,
  never in a public repo or a work-repo commit message.
- **Park commit messages** land in team-visible repos: keep the decisions
  `context` to what the work is and where it stopped, no confidential detail.
