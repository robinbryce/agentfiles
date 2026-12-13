"""canvases.py: the horizon checker, id allocation, rulings, closing, the chat head and the page.

Each test runs the real script with a fixed clock (CANVASES_NOW) in a temp directory.
Run: python3 -m unittest discover -s plugins/core/skills/workstream-canvases/tests
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
SCRIPT = SKILL / "scripts" / "canvases.py"
NOW = "2026-12-13T12:00:00Z"
sys.path.insert(0, str(SKILL / "scripts"))
import canvases  # noqa: E402


RULING = {"text": "keep it", "by": "Robin", "via": "chat", "at": "2026-12-13T11:30:00Z"}


def decision(**kw):
    a = {
        "id": "Q12", "lane": "decide", "state": "open", "question": "Keep the gate?",
        "context": "The gate stops direct deploys.", "blocks": ["R1"],
        "options": [{"key": "a", "label": "Keep", "consequence": "No change."},
                    {"key": "b", "label": "Drop", "consequence": "Direct deploys allowed."}],
        "recommendation": {"key": "a", "why": "Safer."},
        "links": [{"label": "PR", "url": "https://example.com/pr/1"}],
        "raisedBy": {"stream": "delivery", "session": "s1"}, "raisedAt": "2026-12-13T11:00:00Z",
    }
    a.update(kw)
    return a


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="canvases-test-")
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.at = canvases.parse_ts(NOW)

    def run_cli(self, *args, env=None):
        e = dict(os.environ, CANVASES_NOW=NOW)
        e.update(env or {})
        return subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], capture_output=True, text=True, env=e)

    def write(self, name, doc):
        p = self.dir / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(doc))
        return p

    def errs(self, a, prefixes=None):
        return canvases.check_ask(a, prefixes, self.at)


class CheckTest(Base):
    def test_valid_decision_passes(self):
        self.assertEqual(self.errs(decision()), [])

    def test_rejections(self):
        cases = [
            ("no link", decision(links=[]), "links"),
            ("http link", decision(links=[{"url": "http://x"}]), "https://"),
            ("answered without words", decision(state="answered", ruling={"at": NOW}), "own words"),
            ("ruling without by", decision(state="answered", ruling={k: v for k, v in RULING.items() if k != "by"}), "ruling.by"),
            ("ruling via elsewhere", decision(state="answered", ruling=dict(RULING, via="foo")), "ruling.via"),
            ("future time", decision(raisedAt="2026-12-13T12:30:00Z"), "future"),
            ("estimated format", decision(raisedAt="13 Dec 11:45"), "ISO-8601"),
            ("wrong prefix", decision(id="Y3"), "prefix Q"),
            ("one option", decision(options=decision()["options"][:1]), "two options"),
            ("recommend unknown", decision(recommendation={"key": "z"}), "recommendation.key"),
            ("recorded without id", decision(state="recorded", resolution="Ruled.", ruling=RULING), "recordedAs"),
            ("recorded without words", decision(state="recorded", resolution="Ruled.", recordedAs="Q12"), "own words"),
            ("closed without resolution", decision(lane="do", id="Y1", state="dropped"), "resolution"),
            ("superseded without id", decision(state="superseded", resolution="Replaced."), "supersededBy"),
            ("others without wait", {**decision(), "id": "X1", "lane": "others", "who": "John", "unblocks": "K3"}, "waitingSince"),
            ("raisedBy a bare string", decision(raisedBy="delivery"), "raisedBy"),
            ("raisedBy without session", decision(raisedBy={"stream": "delivery"}), "raisedBy"),
            ("context over four lines", decision(context="a\nb\nc\nd\ne"), "four lines"),
            ("ruling option unknown", decision(state="answered", ruling=dict(RULING, text="c", option="c")), "not an option"),
        ]
        for name, a, needle in cases:
            with self.subTest(name):
                self.assertTrue(any(needle in e for e in self.errs(a)), f"{name}: {self.errs(a)}")

    def test_closing_an_action_by_evidence_needs_no_ruling(self):
        a = decision(id="Y5", lane="do", state="recorded", resolution="Done 12 Dec: ENG-1 closed.")
        self.assertEqual(self.errs(a), [])

    def test_descriptive_prefixes_are_read(self):
        pre = canvases.prefixes_of({"prefixes": {"decide": "Q (shared with the map)", "do": "Y", "others": "X"}})
        self.assertEqual(pre, {"decide": "Q", "do": "Y", "others": "X"})

    def test_store_flags_id_at_or_above_next(self):
        self.write("s/meta/horizon.json", {"title": "T", "next": {"Q": 12, "Y": 1, "X": 1}})
        self.write("s/asks/Q12.json", decision())
        r = self.run_cli("check", self.dir / "s")
        self.assertEqual(r.returncode, 1)
        self.assertIn("not below meta.next", r.stdout)

    def test_row_wrapped_documents_are_unwrapped(self):
        p = self.write("row.json", {"id": "Q12", "data": decision(), "version": 3})
        self.assertEqual(self.run_cli("check", p).returncode, 0)


class WriteTest(Base):
    def meta(self):
        return self.write("meta.json", {"title": "T Horizon", "next": {"Q": 12, "Y": 1, "X": 1}})

    def test_allocate_gives_next_id_and_pins_meta(self):
        draft = decision()
        del draft["id"], draft["raisedAt"]
        r = self.run_cli("allocate", "--meta", self.meta(), "--meta-version", 7, "--ask", self.write("d.json", draft), "--out", self.dir / "o")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("id: Q12", r.stdout)
        batch = json.loads((self.dir / "o" / "batch.json").read_text())
        ask = json.loads(Path(batch[0]["file_path"]).read_text())
        self.assertEqual((ask["id"], ask["raisedAt"], ask["state"]), ("Q12", NOW, "open"))
        self.assertEqual(batch[1]["if_version"], 7)
        self.assertEqual(json.loads(Path(batch[1]["file_path"]).read_text()), {"next": {"Q": 13, "Y": 1, "X": 1}})

    def test_batch_writes_need_a_version(self):
        r = self.run_cli("allocate", "--meta", self.meta(), "--ask", self.write("d.json", decision()), "--out", self.dir / "o")
        self.assertEqual(r.returncode, 2)
        self.assertIn("if_version", r.stderr)

    def test_allocate_refuses_an_invalid_draft(self):
        r = self.run_cli("allocate", "--meta", self.meta(), "--meta-version", 1, "--ask", self.write("d.json", decision(links=[])), "--out", self.dir / "o")
        self.assertEqual(r.returncode, 1)
        self.assertFalse((self.dir / "o" / "batch.json").exists())

    def test_rule_keeps_words_verbatim(self):
        r = self.run_cli("rule", "--ask", self.write("q.json", decision()), "--version", 4, "--option", "b",
                         "--text", "drop it, we accept the risk", "--by", "Robin", "--out", self.dir / "o")
        self.assertEqual(r.returncode, 0, r.stderr)
        batch = json.loads((self.dir / "o" / "batch.json").read_text())
        upd = json.loads(Path(batch[0]["file_path"]).read_text())
        self.assertEqual(batch[0]["if_version"], 4)
        self.assertEqual(upd["ruling"]["text"], "drop it, we accept the risk")
        self.assertEqual((upd["state"], upd["ruling"]["via"], upd["ruling"]["at"]), ("answered", "chat", NOW))

    def test_rule_rejects_unknown_option(self):
        r = self.run_cli("rule", "--ask", self.write("q.json", decision()), "--version", 1, "--option", "c", "--text", "c", "--out", self.dir / "o")
        self.assertEqual(r.returncode, 1)

    def test_close_recorded_decision_needs_its_map_id(self):
        q = self.write("q.json", decision(state="answered", ruling=RULING))
        r = self.run_cli("close", "--ask", q, "--version", 2, "--state", "recorded", "--resolution", "Recorded.", "--out", self.dir / "o")
        self.assertEqual(r.returncode, 1)
        self.assertIn("recordedAs", r.stderr)
        r = self.run_cli("close", "--ask", q, "--version", 2, "--state", "recorded", "--resolution", "Recorded.", "--as", "Q12", "--out", self.dir / "o")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_close_refuses_an_item_already_closed(self):
        for state, extra in (("recorded", {"recordedAs": "Q12"}), ("dropped", {}), ("superseded", {"supersededBy": "Q13"})):
            with self.subTest(state):
                q = self.write(f"{state}.json", decision(state=state, ruling=RULING, resolution="Done.", **extra))
                r = self.run_cli("close", "--ask", q, "--version", 2, "--state", "dropped", "--resolution", "Again.", "--out", self.dir / "o")
                self.assertEqual(r.returncode, 1, r.stderr)
                self.assertFalse((self.dir / "o" / "batch.json").exists())

    def test_store_allocate_never_overwrites_an_existing_ask(self):
        s = self.dir / "store"
        self.run_cli("init", "--title", "T Horizon", "--workstream", "w", "--next-q", 5, "--store", s)
        draft = decision()
        del draft["id"]
        d = self.write("d.json", draft)
        stale = self.dir / "stale.json"
        stale.write_text((s / "meta" / "horizon.json").read_text())
        self.assertEqual(self.run_cli("allocate", "--meta", s / "meta" / "horizon.json", "--ask", d, "--store", s).returncode, 0)
        before = (s / "asks" / "Q5.json").read_text()
        r = self.run_cli("allocate", "--meta", stale, "--ask", d, "--store", s)
        self.assertEqual(r.returncode, 2, r.stdout)
        # next lagging behind an existing ask is refused too
        (s / "meta" / "horizon.json").write_text(stale.read_text())
        r = self.run_cli("allocate", "--meta", s / "meta" / "horizon.json", "--ask", d, "--store", s)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual((s / "asks" / "Q5.json").read_text(), before)

    def test_init_takes_per_workstream_prefixes(self):
        s = self.dir / "store"
        r = self.run_cli("init", "--title", "T Horizon", "--workstream", "w", "--prefix-do", "T", "--prefix-others", "W", "--next-y", 4, "--store", s)
        self.assertEqual(r.returncode, 0, r.stderr)
        meta = json.loads((s / "meta" / "horizon.json").read_text())
        self.assertEqual(meta["next"], {"Q": 1, "T": 4, "W": 1})
        y = {k: v for k, v in decision().items() if k not in ("id", "options", "recommendation")}
        y.update(lane="do", question="Merge #1")
        r = self.run_cli("allocate", "--meta", s / "meta" / "horizon.json", "--ask", self.write("y.json", y), "--store", s)
        self.assertIn("id: T4", r.stdout)
        self.assertEqual(self.run_cli("check", s).returncode, 0)

    def test_init_refuses_prefixes_that_collide_or_are_not_capitals(self):
        for name, flags in (("same prefix", ["--prefix-do", "Q"]), ("lower case", ["--prefix-others", "x"]), ("digits", ["--prefix-do", "Y2"])):
            with self.subTest(name):
                r = self.run_cli("init", "--title", "T Horizon", "--workstream", "w", *flags, "--store", self.dir / name)
                self.assertEqual(r.returncode, 1, r.stdout)
                self.assertFalse((self.dir / name / "meta" / "horizon.json").exists())

    def test_init_on_an_existing_store_leaves_its_meta_alone(self):
        s = self.dir / "store"
        self.assertEqual(self.run_cli("init", "--title", "T Horizon", "--workstream", "w", "--next-q", 5, "--tracker", "https://example.com/t", "--store", s).returncode, 0)
        before = (s / "meta" / "horizon.json").read_text()
        r = self.run_cli("init", "--title", "T Horizon", "--workstream", "w", "--store", s)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("already exists", r.stderr)
        self.assertEqual((s / "meta" / "horizon.json").read_text(), before)

    def test_check_refuses_a_hand_edited_prefix_that_is_not_capitals(self):
        for name, v in (("lower case", "x"), ("digits first", "2Y"), ("empty", "")):
            with self.subTest(name):
                s = self.dir / name
                self.write(f"{name}/meta/horizon.json", {"title": "T", "prefixes": {"decide": "Q", "do": "Y", "others": v}, "next": {"Q": 1, "Y": 1, "X": 1}})
                r = self.run_cli("check", s)
                self.assertEqual(r.returncode, 1, r.stdout)
                self.assertIn("meta.prefixes.others", r.stdout)

    def test_store_rule_and_close_refuse_a_stale_copy(self):
        s = self.dir / "store"
        self.run_cli("init", "--title", "T Horizon", "--workstream", "w", "--next-q", 5, "--store", s)
        draft = decision()
        del draft["id"]
        self.run_cli("allocate", "--meta", s / "meta" / "horizon.json", "--ask", self.write("d.json", draft), "--store", s)
        live = s / "asks" / "Q5.json"
        stale = self.dir / "stale.json"
        stale.write_text(live.read_text())
        self.assertEqual(self.run_cli("rule", "--ask", live, "--text", "keep", "--option", "a", "--store", s).returncode, 0)
        before = live.read_text()
        r = self.run_cli("rule", "--ask", stale, "--text", "drop", "--option", "b", "--store", s)
        self.assertEqual(r.returncode, 2, r.stdout)
        r = self.run_cli("close", "--ask", stale, "--state", "dropped", "--resolution", "Not needed.", "--store", s)
        self.assertEqual(r.returncode, 2, r.stdout)
        self.assertEqual(live.read_text(), before)

    def test_events_on_one_item_in_one_second_each_keep_a_log_line(self):
        s = self.dir / "store"
        self.run_cli("init", "--title", "T Horizon", "--workstream", "w", "--next-q", 5, "--store", s)
        draft = decision()
        del draft["id"]
        self.run_cli("allocate", "--meta", s / "meta" / "horizon.json", "--ask", self.write("d.json", draft), "--store", s)
        live = s / "asks" / "Q5.json"
        self.run_cli("rule", "--ask", live, "--text", "keep", "--option", "a", "--store", s)
        r = self.run_cli("close", "--ask", live, "--state", "recorded", "--as", "Q5", "--resolution", "Recorded.", "--store", s)
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = [json.loads(p.read_text())["text"] for p in sorted((s / "log").iterdir()) if "-q5-" in p.name]
        self.assertEqual(len(lines), 3, lines)
        self.assertTrue(any(t.startswith("Raised") for t in lines) and any(t.startswith("Answered") for t in lines) and any(t.startswith("Recorded") for t in lines))

    def test_rule_and_close_accept_a_custom_prefix_without_meta(self):
        q = self.write("q.json", decision(id="D7"))
        r = self.run_cli("rule", "--ask", q, "--version", 1, "--text", "keep", "--option", "a", "--out", self.dir / "o")
        self.assertEqual(r.returncode, 0, r.stderr)
        y = self.write("y.json", decision(id="T3", lane="do"))
        r = self.run_cli("close", "--ask", y, "--version", 1, "--state", "dropped", "--resolution", "Not needed.", "--out", self.dir / "o2")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_local_store_end_to_end(self):
        s = self.dir / "store"
        self.assertEqual(self.run_cli("init", "--title", "T Horizon", "--workstream", "w", "--next-q", 5, "--store", s).returncode, 0)
        draft = decision()
        del draft["id"]
        r = self.run_cli("allocate", "--meta", s / "meta" / "horizon.json", "--ask", self.write("d.json", draft), "--store", s)
        self.assertEqual(r.returncode, 0, r.stderr)
        y = {k: v for k, v in decision().items() if k not in ("id", "options", "recommendation")}
        y.update(lane="do", question="Merge #1")
        self.assertEqual(self.run_cli("allocate", "--meta", s / "meta" / "horizon.json", "--ask", self.write("y.json", y), "--store", s).returncode, 0)
        self.assertEqual(self.run_cli("rule", "--ask", s / "asks" / "Q5.json", "--text", "keep", "--option", "a", "--store", s).returncode, 0)
        self.assertEqual(json.loads((s / "meta" / "horizon.json").read_text())["next"], {"Q": 6, "Y": 2, "X": 1})
        r = self.run_cli("check", s)
        self.assertEqual(r.returncode, 0, r.stdout)
        out = self.run_cli("footer", s, "--url", "https://claude.ai/artifact/abc").stdout
        self.assertIn("[Q5](https://claude.ai/artifact/abc#Q5) decide: Keep the gate? (answered, waiting to be recorded)", out)
        self.assertIn("[Y1](https://claude.ai/artifact/abc#Y1) do: Merge #1", out)
        self.assertIn("1 open", out)
        logs = sorted((s / "log").iterdir())
        self.assertTrue(all(p.stem.startswith("2026-12-13-120000-") for p in logs), logs)


class PageAndProfileTest(Base):
    def test_page_fills_and_escapes_title(self):
        r = self.run_cli("page", "--title", "A & B Horizon", "--out", self.dir / "p.html")
        self.assertEqual(r.returncode, 0, r.stderr)
        html = (self.dir / "p.html").read_text()
        self.assertIn("<title>A &amp; B Horizon</title>", html)
        self.assertNotIn("{{", html)
        self.assertIn('"write": "admin"', r.stdout)

    def test_profile_from_config_dir(self):
        for cfg, want in (("/u/.claude-justgames", "profile: justgames"), ("/u/.claude-forestrie", "profile: forestrie")):
            with self.subTest(cfg):
                out = self.run_cli("profile", env={"CLAUDE_CONFIG_DIR": cfg}).stdout
                self.assertIn(want, out)
                self.assertIn(f"profile-{want.split(': ')[1]}.md", out)


if __name__ == "__main__":
    unittest.main()
