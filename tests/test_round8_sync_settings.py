"""Round 8 of the line-by-line review (2026-12-16): a sync job's settings, its script's values, its trigger and what's
left when it's removed. Each test runs the thing itself."""
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from conftest import load_bm
from test_screens import close_popups

BM = load_bm()


def _state(*jobs) -> dict:
    return {**json.loads(json.dumps(BM.DEFAULT_STATE)), "syncs": list(jobs)}


def _pair(tmp_path, a="a", b="b"):
    out = []
    for n in (a, b):
        d = tmp_path / n
        d.mkdir(parents=True, exist_ok=True)
        assert BM.ensure_sync_marker(str(d))[0]
        out.append(d)
    return out


def _run(job, *args):
    r = subprocess.run(["bash", job["script_path"], *args], capture_output=True, text=True, timeout=300,
                       stdin=subprocess.DEVNULL)
    return r.returncode, r.stdout + r.stderr


def _rclone(two_way=False):
    if not shutil.which("rclone"):
        pytest.skip("needs rclone")
    v = BM.rclone_bin_version(shutil.which("rclone"))
    if two_way and (not v or v < (1, 66)):
        pytest.skip("two-way sync needs rclone 1.66+")


def _fake_sudo(monkeypatch, asked):
    """sudo, as a stand-in that does the one thing asked (rm of files in the test's folder) and writes it down."""
    real = subprocess.run

    def run(cmd, *a, **k):
        if isinstance(cmd, (list, tuple)) and cmd and cmd[0] == "sudo":
            asked.append(list(cmd))
            if cmd[:3] == ["sudo", "-n", "rm"]:
                for f in cmd[cmd.index("--") + 1:]:
                    Path(f).unlink(missing_ok=True)
            return subprocess.CompletedProcess(cmd, 0, "", "")
        return real(cmd, *a, **k)
    monkeypatch.setattr(BM.subprocess, "run", run)


# ---------- 1: the watcher ----------
def test_watcher_skips_only_inside_the_synced_folder(tmp_path):
    """A skip name that's also a folder ABOVE the synced one made the watcher ignore every change."""
    src = tmp_path / "mnt" / "backup" / "photos"
    job = {"id": "w", "source": str(src), "dest": "gd:p", "mode": "oneway", "trigger": "realtime",
           "skip": ["backup", "b*", "/top", "x y"]}
    rx = re.compile(BM.watch_exclude_regex(job))
    assert not rx.search(f"{src}/new.jpg") and not rx.search(f"{src}/2024/new.jpg") and not rx.search(f"{src}/2024/top/a")
    for skipped in ("backup/a", "2024/backup/a", "b1/a", "top/a", "2024/x y/a", "x y"):
        assert rx.search(f"{src}/{skipped}"), skipped
    # all of the disk; and a remote side only (no folder here to look at: the fixed list is still there)
    assert re.search(BM.watch_exclude_regex({**job, "source": "/"}), "/mnt/backup/a")
    assert not re.search(BM.watch_exclude_regex({**job, "source": "/"}), "/mnt/other/a")
    assert re.search(BM.watch_exclude_regex({**job, "source": "gd:x"}), "/a/.sync")
    # the same, met with the app's own folders: syncing your settings folder in real time
    cfg = {"id": "c", "source": str(BM.CONFIG_DIR), "dest": "gd:p", "mode": "oneway", "trigger": "realtime"}
    assert not re.search(BM.watch_exclude_regex(cfg), f"{BM.CONFIG_DIR}/state.json")
    assert re.search(BM.watch_exclude_regex(cfg), f"{BM.BISYNC_STATE_DIR}/x.init")
    assert re.search(BM.watch_exclude_regex(job), f"{BM.CONFIG_DIR}/state.json")


def test_watcher_sees_changes_for_real(tmp_path):
    if not shutil.which("inotifywait"):
        pytest.skip("needs inotifywait")
    src = tmp_path / "backup" / "photos"
    (src / "backup").mkdir(parents=True)
    rx = BM.watch_exclude_regex({"id": "w", "source": str(src), "dest": "gd:p", "mode": "oneway", "trigger": "realtime",
                                 "skip": ["backup"]})
    out, err = open(tmp_path / "out", "w+"), open(tmp_path / "err", "w+")
    p = subprocess.Popen(["inotifywait", "-m", "-r", "-e", "modify,create,delete,move", "--exclude", rx, "--format",
                          "%w%f", str(src)], stdout=out, stderr=err, env={**os.environ, "LC_ALL": "C"})
    try:
        end = time.time() + 30
        while "established" not in (tmp_path / "err").read_text() and time.time() < end:
            time.sleep(0.1)
        (src / "backup" / "no.jpg").write_text("x")
        (src / "new.jpg").write_text("x")
        while "new.jpg" not in (tmp_path / "out").read_text() and time.time() < end:
            time.sleep(0.1)
    finally:
        p.terminate()
        p.wait()
        out.close()
        err.close()
    seen = (tmp_path / "out").read_text()
    assert "/new.jpg" in seen and "no.jpg" not in seen


# ---------- 2, x1: root's rclone config ----------
@pytest.mark.parametrize("line", [
    "type = alias\nremote = :sftp,host=h,ssh=\"PROG\":/p",
    "type = alias\nremote: nas,ssh=PROG:/p",
    "type = crypt\nremote = `nas,ssh=PROG:/p`",
    "type = combine\nupstreams = \"d=:sftp,host=h,ssh=PROG:/p\" e=/tmp",
    "type = union\nupstreams = /tmp \":sftp,host=h,ssh=\"\"PROG\"\":/p\"",
    "type = union\nupstreams = /tmp nas,ssh=PROG:/p:ro",
    "type = alias\nzz = :sftp,host=h,ssh=PROG:/p\nremote = %(zz)s",
    "type = sftp\nhost = h\nssh\x0b = PROG",
    "type = sftp\nhost = h\noverride.ssh = PROG",
    "type = local\nglobal.metadata = true\nglobal.metadata_mapper = PROG",
    "type = local\nmetadata_mapper = PROG",
])
def test_root_config_never_runs_a_program(line):
    conf = "[al]\n" + line.replace("PROG", "/home/alex/x") + "\n"
    assert BM.root_conf_problem(conf.encode()), conf


def test_root_config_ordinary_remotes_still_go():
    """Addresses that only look odd, and what rclone's own sftp setup saves (commands run on the server), are fine."""
    ok = """[nas]
type = sftp
host = nas
key_file = /k
md5sum_command = md5sum
sha256sum_command = sha256sum
xxh128sum_command = xxh128sum
server_command = sudo sftp-server
[secret]
type = crypt
remote = nas:/data/Photos, 2024
password = abcDEF-_123
[day]
type = crypt
remote = nas:Photos 2024,05:12
[a]
type = alias
remote = /mnt/My, old:disk
[rel]
type = alias
remote = my,folder
[c]
type = combine
upstreams = "one=nas:a, b" two=secret: "three=/mnt/a b"
[u]
type = union
upstreams = nas:/x:ro "my nas:/y z" /mnt/z:nc
[gd]
type = drive
token = {"access_token":"a,b:c","expiry":"2026-01-01T00:00:00Z"}
"""
    assert BM.root_conf_problem(ok.encode()) is None
    assert BM.root_conf_problem(ok.replace("\n", "\r\n").encode()) is None


def test_a_refused_address_never_shows_its_password():
    why = BM.root_conf_problem(b"[a]\ntype = alias\nremote = :sftp,host=h,pass=HIDDENPW:/p\n")
    assert why and "HIDDENPW" not in why, why


def test_root_gets_a_copy_of_a_key_named_with_a_dotted_setting(tmp_path):
    key = tmp_path / "id"
    key.write_text("KEY")
    conf, extra = BM.root_rclone_conf_copy(f"[n]\ntype = sftp\noverride.key_file = {key}\nhost = h\n".encode(), tmp_path / "r", "t")
    assert [d for d, _p in extra] == [b"KEY"] and str(key).encode() not in conf and str(extra[0][1]).encode() in conf
    assert conf.endswith(b"host = h\n") and conf.count(b"\n") == 4


# ---------- 3: a pattern that matches a folder ----------
@pytest.mark.parametrize("tool", ["rclone", "rsync"])
def test_skip_pattern_leaves_whole_folders_alone(tmp_path, tool):
    if not shutil.which(tool):
        pytest.skip(f"needs {tool}")
    a, b = _pair(tmp_path)
    for d in ("secret-keys", "deep/secret-x", "build-1", "build-2", "keep", "cache/sub"):
        (a / d).mkdir(parents=True)
        (a / d / "k").write_text("k")
    (a / "secret-note").write_text("n")
    (b / "secret-keys").mkdir()
    (b / "secret-keys" / "only-here").write_text("x")
    job = {"id": f"skip-{tool}", "source": str(a), "dest": str(b), "mode": "oneway", "tool": tool, "trigger": "manual",
           "skip": ["secret-*   # private", "build-{1,2}*", "cache/*"]}
    assert BM.apply_sync_job(_state(job), job)[0]
    rc, out = _run(job)
    assert rc == 0, out[-2000:]
    got = sorted(str(f.relative_to(b)) for f in b.rglob("*") if f.is_file() and f.name != ".sync" and "crumb" not in f.name)
    assert got == ["keep/k", "secret-keys/only-here"], got
    hit = BM._sync_skipped(job)
    assert hit("secret-keys", True) and hit("deep/secret-x", True) and hit("cache/sub", True) and not hit("keep", True)


# ---------- 4, 5, 6: what a removed or changed job leaves ----------
def test_two_way_made_again_never_carries_old_deletions(tmp_path):
    """Files deleted on one side while no job existed were deleted on the other by the new job's first run."""
    _rclone(two_way=True)
    a, b = _pair(tmp_path)
    for i in range(9):
        (a / f"f{i}").write_text(str(i))
    job = {"id": "two-a", "source": str(a), "dest": str(b), "mode": "bisync", "trigger": "manual"}
    st = _state(job)
    assert BM.apply_sync_job(st, job)[0]
    rc, out = _run(job)
    assert rc == 0 and (b / "f8").exists(), out[-2000:]
    base = BM.sync_baselines(st, job)
    assert all(f.exists() for f in base[:2])      # (the baseline, and what belongs to it)
    # another two-way job on the same two folders: it goes on as it was
    other = {**job, "id": "two-b"}
    st["syncs"].append(other)
    assert BM.take_down_sync_job(st, job)[0] and base[0].exists()
    assert BM.take_down_sync_job(st, other)[0] and not base[0].exists()
    # one removed by an older version left its baseline: a job new to this computer starts afresh all the same
    base[0].touch()
    (b / "f0").unlink()
    (b / "f1").unlink()
    new = {"id": "two-c", "source": str(a), "dest": str(b), "mode": "bisync", "trigger": "manual"}
    st["syncs"].append(new)
    assert BM.apply_sync_job(st, new)[0] and not base[0].exists()
    rc, out = _run(new)
    assert rc == 0 and (a / "f0").exists() and (b / "f0").exists() and (a / "f1").exists(), out[-2000:]
    # writing an existing job again changes nothing of what it knows
    assert base[0].exists() and BM.apply_sync_job(st, new)[0] and base[0].exists()


def test_a_removed_jobs_question_isnt_the_next_ones(tmp_path):
    """A held sync removed, and a new one with the same name (so the same id) to another folder: it showed the old
    one's last run and its question, for ever."""
    _rclone()
    a, b = _pair(tmp_path)
    for i in range(6):
        (a / f"f{i}").write_text(str(i))
    job = {"id": "photos", "label": "Photos", "source": str(a), "dest": str(b), "mode": "oneway", "trigger": "manual", "max_delete": 2}
    st = _state(job)
    assert BM.apply_sync_job(st, job)[0] and _run(job)[0] == 0
    for i in range(5):
        (a / f"f{i}").unlink()
    assert _run(job)[0] != 0 and BM.sync_hold(job)["n"] == 5
    sd = BM.sync_run_dirs(job)["status"]
    others = [sd / "photos-2.last", sd / "photos.b.last", sd / "photos.b.0123456789ab.tempnames", sd / "photos.bringing.0123456789ab"]
    for f in [*others, sd / "photos.0123456789ab.tempnames", sd / "photos.emptied"]:
        f.write_text("1")
    assert BM.take_down_sync_job(st, job)[0]
    assert sorted(f.name for f in sd.glob("photos*")) == sorted(f.name for f in others)
    new = {**job, "dest": str(tmp_path / "c")}
    assert BM.sync_hold(new) is None and BM.sync_last_run(new) == BM.sync_last_run({**new, "id": "never-ran"})
    for f in others:
        f.unlink()


def test_a_question_about_a_place_the_job_left_isnt_shown(tmp_path):
    job = {"id": "left", "source": "/a", "dest": "/new", "mode": "oneway", "trigger": "manual"}
    sd = BM.sync_run_dirs(job)["status"]
    sd.mkdir(parents=True, exist_ok=True)
    (sd / "left.held.000000000000").write_text("deletes 5\n/old/place\n")
    assert BM.sync_hold(job) is None and BM.syncs_waiting({"syncs": [job]}) == []
    (sd / "left.held.111111111111").write_text("deletes 7\n/new\n")
    assert BM.sync_hold(job)["n"] == 7
    for f in sd.glob("left.*"):
        f.unlink()


def test_roots_files_go_through_sudo(monkeypatch, tmp_path):
    """Root's question about the old places, and what root's removed sync wrote: your user can't remove those."""
    asked = []
    dirs = {k: tmp_path / k for k in ("log", "lock", "status", "bisync")}
    for d in dirs.values():
        d.mkdir()
    monkeypatch.setattr(BM, "sync_run_dirs", lambda j: dirs)
    _fake_sudo(monkeypatch, asked)
    old = {"id": "r", "source": "/srv/a", "dest": "/srv/b", "mode": "oneway", "trigger": "cron-root", "paused": True}
    held = dirs["status"] / "r.held.000000000000"
    held.write_text("deletes 5\n/srv/b\n")
    monkeypatch.setattr(BM.Path, "unlink", _no_unlink(dirs["status"]))
    new = {**old, "source": "/srv/other"}
    monkeypatch.setattr(BM, "teardown_sync_job", lambda *a, **k: ["❌ stop here"])       # (only the part before it)
    BM.apply_sync_job(_state(new), new, old)
    assert any(c[:5] == ["sudo", "-n", "rm", "-f", "--"] and str(held) in c for c in asked), asked
    # a two-way one, removed: its last run and its baseline
    two = {**old, "mode": "bisync"}
    base = BM.sync_baselines({}, two)[0]
    assert base.name.endswith(".root.init")
    asked.clear()
    (dirs["status"] / "r.last").write_text("1|ok|0|")
    monkeypatch.setattr(BM, "remove_sync_job", lambda j: ["removed"])
    ok, _notes = BM.take_down_sync_job(_state(two), two)
    rm = next(c for c in asked if str(base) in c)
    assert ok and str(dirs["status"] / "r.last") in rm


def test_a_refused_first_save_is_still_a_first_save(monkeypatch, tmp_path):
    """Root's old baseline couldn't be reset, so the new job was refused; saved once more (now with `old`) it went through
    with that baseline, and its first run would have carried old deletions over."""
    dirs = {k: tmp_path / k for k in ("log", "lock", "status", "bisync")}
    for d in dirs.values():
        d.mkdir()
    monkeypatch.setattr(BM, "sync_run_dirs", lambda j: dirs)
    monkeypatch.setattr(BM, "rm_sync_files", lambda j, files: not files)
    monkeypatch.setattr(BM, "teardown_sync_job", lambda *a, **k: ["❌ stop here"])
    job = {"id": "r2", "source": "/srv/a", "dest": "/srv/b", "mode": "bisync", "trigger": "cron-root", "paused": True}
    for old in (None, dict(job)):
        ok, msg = BM.apply_sync_job(_state(job), job, old)
        assert not ok and "couldn't reset" in msg, (old, msg)


def _no_unlink(folder):
    real = Path.unlink

    def unlink(self, *a, **k):
        if self.parent == folder and not _no_unlink.sudo():
            raise PermissionError(13, "root's", str(self))
        return real(self, *a, **k)
    return unlink


def _from_sudo():
    import sys
    f = sys._getframe(2)
    return f.f_code.co_filename == __file__ and f.f_code.co_name == "run"


_no_unlink.sudo = _from_sudo


# ---------- 7: no question twice ----------
async def test_root_questions_dont_start_the_dry_run_over(bm, tmp_path, monkeypatch):
    previews, asked, saved = [], [], []
    monkeypatch.setattr(bm, "root_read_foreign_folders", lambda j: ["/home/alex/a"])
    monkeypatch.setattr(bm, "root_written_foreign_folders", lambda j: ["/mnt/b (owned by alex)"])
    monkeypatch.setattr(bm, "sync_place_changes", lambda s, j: ["/home/alex/a: was /x, now /y"])
    monkeypatch.setattr(bm, "sync_unsafe_data", lambda j: {"damage": [], "private": []})
    monkeypatch.setattr(bm, "root_commands_new", lambda k, j: [])
    app = bm.BackupManagerApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        app.require_dep_ids = lambda *a, **k: True
        app._prime_sudo = lambda: True
        app._in_background = lambda fn, done, *a: done(fn())
        app._confirm = lambda title, text, ok, fn, *a, **k: (asked.append(title), fn())
        app._sync_preview = lambda res, existing: (previews.append(1), app._save_sync_job({**res, "_previewed": True}, existing))
        app._sync_save_worker = lambda job, old, marker, note: saved.append((dict(job), marker))
        app._save_sync_job({"source": str(tmp_path / "a"), "dest": str(tmp_path / "b"), "mode": "oneway", "tool": "rclone", "_gap_ok": True,
                            "trigger": "cron-root", "schedule": "0 3 * * *", "label": "r8", "create_marker": True}, None)
        await pilot.pause(0.2)
        app.state["syncs"] = []
    assert len(previews) == 1 and len(asked) == len(set(asked)) == 3, (previews, asked)
    job, marker = saved[0]
    assert marker is True and job["root_reads_user"] is True and not [k for k in job if k.startswith("_")], job


# ---------- 8: a crontab you may not use ----------
def test_timer_stays_where_crontab_isnt_allowed(monkeypatch, tmp_path):
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a: (True, ""))
    monkeypatch.setattr(BM, "cron_entry_present", lambda jid, root=False: None)
    real = shutil.which
    monkeypatch.setattr(BM.shutil, "which", lambda n, *a, **k: "/usr/bin/crontab" if n == "crontab" else real(n, *a, **k))
    a, b = _pair(tmp_path)
    job = {"id": "nocron", "source": str(a), "dest": str(b), "mode": "oneway", "trigger": "cron-user",
           "schedule": "0 3 * * *", "scheduler": "timer"}
    st, tp = _state(job), BM.sync_timer_paths(job)[1]
    for old in (None, "same", None):       # (new; edited; written again by a check-in change, without `old`)
        ok, msg = BM.apply_sync_job(st, job, dict(job) if old else None)
        assert ok and job["scheduler"] == "timer" and tp.exists() and "can't be read" in msg, msg
    # one that IS on cron: its line may still be there — with and without `old`
    for old in ("cron", None):
        tp.unlink(missing_ok=True)
        job["scheduler"] = "timer"
        ok, msg = BM.apply_sync_job(st, job, {**job, "scheduler": "cron"} if old else None)
        assert not ok and job["scheduler"] == "cron" and not tp.exists() and "couldn't read" in msg, msg


# ---------- 9: suggestions for / ----------
def test_suggestions_for_the_whole_disk(tmp_path, monkeypatch):
    inner = tmp_path / "in"
    inner.mkdir()
    monkeypatch.setattr(BM, "net_mounts_inside", lambda f: [("/mnt/nas", "nfs4")] if f == "/" else [])
    sug = BM.suggest_skips({"syncs": [{"id": "o", "source": str(inner), "dest": "gd:x"}], "mounts": []},
                           {"id": "n", "source": "/", "dest": "gd:all"})
    assert any(s.startswith(f"{os.path.realpath(inner)}/ ") for s in sug) and any(s.startswith("/mnt/nas/ ") for s in sug), sug
    assert BM.skip_problem(sug) is None


# ---------- 10: a $ in the script's folder ----------
def test_unit_finds_a_script_with_a_dollar_in_its_path(tmp_path):
    if not shutil.which("systemd-analyze"):
        pytest.skip("needs systemd-analyze")
    d = tmp_path / "my$dir 5%"
    d.mkdir()
    (d / "s.sh").write_text("#!/bin/sh\n")
    (d / "s.sh").chmod(0o755)
    svc, _t = BM.sync_timer_units({"id": "x", "trigger": "cron-user"}, d / "s.sh", "daily")
    unit = tmp_path / "bm-r8.service"
    unit.write_text(svc)
    r = subprocess.run(["systemd-analyze", "--user", "verify", str(unit)], capture_output=True, text=True, timeout=60,
                       env={**os.environ, "XDG_RUNTIME_DIR": str(tmp_path), "LC_ALL": "C"})
    if "Failed to initialize manager" in r.stderr or "Failed to connect to system bus" in r.stderr:
        pytest.skip("systemd-analyze can't work here")
    assert "not executable" not in r.stderr and "No such file" not in r.stderr, r.stderr


# ---------- 11: numbers edited by hand ----------
@pytest.mark.parametrize("bad", ["four", None, "", [1], float("inf")])
def test_script_is_written_whatever_the_numbers_say(bad):
    job = {"id": "n", "source": "/a", "dest": "/b", "mode": "bisync", "trigger": "manual"}
    good = BM.render_sync_script(_state(job), job)
    st = {**_state(job), "max_concurrent_jobs": bad, "sync_write_wait_min": bad}
    if bad:
        st["sync_change_hold_pct"] = bad
    assert BM.render_sync_script(st, job) == good
    if bad:
        assert BM.render_sync_script(_state(job), {**job, "change_hold_pct": bad, "bwlimit": float("nan")}) == good
    off = BM.render_sync_script({**_state(job), "sync_change_hold_pct": 0}, job)
    assert off != good
    # (r2-sync-3-11: empty or null is the usual hold, never off — 0 turned the ransomware stop off without a word; a real 0 is off)
    assert BM.render_sync_script(_state(job), {**job, "change_hold_pct": None}) == good
    assert BM.render_sync_script(_state(job), {**job, "change_hold_pct": 0}) != good
