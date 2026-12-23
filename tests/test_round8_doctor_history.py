"""Round 8: the Setup Doctor, the Activity Log's undo, Changed Files, renames, merges and splits, the security check — each thing
run (the function, the generated script, the headless app), on throw-away data."""
import json
import os
import subprocess
import time
import types
from pathlib import Path

import pytest
from conftest import load_bm

BM = load_bm()


@pytest.fixture()
def quiet(monkeypatch, tmp_path):
    """No systemd, and the history in a folder of this test."""
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a, **k: (True, ""))
    monkeypatch.setattr(BM, "FH_DIR_DEFAULT", tmp_path / "history")
    BM.FH_SETTINGS.clear()
    yield tmp_path
    BM.FH_SETTINGS.clear()


def app_like(state, sudo=False):
    """The app's own methods on a stand-in without a screen: what was said and asked is kept."""
    a = types.SimpleNamespace(state=state, said=[], asked=[], primed=0)
    a._result = lambda title, ok, text: a.said.append((ok, text))
    a._show_text = lambda title, text: a.said.append((True, text))
    a._fh_refresh = a._act_refresh = a.refresh_all = lambda *x: None
    a._fh_settings_sync = lambda: (BM.FH_SETTINGS.clear(), BM.FH_SETTINGS.update(state.get("file_history") or {}))

    def prime():
        a.primed += 1
        return sudo
    a._prime_sudo = prime

    def confirm(title, body, label, yes, **k):
        a.asked.append(body)
        yes()
    a._confirm = confirm
    for n in ("_act_undo", "_fh_settings_apply", "_fh_view_now", "_fh_read_now", "_fh_restore", "_fh_choices", "_fh_data", "_split_restic"):
        if hasattr(BM.BackupManagerApp, n):      # (on older code a test must fail for its own reason)
            setattr(a, n, types.MethodType(getattr(BM.BackupManagerApp, n), a))
    return a


def restic_job(tmp_path, name, **extra):
    src = tmp_path / "data"
    src.mkdir(exist_ok=True)
    return {"name": name, "source": str(src), "sources": [str(src)], "repo": str(tmp_path / f"repo-{name}"), "password_file": "",
            "schedule": "daily", "keep_daily": 7, **extra}


# --- 1: undo of "added" ---
KINDS = {
    "snapshot_jobs": ({"name": "s1", "fs": "zfs", "target": "tank/a", "schedule": "daily"}, lambda j: BM.snapshot_unit_base(j)),
    "backrest_jobs": ({"name": "p1", "uri": "/r", "paths": ["/a"]}, lambda j: BM.br_unit_base(j)),
    "replications": ({"name": "r1", "fs": "zfs", "source": "tank/a", "target": "tank/b"}, lambda j: BM.rep_unit_base(j))}


@pytest.mark.parametrize("key", list(KINDS))
@pytest.mark.parametrize("sudo", [True, False])
def test_undo_of_an_added_root_job_stops_its_timer_or_changes_nothing(quiet, monkeypatch, key, sudo):
    job, base = KINDS[key]
    job = dict(job)
    ran = []
    monkeypatch.setattr(BM.subprocess, "run", lambda c, *a, **k: ran.append(" ".join(map(str, c))) or subprocess.CompletedProcess(c, 0, "", ""))
    monkeypatch.setattr(BM, "trash_save", lambda *a, **k: None)
    monkeypatch.setattr(BM, "save_state", lambda st: None)
    old = quiet / "old.json"
    old.write_text(json.dumps({key: []}))
    a = app_like({key: [job]}, sudo)
    a._act_undo({"what": "added", "t": time.time()}, {"key": key, "id": job["name"], "change": "added", "path": str(old)})
    stopped = [c for c in ran if "systemctl disable --now" in c and f"{base(job)}.timer" in c]
    assert a.primed == 1 and a.said[-1][0] is sudo
    assert bool(stopped) is sudo and a.state[key] == ([] if sudo else [job])


@pytest.mark.parametrize("key,job,base", [("pbs_jobs", {"name": "x1"}, "pbs_unit_base"), ("cfgbak_jobs", {"name": "c1"}, "cfgbak_unit_base")])
def test_undo_of_an_added_job_of_yours_takes_its_timer_away(quiet, monkeypatch, key, job, base):
    monkeypatch.setattr(BM, "save_state", lambda st: None)
    tmr = BM.SYSTEMD_USER_DIR / f"{getattr(BM, base)(job)}.timer"
    tmr.parent.mkdir(parents=True, exist_ok=True)
    tmr.write_text("[Timer]\n")
    old = quiet / "old.json"
    old.write_text(json.dumps({key: []}))
    a = app_like({key: [job]})
    a._act_undo({"what": "added", "t": time.time()}, {"key": key, "id": job["name"], "change": "added", "path": str(old)})
    assert not tmr.exists() and a.state[key] == [] and a.said[-1][0]


def test_undo_of_an_added_mount_goes_through_its_own_removal(quiet):
    m, seen = {"name": "m1", "remote": "r:"}, []
    a = app_like({"mounts": [m]})
    a._remove_mount = seen.append
    a._act_undo({"what": "added"}, {"key": "mounts", "id": "m1", "change": "added", "path": "/nonexistent"})
    assert seen == [m] and a.state["mounts"] == [m]


# --- 2 and 7: renames, merges, splits ---
def test_rename_leaves_the_files_of_a_job_with_a_longer_dotted_name(quiet):
    web, webx = restic_job(quiet, "web"), restic_job(quiet, "web.x")
    BM.HOOKS_DIR.mkdir(parents=True, exist_ok=True)
    for n in ("web.pre.sh", "web.x.pre.sh", "web.x.limits.sh"):
        (BM.HOOKS_DIR / f"restic-backup-{n}").write_text("true\n")
    BM.rename_backup_job({"restic_jobs": [web, webx]}, "restic", web, "site")
    have = {p.name for p in BM.HOOKS_DIR.glob("restic-backup-*")}
    for p in BM.HOOKS_DIR.glob("restic-backup-*"):
        p.unlink()
    assert {"restic-backup-site.pre.sh", "restic-backup-web.x.pre.sh", "restic-backup-web.x.limits.sh"} <= have
    assert "restic-backup-site.x.pre.sh" not in have


def key12(repo):
    return subprocess.run(["bash", "-c", "printf '%s' \"$1\" | md5sum | cut -c1-12", "_", repo], capture_output=True, text=True).stdout.strip()


def test_a_backup_set_aside_stays_known_after_rename_merge_and_split(quiet):
    BM.RESTIC_LOGS_DIR.mkdir(parents=True, exist_ok=True)
    a, b = restic_job(quiet, "ha"), restic_job(quiet, "hb")

    def held(n):
        f = BM.RESTIC_LOGS_DIR / f".{n}.held"
        return f.read_text().split() if f.exists() else []
    (BM.RESTIC_LOGS_DIR / ".hb.held").write_text(key12(b["repo"]) + "\n")
    st = {"restic_jobs": [a, b]}
    BM.rename_backup_job(st, "restic", b, "hc")
    assert BM.held_backups(b) and not held("hb")

    class M:                # (the app's merge, without its screen)
        state = st
        _prime_sudo = staticmethod(lambda: False)
        _jobs_of = staticmethod(lambda kind: st["restic_jobs"])
        _regenerate_job = staticmethod(lambda kind, job: (True, ""))
    ok, msg = BM.BackupManagerApp._merge_apply(M(), "restic", a, b, "daily", "keep", "backup")
    assert ok, msg
    assert held("ha") == [key12(b["repo"])]
    new = BM.split_restic_dest(a, 2, st)
    assert held(new["name"]) == [key12(b["repo"])] and not BM.held_backups(a)


# --- 3, 8, 9, 10: changed files ---
def test_a_copies_folder_with_your_own_files_gets_a_folder_of_its_own(quiet, monkeypatch):
    monkeypatch.setattr(BM, "save_state", lambda st: None)
    conf = quiet / "my.txt"
    conf.write_text("mine\n")
    BM.fh_keep(str(conf), "a change", b"new\n")
    conf.write_text("new\n")
    mine = quiet / "Backups"
    (mine / "v").mkdir(parents=True)
    (mine / "v" / "old.mkv").write_text("film")
    os.utime(mine / "v" / "old.mkv", (1e9, 1e9))
    mine.chmod(0o755)
    a = app_like({})
    a._fh_settings_apply({"dir": str(mine)})
    now = Path(a.state["file_history"]["dir"])
    assert now.parent == mine and str(now) in a.said[-1][1]
    assert mine.stat().st_mode & 0o777 == 0o755
    idx = BM.fh_load()
    assert str(conf) in idx["files"] and [BM.fh_version_data(v) for v in idx["versions"] if v["path"] == str(conf)] == [b"mine\n"]
    subprocess.run(["bash", str(BM.SCRIPTS_DIR / f"{BM.FH_CLEAN_TIMER}.sh")], check=True)
    assert (mine / "v" / "old.mkv").exists()
    # a second folder that already holds copies: both are kept
    a._fh_settings_apply({"dir": ""})
    assert str(conf) in BM.fh_load()["files"] and BM.fh_dir() == BM.FH_DIR_DEFAULT


def test_the_same_folder_by_another_name_loses_no_copy(quiet, monkeypatch):
    """A link to the folder in use (/home → /var/home) isn't another folder: "moving" the copies there deleted them all."""
    monkeypatch.setattr(BM, "save_state", lambda st: None)
    conf = quiet / "my.txt"
    conf.write_text("mine\n")
    BM.fh_keep(str(conf), "a change", b"new\n")
    (quiet / "link").symlink_to(BM.FH_DIR_DEFAULT)
    a = app_like({})
    a._fh_settings_apply({"dir": str(quiet / "link")})
    idx = BM.fh_load()
    assert str(conf) in idx["files"] and [BM.fh_version_data(v) for v in idx["versions"]] == [b"mine\n"]


def test_copies_that_cant_be_moved_keep_the_old_folder(quiet, monkeypatch):
    monkeypatch.setattr(BM, "save_state", lambda st: None)
    conf = quiet / "my.txt"
    conf.write_text("mine\n")
    BM.fh_keep(str(conf), "a change", b"new\n")
    (quiet / "file").write_text("not a folder")
    a = app_like({})
    a._fh_settings_apply({"dir": str(quiet / "file" / "x")})
    assert BM.fh_dir(a.state) == BM.FH_DIR_DEFAULT and "Couldn't move" in a.said[-1][1]
    assert str(conf) in BM.fh_load()["files"]


def test_an_original_comes_back_with_the_permissions_it_had(quiet):
    conf = BM.HOME / "round8-history" / "rclone.conf"      # (one outside your home is never kept: root's)
    conf.parent.mkdir(exist_ok=True)
    conf.write_text("[r]\ntype = local\n")
    conf.chmod(0o600)
    BM.fh_keep(str(conf), "a change", b"new\n")
    conf.unlink()
    a = app_like({})
    c = next(c for _l, c in a._fh_choices({"path": str(conf)}) if c["original"])
    assert BM.fh_restore_user(str(conf), c["data"], c.get("mode") or BM._fh_mode(str(conf)))[0]
    assert conf.stat().st_mode & 0o777 == 0o600 and conf.read_text().startswith("[r]")
    assert BM._fh_mode(str(quiet / "gone.conf")) == 0o600 and BM._fh_mode(str(quiet / "gone.timer")) == 0o644


def test_a_crontabs_only_original_outlives_the_copies(quiet, monkeypatch):
    real = BM.fh_read
    monkeypatch.setattr(BM, "fh_read", lambda p: b"0 1 * * * mine\n" if p == "crontab:user" else real(p))
    BM.fh_keep("crontab:user", "a cron line", b"other\n")
    assert BM.fh_install_timer({})[0]
    idx = BM.fh_load()
    old = time.time() - 40 * 86400
    for v in idx["versions"]:
        v["when"] = old
    BM.fh_save(idx)
    for p in BM.fh_dir().rglob("*"):
        if p.is_file() and p.name != "index.json":
            os.utime(p, (old, old))
    subprocess.run(["bash", str(BM.SCRIPTS_DIR / f"{BM.FH_CLEAN_TIMER}.sh")], check=True)
    BM.fh_purge({})
    assert BM.fh_original_data("crontab:user")[0] == b"0 1 * * * mine\n"


def test_a_file_only_root_may_read_isnt_called_missing(quiet, monkeypatch):
    monkeypatch.setattr(BM, "fh_read", lambda p: None)
    monkeypatch.setattr(BM, "_fh_unreadable", lambda p: True)
    a = app_like({})
    a._fh_view_now({"path": "/etc/x.conf"})
    assert "couldn't be read" in a.said[-1][1] and a.primed == 1
    a._fh_restore({"path": "/etc/x.conf", "root": True}, {"data": None, "when": 0, "v": None, "original": True}, "original")
    assert a.said[-1][0] is False and "Nothing was changed" in a.said[-1][1]


# --- 4, 5: the Doctor ---
def test_a_tar_job_without_encryption_misses_no_password(quiet):
    job = {"engine": "tar", "name": "t1", "source": str(quiet), "sources": [str(quiet)], "repo": str(quiet / "r"), "password_file": ""}
    assert not [x for x in BM.job_artifacts({}, "tar", job)["files"] if x["secret"]]
    assert not [r for r in BM.doctor_checks({"backup_jobs": [job]}) if "password" in r["problem"]]
    assert [x for x in BM.job_artifacts({}, "tar", {**job, "encrypt": True})["files"] if x["secret"]]


@pytest.mark.parametrize("table,ok,cron,unread", [
    ("0 1 * * * /b/photos-2.sh {m}photos-2\n0 2 * * * /home/alex/photos-index.sh\n", True, 0, False),
    ("0 1 * * * /b/x.sh {m}photos\n", True, 1, False), ("{m}photos\n0 1 * * * /b/x.sh\n", True, 1, False), ("sudo: no", False, 0, True)])
def test_a_syncs_cron_line_is_its_own(monkeypatch, table, ok, cron, unread):
    asked = []
    monkeypatch.setattr(BM, "crontab_read", lambda root=False: asked.append(root) or (ok, table.replace("{m}", BM.CRON_MARK)))
    monkeypatch.setattr(BM.shutil, "which", lambda n, *a, **k: "/usr/bin/" + n)
    lines, un = BM.sync_cron_lines({"id": "photos", "trigger": "cron-root"})
    assert len(lines) == cron and un is unread and asked == [True]


@pytest.mark.parametrize("trigger,ok,table,missing", [
    ("cron-root", False, "sudo: a password is required", False), ("cron-user", False, "not allowed", False),
    ("cron-user", True, "0 2 * * * /home/alex/photos-index.sh", True), ("cron-user", True, "0 1 * * * /b/x.sh {m}photos", False)])
def test_the_doctor_calls_a_cron_line_missing_only_when_it_is(quiet, monkeypatch, trigger, ok, table, missing):
    table = table.replace("{m}", BM.CRON_MARK)
    real = BM._run_quiet
    monkeypatch.setattr(BM, "crontab_read", lambda root=False: (ok, table))
    monkeypatch.setattr(BM, "_run_quiet", lambda c, **k: ((0 if ok else 1, table) if "crontab" in c else real(c, **k)))
    which = BM.shutil.which
    monkeypatch.setattr(BM.shutil, "which", lambda n, *a, **k: "/usr/bin/crontab" if n == "crontab" else which(n, *a, **k))
    job = {"id": "photos", "label": "photos", "source": str(quiet), "dest": str(quiet / "d"), "trigger": trigger, "mode": "copy",
           "schedule": "0 1 * * *"}
    assert BM.sync_on_cron(job)
    got = [r["problem"] for r in BM.doctor_checks({"syncs": [job]})]
    assert bool([p for p in got if "crontab line is missing" in p]) is missing


# --- 6, 13: the security check ---
def sec(state):
    return [(r["sev"], r["what"]) for r in BM.sec_checks(state)]


def test_security_check_counts_the_destinations_that_are_used(quiet):
    plan = {"name": "p", "uri": str(quiet), "paths": ["/userdata-of-a-container"], "merged_plans": [{"name": "q", "uri": "b2:x:y", "paths": ["/userdata-of-a-container"]}]}
    got = sec({"backrest_jobs": [plan]})
    assert not [w for _s, w in got if "off-site" in w.lower()] and not [w for _s, w in got if "same disk" in w]
    job = restic_job(quiet, "j", extra_repos=[{"repo": "b2:x:z"}])
    assert not [w for _s, w in sec({"restic_jobs": [job]}) if "off-site" in w.lower()]
    job["extra_repos"][0]["disabled"] = True
    assert [w for _s, w in sec({"restic_jobs": [job]}) if "off-site" in w.lower()]


def test_security_check_sees_a_container_path_by_its_real_folder(quiet):
    (quiet / "repo").mkdir()
    (quiet / "real").mkdir()
    plan = {"name": "p", "uri": str(quiet / "repo"), "paths": ["/userdata-of-a-container"], "maps": [{"snap": "/userdata-of-a-container", "host": str(quiet / "real")}]}
    assert BM.br_live_paths(plan) == [str(quiet / "real")]
    assert [w for _s, w in sec({"backrest_jobs": [plan]}) if "same disk" in w]
    plan["maps"] = []       # (a path that isn't here: which disk it's on isn't known, and isn't claimed)
    assert not [w for _s, w in sec({"backrest_jobs": [plan]}) if "same disk" in w]


def test_security_check_reads_a_script_in_another_encoding(quiet):
    job = restic_job(quiet, "latin")
    f = BM.SCRIPTS_DIR / "restic-backup-latin.sh"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(b"#!/bin/bash\n# caf\xe9\n")
    try:
        assert [w for _s, w in sec({"restic_jobs": [job]}) if "Older script" in w]
    finally:
        f.unlink()


# --- 11, 12 ---
def test_split_says_what_stays_and_keeps_off_off(quiet, monkeypatch):
    job = restic_job(quiet, "sp", pre_steps=[{"kind": "cmd", "cmd": "true"}], timer_enabled=True,
                     extra_repos=[{"repo": str(quiet / "r2"), "disabled": True, "merged_from": "old"}])
    st = {"restic_jobs": [job]}
    a = app_like(st)
    a._regenerate_job = lambda kind, j: (True, "")
    monkeypatch.setattr(BM, "generate_restic_backup_files", lambda *x, **k: (True, ""))
    monkeypatch.setattr(BM, "save_state", lambda s: None)
    a._split_restic(job, [2])
    assert st["restic_jobs"][-1]["name"] == "old" and st["restic_jobs"][-1]["timer_enabled"] is False
    for text in (a.asked[0], a.said[-1][1]):
        assert "pre-backup steps stay on 'sp'" in text and "Switched off now" in text


@pytest.mark.parametrize("x,y,want", [(None, 0, 0), (0, None, 0), (-1, None, 30), (-1, 0, 0)])
def test_a_merge_takes_the_more_careful_hold_and_says_so(quiet, x, y, want):
    a, b = (restic_job(quiet, n, **({} if v is None else {"hold_days": v})) for n, v in (("ma", x), ("mb", y)))
    assert "more careful choice" in BM.merge_plan_text(a, b, "daily", "keep", "backup", "restic")
    BM.merge_jobs(a, b, "daily", "keep", "backup", "restic")
    assert BM.generate_restic_backup_files(a, {"restic_jobs": [a]})[0]
    assert f"\nHELD_DAYS={want} " in (BM.SCRIPTS_DIR / "restic-backup-ma.sh").read_text()


def test_a_long_history_is_read_quickly_and_secrets_still_stay_out(quiet, monkeypatch, tmp_path):
    """Writing all job files loads the history once per file, and each load asked "a secret?" for every entry: with a few
    thousand entries that was minutes of a frozen-looking window (2026-12-22). Now each path is asked once — and a secret
    is still found, also after the folders moved, and an SSH key whose .pub came later."""
    d = BM.fh_dir()
    d.mkdir(parents=True, exist_ok=True)
    paths = [str(BM.HOME / f"notes/file{n}.txt") for n in range(3000)]
    (d / "index.json").write_text(json.dumps({"files": {p: {} for p in paths}, "versions": [{"path": p, "stored": None} for p in paths]}))
    asked = []
    real = BM._fh_secret_path
    monkeypatch.setattr(BM, "_fh_secret_path", lambda p: asked.append(p) or real(p))
    BM._FH_SECRET_SEEN.clear()
    for _ in range(20):
        assert len(BM.fh_load()["versions"]) == 3000
    assert len(asked) <= 3000, f"asked {len(asked)} times for 3000 paths"
    # still secrets: in the settings folder, after it moved, and a key that got its .pub later
    assert BM.fh_secret_path(str(BM.CONFIG_DIR / "x.pass"))
    monkeypatch.setattr(BM, "CONFIG_DIR", tmp_path / "cfg2")
    assert BM.fh_secret_path(str(tmp_path / "cfg2" / "x.pass"))
    ssh = tmp_path / "ssh"
    ssh.mkdir()
    monkeypatch.setattr(BM, "SSH_DIR", ssh)
    key = ssh / "work"
    key.write_text("k")
    assert not BM.fh_secret_path(str(key))
    (ssh / "work.pub").write_text("p")
    assert BM.fh_secret_path(str(key))
