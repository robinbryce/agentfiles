"""Secret scanning (D-9, A-17): gitleaks on staged changes and on record
directories, plus the filename deny-list. Fails closed when gitleaks is missing."""
from __future__ import annotations
import re
from pathlib import Path

from . import proc
from .proc import ParkError, SECRET_HIT
from .util import is_denied

INSTALL_HINT = "install gitleaks: brew install gitleaks"


def version() -> tuple[int, int, int] | None:
    """gitleaks version, (99, 0, 0) when present but unparsable, None when missing."""
    if not proc.which("gitleaks"):
        return None
    rc, out, err = proc.run(["gitleaks", "version"], timeout=30)
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", out + err)
    return tuple(int(x) for x in m.groups()) if m else (99, 0, 0)


def require() -> tuple[int, int, int]:
    v = version()
    if v is None:
        raise ParkError(f"gitleaks is not on PATH; park never commits unscanned ({INSTALL_HINT})", SECRET_HIT)
    return v


def _new_cli(v) -> bool:
    return v >= (8, 19, 0)


COMMON = ["--no-banner", "--redact", "--exit-code", "1", "-v"]


def _result(rc: int, out: str, err: str, what: str) -> None:
    if rc == 0:
        return
    text = (out + err).strip()
    tail = "\n".join(text.splitlines()[-40:])
    if rc == 1:
        raise ParkError(f"gitleaks found a possible secret in {what}; nothing was committed or pushed\n{tail}", SECRET_HIT)
    raise ParkError(f"gitleaks failed on {what} (rc {rc}); refusing to commit unscanned\n{tail}", SECRET_HIT)


def staged(repo: Path) -> None:
    """Scan the staged diff of a work repo. Raises ParkError(exit 4) on a hit."""
    v = require()
    if _new_cli(v):
        args = ["gitleaks", "git", "--staged", *COMMON, "."]
    else:
        args = ["gitleaks", "protect", "--staged", *COMMON, "--source", "."]
    rc, out, err = proc.run(args, cwd=repo, timeout=600)
    _result(rc, out, err, f"staged changes of {repo}")


def directory(path: Path) -> None:
    """Scan a directory's files (no git). Raises ParkError(exit 4) on a hit."""
    v = require()
    if _new_cli(v):
        args = ["gitleaks", "dir", *COMMON, str(path)]
    else:
        args = ["gitleaks", "detect", "--no-git", *COMMON, "--source", str(path)]
    rc, out, err = proc.run(args, timeout=600)
    _result(rc, out, err, str(path))


def denied_staged(repo: Path) -> list[str]:
    """Deny-listed paths in the staged diff (added, modified or renamed to)."""
    out = proc.git_raw(repo, "diff", "--cached", "--name-only", "--diff-filter=ACMRT", "-z")
    return [p for p in out.split("\0") if p and is_denied(p)]


def denied_under(base: Path) -> list[str]:
    out = []
    for p in sorted(base.rglob("*")):
        rel = p.relative_to(base).as_posix()
        if p.is_file() and is_denied(rel):
            out.append(rel)
    return out
