---
name: describe-parked
description: List the containers parked by /core:park-container, oldest first, each with its age, issue, next step and remaining work, read from the parking records' frontmatter (fast, no network). Use when Robin asks what is parked, what he put down, or runs /core:describe-parked.
argument-hint: "[--all]"
allowed-tools: Bash(park *) Bash(*/park-container/scripts/park *) Read
---

# describe-parked

```
/core:describe-parked [--all]
```

CLI: `park` on PATH, else `${CLAUDE_SKILL_DIR}/../park-container/scripts/park`.

1. Run `park list --json` (add `--all` when Robin asks for everything: it adds
   archived and unparked records).
2. Render one table, oldest first: container, age (days since parked), issue,
   next, remaining (leads with S, M or L). Mark archived and unparked rows.
   Nothing parked: say so in one line.
3. Offer `/core:unpark-container <container>` for any row, and
   `/core:archive-parked` when rows are older than 28 days.
