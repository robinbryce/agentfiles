# Overlay — justgames profile

- **Canvas**: a private Artifact. It names people, PRs and operational detail, so never share or
  embed the link unless Robin asks.
- **Sources**: the page file, the seed documents and a short contract README sit beside the
  workstream's other canvas sources. That is the coordination container's archive worktree,
  under `<workstream>/artifacts/horizon/`, normally uncommitted on the container's branch. The
  canvas's own store is the record, not these files. Add a row for the horizon to that directory's
  artifacts README.
- **Ids**:
  - `decide` shares the workstream decision map's `Q` series. Set `--next-q` above the map's highest id at `init`.
  - `do` uses `Y` and `others` uses `X`, unless the tracker's step codes use those letters.
  - Links name Linear `ENG-NNNN` issues, GitHub PRs and comments, and tracker steps.
- **Lanes in practice**:
  - **`do`**: the person's merges, approvals and manual runs. Each run links its run board (the step's Linear issue, or a GitHub issue that stands in when the tracker is unreachable).
  - **`others`**: names a person or a review team. List who and what; don't offer chasing messages unless asked.
- **Not asks**: a standing ruling that something is not a gate goes in `meta/horizon.reminder`, never in a lane.
- **Coordination owns the sweep.** The coordination session runs it on each tick, records rulings into the decision map (`core:decision-map --update`), and points the tracker's "waiting on" field at the horizon.
- **Commit**: only the agentfiles skill itself is committed (conventional title, why in the body,
  the session's `Co-Authored-By`). Horizon sources stay with the workstream's other canvas sources.
