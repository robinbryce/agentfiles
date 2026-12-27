import json
import subprocess

from .base import ParkCase

C = "eng-123-thing"


class PreserveTests(ParkCase):
    def preserve(self, c=C, dec=None, *extra):
        return self.park("preserve", c, "--decisions", self.decisions(dec or {}), *extra)

    def test_dirty_tree_commits_and_pushes_to_current_branch(self):
        wt = self.worktree(C, "repo-a")
        (wt / "README.md").write_text("changed\n")
        rc, out, err = self.preserve(C, {"context": "half-way through slice 2"})
        self.assertEqual(rc, 0, out + err)
        head = self.git(wt, "rev-parse", "HEAD")
        self.assertEqual(self.remote_sha("repo-a", C), head)
        msg = self.git(wt, "log", "-1", "--format=%B")
        self.assertTrue(msg.startswith(f"park({C}): preserve local work [ENG-123]"), msg)
        self.assertIn(f"Parked-Container: {C}", msg)
        self.assertIn("half-way through slice 2", msg)
        self.assertIn("Parking record: just-robin:parking-lot/eng-123-thing/", msg)
        self.assertIn("repo-a (repo-a, eng-123-thing)", msg)
        self.assertEqual(self.git(wt, "status", "--porcelain"), "")
        r = self.manifest(C)["repos"][0]
        self.assertEqual(r["park_commit"], {"sha": head, "branch": C, "side": False})
        self.assertTrue(r["primary"])
        self.assertEqual(r["head"], head)

    def test_untracked_files_copied_to_record_and_removed(self):
        wt = self.worktree(C, "repo-a")
        (wt / "docs").mkdir()
        (wt / "docs" / "new.md").write_text("draft\n")
        rc, out, err = self.preserve()
        self.assertEqual(rc, 0, out + err)
        self.assertEqual((self.record(C) / "repos/repo-a/docs/new.md").read_text(), "draft\n")
        self.assertFalse((wt / "docs" / "new.md").exists())
        self.assertEqual(self.git(wt, "status", "--porcelain"), "")
        self.assertIn({"from": "repos/repo-a/docs/new.md", "to": "repo-a/docs/new.md"},
                      self.manifest(C)["restore_files"])
        self.assertIsNone(self.manifest(C)["repos"][0]["park_commit"])     # nothing committed

    def test_ignored_in_doubt_copied_rebuildable_skipped(self):
        wt = self.worktree(C, "repo-a")
        (wt / "notes").mkdir()
        (wt / "notes" / "handoff.md").write_text("ignored handoff\n")
        (wt / "node_modules" / "x").mkdir(parents=True)
        (wt / "node_modules" / "x" / "index.js").write_text("x")
        (wt / "build.log").write_text("log")
        rc, out, err = self.preserve()
        self.assertEqual(rc, 0, out + err)                      # rebuildable is not a discard (no confirmation)
        rec = self.record(C) / "repos/repo-a"
        self.assertEqual((rec / "notes/handoff.md").read_text(), "ignored handoff\n")
        self.assertTrue((rec / "build.log").exists())           # ignored but not a known rebuildable class
        self.assertFalse((rec / "node_modules").exists())
        self.assertEqual(self.manifest(C)["discarded"], [])

    def test_approved_pr_goes_to_side_branch_and_resets(self):
        wt = self.worktree(C, "repo-a")
        pr_head = self.git(wt, "rev-parse", "HEAD")
        self.set_prs([{"repo": "org/repo-a", "number": 5, "headRefName": C, "headRefOid": pr_head,
                       "reviewDecision": "APPROVED"}])
        (wt / "README.md").write_text("after approval\n")
        rc, out, err = self.preserve()
        self.assertEqual(rc, 2, out + err)
        self.assertIn("side branch robin/eng-123-thing-park", out)
        self.assertIn("README.md", self.git(wt, "status", "--porcelain"))            # nothing changed
        self.assertIsNone(self.remote_sha("repo-a", f"robin/{C}-park"))
        rc, out, err = self.preserve(C, {}, "--yes")
        self.assertEqual(rc, 0, out + err)
        side = self.remote_sha("repo-a", f"robin/{C}-park")
        self.assertIsNotNone(side)
        self.assertEqual(self.git(wt, "rev-parse", f"{side}~1"), pr_head)
        self.assertEqual(self.git(wt, "rev-parse", "HEAD"), pr_head)
        self.assertEqual(self.remote_sha("repo-a", C), pr_head)                     # PR branch untouched
        self.assertEqual(self.git(wt, "status", "--porcelain"), "")
        r = self.manifest(C)["repos"][0]
        self.assertEqual(r["park_commit"], {"sha": side, "branch": f"robin/{C}-park", "side": True, "base": pr_head})
        self.assertEqual(r["head"], pr_head)
        self.assertEqual(r["pr"]["review_decision"], "APPROVED")

    def test_protected_repo_goes_to_side_branch(self):
        wt = self.worktree(C, "flip-contracts", push=False)
        base = self.git(wt, "rev-parse", "HEAD")
        (wt / "x.sol").write_text("contract X {}\n")
        dec = {"files": {"flip-contracts/x.sol": "commit"}}
        self.assertEqual(self.preserve(C, dec)[0], 2)
        rc, out, err = self.preserve(C, dec, "--yes")
        self.assertEqual(rc, 0, out + err)
        self.assertIsNone(self.remote_sha("flip-contracts", C))                    # never pushed to the work branch
        side = self.remote_sha("flip-contracts", f"robin/{C}-park")
        self.assertEqual(self.git(wt, "rev-parse", f"{side}~1"), base)
        self.assertEqual(self.git(wt, "rev-parse", "HEAD"), base)
        self.assertEqual(self.git(wt, "status", "--porcelain"), "")
        self.assertIn("protected", out)

    def test_detached_head_gets_issue_branch(self):
        main = self.main_repo("repo-a")
        wt = self.cdir(C) / "repo-a"
        wt.parent.mkdir(parents=True)
        self.git(main, "worktree", "add", "-q", "--detach", str(wt), "origin/main")
        (wt / "README.md").write_text("detached edit\n")
        rc, out, err = self.preserve()
        self.assertEqual(rc, 0, out + err)
        b = "robin/eng-123-thing"
        self.assertEqual(self.git(wt, "symbolic-ref", "--short", "HEAD"), b)
        self.assertEqual(self.remote_sha("repo-a", b), self.git(wt, "rev-parse", "HEAD"))
        self.assertEqual(self.manifest(C)["repos"][0]["branch"], b)

    def test_default_branch_clone_without_issue_gets_container_branch(self):
        c = "plain-task"
        self.main_repo("repo-b")
        clone = self.cdir(c) / "repo-b"
        subprocess.run(["git", "clone", "-q", str(self.base / "remotes/org/repo-b.git"), str(clone)], check=True)
        (clone / "README.md").write_text("on main\n")
        rc, out, err = self.preserve(c)
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.git(clone, "symbolic-ref", "--short", "HEAD"), "robin/plain-task")
        self.assertEqual(self.remote_sha("repo-b", "robin/plain-task"), self.git(clone, "rev-parse", "HEAD"))
        self.assertEqual(self.git(clone, "rev-parse", "main"), self.git(clone, "rev-parse", "origin/main"))
        r = self.manifest(c)["repos"][0]
        self.assertEqual((r["kind"], r["primary"]), ("clone", False))

    def test_standalone_clone_on_task_branch(self):
        self.main_repo("repo-b")
        clone = self.cdir(C) / "repo-b"
        subprocess.run(["git", "clone", "-q", str(self.base / "remotes/org/repo-b.git"), str(clone)], check=True)
        self.git(clone, "checkout", "-q", "-b", C)
        (clone / "new.py").write_text("print(1)\n")
        rc, out, err = self.preserve(C, {"files": {"repo-b/new.py": "commit"}})
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.remote_sha("repo-b", C), self.git(clone, "rev-parse", "HEAD"))
        self.assertIn("new.py", self.git(clone, "show", "--name-only", "--format=", "HEAD"))
        self.assertEqual(self.manifest(C)["repos"][0]["kind"], "clone")

    def test_hand_edited_envrc_records_names_and_is_deleted(self):
        self.worktree(C, "repo-a")
        env = self.cdir(C) / ".envrc"
        env.write_text("source_up_if_exists\nexport API_TOKEN=abc123value\nexport OTHER=\"x\"\nFOO=bar\n")
        rc, out, err = self.preserve()
        self.assertEqual(rc, 2, out + err)
        self.assertTrue(env.exists())
        rc, out, err = self.preserve(C, {}, "--yes")
        self.assertEqual(rc, 0, out + err)
        self.assertFalse(env.exists())
        self.assertEqual(self.manifest(C)["envrc_vars"], ["API_TOKEN", "OTHER"])
        for p in self.record(C).rglob("*"):
            if p.is_file():
                self.assertNotIn("abc123value", p.read_text(errors="replace"), p)
        self.assertFalse((self.record(C) / "container" / ".envrc").exists())

    def test_generated_envrc_left_for_closeout(self):
        self.worktree(C, "repo-a")
        env = self.cdir(C) / ".envrc"
        env.write_text("source_up_if_exists\n\n# --- herdr-task managed: skills-path (regenerated by herdr-task; "
                       "do not hand-edit) ---\nexport SKILLS_PATH=\"x\"\n# --- end herdr-task managed block ---\n")
        (self.cdir(C) / ".DS_Store").write_text("junk")
        (self.cdir(C) / "kickoff.md").write_text("kickoff\n")
        rc, out, err = self.preserve()
        self.assertEqual(rc, 0, out + err)
        self.assertTrue(env.exists())
        self.assertFalse((self.cdir(C) / ".DS_Store").exists())
        self.assertFalse((self.cdir(C) / "kickoff.md").exists())
        self.assertEqual((self.record(C) / "container/kickoff.md").read_text(), "kickoff\n")
        self.assertEqual(self.manifest(C)["envrc_vars"], [])

    def test_deny_listed_untracked_is_discarded_never_committed(self):
        wt = self.worktree(C, "repo-a")
        (wt / ".env.local").write_text("SECRET=1\n")
        (wt / "README.md").write_text("edit\n")
        rc, out, err = self.preserve(C, {}, "--yes")
        self.assertEqual(rc, 0, out + err)
        self.assertNotIn(".env.local", self.git(wt, "show", "--name-only", "--format=", "HEAD"))
        self.assertFalse((wt / ".env.local").exists())
        self.assertFalse(list(self.record(C).rglob(".env.local")))
        self.assertIn("repo-a/.env.local", [d["path"] for d in self.manifest(C)["discarded"]])

    def test_deny_listed_commit_decision_refused(self):
        wt = self.worktree(C, "repo-a")
        before = self.remote_sha("repo-a", C)
        (wt / "server.key").write_text("k\n")
        rc, out, err = self.preserve(C, {"files": {"repo-a/server.key": "commit"}}, "--yes")
        self.assertEqual(rc, 4, out + err)
        self.assertEqual(self.remote_sha("repo-a", C), before)
        self.assertTrue((wt / "server.key").exists())

    def test_dirty_tracked_deny_listed_file_blocks(self):
        main = self.main_repo("repo-a", {"README.md": "r\n", ".envrc": "export A=1\n"})
        wt = self.worktree(C, "repo-a")
        (wt / ".envrc").write_text("export A=2\n")
        rc, out, err = self.preserve(C, {}, "--yes")
        self.assertEqual(rc, 4, out + err)
        self.assertIn("deny-listed", err)
        rc, out, err = self.preserve(C, {"files": {"repo-a/.envrc": "discard"}}, "--yes")
        self.assertEqual(rc, 0, out + err)
        self.assertEqual((wt / ".envrc").read_text(), "export A=1\n")
        del main

    def test_gitleaks_hit_exits_4_and_pushes_nothing(self):
        wt = self.worktree(C, "repo-a")
        before = self.remote_sha("repo-a", C)
        (wt / "README.md").write_text("token LEAKED-SECRET-TOKEN\n")
        rc, out, err = self.preserve(C, {}, "--yes")
        self.assertEqual(rc, 4, out + err)
        self.assertIn("gitleaks", err)
        self.assertEqual(self.remote_sha("repo-a", C), before)
        self.assertEqual(self.git(wt, "diff", "--cached", "--name-only"), "")        # unstaged again
        self.assertIn("README.md", self.git(wt, "status", "--porcelain"))

    def test_gitleaks_hit_in_copied_file_rolls_back_copy(self):
        wt = self.worktree(C, "repo-a")
        (wt / "scratch.md").write_text("LEAKED-SECRET-TOKEN\n")
        rc, out, err = self.preserve()
        self.assertEqual(rc, 4, out + err)
        self.assertTrue((wt / "scratch.md").exists())
        self.assertFalse((self.record(C) / "repos/repo-a/scratch.md").exists())

    def test_gitleaks_hit_in_one_repo_pushes_none(self):
        wa = self.worktree(C, "repo-a")
        wb = self.worktree(C, "repo-b")
        before = self.remote_sha("repo-a", C)
        (wa / "README.md").write_text("fine\n")
        (wb / "README.md").write_text("LEAKED-SECRET-TOKEN\n")
        rc, out, err = self.preserve()
        self.assertEqual(rc, 4, out + err)
        self.assertEqual(self.remote_sha("repo-a", C), before)

    def test_old_gitleaks_cli_uses_protect_and_detect(self):
        wt = self.worktree(C, "repo-a")
        (wt / "README.md").write_text("x\n")
        (wt / "n.md").write_text("n\n")
        with self.subTest("old cli"):
            import os
            os.environ["FAKE_GITLEAKS_VERSION"] = "v8.18.4"
            rc, out, err = self.preserve()
            self.assertEqual(rc, 0, out + err)
            verbs = {c[0] for c in self.calls("gitleaks")}
            self.assertEqual(verbs, {"version", "protect", "detect"})

    def test_confirmation_then_yes(self):
        wt = self.worktree(C, "repo-a")
        (wt / "tmp.txt").write_text("scratch\n")
        dec = {"files": {"repo-a/tmp.txt": "discard"}}
        rc, out, err = self.preserve(C, dec)
        self.assertEqual(rc, 2, out + err)
        self.assertIn("DISCARD repo-a/tmp.txt", out)
        self.assertTrue((wt / "tmp.txt").exists())
        self.assertFalse((self.record(C) / "manifest.json").exists())
        rc, out, err = self.preserve(C, dec, "--yes")
        self.assertEqual(rc, 0, out + err)
        self.assertFalse((wt / "tmp.txt").exists())
        self.assertIn({"path": "repo-a/tmp.txt", "reason": "decided: discard"}, self.manifest(C)["discarded"])

    def test_dry_run_changes_nothing(self):
        wt = self.worktree(C, "repo-a")
        (wt / "README.md").write_text("x\n")
        rc, out, err = self.preserve(C, {}, "--dry-run")
        self.assertEqual(rc, 0, out + err)
        self.assertIn("dry run", out)
        self.assertIn("README.md", self.git(wt, "status", "--porcelain"))
        self.assertFalse(self.record(C).exists())

    def test_stash_exported_and_dropped(self):
        wt = self.worktree(C, "repo-a")
        main = self.scope / "repo-a"
        (main / "README.md").write_text("main checkout stash\n")
        self.git(main, "stash", "-q")
        (wt / "README.md").write_text("stashed on the task branch\n")
        self.git(wt, "stash", "-q")
        rc, out, err = self.preserve()
        self.assertEqual(rc, 0, out + err)
        st = self.manifest(C)["stashes"]
        self.assertEqual(len(st), 1)
        self.assertIn("stashed on the task branch", (self.record(C) / st[0]["patch"]).read_text())
        left = self.git(wt, "stash", "list")
        self.assertIn("WIP on main", left)
        self.assertNotIn(f"WIP on {C}", left)

    def test_large_untracked_file_not_copied(self):
        wt = self.worktree(C, "repo-a")
        (wt / "big.bin").write_bytes(b"0" * (1024 * 1024 + 1))
        self.assertEqual(self.preserve()[0], 2)
        rc, out, err = self.preserve(C, {}, "--yes")
        self.assertEqual(rc, 0, out + err)
        self.assertFalse((self.record(C) / "repos/repo-a/big.bin").exists())
        self.assertIn("over 1 MB", json.dumps(self.manifest(C)["discarded"]))

    def test_idempotent_rerun(self):
        wt = self.worktree(C, "repo-a")
        (wt / "README.md").write_text("edit\n")
        (wt / "draft.md").write_text("d\n")
        self.assertEqual(self.preserve()[0], 0)
        first = self.manifest(C)
        rc, out, err = self.preserve()
        self.assertEqual(rc, 0, out + err)
        self.assertIn("nothing to push", out)
        self.assertEqual(self.git(wt, "log", "--oneline", "--grep", f"Parked-Container: {C}").count("\n"), 0)
        second = self.manifest(C)
        self.assertEqual(second["repos"][0]["park_commit"], first["repos"][0]["park_commit"])
        self.assertIn({"from": "repos/repo-a/draft.md", "to": "repo-a/draft.md"}, second["restore_files"])

    def test_rerun_after_failed_push_pushes_existing_park_commit(self):
        wt = self.worktree(C, "repo-a")
        bare = self.base / "remotes/org/repo-a.git"
        hook = bare / "hooks" / "pre-receive"
        hook.write_text("#!/bin/sh\nexit 1\n"); hook.chmod(0o755)
        (wt / "README.md").write_text("edit\n")
        rc, out, err = self.preserve()
        self.assertEqual(rc, 1, out + err)
        park_sha = self.git(wt, "rev-parse", "HEAD")
        self.assertIn(f"Parked-Container: {C}", self.git(wt, "log", "-1", "--format=%B"))
        hook.unlink()
        rc, out, err = self.preserve()
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.remote_sha("repo-a", C), park_sha)
        self.assertEqual(self.manifest(C)["repos"][0]["park_commit"], {"sha": park_sha, "branch": C, "side": False})

    def test_rerun_after_failed_side_push_resets(self):
        wt = self.worktree(C, "repo-a")
        pr_head = self.git(wt, "rev-parse", "HEAD")
        self.set_prs([{"repo": "org/repo-a", "number": 5, "headRefName": C, "headRefOid": pr_head,
                       "reviewDecision": "APPROVED"}])
        hook = self.base / "remotes/org/repo-a.git/hooks/pre-receive"
        hook.write_text("#!/bin/sh\nexit 1\n"); hook.chmod(0o755)
        (wt / "README.md").write_text("edit\n")
        self.assertEqual(self.preserve(C, {}, "--yes")[0], 1)
        hook.unlink()
        rc, out, err = self.preserve(C, {}, "--yes")
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.git(wt, "rev-parse", "HEAD"), pr_head)
        pc = self.manifest(C)["repos"][0]["park_commit"]
        self.assertEqual((pc["side"], pc["base"]), (True, pr_head))
        self.assertEqual(self.remote_sha("repo-a", f"robin/{C}-park"), pc["sha"])

    def test_live_agents_refuse(self):
        wt = self.worktree(C, "repo-a")
        (wt / "README.md").write_text("x\n")
        self.set_agents([{"pane_id": "p9", "agent_status": "working", "cwd": str(wt)}])
        rc, out, err = self.preserve()
        self.assertEqual(rc, 3, out + err)
        self.assertIn("handoff-agents", err)


    def test_no_origin_blocks_before_any_change(self):
        main = self.scope / "repo-n"
        self.git_init(main)
        (main / "a.txt").write_text("a\n")
        self.git(main, "add", "."); self.git(main, "commit", "-qm", "a")
        wt = self.cdir(C) / "repo-n"
        wt.parent.mkdir(parents=True)
        self.git(main, "worktree", "add", "-q", "-b", C, str(wt))
        (wt / "a.txt").write_text("b\n")
        rc, out, err = self.preserve()
        self.assertEqual(rc, 1, out + err)
        self.assertIn("no origin remote", err)
        self.assertIn("a.txt", self.git(wt, "status", "--porcelain"))

    def test_rebase_in_progress_blocks(self):
        wt = self.worktree(C, "repo-a")
        gitdir = self.git(wt, "rev-parse", "--path-format=absolute", "--git-dir")
        (__import__("pathlib").Path(gitdir) / "MERGE_HEAD").write_text(self.git(wt, "rev-parse", "HEAD") + "\n")
        rc, out, err = self.preserve()
        self.assertEqual(rc, 1, out + err)
        self.assertIn("merge is in progress", err)


class GitleaksMissingTests(ParkCase):
    skip_fakes = ("gitleaks",)

    def test_missing_gitleaks_fails_closed(self):
        wt = self.worktree(C, "repo-a")
        before = self.remote_sha("repo-a", C)
        (wt / "README.md").write_text("x\n")
        rc, out, err = self.park("preserve", C)
        self.assertEqual(rc, 4, out + err)
        self.assertIn("brew install gitleaks", err)
        self.assertEqual(self.remote_sha("repo-a", C), before)
        self.assertIn("README.md", self.git(wt, "status", "--porcelain"))
