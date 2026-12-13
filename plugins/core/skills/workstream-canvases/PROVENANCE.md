# Provenance

- **Origin.** On 2026-12-13 Robin assessed a five-day, three-session justgames delivery. One coordination session and two delivery sessions had a brief, a delivery tracker and a decision map, but no place where open asks lived. The plan and its evidence are [plan-2612-01](../../../../docs/plans/plan-2612-01-workstream-canvases.md). Robin ruled H1–H4 and asked for a pilot, then for this skill.
- **Pilot (S0).** A hand-built horizon for that workstream, used the same day by its sessions. It was seeded from the sessions' open asks. One decision was raised, answered on the page and recorded in the decision map within the hour. Lessons folded in here:
  - **Two sessions stamped estimated times** well in the future, so `check` rejects future times and the write commands take the clock.
  - **Two sessions closed items with different fields** (`resolution` and a free-text `recordedAs`), so there is one `resolution` field and `recordedAs` is only a decision-map id.
  - **A seeded item was already done**, so `new` checks live state before seeding.
  - **Two sessions held different lists** of asks of others, so each session writes its own asks and there is one home.
  - **An artifact link passes a plain `#name` through to the page**, so every item has a deep link.
- **Generalised here.**
  - The page is a template with its title filled in (`canvases.py page`).
  - Ids come from `meta/horizon.next`, taken and bumped in one pinned batch.
  - Profiles follow the overlay pattern of `core:decision-map`, `orchestrator-mode` and `review-fix-cycle`.
  - A local store (`--store`) serves harnesses without the Artifact tool.
