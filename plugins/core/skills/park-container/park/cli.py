"""Dispatcher for the `park` command (spec 11.4)."""
from __future__ import annotations
import json
import sys

from . import profile
from .proc import ParkError

HELP = """park <verb> [args]                          park and unpark herdr containers
  where [--json]                            profile, live, scope root, context repo, parking lot, container here
  inventory [<c>] [--json]                  read-only facts: repos, files, stashes, PRs, push targets,
                                            root entries, .envrc names, live agents, canvases, deny-listed paths
  handoff-agents [<c>] [--wait 600] [--dry-run]
                                            interrupt live agents, ask each for a handoff file, close their panes
  preserve [<c>] --decisions <json|-> [--yes] [--dry-run]
                                            commit/push/copy/discard per the decisions; writes manifest.json
  record [<c>] --resume <md>                write the record's AGENTS.md + stream.md, capture referenced
                                            local-only docs from outside the container (external/), scan,
                                            commit, push
  attach <c> <path>... [--depth 1]          capture more outside docs into an existing record (parked,
                                            archived or after close): copy if local-only, else a permalink
  close [<c>] [--dry-run]                   closeout in park mode (dry run first; exit 6 if anything is kept)
  list [--all] [--json]                     parked records, oldest first (describe-parked)
  archive [--days 28] [--dry-run]           move records parked more than N days ago to archive/
  unpark <c> [--dry-run]                    re-create the container from its record
  install [--apply] [--bin DIR]             link ~/.local/bin/park
  version
<c> defaults to the container the current directory is in.
Exit codes: 0 ok, 1 error, 2 needs confirmation, 3 agents not handed off,
4 secret-scan or deny-list hit, 5 record too long, 6 closeout would keep something.
"""


def _opts(argv: list[str], flags: dict[str, bool]) -> tuple[list[str], dict]:
    """flags: name -> takes_value. -> (positionals, options)."""
    pos, opts, it = [], {}, iter(argv)
    for a in it:
        if a in flags:
            if flags[a]:
                v = next(it, None)
                if v is None:
                    raise ParkError(f"{a} needs a value")
                opts[a] = v
            else:
                opts[a] = True
        elif a.startswith("--"):
            raise ParkError(f"unknown option {a} (try: park help)")
        else:
            pos.append(a)
    return pos, opts


def where(argv: list[str]) -> int:
    _, o = _opts(argv, {"--json": False})
    p = profile.load()
    c = profile.current_container(p) if p.supported else None
    info = {"profile": p.name, "raw": p.raw, "supported": p.supported, "live": p.live,
            "scope_root": str(p.scope_root) if p.scope_root else None,
            "context_repo": str(p.context_repo) if p.context_repo else None,
            "context_repo_present": bool(p.context_repo and (p.context_repo / ".git").exists()),
            "remote": p.remote, "parking_lot": str(p.parking_lot) if p.parking_lot else None,
            "container": c, "container_dir": str(p.container_dir(c)) if c else None,
            "protected": list(p.protected)}
    if o.get("--json"):
        print(json.dumps(info, indent=2))
        return 0
    if not p.supported:
        print(f"profile: {p.name}{' (' + p.raw + ')' if p.raw and p.raw != p.name else ''}: not supported by park")
        return 0
    print(f"profile: {p.name} ({'live' if p.live else 'inert until its context repo exists'})")
    print(f"scope root: {p.scope_root}")
    print(f"context repo: {p.context_repo} ({'present' if info['context_repo_present'] else 'missing'}; "
          f"remote {p.remote or 'none yet'})")
    print(f"parking lot: {p.parking_lot}")
    print(f"container: {c + ' (' + info['container_dir'] + ')' if c else 'none (not inside a container)'}")
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    cmd = argv.pop(0) if argv else "help"
    try:
        if cmd in ("help", "-h", "--help"):
            print(HELP, end=""); return 0
        if cmd == "version":
            from . import __version__
            print(__version__); return 0
        if cmd == "where":
            return where(argv)
        if cmd == "install":
            from . import install
            return install.main(argv)
        p = profile.load()
        if cmd == "inventory":
            from . import inventory
            pos, o = _opts(argv, {"--json": False, "--no-prs": False})
            c, cdir = profile.resolve_container(p, pos[0] if pos else None)
            inv = inventory.inventory(p, c, cdir, with_prs=not o.get("--no-prs"))
            print(json.dumps(inv, indent=2) if o.get("--json") else inventory.render_text(inv))
            return 0
        if cmd == "handoff-agents":
            from . import agents
            pos, o = _opts(argv, {"--wait": True, "--dry-run": False})
            c, cdir = profile.resolve_container(p, pos[0] if pos else None)
            return agents.handoff(cdir, float(o.get("--wait", 600)), bool(o.get("--dry-run")))
        if cmd == "preserve":
            from . import preserve
            pos, o = _opts(argv, {"--decisions": True, "--yes": False, "--dry-run": False})
            c, cdir = profile.resolve_container(p, pos[0] if pos else None)
            return preserve.run(p, c, cdir, o.get("--decisions"), bool(o.get("--yes")), bool(o.get("--dry-run")))
        if cmd == "record":
            from . import record
            pos, o = _opts(argv, {"--resume": True})
            if "--resume" not in o:
                raise ParkError("record needs --resume <md>")
            c, _ = profile.resolve_container(p, pos[0] if pos else None)
            return record.run(p, c, o["--resume"])
        if cmd == "attach":
            from . import external
            pos, o = _opts(argv, {"--depth": True})
            if len(pos) < 2:
                raise ParkError("attach needs a container name and at least one path")
            c, _ = profile.resolve_container(p, pos[0])
            try:
                depth = int(o.get("--depth", 1))
            except ValueError:
                raise ParkError("--depth needs a whole number")
            return external.attach(p, c, pos[1:], depth)
        if cmd == "close":
            from . import close
            pos, o = _opts(argv, {"--dry-run": False})
            c, cdir = profile.resolve_container(p, pos[0] if pos else None)
            return close.run(p, c, cdir, bool(o.get("--dry-run")))
        if cmd == "list":
            from . import lot
            _, o = _opts(argv, {"--all": False, "--json": False})
            return lot.list_cmd(p, bool(o.get("--all")), bool(o.get("--json")))
        if cmd == "archive":
            from . import lot
            _, o = _opts(argv, {"--days": True, "--dry-run": False})
            return lot.archive_cmd(p, int(o.get("--days", 28)), bool(o.get("--dry-run")))
        if cmd == "unpark":
            from . import unpark
            pos, o = _opts(argv, {"--dry-run": False})
            if not pos:
                raise ParkError("unpark needs a container name")
            profile.require_supported(p)
            return unpark.run(p, pos[0], bool(o.get("--dry-run")))
        print(f"park: unknown verb '{cmd}' (try: park help)", file=sys.stderr)
        return 1
    except ParkError as e:
        print(f"park: {e}", file=sys.stderr)
        return e.code
