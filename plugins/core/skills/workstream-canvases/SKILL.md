---
name: workstream-canvases
description: Create and keep current a workstream's canvases, starting with its horizon, the page of every item waiting on a person. Each item gets a stable id from the moment it is raised, enough context to act on, and a deep link; the person rules on the page or by id in chat, and the coordination session sweeps answered items into the decision map. Profile overlays (justgames, forestrie, personal, home) say where sources live and how the page is published. Use when Robin starts a multi-session workstream or asks for a horizon, an open-asks or decisions-waiting canvas; when any session in a workstream with a horizon is about to put a decision, action or ask to Robin; when Robin answers an item by id; and on a coordination session's tick (sweep).
argument-hint: "[new|ask|rule|sweep|status] ..."
---

# workstream-canvases

```
/core:workstream-canvases new <workstream>      create the workstream's horizon and link its other canvases
/core:workstream-canvases ask                   raise an item for a person (any session in the workstream)
/core:workstream-canvases rule <id> <answer>    record a person's answer given in chat
/core:workstream-canvases sweep                 coordination tick: re-check, record, close, stamp
/core:workstream-canvases status                print the "Needs you" block for a reply
```

A workstream run by a coordination session and its delivery sessions keeps four canvases:

| Canvas | Answers | Made by |
|---|---|---|
| Brief | What we are building and why | by hand for now (plan-2612-01 S4) |
| Delivery tracker | Who is doing what; done, ready or blocked | by hand for now (S4) |
| Decision map | What has been ruled | [`core:decision-map`](../decision-map/SKILL.md) |
| **Horizon** | What is waiting on a person, with enough context to act | **this skill** |

Only the horizon is in scope today. The horizon is the page Robin opens to unblock work; its items
link into the other three. Formats: [references/data-format.md](./references/data-format.md).
Chat rules: [references/chat-contract.md](./references/chat-contract.md). Helper:
`${CLAUDE_SKILL_DIR}/scripts/canvases.py` (Python 3.9+, stdlib only). Origin:
[PROVENANCE.md](./PROVENANCE.md).

```bash
C=${CLAUDE_SKILL_DIR}/scripts/canvases.py
```

## 1. Profile overlay

```bash
python3 $C profile
```

The command reads `CLAUDE_CONFIG_DIR` (falling back to the wif account) and prints which
`references/profile-<p>.md` to load: forestrie, justgames, personal or home, else default. Load that
file now. It says:

- where sources live;
- whether the page is an Artifact or a local store;
- the id conventions;
- how to commit.

Never apply another profile's overlay.

## 2. `new` — create a workstream's horizon

Once per workstream, normally from its coordination session.

1. **Find the other canvases.** Look in the workstream's sources README, memory, or the wif stream for the tracker, decision map and brief. Read the decision map's highest decision id (`build.py extract`), so the horizon's decisions continue its series.
2. **Write the page.**

   ```bash
   python3 $C page --title "<workstream> Horizon" --out <sources>/horizon/<slug>-horizon.html
   ```

   Publish it as a private Artifact with `icon: "compass"`, a one-sentence `description`, and the `capabilities` the command prints. This is a new page, so follow the Artifact tool's rules for one; the template already meets the page contract. A page with a database gets no automatic thumbnail: say once that Robin can set one from the Share menu. Then register it on the stream: `wif canvas horizon <url> "<workstream> Horizon"` (hand-made `delivery` and `brief` pages use those kinds).
3. **Create its metadata.**

   ```bash
   python3 $C init --title "<workstream> Horizon" --workstream "<stream id> (<issue>)" \
     --tracker <url> --decisions <url> [--brief <url>] [--reminder "<standing line>"] \
     --next-q <map's highest + 1> --out <scratch>/init
   ```

   Send `batch.json` as one `ArtifactData` `batch` to the new page's url.
4. **Seed it.** Gather what is waiting on a person from the sessions' latest replies, the tracker's "waiting on" field and open PRs, checking live state first. One seed in the pilot was already done when written. `ask` (§3) each item.
5. **Write the sources README.** Put it beside the page: the url, the deep-link form `#<id>`, and a pointer to [references/chat-contract.md](./references/chat-contract.md). Add the horizon to the workstream's artifacts README, as the overlay says.
6. **Tell every session in the workstream.** Message each one directly (not relayed): the url, the README path, and that from now on they raise asks there and refer by id. Point the tracker's "waiting on" field at the horizon.

## 3. `ask` — raise an item

Any session in the workstream, before putting anything to a person in chat.

1. **Read the current metadata.** `ArtifactData get meta/horizon` with `out_dir`, and note its `version`.
2. **Draft the ask as JSON.** Leave out the `id`; fill the fields of its lane from [data-format.md](./references/data-format.md):
   - a one-line `question`;
   - at most four lines of `context` with ids expanded;
   - `blocks` or `whyNow`;
   - for a decision, at least two `options`, each with its `consequence`, plus a `recommendation`;
   - at least one `links` entry pointing at the full context;
   - `raisedBy`: your stream and session.
3. **Allocate and send.**

   ```bash
   python3 $C allocate --meta <out_dir>/meta/horizon.json --meta-version <v> --ask draft.json --out <scratch>/ask
   ```

   Send `batch.json` as one `ArtifactData` `batch`. If the pinned `meta/horizon` write is refused, another session took an id first: re-read and allocate again.
4. **Refer to it.** In chat give the id, one line, and `<url>#<id>`. A delivery session also messages coordination the id, and only the id.

**Updating an item.** Read it, then send an `update` of the changed fields pinned with `if_version`, for example a new `blockedBy`, a fresh link, or `waitingSince` when the wait restarts. Change `updated` with it, from the clock.

## 4. `rule` — record a chat answer

Robin answers on the page, which writes the ruling itself, or by id in chat.

1. **Read the item** (`ArtifactData get asks/<id>` with `out_dir`), noting its `version`.
2. **Write the ruling.** Quote his words exactly. Never paraphrase or tidy them.

   ```bash
   python3 $C rule --ask <out_dir>/asks/<id>.json --version <v> --option <key> \
     --text "<Robin's words, verbatim>" --via chat --by Robin --out <scratch>/rule
   ```

3. **Send it** as one `batch`.

If the answer could belong to more than one item ("yes", "2"), ask which id rather than guessing.
An action Robin reports done ("I merged #12") is `rule` on the `do` item, with his words as the text.

## 5. `sweep` — the coordination tick

The coordination session runs this on each tick, or at least once per working session.

1. **Read the whole store** into a scratch directory:
   - `ArtifactData list asks` with `out_dir`;
   - `get meta/horizon` with `out_dir`;
   - then `python3 $C check <dir>`, and fix anything it reports.
2. **Re-check each open item against live state.** PR approved or merged, step done, run passed, issue closed. Close what is done:

   ```bash
   python3 $C close --ask <dir>/asks/<id>.json --version <v> --state recorded --resolution "<what closed it, with evidence>" --out <scratch>/close
   ```

   Update what changed (`blockedBy`, `waitingSince`).
   Flag stale items in the sweep's reply: any open item whose `updated` is more than 7 days old, and any ask of others waiting more than 7 days (`status` prints the oldest). Ask the person whether to keep, drop or re-raise each; do not close one without a `resolution`. An automated stale flag in `canvases.py` is deferred.
3. **Record answered decisions.** Add each to the decision map under the same id, with Robin's `ruling.text` as its source (`core:decision-map`, "Updating an existing map"). Rebuild and republish the map once per sweep, not once per ruling. Then `close --state recorded --as <id>` each one.
4. **Drop or supersede** only with a `resolution` that says why. A dropped decision that should be reconsidered later becomes a new ask with a new id.
5. **Stamp the sweep.** Update `meta/horizon` with `asOf` from the clock and `asOfBy`. One log line per change comes with each command's batch.

## 6. `status` — the "Needs you" block

```bash
python3 $C footer <dir> --url <horizon url>
```

The command reads a fresh copy of the store. Its output opens the reply whenever anything is open;
see [chat-contract.md](./references/chat-contract.md).

## Rules

- **The horizon is the only home for open asks.** No parallel lists in footers, tracker fields or status docs; those point here.
- **Never record a recommendation as a ruling.** A decision is recorded only from `ruling.text`.
- **Take every time from the clock** (`date -u +%Y-%m-%dT%H:%M:%SZ`, or let `canvases.py` stamp it). Never estimate one.
- **One document per item; every update pinned with `if_version`;** never overwrite another session's change.
- **The session with the context writes the ask;** relaying loses it.
- **Local store:** where there is no Artifact tool, or the overlay says local, pass `--store <dir>` instead of `--out`. The commands then write the files directly, and `footer` reads them.
