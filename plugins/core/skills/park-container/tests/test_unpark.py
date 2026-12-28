import json

from park.util import split_frontmatter
from .base import ParkCase

C = "eng-9-cycle"


class UnparkTests(ParkCase):
    def cycle(self, c=C, prs=None, dirty=True, extra=False, yes=False):
        """Container with a worktree (+ optional extra), parked end to end."""
        wt = self.worktree(c, "repo-a")
        if extra:
            self.worktree(c, "repo-a", branch="other-br", dir_name="repo-a-2")
        head = self.git(wt, "rev-parse", "HEAD")
        if prs:
            self.set_prs([dict(p, headRefOid=p.get("headRefOid") or head) for p in prs])
        self.stream(c, issue="ENG-9")
        if dirty:
            (wt / "README.md").write_text("parked edit\n")
        (wt / "notes2.md").write_text("in doubt\n")
        (self.cdir(c) / "handoff.md").write_text("root doc\n")
        args = ["preserve", c] + (["--yes"] if yes else [])
        rc, out, err = self.park(*args)
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.park("record", c, "--resume", self.resume())[0], 0)
        rc, out, err = self.park("close", c)
        self.assertEqual(rc, 0, out + err)
        self.assertFalse(self.cdir(c).exists())
        return head

    def test_normal_unpark_restores_worktrees_files_and_marks_record(self):
        self.cycle(extra=True)
        parked = self.manifest(C)
        rc, out, err = self.park("unpark", C)
        self.assertEqual(rc, 0, out + err)
        wt = self.cdir(C) / "repo-a"
        self.assertEqual(self.git(wt, "symbolic-ref", "--short", "HEAD"), C)
        self.assertEqual(self.git(wt, "rev-parse", "HEAD"), parked["repos"][0]["head"])
        self.assertEqual(self.git(wt, "log", "-1", "--format=%s"), f"park({C}): preserve local work [ENG-9]")
        self.assertEqual(self.git(self.cdir(C) / "repo-a-2", "symbolic-ref", "--short", "HEAD"), "other-br")
        self.assertEqual((wt / "notes2.md").read_text(), "in doubt\n")
        self.assertEqual((self.cdir(C) / "handoff.md").read_text(), "root doc\n")
        self.assertIn(["--root", str(self.scope), C, "repo-a"], self.calls("herdr-task"))
        marks = [a for a in self.calls("wif") if a[:1] == ["mark"]]
        self.assertEqual(marks[-1][:7], ["mark", "--stream", C, "-s", "active", "--backing", f"herdr:{self.cdir(C)}"])
        self.assertEqual((self.base / "handoff-file.txt").read_text(), "line 0\nline 1\nline 2\n")
        self.assertFalse([a for a in self.calls("wif") if a[:1] == ["restore"]])      # Ledger still had it
        fm, _ = split_frontmatter((self.record(C) / "AGENTS.md").read_text())
        self.assertEqual(fm["status"], "unparked")
        self.assertRegex(fm["unparked_at"], r"Z$")
        self.assertEqual(self.git(self.ctx, "rev-parse", "HEAD"), self.git(self.ctx_origin, "rev-parse", "main"))
        self.assertEqual(self.git(self.ctx, "status", "--porcelain", "--", "parking-lot"), "")
        self.assertFalse((self.cdir(C) / ".park").exists())
        self.assertIn("-- Resume prompt", out)
        rc, out, _ = self.park("list")
        self.assertNotIn(C, out)

    def test_unpark_restores_stream_when_ledger_lacks_it(self):
        self.cycle()
        (self.cfg / "wif/justgames/streams" / f"{C}.md").unlink()
        rc, out, err = self.park("unpark", C)
        self.assertEqual(rc, 0, out + err)
        self.assertIn(["restore", str(self.record(C) / "stream.md")], self.calls("wif"))
        self.assertTrue((self.cfg / "wif/justgames/streams" / f"{C}.md").exists())

    def test_deleted_branch_falls_back_to_refs_pull(self):
        head = self.cycle(prs=[{"repo": "org/repo-a", "number": 12, "headRefName": C}], dirty=False)
        bare = self.base / "remotes/org/repo-a.git"
        self.git(bare, "update-ref", f"refs/pull/12/head", head)
        self.git(bare, "update-ref", "-d", f"refs/heads/{C}")
        self.set_prs([{"repo": "org/repo-a", "number": 12, "headRefName": C, "headRefOid": head, "state": "CLOSED"}])
        rc, out, err = self.park("unpark", C)
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.git(self.cdir(C) / "repo-a", "rev-parse", "HEAD"), head)
        self.assertIn("refs/pull/12/head", out)
        self.assertIn("CLOSED", out)

    def test_side_branch_park_commit_comes_back_uncommitted(self):
        self.cycle(prs=[{"repo": "org/repo-a", "number": 5, "headRefName": C, "reviewDecision": "APPROVED"}], yes=True)
        pr_head = self.manifest(C)["repos"][0]["head"]
        rc, out, err = self.park("unpark", C)
        self.assertEqual(rc, 0, out + err)
        wt = self.cdir(C) / "repo-a"
        self.assertEqual(self.git(wt, "rev-parse", "HEAD"), pr_head)
        self.assertEqual((wt / "README.md").read_text(), "parked edit\n")
        self.assertIn("README.md", self.git(wt, "diff", "--cached", "--name-only"))
        self.assertIn("re-applied as uncommitted changes", out)

    def test_refuses_existing_container_dir(self):
        self.cycle()
        self.cdir(C).mkdir(parents=True)
        rc, out, err = self.park("unpark", C)
        self.assertEqual(rc, 1)
        self.assertIn("already exists", err)
        self.assertFalse(self.calls("herdr-task"))

    def test_partial_unpark_marker_allows_rerun(self):
        self.cycle()
        (self.cdir(C) / ".park").mkdir(parents=True)
        (self.cdir(C) / ".park/unpark.json").write_text(json.dumps({"container": C}))
        rc, out, err = self.park("unpark", C)
        self.assertEqual(rc, 0, out + err)
        self.assertIn("resuming a partial unpark", out)

    def test_merged_pr_recreates_fresh_and_flags(self):
        self.cycle(prs=[{"repo": "org/repo-a", "number": 8, "headRefName": C}], dirty=False)
        self.set_prs([{"repo": "org/repo-a", "number": 8, "headRefName": C, "headRefOid": "x", "state": "MERGED"}])
        rc, out, err = self.park("unpark", C)
        self.assertEqual(rc, 0, out + err)
        wt = self.cdir(C) / "repo-a"
        self.assertEqual(self.git(wt, "rev-parse", "HEAD"), self.git(wt, "rev-parse", "origin/main"))
        self.assertIn("MERGED while parked", out)

    def test_archived_record_moves_back(self):
        self.cycle()
        (self.ctx / "parking-lot/archive").mkdir()
        self.git(self.ctx, "mv", f"parking-lot/{C}", f"parking-lot/archive/{C}")
        self.git(self.ctx, "commit", "-qm", "archive")
        self.git(self.ctx, "push", "-q", "origin", "main")
        rc, out, err = self.park("unpark", C)
        self.assertEqual(rc, 0, out + err)
        self.assertTrue((self.record(C) / "AGENTS.md").exists())
        self.assertFalse((self.ctx / "parking-lot/archive" / C).exists())

    def test_dry_run_changes_nothing(self):
        self.cycle()
        rc, out, err = self.park("unpark", C, "--dry-run")
        self.assertEqual(rc, 0, out + err)
        self.assertIn("would run: herdr-task", out)
        self.assertFalse(self.cdir(C).exists())

    def test_reports_env_vars_and_stashes(self):
        wt = self.worktree(C, "repo-a")
        (self.cdir(C) / ".envrc").write_text("export TOKEN_A=v\n")
        (wt / "README.md").write_text("s\n")
        self.git(wt, "stash", "-q")
        self.assertEqual(self.park("preserve", C, "--yes")[0], 0)
        self.assertEqual(self.park("record", C, "--resume", self.resume())[0], 0)
        self.assertEqual(self.park("close", C)[0], 0)
        rc, out, err = self.park("unpark", C)
        self.assertEqual(rc, 0, out + err)
        self.assertIn("TOKEN_A", out)
        self.assertIn("stash-0.patch", out)

    def test_new_branch_and_clone_round_trip(self):
        import subprocess
        main = self.main_repo("repo-a")
        wt = self.cdir(C) / "repo-a"
        wt.parent.mkdir(parents=True)
        self.git(main, "worktree", "add", "-q", "--detach", str(wt), "origin/main")
        (wt / "README.md").write_text("detached edit\n")
        self.main_repo("repo-b")
        clone = self.cdir(C) / "repo-b"
        subprocess.run(["git", "clone", "-q", str(self.base / "remotes/org/repo-b.git"), str(clone)], check=True)
        self.git(clone, "checkout", "-q", "-b", "clone-br")
        (clone / "README.md").write_text("clone edit\n")
        self.assertEqual(self.park("preserve", C)[0], 0)
        self.assertEqual(self.park("record", C, "--resume", self.resume())[0], 0)
        self.assertEqual(self.park("close", C)[0], 0)
        self.assertFalse(self.cdir(C).exists())
        m = {r["dir"]: r for r in self.manifest(C)["repos"]}
        rc, out, err = self.park("unpark", C)
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.git(wt, "symbolic-ref", "--short", "HEAD"), "robin/eng-9-cycle")
        self.assertEqual(self.git(wt, "rev-parse", "HEAD"), m["repo-a"]["head"])
        self.assertEqual(self.git(clone, "symbolic-ref", "--short", "HEAD"), "clone-br")
        self.assertEqual(self.git(clone, "rev-parse", "HEAD"), m["repo-b"]["head"])
        self.assertIn(["--root", str(self.scope), C, "repo-a"], self.calls("herdr-task"))
