"""The scheduled config backup holds the imported plans' password files (owner, 2026-12-23): they're root's only, and a
timer has no password - so the app keeps a copy of them that only you can read, and the backup uses it only while it's
what root's folder holds. Never a copy that's older than root's."""
import os
import stat
import subprocess
import tarfile
import time
import types

import pytest

from conftest import load_bm

BM = load_bm()
pytestmark = pytest.mark.skipif(os.geteuid() == 0, reason="root reads every file: nothing would be root's only")



@pytest.fixture
def world(tmp_path, monkeypatch):
    """root's folder (here: yours, closed with chmod 000 for the nights), a sudo that works while a file says so."""
    rootdir = tmp_path / "etc-bm" / "backrest"
    rootdir.mkdir(parents=True)
    (rootdir / "p1.pass").write_text("PLAN-ONE-PASSWORD\n")
    (rootdir / "p1.env").write_text("B2_KEY=x\n")
    (rootdir / "p1.pass.bak-2026").write_text("old\n")
    ok = tmp_path / "sudo-ok"
    real = subprocess.run

    def run(cmd, *a, **k):          # (sudo -n …: done as you while ok is there, else "a password is required")
        if isinstance(cmd, list) and cmd[:2] == ["sudo", "-n"]:
            if not ok.exists():
                return subprocess.CompletedProcess(cmd, 1, b"" if not k.get("text") else "", b"" if not k.get("text") else "")
            return real(cmd[2:], *a, **k)
        return real(cmd, *a, **k)
    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(BM, "BR_SECRET_DIR", rootdir)
    copy = tmp_path / "cfg" / "backrest-secrets"
    monkeypatch.setattr(BM, "BR_SECRET_COPY", copy)
    monkeypatch.setattr(BM, "BR_SECRET_COPY_STAMP", copy / ".copied-at")
    state = {"backrest_jobs": [{"name": "p1", "env": {"B2_KEY": "x"}, "uri": "/srv/repo"}],
             "cfgbak_jobs": [{"name": "nightly", "cats": ["secrets", "app"], "dests": []}]}
    yield {"root": rootdir, "copy": copy, "ok": ok, "state": state}
    os.chmod(rootdir, 0o700)


def _night(w):
    """A timer's run: no password, and root's folder closed to you."""
    w["ok"].unlink(missing_ok=True)
    os.chmod(w["root"], 0)


def _archive(w, tmp_path):
    entries = [e for e in BM.collect_config_files(w["state"]) if e["cat"] == "secrets" and e["root"]]
    work = tmp_path / f"out-{time.monotonic_ns()}"
    work.mkdir()
    ok, summary, path, _name = BM.build_config_archive(entries, {"secrets"}, work)
    assert ok, summary
    with tarfile.open(path) as tar:
        got = {m.name.rsplit("/", 1)[-1]: tar.extractfile(m).read().decode() for m in tar.getmembers()
               if m.isfile() and "/backrest/" in m.name}
        man = BM.json.loads(tar.extractfile("manifest.json").read()) if "manifest.json" in tar.getnames() else {}
    return got, man


def test_the_nightly_backup_holds_the_plans_passwords_from_a_current_copy(world, tmp_path):
    w = world
    assert not BM.br_secret_copy_fresh()
    w["ok"].touch()
    ok, msg = BM.br_secret_copy_refresh()
    assert ok, msg
    assert sorted(p.name for p in w["copy"].iterdir() if not p.name.startswith(".")) == ["p1.env", "p1.pass"]   # (no .bak-)
    assert stat.S_IMODE(w["copy"].stat().st_mode) == 0o700 and stat.S_IMODE((w["copy"] / "p1.pass").stat().st_mode) == 0o600
    assert BM.br_secret_copy_fresh()
    _night(w)
    got, man = _archive(w, tmp_path)
    assert got == {"p1.pass": "PLAN-ONE-PASSWORD\n", "p1.env": "B2_KEY=x\n"}, (got, man.get("skipped"))
    assert not [x for x in man.get("skipped", []) if "/backrest/" in x["path"]]


def test_a_copy_older_than_roots_folder_is_never_used(world, tmp_path, monkeypatch):
    w = world
    w["ok"].touch()
    assert BM.br_secret_copy_refresh()[0]
    # the app writes a new password the way it always does: a new file, renamed into place
    (w["root"] / "p1.pass.new-x").write_text("NEW-PASSWORD\n")
    os.replace(w["root"] / "p1.pass.new-x", w["root"] / "p1.pass")
    os.utime(w["root"], ns=(time.time_ns(), time.time_ns() + 5_000_000))     # (a coarse clock: moved on for sure)
    assert not BM.br_secret_copy_fresh()
    _night(w)
    calls, run = [], subprocess.run
    monkeypatch.setattr(subprocess, "run", lambda cmd, *a, **k: (calls.append(cmd) if cmd[:1] == ["sudo"] else None) or run(cmd, *a, **k))
    got, man = _archive(w, tmp_path)
    monkeypatch.setattr(subprocess, "run", run)
    finds = [c for c in calls if "find" in c and str(w["root"]) in c]
    assert len(finds) == 1, calls          # (one look into root's folder, also on a night the copy is stale)
    assert "PLAN-ONE-PASSWORD\n" not in got.values() and not got, got           # (the old one: never)
    assert {os.path.basename(x["path"]) for x in man["skipped"]} >= {"p1.pass", "p1.env"}, man["skipped"]
    # with your password at hand again, the copy catches up and the next night has the new one
    os.chmod(w["root"], 0o700)
    w["ok"].touch()
    BM.collect_config_files(w["state"])                      # (Run Now / the page: sudo works, so the copy is refreshed)
    assert (w["copy"] / "p1.pass").read_text() == "NEW-PASSWORD\n" and BM.br_secret_copy_fresh()
    _night(w)
    assert _archive(w, tmp_path)[0]["p1.pass"] == "NEW-PASSWORD\n"


def test_a_removed_plans_files_leave_the_copy(world):
    w = world
    w["ok"].touch()
    (w["root"] / "p2.pass").write_text("TWO\n")
    assert BM.br_secret_copy_refresh()[0] and (w["copy"] / "p2.pass").exists()
    (w["root"] / "p2.pass").unlink()
    assert not BM.br_secret_copy_fresh() and BM.br_secret_copy_refresh()[0]
    assert not (w["copy"] / "p2.pass").exists() and (w["copy"] / "p1.pass").exists()


def test_the_doctor_says_so_only_when_it_matters(world):
    w = world
    rows = BM.doctor_br_secret_copy_rows(w["state"])
    assert len(rows) == 1 and rows[0]["action"] == "brsecretcopy" and "1 imported plan" in rows[0]["problem"]
    w["ok"].touch()
    assert BM.br_secret_copy_refresh()[0]
    assert BM.doctor_br_secret_copy_rows(w["state"]) == []                                   # (healthy: nothing said)
    os.utime(w["root"], ns=(time.time_ns(), time.time_ns() + 5_000_000))
    assert BM.doctor_br_secret_copy_rows({**w["state"], "cfgbak_jobs": [{"name": "n", "cats": ["app"]}]}) == []  # (no passwords chosen)
    assert BM.doctor_br_secret_copy_rows({**w["state"], "backrest_jobs": []}) == []
    assert BM.doctor_br_secret_copy_rows(w["state"])


def test_the_copy_is_a_secret_everywhere(world):
    assert BM.fh_secret_path(str(BM.CONFIG_DIR / "backrest-secrets" / "p1.pass"))
    assert BM.cfgbak_is_secret(("backrest-secrets",), "p1.repo")
    assert [BM.br_secret_kept(n) for n in ("p1.pass", "p1.env", "p1.repo", "p1.rclone.conf", "p1.rclone-key", "p1.pre.sh",
                                           "p1.pass.bak-1", ".probe-1.rclone.conf", "p1.pass.new-abc", "p1.pass.old-2026")] == \
        [True] * 6 + [False] * 4


def test_the_app_never_tries_sudo_on_its_own(world, monkeypatch):
    app = BM.BackupManagerApp.__new__(BM.BackupManagerApp)
    app.state = world["state"]
    worked = []
    monkeypatch.setattr(BM.BackupManagerApp, "_br_secret_copy_work", lambda self: worked.append(1), raising=False)
    app._br_secret_copy_tick()
    assert worked == []                                      # (no password given to the app: never tried)
    app._sudo_given_at = time.monotonic()
    app._br_secret_copy_tick()
    assert worked == [1]
    app._sudo_given_at = time.monotonic() - 601
    app._br_secret_copy_tick()
    assert worked == [1]


def test_the_copy_is_stamped_only_when_it_is_all_there(world, monkeypatch):
    w = world
    assert BM.br_secret_copy_refresh() == (False, "needs your password") and not BM.br_secret_copy_fresh()
    w["ok"].touch()
    os.chmod(w["root"] / "p1.env", 0)                       # (one file root's cat can't read)
    assert BM.br_secret_copy_refresh()[0] is False and not BM.br_secret_copy_fresh()
    os.chmod(w["root"] / "p1.env", 0o600)
    real = subprocess.run

    def run(cmd, *a, **k):        # (the app writes a new password while the copy is being made)
        r = real(cmd, *a, **k)
        if isinstance(cmd, list) and cmd[-1:] == [str(w["root"] / "p1.env")]:
            os.utime(w["root"], ns=(time.time_ns(), time.time_ns() + 9_000_000))
        return r
    monkeypatch.setattr(subprocess, "run", run)
    assert BM.br_secret_copy_refresh() == (False, "root's folder changed while it was copied") and not BM.br_secret_copy_fresh()
    monkeypatch.setattr(subprocess, "run", real)
    if w["copy"].exists():
        for f in w["copy"].iterdir():
            f.unlink()
        w["copy"].rmdir()
    os.chmod(w["copy"].parent, 0o500)                      # (the copy's folder can't be made; its own mode it puts right itself)
    try:
        # (said in plain words, as the Doctor shows it: not Python's "[Errno 13] … path")
        assert BM.br_secret_copy_refresh() == (False, "Permission denied") and not BM.br_secret_copy_fresh()
    finally:
        os.chmod(w["copy"].parent, 0o700)


def test_no_folder_of_roots_needs_no_copy(world):
    w = world
    for f in w["root"].iterdir():
        f.unlink()
    w["root"].rmdir()
    assert BM.br_secret_copy_fresh() and BM.br_secret_copy_refresh()[0] and BM.doctor_br_secret_copy_rows(w["state"]) == []
    w["root"].mkdir()      # (for the fixture's clean-up)


def test_a_copy_that_went_stale_after_the_list_is_refused(world, tmp_path, monkeypatch):
    w = world
    w["ok"].touch()
    assert BM.br_secret_copy_refresh()[0]
    with_pw = [e for e in BM.collect_config_files(w["state"]) if e["cat"] == "secrets" and e["root"]]
    assert with_pw and not [e for e in with_pw if e.get("copy")]          # (your password at hand: root's own files)
    _night(w)
    calls = []
    real = subprocess.run
    monkeypatch.setattr(subprocess, "run", lambda cmd, *a, **k: (calls.append(cmd) if cmd[:1] == ["sudo"] else None) or real(cmd, *a, **k))
    entries = [e for e in BM.collect_config_files(w["state"]) if e["cat"] == "secrets" and e["root"]]
    assert len([c for c in calls if "find" in c]) == 1, calls       # (one look a night, not two: each is in the system's log)
    assert entries and all(e.get("copy") and e["readable"] for e in entries)
    os.utime(w["root"], ns=(time.time_ns(), time.time_ns() + 9_000_000))      # (root's folder moves on in between)
    work = tmp_path / "late"
    work.mkdir()
    ok, _summary, path, _n = BM.build_config_archive(entries, {"secrets"}, work)
    with tarfile.open(path) as tar:
        assert not [m for m in tar.getnames() if "/backrest/p1" in m]


def test_the_doctors_fix_copies_them(world):
    w = world
    row = BM.doctor_br_secret_copy_rows(w["state"])[0]
    said, refreshed = [], []
    a = types.SimpleNamespace(state=w["state"], _prime_sudo=lambda: w["ok"].touch() or True,
                              _result=lambda t, ok, text="": said.append((ok, text)),
                              _doctor_refresh_safe=lambda *x: refreshed.append(1), _doctor_run=lambda *x: None)
    BM.BackupManagerApp._doctor_fix(a, row["kind"], row["ref"], row["action"])
    assert said and said[-1][0] and "holds them from now on" in said[-1][1], said
    assert refreshed and BM.br_secret_copy_fresh() and BM.doctor_br_secret_copy_rows(w["state"]) == []
    assert (w["copy"] / "p1.pass").read_text() == "PLAN-ONE-PASSWORD\n"


def test_the_timer_copies_only_for_a_config_backup_with_passwords_and_rests_after_a_failure(world, monkeypatch):
    """The 30-second check (review, 2026-12-28): no config backup holding 🔒 passwords → no copy of root's passwords is
    made in your home by itself; a copy that failed isn't tried again (sudo in the system log) for ten minutes."""
    tries = []
    fake = types.SimpleNamespace(state=world["state"], _sudo_given_at=time.monotonic(),
                                 _br_secret_copy_work=lambda: tries.append(1))
    tick = lambda: BM.BackupManagerApp._br_secret_copy_tick(fake)     # noqa: E731
    world["state"]["cfgbak_jobs"][0]["cats"] = ["app"]
    tick()
    assert tries == [] and not world["copy"].exists()
    world["state"]["cfgbak_jobs"][0]["cats"] = ["app", "secrets"]
    tick()
    assert tries == [1]
    fake._br_secret_copy_failed_at = time.monotonic()
    tick()
    assert tries == [1]
    fake._br_secret_copy_failed_at = time.monotonic() - 601
    tick()
    assert tries == [1, 1]


def test_a_hung_sudo_makes_no_copy_and_no_crash(world, monkeypatch):
    """`sudo cat` that never answers (review, 2026-12-28): no copy, a reason, and the config backup goes on."""
    real = subprocess.run

    def run(cmd, *a, **k):
        if isinstance(cmd, list) and cmd[:3] == ["sudo", "-n", "cat"]:
            raise subprocess.TimeoutExpired(cmd, 15)
        return real(cmd, *a, **k)
    monkeypatch.setattr(subprocess, "run", run)
    world["ok"].touch()
    ok, why = BM.br_secret_copy_refresh()
    assert not ok and "sudo" in why and not BM.br_secret_copy_fresh()


def test_a_plans_run_notes_stay_out_of_the_passwords_folder(tmp_path):
    """The owner, 2026-12-28: a plan whose steps stop containers changed root's passwords folder every run, so the config
    backup's copy of them never counted as current. Its notes go to their own folder; ones an older version left beside
    the steps are moved there first and still done (a container a cut-off run stopped is started again)."""
    steps, notes = tmp_path / "etc-backrest", tmp_path / "plan-notes"
    steps.mkdir()
    (steps / "p1.resume").write_text(f"-c bash touch {tmp_path}/started\n")
    (steps / "p1.after").write_text(f"touch {tmp_path}/after\n")
    before = os.stat(steps).st_mtime_ns
    script = "RUN_LOG=/dev/null\nlog_line() { :; }\n" + BM.pre_hook_bash(str(steps / "p1.pre.sh"), str(notes)) + \
        '\necho "$RESUME_F"\n'
    r = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == str(notes / "p1.resume")
    assert (tmp_path / "started").exists() and (tmp_path / "after").exists(), r.stderr
    assert sorted(os.listdir(steps)) == [] and stat.S_IMODE(os.stat(notes).st_mode) == 0o700
    # a run with nothing left over doesn't touch the passwords folder at all
    before = os.stat(steps).st_mtime_ns
    r = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and os.stat(steps).st_mtime_ns == before, r.stderr
    # every plan's script is written so
    job = {"name": "p1", "plan_id": "p1", "uri": "/srv/repo", "env": {}, "paths": ["/data"], "tags": [], "excludes": [],
           "iexcludes": [], "flags": [], "repo_flags": [], "retention": {}, "host": "h", "webhook": ""}
    assert f"RESUME_F={BM.BR_NOTES_DIR}/p1.resume" in BM.br_script(job)
