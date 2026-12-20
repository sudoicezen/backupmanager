"""Road map no. 15: "copied" means arrived, also through a cloud mount. A job that writes into an rclone mount (with its cache)
was done in a moment while the files were only in the cache on this computer, still uploading. Proven 2026-12-18: rsync into
a slow mount said done in 0.07 s with nothing on the other side. These run real rclone mounts (FUSE) with a speed limit."""
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from conftest import load_bm
from test_round9_sync_run import _two_way

BM = load_bm()


def _fuse_ok() -> bool:
    return bool(shutil.which("rclone") and shutil.which("fusermount3") and os.access("/dev/fuse", os.R_OK | os.W_OK))


pytestmark = pytest.mark.skipif(not _fuse_ok(), reason="needs rclone and FUSE")


@pytest.fixture()
def slow_mount(tmp_path):
    """A 'cloud' (a local folder behind an alias), mounted the way the app mounts a remote — full cache — but slow."""
    cloud, mnt, cache = tmp_path / "cloud", tmp_path / "my cloud", tmp_path / "cache"
    for d in (cloud, mnt, cache):
        d.mkdir()
    conf = tmp_path / "rclone.conf"
    conf.write_text(f"[slow]\ntype = alias\nremote = {cloud}\n")
    log = tmp_path / "mount.log"
    subprocess.run(["rclone", "mount", "slow:", str(mnt), "--vfs-cache-mode", "full", "--cache-dir", str(cache),
                    "--bwlimit", "60k", "--daemon", "--log-file", str(log)],
                   env={**os.environ, "RCLONE_CONFIG": str(conf)}, check=True, timeout=60)
    for _ in range(50):
        if subprocess.run(["findmnt", "-n", str(mnt)], capture_output=True).returncode == 0:
            break
        time.sleep(0.1)
    yield mnt, cloud
    subprocess.run(["fusermount3", "-uz", str(mnt)], capture_output=True)


def _bash(script: str, *args: str, secs: int) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", "-c", BM.FLUSH_BASH + script, "bash", *args], capture_output=True, text=True, timeout=300,
                          env={**os.environ, "BM_UPLOAD_SECS": str(secs)})


def test_the_flush_step_waits_for_a_cloud_mount_and_says_what_is_still_uploading(slow_mount, tmp_path):
    mnt, cloud = slow_mount
    data = os.urandom(400_000)
    (mnt / "photo.jpg").write_bytes(data)
    say = 'echo "left=$(bm_rclone_left "$1")"; bm_flush "$1"; echo "rc=$? up=${BM_UPLOADING:-}"'
    r = _bash(say, str(mnt), secs=1)
    assert "left=1" in r.stdout and "rc=0" in r.stdout, r.stdout + r.stderr
    assert "1 file(s) written to" in r.stdout and "NOT on the other side yet" in r.stdout, r.stdout
    # given the time, it waits until it's there — and then says nothing
    r = _bash(say, str(mnt), secs=200)
    assert "rc=0 up=" in r.stdout and r.stdout.rstrip().endswith("up="), r.stdout
    assert (cloud / "photo.jpg").read_bytes() == data


def test_a_folder_that_isnt_our_rclone_mount_is_never_guessed(tmp_path):
    plain = tmp_path / "plain"
    plain.mkdir()
    r = _bash('echo "left=$(bm_rclone_left "$1")"', str(plain), secs=1)
    assert "left=?" in r.stdout, r.stdout


def test_a_restic_backup_into_a_cloud_mount_is_not_a_plain_success_while_it_uploads(slow_mount, tmp_path, monkeypatch):
    if not shutil.which("restic"):
        pytest.skip("restic isn't installed")
    mnt, _cloud = slow_mount
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a, **k: (True, ""))
    monkeypatch.setenv("BM_UPLOAD_SECS", "1")
    src = tmp_path / "data"
    src.mkdir()
    (src / "big.bin").write_bytes(os.urandom(600_000))
    assert BM.ensure_sync_marker(str(src))[0]
    pw = tmp_path / "pw"
    pw.write_text("test-password\n")
    pw.chmod(0o600)
    job = {"name": "upl", "source": str(src), "sources": [str(src)], "password_file": str(pw), "repo": str(mnt / "repo"),
           "keep_daily": 7, "keep_weekly": 4, "keep_monthly": 6, "schedule": "daily"}
    st = {"restic_jobs": [job], "backup_jobs": [], "backrest_jobs": [], "syncs": []}
    ok, msg = BM.generate_restic_backup_files(job, st)
    assert ok, msg
    r = subprocess.run(["bash", str(BM.SCRIPTS_DIR / "restic-backup-upl.sh")], capture_output=True, text=True, timeout=600,
                       env={**os.environ})
    out = r.stdout + r.stderr
    assert r.returncode == 0, out[-3000:]
    assert "still uploading" in out and "Completed Restic backup 'upl' with warnings" in out, out[-3000:]


def test_a_sync_into_a_cloud_mount_says_it_is_still_uploading(slow_mount, tmp_path, monkeypatch):
    mnt, cloud = slow_mount
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a, **k: (True, ""))
    monkeypatch.setenv("BM_UPLOAD_SECS", "1")
    src, dest = tmp_path / "src", mnt / "copy"
    src.mkdir()
    dest.mkdir()
    for d in (src, dest):
        assert BM.ensure_sync_marker(str(d))[0]
    (src / "big.bin").write_bytes(os.urandom(600_000))
    job = {"id": "upl", "label": "upl", "source": str(src), "dest": str(dest), "mode": "oneway", "trigger": "manual",
           "tool": "rclone"}
    st = {"syncs": [job], "restic_jobs": [], "backup_jobs": [], "backrest_jobs": []}
    ok, msg = BM.apply_sync_job(st, job)
    assert ok, msg
    r = subprocess.run(["bash", job["script_path"]], capture_output=True, text=True, timeout=600, env={**os.environ})
    assert r.returncode == 0, (r.stdout + r.stderr)[-3000:]
    logs = "".join(p.read_text(errors="replace") for p in Path(os.environ["HOME"]).rglob("sync-*.log"))
    assert re.search(r"WARNING: \d+ file\(s\) written to .*still uploading", logs), logs[-3000:]


@pytest.fixture()
def seconds_mount(tmp_path):
    """A cloud that keeps file times in whole seconds (WebDAV, as Nextcloud's), mounted."""
    import socket
    cloud, mnt = tmp_path / "cloud", tmp_path / "mnt"
    for d in (cloud, mnt):
        d.mkdir()
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    conf = tmp_path / "dav.conf"
    conf.write_text(f"[dav]\ntype = webdav\nurl = http://127.0.0.1:{port}\nvendor = rclone\n")
    env = {**os.environ, "RCLONE_CONFIG": str(conf)}
    srv = subprocess.Popen(["rclone", "serve", "webdav", str(cloud), "--addr", f"127.0.0.1:{port}"], env=env,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1)
    # (never --vfs-write-back 0s: rclone 1.76 then loses the renaming of a file it's uploading, and it keeps its .partial name)
    subprocess.run(["rclone", "mount", "dav:", str(mnt), "--vfs-cache-mode", "writes", "--cache-dir", str(tmp_path / "cache"),
                    "--dir-cache-time", "1s", "--vfs-write-back", "1s", "--daemon"], env=env, check=True, timeout=60)
    for _ in range(50):
        if subprocess.run(["findmnt", "-n", str(mnt)], capture_output=True).returncode == 0:
            break
        time.sleep(0.1)
    yield mnt
    subprocess.run(["fusermount3", "-uz", str(mnt)], capture_output=True)
    srv.terminate()
    srv.wait(20)


def test_a_two_way_sync_with_a_mounted_cloud_is_no_ransomware(seconds_mount, tmp_path, monkeypatch):
    """Torture test 2026-12-19: the mount showed exact times first and whole seconds later, so at the second run every file
    "had changed", and the sync stopped for good. A file really changed, or deleted, still goes across."""
    _two_way()
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a, **k: (True, ""))
    a, b = tmp_path / "a", seconds_mount / "b"
    for d in (a, b):
        d.mkdir()
        assert BM.ensure_sync_marker(str(d))[0]
    for i in range(12):
        (a / f"f{i:02}").write_bytes(os.urandom(2000))
        os.utime(a / f"f{i:02}", ns=(10**18 + i * 10**9 + 654_321_987,) * 2)
    job = {"id": "mntway", "label": "mntway", "source": str(a), "dest": str(b), "mode": "bisync", "trigger": "manual", "tool": "rclone"}
    ok, msg = BM.apply_sync_job({"syncs": [job], "restic_jobs": [], "backup_jobs": [], "backrest_jobs": []}, job)
    assert ok, msg
    run = lambda: subprocess.run(["bash", job["script_path"]], capture_output=True, text=True, timeout=300, env={**os.environ})  # noqa: E731
    r = run()
    assert r.returncode == 0, (r.stdout + r.stderr)[-2000:]
    time.sleep(5)
    r = run()
    assert r.returncode == 0, (r.stdout + r.stderr)[-2000:]
    (a / "f00").write_bytes(b"changed here")
    (b / "f01").write_bytes(b"changed there")
    (a / "f02").unlink()
    time.sleep(3)
    r = run()
    assert r.returncode == 0, (r.stdout + r.stderr)[-2000:]
    time.sleep(3)
    assert (b / "f00").read_bytes() == b"changed here" and (a / "f01").read_bytes() == b"changed there" and not (b / "f02").exists()
    assert len(list(b.glob("f??"))) == 11
