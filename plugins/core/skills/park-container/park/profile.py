"""Profile resolution and per-profile defaults (spec 11.4, D-10).

The profile is `basename $CLAUDE_CONFIG_DIR` (~/.claude-<profile>), else the
wif account, the same rule as decision-map's detect_profile(). Defaults live in
code; PARK_SCOPE_ROOT and PARK_CONTEXT_REPO override the two paths."""
from __future__ import annotations
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from . import proc
from .proc import ParkError
from .util import under

HERDR_DIR = ".worktrees-herdr"
GENERIC_ISSUE = r"^([a-z]{2,6})-(\d+)(?=-|$)"     # leading <key>-<n> of a container name

# live: v1 works end to end. inert: refuses until the context repo clone exists.
PROFILES: dict[str, dict] = {
    "justgames": {"live": True, "scope_root": "Dev/justgames/code",
                  "context_repo": "Dev/justgames/code/just-robin",
                  "remote": "git@github.com:SentientDogs/just-robin.git",
                  "issue_re": r"\b(eng)-(\d+)\b", "protected": ("flip-contracts",)},
    "forestrie": {"live": False, "scope_root": "Dev/personal/forestrie",
                  "context_repo": "Dev/personal/forestrie/forestrie-agent-context",
                  "remote": None, "issue_re": GENERIC_ISSUE, "protected": ()},
    "personal": {"live": False, "scope_root": "Dev/personal",
                 "context_repo": "Dev/personal/personal-agent-context",
                 "remote": None, "issue_re": GENERIC_ISSUE, "protected": ()},
}
UNSUPPORTED = ("home", "default")


def home() -> Path:
    return Path(os.environ.get("HOME") or os.path.expanduser("~"))


def detect() -> tuple[str, str]:
    """-> (profile, raw). Unknown or missing profiles come back as 'default'."""
    base = os.path.basename(os.environ.get("CLAUDE_CONFIG_DIR", "").rstrip("/"))
    raw = base[len(".claude-"):] if base.startswith(".claude-") else ""
    if not raw:
        rc, out, _ = proc.run(["wif", "where", "--json"], timeout=10)
        try:
            raw = (json.loads(out or "{}").get("account") or "").strip() if rc == 0 else ""
        except ValueError:
            raw = ""
    known = set(PROFILES) | set(UNSUPPORTED)
    return (raw if raw in known else "default"), raw


@dataclass
class Profile:
    name: str
    raw: str = ""
    supported: bool = False
    live: bool = False
    scope_root: Path | None = None
    context_repo: Path | None = None
    remote: str | None = None
    issue_re: str = GENERIC_ISSUE
    protected: tuple[str, ...] = field(default_factory=tuple)

    @property
    def parking_lot(self) -> Path | None:
        return self.context_repo / "parking-lot" if self.context_repo else None

    def container_dir(self, c: str) -> Path:
        return self.scope_root / HERDR_DIR / c

    def record_dir(self, c: str) -> Path:
        return self.parking_lot / c

    def archived_dir(self, c: str) -> Path:
        return self.parking_lot / "archive" / c

    def issue_from(self, *texts: str | None) -> str | None:
        """First issue id in texts, rendered `<KEY>-<n>` (ENG-123)."""
        for t in texts:
            if not t:
                continue
            m = re.search(self.issue_re, t, re.IGNORECASE)
            if m:
                return f"{m.group(1).upper()}-{int(m.group(2))}"
        return None


def load() -> Profile:
    name, raw = detect()
    if name not in PROFILES:
        return Profile(name=name, raw=raw)
    d = PROFILES[name]
    h = home()
    sr = Path(os.environ.get("PARK_SCOPE_ROOT") or (h / d["scope_root"]))
    cr = Path(os.environ.get("PARK_CONTEXT_REPO") or (h / d["context_repo"]))
    return Profile(name=name, raw=raw, supported=True, live=d["live"], scope_root=sr.expanduser(),
                   context_repo=cr.expanduser(), remote=d["remote"], issue_re=d["issue_re"],
                   protected=tuple(d["protected"]))


def require_supported(p: Profile) -> None:
    if not p.supported:
        extra = f" (unrecognised: {p.raw})" if p.raw and p.name == "default" else ""
        raise ParkError(f"profile '{p.name}'{extra} is not supported by park "
                        f"(supported: {', '.join(PROFILES)}); set CLAUDE_CONFIG_DIR to a ~/.claude-<profile>")


def ensure_context_repo(p: Profile) -> Path:
    """The context repo clone, cloning it on first use when a remote is known.
    Inert profiles (no remote) refuse until Robin has created the clone."""
    require_supported(p)
    cr = p.context_repo
    if (cr / ".git").exists():
        return cr
    if cr.exists() and any(cr.iterdir()):
        raise ParkError(f"context repo path {cr} exists but is not a git clone")
    if not p.remote:
        raise ParkError(f"profile '{p.name}' is inert: its context repo {cr} does not exist and has no "
                        f"remote yet. Create the repo, clone it to {cr} (or set PARK_CONTEXT_REPO), then re-run.")
    cr.parent.mkdir(parents=True, exist_ok=True)
    rc, out, err = proc.run(["git", "clone", p.remote, str(cr)], timeout=600)
    if rc != 0:
        raise ParkError(f"could not clone context repo {p.remote} to {cr}: {(err or out).strip()}")
    print(f"park: cloned context repo {p.remote} -> {cr}")
    return cr


def current_container(p: Profile, cwd: Path | None = None) -> str | None:
    """The container a directory sits in: <scope root>/.worktrees-herdr/<c>/..."""
    if not p.scope_root:
        return None
    cwd = Path(cwd or os.getcwd())
    base = p.scope_root / HERDR_DIR
    for b in {base, base.resolve() if base.exists() else base}:
        for c in {cwd, cwd.resolve()}:
            if under(c, b) and c != b:
                return c.relative_to(b).parts[0]
    return None


def resolve_container(p: Profile, c: str | None) -> tuple[str, Path]:
    """Argument, else the cwd's container. -> (name, dir)."""
    require_supported(p)
    name = c or current_container(p)
    if not name:
        raise ParkError(f"not inside a container under {p.scope_root / HERDR_DIR}; name one")
    if "/" in name or name in (".", ".."):
        raise ParkError(f"bad container name: {name}")
    return name, p.container_dir(name)
