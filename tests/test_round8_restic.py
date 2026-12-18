"""Round 8, area "restic": what the comb found in the restic job scripts, the snapshot view, the shield and the
permissions check. Every test runs the generated thing itself; nothing here needs root or touches the real system."""
import asyncio
import json
import os
import re
import shlex
import shutil
import subprocess
import time

import pytest
from conftest import load_bm

BM = load_bm()
ST = {"restic_jobs": [], "backup_jobs": [], "backrest_jobs": [], "syncs": [], "notify": {}}
ENGINES = ["restic", "borg", "kopia", "tar"]


def needs(*tools):
    for t in tools:
        if not shutil.which(t):
            pytest.skip(f"{t} isn't installed")


def needs_ns():
    needs("unshare", "mount")
    # (a throw-away namespace where this user is "root": some computers and CI runners don't allow it)
    ok = subprocess.run(["unshare", "-rm", "sh", "-c", "mount -t tmpfs x /mnt && unshare --mount --propagation private true"],
                        capture_output=True).returncode == 0
    if not ok:
        pytest.skip("no user namespaces here")


@pytest.fixture()
def box(tmp_path, monkeypatch):
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a, **k: (True, ""))
    src = tmp_path / "data"
    src.mkdir()
    pw = tmp_path / "pw"
    pw.write_text("test-password-123\n")
    return tmp_path, src, pw


def empty(d):
    for f in d.iterdir():
        if f.name not in (".sync", BM.CRUMB_NAME):
            f.unlink()


def make(engine, name, box, **kw):
    """A job of this engine with the tightest rule: one backup kept."""
    tmp, src, pw = box
    needs(*(("tar", "zstd") if engine == "tar" else (engine,)))
    repo = tmp / "repo"
    if engine == "kopia":
        repo.mkdir(exist_ok=True)
    job = {"name": name, "source": str(src), "sources": [str(src)], "password_file": str(pw), "repo": str(repo), "schedule": "manual",
           "keep_daily": 1, "keep_weekly": 0, "keep_monthly": 0, "alert": "off", **kw}
    if engine != "restic":
        job.update({"engine": engine, "keep_last": 1})
    for s in job["sources"]:
        if os.path.isdir(s):
            assert BM.ensure_sync_marker(s)[0]
    BM.forget_job_notes(BM.RESTIC_LOGS_DIR if engine == "restic" else BM.backup_logs_dir(engine), name)
    (BM.generate_restic_backup_files if engine == "restic" else BM.generate_engine_backup_files)(job, ST)
    return job, BM.backup_script_path(engine, name)


def run(script, *args, rc=0):
    time.sleep(1.1)      # (two runs in one second don't happen outside a test)
    r = subprocess.run(["bash", str(script), *args], capture_output=True, text=True, timeout=240, errors="replace")
    assert r.returncode == rc, (r.returncode, r.stdout[-2500:], r.stderr[-800:])
    return r.stdout


def holds(engine, job, what):
    """Is a file of this name in any backup that's left?"""
    repo, pw = job["repo"], BM.Path(job["password_file"]).read_text().strip()
    env = {**os.environ, "RESTIC_REPOSITORY": repo, "RESTIC_PASSWORD": pw, "BORG_REPO": repo, "BORG_PASSPHRASE": pw,
           "KOPIA_PASSWORD": pw, "KOPIA_CHECK_FOR_UPDATES": "false"}

    def out(*cmd):
        return subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=120).stdout
    if engine == "restic":
        return what in out("restic", "find", what)
    if engine == "borg":
        return any(what in out("borg", "list", f"::{n}") for n in out("borg", "list", "--short").split())
    if engine == "tar":
        return any(what in out("bash", "-c", 'zstd -dc -- "$1" | tar -t', "_", str(f)) for f in BM.Path(repo).glob("*.tar.zst"))
    cfg = ["kopia", "--config-file", str(BM.kopia_config_path(job, repo))]
    return any(what in out(*cfg, "ls", "-r", s["id"]) for s in json.loads(out(*cfg, "snapshot", "list", "--all", "--json") or "[]"))


def held(job):
    env = {**os.environ, "RESTIC_REPOSITORY": job["repo"], "RESTIC_PASSWORD_FILE": job["password_file"]}
    o = subprocess.run(["restic", "snapshots", "--json"], env=env, capture_output=True, text=True).stdout
    return [s for s in json.loads(o) if "bm-held" in (s.get("tags") or [])]


# ── restic-2 and -4: the last good copy, when a folder that was empty or away has files again ──────────────────────

@pytest.mark.parametrize("engine", ENGINES)
def test_one_file_back_in_an_emptied_folder_never_costs_the_last_good_copy(engine, box):
    tmp, src, _pw = box
    job, script = make(engine, f"r8back-{engine}", box)
    for i in range(12):
        (src / f"good-{i}.txt").write_text(f"{i}")
    run(script)
    empty(src)
    for _ in range(2):
        assert "EMPTY" in run(script)
    assert BM.emptied_folders(engine, job) == [str(src)]
    if engine != "kopia":
        assert "NOT thinned" in run(script, "--prune-only", rc=1)      # (restic-4: Prune Now removed it at once)
    else:
        run(script, "--prune-only")
    assert holds(engine, job, "good-7.txt")
    (src / "good-0.txt").write_text("0")
    out = run(script)
    assert "from before" in out and "with warnings" in out and holds(engine, job, "good-7.txt"), out[-1500:]
    assert BM.emptied_folders(engine, job) == [] and BM.held_backups(job, engine)
    run(script)                                                        # (and the run after it, and Prune Now)
    run(script, "--prune-only", rc=1 if engine == "borg" else 0)
    assert holds(engine, job, "good-7.txt")
    # released: cleaned up like the others again
    if engine == "restic":
        run(script, "--release-held")
    else:
        for f in BM.kept_notes(engine, job):
            f.unlink()
    run(script)
    assert not BM.held_backups(job, engine) and not holds(engine, job, "good-7.txt") and holds(engine, job, "good-0.txt")


def test_kopia_remembers_the_folder_thats_still_away_when_the_other_is_back(box):
    """All folders emptied, the second one back first: the note about the first was dropped, and its own return cost the good copy."""
    tmp, one, _pw = box
    two = tmp / "two"
    two.mkdir()
    job, script = make("kopia", "r8two-kopia", box, sources=[str(one), str(two)])
    for i in range(5):
        (one / f"one-{i}.txt").write_text(f"{i}")
        (two / f"two-{i}.txt").write_text(f"{i}")
    run(script)
    empty(one)
    empty(two)
    run(script)
    for i in range(5):
        (two / f"two-{i}.txt").write_text(f"{i}")
    run(script)
    assert BM.skipped_folders("kopia", job) == [str(one)] and not BM.held_backups(job, "kopia")
    run(script)
    (one / "one-0.txt").write_text("0")
    run(script)
    assert holds("kopia", job, "one-3.txt") and BM.held_backups(job, "kopia")
    run(script)
    assert holds("kopia", job, "one-3.txt")


@pytest.mark.parametrize("engine", ["restic", "borg", "tar"])
def test_a_drive_that_comes_back_with_less_on_it(engine, box):
    """Away for some runs, and back: whole → nothing extra is kept (tar can't tell, and keeps it); half empty → the
    backup from before is kept."""
    tmp, src, _pw = box
    usb, away = tmp / "usb disk [1]", tmp / "away"
    usb.mkdir()
    for i in range(6):
        (usb / f"pic-{i}.jpg").write_text(f"{i}")
    (src / "doc.txt").write_text("x")
    job, script = make(engine, f"r8usb-{engine}", box, sources=[str(src), str(usb)])
    run(script)
    for whole in (True, False):
        usb.rename(away)
        for n in range(2):
            (src / f"doc{n}{whole}.txt").write_text("more")
            assert "skipped for now" in run(script)
        (src / f"doc0{whole}.txt").unlink()           # (what changed elsewhere meanwhile isn't this folder's)
        away.rename(usb)
        if not whole:
            for i in range(5):
                (usb / f"pic-{i}.jpg").unlink()
        out = run(script)
        assert holds(engine, job, "pic-3.jpg"), out[-1500:]
        if engine != "tar":
            assert BM.held_backups(job, engine) == (not whole), out[-1500:]
        for f in BM.kept_notes(engine, job) if whole and engine == "tar" else []:
            f.unlink()
    run(script)
    assert holds(engine, job, "pic-3.jpg")


def test_a_destination_that_was_away_at_the_return_still_compares(box):
    """The second destination can't be reached in the run the files come back: its own turn comes at the next one."""
    tmp, src, pw = box
    two = tmp / "second"
    job, script = make("restic", "r8two", box, extra_repos=[{"repo": str(two), "password_file": str(pw), "keep_daily": 1,
                                                             "keep_weekly": 0, "keep_monthly": 0}])
    (src / "good.txt").write_text("x")
    run(script)
    (src / "good.txt").unlink()
    run(script)
    (src / "other.txt").write_text("y")
    two.rename(tmp / "gone")
    run(script, rc=1)
    (tmp / "gone").rename(two)
    out = run(script)
    assert holds("restic", {**job, "repo": str(two)}, "good.txt") and holds("restic", job, "good.txt"), out[-1500:]


def test_meant_to_be_empty_is_the_way_on(box, monkeypatch):
    """Emptied on purpose: 📂 Skipped folders offers it, Prune Now works again, and later runs thin."""
    tmp, src, _pw = box
    job, script = make("restic", "r8meant", box)
    (src / "old.txt").write_text("x")
    run(script)
    (src / "old.txt").unlink()
    run(script)
    run(script, "--prune-only", rc=1)

    async def go():
        app = BM.BackupManagerApp()
        async with app.run_test(size=(140, 60)) as pilot:
            await pilot.pause(0.5)
            menus, said = [], []
            monkeypatch.setattr(app, "_menu_fns", lambda title, items, **k: menus.append((title, dict(items))))
            monkeypatch.setattr(app, "_confirm", lambda title, body, label, yes, *x, **k: yes())
            monkeypatch.setattr(app, "_result", lambda title, ok, text: said.append(ok))
            app._skipped_folders_menu("restic", job)
            assert "held no files" in menus[-1][0]
            next(fn for label, fn in menus[-1][1].items() if "meant to be empty" in label)()
            assert said == [True]
    asyncio.run(go())
    assert BM.emptied_folders("restic", job) == []
    run(script, "--prune-only")
    assert "EMPTY" not in run(script) and not holds("restic", job, "old.txt") and not held(job)


def test_release_button_for_the_other_engines(box, monkeypatch):
    job = {"name": "r8rel", "engine": "borg", "source": str(box[1]), "repo": "/x"}
    d = BM.backup_logs_dir("borg")
    d.mkdir(parents=True, exist_ok=True)
    (d / ".r8rel.back-held.0123456789ab").write_text("99999999999\tr8rel-1\n")
    assert BM.held_backups(job, "borg") and not BM.held_backups(job)

    async def go():
        app = BM.BackupManagerApp()
        async with app.run_test(size=(140, 60)) as pilot:
            await pilot.pause(0.5)
            said = []
            monkeypatch.setattr(app, "_confirm", lambda title, body, label, yes, *x, **k: yes())
            monkeypatch.setattr(app, "_result", lambda title, ok, text: said.append(ok))
            app._release_held(job, "borg")
            assert said == [True]
    asyncio.run(go())
    assert not BM.held_backups(job, "borg")


def test_a_backrest_plan_keeps_the_last_good_snapshot_too(tmp_path, monkeypatch):
    """restic-x1. The plan's own lines from "which folders are there" to its retention, with a real repository."""
    needs("restic")
    cache = tmp_path / "cache"
    cache.mkdir()
    monkeypatch.setattr(BM, "BR_CACHE_DIR", str(cache))
    d, e, pw, repo = tmp_path / "d", tmp_path / "e", tmp_path / "pw", tmp_path / "repo"
    job = {"name": "docs", "plan_id": "docs", "uri": str(repo), "env": {}, "rclone_conf": "", "paths": [str(d), str(e)], "maps": [],
           "real_paths": True, "tags": ["plan:docs"], "excludes": [], "iexcludes": [], "flags": [], "repo_flags": [],
           "retention": {"keep-last": 1}, "host": "h", "webhook": ""}      # (the shape early releases saved)
    text = BM.br_script(job)
    block = text[text.index("bm_had() {"):text.index("# (a note of an older version")] + \
        text[text.index("    SRC_EMPTY=0\n"):text.index("    # (once a week per destination")]
    pw.write_text("pw\n")
    for x in (d, e):
        x.mkdir()
        (x / f"{x.name}-file").write_text("x")
    env = {**os.environ, "RESTIC_REPOSITORY": str(repo), "RESTIC_PASSWORD_FILE": str(pw)}
    subprocess.run(["restic", "init"], env=env, check=True, capture_output=True)

    def plan(keep="(--keep-last 1 --keep-tag bm-held)"):
        time.sleep(1.1)
        sc = (f"{BM.NET_MOUNTS_BASH}\nrepo_show() {{ echo r; }}\nRES={tmp_path}/res; : > $RES; RES_RC=0; GONE=(); REAL=1; HOST=h; FLAGS=()\n"
              f"FIRST_TAG=plan:docs; KEEP={keep}; PATHS=({d} {e}); EMPTYCHK=({d} {e})\nGO=(); for P in ${{PATHS[@]}}; do [ -d $P ] && GO+=($P) || GONE+=($P); done; PATHS=(${{GO[@]}})\n"
              f"restic backup -q --host h --tag plan:docs ${{PATHS[@]}}\n{block}\ncat $RES")
        r = subprocess.run(["bash", "-c", sc], env=env, capture_output=True, text=True, timeout=120)
        assert r.returncode == 0, r.stdout + r.stderr
        return r.stdout

    def has(f):
        return f in subprocess.run(["restic", "find", f], env=env, capture_output=True, text=True).stdout
    plan()
    (d / "more").write_text("x")
    plan()
    e.rename(tmp_path / "away")
    assert "NOT thinned" in plan() and "NOT thinned" in plan()
    e.mkdir()
    (e / "new").write_text("y")                 # (back, without what it had)
    out = plan()
    assert "kept for 30 days" in out and has("e-file"), out
    plan()
    assert has("e-file"), "and not at the next run either"
    # 30 days later: released by itself
    ids = [s["id"] for s in json.loads(subprocess.run(["restic", "snapshots", "--tag", "bm-held", "--json"], env=env, capture_output=True, text=True).stdout)]
    until = next(t for s in json.loads(subprocess.run(["restic", "snapshots", "--tag", "bm-held", "--json"], env=env, capture_output=True, text=True).stdout)
                 for t in s["tags"] if t.startswith("bm-until-"))
    subprocess.run(["restic", "tag", "--remove", until, "--add", "bm-until-20200101", *ids], env=env, check=True, capture_output=True)
    plan()
    assert not has("e-file") and not list(cache.glob(".held-*"))


def test_a_plan_with_only_zero_keep_numbers_never_gets_the_keep_tag(tmp_path):
    """--keep-tag as the only rule makes restic remove every snapshot without the tag."""
    job = {"name": "z", "plan_id": "z", "uri": "/r", "env": {}, "rclone_conf": "", "paths": ["/srv/d"], "maps": [], "tags": ["plan:z"],
           "excludes": [], "iexcludes": [], "flags": [], "repo_flags": [], "host": "h", "webhook": ""}
    keep = lambda r: re.search(r"^ +KEEP=\((.*)\)$", BM.br_script({**job, "retention": r}), re.M).group(1)  # noqa: E731
    assert keep({}) == "" and "bm-held" not in keep({"keep-last": 0}) and keep({"keep-last": 3}).endswith("--keep-tag bm-held")


# ── restic-3: an append-only first destination ─────────────────────────────────────────────────────────────────────

def test_append_only_destination_is_never_marked(box):
    tmp, src, pw = box
    two = tmp / "copy"
    job, script = make("restic", "r8ao", box, append_only=True, delete_alert=5,
                       extra_repos=[{"repo": str(two), "password_file": str(pw), "mode": "copy", "keep_daily": 1}])
    for i in range(10):
        (src / f"f{i}").write_text(f"{i}")
    run(script)
    empty(src)
    (src / "one").write_text("1")
    out = run(script)
    assert "append-only" in out and not held(job) and len(held({**job, "repo": str(two)})) == 1, out[-2000:]
    h = BM.RESTIC_LOGS_DIR / ".r8ao.held"
    md5 = lambda p: __import__("hashlib").md5(str(p).encode()).hexdigest()[:12]  # noqa: E731
    assert h.read_text().split() == [md5(two)]
    h.write_text(f"{md5(job['repo'])}\n")               # (noted by an earlier version: release ended with an error every time)
    run(script, "--release-held")
    assert not BM.held_backups(job)


# ── restic-6: the pre-backup steps first, then the look at the folders ─────────────────────────────────────────────

@pytest.mark.parametrize("engine", ENGINES)
def test_a_step_may_bring_the_folder_or_fill_it(engine, box):
    tmp, src, _pw = box
    src.rmdir()
    job, script = make(engine, f"r8hook-{engine}", box)
    hook = BM.pre_hook_path(engine, job)
    hook.parent.mkdir(parents=True, exist_ok=True)
    hook.write_text(f"#!/bin/bash\nmkdir -p {shlex.quote(str(src))} && touch {shlex.quote(str(src))}/.sync && echo dump > {shlex.quote(str(src))}/db.sql\n")
    hook.chmod(0o755)
    try:
        out = run(script)
        assert "EMPTY" not in out and "ABORTED" not in out and holds(engine, job, "db.sql"), out[-1500:]
    finally:
        hook.unlink()


# ── restic-1 and -x2: what the shielded command says ───────────────────────────────────────────────────────────────

def test_errors_of_a_shielded_command_arrive(tmp_path):
    needs_ns()
    needs("rsync")
    src, dst = tmp_path / "src", tmp_path / "dst"
    for p in (src, dst):
        p.mkdir()
    (src / "keep").write_text("x")
    for i in range(3):
        (dst / f"old{i}").write_text("x")
    sc = (f"{BM.SHIELD_BASH}\nexport BM_SHIELD_PAIRS={shlex.quote(f'{src}::{src}')} BM_SHIELD_EXTRA={shlex.quote(str(dst))}\n"
          f"bm_shielded sh -c 'echo reason >&2'\nbm_shielded rsync -a --delete --max-delete=1 {shlex.quote(str(src))}/ {shlex.quote(str(dst))}/\necho rc=$?")
    r = subprocess.run(["unshare", "-rm", "bash", "-c", sc], capture_output=True, text=True, timeout=60, env={**os.environ, "LC_ALL": "C"})
    assert "rc=25" in r.stdout and "reason" in r.stderr and "Deletions stopped due to --max-delete" in r.stderr, r


def test_why_a_snapshot_view_couldnt_be_shown_is_said(tmp_path):
    b = tmp_path / "bin"
    b.mkdir()
    (b / "mount").write_text("#!/bin/sh\nexit 0\n")
    (b / "mount").chmod(0o755)
    (tmp_path / "real").mkdir()
    (tmp_path / "folder").symlink_to(tmp_path / "real")        # (swapped for a link since the snapshot: opens, and leads elsewhere)
    (tmp_path / "list").write_text(f"tank/d\t{tmp_path}/folder\t\n")
    (tmp_path / "stage").mkdir()
    r = subprocess.run(["bash", "-c", BM.SNAPVIEW_BASH + "\nbm_view_mounts; echo rc=$?"], capture_output=True, text=True, timeout=30, env={
        **os.environ, "PATH": f"{b}:{os.environ['PATH']}", "BM_VIEW_TAG": "t", "BM_VIEW_LIST": str(tmp_path / "list"), "BM_VIEW_STAGE": str(tmp_path / "stage")})
    assert "rc=97" in r.stdout and "Couldn't show the snapshot of tank/d" in r.stderr, r


# ── restic-7: a snapshot ZFS mounted by itself ─────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("inside,ok", [(".zfs/snapshot/daily", True), ("other", False)])
def test_a_looked_into_zfs_snapshot_doesnt_stop_the_view(tmp_path, inside, ok):
    """Stand-ins for zfs and findmnt: no pool here."""
    d, b = tmp_path / "data", tmp_path / "bin"
    d.mkdir()
    b.mkdir()
    (b / "findmnt").write_text(f'#!/bin/bash\ncase "$*" in\n *"-o FSTYPE --target"*) echo zfs ;;\n *"-o SOURCE --target"*) echo tank/d ;;\n'
                               f' *"-o TARGET --target"*) echo {d} ;;\n *) printf "%s zfs\\n" {d} {d}/{inside} ;;\nesac\n')
    (b / "zfs").write_text(f'#!/bin/bash\n[[ "$*" == *"-t snapshot"* ]] && exit 0\n[[ "$1" == list ]] && printf "tank/d\\t{d}\\tyes\\n"\nexit 0\n')
    for f in b.iterdir():
        f.chmod(0o755)
    r = subprocess.run(["bash", "-c", BM.SNAPVIEW_BASH + f'\n_bm_view_start bm-view-t {d}; echo "rc=$? why=$BM_VIEW_WHY"; rm -f "$BM_VIEW_LIST"'],
                       capture_output=True, text=True, timeout=30,
                       env={**os.environ, "TMPDIR": str(tmp_path), "PATH": f"{b}:{os.environ['PATH']}"})
    assert ("rc=0 why=\n" in r.stdout) == ok, r


# ── restic-5: a name that isn't UTF-8 ──────────────────────────────────────────────────────────────────────────────

def test_permissions_check_takes_a_name_that_isnt_utf8(tmp_path):
    if os.geteuid() == 0:
        pytest.skip("root can read everything")
    f = os.path.join(os.fsencode(tmp_path), b"caf\xe9.txt")
    try:
        with open(f, "w") as fh:
            fh.write("x")
    except OSError:
        pytest.skip("this disk takes only UTF-8 names")
    os.chmod(f, 0)
    res = BM.access_scan([("r", str(tmp_path))])
    assert not res["error"] and any("caf�.txt" in str(i) for i in res["items"]), res


# ── the job's own notes ────────────────────────────────────────────────────────────────────────────────────────────

def test_a_new_job_inherits_none_of_the_new_notes(tmp_path):
    names = ["emptied", "held", "holds", "hold-since.0123456789ab", "back-held.0123456789ab", "meant-empty.0123456789ab"]
    for n in names:
        (tmp_path / f".j.{n}").write_text("x")
    BM.forget_job_notes(tmp_path, "j")
    assert not list(tmp_path.iterdir())


def test_the_alert_names_the_kept_backups_by_the_ids_they_have_now(box):
    """r2-backrest-10: the backup from before is marked to be kept with a tag — and restic gives a snapshot a new id when its
    tags change. The alert named the old id, which no list shows: 'get files back from it' led nowhere."""
    import re
    tmp, src, pw = box
    usb, away = tmp / "usb", tmp / "away"
    usb.mkdir()
    for i in range(6):
        (usb / f"pic-{i}.jpg").write_text(f"{i}")
    (src / "doc.txt").write_text("x")
    job, script = make("restic", "r8ids", box, sources=[str(src), str(usb)])
    run(script)
    usb.rename(away)
    (src / "more.txt").write_text("more")
    run(script)
    away.rename(usb)
    for i in range(5):
        (usb / f"pic-{i}.jpg").unlink()
    out = run(script)
    m = re.search(r"The backup from before \(([0-9a-f ]+)\)", out)
    assert m, out[-2000:]
    env = {**os.environ, "RESTIC_REPOSITORY": job["repo"], "RESTIC_PASSWORD_FILE": str(pw)}
    ids = [x["id"] for x in json.loads(subprocess.run(["restic", "snapshots", "--json"], env=env, capture_output=True, text=True,
                                                       timeout=120).stdout)]
    for short in m.group(1).split():
        assert any(i.startswith(short) for i in ids), (short, ids)


def test_a_backup_set_aside_by_an_older_version_is_offered_for_release(box):
    """x-updating-5: an earlier version marked the backup from before (bm-held) but left no note — kept for ever, and no menu offered
    its release. The first run after the update finds it once, and notes it like today's."""
    tmp, src, pw = box
    (src / "a.txt").write_text("x")
    job, script = make("restic", "r8old", box)
    run(script)
    env = {**os.environ, "RESTIC_REPOSITORY": job["repo"], "RESTIC_PASSWORD_FILE": str(pw)}
    sid = json.loads(subprocess.run(["restic", "snapshots", "--json"], env=env, capture_output=True, text=True, timeout=120).stdout)[0]["id"]
    assert subprocess.run(["restic", "tag", "--add", "bm-held", sid], env=env, capture_output=True, timeout=120).returncode == 0
    logs = BM.RESTIC_LOGS_DIR
    for n in (".r8old.held", ".r8old.held-looked"):
        (logs / n).unlink(missing_ok=True)
    assert not BM.held_backups(job)
    (src / "b.txt").write_text("y")
    out = run(script)
    assert "an earlier version set aside" in out and BM.held_backups(job), out[-2000:]
    # released: gone from the menu, and not found again (looked for once only)
    assert "--release-held" in out
    subprocess.run(["bash", str(script), "--release-held"], check=True, capture_output=True, timeout=300)
    assert not BM.held_backups(job)
    (src / "c.txt").write_text("z")
    assert "an earlier version set aside" not in run(script) and not BM.held_backups(job)
