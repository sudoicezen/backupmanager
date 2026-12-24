"""Review round 9, second group: the restore script after a power cut, run a second time, as root and next to links - and the app's restores beside it."""
import asyncio
import hashlib
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest
from conftest import load_bm
from test_round8_restore_kit import _Computer, _helper, _needs
from test_round9_kit import _backup

BM = load_bm()
os.environ.setdefault("KOPIA_CHECK_FOR_UPDATES", "false")


def _note(home, dir_, names, key="tar:j", lo=-1000, hi=500, safe=None, **more):
    notes = home / ".config/backupmanager/restoring"
    notes.mkdir(parents=True, exist_ok=True)
    f, now = notes / "1-999999999", time.time()
    f.with_suffix(".json").write_text(json.dumps({"key": key, "dir": str(dir_), "names": names, "root": False, "stamps": False, "ok": [], **more}))
    f.with_suffix(".beat").write_text(f"{now + lo:018.6f} {now + hi:018.6f}\n")
    if safe is not None:
        f.with_suffix(".safe").write_text(str(now + safe))
    return notes


def _zeros(p):
    """What a power cut leaves: the right size and date, and nothing in it."""
    st = p.stat()
    p.write_bytes(bytes(st.st_size))
    os.utime(p, (st.st_mtime, st.st_mtime))


# ---------- arena-power-9: a power cut ----------
@pytest.mark.parametrize("engine", ["tar", "borg", "kopia", "restic", "rsync", "rclone"])
def test_after_a_power_cut_size_and_date_prove_nothing(tmp_path, engine):
    """Files of zeros with the right size and date were "whole", the jobs were turned on, and the next backups saved the damage."""
    _needs(engine)
    docs = tmp_path / "home/Docs"
    src = docs if engine == "kopia" else tmp_path / "old/Docs"
    (src / "sub").mkdir(parents=True)
    for n in ("a.bin", "sub/b.bin"):
        (src / n).write_bytes(os.urandom(5000))
        os.utime(src / n, (1.7e9, 1.7e9))
    good = {n: (src / n).read_bytes() for n in ("a.bin", "sub/b.bin")}
    if engine in ("rsync", "rclone"):
        key, st = "sync:m", {"syncs": [{"id": "m", "source": str(docs), "dest": str(src), "tool": engine, "mode": "oneway"}]}
        shutil.copytree(src, docs)
    else:
        key, st = f"{engine}:j", {}
        st["restic_jobs" if engine == "restic" else "backup_jobs"] = [_backup(tmp_path, engine, tmp_path / "repo", src)]
        if engine != "kopia":
            shutil.copytree(src, docs)
    D = _helper(tmp_path, st, host=os.uname().nodename if engine == "borg" else "pc")
    man = tmp_path / "w/x/manifest.json"
    if engine in ("tar", "borg", "restic"):
        man.write_text(json.dumps({**json.loads(man.read_text()), "home": str(tmp_path / "old"), "files": [
            {"cat": "app", "path": "~/.config/backupmanager/state.json", "member": "files/0"}]}))
    for n in good:
        _zeros(docs / n)
    stamps = engine not in ("tar", "restic")
    # (what was on the disk for certain isn't asked for again)
    if stamps:
        notes = _note(tmp_path / "home", docs, ["a.bin", "sub"], key, safe=400, stamps=True)
        assert D("check", key)[0] == "ok"
        shutil.rmtree(notes)
    notes = _note(tmp_path / "home", docs, ["a.bin", "sub"], key, stamps=stamps)
    out = D("check", key)
    assert out[0] in ("part", "empty") and "whole:" not in "\n".join(out), out
    D("bring", key)
    assert {n: (docs / n).read_bytes() for n in good} == good
    assert D("check", key)[0] == "ok" and not list(notes.iterdir())


def test_a_dated_file_touched_by_the_cut_and_zeros_are_nobodys(tmp_path):
    """The last beats of a busy disk never got there: a file the tool dated after them was "done", one of zeros "yours, written since"."""
    _needs("tar")
    docs = tmp_path / "home/Docs"
    docs.mkdir(parents=True)
    for n in ("dated", "zeros", "mine"):
        (docs / n).write_text("good")
    job = _backup(tmp_path, "tar", tmp_path / "repo", docs)
    D = _helper(tmp_path, {"backup_jobs": [job]})
    (docs / "dated").write_text("gxxx")
    os.utime(docs / "dated", (1.7e9, 1.7e9))
    (docs / "zeros").write_bytes(bytes(4))
    (docs / "mine").write_text("my own")
    notes = _note(tmp_path / "home", docs, None, lo=-9000, hi=-5000)
    out = "\n".join(D("check", "tar:j"))
    assert "2 file(s) were only brought back in part" in out and "have a look at them: mine" in out, out
    D("bring", "tar:j")
    assert (docs / "dated").read_text() == (docs / "zeros").read_text() == "good" and (docs / "mine").read_text() == "my own"
    assert (docs / "dated.before-restore-S").read_text() == "gxxx" and not list(notes.iterdir())


def test_a_note_that_cant_be_read_is_not_no_note(tmp_path):
    _needs("tar")
    docs = tmp_path / "home/Docs"
    docs.mkdir(parents=True)
    (docs / "a").write_text("a")
    D = _helper(tmp_path, {"backup_jobs": [_backup(tmp_path, "tar", tmp_path / "repo", docs)]})
    notes = _note(tmp_path / "home", docs, None)
    (notes / "1-999999999.json").write_bytes(bytes(80))
    out = D("check", "tar:j")
    assert out[0] == "error" and "can't be read" in "\n".join(out), out


@pytest.mark.parametrize("tool", ["rsync", "rclone"])
def test_a_syncs_note_is_there_before_its_first_file(tmp_path, tool):
    """rsync's way back had no note at all."""
    _needs(tool)
    src, cp = tmp_path / "home/Docs", tmp_path / "copy"
    src.mkdir(parents=True)
    cp.mkdir()
    (src / "keep").write_text("k")
    shutil.copy2(src / "keep", cp / "keep")
    (cp / "v.bin").write_bytes(os.urandom(4000))
    os.utime(cp / "v.bin", (1.7e9, 1.7e9))
    (src / ".sync").write_text("id=abc\n")
    D = _helper(tmp_path, {"syncs": [{"id": "m", "source": str(src), "dest": str(cp), "tool": tool, "mode": "oneway"}]})
    assert D("check", "sync:m")[0] == "part"
    real, stub, notes = shutil.which(tool), tmp_path / f"sbin/{tool}", tmp_path / "home/.config/backupmanager/restoring"
    stub.write_text(f"""#!/bin/bash
case " $* " in *" --dry-run "*|*" -n "*|*" features "*) exec {real} "$@" ;; esac
ls {notes}/*.json > {tmp_path}/seen 2>&1; ls -A {src} >> {tmp_path}/seen
{real} "$@" >/dev/null 2>&1; head -c 4000 /dev/zero > {src}/v.bin; touch -d @1700000000 {src}/v.bin
kill -9 0
""")
    stub.chmod(0o755)
    with pytest.raises(AssertionError):
        D("bring", "sync:m", pre=["setsid", "-w"])
    stub.unlink()
    seen = (tmp_path / "seen").read_text()
    assert ".json" in seen and "No such file" not in seen and "v.bin" not in seen
    # (no job runs on that folder meanwhile, from a timer or the app: its marker is away)
    assert ".sync" not in seen.splitlines() and not (src / ".sync").exists()
    assert D("check", "sync:m")[0] == "part"
    D("bring", "sync:m")
    assert (src / "v.bin").read_bytes() == (cp / "v.bin").read_bytes() and D("check", "sync:m")[0] == "ok"
    assert (src / ".sync").read_text() == "id=abc\n" and not list(notes.iterdir())


def test_a_disk_that_refused_something_once_is_not_whole(tmp_path):
    """A disk says it only to the first who asks: the look in between heard it, the one at the end didn't."""
    _needs("borg")
    src, docs = tmp_path / "old/Docs", tmp_path / "home/Docs"
    src.mkdir(parents=True)
    (src / "a").write_text("a")
    job = _backup(tmp_path, "borg", tmp_path / "repo", src)
    D = _helper(tmp_path, {"backup_jobs": [job]}, host=os.uname().nodename)
    man = tmp_path / "w/x/manifest.json"
    man.write_text(json.dumps({**json.loads(man.read_text()), "home": str(tmp_path / "old"), "files": [
        {"cat": "app", "path": "~/.config/backupmanager/state.json", "member": "files/0"}]}))
    assert D("check", "borg:j")[0] == "empty"
    real = shutil.which("borg")
    for n, text in (("borg", f'{real} "$@"; R=$?; case " $* " in *" extract "*) for i in $(seq 100); do [ -e {tmp_path}/told ] && break; sleep 0.2; done; sleep 0.5 ;; esac; exit $R'),
                    ("sync", f'[ -e {tmp_path}/told ] && exit 0; touch {tmp_path}/told; echo "sync: error syncing: Input/output error" >&2; exit 1')):
        (tmp_path / "sbin" / n).write_text("#!/bin/bash\n" + text + "\n")
        (tmp_path / "sbin" / n).chmod(0o755)
    with pytest.raises(AssertionError, match="refused them"):
        D("bring", "borg:j", KIT_FLUSH_EVERY="0.3")
    assert list((tmp_path / "home/.config/backupmanager/restoring").glob("*.json")) and D("check", "borg:j")[0] != "ok"
    D("bring", "borg:j")
    assert (docs / "a").read_text() == "a" and D("check", "borg:j")[0] == "ok"


def test_a_half_file_in_a_mirrors_copy_holds_it(tmp_path):
    """Right size and date: the mirror would never have put it right, and "the other way round" brought it here."""
    _needs("rsync")
    a, b = tmp_path / "home/a", tmp_path / "home/b"
    a.mkdir(parents=True)
    (a / "f").write_text("good")
    shutil.copytree(a, b)
    _zeros(b / "f")
    D = _helper(tmp_path, {"syncs": [{"id": "m", "source": str(a), "dest": str(b), "tool": "rsync", "mode": "oneway"}]})
    assert D("check", "sync:m")[0] == "ok"
    _note(tmp_path / "home", b, ["f"])
    assert D("check", "sync:m")[0] == "half" and D("half", "sync:m")


def test_a_timer_thats_on_is_off_while_files_come_back(tmp_path):
    """A second run: another job on the same folder was on, and after a power cut in the middle its timer would have backed up what's half."""
    _needs("tar")
    src = tmp_path / "s/Docs"
    src.mkdir(parents=True)
    for n in "ab":
        (src / n).write_text(n)
    job = _backup(tmp_path, "tar", tmp_path / "repo", src)
    far = {**job, "name": "far", "repo": str(tmp_path / "nowhere"), "schedule": "daily"}
    c = _Computer(tmp_path, {"backup_jobs": [{**job, "schedule": "daily"}, far]}, units=["tar-backup-j.timer", "tar-backup-far.timer"])
    c.stub("systemctl", f"""case "$*" in
  *is-enabled*far.timer) [ -e {tmp_path}/on ] ; exit ;; *is-enabled*) exit 1 ;;
  *disable*far.timer) rm -f {tmp_path}/on ;; *enable*far.timer) touch {tmp_path}/on ;; esac""")
    (c.home / "Docs").mkdir()
    (c.home / "Docs/a").write_text("a")
    (tmp_path / "on").write_text("")
    real = shutil.which("tar")
    c.stub("tar", f"""case " $* " in *" --strip-components"*) [ -e {tmp_path}/on ] && echo ON >> {tmp_path}/bad ;; esac; exec {real} "$@" """, log=False)
    r = c.run("--yes", "--data")
    assert (c.home / "Docs/b").read_text() == "b" and not (tmp_path / "bad").exists(), r.stdout[-3000:] + r.stderr
    assert "disable --now tar-backup-far.timer" in c.asked()


def test_the_whole_script_cut_off_and_run_again(tmp_path):
    """The power goes while files come back: the next run says which are half, and turns nothing on before they're whole."""
    _needs("borg")
    src = tmp_path / "s/Docs"
    src.mkdir(parents=True)
    for n in "ab":
        (src / n).write_text("good " + n)
        os.utime(src / n, (1.7e9, 1.7e9))
    job = {**_backup(tmp_path, "borg", tmp_path / "repo", src), "schedule": "daily"}
    c = _Computer(tmp_path, {"backup_jobs": [job]}, units=["borg-backup-j.timer"], old_home=str(tmp_path / "s"))
    man = tmp_path / "arch/manifest.json"
    man.write_text(json.dumps({**json.loads(man.read_text()), "hostname": os.uname().nodename}))
    subprocess.run(["tar", "-czf", c.archive, "-C", tmp_path / "arch", "."], check=True)
    real, docs = shutil.which("borg"), c.home / "Docs"
    c.stub("borg", f"""case " $* " in *" extract "*) ;; *) exec {real} "$@" ;; esac
{real} "$@"; for f in {docs}/*; do head -c 6 /dev/zero > $f; touch -d @1700000000 $f; done; kill -9 0""", log=False)
    c.run("--yes", "--data")
    assert (docs / "a").read_bytes() == bytes(6) and "enable --now borg-backup-j" not in c.asked()
    (c.bin / "borg").unlink()
    r = c.run("--yes")
    assert "only brought back in part" in r.stdout and "1 job(s) are PAUSED" in r.stdout and "enable --now borg-backup-j" not in c.asked(), r.stdout[-2500:]
    r = c.run("--yes", "--data")
    assert (docs / "a").read_text() == "good a" and (docs / "b").read_text() == "good b" and "enable --now borg-backup-j.timer" in c.asked(), r.stdout[-2500:]


def test_nothing_is_turned_on_when_the_disk_refuses(tmp_path):
    """What was put back is only in memory, and the disk says no: no job goes on with it."""
    _needs("tar")
    src = tmp_path / "s/Docs"
    src.mkdir(parents=True)
    (src / "a").write_text("a")
    c = _Computer(tmp_path, {"backup_jobs": [{**_backup(tmp_path, "tar", tmp_path / "repo", src), "schedule": "daily"}]}, units=["tar-backup-j.timer"])
    shutil.copytree(src, c.home / "Docs")
    c.stub("sync", 'echo "sync: error syncing: Input/output error" >&2; exit 1', log=False)
    r = c.run("--yes")
    assert "enable --now tar-backup-j" not in c.asked() and "didn't take everything" in r.stdout and "are set up again." not in r.stdout, r.stdout[-2000:]
    (c.bin / "sync").unlink()
    c.run("--yes")
    assert "enable --now tar-backup-j.timer" in c.asked()


# ---------- the app, opened in between ----------
def test_the_app_knows_the_restore_script_was_cut_off(tmp_path, monkeypatch):
    d = BM.CONFIG_DIR / "restoring"
    shutil.rmtree(d, ignore_errors=True)
    docs = tmp_path / "Docs"
    docs.mkdir()
    assert BM.kit_restore_left() == [] and not BM.restore_unfinished([str(docs)])
    d.mkdir(parents=True)
    try:
        (d / "1-999999999.json").write_text(json.dumps({"key": "tar:j", "dir": str(docs), "names": ["a"], "root": False, "stamps": False, "ok": []}))
        assert [n["key"] for n in BM.kit_restore_left()] == ["tar:j"]
        assert BM.restore_unfinished([str(docs)]) and not BM.restore_unfinished([str(tmp_path / "else")])
        row = [r for r in BM.doctor_checks({}) if r["job"] == "Restore script"]
        assert row and "never finished" in row[0]["problem"] and "Run it again" in row[0]["fix"]

        async def go():
            app = BM.BackupManagerApp()
            said = []
            # (the app looks again by itself 4 s after it starts: on a slow run that lands inside this test, a third
            # warning, right but not one of the calls counted here)
            timer = app.set_timer
            app.set_timer = lambda delay, cb=None, *a, **k: None if cb == app._after_restore_script else timer(delay, cb, *a, **k)
            async with app.run_test(size=(120, 40)) as pilot:
                await pilot.pause()
                monkeypatch.setattr(app, "_result", lambda t, ok, x: said.append((t, ok, x)))
                monkeypatch.setattr(app, "_confirm", lambda *a, **k: said.append("asked"))
                app._after_restore_script()
                app.state["settings_format"] = 0
                app.state["restic_jobs"] = [{"name": "x", "source": str(docs), "repo": "/r"}]
                app._settings_format_check()       # (would write the job files, and turn their timers on)
                app.state["backrest_jobs"] = [{"name": "p", "plan_id": "p", "uri": "/r", "paths": [str(docs)], "maps": []}]
                assert await app._run_backup_with_progress("run", ["false"], {}, tmp_path, "x", False, job_key="br:p") == (1, "refused")
                app.state.update(restic_jobs=[], backrest_jobs=[])
            return said
        said = asyncio.run(go())
        assert len(said) == 2 and all("Run it again first" in x[2] and x[1] is False for x in said), said
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_what_the_script_left_for_the_app_is_turned_on(tmp_path, monkeypatch):
    """Overdue alerts, config backups, restore tests: their program is never in a config backup, and nothing wrote it again."""
    d, units, asked = BM.CONFIG_DIR / "restoring", tmp_path / "units", []
    units.mkdir()
    monkeypatch.setattr(BM, "SYSTEMD_USER_DIR", units)
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a, **k: (asked.append(a), (True, ""))[1])
    had = BM.CFGBAK_JOB_BIN.exists()
    (tmp_path / "app.py").write_text("# the app\n")
    monkeypatch.setattr(BM, "running_script_path", lambda: tmp_path / "app.py")
    assert not BM.timers_need_job_copy()
    (units / "backupmanager-health.service").write_text(f"[Service]\nExecStart=/usr/bin/python3 {BM.CFGBAK_JOB_BIN} --health-alerts\n")
    (units / "backupmanager-health.timer").write_text("[Timer]\n")
    (units / "other.timer").write_text("[Timer]\n")
    (units / "other.service").write_text("[Service]\nExecStart=/bin/true\n")
    assert BM.timers_need_job_copy()
    d.mkdir(parents=True, exist_ok=True)
    try:
        (d / "needs-app").write_text("backupmanager-health.timer\nother.timer\n../x.timer\n")
        BM.kit_left_for_app()
        assert BM.CFGBAK_JOB_BIN.exists() and [a for a in asked if a[0] == "enable"] == [("enable", "--now", "backupmanager-health.timer")]
        assert not (d / "needs-app").exists() and BM.kit_left_for_app() == []
    finally:
        shutil.rmtree(d, ignore_errors=True)
        if not had:
            BM.CFGBAK_JOB_BIN.unlink(missing_ok=True)


# ---------- r2-kit-3, 4: the script alone ----------
def test_units_that_need_the_app_stay_off_and_are_named(tmp_path):
    c = _Computer(tmp_path, {}, units=["backupmanager-health.timer", "backupmanager-x.timer"], files=[
        ("units", "~/.config/systemd/user/backupmanager-health.service", "[Service]\nExecStart=python3 %h/.config/backupmanager/bin/backupmanager.py --health-alerts\n", None)])
    r = c.run("--yes")
    assert "enable --now backupmanager-x.timer" in c.asked() and "enable --now backupmanager-health" not in c.asked(), c.asked()
    assert "open backupmanager once" in r.stdout and "are set up again." not in r.stdout, r.stdout[-1500:]
    assert (c.home / ".config/backupmanager/restoring/needs-app").read_text() == "backupmanager-health.timer\n"
    (c.home / ".config/backupmanager/bin").mkdir()
    (c.home / ".config/backupmanager/bin/backupmanager.py").write_text("")
    c.run("--yes")
    assert "enable --now backupmanager-health.timer" in c.asked()


def test_under_sudo_it_stops(tmp_path):
    """Everything went into root's home folder, and nothing said so."""
    c = _Computer(tmp_path, {})
    c.stub("id", f'[ "$*" = -u ] && echo 0 && exit 0; exec {shutil.which("id")} "$@"', log=False)
    c.env["SUDO_USER"] = "alex"
    r = c.run("--yes")
    assert r.returncode == 1 and "without sudo" in r.stderr and not (c.home / ".config").exists()
    assert c.run("--yes", "--as-root").returncode == 0 and (c.home / ".config/backupmanager/state.json").exists()
    shutil.rmtree(c.home / ".config")
    del c.env["SUDO_USER"]           # (a plain root login)
    assert c.run("--yes").returncode == 0 and (c.home / ".config/backupmanager/state.json").exists()


# ---------- r2-kit-2: run again ----------
def _twice(tmp_path):
    """One job is whole, the other's folder is away. → the computer, after its first run"""
    _needs("tar")
    src = tmp_path / "s/Docs"
    src.mkdir(parents=True)
    (src / "a").write_text("a")
    job = {**_backup(tmp_path, "tar", tmp_path / "repo", src), "schedule": "daily"}
    c = _Computer(tmp_path, {"backup_jobs": [{**job, "repo": str(tmp_path / "repo-away")}], "syncs": [
        {"id": "m", "source": str(tmp_path / "gone"), "dest": "/nowhere", "mode": "oneway", "trigger": "manual"}]},
        units=["tar-backup-j.timer"], files=[("scripts", "~/scripts/tar-backup-j.sh", "the archive's\n", None)])
    shutil.copytree(src, c.home / "Docs")
    r = c.run("--yes")
    assert "2 job(s) are PAUSED" in r.stdout, r.stdout[-2500:]
    state = c.home / ".config/backupmanager/state.json"
    st = json.loads(state.read_text())
    st["restic_jobs"] = [{"name": "new", "repo": "/r", "source": str(c.home / "Docs"), "schedule": "daily"}]
    st["syncs"][0]["source"] = str(tmp_path / "moved")
    state.write_text(json.dumps(st))
    (c.home / "scripts/tar-backup-j.sh").write_text("mine, newer\n")
    os.rename(tmp_path / "repo", tmp_path / "repo-away")
    (tmp_path / "asked").unlink()
    return c, state


def test_run_again_leaves_your_settings_alone(tmp_path):
    """"Run this script again" put the old settings and scripts over the new ones: the jobs made since were gone from the list, unsaid."""
    c, state = _twice(tmp_path)
    r = c.run("--yes")
    st = json.loads(state.read_text())
    assert [j["name"] for j in st["restic_jobs"]] == ["new"] and st["syncs"][0]["source"] == str(tmp_path / "moved"), r.stdout[-2500:]
    assert (c.home / "scripts/tar-backup-j.sh").read_text() == "mine, newer\n" and not list(c.home.rglob("*.before-restore-*"))
    assert "enable --now tar-backup-j.timer" in c.asked() and "restic-backup-new" not in c.asked() and "new'" not in r.stdout, c.asked() + r.stdout


def test_everything_again_keeps_newer_jobs_and_names_them(tmp_path):
    c, state = _twice(tmp_path)
    r = c.run("--yes", "--files")
    st = json.loads(state.read_text())
    assert [j["name"] for j in st["restic_jobs"]] == ["new"] and st["syncs"][0]["source"] == str(tmp_path / "gone")
    assert "made after this backup" in r.stdout and ": new" in r.stdout and "Changed here since this backup" in r.stdout and "m" in r.stdout
    assert (c.home / "scripts/tar-backup-j.sh").read_text() == "the archive's\n" and "restic-backup-new" not in c.asked()
    assert len(list(state.parent.glob("state.json.before-restore-*"))) == 1


def test_a_paused_sync_is_resumed_in_the_settings(tmp_path):
    _needs("rsync")
    a, b = tmp_path / "a", tmp_path / "b"
    c = _Computer(tmp_path, {"syncs": [{"id": "m", "source": str(a), "dest": str(b), "mode": "oneway", "tool": "rsync", "trigger": "cron-user", "schedule": "0 1 * * *"}]},
                  units=["backupmanager-sync-m.timer"])
    c.run("--yes")
    state = c.home / ".config/backupmanager/state.json"
    assert json.loads(state.read_text())["syncs"][0]["paused"] is True
    for d in (a, b):
        d.mkdir()
        (d / "f").write_text("f")
        os.utime(d / "f", (1.7e9, 1.7e9))
    r = c.run("--yes")
    assert "enable --now backupmanager-sync-m.timer" in c.asked() and json.loads(state.read_text())["syncs"][0]["paused"] is False, r.stdout[-2500:]


def test_a_whole_kept_version_is_never_replaced(tmp_path):
    """An older archive made without passwords holds kept versions with the login cut out, under the name of the whole one."""
    whole = "[nas]\npass = secret\n"
    name = "20261201-010101-" + hashlib.sha256(whole.encode()).hexdigest()[:10]
    p = f"~/.config/backupmanager/file-history/x/v/{name}"
    c = _Computer(tmp_path, {}, files=[("history", p, "[nas]\npass =\n", None)])
    f = c.home / p[2:]
    f.parent.mkdir(parents=True)
    f.write_text(whole)
    c.run("--yes")
    assert f.read_text() == whole and len(list(f.parent.iterdir())) == 1
    f.write_text("damaged")
    c.run("--yes", "--files")
    assert f.read_text() == "[nas]\npass =\n" and list(f.parent.glob("*.before-restore-*"))


# ---------- r2-kit-5: ACLs, attributes, hard links ----------
def _xattr_ok(p):
    try:
        os.setxattr(p, "user.tag", b"x")
    except OSError:
        pytest.skip("no extended attributes here")


def test_an_rsync_job_brings_back_what_it_keeps(tmp_path):
    _needs("rsync")
    if "xattrs" not in subprocess.run(["rsync", "--version"], capture_output=True, text=True).stdout:
        pytest.skip("this rsync has no xattrs")
    src, cp = tmp_path / "home/Docs", tmp_path / "copy"
    (cp / "sub").mkdir(parents=True)
    src.mkdir(parents=True)
    (src / "here").write_text("h")
    shutil.copy2(src / "here", cp / "here")
    (cp / "sub/a").write_text("a")
    _xattr_ok(cp / "sub/a")
    os.link(cp / "sub/a", cp / "sub/b")
    for keep in (True, False):
        D = _helper(tmp_path, {"syncs": [{"id": "m", "source": str(src), "dest": str(cp), "tool": "rsync", "mode": "oneway", **({"keep_extra": True} if keep else {})}]})
        assert D("check", "sync:m")[0] == "part"
        D("bring", "sync:m")
        assert ("user.tag" in os.listxattr(src / "sub/a")) == keep and ((src / "sub/a").stat().st_ino == (src / "sub/b").stat().st_ino) == keep
        assert D("check", "sync:m")[0] == "ok"
        shutil.rmtree(src / "sub")
    # a disk here that can't hold them: the files come back all the same, and it's said
    D = _helper(tmp_path, {"syncs": [{"id": "m", "source": str(src), "dest": str(cp), "tool": "rsync", "mode": "oneway", "keep_extra": True}]})
    stub = tmp_path / "sbin/rsync"
    stub.write_text(f'#!/bin/bash\ncase " $* " in *" -X "*) echo "rsync: lsetxattr failed: Operation not supported (95)" >&2; exit 23 ;; esac\nexec {shutil.which("rsync")} "$@"\n')
    stub.chmod(0o755)
    D("check", "sync:m")
    out = "\n".join(D("bring", "sync:m"))
    assert (src / "sub/a").read_text() == "a" and "Operation not supported" in out, out


def test_the_apps_tar_restore_brings_them_back_too(tmp_path):
    _needs("tar", "gzip")
    src = tmp_path / "Docs"
    src.mkdir()
    (src / "a").write_text("a")
    _xattr_ok(src / "a")
    subprocess.run(["tar", "--acls", "--xattrs", "-czf", tmp_path / "j-2026-12-01_01-00-00.tar.gz", "-C", tmp_path, "Docs"], check=True)
    for keep in (True, False):
        for path in (None, str(src / "a")):
            out = tmp_path / f"out{keep}{bool(path)}"
            cmd, env = BM.snap_restore_cmd({"kind": "tar", "repo": str(tmp_path), "pass_file": "", "tar_base": str(tmp_path), "keep_extra": keep, "name": "j"},
                                           {"id": "j-2026-12-01_01-00-00.tar.gz"}, path, str(out), False)
            assert subprocess.run(cmd, env=env).returncode == 0
            assert ("user.tag" in os.listxattr(out / str(src)[1:] / "a")) == keep


# ---------- r2-kit-6, x1, x2: the folders that were there keep their owner and permissions ----------
@pytest.mark.parametrize("engine", ["kopia", "restic", "borg", "tar"])
def test_bringing_back_leaves_the_folders_alone(tmp_path, engine):
    """A folder closed since the backup was open to others again."""
    _needs(engine)
    docs = tmp_path / "home/Docs"
    src = docs if engine == "kopia" else tmp_path / "old/Docs"
    for n in ("a/f", "b/deep/f", "stays"):
        (src / n).parent.mkdir(parents=True, exist_ok=True)
        (src / n).write_text("f")
    for d in (src, src / "a", src / "b", src / "b/deep"):
        d.chmod(0o775)
    job = _backup(tmp_path, engine, tmp_path / "repo", src)
    if engine != "kopia":
        shutil.copytree(src, docs)
    D = _helper(tmp_path, {"restic_jobs" if engine == "restic" else "backup_jobs": [job]}, host=os.uname().nodename if engine == "borg" else "pc")
    if engine != "kopia":
        man = tmp_path / "w/x/manifest.json"
        man.write_text(json.dumps({**json.loads(man.read_text()), "home": str(tmp_path / "old"), "files": [
            {"cat": "app", "path": "~/.config/backupmanager/state.json", "member": "files/0"}]}))
    (docs / "a/f").unlink()
    shutil.rmtree(docs / "b/deep")
    for d in (docs, docs / "a", docs / "b"):
        d.chmod(0o700)
    assert D("check", f"{engine}:j")[0] == "part"
    D("bring", f"{engine}:j")
    assert (docs / "a/f").exists() and (docs / "b/deep/f").exists()
    assert [oct(d.stat().st_mode & 0o777) for d in (docs, docs / "a", docs / "b", docs / "b/deep")] == ["0o700", "0o700", "0o700", "0o775"]


RESTIC_FAKE = """#!/usr/bin/env python3
# a restic that restores to its full paths, and gives every folder above them the backup's mode - as the real one does with --target /
import json, os, sys
a = sys.argv[1:]
top = %r
if "version" in a: print("restic 0.16.4 compiled")
elif "snapshots" in a: print(json.dumps([{"id": "s1", "time": "2026-12-01T01:00:00Z", "paths": [top]}]))
elif "ls" in a:
    for p, t in ((top, "dir"), (top + "/sub", "dir"), (top + "/sub/f", "file")):
        print(json.dumps({"struct_type": "node", "path": p, "type": t, "mode": 0o755}))
elif "restore" in a:
    assert a[a.index("--target") + 1] == "/"
    d = os.path.dirname(top)
    for p in (d, top, top + "/sub"): os.path.isdir(p) or os.mkdir(p); os.chmod(p, 0o777)
    open(top + "/sub/f", "w").write("f")
    if os.path.exists(%r): os.kill(0, 9)
"""


def test_the_folders_above_too_also_when_its_cut_off(tmp_path):
    top, die = tmp_path / "people/me", tmp_path / "die"
    (top / "sub").mkdir(parents=True)
    plan = {"name": "p", "uri": str(tmp_path / "repo"), "paths": [str(top)], "tags": ["plan:p"], "links_seen": {}}
    D = _helper(tmp_path, {"backrest_jobs": [plan]})
    (tmp_path / "sbin/restic").write_text(RESTIC_FAKE % (str(top), str(die)))
    (tmp_path / "sbin/restic").chmod(0o755)
    closed = [top.parent, top, top / "sub"]
    for d in closed:
        d.chmod(0o700)
    die.write_text("")
    assert D("check", "backrest:p")[0] == "empty"
    with pytest.raises(AssertionError):
        D("bring", "backrest:p", pre=["setsid", "-w"])
    assert top.parent.stat().st_mode & 0o777 == 0o777
    D("jobs")           # (what the script asks first, when it's run again)
    assert [d.stat().st_mode & 0o777 for d in closed] == [0o700] * 3
    die.unlink()
    D("check", "backrest:p")
    D("bring", "backrest:p")
    assert [d.stat().st_mode & 0o777 for d in closed] == [0o700] * 3 and (top / "sub/f").read_text() == "f"


def test_the_apps_restores_leave_the_folders_above_alone(tmp_path):
    up = tmp_path / "people/a b"
    place = up / "docs"
    place.mkdir(parents=True)
    for d in (up.parent, up, place):
        d.chmod(0o700)
    cmd = BM.restore_on_disk(["bash", "-c", f'chmod 775 "{up.parent}" "{up}" "{place}"; cat > "{place}/x"; exit 3'], [str(place), str(place / "in/side")])
    r = subprocess.run(cmd, input="text", text=True, capture_output=True, timeout=60)
    assert r.returncode == 3 and (place / "x").read_text() == "text", r
    assert [oct(d.stat().st_mode & 0o777) for d in (up.parent, up, place)] == ["0o700", "0o700", "0o700"]      # (r2-kit-6: the place too)
    # stopped in the middle
    cmd = BM.restore_on_disk(["bash", "-c", f'chmod 775 "{up}"; touch "{tmp_path}/go"; exec sleep 60'], [str(place)])
    p = subprocess.Popen(cmd)
    for _ in range(200):
        if (tmp_path / "go").exists():
            break
        time.sleep(0.05)
    p.terminate()
    assert p.wait(20) != 0 and up.stat().st_mode & 0o777 == 0o700


# ---------- root never writes through a link ----------
@pytest.mark.parametrize("how", ["bring", "whole"])
def test_root_doesnt_write_through_a_link(tmp_path, how):
    top, else_ = tmp_path / "people/me", tmp_path / "else"
    top.mkdir(parents=True)
    else_.mkdir()
    (top / "sub").symlink_to(else_)
    plan = {"name": "p", "uri": str(tmp_path / "repo"), "paths": [str(top)], "tags": ["plan:p"]}
    D = _helper(tmp_path, {"backrest_jobs": [plan]})
    (tmp_path / "sbin/restic").write_text(RESTIC_FAKE % (str(top), str(tmp_path / "no")))
    (tmp_path / "sbin/restic").chmod(0o755)
    assert D("check", "backrest:p")[0] == "empty"
    out = "\n".join(D(how, "backrest:p", ok=False))
    assert "write through links" in out and f"{top}/sub is a link to {else_}" in out and not list(else_.iterdir()), out
    D(how, "backrest:p", KIT_LINKS="1")          # (you looked, and it's yours)
    assert (else_ / "f").read_text() == "f"


def test_a_root_sync_neither(tmp_path):
    _needs("rsync")
    src, cp, else_ = tmp_path / "home/Docs", tmp_path / "copy", tmp_path / "else"
    (cp / "sub").mkdir(parents=True)
    (cp / "sub/f").write_text("f")
    src.mkdir(parents=True)
    else_.mkdir()
    (src / "sub").symlink_to(else_)
    D = _helper(tmp_path, {"syncs": [{"id": "m", "source": str(src), "dest": str(cp), "tool": "rsync", "mode": "oneway", "trigger": "cron-root"}]})
    D("check", "sync:m")
    D("bring", "sync:m", ok=False)
    assert not list(else_.iterdir())


# ---------- r2-modals: Kopia's words ----------
def test_a_folder_called_failover_is_no_failure(tmp_path):
    _needs("kopia")
    src = tmp_path / "home/failover"
    src.mkdir(parents=True)
    (src / "a error.txt").write_text("a")
    job = {**_backup(tmp_path, "kopia", tmp_path / "repo", src), "sources": [str(src)]}
    cfg = next((tmp_path / "home/.config/backupmanager/kopia").glob("*.config"))
    env = {"KOPIA_CONFIG_PATH": str(cfg), "KOPIA_PASSWORD": "pw"}
    snap = json.loads(subprocess.run(["kopia", "snapshot", "list", "--json"], env={**os.environ, **env, "HOME": str(tmp_path / "h2")}, capture_output=True, check=True).stdout)[0]
    D = _helper(tmp_path, {"backup_jobs": [job]})
    (src / "a error.txt").unlink()
    cmd, e = BM.snap_restore_cmd({"kind": "kopia", "envd": env}, {"id": snap["id"], "root": snap["rootEntry"]["obj"], "paths": [str(src)]}, None, str(src), True, "never")
    r = subprocess.run(cmd, env={**e, "HOME": str(tmp_path / "h2")}, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and (src / "a error.txt").exists(), r.stdout
    (src / "a error.txt").unlink()
    D("check", "kopia:j")
    D("bring", "kopia:j")          # (an error ends with 1)
    assert (src / "a error.txt").exists()


# ---------- x-journeys-4: the .sync marker after a restore in the app ----------
def test_markers_come_back_with_their_folder(tmp_path):
    a, m, p, n = (tmp_path / x for x in ("plain", "mirrored", "part", "never"))
    for d in (a, m, p, n):
        (d / "sub").mkdir(parents=True)
        (d / "sub/f").write_text("f")
        if d != n:
            assert BM.ensure_sync_marker(str(d))[0]
    body = (a / ".sync").read_text()
    ident = BM.read_pin(str(a))["id"]
    st = {"restic_jobs": [{"name": "j", "sources": [str(x) for x in (a, m, p, n)], "repo": "/r"}],
          "syncs": [{"id": "s", "source": str(m), "dest": "/nowhere", "mode": "oneway"}]}
    assert BM.markers_after_restore(st, [str(tmp_path)]) == {"put": [], "ask": [], "part": []}
    for d in (a, m, p):
        (d / ".sync").unlink()
    got = BM.markers_after_restore(st, [str(a), str(m), str(p / "sub")])
    assert got == {"put": [str(a)], "ask": [str(m)], "part": [str(p)]}
    assert BM.marker_put_back(str(a)) == (True, "") and BM.read_marker(str(a))[1]["id"] == ident and BM.marker_status(str(a))["state"] == "ok"
    assert "id=" in body
    (m / ".sync").write_text("another")
    assert BM.marker_put_back(str(m))[0] and (m / ".sync").read_text() == "another"

    async def go():
        app = BM.BackupManagerApp()
        asked = []
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            app.state.update(st)
            app._confirm = lambda t, b, label, yes, *x, **k: asked.append((b, yes))
            app._result = lambda t, ok, x: asked.append((x, None))
            (m / ".sync").unlink()
            (a / ".sync").unlink()
            app._markers_after_restore([str(a), str(m)])
            for _ in range(200):     # (until its own question: a home where the app ran before may have it say something else
                await pilot.pause(0.05)     # first, as it starts - 2026-12-22)
                if any(yes for b, yes in asked if str(m) in b or str(a) in b):
                    break
            mine = [(b, yes) for b, yes in asked if str(m) in b or str(a) in b]
            assert (a / ".sync").exists() and not (m / ".sync").exists() and len(mine) == 1 and mine[0][1], asked
            mine[0][1]()
            assert BM.marker_status(str(m))["state"] == "ok"
            app.state.update(restic_jobs=[], syncs=[])
    asyncio.run(go())


# ---------- the second look at all of this ----------
def test_another_program_with_the_old_runs_number(tmp_path):
    """After a restart the number of the run that was cut off belongs to something else: the note stayed, and the app said a restore was going on."""
    _needs("tar")
    docs = tmp_path / "home/Docs"
    docs.mkdir(parents=True)
    (docs / "a").write_text("good")
    D = _helper(tmp_path, {"backup_jobs": [_backup(tmp_path, "tar", tmp_path / "repo", docs)]})
    _zeros(docs / "a")
    notes = _note(tmp_path / "home", docs, None, dirs={str(docs): [docs.stat().st_ino, os.getuid(), os.getgid(), 0o700]})
    for f in list(notes.iterdir()):
        f.rename(notes / f"1-{os.getpid()}{f.suffix}")
    docs.chmod(0o755)
    for x in (".beat", ".json.tmp"):      # (one that was cut off before its note was there)
        (notes / f"2-999999999{x}").write_text("x")
    D("jobs")
    assert docs.stat().st_mode & 0o777 == 0o700 and not list(notes.glob("2-*"))
    d = BM.CONFIG_DIR / "restoring"
    d.mkdir(parents=True, exist_ok=True)
    try:
        shutil.copy(notes / f"1-{os.getpid()}.json", d)
        assert [n["running"] for n in BM.kit_restore_left()] == [False]
        assert any(r["job"] == "Restore script" for r in BM.doctor_checks({}))
    finally:
        shutil.rmtree(d)
    D("check", "tar:j")
    D("bring", "tar:j")
    assert (docs / "a").read_text() == "good" and not list(notes.iterdir())


def _on_off(c, tmp_path, *on):
    """systemctl with a memory: which units are on."""
    d = tmp_path / "units-on"
    d.mkdir()
    for u in on:
        (d / u).write_text("")
    c.stub("systemctl", f"""for U; do :; done
case "$*" in *--user*) ;; *) case "$*" in *is-enabled*) exit 1 ;; esac ;; esac
case "$*" in *is-enabled*) [ -e "{d}/$U" ]; exit ;; *disable*) rm -f "{d}/$U" ;; *enable*) touch "{d}/$U" ;; esac""")
    return lambda: sorted(x.name for x in d.iterdir())


def _two(tmp_path, **far):
    src = tmp_path / "s/Docs"
    src.mkdir(parents=True)
    for n in "ab":
        (src / n).write_text(n)
    job = {**_backup(tmp_path, "tar", tmp_path / "repo", src), "schedule": "daily"}
    (tmp_path / "repo2").mkdir()
    shutil.copy(next((tmp_path / "repo").iterdir()), tmp_path / "repo2/far-2026-12-01_01-00-00.tar.gz")
    return job, {**job, "name": "far", "repo": str(tmp_path / "repo2"), **far}


def test_turn_nothing_on_leaves_on_what_ran(tmp_path):
    """"Turn on the timers? n", then files brought back: the timer that ran on that folder was turned off for it, and stayed off, unsaid."""
    _needs("tar")
    job, far = _two(tmp_path)
    c = _Computer(tmp_path, {"backup_jobs": [job, far]}, units=["tar-backup-j.timer", "tar-backup-far.timer"])
    on = _on_off(c, tmp_path, "tar-backup-far.timer")
    (c.home / "Docs").mkdir()
    (c.home / "Docs/a").write_text("a")
    out, _ = c.talk(("Turn on the timers", "n"), ("Number [", "1"))
    assert (c.home / "Docs/b").read_text() == "b" and "disable --now tar-backup-far.timer" in c.asked(), out[-3000:]
    assert on() == ["tar-backup-far.timer"], out[-3000:]
    assert not (c.home / ".config/backupmanager/restoring/off").exists()


@pytest.mark.parametrize("cut", [False, True])
def test_a_job_made_since_the_backup_waits_too_and_runs_again(tmp_path, cut):
    """Its timer went on over half files; and turned off for the restore when the power went, nothing turned it on again."""
    _needs("tar")
    job, far = _two(tmp_path)
    c = _Computer(tmp_path, {"backup_jobs": [job]}, units=["tar-backup-j.timer"])
    on = _on_off(c, tmp_path, "tar-backup-far.timer")
    cfg = c.home / ".config/backupmanager"
    cfg.mkdir(parents=True)
    (cfg / "state.json").write_text(json.dumps({"backup_jobs": [job, far]}))
    real = shutil.which("tar")
    c.stub("tar", f"""case " $* " in *" --strip-components"*) ls {tmp_path}/units-on > {tmp_path}/during; {'kill -9 0' if cut else ''} ;; esac; exec {real} "$@" """, log=False)
    r = c.run("--yes", "--data")
    assert (tmp_path / "during").read_text() == "", r.stdout[-3000:]
    if cut:
        assert on() == []
        (c.bin / "tar").unlink()
        r = c.run("--yes", "--data")
    assert (c.home / "Docs/b").read_text() == "b" and on() == ["tar-backup-far.timer", "tar-backup-j.timer"], r.stdout[-3000:]
    assert "1 of 1 job(s) have all their files" in r.stdout and "far" in [j["name"] for j in json.loads((cfg / "state.json").read_text())["backup_jobs"]]
    assert not (cfg / "restoring/off").exists()


def test_a_mirror_that_calls_the_folder_something_else_is_asked_about(tmp_path):
    """The backup says /home/x/Docs, the mirror a link to it (or the same with a slash): the marker came back unasked, and the mirror deleted."""
    d, ln = tmp_path / "Docs", tmp_path / "ln"
    d.mkdir()
    (d / "f").write_text("f")
    ln.symlink_to(d)
    assert BM.ensure_sync_marker(str(d))[0]
    (d / ".sync").unlink()
    jobs = {"restic_jobs": [{"name": "j", "sources": [str(d)], "repo": "/r"}]}
    for sync in ({"source": str(ln), "dest": "/nowhere"}, {"source": str(d) + "/", "dest": "/nowhere", "mode": "oneway"}, {"source": "/nowhere", "dest": str(ln), "mode": "bisync"}):
        got = BM.markers_after_restore({**jobs, "syncs": [{"id": "s", **sync}]}, [str(d)])
        assert str(d) in got["ask"] and not got["put"], (sync, got)
    assert BM.markers_after_restore({**jobs, "syncs": [{"id": "s", "source": str(ln), "dest": "/nowhere", "mode": "copy"}]}, [str(d)])["put"] == [str(d)]
    # (the restore script put it away, over files that may be half: it isn't the app's to bring back)
    r = BM.CONFIG_DIR / "restoring"
    r.mkdir(parents=True, exist_ok=True)
    try:
        (r / "1-999999999.json").write_text(json.dumps({"key": "tar:j", "dir": str(d), "names": None, "root": False, "stamps": False, "ok": []}))
        assert BM.markers_after_restore(jobs, [str(d)]) == {"put": [], "ask": [], "part": [str(d)]}
    finally:
        shutil.rmtree(r)


def test_only_what_was_turned_on_is_said(tmp_path, monkeypatch):
    d = BM.CONFIG_DIR / "restoring"
    monkeypatch.setattr(BM, "SYSTEMD_USER_DIR", tmp_path)
    monkeypatch.setattr(BM, "install_job_script_copy", lambda: (True, ""))
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a, **k: (True, ""))
    d.mkdir(parents=True, exist_ok=True)
    try:
        (d / "needs-app").write_text("gone.timer\n")
        assert BM.kit_left_for_app() == [] and not (d / "needs-app").exists()
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_what_the_app_filled_in_is_no_change_of_yours(tmp_path):
    """Settings of an older version, opened in the app since, and a backup without logins: every such job was "changed", and its sync stayed paused."""
    _needs("rsync")
    a, b = tmp_path / "home/a", tmp_path / "usb/b"
    sync = {"id": "s", "source": str(a), "dest": str(b), "tool": "rsync", "mode": "oneway", "trigger": "realtime"}
    job = {"name": "j", "source": str(tmp_path / "none"), "repo": "rest:https://nas.local/r", "password_file": str(tmp_path / "pw")}
    c = _Computer(tmp_path, {"syncs": [sync], "restic_jobs": [job]}, units=["rclone-sync-s.service"])
    a.mkdir()
    (a / "f").write_text("f")
    r = c.run("--yes")
    assert "are PAUSED" in r.stdout, r.stdout[-2000:]
    st = c.home / ".config/backupmanager/state.json"
    now = json.loads(st.read_text())
    now["syncs"][0].update(dests=[str(b)], schedule="0 * * * *", skip=[])
    now["restic_jobs"][0].update(repo="rest:https://me:pw@nas.local/r", excludes=[], extra_repos=[])
    st.write_text(json.dumps(now))
    shutil.copytree(a, b)
    r = c.run("--yes")
    assert "you changed when it runs" not in r.stdout and "enable --now rclone-sync-s.service" in c.asked(), r.stdout[-2500:]
    r = c.run("--yes", "--files")
    assert "Changed here since" not in r.stdout, r.stdout[-2500:]
    now = json.loads(st.read_text())
    now["syncs"][0]["source"] = "/else"
    st.write_text(json.dumps(now))
    assert "Changed here since this backup, and as they were in it again" in c.run("--yes", "--files").stdout
