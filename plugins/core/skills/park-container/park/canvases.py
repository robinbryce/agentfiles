"""Canvas harvest (D-5, F-5): claude.ai Artifact URLs from every place they
are known to live. There is no registry; the wif stream's `## Canvases`
section (A-12) is the exact source once canvas skills register there."""
from __future__ import annotations
import os
import re
from pathlib import Path

from .util import files_under

ARTIFACT_RE = re.compile(r"https://claude\.ai/(?:code/)?artifact/[A-Za-z0-9_-]+")
LINK_RE = re.compile(r"\[([^\]]{1,120})\]\((https://claude\.ai/(?:code/)?artifact/[A-Za-z0-9_-]+)[^)]*\)")
CANVAS_LINE = re.compile(r"^\s*-\s*([^|]+?)\s*\|\s*([^|]*?)\s*\|\s*(https://\S+)\s*$")
KINDS = (("horizon", "horizon"), ("decision", "decision-map"), ("delivery", "delivery"),
         ("tracker", "delivery"), ("brief", "brief"))


def infer_kind(text: str) -> str:
    low = text.lower()
    for word, kind in KINDS:
        if word in low:
            return kind
    return "other"


def _title(line: str, url: str) -> str:
    for m in LINK_RE.finditer(line):
        if m.group(2) == url:
            return m.group(1).strip()
    t = line.replace(url, " ")
    t = re.sub(r"[\[\]()`*_>#|]", " ", t)
    t = re.sub(r"^\s*[-+*\d.]+\s+", "", t)
    t = " ".join(t.split()).strip(" :-–—")
    return t[:80]


def from_text(text: str, source: str) -> list[dict]:
    out = []
    lines = text.splitlines()
    for i, ln in enumerate(lines):
        for url in ARTIFACT_RE.findall(ln):
            near = " ".join(lines[max(0, i - 1):i + 1])
            out.append({"kind": infer_kind(near), "title": _title(ln, url), "url": url, "source": source})
    return out


def from_stream_section(text: str, source: str) -> list[dict]:
    """`## Canvases` lines: `- <kind> | <title> | <url>`."""
    out, inside = [], False
    for ln in text.splitlines():
        if ln.startswith("## "):
            inside = ln.strip() == "## Canvases"
            continue
        if inside:
            m = CANVAS_LINE.match(ln)
            if m:
                out.append({"kind": m.group(1).strip(), "title": m.group(2).strip(), "url": m.group(3).strip(),
                            "source": source})
    return out


def _read(p: Path) -> str:
    try:
        if p.stat().st_size > 2 * 1024 * 1024:
            return ""
        return p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def memory_key(path: Path) -> str:
    """Claude Code's project-dir sanitizer: every non-alphanumeric becomes '-'."""
    return re.sub(r"[^a-zA-Z0-9]", "-", str(path))


def harvest(container: str, cdir: Path, scope_root: Path,
            stream_text: str | None, issue: str | None, config_dir: Path | None) -> list[dict]:
    found: list[dict] = []
    if stream_text:
        found += from_stream_section(stream_text, "wif stream ## Canvases")
        found += from_text(stream_text, "wif stream")
    if cdir.is_dir():
        for p in sorted(cdir.iterdir()):
            if p.is_file() and p.suffix.lower() in (".md", ".txt", ".markdown"):
                found += from_text(_read(p), f"container/{p.name}")
        # artifacts/README.md at depth <= 4, inside worktrees too (often uncommitted there)
        for root, dirs, files in os.walk(cdir):
            depth = len(Path(root).relative_to(cdir).parts)
            dirs[:] = sorted(d for d in dirs if d not in ("node_modules", ".git") and depth < 4)
            if "README.md" in files and Path(root).name == "artifacts":
                p = Path(root) / "README.md"
                found += from_text(_read(p), str(p.relative_to(cdir)))
    if config_dir:
        needles = [n.lower() for n in (container, issue) if n]
        projects = config_dir / "projects"
        mem_dirs = [projects / memory_key(scope_root) / "memory"]
        mem_dirs += sorted(projects.glob(memory_key(cdir) + "*/memory")) if projects.is_dir() else []
        own = memory_key(cdir)
        for md in mem_dirs:
            if not md.is_dir():
                continue
            for p in files_under(md):
                if p.suffix != ".md":
                    continue
                text = _read(p)
                if md.parent.name.startswith(own) or any(n in text.lower() for n in needles):
                    found += from_text(text, f"memory/{p.name}")
    seen, out = set(), []
    for c in found:
        if c["url"] in seen:
            continue
        seen.add(c["url"])
        out.append(c)
    return out
