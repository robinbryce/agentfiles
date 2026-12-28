"""D-19: docs outside the container that only this machine has are captured
into the record's external/ (record, attach), previewed by inventory and
restored by unpark without overwriting."""
import hashlib
import json
import os
import unittest
from pathlib import Path
from unittest import mock

from park import external
from park.util import sections, split_frontmatter
from .base import ParkCase

C = "eng-19-ext"


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


class RefsTests(unittest.TestCase):
    """Reference extraction, pure (no git, no files)."""

    def test_suffixes_are_stripped(self):
        for tok, want in (("/h/a.md:12", "/h/a.md"), ("/h/a.md:12:3", "/h/a.md"), ("/h/a.md:L3-L9", "/h/a.md"),
                          ("/h/a.md#sec", "/h/a.md"), ("/h/a.md?x=1", "/h/a.md"), ("/h/a.md).", "/h/a.md"),
                          ("/h/a.md`,", "/h/a.md"), ('/h/a.md"', "/h/a.md"), ("#only", "")):
            with self.subTest(tok=tok):
                self.assertEqual(external.strip_suffixes(tok), want)

    @mock.patch.dict(os.environ, {"HOME": "/h"})
    def test_refs_plain_tilde_links_and_urls(self):
        home = Path("/h")
        text = ("see /h/docs/a.md:12 and `~/notes/b.md`, also [c](/elsewhere/c.md#top) and [d](../d.md)\n"
                "not /outside/e.md (not under a root), not https://example.com/h/docs/f.md, not file:///h/g.md\n"
                "globs ~/x/*.md and templates ~/Dev/<repo>/y.md are ignored; [m](mailto:a@b) too\n")
        got = external.refs(text, Path("/h/base/dir"), [home])
        self.assertEqual(got, [Path("/h/docs/a.md"), Path("/h/notes/b.md"), Path("/elsewhere/c.md"),
                               Path("/h/base/d.md")])
        # no base: a relative link is not resolved
        self.assertNotIn(Path("/h/base/d.md"), external.refs(text, None, [home]))

    def test_docs_body_keeps_model_lines_and_replaces_auto_lines(self):
        model = ("- docs/plans/x.md\n- Captured (local-only): `~/old.md` → [external/~/old.md](external/~/old.md)\n"
                 "- External docs (3 captured, 1 pushed): [external/INDEX.md](external/INDEX.md)\n"
                 "- Pushed: branch x (a model line, kept)")
        self.assertEqual(external.docs_body(model, ["- Pushed: `~/p.md` → https://x"]),
                         "- docs/plans/x.md\n- Pushed: branch x (a model line, kept)\n- Pushed: `~/p.md` → https://x")
        self.assertEqual(external.docs_body("- none listed", []), "- none listed")
        self.assertEqual(external.docs_body("", ["- a"]), "- a")

    def test_replace_section_only_touches_docs(self):
        text = "---\na: \"b\"\n---\n\n## Canvases\n\nc\n\n## Docs\n\nold\n\n## Dead ends\n\nd\n"
        new = external.replace_section(text, "Docs", "new 1\nnew 2")
        self.assertEqual(new, "---\na: \"b\"\n---\n\n## Canvases\n\nc\n\n## Docs\n\nnew 1\nnew 2\n\n## Dead ends\n\nd\n")


class ExternalMixin:
    """Helpers for ParkCase tests (a mixin, so the harness guard sees only classes with tests)."""

    def ext_stream(self, c=C, body="", **extra_fm):
        p = self.cfg / "wif" / "justgames" / "streams" / f"{c}.md"
        p.parent.mkdir(parents=True, exist_ok=True)
        fm = dict({"id": c, "scope": "justgames", "status": "active", "issue": "ENG-19"}, **extra_fm)
        p.write_text("---\n" + "".join(f'{k}: "{v}"\n' for k, v in fm.items()) + "---\n"
                     f"## Now\ngoal: g\n## Handoff\n{body}")
        return p

    def sibling(self, name="sibling-docs", files=None) -> Path:
        return self.main_repo(name, files or {"README.md": "readme\n", ".gitignore": "notes/\n*.log\n"})

    def put(self, path: Path, text="doc\n") -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def preserved(self, c=C, root_docs=None):
        wt = self.worktree(c, "repo-a")
        for name, text in (root_docs or {}).items():
            self.put(self.cdir(c) / name, text)
        rc, out, err = self.park("preserve", c)
        self.assertEqual(rc, 0, out + err)
        return wt

    def record_ok(self, c=C, resume=None):
        rc, out, err = self.park("record", c, "--resume", resume or self.resume())
        self.assertEqual(rc, 0, out + err)
        return out

    def docs(self, c=C) -> str:
        _, body = split_frontmatter((self.record(c) / "AGENTS.md").read_text())
        return sections(body)["Docs"]

    def ext(self, c=C) -> dict:
        m = self.manifest(c)
        return {e["original"]: e for e in m.get("external", [])} | {e["original"]: e for e in m.get("external_refs", [])}

    def only_record_committed(self, c=C, conventions=False):
        changed = self.git(self.ctx, "show", "--name-only", "--format=", "HEAD").splitlines()
        if conventions:                                    # the first record also writes parking-lot/AGENTS.md
            self.assertIn("parking-lot/AGENTS.md", changed)
            changed.remove("parking-lot/AGENTS.md")
        self.assertTrue(changed and all(p.startswith(f"parking-lot/{c}/") for p in changed), changed)
        self.assertEqual(self.git(self.ctx, "rev-parse", "HEAD"), self.git(self.ctx_origin, "rev-parse", "main"))


class RecordExternalTests(ExternalMixin, ParkCase):
    def test_stream_handoff_doc_untracked_in_sibling_repo_is_captured(self):
        sib = self.sibling()
        status = self.put(sib / "status" / "status-1.md", "status one\n")
        self.ext_stream(body=f"read {status} first\n", handoff_doc=str(status))
        self.preserved()
        out = self.record_ok()
        rp = "external/sibling-docs/status/status-1.md"
        self.assertEqual((self.record(C) / rp).read_text(), "status one\n")
        self.assertEqual(self.manifest(C)["external"], [{"original": str(status), "record_path": rp,
                                                         "state": "local-only", "repo": str(sib),
                                                         "sha256": sha(status)}])
        self.assertEqual(self.manifest(C)["external_refs"], [])
        docs = self.docs()
        self.assertIn("- docs/plans/x.md", docs)                           # the model's lines stay
        self.assertIn(f"- Captured (local-only): `{status}` → [{rp}]({rp})", docs)
        self.assertTrue(status.is_file())                                  # source untouched
        self.assertIn("?? status/", self.git(sib, "status", "--porcelain"))
        self.assertIn("1 captured", out)
        self.assertIn("untracked", out)
        self.only_record_committed(conventions=True)

    def test_tracked_and_pushed_file_gets_a_permalink_only(self):
        sib = self.sibling(files={"README.md": "r\n", "docs/pushed.md": "pushed\n"})
        bare = self.git(sib, "config", "--get", "remote.origin.url")
        self.git(sib, "remote", "set-url", "origin", "git@github.com:org/sibling-docs.git")
        self.git(sib, "config", f"url.{bare}.insteadOf", "git@github.com:org/sibling-docs.git")   # fetch stays local
        commit = self.git(sib, "log", "-1", "--format=%H", "--", "docs/pushed.md")
        doc = sib / "docs" / "pushed.md"
        self.ext_stream(body=f"plan: {doc}\n")
        self.preserved()
        out = self.record_ok()
        link = f"https://github.com/org/sibling-docs/blob/{commit}/docs/pushed.md"
        self.assertFalse((self.record(C) / "external").exists())
        self.assertEqual(self.manifest(C)["external"], [])
        self.assertEqual(self.manifest(C)["external_refs"], [{"original": str(doc), "state": "pushed", "permalink": link}])
        self.assertIn(f"- Pushed: `{doc}` → {link}", self.docs())
        self.assertIn(link, out)

    def test_unpushed_ignored_and_modified_files_are_captured(self):
        sib = self.sibling()
        unpushed = self.put(sib / "docs" / "unpushed.md", "local commit\n")
        self.git(sib, "add", "docs/unpushed.md"); self.git(sib, "commit", "-qm", "local only")
        ignored = self.put(sib / "notes" / "ign.md", "ignored\n")
        (sib / "README.md").write_text("edited\n")
        self.ext_stream(body=f"- {unpushed}\n- {ignored}\n- {sib / 'README.md'}\n")
        self.preserved()
        out = self.record_ok()
        e = self.ext()
        for p, rel in ((unpushed, "docs/unpushed.md"), (ignored, "notes/ign.md"), (sib / "README.md", "README.md")):
            with self.subTest(p=rel):
                self.assertEqual(e[str(p)]["record_path"], f"external/sibling-docs/{rel}")
                self.assertEqual(e[str(p)]["state"], "local-only")
                self.assertEqual((self.record(C) / e[str(p)]["record_path"]).read_text(), p.read_text())
        self.assertIn("not pushed", out)
        self.assertIn("ignored", out)
        self.assertIn("modified", out)

    def test_non_repo_file_under_home_goes_to_external_tilde(self):
        plan = self.put(self.home / "notes" / "plan.md", "home plan\n")
        self.ext_stream(body="see ~/notes/plan.md\n")
        self.preserved()
        self.record_ok()
        self.assertEqual(self.ext()["~/notes/plan.md"], {"original": "~/notes/plan.md",
                                                         "record_path": "external/~/notes/plan.md",
                                                         "state": "local-only", "repo": None, "sha256": sha(plan)})
        self.assertEqual((self.record(C) / "external/~/notes/plan.md").read_text(), "home plan\n")
        self.assertIn("[external/~/notes/plan.md](external/~/notes/plan.md)", self.docs())

    def test_deny_listed_reference_is_not_copied_and_warned(self):
        self.put(self.home / "proj" / ".env.local", "X=1\n")
        self.put(self.home / "proj" / "creds" / "token.md", "t\n")
        self.ext_stream(body="env ~/proj/.env.local and ~/proj/creds/token.md\n")
        self.preserved()
        out = self.record_ok()
        self.assertFalse((self.record(C) / "external").exists())
        self.assertEqual(self.manifest(C)["external"], [])
        self.assertIn("WARNING   ~/proj/.env.local: deny-listed", out)
        self.assertIn("WARNING   ~/proj/creds/token.md: deny-listed", out)

    def test_over_1mb_and_binary_are_skipped(self):
        self.put(self.home / "big.md", "x" * (1024 * 1024 + 1))
        (self.home / "img.png").write_bytes(b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR")
        self.ext_stream(body="~/big.md and ~/img.png\n")
        self.preserved()
        out = self.record_ok()
        self.assertEqual(self.manifest(C)["external"], [])
        self.assertIn("~/big.md: over 1 MB", out)
        self.assertIn("~/img.png: binary", out)

    def test_follows_two_levels_and_survives_a_cycle(self):
        self.put(self.home / "a.md", "next ~/b.md and myself ~/a.md\n")
        self.put(self.home / "b.md", "next [c](c.md), back to ~/a.md\n")      # relative: resolved beside b.md
        self.put(self.home / "c.md", "too deep\n")
        self.ext_stream(body="start at ~/a.md\n")
        self.preserved()
        self.record_ok()
        e = self.ext()
        self.assertEqual(sorted(e), ["~/a.md", "~/b.md"])
        self.assertFalse((self.record(C) / "external/~/c.md").exists())

    def test_relative_link_in_container_doc_resolves_against_the_container_dir(self):
        sib = self.sibling()
        rel = self.put(sib / "status" / "rel.md", "relative\n")
        self.ext_stream()
        self.preserved(root_docs={"kickoff.md": "[status](../../sibling-docs/status/rel.md)\n"})
        self.assertTrue((self.record(C) / "container/kickoff.md").is_file())
        self.record_ok()
        self.assertEqual(self.ext()[str(rel)]["record_path"], "external/sibling-docs/status/rel.md")

    def test_line_and_anchor_suffixes_are_stripped(self):
        a = self.put(self.home / "s" / "a.md")
        b = self.put(self.home / "s" / "b.md")
        c = self.put(self.home / "s" / "c.md")
        self.ext_stream(body=f"at {a}:12, see [b]({b}#section) and `{c}:L3-L9`\n")
        self.preserved()
        self.record_ok()
        self.assertEqual(sorted(self.ext()), ["~/s/a.md", "~/s/b.md", "~/s/c.md"])

    def test_urls_are_ignored(self):
        p = self.put(self.home / "u" / "u.md")
        self.ext_stream(body=f"file://{p} and https://example.com{p} and [x](https://example.com/{p.name})\n")
        self.preserved()
        out = self.record_ok()
        self.assertEqual(self.ext(), {})
        self.assertIn("none referenced", out)

    def test_rerecord_is_idempotent(self):
        p = self.put(self.home / "n" / "keep.md", "keep\n")
        self.ext_stream(body="~/n/keep.md\n")
        self.preserved()
        self.record_ok()
        dst = self.record(C) / "external/~/n/keep.md"
        os.utime(dst, (1_000_000, 1_000_000))                  # a rewrite would change this
        first = self.manifest(C)["external"]
        out = self.record_ok()
        self.assertEqual(dst.stat().st_mtime, 1_000_000)
        self.assertEqual(self.manifest(C)["external"], first)
        self.assertEqual(self.docs().count("~/n/keep.md` →"), 1)
        self.assertIn("unchanged", out)
        p.write_text("keep v2\n")                              # a changed source is re-copied
        self.record_ok()
        self.assertEqual(dst.read_text(), "keep v2\n")
        self.assertEqual(self.manifest(C)["external"][0]["sha256"], sha(p))

    def test_docs_overflow_goes_to_external_index(self):
        self.ext_stream()
        self.preserved()
        self.record_ok()
        n0 = len((self.record(C) / "AGENTS.md").read_text().splitlines())
        names = [f"~/many/doc-{i:02d}.md" for i in range(12)]
        for nm in names:
            self.put(self.home / nm[2:])
        self.ext_stream(body="\n".join(names) + "\n")
        resume = self.resume(extra_lines=200 - n0 - 5)          # fits alone; 12 auto lines would not
        self.record_ok(resume=resume)
        text = (self.record(C) / "AGENTS.md").read_text()
        self.assertLessEqual(len(text.splitlines()), 200)
        docs = self.docs()
        self.assertIn("- External docs (12 captured, 0 pushed): [external/INDEX.md](external/INDEX.md)", docs)
        self.assertNotIn("Captured (local-only)", docs)
        index = (self.record(C) / "external/INDEX.md").read_text()
        for nm in names:
            self.assertIn(f"`{nm}` → [external/{nm}]({nm})", index)
        self.assertEqual(len(self.manifest(C)["external"]), 12)

    def test_secret_in_an_external_doc_blocks_the_commit(self):
        self.put(self.home / "leak.md", "LEAKED-SECRET-TOKEN\n")
        self.ext_stream(body="~/leak.md\n")
        self.preserved()
        rc, out, err = self.park("record", C, "--resume", self.resume())
        self.assertEqual(rc, 4, out + err)
        self.assertFalse((self.record(C) / "external/~/leak.md").exists())      # the copy is undone
        self.assertNotIn("external", self.manifest(C))
        self.assertEqual(self.git(self.ctx, "log", "--oneline").count("\n"), 0)


class ExternalSafetyTests(ExternalMixin, ParkCase):
    def test_branch_deleted_on_origin_is_not_trusted_as_pushed(self):
        sib = self.sibling()
        bare = self.git(sib, "config", "--get", "remote.origin.url")
        self.git(sib, "checkout", "-q", "-b", "topic")
        doc = self.put(sib / "docs" / "topic.md", "topic notes\n")
        self.git(sib, "add", "docs/topic.md")
        self.git(sib, "commit", "-q", "-m", "topic doc")
        self.git(sib, "push", "-q", "origin", "topic")
        self.git(bare, "branch", "-D", "topic")            # deleted on origin; origin/topic still local
        self.ext_stream(body=f"see {doc}\n")
        self.preserved()
        self.record_ok()
        e = self.ext()
        key = next(k for k in e if k.endswith("docs/topic.md"))
        self.assertEqual(e[key]["state"], "local-only")
        self.assertTrue((self.record(C) / e[key]["record_path"]).is_file())

    def test_unreachable_origin_means_copy(self):
        sib = self.sibling(files={"README.md": "r\n", "docs/pushed.md": "pushed\n"})
        self.git(sib, "remote", "set-url", "origin", str(self.base / "no-such-origin.git"))
        doc = sib / "docs" / "pushed.md"
        self.ext_stream(body=f"plan: {doc}\n")
        self.preserved()
        out = self.record_ok()
        e = self.ext()
        key = next(k for k in e if k.endswith("docs/pushed.md"))
        self.assertEqual(e[key]["state"], "local-only")
        self.assertIn("origin not reachable", out)

    def test_agent_config_dir_only_yields_memory_notes(self):
        note = self.put(self.cfg / "projects" / "-x" / "memory" / "topic.md", "memory note\n")
        settings = self.put(self.cfg / "settings.json", '{"env": {"TOKEN": "x"}}\n')
        user_cfg = self.put(self.home / ".config" / "tool" / "notes.md", "user config\n")
        self.ext_stream(body=f"bridge: {note}\nsee {settings} and {user_cfg}\n")
        self.preserved()
        self.record_ok()
        e = self.ext()
        self.assertIn("~/.claude-justgames/projects/-x/memory/topic.md", e)
        self.assertFalse(any("settings.json" in k or ".config" in k for k in e), e)
        self.assertFalse((self.record(C) / "external/~/.claude-justgames/settings.json").exists())

    def test_credential_stores_and_mcp_json_are_never_copied(self):
        ssh = self.put(self.home / ".ssh" / "config", "Host x\n")
        mcp = self.put(self.home / "proj" / ".mcp.json", '{"headers": {}}\n')
        self.ext_stream(body=f"see {ssh} and {mcp}\n")
        self.preserved()
        out = self.record_ok()
        self.assertFalse(any(".ssh" in k or ".mcp.json" in k for k in self.ext()))
        self.assertFalse((self.record(C) / "external").exists() and
                         any(".ssh" in str(x) or ".mcp.json" in str(x) for x in (self.record(C) / "external").rglob("*")))
        self.assertIn("deny-listed", out)

    def test_conventions_rewritten_only_when_marked(self):
        self.ext_stream()
        self.preserved()
        self.record_ok()
        conv = self.ctx / "parking-lot" / "AGENTS.md"
        current = conv.read_text()
        self.assertIn("<!-- managed by park", current)
        conv.write_text("# Parking lot\n\n<!-- managed by park: old -->\nold text\n")
        self.git(self.ctx, "commit", "-q", "-am", "old conventions")
        self.git(self.ctx, "push", "-q", "origin", "HEAD:main")
        extra = self.put(self.home / "later" / "a.md")
        rc, out, err = self.park("attach", C, str(extra))
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(conv.read_text(), current)          # refreshed and committed with the record
        self.only_record_committed(conventions=True)
        conv.write_text("# My own parking notes\n")         # no marker: Robin's file, left alone
        self.git(self.ctx, "commit", "-q", "-am", "hand-written")
        self.git(self.ctx, "push", "-q", "origin", "HEAD:main")
        rc, out, err = self.park("attach", C, str(self.put(self.home / "later" / "b.md")))
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(conv.read_text(), "# My own parking notes\n")


class InventoryExternalTests(ExternalMixin, ParkCase):
    def test_inventory_lists_external_docs_without_copying(self):
        sib = self.sibling(files={"README.md": "r\n", "docs/pushed.md": "p\n"})
        untracked = self.put(sib / "status" / "s.md")
        rel = self.put(sib / "status" / "rel.md")
        self.worktree(C, "repo-a")
        self.ext_stream(body=f"{untracked}\n{sib / 'docs/pushed.md'}\n~/missing.md\n")
        self.put(self.cdir(C) / "kickoff.md", "[r](../../sibling-docs/status/rel.md)\n")
        rc, out, err = self.park("inventory", C, "--json")
        self.assertEqual(rc, 0, err)
        docs = {x["path"]: x for x in json.loads(out)["external_docs"]}
        self.assertEqual(docs[str(untracked)], {"path": str(untracked), "state": "local-only", "reason": "untracked"})
        self.assertEqual(docs[str(rel)]["state"], "local-only")
        self.assertEqual(docs[str(sib / "docs/pushed.md")]["state"], "pushed")
        self.assertEqual(len(docs), 3)                                       # missing files do not count
        self.assertFalse(self.record(C).exists())
        rc, text, _ = self.park("inventory", C)
        self.assertIn(f"external doc local-only: {untracked} (untracked)", text)


class AttachAndUnparkTests(ExternalMixin, ParkCase):
    def cycle(self, body=""):
        self.ext_stream(body=body)
        self.preserved()
        self.record_ok()
        rc, out, err = self.park("close", C)
        self.assertEqual(rc, 0, out + err)
        self.assertFalse(self.cdir(C).exists())

    def test_attach_after_close_commits_only_the_record_and_pushes(self):
        self.cycle()
        extra = self.put(self.home / "later" / "extra.md", "see ~/later/deeper.md\n")
        self.put(self.home / "later" / "deeper.md", "and ~/later/deepest.md\n")
        self.put(self.home / "later" / "deepest.md")
        sib = self.sibling(files={"README.md": "r\n", "docs/pushed.md": "p\n"})
        (self.ctx / "notes.md").write_text("unrelated dirty edit\n")
        (self.ctx / "scratch.txt").write_text("unrelated untracked\n")
        rc, out, err = self.park("attach", C, str(extra), str(sib / "docs/pushed.md"))
        self.assertEqual(rc, 0, out + err)
        e = self.ext()
        self.assertEqual(sorted(e), sorted(["~/later/extra.md", "~/later/deeper.md", str(sib / "docs/pushed.md")]))
        self.assertEqual(e[str(sib / "docs/pushed.md")]["state"], "pushed")
        self.assertTrue((self.record(C) / "external/~/later/deeper.md").is_file())
        self.assertFalse((self.record(C) / "external/~/later/deepest.md").exists())   # --depth 1
        docs = self.docs()
        self.assertIn("- docs/plans/x.md", docs)
        self.assertIn("- Captured (local-only): `~/later/extra.md` → [external/~/later/extra.md]", docs)
        self.assertIn(f"- Pushed: `{sib / 'docs/pushed.md'}` → org/sibling-docs@", docs)
        self.only_record_committed()
        self.assertEqual(self.git(self.ctx, "log", "-1", "--format=%s"), f"park({C}): attach external docs [ENG-19]")
        st = self.git(self.ctx, "status", "--porcelain")
        self.assertRegex(st, r"(^|\n) ?M notes\.md")
        self.assertIn("?? scratch.txt", st)
        rc, out, err = self.park("attach", C, str(extra))                  # nothing new: no commit
        self.assertEqual(rc, 0, out + err)
        self.assertIn("changed nothing", out)

    def test_attach_to_an_archived_record(self):
        self.cycle()
        (self.ctx / "parking-lot/archive").mkdir()
        self.git(self.ctx, "mv", f"parking-lot/{C}", f"parking-lot/archive/{C}")
        self.git(self.ctx, "commit", "-qm", "archive")
        self.git(self.ctx, "push", "-q", "origin", "main")
        doc = self.put(self.home / "late.md", "late\n")
        rc, out, err = self.park("attach", C, str(doc), "--depth", "0")
        self.assertEqual(rc, 0, out + err)
        arch = self.ctx / "parking-lot/archive" / C
        self.assertEqual((arch / "external/~/late.md").read_text(), "late\n")
        self.assertEqual(json.loads((arch / "manifest.json").read_text())["external"][0]["original"], "~/late.md")
        changed = self.git(self.ctx, "show", "--name-only", "--format=", "HEAD").splitlines()
        self.assertTrue(changed and all(p.startswith(f"parking-lot/archive/{C}/") for p in changed), changed)
        self.assertEqual(self.git(self.ctx, "rev-parse", "HEAD"), self.git(self.ctx_origin, "rev-parse", "main"))

    def test_attach_refuses_deny_listed_and_missing_paths(self):
        self.cycle()
        env = self.put(self.home / "p" / ".env", "X=1\n")
        head = self.git(self.ctx, "rev-parse", "HEAD")
        rc, out, err = self.park("attach", C, str(env))
        self.assertEqual(rc, 4, out + err)
        rc, out, err = self.park("attach", C, str(self.home / "nope.md"))
        self.assertEqual(rc, 1, out + err)
        self.assertIn("not found", err)
        rc, out, err = self.park("attach", "eng-404-none", str(self.put(self.home / "x.md")))
        self.assertEqual(rc, 1, out + err)
        self.assertEqual(self.git(self.ctx, "rev-parse", "HEAD"), head)

    def test_unpark_restores_missing_skips_identical_and_reports_differing(self):
        a = self.put(self.home / "n" / "a.md", "a parked\n")
        b = self.put(self.home / "n" / "b.md", "b parked\n")
        same = self.put(self.home / "n" / "same.md", "same\n")
        self.cycle(body="~/n/a.md ~/n/b.md ~/n/same.md\n")
        a.unlink()
        (self.home / "n" / "b.md").write_text("b edited since\n")
        rc, out, err = self.park("unpark", C, "--dry-run")
        self.assertEqual(rc, 0, out + err)
        self.assertIn("would restore ~/n/a.md", out)
        self.assertFalse(a.exists())
        rc, out, err = self.park("unpark", C)
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(a.read_text(), "a parked\n")
        self.assertEqual(b.read_text(), "b edited since\n")                     # never overwritten
        self.assertEqual(same.read_text(), "same\n")
        self.assertIn("-- External docs (restored 1, skipped 1, conflicts 1)", out)
        self.assertIn("- restored ~/n/a.md", out)
        self.assertIn("- skipped ~/n/same.md (present, identical)", out)
        self.assertIn(f"- CONFLICT {b} differs from the record copy {self.record(C) / 'external/~/n/b.md'}", out)
