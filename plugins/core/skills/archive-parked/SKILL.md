---
name: archive-parked
description: Hide parking records older than four weeks from /core:describe-parked by moving them to parking-lot/archive/ in the context repo (a git mv, committed and pushed; unpark still accepts them). Use when Robin asks to archive or tidy old parked items, or runs /core:archive-parked.
argument-hint: ""
allowed-tools: Bash(park *) Bash(*/park-container/scripts/park *) Read
---

# archive-parked

```
/core:archive-parked
```

CLI: `park` on PATH, else `${CLAUDE_SKILL_DIR}/../park-container/scripts/park`.

1. Run `park archive`. It moves every record with `status: parked` whose
   `parked_at` is more than 28 days ago to `parking-lot/archive/<container>/`,
   commits only those paths and pushes. Unparked records are hidden by status
   and never moved.
2. Report which containers it archived, or that none were old enough.
   `park list --all` still shows archived records; `/core:unpark-container`
   moves one back. Forgetting a record completely is
   `git rm -r parking-lot/<container>` in the context repo, by Robin.
