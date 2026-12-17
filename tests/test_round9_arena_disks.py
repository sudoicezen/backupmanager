"""Round 9 (2026-12-17): what the arena's disk crew found and reading the fixed code showed was still open. A drive that goes away between
the look at a job's folders and the backup; a mirror whose count of deletions couldn't be written because the system disk is full."""
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest
from conftest import load_bm
from test_round8_restic import box, holds, make, needs, run  # noqa: F401 (box: a fixture)
from test_round9_sync_run import Sync, _two_way, tree

BM = load_bm()


def put(d: Path, n: int) -> None:
    d.mkdir(exist_ok=True)
    for i in range(n):
        (d / f"{d.name}-{i}.txt").write_text(f"{d.name} {i}")


def goes_away(tmp: Path, script: Path, engine: str, drive: Path, bare: bool) -> Path:
    """The drive goes the moment the tool is started for the backup. Armed by making the returned file."""
    bins, armed = tmp / "goes", tmp / "armed"
    bins.mkdir()
    word = {"restic": "backup", "borg": "create", "kopia": "create", "tar": "--ignore-failed-read"}[engine]
    gone = f'mv "{drive}" "{drive}.disk"; mkdir "{drive}"' if bare else f'mkdir "{drive}.disk"; mv "{drive}"/*.txt "{drive}.disk/"'
    (bins / engine).write_text(f'#!/bin/bash\nfor a; do if [ "$a" = {word} ] && [ -e "{armed}" ]; then rm "{armed}"; {gone}; fi; done\n'
                               f'exec {shutil.which(engine)} "$@"\n')
    (bins / engine).chmod(0o755)
    s = script.read_text()
    assert s.startswith("#!")
    first, rest = s.split("\n", 1)
    script.write_text(f'{first}\n{rest}'.replace('export PATH="', f'export PATH="{bins}:'))
    if f"{bins}:" not in script.read_text():
        script.write_text(f'{first}\nexport PATH="{bins}:$PATH"\n{rest}')
    return armed


def back(drive: Path, bare: bool) -> None:
    if bare:
        shutil.rmtree(drive)
        Path(f"{drive}.disk").rename(drive)
    else:
        for f in Path(f"{drive}.disk").iterdir():
            f.rename(drive / f.name)
        Path(f"{drive}.disk").rmdir()


@pytest.mark.parametrize("engine", ["restic", "borg", "kopia", "tar"])
@pytest.mark.parametrize("bare", [True, False], ids=["drive", "emptied"])
@pytest.mark.parametrize("others", [False, True], ids=["alone", "beside-another"])
def test_a_drive_that_goes_just_before_its_read_never_costs_the_last_good_copy(engine, bare, others, box):  # noqa: F811
    tmp, src, _pw = box
    usb = tmp / "usb"
    put(usb, 5), put(src, 3)
    job, script = make(engine, f"late-{engine}-{bare:d}{others:d}", box, sources=[str(src), str(usb)] if others else [str(usb)])
    armed = goes_away(tmp, script, engine, usb, bare)
    run(script)
    assert holds(engine, job, "usb-3.txt")
    armed.touch()
    out = run(script, rc=0 if others else 1)
    assert not armed.exists() and "WENT AWAY" in out, out[-1500:]
    assert holds(engine, job, "usb-3.txt"), out[-1500:]
    out = run(script, rc=0 if others else 1) if bare else run(script)      # (still away: nothing goes then either, nor by hand)
    assert holds(engine, job, "usb-3.txt"), out[-1500:]
    if engine != "kopia":
        run(script, "--prune-only", rc=1)
    assert holds(engine, job, "usb-3.txt")
    back(usb, bare)
    out = run(script)
    assert holds(engine, job, "usb-3.txt") and (engine == "tar" or "are missing" not in out), out[-1500:]      # (tar can't compare: it always says so)
    run(script)
    if engine == "restic":      # (whole again: cleaned up as before, down to the one backup of today)
        env = {**os.environ, "RESTIC_REPOSITORY": job["repo"], "RESTIC_PASSWORD_FILE": job["password_file"]}
        assert "1 snapshots" in subprocess.run(["restic", "snapshots"], env=env, capture_output=True, text=True).stdout


def test_proxmox_looks_again_after_the_backup(tmp_path, monkeypatch):
    monkeypatch.setattr(BM, "CONFIG_DIR", tmp_path / "cfg")
    bins, usb = tmp_path / "bin", tmp_path / "usb"
    bins.mkdir()
    (bins / "proxmox-backup-client").write_text('#!/bin/bash\necho "$1" >> "$PBS_LOG"\n[ "$1" = backup ] && [ -n "$GOES" ] && mv "$GOES" "$GOES.disk" && mkdir "$GOES"\nexit 0\n')
    (bins / "findmnt").write_text("#!/bin/sh\nexit 0\n")
    for f in bins.iterdir():
        f.chmod(0o755)
    put(usb, 5), put(tmp_path / "docs", 2)
    job = {"name": "n", "sources": [str(tmp_path / "docs"), str(usb)], "repository": "u@pbs@h:d", "password_file": "/p", "keep": {"daily": 7}}

    def go(goes=""):
        (tmp_path / "log").write_text("")
        r = subprocess.run(["bash", "-c", BM.pbs_script(job)], capture_output=True, text=True, timeout=60,
                           env={**os.environ, "PATH": f"{bins}:{os.environ['PATH']}", "PBS_LOG": str(tmp_path / "log"), "GOES": goes})
        assert r.returncode == 0, r.stdout + r.stderr
        return r.stdout, (tmp_path / "log").read_text()
    assert "prune" in go()[1]
    out, did = go(str(usb))
    assert "went away" in out and "prune" not in did
    assert "prune" not in go()[1]
    back(usb, True)
    assert "prune" in go()[1]


# ── the system disk is full ───────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("tool", ["rclone", "rsync"])
@pytest.mark.parametrize("files", [12, 60])
def test_a_mirror_that_cant_write_down_its_count_deletes_nothing(tool, files, tmp_path, monkeypatch):
    needs(tool, "unshare")
    full = tmp_path / "full"
    full.mkdir()

    def on_full_disk(*cmd, room=0):
        # (a tiny disk of its own, really full, seen by this command alone)
        sh = (f'mount -t tmpfs -o size=256k x "{full}" && dd if=/dev/zero of="{full}/fill" bs=1k 2>/dev/null; truncate -s -{room} "{full}/fill"; '
              f'export TMPDIR="{full}"; exec "$@"')
        return subprocess.run(["unshare", "--map-current-user", "--keep-caps", "-m", "sh", "-c", sh, "sh", *cmd], capture_output=True, text=True,
                              errors="replace", timeout=200, env=s.env)
    s = Sync(tmp_path, monkeypatch, "oneway", tool, files=files)
    r = on_full_disk("sh", "-c", 'F=$(mktemp) && ! echo x > "$F"')
    if r.returncode != 0:
        pytest.skip("no disk of its own for a test here")
    assert s.run() == 0, s.out
    there = sorted(p.name for p in s.b.rglob("f*"))
    assert len(there) == files
    for p in s.a.rglob("f*"):
        p.unlink()
    r = on_full_disk("bash", str(s.script))
    assert r.returncode != 0, r.stdout + r.stderr
    assert sorted(p.name for p in s.b.rglob("f*") if ".backupmanager-kept" not in str(p)) == there, r.stdout + r.stderr
    assert "no space left" in s.log(), s.log()[-1500:]
    # with room again: held, as an emptied folder always is
    assert s.run() != 0 and "has no files left" in s.log()
    assert sorted(p.name for p in s.b.rglob("f*") if ".backupmanager-kept" not in str(p)) == there


@pytest.mark.parametrize("many", [False, True])
def test_a_realtime_sync_goes_on_once_the_drive_is_back(tmp_path, monkeypatch, many):
    """A file saved while the copy's drive was away was tried ten times, then forgotten until some other file changed."""
    if not shutil.which("inotifywait") or not shutil.which("rclone"):
        pytest.skip("needs inotifywait and rclone")
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a, **k: (True, ""))
    a, b, c = tmp_path / "a", tmp_path / "b", tmp_path / "c"
    for d in (a, b, c):
        d.mkdir()
        assert BM.ensure_sync_marker(str(d))[0]
    (a / "one").write_text("1")
    job = {"id": f"rtback{int(many)}", "label": "rtback", "source": str(a), "dest": str(b), "mode": "oneway", "trigger": "realtime",
           "tool": "rclone", "settle_seconds": "1", "max_wait_seconds": "5"}
    if many:
        BM.set_sync_dests(job, [str(b), str(c)])
    assert BM.apply_sync_job({"syncs": [job], "restic_jobs": [], "backup_jobs": [], "backrest_jobs": []}, job)[0]

    def until(what, secs):
        end = time.time() + secs
        while time.time() < end and not what():
            time.sleep(0.2)
        return what()

    def log():
        return "".join(p.read_text(errors="replace") for p in Path(BM.sync_run_dirs(job)["log"]).glob("sync-*.log"))[start:]
    start = 0
    start = len(log())
    p = subprocess.Popen(["bash", job["script_path"], "--watch"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         env={**os.environ, "BM_RETRY_SECS": "0.1", "BM_LOOK_SECS": "1"}, start_new_session=True)
    try:
        assert until(lambda: (b / "one").exists() and "Finished syncing" in log(), 60)
        time.sleep(2)
        b.rename(tmp_path / "b.disk")
        b.mkdir()
        (a / "two").write_text("2")
        assert until(lambda: log().count("SKIPPED") >= 11, 120), log()[-2000:]      # (the first one and ten tries)
        time.sleep(3)
        said = log().count("SKIPPED")
        time.sleep(5)
        assert log().count("SKIPPED") == said, "looking for the drive runs nothing and says nothing"
        if many:                                             # (the other place isn't held up by it)
            (a / "three").write_text("3")
            assert until(lambda: (c / "three").exists(), 60)
        b.rmdir()
        (tmp_path / "b.disk").rename(b)
        assert until(lambda: (b / "two").exists(), 60), log()[-2000:]
        assert not many or until(lambda: (b / "three").exists(), 60)
    finally:
        os.killpg(p.pid, 15)
        p.wait(30)


@pytest.mark.parametrize("mode", ["oneway", "copy", "bisync"])
def test_an_old_version_stays_until_the_new_one_is_there(tmp_path, monkeypatch, mode):
    """rclone moves the old version to the kept folder first: one file it couldn't read was then in the copy no more, at every run."""
    if mode == "bisync":
        _two_way()
    s = Sync(tmp_path, monkeypatch, mode, files=40)
    assert s.run() == 0, s.log()[-2000:]
    time.sleep(1.1)
    bad, good, gone = "d3/f0003", "d4/f0004", "d5/f0005"
    for n in (bad, good):
        (s.a / n).write_text("a newer, longer version")
    (s.a / gone).unlink()
    (s.a / bad).chmod(0)
    for _ in range(2):
        assert s.run() != 0
        assert (s.b / bad).read_text() == "good 3", s.log()[-3000:]
        assert (s.b / good).read_text().startswith(("a newer", "good 4"))
    assert "the earlier one was put back" in s.log()
    (s.a / bad).chmod(0o644)
    s.run()
    assert s.run() == 0, s.log()[-3000:]
    assert (s.b / bad).read_text() == (s.b / good).read_text() == "a newer, longer version"
    assert mode != "oneway" or not (s.b / gone).exists()


def test_a_source_pulled_half_way_leaves_the_copy_whole(tmp_path, monkeypatch):
    s = Sync(tmp_path, monkeypatch, "oneway", files=40)
    s.big(s.a)
    assert s.run() == 0, s.log()[-2000:]
    had = set(tree(s.b))
    s.big(s.a, b"newr")
    assert s.run_and_pull(s.a, lambda: any(s.b.glob(".backupmanager-kept/*/d*/big"))) != 0
    assert set(tree(s.b)) == had, s.log()[-3000:]
    s.back(s.a)
    assert s.run() == 0 and tree(s.a) == tree(s.b)


def test_a_put_back_version_somebody_changed_is_still_asked_about(tmp_path, monkeypatch):
    """Put back and then edited: an edit on both sides. Never settled by itself."""
    _two_way()
    s = Sync(tmp_path, monkeypatch, "bisync", files=40)
    assert s.run() == 0
    time.sleep(1.1)
    (s.a / "d3/f0003").write_text("a newer, longer version")
    (s.a / "d3/f0003").chmod(0)
    assert s.run() != 0 and (s.b / "d3/f0003").read_text() == "good 3"
    (s.b / "d3/f0003").write_text("my own edit of it")
    (s.a / "d3/f0003").chmod(0o644)
    for _ in range(2):
        s.run()
    both = [f.read_text() for d in (s.a, s.b) for f in d.rglob("f0003*") if f.is_file()]
    assert "my own edit of it" in both and "a newer, longer version" in both, (both, s.log()[-2500:])


@pytest.mark.parametrize("then", ["right drive", "bring back", "approve"])
def test_an_older_clone_of_the_drive_is_asked_about(tmp_path, monkeypatch, then):
    """Same .sync, older files: 10 new files were deleted on the side that stayed, 8 newer versions replaced, "ok"."""
    _two_way()
    s = Sync(tmp_path, monkeypatch, "bisync", files=60)
    assert s.run() == 0
    clone = tmp_path / "clone"
    shutil.copytree(s.b, clone, copy_function=shutil.copy2)
    time.sleep(2.1)
    for i in range(8):
        (s.a / f"d{i}" / f"f{i:04}").write_text(f"newer {i}")
    for i in range(10):
        (s.a / f"d{i}" / f"new{i}").write_text("new")
    assert s.run() == 0, s.log()[-2000:]
    newest = tree(s.a)
    s.b.rename(tmp_path / "real")
    clone.rename(s.b)
    assert s.run() == 7 and tree(s.a) == newest, s.log()[-3000:]
    h = BM.sync_hold(s.job)
    assert h["kind"] == "manychanged" and h["older"] == 8 and h["side"] == 2 and "looks like an older copy" in s.log()
    if then == "right drive":
        s.b.rename(clone)
        (tmp_path / "real").rename(s.b)
        assert s.run() == 0 and tree(s.a) == tree(s.b) == newest, s.log()[-3000:]
    elif then == "bring back":
        assert s.run("--bring-back", "2", "2026-12-17_100000", str(s.b)) == 0, s.log()[-3000:]
        assert tree(s.a) == tree(s.b) == newest
    else:
        assert s.run("--allow-deletes", "-1", str(s.b)) == 0, s.log()[-3000:]
        assert tree(s.a) == tree(s.b) and (s.a / "d0/f0000").read_text() == "good 0" and not (s.a / "d0/new0").exists()


def test_an_ordinary_old_file_or_two_isnt_asked_about(tmp_path, monkeypatch):
    """Two files put back, many edited, and a drive that keeps local time after the clocks changed: no question."""
    _two_way()
    s = Sync(tmp_path, monkeypatch, "bisync", files=60)
    assert s.run() == 0
    for i in range(2):
        p = s.b / f"d{i}" / f"f{i:04}"
        p.write_text("from before")
        os.utime(p, (1_600_000_000, 1_600_000_000))
    for i in range(3, 9):
        p = s.b / f"d{i}" / f"f{i:04}"
        os.utime(p, ns=(p.stat().st_atime_ns, p.stat().st_mtime_ns - 3600 * 10**9))
    assert s.run() == 0, s.log()[-3000:]
    assert (s.a / "d0/f0000").read_text() == "from before" and tree(s.a) == tree(s.b)
