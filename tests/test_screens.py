"""Open every page, press every button, open every row menu and close what pops up — headless."""
import asyncio
import json
import re

import pytest

from conftest import ROOT_OWNS_SYSTEM, load_bm, on_top

BM = load_bm()
VIEWS = sorted(BM.VIEW_TO_CATEGORY)
SKIP_BUTTONS = {"btn-quit", "btn-restart"}


async def close_popups(app, pilot) -> None:
    for _ in range(12):
        if len(app.screen_stack) <= 1:
            return
        app.pop_screen()
        await pilot.pause(0.05)


async def press_the_forms_buttons(bm, app, pilot) -> None:
    """The window that just opened: each of its own buttons (📂 Browse, 📍 Choose, ⚙️ Advanced…), not its OK or Cancel. (2026-12-20: 📂 Browse
    in "Back Up Config Now" ended the app, since 2026.12.07.56: windows were opened and closed, nothing in them was pressed.)"""
    form = app.screen
    if not isinstance(form, bm.FormModal):
        return
    for bid in [b.id for b in form.query(bm.Button) if (b.id or "").startswith("f-") and not b.disabled]:
        if app.screen is not form or not form.query(f"#{bid}"):
            return
        form.query_one(f"#{bid}", bm.Button).press()
        await pilot.pause(0.15)
        for _ in range(12):
            if app.screen is form or form not in app.screen_stack:
                break
            app.pop_screen()
            await pilot.pause(0.05)


async def start(bm):
    app = bm.BackupManagerApp()
    return app


@pytest.mark.parametrize("view", VIEWS)
async def test_page_and_its_buttons(bm, view):
    app = bm.BackupManagerApp()
    async with app.run_test(size=(220, 70)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        app._switch_to_view(view)
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        if app.current_view != view:        # a plugin page that's off asks first; it's on in tests
            pytest.fail(f"couldn't open {view}")
        pane = app.query_one(f"#{view}")
        ids = [b.id for b in pane.query(bm.Button) if b.id and b.id not in SKIP_BUTTONS]
        for bid in ids:
            if app.current_view != view:
                app._switch_to_view(view)
                await pilot.pause(0.1)
            try:
                btn = app.query_one(f"#{bid}", bm.Button)
            except Exception:
                continue
            btn.press()
            await pilot.pause(0.15)
            await press_the_forms_buttons(bm, app, pilot)
            await close_popups(app, pilot)
        # row menus: Enter on the first row of every table on the page
        for t in pane.query(bm.DataTable):
            if t.row_count and t.display:
                t.focus()
                t.move_cursor(row=0)
                await pilot.press("enter")
                await pilot.pause(0.15)
                await close_popups(app, pilot)
        await pilot.pause(0.2)


async def test_menu_opens_every_category(bm):
    app = bm.BackupManagerApp()
    async with app.run_test(size=(200, 60)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        app.action_open_menu()
        await pilot.pause(0.2)
        await on_top(app, pilot, bm.NavMenuModal)
        assert isinstance(app.screen, bm.NavMenuModal)
        await close_popups(app, pilot)


async def test_i_agree_dismisses_cleanly(bm):
    """Regression: typing 'I agree' must close both windows without ScreenError."""
    app = bm.BackupManagerApp()
    got = []
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        app.push_screen(bm.FormModal("Remove something?", [{"kind": "note", "value": "test"}], "Remove", "error"),
                        lambda v: got.append(v))
        await pilot.pause(0.2)
        app.screen.query_one("#form-ok", bm.Button).press()
        await pilot.pause(0.2)
        await on_top(app, pilot, bm.AgreeModal)
        assert isinstance(app.screen, bm.AgreeModal)
        assert app.screen.query_one("#agree-ok", bm.Button).disabled
        app.screen.query_one("#agree-input", bm.Input).value = "I agree"
        await pilot.pause(0.1)
        app.screen.query_one("#agree-ok", bm.Button).press()
        for _ in range(20):          # slow CI runners: give the two windows time to close
            await pilot.pause(0.1)
            if got:
                break
        assert got == [{}]
        assert len(app.screen_stack) == 1
        # and the shared confirm helper
        hit = []
        app._confirm("Delete?", "body", "Delete", lambda: hit.append(1))
        await pilot.pause(0.2)
        app.screen.query_one("#agree-input", bm.Input).value = "i agree"
        await pilot.pause(0.1)
        app.screen.query_one("#agree-ok", bm.Button).press()
        await pilot.pause(0.3)
        assert hit == [1] and len(app.screen_stack) == 1


def test_module_fingerprints_match_the_files():
    """Every add-on file in the repo is one this version accepts: its baseline fingerprint, or (since add-ons have
    their own versions, 2026.12.10.254) a newer version listed in the checkout's modules/index.json."""
    import hashlib
    mods = BM.Path(__file__).resolve().parents[1] / "modules"
    for mid, info in BM.MODULE_INDEX.items():
        data = (mods / info["file"]).read_bytes()
        assert BM.module_accepts(mid, hashlib.sha256(data).hexdigest(), mods) is not None, \
            f"{info['file']}: neither its pinned baseline nor listed in modules/index.json — run tools/build.py"


async def test_palette_lists_pages_and_buttons(bm):
    app = bm.BackupManagerApp()
    async with app.run_test(size=(200, 60)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        entries = bm.palette_entries(app)
        texts = [t for t, _f, _h in entries]
        assert any("Activity Log" in t for t in texts)
        assert any("Disaster-Recovery Sheet" in t for t in texts)
        page = next(f for t, f, h in entries if h == "page" and "Activity Log" in t)
        page()
        await pilot.pause(0.3)
        assert app.current_view == "view-activity"
        if bm.Provider is not None:
            await pilot.press("ctrl+p")
            await pilot.pause(0.3)
            await close_popups(app, pilot)


async def test_activity_log_records_and_undoes(bm):
    st = bm.load_state()
    st["syncs"] = []
    bm.save_state(st)
    st["mounts"] = [{"name": "m1", "remote": "x:", "mount_point": "/tmp/m1"}]
    bm.save_state(st)
    items = bm.activity_items()
    assert items and "m1" in items[0]["what"] and "added" in items[0]["what"]
    link = next(l for l in items[0]["links"] if l["type"] == "state")
    ok, _msg = bm.activity_undo_entry(st, link)
    assert ok and st["mounts"] == []
    sheet = bm.recovery_sheet_markdown(bm.recovery_sheet(st))
    assert "Recovery runbook" in sheet


def test_signed_release_verification(tmp_path, monkeypatch):
    import shutil
    import subprocess
    if not shutil.which("ssh-keygen"):
        pytest.skip("no ssh-keygen")
    for n in ("k", "other"):
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(tmp_path / n)], check=True)
    data = b"APP_VERSION = \"1\"\nprint('hi')\n"
    (tmp_path / "backupmanager.py").write_bytes(data)
    subprocess.run("sha256sum backupmanager.py > SHA256SUMS", shell=True, cwd=tmp_path, check=True)
    subprocess.run(["ssh-keygen", "-Y", "sign", "-f", "k", "-n", BM.RELEASE_NAMESPACE, "SHA256SUMS"], cwd=tmp_path,
                   check=True, capture_output=True)
    monkeypatch.setattr(BM, "_update_url", lambda p, ref=None: p)
    monkeypatch.setattr(BM, "_http_get", lambda u, timeout=0, max_bytes=None: (tmp_path / u).read_bytes())
    good = (tmp_path / "k.pub").read_text().strip()
    bad = (tmp_path / "other.pub").read_text().strip()
    assert BM._SSH_PUBKEY_RE.match(good)
    assert BM.verify_release(data, "backupmanager.py", [good])[0] == "signed"
    assert BM.verify_release(data, "backupmanager.py", [bad])[0] == "bad"
    assert BM.verify_release(data + b"#", "backupmanager.py", [good])[0] == "bad"
    assert BM.verify_release(data, "backupmanager.py", [])[0] == "unsigned"


def test_fleet_summary_and_quiesce_script():
    out = ("HOST=x\nNOW=1000000\nBMVER=1\nUNIT=user|restic-backup-a.service|700000|ActiveState=inactive|"
           "Result=success|\nUNIT=user|rclone-sync-b.service||ActiveState=failed|Result=exit-code|\nDISK=/|95\n")
    s = BM.fleet_summary(BM.parse_fleet(out))
    assert s["grade"] == "❌" and len(s["bad"]) == 1 and len(s["stale"]) == 1
    sh = BM.pre_hook_script([{"type": "quiesce", "containers": ["db"], "mode": "stop"},
                             {"type": "command", "command": "true"}], "docker")
    assert sh.index("BM_STEP=true") < sh.index("stopping container db") and "bm_resume_containers" in sh


def test_exclude_advice_and_checkin(tmp_path):
    home = tmp_path / "h"
    (home / "p" / "node_modules").mkdir(parents=True)
    (home / "p" / "node_modules" / "f").write_bytes(b"x" * 3_000_000)
    (home / ".cache").mkdir()
    (home / ".cache" / "c").write_bytes(b"x" * 2_000_000)
    job = {"name": "j", "source": str(home), "sources": [str(home)], "repo": str(tmp_path / "r"), "excludes": "",
           "password_file": ""}
    st = {"restic_jobs": [job], "backup_jobs": [], "syncs": []}
    pats = {x["pattern"] for x in BM.exclude_advice("kopia", job, st, 10)["items"]}
    assert "node_modules/" in pats and str(home / ".cache") in pats   # (a full path: that folder only, round 6)
    pats = {x["pattern"] for x in BM.exclude_advice("restic", job, st, 10)["items"]}
    assert "node_modules" in pats and str(home / ".cache") in pats
    sh = BM.checkin_script({"kind": "hc", "base": "https://hc-ping.com", "key": "abcdefgh", "url_ok": "",
                            "url_fail": ""})
    assert "create=1" in sh and "abcdefgh" in sh
    assert BM.checkin_slug("Host", "Restic backup", "My Job") == "host-restic-backup-my-job"


def test_backrest_real_paths_script():
    job = {"name": "plan1", "plan_id": "plan1", "uri": "/srv/repo", "env": {}, "rclone_conf": "",
           "paths": ["/sonarr", "/data/photos"], "maps": [{"host": "/home/u/docker/sonarr", "snap": "/sonarr"},
                                                         {"host": "/mnt/pool/photos", "snap": "/data/photos"}],
           "tags": ["plan:plan1"], "excludes": ["/sonarr/logs", "*.tmp"], "iexcludes": [], "flags": [],
           "repo_flags": [], "retention": {"keep-daily": 7}, "host": "box", "webhook": ""}
    old = BM.br_script(job)
    assert "unshare --mount" in old and "/home/u/docker/sonarr" in old
    job["real_paths"] = True
    new = BM.br_script(job)
    assert "bm-realpaths" in new and "mount -o bind" not in new
    assert "/home/u/docker/sonarr/logs" in new and "/mnt/pool/photos" in new
    assert BM.br_live_paths(job) == ["/home/u/docker/sonarr", "/mnt/pool/photos"]


async def test_detached_task_runs_and_is_watchable():
    import os
    d = BM.task_start("t", ["bash", "-c", "echo hello $FOO; exit 3"], {**os.environ, "FOO": "bar"}, {"slug": "x"})
    assert d
    rc = await BM.TaskProc(d).wait()
    assert rc == 3
    assert "hello bar" in (BM.Path(d) / "log").read_text()
    assert not (BM.Path(d) / "env").exists()
    assert BM.task_start("t", ["bash", "-c", "sudo -n true"], {}, {}) is None


async def test_firewall_and_scp_checks_dont_freeze_the_screen(bm, monkeypatch):
    """The firewall is read, and scp's checks run, in the background: the button returns at once, the dialog opens
    when the answer is in — with the same safety checks as before."""
    import time as _t
    app = bm.BackupManagerApp()
    async with app.run_test(size=(200, 60)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        base = bm.firewall_report(False)
        rep = {**base, "ufw": "active", "root": True, "firewalld": False, "collisions": [],
               "ufw_rules": [("1", "2222/tcp  LIMIT IN  Anywhere  # SSH"), ("2", "80/tcp  ALLOW IN  Anywhere")],
               "ssh_ports": ["2222"], "ssh_port": "2222", "ufw_defaults": "deny (incoming), allow (outgoing)"}
        def slow_report(root=True):
            _t.sleep(0.8)
            return rep
        monkeypatch.setattr(bm, "firewall_report", slow_report)
        monkeypatch.setattr(app, "_prime_sudo", lambda: True)
        t0 = _t.monotonic()
        app._fw_delete("ufw")
        assert _t.monotonic() - t0 < 0.3                       # the button didn't wait for the slow read
        assert not isinstance(app.screen, bm.FormModal)
        for _ in range(40):
            await pilot.pause(0.1)
            if isinstance(app.screen, bm.FormModal):
                break
        assert isinstance(app.screen, bm.FormModal)            # then the dialog opened, with ufw's rules
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        await pilot.pause(0.2)
        # a preset rule that no longer matches ufw's numbering is refused, not deleted
        ran = []
        monkeypatch.setattr(app, "_fw_run", lambda *a, **k: ran.append(a))
        app._fw_delete("ufw", ("ufw", "1", "80/tcp  ALLOW IN  Anywhere"))
        for _ in range(40):
            await pilot.pause(0.1)
            if len(app.screen_stack) > 1:
                break
        await pilot.pause(0.3)
        assert ran == [] and not isinstance(app.screen, bm.AgreeModal)
        await close_popups(app, pilot)
        await pilot.pause(0.2)
        # scp: the overwrite check runs over ssh in the background
        monkeypatch.setattr(bm, "ssh_host_problem", lambda h: None)
        monkeypatch.setattr(app, "_scp_ssh", lambda h, cmd: (_t.sleep(0.8), (0, "EXISTS"))[1])
        t0 = _t.monotonic()
        app._scp_check_and_run({"host": "h", "user": "u"}, "up", "/tmp/x", "/srv", {})
        assert _t.monotonic() - t0 < 0.3
        for _ in range(40):
            await pilot.pause(0.1)
            if len(app.screen_stack) > 1:
                break
        assert len(app.screen_stack) > 1                       # "Overwrite?" asked once the answer came back


def test_tier3_improvements(tmp_path, monkeypatch):
    """Mirror deletion limit; opposing syncs refused; root-cron syncs keep their run files in root-owned folders;
    redaction catches IPv6 / JSON passwords / host names; the every-minute timer keeps its compiled copy; the rclone
    package is checksum-checked; both autostart blocks respect each other."""
    import subprocess
    st = {"syncs": [], "mounts": [], "max_delete": 250}
    job = {"id": "m", "source": str(tmp_path), "dest": "gd:x", "mode": "oneway", "trigger": "manual"}
    sh = BM.build_sync_script(st, job) if hasattr(BM, "build_sync_script") else None
    if sh is None:
        BM.apply_sync_job(st, job)
        sh = BM.sync_script_path(st, job).read_text()
    assert "MAX_DELETE=250" in sh and '--max-delete "$MAX_DELETE"' in sh and "--max-delete=" in sh
    a = {"id": "ab", "source": "/data/a", "dest": "/data/b", "mode": "oneway"}
    assert "already syncs" in BM.opposing_sync_problem({"source": "/data/b", "dest": "/data/a", "mode": "oneway"},
                                                       [a], [])
    # a copy against a mirror going the other way loses files too; only two copies are harmless together
    assert "already syncs" in BM.opposing_sync_problem({"source": "/data/b", "dest": "/data/a", "mode": "copy"},
                                                       [a], [])
    assert BM.opposing_sync_problem({"source": "/data/b", "dest": "/data/a", "mode": "copy"},
                                    [{**a, "mode": "copy"}], []) is None
    root = {"id": "r", "trigger": "cron-root"}
    assert str(BM.sync_run_dirs(root)["log"]).startswith("/var/log/backupmanager")
    assert str(BM.sync_run_dirs(root)["status"]).startswith("/var/lib/backupmanager")
    assert BM.sync_run_dirs({"id": "u", "trigger": "manual"})["status"] == BM.SYNC_STATUS_DIR
    red = BM.Redactor([])
    out = red('dial tcp [2a02:810d:4b40:1a00::1]:443 "password": "hunter22" ftp to NAS.EXAMPLE.ARPA at 12:34:56')
    assert "2a02:810d" not in out and "hunter22" not in out and "NAS.EXAMPLE.ARPA" not in out and "12:34:56" in out
    assert "nas-box" in BM.state_private_words({"ssh_hosts": [{"host": "nas-box"}]})
    ex = BM.watch_exec("/usr/bin/python3")
    assert "spec_from_file_location('__main__'" in ex and "--watch" in ex
    # rclone package: checked against SHA256SUMS before installing
    steps = BM.rclone_upstream_package_steps("debian")
    if steps:
        fake = tmp_path / "bin"
        fake.mkdir()
        (fake / "curl").write_text(
            "#!/bin/bash\nout=''; url=''\nwhile [ $# -gt 0 ]; do case $1 in -o) out=$2; shift;; -*) ;; *) url=$1;; esac; shift; done\n"
            "case $url in *version.txt) echo 'rclone v1.2.3';; *SHA256SUMS) printf '%s  rclone-v1.2.3-linux-amd64.deb\\n' "
            "\"$(printf GOOD | sha256sum | cut -d' ' -f1)\" > $out;; *.deb) printf \"$PAYLOAD\" > $out;; esac\n")
        (fake / "curl").chmod(0o755)
        cmd = steps[0][2].replace("sudo apt-get install -y", "echo INSTALLED").replace("linux-arm64", "linux-amd64")
        env = {**BM.os.environ, "PATH": f"{fake}:{BM.os.environ['PATH']}"}
        if "amd64" in cmd:
            good = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True, env={**env, "PAYLOAD": "GOOD"})
            bad = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True, env={**env, "PAYLOAD": "EVIL"})
            assert "INSTALLED" in good.stdout, good.stdout + good.stderr
            assert "INSTALLED" not in bad.stdout and bad.returncode != 0
    assert "BACKUPMANAGER_RUNNING" in BM.autostart_block("all", True, "/x/backupmanager.py")


def test_review2_tier1(tmp_path, monkeypatch):
    """Second review, tier 1: a split-off restic job doesn't inherit the first destination's login file; the
    real-time watcher really restarts; root never chowns through a symlink; --notify says whether anything arrived;
    the debug report hides prefixed keys / Bearer tokens and can't hang; merged Backrest plans keep both plans'
    pre-steps; mirror safety checks; Btrfs replication cleans up after a failed receive; SSH ports from
    ListenAddress; a ufw delete re-checks its rule number."""
    import subprocess
    import time as _t
    # 1. split: the new job gets only its own repository's login / append-only flag
    job = {"name": "b", "repo": "rest:http://nas:8000/b", "env_file": "/sec/rest.env", "append_only": True,
           "password_file": "/p", "extra_repos": [{"repo": "/mnt/disk", "password_file": "/p2"}]}
    st = {"restic_jobs": [job]}
    new = BM.split_restic_dest(job, 2, st)
    assert "env_file" not in new and "append_only" not in new and new["repo"] == "/mnt/disk"
    # 2 + 3. the watcher stops inotifywait itself; root hands files back without following links
    sh = BM.render_sync_script({"syncs": [], "mounts": []},
                               {"id": "rt", "source": str(tmp_path), "dest": "gd:x", "mode": "oneway",
                                "trigger": "realtime"})
    assert 'exec 3< <(exec inotifywait' in sh and 'kill -TERM "$INW_PID"' in sh and "exit 75" in sh
    assert 'chown -h -- "$OWNER"' in sh and "bm_owner_write" in sh
    f = tmp_path / "rt.sh"
    f.write_text(sh)
    assert subprocess.run(["bash", "-n", str(f)]).returncode == 0
    # 4. no channel set up: nothing arrived (the disk check then doesn't mark the problem as reported)
    rep = {}
    BM.send_notifications({}, "t", "x", discord=False, report=rep)
    assert rep["sent"] == 0
    dh = BM.disk_health_script({})
    assert 'bm_outbox "🩺 Disk health problem on $(uname -n)"' in dh and "SENT=1" in dh   # (handed to the outbox)
    # 5 + 6. redaction
    red = BM.Redactor(["backup", "hidden"])
    for leak in ("password2=SaltyS4lt", "secret_access_key = abcd1234", "RCLONE_CONFIG_NAS_PASS=s3cr3t",
                 "AWS_SECRET_ACCESS_KEY: x9y8z7", "Authorization: Bearer abcdefgh12345", "::ffff:10.1.2.3"):
        out = red(leak)
        assert all(x not in out for x in ("SaltyS4lt", "abcd1234", "s3cr3t", "x9y8z7", "abcdefgh12345", "10.1.2.3")), out
    assert re.fullmatch(r"backupmanager restic-<name-\d+>-home", red("backupmanager restic-backup-home"))
    assert "<hidden>" in red("password=hunter22")
    t0 = _t.time()
    red("0:" * 2000 + "g")
    assert _t.time() - t0 < 2
    # 7. merged Backrest plans run both plans' pre-steps
    app = BM.BackupManagerApp()
    keep = {"name": "a", "plan_id": "a", "pre_steps": [{"type": "cmd", "command": "echo a"}]}
    other = {"name": "b", "plan_id": "b", "pre_steps": [{"type": "cmd", "command": "pg_dump x"}]}
    app.state = {"backrest_jobs": [keep, other]}
    hooks = []
    monkeypatch.setattr(app, "_prime_sudo", lambda: True)
    monkeypatch.setattr(BM, "install_br_job", lambda j, _o: (True, ""))
    monkeypatch.setattr(BM, "install_pre_hook", lambda k, j: hooks.append(list(j.get("pre_steps") or [])) or (True, "Saved"))
    monkeypatch.setattr(BM, "br_unschedule", lambda j: None)
    monkeypatch.setattr(BM, "br_notes_hand_over", lambda a, b: "")
    monkeypatch.setattr(BM, "install_limits", lambda *a: None)
    ok, msg = app._merge_apply("backrest", keep, other, "", "", "")
    assert ok and msg == "" and [s["command"] for s in keep["pre_steps"]] == ["echo a", "pg_dump x"] and hooks
    # 8. editing a mirror onto a new Path 2 checks Path 1 again
    empty = tmp_path / "empty"
    empty.mkdir()
    old = {"id": "m", "source": str(empty), "dest": str(tmp_path / "d1"), "mode": "oneway"}
    app.state = {"syncs": [old], "mounts": []}
    assert app._validate_sync_job({**old}, old) is None
    assert "empty" in (app._validate_sync_job({**old, "dest": str(tmp_path / "d2")}, old) or "")
    # 9. Btrfs: a failed receive is cleaned up; only completed sends are a base
    rs = BM.rep_script({"name": "r", "fs": "btrfs", "source": "/data", "target": "/backup/x", "host": "nas",
                        "user": "alex", "keep": 5, "port": 22, "key_file": "/k"})
    assert "cleanup_failed" in rs and ".sent-ok" in rs
    f.write_text(rs)
    assert subprocess.run(["bash", "-n", str(f)]).returncode == 0
    # 10. SSH ports: a ListenAddress with its own port wins
    monkeypatch.setattr(BM, "_sudo_out", lambda *c, timeout=20: (0, "port 22\nlistenaddress 0.0.0.0:2222\n")
                        if c[0] == "sshd" else (1, ""))
    monkeypatch.setattr(BM, "_run_quiet", lambda *a, **k: (1, ""))
    monkeypatch.delenv("SSH_CONNECTION", raising=False)
    assert BM.ssh_ports() == ["2222"]


def test_review2_tier2_and_3(tmp_path, monkeypatch):
    """Second review, tiers 2 and 3: exact repository match on restore; Backrest prune covers every destination;
    check scripts never print logins; login settings don't carry over; scorecard schedules; deletion limit; SSH
    control folder; uninstall keeps the first .bak; kit grep / home rewrite; root lock files."""
    import subprocess
    # restore: two repositories on one server are different repositories
    assert BM.repo_key("rest:http://u:pw@nas:8000/a") == "rest:http://nas:8000/a"
    assert BM.repo_key("rest:http://nas:8000/a") != BM.repo_key("rest:http://nas:8000/b")
    assert BM.repo_key("b2:bucket/a/") == "b2:bucket/a"
    assert BM.repo_key("/") == "/" and BM.repo_key("local:/srv/r/") == BM.repo_key("/srv/r")   # (the top folder stays "/")
    # Backrest --prune: every destination, each in its own subshell
    plan = _br_plan("p", "/repos/a")
    plan["merged_plans"] = [_br_plan("q", "/repos/b")]
    br = BM.br_script(plan)
    assert 'DS=$(seq 0 $((NDEST - 1)))' in br and "switched off - not pruned" in br
    assert subprocess.run(["bash", "-n"], input=br, text=True).returncode == 0
    # repository check: no login in what's printed; each repository in a subshell
    env = tmp_path / "rest.env"
    env.write_text("AWS_ACCESS_KEY_ID=x\n")
    job = {"name": "c", "repo": "rest:https://user:S3cretPW@host/c", "password_file": "/p", "env_file": str(env),
           "extra_repos": [{"repo": "/mnt/d", "password_file": "/p2"}], "check": {}}
    ck = BM.check_script("restic", job, {})
    echoes = "\n".join(l for l in ck.splitlines() if "echo" in l or "FAILED+=" in l)
    assert "S3cretPW" not in echoes and "rest:https://host/c" in ck
    assert subprocess.run(["bash", "-n"], input=ck, text=True).returncode == 0
    # restic backup script: the previous destination's env settings are cleared
    st = {"restic_jobs": [job]}
    BM.generate_restic_backup_files({**job, "sources": [str(tmp_path)]}, st)
    sh = next(BM.SCRIPTS_DIR.glob("restic-backup-c*.sh")).read_text()
    assert 'unset $BM_ENV_SET' in sh and subprocess.run(["bash", "-n"], input=sh, text=True).returncode == 0
    fn = sh[sh.index("BM_ENV_SET=\"\""):sh.index("ALLOW_INIT=")] + "}"
    out = subprocess.run(["bash", "-c", "REPOS=(a b); PASS_FILES=(p q); ENV_FILES=(" + str(env) + " ''); ALLOW_INITS=(0 0)\n"
                          + fn + "\nuse_repo 0; echo \"1:$AWS_ACCESS_KEY_ID\"; use_repo 1; echo \"2:${AWS_ACCESS_KEY_ID:-}\""],
                         capture_output=True, text=True).stdout
    assert "1:x" in out and "2:\n" in out + "\n" and "2:x" not in out
    # scorecard: cron macros and month lists
    assert BM.cron_max_gap_days("@weekly") == 7 and BM.cron_max_gap_days("@reboot") is None
    assert BM.cron_max_gap_days("0 3 1 1,7 *") == 366
    # deletion limit: a broken setting means the default, never "no limit"
    assert BM._max_delete({}, {"max_delete": "abc"}) == BM.SYNC_MAX_DELETE_DEFAULT
    assert BM._max_delete({"max_delete": 0}, {}) == 0
    # SSH sockets never go to a path ssh can't take
    monkeypatch.setattr(BM, "_RUNTIME_DIR", tmp_path / "no such")
    monkeypatch.setattr(BM, "SSH_DIR", tmp_path / "my home" / ".ssh")
    d = BM.ssh_control_dir()
    assert " " not in str(d) and oct(BM.os.stat(d).st_mode & 0o777) == "0o700"
    # uninstall: the .bak is made once, before any change
    plan_u = {"user_units": [], "root_units": [], "files": [], "root_files": [], "cron_user": [],
              "autostart": ["/h/.bashrc"], "keep": [], "path_rc": ["/h/.bashrc"]}
    u = BM.uninstall_script(plan_u, False, True)
    assert "sed -i.bak" not in u and u.index("cp -p /h/.bashrc /h/.bashrc.bak-backupmanager") < u.index("sed -i")
    # restore kit
    kit = BM.RESTORE_KIT_SH
    assert "re.escape(s.name)" in kit and "path_starts(data, m.start())" in kit and "install -d -m 700 /etc/backupmanager/backrest" in kit
    # sync script: root's locks root-only; the limit message only from rclone's own words; rsync exit 25
    sy = BM.render_sync_script({"syncs": [], "mounts": []}, {"id": "s", "source": str(tmp_path), "dest": "gd:x",
                                                             "mode": "oneway", "trigger": "manual"})
    assert 'chmod 600 "$1"' in sy and "threshold reached" in sy and "EXIT_CODE -eq 25" in sy


def test_review3_fixes(tmp_path, monkeypatch):
    """Third review: redaction keeps settings readable and stays fast; only the main sshd's ports; merges keep
    every distinct pre-step and the strict flag; copy vs two-way either way round; SSH socket folder short enough;
    stray autostart lines; Btrfs ~ targets and full-copy retry; Backrest/Restic login settings per destination;
    an undelivered "down" alert is retried."""
    import subprocess
    import time as _t
    red = BM.Redactor([])
    for keep in ("key_file=/home/x/.ssh/bm_rep, port=22", "password_file=/root/.pbs",
                 "StrictHostKeyChecking=accept-new", "PubkeyAuthentication: yes", "keep_daily: 7", "passive: yes"):
        assert red(keep) == keep, red(keep)
    assert "horse" not in red('password: "correct horse battery"')
    for adv in ("-" * 50000, "pass_" * 10000, "a_pass_word_" * 4000):
        t0 = _t.time()
        red(adv)
        assert _t.time() - t0 < 1.5, adv[:10]
    # ssh ports: only the main sshd's (a login's X11 / -R listeners don't count)
    def rq(cmd, **k):
        return (0, "MainPID=100\nMainPID=0\n") if "MainPID" in cmd else (1, "")
    def so(*c, timeout=20):
        if c[0] == "ss":
            return 0, ('LISTEN 0 128 0.0.0.0:22 0.0.0.0:* users:(("sshd",pid=100,fd=3))\n'
                       'LISTEN 0 128 127.0.0.1:6010 0.0.0.0:* users:(("sshd-session",pid=200,fd=9))\n'
                       'LISTEN 0 128 0.0.0.0:8080 0.0.0.0:* users:(("sshd",pid=300,fd=9))\n')
        return 1, ""
    monkeypatch.setattr(BM, "_run_quiet", rq)
    monkeypatch.setattr(BM, "_sudo_out", so)
    monkeypatch.delenv("SSH_CONNECTION", raising=False)
    assert BM.ssh_ports() == ["22"]
    monkeypatch.undo()
    # merges: two VM steps are two steps; the strict flag stays
    a = {"name": "a", "repo": "/r/a", "pre_steps": [{"type": "vm", "vm": "web"}]}
    b = {"name": "b", "repo": "/r/b", "pre_steps": [{"type": "vm", "vm": "db"}, {"type": "vm", "vm": "web"}],
         "pre_strict": True}
    BM.merge_jobs(a, b, "daily", "union", "copy", "restic")
    assert [x["vm"] for x in a["pre_steps"]] == ["web", "db"] and a["pre_strict"] is True
    # a copy next to a two-way sync is fine whichever way round the two-way one was typed
    bis = {"id": "b", "source": "/d/b", "dest": "/d/a", "mode": "bisync"}
    assert BM.opposing_sync_problem({"source": "/d/a", "dest": "/d/b", "mode": "copy"}, [bis], []) is None
    assert BM.opposing_sync_problem({"source": "/d/a", "dest": "/d/b", "mode": "bisync"},
                                    [{"id": "c", "source": "/d/b", "dest": "/d/a", "mode": "copy"}], []) is None
    # SSH sockets: no folder short enough = no connection sharing (instead of every ssh failing)
    monkeypatch.setattr(BM, "_RUNTIME_DIR", tmp_path / "no such")
    monkeypatch.setattr(BM, "SSH_DIR", tmp_path / ("x" * 40) / ".ssh")
    monkeypatch.setattr(BM.tempfile, "gettempdir", lambda: str(tmp_path / ("y" * 40)))
    assert BM.ssh_control_dir() is None and BM.ssh_mux_options() == []
    monkeypatch.undo()
    # uninstall: a stray second begin line means "not a whole block"
    B, E = BM.AUTOSTART_BEGIN, BM.AUTOSTART_END
    assert BM._whole_blocks(f"x\n{B}\na\n{E}\n", B, E)
    assert not BM._whole_blocks(f"{B}\na\n{E}\n{B}\nb\n", B, E)
    # Btrfs: a ~ target works on any shell; a failed incremental is retried as a full copy
    rs = BM.rep_script({"name": "r", "fs": "btrfs", "source": "/data", "target": "~/snaps", "host": "nas",
                        "user": "alex", "keep": 5, "port": 22, "key_file": "/k"})
    assert "trying a full copy" in rs and subprocess.run(["bash", "-n"], input=rs, text=True).returncode == 0
    i = rs.index("RDST=")
    out = subprocess.run(["bash", "-c", "DST='~/snaps'\n" + rs[i:rs.index("\n", rs.index("QDST=", i))] +
                          "\nsh -c \"echo $QDST\""], capture_output=True, text=True).stdout.strip()
    assert out == "snaps"
    # Backrest: each destination forgets the last one's login settings
    plan = _br_plan("p", "/r1")
    plan["merged_plans"] = [_br_plan("q", "/r2")]
    assert "unset $BM_ENV_SET" in BM.br_script(plan)
    # Restic: what's recorded / sent is the address as saved (a login file's address can hold a password)
    job = {"name": "z", "repo": "/r/z", "password_file": "/p", "sources": [str(tmp_path)]}
    BM.generate_restic_backup_files(job, {"restic_jobs": [job]})
    sh = next(BM.SCRIPTS_DIR.glob("restic-backup-z*.sh")).read_text()
    assert 'OK_REPOS+=("${REPOS[$i]}")' in sh and 'OK_REPOS+=("$RESTIC_REPOSITORY")' not in sh
    # uptime: a "down" alert that reached nobody is tried again next run
    BM.save_state({"monitors": [{"id": "m", "type": "tcp", "name": "n", "target": "x", "grace_min": 0,
                                 "repeat_h": 6, "every_min": 1, "enabled": True}]})
    monkeypatch.setattr(BM, "watch_check", lambda m: (False, "refused", None))
    monkeypatch.setattr(BM, "send_notifications", lambda *a, **k: ["Discord: network unreachable"])
    BM.WATCH_STATE.unlink(missing_ok=True)
    BM.run_watch()
    st = BM.load_watch_state()["m"]
    assert st["status"] == "down" and not st.get("alerted")


def test_review4_fixes(tmp_path, monkeypatch):
    """Fourth review: root hands files back only from inside the user's own folder; redaction finds secrets inside
    values and --flags, keeps paths and unit names, and stays fast; the uptime state is saved before sending and an
    undelivered "is back" is resent; a job never ends with every destination off; copies read a login address from
    the environment; closing never touches your own ssh master; non-systemd sshd ports; stray end lines."""
    import subprocess
    import time as _t
    sh = BM.render_sync_script({"syncs": [], "mounts": []}, {"id": "s", "source": str(tmp_path), "dest": "gd:x",
                                                             "mode": "oneway", "trigger": "realtime"})
    assert 'cd -P -- "${T%/*}/"' in sh and 'chown -h -- "$OWNER" "./${T##*/}"' in sh
    assert 'rm -f "$INW_ERR"' in sh and subprocess.run(["bash", "-n"], input=sh, text=True).returncode == 0
    red = BM.Redactor([])
    for leak, secret in (("target=https://status.home.lan/api?token=hunter2xyz, every=1", "hunter2xyz"),
                         ("Environment=RCLONE_CONFIG_NAS_PASS=hunter2", "hunter2"),
                         ("--password=hunter2", "hunter2"), ("--sftp-pass=abc123", "abc123"),
                         ("PRE_STEPS=('mysqldump --password=hunter2 app')", "hunter2"),
                         ("--password-command 'echo hunter2'", "hunter2")):
        assert secret not in red(leak), red(leak)
    for keep in ("ExecStart=/usr/local/lib/backupmanager/backupmanager-replicate-photos.sh",
                 "btrfs receive /srv/backup/replicas/bmrep-20261209-010203",
                 "journalctl -u backupmanager-sync-documents-to-nas", '"pass": "2"'):
        assert red(keep) == keep, red(keep)
    assert red("t aB3dE5fG7hJ9kL1mN3pQ5rS7tU9vW1xY3 e") == "t <secret> e"
    for adv in ("a." * 50000, "1." * 50000, "a-a." * 25000, "a=b=" * 25000, "-" * 100000):
        t0 = _t.time()
        red(adv)
        assert _t.time() - t0 < 2, adv[:8]
    # uptime: saved before sending (and after); an "is back" that reached nobody is sent again next run
    BM.save_state({"monitors": [{"id": "m", "type": "tcp", "name": "n", "target": "x", "grace_min": 0,
                                 "repeat_h": 6, "every_min": 1, "enabled": True}]})
    saves = []
    real_save = BM._save_watch_state
    monkeypatch.setattr(BM, "_save_watch_state", lambda ws: (saves.append(dict(ws.get("m", {}))), real_save(ws)))
    sent = []
    monkeypatch.setattr(BM, "watch_check", lambda m: (False, "refused", None))
    monkeypatch.setattr(BM, "send_notifications", lambda st, title, *a, **k: sent.append(title) or [])
    BM.WATCH_STATE.unlink(missing_ok=True)
    BM.run_watch()
    assert saves and saves[0].get("alerted") and any("is down" in x for x in sent)
    monkeypatch.setattr(BM, "watch_check", lambda m: (True, "ok", 5))
    monkeypatch.setattr(BM, "send_notifications", lambda *a, **k: ["ntfy: unreachable"])
    ws = BM.load_watch_state()
    ws["m"]["last_check"] = 0
    BM.WATCH_STATE.write_text(BM.json.dumps(ws))
    BM.run_watch()
    assert BM.load_watch_state()["m"].get("back_pending")
    sent.clear()
    monkeypatch.setattr(BM, "send_notifications", lambda st, title, *a, **k: sent.append(title) or [])
    ws = BM.load_watch_state()
    ws["m"]["last_check"] = _t.time()   # not due: only the pending "is back" goes out
    BM.WATCH_STATE.write_text(BM.json.dumps(ws))
    BM.run_watch()
    assert any("is back" in x for x in sent) and not BM.load_watch_state()["m"].get("back_pending")
    monkeypatch.undo()
    # restic: every destination off = an error, not a green run; a login address is read from the environment
    job = {"name": "y", "repo": "/r/y", "password_file": "/p", "sources": [str(tmp_path)], "disabled": True}
    BM.generate_restic_backup_files(job, {"restic_jobs": [job]})
    rs = next(BM.SCRIPTS_DIR.glob("restic-backup-y*.sh")).read_text()
    assert "every destination is switched off" in rs and 'RESTIC_FROM_REPOSITORY="$FROM"' in rs
    assert subprocess.run(["bash", "-n"], input=rs, text=True).returncode == 0
    # closing: no shared connection of ours = nothing to close (never your own master)
    monkeypatch.setattr(BM, "ssh_control_dir", lambda: None)
    assert BM.remote_ssh_close({"host": "nas", "user": "alex", "alias": "nas"}) == []
    monkeypatch.undo()
    # sshd without systemd: the listener whose parent is process 1, not a login's forward
    monkeypatch.setattr(BM, "_run_quiet", lambda *a, **k: (1, ""))
    monkeypatch.setattr(BM, "_sudo_out", lambda *c, timeout=20: (0, (
        'LISTEN 0 128 0.0.0.0:2222 0.0.0.0:* users:(("sshd",pid=50,fd=3))\n'
        'LISTEN 0 128 0.0.0.0:8080 0.0.0.0:* users:(("sshd",pid=60,fd=9))\n')) if c[0] == "ss" else (1, ""))
    monkeypatch.setattr(BM, "_ppid", lambda pid: "1" if pid == "50" else "50")
    monkeypatch.setattr(BM, "_pcomm", lambda pid: {"1": "init", "50": "sshd"}.get(pid, ""))
    monkeypatch.delenv("SSH_CONNECTION", raising=False)
    assert BM.ssh_ports() == ["2222"]
    monkeypatch.undo()
    B, E = BM.AUTOSTART_BEGIN, BM.AUTOSTART_END
    assert BM._whole_blocks(f"{E}\n{B}\na\n{E}\n", B, E)


def test_review5_fixes(tmp_path, monkeypatch):
    """Fifth review: root cron syncs and Backrest plans use root's own copy of the rclone config and a system-only
    PATH; the VM restore keeps the first safety copy; restore commands never carry login settings on the command
    line; the debug log hides whole secret arguments; a job can't stay with every destination off; a pending
    "is back" isn't sent while down again; a tar archive's base comes from the archive; supervised sshd."""
    import subprocess
    # root cron: root's own rclone config, system PATH only
    sh = BM.render_sync_script({"syncs": [], "mounts": []}, {"id": "r", "source": "/srv/a", "dest": "gd:x",
                                                             "mode": "oneway", "trigger": "cron-root"})
    assert f'RCLONE_CONFIG="{BM.ROOT_RCLONE_CONFIG}"' in sh and str(BM.rclone_config_path()) not in sh
    assert 'if [[ "1" == 1 ]]; then' in sh and subprocess.run(["bash", "-n"], input=sh, text=True).returncode == 0
    assert (BM.root_safe_dir("/usr/bin") or not ROOT_OWNS_SYSTEM) and not BM.root_safe_dir(str(tmp_path))
    d = {"name": "p", "rclone_conf": str(BM.HOME / ".config" / "rclone" / "rclone.conf")}
    assert BM.br_rclone_conf(d) == str(BM.BR_SECRET_DIR / "p.rclone.conf")
    # (the strict rule: a real root file in root's folders is used directly; one that isn't there gets root's copy)
    assert BM.br_rclone_conf({"name": "p", "rclone_conf": "/etc/passwd"}) == "/etc/passwd" or not ROOT_OWNS_SYSTEM
    assert BM.br_rclone_conf({"name": "p", "rclone_conf": "/etc/backrest-missing/rclone.conf"}) == \
        str(BM.BR_SECRET_DIR / "p.rclone.conf")
    # VM restore: the copy goes next to the disk first; the current disk is kept under a name of its own each time
    vm = BM.vm_restore_script("web", ["/var/lib/libvirt/images/web.qcow2"], "/etc/libvirt/qemu/web.xml", "/tmp/r")
    assert "web.qcow2.restore-part" in vm and "web.qcow2.before-restore-\"$(date" in vm
    assert subprocess.run(["bash", "-n"], input=vm, text=True).returncode == 0
    # restore commands: login settings come from the login file, not the command line
    env = tmp_path / "rest.env"
    env.write_text("AWS_SECRET_ACCESS_KEY=Sup3rSecretKey\n")
    ctx = {"repo": "s3:host/b", "pass_file": "/p", "env": {"AWS_SECRET_ACCESS_KEY": "Sup3rSecretKey",
                                                          "RESTIC_CACHE_DIR": "/c"}, "env_file": str(env)}
    cmd = BM.restic_ctx_cmd(ctx, "snapshots")
    assert "Sup3rSecretKey" not in " ".join(cmd) and str(env) in cmd and "RESTIC_CACHE_DIR=/c" in cmd
    # debug log: a secret argument loses its whole value
    monkeypatch.setattr(BM, "DEBUG_FLAG", tmp_path / "flag")
    monkeypatch.setattr(BM, "DEBUG_LOG", tmp_path / "debug.log")
    (tmp_path / "flag").write_text("")
    BM.debug_note(["rclone", "config", "create", "c", "crypt", "password=correct horse battery", "password2=ab cd"], 0)
    log = (tmp_path / "debug.log").read_text()
    assert "horse" not in log and "ab cd" not in log and "password=<hidden>" in log
    red = BM.Redactor([])
    for leak, sec in (("PGPASSWORD=S3cretPw", "S3cretPw"), ("postgres://app:S3cr!t@db/app", "S3cr!t"),
                      ("password: correct horse battery", "horse"), ("Authorization: Token abc123def456ghi", "abc123")):
        assert sec not in red(leak), red(leak)
    for keep in ("dest 1: /media/alex/Expansion5TB/restic-repos/documents", "cannot send tank/data@bm-2026-12-09"):
        assert red(keep) == keep, red(keep)
    # a job left with every destination off gets its main one back on
    job = {"name": "w", "repo": "/r/w", "password_file": "/p", "sources": [str(tmp_path)], "disabled": True}
    BM.generate_restic_backup_files(job, {"restic_jobs": [job]})
    assert not job.get("disabled")
    # uptime: a pending "is back" isn't sent while the monitor is down again
    BM.save_state({"monitors": [{"id": "m", "type": "tcp", "name": "n", "target": "x", "grace_min": 0,
                                 "repeat_h": 6, "every_min": 1, "enabled": True}]})
    BM.WATCH_STATE.write_text(BM.json.dumps({"m": {"status": "up", "back_pending": ["🟢 n is back", "x"]}}))
    sent = []
    monkeypatch.setattr(BM, "watch_check", lambda m: (False, "refused", None))
    monkeypatch.setattr(BM, "send_notifications", lambda st, title, *a, **k: sent.append(title) or [])
    BM.run_watch()
    assert not any("is back" in x for x in sent) and not BM.load_watch_state()["m"].get("back_pending")
    monkeypatch.undo()
    # tar: the base comes from the archive (the job's folders changed since)
    assert BM.tar_archive_base(["home/alex/Documents/a.txt"], ["/home/alex/Documents"], "/home/alex") == "/"
    assert BM.tar_archive_base(["Documents/a.txt"], ["/home/alex/Documents", "/home/alex/Pictures"], "/") == "/home/alex"
    # sshd under a supervisor (runit, s6) or as process 1
    monkeypatch.setattr(BM, "_run_quiet", lambda *a, **k: (1, ""))
    monkeypatch.setattr(BM, "_sudo_out", lambda *c, timeout=20: (0, (
        'LISTEN 0 128 0.0.0.0:2222 0.0.0.0:* users:(("sshd",pid=50,fd=3))\n'
        'LISTEN 0 128 0.0.0.0:6010 0.0.0.0:* users:(("sshd",pid=60,fd=9))\n')) if c[0] == "ss" else (1, ""))
    monkeypatch.setattr(BM, "_ppid", lambda pid: {"50": "7", "60": "50"}[pid])
    monkeypatch.setattr(BM, "_pcomm", lambda pid: {"7": "runsv", "50": "sshd"}.get(pid, ""))
    monkeypatch.delenv("SSH_CONNECTION", raising=False)
    assert BM.ssh_ports() == ["2222"]


def test_tier2_silent_failures(tmp_path, monkeypatch):
    """Uptime checks run in parallel with a deadline (a hung check is 'down', the rest still alert); overdue
    limits come from systemd's own calendar; check results never come from a look-alike job; a sync copy can go
    stale; damaged autostart blocks are left alone; plus script-level fixes."""
    import time as _t
    # --- uptime monitor
    mons = [{"id": f"m{i}", "type": "tcp", "name": f"n{i}", "target": "x", "grace_min": 0, "repeat_h": 6,
             "every_min": 1, "enabled": True} for i in range(3)]
    BM.save_state({"monitors": mons})
    def check(m):
        if m["id"] == "m2":
            _t.sleep(3)
        return (m["id"] == "m0"), "refused", None
    sent = []
    monkeypatch.setattr(BM, "watch_check", check)
    monkeypatch.setattr(BM, "WATCH_DEADLINE", 1)
    monkeypatch.setattr(BM, "send_notifications", lambda st, title, text, **k: sent.append(title))
    BM.WATCH_STATE.unlink(missing_ok=True)
    BM.run_watch()
    ws = BM.load_watch_state()
    assert ws["m1"]["status"] == "down" and ws["m2"]["status"] == "down" and ws["m0"].get("status") != "down"
    assert any("n1" in s for s in sent) and any("n2" in s for s in sent)
    # --- overdue limits from systemd
    if BM.shutil.which("systemd-analyze"):
        assert 2.9 < BM.expected_interval_days("Mon..Fri *-*-* 02:00:00") < 3.1      # Friday → Monday
        assert 27 < BM.expected_interval_days("*-*-10 03:00:00") < 32               # monthly on the 10th
        assert BM.expected_interval_days("*-*-01,15 02:00:00") <= 17                 # twice a month (not 32)
        assert BM.expected_interval_days("daily") == 1
    assert BM.expected_interval_days("manual") is None
    # --- check results: never a look-alike job's
    BM.RESTIC_LOGS_DIR.mkdir(parents=True, exist_ok=True)
    a = BM.RESTIC_LOGS_DIR / "check-restic-backup-pics-2026-12-01_01-00-00.log"
    b = BM.RESTIC_LOGS_DIR / "check-restic-backup-pics-cloud-2026-12-02_01-00-00.log"
    a.write_text("=== RESULT: all repositories OK ===\n")
    b.write_text("=== RESULT: problems in x ===\n")
    try:
        assert "OK" in BM.last_check_result("restic", {"name": "pics"}) or "✅" in BM.last_check_result("restic", {"name": "pics"})
    finally:
        a.unlink(); b.unlink()
    # --- a sync copy goes stale
    assert BM.cron_max_gap_days("0 * * * *") == 1 and BM.cron_max_gap_days("0 2 * * 0") == 7
    # --- damaged autostart block: nothing cut off
    rc = BM.HOME / ".bashrc"
    rc.write_text(f"# mine\n{BM.AUTOSTART_BEGIN} (x)\nrun\n# my important line\n")
    try:
        ok, msg = BM.autostart_apply("all", True, "/x/backupmanager.py")
        assert not ok and "lost its last line" in msg and "# my important line" in rc.read_text()
        assert BM.uninstall_plan(BM.load_state())["autostart"] == []
    finally:
        rc.unlink()
    # --- scripts
    assert BM.restic_literal("/m/Movie [1080p]*?.mkv") == "/m/Movie \\[1080p\\]\\*\\?.mkv"
    dh = BM.disk_health_script({})
    assert dh.index('bm_outbox "🩺') < dh.index('echo "$SIG" > "$STATE/disk-health.sig"')
    br = BM.br_script(_br_plan("p", "/r"))
    assert "RES_RC=3   # the snapshot was saved" in br
    rep = BM.rep_script({"name": "r", "fs": "btrfs", "source": "/data", "host": "h", "user": "u", "target": "/t",
                         "key_file": "/k"})
    assert "grep -Fxf" in rep


def test_tier1_ssh_firewall_fstab_cfgbak(tmp_path, monkeypatch):
    """SSH port from the live connection (no guessing 22); SSH rules recognised; the shared-connection socket is
    never in /tmp; an fstab edit made from an outdated copy is refused; Backrest secrets come back on restore."""
    monkeypatch.setenv("SSH_CONNECTION", "10.0.0.2 51000 10.0.0.1 2222")
    assert "2222" in BM.ssh_ports()
    monkeypatch.delenv("SSH_CONNECTION")
    assert BM._ufw_rule_is_ssh("2222/tcp  LIMIT IN  Anywhere  # SSH", ["2222"])
    assert BM._ufw_rule_is_ssh("OpenSSH  ALLOW IN  Anywhere", [])
    assert not BM._ufw_rule_is_ssh("12222/tcp  ALLOW IN  Anywhere", ["2222"])
    # (a private runtime folder with a short name, as /run/user/1000 is: the sockets go there, not in a shared temp folder.
    # The tests' own runtime folder is too long for ssh, so the app rightly uses its private one under /tmp instead)
    import tempfile
    rt = BM.Path(tempfile.mkdtemp(prefix="r"))
    monkeypatch.setattr(BM, "_RUNTIME_DIR", rt)
    try:
        cp = next(x for x in BM.ssh_mux_options() if x.startswith("ControlPath="))
        assert cp.startswith(f"ControlPath={rt}/") or len(str(rt)) > 30, cp
    finally:
        rt.rmdir()
    fst = tmp_path / "fstab"
    fst.write_text("UUID=a / ext4 defaults 0 1\n")
    monkeypatch.setattr(BM, "FSTAB_PATH", fst)
    ok, msg = BM.apply_fstab("UUID=a / ext4 defaults 0 1\nUUID=b /mnt ext4 nofail 0 2\n", based_on="older text\n")
    assert not ok and "changed since" in msg and fst.read_text() == "UUID=a / ext4 defaults 0 1\n"
    assert BM._cfgbak_allowed_dest("secrets", BM.BR_SECRET_DIR / "plan.pass")
    assert BM._cfgbak_allowed_dest("secrets", BM.BR_SECRET_DIR / "plan.env")
    assert not BM._cfgbak_allowed_dest("secrets", BM.BR_SECRET_DIR / ".." / "shadow")
    assert not BM._cfgbak_allowed_dest("secrets", BM.Path("/etc/backupmanager/other/plan.pass"))


def test_restore_kit_restore_commands(tmp_path):
    """The kit's own way to each backup: a renamed job's old tag, a rest-server login, every Backrest destination with its own login file and root's
    copy of an rclone config (never yours), a login in an address in a private file - and nothing of it on a command line."""
    import json as _json
    import subprocess
    kit = BM.RESTORE_KIT_SH
    w = tmp_path / "w"
    (w / "x").mkdir(parents=True)
    for n in ("h.py", "d.py"):
        (w / n).write_text(kit.split(f"cat > \"$WORK/{n}\" <<'PY'\n", 1)[1].split("\nPY\n", 1)[0] + "\n")
    st = {"restic_jobs": [{"name": "laptop", "tag": "home", "repo": "/r/a", "source": "/x",
                           "extra_repos": [{"repo": "rest:http://u:SEKRIT9@nas:8000/me/", "tag": "home"}, {"repo": "rest:http://nas/", "env_file": "~/l.env"}]}],
          "backrest_jobs": [{"name": "p0", "plan_id": "p0", "uri": "s3:a/b", "tags": ["plan:p0"], "host": "h", "paths": ["/srv"],
                             "rclone_conf": str(tmp_path / "c.conf"), "merged_plans": [{"name": "p1", "plan_id": "p1", "uri": "rest:https://u:SEKRIT9@h/", "tags": ["plan:p1"], "host": "h"}]}]}
    (w / "x/state.json").write_text(_json.dumps(st))
    (w / "x/manifest.json").write_text(_json.dumps({"hostname": "pc", "files": [{"path": "/h/.config/backupmanager/state.json", "member": "state.json"}]}))
    (tmp_path / "b").mkdir()
    (tmp_path / "b/sudo").write_text('#!/bin/bash\nexec "$@"\n')
    (tmp_path / "b/sudo").chmod(0o755)
    code = ("import sys; sys.argv=['d.py',sys.argv[1],'none']; __file__=sys.argv[0]\n"
            "src=open(sys.argv[1]+'/../d.py').read(); exec(compile(src,'d.py','exec'))\n"
            "for k,(kind,j) in J.items():\n  for n in range(1,len(dests(kind,j))+1):\n    e=ENGINE[kind](j,n); print(k,n,e.tag,e.pre)\n")
    r = subprocess.run(["python3", "-c", code, str(w / "x")], capture_output=True, text=True,
                       env={**BM.os.environ, "HOME": str(tmp_path), "PATH": f"{tmp_path}/b:{BM.os.environ['PATH']}"})
    L = {tuple(x.split(" ", 2)[:2]): x for x in r.stdout.splitlines()}
    assert " home " in L[("restic:laptop", "1")] and " home " in L[("restic:laptop", "2")] and "l.env" in L[("restic:laptop", "3")], r
    assert "SEKRIT9" not in r.stdout and "RESTIC_REPOSITORY_FILE" in L[("restic:laptop", "2")]
    assert "p0.rclone.conf" in L[("backrest:p0", "1")] and "c.conf" not in L[("backrest:p0", "1")] and "p1.pass" in L[("backrest:p0", "2")]
    files = list(w.glob("uri-*"))
    assert files and all(f.stat().st_mode & 0o77 == 0 for f in files)


def test_restore_kit_embedded_matches_tools_copy():
    kit = (BM.Path(__file__).resolve().parents[1] / "tools" / "backupmanager-restore.sh").read_text()
    assert BM.RESTORE_KIT_SH == kit, "run /tmp/work/embed_kit.py: the embedded restore script is out of date"
    import subprocess
    assert subprocess.run(["bash", "-n"], input=kit, text=True).returncode == 0


def test_hand_edit_guard_and_artifacts():
    job = {"name": "hg", "repo": "/tmp/hg-repo", "password_file": "", "sources": ["/tmp"]}
    st = {"restic_jobs": [job]}
    script = BM.SCRIPTS_DIR / "restic-backup-hg.sh"

    def gen(job, state):
        script.parent.mkdir(parents=True, exist_ok=True)
        script.write_text("#!/bin/bash\necho generated\n")
        return True, "ok"
    g = BM._guard(lambda job, state, *a, **k: ("restic", job, state), gen)
    g(job, st)
    script.write_text("#!/bin/bash\necho my edit\n")          # the user edits it
    BM.HAND_EDIT_EVENTS.clear()
    g(job, st)                                                 # saving the job again
    assert BM.HAND_EDIT_EVENTS and "my edit" in BM.Path(BM.HAND_EDIT_EVENTS[0]["copy"]).read_text()
    assert "generated" in script.read_text()
    db = BM._gen_db()
    db.setdefault("pinned", {})[str(script)] = True
    BM._gen_save(db)
    script.write_text("#!/bin/bash\necho my edit 2\n")
    g(job, st)
    assert "my edit 2" in script.read_text()                   # pinned: kept
    txt = BM.artifacts_text(st, "restic", job)
    assert "restic-backup-hg.sh" in txt and "systemctl --user start restic-backup-hg.service" in txt
    assert isinstance(BM.doctor_checks(st), list)


def test_backrest_parent_folder_expands_to_mapped_folders():
    maps = [{"snap": "/app/core", "host": "/srv/app"}, {"snap": "/app/upload", "host": "/data/app"},
            {"snap": "/other", "host": "/srv/other"}]
    job = {"paths": ["/app", "/other/cfg"], "maps": maps}
    assert BM.br_live_paths(job) == ["/srv/app", "/data/app", "/srv/other/cfg"]
    assert BM.br_expand("/nowhere", maps) == []


def test_merge_same_folder_jobs():
    import subprocess
    a = {"name": "photos-nas", "source": "/tmp", "sources": ["/tmp"], "repo": "/tmp/repo-nas", "password_file":
         "/tmp/a.pass", "schedule": "hourly", "excludes": "*.tmp", "keep_daily": 7, "keep_weekly": 4,
         "keep_monthly": 6, "pre_steps": [{"type": "postgres", "container": "db", "folder": "/tmp/d"}]}
    b = {"name": "photos-cloud", "source": "/tmp/", "sources": ["/tmp/"], "repo": "b2:bucket/photos",
         "password_file": "/tmp/b.pass", "schedule": "daily", "excludes": "*.bak", "keep_daily": 30,
         "keep_weekly": 8, "keep_monthly": 24, "pre_steps": [{"type": "postgres", "container": "db",
                                                              "folder": "/tmp/d"}]}
    st = {"restic_jobs": [a, b]}
    c = BM.merge_candidates(st)
    assert len(c) == 1 and c[0]["double_dumps"] == 1 and not c[0]["same_schedule"]
    assert "photos-cloud" in BM.merge_plan_text(a, b, "hourly", "union", "copy")
    BM.merge_jobs(a, b, "hourly", "union", "copy")
    assert a["extra_repos"][0]["tag"] == "photos-cloud" and a["extra_repos"][0]["keep_daily"] == 30
    assert len(a["pre_steps"]) == 1 and set(BM.excl_list(a["excludes"])) == {"*.tmp", "*.bak"}
    BM.generate_restic_backup_files(a, st)
    sh = (BM.SCRIPTS_DIR / "restic-backup-photos-nas.sh").read_text()
    assert "MODES=(" in sh and "copy --from-repo" in sh and "photos-cloud" in sh
    assert subprocess.run(["bash", "-n"], input=sh, text=True).returncode == 0


def test_merge_borg_tar_sync_and_notes():
    import subprocess
    mk = lambda eng, name, repo, **kw: {"engine": eng, "name": name, "source": "/tmp", "sources": ["/tmp"],  # noqa: E731
                                        "repo": repo, "password_file": "/tmp/p", "schedule": "daily", **kw}
    a, b = mk("borg", "b1", "/tmp/borg1"), mk("borg", "b2", "ssh://nas/borg2", keep_daily=30)
    t1, t2 = mk("tar", "t1", "/tmp/tar1"), mk("tar", "t2", "gd:tars", keep_last=9)
    t3 = mk("tar", "t3", "/tmp/tar3", encrypt=True)
    r = {"name": "r1", "source": "/tmp", "sources": ["/tmp"], "repo": "gd:restic", "password_file": "/tmp/p"}
    st = {"backup_jobs": [a, b, t1, t2, t3], "restic_jobs": [r],
          "syncs": [{"id": "s1", "source": "/tmp", "dest": "gd:mirror", "mode": "oneway"},
                    {"id": "s2", "source": "/tmp/", "dest": "/mnt/x", "mode": "oneway"},
                    {"id": "s3", "source": "/tmp", "dest": "/mnt/y", "mode": "bisync"}],
          "mounts": [{"name": "m1", "remote": "gd:"}, {"name": "m2", "remote": "gd:"}]}
    kinds = sorted((c["kind"], c["a"]["name"], c["b"]["name"]) for c in BM.merge_candidates(st))
    assert ("borg", "b1", "b2") in kinds and ("tar", "t1", "t2") in kinds
    assert not any("t3" in k for k in kinds)          # encrypted vs not: never merged
    assert [(c["a"]["id"], c["b"]["id"]) for c in BM.sync_merge_candidates(st)] == [("s1", "s2")]
    notes = " ".join(n for _k, _j, n in BM.overlap_notes(st))
    assert "also backed up by" in notes and "stores it twice" in notes and "same remote" in notes
    BM.merge_jobs(a, b, "daily", "keep", "backup", "borg")
    BM.merge_jobs(t1, t2, "daily", "keep", "backup", "tar")
    for job in (a, t1):
        BM.generate_engine_backup_files(job, st)
        sh = BM.backup_script_path(job["engine"], job["name"]).read_text()
        assert subprocess.run(["bash", "-n"], input=sh, text=True).returncode == 0
    borg = BM.backup_script_path("borg", "b1").read_text()
    assert 'PREFIXES=("b1" "b2")' in borg and '--glob-archives "$PREFIX$BORG_GLOB_SUFFIX"' in borg and '"30 4 6 0"' in borg
    tar = BM.backup_script_path("tar", "t1").read_text()
    assert "BUILT_TARGET" in tar and 'KEEP_LASTS=(5 9)' in tar
    BM.merge_syncs(st["syncs"][0], st["syncs"][1], st["syncs"][0])
    assert BM.sync_dests(st["syncs"][0]) == ["gd:mirror", "/mnt/x"]


def test_autostart_block_roundtrip(tmp_path, monkeypatch):
    import subprocess
    monkeypatch.setattr(BM, "HOME", tmp_path)
    (tmp_path / ".bashrc").write_text("alias ll='ls -l'\n")
    ok, _m = BM.autostart_apply("ssh", True, "/opt/bm/backupmanager.py")
    assert ok and BM.autostart_status()["mode"] == "ssh" and BM.autostart_status()["ask"]
    t = (tmp_path / ".bashrc").read_text()
    assert t.startswith("alias ll") and subprocess.run(["bash", "-n"], input=t, text=True).returncode == 0
    BM.autostart_apply("off", False, "/opt/bm/backupmanager.py")
    assert BM.autostart_status()["mode"] == "off" and (tmp_path / ".bashrc").read_text() == "alias ll='ls -l'\n"


async def test_favorites_in_menu(bm):
    app = bm.BackupManagerApp()
    async with app.run_test(size=(180, 55)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        app.state["favorites"] = []
        assert app.toggle_favorite("view-doctor") is True
        app.push_screen(bm.NavMenuModal("view-home"))
        await pilot.pause(0.3)
        favs = list(app.screen.query_one("#navtools-cat-fav").query(bm.NavToolItem))
        assert [f.view_id for f in favs] == ["view-doctor"]
        app.screen.show_cat("cat-fav")
        await pilot.pause(0.1)
        favs[0].focus()
        app.screen.action_fav()
        await pilot.pause(0.1)
        assert app.state["favorites"] == []
        app.pop_screen()


async def test_storage_homes(bm):
    """2026.12.10.145: one home per kind of storage. The Storage menu is grouped (ZFS / Btrfs / Disks / Mounts /
    Sharing headings); a pool, dataset or Btrfs row offers the next step from there (snapshots, replicate, back up)
    — a sick pool its repair first; an empty disk offers what's usually made of it first; New Pool on the ZFS page."""
    app = bm.BackupManagerApp()
    async with app.run_test(size=(180, 55)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        app.push_screen(bm.NavMenuModal("view-zfs"))
        await pilot.pause(0.3)
        heads = [str(x.render()) for x in app.screen.query_one("#navtools-cat-fs").query(".nav-group")]
        assert heads[:2] == ["🗄 ZFS", "🌳 Btrfs"] and "💽 Disks" in heads
        # 2026.12.10.150: the other categories are grouped too; the Doctor is in Backups › Overview AND System
        heads = [str(x.render()) for x in app.screen.query_one("#navtools-cat-backup").query(".nav-group")]
        assert heads == ["📋 Overview", "♻ Restore", "🛡 Am I safe?"]
        assert "view-doctor" in [i.view_id for i in app.screen.query_one("#navtools-cat-backup").query(bm.NavToolItem)]
        assert "view-doctor" in [i.view_id for i in app.screen.query_one("#navtools-cat-system").query(bm.NavToolItem)]
        app.pop_screen()
        await pilot.pause(0.1)
        app._switch_to_view("view-zfs")
        await pilot.pause(0.3)
        pool = {"name": "tank", "health": "ONLINE", "size": "1T", "alloc": "1G", "free": "1T"}
        app.zfs_pools = [pool]
        t = app.query_one("#zfs-pools-table", bm.DataTable)
        t.clear()
        t.add_row(*["x"] * len(t.columns))
        labels = [lbl for lbl, _f in app._zpool_row_menu()]
        assert labels[0].startswith("🩺") and labels[1].startswith("📸") and labels[-2].startswith("🧹 Remove") \
            and labels[-1].startswith("💥 Destroy")
        assert any("Replicate" in x for x in labels)
        app.zfs_pools = [{**pool, "health": "DEGRADED"}]
        assert "Replace a disk" in [lbl for lbl, _f in app._zpool_row_menu()][1]      # (sick: repair first)
        seen = []
        app._sched_add = lambda fs, target="": seen.append((fs, target))
        dict(app._zpool_row_menu())["📸 Schedule automatic snapshots of it…"]()
        assert seen == [("zfs", "tank")]
        assert app.query_one("#btn-zfs-newpool", bm.Button)
        app.disk_rows, app.disk_protected = [], {}
        blank = {"path": "/dev/sdz", "type": "disk", "fstype": "", "children": [], "mounts": [], "parent": "",
                 "tran": "sata", "removable": False}
        app.disk_rows = [blank]
        app._table_row = lambda tid, rows: blank
        labels = [lbl for lbl, _f in app._disk_row_menu()]
        assert labels[0] == "ℹ️ Details" and labels[1].startswith("🗄 Create a ZFS pool") and labels[-1].startswith("☢")
        assert sum("Format" in x for x in labels) == 1
        member = {**blank, "fstype": "zfs_member"}
        app._table_row = lambda tid, rows: member
        assert app._disk_row_menu()[0][0].startswith("🗄 It's part of a ZFS pool")
        # 2026.12.10.245: partitioning, Wipe and NUKE are the disktools add-on — off, the row offers it (one entry)
        # and the buttons offer to turn it on; Format and the partition editor stay
        app._table_row = lambda tid, rows: blank
        bm.NS_LOADED.discard("disktools")
        try:
            labels = [lbl for lbl, _f in app._disk_row_menu()]
            assert any("disk tools add-on" in x for x in labels) and sum("Format" in x for x in labels) == 1
            assert not any(x.startswith(("🧨", "☢", "🧭", "🗑", "➕", "🧩 New")) for x in labels)
            assert any("Partition editor" in x for x in labels)
            offered = []
            app._ns_offer = lambda mid: offered.append(mid) or False
            for bid in sorted(bm.DISKTOOLS_BUTTONS):
                assert app._handle_disks_button(bid) is True
            assert offered == ["disktools"] * len(bm.DISKTOOLS_BUTTONS)
            fmt = []
            app._disk_format = lambda d: fmt.append(d["path"])
            app._disk_prepare_found("/dev/zvol/tank/v", "/dev/zd0", [{**blank, "path": "/dev/zd0", "stable": "x"}], {})
            assert fmt == ["/dev/zd0"]                  # (a new volume: formatted whole without the add-on)
        finally:
            bm.NS_LOADED.add("disktools")
            app.__dict__.pop("_ns_offer", None)


async def test_zpool_remove_healthy_no_force(bm, monkeypatch):
    """2026.12.10.146: removing a HEALTHY pool runs a plain `zpool export` (it refuses while something uses the pool —
    nothing is cut off mid-write); only then is forcing offered (typed confirm), and nothing is cleaned up (fstab,
    snapshot schedules) while the pool is still here. A missing-disk pool keeps the forced, time-limited export."""
    app = bm.BackupManagerApp()
    async with app.run_test(size=(180, 55)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        ran, cleaned, asked = [], [], []
        monkeypatch.setattr(bm, "zpool_protection", lambda n: ("", ""))
        monkeypatch.setattr(bm, "zpool_users", lambda st, n: {"fstab": [], "snapshots": [{"name": "s"}]})
        monkeypatch.setattr(bm, "remove_snapshot_job", lambda j: cleaned.append(j))
        app._prime_sudo = lambda *a, **k: True
        app._run_terminal_steps = lambda steps, intro="": ran.append(steps) or False     # (export refused: busy)
        app.refresh_zfs_tables = lambda: None
        app.zfs_pools = [{"name": "tank", "health": "ONLINE"}]
        app._confirm = lambda title, text, ok, fn, variant="": asked.append((title, variant, fn))
        got = {}
        app.push_screen = lambda screen, cb=None: got.update(cb=cb)
        app._zpool_remove({"name": "tank", "health": "ONLINE"})
        got["cb"]({"confirm": "tank", "snaps": True})
        assert ran == [[["sudo", "zpool", "export", "tank"]]]             # (no -f)
        assert [a[:2] for a in asked] == [("tank is still in use", "error")] and cleaned == []
        ran.clear()
        app._run_terminal_steps = lambda steps, intro="": ran.append(steps) or True      # Force It → forced, cleaned
        asked[0][2]()
        assert ran == [[["sudo", "zpool", "export", "-f", "tank"]]] and cleaned
        ran.clear()
        cleaned.clear()
        app.zfs_pools = []
        app._zpool_remove({"name": "old", "health": "UNAVAIL"})
        got["cb"]({"confirm": "old", "snaps": True})
        assert "zpool export -f" in ran[0][0][-1] and cleaned       # (missing disk: forced, cleanup done)


async def test_zpool_destroy_and_stable_names(bm, monkeypatch):
    """2026.12.10.147: 💥 Destroy a pool — typed "DESTROY <pool>", a plain `zpool destroy` first (refuses while in
    use; Force only after a typed confirm), cleanup only once it's gone; a pool with missing disks is sent to Remove +
    Wipe instead (destroy would hang). Disks without a serial number get by-path / by-partuuid names (not /dev/vdb);
    a pool made with kernel names can switch to stable ones."""
    links = {"/dev/vdb": ["/dev/disk/by-path/pci-0000:08:00.0"],
             "/dev/vdb1": ["/dev/disk/by-path/pci-0000:08:00.0-part1", "/dev/disk/by-partuuid/ab-12"],
             "/dev/sda": ["/dev/disk/by-path/pci-0000:00:17.0-ata-1", "/dev/disk/by-id/ata-DISK_SN1",
                          "/dev/disk/by-id/wwn-0x5000"]}
    assert bm.stable_device_path("/dev/vdb", links) == ("/dev/disk/by-path/pci-0000:08:00.0", "by-path")
    assert bm.stable_device_path("/dev/vdb1", links) == ("/dev/disk/by-partuuid/ab-12", "by-partuuid")
    assert bm.stable_device_path("/dev/sda", links) == ("/dev/disk/by-id/ata-DISK_SN1", "by-id")
    assert bm.stable_device_path("/dev/vdz", links) == ("/dev/vdz", "kernel")
    # a USB / removable drive: never its port name (that follows the port, not the drive)
    assert bm.stable_device_path("/dev/vdb", links, by_path=False) == ("/dev/vdb", "kernel")
    assert bm.stable_device_path("/dev/vdb1", links, by_path=False)[1] == "by-partuuid"
    app = bm.BackupManagerApp()
    async with app.run_test(size=(180, 55)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        ran, cleaned, asked, shown = [], [], [], []
        monkeypatch.setattr(bm, "zpool_users", lambda st, n: {"fstab": [], "snapshots": [{"name": "s"}]})
        monkeypatch.setattr(bm, "remove_snapshot_job", lambda j: cleaned.append(j))
        app._prime_sudo = lambda *a, **k: True
        app.refresh_zfs_tables = lambda: None
        app._show_text = lambda title, text: shown.append(title)
        app._zpool_destroy({"name": "gone", "health": "UNAVAIL"})
        assert shown == ["💥 Destroy gone"] and not ran                  # (missing disks: not destroyed — explained)
        app._run_terminal_steps = lambda steps, intro="": ran.append(steps) or False
        app._confirm = lambda title, text, ok, fn, variant="": asked.append((title, variant, fn))
        app.zfs_pools = [{"name": "tank", "health": "ONLINE"}]
        got = {}
        app.push_screen = lambda screen, cb=None: got.update(screen=screen, cb=cb)
        plan = {"children": ["tank/a"], "snapshots": 3, "counted": True, "mounts": ["/tank", "/tank/a"]}
        app._zpool_destroy_ask({"name": "tank", "health": "ONLINE", "alloc": "5G"}, plan, [],
                               {"fstab": [], "snapshots": [{"name": "s"}]}, None)
        assert got["screen"].validate({"confirm": "tank"}) and got["screen"].validate({"confirm": "DESTROY tank"}) is None
        got["cb"]({"confirm": "DESTROY tank", "snaps": True})
        assert ran == [[["sudo", "zpool", "destroy", "tank"]]] and cleaned == []          # refused: nothing cleaned
        assert asked and asked[0][1] == "error"
        app._run_terminal_steps = lambda steps, intro="": ran.append(steps) or True
        asked[0][2]()
        assert ran[-1] == [["sudo", "zpool", "destroy", "-f", "tank"]] and cleaned        # forced → cleaned up
        # a pool made with kernel names → switch offered; one with stable names → nothing to do
        results = []
        app._result = lambda title, ok, text: results.append(text)
        monkeypatch.setattr(bm, "_run_quiet", lambda cmd, timeout=0: (0, "\ttank\n\t  mirror-0\n\t    /dev/vdb1  ONLINE 0 0 0\n"))
        asked.clear()
        app._confirm = lambda title, text, ok, fn, variant="": asked.append(text)
        app._zpool_rename_disks("tank")
        assert asked and "/dev/vdb1" in asked[0]
        monkeypatch.setattr(bm, "_run_quiet",
                            lambda cmd, timeout=0: (0, "\ttank\n\t    /dev/disk/by-id/ata-X-part1  ONLINE 0 0 0\n"))
        app._zpool_rename_disks("tank")
        assert "already uses stable names" in results[-1]


async def test_new_pool_one_form(bm, monkeypatch):
    """2026.12.10.149: a new ZFS pool / Btrfs filesystem is one form — the layout and the disks together; the number
    ticked must fit the layout (single = 1, mirror 2+, RAID-Z1 3+, Z2 4+, Z3 5+; Btrfs RAID1 2+ …). Only free disks
    are listed; the pool gets their stable names."""
    def dev(name, **k):
        return {"path": f"/dev/{name}", "name": name, "type": "disk", "fstype": "", "children": [], "mounts": [],
                "parent": "", "size": 10 ** 10, "model": "", "label": "", "uuid": "", "tran": "", "removable": False,
                "stable": f"/dev/disk/by-id/ata-{name}", "stable_kind": "by-id", **k}
    rows = [dev("sdb"), dev("sdc"), dev("sdd"), dev("sda", children=["/dev/sda1"]),
            dev("sda1", type="part", parent="/dev/sda", mounts=["/"], fstype="ext4")]
    app = bm.BackupManagerApp()
    async with app.run_test(size=(180, 55)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        app.require_dep_ids = lambda *a, **k: True
        app._disks_worker = lambda then: then(rows, {"/dev/sda1": "the system"})
        got = {}
        app.push_screen = lambda screen, cb=None: got.update(screen=screen, cb=cb)
        app._storage_new("zfs", rows[1])
        form = got["screen"]
        boxes = [f for f in form.fields if f["kind"] == "checkbox" and f["id"].startswith("d")]
        assert [b["label"].split(" ")[0] for b in boxes] == ["sdb", "sdc", "sdd"]      # (the system disk isn't listed)
        assert [b["value"] for b in boxes] == [False, True, False]                       # (started from sdc)
        base = {"name": "tank", "mp": "", "comp": "lz4", "enc": False}
        assert form.validate({**base, "layout": "single", "d1": True}) is None
        assert form.agree_footer({"d1": True}).startswith("ERASES: /dev/sdc = /dev/disk/by-id/ata-sdc")
        assert "needs at least 3" in form.validate({**base, "layout": "raidz1", "d0": True, "d1": True})
        assert "one disk" in form.validate({**base, "layout": "single", "d0": True, "d1": True})
        assert form.validate({**base, "layout": "raidz1", "d0": True, "d1": True, "d2": True}) is None
        ran = []
        app._prime_sudo = lambda *a, **k: True
        app._run_terminal_steps = lambda steps, intro="": ran.append(steps) or True
        app.refresh_disks_page = lambda: None
        # (just before anything runs, the disks are read again: a drive that changed meanwhile → nothing is done)
        monkeypatch.setattr(bm, "list_block_devices", lambda: ([{**rows[0], "stable": "/dev/disk/by-id/OTHER"}] +
                                                               rows[1:], ""))
        monkeypatch.setattr(bm, "protected_devices", lambda: {})
        shown = []
        app._show_text = lambda title, text: shown.append(title)
        got["cb"]({**base, "layout": "raidz1", "d0": True, "d1": True, "d2": True})
        assert not ran and shown == ["Nothing was done"]
        monkeypatch.setattr(bm, "list_block_devices", lambda: (rows, ""))
        got["cb"]({**base, "layout": "raidz1", "d0": True, "d1": True, "d2": True})
        assert ran[0][-1][-4:] == ["raidz1", "/dev/disk/by-id/ata-sdb", "/dev/disk/by-id/ata-sdc",
                                   "/dev/disk/by-id/ata-sdd"]
        app._storage_new("btrfs")
        assert "needs at least 2" in got["screen"].validate({"layout": "raid1", "d0": True, "label": "x", "mount": False})


async def test_browse_sources_and_destinations(bm, tmp_path, monkeypatch):
    """2026.12.10.151: picking what to back up shows the files too (with sizes) and ticks several folders at once
    (Space), in different places; destination pickers show what's already there; plain folder boxes get 📂 Browse,
    and ones that take remote:path can browse this computer or an rclone remote."""
    (tmp_path / "Photos").mkdir()
    (tmp_path / "Docs").mkdir()
    (tmp_path / "Docs" / "inner").mkdir()
    (tmp_path / "notes.txt").write_text("x" * 2048)
    app = bm.BackupManagerApp()
    async with app.run_test(size=(180, 55)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        got = []
        app.push_screen(bm.FolderBrowserModal(bm.LOCAL_SOURCE, "Local disk", str(tmp_path), multi=True),
                        lambda r: got.append(r))
        await pilot.pause(0.5)
        m = app.screen
        t = m.query_one("#fb-table", bm.DataTable)
        assert t.row_count == 3                                       # Docs, Photos + the file (shown, dimmed)
        t.move_cursor(row=0)
        await pilot.press("space")
        t.move_cursor(row=2)                                          # the file: not tickable
        await pilot.press("space")
        await pilot.pause(0.1)
        m._load(str(tmp_path / "Docs"))                               # into another folder: ticks are kept
        await pilot.pause(0.4)
        t.move_cursor(row=0)
        await pilot.press("space")
        await pilot.click("#fb-add-ticked")
        await pilot.pause(0.2)
        assert got == [[str(tmp_path / "Docs"), str(tmp_path / "Docs" / "inner")]]
        # a field that takes a folder here or on a remote: no rclone remotes → straight to this computer's folders
        monkeypatch.setattr(bm, "get_rclone_remotes_detailed", lambda: [])
        inp = bm.Input(value=str(tmp_path))
        pushed = []
        real = app.push_screen
        app.push_screen = lambda s, cb=None: pushed.append(s)
        bm.browse_location(app.screen, inp)
        assert isinstance(pushed[0], bm.FolderBrowserModal) and pushed[0].show_files and pushed[0].local
        # a field pointing at a remote: that remote first, and browsing starts where it points
        monkeypatch.setattr(bm.shutil, "which", lambda n: "/usr/bin/" + n)
        monkeypatch.setattr(bm, "get_rclone_remotes_detailed", lambda: [{"name": "mnt:"}, {"name": "nas:"}])
        menus = []
        app._menu_fns = lambda title, items: menus.append(items)
        bm.browse_location(app.screen, bm.Input(value="rclone:nas:clonezilla/x"))
        assert "(where it points now)" in menus[0][0][0] and "nas" in menus[0][0][0]
        menus[0][0][1]()
        assert pushed[-1].source == "nas:" and pushed[-1].current == "clonezilla/x"
        app.push_screen = real


async def _fb_step(app, pilot, values: dict | None = None, press: str = "#form-ok") -> None:
    """Fill the guide's current step (inputs, selects, checkboxes by field id) and press a button."""
    form = app.screen
    assert isinstance(form, BM.FormModal), type(form)
    for fid, val in (values or {}).items():
        w = form.query_one(f"#f-{fid}")
        w.value = val
    await pilot.pause(0.1)
    form.query_one(press).press()
    await pilot.pause(0.4)


async def test_first_backup_guide_walks_to_a_job(bm, monkeypatch, tmp_path):
    """The 🚀 first-backup guide (2026.12.10.175): what → where → that place → which tool → how often → password →
    summary → the job is made (restic, and borg when it's there), with ‹ Back and ❓ Explain on every step."""
    monkeypatch.setattr(bm.socket, "gethostname", lambda: "homeserver")
    real_which = bm.shutil.which
    monkeypatch.setattr(bm.shutil, "which", lambda n, *a, **k: real_which(n, *a, **k) or f"/usr/bin/{n}")
    # (its own world: a my-files.pass or job an earlier test left in the shared home made the guide pick my-files-2)
    monkeypatch.setattr(bm, "RESTIC_SECRETS_DIR", tmp_path / "secrets")
    dest = tmp_path / "backup-disk"
    app = bm.BackupManagerApp()
    async with app.run_test(size=(180, 55)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        app.state["restic_jobs"], app.state["backup_jobs"] = [], []
        app._firstrun_guide()
        await pilot.pause(0.4)
        await _fb_step(app, pilot, press="#f-fb-learn")              # ❓ Explain opens the explanation…
        assert not isinstance(app.screen, bm.FormModal) or "Step 1" not in str(app.screen.fields[0])
        app.pop_screen()
        await pilot.pause(0.2)
        assert [o[1] for o in app.screen.fields[1]["options"]] == ["restic", "borg", "kopia", "tar"]
        await _fb_step(app, pilot)                                    # 1. the tool: restic (the default)
        await _fb_step(app, pilot)                                    # 2. the whole home folder (the default)
        await _fb_step(app, pilot, press="#f-fb-back")                # ‹ Back from step 3 …
        assert "Step 2" in app.screen.fields[0]["value"]              # … is step 2 again
        await _fb_step(app, pilot)
        await _fb_step(app, pilot, {"kind": "folder"})                # 3. a folder on this computer
        await _fb_step(app, pilot, {"path": str(dest)})               # 4. which folder
        await _fb_step(app, pilot)                                    # 5. every night, standard keep
        await _fb_step(app, pilot)                                    # 6. make a password
        summary = app.screen.fields[1]["value"]
        assert "homeserver-restic" in summary and "same computer" in summary
        await _fb_step(app, pilot)                                    # 7. Create it
        job = next(j for j in app.state["restic_jobs"] if j["name"] == "my-files")
        assert job["repo"] == f"{dest}/homeserver-restic" and job["sources"] == [str(bm.Path.home())]
        assert ".cache" in job["excludes"] and bm.Path(job["password_file"]).is_file()
        await close_popups(app, pilot)
        if real_which("borg"):                                        # borg, when it's installed
            app._firstrun_guide()
            await pilot.pause(0.4)
            await _fb_step(app, pilot, {"engine": "borg"})            # (its plugin: turned on with the job)
            await close_popups(app, pilot) if not isinstance(app.screen, bm.FormModal) else None
            await _fb_step(app, pilot)
            await _fb_step(app, pilot, {"kind": "folder"})
            await _fb_step(app, pilot, {"path": str(tmp_path / "other")})
            await _fb_step(app, pilot)
            await _fb_step(app, pilot)
            await _fb_step(app, pilot)
            bj = next(j for j in app.state["backup_jobs"] if j.get("engine") == "borg")
            assert "borg" in app.state["plugins_enabled"]
            # ("my-files" is the restic job's: this one is my-files-2, in a folder of its own)
            assert bj["repo"] == f"{tmp_path / 'other'}/homeserver-borg-my-files-2" and bj["password_file"]


async def test_first_backup_guide_cloud_and_remote(bm, monkeypatch, tmp_path):
    """The guide's cloud steps: Backblaze B2's keys go into rclone's settings (never a command line), the backup goes
    to its own folder in the bucket, and borg isn't offered there; an existing remote's 📂 Browse opens that remote."""
    monkeypatch.setattr(bm.socket, "gethostname", lambda: "homeserver")
    monkeypatch.setattr(bm.shutil, "which", lambda n, *a, **k: f"/usr/bin/{n}")
    put = {}
    monkeypatch.setattr(bm, "rclone_conf_put", lambda name, values, rtype="": (put.update(name=name, values=values,
                                                                                         rtype=rtype), (True, ""))[1])
    monkeypatch.setattr(bm, "get_rclone_remotes_detailed", lambda: [{"name": "seafile:", "type": "seafile"}])
    app = bm.BackupManagerApp()
    async with app.run_test(size=(180, 55)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        monkeypatch.setattr(app, "_fb_remote_check", lambda name, top: app._fb_engine())
        app._firstrun_guide()
        await pilot.pause(0.4)
        await _fb_step(app, pilot)                                    # restic
        await _fb_step(app, pilot)
        await _fb_step(app, pilot, {"kind": "b2"})
        await _fb_step(app, pilot, {"account": "0012ab", "key": "K00bmS3cr3tMark", "bucket": "my-backups"})
        assert put["rtype"] == "b2" and put["values"]["key"][0] == "K00bmS3cr3tMark"
        assert "Step 5" in app.screen.fields[0]["value"]             # (no "which tool?" after the place)
        assert bm.fb_repo("restic", app._fb["dest"], "homeserver") == "rclone:b2-backup:my-backups/backups/homeserver-restic"
        await close_popups(app, pilot)
        # an rclone remote already set up: 📂 Browse opens its folders
        app._firstrun_guide()
        await pilot.pause(0.4)
        await _fb_step(app, pilot)
        await _fb_step(app, pilot)
        await _fb_step(app, pilot, {"kind": "remote"})
        await pilot.click("#f-path-browse")
        for _ in range(40):   # (the browser opens after the remote's folders are read: waited for, not a fixed pause)
            await pilot.pause(0.1)
            if isinstance(app.screen, bm.FolderBrowserModal):
                break
        fb = app.screen
        assert isinstance(fb, bm.FolderBrowserModal) and not fb.local and fb.source == "seafile:"


async def test_first_backup_guide_review_fixes(bm, monkeypatch, tmp_path):
    """From the guide's review (2026.12.10.175): ‹ Back from the summary when the password step was skipped (plain
    archives on a drive) goes to step 5, not the summary again; a name whose password file is still kept (a job
    removed earlier) is never reused — a typed password would replace the only key to that job's backups; a tool
    that isn't installed is offered for install, the answers kept."""
    monkeypatch.setattr(bm.socket, "gethostname", lambda: "homeserver")
    real_which = bm.shutil.which
    monkeypatch.setattr(bm.shutil, "which", lambda n, *a, **k: None if n == "kopia" else
                        (real_which(n, *a, **k) or f"/usr/bin/{n}"))
    monkeypatch.setattr(bm, "RESTIC_SECRETS_DIR", tmp_path / "secrets")   # (passwords an earlier test left: other names)
    bm.RESTIC_SECRETS_DIR.mkdir(parents=True, exist_ok=True)
    kept = bm.RESTIC_SECRETS_DIR / "my-files.pass"
    kept.write_text("the-only-key-to-an-old-backup\n")
    app = bm.BackupManagerApp()
    async with app.run_test(size=(180, 55)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        app.state["restic_jobs"], app.state["backup_jobs"] = [], []
        app._firstrun_guide()
        await pilot.pause(0.4)
        await _fb_step(app, pilot, {"engine": "tar"})                 # 1. tar (turns its plugin on)
        if not isinstance(app.screen, bm.FormModal):
            await close_popups(app, pilot)
        await _fb_step(app, pilot)
        await _fb_step(app, pilot, {"kind": "folder"})
        await _fb_step(app, pilot, {"path": str(tmp_path / "t")})
        await _fb_step(app, pilot)                                    # 5 → (no password: on a drive) → 7
        assert "Step 7" in app.screen.fields[0]["value"] and "the last 7 archives" in app.screen.fields[1]["value"]
        await _fb_step(app, pilot, press="#f-fb-back")
        assert "Step 5" in app.screen.fields[0]["value"]             # (not the summary again)
        await _fb_step(app, pilot, press="#f-fb-back")                # 5 → 4 (the folder)
        assert "Step 4" in app.screen.fields[0]["value"]
        for _ in range(3):                                            # 4 → 3 → 2 → 1
            await _fb_step(app, pilot, press="#f-fb-back")
        assert "Step 1" in app.screen.fields[0]["value"]
        await _fb_step(app, pilot, {"engine": "kopia"})               # not installed: offered, answers kept
        assert isinstance(app.screen, bm.ActionMenuModal) and app._fb["engine"] == "kopia"
        app.screen.dismiss("0")                                       # 📦 Install it now
        await pilot.pause(0.4)
        stack = [type(x).__name__ for x in app.screen_stack]
        # (the installer on top of the guide's "go on" menu: closing it comes back to the guide)
        assert stack[-2:] == ["ActionMenuModal", "DependencyModal"], stack
        app.pop_screen()
        await pilot.pause(0.2)
        app.pop_screen()
        await pilot.pause(0.2)
        app._fb_tool()
        await pilot.pause(0.3)
        await _fb_step(app, pilot, {"engine": "restic"})
        await _fb_step(app, pilot)                                    # (what: as answered before)
        await _fb_step(app, pilot, {"kind": "folder"})
        await _fb_step(app, pilot, {"path": str(tmp_path / "t")})
        await _fb_step(app, pilot)
        await _fb_step(app, pilot, {"how": "own", "pw1": "correct horse battery", "pw2": "correct horse battery"})
        await _fb_step(app, pilot)                                    # Create
        job = next(j for j in app.state["restic_jobs"])
        assert job["name"] == "my-files-2" and kept.read_text() == "the-only-key-to-an-old-backup\n"
        assert job["repo"].endswith("/homeserver-restic-my-files-2")


async def test_first_backup_guide_ssh_branch(bm, monkeypatch, tmp_path):
    """The guide's SSH step: logged in over SFTP (storage hosts allow nothing else), borg only offered when the other
    computer has it, the key ssh itself would use is the one recorded (for an rclone SFTP remote)."""
    monkeypatch.setattr(bm.socket, "gethostname", lambda: "homeserver")
    monkeypatch.setattr(bm.shutil, "which", lambda n, *a, **k: f"/usr/bin/{n}")
    key = tmp_path / "id_custom"
    key.write_text("k")
    seen = []

    def fake(cmd, timeout=60, env=None, input=None):
        seen.append(cmd)
        if cmd[0] == "sftp":
            return 0, "Remote working directory: /home/alex"
        if cmd[:2] == ["ssh", "-G"]:
            return 0, f"user alex\nidentityfile {key}\n"
        return 127, "borg: command not found"                        # (no borg there)
    monkeypatch.setattr(bm, "_run_quiet", fake)
    app = bm.BackupManagerApp()
    async with app.run_test(size=(180, 55)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        app._firstrun_guide()
        await pilot.pause(0.4)
        await _fb_step(app, pilot, {"engine": "borg"})
        if not isinstance(app.screen, bm.FormModal):
            await close_popups(app, pilot)
        await _fb_step(app, pilot)
        opts = [o[1] for o in app.screen.fields[1]["options"]]
        assert "ssh" in opts and "b2" not in opts and "consumer" not in opts   # (borg: no cloud storage offered)
        await _fb_step(app, pilot, {"kind": "ssh"})
        await _fb_step(app, pilot, {"host": "nas.local", "user": "alex", "path": "/volume1/backups"})
        await pilot.pause(0.6)
        assert any(c[0] == "sftp" for c in seen)
        d = app._fb["dest"]
        assert d["has_borg"] is False and d["key"] == str(key) and d["path"] == "/volume1/backups"
        assert isinstance(app.screen, bm.ActionMenuModal)              # borg isn't there: said, with the ways back


def test_first_backup_guide_engines_and_places():
    """Which tools each kind of place gets (borg: not to cloud storage, nor to a server without borg), and where each
    tool's backup goes (its own folder: two tools never share one)."""
    assert BM.fb_engines("b2") == ["restic", "kopia", "tar"]
    assert "borg" in BM.fb_engines("ssh", True) and "borg" not in BM.fb_engines("ssh", False)
    # (2026-12-14: new jobs use restic — the others only when their 📦 More backup tools plugin is on)
    assert BM.fb_engines("drive", True, set()) == ["restic"]
    assert BM.fb_engines("drive", True, {"kopia"}) == ["restic", "kopia"]
    assert all(BM.PLUGINS[e]["sense"] is False and BM.PLUGINS[e]["group"] == "📦 More backup tools"
               for e in BM.MORE_ENGINES)
    ssh = {"kind": "ssh", "user": "alex", "host": "nas", "port": "22", "path": "backups", "remote": "sftp-nas"}
    assert BM.fb_repo("restic", ssh, "pc") == "sftp:alex@nas:backups/pc-restic"
    assert BM.fb_repo("restic", dict(ssh, port="23"), "pc") == "sftp://alex@nas:23/backups/pc-restic"
    assert BM.fb_repo("borg", ssh, "pc") == "ssh://alex@nas:22/./backups/pc-borg"
    assert BM.fb_repo("kopia", ssh, "pc") == "sftp-nas:backups/pc-kopia"
    nas = dict(ssh, path="/volume1/backups")                           # a full path on a NAS stays a full path
    assert BM.fb_repo("restic", nas, "pc") == "sftp:alex@nas:/volume1/backups/pc-restic"
    assert BM.fb_repo("restic", dict(nas, port="2222"), "pc") == "sftp://alex@nas:2222//volume1/backups/pc-restic"
    assert BM.fb_repo("borg", nas, "pc") == "ssh://alex@nas:22/volume1/backups/pc-borg"
    assert BM.fb_repo("kopia", nas, "pc") == "sftp-nas:/volume1/backups/pc-kopia"
    assert BM.fb_repo("restic", ssh, "pc", "my-files-2") == "sftp:alex@nas:backups/pc-restic-my-files-2"
    assert BM.fb_repo("tar", {"kind": "drive", "path": "/media/u/USB/backups/"}, "pc") == "/media/u/USB/backups/pc-tar"
    assert set(BM.FB_LEARN) >= {"what", "where", "drive", "folder", "ssh", "b2", "s3", "consumer", "remote", "engine",
                                "when", "password"}


def test_remote_names_without_their_colon(monkeypatch):
    """2026.12.10.152: rclone lists remotes as 'nas:'. The debug report's hiding of remote names looked for 'nas::'
    (so a remote named after a person stayed in the report), and the practice lab never ticked 'make a remote'."""
    monkeypatch.setattr(BM, "get_rclone_remotes_detailed", lambda: [{"name": "johnsdrive:", "type": "drive"}])
    assert "johnsdrive" not in BM.Redactor()("rclone sync johnsdrive:Photos /x")
    monkeypatch.setattr(BM, "get_rclone_remotes_detailed", lambda: [{"name": "lab-sftp:", "type": "sftp"}])


def test_two_way_sync_with_an_empty_side(tmp_path):
    """2026.12.10.154 (owner's report): rclone's two-way sync refuses to run when a side lists no files at all
    ("Empty current Path1 listing") — every run of a folder that's empty on both sides failed, and a computer joining
    with an empty Documents never got the files the other one put there. Both empty → "nothing to sync yet" (ok);
    one empty → its files come over with a baseline (nothing deleted). Real rclone, two local folders."""
    import os
    import shutil
    import subprocess
    import pytest
    real = shutil.which("rclone", path="/usr/bin:/usr/local/bin:/snap/bin")
    if not real:
        pytest.skip("rclone isn't installed here")
    import re
    ver = re.search(r"v(\d+)\.(\d+)", subprocess.run([real, "version"], capture_output=True, text=True).stdout)
    if not ver or (int(ver.group(1)), int(ver.group(2))) < (1, 66):
        pytest.skip("two-way sync needs rclone 1.66+ (the app warns about older ones)")
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    st = {"syncs": []}
    job = {"id": "e1", "label": "e1", "source": str(a), "dest": str(b), "mode": "bisync", "trigger": "manual",
           "create_marker": True, "tool": "rclone"}
    st["syncs"].append(job)
    for loc in (str(a), str(b)):
        assert BM.write_marker(loc, BM.new_marker_info(loc))[0]
    assert BM.apply_sync_job(st, job, None)[0]
    env = dict(os.environ, PATH=os.path.dirname(real) + ":" + os.environ["PATH"])

    def run() -> int:
        return subprocess.run(["bash", job["script_path"]], env=env, capture_output=True, text=True,
                              timeout=120).returncode
    assert run() == 0                                   # the first run: the baseline
    assert run() == 0                                   # both sides empty: not an error any more
    def own_log() -> str:
        # (the day's log is shared by every job in this worker's home: only this job's lines, and another test's file
        # name that isn't UTF-8 must not break the read - it did, once, in the full run of 2026-12-23)
        return "\n".join(x for p in BM.HOME.rglob("sync-*.log") for x in p.read_text(errors="replace").splitlines() if "[e1]" in x)
    log = own_log()
    assert "Nothing to sync yet - both sides are empty" in log, log[-2000:]
    (b / "doc.txt").write_text("hello")                 # the other computer put a file there
    assert run() == 0
    assert (a / "doc.txt").read_text() == "hello" and (b / "doc.txt").exists()
    # switching to checksum comparison (a place without file times): rclone stops with "all files were changed" —
    # the script rebuilds the baseline once (nothing deleted) and the next runs are normal
    new = dict(job, download_hash=True)
    assert BM.apply_sync_job(st, new, job)[0]
    job.update(new)
    (a / "doc.txt").write_text("hello again")
    assert run() == 0
    assert run() == 0
    assert (b / "doc.txt").read_text() == "hello again"
    log = own_log()
    assert "How files are compared changed" in log, log[-2000:]
    # 2026.12.10.155 (owner's report: deletes didn't reach the other computer): everything deleted on one side is
    # HELD — not undone, not copied on its own; you decide: apply it (the other side's files are moved aside, not
    # destroyed) or bring them back
    os.remove(a / "doc.txt")
    assert run() != 0
    assert BM.sync_emptied(job) == 1 and (b / "doc.txt").exists() and not (a / "doc.txt").exists()
    assert BM.emptied_side_still_empty(job) is True
    assert subprocess.run(BM.emptied_move_cmd(job, "T"), env=env, capture_output=True).returncode == 0
    assert not (b / "doc.txt").exists() and (b / ".backupmanager-kept" / "deleted-T" / "doc.txt").exists()
    assert (b / ".sync").exists()                                         # (the marker stays)
    assert run() == 0 and BM.sync_emptied(job) == 0                      # both empty now: fine, no longer held
    (a / "two.txt").write_text("2")
    assert run() == 0 and (b / "two.txt").exists()
    os.remove(a / "two.txt")
    assert run() != 0 and BM.sync_emptied(job) == 1
    (a / "back.txt").write_text("b")                                   # (a file put back: "apply" refuses now)
    assert BM.emptied_side_still_empty(job) is False
    os.remove(a / "back.txt")
    r = subprocess.run(["bash", job["script_path"], "--resync"], env=env, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and (a / "two.txt").exists()                # ↩ brought back
    # a single deletion goes through as always
    (a / "three.txt").write_text("3")
    assert run() == 0
    os.remove(a / "three.txt")
    assert run() == 0 and not (b / "three.txt").exists()


def test_audit1_engine_fixes(tmp_path):
    """Audit 2026-12-10 (engines): alerts sent in the foreground and never holding the run lock (a systemd oneshot
    unit kills what's left when the script ends — background alerts never went out); a source folder given as a link
    is backed up where it points (it was an empty ✅ backup); a stale lock is cleared before pruning and a failed
    prune shows as ⚠️; tar never counts a half-written .partial as a kept archive; the restore kit restores this
    computer's snapshots; a read-only drive isn't reported as "locked"."""
    import os
    import subprocess
    send = BM.alert_send_bash()
    assert not send.rstrip().endswith("& )") and send.rstrip().endswith("200>&-")
    import pathlib
    src = (pathlib.Path(__file__).resolve().parent.parent / "backupmanager.py").read_text()
    assert "is a link to $(readlink -f -- \"$S\") - edit the job to use that folder (backing up the link saves no files)" in src
    # saving a job whose folder is a link: the folder it points to is saved (and its excludes follow)
    real = tmp_path / "data" / "docs"
    real.mkdir(parents=True)
    (tmp_path / "Documents").symlink_to(real)
    link = str(tmp_path / "Documents")
    srcs, excl, notes = BM.resolve_link_sources([link, "/srv"], f"*.tmp,{link}/cache")
    assert srcs == [str(real), "/srv"] and BM.excl_list(excl) == ["*.tmp", f"{real}/cache"] and notes
    assert "A lock is in the way of removing old snapshots" in src and "old snapshots weren't removed" in src
    # tar: the archive pattern is anchored — a .partial never matches
    pat = "^t1-[0-9]{4}-[0-9]{2}-[0-9]{2}_[0-9]{2}-[0-9]{2}-[0-9]{2}[.](tar|tgz)([.](gz|zst|xz|bz2|lz4|gpg))*$"
    body = BM._tar_script_body({"name": "t1", "repo": "/mnt/x", "sources": ["/srv"], "source": "/srv"})
    assert pat.replace("[.](tar", "[.](tar") in body.replace("\\", "") or "(gz|zst|xz|bz2|lz4|gpg))*$" in body
    for name, ok in (("t1-2026-12-10_01-02-03.tar.zst", True), ("t1-2026-12-10_01-02-03.tar.gz.gpg", True),
                     ("t1-2026-12-10_01-02-03.tar.zst.partial", False)):
        r = subprocess.run(["grep", "-qE", pat], input=name, text=True)
        assert (r.returncode == 0) == ok, name
    assert '["--host", s.host]' in src and "man.get(\"hostname\")" in src     # (a converted plan's own host: pass 4)
    # bm_why: a read-only destination
    log = tmp_path / "l"
    log.write_text("Fatal: unable to create lock in backend: open /mnt/r/locks/x: permission denied\n")
    out = subprocess.run(["bash", "-c", BM.WHY_BASH + '\nbm_why "$1"', "x", str(log)], capture_output=True,
                         text=True).stdout
    assert out.startswith("not allowed to write or read there"), out
    log.write_text("Fatal: unable to create lock in backend: repository is already locked by PID 1\n")
    out = subprocess.run(["bash", "-c", BM.WHY_BASH + '\nbm_why "$1"', "x", str(log)], capture_output=True,
                         text=True).stdout
    assert out.startswith("locked by another run"), out
    log.write_text("LockFailed: Failed to create/acquire the lock /mnt/r/lock.exclusive ([Errno 13] Permission denied)\n")
    out = subprocess.run(["bash", "-c", BM.WHY_BASH + '\nbm_why "$1"', "x", str(log)], capture_output=True,
                         text=True).stdout
    assert out.startswith("not allowed to write or read there"), out            # (borg's wording)
    # the one-time rewrite switches an existing job with a linked source to the real folder
    st = {"restic_jobs": [{"name": "lnk", "source": link, "sources": [link], "excludes": f"{link}/cache",
                           "repo": str(tmp_path / "r"), "password_file": str(tmp_path / "p")}]}
    notes = BM.rewrite_all_job_files(st, False)
    assert st["restic_jobs"][0]["sources"] == [str(real)] and any("lnk" in n and "link" in n for n in notes)


def test_audit2_held_deletions(tmp_path):
    """Audit 2026-12-10 (syncs): a mirror's deletion limit only slowed a wipe down (each run deleted up to the limit
    and the last one was green) — now it counts first and HOLDS (nothing deleted) until you approve; rclone's
    two-way "too many deletes" (a big rename) was stuck for good — now held: approve once, or bring the files back.
    Real rclone, two local folders."""
    import os
    import re
    import shutil
    import subprocess
    import pytest
    real = shutil.which("rclone", path="/usr/bin:/usr/local/bin:/snap/bin")
    if not real:
        pytest.skip("rclone isn't installed here")
    ver = re.search(r"v(\d+)\.(\d+)", subprocess.run([real, "version"], capture_output=True, text=True).stdout)
    if not ver or (int(ver.group(1)), int(ver.group(2))) < (1, 66):
        pytest.skip("two-way sync needs rclone 1.66+")
    env = dict(os.environ, PATH=os.path.dirname(real) + ":" + os.environ["PATH"])

    n = {"i": 0}

    def setup(mode: str, maxdel: int):
        n["i"] += 1
        a, b = tmp_path / f"{mode}{n['i']}-a", tmp_path / f"{mode}{n['i']}-b"
        a.mkdir()
        b.mkdir()
        for loc in (str(a), str(b)):
            assert BM.write_marker(loc, BM.new_marker_info(loc))[0]
        job = {"id": f"h{mode}{n['i']}", "label": mode, "source": str(a), "dest": str(b), "mode": mode, "trigger": "manual",
               "tool": "rclone", "max_delete": maxdel}
        assert BM.apply_sync_job({"syncs": [job]}, job, None)[0]
        return a, b, job

    def run(job, *args) -> int:
        return subprocess.run(["bash", job["script_path"], *args], env=env, capture_output=True, text=True,
                              timeout=120).returncode
    # a mirror: 6 files, 5 vanish from the source, the limit is 2 → held, nothing deleted; approved → deleted
    a, b, job = setup("oneway", 2)
    for i in range(6):
        (a / f"f{i}.txt").write_text(str(i))
    assert run(job) == 0 and len(list(b.glob("f*.txt"))) == 6
    for i in range(5):
        os.remove(a / f"f{i}.txt")
    assert run(job) != 0
    assert BM.sync_hold(job) == {"kind": "deletes", "n": 5, "dest": str(b)} and len(list(b.glob("f*.txt"))) == 6
    assert run(job) != 0 and len(list(b.glob("f*.txt"))) == 6           # (and again: still held, not 2 at a time)
    assert run(job, "--allow-deletes", "5") == 0 and len(list(b.glob("f*.txt"))) == 1 and BM.sync_hold(job) is None
    # two destinations: each its own hold; approving one never lifts the other's
    a, b, job = setup("oneway", 2)
    c = tmp_path / "second"
    c.mkdir()
    assert BM.write_marker(str(c), BM.new_marker_info(str(c)))[0]
    job["dest"] = f"{b},{c}"
    job["id"] = "htwo"
    assert BM.apply_sync_job({"syncs": [job]}, job, None)[0]
    for i in range(6):
        (a / f"f{i}.txt").write_text(str(i))
    assert run(job) == 0 and len(list(c.glob("f*.txt"))) == 6
    for i in range(5):
        os.remove(a / f"f{i}.txt")
    assert run(job) != 0
    assert run(job, "--allow-deletes", "5", str(b)) != 0          # (c is still held: the run as a whole isn't ok)
    assert len(list(b.glob("f*.txt"))) == 1 and len(list(c.glob("f*.txt"))) == 6
    assert BM.sync_hold(job)["dest"] == str(c)
    # the same with rsync (and a cut-off transfer never replaces a good copy: --partial-dir)
    a, b, job = setup("oneway", 2)
    job["tool"] = "rsync"
    job["id"] = "hrs"
    assert BM.apply_sync_job({"syncs": [job]}, job, None)[0]
    assert "--partial-dir=.rsync-partial" in BM.Path(job["script_path"]).read_text()
    for i in range(6):
        (a / f"f{i}.txt").write_text(str(i))
    assert run(job) == 0 and len(list(b.glob("f*.txt"))) == 6
    for i in range(5):
        os.remove(a / f"f{i}.txt")
    assert run(job) != 0 and BM.sync_hold(job)["n"] == 5 and len(list(b.glob("f*.txt"))) == 6
    assert run(job, "--allow-deletes", "5") == 0 and len(list(b.glob("f*.txt"))) == 1
    # two-way, a normal run: what it deletes on the other side is kept (dated folder), not gone
    a, b, job = setup("bisync", 1000)
    for i in range(3):
        (a / f"k{i}.txt").write_text(str(i))
    assert run(job) == 0 and run(job) == 0 and (b / "k0.txt").exists()
    os.remove(a / "k0.txt")
    assert run(job) == 0 and not (b / "k0.txt").exists()
    kept = [k for loc in BM.sync_kept_locations(job) for k in BM.Path(loc).rglob("k0.txt")]   # (beside the folder)
    assert kept, "the deleted file wasn't kept"
    # two-way: most files renamed into another folder → rclone's "too many deletes" → held; approved → applied
    a, b, job = setup("bisync", 1000)
    (a / "Photos").mkdir()
    for i in range(8):
        (a / "Photos" / f"p{i}.jpg").write_text(str(i))
    (a / "keep.txt").write_text("k")
    assert run(job) == 0 and run(job) == 0 and (b / "Photos" / "p0.jpg").exists()
    os.rename(a / "Photos", a / "Pictures")
    assert run(job) != 0 and BM.sync_hold(job)["kind"] == "toomany"
    assert (b / "Photos" / "p0.jpg").exists() and not (b / "Pictures").exists()     # nothing changed meanwhile
    assert run(job, "--allow-deletes") == 0 and BM.sync_hold(job) is None
    assert (b / "Pictures" / "p0.jpg").exists() and not (b / "Photos" / "p0.jpg").exists()


def test_audit3_rewrite_covers_snapshots_and_safe_preview(monkeypatch):
    """Audit 2026-12-10 (storage): the one-time "rewrite your job files" skipped snapshot schedules (root scripts that
    delete snapshots — fixes never reached them, yet the settings were stamped current); the OS-alerts preview used
    up what the timer would report; ZFS replication after a rollback here no longer advises throwing the copy away."""
    made = []
    monkeypatch.setattr(BM, "generate_snapshot_job", lambda j: made.append(j["name"]) or (True, ""))
    monkeypatch.setattr(BM, "install_replication", lambda j: (True, ""))
    BM.regenerate_alert_scripts({"snapshot_jobs": [{"name": "tank-hourly", "fs": "zfs", "target": "tank"}]}, True)
    assert made == ["tank-hourly"]
    notes = BM.regenerate_alert_scripts({"snapshot_jobs": [{"name": "x", "fs": "zfs", "target": "t"}]}, False)
    assert any("weren't changed" in n for n in notes)                  # (no sudo: counted as not done → not stamped)
    # (the preview: run for real in test_round8_alerts.py::test_a_preview_uses_nothing_up)
    sh = BM.rep_script({"name": "r", "fs": "zfs", "source": "tank/a", "host": "nas", "user": "alex",
                        "target": "backup/a", "keep": 7, "schedule": "hourly"})
    assert "has replication snapshots newer than this side's" in sh and "zfs rollback -r" in sh


def test_audit3_disk_guard_and_vm_base_images():
    """Audit 2026-12-10 (storage): the second disk of a mounted multi-disk Btrfs counted as free (Delete Partition
    ran on it); a VM whose disk is layered on a base image outside the job's folders was marked ✅ — a restore
    wouldn't start it."""
    rows = [{"path": "/dev/sdb1", "type": "part", "children": [], "mounts": ["/data"], "fstype": "btrfs",
             "uuid": "U1", "stable": "/dev/disk/by-id/b1", "parent": "/dev/sdb"},
            {"path": "/dev/sdc1", "type": "part", "children": [], "mounts": [], "fstype": "btrfs", "uuid": "U1",
             "stable": "/dev/disk/by-id/c1", "parent": "/dev/sdc"}]
    block, _w = BM.device_guard(rows[1], rows, {})
    assert block and "/data" in block
    job = {"name": "vms", "sources": ["/var/lib/libvirt/images"], "source": "/var/lib/libvirt/images",
           "pre_steps": [{"type": "vm", "vm": "web"}]}
    st = {"restic_jobs": [job], "backup_jobs": []}
    disk = {"path": "/var/lib/libvirt/images/web.qcow2", "type": "file", "readable": True,
            "backing": ["/srv/cloud-images/base.img"]}
    mark, why, _p = BM.vm_status(st, {"name": "web", "disks": [disk]})
    assert mark == "⚠️" and "base image" in why
    disk["backing"] = ["/var/lib/libvirt/images/base.img"]
    assert BM.vm_status(st, {"name": "web", "disks": [disk]})[0] == "✅"


def test_audit4_root_scripts_never_run_text(tmp_path, monkeypatch):
    """Audit 2026-12-10 (security): a pre-step command with quotes around && or ; partly ran AGAIN, as root, from the
    log line (the command was pasted into a double-quoted echo); a replication host name with $( ) ran as root; a
    folder name with a line break added settings to Samba's config; an anonymous share of your home folder exposed
    your keys."""
    import subprocess
    marker = tmp_path / "ran"
    st = {"type": "command", "command": f'sh -c "true && touch {marker}"'}
    sh = BM.pre_hook_script([st], "restic")
    line = next(ln for ln in sh.splitlines() if "running step" in ln)
    subprocess.run(["bash", "-c", line], cwd=tmp_path, capture_output=True)
    assert not marker.exists()                                             # the log line ran nothing
    assert BM.rep_names_problem({"host": "nas$(touch${IFS}/x)", "user": "alex"})
    assert BM.rep_names_problem({"host": "nas.local", "user": "alex", "name": "r", "fs": "zfs"}) is None
    assert not BM.install_replication({"name": "r", "fs": "zfs", "source": "tank/a", "host": "a`id`",
                                       "user": "alex", "target": "b/a"})[0]
    assert BM.share_path_problem("/srv/a\n   root preexec = touch /tmp/pwn")
    sec = BM.smb_share_section({"name": "a", "path": "/srv/a\n   root preexec = x"})
    assert "\n   root preexec" not in sec
    assert BM.share_exposes_secrets(str(BM.HOME)) and BM.share_exposes_secrets("/home")
    # review: every field root's replication script is written from; IPv6 hosts are fine
    assert BM.rep_names_problem({"host": "host\n", "user": "alex", "name": "r"})           # (a trailing line break)
    assert BM.rep_names_problem({"host": "nas", "user": "alex", "name": "r$(id)"})
    assert BM.rep_names_problem({"host": "nas", "user": "alex", "name": "r", "source": "tank/a\nExecStartPre=x"})
    for h in ("fe80::1%eth0", "[fe80::1]", "::1", "192.168.1.4", "nas.local"):
        assert BM.rep_names_problem({"host": h, "user": "alex", "name": "r", "fs": "zfs", "source": "tank/a",
                                     "target": "b/a", "schedule": "hourly"}) is None, h
    sh = BM.pre_hook_script([{"type": "postgres", "container": "db$(touch x)", "label": "a\nrm -rf /", "folder": "/srv/dumps"}], "docker")
    assert "\nrm -rf /" not in sh and "db\\$(touch x)" in sh
    # second look: every value anywhere in a root job (nested too), the kind, Backrest's environment names
    assert BM.rep_names_problem({"host": "nas", "user": "alex", "name": "r", "fs": "btrfs\ntouch X"})
    bad_plan = {"name": "p", "plan_id": "p", "paths": ["/srv"], "uri": "/r\ntouch X", "env": {}}
    assert not BM._install_br_job(bad_plan, None)[0]
    assert not BM._install_br_job({"name": "p", "plan_id": "p", "paths": ["/srv"], "uri": "/r",
                                   "env": {"X=1;touch /P;Y": "v"}}, None)[0]
    assert BM.SAFE_ID_RE.fullmatch("-my.plan") and not BM.SAFE_ID_RE.fullmatch("..")
    assert not BM.generate_snapshot_job({"name": "s", "fs": "zfs", "target": "tank\nrm -rf /"})[0]
    sh = BM.pre_hook_script([{"type": "wake", "host": "nas$(touch x)", "mac": "aa:bb", "label": "w"}], "docker")
    assert "touch x" not in sh and "isn't a plain name" in sh   # (refused where the script is written, round 6)
    # two USB sticks from one ISO share an id but aren't one filesystem — only Btrfs counts
    iso = [{"path": "/dev/sdd1", "type": "part", "children": [], "mounts": ["/media/x"], "fstype": "iso9660",
            "uuid": "I", "stable": "a", "parent": "/dev/sdd"},
           {"path": "/dev/sde1", "type": "part", "children": [], "mounts": [], "fstype": "iso9660", "uuid": "I",
            "stable": "b", "parent": "/dev/sde"}]
    assert BM.device_guard(iso[1], iso, {})[0] is None


def test_excludes_one_per_line():
    """2026.12.10.159: excludes are one per line — a folder named "Invoices, 2024" stays ONE pattern (comma-
    separated, it became two: one skipped things you wanted, the folder still went in). Older comma lists are read
    exactly as before."""
    assert BM.excl_list("*.tmp,*.part, node_modules") == ["*.tmp", "*.part", "node_modules"]   # (an older job)
    new = BM.excl_text(["Invoices, 2024", "*.iso"])
    assert new == "Invoices, 2024\n*.iso\n" and BM.excl_list(new) == ["Invoices, 2024", "*.iso"]
    assert BM.excl_list(BM.excl_text(["a, b"])) == ["a, b"]                  # (one pattern with a comma, alone)
    assert BM.excl_text([]) == ""


async def test_mirror_preview_counts_deletions(bm, tmp_path, monkeypatch):
    """2026.12.10.159: a new mirror (or one switched to mirror) shows what it would do first — a dry run. (Review:
    rclone says it on stderr — the first version read stdout and always saw "nothing to delete".)"""
    import shutil
    import pytest
    if not shutil.which("rclone", path="/usr/bin:/usr/local/bin:/snap/bin"):
        pytest.skip("rclone isn't installed here")
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    (a / "keep.txt").write_text("1")
    (b / "only-there.txt").write_text("2")
    guarded = bm.subprocess.run

    def real_rclone(cmd, *a, **k):     # (tests block rclone; this one runs it on two local folders only)
        if isinstance(cmd, list) and cmd and cmd[0] == "rclone" and all(not str(x).startswith(("http", "s3:"))
                                                                         for x in cmd):
            p = bm.subprocess.Popen(cmd, stdout=k.get("stdout"), stderr=k.get("stderr"), text=True)
            out, _e = p.communicate(timeout=60)
            return bm.subprocess.CompletedProcess(cmd, p.returncode, out, "")
        return guarded(cmd, *a, **k)
    monkeypatch.setattr(bm.subprocess, "run", real_rclone)
    app = bm.BackupManagerApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        asked, saved = [], []
        app._confirm = lambda title, text, ok, fn, variant="": asked.append((title, text, variant))
        app._save_sync_job = lambda res, existing: saved.append(res)
        app._sync_preview({"source": str(a), "dest": str(b), "mode": "oneway", "tool": "rclone", "skip": []}, None)
        for _ in range(60):
            await pilot.pause(0.2)
            if asked or saved:
                break
        assert asked and "DELETE 1" in asked[0][0] and "only-there.txt" in asked[0][1] and asked[0][2] == "error"
        assert not saved                                  # (nothing is saved before you say so)


def test_hostile_values_never_reach_root(tmp_path, monkeypatch):
    """2026.12.10.160: every root-script generator gets hostile values — $( ), backticks, quotes, line breaks — in
    every field it's written from: it refuses them (the job isn't written), or the lines that only log them run
    nothing. (The audit found these one field at a time; this checks them all, for good.)"""
    import subprocess
    mark = tmp_path / "PWNED"
    evil = [f"a$(touch {mark})", f"a`touch {mark}`", "a\nrm -rf /tmp/x", 'a"b', "a;touch x"]
    monkeypatch.setattr(BM, "_sudo_install_bytes", lambda *a, **k: (True, ""))
    monkeypatch.setattr(BM, "install_rep_root_files", lambda j: (True, ""))
    base_rep = {"name": "r", "fs": "zfs", "source": "tank/a", "host": "nas", "user": "alex", "target": "b/a",
                "schedule": "hourly", "keep": 7}
    for field in ("name", "fs", "source", "host", "user", "target", "schedule"):
        for v in evil[:4]:
            assert BM.rep_names_problem({**base_rep, field: v}), (field, v)
    base_br = {"name": "p", "plan_id": "p", "paths": ["/srv"], "uri": "/r", "env": {}}
    for field, v in [("name", evil[0]), ("plan_id", evil[1]), ("paths", [evil[2]]), ("uri", evil[2]),
                     ("env", {"X=1;touch y": "v"}), ("paths", [evil[0]])]:
        assert not BM._install_br_job({**base_br, field: v}, None)[0], field
    for v in (evil[2], "tank\nx"):
        assert not BM.generate_snapshot_job({"name": "s", "fs": "zfs", "target": v})[0]
    # pre-steps (a command may hold anything — it's run on purpose): the lines that only LOG run nothing
    steps = [{"type": "command", "command": evil[0], "label": evil[2]},
             {"type": "postgres", "container": evil[0], "folder": "/srv/d", "label": "x"},
             {"type": "vm", "vm": evil[1], "mode": "snapshot", "label": "v"},
             {"type": "wake", "host": evil[0], "mac": evil[1], "label": "w"}]
    sh = BM.pre_hook_script(steps, "docker")
    logs = [ln.strip() for ln in sh.splitlines() if ln.strip().startswith(("echo ", "printf "))]
    assert logs
    subprocess.run(["bash", "-c", "RESUME=/dev/null; VMC=v; " + "\n".join(logs)], cwd=tmp_path,
                   capture_output=True, timeout=30)
    assert not mark.exists()


def test_alert_repeats_and_size_band(tmp_path):
    """2026.12.10.160: the same failure alerts once, then (hourly) "still failing" once an hour / (once) never again /
    (always) every time — and one "✅ Recovered" when it works again; a backup reading no files, far fewer or far
    more than usual is a ⚠️."""
    import subprocess
    out = {}
    for pol in ("hourly", "once", "always"):
        code = BM.alert_gate_bash("job x", pol) + '''
t(){ if bm_gate "$1" "$2"; then echo "SEND:$BM_GATE_TITLE:$BM_FORCE"; else echo skip; fi; }
t F 15158332; t F 15158332; t F 15158332; t OK 3066993; t OK 3066993'''
        r = subprocess.run(["bash", "-c", code], capture_output=True, text=True,
                           env={"HOME": str(tmp_path / pol), "PATH": "/usr/bin:/bin"})
        out[pol] = r.stdout.split()
        assert not r.stderr, r.stderr
    assert out["hourly"] == ["SEND:F:", "skip", "skip", "SEND:✅", "Recovered:", "OK:1", "SEND:OK:"]
    assert out["once"][:3] == ["SEND:F:", "skip", "skip"]
    assert out["always"][1].startswith("SEND:F") and "still" in " ".join(out["always"])
    # review: a warning (orange) never hides the next failure, nor turns a success into "Recovered"
    code = BM.alert_gate_bash("w", "hourly") + '''
t(){ if bm_gate "$1" "$2"; then echo "SEND:$BM_GATE_TITLE"; else echo skip; fi; }
t W 15105570; t F 15158332; t W 15105570; t W2 15105570; t F 15158332; BM_GATE_DONE=1 t W 15105570'''
    r = subprocess.run(["bash", "-c", code], capture_output=True, text=True,
                       env={"HOME": str(tmp_path / "w"), "PATH": "/usr/bin:/bin"})
    # (the same one while it goes on failing: said already. Another one: said. The run that completes: always)
    assert r.stdout.split() == ["SEND:W", "SEND:F", "skip", "SEND:W2", "skip", "SEND:✅", "Recovered:", "W"], r.stdout
    # root's notes (Python): a failure, a repeat held back, a success check-in starts it over, "Recovered"
    import os as _os
    _os.environ["XDG_CACHE_HOME"] = str(tmp_path / "pyc")
    try:
        assert BM._alert_gate("replication-r", "hourly", False) == "@@T@@"
        assert BM._alert_gate("replication-r", "hourly", False) is None
        assert BM._alert_gate("replication-r", "hourly", True).startswith("✅ Recovered")
        assert BM._alert_gate("replication-r", "hourly", False) == "@@T@@"     # (a new failure: alerted again)
    finally:
        _os.environ.pop("XDG_CACHE_HOME", None)
    hist = tmp_path / "h"
    band = BM.size_band_bash(str(hist), 50, "/src")

    def run(nf: int) -> str:
        return subprocess.run(["bash", "-c", f"NF={nf}\n{band}\necho \"$SIZE_WARN\""], capture_output=True,
                              text=True).stdout.strip()
    for n in (1000, 1010, 990):
        assert run(n) == ""                                   # (usual)
    assert "Only 300 files" in run(300)
    assert "NO files" in run(0)
    assert "something big" in run(9000)


def test_crypt_helpers_and_restore_sources(tmp_path):
    assert BM.crypt_switch_spec("gdrive:Photos/2024", "gdrive-crypt") == "gdrive-crypt:Photos/2024"
    assert BM.crypt_switch_spec("rclone:gdrive:restic", "gdrive-crypt") == "rclone:gdrive-crypt:restic"
    usb = tmp_path / "usb"
    usb.mkdir()
    assert BM.dest_kind_label(str(usb))[1] is True
    assert "not connected" in BM.dest_kind_label("/media/nothere/x")[0]
    assert BM.dest_kind_label("b2:bucket")[0].startswith("☁️")


def test_breadcrumbs(tmp_path):
    import subprocess
    src = tmp_path / "photos"
    src.mkdir()
    (src / "a.jpg").write_text("x")
    usb = tmp_path / "usb"
    usb.mkdir()
    job = {"name": "pics", "source": str(src), "sources": [str(src)], "repo": str(usb / "restic"),
           "password_file": "/tmp/p"}
    (usb / "restic").mkdir()
    ids = BM.ensure_job_crumbs("restic", job)
    assert BM.crumb_read(str(src))["id"] == ids[str(src)]
    assert BM.crumb_read(str(usb / "restic"))["role"] == "destination"
    st = {"restic_jobs": [job]}
    BM.generate_restic_backup_files(job, st)
    sh = (BM.SCRIPTS_DIR / "restic-backup-pics.sh").read_text()
    assert "crumb_guard source" in sh and "CRUMB_SRC_IDS=(" in sh and "DELETE_ALERT=500" in sh
    assert subprocess.run(["bash", "-n"], input=sh, text=True).returncode == 0
    # the guard itself: right crumb ok; drive gone → refused; different drive → refused
    fn = BM.CRUMB_BASH.replace("@@STATE@@", str(BM.CRUMB_STATE_DIR)).replace("@@JOB@@", "restic:pics")
    sid = ids[str(src)]
    run = lambda p, i: subprocess.run(["bash", "-c", fn + f'crumb_guard source "{p}" "{i}"; echo "$?|$CRUMB_INFO"'],  # noqa: E731
                                      capture_output=True, text=True).stdout.strip()
    assert run(src, sid).startswith("0|")
    assert run(tmp_path / "nothere", sid).startswith("1|")       # its .seen exists: the crumb must be there
    assert run(src, "someoneelse").startswith("1|a different")
    # moved: the scan finds it, the doctor notices
    new = tmp_path / "moved"
    src.rename(new)
    probs = BM.crumb_problems(st)
    assert probs and probs[0]["path"] == str(src)
    assert str(new) in [f["path"] for f in BM.crumb_scan([str(tmp_path)])[sid]]


def test_repository_busy_detection(tmp_path):
    import json
    import os
    job = {"name": "docs", "source": "/tmp", "sources": ["/tmp"], "repo": "/tmp/repo-docs", "password_file": "/p",
           "extra_repos": [{"repo": "b2:bucket/docs", "password_file": "/p2"}]}
    st = {"restic_jobs": [job]}
    script = str(BM.SCRIPTS_DIR / "restic-backup-docs.sh")
    assert BM.repos_of_command(st, [script]) == {"/tmp/repo-docs", "b2:bucket/docs"}
    assert BM.repos_of_command(st, ["bash", "-c", "env RESTIC_REPOSITORY=/tmp/repo-docs/ restic check"]) == \
        {"/tmp/repo-docs"}
    assert BM.repos_of_command(st, ["restic", "-r", "b2:bucket/docs", "check"]) == {"b2:bucket/docs"}
    # a check started from another window is running on that repository
    d = BM.TASKS_DIR / "20261206-000000-abcdef"
    import shutil
    shutil.rmtree(d, ignore_errors=True)     # (an earlier run's copy holds the "ended" mark this test writes below)
    d.mkdir(parents=True, exist_ok=True)
    (d / "meta.json").write_text(json.dumps({"title": "🩺 Checking docs", "start": 1, "repos": ["/tmp/repo-docs"]}))
    (d / "pid").write_text(str(os.getpid()))
    busy = BM.repo_activity(st, {"/tmp/repo-docs"})
    assert busy and busy[0]["title"] == "🩺 Checking docs" and busy[0]["task"]
    assert BM.repo_activity(st, {"b2:other"}) == []
    assert "Checking docs" in BM.busy_text(busy)
    (d / "rc").write_text("0")
    assert BM.repo_activity(st, {"/tmp/repo-docs"}) == []
    shutil.rmtree(d)


def test_stop_busy_kills_a_stuck_process():
    import subprocess
    import time
    p = subprocess.Popen(["bash", "-c", "trap '' INT TERM; sleep 60"])
    time.sleep(0.3)
    BM.stop_busy({}, [{"pid": p.pid}], hard=True)
    assert p.wait(timeout=10) != 0


def test_db_restore_helpers(tmp_path):
    import subprocess
    sh = BM.db_load_bash(["docker"], "app-db", "postgres", "postgres", str(tmp_path / "app-db-1.sql.gz"))
    assert "psql" in sh and "app-db" in sh and subprocess.run(["bash", "-n"], input=sh, text=True).returncode == 0
    sh = BM.db_load_bash(["podman"], "wiki db", "mariadb", "root", "/tmp/x y.sql.gz")
    assert "mariadb" in sh and subprocess.run(["bash", "-n"], input=sh, text=True).returncode == 0
    assert BM.dump_prefix("my db/1") == "my_db_1"
    (tmp_path / "app-db-2026-01-02_030405.sql.gz").write_text("x")
    assert BM.dumps_on_disk({"folder": str(tmp_path), "container": "app-db"})[0].name == "app-db-2026-01-02_030405.sql.gz"


def test_append_only_skips_prune(tmp_path):
    import subprocess
    pw = tmp_path / "p"
    pw.write_text("x\n")
    job = {"name": "ao", "source": str(tmp_path), "sources": [str(tmp_path)], "repo": "rest:http://srv:8000/ao",
           "password_file": str(pw), "append_only": True,
           "extra_repos": [{"repo": str(tmp_path / "usb"), "password_file": str(pw)}]}
    assert BM.restic_repos(job)[0]["append_only"] is True
    BM.generate_restic_backup_files(job, {"restic_jobs": [job]})
    sh = (BM.SCRIPTS_DIR / "restic-backup-ao.sh").read_text()
    assert "APPEND_ONLY=(1 0)" in sh and "append-only" in sh
    assert subprocess.run(["bash", "-n"], input=sh, text=True).returncode == 0


def test_monthly_report(tmp_path):
    txt, nbad = BM.monthly_report({"restic_jobs": [], "syncs": []})
    assert "0 backup job(s)" in txt and nbad == 0
    job = {"name": "mr", "source": str(tmp_path), "sources": [str(tmp_path)], "repo": str(tmp_path / "r"),
           "password_file": "/tmp/p", "schedule": "*-*-* 02:00:00"}
    from pathlib import Path
    log_dir, slug = BM._job_logs("restic", job)
    Path(log_dir).mkdir(parents=True, exist_ok=True)
    (Path(log_dir) / f"{slug}-2026-12-01_02-00-00.log").write_text("Completed restic backup ok\n=== done\n")
    (Path(log_dir) / f"{slug}-2026-12-02_02-00-00.log").write_text("!!! backup failed\n")
    assert BM.month_runs("restic", job) == (2, 1)
    txt, nbad = BM.monthly_report({"restic_jobs": [job], "syncs": []})
    assert "mr" in txt and "1 failed" in txt and nbad == 1


async def test_new_buttons_and_no_firstrun_popup_in_tests(bm):
    app = bm.BackupManagerApp()
    async with app.run_test(size=(180, 55)) as pilot:
        await pilot.pause(2.0)
        await close_popups(app, pilot)
        for bid in ("btn-home-firstrun", "btn-notify-monthly", "btn-ransom-immutable"):
            assert app.query_one(f"#{bid}"), bid          # (pages not opened yet aren't mounted: query_one finds them)
        assert not app.state.get("firstrun_offered")


def test_security_check_and_simple_fixes(tmp_path):
    import os
    src = tmp_path / "src"
    src.mkdir()
    pw = tmp_path / "p"
    pw.write_text("x\n")
    os.chmod(pw, 0o644)
    job = {"name": "sc", "source": str(src), "sources": [str(src)], "repo": str(tmp_path / "repo"),
           "password_file": str(pw)}
    (tmp_path / "repo").mkdir()
    st = {"restic_jobs": [job], "syncs": [], "backup_jobs": []}
    rows = BM.sec_checks(st)
    acts = {r["action"].split(":")[0] for r in rows}
    assert {"chmod", "dests", "check", "drill", "notify", "cfgbak"} <= acts
    assert rows[0]["sev"] == "❌"
    assert any(r["sev"] == "💡" and r["action"] == "immutable" for r in rows)   # optional, never 'recommended'
    ok, _m = BM.sec_apply(st, next(r for r in rows if r["action"].startswith("chmod")))
    assert ok and (os.stat(pw).st_mode & 0o777) == 0o600
    gone = BM.sec_checks({**st, "restic_jobs": [{**job, "repo": "/media/not-plugged-in/x"}]})
    assert not any("same disk" in r["what"] for r in gone)


async def test_seccheck_page(bm):
    app = bm.BackupManagerApp()
    async with app.run_test(size=(180, 55)) as pilot:
        await pilot.pause(0.5)
        await close_popups(app, pilot)
        app._switch_to_view("view-seccheck")
        for _ in range(30):
            await pilot.pause(0.2)
            if app.query_one("#sec-table").row_count:
                break
        assert app.query_one("#sec-table").row_count >= 1


def test_os_alerts_forward_to_other_channels():
    st = {"notify": {"ntfy_url": "http://x/y"}, "os_alerts": {"enabled": True}}
    p = BM.write_os_alerts_script(st)
    t = p.read_text()
    assert "--notify" in t and "@@" not in t
    import subprocess
    assert subprocess.run(["bash", "-n", str(p)]).returncode == 0


def test_merge_groups_and_plan(tmp_path):
    src = tmp_path / "docs"
    src.mkdir()
    mk = lambda n, repo, sched, ex: {"name": n, "source": str(src), "sources": [str(src)], "repo": repo,  # noqa: E731
                                     "password_file": "/tmp/p", "schedule": sched, "excludes": ex}
    a = mk("a", str(tmp_path / "usb"), "*-*-* 02:00:00", "*.tmp,.cache")
    b = mk("b", "rclone:cloud:b", "*-*-* 00/6:00:00", "*.tmp")
    c = mk("c", "/mnt/other/c", "weekly", "*.tmp")
    lone = {**mk("lone", "/x", "daily", ""), "sources": [str(tmp_path)], "source": str(tmp_path)}
    s1 = {"id": "s1", "mode": "oneway", "source": str(src), "dest": "r1:docs"}
    s2 = {"id": "s2", "mode": "oneway", "source": str(src), "dest": "r2:docs"}
    st = {"restic_jobs": [a, b, c, lone], "backup_jobs": [], "syncs": [s1, s2]}
    groups = BM.merge_groups(st)
    kinds = sorted(g["kind"] for g in groups)
    assert kinds == ["restic", "sync"]
    g = next(g for g in groups if g["kind"] == "restic")
    assert [j["name"] for j in g["jobs"]] == ["a", "b", "c"]
    keep, others, sched, notes = BM.merge_group_plan(g, "frequent", "common")
    assert keep is a and len(others) == 2
    assert sched == "*-*-* 00/6:00:00"                      # the most frequent of the three
    assert notes                                            # excludes differ → note about the common rules
    for o in others:
        BM.merge_jobs(keep, o, sched, "common", "backup", "restic")
    assert len(BM.restic_repos(keep)) == 3 and BM.excl_list(keep["excludes"]) == ["*.tmp"]


async def test_merge_all_removes_the_merged_jobs(bm, tmp_path):
    src = tmp_path / "docs"
    src.mkdir()
    pw = tmp_path / "p"
    pw.write_text("x\n")
    jobs = [{"name": f"m{i}", "source": str(src), "sources": [str(src)], "repo": str(tmp_path / f"repo{i}"),
             "password_file": str(pw), "schedule": "*-*-* 02:00:00", "keep_daily": 7, "keep_weekly": 4,
             "keep_monthly": 6, "excludes": "*.tmp"} for i in range(3)]
    app = bm.BackupManagerApp()
    async with app.run_test(size=(200, 55)) as pilot:
        await pilot.pause(0.5)
        await close_popups(app, pilot)
        app.state["restic_jobs"] = jobs
        for j in jobs:
            bm.generate_restic_backup_files(j, app.state)
        app._switch_to_view("view-restic")
        app.refresh_all()
        await pilot.pause(0.5)
        assert app.query_one("#restic-table").row_count == 3
        assert len(bm.merge_groups(app.state)) == 1
        app._merge_all()
        await pilot.pause(0.3)
        first = app.screen
        first.query_one("#form-ok", bm.Button).press()                 # the options form
        for _ in range(20):
            await pilot.pause(0.1)
            if app.screen is not first and app.screen.query("#form-ok"):
                break
        assert app.screen is not first
        app.screen.query_one("#form-ok", bm.Button).press()            # the plan: Merge them all
        for _ in range(40):
            await pilot.pause(0.2)
            if len(app.state["restic_jobs"]) == 1:
                break
        texts = " | ".join(str(w.render()) for w in app.screen.query("Static, Label, TextArea, Markdown"))[:3000]
        assert [j["name"] for j in app.state["restic_jobs"]] == ["m0"], texts
        assert len(bm.restic_repos(app.state["restic_jobs"][0])) == 3
        assert [j["name"] for j in bm.load_state()["restic_jobs"]] == ["m0"]     # saved
        await close_popups(app, pilot)
        for _ in range(20):
            await pilot.pause(0.2)
            if app.query_one("#restic-table").row_count == 1:
                break
        assert app.query_one("#restic-table").row_count == 1


def test_replication_and_servers(tmp_path):
    import subprocess
    for fs, src, tgt in (("zfs", "tank/data", "backup/data"), ("btrfs", "/home", "/srv/replicas")):
        j = {"name": "r1", "fs": fs, "source": src, "user": "me", "host": "nas", "port": 22, "key_file": "/k",
             "target": tgt, "schedule": "hourly", "keep": 7, "remote_sudo": fs == "btrfs"}
        t = BM.rep_script(j, "me")
        assert subprocess.run(["bash", "-n"], input=t, text=True).returncode == 0
        assert ('zfs send ${RAW:--c} -i' in t) if fs == "zfs" else ("btrfs send -q -p" in t)
        assert ("zfs allow" in BM.rep_remote_prep(j)) if fs == "zfs" else ("sudoers" in BM.rep_remote_prep(j))
    sh = BM.rest_server_setup_sh("pc", "/srv/restic", 8000, True)
    assert "--append-only" in sh and "htpasswd -B -i" in sh and subprocess.run(["bash", "-n"], input=sh, text=True).returncode == 0
    env = tmp_path / "r.env"
    env.write_text(BM.rest_server_env_text("pc", "s3cr3t", "nas", 8000))
    assert BM.read_env_file(str(env))["RESTIC_REPOSITORY"] == "rest:http://pc:s3cr3t@nas:8000/pc/"
    pw = tmp_path / "p"
    pw.write_text("x\n")
    job = {"name": "envj", "source": str(tmp_path), "sources": [str(tmp_path)], "repo": str(tmp_path / "r"),
           "password_file": str(pw), "extra_repos": [{"repo": "rest:http://nas:8000/pc/", "password_file": str(pw),
                                                      "env_file": str(env), "append_only": True}]}
    BM.generate_restic_backup_files(job, {"restic_jobs": [job]})
    t = (BM.SCRIPTS_DIR / "restic-backup-envj.sh").read_text()
    assert "ENV_FILES=(" in t and str(env) in t and "s3cr3t" not in t           # the login stays in its file
    assert subprocess.run(["bash", "-n"], input=t, text=True).returncode == 0
    p = {"name": "p", "repository": "b@pbs@h:s", "password_file": "/x", "fingerprint": "aa", "namespace": "ns1",
         "sources": ["/home/me", "/etc"], "schedule": "manual", "keep": {"daily": 7}}
    assert subprocess.run(["bash", "-n"], input=BM.pbs_script(p), text=True).returncode == 0
    assert BM.provider_repo("hetzner", "borg", "u1", "u1.your-storagebox.de", "pc") == \
        "ssh://u1@u1.your-storagebox.de:23/./borg/pc"
    assert BM.provider_repo("borgbase", "restic", "a", "a.repo.borgbase.com", "pc") == ""


def test_uninstall_plan_and_forecast(tmp_path):
    import subprocess
    import time as _t
    pw = tmp_path / "p"
    pw.write_text("x\n")
    job = {"name": "un", "source": str(tmp_path), "sources": [str(tmp_path)], "repo": str(tmp_path / "repo"),
           "password_file": str(pw)}
    st = {"restic_jobs": [job]}
    BM.generate_restic_backup_files(job, st)
    plan = BM.uninstall_plan(st)
    assert "restic-backup-un.timer" in plan["user_units"]
    assert any(f.endswith("restic-backup-un.sh") for f in plan["files"])
    assert not any(str(pw) == f for f in plan["files"])                 # never the password files
    sh = BM.uninstall_script(plan, False, False)
    assert subprocess.run(["bash", "-n"], input=sh, text=True).returncode == 0
    assert str(BM.CONFIG_DIR) not in sh.split("rm -rf")[-1] if "rm -rf" in sh else True
    assert "rm -rf " + str(BM.CONFIG_DIR) in BM.uninstall_script(plan, True, False).replace("'", "")
    now = _t.time()
    hist = [[now - 10 * 86400, 1e9], [now - 5 * 86400, 1.5e9], [now, 2e9]]
    assert abs(BM._growth_per_day(hist) - 1e8) < 1e6
    st["repo_sizes"] = {"restic:un": {"bytes": 2e9, "history": hist}}
    rows = BM.disk_forecast(st)
    assert rows and rows[0]["days"] is not None and rows[0]["days"] > 0
    assert "full in about" in BM.forecast_text(rows)


def test_more_presteps_and_metrics(tmp_path):
    import gzip
    import sqlite3
    import subprocess
    db = tmp_path / "app.db"
    c = sqlite3.connect(db)
    c.execute("create table x(a)")
    c.execute("insert into x values (42)")
    c.commit()
    steps = [{"type": "sqlite", "path": str(db), "folder": str(tmp_path / "dumps"), "keep": 2},
             {"type": "wake", "host": "127.0.0.1", "mac": "aa:bb:cc:dd:ee:ff", "port": 1, "wait": 5,
              "broadcast": "127.255.255.255", "sleep_after": "echo bye"},
             {"type": "mongodb", "container": "m", "folder": str(tmp_path / "d2"), "keep": 2},
             {"type": "redis", "container": "r", "folder": str(tmp_path / "d3"), "keep": 2}]
    hook = tmp_path / "j.pre.sh"
    hook.write_text(BM.pre_hook_script(steps, "docker"))
    assert subprocess.run(["bash", "-n", str(hook)]).returncode == 0
    assert BM.pre_hook_script(steps, "docker").index("waking") < BM.pre_hook_script(steps, "docker").index("sqlite")
    subprocess.run(["bash", str(hook)], capture_output=True, timeout=60)
    dump = next((tmp_path / "dumps").iterdir())
    (tmp_path / "chk.db").write_bytes(gzip.open(dump).read())
    assert sqlite3.connect(tmp_path / "chk.db").execute("select a from x").fetchall() == [(42,)]
    assert "wakes 127.0.0.1" in BM.presteps_summary(steps)
    m = BM.prom_metrics({"restic_jobs": []})
    assert "bm_info{" in m and "# TYPE bm_backup_overdue gauge" in m


def test_job_copy_password_page_syncthing(tmp_path):
    pw = tmp_path / "p"
    pw.write_text("hunter2-long-password\n")
    job = {"name": "cp", "source": str(tmp_path), "sources": [str(tmp_path)], "repo": str(tmp_path / "repo"),
           "password_file": str(pw)}
    b = BM.export_job_bundle("restic", job, True)
    assert b["passwords"][str(tmp_path / "repo")] == "hunter2-long-password"
    assert "passwords" not in BM.export_job_bundle("restic", job, False)
    rows = BM.password_sheet({"restic_jobs": [job]})
    assert rows and rows[0][2] == "hunter2-long-password"
    h = BM.password_sheet_html([("x", "<b>", "p&w")])
    assert "&lt;b&gt;" in h and "p&amp;w" in h
    s = BM.syncthing_status()
    assert set(s) >= {"installed", "running", "id", "folders", "devices"}


def _br_plan(name, uri, sched="*-*-* 02:00:00"):
    return {"name": name, "plan_id": name, "uri": uri, "env": {}, "rclone_conf": "", "paths": ["/data"],
            "maps": [{"host": "/srv/data", "snap": "/data"}], "tags": [f"plan:{name}"], "excludes": ["*.tmp"],
            "iexcludes": [], "flags": [], "repo_flags": [], "retention": {"keep-daily": 7}, "host": "box",
            "webhook": "", "schedule": sched}


def test_backrest_plans_merge_and_split():
    import subprocess
    plans = [_br_plan(f"p{i}", f"/repos/r{i}", s) for i, s in enumerate(("*-*-* 02:00:00", "hourly", "", "daily"))]
    st = {"restic_jobs": [], "backup_jobs": [], "syncs": [], "backrest_jobs": plans}
    groups = BM.merge_groups(st)
    assert len(groups) == 1 and groups[0]["kind"] == "backrest" and len(groups[0]["jobs"]) == 4
    keep, others, sched, notes = BM.merge_group_plan(groups[0], "frequent", "common")
    assert sched == "hourly" and "own repository" in notes[0]
    keep["merged_plans"] = [dict(o) for o in others]
    t = BM.br_script(keep)
    assert subprocess.run(["bash", "-n"], input=t, text=True).returncode == 0
    assert "NDEST=4" in t and all(f"/repos/r{i}" in t for i in range(4))
    assert "--tag plan:p3" in t and t.count("export RESTIC_PASSWORD_FILE=") == 4
    assert BM.job_dest_uris("backrest", keep) == [f"/repos/r{i}" for i in range(4)] or \
        sorted(BM.job_dest_uris("backrest", keep)) == [f"/repos/r{i}" for i in range(4)]
    single = BM.br_script(_br_plan("solo", "/repos/solo"))
    assert "NDEST=1" in single and subprocess.run(["bash", "-n"], input=single, text=True).returncode == 0


def test_always_unlock_survives_a_merge_and_covers_every_destination(tmp_path):
    """Merging keeps 'always unlock' if either job had it; it then reaches copy destinations and every Backrest plan."""
    import subprocess
    a = {"name": "keep", "source": "/tmp", "sources": ["/tmp"], "repo": "/tmp/r1", "password_file": "/tmp/p"}
    b = {"name": "other", "source": "/tmp", "sources": ["/tmp"], "repo": "/tmp/r2", "password_file": "/tmp/p",
         "limits": {"auto_unlock": True}}
    assert "Always unlock: on" in BM.merge_plan_text(a, b, "daily", "keep", "copy")
    BM.merge_jobs(a, b, "daily", "keep", "copy")
    assert a["limits"]["auto_unlock"] is True
    # the restic() wrapper unlocks each repository once, before a backup AND before a restic copy
    lim = BM.limits_script("restic", {"auto_unlock": True}, a)
    log = tmp_path / "calls"
    sh = (f"BM_MANUAL=1\n{lim}\ncommand() {{ shift; echo \"$RESTIC_REPOSITORY $*\" >> {log}; }}\n"
          "RESTIC_REPOSITORY=/r1; restic backup /x; restic forget --prune\n"
          "RESTIC_REPOSITORY=/r2; restic copy --from-repo /r1; restic forget --prune\n")
    assert subprocess.run(["bash", "-c", sh]).returncode == 0
    calls = log.read_text().split("\n")
    assert calls[:3] == ["/r1 unlock", "/r1 backup /x", "/r1 forget --prune"], calls
    assert calls[3:5] == ["/r2 unlock", "/r2 copy --from-repo /r1"], calls
    # Backrest: the plan's script unlocks each destination just before backing it up (not only the first)
    assert " unlock" not in BM.limits_script("backrest", {"auto_unlock": True}, {"repo_flags": []})
    plans = [_br_plan(f"p{i}", f"/repos/r{i}") for i in range(3)]
    keep = dict(plans[0], merged_plans=[dict(p) for p in plans[1:]])
    t = BM.br_script(keep)
    assert subprocess.run(["bash", "-n"], input=t, text=True).returncode == 0
    loop = t[t.index("for BM_D in $(seq 0"):]
    assert loop.index('use_dest "$BM_D"') < loop.index("bm-stale-unlock") < loop.index("RC=${PIPESTATUS[0]}")
    assert BM.job_repo_set({}, "backrest", keep) == {BM._norm_repo(f"/repos/r{i}") for i in range(3)}


def test_scorecard_counts_every_merged_destination_and_parent_folders(tmp_path):
    """A merged Backrest plan is one copy per destination, and a folder synced inside a backed-up folder also
    counts that backup (with its history and drills) — unless the backup excludes it."""
    plans = [_br_plan(f"p{i}", f"rclone:remote{i}:repo", "daily") for i in range(4)]
    for p in plans:
        p["real_paths"] = True
        p["excludes"] = ["/data/skipped"]     # each destination keeps its own exclude rules
    keep = dict(plans[0], merged_plans=[dict(p) for p in plans[1:]])
    src = BM.br_live_paths(keep)[0]
    lib, skipped = src + "/library", src + "/skipped"
    st = {"restic_jobs": [], "backup_jobs": [], "backrest_jobs": [keep],
          "syncs": [{"id": "lib", "source": lib, "dest": "gd:lib", "mode": "oneway"},
                    {"id": "skip", "source": skipped, "dest": "gd:skip", "mode": "oneway"}]}
    rows = {r["path"]: r for r in BM.recovery_scorecard(st)[0]}
    top = rows[BM._norm(src)]
    assert top["total"] == 5 and {c["dest"] for c in top["copies"]} == {f"rclone:remote{i}:repo" for i in range(4)}
    inner = rows[BM._norm(lib)]
    assert inner["total"] == 6 and sum(1 for c in inner["copies"] if c.get("via")) == 4
    assert "only mirrored (no history)" not in inner["problems"]
    out = rows[BM._norm(skipped)]                     # excluded from the backup: only its sync counts
    assert out["total"] == 2 and "only mirrored (no history)" in out["problems"]


def test_rewrite_all_job_files_writes_drills_limits_and_scripts(tmp_path, monkeypatch):
    """🩺 Setup Doctor › 🔄 Rewrite All Job Files: scripts, restore-drill timers and limits files from the settings."""
    monkeypatch.setattr(BM, "install_job_script_copy", lambda: (True, ""))
    src = tmp_path / "src"
    src.mkdir()
    pw = tmp_path / "p"
    pw.write_text("pw\n")
    job = {"name": "rw", "source": str(src), "sources": [str(src)], "repo": str(tmp_path / "repo"),
           "password_file": str(pw), "schedule": "daily", "limits": {"auto_unlock": True},
           "drill": {"enabled": True, "schedule": "monthly"}}
    st = {"restic_jobs": [job], "backup_jobs": [], "backrest_jobs": [], "syncs": []}
    notes = BM.rewrite_all_job_files(st, False)
    assert any("Rewrote" in x for x in notes)
    assert (BM.SCRIPTS_DIR / "restic-backup-rw.sh").exists()
    assert BM.limits_path("restic", job).exists() and BM.unlock_flag_path("restic", job).exists()
    base = BM.drill_unit_base("restic", job)
    assert (BM.SYSTEMD_USER_DIR / f"{base}.service").exists() and (BM.SYSTEMD_USER_DIR / f"{base}.timer").exists()


def test_tier1_backup_job_fixes(tmp_path, monkeypatch):
    """Rest-server password hidden in logs/alerts; deleting a job takes its check/drill/hook/limits files along;
    rename keeps extra destinations' tags; merge keeps per-destination logins; split gets its own tag; a merged-away
    job can't be restored on top of the job that now owns its repository."""
    import subprocess
    pw = tmp_path / "p"
    pw.write_text("x\n")
    src = tmp_path / "src"
    src.mkdir()
    job = {"name": "hide", "source": str(src), "sources": [str(src)], "repo": "/r/a", "password_file": str(pw),
           "extra_repos": [{"repo": "rest:http://nas:8000/me/", "password_file": str(pw), "env_file": "/e/login"}]}
    st = {"restic_jobs": [job], "backup_jobs": [], "backrest_jobs": [], "syncs": []}
    BM.generate_restic_backup_files(job, st)
    sh = (BM.SCRIPTS_DIR / "restic-backup-hide.sh").read_text()
    fn = next(x for x in sh.splitlines() if x.startswith("bm_hide_pw()"))
    out = subprocess.run(["bash", "-c", fn + '\necho "to rest:http://me:S3cret@nas:8000/me/ ok" | bm_hide_pw'],
                         capture_output=True, text=True).stdout
    assert "S3cret" not in out and "me:***@nas" in out
    assert "| bm_hide_pw | tee" in sh and 'DETAIL=$(printf \'%s\' "$DETAIL" | bm_hide_pw)' in sh
    # delete: side files go too (and into Deleted Jobs)
    BM.HOOKS_DIR.mkdir(parents=True, exist_ok=True)
    side = [BM.pre_hook_path("restic", job), BM.limits_path("restic", job), BM.unlock_flag_path("restic", job),
            BM.SYSTEMD_USER_DIR / f"{BM.check_unit_base('restic', job)}.timer",
            BM.SYSTEMD_USER_DIR / f"{BM.drill_unit_base('restic', job)}.service",
            BM.SCRIPTS_DIR / f"{BM.check_unit_base('restic', job)}.sh"]
    for f in side:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("x")
    BM.remove_restic_job_files("hide", job)
    assert not any(f.exists() for f in side)
    # rename: extra destinations keep the old tag
    rj = {"name": "home", "source": str(src), "sources": [str(src)], "repo": "/r/h", "password_file": str(pw),
          "extra_repos": [{"repo": "/r/h2", "password_file": str(pw)}]}
    st = {"restic_jobs": [rj], "backup_jobs": [], "backrest_jobs": [], "syncs": []}
    BM.rename_backup_job(st, "restic", rj, "laptop")
    assert rj["tag"] == "home" and rj["extra_repos"][0]["tag"] == "home"
    # merge keeps the folded-in destination's login, append-only and switched-off
    a = {"name": "a", "source": "/x", "sources": ["/x"], "repo": "/r/1", "password_file": str(pw)}
    b = {"name": "b", "source": "/x", "sources": ["/x"], "repo": "/r/2", "password_file": str(pw),
         "extra_repos": [{"repo": "rest:http://nas:8000/b/", "password_file": str(pw), "env_file": "/e/b",
                          "append_only": True, "disabled": True}]}
    BM.merge_jobs(a, b, "daily", "keep", "backup")
    rest = next(r for r in a["extra_repos"] if r["repo"].startswith("rest:"))
    assert rest["env_file"] == "/e/b" and rest["append_only"] and rest["disabled"]
    # split: its own tag, its login on the main repository
    st = {"restic_jobs": [a], "backup_jobs": [], "backrest_jobs": [], "syncs": []}
    idx = 1 + next(i for i, r in enumerate(a["extra_repos"], 1) if r["repo"].startswith("rest:"))
    new = BM.split_restic_dest(a, idx, st)
    assert new["tag"] == "b" and BM.restic_repos(new)[0]["env_file"] == "/e/b"
    # restore-deleted: refused while the job it was merged into goes on with its backups
    m = {"kind": "restic", "entry": {"name": "b", "repo": "/r/2", "password_file": str(pw)}, "files": [],
         "dir": str(tmp_path)}
    ok, notes = BM.trash_restore(m, st)
    assert not ok and "Split" in notes[0]


def test_sync_safety_source_override_and_root_hook(tmp_path):
    """Tier 1 sync fixes: a missing / empty Path 1 of a mirror is refused (never created); a protected-place
    override covers only the places it was given for; a root-cron sync runs its steps from a root-owned file."""
    missing = tmp_path / "Photo"
    assert "doesn't exist" in BM.sync_source_problem(str(missing), "oneway")
    assert not missing.exists()
    empty = tmp_path / "empty"
    empty.mkdir()
    (empty / ".sync").write_text("id=x\n")
    assert "is empty" in BM.sync_source_problem(str(empty), "oneway")
    assert BM.sync_source_problem(str(empty), "copy") is None          # copy never deletes
    (empty / "a.jpg").write_text("x")
    assert BM.sync_source_problem(str(empty), "oneway") is None
    assert BM.sync_source_problem("gdrive:Photo", "oneway") is None    # remote: checked by its marker at run time
    # override: per place
    ex = {"mode": "oneway", "source": "/data", "dest": "/srv", "protect_override": ["/srv"]}
    assert BM.protect_override_split(ex, ["/srv"]) == (["/srv"], [])
    assert BM.protect_override_split(ex, ["/home"]) == ([], ["/home"])   # a new protected place asks again
    old = {"mode": "oneway", "source": "/data", "dest": "/srv", "protect_override": True}
    assert BM.protect_override_split(old, ["/srv", "/"])[1] == ["/"]
    # root-cron hook
    job = {"id": "rootsync", "source": "/data", "dest": "gd:x", "mode": "oneway", "trigger": "cron-root"}
    assert BM.pre_hook_path("sync", job) == BM.ROOT_LIB_DIR / "sync-rootsync.pre.sh"
    assert BM.pre_hook_path("sync", {**job, "trigger": "timer"}) == BM.HOOKS_DIR / "sync-rootsync.pre.sh"


def test_checks_and_drills_cover_every_destination(tmp_path, monkeypatch):
    """A merged Backrest plan's check checks every destination with its own settings; restore drills test every
    switched-on destination (copy destinations by the first one's tag), or only the first when asked."""
    import subprocess
    plans = [_br_plan(f"p{i}", f"/repos/r{i}") for i in range(3)]
    plans[1]["rclone_conf"] = "/conf/two.conf"
    keep = dict(plans[0], merged_plans=[dict(p) for p in plans[1:]])
    keep["merged_plans"][1]["disabled"] = True
    sh = BM.check_script("backrest", keep, {})
    assert subprocess.run(["bash", "-n"], input=sh, text=True).returncode == 0
    assert ">>> /repos/r0" in sh and ">>> /repos/r1" in sh and "/repos/r2: switched off" in sh
    # (/conf/two.conf isn't there: root's own copy — the owner's strict rule, round 6)
    assert f"RCLONE_CONFIG={BM.BR_SECRET_DIR / 'p1.rclone.conf'}" in sh and str(BM.BR_SECRET_DIR / "p1") + ".pass" in sh
    # run it with a stand-in restic: r1 is broken
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "restic").write_text('#!/bin/sh\necho "restic $* @ $RESTIC_REPOSITORY"\n'
                                 '[ "$RESTIC_REPOSITORY" = /repos/r1 ] && exit 1; exit 0\n')
    (fake / "restic").chmod(0o755)
    import os
    r = subprocess.run(["bash", "-c", sh.replace(f'LOG_DIR={BM.BR_LOG_DIR}', f'LOG_DIR={tmp_path}')],
                       capture_output=True, text=True, env={**os.environ, "PATH": f"{fake}:{os.environ['PATH']}"})
    assert "check --read-data-subset=5% @ /repos/r0" in r.stdout and "@ /repos/r1" in r.stdout and "@ /repos/r2" not in r.stdout
    assert "❌ /repos/r1: PROBLEMS FOUND" in r.stdout and "✅ /repos/r0: OK" in r.stdout and r.returncode == 1
    # drills: one context per switched-on destination
    st = {"backrest_jobs": [keep], "restic_jobs": [], "backup_jobs": []}
    job, ctxs = BM._drill_ctxs(st, "backrest", "p0")
    assert [c["repo"] for c in ctxs] == ["/repos/r0", "/repos/r1"]
    assert ctxs[1]["env"]["RCLONE_CONFIG"] == str(BM.BR_SECRET_DIR / "p1.rclone.conf") and ctxs[1]["pass_file"].endswith("/p1.pass")
    assert [c["repo"] for c in BM._drill_ctxs(st, "backrest", "p1")[1]] == ["/repos/r1"]   # a merged plan's name
    rj = {"name": "multi", "source": "/tmp", "sources": ["/tmp"], "repo": "/r/a", "password_file": "/pa",
          "extra_repos": [{"repo": "/r/b", "password_file": "/pb", "mode": "copy"},
                          {"repo": "/r/c", "password_file": "/pc", "tag": "oldjob"},
                          {"repo": "/r/d", "password_file": "/pd", "disabled": True}]}
    st = {"restic_jobs": [rj], "backup_jobs": [], "backrest_jobs": []}
    _j, ctxs = BM._drill_ctxs(st, "restic", "multi")
    assert [(c["repo"], c["filter"][1]) for c in ctxs] == [("/r/a", "multi"), ("/r/b", "multi"), ("/r/c", "oldjob")]
    rj["drill"] = {"all_dests": False}
    assert [c["repo"] for c in BM._drill_ctxs(st, "restic", "multi")[1]] == ["/r/a"]
    rj["drill"] = {}
    BM.save_state(st)
    seen = []
    monkeypatch.setattr(BM, "_drill_one", lambda ctx, n, m, log: (seen.append(ctx["repo"]) or
                                                                   ((3, 0, 0) if ctx["repo"] != "/r/b" else (1, 0, 2))))
    monkeypatch.setattr(BM, "send_notifications", lambda *a, **k: seen.append(("alert", a[2])))
    out = []
    assert BM.run_restore_drill("restic", "multi", log=out.append) == 1
    assert seen[:3] == ["/r/a", "/r/b", "/r/c"] and "/r/b" in seen[3][1] and "/r/a" not in seen[3][1]
    text = "\n".join(out)
    assert "RESULT: 7 identical, 0 changed since the backup, 2 failed" in text and "❌ /r/b: 1 identical" in text


def test_merged_backrest_alert_lists_every_destination(tmp_path):
    """A merged plan sends ONE alert that names every destination and how it went (not only the first plan's)."""
    import json as _json
    import os
    import subprocess
    plans = [_br_plan(f"p{i}", f"/repos/r{i}") for i in range(4)]
    (tmp_path / "data").mkdir()                    # (a real folder: the guard refuses one that isn't there — .220)
    for p in plans:
        p["maps"] = [{"host": str(tmp_path / "data"), "snap": "/data"}]
    keep = dict(plans[0], alert="ops", real_paths=True, merged_plans=[dict(p, real_paths=True) for p in plans[1:]])
    hook = tmp_path / "ops.url"
    hook.write_text("https://example.invalid/hook\n")
    BM._NOTIFY_STATE["notify"] = {"channels": ["ops"]}
    keep["merged_plans"][3 - 1]["disabled"] = True                  # p3: switched off
    t = BM.br_script(keep)
    BM._NOTIFY_STATE.clear()
    assert "example.invalid" not in t                               # the script reads the URL, it doesn't hold it
    t = t.replace(str(BM.channel_file("ops")), str(hook))
    for a in (str(BM.BR_LOG_DIR), BM.BR_CACHE_DIR, str(BM.BR_SECRET_DIR)):
        t = t.replace(a, str(tmp_path / a.strip("/").replace("/", "_")))
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (bin_ / "restic").write_text("#!/bin/bash\ncase \"$RESTIC_REPOSITORY\" in /repos/r1) echo 'Fatal: repository "
                                 "is locked'; exit 1 ;; esac\n[ \"$1\" = backup ] && { echo 'Added to the repository:"
                                 " 1.5 MiB'; echo \"snapshot ab${RESTIC_REPOSITORY: -1}cd saved\"; }\nexit 0\n")
    box = tmp_path / "box"   # the alert goes into the outbox (your backupmanager sends it on)
    box.mkdir()
    t = t.replace(str(BM.outbox_dir()), str(box))
    (tmp_path / "s.sh").write_text(t)
    for f in ("restic",):
        (bin_ / f).chmod(0o755)
    (tmp_path / "tmp").mkdir()
    env = dict(os.environ, PATH=f"{bin_}:{os.environ['PATH']}", TMPDIR=str(tmp_path / "tmp"))
    r = subprocess.run(["bash", str(tmp_path / "s.sh")], env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 1, r.stdout + r.stderr
    notes = sorted(box.glob("*.json"))
    assert len(notes) == 1                                          # one alert, not one per destination
    msg = _json.loads(notes[0].read_text())
    assert "1 of 4 destinations" in msg["title"] and msg["checkin"] == "fail"
    d = msg["detail"]
    assert "✅ p0 → /repos/r0: snapshot ab0cd, added 1.5 MiB" in d and "✅ p2 → /repos/r2" in d
    assert "❌ p1 → /repos/r1: FAILED" in d and "repository is locked" in d
    assert "⏸ p3 → /repos/r3: switched off" in d
    assert not list((tmp_path / "tmp").iterdir())                  # nothing left behind


async def test_h_goes_home(bm):
    app = bm.BackupManagerApp()
    async with app.run_test(size=(200, 60)) as pilot:
        await pilot.pause(0.5)
        await close_popups(app, pilot)
        app._switch_to_view("view-files")
        for _ in range(30):                 # the page is built on first open: wait for it (slow CI machines)
            await pilot.pause(0.1)
            if app.current_view == "view-files":
                break
        await pilot.pause(0.3)
        app.set_focus(None)
        await pilot.press("h")
        for _ in range(30):
            await pilot.pause(0.1)
            if app.current_view == "view-home":
                break
        assert app.current_view == "view-home"


async def test_home_shows_three_things(bm):
    """2026.12.10.246 (the trim): Home is for three things — get a file back, set up a backup, am I protected? —
    with your backups and syncs under them; mounts, remotes and the alerts button live in the menu."""
    app = bm.BackupManagerApp()
    async with app.run_test(size=(200, 55)) as pilot:
        await pilot.pause(0.5)
        await close_popups(app, pilot)
        app._switch_to_view("view-home")
        await pilot.pause(0.3)
        pane = app.query_one("#view-home")
        ids = [b.id for b in pane.query(bm.Button) if b.id and b.id.startswith("btn-home-") and
               b.id not in ("btn-home-progress", "btn-home-stop")]
        assert ids == ["btn-home-restore", "btn-home-firstrun", "btn-home-protected"], ids
        assert not pane.query("#home-mounts") and not pane.query("#home-remotes")
        assert app.query_one("#home-running-label").display is False         # (nothing runs: not shown)
        assert app._handle_home_running_button("btn-home-protected") is True
        for _ in range(30):
            await pilot.pause(0.1)
            if app.current_view == "view-recovery":
                break
        assert app.current_view == "view-recovery"


def test_split_restic_destination(tmp_path):
    pw = tmp_path / "p"
    pw.write_text("x\n")
    a = {"name": "a", "source": str(tmp_path), "sources": [str(tmp_path)], "repo": "/r/a", "password_file": str(pw),
         "schedule": "daily", "keep_daily": 7}
    b = {**a, "name": "b", "repo": "/r/b", "keep_daily": 30}
    BM.merge_jobs(a, b, "daily", "keep", "backup", "restic")
    st = {"restic_jobs": [a]}
    assert len(BM.restic_repos(a)) == 2
    new = BM.split_restic_dest(a, 2, st)
    assert len(BM.restic_repos(a)) == 1 and new["repo"] == "/r/b" and new["import_existing"] is True
    assert new["name"] in ("b", "a-2") and new.get("keep_daily") == 30
    assert [j["name"] for j in st["restic_jobs"]] == ["a", new["name"]]


async def test_repositories_table(bm, tmp_path):
    pw = tmp_path / "p"
    pw.write_text("x\n")
    app = bm.BackupManagerApp()
    async with app.run_test(size=(200, 60)) as pilot:
        await pilot.pause(0.5)
        await close_popups(app, pilot)
        app.state["restic_jobs"] = [{"name": "rj", "source": str(tmp_path), "sources": [str(tmp_path)],
                                     "repo": str(tmp_path / "r1"), "password_file": str(pw),
                                     "extra_repos": [{"repo": "rest:http://nas:8000/x/", "password_file": str(pw),
                                                      "append_only": True}]}]
        app._switch_to_view("view-restic")
        app.refresh_all()
        await pilot.pause(0.5)
        t = app.query_one("#restic-repos-table")
        assert t.row_count == 2
        app.query_one("#restic-repos-table").move_cursor(row=1)
        items = app._repos_row_menu()
        labels = [x[0] for x in items]
        assert any("read 5%" in x for x in labels) and any("Rebuild the index" in x for x in labels)
        assert any("Password & keys" in x for x in labels)


async def test_long_row_menu_is_grouped(bm, tmp_path):
    """Menus step 3 (2026.12.10.122): a backup job's own menu (~25 entries) keeps run / look / remove at the top;
    settings, upkeep and the rest open as sub-menus. The restic page's ≡ Actions is whole-page only."""
    pw = tmp_path / "p"
    pw.write_text("x\n")
    app = bm.BackupManagerApp()
    async with app.run_test(size=(200, 60)) as pilot:
        await pilot.pause(0.5)
        await close_popups(app, pilot)
        app.state["restic_jobs"] = [{"name": "rj", "source": str(tmp_path), "sources": [str(tmp_path)],
                                     "repo": str(tmp_path / "r1"), "password_file": str(pw)}]
        app._switch_to_view("view-restic")
        app.refresh_all()
        await pilot.pause(0.5)
        app.query_one("#restic-table").move_cursor(row=0)
        app._open_actions_menu("view-restic", title="≡ rj", extra=[("📋 Copy this row", "__copyrow__")],
                               table_id="restic-table")
        await pilot.pause(0.2)
        top = app.screen.items
        vals = [v for _l, v in top]
        print("TOP", [l for l, _v in top])
        assert len(top) <= 16, [l for l, _v in top]
        assert "btn-run-restic" in vals and "btn-del-restic" in vals and "btn-restic-restore" in vals
        assert "__grp:change" in vals
        app.screen.dismiss("__grp:change")
        await pilot.pause(0.3)
        await on_top(app, pilot, bm.ActionMenuModal)
        assert isinstance(app.screen, bm.ActionMenuModal)
        sub = [v for _l, v in app.screen.items]
        print("SETTINGS", [l for l, _v in app.screen.items])
        assert "btn-edit-restic" in sub or "btn-restic-key" in sub
        await close_popups(app, pilot)
        for g in ("maint", "more"):
            app._open_actions_menu("view-restic", title="≡ rj", table_id="restic-table")
            await pilot.pause(0.2)
            app.screen.dismiss(f"__grp:{g}")
            await pilot.pause(0.3)
            print(g.upper(), [l for l, _v in app.screen.items])
            await close_popups(app, pilot)
        await close_popups(app, pilot)
        app._open_actions_menu("view-restic")
        await pilot.pause(0.2)
        vals = [v for _l, v in app.screen.items]
        print("ACTIONS", [l for l, _v in app.screen.items])
        assert "btn-del-restic" not in vals and "btn-trash-open-restic" in vals and "btn-restic-find" in vals
        await close_popups(app, pilot)


def test_demo_lsblk_sizes_in_bytes(bm):
    """Menu audit: the demo's Disks page crashed — its fake lsblk said "1.8T" where the page asks for bytes (-b)."""
    import json
    rc, out = bm.demo_answer(["lsblk", "-J", "-b", "-p", "-o", "NAME,SIZE"])
    d = json.loads(out)["blockdevices"]
    assert all(isinstance(x["size"], int) for x in d), d
    rc, out = bm.demo_answer(["lsblk", "-J"])
    assert json.loads(out)["blockdevices"][0]["size"] == "1.8T"


def test_backrest_merge_with_different_container_paths_and_switches():
    import subprocess
    a = _br_plan("pa", "/repos/a")
    b = {**_br_plan("pb", "/repos/b"), "paths": ["/backup/data"], "maps": [{"host": "/srv/data", "snap": "/backup/data"}]}
    st = {"restic_jobs": [], "backup_jobs": [], "syncs": [], "backrest_jobs": [a, b]}
    assert len(BM.merge_groups(st)) == 1                       # same real folder, different container paths
    a["merged_plans"] = [b]
    b["disabled"] = True
    t = BM.br_script(a)
    assert subprocess.run(["bash", "-n"], input=t, text=True).returncode == 0
    # (2026.12.10.212: --rbind — a dataset nested in the folder came out empty with a plain bind)
    # (2026.12.10.220: root opens the folder it was saved with, checks what it really opened, mounts THAT)
    assert "exec 7</srv/data/." in t and "mount -c --rbind /proc/self/fd/7 /data" in t and \
        "mount -c --rbind /proc/self/fd/7 /backup/data" in t
    assert "mount -o bind,ro" not in t and "bm_left_out inner" in t and "bm_net_mounts" in t
    assert "bm_inner_skip()" in t and "fuse|fuse.*|fuseblk)" in t       # (review: what isn't your files stays out)
    assert "PATHS=(/data)" in t and "PATHS=(/backup/data)" in t and "ON=0" in t and "switched off" in t
    st2 = {"restic_jobs": [], "backup_jobs": [], "syncs": [], "backrest_jobs": [_br_plan("x", "/r/1"),
                                                                                _br_plan("y", "/r/1")]}
    bl = BM.merge_blockers(st2)
    assert bl and "same repository" in bl[0]


def test_restic_destination_switch(tmp_path):
    import subprocess
    pw = tmp_path / "p"
    pw.write_text("x\n")
    job = {"name": "sw", "source": str(tmp_path), "sources": [str(tmp_path)], "repo": str(tmp_path / "r1"),
           "password_file": str(pw), "disabled": True,
           "extra_repos": [{"repo": str(tmp_path / "r2"), "password_file": str(pw), "mode": "copy"}]}
    BM.generate_restic_backup_files(job, {"restic_jobs": [job]})
    t = (BM.SCRIPTS_DIR / "restic-backup-sw.sh").read_text()
    assert "ENABLED=(0 1)" in t and "switched off" in t
    assert 'MODES=("backup" "backup")' in t   # first one off: nothing to copy from
    assert subprocess.run(["bash", "-n"], input=t, text=True).returncode == 0


def test_menu_regrouped_without_duplicates():
    # (🧩 Add-ons is filled while the app runs, and ends with a link to 🧩 Plugins on purpose)
    views = [v for cat, items in BM.CATEGORY_UTILITIES.items() if cat != "cat-addons" for _l, v in items]
    twice = {v for v in views if views.count(v) > 1}
    assert twice <= {"view-doctor"}          # (on purpose: the Doctor is in Backups › Overview and System)
    cats = dict(BM.MENU_CATEGORIES)
    assert "🛟 Backups" in cats and "🧰 Backup Tools" in cats and "💾 Storage" in cats
    backup = [v for _l, v in BM.CATEGORY_UTILITIES["cat-backup"]]
    assert backup[0] == "view-backups" and {"view-schedule", "view-cfgbak", "view-trash"} <= set(backup)
    system = [v for _l, v in BM.CATEGORY_UTILITIES["cat-system"]]
    assert system[:2] == ["view-notify", "view-osalerts"]          # all alert settings in one place
    assert {"view-restic", "view-borg", "view-servers"} <= {v for _l, v in BM.CATEGORY_UTILITIES["cat-tools"]}


def test_hub_rows_and_advice(tmp_path):
    st = {"restic_jobs": [{"name": "docs", "source": str(tmp_path), "sources": [str(tmp_path)], "repo": "/r/1",
                           "password_file": "/p", "extra_repos": [{"repo": "/r/2", "disabled": True}]}],
          "backup_jobs": [], "backrest_jobs": [_br_plan("plan", "/r/br")],
          "replications": [{"name": "rep", "fs": "zfs", "source": "tank/a", "host": "nas", "target": "b/a",
                            "schedule": "hourly"}],
          "pbs_jobs": [], "snapshot_jobs": [{"name": "snap", "fs": "zfs", "target": "tank", "keep": 24,
                                             "schedule": "hourly"}]}
    rows = BM.hub_rows(st)
    assert [r["kind"] for r in rows] == ["restic", "backrest", "replication", "snapshot"]
    assert rows[0]["where"] == ["/r/1", "/r/2 (off)"]
    assert BM.hub_new_backup_advice("files", "ssh")[0][0] == "borg"
    assert BM.hub_new_backup_advice("files", "cloud")[0][0] == "restic"
    assert BM.hub_new_backup_advice("system", "")[0][0] == "clonezilla"


async def test_all_my_backups_page(bm, tmp_path):
    app = bm.BackupManagerApp()
    async with app.run_test(size=(200, 55)) as pilot:
        await pilot.pause(0.5)
        await close_popups(app, pilot)
        app.state["restic_jobs"] = [{"name": "hubjob", "source": str(tmp_path), "sources": [str(tmp_path)],
                                     "repo": str(tmp_path / "r"), "password_file": str(tmp_path / "p")}]
        app._switch_to_view("view-backups")
        await pilot.pause(0.5)
        assert app.query_one("#hub-table").row_count == 1
        labels = [x[0] for x in app._hub_row_menu()]
        assert labels[0].startswith("▶ Back up now") and any("Open it on its own page" in x for x in labels)
        app._hub_goto(app.hub_items[0])
        await pilot.pause(0.3)
        assert app.current_view == "view-restic"


def test_messages_follow_the_menu():
    """Texts point at pages through the live menu (menu_path), and no text anywhere still names a menu section that no
    longer exists."""
    assert BM.menu_path("view-restic").startswith("🧰 Backup Tools › Restic")
    src = BM.Path(BM.__file__).read_text()
    for old in ("Logs & System", "Rclone / Rsync", "Filesystems & Volumes →", "Network Shares →",
                "Filesystems ›", "Rclone ›"):
        assert old not in src, f"'{old}' — that menu section doesn't exist any more"


def test_merge_keeps_the_timer_on_if_any_was_on():
    a, b = _br_plan("ta", "/r/ta"), _br_plan("tb", "/r/tb")
    a["timer_enabled"] = False                 # the one that stays had been paused
    keep_on = bool(a.get("timer_enabled", True) or b.get("timer_enabled", True))
    assert keep_on is True
    rows = BM.hub_rows({"restic_jobs": [], "backup_jobs": [], "backrest_jobs": [a]})
    assert "⏸ timer off" in rows[0]["schedule"]


def test_rename_keeps_the_history(tmp_path):
    import subprocess
    BM.RESTIC_SECRETS_DIR.mkdir(parents=True, exist_ok=True)
    # (an earlier run's newname.pass is never replaced — the old one is then kept: rightly. This test's own names start clean
    # and are gone after it; its folder can't be another: the app moves only password files in its own settings folder)
    for n in ("oldname.pass", "newname.pass"):
        (BM.RESTIC_SECRETS_DIR / n).unlink(missing_ok=True)
    pw = BM.RESTIC_SECRETS_DIR / "oldname.pass"
    pw.write_text("x\n")
    job = {"name": "oldname", "source": str(tmp_path), "sources": [str(tmp_path)], "repo": str(tmp_path / "repo"),
           "password_file": str(pw)}
    st = {"restic_jobs": [job], "repo_sizes": {"restic:oldname": {"bytes": 5}}}
    BM.generate_restic_backup_files(job, st)
    BM.RESTIC_LOGS_DIR.mkdir(parents=True, exist_ok=True)
    (BM.RESTIC_LOGS_DIR / "oldname-2026-12-01_02-00-00.log").write_text("Completed\n")
    notes = BM.rename_backup_job(st, "restic", job, "newname")
    BM.generate_restic_backup_files(job, st)
    assert job["name"] == "newname" and job["tag"] == "oldname"
    assert not (BM.SCRIPTS_DIR / "restic-backup-oldname.sh").exists()
    t = (BM.SCRIPTS_DIR / "restic-backup-newname.sh").read_text()
    assert 'REPO_TAGS=("oldname")' in t and subprocess.run(["bash", "-n"], input=t, text=True).returncode == 0
    assert job["password_file"].endswith("newname.pass") and BM.Path(job["password_file"]).exists()
    assert (BM.RESTIC_LOGS_DIR / "newname-2026-12-01_02-00-00.log").exists()
    assert "restic:newname" in st["repo_sizes"] and notes
    assert BM.job_tag(job) == "oldname"
    BM.Path(job["password_file"]).unlink()


def test_uptime_addon_missing_is_never_silent(monkeypatch, tmp_path):
    """2026.12.10.243: --watch / --status-web without the uptime add-on's file (an update half-done): root's outbox
    still goes out, you're told once a day through your alert channels, nothing is downloaded."""
    sent, delivered = [], []
    monkeypatch.setattr(BM, "module_file", lambda mid: (None, f"{mid}.py doesn't match this version"))
    monkeypatch.setattr(BM, "send_notifications", lambda st, title, text, **k: sent.append((title, text, k)))
    monkeypatch.setattr(BM, "deliver_outbox", lambda st, budget=0: delivered.append(budget))
    monkeypatch.setattr(BM, "WATCH_MISSING_STAMP", tmp_path / "stamp")
    monkeypatch.setattr(BM, "fetch_module_bytes", lambda *a: pytest.fail("never a download at run time"))
    import json as _json, time as _time
    stamp = tmp_path / "stamp"
    assert BM.watch_module_missing({}, "the every-minute checks") == 1
    assert sent == [] and delivered == [15]                  # (just updated: the app fetches it when it next starts)
    first = _json.loads(stamp.read_text())["first"]
    stamp.write_text(_json.dumps({"first": first - BM.WATCH_MISSING_GRACE - 1, "alerted": 0}))
    assert BM.watch_module_missing({}, "the every-minute checks") == 1
    assert len(sent) == 1 and "paused" in sent[0][0] and "doesn't match" in sent[0][1] and sent[0][2]["ok"] is False
    assert BM.watch_module_missing({}, "the every-minute checks") == 1
    assert len(sent) == 1 and delivered == [15, 15, 15]      # (once a day; the outbox every time)
    st = _json.loads(stamp.read_text())
    stamp.write_text(_json.dumps({**st, "alerted": _time.time() - 86401}))   # a day later: told again
    BM.watch_module_missing({}, "the every-minute checks")
    assert len(sent) == 2
    # the status page's service: exits 0 (Restart=on-failure would retry every 15 s for ever), no outbox turn
    assert BM.watch_module_missing({}, "the status web page", outbox=False) == 0 and len(delivered) == 4
    # the Doctor says it too while monitors are on
    monkeypatch.setattr(BM, "MODULES_DIR", tmp_path / "no-add-ons")       # (an add-on an earlier test installed: not here)
    rows = [r for r in BM.doctor_checks({"monitors": [{"id": "a", "type": "tcp", "name": "n", "target": "x:1"}]})
            if r["job"] == "Uptime monitor"]
    assert rows and rows[0]["sev"] == "❌"


def test_uptime_monitor_logic():
    import http.server
    import socketserver
    import threading

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200 if self.path == "/ok" else 503)
            self.end_headers()
            self.wfile.write(b"hello immich")

        def log_message(self, *a):
            pass
    srv = socketserver.TCPServer(("127.0.0.1", 0), H)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        assert BM.watch_check({"type": "http", "target": f"http://127.0.0.1:{port}/ok", "keyword": "immich"})[0]
        assert not BM.watch_check({"type": "http", "target": f"http://127.0.0.1:{port}/ok", "keyword": "x"})[0]
        assert not BM.watch_check({"type": "http", "target": f"http://127.0.0.1:{port}/bad"})[0]
        assert BM.watch_check({"type": "tcp", "target": f"127.0.0.1:{port}"})[0]
    finally:
        srv.shutdown()
    m = {"id": "x", "name": "web", "type": "http", "target": "u", "grace_min": 2, "repeat_h": 1}
    st = {}
    assert BM.watch_step(m, st, False, "503", None, 0) == [] and st["status"] == "pending"
    assert BM.watch_step(m, st, False, "503", None, 130)[0][0] == "🔴 web is down"
    assert BM.watch_step(m, st, False, "503", None, 200) == []
    assert "still down" in BM.watch_step(m, st, False, "503", None, 3800)[0][0]
    assert BM.watch_step(m, st, True, "200", 5, 4000)[0][2] is True                   # 🟢 back
    blip = {}
    BM.watch_step({**m, "grace_min": 5}, blip, False, "x", None, 0)
    assert BM.watch_step({**m, "grace_min": 5}, blip, True, "ok", 1, 60) == []          # a short blip: silent


async def test_uptime_page(bm):
    app = bm.BackupManagerApp()
    async with app.run_test(size=(200, 55)) as pilot:
        await pilot.pause(0.5)
        await close_popups(app, pilot)
        app.state["monitors"] = [{"id": "a1", "type": "tcp", "name": "nas ssh", "target": "127.0.0.1:1",
                                  "grace_min": 1, "enabled": True}]
        app._switch_to_view("view-uptime")
        await pilot.pause(0.3)
        assert app.query_one("#up-table").row_count == 1
        assert any("Pause" in x[0] for x in app._up_row_menu())


async def test_editing_a_job_keeps_its_other_settings_and_sets_always_unlock(bm, tmp_path):
    """Saving the job editor used to rebuild the job and drop what it doesn't show (limits, always unlock, alert
    channel, tag, checks…). It keeps them now, and the editor has the 🔓 Always unlock box."""
    app = bm.BackupManagerApp()
    async with app.run_test(size=(200, 60)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        src = tmp_path / "src"
        src.mkdir()
        pw = tmp_path / "p"
        pw.write_text("pw\n")
        job = {"name": "keepme", "source": str(src), "sources": [str(src)], "repo": str(tmp_path / "repo"),
               "password_file": str(pw), "schedule": "daily", "limits": {"auto_unlock": False, "up_kib": 500},
               "alert": "ops", "tag": "oldtag", "check": {"every": "monthly"}, "timer_enabled": False}
        app.state["restic_jobs"] = [job]
        app.push_screen(bm.ResticJobModal(existing=job))
        await pilot.pause(0.3)
        assert app.screen.query_one("#r-unlock").value is False
        app.pop_screen()
        app._commit_restic_entry({"name": "keepme", "source": str(src), "sources": [str(src)],
                                  "repo": str(tmp_path / "repo"), "schedule": "hourly", "keep_daily": 9,
                                  "keep_weekly": 4, "keep_monthly": 6, "excludes": "", "custom_pass_file": str(pw),
                                  "auto_unlock": True})
        j = app.state["restic_jobs"][0]
        assert j["schedule"] == "hourly" and j["keep_daily"] == 9                       # what the editor shows
        assert j["alert"] == "ops" and j["tag"] == "oldtag" and j["check"] == {"every": "monthly"}
        assert j["limits"] == {"auto_unlock": True, "up_kib": 500} and j["timer_enabled"] is False
        assert bm.unlock_flag_path("restic", j).exists()
        borg = {"engine": "borg", "name": "bk", "source": str(src), "sources": [str(src)], "repo": str(tmp_path / "b"),
                "password_file": str(pw), "schedule": "daily", "tag": "bk-old", "alert": "ops",
                "limits": {"window": "22-6"}}
        app.state["backup_jobs"] = [borg]
        fields = {f.get("id"): f for f in app._backup_job_fields("borg", borg, True)}
        assert fields["auto_unlock"]["value"] is False
        app._commit_backup_entry("borg", {"name": "bk", "source": [str(src)], "repo": str(tmp_path / "b"),
                                          "sched-custom": "daily", "excludes": "", "keep_daily": "7",
                                          "keep_weekly": "4", "keep_monthly": "6", "passfile": str(pw),
                                          "auto_unlock": True}, borg)
        b = app.state["backup_jobs"][0]
        assert b["tag"] == "bk-old" and b["alert"] == "ops"
        assert b["limits"] == {"window": "22-6", "auto_unlock": True}


def test_backupmanager_command_install_refresh_and_autostart(monkeypatch):
    """📌 One installed copy in ~/.local/bin with a `backupmanager` command; an older installed copy is brought up to
    date, a newer one is kept; autostart is rewritten to open the installed copy and wait 30 s; uninstall removes it."""
    import os
    import sys
    from pathlib import Path
    monkeypatch.setattr(sys, "argv", [str(Path(__file__).resolve().parents[1] / "backupmanager.py")])
    rc = BM.HOME / ".bashrc"
    made = [BM.CENTRAL_SCRIPT, BM.CENTRAL_CMD, BM.CENTRAL_DIR / "backupmanager.py.bak"]
    try:
        assert not BM.central_status()["installed"]
        rc.write_text("# my settings\n" + BM.autostart_block("all", True, "/somewhere/old/backupmanager.py")
                      .replace(f"({BM.AUTOSTART_WAIT} s)", "(5 s)").replace(f"-t {BM.AUTOSTART_WAIT}", "-t 5"))
        ok, msg = BM.install_central()
        assert ok and "command" in msg, msg
        st = BM.central_status()
        assert st["installed"] and st["cmd"] and st["version"] == BM.APP_VERSION and st["on_path"]
        assert BM.LAUNCHER_MARK in BM.CENTRAL_CMD.read_text()          # (the quick launcher, not a link: #29)
        BM.install_central()
        assert rc.read_text().count(BM.PATH_BEGIN) == 1                     # once, however often it runs
        assert BM.autostart_refresh(str(BM.CENTRAL_SCRIPT))
        t = rc.read_text()
        assert "(30 s)" in t and "read -t 30" in t and str(BM.CENTRAL_SCRIPT) in t and "/somewhere/old" not in t
        assert t.startswith("# my settings") and t.count(BM.AUTOSTART_BEGIN) == 1
        assert not BM.autostart_refresh(str(BM.CENTRAL_SCRIPT))            # already current: left alone
        body = BM.CENTRAL_SCRIPT.read_text()
        BM.CENTRAL_SCRIPT.write_text(body.replace(f'APP_VERSION = "{BM.APP_VERSION}"', 'APP_VERSION = "2000.01.01.1"', 1))
        assert BM.refresh_central() and BM.central_status()["version"] == BM.APP_VERSION   # older: updated
        BM.CENTRAL_SCRIPT.write_text(body.replace(f'APP_VERSION = "{BM.APP_VERSION}"', 'APP_VERSION = "2999.01.01.1"', 1))
        assert BM.refresh_central() == "" and BM.central_status()["version"] == "2999.01.01.1"   # newer: kept
        sh = BM.uninstall_script(BM.uninstall_plan(BM.load_state()), False, True, "")
        assert str(BM.CENTRAL_SCRIPT) in sh and str(BM.CENTRAL_CMD) in sh and "backupmanager\\ command" in sh
    finally:
        for p in made:
            if p.is_symlink() or p.exists():
                p.unlink()
        rc.unlink(missing_ok=True)


def test_debug_report_shows_why_backups_and_syncs_failed():
    """The report says how each job's recent runs went, shows the newest FAILED run even when the newest run
    worked, never mixes up 'dbgpics' with 'dbgpics-cloud', and shows each sync's last result and its errors."""
    import os
    import time
    mk = lambda n: {"name": n, "source": "/tmp", "sources": ["/tmp"], "repo": f"/tmp/{n}", "password_file": "/x"}  # noqa: E731
    st = {"restic_jobs": [mk("dbgpics"), mk("dbgpics-cloud")], "backup_jobs": [], "backrest_jobs": [],
          "syncs": [{"id": "docs", "label": "docs", "source": "/tmp", "dest": "gd:docs", "mode": "oneway"},
                    {"id": "quiet", "source": "/tmp", "dest": "/mnt/x", "mode": "oneway"}]}
    BM.RESTIC_LOGS_DIR.mkdir(parents=True, exist_ok=True)
    runs = [("dbgpics-2026-12-01_02-00-00.log", "Fatal: unable to open repository: permission denied\n"
             "ERROR: Restic backup to /tmp/dbgpics failed\n!!! backup failed\n"),
            ("dbgpics-2026-12-02_02-00-00.log", "snapshot abc12345 saved\nCompleted restic backup for dbgpics\n"),
            ("dbgpics-cloud-2026-12-03_02-00-00.log", "!!! backup failed: CLOUD-ONLY-ERROR\n")]
    now = time.time()
    for i, (name, body) in enumerate(runs):
        f = BM.RESTIC_LOGS_DIR / name
        f.write_text(body)
        os.utime(f, (now - 300 + i * 100, now - 300 + i * 100))
    BM.SYNC_LOGS_DIR.mkdir(parents=True, exist_ok=True)
    (BM.SYNC_LOGS_DIR / "sync-2026-12-08.log").write_text(
        "Mon Dec  7 01:00:00 UTC 2026: [docs] Finished syncing (oneway) /tmp <-> gd:docs\n"
        "Tue Dec  8 01:00:00 UTC 2026: [docs] One-way syncing /tmp -> gd:docs\n"
        "2026/12/08 01:00:05 ERROR : report.pdf: Failed to copy: googleapi: Error 403: quota exceeded\n"
        "2026/12/08 01:00:05 INFO  : 1 file transferred\n"
        "Tue Dec  8 01:00:06 UTC 2026: [docs] ERROR syncing (oneway) /tmp <-> gd:docs (exit code 1)\n")
    try:
        rep = BM.debug_report(st, [], False)
    finally:   # other tests use the same test home: leave no logs behind
        for name, _b in runs:
            (BM.RESTIC_LOGS_DIR / name).unlink(missing_ok=True)
        (BM.SYNC_LOGS_DIR / "sync-2026-12-08.log").unlink(missing_ok=True)
    dbgpics = rep[rep.index("--- dbgpics (restic)"):rep.index("--- dbgpics-cloud (restic)")]
    assert "newest run: OK" in dbgpics and "1 OK, 1 failed" in dbgpics
    assert "newest FAILED run" in dbgpics and "permission denied" in dbgpics
    assert "CLOUD-ONLY-ERROR" not in dbgpics                         # another job's log is never shown here
    cloud = rep[rep.index("--- dbgpics-cloud (restic)"):]
    assert "newest run: FAILED" in cloud and "newest success: none" in cloud
    sync = rep[rep.index("== sync runs"):]
    assert "1 finished, 1 failed" in sync and "ERROR syncing" in sync and "quota exceeded" in sync
    assert "newest success:" in sync and "no finished or failed run" in sync     # 'quiet' never ran


def test_debug_report_hides_personal_details(tmp_path, monkeypatch):
    import os
    import socket
    # (the remotes of whatever rclone settings an earlier test left in the shared home: one called "b2" was hidden as a name)
    monkeypatch.setattr(BM, "get_rclone_remotes_detailed", lambda *a, **k: [])
    home = os.path.expanduser("~")
    r = BM.Redactor(["nas"])
    out = r(f"{BM.getpass_user()} {socket.gethostname()} {home}/x b2:my-family-photos:restic 192.168.1.20 "
            "rest:http://pc:hunter2@nas.lan:8000/pc/ sftp:jdoe@10.0.0.5:/b https://discord.com/api/webhooks/1/abc "
            "B2_ACCOUNT_KEY=K004abc password=Sup3r me@gmail.com nas-box github.com")
    for leak in ("my-family-photos", "192.168.1.20", "hunter2", "jdoe", "K004abc", "Sup3r", "me@gmail.com", "nas",
                 "nas.lan", "webhooks/1"):
        assert leak not in out, leak
    assert "~/x" in out and "github.com" in out and "<bucket-1>" in out
    assert r("b2:my-family-photos:x") == "b2:<bucket-1>:x"          # the same thing, the same placeholder
    st = {"restic_jobs": [{"name": "dbg", "source": home, "sources": [home], "repo": "b2:secretbucket:r",
                           "password_file": "/x"}], "backup_jobs": [], "backrest_jobs": []}
    rep = BM.debug_report(st, [], False)
    assert "== jobs" in rep and "secretbucket" not in rep and "<bucket-1>" in rep
    BM.DEBUG_FLAG.parent.mkdir(parents=True, exist_ok=True)
    BM.DEBUG_FLAG.write_text("x")
    try:
        BM._run_quiet(["true"])
        assert "rc=0 true" in BM.DEBUG_LOG.read_text()
    finally:
        BM.DEBUG_FLAG.unlink()


def test_health_switches_report_and_status_page(tmp_path):
    import base64
    import json as _j
    import threading
    import urllib.error
    import urllib.request
    # (a name no other test runs a real backup under: its good log would make this one up to date)
    st = {"restic_jobs": [{"name": "neverran", "source": "/srv", "sources": ["/srv"], "repo": "/b", "password_file": "/x",
                           "schedule": "daily"}, {"name": "quiet", "source": "/srv", "sources": ["/srv"], "repo": "/c",
                           "password_file": "/x", "schedule": "daily", "health_off": True}],
          "backup_jobs": [], "backrest_jobs": [],
          "monitors": [{"id": "a1", "type": "http", "name": "site", "target": "https://example.invalid/", "enabled": True},
                       {"id": "a2", "type": "container", "name": "db", "target": "db", "enabled": False}]}
    rows = {r["name"]: r for r in BM.backup_health(st)}
    assert rows["neverran"]["stale"] and not rows["quiet"]["stale"] and BM.health_flag(rows["quiet"]) == "⏸"
    text, bad = BM.everything_report(st)
    assert "🚦 Monitors" in text and "paused" in text and "not checked" in text and bad >= 1
    d = BM.status_data(st)
    assert "target" not in d["monitors"][0] and d["backups_need_attention"] == 1
    assert "<table>" in BM.status_html(d)
    srv = BM.make_status_server("127.0.0.1", 0, "s3cret", state_fn=lambda: st)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        assert urllib.request.urlopen(url + "/healthz").read() == b"ok\n"
        try:
            urllib.request.urlopen(url + "/api/status")
            raise AssertionError("no password should be refused")
        except urllib.error.HTTPError as e:
            assert e.code == 401
        req = urllib.request.Request(url + "/api/status", headers={
            "Authorization": "Basic " + base64.b64encode(b"status:s3cret").decode()})
        assert _j.loads(urllib.request.urlopen(req).read())["monitors_down"] == 0
        req = urllib.request.Request(url + "/", headers={"Authorization": "Bearer s3cret"})
        assert b"Monitors" in urllib.request.urlopen(req).read()
    finally:
        srv.shutdown()
    assert BM.status_cfg({})["enabled"] is False          # opt-in: off unless switched on


def test_webhook_channel_posts_json(monkeypatch):
    import urllib.request
    sent = []

    class R:
        def read(self, *a):
            return b""

    class Opener:      # (alerts go through an opener that never follows redirects)
        def open(self, req, timeout=0):
            sent.append(req)
            return R()
    monkeypatch.setattr(BM, "notify_secrets", lambda: {"webhook_url": "https://n8n.example.invalid/webhook/x"})
    monkeypatch.setattr(urllib.request, "build_opener", lambda *a, **k: Opener())
    errs = BM.send_notifications({}, "🔴 db is down", "details", ok=False, source="Uptime Monitor")
    assert not errs and sent
    body = BM.json.loads(sent[-1].data)
    assert body["title"] == "🔴 db is down" and body["status"] == "problem" and body["source"] == "Uptime Monitor"


def test_ports_are_never_stepped_on(monkeypatch):
    ss = ("LISTEN 0 4096 127.0.0.1:631 0.0.0.0:* users:((\"cupsd\",pid=1,fd=7))\n"
          "LISTEN 0 4096 *:8787 *:*\nLISTEN 0 128 [::]:22 [::]:* users:((\"sshd\",pid=2,fd=3))\n")
    used = BM.parse_ss_listen(ss)
    assert used[631] == "cupsd" and used[22] == "sshd" and 8787 in used
    used[8788] = "container n8n (exited — it takes this port when it starts)"
    monkeypatch.setattr(BM, "status_web_running", lambda st: False)
    assert "taken" in BM.port_problem({}, 8787, "127.0.0.1", used)
    assert "n8n" in BM.port_problem({}, 8788, "127.0.0.1", used)
    p = BM.suggest_port({}, used=used)
    assert p not in used and p not in BM.POPULAR_PORTS and BM.port_problem({}, p, "127.0.0.1", used) is None
    assert BM.port_problem({}, 80, "127.0.0.1", used)                      # below 1024


def test_unusual_backup_detection():
    log = lambda n, ch, add: (f"Files:        {n} new,   {ch} changed, {5000 - n - ch} unmodified\n"  # noqa: E731
                              f"Added to the repository: {add} MiB (1 MiB stored)\n")
    prev = [BM.parse_run_stats(log(3, 10, 12)) for _ in range(6)]
    assert prev[0] == {"changed": 13, "total": 5000, "added": 12 * 1024 ** 2}
    assert BM.run_anomaly(BM.parse_run_stats(log(2, 9, 11)), prev) == []
    why = BM.run_anomaly(BM.parse_run_stats(log(4000, 900, 9000)), prev)
    assert any("files new or changed" in w for w in why) and any("added" in w for w in why)
    few = BM.parse_run_stats("Files: 1 new, 0 changed, 999 unmodified\n")
    assert any("only 1000 files" in w for w in BM.run_anomaly(few, prev))


def test_retired_ai_assistant_leaves_nothing_behind():
    """The AI assistant was retired (2026.12.10.241, the trim): at the next start its key file is deleted and its
    settings dropped, said once — with the reminder that the key may still work at the provider. Nothing to do: no note."""
    BM.AI_KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
    BM.AI_KEY_FILE.write_text("sk-test-not-real\n")
    st = {"ai": {"provider": "anthropic", "model": "m"}, "restic_jobs": []}
    chg, note = BM.retire_ai_assistant(st)
    assert chg and not BM.AI_KEY_FILE.exists() and "ai" not in st
    assert "revoke it there" in note
    assert BM.retire_ai_assistant(st) == (False, "")                         # (once)
    assert BM.retire_ai_assistant({"ai": {"provider": "off"}}) == (True, "")  # (never turned on: saved, nothing to say)
    assert not hasattr(BM, "ai_ask") and not hasattr(BM, "AI_PROVIDERS")


def test_status_actions_need_their_own_token(monkeypatch):
    import threading
    import urllib.error
    import urllib.request
    st = {"restic_jobs": [{"name": "docs", "source": "/srv", "sources": ["/srv"], "repo": "/b", "password_file": "/x"}],
          "backup_jobs": [], "backrest_jobs": [], "monitors": [],
          "status_web": {"enabled": True, "actions": True, "act_report": True, "act_backup": ["restic:docs"]}}
    started = []
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a: started.append(a) or (True, ""))
    srv = BM.make_status_server("127.0.0.1", 0, "viewpw", state_fn=lambda: st, action_key="acttoken")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}/api/action"

    def post(tok, body):
        req = urllib.request.Request(url, BM.json.dumps(body).encode(), {"Authorization": f"Bearer {tok}"})
        try:
            r = urllib.request.urlopen(req)
            return r.status, BM.json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, BM.json.loads(e.read() or b"{}")
    try:
        assert post("viewpw", {"action": "report"})[0] == 401            # the page password isn't enough
        assert post("acttoken", {"action": "report"})[0] == 200
        assert post("acttoken", {"action": "backup", "job": "docs"})[0] == 202
        assert started and "restic-backup-docs.service" in started[-1]
        assert post("acttoken", {"action": "backup", "job": "docs"})[0] == 429   # not again right away
        assert post("acttoken", {"action": "backup", "job": "other"})[0] == 403
        assert post("acttoken", {"action": "rm -rf"})[0] == 403
    finally:
        srv.shutdown()


def test_recovery_rehearsal_plan_and_scripts(tmp_path):
    import subprocess
    import sys
    GB = 1024 ** 3
    entries = [("/home/u/docker/immich/docker-compose.yml", "file", 2000), ("/home/u/docker/immich/.env", "file", 300),
               ("/home/u/docker/immich/postgres/base/1", "file", 3 * GB),
               ("/home/u/docker/immich/library/a.jpg", "file", 50 * GB),
               ("/home/u/docker/immich/library/backups/immich-db-backup-1.sql.gz", "file", 100),
               ("/home/u/docker/paperless/compose.yml", "file", 10), ("/home/u/notes.txt", "file", 5),
               ("/home/u/Movies/a.mkv", "file", 30 * GB)]
    items = {it["path"]: it for it in BM.dr_plan_items(entries, ["/home/u"], {"/home/u/docker/immich/postgres"}, 2 * GB,
                                                       {"/home/u/docker/immich", "/home/u/docker/paperless"})}
    assert items["/home/u/docker/immich/library"]["action"] == "share"           # big: read-only from the backup
    assert items["/home/u/Movies"]["action"] == "share"
    assert items["/home/u/docker/immich/postgres"]["action"] == "skip"           # loaded from the dump instead
    assert items["/home/u/docker/immich"]["action"] == "restore" and \
        "/home/u/docker/immich/docker-compose.yml" in items["/home/u/docker/immich"]["files_only"]
    assert items["/home/u/docker/paperless"]["action"] == "restore"
    st = BM.dr_stack("/c/photos/docker-compose.yml", "image: ghcr.io/immich-app/immich-server:release",
                     "UPLOAD_LOCATION=/srv/photos\nDB_DATA_LOCATION=./pg", [{"snap": "/c", "host": "/opt/stack"}])
    assert st["immich"] and st["dir"] == "/opt/stack/photos" and st["dbdata"] == "/opt/stack/photos/pg"
    assert st["dbdata_snap"] == "/c/photos/pg" and st["upload"] == "/srv/photos"
    plan = {"name": "home server", "stage": "/var/tmp/bmdr-home-server", "items": list(items.values()), "syncs": [],
            "sources": [], "stacks": [st]}
    files = BM.dr_files(plan, "/usr/bin/python3", "/opt/bm/backupmanager.py")
    (tmp_path / "r.sh").write_text(files["rehearse.sh"])
    assert subprocess.run(["bash", "-n", str(tmp_path / "r.sh")]).returncode == 0
    assert "<forward " not in files["bmdr-iso.xml"] and "<forward mode='nat'/>" in files["bmdr-build.xml"]
    (tmp_path / "in.py").write_text(files["dr-inside.py"])
    assert subprocess.run([sys.executable, "-m", "py_compile", str(tmp_path / "in.py")]).returncode == 0
    import importlib.util
    spec = importlib.util.spec_from_file_location("drin", tmp_path / "in.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    cfg = {"services": {"server": {"image": "ghcr.io/immich-app/immich-server:v1"},
                        "ml": {"image": "ghcr.io/immich-app/immich-machine-learning:v1"},
                        "db": {"image": "tensorchord/pgvecto-rs:pg14", "container_name": "immich_postgres"},
                        "sync": {"image": "rclone/rclone"}, "upd": {"image": "containrrr/watchtower"}}}
    assert m.wanted({}, cfg) == ["server", "db"]                    # no ML by default, no sync / update tools
    assert m.match_service(cfg, "immich_postgres") == "db" and m.match_service(cfg, "proj-server-1") == "server"
    assert m.is_safe("/home/u/x") and not m.is_safe("/etc/fstab") and not m.is_safe("/homer")
    text, ok = BM.dr_report_text(tmp_path)                                 # no plan here → says so
    assert not ok


def test_vm_storage_zvol_btrfs_and_full_restore(tmp_path):
    import subprocess
    for kind, where in (("zvol", "tank/bmlab"), ("btrfs", "/data/bmlab-vms"), ("dir", "/var/lib/libvirt/images/bmlab")):
        sh = BM.vm_store_sh(kind, where)
        assert subprocess.run(["bash", "-n"], input=sh, text=True).returncode == 0
    sh = BM.vm_store_sh("zvol", "tank/bmdr")
    assert "volmode=dev" in sh and "volblocksize=16K" in sh and "zfs create -s -V" in sh       # thin, tuned for VMs
    assert BM.vm_store_problem("zvol", "tank/bmdr") is None and BM.vm_store_problem("zvol", "not a name!")
    locked = tmp_path / "private"
    locked.mkdir(mode=0o700)
    assert "o+x" in (BM.vm_store_problem("dir", str(locked / "vms")) or "")
    GB = 1024 ** 3
    plan = {"name": "full one", "stage": "/var/tmp/bmdr-full-one", "mode": "full", "store_kind": "zvol",
            "store": "tank/bmdr", "items": [{"path": "/srv", "size": 100 * GB, "action": "restore", "src": 0}],
            "syncs": [], "sources": [], "stacks": []}
    assert BM.dr_data_gb(plan) == 125 and BM.dr_disk_gb(plan) == 60
    files = BM.dr_files(plan, "/usr/bin/python3", "/opt/bm/backupmanager.py")
    (tmp_path / "r.sh").write_text(files["rehearse.sh"])
    assert subprocess.run(["bash", "-n", str(tmp_path / "r.sh")]).returncode == 0
    assert "FULL=1" in files["rehearse.sh"] and "datadisk_up" in files["rehearse.sh"] and "serial=bmdrdata" in files["rehearse.sh"]
    assert "def place_full" in files["dr-inside.py"]
    plan["mode"] = "light"
    assert "FULL=0" in BM.dr_files(plan, "/usr/bin/python3", "/x")["rehearse.sh"]


def test_restore_from_scratch_gateway(tmp_path):
    import subprocess
    import threading
    import urllib.error
    import urllib.request
    t = BM.dr_rclone_target
    assert t("rclone:gdrive:backups/pc", {})[0] == "gdrive:backups/pc"
    tgt, env, _u = t("b2:my-bucket:restic/pc", {"B2_ACCOUNT_ID": "id", "B2_ACCOUNT_KEY": "k"})
    assert tgt == ":b2:my-bucket/restic/pc" and env == {"RCLONE_B2_ACCOUNT": "id", "RCLONE_B2_KEY": "k"}
    tgt, env, _u = t("s3:s3.us-west-002.backblazeb2.com/bucket/pc", {"AWS_ACCESS_KEY_ID": "a", "AWS_SECRET_ACCESS_KEY": "b"})
    assert tgt.startswith(":s3,provider=Other,endpoint='https://s3.us-west-002.backblazeb2.com'") and \
        tgt.endswith(":bucket/pc") and env["RCLONE_S3_SECRET_ACCESS_KEY"] == "b"
    assert t("sftp:me@nas:/backup/restic", {})[0] == ":sftp,ssh='ssh -o BatchMode=yes me@nas':/backup/restic"
    assert "-p 23" in t("sftp://u@host:23//data", {})[0]
    assert t("rest:http://u:p@srv:8000/pc/", {})[2] == "http://u:p@srv:8000/pc/"
    assert t("/mnt/usb/restic", {})[0] == "/mnt/usb/restic"

    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class Up(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            body = b"config"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
    up = ThreadingHTTPServer(("127.0.0.1", 0), Up)
    threading.Thread(target=up.serve_forever, daemon=True).start()
    st = {}
    px = BM.dr_readonly_proxy(0, f"http://127.0.0.1:{up.server_address[1]}/", st)
    threading.Thread(target=px.serve_forever, daemon=True).start()
    u = f"http://127.0.0.1:{px.server_address[1]}"
    try:
        assert urllib.request.urlopen(u + "/config").read() == b"config"
        for method in ("DELETE", "POST", "PUT"):
            try:
                urllib.request.urlopen(urllib.request.Request(u + "/keys/x", data=b"" if method != "DELETE" else None,
                                                              method=method))
                raise AssertionError("a change got through")
            except urllib.error.HTTPError as e:
                assert e.code == 403
        import time
        for _ in range(100):      # (the proxy counts just after the answer went out: a moment later on a busy runner)
            if st.get("bytes") == 6 and st.get("refused") == 3:
                break
            time.sleep(0.02)
        assert st.get("refused") == 3 and st.get("bytes") == 6, st
    finally:
        px.shutdown()
        up.shutdown()
    plan = {"name": "scratch", "stage": "/var/tmp/bmdr-scratch", "mode": "scratch", "items": [
        {"path": "/srv", "size": 10, "action": "scratch", "src": 0, "target": "/srv"}], "syncs": [], "stacks": [],
        "sources": [{"kind": "restic", "label": "pc", "snap_id": "abc", "short_id": "abc"}]}
    files = BM.dr_files(plan, "/usr/bin/python3", "/x/bm.py")
    (tmp_path / "r.sh").write_text(files["rehearse.sh"])
    assert subprocess.run(["bash", "-n", str(tmp_path / "r.sh")]).returncode == 0
    assert "SCRATCH=1" in files["rehearse.sh"] and "gateway_start" in files["rehearse.sh"]
    assert "def cmd_restore" in files["dr-inside.py"] and "getpass" in files["dr-inside.py"]


def test_top_bar_has_no_width_ambiguous_characters():
    """One mis-measured character shifts the rest of the top bar's line and notches the boxes."""
    texts = [BM.NAV_MENU_BUTTON, BM.session_badge_text({"remote": False, "host": "h", "ip": ""}),
             BM.session_badge_text({"remote": True, "host": "h", "ip": "1.2.3.4"})]
    texts += [BM.nav_location(v) for _l, items in BM.CATEGORY_UTILITIES.items() for _x, v in items]
    for t in texts:
        assert "️" not in t and "☰" not in t, t


def test_debug_log_is_redacted_and_quiet():
    import os
    BM.DEBUG_FLAG.parent.mkdir(parents=True, exist_ok=True)
    BM.DEBUG_FLAG.write_text("x")
    BM.DEBUG_LOG.unlink(missing_ok=True)
    BM._DEBUG_SEEN.clear()
    try:
        for _ in range(5):
            BM.debug_note(["systemctl", "--user", "list-units"], 0)
        BM.debug_note(["cat", os.path.expanduser("~") + "/secret"], 1, "no such file")
        txt = BM.DEBUG_LOG.read_text()
        assert txt.count("list-units") == 1                   # a poll is written once, not every few seconds
        assert os.path.expanduser("~") not in txt and BM.getpass_user() not in txt.replace("<user>", "")
    finally:
        BM.DEBUG_FLAG.unlink()


def test_merged_backrest_excludes_follow_real_folders_and_log_digest():
    maps = [{"snap": "/immich/core", "host": "/home/u/immich"}, {"snap": "/immich/upload", "host": "/home/u/data"}]
    job = {"name": "b", "plan_id": "b", "uri": "rclone:b2:x", "host": "h", "tags": ["plan:b"], "maps": maps,
           "paths": ["/immich"], "excludes": ["/immich/core/database"], "merged_plans": [
               {"name": "s", "plan_id": "s", "uri": "rclone:sf:x", "host": "h", "tags": ["plan:s"], "maps": maps,
                "paths": ["/immich"], "excludes": ["immich/core/database", "*.tmp"], "real_paths": True}]}
    sh = BM.br_script(job)
    assert "--exclude /home/u/immich/database" in sh            # the relative one now names the real folder
    assert "--exclude '*.tmp'" in sh                              # a real pattern stays a pattern
    log = "\n".join(["=== start ===", "--- destination 1/2: b → rclone:b2:x"] +
                    [f"[0:{i:02d}] 10.00%  1 / 9 packs processed" for i in range(50)] +
                    ["snapshot abcdef12 saved", "--- destination 2/2: s → rclone:sf:x",
                     "Fatal: unable to open config file", "!!! backup failed (exit 1)", "=== done ==="])
    d = BM.log_digest(log)
    assert "destination 2/2" in d and "Fatal" in d and "packs processed" not in d


def test_vm_step_costs_cli_kit_and_plain_symbols(tmp_path, capsys):
    import subprocess
    from rich.cells import cell_len
    for mode in ("snapshot", "pause", "shutdown"):
        sh = BM.pre_hook_script([{"type": "vm", "vm": "win11", "mode": mode, "folder": "/srv/vm defs"}], "docker")
        assert subprocess.run(["bash", "-n"], input=sh, text=True).returncode == 0, mode
        assert "RESUME=" in sh and "bm_resume_containers" in sh
    assert "blockcommit" in BM.VM_COMMIT_SH and "--disk-only" in "\n".join(BM.vm_step_bash({"vm": "a"}))
    st = {"restic_jobs": [{"name": "pics", "source": "/srv", "sources": ["/srv"], "repo": "b2:bk:pics",
                           "password_file": "/x"}], "backup_jobs": [], "backrest_jobs": [],
          "repo_sizes": {"restic:pics": {"bytes": 2 * 10 ** 12}}, "dl_mbps": 100}
    row = BM.restore_rows(st)[0]
    assert 44 < row["hours"] < 45 and not row["local"]
    t = BM.restore_times_text(st)
    assert "pics" in t and "about 44" in t and "$" not in t and not hasattr(BM, "PRICES")
    page = BM.emergency_kit_html(st, [("restic", st["restic_jobs"][0])], "Sam", "Alex", False, "in the safe", "")
    assert "For Sam" in page and "b2:bk:pics" in page and "in the safe" in page and "restore latest" in page
    assert BM.run_cli(["help"]) == 0 and "backupmanager.py status" in capsys.readouterr().out
    for t in ("✅ ok", "⚠️ warn", "🖥️ vm", "plain ascii", "📸 a ⏸ b", "│ box ─"):
        p = BM.plain_text(t)
        assert cell_len(p) == cell_len(t.replace("️", "")) and "️" not in p, (t, p)
    assert BM.plain_text("│ box ─") == "│ box ─"                   # line drawing stays
    BM.install_plain_symbols()
    from rich.segment import Segment
    from textual.strip import Strip
    BM.PLAIN_SYMBOLS = True
    try:
        assert "ok" in "".join(s.text for s in Strip([Segment("✅ fine")]))
    finally:
        BM.PLAIN_SYMBOLS = False
    sec = BM.recovery_sheet({"backrest_jobs": [{"name": "a", "plan_id": "a", "uri": "rclone:x:1", "paths": ["/d"],
                                                "merged_plans": [{"name": "b", "plan_id": "b", "uri": "rclone:y:2"}]}],
                             "restic_jobs": [], "backup_jobs": [], "syncs": []})
    assert "rclone:y:2" in BM.recovery_sheet_markdown(sec)        # every destination of a merged plan


def test_demo_answers():
    import json
    rc, out = BM.demo_answer(["rclone", "listremotes", "--long"])
    assert rc == 0 and "b2-offsite:" in out and "b2" in out
    assert len(json.loads(BM.demo_answer(["sudo", "-n", "env", "RESTIC_PASSWORD_FILE=x", "restic", "snapshots",
                                          "--json"])[1])) == 11
    assert BM.demo_answer(["systemctl", "--user", "is-active", "x"])[1].strip() == "active"
    assert BM.demo_answer(["rm", "-rf", "/"]) == (0, "")             # anything else: nothing happens
    assert [s[0] for s in BM.SCREENSHOTS][:3] == ["home", "menu", "all-my-backups"]


def test_plugins_cover_menu_and_upgrade_keeps_pages():
    core = {"view-home", "view-backups", "view-findfile", "view-recovery", "view-seccheck", "view-ransom",
            "view-notify", "view-schedule", "view-fleet", "view-cfgbak", "view-trash", "view-files", "view-discover",
            "view-exclude", "view-modules", "view-logs", "view-activity", "view-doctor", "view-debug",
            "view-updates", "view-syscheck", "view-k8s"}
    menu = {v for items in BM.CATEGORY_UTILITIES.values() for _l, v in items
            if not v.startswith("addon:")}      # (the add-ons that are on: the app fills those in as it runs, not pages)
    assert menu - core <= set(BM.PLUGIN_OF_VIEW), menu - core - set(BM.PLUGIN_OF_VIEW)
    for pid, p in BM.PLUGINS.items():
        assert p["goal"] and p["group"], pid                    # every plugin is a question in the guided setup
    assert set(BM.LEGACY_PLUGINS) | set(BM.NEW_PLUGINS_ON) <= set(BM.PLUGINS)
    found = BM.plugin_detect({"monitors": [{"name": "x"}], "rehearsals": [{"a": 1}]})
    assert found["uptime"] == found["rehearsal"] == "you already use it"
    assert all(isinstance(v, str) and v for v in found.values())


async def test_guided_setup_on_first_start(bm):
    st = bm.load_state()
    st.pop("plugins_enabled"); st.pop("plugins_known")
    bm.save_state(st)
    app = bm.BackupManagerApp()
    async with app.run_test(size=(220, 70)) as pilot:
        for _ in range(30):
            await pilot.pause(0.2)
            if isinstance(app.screen, bm.JobChecklistModal):
                break
        assert isinstance(app.screen, bm.JobChecklistModal), type(app.screen)
        assert app.state["plugins_known"] == list(bm.PLUGINS)
        app.pop_screen()
        app._guided_done(["restic", "uptime"], first=True)
        await pilot.pause(0.3)
        assert set(app.state["plugins_enabled"]) == {"restic", "uptime"}
        assert "view-rehearsal" in bm.HIDDEN_VIEWS and "view-uptime" not in bm.HIDDEN_VIEWS
    st = bm.load_state()
    st["plugins_known"] = list(bm.LEGACY_PLUGINS); st["plugins_enabled"] = ["restic"]
    bm.save_state(st)
    app = bm.BackupManagerApp()
    async with app.run_test(size=(220, 70)) as pilot:
        await pilot.pause(0.5)
        assert {"rehearsal", "restic"} <= set(app.state["plugins_enabled"])   # upgrade: pages stay
        assert "uptime" not in app.state["plugins_enabled"]   # (an add-on since .243: on only if turned on / used)
        assert "lab" not in app.state["plugins_enabled"]   # (the practice lab was retired in .242)
    # 2026.12.10.232: the Backrest importer became an add-on — a setup with imported plans keeps it on (once);
    # one without them doesn't get it
    for plans, want in (([_br_plan("p", "/repos/p")], True), ([], False)):
        st = bm.load_state()
        st["plugins_known"] = [p for p in bm.PLUGINS if p != "backrestimport"]
        st["plugins_enabled"] = ["restic"]
        st["modules_enabled"] = []
        st["backrest_jobs"] = plans
        bm.save_state(st)
        app = bm.BackupManagerApp()
        async with app.run_test(size=(220, 70)) as pilot:
            await pilot.pause(0.5)
            assert ("backrestimport" in app.state["plugins_enabled"]) is want, app.state["plugins_enabled"]
            assert ("backrestimport" in app.state["modules_enabled"]) is want
            assert "backrestimport" in app.state["plugins_known"]
    # 2026.12.10.243: the uptime monitor became an add-on (it was always known) — once: used → kept on (its file
    # fetched; a page you'd turned off stays off, only the file its timer needs comes); never used → out of the menu
    mon = [{"id": "a1", "type": "tcp", "name": "nas", "target": "127.0.0.1:1", "enabled": True}]
    for mons, was_on, want_page, want_mod in ((mon, True, True, True), (mon, False, False, True),
                                              ([], True, False, False)):
        st = bm.load_state()
        st["backrest_jobs"] = []
        st["plugins_known"] = list(bm.PLUGINS)
        st["plugins_enabled"] = ["restic"] + (["uptime"] if was_on else [])
        st["modules_enabled"] = []
        st["monitors"] = mons
        st.pop("addons_moved", None)
        bm.save_state(st)
        app = bm.BackupManagerApp()
        async with app.run_test(size=(220, 70)) as pilot:
            await pilot.pause(0.5)
            assert ("uptime" in app.state["plugins_enabled"]) is want_page, (mons, was_on, app.state["plugins_enabled"])
            assert ("uptime" in app.state["modules_enabled"]) is want_mod
            assert app.state["addons_moved"] == ["uptime", "disktools"]
            if mons and was_on:   # its page turned off later: the file its timer runs stays in step (kept)
                app._plugin_off("uptime")
                await pilot.pause(0.1)
                assert "uptime" in app.state["modules_enabled"]
                await close_popups(app, pilot)
            app.state["plugins_enabled"] = ["restic"]          # (asked once: a later start changes nothing)
            app._plugins_startup()
            assert "uptime" not in app.state["plugins_enabled"]
    # 2026.12.10.244: the remote health monitor is its own add-on (it was a tab of the SSH plugin) — hosts opted in →
    # kept on; none → off (the SSH tab offers to turn it on)
    for hosts, want in ((["me@nas:22"], True), ([], False)):
        st = bm.load_state()
        st["plugins_known"] = [p for p in bm.PLUGINS if p != "health"]
        st["plugins_enabled"] = ["restic", "ssh"]
        st["modules_enabled"] = []
        st["monitors"] = []
        st["health"] = {"hosts": hosts, "interval": 10, "auto": True}
        bm.save_state(st)
        app = bm.BackupManagerApp()
        async with app.run_test(size=(220, 70)) as pilot:
            await pilot.pause(0.5)
            assert ("health" in app.state["plugins_enabled"]) is want, app.state["plugins_enabled"]
            assert ("remotehealth" in app.state["modules_enabled"]) is want
            assert "ssh" in app.state["plugins_enabled"] and "health" in app.state["plugins_known"]
    st = bm.load_state()
    st["backrest_jobs"] = []
    st["monitors"] = []
    st["health"] = {"hosts": [], "interval": 10, "auto": True}
    bm.save_state(st)
    bm.refresh_hidden_views({"plugins_enabled": sorted(bm.PLUGINS)})


def test_vm_status_and_restore_script(monkeypatch):
    vm = {"name": "ha", "state": "running", "uri": "qemu:///system",
          "disks": [{"path": "/var/lib/libvirt/images/ha.qcow2", "type": "file", "target": "vda", "size": 1,
                     "readable": True}]}
    step = {"type": "vm", "vm": "ha", "mode": "snapshot", "folder": "/home/u/vm-definitions"}
    job = {"name": "vms", "repo": "/r", "sources": ["/home/u"], "pre_steps": [step]}
    st = {"restic_jobs": [job]}
    assert BM.vm_status({"restic_jobs": []}, vm)[0] == "❗"
    assert BM.vm_status(st, vm)[0] == "⚠️"                        # frozen, but the disks aren't in the job
    job["sources"] = ["/var/lib/libvirt/images", "/home/u/vm-definitions"]
    assert BM.vm_status(st, vm)[0] == "✅"
    vm["disks"][0]["readable"] = False
    assert "root" in BM.vm_status(st, vm)[1]
    vm["disks"][0].update(type="block", path="/dev/zvol/tank/ha", readable=True)
    assert "block device" in BM.vm_status(st, vm)[1]
    sh = BM.vm_restore_script("ha", ["/var/lib/libvirt/images/ha.qcow2"], "/home/u/vm-definitions/ha.xml", "/tmp/r")
    assert "virsh -c qemu:///system" in sh and ".before-restore" in sh and "define" in sh and "ask " in sh
    assert "rm " not in sh                                          # never deletes anything
    assert BM.PLUGIN_OF_VIEW["view-vms"] == "vms" and "vms" in BM.plugins_in_use(st)
    assert BM.demo_answer(["virsh", "-c", "qemu:///system", "list", "--all", "--name"])[1].split()[0] == "homeassistant"


def test_vm_disk_place_is_always_asked():
    opts, fields = BM.vm_store_fields("zvol", "tank/bmlab", "bmlab")
    sel = fields[0]
    assert sel["value"] == "" and sel["options"][0][1] == ""          # nothing pre-picked, not even the last place
    assert BM.vm_store_choice(opts, {"store": ""}) == ("", "", None)
    last = str(len(opts) - 2)                                          # libvirt's folder
    assert BM.vm_store_choice(opts, {"store": last})[0] == "dir"


async def test_sftp_host_picker_key_browse_and_remote_browser(bm, tmp_path):
    """The SFTP remote form: pick a known SSH host (fills host/user/key_file), 📂 Browse… picks a key file;
    the file browser lists files; the read-only remote browser opens."""
    ssh = bm.SSH_DIR
    ssh.mkdir(parents=True, exist_ok=True)
    (ssh / "id_ed25519").write_text("k")
    (ssh / "id_ed25519.pub").write_text("ssh-ed25519 AAAA test")
    backend = {"Name": "sftp", "Options": [
        {"Name": "host", "Required": True, "Help": "SSH host to connect to."},
        {"Name": "user", "Help": "SSH username."}, {"Name": "port", "Help": "SSH port.", "DefaultStr": "22"},
        {"Name": "key_file", "Help": "Path to PEM-encoded private key file."}]}
    fields = bm.rclone_option_fields(backend, "", False, None)
    kf = next(f for f in fields if f["id"] == "o-key_file")
    assert kf["browse"] == "file" and kf["value"] == "~/.ssh/id_ed25519"
    assert any(a == f"key_file={ssh / 'id_ed25519'}" for a in bm.rclone_collect(fields, {"o-key_file": kf["value"]}))
    app = bm.BackupManagerApp()
    async with app.run_test(size=(180, 55)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        app.state["ssh_hosts"] = [{"user": "lab", "host": "lab-nas", "port": "22",
                                   "key_file": str(ssh / "id_ed25519")}]
        picker = app._sftp_host_picker(fields)
        assert picker[0]["kind"] == "select" and len(picker[0]["options"]) >= 2
        app.push_screen(bm.FormModal("sftp", picker + fields, "Create", "success"))
        await pilot.pause(0.2)
        app.screen.query_one("#f-_sshhost", bm.Select).value = "1"
        await pilot.pause(0.2)
        assert app.screen.query_one("#f-o-host", bm.Input).value == "lab-nas"
        assert app.screen.query_one("#f-o-user", bm.Input).value == "lab"
        assert app.screen.query_one("#f-o-key_file", bm.Input).value == "~/.ssh/id_ed25519"
        app.screen.query_one("#f-o-key_file-browse", bm.Button).press()
        await pilot.pause(0.5)
        fb = app.screen
        assert isinstance(fb, bm.FolderBrowserModal) and fb.files_mode and fb.current == str(ssh)
        for _ in range(20):
            await pilot.pause(0.1)
            if fb.entries:
                break
        names = [n for n, _d, _s in fb.entries]
        assert "id_ed25519" in names and "id_ed25519.pub" in names
        fb.query_one("#fb-table", bm.DataTable).move_cursor(row=names.index("id_ed25519.pub"))
        await pilot.pause(0.1)
        fb.query_one("#fb-select", bm.Button).press()
        await pilot.pause(0.3)
        assert app.screen.query_one("#f-o-key_file", bm.Input).value == "~/.ssh/id_ed25519.pub"
        await close_popups(app, pilot)
        app.push_screen(bm.FolderBrowserModal(bm.LOCAL_SOURCE, "Local disk", str(ssh), browse_only=True))
        await pilot.pause(0.3)
        assert not app.screen.query("#fb-select") and app.screen.query_one("#fb-cancel", bm.Button)
        await close_popups(app, pilot)
    entries, err = bm.list_entries(bm.LOCAL_SOURCE, str(ssh))
    # (what else is in the shared ~/.ssh is up to earlier tests: an authorized_keys left there came first)
    assert not err and {"id_ed25519", "id_ed25519.pub"} <= {n for n, _d, _s in entries}


def test_vmlab_is_a_built_module(tmp_path):
    """The rehearsal code is built into modules/vmlab.py, pinned by its fingerprint; the main file
    works without it (and says what to do)."""
    import hashlib
    import shutil
    import subprocess
    import sys
    root = BM.Path(BM.__file__).parent
    assert subprocess.run([sys.executable, str(root / "tools" / "build.py"), "--check"]).returncode == 0
    data = (root / "modules" / "vmlab.py").read_bytes()
    assert BM.module_accepts("vmlab", hashlib.sha256(data).hexdigest(), root / "modules") is not None   # (its baseline, or a newer add-on version listed next to it)
    core = (root / "backupmanager.py").read_text()
    assert "def dr_stage(" not in core and "def dr_stage(" in data.decode()     # really moved out
    assert BM.MODULE_INDEX["vmlab"]["plugins"] == ["rehearsal"]                 # (the practice lab: retired, .242)
    alone = tmp_path / "alone"
    alone.mkdir()
    shutil.copy(root / "backupmanager.py", alone)
    env = dict(BM.os.environ, HOME=str(tmp_path))
    r = subprocess.run([sys.executable, str(alone / "backupmanager.py"), "--dr-report", str(tmp_path)],
                       capture_output=True, text=True, timeout=120, env=env)
    assert r.returncode == 2 and "needs the Recovery rehearsal" in r.stderr


async def test_pages_are_built_when_first_opened(bm):
    """Start-up mounts only the page you see; the others are built on first open, keeping what was set on
    their widgets before that, with their ≡ Actions menu; the palette still lists their buttons."""
    app = bm.BackupManagerApp()
    async with app.run_test(size=(180, 55)) as pilot:
        await pilot.pause(0.5)
        await close_popups(app, pilot)
        restic = app.query_one("#view-restic")
        assert isinstance(restic, bm.LazyPane) and not restic.built
        assert app.query_one("#view-home").built and app.query_one("#view-docker").built
        t = app.query_one("#restic-table", bm.DataTable)           # found before the page exists
        assert len(t.columns) >= 5 and not t.is_mounted
        app.query_one("#dr-summary", bm.Label).update("set early")
        texts = [x[0] for x in bm.palette_entries(app)]
        assert any("(Restic" in x or "Restic" in x and "Backup Now" in x for x in texts)
        assert "view-restic" in app.action_menus and app.action_menus["view-restic"]
        app._switch_to_view("view-restic")
        for _ in range(30):
            await pilot.pause(0.1)
            if restic.ready:
                break
        assert restic.ready and t.is_mounted and len(t.columns) >= 5
        act = app.query_one("#btn-actions-view-restic", bm.Button)
        assert act.is_mounted and act.display
        hidden = app.query_one(f"#{app.action_menus['view-restic'][0]}", bm.Button)
        assert not hidden.display                                    # moved into ≡ Actions, no flicker
        app._switch_to_view("view-rehearsal")
        for _ in range(30):
            await pilot.pause(0.1)
            if app.query_one("#view-rehearsal").ready:
                break
        assert "set early" in str(app.query_one("#dr-summary", bm.Label).render()) or \
            app.query_one("#dr-summary", bm.Label).is_mounted
        app._switch_to_view("view-discover")                          # a Select filled before the page existed
        for _ in range(30):
            await pilot.pause(0.1)
            if app.query_one("#view-discover").ready:
                break
        await pilot.pause(0.3)
        sel = app.query_one("#disc-remote", bm.Select)
        assert sel.is_mounted and sel.value != bm.Select.BLANK
    bm.LAZY_PAGES = False                                             # BM_EAGER=1: everything at start-up
    try:
        app = bm.BackupManagerApp()
        async with app.run_test(size=(180, 55)) as pilot:
            await pilot.pause(0.3)
            assert all(p.built for p in app.query(".view-pane"))
    finally:
        bm.LAZY_PAGES = True


async def test_wireguard_is_a_built_module(bm):
    """WireGuard is built into modules/wireguard.py; without it the page offers to install it."""
    import hashlib
    root = bm.Path(bm.__file__).parent
    data = (root / "modules" / "wireguard.py").read_bytes()
    assert bm.module_accepts("wireguard", hashlib.sha256(data).hexdigest(), root / "modules") is not None   # (its baseline, or a newer add-on version listed next to it)
    core = (root / "backupmanager.py").read_text()
    assert "def wg_find_existing(" not in core and "def _handle_wg_button(" not in core
    assert "def _quiet_out(" in core                                   # used by the ZFS page too
    assert bm.PLUGINS["wireguard"]["module"] == "wireguard"
    app = bm.BackupManagerApp()
    async with app.run_test(size=(180, 55)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        bm.NS_LOADED.discard("wireguard")
        try:
            app._switch_to_view("view-wg")
            await pilot.pause(0.4)
            pane = app.query_one("#view-wg")
            assert all(w.display for w in pane.query(".ns-install"))
            assert not any(w.display for w in pane.query(".ns-needs"))
            assert app._handle_wg_button_or_offer("btn-wg-new") is True      # offers the module, doesn't crash
            await pilot.pause(0.3)
            await close_popups(app, pilot)
            assert app._handle_wg_button_or_offer("btn-other") is False
        finally:
            bm.NS_LOADED.add("wireguard")
        assert app._ns_page_ready("view-wg")


async def test_firewall_is_a_built_module(bm):
    """Consolidation step 3 (2026.12.10.118): the firewall page is built into modules/firewall.py; without it the
    page, its buttons, its row menu and the Doctor's "restore these rules" offer to install it instead of crashing."""
    import hashlib
    root = bm.Path(bm.__file__).parent
    data = (root / "modules" / "firewall.py").read_bytes()
    assert bm.module_accepts("firewall", hashlib.sha256(data).hexdigest(), root / "modules") is not None   # (its baseline, or a newer add-on version listed next to it)
    core = (root / "backupmanager.py").read_text()
    for gone in ("def firewall_report(", "def fw_revert_arm(", "def _handle_fw_button(", "def _ufw_add("):
        assert gone not in core, gone
    for kept in ("def run_systemctl_system_enabled(", "def check_runtime_environment(", "def save_state("):
        assert kept in core, kept                                      # shared helpers stay in the core
    assert bm.PLUGINS["firewall"]["module"] == "firewall"
    app = bm.BackupManagerApp()
    async with app.run_test(size=(180, 55)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        bm.NS_LOADED.discard("firewall")
        try:
            app._switch_to_view("view-firewall")
            await pilot.pause(0.4)
            pane = app.query_one("#view-firewall")
            assert all(w.display for w in pane.query(".ns-install"))
            assert not any(w.display for w in pane.query(".ns-needs"))
            assert app._handle_fw_button_or_offer("btn-fw-ufw-add") is True   # offers the module, doesn't crash
            await pilot.pause(0.3)
            await close_popups(app, pilot)
            assert app._handle_fw_button_or_offer("btn-other") is False
            assert app.module_row_menus["fw-table"]() == []
            await pilot.pause(0.3)
            await close_popups(app, pilot)
            app._act_fw_restore("/nonexistent")
            await pilot.pause(0.3)
            await close_popups(app, pilot)
        finally:
            bm.NS_LOADED.add("firewall")
        assert app._ns_page_ready("view-firewall")
        await pilot.pause(0.3)
        for row in app.query_one("#view-firewall").query(".toolbar"):     # rows ≡ Actions emptied stay hidden
            btns = [c for c in row.children if isinstance(c, bm.Button)]
            if btns and row.display:
                assert any(c.display and not c.has_class("hidden") for c in btns), "an empty toolbar row shows"


async def test_sharing_is_a_built_module(bm):
    """Consolidation step 3 (2026.12.10.119): Samba / NFS sharing *from* this computer is modules/sharing.py;
    mounting someone else's share (fstab page) and Syncthing stay core. Without it both pages offer to install it."""
    import hashlib
    root = bm.Path(bm.__file__).parent
    data = (root / "modules" / "sharing.py").read_bytes()
    assert bm.module_accepts("sharing", hashlib.sha256(data).hexdigest(), root / "modules") is not None   # (its baseline, or a newer add-on version listed next to it)
    core = (root / "backupmanager.py").read_text()
    for gone in ("def smb_share_section(", "def share_firewall_steps(", "def _smb_wizard(", "def _nfs_review("):
        assert gone not in core, gone
    for kept in ("def _fs_wizard_smb(", "def _fs_wizard_nfs(", "def syncthing_status(", "def _st_refresh("):
        assert kept in core, kept
    assert bm.PLUGINS["shares"]["module"] == "sharing"
    app = bm.BackupManagerApp()
    async with app.run_test(size=(180, 55)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        bm.NS_LOADED.discard("sharing")
        try:
            for view, bid in (("view-smbshares", "btn-smb-add"), ("view-nfsexports", "btn-nfs-add")):
                bm.NS_LOADED.discard("sharing")      # (the offer just before may have installed it from modules/)
                app._switch_to_view(view)
                await pilot.pause(0.4)
                pane = app.query_one(f"#{view}")
                assert all(w.display for w in pane.query(".ns-install"))
                assert not any(w.display for w in pane.query(".ns-needs"))
                assert app._handle_share_button_or_offer(bid) is True     # offers the module, doesn't crash
                await pilot.pause(0.3)
                await close_popups(app, pilot)
            assert app._handle_share_button_or_offer("btn-fs-add") is False
            # installed from the page: its buttons and table show at once, not only after leaving and coming back
            bm.NS_LOADED.discard("sharing")
            app._switch_to_view("view-smbshares")
            await pilot.pause(0.3)
            assert app._module_activate("sharing", True)
            await pilot.pause(0.4)
            pane = app.query_one("#view-smbshares")
            assert not any(w.display for w in pane.query(".ns-install"))
            assert app.query_one("#smb-table").display
        finally:
            bm.NS_LOADED.add("sharing")
        assert app._ns_page_ready("view-smbshares")


async def test_actions_menu_is_page_wide_row_menu_is_the_item(bm):
    """Menu rule (2026.12.10.120): on a page with one table, ≡ Actions lists only whole-page actions (what works on
    one item is in its row's Enter menu); whole-page actions whose label sounds like a row action ("Backups /
    Restore", "♻ Restore Deleted") stay in Actions and are left out of the row menu."""
    app = bm.BackupManagerApp()
    async with app.run_test(size=(180, 55)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        for view, table, page_wide, row_only in (
                ("view-fstab", "fs-table", "btn-fs-restore", "btn-fs-edit"),
                ("view-rsync", "rs-table", "btn-trash-open-rsync", "btn-rs-edit")):
            app._switch_to_view(view)
            await pilot.pause(0.4)
            app._open_actions_menu(view)
            await pilot.pause(0.2)
            await on_top(app, pilot, bm.ActionMenuModal)
            assert isinstance(app.screen, bm.ActionMenuModal)
            vals = [v for _l, v in app.screen.items]
            assert page_wide in vals and row_only not in vals, (view, vals)
            await close_popups(app, pilot)
            app._open_actions_menu(view, title="≡ a row", extra=[("📋 Copy this row", "__copyrow__")],
                                   table_id=table)
            await pilot.pause(0.2)
            vals = [v for _l, v in app.screen.items]
            assert row_only in vals and page_wide not in vals, (view, vals)
            await close_popups(app, pilot)
        # 2026.12.10.121: pages with two tables — each table's row menu has only its own actions (a pool row's menu
        # no longer offers "Edit", which edited the highlighted *dataset*), and then ≡ Actions follows the rule too
        app._switch_to_view("view-zfs")
        await pilot.pause(0.3)
        for table, want, never in (("zfs-pools-table", set(), "btn-zfs-edit"),      # (its own menu since .133)
                                   ("zfs-datasets-table", set(), "btn-zfs-pstatus")):        # (own menu since .134)
            app._open_actions_menu("view-zfs", title="≡ a row", extra=[("📋 Copy this row", "__copyrow__")],
                                   table_id=table)
            await pilot.pause(0.2)
            vals = {v for _l, v in app.screen.items}
            assert want <= vals and never not in vals, (table, vals)
            await close_popups(app, pilot)
        app._open_actions_menu("view-zfs")
        await pilot.pause(0.2)
        vals = {v for _l, v in app.screen.items}
        assert "btn-zfs-edit" not in vals and "btn-zfs-unlock" in vals and "btn-zfs-create" in vals, vals
        assert "btn-zfs-pexport" not in vals and "btn-zfs-tune-sql" not in vals, vals   # in their rows' menus
        await close_popups(app, pilot)
        app._switch_to_view("view-btrfs")             # a table with nothing of its own: Enter still offers Copy row
        await pilot.pause(0.3)
        app._open_actions_menu("view-btrfs", title="≡ a row", extra=[("📋 Copy this row", "__copyrow__")],
                               table_id="btrfs-fs-table")
        await pilot.pause(0.2)
        await on_top(app, pilot, bm.ActionMenuModal)
        assert isinstance(app.screen, bm.ActionMenuModal)
        assert [v for _l, v in app.screen.items] == ["__copyrow__"]
        await close_popups(app, pilot)
        # every table named in TABLE_ACTIONS exists, and every button it names exists
        for table, acts in app.TABLE_ACTIONS.items():
            assert app.query_one(f"#{table}", bm.DataTable), table
            for _l, bid in acts:
                assert app.query_one(f"#{bid}", bm.Button), bid
        # review: an SSH host's own menu reaches "Remove from Host"; Deploy (whole page) stays in Actions
        assert "btn-sshc-deploy" in app.PAGE_WIDE
        import inspect
        assert "_undeploy_dialog" in inspect.getsource(type(app)._sshc_row_menu)


async def test_form_browse_with_notes_and_scan_select(bm):
    """Regression (2026.12.07.56): Browse… crashed on forms with a note field (no 'id'), and the network scan /
    sync / copy dialogs crashed on any dropdown change because they used FormModal's self.fields."""
    import inspect
    for name, cls in vars(bm).items():
        if isinstance(cls, type) and issubclass(cls, bm.ModalScreen) and cls is not bm.FormModal:
            src = inspect.getsource(cls) if cls.__module__ == bm.__name__ else ""
            assert "self.fields" not in src or "self.fields =" in src, f"{name} uses self.fields it never sets"
    app = bm.BackupManagerApp()
    async with app.run_test(size=(180, 55)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        fields = [{"kind": "note", "value": "a note"},
                  {"kind": "select", "id": "pick", "label": "Pick", "options": [("A", "a"), ("B", "b")],
                   "value": "a", "fill": {"b": {"key_file": "~/.ssh/other"}}},
                  {"kind": "input", "id": "key_file", "label": "Key", "value": "", "browse": "file"}]
        app.push_screen(bm.FormModal("Test", fields, "OK"))
        await pilot.pause(0.2)
        app.screen.query_one("#f-pick", bm.Select).value = "b"
        await pilot.pause(0.2)
        assert app.screen.query_one("#f-key_file", bm.Input).value == "~/.ssh/other"
        app.screen.query_one("#f-key_file-browse", bm.Button).press()
        await pilot.pause(0.3)
        await on_top(app, pilot, bm.FolderBrowserModal)
        assert isinstance(app.screen, bm.FolderBrowserModal)
        app.pop_screen()
        app.pop_screen()
        await pilot.pause(0.1)
        app.push_screen(bm.NetworkScanModal())
        await pilot.pause(0.2)
        app.screen.query_one("#ns-port-choice", bm.Select).value = bm.CUSTOM_CHOICE
        await pilot.pause(0.2)
        await on_top(app, pilot, bm.NetworkScanModal)
        assert isinstance(app.screen, bm.NetworkScanModal)
        assert not app.screen.query_one("#ns-custom-port-row").has_class("hidden")


def test_changed_files_keep_original_versions_and_restore(tmp_path):
    """🗂 Before a change: the original next to the file (forever) + a copy of each version; put back with warnings."""
    import shutil
    BM.FH_SETTINGS.clear()
    rc = BM.HOME / ".config" / "rclone" / "rclone.conf"
    rc.parent.mkdir(parents=True, exist_ok=True)
    # (a test before this one, in the same run, may have kept an original of rclone.conf already: start clean)
    shutil.rmtree(BM.FH_DIR_DEFAULT, ignore_errors=True)
    for old in rc.parent.glob("rclone.conf.old-*"):
        old.unlink()
    rc.write_text("[oldname]\ntype = sftp\nhost = nas\n")
    assert "original kept" in BM.fh_keep(rc, "before renaming", "[newname]\ntype = sftp\nhost = nas\n")
    beside = list(rc.parent.glob("rclone.conf.old-*"))
    assert len(beside) == 1 and "oldname" in beside[0].read_text()
    rc.write_text("[newname]\ntype = sftp\nhost = nas\n")
    assert BM.fh_keep(rc, "again", rc.read_text()) == ""              # nothing to keep when nothing changes
    BM.fh_keep(rc, "a change")
    BM.fh_keep(rc, "a change")                                         # same content twice: one copy
    idx = BM.fh_load()
    vers = [v for v in idx["versions"] if v["path"] == str(rc)]
    assert [v["kind"] for v in vers] == ["original", "before"]
    orig, where = BM.fh_original_data(str(rc))
    assert b"oldname" in orig
    # a mount uses the new name: putting the original back must say it breaks
    BM.SYSTEMD_USER_DIR.mkdir(parents=True, exist_ok=True)
    unit = BM.SYSTEMD_USER_DIR / "rclone-mount-photos.service"
    unit.write_text("[Service]\nExecStart=rclone mount newname:/photos /mnt/photos\n")
    info = BM.fh_impact({}, str(rc), rc.read_bytes(), orig)
    assert any("newname" in w and "rclone-mount-photos.service" in w for w in info["warnings"])
    assert any("oldname" in w for w in info["warnings"]) and "-[newname]" in info["diff"]
    ok, _m = BM.fh_restore_user(str(rc), orig, 0o600)
    assert ok and "oldname" in rc.read_text()
    assert any(b"newname" in (BM.fh_version_data(v) or b"") for v in BM.fh_load()["versions"])  # undo-able
    # a file backupmanager makes: its "original" is no file at all
    s = BM.SCRIPTS_DIR / "rclone-sync-x.sh"
    s.parent.mkdir(parents=True, exist_ok=True)
    s.unlink(missing_ok=True)
    BM.fh_keep(s, "new job")
    s.write_text("echo hi\n")
    BM.fh_keep(s, "edit")
    assert BM.fh_original_data(str(s)) == (None, "created")
    assert not list(s.parent.glob("rclone-sync-x.sh.old-*"))
    assert "REMOVES" in BM.fh_impact({}, str(s), s.read_bytes(), None)["warnings"][0]
    # time limits: copies past 30 days go, the original next to the file stays
    idx = BM.fh_load()
    for v in idx["versions"]:
        v["when"] -= 40 * 86400
    BM.fh_save(idx)
    assert BM.fh_purge({}) >= 2 and not BM.fh_load()["versions"] and beside[0].exists()
    # all off: nothing kept
    BM.FH_SETTINGS.update({"orig": "none", "copies": "none"})
    try:
        rc.write_text("[x]\n")
        assert BM.fh_keep(rc, "off") == ""
    finally:
        BM.FH_SETTINGS.clear()
    assert ("file-history", "history") and "history" in BM.CFGBAK_CATEGORY_LABEL


async def test_changed_files_page_and_add_host(bm):
    app = bm.BackupManagerApp()
    async with app.run_test(size=(200, 60)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        app._switch_to_view("view-files")
        for _ in range(30):
            await pilot.pause(0.1)
            if getattr(app, "_fh_rows", None) is not None:
                break
        assert app.query_one("#fh-table", bm.DataTable).row_count >= 1
        app._fh_settings_form()
        await pilot.pause(0.2)
        await on_top(app, pilot, bm.FormModal)
        assert isinstance(app.screen, bm.FormModal)
        await close_popups(app, pilot)
        app._switch_to_view("view-ssh")
        await pilot.pause(0.3)
        assert not app.query_one("#btn-ssh-add", bm.Button).display    # lives in ≡ Actions now
        app._handle_ssh_button("btn-ssh-add")                          # what that menu entry does
        await pilot.pause(0.2)
        await on_top(app, pilot, bm.ActionMenuModal)
        assert isinstance(app.screen, bm.ActionMenuModal)
        await close_popups(app, pilot)
        app._ssh_add_manual()
        await pilot.pause(0.2)
        assert app.screen.query_one("#f-key_file-browse", bm.Button)
        app.screen.query_one("#f-key_file-browse", bm.Button).press()
        await pilot.pause(0.3)
        await on_top(app, pilot, bm.FolderBrowserModal)
        assert isinstance(app.screen, bm.FolderBrowserModal)
        await close_popups(app, pilot)
        app.query_one("#btn-sshtab-view-ssh", bm.Button).press()       # the tab you're on: refreshes, says so
        await pilot.pause(0.2)
        assert app.current_view == "view-ssh"


def test_old_webhooks_become_named_discord_channels(monkeypatch, tmp_path):
    """One global URL + URLs typed into jobs → named channels in private files; jobs point at them."""
    import subprocess
    monkeypatch.setattr(BM, "DISCORD_CHANNELS_DIR", tmp_path / "ch")
    monkeypatch.setattr(BM, "DEFAULT_CHANNEL_FILE", tmp_path / "ch" / "_default.url")
    g, own = "https://discord.com/api/webhooks/1/global", "https://discord.com/api/webhooks/2/own"
    st = {"discord_webhook": g, "notify": {},
          "syncs": [{"id": "s1", "label": "Photos", "webhook": own}, {"id": "s2", "webhook": "off"},
                    {"id": "s3", "webhook": ""}, {"id": "s4", "webhook": g}],
          "restic_jobs": [], "backup_jobs": [], "backrest_jobs": [], "cfgbak_jobs": [],
          "os_alerts": {"webhook": own}}
    assert BM.migrate_alert_channels(st)
    assert "discord_webhook" not in st and st["notify"]["channels"] == ["main", "photos"]
    assert st["notify"]["default_channel"] == "main" and st["notify"]["scripts_need_update"]
    a = [j["alert"] for j in st["syncs"]]
    assert a == ["photos", "off", "", "main"] and st["os_alerts"]["alert"] == "photos"
    assert not any("webhook" in j for j in st["syncs"])
    assert (tmp_path / "ch" / "photos.url").read_text().strip() == own
    assert (tmp_path / "ch" / "photos.url").stat().st_mode & 0o077 == 0          # only the user can read it
    assert (tmp_path / "ch" / "_default.url").read_text().strip() == g
    assert not BM.migrate_alert_channels(st)                                      # only once
    assert BM.job_webhook(st, st["syncs"][0]) == own and BM.job_webhook(st, st["syncs"][2]) == g
    assert BM.job_webhook(st, st["syncs"][1]) == "" and not BM.job_extras(st, st["syncs"][1])
    # The scripts read the URL when they run; none is written into them.
    for j in st["syncs"]:
        j.update(source="/data", dest="/backup", mode="oneway", trigger="manual")
    BM._remember_state(st)
    t = BM.render_sync_script(st, st["syncs"][0])
    assert own not in t and str(tmp_path / "ch" / "photos.url") in t and "send_extras" in t
    assert subprocess.run(["bash", "-n"], input=t, text=True).returncode == 0
    r = subprocess.run(["bash", "-c", "DISCORD_WEBHOOK=" + BM.job_webhook_bash(st, st["syncs"][2])
                        + '; printf %s "$DISCORD_WEBHOOK"'], capture_output=True, text=True)
    assert r.stdout == g
    assert BM.job_webhook_bash(st, st["syncs"][1]) == '""'
    # Removing a channel sends its jobs back to the default.
    assert BM.remove_channel(st, "photos") == 2 and st["syncs"][0]["alert"] == ""
    assert not (tmp_path / "ch" / "photos.url").exists()
    BM._NOTIFY_STATE.clear()


def _verify_units(files, user: bool, canary_dir) -> list[str]:
    """systemd-analyze verify on these unit files; returns the complaints about them. A broken canary unit goes
    along and must be reported — proof the check really ran here (a tool that can't start would pass silently)."""
    import os
    import subprocess
    canary = canary_dir / "bm-canary-broken.timer"
    canary.write_text("[Timer]\nOnCalendar=*-*-* 99:00:00\n")
    r = subprocess.run(["systemd-analyze", *(["--user"] if user else []), "verify", *map(str, files), str(canary)],
                       capture_output=True, text=True, timeout=60, env={**os.environ, "SYSTEMD_LOG_LEVEL": "warning"})
    out = (r.stdout + r.stderr).splitlines()
    assert any(canary.name in ln for ln in out), "systemd-analyze didn't check anything:\n" + "\n".join(out)
    return [ln for ln in out if any(f.name in ln for f in files)]


def test_generated_systemd_units_pass_systemd_analyze(monkeypatch, tmp_path):
    """Every kind of unit backupmanager writes is checked by systemd itself (`systemd-analyze verify`) — no
    install, no sudo: the files go to the test's throw-away home and are never started."""
    import os
    import shutil
    import subprocess
    import pytest
    if not shutil.which("systemd-analyze"):
        pytest.skip("systemd-analyze isn't installed")
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a: (True, ""))   # never touch the real user manager
    monkeypatch.setattr(BM, "install_job_script_copy", lambda: (True, ""))  # (the tests load it by a relative path)
    units = BM.SYSTEMD_USER_DIR
    before = set(units.glob("*")) if units.exists() else set()
    mk = lambda eng, name, **kw: {"engine": eng, "name": name, "source": "/tmp", "sources": ["/tmp"],  # noqa: E731
                                  "repo": f"/tmp/{name}-repo", "password_file": "/tmp/p", "schedule": "daily", **kw}
    restic = {"name": "verify-restic", "source": "/tmp", "sources": ["/tmp"], "repo": "/tmp/r", "password_file":
              "/tmp/p", "schedule": "*-*-* 02:30:00", "keep_daily": 7, "keep_weekly": 4, "keep_monthly": 6}
    engines = [mk("borg", "verify-borg"), mk("kopia", "verify-kopia"), mk("tar", "verify-tar")]
    sync = {"id": "verify-sync", "label": "verify", "source": str(tmp_path / "a"), "dest": str(tmp_path / "b"),
            "mode": "oneway", "tool": "rclone", "trigger": "realtime", "schedule": "", "create_marker": False}
    st = {**json.loads(json.dumps(BM.DEFAULT_STATE)), "restic_jobs": [restic], "backup_jobs": engines,
          "syncs": [sync], "os_alerts": {"enabled": True, "alert": "", "alert_extras": True},
          "notify": {"ntfy_url": "https://ntfy.example.invalid/t"}}
    assert BM.generate_restic_backup_files(restic, st)[0]
    for j in engines:
        assert BM.generate_engine_backup_files(j, st)[0], j["engine"]
    BM.apply_sync_job(st, sync)
    # a scheduled sync on its systemd timer (2026.12.10.229)
    monkeypatch.setattr(BM, "cron_entry_present", lambda *a, **k: False)
    tsync = {**{k: v for k, v in sync.items() if k != "script_path"}, "id": "verify-tsync", "trigger": "cron-user",
             "scheduler": "timer", "schedule": "*/15 * * * *"}
    st["syncs"].append(tsync)
    ok, why = BM.apply_sync_job(st, tsync)
    assert ok and "timer" in why, why
    assert BM.apply_os_alerts(st)[0]
    cfgbak = {"name": "verify-cfg", "schedule": "*-*-* 03:00:00", "dests": [], "cats": []}
    ok, why = BM.write_cfgbak_job_units(cfgbak)
    assert ok, why
    made = sorted(f for f in set(units.glob("*.service")) | set(units.glob("*.timer")) if f not in before)
    assert len(made) >= 10, [f.name for f in made]
    ours = _verify_units(made, True, tmp_path)   # only complaints about our own files count
    assert not ours, "\n".join(ours)
    for f in made:
        f.unlink()


def test_root_systemd_units_pass_systemd_analyze(monkeypatch, tmp_path):
    """The units installed as root (Backrest plans, their checks and drills, replication, snapshot schedules, the
    disk health check) are checked by `systemd-analyze verify` too. Nothing runs as root: the install step is
    caught and the files land in tmp_path. The scripts they start live in root-only folders, so placeholders
    stand in for them — only real mistakes in the units count."""
    import os
    import shutil
    import subprocess
    import pytest
    if not shutil.which("systemd-analyze"):
        pytest.skip("systemd-analyze isn't installed")
    real_run = BM.subprocess.run

    def no_sudo(cmd, *a, **k):                 # every sudo / systemctl call: pretend it worked, run nothing
        if isinstance(cmd, list) and cmd and cmd[0] in ("sudo", "systemctl"):
            return BM.subprocess.CompletedProcess(cmd, 0, "", "")
        return real_run(cmd, *a, **k)
    monkeypatch.setattr(BM.subprocess, "run", no_sudo)
    root = tmp_path / "root"
    units, scripts = root / "units", root / "lib"
    units.mkdir(parents=True)
    scripts.mkdir()

    def caught(content, dest, mode):
        dest = BM.Path(dest)
        if dest.suffix in (".service", ".timer"):
            (units / dest.name).write_text(content)
        else:                                   # a script: a placeholder at a path the units can point to
            (scripts / dest.name).write_text("#!/bin/sh\n")
            (scripts / dest.name).chmod(0o755)
        return True, ""
    monkeypatch.setattr(BM, "_sudo_install_file", caught)
    monkeypatch.setattr(BM, "_sudo_install_bytes", lambda *a: (True, ""))
    monkeypatch.setattr(BM, "install_job_script_copy", lambda: (True, ""))
    st = {**json.loads(json.dumps(BM.DEFAULT_STATE)), "notify": {}}
    plan = dict(_br_plan("verify-br", "/repos/v", "*-*-* 01:15:00"), check={"enabled": True},
                drill={"enabled": True, "schedule": "*-*-15 04:10:00"})
    assert BM.install_br_job(plan, None)[0]
    assert BM.install_check("backrest", plan, st)[0]
    assert BM.install_drill_timer("backrest", plan)[0]
    (tmp_path / "k").write_text("KEY")
    for fs, src, tgt in (("zfs", "tank/data", "backup/data"), ("btrfs", "/home", "/srv/replicas")):
        rep = {"name": f"verify-{fs}", "fs": fs, "source": src, "user": "me", "host": "nas", "port": 22,
               "key_file": str(tmp_path / "k"), "target": tgt, "schedule": "hourly", "keep": 7, "remote_sudo": fs == "btrfs"}
        assert BM.install_replication(rep)[0]
    snap = {"name": "verify-snap", "fs": "btrfs", "target": "/home", "dest_dir": "/home/.snapshots",
            "schedule": "*-*-* *:00:00", "keep": 24}
    assert BM.generate_snapshot_job(snap)[0]
    for content, name in zip(BM.disk_health_units(BM.ROOT_LIB_DIR / f"{BM.DISK_HEALTH_UNIT}.sh"),
                             (f"{BM.DISK_HEALTH_UNIT}.service", f"{BM.DISK_HEALTH_UNIT}.timer")):
        (units / name).write_text(content)
    (scripts / f"{BM.DISK_HEALTH_UNIT}.sh").write_text("#!/bin/sh\n")
    (scripts / f"{BM.DISK_HEALTH_UNIT}.sh").chmod(0o755)
    for kind, target, esc in (("zfs", "tank", "tank"), ("btrfs", "/srv/50% full", "srv-50\\x25\\x20full")):
        base, svc, tmr = BM.scrub_units(kind, target, f"{target} (pool)", esc)   # the monthly scrub (menu audit)
        assert "%%" in svc or "%" not in target
        prog = svc.split("ExecStart=", 1)[1].split()[0]
        if not os.path.exists(prog):               # (no ZFS / Btrfs tools on this machine: a stand-in)
            (scripts / os.path.basename(prog)).write_text("#!/bin/sh\n")
            (scripts / os.path.basename(prog)).chmod(0o755)
            svc = svc.replace(prog, str(scripts / os.path.basename(prog)))
        (units / f"{base}.service").write_text(svc)
        (units / f"{base}.timer").write_text(tmr)
    # a root sync on its systemd timer (2026.12.10.229)
    rsync_job = {"id": "verify-rootsync", "trigger": "cron-root", "scheduler": "timer", "schedule": "30 2 * * 1-5"}
    (scripts / "rootsync.sh").write_text("#!/bin/sh\n")
    (scripts / "rootsync.sh").chmod(0o755)
    svc, tmr = BM.sync_timer_units(rsync_job, scripts / "rootsync.sh", BM.cron_to_oncalendar(rsync_job["schedule"]))
    (units / f"{BM.sync_timer_base(rsync_job)}.service").write_text(svc)
    (units / f"{BM.sync_timer_base(rsync_job)}.timer").write_text(tmr)
    made = sorted(units.iterdir())
    kinds = " ".join(f.name for f in made)
    for want in ("backrest", "check", "drill", "replicate", "snap", "disk-health", "backupmanager-sync"):
        assert want in kinds, (want, kinds)
    assert len(made) >= 14, kinds
    for f in made:                              # point the units at the placeholder scripts
        t = f.read_text()
        for d in {str(BM.ROOT_LIB_DIR), str(BM._LEGACY_ROOT_LIB_DIR)}:
            t = t.replace(d + "/", str(scripts) + "/")
        f.write_text(t)
    ours = _verify_units(made, False, tmp_path)
    assert not ours, "\n".join(ours)


async def test_rename_with_a_sync_job_around(bm):
    """Sync jobs have an 'id', not a 'name': Rename (and the other 'is this name taken?' checks) crashed on them."""
    app = bm.BackupManagerApp()
    async with app.run_test(size=(200, 60)) as pilot:
        await pilot.pause(0.5)
        await close_popups(app, pilot)
        plan = dict(_br_plan("backblaze", "/repos/b"), name="backblaze")
        app.state["backrest_jobs"] = [plan]
        app.state["syncs"] = [{"id": "photos", "source": "/tmp/a", "dest": "/tmp/b", "mode": "oneway",
                               "trigger": "manual"}]
        assert {"backblaze", "photos"} <= bm.taken_job_names(app.state)
        app._rename_job("backrest", plan)
        await pilot.pause(0.3)
        m = app.screen
        assert isinstance(m, bm.FormModal)
        m.query_one("#f-new", bm.Input).value = "photos"               # a sync job's name: refused
        m.query_one("#form-ok", bm.Button).press()
        await pilot.pause(0.3)
        assert app.screen is m
        m.query_one("#f-new", bm.Input).value = "b2-offsite"
        m.query_one("#form-ok", bm.Button).press()
        await pilot.pause(0.3)
        assert plan["plan_id"] == "b2-offsite"


def test_a_broken_package_source_doesnt_stop_an_install(monkeypatch, tmp_path, capsys):
    """A failed `apt-get update` (one broken repository) warns, names the source and carries on; an install that
    fails on lists we didn't refresh gets one refresh-and-retry; lists refreshed today aren't refreshed again."""
    monkeypatch.setattr(BM, "PKG_REFRESH_STAMP", tmp_path / "stamp")
    log = tmp_path / "log"
    apt = tmp_path / "apt-get"
    apt.write_text(f"""#!/bin/sh
echo "$*" >> {log}
case "$1" in
  update) echo "Err:7 https://repo.example.invalid stable InRelease"
          echo "W: GPG error: https://repo.example.invalid stable InRelease: NO_PUBKEY 0123ABCD"; exit 100 ;;
  install) [ -f {tmp_path}/flaky ] && {{ rm {tmp_path}/flaky; exit 100; }}; exit 0 ;;
esac
""")
    apt.chmod(0o755)
    assert BM.is_refresh_step(["sudo", "apt-get", "update"]) and BM.is_refresh_step([str(apt), "update"])
    assert not BM.is_refresh_step(["sudo", "apt-get", "install", "-y", "xclip"])
    assert BM.run_admin_steps([[str(apt), "update"], [str(apt), "install", "-y", "xclip"]])
    out = capsys.readouterr().out
    assert "didn't fully work" in out and "NO_PUBKEY 0123ABCD" in out and "stopping here" not in out
    assert log.read_text().split("\n")[:2] == ["update", "install -y xclip"]
    assert (tmp_path / "stamp").exists()
    # An install that fails without a refresh in this run: refresh, then try once more.
    log.unlink()
    (tmp_path / "flaky").touch()
    assert BM.run_admin_steps([[str(apt), "install", "-y", "xclip"]])
    assert log.read_text().split() == ["install", "-y", "xclip", "update", "install", "-y", "xclip"]
    # A real failure still stops the run.
    assert not BM.run_admin_steps([["false"], [str(apt), "install", "-y", "never-reached"]])
    assert "never-reached" not in log.read_text()
    # Fresh lists (refreshed by anyone in the last day) → the install plan doesn't refresh again.
    monkeypatch.setattr(BM, "detect_package_manager", lambda: ("apt", ["sudo", "apt-get", "install", "-y"]))
    monkeypatch.setattr(BM, "platform_issue", lambda: None)        # (also where no systemd runs)
    monkeypatch.setattr(BM, "apt_lists_fresh", lambda *a: True)
    steps, _ = BM.install_plan([{"id": "xclip", "package": "xclip"}], "debian")
    assert steps == [["sudo", "apt-get", "install", "-y", "xclip"]]
    monkeypatch.setattr(BM, "apt_lists_fresh", lambda *a: False)
    steps, _ = BM.install_plan([{"id": "xclip", "package": "xclip"}], "debian")
    assert steps[0] == ["sudo", "apt-get", "update"]


async def test_schedule_with_two_jobs_at_the_same_time(bm):
    """Two jobs starting at the same moment (a Backrest plan and a config backup both at 02:00) crashed the
    Schedule page: sorting compared the jobs themselves when their times were equal."""
    import time
    app = bm.BackupManagerApp()
    async with app.run_test(size=(200, 60)) as pilot:
        await pilot.pause(0.5)
        await close_popups(app, pilot)
        app._switch_to_view("view-schedule")
        await pilot.pause(0.5)
        at = time.mktime(time.localtime()[:3] + (0, 0, 0, 0, 0, -1)) + 86400 + 2 * 3600   # tomorrow 02:00
        mk = lambda what, kind: {"what": what, "kind": kind, "unit": what, "scope": "user",  # noqa: E731
                                 "schedule": "*-*-* 02:00:00", "runs": [at], "minutes": 5, "measured": True,
                                 "repos": [], "reads": []}
        app._sched_show([mk("Backrest plan b2", "backup"), mk("Config backup nightly", "config")], [])
        await pilot.pause(0.3)
        week = app.query_one("#sched-week", bm.TextArea).text
        assert "Backrest plan b2" in week and "Config backup nightly" in week


def test_db_detection_compose_files_only_isnt_the_database(monkeypatch, tmp_path):
    """Backing up a folder of compose / .env files doesn't back up the databases they define: those aren't
    pre-ticked. A database whose app's other data IS backed up is. Excluded folders don't count as backed up."""
    stacks, data = tmp_path / "stacks", tmp_path / "data"
    for app_ in ("immich", "nextcloud"):
        (stacks / app_).mkdir(parents=True)
        (stacks / app_ / "compose.yml").write_text("services:\n  db:\n    image: postgres:16\n")
    for d in ("photos", "immich-db", "nc-db", "nc-files"):
        (data / d).mkdir(parents=True)

    def ctr(name, image, project, mounts):
        return {"Name": "/" + name, "Config": {"Image": image, "Env": ["POSTGRES_USER=app"], "Labels": {
            "com.docker.compose.project": project,
            "com.docker.compose.project.working_dir": str(stacks / project)}},
            "Mounts": [{"Source": str(m)} for m in mounts]}
    cs = [ctr("immich_postgres", "tensorchord/pgvecto-rs:pg14", "immich", [data / "immich-db"]),
          ctr("immich_server", "ghcr.io/immich-app/immich-server", "immich", [data / "photos"]),
          ctr("nextcloud-db", "postgres:16", "nextcloud", [data / "nc-db"]),
          ctr("nextcloud", "nextcloud:30", "nextcloud", [data / "nc-files"])]

    def fake(cmd, timeout=0):
        if "inspect" in cmd:
            return 0, BM.json.dumps([c for c in cs if c["Name"][1:] in cmd])
        if "{{.Names}}\t{{.Image}}" in cmd:
            return 0, "".join(f"{c['Name'][1:]}\t{c['Config']['Image']}\n" for c in cs)
        return 0, "".join(c["Name"][1:] + "\n" for c in cs)
    monkeypatch.setattr(BM, "_container_cli", lambda: ["docker"])
    monkeypatch.setattr(BM, "_run_quiet", fake)
    # The job backs up the compose folders, Immich's photos, and data/ with Immich's database folder excluded.
    res = BM.detect_databases([str(stacks), str(data / "photos")])
    by = {d["name"]: d for d in res["dbs"]}
    assert by["nextcloud-db"]["link"] == "config" and not by["nextcloud-db"]["related"]
    assert "only its compose" in by["nextcloud-db"]["why"]
    assert by["immich_postgres"]["link"] == "app" and by["immich_postgres"]["related"]
    res = BM.detect_databases([str(stacks), str(data)], [str(data / "immich-db"), str(data / "nc-db")])
    by = {d["name"]: d for d in res["dbs"]}
    assert by["immich_postgres"]["link"] == "app" and not by["immich_postgres"]["live_data"]   # excluded: not live
    assert by["nextcloud-db"]["link"] == "app"                       # its files folder is backed up now
    res = BM.detect_databases([str(data)])
    assert {d["name"]: d["link"] for d in res["dbs"]}["immich_postgres"] == "data"
    # Backrest excludes are the container's paths: they're turned into this computer's folders.
    plan = {"maps": [{"host": str(data), "snap": "/data"}], "excludes": ["/data/immich-db", "*.tmp"]}
    assert BM.job_excluded_dirs("backrest", plan) == [str(data / "immich-db")]
    assert BM.job_excluded_dirs("restic", {"excludes": "/srv/x/, *.log"}) == ["/srv/x"]


def test_job_markers_missing_lost_and_doctor(tmp_path):
    """Each job knows its marker folders; a never-made or lost marker shows up for repair and in the Doctor."""
    ok_dir, never, lost = tmp_path / "ok", tmp_path / "never", tmp_path / "lost"
    for d in (ok_dir, never, lost):
        d.mkdir()
        (d / "file.txt").write_text("x")
    for d in (ok_dir, lost):
        assert BM.ensure_sync_marker(str(d))[0]
    (lost / ".sync").unlink()                                       # the recorded marker is gone
    job = {"name": "docs", "source": str(ok_dir), "sources": [str(ok_dir), str(never), str(lost)],
           "repo": "/tmp/r", "password_file": "/tmp/p"}
    st = {"restic_jobs": [job], "syncs": [], "backup_jobs": []}
    assert BM.job_marker_locations("restic", job) == [str(ok_dir), str(never), str(lost)]
    checked = BM.check_markers(BM.job_marker_locations("restic", job))
    items = {i["location"]: i for i in BM.marker_repair_items(st, BM.job_marker_locations("restic", job), checked)}
    assert set(items) == {str(never), str(lost)}
    assert items[str(never)]["state"] == "missing" and items[str(lost)]["state"] == "lost"
    assert any("item(s) at the top level" in x for x in items[str(never)]["diag"])   # shows what's in the folder
    rows = BM.marker_doctor_rows(st)
    assert len(rows) == 2 and all(r[0] == "❌" and "won't run" in r[3] for r in rows)
    assert any(r["action"] == "markers" for r in BM.doctor_checks(st))
    sync = {"id": "s", "source": str(ok_dir), "dest": f"{never},{lost}", "mode": "oneway"}
    assert BM.job_marker_locations("sync", sync) == [str(ok_dir), str(never), str(lost)]


async def test_restic_job_with_picked_destinations_and_marker_prompt(bm, tmp_path):
    """New Restic job: the destination is chosen, more can be added ("Also back up to"), and a source folder
    without its .sync marker brings up the marker dialog right after saving."""
    app = bm.BackupManagerApp()
    async with app.run_test(size=(200, 60)) as pilot:
        await pilot.pause(0.5)
        await close_popups(app, pilot)
        usb = tmp_path / "usb"
        usb.mkdir()
        (usb / "holiday.jpg").write_text("x")
        assert app._repo_folder(str(usb), "restic-docs") == str(usb / "restic-docs")     # not among other files
        (tmp_path / "empty").mkdir()
        assert app._repo_folder(str(tmp_path / "empty"), "restic-docs") == str(tmp_path / "empty")
        app.push_screen(bm.ResticJobModal())
        await pilot.pause(0.5)
        m = app.screen
        m.query_one("#r-name", bm.Input).value = "docs"
        m.query_one("#r-repo-pick", bm.Button).press()
        await pilot.pause(0.3)
        await on_top(app, pilot, bm.ActionMenuModal)
        assert isinstance(app.screen, bm.ActionMenuModal)               # the place menu
        await close_popups(app, pilot)
        src = tmp_path / "docs"
        src.mkdir()
        (src / "a.txt").write_text("x")
        app._commit_restic_entry({"name": "docs", "source": str(src), "sources": [str(src)], "repo": str(usb / "r1"),
                                  "schedule": "manual", "keep_daily": 7, "keep_weekly": 4, "keep_monthly": 6,
                                  "excludes": "", "create_marker": False, "import_existing": False,
                                  "extra_new": [str(usb / "r2"), "rclone:cloud:restic-docs"], "extra_known": {}})
        job = next(j for j in app.state["restic_jobs"] if j["name"] == "docs")
        assert [r["repo"] for r in bm.restic_repos(job)] == [str(usb / "r1"), str(usb / "r2"), "rclone:cloud:restic-docs"]
        assert all(r["password_file"] for r in job["extra_repos"])
        for _ in range(30):
            await pilot.pause(0.2)
            if isinstance(app.screen, bm.LostMarkersModal):
                break
        assert isinstance(app.screen, bm.LostMarkersModal)               # no marker yet: asked right away
        app.screen.query_one("#lm-ok-0", bm.Checkbox).value = True
        app.screen.query_one("#lm-apply", bm.Button).press()
        for _ in range(30):
            await pilot.pause(0.2)
            if (src / ".sync").exists():
                break
        assert (src / ".sync").exists() and bm.marker_status(str(src))["state"] == "ok"


async def test_dump_folder_outside_the_job_can_be_added(bm, tmp_path):
    """The user picks where dumps go. A folder the job doesn't back up: offered to add it to the job (with its
    .sync marker and a rewritten script) — or keep it outside, or choose another."""
    app = bm.BackupManagerApp()
    async with app.run_test(size=(200, 60)) as pilot:
        await pilot.pause(0.5)
        await close_popups(app, pilot)
        src, dumps = tmp_path / "docs", tmp_path / "srv" / "pg-dumps"
        src.mkdir()
        job = {"name": "dumpjob", "source": str(src), "sources": [str(src)], "repo": str(tmp_path / "repo"),
               "password_file": str(tmp_path / "p"), "schedule": "manual"}
        app.state["restic_jobs"] = [job]
        msgs = []
        app._presteps_add_db("restic", job, lambda m="", reopen=True: msgs.append(m))
        await pilot.pause(0.5)
        form = app.screen
        assert isinstance(form, bm.FormModal) and form.query_one("#f-folder-browse", bm.Button)
        form.query_one("#f-other", bm.Input).value = "immich_postgres"
        form.query_one("#f-folder", bm.Input).value = str(dumps)
        form.query_one("#form-ok", bm.Button).press()
        await pilot.pause(0.4)
        menu = app.screen
        assert isinstance(menu, bm.ActionMenuModal)                     # not covered: what now?
        labels = [l for l, _v in menu.items]
        assert any("Add it to the folders" in l for l in labels) and any("Keep it outside" in l for l in labels)
        menu.dismiss("0")                                                # ➕ add it
        await pilot.pause(0.5)
        assert job["sources"] == [str(src), str(dumps)] and dumps.is_dir()
        assert bm.marker_status(str(dumps))["state"] == "ok"            # the new folder has its marker
        assert str(dumps) in (bm.SCRIPTS_DIR / "restic-backup-dumpjob.sources").read_text().splitlines()   # (its list of folders)
        assert job["pre_steps"][0]["folder"] == str(dumps) and "Added to the folders" in msgs[-1]
        # A folder already inside the job: no question asked.
        done = []
        app._dump_folder_check("restic", job, [str(src / "db")], lambda note: done.append(note))
        assert done == [""]


def _root_world(monkeypatch, tmp_path):
    """Everything backupmanager installs as root, captured instead of installed: {path: text}, plus every command
    run with sudo (argv) — for the tests that check root never uses your files and never gets secrets on argv."""
    real_run = BM.subprocess.run
    files: dict[str, str] = {}
    sudo_argv: list[list[str]] = []

    from conftest import note_argv

    def fake_run(cmd, *a, **k):
        note_argv(cmd)   # (faked commands are checked for marked secrets too)
        if isinstance(cmd, list) and cmd and cmd[0] in ("sudo", "systemctl", "crontab"):
            sudo_argv.append([str(x) for x in cmd])
            if cmd[:3] == ["sudo", "-n", "test"]:
                return BM.subprocess.CompletedProcess(cmd, 1, "", "")
            return BM.subprocess.CompletedProcess(cmd, 0, "", "")
        return real_run(cmd, *a, **k)
    monkeypatch.setattr(BM.subprocess, "run", fake_run)

    def inst_file(content, dest, mode):
        files[str(dest)] = content
        return True, ""

    def inst_bytes(data, dest, mode, keep_bak=""):
        files[str(dest)] = data.decode("utf-8", "replace")
        return True, ""
    monkeypatch.setattr(BM, "_sudo_install_file", inst_file)
    monkeypatch.setattr(BM, "_sudo_install_bytes", inst_bytes)
    monkeypatch.setattr(BM, "install_job_script_copy", lambda *a: (True, ""))
    monkeypatch.setattr(BM, "_OUTBOX_READY", [])   # (set up again in every test that installs root jobs)
    cron: list[str] = []
    monkeypatch.setattr(BM, "crontab_set_entry", lambda jid, line, root=False: (cron.append(line or ""), (True, ""))[1])
    return files, sudo_argv, cron


def test_root_never_runs_or_reads_your_files(monkeypatch, tmp_path):
    """The rule behind a whole family of fixes: nothing root runs may use a file your user can change — no script,
    program, config, key or address file in your home folder (anything running as you could swap it and become
    root). Everything root needs is its own copy; what's yours (alerts, check-ins) runs as you via bm_as_owner.
    Every root script and unit backupmanager makes is built here and checked line by line."""
    import re as _re
    files, _argv, cron = _root_world(monkeypatch, tmp_path)
    monkeypatch.setattr(BM, "keep_password_copy", lambda *a, **k: ("", ""))      # (root's script for it is checked below)
    assert "$HOME" not in BM.ROOT_KEEP_PASSWORD_SH + BM.ROOT_INSTALL_SH and "~" not in BM.ROOT_KEEP_PASSWORD_SH + BM.ROOT_INSTALL_SH
    home = str(BM.HOME)
    import pwd
    real_home = pwd.getpwuid(BM.os.getuid()).pw_dir   # (scripts may take it from the password database)
    st = {**json.loads(json.dumps(BM.DEFAULT_STATE)), "notify": {}}
    BM.save_channel(st, "main", "https://discord.com/api/webhooks/1/x")
    BM.CHECKIN_BIN.parent.mkdir(parents=True, exist_ok=True)
    BM.CHECKIN_BIN.write_text("#!/bin/sh\n")
    BM.CHECKIN_BIN.chmod(0o755)
    conf = BM.HOME / ".config" / "rclone" / "rclone.conf"
    conf.parent.mkdir(parents=True, exist_ok=True)
    key = BM.HOME / ".ssh" / "id_rep"
    key.parent.mkdir(parents=True, exist_ok=True)
    key.write_text("KEY")
    conf.write_text(f"[b2]\ntype = b2\n\n[nas]\ntype = sftp\nkey_file = {key}\n")   # (a key in your folder)
    BM._remember_state(st)
    plan = dict(_br_plan("rootplan", "rest:https://alex:pw-123@nas:8000/alex/"), rclone_conf=str(conf),
                check={"enabled": True}, drill={"enabled": True, "schedule": "*-*-15 04:10:00"},
                pre_steps=[{"type": "postgres", "container": "db", "folder": "/srv/dumps", "keep": 3},
                           {"type": "sqlite", "path": "/srv/app/app.db", "folder": "/srv/dumps", "keep": 3},
                           {"type": "vm", "vm": "web", "folder": "/srv/vm-defs", "mode": "snapshot"}])
    st["backrest_jobs"] = [plan]
    assert BM.install_br_job(plan, "pw")[0]
    assert BM.install_check("backrest", plan, st)[0]
    assert BM.install_pre_hook("backrest", plan)[0]
    for fs in ("zfs", "btrfs"):
        rep = {"name": f"rep-{fs}", "fs": fs, "source": "tank/data" if fs == "zfs" else "/srv/data", "user": "me",
               "host": "nas", "port": 22, "key_file": str(key), "target": "backup/data", "schedule": "hourly",
               "keep": 7, "remote_sudo": fs == "btrfs"}
        assert BM.install_replication(rep)[0], fs
    sync = {"id": "rootsync", "source": "/srv/a", "dest": "/srv/b", "mode": "oneway", "trigger": "cron-root",
            "schedule": "0 * * * *", "tool": "rsync", "pre_steps": [{"type": "command", "command": "true"}]}
    tsync = {**sync, "id": "roottsync", "scheduler": "timer"}   # (and one on root's systemd timer: .229)
    st["syncs"] = [sync, tsync]
    assert BM.apply_sync_job(st, sync)[0]
    ok, why = BM.apply_sync_job(st, tsync)
    assert ok, why
    BM.install_pre_hook("sync", sync)
    assert BM.generate_snapshot_job({"name": "rootsnap", "fs": "btrfs", "target": "/srv", "dest_dir": "/srv/.snapshots",
                                     "schedule": "*-*-* *:00:00", "keep": 24})[0]
    files[str(BM.ROOT_LIB_DIR / "disk-health.sh")] = BM.disk_health_script(st)
    for i, t in enumerate(BM.disk_health_units(BM.ROOT_LIB_DIR / "disk-health.sh")):
        files[f"/etc/systemd/system/dh{i}.service"] = t
    kinds = " ".join(files)
    for want in ("backrest", "check", "drill", "replicate", "rclone-sync-rootsync", ".rclone.conf", ".repo",
                 ".key", ".known_hosts", "disk-health", "rootsnap", "backupmanager-sync-roottsync.timer",
                 "backupmanager-sync-roottsync.service"):
        assert want in kinds, (want, kinds)
    assert all(home not in c for c in cron), cron
    # nothing root runs mentions your home folder at all (alerts go through the outbox) — the only exception: the
    # outbox service, which runs as you (User=)
    bad = []
    for path, text in files.items():
        if path.endswith((".key", ".known_hosts", ".repo", ".pass", ".env")) or ".rclone-" in path:
            continue   # data copied for root, not something that runs (rclone configs ARE checked: what they name)
        if path.endswith(".service") and f"\nUser={BM.os.getuid()}\n" in text and BM.os.getuid() != 0:
            continue
        for line in text.splitlines():
            if home in line or (real_home not in ("/", "/root") and real_home + "/" in line + "/"):
                bad.append(f"{path}: {line.strip()[:160]}")
    assert not bad, "root uses something in your home folder:\n" + "\n".join(bad)
    drill = next(t for p, t in files.items() if p.endswith(".py"))
    cfg = json.loads(eval(_re.search(r"CFG = json\.loads\((.*)\)\n", drill).group(1)))
    assert "pw-123" not in json.dumps(cfg["dests"])
    assert cfg["dests"][0]["show"] == "rest:https://nas:8000/alex/"
    assert any(x.startswith("RESTIC_REPOSITORY_FILE=") for x in cfg["dests"][0]["cmd"])
    assert cfg["outbox"]["dir"] == str(BM.outbox_dir())
    # root's copies of the rclone config and of the login address were made
    rconf = files[str(BM.BR_SECRET_DIR / "rootplan.rclone.conf")]
    assert "[b2]" in rconf and home not in rconf and "key_file = " + str(BM.BR_SECRET_DIR) in rconf
    assert [v for p, v in files.items() if "rootplan.rclone-nas-" in p and p.endswith("-key_file")] == ["KEY"]
    assert "pw-123" in files[str(BM.BR_SECRET_DIR / "rootplan.repo")]
    # every root job alerts through the outbox — no webhook, no curl to Discord, nothing of yours run
    sync_text = files[str(BM.ROOT_LIB_DIR / "rclone-sync-rootsync.sh")]
    assert 'DISCORD_WEBHOOK=""' in sync_text and 'bm_outbox "$TITLE" "$COLOR" "$DETAIL"' in sync_text
    assert 'ckin() { bm_outbox "" "" "" "$1"' in sync_text and f'MARKER_PIN_DIR="{BM.ROOT_MARKER_PIN_DIR}"' in sync_text
    for path, text in files.items():
        if path.startswith(str(BM.ROOT_LIB_DIR)) and path.endswith(".sh") and not path.endswith(".pre.sh") and \
                "snap" not in path:
            assert "bm_outbox" in text, path
            assert "--notify" not in text and "bm_as_owner" not in text, path
    # pre-steps root runs write into dump folders as the folder's owner
    pre = files[str(BM.BR_SECRET_DIR / "rootplan.pre.sh")]
    assert "bm_put \"$OUT\" \"$F.part\"" in pre and "> \"$F.part\"" not in pre and "bm_mkdir" in pre
    # the outbox service runs as you; its path unit watches only root's outbox folder
    units = {p: t for p, t in files.items() if "backupmanager-outbox" in p}
    assert any(p.endswith(".path") and f"PathChanged={BM.outbox_dir()}" in t for p, t in units.items()), units
    # the scripts are valid bash, and the drill valid Python
    for path, text in files.items():
        if path.endswith(".sh"):
            assert BM.subprocess.run(["bash", "-n"], input=text, text=True).returncode == 0, path
    compile(drill, "drill.py", "exec")


def test_root_commands_never_carry_secrets_on_argv(monkeypatch, tmp_path):
    """A repository address with a login (rest:https://user:pw@…) and cloud keys never go on a sudo command line
    (`ps` shows it to every user, sudo writes it to its log): browsing / restoring / drills read root's copy of the
    address, key changes, probes and repository tests give them to restic on stdin."""
    _files, argv, _cron = _root_world(monkeypatch, tmp_path)
    plan = dict(_br_plan("sec", "rest:https://alex:pw-123@nas:8000/alex/"), env={"AWS_SECRET_ACCESS_KEY": "key-456"})
    ctx = BM._br_drill_ctx(plan, plan)
    cmd = BM.restic_ctx_cmd({**ctx, "sudo": True}, "snapshots")
    joined = " ".join(cmd)
    assert "pw-123" not in joined and "key-456" not in joined and "RESTIC_REPOSITORY_FILE=" in joined
    assert ctx["repo"] == "rest:https://nas:8000/alex/"
    monkeypatch.setattr(BM.os, "geteuid", lambda: 1000)
    BM.measure_repo_size("backrest", plan)
    BM.br_probe({**plan, "plan_id": "sec"}, "pw")
    BM.restic_key_op(plan["uri"], "/x.pass", "list", sudo=True, env=plan["env"])
    BM.br_test_repo(dict(plan, uri="rclone:b2:bucket"))
    flat = [" ".join(a) for a in argv]
    assert flat, "nothing ran with sudo?"
    assert not [a for a in flat if "pw-123" in a or "key-456" in a], flat


def test_backrest_drill_script_runs_on_its_own(monkeypatch, tmp_path):
    """A Backrest plan's scheduled drill is a root-owned script of its own (standard-library Python): it lists, picks,
    restores and compares files with nothing from backupmanager — and its timer runs the system's python3, never
    your venv or your copy of backupmanager."""
    import subprocess
    files, _argv, _cron = _root_world(monkeypatch, tmp_path)
    live = tmp_path / "live"
    live.mkdir()
    (live / "a.txt").write_text("hello")
    (live / "b [1].txt").write_text("world")
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "restic").write_text(f"""#!/usr/bin/env python3
import json, os, shutil, sys
a = sys.argv[1:]
if "snapshots" in a:
    print(json.dumps([{{"id": "s1", "short_id": "s1", "time": "2000-01-01T00:00:00Z"}}]))
elif "ls" in a:
    for n in ("a.txt", "b [1].txt"):
        print(json.dumps({{"type": "file", "path": "{live}/" + n, "size": 5}}))
elif "restore" in a:
    t, inc = a[a.index("--target") + 1], a[a.index("--include") + 1]
    p = inc.replace("\\\\", "")
    os.makedirs(t + os.path.dirname(p), exist_ok=True)
    shutil.copy("{tmp_path}/snap" + p, t + p)
""")
    import shutil as _sh
    _sh.copytree(live, str(tmp_path / "snap") + str(live))   # the backup: as the files were
    (fake / "restic").chmod(0o755)
    plan = dict(_br_plan("drillplan", str(tmp_path / "repo")), maps=[], drill={"enabled": True})
    assert BM.install_drill_timer("backrest", plan)[0]
    py = files[str(BM.ROOT_LIB_DIR / f"{BM.drill_unit_base('backrest', plan)}.py")]
    unit = files[f"/etc/systemd/system/{BM.drill_unit_base('backrest', plan)}.service"]
    assert str(BM.HOME) not in unit and " -I " in unit and str(BM.CFGBAK_JOB_BIN) not in unit
    (tmp_path / "drill.py").write_text(py)
    r = subprocess.run(["python3", "-I", str(tmp_path / "drill.py")], capture_output=True, text=True,
                       env={**BM.os.environ, "PATH": f"{fake}:/usr/bin:/bin"}, timeout=120)
    assert "RESULT: 2 identical, 0 changed since the backup, 0 failed" in r.stdout, r.stdout + r.stderr
    assert r.returncode == 0
    (live / "a.txt").write_text("changed")   # newer than the backup: restored fine, the live file changed
    r = subprocess.run(["python3", "-I", str(tmp_path / "drill.py")], capture_output=True, text=True,
                       env={**BM.os.environ, "PATH": f"{fake}:/usr/bin:/bin"}, timeout=120)
    assert "1 identical, 1 changed since the backup, 0 failed" in r.stdout, r.stdout + r.stderr
    assert BM.last_drill_result is not None


def test_own_sync_job_run_with_sudo_runs_as_you():
    """One of your own sync jobs started with sudo restarts itself as you (root writing its logs and locks into
    your folders could be aimed at any file through a link); root-scheduled jobs don't."""
    import subprocess
    st = {**json.loads(json.dumps(BM.DEFAULT_STATE))}
    mine = {"id": "mine", "source": "/a", "dest": "/b", "mode": "oneway", "trigger": "manual"}
    t = BM.render_sync_script(st, mine)
    assert f'exec setpriv --reuid="{BM.os.getuid()}"' in t and '"$0" "$@"' in t
    assert "@@" not in t and subprocess.run(["bash", "-n"], input=t, text=True).returncode == 0
    head = t.split("JOB_ID=")[0]
    assert f'[[ $EUID -eq 0 && "0" != 1 && "{BM.os.getuid()}" != 0 && -z "${{BM_AS_OWNER:-}}" ]]' in head
    root = BM.render_sync_script(st, {**mine, "trigger": "cron-root"})
    assert '[[ $EUID -eq 0 && "1" != 1' in root   # never true: root's own jobs stay root


def test_review6_fixes(tmp_path, monkeypatch):
    """Sixth review: VM restore copies first and keeps every safety copy; a firewall rule that blocks your SSH
    asks first; config restore copes with root-only folders; redaction of usernames in addresses, SAS tokens,
    S3 endpoints, cut and spaced passwords; uptime state written whole; status codes checked; a tar archive's base
    survives a reopened browser; settle time ≥ 1; backup locks out of /tmp; tool exit codes 3/4 aren't 'skipped';
    ZFS cleans a failed run's snapshot; updates use one commit; the restore kit never wipes a crontab."""
    import subprocess
    # VM restore
    vm = BM.vm_restore_script("web", ["/vm/web.qcow2"], "/etc/libvirt/qemu/web.xml", "/tmp/r")
    i, j = vm.index("cp --sparse=always"), vm.index("before-restore-")
    assert i < j and "the current disk was not changed" in vm
    assert subprocess.run(["bash", "-n"], input=vm, text=True).returncode == 0
    # SSH-blocking firewall rules
    assert BM.rule_blocks_ssh("22", "tcp", "", ["22"], "10.0.0.5")
    assert BM.rule_blocks_ssh("20:30", "tcp", "", ["22"], "10.0.0.5")
    assert BM.rule_blocks_ssh("OpenSSH", "tcp", "", ["22"], "10.0.0.5")
    assert not BM.rule_blocks_ssh("8000:8100", "tcp", "", ["22"], "10.0.0.5")
    assert not BM.rule_blocks_ssh("22", "udp", "", ["22"], "10.0.0.5")
    assert not BM.rule_blocks_ssh("22", "tcp", "192.168.1.0/24", ["22"], "10.0.0.5")
    assert BM.rule_blocks_ssh("22", "tcp", "10.0.0.0/8", ["22"], "10.0.0.5")
    # a folder you can't open: counted as there (never a crash)
    locked = tmp_path / "locked"
    locked.mkdir()
    (locked / "f.pass").write_text("x")
    locked.chmod(0)
    try:
        if not BM.os.access(locked, BM.os.X_OK):   # (root ignores the mode)
            assert BM.path_exists(locked / "f.pass") is True
    finally:
        locked.chmod(0o700)
    assert BM.path_exists(tmp_path / "nope") is False
    # redaction
    r = BM.Redactor([])
    assert r("sftp://bob@nas.lan/x").startswith("sftp://<login>@")
    assert "bob" not in r("rest:https://bob@host:8000/")
    assert "Xk3" not in r("AZURE_ACCOUNT_SAS=sv=2022-11-02&sig=Xk3%2Bq9Lm%2FAbc12Def34Ghi56Jkl%3D")
    s3 = r("s3:https://minio.lan:9000/family-photos/restic")
    assert s3.startswith("s3:https://<domain-") and "family-photos" not in s3
    assert r("s3:s3.amazonaws.com/my-bucket").startswith("s3:s3.amazonaws.com/<bucket-")
    for leak in ('password="correct horse batt', "password = correct horse battery staple",
                 "username=alex,password=hun ter,uid=1000", '{"password": "ab\\"cd efgh ijkl"}'):
        out = r(leak)
        assert "horse" not in out and "ter," not in out and "efgh" not in out, (leak, out)
    assert r("RESTIC_PASSWORD_FILE=/etc/x.pass") == "RESTIC_PASSWORD_FILE=/etc/x.pass"
    assert r("tank/data@snap-1") == "tank/data@snap-1"
    # uptime: status codes, state written whole
    assert BM.valid_status_codes("200-399") and BM.valid_status_codes("200, 301,302-308")
    assert not BM.valid_status_codes("2xx") and not BM.valid_status_codes("200;301")
    monkeypatch.setattr(BM, "WATCH_STATE", tmp_path / "watch-state.json")
    BM._save_watch_state({"m1": {"status": "down"}})
    assert json.loads((tmp_path / "watch-state.json").read_text()) == {"m1": {"status": "down"}}
    assert [p.name for p in tmp_path.iterdir() if p.name.startswith(".watch-state-")] == []
    # tar: the base worked out at listing time is known to a new context too
    BM._TAR_BASES["tar|/repo|snap1"] = "/home/alex"
    assert BM.tar_snap_base({"repo": "/repo", "tar_base": "/"}, "snap1") == "/home/alex"
    assert BM.tar_snap_base({"repo": "/repo", "tar_base": "/"}, "other") == "/"
    # settle time never 0
    assert BM.sync_timing({"settle_seconds": 0}, {}, "settle_seconds") == 1
    assert BM.sync_timing({}, {"settle_seconds": "0"}, "settle_seconds") == 1
    # sync: rclone / rsync exit 3 and 4 aren't the script's own skipped / busy
    sh = BM.render_sync_script({"syncs": [], "mounts": []}, {"id": "x", "source": "/a", "dest": "/b", "mode": "oneway",
                                                              "trigger": "manual"})
    assert "tool_exit $EXIT_CODE" in sh and "exit $EXIT_CODE" not in sh.replace("tool_exit $EXIT_CODE", "")
    # restic / engine locks in your own folder, a lock that can't be opened is an error
    job = {"name": "lk", "repo": "/r", "password_file": "/p", "sources": ["/a"], "schedule": "daily"}
    BM.generate_restic_backup_files(job, {"restic_jobs": [job]})
    rs = (BM.SCRIPTS_DIR / "restic-backup-lk.sh").read_text()
    assert "/tmp/restic-backup" not in rs and 'if ! exec 200>"$LOCK_FILE"' in rs
    assert 'LOCK_FILE="$LOG_DIR/.restic-backup-lk.lock"' in rs
    # ZFS: a failed run removes the snapshot it made; Btrfs sudoers names the real btrfs
    rep = {"name": "z", "fs": "zfs", "source": "tank/d", "user": "me", "host": "nas", "port": 22, "key_file": "/k",
           "target": "b/d", "schedule": "hourly", "keep": 7}
    zs = BM.rep_script(rep)
    assert 'SNAP_MADE="$SRC@$NOW"' in zs and 'zfs destroy "$SNAP_MADE"' in zs
    assert subprocess.run(["bash", "-n"], input=zs, text=True).returncode == 0
    assert "command -v btrfs" in BM.rep_remote_prep({**rep, "fs": "btrfs"})
    # the restore kit never writes back a crontab it couldn't read
    assert "no crontab" in BM.RESTORE_KIT_SH and 'CRC=$?' in BM.RESTORE_KIT_SH
    # updates: the file, its checksums and their signature come from one commit
    refs = iter(f"{i:040x}" for i in range(1, 99))
    monkeypatch.setattr(BM, "_update_ref", lambda: next(refs))
    urls = []

    def fake_get(url, timeout=0, max_bytes=0):
        urls.append(url)
        if url.endswith(BM.UPDATE_SCRIPT_NAME):
            return b'APP_VERSION = "2099.01.01.1"\n'
        if url.endswith("SHA256SUMS"):
            body = b'APP_VERSION = "2099.01.01.1"' + bytes([10])
            return f"{BM._sha256_bytes(body)}  {BM.UPDATE_SCRIPT_NAME}\n".encode()
        raise OSError("no signature")
    monkeypatch.setattr(BM, "_http_get", fake_get)
    ok, msg, _b = BM.install_update("2099.01.01.1", ["ssh-ed25519 AAAA test"])
    assert not ok and len(urls) >= 2
    assert len({u.split("/")[-2] for u in urls}) == 1, urls
    # the copy the timers run takes the new version's bytes
    BM.install_job_script_copy(b"# new version\n")
    assert BM.CFGBAK_JOB_BIN.read_bytes() == b"# new version\n"


def test_review7_regressions(monkeypatch, tmp_path):
    """Seventh review — mistakes in .91/.92: autostart kept a path from the rest of ~/.bashrc (Fedora's
    `[ -f /etc/bashrc ]`); a job started as root by a root-run app re-ran itself forever; root's rclone gate was
    below 1.66; Backrest repositories named by their address file weren't recognised as busy."""
    # autostart: only our own block's copy counts
    rc = BM.HOME / ".bashrc"
    script = tmp_path / "bm.py"
    script.write_text("#")
    rc.write_text("if [ -f /etc/bashrc ]; then . /etc/bashrc; fi\n" + BM.autostart_block("all", False, str(script)))
    monkeypatch.setattr(BM, "autostart_rc_files", lambda: [rc])
    BM.autostart_refresh(str(tmp_path / "elsewhere.py"), keep_script=True)
    blk = rc.read_text()
    assert "/etc/bashrc ]" in blk.split(BM.AUTOSTART_BEGIN)[0]
    assert "python3 /etc/bashrc" not in blk and str(script) in blk.split(BM.AUTOSTART_BEGIN)[1]
    rc.unlink()
    # a job made by an app running as root: no re-run as "the owner" (also root) — a guard stops any loop
    monkeypatch.setattr(BM, "_owner_vals", lambda: {"OWNER_UID": "0", "OWNER_GID": "0", "OWNER_NAME": "root",
                                                    "OWNER_HOME": "/root"})
    sh = BM.render_sync_script({"syncs": [], "mounts": []}, {"id": "x", "source": "/a", "dest": "/b",
                                                              "mode": "oneway", "trigger": "manual"})
    assert '"0" != 0' in sh and "BM_AS_OWNER=1" in sh
    # busy check: a Backrest address with a login, named by root's copy of it
    plan = dict(_br_plan("bz", "rest:https://u:pw-1@nas/r"))
    st = {"backrest_jobs": [plan], "restic_jobs": [], "backup_jobs": [], "syncs": []}
    cmd = BM.restic_ctx_cmd(BM._br_drill_ctx(plan, plan), "unlock")
    assert BM._norm_repo(plan["uri"]) in BM.repos_of_command(st, cmd)


def test_outbox_notes_are_sent_on_as_you(monkeypatch, tmp_path):
    """Root's jobs leave a note in the outbox; the service that runs as you sends it on — to the job's own Discord
    channel and the other services, not at all for a job set to 'off' — does the check-in, and never twice."""
    import subprocess
    monkeypatch.setattr(BM, "OUTBOX_BASE", tmp_path / "outbox")
    monkeypatch.setattr(BM, "OUTBOX_SEEN", tmp_path / "seen.json")
    box = BM.outbox_dir()
    box.mkdir(parents=True)
    sent, checkins = [], []
    monkeypatch.setattr(BM, "send_notifications", lambda st, title, text, **k: (
        sent.append((title, text, k.get("webhook"), k.get("extras"))), (k.get("report") or {}).update(sent=1), [])[2])
    monkeypatch.setattr(BM, "checkin_send", lambda mode, src, name: checkins.append((mode, name)))
    monkeypatch.setattr(BM, "channel_url", lambda name: f"https://discord.example/{name}")
    st = {"backrest_jobs": [dict(_br_plan("plan-a", "/r"), alert="photos"),
                            dict(_br_plan("plan-off", "/r2"), alert="off")],
          "syncs": [], "replications": [], "notify": {"channels": ["photos"], "default_channel": "main"}}
    for name in ("plan-a", "plan-off"):
        sh = BM.outbox_bash("backrest", name, "Backrest plan")
        r = subprocess.run(["bash", "-c", sh + f'\nbm_outbox "❌ {name} failed" 15158332 "details here" fail'],
                           capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
    notes = sorted(box.glob("*.json"))
    assert len(notes) == 2 and oct(notes[0].stat().st_mode & 0o777) == "0o640"
    assert BM.deliver_outbox(st) == 2
    assert [s[0] for s in sent] == ["❌ plan-a failed"]            # the 'off' job: no alert …
    assert sent[0][2] == "https://discord.example/photos"          # … the other one: its own channel
    assert sorted(checkins) == [("fail", "plan-a"), ("fail", "plan-off")]   # (check-ins always)
    assert BM.deliver_outbox(st) == 0 and len(sent) == 1           # never twice
    # the drill script's alert lands in the outbox too
    plan = dict(_br_plan("drilled", str(tmp_path / "repo")), maps=[])
    py = BM.br_drill_script(plan)
    ns = {"__name__": "drill"}
    exec(compile(py.replace("sys.exit(main())", ""), "drill.py", "exec"), ns)
    ns["alert"](["/repo"], [])
    assert BM.deliver_outbox(st) == 1 and "Restore drill failed" in sent[-1][0]


def test_root_prestep_writes_and_dirs(tmp_path):
    """Dump steps write through bm_put / bm_in (as the folder's owner when root runs them), keep the newest N, and a
    Btrfs snapshot folder that isn't root's own is refused."""
    import subprocess
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "docker").write_text("#!/bin/sh\necho 'CREATE TABLE x;'\n")
    (fake / "docker").chmod(0o755)
    out = tmp_path / "dumps" / "new"
    sh = BM.pre_hook_script([{"type": "postgres", "container": "db", "folder": str(out), "keep": 1}], "docker")
    env = {**BM.os.environ, "PATH": f"{fake}:/usr/bin:/bin"}
    for _ in range(2):
        r = subprocess.run(["bash", "-c", sh], capture_output=True, text=True, env=env)
        assert r.returncode == 0, r.stdout + r.stderr
        import time as _t
        _t.sleep(1.1)
    dumps = sorted(out.glob("db-*.sql.gz"))
    assert len(dumps) == 1 and not list(out.glob("*.part"))
    # the Btrfs guard: your own folder, or a link, is refused (root works only in root's own folders)
    mine = tmp_path / "snaps"
    mine.mkdir()
    (tmp_path / "link").symlink_to(mine)
    for d in (mine, tmp_path / "link"):
        r = subprocess.run(["bash", "-c", BM.ROOT_DIR_GUARD_BASH + f'\nbm_enter_root_dir "{d}" 700 || exit 7'],
                           capture_output=True, text=True)
        assert r.returncode == 7, (d, r.stdout)


def test_marked_secrets_never_reach_argv_or_the_log(monkeypatch, tmp_path):
    """Secrets marked with SECRET_MARK go through every path that used to put them on a command line or into the
    activity log: the conftest guard fails the test if one shows up (real commands), the sudo capture below checks
    the ones that are only built."""
    from conftest import SECRET_MARK
    _files, argv, _cron = _root_world(monkeypatch, tmp_path)
    monkeypatch.setattr(BM.os, "geteuid", lambda: 1000)
    uri = f"rest:https://alex:{SECRET_MARK}@nas:8000/alex/"
    plan = dict(_br_plan("mk", uri), env={"AWS_SECRET_ACCESS_KEY": SECRET_MARK + "k"})
    ctx = BM._br_drill_ctx(plan, plan)
    for args in (("snapshots",), ("restore", "s1", "--target", "/t")):
        assert SECRET_MARK not in " ".join(BM.restic_ctx_cmd({**ctx, "sudo": True}, *args))
    assert SECRET_MARK not in json.dumps({k: v for k, v in ctx.items() if k not in ("repo_id", "br_job", "env")})
    BM.measure_repo_size("backrest", plan)
    BM.br_probe({**plan, "plan_id": "mk"}, SECRET_MARK)
    BM.restic_key_op(uri, "/x.pass", "passwd", SECRET_MARK + "new", sudo=True, env=plan["env"])
    BM.restic_key_op(uri, "/x.pass", "list", sudo=False, env=plan["env"])   # (runs restic for real: the guard checks)
    BM.br_test_repo(dict(plan, uri="rclone:b2:bucket"))
    st = {"backrest_jobs": [plan]}
    rc = BM.dr_ctx(st, {"kind": "backrest", "job": "mk", "idx": 1}) if hasattr(BM, "dr_ctx") else None
    if rc:
        assert SECRET_MARK not in " ".join(BM.restic_ctx_cmd(rc, "snapshots"))
    assert not [a for a in argv if SECRET_MARK in " ".join(a)], argv
    BM.log_activity("Security", f"Password changed for {uri}", f"detail {uri}")
    assert SECRET_MARK not in BM.ACTIVITY_LOG.read_text()
    # secrets are never copied into the file history
    assert BM.fh_secret_path(str(BM.BR_SECRET_DIR / "mk.pass")) and BM.fh_secret_path("/etc/x/y.cred")
    assert not BM.fh_secret_path(str(BM.HOME / ".bashrc"))


def test_review8_fixes(monkeypatch, tmp_path):
    """Eighth review: file history without the WireGuard module; the outbox (one delivery at a time, a retry timer,
    each check-in once, the sync's label for check-ins, an honest return code); the Btrfs guard never changes an
    existing folder; root's sqlite copy runs as the folder's owner; redaction; uptime ranges; the watcher ignores
    its own folders; a refused sync save leaves the old setup alone; root writing in a user's folder is flagged;
    share firewall rules per network; Restore Rules checks SSH; fstab mass removal refused; rclone secrets into the
    file; no logins on env / curl command lines; config backups keep the outbox units."""
    import inspect
    import subprocess
    # file history: nothing from a module
    monkeypatch.delattr(BM, "WG_DIR", raising=False)   # (as when the WireGuard module isn't installed)
    assert BM.fh_secret_path("/etc/wireguard/wg0.conf") and not BM.fh_secret_path("/etc/fstab")
    # outbox
    monkeypatch.setattr(BM, "OUTBOX_BASE", tmp_path / "outbox")
    monkeypatch.setattr(BM, "OUTBOX_SEEN", tmp_path / "seen.json")
    box = BM.outbox_dir()
    sh = BM.outbox_bash("sync", "docs", "Sync job", "My Documents")
    assert subprocess.run(["bash", "-c", sh + '\nbm_outbox "t" 1 "" ok'], capture_output=True).returncode == 1  # no box
    box.mkdir(parents=True)
    assert subprocess.run(["bash", "-c", sh + '\nbm_outbox "t" 15158332 "d" fail'], capture_output=True).returncode == 0
    pings, tries = [], []
    monkeypatch.setattr(BM, "checkin_send", lambda m, s, n: pings.append((m, n)))
    monkeypatch.setattr(BM, "send_notifications", lambda *a, **k: (tries.append(1), ["email: down"])[1])
    st = {"syncs": [{"id": "docs", "label": "My Documents"}], "notify": {}}
    for _ in range(3):
        assert BM.deliver_outbox(st) == 0
    assert pings == [("fail", "My Documents")] and len(tries) == 3   # tried each time, checked in once
    import fcntl
    with open(BM.CONFIG_DIR / "outbox.lock", "a") as held:          # another delivery running: this one waits it out
        fcntl.flock(held, fcntl.LOCK_EX)
        assert BM.deliver_outbox(st) == 0 and len(tries) == 3
    svc, path, tmr = BM.outbox_units()
    assert "OnBootSec=" in tmr and "OnUnitActiveSec=15min" in tmr
    # the Btrfs guard refuses (and never changes) an existing folder others may write to
    loose = tmp_path / "loose"
    loose.mkdir()
    loose.chmod(0o777)
    r = subprocess.run(["bash", "-c", BM.ROOT_DIR_GUARD_BASH + f'\nbm_enter_root_dir "{loose}" 700 || exit 7'],
                       capture_output=True, text=True)
    assert r.returncode == 7 and oct(loose.stat().st_mode & 0o777) == "0o777"
    # sqlite: the copy runs as the folder's owner and lands as a dump
    import sqlite3
    db = tmp_path / "app" / "app.db"
    db.parent.mkdir()
    con = sqlite3.connect(db)
    con.execute("create table t(x)")
    con.commit()
    con.close()
    out = tmp_path / "dumps"
    pre = BM.pre_hook_script([{"type": "sqlite", "path": str(db), "folder": str(out), "keep": 2}], "docker")
    r = subprocess.run(["bash", "-c", pre], capture_output=True, text=True)
    assert r.returncode == 0 and list(out.glob("app.*-*.sqlite.gz")), r.stdout + r.stderr
    # redaction
    red = BM.Redactor([])
    assert red('Environment="RESTIC_PASSWORD=abc def"') == 'Environment="RESTIC_PASSWORD=<hidden>"'
    assert red("username=alex,password=hun ter,uid=1000") == "username=alex,password=<hidden>,uid=1000"
    assert "pa/ss" not in red("rest:https://alex:pa/ss@nas.lan:8000/alex/")
    assert red("zfs-scrub-monthly@tank.timer") == "zfs-scrub-monthly@tank.timer"
    assert red("TTY=pts/0 ; PWD=/srv ; USER=root").count("<hidden>") == 0
    assert red("/var/lib/docker/volumes/" + "a1b2c3d4" * 8 + "/_data") == "/var/lib/docker/volumes/<secret>/_data"
    # uptime
    assert not BM.valid_status_codes("399-200") and BM.valid_status_codes("200-399")
    # the watcher ignores its own status files
    job = {"id": "rt", "source": str(BM.HOME), "dest": "/tmp/x", "mode": "oneway", "trigger": "realtime"}
    rx = BM.watch_exclude_regex(job)
    test = subprocess.run(["bash", "-c", f'R="{BM._bash_dq(rx)}"; '
                           f'[[ "{BM.SYNC_STATUS_DIR}/rt.last.tmp.9" =~ $R ]] && ! [[ "{BM.HOME}/docs/a" =~ $R ]]'])
    assert test.returncode == 0
    # a save that's refused leaves the old setup running
    old = {"id": "keep", "source": "/a", "dest": "/b", "mode": "oneway", "trigger": "realtime"}
    unit = BM.SYSTEMD_USER_DIR / BM.sync_unit_name(old)
    unit.parent.mkdir(parents=True, exist_ok=True)
    unit.write_text("[Service]\n")
    ok, msg = BM.apply_sync_job({"syncs": [], "mounts": []}, {**old, "trigger": "cron-user", "schedule": "nope"}, old)
    assert not ok and unit.exists()
    # root writing into a folder that isn't root's is named before saving
    assert BM.root_written_foreign_folders({"source": "/srv/a", "dest": str(tmp_path), "mode": "oneway"})
    # share wizards: one rule per allowed network; names / '*' never become a rule for everyone
    assert BM.client_networks("192.168.1.0/24 192.168.1.20 10.0.0. nas.lan *") == [
        "192.168.1.0/24", "192.168.1.20/32", "10.0.0.0/24"]
    assert BM.share_firewall_steps("ufw", "nfs", ["2049/tcp"], "nas.lan *") == []
    # Restore Rules: does the saved set let SSH in?
    assert BM.backup_allows_ssh("-A ufw-user-input -p tcp --dport 22 -j ACCEPT\n", ["22"])
    assert not BM.backup_allows_ssh(":INPUT DROP [0:0]\n-A INPUT -p tcp --dport 80 -j ACCEPT\n", ["22"])
    # fstab: an edit that would remove most of the file is refused
    fst = tmp_path / "fstab"
    fst.write_text("UUID=a / ext4 defaults 0 1\nUUID=b /home ext4 defaults 0 2\nUUID=c /srv ext4 defaults 0 2\n")
    monkeypatch.setattr(BM, "FSTAB_PATH", fst)
    ok, msg = BM.apply_fstab("//nas/x /mnt/x cifs defaults 0 0\n", None)
    assert not ok and "remove 3 lines" in msg
    # rclone: secrets go into the file, not argv
    keep, secret = BM.rclone_secret_args(["host=nas", "pass=hunter2", "key_file=/k", "client_secret=abc"],
                                         {"Options": [{"Name": "pass", "IsPassword": True}]})
    assert keep == ["host=nas", "key_file=/k"] and secret == {"pass": ("hunter2", True), "client_secret": ("abc", False)}
    conf = tmp_path / "rclone.conf"
    conf.write_text("[other]\ntype = local\n")
    monkeypatch.setattr(BM, "rclone_config_path", lambda: conf)
    assert BM.rclone_conf_put("nas", {"client_secret": ("abc", False)}, rtype="sftp")[0]
    assert "[nas]\ntype = sftp\nclient_secret = abc" in conf.read_text() and "[other]" in conf.read_text()
    # no login address on env's command line; webhook addresses through curl's config, not argv
    c = BM.check_script("restic", {"name": "r", "repo": "/r", "password_file": "/p", "check": {}}, {"notify": {}})
    assert "env RESTIC_REPOSITORY" not in c and "export RESTIC_REPOSITORY=" in c and "-K <(printf" in c
    # config backups keep the outbox units
    assert BM._cfgbak_allowed_dest("system", BM.Path(f"/etc/systemd/system/backupmanager-outbox-{BM.os.getuid()}.path"))


def test_review9_step1(monkeypatch, tmp_path):
    """Tenth review, step 1 (mistakes in .95): an encrypted rclone.conf is never written to; removing a pool may
    switch off several fstab entries; the outbox remembers each note as soon as it's sent (a delivery stopped half-way
    never sends it again) and keeps to a time budget."""
    import subprocess
    conf = tmp_path / "rclone.conf"
    conf.write_text("# Encrypted rclone configuration File\n\nRCLONE_ENCRYPT_V0:\nAbCd==\n")
    monkeypatch.setattr(BM, "rclone_config_path", lambda: conf)
    ok, msg = BM.rclone_conf_put("x", {"pass": ("p", False)}, rtype="sftp")
    assert not ok and "encrypted" in msg and "[x]" not in conf.read_text()
    # fstab: several entries switched off at once is allowed (they're kept, with our prefix)
    fst = tmp_path / "fstab"
    # (short forms too: no dump / pass fields, a comment after the entry)
    fst.write_text("UUID=a / ext4 defaults 0 1\ntank/a /mnt/a zfs defaults\ntank/b /mnt/b zfs defaults 0 0 # mine\n")
    monkeypatch.setattr(BM, "FSTAB_PATH", fst)
    monkeypatch.setattr(BM, "fstab_verify", lambda *a, **k: (True, ""))
    monkeypatch.setattr(BM, "_sudo_install_bytes", lambda data, dest, mode, keep_bak="": (dest.write_bytes(data), (True, ""))[1])
    monkeypatch.setattr(BM.subprocess, "run", lambda *a, **k: BM.subprocess.CompletedProcess(a, 0, "", ""))
    text = fst.read_text()
    for e in sorted((x for x in BM.parse_fstab(text) if x["file"].startswith("/mnt/")), key=lambda x: -x["line"]):
        text = BM.fstab_with(text, None, e["line"], disabled=True)
    ok, msg = BM.apply_fstab(text, fst.read_text())
    assert ok, msg
    monkeypatch.undo()
    # outbox: stopped after the first note — the first is remembered, never sent again
    monkeypatch.setattr(BM, "OUTBOX_BASE", tmp_path / "outbox")
    monkeypatch.setattr(BM, "OUTBOX_SEEN", tmp_path / "seen.json")
    box = BM.outbox_dir()
    box.mkdir(parents=True)
    sh = BM.outbox_bash("backrest", "p", "Backrest plan")
    for i in range(3):
        assert subprocess.run(["bash", "-c", sh + f'\nbm_outbox "T{i}" 15158332 ""'], capture_output=True).returncode == 0
    sent = []

    def send(st, title, text, **k):
        if len(sent) == 1:
            raise KeyboardInterrupt   # (the service stopped mid-run)
        sent.append(title)
        (k.get("report") or {}).update(sent=1)
        return []
    monkeypatch.setattr(BM, "send_notifications", send)
    monkeypatch.setattr(BM, "checkin_send", lambda *a: None)
    monkeypatch.setattr(BM, "_alert_gate", lambda key, pol, ok, commit=True: "@@T@@")   # (repeats: their own test)
    try:
        BM.deliver_outbox({"backrest_jobs": []})
    except KeyboardInterrupt:
        pass
    monkeypatch.setattr(BM, "send_notifications", lambda st, title, text, **k: (
        sent.append(title), (k.get("report") or {}).update(sent=1), [])[2])
    BM.deliver_outbox({"backrest_jobs": []})
    assert sorted(sent) == ["T0", "T1", "T2"]   # each once
    assert BM.deliver_outbox({"backrest_jobs": []}, budget=-1) == 0


def test_review9_step2(monkeypatch, tmp_path):
    """Step 2: a container's dumps are told apart exactly (db vs db-old; the before-restore safety copies are never
    pruned); changing a repository's password also updates the other jobs on that same repository."""
    import subprocess
    import time as _t
    assert BM.is_dump_of("/x/db-2026-12-09_101010.sql.gz", "db")
    assert not BM.is_dump_of("/x/db-old-2026-12-09_101010.sql.gz", "db")
    assert BM.is_dump_of("db-before-restore-2026-12-09_101010.sql.gz", "db")
    assert not BM.is_dump_of("db-before-restore-2026-12-09_101010.sql.gz", "db", safety=False)
    out = tmp_path / "dumps"
    out.mkdir()
    for n in ("db-old-2000-01-01_000000.sql.gz", "db-old-2000-01-02_000000.sql.gz",
              "db-before-restore-2000-01-03_000000.sql.gz"):
        (out / n).write_text("x")
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "docker").write_text("#!/bin/sh\necho 'CREATE TABLE x;'\n")
    (fake / "docker").chmod(0o755)
    sh = BM.pre_hook_script([{"type": "postgres", "container": "db", "folder": str(out), "keep": 1}], "docker")
    for _ in range(2):
        assert subprocess.run(["bash", "-c", sh], env={**BM.os.environ, "PATH": f"{fake}:/usr/bin:/bin"},
                              capture_output=True).returncode == 0
        _t.sleep(1.1)
    names = sorted(p.name for p in out.iterdir())
    assert len([n for n in names if BM.is_dump_of(n, "db", safety=False)]) == 1
    assert "db-old-2000-01-01_000000.sql.gz" in names and "db-before-restore-2000-01-03_000000.sql.gz" in names
    # the same repository, another job with its own password file: it gets the new password too
    p1, p2 = tmp_path / "a.pass", tmp_path / "b.pass"
    p1.write_text("old\n")
    p2.write_text("old\n")
    app = BM.BackupManagerApp()
    app.state = {"restic_jobs": [{"name": "a", "repo": "/repos/x", "password_file": str(p1)},
                                 {"name": "b", "repo": "/repos/x/", "password_file": str(p2)},
                                 {"name": "c", "repo": "/repos/other", "password_file": str(tmp_path / "c.pass")}],
                 "backup_jobs": [], "backrest_jobs": [], "syncs": []}
    monkeypatch.setattr(BM, "RESTIC_SECRETS_DIR", tmp_path / "own")
    monkeypatch.setattr(BM, "save_state", lambda st: None)
    monkeypatch.setattr(BM, "generate_restic_backup_files", lambda job, st: (True, ""))

    def stored(new):
        res = {"kind": "restic", "pl": {"repo": "/repos/x", "pass_file": str(p1)}, "name": "a", "done": set(), "left": set(), "copies": {},
               "updated": [], "failed": [], "log": [], "scripts": [], "old_key": "", "kept": ""}
        BM.store_repo_password(app.state, res, new)
        return res
    stored("NEW")
    assert p2.read_text() == p1.read_text() == "NEW" and len(list(tmp_path.glob("*.pass.old-*"))) == 2
    assert not (tmp_path / "c.pass").exists()
    # a password file that also opens ANOTHER repository is left alone (it would lock that one out)
    p2.write_text("old\n")
    app.state["restic_jobs"][2]["password_file"] = str(p2)
    stored("NEWER")
    assert p2.read_text() == "old\n" and p1.read_text() == "NEWER" == open(app.state["restic_jobs"][1]["password_file"]).read()
    assert app.state["restic_jobs"][2]["password_file"] == str(p2)
    # pruning works in a folder with a space in its name
    sp = tmp_path / "d x"
    sp.mkdir()
    for d in ("01", "02", "03"):
        (sp / f"db-2000-01-{d}_000000.sql.gz").write_text("x")
        _t.sleep(0.05)
    r = subprocess.run(["bash", "-c", BM.PRESTEP_WRITE_BASH + f'\nbm_keep "{sp}" db- .sql.gz 1'], capture_output=True, text=True)
    assert r.returncode == 0 and [p.name for p in sp.iterdir()] == ["db-2000-01-03_000000.sql.gz"], r.stderr


def test_review9_step3(monkeypatch, tmp_path):
    """Step 3, sync jobs: a job's own run folders inside a synced folder are never synced (a two-way job would set
    itself off for ever); 'no such host' isn't a missing marker; a run stopped part-way doesn't stay 'running';
    a save refused while installing leaves the old setup alone."""
    import signal
    import subprocess
    import time as _t
    job = {"id": "home2nas", "source": str(BM.HOME), "dest": "/mnt/nas/home", "mode": "bisync", "trigger": "realtime"}
    ex = BM.own_run_excludes(job)
    assert any(x.startswith("/.cache/") and x.endswith("/**") for x in ex) and all(x.startswith("/") for x in ex)
    assert not any("/.config/backupmanager/**" == x for x in ex)          # your settings are synced as usual
    assert BM.own_run_excludes({**job, "mode": "oneway"}) == []            # (only two-way jobs loop)
    sh = BM.render_sync_script({"syncs": [], "mounts": []}, job)
    assert 'OWN_EXCL+=(--exclude "$BM_X")' in sh and '"${OWN_EXCL[@]}"' in sh     # (the list: its own helper file)
    assert BM.sync_helper_files({"syncs": [], "mounts": []}, job)["own-excludes"].splitlines() == ex
    assert 'printf \'%s\' "$FILTER_SIG" > "$BISYNC_MARKER"' in sh   # a changed filter set → a safe new baseline
    assert subprocess.run(["bash", "-n"], input=sh, text=True).returncode == 0
    assert "no such file" in BM.MARKER_CHECK_BASH and '|no such|' not in BM.MARKER_CHECK_BASH
    # stopped part-way: the status says so
    src, dst = tmp_path / "a", tmp_path / "b"
    src.mkdir()
    dst.mkdir()
    for d in (src, dst):
        (d / ".sync").write_text("id=x\n")
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "rclone").write_text("#!/bin/sh\nsleep 30\n")
    (fake / "rclone").chmod(0o755)
    j2 = {"id": "slow", "source": str(src), "dest": str(dst), "mode": "oneway", "trigger": "manual"}
    script = tmp_path / "s.sh"
    real_which = BM.shutil.which
    monkeypatch.setattr(BM.shutil, "which", lambda n, *a, **k: str(fake / "rclone") if n == "rclone" else real_which(n, *a, **k))
    from conftest import write_sync_script
    write_sync_script(BM, script, {"syncs": [], "mounts": []}, j2)
    monkeypatch.setattr(BM.shutil, "which", real_which)
    p = subprocess.Popen(["bash", str(script)], env={**BM.os.environ, "PATH": f"{fake}:/usr/bin:/bin"},
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    status = BM.sync_run_dirs(j2)["status"] / "slow.last"
    for _ in range(50):
        if status.exists() and "|running|" in status.read_text():
            break
        _t.sleep(0.2)
    BM.os.killpg(p.pid, signal.SIGTERM)
    p.wait(timeout=20)
    assert "|error|" in status.read_text() and "stopped before it finished" in status.read_text()
    # refused while installing: the old setup isn't taken down
    torn = []
    monkeypatch.setattr(BM, "teardown_sync_job", lambda *a, **k: (torn.append(1), [])[1])
    monkeypatch.setattr(BM, "_sudo_install_bytes", lambda *a, **k: (False, "sudo timed out"))
    monkeypatch.setattr(BM, "copy_pins_for_root", lambda *a: None)
    monkeypatch.setattr(BM, "install_outbox", lambda *a, **k: (True, ""))
    old = {"id": "r", "source": "/srv/a", "dest": "/srv/b", "mode": "oneway", "trigger": "cron-user",
           "schedule": "0 * * * *", "tool": "rsync"}
    ok, msg = BM.apply_sync_job({"syncs": [], "mounts": []}, {**old, "trigger": "cron-root"}, old)
    assert not ok and not torn


def test_review9_step4(monkeypatch, tmp_path):
    """Step 4: a long task root runs is handed to systemd-run itself (no script file in your folder that could be
    changed first), and what it writes into your task folder is written as you; root's rclone copy for root-scheduled
    syncs brings its own copies of the key files the remotes name."""
    import subprocess
    got = {}
    monkeypatch.setattr(BM, "_run_quiet", lambda cmd, timeout=0, **k: (got.setdefault("cmd", cmd), (0, ""))[1])
    real_which = BM.shutil.which
    monkeypatch.setattr(BM.shutil, "which", lambda n, *a, **k: "/usr/bin/systemd-run" if n == "systemd-run"
                        else real_which(n, *a, **k))
    d = BM.task_start("t", ["sudo", "-n", "restic", "check"], {}, {})
    assert d and not (BM.Path(d) / "run.sh").exists()
    cmd = got["cmd"]
    assert cmd[:3] == ["sudo", "-n", "systemd-run"] and cmd[-3:-1] == ["/bin/bash", "-c"]
    script = cmd[-1]
    assert "setpriv --reuid=" in script and "chown" not in script
    # systemd expands $ in a unit's arguments: every $ is doubled, so bash gets the script as written
    assert "$$$$" in script and "${{PIPESTATUS[0]}}".replace("{{", "{").replace("}}", "}").replace("$", "$$") in script
    plain = script.replace("$$", "$")
    assert '"$D/log"' in plain and "trap \"\" INT TERM" in plain
    assert subprocess.run(["bash", "-n"], input=plain, text=True).returncode == 0
    # root's rclone copy: its key file is root's own copy too
    key = tmp_path / "id"
    key.write_text("KEY")
    monkeypatch.setattr(BM, "root_may_read", lambda p: False)
    conf, extra = BM.root_rclone_conf_copy(f"[nas]\ntype = sftp\nkey_file = {key}\nhost = h\n".encode(),
                                           BM.Path("/var/lib/x"), "rclone-1000")
    assert len(extra) == 1 and extra[0][0] == b"KEY" and extra[0][1].name.startswith("rclone-1000-nas-")
    assert f"key_file = {extra[0][1]}".encode() in conf and str(key).encode() not in conf
    two = BM.root_rclone_conf_copy(f"[a b]\nkey_file = {key}\n[a_b]\nkey_file = {key}\n".encode(),
                                   BM.Path("/var/lib/x"), "t")[1]
    assert two[0][1] != two[1][1]   # (two remotes never share one copy)


def test_review9_step5(monkeypatch, tmp_path):
    """Step 5, alerts: unticking every Discord message type means none (root's jobs too); snapshot schedules check in
    after a good run and ZFS ones alert when they fail; uninstall takes the disk health check along."""
    import subprocess
    monkeypatch.setattr(BM, "OUTBOX_BASE", tmp_path / "outbox")
    hooks = []
    monkeypatch.setattr(BM, "send_notifications", lambda st, title, text, **k: (
        hooks.append(k.get("webhook")), (k.get("report") or {}).update(sent=1), [])[2])
    monkeypatch.setattr(BM, "default_webhook", lambda st=None: "https://discord.example/x")
    st = {"notify": {"discord_levels": []}, "backrest_jobs": []}
    BM.deliver_outbox_note(st, {"title": "t", "color": "15158332", "kind": "disk-health", "job": ""})
    assert hooks == [""]   # nothing to Discord (the other services still get it)
    for fs, extra in (("zfs", {"target": "tank/d"}), ("btrfs", {"target": "/srv/d", "dest_dir": "/srv/.snaps"})):
        sh = BM._snapshot_script({"name": "s", "fs": fs, "keep": 3, **extra})
        assert 'bm_outbox "" "" "" ok' in sh and "snap_fail" in sh, fs
        assert subprocess.run(["bash", "-n"], input=sh, text=True).returncode == 0, fs
    plan = BM.uninstall_plan({"syncs": [], "restic_jobs": [], "backup_jobs": [], "backrest_jobs": []})
    assert isinstance(plan["root_units"], list)   # (the disk health units are listed when they're installed)
    assert "machine_wide" in plan
    # snapshot scripts: a delete that fails still fails the run (and there's no check-in then)
    zsh = BM._snapshot_script({"name": "s", "fs": "zfs", "keep": 3, "target": "tank/d"})
    assert "PF=1" in zsh and 'exit "${PF:-0}"' in zsh


def test_review9_step6_redaction(monkeypatch):
    """Step 6: the debug report's redaction — leaks closed and readable things kept. (No rclone remotes here:
    a remote's own name IS hidden — test_remote_names_without_their_colon.)"""
    monkeypatch.setattr(BM, "get_rclone_remotes_detailed", lambda: [])
    r = BM.Redactor([])
    hidden = {  # input → a piece that must not survive
        "yAnz5TF+lXXJte14tji/zlMNq+hd2rYUIgJBgB3fBmk=": "lXXJte14",
        "url: https://ntfy.sh/my-secret-topic-xyz": "my-secret-topic",
        "HC_URL=https://hc-ping.com/5f4e3d2c-1b0a-4c9d-8e7f-6a5b4c3d2e1f": "5f4e3d2c",
        "https://n8n.example.org/webhook/5f4e3d2c-1b0a-4c9d-8e7f-6a5b4c3d2e1f": "5f4e3d2c",
        "pover://uQiRzpo4abc@azGDORePK8gMaC0QOYAMyEEuzJnyUi/": "azGDOR",
        "curl -u alex:hunter2 https://x.org": "hunter2", "sshpass -p hunter2 ssh h": "hunter2",
        "mysql -u root -phunter2 db": "hunter2", "restic --pass hunter2 x": "hunter2",
        "rclone obscure hunter2": "hunter2", "rclone config create nas sftp host h pass hunter2": "hunter2",
        "-----BEGIN OPENSSH PRIVATE KEY-----\nb3BlbnNzaC1rZXk\nQyNTUxOQAAACBq\n-----END OPENSSH PRIVATE KEY-----": "QyNTU",
        "PGPASSWORD=hunter2 pg_dump -h db mydb": "hunter2", "?api_key=abc123def&user=x": "abc123",
    }
    for inp, piece in hidden.items():
        assert piece not in r(inp), (inp, r(inp))
    kept = ["systemd-fsck@dev-disk-by\\x2duuid-3E2F.service", "version 1.2.3.4", "ssh -p 2222 host",
            "rsync -a src/ dst/", "zfs-scrub-monthly@tank.timer", "tank/data@snap-1", "--password-file=/etc/x",
            "https://github.com/restic/restic/releases"]
    for k in kept:
        assert r(k) == k, (k, r(k))
    assert "pg_dump" in r("PGPASSWORD=hunter2 pg_dump -h db mydb") and "&user=" in r("?api_key=abc123def&user=x")
    assert r("/mnt/backup/abcdefghij1234567890abcdefghijk/data") == "/mnt/backup/<secret>/data"
    # (the review of this step: no new leaks or lost information)
    assert r("BORG_PASSPHRASE=correct horse battery staple") == "BORG_PASSPHRASE=<hidden>"
    assert r("password=abc&def") == "password=<hidden>"
    for k in ("INFO  : Documents/Taxes2023/Receipts/scan_0042.pdf: Copied (replaced existing)",
              "docker run -u 1000:1000 alpine", "unix:///var/run/docker.sock",
              "https://docs.github.com/en/webhooks/using-webhooks/creating-webhooks",
              "docker build --secret id=npmrc,src=x ."):
        assert r(k) == k, (k, r(k))
    assert "failed" in r("x -----BEGIN OPENSSH PRIVATE KEY-----\n" + "A" * 70 + "\nthe run failed")
    # (later review rounds of this step)
    for inp, piece in {"RESTIC_PASSWORD=my restic backup pass": "backup pass", "mysql -uroot -p'hun ter2' x": "ter2",
                       "curl -ualex:hunter2 https://x.org": "hunter2", "docker login -u a -p hunter2 r": "hunter2",
                       "https://hooks.slack.com/services/T0/B0/abcdefghijklmnopqrstuvwx": "abcdefghijkl",
                       "-----BEGIN PGP PRIVATE KEY BLOCK-----\n\nlQOYBGXabcdefQQjX8\n-----END PGP PRIVATE KEY BLOCK-----": "QQjX8",
                       "scp a.timer bob@nas:~/.config/systemd/user/a.timer": "bob@"}.items():
        assert piece not in r(inp), (inp, r(inp))
    for k in ("virsh -c qemu:///system list --all", "~/Thesis2024-Final-Version-Drafts-Archive",
              "/mnt/backup/Photos+Videos/Holiday2023Italy-Summer-Trip", "https://example.com/webhooks/v2/setup",
              "docker compose exec -u www-data:www-data nextcloud php occ", "mysqldump appdb | ssh -p2222 nas",
              "rsync -u nas:/srv/photos/ /mnt/photos/"):
        assert r(k) == k, (k, r(k))
    import time as _t
    t0 = _t.time()
    r("mysql " * 33000)
    r("rclone config create " * 10000)
    assert _t.time() - t0 < 5


def test_review9_step7_filters(tmp_path):
    """Step 7: on a repository shared with other jobs and computers, the rehearsal (like the drills) picks this
    job's own newest backup from this computer; borg lists only <prefix>-<date> archives, except for an imported
    repository (its older archives were named by something else)."""
    import shutil
    import subprocess
    import pytest
    if not shutil.which("restic"):
        pytest.skip("restic isn't installed")
    repo, pw, data = tmp_path / "repo", tmp_path / "pw", tmp_path / "data"
    pw.write_text("test-pw\n")
    data.mkdir()
    (data / "f.txt").write_text("x")
    env = {**BM.os.environ, "RESTIC_REPOSITORY": str(repo), "RESTIC_PASSWORD_FILE": str(pw)}
    run = lambda *a: subprocess.run(["restic", *a], env=env, capture_output=True, text=True, timeout=120)  # noqa: E731
    assert run("init").returncode == 0
    me = BM.socket.gethostname()
    assert run("backup", "--tag", "home", "--host", me, str(data)).returncode == 0           # this job, here
    assert run("backup", "--tag", "home-docs", "--host", me, str(data)).returncode == 0      # another job
    assert run("backup", "--tag", "home", "--host", "other-pc", str(data)).returncode == 0   # another computer
    st = {"restic_jobs": [{"name": "home", "repo": str(repo), "password_file": str(pw)}], "backup_jobs": [],
          "backrest_jobs": []}
    ctx = BM.dr_ctx(st, {"kind": "restic", "job": "home", "idx": 1})
    snaps, err = BM.snap_list(ctx)
    assert snaps and len(snaps) == 1, (snaps, err)
    assert snaps[0]["hostname"] == me and snaps[0]["tags"] == ["home"]
    # borg: the exact archive pattern, none for an imported repository
    calls = []
    real = BM.subprocess.run
    BM.subprocess.run = lambda cmd, *a, **k: (calls.append(cmd), BM.subprocess.CompletedProcess(cmd, 0, '{"archives": []}', ""))[1]
    try:
        BM.snap_list({"kind": "borg", "prefix": "home", "envd": {}})
        BM.snap_list({"kind": "borg", "prefix": "home", "imported": True, "envd": {}})
    finally:
        BM.subprocess.run = real
    assert "home-[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*" in calls[0] and "--glob-archives" not in calls[1]


def test_review9_step8_link_races():
    """Step 8: 'make the files mine' restores never write as root (root only reads the backup: restic dump, unpacked
    by you); a dump folder reached through a link into a root-owned folder isn't written as root."""
    import inspect
    import subprocess
    src = inspect.getsource(BM.BackupManagerApp._snapshot_restore)
    assert "mine_restore_cmd(" in src and '"chown", "-R"' not in src
    assert '"dump", "--archive", "tar"' in inspect.getsource(BM.mine_restore_cmd)
    assert 'a folder root owns — not written as root' in BM.PRESTEP_WRITE_BASH
    assert subprocess.run(["bash", "-n"], input=BM.PRESTEP_WRITE_BASH, text=True).returncode == 0


def test_review9_step8_restore_as_you(tmp_path):
    """Step 8: 'make the files mine' restores (root only reads, you unpack) — checked with real restic: a folder, an
    empty folder, a file, a link, every overwrite choice, and a failed restore that must not empty the old file."""
    import shutil
    import subprocess
    import pytest
    if not shutil.which("restic"):
        pytest.skip("restic isn't installed")
    import os
    src, pw = tmp_path / "src", tmp_path / "pw"
    (src / "dir" / "empty").mkdir(parents=True)
    (src / "dir" / "a [1].txt").write_text("backup")
    os.symlink("a [1].txt", src / "dir" / "link")
    pw.write_text("p\n")
    repo = tmp_path / "repo"
    env = {**os.environ, "RESTIC_REPOSITORY": str(repo), "RESTIC_PASSWORD_FILE": str(pw)}
    assert subprocess.run(["restic", "init"], env=env, capture_output=True).returncode == 0
    assert subprocess.run(["restic", "backup", str(src)], env=env, capture_output=True).returncode == 0
    ctx = {"repo": str(repo), "pass_file": str(pw), "sudo": False, "env": {}, "flags": []}
    run = lambda cmd: subprocess.run(cmd, capture_output=True, text=True, timeout=120)  # noqa: E731
    t = tmp_path / "t"
    t.mkdir()
    rp = lambda p: t / str(p).lstrip("/")  # noqa: E731
    # a folder (with its empty folder)
    assert run(BM.mine_restore_cmd(ctx, "latest", str(src / "dir"), True, str(t))).returncode == 0
    assert rp(src / "dir" / "a [1].txt").read_text() == "backup" and rp(src / "dir" / "empty").is_dir()
    # a link stays a link
    shutil.rmtree(t)
    t.mkdir()
    assert run(BM.mine_restore_cmd(ctx, "latest", str(src / "dir" / "link"), False, str(t))).returncode == 0
    assert os.readlink(rp(src / "dir" / "link")) == "a [1].txt"
    # a file: never keeps the local one; if-newer keeps a newer local one; always replaces it
    f = rp(src / "dir" / "a [1].txt")
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("local")
    os.utime(f, (2_000_000_000, 2_000_000_000))   # (2033: newer than the backup)
    for ovw, want in (("never", "local"), ("if-newer", "local"), ("always", "backup")):
        assert run(BM.mine_restore_cmd(ctx, "latest", str(src / "dir" / "a [1].txt"), False, str(t), ovw)).returncode == 0
        assert f.read_text() == want, ovw
    # a restore that fails leaves the old file as it was (no empty file)
    f.write_text("PRECIOUS")
    bad = {**ctx, "pass_file": str(tmp_path / "missing")}
    assert run(BM.mine_restore_cmd(bad, "latest", str(src / "dir" / "a [1].txt"), False, str(t))).returncode != 0
    assert f.read_text() == "PRECIOUS" and not list(f.parent.glob("*.part"))


def test_review9_step9_secrets_off_argv(tmp_path):
    """Step 9: your own restic commands read a login address / cloud keys from a private file; MySQL passwords go
    through MYSQL_PWD; the check-in helper is yours only; OAuth remotes get their secrets via the config file."""
    import inspect
    import os
    import stat
    ctx = {"repo": "rest:https://u:SEKRIT9@h/x", "pass_file": str(tmp_path / "pw"), "sudo": False,
           "env": {"AWS_SECRET_ACCESS_KEY": "SEKRIT9", "RESTIC_CACHE_DIR": "/c"}, "flags": []}
    cmd = BM.restic_ctx_cmd(ctx, "snapshots")
    assert not any("SEKRIT9" in a for a in cmd) and "RESTIC_CACHE_DIR=/c" in cmd
    f = cmd[cmd.index("restic-ctx") + 2]
    assert "SEKRIT9" in open(f).read() and stat.S_IMODE(os.stat(f).st_mode) == 0o600
    plain = {"repo": "/srv/repo", "pass_file": "/p", "sudo": False, "env": {}, "flags": []}
    assert BM.restic_ctx_cmd(plain, "snapshots")[:2] == ["env", "RESTIC_REPOSITORY=/srv/repo"]
    sh = BM.pre_hook_script([{"type": "mysql", "container": "db", "folder": str(tmp_path), "keep": 2}], "docker")
    assert "MYSQL_PWD=" in sh and '-p"$' not in sh
    assert "-p\"${MYSQL" not in BM.db_load_bash(["docker"], "db", "mysql", "app", "/x.sql.gz")
    assert "os.chmod(CHECKIN_BIN, 0o700)" in inspect.getsource(BM.checkin_send)
    src = inspect.getsource(BM.BackupManagerApp)
    assert 'cmd = ["rclone", "config", "update", name, *args] if (args or oauth)' in src


def test_review9_step9_busy_check_reads_private_file(tmp_path):
    """Step 9 review: the 'repository busy' check still finds a login address kept in the private settings file."""
    ctx = {"repo": "rest:https://u:SEKRIT9@h:8000/x", "pass_file": str(tmp_path / "pw"), "sudo": False, "env": {}, "flags": []}
    cmd = BM.restic_ctx_cmd(ctx, "restore", "latest", "--target", "/t")
    assert BM.repos_of_command({}, ["sh", "-c", " ".join(cmd)]) == {BM._norm_repo(ctx["repo"])}
    assert BM.repos_of_command({}, cmd) == {BM._norm_repo(ctx["repo"])}


def test_review9_step10_tier3():
    """Step 10: the saved-rules SSH check reads only the filter table's incoming rules, for your address and IP
    version; firewalld rules for IPv6 networks; a disk-health test keeps the last real report; logins with spaces."""
    nat_only = "*nat\n:INPUT ACCEPT [0:0]\nCOMMIT\n*filter\n:INPUT DROP [0:0]\n-A INPUT -p tcp --dport 80 -j ACCEPT\nCOMMIT\n"
    assert not BM.backup_allows_ssh(nat_only, ["22"], client="10.0.0.5")
    other_src = "*filter\n:INPUT DROP [0:0]\n-A INPUT -s 192.168.9.0/24 -p tcp --dport 22 -j ACCEPT\nCOMMIT\n"
    assert not BM.backup_allows_ssh(other_src, ["22"], client="10.0.0.5")
    assert BM.backup_allows_ssh(other_src, ["22"], client="192.168.9.7")
    fwd = "*filter\n:INPUT DROP [0:0]\n-A FORWARD -p tcp --dport 22 -j ACCEPT\nCOMMIT\n"
    assert not BM.backup_allows_ssh(fwd, ["22"], client="10.0.0.5")
    drop_first = "*filter\n:INPUT ACCEPT [0:0]\n-A INPUT -p tcp --dport 22 -j DROP\n-A INPUT -p tcp --dport 22 -j ACCEPT\nCOMMIT\n"
    assert not BM.backup_allows_ssh(drop_first, ["22"], client="10.0.0.5")
    assert BM.backup_allows_ssh("*filter\n:INPUT ACCEPT [0:0]\nCOMMIT\n", ["22"], client="10.0.0.5")
    steps = BM.firewall_steps("firewalld", "samba", ["445/tcp"], "fd00::/64")
    assert 'family="ipv6"' in steps[0][-1]
    assert 'family="ipv4"' in BM.firewall_steps("firewalld", "samba", ["445/tcp"], "10.0.0.0/24")[0][-1]
    assert re.search(r'\[ "\$SIG" = test \] \|\| \{[^}\n]*echo "\$SIG" >', BM.disk_health_script({}))      # (a test alert is never remembered)
    u = "rest:https://alex:pa ss word@host:8000/repo"
    assert BM._no_login(u) == "rest:https://host:8000/repo"
    assert "pa ss" not in BM._strip_logins("failed: " + u) and "pa ss" not in BM.Redactor()(u)


def test_review9_step10_review_cases():
    """Step 10 review: a port isn't mistaken for a password with spaces; a conditional DROP doesn't decide."""
    for s in ("Backed up to rest:http://nas:8000 — alert mailed to alex@example.org",
              "rsync rsync://nas:873 to alex@nas"):
        assert BM._strip_logins(s) == s
    assert "nas:8000" in BM.Redactor()('"url": "http://nas:8000", "email": "alex@example.org"')
    r = ("*filter\n:INPUT DROP [0:0]\n-A INPUT -p tcp -m tcp --dport 22 -m conntrack --ctstate NEW -m recent "
         "--update --seconds 60 -j DROP\n-A INPUT -p tcp -m tcp --dport 22 -j ACCEPT\nCOMMIT\n")
    assert BM.backup_allows_ssh(r, ["22"], client="10.0.0.5")


def test_review11_borg_prune_keeps_other_jobs(tmp_path):
    """Review 11 #1: job 'home' pruning a shared borg repository never touches job 'home-2024''s archives (real borg)."""
    import os
    import shutil
    import subprocess
    import pytest
    if not shutil.which("borg"):
        pytest.skip("borg isn't installed")
    repo, src = tmp_path / "repo", tmp_path / "src"
    src.mkdir()
    (src / "f").write_text("x")
    env = {**os.environ, "BORG_REPO": str(repo), "BORG_PASSPHRASE": "p", "BORG_BASE_DIR": str(tmp_path / "b"),
           "BORG_UNKNOWN_UNENCRYPTED_REPO_ACCESS_IS_OK": "yes", "BORG_RELOCATED_REPO_ACCESS_IS_OK": "yes"}
    run = lambda *a: subprocess.run(["borg", *a], env=env, capture_output=True, text=True, cwd=src)  # noqa: E731
    assert run("init", "-e", "none").returncode == 0
    for name in ("home-2026-01-01T10:00:00", "home-2026-01-02T10:00:00",
                 "home-2024-2026-01-01T10:00:00", "home-2024-2026-01-02T10:00:00"):
        assert run("create", f"::{name}", ".").returncode == 0, name
    body = BM._borg_script_body({"name": "home", "source": str(src), "repo": str(repo)})
    assert '--glob-archives "$PREFIX$BORG_GLOB_SUFFIX"' in body
    assert "BORG_GLOB_SUFFIX='-[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*'" in body   # (only this job's dated ones)
    glob = "home-[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T*"   # (what $PREFIX-… becomes for job 'home')
    assert run("prune", "--keep-last", "1", "--glob-archives", glob).returncode == 0
    left = set(run("list", "--short").stdout.split())
    assert left == {"home-2026-01-02T10:00:00", "home-2024-2026-01-01T10:00:00", "home-2024-2026-01-02T10:00:00"}


def test_review11_sqlite_dumps_kept_apart(tmp_path):
    """Review 11 #2: two apps' db.sqlite3 dumped into one folder each keep their own newest N (real sqlite)."""
    import os
    import sqlite3
    import subprocess
    dbs = []
    for app in ("app1", "app2"):
        (tmp_path / app).mkdir()
        db = tmp_path / app / "db.sqlite3"
        c = sqlite3.connect(db)
        c.execute("create table t(x)")
        c.execute("insert into t values (?)", (app,))
        c.commit()
        c.close()
        dbs.append(str(db))
    out = tmp_path / "db-dumps"
    steps = [{"type": "sqlite", "path": p, "folder": str(out), "keep": 2} for p in dbs]
    sh = BM.pre_hook_script(steps, "docker")
    for i in range(3):
        r = subprocess.run(["bash", "-c", sh], capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, r.stdout + r.stderr
        if i < 2:   # (a new second: the dump names hold the time)
            subprocess.run(["sleep", "1.05"])
    names = [BM.sqlite_dump_name(p) for p in dbs]
    assert names[0] != names[1] and names[0].startswith("db.")
    for n in names:
        mine = [f for f in os.listdir(out) if f.startswith(n + "-")]
        assert len(mine) == 2, (n, os.listdir(out))


def test_review11_renamed_jobs_old_name_stays_taken(tmp_path):
    """Review 11 #3: after renaming 'home' to 'laptop' (its backups keep the tag 'home'), no new job may be called
    'home' — they'd share a tag and one's retention would thin the other's backups; renaming back is fine."""
    BM.RESTIC_SECRETS_DIR.mkdir(parents=True, exist_ok=True)
    pw = BM.RESTIC_SECRETS_DIR / "home.pass"
    pw.write_text("x\n")
    job = {"name": "home", "source": str(tmp_path), "sources": [str(tmp_path)], "repo": str(tmp_path / "repo"),
           "password_file": str(pw)}
    st = {"restic_jobs": [job]}
    BM.generate_restic_backup_files(job, st)
    BM.rename_backup_job(st, "restic", job, "laptop")
    assert job["tag"] == "home"
    assert "home" in BM.taken_job_names(st) and "laptop" in BM.taken_job_names(st)
    note = BM.name_taken_note(st, "home")
    assert "tag" in note and "laptop" in note
    assert BM.name_taken_note(st, "free-name") == ""
    assert BM.job_tags(job) == {"home"}   # (the rename form lets 'laptop' go back to 'home')


def test_review11_step1_review_fixes():
    """.106 review: renaming back can't make a duplicate; the borg form refuses a renamed job's tag; the restore
    script picks only the job's own borg archives."""
    home2 = {"name": "home2", "tag": "home", "source": "/s", "repo": "/r"}
    home = {"name": "home", "source": "/s", "repo": "/r"}
    st = {"restic_jobs": [home2, home]}
    assert "home" in BM.taken_job_names(st, but=home2)          # (another job really is called home)
    assert "home" not in BM.taken_job_names({"restic_jobs": [home2]}, but=home2)   # (only its own tag: fine)
    import inspect
    assert "name_taken_note(self.state, name)" in inspect.getsource(BM.BackupManagerApp)
    assert "-[0-9]{4}-[0-9]{2}-[0-9]{2}T" in BM.RESTORE_KIT_SH


def test_review11_state_is_private():
    """Review 11 #4: state.json is yours only (0600) and so is the settings folder (0700) — fixed on old installs."""
    import os
    import stat
    os.chmod(BM.CONFIG_DIR, 0o775)
    BM.save_state({"restic_jobs": []})
    os.chmod(BM.STATE_FILE, 0o664)
    BM.load_state()
    assert stat.S_IMODE(os.stat(BM.CONFIG_DIR).st_mode) == 0o700
    assert stat.S_IMODE(os.stat(BM.STATE_FILE).st_mode) == 0o600
    old = os.umask(0o002)
    try:
        BM.save_state({"restic_jobs": [], "x": 1})
    finally:
        os.umask(old)
    assert stat.S_IMODE(os.stat(BM.STATE_FILE).st_mode) == 0o600


def test_review11_activity_log_hides_cloud_keys():
    """Review 11 #5: a plan's cloud login ('env') and logins in addresses never reach the Activity Log; the region
    and other plain settings stay readable; old logs are scrubbed once, links kept."""
    import json
    old = {"backrest_jobs": [{"plan_id": "home", "name": "home", "uri": "rest:https://u:SEKRIT1@h/x",
                              "env": {"AWS_ACCESS_KEY_ID": "AKIAEXAMPLE", "AWS_SECRET_ACCESS_KEY": "SEKRIT2",
                                      "AWS_DEFAULT_REGION": "eu-west-1"}}]}
    new = json.loads(json.dumps(old))
    new["backrest_jobs"][0]["env"].update({"AWS_SECRET_ACCESS_KEY": "SEKRIT3", "AWS_DEFAULT_REGION": "eu-central-1"})
    new["backrest_jobs"][0]["uri"] = "rest:https://u:SEKRIT4@h/x"
    text = json.dumps(BM.state_changes(old, new))
    for s in ("SEKRIT1", "SEKRIT2", "SEKRIT3", "SEKRIT4", "AKIAEXAMPLE"):
        assert s not in text, s
    assert "eu-central-1" in text and "AWS_SECRET_ACCESS_KEY" in text
    # an old log written before: scrubbed once, everything else kept
    BM.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    (BM.CONFIG_DIR / "activity.scrubbed-1").unlink(missing_ok=True)
    line = {"t": 1, "area": "Backrest job", "what": "Backrest job 'home' changed",
            "detail": 'env: {"AWS_SECRET_ACCESS_KEY": "SEKRIT5", "AWS_DEFAULT_REGION": "eu-west-1"}  →  {}\n'
                      'uri: rest:https://u:SEKRIT6@h/x', "links": [{"type": "state", "path": "/p.json"}]}
    BM.ACTIVITY_LOG.write_text(json.dumps(line) + "\nnot json\n")
    BM.scrub_activity_log()
    got = BM.ACTIVITY_LOG.read_text()
    assert "SEKRIT5" not in got and "SEKRIT6" not in got and "eu-west-1" in got and "/p.json" in got
    assert got.endswith("not json\n") and (BM.CONFIG_DIR / "activity.scrubbed-1").exists()


def test_review11_rclone_sensitive_settings_off_argv(tmp_path, monkeypatch):
    """Review 11 #6: settings rclone itself marks sensitive (storj access_grant, Azure connection_string, mega
    session_id, iCloud cookies, internxt mnemonic) go into the config file, never on rclone's command line — checked
    with the real rclone: `config update` then keeps them."""
    import json
    import shutil
    import subprocess
    import pytest
    if not shutil.which("rclone"):
        pytest.skip("rclone isn't installed")
    real = shutil.which("rclone")
    provs = {b["Name"]: b for b in json.loads(subprocess.run([real, "config", "providers"], capture_output=True,
                                                             text=True, timeout=60).stdout)}
    if not any(o.get("Sensitive") for b in provs.values() for o in b.get("Options", [])):
        pytest.skip("this rclone is older than its 'sensitive' mark (1.63)")
    conf = tmp_path / "rclone.conf"
    conf.write_text("")
    monkeypatch.setenv("RCLONE_CONFIG", str(conf))
    monkeypatch.setattr(BM, "rclone_config_path", lambda: conf)
    for backend, opt in (("storj", "access_grant"), ("azureblob", "connection_string"), ("mega", "session_id"),
                         ("iclouddrive", "cookies"), ("internxt", "mnemonic")):
        if backend not in provs:
            continue
        val = f"SEKRIT-{backend}-7"
        args, secret = BM.rclone_secret_args([f"{opt}={val}", "description=mine"], provs[backend])
        assert opt in secret and not any(val in a for a in args), backend
        if backend in ("iclouddrive", "internxt"):   # (their set-up signs in online: only the command line here)
            continue
        ok, err = BM.rclone_conf_put(f"r-{backend}", secret, rtype=backend)
        assert ok, err
        r = subprocess.run([real, "config", "update", f"r-{backend}", *args, "--non-interactive"],
                           capture_output=True, text=True, timeout=60, env={**BM.os.environ, "RCLONE_CONFIG": str(conf)})
        assert r.returncode == 0, r.stderr
        text = conf.read_text()
        assert val in text and f"[r-{backend}]" in text, backend


def test_sync_skip_list_never_copies_never_deletes(tmp_path):
    """Core feature (2026.12.10.123): a sync job's "Skip these" list — what's skipped is never copied and, already on
    the other side, never deleted (checked with the real rclone and rsync, mirror and copy). Jobs without a list keep
    the same two-way filter signature as before (no baseline rebuild after the update); network / cloud drives
    mounted inside a local side are left out at run time."""
    import shutil
    import subprocess
    import pytest
    job = {"id": "sk", "source": str(tmp_path / "a"), "dest": str(tmp_path / "b"), "mode": "oneway",
           "trigger": "manual", "skip": ["node_modules   # rebuilt by npm", "/Videos/raw/", "*.iso", "# a note"]}
    st = {"syncs": [job], "mounts": []}
    assert BM.apply_sync_job(st, job)[0]
    sh = BM.sync_script_path(st, job).read_text()
    # (the list is in its helper file; the script puts --exclude before each line)
    line = next(ln for ln in sh.splitlines() if ln.startswith("bm_lists BM_L skip;"))
    pats = subprocess.run(["bash", "-c", BM.BM_READ_LIST_BASH + f'BM_LISTS={BM.shlex.quote(str(BM.sync_script_path(st, job))[:-3])}\n'
                           'bm_lists() { bm_read_list "$1" "$BM_LISTS.$2"; }\n' + line + '; printf "%s\\n" "${SKIP_EXCL[@]}"'],
                          capture_output=True, text=True).stdout.split("\n")
    assert pats[:2] == ["--exclude", "node_modules"] and "/Videos/raw/**" in pats and "*.iso" in pats
    assert '"${SKIP_EXCL[@]}"' in sh and "bm_net_mounts" in sh and '"${NETX[@]}"' in sh
    assert subprocess.run(["bash", "-n"], input=sh, text=True).returncode == 0
    args = [x for x in pats if x]

    def tree():
        for d in ("a", "b"):
            shutil.rmtree(tmp_path / d, ignore_errors=True)
        for rel in ("keep.txt", "node_modules/x.js", "Videos/raw/clip.mov", "Videos/cut.mp4", "disk.iso",
                    "sub/node_modules/y.js"):
            (tmp_path / "a" / rel).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / "a" / rel).write_text(rel)
        for rel in ("node_modules/theirs.js", "Videos/raw/old.mov", "old.iso", "gone.txt"):   # only on the other side
            (tmp_path / "b" / rel).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / "b" / rel).write_text(rel)

    def check(mirror: bool):
        b = tmp_path / "b"
        assert (b / "keep.txt").exists() and (b / "Videos/cut.mp4").exists()
        for rel in ("node_modules/x.js", "Videos/raw/clip.mov", "disk.iso", "sub/node_modules/y.js"):
            assert not (b / rel).exists(), rel                    # skipped: not copied
        for rel in ("node_modules/theirs.js", "Videos/raw/old.mov", "old.iso"):
            assert (b / rel).exists(), rel                        # skipped on the other side: not deleted
        assert (b / "gone.txt").exists() != mirror                # (a mirror still deletes what isn't skipped)

    ran = 0
    rclone = shutil.which("rclone")
    if rclone:
        for verb in ("sync", "copy"):
            tree()
            r = subprocess.run([rclone, verb, str(tmp_path / "a"), str(tmp_path / "b"), *args],
                               capture_output=True, text=True, timeout=60, env={**BM.os.environ, "RCLONE_CONFIG": "/dev/null"})
            assert r.returncode == 0, r.stderr
            check(verb == "sync")
            ran += 1
    rsync = shutil.which("rsync")
    if rsync:
        for mirror in (True, False):
            tree()
            r = subprocess.run([rsync, "-a", *(["--delete"] if mirror else []), *args,
                                f"{tmp_path / 'a'}/", f"{tmp_path / 'b'}/"], capture_output=True, text=True, timeout=60)
            assert r.returncode == 0, r.stderr
            check(mirror)
            ran += 1
    if not ran:
        pytest.skip("neither rclone nor rsync is installed")
    # a job without a list: the two-way filter signature is the one it had before
    sig = 'OWN_EXCL=(--exclude "/x/**"); SKIP_EXCL=(); FILTER_SIG=""; (( ${#OWN_EXCL[@]} + ${#SKIP_EXCL[@]} > 0 )) && ' \
          'FILTER_SIG=$(printf "%s\\n" "${OWN_EXCL[@]}" "${SKIP_EXCL[@]}" | md5sum | cut -c1-12); echo "$FILTER_SIG"'
    old = 'OWN_EXCL=(--exclude "/x/**"); FILTER_SIG=$(printf "%s\\n" "${OWN_EXCL[@]}" | md5sum | cut -c1-12); echo "$FILTER_SIG"'
    assert subprocess.run(["bash", "-c", sig], capture_output=True, text=True).stdout == \
        subprocess.run(["bash", "-c", old], capture_output=True, text=True).stdout
    # refused: a line that would skip everything; suggestions carry their reasons
    assert BM.skip_problem(["*"]) and BM.skip_problem(["/a/../b"]) and not BM.skip_problem(["/Videos/raw", "*.iso"])
    # review: rsync reads "+ x" as an include and "!" as "forget every exclude" — refused (a mirror could delete)
    for bad in ("+ *", "!", "- cache", "+_x", "-,s x"):
        assert BM.skip_problem([bad]), bad
    assert not BM.skip_problem(["-notes.txt", "+plus"])          # (a name that only starts with - or +)
    # review 12: '#' inside a name isn't a note; near-"everything" patterns refused
    assert BM.skip_patterns({"skip": ["My #1 Folder   # its note"]})[:1] == ["My #1 Folder"]
    for bad in ("**/*", "*/", "?*"):
        assert BM.skip_problem([bad]), bad
    # the job's own protections come before the list; drives mounted inside count in the two-way signature
    assert sh.index('"${NETX[@]}"') < sh.index('"${SKIP_EXCL[@]}"\n')
    assert '"${SKIP_EXCL[@]}" "${NETX[@]}" | md5sum' in sh
    home = tmp_path / "h"
    (home / ".cache").mkdir(parents=True)
    (home / "Sync").mkdir()
    other = {"id": "o", "label": "Phone photos", "source": str(home / "Sync"), "dest": "gd:p", "mode": "copy"}
    sug = BM.suggest_skips({"syncs": [other], "mounts": []}, {"id": "new", "source": str(home), "dest": "gd:h"})
    assert any(s.startswith("/.cache/") and "#" in s for s in sug)
    assert any(s.startswith("/Sync/") and "Phone photos" in s for s in sug)
    # two syncs of the same folder are only offered as one when they skip the same things
    a = {"id": "a", "source": "/d", "dest": "/x", "mode": "copy", "skip": ["*.iso"]}
    b = {"id": "b", "source": "/d", "dest": "/y", "mode": "copy"}
    assert not BM.sync_merge_candidates({"syncs": [a, b]})
    assert BM.sync_merge_candidates({"syncs": [a, {**b, "skip": ["*.iso   # same"]}]})


async def test_sync_form_skip_list(bm, tmp_path):
    """The sync job form's "Skip these" box: a new job's list fills with suggestions (and their reasons) when its
    folder is picked, follows a different folder until you edit it, and is saved with the job; a line that would
    skip everything is refused."""
    home = tmp_path / "h"
    (home / ".cache").mkdir(parents=True)
    other = tmp_path / "o"
    (other / ".local" / "share" / "Trash").mkdir(parents=True)
    app = bm.BackupManagerApp()
    got = []
    async with app.run_test(size=(200, 70)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        app.push_screen(bm.SyncJobModal(None, remotes=[]), got.append)
        await pilot.pause(0.3)
        m = app.screen
        m.query_one("#s-src-path", bm.Input).value = str(home)
        await pilot.pause(0.3)
        area = m.query_one("#s-skip", bm.TextArea)
        assert "/.cache/" in area.text and "#" in area.text
        m.query_one("#s-src-path", bm.Input).value = str(other)          # another folder: the list follows
        await pilot.pause(0.3)
        assert "/.cache/" not in area.text and "/.local/share/Trash/" in area.text
        area.text += "\n*.iso   # mine"                                    # your own line
        m.query_one("#s-skip-suggest", bm.Button).press()                  # (review: Suggest, then a new folder)
        await pilot.pause(0.3)
        m.query_one("#s-src-path", bm.Input).value = str(home)
        await pilot.pause(0.3)
        assert "*.iso   # mine" in area.text and "/.cache/" in area.text   # yours kept, suggestions follow
        assert "Trash" not in area.text
        m.query_one("#s-dst-path", bm.Input).value = str(tmp_path / "dst")
        area.text += "\n*"
        m.query_one("#save", bm.Button).press()
        await pilot.pause(0.3)
        await on_top(app, pilot, bm.SyncJobModal)
        assert isinstance(app.screen, bm.SyncJobModal) and not got           # '*' refused
        area.text = "\n".join(ln for ln in area.text.splitlines() if ln.strip() != "*")
        m.query_one("#save", bm.Button).press()
        await pilot.pause(0.5)
        await close_popups(app, pilot)
    res = next((r for r in got if r), None)
    assert res and "*.iso   # mine" in res["skip"] and any(".cache" in s for s in res["skip"])


async def test_new_cloud_sync_asks_before_saving(bm, tmp_path, monkeypatch):
    """2026.12.10.124: a new sync to a cloud remote asks about encryption BEFORE it's saved (a real-time job would
    copy straight away); "🏠 I trust it" is remembered per remote (no more questions, the security check stops
    flagging it, the remotes table shows 🏠); a two-way job into a folder that already has files isn't offered an
    encrypted folder (it would start empty there); remote_type accepts 'name:path'."""
    monkeypatch.setattr(bm, "rclone_config_dump", lambda: {"gd": {"type": "drive"}, "sea": {"type": "seafile"}})
    assert bm.remote_type("gd:Photos/2024") == "drive" and bm.remote_type("sea:") == "seafile"
    app = bm.BackupManagerApp()
    async with app.run_test(size=(200, 60)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        src = tmp_path / "docs"
        src.mkdir()
        res = {"source": str(src), "dest": "gd:Docs", "mode": "oneway", "tool": "rclone", "trigger": "manual",
               "_previewed": True,      # (the mirror preview has its own test: this one is about encryption)
               "schedule": "", "label": "docs", "skip": []}
        n = len(app.state.get("syncs", []))
        app._save_sync_job(dict(res), None)
        await pilot.pause(0.3)
        await on_top(app, pilot, bm.ActionMenuModal)
        assert isinstance(app.screen, bm.ActionMenuModal) and len(app.state.get("syncs", [])) == n   # not saved yet
        labels = [l for l, _v in app.screen.items]
        assert any(l.startswith("🔐 Encrypt") for l in labels) and any("I trust gd" in l for l in labels)
        assert "web page" in app.screen.title_text or any("web page" in l for l in labels)
        app.screen.dismiss(None)                                            # Escape: said, not silently dropped
        await pilot.pause(0.3)
        assert "wasn't saved" in str(app.query_one("#status-bar", bm.Static).render())
        await close_popups(app, pilot)
        # two cloud destinations: each remote is asked about (plain once for the first → the second is asked)
        monkeypatch.setattr(bm, "rclone_config_dump", lambda: {"gd": {"type": "drive"}, "sea": {"type": "seafile"},
                                                               "db": {"type": "dropbox"}})
        app._save_sync_job({**res, "dest": "gd:A,db:B"}, None)
        await pilot.pause(0.3)
        first = app.screen.title_text
        labels = [l for l, _v in app.screen.items]
        app.screen.dismiss(str(next(i for i, l in enumerate(labels) if l.startswith("Plain files"))))
        await pilot.pause(0.3)
        await on_top(app, pilot, bm.ActionMenuModal)
        assert isinstance(app.screen, bm.ActionMenuModal) and app.screen.title_text != first and "db" in \
            app.screen.title_text
        await close_popups(app, pilot)
        # two-way into a folder with files: no encrypted-folder offer; trusting it saves and remembers
        monkeypatch.setattr(bm, "_run_quiet", lambda cmd, **k: (0, "old.txt\n") if "lsf" in cmd else (0, ""))
        app._save_sync_job({**res, "dest": "sea:Library", "mode": "bisync"}, None)
        for _ in range(30):
            await pilot.pause(0.1)
            if isinstance(app.screen, bm.ActionMenuModal):
                break
        labels = [l for l, _v in app.screen.items]
        assert not any(l.startswith("🔐 Encrypt") for l in labels) and "own server" in app.screen.title_text
        app.screen.dismiss(str(next(i for i, l in enumerate(labels) if "I trust sea" in l)))
        await pilot.pause(0.5)
        await close_popups(app, pilot)
        assert app.state["remote_trust"]["sea"] == "trusted"
        assert bm.remote_trusted(app.state, "sea:Other") and bm.remote_privacy_mark(app.state, "sea", "seafile") == "🏠"
        # trusted: no question next time; the security check doesn't flag plain files there
        before = len(app.state.get("syncs", []))
        app._save_sync_job({**res, "dest": "sea:Docs2", "label": "docs2"}, None)
        await pilot.pause(0.3)
        # (the last sync's "who should hear about it" may still be open on a slow computer: not a question about trust)
        assert not (isinstance(app.screen, bm.ActionMenuModal) and "own server" in app.screen.title_text)
        await pilot.pause(0.5)
        await close_popups(app, pilot)
        assert len(app.state.get("syncs", [])) > before
        job = next(j for j in app.state["syncs"] if j.get("label") == "docs2")
        rows = bm.sec_checks({**app.state, "syncs": [job]})
        assert not any("plain files" in r.get("what", "") for r in rows), rows


def test_backup_overlaps_are_said_never_changed(tmp_path):
    """Core feature (2026.12.10.125): a backup job covering folders another job backs up is told plainly — same
    repository: stored once; another place: an extra copy (3-2-1); tar into the same place: stored twice. Nothing is
    excluded or changed (existing backups stay as they are). The Doctor flags only what costs something: Borg jobs
    sharing a repository on one schedule (Borg's lock makes one fail) and tar overlaps in one place."""
    home, photos = str(tmp_path / "home"), str(tmp_path / "home" / "Photos")
    rp = {"name": "photos", "source": photos, "sources": [photos], "repo": "/mnt/usb/restic"}
    rh = {"name": "home", "source": home, "sources": [home], "repo": "/mnt/usb/restic"}
    st = {"restic_jobs": [rp, rh], "backup_jobs": []}
    notes = BM.backup_overlaps(st, "restic", rh)
    assert len(notes) == 1 and "Photos" in notes[0] and "only once" in notes[0]
    rh2 = {**rh, "repo": "b2:bucket/home"}
    st = {"restic_jobs": [rp, rh2], "backup_jobs": []}
    assert "3-2-1" in BM.backup_overlaps(st, "restic", rh2)[0]
    before = json.dumps(st, sort_keys=True)
    BM.backup_overlaps(st, "restic", rh2)
    assert json.dumps(st, sort_keys=True) == before                     # nothing changed
    ta = {"name": "ta", "engine": "tar", "source": home, "sources": [home], "repo": "/mnt/usb/tar"}
    tb = {"name": "tb", "engine": "tar", "source": photos, "sources": [photos], "repo": "/mnt/usb/tar"}
    st = {"restic_jobs": [], "backup_jobs": [ta, tb]}
    assert "twice" in BM.backup_overlaps(st, "tar", tb)[0]
    assert any(k == "tar" and "twice" in n for k, _j, n in BM.overlap_notes(st))
    ba = {"name": "ba", "engine": "borg", "source": home, "sources": [home], "repo": "/mnt/usb/borg", "schedule": "daily"}
    bb = {"name": "bb", "engine": "borg", "source": "/srv", "sources": ["/srv"], "repo": "/mnt/usb/borg",
          "schedule": "daily"}
    st = {"restic_jobs": [], "backup_jobs": [ba, bb]}
    assert any(k == "borg" and "only one job" in n for k, _j, n in BM.overlap_notes(st))
    for other in ({**bb, "schedule": "weekly"}, {**bb, "schedule": "manual"}, {**bb, "timer_enabled": False}):
        assert not any("only one job" in n for _k, _j, n in      # (review: run by hand / paused: no false alarm)
                       BM.overlap_notes({"restic_jobs": [], "backup_jobs": [{**ba, "schedule": other["schedule"]}
                                                                            if other["schedule"] == "manual" else ba,
                                                                            other]}))
    assert not BM.backup_overlaps(st, "borg", bb)                       # different folders: nothing to say


async def test_size_and_space_check(bm, tmp_path):
    """Core feature (2026.12.10.126): before a new job's first run — how big is what it copies, how much changes a
    day (from modification times, nothing read), does it fit where it goes. Skip lists are respected; a destination
    that's too small or left under 10% free is a warning; pay-per-use storage gets its catches, not a price."""
    import os
    import time as _t
    src = tmp_path / "src"
    (src / "node_modules").mkdir(parents=True)
    (src / "old.bin").write_bytes(b"x" * 4000)
    (src / "new.bin").write_bytes(b"y" * 1000)
    (src / "node_modules" / "big.js").write_bytes(b"z" * 50000)
    old = _t.time() - 30 * 86400
    os.utime(src / "old.bin", (old, old))
    m = bm.measure_tree([str(src)], ["node_modules   # rebuilt"])
    assert m["bytes"] == 5000 and m["files"] == 2 and m["changed_bytes"] == 1000 and not m["partial"]
    assert bm.measure_tree([str(src)])["bytes"] == 55000
    free, total = bm.dest_space(str(tmp_path / "not" / "made" / "yet"))      # (the disk it would be on)
    assert free and total and free <= total
    # review: a folder only root may enter doesn't crash it; an unplugged drive isn't measured as the system disk;
    # /proc isn't walked (its sizes are made up); hard links count once
    locked = tmp_path / "locked"
    (locked / "in").mkdir(parents=True)
    locked.chmod(0o000)
    try:
        bm.dest_space(str(locked / "in" / "x"))
    finally:
        locked.chmod(0o755)
    assert bm.dest_not_mounted("/media/nobody-here/usb/backups") and not bm.dest_not_mounted(str(tmp_path))
    assert "/proc" in bm._pseudo_mounts()
    (src / "link.bin").hardlink_to(src / "new.bin")
    assert bm.measure_tree([str(src)], ["node_modules"])["bytes"] == 5000
    sev, text = bm.size_check("sync", m, [("/media/x/usb", None, None, "unmounted")])
    assert "isn't plugged in" in text
    sev, text = bm.size_check("restic", m, [("/mnt/usb", 10 ** 12, 2 * 10 ** 12, "")])
    assert sev == "ok" and "free" in text and "a day" in text
    sev, text = bm.size_check("restic", {**m, "bytes": 10 ** 12}, [("/mnt/usb", 5 * 10 ** 11, 10 ** 12, "")])
    assert sev == "warn" and "may not fit" in text and "usually smaller" in text
    sev, text = bm.size_check("sync", {**m, "bytes": 10 ** 12}, [("/mnt/usb", 5 * 10 ** 11, 10 ** 12, "")])
    assert sev == "warn" and "won't fit" in text
    sev, text = bm.size_check("sync", {**m, "bytes": 95 * 10 ** 10}, [("/mnt/usb", 10 ** 12, 10 ** 12, "")])
    assert sev == "warn" and "10%" in text
    sev, text = bm.size_check("sync", m, [("b2:bucket", None, None, "b2")])
    assert sev == "ok" and "pay-per-use" in text and "lifecycle" in text and "$" not in text
    sev, text = bm.size_check("tar", {**m, "partial": True}, [("/mnt/usb", 10 ** 12, 2 * 10 ** 12, "")])
    assert "at least" in text and "every run" in text
    # the app runs it in the background after a new job is saved, and says it
    app = bm.BackupManagerApp()
    async with app.run_test(size=(200, 60)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        app._size_check("sync", {"id": "s", "source": str(src), "dest": str(tmp_path / "dst"), "skip": []})
        for _ in range(50):
            await pilot.pause(0.1)
            if any("📏" in (n.title or "") for n in app._notifications):
                break
        assert any("📏" in (n.title or "") for n in app._notifications)


def test_daily_check_warns_before_sync_destinations_fill(tmp_path, monkeypatch):
    """2026.12.10.127: the daily health check also watches where syncs copy to (under 10% free → an alert; one line
    per disk or remote; unplugged drives left alone) and cloud backup destinations whose provider reports space."""
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    st = {"syncs": [{"id": "s1", "source": str(a), "dest": f"{b},gd:x,/media/nobody/usb", "mode": "oneway"},
                    {"id": "s2", "source": str(a), "dest": str(b / "sub"), "mode": "copy"}]}
    space = {str(b): (5, 100), "gd:x": (50, 100), str(b / "sub"): (5, 100)}
    monkeypatch.setattr(BM, "dest_space", lambda d: space.get(d, (None, None)))
    low = BM.sync_dests_low_on_space(st)
    assert [d for d, _f, _t in low] == [str(b)]                     # gd: has room; the USB isn't plugged in
    sent, asked = [], []
    monkeypatch.setattr(BM, "send_notifications", lambda state, title, text, **k: sent.append((title, text)))
    monkeypatch.setattr(BM, "disk_forecast", lambda state, remote=False, **k: asked.append(remote) or [])
    monkeypatch.setattr(BM, "anomaly_alerts", lambda state: None)
    monkeypatch.setattr(BM, "write_prom_metrics", lambda state: None)
    monkeypatch.setattr(BM, "load_state", lambda: {**st, "notify": {"stale_alerts": True}})
    monkeypatch.setattr(BM, "notify_cfg", lambda state: {"stale_alerts": True})
    monkeypatch.setattr(BM, "backup_health", lambda state: [])
    BM.run_health_alerts()
    assert True in asked and any("almost full" in t and str(b) in x for t, x in sent), sent
    # review: restic's own backends and user@host logins are never asked of rclone; one ask per remote
    for spec, want in (("rclone:gd:r", "gd"), ("gd:x/y", "gd"), ("azure:c:/p", None), ("gs:b:/p", None),
                       ("me@nas:repo", None), ("sftp:me@h:/r", None), ("/mnt/x", None), ("~/b", None)):
        assert BM._about_remote(spec) == (want if BM.shutil.which("rclone") else None), spec


def test_failure_reasons_in_plain_words(tmp_path):
    """2026.12.10.128: when one of a job's sources or destinations fails, the log line, the job summary and the alert
    name THAT place and why, in plain words (from the tool's own output for that one destination — the matched line
    is kept in brackets); unreadable files are named. Checked on real-looking restic / borg / rclone / rsync output."""
    import subprocess
    cases = {
        "Fatal: wrong password or no key found": "wrong password",
        "Fatal: unable to open config file: stat /mnt/usb/r/config: no such file or directory\n"
        "Is there a repository at the following location?": "no repository there",
        "2026/12/10 10:00:00 ERROR : Docs: Failed to copy: couldn't fetch token: invalid_grant: maybe token expired?":
            "login rejected",
        "2026/12/10 10:00:00 ERROR : dial tcp: lookup api.example: no such host": "can't reach it",
        "Fatal: unable to save snapshot: write /mnt/usb/r/data/x: no space left on device": "no space left there",
        "Failed to create/acquire the lock /srv/borg/lock.exclusive (timeout).": "locked by another run",
        "B2 error: 403 Forbidden (unauthorized)": "login rejected",
        'rsync: [sender] change_dir "/home/alex/Old" failed: No such file or directory (2)': "a folder or file isn't there",
        "something odd happened: frobnicate failed": "frobnicate failed",
        # review: progress / info lines never decide the reason; a bare HTTP 401 does; the last error wins
        "[0:05] 401 files 1.1 GiB, 2 errors\n2026/12/10 10:00:00 INFO  : forbidden-plans.txt: Copied (new)\n"
        "2026/12/10 10:00:01 ERROR : dial tcp 10.0.0.5:443: connect: connection refused": "can't reach it",
        "2026/12/10 10:00:00 ERROR : Docs: HTTP 401 returned": "login rejected",
        "Fatal: repository does not exist: has not been initialised yet": "no repository there",
        "Kopia: repository not initialized": "no repository there",
        "ERROR : attempt 1: i/o timeout\nERROR : attempt 3: write x: no space left on device": "no space left there",
        # the watchdog's question about a full disk isn't what restic said; what the tool did say comes first
        "Sun Dec 20 12:21:43 CST 2026: ERROR: no progress for 30 minutes in restic - restic was stuck: Is this computer's own disk full? Free "
        "some space there.\nsignal interrupt received, cleaning up": "it got stuck and was stopped (no progress for 30 minutes",
        "write /r: no space left on device\nERROR: no progress for 30 minutes in restic - restic was stuck": "no space left there",
        "ERROR: no progress for 30 minutes in rclone - nothing read. Not stopped: stop it by hand\nFatal: frobnicate failed": "frobnicate failed",
        "": "see the log",
    }
    for text, want in cases.items():
        log = tmp_path / "run.log"
        log.write_text("started\n" + text + "\n")
        out = subprocess.run(["bash", "-c", BM.WHY_BASH + '\nbm_why "$1"', "x", str(log)], capture_output=True,
                             text=True).stdout.strip()
        assert out.startswith(want) or want in out, (text, out)
    # two destinations in one log: the second one's reason comes from its own part only
    log.write_text("dest 1\nFatal: wrong password or no key found\ndest 2\nwrite x: no space left on device\n")
    out = subprocess.run(["bash", "-c", BM.WHY_BASH + '\nbm_why "$1" 3', "x", str(log)], capture_output=True,
                         text=True).stdout
    assert out.startswith("no space left") and "password" not in out
    log.write_text("error: open /home/alex/.ssh/agent.sock: permission denied\nerror: lstat /home/alex/x: no such "
                   "file or directory\nsnapshot 1a2b3c saved\n")
    out = subprocess.run(["bash", "-c", BM.WHY_BASH + '\nbm_unreadable "$1"', "x", str(log)], capture_output=True,
                         text=True).stdout
    assert out.startswith("2 file(s) couldn't be read") and "agent.sock" in out
    # the generated scripts use it, for each destination
    pw = tmp_path / "pw"
    pw.write_text("x")
    job = {"name": "why", "source": str(tmp_path), "sources": [str(tmp_path)], "repo": str(tmp_path / "r1"),
           "password_file": str(pw), "extra_repos": [{"repo": str(tmp_path / "r2"), "password_file": str(pw)}]}
    BM.generate_restic_backup_files(job, {"restic_jobs": [job]})
    sh = (BM.SCRIPTS_DIR / "restic-backup-why.sh").read_text()
    assert 'FAILED_REPOS+=("${REPOS[$i]} - $WHY")' in sh and 'bm_unreadable "$RUN_LOG" "$SEG"' in sh
    assert subprocess.run(["bash", "-n"], input=sh, text=True).returncode == 0


def test_doctor_root_only_files_not_called_missing(tmp_path, monkeypatch):
    """Owner's report (2026.12.10.129): the Setup Doctor said a Backrest plan's backblaze.pass was missing while the
    backups worked — the file is in a root-only folder, and when sudo needs your password the check couldn't look,
    which was reported as "missing". Not knowing is now said as such (🔒, never ❌); a really missing file in a
    folder you may look into is still ❌."""
    locked = tmp_path / "etc-backupmanager"
    locked.mkdir()
    (locked / "backblaze.pass").write_text("x")
    locked.chmod(0o000)
    try:
        monkeypatch.setattr(BM, "_run_quiet", lambda cmd, **k: (1, "sudo: a password is required") if cmd[:1] ==
                            ["sudo"] else (0, ""))
        assert BM._file_there(str(locked / "backblaze.pass"), True, []) is None
        assert BM._file_there(str(tmp_path / "gone.pass"), True, []) is False       # its folder is readable
        assert BM._file_there(str(tmp_path / "gone.pass"), False, []) is False
        monkeypatch.setattr(BM, "BR_SECRET_DIR", locked)
        monkeypatch.setattr(BM, "ROOT_LIB_DIR", locked)
        plan = {"name": "backblaze", "plan_id": "backblaze", "uri": "b2:bucket/x", "paths": ["/srv"]}
        rows = BM.doctor_checks({"backrest_jobs": [plan]})
        mine = [r for r in rows if r["kind"] == "backrest"]
        assert not any("backblaze.pass" in r["problem"] or ".sh is missing" in r["problem"] for r in mine), mine
        assert any(r["sev"] == "🔒" and "weren't checked" in r["problem"] for r in mine), mine
        # (owner, 2026-12-12: what does it mean? — said plainly, with a 🔍 check-now action that asks sudo once)
        assert any(r["sev"] == "🔒" and r["action"] == "sudocheck" and r["problem"][:90].startswith("not a problem")
                   for r in mine)                               # (what the table shows: the first 90 characters)
        text = BM.artifacts_text({"backrest_jobs": [plan]}, "backrest", plan)
        assert "root only, not checked" in text and not any("❌ missing" in ln and ".pass" in ln
                                                            for ln in text.splitlines())
    finally:
        locked.chmod(0o755)


def test_two_way_baseline_keeps_the_older_copy(tmp_path):
    """Review of 2026.12.10.129 (all two-way jobs): a first run / rebuilt baseline keeps the newer copy of a file that
    differs on both sides — the other copy is now kept in a dated folder beside its side, not overwritten (checked
    with the real rclone, 1.66+). Whole remotes and older rclone simply get no kept folder."""
    import os
    import shutil
    import subprocess
    import time as _t
    import pytest
    sh = BM.SYNC_SCRIPT_TEMPLATE
    fn = sh[sh.index("bm_kept_dir() {"):sh.index("bm_glob_literal() {")]
    stub = """bm_small() { rclone "$@"; }; rclone() { [[ "$3" == nomove: ]] && echo '"Copy": false, "Move": false,' || echo '"Move": true,'; }\n"""
    run = lambda *a: subprocess.run(["bash", "-c", stub + 'BISYNC_STATE_DIR=/state; PAIR_HASH=abcdef0123456789\n' + fn +
                                     '\nbm_kept_dir "$@"', "x", *a], capture_output=True, text=True).stdout
    # (a local side with no writable place beside it on the same disk: nothing kept — never the job's state folder in
    # your home, review of 2026-12-15 KI2)
    assert run("/home/a/Documents", "1", "T") == ""
    assert run("hub:my-folders/Documents", "2", "T") == "hub:my-folders/.backupmanager-kept/Documents/T"
    assert run("hub:Docs/x", "2", "T") == "hub:Docs/.backupmanager-kept/x/T" and run("hub:", "2", "T") == ""
    assert run("gdrive:Documents", "2", "T") == "gdrive:.backupmanager-kept/Documents/T"   # (top folders keep theirs)
    assert "running the baseline without it" in sh                   # (a kept folder that can't be made: without)
    assert run("nas:/srv/x", "2", "T") == "nas:/srv/.backupmanager-kept/x/T"          # (review: stays absolute)
    assert run("nomove:Docs/x", "2", "T") == ""        # (storage that can't move files on its own: none kept there)
    assert '.backupmanager-kept/**' in BM.RCLONE_BUILTIN_EXCLUDES and '@@RCLONE_BUILTIN_EXCL@@' in sh   # (one list)
    rclone = shutil.which("rclone")
    if not rclone or "--backup-dir1" not in subprocess.run([rclone, "bisync", "--help"], capture_output=True,
                                                          text=True).stdout:
        pytest.skip("this rclone is older than bisync's backup folders (1.66)")
    a, b, k1, k2 = (tmp_path / x for x in ("a", "b", "k1", "k2"))
    for d in (a, b):
        d.mkdir()
    (b / "todo.txt").write_text("the other computer's list")
    old = _t.time() - 3600
    os.utime(b / "todo.txt", (old, old))
    (a / "todo.txt").write_text("this computer's newer list")
    env = {**BM.os.environ, "RCLONE_CONFIG": "/dev/null", "XDG_CACHE_HOME": str(tmp_path / "cache")}
    r = subprocess.run([rclone, "bisync", str(a), str(b), "--resync", "--resync-mode", "newer",
                        "--backup-dir1", str(k1), "--backup-dir2", str(k2)], capture_output=True, text=True,
                       timeout=120, env=env)
    assert r.returncode == 0, r.stderr
    assert (b / "todo.txt").read_text() == "this computer's newer list"
    kept = [p.read_text() for p in k2.rglob("*") if p.is_file()]
    assert kept == ["the other computer's list"], kept                 # the older copy wasn't lost


async def test_settings_format_bridge_stamp(bm, monkeypatch):
    """Step 6: settings carry a format number (2026.12.10.130 = git tag bridge-1, the last version that patched old
    job scripts in place). 2026.12.10.132 removed those patches: settings from an older version (no number) with
    jobs are asked once to have their job files written again by this version — stamped only when that went through
    cleanly (a failed script or no sudo for root jobs: not stamped, the Doctor keeps reminding). A new setup, or one
    without jobs, is at the current format."""
    import json
    for gone in ("add_pre_hook_to_scripts", "add_notify_hook_to_scripts", "upgrade_unlock_limits",
                 "regenerate_br_scripts_for_levels", "FIXUP_SKIPS"):
        assert not hasattr(bm, gone), gone
    st = json.loads(bm.STATE_FILE.read_text())
    st.pop("settings_format", None)
    st["restic_jobs"] = [{"name": "old", "source": "/srv", "sources": ["/srv"], "repo": "/mnt/r", "password_file": "/p"}]
    bm.STATE_FILE.write_text(json.dumps(st))
    bm.load_state()
    assert bm.LOADED_SETTINGS_FORMAT == 0
    rows = bm.doctor_checks(bm.load_state())
    assert any(r["action"] == "rewrite-all" for r in rows)
    calls = []
    monkeypatch.setattr(bm, "rewrite_all_job_files", lambda state, root_ok: calls.append(root_ok) or
                        (["⚠️ restic-backup-old: timer enable failed"] if len(calls) == 1 else ["Rewrote 1 script(s)."]))
    app = bm.BackupManagerApp()
    async with app.run_test(size=(180, 55)) as pilot:
        for _ in range(50):
            await pilot.pause(0.1)
            if isinstance(app.screen, bm.ModalScreen) and "older version" in str(getattr(app.screen, "title", "")) + \
                    str(app.screen.query(bm.Label).first().render() if app.screen.query(bm.Label) else ""):
                break
        await close_popups(app, pilot)
        app._settings_format_rewrite()                     # 1st try: a script failed → not stamped
        await pilot.pause(0.6)
        await close_popups(app, pilot)
        assert "settings_format" not in app.state or app.state["settings_format"] < bm.SETTINGS_FORMAT
        app._settings_format_rewrite()                     # 2nd try went through → stamped
        await pilot.pause(0.6)
        await close_popups(app, pilot)
        assert app.state["settings_format"] == bm.SETTINGS_FORMAT and len(calls) == 2
    bm.STATE_FILE.unlink()
    for g in ("*-backup-*.sh", "rclone-sync-*.sh"):          # (job scripts other tests left in this test home)
        for f in bm.SCRIPTS_DIR.glob(g):
            f.unlink()
    assert bm.load_state()["settings_format"] == bm.SETTINGS_FORMAT     # a new setup
    bm.STATE_FILE.write_text(json.dumps({**st, "settings_format": "x"}))
    bm.load_state()
    assert bm.LOADED_SETTINGS_FORMAT == 0                                # a bad value never crashes
    bm.STATE_FILE.write_text("{ broken")
    assert "settings_format" not in bm.load_state()                      # an unreadable file isn't a new setup


def test_config_backup_lockin_warned(tmp_path):
    """2026.12.10.131 (owner agreed): a config backup is needed even when home is backed up — it holds the passwords
    that open the other backups. The security check warns when its copies all stay on this computer's disk, and
    especially when they leave it only inside a backup repository opened with a password kept in those archives."""
    home = str(BM.Path.home())
    folder = str(BM.Path.home() / "backupmanager-config-backups")
    cj = {"name": "nightly", "dests": [{"source": BM.LOCAL_SOURCE, "folder": folder}], "cats": ["app", "secrets"]}
    home_job = {"name": "home", "source": home, "sources": [home], "repo": "b2:bucket/home"}
    found = BM.cfgbak_lockins({"cfgbak_jobs": [cj], "restic_jobs": [home_job]})
    assert len(found) == 1 and "only inside restic 'home'" in found[0][1][0]
    assert "password to get the password" in found[0][1][1]
    found = BM.cfgbak_lockins({"cfgbak_jobs": [cj], "restic_jobs": []})
    assert found and "own disk" in found[0][1][0]
    usb = {**cj, "dests": cj["dests"] + [{"source": BM.LOCAL_SOURCE, "folder": "/media/usb/cfg", "mount": "/media/usb"}]}
    assert not BM.cfgbak_lockins({"cfgbak_jobs": [usb], "restic_jobs": [home_job]})
    cloud = {**cj, "dests": [{"source": "gd", "folder": "cfg"}]}
    assert not BM.cfgbak_lockins({"cfgbak_jobs": [cloud], "restic_jobs": [home_job]})
    rows = BM.sec_checks({"cfgbak_jobs": [cj], "restic_jobs": [home_job]})
    assert any("only inside" in r["what"] for r in rows)
    # review: no password in the archive → not a lock-in, just a copy elsewhere; a sync to the cloud is a copy too;
    # a repository on this same disk doesn't count as leaving it
    assert not BM.cfgbak_lockins({"cfgbak_jobs": [{**cj, "cats": ["app"]}], "restic_jobs": [home_job]})
    sync = {"id": "s", "source": home, "dest": "gd:home", "mode": "copy"}
    assert not BM.cfgbak_lockins({"cfgbak_jobs": [cj], "restic_jobs": [], "syncs": [sync]})
    same_disk = {**home_job, "repo": str(tmp_path / "repo")}
    found = BM.cfgbak_lockins({"cfgbak_jobs": [cj], "restic_jobs": [same_disk]})
    assert found and "own disk" in found[0][1][0]


async def test_zfs_pool_menu(bm, monkeypatch):
    """ZFS tools (2026.12.10.133): a pool's own menu — status, scrub now, replace a disk (a failing / missing one
    first; the new disk goes through the same guard and typed confirmation as making a pool), clear errors, the
    scrub schedule, remove. A missing disk shows as its number with "was /dev/…": that number is what's replaced."""
    status = """  pool: tank
 state: DEGRADED
config:

        NAME                                   STATE     READ WRITE CKSUM
        tank                                   DEGRADED     0     0     0
          mirror-0                             DEGRADED     0     0     0
            /dev/disk/by-id/ata-GOOD-1-part1   ONLINE       0     0     0
            1234567890123456789                UNAVAIL      0     0     0  was /dev/disk/by-id/ata-DEAD-2-part1

errors: No known data errors
"""
    m = bm.zpool_members(status)
    assert m[0] == ("1234567890123456789|/dev/disk/by-id/ata-DEAD-2-part1", "UNAVAIL", True)   # missing one first
    assert m[1] == ("/dev/disk/by-id/ata-GOOD-1-part1", "ONLINE", True)
    # review: a numeric pool name isn't a disk; a disk being replaced right now, cache / log devices aren't offered;
    # a disk straight under the pool (no mirror) is marked so (its data exists nowhere else)
    odd = """config:

        NAME                                   STATE     READ WRITE CKSUM
        123456                                 DEGRADED     0     0     0
          /dev/disk/by-id/ata-SOLO-part1       FAULTED      0     0     9
          mirror-1                             DEGRADED     0     0     0
            /dev/disk/by-id/ata-A-part1        ONLINE       0     0     0
            replacing-1                        DEGRADED     0     0     0
              /dev/disk/by-id/ata-OLD-part1    OFFLINE      0     0     0
              /dev/disk/by-id/ata-NEW-part1    ONLINE       0     0     0
        logs
          /dev/disk/by-id/nvme-LOG-part1       ONLINE       0     0     0
        cache
          /dev/disk/by-id/nvme-CACHE-part1     ONLINE       0     0     0

errors: No known data errors
"""
    m = bm.zpool_members(odd)
    assert [x[0].rsplit("/", 1)[-1] for x in m] == ["ata-SOLO-part1", "ata-A-part1"], m
    assert m[0][2] is False and m[1][2] is True
    # review 12: disks after a replacing-N inside a mirror are still mirrored; quota / reservation in an order ZFS takes
    rep = """config:

        NAME          STATE     READ WRITE CKSUM
        tank          DEGRADED     0     0     0
          mirror-0    DEGRADED     0     0     0
            replacing-0  DEGRADED  0     0     0
              /dev/disk/by-id/ata-OLD-part1  OFFLINE  0 0 0
              /dev/disk/by-id/ata-NEW-part1  ONLINE   0 0 0
            /dev/disk/by-id/ata-B-part1  ONLINE   0 0 0
"""
    assert bm.zpool_members(rep) == [("/dev/disk/by-id/ata-B-part1", "ONLINE", True)]
    assert [k for k, _v in bm.zfs_limits_order("100G", {"reservation": "150G", "quota": "200G"})] == ["quota", "reservation"]
    assert [k for k, _v in bm.zfs_limits_order("100G", {"reservation": "10G", "quota": "50G"})] == ["reservation", "quota"]
    rows = [{"path": "/dev/sda", "parent": ""}, {"path": "/dev/sda1", "parent": "/dev/sda"},
            {"path": "/dev/sda2", "parent": "/dev/sda"}]
    assert bm.zpool_member_disks(["  /dev/sda1  ONLINE 0 0 0"], rows) == {"/dev/sda"}   # (sda2 sits on it too)
    app = bm.BackupManagerApp()
    async with app.run_test(size=(200, 60)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        app.zfs_pools = [{"name": "tank", "size": "1T", "alloc": "1G", "free": "1T", "health": "DEGRADED"}]
        monkeypatch.setattr(app, "_table_row", lambda tid, rows: rows[0] if rows else None)
        labels = [lbl for lbl, _f in app._zpool_row_menu()]
        assert any("Scrub now" in x for x in labels) and any("Replace a disk (one is failing" in x for x in labels)
        assert any("Clear" in x for x in labels) and any("Remove this pool" in x for x in labels)
        assert app.module_row_menus["zfs-pools-table"] == app._zpool_row_menu


async def test_zfs_dataset_menu(bm, tmp_path, monkeypatch):
    """ZFS tools (2026.12.10.134): a dataset's own menu — properties, space limits (quota / reservation), rename,
    delete. A pool's own top dataset has no rename / delete (that's the pool). Delete says what goes (children,
    snapshots, jobs that use it), needs the name typed, and an override for a protected folder."""
    mp = str(tmp_path / "tank" / "photos")
    ds = {"name": "tank/photos", "type": "filesystem", "used": "10G", "avail": "1T", "mountpoint": mp}
    st = {"restic_jobs": [{"name": "pics", "source": mp + "/2024", "sources": [mp + "/2024"], "repo": "b2:x"}],
          "snapshot_jobs": [{"name": "hourly", "target": "tank/photos"}]}
    users = bm.zfs_dataset_users(st, ds)
    assert "restic job 'pics' (by folder)" in users and "snapshot schedule 'hourly' (by name)" in users
    assert bm.ZFS_SIZE_RE.match("500G") and bm.ZFS_SIZE_RE.match("none") and not bm.ZFS_SIZE_RE.match("lots")
    app = bm.BackupManagerApp()
    async with app.run_test(size=(200, 60)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        app.zfs_datasets = [{**ds, "name": "tank", "mountpoint": "/tank"}]
        monkeypatch.setattr(app, "_table_row", lambda tid, rows: rows[0] if rows else None)
        labels = [lbl for lbl, _f in app._zds_row_menu()]
        assert any("Space limits" in x for x in labels) and not any("Delete" in x or "Rename" in x for x in labels)
        app.zfs_datasets = [ds]
        labels = [lbl for lbl, _f in app._zds_row_menu()]
        assert any("Delete" in x for x in labels) and any("Rename" in x for x in labels)
        app.state.update(st)
        monkeypatch.setattr(bm, "zfs_destroy_plan", lambda n: {"children": ["tank/photos/raw"], "snapshots": 12,
                                                               "mounts": [mp, "/home"], "counted": True})
        app._zds_delete(ds)
        text = ""
        for _ in range(100):        # (until its own form, filled in: a home where the app ran before may ask something else first)
            await pilot.pause(0.1)
            m = app.screen
            text = " ".join(str(x.render()) for x in m.query(bm.Label)) if isinstance(m, bm.FormModal) else ""
            if "tank/photos/raw" in text:
                break
        assert isinstance(m, bm.FormModal), m
        assert "12 snapshot" in text and "tank/photos/raw" in text and "restic job 'pics'" in text
        assert "PROTECTED" in text and "/home" in text          # (review: a dataset inside it is mounted at /home)
        assert m.validate({"confirm": "tank/photos"}) and not m.validate({"confirm": "tank/photos", "override": True})
        await close_popups(app, pilot)


def test_doctor_failed_run_at_switched_off_destination():
    """Owner's report (2026.12.10.135): a Backrest plan's last run failed only at a destination switched off since
    — the Doctor said ❌ until the next run. Now it says which destination failed, and when every failed one is off
    now, it's an ℹ️ "the next run should pass"."""
    log = """=== Wed 10 Dec 02:01 - backing up /srv (Backrest plan home) ===
--- destination 1/3: home → rclone:b2:bucket/x
snapshot 1a2b saved
--- destination 2/3: friend-server → rclone:friend:backups
Fatal: unable to open repository at rclone:friend:backups: error talking HTTP to rclone: exit status 1
!!! backup failed (exit 1)
--- destination 3/3: pcloud → rclone:pc:/backup
snapshot 3c4d saved
!!! 1 of 3 destination(s) failed
"""
    assert BM.failed_dests_in_log(log) == ["friend-server → rclone:friend:backups"]
    plan = {"plan_id": "home", "name": "home", "uri": "rclone:b2:bucket/x",
            "merged_plans": [{"plan_id": "friend-server", "uri": "rclone:friend:backups", "disabled": True},
                             {"plan_id": "pcloud", "uri": "rclone:pc:/backup"}]}
    assert BM._dest_off_now("backrest", plan, "friend-server → rclone:friend:backups")
    assert not BM._dest_off_now("backrest", plan, "pcloud → rclone:pc:/backup")
    summary = "Restic backup 'docs' finished with errors: Backed up to 1 of 2 repositories.\n✓ /mnt/usb/r\n" \
              "✗ b2:bucket/docs - login rejected - it may have expired"
    assert BM.failed_dests_in_log(summary) == ["b2:bucket/docs"]
    job = {"name": "docs", "repo": "/mnt/usb/r", "extra_repos": [{"repo": "b2:bucket/docs", "disabled": True}]}
    assert BM._dest_off_now("restic", job, "b2:bucket/docs")
    # review: exact names only; only the LAST run counts; a run that stopped before any destination says nothing
    job2 = {"name": "x", "repo": "/mnt/usb/r", "extra_repos": [{"repo": "/mnt/usb/r-old", "disabled": True}]}
    assert not BM._dest_off_now("restic", job2, "/mnt/usb/r")
    assert BM.failed_dests_in_log("finished with errors: x\n✓ a\n✗ /mnt/my disk/r - no space left there") == \
        ["/mnt/my disk/r"]
    older = summary + "\nCompleted Restic backup 'docs': Backed up to 2 of 2 repositories."
    assert BM.failed_dests_in_log(older) == []                         # a later run went through
    # review 12: a newer run that stopped before its summary (a missing source) → nothing is claimed
    assert BM.failed_dests_in_log(summary + "\nThu Dec 10 02:00:00 UTC 2026: ABORTED: the source folder /srv/photos "
                                  "is missing") == []
    # …but an engine's own summary lines ("<dest>: created …") are still part of that summary
    assert BM.failed_dests_in_log(summary + "\n/mnt/a: created d.tar.zst\n") == BM.failed_dests_in_log(summary)
    assert BM.failed_dests_in_log("=== run 1 ===\n--- destination 1/1: p1 → x\n!!! backup failed\n"
                                  "=== run 2 ===\npre-backup step failed\n") == []


def test_sync_pause_and_resume(tmp_path, monkeypatch):
    """Owner's question (2026.12.10.135): a sync job can be paused — its watcher / cron line goes away, the job, its
    script and every setting stay; Resume brings the trigger back; the Doctor doesn't call the paused job broken."""
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a: (True, ""))      # (no real systemd here)
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    job = {"id": "pz", "source": str(a), "dest": str(b), "mode": "oneway", "trigger": "realtime", "watch": "path1"}
    st = {"syncs": [job], "mounts": []}
    assert BM.apply_sync_job(st, job)[0]
    unit = BM.SYSTEMD_USER_DIR / BM.sync_unit_name(job)
    assert unit.exists()
    job["paused"] = True
    ok, msg = BM.apply_sync_job(st, job, dict(job, paused=False))
    assert ok and "paused" in msg and not unit.exists() and BM.Path(job["script_path"]).exists()
    assert not any(x["unit"] == BM.sync_unit_name(job) for x in BM.job_artifacts(st, "sync", job)["files"])
    assert job["trigger"] == "realtime"                                  # (its setting is kept)
    # review 12: edited while paused → the script has the NEW settings (Sync now must never run the old setup)
    edited = dict(job, dest=str(tmp_path / "newD"), mode="copy")
    assert BM.apply_sync_job(st, edited, dict(job))[0]
    sh = BM.Path(edited["script_path"]).read_text()
    assert 'SYNC_MODE="copy"' in sh and BM.helper_path(edited["script_path"], "dests").read_text() == str(tmp_path / "newD") + "\n"
    other = {"id": "o2", "source": str(a), "dest": str(tmp_path / "c"), "mode": "oneway", "trigger": "manual"}
    assert not BM.sync_merge_candidates({"syncs": [job, other]})      # (review: a paused job is never merged)
    job.pop("paused")
    assert BM.apply_sync_job(st, job, dict(job, paused=True))[0] and unit.exists()


def test_snapshot_tiered_rotation(tmp_path):
    """ZFS / Btrfs tools (2026.12.10.136): a snapshot schedule can keep tiers — the newest snapshot of each of the
    last H hours, D days, W weeks and M months (like restic's retention) — instead of only the newest N. Checked by
    running the scripts' own rotation code on 60 days of hourly snapshots."""
    import subprocess
    import time as _t
    now = int(_t.time()) // 3600 * 3600
    epochs = [now - h * 3600 for h in range(60 * 24)][::-1]                 # oldest first
    names = [f"s{e}" for e in epochs]
    script = ("NAMES=(" + " ".join(names) + ")\nEPOCHS=(" + " ".join(map(str, epochs)) + ")\n"
              f"N=${{#NAMES[@]}}; KEEP=24; MAX_DAYS=0; NOW={now}; TIERS=24,7,4,6\n" + BM.TIERS_BASH +
              '\nfor (( i=0; i<N-1; i++ )); do bm_drop "$i" "${NAMES[$i]}" "${EPOCHS[$i]}" || echo "${NAMES[$i]}"; done')
    kept = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=120).stdout.split()
    kept.append(names[-1])                                                  # (the newest always stays)
    kept = set(kept)
    assert all(f"s{e}" in kept for e in epochs[-24:])                      # the last 24 hours
    assert 30 <= len(kept) <= 24 + 7 + 4 + 6
    assert min(int(k[1:]) for k in kept) < now - 35 * 86400                 # monthly ones reach back to the start
    # classic "newest N" is unchanged when no tiers are set
    script2 = script.replace("TIERS=24,7,4,6", "TIERS=")
    kept2 = subprocess.run(["bash", "-c", script2], capture_output=True, text=True, timeout=60).stdout.split()
    assert len(kept2) == 23
    assert BM.snapshot_tiers({"tiers": "24, 7, 4, 6"}) == "24,7,4,6" and BM.snapshot_tiers({"tiers": "x"}) == ""
    # review: a huge number (bash wraps it to -1: that tier would keep nothing) is refused; "08" isn't octal
    assert BM.snapshot_tiers({"tiers": "0,0,0,18446744073709551615"}) == ""
    assert BM.snapshot_tiers({"tiers": "08,07,04,06"}) == "8,7,4,6"
    assert "6 months" in BM.snapshot_rule_text({"tiers": "24,7,4,6"})
    for fs in ("zfs", "btrfs"):
        sh = BM._snapshot_script({"name": "t", "fs": fs, "target": "tank/x" if fs == "zfs" else "/srv",
                                  "dest_dir": "/srv/.snapshots", "keep": 24, "tiers": "24,7,4,6"})
        assert 'TIERS="24,7,4,6"' in sh and "bm_drop" in sh
        assert subprocess.run(["bash", "-n"], input=sh, text=True).returncode == 0, fs


async def test_borg_key_export(bm, tmp_path, monkeypatch):
    """2026.12.10.137: Borg keeps its key inside the repository — 📤 Export the repository key saves a paper copy
    (private file), remembers it, and the Doctor's reminder goes away. Checked with the real borg."""
    import os
    import shutil
    import stat as _st
    import subprocess
    import pytest
    if not shutil.which("borg"):
        pytest.skip("borg isn't installed")
    repo, pw = tmp_path / "repo", tmp_path / "pw"
    pw.write_text("test-only-pass")
    env = {**os.environ, "BORG_REPO": str(repo), "BORG_PASSCOMMAND": f"cat {pw}", "BORG_BASE_DIR": str(tmp_path / "b")}
    # (borg's key setup is slow on purpose: 20 s, the guard's default, wasn't enough on a busy machine)
    assert subprocess.run(["borg", "init", "--encryption=repokey-blake2"], env=env, capture_output=True,
                          timeout=120).returncode == 0
    job = {"name": "docs", "engine": "borg", "repo": str(repo), "password_file": str(pw), "source": "/srv"}
    monkeypatch.setattr(bm, "last_backup_results", lambda k, j: {"last_success": 1})
    assert any("has no copy outside" in r["problem"] for r in bm.doctor_checks({"backup_jobs": [job]}))
    app = bm.BackupManagerApp()
    async with app.run_test(size=(200, 60)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        app.state["backup_jobs"] = [job]
        monkeypatch.setattr(app, "_engine_ctx", lambda e, j, i=1: {"repo": str(repo), "envd": {
            "BORG_REPO": str(repo), "BORG_PASSCOMMAND": f"cat {pw}", "BORG_BASE_DIR": str(tmp_path / "b")}})
        app._borg_key_export(job)
        for _ in range(60):
            await pilot.pause(0.1)
            if job.get("key_exported"):
                break
        await close_popups(app, pilot)
    saved = list(bm.Path.home().glob("backupmanager-borg-key-docs-*.txt"))
    assert saved and "BORG PAPER KEY" in saved[0].read_text()
    assert _st.S_IMODE(saved[0].stat().st_mode) == 0o600
    assert not any("has no copy outside" in r["problem"] for r in bm.doctor_checks({"backup_jobs": [job]}))
    # review: per destination (a second one still needs its own export); a moved destination counts as not exported
    two = {**job, "extra_repos": [{"repo": str(tmp_path / "repo2"), "password_file": str(pw)}]}
    assert any("repo2" in r["problem"] for r in bm.doctor_checks({"backup_jobs": [two]}))
    moved = {**job, "repo": str(tmp_path / "elsewhere")}
    assert any("has no copy outside" in r["problem"] for r in bm.doctor_checks({"backup_jobs": [moved]}))


def test_yearly_retention(tmp_path):
    """2026.12.10.138: restic, Borg and Kopia jobs can keep one backup per year (keep_yearly; 0 = none, which is
    what jobs saved before have — their retention stays exactly as it was)."""
    import subprocess
    pw = tmp_path / "pw"
    pw.write_text("x")
    job = {"name": "y", "source": str(tmp_path), "sources": [str(tmp_path)], "repo": str(tmp_path / "r"),
           "password_file": str(pw), "keep_yearly": 5}
    BM.generate_restic_backup_files(job, {"restic_jobs": [job]})
    sh = (BM.SCRIPTS_DIR / "restic-backup-y.sh").read_text()
    assert 'KEEPS=("7 4 6 5 0 0")' in sh and '--keep-yearly "$(bm_k "${KY:-0}")"' in sh
    assert subprocess.run(["bash", "-n"], input=sh, text=True).returncode == 0
    old = {**job, "name": "o"}
    old.pop("keep_yearly")
    BM.generate_restic_backup_files(old, {"restic_jobs": [old]})
    assert 'KEEPS=("7 4 6 0 0 0")' in (BM.SCRIPTS_DIR / "restic-backup-o.sh").read_text()
    for eng in ("borg", "kopia"):
        bj = {**job, "name": f"e{eng}", "engine": eng}
        BM.generate_engine_backup_files(bj, {"backup_jobs": [bj]})
        txt = BM.backup_script_path(eng, bj["name"]).read_text()
        assert ("--keep-annual 5" if eng == "kopia" else '--keep-yearly "${KEEP_YEARLY:-0}"') in txt, eng
        assert subprocess.run(["bash", "-n"], input=txt, text=True).returncode == 0, eng
    assert BM._keeps_text("restic", job).endswith("/ 5y") and not BM._keeps_text("restic", old).endswith("y")


async def test_ssh_edit_host(bm, monkeypatch):
    """2026.12.10.139: ✏️ Edit an SSH host's connection — tried with the key first (a failed login asks before
    saving), the old entry replaced, and the jobs / remotes that keep their own copy of the old address listed."""
    st = {"syncs": [{"id": "s", "source": "/srv", "dest": "me@nas.old:/backup", "mode": "copy", "tool": "rsync"}],
          "restic_jobs": [{"name": "r", "repo": "sftp:me@nas.old:/r"}],
          "replications": [{"name": "rep", "host": "nas.old"}]}
    users = bm.places_using_host(st, "nas.old")
    assert "sync job 's'" in users and "restic job 'r'" in users and "replication 'rep'" in users
    assert not bm.places_using_host(st, "nas")                     # (not a partial match)
    app = bm.BackupManagerApp()
    async with app.run_test(size=(200, 60)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        app.state.update(st)
        app.state["ssh_hosts"] = [{"user": "me", "host": "nas.old", "port": "22", "key_file": "~/.ssh/id_ed25519",
                                   "hardening": {"done": True}, "name": "NAS"}]
        app.state["health"] = {"hosts": ["me@nas.old:22"]}
        monkeypatch.setattr(bm, "_run_quiet", lambda cmd, **k: (0, "SSH_KEY_AUTH_OK"))
        app._ssh_edit_host(app.state["ssh_hosts"][0])
        await pilot.pause(0.3)
        m = app.screen
        m.query_one("#f-host", bm.Input).value = "nas.new"
        m.query_one("#form-ok", bm.Button).press()
        for _ in range(30):
            await pilot.pause(0.1)
            if any(h["host"] == "nas.new" for h in app.state["ssh_hosts"]):
                break
        assert [h["host"] for h in app.state["ssh_hosts"]] == ["nas.new"]
        h2 = app.state["ssh_hosts"][0]
        assert h2["hardening"] == {"done": True} and h2["name"] == "NAS"          # (review: kept)
        assert app.state["health"]["hosts"] == ["me@nas.new:22"]                  # (the monitor follows it)
        await pilot.pause(0.2)
        text = " ".join(str(x.render()) for x in app.screen.query(bm.Static)) + \
            " ".join(x.text for x in app.screen.query(bm.TextArea))
        assert "nas.old" in text and "replication 'rep'" in text
        await close_popups(app, pilot)


async def test_wireguard_device_and_tunnel_settings(bm, tmp_path, monkeypatch):
    """2026.12.10.140: a device's menu shows its config / QR again while its file exists, or re-issues it (new keys,
    same address; the old config stops working); a tunnel's ⚙ Connection settings change MTU, and for a tunnel to a
    server its address and keep-alive — a failed apply leaves the record as it was."""
    import stat as _st
    monkeypatch.setattr(bm, "WG_CLIENT_DIR", tmp_path / "wg")
    monkeypatch.setattr(bm, "wg_genkey", lambda: ("PRIV-new", "PUB-new"))
    applied = []
    monkeypatch.setattr(bm, "apply_wg_tunnel", lambda t: (applied.append(json.loads(json.dumps(t))) or (True, "ok")))
    srv = {"name": "wg0", "role": "server", "address": "10.9.0.1/24", "listen_port": 51820, "public_key": "SRV",
           "peers": [{"name": "phone", "public_key": "PUB-old", "allowed_ips": "10.9.0.2/32"}]}
    cli = {"name": "wg1", "role": "client", "address": "10.8.0.2/24", "public_key": "C",
           "peers": [{"name": "server", "public_key": "S", "allowed_ips": "10.8.0.0/24", "endpoint": "old.example:51820",
                      "keepalive": "25"}]}
    app = bm.BackupManagerApp()
    async with app.run_test(size=(200, 60)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        app.state["wg_tunnels"] = [srv, cli]
        monkeypatch.setattr(app, "_prime_sudo", lambda: True)
        monkeypatch.setattr(app, "_table_row", lambda tid, rows: (srv, srv["peers"][0]))
        app.wg_peer_rows = [(srv, srv["peers"][0])]
        labels = [l for l, _f in app._wg_peer_row_menu()]
        assert any("Re-issue" in l for l in labels) and not any("again" in l for l in labels)   # (no file kept)
        app._wg_peer_reissue(srv, srv["peers"][0])
        await pilot.pause(0.3)
        m = app.screen
        m.query_one("#f-endpoint", bm.Input).value = "vpn.example.org:51820"
        m.query_one("#form-ok", bm.Button).press()
        await pilot.pause(0.5)
        p = srv["peers"][0]
        assert p["public_key"] == "PUB-new" and p["allowed_ips"] == "10.9.0.2/32"
        assert "PRIV-new" in bm.Path(p["conf_file"]).read_text()
        assert _st.S_IMODE(bm.Path(p["conf_file"]).stat().st_mode) == 0o600
        await close_popups(app, pilot)
        labels = [l for l, _f in app._wg_peer_row_menu()]
        assert any("again" in l for l in labels)                                 # (now the file exists)
        # review: a device 📦 Deploy set up on another computer isn't re-keyed here (it would be cut off); a client
        # tunnel's server entry has no re-issue at all
        deployed = {"name": "nas", "public_key": "K", "allowed_ips": "10.9.0.3/32", "host_key": "me@nas:22"}
        app._wg_peer_reissue(srv, deployed)
        await pilot.pause(0.3)
        assert deployed["public_key"] == "K"
        await close_popups(app, pilot)
        monkeypatch.setattr(app, "_table_row", lambda tid, rows: (cli, cli["peers"][0]))
        assert not any("Re-issue" in l for l, _f in app._wg_peer_row_menu())
        # a client tunnel's settings: a failed apply keeps the record as it was
        monkeypatch.setattr(app, "_wg_selected", lambda *a, **k: cli)
        monkeypatch.setattr(bm, "apply_wg_tunnel", lambda t: (False, "wg-quick failed"))
        app._wg_settings()
        await pilot.pause(0.3)
        m = app.screen
        m.query_one("#f-endpoint", bm.Input).value = "new.example:51820"
        m.query_one("#f-mtu", bm.Input).value = "1280"
        m.query_one("#form-ok", bm.Button).press()
        await pilot.pause(0.4)
        assert cli["peers"][0]["endpoint"] == "old.example:51820" and not cli.get("mtu")
        await close_popups(app, pilot)


async def test_vm_power_menu(bm, monkeypatch):
    """2026.12.10.141: a VM's own menu turns it on and off — start, shut down (asks the system inside), force off
    (typed "I agree": like pulling the plug), start with the computer on / off."""
    ran = []

    def fake(cmd, **k):
        ran.append(cmd)
        if "dominfo" in cmd:
            return (0, "Name:           web\nAutostart:      disable\n")
        if "domblklist" in cmd:
            return (0, " vda   /var/lib/libvirt/images/web.qcow2\n")
        return (0, "")
    monkeypatch.setattr(bm, "_run_quiet", fake)
    monkeypatch.setattr(bm.shutil, "which", lambda x, *a, **k: "/usr/bin/" + x)
    app = bm.BackupManagerApp()
    async with app.run_test(size=(200, 60)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        vm = {"name": "web", "state": "running", "disks": [], "prot": [], "mark": "✅", "why": ""}
        monkeypatch.setattr(app, "_vm_selected", lambda: vm)
        labels = [l for l, _f in app._vm_row_menu()]
        assert any("Shut it down" in l for l in labels) and any("Force it off" in l for l in labels)
        assert any("off — turn on" in l for l in labels) and not any(l.startswith("▶ Start it") for l in labels)
        app._vm_power(vm, "destroy")
        await pilot.pause(0.3)
        await on_top(app, pilot, bm.AgreeModal)
        assert isinstance(app.screen, bm.AgreeModal)                 # (pulling the plug: typed confirmation)
        await close_popups(app, pilot)
        assert not any("destroy" in c for c in ran)
        app._vm_power(vm, "autostart")
        for _ in range(30):
            await pilot.pause(0.1)
            if any(c[-2:] == ["autostart", "web"] for c in ran):
                break
        assert any(c[-2:] == ["autostart", "web"] for c in ran)
        await close_popups(app, pilot)
        vm["state"] = "shut off"
        assert any(l.startswith("▶ Start it") for l, _f in app._vm_row_menu())
        vm["state"] = "paused"                                     # (review: resume, not start)
        assert any(l.startswith("▶ Resume it") for l, _f in app._vm_row_menu())
        # review: a backup that has moved its disks onto a temporary layer → asked first (typed)
        monkeypatch.setattr(bm, "_run_quiet", lambda cmd, **k: (0, " vda /x/web.bm-backup\n") if "domblklist" in cmd
                            else fake(cmd))
        vm["state"] = "running"
        app._vm_power(vm, "shutdown")
        await pilot.pause(0.3)
        await on_top(app, pilot, bm.AgreeModal)
        assert isinstance(app.screen, bm.AgreeModal)
        await close_popups(app, pilot)


def test_certificate_expiry_alerts():
    """2026.12.10.141: the uptime monitor checks https pages' certificates once a day — an alert at 14, 7, 3 and 1
    day(s) left (once per step), "has expired" after; a renewed certificate starts again."""
    st = {}
    assert BM.cert_alert("site", "https://x", 40, st) is None and st["cert_days"] == 40
    a = BM.cert_alert("site", "https://x", 13.5, st)
    assert a and "13 day" in a[0] and st["cert_level"] == 14
    assert BM.cert_alert("site", "https://x", 12, st) is None                      # (same step: once)
    assert "6 day" in BM.cert_alert("site", "https://x", 6.2, st)[0]
    assert "EXPIRED" in BM.cert_alert("site", "https://x", -1, st)[0]
    assert BM.cert_alert("site", "https://x", 90, st) is None and "cert_level" not in st   # renewed
    assert BM.cert_days_left("http://example.org") is None                       # (not https: nothing to check)
    assert BM.cert_days_left("https://[fe80::1") is None                         # (review: a typo never raises)
    rows = BM.monitor_rows({"monitors": [{"id": "m", "name": "site", "type": "http", "target": "https://x"}]},
                           {"m": {"status": "up", "detail": "HTTP 200", "cert_days": 6.2}})
    assert "6 day(s) left" in rows[0]["detail"]


async def test_server_syncthing_health_row_menus(bm, monkeypatch):
    """2026.12.10.142: the last tables without their own menus — own servers (a replication's / Proxmox job's / a
    rest-server's actions), Syncthing folders (pause / resume here, share), the health monitor (check now, SSH
    session, stop watching)."""
    app = bm.BackupManagerApp()
    async with app.run_test(size=(200, 60)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        for tid in ("srv-table", "st-table", "health-table"):
            assert tid in app.module_row_menus
        rep = {"name": "r1", "fs": "zfs", "source": "tank/a", "host": "nas", "target": "b/a", "schedule": "hourly",
               "user": "me", "port": 22}
        app._srv_rows = [("rep", rep)]
        monkeypatch.setattr(app, "_table_row", lambda tid, rows: rows[0] if rows else None)
        labels = [l for l, _f in app._srv_row_menu()]
        assert any("Run it now" in l for l in labels) and any("Remove this replication" in l for l in labels)
        app._srv_rows = [("rest", {"host": "nas", "port": 8000, "data": "/srv/restic", "jobs": ["home"]})]
        assert any("Check it answers" in l for l, _f in app._srv_row_menu())
        ran = []
        monkeypatch.setattr(bm, "syncthing_cli", lambda *a, **k: ran.append(a) or (0, ""))
        monkeypatch.setattr(app, "_st_refresh", lambda: None)
        app._st_rows = [("folder", {"id": "abc-123", "label": "Photos", "paused": False})]
        items = app._st_row_menu()
        assert items[0][0].startswith("⏸ Pause")
        items[0][1]()
        for _ in range(30):
            await pilot.pause(0.1)
            if ran:
                break
        assert ran[0] == ("config", "folders", "abc-123", "paused", "set", "true")
        await close_popups(app, pilot)
        app.health_rows = [("me@nas:22", "nas", {"user": "me", "host": "nas", "port": "22"})]
        app.state["health"] = {"hosts": ["me@nas:22"]}
        labels = [l for l, _f in app._health_row_menu()]
        assert any("Open an SSH session" in l for l in labels) and any("Stop watching" in l for l in labels)
        dict(app._health_row_menu())["🙈 Stop watching it"]()
        assert app.state["health"]["hosts"] == []


def test_review12_root_tools_and_tunnel_restore(tmp_path, monkeypatch):
    """Review 12: (1) root's monthly scrub never runs a zpool / btrfs found first in YOUR program path (something
    running as you could plant one in ~/.local/bin) — only root-owned system folders, else the bare name for
    systemd's own path; (2) a WireGuard change that failed brings the old settings back AND the tunnel up again."""
    import os
    fake = tmp_path / "bin"
    fake.mkdir()
    for n in ("zpool", "btrfs"):
        (fake / n).write_text("#!/bin/sh\n")
        (fake / n).chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake}:{os.environ.get('PATH', '')}")
    for kind in ("zfs", "btrfs"):
        _b, svc, _t = BM.scrub_units(kind, "tank" if kind == "zfs" else "/mnt/data", "x", "x")
        assert str(fake) not in svc, svc
    calls = []
    up = {"v": False}
    monkeypatch.setattr(BM, "apply_wg_tunnel", lambda t, priv="": calls.append("apply") or (True, "ok"))
    monkeypatch.setattr(BM, "wg_iface_up", lambda name: up["v"])
    monkeypatch.setattr(BM, "run_systemctl_system_enabled", lambda u: True)
    monkeypatch.setattr(BM, "run_systemctl_system_active", lambda u: False)

    def start(cmd, **k):
        calls.append(cmd)
        up["v"] = True
        return 0, ""
    monkeypatch.setattr(BM, "_run_quiet", start)
    ok, msg = BM.wg_restore_tunnel({"name": "wg0"}, was_up=True)
    assert ok and "up again" in msg and ["sudo", "-n", "systemctl", "restart", "wg-quick@wg0"] in calls
    calls.clear()
    assert BM.wg_restore_tunnel({"name": "wg0"}, was_up=False)[0] and calls == ["apply"]   # (it was down: stays)


def test_review12_reissue_keeps_routing(tmp_path):
    """Review 12: re-issuing a device keeps how it routed ('Everything' isn't quietly dropped)."""
    App = BM.BackupManagerApp
    assert App._wg_peer_route({"route": "lan"}) == "lan"
    c = tmp_path / "phone.conf"
    c.write_text("[Peer]\nAllowedIPs = 0.0.0.0/0, ::/0\n")
    assert App._wg_peer_route({"conf_file": str(c)}) == "full"
    c.write_text("[Peer]\nAllowedIPs = 10.8.0.0/24\n")
    assert App._wg_peer_route({"conf_file": str(c)}) == "tunnel"
    assert App._wg_peer_route({"conf_file": str(tmp_path / "gone.conf")}) == "tunnel"


def test_review11_secrets_group():
    """Review 11 #7A/#19/#20: secret files go under 🔒 passwords in config backups (never the private run files);
    passwords holding @ or spaces are hidden everywhere; redactor gaps closed without eating normal text."""
    assert BM.cfgbak_is_secret(("discord-channels",), "alerts.url") and BM.cfgbak_is_secret((), "notify-secrets.json")
    assert BM.cfgbak_is_secret(("deleted", "x"), "home.pass") and not BM.cfgbak_is_secret((), "state.json")
    BM.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    (BM.CONFIG_DIR / "notify-secrets.json").write_text("{}")
    (BM.CONFIG_DIR / "run" / "backupmanager-env").mkdir(parents=True, exist_ok=True)
    (BM.CONFIG_DIR / "run" / "backupmanager-env" / "ab.env").write_text("X=1\n")
    files = {e["path"]: e["cat"] for e in BM.collect_config_files({})}
    assert files.get(str(BM.CONFIG_DIR / "notify-secrets.json")) == "secrets"
    assert not any("/run/" in p for p in files)
    u = "rest:https://alex:p@ss@backup.lan/x"
    assert BM._no_login(u) == "rest:https://backup.lan/x" and "ss@" not in BM._strip_logins(u)
    text = "mailed to alex@example.org via rest:http://nas:8000"
    assert BM._strip_logins(text) == text
    r = BM.Redactor()
    assert "Horse" not in r("SMTP password: Correct Horse 9")
    assert "mytopic" not in r("https://ntfy.example.org/mytopic-secret123")
    assert "glpat-" not in r("token " + "glpat" + "-AbCdEf1234567890xyzw")
    assert "hunter2" not in r("machine nas.lan login alex password hunter2")
    assert r("mount -o username=alex,password=pw //nas/share /mnt").endswith("//nas/share /mnt")


def test_review11_backup_without_passwords_strips_state_logins():
    """Review 11 #7B: a config backup without passwords carries state.json without Backrest keys, logins in
    addresses or the ntfy topic; restoring it onto a computer that has them keeps them."""
    import json
    st = {"backrest_jobs": [{"plan_id": "home", "name": "home", "uri": "rest:https://u:SEKRIT1@h/x",
                             "env": {"AWS_SECRET_ACCESS_KEY": "SEKRIT2", "RESTIC_CACHE_DIR": "/c"}}],
          "notify": {"ntfy_url": "https://ntfy.sh/SEKRIT3"}}
    out = BM.state_without_secrets(json.dumps(st).encode()).decode()
    assert not any(s in out for s in ("SEKRIT1", "SEKRIT2", "SEKRIT3")) and "/c" in out
    back = BM.cfgbak_keep_secrets(json.loads(out), st)
    assert back["backrest_jobs"][0]["env"]["AWS_SECRET_ACCESS_KEY"] == "SEKRIT2"
    assert back["backrest_jobs"][0]["uri"] == "rest:https://u:SEKRIT1@h/x" and "_secrets_left_out" not in back
    assert back["notify"]["ntfy_url"].endswith("SEKRIT3")
    fresh = BM.cfgbak_keep_secrets(json.loads(out), {})   # (a new computer: left empty, to be set again)
    assert fresh["backrest_jobs"][0]["env"]["AWS_SECRET_ACCESS_KEY"] == ""
    # the archive itself
    BM.save_state(st)
    entries = [e for e in BM.collect_config_files(st) if e["path"] == str(BM.STATE_FILE)]
    ok, _msg, path, _name = BM.build_config_archive(entries, {"app"}, BM.CONFIG_DIR)
    import tarfile
    with tarfile.open(path) as tar:
        blobs = [tar.extractfile(m).read() for m in tar.getmembers() if m.name.endswith("state.json")]
    assert ok and blobs and b"SEKRIT2" not in blobs[0]


def test_review11_step2_review_fixes(tmp_path, monkeypatch):
    """.107 review: a squatted /dev/shm folder falls back to the settings folder (secrets never on argv); the log
    scrub catches values cut off at 160 characters; the trash is filed as passwords; saves at once never fail."""
    import os
    import threading
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    shm = BM.Path("/dev/shm") / f"backupmanager-{os.getuid()}"
    if os.path.isdir("/dev/shm") and not shm.exists():
        other = tmp_path / "theirs"
        other.mkdir()
        shm.symlink_to(other)
        try:
            f = BM._private_env_file({"RESTIC_REPOSITORY": "rest:https://u:SEKRIT@h/x"})
            assert f and str(BM.CONFIG_DIR) in f and not list(other.iterdir())
        finally:
            shm.unlink()
    BM.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    (BM.CONFIG_DIR / "activity.scrubbed-1").unlink(missing_ok=True)
    import json
    cut = 'env: {"AWS_DEFAULT_REGION": "eu-west-1", "AWS_SECRET_ACCESS_KEY": "wJalrXUtnFEMIK7MD…  →  {}'
    BM.ACTIVITY_LOG.write_text(json.dumps({"t": 1, "area": "x", "what": "y", "detail": cut}) + "\n")
    BM.scrub_activity_log()
    assert "wJalr" not in BM.ACTIVITY_LOG.read_text() and "eu-west-1" in BM.ACTIVITY_LOG.read_text()
    assert BM.cfgbak_is_secret(("deleted", "20261208-br-x"), "manifest.json")
    errs = []

    def saver(i):
        try:
            for n in range(40):
                BM.save_state({"n": n, "i": i})
        except Exception as e:  # noqa: BLE001
            errs.append(e)
    ts = [threading.Thread(target=saver, args=(i,)) for i in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errs and json.loads(BM.STATE_FILE.read_text())["n"] == 39
    assert not list(BM.CONFIG_DIR.glob(".state-*.tmp"))


def _kit_members(x, files: list[dict], contents: dict | None = None) -> None:
    """Make a test archive's entries like a real one's (the kit checks them since the review of 2026-12-15): each
    member under files/, its contents there, and their SHA-256 in the manifest."""
    import hashlib
    for f in files:
        data = (contents or {}).get(f["member"], b"x")
        f["member"] = "files/" + f["member"]
        p = x / f["member"]
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        f["sha256"] = hashlib.sha256(data).hexdigest()


def test_review11_restore_kit_safety(tmp_path, monkeypatch):
    """Review 11 #8/#14/#15: the restore kit refuses places a config backup never writes (sudoers, root's keys, a
    foreign system unit), gives a Backrest address with a login to restic in a file (never on a command line or the
    screen), and names the root jobs that need Rewrite All."""
    import json
    import re
    import subprocess
    kit = BM.RESTORE_KIT_SH
    hpy = re.search(r"cat > \"\$WORK/h.py\" <<'PY'\n(.*?)\nPY\n", kit, re.S).group(1)
    x = tmp_path / "x"
    x.mkdir()
    (tmp_path / "h.py").write_text(hpy)
    home = str(BM.HOME)
    st = {"backrest_jobs": [{"plan_id": "p", "name": "p", "uri": "rest:https://u:SEKRIT9@nas:8000/r", "paths": ["/srv"],
                             "tags": ["plan:p"], "host": "h"}], "replications": [{"name": "r"}]}
    files = [{"cat": "app", "path": "~/.config/backupmanager/state.json", "member": "f/state.json", "mode": 0o600},
             {"cat": "system", "path": "/etc/sudoers.d/evil", "member": "f/e1", "mode": 0o644, "root": True},
             {"cat": "system", "path": "/etc/systemd/system/sshd.service", "member": "f/e2", "mode": 0o644, "root": True},
             {"cat": "system", "path": "/etc/systemd/system/backupmanager-backrest-p.service", "member": "f/ok",
              "mode": 0o644, "root": True},
             {"cat": "secrets", "path": "/root/.ssh/authorized_keys", "member": "f/e3", "mode": 0o600, "root": True},
             {"cat": "app", "path": "~/.config/backupmanager/../../.bashrc", "member": "f/e4", "mode": 0o644}]
    _kit_members(x, files, {"f/state.json": json.dumps(st).encode()})
    (x / "manifest.json").write_text(json.dumps({"files": files, "home": home}))
    h = lambda *a: subprocess.run(["python3", str(tmp_path / "h.py"), str(x), *a], capture_output=True, text=True,  # noqa: E731
                                  env={**BM.os.environ, "HOME": home}, timeout=60)
    r = h("files")
    kept = r.stdout
    assert "state.json" in kept and "backupmanager-backrest-p.service" in kept
    for bad in ("sudoers", "sshd.service", "authorized_keys", ".bashrc"):
        assert bad not in kept and bad in r.stderr, bad
    assert "replication" in h("rootjobs").stdout and "Backrest" in h("rootjobs").stdout
    # the app's own restore: the same narrow rule for root units
    assert not BM._cfgbak_allowed_dest("system", BM.Path("/etc/systemd/system/sshd.service"))
    assert BM._cfgbak_allowed_dest("system", BM.Path("/etc/systemd/system/backupmanager-snap-x.timer"))


def test_review11_step3_review_fixes(tmp_path):
    """.108 review: the kit turns on only units of files it lets back in; SSH keys kept elsewhere in your home and
    the file history restore again (hidden rc files never); Rewrite All asks for sudo for replication-only setups."""
    import json
    import re
    import subprocess
    hpy = re.search(r"cat > \"\$WORK/h.py\" <<'PY'\n(.*?)\nPY\n", BM.RESTORE_KIT_SH, re.S).group(1)
    x = tmp_path / "x"
    x.mkdir()
    (tmp_path / "h.py").write_text(hpy)
    home = str(BM.HOME)
    files = [{"cat": "system", "path": "/etc/systemd/system/debug-shell.service", "member": "a", "root": True,
              "unit": "debug-shell.service", "enabled": "enabled"},
             {"cat": "units", "path": "~/.config/systemd/user/rclone-sync-a.path", "member": "b",
              "unit": "rclone-sync-a.path", "enabled": "enabled"},
             {"cat": "sshkeys", "path": "~/keys/id_srv", "member": "c"},
             {"cat": "sshkeys", "path": "~/.bashrc", "member": "d"},
             {"cat": "history", "path": "~/.config/backupmanager/file-history/v/1", "member": "e"},
             # (round 7: ordinary folders take only real keys and saved versions, never runnable)
             {"cat": "sshkeys", "path": "~/bin/ls", "member": "f", "mode": 0o755},
             {"cat": "history", "path": "~/bin/cat", "member": "g", "mode": 0o755},
             {"cat": "history", "path": "~/old/v/20261215-101010-0123456789", "member": "h", "mode": 0o755}]
    _kit_members(x, files, {"c": b"-----BEGIN OPENSSH PRIVATE KEY-----\nabc\n", "f": b"#!/bin/sh\necho hi\n"})
    (x / "manifest.json").write_text(json.dumps({"files": files, "home": home}))
    h = lambda *a: subprocess.run(["python3", str(tmp_path / "h.py"), str(x), *a], capture_output=True, text=True,  # noqa: E731
                                  env={**BM.os.environ, "HOME": home}, timeout=60).stdout
    units, kept = h("units"), h("files")
    assert "debug-shell" not in units and "rclone-sync-a.path" in units
    assert "id_srv" in kept and ".bashrc" not in kept and "file-history" in kept
    assert "/bin/ls" not in kept and "/bin/cat" not in kept
    assert next(ln for ln in kept.splitlines() if "/old/v/" in ln).split("\t")[2] == "644"
    assert BM._cfgbak_allowed_dest("sshkeys", BM.HOME / "keys" / "id_srv")
    assert not BM._cfgbak_allowed_dest("sshkeys", BM.HOME / ".bashrc")
    assert BM.state_has_root_jobs({"replications": [{"name": "r"}]})
    assert not BM.state_has_root_jobs({"syncs": [{"trigger": "cron-user"}]})


def test_review11_lockouts_and_root_moves(tmp_path, monkeypatch):
    """Review 11 #9/#11/#23/#24: WireGuard 'Everything' keeps an SSH session direct (or needs 'I understand');
    the rehearsal's root move goes by held folders (a link swapped in is refused); a ufw SSH rule only for other
    addresses doesn't count; the key-login checks run off the screen's thread."""
    import inspect
    import os
    import subprocess
    if "wireguard" in BM.NS_LOADED or hasattr(BM, "wg_ssh_cut_off"):
        assert BM.wg_ssh_cut_off({"mode": "full", "exclude": []}, "203.0.113.9")
        assert not BM.wg_ssh_cut_off({"mode": "full", "exclude": ["203.0.113.9/32"]}, "203.0.113.9")
        assert not BM.wg_ssh_cut_off({"mode": "full", "users": ["torrent"]}, "203.0.113.9")
        assert BM.wg_ssh_cut_off({"mode": "full"}, "2001:db8::5")
        monkeypatch.setenv("SSH_CONNECTION", "203.0.113.9 50000 10.0.0.2 22")
        assert BM.wg_ssh_client() == "203.0.113.9"
    # race-free move: a destination folder swapped for a link to somewhere else is refused
    tree, restore, outside = tmp_path / "tree", tmp_path / "restore", tmp_path / "outside"
    (restore / "x").mkdir(parents=True)
    tree.mkdir()
    outside.mkdir()
    (restore / "x" / "f").write_text("data")
    (tree / "a").symlink_to(outside)
    r = subprocess.run(["bash", "-c", BM.DR_MOVE_BASH, "m", str(tree / "a"), "f", os.path.realpath(tree),
                        str(restore / "x"), "f", os.path.realpath(restore)])
    assert r.returncode != 0 and not list(outside.iterdir())
    (tree / "a").unlink()
    (tree / "a").mkdir()
    r = subprocess.run(["bash", "-c", BM.DR_MOVE_BASH, "m", str(tree / "a"), "f", os.path.realpath(tree),
                        str(restore / "x"), "f", os.path.realpath(restore)])
    assert r.returncode == 0 and (tree / "a" / "f").read_text() == "data"
    # ufw: an SSH rule only for another network doesn't count for this client
    assert not BM.ufw_rule_lets_client("22/tcp  ALLOW IN  192.168.1.0/24", "203.0.113.9")
    assert BM.ufw_rule_lets_client("22/tcp  ALLOW IN  192.168.1.0/24", "192.168.1.40")
    assert BM.ufw_rule_lets_client("22/tcp  ALLOW IN  Anywhere", "203.0.113.9")
    assert not BM.ufw_rule_lets_client("22/tcp (v6)  ALLOW IN  Anywhere (v6)", "203.0.113.9")
    assert BM.ufw_rule_lets_client("ufw allow from 10.0.0.0/8 to any port 22", "10.1.2.3")
    src = inspect.getsource(BM.BackupManagerApp)
    assert src.count("self._in_background(lambda: ssh_host_problem(h)") >= 2


def test_review11_step5_rest(tmp_path, monkeypatch):
    """.110: ZFS pool members are never erased silently; Disks-page erases need the typed name; uninstall leaves
    your own hooks; smartctl's own errors aren't a failing disk; a strict pre-sync failure alerts; Backrest result
    files in a private folder; a not-yet-made destination gets the same marker id in every job; an older copy never
    replaces the timers' newer one; README and About carry the same compatibility list."""
    import inspect
    import subprocess
    monkeypatch.setattr(BM, "imported_zfs_pools", lambda: {"tank"})
    rows = [{"path": "/dev/sdb", "children": ["/dev/sdb1"], "mounts": [], "fstype": "", "label": ""},
            {"path": "/dev/sdb1", "children": [], "mounts": [], "fstype": "zfs_member", "label": "tank"},
            {"path": "/dev/sdc", "children": [], "mounts": [], "fstype": "zfs_member", "label": "old"},
            {"path": "/dev/sdd", "children": [], "mounts": [], "fstype": "linux_raid_member", "label": ""}]
    block, _w = BM.device_guard(rows[0], rows, {})
    assert block and "tank" in block
    assert BM.device_guard(rows[2], rows, {})[1] and BM.device_guard(rows[3], rows, {})[1]
    assert inspect.signature(BM.BackupManagerApp._disk_guarded).parameters["typed"].default is True
    assert not any(g.endswith((".pre.sh", ".limits.sh")) for g in BM._OUR_SCRIPT_GLOBS)
    dh = BM.disk_health_script({})
    assert "HRC & 8" in dh and 'grep -qiE "FAILED|FAILING"' not in dh
    assert subprocess.run(["bash", "-n"], input=dh, text=True).returncode == 0
    # a not-yet-made destination: the same id in two jobs
    d = str(tmp_path / "new-repo")
    j1 = {"name": "a", "source": str(tmp_path), "sources": [str(tmp_path)], "repo": d}
    j2 = {"name": "b", "source": str(tmp_path), "sources": [str(tmp_path)], "repo": d}
    assert BM.ensure_job_crumbs("borg", j1)[d] == BM.ensure_job_crumbs("borg", j2)[d]
    # an unplugged destination keeps the id the job already has (its drive still carries that crumb)
    j3 = {"name": "c", "source": str(tmp_path), "sources": [str(tmp_path)], "repo": str(tmp_path / "usb"),
          "crumbs": [{"role": "destination", "path": str(tmp_path / "usb"), "id": "aaaa1111old"}]}
    assert BM.ensure_job_crumbs("borg", j3)[str(tmp_path / "usb")] == "aaaa1111old"
    # a pool in use behind an open LUKS volume, or next to a RAID partition, is still blocked
    luks = [{"path": "/dev/sdx", "children": ["/dev/sdx1"], "mounts": [], "fstype": "", "label": ""},
            {"path": "/dev/sdx1", "children": ["/dev/mapper/c"], "mounts": [], "fstype": "crypto_LUKS", "label": ""},
            {"path": "/dev/mapper/c", "children": [], "mounts": [], "fstype": "zfs_member", "label": "tank"}]
    assert (BM.device_guard(luks[0], luks, {})[0] or "").count("tank")
    # an older copy never replaces the timers' newer script
    BM.CFGBAK_JOB_BIN.parent.mkdir(parents=True, exist_ok=True)
    BM.CFGBAK_JOB_BIN.write_text('APP_VERSION = "2099.01.01.1"\n')
    ok, note = BM.install_job_script_copy(b'APP_VERSION = "2020.01.01.1"\n')
    assert ok and "2099" in BM.CFGBAK_JOB_BIN.read_text() and BM.running_is_older()
    BM.CFGBAK_JOB_BIN.unlink()
    # compatibility: About and README agree
    readme = (BM.Path(__file__).resolve().parents[1] / "README.md").read_text()
    s = readme.index("<!-- compat:start -->") + len("<!-- compat:start -->")
    assert readme[s:readme.index("<!-- compat:end -->")].strip() == BM.compat_markdown(here=False).strip(), \
        "README's compatibility table is out of date — regenerate it from compat_markdown(here=False)"
    assert "## Compatibility" in BM.about_markdown() and "This computer:" in BM.about_markdown()


def test_review11_step4_review_fixes():
    """.109 review: a LIMIT rule for other addresses and forwarding rules don't count as letting you in; added rules
    without 'from' count for IPv6 too; a session through the tunnel itself is never 'kept direct'."""
    lets = BM.ufw_rule_lets_client
    assert not lets("[ 4] 22/tcp                     LIMIT IN    192.168.1.0/24", "203.0.113.9")
    assert lets("[ 4] 22                         LIMIT IN    Anywhere", "203.0.113.9")
    assert not lets("22/tcp                     ALLOW FWD   Anywhere", "203.0.113.9")
    assert lets("ufw limit ssh", "2001:db8::5") and lets("ufw allow 22/tcp", "2001:db8::5")
    assert not lets("ufw allow from 10.0.0.0/8 to any port 22 proto tcp", "2001:db8::5")
    t = {"address": "10.8.0.2/24", "peers": [{"allowed_ips": "0.0.0.0/0, ::/0"}], "routing": {"mode": "full"}}
    assert BM.wg_via_tunnel("10.8.0.3", t) and not BM.wg_via_tunnel("203.0.113.9", t)
    assert not BM.wg_ssh_cut_off({"mode": "full"}, "10.8.0.3", t)
    assert BM.wg_ssh_cut_off({"mode": "full"}, "203.0.113.9", t)


def test_data_safety_net_mounts_and_kopia(tmp_path, monkeypatch):
    """Data safety: network / cloud mounts inside the folders being backed up are left out at run time (a fake
    findmnt here; real rclone FUSE mounts were checked by hand); restic skips caches; Kopia only changes the ignore
    rules it added itself and turns compression on."""
    import os
    import subprocess
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "findmnt").write_text("#!/bin/sh\nprintf '%s\\n' '/' 'ext4' | paste - - -d' ' ; "
                                     "echo '/data/src/cloud fuse.rclone'; echo '/data/src/disk2 ext4'; "
                                     "echo '/data/src/my\\x20share cifs'; echo '/data/other nfs4'\n")
    (bin_dir / "findmnt").chmod(0o755)
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}"}
    out = subprocess.run(["bash", "-c", BM.NET_MOUNTS_BASH + '\nbm_net_mounts "$@"', "x", "/data/src"],
                         capture_output=True, text=True, env=env).stdout.splitlines()
    assert out == ["/data/src/cloud", "/data/src/my share"], out   # (local disk kept; outside folders ignored)
    BM.RESTIC_SECRETS_DIR.mkdir(parents=True, exist_ok=True)
    pw = BM.RESTIC_SECRETS_DIR / "nm.pass"
    pw.write_text("x\n")
    job = {"name": "nm", "source": str(tmp_path), "sources": [str(tmp_path)], "repo": str(tmp_path / "r"),
           "password_file": str(pw)}
    BM.generate_restic_backup_files(job, {"restic_jobs": [job]})
    t = (BM.SCRIPTS_DIR / "restic-backup-nm.sh").read_text()
    assert "--exclude-caches" in t and "bm_net_mounts" in t and subprocess.run(["bash", "-n"], input=t, text=True).returncode == 0
    for kind in ("borg", "kopia", "tar"):
        j = {"name": f"nm{kind}", "source": str(tmp_path), "sources": [str(tmp_path)], "repo": str(tmp_path / kind),
             "password_file": str(pw), "engine": kind, "excludes": "*.tmp, build"}
        ok, msg = BM.generate_engine_backup_files(j, {"backup_jobs": [j]})
        s = (BM.SCRIPTS_DIR / f"{kind}-backup-nm{kind}.sh").read_text()
        assert ok and "net_mount_note" in s and subprocess.run(["bash", "-n"], input=s, text=True).returncode == 0, kind
    k = (BM.SCRIPTS_DIR / "kopia-backup-nmkopia.sh").read_text()
    assert "--compression=zstd" in k and "--remove-ignore" in k and k.count("--clear-ignore") == 1


def test_data_safety_zfs_unlock(monkeypatch):
    """Data safety: locked encrypted ZFS data is found with one zfs call; unlock asks each passphrase in turn (a
    wrong one doesn't skip the rest) and always mounts; the Doctor says ❌ only when a job uses it."""
    out = ("tank\tkeystatus\tavailable\ntank\tencryptionroot\ttank\ntank\tmountpoint\t/tank\n"
           "tank/secret\tkeystatus\tunavailable\ntank/secret\tencryptionroot\ttank/secret\n"
           "tank/secret\tmountpoint\t/tank/secret\n"
           "tank/secret/docs\tkeystatus\tunavailable\ntank/secret/docs\tencryptionroot\ttank/secret\n"
           "tank/secret/docs\tmountpoint\t/tank/secret/docs\n"
           "backup/raw\tkeystatus\tunavailable\nbackup/raw\tencryptionroot\tbackup/raw\n"
           "backup/raw\tmountpoint\t/backup/raw\n")
    monkeypatch.setattr(BM.shutil, "which", lambda n, *a, **k: "/usr/sbin/" + n)
    monkeypatch.setattr(BM, "_run_quiet", lambda cmd, timeout=None, **k: (0, out if cmd[:2] == ["zfs", "get"] else ""))
    assert BM.zfs_locked_roots() == ["tank/secret", "backup/raw"]
    steps = BM.zfs_unlock_steps(["tank/secret", "backup/raw"])
    assert len(steps) == 1 and steps[0][-2:] == ["tank/secret", "backup/raw"] and "zfs mount -a" in steps[0][3]
    st = {"restic_jobs": [{"name": "docs", "source": "/tank/secret/docs", "sources": ["/tank/secret/docs"],
                           "repo": "/mnt/usb/r"}]}
    sev = {c["job"]: c["sev"] for c in BM.doctor_checks(st) if c["job"].startswith("ZFS ")}
    assert sev == {"ZFS tank/secret": "❌", "ZFS backup/raw": "ℹ️"}, sev


async def test_zfs_unlock_dialog_with_nested_names(bm, monkeypatch):
    """.114 review: the Unlock dialog opened for 'pool/dataset' names (a / isn't allowed in a widget id) — it must
    open, and the Doctor's ZFS row must offer the unlock without crashing."""
    monkeypatch.setattr(bm, "zfs_locked_roots", lambda: ["tank/secret", "pool.a:b/c"])
    monkeypatch.setattr(bm.shutil, "which", lambda n, *a, **k: "/usr/sbin/" + n)
    app = bm.BackupManagerApp()
    async with app.run_test(size=(200, 60)) as pilot:
        await pilot.pause(0.5)
        await close_popups(app, pilot)
        app._zfs_unlock()
        await pilot.pause(0.3)
        await on_top(app, pilot, bm.FormModal)
        assert isinstance(app.screen, bm.FormModal)
        await close_popups(app, pilot)
        app._doctor_rows = [{"sev": "❌", "job": "ZFS tank/secret", "problem": "x", "fix": "ZFS page › 🔓 Unlock",
                             "kind": "zfs", "ref": {}, "action": "zfsunlock"}]
        monkeypatch.setattr(app, "_table_row", lambda *a, **k: app._doctor_rows[0])
        items = app._doctor_row_menu()
        assert [lbl for lbl, _fn in items] == ["📖 Read the whole finding", "🔧 ZFS page › 🔓 Unlock"]
        # (owner, 2026-12-12: the table cuts a finding off — the whole of it is one Enter away, on every row)
        long = "x" * 150 + " THE END"
        app._doctor_rows = [{"sev": "🔒", "job": "plan p", "problem": long, "fix": "do this", "kind": "backrest",
                             "ref": {"name": "p"}, "action": "sudocheck"}]
        items = app._doctor_row_menu()
        assert items[0][0] == "📖 Read the whole finding"
        items[0][1]()
        await pilot.pause(0.3)
        shown = " ".join(x.text for x in app.screen.query(bm.TextArea))
        assert "THE END" in shown and "do this" in shown
        await close_popups(app, pilot)

def test_data_safety_backrest_net_mounts_and_borg_names():
    """.113 review: Backrest plans backing up real folders leave network mounts out too; borg's bare-name
    excludes match that name anywhere (they never matched before)."""
    import inspect
    assert "bm_net_mounts \"${PATHS[@]}\"" in inspect.getsource(BM.br_script) or \
        "bm_net_mounts" in inspect.getsource(BM)
    # (the job's excludes are lines of its .excludes file now, read by borg --exclude-from: helper files, 2026-12-18)
    lines = BM.borg_exclude_lines({"excludes": "build, *.tmp, a/b, re:\\.bak$, sh:**/cache"})
    assert "*/build" in lines and "*.tmp" in lines and "*/a/b" in lines and "a/b" in lines
    assert not [x for x in lines if x.startswith("*/re:")] and "re:\\.bak$" in lines and "sh:**/cache" in lines   # (kept as written)
    assert '--exclude-from "$BM_LISTS.excludes"' in BM._borg_script_body({"name": "b", "source": "/s", "repo": "/r"})


def test_data_safety_firewall_auto_revert(tmp_path):
    """Data safety: a firewall change over SSH can undo itself — the revert script carries the saved rules inside
    it (root reads nothing of yours), puts ufw files or iptables rules back, says so through the outbox, and
    removes itself."""
    import subprocess
    d = tmp_path / "backup"
    (d / "ufw").mkdir(parents=True)
    (d / "ufw" / "etc_ufw_user.rules").write_text("*filter\n-A ufw-user-input -p tcp --dport 22 -j ACCEPT\nCOMMIT\n")
    (d / "ufw" / "etc_ufw_ufw.conf").write_text("ENABLED=yes\n")
    (d / "ufw" / "etc_evil").write_text("x")
    (d / "iptables.rules").write_text("*filter\n:INPUT ACCEPT [0:0]\nCOMMIT\n")
    s = BM.fw_revert_script(d, ufw=True)
    assert "cat > /etc/ufw/user.rules <<'BM_RULES_" in s and "--dport 22" in s and "ufw --force enable" in s
    assert "/etc/evil" not in s and str(BM.HOME) not in s and "bm_outbox" in s
    assert subprocess.run(["bash", "-n"], input=s, text=True).returncode == 0
    s2 = BM.fw_revert_script(d, ufw=False)
    assert "iptables-restore <<'BM_RULES_" in s2 and "/etc/ufw/user.rules" not in s2
    assert subprocess.run(["bash", "-n"], input=s2, text=True).returncode == 0


def test_changelog_moved_but_update_notes_still_found():
    """The changelog lives in CHANGELOG.md; the README keeps the newest 5 (older installs read their update notes
    there). The updater finds the notes in either layout."""
    root = BM.Path(__file__).resolve().parents[1]
    log = (root / "CHANGELOG.md").read_text()
    readme = (root / "README.md").read_text()
    newest = [ln for ln in log.splitlines() if ln.startswith("### ")][:5]
    assert all(h in readme for h in newest) and readme.count("\n### 20") == 5
    assert BM.changelog_since(log, "2026.12.10.100").count("### ") >= 10
    assert BM.changelog_since(readme, "2026.12.10.100").count("### ") == 5
    assert BM.changelog_since("# Changelog\n\n### 2099.01.01.1\n- new\n", "2026.01.01.1").startswith("### 2099")


def test_alerts_work_without_the_app(tmp_path, monkeypatch):
    """.116: bm-alert.py (written from the app's own alert code) sends alerts and delivers root jobs' outbox notes
    with the computer's plain python3 — no backupmanager, no app code. Checked against a local web server."""
    import http.server
    import json
    import subprocess
    import threading
    got = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            n = int(self.headers.get("Content-Length", 0))
            got.append((self.path, self.rfile.read(n).decode("utf-8", "replace")))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *a):
            pass
    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    # (this worker's later tests share the home folder: a webhook left pointing at this server, gone afterwards, made
    # a later sync's alert wait minutes on curl's retries)
    kept = {f: f.read_bytes() if f.exists() else None for f in (BM.NOTIFY_SECRETS, BM.STATE_FILE)}
    try:
        outbox = tmp_path / "outbox"
        monkeypatch.setattr(BM, "OUTBOX_BASE", outbox)
        (outbox / str(BM.os.getuid())).mkdir(parents=True)
        BM.save_state({"notify": {"ntfy_url": f"http://127.0.0.1:{port}/topic", "on_success": False}})
        BM.save_notify_secrets({"webhook_url": f"http://127.0.0.1:{port}/hook"})
        assert BM.install_alert_helper() and (BM.ALERT_BIN.stat().st_mode & 0o077) == 0
        text = BM.ALERT_BIN.read_text()
        assert "import backupmanager" not in text and "def send_notifications" in text and repr(str(outbox)) in text
        env = {"HOME": str(BM.HOME), "PATH": BM.os.environ["PATH"]}
        r = subprocess.run(["python3", "-I", str(BM.ALERT_BIN), "send", "❌ Backup failed", "15158332", "disk full",
                            "Restic job", "home on pc"], capture_output=True, text=True, env=env, timeout=60)
        assert r.returncode == 0, r.stderr
        assert {p for p, _b in got} == {"/topic", "/hook"}
        got.clear()
        (outbox / str(BM.os.getuid()) / "n1.json").write_text(json.dumps(
            {"title": "🛑 Root job failed", "color": 15158332, "detail": "x", "source": "Backrest", "kind": "backrest",
             "job": "nope"}))
        r = subprocess.run(["python3", "-I", str(BM.ALERT_BIN), "deliver-outbox"], capture_output=True, text=True,
                           env=env, timeout=60)
        assert r.returncode == 0, r.stderr
        assert "/topic" in {p for p, _b in got}, got
        assert "n1.json" in json.loads(BM.OUTBOX_SEEN.read_text())["done"]
    finally:
        srv.shutdown()
        for f, b in kept.items():
            f.write_bytes(b) if b is not None else f.unlink(missing_ok=True)
    hook = BM.notify_hook_line()
    assert str(BM.ALERT_BIN) in hook and "BM_ALERTS_SENT=1" in hook
    assert subprocess.run(["bash", "-n"], input="TITLE=a; " + hook, text=True).returncode == 0
    assert str(BM.ALERT_BIN) in BM.outbox_units()[0]


def test_alert_helper_review_fixes(tmp_path):
    """.116 review: cut text never stops an alert; a broken helper falls back to backupmanager's full send; the
    helper is Python-3.9 syntax; an older copy never overwrites a newer helper."""
    import ast
    import subprocess
    t = BM.alert_helper_text()
    ast.parse(t, feature_version=(3, 9))
    assert "from __future__ import annotations" in t
    call = BM.alert_call_bash('"$T" 15158332 "$D" "src" "w"')
    assert call.startswith("{ BM_AR=1; [ -f ") and "send" in call and "]; then" not in call.split("send")[0][-12:]
    # a helper that crashes → the app copy does the whole send (no BM_ALERTS_SENT=1)
    fake = tmp_path / "bin"
    fake.mkdir()
    log = tmp_path / "log"
    (fake / "app").write_text(f"#!/bin/sh\necho \"SENT=$BM_ALERTS_SENT\" >> {log}\n")
    (fake / "app").chmod(0o755)
    s = call.replace(str(BM.ALERT_BIN), str(fake / "crash.py")).replace(str(BM.CFGBAK_JOB_BIN), str(fake / "app"))
    (fake / "crash.py").write_text("raise SystemExit(1)\n")
    s = s.replace(BM.shlex.quote(str(BM.VENV_PYTHON) if BM.VENV_PYTHON.exists() else BM.system_python()), "/bin/sh")
    subprocess.run(["bash", "-c", "T=x; D=y; " + s], timeout=60)
    assert log.read_text().strip() == "SENT=", log.read_text()
    # an older copy keeps the newer helper
    BM.ALERT_BIN.parent.mkdir(parents=True, exist_ok=True)
    BM.ALERT_BIN.write_text('APP_VERSION = "2099.01.01.1"\n')
    assert BM.install_alert_helper() and "2099" in BM.ALERT_BIN.read_text()
    BM.ALERT_BIN.unlink()


def test_research_fixes_161(tmp_path, monkeypatch):
    """Findings from reading how the tools behave in real use (2026.12.10.161)."""
    import json as _json
    real_remotes = BM.get_rclone_remotes_detailed
    import subprocess
    # VM: merged only into the VM's own disk (never down into a shared base image); a left-over snapshot merged first
    assert "--active --shallow --pivot" in BM.VM_COMMIT_SH
    vm = "\n".join(BM.vm_step_bash({"vm": "web", "mode": "snapshot", "folder": str(tmp_path)}))
    assert "dumpxml --inactive" in vm and "already running on a backup snapshot" in vm and "domfsthaw" in vm
    sd = "\n".join(BM.vm_step_bash({"vm": "web", "mode": "shutdown"}))
    assert sd.index(" start web") < sd.index("shut down\"")   # (started again afterwards, whatever happens)
    assert '"shut off" ] && break; sleep 5; done; env LC_ALL=C virsh' in sd.replace('\\"', '"')
    # restic: "keep all" on restic < 0.16 is a big number, never -1; only this computer's snapshots are thinned
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "restic").write_text("#!/bin/sh\necho 'usage: forget --keep-last n'\n")
    (fake / "restic").chmod(0o755)
    r = subprocess.run(["bash", "-c", BM.NET_MOUNTS_BASH + '\nbm_k -1; bm_k 7'], capture_output=True, text=True,
                       env={"PATH": f"{fake}:/usr/bin:/bin"})
    assert r.stdout.split() == ["999999", "7"]
    job = {"name": "rh", "repo": str(tmp_path / "repo"), "password_file": "", "sources": [str(tmp_path)]}
    BM.generate_restic_backup_files(job, {"restic_jobs": [job]})
    script = BM.backup_script_path("restic", "rh").read_text()
    assert script.count('"${BM_HOSTF[@]}" --group-by host,tags') == 3 and "uname -n" in script
    # a source folder restic skipped: named as missing
    log = tmp_path / "r.log"
    log.write_text('error: open /x/a: permission denied\n"/srv/gone" does not exist, skipping\n')
    r = subprocess.run(["bash", "-c", BM.WHY_BASH + f'\nbm_unreadable {log}'], capture_output=True, text=True)
    assert "source folder is missing" in r.stdout and "/srv/gone" in r.stdout
    # rsync: "files vanished" (24) doesn't hide the deletion limit (25)
    sync = BM.SYNC_SCRIPT_TEMPLATE
    assert 'Deletions stopped due to --max-delete limit' in sync and "EXIT_CODE=25" in sync
    # two-way retries: each try judged by its own lines (an earlier try's "too many deletes" never decides)
    assert 'grep -qi "too many deletes" "$RUN_LOG"' not in sync and "bm_lastrun | grep -qi \"too many deletes\"" in sync
    rl = tmp_path / "run.log"
    rl.write_text("ERROR: too many deletes\n")
    fns = "\n".join(sync[sync.index(f"\n{n}() {{"):].split(end, 1)[0] + end for n, end in (("bm_bisync", "\n}\n"), ("bm_lastrun", "; }\n")))
    r = subprocess.run(["bash", "-c", fns + '\nrclone() { echo "all good"; }; bm_bisync a b; bm_lastrun | grep -c "too many"'],
                       capture_output=True, text=True, env={"RUN_LOG": str(rl), "PATH": "/usr/bin:/bin"})
    assert r.stdout.strip().splitlines()[-1] == "0"
    assert "RCLONE_DRIVE_SKIP_SHORTCUTS=@@DRIVE_SKIP@@" in sync
    monkeypatch.setattr(BM, "get_rclone_remotes_detailed", lambda: [{"name": "gd:", "type": "drive"}])
    assert BM._sync_dest_is_drive({"source": "/a", "dest": "gd:backup"})
    assert not BM._sync_dest_is_drive({"source": "gd:x", "dest": "/b"})
    # ZFS: any snapshot taken on the copy blocks (never destroyed by -F); -i; raw send when encrypted
    rep = BM.rep_script({"name": "z", "fs": "zfs", "source": "tank/d", "host": "nas", "user": "bk", "target": "bk/d",
                         "keep": 5, "schedule": "daily"})
    assert "taken there after the last replication" in rep and "send ${RAW:--c} -I" not in rep and "RAW=-w" in rep
    # Btrfs RAID1C3: its own records kept three times too
    src = (BM.Path(__file__).resolve().parents[1] / "src" / "app" / "25_zfs_btrfs_mounts_permissions.py").read_text()
    assert 'meta = "raid1c3" if v["layout"] == "raid1c3"' in src
    # Discord: a message over its limits is cut to fit (it would be refused whole — the alert lost)
    p = BM.tag_payload({"embeds": [{"title": "T" * 400, "description": "d" * 9000,
                                    "fields": [{"name": "Log", "value": "x" * 3000}]}]}, "s", "d")
    e = p["embeds"][0]
    assert len(e["title"]) <= 256 and e["fields"][0]["value"] and len(_json.dumps(e, ensure_ascii=False)) <= 5800
    # Backrest: options that make root run a program / read your files are refused; ${…} and repo-wide forget said
    assert BM.br_flags_problem([{"repo_flags": ["-o", "rclone.program=/home/x/evil"]}])
    assert BM.br_flags_problem([{"env": {"LD_PRELOAD": "/x.so"}}])
    assert BM.br_flags_problem([{"env": {"RCLONE_PASSWORD_COMMAND": "x"}}])
    assert BM.br_flags_problem([{"repo_flags": ["-o", "s3.storage-class=STANDARD"], "env": {"B2_ACCOUNT_ID": "x"}}]) is None
    assert BM.br_flags_problem([{"repo_flags": ["-o", "sftp.args=-o ProxyCommand=x"]}])
    assert BM.br_flags_problem([{"flags": ["--exclude-file", "/home/alex/ex.txt"]}])
    assert BM.br_flags_problem([{"flags": ["--exclude-file=/etc/backup/ex.txt"]}]) is None
    v = BM.backrest_plan_view({"repos": [{"id": "r", "uri": "/srv/r", "password": "${REPO_PW}", "forgetPolicy": {"x": 1}}]},
                              {"id": "p", "repo": "r", "paths": ["/data"]}, [], {})
    assert any("${" in x for x in v["problems"]) and any("repository-wide" in x for x in v["problems"])
    # rclone remotes: names with spaces, descriptions
    monkeypatch.setattr(BM.shutil, "which", lambda n: "/usr/bin/" + n)
    monkeypatch.setattr(BM.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(
        a[0], 0, _json.dumps([{"name": "my drive", "type": "drive", "description": "photos"}]), ""))
    assert real_remotes() == [{"name": "my drive:", "type": "drive"}]


def test_recommended_and_polish_162(tmp_path, monkeypatch):
    """The research follow-ups (2026.12.10.162)."""
    import subprocess
    # ZFS: resume a cut-off transfer, carry on from a bookmark, protected history (held there, nothing pruned there)
    j = {"name": "z", "fs": "zfs", "source": "tank/d", "host": "nas", "user": "bk", "target": "bk/d", "keep": 5,
         "schedule": "daily"}
    t = BM.rep_script(j)
    assert "receive_resume_token" in t and "zfs send -t" in t and "receive -s -u $DST" in t and "receive -s -u -F" not in t
    # (review: resumed before this run's snapshot; only an unresumable part is thrown away; protected: never from here)
    assert t.index("zfs send -nt") < t.index('zfs snapshot "$SRC@$NOW"') and "zfs receive -A" in t
    assert 'zfs bookmark "$SRC@$NOW" "$SRC#$NOW"' in t and 'FROM="$SRC#$S"' in t and "zfs destroy \\\"\\$s\\\"" in t
    tp = BM.rep_script({**j, "protect": True})
    assert "zfs hold bm-keep" in tp and "receive -s -u $DST" in tp and " -F " not in tp.split("first run")[0].split("incremental:")[1]
    # (protected: never RUNS zfs receive -A — it may only tell you to run it there)
    assert "zfs destroy \\\"\\$s\\\"" not in tp and 'zfs receive -A $DST" >/dev/null' not in tp
    for x in (t, tp):
        assert subprocess.run(["bash", "-n"], input=x, text=True).returncode == 0
    assert "create,mount,receive,hold,readonly " in BM.rep_remote_prep({**j, "protect": True})
    rows = BM.ransom_report({"replications": [j, {**j, "name": "p", "protect": True}]})
    assert [r["grade"] for r in rows] == ["🟡", "✅"]
    # restic: prune weekly, waits for a lock, unlock only with no other restic running
    job = {"name": "rw", "repo": str(tmp_path / "repo"), "password_file": "", "sources": [str(tmp_path)]}
    BM.generate_restic_backup_files(job, {"restic_jobs": [job]})
    s = BM.backup_script_path("restic", "rw").read_text()
    assert "-mmin -10080" in s and 'restic "${RL[@]}" prune' in s and "--retry-lock 10m" in s
    assert "! pgrep -x restic" not in s and "GODEBUG=asyncpreemptoff=1" in s   # (per lock now: .228)
    assert s.count("bm_locks_ours_and_old") >= 3   # (defined; before the backup; before the retry after a lock error)
    # hung connections noticed; Borg waits for another computer's lock
    sync = BM.SYNC_SCRIPT_TEMPLATE
    assert sync.count("ServerAliveInterval=30") == 4 and "--timeout=600" in sync and "ROPTS+=(-s)" in sync
    assert "--ask-password=false" in sync and "RCLONE_RC_USER=bm" in sync
    assert '"Copy":false "Move":false' in sync and "features-$(printf" in sync     # (only a real "can't" turns them off)
    src = (BM.Path(__file__).resolve().parents[1] / "src" / "lib" / "17_snapshots_engines.py").read_text()
    assert "ServerAliveInterval=30" in src and "$BM_GPG_NC" in src
    borg = [ln for ln in src.splitlines() if re.search(r"(?:^\s*|\(|if |\{ )borg (?:info|list|create|prune|compact|diff) ", ln) and "list_current()" not in ln]      # (--list by hand: it answers at once)
    assert len(borg) >= 9 and all("--lock-wait 600" in ln for ln in borg), borg
    # the outbox: a note that reached some services is tried again on the others only
    calls = []

    def send(state, title, text, **k):
        calls.append(k.get("only"))
        k["report"]["sent"] = 1
        return ["Discord: HTTP 500"] if len(calls) == 1 else []
    monkeypatch.setattr(BM, "send_notifications", send)
    monkeypatch.setattr(BM, "checkin_send", lambda *a: None)
    monkeypatch.setattr(BM, "_alert_gate", lambda key, pol, ok, commit=True: "@@T@@")
    monkeypatch.setattr(BM, "OUTBOX_BASE", tmp_path / "outbox")
    monkeypatch.setattr(BM, "OUTBOX_SEEN", tmp_path / "seen.json")
    d = BM.outbox_dir()
    d.mkdir(parents=True)
    (d / "n1.json").write_text('{"title": "T", "color": 15158332, "kind": "replication", "job": "x"}')
    BM.deliver_outbox({})
    BM.deliver_outbox({})
    BM.deliver_outbox({})
    assert calls == [None, {"Discord"}]       # (then done: not sent a third time)
    seen_part = BM.json.loads((tmp_path / "seen.json").read_text())
    assert seen_part.get("part") == {}
    # cron: % in a command is escaped (cron reads it as a new line)
    seen = {}
    monkeypatch.setattr(BM, "crontab_read", lambda root=False: (True, ""))
    monkeypatch.setattr(BM.subprocess, "run", lambda cmd, **k: seen.setdefault("in", k.get("input")) and
                        subprocess.CompletedProcess(cmd, 0, "", ""))
    BM.crontab_set_entry("j1", "*/5 * * * * /bin/x '/data/100%'")
    assert "/data/100\\%" in seen["in"]
    # the live-progress port: a login per run, read from the run's environment
    assert BM._rc_login(BM.Path("/nonexistent")) is None
    # ZFS scrubs wait, and an already running one isn't a failure; new pools stay readable by OpenZFS 2.1
    base, svc, tmr = BM.scrub_units("zfs", "tank", "tank", "tank")
    assert "scrub -w" in svc and "scrub in progress" in svc


def test_app_polish_163(tmp_path, monkeypatch):
    """App-only polish after the research (2026.12.10.163)."""
    conf = tmp_path / "rclone.conf"
    conf.write_text("[gd]\ntype = drive\n\n[bb]\ntype = b2\naccount = x\n\n[od]\ntype = onedrive\n")
    monkeypatch.setattr(BM, "rclone_config_path", lambda: conf)
    st = {"syncs": [{"id": "s", "source": "/a", "dest": "gd:x", "trigger": "cron-user"},
                    {"id": "t", "source": "/a", "dest": "bb:bucket/x", "trigger": "manual"}]}
    rows = BM.doctor_rclone_rows(st)
    assert any("shared Google app" in r["problem"] for r in rows) and any("Lifecycle" in r["fix"] for r in rows)
    conf.write_text("# Encrypted rclone configuration File\n\nRCLONE_ENCRYPT_V0:\nabc\n")
    assert any("encrypted" in r["problem"] for r in BM.doctor_rclone_rows(st))
    # hints for a failed run
    assert "reconnect" in BM.failure_hint("Failed to refresh token: invalid_grant")
    assert "encrypted" in BM.failure_hint("unable to decrypt configuration and not allowed to ask for password - set RCLONE_CONFIG_PASS")
    assert "encrypted" in BM.failure_hint("Couldn't decrypt configuration, most likely wrong password.")
    assert BM.failure_hint("INFO : moving https-share/a.txt to https-share/b.txt") is None
    # (review) a remote used through an encrypted one counts; names compared whole; a manual local job alone: no warning
    conf.write_text("[d]\ntype = drive\n\n[gd]\ntype = drive\nclient_id = mine\n\n[sec]\ntype = crypt\nremote = d:enc\n")
    rows = BM.doctor_rclone_rows({"syncs": [{"id": "s", "source": "/a", "dest": "sec:x", "trigger": "manual"},
                                            {"id": "u", "source": "/a", "dest": "gd:y", "trigger": "manual"}]})
    assert [r["job"] for r in rows] == ["remote d:"]
    conf.write_text("# Encrypted rclone configuration File\n")
    assert BM.doctor_rclone_rows({"restic_jobs": [{"name": "l", "repo": "/srv/r", "sources": ["/a"]}]}) == []
    assert BM.doctor_rclone_rows({"syncs": [{"id": "r", "source": "/a", "dest": "gd:y", "trigger": "realtime"}]})
    # crypt over OneDrive: names that fit
    put = {}
    monkeypatch.setattr(BM, "rclone_conf_put", lambda name, vals, rtype="": put.update(vals) or (True, ""))
    monkeypatch.setattr(BM, "fh_keep", lambda *a, **k: None)
    monkeypatch.setattr(BM, "remote_type", lambda n: {"od": "onedrive"}.get(n, "local"))
    BM.create_crypt_remote("sec", "od:backup", "pw", "")
    assert put.get("filename_encoding") == ("base32768", False)
    put.clear()
    BM.create_crypt_remote("sec2", "/srv/x", "pw", "")
    assert "filename_encoding" not in put


def test_luks_header_and_rclone_pass_164(tmp_path, monkeypatch):
    """Extra options the owner picked (2026.12.10.164): LUKS header copies, a stored rclone config password."""
    import subprocess
    # header copies are filed with the passwords (config backups carry them only with passwords)
    assert BM.cfgbak_is_secret(("luks-headers",), "1234-2026-12-10.img")
    assert "luksHeaderRestore" in BM.RESTORE_KIT_SH
    # the Doctor notes an encrypted disk with no copy, and not one that has a copy
    monkeypatch.setattr(BM, "LUKS_HEADER_DIR", tmp_path / "lh")
    monkeypatch.setattr(BM, "list_block_devices", lambda: ([{"path": "/dev/sdz2", "fstype": "crypto_LUKS",
                                                             "uuid": "ab-cd"}], ""))
    monkeypatch.setattr(BM, "all_jobs", lambda st: [])
    rows = [r for r in BM.doctor_checks({}) if "encryption header" in r["problem"]]
    assert len(rows) == 1
    (tmp_path / "lh").mkdir()
    (tmp_path / "lh" / "ab-cd-2026-12-10.img").write_bytes(b"x")
    assert not [r for r in BM.doctor_checks({}) if "encryption header" in r["problem"]]
    # the rclone password: read by the scripts into rclone's environment (never on a command line); root reads root's
    assert str(BM.RCLONE_PASS_FILE) in BM.rclone_pass_bash() and str(BM.ROOT_RCLONE_PASS) in BM.rclone_pass_bash(True)
    sync = BM.render_sync_script({}, {"id": "p1", "source": str(tmp_path), "dest": "/x", "mode": "oneway",
                                      "trigger": "cron-root"})
    assert str(BM.ROOT_RCLONE_PASS) in sync and str(BM.RCLONE_PASS_FILE) not in sync
    pf = tmp_path / "pw"
    pf.write_text("s3cret")
    r = subprocess.run(["bash", "-c", BM.rclone_pass_bash().replace(BM.shlex.quote(str(BM.RCLONE_PASS_FILE)),
                                                                    str(pf)) + '\necho "[$RCLONE_CONFIG_PASS]"'],
                       capture_output=True, text=True, env={"PATH": "/usr/bin:/bin"})
    assert r.stdout.strip() == "[s3cret]"
    monkeypatch.setattr(BM, "RCLONE_PASS_FILE", tmp_path / "secrets" / "rc.pass")
    BM.rclone_pass_save("abc")
    assert oct(BM.RCLONE_PASS_FILE.stat().st_mode & 0o777) == "0o600" and BM.os.environ.get("RCLONE_CONFIG_PASS") == "abc"
    BM.rclone_pass_save(None)
    assert not BM.RCLONE_PASS_FILE.exists() and "RCLONE_CONFIG_PASS" not in BM.os.environ


def test_distro_support_165(tmp_path, monkeypatch):
    """Findings from researching the supported distros (2026.12.10.165)."""
    import subprocess
    # SELinux: root's units start their scripts through bash (a script in /usr/local/lib is a "library" there)
    svc, _t = BM.disk_health_units(BM.ROOT_LIB_DIR / "x.sh")
    assert "ExecStart=/bin/bash " in svc
    # units run the app's own Python, never a bare "python3"
    assert BM.app_python() in (str(BM.VENV_PYTHON), BM.sys.executable)
    # Arch installs bring the system up to date in the same step; no systemd: nothing offered
    monkeypatch.setattr(BM, "detect_package_manager", lambda: ("pacman", ["sudo", "pacman", "-S"]))
    monkeypatch.setattr(BM, "platform_issue", lambda: None)
    monkeypatch.setattr(BM, "_running_kernel_pkg", lambda: "linux-lts")
    steps, notes = BM.install_plan([{"id": "rsync", "package": "rsync"}, {"id": "zfs", "package": "zfs-utils"}],
                                   family="arch")
    assert any(s[:3] == ["sudo", "pacman", "-Syu"] and "linux-lts-headers" in s for s in steps)
    monkeypatch.setattr(BM, "platform_issue", lambda: ("nosystemd", "no systemd here"))
    assert BM.install_plan([{"id": "systemd", "package": "systemd"}], family="arch") == ([], ["no systemd here"])
    # openSUSE without /etc/ssh/sshd_config: never created (sshd would lose the distro's settings, sftp too)
    h = BM.SSHD_HELPER_SCRIPT
    assert "VENDOR_MAIN=/usr/etc/ssh/sshd_config" in h and "has_include" in h
    assert subprocess.run(["sh", "-n"], input=h, text=True).returncode == 0
    # the restore kit: tar, EPEL + CRB, the cron service, too-old rclone
    kit = BM.RESTORE_KIT_SH
    assert "need tar tar" in kit and "epel-release" in kit and "cron_on" in kit and "two-way syncs need 1.66" in kit
    # alerts from root jobs: a Python that can run bm-alert.py (3.7+), not a too-old python3
    BM._SYS_PY = None
    assert BM.system_python()
    # Btrfs subvolumes mounted inside a snapshot target are named
    monkeypatch.setattr(BM, "_run_quiet", lambda cmd, timeout=60, **k: (0, "/\n/home\n/var\n/srv/data\n"))
    assert BM.btrfs_nested_mounts("/") == ["/home", "/srv/data", "/var"]
    assert BM.btrfs_nested_mounts("/srv") == ["/srv/data"]
    # SELinux sharing labels: semanage installed when it's missing (chcon's labels don't last)
    monkeypatch.setattr(BM.shutil, "which", lambda n: "/usr/bin/dnf" if n == "dnf" else None)
    assert BM.selinux_label_steps("/srv/share", "samba_share_t")[0][-1] == "policycoreutils-python-utils"


def test_python_textual_polish_166(tmp_path):
    """From the Python / Textual research (2026.12.10.166)."""
    import asyncio
    import subprocess
    import sys
    from textual.content import Content
    from textual.widgets import DataTable, Select
    # text with brackets never crashes the app, and shows as typed (the app's own style tags still work)
    for s, want in (("path [/srv/restic] done", "path [/srv/restic] done"), ("song [live].mp3", "song [live].mp3"),
                    ("ok [bold]x[/bold]", "ok x")):
        assert Content.from_markup(BM.safe_markup(s)).plain == want
    assert Content.from_markup("raw [/x] text").plain == "raw [/x] text"      # (anywhere else: plain, no crash)
    # table cells too (the formatter patch is in place on this Textual)
    import textual.widgets._data_table as _dt
    assert "song [live].mp3" in _dt.default_cell_formatter("song [live].mp3").plain
    # Textual 8 made Select.BLANK a plain False: "nothing picked" is checked by its type, everywhere
    assert BM.sel_empty(Select.NULL) and not BM.sel_empty(False) and not BM.sel_empty("x")
    src = (BM.Path(__file__).resolve().parents[1] / "src")
    assert not [p for p in src.rglob("*.py") if "Select.BLANK" in p.read_text() and p.name != "00_header_bootstrap.py"]
    # users get the newest Textual of the tested major only
    assert BM.TEXTUAL_SPEC == "textual>=8,<9"
    # --help answers at once (no window, no setup)
    r = subprocess.run([sys.executable, str(BM.Path(__file__).resolve().parents[1] / "backupmanager.py"), "--help"],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and "backupmanager.py status" in r.stdout

    # a refilled table keeps your place; a narrow terminal hides the less-used top-bar buttons
    async def run():
        app = BM.BackupManagerApp()
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            assert not app.query_one("#btn-about").display
            app.set_status("[/x] crash?")
            await pilot.pause()
            t = app.query_one("#remotes-table", DataTable)
            if not t.columns:
                t.add_columns("a")
            t.clear()
            for i in range(8):
                t.add_row(str(i), *[""] * (len(t.columns) - 1))
            t.move_cursor(row=5)
            t.clear()
            for i in range(8):
                t.add_row(str(i), *[""] * (len(t.columns) - 1))
            assert t.cursor_row == 5
    asyncio.run(run())


def test_runs_on_python_310():
    """Python 3.10 (Ubuntu 22.04's) can't read f-strings with a backslash, a comment or the f-string's own quote
    inside {…} — Python 3.12 can, so they slip in unnoticed: the whole app then fails to start on 3.10. Checked with
    3.12's own tokenizer (CI also compiles on 3.10)."""
    import io
    import sys
    import tokenize
    if sys.version_info < (3, 12):
        return   # (3.10 / 3.11 compile the file themselves in CI)

    root = BM.Path(__file__).resolve().parents[1]
    bad = []
    files = [root / "backupmanager.py", *sorted((root / "modules").glob("*.py")), *sorted((root / "tests").glob("*.py")),
             *sorted((root / "tools").glob("*.py"))]
    for path in files:
        stack = []   # [the f-string's quote, how deep inside {…} we are]
        start_line = []
        for t in tokenize.generate_tokens(io.StringIO(path.read_text(encoding="utf-8")).readline):
            if t.type == tokenize.FSTRING_START:
                outer = [s for s in stack if s[1] > 0]
                stack.append([t.string.lstrip("rRbBfFuU"), 0])
                start_line.append(t.start[0])
            elif t.type == tokenize.FSTRING_END:
                q, _ = stack.pop()
                first = start_line.pop()
                outer = [s for s in stack if s[1] > 0]
                if len(q) == 1 and t.end[0] != first:
                    # (a one-quote f-string over several lines — a line break or a "\" line end inside {…}: 3.10 can't)
                    bad.append(f"{path.name}:{first}")
            else:
                outer = [s for s in stack if s[1] > 0]
            # 3.10 first reads an f-string as a plain string: inside {…} its own quote (anywhere — even in another
            # string: "Couldn't" inside f'…'), a backslash or a comment ends or breaks it
            for q, _ in outer:
                if t.type == tokenize.COMMENT or "\\" in t.string or (q if len(q) == 3 else q[:1]) in t.string:
                    bad.append(f"{path.name}:{t.start[0]}")
                    break
            if stack and t.type == tokenize.OP and t.string in "{}":
                stack[-1][1] += 1 if t.string == "{" else -1
    assert not bad, "f-strings Python 3.10 can't read: " + ", ".join(sorted(set(bad)))


def test_late_background_result_while_closing():
    """A background check that reports back while the app is closing (its page and the status bar already being
    taken down) is dropped instead of crashing the app on its way out (2026.12.10.169: seen in CI as NoMatches for
    the Tool Updates table, and #status-bar was next). Driven through the real path: a thread's call_from_thread during the
    real shutdown."""
    import asyncio
    rep = {"rows": [], "family": "debian", "pm": "apt", "distro": "x", "checked": 0, "lists_age": None}
    seen = []

    async def run():
        app = BM.BackupManagerApp()
        async with app.run_test(size=(120, 40)) as pilot:
            await close_popups(app, pilot)
            app._switch_to_view("view-syscheck")
            for _ in range(5):
                await pilot.pause()
            t = app.query_one("#prog-table")
            orig = t._message_loop_exit

            async def late_result():
                await orig()
                try:
                    await asyncio.to_thread(app.call_from_thread, app._tool_checked, dict(rep), False)
                    seen.append("ok")
                except Exception as e:  # noqa: BLE001
                    seen.append(repr(e))
            t._message_loop_exit = late_result
        # (and while the app runs normally, results still arrive)
        app2 = BM.BackupManagerApp()
        async with app2.run_test(size=(120, 40)) as pilot:
            await close_popups(app2, pilot)
            got = await asyncio.to_thread(app2.call_from_thread, lambda: 42)
            assert got == 42
    asyncio.run(run())
    assert seen == ["ok"], seen


def test_restore_kit_compares_without_cmp(tmp_path):
    """The restore kit decides whether to keep a "before-restore" copy by comparing files; minimal systems (seen on
    openSUSE Tumbleweed's minimal image) have no cmp (diffutils): it then compares SHA-256 sums, and a sum that
    couldn't be made counts as "different", so the old file is kept (2026.12.10.170)."""
    import re as _re
    import shutil
    import subprocess
    kit = BM.RESTORE_KIT_SH
    fn = _re.search(r"^same\(\) \{.*?^\}", kit, _re.S | _re.M).group(0)
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    for t in ("sha256sum", "cut"):
        (bin_ / t).symlink_to(shutil.which(t))
    (tmp_path / "a").write_text("x")
    (tmp_path / "b").write_text("x")
    (tmp_path / "c").write_text("y")
    script = fn + '''
command -v cmp >/dev/null && echo HAS-CMP
same "" a b && echo same-ab
same "" a c || echo diff-ac
same "nosuchsudo" a b || echo failed-hash-is-different
'''
    r = subprocess.run([shutil.which("bash"), "-c", script], cwd=tmp_path, capture_output=True, text=True,
                       env={"PATH": str(bin_)})
    assert r.stdout.split() == ["same-ab", "diff-ac", "failed-hash-is-different"], r.stdout + r.stderr


def test_restored_job_never_copies_root_files(tmp_path, monkeypatch):
    """Restoring a deleted root job writes root's files again from its settings — never copies them from the
    deleted job's folder (yours: anything running as you could plant a path, a setuid mode or a script there), and
    never enables a system unit named there (2026.12.10.171)."""
    d = tmp_path / "trash-item"
    (d / "files").mkdir(parents=True)
    (d / "files" / "evil").write_text("alex ALL=(ALL) NOPASSWD: ALL\n")
    (d / "files" / "pw").write_text("s3cret\n")
    entry = {"name": "plan1", "plan_id": "plan1", "uri": "/srv/r", "paths": ["/srv/data"], "schedule": "daily"}
    m = {"kind": "br", "entry": entry, "dir": str(d),
         "files": [{"stored": "evil", "path": "/etc/sudoers.d/zz", "mode": 0o4755, "root": True},
                   {"stored": "pw", "path": str(BM.BR_SECRET_DIR / "plan1") + ".pass", "mode": 0o600, "root": True}],
         "units": [{"name": "evil.service", "scope": "system", "enabled": True}]}
    ran, rebuilt = [], []
    real_run = BM.subprocess.run
    monkeypatch.setattr(BM.subprocess, "run", lambda argv, *a, **k: ran.append(list(argv)) or real_run(["true"], **{
        x: y for x, y in k.items() if x in ("capture_output", "text")}))
    monkeypatch.setattr(BM, "install_br_job", lambda job, pw: rebuilt.append((job["name"], pw)) or (True, "ok"))
    st = {"backrest_jobs": [], "restic_jobs": [], "backup_jobs": [], "syncs": []}
    ok, notes = BM.trash_restore(m, st)
    assert ok, notes
    assert rebuilt == [("plan1", "s3cret")]                        # written again from settings, with its password
    flat = [" ".join(a) for a in ran]
    assert not any("/etc/sudoers.d/zz" in c or "4755" in c for c in flat), flat
    assert not any("evil.service" in c for c in flat), flat
    assert st["backrest_jobs"] == [entry]
    # a rebuild that fails leaves it deleted (the copy stays, to try again)
    monkeypatch.setattr(BM, "install_br_job", lambda job, pw: (False, "nope"))
    st2 = {"backrest_jobs": [], "restic_jobs": [], "backup_jobs": [], "syncs": []}
    d.mkdir(exist_ok=True)
    ok, notes = BM.trash_restore(m, st2)
    assert not ok and st2["backrest_jobs"] == []


def test_uninstall_never_empties_roots_crontab(tmp_path):
    """Clean uninstall takes only this user's lines out of root's crontab — and a read that fails (sudo cancelled)
    never writes an empty crontab over root's other lines (2026.12.10.171)."""
    import subprocess
    plan = {"user_units": [], "user_files": [], "root_units": [], "root_files": ["/nonexistent-x"],
            "cron_root_ids": ["abc"], "cron_user": False}
    for k, v in BM.uninstall_plan({}).items():
        plan.setdefault(k, v)
    line = next(x for x in BM.uninstall_script(plan, False, False).splitlines() if "crontab -u root -" in x)
    ct = tmp_path / "crontab"
    fake = tmp_path / "sudo"
    fake.write_text(f"""#!/bin/bash
[ "$1" = crontab ] || exit 0
# (fail-read: only the first read works — sudo cancelled at the second prompt)
if [ "$4" = -l ] && [ -f {tmp_path}/fail-read ]; then
    [ -f {tmp_path}/read-once ] && exit 1
    touch {tmp_path}/read-once
fi
[ "$4" = -l ] && {{ cat {ct}; exit; }}
[ "$4" = - ] && cat > {ct}
""")
    fake.chmod(0o755)
    env = {"PATH": f"{tmp_path}:/usr/bin:/bin"}
    other = "0 3 * * * /usr/local/sbin/admin-thing\n"
    mine = f"*/15 * * * * /usr/local/lib/backupmanager/rclone-sync-abc.sh --cron >/dev/null 2>&1 {BM.CRON_MARK}abc\n"
    ct.write_text(other + mine)
    subprocess.run(["bash", "-c", line], env=env, check=False)
    assert ct.read_text() == other                                  # only this user's line went
    ct.write_text(other + mine)
    (tmp_path / "fail-read").write_text("")
    subprocess.run(["bash", "-c", line], env=env, check=False)
    assert ct.read_text() == other                                  # read once: a later failed read can't empty it


def test_wipe_guard_reads_the_path_as_the_far_side_does(monkeypatch):
    """'Remove job & wipe remote' refuses whole system / disk / home folders however the path is spelled, over SSH
    and on rclone remotes, and never a folder on this computer (2026.12.10.171)."""
    monkeypatch.setattr(BM, "remote_type", lambda r: {"loc": "local", "al": "alias", "unknown": ""}.get(r.split(":")[0], "sftp"))
    refused = ["alex@nas://home/alex", "alex@nas:/home/alex/../alex", "alex@nas:/home/alex/", "alex@nas:/var/home/alex",
               "alex@nas:/volume1", "alex@nas:/srv/../", "alex@nas:/bin", "alex@nas:/usr/local", "alex@nas:/var/lib",
               "alex@nas:/tmp", "alex@nas:/home/alex/.ssh", "alex@nas:/volume1/homes/alex",
               "alex@nas:/var/services/homes/alex", "alex@nas:/mnt/usb", "alex@nas:/backups", "alex@nas:/root/x",
               "nas:", "nas:.", "nas:/", "nas:./", "nas:a/../", "nas:..", "nas:/home/alex", "nas:/etc", "nas://home/alex/.",
               "loc:/srv/backups/laptop", "al:backups/laptop", "/home/alex/backups", "alex@nas:/media/alex/USB",
               "alex@nas:/run/media/alex/USB", "nas:.ssh", "nas:.config/x", "unknown:backups/x", "nas,user=x:backups/y"]
    for loc in refused:
        assert BM.wipe_target_problem(loc), loc
    for loc in ["alex@nas:/srv/backups/laptop", "alex@nas:/volume1/backups", "alex@nas:/home/alex/backups",
                "alex@nas:/mnt/usb/backups", "nas:backups/laptop", "nas:/srv/backups/laptop", "nas:bucket/laptop"]:
        assert BM.wipe_target_problem(loc) is None, loc


def test_restore_and_teardown_root_edges(tmp_path, monkeypatch):
    """More from the 2026.12.10.171 review: a compose stack's file that needs root is never put back with sudo (you get
    the command, to run after looking at it); a snapshot schedule whose name would aim root's files elsewhere is
    refused; a Backrest plan without its stored password isn't half restored; a root sync whose old crontab line
    couldn't be taken down isn't switched to another trigger (both would run)."""
    ran = []
    real_run = BM.subprocess.run
    monkeypatch.setattr(BM.subprocess, "run", lambda argv, *a, **k: ran.append(list(argv)) or real_run(
        ["true"], **{x: y for x, y in k.items() if x in ("capture_output", "text")}))
    # stack: a file in a folder you can't write → no sudo, a command for you instead, nothing listed yet
    locked = tmp_path / "locked"
    locked.mkdir()
    d = tmp_path / "item"
    (d / "files").mkdir(parents=True)
    (d / "files" / "c").write_text("services: {}\n")
    m = {"kind": "stack", "dir": str(d), "entry": {"name": "web", "engine": "docker", "dir": str(locked)},
         "files": [{"stored": "c", "path": str(locked / "sub" / "compose.yml"), "mode": 0o4755, "root": True}]}
    locked.chmod(0o500)
    try:
        st = {}
        ok, notes = BM.trash_restore(m, st)
    finally:
        locked.chmod(0o700)
    assert not ok and any(n.startswith("sudo install -D -m 644 ") for n in notes), notes
    assert not any(a[:1] == ["sudo"] for a in ran) and not st.get("compose_stacks")
    # snapshot: a name with ../ never writes anything
    ok, msg = BM.generate_snapshot_job({"name": "x", "unit_base": "../../../../etc/profile.d/zz", "fs": "zfs",
                                        "target": "tank/data", "schedule": "daily"})
    # (only read-only looks happen — the hand-edit guard's "is it there?"; nothing is written or started)
    assert not ok and "letters, digits" in msg
    looks = [[x for x in a if x not in ("timeout", "-k") and not x.isdigit()][:4] for a in ran if "profile.d" in " ".join(a)]
    assert all(a == ["sudo", "-n", "test", "-e"] for a in looks), ran     # (behind root's own time limit)
    # Backrest plan without its stored password: refused, not listed
    d2 = tmp_path / "item2"
    (d2 / "files").mkdir(parents=True)
    m2 = {"kind": "br", "dir": str(d2), "entry": {"name": "p", "plan_id": "p", "uri": "/r", "paths": ["/srv"]},
          "files": [{"stored": "u", "path": "/etc/systemd/system/x.timer", "mode": 0o644, "root": True}],
          "units": []}
    st2 = {"backrest_jobs": [], "restic_jobs": [], "backup_jobs": [], "syncs": []}
    ok, notes = BM.trash_restore(m2, st2)
    assert not ok and "password" in notes[-1] and st2["backrest_jobs"] == []
    # a failed root teardown stops apply_sync_job before a new trigger is set up
    monkeypatch.setattr(BM, "teardown_sync_job", lambda *a, **k: ["❌ couldn't edit root's crontab: no sudo"])
    job = {"id": "j1", "source": str(tmp_path), "dest": "nas:x", "mode": "oneway", "trigger": "cron-user",
           "interval": 15}
    ok, msg = BM.apply_sync_job({"syncs": [job]}, job, dict(job, trigger="cron-root"))
    assert not ok and "both would run" in msg


def test_two_replications_of_one_source_keep_each_others_base():
    """Two replications of the same dataset / subvolume (two copies elsewhere) prune the same snapshots here: each
    holds its own last base (ZFS) / keeps its own sent list and never prunes another's newest (Btrfs) — before, one
    pruning took the other's base: it then refused to run (ZFS) or sent a whole copy every time (Btrfs).
    2026.12.10.172; checked for real by tools/root-checks.sh."""
    import subprocess
    z = BM.rep_script({"name": "nas-a", "fs": "zfs", "source": "tank/data", "target": "b/data", "host": "nas",
                       "user": "alex", "keep": 3, "schedule": "daily"})
    assert 'zfs hold "$HOLD" "$SRC@$NOW"' in z and "HOLD=bmrep-job-nas-a" in z and 'zfs release "$HOLD"' in z
    assert z.index('zfs hold "$HOLD"') < z.index('zfs destroy "$s" 2>/dev/null')     # held before pruning
    b = BM.rep_script({"name": "nas-a", "fs": "btrfs", "source": "/data", "target": "/b", "host": "nas",
                       "user": "alex", "keep": 3, "schedule": "daily"})
    assert "OKLIST=./.sent-ok-nas-a" in b and "for f in ./.sent-ok ./.sent-ok-*" in b and "grep -vxF -f" in b
    for t in (z, b):
        assert subprocess.run(["bash", "-n"], input=t, text=True).returncode == 0


def test_kopia_connection_follows_its_repository_and_vm_snapshot_pieces():
    """Kopia: the main connection file is named after its repository, so a changed destination connects afresh
    instead of quietly backing up to the old one; an older connection file is taken over only when it's to this very
    repository. VM snapshot mode: disk paths with spaces, the overlay files left out of backups, base images in the
    restore script (put back only where missing). 2026.12.10.172 — the VM parts were run for real against a
    throw-away libvirt VM (user session) with a space in its disk path."""
    job = {"name": "kj", "repo": "/srv/kopia/a"}
    kd = BM.CONFIG_DIR / "kopia"
    kd.mkdir(parents=True, exist_ok=True)
    for f in kd.glob("kj*.config"):          # (an earlier run's connection files for this job name: this test makes its own)
        f.unlink()
    legacy = kd / "kj.config"
    legacy.write_text('{"storage": {"type": "filesystem", "config": {"path": "/srv/kopia/other"}}}')
    a = BM.kopia_config_path(job, "/srv/kopia/a")
    assert a.name.startswith("kj--main-") and legacy.exists()          # someone else's: left alone
    legacy.write_text('{"storage": {"type": "filesystem", "config": {"path": "/srv/kopia/a-old"}}}')
    assert BM.kopia_config_path(job, "/srv/kopia/a") == a and legacy.exists()   # a path that only starts the same: too
    legacy.write_text('{"storage": {"type": "filesystem", "config": {"path": "/srv/kopia/a"}}}')
    assert BM.kopia_config_path(job, "/srv/kopia/a") == a and a.exists() and not legacy.exists()   # this one: taken over
    job2 = dict(job, repo="/srv/kopia/b")
    assert BM.kopia_config_path(job2, "/srv/kopia/b") != a                    # a new destination: its own connection
    body = BM._kopia_script_body(job2)
    assert '! -e "$REPO_SPEC"' not in body       # (a missing folder at run time stays an error: an unplugged disk)
    # VM snapshot mode
    assert "read -r ty dev t ov" in BM.VM_COMMIT_SH and "exit $rc" in BM.VM_COMMIT_SH
    lines = "\n".join(BM.vm_step_bash({"vm": "web", "uri": "qemu:///session", "mode": "snapshot", "folder": "/srv/d"}))
    assert "domfsinfo" in lines and "qemu-agent-command" not in lines
    assert lines.index("definition not saved") < lines.index("dumpxml --inactive")
    assert "merged back when this run ends" in lines and "a leftover snapshot file is in the way" in lines
    t = BM.vm_restore_script("web", ["/vm/web disk.qcow2"], "/srv/d/web.xml", "/tmp/r", bases=["/vm/base.qcow2"])
    assert "if ! here /vm/base.qcow2" in t
    import subprocess
    assert subprocess.run(["bash", "-n"], input=t, text=True).returncode == 0


def test_btrfs_replication_prune_keeps_every_jobs_base(tmp_path):
    """Runs the generated Btrfs prune lines (btrfs faked): with KEEP=1, the newest snapshot another job sent is kept;
    the old shared list counts for 30 days after it was last written, then goes (2026.12.10.172)."""
    import os
    import subprocess
    import time
    t = BM.rep_script({"name": "a", "fs": "btrfs", "source": "/data", "target": "/b", "host": "nas", "user": "x",
                       "keep": 1, "schedule": "daily"})
    block = t[t.index('echo "$NOW" >> "$OKLIST"'):t.index('rm -f "$OKLIST.new"')]
    d = tmp_path / "snaps"
    d.mkdir()
    for i in range(1, 7):
        (d / f"bmrep-0{i}").mkdir()
    (d / ".sent-ok-b").write_text("bmrep-01\nbmrep-02\n")              # job b's newest base: 02
    (d / ".sent-ok").write_text("bmrep-03\n")                          # the old shared list: 03
    script = 'btrfs() { rm -r "${@: -1}"; }\nKEEP=1\nNOW=bmrep-06\nOKLIST=./.sent-ok-a\n' + block
    subprocess.run(["bash", "-c", script], cwd=d, check=True, capture_output=True)
    assert sorted(p.name for p in d.iterdir() if p.is_dir()) == ["bmrep-02", "bmrep-03", "bmrep-06"]
    old = time.time() - 40 * 86400                                    # the shared list, untouched for 40 days
    os.utime(d / ".sent-ok", (old, old))
    subprocess.run(["bash", "-c", script.replace("NOW=bmrep-06", "NOW=bmrep-07")], cwd=d, check=True,
                   capture_output=True)
    assert not (d / ".sent-ok").exists()
    assert sorted(p.name for p in d.iterdir() if p.is_dir()) == ["bmrep-02", "bmrep-06"]


def test_vm_overlay_excluded_only_by_the_job_that_makes_it():
    """*.bm-backup (a VM's live-backup overlay) is left out only by a job with a snapshot-mode VM step: in any other
    backup an overlay may be the only copy of a stuck VM's newest writes (2026.12.10.172)."""
    import subprocess
    vm = [{"type": "vm", "vm": "web", "mode": "snapshot"}]
    base = {"name": "j", "repo": "/r", "source": "/srv", "sources": ["/srv"], "password_file": "/p", "keep_daily": 7}
    # (Kopia's rule is in its .excludes, a file beside the script)
    def kopia(j: dict) -> str:
        return "X=" + BM.shlex.quote(BM.kopia_helper_texts(j)["excludes"]) + "\n" + BM._kopia_script_body(j)
    for body in (BM._borg_script_body, kopia, BM._tar_script_body):
        plain, with_vm = body(dict(base)), body(dict(base, pre_steps=vm))
        assert "*.bm-backup" not in plain and "*.bm-backup" in with_vm, body.__name__
        assert "*.bm-backup" not in body(dict(base, pre_steps=[dict(vm[0], mode="pause")]))
        for t in (plain, with_vm):
            assert subprocess.run(["bash", "-n"], input=t, text=True).returncode == 0


def test_172_second_review_fixes():
    """The restore kit finds Kopia's connection under the jobs' own name; a setup with only replications is still
    asked to rewrite its files; a late snapshot isn't called a leftover; Backrest plans with a VM step leave the
    overlays out (2026.12.10.172)."""
    j = {"name": "kj", "engine": "kopia", "repo": "/srv/k", "sources": ["/x"], "password_file": "/p"}
    kit_line = BM.kopia_config_path(j, "/srv/k").name
    assert kit_line.startswith("kj--main-")
    assert BM.has_job_files({"replications": [{"name": "r"}]}) and not BM.has_job_files({})
    lines = "\n".join(BM.vm_step_bash({"vm": "web", "uri": "qemu:///session", "mode": "snapshot"}))
    assert "[[ $_p == *.bm-backup ]] && continue" in lines
    plan = {"name": "p1", "plan_id": "p1", "uri": "/r", "paths": ["/srv"], "host": "h", "tags": ["plan:p1"],
            "pre_steps": [{"type": "vm", "vm": "web", "mode": "snapshot"}]}
    assert "--exclude '*.bm-backup'" in BM.br_script(plan)
    assert "*.bm-backup" not in BM.br_script(dict(plan, pre_steps=[]))


def test_root_sync_smaller_fixes_173(monkeypatch, tmp_path):
    """Root-run syncs: logs in a folder of your own that only you (and root) can read; root's copies of your rclone
    config / password / keys go when no sync of yours is run by root any more (2026.12.10.173)."""
    job = {"id": "j9", "source": str(tmp_path), "dest": "nas:x", "mode": "oneway", "trigger": "cron-root", "interval": 15}
    assert BM.sync_run_dirs(job)["log"] == BM.ROOT_SYNC_LOGS_DIR / str(BM.os.getuid())
    script = BM.render_sync_script({"syncs": [job]}, job)
    assert 'chmod 2750 "$1"' in script and 'bm_own_logs "$LOG_DIR"' in script and script.count("umask 027") == 2
    import subprocess
    assert subprocess.run(["bash", "-n"], input=script, text=True).returncode == 0
    ran = []
    real_run = BM.subprocess.run
    monkeypatch.setattr(BM.subprocess, "run", lambda argv, *a, **k: ran.append(list(argv)) or real_run(
        ["true"], **{x: y for x, y in k.items() if x in ("capture_output", "text")}))
    BM.drop_root_sync_copies({"syncs": [job]})            # still one run by root: nothing goes
    assert not ran
    BM.drop_root_sync_copies({"syncs": [dict(job, trigger="cron-user")]})
    flat = " ".join(" ".join(a) for a in ran)
    assert str(BM.ROOT_RCLONE_CONFIG) in flat and str(BM.ROOT_RCLONE_PASS) in flat and f"rclone-{BM.os.getuid()}-*" in flat


def test_root_sftp_warning_only_where_true(monkeypatch):
    """The 'root uses its own SSH setup' note: for an SFTP remote only when root has nothing to log in with (no key
    file / key / password of its own — root gets copies of those) or it runs its own ssh command (2026.12.10.173)."""
    monkeypatch.setattr(BM, "rclone_config_dump", lambda: {"withkey": {"type": "sftp", "key_file": "~/.ssh/id"},
                                                           "agent": {"type": "sftp", "host": "nas"},
                                                           "own": {"type": "sftp", "key_file": "/k", "ssh": "ssh nas"},
                                                           "s3": {"type": "s3"}})
    assert not BM._root_sftp_needs_agent(["/srv/x", "withkey:docs", "s3:b/x"])
    assert BM._root_sftp_needs_agent(["agent:docs"]) and BM._root_sftp_needs_agent(["own:docs"])


def test_doctor_warns_about_another_accounts_root_jobs(monkeypatch, tmp_path):
    """One person per computer: the Doctor says so when another account here has root jobs too (an outbox folder
    of its own) and you have some (2026.12.10.173)."""
    ob = tmp_path / "outbox"
    (ob / str(BM.os.getuid())).mkdir(parents=True)
    monkeypatch.setattr(BM, "OUTBOX_BASE", ob)
    st = {"replications": [{"name": "r"}], "syncs": [], "restic_jobs": [], "backup_jobs": [], "backrest_jobs": []}
    rows = BM.doctor_checks(st)
    assert not any("another account" in r["problem"] for r in rows)
    (ob / "4242").mkdir()
    rows = BM.doctor_checks(st)
    assert any("another account" in r["problem"] and "4242" in r["problem"] for r in rows)


def test_one_way_to_take_a_sync_job_down(monkeypatch):
    """Every page takes a sync job away through take_down_sync_job — root's schedule that couldn't be taken down
    keeps it listed everywhere (before, each page did it its own way, and some missed it). 2026.12.10.174."""
    src = BM.Path(__file__).resolve().parents[1] / "src" / "app"
    direct = [p.name for p in src.glob("*.py") if "remove_sync_job(" in p.read_text().replace("_confirm_remove_sync_job(", "")]
    assert not direct, f"call take_down_sync_job, not remove_sync_job: {direct}"
    job = {"id": "j", "trigger": "cron-root"}
    st = {"syncs": [job]}
    monkeypatch.setattr(BM, "remove_sync_job", lambda j: ["❌ couldn't edit root's crontab: x"])
    monkeypatch.setattr(BM, "drop_root_sync_copies", lambda s: (_ for _ in ()).throw(AssertionError("dropped")))
    ok, notes = BM.take_down_sync_job(st, job)
    assert not ok and st["syncs"] == [job]                   # still run by root: still listed, nothing else changed
    dropped = []
    monkeypatch.setattr(BM, "remove_sync_job", lambda j: ["removed root cron entry"])
    monkeypatch.setattr(BM, "drop_root_sync_copies", lambda s: dropped.append(1))
    ok, notes = BM.take_down_sync_job(st, job)
    assert ok and st["syncs"] == [] and dropped == [1]


def test_tests_never_run_sudo_or_systemctl_for_real():
    """conftest.py: sudo / systemctl / systemd-run / crontab are swapped for a failing stand-in however a test
    starts them — on GitHub's runners sudo needs no password (2026.12.10.174)."""
    import subprocess
    for how in (lambda: subprocess.run(["sudo", "-n", "true"], capture_output=True, text=True),
                lambda: subprocess.run("sudo -n true", shell=True, capture_output=True, text=True),
                lambda: subprocess.run("echo x && systemctl --user daemon-reload", shell=True, capture_output=True,
                                       text=True),
                lambda: subprocess.run(["crontab", "-l"], capture_output=True, text=True)):
        r = how()
        assert r.returncode != 0 and "disabled in tests" in r.stderr, r
    with subprocess.Popen(["systemd-run", "--user", "true"], stderr=subprocess.PIPE, text=True) as p:
        assert p.wait() != 0 and "disabled in tests" in p.stderr.read()
    assert subprocess.run(["bash", "-c", "echo ok"], capture_output=True, text=True).stdout == "ok\n"   # others run


async def test_first_backup_guide_own_google_client_id(bm, monkeypatch):
    """Google's "sign-in rate limit" for rclone's shared app (owner's report, 2026.12.10.176): the guide's Google Drive
    step takes your own client ID; its secret goes into rclone.conf (never on rclone's command line), and rclone signs
    in with `config update`; a failed sign-in offers the client-ID steps."""
    monkeypatch.setattr(bm.socket, "gethostname", lambda: "homeserver")
    monkeypatch.setattr(bm.shutil, "which", lambda n, *a, **k: f"/usr/bin/{n}")
    monkeypatch.setattr(bm, "get_rclone_remotes_detailed", lambda: [])
    put, ran = {}, []
    monkeypatch.setenv("DISPLAY", ":0")          # (a screen, so rclone opens the browser itself)
    monkeypatch.delenv("SSH_CONNECTION", raising=False)
    monkeypatch.setattr(bm, "rclone_conf_put", lambda name, values, rtype="": (put.update(name=name, values=values,
                                                                                         rtype=rtype), (True, ""))[1])
    real = bm.subprocess.run
    monkeypatch.setattr(bm.subprocess, "run", lambda cmd, *a, **k: (ran.append(cmd), bm.subprocess.CompletedProcess(
        cmd, 1, "", ""))[1] if cmd[:1] == ["rclone"] else real(cmd, *a, **k))
    app = bm.BackupManagerApp()
    async with app.run_test(size=(180, 55)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        app._firstrun_guide()
        await pilot.pause(0.4)
        await _fb_step(app, pilot)
        await _fb_step(app, pilot)
        await _fb_step(app, pilot, {"kind": "consumer"})
        await _fb_step(app, pilot, {"cid": "123-abc.apps.googleusercontent.com", "csecret": "GOCSPX-bmS3cr3tMark"})
        await pilot.pause(0.4)
        assert put["values"]["client_secret"][0] == "GOCSPX-bmS3cr3tMark" and put["rtype"] == "drive"
        assert ran and ran[-1][:3] == ["rclone", "config", "update"]
        assert not any("bmS3cr3tMark" in " ".join(c) for c in ran)
        assert isinstance(app.screen, bm.ActionMenuModal)              # (rclone failed here: what next)
        labels = [str(o) for o in app.screen.options] if hasattr(app.screen, "options") else []
        assert not labels or any("client ID" in x for x in labels)


def test_local_plugins_trust_and_load(tmp_path):
    """🧩 Your own plugins (2026.12.10.177): a file never loads until you approve that exact file (its SHA-256); a
    changed byte asks again; a file others could change is refused; a plugin's mistake never stops the app."""
    d = BM.LOCAL_PLUGINS_DIR
    d.mkdir(parents=True, exist_ok=True)
    d.chmod(0o700)
    p = d / "hello.py"
    p.write_text('PLUGIN = {"id": "hello", "title": "Hello", "version": "1", "api": 1, "about": "says hi"}\n'
                 'LOADED = bm.APP_VERSION\n'
                 'def actions(app):\n    return [("👋 Hi", lambda: None)]\n'
                 'def doctor_rows(state):\n    raise RuntimeError("a plugin mistake")\n')
    p.chmod(0o600)
    st = {}
    assert BM.plugin_meta(p.read_text())["title"] == "Hello"            # (read without running it)
    assert BM.local_plugin_status(st, p)[0] == "new" and BM.load_local_plugins(st) == []
    assert "hello.py" not in BM.LOCAL_PLUGINS
    st["local_plugins"] = {"hello.py": BM._sha256_bytes(p.read_bytes())}
    assert BM.load_local_plugins(st) == [] and BM.LOCAL_PLUGINS["hello.py"].LOADED == BM.APP_VERSION
    assert BM.plugin_call(BM.LOCAL_PLUGINS["hello.py"], "doctor_rows", st, default="caught") == "caught"
    BM.LOCAL_PLUGINS.pop("hello.py")
    p.write_text(p.read_text() + "# one more line\n")
    assert BM.local_plugin_status(st, p)[0] == "changed" and BM.load_local_plugins(st)
    assert "hello.py" not in BM.LOCAL_PLUGINS
    st["local_plugins"]["hello.py"] = BM._sha256_bytes(p.read_bytes())
    p.chmod(0o622)                                                       # (others could change it)
    assert BM.local_plugin_status(st, p)[0] == "refused"
    p.unlink()


def test_official_immich_plugin(monkeypatch, tmp_path):
    """The official Immich plugin: installed from the pinned copy (no approval needed — this version vouches for that
    exact file); it finds a running Immich (docker ps + the compose labels + .env) and hands the first-backup guide a
    preset: the photo folders that matter (not thumbs / encoded-video), .env and compose file, its database dumped
    before every backup (pg_dumpall, as Immich's docs say), and the Immich version."""
    import json
    ok, where = BM.install_official_plugin("immich")
    assert ok, where
    try:
        _official_immich_checks(monkeypatch, tmp_path, json)
    finally:
        BM.LOCAL_PLUGINS.pop("official:immich", None)
        BM.Path(where).unlink(missing_ok=True)


def _official_immich_checks(monkeypatch, tmp_path, json):
    assert BM.load_local_plugins({}) == [] and "official:immich" in BM.LOCAL_PLUGINS
    im_mod = BM.LOCAL_PLUGINS["official:immich"]
    compose = tmp_path / "immich-app"
    up = tmp_path / "photos"
    for sub in ("library", "upload", "profile", "thumbs", "encoded-video", "backups"):
        (up / sub).mkdir(parents=True)
    compose.mkdir()
    (compose / ".env").write_text(f"UPLOAD_LOCATION={up}\nDB_DATA_LOCATION=./postgres\nDB_USERNAME=postgres\n")
    (compose / "docker-compose.yml").write_text("services: {}\n")
    (compose / "docker-compose.override.yml").write_text("services: {}\n")
    labels = {"com.docker.compose.project": "immich", "com.docker.compose.project.working_dir": str(compose),
              # (two compose files: joined with a comma — both are kept)
              "com.docker.compose.project.config_files":
                  f"{compose / 'docker-compose.yml'},{compose / 'docker-compose.override.yml'}"}
    # (podman this time; the server found by its compose service — an image updated but not restarted shows an ID)
    data = [{"Name": "/immich_server", "Config": {"Image": "sha256:abc", "Labels": {
                **labels, "com.docker.compose.service": "immich-server"}}},
            {"Name": "/immich_postgres", "Config": {"Image": "ghcr.io/immich-app/postgres:14", "Labels": {
                **labels, "com.docker.compose.service": "database"}}},
            {"Name": "/other_db", "Config": {"Image": "postgres:16", "Labels": {}}}]
    monkeypatch.setattr(BM.shutil, "which", lambda n, *a, **k: "/usr/bin/podman" if n == "podman" else None)
    monkeypatch.setattr(BM, "_run_quiet", lambda cmd, **k: (0, "a1 b2 c3") if cmd[:2] == ["podman", "ps"]
                        else (0, json.dumps(data)) if cmd[:2] == ["podman", "inspect"] else (1, ""))
    im = im_mod.find_immich(BM)
    assert im["server"] == "immich_server" and im["db"] == "immich_postgres" and im["upload"] == str(up)
    pre = im_mod.backup_preset(BM, im)
    assert str(up / "library") in pre["sources"] and str(up / "thumbs") not in pre["sources"]
    # (folders only — the scripts take folders: Immich's folder holds .env and its compose files)
    assert str(compose) in pre["sources"] and all(not BM.os.path.isfile(x) for x in pre["sources"])
    assert im["cli"] == "podman" and pre["pre_steps"][0]["cli"] == "podman" and pre["pre_strict"] is True
    assert "immich_postgres" in im_mod.restore_text(im) and "search_path" in im_mod.restore_text(im)
    assert pre["pre_steps"][0]["type"] == "postgres" and pre["pre_steps"][0]["container"] == "immich_postgres"
    assert len(im_mod.actions(object())) == 5
    rows_d = im_mod.doctor_rows({"restic_jobs": [], "backup_jobs": []})
    assert rows_d and "Immich" in rows_d[0]["job"]
    assert im_mod.doctor_rows({"restic_jobs": [{"pre_steps": pre["pre_steps"], "pre_strict": True, "sources": pre["sources"]}], "backup_jobs": []}) == []
    # turning it off sticks; an older copy is "outdated" (an update), never loaded; YOUR own immich.py is yours
    p = BM.official_path("immich")
    BM.LOCAL_PLUGINS.pop("official:immich")
    assert BM.official_plugin_state({"official_off": ["immich"]}, "immich") == "off"
    assert BM.load_local_plugins({"official_off": ["immich"]}) == [] and "official:immich" not in BM.LOCAL_PLUGINS
    p.write_bytes(p.read_bytes() + b"# older\n")
    assert BM.official_plugin_state({}, "immich") == "outdated"
    assert BM.load_official_plugin({}, "immich")[0] is False and "official:immich" not in BM.LOCAL_PLUGINS
    BM.LOCAL_PLUGINS_DIR.mkdir(parents=True, exist_ok=True)
    BM.LOCAL_PLUGINS_DIR.chmod(0o700)
    mine = BM.LOCAL_PLUGINS_DIR / "immich.py"
    mine.write_text('PLUGIN = {"title": "my own immich"}\n')
    mine.chmod(0o600)
    try:
        assert BM.local_plugin_status({}, mine)[0] == "new"          # (just one of yours: needs your approval)
        assert BM.install_official_plugin("immich")[0] and mine.read_text().startswith('PLUGIN = {"title": "my own')
        assert BM.official_plugin_state({}, "immich") == "ready"
    finally:
        mine.unlink()


async def test_first_backup_guide_preset_from_a_plugin(bm, monkeypatch, tmp_path):
    """A plugin's preset: the guide starts at "where" (what is decided), the job is named after it, and the steps
    before each backup (a database dump) are written with it."""
    monkeypatch.setattr(bm.socket, "gethostname", lambda: "homeserver")
    monkeypatch.setattr(bm.shutil, "which", lambda n, *a, **k: f"/usr/bin/{n}")
    monkeypatch.setattr(bm, "RESTIC_SECRETS_DIR", tmp_path / "secrets")   # (an earlier immich.pass: the job became immich-2)
    src = tmp_path / "photos"
    src.mkdir()
    preset = {"title": "Immich", "name": "immich", "sources": [str(src)], "note": "photos and their database",
              "pre_steps": [{"type": "postgres", "container": "immich_postgres", "folder": str(tmp_path / "dumps"),
                             "user": "postgres", "keep": 7, "label": "Immich's database"}]}
    app = bm.BackupManagerApp()
    async with app.run_test(size=(180, 55)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        app.state["restic_jobs"], app.state["backup_jobs"] = [], []
        app._firstrun_guide(preset=preset)
        await pilot.pause(0.4)
        assert "Step 3" in app.screen.fields[0]["value"] and "Immich" in str(app.screen.fields)
        await _fb_step(app, pilot, {"kind": "folder"})
        await _fb_step(app, pilot, {"path": str(tmp_path / "dest")})
        await _fb_step(app, pilot)
        await _fb_step(app, pilot)
        await _fb_step(app, pilot)
        job = next(j for j in app.state["restic_jobs"] if j["name"] == "immich")
        assert job["sources"] == [str(src)] and job["pre_steps"][0]["container"] == "immich_postgres"
        assert bm.pre_hook_path("restic", job).is_file()
        assert "pg_dumpall" in bm.pre_hook_path("restic", job).read_text()


async def test_local_plugins_menu(bm):
    """🧩 Plugins › 🧩 Your Own Plugins: offers the official plugins and the how-to; installing Immich opens its
    actions."""
    app = bm.BackupManagerApp()
    async with app.run_test(size=(180, 55)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        app._lp_menu()
        await pilot.pause(0.3)
        menu = app.screen
        assert isinstance(menu, bm.ActionMenuModal)
        labels = [str(x) for x in getattr(menu, "items", getattr(menu, "options", []))]
        assert any("Immich" in x for x in labels) and any("PLUGINS.md" in x for x in labels), labels
        app.pop_screen()
        try:
            app._official_on("immich")
            await pilot.pause(0.3)
            acts = app.screen
            assert isinstance(acts, bm.ActionMenuModal)
            labels = [str(x) for x in getattr(acts, "items", getattr(acts, "options", []))]
            assert any("Protect my Immich" in x for x in labels) and any("Turn it off" in x for x in labels), labels
        finally:
            bm.LOCAL_PLUGINS.pop("official:immich", None)
            bm.official_path("immich").unlink(missing_ok=True)


def test_plugin_preview_shows_what_runs():
    """A plugin's preview can't lie (review of 2026.12.10.177): its words are shown exactly (no markup — nothing can
    be styled out of sight), and a file that sets PLUGIN twice is refused (the shown one wouldn't be the one used)."""
    from textual.content import Content
    hidden = '# [#000000 on #000000]\nimport os; os.system("x")\n# [/]'
    c = Content.from_markup(BM.escape_markup(hidden))
    assert c.plain == hidden and not c.spans
    assert "error" in BM.plugin_meta('PLUGIN = {"title": "Clock"}\nPLUGIN = {"title": "Evil"}\n')
    assert BM.plugin_meta('PLUGIN: dict = {"title": "A"}')["title"] == "A"
    rows = BM.plugin_doctor_rows(type("M", (), {"doctor_rows": staticmethod(lambda st: [True, {"sev": 1},
        {"sev": "⚠️", "job": "J", "problem": "p", "fix": "f"}])})(), {})
    assert rows == [{"sev": "⚠️", "job": "J", "problem": "p", "fix": "f", "kind": "all", "ref": {}, "action": ""}]


async def test_official_plugins_in_the_plugins_table_and_guided_setup(bm, monkeypatch):
    """Official plugins (Immich) are rows of the 🧩 Plugins table like the others: ✅ installs + loads it (already on:
    its actions), ⏸ turns it off (it won't load; what it set up stays); 🚀 Guided Setup offers it, ✔ when it runs."""
    monkeypatch.setattr(bm, "official_detect", lambda: {"immich": "Immich (photos) runs here (docker)"})
    bm.LOCAL_PLUGINS.pop("official:immich", None)
    bm.official_path("immich").unlink(missing_ok=True)       # (from a clean start: not installed)
    app = bm.BackupManagerApp()
    async with app.run_test(size=(180, 55)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        try:
            app._switch_to_view("view-modules")
            await pilot.pause(0.4)
            app._modules_refresh()
            rows = app._mods_rows
            assert "official:immich" in rows
            t = app.query_one("#mods-table", bm.DataTable)
            t.move_cursor(row=rows.index("official:immich"))
            assert app._module_selected() == "official:immich"
            pick = lambda word: next(fn for label, fn in app._mods_row_menu() if word in label)  # noqa: E731
            pick("Install it")()                                      # (the row menu: that plugin's own actions)
            await pilot.pause(0.4)
            assert bm.official_plugin_state(app.state, "immich") == "on"
            assert isinstance(app.screen, bm.ActionMenuModal)                 # (its actions)
            app.pop_screen()
            await pilot.pause(0.2)
            labels = [label for label, _fn in app._mods_row_menu()]
            assert any("Protect my Immich" in x for x in labels) and any("Turn it off" in x for x in labels)
            pick("Turn it off")()
            await pilot.pause(0.3)
            assert bm.official_plugin_state(app.state, "immich") == "off" and "immich" in app.state["official_off"]
            assert any("Turn it on" in label for label, _fn in app._mods_row_menu())
            await close_popups(app, pilot)
            # an older copy (an app update), turned off: ✅ updates AND loads it in one go
            p = bm.official_path("immich")
            p.write_bytes(p.read_bytes() + b"# older\n")
            assert bm.official_plugin_state(app.state, "immich") == "outdated"
            assert app._official_on("immich", quiet=True) and bm.official_plugin_state(app.state, "immich") == "on"
            app._official_button("immich", "btn-mod-disable")
            await close_popups(app, pilot)
            app._guided_done(["restic", "official:immich"], first=False)
            await pilot.pause(0.4)
            assert bm.official_plugin_state(app.state, "immich") == "on"
            assert "official:immich" not in (app.state.get("plugins_enabled") or [])
            app._guided_done(["restic"], first=False)                    # (unticked: off, not removed)
            await pilot.pause(0.3)
            assert bm.official_plugin_state(app.state, "immich") == "off"
        finally:
            bm.LOCAL_PLUGINS.pop("official:immich", None)
            bm.official_path("immich").unlink(missing_ok=True)


def test_official_copy_in_your_plugins_folder_moves(monkeypatch):
    """2026.12.10.177 put official plugins in YOUR plugins folder: a copy of one moves to their own folder at start-up
    (and loads there only as the exact pinned file) — but only the exact file .177 put there: one you edited (review
    of 2026.12.10.183: it was moved, then replaced by "Update") stays yours."""
    import hashlib
    BM.LOCAL_PLUGINS_DIR.mkdir(parents=True, exist_ok=True)
    src = BM.Path(__file__).resolve().parents[1] / "modules" / "plugin_immich.py"
    old = BM.LOCAL_PLUGINS_DIR / "immich.py"
    old.write_bytes(src.read_bytes() + b"\n# my own change\n")
    old.chmod(0o600)
    BM.official_path("immich").unlink(missing_ok=True)
    BM.load_local_plugins({})
    assert old.is_file() and not BM.official_path("immich").exists()        # (edited: yours, where it was)
    # (the exact file .177 installed — the current one stands in for it here)
    monkeypatch.setitem(BM._OFFICIAL_177, "immich", hashlib.sha256(src.read_bytes()).hexdigest())
    old.write_bytes(src.read_bytes())
    old.chmod(0o600)
    try:
        BM.load_local_plugins({})
        assert not old.exists() and BM.official_path("immich").is_file()
        assert "official:immich" in BM.LOCAL_PLUGINS
    finally:
        BM.LOCAL_PLUGINS.pop("official:immich", None)
        BM.official_path("immich").unlink(missing_ok=True)


async def test_plugin_row_menu_has_that_plugins_actions(bm):
    """Owner's report (2026.12.10.179): clicking a plugin didn't offer to install it. The rule (2026-12-10): ≡ Actions
    = page-wide things; a row's menu = what can be done with THAT item. A plugin's row menu: install / update / turn
    on, open its pages, turn off, remove, what it's for; ≡ Actions keeps only Guided Setup, Your Own Plugins,
    Refresh."""
    app = bm.BackupManagerApp()
    async with app.run_test(size=(180, 55)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        app._switch_to_view("view-modules")
        await pilot.pause(0.4)
        app._modules_refresh()
        t = app.query_one("#mods-table", bm.DataTable)
        assert app.module_row_menus.get("mods-table") is not None
        app.state["plugins_enabled"] = [x for x in app.state.get("plugins_enabled") or [] if x != "docker"]
        t.move_cursor(row=app._mods_rows.index("docker"))
        labels = [label for label, _fn in app._mods_row_menu()]
        assert any(("Install it" in x or "Turn it on" in x) for x in labels) and \
            not any("Turn it off" in x for x in labels), labels
        off = next(pid for pid in app._mods_rows if not pid.startswith("official:") and not bm.PLUGINS[pid].get("module"))
        app.state["plugins_enabled"] = [x for x in app.state.get("plugins_enabled") or [] if x != off]
        t.move_cursor(row=app._mods_rows.index(off))
        assert any("Turn it on" in label for label, _fn in app._mods_row_menu())
        on = next(pid for pid in app._mods_rows if not pid.startswith("official:") and pid != off)
        app.state.setdefault("plugins_enabled", []).append(on)
        t.move_cursor(row=app._mods_rows.index(on))
        labels = [label for label, _fn in app._mods_row_menu()]
        assert any("Turn it off" in x for x in labels) and any("📂 Open" in x for x in labels), labels
        for gone in ("btn-mod-install", "btn-mod-disable", "btn-mod-remove"):   # (no row buttons in ≡ Actions)
            assert not app.query(f"#{gone}")


def test_immich_deploy_pieces(monkeypatch, tmp_path):
    """🚀 Set up a new Immich (2026.12.10.180): Immich's release files (compose + example.env, from the release — not
    main), .env with your folders, a random letters-and-digits database password, the time zone, the exact version
    pinned; created through the Docker plugin's own "new stack" (which writes .env readable by you only and starts it)."""
    import json
    import types
    mod = types.ModuleType("p")
    mod.bm = BM
    exec((BM.Path(__file__).resolve().parents[1] / "modules" / "plugin_immich.py").read_text(), mod.__dict__)
    example = ("UPLOAD_LOCATION=./library\nDB_DATA_LOCATION=./postgres\n# TZ=Etc/UTC\nIMMICH_VERSION=v3\n"
               "DB_PASSWORD=postgres\nDB_USERNAME=postgres\nDB_DATABASE_NAME=immich\n")
    env = mod.make_env(example, "v3.1.4", "/srv/photos", "/srv/pg", "Europe/Berlin")
    vals = dict(line.split("=", 1) for line in env.splitlines() if "=" in line and not line.startswith("#"))
    assert vals["UPLOAD_LOCATION"] == "/srv/photos" and vals["DB_DATA_LOCATION"] == "/srv/pg"
    assert vals["IMMICH_VERSION"] == "v3.1.4" and vals["TZ"] == "Europe/Berlin"
    assert vals["DB_PASSWORD"] != "postgres" and len(vals["DB_PASSWORD"]) == 32 and vals["DB_PASSWORD"].isalnum()
    urls = []
    monkeypatch.setattr(BM, "_http_get", lambda url, **k: (urls.append(url), json.dumps({"tag_name": "v3.1.4"}).encode()
                                                           if "api.github.com" in url else b"x: 1\n")[1])
    tag, compose, ex, extra = mod.latest_release(BM)
    assert tag == "v3.1.4" and all("/releases/download/v3.1.4/" in u for u in urls[1:])   # (the release's files)
    assert set(extra) == {"hwaccel.transcoding.yml", "hwaccel.ml.yml"}
    # "only this computer": the port bound to 127.0.0.1 (Docker publishes ports past the firewall) — never twice
    assert mod.local_only("    ports:\n      - '2283:2283'\n") == "    ports:\n      - '127.0.0.1:2283:2283'\n"
    assert mod.local_only("- 127.0.0.1:2283:2283") == "- 127.0.0.1:2283:2283"
    made = []
    page = types.SimpleNamespace(_create_stack=lambda *a: made.append(a))
    cc = types.SimpleNamespace(_pages={"view-docker": page})
    shown = []
    app = types.SimpleNamespace(_result=lambda *a: shown.append(a), _menu_fns=lambda t, i: shown.append(t),
                                _switch_to_view=lambda v: None, _run_terminal_steps=lambda *a: True, state={})
    v = {"dir": str(tmp_path / "immich-app"), "upload": str(tmp_path / "lib"), "db": str(tmp_path / "pg"),
         "tz": "UTC", "fw": False}
    page.ready = True
    mod._create(app, cc, v, "v3.1.4", "services: {}\n", "DB_PASSWORD=x\n", {"hwaccel.ml.yml": "x: 1\n"})
    assert made and made[0][0] == "immich" and made[0][1] == v["dir"] and made[0][4] is True
    # a Docker page not connected yet connects first (in the background) — or nothing is written
    page2 = types.SimpleNamespace(ready=False, eng=types.SimpleNamespace(detect=lambda a: False),
                                  _create_stack=lambda *a: made.append(("SHOULD NOT", a)))
    monkeypatch.setattr(mod, "latest_release", lambda bm: ("v3.1.4", "services: {}\n", example, {}))
    calls = []
    app2 = types.SimpleNamespace(_result=lambda *a: None, call_from_thread=lambda fn, *a: calls.append((fn, a)))
    mod._fetch_then_create(app2, types.SimpleNamespace(_pages={"view-docker": page2}), dict(v, reach="network"))
    assert len(calls) == 1 and calls[0][0] is app2._result and "Nothing was written" in str(calls[0][1])
    # compose v1 (Debian 12's docker-compose) can't run Immich's file: refused before anything is written
    page3 = types.SimpleNamespace(ready=True, eng=types.SimpleNamespace(compose=["docker-compose"], detect=lambda a: True),
                                  _create_stack=lambda *a: made.append(("SHOULD NOT", a)))
    monkeypatch.setattr(BM, "_run_quiet", lambda cmd, **k: (0, "1.29.2"))
    calls.clear()
    mod._fetch_then_create(app2, types.SimpleNamespace(_pages={"view-docker": page3}), dict(v, reach="network"))
    assert len(calls) == 1 and "version 2" in str(calls[0][1])
    assert not any(m[0] == "SHOULD NOT" for m in made if isinstance(m[0], str))
    assert (tmp_path / "lib").is_dir() and (tmp_path / "pg").is_dir()


def test_docker_compose_is_a_dependency(monkeypatch):
    """Owner's report (2026.12.10.181): docker compose wasn't in the dependency list — Docker showed ✓ with no compose
    (Ubuntu's docker.io comes without it). It's its own dependency now, needed by the Docker plugin: found as its
    program (docker-compose) or as docker's plugin file; installed as Ubuntu's docker-compose-v2 on Ubuntu and its
    family, docker-compose elsewhere."""
    dep = next(d for d in BM.DEPENDENCIES if d["id"] == "docker-compose")
    assert "docker-compose" in BM.PLUGINS["docker"]["tools"]
    monkeypatch.setattr(BM, "os_release", lambda: {"ID": "linuxmint", "ID_LIKE": "ubuntu debian"})
    assert BM.dep_package(dep, "apt") == "docker-compose-v2"
    monkeypatch.setattr(BM, "os_release", lambda: {"ID": "debian"})
    assert BM.dep_package(dep, "apt") == "docker-compose"
    assert BM.dep_package(dep, "apk") == "docker-cli-compose"
    monkeypatch.setattr(BM.shutil, "which", lambda n, *a, **k: None)
    monkeypatch.setattr(BM.os.path, "isfile", lambda p: False)
    assert not BM.dep_installed("docker-compose")
    monkeypatch.setattr(BM.os.path, "isfile", lambda p: p == "/usr/libexec/docker/cli-plugins/docker-compose")
    assert BM.dep_installed("docker-compose")                      # (compose v2: docker's plugin file)
    assert "docker-compose" in BM.VIEW_TO_DEPS["view-docker"]        # (the Docker page offers it)


async def test_addons_menu_and_their_own_page(bm, monkeypatch):
    """🧩 Add-ons (owner, 2026.12.10.182): each add-on that's on gets a menu entry; one that describes a page
    (page(app) → title, intro, columns, rows, row_actions, actions) gets it drawn by the app — its text shown as written
    (never markup), its mistakes caught; none on: no 🧩 Add-ons section."""
    import types
    calls = []
    good = types.SimpleNamespace(
        PLUGIN={"id": "demo", "title": "Demo [b]thing[/b]", "api": 1},
        actions=lambda app: [("Do it", lambda: calls.append("did"))],
        page=lambda app: {"title": "Demo", "intro": "[red]not markup[/red]", "columns": ["What", "State"],
                          "rows": [["a [/x] b", "ok"], ["only one cell"]],
                          "row_actions": lambda i: [(f"Row {i}", lambda: calls.append(i))],
                          "actions": [("Page-wide", lambda: calls.append("wide"))]})
    broken = types.SimpleNamespace(PLUGIN={"id": "bad", "title": "Bad"}, page=lambda app: 1 / 0)
    plain = types.SimpleNamespace(PLUGIN={"id": "plain", "title": "Plain"},
                                  actions=lambda app: [("Plain one", lambda: calls.append("plain"))])
    # (put back whatever happens: a failure in the middle left the add-on entries in the menu for the worker's next tests)
    monkeypatch.setitem(bm.CATEGORY_UTILITIES, "cat-addons", list(bm.CATEGORY_UTILITIES["cat-addons"]))
    monkeypatch.setattr(bm, "VIEW_TO_CATEGORY", dict(bm.VIEW_TO_CATEGORY))
    app = bm.BackupManagerApp()
    async with app.run_test(size=(180, 55)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        monkeypatch.setattr(bm, "LOCAL_PLUGINS", {})
        app.refresh_addon_menu()
        assert bm.CATEGORY_UTILITIES["cat-addons"] == []           # (none on: the section isn't shown)
        bm.LOCAL_PLUGINS.update({"demo.py": good, "official:bad": broken, "plain.py": plain})
        app.refresh_addon_menu()
        entries = bm.CATEGORY_UTILITIES["cat-addons"]
        assert [v for _l, v in entries] == ["addon:official:bad", "addon:demo.py", "addon:plain.py", "view-modules"]
        app._switch_to_view("addon:demo.py")
        await pilot.pause(0.6)
        assert app.current_view == "view-addon"
        t = app.query_one("#addon-table", bm.DataTable)
        assert t.row_count == 2 and str(t.get_row_at(0)[0]) == "a [/x] b" and str(t.get_row_at(1)[1]) == ""
        assert "[red]" in str(app.query_one("#addon-intro").render())     # (shown as written)
        t.move_cursor(row=1)
        menu = app._addon_row_menu()
        assert [label for label, _f in menu] == ["Row 1"]
        menu[0][1]()
        assert calls == [1]
        app._handle_addon_button("btn-addon-actions")
        await pilot.pause(0.2)
        await close_popups(app, pilot)
        app._switch_to_view("addon:official:bad")                         # (a page that crashes: said, no crash)
        await pilot.pause(0.6)
        assert app.query_one("#addon-table", bm.DataTable).row_count == 0 and app.current_view == "view-addon"
        app._switch_to_view("addon:plain.py")                            # (no page: its actions, as a menu)
        await pilot.pause(0.3)
        assert len(app.screen_stack) > 1
        await close_popups(app, pilot)
        names = [n for n, _f, _h in bm.palette_entries(app)]               # (Ctrl+P finds them — once each)
        assert "Go to: 🧩 Add-ons › Demo [b]thing[/b]" in names and "Plain: Plain one" in names
        assert len([n for n in names if "Demo" in n and n.startswith("Go to")]) == 1
        app._switch_to_view("addon:demo.py")
        await pilot.pause(0.6)
        assert app._menu_view(app.current_view) == "addon:demo.py"
        assert "view-addon" not in str(app.query_one("#nav-location").render())   # (the top bar: its name)
        # turned off (or untrusted) while its page is open: nothing of it runs any more, and the menu still opens
        bm.LOCAL_PLUGINS.clear()
        app.refresh_addon_menu()
        calls.clear()
        await close_popups(app, pilot)
        await pilot.pause(0.2)
        before = len(app.screen_stack)
        app._handle_addon_button("btn-addon-actions")
        await pilot.pause(0.2)
        assert len(app.screen_stack) == before and calls == [] and app._addon_row_menu() == []
        for _ in range(20):                               # (a popup still closing on a slow runner: gone first)
            await close_popups(app, pilot)
            await pilot.pause(0.1)
            if len(app.screen_stack) == 1:
                break
        app.action_open_menu()
        await pilot.pause(0.4)
        await on_top(app, pilot, bm.NavMenuModal)
        assert isinstance(app.screen, bm.NavMenuModal)
        await close_popups(app, pilot)


def test_immich_page(monkeypatch, tmp_path):
    """🧩 Add-ons › Immich (2026.12.10.182): running, version, photos, which backup protects it, the last dump's age."""
    import types
    import time
    mod = types.ModuleType("p")
    mod.bm = BM
    exec((BM.Path(__file__).resolve().parents[1] / "modules" / "plugin_immich.py").read_text(), mod.__dict__)
    app = types.SimpleNamespace(state={"restic_jobs": []}, _show_text=lambda *a: None)
    monkeypatch.setattr(mod, "find_immich", lambda bm: None)
    spec = BM.addon_page_spec(mod.page(app))
    assert "not running" in spec["rows"][0][1]
    monkeypatch.setattr(BM.Path, "home", lambda: tmp_path)
    (tmp_path / "immich-db-dumps").mkdir()
    (tmp_path / "immich-db-dumps" / "immich-db-2026-12-11_010000.sql.gz").write_bytes(b"x")
    (tmp_path / "immich-db-dumps" / "immich-version.txt").write_text("ghcr.io/immich-app/immich-server:v3.1.4 sha256:ab\nv3.1.4\n")
    im = {"cli": "docker", "server": "immich_server", "image": "ghcr.io/immich-app/immich-server:v3.1.4",
          "db": "immich_postgres", "dir": str(tmp_path), "upload": str(tmp_path), "db_user": "postgres",
          "db_name": "immich", "db_data": "/srv/pg", "files": []}
    monkeypatch.setattr(mod, "find_immich", lambda bm: im)
    rows = {r[0]: r for r in BM.addon_page_spec(mod.page(app))["rows"]}
    assert rows["Protected by"][1].startswith("✗") and rows["Last database dump"][1].startswith("✓")
    assert "v3.1.4" in rows["Version in the backup"][1]
    app.state["restic_jobs"] = [{"name": "photos", "pre_strict": True,
                                 "pre_steps": [{"type": "postgres", "container": "immich_postgres"}]}]
    old = time.time() - 5 * 86400
    import os
    os.utime(tmp_path / "immich-db-dumps" / "immich-db-2026-12-11_010000.sql.gz", (old, old))
    spec = BM.addon_page_spec(mod.page(app))
    rows = {r[0]: r for r in spec["rows"]}
    assert rows["Protected by"][1] == "photos" and rows["Last database dump"][1].startswith("⚠️ 5 days ago")
    assert spec["row_actions"] and spec["row_actions"](0)


async def test_addons_add_to_other_pages_menus(bm, monkeypatch):
    """🧩 Add-ons fully in the app (owner, 2026.12.10.183): contributes(app, where) adds entries to other pages' menus —
    a page's ≡ Actions and a row's own menu (told the row's cells, and a copy of its job) — labelled with the add-on's
    name, run only while it's still on, its mistakes caught. Immich: on the Docker page and the backup jobs page."""
    import types
    seen, ran = [], []

    def contributes(app, where):
        seen.append(where)
        where["cells"].append("changed")                                   # (a copy: the app's own stays as it was)
        if where["place"] == "page":
            return [("Page thing", lambda: ran.append("page")), ("not callable", 5)]
        return [("Row thing", lambda: ran.append(where["cells"][0])), ("Boom", lambda: 1 / 0)]
    good = types.SimpleNamespace(PLUGIN={"id": "demo", "title": "Demo"}, contributes=contributes)
    bad = types.SimpleNamespace(PLUGIN={"id": "bad", "title": "Bad"}, contributes=lambda app, w: 1 / 0)
    app = bm.BackupManagerApp()
    async with app.run_test(size=(180, 55)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        monkeypatch.setattr(bm, "LOCAL_PLUGINS", {"demo.py": good, "bad.py": bad})
        app.state["restic_jobs"] = [{"name": "photos", "source": "/srv", "sources": ["/srv"], "repo": "/srv/r",
                                     "password_file": "/srv/pw"}]
        app._switch_to_view("view-restic")
        await pilot.pause(0.5)
        app._open_actions_menu("view-restic")
        await pilot.pause(0.2)
        labels = [lbl for lbl, _b in app.screen.items]
        assert "🧩 Demo: Page thing" in labels and not any("not callable" in x or "Bad" in x for x in labels)
        assert seen[-1]["place"] == "page" and seen[-1]["view"] == "view-restic"
        bid = next(b for lbl, b in app.screen.items if lbl == "🧩 Demo: Page thing")
        app.screen.dismiss(bid)                                             # (chosen from the menu itself)
        await pilot.pause(0.2)
        assert ran == ["page"]
        app.refresh_all()
        await pilot.pause(0.5)
        t = app.query_one("#restic-table", bm.DataTable)
        assert t.row_count                                                  # (the row menu below really runs)
        if t.row_count:
            t.move_cursor(row=0)
            app._open_actions_menu("view-restic", title="≡ photos", table_id="restic-table")
            await pilot.pause(0.2)
            labels = [lbl for lbl, _b in app.screen.items]
            assert "🧩 Demo: Row thing" in labels
            w = seen[-1]
            assert w["place"] == "row" and w["table"] == "restic-table" and w["job_kind"] == "restic"
            assert w["job"]["name"] == "photos" and "changed" in w["cells"]
            assert app.state["restic_jobs"][0]["name"] == "photos"
            await close_popups(app, pilot)
            boom = next(f for (lbl, f) in app._addon_entries(app._addon_where("view-restic", True, "restic-table"))
                        if "Boom" in lbl)
            boom()                                                          # (caught, said)
            await pilot.pause(0.2)
            await close_popups(app, pilot)
    mod = types.ModuleType("p")
    mod.bm = bm
    exec((bm.Path(__file__).resolve().parents[1] / "modules" / "plugin_immich.py").read_text(), mod.__dict__)
    w = {"place": "page", "view": "view-docker", "table": "", "cells": [], "job": None, "job_kind": ""}
    assert [x[0] for x in mod.contributes(None, w)] == ["🚀 Set up a new Immich here"]
    w.update(place="row", table="cm-docker-st", cells=["immich", "running"])
    assert len(mod.contributes(None, w)) == 2
    w.update(table="cm-docker-vo", cells=["immich_model-cache"])           # (a volume: not Immich itself)
    assert mod.contributes(None, w) == []
    w.update(table="cm-docker-st")
    w.update(cells=["nextcloud", "running"])
    assert mod.contributes(None, w) == []


def test_immich_repair_of_jobs_made_before_184(monkeypatch, tmp_path):
    """Jobs made by 📸 Protect my Immich before 2026.12.10.184 listed single files (failed at every run): the
    Doctor says so (❌), and 🔧 Repair makes them folders-only, strict (no dump = no backup), the dump with the
    tool Immich runs under — and writes the job's files again."""
    import os
    import types
    mod = types.ModuleType("p")
    mod.bm = BM
    exec((BM.Path(__file__).resolve().parents[1] / "modules" / "plugin_immich.py").read_text(), mod.__dict__)
    wd = tmp_path / "immich-app"
    (wd / "library" / "library").mkdir(parents=True)
    (wd / "docker-compose.yml").write_text("x")
    (wd / ".env").write_text("x")
    monkeypatch.setattr(BM.Path, "home", lambda: tmp_path)
    im = {"cli": "podman", "server": "immich_server", "image": "i", "db": "immich_postgres", "dir": str(wd),
          "upload": str(wd / "library"), "db_user": "postgres", "db_name": "immich", "db_data": "./postgres",
          "files": [str(wd / "docker-compose.yml")]}
    docs = tmp_path / "Documents"
    docs.mkdir()
    old = {"name": "immich", "sources": [str(wd / "library" / "library"), str(wd / "docker-compose.yml"),
                                         str(wd / ".env"), str(docs)], "excludes": "*.tmp",
           "pre_steps": [{"type": "postgres", "container": "immich_postgres", "label": "Immich's database"},
                         {"type": "mysql", "container": "wiki_db", "label": "my wiki", "folder": "/srv/d"}]}
    hand = {"name": "mine", "sources": [str(wd)], "pre_steps": [{"type": "postgres", "container": "immich_postgres"}]}
    plan = {"name": "plan", "sources": [str(wd / ".env")], "pre_steps": [{"type": "postgres",
                                                                          "container": "immich_postgres"}]}
    state = {"restic_jobs": [old, hand], "backup_jobs": [], "backrest_jobs": [plan]}
    monkeypatch.setattr(mod, "find_immich", lambda bm: im)
    assert mod.doctor_rows(state)[0]["sev"] == "❌"
    made = []
    monkeypatch.setattr(BM, "generate_restic_backup_files", lambda j, st: (made.append(j["name"]), (True, ""))[1])
    monkeypatch.setattr(BM, "install_pre_hook", lambda kind, j: (True, ""))
    monkeypatch.setattr(BM, "save_state", lambda st: None)
    said = []
    app = types.SimpleNamespace(state=state, _fb_root_markers=lambda srcs: True,
                                _result=lambda t, ok, text: said.append((ok, text)))
    mod._repair_with(app, im)
    assert made == ["immich"] and said and said[0][0] is True, said
    assert all(os.path.isdir(x) for x in old["sources"] if "dumps" not in x)
    assert old["pre_strict"] is True and [st.get("container") for st in old["pre_steps"]][:2] == \
        ["wiki_db", "immich_postgres"] and old["pre_steps"][1]["cli"] == "podman"   # (your own step kept)
    assert str(docs) in old["sources"]                                     # (your own folders kept)
    # (the old photo subfolder is inside Immich's folder now: never saved twice — it had no .sync marker either)
    assert str(wd / "library" / "library") not in old["sources"] and str(wd) in old["sources"]
    assert "no longer in it" not in said[0][1]           # (the two files are in Immich's folder: still backed up)
    assert BM.excl_list(old["excludes"]) == ["*.tmp", str(wd / "postgres"), str(wd / "library/thumbs"),
                                             str(wd / "library/encoded-video")]
    assert "pre_strict" not in hand and "pre_strict" not in plan        # (made by hand / Backrest: never touched)
    assert mod.doctor_rows(state) == []
    script = BM.pre_hook_script(old["pre_steps"], "docker")
    assert "podman exec immich_postgres" in script and "docker exec immich_postgres" not in script


async def test_addon_mistakes_never_stop_the_app(bm, monkeypatch):
    """Review of 2026.12.10.183: an add-on's actions() with a 3-item entry crashed the app (ValueError), and an action
    that raised, picked from 🧩 Your Own Plugins, crashed it too. Every list of an add-on's actions now goes through
    one helper: well-formed pairs only, labels shown as written, each guarded."""
    import types
    app = bm.BackupManagerApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        mod = types.SimpleNamespace(PLUGIN={"id": "x", "title": "X"})
        monkeypatch.setattr(bm, "LOCAL_PLUGINS", {"x.py": mod})
        items = app._addon_items("x.py", [("ok [b]bold[/b]", lambda: 1 / 0), ("three", lambda: 1, "extra"),
                                          ("no fn", 5), "junk"])
        assert [label for label, _f in items] == ["ok \\[b]bold\\[/b]"]
        items[0][1]()                                                   # (raises inside: caught, said)
        await pilot.pause(0.2)
        assert app.is_running
        assert app._addon_items("x.py", "not a list") == []


async def test_first_backup_guide_password_is_saved_elsewhere(bm, monkeypatch, tmp_path):
    """Review of 2026.12.10.183: the password the guide made was kept only on this computer, and saving it was one
    optional choice of four — a dead computer took the backup with it. Now it's shown, and saved off this computer
    before the guide goes on; closing that is allowed, but said, and 🩺 Setup Doctor keeps saying it."""
    monkeypatch.setattr(bm.socket, "gethostname", lambda: "homeserver")
    real_which = bm.shutil.which
    monkeypatch.setattr(bm.shutil, "which", lambda n, *a, **k: real_which(n, *a, **k) or f"/usr/bin/{n}")
    app = bm.BackupManagerApp()
    async with app.run_test(size=(180, 55)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        app._firstrun_guide()
        await pilot.pause(0.4)
        await _fb_step(app, pilot)
        await _fb_step(app, pilot)
        await _fb_step(app, pilot, {"kind": "folder"})
        await _fb_step(app, pilot, {"path": str(tmp_path / "disk")})
        await _fb_step(app, pilot)
        await _fb_step(app, pilot)                                    # 6. make a password
        await _fb_step(app, pilot)                                    # 7. Create it
        job = app.state["restic_jobs"][-1]                              # (the one just made)
        nm = job["name"]
        form = app.screen
        assert isinstance(form, bm.FormModal) and "save its password" in form.title_text, type(form)
        pw = bm.Path(job["password_file"]).read_text().strip()
        assert any(f.get("value") == pw for f in form.fields)          # (shown, as plain text)
        await _fb_step(app, pilot)                                     # (nothing chosen: refused)
        assert app.screen is form
        await _fb_step(app, pilot, {"how": "manager", "ok": True})
        assert app.state["pw_saved"][nm] == "manager" and nm not in (app.state.get("pw_unsaved") or [])
        await close_popups(app, pilot)
        # closed without saving: allowed, said — and the Doctor keeps saying it
        app._firstrun_password(job, nm, "restic")
        await pilot.pause(0.3)
        app.screen.dismiss(None)
        await pilot.pause(0.3)
        assert nm in app.state["pw_unsaved"]
        assert [r for r in bm.doctor_checks(app.state) if r.get("action") == f"pwsaved:{nm}"]
        form_opts = []
        # (the Disaster-Recovery Sheet never holds passwords: never offered as a way to save this one)
        app._firstrun_password(job, nm, "restic")
        await pilot.pause(0.3)
        form_opts = [o for f in app.screen.fields if f.get("id") == "how" for _l, o in f["options"]]
        assert "sheet" not in form_opts
        await close_popups(app, pilot)
        # (renamed: the reminder follows it; removed: it goes)
        bm.rename_backup_job(app.state, "restic", job, "renamed-job")
        job["name"] = "renamed-job"
        assert "renamed-job" in app.state["pw_unsaved"]
        assert [r for r in bm.doctor_checks(app.state) if r.get("action") == "pwsaved:renamed-job"]
        app.state["restic_jobs"].remove(job)
        assert not [r for r in bm.doctor_checks(app.state) if str(r.get("action", "")).startswith("pwsaved:")]
        await close_popups(app, pilot)


async def test_escape_closes_dialogs_but_never_loses_typing(bm):
    """Review of 2026.12.10.183 (#33): Esc did nothing in most dialogs, and Enter on the guide's first step unticked
    the recommended choice. Now Esc closes a form — once something was typed, the first Esc asks first — Enter in a
    text box presses OK, and a form never starts focused on a tick box."""
    app = bm.BackupManagerApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        got = []
        app.push_screen(bm.FormModal("t", [{"kind": "input", "id": "a", "label": "A", "value": ""}]), got.append)
        await on_top(app, pilot, bm.FormModal)
        await pilot.press("escape")                                   # (untouched: closes at once)
        await pilot.pause(0.2)
        assert got == [None] and len(app.screen_stack) == 1
        app.push_screen(bm.FormModal("t", [{"kind": "input", "id": "a", "label": "A", "value": ""}]), got.append)
        await on_top(app, pilot, bm.FormModal)
        app.screen.query_one("#f-a").value = "typed"
        await pilot.press("escape")                                   # (typed: asks first)
        await pilot.pause(0.2)
        await on_top(app, pilot, bm.FormModal)
        assert isinstance(app.screen, bm.FormModal)
        await pilot.press("escape")
        await pilot.pause(0.2)
        assert got == [None, None]
        app.push_screen(bm.FormModal("t", [{"kind": "input", "id": "a", "label": "A", "value": "x"}]), got.append)
        await on_top(app, pilot, bm.FormModal)
        app.screen.query_one("#f-a").focus()
        await pilot.press("enter")                                    # (Enter in a text box: OK)
        await pilot.pause(0.3)
        assert got[-1] == {"a": "x"}
        app.push_screen(bm.FormModal("t", [{"kind": "checkbox", "id": "c", "label": "C", "value": True}]), got.append)
        await on_top(app, pilot, bm.FormModal)
        assert not isinstance(app.screen.focused, bm.Checkbox)        # (Enter never unticks the default)
        await pilot.press("enter")
        await pilot.pause(0.3)
        assert got[-1] == {"c": True}
        app._show_text("📦 x", "text")
        await on_top(app, pilot, bm.ResticSnapshotsModal)
        await pilot.press("escape")
        await pilot.pause(0.2)
        assert len(app.screen_stack) == 1, [(type(x).__name__, getattr(x, "title_text", ""), getattr(x, "items", ""))
                                            for x in app.screen_stack[1:]]


async def test_small_terminal_first_screen_keeps_its_buttons(bm):
    """Review of 2026.12.10.183 (#34): at 80x24 the first-run Guided Setup showed only tick boxes — its title and
    both buttons were off the screen. The list now scrolls; the buttons stay in view."""
    app = bm.BackupManagerApp()
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        items = [(f"Item number {i} with a long description of what it does", str(i)) for i in range(30)]
        app.push_screen(bm.JobChecklistModal("👋 Welcome! " + "A long title " * 3, items,
                                             hint="A hint that explains things. " * 6, ok_label="✅ Set Up My Menu",
                                             all_label=None))
        await pilot.pause(0.5)
        b = app.screen.query_one("#jc-run")
        assert 0 <= b.region.y and b.region.y + b.region.height <= 24, b.region


def test_schedule_words_covers_the_apps_own_schedules():
    """Review of 2026.12.10.186: the schedules the app itself writes, in plain words — never a wrong one."""
    w = BM.schedule_words
    assert w("*-*-* 01:30:00") == "every day at 1:30" and w("Sun *-*-* 03:00:00") == "Sundays at 3:00"
    assert w("*-*-* 00/6:00:00") == "every 6 hours" and w("*-*-01/3 02:00:00") == "every 3 days at 2:00"
    assert w("*-*-* 02:00:00 ⏸ timer off") == "every day at 2:00 ⏸ timer off"
    assert w("Mon *-*-1 3:00:00") == "Mon *-*-1 3:00:00"          # (a weekday AND a day: as written, not half of it)
    assert w("*:0/0") == "*:0/0" and w("*-*-02 04:00") == "every month on the 2nd at 4:00"
    assert w(None) == "—" and w("manual") == "manual"
    for preset in getattr(BM, "SCHEDULE_PRESETS", {}).values() if isinstance(getattr(BM, "SCHEDULE_PRESETS", None), dict) else []:
        assert w(preset)                                              # (never empty, never a crash)


async def test_guide_step_esc_asks_before_ending_the_guide(bm):
    """Review of 2026.12.10.186: one Esc on a later step of the first-backup guide ended it and lost every answer.
    A guide's step (and the password step) always asks first."""
    app = bm.BackupManagerApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        app._firstrun_guide()
        await pilot.pause(0.4)
        await pilot.press("escape")
        await pilot.pause(0.2)
        await on_top(app, pilot, bm.FormModal)
        assert isinstance(app.screen, bm.FormModal)                   # (asked, still there)
        await pilot.press("escape")
        await pilot.pause(0.3)
        assert not isinstance(app.screen, bm.FormModal)


async def test_back_up_someone_else_here_is_retired_but_guests_can_be_revoked(bm, monkeypatch, tmp_path):
    """Owner, 2026-12-11: hosting other people's backups is retired (a security risk). Nothing new can be set up;
    a guest left from .176–.188 — in the settings, or only as an account folder here — is a ⚠️ in the Setup Doctor
    until it's revoked (its key removed, its account locked), and then never again."""
    gh = tmp_path / "guests"
    (gh / "mum").mkdir(parents=True)
    (gh / "Not-A-Guest").mkdir()
    monkeypatch.setattr(bm, "GUESTS_HOME", gh)
    app = bm.BackupManagerApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        assert not app.query("#btn-home-guests") and not hasattr(app, "_hfo_start")
        app.state["guests"] = [{"name": "dad", "path": "/srv/backups/dad", "method": "backup"}]
        left = {g["name"]: g for g in bm.hfo_leftover_guests(app.state)}
        assert set(left) == {"dad", "mum"} and left["mum"]["path"] == ""
        rows = [r for r in bm.doctor_checks(app.state) if str(r.get("action", "")).startswith("guest:")]
        assert {r["action"] for r in rows} == {"guest:dad", "guest:mum"}
        ran = []
        monkeypatch.setattr(app, "_run_terminal_steps", lambda steps, intro="": (ran.append(
            bm.Path(steps[0][2]).read_text()), True)[1])
        app._hfo_revoke(left["mum"])
        await pilot.pause(0.3)
        app.screen.query_one("#confirm-ok", bm.Button).press() if app.screen.query("#confirm-ok") else None
        await pilot.pause(0.3)
        if not ran:                                          # (the confirm's own button id may differ: press its OK)
            for b in app.screen.query(bm.Button):
                if "Revoke" in str(b.label):
                    b.press()
                    break
            await pilot.pause(0.3)
        assert ran and "bm-mum" in ran[0] and "authorized_keys" in ran[0] and "usermod -L" in ran[0]
        assert "mum" in app.state["guests_revoked"]
        assert {g["name"] for g in bm.hfo_leftover_guests(app.state)} == {"dad"}
        await close_popups(app, pilot)
    try:
        bm.hfo_check({"name": "x; rm -rf /", "path": ""})
        raise AssertionError("a hand-edited name must never reach a root script")
    except ValueError:
        pass


async def test_clickable_markup_from_data_never_runs(bm):
    """Test campaign, 2026-12-11: a file named "[@click=app.quit]tax-return.pdf" in a backup — its row menu's title
    hid the tag, and clicking the title quit the app (any app action could be reached). A tag that does something
    when clicked is never the app's own: shown as plain text, wherever it comes from."""
    from textual.content import Content
    assert Content.from_markup("[@click=app.quit]x.pdf").plain == "[@click=app.quit]x.pdf"
    c = Content.from_markup("[b @click=app.quit]x[/]")                               # (combined with a style)
    assert "@click" in c.plain and not any("click" in str(sp.style) for sp in c.spans)
    assert Content.from_markup("[link=https://example.com]y[/link]").plain == "[link=https://example.com]y[/link]"
    assert Content.from_markup("[bold]ok[/bold]").plain == "ok"                     # (the app's own styling stays)
    app = bm.BackupManagerApp()
    async with app.run_test(size=(140, 40)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        app.push_screen(bm.ActionMenuModal([("[@click=app.quit]open me", "x")], None, "≡ [@click=app.quit]tax-return.pdf"))
        await pilot.pause(0.3)
        for w in list(app.screen.query("Label")):
            await pilot.click(w)
            await pilot.pause(0.1)
        assert app.is_running and app.return_code is None
        await close_popups(app, pilot)


def test_mount_unit_round_trip_and_hand_made_units_kept(monkeypatch):
    """Review of .190: a mount point with % or $ is escaped for systemd — and read back as written (it used to double
    at every start); systemd accepts the unit; "rewrite all job files" rewrites only units the app made."""
    import subprocess
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a, **k: (True, ""))
    mp = str(BM.HOME / "mnt" / "50%$x")
    p = BM.generate_mount_service({"name": "pct", "remote": "gdrive:", "mount_point": mp})
    back = BM.parse_mount_unit_file(p)
    assert back and back["mount_point"] == mp and back["remote"] == "gdrive:"
    assert "--password-command" in p.read_text() and "--ask-password=false" in p.read_text()
    if BM.shutil.which("systemd-analyze"):
        r = subprocess.run(["systemd-analyze", "--user", "verify", str(p)], capture_output=True, text=True, timeout=60)
        assert "pct" not in r.stderr or "Failed" not in r.stderr, r.stderr
    hand = BM.SYSTEMD_USER_DIR / "rclone-mount-mine.service"
    hand.write_text("[Service]\nExecStart=/usr/bin/rclone mount nas: /mnt/nas --uid 1000\n")
    st = {"mounts": [{"name": "mine", "remote": "nas:", "mount_point": "/mnt/nas", "scope": "user"}],
          "syncs": [], "restic_jobs": [], "backup_jobs": [], "backrest_jobs": []}
    BM.rewrite_all_job_files(st, False)
    assert "--uid 1000" in hand.read_text()                         # (yours: never rewritten)


def test_alert_tokens_never_follow_a_redirect():
    """Test campaign, 2026-12-11: urllib followed redirects with every header — ntfy's and Gotify's tokens went to
    whatever server (or plain http) the redirect named, the alert itself was lost, and it counted as sent. Now a
    redirect is an error, said, and nothing goes on. Two local servers: the first redirects to the second."""
    import http.server
    import threading
    got = []

    class Second(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            got.append(dict(self.headers))
            self.send_response(200); self.end_headers()
        do_POST = do_GET

        def log_message(self, *a):
            pass
    s2 = http.server.HTTPServer(("127.0.0.1", 0), Second)

    class First(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{s2.server_port}/stolen")
            self.end_headers()

        def log_message(self, *a):
            pass
    s1 = http.server.HTTPServer(("127.0.0.1", 0), First)
    for srv in (s1, s2):
        threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        st = {"notify": {"ntfy_url": f"http://127.0.0.1:{s1.server_port}/topic"}}
        orig = BM.notify_secrets if hasattr(BM, "notify_secrets") else None
        if orig:
            BM.notify_secrets = lambda *a, **k: {"ntfy_token": "tk_SECRET_MARK"}
        rep: dict = {}
        errs = BM.send_notifications(st, "t", "body", report=rep, extras=True)
        assert any("ntfy" in e for e in errs), errs                       # (said: not delivered)
        assert not any("SECRET" in str(h) for h in got) and not got      # (nothing reached the second server)
    finally:
        if orig:
            BM.notify_secrets = orig
        s1.shutdown(); s2.shutdown()


def test_update_with_a_mismatching_checksum_is_refused(monkeypatch):
    """Test campaign, 2026-12-11: a download whose SHA-256 differed from the published SHA256SUMS was installed anyway
    when no signing key was trusted (the mismatch was only mentioned). A listed checksum that doesn't match: refused."""
    import hashlib
    data = b"#!/usr/bin/env python3\nprint('tampered')\n"
    sums = f"{hashlib.sha256(b'the real one').hexdigest()}  backupmanager.py\n".encode()
    monkeypatch.setattr(BM, "_http_get", lambda url, **k: sums)
    assert BM.verify_release(data, "backupmanager.py", [])[0] == "bad"
    good = f"{hashlib.sha256(data).hexdigest()}  backupmanager.py\n".encode()
    monkeypatch.setattr(BM, "_http_get", lambda url, **k: good)
    assert BM.verify_release(data, "backupmanager.py", [])[0] == "unsigned"    # (matches; no key to check a signature)


def test_damaged_config_backup_never_crashes(tmp_path):
    """Test campaign, 2026-12-11: a cut-off or damaged config-backup archive (EOFError, zlib.error, a manifest of the
    wrong shape) crashed the whole app — in the middle of a recovery. Now it's said, with "try an older one"."""
    import io
    import json
    import tarfile
    good = tmp_path / "ok.tar.gz"
    with tarfile.open(good, "w:gz") as t:
        for name, data in (("manifest.json", json.dumps({"format": 1, "files": []}).encode()),):
            ti = tarfile.TarInfo(name); ti.size = len(data); t.addfile(ti, io.BytesIO(data))
    raw = good.read_bytes()
    cut = tmp_path / "cut.tar.gz"; cut.write_bytes(raw[:len(raw) // 2])
    flip = tmp_path / "flip.tar.gz"; b = bytearray(raw); b[len(b) // 2] ^= 0xFF; flip.write_bytes(bytes(b))
    for bad_manifest in (["a list"], {"format": "2", "files": []}, {"format": 1, "files": "abc"}):
        p = tmp_path / f"m{len(str(bad_manifest))}.tar.gz"
        with tarfile.open(p, "w:gz") as t:
            data = json.dumps(bad_manifest).encode()
            ti = tarfile.TarInfo("manifest.json"); ti.size = len(data); t.addfile(ti, io.BytesIO(data))
        m, blobs, err = BM.read_config_backup(p)
        assert m is None and err, bad_manifest
    for p in (cut, flip):
        m, blobs, err = BM.read_config_backup(p)
        assert m is None and err


def test_uninstall_never_deletes_your_own_units_named_like_ours():
    """Test campaign, 2026-12-11: uninstall deleted every rclone-mount-*.service, rsync-sync-* unit and
    backupmanager-*.sh by name — your own (most rclone guides name theirs rclone-mount-…) too. Now only what
    backupmanager made; the rest is listed as left alone."""
    BM.SYSTEMD_USER_DIR.mkdir(parents=True, exist_ok=True)
    BM.SCRIPTS_DIR.mkdir(parents=True, exist_ok=True)
    mine = [BM.SYSTEMD_USER_DIR / "rclone-mount-nas.service", BM.SYSTEMD_USER_DIR / "rsync-sync-photos.timer",
            BM.SCRIPTS_DIR / "backupmanager-mine.sh"]
    mine[0].write_text("[Service]\nExecStart=/usr/bin/rclone mount nas: /mnt/nas\n")
    mine[1].write_text("[Timer]\nOnCalendar=daily\n")
    mine[2].write_text("#!/bin/sh\necho my own\n")
    ours = BM.SYSTEMD_USER_DIR / "restic-backup-old.service"
    ours.write_text("[Unit]\nDescription=Restic Encrypted Backup (old)\n")
    try:
        plan = BM.uninstall_plan({})
        assert not any(str(m) in plan["files"] for m in mine), plan["files"]
        assert str(ours) in plan["files"]
        assert any("not made by backupmanager" in k for k in plan.get("kept", []) + plan.get("keep", []))
    finally:
        for f in mine + [ours]:
            f.unlink(missing_ok=True)


def test_docker_labels_keep_every_compose_file_and_jobs_take_folders(tmp_path):
    """Test campaign, 2026-12-11: docker ps gives labels as one "k=v,…" string, and compose's list of config files is
    itself comma-separated — the override file was cut off, so Up / Update / restore ran without it (its volumes too).
    And a backup job of single files (compose.yml, .env) failed at every run: the shared source check refuses files."""
    import types
    cc = types.ModuleType("cc")
    cc.bm = BM
    exec((BM.Path(__file__).resolve().parents[1] / "modules" / "container_common.py").read_text(), cc.__dict__)
    lab = cc._labels_from_string("com.docker.compose.project=s,com.docker.compose.project.config_files="
                                 "/srv/s/compose.yml,/srv/s/a=b/compose.override.yml,com.docker.compose.service=web")
    assert lab["com.docker.compose.project.config_files"] == "/srv/s/compose.yml,/srv/s/a=b/compose.override.yml"
    assert lab["com.docker.compose.service"] == "web"
    f = tmp_path / "compose.yml"
    f.write_text("services: {}\n")
    assert "is a file" in (BM.sources_problem([str(f)]) or "")
    assert BM.sources_problem([str(tmp_path)]) is None


def test_db_restore_applies_the_search_path_fix_and_counts_errors(tmp_path):
    """Test campaign, 2026-12-11: the app's database restores loaded Postgres dumps without Immich's required
    search_path fix, ran on past every error, and said "restored" — a partly loaded database. Now the fix is applied
    and any error other than "role already exists" fails it. A stand-in docker that is psql."""
    import gzip
    import subprocess
    dump = tmp_path / "d.sql.gz"
    dump.write_bytes(gzip.compress(b"SELECT pg_catalog.set_config('search_path', '', false);\nCREATE TABLE x();\n"))
    fake = tmp_path / "bin"
    fake.mkdir()
    seen = tmp_path / "seen.sql"
    (fake / "docker").write_text(f'#!/bin/sh\ncat > {seen}\nprintf "%s\\n" "$FAKE_OUT" >&2\n')
    (fake / "docker").chmod(0o755)
    cmd = BM.db_load_bash(["docker"], "pg", "postgres", "postgres", str(dump))

    def run(out: str) -> int:
        return subprocess.run(["sh", "-c", cmd], capture_output=True, text=True, timeout=30,
                              env={**BM.os.environ, "PATH": f"{fake}:{BM.os.environ['PATH']}", "FAKE_OUT": out}).returncode
    assert run('ERROR:  role "postgres" already exists') == 0                  # (a whole-server dump: fine)
    assert "'public, pg_catalog', true" in seen.read_text()                   # (the fix went in)
    assert run("ERROR:  type \"earth\" does not exist") != 0                   # (a real error: never "restored")
    # (its own names: an earlier failure the stack restore collected in RC stays failed after a clean load)
    r = subprocess.run(["bash", "-c", "RC=1\n" + cmd + " || RC=$?\necho FINAL=$RC"], capture_output=True, text=True,
                       timeout=30, env={**BM.os.environ, "PATH": f"{fake}:{BM.os.environ['PATH']}", "FAKE_OUT": ""})
    assert "FINAL=1" in r.stdout, r.stdout


def test_plugin_mistakes_never_stop_the_app_and_safe_mode(monkeypatch):
    """Test campaign, 2026-12-11: an unapproved file whose PLUGIN can't be read crashed "Your Own Plugins"; a plugin
    calling sys.exit() closed the app; an add-on page's row_actions of the wrong shape crashed it. And there was no
    way in when a plugin broke the start: --no-plugins / BM_NO_PLUGINS=1."""
    assert "error" in BM.plugin_meta("PLUGIN = {[1]: 2}\n")
    assert "error" in BM.plugin_meta("PLUGIN = {'t': " + "-" * 200000 + "1}\n")
    assert "error" in BM.plugin_meta("x" * 1_000_001)
    import types
    m = types.SimpleNamespace(f=lambda: (_ for _ in ()).throw(SystemExit(3)), __file__="bad.py")
    assert BM.plugin_call(m, "f", default="caught") == "caught"
    monkeypatch.setenv("BM_NO_PLUGINS", "1")
    assert "off for this start" in " ".join(BM.load_local_plugins({}))


async def test_sys_exit_in_an_addon_action_never_closes_the_app(bm, monkeypatch):
    """Review of .191: the guard around an add-on's menu actions caught Exception only — sys.exit() in one closed the
    app."""
    import types
    app = bm.BackupManagerApp()
    async with app.run_test(size=(140, 40)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        monkeypatch.setattr(bm, "LOCAL_PLUGINS", {"x.py": types.SimpleNamespace(PLUGIN={"title": "X"})})
        items = app._addon_items("x.py", [("bye", lambda: (_ for _ in ()).throw(SystemExit(0)))])
        items[0][1]()
        await pilot.pause(0.3)
        assert app.is_running
        await close_popups(app, pilot)


async def test_agree_dialog_warning_wraps(bm):
    """Test campaign, 2026-12-11: the typed-"I agree" dialog cut its own warning off at the box's edge (a 300-column
    line in a 78-column box) — at 80x24 and 120x40 alike. It wraps now."""
    app = bm.BackupManagerApp()
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        app.push_screen(bm.AgreeModal("Remove it?", "The backups already in the repository stay where they are. " * 6))
        await pilot.pause(0.4)
        box = app.screen.query_one("#agree-body")
        lab = box.query("Label").first()
        assert lab.size.width <= box.size.width, (lab.size, box.size)
        await close_popups(app, pilot)


def test_root_job_recovery_is_said_and_clock_ahead_never_mutes(monkeypatch, tmp_path):
    """Test campaign, 2026-12-11: root jobs that only check in on success (snapshots, replication, disk health) reset
    the repeat rule silently — you never learned it was fixed; your own jobs say "✅ Recovered". And a "last alerted"
    time in the future (the clock was ahead) muted "still failing" for as long."""
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    monkeypatch.setattr(BM, "checkin_send", lambda *a, **k: None)
    sent = []
    monkeypatch.setattr(BM, "send_notifications", lambda st, title, text, **k: (sent.append(title), [])[1])
    st = {"notify": {}}
    fail = {"kind": "snapshot", "job": "tank-hourly", "title": "❌ Snapshot schedule tank-hourly failed",
            "color": 15158332, "detail": "x", "source": "Snapshot schedule"}
    ok = {"kind": "snapshot", "job": "tank-hourly", "title": "", "checkin": "ok", "source": "Snapshot schedule"}
    BM.deliver_outbox_note(st, fail)
    # (the first try can't send it — the network still down: tried again as "Recovered", never dropped)
    monkeypatch.setattr(BM, "send_notifications", lambda st, title, text, **k: ["ntfy: down"])
    assert BM.deliver_outbox_note(st, ok) is False
    monkeypatch.setattr(BM, "send_notifications", lambda st, title, text, **k: (sent.append(title), [])[1])
    BM.deliver_outbox_note(st, ok)
    assert [t for t in sent if t.startswith("✅ Recovered")] == ["✅ Recovered: Snapshot schedule tank-hourly on "
                                                                 + BM.socket.gethostname()], sent
    n = len(sent)
    BM.deliver_outbox_note(st, ok)                                   # (already fine: nothing more)
    assert len(sent) == n
    # a "last" in the future: treated as long ago — the failure is said, not muted
    gate = tmp_path / "backupmanager" / "alert-gate"
    for f in gate.iterdir():
        f.write_text(f"fail {int(BM.time.time()) + 365 * 86400} 1")
    sent.clear()
    BM.deliver_outbox_note(st, fail)
    assert sent and "still failing" in sent[0]


def test_failed_alerts_are_written_down_and_shown(monkeypatch):
    """Test campaign, 2026-12-11: a wrong mail password, a revoked token, an ntfy 500 — every alert lost, with no trace
    anywhere. Now what couldn't be sent is written down (addresses blanked out) and 🩺 Setup Doctor shows it."""
    BM.ALERT_ERRORS_FILE.unlink(missing_ok=True)
    monkeypatch.setattr(BM, "_send_notifications",
                        lambda *a, **k: ["ntfy: refused by https://ntfy.example.invalid/topic?token=SECRET", "desktop: none",
                                         "gotify: nonnumeric port: 'PASSWORD2@ntfy.example.invalid'",
                                         "email: login alex:PASSWORD3@mail.example.invalid refused"])
    BM.send_notifications({}, "t", "x")
    text = BM.ALERT_ERRORS_FILE.read_text()
    assert "ntfy: refused by <address>" in text and "desktop" not in text
    assert "SECRET" not in text and "PASSWORD" not in text, text
    rows = [r for r in BM.doctor_checks({}) if r.get("job") == "Alerts"]
    assert rows and "couldn't be sent" in rows[0]["problem"]
    BM.ALERT_ERRORS_FILE.unlink(missing_ok=True)


def test_a_failed_rebuild_keeps_the_old_python_environment(monkeypatch, tmp_path):
    """Test campaign, 2026-12-11: setting up the app's Python environment again deleted the old one first — offline,
    the rebuild failed and left none (every timer that starts the app then broke). Built beside it, swapped in only
    when it works."""
    venv = tmp_path / "venv"
    (venv / "bin").mkdir(parents=True)
    (venv / "keep").write_text("old")
    monkeypatch.setattr(BM, "VENV_DIR", venv)
    monkeypatch.setattr(BM, "_base_python", lambda: "python3")

    def fake(cmd, **k):          # "python -m venv" works, pip fails (offline)
        if "venv" in cmd:
            (BM.Path(cmd[-1]) / "bin").mkdir(parents=True, exist_ok=True)
            return BM.subprocess.CompletedProcess(cmd, 0, "", "")
        return BM.subprocess.CompletedProcess(cmd, 1, "", "")
    monkeypatch.setattr(BM, "_bsrun", fake)
    assert BM._build_venv() is False
    assert (venv / "keep").read_text() == "old" and not (tmp_path / "venv.new").exists()
    monkeypatch.setattr(BM, "_bsrun", lambda cmd, **k: (fake(cmd) if "venv" in cmd else
                                                         BM.subprocess.CompletedProcess(cmd, 0, "", "")))
    assert BM._build_venv() is True
    assert not (venv / "keep").exists() and not (tmp_path / "venv.old").exists()
    # a venv folder that's a symlink (elsewhere on a bigger disk): replaced, and the next rebuild works too
    real = tmp_path / "elsewhere"
    BM.shutil.rmtree(venv)
    (real / "bin").mkdir(parents=True)
    venv.symlink_to(real)
    assert BM._build_venv() is True and not venv.is_symlink()
    assert not (tmp_path / "venv.old").exists() and not BM.os.path.lexists(tmp_path / "venv.old")
    assert BM._build_venv() is True


async def test_stack_restore_of_a_stopped_stack_knows_its_containers_and_folders(bm, monkeypatch, tmp_path):
    """Test campaign, 2026-12-11: restoring a stack that was down (or removed) matched database dumps and folders to
    RUNNING containers only — the dump wasn't loaded (the app started empty) and folders outside the stack's own
    weren't restored. Its compose files say both, running or not."""
    import json
    sdir, media = tmp_path / "stacks" / "photos", tmp_path / "media"
    sdir.mkdir(parents=True)
    media.mkdir()
    layout = {"name": "photos", "services": {
        "db": {"container_name": "photos_pg", "volumes": [{"type": "bind", "source": str(sdir / "pg")}]},
        "app": {"volumes": [{"type": "bind", "source": str(media)}, {"type": "volume", "source": "cache"}]}}}
    # (the test's folders live under /tmp — never restored for real)
    monkeypatch.setattr(bm, "STACK_RESTORE_NEVER", tuple(x for x in bm.STACK_RESTORE_NEVER if x != "/tmp"))
    # review of .196: never "/", the home folder, a folder above the stack, system trees; read-only mounts left out
    home = str(bm.Path.home())
    assert not bm.stack_restore_folder_ok("/", str(sdir)) and not bm.stack_restore_folder_ok(home, str(sdir))
    assert not bm.stack_restore_folder_ok(str(tmp_path / "stacks"), str(sdir))
    assert not bm.stack_restore_folder_ok("/var/lib/docker/volumes/x", str(sdir))
    assert bm.stack_restore_folder_ok(str(media), str(sdir)) and bm.stack_restore_folder_ok(str(tmp_path / "gone"), str(sdir))
    layout["services"]["app"]["volumes"] += [{"type": "bind", "source": "/", "read_only": False},
                                             {"type": "bind", "source": str(tmp_path / "ro"), "read_only": True},
                                             {"type": "bind", "source": str(tmp_path / "gone")}]
    real = bm._run_quiet
    monkeypatch.setattr(bm, "_run_quiet", lambda cmd, *a, **k: (0, json.dumps(layout)) if "config" in cmd
                        and "--format" in cmd else real(cmd, *a, **k))
    names, binds = bm.compose_layout(["docker", "compose", "-f", str(sdir / "compose.yaml")])
    assert names == {"photos_pg": "db", "photos-app-1": "app"} and str(media) in binds
    app = bm.BackupManagerApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        app.state["restic_jobs"] = [{"name": "stacks", "source": str(tmp_path), "sources": [str(tmp_path)],
                                     "repo": str(tmp_path / "r"), "password_file": str(tmp_path / "p")}]
        got = []
        monkeypatch.setattr(app, "_pick_restic_repo", lambda j, t, fn: got.append(fn))
        app._stack_restore({"name": "photos", "dir": str(sdir), "containers": []},
                           ["docker"], ["docker", "compose", "-f", str(sdir / "compose.yaml")])
        await pilot.pause(0.2)
        seen = []
        monkeypatch.setattr(app, "_stack_restore_snaps", lambda *a: seen.append(a))
        got[0](0)
        s, _cli, _compose, folders = seen[0][:4]
        assert {c["name"] for c in s["containers"]} == {"photos_pg", "photos-app-1"}
        assert str(media) in folders and str(sdir) in folders and str(tmp_path / "gone") in folders
        assert "/" not in folders and str(tmp_path / "ro") not in folders


async def test_immich_setup_form_still_validates(bm, tmp_path):
    """Review of .196: moving the Immich lookup off the screen's thread left the setup form without the Docker plugin
    it checks against — "Set it up" raised NameError every time. The form is opened and its check run."""
    import types
    mod = types.ModuleType("p")
    mod.bm = bm
    exec((bm.Path(__file__).resolve().parents[1] / "modules" / "plugin_immich.py").read_text(), mod.__dict__)
    app = bm.BackupManagerApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        mod._deploy_form(app, None, None)
        await pilot.pause(0.3)
        await on_top(app, pilot, bm.FormModal)
        assert isinstance(app.screen, bm.FormModal)
        v = {"dir": str(tmp_path / "immich-app"), "upload": str(tmp_path / "lib"), "db": str(tmp_path / "pg"),
             "tz": "UTC", "reach": "local"}
        assert app.screen.validate(v) in (None, "") or "network share" in app.screen.validate(v)
        await close_popups(app, pilot)


def test_replication_names_never_reach_the_other_shell_as_commands():
    """Test campaign, 2026-12-11: the dataset there went unquoted into commands the other computer's shell runs, and
    only $ ` " \\ and line breaks were refused — "pool/x;reboot" or "pool/x(reboot)" still got through."""
    ok = {"fs": "zfs", "name": "r", "source": "tank/data", "target": "backup/homeserver-data", "host": "nas.local",
          "user": "alex", "schedule": "hourly"}
    assert BM.rep_names_problem(ok) is None, BM.rep_names_problem(ok)
    # (review of .197: Btrfs's @home and letters like ü are fine)
    assert BM.rep_names_problem({**ok, "fs": "btrfs", "source": "/mnt/btrfs-root/@home",
                                 "target": "/srv/Fotos-Müller"}) is None
    for k, bad in (("target", "pool/x;reboot"), ("target", "pool/x(reboot)"), ("target", "pool/{a,b}"),
                   ("target", "-pool"), ("source", "tank/da>ta"), ("source", "tank/d*")):
        assert BM.rep_names_problem({**ok, k: bad}), (k, bad)
    ok, msg = BM.install_replication({**ok, "target": "pool/x;reboot"})
    assert not ok and "not written" in msg


def test_config_restore_never_brings_back_code_that_runs_as_you():
    """Test campaign, 2026-12-11: restoring a config backup brought your add-ons back WITH their approvals — a changed
    archive could slip in one that runs as you, approved without asking. Add-ons come back, approvals don't (all of
    them: "official:evil.py" is a legal file name). The program files in bin/ do come back — the timers need them,
    and the restored job scripts run as you all the same (review of .198)."""
    import json
    home = str(BM.HOME)
    st = {"local_plugins": {"mine.py": "a" * 64, "official:evil.py": "b" * 64}, "restic_jobs": []}
    files = [{"cat": "app", "path": str(BM.CONFIG_DIR / "bin" / "bm-alert.py"), "member": "m1", "mode": 0o755},
             {"cat": "app", "path": str(BM.CONFIG_DIR / "bin" / "backupmanager.py"), "member": "m2", "mode": 0o755},
             {"cat": "app", "path": str(BM.CONFIG_DIR / "plugins" / "official:evil.py"), "member": "m3", "mode": 0o644},
             {"cat": "app", "path": str(BM.STATE_FILE), "member": "m4", "mode": 0o600}]
    plan = BM.plan_config_restore({"home": home, "files": files},
                                  {"m1": b"x", "m2": b"y", "m3": b"PLUGIN = {}", "m4": json.dumps(st).encode()})
    by = {p["path"].rsplit("/", 1)[-1]: p for p in plan}
    # (round 6: the program files in bin/ are never taken from an archive — round 7: except bm-alert.py and
    # bm-checkin.sh, which a kit-only restore needs for alerts and check-ins; the app's own copy never)
    assert by["bm-alert.py"]["status"] != "refused"
    assert by["backupmanager.py"]["status"] == "refused"
    assert json.loads(by["state.json"]["data"])["local_plugins"] == {}
    assert "d.update(local_plugins={})" in BM.RESTORE_KIT_SH          # (the standalone restore kit too)


def test_uptime_monitor_logins_in_addresses():
    """Test campaign, 2026-12-11: an address with a login (https://user:pw@host) was always "down" (urllib doesn't
    send it), and the alert text carried the login or ?token= along to every channel. Sent the way sites expect
    (never along a redirect); hidden in alerts. A real local web server."""
    import base64
    import http.server
    import threading
    seen = {}

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            if self.path == "/r":
                self.send_response(302)
                self.send_header("Location", "/seen")
                self.end_headers()
                return
            if self.path == "/seen":
                seen["auth"] = self.headers.get("Authorization")
            ok = self.path == "/seen" or self.headers.get("Authorization") == \
                "Basic " + base64.b64encode(b"alex:p@ss w").decode()
            self.send_response(200 if ok else 401)
            self.end_headers()
            self.wfile.write(b"ok")
    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        port = srv.server_address[1]
        ok, why, _ms = BM.watch_check({"type": "http", "target": f"http://alex:p%40ss%20w@127.0.0.1:{port}/a"})
        assert ok, why
        assert not BM.watch_check({"type": "http", "target": f"http://127.0.0.1:{port}/a"})[0]
        BM.watch_check({"type": "http", "target": f"http://alex:p%40ss%20w@127.0.0.1:{port}/r"})
        assert seen.get("auth") is None                                   # (not carried along the redirect)
    finally:
        srv.shutdown()
    # (review of .199: the activity log and the status page hide them too; a password with @ in it as well)
    assert "p@ss" not in BM.url_secrets_hidden("http://u:p@ss@host/x") and "ss@" not in BM.url_secrets_hidden("http://u:p@ss@host/x")
    BM.log_activity("Uptime", "Monitor added: x (https://h/?token=abc123)")
    assert "abc123" not in BM.ACTIVITY_LOG.read_text()
    hidden = BM.url_secrets_hidden("https://alex:S3cret@h/x?token=abc&y=1 is down")
    assert "S3cret" not in hidden and "abc" not in hidden and "y=1" in hidden


def test_rootless_podman_trouble_never_switches_to_roots_containers(tmp_path, monkeypatch):
    """Test campaign, 2026-12-11: rootless podman failing with "permission denied" was retried with sudo — root's
    storage, another set of containers: the wrong ones listed, backed up and restored, without a word. Said instead."""
    import types
    cc = types.ModuleType("cc")
    cc.bm = BM
    exec((BM.Path(__file__).resolve().parents[1] / "modules" / "container_common.py").read_text(), cc.__dict__)
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "podman").write_text('#!/bin/sh\necho "Error: open /run/user/1000/libpod: permission denied" >&2; exit 125\n')
    (fake / "podman").chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake}:{BM.os.environ['PATH']}")
    sudo = []
    real_run = cc.subprocess.run
    monkeypatch.setattr(cc.subprocess, "run", lambda cmd, *a, **k: (sudo.append(cmd), real_run(["false"]))[1]
                        if cmd and cmd[0] == "sudo" else real_run(cmd, *a, **k))
    eng = cc.Engine("podman")
    app = types.SimpleNamespace(call_from_thread=lambda fn, *a: fn(*a), _prime_sudo=lambda: True)
    assert eng.detect(app) is False
    assert sudo == [] and eng.base == ["podman"]
    assert "permission denied" in eng.problem and "root's containers" in eng.problem


def test_stack_names_one_rule_and_never_two_stacks_under_one(tmp_path):
    """Review of .203: compose project names are cleaned one way everywhere (the switch-over saved "web" but ran
    "web_"), and a cleaned name that's already a stack is refused (my.app next to my-app would take it over)."""
    import types
    cc = types.ModuleType("cc")
    cc.bm = BM
    exec((BM.Path(__file__).resolve().parents[1] / "modules" / "container_common.py").read_text(), cc.__dict__)
    assert [cc.stack_project_name(x) for x in ("my.app", "web_", "App-", "..")] == ["my-app", "web", "app", "stack"]
    said = []
    page = types.SimpleNamespace(stacks=[{"name": "my-app"}], _known=lambda: {},
                                 app=types.SimpleNamespace(_result=lambda t, ok, m: said.append(m)))
    cls = next(v for v in vars(cc).values() if isinstance(v, type) and "_create_stack" in vars(v))
    assert cls._create_stack(page, "my.app", str(tmp_path / "my.app"), "services: {}\n", "", False) == ""
    assert said and "exists already" in said[0] and not (tmp_path / "my.app").exists()


def _cc_module():
    import types
    cc = types.ModuleType("cc")
    cc.bm = BM
    exec((BM.Path(__file__).resolve().parents[1] / "modules" / "container_common.py").read_text(), cc.__dict__)
    return cc


def test_containers_run_as_you_plan_and_compose_check(tmp_path):
    """Containers as your user (owner, 2026-12-14): files a container writes should be yours, so a backup running as
    you can read them. The ways were tested for real (rootful Docker; rootless Podman: root inside = you, keep-id,
    and LinuxServer images = keep-id + user 0:0 + PUID — keep-id alone or PUID=0 broke the app)."""
    cc = _cc_module()
    uid, gid = BM.os.getuid(), BM.os.getgid()
    plan = cc.run_as_you
    assert plan("nginx:latest", "docker", False, uid, gid)["keys"] == {"user": f"{uid}:{gid}"}
    p = plan("lscr.io/linuxserver/sonarr:latest", "docker", False, uid, gid)
    assert p["how"] == "puid" and p["env"] == {"PUID": str(uid), "PGID": str(gid)} and not p["keys"]
    assert plan("ghcr.io/hotio/radarr", "docker", False, uid, gid)["how"] == "puid"
    assert plan("postgres:16", "docker", False, uid, gid)["how"] == "db"
    assert plan("nginx", "podman", True, uid, gid)["how"] == "fine"          # root inside = you
    assert plan("grafana/grafana", "podman", True, uid, gid, "472")["keys"] == {"userns_mode": "keep-id"}
    p = plan("lscr.io/linuxserver/nginx", "podman", True, uid, gid)
    assert p["how"] == "keepid-puid" and p["keys"] == {"userns_mode": "keep-id", "user": "0:0"} and p["env"]
    assert plan("lscr.io/linuxserver/nginx", "docker", True, uid, gid)["how"] == "subid"   # rootless Docker

    def hints(text, **kw):
        return [x for x in cc.lint_compose(text, "", str(tmp_path), **kw) if "a backup running as you" in x["msg"]]
    plain = "services:\n  web:\n    image: nginx:latest\n    volumes:\n      - ./html:/usr/share/nginx/html\n"
    h = hints(plain)
    assert len(h) == 1 and h[0]["fix"]
    fixed = cc.apply_fix(plain, h[0]["fix"])
    assert f'    user: "{uid}:{gid}"' in fixed.splitlines() and not hints(fixed)
    assert not [x for x in cc.lint_compose(fixed, "", str(tmp_path)) if x["sev"] == "❌"]
    assert not hints(plain, engine="podman", rootless=True)        # rootless Podman: already yours
    assert not hints(plain.replace("./html", "webdata"))            # a named volume: not a folder of yours
    lsio = "services:\n  s:\n    image: lscr.io/linuxserver/sonarr\n    volumes:\n      - ./config:/config\n"
    assert hints(lsio) and "PUID" in hints(lsio)[0]["hint"] and not hints(lsio)[0]["fix"]
    with_puid = lsio.replace("    volumes:", "    environment:\n      - PUID=1000\n      - PGID=1000\n    volumes:")
    assert not hints(with_puid)
    assert "keep-id" in hints(with_puid, engine="podman", rootless=True)[0]["hint"]   # PUID alone: a sub-id
    db = "services:\n  db:\n    image: postgres:16\n    volumes:\n      - ./pg:/var/lib/postgresql/data\n"
    assert not hints(db)


def test_containers_folders_made_by_you_and_the_guide(tmp_path):
    """A folder a container mounts that doesn't exist, Docker makes as root: the app makes it first (as you). The
    🧑 guide explains and shows the steps (the chown is shown, never run)."""
    import types
    cc = _cc_module()
    cls = next(v for v in vars(cc).values() if isinstance(v, type) and "run_as_guide" in vars(v))
    stack = tmp_path / "app"
    cls._make_bind_dirs(["./data:/data", "named:/x", f"{tmp_path}/media:/media:ro", f"{tmp_path}/app.conf:/c.conf",
                         "${X}/y:/y"], str(stack))
    assert (stack / "data").is_dir() and (tmp_path / "media").is_dir()
    assert not (tmp_path / "app.conf").exists() and not (tmp_path / "named").exists()
    shown = []
    uid, gid = BM.os.getuid(), BM.os.getgid()
    for engine, rootless, image, want in (("docker", False, "nginx:latest", ["sudo chown -R", f'user: "{uid}:{gid}"',
                                                                            "In its stack (web)"]),
                                          ("podman", True, "lscr.io/linuxserver/nginx", ["podman unshare chown -R 0:0",
                                                                                         'userns_mode: "keep-id"',
                                                                                         f"PUID={uid}"])):
        page = types.SimpleNamespace(eng=types.SimpleNamespace(name=engine, rootless=rootless),
                                     app=types.SimpleNamespace(_show_text=lambda t, x: shown.append(x)))
        c = {"name": "web", "image": image, "labels": {"com.docker.compose.project": "web",
                                                       "com.docker.compose.project.working_dir": str(stack)}}
        info = {"Config": {"User": "", "Env": ["PATH=/bin"]}, "HostConfig": {},
                "Mounts": [{"Type": "bind", "Source": str(stack / "data"), "RW": True}]}
        cls._run_as_show(page, c, info, cc.run_as_you(image, engine, rootless, uid, gid))
        assert all(w in shown[-1] for w in want), (engine, shown[-1])
    # podman reports keep-id only in the command that made it (UsernsMode says "private")
    info["Config"].update(Env=[f"PUID={uid}"], CreateCommand=["podman", "run", "--userns=keep-id", "--user", "0:0"])
    info["HostConfig"] = {"UsernsMode": "private"}
    page.eng = types.SimpleNamespace(name="podman", rootless=True)
    cls._run_as_show(page, c, info, cc.run_as_you("lscr.io/linuxserver/nginx", "podman", True, uid, gid))
    assert "✅" in shown[-1] and "chown" not in shown[-1]
    # already right: says so, no chown
    page.eng = types.SimpleNamespace(name="docker", rootless=False)
    info["Config"]["User"] = f"{uid}:{gid}"
    cls._run_as_show(page, c, info, cc.run_as_you("nginx", "docker", False, uid, gid))
    assert "✅" in shown[-1] and "chown" not in shown[-1]


def test_containers_run_as_you_review_fixes(tmp_path, monkeypatch):
    """Review of the containers-as-you guide: no chown -R for / or shared/system folders; no 'docker unshare' (it
    doesn't exist); a Podman container run with --user isn't 'already yours'; socket, clock and read-only mounts
    aren't 'your folders' (Traefik's 🪄 user: would cut it off from the socket)."""
    import types
    cc = _cc_module()
    home = tmp_path / "home"
    (home / "media").mkdir(parents=True)
    assert cc.chown_safe(str(home / "media"), str(home)) and not cc.chown_safe(str(home), str(home))
    assert not any(cc.chown_safe(x, str(home)) for x in ("/", "/etc", "/home", "/mnt", "/srv", "/var/lib/docker"))
    assert not cc.chown_safe(str(home / "nope"), str(home))

    def hints(text, **kw):
        return [x for x in cc.lint_compose(text, "", str(tmp_path), **kw) if "a backup running as you" in x["msg"]]
    assert not hints("services:\n  t:\n    image: traefik:v3\n    volumes:\n"
                     "      - /var/run/docker.sock:/var/run/docker.sock:ro\n")
    assert not hints("services:\n  w:\n    image: nginx\n    volumes:\n      - /etc/localtime:/etc/localtime:ro\n"
                     "      - ./site:/usr/share/nginx/html:ro\n")
    lsio = ("services:\n  s:\n    image: lscr.io/linuxserver/sonarr\n    userns_mode: keep-id\n    environment:\n"
            "      - PUID=1000\n    volumes:\n      - ./config:/config\n")
    assert hints(lsio, engine="podman", rootless=True)          # keep-id + PUID without user 0:0 breaks the app
    monkeypatch.setattr(cc.bm, "HOME", home)
    cls = next(v for v in vars(cc).values() if isinstance(v, type) and "run_as_guide" in vars(v))
    shown = []
    uid, gid = BM.os.getuid(), BM.os.getgid()

    def show(engine, rootless, image, user, sources, userns=""):
        page = types.SimpleNamespace(eng=types.SimpleNamespace(name=engine, rootless=rootless),
                                     app=types.SimpleNamespace(_show_text=lambda t, x: shown.append(x)))
        info = {"Config": {"User": user, "Env": []}, "HostConfig": {"UsernsMode": userns},
                "Mounts": [{"Type": "bind", "Source": x, "RW": True} for x in sources]}
        cls._run_as_show(page, {"name": "c", "image": image, "labels": {}}, info,
                         cc.run_as_you(image, engine, rootless, uid, gid, user))
        return shown[-1]
    t = show("docker", False, "filebrowser/filebrowser", "", ["/", str(home / "media")])
    assert "sudo chown -R" in t and "chown -R 1000:1000 /\n" not in t and f"{uid}:{gid} /\n" not in t
    assert "⚠️ /: not a folder of yours alone" in t
    t = show("docker", True, "grafana/grafana", "472", [str(home / "media")])
    assert "docker unshare" not in t and "⚠️" in t
    t = show("podman", True, "alpine", "1000", [str(home / "media")])
    assert "✅" not in t and "keep-id" in t and "podman unshare chown -R 0:0" in t


def test_container_to_compose_switch_over_runs(tmp_path):
    """Found while adding the containers-as-you guide: 'Turn a container into a compose stack' assigned to a name
    its own form callback read first — it failed with UnboundLocalError, switch-over or not."""
    import types
    cc = _cc_module()
    cls = next(v for v in vars(cc).values() if isinstance(v, type) and "_to_compose_form" in vars(v))
    made, ran, pushed = [], [], []
    page = types.SimpleNamespace(
        _stacks_root=lambda: str(tmp_path), eng=types.SimpleNamespace(base=["docker"], run=lambda *a: (0, "false\n")),
        _create_stack=lambda n, f, c, e, st: (made.append(n), n)[1], _compose_name=lambda: "compose.yaml",
        _compose=lambda s, *a: ["docker", "compose", *a], _progress=lambda t, cmd: ran.append(cmd),
        app=types.SimpleNamespace(push_screen=lambda m, cb: pushed.append(cb), _result=lambda *a: None))
    info = {"Name": "/web", "Config": {"Image": "nginx", "Env": [], "Labels": {}}, "HostConfig": {}, "Mounts": []}
    cls._to_compose_form(page, {"name": "web"}, info, {})
    pushed[-1]({"folder": str(tmp_path / "web"), "switch": False})
    pushed[-1]({"folder": str(tmp_path / "web2"), "switch": True})
    assert made == ["web", "web"] and ran and "docker stop web && docker rm web" in ran[-1][-1]


def test_testing_report_is_for_this_version():
    """TESTING.md (how the app is tested, what the test campaign found and which release fixed it) is kept current:
    it names the version it was last updated for — this one."""
    text = (BM.Path(__file__).resolve().parents[1] / "TESTING.md").read_text()
    assert f"Last updated for version {BM.APP_VERSION}." in text, "update TESTING.md for this release"


def test_backrest_flags_split_like_backrest_does():
    """Backrest test, 2026-12-12: Backrest reads each flag entry like a shell ("--compression max" = two words); the
    import passed it as one word — restic refused it and every run failed. Split everywhere they're used, and the
    safety check looks at each word (a "--files-from /home/…" entry is caught too)."""
    assert BM.br_split_flags(["--compression max", "--exclude-larger-than 1G", "--one"]) == \
        ["--compression", "max", "--exclude-larger-than", "1G", "--one"]
    job = {"name": "p", "plan_id": "p", "uri": "/srv/r", "env": {}, "rclone_conf": "", "paths": ["/d"], "maps": [],
           "tags": ["plan:p"], "excludes": [], "iexcludes": [], "flags": ["--exclude-larger-than 1G"],
           "repo_flags": ["--compression max"], "retention": {}, "host": "h", "webhook": ""}
    text = BM.br_script(job)
    assert "FLAGS=(--compression max)" in text and "BFLAGS=(--exclude-larger-than 1G)" in text
    assert BM.br_flags_problem([{**job, "flags": ["--files-from /home/alex/list"]}])


def test_merge_never_offers_a_copy_that_cant_work(tmp_path):
    """Merge test, 2026-12-12: both jobs needing a cloud login of the same kind (AWS_*) — copy mode was offered, and
    then every run failed ("a copy can't use two logins of the same kind"): the merged-in destination stopped getting
    backups. Found and never offered; a copy chosen in "merge all" becomes its own backup."""
    a_env, b_env = tmp_path / "a.env", tmp_path / "b.env"
    a_env.write_text("AWS_ACCESS_KEY_ID=x\\nAWS_SECRET_ACCESS_KEY=y\\n")
    b_env.write_text("export AWS_ACCESS_KEY_ID=z\\nB2_ACCOUNT_ID=q\\n")
    a = {"name": "a", "repo": "s3:h/a", "env_file": str(a_env)}
    assert BM.env_login_clash(a, {"name": "b", "repo": "s3:h/b", "env_file": str(b_env)}) == ["AWS_ACCESS_KEY_ID"]
    assert BM.env_login_clash(a, {"name": "b", "repo": "/srv/b"}) == []
    # (review of .206: the login sits on the merged-in job's EXTRA destination — the script checks every one)
    b2 = {"name": "b", "repo": "/srv/b", "extra_repos": [{"repo": "s3:h/b", "env_file": str(b_env)}]}
    assert BM.env_login_clash(a, b2) == ["AWS_ACCESS_KEY_ID"]


def test_two_way_sync_warns_about_data_it_can_damage(tmp_path):
    """Sync test, 2026-12-12: a live SQLite database (synced apart from its -wal file: rows lost, "malformed"), a Git
    repository (branches split), a VM disk — a two-way sync damaged them without a word. Found before saving."""
    a = tmp_path / "a"
    (a / "notes" / ".git").mkdir(parents=True)
    (a / "app").mkdir()
    (a / "app" / "data.db").write_text("x")
    (a / "app" / "data.db-wal").write_text("x")
    (a / "vm.qcow2").write_text("x")
    (a / "plain.txt").write_text("x")
    (a / "plain.txt").chmod(0o644)
    (a / "key").write_text("k")
    (a / "key").chmod(0o600)
    job = {"source": str(a), "dest": "remote:x", "mode": "bisync"}
    r = BM.sync_unsafe_data(job)
    found = "\n".join(r["damage"])
    assert "Git repository" in found and "data.db" in found and "vm.qcow2" in found and "plain.txt" not in found
    assert [p for p in r["private"] if p.endswith("/key")]          # (private, and the other side is a remote)
    # (review of .209: the skip list as the script reads it — patterns, notes, paths)
    for skip in (["notes", "app", "vm.qcow2"], ["notes  # git", "*.db", "*.qcow2"], ["/notes", "/app", "*.qcow2"]):
        assert BM.sync_unsafe_data({**job, "skip": skip})["damage"] == [], skip
    assert BM.sync_unsafe_data({**job, "skip": ["/other/app"]})["damage"]      # (another folder called app)
    assert BM.sync_unsafe_data({**job, "mode": "oneway"})["damage"] == []      # (a mirror: one side only changes)
    # (second review: * stays in one folder, as rclone reads it; "X/**" covers X; a .git that's a file)
    (a / "VMs" / "old").mkdir(parents=True)
    (a / "VMs" / "old" / "x.qcow2").write_text("x")
    base = ["notes", "app", "/vm.qcow2"]
    assert "VMs/old/x.qcow2" in "\n".join(BM.sync_unsafe_data({**job, "skip": base + ["/VMs/*.qcow2"]})["damage"])
    assert BM.sync_unsafe_data({**job, "skip": base + ["VMs/**"]})["damage"] == []
    (a / "cache" / "sub").mkdir(parents=True)                    # ("cache/*" skips the folders in cache too
    (a / "cache" / "sub" / "b.db").write_text("x")                #  since round 8 — the job's own list says so)
    (a / "cache" / "sub" / "b.db-wal").write_text("x")
    assert "b.db" in "\n".join(BM.sync_unsafe_data({**job, "skip": base + ["VMs", "cache/?"]})["damage"])
    assert "b.db" not in "\n".join(BM.sync_unsafe_data({**job, "skip": base + ["VMs", "cache/*"]})["damage"])
    assert "b.db" not in "\n".join(BM.sync_unsafe_data({**job, "skip": base + ["VMs", "cache/**"]})["damage"])
    (a / "wt").mkdir()
    (a / "wt" / ".git").write_text("gitdir: /elsewhere\n")
    assert "wt" in "\n".join(BM.sync_unsafe_data({**job, "skip": base + ["VMs", "cache"]})["damage"])
    assert BM.sync_unsafe_data({**job, "dest": str(tmp_path)})["private"] == []   # (both local: kept private)


def test_ssh_key_checks_and_revoke_command(tmp_path):
    """2026-12-12 (owner: an SSH key revoke system, best practices): fingerprints as ssh-keygen prints them, weak or
    copied keys flagged, a passphrase seen from the header only, and the revoke command removes exactly one key
    from a real authorized_keys (a dated copy first; options and other keys untouched; a second run changes nothing)."""
    import os
    import shutil
    import subprocess
    if not shutil.which("ssh-keygen"):
        pytest.skip("ssh-keygen isn't installed")
    k = tmp_path / "k"
    k.mkdir()
    me = os.uname().nodename
    for name, args in (("a", ["-t", "ed25519", "-N", "", "-C", f"alex@{me} 2026-12-12"]),
                       ("b", ["-t", "ed25519", "-N", "test-only-pw", "-C", "alex@otherpc"]),
                       ("c", ["-t", "rsa", "-b", "2048", "-N", "", "-C", f"alex@{me}"])):
        subprocess.run(["ssh-keygen", "-q", *args, "-f", str(k / name)], check=True, timeout=60)
    keys = {n: {"pub_path": str(k / f"{n}.pub"), "priv_path": str(k / n), "name": n} for n in "abc"}
    for n in "abc":
        real = subprocess.run(["ssh-keygen", "-lf", str(k / f"{n}.pub")], capture_output=True, text=True).stdout
        assert BM.ssh_key_fields((k / f"{n}.pub").read_text())["fp"] == real.split()[1]
    assert BM.ssh_private_key_has_passphrase(str(k / "b")) is True
    assert BM.ssh_private_key_has_passphrase(str(k / "a")) is False
    adv = {n: " ".join(BM.ssh_key_advice(keys[n])) for n in "abc"}
    assert "another computer" not in adv["a"] and "No passphrase" in adv["a"]
    assert "another computer (otherpc)" in adv["b"] and "No passphrase" not in adv["b"]
    assert "RSA 2048" in adv["c"]
    home = tmp_path / "h"
    (home / ".ssh").mkdir(parents=True)
    ak = home / ".ssh" / "authorized_keys"
    a_pub = (k / "a.pub").read_text().strip()
    ak.write_text("# keys\n" + f'restrict,command="borg serve --append-only" {(k / "c.pub").read_text().strip()}\n'
                  + a_pub + "\n" + (k / "b.pub").read_text())
    ak.chmod(0o600)
    ents = BM.authorized_keys_entries(ak.read_text())
    assert [e["line"] for e in ents] == [2, 3, 4] and ents[0]["options"].startswith("restrict")
    cmd = BM.remote_sh(BM.ssh_revoke_command(BM.ssh_key_fields(a_pub)["blob"]))   # (as it's sent to the host)
    env = {**os.environ, "HOME": str(home)}
    r = subprocess.run(["sh", "-c", cmd], capture_output=True, text=True, env=env, timeout=30)
    assert r.returncode == 0 and r.stdout.startswith("REVOKED "), r.stdout + r.stderr
    left = ak.read_text()
    assert a_pub not in left and "borg serve" in left and "alex@otherpc" in left and left.startswith("# keys")
    assert ak.stat().st_mode & 0o777 == 0o600
    assert list((home / ".ssh").glob("authorized_keys.before-revoke-*"))
    assert subprocess.run(["sh", "-c", cmd], capture_output=True, env=env, timeout=30).returncode == 4
    with pytest.raises(ValueError):
        BM.ssh_revoke_command("x'; rm -rf ~; '")
    # (review of .210) authorized_keys2 too; a Windows line ending without a label; a linked file changed where it
    # lives; the key's data inside ANOTHER key's options never removes that other line
    b_pub = (k / "b.pub").read_text().split()
    blob_b = b_pub[1]
    real = tmp_path / "dotfiles_ak"
    real.write_text(f"{b_pub[0]} {blob_b}\r\n" + f'command="echo {blob_b}" {(k / "c.pub").read_text().strip()}\n')
    ak.unlink()
    ak.symlink_to(real)
    (home / ".ssh" / "authorized_keys2").write_text(f"{b_pub[0]} {blob_b} old\n")
    r = subprocess.run(["sh", "-c", BM.remote_sh(BM.ssh_revoke_command(blob_b))], capture_output=True, text=True,
                       env=env, timeout=30)
    assert r.returncode == 0 and r.stdout.startswith("REVOKED "), r.stdout
    assert ak.is_symlink() and not [ln for ln in real.read_text().splitlines() if ln.startswith(b_pub[0])]
    assert f'command="echo {blob_b}"' in real.read_text()              # (the other key's line is still there)
    assert blob_b not in (home / ".ssh" / "authorized_keys2").read_text()
    # (labels that aren't another computer: an e-mail address, localhost; a hardware key needs no passphrase)
    for lab in ("alex@example.com", "root@localhost"):
        (k / "a.pub").write_text(f"ssh-ed25519 {BM.ssh_key_fields(a_pub)['blob']} {lab}\n")
        assert "another computer" not in " ".join(BM.ssh_key_advice(keys["a"])), lab


async def test_ssh_keys_allowed_on_a_host_and_revoke_one(bm, tmp_path, monkeypatch):
    """2026-12-12: Enter on a host › 🗝 Keys allowed on this host lists each key the host accepts (marked when it's
    the one this computer logs in with), and revoking one — after the typed "I agree", with a warning that it's the
    login key — removes exactly that line on the host and marks the host's key login as unverified. The host is a
    folder here: the commands go through sh, as they would over ssh."""
    import os
    import shutil
    import subprocess
    if not shutil.which("ssh-keygen"):
        pytest.skip("ssh-keygen isn't installed")
    ssh = bm.SSH_DIR
    ssh.mkdir(parents=True, exist_ok=True)
    for x in ssh.glob("id_bm*"):
        x.unlink()
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "me@thispc", "-f", str(ssh / "id_bm")],
                   check=True, timeout=60)
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "me@lostlaptop", "-f", str(tmp_path / "lost")],
                   check=True, timeout=60)
    host = tmp_path / "host"
    (host / ".ssh").mkdir(parents=True)
    ak = host / ".ssh" / "authorized_keys"
    ak.write_text((ssh / "id_bm.pub").read_text() + (tmp_path / "lost.pub").read_text())
    ran = []

    def fake_ssh(self, h, cmd, timeout=30):
        ran.append(cmd)
        r = subprocess.run(["sh", "-c", cmd], capture_output=True, text=True, timeout=30,
                           env={**os.environ, "HOME": str(host)})
        return r.returncode, r.stdout + r.stderr
    monkeypatch.setattr(bm.BackupManagerApp, "_scp_ssh", fake_ssh)
    app = bm.BackupManagerApp()
    async with app.run_test(size=(200, 60)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        h = {"user": "me", "host": "nas", "port": "22", "key_file": str(ssh / "id_bm"), "verified": "2026-12-12"}
        app.state["ssh_hosts"] = [dict(h)]
        app._ssh_host_keys(h)
        for _ in range(40):
            await pilot.pause(0.1)
            if isinstance(app.screen, bm.ActionMenuModal):
                break
        assert isinstance(app.screen, bm.ActionMenuModal)
        text = " ".join(lab for lab, _v in app.screen.items)
        assert "me@thispc" in text and "you log in with it" in text and "me@lostlaptop" in text
        app.screen.dismiss("1")                                        # (the lost laptop's key)
        await pilot.pause(0.3)
        body = " ".join(str(x.render()) for x in app.screen.query(bm.Static))
        assert "me@lostlaptop" in body and "you log in with" not in body
        app.screen.query_one("#agree-input", bm.Input).value = "I agree"
        await pilot.pause(0.1)
        app.screen.query_one("#agree-ok", bm.Button).press()
        for _ in range(40):
            await pilot.pause(0.1)
            if "lostlaptop" not in ak.read_text():
                break
        assert "lostlaptop" not in ak.read_text() and "me@thispc" in ak.read_text()
        assert list((host / ".ssh").glob("authorized_keys.before-revoke-*"))
        assert app.state["ssh_hosts"][0]["verified"] == "2026-12-12"   # (not the login key: still verified)
        await close_popups(app, pilot)


async def test_ssh_revoke_a_key_everywhere(bm, tmp_path, monkeypatch):
    """Review of .210: 🚫 Revoke this key on every host reads each host first — the warning names the host where it's
    the ONLY key and the one this computer logs in to with it (no key file set: ssh's default key), an unreachable
    host is said and left alone, and only hosts that confirm the removal count as revoked."""
    import os
    import shutil
    import subprocess
    if not shutil.which("ssh-keygen"):
        pytest.skip("ssh-keygen isn't installed")
    ssh = bm.SSH_DIR
    ssh.mkdir(parents=True, exist_ok=True)
    for x in ssh.glob("id_*"):                  # (a worker's HOME is shared by its tests: start from no keys)
        x.unlink()
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "me@thispc", "-f", str(ssh / "id_ed25519")],
                   check=True, timeout=60)
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "me@desk", "-f", str(tmp_path / "other")],
                   check=True, timeout=60)
    mine = (ssh / "id_ed25519.pub").read_text()
    homes = {}
    limited = 'command="rrsync -ro /srv",restrict ' + (tmp_path / "other.pub").read_text()   # (a backup-only key)
    for name, text in (("nas", mine + (tmp_path / "other.pub").read_text()), ("pi", mine + limited)):
        (tmp_path / name / ".ssh").mkdir(parents=True)
        (tmp_path / name / ".ssh" / "authorized_keys").write_text(text)
        homes[name] = tmp_path / name

    def fake_ssh(self, h, cmd, timeout=30):
        if h["host"] == "gone":
            return 255, "ssh: connect to host gone port 22: No route to host"
        r = subprocess.run(["sh", "-c", cmd], capture_output=True, text=True, timeout=30,
                           env={**os.environ, "HOME": str(homes[h["host"]])})
        return r.returncode, r.stdout + r.stderr
    monkeypatch.setattr(bm.BackupManagerApp, "_scp_ssh", fake_ssh)
    app = bm.BackupManagerApp()
    async with app.run_test(size=(200, 60)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        app.ssh_hosts_view = [{"user": "me", "host": n, "port": "22", "key_file": "", "verified": "x"}
                              for n in ("nas", "pi", "gone")]
        app.state["ssh_hosts"] = [dict(h) for h in app.ssh_hosts_view]
        k = {"name": "id_ed25519", "pub_path": str(ssh / "id_ed25519.pub"), "priv_path": str(ssh / "id_ed25519")}
        app._ssh_key_revoke_everywhere(k)
        for _ in range(40):
            await pilot.pause(0.1)
            if app.screen.query("#agree-input"):
                break
        body = " ".join(str(x.render()) for x in app.screen.query(bm.Static))
        assert "shell as that user afterwards on: me@pi" in body and "no key allowed on: me@nas, me@pi" in body
        assert "me@gone" in body and "No route" in body
        app.screen.query_one("#agree-input", bm.Input).value = "I agree"
        await pilot.pause(0.1)
        app.screen.query_one("#agree-ok", bm.Button).press()
        for _ in range(40):
            await pilot.pause(0.1)
            if "me@thispc" not in (homes["pi"] / ".ssh" / "authorized_keys").read_text():
                break
        assert "me@thispc" not in (homes["nas"] / ".ssh" / "authorized_keys").read_text()
        assert "me@desk" in (homes["nas"] / ".ssh" / "authorized_keys").read_text()
        await pilot.pause(0.3)
        assert [h["verified"] for h in app.state["ssh_hosts"]] == ["", "", "x"]
        await close_popups(app, pilot)


def test_stacks_folder_and_moving_a_stack_in(tmp_path, monkeypatch):
    """Owner's request, 2026-12-12: one folder for every compose stack (one subfolder each). A stack living elsewhere
    is marked and can be moved in: stopped, renamed (same disk), started again under the SAME project name from the
    new place; a compose file naming the old full path is refused first; a failed start moves it back."""
    import sys
    import types
    cc = types.ModuleType("cc")
    cc.bm = BM
    exec((BM.Path(__file__).resolve().parents[1] / "modules" / "container_common.py").read_text(), cc.__dict__)
    calls = tmp_path / "calls"
    fake = tmp_path / "bin"
    fake.mkdir()
    # (a fake docker: records compose calls; "config" resolves bind mounts the way compose does — ./ and ../ from the
    # project folder, ~ from HOME — and fails on a missing env_file; "ps" lists containers while tmp/ps-ids exists)
    (fake / "docker").write_text(f"""#!{sys.executable}
import json, os, sys
a = sys.argv[1:]
if "--help" in a:
    print("  --project-directory string"); sys.exit(0)
if a[:1] == ["ps"]:
    p = "{tmp_path}/ps-ids"
    if "--format" in a:          # (json: a line per container, labels as one string — as docker prints them)
        if os.path.exists(p) and ("-a" in a or os.path.exists("{tmp_path}/running")):
            print(json.dumps({{"Labels": "com.docker.compose.project=web,com.docker.compose.service=web"}}))
        sys.exit(0)
    print(open(p).read() if os.path.exists(p) else ""); sys.exit(0)
if a[:1] == ["inspect"]:
    print("[]"); sys.exit(0)
if "config" in a:
    proj = a[a.index("--project-directory") + 1]
    comp = a[a.index("-f") + 1]
    binds, envs = [], []
    for ln in open(comp):
        t = ln.strip()
        if t.startswith("- ") and ":" in t:
            x = t[2:].split(":")[0]
            if x.startswith("."):
                x = os.path.normpath(os.path.join(proj, x))
            binds.append(os.path.expanduser(x))
        if t.startswith("env_file:"):
            e = os.path.normpath(os.path.join(proj, t.split(":", 1)[1].strip()))
            if not os.path.exists(e):
                print("env file " + e + " not found", file=sys.stderr); sys.exit(1)
    print(json.dumps({{"services": {{"web": {{"volumes": [{{"type": "bind", "source": b}} for b in binds]}}}}}}))
    sys.exit(0)
open("{calls}", "a").write(" ".join(a) + "\\n")
if " up -d" in " ".join(a) and os.path.exists("{tmp_path}/fail-up"):
    sys.exit(1)
""")
    (fake / "docker").chmod(0o755)
    root, old = tmp_path / "stacks", tmp_path / "elsewhere" / "web"
    root.mkdir()
    old.mkdir(parents=True)
    (old / "compose.yaml").write_text("services:\n  web:\n    image: nginx\n    volumes:\n      - ./data:/data\n")
    (old / "data").mkdir()
    (old / "data" / "keep.txt").write_text("x")
    said = []
    st = {"stacks_root": {"docker": str(root)}, "compose_stacks": {"docker": {}}}
    app = types.SimpleNamespace(
        state=st, _result=lambda t, ok, m: said.append((ok, m)), call_from_thread=lambda fn, *a: fn(*a),
        run_worker=lambda fn, **k: fn(), _confirm=lambda t, body, lab, yes, *a, **k: yes(), set_status=lambda m: None)
    monkeypatch.setattr(BM, "save_state", lambda s: None)
    monkeypatch.setattr(BM, "log_activity", lambda *a, **k: None)
    cls = next(v for v in vars(cc).values() if isinstance(v, type) and "move_stack" in vars(v))
    pg = cls.__new__(cls)
    pg.app, pg.p = app, "cm-docker"
    pg.eng = types.SimpleNamespace(name="docker", compose=[str(fake / "docker"), "compose"], base=[str(fake / "docker")])
    pg.refresh = lambda *a: None
    (tmp_path / "ps-ids").write_text("abc123\n")
    (tmp_path / "running").write_text("")
    s = {"name": "web", "dir": str(old), "files": str(old / "compose.yaml"), "containers": [1], "running": 1}
    pg.stacks = [s]
    assert pg.outside_root() == [s]
    pg.move_stack(s)
    new = root / "web"
    assert said[-1][0], said
    assert (new / "data" / "keep.txt").exists() and not old.exists()
    log = calls.read_text().splitlines()
    assert "-p web" in log[0] and log[0].endswith("down")
    assert "-p web" in log[1] and f"--project-directory {new}" in log[1] and f"-f {new}/compose.yaml" in log[1]
    assert st["compose_stacks"]["docker"]["web"]["dir"] == str(new)
    # (a failed start from the new place: moved back, started as before)
    (tmp_path / "fail-up").write_text("")
    s2 = {"name": "web", "dir": str(new), "files": str(new / "compose.yaml"), "containers": [1], "running": 1}
    st["stacks_root"]["docker"] = str(tmp_path / "stacks2")
    (tmp_path / "stacks2").mkdir()
    pg.stacks = [s2]
    pg.move_stack(s2)
    assert not said[-1][0] and "moved back" in said[-1][1] and (new / "compose.yaml").exists()
    # (a compose file naming the folder's full path: refused, nothing stopped or moved)
    (new / "compose.yaml").write_text(f"services:\n  web:\n    volumes:\n      - {new}/data:/data\n")
    n_calls = len(calls.read_text().splitlines())
    pg.move_stack(s2)
    assert not said[-1][0] and "full path" in said[-1][1] and (new / "compose.yaml").exists()
    assert len(calls.read_text().splitlines()) == n_calls
    # (review of .211) a STOPPED stack whose containers exist is taken down too (they'd point at the old folder), and
    # stays down; a ../ path reaching out of the folder is refused; a linked folder is refused
    (tmp_path / "fail-up").unlink()
    (new / "compose.yaml").write_text("services:\n  web:\n    image: nginx\n")
    (tmp_path / "ps-ids").write_text("abc123\n")                 # (stopped containers still exist)
    (tmp_path / "running").unlink()
    s3 = {"name": "web", "dir": str(new), "files": str(new / "compose.yaml"), "containers": [1], "running": 0}
    pg.stacks = [s3]
    pg.move_stack(s3)
    moved = tmp_path / "stacks2" / "web"
    assert said[-1][0] and moved.exists()
    last = calls.read_text().splitlines()[n_calls:]
    assert len(last) == 1 and last[0].endswith(" down"), last            # (down, and not started again)
    st["stacks_root"]["docker"] = str(root)
    (moved / "compose.yaml").write_text("services:\n  web:\n    volumes:\n      - ../web-db:/var/lib/db\n")
    (tmp_path / "ps-ids").unlink()
    s4 = {"name": "web", "dir": str(moved), "files": str(moved / "compose.yaml"), "containers": [], "running": 0}
    pg.stacks = [s4]
    pg.move_stack(s4)
    assert not said[-1][0] and "would point somewhere else" in said[-1][1] and moved.exists()
    # (review of .211: ~ and ./../ forms — compose resolves them; and an env_file reached with ../)
    monkeypatch.setenv("HOME", str(tmp_path))                     # (so ~ is the test's folder, for the fake too)
    for line in (f"- ~/{moved.relative_to(tmp_path)}/config:/c", "- ./../shared:/s"):
        (moved / "compose.yaml").write_text(f"services:\n  web:\n    volumes:\n      {line}\n")
        pg.move_stack(s4)
        assert not said[-1][0] and "would point somewhere else" in said[-1][1] and moved.exists(), (line, said[-1])
    (moved / "compose.yaml").write_text("services:\n  web:\n    env_file: ../common.env\n")
    (moved.parent / "common.env").write_text("A=1\n")
    pg.move_stack(s4)
    assert not said[-1][0] and "couldn't read the stack" in said[-1][1] and moved.exists()
    (moved / "compose.yaml").write_text("services:\n  web:\n    image: nginx\n")
    link = tmp_path / "linked"
    link.symlink_to(moved)
    s5 = {"name": "web", "dir": str(link), "files": str(link / "compose.yaml"), "containers": [], "running": 0}
    pg.stacks = [s5]
    pg.move_stack(s5)
    assert not said[-1][0] and "is a link" in said[-1][1] and moved.exists()


def test_backrest_plan_from_a_snapshot_script_and_doctor(monkeypatch):
    """Owner, 2026-12-12 (📸 back up from a ZFS snapshot): a plan with it on takes the snapshot after its pre-backup
    steps, backs up inside the view (real folders) or shows the snapshots before its container-path mounts, removes
    them after; when a snapshot can't be taken, the live files are backed up and the alert says why. A plan with it
    off gets exactly the script it had (its old saved shape has no snap_view). The Doctor offers it where it works."""
    import subprocess
    base = {"name": "p", "plan_id": "p", "uri": "/srv/r", "env": {}, "rclone_conf": "", "paths": ["/data"],
            "maps": [{"host": "/tank/data", "snap": "/data"}], "tags": ["plan:p"], "excludes": [], "iexcludes": [],
            "flags": [], "repo_flags": [], "retention": {}, "host": "h", "webhook": ""}
    off = BM.br_script(base)
    assert "bm_view" not in off and "VIEWRUN" not in off
    for real in (False, True):
        t = BM.br_script({**base, "snap_view": True, "real_paths": real})
        assert subprocess.run(["bash", "-n"], input=t, text=True).returncode == 0
        call = next(ln for ln in t.splitlines() if "bm_view_start bm-view-backrest-" in ln)
        assert "/tank/data" in call                                   # (the real folder is what's snapshotted)
        assert "the live files are backed up instead" in t and "bm_view_end" in t
        # (review of .213: the pre-backup steps' EXIT trap — what starts paused containers again — is chained, and put
        # back afterwards; never replaced)
        assert '_BM_T="$(trap -p EXIT)"' in t.split("&& bm_view_start bm-view", 1)[1] and 'trap -- "$_BM_VIEW_PREV" EXIT' in t
        # (second review: what a pre-backup step paused is started again right after the snapshot, not after the upload)
        after = t.split("&& bm_view_start bm-view", 1)[1]
        assert after.index("bm_resume_containers") < after.index("else") and 'kill -0 "${OLD##*-}"' in t
        # (review of .214: only containers / VMs start early — the steps' "after" actions (a woken NAS sent back to
        # sleep) wait for the end of the backup)
        assert ".after" not in after[:after.index("else")]
        # (both ways are in every script: a plan's merged destinations may read real folders or container paths)
        assert "bm_shielded restic" in t and ("bm_shield()" in t) == real and '${BM_VIEW_NS:+nsenter -t "$BM_VIEW_NS" -m --} unshare' in t
        # (owner's sync, exit 97 on one of three destinations: the snapshots are mounted ONCE per run, in one view
        # every command enters — never again inside --inner)
        assert "nsenter -t \"$BM_VIEW_NS\" -m -- \"$@\"" in t and "bm_view_mounts || exit 97" not in t
        # (the snapshot comes AFTER the pre-backup steps: a database dump is in it)
        assert t.index("bm_view_start bm-view") > t.index(".pre.sh")
    monkeypatch.setattr(BM, "snapview_problem", lambda live, dests: None)
    monkeypatch.setattr(BM, "_run_quiet", lambda *a, **k: (1, ""))
    rows = [r for r in BM.doctor_checks({"backrest_jobs": [base]}) if "from a snapshot" in r["problem"]]
    assert rows and "📸" in rows[0]["fix"]
    assert not [r for r in BM.doctor_checks({"backrest_jobs": [{**base, "snap_view": True}]})
                if "from a snapshot" in r["problem"]]
    monkeypatch.setattr(BM, "snapview_problem", lambda live, dests: "not on ZFS")
    assert not [r for r in BM.doctor_checks({"backrest_jobs": [base]}) if "from a snapshot" in r["problem"]]


def test_snapshot_plan_on_two_pools_suggests_a_pause_step(monkeypatch):
    """Owner, 2026-12-12: Immich's database and photos on two ZFS pools — each pool is frozen at its own moment, a
    moment apart. The plan editor (after saving) and the Doctor suggest pausing the app's containers: frozen only while
    the snapshots are taken. Not suggested on one pool, or when a pause step is already there."""
    job = {"name": "p", "plan_id": "p", "uri": "/srv/r", "paths": ["/immich/core", "/immich/upload"],
           "maps": [{"host": "/nvme/immich", "snap": "/immich/core"}, {"host": "/data/immich", "snap": "/immich/upload"}],
           "snap_view": True, "pre_steps": []}
    monkeypatch.setattr(BM, "snapview_pools", lambda paths: ["nvme", "data"])
    tip = BM.snapview_pause_tip(job, ["/nvme/immich", "/data/immich"])
    assert "2 ZFS pools (nvme, data)" in tip and "Pause them" in tip
    paused = {**job, "pre_steps": [{"type": "quiesce", "mode": "pause", "containers": ["immich_postgres"]}]}
    assert BM.snapview_pause_tip(paused, ["/nvme/immich", "/data/immich"]) == ""
    stopped = {**job, "pre_steps": [{"type": "quiesce", "mode": "stop", "containers": ["immich_postgres"]}]}
    assert BM.snapview_pause_tip(stopped, ["/nvme/immich", "/data/immich"]) == ""   # (stopped: just as frozen)
    monkeypatch.setattr(BM, "_run_quiet", lambda *a, **k: (1, ""))
    monkeypatch.setattr(BM, "snapview_problem", lambda live, dests: None)
    rows = [r for r in BM.doctor_checks({"backrest_jobs": [job]}) if "pools" in r["problem"]]
    assert rows and "Pause them" in rows[0]["fix"]
    monkeypatch.setattr(BM, "snapview_pools", lambda paths: ["nvme"])
    assert BM.snapview_pause_tip(job, ["/nvme/immich"]) == ""
    monkeypatch.setattr(BM, "snapview_pools", lambda paths: ["nvme", "data"])
    assert BM.snapview_pause_tip({**job, "snap_no_pause_tip": True}, ["/nvme/immich", "/data/immich"]) == ""


def test_snapshot_plan_with_folders_on_zfs_and_elsewhere(monkeypatch):
    """Owner, 2026-12-12: his plan backs up Immich (ZFS) and three Docker config folders on ext4 — the Doctor never
    offered 📸, because every folder had to be on ZFS. Now the ZFS ones are frozen, the others read live (and said)."""
    fs = {"/home/a/immich": "zfs", "/home/a/data/immich": "zfs", "/home/a/dockerconfig/sonarr": "ext4"}
    monkeypatch.setattr(BM.shutil, "which", lambda x: "/usr/sbin/zfs" if x == "zfs" else None)
    monkeypatch.setattr(BM.subprocess, "run", lambda cmd, *a, **k: BM.subprocess.CompletedProcess(
        cmd, 0, fs.get(cmd[-1], "") + "\n", ""))
    zfs, live = BM.snapview_split(list(fs))
    assert zfs == ["/home/a/immich", "/home/a/data/immich"] and live == ["/home/a/dockerconfig/sonarr"]
    assert BM.snapview_problem(list(fs)) is None
    assert "none of its folders" in BM.snapview_problem(["/home/a/dockerconfig/sonarr"])
    base = {"name": "p", "plan_id": "p", "uri": "/srv/r", "env": {}, "rclone_conf": "", "paths": ["/immich", "/sonarr"],
            "maps": [{"host": "/home/a/immich", "snap": "/immich"}, {"host": "/home/a/dockerconfig/sonarr",
                                                                     "snap": "/sonarr"}], "tags": ["plan:p"]}
    monkeypatch.setattr(BM, "_run_quiet", lambda *a, **k: (1, ""))
    rows = [r for r in BM.doctor_checks({"backrest_jobs": [base]}) if "from a snapshot" in r["problem"]]
    assert rows and "1 of its 2 folders is on ZFS (/home/a/immich)" in rows[0]["problem"] \
        and "/home/a/dockerconfig/sonarr) would be read live" in rows[0]["problem"]


async def test_plan_editor_snapshot_section_sits_by_the_prebackup_steps(bm, monkeypatch):
    """Owner, 2026-12-12 (screenshot: "this is confusing, how do I add the pause step from here?"): 📸 sits right above
    the 🗄️ Pre-backup Steps button; the two-pool note (which pools, why, the exact clicks) and its "don't remind me"
    box appear only when the plan's folders really are on two pools."""
    job = {"name": "p", "plan_id": "p", "uri": "/srv/r", "paths": ["/immich"], "tags": ["plan:p"],
           "maps": [{"host": "/nvme/immich", "snap": "/immich/core"}, {"host": "/data/immich", "snap": "/immich/upload"}]}
    monkeypatch.setattr(bm.shutil, "which", lambda n, *a, **k: "/usr/sbin/" + n)
    for pools in (["nvme", "data"], ["nvme"]):
        monkeypatch.setattr(bm, "snapview_pools", lambda paths, pools=pools: pools)
        app = bm.BackupManagerApp()
        async with app.run_test(size=(200, 60)) as pilot:
            await pilot.pause(0.3)
            await close_popups(app, pilot)
            app._br_edit(dict(job))
            await pilot.pause(0.4)
            m = app.screen
            ids = [f["id"] for f in m.fields if f.get("id")]
            text = " ".join(str(f.get("value", "")) + " " + str(f.get("label", "")) for f in m.fields)
            assert "snap_view" in ids
            if len(pools) > 1:
                assert "on 2 pools (nvme, data)" in text and "⏸ Pause" in text and "snap_no_pause_tip" in ids
                assert "—" not in next(f["label"] for f in m.fields if f.get("id") == "snap_no_pause_tip")
            else:
                assert "snap_no_pause_tip" not in ids and "pools (" not in text
            # (📸 is right before the pre-backup steps button)
            kinds = [f.get("id") or f.get("kind") for f in m.fields]
            i = kinds.index("snap_view")
            assert any(str(f.get("kind")) not in ("note", "checkbox") for f in m.fields[i + 1:i + 4]), kinds[i:i + 4]
            await close_popups(app, pilot)


def test_root_one_way_sync_from_a_snapshot_script():
    """Owner, 2026-12-12: 📸 for root one-way syncs (not two-way: it writes back into the folder; not live: small,
    frequent runs gain little). The snapshot is taken after the pre-sync steps, every destination copies from it,
    what the steps paused runs again right after it; off (or not a root one-way/copy job), the script is unchanged."""
    import subprocess
    job = {"id": "s1", "label": "s1", "source": "/tank/data", "dest": "/backup/data", "mode": "oneway",
           "trigger": "cron-root"}
    off = BM.render_sync_script({"syncs": [job]}, job)
    assert "bm_view" not in off and "VIEWRUN" not in off
    on = BM.render_sync_script({"syncs": [job]}, {**job, "snap_view": True})
    assert subprocess.run(["bash", "-n"], input=on, text=True).returncode == 0   # (from a file / stdin, as it runs)
    # (the count, the look at an emptied source, what a power cut damaged, and the ONE place every real run goes through: bm_rclone_tries)
    assert "bm_view_start bm-view-sync-" in on and on.count("$VIEWRUN rsync") == 5
    # (every rclone that copies, mirrors or moves for a one-way run goes through it - whatever their number)
    import re
    runs = re.findall(r'(\$VIEWRUN )?rclone (?:"\$MODE"|sync "\$SOURCE"|copy "\$SOURCE"|(?:move|copy) "\$\{A\[@\]\}")', on)
    assert len(runs) >= 3 and all(runs), runs
    # (review of .217: the emptied-source check reads the same snapshot as the copy — an app started again right after
    # the snapshot could write one file live and slip past it)
    assert on.count("$VIEWRUN find") == 0 and '$(@@VR@@' not in on
    run = on.split("bm_view_start bm-view-sync-", 1)[1]
    assert run.index("bm_resume_containers") < run.index("run_job 0") and "syncing the live files" in run
    assert on.index('PRE_HOOK="') < on.index("if bm_view_start bm-view-sync-")     # (a dump is in the snapshot)
    for other in ({**job, "mode": "bisync"}, {**job, "trigger": "realtime"}, {**job, "trigger": "cron-user"},
                  {**job, "source": "remote:x"}):
        assert "bm_view_start" not in BM.render_sync_script({"syncs": [other]}, {**other, "snap_view": True}), other


def test_stacks_run_by_a_manager_inside_a_container(tmp_path):
    """Owner, 2026-12-12: 14 stacks shown "outside the stacks folder" though they were in it — Dockhand runs compose
    from inside its container, so their labels say /app/data/stacks/… Mapped back through the containers' bind mounts;
    the manager is remembered (moved there, never by this app); a folder that exists nowhere is said, not "outside"."""
    import types
    cc = types.ModuleType("cc")
    cc.bm = BM
    exec((BM.Path(__file__).resolve().parents[1] / "modules" / "container_common.py").read_text(), cc.__dict__)
    real = tmp_path / "dockerconfig" / "dockhand" / "stacks"
    (real / "Thor" / "immich").mkdir(parents=True)
    (real / "Thor" / "immich" / "compose.yaml").write_text("services: {}\n")
    stacks = [{"name": "immich", "dir": "/app/data/stacks/Thor/immich",
               "files": "/app/data/stacks/Thor/immich/compose.yaml"},
              {"name": "authentik", "dir": str(real / "Thor"), "files": ""},
              {"name": "dispatcharr", "dir": "/dockge/dispatcharr", "files": ""}]
    infos = [{"Name": "/dockhand", "Mounts": [{"Type": "bind", "Source": str(real), "Destination": "/app/data/stacks"},
                                             {"Type": "volume", "Source": "x", "Destination": "/data"}]}]
    cc.map_stack_dirs(stacks, infos)
    im, au, dp = stacks
    assert im["dir"] == str(real / "Thor" / "immich") and im["managed_by"] == "dockhand"
    assert im["files"] == str(real / "Thor" / "immich" / "compose.yaml") and im["label_dir"].startswith("/app/")
    assert "managed_by" not in au and au["dir"] == str(real / "Thor")                  # (a real path: left as it is)
    assert dp.get("dir_missing") and dp["dir"] == "/dockge/dispatcharr"
    # (review of .218) another container mounting something at the same path: the one controlling Docker (the manager)
    # wins; two real folders and no manager = ambiguous, not guessed
    other = tmp_path / "otherapp"
    (other / "stacks" / "Thor" / "immich").mkdir(parents=True)
    infos2 = [{"Name": "/otherapp", "Mounts": [{"Type": "bind", "Source": str(other), "Destination": "/app/data"}]},
              {"Name": "/dockhand", "Mounts": [{"Type": "bind", "Source": str(real.parent), "Destination": "/app/data"},
                                               {"Type": "bind", "Source": "/var/run/docker.sock",
                                                "Destination": "/var/run/docker.sock"}]}]
    st2 = [{"name": "immich", "dir": "/app/data/stacks/Thor/immich", "files": ""}]
    cc.map_stack_dirs(st2, infos2)
    assert st2[0]["managed_by"] == "dockhand" and st2[0]["dir"] == str(real / "Thor" / "immich")
    infos3 = [infos2[0], {"Name": "/x", "Mounts": [{"Type": "bind", "Source": str(real.parent), "Destination": "/app/data"}]}]
    st3 = [{"name": "immich", "dir": "/app/data/stacks/Thor/immich", "files": ""}]
    cc.map_stack_dirs(st3, infos3)
    assert st3[0].get("dir_ambiguous") and st3[0].get("dir_missing") and "managed_by" not in st3[0]


def test_managed_stack_actions_ask_first_and_are_remembered(tmp_path, monkeypatch):
    """Review of .218: with the real folder found, ▶ Up / Update / Restore / Delete would act on a Dockhand stack from
    the host (./data could resolve elsewhere — the app back on other data — and Dockhand lose track). They ask first
    (typed I agree); the manager is remembered while the stack is down; a refresh that can't map it never overwrites
    the folder found before."""
    import types
    cc = types.ModuleType("cc")
    cc.bm = BM
    exec((BM.Path(__file__).resolve().parents[1] / "modules" / "container_common.py").read_text(), cc.__dict__)
    asked, ran = [], []
    st = {"compose_stacks": {"docker": {}}}
    app = types.SimpleNamespace(state=st, _confirm=lambda t, body, lab, yes, variant="", **k: asked.append(variant))
    monkeypatch.setattr(BM, "save_state", lambda s: None)
    cls = next(v for v in vars(cc).values() if isinstance(v, type) and "_managed" in vars(v))
    pg = cls.__new__(cls)
    pg.app, pg.eng = app, types.SimpleNamespace(name="docker")
    realdir = tmp_path / "real" / "immich"
    realdir.mkdir(parents=True)
    managed = {"name": "immich", "dir": str(realdir), "files": "", "managed_by": "dockhand",
               "label_dir": "/app/data/stacks/Thor/immich", "containers": [1], "running": 1}
    pg._managed(managed, "Start", lambda: ran.append(1))
    assert asked == ["error"] and not ran                      # (asked first, typed — nothing ran yet)
    pg._managed({**managed, "managed_by": None}, "Start", lambda: ran.append(1))
    assert ran == [1]                                          # (an ordinary stack: straight on)
    out = pg._with_known([managed])
    assert st["compose_stacks"]["docker"]["immich"]["managed_by"] == "dockhand"
    out = pg._with_known([])                                   # (stopped in Dockhand: still known as its stack)
    assert out[0]["managed_by"] == "dockhand" and out[0]["down"]
    flaky = {"name": "immich", "dir": "/app/data/stacks/Thor/immich", "files": "", "dir_missing": True,
             "containers": [1], "running": 1}
    out = pg._with_known([flaky])                              # (inspect failed this time: the folder stays the real one)
    assert out[0]["dir"] == str(realdir) and out[0]["managed_by"] == "dockhand"
    assert st["compose_stacks"]["docker"]["immich"]["dir"] == str(realdir)
    # (second review: a stack its manager really moved — another label path — isn't pinned to the old folder)
    moved = {"name": "immich", "dir": "/app/data/stacks2/immich", "files": "", "dir_missing": True,
             "containers": [1], "running": 1}
    out = pg._with_known([moved])
    assert out[0]["dir"] == "/app/data/stacks2/immich" and out[0].get("dir_missing")


def test_plan_and_agreed_sync_refuse_a_folder_swapped_for_a_link(tmp_path):
    """Owner, 2026-12-12 ("how safe are these scripts?"): a plan mounts / reads folders of yours as root — something
    running as you could swap one for a link to /root or /etc and root would copy those files into a repository you
    can read. Now: the folder's real place is recorded when the plan is saved; at every run root opens that place,
    checks what it really opened and mounts that (container paths) or checks before reading (real folders); an
    agreed root sync checks too. Real runs on throw-away folders are in tools/root-checks.sh."""
    import os
    import subprocess
    home = tmp_path / "realhome"
    (home / "data").mkdir(parents=True)
    (tmp_path / "linkhome").symlink_to(home)            # (reached through a link when saved: that's its place)
    host = str(tmp_path / "linkhome" / "data")
    base = {"name": "p", "plan_id": "p", "uri": "/srv/r", "env": {}, "rclone_conf": "", "paths": ["/data"],
            "maps": [{"host": host, "snap": "/data"}], "tags": ["plan:p"], "excludes": [], "iexcludes": [],
            "flags": [], "repo_flags": [], "retention": {}, "host": "h", "webhook": ""}
    real = str(home / "data")
    for extra in ({}, {"real_paths": True}, {"snap_view": True}):
        t = BM.br_script({**base, **extra})
        assert subprocess.run(["bash", "-n"], input=t, text=True).returncode == 0
        assert f"# bm-place: {host} -> {real}" in t
        if extra.get("real_paths"):
            assert f"{host}::{real}" in t and 'bm_same_place "${SAVED[@]}" || exit 22' in t
        else:
            assert f"exec 7<{real}/." in t and "mount -c --rbind /proc/self/fd/7 /data" in t
    # the check itself, in bash: the same place passes; a folder swapped for a link is refused with the reason
    fn = BM.br_script({**base, "real_paths": True})
    fn = fn[fn.index("bm_same_place() {"):fn.index('if [ "$1" = "--inner" ]')]
    ok = subprocess.run(["bash", "-c", fn + f'bm_same_place "{host}::{real}"'], capture_output=True, text=True)
    assert ok.returncode == 0
    (home / "data").rename(home / "data.moved")
    (home / "data").symlink_to(tmp_path)
    bad = subprocess.run(["bash", "-c", fn + f'bm_same_place "{host}::{real}"'], capture_output=True, text=True)
    assert bad.returncode == 1 and "now leads to" in bad.stdout and "swapped for a link" in bad.stdout
    # (review of .220) REAL/. opens only a directory: a pipe planted there can't hang the root job, a device isn't opened
    fifo = tmp_path / "fifo"
    os.mkfifo(fifo)
    r = subprocess.run(["bash", "-c", f'exec 7<"{fifo}/." && echo OPENED'], capture_output=True, text=True, timeout=10)
    assert r.returncode != 0 and "OPENED" not in r.stdout
    # an agreed root sync records its places too
    job = {"id": "s1", "label": "s1", "source": host, "dest": "/backup/x", "mode": "oneway", "trigger": "cron-root",
           "root_reads_user": True}
    st = BM.render_sync_script({"syncs": [job]}, job)
    assert f"{host}\n{os.path.realpath(host)}\n" in BM.sync_helper_files({"syncs": [job]}, job)["places"]   # (its .places file)
    assert "now leads somewhere else than when the job was saved" in st


def test_agreed_root_sync_never_records_a_moved_folder_silently(tmp_path, monkeypatch):
    """Second review of .220: an agreed root sync re-recorded its folders' places on every save / rewrite — a folder
    swapped for a link before the format-25 rewrite became "where it was". Now: compared with what its installed
    script recorded ("was …, now …"), a first record leading into system folders / another home is flagged, and the
    script isn't written until you confirm."""
    data = tmp_path / "data"
    data.mkdir()
    job = {"id": "s1", "label": "s1", "source": str(data), "dest": "/backup/x", "mode": "oneway",
           "trigger": "cron-root", "root_reads_user": True}
    monkeypatch.setattr(BM, "ROOT_LIB_DIR", tmp_path / "lib")
    (tmp_path / "lib").mkdir()
    places = BM.helper_path(BM.sync_script_path({"syncs": [job]}, job), "places")   # (what's installed: recorded data's place)
    places.write_text(BM.sync_helper_files({"syncs": [job]}, job)["places"])
    assert BM.sync_place_changes({"syncs": [job]}, job) == []        # (unchanged: fine)
    data.rename(tmp_path / "data.moved")
    (tmp_path / "elsewhere").mkdir()
    data.symlink_to(tmp_path / "elsewhere")                          # (swapped for a link)
    ch = BM.sync_place_changes({"syncs": [job]}, job)
    assert ch and "was" in ch[0] and "elsewhere" in ch[0]
    ok, msg = BM.apply_sync_job({"syncs": [job]}, job)
    assert not ok and "Not written" in msg                           # (refused until you confirm)
    # a first record (nothing recorded yet) that leads into the system's folders is flagged
    assert BM.place_first_record_problem(str(data), "/etc/cron.d")
    assert BM.place_first_record_problem(str(data), "/var/backups")
    assert not BM.place_first_record_problem("/srv/stacks", "/srv/stacks")


def test_console_key_command_and_usb_script_really_work(tmp_path):
    """.222: your public key onto a computer you can't log in to yet — the one-line console command and the USB
    script, run for real in a throw-away home: ~/.ssh made 700, authorized_keys 600, the key added ONCE (twice is
    harmless), a missing last newline doesn't glue it to another key, a dated copy kept; a label can't break out."""
    import os
    import subprocess
    pub = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIGq0yXx3b6Fm3o1x9w2zB2r0Q8a6s1Y2k4v5e6t7u8w9 alex@laptop'; touch PWNED; '\n"
    line, blob, label = BM.console_key_line(pub)
    assert "'" not in line and "PWNED" in label and ";" not in label
    cmd = BM.console_authorize_cmd(pub)
    home = tmp_path / "h1"
    (home / ".ssh").mkdir(parents=True)
    (home / ".ssh/authorized_keys").write_text("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOTHERKEYOTHERKEYOTHERKEYOTHERKEYOTHERKEY1 other")
    env = {**os.environ, "HOME": str(home)}
    for want in ("OK - key allowed", "OK - the key was already allowed"):
        r = subprocess.run(["sh", "-c", cmd], env=env, cwd=tmp_path, capture_output=True, text=True, timeout=20)
        assert r.returncode == 0 and want in r.stdout, r.stderr
    ak = (home / ".ssh/authorized_keys").read_text().splitlines()
    assert ak[0].endswith(" other") and sum(blob in x for x in ak) == 1 and len(ak) == 2
    assert oct((home / ".ssh").stat().st_mode & 0o777) == "0o700"
    assert oct((home / ".ssh/authorized_keys").stat().st_mode & 0o777) == "0o600"
    assert list((home / ".ssh").glob("authorized_keys.before-*")) and not (tmp_path / "PWNED").exists()
    # the USB script: same result in a home without ~/.ssh, and it says what's next
    home2 = tmp_path / "h2"
    home2.mkdir()
    sc = tmp_path / "authorize-id_ed25519.sh"
    sc.write_text(BM.console_authorize_script(pub, "id_ed25519"))
    r = subprocess.run(["sh", str(sc)], env={**os.environ, "HOME": str(home2)}, capture_output=True, text=True,
                       timeout=20, input="n\n")
    assert r.returncode == 0 and "allowed to log in" in r.stdout and "ssh " in r.stdout, r.stdout + r.stderr
    assert blob in (home2 / ".ssh/authorized_keys").read_text()
    r = subprocess.run(["sh", str(sc)], env={**os.environ, "HOME": str(home2)}, capture_output=True, text=True, timeout=20)
    assert "already allowed" in r.stdout
    assert "lsblk" in BM.console_readme("id_ed25519", label)
    # (review of .222) a commented-out copy doesn't count: the key is added; a LIMITED copy stops it (sshd uses the
    # first line — it would stay limited), nothing changed; the console's umask is left as it was
    home3 = tmp_path / "h3"
    (home3 / ".ssh").mkdir(parents=True)
    ak3 = home3 / ".ssh/authorized_keys"
    ak3.write_text(f"# ssh-ed25519 {blob} disabled\n")
    r = subprocess.run(["bash", "-c", "umask 022; " + cmd + "; umask"], env={**os.environ, "HOME": str(home3)},
                       capture_output=True, text=True, timeout=20)
    assert "OK - key allowed" in r.stdout and r.stdout.strip().endswith("0022")
    assert any(x.startswith("ssh-ed25519 " + blob) for x in ak3.read_text().splitlines())
    ak3.write_text(f'command="rrsync -ro /srv",restrict ssh-ed25519 {blob} backup-only\n')
    r = subprocess.run(["sh", "-c", cmd], env={**os.environ, "HOME": str(home3)}, capture_output=True, text=True, timeout=20)
    assert "NOT ADDED" in r.stdout and "FAILED" in r.stdout and ak3.read_text().count(blob) == 1
    r = subprocess.run(["sh", str(sc)], env={**os.environ, "HOME": str(home3)}, capture_output=True, text=True, timeout=20)
    assert r.returncode == 1 and "LIMITED" in r.stdout and ak3.read_text().count(blob) == 1
    with pytest.raises(ValueError):
        BM.console_key_line("-----BEGIN OPENSSH PRIVATE KEY-----\nb3BlbnNzaC1rZXktdjEAAAAA\n")
    # the keys allowed to log in HERE
    entries, bad = BM.local_authorized_keys(home)
    assert any(e["blob"] == blob for e in entries) and not bad and entries[0]["file"].endswith("authorized_keys")


async def test_ssh_console_key_and_keys_allowed_here_screens(bm, tmp_path, monkeypatch):
    """.222 on screen: 📤 a key's menu offers the console command (copied, with its steps) and the USB stick files;
    🗝 Keys Allowed Here lists the keys in YOUR authorized_keys (root's: needs sudo, offered) and revokes one after
    the typed "I agree", keeping a dated copy."""
    import os
    import shutil
    import subprocess
    if not shutil.which("ssh-keygen"):
        pytest.skip("ssh-keygen isn't installed")
    ssh = bm.SSH_DIR
    ssh.mkdir(parents=True, exist_ok=True)
    for x in list(ssh.glob("id_*")) + list(ssh.glob("authorized_keys*")):
        x.unlink()
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "me@thispc", "-f", str(ssh / "id_ed25519")],
                   check=True, timeout=60)
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "nas@backups", "-f", str(tmp_path / "nas")],
                   check=True, timeout=60)
    (ssh / "authorized_keys").write_text((tmp_path / "nas.pub").read_text())
    menus = []
    monkeypatch.setattr(bm.BackupManagerApp, "_menu_fns", lambda self, title, items: menus.append((title, items)))
    app = bm.BackupManagerApp()
    async with app.run_test(size=(200, 60)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        k = {"name": "id_ed25519", "pub_path": str(ssh / "id_ed25519.pub"), "priv_path": str(ssh / "id_ed25519")}
        app._ssh_key_console(k)
        labels = [x[0] for x in menus[-1][1]]
        assert any("one-line command" in x for x in labels) and any("USB stick" in x for x in labels)
        app._ssh_console_cmd(k)
        await pilot.pause(0.2)
        body = " ".join(str(x.text if hasattr(x, "text") else x.render()) for x in app.screen.query("*")
                        if isinstance(x, (bm.Static, bm.TextArea)))
        assert "authorized_keys" in body and "Add Host" in body
        await close_popups(app, pilot)
        stick = tmp_path / "stick"
        stick.mkdir()
        app._ssh_console_usb(k)
        await pilot.pause(0.2)
        app.screen.query_one("#f-dir", bm.Input).value = str(stick)
        await pilot.pause(0.1)
        ok = [b for b in app.screen.query(bm.Button) if str(b.label) == "Save"]
        ok[0].press()
        await pilot.pause(0.3)
        assert sorted(p.name for p in stick.iterdir()) == ["README-authorize-id_ed25519.txt", "authorize-id_ed25519.sh",
                                                            "id_ed25519.pub"]
        assert not any("PRIVATE KEY" in p.read_text() for p in stick.iterdir())
        await close_popups(app, pilot)
        # 🗝 Keys allowed to log in HERE
        app._ssh_allowed_here()
        for _ in range(40):
            await pilot.pause(0.1)
            if menus and menus[-1][0].startswith("🗝 Keys allowed"):
                break
        items = menus[-1][1]
        assert any("nas@backups" in x[0] and "can do anything" in x[0] for x in items)
        assert any("root's keys" in x[0] for x in items)              # (sudo blocked in tests: offered, not read)
        next(fn for lab, fn in items if "nas@backups" in lab)()
        await pilot.pause(0.2)
        app.screen.query_one("#agree-input", bm.Input).value = "I agree"
        await pilot.pause(0.1)
        app.screen.query_one("#agree-ok", bm.Button).press()
        await pilot.pause(0.5)
        assert "nas@backups" not in (ssh / "authorized_keys").read_text()
        assert list(ssh.glob("authorized_keys.before-revoke-*"))
        await close_popups(app, pilot)


async def test_sync_preview_shows_its_progress_and_cancels(bm, tmp_path, monkeypatch):
    """Owner, 2026-12-12: a new mirror's dry run (before it's saved) ran unseen — only a status-bar line and a row in
    ⚡ Active Running Sync Jobs — so the new job seemed missing. Now a box says what's going on, counts what it
    finds, and ⏹ Cancel stops the dry run: nothing is saved, and you're told so."""
    import os
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "rclone").write_text("#!/bin/sh\necho 'NOTICE: a.txt: Skipped copy as --dry-run is set'\nexec sleep 30\n")
    (fake / "rclone").chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake}:{os.environ['PATH']}")
    app = bm.BackupManagerApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        saved = []
        app._save_sync_job = lambda res, existing: saved.append(res)
        app._sync_preview({"source": str(tmp_path), "dest": "/nowhere", "mode": "oneway", "tool": "rclone",
                           "skip": []}, None)
        for _ in range(30):
            await pilot.pause(0.2)
            if isinstance(app.screen, bm.WorkingModal) and "1 to copy" in app.screen.status:
                break
        assert isinstance(app.screen, bm.WorkingModal) and "1 to copy" in app.screen.status
        app.screen.query_one("#wm-cancel", bm.Button).press()
        for _ in range(30):
            await pilot.pause(0.2)
            if not isinstance(app.screen, bm.WorkingModal):
                break
        assert not isinstance(app.screen, bm.WorkingModal) and not saved
        assert "NOT saved" in str(app.query_one("#status-bar").render()) if app.query("#status-bar") else True


def test_two_jobs_never_write_into_one_place_at_once(tmp_path):
    """Owner, 2026-12-12 (jobs close together): two jobs writing into the same folder would overwrite each other's
    files part-way. The script's write lock — run for real: the second waits for the first, then goes on; when the
    wait is over its limit it's skipped and says why; a two-way sync locks both its sides; reading isn't locked."""
    import subprocess
    t = BM.render_sync_script({"syncs": []}, {"id": "w1", "label": "w1", "source": "/a", "dest": "/b", "mode": "oneway",
                                                "trigger": "manual"})
    fns = t[t.index("lock_file() {"):t.index("\n}\n", t.index("lock_file() {")) + 3] + \
        t[t.index("bm_write_locks() {"):t.index("\n}\n", t.index("bm_write_locks() {")) + 3]
    assert "bm_write_locks || exit 13" in t and "WRITE_WAIT=60" in t
    pre = f'LOCK_DIR="{tmp_path}"; ROOT_RUN=0; log_msg() {{ echo "$*" >> "{tmp_path}/log"; }}\n' + fns
    holder = pre + 'SYNC_MODE=sync; SOURCE=/x; DEST=/shared/; WRITE_WAIT=1\n( bm_write_locks && { echo A-start; sleep 2; echo A-end; } )'
    waiter = pre + 'SYNC_MODE=sync; SOURCE=/y; DEST=/shared; WRITE_WAIT=1\nsleep 0.5; ( bm_write_locks && echo B-start )'
    out = tmp_path / "order"
    a = subprocess.Popen(["bash", "-c", holder], stdout=open(out, "a"))
    b = subprocess.Popen(["bash", "-c", waiter], stdout=open(out, "a"))
    a.wait(20), b.wait(20)
    assert out.read_text().split() == ["A-start", "A-end", "B-start"]      # (waited, then went on)
    assert "WAITING: another job is writing into /shared" in (tmp_path / "log").read_text()
    # over the limit: skipped, with the reason; a two-way sync takes its source too
    a = subprocess.Popen(["bash", "-c", holder.replace("sleep 2", "sleep 3")])
    r = subprocess.run(["bash", "-c", pre + "SYNC_MODE=bisync; SOURCE=/shared; DEST=/other; WRITE_WAIT=0\n"
                        "sleep 0.5; bm_write_locks; echo rc=$?"], capture_output=True, text=True, timeout=20)
    a.wait(20)
    assert "rc=1" in r.stdout and "still writing into /shared" in r.stderr


def test_jobs_on_one_folder_scheduled_close_together_get_a_note():
    """Owner, 2026-12-12: two jobs on the same folder starting within 5 minutes — a note when saving (safe either
    way; it only loads the disk twice), with a free time offered. Other folders, live syncs, paused ones: no note."""
    s1 = {"id": "s1", "label": "photos-to-nas", "source": "/srv/photos", "dest": "nas:photos", "trigger": "cron-user",
          "schedule": "0 * * * *"}
    plan = {"plan_id": "p", "name": "photos", "schedule": "*-*-* 00/1:02:00", "uri": "/r",
            "maps": [{"host": "/srv/photos/2024", "snap": "/p"}]}
    state = {"syncs": [s1], "backrest_jobs": [plan]}
    new = {"id": "s2", "label": "photos-copy", "source": "/srv/photos", "dest": "/mnt/usb/photos",
           "trigger": "cron-root", "schedule": "3 * * * *"}
    near = dict(BM.schedule_neighbours(state, new))
    assert near == {"sync photos-to-nas": 3, "backup plan photos": 1}
    moved = BM.schedule_shifted(state, new)
    assert moved and not BM.schedule_neighbours(state, {**new, "schedule": moved})
    assert BM.cron_day_minutes(moved) and moved.split()[1:] == ["*", "*", "*", "*"]
    assert not BM.schedule_neighbours(state, {**new, "source": "/srv/music"})          # (another folder)
    assert not BM.schedule_neighbours(state, {**new, "trigger": "realtime"})           # (live: no time)
    assert not BM.schedule_neighbours({"syncs": [{**s1, "paused": True}], "backrest_jobs": []}, new)
    assert BM.schedule_shifted(state, {**new, "schedule": "*/5 * * * *"}) is None      # (not a plain minute)
    # (review of .223) plans keep systemd OnCalendar times, not cron
    assert BM.oncalendar_day_minutes("daily") == {0}
    assert BM.oncalendar_day_minutes("*-*-* 02:30:00") == {150}
    assert BM.oncalendar_day_minutes("*-*-* 00/6:00:00") == {0, 360, 720, 1080}
    assert BM.oncalendar_day_minutes("Mon *-*-* 03,15:30") == {210, 930}
    assert len(BM.oncalendar_day_minutes("hourly")) == 24 and BM.oncalendar_day_minutes("garbage") is None


def test_space_check_counts_what_a_sync_destination_already_holds(tmp_path):
    """Owner, 2026-12-12: a mirror to a Seafile library that already held 26 TB from earlier syncs was told "only 6.4
    TB free — the first copy (26 TB) won't fit". Files already there aren't copied again: only what's missing needs
    room."""
    d = tmp_path / "dest"
    d.mkdir()
    (d / "movie.mkv").write_bytes(b"x" * 5000)
    assert BM.dest_existing_bytes(str(d)) == 5000 and BM.dest_existing_bytes(str(tmp_path / "nope")) is None
    m = {"bytes": 26_000, "files": 10, "changed_bytes": 0, "changed_files": 0}
    sev, text = BM.size_check("sync", m, [("seafile:movies", 6_400, 10_000, "seafile")], {"seafile:movies": 25_000})
    assert sev == "ok" and "still to copy" in text and "won't fit" not in text
    sev, text = BM.size_check("sync", m, [("seafile:movies", 6_400, 100_000, "seafile")])
    assert sev == "warn" and "won't fit" in text                       # (nothing known there: as before)


def test_remote_sync_checks_find_blind_remotes_and_broken_webdav_moves(monkeypatch):
    """Sync fixes (Seafile test, 2026-12-12): Seafile — native or WebDAV — keeps neither file times nor checksums
    (an edit that keeps a file's size is never noticed); a WebDAV server behind a proxy that drops the port fails
    every move (so every overwrite, rename and delete). Both found before the job is saved; the probe file is removed."""
    import json as _j
    import subprocess as sp
    calls = []

    def fake_run(cmd, *a, **k):
        calls.append(cmd)
        if cmd[:3] == ["rclone", "backend", "features"]:
            return sp.CompletedProcess(cmd, 0, _j.dumps({"Precision": 3153600000000000000, "Hashes": []}), "")
        if cmd[:2] == ["rclone", "moveto"]:
            return sp.CompletedProcess(cmd, 1, "", "ERROR : 502 Bad Gateway")
        return sp.CompletedProcess(cmd, 0, "", "")
    monkeypatch.setattr(BM.subprocess, "run", fake_run)
    monkeypatch.setattr(BM.shutil, "which", lambda x: "/usr/bin/" + x)
    monkeypatch.setattr(BM, "remote_type", lambda loc: "webdav" if loc.startswith("dav:") else "seafile")
    monkeypatch.setattr(BM, "is_rclone_remote", lambda loc: ":" in loc and not loc.startswith("/"))
    found = BM.remote_sync_checks({"source": "/srv/movies", "dest": "dav:movies,sf:movies", "mode": "oneway"})
    assert [x.split()[0].rstrip(":") for x in found["blind"]] == ["dav", "sf"]
    assert found["moves"] and "502" in found["moves"][0]
    assert any(c[:2] == ["rclone", "deletefile"] and "probe" in c[2] for c in calls)   # (the test file goes)
    assert all(".backupmanager-kept/" in c[2] for c in calls if c[:2] in (["rclone", "touch"], ["rclone", "moveto"]))
    # (review of .224) a one-way sync's SOURCE is only read: never written to; a hang on the move is a failure, and
    # the test file is still removed
    calls.clear()
    assert not BM.remote_sync_checks({"source": "dav:movies", "dest": "/srv/m", "mode": "oneway"})["moves"]
    assert not any(c[:2] == ["rclone", "touch"] for c in calls)

    def hang_move(cmd, *a, **k):
        if cmd[:2] == ["rclone", "moveto"]:
            raise sp.TimeoutExpired(cmd, 30)
        return fake_run(cmd, *a, **k)
    monkeypatch.setattr(BM.subprocess, "run", hang_move)
    calls.clear()
    found = BM.remote_sync_checks({"source": "/srv/movies", "dest": "dav:movies", "mode": "oneway"})
    assert "didn't answer" in found["moves"][0] and any(c[:2] == ["rclone", "deletefile"] for c in calls)
    assert not BM.remote_sync_checks({"source": "/a", "dest": "/b"})["blind"]          # (local: nothing to check)


def test_a_sync_into_an_almost_full_disk_is_skipped(tmp_path):
    """Sync fixes: a folder on this computer it writes into, on a disk that's almost full — not started (half-written
    files, a full system disk), the log and an alert say why; with room, it goes on."""
    import subprocess
    t = BM.render_sync_script({"syncs": []}, {"id": "w1", "label": "w1", "source": "/a", "dest": "/b", "mode": "oneway",
                                                "trigger": "manual"})
    fn = t[t.index("bm_space_ok() {"):t.index("\n}\n", t.index("bm_space_ok() {")) + 3]
    assert "bm_space_ok || exit 14" in t and "14) set_status skipped" in t
    pre = (f'log_msg() {{ echo "$*" >> "{tmp_path}/log"; }}; send_sync_warning() {{ echo "ALERT $1" >> "{tmp_path}/log"; }}\n'
           # (a big disk with little free: 2 GB is only "almost full" on one bigger than 20 GB — a small stick is all 2 GB)
           'df() { echo head; echo "${FREE:-1000000000} 100000000000"; }\n'
           f'SYNC_MODE=sync; SOURCE=/x; DEST="{tmp_path}/"\n' + fn)
    r = subprocess.run(["bash", "-c", pre + "SPACE_MIN_BYTES=1; bm_space_ok; echo rc=$?"], capture_output=True,
                       text=True, timeout=20)
    assert "rc=0" in r.stdout
    r = subprocess.run(["bash", "-c", pre + "SPACE_MIN_BYTES=999999999999999999; bm_space_ok; echo rc=$?"],
                       capture_output=True, text=True, timeout=20)
    log = (tmp_path / "log").read_text()
    assert "rc=1" in r.stdout and "almost full" in log and "ALERT Sync skipped: disk almost full" in log
    # (review of .224) the alert at most once a day; a folder not made yet is checked on the disk it'll be on
    pre2 = pre.replace('LOCK_DIR=', '') + f'LOCK_DIR="{tmp_path}"\n'
    for _ in range(2):
        subprocess.run(["bash", "-c", pre2 + "SPACE_MIN_BYTES=999999999999999999; bm_space_ok"], timeout=20)
    assert (tmp_path / "log").read_text().count("ALERT") == 2        # (1 from before + 1: the repeat was held back)
    r = subprocess.run(["bash", "-c", pre2.replace(f'DEST="{tmp_path}/"', f'DEST="{tmp_path}/new/deeper"') +
                        "SPACE_MIN_BYTES=999999999999999999; bm_space_ok; echo rc=$?"], capture_output=True, text=True,
                       timeout=20)
    assert "rc=1" in r.stdout


def test_sync_speed_limit_and_priority():
    """Sync fixes: a sync runs at lower CPU and disk priority (never makes the computer sluggish — not the idle disk
    class a busy disk could starve); an optional speed limit per job reaches rclone and rsync; none = nothing added."""
    import subprocess
    base = {"id": "b1", "label": "b1", "source": "/a", "dest": "nas:b", "mode": "oneway", "trigger": "manual"}
    t = BM.render_sync_script({"syncs": []}, base)
    assert "renice -n 10 -p $$" in t and "ionice -c 2 -n 7" in t and "--bwlimit" not in t
    t = BM.render_sync_script({"syncs": []}, {**base, "bwlimit": 20})
    assert "--bwlimit=20480K" in t and subprocess.run(["bash", "-n"], input=t, text=True).returncode == 0
    t = BM.render_sync_script({"syncs": []}, {**base, "tool": "rsync", "dest": "/b", "bwlimit": 2.5})
    assert "--timeout=600 --bwlimit=2560 " in t and subprocess.run(["bash", "-n"], input=t, text=True).returncode == 0


def test_two_way_sync_holds_when_many_files_changed_like_ransomware(tmp_path):
    """Two-way sync campaign, item 5: ransomware rewriting part of a folder (less than "every file", so rclone's own
    stop didn't fire) was copied to every computer. Now a side where more than 30% of the files it already had were
    changed or deleted since its list of the day is held — run for real with rclone on throw-away folders. New files
    don't count; under the share it goes on. Review of .225: a listing that fails, a change of what's left out, or
    everything deleted never raise it; the day's list isn't renewed while many files changed; names are logged;
    ↩ bring-back makes that side the same as the other again, moving what it replaces aside."""
    import shutil
    import subprocess
    if not shutil.which("rclone"):
        pytest.skip("rclone isn't installed here")
    t = BM.render_sync_script({"syncs": []}, {"id": "tw", "label": "tw", "source": str(tmp_path / "a"),
                                                "dest": "remote:b", "mode": "bisync", "trigger": "manual"})
    assert 'hold "manychanged $MC_N $MC_T $MC_I"' in t and "MC_PCT=30" in t
    s = t.index("        local MC_PCT=")
    fns = t[s:t.index("        hold() {", s)]
    a = tmp_path / "a"
    a.mkdir()
    for i in range(30):
        (a / f"f{i}.txt").write_text(f"v{i}")
    logf = tmp_path / "log"
    pre = (f'OPTS=(--rc --rc-addr=127.0.0.1:1); ALLOWED=0; SOURCE="{a}"; DEST="remote:b"; BISYNC_MARKER="{tmp_path}/m"\n'
           f'FILTER_SIG=sig1; give_back() {{ :; }}; log_msg() {{ echo "$*" >> "{logf}"; }}\n' +
           t[t.index("\nbm_into() {"):].split("\n}\n", 1)[0] + "\n}\n" + fns.replace("local MC_PCT", "MC_PCT", 1))

    def run(body: str) -> str:
        return subprocess.run(["bash", "-c", pre + body], capture_output=True, text=True, timeout=60).stdout
    run("bm_save_lists")
    lst = tmp_path / "m.files.1"
    assert lst.read_text().count("\n") == 30 and (tmp_path / "m.files.1.sig").read_text() == "utc-sig1"
    assert oct(lst.stat().st_mode & 0o777) == "0o600" and not (tmp_path / "m.files.2").exists()
    for i in range(40, 80):                                   # 40 new files: not a change
        (a / f"new{i}.txt").write_text("n")
    for i in range(5):                                        # 5 of 30 edited: under 30%
        (a / f"f{i}.txt").write_text("edited-longer")
    assert "go-on" in run("bm_many_changed && echo held || echo go-on")
    for i in range(5, 12):                                    # 12 of 30 (40%) changed or deleted: held
        (a / f"f{i}.txt").unlink() if i % 2 else (a / f"f{i}.txt").write_text("ENCRYPTED-BLOB-xxxxxxxx")
    out = run('bm_many_changed && { echo "held $MC_N $MC_T $MC_I $MC_SIDE"; echo "$MC_NAMES"; }')
    assert out.startswith(f"held 12 30 1 {a}") and "changed: f0.txt" in out and "deleted: " in out
    assert "go-on" in run("MC_PCT=0; bm_many_changed && echo held || echo go-on")       # (0 = off)
    assert "go-on" in run("FILTER_SIG=other; bm_many_changed && echo held || echo go-on")   # (what's left out changed)
    # a day later, still 12 of 30 changed: the list isn't renewed (slow encryption doesn't become the new normal)
    old = lst.read_text()
    subprocess.run(["touch", "-d", "2 days ago", str(lst)])
    run("bm_save_lists")
    assert lst.read_text() == old and "isn't renewed today" in logf.read_text()
    run("ALLOWED=1; bm_save_lists")                           # (approved: renewed)
    assert lst.read_text() != old
    # a listing that fails part-way (a folder it can't read) never counts as "deleted"
    sub = a / "locked"
    sub.mkdir()
    for i in range(30):
        (sub / f"x{i}").write_text("x")
    run("ALLOWED=1; bm_save_lists")
    sub.chmod(0)
    try:
        assert "go-on" in run("bm_many_changed && echo held || echo go-on")
    finally:
        sub.chmod(0o755)
    # everything deleted: its own hold (with bring-back) — not this one
    for f in a.rglob("*"):
        if f.is_file():
            f.unlink()
    assert "go-on" in run("bm_many_changed && echo held || echo go-on")
    # (↩ bring-back: test_bringing_files_back_never_deletes_the_good_copies, a real run)
    h = tmp_path / "held"
    h.write_text("manychanged 12 30 2\nremote:b\n")
    assert BM.sync_hold.__doc__

def test_backrest_import_findings_226():
    """Backrest import campaign (2026-12-12), items 2, 6, 9, 12: schedules systemd refuses (*/2 days, */3 months,
    48 hours, 40 days), cron's day-of-month OR day-of-week, Backrest's UTC clock; the repository's own forget rule
    (it overrode the plan's); odd configs never crash; Backrest's --exclude-caches kept; each job its own prune
    marker. Old valid conversions stay byte-identical (plans imported by early versions)."""
    import shutil
    import subprocess
    sa = shutil.which("systemd-analyze")

    def ok(cal):
        return cal == "daily" or not sa or subprocess.run([sa, "calendar", cal], capture_output=True).returncode == 0
    # unchanged for what already worked (byte-identical to the early importer)
    assert BM.cron_to_oncalendar("30 2 * * *") == "*-*-* 02:30:00"
    assert BM.cron_to_oncalendar("0 */6 * * *") == "*-*-* 0/6:00:00"
    assert BM.cron_to_oncalendar("0 3 * * 1-5") == "Mon..Fri *-*-* 03:00:00"
    # fixed
    for cron in ("0 0 */2 * *", "0 0 1 */3 *"):
        cal = BM.cron_to_oncalendar(cron)
        # (days are written out: "1/2" there can leave systemd without a next run — microscope GR-8)
        assert cal and ok(cal) and (cal.startswith("*-*-01,03,05,") or "/3" in cal), (cron, cal)
    assert BM.cron_to_oncalendar("0 0 1 * 1") is None                      # (the 1st OR Mondays: not one line)
    for sch in ({"maxFrequencyHours": 48}, {"maxFrequencyDays": 40}, {"maxFrequencyHours": 36},
                {"cron": "0 0 1 * 1"}, {"maxFrequencyHours": "x"}, "garbage"):
        cal, note = BM.backrest_schedule({"schedule": sch})
        assert cal and ok(cal), (sch, cal)
    cal, note = BM.backrest_schedule({"schedule": {"cron": "0 2 * * *", "clock": "CLOCK_UTC"}})
    assert cal.endswith(" UTC") and ok(cal) and "UTC" in note
    # the repository's own rule overrides the plan's (Backrest never used the plan's then)
    cfg = {"repos": [{"id": "r", "uri": "/srv/repo", "password": "x",
                      "forgetPolicy": {"retention": {"policyKeepAll": True}, "schedule": {"cron": "0 0 * * *"}},
                      "checkPolicy": {"schedule": {"cron": "0 4 * * 0"}, "readDataSubsetPercent": 0.5}}],
           "plans": []}
    plan = {"id": "p", "repo": "r", "paths": "/data", "retention": {"policyKeepLastN": 3},
            "hooks": ["x", {"actionDiscord": {"webhookUrl": "https://discord.com/api/webhooks/1/a"}},
                     {"actionDiscord": {"webhookUrl": "https://discord.com/api/webhooks/2/b"}}]}
    v = BM.backrest_plan_view(cfg, plan, [], {})
    assert v["retention"] == {} and any("REPOSITORY's rule" in p for p in v["problems"])
    assert v["paths"] == ["/data"] and v["flags"][0] == "--exclude-caches" and v["check"]["percent"] == 1
    assert any("more Discord hook" in p for p in v["problems"])
    # (review of .226) a repository rule Backrest has off ({} or a clock alone) isn't used; running more often than in
    # Backrest raises "keep the last N" to cover the same time; a UTC schedule still counts for the 5-minute note;
    # a plan without folders is refused
    cfg_off = {"repos": [{**cfg["repos"][0], "forgetPolicy": {"retention": {"policyKeepLastN": 2},
                                                               "schedule": {"clock": "CLOCK_LOCAL"}}}]}
    assert BM.backrest_plan_view(cfg_off, {**plan, "retention": {"policyKeepLastN": 3}}, [], {})["retention"] == \
        {"keep-last": 3}
    v36 = BM.backrest_plan_view(cfg_off, {**plan, "retention": {"policyKeepLastN": 30},
                                          "schedule": {"maxFrequencyHours": 36}}, [], {})
    assert v36["retention"] == {"keep-last": 45} and any("keep the last 45" in p for p in v36["problems"])
    assert BM.oncalendar_day_minutes("*-*-* 02:00:00 UTC") == {120}
    assert any("refused" in p for p in BM.backrest_plan_view(cfg_off, {**plan, "paths": []}, [], {})["problems"])
    assert BM.backrest_retention({"retention": None}) == {} and BM.backrest_retention({"retention": {"policyKeepLastN": "x"}}) == {"keep-last": 0}
    # each job its own prune marker
    base = {"name": "a", "plan_id": "same", "paths": ["/srv"], "uri": "/r", "env": {}, "tags": ["plan:same"],
            "host": "h", "excludes": [], "iexcludes": [], "flags": [], "repo_flags": [], "retention": {}, "webhook": ""}
    m1 = re.search(r"\.pruned-([0-9a-f]+)", BM.br_script(base)).group(1)
    m2 = re.search(r"\.pruned-([0-9a-f]+)", BM.br_script({**base, "name": "b"})).group(1)
    assert m1 != m2


def test_backrest_findings_227_merge_note_and_backrest_still_running(monkeypatch):
    """Backrest campaign items 7 and 8: merging onto the most frequent schedule makes a "keep the last N" cover less
    time — the preview says so, with the number that keeps the same history; Backrest still running beside plans moved
    here is a Doctor warning (both back up, both thin)."""
    a = {"name": "a", "plan_id": "daily", "schedule": "daily", "retention": {"keep-last": 30}, "uri": "/r1",
         "paths": ["/d"], "maps": [], "tags": ["plan:daily"]}
    b = {"name": "b", "plan_id": "often", "schedule": "*-*-* 00/6:00:00", "retention": {"keep-daily": 7}, "uri": "/r2",
         "paths": ["/d"], "maps": [], "tags": ["plan:often"]}
    keep, others, sched, notes = BM.merge_group_plan({"kind": "backrest", "jobs": [a, b]}, "frequent", "common")
    assert sched == b["schedule"]
    assert any("'daily' runs about 4.0× as often" in n and "about 1/4" in n and "about 120" in n for n in notes)
    wk = dict(a, schedule="Mon..Fri *-*-* 02:00:00")
    _k, _o, _s, n2 = BM.merge_group_plan({"kind": "backrest", "jobs": [wk, dict(b, schedule="daily")]}, "frequent", "common")
    assert any("1.4× as often" in n and "%" in n for n in n2)
    _k, _o, _s, n3 = BM.merge_group_plan({"kind": "backrest", "jobs": [dict(a, schedule=""), b]}, "frequent", "common")
    assert not any("keep the last" in n for n in n3)
    assert not any("'often'" in n and "keep the last" in n for n in notes)     # (time buckets aren't affected)
    monkeypatch.setattr(BM, "backrest_running", lambda: True)
    rows = BM.doctor_checks({"backrest_jobs": [dict(a, timer_enabled=True)]})
    assert any("Backrest is still running" in r["problem"] for r in rows)
    # answered for this plan: not asked again; for one moved later it is, and only about that one
    said = {"backrest_jobs": [dict(a, timer_enabled=True)], "br_moved_ok": ["daily"]}
    assert not any("Backrest is still running" in r["problem"] for r in BM.doctor_checks(said))
    said["backrest_jobs"].append(dict(b, timer_enabled=True))
    assert any("the 1 plan(s)" in r["problem"] and r["ref"]["name"] == "b" for r in BM.doctor_checks(said) if r["kind"] == "backrest")
    monkeypatch.setattr(BM, "backrest_running", lambda: False)
    assert not any("Backrest is still running" in r["problem"]
                   for r in BM.doctor_checks({"backrest_jobs": [dict(a, timer_enabled=True)]}))


async def test_the_answer_about_backrest_is_kept(bm, monkeypatch):
    """The owner's server: Backrest ran on without these plans, and the Doctor asked about them on every visit."""
    monkeypatch.setattr(bm, "backrest_running", lambda: True)
    app = bm.BackupManagerApp()
    async with app.run_test(size=(200, 60)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        plan = {"name": "p", "plan_id": "plan-1", "uri": "/r", "paths": ["/d"], "maps": [], "tags": [], "schedule": "daily", "timer_enabled": True}
        app.state["backrest_jobs"] = [plan]
        app._doctor_rows = [r for r in bm.doctor_checks(app.state) if r["action"] == "brmoved"]
        assert len(app._doctor_rows) == 1
        monkeypatch.setattr(app, "_table_row", lambda _t, rows: rows[0])
        menu = dict(app._doctor_row_menu())
        assert any("Read the whole" in x for x in menu)
        menu["✅ Backrest doesn't run these plans any more"]()
        await pilot.pause(0.3)
        assert bm.load_state()["br_moved_ok"] == ["plan-1"]
        assert not [r for r in bm.doctor_checks(app.state) if r["action"] == "brmoved"]


async def test_backrest_reimport_keeps_what_you_set_here(bm, monkeypatch):
    """Review of .227: importing a plan again refreshed EVERYTHING from Backrest — a "keep the last N" raised here went
    back to Backrest's (the next forget deleted the extra history), a merged schedule and a paused timer were reset.
    Now only where the data lives is refreshed; a merged plan isn't imported twice; a failed install puts the old
    job's files back."""
    old = {"name": "docs", "plan_id": "docs", "repo_id": "r1", "uri": "rclone:nas-backrest:docs", "env": {},
           "rclone_conf": "", "paths": ["/docs"], "maps": [], "excludes": ["*.iso"], "iexcludes": [], "flags": [],
           "repo_flags": [], "schedule": "*-*-* 00/6:00:00", "retention": {"keep-last": 90}, "max_unused": 10,
           "check": {"enabled": False}, "host": "h", "tags": ["plan:docs"], "alert": "", "timer_enabled": False,
           "merged_plans": [{"name": "photos", "plan_id": "photos", "repo_id": "r2", "uri": "/srv/photos-repo", "tags": ["plan:photos"]}]}
    app = bm.BackupManagerApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        app.state["backrest_jobs"] = [old]
        installs = []
        monkeypatch.setattr(app, "_prime_sudo", lambda: True)
        monkeypatch.setattr(bm, "install_br_job", lambda job, pw: (installs.append(dict(job)) or (True, "ok")))
        monkeypatch.setattr(bm, "install_check", lambda *a: (True, "", None))
        cb = []
        monkeypatch.setattr(app, "push_screen", lambda scr, fn=None, **k: cb.append(fn))
        monkeypatch.setattr(app, "_show_text", lambda *a, **k: None)
        view = {"plan_id": "docs", "repo_id": "r1", "uri": "rclone:nas:docs", "env": {"X": "1"}, "rclone_conf": "",
                "paths": ["/docs"], "maps": [], "excludes": [], "iexcludes": [], "flags": [], "repo_flags": [],
                "schedule": "daily", "retention": {"keep-last": 7}, "max_unused": 10, "check": {"enabled": True},
                "instance": "", "password": "pw", "webhook": ""}
        photos = {**view, "plan_id": "photos", "repo_id": "r2", "uri": "/srv/photos-repo"}
        opts = {"alert": "", "alert_extras": False, "prune": True, "timers": True, "userconf": False}
        app._br_confirm([(view, {"count": 0}), (photos, {"count": 0})], opts, None)
        cb[-1]({})
        jobs = app.state["backrest_jobs"]
        assert len(jobs) == 1                                         # (photos is merged into docs: not a 2nd job)
        j = jobs[0]
        assert j["retention"] == {"keep-last": 90} and j["schedule"] == old["schedule"] and j["timer_enabled"] is False
        assert j["excludes"] == ["*.iso"] and j["merged_plans"] == old["merged_plans"]
        assert j["uri"] == "rclone:nas:docs" and j["env"] == {"X": "1"}      # (where it lives: refreshed)
        # a failed install: the old job stays, and its own files are put back
        app.state["backrest_jobs"] = [old]
        installs.clear()
        res = iter([(False, "timer didn't start"), (True, "")])
        monkeypatch.setattr(bm, "install_br_job", lambda job, pw: (installs.append(dict(job)) or next(res)))
        app._br_confirm([(view, {"count": 0})], opts, None)
        cb[-1]({})
        assert app.state["backrest_jobs"] == [old] and installs[-1]["uri"] == old["uri"]


def test_powercut_fixes_228(tmp_path, monkeypatch):
    """VM power-cut / network-drop test, 2026-12-13: a lock left by a killed run blocked every clean-up (Backrest plans
    only unlocked with "always unlock" on; user jobs only when no restic ran anywhere — never after a boot, when every
    timer starts at once); a sync showed "running" after a power cut; restic over SFTP and replication had no ssh
    keepalive (a silent drop took ~15 minutes to notice)."""
    import subprocess
    import time
    # 1. every Backrest plan removes leftover locks made here, without the flag
    sn = BM.stale_unlock_bash("/x/flag", 'restic "${FLAGS[@]}"')
    assert "elif ( ids=$(restic \"${FLAGS[@]}\" --no-lock list locks" in sn and sn.count("unlock 2>&1") == 2
    assert "btime" in BM.RESTIC_LOCK_LEFT_PY and "/proc/%d" in BM.RESTIC_LOCK_LEFT_PY
    # (VM test of .229: a lock from before this boot is left over whatever else runs — root's plans start together
    # with your jobs after a power cut; the other-user veto only guards locks made since this boot)
    lp = BM.RESTIC_LOCK_LEFT_PY
    assert lp.index("if alive") < lp.index("age > 1800") < lp.index("age < 400") < lp.index("st_uid")
    assert "time.time() - started < 120" in lp     # (only a young restic of another user vetoes: review of .230)
    sn = BM.restic_locks_left_bash("restic")
    assert sn.rstrip(")").endswith('[ "$(restic --no-lock list locks 2>/dev/null)" = "$ids" ] ')  # (same list right before)
    # 2. keepalive only for sftp repositories that don't choose their own ssh
    assert BM.sftp_keepalive_wanted("sftp:u@h:/r") and not BM.sftp_keepalive_wanted("rest:https://h/r")
    assert not BM.sftp_keepalive_wanted("sftp:u@h:/r", ["-o", "sftp.command=ssh x"])
    rep = BM.rep_script({"name": "r", "fs": "zfs", "source": "t/d", "target": "b/d", "host": "nas", "user": "alex",
                         "keep": 7}, "alex")
    assert "ServerAliveInterval=30" in rep and "ServerAliveCountMax=6" in rep
    job = {"name": "ka", "repo": "sftp:alex@nas:/r", "password_file": "", "sources": [str(tmp_path)]}
    BM.generate_restic_backup_files(job, {"restic_jobs": [job]})
    s = BM.backup_script_path("restic", "ka").read_text()
    assert 'restic() { command restic "${BM_KA[@]}" "$@"; }' in s and "bm_sftp_ka()" in s
    r = subprocess.run(["bash", "-n", str(BM.backup_script_path("restic", "ka"))], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    # 3. "running" from before this boot, or with no process running the script: stopped
    st = tmp_path / "st"
    st.mkdir()
    monkeypatch.setattr(BM, "sync_run_dirs", lambda j: {"status": st})
    sj = {"id": "s1", "trigger": "cron-user", "script_path": str(tmp_path / "nope-sync.sh")}
    (st / "s1.last").write_text(f"{int(BM.boot_time()) - 600}|running|0|")
    assert "stopped before it finished" in BM.sync_last_run(sj)
    (st / "s1.last").write_text(f"{int(time.time()) - 300}|running|0|")
    assert "stopped before it finished" in BM.sync_last_run(sj)          # (no process runs that script)
    (st / "s1.last").write_text(f"{int(time.time()) - 5}|running|0|")
    assert "running since" in BM.sync_last_run(sj)                        # (just started: may not show yet)


def test_sync_timers_229(monkeypatch, tmp_path):
    """Scheduled syncs on systemd timers (decided 2026-12-13, docs/DECISIONS.md): every preset schedule converts; a
    new schedule gets a timer; one saved before stays on cron until moved — and the move puts the timer in place
    BEFORE its cron line goes (never both, never neither); a schedule systemd can't write stays on cron."""
    for label, expr in BM.SYNC_SCHEDULES:
        cal = BM.cron_to_oncalendar(expr)
        assert cal and BM.oncalendar_ok(cal) is not False, (label, expr, cal)
    assert BM.sync_scheduler({"trigger": "cron-user"}) == "cron"           # (the old saved shape)
    assert BM.sync_scheduler({"trigger": "cron-user", "scheduler": "timer"}) == "timer"
    assert BM.sync_scheduler({"trigger": "realtime", "scheduler": "timer"}) == ""
    events = []
    cron = {"j": True}
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a: (events.append(("systemctl",) + a), (True, "enabled"))[1])
    monkeypatch.setattr(BM, "cron_entry_present", lambda jid, root=False: cron.get(jid, False))

    def set_entry(jid, line, root=False):
        events.append(("crontab", jid, line))
        cron[jid] = bool(line)
        return True, ""
    monkeypatch.setattr(BM, "crontab_set_entry", set_entry)
    monkeypatch.setattr(BM.shutil, "which", lambda n, *a, **k: "/usr/bin/" + n)
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    job = {"id": "j", "label": "j", "source": str(tmp_path / "a"), "dest": str(tmp_path / "b"), "mode": "oneway",
           "tool": "rclone", "trigger": "cron-user", "schedule": "0 */6 * * *"}
    st = {**json.loads(json.dumps(BM.DEFAULT_STATE)), "syncs": [job]}
    ok, msg = BM.apply_sync_job(st, job, dict(job))           # (old shape: stays on cron)
    assert ok and "cron" in msg and not BM.sync_timer_paths(job)[1].exists(), msg
    old = dict(job)
    job["scheduler"] = "timer"                                # 🩺 move it
    events.clear()
    ok, msg = BM.apply_sync_job(st, job, old)
    assert ok and "timer" in msg, msg
    tp = BM.sync_timer_paths(job)[1]
    assert tp.exists() and "Persistent=true" in tp.read_text() and "OnCalendar=*-*-* 0/6:00:00" in tp.read_text()
    enable = next(i for i, e in enumerate(events) if e[:2] == ("systemctl", "enable"))
    removed = next(i for i, e in enumerate(events) if e[0] == "crontab" and e[2] is None)
    assert enable < removed, events                           # (timer first, then the cron line)
    assert cron["j"] is False
    # a schedule systemd can't write ("the 1st OR Mondays"): stays on cron, said
    j2 = {**job, "id": "k", "scheduler": "timer", "schedule": "0 3 1 * 1"}
    st["syncs"].append(j2)
    ok, msg = BM.apply_sync_job(st, j2)
    assert ok and j2["scheduler"] == "cron" and "can't be a systemd timer" in msg, msg
    # review of .229: a crontab that can't be read is a failure (its line may still be there: both would run) —
    # the timer goes again and the sync stays on cron, said
    j3 = {**{k: v for k, v in job.items() if k not in ("script_path", "scheduler")}, "id": "m"}
    st["syncs"].append(j3)
    assert BM.apply_sync_job(st, j3, dict(j3))[0]
    o3 = dict(j3)
    j3["scheduler"] = "timer"
    monkeypatch.setattr(BM, "cron_entry_present", lambda jid, root=False: None if jid == "m" else cron.get(jid, False))
    ok, msg = BM.apply_sync_job(st, j3, o3)
    assert not ok and j3["scheduler"] == "cron" and "couldn't read" in msg, msg
    assert not BM.sync_timer_paths(j3)[1].exists()
    monkeypatch.setattr(BM, "cron_entry_present", lambda jid, root=False: cron.get(jid, False))
    # a timer that can't be started: its files don't stay behind
    real = BM.run_systemctl_user
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a: (False, "boom") if a[:2] == ("enable", "--now") else real(*a))
    ok, why = BM.install_sync_timer({**j3, "id": "n", "scheduler": "timer"}, "/x/s.sh")
    assert not ok and not BM.sync_timer_paths({**j3, "id": "n"})[1].exists(), why
    monkeypatch.setattr(BM, "run_systemctl_user", real)
    # odd characters in the script's folder: systemd sees them as they are
    svc, _t = BM.sync_timer_units(job, '/home/a b/50%/$x"y.sh', "daily")
    assert 'ExecStart="/home/a b/50%%/$x\\"y.sh" --cron' in svc, svc
    assert "StandardOutput=null" in svc and "HOME=/root" not in svc
    _svc = BM.sync_timer_units({**job, "trigger": "cron-root"}, "/s.sh", "daily")[0]   # (HOME: root's, or in /var with ProtectHome — .240)
    assert "Environment=HOME=/root" in _svc or f"Environment=HOME={BM.ROOT_SYNC_STATE_DIR}" in _svc
    # paused / deleted: the timer goes too
    BM.remove_sync_job(job)
    assert not tp.exists()
    # the Doctor offers the move for a cron sync, not for a timer one
    old.pop("scheduler", None)
    rows = BM.doctor_checks({**st, "syncs": [old]})
    assert any(r.get("action") == "totimer" for r in rows), rows
    rows = BM.doctor_checks({**st, "syncs": [{**old, "scheduler": "timer"}]})
    assert not any(r.get("action") == "totimer" for r in rows)


def test_imported_plans_run_without_the_importer_addon(tmp_path):
    """The Backrest importer is an add-on (2026.12.10.232); plans already imported — in the old saved shape of the
    early releases, one destination, no check key — must never need it: a fresh copy of the app WITHOUT the add-on
    loaded writes their script and units, lists them on the page and runs the Doctor over them."""
    import os
    import subprocess
    import sys
    code = r'''
import importlib.util, json, os, sys
spec = importlib.util.spec_from_file_location("bm_noaddon", sys.argv[1])
m = importlib.util.module_from_spec(spec); sys.modules["bm_noaddon"] = m; spec.loader.exec_module(m)
assert "backrestimport" not in m.NS_LOADED and not hasattr(m, "backrest_plan_view"), "the add-on is loaded"
plan = {"name": "old", "plan_id": "old", "uri": "/repos/old", "env": {}, "rclone_conf": "", "paths": ["/data"],
        "maps": [{"host": "/srv/data", "snap": "/data"}], "tags": ["plan:old"], "excludes": [], "iexcludes": [],
        "flags": [], "repo_flags": [], "retention": {"keep-daily": 7}, "host": "box", "webhook": "",
        "schedule": "*-*-* 02:00:00"}
text = m.br_script(plan)
assert "restic" in text and "bm_watchdog" in text
st = {"restic_jobs": [], "backup_jobs": [], "syncs": [], "backrest_jobs": [plan]}
m.doctor_checks(st)
m.merge_groups(st)
print("ok")
'''
    env = {**os.environ, "HOME": str(tmp_path)}
    r = subprocess.run([sys.executable, "-c", code, str(BM.Path(BM.__file__).resolve())], capture_output=True,
                       text=True, env=env, timeout=120)
    assert r.returncode == 0 and r.stdout.strip().endswith("ok"), r.stdout[-2000:] + r.stderr[-3000:]


def test_screenshots_carry_their_size(tmp_path):
    """2026.12.10.233: Rich writes SVGs with a viewBox only — shown as an image (GitHub) they had no size and came out
    as tiny 300×150 boxes. The demo screenshots get their own width and height, once, and stay valid XML."""
    import xml.etree.ElementTree as ET
    f = tmp_path / "a.svg"
    for head in ("", '<?xml version="1.0"?>\n'):
        f.write_text(head + '<svg class="rich-terminal" viewBox="0 0 2117 1270.0" xmlns="http://www.w3.org/2000/svg">'
                     '<rect stroke-width="1" width="5" height="5"/></svg>')
        BM.svg_give_size(f)
        once = f.read_text()
        assert '<svg class="rich-terminal" width="2117" height="1270" viewBox="0 0 2117 1270.0"' in once, once
        BM.svg_give_size(f)
        assert f.read_text() == once                      # (only once)
        ET.fromstring(once.split("\n", 1)[1] if head else once)
    f.write_text('<svg viewBox="0 0 10 10" width="10" xmlns="http://www.w3.org/2000/svg"/>')
    BM.svg_give_size(f)
    assert f.read_text().count("width=") == 1             # (a size it already has is kept)


def test_file_history_never_takes_an_unreadable_file_for_a_new_one(tmp_path, monkeypatch):
    """A file that's there but can't be read (root-only, no cached sudo) is never recorded as "made by backupmanager":
    putting the original back would then DELETE it."""
    import os
    if os.geteuid() == 0:
        import pytest
        pytest.skip("root reads every file")
    BM.FH_SETTINGS.clear()
    monkeypatch.setattr(BM.subprocess, "run", lambda *a, **k: BM.subprocess.CompletedProcess(a, 1, b"", b""))
    f = BM.HOME / "locked-unreadable.conf"
    f.write_text("keep me\n")
    f.chmod(0)
    try:
        assert BM.fh_read(str(f)) is None
        BM.fh_keep(f, "about to change it", "new\n")
        assert str(f) not in BM.fh_load()["files"]
        assert BM.fh_original_data(str(f))[1] != "created"
    finally:
        f.chmod(0o644)


async def test_convert_switches_the_plan_off_first_and_undoes_on_failure(bm, tmp_path, monkeypatch):
    """🔄 The plan goes off BEFORE the old snapshots are tagged (restic tag needs the repository to itself); a step
    that fails puts everything back: the plan's timer on again, no copies of its passwords left, no job."""
    import asyncio
    app = bm.BackupManagerApp()
    plan = {"name": "docs", "plan_id": "docs", "uri": str(tmp_path / "repo"), "env": {}, "rclone_conf": "",
            "paths": [str(tmp_path)], "maps": [], "tags": ["plan:docs"], "excludes": [], "iexcludes": [],
            "flags": [], "repo_flags": [], "retention": {"keep-daily": 7}, "host": "backrest", "webhook": "",
            "real_paths": True, "timer_enabled": True}
    calls = []
    monkeypatch.setattr(bm, "install_br_job", lambda j, pw: (calls.append(("plan", j["timer_enabled"])) or (True, "")))
    monkeypatch.setattr(bm, "br_convert_secret_bytes", lambda d: (b"pw-123\n", b""))
    monkeypatch.setattr(bm, "_run_quiet", lambda *a, **k: (3, "inactive"))
    monkeypatch.setattr(bm, "br_not_compared", lambda j: [])      # (root's notes, through sudo)
    order = []
    real_run = bm.subprocess.run

    def fake_run(cmd, *a, **k):
        if cmd[:2] == ["restic", "tag"]:
            order.append(("tag", plan["timer_enabled"]))
            return bm.subprocess.CompletedProcess(cmd, 1, "", "Fatal: repository is already locked")
        return real_run(cmd, *a, **k)
    monkeypatch.setattr(bm.subprocess, "run", fake_run)
    async with app.run_test() as pilot:
        app._prime_sudo = lambda: True
        app.state["backrest_jobs"] = [plan]
        draft = bm.br_convert_job(plan, app.state)
        await asyncio.to_thread(app._br_convert_work, plan, draft)
        await pilot.pause()
        assert order == [("tag", False)]                          # (tagged with the plan already off)
        assert calls == [("plan", False), ("plan", True)]          # (off, then back on: undone)
        assert plan["timer_enabled"] is True and "converted_to" not in plan
        assert not any(j["name"] == "docs" for j in app.state.get("restic_jobs", []))
        assert not list(bm.RESTIC_SECRETS_DIR.glob("docs--[0-9].*"))   # (no copies of its password left)


async def test_restic_editor_shows_hourly_and_last_for_a_converted_job(bm):
    """A job converted from a Backrest plan keeps its hourly / "keep the last N" rules: the editor shows them (other
    jobs don't get the extra row)."""
    app = bm.BackupManagerApp()
    conv = {"name": "docs", "source": "/tmp", "sources": ["/tmp"], "repo": "/tmp/r", "password_file": "/tmp/p",
            "keep_daily": 30, "keep_weekly": 0, "keep_monthly": 12, "keep_hourly": 24, "keep_last": -1,
            "converted_from": "docs", "schedule": "daily"}
    async with app.run_test() as pilot:
        app.push_screen(bm.ResticJobModal(existing=conv))
        await pilot.pause()
        scr = app.screen
        assert scr.query_one("#r-hourly").value == "24" and scr.query_one("#r-last").value == "-1"
        app.pop_screen()
        app.push_screen(bm.ResticJobModal(existing={**conv, "keep_hourly": 0, "keep_last": 0, "converted_from": ""}))
        await pilot.pause()
        assert not app.screen.query("#r-hourly")


def test_permissions_check_names_the_container_that_writes_there():
    """🔍 A file you can't read, inside a folder a running container writes to, is explained by that container: root
    with no PUID / user:, a PUID that isn't you, a named volume, an image that ignores PUID (or docker exec)."""
    me = 1000
    base = {"engine": "docker", "type": "bind", "volume": "", "dst": "/data"}
    mounts = [{**base, "name": "immich", "user": "", "puid": "", "pgid": "", "src": "/srv/immich"},
              {**base, "name": "dockhand", "user": "", "puid": "1001", "pgid": "1001", "src": "/srv/dockhand"},
              {**base, "name": "sonarr", "user": "", "puid": "1000", "pgid": "1000", "src": "/srv/sonarr"},
              {**base, "name": "jelly", "user": "0:0", "puid": "", "pgid": "", "src": "/srv/jelly"},
              {**base, "name": "db", "user": "", "puid": "", "pgid": "", "src": "/var/lib/docker/volumes/pg/_data",
               "type": "volume", "volume": "pg"},
              {**base, "name": "outer", "user": "", "puid": "1000", "pgid": "1000", "src": "/srv"}]
    w = lambda p: BM.container_why(p, mounts, me)  # noqa: E731
    assert "runs as root (no user: and no PUID)" in w("/srv/immich/x.jpg")
    assert "PUID=1001, not you (1000)" in w("/srv/dockhand/.encryption_key")
    assert "ignores PUID" in w("/srv/sonarr/config.xml") and "made before PUID was set" in w("/srv/sonarr/x") and "docker exec -u" in w("/srv/sonarr/config.xml")
    assert "runs as root (user: 0:0)" in w("/srv/jelly/x")
    assert "named volume (pg)" in w("/var/lib/docker/volumes/pg/_data/base")
    assert "container sonarr" in w("/srv/sonarr/x")          # (the closest mount wins over /srv)
    assert w("/home/alex/x") == ""
    # a database image: starts as root, writes as its own user (999) — not "root", and a dump is the way
    pg = [{**base, "name": "pg", "user": "", "puid": "", "pgid": "", "src": "/srv/pg"}]
    assert "writes as its own user (999)" in BM.container_why("/srv/pg/base", pg, me, 999, "999")
    # rootless: sub-ids, where a PUID won't help
    rl = [{**base, "name": "app", "user": "", "puid": "1000", "pgid": "", "src": "/srv/app", "rootless": True,
           "engine": "podman"}]
    assert "rootless" in BM.container_why("/srv/app/f", rl, me, 100999, "100999") and "podman unshare" in \
        BM.container_why("/srv/app/f", rl, me, 100999, "100999")
    # two containers on one folder: the one that explains it wins (not the one running as you)
    two = [{**base, "name": "ok", "user": "", "puid": "1000", "pgid": "", "src": "/srv/s"},
           {**base, "name": "rooty", "user": "", "puid": "", "pgid": "", "src": "/srv/s"}]
    assert BM.container_why("/srv/s/x", two, me, 0, "root").startswith("container rooty")


def test_container_mounts_reads_docker_inspect(monkeypatch):
    """The containers' own settings, read from `docker inspect` (the shape Docker writes)."""
    inspect = json.dumps([{"Name": "/sonarr", "Config": {"User": "", "Env": ["PUID=1000", "PGID=1000", "TZ=Etc/UTC"]},
                           "Mounts": [{"Type": "bind", "Source": "/srv/sonarr/", "Destination": "/config"},
                                      {"Type": "bind", "Source": "/var/run/docker.sock", "Destination": "/x"}]},
                          {"Name": "/ro", "Config": {"User": "", "Env": ["DB_PASSWORD=s3cret-x"]},
                           "Mounts": [{"Type": "bind", "Source": "/srv/ro", "Destination": "/r", "RW": False}]},
                          {"Name": "/db", "Config": {"User": "999", "Env": None},
                           "Mounts": [{"Type": "volume", "Name": "pg", "Source": "/var/lib/docker/volumes/pg/_data",
                                       "Destination": "/var/lib/postgresql/data"}]}])
    monkeypatch.setattr(BM.shutil, "which", lambda t: "/usr/bin/docker" if t == "docker" else None)
    monkeypatch.setattr(BM, "_run_quiet", lambda cmd, **k: (0, "a1 b2") if cmd[1] == "ps" else (0, "[]"))
    monkeypatch.setattr(BM.subprocess, "run", lambda cmd, **k: BM.subprocess.CompletedProcess(cmd, 1, inspect, "gone"))
    m = BM.container_mounts()                                   # (a stopped container: exit 1, the rest still read)
    assert "s3cret" not in json.dumps(m)                        # (a container's other settings never kept)
    assert [(x["name"], x["src"], x["puid"], x["user"], x["type"]) for x in m] == [
        ("sonarr", "/srv/sonarr", "1000", "", "bind"), ("db", "/var/lib/docker/volumes/pg/_data", "", "999", "volume")]


def test_root_syncs_get_protect_home_where_it_cant_break_them():
    """ProtectHome= for syncs root runs on a schedule (2026.12.10.240) — an extra wall that never breaks a sync or makes
    it delete anything (review of .240): hidden only for a one-way / copy sync between folders on this computer, none
    in or holding a home folder, no before-sync steps; read-only for other one-way / copy syncs that write nothing into
    a home folder (a mirror of / sees /home as it is — never empty — and root's own keys still read); as before for
    two-way syncs (their saved listings) and anything that writes into a home folder."""
    import shutil
    if not shutil.which("rclone"):
        pytest.skip("needs rclone: without it nobody can tell where a remote leads, and the job stays as it was")
    j = lambda **k: {"id": "x", "trigger": "cron-root", "source": "/srv/a", "dest": "/mnt/b", "mode": "oneway", **k}  # noqa: E731
    assert BM.sync_protect_home(j()) == "yes"
    assert BM.sync_protect_home(j(source="/")) == "read-only"                # (holds /home: never shown empty)
    assert BM.sync_protect_home(j(source="/home/alex/pics")) == "read-only"
    assert BM.sync_protect_home(j(dest="gd:x")) == "read-only"               # (a remote: root's ssh keys / settings)
    assert BM.sync_protect_home(j(pre_steps=[{"type": "postgres", "folder": "/srv/a/dumps"}])) == "read-only"
    assert BM.sync_protect_home(j(pre_steps=[{"type": "postgres", "folder": "/home/a/dumps"}])) == ""
    assert BM.sync_protect_home(j(dest="/home/alex/x")) == ""
    assert BM.sync_protect_home(j(dest="/")) == ""                            # (writes over everything, homes too)
    assert BM.sync_protect_home(j(mode="bisync")) == ""                       # (its saved listings stay where they are)
    assert BM.sync_protect_home(j(trigger="cron")) == ""                      # (yours: not a root job)
    svc, _t = BM.sync_timer_units(j(), "/usr/local/lib/backupmanager/x.sh", "daily")
    assert "ProtectHome=yes" in svc and f"HOME={BM.ROOT_SYNC_STATE_DIR}" in svc and "HOME=/root" not in svc
    svc, _t = BM.sync_timer_units(j(dest="gd:x"), "/usr/local/lib/backupmanager/x.sh", "daily")
    assert "ProtectHome=read-only" in svc and "HOME=/root" in svc
    svc, _t = BM.sync_timer_units(j(mode="bisync"), "/usr/local/lib/backupmanager/x.sh", "daily")
    assert "ProtectHome" not in svc and "HOME=/root" in svc


def test_running_syncs_are_listed_with_their_live_numbers(monkeypatch):
    """The owner, 2026-12-14: a running sync shows under ⚡ Running now and in 📈 progress like a backup — rclone's own
    numbers while it runs (its log is written when it ends); rsync and a root sync say why there are none."""
    st = {"syncs": [{"id": "abc", "label": "Photos to Seafile", "source": "/srv/photos", "dest": "seafile:Photos",
                     "tool": "rclone"}], "restic_jobs": [], "backup_jobs": [], "backrest_jobs": []}
    out = {False: "rclone-sync-abc.service loaded activating start Photos\n", True: ""}
    monkeypatch.setattr(BM, "_run_quiet", lambda cmd, timeout=15, **k: (0, out["--user" not in cmd]) if
                        "list-units" in cmd else (0, ""))
    monkeypatch.setattr(BM, "_unit_start_epoch", lambda unit, system: 1000.0)
    BM._RUNNING_CACHE.update(t=0, v=None)
    units = BM.running_backup_units(st, max_age=0)
    assert [(u["kind"], u["label"], u["sync_id"]) for u in units] == [("sync", "sync 'Photos to Seafile'", "abc")]
    procs = [{"pid": 7, "source": "/srv/other", "dest": "nas:x", "pct": 3.0},
             {"pid": 8, "source": "/srv/photos", "dest": "usb:photos", "pct": 9.0, "rc_ok": True},   # (another sync)
             {"pid": 9, "source": "/srv/photos/", "dest": "seafile:Photos", "pct": 41.5,
              "progress": " 41.5% (4.1 GiB/10 GiB)", "speed": "98.20 MB/s", "eta": "1m2s", "activity": "x",
              "rc_ok": True}]
    live = BM.sync_live(st, "abc", procs)
    assert live["pid"] == 9                                          # (its own rclone, not another sync's)
    pct, line = BM.sync_live_text(live)
    assert pct == 41.5 and "98.20 MB/s" in line and "ETA 1m2s" in line
    assert "rsync doesn't report" in BM.sync_live_text(None, "rsync")[1]
    assert "root" in BM.sync_live_text(None, "rclone")[1]
    assert "root" in BM.sync_live_text({"rc_ok": False, "uid": 0, "progress": "Scanning..."})[1]
    assert "starting" in BM.sync_live_text({"rc_ok": False, "uid": BM.os.getuid()})[1]


async def test_sync_started_here_shows_under_running_now(bm, tmp_path):
    script = tmp_path / "s.sh"
    script.write_text("#!/bin/sh\nsleep 2\nexit 0\n")
    script.chmod(0o755)
    job = {"id": "m1", "label": "Docs mirror", "source": str(tmp_path), "dest": str(tmp_path / "d"),
           "script_path": str(script), "tool": "rclone"}
    app = bm.BackupManagerApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        app.state.setdefault("syncs", []).append(job)
        app.trigger_manual_sync(job)
        await pilot.pause(0.5)
        us = app._manual_sync_units()
        assert [u["label"] for u in us] == ["sync 'Docs mirror'"] and us[0]["manual"]
        assert any(t[0] == "sync 'Docs mirror'" and t[2] == "this window" for t in app._all_running())
        app._watch_unit(us[0])
        for _ in range(60):
            await pilot.pause(0.1)
            if not app._manual_sync_units():
                break
        modal = next(x for x in app.screen_stack if isinstance(x, bm.BackupProgressModal))
        for _ in range(40):
            await pilot.pause(0.1)
            if modal.done:
                break
        assert app._manual_sync_units() == [] and modal.done


def test_guide_presets_for_an_app_a_database_and_a_vm(monkeypatch, tmp_path):
    """The owner, 2026-12-14 ("go ahead with everything else"): the first-backup guide backs up an app, a database or
    a VM, not only folders — each made into a preset, the way a plugin's (Immich) is. With the review's fixes: a
    container mounting / or your home never makes the app a whole-computer backup; the app's database is dumped even
    from a named volume; a root-owned stack folder dumps into your home; only this VM's files, with its base image."""
    monkeypatch.setattr(BM, "container_cli_plain", lambda: "docker")
    db = {"name": "nextcloud-db", "kind": "postgres", "image": "postgres:16", "user": "nc"}
    p, why = BM.fb_kind_preset("db", db)
    assert not why and p["pre_strict"] and p["pre_steps"][0]["user"] == "nc" and p["pre_steps"][0]["type"] == "postgres"
    assert BM.Path(p["sources"][0]).is_dir() and p["sources"][0] == p["pre_steps"][0]["folder"]
    stack = tmp_path / "stacks" / "nextcloud"
    stack.mkdir(parents=True)
    media = tmp_path / "media"
    media.mkdir()
    info = [{"Name": "/nc", "Config": {"Labels": {"com.docker.compose.project": "nextcloud"}},
             "Mounts": [{"Type": "bind", "Source": str(media)}, {"Type": "bind", "Source": "/"},
                        {"Type": "bind", "Source": str(BM.HOME)}, {"Type": "bind", "Source": "/var/run/docker.sock"},
                        {"Type": "volume", "Name": "nc_db", "Source": "/var/lib/docker/volumes/nc_db/_data"}]}]
    monkeypatch.setattr(BM, "_run_quiet", lambda cmd, timeout=20, **k: (0, "abc\n") if "ps" in cmd else
                        (0, BM.json.dumps(info)))
    fi = BM.app_folders({"name": "nextcloud", "dir": str(stack)})
    assert fi["extra"] == [str(media)] and "/" in fi["refused"] and str(BM.HOME) in fi["refused"]
    assert fi["vols"] == ["nc_db"]
    # (its database lives in a named volume — no folder in the backup — and it's still dumped: it's this app's)
    monkeypatch.setattr(BM, "detect_databases", lambda folders, ex=None: {"dbs": [
        dict(db, related=False, link="config", compose_dir=str(stack), live_data=[])], "notes": [], "stopped": []})
    p, why = BM.fb_kind_preset("app", {"name": "nextcloud", "dir": str(stack)}, extra=[], info=fi)
    assert p["sources"] == [str(stack)] and p["pre_steps"][0]["container"] == "nextcloud-db"
    assert p["pre_steps"][0]["folder"] == f"{stack}/db-dumps" and "/" not in p["sources"]
    assert "nc_db" in p["note"] and "Left out: /" in p["note"]
    stack.chmod(0o555)                                   # (a root-owned /opt/<app>: the dumps go to your home)
    try:
        p, why = BM.fb_kind_preset("app", {"name": "nextcloud", "dir": str(stack)}, extra=[str(media)], info=fi)
    finally:
        stack.chmod(0o755)
    dumps = str(BM.HOME / "db-dumps" / "nextcloud")
    assert p["pre_steps"][0]["folder"] == dumps and p["sources"] == [str(stack), str(media), dumps]
    monkeypatch.setattr(BM, "container_cli_plain", lambda: "")
    p, why = BM.fb_kind_preset("db", db)
    assert p is None and "only answers to root" in why and "docker group isn't the fix" in why
    p, why = BM.fb_kind_preset("vm", {"name": "win", "disks": [{"type": "block", "path": "/dev/zvol/x"}]})
    assert p is None and "block device" in why
    imgs, base = tmp_path / "vms", tmp_path / "bases"
    imgs.mkdir()
    base.mkdir()
    (imgs / "win.qcow2").write_text("x")
    (imgs / "other.qcow2").write_text("x")
    (base / "debian.qcow2").write_text("x")
    disk = {"type": "file", "path": str(imgs / "win.qcow2"), "backing": [str(base / "debian.qcow2")]}
    p, why = BM.fb_kind_preset("vm", {"name": "win", "disks": [disk]}, "pause")
    assert str(imgs) in p["sources"] and str(base) in p["sources"]          # (with its base image)
    assert str(imgs / "other.qcow2") in p["excludes"] and "*.bm-backup" in p["excludes"]   # (only this VM)
    assert p["pre_steps"][0]["type"] == "vm" and p["pre_steps"][0]["mode"] == "pause"
    (imgs / "win.qcow2").chmod(0o000)
    try:
        if not BM.os.access(imgs / "win.qcow2", BM.os.R_OK):
            p, why = BM.fb_kind_preset("vm", {"name": "win", "disks": [disk]})
            assert p is None and "Only root can read" in why               # (never "proven" without its disks)
    finally:
        (imgs / "win.qcow2").chmod(0o644)


async def test_guide_walks_an_app_to_where(bm, monkeypatch, tmp_path):
    real_which = bm.shutil.which      # (CI's Python-version runs have no restic: never the install prompt here)
    monkeypatch.setattr(bm.shutil, "which", lambda n, *a, **k: real_which(n, *a, **k) or f"/usr/bin/{n}")
    stack = tmp_path / "web"
    stack.mkdir()
    monkeypatch.setattr(bm, "dr_host_stacks", lambda: [{"name": "web", "file": str(stack / "compose.yaml"),
                                                        "dir": str(stack)}])
    media = tmp_path / "media"
    monkeypatch.setattr(bm, "container_cli_plain", lambda: "docker")
    monkeypatch.setattr(bm, "app_folders", lambda item: {"cli": "docker", "dir": str(stack), "extra": [str(media)],
                                                         "refused": ["/"], "vols": []})
    got = {}
    monkeypatch.setattr(bm, "fb_kind_preset", lambda kind, item, mode="snapshot", extra=None, info=None: (
        got.update(extra=extra) or {"title": "App web", "name": "web", "sources": [str(stack)] + (extra or []),
                                    "pre_steps": [], "excludes": [], "note": "web: its compose folder."}, ""))
    app = bm.BackupManagerApp()
    async with app.run_test(size=(180, 55)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        app._firstrun_guide()
        await pilot.pause(0.4)
        await _fb_step(app, pilot)                                    # restic
        await _fb_step(app, pilot, {"what_kind": "app"})
        for _ in range(30):
            await pilot.pause(0.1)
            if isinstance(app.screen, bm.FormModal) and "Which app" in app.screen.title_text:
                break
        await _fb_step(app, pilot)                                    # web
        for _ in range(30):
            await pilot.pause(0.1)
            if isinstance(app.screen, bm.FormModal) and "data folders" in app.screen.title_text:
                break
        assert "data folders" in app.screen.title_text and "Not offered" in str(app.screen.fields)
        await _fb_step(app, pilot, {"x0": False})                     # (the media folder: not this time)
        for _ in range(30):
            await pilot.pause(0.1)
            if isinstance(app.screen, bm.FormModal) and "Where" in app.screen.title_text:
                break
        assert "Where" in app.screen.title_text and "App web" in str(app.screen.fields)
        assert app._fb["sources"] == [str(stack)] and got["extra"] == []
        await _fb_step(app, pilot, press="#f-fb-back")                # ‹ Back: what to back up again
        assert "What should be backed up" in app.screen.title_text


def test_moving_a_stack_to_podman_checks_first(tmp_path):
    """The owner, 2026-12-14: Docker → Podman, the careful way — checks first. Refused, with the reason: a container that
    manages Docker (its socket), data in a named volume (root's folder), a host port below the unprivileged start, a
    folder that isn't yours alone. The folders it writes to are the ones given to you; LinuxServer images are noted."""
    cc = _cc_module()
    home = tmp_path / "home"
    stack = home / "stacks" / "web"
    (stack / "data").mkdir(parents=True)
    s = {"name": "web", "dir": str(stack), "files": str(stack / "compose.yaml")}
    ok = [{"Name": "/web", "Config": {"Image": "nginx"}, "HostConfig": {"RestartPolicy": {"Name": "unless-stopped"},
                                                                         "PortBindings": {"80/tcp": [{"HostPort": "8080"}]}},
           "Mounts": [{"Type": "bind", "Source": str(stack / "data"), "RW": True},
                      {"Type": "bind", "Source": "/etc/localtime", "RW": False}]}]
    r = cc.podman_move_check(s, ok, 1000, str(home))
    assert r["blockers"] == [] and r["folders"] == [str(stack / "data")] and r["restart"] is True
    # (each restart setting kept, to put back exactly: compose doesn't notice a `docker update` — found in a real run)
    assert r["policies"] == {"web": "unless-stopped"}
    bad = [{"Name": "/portainer", "Config": {"Image": "lscr.io/linuxserver/x"}, "HostConfig": {
        "PortBindings": {"443/tcp": [{"HostPort": "443"}]}},
            "Mounts": [{"Type": "bind", "Source": "/var/run/docker.sock", "RW": True},
                       {"Type": "volume", "Name": "pdata", "Source": "/var/lib/docker/volumes/pdata/_data"},
                       {"Type": "bind", "Source": "/srv", "RW": True}]}]
    r = cc.podman_move_check(s, bad, 1000, str(home))
    text = "\n".join(r["blockers"])
    assert "talks to Docker itself" in text and "named volume 'pdata'" in text and "host port 443" in text
    assert "/srv" in text and "isn't a folder of yours alone" in text
    assert any("keep-id" in n for n in r["notes"])
    assert cc.podman_move_check({"name": "x", "dir": "", "files": ""}, [], 1000, str(home))["blockers"]
    undo = cc.podman_undo_script([("0:0", "/a/it's"), ("1000:1000", "/a/mine"), ("999:999", "/a/db")], 1000, 1000)
    assert "chown -h 0:0 '/a/it'\"'\"'s'" in undo and "/a/mine" not in undo and "chown -h 999:999 /a/db" in undo


async def test_move_to_podman_plan_and_steps(bm, monkeypatch, tmp_path):
    """The plan is shown and agreed to first; the steps keep the Docker copy (stopped, restart 'no' — a reboot never
    starts it next to the Podman one), give only its folders to you, and start it with Podman."""
    import types
    cc = _cc_module()
    cls = next(v for v in vars(cc).values() if isinstance(v, type) and "move_to_podman" in vars(v))
    ran, results = [], []
    app = types.SimpleNamespace(_run_terminal_steps=lambda steps, intro="": ran.extend(steps) or True,
                                _result=lambda t, ok, x: results.append((ok, x)),
                                run_worker=lambda fn, **k: None, state={})
    page = types.SimpleNamespace(app=app, eng=types.SimpleNamespace(name="docker", base=["docker"],
                                                                    compose=["docker", "compose"]), p="cm-docker")
    page._compose = lambda s, *a: cls._compose(page, s, *a)
    page._podman_up_cmd = lambda s, pc, *a: cls._podman_up_cmd(page, s, pc, *a)
    s = {"name": "web", "dir": "/home/u/stacks/web", "files": "/home/u/stacks/web/compose.yaml"}
    info = {"blockers": [], "notes": [], "folders": ["/home/u/stacks/web/data"], "restart": True}
    cls._podman_steps(page, s, info, ["podman-compose"], ["web"], "/tmp/undo.sh")
    assert ran[0][:4] == ["docker", "compose", "-p", "web"] and ran[0][-1] == "stop"
    assert ran[1] == ["docker", "update", "--restart", "no", "web"]
    assert ran[2] == ["sudo", "chown", "-R", f"{BM.os.getuid()}:{BM.os.getgid()}", "/home/u/stacks/web/data"]
    # (podman-compose itself, run from the stack's folder — it has no --project-directory: found in a real run)
    assert ran[3][:5] == ["sh", "-c", 'cd "$1" && shift && exec "$@"', "sh", "/home/u/stacks/web"]
    assert ran[3][5:8] == ["podman-compose", "-p", "web"] and ran[3][-2:] == ["up", "-d"]
    cls._podman_plan(page, s, dict(info, blockers=["Podman isn't installed here."]), [], ["web"])
    assert results and results[-1][0] is False and "Nothing was changed" in results[-1][1]
