"""No alerts set up: the question after a first sync (2026-12-17), and a sync's alert really reaching the desktop."""
import asyncio
import os
import re
import shutil
import subprocess

import pytest
from conftest import load_bm

BM = load_bm()


@pytest.fixture
def quiet(monkeypatch):
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a, **k: (True, ""))


@pytest.fixture(autouse=True)
def no_alerts_set_up():
    """Start clean: no alert address left by another test in this worker's home folder (one there means "alerts are set
    up": nothing is asked, and a run waits minutes on an address that's gone)."""
    kept = {}
    for f in (BM.NOTIFY_SECRETS, BM.DISCORD_CHANNELS_DIR):
        if f.exists():
            kept[f] = f.with_name(f.name + ".kept-by-test")
            f.rename(kept[f])
    try:
        yield
    finally:
        for f, k in kept.items():
            shutil.rmtree(f) if f.is_dir() else f.unlink(missing_ok=True)
            k.rename(f)


def _saved(app, label="docs", **more):
    job = {"id": f"who-{label}", "label": label, "source": "/a", "dest": "/b", "mode": "oneway", "trigger": "manual", **more}
    app._sync_saved(job, True, "saved", [], "", False, True)


def test_a_first_sync_asks_who_should_hear_about_it(quiet, monkeypatch):
    async def go():
        app = BM.BackupManagerApp()
        async with app.run_test(size=(140, 50)) as pilot:
            await pilot.pause(0.5)
            menus = []
            monkeypatch.setattr(app, "_menu_fns", lambda title, items: menus.append((title, items)))
            monkeypatch.setattr(app, "_job_markers", lambda *a, **k: None)
            monkeypatch.setattr(app, "_size_check", lambda *a, **k: None)
            monkeypatch.setattr(BM.shutil, "which", lambda n, *a, **k: f"/usr/bin/{n}")
            monkeypatch.setenv("DISPLAY", ":0")
            app.state["notify"] = {}
            _saved(app, "off", alert="off")                        # (alerts off for this one, on purpose)
            assert not menus
            _saved(app)
            title, items = menus.pop()
            assert "docs" in title and "stops to ask you something" in title
            assert "desktop" in items[0][0] and "recommended" in items[0][0] and "recommended" not in items[1][0]
            _saved(app, "second")
            assert not menus, "asked once"
            items[0][1]()
            assert app.state["notify"]["desktop"] is True
            app.state["notify"] = {"desktop": True}
            _saved(app, "third")
            assert not menus, "somebody hears about it already"
            # (check2-8: but not about THIS job - it sends to none of the other services, and to no Discord channel)
            app.state["notify"] = {"desktop": True}
            _saved(app, "quiet", alert_extras=False)
            assert menus and "quiet" in menus.pop()[0], "this job tells nobody: asked"
            # a server: no desktop to show anything on, or nothing to show it with
            for tool, screen in ((True, False), (False, True)):
                monkeypatch.setattr(BM.shutil, "which", lambda n, *a, t=tool, **k: f"/usr/bin/{n}" if t or n != "notify-send" else None)
                monkeypatch.setenv("DISPLAY", ":0") if screen else monkeypatch.delenv("DISPLAY", raising=False)
                monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
                app.state["notify"] = {}
                _saved(app, "server")
                items = menus.pop()[1]
                assert "phone" in items[0][0] and "recommended" in items[0][0] and "recommended" not in items[1][0]
                assert tool or "isn't installed" in items[1][0]
    asyncio.run(go())


def test_a_syncs_alert_reaches_the_desktop(tmp_path, quiet):
    if not shutil.which("rclone"):
        pytest.skip("needs rclone")
    a, b, bins = tmp_path / "a", tmp_path / "b", tmp_path / "bin"
    for d in (a, b, bins):
        d.mkdir()
    for d in (a, b):
        assert BM.ensure_sync_marker(str(d))[0]
    said = tmp_path / "said"
    (bins / "notify-send").write_text(f'#!/bin/bash\nprintf "%s|" "$DBUS_SESSION_BUS_ADDRESS" "$@" >> "{said}"\n')
    (bins / "notify-send").chmod(0o755)
    job = {"id": "who-desk", "label": "desk", "source": str(a), "dest": str(b), "mode": "oneway", "trigger": "manual", "tool": "rclone"}
    st = {"syncs": [job], "restic_jobs": [], "backup_jobs": [], "backrest_jobs": [], "notify": {"desktop": True}}
    before = BM.STATE_FILE.read_bytes() if BM.STATE_FILE.exists() else None
    try:
        BM.save_state(st)
        assert BM.apply_sync_job(st, job)[0]
        (b / ".sync").unlink()                                      # (the drive is gone)
        # (the script puts /usr/bin first: the stand-in goes in front of that, or a real message pops up on somebody's screen)
        s = BM.Path(job["script_path"])
        text, n = re.subn(r'(?m)^(\s*export PATH=")', lambda m: f"{m[1]}{bins}:", s.read_text())
        assert n, "the script's PATH line wasn't found: not run"
        s.write_text(text)
        env = {"HOME": os.environ["HOME"], "PATH": f"{bins}:/usr/bin:/bin"}      # (as from a timer: no desktop of its own)
        p = subprocess.Popen(["bash", job["script_path"]], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            out, err = p.communicate(timeout=120)
        except subprocess.TimeoutExpired:                           # (say what it was waiting on, then stop it)
            ps = subprocess.run(["ps", "-eo", "pid,ppid,etime,wchan:20,args"], capture_output=True, text=True).stdout
            p.kill()
            out, err = p.communicate()
            pytest.fail(f"the sync script didn't end in 120 s:\n{out}{err}\n{ps}")
        r = subprocess.CompletedProcess(p.args, p.returncode, out, err)
        assert r.returncode == 3, r.stdout + r.stderr
        text = said.read_text()
        assert "Sync Skipped" in text and "who-desk" in text, text
        bus = f"/run/user/{os.getuid()}/bus"                         # (behind the wall there's no desktop session to find)
        assert text.startswith(f"unix:path={bus}|" if os.path.exists(bus) else "|"), text
    finally:
        BM.STATE_FILE.write_bytes(before) if before is not None else BM.STATE_FILE.unlink(missing_ok=True)
