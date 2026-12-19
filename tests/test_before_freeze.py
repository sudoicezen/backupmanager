"""Small findings put right before the release of 2026-12-22: what a page, an alert or a drill said, and what "stop" stops."""
import os
import time
from pathlib import Path

import pytest
from conftest import load_bm
from test_review_2026_12_15 import _in_app

BM = load_bm()


def test_folders_a_skip_line_now_leaves_out_are_named():
    """x-updating-2: "2019*" left out only files until format 44. A folder that stops being copied is never a surprise."""
    st = {"syncs": [{"id": "a", "label": "Photos", "tool": "rclone", "skip": ["2019*", "*.tmp  # rubbish", "cache"]},
                    {"id": "b", "label": "Disk", "tool": "rsync", "skip": ["2019*"]},
                    {"id": "c", "label": "Plain", "skip": ["cache", "old/**"]}]}
    notes = [n for n in BM.format_change_notes(st, 43) if "left out too" in n]
    assert len(notes) == 1 and "'Photos'" in notes[0] and "2019*, *.tmp" in notes[0] and "cache" not in notes[0], notes
    assert not [n for n in BM.format_change_notes(st, 44) if "left out too" in n]


def test_stop_never_takes_the_sync_that_moved_into_the_row(monkeypatch):
    """r2-app-a-4: the chosen sync ended by itself; the next one now stands in its row."""
    async def check(app, pilot):
        run = lambda p: {"pid": p, "source": f"/s{p}", **dict.fromkeys(("dest", "progress", "speed", "eta", "elapsed", "activity"), "")}  # noqa: E731
        stopped = []
        monkeypatch.setattr(app, "stop_jobs_worker", lambda jobs: stopped.extend(j["pid"] for j in jobs))
        monkeypatch.setattr(app, "_active_jobs_worker", lambda: None)
        app._switch_to_view("view-syncs")
        await pilot.pause(0.3)
        t = app.query_one("#active-jobs-table", BM.DataTable)
        app._render_active_jobs([run(p) for p in (101, 102, 103)])
        t.move_cursor(row=1)
        app._render_active_jobs([run(101), run(103)])
        button = lambda: app.on_button_pressed(BM.Button.Pressed(BM.Button("x", id="btn-stop-active-job")))  # noqa: E731
        button()
        await pilot.pause(0.2)
        assert stopped == []
        t.move_cursor(row=1)
        button()      # (asked again, for the one that's there)
        await pilot.pause(0.2)
        assert stopped == [103]
    _in_app(check)


def test_a_pause_goes_through_when_a_folder_moved(tmp_path, monkeypatch):
    """r2-app-a-6: an agreed root sync whose folder leads elsewhere refuses at every run; ⏸ was refused too, so it alerted on."""
    data = tmp_path / "data"
    data.mkdir()
    job = {"id": "s1", "label": "s1", "source": str(data), "dest": "/backup/x", "mode": "oneway", "trigger": "cron-root", "root_reads_user": True}
    st = {"syncs": [job]}
    monkeypatch.setattr(BM, "ROOT_LIB_DIR", tmp_path / "lib")
    (tmp_path / "lib").mkdir()
    BM.helper_path(BM.sync_script_path(st, job), "places").write_text(BM.sync_helper_files(st, job)["places"])
    data.rename(tmp_path / "moved")
    data.symlink_to(tmp_path / "moved")
    down = []
    monkeypatch.setattr(BM, "teardown_sync_job", lambda j, **k: down.append(k) or [])
    ok, msg = BM.apply_sync_job(st, {**job, "paused": True}, job)
    assert ok and "paused" in msg and "look at them" in msg and down[0]["keep_trigger"] == "manual", msg
    down.clear()
    for new, old in (({**job, "paused": True, "dest": "/backup/y"}, job), (job, {**job, "paused": True})):      # (another change; the resume)
        ok, msg = BM.apply_sync_job(st, dict(new), old)
        assert not ok and "Not written" in msg and not down


def test_a_log_dated_in_the_future_isnt_the_last_run_for_ever(tmp_path, monkeypatch):
    """r2-health-monitor-2: the app's ransomware hint looked at that log until its date came."""
    monkeypatch.setattr(BM, "RESTIC_LOGS_DIR", tmp_path)
    log = lambda d, ch, at: ((f := tmp_path / f"docs-2026-12-{d:02}_03-00-00.log").write_text(  # noqa: E731
        f"Files:         {ch} new,     0 changed, 20000 unmodified\nAdded to the repository: 1.0 MiB\n"), os.utime(f, (at, at)))
    now = time.time()
    for d in range(1, 9):
        log(d, 10, now - (20 - d) * 86400)
    log(9, 10, now + 400 * 86400)
    log(10, 9000, now - 3600)
    st = {"restic_jobs": [{"name": "docs", "repo": "/r", "source": "/d"}], "backup_jobs": [], "backrest_jobs": [], "syncs": []}
    got = BM.backup_anomalies(st)
    assert len(got) == 1 and got[0]["log"].endswith("2026-12-10_03-00-00.log"), got


def test_the_daily_check_stays_for_a_live_syncs_reminders(tmp_path, monkeypatch):
    """r2-health-monitor-12: with every alert switched off its timer went, and with it the reminder of a sync that waits for you."""
    monkeypatch.setattr(BM, "SYSTEMD_USER_DIR", tmp_path)
    monkeypatch.setattr(BM, "install_job_script_copy", lambda: (True, ""))
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a: (True, ""))
    off = {"notify": {k: False for k in ("stale_alerts", "digest", "monthly", "prometheus")}}
    live = {"id": "l", "trigger": "realtime", "mode": "oneway"}
    timer = tmp_path / f"{BM.HEALTH_UNIT}.timer"
    for syncs, want in (([live], True), ([{**live, "paused": True}], False), ([live], True), ([{**live, "remind_days": 0}], False), ([], False)):
        BM.install_health_timer({**off, "syncs": syncs})
        assert timer.exists() is want, syncs


@pytest.mark.parametrize("service", ["ntfy", "Discord"])
def test_a_report_too_slow_to_send_leaves_the_text(tmp_path, monkeypatch, service):
    """r2-alerts-core-4: several MB over a slow line took longer than the limit, at every try: the warning itself never came."""
    import io
    import urllib.request
    got = []

    class Opener:
        def open(self, req, timeout=0):
            got.append(len(req.data))
            if len(req.data) > 100_000:
                raise urllib.request.URLError(TimeoutError("timed out"))
            return io.BytesIO(b"ok")
    monkeypatch.setattr(urllib.request, "build_opener", lambda *a: Opener())
    monkeypatch.setenv("BM_RETRY_WAIT", "0")
    (tmp_path / "skipped").mkdir()
    rep = tmp_path / "skipped" / "restic-x--2026-12-19_01-02-03.txt"
    rep.write_bytes(b"/a/file\n" * 50_000)
    st = {"notify": {"ntfy_url": "http://127.0.0.1:9/t"} if service == "ntfy" else {}}
    errs = BM._send_notifications(st, "t", "files left out", attach=str(rep), webhook="https://discord.example.invalid/x" if service == "Discord" else "")
    assert errs == [] and len(got) == 2 and got[0] > 100_000 > got[1], (errs, got)


def test_the_storage_limit_is_told_once_somebody_hears_it(monkeypatch):
    """r2-alerts-core-6: nobody logged in, or no service set up yet: noted as told, and never said again."""
    monkeypatch.setattr(BM, "limit_rows", lambda st: [{"place": "b2:x", "pct": 120}])
    monkeypatch.setattr(BM, "limit_level", lambda r: 3)
    monkeypatch.setattr(BM, "limit_text", lambda rows: "x")
    tries, answer = [], []

    def send(*a, report=None, **k):
        tries.append(1)
        report["sent"] = 1 if not answer else 0
        return list(answer)
    monkeypatch.setattr(BM, "send_notifications", send)
    st = {"dest_limits": {"b2:x": 1}}
    for answer[:] in (["desktop: no session"], ["desktop: no session"], []):
        BM.limit_alerts(st)
    BM.limit_alerts(st)
    assert len(tries) == 3 and st["limit_alerted"] == {"b2:x": 3}


def test_the_emergency_page_names_the_whole_folder():
    """r2-health-monitor-8: a folder with a comma and a space in its name."""
    job = {"name": "p", "repo": "/mnt/b", "source": "/data/Photos, Videos", "sources": ["/data/Photos, Videos", "/data/x"], "password_file": ""}
    page = BM.html.unescape(BM.emergency_kit_html({}, [("restic", job)], "Sam", "Alex", False, "", ""))
    assert "--path '/data/Photos, Videos'" in page


def test_a_repository_in_use_is_no_failed_drill(monkeypatch):
    """r2-import-drills-9: "❌ Restore drill failed" for a clean-up that took over half an hour."""
    monkeypatch.setattr(BM.time, "sleep", lambda s: None)
    monkeypatch.setattr(BM, "snap_list", lambda ctx: (None, "repository is already locked by PID 1"))
    said = []
    ctx = {"kind": "restic", "repo": "/r"}
    assert BM._drill_one(ctx, 5, 10, said.append) == (0, 0, 0) and ctx["why"] == BM.DRILL_BUSY
    monkeypatch.setattr(BM, "snap_list", lambda ctx: (None, "wrong password"))
    assert BM._drill_one({"kind": "restic", "repo": "/r"}, 5, 10, said.append) == (0, 0, 1)


def test_a_pool_called_cachepool_can_be_mirrored(monkeypatch):
    """r2-shares-7: its name read as the start of a "cache" section, and its disks weren't offered."""
    src = Path(BM.__file__).read_text()
    pat = next(ln for ln in src.splitlines() if 're.match(r"\\s*(raidz' in ln).split('r"', 1)[1].split('"', 1)[0]
    import re
    hit = lambda s: bool(re.match(pat, s))  # noqa: E731
    assert not hit("\tcachepool   ONLINE  0 0 0") and not hit("\tlogserver  ONLINE  0 0 0") and not hit("\tspecial1  ONLINE  0 0 0")
    assert hit("\t  raidz1-0  ONLINE  0 0 0") and hit("\t  draid2:4d:8c:1s-0  ONLINE 0 0 0") and hit("\tcache") and hit("\tlogs\t") and hit("\tdedup  ")


def test_a_job_whose_key_login_fails_keeps_what_was_typed(monkeypatch):
    """r2-app-b-9: the form opened again blank (a new job) or with the old values (an edit)."""
    async def check(app, pilot):
        opened = []
        monkeypatch.setattr(BM, "ssh_policy_problem", lambda repos: "needs a key login")
        monkeypatch.setattr(app, "_open_backup_job_modal", lambda engine, **k: opened.append(k))
        app._save_backup_entry("borg", {"name": "docs", "source": ["/home/alex/docs"], "repo": "ssh://nas/./b", "excludes": "*.tmp", "keep_daily": "9",
                                        "sched-custom": "daily", "adv": {"check": {"percent": 5}}}, None)
        assert len(opened) == 1 and opened[0]["notice"] == "needs a key login"
        p = opened[0]["prefill"]
        assert (p["name"], p["sources"], p["repo"], p["keep_daily"], p["schedule"], p["import_existing"], p["check"]) == \
            ("docs", ["/home/alex/docs"], "ssh://nas/./b", "9", "daily", False, {"percent": 5})
    _in_app(check)


def test_advanced_choices_count_as_a_change():
    """r2-modals-4: Esc closed a job's form at once, though something had been changed under ⚙️ Advanced."""
    async def check(app, pilot):
        m = BM.ResticJobModal(existing=None)
        app.push_screen(m)
        await pilot.pause(0.5)
        m.adv["keep_low"] = "never"
        m.action_esc_cancel()
        await pilot.pause(0.2)
        assert app.screen is m      # (asked first)
        m.action_esc_cancel()
        await pilot.pause(0.3)
        assert app.screen is not m
    _in_app(check)
