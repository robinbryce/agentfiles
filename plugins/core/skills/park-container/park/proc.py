"""The one seam to the outside world: every subprocess goes through here.

Tests put fake `gh`, `herdr`, `herdr-task`, `herdr-task-done`, `wif` and
`gitleaks` first on PATH, so nothing here is patched; it simply runs them."""
from __future__ import annotations
import os
import shutil
import subprocess

# Exit codes (spec 11.4).
OK, ERROR, NEEDS_CONFIRM, AGENTS_PENDING, SECRET_HIT, TOO_LONG, WOULD_KEEP = 0, 1, 2, 3, 4, 5, 6


class ParkError(Exception):
    """A refusal or failure with the exit code the CLI returns for it."""

    def __init__(self, msg: str, code: int = ERROR):
        super().__init__(msg)
        self.code = code


def run(args: list[str], cwd: str | os.PathLike | None = None, timeout: float = 300,
        input: str | None = None) -> tuple[int, str, str]:
    """Return (rc, stdout, stderr). Never raises: a missing binary is rc 127."""
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    try:
        r = subprocess.run([str(a) for a in args], cwd=cwd, capture_output=True, text=True,
                           timeout=timeout, input=input, env=env)
        return r.returncode, r.stdout, r.stderr
    except FileNotFoundError:
        return 127, "", f"{args[0]}: not found"
    except subprocess.TimeoutExpired:
        return 124, "", f"{args[0]}: timed out after {timeout:.0f}s"


def git(repo, *args: str, timeout: float = 300) -> tuple[int, str, str]:
    return run(["git", "-C", str(repo), *args], timeout=timeout)


def git_out(repo, *args: str, timeout: float = 300) -> str:
    """stdout (stripped) of a git command that must succeed."""
    rc, out, err = git(repo, *args, timeout=timeout)
    if rc != 0:
        raise ParkError(f"git -C {repo} {' '.join(args)} failed: {(err or out).strip()}")
    return out.strip()


def git_raw(repo, *args: str, timeout: float = 300) -> str:
    """Unstripped stdout of a git command that must succeed (for -z and porcelain output)."""
    rc, out, err = git(repo, *args, timeout=timeout)
    if rc != 0:
        raise ParkError(f"git -C {repo} {' '.join(args)} failed: {(err or out).strip()}")
    return out


def git_ok(repo, *args: str) -> str | None:
    """stdout (stripped) or None on failure; for probes."""
    rc, out, _ = git(repo, *args)
    return out.strip() if rc == 0 else None


def which(name: str) -> str | None:
    return shutil.which(name)
