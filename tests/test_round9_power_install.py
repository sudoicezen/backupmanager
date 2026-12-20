"""Power cuts right after a save (arena-power-4, 4b, 5): every file a job, an alert, a login or a restore needs is flushed beside its place
before it takes the old one's, root's too; and one that an older version left empty is said and written again, never "edited by hand"."""
import contextlib
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

import pytest
from conftest import load_bm

BM = load_bm()
EMPTY = "is empty (a power cut"


@pytest.fixture()
def world(tmp_path, monkeypatch):
    """A home and a /etc of its own; sudo runs what it's given (as you), systemctl is written down."""
    w = type("W", (), {})()
    w.top, w.user, w.etc, w.lib, w.scripts, w.sec = tmp_path, *(tmp_path / n for n in ("units", "etc", "rootlib", "scripts", "secrets"))
    w.hooks, w.asked = tmp_path / "hooks", []
    for d in (w.user, w.etc, w.lib, w.scripts, w.sec, w.hooks):
        d.mkdir()
    for k, v in {"SYSTEMD_USER_DIR": w.user, "SYSTEMD_SYSTEM_DIR": w.etc, "SYSTEM_UNIT_DIR": w.etc, "ROOT_LIB_DIR": w.lib,
                 "_LEGACY_ROOT_LIB_DIR": tmp_path / "old", "SCRIPTS_DIR": w.scripts, "RESTIC_SECRETS_DIR": w.sec, "HOOKS_DIR": w.hooks,
                 "GENERATED_DB": tmp_path / "generated.json", "DEMO": False}.items():
        monkeypatch.setattr(BM, k, v)
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a: (w.asked.append(a), (True, "enabled"))[1])
    monkeypatch.setattr(BM, "linger_note", lambda: "")
    monkeypatch.setattr(BM, "running_script_path", lambda: Path(BM.__file__))
    monkeypatch.setattr(BM, "_run_quiet", lambda cmd, **k: (w.asked.append(tuple(cmd)), (0, ""))[1])
    w.job = lambda name, **kw: {"name": name, "source": "/x", "sources": ["/x"], "repo": f"/r/{name}", "schedule": "daily",
                                "password_file": str(w.sec / f"{name}.pass"), **kw}
    return w


class Cut:
    """A disk where only what was flushed outlives a power cut: what each fsync saw is kept, and which folder came after which rename."""
    def __init__(self, m):
        self.done, self.named, self.renames = {}, set(), []
        real, rep = os.fsync, os.replace

        def fsync(fd):
            real(fd)
            p = os.readlink(f"/proc/self/fd/{fd}")
            if os.path.isdir(p):
                self.named |= {os.path.join(p, n) for n in os.listdir(p)}
            else:
                self.done[os.stat(p).st_ino] = Path(p).read_bytes()

        def replace(a, b, **k):
            # (the file that takes a place is on the disk already, or a cut leaves it empty)
            assert self.done.get(os.stat(a).st_ino) == Path(a).read_bytes(), f"{b} took its place before it was flushed"
            self.renames.append(str(b))
            self.named.discard(str(b))
            rep(a, b, **k)
        m.setattr(BM.os, "fsync", fsync)
        m.setattr(BM.os, "replace", replace)

    def lost(self, files):
        return [str(f) for f in files if not f.is_symlink() and (self.done.get(f.stat().st_ino) != f.read_bytes() or str(f) not in self.named)]


def made(w):
    return [p for d in (w.user, w.etc, w.lib, w.scripts, w.sec, w.hooks) for p in d.rglob("*") if p.is_file()]


# ----- (a) put in place -----
def test_put_file_leaves_the_old_one_whole(tmp_path, monkeypatch):
    f = tmp_path / "a.service"
    with monkeypatch.context() as m:
        c = Cut(m)
        BM.put_file(f, "one\n", None)
        assert f.read_text() == "one\n" and f.stat().st_mode & 0o777 == 0o644 and not c.lost([f])
        f.chmod(0o600)
        BM.put_file(f, "two\n", None)
        assert f.stat().st_mode & 0o777 == 0o600 and not c.lost([f])
        c.done.clear()
        was = f.stat().st_ino
        BM.put_file(f, "two\n", 0o600)      # (the same again: not made anew, but flushed — an older version may have left it unflushed)
        assert f.stat().st_ino == was and not c.lost([f])
    ln = tmp_path / "link.service"
    ln.symlink_to(f)
    BM.put_file(ln, "three\n", 0o755)
    assert ln.is_symlink() and f.read_text() == "three\n" and f.stat().st_mode & 0o777 == 0o755
    BM.put_file(ln, b"four", 0o700, link=False)
    assert not ln.is_symlink() and f.read_text() == "three\n"
    masked = tmp_path / "masked.timer"
    masked.symlink_to("/dev/null")
    BM.put_file(masked, "x")
    assert os.readlink(masked) == "/dev/null"

    def full(_fd):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(BM.os, "fsync", full)
    with pytest.raises(OSError):
        BM.put_file(f, "half")
    assert f.read_text() == "three\n" and sorted(p.name for p in tmp_path.iterdir()) == ["a.service", "link.service", "masked.timer"]


def root_sh(tmp_path, dest, data, mode="0644", path="", **kw):
    return subprocess.run(["sh", "-c", BM.ROOT_INSTALL_SH, "install", mode, str(dest), *kw.get("args", [])], input=data, capture_output=True,
                          env={**os.environ, "PATH": f"{path}:{os.environ['PATH']}" if path else os.environ["PATH"]})


def test_root_install_flushes_before_it_moves(tmp_path):
    tools, log, dest = tmp_path / "bin", tmp_path / "log", tmp_path / "new" / "a.service"
    tools.mkdir()
    for n in ("sync", "mv"):
        (tools / n).write_text(f'#!/bin/sh\necho "{n} $*" >> {log}\nexec {shutil.which(n)} "$@"\n')
        (tools / n).chmod(0o755)
    r = root_sh(tmp_path, dest, b"one\x00\xff", "0700", tools)
    said = log.read_text().splitlines()
    assert r.returncode == 0, r.stderr
    assert dest.read_bytes() == b"one\x00\xff" and dest.stat().st_mode & 0o777 == 0o700 and dest.parent.stat().st_mode & 0o777 == 0o755
    assert [x.split()[0] for x in said] == ["sync", "sync", "mv", "sync"] and ".new-" in said[1] and said[3].endswith(str(dest.parent)), said
    was = dest.stat().st_ino
    log.unlink()
    assert root_sh(tmp_path, dest, b"one\x00\xff", "0700", tools).returncode == 0
    assert dest.stat().st_ino == was and log.read_text() == f"sync -- {dest} {dest.parent}\n"
    assert root_sh(tmp_path, dest, b"one\x00\xff", "0600").returncode == 0 and dest.stat().st_mode & 0o777 == 0o600
    assert os.listdir(dest.parent) == ["a.service"]


@pytest.mark.parametrize("broken", ["cat", "chmod", "mv", "sync"])
def test_root_install_that_fails_leaves_the_old_file(tmp_path, broken):
    tools, dest = tmp_path / "bin", tmp_path / "d" / "p.pass"
    tools.mkdir()
    dest.parent.mkdir()
    dest.write_text("old")
    (tools / broken).write_text("#!/bin/sh\nexit 1\n")
    (tools / broken).chmod(0o755)
    assert root_sh(tmp_path, dest, b"new", "0600", tools).returncode != 0
    assert dest.read_text() == "old" and os.listdir(dest.parent) == ["p.pass"]


def test_every_kind_of_job_is_on_the_disk_when_it_is_saved(world, monkeypatch):
    w = world
    src, dst = w.top / "a", w.top / "b"
    src.mkdir()
    dst.mkdir()
    st = {"restic_jobs": [], "backup_jobs": [], "syncs": []}
    with monkeypatch.context() as m:
        c = Cut(m)
        r = w.job("r", check={"enabled": True}, drill={"enabled": True}, limits={"up_kib": 5, "auto_unlock": True})
        BM.ensure_restic_password_file("r", raw_password="pw")
        done = [BM.write_whole_job("restic", r, st), BM.install_check("restic", r, st)[:2], BM.install_drill_timer("restic", r)]
        for e in ("borg", "kopia", "tar"):
            done.append(BM.generate_engine_backup_files(w.job(e, engine=e), st))
        for trig in ("cron-user", "realtime"):
            done.append(BM.apply_sync_job(st, {"id": trig, "label": trig, "source": str(src), "dest": str(dst), "mode": "oneway", "tool": "rsync",
                                               "trigger": trig, "schedule": "0 3 * * *", "scheduler": "timer"}))
        done += [BM.write_cfgbak_job_units({"name": "c", "schedule": "daily"}), BM.trash_install_timer("7"), BM.install_pbs_job(
            {"name": "p", "sources": ["/x"], "repository": "u@pam@h:s", "schedule": "daily", "password_file": "/p"}),
            BM.install_health_timer({"notify": {"stale_alerts": True}})]
        BM.generate_mount_service({"name": "m", "remote": "x:", "mount_point": str(w.top / "mp")})
    assert all(ok for ok, _ in done), done
    files = made(w)
    assert len(files) > 25 and {p.suffix for p in files} >= {".sh", ".service", ".timer", ".pass"}
    assert not c.lost(files)


def test_links_systemd_makes_are_flushed_too(tmp_path, monkeypatch):
    units = tmp_path / "u"
    (units / "timers.target.wants").mkdir(parents=True)
    seen = []

    def run(cmd, **_k):
        if "enable" in cmd:
            (units / "timers.target.wants" / "a.timer").symlink_to("../a.timer")
        return subprocess.CompletedProcess(cmd, 0, "", "")
    real = os.fsync
    monkeypatch.setattr(BM.os, "fsync", lambda fd: (seen.append((os.readlink(f"/proc/self/fd/{fd}"), os.listdir(fd))), real(fd))[1])
    monkeypatch.setattr(BM.subprocess, "run", run)
    monkeypatch.setattr(BM, "SYSTEMD_USER_DIR", units)
    monkeypatch.setattr(BM, "SYSTEMD_SYSTEM_DIR", units)
    for go in (lambda: BM.run_systemctl_user("enable", "--now", "a.timer"), lambda: BM.root_systemctl("enable", "--now", "a.timer"),
               lambda: BM._run_quiet(["sudo", "-n", "systemctl", "enable", "--now", "a.timer"])):
        seen.clear()
        go()
        assert (str(units / "timers.target.wants"), ["a.timer"]) in seen and any(p == str(units) for p, _ in seen)
        (units / "timers.target.wants" / "a.timer").unlink()


def test_app_and_add_ons(tmp_path, monkeypatch):
    for k, v in {"MODULES_DIR": tmp_path / "m", "ALERT_BIN": tmp_path / "bin" / "bm-alert.py", "CFGBAK_JOB_BIN": tmp_path / "bin" / "app.py",
                 "CENTRAL_DIR": tmp_path / "c", "CENTRAL_SCRIPT": tmp_path / "c" / "backupmanager.py", "CENTRAL_CMD": tmp_path / "c" / "backupmanager"}.items():
        monkeypatch.setattr(BM, k, v)
    monkeypatch.setattr(BM, "_ensure_path_line", lambda: [])
    monkeypatch.setattr(BM, "running_script_path", lambda: Path(BM.__file__))
    (tmp_path / "bin").mkdir()
    BM.ALERT_BIN.write_text("")
    BM.CFGBAK_JOB_BIN.write_text("")      # (left empty by a cut: the next start writes both again)
    mid = next(iter(BM.MODULE_INDEX))
    monkeypatch.setattr(BM, "fetch_module_bytes", lambda f, s: (b"# add-on\n", ""))
    with monkeypatch.context() as m:
        c = Cut(m)
        assert BM.install_alert_helper() and BM.install_job_script_copy(b'APP_VERSION = "9999.1.1.1"\n')[0]
        assert BM.download_module(mid)[0] and BM.install_central()[0]
    files = [p for d in ("m", "bin", "c") for p in (tmp_path / d).iterdir()]
    assert len(files) == 5 and all(p.stat().st_size for p in files) and not c.lost(files)


def test_saving_flushes_each_file_once(world, monkeypatch):
    """A slow disk takes 10 to 60 ms for a flush: a save stays under two dozen of them, and saving again without a change makes no file anew."""
    w, n = world, []
    job, st, real = w.job("r"), {}, os.fsync
    assert BM.generate_restic_backup_files(w.job("first"), st)[0]      # (the very first save also makes the app's own files: two more, once)
    with monkeypatch.context() as m:
        m.setattr(BM.os, "fsync", lambda fd: (n.append(1), real(fd))[1])
        assert BM.generate_restic_backup_files(job, st)[0]
        assert len(n) <= 12, len(n)
    was = {p: p.stat().st_ino for p in made(w)}
    assert BM.generate_restic_backup_files(job, st)[0]
    assert {p: p.stat().st_ino for p in made(w)} == was


def test_a_password_is_on_the_disk_before_the_old_file_goes(world, monkeypatch):
    """Renaming a job, removing one, converting a plan: each made a copy of the password, unflushed, and took the first one away."""
    w = world
    for k, v in {"CONFIG_DIR": w.top, "TRASH_DIR": w.top / "trash", "RESTIC_LOGS_DIR": w.top / "logs"}.items():
        monkeypatch.setattr(BM, k, v)
    monkeypatch.setattr(BM, "save_state", lambda s: None)
    for e in ("restic", "borg"):
        pw = w.sec / (("" if e == "restic" else "borg-") + "old.pass")
        pw.write_text("the only one\n")
        pw.chmod(0o600)
        job = w.job("old", password_file=str(pw), **({} if e == "restic" else {"engine": e}))
        with monkeypatch.context() as m:
            c = Cut(m)
            assert "Couldn't" not in BM.trash_save(e, job, [pw])
            BM.rename_backup_job({"restic_jobs": [job]} if e == "restic" else {"backup_jobs": [job]}, e, job, "new")
        new = Path(job["password_file"])
        assert new.name.endswith("new.pass") and new.read_text() == "the only one\n" and new.stat().st_mode & 0o777 == 0o600 and not pw.exists()
        assert not c.lost([new, *(p for p in (w.top / "trash").rglob("*") if p.is_file())])
        new.unlink()
        shutil.rmtree(w.top / "trash")


def test_a_converted_plans_password_is_flushed(world, monkeypatch):
    w = world
    monkeypatch.setattr(BM, "br_convert_secret_bytes", lambda d: (b"pw\n", b"A=b\n"))
    monkeypatch.setattr(BM, "restic_repo_not_yours", lambda r: "stop here")
    me = type("Me", (), {"state": {}})()
    plan = {"name": "plan", "plan_id": "plan", "paths": ["/x"], "uri": "/repo", "repo": "/repo", "schedule": "daily"}
    draft = {"name": "n", "repo": "/repo", "extra_repos": []}
    with monkeypatch.context() as m:
        c = Cut(m)
        assert "stop here" in BM.BackupManagerApp._br_convert_steps(me, plan, draft, {"notes": [], "written": [], "was_on": False})
    got = sorted(w.sec.iterdir())
    assert [p.name for p in got] == ["n--0.env", "n--0.pass"] and not c.lost(got) and all(p.stat().st_mode & 0o777 == 0o600 for p in got)


async def test_a_new_ssh_key_is_flushed(bm, tmp_path, monkeypatch):
    monkeypatch.setattr(bm, "SSH_DIR", tmp_path / "ssh")
    monkeypatch.setattr(bm, "press_enter", lambda *a: None)

    def keygen(cmd, **_k):
        f = Path(cmd[cmd.index("-f") + 1])
        f.write_text("key")
        Path(f"{f}.pub").write_text("pub")
        return subprocess.CompletedProcess(cmd, 0)
    app, asked, seen = bm.BackupManagerApp(), [], set()
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.pause(0.3)
        monkeypatch.setattr(app, "suspend", contextlib.nullcontext)
        monkeypatch.setattr(app, "push_screen", lambda form, go=None: asked.append(go))
        monkeypatch.setattr(app, "refresh_ssh_page", lambda: None)
        app._ssh_generate_key()
        with monkeypatch.context() as m:
            m.setattr(bm, "fsync_folder", lambda *p: seen.update(map(str, p)))
            m.setattr(bm.subprocess, "run", keygen)
            asked[-1]({"name": "k", "type": "ed25519", "comment": ""})
    assert (tmp_path / "ssh" / "k").read_text() == "key" and seen >= {str(tmp_path / "ssh" / n) for n in (".", "k", "k.pub")}


def test_saving_a_cron_line_never_waits_for_a_whole_backup(monkeypatch):
    """`sync -f` waits for everything on the disk: half a minute of a window that stands still."""
    waited = []

    class Busy:
        def __init__(self, *a, **k):
            pass

        def wait(self, timeout=None):
            waited.append(timeout)
            raise subprocess.TimeoutExpired("sync", timeout)
    monkeypatch.setattr(BM.subprocess, "Popen", Busy)
    BM.crontab_to_disk()
    assert waited and waited[0] <= 10


# ----- (b) the ones an older version left empty -----
def empty(*files):
    for f in files:
        Path(f).write_text("")


def about(f, r):
    return re.search(rf"(^|[\s/]){re.escape(f.name)}\b", r["problem"])


def rows(st, text=EMPTY):
    return [r for r in BM.doctor_checks(st) if text in r["problem"]]


@pytest.fixture()
def saved(world, monkeypatch):
    """One job of each kind, saved whole; root's files stand in a folder of the test."""
    w = world
    monkeypatch.setattr(BM, "get_rclone_remotes_detailed", lambda: [])
    (w.sec / "r.pass").write_text("pw\n")
    (w.sec / "r.pass").chmod(0o600)
    r, b = w.job("r", check={"enabled": True}), w.job("b", engine="borg", password_file=str(w.sec / "r.pass"))
    s = {"id": "s", "label": "s", "source": "/a", "dest": "/b", "mode": "oneway", "tool": "rsync", "trigger": "cron-root", "schedule": "0 3 * * *",
         "scheduler": "timer"}
    p = {"name": "plan", "plan_id": "plan", "paths": ["/x"], "uri": "/repo", "repo": "/repo", "schedule": "daily", "maps": [], "tags": [], "host": "h"}
    st = {"restic_jobs": [r], "backup_jobs": [b], "syncs": [s], "backrest_jobs": [p], "cfgbak_jobs": [{"name": "c", "schedule": "daily"}],
          "replications": [], "snapshot_jobs": [{"name": "snap", "fs": "zfs", "target": "t/a", "schedule": "daily", "unit_base": "backupmanager-snap-snap"}],
          "settings_format": BM.SETTINGS_FORMAT}
    BM.generate_restic_backup_files(r, st)
    BM.install_check("restic", r, st)
    BM.generate_engine_backup_files(b, st)
    BM.write_cfgbak_job_units(st["cfgbak_jobs"][0])
    w.root = {}
    for k, stem in (("plan", "backupmanager-backrest-plan"), ("s", "backupmanager-sync-s"), ("snap", "backupmanager-snap-snap")):
        for ext in ("service", "timer"):
            (w.etc / f"{stem}.{ext}").write_text("[Unit]\n")
        (w.lib / f"{'rclone-sync-s' if k == 's' else stem}.sh").write_text("#!/bin/bash\n")
    w.st = st
    return w


def test_nothing_is_said_when_nothing_is_empty(saved):
    assert BM.emptied_files(saved.st) == [] and not rows(saved.st)
    assert not any(EMPTY in x for x in BM.sync_overdue(saved.st))


def test_an_empty_file_is_never_fine(saved, monkeypatch):
    w = saved
    hit = [w.user / "restic-backup-r.timer", w.user / "borg-backup-b.service", w.scripts / "restic-backup-r.sh", w.scripts / "backupmanager-check-restic-backup-r.sh",
           w.etc / "backupmanager-backrest-plan.timer", w.lib / "rclone-sync-s.sh", w.etc / "backupmanager-snap-snap.service",
           w.user / "backupmanager-cfgbak-c.timer", w.etc / f"{BM.OUTBOX_UNIT}-{os.getuid()}.path", w.etc / f"{BM.DISK_HEALTH_UNIT}.timer"]
    monkeypatch.setattr(BM, "_run_quiet", lambda cmd, **k: (1, "masked") if "is-enabled" in cmd else (0, ""))     # (what systemd says of them)
    for f in hit:
        if f.suffix == ".sh" and f.exists():
            f.write_bytes(b"\0" * 900)      # (a cut can also leave the length and only zeros)
        else:
            empty(f)
    empty(w.user / "restic-backup-old.timer", w.scripts / "mine.sh")      # (no job's: not ours to say)
    said = BM.doctor_checks(w.st)
    assert not [r for r in said if "edited by hand" in r["problem"] and "pre" not in r["problem"]]
    got = {f.name: [r for r in said if about(f, r) and "empty" in r["problem"]] for f in hit}
    assert all(len(v) == 1 and v[0]["sev"] == "❌" for v in got.values()), {k: len(v) for k, v in got.items()}
    assert all(v[0]["action"] == ("rewrite-all" if k.startswith((BM.OUTBOX_UNIT, BM.DISK_HEALTH_UNIT)) else "regen") for k, v in got.items())
    assert not [r for r in said if r["action"].startswith("enable:") and any(about(f, r) for f in hit)]
    assert {r["path"] for r in BM.emptied_files(w.st)} == set(map(str, hit))


def test_roots_own_file_full_of_zeros(saved, monkeypatch):
    """One only root may read, with its length left and nothing but zeros in it: sudo looks. Not knowing never means empty."""
    w = saved

    def sudo(cmd, input=None, **_k):
        if cmd[:2] != ["sudo", "-n"]:
            return 0, "enabled"
        f = Path(cmd[-1])
        if cmd[2] == "sh" and f.exists():
            f.chmod(0o600)
            r = subprocess.run(cmd[2:], capture_output=True, text=True)
            f.chmod(0)
            return r.returncode, r.stdout + r.stderr
        return 1, ""
    monkeypatch.setattr(BM, "_run_quiet", sudo)
    f = w.lib / "backupmanager-backrest-plan.sh"
    for data, blank in ((b"", True), (b"\0" * 9000, True), (b"\r\n\t ", True), (b"#!/bin/bash\n", False), (b"0", False), (b"\\000", False)):
        f.chmod(0o600)
        f.write_bytes(data)
        f.chmod(0)
        assert BM.root_file_is_blank(f) is blank, data
        assert bool([r for r in BM.doctor_checks(w.st) if about(f, r) and "empty" in r["problem"] and r["action"] == "regen"]) is blank
    assert not BM.root_file_is_blank(w.lib / "none.sh") and not BM.root_file_is_blank(w.lib)
    monkeypatch.setattr(BM, "_run_quiet", lambda cmd, **k: (1, "sudo: a password is required"))
    assert not BM.root_file_is_blank(f)


def test_masked_by_a_person_is_another_thing(saved, monkeypatch):
    t = saved.user / "restic-backup-r.timer"
    t.unlink()
    t.symlink_to("/dev/null")
    monkeypatch.setattr(BM, "_run_quiet", lambda cmd, **k: (1, "masked") if cmd[-2:] == ["is-enabled", t.name] else (0, "enabled"))
    assert BM.emptied_files(saved.st) == []
    r, = [r for r in BM.doctor_checks(saved.st) if about(t, r)]
    assert "masked by hand" in r["problem"] and "unmask" in r["fix"] and not r["action"]


def test_an_empty_password_file(saved):
    empty(saved.sec / "r.pass")
    got = rows(saved.st)
    assert len(got) == 2 and all("password file" in r["problem"] and not r["action"] and "recovery sheet" in r["fix"] for r in got)


def test_files_that_are_gone(saved):
    t = saved.user / "restic-backup-r.timer"
    t.unlink()
    r, = BM.emptied_files(saved.st)
    assert r["gone"] and r["path"] == str(t)
    for off in ({"schedule": "manual"}, {"timer_enabled": False}):
        assert BM.emptied_files({**saved.st, "restic_jobs": [{**saved.st["restic_jobs"][0], **off}]}) == []
    BM.GENERATED_DB.unlink()      # (settings brought to another computer: never written here)
    assert BM.emptied_files(saved.st) == []


@pytest.mark.parametrize("off", [{"schedule": "manual"}, {"timer_enabled": False}])
def test_a_job_without_a_timer_has_no_missing_one(saved, off):
    """Met in passing: the Doctor called the timer of a job that runs by hand missing, for ever (writing its files again makes none)."""
    job = {**saved.st["restic_jobs"][0], **off, "check": {}}
    for f in saved.user.glob("backupmanager-check-*"):
        f.unlink()
    st = {**saved.st, "restic_jobs": [job]}
    assert BM.generate_restic_backup_files(job, st)[0] and not (saved.user / "restic-backup-r.timer").exists()
    got = [r for r in BM.doctor_checks(st) if r["ref"] is job and "timer" in r["problem"] and "check-" not in r["problem"]]
    assert [r["sev"] for r in got] == ([] if "schedule" in off else ["ℹ️"]), got
    assert "restic-backup-r.timer" not in BM.artifacts_text(st, "restic", job).split("Run it by hand")[0]


def test_the_overdue_look_says_it_at_once(saved, monkeypatch):
    w = saved
    monkeypatch.setattr(BM, "last_backup_results", lambda k, j: {"last_success": time.time() - 3600, "last_time": time.time() - 3600, "last_ok": True})
    monkeypatch.setattr(BM, "last_check_result", lambda *a: "")
    monkeypatch.setattr(BM, "last_drill_result", lambda *a: "")
    assert not any(r["stale"] for r in BM.backup_health(w.st))
    empty(w.etc / "backupmanager-backrest-plan.service", w.etc / "backupmanager-snap-snap.timer", w.lib / "rclone-sync-s.sh",
          w.etc / f"{BM.OUTBOX_UNIT}-{os.getuid()}.service")
    bad, = [r for r in BM.backup_health(w.st) if r["stale"]]
    assert bad["kind_raw"] == "backrest" and EMPTY in bad["broken"] and "empty" in BM.health_cell(bad)
    late = [x for x in BM.sync_overdue(w.st) if EMPTY in x]
    assert len(late) == 3 and all(any(n in x for x in late) for n in ("'s'", "'snap'", "outbox")), late
    sent = []
    monkeypatch.setattr(BM, "load_state", lambda: {**w.st, "notify": {"stale_alerts": True}})
    monkeypatch.setattr(BM, "send_overdue", lambda st, title, text, **k: sent.append(text) or True)
    for n in ("write_prom_metrics", "anomaly_alerts", "refresh_sizes", "limit_alerts", "save_measured", "sync_reminders"):
        monkeypatch.setattr(BM, n, lambda *a, **k: None)
    monkeypatch.setattr(BM, "disk_forecast", lambda *a, **k: [])
    monkeypatch.setattr(BM, "sync_dests_low_on_space", lambda *a: [])
    BM.run_health_alerts()
    assert sent and "plan" in sent[0] and sent[0].count(EMPTY) == 4


def test_written_again_whatever_it_was(saved, monkeypatch):
    """🔄 Rewrite All Job Files heals the app's own timers, config backups and mounts as well, and never keeps an empty file as "your version"."""
    w, st = saved, saved.st
    st.update(backrest_jobs=[], syncs=[], snapshot_jobs=[], notify={"stale_alerts": True},
              mounts=[{"name": "m", "remote": "x:", "mount_point": str(w.top / "mp")}])
    BM.generate_mount_service(st["mounts"][0])
    BM.install_health_timer(st)
    BM.trash_install_timer(BM.trash_keep_setting(st))
    monkeypatch.setattr(BM, "fh_install_timer", lambda s: (True, ""))
    monkeypatch.setattr(BM, "take_in_settings", lambda s: None)
    files = [p for p in made(w) if p.suffix in (".service", ".timer", ".sh") and w.etc not in p.parents and w.lib not in p.parents]
    good = {p: p.read_text() for p in files}
    assert len(good) > 12
    empty(*files)
    BM.HAND_EDIT_EVENTS.clear()
    notes = BM.rewrite_all_job_files(st, False)
    assert {p: p.read_text() for p in files} == good and not BM.HAND_EDIT_EVENTS and not list(w.top.rglob("*.hand-edited-*"))
    assert not any(n.startswith("⚠️") for n in notes), notes
    empty(w.etc / f"{BM.DISK_HEALTH_UNIT}.timer", w.sec / "r.pass")
    assert BM.rewrite_needs_root(st)
    notes = BM.rewrite_all_job_files(st, False)
    assert any("needs sudo" in n and "Disk health" in n for n in notes) and any(n.startswith("🔑") for n in notes)
    put = {}
    monkeypatch.setattr(BM, "install_outbox", lambda force=False: (True, ""))
    monkeypatch.setattr(BM, "_sudo_install_file", lambda text, dest, mode: (put.__setitem__(Path(dest).name, text), Path(dest).write_text(text), (True, ""))[2])
    BM.rewrite_emptied(st, True)
    assert "OnCalendar=daily" in put[f"{BM.DISK_HEALTH_UNIT}.timer"] and not [r for r in BM.emptied_files(st) if not r["secret"]]


def test_one_job_written_again_takes_its_check_along(saved):
    w, job = saved, saved.st["restic_jobs"][0]
    t = w.user / "backupmanager-check-restic-backup-r.timer"
    good = t.read_text()
    empty(t)
    assert BM.rewrite_side_files("restic", job, w.st) == [] and t.read_text() == good


async def test_the_start_says_it_and_one_button_writes_them(bm, tmp_path, monkeypatch):
    st = bm.load_state()
    units, scripts = tmp_path / "u", tmp_path / "s"
    monkeypatch.setattr(bm, "SYSTEMD_USER_DIR", units)
    monkeypatch.setattr(bm, "SCRIPTS_DIR", scripts)
    monkeypatch.setattr(bm, "SYSTEMD_SYSTEM_DIR", tmp_path / "none")
    monkeypatch.setattr(bm, "ROOT_LIB_DIR", tmp_path / "none")
    units.mkdir()
    scripts.mkdir()
    st["restic_jobs"] = [{"name": "photos", "source": "/x", "sources": ["/x"], "repo": "/r", "schedule": "daily", "password_file": "/none"}]
    bm.generate_restic_backup_files(st["restic_jobs"][0], st)
    bm.save_state(st)
    svc = units / "restic-backup-photos.service"
    svc.write_text("")
    app = bm.BackupManagerApp()
    asked = []
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.pause(0.3)
        monkeypatch.setattr(app, "_confirm", lambda title, body, label, yes, *a, **k: asked.append((title, body, yes)))
        monkeypatch.setattr(app, "_result", lambda *a, **k: asked.append(a))
        app._emptied_look()
        for _ in range(100):
            await pilot.pause(0.1)
            if asked:
                break
        title, body, yes = asked[0]
        assert "don't run" in title and "photos" in body and EMPTY in body and "sudo" not in body
        yes()
        for _ in range(200):
            await pilot.pause(0.1)
            said = [a[0].lower() for a in asked if "your jobs' files" in a[0].lower()]      # (the app's own look at the start may ask as well)
            if svc.stat().st_size and said:
                break
        assert "ExecStart=" in svc.read_text() and said, asked
        asked.clear()
        app._emptied_look()
        await pilot.pause(1)
        assert not asked
    with contextlib.suppress(OSError, ValueError):
        assert json.loads(bm.STATE_FILE.read_text())["restic_jobs"]


# ----- the restore script -----
def test_restore_script_flushes_before_it_moves(tmp_path):
    kit = (Path(__file__).resolve().parents[1] / "tools" / "backupmanager-restore.sh").read_text()
    assert kit == BM.RESTORE_KIT_SH
    cut = kit[kit.index("put_back() {"):kit.index("while [ -z \"${SKIP_FILES:-}\" ]")]
    flush = kit[kit.index("to_disk() {"):].splitlines()[0]
    tools, log = tmp_path / "bin", tmp_path / "log"
    tools.mkdir()
    for n in ("sync", "mv"):
        (tools / n).write_text(f'#!/bin/sh\necho "{n} $*" >> {log}\n{"exit 0" if n == "sync" else "exec " + shutil.which(n) + chr(32) + chr(34) + "$@" + chr(34)}\n')
        (tools / n).chmod(0o755)
    (tmp_path / "src").write_text("new")
    dest = tmp_path / "u" / "a.timer"
    sh = (f'run() {{ "$@"; }}; asroot() {{ "$@"; }}; say() {{ :; }}; SUDO=""; STAMP=1; KEPT=0; DRY=0; HOME={tmp_path}\n{cut}\n{flush}\n'
          f'put_back "" {tmp_path}/src {dest} 600 && to_disk')
    r = subprocess.run(["bash", "-c", sh], capture_output=True, text=True, env={**os.environ, "PATH": f"{tools}:{os.environ['PATH']}"})
    said = log.read_text().splitlines()
    assert r.returncode == 0 and dest.read_text() == "new", r.stderr
    assert [x.split()[0] for x in said] == ["sync", "mv", "sync"] and "restoring" in said[0] and said[2].startswith("sync -f"), said


@pytest.mark.parametrize("skip", [[], ["*.tmp"]])
def test_a_sync_with_nothing_to_skip_isnt_broken(world, tmp_path, skip):
    """The owner's server, 2026-12-20, after the update: two red rows for every sync. Its "Skip these" list was empty because nothing is skipped."""
    for d in ("a", "b"):
        (tmp_path / d).mkdir()
    cloud = {"id": "clouds", "label": "clouds", "source": "one:x", "dest": "two:y", "mode": "oneway", "trigger": "manual"}       # (no folder here at all)
    job = {"id": "pics", "label": "pics", "source": str(tmp_path / "a"), "dest": str(tmp_path / "b"), "mode": "oneway", "trigger": "manual", "skip": skip}
    st = {"syncs": [job, cloud], "mounts": [], "scripts_dir": str(world.scripts)}
    for j in st["syncs"]:
        script = BM.sync_script_path(st, j)
        script.parent.mkdir(parents=True, exist_ok=True)
        script.write_text(BM.render_sync_script(st, j))
        for k, text in BM.sync_helper_files(st, j).items():
            BM.helper_path(script, k).write_text(text)

    def said():
        return [r["problem"] for r in BM.doctor_checks(st) if EMPTY in r["problem"]]
    assert said() == []
    lists = BM.sync_script_path(st, job)
    for k in ("source", "dests", "watch-exclude", "places", *(["skip"] if skip else [])):       # (what ought to hold something still is said)
        f = BM.helper_path(lists, k)
        text = f.read_text()
        f.write_text("")
        assert len(said()) == 1 and f.name in said()[0], (k, said())
        f.write_text(text)
