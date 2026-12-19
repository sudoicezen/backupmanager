"""Second batch of small findings put right before the release of 2026-12-22."""
import os
import subprocess
from pathlib import Path

import pytest
from conftest import load_bm
from test_review_2026_12_15 import _in_app

BM = load_bm()


@pytest.mark.parametrize("out,left", [("busy", True), ("refused", True), ("Fatal: wrong password", False)])
def test_a_backup_you_chose_not_to_start_is_no_failure(monkeypatch, out, left):
    """r2-app-a-5: "❌ failed (exit 1)" after "✖ Don't start it"."""
    async def check(app, pilot):
        said = []

        async def run(*a, **k):
            return 1, out
        monkeypatch.setattr(app, "_run_backup_with_progress", run)
        monkeypatch.setattr(app, "set_status", lambda t: said.append(t))
        monkeypatch.setattr(app, "_home_health_refresh", lambda: None)
        app._check_run("Check", ["true"], Path("/tmp"), "x")
        await pilot.pause(0.4)
        app._engine_restore_run("Restore", ["true"], {})
        await pilot.pause(0.4)
        assert any("❌" in s for s in said) is not left, said
    _in_app(check)


def test_the_rsync_preview_compares_as_the_run_does(monkeypatch, tmp_path):
    """r2-app-a-8: on a FAT stick every file looked changed; ACLs and hard links weren't looked at."""
    async def check(app, pilot):
        ran = []
        monkeypatch.setattr(BM, "_run_quiet", lambda cmd, **k: (0, "msdos\n" if cmd[-1] == "/media/stick" else "ext2/ext3\n"))
        monkeypatch.setattr(BM.subprocess, "run", lambda cmd, **k: ran.append(cmd) or subprocess.CompletedProcess(cmd, 0))
        monkeypatch.setattr(app, "_wait_enter", lambda: None)
        import contextlib
        monkeypatch.setattr(app, "suspend", contextlib.nullcontext)
        job = {"id": "p", "source": str(tmp_path), "dest": "/media/stick", "dests": ["/media/stick", "/mnt/disk"], "tool": "rsync", "keep_extra": True}
        monkeypatch.setattr(BM, "sync_dests", lambda j: j["dests"])
        app._rsync_preview(job)
        ran = [c for c in ran if c[0] == "rsync"]
        assert ["--modify-window=1" in c for c in ran] == [True, False] and all({"-H", "-A", "-X"} <= set(c) for c in ran)
    _in_app(check)


def test_another_users_mount_is_not_stuck(monkeypatch):
    """r2-sync-1-5: offered for a forced unmount, though it worked for whoever made it."""
    def stat(p):
        raise PermissionError(BM.errno.EACCES, "Permission denied")
    with monkeypatch.context() as m:
        m.setattr(BM.os, "stat", stat)
        assert BM.check_mount_point_health("/mnt/cloud")[0] == "healthy"

        def gone(p):
            raise OSError(BM.errno.ENOTCONN, "not connected")
        m.setattr(BM.os, "stat", gone)
        assert BM.check_mount_point_health("/mnt/cloud")[0] == "stale"


@pytest.mark.parametrize("sudo", [True, False])
def test_checkins_count_what_was_updated(monkeypatch, sudo):
    """r2-health-monitor-10: a plan that failed was taken off the syncs' count; a declined password went unsaid."""
    async def check(app, pilot):
        said = []
        app.state["syncs"] = [{"id": "a"}, {"id": "b"}]
        app.state["backrest_jobs"] = [{"name": "p", "plan_id": "p"}]
        monkeypatch.setattr(BM, "apply_sync_job", lambda st, j: (True, ""))
        monkeypatch.setattr(BM, "install_br_job", lambda j, x: (False, "no room"))
        monkeypatch.setattr(BM, "save_state", lambda st: None)
        monkeypatch.setattr(app, "_prime_sudo", lambda: sudo)
        monkeypatch.setattr(app, "_result", lambda t, ok, text: said.append((ok, text)))
        app._checkin_apply()
        assert said[0][0] is False and "Updated 2 sync job(s) and 0 Backrest" in said[0][1]
        assert ("no room" if sudo else "sudo password") in said[0][1]
    _in_app(check)


def test_a_night_asleep_is_no_night_down():
    """r2-health-monitor-5: one failed check before and one after eight hours asleep alerted "down for 8 h" at once."""
    m = {"id": "m", "name": "web", "type": "http", "target": "http://x", "grace_min": 2, "every_min": 1}
    st, t = {}, 1_000_000.0
    assert BM.watch_step(m, st, False, "no network", None, t) == []
    t += 8 * 3600
    BM.watch_clock_fix(st, t, 60)
    assert BM.watch_step(m, st, False, "no network", None, t) == [] and st["status"] == "pending"
    for _ in range(2):      # (really down: told after the usual time)
        t += 60
        BM.watch_clock_fix(st, t, 60)
        said = BM.watch_step(m, st, False, "refused", None, t)
    assert len(said) == 1 and "is down" in said[0][0]


def test_a_missing_monitor_is_told_after_a_wrong_clock(monkeypatch, tmp_path):
    """r2-health-monitor-6: noted while the clock was a year ahead, so nothing was said for a year."""
    stamp = tmp_path / "missing.json"
    now = BM.time.time()
    sent = []
    monkeypatch.setattr(BM, "WATCH_MISSING_STAMP", stamp)
    monkeypatch.setattr(BM, "deliver_outbox", lambda *a, **k: None)
    monkeypatch.setattr(BM, "send_notifications", lambda *a, **k: sent.append(a))
    stamp.write_text(BM.json.dumps({"first": now - 10 * 86400, "alerted": now + 365 * 86400}))
    BM.watch_module_missing({}, "the checks")
    assert len(sent) == 1
    stamp.write_text(BM.json.dumps({"first": now + 365 * 86400, "alerted": 0}))
    BM.watch_module_missing({}, "the checks")
    assert BM.json.loads(stamp.read_text())["first"] <= BM.time.time()


@pytest.mark.parametrize("taken,stays", [(10, True), (9, False)])
def test_an_app_update_never_puts_an_older_addon_back(monkeypatch, tmp_path, taken, stays):
    """r2-state-updates-3: the add-on's fix was taken first, and the app update wrote its own older one over it."""
    folder = tmp_path / "modules"
    folder.mkdir()
    f = folder / BM.MODULE_INDEX["sharing"]["file"]
    f.write_bytes(b"# v10, with the fix\n")
    monkeypatch.setattr(BM, "MODULES_DIR", folder)
    monkeypatch.setattr(BM, "ADDON_ACCEPTED", {"sharing": {"version": taken, "sha256": BM._sha256_bytes(f.read_bytes())}})
    monkeypatch.setattr(BM, "fetch_module_bytes", lambda file, sha: (b"# v9\n", ""))
    new = ('MODULE_BASE_VERSIONS: dict[str, int] = {"sharing": 9}\n'
           f'"file": "{f.name}", "sha256": "{BM._sha256_bytes(b"# v9" + bytes([10]))}"')
    BM.update_installed_modules(new, tmp_path / "elsewhere")
    assert (f.read_bytes() == b"# v10, with the fix\n") is stays


def test_folders_deep_on_a_drive_are_found(monkeypatch, tmp_path):
    """r2-shares-3: the drive was walked from the top folder down first, and its own turn then found everything "seen"."""
    drive = tmp_path / "media" / "alex" / "Drive"
    deep = drive / "Backups" / "2026" / "laptop" / "Documents" / "x"
    deep.mkdir(parents=True)
    (deep / BM.CRUMB_NAME).write_text("x")
    monkeypatch.setattr(BM, "crumb_read", lambda d: {"id": "c1"})
    assert list(BM.crumb_scan([str(tmp_path), str(drive)], depth=5)) == ["c1"]


def test_a_shared_folder_may_have_error_in_its_name(monkeypatch):
    """r2-shares-5: testparm's listing repeats the folder's own name."""
    shares = "[logs]\n  path = /srv/error-reports\n  comment = Errors and logs\n  read olny = yes\n"
    monkeypatch.setattr(BM.shutil, "which", lambda n: "/usr/bin/" + n)

    def testparm(warn):
        def run(cmd, timeout=60, warned=None, **k):
            if warned is not None:
                warned += warn
            return 0, shares
        return run
    monkeypatch.setattr(BM, "_run_quiet", testparm(['Processing section "[logs]"', 'Unknown parameter encountered: "my old thing"']))
    assert BM.smb_validate("[global]\n", shares)[0]
    monkeypatch.setattr(BM, "_run_quiet", testparm(['Unknown parameter encountered: "read olny"']))
    assert not BM.smb_validate("[global]\n", shares)[0]


def test_no_rule_for_everyone_is_promised():
    """r2-shares-6"""
    assert "never opened to everyone" in BM.firewall_fields("ufw", "Samba", "TCP 445")[0]["value"]
    assert "left empty" in BM.firewall_review_text("ufw", True, [], "Samba", "TCP 445")


def test_no_plugins_means_no_builtin_addon_either(tmp_path):
    """r2-state-updates-4: --no-plugins, the way in when an add-on goes wrong at start-up, still loaded the app's own add-ons."""
    src = Path(BM.__file__).read_text()
    start = src[src.index("    _ns_also = (tuple("):]
    start = start[:start.index("    if DEMO:")]
    import textwrap
    for args, want in (([], ["sharing"]), (["--no-plugins"], [])):
        seen = []
        exec(textwrap.dedent(start), {"MODULE_INDEX": {}, "DEMO": False, "os": os, "load_state": lambda: {"modules_enabled": ["sharing"]},
                                      "sys": type("S", (), {"argv": ["x", *args], "stderr": None}), "print": print,
                                      "no_plugins_asked": lambda: "--no-plugins" in args,
                                      "load_namespace_modules": lambda st, also: seen.append(st["modules_enabled"]) or []})
        assert seen == [want]


def test_a_full_dvd_is_no_full_disk():
    """r2-alerts-core-5"""
    src = Path(BM.__file__).read_text()
    assert src.count("-x overlay -x efivarfs -x iso9660 -x udf -x erofs") >= 2
    res = subprocess.run("df --output=pcent,target -x iso9660 -x udf -x erofs /", shell=True, capture_output=True, text=True)
    assert res.returncode == 0 and "/" in res.stdout


def test_zfs_errors_are_no_dataset_names(monkeypatch):
    """r2-schedules-6: "The ZFS modules are not loaded" was offered word by word as datasets."""
    async def check(app, pilot):
        said, forms = [], []
        app.state["ssh_hosts"] = [{"host": "nas", "user": "alex", "port": "22", "key_file": "/k"}]
        monkeypatch.setattr(BM, "_run_quiet", lambda cmd, **k: (1, "\nThe ZFS modules are not loaded."))
        monkeypatch.setattr(app, "_result", lambda t, ok, text: said.append((ok, text)))
        monkeypatch.setattr(app, "push_screen", lambda *a, **k: forms.append(a))
        app._rep_new("zfs")
        assert not forms and said and not said[0][0] and "not loaded" in said[0][1]
    _in_app(check)


def test_a_failed_replication_shows_its_output(monkeypatch):
    """r2-schedules-5: the log was the second step, and a failed first step ended the list."""
    async def check(app, pilot):
        steps = []
        monkeypatch.setattr(app, "_prime_sudo", lambda: True)
        monkeypatch.setattr(app, "_run_terminal_steps", lambda s, intro="": steps.extend(s))
        j = {"name": "r", "source": "a", "host": "nas", "target": "b", "fs": "zfs"}
        dict(app._rep_items(j))["▶ Run it now (shows the output)"]()
        assert len(steps) == 1
        cmd = steps[0][1:]
        fake = 'systemctl() { echo "start $*"; return 5; }; journalctl() { echo "log $*"; }; '
        res = subprocess.run([*cmd[:2], fake + cmd[2], *cmd[3:]], capture_output=True, text=True)
        assert res.returncode == 5 and "log -u " in res.stdout
    _in_app(check)


def test_paused_monitors_are_not_down(monkeypatch):
    """r2-health-monitor-11"""
    if "uptime" not in BM.NS_LOADED:
        pytest.skip("uptime add-on not loaded")

    async def check(app, pilot):
        app._switch_to_view("view-uptime")
        await pilot.pause(0.4)
        app.state["monitors"] = [{"id": i, "name": i, "type": "http", "target": "x", "enabled": i != "a"} for i in "abc"]
        monkeypatch.setattr(BM, "load_watch_state", lambda: {"a": {"status": "down"}, "b": {"status": "up"}, "c": {"status": "pending"}})
        app._up_refresh()
        said = str(app.query_one("#up-summary", BM.Label).render())
        assert "down" not in said and "all up" not in said and "1 paused" in said and "1 not sure yet" in said
    _in_app(check)


def test_no_plugins_holds_once_the_app_is_open(monkeypatch):
    """r2-state-updates-4: the app turned them on again itself, a moment after it opened."""
    async def check(app, pilot):
        on = []
        monkeypatch.setattr(app, "_module_activate", lambda mid, quiet=False: on.append(mid))
        monkeypatch.setattr(BM, "module_state", lambda st, d: "enabled")
        app.state["modules_enabled"] = ["sharing"]
        app._modules_startup()
        assert on == ["sharing"]
        monkeypatch.setenv("BM_NO_PLUGINS", "1")
        app._modules_startup()
        assert on == ["sharing"]
    _in_app(check)


@pytest.mark.parametrize("conf,removed", [("[other]\ntype = local\n", True), ("[gd]\ntype = drive\n", False), ("RCLONE_ENCRYPT_V0:\nxxxx\n", False)])
def test_a_half_made_remote_goes_but_never_one_you_had(monkeypatch, tmp_path, conf, removed):
    """r2-tools-doctor-7: "nothing was added", and the half-made remote was offered for jobs."""
    async def check(app, pilot):
        import contextlib
        f = tmp_path / "rclone.conf"
        f.write_text(conf)
        ran = []
        monkeypatch.setattr(BM, "rclone_config_path", lambda: f)
        monkeypatch.setattr(BM, "fh_keep", lambda *a, **k: None)
        monkeypatch.setattr(BM, "rclone_conf_put", lambda *a, **k: (True, ""))
        monkeypatch.setattr(BM, "_run_quiet", lambda cmd, **k: ran.append(cmd) or (0, ""))
        monkeypatch.setattr(BM.subprocess, "run", lambda cmd, **k: subprocess.CompletedProcess(cmd, 1))
        monkeypatch.setattr("builtins.input", lambda *a: "")
        monkeypatch.setattr(app, "suspend", contextlib.nullcontext)
        monkeypatch.setattr(app, "_rclone_after_change", lambda *a, **k: None)
        app.remotes_list = []
        said = []
        monkeypatch.setattr(app, "_result", lambda t, ok, text: said.append(text))
        app._rclone_save("gd", {"Name": "drive", "Options": [{"Name": "client_secret", "Sensitive": True}]}, ["client_secret=x"], False, True, True)
        assert (["rclone", "config", "delete", "gd"] in ran) is removed
        assert ("nothing was added" in said[0]) is removed
    _in_app(check)


# ----- third batch -----
def test_a_computer_just_restarted_is_not_behind():
    """r2-wireguard-remote-10: its nightly backup was fine; it was restarted five minutes ago."""
    now = 1_800_000_000
    u = {"scope": "user", "unit": "restic-backup-a.timer", "kind": "backup", "end": 0, "active": "inactive", "result": "", "status": ""}
    d = {"now": now, "units": [u], "disks": [], "failed": 0, "configured": True}
    said = lambda up: str(BM.fleet_summary({**d, "up": up}))  # noqa: E731
    assert "haven't run" not in said(300) and "haven't run" in said(30 * 3600) and "haven't run" in said(0)


def test_a_bucket_name_may_have_capitals():
    """r2-guide-vms-10: Backblaze takes A-Z and up to 63 characters."""
    src = Path(BM.__file__).read_text()
    pat = src.split('"bucket"].strip()')[0].rsplit('re.fullmatch(r"', 1)[1].split('"', 1)[0]
    import re
    assert re.fullmatch(pat, "Alex-Backups") and re.fullmatch(pat, "a" * 63) and not re.fullmatch(pat, "a" * 64) and not re.fullmatch(pat, "my_bucket")


def test_an_emptied_database_folder_keeps_its_owner_and_mode(tmp_path):
    """r2-guide-vms-8: the new folder was root's, and a database running as a user of its own couldn't write into it."""
    import tempfile
    src = Path(BM.__file__).read_text() if hasattr(BM, "dr_inside_py") else ""
    text = src + "".join(p.read_text() for p in (Path(__file__).parent.parent / "src" / "lib").glob("46_*.py"))
    fn = text[text.index("def empty_in_place(src):"):]
    fn = fn[:fn.index("\ndef ", 5)]
    ns = {"os": os, "DR": str(tmp_path), "tempfile": tempfile, "run": lambda c: (1, "", "x")}
    exec(fn, ns)
    d = tmp_path / "pgdata"
    d.mkdir()
    d.chmod(0o700)
    (d / "PG_VERSION").write_text("16")
    aside = ns["empty_in_place"](str(d))
    assert os.listdir(d) == [] and d.stat().st_mode & 0o777 == 0o700 and (Path(aside) / "PG_VERSION").exists()


def test_a_compose_file_that_includes_others_is_fine():
    """r2-containers-11: "There's no services: section" for a file docker compose takes."""
    from test_review_2026_12_15 import _cc
    cc = _cc()
    bad = lambda t: [p["msg"] for p in cc.lint_compose(t) if p["sev"] == "❌"]  # noqa: E731
    assert not bad("include:\n  - base.yaml\n") and not bad("include:\n  - base.yaml\nservices:\n  web:\n    image: nginx:1\n    depends_on:\n      - db\n")
    assert bad("volumes:\n  x:\n")


def test_copy_again_finds_a_host_with_an_ipv6_address(monkeypatch):
    """r2-ssh-firewall-6"""
    async def check(app, pilot):
        went, said = [], []
        h = {"user": "alex", "host": "fd00::5", "port": "22"}
        monkeypatch.setattr(app, "_scp_hosts", lambda: [h])
        monkeypatch.setattr(app, "_table_row", lambda *a: {"target": "alex@[fd00::5]", "host_label": "x", "dir": "up", "src": "a", "dst": "b"})
        monkeypatch.setattr(app, "_scp_check_and_run", lambda *a: went.append(a))
        monkeypatch.setattr(app, "_result", lambda *a: said.append(a))
        app._handle_scp_button("btn-scp-again")
        assert went and not said
    _in_app(check)


# ----- the computer's own disk is full -----
@pytest.mark.parametrize("left,no_cache", [(1000, True), (900_000, False)])
def test_restic_backs_up_when_this_computers_own_disk_is_full(monkeypatch, tmp_path, left, no_cache):
    """Torture test 2026-12-19: no room for restic's cache, and backups to a drive with plenty of room failed, or hung for ever."""
    import shutil
    if not shutil.which("restic"):
        pytest.skip("restic isn't installed")
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a, **k: (True, ""))
    src, repo, shim, pw = tmp_path / "data", tmp_path / "repo", tmp_path / "bin", tmp_path / "pw"
    src.mkdir()
    shim.mkdir()
    (src / "a.txt").write_text("hello")
    assert BM.ensure_sync_marker(str(src))[0]
    pw.write_text("test-password\n")
    pw.chmod(0o600)
    asked = tmp_path / "asked"
    for name, body in (("df", f'case "$*" in "-Pk -- "*) echo H; echo "x 1 1 {left} 99% /" ;; *) exec {shutil.which("df")} "$@" ;; esac'),
                       ("restic", f'echo "$*" >> {asked}; exec {shutil.which("restic")} "$@"')):
        (shim / name).write_text(f"#!/bin/bash\n{body}\n")
        (shim / name).chmod(0o755)
    job = {"name": f"fulldisk{left}", "source": str(src), "sources": [str(src)], "password_file": str(pw), "repo": str(repo),
           "keep_daily": 7, "keep_weekly": 4, "keep_monthly": 6, "schedule": "daily"}
    ok, msg = BM.generate_restic_backup_files(job, {"restic_jobs": [job], "backup_jobs": [], "backrest_jobs": [], "syncs": []})
    assert ok, msg
    r = subprocess.run(["bash", str(BM.SCRIPTS_DIR / f"restic-backup-fulldisk{left}.sh")], capture_output=True, text=True, timeout=300,
                       env={**os.environ, "PATH": f"{shim}:{os.environ['PATH']}"})
    assert r.returncode == 0, (r.stdout + r.stderr)[-2000:]
    runs = [ln for ln in asked.read_text().splitlines() if " backup " in f" {ln} " and "--files-from-verbatim" in ln]
    assert runs and all(("--no-cache" in ln) is no_cache for ln in runs), runs
    log = "".join(p.read_text(errors="replace") for p in BM.RESTIC_LOGS_DIR.glob(f"fulldisk{left}*.log"))
    assert ("works without its cache" in log) is no_cache, log[-1500:]


@pytest.mark.parametrize("flags,left,want", [([], 1000, True), ([], 900_000, False), (["--cache-dir", "/big"], 1000, False)])
def test_a_backrest_plan_works_without_the_cache_too(flags, left, want):
    job = {"name": "p", "plan_id": "p", "schedule": "daily", "paths": ["/data"], "uri": "/mnt/b", "host": "h", "tags": ["plan:p"],
           "repo_flags": flags}
    s = BM.br_script(job)
    fn = s[s.index("bm_sftp_ka() {"):]
    fn = fn[:fn.index("\n:   # (rclone configs")]
    r = subprocess.run(["bash", "-c", f'df() {{ echo H; echo "x 1 1 {left} 99% /"; }}\n{fn}\nuse_dest 0; echo "FLAGS ${{FLAGS[*]}}"'],
                       capture_output=True, text=True)
    assert ("--no-cache" in r.stdout) is want, r.stdout + r.stderr


@pytest.mark.parametrize("name,does,stopped", [
    ("restic", "s.read(3)", True),                                  # (waits for itself, wakes for its progress line)
    ("restic", "s.read(3); o.write(b'x' * 60000)", False),          # (a slow upload: all read before, still sending)
    ("restic", "s.read(30000)", False),                             # (slow, but reading)
    ("borg", "s.read(3)", False),                                   # (another tool: told about, never stopped)
])
def test_a_restic_that_waits_for_itself_is_stopped(tmp_path, name, does, stopped):
    """Torture test 2026-12-19: the disk filled up in the middle of a backup and restic 0.18.1 hung for ever. Its progress line kept
    it from looking stuck, so the job never ended and no later run could start."""
    import shutil
    import sys
    tool = tmp_path / name      # (its own name in the process list: python, copied under the tool's name)
    shutil.copy(Path(sys.executable).resolve(), tool)
    ended = tmp_path / "ended"
    (tmp_path / "t.py").write_text(
        "import signal, sys, time\n"
        f"def bye(*a):\n    open({str(ended)!r}, 'w').write('INT')\n    sys.exit(130)\n"
        "signal.signal(signal.SIGINT, bye)\n"
        "s = open('/dev/zero', 'rb', buffering=0); o = open('/dev/null', 'wb', buffering=0)\n"
        f"for _ in range(28):\n    {does}\n    time.sleep(0.5)\n")
    sc = tmp_path / "job.sh"
    sc.write_text(f'log() {{ echo "LOG $*" >> {tmp_path}/log; }}\nnotify_discord() {{ echo "ALERT $1" >> {tmp_path}/log; }}\n{BM.WATCHDOG_BASH}\n'
                  f'bm_watchdog log\n{tool} {tmp_path}/t.py\necho "END $?"\n')
    r = subprocess.run(["bash", str(sc)], capture_output=True, text=True, timeout=120,
                       env={**os.environ, "BM_WATCHDOG_TICK": "1", "BM_WATCHDOG_SECS": "5", "PYTHONHOME": sys.base_prefix})
    log = (tmp_path / "log").read_text() if (tmp_path / "log").exists() else ""
    assert ended.exists() is stopped, (r.stdout, r.stderr, log)
    assert ("END 130" if stopped else "END 0") in r.stdout, (r.stdout, r.stderr, log)
    assert ("ALERT ⚠️ A stuck backup was stopped" in log) is stopped, log
