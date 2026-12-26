"""Round 8, area "actions-merge": row menus, find a file, merge, rename, the settings page (each fails without its fix)."""
import errno
import os
import shlex
import shutil
import stat
import subprocess
import sys
import textwrap
import threading
import time
import types
from pathlib import Path

import pytest

from conftest import load_bm

BM = load_bm()


async def _ready(app, pilot):
    await pilot.pause(0.5)
    await _close(app, pilot)
    BM.HIDDEN_VIEWS.clear()


async def _close(app, pilot):
    while len(app.screen_stack) > 1:
        app.pop_screen()
        await pilot.pause(0.05)


async def _until(pilot, cond, secs=15.0):
    end = time.time() + secs
    while time.time() < end:
        if cond():
            return True
        await pilot.pause(0.05)
    return bool(cond())


def _rj(name, tmp, **k):
    return {"name": name, "source": str(tmp), "sources": [str(tmp)], "repo": f"{tmp}/r-{name}", "password_file": "/x",
            "schedule": "manual", "timer_enabled": True, **k}


# ----- 1: the authorized_keys line -----
@pytest.mark.parametrize("repo,want", [
    ("ssh://u@host/./backups/repo", "backups/repo"), ("ssh://u@host:23/~/repo", "repo"), ("ssh://u@host/srv/repo", "/srv/repo"),
    ("u@host:/srv/repo", "/srv/repo"), ("u@host:~/repo", "repo"), ("u@host:backups/r", "backups/r"), ("ssh://u@host/~bob/r x", "~bob/'r x'"),
    ("ssh://u@[fe80::1]:22/srv/My Disk", "'/srv/My Disk'"), ("ssh://u@host/srv/it's", "'/srv/it'\"'\"'s'"), ("u@host:-x", "./-x")])
def test_borg_serve_path(repo, want):
    assert BM.BackupManagerApp._borg_serve_path(repo) == want


@pytest.mark.skipif(not shutil.which("borg"), reason="borg isn't installed")
@pytest.mark.parametrize("addr,where", [("ssh://u@host/./backups/repo", "backups/repo"), ("ssh://u@host/~/backups/repo", "backups/repo"),
                                        ("ssh://u@host@ABS@", "My Disk/it's"), ("u@host:~/repo2", "repo2")])
def test_borg_accepts_the_line(tmp_path, addr, where):
    """The printed line, as the server would run it, lets this repository through."""
    home = tmp_path / "home"
    (home / where).parent.mkdir(parents=True)
    addr = addr.replace("@ABS@", f"{home}/{where}")
    shown = []
    app = types.SimpleNamespace(_show_text=lambda t, x: shown.append(x), _borg_serve_path=BM.BackupManagerApp._borg_serve_path)
    BM.BackupManagerApp._borg_ssh_line(app, {"repo": addr})
    line = next(x for x in shown[0].splitlines() if x.startswith('command="'))
    cmd = line[len('command="'):line.index('",restrict')].replace('\\"', '"')     # (as sshd reads it)
    rsh = tmp_path / "rsh"
    rsh.write_text(f"#!/bin/sh\ncd {shlex.quote(str(home))} && exec sh -c {shlex.quote(cmd)}\n")
    rsh.chmod(0o755)
    env = {**os.environ, "HOME": str(home), "BORG_BASE_DIR": str(home), "BORG_RSH": str(rsh), "BORG_PASSPHRASE": "x"}
    p = subprocess.run(["borg", "init", "-e", "none", addr], env=env, capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    assert (home / where / "config").is_file()


# ----- 2 and 10: find a file -----
def test_find_a_file_asks_every_destination_and_names_what_it_leaves_out(tmp_path, monkeypatch):
    monkeypatch.setattr(BM.shutil, "which", lambda n, *a, **k: None if n == "kopia" else f"/usr/bin/{n}")
    job = {"engine": "borg", **_rj("docs", tmp_path), "extra_repos": [{"repo": "/second", "password_file": "/y", "tag": "old"}]}
    bad = {"engine": "tar", **_rj("broken", tmp_path)}
    app = BM.BackupManagerApp()
    app.state["restic_jobs"], app.state["backrest_jobs"] = [], []
    app.state["backup_jobs"] = [job, {"engine": "kopia", **_rj("pics", tmp_path)}, bad]
    real = app._engine_ctx

    def ctx(eng, j, i=1):
        if j is bad:
            raise OSError("no room")
        return real(eng, j, i)
    app._engine_ctx = ctx
    left = []
    got = app._ff_jobs("all", left)
    assert [(c["repo"], c["repo_index"], c["prefix"]) for c in got] == [(job["repo"], 1, "docs"), ("/second", 2, "old")]
    assert len(left) == 2 and "kopia isn't installed" in left[0] and "broken" in left[1] and "no room" in left[1]


async def test_find_a_file_refused_sudo_is_said(bm, monkeypatch):
    app = bm.BackupManagerApp()
    async with app.run_test(size=(140, 45)) as pilot:
        await _ready(app, pilot)
        app._switch_to_view("view-findfile")
        await pilot.pause(0.5)
        monkeypatch.setattr(app, "_ff_jobs", lambda which, left: [{"kind": "restic", "sudo": True, "label": "plan9", "name": "plan9"}])
        said, shown = [], []
        monkeypatch.setattr(app, "_ff_status", said.append)
        monkeypatch.setattr(app, "_show_text", lambda t, x: shown.append(x))
        app._ff_search_ask()
        await pilot.pause(0.3)
        app.screen.dismiss({"pat": "x", "icase": True, "which": "restic", "n": "3"})
        assert await _until(pilot, lambda: shown)
        assert "plan9" in shown[0] and "sudo" in shown[0]
        assert said[-1].startswith("⚠️ 1 place(s) couldn't be searched") and "fewer letters" not in said[-1]


async def test_find_a_file_old_search_never_replaces_the_new_one(bm, monkeypatch):
    app = bm.BackupManagerApp()
    async with app.run_test(size=(140, 45)) as pilot:
        await _ready(app, pilot)
        app._switch_to_view("view-findfile")
        await pilot.pause(0.5)
        gate, ended, cancels = threading.Event(), threading.Event(), {}

        def search(ctx, pat, icase, n, cancel=None, limit=2000):
            cancels[pat] = cancel
            if pat == "old":
                gate.wait(15)
                ended.set()
            return [{"snap": {"id": "1", "short_id": "1", "time": ""}, "path": f"/{pat}", "type": "file", "size": 1}], ""
        monkeypatch.setitem(type(app)._ff_jobs.__globals__, "search_backup", search)
        monkeypatch.setattr(app, "_ff_jobs", lambda which, left: [{"kind": "restic", "label": "j", "name": "j"}])
        for pat in ("old", "new"):
            app._ff_search_ask()
            await pilot.pause(0.3)
            app.screen.dismiss({"pat": pat, "icase": True, "which": "restic", "n": "3"})
            assert await _until(pilot, lambda: pat in cancels)
        assert await _until(pilot, lambda: [m["path"] for _c, m in app._ff_rows] == ["/new"])
        assert cancels["old"].is_set() and not cancels["new"].is_set()
        gate.set()
        assert await _until(pilot, ended.is_set)
        await pilot.pause(0.5)
        assert [m["path"] for _c, m in app._ff_rows] == ["/new"]


# ----- 3: Ctrl+C in the terminal -----
def test_ctrl_c_in_the_terminal_keeps_the_app(tmp_path):
    prog = tmp_path / "t.py"
    prog.write_text(textwrap.dedent(f"""
        import sys; sys.path.insert(0, {str(Path(__file__).parent)!r})
        import asyncio, builtins, contextlib, os, signal, subprocess, types
        import conftest
        BM = conftest.load_bm()
        import textual.app
        textual.app.App.suspend = contextlib.contextmanager(lambda self: (yield))     # (no real terminal here)
        App = BM.BackupManagerApp
        hit = lambda: os.kill(os.getpid(), signal.SIGINT)
        def ask(*a):
            hit()
            raise SystemExit("Ctrl+C at the prompt didn't count as Enter")
        builtins.input = ask
        ran = []
        real = subprocess.run
        def run(cmd, *a, **k):
            ran.append(cmd)
            hit()                                                  # the terminal gives Ctrl+C to the app ...
            return real(["sh", "-c", "kill -INT $$; sleep 5; exit 0"])     # ... and to the program, which has to stop
        async def go():
            app = App()
            before = signal.getsignal(signal.SIGINT)
            subprocess.run = run
            assert app._run_terminal_steps([["sleep", "5"]], "x") is False
            n = len(ran)
            BM._run_quiet = lambda cmd, **k: (0, "ext2/ext3")     # (what kind of drive it is: asked before the terminal has anything to stop)
            app._rsync_preview({{"id": "a", "source": "/s", "dest": "/d", "dests": ["/d", "/e"]}})
            assert len(ran) == n + 1, "it went on with the next destination"
            subprocess.run = real
            await asyncio.sleep(0.2)
            assert signal.getsignal(signal.SIGINT) is before
            print("still here")
        asyncio.run(go())
    """))
    p = subprocess.run([sys.executable, str(prog)], capture_output=True, text=True, timeout=120)
    assert p.returncode == 0 and "still here" in p.stdout, p.stdout[-800:] + p.stderr[-1500:]


# ----- 4: a save that ends while a window is open -----
async def test_excludes_go_into_the_job_as_it_is_now(bm, tmp_path, monkeypatch):
    app = bm.BackupManagerApp()
    async with app.run_test(size=(140, 45)) as pilot:
        await _ready(app, pilot)
        old, new = _rj("one", tmp_path), _rj("one", tmp_path, repo="/new-place")
        app.state["restic_jobs"] = [old]
        wrote, said = [], []
        monkeypatch.setattr(app, "_regenerate_job", lambda k, j: wrote.append(j) or (True, ""))
        monkeypatch.setattr(app, "_result", lambda t, ok, x: said.append((ok, x)))
        res = {"items": [{"pattern": "**/cache", "path": "/c", "why": "w", "size": 5, "done": True, "safe": True}], "overlaps": []}
        app._ex_review("restic", old, res)
        await pilot.pause(0.3)
        app.state["restic_jobs"] = [new]
        app.screen.dismiss(["0"])
        await pilot.pause(0.3)
        assert "**/cache" in new["excludes"] and wrote == [new] and wrote[0] is new
        res["items"] = [{"pattern": "x", "path": "/c", "why": "w", "size": 5, "done": True, "safe": True}]
        app._ex_review("restic", new, res)
        await pilot.pause(0.3)
        app.state["restic_jobs"] = []
        app.screen.dismiss(["0"])
        await pilot.pause(0.3)
        assert len(wrote) == 1 and said[-1][0] is False


async def test_hub_menu_acts_on_the_job_as_it_is_now(bm, tmp_path, monkeypatch):
    app = bm.BackupManagerApp()
    async with app.run_test(size=(140, 45)) as pilot:
        await _ready(app, pilot)
        old, new = _rj("one", tmp_path), _rj("one", tmp_path, repo="/new-place")
        app.state["restic_jobs"] = [old]
        app.hub_items = bm.hub_rows(app.state)
        got, said = [], []
        monkeypatch.setattr(app, "_table_row", lambda t, rows: rows[0])
        monkeypatch.setattr(app, "_rename_job", lambda k, j: got.append(j))
        monkeypatch.setattr(app, "_job_markers", lambda k, j: got.append(j))
        monkeypatch.setattr(app, "_result", lambda t, ok, x: said.append(ok))
        menu = {lbl: fn for lbl, fn in app._hub_row_menu()}
        app.state["restic_jobs"] = [new]
        for lbl in menu:
            if "Rename" in lbl or "markers" in lbl:
                menu[lbl]()
        assert len(got) == 2 and all(j is new for j in got)
        app._hub_goto(app.hub_items[0])           # (ValueError: the app ended)
        assert app.current_view == "view-restic"
        app.state["restic_jobs"] = []
        for lbl in menu:
            if "Rename" in lbl or "own page" in lbl:
                menu[lbl]()
        assert len(got) == 2 and said == [False, False]


async def test_submenu_and_row_picker_refuse_another_row(bm, tmp_path, monkeypatch):
    app = bm.BackupManagerApp()
    async with app.run_test(size=(140, 45)) as pilot:
        await _ready(app, pilot)
        monkeypatch.setattr(type(app), "refresh_all", lambda self: None)
        jobs = [_rj(n, tmp_path) for n in ("r1", "r2", "r3")]
        app.state["restic_jobs"] = list(jobs)
        app._switch_to_view("view-restic")
        await pilot.pause(0.5)
        app._render_restic_table()
        t = app.query_one("#restic-table", bm.DataTable)
        t.move_cursor(row=1)
        said, pressed = [], []
        monkeypatch.setattr(app, "_result", lambda title, ok, x: said.append(x))
        real_post = bm.Button.post_message      # (only presses are caught: without its other messages a button never closes)
        monkeypatch.setattr(bm.Button, "post_message", lambda self, m: (pressed.append(self.id) or True)
                            if isinstance(m, bm.Button.Pressed) else real_post(self, m))
        await _close(app, pilot)
        app._open_actions_menu("view-restic", title="≡ r2", table_id="restic-table")
        await pilot.pause(0.3)
        app.screen.dismiss("__grp:maint")
        assert await _until(pilot, lambda: isinstance(app.screen, bm.ActionMenuModal))
        await pilot.pause(0.3)
        t.move_cursor(row=2)
        pressed.clear()
        app.screen.dismiss("btn-prune-restic")
        await pilot.pause(0.4)
        assert said and "r2" in said[-1] and "btn-prune-restic" not in pressed
        # the picker: r1 went away under it
        said.clear()
        b = app.query_one("#btn-prune-restic", bm.Button)
        for gone, want in ((0, 0), (1, None)):     # picked r2: it's now the first row / it's gone
            app.state["restic_jobs"] = list(jobs)
            app._render_restic_table()
            app._pick_row_then_press("view-restic", b)
            await pilot.pause(0.3)
            app.state["restic_jobs"] = [j for i, j in enumerate(jobs) if i != gone]
            app._render_restic_table()
            pressed.clear()
            app.screen.dismiss("1")
            await pilot.pause(0.4)
            if want is None:
                assert "btn-prune-restic" not in pressed and "r2" in said[-1]
            else:
                assert "btn-prune-restic" in pressed and t.cursor_row == want and not said


# ----- 5: stopping a running sync -----
async def test_stop_this_sync_stops_this_one(bm, monkeypatch):
    # (no real syncs: on GitHub an rclone another test had left running was listed, ended, and the stop then said "the sync you
    # had chosen just ended" for 15 s, 2026-12-25)
    monkeypatch.setattr(bm, "get_active_sync_jobs", lambda *a, **k: [])
    app = bm.BackupManagerApp()
    async with app.run_test(size=(140, 45)) as pilot:
        await _ready(app, pilot)
        monkeypatch.setattr(app, "refresh_active_jobs_table", lambda: None)
        app._switch_to_view("view-syncs")
        await pilot.pause(0.5)
        await _close(app, pilot)
        # (a look for running syncs started as the app opened can end late on a slow computer and put the real list, none, over
        # the test's: it failed that way on GitHub, 2026-12-24, and once on the laptop VM, 2026-12-20. Wait for it first.)
        for _ in range(300):
            if not any(w.group == "active-jobs" and not w.is_finished for w in app.workers):
                break
            await pilot.pause(0.1)
        await pilot.pause(0.2)

        def run(pid):
            return {"pid": pid, "source": f"/src{pid}", "dest": "/d", "progress": "", "speed": "", "eta": "", "elapsed": "", "activity": ""}
        stopped, said = [], []
        monkeypatch.setattr(app, "stop_jobs_worker", lambda jobs: stopped.extend(j["pid"] for j in jobs))
        monkeypatch.setattr(app, "_result", lambda title, ok, x: said.append(x))
        status = []
        real_status = app.set_status
        monkeypatch.setattr(app, "set_status", lambda x, *a, **k: (status.append(x), real_status(x, *a, **k)))
        t = app.query_one("#active-jobs-table", bm.DataTable)
        for left, want in (([102, 103], [102]), ([101, 103], [])):
            app._render_active_jobs([run(p) for p in (101, 102, 103)])
            t.move_cursor(row=1)
            await pilot.pause(0.1)
            at = t.cursor_row
            app._open_actions_menu("view-syncs", title="≡ x", table_id="active-jobs-table")
            for _ in range(50):         # (its own menu: GitHub's slow computer, 2026-12-24/25)
                await pilot.pause(0.1)
                if isinstance(app.screen, bm.ActionMenuModal):
                    break
            menu = app.screen
            assert isinstance(menu, bm.ActionMenuModal), (menu, status[-3:])
            app._render_active_jobs([run(p) for p in left])
            menu.dismiss("btn-stop-active-job")
            for _ in range(50):         # (the choice reaches the button as a message: no fixed pause)
                await pilot.pause(0.1)
                if stopped or said or any("ended by itself" in x or "Select" in x for x in status):
                    break
            assert stopped == want, (at, t.cursor_row, [j["pid"] for j in app.active_jobs], status[-3:], said)
            stopped.clear()
        assert said and "102" in said[-1]


async def test_stop_after_the_chosen_sync_ended_stops_the_one_you_pick_next(bm, monkeypatch):
    """The sync you had chosen ends by itself: "stop" refuses the one the cursor landed on, but not one you then pick yourself
    (2026-12-25: it refused everything for 15 s)."""
    monkeypatch.setattr(bm, "get_active_sync_jobs", lambda *a, **k: [])
    app = bm.BackupManagerApp()
    async with app.run_test(size=(140, 45)) as pilot:
        await _ready(app, pilot)
        monkeypatch.setattr(app, "refresh_active_jobs_table", lambda: None)
        app._switch_to_view("view-syncs")
        await pilot.pause(0.5)
        await _close(app, pilot)
        stopped, status = [], []
        monkeypatch.setattr(app, "stop_jobs_worker", lambda jobs: stopped.extend(j["pid"] for j in jobs))
        monkeypatch.setattr(app, "set_status", lambda x, *a, **k: status.append(x))

        def run(pid):
            return {"pid": pid, "source": f"/src{pid}", "dest": "/d", "progress": "", "speed": "", "eta": "", "elapsed": "", "activity": ""}
        t = app.query_one("#active-jobs-table", bm.DataTable)
        app._render_active_jobs([run(p) for p in (101, 102, 103)])
        t.move_cursor(row=0)
        await pilot.pause(0.1)
        app._render_active_jobs([run(p) for p in (102, 103)])     # (101 ended; the cursor is now on 102)
        await pilot.pause(0.1)
        app._handle_remote_mount_button("btn-stop-active-job")    # (the page keeps it in ≡ Actions: not on screen to press)
        await pilot.pause(0.3)
        assert stopped == [] and any("ended by itself" in x for x in status), (stopped, status)
        app._render_active_jobs([run(p) for p in (101, 102, 103)])
        t.move_cursor(row=0)
        await pilot.pause(0.1)
        app._render_active_jobs([run(p) for p in (102, 103)])
        t.move_cursor(row=1)                                      # (you pick 103 yourself)
        await pilot.pause(0.1)
        app._handle_remote_mount_button("btn-stop-active-job")    # (the page keeps it in ≡ Actions: not on screen to press)
        for _ in range(30):
            await pilot.pause(0.1)
            if stopped:
                break
        assert stopped == [103], (stopped, status)


async def test_the_cursor_stays_on_the_sync_you_chose(bm, monkeypatch):
    """One above it ended: the cursor follows your sync to its new row. The last row ended: the table moved the cursor up onto
    another sync by itself, and "stop" stopped that one without a word (2026-12-25)."""
    monkeypatch.setattr(bm, "get_active_sync_jobs", lambda *a, **k: [])
    app = bm.BackupManagerApp()
    async with app.run_test(size=(140, 45)) as pilot:
        await _ready(app, pilot)
        monkeypatch.setattr(app, "refresh_active_jobs_table", lambda: None)
        app._switch_to_view("view-syncs")
        await pilot.pause(0.5)
        await _close(app, pilot)
        stopped, status = [], []
        monkeypatch.setattr(app, "stop_jobs_worker", lambda jobs: stopped.extend(j["pid"] for j in jobs))
        monkeypatch.setattr(app, "set_status", lambda x, *a, **k: status.append(x))

        def run(pid):
            return {"pid": pid, "source": f"/src{pid}", "dest": "/d", "progress": "", "speed": "", "eta": "", "elapsed": "", "activity": ""}
        t = app.query_one("#active-jobs-table", bm.DataTable)

        async def press():
            stopped.clear()
            status.clear()
            app._handle_remote_mount_button("btn-stop-active-job")
            for _ in range(30):
                await pilot.pause(0.1)
                if stopped or status:
                    break
        app._render_active_jobs([run(p) for p in (101, 102, 103, 104)])
        t.move_cursor(row=2)
        app._render_active_jobs([run(p) for p in (102, 103, 104)])     # (101 ended, above yours)
        assert t.cursor_row == 1
        await press()
        assert stopped == [103], (stopped, status)
        app._render_active_jobs([run(p) for p in (101, 102, 103)])
        t.move_cursor(row=2)
        app._render_active_jobs([run(p) for p in (101, 102)])          # (yours, 103, the last row, ended)
        await press()
        assert stopped == [] and any("ended by itself" in x for x in status), (stopped, status)
        app._render_active_jobs([])
        await press()
        assert stopped == [] and any("No active sync" in x for x in status), (stopped, status)


async def test_the_freeze_watchdog_says_a_freeze_once_and_a_healthy_app_never(bm, tmp_path):
    """Healthy must look healthy; a freeze is written once, with where the screen's own thread was stuck, and again the next time."""
    import time
    app = bm.BackupManagerApp()
    app.FREEZE_LOG = tmp_path / "new" / "folder" / "freeze.log"    # (its folder is made)
    app.FREEZE_THRESHOLD_SECONDS = 3.0
    async with app.run_test(size=(140, 45)) as pilot:
        await _ready(app, pilot)
        await pilot.pause(3.0)
        assert not app.FREEZE_LOG.exists() and app._freeze_started is None, "a healthy app was reported as frozen"
        for n in (1, 2):
            time.sleep(5.0)             # (the screen's loop stuck)
            log = app.FREEZE_LOG.read_text() if app.FREEZE_LOG.exists() else ""
            assert log.count("UI unresponsive") == n, log
            assert "test_the_freeze_watchdog_says" in log, "only the watchdog's own thread was written down"
            await pilot.pause(1.5)      # (beats again: the next freeze is news)
            assert app._freeze_started is None


async def test_the_freeze_watchdog_ends_with_its_app(bm):
    """It held its app for good: in a process that runs several apps (the tests) they piled up, 4.7 GB in one worker."""
    import gc
    import threading
    import weakref
    app = bm.BackupManagerApp()
    async with app.run_test(size=(140, 45)) as pilot:
        await _ready(app, pilot)
        mine = [t for t in threading.enumerate() if t.name == "freeze-watchdog"]
        assert mine and all(t.daemon for t in mine), "it must never hold up the program's exit"
    ref = weakref.ref(app)
    del app
    import asyncio
    for _ in range(40):
        await asyncio.sleep(0.1)
        if not any(t.is_alive() for t in mine):
            break
    assert not any(t.is_alive() for t in mine), "the watchdog of an app that ended still runs"
    gc.collect()
    assert ref() is None or not ref().is_running


# ----- 6: a file back from a ZFS / Btrfs snapshot -----
async def test_snapshot_restore_into_a_folder_that_cannot_be_made(bm, tmp_path, monkeypatch):
    app = bm.BackupManagerApp()
    async with app.run_test(size=(140, 45)) as pilot:
        await _ready(app, pilot)
        src = tmp_path / "snap" / "a file"
        src.parent.mkdir()
        src.write_text("good")
        m = {"path": "/data/a file", "src": str(src), "type": "file", "snap": {"short_id": "s1", "time": "2026-01-01T10:00"}}
        said = []
        monkeypatch.setattr(app, "_result", lambda title, ok, x: said.append((ok, x)))
        app._ff_restore({"kind": "fs"}, m)
        await pilot.pause(0.3)
        assert app.screen.validate({"where": "folder", "target": " "}) and app.screen.validate({"where": "folder", "target": "x/y"})
        assert not app.screen.validate({"where": "folder", "target": "~/x"}) and not app.screen.validate({"where": "original", "target": ""})
        (tmp_path / "plain").write_text("")       # (a file where the folder should go: can't be made, by anyone)
        app.screen.dismiss({"where": "folder", "target": str(tmp_path / "plain" / "x")})
        assert await _until(pilot, lambda: said)
        assert said[0][0] is False and "plain" in said[0][1]
        app._ff_restore({"kind": "fs"}, m)
        await pilot.pause(0.3)
        app.screen.dismiss({"where": "folder", "target": str(tmp_path / "new" / "deep")})
        assert await _until(pilot, lambda: len(said) == 2)
        assert said[1][0] is True and (tmp_path / "new" / "deep" / "a file").read_text() == "good"


async def test_snapshot_restore_asks_for_sudo_where_you_cannot_write(bm, tmp_path, monkeypatch):
    app = bm.BackupManagerApp()
    async with app.run_test(size=(140, 45)) as pilot:
        await _ready(app, pilot)
        said, ran = [], []

        def quiet(cmd, timeout=60, env=None, input=None):
            if "mkdir" in cmd or "cp" in cmd or "flush" in cmd:
                ran.append(cmd)
                return (0, "") if cmd[0] == "sudo" else (1, "mkdir: cannot create directory: Permission denied")
            return 1, ""
        monkeypatch.setitem(type(app)._ff_restore.__globals__, "_run_quiet", quiet)
        monkeypatch.setattr(app, "_prime_sudo", lambda: True)
        monkeypatch.setattr(app, "_result", lambda title, ok, x: said.append(ok))
        app._ff_restore({"kind": "fs"}, {"path": "/data/f", "src": "/s/f", "type": "file", "snap": {"short_id": "s1", "time": ""}})
        await pilot.pause(0.3)
        app.screen.dismiss({"where": "folder", "target": str(tmp_path / "root-only" / "x")})
        assert await _until(pilot, lambda: said)
        assert said == [True] and [c[2] for c in ran if c[0] == "sudo"] == ["mkdir", "cp", "bash"]      # (and root asks the disk)


# ----- 7 and x1: Save Settings -----
async def test_save_settings_says_what_was_not_written(bm, tmp_path, monkeypatch):
    app = bm.BackupManagerApp()
    async with app.run_test(size=(140, 45)) as pilot:
        await _ready(app, pilot)
        app._switch_to_view("view-settings")
        await pilot.pause(0.6)
        app.state["restic_jobs"] = [_rj("full", tmp_path), _rj("no", tmp_path), _rj("good", tmp_path)]
        app.state["syncs"] = [{"id": "s1", "label": "roots", "source": "/a", "dest": "/b", "trigger": "cron-root"},
                              {"id": "s2", "label": "mine", "source": "/a", "dest": "/b", "trigger": "manual"}]
        wrote, said = [], []

        def gen(job, state):
            if job["name"] == "full":
                raise OSError(errno.ENOSPC, "No space left on device")
            wrote.append(job["name"])
            return job["name"] != "no", "refused" if job["name"] == "no" else ""

        def apply(state, job, old=None):
            wrote.append(job["id"])
            raise OSError(errno.ENOSPC, "No space left on device")
        g = type(app)._handle_settings_button.__globals__
        monkeypatch.setitem(g, "generate_restic_backup_files", gen)
        monkeypatch.setitem(g, "apply_sync_job", apply)
        monkeypatch.setattr(app, "refresh_all", lambda: None)
        monkeypatch.setattr(app, "set_status", said.append)
        app.query_one("#cfg-maxdel", bm.Input).value = "7"
        assert app._handle_settings_button("btn-save-settings")
        assert await _until(pilot, lambda: any(x.startswith(("✅", "⚠️")) for x in said))
        end = next(x for x in said if x.startswith(("✅", "⚠️")))
        assert end.startswith("⚠️") and all(x in end for x in ("full: ", "no: refused", "roots: ", "sudo", "s2: ")) and "good" not in end
        assert wrote == ["no", "good", "s2"] and app.state["max_delete"] == 7
        # the settings file itself can't be written: nothing changes, and that's said
        said.clear()

        def full(state):
            raise OSError(errno.ENOSPC, "No space left on device")
        monkeypatch.setitem(g, "save_state", full)
        app.query_one("#cfg-maxdel", bm.Input).value = "9"
        assert app._handle_settings_button("btn-save-settings")
        assert app.state["max_delete"] == 7 and "Nothing was saved" in said[-1] and len(wrote) == 3


# ----- 8: renaming on a full disk -----
@pytest.mark.parametrize("kind", ["restic", "borg"])
async def test_rename_on_a_full_disk_changes_nothing(bm, tmp_path, monkeypatch, kind):
    app = bm.BackupManagerApp()
    async with app.run_test(size=(140, 45)) as pilot:
        await _ready(app, pilot)
        bm.RESTIC_SECRETS_DIR.mkdir(parents=True, exist_ok=True)
        pws = [bm.RESTIC_SECRETS_DIR / (f"{'' if kind == 'restic' else kind + '-'}r8old{x}") for x in (".pass", "--2.pass")]
        for p in bm.RESTIC_SECRETS_DIR.glob("*r8new*"):      # (the other kind's, when it ran in the same throw-away home)
            p.unlink()
        for p in pws:
            p.write_text("pw\n")
            p.chmod(0o600)
        job = _rj("r8old", tmp_path, password_file=str(pws[0]), extra_repos=[{"repo": "/two", "password_file": str(pws[1])}])
        if kind == "restic":
            app.state["restic_jobs"], script = [job], bm.SCRIPTS_DIR / "restic-backup-r8old.sh"
        else:
            job["engine"] = kind
            app.state["backup_jobs"], script = [job], bm.backup_script_path(kind, "r8old")
        app.state["pw_unsaved"] = ["r8old"]
        app._regenerate_job(kind, job)
        before, text = bm.json.dumps(job), script.read_text()
        said = []
        monkeypatch.setattr(app, "_result", lambda title, ok, x: said.append((ok, x)))
        monkeypatch.setattr(app, "refresh_all", lambda: None)
        real, done = bm.put_file, []

        def put(path, *a, **k):      # (the first password fits, the second doesn't)
            if "r8new" in str(path):
                if done:
                    raise OSError(errno.ENOSPC, "No space left on device")
                done.append(1)
            return real(path, *a, **k)
        monkeypatch.setattr(bm, "put_file", put)
        for full in (True, False):
            app._rename_job(kind, job)
            await pilot.pause(0.3)
            app.screen.dismiss({"new": "r8new"})
            await pilot.pause(0.4)
            if full:
                assert said[-1][0] is False and "Not renamed" in said[-1][1]
                assert bm.json.dumps(job) == before and script.read_text() == text and app.state["pw_unsaved"] == ["r8old"]
                assert not list(bm.RESTIC_SECRETS_DIR.glob("*r8new*"))
                monkeypatch.setattr(bm, "put_file", real)
        new = [Path(job["password_file"]), Path(job["extra_repos"][0]["password_file"])]
        assert job["name"] == "r8new" and job["tag"] == "r8old" and not script.exists()
        assert [p.name for p in new] == [p.name.replace("r8old", "r8new") for p in pws] and not any(p.exists() for p in pws)
        assert all(p.read_text() == "pw\n" and stat.S_IMODE(p.stat().st_mode) == 0o600 for p in new)


# ----- 9: an existing repository isn't moved into an empty encrypted folder -----
def test_no_encrypted_folder_offered_for_an_existing_repository(tmp_path, monkeypatch):
    monkeypatch.setitem(BM.BackupManagerApp._crypt_offer_backup.__globals__, "plain_cloud_remote", lambda r: "gd")
    asked = []
    app = types.SimpleNamespace(_menu_fns=lambda title, items: asked.append(items), state={})
    offer = BM.BackupManagerApp._crypt_offer_backup
    offer(app, "restic", _rj("a", tmp_path, repo="rclone:gd:x", import_existing=True))
    assert not asked
    offer(app, "restic", _rj("b", tmp_path, repo="rclone:gd:x"))
    assert len(asked) == 1


# ----- 11: OS error alerts -----
async def test_os_alerts_check_now_does_not_switch_them_on(bm, monkeypatch):
    app = bm.BackupManagerApp()
    async with app.run_test(size=(140, 45)) as pilot:
        await _ready(app, pilot)
        g = type(app)._handle_osalerts_button.__globals__
        monkeypatch.setitem(g, "notify_secrets", lambda: {"webhook_url": "https://example.invalid/x"})
        monkeypatch.setitem(g, "job_channel", lambda state, job: "")
        ran, said = [], []
        real = bm._run_quiet
        monkeypatch.setitem(g, "_run_quiet", lambda cmd, *a, **k: (ran.append(cmd[1]) or (0, "")) if cmd[0] == str(bm.OS_ALERTS_SCRIPT)
                            else real(cmd, *a, **k))
        app._switch_to_view("view-osalerts")
        await pilot.pause(0.6)
        await _close(app, pilot)
        app.refresh_osalerts_page()
        assert "nowhere" not in str(app.query_one("#osa-status", bm.Label).render())
        monkeypatch.setattr(app, "set_status", said.append)
        for on, interval in ((True, 60), (False, 5)):
            app.state["os_alerts"] = {"enabled": not on, "interval": 15}
            app.query_one("#osa-enabled", bm.Checkbox).value = on
            app.query_one("#osa-interval", bm.Select).value = str(interval)
            app.query_one("#osa-disk", bm.Input).value = "77"
            for bid in ("btn-osa-preview", "btn-osa-test"):
                app._handle_osalerts_button(bid)
            s = bm.json.loads(bm.STATE_FILE.read_text())["os_alerts"]
            assert (s["enabled"], s["interval"], s["disk_pct"]) == (not on, 15, 77)
        assert ran == ["--dry-run", "--test"] * 2 and "Test message sent" in said[-1] and "Discord" not in said[-1]


# ----- 12: All My Backups -----
async def test_hub_says_healthy_only_about_what_was_checked(bm, tmp_path, monkeypatch):
    app = bm.BackupManagerApp()
    async with app.run_test(size=(140, 45)) as pilot:
        await _ready(app, pilot)
        monkeypatch.setattr(app, "refresh_all", lambda: None)
        app._switch_to_view("view-hub")
        await pilot.pause(0.5)
        rep = {"name": "pool", "fs": "zfs", "source": "tank", "host": "h", "target": "t", "schedule": "daily"}
        job = _rj("one", tmp_path)

        def text(restic, reps, **h):
            app.state["restic_jobs"], app.state["replications"] = restic, reps
            app.hub_items = bm.hub_rows(app.state)
            t = app.query_one("#hub-table", bm.DataTable)
            t.clear()
            for _ in app.hub_items:
                t.add_row(*[""] * 7)
            app._hub_health({("restic", j["name"]): {"job": j, "last_ok": True, "stale": False, "last_time": 1, "age": 0.1, **h}
                             for j in restic})
            return str(app.query_one("#hub-summary", bm.Label).render())
        assert "healthy" not in text([], [rep]) and "1 not checked here" in text([], [rep])
        assert "all healthy" in text([job], [])
        assert "healthy" not in text([job], [], last_time=None, last_ok=None, age=None)
        assert "1 need attention" in text([job], [rep], stale=True)
        assert "healthy" not in text([job], [], off=True) and "1 switched off" in text([job], [], off=True)


async def test_row_picker_where_the_first_cell_says_little(bm, monkeypatch):
    """A tunnel's devices all start with the tunnel's name, firewall rules with their number: after one above went, the row
    in the old place isn't the one that was picked."""
    app = bm.BackupManagerApp()
    async with app.run_test(size=(140, 45)) as pilot:
        await _ready(app, pilot)
        app._switch_to_view("view-restic")
        await pilot.pause(0.4)
        t = app.query_one("#view-restic").query_one(bm.DataTable)
        said, pressed = [], []
        monkeypatch.setattr(app, "_result", lambda title, ok, x: said.append(x))
        b = bm.Button("Remove")
        monkeypatch.setattr(b, "post_message", lambda m: pressed.append(t.cursor_row))

        async def pick(rows, at, later):
            pressed.clear()
            said.clear()
            for now in (rows, later):
                t.clear()
                for r in now:
                    t.add_row(*(r + [""] * len(t.columns))[:len(t.columns)])
                if now is rows:
                    app._pick_row_then_press("view-restic", b)
                    await pilot.pause(0.3)
            app.screen.dismiss(str(at))
            await pilot.pause(0.3)
            return list(pressed)
        peers = [["wg0", "phone"], ["wg0", "laptop"], ["wg0", "tablet"]]
        assert await pick(peers, 1, peers) == [1]
        assert await pick(peers, 1, peers[1:]) == [0]
        assert await pick(peers, 0, peers[1:]) == [] and said
        rules = [["1", "you", "allow 22"], ["2", "you", "allow 80"], ["3", "you", "allow 443"]]
        assert await pick(rules, 1, [["1", "you", "allow 22"], ["2", "you", "allow 443"]]) == [] and said
        assert await pick([["✅", "one"], ["✅", "two"]], 1, [["✅", "one"], ["❌", "two"]]) == [1]


def test_rename_one_password_file_written_two_ways(bm, tmp_path):
    """~/… and /home/… for the same file: the second destination kept the old path, and the file was removed."""
    bm.RESTIC_SECRETS_DIR.mkdir(parents=True, exist_ok=True)
    pw = bm.RESTIC_SECRETS_DIR / "r8way.pass"
    pw.write_text("pw\n")
    (bm.RESTIC_SECRETS_DIR / "r8way2.pass").unlink(missing_ok=True)
    short = "~/" + os.path.relpath(pw, os.path.expanduser("~"))
    job = _rj("r8way", tmp_path, password_file=str(pw), extra_repos=[{"repo": "/two", "password_file": short}])
    bm.rename_backup_job({"restic_jobs": [job]}, "restic", job, "r8way2")
    assert all(Path(os.path.expanduser(r["password_file"])).read_text() == "pw\n" for r in bm.restic_repos(job))


async def test_rename_disk_full_after_the_move_still_ends_well(bm, tmp_path, monkeypatch):
    app = bm.BackupManagerApp()
    async with app.run_test(size=(140, 45)) as pilot:
        await _ready(app, pilot)
        said = []
        monkeypatch.setattr(app, "_result", lambda title, ok, x: said.append((ok, x)))
        monkeypatch.setattr(app, "refresh_all", lambda: None)

        def full(*_a, **_k):
            raise OSError(errno.ENOSPC, "No space left on device")

        async def rename(job, new):
            app.state["restic_jobs"] = [job]
            app._regenerate_job("restic", job)
            app._rename_job("restic", job)
            await pilot.pause(0.3)
            app.screen.dismiss({"new": new})
            await pilot.pause(0.4)
        with monkeypatch.context() as m:
            m.setattr(bm, "install_check", full)
            job = _rj("r8late", tmp_path, check={"enabled": True})
            await rename(job, "r8late2")
        assert job["name"] == "r8late2" and said[-1][0] is False and "No space left" in said[-1][1]
        assert any(j["name"] == "r8late2" for j in bm.load_state()["restic_jobs"])

        def half(state, kind, job, new):
            bm.backup_script_path(kind, job["name"]).unlink()
            full()
        with monkeypatch.context() as m:
            m.setattr(bm, "rename_backup_job", half)
            await rename(_rj("r8half", tmp_path), "r8half2")
        assert said[-1][0] is False and "runs as before" not in said[-1][1] and "doesn't run now" in said[-1][1]


# ----- 13: the week the clocks change -----
@pytest.mark.skipif(not hasattr(time, "tzset"), reason="no tzset")
@pytest.mark.parametrize("start", [(2026, 10, 24), (2026, 3, 28)])
async def test_schedule_week_when_the_clocks_change(bm, monkeypatch, start):
    app = bm.BackupManagerApp()
    async with app.run_test(size=(140, 45)) as pilot:
        await _ready(app, pilot)
        app._switch_to_view("view-schedule")
        await pilot.pause(0.5)
        old = os.environ.get("TZ")
        try:
            os.environ["TZ"] = "CET-1CEST,M3.5.0,M10.5.0/3"
            time.tzset()
            now = time.mktime((*start, 12, 0, 0, 0, 0, -1))
            runs = [time.mktime((start[0], start[1], start[2] + n, 23, 30, 0, 0, 0, -1)) for n in range(7)]
            lt = time.localtime
            fake = types.SimpleNamespace(**{k: getattr(time, k) for k in ("mktime", "strftime", "time", "monotonic", "sleep")},
                                         localtime=lambda s=None: lt(now if s is None else s))
            with monkeypatch.context() as m:
                m.setitem(type(app)._sched_show.__globals__, "time", fake)
                app._sched_show([{"what": "job", "kind": "backup", "schedule": "x", "runs": runs, "minutes": 5, "measured": True}], [])
            lines = app.query_one("#sched-week", bm.TextArea).text.splitlines()
        finally:
            os.environ.pop("TZ", None) if old is None else os.environ.update(TZ=old)
            time.tzset()
        assert len(lines) == 14 and "nothing scheduled" not in "".join(lines)
        assert len(set(lines[::2])) == 7 and all("23:30" in x for x in lines[1::2])


# ----- 14: the command after a merge -----
@pytest.mark.parametrize("kind", ["borg", "tar", "restic"])
def test_merge_names_the_timer(tmp_path, monkeypatch, kind):
    g = BM.BackupManagerApp._merge_apply.__globals__
    monkeypatch.setitem(g, "run_systemctl_user", lambda *a: ("enable" not in a, "nope"))
    a, b = ({"engine": kind, **_rj(n, tmp_path)} for n in ("keepme", "other"))
    pool = [a, b]
    app = types.SimpleNamespace(state={"restic_jobs": pool if kind == "restic" else [], "backup_jobs": pool if kind != "restic" else []},
                                _jobs_of=lambda k: pool)
    ok, msg = BM.BackupManagerApp._merge_apply(app, kind, a, b, "daily", "", "backup")
    unit = BM.backup_unit_base(kind, "keepme") if kind != "restic" else "restic-backup-keepme"
    assert ok and f"systemctl --user enable --now {unit}.timer" in msg
