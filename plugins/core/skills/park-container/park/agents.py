"""Live herdr agents in a container, and asking them to hand off (D-14, D-17,
D-18, A-18, A-19). Prompt delivery copies herdr-dispatch's guard: a prompt
counts as delivered only when the agent's state_change_seq moves."""
from __future__ import annotations
import json
import os
import time
from pathlib import Path

from . import proc
from .proc import ParkError, AGENTS_PENDING
from .util import safe_name


def _f(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


def _herdr(sess: list[str], *args: str, timeout: float = 30) -> tuple[int, str, str]:
    return proc.run(["herdr", *sess, *args], timeout=timeout)


def session_args() -> list[str] | None:
    """[] or ['--session', s] for the herdr session to talk to; None when no
    herdr session can exist (herdr missing, none running). Raises when agents
    may exist but whose list to read cannot be told (several sessions)."""
    if not proc.which("herdr"):
        return None
    if os.environ.get("HERDR_SESSION"):
        return []
    rc, out, _ = proc.run(["herdr", "session", "list"], timeout=15)
    if rc != 0:
        raise ParkError("cannot read the herdr session list; live agents cannot be ruled out", AGENTS_PENDING)
    running = [ln.split()[0] for ln in out.splitlines()[1:] if len(ln.split()) > 1 and ln.split()[1] == "running"]
    if not running:
        return None
    if len(running) > 1:
        raise ParkError(f"several herdr sessions running ({', '.join(running)}); set HERDR_SESSION", AGENTS_PENDING)
    return ["--session", running[0]]


def own_pane(sess: list[str]) -> str | None:
    """This session's pane: $HERDR_PANE_ID (herdr sets it in its panes), else
    `herdr pane current`."""
    if os.environ.get("HERDR_PANE_ID"):
        return os.environ["HERDR_PANE_ID"]
    if not os.environ.get("HERDR_SESSION"):
        return None                                   # not inside a herdr pane
    rc, out, _ = _herdr(sess, "pane", "current")
    try:
        r = json.loads(out).get("result", {}) if rc == 0 else {}
        return (r.get("pane") or {}).get("pane_id") or r.get("pane_id")
    except ValueError:
        return None


def agent_id(a: dict) -> str:
    """Target for herdr agent commands: its name when it has one, else its pane."""
    return a.get("name") or a.get("pane_id") or "?"


def live_agents(cdir: Path, include_own: bool = False) -> list[dict] | None:
    """Agents whose cwd is the container or under it, own pane excluded.
    None when no herdr session can exist. Raises when the list is unreadable."""
    sess = session_args()
    if sess is None:
        return None
    rc, out, _ = _herdr(sess, "agent", "list")
    try:
        agents = json.loads(out)["result"]["agents"] if rc == 0 else None
    except (ValueError, KeyError, TypeError):
        agents = None
    if agents is None:
        raise ParkError("cannot read the herdr agent list; a live agent cannot be ruled out", AGENTS_PENDING)
    d = str(cdir)
    dr = str(cdir.resolve()) if cdir.exists() else d
    mine = None if include_own else own_pane(sess)
    found = []
    for a in agents:
        cwd = a.get("cwd") or ""
        if not any(cwd == x or cwd.startswith(x + "/") for x in {d, dr}):
            continue
        if mine and a.get("pane_id") == mine:
            continue
        found.append({"pane_id": a.get("pane_id"), "name": a.get("name") or a.get("agent_name") or "",
                      "status": a.get("agent_status") or "unknown", "cwd": cwd,
                      "title": (a.get("terminal_title_stripped") or "")[:60]})
    return found


def handoff_path(cdir: Path, a: dict) -> Path:
    return cdir / ".park" / f"handoff-{safe_name(a.get('name') or 'pane-' + str(a.get('pane_id')))}.md"


def prompt_text(path: Path) -> str:
    return (
        "park-container is parking this container, so this session must end. You were just interrupted (Esc) "
        "so nothing is mid-task. Do exactly this, then stop:\n"
        f"1. Write a handoff file to {path} with these sections: "
        "'## Now' (goal / approach / done / failing, one line each); "
        "'## In progress' (what you were doing when interrupted, including any half-applied edits: which files, "
        "and what is incomplete in each); "
        "'## Next steps' (numbered, concrete). Keep it under 40 lines.\n"
        "2. Leave your edits in the working tree as they are: do not commit, push, stash or revert anything; "
        "park preserves them. Do not edit the wif stream or run wif commands.\n"
        "3. Then exit this session (/exit)."
    )


def _seq(sess, target) -> str | None:
    rc, out, _ = _herdr(sess, "agent", "get", target)
    try:
        return str(json.loads(out)["result"]["agent"].get("state_change_seq")) if rc == 0 else None
    except (ValueError, KeyError, TypeError):
        return None


def _status(sess, target) -> str | None:
    rc, out, _ = _herdr(sess, "agent", "get", target)
    try:
        return json.loads(out)["result"]["agent"].get("agent_status") if rc == 0 else None
    except (ValueError, KeyError, TypeError):
        return None


def submit(sess, target: str, text: str) -> bool:
    """herdr-dispatch's submit(): retry until state_change_seq advances."""
    tries = int(_f("PARK_PROMPT_TRIES", 3))
    polls = int(_f("PARK_PROMPT_POLLS", 15))
    step = _f("PARK_PROMPT_STEP", 1)
    for _ in range(max(1, tries)):
        before = _seq(sess, target)
        _herdr(sess, "agent", "prompt", target, text)
        for _ in range(max(1, polls)):
            time.sleep(step)
            after = _seq(sess, target)
            if after is not None and before is not None and after != before:
                return True
        time.sleep(step * 4)
    return False


def handoff(cdir: Path, wait: float, dry_run: bool, out=print) -> int:
    """Interrupt, prompt, wait for handoff files, close panes. Exit 3 names any
    agent that is blocked or did not hand off; a blocked agent stops everything
    before any agent is touched."""
    try:
        agents = live_agents(cdir)
    except ParkError as e:
        out(f"park: {e}")
        return e.code
    if not agents:
        out("park: no live agents in the container (besides this session)")
        return 0
    sess = session_args() or []
    for a in agents:
        a["file"] = str(handoff_path(cdir, a))
    pending = [a for a in agents if not Path(a["file"]).is_file()]
    done = [a for a in agents if Path(a["file"]).is_file()]
    blocked = [a for a in pending if a["status"] == "blocked"]
    for a in agents:
        state = "handoff present" if a in done else ("BLOCKED at a prompt" if a in blocked else a["status"])
        out(f"  agent {agent_id(a)} (pane {a['pane_id']}, {state}) cwd {a['cwd']}")
    if blocked:
        out("park: agent(s) blocked at a permission prompt; answer or close them, then re-run: "
            + ", ".join(agent_id(a) for a in blocked))
        return AGENTS_PENDING
    if dry_run:
        for a in pending:
            out(f"would send Esc, then prompt {agent_id(a)} to write {a['file']} and exit")
        for a in done:
            out(f"would close pane {a['pane_id']} ({agent_id(a)}: handoff present)")
        return 0
    (cdir / ".park").mkdir(exist_ok=True)
    dropped = []
    for a in pending:
        _herdr(sess, "agent", "send-keys", agent_id(a), "esc")
    if pending:
        time.sleep(_f("PARK_ESC_SETTLE", 2))
    for a in pending:
        if submit(sess, agent_id(a), prompt_text(Path(a["file"]))):
            out(f"park: prompted {agent_id(a)} -> {a['file']}")
        else:
            out(f"park: prompt to {agent_id(a)} was DROPPED (state never changed)")
            dropped.append(a)
    deadline = time.monotonic() + wait
    waiting = [a for a in pending if a not in dropped]
    stuck = []
    while waiting:
        for a in list(waiting):
            if Path(a["file"]).is_file() and Path(a["file"]).stat().st_size > 0:
                waiting.remove(a); done.append(a)
            elif _status(sess, agent_id(a)) == "blocked":
                waiting.remove(a); stuck.append(a)
        if not waiting or time.monotonic() >= deadline:
            break
        time.sleep(_f("PARK_POLL", 5))
    for a in done:
        _herdr(sess, "pane", "close", str(a["pane_id"]))
        out(f"park: handoff from {agent_id(a)} at {a['file']}; closed pane {a['pane_id']}")
    failed = dropped + stuck + waiting
    if failed:
        for a in stuck:
            out(f"park: {agent_id(a)} is blocked at a permission prompt")
        for a in waiting:
            out(f"park: {agent_id(a)} wrote no handoff within {wait:.0f}s")
        out("park: not handed off: " + ", ".join(agent_id(a) for a in failed) + "; nothing else was changed")
        return AGENTS_PENDING
    return 0
