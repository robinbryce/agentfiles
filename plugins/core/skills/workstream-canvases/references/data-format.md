# Horizon data format

The horizon page holds no data in its source. Everything is in the page's database: on claude.ai,
the Artifact's `db`, read and written with the `ArtifactData` tool. A local store mirrors the same
layout as files. `scripts/canvases.py check` enforces what this page calls required.

## Store layout

| Path | What it holds |
|---|---|
| `asks/<id>` | One document per item waiting on a person. |
| `meta/horizon` | The workstream's name, links to its other canvases, id prefixes, the next free id per prefix, the last sweep time, and an optional reminder line. |
| `log/<YYYY-MM-DD-HHMMSS-id-event>` | One line per raise, ruling, close or correction. The event (`raise`, `rule`, `recorded`, `dropped`, `superseded`) keeps several events on one item in the same second apart; the page's own lines add `-page` after the event (`rule-page`, `reopen-page`). |

A local store holds `asks/<id>.json`, `meta/horizon.json` and `log/<id>.json`. That is the layout an
`ArtifactData` read with `out_dir` saves, so `check` and `footer` read either.

The page publishes with `canvases.py capabilities`:

- `db` with every collection readable at `view` and writable at `admin`;
- `user`, so the page knows who is ruling.

Sessions write as the owner through `ArtifactData`. The page itself writes only a ruling, its
`answered` state, and a log line.

## Lanes and ids

| Lane | Holds | Prefix (default) |
|---|---|---|
| `decide` | Decisions for the person. The id is shared with the workstream's decision map, and an ask keeps its id when ruled. | `Q` |
| `do` | Actions only the person can take: merge, approve, run a ceremony. | `Y` |
| `others` | Asks of other people: a review, an approval, an owner to name. | `X` |

`meta/horizon.prefixes` may override these. The overlay checks them against the tracker's step codes
so the two never collide.

**Allocating an id.** `meta/horizon.next` holds the next number per prefix.

1. Run `canvases.py allocate`. It takes the next number, validates the draft, and writes the ask plus a `meta/horizon` update that bumps `next`.
2. Send both in one `ArtifactData` batch, pinned with `if_version` on `meta/horizon`.

Two sessions cannot take the same id this way: the second batch fails on the pin, re-reads, and
allocates again. When the decision map already holds rulings, set `next.Q` above its highest id once,
at `init` (`--next-q`).

## `asks/<id>`

| Field | Lanes | Required | Meaning |
|---|---|---|---|
| `id`, `lane`, `state` | all | yes | `state` is one of `open`, `answered`, `recorded`, `dropped`, `superseded`. |
| `question` | all | yes | The question or action in one line, phrased as the person would scan it. |
| `context` | decide, do | yes | At most four lines (the checker rejects more) of plain language, with ids expanded: what this is and where it came from. |
| `blocks`, `whyNow` | decide | one of | What waits on it, and why it is being asked now. |
| `options[]` | decide | at least 2 | `{key, label, consequence}`. Each consequence says what that choice changes. |
| `recommendation` | decide | yes | `{key, why}`. The key names an option. |
| `who`, `unblocks`, `waitingSince` | others | yes | The person or team, what their answer unblocks, and since when. |
| `links[]` | all | at least 1 | `{label, url}`, https only. Points at the full context: PR line, issue comment, tracker step, thread. |
| `raisedBy` | all | yes | `{stream, session}` of the session that raised it. |
| `raisedAt`, `updated` | all | `raisedAt` | ISO-8601 UTC, e.g. `2026-12-13T11:16:02Z`. |
| `owner` | decide, do | no | Who must act, when that isn't the page owner. |
| `blockedBy` | all | no | What must happen first. The page marks the item blocked. |
| `order` | all | no | Sort order within the lane. |
| `ruling` | decide, do | when answered | `{text, option, via, by, at}`. `text` is the person's own words, verbatim. `via` is `page` or `chat`. |
| `resolution` | all | when closed | One line: what closed it, with evidence (a merge SHA, a run link, a ruling). |
| `recordedAs` | decide | when recorded | The decision's id in the decision map, normally the same id. |
| `supersededBy` | all | when superseded | The id that replaced it. |

## States

```
open ──► answered ──► recorded
  │                     ▲
  ├────────────────────-┘   (do / others: closed by evidence, no ruling needed)
  ├──► dropped      (resolution says why)
  └──► superseded   (supersededBy names the replacement)
```

- **`answered`** needs `ruling.text`. On the page, the owner's pick or note writes it. In chat ("Q12 a, because…"), the session writes it with `canvases.py rule`, quoting the person.
- **A recorded decision needs `ruling.text` and `recordedAs`.** A recommendation is never recorded as a ruling.
- **An action or an ask of others can close on evidence** (it merged, it ran, they approved) with a `resolution`. No ruling is needed.
- **The page owner can reopen an answered item.** Reopening is the one transition back (`answered` to `open`): it clears the ruling, and the log line it writes carries the cleared ruling text.

## Times

Every `raisedAt`, `updated`, `waitingSince`, `asOf` and `ruling.at` comes from the clock at the moment
of writing: `date -u +%Y-%m-%dT%H:%M:%SZ`, or `canvases.py`, which reads the clock itself. Never
estimate one. `check` rejects a time more than two minutes in the future. In the first pilot, two
sessions independently stamped estimated times 20–30 minutes ahead.

## `meta/horizon`

```json
{
  "title": "stg_example Horizon",
  "workstream": "eng-1234-example (ENG-1234)",
  "asOf": "2026-12-13T11:16:02Z", "asOfBy": "coordination (sweep)",
  "links": {"tracker": "https://…", "decisions": "https://…", "brief": "https://…"},
  "prefixes": {"decide": "Q", "do": "Y", "others": "X"},
  "next": {"Q": 69, "Y": 6, "X": 9},
  "reminder": "One standing line that is not an ask, e.g. a ruling that something is not a gate."
}
```

## Writing with `ArtifactData`

- **Read before you write.** `get` or `list` shows each document's `version`.
- **Pin every update.** Pass that version as `if_version`. A refused write means someone else changed the document: re-read it and redo your change, never overwrite theirs.
- **Batch.** The write commands of `canvases.py` print a `batch.json` whose array is the `writes` of one `ArtifactData` `batch` call. Each entry names its document file.
- **Small edits:** an `update` with only the changed fields is fine. Remove a field with `{"__delete__": true}`.
