"""Shared fixture: an isolated HOME + CLAUDE_CONFIG_DIR (.claude-justgames), a
scope root and context repo in a TemporaryDirectory (PARK_SCOPE_ROOT,
PARK_CONTEXT_REPO), real git repos with local bare origins, and fake gh,
herdr, herdr-task, herdr-task-done, wif and gitleaks first on PATH. Nothing
here touches the real ~/.claude*, ~/Dev or any herdr session."""
from __future__ import annotations
import contextlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from park import cli
from . import fakes

HERDR = ".worktrees-herdr"


class ParkCase(unittest.TestCase):
    skip_fakes: tuple[str, ...] = ()

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="park-test-")
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name).resolve()
        self.home = self.base / "home"
        self.cfg = self.home / ".claude-justgames"
        self.scope = self.base / "scope"
        self.ctx = self.scope / "just-robin"
        self.bin = self.base / "bin"
        self.tools = self.base / "tools"
        for d in (self.home, self.cfg, self.scope / HERDR, self.tools):
            d.mkdir(parents=True, exist_ok=True)
        fakes.install(self.bin, self.skip_fakes)
        (self.tools / "git").symlink_to(shutil.which("git"))
        self.log = self.base / "fake.log"
        self.gh_state = self.base / "gh.json"
        self.herdr_state = self.base / "herdr.json"
        self.gh_state.write_text(json.dumps({"prs": []}))
        env = {"HOME": str(self.home), "CLAUDE_CONFIG_DIR": str(self.cfg),
               "PATH": f"{self.bin}:{self.tools}:/usr/bin:/bin",
               "PARK_SCOPE_ROOT": str(self.scope), "PARK_CONTEXT_REPO": str(self.ctx),
               "FAKE_LOG": str(self.log), "FAKE_GH_STATE": str(self.gh_state),
               "FAKE_HERDR_STATE": str(self.herdr_state), "PARK_HOSTNAME": "testhost",
               "PARK_POLL": "0", "PARK_PROMPT_STEP": "0", "PARK_ESC_SETTLE": "0", "PARK_PROMPT_POLLS": "2",
               "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
               "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
               "GIT_COMMITTER_EMAIL": "t@t", "LANG": "en_US.UTF-8", "LC_ALL": "en_US.UTF-8",
               "GIT_CEILING_DIRECTORIES": str(self.base.parent)}
        self.enterContext(mock.patch.dict(os.environ, env, clear=True))
        self.ctx_origin = self.bare("just-robin")
        self.git_init(self.ctx)
        (self.ctx / "notes.md").write_text("notes\n")
        self.git(self.ctx, "add", "."); self.git(self.ctx, "commit", "-qm", "init")
        self.git(self.ctx, "remote", "add", "origin", str(self.ctx_origin))
        self.git(self.ctx, "push", "-q", "-u", "origin", "main")
        self.git(self.ctx, "remote", "set-head", "origin", "main")

    # ---- git helpers
    def git(self, repo, *args: str) -> str:
        r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
        if r.returncode != 0:
            raise AssertionError(f"git {' '.join(args)} in {repo} failed: {r.stderr}")
        return r.stdout.strip()

    def git_init(self, path: Path) -> None:
        path.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "init", "-q", "-b", "main", str(path)], check=True, capture_output=True)

    def bare(self, name: str) -> Path:
        b = self.base / "remotes" / "org" / f"{name}.git"
        b.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(b)], check=True, capture_output=True)
        return b

    def main_repo(self, name: str, files: dict | None = None) -> Path:
        """<scope>/<name> on main, pushed to its bare origin, origin/HEAD set."""
        repo = self.scope / name
        self.git_init(repo)
        for rel, text in (files or {"README.md": "readme\n", ".gitignore": "node_modules/\n*.log\nnotes/\n"}).items():
            (repo / rel).parent.mkdir(parents=True, exist_ok=True)
            (repo / rel).write_text(text)
        self.git(repo, "add", "-A"); self.git(repo, "commit", "-qm", "init")
        self.git(repo, "remote", "add", "origin", str(self.bare(name)))
        self.git(repo, "push", "-q", "-u", "origin", "main")
        self.git(repo, "remote", "set-head", "origin", "main")
        return repo

    def worktree(self, c: str, repo: str, branch: str | None = None, push: bool = True, commit: bool = True,
                 dir_name: str | None = None) -> Path:
        """<scope>/.worktrees-herdr/<c>/<dir> on a new branch from origin/main."""
        main = self.scope / repo
        if not main.exists():
            self.main_repo(repo)
        branch = branch or c
        wt = self.cdir(c) / (dir_name or repo)
        wt.parent.mkdir(parents=True, exist_ok=True)
        self.git(main, "worktree", "add", "-q", "--no-track", "-b", branch, str(wt), "origin/main")
        if commit:
            (wt / "work.txt").write_text(f"work on {branch}\n")
            self.git(wt, "add", "work.txt"); self.git(wt, "commit", "-qm", f"work on {branch}")
        if push:
            self.git(wt, "push", "-q", "-u", "origin", branch)
        return wt

    def cdir(self, c: str) -> Path:
        return self.scope / HERDR / c

    def record(self, c: str) -> Path:
        return self.ctx / "parking-lot" / c

    def remote_sha(self, repo: str, branch: str) -> str | None:
        out = self.git(self.base / "remotes" / "org" / f"{repo}.git", "for-each-ref", "--format=%(objectname)",
                       f"refs/heads/{branch}")
        return out or None

    def set_prs(self, prs: list[dict]) -> None:
        for p in prs:
            p.setdefault("state", "OPEN"); p.setdefault("reviewDecision", "")
            p.setdefault("url", f"https://github.com/{p['repo']}/pull/{p['number']}")
        self.gh_state.write_text(json.dumps({"prs": prs}))

    def set_agents(self, agents: list[dict], **extra) -> None:
        self.herdr_state.write_text(json.dumps(dict({"agents": agents}, **extra)))

    def herdr_st(self) -> dict:
        return json.loads(self.herdr_state.read_text())

    def calls(self, bin_name: str) -> list[list[str]]:
        if not self.log.exists():
            return []
        return [e["args"] for e in map(json.loads, self.log.read_text().splitlines()) if e["bin"] == bin_name]

    def decisions(self, obj: dict) -> str:
        p = self.base / f"decisions-{len(list(self.base.glob('decisions-*')))}.json"
        p.write_text(json.dumps(obj))
        return str(p)

    def resume(self, prompt_lines: int = 3, extra_lines: int = 0, **fm) -> str:
        fm = dict({"next": "finish the thing", "remaining": "S: one slice left"}, **fm)
        head = "---\n" + "".join(f'{k}: "{v}"\n' for k, v in fm.items()) + "---\n"
        body = ("## Resume prompt\n" + "".join(f"line {i}\n" for i in range(prompt_lines))
                + "## Locked decisions\n- D1 keep it simple\n## Remaining work\n- slice 3\n"
                + "".join(f"- more {i}\n" for i in range(extra_lines))
                + "## Dead ends\n- tried X\n## Docs\n- docs/plans/x.md\n")
        p = self.base / f"resume-{len(list(self.base.glob('resume-*')))}.md"
        p.write_text(head + body)
        return str(p)

    def stream(self, c: str, issue: str = "", body: str = "") -> Path:
        p = self.cfg / "wif" / "justgames" / "streams" / f"{c}.md"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f'---\nid: "{c}"\nscope: "justgames"\nstatus: "active"\nissue: "{issue}"\n---\n'
                     f"## Now\ngoal: g\n## Handoff\nkick\n{body}")
        return p

    # ---- running park in-process
    def park(self, *args: str, cwd: Path | None = None) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.ExitStack() as st:
            if cwd:
                st.enter_context(contextlib.chdir(cwd))
            st.enter_context(contextlib.redirect_stdout(out))
            st.enter_context(contextlib.redirect_stderr(err))
            rc = cli.main(list(args))
        return rc, out.getvalue(), err.getvalue()

    def manifest(self, c: str) -> dict:
        return json.loads((self.record(c) / "manifest.json").read_text())
