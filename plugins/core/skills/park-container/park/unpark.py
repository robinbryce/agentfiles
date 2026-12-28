"""`park unpark <c>`: re-create a parked container from its record (D-6, D-15,
A-4, A-7, A-8, A-13, A-25, A-27) and restore its external docs (D-19). Reads
manifest.json only, never markdown tables. Starts no agents. A marker (<container>/.park/unpark.json) makes a
partial unpark re-runnable; it is removed when the unpark completes."""
from __future__ import annotations
import json
import shutil
from pathlib import Path

from . import ctxrepo, external, inventory as inv_mod, proc
from .profile import Profile, ensure_context_repo
from .proc import ParkError
from .util import atomic_write, iso, now, render_frontmatter, sections, split_frontmatter
from .record import KEYS


def find_record(prof: Profile, c: str) -> tuple[Path | None, bool]:
    r, a = prof.record_dir(c), prof.archived_dir(c)
    if (r / "manifest.json").is_file():
        return r, False
    if (a / "manifest.json").is_file():
        return a, True
    return None, False


def _ref(repo: Path, ref: str) -> str | None:
    return proc.git_ok(repo, "rev-parse", "--verify", "-q", ref)


def _count(repo: Path, rng: str) -> int:
    v = proc.git_ok(repo, "rev-list", "--count", rng)
    return int(v) if v and v.isdigit() else 0


def ensure_branch(gitdir: Path, r: dict, live_pr: dict | None, notes: list[str], dry: bool) -> str | None:
    """Make local branch r['branch'] exist in gitdir (A-4, A-7, D-15). -> how, or None if it cannot."""
    b = r["branch"]
    if _ref(gitdir, f"refs/heads/{b}"):
        return "local branch present"
    if _ref(gitdir, f"refs/remotes/origin/{b}"):
        if not dry:
            proc.git_out(gitdir, "branch", "-q", "--track", b, f"refs/remotes/origin/{b}")
        return f"from origin/{b}"
    side = (r.get("park_commit") or {}).get("branch") or r.get("pushed_branch")
    if side and side != b and (dry or proc.git(gitdir, "fetch", "-q", "origin", side)[0] == 0):
        if not dry:
            if proc.git(gitdir, "cat-file", "-e", f"{r['head']}^{{commit}}")[0] == 0:
                proc.git_out(gitdir, "branch", "-q", b, r["head"])
            else:
                return None
        notes.append(f"origin/{b} is gone; recreated {b} at the parked head {r['head'][:9]} from {side}")
        return f"from side branch {side}"
    pr = live_pr or r.get("pr")
    if pr and pr.get("number"):
        if not dry:
            rc, o, e = proc.git(gitdir, "fetch", "-q", "origin", f"pull/{pr['number']}/head:{b}")
            if rc != 0:
                notes.append(f"could not fetch refs/pull/{pr['number']}/head: {(e or o).strip()}")
                return None
        notes.append(f"WARNING branch {b} was deleted on origin; restored from refs/pull/{pr['number']}/head "
                     f"(PR #{pr['number']} {(live_pr or {}).get('state') or pr.get('state')})")
        return f"from refs/pull/{pr['number']}/head"
    return None


def drift(gitdir: Path, r: dict, notes: list[str]) -> None:
    b = r["branch"]
    tip = _ref(gitdir, f"refs/heads/{b}")
    if tip and r.get("head") and tip != r["head"]:
        ahead = _count(gitdir, f"{r['head']}..{tip}")
        back = _count(gitdir, f"{tip}..{r['head']}")
        notes.append(f"{b} is at {tip[:9]}, parked at {r['head'][:9]} ({ahead} new commit(s) on origin"
                     + (f", {back} parked commit(s) not on it" if back else "") + ")")
    d = r.get("default_branch")
    if tip and d and _ref(gitdir, f"refs/remotes/origin/{d}"):
        behind = _count(gitdir, f"{tip}..refs/remotes/origin/{d}")
        if behind:
            notes.append(f"{b} is {behind} commit(s) behind origin/{d} (no rebase done)")


def plan_and_restore(prof: Profile, c: str, cdir: Path, m: dict, dry: bool, report: dict) -> list[str]:
    """Branches, extra worktrees and clones; -> repos for herdr-task (primaries first)."""
    scope = prof.scope_root
    prim: list[str] = []
    rest: list[str] = []
    for r in m["repos"]:
        notes: list[str] = []
        report[r["dir"]] = notes
        target = cdir / r["dir"]
        same_dir = r.get("kind") == "worktree" and r["dir"] == r["repo"]
        if target.exists():
            notes.append("already present (re-run)")
            if same_dir:
                (prim if r.get("primary") else rest).append(r["repo"])
            continue
        if r.get("kind") == "clone":
            restore_clone(r, target, notes, dry)
            continue
        main = scope / r["repo"]
        if not (main / ".git").exists():
            notes.append(f"SKIPPED: main checkout {main} is missing; clone it there and re-run unpark")
            continue
        if not dry:
            proc.git(main, "fetch", "-q", "--prune", "origin", timeout=600)
        live, err = (inv_mod.pr_view(main, r.get("remote_url"), r["pr"]["number"]) if r.get("pr") else (None, None))
        if err:
            notes.append(f"PR state unknown ({err})")
        state = (live or {}).get("state")
        if state == "MERGED":
            notes.append(f"PR #{r['pr']['number']} MERGED while parked: re-check the remaining work")
            if same_dir:
                notes.append(f"recreated fresh: herdr-task branches {c} from the default branch")
                prim.append(r["repo"])
            else:
                notes.append("skipped (extra worktree of a merged PR)")
            continue
        if state == "CLOSED":
            notes.append(f"WARNING PR #{r['pr']['number']} was CLOSED unmerged while parked")
        if not r.get("branch"):
            if not dry:
                proc.git_out(main, "worktree", "add", "-q", "--detach", str(target), r["head"])
            notes.append(f"detached worktree at {r['head'][:9]}")
            continue
        how = ensure_branch(main, r, live, notes, dry)
        if not how:
            notes.append(f"SKIPPED: branch {r['branch']} is gone from origin and no PR or side branch holds it")
            continue
        notes.append(f"branch {r['branch']} {how}")
        if not dry:
            drift(main, r, notes)
        if r.get("primary"):
            prim.append(r["repo"])                   # herdr-task attaches to the restored branch
            continue
        if not dry:
            proc.git_out(main, "worktree", "add", "-q", str(target), r["branch"])
        notes.append(f"worktree {r['dir']} added on {r['branch']}")
        if same_dir:
            rest.append(r["repo"])                   # herdr-task reuses the registered worktree
    return list(dict.fromkeys(prim + rest))


def restore_clone(r: dict, target: Path, notes: list[str], dry: bool) -> None:
    if dry:
        notes.append(f"would clone {r.get('remote_url')} and check out {r.get('branch') or r['head'][:9]}")
        return
    rc, o, e = proc.run(["git", "clone", "-q", r["remote_url"], str(target)], timeout=900)
    if rc != 0:
        notes.append(f"SKIPPED: clone failed: {(e or o).strip()}")
        return
    if not r.get("branch"):
        proc.git(target, "checkout", "-q", "--detach", r["head"])
        notes.append(f"cloned; detached at {r['head'][:9]}")
        return
    if _ref(target, f"refs/remotes/origin/{r['branch']}"):
        proc.git_out(target, "checkout", "-q", r["branch"])
        notes.append(f"cloned; on {r['branch']}")
        drift(target, r, notes)
        return
    how = ensure_branch(target, r, None, notes, dry)
    if how:
        proc.git_out(target, "checkout", "-q", r["branch"])
        notes.append(f"cloned; {r['branch']} {how}")
    else:
        notes.append(f"cloned; branch {r['branch']} is gone (left on the default branch)")


def reapply_side_commits(cdir: Path, m: dict, marker: dict, report: dict, save) -> None:
    """A-8: a side-branch park commit comes back as uncommitted changes."""
    for r in m["repos"]:
        pc = r.get("park_commit") or {}
        if not pc.get("side"):
            continue
        wt = cdir / r["dir"]
        notes = report.setdefault(r["dir"], [])
        if r["dir"] in marker.get("picked", []):
            continue
        if not wt.is_dir():
            notes.append(f"park commit {pc['sha'][:9]} not re-applied: worktree missing")
            continue
        proc.git(wt, "fetch", "-q", "origin", pc["branch"])
        base = pc.get("base")
        rng = f"{base}..{pc['sha']}" if base and base != pc["sha"] else pc["sha"]
        rc, o, e = proc.git(wt, "cherry-pick", "-n", rng)
        if rc != 0:
            proc.git(wt, "reset", "-q", "--hard", "HEAD")
            notes.append(f"CONFLICT re-applying park commit {pc['sha'][:9]} from {pc['branch']}; worktree left clean. "
                         f"By hand: git -C {wt} cherry-pick -n {rng}")
        else:
            notes.append(f"park commit {pc['sha'][:9]} from {pc['branch']} re-applied as uncommitted changes "
                         "(never push them to the approved/protected branch without Robin's OK)")
        marker.setdefault("picked", []).append(r["dir"])
        save()


def restore_files(record: Path, cdir: Path, m: dict, report: dict) -> list[str]:
    repo_dirs = {r["dir"] for r in m["repos"]}
    skipped = []
    for rf in m.get("restore_files", []):
        src, dst = record / rf["from"], cdir / rf["to"]
        top = Path(rf["to"]).parts[0]
        if top in repo_dirs and not (cdir / top).is_dir():
            skipped.append(f"{rf['to']} (its worktree was not re-created)")
            continue
        if dst.exists() or dst.is_symlink():
            skipped.append(f"{rf['to']} (exists; not overwritten)")
            continue
        if not src.exists():
            skipped.append(f"{rf['to']} (missing from the record)")
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst, follow_symlinks=False)
    return skipped


def report_external(rep: dict[str, list[str]], out, dry: bool = False) -> None:
    """D-19: external docs copied back to their original paths (never overwritten)."""
    if not any(rep.values()):
        return
    out(f"\n-- External docs ({'would restore' if dry else 'restored'} {len(rep['restored'])}, "
        f"skipped {len(rep['skipped'])}, conflicts {len(rep['conflict'])})")
    for x in rep["restored"]:
        out(f"- {'would restore' if dry else 'restored'} {x}")
    for x in rep["skipped"]:
        out(f"- skipped {x}")
    for x in rep["conflict"]:
        out(f"- CONFLICT {x}")


def mark_unparked(record: Path) -> None:
    p = record / "AGENTS.md"
    fm, body = split_frontmatter(p.read_text(encoding="utf-8"))
    fm["status"], fm["unparked_at"] = "unparked", iso(now())
    p.write_text(render_frontmatter(fm, KEYS) + body, encoding="utf-8")


def run(prof: Profile, c: str, dry_run: bool, out=print) -> int:
    ctx = ensure_context_repo(prof)
    if not dry_run:
        ctxrepo.require_default_branch(ctx)
        if ctxrepo.has_remote(ctx):
            rc, o, e = proc.git(ctx, "pull", "-q", "--rebase", "--autostash", "origin", ctxrepo.default_branch(ctx))
            if rc != 0:
                raise ParkError(f"git pull in {ctx} failed: {(e or o).strip()}")
    record, archived = find_record(prof, c)
    if not record:
        raise ParkError(f"no parking record for {c} in {prof.parking_lot} (or its archive/)")
    cdir = prof.container_dir(c)
    marker_p = cdir / ".park" / "unpark.json"
    marker: dict = {}
    if cdir.exists():
        try:
            marker = json.loads(marker_p.read_text(encoding="utf-8")) if marker_p.is_file() else {}
        except ValueError:
            marker = {}
        if marker.get("container") != c:
            raise ParkError(f"container directory {cdir} already exists (and is not a partial unpark of {c}); "
                            "refusing to overwrite it")
        out(f"park: resuming a partial unpark of {c}")
    m = ctxrepo.load_manifest(record)
    fm, body = split_frontmatter((record / "AGENTS.md").read_text(encoding="utf-8"))
    secs = sections(body)
    if fm.get("status") == "unparked" and not marker:
        out(f"park: note: record status is already 'unparked' ({fm.get('unparked_at')}); unparking again")
    report: dict = {}
    if dry_run:
        repos = plan_and_restore(prof, c, cdir, m, True, report)
        out(f"would unpark {c} from {record}{' (archived)' if archived else ''} into {cdir}")
        for d, notes in report.items():
            out(f"- {d}: " + "; ".join(notes))
        out(f"would run: herdr-task --root {prof.scope_root} {c} {' '.join(repos)}" if repos else
            "would not run herdr-task (no primary worktree)")
        report_external(external.restore(record, m, True), out, dry=True)
        return 0
    if archived:
        proc.git_out(ctx, "mv", f"parking-lot/archive/{c}", f"parking-lot/{c}")
        record = prof.record_dir(c)
    (cdir / ".park").mkdir(parents=True, exist_ok=True)
    marker.update({"container": c, "record": str(record), "started_at": marker.get("started_at") or iso(now())})
    save = lambda: atomic_write(marker_p, json.dumps(marker, indent=2) + "\n")
    save()

    repos = plan_and_restore(prof, c, cdir, m, False, report)

    # wif stream (A-5: the record is enough; the Ledger may not have it on this machine)
    snap = record / "stream.md"
    ledger = inv_mod.stream_file(prof, c)
    if snap.is_file() and not (ledger and ledger.parent.name == "streams"):
        args = ["wif", "restore", str(snap)] + (["--force"] if ledger else [])
        rc, o, e = proc.run(args, cwd=prof.scope_root, timeout=60)
        if rc != 0 and "exist" not in (o + e).lower():
            out(f"park: wif restore failed (rc {rc}): {(o + e).strip()}")
    if repos:
        rc, o, e = proc.run(["herdr-task", "--root", str(prof.scope_root), c, *repos], cwd=prof.scope_root, timeout=900)
        if rc != 0:
            raise ParkError(f"herdr-task failed (rc {rc}); re-run unpark after fixing:\n{(o + e).strip()}")
    else:
        out(f"park: no primary worktree; herdr workspace not created (run: herdr-task --root {prof.scope_root} {c} <repo>)")

    reapply_side_commits(cdir, m, marker, report, save)
    skipped = restore_files(record, cdir, m, report)
    ext = external.restore(record, m, False)

    prompt = secs.get("Resume prompt", "").strip("\n")
    pfile = cdir / ".park" / "resume-prompt.md"
    pfile.write_text(prompt + "\n", encoding="utf-8")
    rc, o, e = proc.run(["wif", "mark", "--stream", c, "-s", "active", "--backing", f"herdr:{cdir}",
                         "--handoff-file", str(pfile)], cwd=prof.scope_root, timeout=60)
    if rc != 0:
        out(f"park: wif mark failed (rc {rc}): {(o + e).strip()}")

    mark_unparked(record)
    paths = [f"parking-lot/{c}"] + ([f"parking-lot/archive/{c}"] if archived else [])
    ctxrepo.commit_paths(ctx, paths, f"park({c}): unparked\n\nUnparked into {cdir.name}.\n\nParked-Container: {c}\n")
    sync = ctxrepo.sync(ctx)

    for p in (marker_p, pfile):
        if p.exists():
            p.unlink()
    try:
        (cdir / ".park").rmdir()
    except OSError:
        pass

    out(f"== unparked {c} at {cdir}  (record: {record}; {sync})")
    out("\n-- Resume prompt\n" + prompt)
    out("\n-- Drift and restore report")
    for d, notes in report.items():
        out(f"- {d}: " + ("; ".join(notes) or "restored"))
    if skipped:
        out("- files not restored: " + "; ".join(skipped))
    report_external(ext, out)
    if m.get("canvases"):
        out("\n-- Canvases")
        for cv in m["canvases"]:
            out(f"- {cv.get('kind')} | {cv.get('title')} | {cv['url']}")
    if m.get("envrc_vars"):
        out(f"\n-- Re-add to {cdir}/.envrc (names only were kept): " + ", ".join(m["envrc_vars"]))
    if m.get("stashes"):
        out("\n-- Stash patches left in the record (apply with git apply): "
            + ", ".join(str(record / s["patch"]) for s in m["stashes"]))
    out(f"\nNext: start a session in {cdir} with the profile launcher; wif hands it the resume prompt. "
        "No agents were started.")
    return 0
