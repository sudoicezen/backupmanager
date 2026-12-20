"""The second check of 2026-12-17's fixes (a reviewer who hadn't seen them): what it found, each proven here."""
import os
import shutil
import time

import pytest

from conftest import load_bm
from test_round8_restore_kit import _helper

BM = load_bm()


def test_the_kits_copy_back_puts_an_old_version_back_when_the_new_one_cant_arrive(tmp_path):
    """check2-1: rclone moves the old version aside before the new one has arrived. The kit's copy back, cut short, left a
    file in neither place, and the mirror, turned on again, would have deleted it on the other side too."""
    if not shutil.which("rclone"):
        pytest.skip("needs rclone")
    if os.geteuid() == 0:
        pytest.skip("root reads a file with no permissions")
    src, dst = tmp_path / "docs", tmp_path / "stick"
    for d in (src, dst):
        d.mkdir()
        for f in ("bad.txt", "good.txt"):
            (d / f).write_text("old " + f)
    for f in ("bad.txt", "good.txt"):
        (dst / f).write_text("newer " + f)
        os.utime(dst / f, (time.time() + 100,) * 2)
    (dst / "missing.txt").write_text("only on the stick")       # (something is missing: the kit brings files back)
    (dst / "bad.txt").chmod(0)                                # (the new version can't be read: it never arrives)
    D = _helper(tmp_path, {"syncs": [{"id": "s", "source": str(src), "dest": str(dst), "mode": "oneway", "trigger": "manual",
                                      "tool": "rclone"}]})
    try:
        assert D("check", "sync:s")[0] == "part"
        D("bring", "sync:s", ok=False)
        assert (src / "bad.txt").read_text() == "old bad.txt", "the old version is back where it was"
        assert (src / "good.txt").read_text() == "newer good.txt" and (src / "missing.txt").exists()
        left = src / ".backupmanager-kept/replaced-S/bad.txt"      # (rclone 1.60 can only copy it back: the kept one stays as well)
        assert not left.exists() or left.read_text() == "old bad.txt"
    finally:
        (dst / "bad.txt").chmod(0o644)



def test_tidying_old_login_files_never_sends_a_new_one_to_disk(tmp_path, monkeypatch):
    """check2-10: an error while removing an old login file in memory (another command removed it first) skipped that place, and
    the login went to the settings folder on disk instead."""
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    shm = BM.Path("/dev/shm") / f"backupmanager-{os.getuid()}"
    if not BM.Path("/dev/shm").is_dir():
        pytest.skip("no /dev/shm here")
    real_stat = BM.Path.stat

    def stat(p, *a, **k):        # (an old file that's gone by the time it's looked at)
        if p.name.endswith(".env") and p.parent.name == "backupmanager-env" and "old-" in p.name:
            raise FileNotFoundError(p)
        return real_stat(p, *a, **k)
    (shm / "backupmanager-env").mkdir(parents=True, exist_ok=True)
    old = shm / "backupmanager-env" / f"old-{os.getpid()}.env"
    old.write_text("")
    monkeypatch.setattr(BM.Path, "stat", stat)
    f = ""
    try:
        f = BM._private_env_file({"X": "SEK" + str(os.getpid())})
        assert f.startswith(str(shm)), f
    finally:
        monkeypatch.undo()
        old.unlink(missing_ok=True)
        if f:
            BM.Path(f).unlink(missing_ok=True)


def test_a_two_way_run_reads_each_side_once_for_its_checks(tmp_path, monkeypatch):
    """check2-5: the "older copy" check and the "many changed" check each listed a side in full: a big folder was read twice a run."""
    from test_round9_sync_run import Sync, _stand_in, _two_way
    _two_way()
    s = Sync(tmp_path, monkeypatch, "bisync", files=20)
    for _ in range(2):
        assert s.run() == 0, s.out + s.log()[-1500:]          # (now both checks have their lists to compare with)
    calls = tmp_path / "lsf.log"
    _stand_in(tmp_path, s.script, "rclone", f'[[ "$1" == lsf && " $* " == *" --format pst "* ]] && echo "${{@: -1}}" >> {calls}; '
              f'for a in "$@"; do [[ "$a" == /* ]] && [[ "$1" == lsf ]] && echo "$a" >> {calls}.paths; done')
    assert s.run() == 0, s.out + s.log()[-1500:]
    paths = (tmp_path / "lsf.log.paths").read_text().split() if (tmp_path / "lsf.log.paths").exists() else []
    for side in (s.a, s.b):
        assert paths.count(str(side)) <= 1, paths


@pytest.mark.parametrize("note", [True, False])
def test_files_put_back_by_the_apps_own_restore_arent_an_older_drive(tmp_path, monkeypatch, note):
    """check2-2: a restore puts files back with the dates they had then. A two-way sync's next run took that for an older clone
    of the drive and stopped to ask. The app's own restore now leaves a note beside the sync; without one, it still asks."""
    from test_round9_sync_run import Sync, _two_way
    _two_way()
    s = Sync(tmp_path, monkeypatch, "bisync", files=60)
    assert s.run() == 0
    then = tmp_path / "then"
    shutil.copytree(s.b, then, copy_function=shutil.copy2)
    time.sleep(2.1)
    for i in range(8):
        (s.a / f"d{i}" / f"f{i:04}").write_text(f"newer {i}")
    assert s.run() == 0, s.log()[-2000:]
    for i in range(8):                                         # (put back from a backup made before: the dates of then)
        shutil.copy2(then / f"d{i}" / f"f{i:04}", s.b / f"d{i}" / f"f{i:04}")
    if note:
        monkeypatch.setattr(BM, "load_state", lambda: {"syncs": [s.job]})
        BM.restore_note(["restic", "restore", "x", str(tmp_path)], [str(s.b)], True)
    rc = s.run()
    if note:
        assert rc == 0 and "put back by a restore" in s.log(), s.log()[-2500:]
        assert (s.b / "d1/f0001").read_text() == (s.a / "d1/f0001").read_text() == (then / "d1/f0001").read_text(), "what was put back wins: on both sides"
        assert not list(BM.sync_status_files(s.job, "restored")), "the note is for one run only"
    else:
        assert rc == 7 and "looks like an older copy" in s.log(), s.log()[-2500:]


def test_desktop_alerts_nothing_can_show_are_said(monkeypatch):
    """check2-7: on a server (or without notify-send), picking 🖥 desktop alerts counted as "alerts are set up", and a held sync
    told nobody. The Doctor now says so - only when the desktop is the only way alerts go."""
    monkeypatch.setattr(BM, "notify_secrets", lambda: {})
    st = {"notify": {"desktop": True}}
    monkeypatch.setattr(BM.shutil, "which", lambda n, *a, **k: None if n == "notify-send" else f"/usr/bin/{n}")
    rows = [r for r in BM.doctor_checks(st) if r["job"] == "Alerts" and "desktop" in r["problem"]]
    assert rows and "notify-send isn't installed" in rows[0]["problem"]
    st2 = {"notify": {"desktop": True, "ntfy_url": "https://ntfy.example.invalid/x"}}
    assert not [r for r in BM.doctor_checks(st2) if r["job"] == "Alerts" and "desktop only" in r["problem"]], "another way: fine"
    monkeypatch.setattr(BM.shutil, "which", lambda n, *a, **k: f"/usr/bin/{n}")
    monkeypatch.setattr(BM.Path, "glob", lambda self, pat: iter(()) if "sessions" in str(self) else iter(()))
    assert "has no desktop" in BM.desktop_alerts_unseen(st)


@pytest.mark.parametrize("mode", ["oneway", "bisync"])
def test_a_sync_that_fails_every_run_leaves_no_clutter(tmp_path, monkeypatch, mode):
    """check2-9: each failed run left an empty dated kept folder, and the two-way note grew by a line a run."""
    from test_round9_sync_run import Sync, _two_way
    if mode == "bisync":
        _two_way()
    if os.geteuid() == 0:
        pytest.skip("root reads a file with no permissions")
    s = Sync(tmp_path, monkeypatch, mode, files=10)
    assert s.run() == 0, s.log()[-2000:]
    time.sleep(1.1)
    (s.a / "d3/f0003").write_text("a newer, longer version")
    (s.a / "d3/f0003").chmod(0)
    try:
        for _ in range(3):
            assert s.run() != 0
        empty = [d for d in s.b.rglob("*") if d.is_dir() and ".backupmanager-kept/" in str(d) and not any(d.iterdir())]   # (the kept folder itself may stay)
        assert not empty, empty
        notes = list(BM.Path(BM.sync_run_dirs(s.job)["bisync"]).glob("*.older.2")) if mode == "bisync" else []
        for n in notes:
            lines = n.read_text().splitlines()
            assert len(lines) == len(set(ln.split(" ", 2)[-1] for ln in lines)), lines
    finally:
        (s.a / "d3/f0003").chmod(0o644)


def test_two_way_a_deleted_file_after_failed_runs_comes_back_and_is_said(tmp_path, monkeypatch):
    """check2-4: after a failed two-way run rclone's saved state is often unusable, and the rebuild (--resync) deletes nothing - a file
    deleted since the last good run comes back on both sides, and the log says to delete it again (decided 2026-12-16, DECISIONS).
    Putting old versions back after a failed run adds nothing to that: the file that couldn't be read keeps its old version till then."""
    from test_round9_sync_run import Sync, _two_way
    _two_way()
    if os.geteuid() == 0:
        pytest.skip("root reads a file with no permissions")
    s = Sync(tmp_path, monkeypatch, "bisync", files=40)
    assert s.run() == 0, s.log()[-2000:]
    time.sleep(1.1)
    bad, gone = "d3/f0003", "d5/f0005"
    (s.a / bad).write_text("a newer, longer version")
    (s.a / gone).unlink()
    (s.a / bad).chmod(0)
    try:
        for _ in range(2):
            assert s.run() != 0
            assert (s.b / bad).read_text() == "good 3", s.log()[-2000:]
    finally:
        (s.a / bad).chmod(0o644)
    for _ in range(2):
        s.run()
    assert s.run() == 0, s.log()[-2500:]
    assert (s.a / gone).exists() and (s.b / gone).exists() and "delete them again" in s.log(), s.log()[-2500:]
    assert (s.b / bad).read_text() == "a newer, longer version"
