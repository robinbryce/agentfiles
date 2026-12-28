"""`park close`: run the closeout in park mode (spec 11.2/11.4, A-14). Requires
the record committed and pushed; runs the dry run first and stops (exit 6)
if anything would be kept, else the real run."""
from __future__ import annotations
import re
from pathlib import Path

from . import ctxrepo, proc
from .profile import Profile, ensure_context_repo
from .proc import ParkError, WOULD_KEEP
from .util import split_frontmatter

DONE_RE = re.compile(r"done -- (\d+) removed, (\d+) kept")
KEPT_RE = re.compile(r"(?:^|: )kept (\d+):\s*$")


def parse(text: str) -> tuple[int | None, int | None, list[str]]:
    """-> (removed, kept, kept reason lines) from herdr-task-done output."""
    removed = kept = None
    reasons: list[str] = []
    lines = text.splitlines()
    for i, ln in enumerate(lines):
        m = DONE_RE.search(ln)
        if m:
            removed, kept = int(m.group(1)), int(m.group(2))
        k = KEPT_RE.search(ln)
        if k:
            reasons = []
            for nxt in lines[i + 1:]:
                if nxt.startswith("    "):
                    reasons.append(nxt.strip())
                else:
                    break
    return removed, kept, reasons


def run(prof: Profile, c: str, cdir: Path, dry_run: bool, out=print) -> int:
    ctx = ensure_context_repo(prof)
    record = prof.record_dir(c)
    agents_md = record / "AGENTS.md"
    if not agents_md.is_file():
        raise ParkError(f"no parking record at {record}: run `park record` first")
    fm, _ = split_frontmatter(agents_md.read_text(encoding="utf-8"))
    if fm.get("status") != "parked":
        raise ParkError(f"{agents_md} has status {fm.get('status')!r}, not 'parked'")
    ok, why = ctxrepo.is_pushed(ctx, f"parking-lot/{c}")
    if not ok:
        raise ParkError(f"record not committed and pushed: {why}")
    if not proc.which("herdr-task-done"):
        raise ParkError("herdr-task-done is not on PATH")
    base = ["herdr-task-done", c, "--root", str(prof.scope_root), "--park", str(record)]
    rc, o, e = proc.run(base + ["--dry-run"], timeout=900)
    text = o + e
    removed, kept, reasons = parse(text)
    if rc != 0 or kept is None:
        raise ParkError(f"closeout dry run failed (rc {rc}):\n{text.strip()}")
    if kept > 0:
        out(f"park: closeout would keep {kept} item(s); nothing was removed:")
        for r in reasons:
            out(f"    {r}")
        out("park: fix those (or leave the container parked-in-place) and re-run `park close`")
        return WOULD_KEEP
    if dry_run:
        out(f"park: closeout dry run clean ({removed} would be removed, nothing kept)")
        return 0
    rc, o, e = proc.run(base, timeout=1800)
    text = o + e
    out(text.rstrip())
    removed, kept, reasons = parse(text)
    if rc != 0 or kept is None:
        raise ParkError(f"closeout failed (rc {rc})")
    if kept > 0:
        return WOULD_KEEP
    if "EXIT THIS SESSION" in text or "deferred" in text:
        out("park: parked. EXIT THIS SESSION now so the closeout reaper can finish "
            "(it removes this worktree, the container and the herdr workspace).")
    else:
        out(f"park: parked. Record: {agents_md}")
    return 0
