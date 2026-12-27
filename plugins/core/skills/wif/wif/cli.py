"""Dispatcher for the `wif` command."""
from __future__ import annotations
import sys

from . import commands, hooks, install, scan, show, statusline
from .commands import WifError

HELP = """wif <command> [args]
  show [--brief|--changes|--json|--all] [--refs md|plain] [--session ID]   dashboard for the current scope (default)
                                    (--refs md: PR numbers / team issue ids as markdown links; default plain; env WIF_REFS)
  ls [--archived] [--json]          every stream and container in scope, with paths
  where [--json] [dir]              what stream/scope/account a directory resolves to
  scan [--prs] [--fresh] [--scope S] [--quiet] [--json]   rebuild index.json from disk (read-only elsewhere)
                                    (--fresh: refetch ONLY the current container's PRs now, with review facts; other containers read their cache)
  adopt <task|.|path> [-s status] [-g goal] [-p parent] [-n next] [--issue ID] [--scope S]   create/re-open a stream
                                    (clears the [tangent as=<task>] note on the stream it came from; inherits parent/goal/issue)
  mark [-g goal] [-i intent] [-p position] [-n next] [-s status] [--issue ID] [--done text] [--session ID]
                                    [--backing herdr|repo|park:<abs path>] [--handoff-file F]
                                    [--stream ID [--scope S]]   target a stream by id from anywhere
  restore <snapshot.md> [--force]   install a parked stream file into this scope's streams/ (never over a live one;
                                    an archived one only with --force)
  canvas <kind> <url> ["title"] [--stream ID [--scope S]]   register a canvas (https URL) on a stream; same URL updates
  canvas --list [--stream ID] [--json]
  note "<text>"                     followup for this stream;  note --done "<substring>" removes one
                                    (note / tangent / remind all take --stream ID [--scope S] to address a stream from anywhere)
  tangent [--as <task>] [--issue ENG-N|url] "<text>"   candidate for a new stream (discovered-from this one); --as pins the
                                    container/task name (lowercase kebab) it becomes, else one is derived
  tangent [--as <task>] [--issue ID] --for "<substring>"   re-pin the name and/or issue of a recorded tangent
  remind <when> "<text>"            when = YYYY-MM-DD | +Nd | landed
  ctx [--session ID] [--json]       context % from the statusline dump (for rotation)
  sessions [stream] [-n N]          recent sessions and their goals/intents
  install [--apply] [--remove] [--force-statusline] [--config-dir DIR]... [--bin DIR]
  hook                              (stdin JSON) Claude Code hook entrypoint
  statusline                        (stdin JSON) Claude Code statusline entrypoint
  version
"""


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    cmd = argv.pop(0) if argv else "show"
    try:
        if cmd in ("help", "-h", "--help"):
            print(HELP, end=""); return 0
        if cmd == "version":
            from . import __version__
            print(__version__); return 0
        if cmd == "show": return show.main(argv)
        if cmd == "ls": return show.ls(argv)
        if cmd == "where": return commands.where(argv)
        if cmd == "scan": return scan.main(argv)
        if cmd == "adopt": return commands.adopt(argv)
        if cmd == "mark": return commands.mark(argv)
        if cmd == "restore": return commands.restore(argv)
        if cmd == "canvas": return commands.canvas(argv)
        if cmd == "note": return commands.note(argv, "followup")
        if cmd == "tangent": return commands.note(argv, "tangent")
        if cmd == "remind": return commands.note(argv, "reminder")
        if cmd == "ctx": return commands.ctx_cmd(argv)
        if cmd == "sessions": return commands.sessions(argv)
        if cmd == "install": return install.main(argv)
        if cmd == "hook": return hooks.main(argv)
        if cmd == "statusline": return statusline.main(argv)
        print(f"wif: unknown command '{cmd}' (try: wif help)", file=sys.stderr); return 1
    except WifError as e:
        print(f"wif: {e}", file=sys.stderr); return 1
