"""`park list` (describe-parked, A-16, A-29) and `park archive` (archive-parked,
A-11). list reads frontmatter only: fast, and no network."""
from __future__ import annotations
import json
from pathlib import Path

from . import ctxrepo, proc
from .profile import Profile, ensure_context_repo, require_supported
from .util import now, parse_iso, split_frontmatter


def records(lot: Path, archived: bool = False) -> list[dict]:
    base = lot / "archive" if archived else lot
    out = []
    if not base.is_dir():
        return out
    for d in sorted(base.iterdir()):
        if not d.is_dir() or d.name == "archive" or not (d / "AGENTS.md").is_file():
            continue
        fm, _ = split_frontmatter((d / "AGENTS.md").read_text(encoding="utf-8", errors="replace"))
        fm["_dir"], fm["_archived"] = str(d), archived
        fm.setdefault("container", d.name)
        out.append(fm)
    return out


def age_days(fm: dict) -> int | None:
    t = parse_iso(fm.get("parked_at", ""))
    return (now() - t).days if t else None


def list_cmd(prof: Profile, all_: bool, as_json: bool, out=print) -> int:
    require_supported(prof)
    lot = prof.parking_lot
    rows = [r for r in records(lot) if all_ or r.get("status") == "parked"]
    if all_:
        rows += records(lot, archived=True)
    rows.sort(key=lambda r: r.get("parked_at") or "")
    if as_json:
        out(json.dumps([{k: v for k, v in r.items() if not k.startswith("_")} | {"archived": r["_archived"],
                        "age_days": age_days(r), "record": r["_dir"]} for r in rows], indent=2))
        return 0
    if not rows:
        out(f"nothing parked{'' if lot and lot.is_dir() else f' (no parking lot at {lot})'}")
        return 0
    for r in rows:
        a = age_days(r)
        tags = (" [archived]" if r["_archived"] else "") + (" [unparked]" if r.get("status") == "unparked" else "")
        out(f"{r['container']}  {a if a is not None else '?'}d  {r.get('issue') or '-'}{tags}")
        out(f"    next: {r.get('next') or '-'}")
        out(f"    remaining: {r.get('remaining') or '-'}")
    return 0


def archive_cmd(prof: Profile, days: int, dry_run: bool, out=print) -> int:
    ctx = ensure_context_repo(prof)
    lot = prof.parking_lot
    old = [r for r in records(lot) if r.get("status") == "parked" and (age_days(r) or 0) > days]
    if not old:
        out(f"nothing parked more than {days} days ago")
        return 0
    for r in old:
        out(f"{'would archive' if dry_run else 'archive'} {r['container']} (parked {age_days(r)}d ago)")
    if dry_run:
        return 0
    ctxrepo.require_default_branch(ctx)
    paths = []
    for r in old:
        c = r["container"]
        (lot / "archive").mkdir(parents=True, exist_ok=True)
        if (lot / "archive" / c).exists():
            out(f"park: archive/{c} already exists; skipped {c}")
            continue
        proc.git_out(ctx, "mv", f"parking-lot/{c}", f"parking-lot/archive/{c}")
        paths += [f"parking-lot/{c}", f"parking-lot/archive/{c}"]
    if not paths:
        return 0
    names = ", ".join(r["container"] for r in old)
    sha = proc.git_out(ctx, "rev-parse", "HEAD")
    proc.git_out(ctx, "commit", "-q", "--no-verify", "-m",
                 f"parking-lot: archive records parked more than {days} days ago\n\n{names}\n", "--", *paths)
    new = proc.git_out(ctx, "rev-parse", "HEAD")
    out(f"park: archived ({new[:9] if new != sha else 'no commit'}); {ctxrepo.sync(ctx)}")
    return 0
