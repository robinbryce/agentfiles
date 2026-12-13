#!/usr/bin/env python3
"""Helpers for a workstream's horizon: the canvas of every item waiting on a person.

Usage:
  canvases.py profile                          print the active profile and the overlay to load
  canvases.py page --title T --out FILE        write the horizon page from the template
  canvases.py capabilities                     print the publish `capabilities` for the page
  canvases.py init --title T --workstream W --out DIR [--tracker URL] [--decisions URL]
                   [--brief URL] [--reminder TEXT] [--next-q N] [--next-y N] [--next-x N]
                   [--prefix-decide P] [--prefix-do P] [--prefix-others P]
                                               write meta/horizon and a first log line, plus batch.json
  canvases.py check PATH...                    validate asks (files or store directories); exit 1 on errors
  canvases.py allocate --meta FILE --meta-version N --ask DRAFT --out DIR
                                               give a draft ask its id; write it, bump meta.next; batch.json
  canvases.py rule --ask FILE --version N --text WORDS [--option K] [--via chat] [--by NAME] --out DIR
                                               record a person's answer verbatim (state answered)
  canvases.py close --ask FILE --version N --state recorded|dropped|superseded --resolution TEXT
                    [--as ID] [--by ID] --out DIR
                                               close an item with what closed it
  canvases.py footer STORE [--url URL]         print the chat head: what needs the person, by id

Write commands print a batch.json path whose entries go to the ArtifactData tool as one `batch`
(each entry pinned with `if_version` when it updates an existing document). With `--store DIR`
they apply to a local store directory instead (asks/<id>.json, meta/horizon.json, log/<id>.json),
for harnesses without the Artifact tool.

The data format is references/data-format.md. Python 3.9+, standard library only.
Set CANVASES_NOW (ISO-8601 UTC) to fix the clock in tests.
"""
import argparse
import datetime
import html
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)
TEMPLATE = os.path.join(SKILL, "templates", "horizon.html")
PROFILES = ("forestrie", "justgames", "personal", "home")
LANES = ("decide", "do", "others")
DEFAULT_PREFIXES = {"decide": "Q", "do": "Y", "others": "X"}
STATES = ("open", "answered", "recorded", "dropped", "superseded")
CLOSED = ("recorded", "dropped", "superseded")
SKEW = datetime.timedelta(minutes=2)
TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$")
ID_RE = re.compile(r"^([A-Z]+)(\d+)$")
CAPABILITIES = {
    "db": {"rules": [{"path": p, "read": "view", "write": "admin"} for p in ("asks", "meta", "log")]},
    "user": {},
}


# ------------------------------------------------------------------ basics --

def now():
    fixed = os.environ.get("CANVASES_NOW")
    if fixed:
        return parse_ts(fixed)
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)


def iso(dt):
    return dt.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_ts(s):
    if not isinstance(s, str) or not TS_RE.match(s):
        raise ValueError(f"not an ISO-8601 UTC time like 2026-12-13T11:16:02Z: {s!r}")
    return datetime.datetime.strptime(s[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=datetime.timezone.utc)


def die(msg, code=2):
    print(f"canvases: {msg}", file=sys.stderr)
    sys.exit(code)


def load_doc(path):
    """A document as written by ArtifactData out_dir (bare data) or as a {id, data, version} row."""
    with open(path) as f:
        d = json.load(f)
    if isinstance(d, dict) and "data" in d and "version" in d and isinstance(d["data"], dict):
        d = dict(d["data"], id=d["data"].get("id", d.get("id")))
    return d


def prefixes_of(meta):
    """Lane → id prefix. Tolerates descriptive values ("Q (shared with the decision map)")."""
    out = dict(DEFAULT_PREFIXES)
    for lane, v in ((meta or {}).get("prefixes") or {}).items():
        m = re.match(r"[A-Z]+", str(v))
        if lane in LANES and m:
            out[lane] = m.group(0)
    return out


def store_paths(root):
    """(ask files, meta file or None) under a store directory, in either ArtifactData layout."""
    asks, meta = [], None
    for sub in ("asks",):
        d = os.path.join(root, sub)
        if os.path.isdir(d):
            asks += [os.path.join(d, n) for n in sorted(os.listdir(d)) if n.endswith(".json")]
    asks += [os.path.join(root, n) for n in sorted(os.listdir(root)) if n.startswith("asks--") and n.endswith(".json")]
    for cand in (os.path.join(root, "meta", "horizon.json"), os.path.join(root, "meta--horizon.json")):
        if os.path.isfile(cand):
            meta = cand
            break
    return asks, meta


# ------------------------------------------------------------------- check --

def _ts_errors(doc, field, limit, errs, required=False):
    v = doc.get(field)
    if v in (None, ""):
        if required:
            errs.append(f"{field} is missing")
        return
    try:
        t = parse_ts(v)
    except ValueError as e:
        errs.append(f"{field}: {e}")
        return
    if t > limit:
        errs.append(f"{field} {v} is in the future: take times from the clock (date -u), never estimate")


def _nonempty(v):
    return isinstance(v, str) and v.strip() != ""


def check_ask(a, prefixes=None, at=None):
    """Errors for one ask document (an empty list means it is valid)."""
    prefixes = prefixes or DEFAULT_PREFIXES
    limit = (at or now()) + SKEW
    errs = []
    if not isinstance(a, dict):
        return ["not a JSON object"]
    aid, lane, state = a.get("id"), a.get("lane"), a.get("state")
    m = ID_RE.match(aid) if isinstance(aid, str) else None
    if not m:
        errs.append(f"id {aid!r} is not a prefix and a number, like Q12")
    if lane not in LANES:
        errs.append(f"lane {lane!r} is not one of {', '.join(LANES)}")
    elif m and m.group(1) != prefixes[lane]:
        errs.append(f"id {aid} does not use the {lane} lane's prefix {prefixes[lane]}")
    if state not in STATES:
        errs.append(f"state {state!r} is not one of {', '.join(STATES)}")
    if not _nonempty(a.get("question")):
        errs.append("question is missing")
    links = a.get("links")
    if not isinstance(links, list) or not links:
        errs.append("links needs at least one entry pointing at the full context")
    else:
        for i, l in enumerate(links):
            if not isinstance(l, dict) or not str(l.get("url", "")).startswith("https://"):
                errs.append(f"links[{i}] needs an https:// url")
    rb = a.get("raisedBy")
    if not (isinstance(rb, dict) and _nonempty(rb.get("stream")) and _nonempty(rb.get("session"))):
        errs.append("raisedBy needs {stream, session}: the raising stream and its session")
    _ts_errors(a, "raisedAt", limit, errs, required=True)
    _ts_errors(a, "updated", limit, errs)
    keys = []
    if lane == "decide":
        if not _nonempty(a.get("context")):
            errs.append("context is missing")
        if not (a.get("blocks") or _nonempty(a.get("whyNow"))):
            errs.append("say what it blocks (blocks) or why now (whyNow)")
        opts = a.get("options")
        if not isinstance(opts, list) or len(opts) < 2:
            errs.append("a decision needs at least two options")
        else:
            for i, o in enumerate(opts):
                if not isinstance(o, dict) or not all(_nonempty(o.get(k)) for k in ("key", "label", "consequence")):
                    errs.append(f"options[{i}] needs key, label and consequence")
                else:
                    keys.append(o["key"])
            if len(set(keys)) != len(keys):
                errs.append("option keys repeat")
        rec = a.get("recommendation")
        if not isinstance(rec, dict) or rec.get("key") not in keys:
            errs.append("recommendation.key must name one of the options")
    elif lane == "do":
        if not _nonempty(a.get("context")):
            errs.append("context is missing")
    elif lane == "others":
        for f in ("who", "unblocks"):
            if not _nonempty(a.get(f)):
                errs.append(f"{f} is missing")
        _ts_errors(a, "waitingSince", limit, errs, required=True)
    ctx = a.get("context")
    if _nonempty(ctx) and len(ctx.strip().splitlines()) > 4:
        errs.append("context runs past four lines: link the detail instead")
    ruling = a.get("ruling")
    if ruling not in (None, {}):
        if not isinstance(ruling, dict):
            errs.append("ruling must be an object")
        else:
            if not _nonempty(ruling.get("text")):
                errs.append("ruling.text must hold the person's own words")
            if not _nonempty(ruling.get("by")):
                errs.append("ruling.by must name who gave the ruling")
            if ruling.get("via") not in ("page", "chat"):
                errs.append("ruling.via must be page or chat")
            _ts_errors(ruling, "at", limit, errs, required=True)
            if ruling.get("option") not in (None, "") and keys and ruling["option"] not in keys:
                errs.append(f"ruling.option {ruling['option']!r} is not an option")
    needs_words = state == "answered" or (lane == "decide" and state == "recorded")
    if needs_words and not (isinstance(ruling, dict) and _nonempty(ruling.get("text"))):
        errs.append(f"state {state} needs ruling.text in the person's own words; never record a recommendation as a ruling")
    if state in CLOSED and not _nonempty(a.get("resolution")):
        errs.append(f"state {state} needs resolution: what closed it, with evidence")
    if lane == "decide" and state == "recorded":
        ra = a.get("recordedAs")
        if not (isinstance(ra, str) and ID_RE.match(ra)):
            errs.append("a recorded decision needs recordedAs: its id in the decision map")
    if state == "superseded" and not (isinstance(a.get("supersededBy"), str) and ID_RE.match(a["supersededBy"])):
        errs.append("state superseded needs supersededBy: the id that replaced it")
    return errs


def check_meta(meta, at=None):
    errs = []
    limit = (at or now()) + SKEW
    if not _nonempty(meta.get("title")):
        errs.append("meta.title is missing")
    nxt = meta.get("next")
    for lane, v in (meta.get("prefixes") or {}).items():
        if lane in LANES and not re.match(r"[A-Z]+", str(v)):
            errs.append(f"meta.prefixes.{lane} must start with capital letters, got {v!r}")
    pre = prefixes_of(meta)
    if len(set(pre.values())) != len(LANES):
        errs.append(f"meta.prefixes must differ per lane, got {pre}")
    if not isinstance(nxt, dict) or any(not isinstance(nxt.get(pre[l]), int) for l in LANES):
        errs.append(f"meta.next needs an integer for each prefix {sorted(pre.values())}")
    _ts_errors(meta, "asOf", limit, errs)
    for k, v in (meta.get("links") or {}).items():
        if v and not str(v).startswith("https://"):
            errs.append(f"meta.links.{k} needs an https:// url")
    return errs


def cmd_check(paths):
    at = now()
    bad = 0
    seen = {}
    for p in paths:
        if os.path.isdir(p):
            files, meta_file = store_paths(p)
        else:
            files, meta_file = [p], None
        meta = load_doc(meta_file) if meta_file else None
        pre = prefixes_of(meta)
        if meta is not None:
            for e in check_meta(meta, at):
                print(f"{meta_file}: {e}")
                bad += 1
        for f in files:
            a = load_doc(f)
            errs = check_ask(a, pre, at)
            aid = a.get("id") if isinstance(a, dict) else None
            if aid in seen:
                errs.append(f"id {aid} also used by {seen[aid]}")
            seen[aid] = f
            if meta is not None and isinstance(aid, str):
                m = ID_RE.match(aid)
                nxt = (meta.get("next") or {}).get(m.group(1)) if m else None
                if m and isinstance(nxt, int) and int(m.group(2)) >= nxt:
                    errs.append(f"id {aid} is not below meta.next {m.group(1)}{nxt}: allocate ids with `allocate`")
            for e in errs:
                print(f"{f}: {e}")
            bad += len(errs)
    print("ok" if not bad else f"{bad} problem(s)")
    return 1 if bad else 0


# ------------------------------------------------------------------ writes --

class Out:
    """Collects documents; writes them as files plus batch.json, or applies them to a local store."""

    def __init__(self, out_dir=None, store=None):
        if not out_dir and not store:
            die("give --out DIR (an ArtifactData batch) or --store DIR (a local store)")
        self.out_dir, self.store, self.writes = out_dir, store, []

    def put(self, op, collection, doc_id, data, if_version=None):
        if self.store:
            path = os.path.join(self.store, collection, f"{doc_id}.json")
            os.makedirs(os.path.dirname(path), exist_ok=True)
            if op == "update" and os.path.exists(path):
                cur = load_doc(path)
                cur.update(data)
                data = cur
            flags = os.O_WRONLY | os.O_CREAT | (os.O_EXCL if op == "set" and collection in ("asks", "meta") else os.O_TRUNC)
            try:
                fd = os.open(path, flags, 0o644)
            except FileExistsError:
                die(f"{path} already exists: refusing to overwrite it: an ask's id is taken once (meta.next is behind the store), and init never replaces a live meta", 1)
            with os.fdopen(fd, "w") as f:
                json.dump(data, f, indent=1, ensure_ascii=False)
            self.writes.append(path)
            return
        os.makedirs(self.out_dir, exist_ok=True)
        path = os.path.abspath(os.path.join(self.out_dir, f"{collection}--{doc_id}.json"))
        with open(path, "w") as f:
            json.dump(data, f, indent=1, ensure_ascii=False)
        w = {"op": op, "collection": collection, "doc_id": doc_id, "file_path": path}
        if if_version is not None:
            w["if_version"] = int(if_version)
        self.writes.append(w)

    def log(self, at, aid, verb, text):
        """One log line; its id sorts by time and names the event: 2026-12-13-111602-q68-raise."""
        tag = re.sub(r"[^a-z0-9]+", "-", f"{aid}-{verb}".lower()).strip("-")
        self.put("set", "log", f"{at[:10]}-{at[11:13]}{at[14:16]}{at[17:19]}-{tag}", {"at": at, "id": aid, "text": text})

    def finish(self):
        if self.store:
            for p in self.writes:
                print(f"wrote {p}")
            return
        bp = os.path.abspath(os.path.join(self.out_dir, "batch.json"))
        with open(bp, "w") as f:
            json.dump(self.writes, f, indent=1)
        print(f"batch: {bp}  ({len(self.writes)} writes; pass them as ArtifactData action batch, writes = this file's array)")


def _validated(a, pre):
    if pre is None:
        # No --meta: the ask's own id sets its lane's prefix, so a horizon with custom prefixes still validates.
        m = ID_RE.match(a.get("id") or "")
        pre = {l: m.group(1) for l in LANES} if m else None
    errs = check_ask(a, pre)
    if errs:
        die("the ask is not valid:\n  " + "\n  ".join(errs), 1)


def cmd_init(args):
    at = iso(now())
    pre = {"decide": args.prefix_decide, "do": args.prefix_do, "others": args.prefix_others}
    nexts = {"decide": args.next_q, "do": args.next_y, "others": args.next_x}
    bad = [f"--prefix-{l} {v!r} is not capital letters only" for l, v in pre.items() if not re.fullmatch(r"[A-Z]+", v)]
    if bad:
        die("\n  ".join(["meta is not valid:"] + bad), 1)
    links = {k: v for k, v in (("tracker", args.tracker), ("decisions", args.decisions), ("brief", args.brief)) if v}
    meta = {
        "title": args.title, "workstream": args.workstream, "asOf": at, "asOfBy": "init",
        "links": links, "prefixes": pre,
        "next": {pre[l]: nexts[l] for l in LANES},
    }
    if args.reminder:
        meta["reminder"] = args.reminder
    errs = check_meta(meta)
    if errs:
        die("\n  ".join(["meta is not valid:"] + errs), 1)
    out = Out(args.out, args.store)
    out.put("set", "meta", "horizon", meta)
    out.log(at, "*", "init", f"Horizon created for {args.workstream}.")
    out.finish()


def cmd_allocate(args):
    if args.store:
        live = os.path.join(args.store, "meta", "horizon.json")
        if not os.path.exists(live) or not os.path.samefile(args.meta, live):
            die(f"in store mode --meta must be the store's own {live}, not a copy", 2)
    meta = load_doc(args.meta)
    draft = load_doc(args.ask)
    pre = prefixes_of(meta)
    lane = draft.get("lane")
    if lane not in LANES:
        die(f"the draft needs lane: one of {', '.join(LANES)}", 1)
    nxt = dict(meta.get("next") or {})
    p = pre[lane]
    if not isinstance(nxt.get(p), int):
        die(f"meta.next has no integer for {p}", 1)
    aid = f"{p}{nxt[p]}"
    nxt[p] += 1
    at = iso(now())
    a = dict(draft, id=aid, state="open", raisedAt=draft.get("raisedAt") or at, updated=at)
    _validated(a, pre)
    out = Out(args.out, args.store)
    out.put("set", "asks", aid, a)
    out.put("update", "meta", "horizon", {"next": nxt}, args.meta_version)
    out.log(at, aid, "raise", f"Raised by {a['raisedBy']['stream']}: {a['question']}")
    out.finish()
    print(f"id: {aid}")


def _live_ask(args):
    """The ask to change; in store mode it must be the store's own file, not a possibly stale copy."""
    a = load_doc(args.ask)
    if args.store:
        live = os.path.join(args.store, "asks", f"{a.get('id')}.json")
        if not os.path.exists(live) or not os.path.samefile(args.ask, live):
            die(f"in store mode --ask must be the store's own {live}, not a copy", 2)
    return a


def cmd_rule(args):
    a = _live_ask(args)
    if a.get("state") != "open":
        die(f"{a.get('id')} is {a.get('state')}, not open; reopen it on the page first if the answer changed", 1)
    keys = [o.get("key") for o in a.get("options") or [] if isinstance(o, dict)]
    if args.option and args.option not in keys:
        die(f"{a.get('id')} has no option {args.option!r} (options: {', '.join(keys) or 'none'})", 1)
    at = iso(now())
    ruling = {"text": args.text, "option": args.option, "via": args.via, "by": args.by, "at": at}
    upd = {"state": "answered", "ruling": ruling, "updated": at}
    _validated(dict(a, **upd), None if not args.meta else prefixes_of(load_doc(args.meta)))
    out = Out(args.out, args.store)
    out.put("update", "asks", a["id"], upd, args.version)
    out.log(at, a["id"], "rule", f"Answered via {args.via} by {args.by}: {args.text}")
    out.finish()


def cmd_close(args):
    a = _live_ask(args)
    if a.get("state") not in ("open", "answered"):
        die(f"{a.get('id')} is {a.get('state')}, not open or answered; a closed item is not closed again", 1)
    at = iso(now())
    upd = {"state": args.state, "resolution": args.resolution, "updated": at}
    if args.as_id:
        upd["recordedAs"] = args.as_id
    if args.by_id:
        upd["supersededBy"] = args.by_id
    _validated(dict(a, **upd), None if not args.meta else prefixes_of(load_doc(args.meta)))
    out = Out(args.out, args.store)
    out.put("update", "asks", a["id"], upd, args.version)
    out.log(at, a["id"], args.state, f"{args.state.capitalize()}: {args.resolution}")
    out.finish()


# -------------------------------------------------------------- read views --

def _days(s, at):
    try:
        return max(0, (at - parse_ts(s)).days)
    except ValueError:
        return None


def cmd_footer(args):
    files, meta_file = store_paths(args.store_dir)
    meta = load_doc(meta_file) if meta_file else {}
    url = args.url or ""
    at = now()
    asks = [load_doc(f) for f in files]
    live = [a for a in asks if a.get("state") in ("open", "answered")]
    order = lambda a: (LANES.index(a.get("lane")) if a.get("lane") in LANES else 9, a.get("state") == "answered", a.get("order") or 999, a.get("id"))
    mine = sorted([a for a in live if a.get("lane") in ("decide", "do")], key=order)
    others = [a for a in live if a.get("lane") == "others"]
    link = (lambda aid: f"{url}#{aid}") if url else (lambda aid: aid)
    title = meta.get("title", "Horizon")
    opened = [a for a in mine if a.get("state") == "open"]
    print(f"**Needs you** ({len(opened)} open in [{title}]({url}))" if url else f"**Needs you** ({len(opened)} open)")
    for a in mine:
        tag = "decide" if a["lane"] == "decide" else "do"
        extra = " (answered, waiting to be recorded)" if a.get("state") == "answered" else (" (blocked)" if a.get("blockedBy") else "")
        print(f"- [{a['id']}]({link(a['id'])}) {tag}: {a.get('question', '')}{extra}" if url else f"- {a['id']} {tag}: {a.get('question', '')}{extra}")
    if not mine:
        print("- nothing")
    waits = [d for d in (_days(a.get("waitingSince"), at) for a in others) if d is not None]
    oldest = f", oldest {max(waits)} days" if waits else ""
    ids = " ".join(a["id"] for a in sorted(others, key=order))
    print(f"Waiting on others: {len(others)}{oldest}" + (f" ({ids})" if ids else ""))
    return 0


def cmd_page(args):
    with open(TEMPLATE) as f:
        s = f.read()
    s = s.replace("{{TITLE}}", html.escape(args.title, quote=True))
    if "{{" in s:
        die("template still holds a {{placeholder}}", 1)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w") as f:
        f.write(s)
    print(f"page: {os.path.abspath(args.out)}")
    print("publish it with capabilities: " + json.dumps(CAPABILITIES))


def detect_profile():
    """Profile from CLAUDE_CONFIG_DIR (~/.claude-<profile>), else the wif account."""
    base = os.path.basename(os.environ.get("CLAUDE_CONFIG_DIR", "").rstrip("/"))
    raw = base[len(".claude-"):] if base.startswith(".claude-") else ""
    if not raw:
        try:
            out = subprocess.run(["wif", "where", "--json"], capture_output=True, text=True, timeout=10)
            raw = (json.loads(out.stdout or "{}").get("account") or "").strip()
        except (OSError, ValueError, subprocess.SubprocessError):
            raw = ""
    return (raw if raw in PROFILES else "default"), raw


def cmd_profile():
    p, raw = detect_profile()
    print(f"profile: {p}" + (f" (unrecognised: {raw})" if raw and p == "default" else ""))
    print(f"overlay: {os.path.join(SKILL, 'references', f'profile-{p}.md')}")


# -------------------------------------------------------------------- main --

def main(argv=None):
    ap = argparse.ArgumentParser(prog="canvases.py", description="Horizon store helpers.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("profile")
    sub.add_parser("capabilities")
    p = sub.add_parser("page"); p.add_argument("--title", required=True); p.add_argument("--out", required=True)
    p = sub.add_parser("check"); p.add_argument("paths", nargs="+")
    p = sub.add_parser("footer"); p.add_argument("store_dir"); p.add_argument("--url")

    def writes(p):
        g = p.add_mutually_exclusive_group(required=True)
        g.add_argument("--out"); g.add_argument("--store")

    p = sub.add_parser("init")
    for k in ("title", "workstream"):
        p.add_argument(f"--{k}", required=True)
    for k in ("tracker", "decisions", "brief", "reminder"):
        p.add_argument(f"--{k}")
    p.add_argument("--next-q", type=int, default=1); p.add_argument("--next-y", type=int, default=1)
    p.add_argument("--next-x", type=int, default=1)
    for lane in LANES:
        p.add_argument(f"--prefix-{lane}", default=DEFAULT_PREFIXES[lane], help="id prefix for the lane (capital letters)")
    writes(p)
    p = sub.add_parser("allocate")
    p.add_argument("--meta", required=True); p.add_argument("--meta-version", type=int)
    p.add_argument("--ask", required=True); writes(p)
    p = sub.add_parser("rule")
    p.add_argument("--ask", required=True); p.add_argument("--version", type=int)
    p.add_argument("--text", required=True); p.add_argument("--option")
    p.add_argument("--via", default="chat"); p.add_argument("--by", default="owner")
    p.add_argument("--meta"); writes(p)
    p = sub.add_parser("close")
    p.add_argument("--ask", required=True); p.add_argument("--version", type=int)
    p.add_argument("--state", required=True, choices=CLOSED); p.add_argument("--resolution", required=True)
    p.add_argument("--as", dest="as_id"); p.add_argument("--by", dest="by_id")
    p.add_argument("--meta"); writes(p)
    args = ap.parse_args(argv)

    if args.cmd == "profile":
        return cmd_profile()
    if args.cmd == "capabilities":
        print(json.dumps(CAPABILITIES))
        return 0
    if args.cmd in ("allocate", "rule", "close") and args.out and getattr(args, "meta_version" if args.cmd == "allocate" else "version") is None:
        die("give the document's current version (--meta-version / --version) so the write is pinned with if_version")
    return {"page": cmd_page, "check": lambda a: cmd_check(a.paths), "footer": cmd_footer, "init": cmd_init,
            "allocate": cmd_allocate, "rule": cmd_rule, "close": cmd_close}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main() or 0)
