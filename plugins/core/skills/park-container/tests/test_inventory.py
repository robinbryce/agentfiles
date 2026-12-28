import contextlib
import io
import json
import os
from pathlib import Path
from unittest import mock

from park import install, profile
from park.canvases import infer_kind, memory_key
from park.inventory import envrc_info, new_branch_name, side_branch_name, slug
from park.util import is_denied, is_rebuildable
from .base import ParkCase

C = "eng-55-inv"


class InventoryTests(ParkCase):
    def test_inventory_json_facts(self):
        wt = self.worktree(C, "repo-a")
        self.worktree(C, "repo-a", branch="side-br", dir_name="repo-a-2", push=False)
        (wt / "README.md").write_text("dirty\n")
        (wt / "new.md").write_text("n\n")
        (wt / "node_modules").mkdir(); (wt / "node_modules" / "a.js").write_text("a")
        (wt / "notes").mkdir(); (wt / "notes" / "h.md").write_text("h")
        (wt / ".env").write_text("X=1\n")
        (self.cdir(C) / ".envrc").write_text("source_up_if_exists\nexport SECRET_A=1\n")
        (self.cdir(C) / "kickoff.md").write_text("see https://claude.ai/code/artifact/kick-1 the brief\n")
        self.set_prs([{"repo": "org/repo-a", "number": 3, "headRefName": C, "headRefOid": "abc"}])
        rc, out, err = self.park("inventory", "--json", cwd=wt)            # container from cwd
        self.assertEqual(rc, 0, err)
        inv = json.loads(out)
        self.assertEqual((inv["container"], inv["issue"], inv["profile"]), (C, "ENG-55", "justgames"))
        a, b = inv["repos"]
        self.assertEqual((a["dir"], a["repo"], a["kind"], a["branch"]), ("repo-a", "repo-a", "worktree", C))
        self.assertEqual((b["dir"], b["repo"], b["relation"], b["on_remote"]), ("repo-a-2", "repo-a", "no-remote-branch", False))
        self.assertEqual(a["dirty"], [{"path": "README.md", "status": "M", "submodule": False}])
        self.assertEqual([e["path"] for e in a["untracked"]], [".env", "new.md"])
        self.assertEqual(a["ignored"]["rebuildable"], ["node_modules/"])
        self.assertEqual([e["path"] for e in a["ignored"]["in_doubt"]], ["notes/"])
        self.assertEqual(a["pr"]["number"], 3)
        self.assertEqual(a["push_target"], {"mode": "current", "branch": C, "reason": "current branch"})
        self.assertEqual(b["push_target"]["branch"], "side-br")
        self.assertEqual(inv["envrc_vars"], ["SECRET_A"])
        self.assertIn("repo-a/.env", inv["deny_listed"])
        self.assertEqual(inv["canvases"][0]["url"], "https://claude.ai/code/artifact/kick-1")
        self.assertEqual(inv["canvases"][0]["kind"], "brief")
        rc, text, _ = self.park("inventory", C)
        self.assertIn("push target: current", text)

    def test_canvas_harvest_sources(self):
        wt = self.worktree(C, "repo-a")
        self.stream(C, body="see [Delivery tracker](https://claude.ai/artifact/del-1)\n")
        (wt / "docs" / "artifacts").mkdir(parents=True)
        (wt / "docs" / "artifacts" / "README.md").write_text("- decision map: https://claude.ai/artifact/dec-1\n")
        mem = self.cfg / "projects" / memory_key(self.scope) / "memory"
        mem.mkdir(parents=True)
        (mem / "a.md").write_text(f"{C}: horizon https://claude.ai/artifact/hor-1\n")
        (mem / "b.md").write_text("unrelated https://claude.ai/artifact/zzz\n")
        rc, out, err = self.park("inventory", C, "--json")
        self.assertEqual(rc, 0, err)
        got = {c["url"].rsplit("/", 1)[1]: (c["kind"], c["source"]) for c in json.loads(out)["canvases"]}
        self.assertEqual(got["del-1"], ("delivery", "wif stream"))
        self.assertEqual(got["dec-1"][0], "decision-map")
        self.assertEqual(got["hor-1"], ("horizon", "memory/a.md"))
        self.assertNotIn("zzz", got)

    def test_mutating_verbs_refuse_unsupported_profile(self):
        os.environ["CLAUDE_CONFIG_DIR"] = str(self.home / ".claude-home")
        self.worktree(C, "repo-a")
        rc, out, err = self.park("preserve", C)
        self.assertEqual(rc, 1)
        self.assertIn("not supported", err)
        rc, out, _ = self.park("where")
        self.assertIn("not supported", out)

    def test_inert_profile_refuses_without_clone(self):
        os.environ["CLAUDE_CONFIG_DIR"] = str(self.home / ".claude-forestrie")
        os.environ["PARK_CONTEXT_REPO"] = str(self.base / "nope")
        self.worktree(C, "repo-a")
        rc, out, err = self.park("preserve", C)
        self.assertEqual(rc, 1)
        self.assertIn("inert", err)

    def test_context_repo_cloned_on_first_use(self):
        dest = self.base / "fresh-clone"
        os.environ["PARK_CONTEXT_REPO"] = str(dest)
        with mock.patch.dict(profile.PROFILES["justgames"], remote=str(self.ctx_origin)), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            p = profile.load()
            self.assertEqual(profile.ensure_context_repo(p), dest)
        self.assertIn("cloned context repo", out.getvalue())
        self.assertTrue((dest / "notes.md").exists())

    def test_where_json(self):
        rc, out, _ = self.park("where", "--json", cwd=self.ctx)
        w = json.loads(out)
        self.assertEqual((w["profile"], w["live"], w["context_repo_present"], w["container"]), ("justgames", True, True, None))
        self.assertEqual(w["protected"], ["flip-contracts"])
        self.assertEqual(w["parking_lot"], str(self.ctx / "parking-lot"))

    def test_not_in_a_container(self):
        rc, out, err = self.park("inventory", cwd=self.base)
        self.assertEqual(rc, 1)
        self.assertIn("not inside a container", err)


class PureTests(ParkCase):
    def test_branch_names(self):
        p = profile.load()
        self.assertEqual(new_branch_name(p, "eng-2907-s05-flip-deploy", "ENG-2907", "repo", "repo"),
                         "robin/eng-2907-s05-flip-deploy")
        self.assertEqual(new_branch_name(p, "fix-thing", "ENG-12", "repo", "repo"), "robin/eng-12-fix-thing")
        self.assertEqual(new_branch_name(p, "plain", None, "repo", "repo"), "robin/plain")
        self.assertEqual(new_branch_name(p, "plain", None, "repo-2", "repo"), "robin/plain-repo-2")
        self.assertEqual(side_branch_name("c", "repo", "repo"), "robin/c-park")
        self.assertEqual(side_branch_name("c", "repo-2", "repo"), "robin/c-repo-2-park")

    def test_issue_regexes(self):
        p = profile.load()
        self.assertEqual(p.issue_from("eng-0123-x"), "ENG-123")
        self.assertIsNone(p.issue_from("slice-2-thing"))
        os.environ["CLAUDE_CONFIG_DIR"] = str(self.home / ".claude-forestrie")
        f = profile.load()
        self.assertEqual(f.issue_from("for-42-mmr"), "FOR-42")
        self.assertIsNone(f.issue_from("mmr-for-42"))

    def test_deny_list_and_rebuildable(self):
        for p in (".env", "a/.env.local", ".envrc", "k.pem", "x/server.key", "creds/a.json", "a/creds/b",
                  "break-glass.md", "ops/break-glass-notes/x", ".dev.vars", "id_rsa", "cert.p12"):
            self.assertTrue(is_denied(p), p)
        for p in ("README.md", "src/env.ts", "keys.md", "credentials.md", "docs/glass.md"):
            self.assertFalse(is_denied(p), p)
        for p in ("node_modules/", "a/__pycache__/x.pyc", "dist/", ".DS_Store", "x.egg-info/",
                  "apps/web/next-env.d.ts", "apps/web/src/flip/generated/", "src/__generated__/x.ts"):
            self.assertTrue(is_rebuildable(p), p)
        self.assertFalse(is_rebuildable("docs/plans/x/handoff.md"))

    def test_envrc_info(self):
        f = self.base / "e"
        f.write_text("source_up_if_exists\n\n# --- herdr-task managed: skills-path (regenerated by herdr-task; "
                     "do not hand-edit) ---\nexport SKILLS_PATH=\"x\"\n# --- end herdr-task managed block ---\n")
        self.assertEqual(envrc_info(f), {"generated": True, "vars": []})
        f.write_text(f.read_text() + "export TOKEN=abc\n  export B=2\n")
        self.assertEqual(envrc_info(f), {"generated": False, "vars": ["TOKEN", "B"]})

    def test_slug_and_kind(self):
        self.assertEqual(slug("git@github.com:SentientDogs/flip-oracle.git"), "SentientDogs/flip-oracle")
        self.assertEqual(slug("https://github.com/o/r"), "o/r")
        self.assertEqual(slug("/tmp/x/remotes/org/repo-a.git"), "org/repo-a")
        self.assertEqual(infer_kind("the Horizon canvas"), "horizon")
        self.assertEqual(infer_kind("nothing"), "other")

    def test_install_links_entry_point(self):
        b = self.base / "bin2"
        rc = install.main(["--bin", str(b)], out=open(os.devnull, "w"))
        self.assertEqual(rc, 0)
        self.assertFalse((b / "park").exists())
        rc = install.main(["--apply", "--bin", str(b)], out=open(os.devnull, "w"))
        self.assertEqual(rc, 0)
        self.assertEqual(Path(os.readlink(b / "park")), install.entry_point())
        self.assertTrue(install.entry_point().is_file())
