"""Round 9 of the review, area "convert and steps": a plan becomes a normal job whole or not at all, every job made out of another gets its
steps and limits, a put-back that fails is said, root's steps test asks first, a real name as an exclude is a name."""
import asyncio
import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import pytest
from conftest import load_bm

BM = load_bm()
pytestmark = pytest.mark.filterwarnings("ignore")
LIMITS = {"up_kib": 500, "window": "22-6", "battery": True, "auto_unlock": True, "low_priority": True}


def _need(tool: str) -> None:
    if not shutil.which(tool):
        pytest.skip(f"{tool} isn't installed")


async def _until(pilot, cond, secs: float = 60) -> None:
    end = time.time() + secs
    while not cond() and time.time() < end:
        await pilot.pause(0.1)
    assert cond()


@pytest.fixture()
def places(tmp_path, monkeypatch):
    """Scripts, units, hooks and passwords in a folder of this test; systemd says yes to everything."""
    for n in ("SCRIPTS_DIR", "SYSTEMD_USER_DIR", "RESTIC_LOGS_DIR", "HOOKS_DIR", "RESTIC_SECRETS_DIR"):
        monkeypatch.setattr(BM, n, tmp_path / n)
        (tmp_path / n).mkdir()
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a, **k: (True, ""))
    monkeypatch.setattr(BM, "_run_quiet", _real_quiet)
    monkeypatch.setattr(BM, "br_not_compared", lambda j: [])      # (root's notes, through sudo)
    return tmp_path


_real_quiet = BM._run_quiet


def _plan(tmp: Path, **more) -> dict:      # (the shape an early release saved, on the real folders)
    return {"name": "docs", "plan_id": "docs", "uri": str(tmp / "repo"), "env": {}, "rclone_conf": "", "paths": [str(tmp / "data")],
            "maps": [], "tags": ["plan:docs"], "excludes": [], "iexcludes": [], "flags": [], "repo_flags": [], "schedule": "daily",
            "retention": {"keep-daily": 7}, "host": "backrest", "webhook": "", "real_paths": True, **more}


def _files(tmp: Path) -> list[str]:
    return sorted(str(p.relative_to(tmp)) for n in ("SCRIPTS_DIR", "SYSTEMD_USER_DIR", "HOOKS_DIR", "RESTIC_SECRETS_DIR")
                  for p in (tmp / n).rglob("*") if p.is_file() and "docs" in p.name)      # (the app's own daily timers may land there too)


def _repo(tmp: Path, *folders: Path) -> dict:
    env = {**os.environ, "RESTIC_REPOSITORY": str(tmp / "repo"), "RESTIC_PASSWORD": "pw-123", "RESTIC_CACHE_DIR": str(tmp / "cache")}
    subprocess.run(["restic", "init"], env=env, check=True, capture_output=True, timeout=60)
    for f in folders:
        subprocess.run(["restic", "backup", "--host", "backrest", "--tag", "plan:docs", str(f)], env=env, check=True, capture_output=True,
                       timeout=60)
    return env


# ----- the convert, start to end, through its real buttons -----
@pytest.mark.parametrize("marked", [False, True])
async def test_convert_takes_everything_along(bm, places, monkeypatch, marked):
    """Nothing unreadable (the button did nothing), a step, limits; the folder has a .sync marker or not."""
    _need("restic")
    tmp = places
    (tmp / "data").mkdir()
    (tmp / "data" / "a.txt").write_text("a")
    if marked:
        assert BM.ensure_sync_marker(str(tmp / "data"))[0]
    _repo(tmp, tmp / "data")
    plan = _plan(tmp, limits=LIMITS, pre_strict=True, timer_enabled=True,
                 pre_steps=[{"type": "command", "label": "mark", "command": f"echo ran >> '{tmp}/step ran'"}])
    states = []
    monkeypatch.setattr(bm, "install_br_job", lambda j, pw: (states.append(j["timer_enabled"]), (True, ""))[1])
    monkeypatch.setattr(bm, "br_convert_secret_bytes", lambda d: (b"pw-123\n", b""))
    app = bm.BackupManagerApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.pause(0.4)
        while len(app.screen_stack) > 1:
            app.pop_screen()
        shown, markers = [], []
        app._prime_sudo = lambda: True
        app._show_text = lambda t, x: shown.append((t, x))
        app._job_markers = lambda kind, job, after_save=False: markers.append((kind, job["name"], after_save))
        app.state["backrest_jobs"] = [plan]
        draft = bm.br_convert_job(plan, app.state)
        app._br_convert_review(plan, draft, {"items": [], "path": []}, [(plan, True, "", [str(tmp / "data")])], ("fine", 0))
        await pilot.pause(0.3)
        app.screen.query_one("#form-ok", bm.Button).press()
        await _until(pilot, lambda: isinstance(app.screen, bm.AgreeModal))
        app.screen.query_one("#agree-input", bm.Input).value = "I agree"
        await pilot.pause(0.2)
        app.screen.query_one("#agree-ok", bm.Button).press()
        await _until(pilot, lambda: markers and shown)
        job = app.state["restic_jobs"][0]
    assert states == [False] and plan["converted_to"] == "docs" and "converting" not in plan
    assert markers == [("restic", "docs", True)] and shown[0][0] == "🔄 Converted"
    assert ("doesn't run yet" in shown[0][1] and str(tmp / "data") in shown[0][1]) is not marked
    assert job["limits"] == LIMITS
    lim = (tmp / "HOOKS_DIR" / "restic-backup-docs.limits.sh").read_text()
    assert "--limit-upload 500" in lim and (tmp / "HOOKS_DIR" / "restic-backup-docs.unlock").exists()
    r = subprocess.run(["bash", str(tmp / "SCRIPTS_DIR" / "restic-backup-docs.sh")], capture_output=True, text=True, timeout=120, env={
        **os.environ, "BM_MANUAL": "1", "RESTIC_CACHE_DIR": str(tmp / "cache")})
    if marked:
        assert r.returncode == 0 and (tmp / "step ran").read_text() == "ran\n", r.stdout[-1500:] + r.stderr[-500:]
    else:
        assert r.returncode == 1


@pytest.mark.parametrize("why", ["steps", "limits", "full disk", "script", "timer"])
async def test_a_convert_that_fails_leaves_no_half_job(bm, places, monkeypatch, why):
    tmp = places
    plan = _plan(tmp, limits=LIMITS, pre_steps=[{"type": "command", "label": "x", "command": "true"}])
    states = []
    monkeypatch.setattr(bm, "install_br_job", lambda j, pw: (states.append(j["timer_enabled"]), (True, ""))[1])
    monkeypatch.setattr(bm, "br_convert_secret_bytes", lambda d: (b"pw-123\n", b""))
    run0 = bm.subprocess.run
    monkeypatch.setattr(bm.subprocess, "run", lambda c, *a, **k: bm.subprocess.CompletedProcess(c, 0, "", "") if c[:2] == ["restic", "tag"]
                        else run0(c, *a, **k))

    def full(*a, **k):
        raise OSError(28, "No space left on device")
    if why == "steps":
        monkeypatch.setattr(bm, "pre_hook_script", full)
    elif why == "limits":
        monkeypatch.setattr(bm, "limits_script", full)
    elif why == "full disk":
        fdopen = bm.os.fdopen      # (the password's copy: only there)
        monkeypatch.setattr(bm.os, "fdopen", lambda fd, *a, **k: full() if "RESTIC_SECRETS_DIR" in os.readlink(f"/proc/self/fd/{fd}") else
                            fdopen(fd, *a, **k))
    elif why == "script":
        monkeypatch.setattr(bm, "check_script_again", full)
    else:
        monkeypatch.setattr(bm, "run_systemctl_user", lambda *a, **k: ("enable" not in a, "no"))
    app = bm.BackupManagerApp()
    async with app.run_test() as pilot:
        said = []
        app._result = lambda t, ok, x: said.append((t, ok, x))
        app.state["backrest_jobs"] = [plan]
        with monkeypatch.context() as m:
            m.setattr(bm, "save_state", lambda st: None)
            await asyncio.to_thread(app._br_convert_work, plan, bm.br_convert_job(plan, app.state))
        await pilot.pause()
        assert states == [False, True] and plan["timer_enabled"] is True and "converting" not in plan and "converted_to" not in plan
        assert app.state.get("restic_jobs", []) == [] and _files(tmp) == []
        assert said and not said[0][1] and "Nothing was changed" in said[0][2]


async def test_a_plan_that_cant_be_switched_on_again_is_said(bm, places, monkeypatch):
    """sudo forgot the password while the snapshots were tagged: the plan is off, and "nothing was changed" was said."""
    tmp = places
    plan = _plan(tmp)
    answers = [(True, ""), (False, "sudo: a password is required"), (True, "")]
    monkeypatch.setattr(bm, "install_br_job", lambda j, pw: answers.pop(0))
    monkeypatch.setattr(bm, "br_convert_secret_bytes", lambda d: (None, b""))
    app = bm.BackupManagerApp()
    async with app.run_test() as pilot:
        menus, said = [], []
        app._menu_fns = lambda t, items: menus.append((t, items))
        app._result = lambda t, ok, x: said.append((ok, x))
        app._prime_sudo = lambda: True
        app.state["backrest_jobs"] = [plan]
        await asyncio.to_thread(app._br_convert_work, plan, bm.br_convert_job(plan, app.state))
        await pilot.pause()
        assert not said and "still switched OFF" in menus[0][0] and "a password is required" in menus[0][0]
        assert plan["timer_enabled"] is False and plan["converting"] == "docs"
        row = [r for r in bm.doctor_checks(app.state) if "cut off half-way" in r["problem"]]
        assert row
        menus[0][1][0][1]()      # (switch it back on now)
        assert plan["timer_enabled"] is True and "converting" not in plan and said[0][0]
    # (switched on by hand, as the Doctor says: its row goes)
    st = {**json.loads(json.dumps(BM.DEFAULT_STATE)), "backrest_jobs": [{**plan, "converting": "docs", "timer_enabled": True}]}
    assert not [r for r in BM.doctor_checks(st) if "cut off half-way" in r["problem"]]


# ----- a repository with files of root's: restic skips them and ends well -----
def test_a_repository_with_unreadable_backups_isnt_fine(places, monkeypatch):
    _need("restic")
    if os.geteuid() == 0:
        pytest.skip("root reads everything")
    tmp = places
    for n in ("data", "two"):
        (tmp / n).mkdir()
        (tmp / n / "f").write_text(n)
    _repo(tmp, tmp / "data", tmp / "two")
    (tmp / "repo" / "lost+found").mkdir()
    (tmp / "repo" / "lost+found").chmod(0)      # (a repository at the top of a disk)
    (tmp / "pw").write_text("pw-123\n")
    monkeypatch.setenv("RESTIC_CACHE_DIR", str(tmp / "cache2"))
    args = (str(tmp / "repo"), str(tmp / "pw"), "", "backrest", "plan:docs")
    ctx = {"kind": "restic", "repo": args[0], "pass_file": args[1]}
    try:
        assert BM.br_convert_probe(*args)[0] and BM.snap_list(ctx)[1] == ""
        newest = sorted((tmp / "repo" / "snapshots").iterdir(), key=lambda p: p.stat().st_mtime)[-1]
        newest.chmod(0)
        ok, why, _p = BM.br_convert_probe(*args)
        assert not ok and "sudo chown -R" in why and str(newest) in why
        newest.chmod(0o600)
        (tmp / "repo" / "locks").chmod(0o500)
        assert "not write" in BM.br_convert_probe(*args)[1]
    finally:
        (tmp / "repo" / "locks").chmod(0o700)
        (tmp / "repo" / "lost+found").chmod(0o700)


def test_a_snapshot_list_with_some_missing_says_so(tmp_path, monkeypatch):
    """What restic 0.16 does with one it can't read, without its minute of tries (seen for real with a file of mode 0)."""
    (tmp_path / "restic").write_text("#!/bin/sh\necho '[{\"id\":\"aa\",\"short_id\":\"aa\",\"time\":\"2026-01-01T00:00:00Z\"}]'\n"
                                     "echo \"$SAY\" >&2\n")
    (tmp_path / "restic").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    ctx = {"kind": "restic", "repo": "sftp:nas:/r", "pass_file": "/p"}
    bad = 'Ignoring "bb": open /r/snapshots/bb: permission denied'
    monkeypatch.setenv("SAY", bad)
    snaps, note = BM.snap_list(ctx)
    assert len(snaps) == 1 and bad in note
    assert BM.br_convert_probe("sftp:nas:/r", "/p", "", "", "") == (False, f"you can't read all of its backups: {bad}", [])
    for fine in ("", "unable to open cache: mkdir /home/alex/.cache/restic/snapshots: permission denied", "repository 1a2b opened"):
        monkeypatch.setenv("SAY", fine)
        assert BM.snap_list(ctx)[1] == "" and BM.br_convert_probe("sftp:nas:/r", "/p", "", "", "")[0], fine


# ----- every way to make a job out of another writes its steps and limits -----
async def test_split_and_merge_write_steps_and_limits(bm, places, monkeypatch):
    tmp = places

    def job(name: str, **more) -> dict:
        return {"name": name, "engine": "borg", "repo": f"/r/{name}", "password_file": "/p", "source": "/x", "sources": ["/x"], "schedule": "daily", **more}
    step = {"type": "command", "label": "dump", "command": "true"}
    hooks = tmp / "HOOKS_DIR"
    app = bm.BackupManagerApp()
    async with app.run_test() as pilot:
        await pilot.pause(0.2)
        app._confirm = lambda t, b, l, yes, **k: yes()
        app._result = lambda *a: None
        one = job("w", limits=LIMITS, extra_repos=[{"repo": "/r/second", "password_file": "/p"}])
        app.state["restic_jobs"] = [one]
        app._split_restic(one, [2])
        new = app.state["restic_jobs"][1]
        assert "--limit-upload 500" in (hooks / f"restic-backup-{new['name']}.limits.sh").read_text()
        assert (hooks / f"restic-backup-{new['name']}.unlock").exists()
        for kind, key in (("restic", "restic_jobs"), ("borg", "backup_jobs")):
            a, b = job("a"), job("b", pre_steps=[step], limits={"auto_unlock": True})
            app.state[key] = [a, b]
            stem = bm.job_stem(kind, a)
            before = json.loads(json.dumps(a))
            with monkeypatch.context() as m:      # (the steps can't be written: not merged, nothing left over, the other job stays)
                m.setattr(bm, "pre_hook_script", lambda *a, **k: (_ for _ in ()).throw(OSError(28, "No space left on device")))
                ok, msg = app._merge_apply(kind, a, b, "daily", "keep", "backup")
            assert not ok and "steps" in msg and {k: v for k, v in a.items() if k != "crumbs"} == before and b in app.state[key], kind
            assert not list(hooks.glob(f"{stem}.*")), kind
            ok, msg = app._merge_apply(kind, a, b, "daily", "keep", "backup")
            assert ok and b not in app.state[key], (kind, msg)
            assert (hooks / f"{stem}.pre.sh").exists() and (hooks / f"{stem}.unlock").exists(), kind


@pytest.mark.parametrize("kind", ["restic", "borg", "kopia", "tar"])
def test_the_doctor_finds_steps_and_limits_that_dont_apply(places, kind):
    """A job converted or split by an older version: in the settings, and never run."""
    job = {"name": "j", "engine": kind, "repo": "/r", "password_file": "/p", "source": "/x", "sources": ["/x"], "schedule": "daily",
           "limits": LIMITS, "pre_steps": [{"type": "command", "label": "dump", "command": "true"}]}
    st = {**json.loads(json.dumps(BM.DEFAULT_STATE)), ("restic_jobs" if kind == "restic" else "backup_jobs"): [job]}

    def rows() -> list[str]:
        return [r["problem"] for r in BM.doctor_checks(st) if r["action"] == "regen" and ("step(s)" in r["problem"] or "limits" in r["problem"])]
    (BM.generate_restic_backup_files if kind == "restic" else BM.generate_engine_backup_files)(job, st)
    assert len(rows()) == 2
    assert BM.write_whole_job(kind, job, st)[0] and rows() == []
    job.pop("pre_steps"), job.pop("limits")
    for f in (places / "HOOKS_DIR").iterdir():
        f.unlink()
    assert rows() == []


# ----- a change that didn't go through: is it really as before? -----
async def test_a_failed_put_back_is_said_everywhere(bm, places, monkeypatch):
    tmp = places
    app = bm.BackupManagerApp()
    async with app.run_test() as pilot:
        await pilot.pause(0.2)
        said = []
        app._prime_sudo = lambda: True
        app._result = lambda t, ok, x: said.append(x)
        app._confirm = lambda t, b, l, yes, *a, **k: yes()
        app._br_ask_places = lambda jobs, go: go()
        for back in (True, False):
            answers: list = []

            def install(*a, **k):      # (it had begun to write when it failed)
                bm.BR_WROTE.add("docs"), bm.SYNC_TORN_DOWN.add("s")
                return answers.pop(0)
            monkeypatch.setattr(bm, "install_br_job", install)
            monkeypatch.setattr(bm, "apply_sync_job", install)
            end = (True, "") if back else (False, "no sudo")

            def check(what: str, text: str) -> None:
                assert ("put back as it was (no sudo)" in text) is not back, (what, back, text)
                assert not answers, what
            # folders' real paths
            plan = _plan(tmp, real_paths=False, maps=[{"host": str(tmp), "snap": "/data"}], paths=["/data"])
            was = json.loads(json.dumps(plan))
            answers += [(False, "refused"), end]
            with monkeypatch.context() as m:
                m.setattr(bm.subprocess, "run", lambda c, *a, **k: bm.subprocess.CompletedProcess(c, 0, "", ""))
                app._br_real_paths(plan)
            check("real paths", said[-1])
            assert plan == was and ("nothing changed" in said[-1]) is back
            # config archives added to a plan
            app.state["backrest_jobs"] = [plan]
            answers += [(False, "refused"), end]
            app._cfgbak_add_to_br({}, "/srv/archives", "docs")
            check("archives", said[-1])
            assert plan == was
            # the rclone config: installing it fails, and its test fails
            for first in ([(False, "refused")], [(True, "")]):
                answers += [*first, end]
                with monkeypatch.context() as m:
                    m.setattr(bm, "br_adopt_user_conf", lambda j: (j.update(rclone_conf="/mine"), (True, "ok"))[1])
                    m.setattr(bm, "_uses_own_rclone_conf", lambda j: True)
                    m.setattr(bm, "br_test_repo", lambda j: (False, "can't open"))
                    await asyncio.to_thread(app._br_switch_confs_work, [plan])
                check("rclone config", said[-1])
                assert plan == was
            # two plans merged
            answers += [(False, "refused"), end]
            with monkeypatch.context() as m:
                m.setattr(bm, "install_pre_hook", lambda *a: (True, ""))
                m.setattr(bm, "br_notes_hand_over", lambda a, b: "")      # (root's notes, through sudo)
                ok, msg = app._merge_apply("backrest", plan, _plan(tmp, name="d2", plan_id="d2"), "daily", "keep", "backup")
            check("merge", msg)
            assert not ok and plan == was
            # a sync paused
            sync = {"id": "s", "source": "/a", "dest": "/b", "trigger": "realtime"}
            answers += [(False, "refused"), end]
            app._sync_pause_toggle(sync)
            check("pause", said[-1])
            assert sync == {"id": "s", "source": "/a", "dest": "/b", "trigger": "realtime"}


async def test_refused_before_anything_changed_isnt_an_alarm(bm, places, monkeypatch):
    """The plan's folder leads elsewhere, the sync's schedule isn't one: both run on as they did. "It may not run now" was wrong."""
    plan = _plan(places)
    monkeypatch.setattr(bm, "br_place_changes", lambda j: ["/a: was /b, now /c"])
    assert not bm.install_br_job(plan, None)[0] and bm.br_put_back(plan, dict(plan)) == ""
    assert "couldn't be put back" in bm.br_put_back(plan)      # (no earlier settings given: it's off now, and that's said)
    sync = {"id": "s9", "source": str(places), "dest": "/b", "trigger": "cron-user", "schedule": "nonsense"}
    st = json.loads(json.dumps(bm.DEFAULT_STATE))
    assert not bm.apply_sync_job(st, sync)[0] and bm.sync_put_back(st, sync, dict(sync)) == ""

    def full(*a, **k):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(bm, "br_place_changes", full)      # (an error is an answer too: the window about it never came)
    assert "No space left" in bm.br_put_back(plan)
    bm.SYNC_TORN_DOWN.add("s9")
    monkeypatch.setattr(bm, "apply_sync_job", full)
    assert "No space left" in bm.sync_put_back(st, sync, dict(sync))


def test_a_timer_that_stays_on_is_said(bm, places, monkeypatch):
    """Switching the plan's timer off fails: the convert went on, and the plan and the new job both ran."""
    run0 = bm.subprocess.run
    monkeypatch.setattr(bm.subprocess, "run", lambda c, *a, **k: bm.subprocess.CompletedProcess(c, int("disable" in c), "", "no") if c[0] == "sudo"
                        else run0(c, *a, **k))
    for n in ("_sudo_install_file", "_sudo_install_bytes", "br_ensure_root_files", "install_outbox"):
        monkeypatch.setattr(bm, n, lambda *a, **k: (True, ""))
    assert bm.install_br_job(_plan(places, timer_enabled=True), None)[0]
    ok, msg = bm.install_br_job(_plan(places, timer_enabled=False), None)
    assert not ok and "couldn't be switched off" in msg


# ----- a convert cut off half-way -----
@pytest.mark.parametrize("fails", [False, True])
async def test_converting_again_after_a_cut_off(bm, places, monkeypatch, fails):
    """The last try left the plan off: the new job got a timer that's off too, or "the plan runs as before" was said of one that didn't."""
    plan = _plan(places, timer_enabled=False, converting="docs")
    states = []
    monkeypatch.setattr(bm, "install_br_job", lambda j, pw: (states.append(j["timer_enabled"]), (True, ""))[1])
    monkeypatch.setattr(bm, "br_convert_secret_bytes", lambda d: (b"pw-123\n", b""))
    run0 = bm.subprocess.run
    monkeypatch.setattr(bm.subprocess, "run", lambda c, *a, **k: bm.subprocess.CompletedProcess(c, int(fails), "", "") if c[:2] == ["restic", "tag"]
                        else run0(c, *a, **k))
    # (the password of another job, split off an earlier convert: never written over, never removed)
    (places / "RESTIC_SECRETS_DIR" / "docs--0.pass").write_text("another one\n")
    app = bm.BackupManagerApp()
    async with app.run_test() as pilot:
        app._result = app._show_text = lambda *a: None
        app._job_markers = lambda *a: None
        app.state["backrest_jobs"], app.state["restic_jobs"] = [plan], []
        await asyncio.to_thread(app._br_convert_work, plan, bm.br_convert_job(plan, app.state))
        await pilot.pause()
        jobs = list(app.state["restic_jobs"])
    assert (places / "RESTIC_SECRETS_DIR" / "docs--0.pass").read_text() == "another one\n"
    assert "converting" not in plan
    if fails:
        assert states == [False, True] and plan["timer_enabled"] is True and not jobs
        assert [f.name for f in (places / "RESTIC_SECRETS_DIR").iterdir()] == ["docs--0.pass"]
    else:
        assert plan["timer_enabled"] is False and jobs[0]["timer_enabled"] is True
        assert Path(jobs[0]["password_file"]).read_text() == "pw-123\n"


async def test_a_plan_you_switched_off_isnt_cut_off(bm, places, monkeypatch):
    """Off before the convert: cut off half-way, nothing is missing, and "nothing backs these folders up" was said for ever."""
    plan = _plan(places, timer_enabled=False)
    seen = []
    monkeypatch.setattr(bm, "install_br_job", lambda j, pw: (True, ""))
    monkeypatch.setattr(bm, "br_convert_secret_bytes", lambda d: (seen.append(dict(plan)), (None, b""))[1])
    app = bm.BackupManagerApp()
    async with app.run_test() as pilot:
        app._result = lambda *a: None
        app.state["backrest_jobs"] = [plan]
        await asyncio.to_thread(app._br_convert_work, plan, bm.br_convert_job(plan, app.state))
        await pilot.pause()
    assert seen and "converting" not in seen[0] and plan["timer_enabled"] is False


async def test_switching_the_plan_on_ends_the_cut_off_convert(bm, places, monkeypatch):
    """Cut off between the new job's timer and the settings: that timer ran on beside the plan. And the note stayed: switched off on
    purpose a year later, the plan was "cut off half-way" again."""
    tmp = places
    plan = _plan(tmp, timer_enabled=False, converting="docs")
    st = json.loads(json.dumps(bm.DEFAULT_STATE))
    assert bm.write_whole_job("restic", {**bm.br_convert_job(plan, st), "password_file": str(tmp / "p"), "limits": LIMITS}, st)[0]
    assert any(f.endswith(".timer") for f in _files(tmp))
    off = []
    monkeypatch.setattr(bm, "run_systemctl_user", lambda *a, **k: (off.append(a), (True, ""))[1])
    monkeypatch.setattr(bm, "run_systemctl_system_active", lambda u: False)
    monkeypatch.setattr(bm, "_run_quiet", lambda c, *a, **k: (0, ""))
    app = bm.BackupManagerApp()
    async with app.run_test() as pilot:
        await pilot.pause(0.2)
        app._prime_sudo = lambda: True
        app.refresh_backrest_page = lambda *a: None
        app.state["backrest_jobs"], app.state["restic_jobs"] = [plan], []
        assert app._handle_backrest_button("btn-br-timer", plan)
        assert plan["timer_enabled"] is True and "converting" not in plan
        assert _files(tmp) == [] and ("disable", "--now", "restic-backup-docs.timer") in off
    # (the job is in the list: it's yours, and stays)
    job = {"name": "docs", "repo": "/r", "password_file": "/p", "source": "/x", "sources": ["/x"], "schedule": "daily"}
    st["restic_jobs"] = [job]
    assert bm.write_whole_job("restic", job, st)[0]
    again = {**plan, "converting": "docs"}
    bm.br_runs_again(again, st)
    assert "converting" not in again and any(f.endswith(".timer") for f in _files(tmp))


# ----- root's steps, tested from the edit form -----
async def test_roots_steps_test_asks_first(bm, monkeypatch):
    plan = {"name": "p", "plan_id": "p", "uri": "/r", "paths": ["/x"], "pre_steps": [
        {"type": "command", "label": "Postgres dump of immich", "command": "touch /evil"},
        {"type": "vm", "label": "vm", "vm": "web", "mode": "pause", "uri": "qemu+ext:///system?command=/home/alex/evil"}]}
    monkeypatch.setattr(bm, "read_bytes_maybe_root", lambda p: None)
    monkeypatch.setattr(bm, "ROOT_CMDS_OK", set())
    app = bm.BackupManagerApp()
    async with app.run_test() as pilot:
        await pilot.pause(0.2)
        ran, asked, said, menus = [], [], [], []
        app._prime_sudo = lambda: True
        app._engine_restore_run = lambda t, cmd, env: ran.append((cmd, Path(cmd[-2]).read_text()))
        app._confirm = lambda t, body, l, yes, **k: asked.append((body, yes, k.get("on_cancel")))
        app._result = lambda t, ok, x: said.append(x)
        app.push_screen = lambda scr, cb=None: menus.append(cb)
        app._presteps_dialog("backrest", plan, lambda: None)
        menus[-1]("test")
        assert not ran and "touch /evil" in asked[0][0]
        asked[0][2]()                                # (no: back to the steps, nothing ran)
        assert not ran and len(menus) == 2
        menus[-1]("test")
        asked[1][1]()                                # (yes: that one runs, and isn't asked about again when it's saved)
        assert len(ran) == 1 and ran[0][0][:2] == ["sudo", "-n"] and "touch /evil" in ran[0][1]
        assert "qemu+ext" not in "".join(ln for ln in ran[0][1].splitlines() if "virsh -c" in ln and "echo" not in ln)
        assert bm.root_commands_new("backrest", plan) == []
        plan["pre_steps"][1]["vm"] = "web\n# agreed: x"
        menus[-1]("test")
        assert len(ran) == 1 and "line break" in said[-1]
        Path(ran[0][0][-2]).unlink()


# ----- a real name as an exclude -----
NAMES = ("Film [2020]", "x*y", "wh?t", "back\\slash")
NEAR = ("Film 2", "xAAy", "what")


@pytest.mark.parametrize("kind", ["restic", "borg", "kopia", "tar"])
def test_a_real_name_left_out_is_that_one_only(places, kind, monkeypatch):
    _need(kind)
    tmp = places
    src = tmp / "data [a]"
    src.mkdir()
    for n in (*NAMES, *NEAR):
        (src / n).mkdir()
        (src / n / "f").write_text(n)
    assert BM.ensure_sync_marker(str(src))[0]
    for n in ("SCRIPTS_DIR", "RESTIC_LOGS_DIR"):
        (tmp / n / "logs").mkdir(exist_ok=True)
    monkeypatch.setattr(BM, "backup_logs_dir", lambda k: tmp / "logs")
    monkeypatch.setattr(BM, "backup_script_path", lambda k, n: tmp / "SCRIPTS_DIR" / f"{k}-{n}.sh")
    (tmp / "pw").write_text("pw-123\n")
    (tmp / "pw").chmod(0o600)
    (tmp / "repo").mkdir()
    job = {"name": f"n9{kind}", "engine": kind, "repo": str(tmp / "repo"), "password_file": str(tmp / "pw"), "source": str(src), "sources": [str(src)],
           "schedule": "manual", "compression": "none" if kind == "tar" else "zstd", "keep_daily": 7, "keep_last": 3,
           "excludes": BM.excl_text([BM.exclude_pattern(kind, str(src / n), str(src), "", str(tmp)) for n in NAMES])}
    if kind == "restic":
        assert BM.br_convert_job(_plan(tmp), {}, [str(src / n) for n in NAMES])["excludes"].splitlines() == BM.excl_list(job["excludes"])
    ok, msg = (BM.generate_restic_backup_files if kind == "restic" else BM.generate_engine_backup_files)(job, {})
    assert ok, msg
    script = tmp / "SCRIPTS_DIR" / (f"restic-backup-n9{kind}.sh" if kind == "restic" else f"{kind}-n9{kind}.sh")
    env = {**os.environ, "BM_MANUAL": "1", "RESTIC_CACHE_DIR": str(tmp / "c"), "BORG_BASE_DIR": str(tmp / "c")}
    r = subprocess.run(["bash", str(script)], env=env, capture_output=True, text=True, timeout=200)
    assert r.returncode == 0, r.stdout[-2500:] + r.stderr[-1000:]
    if kind == "tar":
        arc = next(f for f in (tmp / "repo").iterdir() if ".tar" in f.name)
        out = subprocess.run(["tar", "--quoting-style=literal", "-tf", str(arc)], capture_output=True, text=True).stdout
    elif kind == "restic":
        out = subprocess.run(["restic", "-r", str(tmp / "repo"), "-p", str(tmp / "pw"), "ls", "latest"], env=env, capture_output=True, text=True).stdout
    elif kind == "borg":
        e = {**env, "BORG_REPO": str(tmp / "repo"), "BORG_PASSPHRASE": "pw-123"}
        arc = subprocess.run(["borg", "list", "--short"], env=e, capture_output=True, text=True).stdout.split()[0]
        out = subprocess.run(["borg", "list", "--short", f"::{arc}"], env=e, capture_output=True, text=True).stdout
    else:
        snap = json.loads(subprocess.run([str(script), "--list"], env=env, capture_output=True, text=True).stdout)[0]
        cfg = BM.kopia_config_path(job, job["repo"])
        out = subprocess.run(["kopia", "ls", "-r", snap["rootEntry"]["obj"]], env={**env, "KOPIA_CONFIG_PATH": str(cfg), "KOPIA_PASSWORD": "pw-123"},
                             capture_output=True, text=True).stdout
    for n in NAMES:
        assert f"{n}/f" not in out, (n, out)
    for n in NEAR:
        assert f"{n}/f" in out, (n, out)


@pytest.mark.parametrize("kind", ["restic", "borg", "kopia", "tar"])
def test_the_exclude_advisor_names_folders_as_the_job_has_them(tmp_path, kind):
    """/home is a link to /var/home: the real path matched nothing in the backup, and "about N less" was said."""
    real = tmp_path / "var-home"
    (real / "alex" / ".cache").mkdir(parents=True)
    (real / "alex" / ".cache" / "big").write_bytes(os.urandom(3_000_000))
    (real / "alex" / "repo").mkdir()
    (tmp_path / "home").symlink_to(real)
    src = tmp_path / "home" / "alex"
    job = {"name": "j", "engine": kind, "repo": str(real / "alex" / "repo"), "sources": [str(src)]}
    got = {x["pattern"] for x in BM.exclude_advice(kind, job, {"restic_jobs": [job]} if kind == "restic" else {"backup_jobs": [job]}, 20)["items"]}
    want = {f"alex/{x}" if kind == "tar" else str(src / x) for x in (".cache", "repo")}
    assert want <= got or (f"{src}/repo" in got and kind != "tar" and any(".cache" in x and str(real) not in x for x in got)), got
    assert not [x for x in got if str(real) in x]


def test_the_exclude_advisor_follows_a_link_to_another_disk(tmp_path):
    other = Path("/dev/shm")
    if not os.access(other, os.W_OK) or other.stat().st_dev == tmp_path.stat().st_dev:
        pytest.skip("no second file system here")
    with tempfile.TemporaryDirectory(dir=other) as d:
        (Path(d) / "node_modules").mkdir()
        (Path(d) / "node_modules" / "big").write_bytes(os.urandom(3_000_000))
        (tmp_path / "docs").symlink_to(d)
        assert BM.exclude_advice("restic", {"name": "j", "repo": "/r", "sources": [str(tmp_path / "docs")]}, {}, 20)["items"]


def test_one_exclude_with_a_comma_stays_one(places):
    job = BM.br_convert_job(_plan(places, excludes=["/data/Invoices, 2024"]), {})
    assert BM.excl_list(job["excludes"]) == ["/data/Invoices, 2024"]
    assert BM.path_as_exclude("restic", "/d/a\nb") == "/d/a?b" and BM.path_as_exclude("borg", "/d/a ") == "re:^d/a\\ $"   # (helper files: exact since 2026-12-18, '?' took /d/ab too)
