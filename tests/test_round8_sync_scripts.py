"""Round 8, the sync scripts: each generated script run for real (rclone, rsync) on throw-away folders."""
import os
import re
import shutil
import socket
import subprocess
import time
from datetime import date, timedelta
from pathlib import Path

import pytest
from conftest import load_bm

BM = load_bm()


def _rclone(major: int = 1, minor: int = 0) -> None:
    m = re.search(r"v(\d+)\.(\d+)", subprocess.run(["rclone", "version"], capture_output=True, text=True).stdout) if shutil.which("rclone") else None
    if not m or (int(m.group(1)), int(m.group(2))) < (major, minor):
        pytest.skip(f"needs rclone {major}.{minor}+")


@pytest.fixture()
def made(monkeypatch):
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a, **k: (True, ""))

    def make(jid: str, src, dst, **k) -> dict:
        for d in (str(src), str(dst)):
            if d.startswith("/"):
                Path(d).mkdir(parents=True, exist_ok=True)
            ok, err = BM.ensure_sync_marker(d)
            assert ok, err
        job = {"id": jid, "label": jid, "source": str(src), "dest": str(dst), "trigger": "manual", **k}
        ok, err = BM.apply_sync_job({"syncs": [job], "restic_jobs": [], "backup_jobs": [], "backrest_jobs": []}, job)
        assert ok, err
        return job
    return make


def _run(job: dict, *args: str, env: dict | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", job["script_path"], *args], capture_output=True, text=True, errors="replace",
                          timeout=250, env={**os.environ, **(env or {})})


def _log(job: dict) -> str:
    return "".join(p.read_text(errors="replace") for p in Path(BM.sync_run_dirs(job)["log"]).glob("sync-*.log"))


def _status(job: dict) -> list[str]:
    return (Path(BM.sync_run_dirs(job)["status"]) / f"{job['id']}.last").read_text().strip().split("|")


def test_every_file_changed_over_two_runs_is_held(tmp_path, made):
    """1: encrypted 8, then 22 of 30: more than the limit, and not held because it was ALL of them."""
    _rclone(1, 66)
    a, b = tmp_path / "a", tmp_path / "b"
    job = made("r8slow", a, b, mode="bisync")
    for i in range(30):
        (a / f"f{i}.txt").write_text(f"good {i}")
    assert _run(job).returncode == 0, _log(job)[-2000:]
    for part, want in ((range(8), 0), (range(8, 30), 7)):
        for i in part:
            (a / f"f{i}.txt").write_text(f"ENCRYPTED {i}")
        r = _run(job)
        assert r.returncode == want, (r.stderr, _log(job)[-2000:])
    assert (BM.sync_hold(job) or {}).get("kind") == "manychanged"
    assert sum("ENC" in p.read_text() for p in b.glob("f*.txt")) == 8       # (the other 22 are still good there)
    assert _run(job, "--allow-deletes", "0", str(b)).returncode == 0, _log(job)[-2000:]      # (approved: it goes across)
    assert sum("ENC" in p.read_text() for p in b.glob("f*.txt")) == 30
    for p in a.glob("f*.txt"):                                              # everything deleted: its own hold, as before
        p.unlink()
    # (held for your decision: 7, like every hold — x-updating-4: it ended 107, "failed, try again", and a real-time sync retried)
    r = _run(job)
    assert r.returncode == 7, (r.returncode, _log(job)[-1500:])
    assert (BM.sync_hold(job) or {}).get("kind") != "manychanged" and len(list(b.glob("f*.txt"))) == 30
    assert "everything in Path 1" in _log(job)


@pytest.fixture()
def s3(tmp_path, monkeypatch):
    """A storage that can copy but not move: rclone's own S3 server, on this computer only."""
    _rclone(1, 65)
    if subprocess.run(["rclone", "serve", "s3", "--help"], capture_output=True).returncode:
        pytest.skip("this rclone can't serve s3")
    root = tmp_path / "s3root"
    (root / "bkt").mkdir(parents=True)
    with socket.socket() as so:
        so.bind(("127.0.0.1", 0))
        port = so.getsockname()[1]
    conf = tmp_path / "rclone.conf"
    conf.write_text("[s]\ntype = s3\nprovider = Rclone\naccess_key_id = AK\nsecret_access_key = SK\n"
                    f"endpoint = http://127.0.0.1:{port}\n")
    monkeypatch.setenv("RCLONE_CONFIG", str(conf))
    monkeypatch.setattr(BM, "rclone_config_path", lambda: conf)
    srv = subprocess.Popen(["rclone", "serve", "s3", str(root), "--addr", f"127.0.0.1:{port}"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            with socket.socket() as so:
                if so.connect_ex(("127.0.0.1", port)) == 0:
                    break
            time.sleep(0.1)
        ft = subprocess.run(["rclone", "backend", "features", "s:"], capture_output=True, text=True).stdout
        if not re.search(r'"Move": *false', ft):
            pytest.skip("this rclone's S3 can move files")
        yield root / "bkt" / "x"
    finally:
        srv.terminate()
        srv.wait()


def test_replaced_files_dont_count_as_deletions_on_storage_that_cant_move(tmp_path, made, s3):
    """2: on S3 a kept file is a copy and a delete: 15 replaced files went over a limit of 10 deletions, and approved
    changes never got across. The script's own count still holds what is over the limit."""
    a = tmp_path / "a"
    a.mkdir()
    for i in range(40):
        (a / f"f{i}.txt").write_text(f"good {i}")
    job = made("r8s3", a, "s:bkt/x", mode="oneway", max_delete=10)
    assert _run(job).returncode == 0, _log(job)[-2000:]

    def there(word: str) -> int:
        return sum(word in p.read_text() for p in s3.glob("f*.txt"))
    for i in range(15):
        (a / f"f{i}.txt").write_text(f"edited {i}")
    r = _run(job)
    assert r.returncode == 0 and there("edited") == 15 and there("") == 40, (r.stderr, _log(job)[-3000:])
    assert _status(job)[1:3] == ["ok", "15"], _log(job)[-3000:]                 # (4: each file counted once, here too)
    for i in range(40):
        (a / f"f{i}.txt").write_text(f"changed again {i}")
    r = _run(job, "--allow-deletes", "none", "s:bkt/x", "40")
    assert r.returncode == 0 and there("again") == 40, (r.stderr, _log(job)[-3000:])
    for i in range(8):                                                          # (8 deletions: under the limit)
        (a / f"f{i}.txt").unlink()
    r = _run(job)
    assert r.returncode == 0 and there("") == 32 and _status(job)[2] == "8", (r.stderr, _log(job)[-3000:])
    for i in range(8, 20):                                                      # (12: over it, held, nothing deleted)
        (a / f"f{i}.txt").unlink()
    assert _run(job).returncode == 7 and there("") == 32
    r = _run(job, "--allow-deletes", "12", "s:bkt/x")
    assert r.returncode == 0 and there("") == 20, (r.stderr, _log(job)[-3000:])


# a disk with 1 GB of 1 TB free for as long as a kept folder from the year 2000 is in the sync's folders
_DF = '() {  if [ -n "$(find "$R8_ROOT" -name "2000-*" 2>/dev/null)" ]; then A=1000000000 P=100%; else A=600000000000 P=40%; fi; echo head; ' \
      'case "$*" in *pcent*) echo "$A $P";; *) echo "$A 1000000000000";; esac; }'


@pytest.mark.parametrize("mode,tool,low", [("oneway", "rclone", "room"), ("oneway", "rsync", "never"),
                                           ("copy", "rclone", "clear"), ("bisync", "rclone", "room")])
def test_old_kept_copies_go_before_a_run_is_given_up_for_lack_of_room(tmp_path, made, mode, tool, low):
    """3: the disk was almost full of the sync's own expired kept copies: skipped at every run, and never cleared."""
    if not shutil.which(tool):
        pytest.skip(f"{tool} isn't installed")
    if mode == "bisync":
        _rclone(1, 66)
    t = tmp_path / "t"
    a, b = t / "a", t / "b"
    job = made(f"r8room{mode}{tool}", a, b, mode=mode, tool=tool, keep_days=14, keep_low=low)
    (a / "one.txt").write_text("1")
    env = {"BASH_FUNC_df%%": _DF, "R8_ROOT": str(t)}
    assert _run(job, env=env).returncode == 0, _log(job)[-2000:]
    kept = t / ".backupmanager-kept" / "b" if mode == "bisync" else b / ".backupmanager-kept"
    recent = f"{date.today() - timedelta(days=3)}_010101"
    for n in ("2000-01-01_000000", recent):
        (kept / n).mkdir(parents=True)
    (kept / "2000-mine").mkdir()                                    # (not one of ours: stays, and the disk stays full)
    (a / "two.txt").write_text("2")
    r = _run(job, env=env)
    assert r.returncode == 14 and not (b / "two.txt").exists(), (r.stderr, _log(job)[-2000:])
    assert not (kept / "2000-01-01_000000").exists() and (kept / "2000-mine").exists()
    (kept / "2000-mine").rmdir()
    (kept / "2000-01-01_000000").mkdir()
    (kept / recent).mkdir(exist_ok=True)
    r = _run(job, env=env)
    assert r.returncode == 0 and (b / "two.txt").exists(), (r.stderr, _log(job)[-2000:])
    assert not (kept / "2000-01-01_000000").exists() and "made room" in _log(job)
    if low != "clear":
        assert (kept / recent).exists()


def test_kept_copies_stay_while_files_are_being_brought_back(tmp_path, made):
    """3: an unfinished bring-back on a full disk: nothing is cleared, the run is skipped as before."""
    _rclone(1, 66)
    t = tmp_path / "t"
    job = made("r8bring", t / "a", t / "b", mode="bisync", keep_days=14)
    env = {"BASH_FUNC_df%%": _DF, "R8_ROOT": str(t)}
    (t / "a" / "x").write_text("x")
    assert _run(job, env=env).returncode == 0, _log(job)[-2000:]
    old = t / ".backupmanager-kept" / "b" / "2000-01-01_000000"
    old.mkdir(parents=True)
    assert _run(job, "--bring-back", "1", "2026-01-01_000000", str(t / "b"), env=env).returncode == 14
    assert old.exists()


@pytest.mark.parametrize("mode", ["oneway", "bisync"])
def test_each_changed_file_is_counted_once(tmp_path, made, mode):
    """4: a deleted file was counted twice (moved aside, "Moved into backup dir"), a replaced one too."""
    _rclone(1, 66)
    a, b = tmp_path / "a", tmp_path / "b"
    job = made(f"r8count{mode}", a, b, mode=mode, keep_days=14)
    for i in range(40):
        (a / f"f{i}: Moved (x).txt").write_text("one")
    assert _run(job).returncode == 0, _log(job)[-2000:]
    assert _status(job)[1:3] == ["ok", "40"]
    for i in range(6):
        (a / f"f{i}: Moved (x).txt").write_text("two, longer")
    for i in range(6, 10):
        (a / f"f{i}: Moved (x).txt").unlink()
    assert _run(job).returncode == 0, _log(job)[-2000:]
    assert _status(job)[1:3] == ["ok", "10"], _log(job)[-3000:]


def test_the_success_message_names_each_file_once(tmp_path):
    """4: the message listed a deleted file as "[Moved]", twice, and left out big files (Multi-thread Copied)."""
    t = BM.render_sync_script({"syncs": []}, {"id": "m", "label": "m", "source": "/a", "dest": "/b", "mode": "oneway",
                                              "trigger": "manual"})
    i = t.index("bm_changed_files() {")
    fn = t[i:t.index("\nis_remote()", i)]
    lines = ["gone.txt: Moved (server-side)", "gone.txt: Moved into backup dir", "new: v2.txt: Moved (server-side)",
             "new: v2.txt: Copied (new)", "big.iso: Multi-thread Copied (new)", "s3.txt: Copied (server-side copy)",
             "s3.txt: Deleted", "s3.txt: Moved into backup dir", "plain.txt: Deleted",
             "old.txt: Moved (server-side) to: .backupmanager-kept/2026-01-01_000000-aaaaaa/old.txt"]
    log = tmp_path / "log"
    log.write_bytes(b"".join(b"2026/12/16 10:00:00 INFO  : " + x.encode() + b"\n" for x in lines) +
                    b"2026/12/16 10:00:00 INFO  : caf\xe9.txt: Copied (new)\n")
    r = subprocess.run(["bash", "-c", "bm_gate() { :; }; send_extras() { printf '%s\\n' \"$4$3\"; }; JOB_ID=m\n" + fn +
                        f'\nsend_discord_success /a /b oneway "{log}"'], capture_output=True, timeout=30)
    out = r.stdout.decode("utf-8", "surrogateescape").splitlines()
    assert out == ["6 file(s) changed:", "• [Deleted] gone.txt", "• [Copied] new: v2.txt", "• [Copied] big.iso",
                   "• [Deleted] s3.txt", "• [Deleted] plain.txt", "• [Copied] caf\udce9.txt"], r


def test_a_deletion_you_applied_doesnt_hold_the_files_you_add_later(tmp_path, made):
    """1, the other way round: everything deleted, applied on the other side too (both empty) - new files then just go
    across. The day's list still named the old ones: "30 of 30 changed or deleted", held."""
    _rclone(1, 66)
    a, b = tmp_path / "a", tmp_path / "b"
    job = made("r8applied", a, b, mode="bisync")
    for i in range(30):
        (a / f"f{i}.txt").write_text(f"good {i}")
    assert _run(job).returncode == 0, _log(job)[-2000:]
    for p in a.glob("f*.txt"):
        p.unlink()
    assert _run(job).returncode != 0
    aside = b / ".backupmanager-kept" / f"deleted-{date.today()}_010101"      # (what the app does when you say "delete them")
    aside.mkdir(parents=True)
    for p in b.glob("f*.txt"):
        p.rename(aside / p.name)
    assert _run(job).returncode == 0, _log(job)[-2000:]
    (a / "new.txt").write_text("new")
    r = _run(job)
    assert r.returncode == 0 and (b / "new.txt").exists(), (r.stderr, _log(job)[-2000:])


def test_rclones_own_stop_isnt_taken_for_a_hold(tmp_path, made):
    """2: rclone's own exit 7 (a critical stop) read as "held for you to decide": a real-time sync never tried it again.
    In a mirror, and while files are being brought back (a stand-in rclone that stops like that)."""
    _rclone(1, 66)
    real = shutil.which("rclone")
    fake = tmp_path / "bin" / "rclone"
    fake.parent.mkdir()
    fake.write_text(f'#!/bin/bash\n[[ "$1" == sync && " $* " != *" --dry-run "* ]] && exit 7\nexec {real} "$@"\n')
    fake.chmod(0o755)
    for mode, args in (("oneway", ()), ("bisync", ("--bring-back", "1", "2026-01-01_000000", str(tmp_path / "b-bisync")))):
        a, b = tmp_path / f"a-{mode}", tmp_path / f"b-{mode}"
        job = made(f"r8seven{mode}", a, b, mode=mode)
        (a / "x.txt").write_text("x")
        assert _run(job).returncode == 0, _log(job)[-2000:]
        text = Path(job["script_path"]).read_text()
        Path(job["script_path"]).write_text(re.sub(r"^(ALLOW_DELETES=0 )", f"rclone() {{ '{fake}' \"$@\"; }}\n\\1", text, count=1, flags=re.M))
        (a / "y.txt").write_text("y")
        assert _run(job, *args).returncode == 107, (mode, _log(job)[-2000:])
        assert BM.sync_hold(job) is None
