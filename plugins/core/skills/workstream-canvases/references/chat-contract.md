# Chat contract for a workstream with a horizon

This applies to every session working in a workstream that has a horizon: coordination and delivery
alike. It replaces per-turn decision footers.

## Why

In the first multi-session workstream measured:

- 17 asks were relisted about 80 times under per-turn "1. 2. 3." numbers, and each relisting lost context;
- the decision section was about 9% of a reply and started 40% of the way in, after status;
- the person asked for context again about once in every six prompts;
- the same question got opposite recommendations from two sessions;
- six recommendations were recorded as rulings without the person's words.

A stable id and one durable home fix the cause, not just the symptom.

## Rules

1. **Raise before you ask.** Never put a decision, action or ask to the person in chat unless it has a horizon id. Write it first (SKILL.md, `ask`), then refer to it.
2. **The session that has the context writes the ask.** A delivery session writes its own asks and messages coordination only the id. Relaying an ask between sessions loses its reasons and links.
3. **Refer, don't restate.** In chat an item is its id, one line and its deep link (`<horizon url>#<id>`). The full context lives on the card.
4. **Reply order:**
   1. what needs the person: the "Needs you" block;
   2. what changed since the last turn: a diff, not a full status;
   3. references.
5. **Answers by id.** The person may answer on the page or in chat ("Q12 a", "Q12: drop it, we accept the risk"). Record a chat answer with `canvases.py rule`, quoting their words verbatim. If an answer could belong to more than one item, ask which id; never guess.
6. **Never record a recommendation as a ruling.** A decision is recorded only from `ruling.text`.
7. **One home for open asks.** Don't keep a parallel list in a tracker field, a status doc or a memory. Those point at the horizon.

## The "Needs you" block

`canvases.py footer <store> --url <horizon url>` prints it from a fresh read of the store:

```
**Needs you** (2 open in [stg_example Horizon](https://claude.ai/artifact/abc))
- [Q12](https://claude.ai/artifact/abc#Q12) decide: Keep the stage approval gate?
- [Y3](https://claude.ai/artifact/abc#Y3) do: Run block D on the PAW (blocked)
Waiting on others: 4, oldest 3 days (X2 X5 X6 X7)
```

Put it first in the reply when anything is open, or a single "Horizon: nothing waiting on you · link"
line when nothing is. A delivery session that reports progress per turn may keep its own status
block. Its footer becomes the "Needs you" block.

## References tables

Where the profile requires a References table for every abbreviation, an id from the horizon gets
one row: its question and its deep link. A proposed amendment (plan-2612-01 P7) would let the linked
id stand on its own; until it is ruled, keep the row.
