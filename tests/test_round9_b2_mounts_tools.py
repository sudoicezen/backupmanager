"""Round 2, batch 2: mounts (whose unit is it), names that start alike, remotes and restic's own addresses, tools, snapshots."""
import asyncio
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from conftest import load_bm
from test_round8_containers_plugins_monitor import page  # noqa: F401 — (a fixture)

BM = load_bm()
HAND = """[Unit]
Description=My drive
After=network-online.target

[Service]
Type=simple
User=media
Environment=TZ=UTC
ExecStart=/usr/bin/rclone --log-file "%h/my logs/b.log" mount --read-only --allow-other --uid 1000 \\
  --cache-dir=/mnt/cache gdrive: %h/b --vfs-cache-mode writes -v --multi-thread-streams 4 --daemon
[Install]
WantedBy=default.target
"""


@pytest.fixture
def units(tmp_path, monkeypatch):
    d = tmp_path / "units"
    d.mkdir()
    calls = []
    monkeypatch.setattr(BM, "SYSTEMD_USER_DIR", d)
    monkeypatch.setattr(BM, "SYSTEMD_SYSTEM_DIR", tmp_path / "system")
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a: calls.append(a) or (True, ""))
    monkeypatch.setattr(BM, "save_state", lambda st: None)
    return d, calls


def words(unit: Path) -> list[str]:
    return BM._unit_rclone_cmd(unit)[1]


# ---------------------------------------------------------------- whose unit is it
CHANGES = {
    "rename": lambda st: BM.rename_remote_everywhere(st, "gdrive", "new", True),
    "move": lambda st: BM.move_path_everywhere(st, str(BM.HOME / "b"), "/mnt/new", True),
    "rewrite": lambda st: BM.rewrite_all_job_files(st, False),
    "names": lambda st: BM.fix_mount_unit_names(st),
}


@pytest.mark.parametrize("change", CHANGES)
@pytest.mark.parametrize("name", ["b.service", "rclone-mount-b.service", "rclone-mount-b:.service"])
def test_a_unit_made_by_hand_is_never_replaced(units, change, name):
    d, calls = units
    f = d / name
    f.write_text(HAND)
    m = BM.parse_mount_unit_file(f)
    st = {"mounts": [m]}
    was = json.loads(json.dumps(m))
    said = "\n".join(CHANGES[change](st))
    assert [x.name for x in d.iterdir() if "mount" in x.name or x.name == name] == [name] and f.read_text() == HAND
    assert st["mounts"] == [was] and not any("restart" in c or "disable" in c for c in calls)
    if change in ("rename", "move"):
        assert "⚠️" in said and str(f) in said and "✅" not in said


def test_a_system_mount_is_named_when_its_remote_is_renamed(units, tmp_path):
    f = tmp_path / "system" / "b.service"
    f.parent.mkdir()
    f.write_text(HAND)
    st = {"mounts": [BM.parse_mount_unit_file(f, "system")]}
    said = BM.rename_remote_everywhere(st, "gdrive", "new", True)
    assert len(said) == 1 and said[0].startswith("⚠️") and str(f) in said[0] and not list(units[0].iterdir()) and not units[1]


def test_our_unit_follows_and_keeps_a_flag_added_by_hand(units):
    d, calls = units
    m = {"name": "g", "remote": "gdrive:x", "mount_point": "/mnt/g"}
    f = BM.generate_mount_service(dict(m))
    f.write_text(f.read_text().replace("--transfers 8", "--transfers 8 --read-only --cache-dir /mnt/g2"))
    for st in ({"mounts": [dict(m)]}, {"mounts": [{**m, "extra_args": []}]}):      # (settings from before, and from the last look)
        said = BM.rename_remote_everywhere(st, "gdrive", "new", True)
        assert said[0].startswith("✅") and st["mounts"][0]["remote"] == "new:x" and ("restart", f.name) in calls
        assert "--read-only" in words(f) and "--cache-dir=/mnt/g2" in words(f) and "new:x" in words(f)
        BM.move_path_everywhere(st, "/mnt/g", "/mnt/h", True)
        assert "/mnt/h" in words(f) and "--cache-dir=/mnt/g2" in words(f) and "--read-only" in words(f)
        BM.rewrite_all_job_files(st, False)
        assert "--read-only" in words(f)
        m, f = {**m}, BM.generate_mount_service({**m, "extra_args": ["--read-only", "--cache-dir=/mnt/g2"]})


def test_a_mount_that_doesnt_restart_is_said(units, monkeypatch):
    BM.generate_mount_service({"name": "g", "remote": "gdrive:", "mount_point": "/mnt/g"})
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a: (a[0] != "restart", "no such remote"))
    st = {"mounts": [{"name": "g", "remote": "gdrive:", "mount_point": "/mnt/g"}]}
    assert BM.rename_remote_everywhere(st, "gdrive", "new", True)[0].startswith("❌")


# ---------------------------------------------------------------- no flag lost unsaid
def test_every_flag_of_a_unit_is_kept_or_named(units):
    f = units[0] / "b.service"
    f.write_text(HAND)
    m = BM.parse_mount_unit_file(f)
    assert m["remote"] == "gdrive:" and m["mount_point"] == str(BM.HOME / "b") and m["vfs_cache_mode"] == "writes"
    new = BM.generate_mount_service({**m, "name": "c"})
    w = words(new)
    for x in ("--read-only", "--allow-other", "--uid=1000", "--cache-dir=/mnt/cache", "--log-file=%h/my logs/b.log", "-v",
              "--multi-thread-streams=4"):
        assert w.count(x) == 1, x
    assert "--daemon" not in w and w.count("--multi-thread-streams") == 0      # (the last one would win)
    left = BM.mount_unit_left_out(m)
    assert left == ["--daemon", "User=media", "Environment=TZ=UTC"]
    back = BM.parse_mount_unit_file(new)
    assert {k: back[k] for k in ("remote", "mount_point", "extra_args")} == {k: m[k] for k in ("remote", "mount_point", "extra_args")}
    if shutil.which("systemd-analyze"):
        r = subprocess.run(["systemd-analyze", "verify", "--user", str(new)], capture_output=True, text=True)
        assert "nknown" not in r.stderr and "nvalid" not in r.stderr, r.stderr


@pytest.mark.parametrize("cmd,extra", [
    ("rclone mount --drive-acknowledge-abuse gdrive: /mnt/x", ["--drive-acknowledge-abuse"]),
    ("rclone mount gdrive: /mnt/x --rc-addr localhost:5572 --rc", ["--rc-addr=localhost:5572", "--rc"]),
    ("rclone mount --rc-addr localhost:5572 gdrive: /mnt/x", ["--rc-addr=localhost:5572"]),
    ("rclone mount gdrive: --some-new-switch /mnt/x", ["--some-new-switch"]),
    ("rclone mount -o allow_other gdrive: /mnt/x", ["-oallow_other"]),
    ("rclone mount --umask 022 gdrive: /mnt/x --fast-list --poll-interval 15s", ["--umask=022"]),
])
def test_flags_are_told_from_the_remote_and_the_folder(units, cmd, extra):
    f = units[0] / "x.service"
    f.write_text(f"[Service]\nExecStart=/usr/bin/{cmd}\n")
    m = BM.parse_mount_unit_file(f)
    assert (m["remote"], m["mount_point"], m["extra_args"]) == ("gdrive:", "/mnt/x", extra)


def test_our_own_unit_has_nothing_extra(units):
    f = BM.generate_mount_service({"name": "g", "remote": "gdrive:", "mount_point": "/mnt/g"})
    first = f.read_text()
    m = BM.parse_mount_unit_file(f)
    assert m["extra_args"] == [] and BM.mount_unit_left_out(m) == []
    BM.generate_mount_service(m)
    assert f.read_text() == first


def test_a_password_in_a_flag_stays_out_of_a_backup_without_passwords():
    st = {"mounts": [{"name": "g", "extra_args": ["--rc-pass=hunter2", "--read-only", "--password-command=cat /p"]}]}
    out = BM.state_without_secrets(json.dumps(st).encode())
    assert b"hunter2" not in out and json.loads(out)["mounts"][0]["extra_args"] == ["--read-only", "--password-command=cat /p"]


@pytest.mark.parametrize("name", ["b.service", "rclone-mount-b.service"])
def test_editing_your_own_unit_says_what_goes_and_keeps_a_copy(units, monkeypatch, name):
    d, _calls = units
    (d / name).write_text(HAND)
    (d / f"{name}.bak-backupmanager").write_text("an older one")
    monkeypatch.setattr(BM, "get_rclone_remotes_detailed", lambda *a, **k: [{"name": "gdrive:", "type": "drive"}])

    async def go():
        app = BM.BackupManagerApp()
        async with app.run_test(size=(140, 45)) as pilot:
            await pilot.pause(0.3)
            monkeypatch.setattr(app, "_verify_unit_started", lambda *a: None)
            monkeypatch.setattr(app, "refresh_all", lambda: None)
            m = BM.parse_mount_unit_file(d / name)
            app.state["mounts"] = [m]
            got = []
            box = BM.MountEditorModal(m, remotes=[{"name": "gdrive:", "type": "drive"}])
            app.push_screen(box, got.append)
            await pilot.pause(0.3)
            assert "--read-only" in str(box.query_one("#m-own-flags").render())
            assert "User=media" in str(box.query_one("#m-not-ours").render())
            box.query_one("#save").press()
            await pilot.pause(0.3)
            app._save_mount_entry(got[0])
            assert len(app.state["mounts"]) == 1
    asyncio.run(go())
    assert "--read-only" in words(d / "rclone-mount-b.service") and "--allow-other" in words(d / "rclone-mount-b.service")
    assert (d / f"{name}.bak-backupmanager-2").read_text() == HAND and (d / f"{name}.bak-backupmanager").read_text() == "an older one"
    assert name == "rclone-mount-b.service" or not (d / name).exists()


def test_uninstalling_leaves_your_own_units(units):
    d, _c = units
    (d / "rclone-mount-mine.service").write_text(HAND)
    ours = BM.generate_mount_service({"name": "g", "remote": "gdrive:", "mount_point": "/mnt/g"})
    st = {"mounts": [BM.parse_mount_unit_file(d / "rclone-mount-mine.service"), BM.parse_mount_unit_file(ours)]}
    BM.gen_seed(st)
    plan = BM.uninstall_plan(st)
    named = [x for v in plan.values() if isinstance(v, list) for x in v if "rclone-mount-mine" in str(x)]
    assert "rclone-mount-g.service" in plan["user_units"] and "rclone-mount-mine.service" not in plan["user_units"]
    assert len(named) == 1 and "Your own mount unit" in named[0]


# ---------------------------------------------------------------- names that start alike
OLD, NEW, NEXT = "/media/alex/Backup", "/media/alex/Backup1", "/media/alex/Backup 2"


def all_kinds(p: str) -> dict:
    """One of every kind of entry that names a folder: new and old shapes."""
    keep = {"keep_daily": 1, "keep_weekly": 1, "keep_monthly": 1, "schedule": "daily", "password_file": "/p"}
    return {
        "mounts": [],
        "syncs": [{"id": "s", "source": f"{p}/photos", "dest": f"/srv/a,{p}/b", "dests": ["/srv/a", f"{p}/b"]},
                  {"id": "old", "source": "/srv/x", "dest": f"nas:{p},{p}"}],
        "restic_jobs": [{"name": "r", "source": p, "sources": [p, f"{p}/x"], "repo": f"local:{p}/repo",
                         "excludes": f"{p}/cache\n*.tmp\n", "extra_repos": [{"repo": f"{p}/two"}], **keep}],
        "backup_jobs": [{"name": e, "engine": e, "source": p, "repo": f"{p}/{e}", "excludes": f"*.o, {p}/c", **keep} for e in ("borg", "tar")],
        "backrest_jobs": [{"name": "native", "plan_id": "native", "uri": f"{p}/r", "paths": [f"{p}/d"], "repo_flags": ["--limit-upload=5"]},
                          {"name": "imported", "uri": "/r", "paths": ["/userdata"], "maps": [{"from": "/userdata", "to": p}]}],
        "snapshot_jobs": [{"name": "n", "fs": "btrfs", "target": p, "dest_dir": f"{p}/.snapshots"}],
        "pbs_jobs": [{"name": "pbs", "sources": [p]}],
        "cfgbak_jobs": [{"name": "c", "dests": [{"source": "", "folder": p}]}],
        "smb_shares": [{"name": "t", "path": p}],
        "compose_stacks": {"docker": {"web": {"dir": f"{p}/web", "files": f"{p}/web/a.yml,{p}/web/b.yml"}}},
    }


@pytest.fixture
def quiet_writers(monkeypatch):
    for fn in ("apply_sync_job", "generate_restic_backup_files", "generate_engine_backup_files", "install_br_job", "generate_snapshot_job",
               "install_pbs_job"):
        monkeypatch.setattr(BM, fn, lambda *a, **k: (True, "ok"))
    monkeypatch.setattr(BM, "save_state", lambda st: None)


def test_a_drive_whose_name_goes_on_after_a_space_is_another_one(quiet_writers):
    st = all_kinds(NEXT)
    assert BM.path_users(st, OLD) == []
    assert BM.move_path_everywhere(st, OLD, NEW, True) == [] and st == all_kinds(NEXT)
    st = all_kinds(OLD)
    used = BM.path_users(st, OLD)
    assert len(used) == 12, used
    said = BM.move_path_everywhere(st, OLD, NEW, True)
    want = all_kinds(NEW)
    want["smb_shares"] = st["smb_shares"]      # (named only)
    want["syncs"][1]["dest"] = f"nas:{OLD},{NEW}"      # (the folder on the NAS is another one)
    assert st == want and any("SMB share" in x for x in said)
    st = all_kinds(NEXT)      # (the one with the space itself moves whole)
    BM.move_path_everywhere(st, NEXT, NEW, True)
    assert st["syncs"][0]["source"] == f"{NEW}/photos"


def test_commands_follow_a_moved_folder_but_not_into_the_one_beside_it(quiet_writers):
    cmd = f'/usr/bin/cp {OLD}/a "{NEXT}/b"; ls {OLD} {OLD}2'
    st = {"restic_jobs": [{"name": "r", "source": NEXT, "repo": "/r", "backup_flags": f"--files-from {OLD}/l",
                           "pre_steps": [{"type": "command", "command": cmd}]}]}
    BM.move_path_everywhere(st, OLD, NEW, True)
    j = st["restic_jobs"][0]
    assert j["pre_steps"][0]["command"] == f'/usr/bin/cp {NEW}/a "{NEXT}/b"; ls {NEW} {OLD}2'
    assert j["backup_flags"] == f"--files-from {NEW}/l" and j["source"] == NEXT


# ---------------------------------------------------------------- which remote an address is on
OWN = ("b2", "s3", "azure", "gs", "swift", "rest", "sftp", "nas")


@pytest.mark.parametrize("name", OWN)
def test_an_engines_own_address_is_never_an_rclone_remote(name, quiet_writers):
    def state(n, pre="rclone:"):
        return {"restic_jobs": [{"name": "own", "repo": f"{name}:bucket:docs", "source": "/s"},
                                {"name": "rc", "repo": "/r", "source": "/s", "extra_repos": [{"repo": f"{pre}{n}:x"}]}],
                "backup_jobs": [{"name": "b", "engine": "borg", "repo": f"{name}:/srv/borg", "source": "/s"},
                                {"name": "k", "engine": "kopia", "repo": f"{pre}{n}:k", "source": "/s"},
                                {"name": "t", "engine": "tar", "repo": f"{n}:t", "source": "/s"}],
                "backrest_jobs": [{"name": "own", "uri": f"{name}:bucket"}, {"name": "imp", "uri": f"{pre}{n}:y"}],
                "syncs": [{"id": "s", "source": f"/data/{name}:x", "dest": f"/a,{n}:y"}],
                "mounts": []}
    st = state(name)
    deps = BM.find_remote_dependents(st, name + ":")
    assert [j["name"] for j in deps["restic"]] == ["rc"] and [j["name"] for j in deps["backups"]] == ["k", "t"]
    assert [j["name"] for j in deps["backrest"]] == ["imp"] and len(deps["syncs"]) == 1

    class App:
        remotes_list = [{"name": name + ":"}]
    App.state = st
    assert BM.BackupManagerApp._remote_users(App(), name) == ["sync s", "restic rc", "kopia k", "tar t", "Backrest imp"]
    BM.rename_remote_everywhere(st, name, "cloud", True)
    assert st == state("cloud")


def test_renaming_follows_commands_and_connection_settings():
    j = {"name": "r", "repo": "rclone:nas:x", "pre_steps": [{"type": "command", "command": "/usr/bin/rclone copy /a nas:b"}]}
    up = BM.job_with_remote("restic", j, "nas", "new")
    assert up["repo"] == "rclone:new:x" and up["pre_steps"][0]["command"] == "/usr/bin/rclone copy /a new:b"
    m = {"name": "m", "remote": "nas,shared_with_me:x", "mount_point": "/m"}
    assert BM.job_with_remote("mount", m, "nas", "new")["remote"] == "new,shared_with_me:x"
    assert BM.find_remote_dependents({"mounts": [m]}, "nas:")["mounts"] == [m]


# ---------------------------------------------------------------- deleting a remote with its jobs
class FakeApp:
    log_streaming = False

    def __init__(self, st, sudo=True):
        self.state, self.sudo, self.told = st, sudo, []

    def _prime_sudo(self):
        return self.sudo

    def refresh_all(self):
        pass

    def set_status(self, t):
        self.told.append(t)
    _regenerate_job = BM.BackupManagerApp._regenerate_job


@pytest.fixture
def rclone_runs(monkeypatch):
    ran = []
    real = BM.subprocess.run
    monkeypatch.setattr(BM.subprocess, "run", lambda c, *x, **k: ran.append(c) or subprocess.CompletedProcess(c, 0, "", "")
                        if c[0] == "rclone" else real(c, *x, **k))
    monkeypatch.setattr(BM, "fh_keep", lambda *x: None)
    monkeypatch.setattr(BM, "save_state", lambda st: None)
    return ran


def test_nothing_is_deleted_when_root_runs_a_sync_and_sudo_is_refused(rclone_runs):
    st = {"syncs": [{"id": "s", "source": "/a", "dest": "/srv/b,gd:x", "trigger": "cron-root"}]}
    a = FakeApp(json.loads(json.dumps(st)), sudo=False)
    BM.BackupManagerApp._delete_remote_and_cascade(a, "gd:", True)
    assert a.state == st and not rclone_runs and "Nothing was deleted" in a.told[-1]


@pytest.mark.parametrize("why,kept", [("couldn't be written", True), ("Saved script, but timer enable failed: x", False)])
@pytest.mark.parametrize("key,job", [("restic_jobs", {"name": "j", "repo": "/r", "extra_repos": [{"repo": "rclone:gd:x"}]}),
                                     ("backup_jobs", {"name": "j", "engine": "tar", "repo": "/r", "extra_repos": [{"repo": "gd:x"}]})])
def test_a_job_whose_script_still_names_the_remote_is_named(rclone_runs, monkeypatch, why, kept, key, job):
    for fn in ("generate_restic_backup_files", "generate_engine_backup_files"):
        monkeypatch.setattr(BM, fn, lambda *a: (False, why))
    a = FakeApp({key: [json.loads(json.dumps(job))]})
    BM.BackupManagerApp._delete_remote_and_cascade(a, "gd:", True)
    assert (a.state[key] == [job]) is kept and ("Still set to copy" in a.told[-1]) is kept


@pytest.mark.parametrize("kind", ["restic", "tar", "backrest"])
def test_saved_limits_say_when_the_script_wasnt_written(monkeypatch, kind):
    for fn in ("generate_restic_backup_files", "generate_engine_backup_files", "install_br_job"):
        monkeypatch.setattr(BM, fn, lambda *a: (False, "disk full"))
    monkeypatch.setattr(BM, "install_limits", lambda *a: (True, "Saved."))
    monkeypatch.setattr(BM, "save_state", lambda st: None)
    a = FakeApp({})
    a.push_screen = lambda form, cb: cb({"up": "1", "down": "0", "low": True, "window": "", "battery": False, "metered": False})
    BM.BackupManagerApp._limits_dialog(a, kind, {"name": "j", "engine": kind})
    assert a.told[-1].startswith("❌") and "disk full" in a.told[-1]


# ---------------------------------------------------------------- tool updates
@pytest.fixture
def tools(tmp_path, monkeypatch):
    real, snap = os.path.realpath, tmp_path / "snap" / "rclone"
    local, pkg = tmp_path / "local" / "rclone", tmp_path / "pkg" / "rclone"
    for f in (snap, local, pkg):
        f.parent.mkdir()
        f.write_text(f.parent.name)
    monkeypatch.setattr(BM.os.path, "realpath", lambda p, **k: "/usr/bin/snap" if str(p) == str(snap) else real(p, **k))
    same = os.path.samefile
    monkeypatch.setattr(BM.os.path, "samefile", lambda a, b: same(pkg if str(a) == "/usr/bin/rclone" else a, b))
    owned = {str(pkg): "rclone", "/usr/bin/rclone": "rclone", "/usr/bin/snap": "snapd"}
    monkeypatch.setattr(BM, "_run_quiet", lambda c, **k: (0, f"{owned[c[2]]}: {c[2]}") if c[:2] == ["dpkg", "-S"] and c[2] in owned else (1, ""))
    monkeypatch.setattr(BM, "detect_package_manager", lambda: ("apt", []))
    monkeypatch.setattr(BM, "TOOL_UPDATE_IDS", ["rclone"])
    monkeypatch.setattr(BM, "query_installed_and_candidates", lambda p, pm: {x: {"installed": "1.60.1", "candidate": "1.60.2"} for x in p})
    monkeypatch.setattr(BM, "upstream_latest", lambda *a: "1.76.0")
    return {"snap": snap, "local": local, "pkg": pkg}


@pytest.mark.parametrize("which,running,kind,severity", [("snap", "1.64.0", "snap", 2), ("snap", "1.76.0", "snap", 0),
                                                         ("local", "1.76.0", "manual", 0), ("local", "1.60.0", "manual", 2),
                                                         ("pkg", "1.60.1", "pkg", 2)])
def test_a_tool_is_judged_by_the_program_that_runs(tools, monkeypatch, which, running, kind, severity):
    monkeypatch.setattr(BM, "_binary_path", lambda t: str(tools[which]))
    monkeypatch.setattr(BM, "tool_running_version", lambda t: running)
    row = BM.tool_update_report({})["rows"][0]
    assert (row["kind"], row["installed"], row["severity"]) == (kind, "1.60.1" if kind == "pkg" else running, severity)
    assert row["pkg"] == ("rclone" if kind == "pkg" else "") and (kind != "snap" or row["update"] is None)


# ---------------------------------------------------------------- sending a snapshot
needs_send = pytest.mark.skipif(not (shutil.which("zstd") and shutil.which("bash")), reason="zstd")


@needs_send
@pytest.mark.parametrize("remote", [False, True])
def test_a_send_that_fails_leaves_nothing_that_looks_whole(tmp_path, remote):
    if remote and not shutil.which("rclone"):
        pytest.skip("rclone")
    f = tmp_path / "my data.zst"
    env = {**os.environ, "RCLONE_CONFIG": str(tmp_path / "none.conf"), "RCLONE_CONFIG_NAS_TYPE": "local"}
    dest = f"nas:{f}" if remote else str(f)

    def send(sender):
        return subprocess.run(["bash", "-c", BM.snap_send_script(sender, dest)], env=env, capture_output=True, text=True)
    f.write_text("last month's")
    r = send("(echo half; exit 1)")
    assert r.returncode == 1 and f.read_text() == "last month's" and [x.name for x in tmp_path.iterdir()] == [f.name], r.stderr
    f.unlink()
    r = send("echo whole")
    assert r.returncode == 0 and [x.name for x in tmp_path.iterdir()] == [f.name], r.stderr
    assert subprocess.run(["zstd", "-dc", str(f)], capture_output=True, text=True).stdout == "whole\n"


def test_is_the_remote_name_taken(monkeypatch, tmp_path):
    if not shutil.which("rclone"):
        pytest.skip("rclone")
    monkeypatch.setenv("RCLONE_CONFIG", str(tmp_path / "none.conf"))
    monkeypatch.setenv("RCLONE_CONFIG_NAS_TYPE", "local")
    (tmp_path / "a.zst").write_text("x")
    assert BM.remote_file_there(f"nas:{tmp_path}/a.zst") == (True, "")
    assert BM.remote_file_there(f"nas:{tmp_path}/b.zst") == (False, "") == BM.remote_file_there(f"nas:{tmp_path}/no/b.zst")
    assert BM.remote_file_there("nope:a.zst")[0] is None


@pytest.mark.parametrize("there,sent", [(True, 0), (None, 0), (False, 1)])
def test_a_snapshot_never_goes_over_a_file_on_a_remote(monkeypatch, there, sent):
    import contextlib
    monkeypatch.setattr(BM, "remote_file_there", lambda d: (there, "no answer"))
    monkeypatch.setattr(BM, "zfs_is_encrypted", lambda d: False)
    monkeypatch.setattr(BM, "press_enter", lambda *a: None)
    ran, said = [], []
    monkeypatch.setattr(BM.subprocess, "run", lambda c, *a, **k: ran.append(c) or subprocess.CompletedProcess(c, 0))
    a = FakeApp({})
    a._zsnap_selected = lambda: {"name": "tank/d@s"}
    a.require_dep_ids = lambda *x: True
    a._in_background = lambda fn, then, status="": then(fn())
    a._result = lambda t, ok, text="": said.append(ok)
    a.suspend = contextlib.nullcontext
    a.push_screen = lambda form, cb: cb({"dest": "nas:data.zfs.zst"})
    BM.BackupManagerApp._snap_send(a, "zfs")
    assert len(ran) == sent and len(said) == 1 - sent


# ---------------------------------------------------------------- a command that hangs is an answer
def test_a_tool_that_hangs_never_ends_the_app(monkeypatch, tmp_path):
    def hang(c, *a, **k):
        raise subprocess.TimeoutExpired(c, 1)
    monkeypatch.setattr(BM.shutil, "which", lambda t, *a, **k: "/usr/bin/" + t)
    monkeypatch.setattr(BM.subprocess, "run", hang)
    monkeypatch.setattr(BM, "_ctx_env", lambda ctx: {})
    got = BM.scan_clonezilla_location("nas:images")
    assert got[0] == [] and "5 minutes" in got[1]
    for kind in ("borg", "kopia"):
        rows, err = BM.dr_walk({"kind": kind}, {"id": "x", "root": "x"})
        assert rows == [] and err


def test_a_remote_that_says_nothing_and_an_unreadable_image(monkeypatch, tmp_path):
    monkeypatch.setattr(BM.shutil, "which", lambda t, *a, **k: "/usr/bin/" + t)
    monkeypatch.setattr(BM.subprocess, "run", lambda c, *a, **k: subprocess.CompletedProcess(c, 1, "", "  \n"))
    assert BM.scan_clonezilla_location("nas:images") == ([], "listing failed")
    (tmp_path / "img" / "disk").mkdir(parents=True)      # (reading it fails, for root too)
    (tmp_path / "img" / "clonezilla-img").write_text("")
    rows, err = BM.scan_clonezilla_location(str(tmp_path))
    assert [x["name"] for x in rows] == ["img"] and "couldn't be read" in rows[0]["detail"] and not err


def test_a_test_mount_that_wont_go_is_said(monkeypatch):
    monkeypatch.setattr(BM.subprocess, "run", lambda c, *a, **k: subprocess.CompletedProcess(c, 0, "", ""))
    monkeypatch.setattr(BM, "_run_quiet", lambda c, **k: (127 if "umount" in c else 0, ""))
    ok, msg = BM.test_mount("//nas/x", "cifs", "ro")
    assert ok and "sudo umount -l" in msg


# ---------------------------------------------------------------- finding a file in Btrfs snapshots
@pytest.fixture
def btrfs(tmp_path, monkeypatch):
    mp = tmp_path / "disk"
    mp.mkdir()
    mounts = tmp_path / "mounts"
    mounts.write_text(f"/dev/a {mp} btrfs rw 0 0\n")
    monkeypatch.setattr(BM, "Path", lambda p="", *x: mounts if p == "/proc/mounts" else Path(p, *x))
    monkeypatch.setattr(BM.shutil, "which", lambda t, *x, **k: None)

    def snap(folder, name, file):
        f = mp / folder / name / file
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("x")
    return mp, snap


def test_every_schedules_snapshots_are_searched_newest_first(btrfs, tmp_path):
    mp, snap = btrfs
    for i in range(40):
        snap(".snapshots", f"auto-docs-2026-01-{i % 28 + 1:02d}_{i:02d}0000"[:40], "taxes.pdf")
        snap(".snapshots", f"auto-photos-2026-02-{i % 28 + 1:02d}_{i:02d}0000"[:40], "a.jpg")
    snap(".backupmanager-snapshots", "auto-x-2026-03-01_120000", "taxes.pdf")
    other = tmp_path / "own place"
    (other / "auto-y-2026-04-01_120000").mkdir(parents=True)
    (other / "auto-y-2026-04-01_120000" / "taxes.pdf").write_text("x")
    for n, day in (("999", "2026-05-01"), ("1000", "2026-05-02")):      # (snapper's)
        snap(".snapshots", f"{n}/snapshot", "taxes.pdf")
        (mp / ".snapshots" / n / "info.xml").write_text(f"<snapshot><date>{day} 10:00:00</date></snapshot>")
    unread = []
    found = BM.search_fs_snapshots("taxes", unread=unread, jobs=[{"fs": "btrfs", "target": str(mp), "dest_dir": str(other)},
                                                                 {"fs": "zfs", "target": "tank"}])
    assert len(found) == 44 and unread == []
    assert [m["snap"]["short_id"] for m in found[:4]] == ["Btrfs 1000", "Btrfs 999", "Btrfs auto-y-2026-04-01_120000",
                                                          "Btrfs auto-x-2026-03-01_120000"]
    assert {m["path"] for m in found} == {str(mp / "taxes.pdf")}


def test_a_search_that_stops_early_says_so(btrfs):
    _mp, snap = btrfs
    for d in "12":
        snap(".snapshots", f"auto-a-2026-01-0{d}_120000", "taxes.pdf")
    unread = []
    assert BM.search_fs_snapshots("taxes", deadline=time.time() - 1, unread=unread) == [] and "2 of 2" in unread[0]
    unread = []
    assert len(BM.search_fs_snapshots("taxes", limit=1, unread=unread)) == 1 and "stopped at 1" in unread[0]


def test_the_doctor_leaves_your_own_unit_alone(units):
    d, _c = units
    for name, text in (("b.service", HAND), ("rclone-mount-g.service", None)):
        f = d / name
        if text:
            f.write_text(text)
        else:
            BM.generate_mount_service({"name": "g", "remote": "gdrive:", "mount_point": "/mnt/g"})
            f.write_text(f.read_text().replace("--transfers 8", "--transfers 8 --read-only"))
        m, said = BM.parse_mount_unit_file(f), []
        a = FakeApp({"mounts": [m]})
        a._result = lambda t, ok, text="", said=said: said.append((ok, text))
        a._doctor_refresh_safe = lambda *x: None
        a._doctor_run = lambda *x: None
        BM.BackupManagerApp._doctor_fix(a, "mount", m, "regen")
        if text:
            assert f.read_text() == HAND and not (d / "rclone-mount-b.service").exists() and not any(ok for ok, _t in said)
            assert any(str(f) in t for _ok, t in said) or any(str(f) in t for t in a.told)
        else:
            assert "--read-only" in words(f)


def test_a_tarball_has_its_name_only_when_its_whole(page, tmp_path):      # noqa: F811
    (tmp_path / "f").write_text("x")
    b = tmp_path / "bin"
    b.mkdir()
    (b / "tar").write_text(f'#!/bin/bash\nls -A {tmp_path}/out > {tmp_path}/seen\nfor a; do [[ "$p" == -cpf ]] && {{ echo part > "$a"; '
                           f'ls -A {tmp_path}/out > {tmp_path}/seen; }}; p="$a"; done\nexit "$TAR_RC"\n')
    (b / "tar").chmod(0o755)
    page._tar_launch("all", [str(tmp_path / "f")], BM.LOCAL_SOURCE, str(tmp_path / "out"), "", False)
    _t, cmd, env = page.app.ran[-1]
    for rc in ("2", "0"):
        r = subprocess.run(cmd, capture_output=True, text=True, env={**env, "PATH": f"{b}:{env['PATH']}", "TAR_RC": rc})
        left = os.listdir(tmp_path / "out")
        assert (tmp_path / "seen").read_text().strip().endswith(".partial") and r.returncode == int(rc), r.stderr
        assert left == [] if rc == "2" else len(left) == 1 and ".partial" not in left[0] and left[0] in r.stdout


# ---------------------------------------------------------------- the second look at this batch
def test_a_program_of_another_name_isnt_the_remote(units):
    f = units[0] / "x.service"
    for program in ("/opt/rclone-beta", "/usr/bin/env -i /opt/rclone-v1.70", "-/usr/bin/rclone"):
        f.write_text(f"[Service]\nExecStart={program} mount --read-only gdrive: /mnt/x\n")
        m = BM.parse_mount_unit_file(f)
        assert (m["remote"], m["mount_point"], m["extra_args"]) == ("gdrive:", "/mnt/x", ["--read-only"]), program


def test_the_command_of_a_wake_step_follows_a_moved_folder(quiet_writers):
    st = {"restic_jobs": [{"name": "r", "source": NEXT, "repo": "/r", "pre_steps": [
        {"type": "wake", "mac": "x", "sleep_after": f"/usr/bin/cp {OLD}/a '{NEXT}/b'; {OLD}/off.sh {OLD}/c"}]}]}
    assert BM.path_users(st, OLD) == ["Restic job r"]
    BM.move_path_everywhere(st, OLD, NEW, True)
    assert st["restic_jobs"][0]["pre_steps"][0]["sleep_after"] == f"/usr/bin/cp {NEW}/a '{NEXT}/b'; {NEW}/off.sh {NEW}/c"


def test_a_password_in_your_own_unit_isnt_shown(units):
    f = units[0] / "b.service"
    f.write_text(HAND.replace("Environment=TZ=UTC", 'Environment="RCLONE_CONFIG_PASS=hunter2 and more"\nEnvironment=TZ=UTC'))
    left = " ".join(BM.mount_unit_left_out(BM.parse_mount_unit_file(f)))
    assert "hunter2" not in left and "more" not in left and "RCLONE_CONFIG_PASS=…" in left and "TZ=UTC" in left
    for x in ("--header=Authorization: Bearer x", "--drive-service-account-credentials={}", "--azureblob-sas-url=https://x?sig=y"):
        assert BM.rclone_flag_secret(x), x
    assert not BM.rclone_flag_secret("--drive-service-account-file=/p")


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads everything")
def test_a_folder_that_cant_be_read_isnt_an_empty_one(btrfs, tmp_path):
    _mp, snap = btrfs
    images = tmp_path / "images"
    (images / "img").mkdir(parents=True)
    (images / "img" / "clonezilla-img").write_text("")
    own = tmp_path / "place" / "own"
    for n in ("01", "02"):
        (own / f"auto-y-2026-04-{n}_120000").mkdir(parents=True)
        (own / f"auto-y-2026-04-{n}_120000" / "taxes.pdf").write_text("x")
    jobs = [{"fs": "btrfs", "target": "/t", "dest_dir": str(own)}, {"fs": "btrfs", "target": "/t", "dest_dir": str(tmp_path / "not yet")}]
    try:
        images.chmod(0)
        rows, err = BM.scan_clonezilla_location(str(images))
        assert rows == [] and "couldn't be read" in err
        for where, mode in ((own, 0o444), (own, 0), (own.parent, 0)):      # (listed but not entered, closed, out of reach)
            where.chmod(mode)
            unread = []
            assert BM.search_fs_snapshots("taxes", unread=unread, jobs=jobs) == []
            where.chmod(0o700)
            assert len(unread) == 1 and str(own) in unread[0], (where, oct(mode), unread)
    finally:
        for x in (images, own.parent, own):
            x.chmod(0o700)
    unread = []
    assert len(BM.search_fs_snapshots("taxes", unread=unread, jobs=jobs)) == 2 and unread == []


@pytest.mark.parametrize("sub,said", [("auto-restart", 1), ("auto-restart-queued", 1), ("start", 0)])
def test_a_mount_that_keeps_failing_isnt_called_started(monkeypatch, sub, said):
    """A flag carried over (--allow-other without user_allow_other in fuse.conf) can stop the new one from starting."""
    monkeypatch.setattr(BM.time, "sleep", lambda s: None)
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a: (True, sub) if a[0] == "show" else (False, "activating"))
    monkeypatch.setattr(BM.subprocess, "run", lambda c, *a, **k: subprocess.CompletedProcess(c, 0, "only allowed if user_allow_other", ""))
    a, shown = FakeApp({}), []
    a.call_from_thread = lambda fn, *x: fn(*x)
    a.push_screen = shown.append
    real = BM.BackupManagerApp._verify_unit_started
    getattr(real, "__wrapped__", real)(a, "rclone-mount-b.service")
    assert len(shown) == said


def test_docker_that_hangs_after_a_move_back_is_an_answer(page, monkeypatch):      # noqa: F811
    def hang(c, *a, **k):
        raise subprocess.TimeoutExpired(c, 1)
    monkeypatch.setattr(BM.subprocess, "run", hang)
    monkeypatch.setattr(BM.time, "sleep", lambda s: None)
    said = []
    for k, v in (("_run_terminal_steps", lambda *a, **k: True), ("call_from_thread", lambda fn, *a: fn(*a)),
                 ("_result", lambda *a: said.append(a)), ("run_worker", lambda fn, **k: fn())):
        monkeypatch.setattr(page.app, k, v, raising=False)
    monkeypatch.setattr(page, "refresh", lambda *a, **k: None)
    page._podman_rollback({"name": "web"}, [], "/undo", ["db"], {"db": 1})
    assert "not running under Docker: db" in said[-1][2]
