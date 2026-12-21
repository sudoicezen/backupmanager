"""Round 9, part 2 (2026-12-17), area "missing folders": a folder that's away or empty and what it does to old backups, one rule for
every engine, Backrest plans (native, and as an early release imported them) and Proxmox Backup; the notes about kept backups in a merge,
split or convert; breadcrumbs after a power cut. Each test runs the thing: the generated script with the real tool, or the app."""
import copy
import json
import os
import shutil
import subprocess
import time
import types

import pytest
from conftest import load_bm
from test_round8_backrest_root import Run, folder, plan_of
from test_round8_restic import ENGINES, ST, box, empty, held, holds, make, needs, run  # noqa: F401 (box: a fixture)
from test_screens import close_popups

BM = load_bm()
APP = BM.BackupManagerApp
DAY = 86400


def logs(engine):
    return BM.RESTIC_LOGS_DIR if engine == "restic" else BM.backup_logs_dir(engine)


def notes(engine, job, what):
    return sorted(logs(engine).glob(f".{job['name']}.{what}*"))


def older(files, days):
    """The skip these notes tell of began that many days earlier."""
    assert files
    for f in files:
        rows = [x.split("\t", 2) for x in f.read_text().splitlines()]
        f.write_text("".join(f"{t}\t{int(s) - days * DAY}\t{p}\n" for t, s, p in rows))


def as_2026_12_16_1(files):
    """These "it had files" notes as that version left them: empty (same date)."""
    assert files
    for f in files:
        was = f.stat().st_mtime
        f.write_text("")
        os.utime(f, (was, was))


def put(d, n, start=0):
    d.mkdir(exist_ok=True)
    for i in range(start, n):
        (d / f"{d.name}-{i}.txt").write_text(f"{d.name} {i}")


# ── the owner's choice: nothing is cleaned up while a folder is away or empty, unless the job says otherwise ──────────

@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("how", ["missing", "emptied"])
def test_old_backups_wait_for_the_folder_or_go_by_the_jobs_own_choice(engine, how, box):
    tmp, src, _pw = box
    usb = tmp / "usb"
    put(src, 3), put(usb, 3)
    job, script = make(engine, f"aw{how[0]}-{engine}", box, sources=[str(src), str(usb)] if how == "missing" else [str(usb)])
    gone = "usb-1.txt"

    def again(value):
        job["away_days"] = value
        assert (BM.generate_restic_backup_files if engine == "restic" else BM.generate_engine_backup_files)(job, ST)
    again("what?")                                  # (an imported setting that isn't one of the choices: the default)
    run(script)
    if how == "missing":
        usb.rename(tmp / "unplugged")
    else:
        empty(usb)
    for value in (None, 7):                         # (no setting, as every existing job has it; then "after 7 days", on day 0)
        again(value) if value else job.pop("away_days", None)
        (src / "new").write_text(str(value))
        run(script)
        assert holds(engine, job, gone), (value, "its last good copy was cleaned up")
        if engine != "kopia":
            assert "NOT thinned" in run(script, "--prune-only", rc=1), value
    if engine == "kopia" and how == "missing":      # (a history of its own for each folder: nothing of it goes at all)
        return
    older(notes(engine, job, "hold-since"), 8)
    out = run(script)
    assert "own choice" in out and not holds(engine, job, gone), out[-1500:]
    if engine != "kopia":
        run(script, "--prune-only")


@pytest.mark.parametrize("engine", ENGINES)
def test_keep_cleaning_up(engine, box):
    _tmp, src, _pw = box
    put(src, 3)
    job, script = make(engine, f"always-{engine}", box, away_days=-1)
    run(script)
    empty(src)
    out = run(script)
    assert "cleaned up all the same" in out and not holds(engine, job, "data-1.txt"), out[-1500:]


PLANS = ["native", "imported", "real"]


def a_plan(tmp_path, how, **more):
    """(plan, its two folders): its own paths, as an early release imported it (container paths, none of the newer keys), real paths."""
    a, b, ct = folder(tmp_path / "a"), folder(tmp_path / "b"), tmp_path / "ct"
    put(b, 3)
    if how == "native":
        shape = {"paths": [str(a), str(b)]}
    else:
        shape = {"paths": [str(ct / "a"), str(ct / "b")], "maps": [{"host": str(a), "snap": str(ct / "a")}, {"host": str(b), "snap": str(ct / "b")}]}
        if how == "real":
            shape["real_paths"] = True
    plan = plan_of(uri=str(tmp_path / "repo"), **shape, **more)
    for k in ("repo_id", "check", "alert", "timer_enabled", "max_unused") if how == "imported" else ():
        plan.pop(k)
    return plan, a, b


def cache(tmp_path, what):
    return sorted((tmp_path / "sys/var/cache/backupmanager/restic").glob(f".{what}-*"))


@pytest.mark.parametrize("how", PLANS)
def test_the_same_rule_for_backrest_plans(tmp_path, how):
    plan, _a, b = a_plan(tmp_path, how)
    r = Run(tmp_path, plan, root=how != "real")
    assert r()[0] == 0 and "b-1.txt" in r.restic("find", "b-1.txt")
    empty(b)
    r()
    plan["away_days"] = 7
    r = Run(tmp_path, plan, root=how != "real")
    out = r()[1]
    assert "NOT thinned" in out and "b-1.txt" in r.restic("find", "b-1.txt"), out[-1500:]
    older(cache(tmp_path, "hold-since"), 8)
    out = r()[1]
    assert "own choice" in out and "b-1.txt" not in r.restic("find", "b-1.txt"), out[-1500:]


# ── x-updating-3: the skip that an older version saw ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("how", ["missing", "emptied"])
@pytest.mark.parametrize("engine", ["restic", "borg", "tar", "kopia"])
def test_a_folder_away_before_the_update_and_back_after_it(engine, how, box):
    tmp, src, _pw = box
    usb = tmp / "usb"
    put(src, 2), put(usb, 12)
    job, script = make(engine, f"upd{how[0]}-{engine}", box, sources=[str(src), str(usb)] if how == "missing" else [str(usb)])
    run(script)
    if how == "missing":
        usb.rename(tmp / "unplugged")
    else:
        empty(usb)
    run(script)
    # (2026.12.16.1 knew the skip, but not "since when")
    for f in [*notes(engine, job, "hold-since"), *notes(engine, job, "emptied")]:
        f.unlink()
    as_2026_12_16_1(notes(engine, job, "had-files"))
    if how == "missing":
        (tmp / "unplugged").rename(usb)
        for i in range(2, 12):
            (usb / f"usb-{i}.txt").unlink()
    else:
        put(usb, 2)
    out = run(script)
    assert holds(engine, job, "usb-7.txt"), out[-1500:]
    if engine == "kopia" and how == "missing":
        return
    assert "from before" in out and "with warnings" in out, out[-1500:]
    run(script)
    assert holds(engine, job, "usb-7.txt")


@pytest.mark.parametrize("engine", ["restic", "borg", "tar"])
def test_the_first_run_after_the_update_holds_nothing_when_nothing_was_away(engine, box):
    _tmp, src, _pw = box
    put(src, 5)
    job, script = make(engine, f"calm-{engine}", box)
    run(script)
    as_2026_12_16_1(notes(engine, job, "had-files"))
    (src / "data-3.txt").unlink()                                 # (a file deleted on an ordinary day)
    out = run(script)
    assert "from before" not in out and "with warnings" not in out and not holds(engine, job, "data-3.txt"), out[-1500:]
    assert not notes(engine, job, "hold-since")


@pytest.mark.parametrize("how", PLANS)
@pytest.mark.parametrize("away", [True, False])
def test_the_same_for_plans(tmp_path, how, away):
    plan, _a, b = a_plan(tmp_path, how)
    r = Run(tmp_path, plan, root=how != "real")
    r()
    for f in cache(tmp_path, "had-files"):
        os.utime(f)                                               # (that version made its note at the end of the run)
    time.sleep(1.1)
    if away:
        empty(b)
        r()
        [f.unlink() for f in cache(tmp_path, "hold-since")]
        put(b, 1)
    else:
        (b / "b-2.txt").unlink()
    as_2026_12_16_1(cache(tmp_path, "had-files"))
    out = r()[1]
    kept = "b-2.txt" in r.restic("find", "b-2.txt")
    assert kept is away and ("kept for 30 days" in out) is away, out[-1500:]
    assert not cache(tmp_path, "hold-since")


# ── x-interrupted-6: a comparison that never took place ───────────────────────────────────────────────────────────────

def diff_stub(tmp, body):
    real = shutil.which("restic")
    d = tmp / "bin"
    d.mkdir(exist_ok=True)
    (d / "restic").write_text(f'#!/bin/bash\nfor a in "$@"; do if [[ "$a" == diff ]]; then {body}; fi; done\nexec {real} "$@"\n')
    (d / "restic").chmod(0o755)
    return f"{d}:{os.environ['PATH']}"


@pytest.mark.parametrize("how", ["cut off", "failed"])
def test_many_files_gone_and_the_comparison_didnt_happen(how, box, monkeypatch):
    needs("restic")
    tmp, src, _pw = box
    put(src, 60)
    job, script = make("restic", "cut-" + how.replace(" ", ""), box, delete_alert=40)
    run(script)
    run(script)
    for i in range(50):
        (src / f"data-{i}.txt").unlink()
    path = os.environ["PATH"]
    monkeypatch.setenv("PATH", diff_stub(tmp, 
        'P=$PPID; while grep -qa cut-cutoff /proc/$P/cmdline; do N=$(ps -o ppid= -p $P); kill -9 $P; P=$((N)); done; exit 9' if how == "cut off" else "exit 1"))
    time.sleep(1.1)
    r = subprocess.run(["bash", str(script)], capture_output=True, text=True, timeout=120)
    if how == "failed":
        assert r.returncode == 0 and "couldn't compare" in r.stdout and "nothing old is removed" in r.stdout, r.stdout[-1500:]
    else:
        assert r.returncode != 0
    monkeypatch.setenv("PATH", path)
    out = run(script)
    assert "50 files" in out and "set aside" in out and len(held(job)) == 1, out[-1500:]
    out = run(script)
    assert "files that were in the previous backup are gone" not in out and holds("restic", job, "data-7.txt")


def test_files_of_a_folder_thats_away_arent_gone(box):
    """The comparison was left out whenever the list of skipped folders changed, and never made up for."""
    needs("restic")
    tmp, src, _pw = box
    usb = tmp / "usb"
    put(src, 60), put(usb, 60)
    job, script = make("restic", "awaydiff", box, sources=[str(src), str(usb)], delete_alert=40)
    run(script)
    usb.rename(tmp / "unplugged")
    for i in range(50):
        (src / f"data-{i}.txt").unlink()
    out = run(script)
    assert "WARNING: 50 files" in out and held(job), out[-1500:]      # (50, not 110)


# ── r2-app-c-2 / r2-app-c-6: a merge, a split and a convert take the notes along ──────────────────────────────────────

def merger(kind, *jobs):
    st = {**copy.deepcopy(ST), ("restic_jobs" if kind == "restic" else "backup_jobs"): list(jobs)}
    app = types.SimpleNamespace(state=st)
    app._jobs_of = lambda k: APP._jobs_of(app, k)
    return app


@pytest.mark.parametrize("engine", ["restic", "borg", "tar"])
def test_a_merge_keeps_the_backup_that_was_promised_to_stay(engine, box):
    tmp, src, pw = box
    put(src, 12)
    job, script = make(engine, f"mb-{engine}", box)
    run(script)
    empty(src)
    run(script)
    put(src, 2)
    assert "from before" in run(script)
    assert BM.held_backups(job, engine)
    keep, kscript = make(engine, f"ma-{engine}", (tmp, src, pw), repo=str(tmp / "repo2"), away_days=7)
    job["away_days"] = 0
    if engine != "restic":      # (one not compared yet goes along too, with the folder written as the kept job writes it)
        job["sources"] = [str(src) + "/"]
        (logs(engine) / f".{job['name']}.hold-since.{BM.note_hash(job['repo'])}").write_text(f"1\t2\t{src}/\n")
    ok, msg = APP._merge_apply(merger(engine, keep, job), engine, keep, job, "manual", "keep", "backup")
    assert ok, msg
    assert keep["away_days"] == 0 and BM.held_backups(keep, engine)                     # (the more careful choice of the two)
    if engine != "restic":
        assert notes(engine, keep, "hold-since")[0].read_text() == f"1\t2\t{src}\n"
    run(kscript)
    run(kscript)
    assert holds(engine, job, "data-7.txt")


def test_a_merge_whose_notes_cant_go_along_is_undone(box, monkeypatch):
    needs("borg")
    tmp, src, pw = box
    put(src, 2)
    job, _s = make("borg", "nb", box)
    keep, _k = make("borg", "na", (tmp, src, pw), repo=str(tmp / "repo2"))
    h = BM.note_hash(job["repo"])
    (logs("borg") / f".nb.hold-since.{h}").write_text("1\t2\t/x\n")
    (logs("borg") / f".nb.back-held.{h}").write_text("9999999999\told\n")
    was, app, rep = copy.deepcopy(keep), merger("borg", keep, job), os.replace

    def full(a, b):
        if "back-held" in str(b):
            raise OSError(28, "No space left on device")
        return rep(a, b)
    with monkeypatch.context() as m:
        m.setattr(BM.os, "replace", full)
        ok, msg = APP._merge_apply(app, "borg", keep, job, "manual", "keep", "backup")
    assert not ok and "No space left" in msg and keep == was and job in app.state["backup_jobs"] and not notes("borg", keep, "hold-since")


def test_a_split_takes_its_own_destinations_notes_only(box, monkeypatch):
    tmp, src, _pw = box
    put(src, 1)
    job = {"name": "sp", "source": str(src), "sources": [str(src)], "repo": "/r1", "password_file": "/p", "extra_repos": [{"repo": "/r2"}, {"repo": "/r3"}]}
    BM.forget_job_notes(BM.RESTIC_LOGS_DIR, "sp"), BM.forget_job_notes(BM.RESTIC_LOGS_DIR, "sp-2")
    BM.RESTIC_LOGS_DIR.mkdir(parents=True, exist_ok=True)
    for r in ("/r1", "/r2"):
        (BM.RESTIC_LOGS_DIR / f".sp.hold-since.{BM.note_hash(r)}").write_text(f"1\t2\t{src}\n")
    (BM.RESTIC_LOGS_DIR / ".sp.held").write_text(BM.note_hash("/r2") + "\n")
    was = copy.deepcopy(job)
    with monkeypatch.context() as m:
        m.setattr(BM.os, "replace", lambda a, b: (_ for _ in ()).throw(OSError(28, "No space left on device")))
        with pytest.raises(OSError):
            BM.split_restic_dest(job, 2, {"restic_jobs": [job]})
    assert job == was and BM.held_backups(job) and not notes("restic", {"name": "sp-2"}, "h")
    new = BM.split_restic_dest(job, 2, {"restic_jobs": [job]})
    assert new["name"] == "sp-2" and BM.held_backups(new) and not BM.held_backups(job)
    assert [len(notes("restic", j, "hold-since")) for j in (job, new)] == [1, 1]


def test_roots_notes_about_a_plan_go_along(tmp_path, monkeypatch):
    """The real commands, without sudo, in a folder that stands for root's."""
    d = tmp_path / "cache"
    d.mkdir()
    a, b = plan_of("a"), plan_of("b")
    monkeypatch.setattr(BM, "BR_CACHE_DIR", str(d))
    monkeypatch.setattr(BM, "_run_quiet", lambda cmd, **k: (lambda r: (r.returncode, r.stdout + r.stderr))(
        subprocess.run(cmd[2:] if cmd[:2] == ["sudo", "-n"] else cmd, capture_output=True, text=True)))
    ha, hb = BM.br_job_hash(a), BM.br_job_hash(b)
    assert ha in BM.br_script(a)                  # (the script's own key)
    (d / f".held-{ha}-0123456789ab").touch()
    (d / f".hold-since-{ha}-0123456789ab").write_text("1\t2\t/x y\n1\t?2\t/z\n")
    (d / f".hold-since-{hb}-0123456789ab").write_text("1\t2\t/x y\n")
    (d / f".had-files-{ha}-aaaaaaaaaaaa").write_text("1\n")
    assert BM.br_notes_hand_over(a, b) == "" and (d / f".held-{hb}-0123456789ab").exists() and (d / f".had-files-{hb}-aaaaaaaaaaaa").exists()
    assert (d / f".hold-since-{hb}-0123456789ab").read_text() == "1\t2\t/x y\n1\t?2\t/z\n" and (d / f".held-{ha}-0123456789ab").exists()
    assert BM.br_not_compared(b) == ["/x y"] and BM.br_not_compared(plan_of("c")) == []
    # a merge of two plans: before root's script is installed; when it can't be, nothing is merged
    st, order = {"backrest_jobs": [a, b]}, []
    app = types.SimpleNamespace(state=st, _prime_sudo=lambda: True)
    monkeypatch.setattr(BM, "install_br_job", lambda j, pw: (order.append(("install", j.get("away_days"))), (True, ""))[1])
    monkeypatch.setattr(BM, "br_unschedule", lambda j: None)
    monkeypatch.setattr(BM, "br_runs_again", lambda j, s: None)
    monkeypatch.setattr(BM, "br_notes_hand_over", lambda x, y: (order.append((x["name"], y["name"])), "no room")[1])
    a["away_days"], was = 30, copy.deepcopy(b)
    ok, msg = APP._merge_apply(app, "backrest", b, a, "daily", "keep", "backup")
    assert not ok and msg == "no room" and b == was and order == [("a", "b")] and a in st["backrest_jobs"]
    monkeypatch.setattr(BM, "br_notes_hand_over", lambda x, y: (order.append((x["name"], y["name"])), "")[1])
    b["away_days"] = -1
    assert APP._merge_apply(app, "backrest", b, a, "daily", "keep", "backup")[0] and order[1:] == [("a", "b"), ("install", 30)]


# ── r2-backrest-5: a single file in a plan ────────────────────────────────────────────────────────────────────────────

def test_a_plan_switched_with_a_single_file_still_backs_up_its_folders(tmp_path):
    a, conf = folder(tmp_path / "a"), tmp_path / "app.conf"
    conf.write_text("x")
    run_ = Run(tmp_path, plan_of(uri=str(tmp_path / "repo"), paths=[str(a), str(conf)], real_paths=True), root=False)
    rc, out = run_()
    assert rc == 0 and run_.snaps() == [[str(a)]] and "a single file" in out and "NOT thinned" in out, out[-1500:]


def test_a_file_mapped_into_the_container_doesnt_stop_the_others(tmp_path):
    a, conf, ct = folder(tmp_path / "a"), tmp_path / "app.conf", tmp_path / "ct"
    conf.write_text("x")
    maps = [{"host": str(a), "snap": str(ct / "i")}, {"host": str(conf), "snap": str(ct / "conf")}]
    run_ = Run(tmp_path, plan_of(uri=str(tmp_path / "repo"), paths=[str(ct / "i")], maps=maps))
    rc, out = run_()
    assert rc == 0 and str(ct / "i/f") in run_.restic("ls", "latest") and f"{conf} (a single file" in out, out[-1500:]


async def test_real_paths_takes_folders_only_and_has_a_way_back(bm, tmp_path, monkeypatch):
    a, conf = folder(tmp_path / "a"), tmp_path / "app.conf"
    conf.write_text("x")
    real = plan_of("r", paths=[str(a)], real_paths=True)
    assert "is a file" in bm.br_added_problem(real, [str(conf)]) and bm.br_added_problem(real, [str(folder(tmp_path / "c"))]) is None
    monkeypatch.setattr(bm, "install_br_job", lambda j, pw: (True, ""))
    app = bm.BackupManagerApp()
    async with app.run_test() as pilot:
        await close_popups(app, pilot)
        said, menus = [], []
        app._prime_sudo = lambda: True
        app._result = lambda t, ok, x: said.append((ok, x))
        app._menu_fns = lambda t, items: menus.append(dict(items))
        app._confirm = lambda t, b, l, yes, *x, **k: yes()
        plan = plan_of("q", paths=[str(a), str(conf)])
        app._br_real_paths(plan)
        assert said[-1][0] is False and str(conf) in said[-1][1] and "real_paths" not in plan
        app._br_real_paths(real)
        next(f for label, f in menus[-1].items() if label.startswith("↩"))()
        assert "real_paths" not in real and said[-1][0] is True


# ── r2-schedules-4: Proxmox Backup ────────────────────────────────────────────────────────────────────────────────────

def test_proxmox_goes_on_without_a_folder_that_isnt_there(tmp_path, monkeypatch):
    monkeypatch.setattr(BM, "CONFIG_DIR", tmp_path / "cfg")
    bins = tmp_path / "bin"
    bins.mkdir()
    (bins / "proxmox-backup-client").write_text('#!/bin/bash\necho "$1|$*" >> "$PBS_LOG"\n[[ "$1" != backup ]] && exit 0\n'
                                                'for a in "$@"; do [[ "$a" == *.pxar:* && ! -e "${a#*:}" ]] && exit 255; done; exit 0\n')
    (bins / "findmnt").write_text("#!/bin/sh\nexit 0\n")
    for f in bins.iterdir():
        f.chmod(0o755)
    docs, usb = tmp_path / "docs", tmp_path / "usb"
    put(docs, 2), put(usb, 5)
    env = {**os.environ, "PATH": f"{bins}:{os.environ['PATH']}", "PBS_LOG": str(tmp_path / "log")}

    def go(rc=0, **kw):
        (tmp_path / "log").write_text("")
        job = {"name": "n", "sources": [str(docs), str(usb)], "repository": "u@pbs@h:d", "password_file": "/p", "keep": {"daily": 7}, **kw}
        r = subprocess.run(["bash", "-c", BM.pbs_script(job)], capture_output=True, text=True, timeout=60, env=env)
        assert r.returncode == rc, r.stdout + r.stderr
        return r.stdout, (tmp_path / "log").read_text()
    assert "prune" in go()[1]
    usb.rename(tmp_path / "away")
    out, did = go()
    assert "docs.pxar" in did and "usb.pxar" not in did and "prune" not in did and "isn't there" in out
    out, did = go(away_days=7)
    assert "prune" not in did and "for 7 days" in out
    older([tmp_path / "cfg/pbs-ok/backupmanager-pbs-n.hold-since"], 8)
    assert "prune" in go(away_days=7)[1] and "prune" in go(away_days=-1)[1]
    # back, whole: cleaned up again. Back with fewer files than it had: not for 30 days
    (tmp_path / "away").rename(usb)
    assert "prune" in go()[1]
    usb.rename(tmp_path / "away"), go(), (tmp_path / "away").rename(usb)
    (usb / "usb-1.txt").unlink()
    out, did = go()
    assert "it had 5" in out and "prune" not in did
    assert "prune" not in go()[1]
    held_ = tmp_path / "cfg/pbs-ok/backupmanager-pbs-n.back-held"
    held_.write_text("5\n")
    assert "prune" in go()[1]
    docs.rename(tmp_path / "d2"), usb.rename(tmp_path / "u2")
    out, did = go(rc=1)
    assert did == "" and "nothing to back up" in out


# ── r2-restic-steps-2: the script's options with an encrypted rclone config ───────────────────────────────────────────

@pytest.mark.parametrize("args", [["--snapshots"], ["--prune-only"], ["--release-held"], ["--restore", "latest", "OUT"]])
def test_every_option_has_the_rclone_password(args, box, monkeypatch):
    """rclone asks for it on the terminal otherwise: it hung without a word."""
    needs("restic")
    tmp, src, _pw = box
    put(src, 1)
    bins = tmp / "bin"
    bins.mkdir()
    (bins / "rclone").write_text('#!/bin/bash\n[[ -n "${RCLONE_CONFIG_PASS:-}${RCLONE_PASSWORD_COMMAND:-}" ]] && echo yes >> "$ASKED" || echo no >> "$ASKED"\n')
    (bins / "rclone").chmod(0o755)
    monkeypatch.setattr(BM, "RCLONE_PASS_FILE", tmp / "rclone.pass")
    (tmp / "rclone.pass").write_text("secret-1\n")
    (tmp / "rclone.pass").chmod(0o600)
    _job, script = make("restic", "rcl", box, repo="rclone:nas:x")
    env = {k: v for k, v in os.environ.items() if not k.startswith("RCLONE_")}
    subprocess.run(["bash", str(script), *(a.replace("OUT", str(tmp / "out")) for a in args)], capture_output=True, text=True, timeout=120,
                   env={**env, "PATH": f"{bins}:{env['PATH']}", "ASKED": str(tmp / "asked")})
    if args != ["--release-held"]:      # (nothing is set aside: it may have nothing to ask)
        assert (tmp / "asked").exists()
    assert "no" not in ((tmp / "asked").read_text().split() if (tmp / "asked").exists() else [])


# ── x-journeys-2: a new folder for Kopia ──────────────────────────────────────────────────────────────────────────────

def test_kopias_folder_every_case(tmp_path, monkeypatch):
    real = lambda p: str(tmp_path) + p      # noqa: E731
    on: set = set()
    tab: list = []
    isdir, exists, mkdir, listdir = os.path.isdir, os.path.exists, os.mkdir, os.listdir
    ours = ("/mnt/", "/media/", "/run/media/", "/backups")
    monkeypatch.setattr(BM.os.path, "ismount", lambda p: str(p) in on | {"/"})
    monkeypatch.setattr(BM.os.path, "isdir", lambda p: isdir(real(p)) if str(p).startswith(ours) else isdir(p))
    monkeypatch.setattr(BM.os.path, "exists", lambda p: exists(real(p)) if str(p).startswith(ours) else exists(p))
    monkeypatch.setattr(BM.os, "mkdir", lambda p, *a: mkdir(real(p) if str(p).startswith(ours) else p, *a))
    monkeypatch.setattr(BM.os, "listdir", lambda p=".": listdir(real(p)) if str(p).startswith(ours) else listdir(p))
    monkeypatch.setattr(BM, "fstab_mount_points", lambda: tab)
    for repo, mounted, full, fstab, made in [
            ("/media/alex/DISK/backups/pc", "/media/alex/DISK", False, [], True),        # (the finding: a new, empty folder on the drive)
            ("/media/alex/DISK/pc", "/media/alex/DISK", False, [], True),
            ("/media/alex/DISK/backups/pc", "", False, [], False),                       # (unplugged: its empty folder)
            ("/mnt/usb/pc", "", False, [], False),
            ("/mnt/usb/a/b/pc", "/mnt/usb", False, [], True),
            ("/mnt/nas/share/pc", "", False, [], False),
            ("/mnt/big/pc", "", True, [], True),                                         # (a plain folder of yours with things in it)
            ("/mnt/big/pc", "", True, ["/mnt/big"], False),                              # (…where /etc/fstab puts a disk)
            ("/mnt/big/pc", "/mnt/big", False, ["/mnt/big"], True),
            ("/backups/pc", "", False, [], True)]:
        shutil.rmtree(tmp_path, ignore_errors=True)
        par = os.path.dirname(real(repo))
        os.makedirs(par)
        if full:
            (BM.Path(par) / "x").write_text("")
        on.clear()
        on.update({mounted} - {""})
        tab[:] = fstab
        left = BM.kopia_make_local_folders({"engine": "kopia", "name": "k", "repo": repo})
        assert (left == []) is made and isdir(real(repo)) is made, (repo, mounted, full, fstab)


# ── r2-engines-snap-3: what can't be read ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.skipif(os.geteuid() == 0, reason="root reads everything")
def test_the_access_check_looks_through_a_link_and_at_odd_names(tmp_path):
    d, link = tmp_path / "d", tmp_path / "link"
    put(d, 1)
    for n in ("secret", "tab\there"):
        (d / n).write_text("x")
        (d / n).chmod(0)
    link.symlink_to(d)
    for mode in "rw":
        assert sorted(os.path.basename(i["path"]) for i in BM.access_scan([(mode, str(link))])["items"]) == ["secret", "tab\there"], mode
    job = {"name": "j", "source": str(link), "sources": [str(link)], "repo": "/r"}
    for kind in ENGINES:        # (a backup skips a link: say that, not what's behind it)
        text, n = BM.access_report_text(kind, job, BM.access_scan(BM.job_access_targets(kind, job)))
        assert n == 1 and "A link to a folder" in text and str(d) in text


# ── breadcrumbs: r2-shares-1 and arena-power-10 ───────────────────────────────────────────────────────────────────────

@pytest.fixture()
def disks(tmp_path, monkeypatch):
    """A findmnt that says which disk a folder is on: what's written in its .disk file, else the system's."""
    d = tmp_path / "fm"
    d.mkdir()
    (d / "findmnt").write_text('#!/bin/bash\nP="${@: -1}"\nU=$(cat "$P/.disk" 2>/dev/null || echo SYSTEM)\n'
                               'case "$*" in *" UUID "*) echo "$U" ;; *" FSTYPE "*) echo ext4 ;; *" FSROOT "*) echo / ;; esac\nexit 0\n')
    (d / "findmnt").chmod(0o755)
    monkeypatch.setenv("PATH", f"{d}:{os.environ['PATH']}")

    def drive(path, name):
        path.mkdir(exist_ok=True)
        (path / ".disk").write_text(name)
        return path
    return drive


def tar_job(box, disks, name):
    tmp, src, _pw = box
    put(src, 3)
    usb = disks(tmp / "usb", "USB-1")
    job, script = make("tar", name, box, repo=str(usb))
    run(script)
    return job, script, usb, usb / BM.CRUMB_NAME


def archives(d):
    return [f for f in d.glob("*.tar.*") if not f.name.endswith(".partial")]


def test_a_rewrite_with_the_drive_unplugged_leaves_its_bare_folder_alone(box, disks):
    job, script, usb, crumb = tar_job(box, disks, "bare")
    cid = BM.crumb_read(str(usb))["id"]
    usb.rename(box[0] / "unplugged")
    usb.mkdir()                                              # (the mount folder, on this computer's own disk)
    assert BM.generate_engine_backup_files(job, ST)[0]
    assert not crumb.exists() and "wrong or missing drive" in run(script, rc=1) and archives(usb) == []
    # and a sync's other side, through the same function
    sync = {"id": "s", "source": str(box[1]), "dest": str(usb), "crumbs": [{"path": str(usb), "id": cid, "role": "destination"}]}
    BM.ensure_job_crumbs("sync", sync)
    assert not crumb.exists()
    usb.rmdir()
    (box[0] / "unplugged").rename(usb)
    BM.generate_engine_backup_files(job, ST)
    run(script)
    assert len(archives(usb)) == 1


@pytest.mark.parametrize("how", ["empty", "zeros", "gone"])
@pytest.mark.parametrize("engine", ["tar", "restic", "borg"])
def test_a_breadcrumb_lost_in_a_power_cut_comes_back(engine, how, box, disks):
    tmp, src, _pw = box
    put(src, 3)
    usb = disks(tmp / "usb", "USB-1")
    repo = usb if engine == "tar" else usb / "repo"
    job, script = make(engine, f"cutc-{engine}-{how}", box, repo=str(repo))
    run(script)
    run(script)
    if engine != "tar":
        disks(repo, "USB-1")
        run(script)                                          # (where it is, is noted at every good look)
    crumb = repo / BM.CRUMB_NAME
    cid = BM.crumb_read(str(repo))["id"]
    crumb.unlink()
    if how != "gone":
        crumb.write_bytes(b"" if how == "empty" else bytes(300))
    out = run(script)
    assert "written again" in out and BM.crumb_read(str(repo))["id"] == cid
    # the app's own way there
    crumb.write_bytes(b"")
    BM.ensure_job_crumbs(engine, job)
    assert BM.crumb_read(str(repo))["id"] == cid


@pytest.mark.parametrize("there", ["another drive, empty breadcrumb", "another drive, its archives", "bare folder, empty breadcrumb", "same drive, nothing of ours",
                                   "unknown disk", "older note"])
def test_a_wrong_drive_is_still_refused(there, box, disks):
    tmp = box[0]
    job, script, usb, crumb = tar_job(box, disks, "wrong")
    seen = BM.CRUMB_STATE_DIR / f"{BM.crumb_read(str(usb))['id']}.seen"
    mine = archives(usb)[0].name
    usb.rename(tmp / "right")
    disks(usb, {"another": "USB-2", "bare": "SYSTEM", "unknown": ""}.get(there.split()[0], "USB-1"))
    if there != "same drive, nothing of ours":
        (usb / mine).write_text("x")
    if "empty breadcrumb" in there or there in ("unknown disk", "older note"):
        crumb.write_text("")
    if there == "unknown disk":
        seen.write_text("")
    if there == "older note":                                # (of before 2026-12-17: it doesn't say which disk)
        seen.write_text("")
    BM.generate_engine_backup_files(job, ST)
    assert BM.crumb_read(str(usb)) is None
    assert "wrong or missing drive" in run(script, rc=1) and len(archives(usb)) <= 1


def test_the_breadcrumb_is_on_the_drive_before_the_note_about_it(box, disks, monkeypatch):
    """A `sync` that writes down what there is when it's asked: the note never comes first."""
    tmp, src, _pw = box
    put(src, 1)
    usb = tmp / "usb"
    real = shutil.which("sync")
    (tmp / "fm/sync").write_text(f'#!/bin/bash\necho "$* | $(ls -A "{BM.CRUMB_STATE_DIR}" 2>/dev/null | tr "\\n" " ")" >> "{tmp}/synced"\nexec {real} "$@"\n')
    (tmp / "fm/sync").chmod(0o755)
    job, script = make("tar", "order", box, repo=str(usb))             # (its folder is made by the first run: the script writes the breadcrumb)
    cid = next(c["id"] for c in job["crumbs"] if c["role"] == "destination")
    run(script)
    rows = [x for x in (tmp / "synced").read_text().splitlines() if BM.CRUMB_NAME in x.split(" | ")[0]]
    assert rows and all(f"{cid}.seen" not in x.split(" | ")[1] for x in rows) and (BM.CRUMB_STATE_DIR / f"{cid}.seen").exists()
    # Python's side: both the file and its name
    did, fsync = [], os.fsync
    monkeypatch.setattr(BM.os, "fsync", lambda fd: (did.append((os.readlink(f"/proc/self/fd/{fd}"), (BM.CRUMB_STATE_DIR / "r9order.seen").exists())), fsync(fd)))
    other = folder(tmp / "other")
    (BM.CRUMB_STATE_DIR / "r9order.seen").unlink(missing_ok=True)       # (an earlier run's record of this job name: not this one's)
    assert BM.crumb_write(str(other), "r9order", "source", ["x"])
    assert [(os.path.basename(p).replace(".tmp", ""), s) for p, s in did] == [(BM.CRUMB_NAME, False), ("other", False)]


def test_the_doctor_takes_a_folder_without_its_breadcrumb(box, disks, monkeypatch):
    job, script, usb, crumb = tar_job(box, disks, "doc")
    BM.CRUMB_STATE_DIR.joinpath(f"{BM.crumb_read(str(usb))['id']}.seen").write_text("")
    shutil.rmtree(usb)
    disks(usb, "USB-NEW")                                    # (a new, empty drive, on purpose)
    run(script, rc=1)
    monkeypatch.setattr(BM, "save_state", lambda st: None)
    said, menu, asked = [], {}, []
    app = types.SimpleNamespace(state={**ST, "backup_jobs": [job]}, refresh_all=lambda: None, _doctor_run=lambda: None,
                                _result=lambda t, ok, x: said.append((ok, x)), _menu_fns=lambda t, items: menu.update(dict(items)),
                                _confirm=lambda t, b, l, yes, **k: (asked.append(b), yes()))
    app._crumb_put_back = types.MethodType(APP._crumb_put_back, app)
    APP._crumb_show(app, BM.crumb_problems(app.state), {})
    next(f for label, f in menu.items() if "right drive" in label)()
    assert said[-1][0] is True and "own disk" in asked[0] and BM.crumb_problems(app.state) == []
    run(script)
    assert len(archives(usb)) == 1


# ── arena-power-7: half archives ──────────────────────────────────────────────────────────────────────────────────────

def test_the_note_about_a_half_archive_survives_the_cut(box, disks):
    tmp, src, _pw = box
    job, script, usb, _c = tar_job(box, disks, "halves")
    real = shutil.which("sync")
    # (what a power cut leaves of the note: what had been handed to the disk by then)
    (tmp / "fm/sync").write_text(f'#!/bin/bash\nfor a; do [[ "$a" == *.made.*.partial ]] && cp -- "$a" "{tmp}/on-disk"; done\nexec {real} "$@"\n')
    (tmp / "fm/sync").chmod(0o755)
    (tmp / "fm/tar").write_text(f'#!/bin/bash\n[[ -e "{tmp}/cut" ]] || exec {shutil.which("tar")} "$@"\necho half\nkill -9 $PPID\nexit 9\n')
    (tmp / "fm/tar").chmod(0o755)
    (tmp / "cut").touch()
    time.sleep(1.1)
    subprocess.run(["bash", str(script)], capture_output=True, timeout=60)
    time.sleep(0.5)
    half = list(usb.glob("*.partial"))
    assert len(half) == 1 and (tmp / "on-disk").read_text().strip() == half[0].name
    note = next(iter(BM.backup_logs_dir("tar").glob(".halves.made.*.partial")))
    # one that couldn't be removed isn't forgotten for the next one
    (tmp / "cut").unlink()
    note.write_text(f"halves-2026-01-01_01-01-01.tar.zst.partial\n{half[0].name}\n")
    (usb / "halves-2026-01-01_01-01-01.tar.zst.partial").mkdir()
    run(script)
    assert not half[0].exists() and "halves-2026-01-01" in note.read_text()
    # one nobody noted (from before, or another computer's) is named, and left alone
    old = usb / "halves-2025-01-01_01-01-01.tar.zst.partial"
    old.write_text("x")
    os.utime(old, (1, 1))
    assert old.name in run(script) and old.exists()


# ── the forms ─────────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("engine", ["borg", "backrest", "pbs"])
async def test_the_choice_is_in_the_jobs_advanced_window(bm, engine, tmp_path, monkeypatch):
    monkeypatch.setattr(bm, "install_br_job", lambda j, pw: (True, ""))
    monkeypatch.setattr(bm, "install_pre_hook", lambda *a, **k: (True, ""))
    monkeypatch.setattr(bm, "install_pbs_job", lambda j: (True, ""))
    which = bm.shutil.which
    monkeypatch.setattr(bm.shutil, "which", lambda n, *a, **k: "/usr/bin/x" if n == "proxmox-backup-client" else which(n, *a, **k))
    app = bm.BackupManagerApp()
    async with app.run_test(size=(150, 50)) as pilot:
        await close_popups(app, pilot)
        app._prime_sudo = lambda: True
        saved = []
        if engine == "borg":
            app._save_backup_entry = lambda e, v, ex: saved.append(v["adv"])
            app._open_backup_job_modal("borg", {"name": "b", "engine": "borg", "repo": "/r", "source": "/tmp", "sources": ["/tmp"], "password_file": str(tmp_path / "pw")})
        elif engine == "backrest":
            plan = plan_of("docs", paths=[str(tmp_path)])
            app.state["backrest_jobs"] = [plan]
            app._br_edit(plan)
        else:
            app._srv_pbs_new()
        await pilot.pause(0.4)
        form = app.screen
        if engine == "pbs":
            form.query_one("#f-pw", bm.Input).value = "x"
            form.query_one("#f-src").text = str(tmp_path)
        form.query_one("#f-advanced", bm.Button).press()
        await pilot.pause(0.4)
        assert app.screen is not form and app.screen.collect()["adv_away_days"] == "0"
        app.screen.query_one("#f-adv_away_days", bm.Select).value = "30"
        app.screen.query_one("#form-ok", bm.Button).press()
        await pilot.pause(0.4)
        assert app.screen is form and "Your own choice" in str(form.query_one("#f-advanced-status", bm.Label).render())
        form.query_one("#form-ok", bm.Button).press()
        await pilot.pause(0.6)
    got = saved[0] if engine == "borg" else plan if engine == "backrest" else app.state["pbs_jobs"][0]
    assert got["away_days"] == 30


def test_every_engine_and_plan_writes_the_choice(box):
    """One value, read the same way: nothing set is "until it's back"."""
    for v, want in ((None, 0), (30, 30), (-1, -1), ("30", 0), (5, 0)):
        more = {} if v is None else {"away_days": v}
        texts = [BM.br_script(plan_of(**more)), BM.pbs_script({"name": "n", "sources": ["/a"], "repository": "r", "password_file": "/p", **more})]
        for e in ENGINES:
            job = {"name": "w", "engine": e, "source": str(box[1]), "sources": [str(box[1])], "password_file": str(box[2]), "repo": str(box[0] / "r"),
                   "schedule": "manual", **more}
            (BM.generate_restic_backup_files if e == "restic" else BM.generate_engine_backup_files)(job, ST)
            texts.append(BM.backup_script_path(e, "w").read_text())
        for t in texts:
            assert f"AWAY_DAYS={want} " in t


# ── the second look at these fixes (2026-12-17) ───────────────────────────────────────────────────────────────────────

def kill_after(tmp, tool, word):
    """A PATH where this tool does its work at the step `word`, and the script that asked for it is killed right then."""
    real, d = shutil.which(tool), tmp / "killbin"
    d.mkdir(exist_ok=True)
    (d / tool).write_text(f'#!/bin/bash\n{real} "$@"; R=$?\nfor a in "$@"; do [[ "$a" == {word} ]] || continue\n'
                          '    P=$PPID; while tr "\\0" " " < /proc/$P/cmdline | grep -qE "restic-backup-|-backup-|plan[.]sh"; do '
                          'N=$(ps -o ppid= -p $P); kill -9 $P; P=$((N)); done\ndone\nexit $R\n')
    (d / tool).chmod(0o755)
    return f"{d}:{os.environ['PATH']}"


@pytest.mark.parametrize("engine", ["restic", "borg"])
def test_a_run_killed_while_a_folder_was_away_still_counts_as_one(engine, box, monkeypatch):
    """The skip was noted only after the backup: killed in between, the next run compared nothing and removed the last good copy."""
    tmp, src, _pw = box
    usb = tmp / "usb"
    put(src, 2), put(usb, 12)
    job, script = make(engine, f"killed-{engine}", box, sources=[str(src), str(usb)])
    run(script)
    usb.rename(tmp / "unplugged")
    path = os.environ["PATH"]
    monkeypatch.setenv("PATH", kill_after(tmp, engine, "backup" if engine == "restic" else "create"))
    time.sleep(1.1)
    assert subprocess.run(["bash", str(script)], capture_output=True, timeout=120).returncode != 0
    monkeypatch.setenv("PATH", path)
    (tmp / "unplugged").rename(usb)
    for i in range(2, 12):
        (usb / f"usb-{i}.txt").unlink()
    out = run(script)
    assert "from before" in out and holds(engine, job, "usb-7.txt"), out[-1500:]


@pytest.mark.parametrize("how", PLANS)
def test_a_plans_run_killed_while_a_folder_was_away_still_counts_as_one(tmp_path, how):
    plan, _a, b = a_plan(tmp_path, how)
    r = Run(tmp_path, plan, root=how != "real")
    r()
    empty(b)
    path, r.env["PATH"] = r.env["PATH"], kill_after(tmp_path, "restic", "backup")
    r()
    r.env["PATH"] = path
    put(b, 1)
    out = r()[1]
    assert "kept for 30 days" in out and "b-2.txt" in r.restic("find", "b-2.txt"), out[-1500:]


def test_links_in_a_folder_thats_away_dont_hide_files_that_are_gone(box):
    """restic's list of what's gone names links too, its count of files doesn't: they were taken off the files of the other folders."""
    needs("restic")
    tmp, src, _pw = box
    usb = tmp / "usb"
    put(src, 60), put(usb, 1)
    for i in range(30):
        (usb / f"link-{i}").symlink_to("usb-0.txt")
    job, script = make("restic", "linkdiff", box, sources=[str(src), str(usb)], delete_alert=40)
    run(script)
    usb.rename(tmp / "unplugged")
    for i in range(50):
        (src / f"data-{i}.txt").unlink()
    out = run(script)
    assert "WARNING: 50 files" in out and held(job), out[-1500:]


def test_a_second_destination_isnt_compared_with_a_backup_of_long_ago(box):
    """The first one away now and then: the second is looked at instead. Its last comparison was months back, the ones since were made
    with the first destination: files deleted over that time, a few a day, aren't "gone since the previous backup"."""
    needs("restic")
    tmp, src, pw = box
    put(src, 60)
    job, script = make("restic", "twodest", box, delete_alert=40, keep_last=20, extra_repos=[{"repo": str(tmp / "repo2"), "password_file": str(pw), "keep_last": 20}])
    run(script)

    def first(there):
        (tmp / "repo").rename(tmp / "repo.away") if not there else (tmp / "repo.away").rename(tmp / "repo")
    first(False)
    run(script, rc=1)
    run(script, rc=1)                       # (compared there)
    first(True)
    for n in range(0, 50, 25):
        for i in range(n, n + 25):
            (src / f"data-{i}.txt").unlink()
        run(script)
    first(False)
    out = run(script, rc=1)
    assert "files that were in the previous backup are gone" not in out, out[-1500:]


def test_a_converted_plan_keeps_its_choice():
    for v in (30, -1):
        assert BM.br_convert_job(plan_of(away_days=v), {"restic_jobs": []})["away_days"] == v


def test_a_plans_notes_that_cant_be_read_arent_taken_for_none(monkeypatch):
    monkeypatch.setattr(BM, "_run_quiet", lambda cmd, **k: (1, "sudo: a password is required"))
    assert BM.br_not_compared(plan_of()) is None
    run_ = {"notes": [], "written": [], "was_on": False}
    assert "couldn't be looked at" in APP._br_convert_steps(types.SimpleNamespace(state={}), plan_of(), {"name": "x"}, run_)


def test_a_merge_with_the_drive_unplugged_doesnt_forget_its_breadcrumb(box, disks, monkeypatch):
    """The folded-in job's files are removed while the settings on the disk don't name its destination under the other job yet: "there must be a
    breadcrumb" was forgotten, and the merged job wrote into the bare folder on this computer's own disk."""
    job, _script, usb, _c = tar_job(box, disks, "fold")
    keep, kscript = make("tar", "into", box, repo=str(box[0] / "repo2"))
    usb.rename(box[0] / "unplugged")
    disks(usb, "SYSTEM")
    state = box[0] / "state.json"
    state.write_text(json.dumps({**ST, "backup_jobs": [keep, job]}))
    monkeypatch.setattr(BM, "STATE_FILE", state)
    ok, msg = APP._merge_apply(merger("tar", keep, job), "tar", keep, job, "manual", "keep", "backup")
    assert ok, msg
    assert "wrong or missing drive" in run(kscript, rc=1) and archives(usb) == []
