"""Round 8, ui-core: each test runs the thing a finding was about."""
import contextlib
import os
import shutil
import subprocess
import time

import pytest
from conftest import load_bm
from test_screens import close_popups

BM = load_bm()


async def ready(app, pilot):
    await pilot.pause(0.3)
    await close_popups(app, pilot)


# --- ui-core-1: after "Kill it", a Borg lock (maybe another computer's) is left alone; restic's stale ones go ---
def test_kill_never_breaks_a_borg_lock(tmp_path, monkeypatch):
    ran = []
    monkeypatch.setitem(BM.BackupManagerApp._unlock_after_kill.__globals__, "_run_quiet",
                        lambda cmd, **k: (ran.append([str(c) for c in cmd]), (0, ""))[1])
    app = BM.BackupManagerApp()
    borg, restic = str(tmp_path / "borg-repo"), str(tmp_path / "restic-repo")
    app.state = {"backup_jobs": [{"engine": "borg", "name": "b", "repo": borg, "source": "/x", "password_file": "/p"}],
                 "restic_jobs": [{"name": "r", "repo": restic, "source": "/x", "password_file": "/p"}]}
    script = BM.backup_script_path("borg", "b")
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text("#!/bin/bash\n")
    app._unlock_after_kill({BM._norm_repo(borg), BM._norm_repo(restic)})
    assert not [c for c in ran if "break-lock" in c]
    assert [c for c in ran if "unlock" in c]


# --- ui-core-2: stopping restic / borg leaves its rclone / ssh alive until it has removed its lock ---
def _script(path, text):
    path.write_text("#!/bin/bash\n" + text)
    path.chmod(0o755)
    return path


@pytest.mark.parametrize("engine,helper", [("restic", "rclone"), ("borg", "ssh")])
def test_stop_lets_the_engine_unlock_through_its_helper(tmp_path, engine, helper):
    _script(tmp_path / helper, "trap 'exit 0' INT TERM\nwhile :; do sleep 0.1; done\n")
    out = tmp_path / "out"
    # (the unlock takes 3 seconds: longer than the first round used to wait)
    _script(tmp_path / engine, f"""unlock() {{
    for _ in $(seq 30); do sleep 0.1; done
    if kill -0 "$H" 2>/dev/null; then echo unlocked; else echo "lock left"; fi >"{out}"
    kill "$H" 2>/dev/null; exit 130
}}
trap unlock INT
trap 'echo killed >"{out}"; exit 143' TERM
"{tmp_path / helper}" & H=$!
echo "$H" >"{tmp_path / 'pid'}"
while :; do sleep 0.1; done
""")
    p = subprocess.Popen([str(tmp_path / engine)], start_new_session=True)
    try:
        for _ in range(100):
            if (tmp_path / "pid").exists() and (tmp_path / "pid").read_text().strip():
                break
            time.sleep(0.05)
        time.sleep(0.5)
        BM.cancel_process_tree(p.pid)
        p.wait(10)
        assert out.read_text().strip() == "unlocked"
        assert BM._proc_name_parent(int((tmp_path / "pid").read_text()))[0] == ""      # the helper is gone too
    finally:
        if p.poll() is None:
            os.killpg(p.pid, 9)


def test_stop_leaves_the_jump_host_of_ssh_alone_too(tmp_path):
    """ssh through a jump host is ssh -> ssh (or a shell -> a proxy): ending the inner one cuts the engine off as well."""
    _script(tmp_path / "proxy", "trap 'exit 0' INT TERM\nwhile :; do sleep 0.1; done\n")
    _script(tmp_path / "ssh", f'"{tmp_path / "proxy"}" & echo $! >"{tmp_path / "pid"}"\n'
                              "trap 'exit 0' INT TERM\nwhile :; do sleep 0.1; done\n")
    _script(tmp_path / "borg", f"""trap 'kill -0 "$(cat "{tmp_path / 'pid'}")" 2>/dev/null && r=unlocked || r="lock left"
echo "$r" >"{tmp_path / 'out'}"; exit 130' INT
"{tmp_path / 'ssh'}" &
while :; do sleep 1; done
""")
    p = subprocess.Popen([str(tmp_path / "borg")], start_new_session=True)
    try:
        for _ in range(100):
            if (tmp_path / "pid").exists() and (tmp_path / "pid").read_text().strip():
                break
            time.sleep(0.05)
        time.sleep(0.5)
        BM.cancel_process_tree(p.pid)
        p.wait(10)
        assert (tmp_path / "out").read_text().strip() == "unlocked"
        assert BM._proc_name_parent(int((tmp_path / "pid").read_text()))[0] == ""
    finally:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(p.pid, 9)


def test_stop_still_stops_a_syncs_own_rclone(tmp_path):
    _script(tmp_path / "rclone", f"trap 'echo int >\"{tmp_path / 'out'}\"; exit 1' INT\nwhile :; do sleep 0.1; done\n")
    p = subprocess.Popen([str(tmp_path / "rclone")], start_new_session=True)
    try:
        time.sleep(0.7)
        BM.cancel_process_tree(p.pid)
        p.wait(10)
        assert (tmp_path / "out").read_text().strip() == "int"
    finally:
        if p.poll() is None:
            os.killpg(p.pid, 9)


# --- ui-core-3: log lines don't pile up in the log page while it has never been opened ---
async def test_log_lines_wait_outside_the_unopened_page():
    app = BM.BackupManagerApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await ready(app, pilot)
        app.log_streaming = False
        await app._stop_all_log_procs()
        viewer = app.query_one("#log-viewer", BM.RichLog)
        for i in range(6000):
            app._append_log_entry(f"line {i}", f"line {i}")
            if i % 500 == 499:
                app._flush_log_entries()
        assert not viewer._deferred_renders
        assert len(app._log_pending) <= app.LOG_FIRST_MAX_LINES + 1
        assert len(app.raw_log_buffer) == 2500
        app._switch_to_view("view-logs")
        for _ in range(60):
            await pilot.pause(0.1)
            if viewer.lines:
                break
        text = [s.text for s in viewer.lines]
        assert any("line 5999" in t for t in text) and any("skipped" in t for t in text)
        assert not any("line 4999" in t for t in text) and any("line 5000" in t for t in text)
        # and new lines go on being drawn
        app._append_log_entry("one more", "one more")
        app._flush_log_entries()
        await pilot.pause(0.1)
        assert any("one more" in s.text for s in viewer.lines)


# --- ui-core-4: the form opened again after a wrong password keeps the Advanced choice ---
async def test_restic_form_opened_again_keeps_advanced(tmp_path):
    app = BM.BackupManagerApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await ready(app, pilot)
        app._check_repo_then = lambda *a: a[-1]("The password is wrong.")
        app._save_restic_entry({
            "name": "keepit", "source": str(tmp_path), "sources": [str(tmp_path)], "repo": str(tmp_path / "repo"),
            "schedule": "manual", "keep_daily": 7, "keep_weekly": 4, "keep_monthly": 6, "excludes": "",
            "raw_pass": "x", "adv": {"hold_days": 0}})
        await pilot.pause(0.4)
        form = next(s for s in app.screen_stack if isinstance(s, BM.ResticJobModal))
        assert form.adv == {"hold_days": 0}


# --- ui-core-5: snapshots aren't offered as the folder's new place; every real place is listed ---
def _crumbs(tmp_path, names):
    (tmp_path / "first").mkdir()
    job = {"name": "r8crumb", "source": str(tmp_path / "first"), "sources": [str(tmp_path / "first")],
           "repo": "b2:bucket/x", "password_file": "/p"}
    (tmp_path / "first" / "a.txt").write_text("x")
    cid = BM.ensure_job_crumbs("restic", job)[str(tmp_path / "first")]
    for n in names:
        shutil.copytree(tmp_path / "first", tmp_path / n)
    return job, cid


def test_crumb_scan_skips_snapshots(tmp_path, monkeypatch):
    _job, cid = _crumbs(tmp_path, ["moved", ".snapshots/1/first", ".zfs/snapshot/bm-1/first", "snapmnt/first",
                                   "rosub/deep/first"])
    g = BM.crumb_scan.__globals__
    monkeypatch.setitem(g, "_snapshot_mounts", lambda: {str(tmp_path / "snapmnt")})
    monkeypatch.setitem(g, "_btrfs_readonly_subvol", lambda p: p == str(tmp_path / "rosub"))
    got = {f["path"] for f in BM.crumb_scan([str(tmp_path)])[cid]}
    assert got == {str(tmp_path / "first"), str(tmp_path / "moved")}
    assert BM.crumb_scan([str(tmp_path / ".snapshots"), str(tmp_path / "snapmnt")]) == {}


def test_mount_names_are_read_right():
    assert BM._mount_path("/media/alex/B\u00fcro\\040disk") == "/media/alex/B\u00fcro disk"


def test_readonly_root_hides_nothing(tmp_path, monkeypatch):
    monkeypatch.setitem(BM.in_snapshot.__globals__, "_btrfs_readonly_subvol", lambda p: p == "/")
    assert not BM.in_snapshot(str(tmp_path), set())


def test_crumb_menu_lists_every_place():
    app = BM.BackupManagerApp()
    menus, asked = [], []
    app._menu_fns = lambda title, items: menus.append(items)
    app._confirm = lambda title, body, *a, **k: asked.append(body)
    prob = {"kind": "restic", "job": {"name": "j"}, "role": "source", "path": "/old", "id": "i", "why": "it's gone"}
    app._crumb_show([prob], {"i": [{"path": f"/new{n}", "crumb": {}} for n in range(6)]})
    labels = " ".join(lb for lb, _f in menus[0])
    assert all(f"/new{n}" in labels for n in range(6))
    menus[0][0][1]()
    assert "proves" not in asked[0] and "copy" in asked[0]


# --- ui-core-6, 7, x1: what the app says is what it does ---
async def test_texts_say_what_happens():
    app = BM.BackupManagerApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await ready(app, pilot)
        button = str(app.query_one("#btn-cfgbak-list", BM.Button).label).split(" ", 1)[1]
        assert button in str(BM.VIEW_HELP["view-cfgbak"])
        app.cfgbak_archives = []
        said = []
        app.set_status = said.append
        app._cfgbak_restore_clicked()
        assert button in said[-1]
        modal = BM.BtrfsEditTuneModal("/mnt/x")
        app.push_screen(modal)
        await pilot.pause(0.3)
        hints = " ".join(str(lb.render()) for lb in modal.query(BM.Label))
        assert "/etc/fstab.bak-backupmanager-" in hints      # (the name the kept copy really has)
    helps = " ".join(map(str, BM.VIEW_HELP.values()))
    assert "once a week (Sunday)" not in helps
