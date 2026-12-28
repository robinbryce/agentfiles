"""`park record`: write the parking record's AGENTS.md (spec 11.1, D-4), the
wif stream snapshot and the parking-lot conventions file, capture referenced
local-only docs from outside the container into external/ (D-19), scan, then
commit only the record path and push (A-24). Exit 5 when the resume doc is too
long."""
from __future__ import annotations
import shutil
from pathlib import Path

from . import ctxrepo, external, inventory as inv_mod, scan
from .profile import Profile, ensure_context_repo
from .proc import ParkError, TOO_LONG, SECRET_HIT
from .util import hostname, iso, now, render_frontmatter, sections, split_frontmatter

KEYS = ("container", "profile", "status", "parked_at", "parked_on", "unparked_at", "issue", "next", "remaining", "prs")
ORDER = ("Resume prompt", "Worktrees", "Canvases", "Docs", "Locked decisions", "Remaining work", "Dead ends",
         "Agent handoffs", "Discarded")
MAX_LINES = 200          # A-28
MAX_PROMPT = 25          # the wif ## Handoff shape

CONVENTIONS = """# Parking lot

Containers torn down by `/core:park-container` and recoverable by
`/core:unpark-container`. Written by the `park` CLI; edit records by hand only
to correct them.

## Layout

```
parking-lot/
  AGENTS.md              this file
  <container>/
    AGENTS.md            resume doc: frontmatter + Resume prompt, Worktrees, Canvases,
                         Docs, Locked decisions, Remaining work, Dead ends,
                         Agent handoffs, Discarded (at most 200 lines)
    manifest.json        machine-readable twin of the Worktrees table (unpark reads this)
    stream.md            the wif stream as it was at park time
    container/           files that sat directly in the container directory
    repos/<dir>/         in-doubt files at their repo-relative paths, stash-<n>.patch
    handoffs/            per-agent handoff files written at park time
    external/            local-only docs from outside the container that the stream,
                         resume doc, handoffs or container docs referenced: at their
                         scope-root-relative path, ~/... under $HOME, _root/... otherwise
                         (external/INDEX.md lists them when AGENTS.md has no room)
  archive/<container>/   records hidden by archive-parked
```

## Use

- See what is parked: `park list` (`/core:describe-parked`); `--all` adds archived
  and unparked records.
- Resume: `/core:unpark-container <container>` (CLI `park unpark <container>`). It
  re-creates the worktrees from `manifest.json`, restores files, and puts the
  Resume prompt into the wif stream's `## Handoff`. It copies each `external/`
  doc back to its original path when that path is absent; it never overwrites,
  and reports any original that differs from the record copy.
- Add docs to a record later, even after the container is gone:
  `park attach <container> <path>...`. A doc already pushed is recorded as a
  permalink instead of a copy.
- Hide old records: `park archive` (`/core:archive-parked`) moves records parked
  more than 28 days ago to `archive/`. Unpark accepts archived records.
- Forget a record completely: `git rm -r parking-lot/<container>` and commit.

## Rules

- Park commits only `parking-lot/<container>/` (and this file when it is new),
  straight to the default branch; other files in this clone are never swept in.
- Every record is secret-scanned (gitleaks) before commit; `.env*`, `.envrc`,
  keys, `creds/` and `break-glass*` files are never copied here.
- Records are exempt from any pruning of dated notes in this repo: they are
  kept until archived or removed by hand.
- An unparked record stays with `status: unparked`; parking the container again
  overwrites it in place, so git history holds every park.
"""


def read_resume(path: Path) -> tuple[dict, dict[str, str]]:
    text = path.read_text(encoding="utf-8")
    fm, body = split_frontmatter(text)
    return fm, sections(body)


def worktrees_table(m: dict) -> list[str]:
    L = ["| repo | dir | branch | sha | PR | park commit |", "|---|---|---|---|---|---|"]
    for r in m.get("repos", []):
        pr = r.get("pr")
        prs = (f"[#{pr['number']}]({pr['url']}) {pr.get('state', '')}" if pr and pr.get("url")
               else (f"#{pr['number']} {pr.get('state', '')}" if pr else "-"))
        pc = r.get("park_commit")
        pcs = f"`{pc['sha'][:9]}` on `{pc['branch']}`" + (" (side branch)" if pc.get("side") else "") if pc else "-"
        L.append(f"| {r['repo']} | {r['dir']}{' (clone)' if r.get('kind') == 'clone' else ''} | "
                 f"`{r.get('branch') or 'detached'}` | `{(r.get('head') or '')[:9]}` | {prs} | {pcs} |")
    return L


def canvases_table(m: dict) -> list[str]:
    cv = m.get("canvases") or []
    if not cv:
        return ["- none found"]
    L = ["| kind | title | URL |", "|---|---|---|"]
    for c in cv:
        L.append(f"| {c.get('kind') or 'other'} | {(c.get('title') or '').replace('|', '/')} | {c['url']} |")
    return L


def discarded_lines(m: dict) -> list[str]:
    L = [f"- `{d['path']}`: {d['reason']}" for d in m.get("discarded", [])]
    if m.get("envrc_vars"):
        L.append("- hand-edited container `.envrc` (differed from the herdr-task template) exported: "
                 + ", ".join(f"`{v}`" for v in m["envrc_vars"]) + ". Values were not kept; re-add after unpark.")
    for s in m.get("stashes", []):
        L.append(f"- stash exported to `{s['patch']}` and dropped")
    return L or ["- nothing"]


def build(prof: Profile, c: str, m: dict, resume_fm: dict, secs: dict[str, str], handoff_files: list[str],
          status: str, parked_at: str, unparked_at: str = "", docs_auto: list[str] | None = None) -> str:
    prs = ", ".join(f"{r['repo']}#{r['pr']['number']}" for r in m.get("repos", []) if r.get("pr"))
    fm = {"container": c, "profile": prof.name, "status": status, "parked_at": parked_at, "parked_on": hostname(),
          "unparked_at": unparked_at, "issue": m.get("issue") or resume_fm.get("issue") or "",
          "next": resume_fm.get("next", ""), "remaining": resume_fm.get("remaining", ""), "prs": prs}
    body = {
        "Resume prompt": secs.get("Resume prompt", ""),
        "Worktrees": "\n".join(worktrees_table(m)),
        "Canvases": "\n".join(canvases_table(m)),
        "Docs": external.docs_body(secs.get("Docs", ""), list(docs_auto or [])),
        "Locked decisions": secs.get("Locked decisions", "") or "- none recorded",
        "Remaining work": secs.get("Remaining work", "") or "- see `remaining` above",
        "Dead ends": secs.get("Dead ends", "") or "- none recorded",
        "Agent handoffs": secs.get("Agent handoffs", "") or "\n".join(
            f"- [{Path(h).name}](handoffs/{Path(h).name})" for h in handoff_files),
        "Discarded": "\n".join(discarded_lines(m)),
    }
    out = [render_frontmatter(fm, KEYS).rstrip("\n"), "", f"# Parked: {c}", ""]
    for name in ORDER:
        if name == "Agent handoffs" and not body[name].strip():
            continue                                  # only when D-18 produced any
        out += [f"## {name}", "", body[name].strip("\n"), ""]
    return "\n".join(out).rstrip("\n") + "\n"


def run(prof: Profile, c: str, resume: str, out=print) -> int:
    ctx = ensure_context_repo(prof)
    ctxrepo.require_default_branch(ctx)
    record = prof.record_dir(c)
    m = ctxrepo.load_manifest(record)
    if not m:
        raise ParkError(f"no manifest.json in {record}: run `park preserve` first")
    rpath = Path(resume)
    if not rpath.is_file():
        raise ParkError(f"resume file not found: {resume}")
    rfm, secs = read_resume(rpath)
    missing = [k for k in ("next", "remaining") if not rfm.get(k, "").strip()]
    if missing:
        raise ParkError(f"{resume}: frontmatter needs {', '.join(missing)} (one line each; remaining leads with S, M or L)")
    prompt = secs.get("Resume prompt", "").strip("\n")
    if not prompt.strip():
        raise ParkError(f"{resume}: needs a '## Resume prompt' section (at most {MAX_PROMPT} lines)")
    if len(prompt.splitlines()) > MAX_PROMPT:
        raise ParkError(f"{resume}: Resume prompt is {len(prompt.splitlines())} lines; at most {MAX_PROMPT} "
                        "(move detail to a linked file inside the record)", TOO_LONG)
    if rfm["remaining"].strip()[:1] not in ("S", "M", "L"):
        out("park: note: `remaining` should lead with a size (S, M or L)")
    handoffs = sorted(p.name for p in (record / "handoffs").glob("*.md")) if (record / "handoffs").is_dir() else []
    t = iso(now())
    text = build(prof, c, m, rfm, secs, handoffs, "parked", t)
    n = len(text.splitlines())
    if n > MAX_LINES:
        raise ParkError(f"the resume doc would be {n} lines; at most {MAX_LINES} (A-28). Shorten resume.md or move "
                        "detail into a file inside the record and link it.", TOO_LONG)
    created_conv = False
    conv = prof.parking_lot / "AGENTS.md"
    if not conv.exists():
        conv.parent.mkdir(parents=True, exist_ok=True)
        conv.write_text(CONVENTIONS, encoding="utf-8")
        created_conv = True
    sf = inv_mod.stream_file(prof, c)
    if sf:
        shutil.copy2(sf, record / "stream.md")
    else:
        out(f"park: note: no wif stream '{c}' in this profile's Ledger; stream.md not written")

    # D-19: docs outside the container that only this machine has
    undo = external.Undo()
    undo.keep(record / "manifest.json")
    ectx = external.context(prof, c)
    disc = external.Discovery(ectx, external.RECORD_DEPTH)
    external.record_seeds(disc, record, rpath, prof.container_dir(c))
    found = disc.run()
    try:
        status = external.capture(record, ectx, found, m, undo)
        external.summary(ectx, found, status, out)
        text = external.render_docs(record, m, lambda auto: build(prof, c, m, rfm, secs, handoffs, "parked", t,
                                                                  docs_auto=auto), MAX_LINES, undo)
        n = len(text.splitlines())
        (record / "AGENTS.md").write_text(text, encoding="utf-8")
        m["parked_at"] = t
        m["state"] = "recorded"
        ctxrepo.save_manifest(record, m)
        bad = scan.denied_under(record)
        if bad:
            raise ParkError("deny-listed files in the record: " + ", ".join(bad), SECRET_HIT)
        scan.directory(record)
    except ParkError:
        undo.undo()
        raise
    paths = [f"parking-lot/{c}"] + (["parking-lot/AGENTS.md"] if created_conv else [])
    msg = (f"park({c}): parking record" + (f" [{m['issue']}]" if m.get("issue") else "") + "\n\n"
           f"Parked from {hostname()} at {t}.\nRepos: " + ", ".join(r["dir"] for r in m.get("repos", [])) + "\n\n"
           f"Parked-Container: {c}\n")
    sha = ctxrepo.commit_paths(ctx, paths, msg)
    status_line = ctxrepo.sync(ctx)
    out(f"park: record {'committed ' + sha[:9] if sha else 'unchanged'} at {record}/AGENTS.md ({n} lines); {status_line}")
    out("park: next: `park close` (it runs the closeout dry run first); `park attach` adds any other doc worth keeping")
    return 0
