"""The context repo (R-16) and the parking record's machine-readable twin,
manifest.json (spec 11.1). Commits touch only named paths (A-2, A-24)."""
from __future__ import annotations
import json
from pathlib import Path

from . import proc
from .proc import ParkError
from .util import atomic_write

MANIFEST_KEYS = ("version", "container", "profile", "scope_root", "issue", "parked_at", "repos", "envrc_vars",
                 "stashes", "canvases", "restore_files", "external", "external_refs")


def load_manifest(record: Path) -> dict | None:
    p = record / "manifest.json"
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except ValueError as e:
        raise ParkError(f"{p}: not valid JSON ({e})")


def save_manifest(record: Path, m: dict) -> None:
    ordered = {k: m[k] for k in MANIFEST_KEYS if k in m}
    ordered.update({k: v for k, v in m.items() if k not in ordered})
    atomic_write(record / "manifest.json", json.dumps(ordered, indent=2, ensure_ascii=False) + "\n")


def has_remote(ctx: Path) -> bool:
    return proc.git_ok(ctx, "remote", "get-url", "origin") is not None


def default_branch(ctx: Path) -> str:
    ref = proc.git_ok(ctx, "symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD")
    if ref and ref.startswith("origin/"):
        return ref[len("origin/"):]
    for cand in ("main", "master"):
        if proc.git_ok(ctx, "rev-parse", "--verify", "-q", f"refs/remotes/origin/{cand}"):
            return cand
    cur = proc.git_ok(ctx, "symbolic-ref", "-q", "--short", "HEAD")
    if cur:
        return cur
    raise ParkError(f"{ctx}: cannot tell the context repo's default branch")


def require_default_branch(ctx: Path) -> str:
    """A-24: records go straight to the default branch."""
    d = default_branch(ctx)
    cur = proc.git_ok(ctx, "symbolic-ref", "-q", "--short", "HEAD")
    if cur != d:
        raise ParkError(f"context repo {ctx} is on '{cur or 'detached HEAD'}', not its default branch '{d}'; "
                        "park commits records straight to the default branch (switch it back first)")
    return d


def commit_paths(ctx: Path, paths: list[str], message: str) -> str | None:
    """Stage and commit only `paths` (pathspec commit: other dirty or staged
    files in the clone are left exactly as they were). -> sha or None."""
    present = [p for p in paths if (ctx / p).exists() or proc.git_ok(ctx, "ls-files", "--", p)]
    if not present:
        return None
    proc.git_out(ctx, "add", "-A", "--", *present)
    rc, _, _ = proc.git(ctx, "diff", "--cached", "--quiet", "--", *present)
    if rc == 0:
        return None
    proc.git_out(ctx, "commit", "-q", "--no-verify", "-m", message, "--", *present)
    return proc.git_out(ctx, "rev-parse", "HEAD")


def sync(ctx: Path, tries: int = 3) -> str:
    """pull --rebase --autostash, push; retry the push on a race (A-24)."""
    if not has_remote(ctx):
        return "no remote: committed locally only"
    d = default_branch(ctx)
    last = ""
    for _ in range(max(1, tries)):
        rc, out, err = proc.git(ctx, "pull", "-q", "--rebase", "--autostash", "origin", d)
        if rc != 0:
            raise ParkError(f"git pull --rebase --autostash in {ctx} failed: {(err or out).strip()}")
        rc, out, err = proc.git(ctx, "push", "-q", "origin", f"HEAD:refs/heads/{d}")
        if rc == 0:
            return f"pushed to origin/{d}"
        last = (err or out).strip()
    raise ParkError(f"push of {ctx} to origin/{d} failed after {tries} tries: {last}")


def is_pushed(ctx: Path, rel: str) -> tuple[bool, str]:
    """The record path is committed, clean, and its last commit is on origin."""
    if proc.git(ctx, "status", "--porcelain", "--", rel)[1].strip():
        return False, f"{rel} has uncommitted changes in {ctx}"
    sha = proc.git_ok(ctx, "log", "-1", "--format=%H", "--", rel)
    if not sha:
        return False, f"{rel} was never committed in {ctx}"
    if not has_remote(ctx):
        return True, "no remote (local only)"
    d = default_branch(ctx)
    proc.git(ctx, "fetch", "-q", "origin", d)
    if proc.git(ctx, "merge-base", "--is-ancestor", sha, f"refs/remotes/origin/{d}")[0] != 0:
        return False, f"{rel}'s last commit {sha[:9]} is not on origin/{d} (push it: re-run park record)"
    return True, f"on origin/{d}"


CONVENTIONS_MARKER = "<!-- managed by park"


def ensure_conventions(lot: Path, text: str) -> bool:
    """Write parking-lot/AGENTS.md when missing, or rewrite it when it still
    carries the park marker and differs; a file without the marker is Robin's
    and is left alone. True when written (the caller commits it)."""
    conv = lot / "AGENTS.md"
    if conv.exists():
        cur = conv.read_text(encoding="utf-8", errors="replace")
        if CONVENTIONS_MARKER not in cur or cur == text:
            return False
    conv.parent.mkdir(parents=True, exist_ok=True)
    conv.write_text(text, encoding="utf-8")
    return True
