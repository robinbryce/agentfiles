import os

from .base import ParkCase

C = "eng-4-agents"


class HandoffTests(ParkCase):
    def setUp(self):
        super().setUp()
        self.wt = self.worktree(C, "repo-a")
        os.environ["HERDR_SESSION"] = "main"

    def agent(self, pane, **kw):
        return dict({"pane_id": pane, "agent_status": "working", "cwd": str(self.wt), "state_change_seq": 1}, **kw)

    def test_interrupts_prompts_waits_and_closes(self):
        os.environ["HERDR_PANE_ID"] = "self"
        self.set_agents([self.agent("p1", writes=True, name="eng-4-agents-repo-a"),
                         self.agent("p2", writes=True, cwd=str(self.cdir(C))),
                         self.agent("self", cwd=str(self.wt)),
                         self.agent("p9", cwd="/elsewhere")])
        rc, out, err = self.park("handoff-agents", C, "--wait", "5")
        self.assertEqual(rc, 0, out + err)
        st = self.herdr_st()
        self.assertEqual(sorted(st["closed"]), ["p1", "p2"])
        self.assertTrue((self.cdir(C) / ".park/handoff-eng-4-agents-repo-a.md").is_file())
        self.assertTrue((self.cdir(C) / ".park/handoff-pane-p2.md").is_file())
        remaining = {a["pane_id"]: a for a in st["agents"]}
        self.assertEqual(sorted(remaining), ["p9", "self"])          # own pane and other containers untouched
        self.assertNotIn("keys", remaining["self"])
        sent = [a for a in self.calls("herdr") if a[:2] == ["agent", "send-keys"]]
        self.assertEqual(sorted(a[2] for a in sent), ["eng-4-agents-repo-a", "p2"])
        self.assertTrue(all(a[3] == "esc" for a in sent))
        prompt = [a for a in self.calls("herdr") if a[:2] == ["agent", "prompt"]][0][3]
        for s in ("interrupted", "half-applied", "Do not edit the wif stream", "exit"):
            self.assertIn(s, prompt)

    def test_blocked_agent_stops_before_touching_anyone(self):
        self.set_agents([self.agent("p1", writes=True), self.agent("p2", agent_status="blocked")])
        rc, out, err = self.park("handoff-agents", C)
        self.assertEqual(rc, 3, out + err)
        self.assertIn("blocked", out)
        self.assertFalse([a for a in self.calls("herdr") if a[:2] in (["agent", "send-keys"], ["agent", "prompt"])])

    def test_no_handoff_within_wait_exits_3(self):
        self.set_agents([self.agent("p1", writes=False)])
        rc, out, err = self.park("handoff-agents", C, "--wait", "0")
        self.assertEqual(rc, 3, out + err)
        self.assertIn("p1", out)
        self.assertNotIn("closed", self.herdr_st())

    def test_blocked_after_prompt_exits_3(self):
        self.set_agents([self.agent("p1", writes=False, after_prompt_status="blocked")])
        rc, out, err = self.park("handoff-agents", C, "--wait", "5")
        self.assertEqual(rc, 3, out + err)
        self.assertIn("blocked at a permission prompt", out)

    def test_dropped_prompt_is_retried_then_reported(self):
        os.environ["PARK_PROMPT_TRIES"] = "2"
        self.set_agents([self.agent("p1", drop=True)])
        rc, out, err = self.park("handoff-agents", C, "--wait", "1")
        self.assertEqual(rc, 3, out + err)
        self.assertEqual(len([a for a in self.calls("herdr") if a[:2] == ["agent", "prompt"]]), 2)
        self.assertIn("DROPPED", out)

    def test_dry_run_sends_nothing(self):
        self.set_agents([self.agent("p1", writes=True)])
        rc, out, err = self.park("handoff-agents", C, "--dry-run")
        self.assertEqual(rc, 0, out + err)
        self.assertIn("would send Esc", out)
        self.assertFalse([a for a in self.calls("herdr") if a[:2] in (["agent", "send-keys"], ["agent", "prompt"])])

    def test_existing_handoff_file_skips_prompt(self):
        (self.cdir(C) / ".park").mkdir()
        (self.cdir(C) / ".park/handoff-pane-p1.md").write_text("done\n")
        self.set_agents([self.agent("p1", agent_status="idle")])
        rc, out, err = self.park("handoff-agents", C)
        self.assertEqual(rc, 0, out + err)
        self.assertFalse([a for a in self.calls("herdr") if a[:2] == ["agent", "prompt"]])
        self.assertEqual(self.herdr_st()["closed"], ["p1"])

    def test_no_agents(self):
        self.set_agents([])
        rc, out, _ = self.park("handoff-agents", C)
        self.assertEqual(rc, 0)
        self.assertIn("no live agents", out)

    def test_several_sessions_without_choice_exit_3(self):
        del os.environ["HERDR_SESSION"]
        self.set_agents([], session_list="NAME STATUS\na running\nb running")
        rc, out, _ = self.park("handoff-agents", C)
        self.assertEqual(rc, 3)
        self.assertIn("several herdr sessions", out)


class NoHerdrTests(ParkCase):
    skip_fakes = ("herdr",)

    def test_without_herdr_no_agents_can_exist(self):
        self.worktree(C, "repo-a")
        rc, out, _ = self.park("handoff-agents", C)
        self.assertEqual(rc, 0)
        self.assertIn("no live agents", out)
