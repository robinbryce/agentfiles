"""`park install [--apply] [--bin DIR]`: link the CLI into ~/.local/bin (D-11)."""
from __future__ import annotations
import os
import sys
from pathlib import Path


def entry_point() -> Path:
    return Path(__file__).resolve().parent.parent / "scripts" / "park"


def main(args: list[str], out=None, err=None) -> int:
    out = out or sys.stdout
    err = err or sys.stderr
    apply = False
    bin_dir = Path(os.environ.get("HOME", "~")).expanduser() / ".local" / "bin"
    it = iter(args)
    for a in it:
        if a == "--apply":
            apply = True
        elif a == "--bin":
            bin_dir = Path(next(it, ""))
        else:
            print(f"park: unknown arg {a}", file=err)
            return 1
    ep = entry_point()
    if "/plugins/cache/" in str(ep):
        print(f"park: warning: {ep} is in the plugin cache, which moves on every plugin update; "
              "run install from the agentfiles checkout", file=err)
    link = bin_dir / "park"
    print(f"== {link} -> {ep}", file=out)
    if not apply:
        print("   (would link)\ndry run — re-run with --apply to write", file=out)
        return 0
    bin_dir.mkdir(parents=True, exist_ok=True)
    if link.exists() and not link.is_symlink():
        print(f"   refusing to replace a regular file at {link}", file=err)
        return 1
    if link.is_symlink():
        link.unlink()
    link.symlink_to(ep)
    print("   linked", file=out)
    return 0
