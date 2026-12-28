"""Small pure helpers: frontmatter, file classes (deny-list, rebuildable), time."""
from __future__ import annotations
import contextlib
import datetime as dt
import os
import re
import socket
import tempfile
from pathlib import Path, PurePosixPath

MAX_COPY_BYTES = 1024 * 1024          # A-26: in-doubt files over 1 MB are not copied
MAX_COPY_DIR_FILES = 200              # an in-doubt directory with more files is not copied

# D-9 deny-list: never committed or copied, anywhere. The spec's list
# (.env*, .envrc, *.pem, *.key, creds/, break-glass*) plus other names that
# hold credentials by convention (wrangler .dev.vars, PKCS#12, ssh keys, .netrc).
EXTRA_DENY_PREFIXES = (".dev.vars", "id_rsa", "id_ecdsa", "id_ed25519")
EXTRA_DENY_SUFFIXES = (".p12", ".pfx")
# Credential stores, denied at any depth (D-19: a referenced file there is never copied).
DENY_DIRS = frozenset({".ssh", ".aws", ".gnupg", ".docker", ".kube", ".password-store"})
DENY_NAMES = frozenset({".netrc", ".mcp.json"})


def is_denied(rel: str) -> bool:
    parts = [p for p in PurePosixPath(rel.rstrip("/")).parts if p not in ("", ".")]
    if not parts:
        return False
    base = parts[-1]
    if base.startswith(".env"):                       # .env, .env.local, .envrc
        return True
    if base.endswith(".pem") or base.endswith(".key"):
        return True
    if base.startswith(EXTRA_DENY_PREFIXES) or base.endswith(EXTRA_DENY_SUFFIXES) or base in DENY_NAMES or any(p in DENY_DIRS for p in parts):
        return True
    if "creds" in parts:                              # creds/ at any depth
        return True
    return any(p.startswith("break-glass") for p in parts)


# A-20: re-creatable classes, dropped silently (not a discard for D-7).
REBUILDABLE_DIRS = frozenset({
    "node_modules", ".venv", "venv", "__pycache__", "dist", "build", "out", "target", ".next",
    ".turbo", ".cache", "coverage", ".direnv", ".pytest_cache", ".mypy_cache", ".ruff_cache",
    ".tox", ".nox", ".gradle", ".parcel-cache", ".svelte-kit", ".nuxt", ".wrangler", ".vercel",
    ".eggs", "cache", "typechain-types", ".terraform", "bower_components", ".pnpm-store",
    ".angular", "storybook-static", ".expo", ".serverless", ".nyc_output", "htmlcov",
    "generated", "__generated__",
})
# Generated single files (framework stubs) that tools rewrite on the next build.
REBUILDABLE_NAMES = frozenset({"next-env.d.ts"})
REBUILDABLE_SUFFIXES = (".pyc", ".pyo", ".tsbuildinfo")
JUNK_NAMES = frozenset({".DS_Store", "Thumbs.db"})


def is_rebuildable(rel: str) -> bool:
    parts = [p for p in PurePosixPath(rel.rstrip("/")).parts if p not in ("", ".")]
    if not parts:
        return False
    if any(p in REBUILDABLE_DIRS for p in parts):
        return True
    if parts[-1] in JUNK_NAMES or parts[-1] in REBUILDABLE_NAMES or parts[-1].endswith(".egg-info"):
        return True
    return parts[-1].endswith(REBUILDABLE_SUFFIXES)


# ---- flat frontmatter, the wif stream form: key: "value"
FM_RE = re.compile(r'^([a-z_]+):(?: (.*))?$')


def _unquote(v: str) -> str:
    v = (v or "").strip()
    if len(v) >= 2 and v[0] == '"' and v[-1] == '"':
        out, esc = [], False
        for ch in v[1:-1]:
            if esc:
                out.append(ch); esc = False
            elif ch == "\\":
                esc = True
            else:
                out.append(ch)
        return "".join(out)
    return v


def quote(v) -> str:
    s = " ".join(str("" if v is None else v).split())
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def split_frontmatter(text: str) -> tuple[dict, str]:
    """-> (frontmatter dict, body). Text without a leading --- block has {}."""
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        return {}, text
    fm = {}
    for i in range(1, len(lines)):
        ln = lines[i].rstrip("\n")
        if ln.strip() == "---":
            return fm, "".join(lines[i + 1:])
        m = FM_RE.match(ln)
        if m:
            fm[m.group(1)] = _unquote(m.group(2) or "")
    return {}, text


def render_frontmatter(fm: dict, keys: tuple[str, ...]) -> str:
    return "---\n" + "".join(f"{k}: {quote(fm.get(k, ''))}\n" for k in keys) + "---\n"


def sections(body: str) -> dict[str, str]:
    """`## Heading` -> text under it (stripped of surrounding blank lines)."""
    out: dict[str, list[str]] = {}
    cur = None
    for ln in body.splitlines():
        m = re.match(r"^##\s+(.+?)\s*$", ln)
        if m and not ln.startswith("###"):
            cur = m.group(1).strip()
            out.setdefault(cur, [])
            continue
        if cur is not None:
            out[cur].append(ln)
    return {k: "\n".join(v).strip("\n") for k, v in out.items()}


# ---- time and host
def now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0)


def iso(t: dt.datetime) -> str:
    return t.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(s: str) -> dt.datetime | None:
    try:
        return dt.datetime.strptime((s or "").strip(), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
    except ValueError:
        return None


def hostname() -> str:
    return os.environ.get("PARK_HOSTNAME") or socket.gethostname().split(".")[0]


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def safe_name(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", s).strip("-") or "agent"


def under(p: Path, base: Path) -> bool:
    try:
        Path(p).relative_to(base)
        return True
    except ValueError:
        return False


def files_under(d: Path) -> list[Path]:
    """Regular files below d (symlinks included as entries, never followed)."""
    out = []
    for root, dirs, files in os.walk(d, followlinks=False):
        dirs.sort()
        for f in sorted(files):
            out.append(Path(root) / f)
    return out


def size(p: Path) -> int:
    try:
        return p.lstat().st_size
    except OSError:
        return 0
