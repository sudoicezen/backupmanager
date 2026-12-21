"""📐 Storage limits you set (the owner, 2026-12-14): pay-per-use storage (B2, S3…) has no size of its own, so the space
left = your limit − what your backups there measure; warned at 3 weeks / 90 % / over, never stopped. And the daily
size sensor: repositories and the folders each backup copies, measured again when a day old."""
import time

from conftest import load_bm, on_top

BM = load_bm()


def _state(tmp_path):
    pw = tmp_path / "pw"
    pw.write_text("x\n")
    now = time.time()
    return {"restic_jobs": [
        {"name": "photos", "source": "/srv/p", "sources": ["/srv/p"], "repo": "b2:my-bucket:photos",
         "password_file": str(pw)},
        {"name": "docs", "source": "/srv/d", "sources": ["/srv/d"], "repo": "/mnt/usb/docs", "password_file": str(pw),
         "extra_repos": [{"repo": "b2:my-bucket:docs", "password_file": str(pw)}]}],
        "backup_jobs": [], "backrest_jobs": [], "syncs": [],
        "repo_sizes": {"restic:photos": {"bytes": 700 * 10 ** 9, "time": now,
                                         "history": [[now - 10 * 86400, 600 * 10 ** 9], [now, 700 * 10 ** 9]]},
                       "restic:docs": {"bytes": 200 * 10 ** 9, "time": now, "history": []}}}


def test_places_sizes_and_limits(tmp_path):
    p = BM.dest_place
    assert p("b2:my-bucket:photos") == "b2:my-bucket" and p("/mnt/usb/x") is None and p("~/b") is None
    assert p("s3:s3.wasabisys.com/bk/x") == "s3:s3.wasabisys.com/bk"
    assert p("s3:https://s3.example.com/bk/x") == "s3:s3.example.com/bk"
    assert p("rclone:gd:backups/x") == "rclone:gd" and p("gd:backups") == "rclone:gd"
    assert p("sftp:alex@nas:/srv/b") == "sftp:nas" and p("alex@nas:/srv/borg") == "ssh:nas"
    assert p("rest:https://user:S3cr3t@host:8000/r") == "rest:host"      # (never a login or password)
    assert "S3cr3t" not in str(p("rest:https://user:S3cr3t@host:8000/r"))
    sz = BM.parse_size_bytes
    assert sz("2 TB") == 2 * 10 ** 12 and sz("500GB") == 500 * 10 ** 9 and sz("1.5 TiB") == int(1.5 * 1024 ** 4)
    assert sz("800 G") == 800 * 10 ** 9 and sz("lots") is None and sz("") is None and sz("0") is None
    st = _state(tmp_path)
    assert any(r["repo"] == "b2:my-bucket:docs" for r in BM.restic_repos(st["restic_jobs"][1])), "second destination"
    assert BM.backup_places(st) == {"b2:my-bucket": ["photos", "docs"]}
    assert BM.dest_space("b2:my-bucket:photos", st) == (None, None)          # no limit: unknown, as before
    st["dest_limits"] = {"b2:my-bucket": 1000 * 10 ** 9}
    u = BM.place_usage(st, "b2:my-bucket")
    assert u["used"] == 900 * 10 ** 9 and u["jobs"] == ["photos", "docs"] and 9e9 < u["rate"] < 11e9
    assert BM.dest_space("b2:my-bucket:new", st) == (100 * 10 ** 9, 1000 * 10 ** 9)
    assert BM.dest_space("b2:my-bucket:new") == (None, None)                 # (callers without state: unchanged)
    r = BM.limit_rows(st)[0]
    assert r["pct"] == 90 and BM.limit_level(r) == 2 and 9 < r["days"] < 11
    t = BM.limit_text([r])
    assert "b2:my-bucket: 900 GB of your 1 TB limit (90 %) — full in about 10 days" in t and "photos, docs" in t
    assert BM.parse_size_bytes(BM.size_dec(1234 * 10 ** 9)) == 1234 * 10 ** 9   # (shown, saved again: unchanged)
    st["repo_sizes"]["restic:photos"]["bytes"] = 900 * 10 ** 9
    assert BM.limit_level(BM.limit_rows(st)[0]) == 3 and "over" in BM.limit_text(BM.limit_rows(st))


def test_limit_alerts_told_once_per_step(tmp_path, monkeypatch):
    st = _state(tmp_path)
    st["restic_jobs"][1]["repo"] = "b2:my-bucket:docs"
    st["dest_limits"] = {"b2:my-bucket": 1000 * 10 ** 9}
    sent = []
    monkeypatch.setattr(BM, "send_notifications", lambda state, title, text, report, **k: report.update(sent=1) or sent.append(title) or [])
    BM.limit_alerts(st)
    BM.limit_alerts(st)
    assert len(sent) == 1 and "Near your storage limit" in sent[0]
    st["repo_sizes"]["restic:photos"]["bytes"] = 900 * 10 ** 9
    BM.limit_alerts(st)
    assert len(sent) == 2 and "Over your storage limit" in sent[1]
    st["repo_sizes"]["restic:photos"]["bytes"] = 100 * 10 ** 9            # pruned: back to fine
    st["repo_sizes"]["restic:photos"]["history"] = []
    BM.limit_alerts(st)
    assert st["limit_alerted"]["b2:my-bucket"] == 0 and len(sent) == 2
    st["dest_limits"] = {}
    BM.limit_alerts(st)
    assert st["limit_alerted"] == {}


def test_daily_size_sensor(tmp_path, monkeypatch):
    st = _state(tmp_path)
    old = time.time() - 2 * 86400
    st["repo_sizes"]["restic:photos"]["time"] = old
    root_pw = tmp_path / "root-pw"
    root_pw.write_text("x")
    root_pw.chmod(0o000)
    st["restic_jobs"].append({"name": "rootjob", "source": "/etc", "sources": ["/etc"], "repo": "b2:b:r",
                              "password_file": str(root_pw)})
    measured, walked = [], []
    monkeypatch.setattr(BM, "measure_repo_size", lambda kind, job, timeout=1800: measured.append(job["name"]) or 5 * 10 ** 9)
    monkeypatch.setattr(BM, "measure_tree", lambda paths, skip, budget=30.0: walked.append(tuple(paths)) or
                        {"bytes": 3 * 10 ** 9, "files": 1200, "changed_bytes": 0, "changed_files": 0, "partial": False})
    n = BM.refresh_sizes(st)
    import os
    if os.geteuid() != 0:
        assert "rootjob" not in measured
    assert "photos" in measured and "docs" not in measured                 # (docs: measured just now)
    assert st["repo_sizes"]["restic:photos"]["bytes"] == 5 * 10 ** 9 and len(st["repo_sizes"]["restic:photos"]["history"]) == 3
    assert st["src_sizes"]["restic:photos"]["files"] == 1200 and n >= 2
    measured.clear()
    walked.clear()
    BM.refresh_sizes(st)
    assert measured in ([], ["rootjob"]) and walked == []                   # (a day hasn't passed)
    t = BM.src_size_text(st)
    assert "• photos: copies " in t and " in 1,200 files → its backup holds " in t


def test_a_limit_keeps_the_daily_check_on(tmp_path, monkeypatch):
    st = {"notify": {}, "dest_limits": {"b2:x": 10 ** 12}}
    monkeypatch.setattr(BM, "install_job_script_copy", lambda: (True, ""))
    calls = []
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a: calls.append(a) or (True, ""))
    ok, msg = BM.install_health_timer(st)
    assert ok and (BM.SYSTEMD_USER_DIR / f"{BM.HEALTH_UNIT}.timer").exists() and "09:07" in msg
    assert ("enable", "--now", f"{BM.HEALTH_UNIT}.timer") in calls


async def test_limit_dialog_and_space_window(bm, monkeypatch, tmp_path):
    from test_screens import close_popups
    monkeypatch.setattr(bm, "install_job_script_copy", lambda: (True, ""))
    monkeypatch.setattr(bm, "run_systemctl_user", lambda *a: (True, ""))
    monkeypatch.setattr(bm, "_about", lambda remote: (None, None))
    app = bm.BackupManagerApp()
    async with app.run_test(size=(180, 55)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        st = _state(tmp_path)
        app.state.update({k: st[k] for k in ("restic_jobs", "repo_sizes")})
        app._limit_dialog()
        await pilot.pause(0.3)
        await on_top(app, pilot, bm.FormModal)
        assert isinstance(app.screen, bm.FormModal)
        assert [o[1] for o in app.screen.fields[1]["options"]] == ["b2:my-bucket"]
        app.screen.query_one("#f-limit", bm.Input).value = "2 TB"
        app.screen.query_one("#form-ok", bm.Button).press()
        await pilot.pause(0.4)
        assert app.state["dest_limits"] == {"b2:my-bucket": 2 * 10 ** 12}
        await close_popups(app, pilot)
        app._limit_dialog()                                    # opened again: shows 2 TB, saving keeps 2 TB
        await pilot.pause(0.3)
        assert app.screen.query_one("#f-limit", bm.Input).value == "2 TB"
        app.screen.query_one("#form-ok", bm.Button).press()
        await pilot.pause(0.4)
        assert app.state["dest_limits"] == {"b2:my-bucket": 2 * 10 ** 12}
        await close_popups(app, pilot)
        shown = []
        monkeypatch.setattr(app, "_menu_fns", lambda title, items: shown.append((title, [x[0] for x in items])))
        app._space_window()
        for _ in range(50):
            await pilot.pause(0.1)
            if shown:
                break
        title, items = shown[0]
        assert "📐 Your storage limits" in title and "b2:my-bucket" in title and "of your 2 TB limit" in title
        assert any("Set a storage limit" in x for x in items)



def test_review_fixes_for_limits(tmp_path, monkeypatch):
    """Review of .249: each repository counted once (Backrest plans share one; a job with two there counts both); an
    alert that couldn't be sent is tried again; a secret in rclone's remote,key=… form never becomes a place name."""
    assert BM.dest_place("rclone:b2r,account=ID,key=S3cr3t:bkt/x") == "rclone:b2r"
    pw = tmp_path / "pw"
    pw.write_text("x")
    now = time.time()
    st = {"restic_jobs": [{"name": f"plan{i}", "source": "/s", "sources": ["/s"], "repo": "b2:shared:repo",
                           "password_file": str(pw)} for i in range(3)] +
          [{"name": "two", "source": "/t", "sources": ["/t"], "repo": "b2:shared:a", "password_file": str(pw),
            "extra_repos": [{"repo": "b2:shared:b", "password_file": str(pw)}]}],
          "backup_jobs": [], "backrest_jobs": [], "syncs": [],
          "repo_sizes": {**{f"restic:plan{i}": {"bytes": 400 * 10 ** 9, "time": now, "history": []} for i in range(3)},
                         "restic:two": {"bytes": 50 * 10 ** 9, "time": now, "history": []}}}
    assert BM.place_usage(st, "b2:shared")["used"] == 500 * 10 ** 9          # 400 once + 50 at a + 50 at b
    st["dest_limits"] = {"b2:shared": 400 * 10 ** 9}
    tries = []
    monkeypatch.setattr(BM, "send_notifications", lambda *a, **k: tries.append(1) or ["discord: no route to host"])
    BM.limit_alerts(st)
    BM.limit_alerts(st)
    assert len(tries) == 2 and not st["limit_alerted"].get("b2:shared")    # (not sent: tried again)
    monkeypatch.setattr(BM, "send_notifications", lambda *a, **k: tries.append(1) or k["report"].update(sent=1) or ["desktop: no session"])
    BM.limit_alerts(st)      # (one service has it: told)
    BM.limit_alerts(st)
    assert len(tries) == 3 and st["limit_alerted"]["b2:shared"] == 3


def test_measuring_never_rewrites_the_settings(tmp_path, monkeypatch):
    """Review of .249: the daily check writes what it measured into a file of its own — saving the whole settings
    file from its copy (loaded up to an hour earlier) would undo a job added in the app meanwhile."""
    st = BM.load_state()
    st["restic_jobs"] = [{"name": "added-meanwhile", "source": "/a", "repo": "/r"}]
    BM.save_state(st)
    timer = {"repo_sizes": {"restic:x": {"bytes": 5, "time": time.time(), "history": []}},
             "src_sizes": {}, "limit_alerted": {"b2:b": 2}}
    BM.save_measured(timer)
    back = BM.load_state()
    assert back["restic_jobs"] == [{"name": "added-meanwhile", "source": "/a", "repo": "/r"}]
    assert back["repo_sizes"]["restic:x"]["bytes"] == 5 and back["limit_alerted"] == {"b2:b": 2}
    back["repo_sizes"]["restic:x"] = {"bytes": 1, "time": 1.0, "history": []}    # an older copy, saved by the app
    BM.save_state(back)
    assert BM.load_state()["repo_sizes"]["restic:x"]["bytes"] == 5           # (the newer measurement wins)
    assert oct(BM.MEASURED_FILE.stat().st_mode & 0o777) == "0o600"


def test_measuring_reaches_cloud_repos_without_a_lock_or_a_prompt(tmp_path, monkeypatch):
    """Review of .249: B2/S3 keys live in the repository's env file (they were never given: never measured); an
    encrypted rclone config never asks (a timer would wait for ever); --no-lock (a prune waits for no one)."""
    envf = tmp_path / "b2.env"
    envf.write_text("B2_ACCOUNT_ID=id\nB2_ACCOUNT_KEY=k3y\n")
    pw = tmp_path / "pw"
    pw.write_text("x")
    seen = {}

    def run(cmd, **k):
        seen.update(cmd=cmd, env=k.get("env"), timeout=k.get("timeout"))
        return BM.subprocess.CompletedProcess(cmd, 0, stdout='{"total_size": 123}', stderr="")
    monkeypatch.setattr(BM.subprocess, "run", run)
    job = {"name": "p", "source": "/s", "sources": ["/s"], "repo": "b2:b:p", "password_file": str(pw),
           "env_file": str(envf)}
    assert BM.measure_repo_size("restic", job, timeout=300) == 123
    assert seen["cmd"][:3] == ["restic", "--no-lock", "stats"] and seen["timeout"] == 300
    assert seen["env"]["B2_ACCOUNT_KEY"] == "k3y" and seen["env"]["RCLONE_ASK_PASSWORD"] == "false"
    assert "k3y" not in " ".join(seen["cmd"])
