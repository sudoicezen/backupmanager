"""Round 9, two-way lists, removal, clock jumps, rclone's progress port and syncs in a chain: the generated scripts with the real
tools, on throw-away folders."""
import json
import os
import re
import shutil
import signal
import socket
import shlex
import subprocess
import time
from pathlib import Path

import pytest
from conftest import load_bm
from test_round9_sync_run import KEPT, Sync, _needs, _two_way

BM = load_bm()
DAY = 86400


@pytest.fixture()
def quiet(monkeypatch):
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a, **k: (True, ""))
    monkeypatch.setattr(BM, "trash_save", lambda *a, **k: None)
    monkeypatch.setattr(BM, "save_state", lambda st: None)


def lists(s: Sync) -> list[Path]:
    return [f for f in BM.sync_baselines({}, s.job) if f.exists() and re.search(r"\.files\.[12]$", f.name)]


def age(s: Sync, hours: float) -> None:
    for f in lists(s):
        t = f.stat().st_mtime - hours * 3600
        os.utime(f, (t, t))


def edit(side: Path, names, text: str) -> None:
    files = sorted(p for p in side.rglob("f*") if p.is_file() and KEPT not in p.parts)
    for n in names:
        files[n].write_text(text + files[n].read_text())


def stamp_of(f: Path) -> float:
    return f.stat().st_mtime


def shifted_clock(tmp_path: Path, script: Path) -> Path:
    """`date` in the script answers N days away (the number in the file this returns)."""
    b = tmp_path / "clockbin"
    b.mkdir(exist_ok=True)
    off = b / "off"
    off.write_text("0")
    (b / "date").write_text(f'#!/bin/bash\nO=$(cat "{off}"); R={shutil.which("date")}\n'
                            '(( O == 0 )) && exec "$R" "$@"\nN=$(( $("$R" +%s) + O * 86400 )); A=(); D=""\n'
                            'while (( $# )); do case "$1" in -d) D="$2"; shift ;; -r) exec "$R" "${A[@]}" "$@" ;; *) A+=("$1") ;; esac; shift; done\n'
                            'if [[ "$D" == @* || "$D" == [0-9][0-9][0-9][0-9]-* ]]; then exec "$R" -d "$D" "${A[@]}"; fi\n'
                            'exec "$R" -d "$("$R" -d "@$N" "+%Y-%m-%d %H:%M:%S") $D" "${A[@]}"\n')
    (b / "date").chmod(0o755)
    t = script.read_text()
    assert 'export PATH="' in t
    script.write_text(t.replace('export PATH="', f'export PATH="{b}:'))
    return off


# ---------- the day's list of a two-way sync ----------
def test_another_time_zone_is_no_change_and_a_real_one_still_is(tmp_path, monkeypatch):
    _two_way()
    if not all(Path("/usr/share/zoneinfo", z).exists() for z in ("Asia/Tokyo", "America/New_York")):
        pytest.skip("no time zones here")      # (rclone reads only names of zones, not "XXX-9")
    s = Sync(tmp_path, monkeypatch, "bisync", files=30)
    assert s.run(TZ="UTC") == 0 and s.run(TZ="UTC") == 0
    assert s.run(TZ="Asia/Tokyo") == 0, s.out
    edit(s.a, range(15), "other ")
    assert s.run(TZ="America/New_York") == 7 and BM.sync_hold(s.job)["changed"] == 15


def test_a_list_from_before_in_local_time_is_made_again_not_compared(tmp_path, monkeypatch):
    _two_way()
    s = Sync(tmp_path, monkeypatch, "bisync", files=30)
    assert s.run() == 0 and len(lists(s)) == 2
    for f in lists(s):
        f.write_text(re.sub(r"\d\d:\d\d:\d\d", "01:02:03", f.read_text()))
        sig = f.with_name(f.name + ".sig")
        sig.write_text(sig.read_text().removeprefix("utc-"))
    assert s.run() == 0, s.out
    assert all("01:02:03" not in f.read_text() for f in lists(s))


def test_the_list_never_stays_old_for_good(tmp_path, monkeypatch):
    """16% changed on one day: renewed on the second day, so later edits don't add up for weeks to a ransomware alarm."""
    _two_way()
    s = Sync(tmp_path, monkeypatch, "bisync", files=30)
    assert s.run() == 0
    age(s, 25)
    old = {f: f.read_text() for f in lists(s)}
    edit(s.a, range(5), "busy day ")
    assert s.run() == 0
    assert {f: f.read_text() for f in lists(s)} == old      # (not a day's normal yet)
    for n in range(5, 13):
        age(s, 24)
        edit(s.a, [n], "one more ")
        assert s.run() == 0, f"held at {n}: {s.out}"
    edit(s.a, range(13, 24), "many ")      # (more than the limit in one go: held as ever)
    assert s.run() == 7


def test_more_than_the_limit_is_held_however_old_the_list_is(tmp_path, monkeypatch):
    _two_way()
    s = Sync(tmp_path, monkeypatch, "bisync", files=30)
    assert s.run() == 0
    age(s, 24 * 30)
    edit(s.a, range(10), "x ")
    assert s.run() == 7 and s.run() == 7
    assert s.run("--allow-deletes", "none", str(s.b), "10") == 0 and s.run() == 0      # (an approval ends it)


def test_switched_off_it_keeps_no_list_and_starts_with_what_is_there(tmp_path, monkeypatch):
    _two_way()
    s = Sync(tmp_path, monkeypatch, "bisync", files=30)
    assert s.run() == 0 and lists(s)
    t = s.script.read_text()
    s.script.write_text(t.replace("local MC_PCT=30", "local MC_PCT=0"))
    edit(s.a, range(14), "a ")
    assert s.run() == 0 and not lists(s)
    s.script.write_text(t)
    assert s.run() == 0 and s.run() == 0, s.out


def test_a_fresh_start_you_asked_for_makes_the_lists_new(tmp_path, monkeypatch):
    _two_way()
    s = Sync(tmp_path, monkeypatch, "bisync", files=30)
    assert s.run() == 0
    edit(s.a, range(20), "a ")
    assert s.run() == 7 and s.run("--resync") == 0 and s.run() == 0, s.out


def test_the_list_dated_by_a_clock_that_was_ahead_grows_old_again(tmp_path, monkeypatch):
    _two_way()
    s = Sync(tmp_path, monkeypatch, "bisync", files=30)
    assert s.run() == 0 and len(lists(s)) == 2
    age(s, -24 * 400)
    assert s.run() == 0
    assert all(stamp_of(f) <= time.time() + 5 for f in lists(s))


# ---------- a pair's memory goes as a whole ----------
@pytest.mark.parametrize("how", ["removed", "marker", "copy and back"])
def test_everything_a_pair_remembers_goes_together(tmp_path, monkeypatch, quiet, how):
    _two_way()
    s = Sync(tmp_path, monkeypatch, "bisync", files=30)
    st = {"syncs": [s.job]}
    assert s.run() == 0 and s.run() == 0
    files = BM.sync_baselines(st, s.job)
    for f in files:
        if ".older." in f.name:      # (there only after a run that failed)
            f.write_text("6 1 gone\n")
    assert all(f.exists() for f in files), files
    assert {p for p in files[0].parent.iterdir() if p.name.startswith(files[0].name)} == set(files)      # (nothing of it is left out here)
    if how == "removed":
        assert BM.take_down_sync_job(st, s.job)[0]
    elif how == "marker":
        assert BM.reset_bisync_baselines(st, str(s.a)) == 1      # (one pair, whatever number of files it has)
    else:
        two = dict(s.job)
        s.job["mode"] = "copy"
        assert BM.apply_sync_job(st, s.job, two)[0]
    assert not any(f.exists() for f in files)
    for i, side in enumerate((s.a, s.b)):      # (both go on the same way meanwhile)
        edit(side, range(20), "same ")
    for p in s.a.rglob("f*"):
        shutil.copy2(p, s.b / p.relative_to(s.a))
    s.job["mode"] = "bisync"
    st["syncs"] = [s.job]
    if how == "removed":
        s.job.pop("script_path")
    assert BM.apply_sync_job(st, s.job)[0]
    assert s.run() == 0 and s.run() == 0, s.out


@pytest.mark.parametrize("back", ["undo without the job from before", "config restore on this computer"])
def test_deletions_made_while_it_only_copied_arent_carried_over(tmp_path, monkeypatch, quiet, back):
    """Two-way, then Copy (which never deletes), then two-way again: whoever puts it back, the first run deletes nothing."""
    _two_way()
    s = Sync(tmp_path, monkeypatch, "bisync", files=12)
    st = {"syncs": [s.job]}
    assert s.run() == 0
    two = json.loads(json.dumps(s.job))
    s.job["mode"] = "copy"
    assert BM.apply_sync_job(st, s.job, dict(two))[0] and s.run() == 0
    (s.b / "d1" / "f0001").unlink()
    s.job.clear()
    s.job.update(two)
    assert BM.apply_sync_job(st, s.job, *([] if back.startswith("undo") else [dict(s.job)]))[0]
    assert s.run() == 0, s.out
    assert (s.a / "d1" / "f0001").exists() and (s.b / "d1" / "f0001").exists()


def test_a_pair_another_two_way_job_uses_keeps_its_memory(tmp_path, monkeypatch, quiet):
    _two_way()
    s = Sync(tmp_path, monkeypatch, "bisync", files=3)
    assert s.run() == 0
    other = {**s.job, "id": "other", "mode": "copy", "script_path": ""}
    st = {"syncs": [s.job, other]}
    assert BM.apply_sync_job(st, other, {**other, "mode": "bisync"})[0]
    assert BM.sync_baselines(st, s.job)[0].exists()


# ---------- crontab ----------
def test_a_crontab_with_a_byte_that_isnt_utf8(tmp_path, monkeypatch):
    b, tab = tmp_path / "bin", tmp_path / "tab"
    b.mkdir()
    old = b"# f\xfcr Photos\n5 4 * * * /bin/true\n"
    tab.write_bytes(old)
    (b / "ctab").write_text(f'#!/bin/bash\nif [[ "$1" == -l ]]; then cat "{tab}"; else cat > "{tab}"; fi\n')
    (b / "ctab").chmod(0o755)
    real, which = subprocess.run, shutil.which
    monkeypatch.setattr(BM.shutil, "which", lambda x, *a, **k: str(b / "ctab") if x == "crontab" else which(x, *a, **k))
    monkeypatch.setattr(BM.subprocess, "run", lambda cmd, *a, **k: real([str(b / "ctab"), *cmd[1:]] if cmd[0] == "crontab" else cmd, *a, **k))
    assert BM.crontab_read()[0], BM.crontab_read()
    assert BM.cron_entry_present("j1") is False
    assert BM.crontab_set_entry("j1", "1 2 * * * /bin/x")[0] and BM.cron_entry_present("j1")
    assert old in tab.read_bytes()
    kept = [v for v in BM.fh_load()["versions"] if v["path"] == "crontab:user"]
    assert kept and BM._fh_stored_path(kept[-1]).read_bytes() == old      # (the copy from before is there, byte for byte)
    assert BM.crontab_set_entry("j1", None)[0] and tab.read_bytes() == old
    tab.write_bytes(b"")
    assert BM.fh_restore_user("crontab:user", old, 0o600)[0] and tab.read_bytes() == old


def test_mount_names_that_arent_utf8(tmp_path, monkeypatch):
    class P(type(Path())):
        def read_text(self, *a, **k):
            if str(self) == "/proc/mounts":
                return b"x /mnt/f\xfcr ext4 rw 0 0\ny /mnt/usb exfat rw 0 0\n".decode("utf-8", k.get("errors") or "strict")
            return super().read_text(*a, **k)
    monkeypatch.setattr(BM, "Path", P)
    BM.net_mounts_inside(str(tmp_path))
    assert BM.no_unix_perms("/mnt/usb/x")
    BM._pseudo_mounts()


# ---------- a remote that stands for a folder here ----------
CONF = {"al": {"type": "alias", "remote": "/home/alex/docs"}, "cr": {"type": "crypt", "remote": "al:vault"},
        "far": {"type": "drive"}, "crfar": {"type": "crypt", "remote": "far:x"}, "disk": {"type": "local"},
        "un": {"type": "union", "upstreams": "/mnt/a:ro far: \"/mnt/b c\""}, "co": {"type": "combine", "upstreams": "one=/mnt/a two=far:x"},
        "loop": {"type": "alias", "remote": "loop:x"}, "ch": {"type": "chunker", "remote": "al:"}, "odd": {"type": "alias"}}


def test_where_a_remote_leads():
    f = lambda p: BM.remote_folders(p, CONF)  # noqa: E731
    assert f("al:") == ["/home/alex/docs"] and f("al:in/side") == ["/home/alex/docs/in/side"]
    assert f("cr:secret") == ["/home/alex/docs/vault"] and f("ch:x") == ["/home/alex/docs/x"]
    assert f("far:x") == f("crfar:y") == f("unknown:z") == []
    assert f("disk:/srv/x") == f(":local:/srv/x") == ["/srv/x"]
    assert f("un:p") == ["/mnt/a/p", "/mnt/b c/p"]
    assert f("co:one/q") == ["/mnt/a/q"] and f("co:two/q") == [] and f("co:") == ["/mnt/a"]
    assert f("loop:") is None and f("odd:x") is None and f(":sftp,host=x:/y") is None


def test_root_is_asked_about_a_remote_like_about_its_folder(tmp_path, monkeypatch):
    mine = tmp_path / "mine"
    mine.mkdir()
    conf = {"al": {"type": "alias", "remote": str(tmp_path)}, "far": {"type": "drive"}}
    monkeypatch.setattr(BM, "rclone_config_dump", lambda: conf)
    job = {"id": "r", "trigger": "cron-root", "mode": "oneway", "source": "al:mine", "dest": "/srv/x", "scheduler": "timer"}
    assert BM.root_read_foreign_folders(job) and not BM.root_read_foreign_folders({**job, "source": "far:x"})
    assert BM.root_written_foreign_folders({**job, "source": "/srv/x", "dest": "al:mine"})
    assert "al:mine" in BM.root_written_foreign_folders({**job, "source": "/srv/x", "dest": "al:mine"})[0]
    conf["al"]["remote"] = "/home/alex/docs"
    assert BM.sync_protect_home({**job, "source": "/srv/x", "dest": "al:y"}) == ""      # (read-only: every run would fail)
    assert BM.sync_protect_home({**job, "source": "/srv/x", "dest": "far:y"}) == "read-only"
    conf.clear()      # (settings that can't be read: asked, never "nothing there")
    monkeypatch.setattr(BM, "rclone_config_encrypted", lambda: True)
    assert BM.root_read_foreign_folders(job) and BM.sync_protect_home({**job, "source": "/srv/x", "dest": "al:y"}) == ""


@pytest.mark.parametrize("agreed", [False, True])
def test_roots_script_checks_the_folder_behind_a_remote(tmp_path, monkeypatch, agreed):
    if subprocess.run(["unshare", "-r", "true"], capture_output=True).returncode:
        pytest.skip("no private root here")
    mine, other = tmp_path / "mine", tmp_path / "other"
    mine.mkdir()
    other.mkdir()
    monkeypatch.setattr(BM, "rclone_config_dump", lambda: {"al": {"type": "alias", "remote": str(tmp_path)}, "far": {"type": "drive"}})
    job = {"id": "r", "trigger": "cron-root", "mode": "oneway", "tool": "rclone", "source": "al:mine", "dest": "far:x", "root_reads_user": agreed}
    sh = BM.render_sync_script({"syncs": []}, job)
    fn = re.search(r"^bm_root_read_ok\(\) \{.*?^\}", sh, re.S | re.M).group(0)
    is_remote = re.search(r"^is_remote\(\).*$", sh, re.M).group(0)
    # (where each folder led when saved: the job's .places file, read into SAVED_PLACES by the script)
    places = "SAVED_PLACES=(" + " ".join(map(shlex.quote, BM.sync_helper_files({"syncs": []}, job)["places"].splitlines())) + ")"
    ask = lambda p: subprocess.run(["unshare", "-r", "bash", "-c", f'{is_remote}\n{places}\n{fn}\nbm_root_read_ok "$1"', "x", p]).returncode == 0  # noqa: E731
    tmp_path.chmod(0o777)      # (in the private root everything of yours is root's: others may write there, then)
    assert ask("al:mine") == agreed and ask("far:x")
    mine.rmdir()
    mine.symlink_to(other)
    assert not ask("al:mine")


# ---------- "Skip these" ----------
def test_a_skip_line_with_a_bracket_still_lets_it_look(tmp_path):
    (tmp_path / "Photos [old]").mkdir()
    for d in (tmp_path, tmp_path / "Photos [old]"):
        (d / "x.db").write_text("1")
        (d / "x.db-wal").write_text("1")
    for skip in ("Photos [old]", "a]b", "[", "]", "x[]y", "[[]]"):
        got = BM.sync_unsafe_data({"source": str(tmp_path), "dest": "far:x", "mode": "bisync", "skip": [skip]})
        assert not got["unsure"] and any(str(tmp_path / "x.db") in x for x in got["damage"]), skip
        assert any("[old]" in x for x in got["damage"]) == (skip != "Photos [old]")


def test_a_look_that_failed_isnt_nothing_found(tmp_path, monkeypatch):
    monkeypatch.setattr(BM, "_sync_scan", lambda *a: 1 / 0)
    assert "division" in BM.sync_unsafe_data({"source": str(tmp_path), "dest": "/x", "mode": "copy"})["unsure"]
    monkeypatch.setattr(BM, "_sync_scan", lambda *a: time.sleep(3))
    assert BM.sync_unsafe_data({"source": str(tmp_path), "dest": "/x"}, seconds=-1.9)["unsure"]


# ---------- what a rewrite changes is said ----------
def test_the_rewrite_says_what_works_differently_now(monkeypatch):
    monkeypatch.setattr(BM, "regenerate_alert_scripts", lambda *a: [])
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a, **k: (True, ""))
    monkeypatch.setattr(BM, "rclone_config_dump", lambda: {"al": {"type": "alias", "remote": "/tmp"}})
    st = {"settings_format": 43, "syncs": [
        {"id": "a", "label": "photos", "skip": ["2019*  # old", "cache", "x/**"], "source": "/a", "dest": "/b", "mode": "oneway"},
        {"id": "b", "label": "quiet", "skip": ["cache", "deep/**"], "source": "/a", "dest": "/b"},
        {"id": "c", "label": "rs", "tool": "rsync", "skip": ["2019*"], "source": "/a", "dest": "/b"},
        {"id": "d", "label": "rooted", "trigger": "cron-root", "source": "al:", "dest": "/b", "mode": "oneway"}],
        "backup_jobs": [{"name": "t1", "engine": "tar", "repo": "/t", "excludes": "node_modules/, *.iso"}, {"name": "k1", "engine": "kopia", "repo": "/k", "excludes": "x/"}]}
    notes = BM.rewrite_all_job_files(st, False)
    said = "\n".join(n for n in notes if "These mirrors now stop" not in n)      # (that one names every mirror: its own test)
    assert "photos" in said and "2019*" in said and "cache" not in said and "quiet" not in said and "'rs'" not in said
    assert "t1" in said and "node_modules/" in said and "k1" not in said and "rooted" in said
    assert not any(n.startswith("⚠️") for n in notes), "never stamped as rewritten"
    assert "2019*" not in "\n".join(BM.rewrite_all_job_files({**st, "settings_format": BM.SETTINGS_FORMAT}, False))


# ---------- a clock that's wrong for one run ----------
def test_the_clock_rule_is_the_same_in_bash_and_python(tmp_path, monkeypatch):
    t0 = 1_800_000_000
    runs = {"daily, then ahead once": [(0, 0), (1, 0), (401, 1), (2, 1), (3, 1), (7, 1), (11, 1), (15, 1), (17, 0)],
            "behind once": [(0, 0), (1, 0), (-59, 1), (2, 1), (3, 1), (7, 1), (11, 1), (15, 1), (17, 0)],
            "a weekly job": [(0, 0), (7, 1), (14, 1), (21, 0), (28, 0), (35, 0)],
            "off for three weeks, twice": [(0, 0), (1, 0), (22, 1), (23, 1), (30, 1), (37, 0), (58, 0), (59, 0)],
            "many a day": [(0, 0), (0.1, 0), (0.1, 0), (0.2, 0)]}
    for name, steps in runs.items():
        for kind in ("bash", "python"):
            note = tmp_path / kind / name.replace(" ", "-").replace(",", "") / "clock"
            for day, skip in steps:
                now = int(t0 + day * DAY)
                if kind == "bash":
                    rc = subprocess.run(["bash", "-c", f"date() {{ echo {now}; }}\n{BM.CLOCK_BASH}\nbm_clock_steady \"$1\"", "x", str(note)]).returncode
                else:
                    with monkeypatch.context() as m:
                        m.setattr(BM.time, "time", lambda now=now: now + 0.5)
                        rc = int(not BM.clock_steady(note))
                assert bool(rc) == bool(skip), (name, kind, day, rc)
            last = note.read_text()
            assert last.split()[0] == str(now)
        assert len({(tmp_path / k / name.replace(" ", "-").replace(",", "") / "clock").read_text() for k in ("bash", "python")}) == 1, name
    for torn in ("", "\0\0\0", "12 x"):      # (what a power cut leaves: not trusted once, then fine)
        note.write_text(torn)
        assert not BM.clock_steady(note) and len(note.read_text().split()) == 4
        note.write_text(torn)
        assert subprocess.run(["bash", "-c", BM.CLOCK_BASH + '\nbm_clock_steady "$1"', "x", str(note)]).returncode == 1


@pytest.mark.parametrize("mode,tool", [("oneway", "rclone"), ("oneway", "rsync"), ("copy", "rclone"), ("copy", "rsync"), ("bisync", "rclone")])
def test_kept_copies_survive_one_run_with_a_wrong_clock(tmp_path, monkeypatch, mode, tool):
    _needs(tool)
    if mode == "bisync":
        _two_way()
    s = Sync(tmp_path, monkeypatch, mode, tool, files=5)
    off = shifted_clock(tmp_path, s.script)
    assert s.run() == 0, s.out
    kept = s.b.parent / KEPT / s.b.name if mode == "bisync" else s.b / KEPT
    tag = BM.sync_job_tag(s.job)
    new, old = (kept / f"{time.strftime('%Y-%m-%d', time.localtime(time.time() - d * DAY))}_010203-{tag}" for d in (3, 200))
    for d in (new, old):
        d.mkdir(parents=True)
        (d / "f").write_text("only copy")
    (off).write_text("400")
    s.run()
    assert new.exists() and "the date jumped" in s.log()
    off.write_text("0")
    assert s.run() == 0 and new.exists()
    # (two weeks later everything is as before: what's past its days goes)
    for f in BM.sync_status_files(s.job, "clock.*"):
        n, g, p, h = f.read_text().split()
        f.write_text(f"{n} {g} {p} {int(time.time()) - 1}\n")
    assert s.run() == 0 and new.exists() and not old.exists()


@pytest.mark.parametrize("fs", ["zfs", "btrfs"])
def test_snapshots_survive_one_run_with_a_wrong_clock(tmp_path, monkeypatch, fs):
    monkeypatch.setattr(BM, "SNAPSHOT_CLOCK_DIR", tmp_path / "clock")
    b = tmp_path / "bin"
    b.mkdir()
    dest = tmp_path / "snaps"
    dest.mkdir()
    sh = BM._snapshot_script({"name": "s", "fs": fs, "target": "tank/d" if fs == "zfs" else str(tmp_path), "dest_dir": str(dest), "keep": 100, "max_days": 60})
    sh = sh.replace('bm_enter_root_dir "$DEST" 755', 'cd "$DEST"')      # (no root here)
    sh = re.sub(r"^bm_outbox\(\)", "bm_outbox_real()", sh, flags=re.M).replace("snap_fail()", "bm_outbox() { :; }\nsnap_fail()", 1)
    p = tmp_path / "s.sh"
    p.write_text("#!/bin/bash\nexport PATH=\"" + f"{b}:$PATH\"\n" + sh.split("\n", 1)[1])
    off = shifted_clock(tmp_path, p)
    now, names = int(time.time()), []
    for d in range(30, 0, -1):
        names.append("auto-s-" + time.strftime("%Y-%m-%d_%H%M%S", time.localtime(now - d * DAY)))
    if fs == "zfs":
        (b / "zfs").write_text(Path(__file__).with_name("fake_zfs.py").read_text())
        (tmp_path / "z").write_text(json.dumps({"txg": 30, "ds": {"tank/d": {"snaps": [
            {"n": n, "creation": now - (30 - i) * DAY, "txg": i, "guid": i, "holds": []} for i, n in enumerate(names)], "marks": [], "written": 0}}}))
        count = lambda: len(json.loads((tmp_path / "z").read_text())["ds"]["tank/d"]["snaps"])  # noqa: E731
    else:
        (b / "btrfs").write_text('#!/bin/bash\ncase "$2" in snapshot) mkdir "${@: -1}" ;; delete) rmdir "${@: -1}" ;; esac\n')
        for n in names:
            (dest / n).mkdir()
        count = lambda: len(list(dest.iterdir()))  # noqa: E731
    for x in b.iterdir():
        x.chmod(0o755)
    env = {**os.environ, "ZSTATE": str(tmp_path / "z")}

    def run(*a):
        r = subprocess.run(["bash", str(p), *a], capture_output=True, text=True, env=env, timeout=120)
        assert r.returncode == 0, r.stdout + r.stderr
        return r.stdout
    run("--prune-only")
    assert count() == 30
    off.write_text("400")
    assert "jumped" in run("--prune-only") and count() == 30
    off.write_text("0")
    run("--prune-only")
    assert count() == 30
    f = tmp_path / "clock" / "s"
    f.write_text(f"{now + 40 * DAY - 60} {DAY} 0 0\n")      # (forty ordinary days later: the limit works)
    off.write_text("40")
    run("--prune-only")
    assert count() < 30


def test_a_held_restic_snapshot_stays_when_the_date_jumped(tmp_path):
    (tmp_path / "restic").write_text('#!/bin/bash\n[[ "$*" == *snapshots* ]] && { echo \'[{"id":"abc","tags":["bm-held","bm-until-20200101"]}]\'; exit; }\necho "$*" >> "$LOGF"\n')
    (tmp_path / "restic").chmod(0o755)
    def run(clock):
        return subprocess.run(["bash", "-c", f'REPOS=(); DESTS=()\n{BM.NET_MOUNTS_BASH}\nBM_CLOCK={clock}; bm_release_held t due'], capture_output=True, text=True,
                              env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "LOGF": str(tmp_path / "l")}).stdout.split()
    assert run(1) == ["0", "1"] and run(2) == ["0", "1"] and not (tmp_path / "l").exists()
    assert run(0) == ["1", "0"]


def test_every_run_of_restic_and_a_plan_notes_its_date(tmp_path, monkeypatch):
    """(the rule is worth nothing when the note is only made on the day the clock is wrong)"""
    from test_round8_backrest_root import plan_of
    job = {"name": "j", "source": str(tmp_path), "repo": str(tmp_path / "r"), "password_file": str(tmp_path / "p")}
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a, **k: (True, ""))
    assert BM.generate_restic_backup_files(job, {"restic_jobs": [job]})[0]
    sh = (BM.SCRIPTS_DIR / "restic-backup-j.sh").read_text()
    plan = BM.br_script(plan_of())
    for t in (sh, plan):
        assert subprocess.run(["bash", "-n"], input=t, text=True).returncode == 0
        assert re.search(r'^ *(BM_CLOCK=0; )?bm_clock_steady "', t, re.M)


def test_the_apps_own_clean_ups_wait_too(tmp_path, monkeypatch):
    monkeypatch.setattr(BM, "CLOCK_NOTE", tmp_path / "clock")
    monkeypatch.setattr(BM, "TRASH_DIR", tmp_path / "trash")
    old = tmp_path / "trash" / "x"
    old.mkdir(parents=True)
    monkeypatch.setattr(BM, "trash_items", lambda: [{"dir": str(old), "when": time.time() - 40 * DAY}] if old.exists() else [])
    BM.CLOCK_NOTE.write_text(f"{int(time.time()) - 400 * DAY} {DAY} 0 0\n")
    assert BM.trash_purge("30") == 0 and old.exists()
    assert BM.trash_purge("30", asked=True) == 1 and not old.exists()
    old.mkdir()
    BM.CLOCK_NOTE.write_text(f"{int(time.time()) - DAY} {DAY} 0 0\n")
    assert BM.trash_purge("30") == 1


def test_the_daily_clean_up_scripts_wait_too_and_are_renewed(tmp_path, monkeypatch):
    """Both scripts run for real; ones written by an earlier version get the rule with the rewrite."""
    for n in ("SCRIPTS_DIR", "SYSTEMD_USER_DIR", "TRASH_DIR", "COMPOSE_HISTORY_DIR"):
        monkeypatch.setattr(BM, n, tmp_path / n)
        (tmp_path / n).mkdir()
    monkeypatch.setattr(BM, "CLOCK_NOTE", tmp_path / "clock")
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a, **k: (True, ""))
    monkeypatch.setattr(BM, "regenerate_alert_scripts", lambda *a: [])
    monkeypatch.setattr(BM, "fh_dir", lambda *a: tmp_path / "fh")
    stored = tmp_path / "fh" / "v" / "20200101-000000-0123456789"
    stored.parent.mkdir(parents=True)
    gone = tmp_path / "TRASH_DIR" / "old"
    scripts = [tmp_path / "SCRIPTS_DIR" / f"{n}.sh" for n in (BM.TRASH_TIMER, BM.FH_CLEAN_TIMER)]
    for s in scripts:
        s.write_text("old")
    notes = BM.rewrite_all_job_files({"syncs": [], "trash_keep": "30", "settings_format": BM.SETTINGS_FORMAT,
                                      "file_history": {"copies": "days", "copies_days": 30}}, False)
    assert not any(n.startswith("⚠️") for n in notes), notes
    for script, old in zip(scripts, (gone, stored)):
        old.mkdir() if old is gone else old.write_text("x")
        for since, there in ((400, True), (1, False)):
            os.utime(old, (time.time() - 90 * DAY,) * 2)
            BM.CLOCK_NOTE.write_text(f"{int(time.time()) - since * DAY} {DAY} 0 0\n")
            assert subprocess.run(["bash", str(script)]).returncode == 0
            assert old.exists() == there, (script.name, since)


# ---------- removing a sync ends its run ----------
def _runs(s: Sync) -> subprocess.Popen:
    p = subprocess.Popen(["bash", str(s.script), "--x"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=s.env, start_new_session=True)
    end = time.time() + 60
    while time.time() < end and not big_started(s):
        assert p.poll() is None, s.log()
        time.sleep(0.05)
    return p


def big_started(s: Sync) -> bool:
    return any(x.is_file() for x in s.b.rglob("*big*"))


@pytest.mark.parametrize("mode,tool", [("copy", "rsync"), ("oneway", "rclone"), ("bisync", "rclone")])
def test_removing_a_sync_ends_the_run_that_is_going_on(tmp_path, monkeypatch, quiet, mode, tool):
    _needs(tool)
    if mode == "bisync":
        _two_way()
    s = Sync(tmp_path, monkeypatch, mode, tool, files=3, bwlimit=1)
    for i in range(12):
        (s.a / f"big{i}").write_bytes(os.urandom(1_500_000))
    p = _runs(s)
    try:
        st = {"syncs": [s.job]}
        kids = BM.process_tree(p.pid)
        ok, notes = BM.take_down_sync_job(st, s.job)
        assert ok and not any(n.startswith(BM.SYNC_STILL_RUNS) for n in notes), notes
        assert p.wait(timeout=5) != 0
        assert not [k for k in kids if Path(f"/proc/{k}").exists()]
        n = len(list(s.b.rglob("*")))
        time.sleep(1.5)
        assert len(list(s.b.rglob("*"))) == n, "it went on copying"
        assert not BM.sync_status_files(s.job, "last")      # (and wrote nothing down after its notes were cleared)
    finally:
        if p.poll() is None:
            os.killpg(p.pid, signal.SIGKILL)


def test_a_run_that_wont_stop_is_said_and_nothing_is_wiped(tmp_path, monkeypatch, quiet):
    import types
    script = tmp_path / "s.sh"
    script.write_text("#!/bin/bash\ntrap '' TERM\necho up > \"$0.up\"\nwhile :; do sleep 0.2; done\n")
    viewer = subprocess.Popen(["tail", "-f", str(script)], stdout=subprocess.DEVNULL)      # (somebody reads it: never ended)
    p = subprocess.Popen(["bash", str(script), "--cron"], start_new_session=True)
    try:
        while not Path(f"{script}.up").exists():
            time.sleep(0.05)
        job = {"id": "w", "label": "w", "source": "/a", "dest": "far:x", "mode": "oneway", "trigger": "manual", "script_path": str(script)}
        assert BM.sync_run_pids(job) == [p.pid]
        said = BM.stop_sync_run(job, seconds=0.5)
        assert said.startswith(BM.SYNC_STILL_RUNS) and viewer.poll() is None
        monkeypatch.setattr(BM, "take_down_sync_job", lambda st, j: (True, [said]))
        ran, res = [], []
        a = types.SimpleNamespace(state={"syncs": []}, refresh_all=lambda: None, set_status=lambda t: None,
                                  _result=lambda *x: res.append(x), _run_terminal_steps=lambda *x: ran.append(x) or True,
                                  push_screen=lambda modal, then: then({"w0": True, "confirm": "w"}))
        BM.BackupManagerApp._wipe_dialog(a, job, {"far:x": {"size": "1", "problem": "", "others": []}})
        assert not ran and res and res[0][1] is False and "nothing was wiped" in res[0][2]
    finally:
        viewer.kill()
        os.killpg(p.pid, signal.SIGKILL)
        viewer.wait()
        p.wait()


# ---------- the port for the live progress ----------
@pytest.mark.parametrize("mode", ["oneway", "copy", "bisync"])
def test_a_port_in_use_that_nobody_answers_on(tmp_path, monkeypatch, mode):
    _two_way() if mode == "bisync" else _needs("rclone")
    s = Sync(tmp_path, monkeypatch, mode, files=3)
    import hashlib
    port = 21000 + int(hashlib.md5(f"{s.a}|{s.b}".encode()).hexdigest()[:6], 16) % 10000
    with socket.socket() as taken:
        try:
            taken.bind(("127.0.0.1", port))      # (like an outgoing connection: in use, and nobody listens)
        except OSError:
            pytest.skip("that port is in use here")
        assert s.run() == 0, s.out + s.log()
        assert (s.b / "d0" / "f0000").exists() and "goes on without it" in s.log()
        assert f"127.0.0.1:{port}" in s.log()
    (s.a / "new").write_text("x")
    log = len(s.log())
    assert s.run() == 0 and (s.b / "new").exists() and "goes on without it" not in s.log()[log:]


def test_the_progress_is_still_there_to_read(tmp_path, monkeypatch):
    _needs("rclone")
    s = Sync(tmp_path, monkeypatch, "oneway", files=3, bwlimit=1)
    for i in range(6):
        (s.a / f"big{i}").write_bytes(os.urandom(1_500_000))
    p = _runs(s)
    try:
        end, seen = time.time() + 20, None
        while time.time() < end and not (seen and seen["rc_ok"]):
            seen = next((j for j in BM.get_active_sync_jobs() if j["source"] == str(s.a)), seen)
            time.sleep(0.1)
        assert seen and seen["rc_ok"] and int(seen["rc_addr"].rsplit(":", 1)[1]) < 32768
    finally:
        os.killpg(p.pid, signal.SIGTERM)
        p.wait(timeout=30)
    assert all(21000 <= BM._free_local_port() < 31000 for _ in range(20))


# ---------- syncs in a chain after a power cut ----------
CRASHED = "reboot   system boot  6.8 2026-12-17T08:00:00+00:00\nreboot   system boot  6.8 2026-12-17T07:00:00+00:00\nshutdown system down  6.8 2026-12-01T07:00:00+00:00"
CLEAN = "reboot   system boot  6.8 2026-12-17T08:00:00+00:00\nshutdown system down  6.8 2026-12-17T07:59:00+00:00\nreboot   system boot  6.8 2026-12-17T07:00:00+00:00"


def went_off(tmp_path: Path, jobs: list, how: str) -> None:
    """How this computer went off last, as `last` tells it."""
    BM.SYNC_STATUS_DIR.mkdir(parents=True, exist_ok=True)
    b = tmp_path / "lastbin"
    if not b.exists():
        b.mkdir()
        for j in jobs:
            p = Path(j["script_path"])
            assert 'export PATH="' in p.read_text()
            p.write_text(p.read_text().replace('export PATH="', f'export PATH="{b}:'))
    (b / "last").write_text(f"#!/bin/bash\ncat <<'E'\n{how}\nE\n")
    (b / "last").chmod(0o755)


def test_the_next_sync_of_a_chain_waits_until_the_first_put_it_right(tmp_path, monkeypatch, quiet):
    _needs("rclone")
    for n in ("SYNC_STATUS_DIR", "SYNC_LOGS_DIR"):     # (its own: a home where it ran before kept its day-old "waits" note
        monkeypatch.setattr(BM, n, tmp_path / n)     # and its "waited a day" line, 2026-12-22)
    a, b, c = (tmp_path / x for x in "abc")
    for d in (a, b, c):
        d.mkdir()
        assert BM.ensure_sync_marker(str(d))[0]
    (a / "f").write_bytes(b"good data" * 500)
    jobs = [{"id": f"chain{n}", "source": str(x), "dest": str(y), "mode": m, "tool": t, "trigger": "manual"}
            for n, (x, y, m, t) in enumerate(((a, b, "oneway", "rclone"), (b, c, "copy", "rsync" if shutil.which("rsync") else "rclone")))]
    st = {"syncs": jobs}
    for j in jobs:
        assert BM.apply_sync_job(st, j)[0]
    went_off(tmp_path, jobs, CRASHED)
    env = {**os.environ, "HUB_LOCK_SETTLE": "0", "BM_LOOK_WAIT": "0"}
    run = lambda j: subprocess.run(["bash", j["script_path"]], capture_output=True, text=True, env=env, timeout=120)  # noqa: E731
    assert run(jobs[0]).returncode == 0
    # the power cut: B's new file is all zeros with its right size and date, and the note of that run is still there
    t = (a / "f").stat()
    (b / "f").write_bytes(bytes(t.st_size))
    os.utime(b / "f", ns=(t.st_mtime_ns, t.st_mtime_ns))
    pair = BM.hashlib.md5(f"{a}|{b}".encode()).hexdigest()[:12]
    note = BM.SYNC_STATUS_DIR / f"chain0.writing.{pair}"
    note.write_text(f"{int(time.time()) - 60} other-boot\n{b}\n")
    r = run(jobs[1])
    assert r.returncode == 15 and "chain0" in r.stderr and not (c / "f").exists()
    assert "waits for sync chain0" in BM.sync_last_run(jobs[1])
    assert run(jobs[0]).returncode == 0 and (b / "f").read_bytes() == (a / "f").read_bytes()
    assert run(jobs[1]).returncode == 0 and (c / "f").read_bytes() == (a / "f").read_bytes()
    assert not BM.sync_status_files(jobs[1], "waits")
    # never for ever: the first one doesn't run any more (paused, removed). After a day it goes on, and says so once
    note.write_text(f"{int(time.time()) - 60} other-boot\n{b}\n")
    assert run(jobs[1]).returncode == 15
    w = BM.sync_status_files(jobs[1], "waits")[0]
    os.utime(w, (time.time() - DAY - 5,) * 2)
    assert run(jobs[1]).returncode == 0 and run(jobs[1]).returncode == 0
    log = "".join(p.read_text(errors="replace") for p in BM.SYNC_LOGS_DIR.glob("sync-*.log"))
    assert log.count("This sync waited a day for it") == 1
    # a place it has nothing to do with, or a run of this very start of the computer: no waiting
    w.unlink()
    note.write_text(f"{int(time.time())} other-boot\n{tmp_path}/bb\n")
    assert run(jobs[1]).returncode == 0
    note.write_text(f"{int(time.time())} {Path('/proc/sys/kernel/random/boot_id').read_text().strip()}\n{b}\n")
    assert run(jobs[1]).returncode == 0
    # stopped by you (or by the shutdown), and the computer was shut down as it should be: nothing is damaged, nobody waits a day
    note.write_text(f"{int(time.time()) - 60} other-boot\n{b}\n")
    went_off(tmp_path, jobs, CLEAN)
    assert run(jobs[1]).returncode == 0
    note.write_text(f"{int(time.time()) - 60} failed \n{b}\n")      # (its disk refused it: that has nothing to do with the shutdown)
    assert run(jobs[1]).returncode == 15
    note.unlink()


@pytest.mark.parametrize("kind", ["two two-way syncs with a folder in common", "a copy each way"])
def test_a_circle_of_syncs_doesnt_wait_for_itself(tmp_path, monkeypatch, quiet, kind):
    """Both were cut off, and each reads where the other writes: one goes first, the other after it (the notes are the script's own)."""
    two = kind.startswith("two")
    _two_way() if two else _needs("rclone")
    d = [tmp_path / x for x in "xyz"]
    for x in d:
        x.mkdir()
        assert BM.ensure_sync_marker(str(x))[0]
    (d[0] / "f").write_text("1")
    pairs = [(d[0], d[1]), (d[1], d[2])] if two else [(d[0], d[1]), (d[1], d[0])]
    jobs = [{"id": f"tw{n}", "source": str(a), "dest": str(b), "mode": "bisync" if two else "copy", "tool": "rclone", "trigger": "manual"}
            for n, (a, b) in enumerate(pairs)]
    for j in jobs:
        assert BM.apply_sync_job({"syncs": jobs}, j)[0]
    went_off(tmp_path, jobs, CRASHED)
    for j, (a, b) in zip(jobs, pairs):
        pair = BM.hashlib.md5(f"{a}|{b}".encode()).hexdigest()[:12]
        fn = re.search(r"^bm_note_places\(\) \{.*?^\}", Path(j["script_path"]).read_text(), re.S | re.M).group(0)
        places = subprocess.run(["bash", "-c", f'{fn}\nbm_note_places'], capture_output=True, text=True,
                                env={**os.environ, "SOURCE": str(a), "DEST": str(b), "SYNC_MODE": j["mode"]}).stdout
        assert places.count("\n") == (4 if two else 2)
        (BM.SYNC_STATUS_DIR / f"{j['id']}.writing.{pair}").write_text(f"{int(time.time()) - 60} other-boot\n{places}")
    env = {**os.environ, "HUB_LOCK_SETTLE": "0", "HUB_LOCK_WAIT": "0", "BM_LOOK_WAIT": "0"}
    run = lambda j: subprocess.run(["bash", j["script_path"]], capture_output=True, text=True, env=env, timeout=120)  # noqa: E731
    assert run(jobs[1]).returncode == 15
    r = run(jobs[0])
    assert r.returncode == 0, r.stderr
    r = run(jobs[1])
    assert r.returncode == 0 and all((x / "f").exists() for x in (d if two else d[:2])), r.stderr


def test_two_syncs_into_one_folder_both_cut_off_are_no_circle(tmp_path, monkeypatch, quiet):
    """A to B and B to C, both cut off: the second still waits, whatever their names are."""
    _needs("rclone")
    a, b, c = (tmp_path / x for x in "abc")
    for x in (a, b, c):
        x.mkdir()
        assert BM.ensure_sync_marker(str(x))[0]
    jobs = [{"id": i, "source": str(x), "dest": str(y), "mode": "copy", "tool": "rclone", "trigger": "manual"} for i, x, y in (("zfirst", a, b), ("asecond", b, c))]
    for j in jobs:
        assert BM.apply_sync_job({"syncs": jobs}, j)[0]
    went_off(tmp_path, jobs, CRASHED)
    for j in jobs:
        pair = BM.hashlib.md5(f"{j['source']}|{j['dest']}".encode()).hexdigest()[:12]
        (BM.SYNC_STATUS_DIR / f"{j['id']}.writing.{pair}").write_text(f"{int(time.time()) - 60} other-boot\n{j['dest']}\n<{j['source']}\n")
    env = {**os.environ, "BM_LOOK_WAIT": "0"}
    rc = [subprocess.run(["bash", jobs[n]["script_path"]], capture_output=True, env=env, timeout=120).returncode for n in (1, 0, 1)]
    assert rc == [15, 0, 0]


def test_remote_settings_that_cant_be_read_arent_far_away(tmp_path, monkeypatch):
    conf = tmp_path / "rclone.conf"
    conf.write_text("[al]\ntype = alias\nremote = /home/alex\n")
    monkeypatch.setattr(BM, "rclone_config_path", lambda: conf)
    monkeypatch.setattr(BM, "_run_quiet", lambda *a, **k: (124, ""))      # (rclone didn't answer)
    assert BM.remote_folders("al:x") is None
    conf.write_text("")
    assert BM.remote_folders("al:x") == []
    # (an alias of an alias with settings of its own: rclone follows those, not the ones under that name)
    assert BM.remote_folders("w:", {"w": {"type": "alias", "remote": "al,remote=/etc:"}, "al": {"type": "alias", "remote": "/srv/x"}}) is None


def test_a_clock_some_hours_back_holds_nothing(tmp_path, monkeypatch):
    """A computer that also runs Windows starts with its clock some hours wrong, again and again: nothing would ever be cleared."""
    for kind in ("bash", "python"):
        note = tmp_path / kind
        for n in range(6):
            now = int(1_800_000_000 + n * DAY - (n % 2) * 7 * 3600 - (n % 2) * DAY)
            if kind == "bash":
                ok = subprocess.run(["bash", "-c", f"date() {{ echo {now}; }}\n{BM.CLOCK_BASH}\nbm_clock_steady \"$1\"", "x", str(note)]).returncode == 0
            else:
                with monkeypatch.context() as m:
                    m.setattr(BM.time, "time", lambda now=now: now)
                    ok = BM.clock_steady(note)
            assert ok, (kind, n)


@pytest.mark.parametrize("mode", ["oneway", "copy", "bisync"])
def test_a_full_disk_waits_in_the_run_that_sees_the_jump(tmp_path, monkeypatch, mode):
    """"Clear all at once" goes by the date too: with a wrong one today's kept copies went as well."""
    _needs("rclone")
    if mode == "bisync":
        _two_way()
    s = Sync(tmp_path, monkeypatch, mode, files=5)
    s.script.write_text(re.sub(r'(?m)^KEEP_LOW="\w*"', 'KEEP_LOW="clear"', s.script.read_text()))
    off = shifted_clock(tmp_path, s.script)
    (off.parent / "df").write_text('#!/bin/bash\necho "Avail Use%"\necho "9000000000 95%"\n')      # (nearly full, with room for the run)
    (off.parent / "df").chmod(0o755)
    assert s.run() == 0, s.out
    kept = s.b.parent / KEPT / s.b.name if mode == "bisync" else s.b / KEPT
    today = kept / f"{time.strftime('%Y-%m-%d')}_000001-{BM.sync_job_tag(s.job)}"
    today.mkdir(parents=True)
    off.write_text("400")
    s.run()
    assert "the date jumped" in s.log() and today.exists(), s.out


@pytest.mark.parametrize("mode", ["oneway", "copy", "bisync"])
def test_a_skipped_name_with_a_tab_is_really_left_out(tmp_path, monkeypatch, mode):
    """rclone matches a TAB in a name by a stand-in (␉): a skip line with the TAB itself matched nothing, so the folder was
    copied all the same — and what the other side had under that name was deleted by a mirror."""
    _two_way() if mode == "bisync" else _needs("rclone")
    tab = "my\tprivate"
    s = Sync(tmp_path, monkeypatch, mode, files=5, skip=[tab, "*\t.log"])
    (s.a / tab).mkdir()
    (s.a / tab / "secret").write_text("stays here")
    (s.a / "x\t.log").write_text("stays here")
    (s.a / "d0" / "with\ttab").write_text("goes along")      # (a name with a TAB that isn't skipped)
    if mode == "oneway":
        (s.b / tab).mkdir()
        (s.b / tab / "only-here").write_text("not the mirror's business")
    assert s.run() == 0, s.log()[-2000:]
    assert not (s.b / tab / "secret").exists() and not (s.b / "x\t.log").exists()
    assert (s.b / "d0" / "with\ttab").read_text() == "goes along"
    if mode == "oneway":
        assert (s.b / tab / "only-here").exists()


def test_the_watcher_knows_the_name_as_it_is_on_the_disk(tmp_path):
    """The watcher (inotifywait) sees the TAB itself, never rclone's stand-in."""
    rx = BM.watch_exclude_regex({"id": "w", "source": str(tmp_path), "dest": "far:x", "mode": "oneway", "skip": ["my\tprivate"]})
    assert "my\tprivate" in rx and "␉" not in rx
    # (rsync takes names as they are)
    assert "my\tprivate" in BM.skip_patterns({"skip": ["my\tprivate"], "tool": "rsync"})


@pytest.mark.parametrize("locale", ["C", "C.UTF-8"])
def test_the_name_rclone_goes_by_is_the_same_in_bash_and_python(locale):
    """A drive mounted inside the folder is found and left out by the script itself (bm_rclone_name)."""
    src = BM.render_sync_script({"syncs": []}, {"id": "n", "source": "/a", "dest": "/b", "mode": "oneway", "trigger": "manual"})
    fn = re.search(r"^bm_rclone_name\(\) \{.*?^\}$", src, re.M | re.S).group(0)
    for name in ["plain name", "Müsik ␉ \\[x\\]", "a\tb", "".join(map(chr, [*range(1, 10), *range(11, 32), 127])) + "é\t"]:
        got = subprocess.run(["bash", "-c", fn + '\nbm_rclone_name "$1"', "_", name], capture_output=True,
                             env={"PATH": os.environ["PATH"], "LC_ALL": locale}, check=True).stdout.decode()
        assert got == BM.rclone_filter_name(name)


def test_an_existing_mirror_is_told_about_the_new_stop(monkeypatch):
    """The stop at half the files is on for mirrors from before too: said when they're rewritten, with where to change it."""
    monkeypatch.setattr(BM, "regenerate_alert_scripts", lambda *a: [])
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a, **k: (True, ""))
    s = {"source": "/a", "dest": "/b"}
    st = {"settings_format": 43, "syncs": [
        {**s, "id": "a", "label": "dumps", "mode": "oneway"}, {**s, "id": "b", "label": "chosen", "mode": "oneway", "max_delete_pct": 25},
        {**s, "id": "c", "label": "nolimit", "mode": "oneway", "max_delete": 0}, {**s, "id": "d", "label": "copying", "mode": "copy"},
        {**s, "id": "e", "label": "both", "mode": "bisync"}]}
    said = [n for n in BM.format_change_notes(st, 43) if "more than 50%" in n]
    assert len(said) == 1 and "dumps" in said[0] and "Advanced" in said[0]
    assert not any(x in said[0] for x in ("chosen", "nolimit", "copying", "both"))
    assert not [n for n in BM.format_change_notes(st, BM.SETTINGS_FORMAT) if "50%" in n]


@pytest.mark.parametrize("tool", ["rclone", "rsync"])
def test_files_that_rotate_are_held_with_where_to_change_it(tmp_path, monkeypatch, tool):
    """Every file replaced by a newer one, each day: held each time, and the message never said which setting does it."""
    _needs(tool)
    s = Sync(tmp_path, monkeypatch, "oneway", tool=tool, files=24)
    def next_day(n):
        for f in [p for p in s.a.rglob("*") if p.is_file() and p.name[0] != "."]:
            f.unlink()
        for i in range(24):
            (s.a / f"dump-{n}-{i:02}").write_text(f"{n} {i}")
    assert s.run() == 0, s.log()[-2000:]
    next_day(1)
    assert s.run() == 7 and "more than 50%" in s.log() and "Edit › Advanced" in s.log()
    assert len([p for p in s.b.rglob("f*") if p.is_file()]) == 24       # (nothing deleted)
    s.job["max_delete_pct"] = 0                                         # changed as it says: it runs by itself again
    ok, err = BM.apply_sync_job({"syncs": [s.job], "restic_jobs": [], "backup_jobs": [], "backrest_jobs": []}, s.job)
    assert ok, err
    for q in s.held():
        q.unlink()
    for n in (2, 3):
        next_day(n)
        assert s.run() == 0, s.log()[-2000:]
        assert {p.name for p in s.b.glob("dump-*")} == {f"dump-{n}-{i:02}" for i in range(24)}
