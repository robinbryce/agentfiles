import json
import os

from wif import commands, scan, show
from wif.commands import WifError
from wif.ledger import Stream
from .base import WifCase


class ParkedTests(WifCase):
    def setUp(self):
        super().setUp()
        self.c = self.container("task-1")
        self.cd(self.c)
        self.capture(commands.adopt, [".", "-g", "g"])

    def sfile(self, sid="task-1"):
        return self.ledger / "streams" / f"{sid}.md"

    def stream(self):
        return Stream.load(self.sfile())

    # ---- mark --backing / --handoff-file
    def test_backing_set_and_validated(self):
        self.capture(commands.mark, ["--backing", "park:/lot/record"])
        self.assertEqual(self.stream().get("backing"), "park:/lot/record")
        for bad in ("park:relative/x", "bogus:/x", "park", "herdr:"):
            with self.assertRaises(WifError):
                commands.mark(["--backing", bad])
        self.assertEqual(self.stream().get("backing"), "park:/lot/record")

    def test_handoff_file_replaces_section(self):
        f = self.base / "handoff.md"
        f.write_text("line one\nline two\n\n\n")
        self.capture(commands.mark, ["--handoff-file", str(f)])
        self.assertEqual(self.stream().section("Handoff"), ["line one", "line two"])
        f.write_text("only\n")
        self.capture(commands.mark, ["--handoff-file", str(f)])
        self.assertEqual(self.stream().section("Handoff"), ["only"])
        with self.assertRaises(WifError):
            commands.mark(["--handoff-file", str(self.base / "missing.md")])

    # ---- restore
    def snapshot(self, sid="task-9"):
        snap = self.base / "snap.md"
        snap.write_text(f'---\nid: "{sid}"\nscope: "justgames"\nstatus: "parked"\nbacking: "park:/lot/x"\n---\n\n## Notes\n- hello\n')
        return snap

    def test_restore_fresh_then_refuses_live(self):
        snap = self.snapshot()
        rc, out, _ = self.capture(commands.restore, [str(snap)])
        self.assertIn("restored task-9", out)
        self.assertEqual(Stream.load(self.sfile("task-9")).get("status"), "parked")
        with self.assertRaises(WifError):
            commands.restore([str(snap), "--force"])      # live: never overwritten

    def test_restore_archived_needs_force(self):
        snap = self.snapshot()
        arch = self.ledger / "archive"
        arch.mkdir(parents=True, exist_ok=True)
        (arch / "task-9.md").write_text('---\nid: "task-9"\nstatus: "closed"\n---\n')
        with self.assertRaises(WifError):
            commands.restore([str(snap)])
        self.assertTrue((arch / "task-9.md").exists())
        self.capture(commands.restore, [str(snap), "--force"])
        self.assertFalse((arch / "task-9.md").exists())
        self.assertEqual(Stream.load(self.sfile("task-9")).get("status"), "parked")

    def test_restore_bad_snapshot(self):
        bad = self.base / "bad.md"
        bad.write_text("no frontmatter\n")
        with self.assertRaises(WifError):
            commands.restore([str(bad)])

    # ---- canvas
    def test_canvas_add_update_list(self):
        self.capture(commands.canvas, ["horizon", "https://claude.ai/a/1", "Horizon"])
        self.capture(commands.canvas, ["decision-map", "https://claude.ai/a/2", "Map"])
        self.capture(commands.canvas, ["horizon", "https://claude.ai/a/1", "Horizon v2"])
        rc, out, _ = self.capture(commands.canvas, ["--list", "--json"])
        self.assertEqual(json.loads(out), [
            {"kind": "horizon", "title": "Horizon v2", "url": "https://claude.ai/a/1"},
            {"kind": "decision-map", "title": "Map", "url": "https://claude.ai/a/2"}])
        rc, out, _ = self.capture(commands.canvas, ["--list"])
        self.assertIn("decision-map | Map | https://claude.ai/a/2", out)
        self.assertIn("- horizon | Horizon v2 | https://claude.ai/a/1", self.sfile().read_text())

    def test_canvas_validates_and_targets_stream(self):
        with self.assertRaises(WifError):
            commands.canvas(["horizon", "http://x/y", "t"])
        with self.assertRaises(WifError):
            commands.canvas(["horizon"])
        os.chdir(self.root)
        self.capture(commands.canvas, ["brief", "https://claude.ai/a/3", "--stream", "task-1"])
        rc, out, _ = self.capture(commands.canvas, ["--list", "--stream", "task-1", "--json"])
        self.assertEqual(json.loads(out)[0]["title"], "brief")

    # ---- scan / show / mark --stream on parked
    def tear_down_container(self):
        import shutil
        os.chdir(self.root)          # plain chdir: the setUp context restores the original cwd
        shutil.rmtree(self.c)

    def park(self):
        self.capture(commands.mark, ["-s", "parked", "--backing", "park:/lot/rec"])
        self.tear_down_container()

    def test_scan_parked_park_backing_not_orphan(self):
        self.park()
        idx = scan.build_index(__import__("wif.paths", fromlist=["x"]).resolve(None, "justgames"), False, False)
        self.assertNotIn("task-1", idx["orphan_streams"])

    def test_scan_parked_with_herdr_backing_still_orphan(self):
        self.capture(commands.mark, ["-s", "parked"])
        self.tear_down_container()
        idx = scan.build_index(__import__("wif.paths", fromlist=["x"]).resolve(None, "justgames"), False, False)
        self.assertIn("task-1", idx["orphan_streams"])

    def test_ls_reports_parked_and_mark_stream_works(self):
        self.park()
        self.capture(scan.main, [])
        rc, out, _ = self.capture(show.ls, ["--json"])
        row = [r for r in json.loads(out) if r["id"] == "task-1"][0]
        self.assertEqual(row["backing"], "parked")
        self.capture(commands.mark, ["--stream", "task-1", "-n", "unpark me"])
        self.assertEqual(self.stream().get("next"), "unpark me")
