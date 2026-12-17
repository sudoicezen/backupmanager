"""Review round 9: the restore script and the app's restores - a restore that was cut off, and /etc/fstab lines that lean on another mount."""
import hashlib
import json
import os
import shutil
import socket
import subprocess
import time
from pathlib import Path

import pytest
from conftest import load_bm
from test_round8_restore_kit import _Computer, _helper, _needs

BM = load_bm()
os.environ.setdefault("KOPIA_CHECK_FOR_UPDATES", "false")


# ---------- a restore of the script, cut off in the middle of a file ----------
def _backup(tmp, engine, repo, src):
    """src, backed up with the real tool, and its job."""
    env = {**os.environ, "HOME": str(tmp / "h2"), "RESTIC_PASSWORD": "pw", "BORG_PASSPHRASE": "pw", "KOPIA_PASSWORD": "pw"}
    run = lambda *a: subprocess.run([str(x) for x in a], env=env, check=True, capture_output=True, timeout=200)        # noqa: E731
    (tmp / "pw").write_text("pw\n")
    if engine == "restic":
        run("restic", "-r", repo, "init")
        run("restic", "-r", repo, "backup", "--tag", "j", "--host", "pc", src)
    elif engine == "borg":
        run("borg", "init", "-e", "repokey", repo)
        run("borg", "create", f"{repo}::j-2026-12-01T01:00:00", src)
    elif engine == "kopia":
        repo.mkdir()
        cfg = tmp / f"home/.config/backupmanager/kopia/j--main-{hashlib.sha256(str(repo).encode()).hexdigest()[:12]}.config"
        cfg.parent.mkdir(parents=True)
        run("kopia", "--config-file", cfg, "repository", "create", "filesystem", "--path", repo, "--cache-directory", tmp / "cache")
        run("kopia", "--config-file", cfg, "snapshot", "create", src)
    else:
        repo.mkdir()
        run("tar", "-czf", repo / "j-2026-12-01_01-00-00.tar.gz", "-C", src.parent, src.name)
    return {"name": "j", "engine": engine, "repo": str(repo), "sources": [str(tmp / "home/Docs")], "password_file": str(tmp / "pw")}


@pytest.mark.parametrize("engine", ["tar", "borg", "kopia", "restic", "oldrestic"])
def test_a_file_brought_back_in_part_is_not_there(tmp_path, engine):
    """Its name was enough: the half file was "whole", its job was turned on, and a mirror put it over the good copy."""
    tool = engine.replace("old", "")
    _needs(tool)
    docs = tmp_path / "home/Docs"
    # (kopia goes by the folder's path, the others get it from another user name's: nothing is restored to / here)
    src = docs if tool == "kopia" else tmp_path / "old/Docs"
    src.mkdir(parents=True)
    big = os.urandom(300000)
    (src / "video.bin").write_bytes(big)
    (src / "video.bin").chmod(0o444)
    (src / "sub").mkdir()
    (src / "sub/b.txt").write_text("b")
    for p in (src / "sub/b.txt", src / "video.bin"):
        os.utime(p, (1.7e9, 1.7e9))
    (src / "mine.txt").write_text("as backed up")
    (src / "link").symlink_to("elsewhere")
    job = _backup(tmp_path, tool, tmp_path / "repo", src)
    shutil.rmtree(src)
    docs.mkdir(parents=True, exist_ok=True)
    (docs / "mine.txt").write_text("my newer text")
    (docs / "link").symlink_to("mine.txt")
    mirror = {"id": "m", "source": str(docs), "dest": str(tmp_path / "copy"), "tool": "rsync", "mode": "oneway"}
    (tmp_path / "copy").mkdir()
    D = _helper(tmp_path, {"restic_jobs" if tool == "restic" else "backup_jobs": [job], "syncs": [mirror]}, host=socket.gethostname() if tool == "borg" else "pc")
    man = tmp_path / "w/x/manifest.json"
    if tool != "kopia":
        man.write_text(json.dumps({**json.loads(man.read_text()), "home": str(tmp_path / "old"), "files": [
            {"cat": "app", "path": "~/.config/backupmanager/state.json", "member": "files/0"}]}))
    env = {"KIT_OLD_RESTIC": "1" if engine == "oldrestic" else "0"}
    key, real = f"{tool}:j", shutil.which(tool)
    assert D("check", key)[0] == "part"
    # the tool is killed with everything that started it, while it writes
    word = {"tar": "--strip-components", "borg": "extract"}.get(tool, "restore")
    stub = tmp_path / "sbin" / tool
    stub.write_text(f"""#!/bin/bash
case " $* " in *" {word}"*) ;; *) exec {real} "$@" ;; esac
{real} "$@" >/dev/null
f=$(find {docs} -name video.bin | head -n 1); chmod 600 "$f"; dd if="$f" of="$f.half" bs=100000 count=1 2>/dev/null; cat "$f.half" > "$f"; rm "$f.half"
kill -9 0
""")
    stub.chmod(0o755)
    with pytest.raises(AssertionError):
        D("bring", key, pre=["setsid", "-w"], **env)
    stub.unlink()
    notes = docs.parent / ".config/backupmanager/restoring"
    half = next(docs.rglob("video.bin"))
    assert half.stat().st_size == 100000 and list(notes.glob("*.json"))

    out = D("check", key)
    # (an older restic writes beside the folder first: nothing half is ever under its own name there)
    assert out[0] == "part" and ("only brought back in part" in "\n".join(out)) == (engine != "oldrestic"), out
    if half.parent == docs and shutil.which("rsync"):
        shutil.copytree(docs, tmp_path / "copy", dirs_exist_ok=True)
        assert D("check", "sync:m")[0] == "half"        # (a mirror would put it over the good copy)

    # what you wrote there since (or it looks like that) is yours: never replaced, only said
    beat = next(notes.glob("*.beat"))
    lo, hi = map(float, beat.read_text().split())
    beat.write_text(f"{lo - 5000} {hi - 5000}\n")
    out = D("check", key)
    # (sub/b.txt has the backup's date and changed later than that: a date proves nothing, so it's brought again)
    assert engine == "oldrestic" or "have a look at them: video.bin" in "\n".join(out) and "(sub/b.txt)" in "\n".join(out), out
    beat.write_text(f"{lo} {hi}\n")
    assert D("check", key)[0] == "part"

    D("bring", key, **env)
    assert (docs / "video.bin").read_bytes() == big and (docs / "sub/b.txt").read_text() == "b"
    assert (docs / "mine.txt").read_text() == "my newer text" and os.readlink(docs / "link") == "mine.txt"
    assert D("check", key) == ["ok", f"whole: {docs}"] and not list(notes.iterdir())
    assert sorted(p.name for p in docs.iterdir()) == ["link", "mine.txt", "sub", "video.bin"]


@pytest.mark.parametrize("mode,trigger", [("oneway", "cron-user"), ("bisync", "cron-user"), ("oneway", "cron-root")])
def test_a_syncs_own_half_file_is_brought_again(tmp_path, mode, trigger):
    """rclone before 1.63 (Ubuntu 24.04, Debian 12) writes right under the file's name. Cut off, the half file was the newer one: "whole", and the mirror
    would have put it over the good copy."""
    _needs("rclone")
    src, cp = tmp_path / "home/My Docs", tmp_path / "copy"
    src.mkdir(parents=True)
    (cp / "sub").mkdir(parents=True)
    good = os.urandom(400000)
    for p in (cp / "sub/v.bin", cp / "new.bin", cp / "a"):
        p.write_bytes(good if p.suffix else b"a")
        os.utime(p, (1.7e9, 1.7e9))
    shutil.copy2(cp / "a", src / "a")
    (src / "new.bin").write_text("an older one")
    os.utime(src / "new.bin", (1.6e9, 1.6e9))
    D = _helper(tmp_path, {"syncs": [{"id": "m", "source": str(src), "dest": str(cp), "tool": "rclone", "mode": mode, "trigger": trigger}]})
    if mode == "bisync":
        f = tmp_path / f"home/.config/backupmanager/bisync-initialized/bisync_{hashlib.md5(f'{src}|{cp}'.encode()).hexdigest()}.init"
        f.parent.mkdir(parents=True)
        f.write_text("")
    assert D("check", "sync:m")[0] == "part"
    real, stub = shutil.which("rclone"), tmp_path / "sbin/rclone"
    stub.write_text(f"""#!/bin/bash
case " $* " in *--dry-run*) exec {real} "$@" ;; *" copy "*) ;; *) exec {real} "$@" ;; esac
mkdir -p "{src}/sub"; head -c 100000 "{cp}/sub/v.bin" > "{src}/sub/v.bin"
kill -9 0
""")
    stub.chmod(0o755)
    with pytest.raises(AssertionError):
        D("bring", "sync:m", pre=["setsid", "-w"])
    stub.unlink()
    assert (src / "sub/v.bin").stat().st_size == 100000
    out = D("check", "sync:m")
    assert out[0] == "part" and "only brought back in part" in "\n".join(out), out
    D("bring", "sync:m")
    assert (src / "sub/v.bin").read_bytes() == good and D("check", "sync:m")[0] == "ok"
    assert (src / "new.bin").read_bytes() == (good if mode == "oneway" else b"an older one")
    assert (src / ".backupmanager-kept/replaced-S/sub/v.bin").stat().st_size == 100000 and not list((tmp_path / "home/.config/backupmanager/restoring").iterdir())


def test_notes_inside_a_backup_of_the_home_folder_are_not_missing(tmp_path):
    """Backed up while a restore was going on: its note was "missing" here, came back, went again - and the job stayed paused for ever."""
    _needs("tar")
    home = tmp_path / "home"
    notes = home / ".config/backupmanager/restoring"
    (notes / "app").mkdir(parents=True)
    (home / "x").write_text("x")
    (home / ".config/backupmanager/state.json").write_text("{}")
    (notes / "app/1.json").write_text("{}")
    now = time.time()
    (notes / "1-999999999.json").write_text(json.dumps({"key": "tar:j", "dir": str(home), "names": ["x"], "root": False, "stamps": False, "ok": []}))
    (notes / "1-999999999.beat").write_text(f"{now - 500} {now - 400}\n")
    job = {**_backup(tmp_path, "tar", tmp_path / "repo", home), "sources": [str(home)]}
    shutil.rmtree(notes)
    (home / "x").unlink()
    D = _helper(tmp_path, {"backup_jobs": [job]})
    assert D("check", "tar:j")[0] == "part"
    D("bring", "tar:j")
    assert (home / "x").read_text() == "x" and D("check", "tar:j") == ["ok", f"whole: {home}"]


def test_kopia_never_replaces_a_link_of_yours(tmp_path):
    """The app's "only restore missing files" put a link that points somewhere else now back to where it was."""
    _needs("kopia")
    src = tmp_path / "home/Docs"
    src.mkdir(parents=True)
    (src / "link").symlink_to("old")
    (src / "a").write_text("a")
    job = _backup(tmp_path, "kopia", tmp_path / "repo", src)
    cfg = next((tmp_path / "home/.config/backupmanager/kopia").glob("*.config"))
    env = {"KOPIA_CONFIG_PATH": str(cfg), "KOPIA_PASSWORD": "pw"}
    snap = json.loads(subprocess.run(["kopia", "snapshot", "list", "--json"], env={**os.environ, **env, "HOME": str(tmp_path / "h2")}, capture_output=True, check=True).stdout)[0]
    (src / "link").unlink()
    (src / "link").symlink_to("new")
    (src / "a").unlink()
    cmd, e = BM.snap_restore_cmd({"kind": "kopia", "envd": env}, {"id": snap["id"], "root": snap["rootEntry"]["obj"], "paths": job["sources"]}, None, str(src), True, "never")
    r = subprocess.run(cmd, env={**e, "HOME": str(tmp_path / "h2")}, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and os.readlink(src / "link") == "new" and (src / "a").read_text() == "a", r.stdout[-800:]


def test_a_half_file_touched_since_is_kept_beside(tmp_path):
    _needs("tar")
    docs = tmp_path / "home/Docs"
    docs.mkdir(parents=True)
    (docs / "a").write_text("whole")
    job = _backup(tmp_path, "tar", tmp_path / "repo", docs)
    D = _helper(tmp_path, {"backup_jobs": [job]})
    (docs / "a").write_text("wh")
    notes = docs.parent / ".config/backupmanager/restoring"
    notes.mkdir(parents=True)
    now = time.time()
    (notes / "1-999999999.json").write_text(json.dumps({"key": "tar:j", "dir": str(docs), "names": ["a"], "root": False, "stamps": False, "ok": []}))
    (notes / "1-999999999.beat").write_text(f"{now - 500} {now - 30}\n")
    assert D("check", "tar:j")[0] in ("part", "empty")
    D("bring", "tar:j")
    assert (docs / "a").read_text() == "whole" and (docs / "a.before-restore-S").read_text() == "wh" and not list(notes.iterdir())
    # "it's fine as it is" ends it too
    (docs / "a").write_text("wh")
    now = time.time()
    (notes / "2-999999999.json").write_text(json.dumps({"key": "tar:j", "dir": str(docs), "names": ["a"], "root": True, "stamps": False, "ok": []}))
    (notes / "2-999999999.beat").write_text(f"{now - 500} {now}\n")
    assert D("check", "tar:j")[0] == "part"
    D("fine", "tar:j")
    assert D("check", "tar:j")[0] == "ok"


def test_an_error_while_bringing_back_never_turns_the_job_on(tmp_path):
    """A full disk in the middle of a file: the error was shown, the look right after it said "whole", and the job went on."""
    _needs("tar")
    src = tmp_path / "s/Docs"
    src.mkdir(parents=True)
    (src / "video.bin").write_bytes(b"x" * 200000)
    (src / "a").write_text("a")
    job = _backup(tmp_path, "tar", tmp_path / "repo", src)
    c = _Computer(tmp_path, {"backup_jobs": [{**job, "schedule": "daily"}]}, units=["tar-backup-j.timer"])
    docs = c.home / "Docs"
    docs.mkdir()
    (docs / "a").write_text("a")
    real = shutil.which("tar")
    c.stub("tar", f"""case " $* " in *" --strip-components"*) ;; *) exec {real} "$@" ;; esac
{real} "$@"; truncate -s 70000 {docs}/video.bin; touch -d 2024-01-01 {docs}/video.bin; echo "tar: video.bin: Cannot write: No space left on device" >&2; exit 2""", log=False)
    r = c.run("--yes", "--data")
    assert "enable --now tar-backup-j.timer" not in c.asked() and "1 job(s) are PAUSED" in r.stdout and "No space left" in r.stdout, r.stdout[-3000:]
    assert "1 job(s) are paused" in r.stdout and "are set up again." not in r.stdout, r.stdout[-1500:]
    (c.bin / "tar").unlink()
    r = c.run("--yes", "--data")
    assert "enable --now tar-backup-j.timer" in c.asked() and (docs / "video.bin").stat().st_size == 200000, r.stdout[-3000:]
    assert "Your backups, syncs and mounts are set up again." in r.stdout, r.stdout[-1500:]


# ---------- /etc/fstab ----------
def _fstab(tmp_path, old, mounts=""):
    """The script, with a mount that knows only these places. → (computer, its output, fstab, the places asked for)"""
    c = _Computer(tmp_path, {}, fstab=old, fstab_now="UUID=1 / ext4 defaults 0 1\n")
    c.stub("mount", f'for m in {mounts or "none"}; do [ "$1" = "$m" ] && exit 0; done; exit 32')
    r = c.run("--yes")
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr
    return r.stdout, c.fstab.read_text(), [x.split(" ", 1)[1] for x in c.asked().splitlines() if x.startswith("mount ")]


def test_a_mount_that_fails_never_stays_in_fstab(tmp_path):
    """A bind mount, a pool, a ZFS dataset or a disk image that isn't there: its line stayed, and the next start ended in emergency mode."""
    t = tmp_path / "m"
    (tmp_path / "data").mkdir()
    out, now, asked = _fstab(tmp_path, f"""UUID=dead-beef {t}/disk1 ext4 defaults 0 2
{t}/disk1/media {t}/media none bind 0 0
{t}/disk* {t}/pool fuse.mergerfs defaults,allow_other 0 0
tank/data {t}/tank zfs defaults 0 0
{t}/disk.img {t}/img ext4 loop 0 0
nas:/share {t}/nas nfs defaults 0 0
/nowhere/x {t}/soft none bind,nofail 0 0
{tmp_path}/data {t}/good\\040one none bind 0 0
{t}/nas/a {t}/a none bind 0 0
""", f'"{t}/good one"')
    lines = [x.split()[1].rsplit("/", 1)[1] for x in now.splitlines() if x and not x.startswith("#")]
    assert lines == ["", "nas", "soft", "good\\040one"], now
    # (made of a drive that's away, or of a share that couldn't be mounted: not even tried — an empty folder would be mounted)
    assert asked == [f"{t}/{x}" for x in ("tank", "img", "nas", "soft", "good one")], asked
    assert now.startswith("UUID=1 / ext4 defaults 0 1\n")
    end = out.split("== Done ==")[1]
    assert "not all of it" in end and f"{t}/tank couldn't be mounted" in end and "3 line(s) of the old" in end, end
    gen = "/usr/lib/systemd/system-generators/systemd-fstab-generator"
    if os.access(gen, os.X_OK):      # (what systemd itself makes of the file that's left)
        g = tmp_path / "gen"
        for x in "abc":
            (g / x).mkdir(parents=True)
        subprocess.run([gen, *(str(g / x) for x in "abc")], env={**os.environ, "SYSTEMD_FSTAB": str(tmp_path / "fstab-here")}, capture_output=True, timeout=30)
        assert not any(w in str(p) for p in g.rglob("local-fs.target.requires/*") for w in ("tank", "img", "media", "pool"))


def test_what_a_mount_is_made_of_comes_first(tmp_path):
    t = tmp_path / "m"
    out, now, asked = _fstab(tmp_path, f"{t}/a/sub {t}/b none bind 0 0\nnas:/x {t}/a/in nfs ro 0 0\nnas:/y {t}/a nfs ro 0 0\n", f"{t}/a {t}/a/in {t}/b")
    assert asked == [f"{t}/a", f"{t}/b", f"{t}/a/in"], asked
    assert "Your backups, syncs and mounts are set up again." in out


def test_a_drive_thats_mounted_by_hand_is_no_trouble(tmp_path):
    """Debian's own line for the CD drive: nothing in it, or none there."""
    out, now, _ = _fstab(tmp_path, f"/dev/no-such0 {tmp_path}/m/cd0 udf,iso9660 user,noauto 0 0\n{tmp_path} {tmp_path}/m/cd1 iso9660 noauto,user 0 0\n")
    assert "Your backups, syncs and mounts are set up again." in out and "m/cd1" in now and "m/cd0" not in now, out[-900:]


def test_a_place_in_use_only_gets_what_will_work(tmp_path):
    """Not mounted now, so nothing says whether it can be: a line whose folder isn't there isn't kept for the next start."""
    D = _helper(tmp_path, {})
    ready = lambda how, line, *bad: D("ready", how, line, *bad, prog="h.py") == ["yes"]        # noqa: E731
    assert ready("later", "tmpfs /tmp tmpfs defaults 0 0") and ready("later", "nas:/l /var/log nfs defaults 0 0")
    assert not ready("later", f"{tmp_path}/no /var/log none bind 0 0") and ready("later", f"{tmp_path} /var/log none bind 0 0")
    assert not ready("later", f"{tmp_path} /var/log none bind 0 0", str(tmp_path))
    assert not ready("later", "nopool9/x /var/log zfs defaults 0 0")
    assert not ready("add", "/mnt/a=RW:/mnt/d* /pool fuse.mergerfs x 0 0", "/mnt/d3") and ready("add", "/mnt/a=RW:/mnt/d* /pool fuse.mergerfs x 0 0", "/mnt")is False
    assert ready("add", "/mnt/disk10/x /y none bind 0 0", "/mnt/disk1")


def test_the_end_says_what_was_skipped(tmp_path):
    c = _Computer(tmp_path, {}, units=["backupmanager-x.timer"])
    out, _rc = c.talk(("Put back", "n"))
    assert "not to put the files back" in out and "set up again" not in out.lower(), out[-800:]
    out, _rc = c.talk(("Turn on the timers", "n"))
    assert "nothing was turned on (you chose that)" in out and "mounts are set up again" not in out, out[-800:]
    c.stub("systemctl", 'case "$*" in *is-enabled*|*"enable --now"*) exit 1;; esac')
    r = c.run("--yes")
    assert "backupmanager-x.timer couldn't be started" in r.stdout.split("== Done ==")[1], r.stdout[-800:]
    c.stub("systemctl", 'case "$*" in *is-enabled*) exit 1;; esac')
    assert "Your backups, syncs and mounts are set up again." in c.run("--yes").stdout


@pytest.mark.parametrize("spec,typ,opts,asks", [
    ("{t}/no", "none", "bind", True), ("{t}", "none", "bind", False), ("{t}/no", "none", "bind,nofail", False), ("{t}/no.img", "ext4", "loop", True),
    ("{t}/no1:{t}/no2", "fuse.mergerfs", "defaults", True), ("{t}/no*", "fuse.mergerfs", "defaults", True), ("{t}=RW:{t}/no", "fuse.mergerfs", "defaults", False),
    ("nopool9/x", "zfs", "defaults", True), ("//nas/x", "cifs", "ro", False), ("nas:/x", "nfs", "ro", False), ("tmpfs", "tmpfs", "defaults", False),
    ("UUID=dead-beef", "ext4", "defaults", True), ("/dev/no-such", "ext4", "defaults", True), ("overlay", "overlay", "lowerdir=/x", False)])
def test_the_apps_fstab_page_asks_about_all_of_them(tmp_path, monkeypatch, spec, typ, opts, asks):
    monkeypatch.setattr(BM, "_run_quiet", lambda cmd, **k: (1, "cannot open 'nopool9/x': dataset does not exist"))
    why = BM.fstab_source_problem({"spec": spec.format(t=tmp_path), "file": "/mnt/x", "type": typ, "options": opts})
    assert bool(why) == asks, why


# ---------- the app's own restores ----------
def test_a_note_goes_when_the_restore_ended_well(tmp_path, monkeypatch):
    monkeypatch.setattr(BM, "RESTORE_NOTES_DIR", tmp_path / "notes")
    monkeypatch.setattr(BM, "TASKS_DIR", tmp_path / "tasks")
    a, b, d = str(tmp_path / "out/a"), str(tmp_path / "out/b"), tmp_path / "out/a/d"
    d.mkdir(parents=True)
    Path(b).mkdir()
    BM.restore_note(["x"], [a], True)
    assert BM.restore_unfinished([str(d)]) and BM.restore_unfinished([str(tmp_path)]) and not BM.restore_unfinished([b])
    BM.restore_note_done(["x"], False)
    assert BM.restore_unfinished([a])
    BM.restore_note(["x"], [a], True)          # (the same one again, never started: the repository was busy)
    BM.restore_note_done(["x"], False, started=False)
    assert BM.restore_unfinished([a])
    BM.restore_note(["y"], [b], True)
    BM.restore_note_done(["y"], False, started=False)
    assert not BM.restore_unfinished([b])
    BM.restore_note(["never"], [a], False)     # (only missing files: nothing half is put right by that)
    BM.restore_note_done(["never"], True)
    assert BM.restore_unfinished([a])
    BM.restore_note(["z"], [str(tmp_path / "out")], True)      # (it went on after the app was closed, and ended well)
    t = tmp_path / "tasks/1"
    t.mkdir(parents=True)
    (t / "meta.json").write_text(json.dumps({"slug": f"{BM.RESTORE_SLUG}-{BM.restore_note_id(['z'])}"}))
    (t / "rc").write_text("0\n")
    assert not BM.restore_unfinished([a]) and not list((tmp_path / "notes").iterdir())
    BM.restore_note(["x"], [a], True)
    shutil.rmtree(a)
    assert not BM.restore_unfinished([a])


@pytest.mark.parametrize("kind", ["tar", "kopia", "restic", "restic-mine"])
async def test_never_replace_asks_after_a_restore_that_was_cut_off(tmp_path, monkeypatch, kind):
    """"Only restore missing files" went by names: the half file stayed, and it ended "done"."""
    monkeypatch.setattr(BM, "RESTORE_NOTES_DIR", tmp_path / "notes")
    src, out = tmp_path / "src/Docs", tmp_path / "out"
    src.mkdir(parents=True)
    (src / "video.bin").write_bytes(b"x" * 100000)
    snap = {"id": "j-2026-12-01_01-00-00.tar.gz", "short_id": "1", "time": "2026-12-01T01:00:00", "paths": [str(src)], "root": "k1"}
    (tmp_path / "repo").mkdir()
    subprocess.run(["tar", "-czf", str(tmp_path / "repo" / snap["id"]), "-C", str(src.parent), "Docs"], check=True)
    ctx = {"kind": kind.split("-")[0], "repo": str(tmp_path / "repo"), "name": "j", "label": "j", "sources": [str(src)], "tar_base": str(src.parent), "envd": {},
           "env": {}, "sudo": kind == "restic-mine", "maps": [], "flags": [], "filter": [], "pass_file": str(tmp_path / "pw")}
    monkeypatch.setattr(BM, "restic_version", lambda *a: (0, 18, 0))
    app = BM.BackupManagerApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.pause(0.3)
        forms, menus, runs, ends = [], [], [], [(1, "cut off")]
        monkeypatch.setattr(app, "push_screen", lambda m, cb=None, *a, **k: forms.append((m, cb)))
        monkeypatch.setattr(app, "_menu_fns", lambda t, items, *a, **k: menus.append((t, items)))
        monkeypatch.setattr(app, "_prime_sudo", lambda *a, **k: True)

        async def fake(title, cmd, *a, **k):
            runs.append(cmd)
            return ends[-1]
        monkeypatch.setattr(app, "_run_backup_with_progress", fake)

        async def restore(how):
            n = len(runs) + len(menus)
            app._snapshot_restore(ctx, snap, None, True)
            forms.pop()[1]({"where": "folder", "target": str(out), "overwrite": how, "override": False, "mine": True})
            for _ in range(100):
                await pilot.pause(0.05)
                if len(runs) + len(menus) > n:
                    break
            await pilot.pause(0.1)
        await restore("replace" if kind in ("tar", "kopia") else "if-changed")
        assert len(runs) == 1 and not menus
        (out / str(src)[1:]).mkdir(parents=True)
        (out / str(src)[1:] / "video.bin").write_bytes(b"x" * 20)
        await restore("never")
        assert len(runs) == 1 and len(menus) == 1 and "didn't finish" in menus[0][0], menus
        for label, fn in menus.pop()[1][1:2]:       # (leave them: it goes on as chosen)
            fn()
            await pilot.pause(0.4)
        assert len(runs) == 2 and any(w in " ".join(runs[1]) for w in ("skip-old-files", "no-overwrite-files", "--overwrite never")), runs[1]
        await restore("never")
        ends.append((0, ""))
        menus.pop()[1][0][1]()                      # (the first choice: replace them)
        await pilot.pause(0.4)
        assert len(runs) == 3 and not any(w in " ".join(runs[2]) for w in ("skip-old-files", "no-overwrite-files", "--overwrite never")), runs[2]
        if kind == "tar":
            subprocess.run(runs[2], check=True, capture_output=True, timeout=60)
            assert (out / str(src)[1:] / "video.bin").stat().st_size == 100000
        await restore("never")                      # (it ended well: nothing to ask any more)
        assert len(runs) == 4 and not menus and not list((tmp_path / "notes").glob("*.json"))


def test_you_looked_is_not_asked_again(tmp_path, monkeypatch):
    """A restore that can't end well (one file it may not write) asked at every later restore into that place, whatever you answered."""
    monkeypatch.setattr(BM, "RESTORE_NOTES_DIR", tmp_path / "notes")
    monkeypatch.setattr(BM, "TASKS_DIR", tmp_path / "tasks")
    out = tmp_path / "out"
    (out / "a").mkdir(parents=True)
    BM.restore_note(["x"], [str(out / "a")], True)
    BM.restore_note(["runs"], [str(out / "a")], True)
    t = tmp_path / "tasks/1"
    t.mkdir(parents=True)
    (t / "meta.json").write_text(json.dumps({"slug": f"{BM.RESTORE_SLUG}-{BM.restore_note_id(['runs'])}", "start": time.time()}))
    BM.restore_looked([str(out)])
    assert [f.stem for f in (tmp_path / "notes").iterdir()] == [BM.restore_note_id(["runs"])]      # (that one may still leave a half file)


def test_an_old_task_that_ended_well_takes_its_note_along(tmp_path, monkeypatch):
    """Opened again after weeks: the task was cleared away first, and its restore counted as unfinished for ever."""
    monkeypatch.setattr(BM, "RESTORE_NOTES_DIR", tmp_path / "notes")
    monkeypatch.setattr(BM, "TASKS_DIR", tmp_path / "tasks")
    (tmp_path / "a").mkdir()
    BM.restore_note(["z"], [str(tmp_path / "a")], False)
    note = next((tmp_path / "notes").iterdir())
    note.write_text(json.dumps({**json.loads(note.read_text()), "when": time.time() - 40 * 86400}))
    t = tmp_path / "tasks/1"
    t.mkdir(parents=True)
    (t / "meta.json").write_text(json.dumps({"slug": f"{BM.RESTORE_SLUG}-{note.stem}"}))
    (t / "rc").write_text("0\n")
    for p in (t / "rc", t):
        os.utime(p, (time.time() - 39 * 86400,) * 2)
    BM.tasks_cleanup()
    assert not t.exists() and not BM.restore_unfinished([str(tmp_path / "a")])


async def test_replace_if_they_differ_reads_the_files_after_a_cut_off_restore(tmp_path, monkeypatch):
    """restic gives a file its full size first, and its date even when reading it went wrong: by size and date alone it counted as the same."""
    monkeypatch.setattr(BM, "RESTORE_NOTES_DIR", tmp_path / "notes")
    monkeypatch.setattr(BM, "restic_version", lambda *a: (0, 18, 0))
    ctx = {"kind": "restic", "repo": str(tmp_path / "repo"), "name": "j", "label": "j", "env": {}, "sudo": False, "maps": [], "flags": [], "filter": [],
           "pass_file": str(tmp_path / "pw")}
    app = BM.BackupManagerApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.pause(0.3)
        forms, runs = [], []
        monkeypatch.setattr(app, "push_screen", lambda m, cb=None, *a, **k: forms.append(cb))

        async def fake(title, cmd, *a, **k):
            runs.append(" ".join(cmd))
            return (1, "cut off") if len(runs) == 1 else (0, "")
        monkeypatch.setattr(app, "_run_backup_with_progress", fake)
        (tmp_path / "out/d").mkdir(parents=True)
        for n in (1, 2, 3):
            app._snapshot_restore(ctx, {"id": "s1", "short_id": "s1", "time": "2026-12-01T01:00:00", "paths": ["/d"]}, None, True)
            forms.pop()({"where": "folder", "target": str(tmp_path / "out"), "overwrite": "if-changed", "override": False})
            for _ in range(100):
                await pilot.pause(0.05)
                if len(runs) == n:
                    break
            await pilot.pause(0.1)
        assert ["--overwrite always" in r for r in runs] == [False, True, False], runs


def test_a_note_stays_while_its_drive_is_away(tmp_path, monkeypatch):
    """The drive unplugged in the middle of a restore: the files "weren't there", so the note went, and nothing was asked once it was back."""
    monkeypatch.setattr(BM, "RESTORE_NOTES_DIR", tmp_path / "notes")
    monkeypatch.setattr(BM, "TASKS_DIR", tmp_path / "tasks")
    usb, on, real = tmp_path / "usb", [True], os.path.ismount
    monkeypatch.setattr(BM.os.path, "ismount", lambda p: on[0] if str(p) == str(usb) else real(p))
    (usb / "out").mkdir(parents=True)
    BM.restore_note(["x"], [str(usb / "out/d")], True)
    on[0] = False
    shutil.rmtree(usb)
    assert BM.restore_unfinished([str(usb / "out")])
    on[0] = True
    (usb / "out/d").mkdir(parents=True)
    assert BM.restore_unfinished([str(usb / "out")])
    shutil.rmtree(usb / "out/d")
    assert not BM.restore_unfinished([str(usb / "out")])
    note = next((tmp_path / "notes").iterdir())      # (kept a while: a restore that has only just started made nothing yet)
    note.write_text(json.dumps({**json.loads(note.read_text()), "when": time.time() - 3600}))
    assert not BM.restore_unfinished([str(usb / "out")]) and not note.exists()


def test_the_scripts_note_stays_while_its_drive_is_away(tmp_path):
    """Another job's folder brought back meanwhile: nothing of the first one could be seen, so its note went and its half file counted as whole."""
    _needs("tar")
    jobs = []
    for n in "ab":
        d = tmp_path / f"{n}/home/D{n}"
        d.mkdir(parents=True)
        (d / "f").write_text("whole")
        (tmp_path / n / "home").joinpath("x").write_text("")
        j = _backup(tmp_path / n, "tar", tmp_path / n / "repo", d)
        os.rename(tmp_path / n / "repo/j-2026-12-01_01-00-00.tar.gz", tmp_path / n / f"repo/{n}-2026-12-01_01-00-00.tar.gz")
        jobs.append({**j, "name": n, "sources": [str(d)]})
    D = _helper(tmp_path, {"backup_jobs": jobs})
    a, b = (Path(j["sources"][0]) for j in jobs)
    now, notes = time.time(), tmp_path / "home/.config/backupmanager/restoring"
    notes.mkdir(parents=True)
    (notes / "1-999999999.json").write_text(json.dumps({"key": "tar:a", "dir": str(a), "names": ["f"], "root": False, "stamps": False, "ok": []}))
    (notes / "1-999999999.beat").write_text(f"{now - 500} {now + 500}\n")
    (a / "f").write_text("wh")
    os.rename(a, tmp_path / "unplugged")
    (b / "f").unlink()
    assert D("check", "tar:b")[0] == "empty"
    D("bring", "tar:b")
    assert (b / "f").read_text() == "whole"
    os.rename(tmp_path / "unplugged", a)
    assert D("check", "tar:a")[0] == "part"


def test_notes_of_a_restore_stay_out_of_the_config_backup(tmp_path, monkeypatch):
    f = BM.CONFIG_DIR / "restoring/app/x.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("{}")
    try:
        assert not [x for x in BM.collect_config_files(BM.load_state()) if "/restoring/" in str(x.get("path", x))]
    finally:
        shutil.rmtree(BM.CONFIG_DIR / "restoring")
