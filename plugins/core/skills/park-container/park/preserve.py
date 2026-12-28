"""`park preserve`: commit, push, copy and discard per the model's decisions
(D-3, D-7, D-8, D-9, R-5..R-8, A-17, A-20, A-21, A-26), then write manifest.json.

Order is chosen so nothing is lost before it is secured: plan (no change) ->
confirm -> copy into the record -> scan the record -> stage + deny-list +
gitleaks in every repo -> commit + push + verify -> only then revert, delete
and drop. A re-run after a partial failure re-derives state from git and
the record, so it never redoes a push or loses a copy."""
from __future__ import annotations
import json
import shutil
import sys
from pathlib import Path

from . import agents, ctxrepo, inventory as inv_mod, proc, scan
from .profile import Profile, ensure_context_repo
from .proc import ParkError, NEEDS_CONFIRM, SECRET_HIT, AGENTS_PENDING
from .util import MAX_COPY_DIR_FILES, is_denied, is_rebuildable, size, split_frontmatter

VALID = ("commit", "copy", "discard")


# ---- decisions
def load_decisions(path: str | None) -> dict:
    if not path:
        return {"files": {}, "root_files": {}, "canvases": [], "context": ""}
    text = sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8")
    try:
        d = json.loads(text or "{}")
    except ValueError as e:
        raise ParkError(f"decisions: not valid JSON ({e})")
    if not isinstance(d, dict):
        raise ParkError("decisions: top level must be an object")
    d.setdefault("files", {}); d.setdefault("root_files", {}); d.setdefault("canvases", []); d.setdefault("context", "")
    for k in ("files", "root_files"):
        if not isinstance(d[k], dict):
            raise ParkError(f"decisions.{k} must be an object")
        for p, v in d[k].items():
            if v not in VALID or (k == "root_files" and v == "commit"):
                raise ParkError(f"decisions.{k}[{p!r}] = {v!r}: expected one of "
                                f"{', '.join(VALID if k == 'files' else VALID[1:])}")
    if not isinstance(d["canvases"], list):
        raise ParkError("decisions.canvases must be a list")
    return d


def lookup(table: dict, key: str) -> str | None:
    """Exact path, else the longest directory key that contains it."""
    key = key.rstrip("/")
    if key in table:
        return table[key]
    best, blen = None, -1
    for k, v in table.items():
        kk = k.rstrip("/")
        if key.startswith(kk + "/") and len(kk) > blen:
            best, blen = v, len(kk)
    return best


# ---- plan
def new_repo_plan(f: dict) -> dict:
    return {"f": f, "commit": [], "commit_force": [], "copy": [], "revert": [], "unstage_new": [], "delete": [],
            "silent": [], "discard": [], "stashes": list(f["stashes"]), "push": False, "ff": False,
            "target": f["push_target"]}


def plan_repo(f: dict, dec: dict, blockers: list) -> dict:
    rp = new_repo_plan(f)
    d = f["dir"]
    if f.get("in_progress"):
        blockers.append((f"{d}: a {', '.join(sorted(set(f['in_progress'])))} is in progress; finish or abort it first",
                         proc.ERROR))
    for x in f["dirty"]:
        p, st = x["path"], x["status"]
        choice = lookup(dec, f"{d}/{p}")
        if x.get("submodule"):
            blockers.append((f"{d}/{p}: submodule with local changes; committing the gitlink would lose what is "
                             "inside it. Push or revert inside the submodule by hand (A-22).", proc.ERROR))
            continue
        if is_denied(p):
            if choice == "discard":
                (rp["unstage_new"] if "A" in st else rp["revert"]).append(p)
                rp["discard"].append((f"{d}/{p}", "deny-listed; local change reverted"))
            else:
                blockers.append((f"{d}/{p}: deny-listed file has local changes; park never commits or copies it. "
                                 "Revert it by hand or decide 'discard'.", SECRET_HIT))
            continue
        if choice in (None, "commit"):
            rp["commit"].append(p)
        elif st[:1] in "RC":
            blockers.append((f"{d}/{p}: a staged rename can only be committed (decision {choice!r})", proc.ERROR))
        elif choice == "copy":
            if "D" not in st:
                rp["copy"].append(p)
            (rp["unstage_new"] if "A" in st else rp["revert"]).append(p)
        else:
            (rp["unstage_new"] if "A" in st else rp["revert"]).append(p)
            rp["discard"].append((f"{d}/{p}", "decided: discard (local change reverted)"))
    for ignored, entries in ((False, f["untracked"]), (True, f["ignored"]["in_doubt"])):
        for e in entries:
            plan_entry(rp, d, e, ignored, dec, blockers)
    # push: something to commit, HEAD on no remote ref, or an open PR whose head we are ahead of
    pr = f.get("pr") or {}
    ahead_of_pr = pr.get("state") == "OPEN" and pr.get("head_oid") and pr["head_oid"] != f["head"] and f["relation"] == "ahead"
    rp["push"] = bool(rp["commit"] or rp["commit_force"]) or not f["on_remote"] or bool(ahead_of_pr)
    if rp["push"] and not f["remote_url"]:
        blockers.append((f"{d}: has work to push but no origin remote", proc.ERROR))
    if rp["push"] and f["relation"] == "diverged":
        blockers.append((f"{d}: branch {f['branch']} has diverged from origin/{f['branch']}; "
                         "reconcile it by hand (park never force-pushes a work branch)", proc.ERROR))
    # a branch behind origin is fast-forwarded first (non-lossy), so a commit can push
    # and a clean worktree ends level with its PR head (closeout park mode, D-1)
    rp["ff"] = f["relation"] == "behind" and (rp["push"] or pr.get("state") == "OPEN")
    return rp


def plan_entry(rp: dict, d: str, e: dict, ignored: bool, dec: dict, blockers: list) -> None:
    path = e["path"].rstrip("/")
    whole = lookup(dec, f"{d}/{path}")
    if e["nested_git"]:
        if ignored and whole == "discard" or ignored and whole is None:
            rp["discard"].append((f"{d}/{e['path']}", "ignored nested git checkout: deleted with the worktree"))
        else:
            blockers.append((f"{d}/{e['path']}: nested git checkout; move it out of the worktree or delete it by hand",
                             proc.ERROR))
        return
    if e["rebuildable"] and whole is None:
        if not ignored:
            rp["silent"].append(e["path"])
        return
    if e["dir"] and len(e["files"]) > MAX_COPY_DIR_FILES and whole is None:
        rp["discard"].append((f"{d}/{e['path']}", f"{len(e['files'])} files: too many to copy (decide 'copy' to keep)"))
        if not ignored:
            rp["delete"].append(e["path"])
        return
    for p in e["files"]:
        choice = lookup(dec, f"{d}/{p}")
        if is_denied(p) or e["denied"]:
            if choice in ("commit", "copy"):
                blockers.append((f"decisions ask to {choice} deny-listed {d}/{p}; park never does", SECRET_HIT))
                continue
            rp["discard"].append((f"{d}/{p}", "deny-listed: never committed or copied"))
        elif is_rebuildable(p) and choice is None:
            if not ignored:
                rp["silent"].append(p)
            continue
        elif choice == "commit":
            (rp["commit_force"] if ignored else rp["commit"]).append(p)
            continue
        elif choice == "discard":
            rp["discard"].append((f"{d}/{p}", "decided: discard"))
        elif p in e["big"]:
            rp["discard"].append((f"{d}/{p}", "over 1 MB: not copied"))
        else:
            rp["copy"].append(p)
        if not ignored:
            rp["delete"].append(p)


def plan_root(inv: dict, dec: dict, blockers: list) -> dict:
    rp = {"copy": [], "delete": [], "silent": [], "discard": [], "leave": [], "handoffs": [], "warn": []}
    for e in inv["root_entries"]:
        name, cls = e["name"], e["class"]
        choice = lookup(dec, name)
        if cls in ("envrc-generated", "leave"):
            rp["leave"].append(name)
        elif cls == "envrc-hand-edited":
            if choice == "copy":
                blockers.append((".envrc is deny-listed; park records its variable names and never copies it", SECRET_HIT))
            rp["discard"].append((".envrc", "hand-edited .envrc: exported names recorded, values discarded (D-8)"))
            rp["delete"].append(name)
        elif cls == "junk":
            rp["silent"].append(name)
        elif cls == "park":
            rp["handoffs"] += [f".park/{x}" for x in e["files"]]
            rp["silent"].append(name)
        elif cls == "nested-git":
            rp["leave"].append(name)
            rp["warn"].append(f"{name}/ holds a nested git checkout: left in place, so closeout will keep the container")
        elif cls == "denied":
            if choice == "copy":
                blockers.append((f"decisions ask to copy deny-listed {name}; park never does", SECRET_HIT))
            rp["discard"].append((name, "deny-listed: never copied"))
            rp["delete"].append(name)
        elif cls == "too-many-files" and choice != "copy":
            rp["discard"].append((name + "/", f"{len(e['files'])} files: too many to copy (decide 'copy' to keep)"))
            rp["delete"].append(name)
        elif choice == "discard":
            rp["discard"].append((name + ("/" if e["dir"] else ""), "decided: discard"))
            rp["delete"].append(name)
        else:
            for rel in e["files"]:
                if lookup(dec, rel) == "discard":
                    rp["discard"].append((rel, "decided: discard"))
                else:
                    rp["copy"].append(rel)
            for rel in e["big"]:
                rp["discard"].append((rel, "over 1 MB: not copied"))
            for rel in e["denied"]:
                rp["discard"].append((rel, "deny-listed: never copied"))
            rp["delete"].append(name)
    return rp


def build_plan(prof: Profile, c: str, inv: dict, dec: dict) -> dict:
    blockers: list = []
    repos = [plan_repo(f, dec["files"], blockers) for f in inv["repos"]]
    root = plan_root(inv, dec["root_files"], blockers)
    reasons = []
    for rp in repos:
        if rp["discard"]:
            reasons.append(f"{rp['f']['dir']}: {len(rp['discard'])} discard(s)")
        if rp["push"] and rp["target"]["mode"] == "side":
            reasons.append(f"{rp['f']['dir']}: side branch {rp['target']['branch']} ({rp['target']['reason']})")
    if root["discard"]:
        reasons.append(f"container root: {len(root['discard'])} discard(s)")
    canv, seen = [], set()
    for cv in [dict(x, source=x.get("source") or "decisions") for x in dec["canvases"] if isinstance(x, dict) and x.get("url")] + inv["canvases"]:
        if cv["url"] not in seen:
            seen.add(cv["url"])
            canv.append({"kind": cv.get("kind") or "other", "title": cv.get("title") or "", "url": cv["url"],
                         "source": cv.get("source") or ""})
    return {"container": c, "repos": repos, "root": root, "blockers": blockers, "confirm": reasons,
            "envrc_vars": inv["envrc_vars"], "canvases": canv, "issue": inv["issue"], "context": dec.get("context") or ""}


def render_plan(plan: dict) -> str:
    L = [f"park preserve plan for {plan['container']}"]
    for rp in plan["repos"]:
        f, t = rp["f"], rp["target"]
        L.append(f"- {f['dir']} ({f['repo']}, {f['branch'] or 'detached'} @ {f['head'][:9]})")
        if rp["ff"]:
            L.append(f"    fast-forward to origin/{f['branch']}")
        n = len(rp["commit"]) + len(rp["commit_force"])
        if rp["push"]:
            L.append(f"    {'commit ' + str(n) + ' file(s), ' if n else ''}push -> {t['branch']} [{t['mode']}: {t['reason']}]")
        else:
            L.append("    nothing to push")
        for p in rp["commit"] + rp["commit_force"]:
            L.append(f"      commit  {p}")
        for p in rp["copy"]:
            L.append(f"      copy    {p} -> record repos/{f['dir']}/")
        for p, why in rp["discard"]:
            L.append(f"      DISCARD {p}  ({why})")
        for s in rp["stashes"]:
            L.append(f"      stash   stash@{{{s['index']}}} -> repos/{f['dir']}/stash-{s['index']}.patch, then dropped")
        if rp["silent"]:
            L.append(f"      (delete {len(rp['silent'])} rebuildable/junk entr(ies) silently)")
    r = plan["root"]
    if r["copy"] or r["discard"] or r["handoffs"] or r["warn"]:
        L.append("- container root")
        for p in r["copy"]:
            L.append(f"      copy    {p} -> record container/")
        for p in r["handoffs"]:
            L.append(f"      copy    {p} -> record handoffs/")
        for p, why in r["discard"]:
            L.append(f"      DISCARD {p}  ({why})")
        for w in r["warn"]:
            L.append(f"      WARN    {w}")
    if plan["envrc_vars"]:
        L.append("  .envrc exported (names only, recorded): " + ", ".join(plan["envrc_vars"]))
    for msg, _ in plan["blockers"]:
        L.append(f"  BLOCKED: {msg}")
    if plan["confirm"]:
        L.append("  needs confirmation: " + "; ".join(plan["confirm"]))
    return "\n".join(L)


# ---- execution helpers
def commit_message(plan: dict, prof: Profile, record_rel: str) -> str:
    c = plan["container"]
    subj = f"park({c}): preserve local work" + (f" [{plan['issue']}]" if plan["issue"] else "")
    repos = ", ".join(f"{rp['f']['dir']} ({rp['f']['repo']}, {rp['f']['branch'] or 'detached'})" for rp in plan["repos"])
    body = [subj, "", f"Made by park-container while parking container {c}.", f"Repos: {repos}",
            f"Parking record: {record_rel}"]
    if plan["issue"]:
        body.append(f"Issue: {plan['issue']}")
    if plan["context"].strip():
        body += ["", plan["context"].strip()]
    body += ["", f"Parked-Container: {c}"]
    return "\n".join(body) + "\n"


def copy_file(src: Path, dst: Path, created: list) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if not dst.exists():
        created.append(dst)
    shutil.copy2(src, dst, follow_symlinks=False)


def remove(p: Path) -> None:
    if p.is_symlink() or p.is_file():
        p.unlink()
    elif p.is_dir():
        shutil.rmtree(p)


def fetch_all(facts_dirs: list[Path]) -> None:
    seen = set()
    for d in facts_dirs:
        common = proc.git_ok(d, "rev-parse", "--path-format=absolute", "--git-common-dir") or str(d)
        if common in seen or not proc.git_ok(d, "remote", "get-url", "origin"):
            continue
        seen.add(common)
        rc, out, err = proc.git(d, "fetch", "-q", "--prune", "origin", timeout=600)
        if rc != 0:
            raise ParkError(f"git fetch in {d} failed: {(err or out).strip()}")


def reset_old_record(record: Path) -> None:
    """D-6: a re-park after an unpark overwrites the record in place (git keeps history)."""
    fm, _ = split_frontmatter((record / "AGENTS.md").read_text(encoding="utf-8")) if (record / "AGENTS.md").is_file() else ({}, "")
    if fm.get("status") != "unparked":
        return
    for name in ("container", "repos", "handoffs", "external", "manifest.json", "stream.md"):
        if (record / name).exists():
            remove(record / name)


def derived_files(record: Path) -> tuple[list[dict], list[dict]]:
    """restore_files and stashes, derived from what the record holds."""
    restore, stashes = [], []
    cont = record / "container"
    if cont.is_dir():
        for p in sorted(x for x in cont.rglob("*") if x.is_file() or x.is_symlink()):
            rel = p.relative_to(cont).as_posix()
            restore.append({"from": f"container/{rel}", "to": rel})
    repos = record / "repos"
    if repos.is_dir():
        for rd in sorted(x for x in repos.iterdir() if x.is_dir()):
            for p in sorted(x for x in rd.rglob("*") if x.is_file() or x.is_symlink()):
                rel = p.relative_to(rd).as_posix()
                if "/" not in rel and rel.startswith("stash-") and rel.endswith(".patch"):
                    stashes.append({"repo_dir": rd.name, "patch": f"repos/{rd.name}/{rel}"})
                else:
                    restore.append({"from": f"repos/{rd.name}/{rel}", "to": f"{rd.name}/{rel}"})
    return restore, stashes


def manifest_for(prof: Profile, plan: dict, record: Path, prev: dict | None, state: str) -> dict:
    prev_repos = {r["dir"]: r for r in (prev or {}).get("repos", [])}
    repos = []
    for rp in plan["repos"]:
        f = rp["f"]
        branch = rp.get("final_branch", f["branch"])
        pc = rp.get("park_commit") or (prev_repos.get(f["dir"]) or {}).get("park_commit")
        repos.append({"dir": f["dir"], "repo": f["repo"], "kind": f["kind"], "remote_url": f["remote_url"],
                      "default_branch": f["default_branch"], "branch": branch, "head": rp.get("final_head", f["head"]),
                      "pr": f["pr"], "park_commit": pc,
                      "primary": f["kind"] == "worktree" and f["dir"] == f["repo"] and branch == plan["container"],
                      "pushed_branch": rp.get("pushed_branch") or (prev_repos.get(f["dir"]) or {}).get("pushed_branch")})
    restore, stashes = derived_files(record)
    disc = list((prev or {}).get("discarded", []))
    for rp in plan["repos"]:
        disc += [{"path": p, "reason": why} for p, why in rp["discard"]]
    disc += [{"path": p, "reason": why} for p, why in plan["root"]["discard"]]
    seen, discarded = set(), []
    for x in disc:
        if x["path"] not in seen:
            seen.add(x["path"]); discarded.append(x)
    env_vars = list(dict.fromkeys(list((prev or {}).get("envrc_vars", [])) + list(plan["envrc_vars"])))
    canv = list(plan["canvases"])
    urls = {c["url"] for c in canv}
    canv += [c for c in (prev or {}).get("canvases", []) if c.get("url") not in urls]
    m = {"version": 1, "container": plan["container"], "profile": prof.name, "scope_root": str(prof.scope_root),
         "issue": plan["issue"], "parked_at": (prev or {}).get("parked_at", "") if state == "recorded" else "",
         "repos": repos, "envrc_vars": env_vars, "stashes": stashes, "canvases": canv, "restore_files": restore,
         "discarded": discarded, "state": state}
    for k in ("external", "external_refs"):             # D-19: written by record / attach; a re-run keeps them
        if (prev or {}).get(k):
            m[k] = prev[k]
    return m


def head_park_commit(d: Path, c: str) -> bool:
    msg = proc.git_ok(d, "log", "-1", "--format=%B") or ""
    return f"Parked-Container: {c}" in msg


def recheck_target(prof: Profile, c: str, issue: str | None, rp: dict) -> None:
    """Standing rule: read reviewDecision right before every push."""
    f = dict(rp["f"])
    if rp["target"]["mode"] != "current":
        return
    f["pr"], f["pr_error"] = inv_mod.pr_for(Path(f["path"]), f["remote_url"], f["branch"])
    now = inv_mod.push_target(prof, c, issue, f)
    if now["mode"] != "current":
        raise ParkError(f"{f['dir']}: push target changed since the plan ({now['reason']}); nothing pushed for it. "
                        "Re-run park preserve to re-plan (it is safe to re-run).")


def side_base(d: Path, f: dict, committed: bool) -> str:
    """Where the work branch goes back to after a side-branch push: the PR
    head, else origin/<branch>, when HEAD descends from it; else HEAD~1 when a
    park commit was made, else HEAD."""
    head = proc.git_out(d, "rev-parse", "HEAD")
    pr = f.get("pr") or {}
    cands = []
    if pr.get("state") == "OPEN" and pr.get("head_oid"):
        cands.append(pr["head_oid"])
    up = proc.git_ok(d, "rev-parse", "--verify", "-q", f"refs/remotes/origin/{f['branch']}") if f["branch"] else None
    if up:
        cands.append(up)
    for cand in cands:
        if proc.git(d, "merge-base", "--is-ancestor", cand, head)[0] == 0:
            return cand
    if committed:
        return proc.git_out(d, "rev-parse", "HEAD~1")
    return head


def push_and_verify(d: Path, refspec: str, branch: str, force: bool = False, upstream: bool = False) -> str:
    args = ["push", "-q"] + (["--force"] if force else []) + (["-u"] if upstream else []) + ["origin", refspec]
    rc, out, err = proc.git(d, *args, timeout=600)
    if rc != 0:
        raise ParkError(f"git push in {d} ({refspec}) failed: {(err or out).strip()}")
    head = proc.git_out(d, "rev-parse", "HEAD")
    ls = proc.git_out(d, "ls-remote", "origin", f"refs/heads/{branch}")
    remote = ls.split()[0] if ls else ""
    if remote != head:
        raise ParkError(f"{d}: origin/{branch} is {remote[:9] or 'missing'} after push, expected {head[:9]}")
    return head


# ---- the verb
def run(prof: Profile, c: str, cdir: Path, decisions: str | None, yes: bool, dry_run: bool, out=print) -> int:
    ctx = ensure_context_repo(prof)
    record = prof.record_dir(c)
    record_rel = f"{ctx.name}:parking-lot/{c}/"
    if not dry_run:
        live = agents.live_agents(cdir) if cdir.is_dir() else None
        if live:
            raise ParkError("live agents in the container: " + ", ".join(agents.agent_id(a) for a in live)
                            + "; run `park handoff-agents` first", AGENTS_PENDING)
    repo_dirs, _ = inv_mod.discover(cdir)
    fetch_all(repo_dirs)
    dec = load_decisions(decisions)
    inv = inv_mod.inventory(prof, c, cdir, with_prs=True, with_agents=False, with_external=False)
    plan = build_plan(prof, c, inv, dec)
    out(render_plan(plan))
    if plan["blockers"]:
        code = SECRET_HIT if any(code == SECRET_HIT for _, code in plan["blockers"]) else proc.ERROR
        raise ParkError("refusing: " + "; ".join(m for m, _ in plan["blockers"]), code)
    if dry_run:
        out("dry run: nothing changed" + (" (would need --yes)" if plan["confirm"] else ""))
        if scan.version() is None:
            out(f"note: gitleaks is missing; a real run refuses ({scan.INSTALL_HINT})")
        return 0
    if plan["confirm"] and not yes:
        out("park: confirmation needed (D-7): the plan above discards files or forces a side branch. "
            "Nothing was changed. Re-run with --yes once Robin agrees.")
        return NEEDS_CONFIRM
    scan.require()
    record.mkdir(parents=True, exist_ok=True)
    reset_old_record(record)
    prev = ctxrepo.load_manifest(record)
    ctxrepo.save_manifest(record, manifest_for(prof, plan, record, prev, "preserving"))
    prev = ctxrepo.load_manifest(record)

    # 1. copy into the record (sources untouched until everything is secured)
    created: list[Path] = []
    for rp in plan["repos"]:
        d = Path(rp["f"]["path"])
        for p in rp["copy"]:
            copy_file(d / p, record / "repos" / rp["f"]["dir"] / p, created)
        for s in rp["stashes"]:
            patch = proc.git_out(d, "stash", "show", "-p", "--include-untracked", s["sha"])
            dst = record / "repos" / rp["f"]["dir"] / f"stash-{s['index']}.patch"
            n = s["index"]
            while dst.exists() and dst.read_text(encoding="utf-8", errors="replace") != patch + "\n":
                n += 1
                dst = dst.with_name(f"stash-{n}.patch")
            dst.parent.mkdir(parents=True, exist_ok=True)
            if not dst.exists():
                created.append(dst)
            dst.write_text(patch + "\n", encoding="utf-8")
            s["patch"] = str(dst.relative_to(record))
    for rel in plan["root"]["copy"]:
        copy_file(cdir / rel, record / "container" / rel, created)
    for rel in plan["root"]["handoffs"]:
        copy_file(cdir / rel, record / "handoffs" / Path(rel).name, created)

    # 2. scan what landed in the record
    try:
        bad = scan.denied_under(record)
        if bad:
            raise ParkError("deny-listed files in the record: " + ", ".join(bad), SECRET_HIT)
        scan.directory(record)
    except ParkError:
        for p in created:
            if p.exists():
                p.unlink()
        raise

    # 3. stage everything, deny-list + gitleaks every repo, before any commit
    staged_repos = []
    try:
        for rp in plan["repos"]:
            d = Path(rp["f"]["path"])
            if rp["ff"]:
                rc, o, e = proc.git(d, "merge", "-q", "--ff-only", f"refs/remotes/origin/{rp['f']['branch']}")
                if rc != 0:
                    raise ParkError(f"{d}: cannot fast-forward to origin/{rp['f']['branch']}: {(e or o).strip()}")
            if rp["commit"] or rp["commit_force"]:
                staged_repos.append(d)
                if rp["commit"]:
                    proc.git_out(d, "add", "-A", "--", *rp["commit"])
                if rp["commit_force"]:
                    proc.git_out(d, "add", "-f", "--", *rp["commit_force"])
                bad = scan.denied_staged(d)
                if bad:
                    raise ParkError(f"{d}: deny-listed paths staged: {', '.join(bad)}", SECRET_HIT)
                scan.staged(d)
    except ParkError:
        for d in staged_repos:
            proc.git(d, "reset", "-q")
        raise

    # 4. commit, push, verify (manifest updated after each repo)
    for rp in plan["repos"]:
        f = rp["f"]
        d = Path(f["path"])
        committed = False
        if not rp["push"]:
            if head_park_commit(d, c) and not (prev_pc(prev, f["dir"])):
                rp["park_commit"] = {"sha": f["head"], "branch": f["branch"], "side": False}
            continue
        recheck_target(prof, c, plan["issue"], rp)
        t = rp["target"]
        old_branch, old_head = f["branch"], proc.git_out(d, "rev-parse", "HEAD")
        if t["mode"] == "new":
            proc.git_out(d, "checkout", "-q", "-b", t["branch"])
        if rp["commit"] or rp["commit_force"]:
            proc.git_out(d, "commit", "-q", "-m", commit_message(plan, prof, record_rel))
            committed = True
        sha = proc.git_out(d, "rev-parse", "HEAD")
        if t["mode"] == "current":
            push_and_verify(d, f"HEAD:refs/heads/{t['branch']}", t["branch"])
            if not proc.git_ok(d, "rev-parse", "--abbrev-ref", "@{upstream}"):
                proc.git(d, "branch", "-q", "--set-upstream-to", f"origin/{t['branch']}")
            rp["pushed_branch"] = t["branch"]
            if committed or head_park_commit(d, c):
                rp["park_commit"] = {"sha": sha, "branch": t["branch"], "side": False}
        elif t["mode"] == "new":
            push_and_verify(d, t["branch"], t["branch"], upstream=True)
            rp["pushed_branch"] = rp["final_branch"] = t["branch"]
            if committed:
                rp["park_commit"] = {"sha": sha, "branch": t["branch"], "side": False}
            dflt = f["default_branch"]
            if old_branch and old_branch == dflt and proc.git(
                    d, "merge-base", "--is-ancestor", f"refs/remotes/origin/{dflt}", old_head)[0] == 0:
                proc.git(d, "branch", "-q", "-f", dflt, f"refs/remotes/origin/{dflt}")
        else:
            base = side_base(d, f, committed or head_park_commit(d, c))
            push_and_verify(d, f"HEAD:refs/heads/{t['branch']}", t["branch"], force=True)
            rp["pushed_branch"] = t["branch"]
            if sha != base:
                rp["park_commit"] = {"sha": sha, "branch": t["branch"], "side": True, "base": base}
            proc.git_out(d, "reset", "-q", "--hard", base)
        rp["final_head"] = proc.git_out(d, "rev-parse", "HEAD")
        ctxrepo.save_manifest(record, manifest_for(prof, plan, record, prev, "preserving"))
        out(f"park: {f['dir']}: pushed {sha[:9]} to origin/{t['branch']} ({t['mode']})")

    # 5. now that everything is secured: revert, delete, drop
    for rp in plan["repos"]:
        d = Path(rp["f"]["path"])
        for p in rp["revert"]:
            proc.git(d, "restore", "--source=HEAD", "--staged", "--worktree", "--", p)
        for p in rp["unstage_new"]:
            proc.git(d, "rm", "-q", "--cached", "--", p)
            if (d / p).exists():
                remove(d / p)
        for p in rp["delete"] + rp["silent"]:
            if (d / p).exists() or (d / p).is_symlink():
                remove(d / p)
        for s in sorted(rp["stashes"], key=lambda s: -s["index"]):
            cur = proc.git_ok(d, "rev-parse", "-q", "--verify", f"stash@{{{s['index']}}}")
            if cur == s["sha"]:
                proc.git_out(d, "stash", "drop", "-q", f"stash@{{{s['index']}}}")
            else:
                out(f"park: {rp['f']['dir']}: stash {s['sha'][:9]} moved; not dropped (exported to {s.get('patch')})")
        rp["final_head"] = proc.git_out(d, "rev-parse", "HEAD")
        left = proc.git_out(d, "status", "--porcelain")
        if left:
            out(f"park: WARNING {rp['f']['dir']} is not clean after preserve:\n{left}")
    for name in plan["root"]["delete"] + plan["root"]["silent"]:
        p = cdir / name
        if p.exists() or p.is_symlink():
            remove(p)

    ctxrepo.save_manifest(record, manifest_for(prof, plan, record, prev, "preserved"))
    out(f"park: preserved. Record staged at {record} (manifest.json). Next: write resume.md, then `park record`.")
    for w in plan["root"]["warn"]:
        out(f"park: WARNING {w}")
    return 0


def prev_pc(prev: dict | None, d: str):
    for r in (prev or {}).get("repos", []):
        if r.get("dir") == d:
            return r.get("park_commit")
    return None
