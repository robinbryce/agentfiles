import datetime as dt
import json
import os

from park import record as record_mod
from park.util import iso, sections, split_frontmatter
from .base import ParkCase

C = "eng-7-rec"


class RecordTests(ParkCase):
    def parked(self, c=C, **resume_kw):
        wt = self.worktree(c, "repo-a")
        pr_head = self.git(wt, "rev-parse", "HEAD")
        self.set_prs([{"repo": "org/repo-a", "number": 31, "headRefName": c, "headRefOid": pr_head}])
        self.stream(c, issue="ENG-7",
                    body="## Canvases\n- horizon | Rec horizon | https://claude.ai/artifact/abc123\n")
        (wt / "README.md").write_text("x\n")
        (self.cdir(c) / ".park").mkdir()
        (self.cdir(c) / ".park" / "handoff-pane-p2.md").write_text("## Now\ngoal: g\n")
        rc, out, err = self.park("preserve", c)
        self.assertEqual(rc, 0, out + err)
        return wt

    def test_record_writes_agents_md_manifest_stream_and_conventions(self):
        self.parked()
        (self.ctx / "notes.md").write_text("unrelated dirty edit\n")
        (self.ctx / "scratch.txt").write_text("unrelated untracked\n")
        rc, out, err = self.park("record", C, "--resume", self.resume())
        self.assertEqual(rc, 0, out + err)
        text = (self.record(C) / "AGENTS.md").read_text()
        fm, body = split_frontmatter(text)
        self.assertEqual(list(fm), list(record_mod.KEYS))
        self.assertEqual((fm["status"], fm["parked_on"], fm["issue"], fm["prs"]), ("parked", "testhost", "ENG-7", "repo-a#31"))
        self.assertEqual((fm["next"], fm["remaining"]), ("finish the thing", "S: one slice left"))
        self.assertRegex(fm["parked_at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertEqual(list(sections(body)), ["Resume prompt", "Worktrees", "Canvases", "Docs", "Locked decisions",
                                                "Remaining work", "Dead ends", "Agent handoffs", "Discarded"])
        self.assertIn("handoffs/handoff-pane-p2.md", text)
        self.assertIn("https://claude.ai/artifact/abc123", sections(body)["Canvases"])
        self.assertIn("[#31](https://github.com/org/repo-a/pull/31) OPEN", sections(body)["Worktrees"])
        self.assertTrue((self.record(C) / "handoffs/handoff-pane-p2.md").is_file())
        m = self.manifest(C)
        for k in ("version", "container", "profile", "scope_root", "issue", "parked_at", "repos", "envrc_vars",
                  "stashes", "canvases", "restore_files"):
            self.assertIn(k, m)
        self.assertEqual((m["version"], m["container"], m["profile"], m["parked_at"]), (1, C, "justgames", fm["parked_at"]))
        r = m["repos"][0]
        self.assertEqual(set(r) >= {"dir", "repo", "kind", "remote_url", "default_branch", "branch", "head", "pr",
                                    "park_commit", "primary"}, True)
        self.assertEqual(set(r["pr"]), {"number", "state", "head_oid", "review_decision", "url"})
        self.assertEqual(m["canvases"][0], {"kind": "horizon", "title": "Rec horizon",
                                            "url": "https://claude.ai/artifact/abc123", "source": "wif stream ## Canvases"})
        self.assertEqual((self.record(C) / "stream.md").read_text(),
                         (self.cfg / "wif/justgames/streams" / f"{C}.md").read_text())
        conv = (self.ctx / "parking-lot/AGENTS.md").read_text()
        for h in ("## Layout", "## Use", "## Rules", "git rm -r parking-lot/<container>"):
            self.assertIn(h, conv)
        changed = self.git(self.ctx, "show", "--name-only", "--format=", "HEAD").splitlines()
        self.assertTrue(changed and all(p.startswith("parking-lot/") for p in changed), changed)
        st = self.git(self.ctx, "status", "--porcelain")
        self.assertRegex(st, r"(^|\n) ?M notes\.md")
        self.assertIn("?? scratch.txt", st)
        self.assertEqual(self.git(self.ctx, "rev-parse", "HEAD"), self.git(self.ctx_origin, "rev-parse", "main"))

    def test_record_over_200_lines_exits_5(self):
        self.parked()
        rc, out, err = self.park("record", C, "--resume", self.resume(extra_lines=250))
        self.assertEqual(rc, 5, out + err)
        self.assertFalse((self.record(C) / "AGENTS.md").exists())

    def test_resume_prompt_over_25_lines_exits_5(self):
        self.parked()
        rc, out, err = self.park("record", C, "--resume", self.resume(prompt_lines=26))
        self.assertEqual(rc, 5, out + err)

    def test_record_needs_next_and_remaining(self):
        self.parked()
        p = self.base / "bad.md"
        p.write_text("---\nnext: \"x\"\n---\n## Resume prompt\nhi\n")
        rc, out, err = self.park("record", C, "--resume", str(p))
        self.assertEqual(rc, 1)
        self.assertIn("remaining", err)

    def test_record_requires_preserve_first(self):
        self.worktree(C, "repo-a")
        rc, out, err = self.park("record", C, "--resume", self.resume())
        self.assertEqual(rc, 1)
        self.assertIn("park preserve", err)

    def test_record_secret_in_resume_exits_4(self):
        self.parked()
        p = self.resume()
        with open(p, "a") as fh:
            fh.write("LEAKED-SECRET-TOKEN\n")
        rc, out, err = self.park("record", C, "--resume", p)
        self.assertEqual(rc, 4, out + err)
        self.assertEqual(self.git(self.ctx, "log", "--oneline").count("\n"), 0)   # still just init

    def test_close_keep_exits_6_then_clean_run(self):
        self.parked()
        self.assertEqual(self.park("record", C, "--resume", self.resume())[0], 0)
        os.environ["FAKE_HTD_KEEP"] = "1"
        rc, out, err = self.park("close", C)
        self.assertEqual(rc, 6, out + err)
        self.assertIn("open PR #7 head", out)
        self.assertEqual(len(self.calls("herdr-task-done")), 1)
        self.assertIn("--dry-run", self.calls("herdr-task-done")[0])
        self.assertTrue(self.cdir(C).exists())
        del os.environ["FAKE_HTD_KEEP"]
        rc, out, err = self.park("close", C)
        self.assertEqual(rc, 0, out + err)
        args = self.calls("herdr-task-done")
        self.assertEqual(args[-1], [C, "--root", str(self.scope), "--park", str(self.record(C))])
        self.assertIn("--dry-run", args[-2])
        self.assertFalse(self.cdir(C).exists())

    def test_close_refuses_unpushed_record(self):
        self.parked()
        rc, out, err = self.park("close", C)
        self.assertEqual(rc, 1)
        self.assertIn("park record", err)

    def test_parse_closeout_output(self):
        from park.close import parse
        text = ("herdr-task-done: would remove worktree x\nherdr-task-done: kept 2:\n    a: dirty\n    task dir: holds 1\n"
                "herdr-task-done: done -- 3 removed, 2 kept, 1 deferred\n")
        self.assertEqual(parse(text), (3, 2, ["a: dirty", "task dir: holds 1"]))
        self.assertEqual(parse("herdr-task-done: done -- 0 removed, 0 kept\n")[:2], (0, 0))


class LotTests(ParkCase):
    def make(self, c, days, status="parked", archived=False, hours=0):
        t = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days, hours=hours)
        d = self.ctx / "parking-lot" / ("archive/" if archived else "") / c
        d.mkdir(parents=True)
        (d / "AGENTS.md").write_text(f'---\ncontainer: "{c}"\nstatus: "{status}"\nparked_at: "{iso(t)}"\n'
                                     f'issue: "ENG-{days}"\nnext: "next {c}"\nremaining: "M: rest of {c}"\n---\n')
        (d / "manifest.json").write_text("{}")

    def seed(self):
        self.make("old-29", 29)
        self.make("edge-28", 28, hours=1)
        self.make("young-2", 2)
        self.make("gone-40", 40, status="unparked")
        self.git(self.ctx, "add", "-A"); self.git(self.ctx, "commit", "-qm", "seed")
        self.git(self.ctx, "push", "-q", "origin", "main")

    def test_list_parked_oldest_first(self):
        self.seed()
        rc, out, err = self.park("list")
        self.assertEqual(rc, 0, err)
        names = [ln.split()[0] for ln in out.splitlines() if not ln.startswith(" ")]
        self.assertEqual(names, ["old-29", "edge-28", "young-2"])
        self.assertIn("next: next young-2", out)
        self.assertIn("remaining: M: rest of young-2", out)
        rc, out, _ = self.park("list", "--json")
        self.assertEqual([r["container"] for r in json.loads(out)], ["old-29", "edge-28", "young-2"])

    def test_archive_28_day_boundary_then_list_all(self):
        self.seed()
        rc, out, err = self.park("archive", "--dry-run")
        self.assertEqual(rc, 0, err)
        self.assertIn("would archive old-29", out)
        self.assertNotIn("edge-28", out)
        self.assertTrue((self.ctx / "parking-lot/old-29").exists())
        rc, out, err = self.park("archive")
        self.assertEqual(rc, 0, out + err)
        self.assertTrue((self.ctx / "parking-lot/archive/old-29/AGENTS.md").exists())
        self.assertTrue((self.ctx / "parking-lot/edge-28").exists())
        self.assertTrue((self.ctx / "parking-lot/gone-40").exists())              # unparked: hidden by status, not moved
        self.assertEqual(self.git(self.ctx, "rev-parse", "HEAD"), self.git(self.ctx_origin, "rev-parse", "main"))
        rc, out, _ = self.park("list")
        self.assertNotIn("old-29", out)
        rc, out, _ = self.park("list", "--all")
        self.assertIn("old-29", out)
        self.assertIn("[archived]", out)
        self.assertIn("gone-40", out)

    def test_list_empty(self):
        rc, out, _ = self.park("list")
        self.assertEqual(rc, 0)
        self.assertIn("nothing parked", out)
