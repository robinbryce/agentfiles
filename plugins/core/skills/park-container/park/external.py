"""External docs (D-19): docs outside the container that the wif stream, the
resume doc, agent handoffs or captured container docs reference, and that
exist only on this machine.

`record` copies them into the record's `external/`, `attach` adds more to an
existing record (even after the container is gone), `inventory` previews
them read-only, and unpark restores them (never overwriting). A doc whose
last commit is on a remote ref is not copied: the record keeps a permalink.

Destinations: `external/<path relative to the scope root>`, else
`external/~/<path relative to $HOME>`, else `external/_root/<absolute path>`."""
from __future__ import annotations
import hashlib
import os
import re
import shutil
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, unquote

from . import ctxrepo, proc, scan
from .inventory import on_remote, slug
from .profile import Profile, ensure_context_repo, home
from .proc import ParkError, SECRET_HIT, TOO_LONG
from .util import (JUNK_NAMES, MAX_COPY_BYTES, MAX_COPY_DIR_FILES, REBUILDABLE_DIRS, is_denied, is_rebuildable,
                   sections, split_frontmatter, under)

RECORD_DEPTH = 2            # seeds' references, plus one more level from captured docs
MAX_CAPTURE = 100           # captured files per run; beyond this, warn and skip
SNIFF = 8192                # binary = a NUL byte in the first 8 KB
FOLLOW_SUFFIXES = (".md", ".markdown", ".mdx", ".txt", ".rst", ".adoc", ".org")
INDEX = "external/INDEX.md"

# ---- reference extraction
URL_RE = re.compile(r"\b[A-Za-z][A-Za-z0-9+.-]*://[^\s<>\"'`]*")
PATH_RE = re.compile(r"(?<![\w.~/\\$}-])(~?/[^\s<>\"'`|\[\](){}]+)")
LINK_RE = re.compile(r"\]\(\s*(<[^>\n]+>|[^)\s]+)(?:\s+(?:\"[^\"\n]*\"|'[^'\n]*'))?\s*\)")
SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
TRAIL = ".,;:!?`'\")]}>*"
LINE_SUFFIX = (re.compile(r":L\d+(?:-L?\d+)?$"), re.compile(r":\d+(?::\d+)?(?:-\d+)?$"))


def strip_suffixes(tok: str) -> str:
    """Drop #anchor, ?query, a trailing :line[:col] or :L1-L2, and trailing
    punctuation, backticks, quotes and brackets."""
    tok = tok.rstrip(TRAIL)
    for sep in ("#", "?"):
        i = tok.find(sep)
        if i == 0:
            return ""
        if i > 0:
            tok = tok[:i]
    for rx in LINE_SUFFIX:
        tok = rx.sub("", tok)
    return tok.rstrip(TRAIL)


def norm(p) -> Path:
    return Path(os.path.normpath(os.path.expanduser(str(p))))


def _forms(p: Path) -> list[Path]:
    n = norm(p)
    r = Path(os.path.realpath(n))
    return [n] if r == n else [n, r]


def _under_any(p: Path, base: Path | None) -> bool:
    if base is None:
        return False
    return any(under(a, b) for a in _forms(p) for b in _forms(base))


def refs(text: str, base: Path | None, roots: list[Path]) -> list[Path]:
    """Paths a text refers to, in order, without duplicates.

    Plain absolute paths count when under one of `roots` ($HOME, the scope
    root); `~/...` is expanded. Markdown link targets count when absolute, or
    relative with a known `base` directory. URLs are ignored. Existence is
    not checked here."""
    text = URL_RE.sub(" ", text or "")
    out: list[Path] = []
    for m in PATH_RE.finditer(text):
        nxt = text[m.end():m.end() + 1]
        tok = strip_suffixes(m.group(1))
        if nxt in ("<", "{", "$") or not tok or "*" in tok or tok in ("~", "/"):
            continue                                 # a template or glob, not a path
        p = norm(tok)
        if any(_under_any(p, r) for r in roots):
            out.append(p)
    for m in LINK_RE.finditer(text):
        t = m.group(1)
        if t.startswith("<") and t.endswith(">"):
            t = t[1:-1]
        t = strip_suffixes(unquote(t.strip()))
        if not t or SCHEME_RE.match(t):
            continue
        if t.startswith("~/") or t.startswith("/"):
            out.append(norm(t))
        elif base is not None:
            out.append(norm(Path(base) / t))
    return list(dict.fromkeys(out))


# ---- the context discovery runs in
@dataclass
class Ctx:
    home: Path
    scope: Path | None
    cdir: Path | None
    lot: Path | None
    cfg: Path | None
    context_repo: Path | None

    @property
    def roots(self) -> list[Path]:
        return [r for r in (self.home, self.scope) if r]

    def excluded(self, p: Path) -> str | None:
        """Silent exclusions: places something else already keeps."""
        if ".git" in p.parts or ".git" in Path(os.path.realpath(p)).parts:
            return "inside a .git directory"
        if _under_any(p, self.cdir):
            return "inside the container (preserve copies what is worth keeping)"
        if _under_any(p, self.lot):
            return "inside the parking lot"
        if self.cfg and _under_any(p, self.cfg / "wif"):
            return "the wif Ledger (stream.md is its snapshot)"
        if self.cfg and _under_any(p, self.cfg / "sessions"):
            return "Claude session state"
        if self.cfg and _under_any(p, self.cfg) and not _is_memory_note(p, self.cfg):
            return "agent config dir (only auto-memory notes are captured)"
        if _under_any(p, self.home / ".config"):
            return "user config (~/.config) is never captured"
        for inner in (self.cdir, self.context_repo):
            if inner and _under_any(inner, p):
                return "a directory that holds the container or the context repo"
        return None

    def tilde(self, p: Path) -> str:
        for b in _forms(self.home):
            for a in _forms(p):
                if under(a, b):
                    r = a.relative_to(b).as_posix()
                    return "~" if r == "." else "~/" + r
        return str(norm(p))

    def destination(self, p: Path) -> str:
        for base, prefix in ((self.scope, ""), (self.home, "~/")):
            if not base:
                continue
            for b in _forms(base):
                for a in _forms(p):
                    if under(a, b) and a != b:
                        return f"external/{prefix}{a.relative_to(b).as_posix()}"
        return "external/_root/" + str(Path(os.path.realpath(p))).lstrip("/")


def _is_memory_note(p: Path, cfg: Path) -> bool:
    """`<cfg>/projects/<slug>/memory/<name>.md`: the only agent-config files D-19 captures."""
    for b in _forms(cfg):
        for a in _forms(p):
            if under(a, b):
                parts = a.relative_to(b).parts
                return (len(parts) == 4 and parts[0] == "projects" and parts[2] == "memory"
                        and parts[3].endswith(".md"))
    return False


def context(prof: Profile, c: str) -> Ctx:
    cfg = os.environ.get("CLAUDE_CONFIG_DIR")
    return Ctx(home=home(), scope=prof.scope_root, cdir=prof.container_dir(c) if prof.scope_root else None,
               lot=prof.parking_lot, cfg=Path(cfg) if cfg else None, context_repo=prof.context_repo)


# ---- discovery
@dataclass
class Found:
    path: Path                   # as referenced (normalized, absolute)
    state: str                   # local-only | pushed | skipped
    reason: str
    depth: int
    repo: Path | None = None
    permalink: str | None = None
    warn: bool = False
    denied: bool = False
    explicit: bool = False


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _head(p: Path) -> bytes:
    try:
        with open(p, "rb") as fh:
            return fh.read(SNIFF)
    except OSError:
        return b"\0"


def read_text(p: Path) -> str | None:
    """A text file's content, or None when binary, unreadable or over 1 MB."""
    try:
        if p.stat().st_size > MAX_COPY_BYTES or b"\0" in _head(p):
            return None
        return p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def dir_files(d: Path, limit: int) -> list[Path] | None:
    """Files below d (rebuildable dirs, .git and junk skipped); None over `limit`."""
    out: list[Path] = []
    for root, dirs, files in os.walk(d):
        dirs[:] = sorted(x for x in dirs if x not in REBUILDABLE_DIRS and x != ".git")
        for f in sorted(files):
            if f in JUNK_NAMES:
                continue
            out.append(Path(root) / f)
            if len(out) > limit:
                return None
    return out


class Discovery:
    """Breadth-first walk from seed texts and explicit paths, cycle-safe (by
    real path), up to `max_depth` reference levels, capturing at most `cap`
    local-only files. Read-only: classification only, nothing is copied."""

    def __init__(self, ctx: Ctx, max_depth: int, cap: int = MAX_CAPTURE):
        self.ctx, self.max_depth, self.cap = ctx, max_depth, cap
        self.queue: deque = deque()
        self.seen: set[str] = set()
        self.found: list[Found] = []
        self.captured = 0
        self._top: dict[str, Path | None] = {}
        self._remote: dict[tuple[str, str], bool] = {}
        self._fetched: dict[str, bool] = {}

    def text(self, text: str | None, base: Path | None, depth: int = 0) -> None:
        for p in refs(text or "", base, self.ctx.roots):
            self.queue.append((p, depth + 1, False))

    def path(self, p, depth: int = 0, explicit: bool = False) -> None:
        self.queue.append((norm(p), depth, explicit))

    def run(self) -> list[Found]:
        while self.queue:
            p, depth, explicit = self.queue.popleft()
            if depth <= self.max_depth:
                self._visit(p, depth, explicit)
        return self.found

    # ---- one path
    def _skip(self, p: Path, why: str, depth: int, explicit: bool, warn: bool = False, denied: bool = False) -> None:
        self.found.append(Found(p, "skipped", why, depth, warn=warn, denied=denied, explicit=explicit))

    def _visit(self, p: Path, depth: int, explicit: bool) -> None:
        if not os.path.exists(p):
            return                                   # only existing paths count
        real = Path(os.path.realpath(p))
        if str(real) in self.seen:
            return
        self.seen.add(str(real))
        why = self.ctx.excluded(p)
        if why:
            if explicit:
                self._skip(p, why, depth, explicit)
            return
        if is_denied(p.as_posix()) or is_denied(real.as_posix()):
            self._skip(p, "deny-listed: never copied", depth, explicit, warn=True, denied=True)
            return
        if real.is_dir():
            self._visit_dir(p, real, depth, explicit)
            return
        if not real.is_file():
            return
        top = self._toplevel(real.parent)
        if is_rebuildable(self._class_rel(p, real, top)):
            self._skip(p, "rebuildable (dependency, build or cache output)", depth, explicit)
            return
        state, reason, link = self._classify(real, top)
        if state == "pushed":
            self.found.append(Found(p, "pushed", reason, depth, repo=top, permalink=link, explicit=explicit))
            if explicit:
                self._follow(p, real, depth)        # attach: the named paths' references, whatever their state
            return
        try:
            big = real.stat().st_size > MAX_COPY_BYTES
        except OSError:
            return
        if big:
            self._skip(p, "over 1 MB: not copied", depth, explicit, warn=True)
            return
        if b"\0" in _head(real):
            self._skip(p, "binary: not copied", depth, explicit, warn=True)
            return
        if self.captured >= self.cap:
            self._skip(p, f"over the {self.cap}-file cap: not copied (use park attach)", depth, explicit, warn=True)
            return
        self.captured += 1
        self.found.append(Found(p, "local-only", reason, depth, repo=top, explicit=explicit))
        self._follow(p, real, depth)

    def _follow(self, p: Path, real: Path, depth: int) -> None:
        if depth < self.max_depth and real.suffix.lower() in FOLLOW_SUFFIXES:
            self.text(read_text(real), p.parent, depth)

    def _visit_dir(self, p: Path, real: Path, depth: int, explicit: bool) -> None:
        top = self._toplevel(real)
        if is_rebuildable(self._class_rel(p, real, top)):
            self._skip(p, "rebuildable (dependency, build or cache output)", depth, explicit)
            return
        if (real / ".git").exists():
            self._skip(p, "a git checkout: name the files in it", depth, explicit)
            return
        files = dir_files(real, MAX_COPY_DIR_FILES)
        if files is None:
            self._skip(p, f"directory of more than {MAX_COPY_DIR_FILES} files: not copied", depth, explicit, warn=True)
            return
        for f in files:            # same depth as the directory; a deny-listed file inside it warns, never refuses
            self._visit(p / f.relative_to(real), depth, False)

    # ---- git
    def _toplevel(self, d: Path) -> Path | None:
        k = str(d)
        if k not in self._top:
            out = proc.git_ok(d, "rev-parse", "--show-toplevel")
            self._top[k] = Path(out) if out else None
        return self._top[k]

    def _class_rel(self, p: Path, real: Path, top: Path | None) -> str:
        """The path the rebuildable classes are judged on: repo-, scope- or home-relative."""
        for base in (top, self.ctx.scope, self.ctx.home):
            if base and _under_any(real, base):
                for b in _forms(base):
                    if under(real, b):
                        return real.relative_to(b).as_posix()
        return p.name

    def _classify(self, real: Path, top: Path | None) -> tuple[str, str, str | None]:
        """-> (state, reason, permalink)."""
        if not top:
            return "local-only", "not in a git repo", None
        rel = real.relative_to(Path(os.path.realpath(top))).as_posix()
        g = lambda *a: proc.git(top, "--no-optional-locks", "--literal-pathspecs", *a)     # read-only
        rc, out, _ = g("ls-files", "-z", "--", rel)
        if rc != 0 or not out.strip("\0"):
            ign = proc.git(top, "check-ignore", "-q", "--", rel)[0] == 0      # takes no pathspec magic
            return "local-only", "ignored" if ign else "untracked", None
        if g("status", "--porcelain", "--", rel)[1].strip():
            return "local-only", "modified", None
        sha = (g("log", "-1", "--format=%H", "--", rel)[1] or "").strip()
        if not sha:
            return "local-only", "modified", None
        if str(top) not in self._fetched:            # stale remote-tracking refs must not read as pushed
            self._fetched[str(top)] = proc.git(top, "fetch", "--prune", "--quiet", "origin", timeout=120)[0] == 0
        if not self._fetched[str(top)]:
            return "local-only", f"committed {sha[:9]}; origin not reachable to confirm it is pushed", None
        k = (str(top), sha)
        if k not in self._remote:
            self._remote[k] = on_remote(top, sha)
        if not self._remote[k]:
            return "local-only", f"committed {sha[:9]}, not pushed", None
        return "pushed", f"last commit {sha[:9]} is on a remote ref", permalink(top, sha, rel)


def permalink(top: Path, sha: str, rel: str) -> str:
    url = proc.git_ok(top, "config", "--get", "remote.origin.url")  # raw: insteadOf must not change the slug
    s = slug(url)
    if url and s and "github.com" in url:
        return f"https://github.com/{s}/blob/{sha}/{quote(rel)}"
    return f"{s or top.name}@{sha}:{rel}"


# ---- seeds
def _seed_file(d: Discovery, f: Path, base: Path | None) -> None:
    t = read_text(f)
    if t is not None:
        d.text(t, base, 0)


def record_seeds(d: Discovery, record: Path, resume: Path | None, cdir: Path) -> None:
    """stream.md and the resume doc (absolute references only), handoffs/*
    (original: <container>/.park/), container/* (original: the container dir)
    and the .md copies under repos/<dir>/ (original: that repo dir)."""
    for f in (record / "stream.md", resume):
        if f and f.is_file():
            _seed_file(d, f, None)
    hd = record / "handoffs"
    if hd.is_dir():
        for f in sorted(x for x in hd.iterdir() if x.is_file()):
            _seed_file(d, f, cdir / ".park")
    cont = record / "container"
    if cont.is_dir():
        for f in sorted(x for x in cont.rglob("*") if x.is_file() and not x.is_symlink()):
            _seed_file(d, f, (cdir / f.relative_to(cont)).parent)
    repos = record / "repos"
    if repos.is_dir():
        for rd in sorted(x for x in repos.iterdir() if x.is_dir()):
            for f in sorted(x for x in rd.rglob("*.md") if x.is_file() and not x.is_symlink()):
                _seed_file(d, f, (cdir / rd.name / f.relative_to(rd)).parent)


def preview(prof: Profile, c: str, cdir: Path, stream: Path | None, root_entries: list[dict],
            facts: list[dict]) -> list[dict]:
    """inventory: what record would capture, from the live wif stream and the
    container's docs. Nothing is copied."""
    d = Discovery(context(prof, c), RECORD_DEPTH)
    if stream and stream.is_file():
        _seed_file(d, stream, None)
    for e in root_entries:
        if e["class"] == "copy":
            for rel in e["files"]:
                _seed_file(d, cdir / rel, (cdir / rel).parent)
        elif e["class"] == "park":
            for name in e["files"]:
                _seed_file(d, cdir / ".park" / name, cdir / ".park")
    for f in facts:
        for e in f["untracked"] + f["ignored"]["in_doubt"]:
            for rel in e["files"]:
                if rel.endswith(".md") and not is_denied(rel):
                    p = Path(f["path"]) / rel
                    _seed_file(d, p, p.parent)
    out = []
    for x in d.run():
        row = {"path": str(x.path), "state": x.state}
        if x.reason:
            row["reason"] = x.reason
        out.append(row)
    return out


# ---- writing the record (with an undo for a failed scan)
class Undo:
    """Remembers each file's bytes before park writes or removes it."""

    def __init__(self):
        self.saved: dict[Path, bytes | None] = {}

    def keep(self, p: Path) -> None:
        if p not in self.saved:
            self.saved[p] = p.read_bytes() if p.is_file() else None

    def copy(self, src: Path, dst: Path) -> None:
        self.keep(dst)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        shutil.copystat(src, dst)

    def write_text(self, dst: Path, text: str) -> None:
        self.keep(dst)
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(text, encoding="utf-8")

    def remove(self, p: Path) -> None:
        if p.is_file():
            self.keep(p)
            p.unlink()

    def undo(self) -> None:
        for p, data in self.saved.items():
            if data is None:
                if p.exists():
                    p.unlink()
            else:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(data)
        self.saved.clear()


def capture(record: Path, ctx: Ctx, found: list[Found], m: dict, undo: Undo) -> dict:
    """Copy local-only docs into external/ (an unchanged sha256 is not
    rewritten) and merge `external` / `external_refs` into the manifest by
    original path. Entries not found this time are kept (attach adds them).
    -> {original: "new"|"updated"|"unchanged"} for the summary."""
    ext = {e["original"]: e for e in m.get("external", [])}
    xrefs = {e["original"]: e for e in m.get("external_refs", [])}
    status: dict[str, str] = {}
    for f in found:
        o = ctx.tilde(f.path)
        if f.state == "local-only":
            rp = ctx.destination(f.path)
            src = Path(os.path.realpath(f.path))
            digest = sha256(src)
            dst = record / rp
            if dst.is_file() and sha256(dst) == digest:
                status[o] = "unchanged"
            else:
                status[o] = "updated" if dst.exists() else "new"
                undo.copy(src, dst)
            old = ext.get(o)
            if old and old.get("record_path") != rp:
                undo.remove(record / old["record_path"])
            ext[o] = {"original": o, "record_path": rp, "state": "local-only",
                      "repo": ctx.tilde(f.repo) if f.repo else None, "sha256": digest}
            xrefs.pop(o, None)
        elif f.state == "pushed":
            old = ext.pop(o, None)
            if old:
                undo.remove(record / old["record_path"])
            xrefs[o] = {"original": o, "state": "pushed", "permalink": f.permalink}
    m["external"] = [ext[k] for k in sorted(ext)]
    m["external_refs"] = [xrefs[k] for k in sorted(xrefs)]
    return status


# ---- AGENTS.md ## Docs auto lines
AUTO_RE = re.compile(r"^- (?:Captured \(local-only\): `[^`]+` → |Pushed: `[^`]+` → |"
                     r"External docs \(\d+ captured, \d+ pushed\): \[external/INDEX\.md\])")


def auto_lines(m: dict) -> list[str]:
    L = [f"- Captured (local-only): `{e['original']}` → [{e['record_path']}]({quote(e['record_path'])})"
         for e in m.get("external", [])]
    L += [f"- Pushed: `{e['original']}` → {e['permalink']}" for e in m.get("external_refs", [])]
    return L


def index_link(m: dict) -> str:
    return (f"- External docs ({len(m.get('external', []))} captured, {len(m.get('external_refs', []))} pushed): "
            f"[{INDEX}]({INDEX})")


def index_text(m: dict) -> str:
    L = ["# External docs", "",
         "Docs from outside the container that park found referenced. Captured copies sit",
         "beside this file at their scope-root-relative path (`~/...` under $HOME,",
         "`_root/...` otherwise); unpark restores them when the original is absent.", ""]
    for e in m.get("external", []):
        rel = e["record_path"][len("external/"):]
        L.append(f"- Captured (local-only): `{e['original']}` → [{e['record_path']}]({quote(rel)})")
    for e in m.get("external_refs", []):
        L.append(f"- Pushed: `{e['original']}` → {e['permalink']}")
    return "\n".join(L) + "\n"


def strip_auto(docs: str) -> str:
    keep = [ln for ln in (docs or "").splitlines() if not AUTO_RE.match(ln)]
    text = "\n".join(keep).strip("\n")
    return "" if text.strip() == "- none listed" else text


def docs_body(model_docs: str, auto: list[str]) -> str:
    parts = [x for x in (strip_auto(model_docs), "\n".join(auto)) if x]
    return "\n".join(parts) or "- none listed"


def render_docs(record: Path, m: dict, render, max_lines: int, undo: Undo) -> str:
    """render(auto_lines) -> AGENTS.md text. When the auto lines would break
    the line cap, they go to external/INDEX.md and Docs links that file."""
    auto = auto_lines(m)
    text = render(auto)
    idx = record / INDEX
    if auto and len(text.splitlines()) > max_lines:
        text = render([index_link(m)])
        undo.write_text(idx, index_text(m))
    elif idx.exists():
        undo.remove(idx)
    if len(text.splitlines()) > max_lines:
        raise ParkError(f"the resume doc would be {len(text.splitlines())} lines; at most {max_lines} (A-28). "
                        "Shorten it or move detail into a file inside the record.", TOO_LONG)
    return text


def replace_section(text: str, name: str, body: str) -> str:
    lines = text.splitlines()
    head = f"## {name}"
    try:
        i = next(k for k, ln in enumerate(lines) if ln.strip() == head)
    except StopIteration:
        return text.rstrip("\n") + f"\n\n{head}\n\n{body.strip(chr(10))}\n"
    j = next((k for k in range(i + 1, len(lines)) if lines[k].startswith("## ")), len(lines))
    new = lines[:i + 1] + ["", body.strip("\n"), ""] + lines[j:]
    return "\n".join(new).rstrip("\n") + "\n"


# ---- summary
def summary(ctx: Ctx, found: list[Found], status: dict[str, str] | None, out=print) -> None:
    cap = [f for f in found if f.state == "local-only"]
    pushed = [f for f in found if f.state == "pushed"]
    skipped = [f for f in found if f.state == "skipped"]
    if not found:
        out("park: external docs: none referenced outside the container")
        return
    unchanged = sum(1 for f in cap if (status or {}).get(ctx.tilde(f.path)) == "unchanged")
    out(f"park: external docs: {len(cap)} captured" + (f" ({unchanged} unchanged)" if unchanged else "")
        + f", {len(pushed)} pushed (permalink only), {len(skipped)} skipped")
    for f in cap:
        o = ctx.tilde(f.path)
        st = (status or {}).get(o)
        out(f"    captured  {o} -> {ctx.destination(f.path)} ({f.reason}{', ' + st if st else ''})")
    for f in pushed:
        out(f"    pushed    {ctx.tilde(f.path)} -> {f.permalink}")
    for f in skipped:
        out(f"    {'WARNING' if f.warn else 'skipped'}   {ctx.tilde(f.path)}: {f.reason}")


# ---- park attach
def attach(prof: Profile, c: str, paths: list[str], depth: int, out=print) -> int:
    from .record import MAX_LINES
    from .unpark import find_record
    if depth < 0:
        raise ParkError("--depth must be 0 or more")
    abs_paths = [norm(os.path.abspath(os.path.expanduser(p))) for p in paths]
    missing = [str(p) for p in abs_paths if not os.path.exists(p)]
    if missing:
        raise ParkError("not found: " + ", ".join(missing))
    ctx_repo = ensure_context_repo(prof)
    ctxrepo.require_default_branch(ctx_repo)
    if ctxrepo.has_remote(ctx_repo):
        rc, o, e = proc.git(ctx_repo, "pull", "-q", "--rebase", "--autostash", "origin",
                            ctxrepo.default_branch(ctx_repo))
        if rc != 0:
            raise ParkError(f"git pull in {ctx_repo} failed: {(e or o).strip()}")
    record, archived = find_record(prof, c)
    if not record:
        raise ParkError(f"no parking record for {c} in {prof.parking_lot} (or its archive/)")
    m = ctxrepo.load_manifest(record) or {}
    ctx = context(prof, c)
    d = Discovery(ctx, depth)
    for p in abs_paths:
        d.path(p, 0, explicit=True)
    found = d.run()
    bad = [str(f.path) for f in found if f.explicit and f.denied]
    if bad:
        raise ParkError("deny-listed, never copied: " + ", ".join(bad), SECRET_HIT)
    undo = Undo()
    agents_md = record / "AGENTS.md"
    mpath = record / "manifest.json"
    undo.keep(mpath)
    try:
        status = capture(record, ctx, found, m, undo)
        if agents_md.is_file():
            old = agents_md.read_text(encoding="utf-8")
            _, body = split_frontmatter(old)
            model_docs = sections(body).get("Docs", "")
            text = render_docs(record, m, lambda auto: replace_section(old, "Docs", docs_body(model_docs, auto)),
                               MAX_LINES, undo)
            undo.write_text(agents_md, text)
        else:
            out(f"park: note: {agents_md} not written yet; `park record` adds the Docs lines")
        ctxrepo.save_manifest(record, m)
        bad = scan.denied_under(record)
        if bad:
            raise ParkError("deny-listed files in the record: " + ", ".join(bad), SECRET_HIT)
        scan.directory(record)
    except ParkError:
        undo.undo()
        raise
    summary(ctx, found, status, out)
    rel = f"parking-lot/archive/{c}" if archived else f"parking-lot/{c}"
    names = [ctx.tilde(f.path) for f in found if f.state in ("local-only", "pushed")]
    msg = (f"park({c}): attach external docs" + (f" [{m['issue']}]" if m.get("issue") else "") + "\n\n"
           + "".join(f"- {n}\n" for n in names[:20]) + (f"- ... and {len(names) - 20} more\n" if len(names) > 20 else "")
           + f"\nParked-Container: {c}\n")
    from .record import CONVENTIONS                  # lazy: record imports this module
    conv = ["parking-lot/AGENTS.md"] if ctxrepo.ensure_conventions(prof.parking_lot, CONVENTIONS) else []
    sha = ctxrepo.commit_paths(ctx_repo, [rel] + conv, msg)
    st = ctxrepo.sync(ctx_repo)
    out(f"park: attach {'committed ' + sha[:9] if sha else 'changed nothing'} in {record}; {st}")
    return 0


# ---- unpark
def restore(record: Path, m: dict, dry: bool) -> dict[str, list[str]]:
    """Copy each external doc back to its original path when absent. Present
    and identical: skipped. Present and different: left, both paths reported.
    Never overwrites."""
    rep: dict[str, list[str]] = {"restored": [], "skipped": [], "conflict": []}
    h = home()
    for e in m.get("external", []):
        o = e["original"]
        dst = h / o[2:] if o.startswith("~/") else Path(o)
        src = record / e["record_path"]
        if not src.is_file():
            rep["skipped"].append(f"{o} (missing from the record)")
            continue
        repo = e.get("repo")
        if repo:
            rp = h / repo[2:] if repo.startswith("~/") else Path(repo)
            if not (rp / ".git").exists() and not (dst.exists() or dst.is_symlink()):
                rep["skipped"].append(f"{o} (its repo checkout {rp} is missing: clone it, then copy {src} by hand)")
                continue
        if dst.exists() or dst.is_symlink():
            if dst.is_file() and sha256(dst) == sha256(src):
                rep["skipped"].append(f"{o} (present, identical)")
            else:
                rep["conflict"].append(f"{dst} differs from the record copy {src}; left as is")
            continue
        if not dry:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
        rep["restored"].append(o)
    return rep
