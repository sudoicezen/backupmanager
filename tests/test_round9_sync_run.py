"""Round 9: a drive that drops out while a run goes on. Its mount goes, the empty mount folder stays — here: the folder is
moved away and an empty one is put in its place, which is what every path shows after that. Generated scripts, real tools."""
import os
import re
import shlex
import shutil
import subprocess
import time
from pathlib import Path

import pytest
from conftest import load_bm
from test_round8_backrest_root import Run, folder, plan_of

BM = load_bm()
KEPT = ".backupmanager-kept"


def _needs(*tools: str) -> None:
    for t in tools:
        if not shutil.which(t):
            pytest.skip(f"needs {t}")


def _two_way() -> None:
    _needs("rclone")
    m = re.search(r"v(\d+)\.(\d+)", subprocess.run(["rclone", "version"], capture_output=True, text=True).stdout)
    if not m or (int(m[1]), int(m[2])) < (1, 66):
        pytest.skip("needs rclone 1.66+")


def _stand_in(tmp_path, script: Path | None, tool: str, body: str) -> None:
    """`tool` first on the script's PATH: BODY, then the real one ($REAL; `pull FOLDER` pulls its drive, once)."""
    b = tmp_path / "bin"
    b.mkdir(exist_ok=True)
    (b / tool).write_text(f'#!/bin/bash\nREAL={shlex.quote(str(shutil.which(tool)))}\n'
                          f'pull() {{ [[ -e "$1.disk" ]] && return 1; mv -- "$1" "$1.disk" && mkdir -- "$1"; }}\n{body}\nexec "$REAL" "$@"\n')
    (b / tool).chmod(0o755)
    if script is None:
        return
    t = script.read_text()
    assert 'export PATH="' in t
    script.write_text(t.replace('export PATH="', f'export PATH="{b}:'))


class Sync:
    def __init__(self, tmp_path, monkeypatch, mode: str, tool: str = "rclone", files: int = 300, **more) -> None:
        _needs(tool)      # (one of GitHub's groups has no rclone)
        monkeypatch.setattr(BM, "run_systemctl_user", lambda *a, **k: (True, ""))
        self.a, self.b = tmp_path / "a", tmp_path / "b"
        for d in (self.a, self.b):
            d.mkdir()
            assert BM.ensure_sync_marker(str(d))[0]
        for i in range(files):
            p = self.a / f"d{i % 10}" / f"f{i:04}"
            p.parent.mkdir(exist_ok=True)
            p.write_text(f"good {i}")
        self.job = {"id": f"r9{mode}{tool}", "label": "r9", "source": str(self.a), "dest": str(self.b), "mode": mode, "tool": tool,
                    "trigger": "manual", **more}
        ok, err = BM.apply_sync_job({"syncs": [self.job], "restic_jobs": [], "backup_jobs": [], "backrest_jobs": []}, self.job)
        assert ok, err
        self.script = Path(self.job["script_path"])
        # (what other tests with the same job name left: log() reads every log, held() every question)
        for p in [*Path(BM.sync_run_dirs(self.job)["log"]).glob("sync-*.log"), *BM.sync_status_files(self.job, "held.*", "emptied")]:
            p.unlink()
        self.env = {**os.environ, "INVOCATION_ID": "as-on-a-schedule", "HUB_LOCK_SETTLE": "0", "HUB_LOCK_WAIT": "0", "BM_LOOK_WAIT": "0"}

    def run(self, *args: str, **env) -> int:
        r = subprocess.run(["bash", str(self.script), *args], capture_output=True, text=True, errors="replace", timeout=250,
                           env={**self.env, **env})
        self.out = r.stdout + r.stderr
        return r.returncode

    def run_and_pull(self, side: Path, until, *args: str) -> int:
        """Run it slowly, and pull SIDE's drive once UNTIL() is true."""
        p = subprocess.Popen(["bash", str(self.script), *args], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             env={**self.env, "RCLONE_BWLIMIT": "1M"})
        end = time.time() + 100
        while p.poll() is None and not until() and time.time() < end:
            time.sleep(0.005)
        if p.poll() is not None:
            pytest.skip("the run was over before the drive could be pulled")
        side.rename(side.with_name(side.name + ".disk"))
        side.mkdir()
        return p.wait(timeout=200)

    def back(self, side: Path) -> None:
        side.rename(side.with_name(side.name + ".bare"))
        side.with_name(side.name + ".disk").rename(side)
        for f in side.parent.glob("bin/*"):
            f.write_text(f'#!/bin/bash\nexec {shutil.which(f.name)} "$@"\n')

    def big(self, side: Path, what: bytes = b"new!") -> None:
        for i in range(10):
            (side / f"d{i}").mkdir(exist_ok=True)
            (side / f"d{i}" / "big").write_bytes(what + os.urandom(300_000))

    def state(self) -> list[str]:
        return (Path(BM.sync_run_dirs(self.job)["status"]) / f"{self.job['id']}.last").read_text().strip().split("|")

    def held(self) -> list:
        return BM.sync_status_files(self.job, "held.*", "emptied")

    def log(self) -> str:
        return "".join(p.read_text(errors="replace") for p in Path(BM.sync_run_dirs(self.job)["log"]).glob("sync-*.log"))


def tree(d: Path) -> dict:
    return {str(p.relative_to(d)): p.read_bytes() for p in d.rglob("*") if p.is_file() and KEPT not in p.parts and p.name[0] != "."}


def big_there(d: Path):
    return lambda: any(d.glob("d*/*big*")) or any(d.glob("d*/.*big*"))


@pytest.mark.parametrize("keep", [0, 14])
def test_a_source_that_drops_out_never_empties_the_mirror(tmp_path, monkeypatch, keep):
    """rclone's second try listed the empty mount folder and deleted everything: 720 of 720 files, exit 0, "ok"."""
    _needs("rclone")
    s = Sync(tmp_path, monkeypatch, "oneway", keep_deleted_days=keep)
    assert s.run() == 0, s.log()[-2000:]
    s.big(s.a)
    rc = s.run_and_pull(s.a, big_there(s.b))
    assert rc != 0 and s.state()[1] == "error" and "went away while it ran" in s.log(), s.log()[-2500:]
    assert len([n for n in tree(s.b) if "big" not in n]) == 300
    assert "[r9] Finished syncing" not in s.log().split("pulled")[-1].split("went away")[-1]     # (the folder holds other tests' logs too)
    s.back(s.a)
    assert s.run() == 0 and tree(s.a) == tree(s.b), s.log()[-2000:]


@pytest.mark.parametrize("limit", [0, 1000])
@pytest.mark.parametrize("keep", [0, 14])
def test_a_mirror_never_deletes_more_than_it_just_counted(tmp_path, monkeypatch, keep, limit):
    """Gone between the count and the copy: the general limit (or none at all) was all that stood between."""
    _needs("rclone")
    s = Sync(tmp_path, monkeypatch, "oneway", keep_deleted_days=keep)
    s.script.write_text(re.sub(r"(?m)^MAX_DELETE=\d+", f"MAX_DELETE={limit}", s.script.read_text()))
    assert s.run() == 0, s.log()[-2000:]
    _stand_in(tmp_path, s.script, "rclone", f'[[ "$1" == sync && "$*" != *--dry-run* ]] && pull {shlex.quote(str(s.a))}')
    assert s.run() != 0 and s.state()[1] == "error", s.log()[-2000:]
    assert len(tree(s.b)) >= 300 - 45, len(tree(s.b))     # (what was counted, 0, and the little for a folder in use)


def test_an_ordinary_mirror_still_deletes_and_tries_again(tmp_path, monkeypatch):
    """The other way round: deletions, a hiccup on the first try, and a few files more vanishing after the count, all fine."""
    _needs("rclone")
    s = Sync(tmp_path, monkeypatch, "oneway")
    assert s.run() == 0
    for i in range(30):
        (s.a / f"d{i % 10}" / f"f{i:04}").unlink()
    _stand_in(tmp_path, s.script, "rclone", f'''if [[ "$1" == sync && "$*" != *--dry-run* && ! -e {tmp_path}/once ]]; then
    : > {tmp_path}/once; rm -f {s.a}/d0/f0100 {s.a}/d0/f0110; "$REAL" "$@"; exit 5; fi''')
    assert s.run() == 0, s.log()[-2500:]
    assert tree(s.a) == tree(s.b) and len(tree(s.b)) == 268 and "try 2 of 3" in s.log()


def test_a_question_is_never_asked_about_an_empty_mount_folder(tmp_path, monkeypatch):
    """The source gone before the count: "has no files left … approve it in backupmanager" — a yes would empty the mirror."""
    for tool in ("rclone", "rsync"):
        _needs(tool)
    for tool in ("rclone", "rsync"):
        d = tmp_path / tool
        d.mkdir()
        s = Sync(d, monkeypatch, "oneway", tool, files=30)
        assert s.run() == 0, s.log()[-2000:]
        _stand_in(d, s.script, tool, f'[[ "$*" == *--dry-run* || "$*" == *" -n "* ]] && pull {shlex.quote(str(s.a))}')
        rc = s.run()
        assert rc not in (0, 7) and not s.held() and len(tree(s.b)) == 30, (tool, rc, s.log()[-2000:])


@pytest.mark.parametrize("mode,tool", [("oneway", "rclone"), ("copy", "rclone"), ("oneway", "rsync"), ("copy", "rsync"), ("bisync", "rclone")])
def test_a_destination_that_drops_out_is_never_ok(tmp_path, monkeypatch, mode, tool):
    """The rest landed in the bare folder on this computer's own disk, and the run said ok — with every mode and tool."""
    _two_way() if mode == "bisync" else _needs(tool)
    s = Sync(tmp_path, monkeypatch, mode, tool, files=40)
    assert s.run() == 0, s.log()[-2000:]
    s.big(s.a)
    real = {"oneway": "sync", "copy": "copy", "bisync": "bisync"}[mode]
    cond = f'"$1" == {real} && "$*" != *--dry-run*' if tool == "rclone" else '"$*" != *" -n "* && "$*" != *--list-only* && "$*" != *--version*'
    # (the copy is done, and the drive went away just before its end: what rclone and rsync can't see)
    _stand_in(tmp_path, s.script, tool, f'if [[ {cond} ]]; then "$REAL" "$@"; RC=$?; pull {shlex.quote(str(s.b))}; exit $RC; fi')
    assert s.run() not in (0, 3, 7) and s.state()[1] == "error", s.log()[-2500:]
    assert f"Path 2 ({s.b}) went away while it ran" in s.log()


def test_two_way_never_deletes_what_only_the_bare_folder_got(tmp_path, monkeypatch):
    """The saved lists named files the drive never got: the next run deleted them on this computer too."""
    _two_way()
    s = Sync(tmp_path, monkeypatch, "bisync", files=200)
    assert s.run() == 0, s.log()[-2000:]
    time.sleep(1.1)
    s.big(s.a)
    (s.a / "d5" / "f0005").unlink()
    want = tree(s.a)
    assert s.run_and_pull(s.b, big_there(s.b)) != 0 and s.state()[1] == "error", s.log()[-2500:]
    assert s.run() == 3                                        # (not there: skipped, as always)
    s.back(s.b)
    for _ in range(2):
        assert s.run() == 0, s.log()[-2500:]
    assert tree(s.a) == tree(s.b)
    assert {k: v for k, v in tree(s.a).items() if k in want} == want      # (every new file is there)


def test_two_way_keeps_its_state_when_nothing_was_written(tmp_path, monkeypatch):
    """The usual pull: the bare folder can't be written to. The lists are right: a deletion still goes across, no question."""
    _two_way()
    s = Sync(tmp_path, monkeypatch, "bisync", files=60)
    assert s.run() == 0
    time.sleep(1.1)
    (s.a / "d5" / "f0005").unlink()
    _stand_in(tmp_path, s.script, "rclone", f'[[ "$1" == bisync && "$2" == /* ]] && pull {shlex.quote(str(s.b))} && chmod 555 {shlex.quote(str(s.b))} && exit 1')
    assert s.run() not in (0, 3, 7) and "went away while it ran" in s.log(), s.log()[-2000:]
    s.b.chmod(0o755)
    s.back(s.b)
    assert s.run() == 0, s.log()[-2000:]
    assert tree(s.a) == tree(s.b) and len(tree(s.a)) == 59


def test_two_way_doesnt_ask_twice_about_what_was_approved(tmp_path, monkeypatch):
    """Approved deletions, and a side went away in that run: once it was back, "70 of 100 files deleted" was asked again — with
    both sides the same already."""
    _two_way()
    s = Sync(tmp_path, monkeypatch, "bisync", files=100)
    assert s.run() == 0, s.log()[-2000:]
    time.sleep(1.1)
    for i in range(70):
        (s.a / f"d{i % 10}" / f"f{i:04}").unlink()
    assert s.run() == 7 and s.held()
    _stand_in(tmp_path, s.script, "rclone", f'if [[ "$1" == bisync && "$*" == *" --force"* ]]; then "$REAL" "$@"; RC=$?; pull {shlex.quote(str(s.a))}; exit $RC; fi')
    assert s.run("--allow-deletes", "70", str(s.b)) == 108, s.log()[-2000:]
    s.back(s.a)
    for _ in range(2):
        assert s.run() == 0, s.log()[-2500:]
    assert tree(s.a) == tree(s.b) and len(tree(s.a)) == 30


def test_bringing_back_never_empties_the_side_it_repairs(tmp_path, monkeypatch):
    """The good side dropped out: the second try emptied the other one, and the log said "The files are back"."""
    _two_way()
    s = Sync(tmp_path, monkeypatch, "bisync", files=200)
    s.big(s.a)
    assert s.run() == 0, s.log()[-2000:]
    good = tree(s.b)
    for i in range(10):
        (s.a / f"d{i}" / "big").unlink()
    rc = s.run_and_pull(s.b, big_there(s.a), "--bring-back", "1", "2026-12-16_100000", str(s.b))
    assert rc != 0 and "The files are back" not in s.log() and s.state()[1] == "error", s.log()[-2500:]
    assert len([n for n in tree(s.a) if "big" not in n]) == 200
    assert BM.sync_status_files(s.job, "bringing.*")            # (the next run goes on with it)
    s.back(s.b)
    assert s.run() == 0, s.log()[-2500:]
    assert tree(s.a) == tree(s.b) == good and not BM.sync_status_files(s.job, "bringing.*")


def test_a_server_that_doesnt_answer_afterwards_isnt_gone(tmp_path, monkeypatch):
    """Couldn't ask: an error, but the pair's state stays — never every deletion undone for a hiccup of the network."""
    _two_way()
    s = Sync(tmp_path, monkeypatch, "bisync", files=30)
    assert s.run() == 0
    t = s.script.read_text()
    look = "\ncheck_marker_real() {"
    t = t.replace("\ncheck_marker() {", look).replace("\nmarker_word() {", f'''
check_marker() {{ if [[ -e {tmp_path}/off && "$1" == {s.b}* ]]; then MARKER_INFO="no answer"; return 4; fi; check_marker_real "$@"; }}
marker_word() {{''')
    assert look in t and "no answer" in t
    s.script.write_text(t)
    _stand_in(tmp_path, s.script, "rclone", f'if [[ "$1" == bisync && "$2" == /* ]]; then "$REAL" "$@"; RC=$?; : > {tmp_path}/off; exit $RC; fi')
    assert s.run() == 108 and "couldn't be looked at after the run" in s.log(), s.log()[-2000:]
    (tmp_path / "off").unlink()
    assert [p for p in Path(BM.sync_run_dirs(s.job)["bisync"]).glob("bisync_*.init") if p.name in {x.name for x in BM.sync_baselines({}, s.job)}]


# --- backups: every engine, and Backrest plans native, imported and in the old saved shape ------------------------------------------

ENGINES = {   # what each tool does when the drive is gone under it: restic makes its folders
    # again; tar's archive is under its name, and then it goes
    "restic": ("restic", '[[ " $* " == *" backup "* ]] && pull "$D" && { mkdir -p "$D/repo/data/00"; echo x > "$D/repo/data/00/x"; echo "snapshot 0123abcd saved"; exit 0; }'),
    "borg": ("borg", '[[ " $* " == *" create "* ]] && pull "$D" && { mkdir -p "$D/repo/data"; echo x > "$D/repo/data/1"; exit 0; }'),
    "kopia": ("kopia", '[[ "$*" == *"snapshot create"* ]] && pull "$D" && { mkdir -p "$D/repo/p"; echo x > "$D/repo/p/1"; exit 0; }'),
    "tar": ("mv", '[[ "$*" == *.partial* && "$*" != *pwcheck* && ! -e "$D.disk" ]] && { "$REAL" "$@"; pull "$D"; mkdir -p "$D/repo"; exit 0; }'),
}


@pytest.mark.parametrize("crumb", [True, False])
@pytest.mark.parametrize("engine", list(ENGINES))
def test_a_backup_into_a_bare_mount_folder_never_counts(tmp_path, monkeypatch, engine, crumb):
    """"Completed … Backed up to 1 of 1", nothing on the drive — and a breadcrumb written into the bare folder, so that the next
    run took it for the right drive. Without a breadcrumb of before, the disk the folder is on tells."""
    tool, body = ENGINES[engine]
    _needs(engine)
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a, **k: (True, ""))
    src, mnt, pw = tmp_path / "data", tmp_path / "mnt", tmp_path / "pw"
    src.mkdir()
    (src / "a").write_text("a")
    assert BM.ensure_sync_marker(str(src))[0]
    (mnt / "repo").mkdir(parents=True)
    pw.write_text("pw-123\n")
    pw.chmod(0o600)
    job = {"name": "r9" + engine + str(int(crumb)), "source": str(src), "sources": [str(src)], "password_file": str(pw), "repo": str(mnt / "repo"),
           "keep_daily": 7, "keep_weekly": 4, "keep_monthly": 6, "keep_last": 3, "schedule": "daily"}
    st = {"restic_jobs": [], "backup_jobs": [], "backrest_jobs": [], "syncs": []}
    if engine == "restic":
        st["restic_jobs"] = [job]
        BM.generate_restic_backup_files(job, st)
    else:
        job["engine"] = engine
        st["backup_jobs"] = [job]
        BM.generate_engine_backup_files(job, st)
    script = BM.SCRIPTS_DIR / f"{engine}-backup-{job['name']}.sh"
    run = lambda: subprocess.run(["bash", str(script)], capture_output=True, text=True, timeout=250,     # noqa: E731
                                 env={**os.environ, "BM_MANUAL": "1", "BM_LOOK_WAIT": "0", "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}"})
    r = run()
    assert r.returncode == 0 and "Backed up to 1 of 1" in r.stdout, r.stdout[-2000:] + r.stderr[-1000:]
    note = mnt / "repo" / BM.CRUMB_NAME
    disk = f'D={shlex.quote(str(mnt))}; '
    if not crumb or engine == "kopia":     # (never written there: an old job's place, a folder that couldn't take one; Kopia has none)
        note.unlink(missing_ok=True)
        for c in job.get("crumbs") or []:
            (BM.CRUMB_STATE_DIR / f"{c['id']}.seen").unlink(missing_ok=True)
        # (stat's answer for the bare folder: another disk, as it is with a real mount)
        _stand_in(tmp_path, None, "stat", f'[[ -e {shlex.quote(str(mnt))}.disk && "$*" == *"%d -- "{shlex.quote(str(mnt))}* ]] && echo 999999 && exit 0')
    else:
        assert note.exists()
    _stand_in(tmp_path, None, tool, disk + body)
    r = run()
    assert (tmp_path / "mnt.disk").exists(), "the drive was never pulled"
    assert r.returncode == 1 and "Backed up to 0 of 1" in r.stdout and "went away while the backup ran" in r.stdout, r.stdout[-2500:]
    assert not note.exists(), "a breadcrumb in the bare folder: the next run would take it for the drive"
    assert "pruning old" not in r.stdout and "Applying retention" not in r.stdout
    # (and once it's back, it's all as before)
    mnt.rename(tmp_path / "mnt.bare")
    (tmp_path / "mnt.disk").rename(mnt)
    (tmp_path / "bin" / tool).unlink()
    (tmp_path / "bin" / "stat").unlink(missing_ok=True)
    r = run()
    assert r.returncode == 0 and "Backed up to 1 of 1" in r.stdout, r.stdout[-2000:]


@pytest.mark.parametrize("auto", [True, False])
def test_a_share_mounted_again_by_its_automount_point_isnt_gone(tmp_path, auto):
    """x-systemd.automount: unmounted while nobody used it, mounted again at the next access with another number — the same place.
    Without an automount point, another number means another disk."""
    d = tmp_path / "my nas"
    d.mkdir()
    point = str(d).replace(" ", "\\x20")
    mounts = "printf '%s\\n' " + shlex.quote(point) if auto else ":"
    body = f"""
stat() {{ echo "$N"; }}
findmnt() {{ case "$*" in *"-t autofs"*) {mounts} ;; *) printf '%s autofs\\n%s cifs\\n' {shlex.quote(point)} {shlex.quote(point)} ;; esac; }}
N=64; bm_dest_note {shlex.quote(str(d))}
bm_dest_there || {{ echo "gone at once"; exit; }}
N=71; bm_dest_there && echo there || echo "$BM_GONE"
"""
    out = subprocess.run(["bash", "-c", BM.DEST_THERE_BASH + body], capture_output=True, text=True).stdout
    assert (out.strip() == "there") is auto and "gone at once" not in out and (auto or "went away" in out), out


@pytest.mark.parametrize("shape", ["native", "imported", "old"])
def test_a_backrest_plan_into_a_bare_mount_folder_fails(tmp_path, shape):
    a, mnt = folder(tmp_path / "a"), tmp_path / "mnt"
    mnt.mkdir()
    plan = plan_of(uri=str(mnt / "repo"), paths=[str(a)])
    if shape == "imported":
        plan.update(paths=["/data"], maps=[{"container": "/data", "host": str(a), "snap": "/data"}])
    if shape == "old":      # (saved by an early release: none of the newer keys)
        for k in ("check", "repo_id", "max_unused", "timer_enabled", "alert"):
            plan.pop(k)
    run = Run(tmp_path, plan)
    run.env["BM_LOOK_WAIT"] = "0"
    rc, out = run()
    if shape == "imported" and rc != 0:
        pytest.skip("no folder can be shown at /data here")
    assert rc == 0, out[-2000:]
    b = tmp_path / "bin"
    b.mkdir()
    (b / "restic").write_text(f'#!/bin/bash\nD={shlex.quote(str(mnt))}\nif [[ " $* " == *" backup "* && ! -e "$D.disk" ]]; then mv "$D" "$D.disk"; '
                              f'mkdir -p "$D/repo/data"; echo x > "$D/repo/data/x"; echo "snapshot 0123abcd saved"; exit 0; fi\nexec {shutil.which("restic")} "$@"\n')
    (b / "restic").chmod(0o755)
    run.env["PATH"] = f"{b}:{os.environ['PATH']}"
    rc, out = run()
    assert rc == 1 and "this backup doesn't count" in out and "retention:" not in out.split("doesn't count")[-1], out[-2500:]
    mnt.rename(tmp_path / "bare")
    (tmp_path / "mnt.disk").rename(mnt)
    (b / "restic").unlink()
    rc, out = run()
    assert rc == 0, out[-2000:]
