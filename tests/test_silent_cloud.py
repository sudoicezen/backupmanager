"""A cloud that takes the connection and then says nothing (torture test 2026-12-19: a two-way sync needed two hours to give up)."""
import os
import signal
import time

from test_half_sent_files import dav  # noqa: F401 — the fixture


def _timed(dav, monkeypatch):  # noqa: F811
    monkeypatch.setenv("BM_SMALL_WAIT", "2s")
    t = time.time()
    rc = dav.run()
    return rc, time.time() - t


def test_a_silent_cloud_is_given_up_on_soon(dav, monkeypatch):  # noqa: F811
    assert dav.run() == 0, dav.out[-2000:]
    (dav.a / "new").write_text("new")
    os.kill(dav.srv.pid, signal.SIGSTOP)
    try:
        rc, took = _timed(dav, monkeypatch)
    finally:
        os.kill(dav.srv.pid, signal.SIGCONT)
    assert rc != 0 and took < 40, (rc, took, dav.out[-2000:])
    assert "couldn't check its .sync marker" in dav.out, dav.out[-2000:]
    assert dav.run() == 0 and (dav.b / "new").read_text() == "new", dav.out[-2000:]


def test_a_cloud_that_goes_silent_at_the_lock_is_an_error_not_another_computer(dav, monkeypatch):  # noqa: F811
    from pathlib import Path

    from test_round9_sync_run import _stand_in
    assert dav.run() == 0, dav.out[-2000:]
    # (silent from the first look at the lock on)
    _stand_in(dav.tmp, Path(dav.job["script_path"]), "rclone", f'[[ "$*" == *sync.lock* && -e "{dav.tmp}/hush" ]] && kill -STOP {dav.srv.pid}')
    (dav.tmp / "hush").write_text("")
    try:
        rc, took = _timed(dav, monkeypatch)
    finally:
        (dav.tmp / "hush").unlink()
        os.kill(dav.srv.pid, signal.SIGCONT)
    log = "".join(p.read_text(errors="replace") for p in Path(os.environ["HOME"]).rglob("sync-*.log"))
    assert rc not in (0, 12, 112) and took < 90, (rc, took, dav.out[-2000:])
    assert "stopped answering" in log and "another computer" not in dav.out, log[-2000:]
    assert dav.run() == 0, dav.out[-2000:]


def test_no_alert_address_is_left_for_the_next_test():
    """(run after the two above, or alone) curl asks nobody but this computer, and tests/conftest.py removes what a test saved."""
    import subprocess

    from conftest import load_bm
    bm = load_bm()
    r = subprocess.run(["curl", "-s", "https://example.invalid/x"], capture_output=True, text=True)
    assert r.returncode == 6 and "disabled in tests" in r.stderr, r
    assert subprocess.run(["curl", "--version"], capture_output=True).returncode == 0
    assert not bm.DEFAULT_CHANNEL_FILE.exists() or not bm.DEFAULT_CHANNEL_FILE.read_text().strip()
