---
id: plan-2612-01-workstream-canvases
title: "Workstream canvases: brief, tracker, decision map and horizon"
status: active
created: 2026-12-13
updated: 2026-12-13
repos: [agentfiles]
issues: []
refs:
  - plugins/core/skills/decision-map/SKILL.md
  - plugins/core/skills/decision-map/references/data-format.md
  - plugins/core/skills/wif/SKILL.md
  - plugins/core/skills/wif/DESIGN.md
  - plugins/core/skills/orchestrator-mode/SKILL.md
  - rules/expand-abbreviated-references.md
  - docs/plans/plan-2610-05-review-feedback-skill.md
---

# Plan plan-2612-01 — Workstream canvases: brief, tracker, decision map and horizon

**Status:** ACTIVE · **Created:** 2026-12-13

## Context

For multi-session work, Robin keeps three canvases per workstream:

- a **brief**: what we are building and why;
- a **decision map**: what has been ruled;
- a **delivery tracker**: who is doing what, and what is done, ready or blocked.

A coordination session keeps them current and hands work to longer-running delivery sessions.

Only the decision map has a skill ([core:decision-map](../../plugins/core/skills/decision-map/SKILL.md)). Robin has built the brief and tracker by hand at least twice, and each time the update rules lived in a local README.

**None of the three answers "what is waiting on a person right now?"** A review of one five-day justgames delivery (one coordination session, two delivery sessions, December 2026) measured these failures:

| Failure | Measured |
|---|---|
| Asks had no identity | 17 distinct asks were relisted about 80 times (about 4.7 each), under "1. 2. 3." numbers that changed every turn. Each relisting shortened the context: one ask went from a two-option block to a single line. |
| Asks had no home | No durable record of open asks existed. The decision map's open list was empty, and the tracker's "waiting on" field was two days stale while asks were pending. |
| Decisions were buried | The decision section was about 9% of a reply of about 5,900 characters. It started about 40% of the way in, after status. A References table took about 38%. |
| Context was lost | The coordination session compacted 7 times in 4 days. "I've lost track of where we are" came 5 minutes after one compaction. About 1 in 6 of Robin's coordination prompts were asking for context again or relaying to another session. |
| Asks came from many places | All three sessions asked Robin directly. The same question got opposite recommendations in two sessions. Relaying an ask between sessions dropped its reasons and links. |
| Recommendations recorded as rulings | Six decisions were recorded as Robin's rulings, but came from a list whose only answer covered a different item. |
| Latency | A self-contained ask (why it was open, options with costs, a recommendation, what it blocks) was ruled in 5 minutes. Asks relisted 7–9 times took 17–18 hours. |

Workarounds Robin built: a per-turn footer listing "Decisions for you / Yours / Asks of others" (a feedback memory scoped to one project directory), and pasting agent decision blocks back into a notes file to answer them.

## Goal

Give every workstream a **horizon**: a fourth canvas holding every item that waits on a person, each with a stable id and enough context to act on. Codify how all four canvases are created and kept current, in one core skill with profile overlays.

## Decisions

Ruled by Robin on 2026-12-13:

| # | Decision | Chosen | Rejected |
|---|---|---|---|
| H1 | Scope | **One horizon per workstream**, paired with its tracker and decision map. Cross-stream visibility comes from wif `ask` pointers, which roll counts up in `wif show` and the per-prompt `[wif]` line. | One horizon per profile; both a per-workstream page and a profile aggregate |
| H2 | Ruling channel | **On the page and in chat by id.** Each ask card takes a ruling from the page owner, and "Q68 b" in any session also works. | Chat only; page comments only |
| H3 | Skill scope | **One core skill owning brief, tracker and horizon**, which calls `core:decision-map` for the map. Horizon first. | Horizon only; extend decision-map to produce the horizon |
| H4 | Pilot | **A hand-built v0 horizon on a live justgames workstream now**, used by its coordination session. Its findings feed S1. | Wait for the next workstream |

Proposed defaults. Each stands until Robin rules on it:

| # | Proposal |
|---|---|
| P1 | **Ids from birth.** An ask takes the next id in the workstream's decision series when it is raised, and keeps that id through ruling into the decision map. Action items and asks of others use a per-workstream prefix, which the overlay checks against the tracker's step codes to avoid collisions. |
| P2 | **The raiser writes.** The session that raises an ask writes its document, because it holds the context. There is one document per ask, so writers never contend. The coordination session owns the transitions to recorded, dropped and superseded, and runs the sweep. This replaces "coordination writes every canvas". |
| P3 | **States.** `open → answered → recorded`, or `dropped` (with a reason) or `superseded` (by an id). `answered` requires the person's own words: `ruling.text`, `by`, `at` and `via` (page or chat). The page owner may reopen an `answered` item (`answered → open`): the ruling is cleared and the log line keeps its text. |
| P4 | **Ask shape, per lane, enforced by the validator** (Robin, 2026-12-13, review hold 1.1 on PR #32). Every ask has `question`, `links[]` (at least one, pointing at the full context), `raisedBy` (stream and session), `raisedAt` and `lane`. A decision (`decide`) adds `context` (at most 4 lines, plain language, ids expanded), `blocks` or `whyNow`, at least two `options[]` each with its `consequence`, and a `recommendation` naming one. An action (`do`) adds `context`. An ask of others adds `who`, `unblocks` and `waitingSince`. `owner` is optional and defaults to the page owner. The full table is in the skill's `references/data-format.md`. |
| P5 | **Chat contract.** No session puts an ask to a person in chat without a horizon id. A reply starts with what needs the person (id, one line and a link), then the status as a diff since the last turn, then references. The per-turn footer becomes one horizon line. |
| P6 | **Sweep.** On each coordination tick, re-check open items against live state (PR approved or merged, step done) and flag stale ones. Move answered asks into the decision map in one batch, rebuilding it once per sweep rather than once per ruling. Drop an item only with a reason. |
| P7 | **References rule.** In chat, an id that links to its horizon or tracker entry counts as expanded. This amends [rules/expand-abbreviated-references.md](../../rules/expand-abbreviated-references.md); it is Robin's rule to change. |
| P8 | **No standing horizon session.** Curation is a skill step in the coordination loop. A short "decision sitting" session is documented as an optional pattern: open the horizon, rule the batch, close. |
| P9 | **Where data lives.** The canvas's own database is the store. Template and generator sources sit where the overlay says. This repo is public, so overlays carry conventions only, never a workstream's data. |
| P10 | **wif `ask` pointers.** A new note kind, `wif ask <id> --url <horizon> "<title>"`, holds a pointer only. It is cleared with `--done` when the ask is recorded. It follows wif's rule of pointing at content rather than copying it, and the Ledger stays per account ([ADR-0001](../../plugins/core/skills/wif/docs/adr/0001-ledger-lives-in-account-config-dir.md)). |
| P11 | **Footer memory.** The per-project footer feedback is folded into P5's chat contract, so every session in the profile follows it. |
| P12 | **Rotation.** When `wif ctx` says ROTATE, the coordination session hands over instead of compacting. A fresh session reads the horizon and tracker and loses no asks. |

## Approach

### Horizon data model

The horizon is a db-backed Artifact page. It holds no data in its source.

- `asks/<id>`: the P4 fields plus `state`, `ruling`, `recordedAs`, `updated`.
  - Lanes: `decide` (decisions for the person), `do` (the person's own actions, such as merge, approve or run a ceremony), `others` (asks of other people, with what each unblocks).
- `meta/horizon`: workstream name, links to the brief, tracker and decision map, `asOf`, the id prefixes.
- `log/<YYYY-MM-DD-HHMMSS-id-event>`: one line per raise, ruling, record or drop; the seconds keep ids sorted by time, the event (`raise`, `rule`, `recorded`, `dropped`, `superseded`) keeps events on one item in the same second apart, and the page's own lines end in `-page`.
- Access rules: every collection is readable at `view`. Writes need `admin`; the owner holds it, and sessions write as the owner through `ArtifactData` with `if_version` pinned. The page itself writes only an ask's `ruling` and its `answered` state.
- Deep links: an artifact link passes a plain `#name` through to the page, so `<horizon url>#<id>` opens and highlights one ask. Chat replies use this as the ask's link.
- `meta/horizon.next` holds the next free id per lane. A raiser takes one and bumps it in the same batch, pinned with `if_version`, so two sessions cannot take the same id.

S1 (2026-12-13) is [`core:workstream-canvases`](../../plugins/core/skills/workstream-canvases/SKILL.md). The S0 pilot settled two field rules:

- every closed item carries `resolution` (what closed it, with evidence);
- `recordedAs` is only a decision-map id. An action or an ask of others may close on evidence; a decision closes only from the person's words.

S0 started on 2026-12-13 with the lane prefixes `Q` (shared with the decision map), `Y` (the person's actions) and `X` (asks of others). It was seeded with 14 asks from the coordination and delivery sessions' latest replies, and each session received the contract in P1–P6.

### Skill layout

```
plugins/core/skills/workstream-canvases/
  SKILL.md                     verbs: new | ask | rule | sweep | status
  references/data-format.md    horizon and tracker stores; the brief's sections
  references/chat-contract.md  P5
  references/profile-{default,justgames,personal,forestrie,home}.md
  scripts/canvases.py          profile | capabilities | page | init | check | allocate | rule | close | footer (stdlib only, like decision-map's build.py; no `index`)
  templates/{horizon,tracker,brief}.html
  tests/
```

What the overlays decide:

- justgames: private Artifacts, sources in the agent-archive clone, ENG ids, step lanes, the people rules, the fallback when a step's tracker is unreachable.
- personal and forestrie: sources in the repo's plan directory (FOR ids for forestrie). They may use a lighter set: map and horizon only, or a local HTML file where there is no Artifact tool.

### Slices

| Slice | What | Depends on |
|---|---|---|
| S0 | **Pilot (outside this repo).** A hand-built v0 horizon for a live justgames workstream, seeded from its open asks. Its sessions get the P1–P5 contract. Record what breaks. Ends after a week of use or when the workstream closes. | none |
| S1 | **Horizon in core.** The skill skeleton, the horizon template and data format, the validator, overlays, the chat contract; the `new --horizon`, `ask`, `rule`, `sweep` and `status` verbs (`status` prints the chat head via `footer`; stale items are flagged by the sweep's prose step, not by the script). | S0 findings |
| S2 | **wif `ask` pointers** (P10): CLI, dashboard counts, the `[wif]` line. | S1 |
| S3 | **decision-map provenance.** Take answered asks as input; refuse a ruled decision that has no ruling provenance; rebuild in batches (P6). | S1 |
| S4 | **Brief and tracker creation**, generalised from the hand-built instances. `new` creates all four canvases and their cross-links. | S1 |
| S5 | **Rules and rotation.** The P7 amendment once ruled; P12 guidance in orchestrator-mode. | Robin's P7 ruling |

## Rules check

| Rule | How this plan meets it |
|---|---|
| Profile separation | Mechanism in `plugins/core`; overlays picked from `CLAUDE_CONFIG_DIR`, as decision-map does. No workstream data in this public repo (P9). |
| [rules/clickable-references.md](../../rules/clickable-references.md) | Every ask carries at least one link (P4). |
| [rules/expand-abbreviated-references.md](../../rules/expand-abbreviated-references.md) | Unchanged until Robin rules on P7. |
| wif's "point, don't duplicate" | wif holds pointers only (P10). |

## Verification

- `python3 -m unittest discover -s plugins/core/skills/workstream-canvases/tests`. The validator rejects:
  - an ask that is missing a field its lane needs under P4, a link, or whose context runs past four lines;
  - `answered` without ruling text;
  - a timestamp in the future. Sessions take every time from the clock and never estimate one. In S0, two sessions independently wrote estimated times that were 20–30 minutes ahead.
- The wif tests cover `ask` add, list and done, plus the dashboard counts.
- decision-map `check` fails on a ruled decision that has no provenance.
- Pilot measures, compared with the baseline above:
  - listings per ask: target 1, because chat refers by id;
  - context-recovery prompts: target near 0;
  - time to ruling;
  - recorded rulings without ruling text: target 0.
