"""Real runs: each engine's GENERATED job script, run for real against a local repository (restic, borg, tar, kopia
when installed), then its backups listed and restored and compared with the source; a sync job's script with real
rclone (local folders). The other tests mostly check what the scripts say — these check what they do.

Nothing here touches the real system: HOME is the throw-away one conftest.py made, every repository and folder is
inside it, and the app's own calls to systemctl are replaced (the scripts are run by hand, as their timers would)."""
import hashlib
import json
import asyncio
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

import pytest
from conftest import load_bm, needs_root_owned_system, write_state, write_sync_script

BM = load_bm()


def needs(*tools: str) -> None:
    for t in tools:
        if not shutil.which(t):
            pytest.skip(f"{t} isn't installed")


def needs_two_way() -> None:
    """Two-way syncs need rclone 1.66+ (the app says so too; Debian's and Ubuntu's own packages are older)."""
    m = re.search(r"v(\d+)\.(\d+)", subprocess.run(["rclone", "version"], capture_output=True, text=True).stdout) if shutil.which("rclone") else None
    if not m or (int(m.group(1)), int(m.group(2))) < (1, 66):
        pytest.skip("two-way sync needs rclone 1.66+")


@pytest.fixture()
def home(tmp_path, monkeypatch):
    # (saving a job enables its timer: never on the real user session — the script is run by hand below)
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a, **k: (True, ""))
    src = tmp_path / "data"
    (src / "sub dir").mkdir(parents=True)
    (src / "a.txt").write_text("first version\n")
    (src / "sub dir" / "b.bin").write_bytes(os.urandom(200_000))
    ok, err = BM.ensure_sync_marker(str(src))
    assert ok, err
    pw = tmp_path / "pw"
    pw.write_text("test-password-123\n")
    pw.chmod(0o600)
    return tmp_path, src, pw


def _run(script: Path, timeout: int = 300) -> subprocess.CompletedProcess:
    # (its own process group, ended whole on a timeout: a hung script kept its job's lock, and every later test of
    # the same job in this worker then found it "already running" and backed up nothing)
    p = subprocess.Popen(["bash", str(script)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                         env={**os.environ, "HOME": os.environ["HOME"]}, start_new_session=True)
    import threading

    def slow():     # (what a run that takes this long waits on: printed, so a hang that the test's own time limit cuts off still says it)
        print(f"{script.name} still running after 240 s:\n" + subprocess.run(
            ["ps", "-o", "pid,etimes,stat,wchan:20,args", "--forest", "-s", str(p.pid)], capture_output=True, text=True).stdout, flush=True)
    watch = threading.Timer(240, slow)
    watch.daemon = True
    watch.start()
    try:
        out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, 9)
        out, err = p.communicate()
        raise AssertionError(f"{script.name} hung:\n{out[-2000:]}\n{err[-2000:]}") from None
    finally:
        watch.cancel()
    r = subprocess.CompletedProcess(p.args, p.returncode, out, err)
    assert r.returncode == 0, f"{script.name} failed ({r.returncode}):\n{r.stdout[-2000:]}\n{r.stderr[-2000:]}"
    return r


def _same_tree(a: Path, b: Path) -> None:
    # (the .sync marker and the breadcrumb are the app's own: never backed up, and each side has its own)
    own = (".sync", BM.CRUMB_NAME)
    files = lambda root: sorted(p.relative_to(root) for p in root.rglob("*") if p.is_file() and p.name not in own)  # noqa: E731
    assert files(a) == files(b), (files(a), files(b))
    for rel in files(a):
        assert (a / rel).read_bytes() == (b / rel).read_bytes(), rel


def _job(tmp_path, src, pw, **extra):
    return {"name": "home", "source": str(src), "sources": [str(src)], "password_file": str(pw),
            "keep_daily": 7, "keep_weekly": 4, "keep_monthly": 6, "schedule": "daily", **extra}


def test_restic_job_script_backs_up_and_restores(home):
    if not shutil.which("restic"):
        pytest.skip("restic isn't installed")
    tmp_path, src, pw = home
    repo = tmp_path / "repo"
    job = _job(tmp_path, src, pw, repo=str(repo))
    st = {"restic_jobs": [job], "backup_jobs": [], "backrest_jobs": [], "syncs": []}
    BM.generate_restic_backup_files(job, st)
    script = BM.SCRIPTS_DIR / "restic-backup-home.sh"
    _run(script)                                                   # first run: makes the repository, backs up
    (src / "a.txt").write_text("second version\n")
    env = {**os.environ, "RESTIC_REPOSITORY": str(repo), "RESTIC_PASSWORD_FILE": str(pw)}
    _run(script)                                                   # second run: a new snapshot
    snaps = subprocess.run(["restic", "snapshots", "--json"], env=env, capture_output=True, text=True, timeout=120)
    import json
    snaps = json.loads(snaps.stdout)
    assert len(snaps) == 2 and all("home" in (s.get("tags") or []) for s in snaps)
    out = tmp_path / "restored"
    r = subprocess.run(["restic", "restore", "latest", "--target", str(out)], env=env, capture_output=True,
                       text=True, timeout=300)
    assert r.returncode == 0, r.stderr
    _same_tree(src, out / str(src).lstrip("/"))
    assert not (out / str(src).lstrip("/") / ".sync").exists()       # the marker itself is never backed up


def test_borg_job_script_backs_up_and_restores(home):
    if not shutil.which("borg"):
        pytest.skip("borg isn't installed")
    tmp_path, src, pw = home
    repo = tmp_path / "borgrepo"
    job = _job(tmp_path, src, pw, repo=str(repo), engine="borg")
    st = {"restic_jobs": [], "backup_jobs": [job], "backrest_jobs": [], "syncs": []}
    ok, msg = BM.generate_engine_backup_files(job, st)
    assert ok, msg
    script = next(BM.SCRIPTS_DIR.glob("borg-backup-home*.sh"))
    _run(script)
    import time
    time.sleep(1.1)                                                # (archive names are to the second)
    (src / "a.txt").write_text("second version\n")
    _run(script)
    env = {**os.environ, "BORG_PASSCOMMAND": f"cat {pw}", "BORG_RELOCATED_REPO_ACCESS_IS_OK": "yes"}
    lst = subprocess.run(["borg", "list", "--short", str(repo)], env=env, capture_output=True, text=True, timeout=120)
    names = lst.stdout.split()
    assert len(names) == 2 and all(n.startswith("home-") for n in names), lst
    out = tmp_path / "restored"
    out.mkdir()
    r = subprocess.run(["borg", "extract", f"{repo}::{names[-1]}"], cwd=out, env=env, capture_output=True,
                       text=True, timeout=300)
    assert r.returncode == 0, r.stderr
    _same_tree(src, out / str(src).lstrip("/"))


def test_borg_excludes_in_every_way_of_writing_them(home):
    """Round 7: an exclude that's a whole path without its first / (home/alex/videos) matched nothing after an
    earlier fix put */ before it: the folder was backed up after all. Every way of writing one, with real borg."""
    if not shutil.which("borg"):
        pytest.skip("borg isn't installed")
    tmp_path, src, pw = home
    for d in ("videos", "full", "bare", "deep/part/trash", "keep"):
        (src / d).mkdir(parents=True)
        (src / d / "f.txt").write_text("x")
    repo = tmp_path / "borgrepo"
    job = _job(tmp_path, src, pw, repo=str(repo), engine="borg",
               excludes="\n".join([str(src / "videos").lstrip("/"), str(src / "full"), "bare", "part/trash"]))
    ok, msg = BM.generate_engine_backup_files(job, {"restic_jobs": [], "backup_jobs": [job], "backrest_jobs": [],
                                                    "syncs": []})
    assert ok, msg
    _run(next(BM.SCRIPTS_DIR.glob("borg-backup-home*.sh")))
    env = {**os.environ, "BORG_PASSCOMMAND": f"cat {pw}", "BORG_RELOCATED_REPO_ACCESS_IS_OK": "yes"}
    name = subprocess.run(["borg", "list", "--short", str(repo)], env=env, capture_output=True, text=True,
                          timeout=120).stdout.split()[-1]
    got = subprocess.run(["borg", "list", "--short", f"{repo}::{name}"], env=env, capture_output=True, text=True,
                         timeout=120).stdout
    assert "keep/f.txt" in got and "a.txt" in got
    assert not [d for d in ("videos/f.txt", "full/f.txt", "bare/f.txt", "trash/f.txt") if d in got], got


def test_borg_awkward_names_back_up_restore_and_leave_out_exactly(home):
    """Helper files (2026-12-18): a Borg job's folders and excludes are lines of files beside its script, never bash in it.
    Every awkward name (quotes, $(…), a backslash, spaces at both ends, #, a dash first, * ? [ ], a tab, accents, ; & | `)
    as a folder to back up AND as a folder left out: backed up, restored and compared exactly; what's left out is exactly
    that folder — a near-miss name beside it stays in."""
    needs("borg")
    from test_helper_files import AWKWARD
    tmp_path, _src, pw = home
    root = tmp_path / "aw"
    names = [n.rsplit("/", 1)[-1] for n in AWKWARD]
    srcs, excludes, left_out = [], [], []
    for i, b in enumerate(names):
        s = root / b
        (s / b).mkdir(parents=True)                       # (the folder left out has the same awkward name)
        (s / f"{b[:-1]}Z").mkdir()                        # (a near miss: one letter other at the end — stays in)
        if b != b.rstrip():
            (s / b.rstrip()).mkdir()                       # (the name without its trailing space — stays in)
            (s / b.rstrip() / "t.txt").write_text(f"trim {i}\n")
        (s / "f.txt").write_text(f"top {i}\n")
        (s / b / "gone.txt").write_text("left out\n")
        (s / f"{b[:-1]}Z" / "near.txt").write_text(f"near {i}\n")
        ok, err = BM.ensure_sync_marker(str(s))
        assert ok, err
        srcs.append(str(s))
        excludes.append(BM.path_as_exclude("borg", str(s / b)))     # (as the app writes a folder you pick to leave out)
        left_out.append(s / b)
    (root / names[0] / "#hash" / "inside").mkdir(parents=True)        # (a typed pattern that starts with #)
    (root / names[0] / "#hash" / "inside" / "x.txt").write_text("x\n")
    excludes.append("#hash/inside")
    repo = tmp_path / "borgrepo"
    job = _job(tmp_path, srcs[0], pw, repo=str(repo), engine="borg", excludes="\n".join(excludes) + "\n")
    job["sources"] = srcs
    ok, msg = BM.generate_engine_backup_files(job, {"restic_jobs": [], "backup_jobs": [job], "backrest_jobs": [], "syncs": []})
    assert ok, msg
    script = BM.backup_script_path("borg", "home")
    text = script.read_text()
    for b in names:                                    # (no name is written into the script: it reads them)
        assert b.strip() not in text, b
    assert "fm:#hash/inside" in BM.helper_path(script, "excludes").read_text().splitlines()
    _run(script)
    env = {**os.environ, "BORG_PASSCOMMAND": f"cat {pw}", "BORG_RELOCATED_REPO_ACCESS_IS_OK": "yes"}
    name = subprocess.run(["borg", "list", "--short", str(repo)], env=env, capture_output=True, text=True,
                          timeout=120).stdout.split()[-1]
    out = tmp_path / "restored"
    out.mkdir()
    r = subprocess.run(["borg", "extract", f"{repo}::{name}"], cwd=out, env=env, capture_output=True, timeout=300)
    assert r.returncode == 0, r.stderr

    def tree(top: Path, skip: Path | None = None) -> dict:
        own = (".sync", BM.CRUMB_NAME)
        return {str(p.relative_to(top)): p.read_bytes() for p in top.rglob("*")
                if p.is_file() and p.name not in own and not (skip and (p == skip or skip in p.parents))
                and "#hash" not in str(p)}
    for s, gone in zip(srcs, left_out):
        back = out / s.lstrip("/")
        assert back.is_dir(), s
        assert not (back / gone.name).exists(), f"{gone} was meant to be left out"
        assert tree(back) == tree(Path(s), gone), s
        assert (back / "f.txt").exists() and len(tree(back)) == (3 if gone.name != gone.name.rstrip() else 2), sorted(tree(back))
    assert not (out / srcs[0].lstrip("/") / "#hash" / "inside").exists()


def test_tar_job_script_writes_a_complete_archive(home):
    needs("zstd")
    tmp_path, src, pw = home
    dest = tmp_path / "archives"
    dest.mkdir()
    BM.ensure_sync_marker(str(dest))
    job = _job(tmp_path, src, pw, repo=str(dest), engine="tar", tar_encrypt=False)
    st = {"restic_jobs": [], "backup_jobs": [job], "backrest_jobs": [], "syncs": []}
    BM.generate_engine_backup_files(job, st)
    script = next(BM.SCRIPTS_DIR.glob("tar-backup-home*.sh"))
    _run(script)
    archives = [p for p in dest.iterdir() if p.name.startswith("home-") and ".tar" in p.name and not p.name.endswith(".partial")]
    assert len(archives) == 1, list(dest.iterdir())
    out = tmp_path / "restored"
    out.mkdir()
    a = archives[0]
    cmd = ["tar", "-xpf", str(a), "-C", str(out)]
    if a.name.endswith(".zst"):
        cmd = ["bash", "-c", f"zstd -dc {a} | tar -xpf - -C {out}"]
    elif a.name.endswith(".gz"):
        cmd = ["tar", "-xzpf", str(a), "-C", str(out)]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stderr
    restored = next((p for p in [out / src.name, out / str(src).lstrip("/")] if p.exists()), None)
    assert restored is not None, list(out.rglob("*"))[:20]
    _same_tree(src, restored)
    # its repository check (review of 2026.12.10.183): reads the newest archive whole without writing it anywhere —
    # it used to unpack it into /tmp (memory on many computers) — and isn't turned away while a backup holds the
    # job's lock (it said "no archives" → "PROBLEMS FOUND")
    import fcntl
    job["check"] = {"percent": 5}
    chk = tmp_path / "check.sh"
    chk.write_text(BM.check_script("tar", job, st))
    lock = next(BM.backup_logs_dir("tar").glob(".*.lock"))
    with open(lock, "w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)                  # (a backup "running")
        before = set(os.listdir("/tmp"))
        r = _run(chk)
        assert "ok:" in r.stdout and "all repositories OK" in r.stdout, r.stdout[-1500:]
        # (nothing of THIS backup unpacked there — other tests running at the same time make their own tmp.* folders
        # in /tmp, so a plain "nothing new in /tmp" failed now and then on CI for nothing)
        ours = {p.name for p in src.rglob("*") if p.is_file()}
        leaked = []
        for x in set(os.listdir("/tmp")) - before:
            try:
                leaked += [str(f) for f in Path("/tmp", x).rglob("*") if f.name in ours]
            except OSError:
                pass
        assert not leaked, leaked[:5]


def test_kopia_job_script_backs_up_and_restores(home):
    if not shutil.which("kopia"):
        pytest.skip("kopia isn't installed")
    tmp_path, src, pw = home
    repo = tmp_path / "kopiarepo"
    job = _job(tmp_path, src, pw, repo=str(repo), engine="kopia")
    st = {"restic_jobs": [], "backup_jobs": [job], "backrest_jobs": [], "syncs": []}
    repo.mkdir()                                     # (made when the job is saved — as the app's form does)
    BM.generate_engine_backup_files(job, st)
    script = next(BM.SCRIPTS_DIR.glob("kopia-backup-home*.sh"))
    _run(script)
    (src / "a.txt").write_text("second version\n")
    _run(script)
    env = {**os.environ, "KOPIA_CONFIG_PATH": str(BM.kopia_config_path(job, str(repo))),
           "KOPIA_PASSWORD": pw.read_text().strip(), "KOPIA_CHECK_FOR_UPDATES": "false"}
    import json
    lst = subprocess.run(["kopia", "snapshot", "list", str(src), "--json"], env=env, capture_output=True, text=True,
                         timeout=120)
    snaps = json.loads(lst.stdout or "[]")
    # (the job keeps the latest one plus one a day: the first run's, the same day, is expired — as it should be)
    assert len(snaps) >= 1, lst.stderr
    out = tmp_path / "restored"
    r = subprocess.run(["kopia", "snapshot", "restore", snaps[-1]["id"], str(out)], env=env, capture_output=True,
                       text=True, timeout=300)
    assert r.returncode == 0, r.stderr
    _same_tree(src, out)                                            # the newest one: the second version
    assert (out / "a.txt").read_text() == "second version\n"
    # a changed destination connects to the new repository — never quietly to the old one
    repo2 = tmp_path / "kopiarepo2"
    repo2.mkdir()
    job["repo"] = str(repo2)
    BM.generate_engine_backup_files(job, st)
    _run(script)
    env2 = {**env, "KOPIA_CONFIG_PATH": str(BM.kopia_config_path(job, str(repo2)))}
    lst2 = subprocess.run(["kopia", "snapshot", "list", str(src), "--json"], env=env2, capture_output=True,
                          text=True, timeout=120)
    assert len(json.loads(lst2.stdout or "[]")) == 1, lst2.stderr


def test_sync_job_script_mirrors_with_real_rclone(home):
    if not shutil.which("rclone"):
        pytest.skip("rclone isn't installed")
    tmp_path, src, _pw = home
    dest = tmp_path / "mirror"
    dest.mkdir()
    ok, err = BM.ensure_sync_marker(str(dest))
    assert ok, err
    job = {"id": "mirror1", "label": "mirror", "source": str(src), "dest": str(dest), "mode": "oneway",
           "trigger": "manual", "tool": "rclone"}
    st = {"syncs": [job], "restic_jobs": [], "backup_jobs": [], "backrest_jobs": []}
    ok, msg = BM.apply_sync_job(st, job)
    assert ok, msg
    _run(Path(job["script_path"]))
    _same_tree(src, dest)
    (src / "a.txt").unlink()                                       # a deletion is mirrored too
    _run(Path(job["script_path"]))
    assert not (dest / "a.txt").exists() and (dest / "sub dir" / "b.bin").exists()


# (helper files, 2026-12-18: a sync's folders and lists are files beside its script, read by bash — these names broke
# scripts that had them quoted in: a bracket ended a list, a $ was expanded, a quote ended the string)
AWKWARD_PARTS = ["Photos (2024)", "it's \"quoted\"", "$HOME and $(date)", "back\\slash", " leading and trailing ",
                 "#not a comment", "-starts-with-a-dash", "star*?[x]", "tab\there", "ünï cødé", "a;b&c|d`e`"]
AWKWARD_SKIPPED = ["Photos (2024)", "it's \"quoted\"", "$HOME and $(date)", "back\\slash", "ünï cødé", "a;b&c|d`e`"]
# (not "tab\there": rclone itself doesn't leave a name with a tab out — 1.76, the same arguments as before helper files)


@pytest.mark.parametrize("tool,mode", [("rclone", "oneway"), ("rsync", "oneway"), ("rclone", "bisync")])
def test_sync_with_awkward_folder_names_copies_exactly(monkeypatch, tool, mode):
    needs(tool, "rclone")
    if mode == "bisync":
        needs_two_way()
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a, **k: (True, ""))
    # (a short place: rclone's two-way lock file is named after both whole paths, and a name can't be longer than 255)
    base = Path(os.environ["HOME"]) / f"aw{tool[1]}{mode[0]}"
    shutil.rmtree(base, ignore_errors=True)
    top = "it's (1) $H `x` b\\s #c ;&| ü\t*?[x]"
    src, dest = base / ("-s " + top), base / ("d " + top) / "Photos (2024)"
    for d in (src, dest):
        d.mkdir(parents=True)
        assert BM.ensure_sync_marker(str(d))[0]
    for n in AWKWARD_PARTS:
        (src / n).mkdir()
        (src / n / (n + ".txt")).write_text(n + "\n")
        (src / (n + ".file")).write_text(n)
    job = {"id": f"odd-{tool}-{mode}", "label": "odd", "source": str(src), "dest": str(dest), "mode": mode,
           "trigger": "manual", "tool": tool, "skip": AWKWARD_SKIPPED}
    st = {"syncs": [job], "restic_jobs": [], "backup_jobs": [], "backrest_jobs": []}
    ok, msg = BM.apply_sync_job(st, job)
    assert ok, msg
    script = Path(job["script_path"])
    assert BM.helper_path(script, "source").read_text() == str(src) + "\n"
    assert BM.helper_path(script, "dests").read_text() == str(dest) + "\n"
    _run(script)
    kept = [n for n in AWKWARD_PARTS if n not in AWKWARD_SKIPPED]
    want = sorted([Path(n) for n in kept] + [Path(n) / (n + ".txt") for n in kept] +
                  [Path(n + ".file") for n in AWKWARD_PARTS])     # (another name: not skipped)
    got = sorted(p.relative_to(dest) for p in dest.rglob("*") if p.name not in (".sync", BM.CRUMB_NAME) and
                 ".backupmanager-kept" not in p.parts)
    assert got == want, (got, want)
    for n in kept:
        assert (dest / n / (n + ".txt")).read_text() == n + "\n"
    for n in AWKWARD_PARTS:
        assert (dest / (n + ".file")).read_text() == n
    if mode == "bisync":      # (and back: what's new on Path 2 arrives in Path 1; skipped names stay where they are)
        (dest / "back from 2 $(x) [y].txt").write_text("two\n")
        (dest / "Photos (2024)").mkdir()
        (dest / "Photos (2024)" / "only on 2.txt").write_text("skip\n")
        _run(script)
        assert (src / "back from 2 $(x) [y].txt").read_text() == "two\n"
        assert not (src / "Photos (2024)" / "only on 2.txt").exists()
        assert (src / "Photos (2024)" / "Photos (2024).txt").exists()      # (skipped: left alone on both sides)


def test_immich_preset_backs_up_for_real(tmp_path, monkeypatch):
    """Review of 2026.12.10.183: 📸 Protect my Immich made a job that failed at EVERY run — its compose file and .env
    were listed as sources (the scripts take folders), and Immich's photo folders are root's (no .sync marker could be
    written there). Now: folders only (Immich's folder holds both files), its live database folder and the pictures
    Immich makes again left out, and a folder you can't write in gets its marker put there with sudo first. This
    runs the real script on an Immich-shaped folder: photos in a folder you can't write in, a database folder you
    can't read."""
    if not shutil.which("restic"):
        pytest.skip("restic isn't installed")
    import types
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a, **k: (True, ""))
    mod = types.ModuleType("p")
    mod.bm = BM
    exec((Path(__file__).resolve().parents[1] / "modules" / "plugin_immich.py").read_text(), mod.__dict__)
    wd = tmp_path / "immich-app"
    for d in ("library/library/admin", "library/upload", "library/thumbs", "postgres"):
        (wd / d).mkdir(parents=True)
    (wd / "docker-compose.yml").write_text("services: {}\n")
    (wd / ".env").write_text("UPLOAD_LOCATION=./library\nDB_DATA_LOCATION=./postgres\n")
    (wd / "library/library/admin/IMG_0001.jpg").write_bytes(os.urandom(50_000))
    (wd / "library/thumbs/t.webp").write_bytes(b"t")
    (wd / "postgres/PG_VERSION").write_text("14\n")
    monkeypatch.setattr(BM.Path, "home", lambda: tmp_path)
    im = {"cli": "docker", "server": "immich_server", "image": "ghcr.io/immich-app/immich-server:v3.1.4",
          "db": "immich_postgres", "dir": str(wd), "upload": str(wd / "library"), "db_user": "postgres",
          "db_name": "immich", "db_data": "./postgres", "files": [str(wd / "docker-compose.yml")]}
    pre = mod.backup_preset(BM, im)
    assert all(os.path.isdir(s) or s.endswith("immich-db-dumps") for s in pre["sources"]), pre["sources"]
    assert str(wd / "postgres") in pre["excludes"] and str(wd / "library/thumbs") in pre["excludes"]
    (tmp_path / "immich-db-dumps").mkdir()
    (tmp_path / "immich-db-dumps" / "immich-db-x.sql.gz").write_bytes(b"dump")
    for s in pre["sources"]:
        ok, err = BM.ensure_sync_marker(s)
        assert ok, err
    (wd / "postgres").chmod(0o000)                       # (the live database: not yours, unreadable — left out)
    pw = tmp_path / "pw"
    pw.write_text("test-password-123\n")
    pw.chmod(0o600)
    job = {"name": "immich", "source": pre["sources"][0], "sources": pre["sources"], "password_file": str(pw),
           "repo": str(tmp_path / "repo"), "excludes": ",".join(pre["excludes"]), "keep_daily": 7,
           "keep_weekly": 4, "keep_monthly": 6, "schedule": "daily"}
    try:
        BM.generate_restic_backup_files(job, {"restic_jobs": [job], "backup_jobs": [], "backrest_jobs": [],
                                              "syncs": []})
        _run(BM.SCRIPTS_DIR / "restic-backup-immich.sh")
        env = {**os.environ, "RESTIC_REPOSITORY": str(tmp_path / "repo"), "RESTIC_PASSWORD_FILE": str(pw)}
        ls = subprocess.run(["restic", "ls", "latest"], env=env, capture_output=True, text=True, timeout=120).stdout
        assert "IMG_0001.jpg" in ls and "docker-compose.yml" in ls and ".env" in ls and "immich-db-x.sql.gz" in ls
        assert "PG_VERSION" not in ls and "t.webp" not in ls
    finally:
        (wd / "postgres").chmod(0o755)


async def test_guide_puts_markers_in_folders_you_cant_write(tmp_path, monkeypatch):
    """A folder you can read but not write in (Immich's photos are root's): the guide puts its .sync marker there
    with sudo (in the terminal) BEFORE the job is made, and records it — or makes nothing."""
    locked = tmp_path / "photos"
    locked.mkdir()
    (locked / "a.jpg").write_bytes(b"x")
    locked.chmod(0o555)
    app = BM.BackupManagerApp()
    ran = []

    def fake_terminal(steps, intro=""):                  # (stands in for sudo: copies the marker, as root would)
        ran.append(steps)
        for st in steps:
            assert st[:4] == ["sudo", "install", "-m", "644"]
            locked.chmod(0o755)
            shutil.copy(st[4], st[5])
            locked.chmod(0o555)
        return True
    try:
        async with app.run_test(size=(160, 50)) as pilot:
            await pilot.pause(0.3)
            monkeypatch.setattr(app, "_run_terminal_steps", fake_terminal)
            assert app._fb_root_markers([str(locked)]) is True
            assert ran and (locked / ".sync").is_file()
            assert BM.marker_status(str(locked))["state"] == "ok"
            assert not list(BM.CONFIG_DIR.glob(".marker-*"))          # (its temporary copy is gone)
            ran.clear()
            assert app._fb_root_markers([str(locked)]) is True and ran == []   # (already there: nothing asked)
    finally:
        locked.chmod(0o755)


def test_restic_copy_destination_logins(tmp_path, monkeypatch):
    """Review of 2026.12.10.187: a copy destination reads repository 1's cloud login (restic shares AWS_*/B2_*
    between the two — its help has no --from- option for them): loaded for the copy; two logins of the same kind
    refused; and a login file that also names its repository never turns the copy into a copy onto itself. Runs the
    generated block in real bash (with restic replaced by one that prints what it was given)."""
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a, **k: (True, ""))
    (tmp_path / "src").mkdir()
    a, b = tmp_path / "a.env", tmp_path / "b.env"
    a.write_text("export RESTIC_REPOSITORY='rest:http://u:p@host:8000/u/'\nAWS_ACCESS_KEY_ID=first\n")
    job = {"name": "cp", "source": str(tmp_path / "src"), "sources": [str(tmp_path / "src")], "repo": "s3:h/b1",
           "password_file": str(tmp_path / "pw"), "env_file": str(a), "schedule": "daily",
           "extra_repos": [{"repo": str(tmp_path / "usb"), "password_file": str(tmp_path / "pw2"), "env_file": str(b),
                            "mode": "copy"}]}
    BM.generate_restic_backup_files(job, {"restic_jobs": [job], "backup_jobs": [], "backrest_jobs": [], "syncs": []})
    text = (BM.SCRIPTS_DIR / "restic-backup-cp.sh").read_text()
    assert "\x02" not in text
    i = text.index('        COPYENV=""')
    j = text.index("\n        )\n", i) + len("\n        )\n")
    block = text[i:j]
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "restic").write_text('#!/bin/sh\necho "REPO=$RESTIC_REPOSITORY PW=$RESTIC_PASSWORD_FILE AWS=$AWS_ACCESS_KEY_ID"\n')
    (fake / "restic").chmod(0o755)

    def run(benv: str) -> str:
        b.write_text(benv)
        names = " ".join(x.split("=")[0] for x in benv.splitlines() if "=" in x)
        script = (f'set -u\nRUN_LOG=/dev/stdout\nLOG_DIR={BM.shlex.quote(str(tmp_path))}\nENV_FILES=({BM.shlex.quote(str(a))} {BM.shlex.quote(str(b))})\n'
                  f'REPOS=(s3:h/b1 {BM.shlex.quote(str(tmp_path / "usb"))})\nPASS_FILES=(/pw1 /pw2)\nREPO_TAGS=(cp cp)\n'
                  f'FAILED_REPOS=()\nlog_line() {{ echo "LOG: $*"; }}\nBM_ENV_SET="{names}"\nFROM=s3:h/b1\n'
                  f'export RESTIC_REPOSITORY={BM.shlex.quote(str(tmp_path / "usb"))} RESTIC_PASSWORD_FILE=/pw2\n'
                  f'for i in 1; do\n{block}\necho "RC=$?"\ndone\necho "FAILED=${{FAILED_REPOS[*]:-}}"\n')
        r = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=20,
                           env={**os.environ, "PATH": f"{fake}:{os.environ['PATH']}"})
        return r.stdout + r.stderr
    out = run("RESTIC_REST_USERNAME=x\n")                                  # (different kinds: loaded for the copy)
    assert f"REPO={tmp_path / 'usb'} PW=/pw2 AWS=first" in out, out      # (the destination stays the destination)
    out = run("AWS_ACCESS_KEY_ID=second\n")                                # (the same kind twice: refused)
    assert "REPO=" not in out and "AWS_ACCESS_KEY_ID" in out and "make it its own backup" in out, out


def test_backupmanager_command_launcher(tmp_path, monkeypatch):
    """#29 of the review: the `backupmanager` command was a link to the script, so Python compiled all 3 MB of it
    again at every start (~1.5 s). Now a small launcher starts it with its own Python, keeping the compiled copy —
    or python3 before that exists. An old link is replaced; a file of yours is never touched."""
    import sys
    d = tmp_path / "bin"
    d.mkdir()
    script = d / "backupmanager.py"
    script.write_bytes((Path(__file__).resolve().parents[1] / "backupmanager.py").read_bytes())
    script.chmod(0o755)
    cmd = d / "backupmanager"
    cmd.symlink_to("backupmanager.py")                                   # (an older install)
    monkeypatch.setattr(BM, "CENTRAL_DIR", d)
    monkeypatch.setattr(BM, "CENTRAL_SCRIPT", script)
    monkeypatch.setattr(BM, "CENTRAL_CMD", cmd)
    monkeypatch.setattr(BM, "VENV_PYTHON", Path(sys.executable))       # (the app's own Python: the test one here)
    assert BM.write_central_launcher() == "" and not cmd.is_symlink() and BM.LAUNCHER_MARK in cmd.read_text()
    env = {k: v for k, v in os.environ.items() if k != "PYTHONDONTWRITEBYTECODE"}     # (that one, set by whoever runs the tests, keeps the copy away)
    # (review of 2026.12.10.188: started from a folder holding an importlib.py, that file must never run — under
    # python -c, the current folder comes first on sys.path until the loader moves it)
    trap = tmp_path / "cwd"
    trap.mkdir()
    (trap / "importlib.py").write_text("print('PLANTED-RAN')\nraise SystemExit(9)\n")
    r = subprocess.run([str(cmd), "--version"], capture_output=True, text=True, timeout=120, env=env, cwd=trap)
    assert r.returncode == 0 and BM.APP_VERSION in r.stdout and "PLANTED" not in r.stdout + r.stderr, (r.stdout, r.stderr)
    assert list((d / "__pycache__").glob("backupmanager*.pyc"))           # (the compiled copy is kept)
    monkeypatch.setattr(BM, "VENV_PYTHON", tmp_path / "no-venv" / "python")  # (before its Python exists: python3)
    assert BM.write_central_launcher() == ""
    r = subprocess.run([str(cmd), "--version"], capture_output=True, text=True, timeout=120, env=env)
    assert BM.APP_VERSION in r.stdout + r.stderr or r.returncode == 0, (r.stdout, r.stderr)
    mine = d / "other"
    cmd.unlink()
    cmd.write_text("#!/bin/sh\necho mine\n")                            # (a file of yours: left alone)
    assert BM.write_central_launcher() == "other" and cmd.read_text() == "#!/bin/sh\necho mine\n"
    assert not mine.exists()


def test_guest_revoke_never_follows_a_planted_link(tmp_path, monkeypatch):
    """.189 review: the revoke runs as root in a folder the guest owned — if it made its .ssh a link (to someone
    else's keys), root removes the link itself, never a file through it; a real .ssh loses its key."""
    gh = tmp_path / "guests"
    monkeypatch.setattr(BM, "GUESTS_HOME", gh)
    decoy = tmp_path / "someone-else"
    decoy.mkdir()
    (decoy / "authorized_keys").write_text("keep me\n")
    (gh / "mum").mkdir(parents=True)
    (gh / "mum" / ".ssh").symlink_to(decoy)
    script = tmp_path / "revoke.sh"
    script.write_text(BM.hfo_revoke_sh({"name": "mum", "path": ""}))
    fake = tmp_path / "bin"
    fake.mkdir()
    for tool in ("usermod", "pkill"):                       # (no root here: these do nothing)
        (fake / tool).write_text("#!/bin/sh\nexit 0\n")
        (fake / tool).chmod(0o755)
    env = {**os.environ, "PATH": f"{fake}:{os.environ['PATH']}"}
    subprocess.run(["bash", str(script)], capture_output=True, text=True, timeout=20, env=env)
    assert (decoy / "authorized_keys").read_text() == "keep me\n" and not (gh / "mum" / ".ssh").exists()
    (gh / "dad" / ".ssh").mkdir(parents=True)
    (gh / "dad" / ".ssh" / "authorized_keys").write_text("key\n")
    script.write_text(BM.hfo_revoke_sh({"name": "dad", "path": "/srv/backups/dad"}))
    r = subprocess.run(["bash", str(script)], capture_output=True, text=True, timeout=20, env=env)
    assert r.returncode == 0 and not (gh / "dad" / ".ssh" / "authorized_keys").exists(), r.stdout + r.stderr


@pytest.mark.parametrize("tool", ["rclone", "rsync"])
def test_skip_list_names_with_brackets_and_braces_are_left_alone(home, tool):
    """Test campaign, 2026-12-11: a "Skip these" name with [ ] or { } was read as a pattern that matched nothing — a
    mirror then DELETED "Photos [old]" and "{draft}" on the other side (rsync also has no {a,b}, so "*.{iso,img}"
    skipped nothing). Real runs with both tools: what's on the skip list is never touched."""
    if not shutil.which(tool):
        pytest.skip(f"{tool} isn't installed")
    tmp_path, src, _pw = home
    dest = tmp_path / f"mirror-{tool}"
    dest.mkdir()
    ok, err = BM.ensure_sync_marker(str(dest))
    assert ok, err
    keep = ["Photos [old]/keep.txt", "{draft}/k.txt", "x.iso", "y.img", "a[1].txt"]
    for k in keep:
        (dest / k).parent.mkdir(parents=True, exist_ok=True)
        (dest / k).write_text("keep me\n")
    job = {"id": f"skip-{tool}", "label": "skip", "source": str(src), "dest": str(dest), "mode": "oneway",
           "trigger": "manual", "tool": tool, "skip": ["Photos [old]", "{draft}", "*.{iso,img}", "a[1].txt"]}
    st = {"syncs": [job], "restic_jobs": [], "backup_jobs": [], "backrest_jobs": []}
    ok, msg = BM.apply_sync_job(st, job)
    assert ok, msg
    _run(Path(job["script_path"]))
    assert (dest / "a.txt").exists()                                # (the mirror itself ran)
    for k in keep:
        assert (dest / k).exists(), f"{tool} deleted {k}, which is on the skip list"


@pytest.mark.parametrize("tool", ["rclone", "rsync"])
def test_emptied_source_is_held_with_no_deletion_limit(home, tool):
    """Round 6: the "source emptied" hold sat inside "if there's a deletion limit" — with the limit at 0 (no limit),
    rm -rf Folder/* made the next mirror delete everything. The check runs whatever the limit."""
    if not shutil.which(tool):
        pytest.skip(f"{tool} isn't installed")
    tmp_path, src, _pw = home
    dest = tmp_path / f"nolimit-{tool}"
    dest.mkdir()
    assert BM.ensure_sync_marker(str(dest))[0]
    job = {"id": f"nolim-{tool}", "label": "nolim", "source": str(src), "dest": str(dest), "mode": "oneway",
           "trigger": "manual", "tool": tool, "max_delete": 0, "keep_deleted_days": 0}
    st = {"syncs": [job], "restic_jobs": [], "backup_jobs": [], "backrest_jobs": []}
    assert BM.apply_sync_job(st, job)[0]
    _run(Path(job["script_path"]))
    before = sorted(p.relative_to(dest) for p in dest.rglob("*") if p.is_file() and p.name != ".sync")
    assert before
    for p in list(src.iterdir()):
        if p.name not in (".sync", BM.CRUMB_NAME):
            shutil.rmtree(p) if p.is_dir() else p.unlink()
    subprocess.run(["bash", job["script_path"]], capture_output=True, text=True, timeout=300,
                   env={**os.environ, "HOME": os.environ["HOME"]})
    after = sorted(p.relative_to(dest) for p in dest.rglob("*") if p.is_file() and p.name != ".sync")
    assert after == before, f"{tool} mirror with no deletion limit emptied Path 2"


@pytest.mark.parametrize("tool,leftover", [("rclone", ""), ("rsync", ""), ("rclone", "~$report.docx"),
                                           ("rsync", "~$report.docx"), ("rsync", ".~lock.notes.odt#")])
def test_mirror_never_empties_the_destination_when_its_source_was_emptied(home, tool, leftover):
    """Test campaign, 2026-12-11: a mirror whose source was emptied but for its .sync marker (rm -rf Folder/*)
    deleted everything on the other side — the only guard was the deletion limit (1000 by default), so a smaller
    folder was never protected. Now it holds, like a two-way sync does; approving it in backupmanager lets it go.
    Review 2026-12-15: a file the sync itself skips (Word's ~$ lock of a document still open) left behind made the
    source "not empty" — the check now uses the sync's own exclude list."""
    if not shutil.which(tool):
        pytest.skip(f"{tool} isn't installed")
    tmp_path, src, _pw = home
    dest = tmp_path / f"mirror-{tool}"
    dest.mkdir()
    ok, err = BM.ensure_sync_marker(str(dest))
    assert ok, err
    job = {"id": f"empt-{tool}", "label": "empt", "source": str(src), "dest": str(dest), "mode": "oneway",
           "trigger": "manual", "tool": tool}
    st = {"syncs": [job], "restic_jobs": [], "backup_jobs": [], "backrest_jobs": []}
    ok, msg = BM.apply_sync_job(st, job)
    assert ok, msg
    _run(Path(job["script_path"]))
    before = sorted(p.relative_to(dest) for p in dest.rglob("*") if p.is_file() and p.name != ".sync")
    assert before
    for p in list(src.iterdir()):                                   # (everything but its .sync marker)
        if p.name != ".sync":
            shutil.rmtree(p) if p.is_dir() else p.unlink()
    if leftover:
        (src / leftover).write_text("lock")
    r = subprocess.run(["bash", job["script_path"]], capture_output=True, text=True, timeout=300,
                       env={**os.environ, "HOME": os.environ["HOME"]})
    after = sorted(p.relative_to(dest) for p in dest.rglob("*") if p.is_file() and p.name != ".sync")
    assert after == before, f"{tool} mirror deleted files from an emptied source: {r.stdout[-800:]}"
    held = list(BM.sync_run_dirs(job)["status"].glob(f"{job['id']}.held.*"))
    assert held and "deletes" in held[0].read_text()


def test_sync_never_waits_for_an_encrypted_rclone_config_password(home, monkeypatch):
    """Test campaign, 2026-12-11: with an encrypted rclone config and no stored password, the sync script's marker
    checks asked for the password — under a terminal it waited for ever (▶ Sync now: on the app's own screen). Now
    every generated script says RCLONE_ASK_PASSWORD=false: it stops, saying what's missing. Run under a real pty."""
    if not (shutil.which("rclone") and shutil.which("script")):
        pytest.skip("needs rclone and script(1)")
    tmp_path, src, _pw = home
    conf = tmp_path / "rclone.conf"
    conf.write_text("[loc]\ntype = local\n")
    env = {**os.environ, "RCLONE_CONFIG": str(conf)}
    subprocess.run(["rclone", "config", "encryption", "set", "--password-command", "echo s3cret-pass"],
                   env=env, capture_output=True, timeout=60)
    if "RCLONE_ENCRYPT" not in conf.read_text():
        pytest.skip("this rclone can't encrypt its config from a command")
    monkeypatch.setattr(BM, "rclone_config_path", lambda: conf)
    dest = tmp_path / "enc-dest"
    dest.mkdir()
    job = {"id": "encpw", "label": "enc", "source": str(src), "dest": f"loc:{dest}", "mode": "oneway",
           "trigger": "manual", "tool": "rclone"}
    st = {"syncs": [job], "restic_jobs": [], "backup_jobs": [], "backrest_jobs": []}
    ok, msg = BM.apply_sync_job(st, job)
    assert ok, msg
    env.pop("RCLONE_CONFIG_PASS", None)
    r = subprocess.run(["script", "-qec", f"bash {BM.shlex.quote(job['script_path'])}", "/dev/null"],
                       capture_output=True, text=True, timeout=120, env={**env, "HOME": os.environ["HOME"]})
    assert "password:" not in r.stdout.lower().replace("rclone_config_pass", ""), r.stdout[-600:]


def test_replication_never_trusts_the_other_machines_resume_token(tmp_path):
    """Test campaign, 2026-12-11: zfs resumes whatever the token (written by the OTHER machine) names — by guid, any
    dataset here — and decrypts unless it says "rawok". A hacked copy could have asked for the plain text of an
    encrypted dataset, or another dataset altogether. The token must now name one of this job's snapshots with that
    snapshot's own guid (compared exactly: 64-bit), and stay raw for an encrypted source. Real bash, a stand-in zfs."""
    job = {"name": "r1", "fs": "zfs", "source": "tank/data", "target": "back/data", "host": "nas", "user": "",
           "keep": 7}
    text = BM.rep_script(job)
    i = text.index("token_ok() {")
    j = text.index("\n}\n", i) + 3
    fn = text[i:j]
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "zfs").write_text('#!/bin/bash\n'
                              'case "$*" in\n'
                              '  "send -nvt "*) printf "resume token contents:\\nnvlist version: 0\\n\\ttoguid = %s\\n'
                              '\\ttoname = %s\\n%s" "$FAKE_TG" "$FAKE_TN" "$FAKE_RAW" >&2 ;;\n'
                              '  "get -Hp -o value guid "*) echo 18446744073709551557 ;;\n'
                              '  "get -H -o value encryption "*) echo "$FAKE_ENC" ;;\n'
                              'esac\n')
    (fake / "zfs").chmod(0o755)

    def ok(tn, tg, raw, enc) -> bool:
        env = {**os.environ, "PATH": f"{fake}:{os.environ['PATH']}", "FAKE_TN": tn, "FAKE_TG": tg,
               "FAKE_RAW": "\trawok\n" if raw else "", "FAKE_ENC": enc}
        r = subprocess.run(["bash", "-c", f'SRC=tank/data; TOKEN=t\n{fn}\ntoken_ok && echo YES || echo NO'],
                           capture_output=True, text=True, timeout=20, env=env)
        return "YES" in r.stdout
    good = "tank/data@bmrep-2026-12-11"
    assert ok(good, "0xffffffffffffffc5", False, "off")                    # (its own snapshot, its guid)
    assert not ok("tank/home@bmrep-2026-12-11", "0xffffffffffffffc5", False, "off")  # (another dataset)
    assert not ok(good, "0xffffffffffffffc4", False, "off")                # (another snapshot's guid)
    assert not ok(good, "0xffffffffffffffc5", False, "aes-256-gcm")         # (would decrypt: no rawok)
    assert ok(good, "0xffffffffffffffc5", True, "aes-256-gcm")              # (raw: stays encrypted)


def test_borg_never_makes_a_repository_without_its_password(home):
    """Test campaign, 2026-12-11: a missing password file gave borg an empty passphrase — it made a repository anyone
    could open, and said ✅. Now nothing is made or opened without the password."""
    if not shutil.which("borg"):
        pytest.skip("borg isn't installed")
    tmp_path, src, _pw = home
    repo = tmp_path / "borg-nopw"
    job = _job(tmp_path, src, tmp_path / "missing-password-file", repo=str(repo), engine="borg")
    st = {"restic_jobs": [], "backup_jobs": [job], "backrest_jobs": [], "syncs": []}
    BM.generate_engine_backup_files(job, st)
    script = next(BM.SCRIPTS_DIR.glob("borg-backup-home*.sh"))
    r = subprocess.run(["bash", str(script)], capture_output=True, text=True, timeout=300,
                       env={**os.environ, "HOME": os.environ["HOME"]})
    assert r.returncode != 0 and not (repo / "config").exists(), r.stdout[-800:]


def test_tar_archives_are_private(home):
    """Test campaign, 2026-12-11: plain tar archives were 644/664 — copies of ~/.ssh and .env readable by every account."""
    needs("zstd")
    tmp_path, src, pw = home
    dest = tmp_path / "archives-private"
    dest.mkdir()
    BM.ensure_sync_marker(str(dest))
    job = _job(tmp_path, src, pw, repo=str(dest), engine="tar", tar_encrypt=False)
    BM.generate_engine_backup_files(job, {"restic_jobs": [], "backup_jobs": [job], "backrest_jobs": [], "syncs": []})
    _run(next(BM.SCRIPTS_DIR.glob("tar-backup-home*.sh")))
    archives = [p for p in dest.iterdir() if ".tar" in p.name]
    assert archives and all((p.stat().st_mode & 0o077) == 0 for p in archives), [oct(p.stat().st_mode) for p in archives]


def test_tar_emptied_source_never_pushes_out_the_good_archives(home):
    """Test campaign, 2026-12-11: with keep_last=2, two runs after the source was emptied (only its .sync left) left
    only two empty archives — every good copy pruned, each run ✅. Now old archives are kept while the source is
    empty, and the run says so."""
    needs("zstd")
    import time
    tmp_path, src, pw = home
    dest = tmp_path / "arch-empty"
    dest.mkdir()
    BM.ensure_sync_marker(str(dest))
    job = _job(tmp_path, src, pw, repo=str(dest), engine="tar", tar_encrypt=False, keep_last=2)
    BM.generate_engine_backup_files(job, {"restic_jobs": [], "backup_jobs": [job], "backrest_jobs": [], "syncs": []})
    script = next(BM.SCRIPTS_DIR.glob("tar-backup-home*.sh"))
    for _ in range(2):
        _run(script)
        time.sleep(1.1)
    good = sorted(p.name for p in dest.iterdir() if ".tar" in p.name)
    for p in list(src.iterdir()):
        if p.name not in (".sync", BM.CRUMB_NAME):
            shutil.rmtree(p) if p.is_dir() else p.unlink()
    for _ in range(2):
        r = _run(script)
        time.sleep(1.1)
    now = sorted(p.name for p in dest.iterdir() if ".tar" in p.name)
    assert all(g in now for g in good), (good, now)
    assert "EMPTY" in r.stdout or "kept" in (r.stdout + r.stderr), r.stdout[-600:]


def test_disk_health_reads_usb_disks_failed_self_tests_and_spaced_mounts(tmp_path):
    """Test campaign, 2026-12-11: disk health said "all healthy" for a disk whose last self-test FAILED (smartctl's
    exit bits 4/6/7 were ignored), never read a USB disk (needs -d sat), and skipped a Btrfs filesystem mounted at a
    path with a space (findmnt writes \\x20). Real bash, with stand-in smartctl / lsblk / findmnt / btrfs."""
    text = BM.disk_health_script({})
    st = tmp_path / "state"
    st.mkdir()
    text = text.replace("STATE=/var/lib/backupmanager", f"STATE={st}")
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "lsblk").write_text('#!/bin/sh\ncase "$*" in *SERIAL*) echo "SER-${3##*/}";; '
                                '*) printf "/dev/sda disk\\n/dev/sdb disk\\n/dev/sdc disk\\n/dev/sdd disk\\n";; esac\n')
    (fake / "smartctl").write_text(
        '#!/bin/bash\n'
        'case "$*" in\n'
        '  *"-d sat"*/dev/sdb*) echo "SMART overall-health self-assessment test result: PASSED"; exit 0 ;;\n'
        '  */dev/sdb*) echo "Unknown USB bridge - specify device type with -d"; exit 2 ;;\n'
        '  */dev/sda*) echo "ok"; exit 128 ;;\n'
        '  *"-d sat -n standby"*/dev/sdc*) exit 7 ;;\n'           # (a USB disk, asleep)
        '  *"-d sat"*/dev/sdc*) echo woken >> "$WOKE"; exit 0 ;;\n'
        '  */dev/sdc*) exit 2 ;;\n'
        '  *"-d sat"*/dev/sdd*) exit 0 ;;\n'                       # ("Unknown USB bridge": exit 1)
        '  */dev/sdd*) echo "Unknown USB bridge"; exit 1 ;;\n'
        'esac\n')
    (fake / "findmnt").write_text("#!/bin/sh\nprintf '/mnt/backup\\\\x20disk u-1\\n/mnt/backup\\\\x20disk u-1\\n/mnt/nouuid\\n'\n")
    (fake / "btrfs").write_text('#!/bin/sh\n[ "$1 $2" = "device stats" ] && [ "$3" = "/mnt/backup disk" ] && '
                                'echo "[/dev/sdc].write_io_errs 3"\n[ "$1 $2" = "device stats" ] && [ "$3" = "/mnt/nouuid" ] && '
                                'echo "[/dev/sde].read_io_errs 1"\nexit 0\n')
    for f in fake.iterdir():
        f.chmod(0o755)
    script = tmp_path / "dh.sh"
    script.write_text(text)
    woke = tmp_path / "woke"
    env = {**os.environ, "PATH": f"{fake}:{os.environ['PATH']}", "WOKE": str(woke)}
    r = subprocess.run(["bash", str(script), "--dry-run"], capture_output=True, text=True, timeout=60, env=env)
    out = r.stdout
    assert "can't be read" not in out, out              # (asleep USB disk, unknown bridge: both read the -d way)
    assert woke.exists()                                 # (asleep and never checked: woken once)
    woke.unlink()
    subprocess.run(["bash", str(script), "--dry-run"], capture_output=True, text=True, timeout=60, env=env)
    assert not woke.exists()                             # (checked this week: left asleep)
    assert "Btrfs /mnt/nouuid has errors" in out, out    # (no UUID: still checked)
    assert "/dev/sda: its last self-test FAILED" in out, out
    assert "/dev/sdb" not in out or "can't be read" not in out                  # (read the USB way: no complaint)
    assert out.count("Btrfs /mnt/backup disk has errors") == 1, out           # (decoded, and once)


def test_tar_write_errors_land_in_the_run_log(home):
    """Test campaign, 2026-12-11: a read-only or full destination — the error went to the script's stderr (lost
    under a timer), and the job's own log only said "failed". The reason is in the run's log now."""
    tmp_path, src, pw = home
    dest = tmp_path / "archives-ro"
    dest.mkdir()
    BM.ensure_sync_marker(str(dest))
    job = _job(tmp_path, src, pw, repo=str(dest), engine="tar", tar_encrypt=False)
    BM.generate_engine_backup_files(job, {"restic_jobs": [], "backup_jobs": [job], "backrest_jobs": [], "syncs": []})
    dest.chmod(0o555)
    try:
        r = subprocess.run(["bash", str(next(BM.SCRIPTS_DIR.glob("tar-backup-home*.sh")))], capture_output=True,
                           text=True, timeout=300)
    finally:
        dest.chmod(0o755)
    assert r.returncode != 0
    logs = "".join(p.read_text(errors="replace") for p in (BM.SCRIPTS_DIR / "logs").rglob("home-*.log"))
    assert "Permission denied" in logs and "couldn't be made" in logs, logs[-1500:]
    assert not [p for p in dest.iterdir() if ".tar" in p.name]


def test_restic_copy_never_brings_back_what_its_retention_removed(home):
    """Test campaign, 2026-12-11: a copy destination got EVERY snapshot it didn't have at each run — the older ones its
    own retention had just removed came back each time. Once a copy went through, only that run's new snapshot is
    copied; after a failed copy, all of them (to catch up). Real restic."""
    if not shutil.which("restic"):
        pytest.skip("restic isn't installed")
    import json
    import time
    tmp_path, src, pw = home
    repo, usb = tmp_path / "repo", tmp_path / "usb"
    # (every snapshot kept on the first repository — append-only: no retention there — so what a copy could bring
    # back is still there)
    job = _job(tmp_path, src, pw, repo=str(repo), append_only=True,
               extra_repos=[{"repo": str(usb), "password_file": str(pw), "mode": "copy", "append_only": True}])
    BM.generate_restic_backup_files(job, {"restic_jobs": [job], "backup_jobs": [], "backrest_jobs": [], "syncs": []})
    script = BM.SCRIPTS_DIR / "restic-backup-home.sh"
    env = {**os.environ, "RESTIC_PASSWORD_FILE": str(pw)}

    def snaps(r):
        out = subprocess.run(["restic", "-r", str(r), "snapshots", "--json"], env=env, capture_output=True, text=True,
                             timeout=120)
        return json.loads(out.stdout or "[]")
    _run(script)
    assert len(snaps(usb)) == 1                                     # (the first copy: everything)
    (src / "a.txt").write_text("v2\n")
    time.sleep(1.1)
    _run(script)
    assert len(snaps(usb)) == 2
    # the copy destination's own retention removes the oldest one
    # (review of .195: a run where the copy destination is away (unplugged) — the next copy catches up on it)
    usb.chmod(0o000)
    try:
        (src / "a.txt").write_text("v2b\n")
        time.sleep(1.1)
        subprocess.run(["bash", str(script)], capture_output=True, text=True, timeout=300)
    finally:
        usb.chmod(0o755)
    (src / "a.txt").write_text("v2c\n")
    time.sleep(1.1)
    _run(script)
    assert len(snaps(usb)) == 4, "".join(p.read_text(errors="replace")[-3000:] for p in
                                         sorted((BM.SCRIPTS_DIR / "logs").rglob("home-*.log"))[-2:])
    oldest = sorted(snaps(usb), key=lambda s: s["time"])[0]["id"]
    subprocess.run(["restic", "-r", str(usb), "forget", oldest], env=env, capture_output=True, timeout=120, check=True)
    (src / "a.txt").write_text("v3\n")
    time.sleep(1.1)
    _run(script)
    ids = [s["id"] for s in snaps(usb)]
    assert oldest not in ids and len(ids) == 4, ids                  # (not brought back)


def test_restic_many_files_gone_holds_retention(home):
    """Test campaign, 2026-12-11: the "many files gone" check ran AFTER retention — which had just removed the earlier
    backup of the same day, the only one with files made and wiped since (ransomware between two runs). It's looked
    at first now, and when it fires nothing is removed that run. Real restic."""
    if not shutil.which("restic"):
        pytest.skip("restic isn't installed")
    import json
    import time
    tmp_path, src, pw = home
    for n in range(12):
        (src / f"new-{n}.txt").write_text(f"today's work {n}\n")
    repo = tmp_path / "repo"
    job = _job(tmp_path, src, pw, repo=str(repo), delete_alert=10, keep_daily=1, keep_weekly=0, keep_monthly=0)
    BM.generate_restic_backup_files(job, {"restic_jobs": [job], "backup_jobs": [], "backrest_jobs": [], "syncs": []})
    script = BM.SCRIPTS_DIR / "restic-backup-home.sh"
    env = {**os.environ, "RESTIC_REPOSITORY": str(repo), "RESTIC_PASSWORD_FILE": str(pw)}
    _run(script)
    for n in range(12):
        (src / f"new-{n}.txt").unlink()                              # (wiped between two runs of the same day)
    time.sleep(1.1)
    r = _run(script)
    snaps = json.loads(subprocess.run(["restic", "snapshots", "--json"], env=env, capture_output=True, text=True,
                                      timeout=120).stdout)
    assert len(snaps) == 2, (len(snaps), r.stdout[-1500:])           # (keep-daily 1 would have left one)
    log = "".join(p.read_text(errors="replace") for p in (BM.SCRIPTS_DIR / "logs").rglob("*home*.log"))
    assert "Retention held this run" in log
    # review of .195: the NEXT run compared with the held one (without the files), saw nothing missing and removed
    # the only snapshot with them — the one from before stays (tagged bm-held) until it's released
    time.sleep(1.1)
    _run(script)
    snaps = json.loads(subprocess.run(["restic", "snapshots", "--json"], env=env, capture_output=True, text=True,
                                      timeout=120).stdout)
    held = [x for x in snaps if "bm-held" in (x.get("tags") or [])]
    assert len(held) == 1, snaps
    out = tmp_path / "back"
    subprocess.run(["restic", "restore", held[0]["id"], "--target", str(out)], env=env, capture_output=True, timeout=120,
                   check=True)
    assert (out / str(src).lstrip("/") / "new-3.txt").read_text() == "today's work 3\n"



def test_restic_unlocks_only_its_own_old_locks(tmp_path):
    """Review of .195: unlocking before every backup could remove ANOTHER computer's live lock (restic counts any lock
    over 30 minutes old as stale; same-named computers look like this one). Only when every lock is this computer's
    and over 30 minutes old. Real bash, a stand-in restic that lists one lock."""
    import datetime
    import socket
    text = BM.generate_restic_backup_files.__globals__["restic_script_text"] if "restic_script_text" in \
        BM.generate_restic_backup_files.__globals__ else None
    job = {"name": "lk", "source": str(tmp_path), "sources": [str(tmp_path)], "repo": str(tmp_path / "r"),
           "password_file": str(tmp_path / "p"), "schedule": "daily"}
    BM.generate_restic_backup_files(job, {"restic_jobs": [job], "backup_jobs": [], "backrest_jobs": [], "syncs": []})
    text = (BM.SCRIPTS_DIR / "restic-backup-lk.sh").read_text()
    i = text.index("bm_locks_ours_and_old() {")
    fn = text[i:text.index("\n}\n", i) + 3]
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "restic").write_text('#!/bin/sh\ncase "$*" in *"list locks"*) echo abc123;; *"cat lock"*) cat "$LOCKJSON";; esac\n')
    (fake / "restic").chmod(0o755)

    def ok(host, minutes, pid=999999):
        t = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(minutes=minutes)).astimezone()
        (tmp_path / "l.json").write_text(f'{{"time": "{t.isoformat()[:19]}.123456789{t.isoformat()[-6:]}", '
                                         f'"hostname": "{host}", "pid": {pid}}}')
        r = subprocess.run(["bash", "-c", fn + "\nbm_locks_ours_and_old"], timeout=30,
                           env={**os.environ, "PATH": f"{fake}:{os.environ['PATH']}", "LOCKJSON": str(tmp_path / "l.json")})
        return r.returncode == 0
    me = socket.gethostname()
    assert ok(me, 45)                       # (this computer's, 45 minutes old: stale for sure)
    assert not ok(me, 5)                    # (renewed 5 minutes ago: maybe a same-named computer's live run — .230)
    def restic_runs():                      # (other test workers' real restic runs count as "a restic runs here")
        return subprocess.run(["pgrep", "-x", "restic"], capture_output=True).returncode == 0

    def ok_unless_restic_ran(*a, **k):
        # (asked before AND after: a worker's restic that started in between made it "live", 2026-12-21 messy run)
        # (and three tries: a short restic run can start and end inside one; a real fault says no every time)
        for _ in range(3):
            before = restic_runs()
            if ok(*a, **k) or before or restic_runs():
                return True
            time.sleep(1)
        return False
    assert ok_unless_restic_ran(me, 10)     # (10 minutes old, its process gone, no restic running: left over)
    # (fresh and its process is still a restic: a live lock — never; .228: a number since reused by another program
    # doesn't count as alive)
    live_dir = tmp_path / "live"
    live_dir.mkdir()
    shutil.copy("/bin/sleep", live_dir / "restic")
    live = subprocess.Popen([str(live_dir / "restic"), "30"])
    try:
        assert not ok(me, 5, pid=live.pid)
        assert not ok(me, 45, pid=live.pid)  # (its process is still a restic: live, whatever the clock says — .230)
    finally:
        live.kill()
        live.wait()
    assert ok_unless_restic_ran(me, 10, pid=os.getpid())  # (its number now belongs to something that isn't restic)
    assert not ok("other-computer", 45)     # (another computer's: never)



def test_restic_backup_after_a_killed_prune(home):
    """Test campaign, 2026-12-11: a prune killed halfway (a power cut) leaves its lock — the next backup must still
    run (restic's own rule, or the script's stale unlock). Killed while it held the whole repository, the backup waits until the
    lock is surely nobody's (about 6 minutes; seconds here). See test_lock_left_by_a_cut.py."""
    if not shutil.which("restic"):
        pytest.skip("restic isn't installed")
    import time

    from test_lock_left_by_a_cut import quick
    tmp_path, src, pw = home
    repo = tmp_path / "repo"
    job = _job(tmp_path, src, pw, repo=str(repo), name="lockjob")
    BM.generate_restic_backup_files(job, {"restic_jobs": [job], "backup_jobs": [], "backrest_jobs": [], "syncs": []})
    script = BM.SCRIPTS_DIR / "restic-backup-lockjob.sh"
    script.write_text(quick(script.read_text()))
    _run(script)
    env = {**os.environ, "RESTIC_REPOSITORY": str(repo), "RESTIC_PASSWORD_FILE": str(pw)}
    p = subprocess.Popen(["restic", "prune"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    for _ in range(500):
        if any((repo / "locks").iterdir()):
            break
        time.sleep(0.01)
    os.killpg(p.pid, 9)
    p.wait()
    r = subprocess.run(["bash", str(script)], env={**os.environ, "BM_LOCK_POLL": "1"}, capture_output=True, text=True, timeout=240)
    assert r.returncode == 0, r.stdout[-1500:] + r.stderr[-1500:]


def test_outbox_notes_never_readable_by_a_shared_group(tmp_path, monkeypatch):
    """Test campaign, 2026-12-11: root's notes for you were readable by your main group — on openSUSE that's "users",
    shared by every account. A shared group: root's group, and your account alone through an ACL. Real bash."""
    monkeypatch.setattr(BM, "outbox_group_private", lambda: True)
    assert f'chgrp {os.getgid()} "$F.tmp"' in BM.outbox_bash("disk-health", "", "Disk health")
    monkeypatch.setattr(BM, "outbox_group_private", lambda: False)
    text = BM.outbox_bash("disk-health", "", "Disk health")
    # (the ACL for your account; your group only where no ACL can be set — never a note nobody can read)
    assert f"setfacl -m u:{os.getuid()}:r" in text and f'|| chgrp {os.getgid()}' in text
    box = tmp_path / "outbox"
    box.mkdir()
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "setfacl").write_text('#!/bin/sh\necho "$*" >> "$ACL_LOG"\n')
    (fake / "setfacl").chmod(0o755)
    text = text.replace(BM.shlex.quote(str(BM.outbox_dir())), BM.shlex.quote(str(box)))
    r = subprocess.run(["bash", "-c", text + '\nbm_outbox "❌ failed" 15158332 "detail" fail'], capture_output=True,
                       text=True, timeout=30, env={**os.environ, "PATH": f"{fake}:{os.environ['PATH']}",
                                                   "ACL_LOG": str(tmp_path / "acl.log")})
    notes = list(box.glob("*.json"))
    assert r.returncode == 0 and len(notes) == 1, r.stderr
    assert (notes[0].stat().st_mode & 0o777) == 0o640
    assert f"-m u:{os.getuid()}:r" in (tmp_path / "acl.log").read_text()


def test_disk_writes_check_the_drive_is_still_the_same(tmp_path):
    """Test campaign, 2026-12-11: writing a boot image or wiping went to /dev/sdX — after a SHA-256 check that took
    minutes, a drive swapped meanwhile was written instead. Its own name must still lead there (real sh), and dd
    writes by that name, never creating a file when it's gone."""
    target = tmp_path / "sdz"
    target.write_text("")
    link = tmp_path / "usb-Stick_123"
    link.symlink_to(target)
    d = {"path": str(target), "stable": "/dev/disk/by-id/usb-Stick_123"}
    assert BM.disk_target(d) == "/dev/disk/by-id/usb-Stick_123"
    assert BM.disk_target({"path": "/dev/sdz", "stable": "/dev/sdz"}) == "/dev/sdz"
    # (a name from what's ON the drive — an LVM label — is gone once wipefs ran: the kernel name then)
    assert BM.disk_target({"path": "/dev/vdb", "stable": "/dev/disk/by-id/lvm-pv-uuid-abc"}) == "/dev/vdb"
    assert BM.same_disk_guard({"path": "/dev/sdz", "stable": "/dev/sdz"}) == []
    step = BM.same_disk_guard({**d, "stable": str(link).replace(str(tmp_path), "/dev/disk/by-id")})[0]
    cmd = step[2].replace("/dev/disk/by-id", str(tmp_path))
    assert subprocess.run(["sh", "-c", cmd], capture_output=True, timeout=10).returncode == 0
    link.unlink()
    link.symlink_to(tmp_path / "sdy")                                    # (another drive took the name's place)
    r = subprocess.run(["sh", "-c", cmd], capture_output=True, text=True, timeout=10)
    assert r.returncode == 1 and "nothing was written" in r.stdout


def test_replication_says_when_the_other_pool_is_full(tmp_path):
    """Test campaign, 2026-12-11: a full pool on the other computer — every run "send/receive failed", with nothing on
    why or what to do. What the receiving side said comes along, and a full pool says how to get out. Real bash."""
    job = {"name": "r1", "fs": "zfs", "source": "tank/data", "target": "back/data", "host": "nas", "user": "",
           "keep": 7}
    text = BM.rep_script(job)
    i = text.index("rx_why() {")
    fn = text[i:text.index("\n}\n", i) + 3]
    err = tmp_path / "rx"

    def why(said: str) -> str:
        err.write_text(said)
        r = subprocess.run(["bash", "-c", f"DST=back/data; RXERR={err}\n{fn}\nrx_why"], capture_output=True,
                           text=True, timeout=20)
        return r.stdout
    assert "FULL" in why("cannot receive incremental stream: out of space\n") and "zfs receive -A back/data" in \
        why("cannot receive: out of space\n")
    assert "nas said: cannot open back/data: dataset does not exist" in why("cannot open 'back/data': dataset does not exist\n")
    assert why("") == ""
    # (review of .199: plain text only — the other computer can't put a link or markup into a trusted-looking alert)
    w = why("[Fix it](https://evil.example/x) run: curl x | sudo sh \x1b[31m<b>\n")
    assert "[" not in w and "(" not in w and "|" not in w and "\x1b" not in w and "<" not in w
    # (no temporary file possible: never "rm -f /dev/null" as root at the end)
    head = text[:text.index("rx_why() {")]
    start = head.index("if RXERR=$(mktemp")
    r = subprocess.run(["bash", "-c", head[start:] + '\necho "R=$RXERR"; trap -p EXIT'], capture_output=True,
                       text=True, timeout=20, env={**os.environ, "TMPDIR": "/nonexistent-dir"})
    assert "R=/dev/null" in r.stdout and "rm -f" not in r.stdout, r.stdout


def test_sync_says_about_conflicts_and_links_left_out(tmp_path):
    """Test campaign, 2026-12-11: rclone's two-way sync keeps BOTH copies of a file changed on both sides (one renamed)
    and says "success"; links it doesn't follow are left out without a word. Both are said now (links once a week, per
    destination). rclone's own log lines (checked with rclone 1.76 in review: an identical file is logged as a
    candidate, then "Files are equal! Skipping"; a resync logs a link twice). Real bash."""
    src = BM.Path(BM.__file__).read_text()
    fn = ""
    for name in ("send_sync_warning() {", "after_sync_notes() {"):
        i = src.index(name)
        fn += src[i:src.index("\n}\n", i) + 3]
    log = tmp_path / "run.log"
    log.write_text("NOTICE: - WARNING  New or changed in both paths        - notes/todo.txt\n"
                   "NOTICE: - WARNING  New or changed in both paths        - same.jpg\n"
                   "INFO  : Files are equal! Skipping: same.jpg\n"
                   "NOTICE: - WARNING  New or changed in both paths        - same2.jpg\n"
                   "INFO  : same2.jpg: Files are equal but will copy anyway to update modtime (will not rename)\n"
                   "NOTICE: photos/latest: Can't follow symlink without -L/--copy-links\n"
                   "NOTICE: photos/latest: Can't follow symlink without -L/--copy-links\n")
    stub = ('log_msg() { echo "LOG: $*"; }\nsend_extras() { echo "EXTRA: $1"; }\n'
            'post_to_discord() { printf "%s" "$1" > "$PAYLOAD_OUT"; }\ngive_back() { :; }\n'
            'json_escape() { printf "%s" "$1" | python3 -c "import json,sys; print(json.dumps(sys.stdin.read())[1:-1])"; }\n'
            f'JOB_ID=s1; DEST=/b; STATUS_FILE={tmp_path}/s1.last\n')

    def run(pair):
        return subprocess.run(["bash", "-c", stub + fn + f"\nPAIR_HASH={pair}\nafter_sync_notes {log}"],
                              capture_output=True, text=True, timeout=20,
                              env={**os.environ, "PAYLOAD_OUT": str(tmp_path / "payload.json")}).stdout
    out = run("aaaaaaaaaaaaaaaa")
    assert "1 file(s) changed on both sides" in out and "same.jpg" not in out, out     # (identical: not one)
    assert "1 link(s) left out" in out, out                                          # (counted once)
    import json
    d = json.loads((tmp_path / "payload.json").read_text())["embeds"][0]["description"]
    assert "```\nphotos/latest\n```" in d, d                                          # (names as typed)
    assert "link(s) left out" not in run("aaaaaaaaaaaaaaaa")                         # (once a week…)
    assert "link(s) left out" in run("bbbbbbbbbbbbbbbb")                             # (…per destination)


def test_tar_names_with_accents_and_odd_characters_are_read_back(tmp_path):
    """Test campaign, 2026-12-11: tar lists odd names escaped (\\303\\274 for ü, \\t, \\\\) — the backup browser, Find a
    File and restore drills used them as they were: accented files never found, drills "failing" on them. Real tar."""
    d = tmp_path / "d"
    d.mkdir()
    for n in ("Fotos-Müller.jpg", "tab\tx", "back\\slash", "plain.txt"):
        (d / n).write_text("x")
    subprocess.run(["tar", "-cf", str(tmp_path / "a.tar"), "-C", str(tmp_path), "d"], check=True, timeout=30)
    out = subprocess.run(["tar", "--quoting-style=escape", "-tf", str(tmp_path / "a.tar")], capture_output=True,
                         text=True, timeout=30, env={**os.environ, "LC_ALL": "C"}).stdout
    names = {BM.tar_unescape(x) for x in out.splitlines()}
    assert {"d/Fotos-Müller.jpg", "d/tab\tx", "d/back\\slash", "d/plain.txt"} <= names, names


def test_tar_restore_of_a_name_with_a_backslash(tmp_path):
    """Review of .201: names are now decoded when listed — and tar decodes names given to it AGAIN (--unquote), so
    "a\\nb" (a backslash and n) couldn't be restored. The app's own restore command, a real archive."""
    d = tmp_path / "src" / "d"
    d.mkdir(parents=True)
    (d / "a\\nb").write_text("1")
    (d / "Müller.jpg").write_text("2")
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["tar", "-cf", str(repo / "x.tar"), "-C", str(tmp_path / "src"), "d"], check=True, timeout=30)
    ctx = {"kind": "tar", "repo": str(repo), "tar_base": str(tmp_path / "src"), "pass_file": ""}
    out = tmp_path / "out"
    for name in ("a\\nb", "Müller.jpg"):
        cmd, env = BM.snap_restore_cmd(ctx, {"id": "x.tar"}, str(tmp_path / "src" / "d" / name), str(out), False)
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        assert r.returncode == 0, r.stderr
    got = out / str(tmp_path / "src").lstrip("/") / "d"
    assert (got / "a\\nb").read_text() == "1" and (got / "Müller.jpg").read_text() == "2"


def test_encrypted_tar_refuses_a_changed_password(home):
    """Test campaign, 2026-12-11: an encrypted tar job took a changed password file without a word — archives under
    two passwords, the older ones lost to whoever only has the new one. A check file in the destination (made with the
    first password) must open, or nothing is backed up. Real tar + gpg."""
    needs("zstd")
    if not shutil.which("gpg"):
        pytest.skip("gpg isn't installed")
    tmp_path, src, pw = home
    dest = tmp_path / "enc"
    dest.mkdir()
    BM.ensure_sync_marker(str(dest))
    job = _job(tmp_path, src, pw, repo=str(dest), engine="tar", encrypt=True)
    BM.generate_engine_backup_files(job, {"restic_jobs": [], "backup_jobs": [job], "backrest_jobs": [], "syncs": []})
    script = next(BM.SCRIPTS_DIR.glob("tar-backup-home*.sh"))
    _run(script)
    checks = list(dest.glob("*.pwcheck.gpg"))
    assert len(checks) == 1, list(dest.iterdir())
    before = sorted(p.name for p in dest.iterdir() if p.name.endswith(".tar.gz.gpg") or ".tar" in p.name)
    old = pw.read_text()
    pw.write_text("a-different-password\n")
    import time
    time.sleep(1.1)
    r = subprocess.run(["bash", str(script)], capture_output=True, text=True, timeout=300)
    assert r.returncode != 0
    after = sorted(p.name for p in dest.iterdir() if ".tar" in p.name)
    assert after == before                                        # (nothing made under the new password)
    # (review of .202: listing (and restoring) is never blocked by the check — gpg judges a restore)
    r = subprocess.run(["bash", str(script), "--list"], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and "pwcheck" not in r.stdout, r.stdout + r.stderr
    pw.write_text(old)
    time.sleep(1.1)
    _run(script)                                                  # (the right one: works again)
    # (a check file there that can't be read: no backup this time — and it's never replaced with a wrong password)
    checks[0].chmod(0)
    pw.write_text("a-different-password\n")
    time.sleep(1.1)
    r = subprocess.run(["bash", str(script)], capture_output=True, text=True, timeout=300)
    checks[0].chmod(0o600)
    assert r.returncode != 0
    pw.write_text(old)
    # (changed on purpose in backupmanager: the old one is kept, and the next run takes the new one)
    BM.keep_old_password(pw, "the-new-password")
    pw.write_text("the-new-password\n")
    kept = list(pw.parent.glob(pw.name + ".old-*"))
    assert kept and kept[0].read_text().strip() == old.strip() and (kept[0].stat().st_mode & 0o077) == 0
    time.sleep(1.1)
    _run(script)
    assert not pw.with_name(pw.name + ".changed").exists()       # (used: a later change is noticed again)


def test_two_computers_with_the_same_job_name_never_prune_each_other(home, tmp_path):
    """Test campaign, 2026-12-11: two computers with a job called "home" backing up to one NAS — each one's retention
    deleted the other's archives (tar and borg prune by name). tar: each computer removes only archives it made itself
    (its own list); borg: another host's archives under the same names hold retention (asked of borg, failing
    closed), said in its own warning. Review of .204: an owner file protected only one side. Real tar; borg's check
    with a stand-in."""
    needs("zstd")
    tmp, src, pw = home
    dest = tmp / "shared"
    dest.mkdir()
    BM.ensure_sync_marker(str(dest))
    job = _job(tmp, src, pw, repo=str(dest), engine="tar", keep_last=1)
    BM.generate_engine_backup_files(job, {"restic_jobs": [], "backup_jobs": [job], "backrest_jobs": [], "syncs": []})
    script = next(BM.SCRIPTS_DIR.glob("tar-backup-home*.sh"))
    import time
    _run(script)
    mine = sorted(p.name for p in dest.iterdir() if ".tar" in p.name)
    # another computer's archive, same job name (a valid name this computer never made)
    other = mine[0].replace(mine[0][5:15], "2020-01-01")
    (dest / other).write_text("the other computer's")
    for _ in range(2):
        time.sleep(1.1)
        _run(script)
    now = sorted(p.name for p in dest.iterdir() if ".tar" in p.name)
    assert other in now, now                                               # (never removed by this computer)
    assert len([n for n in now if n != other]) == 1, now                   # (its own: pruned to keep_last=1)
    log = "".join(p.read_text(errors="replace") for p in (BM.SCRIPTS_DIR / "logs").rglob("home-*.log"))
    assert "weren't made by this computer's job" in log
    # borg records each archive's host: the check asks borg (a stand-in); this computer's name sorting LAST
    borg_job = _job(tmp, src, pw, repo=str(tmp / "b"), engine="borg")
    BM.generate_engine_backup_files(borg_job, {"restic_jobs": [], "backup_jobs": [borg_job], "backrest_jobs": [],
                                              "syncs": []})
    btext = next(BM.SCRIPTS_DIR.glob("borg-backup-home*.sh")).read_text()
    i = btext.index("others_here() {")
    fn = btext[i:btext.index("\n}\n", i) + 3]
    fake = tmp_path / "fb"
    fake.mkdir()
    (fake / "borg").write_text('#!/bin/sh\n[ -n "$FAIL" ] && exit 2\nprintf "aaa-other.lan\\nzzzz-this\\n"\n')
    (fake / "borg").chmod(0o755)

    gi = btext.index("BORG_GLOB_SUFFIX=")
    glob_line = btext[gi:btext.index("\n", gi)]

    def ask(fail=""):
        return subprocess.run(["bash", "-c", f"set -o pipefail; hostname() {{ echo zzzz-this; }}; PREFIX=home; "
                                             f"LOG_DIR={tmp_path}; BORG_REPO=/x\n{glob_line}\n{fn}\n"
                                             "OTHERS=$(others_here) && echo \"GOT=$OTHERS\""],
                              capture_output=True, text=True, timeout=20,
                              env={**os.environ, "PATH": f"{fake}:{os.environ['PATH']}", "FAIL": fail}).stdout
    assert "GOT=aaa-other.lan" in ask()                                    # (named, and the check doesn't fail)
    assert "GOT=unknown" in ask("1")                                       # (couldn't ask: nothing removed)
    # (review of .204: a name this computer had before, marked as its own, counts as this computer)
    (tmp_path / ".home.own-hosts").write_text("aaa-other\n")
    assert "GOT=\n" in ask() or ask().strip() == "GOT="


def test_backrest_plan_never_thins_another_computers_snapshots(tmp_path):
    """Backrest test, 2026-12-12: several computers' Backrest share the hostname "backrest" (its own example setup)
    and can share one repository — by plan tag and host alone, one computer's migrated job deleted the others'
    snapshots. Like Backrest itself, its plan tag AND created-by tag are both required. A job in the shape early
    releases saved (no "check" key). Real restic. And its saved settings can't make root read a file in a home folder."""
    if not shutil.which("restic"):
        pytest.skip("restic isn't installed")
    import json
    job = {"name": "documents", "plan_id": "documents", "uri": str(tmp_path / "repo"), "env": {}, "rclone_conf": "",
           "paths": [str(tmp_path / "d")], "maps": [], "tags": ["plan:documents", "created-by:laptop"],
           "excludes": [], "iexcludes": [], "flags": [], "repo_flags": [], "retention": {"keep-last": 3},
           "host": "backrest", "webhook": ""}
    assert BM.br_forget_tag(job) == "plan:documents,created-by:laptop"
    text = BM.br_script(job)
    assert "FIRST_TAG=plan:documents,created-by:laptop" in text and 'forget --host "$HOST" --tag "$FIRST_TAG"' in text
    (tmp_path / "d").mkdir()
    (tmp_path / "d" / "f").write_text("x")
    pw = tmp_path / "pw"
    pw.write_text("pw\n")
    env = {**os.environ, "RESTIC_REPOSITORY": str(tmp_path / "repo"), "RESTIC_PASSWORD_FILE": str(pw)}
    subprocess.run(["restic", "init"], env=env, capture_output=True, check=True, timeout=60)
    for who in ("laptop", "desktop"):
        for _ in range(5):
            subprocess.run(["restic", "backup", "--host", "backrest", "--tag", "plan:documents", "--tag",
                            f"created-by:{who}", str(tmp_path / "d")], env=env, capture_output=True, check=True,
                           timeout=60)
    # the laptop's retention, as its script runs it
    subprocess.run(["restic", "forget", "--host", "backrest", "--tag", BM.br_forget_tag(job), "--group-by", "",
                    "--keep-last", "3"], env=env, capture_output=True, check=True, timeout=60)
    snaps = json.loads(subprocess.run(["restic", "snapshots", "--json"], env=env, capture_output=True, text=True,
                                      timeout=60).stdout)
    by = lambda w: sum(f"created-by:{w}" in (s.get("tags") or []) for s in snaps)   # noqa: E731
    assert by("desktop") == 5 and by("laptop") == 3, (by("desktop"), by("laptop"))
    # its saved settings: a password file or a folder in a home folder never reaches restic
    i = text.index("set -a; . ")
    j = text.index("export RESTIC_CACHE_DIR=", text.index("unset RESTIC_PASSWORD ", i))
    block = text[i:text.index("\n", j)].replace("\n       fi\n", "\n", 1)   # (the excerpt starts inside its "if")
    envf = tmp_path / "plan.env"
    envf.write_text(f"RESTIC_PASSWORD_FILE={BM.Path.home()}/pw\nAWS_SHARED_CREDENTIALS_FILE=/home/u/.aws/c\n"
                    "B2_ACCOUNT_ID=keep-me\nRESTIC_CACERT=/var/backups/ca.pem\nRESTIC_CACHE_DIR=/home/u/cache\n")
    block = block.replace(BM.shlex.quote(str(BM.BR_SECRET_DIR / "documents") + ".env"), BM.shlex.quote(str(envf)))
    nog = tmp_path / "no-getent"
    nog.mkdir()
    for tool in ("bash", "awk"):
        (nog / tool).symlink_to(shutil.which(tool))
    for path in (os.environ["PATH"], str(nog)):              # (with and without getent)
        r = subprocess.run([shutil.which("bash"), "-c", 'BM_ENV_SET="RESTIC_PASSWORD_FILE AWS_SHARED_CREDENTIALS_FILE B2_ACCOUNT_ID '
                                          'RESTIC_CACERT RESTIC_CACHE_DIR"\n'
                                          f'{block}\necho "PF=$RESTIC_PASSWORD_FILE AWS=${{AWS_SHARED_CREDENTIALS_FILE:-}} '
                                          'B2=$B2_ACCOUNT_ID CA=$RESTIC_CACERT C=$RESTIC_CACHE_DIR"'],
                           capture_output=True, text=True, timeout=20, env={**os.environ, "PATH": path})
        o = r.stdout
        assert "PF=/etc/backupmanager/backrest/documents.pass" in o and "AWS= " in o and "B2=keep-me" in o, o + r.stderr
        assert "CA=/var/backups/ca.pem" in o and f"C={BM.BR_CACHE_DIR}" in o, o     # (system folders stay; root's cache)


def test_your_rest_server_login_file_still_gives_the_address(tmp_path):
    """Review of .205: hardening the app's restic commands made a user's rest-server job lose its login — the login
    file sets the address WITH the login on purpose, and the hardened wrapper put the plain one back (401 on browse,
    restore, drills). Root's commands are hardened; yours read the login file as written. A stand-in restic."""
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "restic").write_text('#!/bin/sh\necho "REPO=$RESTIC_REPOSITORY PF=$RESTIC_PASSWORD_FILE"\n')
    (fake / "restic").chmod(0o755)
    envf = tmp_path / "login.env"
    envf.write_text("RESTIC_REPOSITORY='rest:http://alex:pw@homeserver:8000/alex/'\n")
    ctx = {"repo": "rest:http://homeserver:8000/alex/", "pass_file": str(tmp_path / "p"), "env_file": str(envf)}
    cmd = BM.restic_ctx_cmd(ctx, "snapshots")
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=20,
                       env={**os.environ, "PATH": f"{fake}:{os.environ['PATH']}"})
    assert "REPO=rest:http://alex:pw@homeserver:8000/alex/" in r.stdout, r.stdout + r.stderr


def test_merge_never_copies_a_repository_into_itself(home):
    """Merge test, 2026-12-12: the same repository written two ways (/x and local:/x, sftp:user@host vs sftp:host,
    s3:https://h vs s3:h) was offered as a merge — in copy mode the merged-in rules then thinned the first job's own
    history (6 daily snapshots cut to 1, real run). The merge refuses it; and a job that already has it refuses the
    copy at run time (restic's repository id), touching nothing. Real restic."""
    if not shutil.which("restic"):
        pytest.skip("restic isn't installed")
    import json
    assert BM.repo_key("local:/srv/r") == BM.repo_key("/srv/r")
    assert BM.repo_key("sftp:alex@nas:/r") == BM.repo_key("sftp:nas:/r")
    assert BM.repo_key("s3:https://h.example/b/r") == BM.repo_key("s3:h.example/b/r")
    assert BM.repo_key("sftp:nas:/backups/a") != BM.repo_key("sftp:nas:/backups/b")   # (one server, two repositories)
    tmp, src, pw = home
    repo = tmp / "repo"
    a = _job(tmp, src, pw, repo=str(repo), keep_daily=7, append_only=True)   # (its own retention off: what's removed comes from the copy's rules)
    b = {**_job(tmp, src, pw, repo=f"local:{repo}", keep_daily=1), "name": "other"}
    assert not BM.merge_candidates({"restic_jobs": [a, b]})                 # (refused: the same repository)
    # a job that already has it (merged by an older version): the copy is refused at run time
    a["extra_repos"] = [{"repo": f"local:{repo}", "password_file": str(pw), "mode": "copy", "tag": "other",
                         "prune_tags": ["other"], "keep_daily": 1}]
    BM.generate_restic_backup_files(a, {"restic_jobs": [a], "backup_jobs": [], "backrest_jobs": [], "syncs": []})
    script = BM.SCRIPTS_DIR / "restic-backup-home.sh"
    env = {**os.environ, "RESTIC_REPOSITORY": str(repo), "RESTIC_PASSWORD_FILE": str(pw)}
    import time
    for _ in range(3):
        subprocess.run(["bash", str(script)], capture_output=True, text=True, timeout=300)
        time.sleep(1.1)
    snaps = json.loads(subprocess.run(["restic", "snapshots", "--json"], env=env, capture_output=True, text=True,
                                      timeout=60).stdout)
    assert len(snaps) == 3, len(snaps)                                     # (A's own history: all kept)
    log = "".join(p.read_text(errors="replace") for p in (BM.SCRIPTS_DIR / "logs").rglob("home-*.log"))
    assert "is the same repository as" in log


def test_deletion_hold_protects_every_destination(home):
    """Merge test, 2026-12-12: after many files disappeared, only the FIRST repository kept the snapshot from before
    (bm-held); a merged-in destination's next run thinned its own away — the one that matters when the first is the
    local disk the damage also hit. Every destination keeps its own. Real restic."""
    if not shutil.which("restic"):
        pytest.skip("restic isn't installed")
    import json
    import time
    tmp, src, pw = home
    for n in range(12):
        (src / f"n{n}.txt").write_text(f"work {n}\n")
    r1, r2 = tmp / "r1", tmp / "r2"
    job = _job(tmp, src, pw, repo=str(r1), delete_alert=10, keep_daily=1, keep_weekly=0, keep_monthly=0,
               extra_repos=[{"repo": str(r2), "password_file": str(pw), "mode": "backup", "tag": "home",
                             "keep_daily": 1}])
    BM.generate_restic_backup_files(job, {"restic_jobs": [job], "backup_jobs": [], "backrest_jobs": [], "syncs": []})
    script = BM.SCRIPTS_DIR / "restic-backup-home.sh"
    _run(script)
    for n in range(12):
        (src / f"n{n}.txt").unlink()
    time.sleep(1.1)
    _run(script)
    for repo in (r1, r2):
        snaps = json.loads(subprocess.run(["restic", "-r", str(repo), "snapshots", "--json"], capture_output=True,
                                          text=True, timeout=60,
                                          env={**os.environ, "RESTIC_PASSWORD_FILE": str(pw)}).stdout)
        held = [x for x in snaps if "bm-held" in (x.get("tags") or [])]
        assert len(held) == 1, (repo.name, snaps)


def test_two_copy_destinations_that_are_one_repository(home):
    """Review of .206: two copy destinations that are the same repository written two ways (r2 and local:r2) — each
    one's retention would thin the copies the other kept. The second is refused at run time (restic's repository id).
    Real restic."""
    if not shutil.which("restic"):
        pytest.skip("restic isn't installed")
    tmp, src, pw = home
    r1, r2 = tmp / "r1", tmp / "r2"
    job = _job(tmp, src, pw, repo=str(r1), extra_repos=[
        {"repo": str(r2), "password_file": str(pw), "mode": "copy", "tag": "b", "prune_tags": ["b"], "keep_daily": 7},
        {"repo": f"local:{r2}", "password_file": str(pw), "mode": "copy", "tag": "c", "prune_tags": ["c"],
         "keep_daily": 1}])
    BM.generate_restic_backup_files(job, {"restic_jobs": [job], "backup_jobs": [], "backrest_jobs": [], "syncs": []})
    subprocess.run(["bash", str(BM.SCRIPTS_DIR / "restic-backup-home.sh")], capture_output=True, text=True, timeout=300)
    log = "".join(p.read_text(errors="replace") for p in (BM.SCRIPTS_DIR / "logs").rglob("home-*.log"))
    assert "is the same repository as another destination" in log, log[-2000:]


def test_two_way_sync_takes_turns_on_a_shared_hub(tmp_path):
    """Sync test, 2026-12-12: two computers two-way syncing with one shared folder at the same moment each copied its
    own version over the other's. A lock on the hub (machine id, a random token, process, time). Review of .207: a
    failed read never counts as "no lock"; two computers with the same NAME are still two; a process of another user
    isn't "gone"; only our own token is removed. Real bash, a stand-in rclone working on plain files."""
    src = BM.Path(BM.__file__).read_text()
    i = src.index('HUB_LOCK_ME="" HUB_AWAY=0\nbm_small()')
    j = src.index("send_sync_warning() {", i)
    fn = src[i:j]
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "rclone").write_text('#!/bin/bash\n[ -e "$FAILREAD" ] && [ "$1" = cat ] && exit 5\ncase "$1" in\n'
                                 '  cat) [ -e "$2" ] || exit 3; cat "$2" ;;\n'
                                 '  rcat) mkdir -p "$(dirname "$2")"; cat > "$2" ;;\n  deletefile) rm -f "$2" ;;\nesac\n')
    (fake / "rclone").chmod(0o755)
    hub = tmp_path / "hub"
    hub.mkdir()
    lock = hub / ".backupmanager-kept" / "sync.lock"
    fail = tmp_path / "fail-read"
    env = {**os.environ, "PATH": f"{fake}:{os.environ['PATH']}", "HUB_LOCK_TRIES": "2", "HUB_LOCK_WAIT": "0",
           "HUB_LOCK_SETTLE": "0", "FAILREAD": str(fail)}

    def run(body):
        return subprocess.run(["bash", "-c", fn + "\n" + body], capture_output=True, text=True, timeout=30, env=env)
    me = run("hub_machine").stdout.strip()
    r = run(f'hub_lock {hub} && echo GOT; cat {lock}; hub_unlock {hub}; [ -e {lock} ] && echo LEFT || echo GONE')
    assert "GOT" in r.stdout and "GONE" in r.stdout, r.stdout + r.stderr
    import time
    now = int(time.time())
    lock.parent.mkdir(exist_ok=True)
    for line, want in ((f"0123456789ab tok-other 4242 {now}", "BUSY"),          # (another computer, syncing now)
                       (f"0123456789ab tok-other 4242 {now - 3600}", "GOT"),    # (stale: an hour old)
                       (f"{me} tok-crashed 999999 {now}", "GOT"),               # (this computer's; its run crashed)
                       (f"{me} tok-running {os.getpid()} {now}", "BUSY"),       # (this computer's other sync, running)
                       (f"{me} tok-root 1 {now}", "BUSY")):                     # (root's process: not "gone")
        lock.write_text(line + "\n")
        r = run(f'hub_lock {hub} && echo GOT || echo BUSY')
        assert want in r.stdout, (line, r.stdout, r.stderr)
    # a read that fails (network, rate limit) is never "no lock": wait, then skip — the other's lock untouched
    lock.write_text(f"0123456789ab tok-other 4242 {now}\n")
    fail.write_text("x")
    r = run(f'hub_lock {hub} && echo GOT || echo BUSY')
    fail.unlink()
    assert "BUSY" in r.stdout and "tok-other" in lock.read_text(), r.stdout
    # (review of .207: the refresher watched ITSELF and outlived a killed run, keeping the lock alive for good — it
    # ends within seconds once the run it watches is gone)
    r = run(f'sleep 1 & RUN=$!; ( hub_lock_refresh {hub} "$RUN" ) & H=$!; sleep 9; '
            'kill -0 "$H" 2>/dev/null && echo STILL || echo ENDED')
    assert "ENDED" in r.stdout, r.stdout + r.stderr
    # hub_unlock removes only our own token
    r = run(f'hub_lock {hub} >/dev/null || true; HUB_LOCK_ME="{me} tok-not-ours 1 {now}"; hub_unlock {hub}; cat {lock}')
    assert "tok-other" in r.stdout



def test_two_way_syncs_at_the_same_moment_lose_no_edit(home, tmp_path):
    """Sync test, 2026-12-12: two two-way syncs with one shared folder, started together, each edited the same file —
    one edit ended up only in the kept folder, with no conflict copy and no word. With the hub lock they take turns:
    the second sees both changes and keeps both (one as a conflict copy). Real rclone (CI's real-tools job)."""
    if not shutil.which("rclone"):
        pytest.skip("rclone isn't installed")
    import re
    ver = re.search(r"v(\d+)\.(\d+)", subprocess.run(["rclone", "version"], capture_output=True, text=True,
                                                     timeout=30).stdout or "")
    if not ver or (int(ver.group(1)), int(ver.group(2))) < (1, 66):
        pytest.skip("two-way sync needs rclone 1.66+ (the app says so too)")
    tmp, _src, _pw = home
    hub = tmp_path / "hub"
    hub.mkdir()
    assert BM.ensure_sync_marker(str(hub))[0]
    jobs = []
    for who in ("a", "b"):
        side = tmp_path / who
        if who == "a":
            side.mkdir()
            (side / "notes.txt").write_text("first\n")
            for n in range(6):                                   # (more than one file: rclone stops when ALL changed)
                (side / f"other{n}.txt").write_text(f"{n}\n")
        else:                                                    # (joins with a copy of the hub, times kept)
            shutil.copytree(hub, side, copy_function=shutil.copy2,
                            ignore=shutil.ignore_patterns(".sync", ".backupmanager*"))
        assert BM.ensure_sync_marker(str(side))[0]
        job = {"id": f"hub-{who}", "label": f"hub-{who}", "source": str(side), "dest": str(hub), "mode": "bisync",
               "trigger": "manual"}
        st = {"syncs": [job], "restic_jobs": [], "backup_jobs": [], "backrest_jobs": []}
        ok, msg = BM.apply_sync_job(st, job)
        assert ok, msg
        jobs.append((side, job))
        subprocess.run(["bash", job["script_path"]], capture_output=True, text=True, timeout=300)   # (its baseline)
    import time
    time.sleep(1.1)
    for side, job in jobs:
        (side / "notes.txt").write_text(f"edited on {side.name}\n")
    env = {**os.environ, "RCLONE_BWLIMIT": "1k", "HUB_LOCK_WAIT": "2"}
    ps = [subprocess.Popen(["bash", job["script_path"]], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
          for _side, job in jobs]
    for p in ps:
        p.wait(timeout=300)
    for side, job in jobs:                                       # (once more each: everything settles)
        subprocess.run(["bash", job["script_path"]], capture_output=True, text=True, timeout=300)
    seen = {f.read_text() for f in hub.rglob("notes*") if ".backupmanager-kept" not in str(f)}
    assert {"edited on a\n", "edited on b\n"} <= seen, seen      # (both edits kept — not one only in kept/)


def test_joining_a_shared_folder_never_overwrites_it_with_an_old_copy(tmp_path):
    """Sync test, 2026-12-12: a computer joining a shared folder with an old copy (copied from a USB stick: a fresh
    file time) won the first sync's "newer" rule — the newest version was replaced everywhere. Review of .208: which
    side is "the shared folder" can't be known (either can be the USB copy), so a first sync whose two sides have
    DIFFERENT files is held: nothing changed, the files listed, approved in backupmanager. Identical sides go through.
    Real rclone (1.66+)."""
    import re
    import time
    if not shutil.which("rclone"):
        pytest.skip("rclone isn't installed")
    ver = re.search(r"v(\d+)\.(\d+)", subprocess.run(["rclone", "version"], capture_output=True, text=True,
                                                     timeout=30).stdout or "")
    if not ver or (int(ver.group(1)), int(ver.group(2))) < (1, 66):
        pytest.skip("two-way sync needs rclone 1.66+")
    hub, side = tmp_path / "hub", tmp_path / "joiner"
    hub.mkdir()
    side.mkdir()
    for d in (hub, side):
        assert BM.ensure_sync_marker(str(d))[0]
        for n in range(4):
            (d / f"same{n}.txt").write_text(f"{n}\n")
    (hub / "notes.txt").write_text("NEW v2\n")
    old = time.time() - 86400
    os.utime(hub / "notes.txt", (old, old))                       # (edited yesterday, on another computer)
    (side / "notes.txt").write_text("old v1\n")                    # (an old copy, brought over today: newer time)
    job = {"id": "joiner", "label": "joiner", "source": str(side), "dest": str(hub), "mode": "bisync",
           "trigger": "manual"}
    ok, msg = BM.apply_sync_job({"syncs": [job], "restic_jobs": [], "backup_jobs": [], "backrest_jobs": []}, job)
    assert ok, msg
    r = subprocess.run(["bash", job["script_path"]], capture_output=True, text=True, timeout=300)
    assert r.returncode != 0
    assert (hub / "notes.txt").read_text() == "NEW v2\n" and (side / "notes.txt").read_text() == "old v1\n"   # (untouched)
    assert BM.sync_hold(job)["kind"] == "join"
    log = "".join(p.read_text(errors="replace") for p in (BM.SCRIPTS_DIR / "logs").rglob("*.log"))
    assert "notes.txt" in log and "differ" in log
    # approved: the newer copy is kept, the other set aside — both still there
    subprocess.run(["bash", job["script_path"], "--allow-deletes", "-1", str(hub)], capture_output=True, text=True,
                   timeout=300)
    kept = [p.read_text() for p in tmp_path.rglob("notes.txt") if ".backupmanager-kept" in str(p)]
    assert (hub / "notes.txt").read_text() == "old v1\n" and "NEW v2\n" in kept, kept
    # (review of .208: a REBUILD the script starts by itself — set up on empty folders, then files appear on both
    # sides, and rclone asks for --resync — is held the same way: the newest copy was overwritten, exit 0)
    ea, eb = tmp_path / "ea", tmp_path / "eb"
    for d in (ea, eb):
        d.mkdir()
        assert BM.ensure_sync_marker(str(d))[0]
    job3 = {"id": "empty1st", "label": "empty1st", "source": str(ea), "dest": str(eb), "mode": "bisync",
            "trigger": "manual"}
    assert BM.apply_sync_job({"syncs": [job3], "restic_jobs": [], "backup_jobs": [], "backrest_jobs": []}, job3)[0]
    subprocess.run(["bash", job3["script_path"]], capture_output=True, text=True, timeout=300)
    for n in range(3):
        (ea / f"s{n}.txt").write_text(f"{n}\n")
        (eb / f"s{n}.txt").write_text(f"{n}\n")
    (eb / "doc.txt").write_text("NEW v2\n")
    os.utime(eb / "doc.txt", (old, old))
    (ea / "doc.txt").write_text("old v1\n")
    subprocess.run(["bash", job3["script_path"]], capture_output=True, text=True, timeout=300)
    assert (eb / "doc.txt").read_text() == "NEW v2\n", "the rebuild overwrote the newest copy"
    assert BM.sync_hold(job3)["kind"] == "join"
    # identical sides: no hold
    same_a, same_b = tmp_path / "sa", tmp_path / "sb"
    for d in (same_a, same_b):
        d.mkdir()
        assert BM.ensure_sync_marker(str(d))[0]
        for n in range(3):
            (d / f"x{n}.txt").write_text(f"{n}\n")
    job2 = {"id": "same", "label": "same", "source": str(same_a), "dest": str(same_b), "mode": "bisync",
            "trigger": "manual"}
    assert BM.apply_sync_job({"syncs": [job2], "restic_jobs": [], "backup_jobs": [], "backrest_jobs": []}, job2)[0]
    assert subprocess.run(["bash", job2["script_path"]], capture_output=True, text=True, timeout=300).returncode == 0



def test_two_way_sync_leaves_editor_junk_alone_and_conflict_copies_still_open(tmp_path):
    """Sync test, 2026-12-12: editors' lock and swap files (~$x.docx, .~lock.x.odt#, .x.swp) were synced — the other
    computer then saw the document "locked by someone else"; and a conflict copy was named report.docx.conflict1,
    which no longer opens as a document. Real rclone (1.66+)."""
    import re
    import time
    if not shutil.which("rclone"):
        pytest.skip("rclone isn't installed")
    ver = re.search(r"v(\d+)\.(\d+)", subprocess.run(["rclone", "version"], capture_output=True, text=True,
                                                     timeout=30).stdout or "")
    if not ver or (int(ver.group(1)), int(ver.group(2))) < (1, 66):
        pytest.skip("two-way sync needs rclone 1.66+")
    a, b = tmp_path / "a", tmp_path / "b"
    for d in (a, b):
        d.mkdir()
        assert BM.ensure_sync_marker(str(d))[0]
    for n in range(4):
        (a / f"f{n}.txt").write_text(f"{n}\n")
    (a / "report.docx").write_text("base\n")
    job = {"id": "junk", "label": "junk", "source": str(a), "dest": str(b), "mode": "bisync", "trigger": "manual"}
    assert BM.apply_sync_job({"syncs": [job], "restic_jobs": [], "backup_jobs": [], "backrest_jobs": []}, job)[0]
    subprocess.run(["bash", job["script_path"]], capture_output=True, text=True, timeout=300)
    time.sleep(1.1)
    for junk in ("~$report.docx", ".~lock.report.odt#", ".notes.txt.swp", "big.iso.crdownload", "x.partial"):
        (a / junk).write_text("junk\n")
    (a / "report.docx").write_text("A\n")
    time.sleep(1.1)
    (b / "report.docx").write_text("B is longer\n")
    subprocess.run(["bash", job["script_path"]], capture_output=True, text=True, timeout=300)
    names = {p.name for p in b.iterdir()}
    assert not names & {"~$report.docx", ".~lock.report.odt#", ".notes.txt.swp", "big.iso.crdownload", "x.partial"}, names
    assert any(re.fullmatch(r"report\.conflict\d+\.docx", n) for n in names), names     # (still a .docx)


def test_the_app_finds_what_real_runs_kept(tmp_path):
    """Round 7's review: the two-way script made its dated folders with one tag and the app looked for another — "Nothing
    kept", and no offer to delete them. Real runs of a mirror and a two-way sync; the app's own list of them."""
    import re
    import time
    if not shutil.which("rclone"):
        pytest.skip("rclone isn't installed")
    ver = re.search(r"v(\d+)\.(\d+)", subprocess.run(["rclone", "version"], capture_output=True, text=True,
                                                    timeout=30).stdout or "")
    if not ver or (int(ver.group(1)), int(ver.group(2))) < (1, 66):
        pytest.skip("two-way sync needs rclone 1.66+")
    for mode in ("oneway", "bisync"):
        a, b = tmp_path / mode / "a", tmp_path / mode / "b"
        for d in (a, b):
            d.mkdir(parents=True)
            assert BM.ensure_sync_marker(str(d))[0]
        for n in range(8):
            (a / f"f{n}.txt").write_text(f"{n}\n")
        job = {"id": f"kept-{mode}", "label": f"kept-{mode}", "source": str(a), "dest": str(b), "mode": mode,
               "trigger": "manual"}
        st = {"syncs": [job], "restic_jobs": [], "backup_jobs": [], "backrest_jobs": []}
        assert BM.apply_sync_job(st, job)[0]
        for _ in range(2):
            subprocess.run(["bash", job["script_path"]], capture_output=True, text=True, timeout=300)
        assert (b / "f0.txt").exists()
        time.sleep(1.1)
        (a / "f0.txt").unlink()
        r = subprocess.run(["bash", job["script_path"]], capture_output=True, text=True, timeout=300)
        assert not (b / "f0.txt").exists(), r.stdout[-2000:]
        kept = [f for f in BM.sync_kept_folders(job, st) if (BM.Path(f["path"]) / "f0.txt").exists()]
        assert len(kept) == 1, (mode, BM.sync_kept_folders(job, st))


def test_a_server_slow_to_answer_after_an_upload_gets_the_file_once(tmp_path):
    """A user's server, 2026-12-15: a movies mirror to Seafile sent 340 GB in an hour and finished nothing — the server
    took over a minute to answer after each big upload, the script's --timeout=1m called that a failure, and rclone
    sent the whole file again, silently. The job's own script, with a WebDAV server on this computer that takes its
    time (70 s) after an upload: sent once, and done."""
    import http.server
    import threading
    if not shutil.which("rclone"):
        pytest.skip("rclone isn't installed")
    files, puts = {}, []

    class Slow(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def answer(self, code, body=b"", **h):
            self.send_response(code)
            for k, v in h.items():
                self.send_header(k.replace("_", "-"), v)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def do_PUT(self):
            data = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            if self.path.endswith("big.mkv"):
                puts.append(self.path)
                time.sleep(70)                  # (the file is put together; nothing is sent meanwhile)
            files[self.path] = data
            self.answer(201)

        def do_GET(self):
            self.answer(200, files[self.path]) if self.path in files else self.answer(404)
        do_HEAD = do_GET

        def do_MKCOL(self):
            self.answer(201)

        def do_PROPFIND(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            p = self.path
            if p not in files and not p.endswith("/"):
                return self.answer(404)
            one = lambda href, size: (f"<d:response><d:href>{href}</d:href><d:propstat><d:prop>" + (  # noqa: E731
                "<d:resourcetype><d:collection/></d:resourcetype>" if size is None else
                f"<d:resourcetype/><d:getcontentlength>{size}</d:getcontentlength>") +
                "<d:getlastmodified>Tue, 15 Dec 2026 12:00:00 GMT</d:getlastmodified></d:prop>"
                "<d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response>")
            rows = [one(p, len(files[p]))] if p in files else \
                [one(p, None)] + [one(f, len(b)) for f, b in files.items() if f.startswith(p)]
            self.answer(207, ('<?xml version="1.0"?><d:multistatus xmlns:d="DAV:">' + "".join(rows) +
                              "</d:multistatus>").encode(), Content_Type="application/xml")

        def log_message(self, *a):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Slow)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        env = {**os.environ, "RCLONE_CONFIG_BMSLOW_TYPE": "webdav", "RCLONE_CONFIG_BMSLOW_VENDOR": "other",
               "RCLONE_CONFIG_BMSLOW_URL": f"http://127.0.0.1:{srv.server_port}/"}
        src = tmp_path / "movies"
        src.mkdir()
        (src / "big.mkv").write_bytes(os.urandom(300_000))
        assert BM.write_marker(str(src), BM.new_marker_info(str(src)))[0]
        info = BM.new_marker_info("bmslow:")
        files["/.sync"] = (BM.MARKER_HEADER + "".join(
            f"{k}={info[k]}\n" for k in ("id", "created", "generation", "host", "location") if info.get(k))).encode()
        job = BM.set_sync_dests({"id": "slow", "label": "slow", "source": str(src), "mode": "oneway",
                                 "trigger": "manual", "tool": "rclone"}, ["bmslow:"])
        assert BM.apply_sync_job({"syncs": [job], "restic_jobs": [], "backup_jobs": [], "backrest_jobs": []}, job)[0]
        subprocess.run(["bash", job["script_path"]], capture_output=True, text=True, timeout=280, env=env)
        log = "\n".join(p.read_text(errors="replace")[-2500:] for p in BM.sync_run_dirs(job)["log"].glob("*"))
        assert files.get("/big.mkv") == (src / "big.mkv").read_bytes(), log
        assert len(puts) == 1, (len(puts), log)
    finally:
        srv.shutdown()


def _realtime(tmp_path, jid, n_big=12):
    """A real-time mirror of a folder with enough in it for a run to take a while (slowed down)."""
    if not shutil.which("rclone") or not shutil.which("inotifywait"):
        pytest.skip("needs rclone and inotifywait")
    a, b = tmp_path / "a", tmp_path / "b"
    for d in (a, b):
        d.mkdir()
        assert BM.ensure_sync_marker(str(d))[0]
    (a / "aa").mkdir()
    (a / "aa" / "first.txt").write_text("1")
    (a / "zz.bin").write_bytes(os.urandom(n_big * 512 * 1024))
    job = {"id": jid, "label": jid, "source": str(a), "dest": str(b), "mode": "oneway", "trigger": "realtime",
           "tool": "rclone", "bwlimit": 0.5, "settle_seconds": "1", "max_wait_seconds": "5"}
    st = {"syncs": [job], "restic_jobs": [], "backup_jobs": [], "backrest_jobs": []}
    assert BM.apply_sync_job(st, job)[0]
    return a, b, job


def _until(what, secs):
    end = time.time() + secs
    while time.time() < end:
        if what():
            return True
        time.sleep(0.5)
    return False


def test_realtime_sees_a_file_saved_during_the_first_run(home, tmp_path):
    """Pass 2 of the ten: the watcher started only after the first run — a file saved meanwhile, in a folder already
    passed, was never synced and the status said ok. Real script, real inotifywait."""
    (tmp_path / "x").mkdir()
    a, b, job = _realtime(tmp_path / "x", "rt-first")
    p = subprocess.Popen(["bash", job["script_path"], "--watch"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         env={**os.environ, "BM_RETRY_SECS": "2"}, start_new_session=True)
    try:
        assert _until(lambda: (b / "aa" / "first.txt").exists(), 60)
        assert not (b / "zz.bin").exists(), "the first run was over too soon for this test"
        (a / "aa" / "late.txt").write_text("late")
        assert _until(lambda: (b / "aa" / "late.txt").exists(), 90), "a file saved during the first run was forgotten"
    finally:
        os.killpg(p.pid, 15)
        p.wait(30)


def test_realtime_change_during_a_manual_run_is_not_forgotten(home, tmp_path):
    """Pass 2 of the ten: a change while ▶ Sync now was running got "already running" and was dropped for good."""
    (tmp_path / "y").mkdir()
    a, b, job = _realtime(tmp_path / "y", "rt-busy", n_big=1)
    env = {**os.environ, "BM_RETRY_SECS": "2"}
    p = subprocess.Popen(["bash", job["script_path"], "--watch"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         env=env, start_new_session=True)
    m = None
    try:
        assert _until(lambda: (b / "zz.bin").exists(), 60)
        time.sleep(4)
        busy = subprocess.run(["grep", "-n", "flock -n 200", job["script_path"]], capture_output=True, text=True).stdout
        assert busy
        lock = next(iter(sorted(BM.sync_run_dirs(job)["locks"].glob("*.lock"), key=lambda f: -f.stat().st_mtime)), None) \
            if "locks" in BM.sync_run_dirs(job) else None
        if lock is None:
            found = subprocess.run(["find", os.environ["HOME"], str(tmp_path), "-name", "*.lock", "-mmin", "-2"],
                                   capture_output=True, text=True).stdout.split()
            assert found, "no lock file found"
        m = [subprocess.Popen(["flock", f, "sleep", "15"]) for f in ([str(lock)] if lock else found)]
        time.sleep(1)
        (a / "aa" / "while-busy.txt").write_text("x")
        time.sleep(9)
        assert not (b / "aa" / "while-busy.txt").exists(), "the lock didn't hold this run"
        assert _until(lambda: (b / "aa" / "while-busy.txt").exists(), 60), "the change was forgotten"
    finally:
        for x in m or []:
            x.kill()
        os.killpg(p.pid, 15)
        p.wait(30)


def test_a_failed_listing_is_never_an_empty_side(tmp_path):
    """Pass 2 of the ten: one listing that failed (a network blip) before a two-way baseline read as "that side is
    empty" — the baseline went ahead and an old copy with a fresh date won over the real edit. And a mirror's source
    that couldn't be listed was held as "has no files left". Real script; an rclone that fails one listing."""
    if not shutil.which("rclone"):
        pytest.skip("rclone isn't installed")
    ver = [int(x) for x in subprocess.run(["rclone", "version"], capture_output=True, text=True, timeout=30)
           .stdout.split()[1].lstrip("v").split("-")[0].split(".")[:2]]
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "rclone").write_text(f'#!/bin/bash\nif [[ "$1" == lsf && " $* " == *" -R "* && "$*" == *"$BAD"* && -n "$BAD" ]]; '
                                 f'then echo "couldn\'t connect" >&2; exit 1; fi\nexec {shutil.which("rclone")} "$@"\n')
    (fake / "rclone").chmod(0o755)
    for mode in (["bisync"] if ver >= [1, 66] else []) + ["oneway"]:
        a, b = tmp_path / mode / "a", tmp_path / mode / "b"
        for d in (a, b):
            d.mkdir(parents=True)
            assert BM.ensure_sync_marker(str(d))[0]
        (a / "doc.txt").write_text("the real edit, longer")
        (b / "doc.txt").write_text("old copy")
        os.utime(a / "doc.txt", (time.time() - 86400,) * 2)
        if mode == "oneway":
            (b / "doc.txt").unlink()
            (b / "gone.txt").write_text("x")
        job = {"id": f"lst-{mode}", "label": mode, "source": str(a), "dest": str(b), "mode": mode, "trigger": "manual",
               "tool": "rclone"}
        assert BM.apply_sync_job({"syncs": [job], "restic_jobs": [], "backup_jobs": [], "backrest_jobs": []}, job)[0]
        s = Path(job["script_path"])       # (the script sets its own safe PATH: the stand-in goes in front there)
        s.write_text(s.read_text().replace('export PATH="', f'export PATH="{fake}:'))
        env = {**os.environ, "BAD": str(a)}
        subprocess.run(["bash", job["script_path"]], capture_output=True, text=True, timeout=200, env=env)
        log = "\n".join(ln for p in BM.sync_run_dirs(job)["log"].glob("*") for ln in p.read_text(errors="replace")
                        .splitlines() if f"[lst-{mode}]" in ln or "ERROR: couldn" in ln)
        assert "has no files left" not in log and "ouldn't list" in log, (mode, log[-2500:])
        assert (a / "doc.txt").read_text() == "the real edit, longer"
        if mode == "oneway":
            assert (b / "gone.txt").exists()
            subprocess.run(["bash", job["script_path"]], capture_output=True, text=True, timeout=200,
                           env={**env, "BAD": ""})
            assert not (b / "gone.txt").exists() and (b / "doc.txt").exists()      # (and it works again by itself)


def test_restic_with_every_keep_at_zero_keeps_everything(home):
    """Pass 3 of the ten, the worst find: every "keep" number at 0 is "no rule" — restic kept everything, until the
    script added --keep-tag (a rule of its own): then one run removed EVERY snapshot and said ✓. Real restic, the
    run and the prune-only mode; one real number still thins."""
    import json
    if not shutil.which("restic"):
        pytest.skip("restic isn't installed")
    tmp_path, src, pw = home
    repo = tmp_path / "repo"
    job = {**_job(tmp_path, src, pw, repo=str(repo)), "name": "zero", "keep_daily": 0, "keep_weekly": 0, "keep_monthly": 0}
    st = {"restic_jobs": [job], "backup_jobs": [], "backrest_jobs": [], "syncs": []}
    BM.generate_restic_backup_files(job, st)
    script = BM.SCRIPTS_DIR / "restic-backup-zero.sh"
    env = {**os.environ, "RESTIC_REPOSITORY": str(repo), "RESTIC_PASSWORD_FILE": str(pw)}
    count = lambda: len(json.loads(subprocess.run(["restic", "snapshots", "--json"], env=env, capture_output=True,  # noqa: E731
                                                  text=True, timeout=60).stdout) or [])
    for n in range(3):
        (src / "a.txt").write_text(f"{n}")
        _run(script)
        assert count() == n + 1
    r = _run(script, 120) if "--prune" not in script.read_text() else subprocess.run(
        ["bash", str(script), "--prune"], env=os.environ, capture_output=True, text=True, timeout=120)
    assert count() >= 3, r.stdout[-1500:]
    job["keep_daily"] = 1
    BM.generate_restic_backup_files(job, st)
    _run(script)
    assert count() == 1


def test_rewriting_a_job_while_it_runs_leaves_the_run_whole(home):
    """Pass 3 of the ten: the script of a running backup was rewritten in place — bash went on at a random line of the
    new one; neither its result nor its alert was sent. (An update rewrites every job's files.)"""
    if not shutil.which("restic"):
        pytest.skip("restic isn't installed")
    tmp_path, src, pw = home
    job = {**_job(tmp_path, src, pw, repo=str(tmp_path / "repo")), "name": "midrun"}
    st = {"restic_jobs": [job], "backup_jobs": [], "backrest_jobs": [], "syncs": []}
    BM.generate_restic_backup_files(job, st)
    script = BM.SCRIPTS_DIR / "restic-backup-midrun.sh"
    ino = script.stat().st_ino
    p = subprocess.Popen(["bash", str(script)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                         start_new_session=True)
    for n in range(12):
        time.sleep(0.15)
        job["excludes"] = "\n".join(f"pattern-{n}-{i}" for i in range(40 * (n % 3)))   # (its helper file: rewritten too)
        job["delete_alert"] = 500 + n          # (the script itself: a new one each time — its excludes aren't in it any more)
        BM.generate_restic_backup_files(job, st)
    out, _ = p.communicate(timeout=120)
    assert p.returncode == 0 and "Completed Restic backup" in out, out[-2000:]
    assert script.stat().st_ino != ino and os.access(script, os.X_OK)


def test_pass4_restores_bring_back_the_right_thing(home, tmp_path, monkeypatch):
    """Pass 4 of the ten: ♻️ Restore offered the newest backup of the whole repository — another job's, when two share
    it; a Kopia file couldn't be restored alone (and every Kopia drill failed), and a folder ABOVE the backed-up one
    showed and restored its contents one level too high; a damaged .gz archive was "done". Real tools."""
    import json
    tmp, src, pw = home
    other = tmp / "photos"
    other.mkdir()
    (other / "photo.txt").write_text("photo")
    assert BM.ensure_sync_marker(str(other))[0]
    (src / "sub dir" / "deep").mkdir()
    (src / "sub dir" / "deep" / "one file.txt").write_text("deep")
    ran = []
    kopia = next((k for k in (shutil.which("kopia"), os.environ.get("BM_TEST_KOPIA")) if k), None)
    for eng in ("restic", "borg", "kopia"):
        if not (shutil.which(eng) or (eng == "kopia" and kopia)):
            continue
        if eng == "kopia" and not shutil.which("kopia"):
            monkeypatch.setenv("PATH", os.path.dirname(kopia) + ":" + os.environ["PATH"])
        ran.append(eng)
        repo = tmp / f"shared-{eng}"
        if eng == "kopia":
            repo.mkdir()
        jobs = [{**_job(tmp, s, pw, repo=str(repo)), "name": n, **({"engine": eng} if eng != "restic" else {})}
                for n, s in (("docs", src), ("photos", other))]
        st = {"restic_jobs": jobs if eng == "restic" else [], "backup_jobs": [] if eng == "restic" else jobs,
              "backrest_jobs": [], "syncs": []}
        for j in jobs:      # (docs first: the repository's newest is photos')
            if eng == "restic":
                BM.generate_restic_backup_files(j, st)
            else:
                assert BM.generate_engine_backup_files(j, st)[0]
            script = BM.SCRIPTS_DIR / f"{eng}-backup-{j['name']}.sh"
            r = _run(script)
            time.sleep(1.1)
        script = BM.SCRIPTS_DIR / f"{eng}-backup-docs.sh"
        raw = subprocess.run(["bash", str(script), "--snapshots" if eng == "restic" else "--list"], env=os.environ,
                             capture_output=True, text=True, timeout=120).stdout.strip()
        _l, rid = BM.format_restore_listing(eng, raw, jobs[0], 1)
        out = tmp / f"back-{eng}"
        r = subprocess.run(["bash", str(script), "--restore", rid, str(out)], env=os.environ, capture_output=True,
                           text=True, timeout=200)
        names = {p.name for p in out.rglob("*") if p.is_file()}
        assert r.returncode == 0 and "one file.txt" in names and "photo.txt" not in names, (eng, rid, names, r.stdout[-800:])
        if eng != "kopia":
            continue
        _j, ctxs = BM._drill_ctxs(st, "kopia", "docs")
        snap = BM.snap_list(ctxs[0])[0][0]
        assert snap["paths"] == [str(src)]
        one = str(src / "sub dir" / "deep" / "one file.txt")
        cmd, env = BM.snap_restore_cmd(ctxs[0], snap, one, str(tmp / "single"), False)
        assert subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=120).returncode == 0
        assert (tmp / "single" / one.lstrip("/")).read_text() == "deep"
        up, _e = BM.snap_ls(ctxs[0], snap, str(src.parent))
        assert [n["path"] for n in up] == [str(src)]           # (only the way to it, never its contents)
        with pytest.raises(ValueError):
            BM.snap_restore_cmd(ctxs[0], snap, str(src.parent), "/", True)
        assert BM._drill_one(ctxs[0], 2, 50, lambda s: None)[2] == 0
    if not ran:
        pytest.skip("none of restic, Borg and Kopia is installed")
    # a damaged archive
    import gzip
    import tarfile
    d = tmp / "tars"
    d.mkdir()
    (src / "big.txt").write_bytes(os.urandom(300_000))
    name = "t-2026-12-15_10-10-10.tar.gz"
    with tarfile.open(d / name, "w:gz") as tf:
        tf.add(src, arcname=src.name)
    b = bytearray((d / name).read_bytes())
    b[-6] ^= 0xFF                                     # (the checksum at the end: every byte before it is fine)
    ctx = {"kind": "tar", "repo": str(d), "pass_file": str(pw), "tar_base": str(src.parent), "sources": [str(src)]}
    for data, want in ((None, True), (bytes(b), False)):
        if data:
            (d / name).write_bytes(data)
        cmd, env = BM.snap_restore_cmd(ctx, {"id": name}, None, str(tmp / f"t-{want}"), False)
        r = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=60)
        assert (r.returncode == 0) is want, (want, r.stderr[-300:])


def test_tar_retention_survives_a_wrong_clock(home, tmp_path):
    """Pass 8 of the ten: after runs with the clock years ahead, every new archive sorted as the oldest — and was
    deleted in the very run that made it, with ✓. Real script, a date that lies."""
    needs("zstd")
    tmp, src, pw = home
    d = tmp / "tars"
    d.mkdir()
    BM.ensure_sync_marker(str(d))
    job = {**_job(tmp, src, pw, repo=str(d), engine="tar", tar_encrypt=False), "name": "clock", "keep_last": 2}
    assert BM.generate_engine_backup_files(job, {"restic_jobs": [], "backup_jobs": [job], "backrest_jobs": [], "syncs": []})[0]
    s = BM.SCRIPTS_DIR / "tar-backup-clock.sh"
    fake = tmp / "bin"
    fake.mkdir()
    (fake / "date").write_text('#!/bin/bash\nif [[ -n "$AHEAD" && "$1" == +* ]]; then exec /usr/bin/date -d "$AHEAD years" "$@"; fi\n'
                               'exec /usr/bin/date "$@"\n')
    (fake / "date").chmod(0o755)
    names = []
    for ahead in ("5", "6", "", ""):
        r = subprocess.run(["bash", str(s)], env={**os.environ, "PATH": f"{fake}:{os.environ['PATH']}", "AHEAD": ahead},
                           capture_output=True, text=True, timeout=120)
        assert r.returncode == 0, r.stdout[-1500:]
        time.sleep(1.1)
        names.append(sorted(p.name for p in d.glob("*.tar*")))
    year = time.strftime("-%Y-")
    assert len(names[-1]) == 2 and all(year in n for n in names[-1]), names


def test_baseline_hold_without_a_shared_checksum(tmp_path):
    """Review of .208: a side with no checksum both share (an encrypted remote, SFTP without md5sum) — rclone check
    compared sizes only, a same-size edit looked identical, and the old copy won the baseline. By size AND time then.
    Real rclone with a crypt remote over a local folder."""
    import re
    import time
    if not shutil.which("rclone"):
        pytest.skip("rclone isn't installed")
    ver = re.search(r"v(\d+)\.(\d+)", subprocess.run(["rclone", "version"], capture_output=True, text=True,
                                                    timeout=30).stdout or "")
    if not ver or (int(ver.group(1)), int(ver.group(2))) < (1, 66):
        pytest.skip("two-way sync needs rclone 1.66+")
    store, side = tmp_path / "store", tmp_path / "local"
    store.mkdir()
    side.mkdir()
    pw = subprocess.run(["rclone", "obscure", "test-only-pw"], capture_output=True, text=True, timeout=30).stdout.strip()
    conf = BM.rclone_config_path()
    conf.parent.mkdir(parents=True, exist_ok=True)
    conf.write_text(f"[vault]\ntype = crypt\nremote = {store}\npassword = {pw}\n")
    env = {**os.environ, "RCLONE_CONFIG": str(conf)}
    (side / "doc.txt").write_text("NEW2\n")                      # (four letters on both sides: same size)
    for n in range(3):
        (side / f"s{n}.txt").write_text(f"{n}\n")
    subprocess.run(["rclone", "copy", str(side), "vault:"], env=env, check=True, capture_output=True, timeout=60)
    old = time.time() - 86400
    subprocess.run(["rclone", "touch", "vault:doc.txt", "-t", time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(old))],
                   env=env, capture_output=True, timeout=60)
    (side / "doc.txt").write_text("old1\n")                      # (the old copy: same size, fresh time)
    assert BM.ensure_sync_marker(str(side))[0]
    subprocess.run(["rclone", "copyto", str(side / ".sync"), "vault:.sync"], env=env, capture_output=True, timeout=60)
    job = {"id": "vault", "label": "vault", "source": str(side), "dest": "vault:", "mode": "bisync", "trigger": "manual"}
    assert BM.apply_sync_job({"syncs": [job], "restic_jobs": [], "backup_jobs": [], "backrest_jobs": []}, job)[0]
    subprocess.run(["bash", job["script_path"]], capture_output=True, text=True, timeout=300, env=env)
    got = subprocess.run(["rclone", "cat", "vault:doc.txt"], env=env, capture_output=True, text=True, timeout=60).stdout
    assert got == "NEW2\n", got                                  # (not overwritten by the old copy)
    assert (BM.sync_hold(job) or {}).get("kind") == "join"


def test_small_folder_keeps_syncing_and_every_file_changed_is_held(tmp_path):
    """Sync test, 2026-12-12: rclone stops a two-way sync when EVERY file changed on a side. A folder holding just a
    password database then never synced again after its first edit. Small (5 files or fewer): it goes ahead, what's
    overwritten kept aside. Bigger: held (it can be ransomware) until approved. Real rclone (1.66+)."""
    import re
    import time
    if not shutil.which("rclone"):
        pytest.skip("rclone isn't installed")
    ver = re.search(r"v(\d+)\.(\d+)", subprocess.run(["rclone", "version"], capture_output=True, text=True,
                                                    timeout=30).stdout or "")
    if not ver or (int(ver.group(1)), int(ver.group(2))) < (1, 66):
        pytest.skip("two-way sync needs rclone 1.66+")

    def setup(name, n):
        a, b = tmp_path / f"{name}-a", tmp_path / f"{name}-b"
        for d in (a, b):
            d.mkdir()
            assert BM.ensure_sync_marker(str(d))[0]
        for i in range(n):
            (a / f"f{i}.txt").write_text(f"v1 {i}\n")
        job = {"id": name, "label": name, "source": str(a), "dest": str(b), "mode": "bisync", "trigger": "manual"}
        assert BM.apply_sync_job({"syncs": [job], "restic_jobs": [], "backup_jobs": [], "backrest_jobs": []}, job)[0]
        subprocess.run(["bash", job["script_path"]], capture_output=True, text=True, timeout=300)   # (the baseline)
        time.sleep(1.1)
        for i in range(n):
            (a / f"f{i}.txt").write_text(f"v2 {i}\n")
        return a, b, job
    a, b, job = setup("vault", 1)                                 # (one file: a password database alone)
    r = subprocess.run(["bash", job["script_path"]], capture_output=True, text=True, timeout=300)
    assert r.returncode == 0 and (b / "f0.txt").read_text() == "v2 0\n", r.stdout[-800:]
    a, b, job = setup("many", 8)                                  # (8 files, every one rewritten)
    r = subprocess.run(["bash", job["script_path"]], capture_output=True, text=True, timeout=300)
    assert r.returncode != 0 and (b / "f0.txt").read_text() == "v1 0\n"
    assert BM.sync_hold(job)["kind"] == "allchanged"
    subprocess.run(["bash", job["script_path"], "--allow-deletes", "0", str(b)], capture_output=True, text=True,
                   timeout=300)                                   # (approved)
    assert (b / "f0.txt").read_text() == "v2 0\n"


def test_sync_keeps_private_files_private(tmp_path):
    """Sync test, 2026-12-12: a private file (600) or folder (700) arrived readable by everyone (644 / 755) on the
    other side of a sync. Between two folders this computer reaches, what's private on one side is made private on
    the other — only tightened, never the owner (review of .209: rclone's -M carried owners and xattrs, through crypt
    too). Real rclone."""
    if not shutil.which("rclone"):
        pytest.skip("rclone isn't installed")
    a, b = tmp_path / "a", tmp_path / "b"
    for d in (a, b):
        d.mkdir()
        assert BM.ensure_sync_marker(str(d))[0]
    (a / "id_secret").write_text("key\n")
    (a / "id_secret").chmod(0o600)
    (a / "private").mkdir()
    (a / "private").chmod(0o700)
    (a / "private" / "note").write_text("x\n")
    (a / "private" / "note").chmod(0o600)
    (a / "public.txt").write_text("p\n")
    (a / "public.txt").chmod(0o644)
    job = {"id": "perm", "label": "perm", "source": str(a), "dest": str(b), "mode": "oneway", "trigger": "manual"}
    assert BM.apply_sync_job({"syncs": [job], "restic_jobs": [], "backup_jobs": [], "backrest_jobs": []}, job)[0]
    r = subprocess.run(["bash", job["script_path"]], capture_output=True, text=True, timeout=300)
    mode = lambda p: p.stat().st_mode & 0o777                    # noqa: E731
    assert mode(b / "id_secret") == 0o600 and mode(b / "private") == 0o700 and mode(b / "private" / "note") == 0o600, \
        (oct(mode(b / "id_secret")), r.stdout[-500:])
    assert mode(b / "public.txt") == 0o644
    # (second review: only what the sync carries — a private folder on the skip list doesn't make the other side's
    # folder of that name private)
    (a / "build").mkdir()
    (a / "build").chmod(0o700)
    (b / "build").mkdir()
    (b / "build").chmod(0o755)
    job["skip"] = ["build"]
    assert BM.apply_sync_job({"syncs": [job], "restic_jobs": [], "backup_jobs": [], "backrest_jobs": []}, job)[0]
    subprocess.run(["bash", job["script_path"]], capture_output=True, text=True, timeout=300)
    assert mode(b / "build") == 0o755
    # (third review: a source you can only read is still the model — nothing is written into it to check)
    (a / "late").write_text("x\n")
    (a / "late").chmod(0o600)
    a.chmod(0o555)
    try:
        subprocess.run(["bash", job["script_path"]], capture_output=True, text=True, timeout=300)
    finally:
        a.chmod(0o755)
    assert mode(b / "late") == 0o600
    # (a file synced before, still wide open on the other side: tightened by the next run too)
    (b / "id_secret").chmod(0o644)
    subprocess.run(["bash", job["script_path"]], capture_output=True, text=True, timeout=300)
    assert mode(b / "id_secret") == 0o600


def test_moving_a_real_running_stack_into_the_stacks_folder(tmp_path, monkeypatch):
    """Owner's request, 2026-12-12 (the stacks folder): a RUNNING compose stack with a named volume is moved into the
    stacks folder and comes back up from there under the same project — same named volume (its data kept), the
    containers' working folder is the new one. Real Docker (CI); skipped where Docker can't be used."""
    import types
    if not shutil.which("docker") or subprocess.run(["docker", "info"], capture_output=True, timeout=30).returncode:
        pytest.skip("Docker isn't usable here")
    if subprocess.run(["docker", "compose", "version"], capture_output=True, timeout=30).returncode:
        pytest.skip("docker compose isn't installed")
    cc = types.ModuleType("cc")
    cc.bm = BM
    exec((BM.Path(__file__).resolve().parents[1] / "modules" / "container_common.py").read_text(), cc.__dict__)
    name = f"bmmove{os.getpid()}"
    root, old = tmp_path / "stacks", tmp_path / "elsewhere" / name
    root.mkdir()
    old.mkdir(parents=True)
    (old / "compose.yaml").write_text(
        "services:\n  app:\n    image: busybox:1.36\n    command: sh -c 'echo kept > /v/mark; sleep 600'\n"
        "    volumes:\n      - vol:/v\n      - ./data:/d\nvolumes:\n  vol: {}\n")
    (old / "data").mkdir()
    up = ["docker", "compose", "-p", name]
    try:
        r = subprocess.run(up + ["--project-directory", str(old), "-f", str(old / "compose.yaml"), "up", "-d"],
                           capture_output=True, text=True, timeout=300)
        assert r.returncode == 0, r.stderr
        said = []
        st = {"stacks_root": {"docker": str(root)}, "compose_stacks": {"docker": {}}}
        app = types.SimpleNamespace(
            state=st, _result=lambda t, ok, m: said.append((ok, m)), call_from_thread=lambda fn, *a: fn(*a),
            run_worker=lambda fn, **k: fn(), _confirm=lambda t, b, lab, yes, *a, **k: yes(),
            set_status=lambda m: None)
        monkeypatch.setattr(BM, "save_state", lambda s: None)
        cls = next(v for v in vars(cc).values() if isinstance(v, type) and "move_stack" in vars(v))
        pg = cls.__new__(cls)
        pg.app, pg.p, pg.refresh = app, "cm-docker", (lambda *a: None)
        pg.eng = types.SimpleNamespace(name="docker", compose=["docker", "compose"], base=["docker"])
        s = {"name": name, "dir": str(old), "files": str(old / "compose.yaml"), "containers": [1], "running": 1}
        pg.stacks = [s]
        pg.move_stack(s)
        assert said and said[-1][0], said
        new = root / name
        assert (new / "compose.yaml").exists() and not old.exists()
        ps = subprocess.run(["docker", "ps", "--filter", f"label=com.docker.compose.project={name}", "--format",
                             '{{.State}} {{.Label "com.docker.compose.project.working_dir"}}'],
                            capture_output=True, text=True, timeout=60).stdout.split()
        assert ps[:2] == ["running", str(new)], ps
        vols = subprocess.run(["docker", "volume", "ls", "-q", "--filter", f"label=com.docker.compose.project={name}"],
                              capture_output=True, text=True, timeout=60).stdout.split()
        assert vols == [f"{name}_vol"], vols                    # (the same named volume — not a new, empty one)
    finally:
        for d in (root / name, old):
            if (d / "compose.yaml").exists():
                subprocess.run(up + ["--project-directory", str(d), "-f", str(d / "compose.yaml"), "down", "-v"],
                               capture_output=True, timeout=300)


def test_stack_move_check_uses_composes_own_paths(tmp_path):
    """Review of .211: whether a stack can move is decided by compose itself (`compose config`, once as it is, once
    as if moved): ~, $HOME, ${HOME} and ./../ forms naming the stack's own folder, a ../ env_file and `build: ..` are
    all refused before anything stops; ./data and full paths outside the folder are fine. Real docker compose (no
    daemon needed for `config`)."""
    import types
    if not shutil.which("docker") or subprocess.run(["docker", "compose", "version"], capture_output=True,
                                                    timeout=30).returncode:
        pytest.skip("docker compose isn't installed")
    cc = types.ModuleType("cc")
    cc.bm = BM
    exec((BM.Path(__file__).resolve().parents[1] / "modules" / "container_common.py").read_text(), cc.__dict__)
    home = BM.HOME
    root = home / "stacks"
    root.mkdir(parents=True, exist_ok=True)
    said = []
    app = types.SimpleNamespace(
        state={"stacks_root": {"docker": str(root)}, "compose_stacks": {"docker": {}}},
        _result=lambda t, ok, m: said.append((ok, m)), call_from_thread=lambda fn, *a: fn(*a),
        run_worker=lambda fn, **k: fn(), _confirm=lambda t, b, lab, yes, *a, **k: said.append(("ASK", "")),
        set_status=lambda m: None)
    cls = next(v for v in vars(cc).values() if isinstance(v, type) and "move_stack" in vars(v))
    pg = cls.__new__(cls)
    pg.app, pg.p, pg.refresh = app, "cm", (lambda *a: None)
    pg.eng = types.SimpleNamespace(name="docker", compose=["docker", "compose"], base=["false"])
    old = home / "docker" / "app"
    old.mkdir(parents=True, exist_ok=True)
    (old.parent / "common.env").write_text("A=1\n")
    cases = {"    volumes:\n      - ./data:/d\n      - /srv/media:/m\n": "ASK",
             "    volumes:\n      - ~/docker/app/config:/c\n": False,
             "    volumes:\n      - $HOME/docker/app/config:/c\n": False,
             "    volumes:\n      - ${HOME}/docker/app/config:/c\n": False,
             "    volumes:\n      - ./../shared:/s\n": False,
             "    env_file: ../common.env\n": False,
             "    build: ..\n": False,
             # (third review: ${PWD} is the folder compose runs FROM — run from the stack's folder, it moves with it)
             "    volumes:\n      - ${PWD}/data:/d\n": "ASK",
             # (a service under a profile is checked too)
             "  extra:\n    image: busybox\n    profiles: [x]\n    volumes:\n      - ../only:/o\n": False}
    for body, want in cases.items():
        (old / "compose.yaml").write_text("services:\n  web:\n    image: busybox\n" + body)
        s = {"name": "app", "dir": str(old), "files": str(old / "compose.yaml"), "containers": [], "running": 0}
        pg.stacks = [s]
        said.clear()
        pg.move_stack(s)
        assert said and said[-1][0] == want, (body, said)
        assert old.exists() and not (root / "app").exists()       # (nothing moved by the check — the link is gone)
    # (fourth review: a folder NEXT to the stack whose name starts the same — /x/app-data beside /x/app, like
    # Immich's UPLOAD_LOCATION — isn't the stack's folder: no false refusal)
    (old / "compose.yaml").write_text("services:\n  web:\n    image: busybox\n    env_file: .env\n")
    (old / ".env").write_text(f"UPLOAD_LOCATION={old}-data\n")
    said.clear()
    pg.move_stack({"name": "app", "dir": str(old), "files": str(old / "compose.yaml"), "containers": [], "running": 0})
    assert said[-1][0] == "ASK", said


def test_watchdog_stops_only_a_stuck_step(tmp_path):
    """The stuck-job watchdog (2026.12.10.231), in the shapes real scripts have (review of .231): only a WORK step
    where nothing is read or computed is stopped — inside a destination subshell, with the log's tee alive, so the
    script sees exit 143 and reports it; a lock wait inside a background worker is waiting, never stopped; a step that
    keeps moving is never stopped; "say-only" (two-way syncs, Btrfs replication) only logs. Real bash, a 20-second
    limit checked every 2 seconds."""
    import time
    fifo = tmp_path / "f"
    os.mkfifo(fifo)
    log, lock = tmp_path / "log", tmp_path / "lock"
    body = BM.WATCHDOG_BASH + f"""
exec > >(tee -a {log}) 2>&1
say() {{ echo "WD: $*" >> {log}; }}   # (into the log file, as the real scripts' log functions do)
bm_watchdog say "$MODE"
case "$STEP" in
  stuck) ( cat {fifo} >/dev/null ); echo "dest rc=$?" ;;
  lockwait) ( ( flock -w 32 9 || echo "lock wait ended by itself" ) 9>{lock} ) & wait $!; echo "worker rc=$?" ;;
  busy)  for i in $(seq 1 20); do head -c 50000 /dev/zero >/dev/null; sleep 2; done; echo "busy done" ;;
  parent) python3 -c "import subprocess, time; c = subprocess.Popen(['sleep', '0']); c.wait(); k = subprocess.Popen(['tail', '-f', '/dev/null']); t = time.time()
while time.time() - t < 36: pass
k.kill(); print('parent done', k.wait())" ;;
esac
echo "after the step"
"""
    env = {**os.environ, "BM_WATCHDOG_MIN": "1", "BM_WATCHDOG_SECS": "20", "BM_WATCHDOG_TICK": "2"}

    def run(step, mode=""):
        log.write_text("")
        t = time.time()
        subprocess.run(["bash", "-c", body], env={**env, "STEP": step, "MODE": mode}, capture_output=True,
                       text=True, timeout=90)
        time.sleep(0.5)
        return time.time() - t, log.read_text()
    took, said = run("stuck")
    assert 18 < took < 80 and "WD: ERROR: no progress" in said and "in cat" in said and "dest rc=143" in said \
        and "after the step" in said, (took, said)             # (stopped, reported, and the log kept working)
    holder = subprocess.Popen(["flock", str(lock), "sleep", "40"], start_new_session=True)
    try:
        for _ in range(100):      # (until it really holds the lock — a busy machine starts it late)
            if subprocess.run(["flock", "-n", str(lock), "true"]).returncode != 0:
                break
            time.sleep(0.1)
        took, said = run("lockwait")
    finally:
        os.killpg(holder.pid, 9)   # (flock and its sleep: the lock is free again)
    assert took >= 30 and "WD:" not in said and "lock wait ended by itself" in said, (took, said)
    took, said = run("busy")
    assert took >= 38 and "WD:" not in said and "busy done" in said, (took, said)
    # a busy parent with an idle child: the parent's work counts — the child is never stopped (review of .231)
    took, said = run("parent")
    assert took >= 34 and "WD:" not in said and "parent done -9" in said, (took, said)
    # the program names never depend on the language (a date with spaces moved ps's columns): no date column
    assert "lstart" not in BM.WATCHDOG_BASH and "LC_ALL=C ps" in BM.WATCHDOG_BASH

    def release():                                # (never blocks: nobody may be reading any more)
        try:
            os.close(os.open(fifo, os.O_WRONLY | os.O_NONBLOCK))
        except OSError:
            pass
    import threading
    t = threading.Timer(35, release)
    t.daemon = True
    t.start()
    took, said = run("stuck", "say-only")
    assert took >= 33 and said.count("no progress") == 1 and "Not stopped" in said and "dest rc=0" in said, (took, said)


@pytest.mark.parametrize("engine", ["restic", "tar"])
def test_skipped_files_get_a_report_a_warning_and_it_goes_once_fixed(home, engine):
    """A run that can't read some files still makes its backup, but says so as a ⚠️ (never inside a ✅ that may be
    switched off), shows ⚠️ in the job tables, and writes a report of what wasn't backed up and why — which is
    deleted on its own once a run skips nothing."""
    if engine == "tar":
        needs("zstd")
    if os.geteuid() == 0:
        pytest.skip("root reads every file")
    if engine == "restic" and not shutil.which("restic"):
        pytest.skip("restic isn't installed")
    tmp_path, src, pw = home
    locked, lockdir = src / "locked.txt", src / "private"
    locked.write_text("secret\n")
    lockdir.mkdir()
    (lockdir / "inner.txt").write_text("x\n")
    locked.chmod(0)
    lockdir.chmod(0)
    try:
        if engine == "restic":
            job = _job(tmp_path, src, pw, repo=str(tmp_path / "repo"))
            st = {"restic_jobs": [job], "backup_jobs": [], "backrest_jobs": [], "syncs": []}
            BM.generate_restic_backup_files(job, st)
            script, key = BM.SCRIPTS_DIR / "restic-backup-home.sh", "restic-home"
        else:
            dest = tmp_path / "archives"
            dest.mkdir()
            BM.ensure_sync_marker(str(dest))
            job = _job(tmp_path, src, pw, repo=str(dest), engine="tar", tar_encrypt=False)
            st = {"restic_jobs": [], "backup_jobs": [job], "backrest_jobs": [], "syncs": []}
            BM.generate_engine_backup_files(job, st)
            script = next(BM.SCRIPTS_DIR.glob("tar-backup-home*.sh"))
            key = BM.backup_unit_base("tar", "home")
        assert BM.skipped_key(engine, job) == key
        _run(script)
        reps = BM.skipped_reports(key)
        assert len(reps) == 1, list(BM.SKIPPED_DIR.iterdir()) if BM.SKIPPED_DIR.exists() else "no folder"
        text = reps[0].read_text()
        assert str(locked) in text and str(lockdir) in text and "You aren't allowed to read these (2)" in text, text
        assert "yours, but locked" in text                      # (your own file with no permission: how to fix it)
        assert BM.skipped_report_info(reps[0])[1] == 2
        assert oct(BM.SKIPPED_DIR.stat().st_mode)[-3:] == "700" and oct(reps[0].stat().st_mode)[-3:] == "600"
        log = max(BM.job_log_files(engine, job), key=lambda p: p.stat().st_mtime).read_text()
        assert "with warnings" in log and "were not backed up" in log, log[-1500:]
        r = BM.last_backup_results(engine, job)
        assert r["last_ok"] is True and r["warned"] is True
        assert BM.report_attachment(str(reps[0]))[0] == reps[0].name     # (attachable — and nothing else is)
        assert BM.report_attachment(str(pw)) is None and BM.report_attachment(str(script)) is None
        # fixed: the next run takes them, the report goes, ✅ again
        locked.chmod(0o644)
        lockdir.chmod(0o755)
        _run(script)
        assert BM.skipped_reports(key) == []
        assert BM.last_backup_results(engine, job)["warned"] is False
    finally:
        locked.chmod(0o644)
        lockdir.chmod(0o755)


def test_alert_attaches_the_report_on_discord(tmp_path):
    """bm_discord_post sends the report as a file (multipart) when BM_ATTACH names one, plain JSON otherwise — the
    webhook address never on curl's command line."""
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "curl").write_text('#!/bin/bash\nprintf "%s\\n" "$@" > "$ARGS_OUT"\ncat > "$STDIN_OUT"\nprintf 204\n')
    (fake / "curl").chmod(0o755)
    rep = tmp_path / "skipped" / "restic-home--2026-12-14_06-00-00.txt"
    rep.parent.mkdir()
    rep.write_text("report\n")
    script = BM.BM_TAG_FN + '\nDISCORD_WEBHOOK=https://discord.invalid/hook\nbm_discord_post \'{"embeds":[{"title":"t"}]}\'\n'
    for attach, want in ((str(rep), "files[0]=@"), ("", "Content-Type: application/json")):
        env = {**os.environ, "PATH": f"{fake}:{os.environ['PATH']}", "ARGS_OUT": str(tmp_path / "a"),
               "STDIN_OUT": str(tmp_path / "i"), "BM_ATTACH": attach}
        subprocess.run(["bash", "-c", script], env=env, check=True, timeout=60)
        args = (tmp_path / "a").read_text()
        assert want in args and "discord.invalid" not in args, args
        if attach:
            assert "payload_json=<-" in args and '"title"' in (tmp_path / "i").read_text()
            assert f"filename={rep.name}\n" in args, args            # (the name as it is: .txt, so Discord shows it)


def test_skip_parser_has_no_quote_that_ends_it():
    """The parser is an awk program in single quotes inside bash: one apostrophe in it (a comment's "can't") ends it
    and breaks every script that carries it — it happened three times."""
    s = BM.SKIP_REPORT_BASH
    a = s.index("awk ", s.index("bm_skip_items() {"))
    prog = s[s.index("'", s.index("under=", a)) + 1:s.index("\n    '\n}", a)]
    assert "'" not in prog, prog[max(0, prog.index("'") - 80):prog.index("'") + 20]


def test_skip_parser_reads_only_the_tools_own_lines(tmp_path):
    """The report lists what the TOOL couldn't read: never the script's own log lines quoting it; restic's
    "Readdirnames X failed" gives X; a source folder itself gone is "missing", not "harmless"."""
    log = tmp_path / "run.log"
    log.write_text(
        "Mon Dec 14 06:39:24 CST 2026: WARNING: backup to /mnt/b made, but 1 file(s) couldn't be read - e.g. /srv/a: [Errno 13] Permission denied: '/srv/a'\n"
        "Mon Dec 14 06:39:25 CST 2026: WARNING: backup to /mnt/r made, but a source folder is missing - /home/alex/missing does not exist, skipping\n"
        "/srv/a: [Errno 13] Permission denied: '/srv/a'\n"
        "/home/alex/missing: [Errno 2] No such file or directory: '/home/alex/missing'\n"
        "error: Readdirnames /home/alex/d failed: open /home/alex/d: permission denied\n"
        "error: openfile for readdirnames failed: open /data/private: permission denied\n"
        "error: open /data/x.txt: permission denied\n"
        "error: lstat /data/tmp.part: no such file or directory\n"
        "2026/12/14 11:21:57 ERROR : priv: failed to open directory \"priv\": open /data/priv: permission denied\n"
        "2026/12/14 11:21:57 ERROR : x: Failed to copy: open /dest/x.partial: permission denied\n"
        "/home/alex/gone does not exist, skipping\n")
    script = BM.SKIP_REPORT_BASH + f'\nSOURCE_DIRS=(/home/alex/missing /srv)\nbm_skip_items < {log}\n'
    out = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=60).stdout
    rows = sorted(tuple(line.split("\t")[:2]) for line in out.splitlines())
    assert rows == [("denied", "/data/priv"), ("denied", "/data/private"), ("denied", "/data/x.txt"),
                    ("denied", "/dest/x.partial"), ("denied", "/home/alex/d"),
                    ("denied", "/srv/a"), ("gone", "/data/tmp.part"), ("missing", "/home/alex/gone"),
                    ("missing", "/home/alex/missing")], out   # (restic 0.16 to 0.18 wordings)
    # a sync: only its source side counts (a write error at the destination is no unreadable source file)
    out2 = subprocess.run(["bash", "-c", BM.SKIP_REPORT_BASH + f'\nBM_SKIP_UNDER=/data bm_skip_items < {log}\n'],
                          capture_output=True, text=True, timeout=60).stdout
    assert "/dest/x.partial" not in out2 and "/data/priv" in out2 and "/home/alex" not in out2, out2


def test_a_completed_run_with_warnings_resets_the_repeat_rule(tmp_path):
    """A failure, then runs that complete with warnings: the next real failure is a NEW failure (alerted at once),
    never a muted "still failing" repeat."""
    script = BM.alert_gate_bash("job-x", "once") + '''
bm_gate "⚠️ Failed" 15158332 && echo SENT1
BM_GATE_DONE=1 bm_gate "⚠️ Completed with Warnings" 15105570 && echo "SENT2 $BM_GATE_TITLE"
bm_gate "⚠️ Failed" 15158332 && echo SENT3
'''
    env = {**os.environ, "XDG_CACHE_HOME": str(tmp_path)}
    out = subprocess.run(["bash", "-c", script], capture_output=True, text=True, env=env, timeout=60).stdout
    assert "SENT1" in out and "SENT2 ✅ Recovered: ⚠️ Completed with Warnings" in out and "SENT3" in out, out


def test_permissions_precheck_explains_each_item(tmp_path):
    """🔍 The precheck asks the kernel what can't be read (and, for a sync, written) and says WHY: your own file whose
    owner permissions don't allow it (even when the group's would), a folder you can list but not open, someone
    else's folder; a missing folder; a sync destination you can't write."""
    if os.geteuid() == 0:
        pytest.skip("root reads every file")
    src = tmp_path / "src"
    (src / "noopen").mkdir(parents=True)
    (src / "noopen" / "in.txt").write_text("x")
    (src / "groupwise.txt").write_text("x")
    (src / "fine.txt").write_text("x")
    os.chmod(src / "groupwise.txt", 0o070)          # owner: nothing, group: everything — the owner rule wins
    os.chmod(src / "noopen", 0o644)                 # r but no x: names listable, nothing inside reachable
    dest = tmp_path / "dest"
    dest.mkdir()
    os.chmod(dest, 0o555)
    try:
        job = {"name": "home", "sources": [str(src), str(tmp_path / "gone")], "source": str(src)}
        res = BM.access_scan(BM.job_access_targets("restic", job))
        text, n = BM.access_report_text("restic", job, res)
        paths = {i["path"] for i in res["items"]}
        assert paths == {str(src / "groupwise.txt"), str(src / "noopen")}, res
        assert str(tmp_path / "gone") in res["missing"] and n == 3
        assert "owner permissions (---) don't let you read it" in text and "even when the group's would" in text, text
        assert "chmod u+rx" in text and "fine.txt" not in text
        sync = {"name": "s", "source": str(src), "dests": [str(dest)], "dest": str(dest), "mode": "oneway"}
        res = BM.access_scan(BM.job_access_targets("sync", sync))
        assert any(i["need"] == "write" and i["path"] == str(dest) for i in res["items"]), res
        if os.path.isdir("/root") and not os.access("/root", os.R_OK):
            res = BM.access_scan([("r", "/root")])
            why = BM.access_why(res["items"][0], res["uid"], res["gids"])
            assert "not the owner" in why[0] and "Docker" in why[1]
        ok = BM.access_report_text("restic", {"name": "x"}, BM.access_scan([("r", str(src / "fine.txt"))]))
        assert ok[1] == 0 and "✅" in ok[0]
    finally:
        os.chmod(src / "groupwise.txt", 0o644)
        os.chmod(src / "noopen", 0o755)
        os.chmod(dest, 0o755)


def test_root_jobs_report_travels_with_the_outbox_note(tmp_path, monkeypatch):
    """An imported Backrest plan runs as root: its 📄 skipped-files report goes with its outbox note (a copy beside it,
    readable as the note is) and is attached when your backupmanager sends the note on."""
    box = tmp_path / "outbox"
    box.mkdir()
    rep = tmp_path / "backrest-docs--2026-12-14_06-00-00.txt"
    rep.write_text("report\n")
    monkeypatch.setattr(BM, "outbox_group_private", lambda: True)   # (your own group: the report may go with it)
    text = BM.outbox_bash("backrest", "docs", "Backrest plan").replace(BM.shlex.quote(str(BM.outbox_dir())),
                                                                       BM.shlex.quote(str(box)))
    r = subprocess.run(["bash", "-c", text + f'\nbm_outbox "⚠️ warned" 15105570 "detail" "" {BM.shlex.quote(str(rep))}'],
                       capture_output=True, text=True, timeout=30)
    import json
    notes = list(box.glob("*.json"))
    assert r.returncode == 0 and len(notes) == 1, r.stderr
    note = json.loads(notes[0].read_text())
    assert note["attach"] == rep.name and (box / rep.name).read_text() == "report\n"
    assert (box / rep.name).stat().st_mode & 0o777 == 0o640
    sent = {}
    monkeypatch.setattr(BM, "outbox_dir", lambda: box)
    monkeypatch.setattr(BM, "OUTBOX_BASE", tmp_path)          # (root's outbox lives under it)
    monkeypatch.setattr(BM, "send_notifications", lambda *a, **k: sent.update(k) or [])
    BM.deliver_outbox_note({"notify": {}}, note)
    assert sent.get("attach") == str(box / rep.name) and BM.report_attachment(sent["attach"])
    # the plan's script makes the report and hands it on
    job = {"name": "docs", "plan_id": "docs", "uri": str(tmp_path / "repo"), "env": {}, "rclone_conf": "",
           "paths": [str(tmp_path / "d")], "maps": [], "tags": ["plan:docs"], "excludes": [], "iexcludes": [],
           "flags": [], "repo_flags": [], "retention": {}, "host": "backrest", "webhook": ""}
    s = BM.br_script(job)
    assert "bm_skip_report /var/log/backupmanager/skipped backrest-docs" in s and '"$ALL" "$SKIPF"' in s


def test_a_failed_dump_step_makes_the_run_a_warning(home):
    """A before-backup step (a database dump) that fails without "strict": the backup goes ahead, but the run ends
    ⚠️ "with warnings" — never a ✅ for a backup that may lack the dump."""
    if not shutil.which("restic"):
        pytest.skip("restic isn't installed")
    tmp_path, src, pw = home
    job = _job(tmp_path, src, pw, repo=str(tmp_path / "repo"))
    st = {"restic_jobs": [job], "backup_jobs": [], "backrest_jobs": [], "syncs": []}
    BM.generate_restic_backup_files(job, st)
    hook = BM.HOOKS_DIR / "restic-backup-home.pre.sh"
    hook.parent.mkdir(parents=True, exist_ok=True)
    hook.write_text("#!/bin/bash\necho 'pg_dump: connection refused' >&2\nexit 1\n")
    hook.chmod(0o755)
    try:
        _run(BM.SCRIPTS_DIR / "restic-backup-home.sh")
        log = max(BM.job_log_files("restic", job), key=lambda p: p.stat().st_mtime).read_text()
        assert "with warnings" in log and "before-backup step failed" in log, log[-1500:]
        assert BM.last_backup_results("restic", job)["warned"] is True
    finally:
        hook.unlink()


def test_scheduled_config_backup_says_when_it_left_files_out(tmp_path, monkeypatch):
    """A scheduled config backup that couldn't read some files (root-only, no cached sudo on a timer) delivers what it
    has, but says so as a ⚠️ naming them — it used to be a quiet "ok", and the restore kit lacked them."""
    out = tmp_path / "kit.tar"
    out.write_text("x")
    monkeypatch.setattr(BM, "build_config_archive", lambda *a, **k: (
        True, "12 file(s), 1 unreadable and skipped:\n   ⚠️ /etc/fstab — Permission denied", out, "kit.tar"))
    monkeypatch.setattr(BM, "collect_config_files", lambda st: [])
    posted = []
    monkeypatch.setattr(BM, "_post_discord", lambda hook, title, text, ok: posted.append((title, text)))
    monkeypatch.setattr(BM, "CFGBAK_STATUS_DIR", tmp_path / "status")
    ok, lines = BM.run_config_backup_job({"name": "kit", "dests": [{"source": BM.LOCAL_SOURCE, "folder": str(tmp_path)}]},
                                         {"notify": {}}, log=lambda m: None)
    import json
    st = json.loads((tmp_path / "status" / "kit.json").read_text())
    assert ok is True and st["ok"] is True and st["warned"] is True
    assert posted and "left out" in posted[0][0] and "/etc/fstab" in posted[0][1]


def test_permissions_precheck_never_gives_a_false_all_clear(tmp_path, monkeypatch):
    """A check that couldn't run (timed out, no output) is never "✅ everything is readable"; a sync root runs isn't
    checked as you; a read-only FILE in a writable folder doesn't fail a sync (it writes a new copy and renames it)."""
    def boom(*a, **k):
        raise BM.subprocess.TimeoutExpired("find", 1)
    monkeypatch.setattr(BM.subprocess, "run", boom)
    res = BM.access_scan([("r", str(tmp_path))])
    text, n = BM.access_report_text("restic", {"name": "x"}, res)
    assert n == -1 and "✅" not in text and "couldn't be done" in text
    monkeypatch.undo()
    assert BM.job_access_targets("sync", {"source": "/srv/a", "dest": "/srv/b", "trigger": "cron-root"}) == []
    d = tmp_path / "dest"
    d.mkdir()
    (d / "ro.txt").write_text("x")
    os.chmod(d / "ro.txt", 0o444)
    try:
        res = BM.access_scan([("w", str(d))])
        assert res["items"] == [] and not res["error"], res
    finally:
        os.chmod(d / "ro.txt", 0o644)


def test_folders_added_to_an_imported_plan(tmp_path):
    """➕ A folder added to an imported plan (the shape early releases saved): it goes to every destination after the
    plan's own folders, which stay untouched; refused in a plan that still shows container paths, over a container
    path, or when it isn't there. The run continues from the plan's newest snapshot (--parent), so only the new
    folder is read — real restic."""
    if not shutil.which("restic"):
        pytest.skip("restic isn't installed")
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir(), b.mkdir()
    (a / "big").write_bytes(os.urandom(300_000))
    (b / "new").write_text("x")
    job = {"name": "docs", "plan_id": "docs", "uri": str(tmp_path / "repo"), "env": {}, "rclone_conf": "",
           "paths": ["/immich"], "maps": [{"host": str(a), "snap": "/immich"}], "tags": ["plan:docs"],
           "excludes": [], "iexcludes": [], "flags": [], "repo_flags": [], "retention": {}, "host": "backrest",
           "webhook": "", "merged_plans": [{"name": "docs2", "plan_id": "docs2", "uri": "x", "paths": ["/immich"],
                                            "maps": [{"host": str(a), "snap": "/immich"}], "tags": ["plan:docs2"],
                                            "env": {}, "rclone_conf": "", "excludes": [], "iexcludes": [],
                                            "flags": [], "repo_flags": [], "retention": {}, "host": "backrest"}]}
    assert "Switch to Real Paths" in BM.br_added_problem(job, [str(b)])
    for d in BM.br_dests(job):
        d["real_paths"] = True
    assert BM.br_added_problem(job, [str(b)]) is None
    assert "overlaps" in BM.br_added_problem(job, ["/immich/x"])
    assert "isn't there" in BM.br_added_problem(job, [str(tmp_path / "nope")])
    assert "one of the plan's own folders" in BM.br_added_problem({**job, "paths": [str(b)]}, [str(b)])
    assert "read twice" in BM.br_added_problem(job, [str(a / "sub")])          # (inside a folder a map already reads)
    job["merged_plans"][0]["maps"] = [{"host": str(tmp_path / "other"), "snap": "/srv"}]
    assert "container path /srv" in BM.br_added_problem(job, ["/srv/photos"])  # (destination 2's own map)
    BM.br_set_added(job, [str(b)])
    assert job["paths"] == ["/immich", str(b)] and job["merged_plans"][0]["paths"] == ["/immich", str(b)]
    assert str(b) in BM.br_live_paths(job) and str(a) in BM.br_live_paths(job)
    BM.br_set_added(job, [])                                      # taken out again: the plan's own folders stay
    assert job["paths"] == ["/immich"] and "added_paths" not in job
    # --parent: the newest snapshot of the plan (host + tags), found by the script's own function
    text = BM.br_script(job)
    fn = text[text.index("bm_last_snap() {"):]
    fn = fn[:fn.index("\n}\n") + 3]
    pw = tmp_path / "pw"
    pw.write_text("pw\n")
    env = {**os.environ, "RESTIC_REPOSITORY": str(tmp_path / "repo"), "RESTIC_PASSWORD_FILE": str(pw)}
    subprocess.run(["restic", "init"], env=env, capture_output=True, check=True, timeout=60)
    subprocess.run(["restic", "backup", "--host", "backrest", "--tag", "plan:docs", str(a)], env=env,
                   capture_output=True, check=True, timeout=120)
    sid = subprocess.run(["bash", "-c", fn + 'FLAGS=(); HOST=backrest; FIRST_TAG=plan:docs\nbm_last_snap'], env=env,
                         capture_output=True, text=True, timeout=60).stdout.strip()
    assert len(sid) == 64, sid
    import json
    out = subprocess.run(["restic", "backup", "--json", "--host", "backrest", "--tag", "plan:docs", "--parent", sid,
                          str(a), str(b)], env=env, capture_output=True, text=True, timeout=120).stdout
    summary = json.loads(out.strip().splitlines()[-1])
    assert summary["files_unmodified"] == 1 and summary["files_new"] == 1, summary   # (only the new folder read)
    assert text.count('${BM_PARENT:+--parent "$BM_PARENT"}') == 2


def test_convert_an_imported_plan_into_a_normal_job(home, monkeypatch):
    """🔄 An imported plan (the shape early releases saved, plus real paths) becomes a normal job running as you: same
    repository, host name and tags, its hourly retention; refused when it would lose 📸, case-insensitive excludes or
    a folder set. Real restic: after tagging the old snapshots the way the convert does, the job's run continues the
    same history (one group for retention; nothing new uploaded for unchanged files)."""
    if not shutil.which("restic"):
        pytest.skip("restic isn't installed")
    import json
    tmp_path, src, pw = home
    repo = tmp_path / "repo"
    plan = {"name": "docs", "plan_id": "docs", "uri": str(repo), "env": {}, "rclone_conf": "",
            "paths": [str(src)], "maps": [], "tags": ["plan:docs", "created-by:laptop"], "excludes": ["*.tmp"],
            "iexcludes": [], "flags": [], "repo_flags": [], "schedule": "daily", "host": "backrest",
            "retention": {"keep-hourly": 24, "keep-daily": 30, "keep-monthly": 12}, "webhook": "", "real_paths": True}
    st = {"restic_jobs": [], "backup_jobs": [], "backrest_jobs": [plan], "syncs": []}
    assert BM.br_convert_blockers(plan, st) == []
    assert any("📸" in b for b in BM.br_convert_blockers({**plan, "snap_view": True}, st))
    assert any("case-insensitive" in b for b in BM.br_convert_blockers({**plan, "iexcludes": ["*.JPG"]}, st))
    other = {**plan, "name": "d2", "plan_id": "d2", "paths": [str(tmp_path)]}
    assert any("different folders" in b for b in BM.br_convert_blockers({**plan, "merged_plans": [other]}, st))
    job = BM.br_convert_job({**plan, "merged_plans": [{**other, "paths": [str(src)], "retention": {}}]}, st)
    assert job["sources"] == [str(src)] and job["host"] == "backrest" and job["tag"] == "plan:docs,created-by:laptop"
    assert (job["keep_hourly"], job["keep_daily"], job["keep_monthly"]) == (24, 30, 12)
    assert job["extra_repos"][0]["keep_last"] == -1          # (the plan kept everything: the job never "keeps none")
    assert job["import_existing"] and job["excludes"] == "*.tmp"
    # the history, as Backrest left it
    env = {**os.environ, "RESTIC_REPOSITORY": str(repo), "RESTIC_PASSWORD_FILE": str(pw)}
    subprocess.run(["restic", "init"], env=env, capture_output=True, check=True, timeout=60)
    subprocess.run(["restic", "backup", "--host", "backrest", "--tag", "plan:docs", "--tag", "created-by:laptop",
                    str(src)], env=env, capture_output=True, check=True, timeout=120)
    ok, why, paths = BM.br_convert_probe(str(repo), str(pw), "", "backrest", job["tag"])
    assert ok and paths == [str(src)], why
    assert BM.br_convert_probe(str(repo), str(tmp_path / "nopw"), "", "backrest", job["tag"])[0] is False
    # the convert's own steps: old snapshots tagged, the job written and run
    subprocess.run(["restic", "tag", "--add", "backupmanager", "--host", "backrest", "--tag", job["tag"]], env=env,
                   capture_output=True, check=True, timeout=60)
    job = BM.br_convert_job(plan, st)
    job["password_file"] = str(pw)
    st["restic_jobs"].append(job)
    BM.generate_restic_backup_files(job, st)
    text = (BM.SCRIPTS_DIR / "restic-backup-docs.sh").read_text()
    assert "HOSTS=('backrest')" in text or 'HOSTS=("backrest")' in text, text[:3000]
    _run(BM.SCRIPTS_DIR / "restic-backup-docs.sh")
    assert "KEEPS=('30 0 12 0 24 0')" in text or 'KEEPS=("30 0 12 0 24 0")' in text   # (daily weekly monthly yearly hourly last)
    snaps = json.loads(subprocess.run(["restic", "snapshots", "--json"], env=env, capture_output=True, text=True,
                                      timeout=60).stdout)
    assert len(snaps) == 2 and all(s["hostname"] == "backrest" for s in snaps), snaps
    assert all({"plan:docs", "created-by:laptop", "backupmanager"} <= set(s["tags"]) for s in snaps), snaps
    groups = json.loads(subprocess.run(["restic", "forget", "--dry-run", "--json", "--host", "backrest", "--tag",
                                        job["tag"], "--group-by", "host,tags", "--keep-last", "5"], env=env,
                                       capture_output=True, text=True, timeout=60).stdout)
    assert len(groups) == 1, groups                     # (one history: retention thins old and new together)


def test_syncthing_folder_problems_read_for_real(tmp_path):
    """A Syncthing folder with a file it can't read: its per-folder errors come from Syncthing's own REST API (the
    key from its settings, in a header) — real Syncthing, started for this test in a throw-away folder."""
    import json
    import socket
    import time
    if not shutil.which("syncthing") or os.geteuid() == 0:
        pytest.skip("syncthing isn't installed (or root reads everything)")
    with socket.socket() as s_:
        s_.bind(("127.0.0.1", 0))
        port = s_.getsockname()[1]
    home, data = tmp_path / "st", tmp_path / "data"
    data.mkdir()
    (data / "ok.txt").write_text("x")
    (data / "locked.txt").write_text("secret")
    (data / "locked.txt").chmod(0)
    key = "test-api-key-123"
    p = subprocess.Popen(["syncthing", "serve", f"--home={home}", "--no-browser", "--no-default-folder",
                          f"--gui-address=127.0.0.1:{port}", f"--gui-apikey={key}", "--skip-port-probing",
                          "--no-upgrade"], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        cfg = None
        for _ in range(60):
            r = subprocess.run(["syncthing", "cli", f"--home={home}", f"--gui-address=127.0.0.1:{port}", f"--gui-apikey={key}", "config",
                                "dump-json"], capture_output=True,
                               text=True, timeout=20)
            if r.returncode == 0:
                cfg = json.loads(r.stdout)
                break
            time.sleep(0.5)
        assert cfg, "syncthing didn't start"
        subprocess.run(["syncthing", "cli", f"--home={home}", f"--gui-address=127.0.0.1:{port}", f"--gui-apikey={key}", "config",
                        "folders", "add", "--id", "f1", "--label",
                        "Docs", "--path", str(data)], capture_output=True, check=True, timeout=20)
        probs = {}
        for _ in range(40):
            probs = BM.syncthing_folder_problems([{"id": "f1"}], {**cfg["gui"], "address": f"127.0.0.1:{port}", "apiKey": key})
            if probs:
                break
            time.sleep(0.5)
        assert "f1" in probs and any("locked.txt" in p_ for p_, _w in probs["f1"]["errors"]), probs
        assert key not in json.dumps(probs)            # (the key is never part of what's shown)
        # (an address this computer doesn't hold — a LAN IP that moved: the key is never sent there)
        assert BM.syncthing_folder_problems([{"id": "f1"}], {**cfg["gui"], "address": "192.0.2.77:8384",
                                                               "apiKey": key}) == {}
    finally:
        (data / "locked.txt").chmod(0o644)
        os.killpg(p.pid, 15)
        p.wait(timeout=20)


def test_pbs_job_includes_disks_mounted_inside_its_folders(tmp_path):
    """proxmox-backup-client never crosses into another filesystem by itself: a disk mounted inside a chosen folder is
    passed with --include-dev (as restic jobs back it up); a network mount isn't, and what stays out is logged."""
    fake, data = tmp_path / "bin", tmp_path / "data"      # (a folder that isn't there is left out: it was /srv/data)
    fake.mkdir(), data.mkdir()
    (data / "f").write_text("x")
    (fake / "findmnt").write_text(f"#!/bin/sh\nprintf '{data}/photos ext4\\n{data}/nas nfs4\\n/other xfs\\n'\n")
    (fake / "proxmox-backup-client").write_text(f'#!/bin/sh\necho "$@" > "$ARGS"\necho "skip mount point: {data}/nas"\n')
    for f in fake.iterdir():
        f.chmod(0o755)
    s = BM.pbs_script({"name": "x", "sources": [f"{data}/"], "repository": "u@pbs@h:ds", "password_file": "/p"})
    env = {**os.environ, "PATH": f"{fake}:{os.environ['PATH']}", "ARGS": str(tmp_path / "args")}
    r = subprocess.run(["bash", "-c", s], env=env, capture_output=True, text=True, timeout=60)
    args = (tmp_path / "args").read_text()
    assert f"--include-dev {data}/photos" in args and "nas" not in args and "/other" not in args, args
    assert "left out" in r.stdout and f"{data}/nas" in r.stdout, r.stdout
    whole = BM.pbs_script({"name": "x", "sources": ["/"], "repository": "u@pbs@h:ds", "password_file": "/p"})
    subprocess.run(["bash", "-c", whole], env=env, capture_output=True, text=True, timeout=60)
    args = (tmp_path / "args").read_text()                 # (a whole-system backup: every disk mounted anywhere)
    assert f"--include-dev {data}/photos" in args and "--include-dev /other" in args, args
    (fake / "proxmox-backup-client").write_text('#!/bin/sh\necho "connection refused"\nexit 1\n')
    r = subprocess.run(["bash", "-c", s], env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 1 and "FAILED" in r.stdout


@pytest.mark.parametrize("tool", ["rclone", "rsync"])
def test_a_sync_that_cant_read_a_file_says_which_and_why(home, tool):
    """A sync that can't read a file in its source fails (as before), but now says so as that — with the 📄 list of
    which and why — instead of a vague "not allowed to read or write there"; an rclone mirror also says it removed
    nothing this run (rclone's own safety). A run that reads everything clears the report."""
    if not shutil.which(tool) or os.geteuid() == 0:
        pytest.skip(f"{tool} isn't installed (or root reads everything)")
    tmp_path, src, _pw = home
    dest = tmp_path / "mirror"
    dest.mkdir()
    BM.ensure_sync_marker(str(dest))
    (dest / "stale.txt").write_text("deleted at the source long ago")
    locked = src / "locked.txt"
    locked.write_text("x")
    locked.chmod(0)
    job = {"id": f"m-{tool}", "label": "mirror", "source": str(src), "dest": str(dest), "mode": "oneway",
           "trigger": "manual", "tool": tool}
    st = {"syncs": [job], "restic_jobs": [], "backup_jobs": [], "backrest_jobs": []}
    ok, msg = BM.apply_sync_job(st, job)
    assert ok, msg
    try:
        p = subprocess.run(["bash", job["script_path"]], capture_output=True, text=True, timeout=300,
                           env={**os.environ, "HOME": os.environ["HOME"]}, start_new_session=True)
        assert p.returncode != 0
        reps = [f for f in BM.skipped_reports() if f.name.startswith(f"sync-m-{tool}-")]   # (one per pair)
        assert len(reps) == 1 and str(locked) in reps[0].read_text(), (p.stdout[-1500:], p.stderr[-1500:])
        logs = "\n".join(f.read_text() for f in BM.SYNC_LOGS_DIR.glob("*.log")) if BM.SYNC_LOGS_DIR.exists() else ""
        if tool == "rclone":
            assert (dest / "stale.txt").exists()          # (rclone removed nothing: said in the alert's text)
        locked.chmod(0o644)
        _run(Path(job["script_path"]))
        assert not [f for f in BM.skipped_reports() if f.name.startswith(f"sync-m-{tool}-")]
    finally:
        locked.chmod(0o644)


def test_tar_job_watchdog_stops_a_stuck_step(home, tmp_path):
    """Borg, Kopia and tar jobs have the stuck-job watchdog too (2026.12.10.239): a step where nothing moves (here a
    compressor that hangs) is stopped, the run reports it as failed instead of hanging for ever — real bash, a
    20-second limit checked every 2 seconds."""
    import time
    tmp, src, pw = home
    dest = tmp / "archives"
    dest.mkdir()
    BM.ensure_sync_marker(str(dest))
    job = _job(tmp, src, pw, repo=str(dest), engine="tar", tar_encrypt=False, compression="zstd")
    st = {"restic_jobs": [], "backup_jobs": [job], "backrest_jobs": [], "syncs": []}
    BM.generate_engine_backup_files(job, st)
    script = next(BM.SCRIPTS_DIR.glob("tar-backup-home*.sh"))
    fake = tmp_path / "bin"
    fake.mkdir()
    for tool in ("zstd", "gzip"):                      # (a compressor that hangs: nothing read, nothing computed)
        (fake / tool).write_text("#!/bin/sh\nexec python3 -c 'import time; time.sleep(300)'\n")
        (fake / tool).chmod(0o755)
    env = {**os.environ, "PATH": f"{fake}:{os.environ['PATH']}", "BM_WATCHDOG_MIN": "1", "BM_WATCHDOG_SECS": "20",
           "BM_WATCHDOG_TICK": "2"}
    t = time.time()
    p = subprocess.run(["bash", str(script)], env=env, capture_output=True, text=True, timeout=200,
                       start_new_session=True)
    took = time.time() - t
    log = max(BM.job_log_files("tar", job), key=lambda f: f.stat().st_mtime).read_text()
    assert p.returncode != 0 and took < 150, (took, p.stdout[-800:])
    assert "no progress for 1 minutes" in log and "a step was stopped" in log, log[-1500:]
    assert "destination full" not in log                       # (not blamed on the destination)


async def test_first_backup_guide_runs_it_and_proves_it(home, monkeypatch):
    """The owner, 2026-12-14: the first-backup guide ends with proof — the first backup runs, then a few of its files
    are restored into a temporary folder and compared with yours; the result is the drill log the Scorecard reads."""
    if not shutil.which("restic"):
        pytest.skip("restic isn't installed")
    tmp_path, src, pw = home
    (src / "c.txt").write_text("third file\n")
    job = _job(tmp_path, src, pw, repo=str(tmp_path / "repo"))
    st = BM.load_state()
    st["restic_jobs"] = [job]
    BM.save_state(st)
    BM.generate_restic_backup_files(job, st)
    app = BM.BackupManagerApp()
    async with app.run_test(size=(180, 55)) as pilot:
        await pilot.pause(0.3)
        app.state["restic_jobs"] = [job]

        async def backup(title, cmd, env, log_dir, slug, restic, job_key=""):
            r = await asyncio.to_thread(_run, Path(cmd[0]))
            return r.returncode, r.stdout
        monkeypatch.setattr(app, "_run_backup_with_progress", backup)
        shown = []
        monkeypatch.setattr(app, "_menu_fns", lambda title, items: shown.append(title))
        monkeypatch.setattr(app, "_result", lambda title, ok, text: shown.append(f"{title}\n{text}"))
        app._firstrun_run_and_prove(job, "home")
        for _ in range(600):
            await pilot.pause(0.1)
            if shown:
                break
    assert shown and shown[0].startswith("✅ Your backup works."), shown
    assert "3 of its files were restored" in shown[0]
    assert BM.last_drill_result("restic", job).endswith("✅ 3 restored")


async def test_first_backup_guide_failed_backup_is_said_not_proven(home, monkeypatch):
    tmp_path, src, pw = home
    job = _job(tmp_path, src, pw, repo=str(tmp_path / "repo"))
    app = BM.BackupManagerApp()
    async with app.run_test(size=(180, 55)) as pilot:
        await pilot.pause(0.3)
        monkeypatch.setattr(BM.shutil, "which", lambda n, *a, **k: f"/usr/bin/{n}")
        monkeypatch.setattr(BM, "generate_restic_backup_files", lambda *a, **k: None)

        async def backup(*a, **k):
            return 1, "Fatal: unable to open repository"
        monkeypatch.setattr(app, "_run_backup_with_progress", backup)
        drills = []
        monkeypatch.setattr(BM, "run_restore_drill", lambda *a, **k: drills.append(a) or 0)
        shown = []
        monkeypatch.setattr(app, "_result", lambda title, ok, text: shown.append((ok, text)))
        app._firstrun_run_and_prove(job, "home")
        for _ in range(50):
            await pilot.pause(0.1)
            if shown:
                break
    assert shown and shown[0][0] is False and "didn't finish (exit 1)" in shown[0][1] and drills == []


async def test_first_backup_guide_proves_a_borg_backup_too(home, monkeypatch):
    """The tool comes first now (2026-12-14), so the proof at the end works for every tool — Borg here, for real."""
    if not shutil.which("borg"):
        pytest.skip("borg isn't installed")
    tmp_path, src, pw = home
    job = {**_job(tmp_path, src, pw, repo=str(tmp_path / "borg-repo")), "engine": "borg", "encrypt": True,
           "compression": "zstd"}
    st = BM.load_state()
    st["backup_jobs"] = [job]
    BM.save_state(st)
    assert BM.generate_engine_backup_files(job, st)[0]
    app = BM.BackupManagerApp()
    async with app.run_test(size=(180, 55)) as pilot:
        await pilot.pause(0.3)
        app.state["backup_jobs"] = [job]

        async def backup(title, cmd, env, log_dir, slug, restic, job_key=""):
            r = await asyncio.to_thread(_run, Path(cmd[0]))
            return r.returncode, r.stdout
        monkeypatch.setattr(app, "_run_backup_with_progress", backup)
        shown = []
        monkeypatch.setattr(app, "_menu_fns", lambda title, items: shown.append(title))
        monkeypatch.setattr(app, "_result", lambda title, ok, text: shown.append(f"{title}\n{text}"))
        app._firstrun_run_and_prove(job, "home", "borg")
        for _ in range(900):
            await pilot.pause(0.1)
            if shown:
                break
    assert shown and shown[0].startswith("✅ Your backup works."), shown
    assert BM.last_drill_result("borg", job).endswith("restored")


async def test_first_backup_guide_review_of_251(home, monkeypatch):
    """Review of .251: a Borg script's exit 1 is a failure (it already turns borg's warnings into 0) — never "proven";
    "Just run the first backup" for Borg/Kopia/tar asks its worker to "run" (it crashed with "backup"); changing the
    tool keeps a place the new tool can use."""
    tmp_path, src, pw = home
    job = {**_job(tmp_path, src, pw, repo=str(tmp_path / "b")), "engine": "borg"}
    app = BM.BackupManagerApp()
    # (a fresh test home: the first start's 🚀 Guided Setup and "🧩 Found on this computer" come up over the guide's
    # form below — a setup that has chosen its plugins already, asked about everything found)
    app.state.update(plugins_enabled=["restic", "borg"], plugins_known=list(BM.PLUGINS),
                     plugins_offered=sorted(BM.PLUGINS) + [f"official:{k}" for k in BM.OFFICIAL_PLUGINS])
    async with app.run_test(size=(180, 55)) as pilot:
        await pilot.pause(0.3)
        monkeypatch.setattr(BM, "generate_engine_backup_files", lambda *a, **k: (True, ""))
        monkeypatch.setattr(BM, "backup_script_path", lambda e, n: tmp_path / "x.sh")
        (tmp_path / "x.sh").write_text("#!/bin/sh\n")

        async def backup(*a, **k):
            return 1, "Partly Failed"
        monkeypatch.setattr(app, "_run_backup_with_progress", backup)
        drills, shown, ran = [], [], []
        monkeypatch.setattr(BM, "run_restore_drill", lambda *a, **k: drills.append(a) or 0)
        monkeypatch.setattr(app, "_result", lambda title, ok, text: shown.append((ok, text)))
        app._firstrun_run_and_prove(job, "home", "borg")
        for _ in range(50):
            await pilot.pause(0.1)
            if shown:
                break
        assert shown and shown[0][0] is False and drills == []
        items = []
        monkeypatch.setattr(app, "_menu_fns", lambda title, its: items.extend(its))
        monkeypatch.setattr(app, "run_engine_script_worker", lambda eng, j, action, *a: ran.append(action))
        app._firstrun_next(job, "home", "borg")
        next(fn for label, fn in items if label.startswith("▶ Just run"))()
        assert ran == ["run"]
        app._fb = {"engine": "borg", "dest": {"kind": "ssh", "host": "nas"}}
        app._fb_tool()
        await pilot.pause(0.3)
        app.screen.query_one("#f-engine", BM.Select).value = "restic"
        app.screen.query_one("#form-ok", BM.Button).press()
        await pilot.pause(0.3)
        assert app._fb["dest"]["host"] == "nas"                        # (restic can use SSH too: kept)


def test_a_running_rclone_sync_reports_live_numbers(tmp_path):
    """The owner, 2026-12-14 (sync progress like backups): while a real rclone sync runs (slowed by its speed limit),
    the app reads its live numbers from rclone itself — percent, speed, ETA — for Home's ⚡ Running now and 📈."""
    import time as _t
    real = shutil.which("rclone", path="/usr/bin:/usr/local/bin:/snap/bin")
    if not real:
        pytest.skip("rclone isn't installed here")
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    (a / "big.bin").write_bytes(os.urandom(6 * 1024 * 1024))
    st = {"syncs": []}
    job = {"id": "live1", "label": "live", "source": str(a), "dest": str(b), "mode": "oneway", "trigger": "manual",
           "create_marker": True, "tool": "rclone", "bwlimit": 1}
    st["syncs"].append(job)
    for loc in (str(a), str(b)):
        assert BM.write_marker(loc, BM.new_marker_info(loc))[0]
    assert BM.apply_sync_job(st, job, None)[0]
    env = dict(os.environ, PATH=os.path.dirname(real) + ":" + os.environ["PATH"])
    p = subprocess.Popen(["bash", job["script_path"]], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    live = None
    try:
        for _ in range(60):
            _t.sleep(0.25)
            live = BM.sync_live(st, "live1")
            if live and live.get("pct") is not None:
                break
        assert live and live.get("pct") is not None, live
        pct, line = BM.sync_live_text(live)
        assert 0 <= pct <= 100 and "/s" in line
    finally:
        p.wait(timeout=60)
    assert (b / "big.bin").stat().st_size == 6 * 1024 * 1024


async def test_stop_reaches_every_destination_of_a_sync(tmp_path):
    """Review of .252: a sync runs each destination in the background inside its script — stopping only the script left
    them running (a mirror going on, deletes and all) while the window said "Stopped". ⏹ Stop now reaches the run's
    whole process group, as systemd does for a timer's run. Real rclone, two destinations, slowed down."""
    real = shutil.which("rclone", path="/usr/bin:/usr/local/bin:/snap/bin")
    if not real:
        pytest.skip("rclone isn't installed here")
    a, b, c = tmp_path / "a", tmp_path / "b", tmp_path / "c"
    for d in (a, b, c):
        d.mkdir()
    (a / "big.bin").write_bytes(os.urandom(8 * 1024 * 1024))
    st = {"syncs": []}
    job = {"id": "stop2", "label": "two", "source": str(a), "dest": f"{b},{c}", "mode": "oneway", "trigger": "manual",
           "create_marker": True, "tool": "rclone", "bwlimit": 0.5}
    st["syncs"].append(job)
    for loc in (str(a), str(b), str(c)):
        assert BM.write_marker(loc, BM.new_marker_info(loc))[0]
    assert BM.apply_sync_job(st, job, None)[0]

    def rclones() -> list[int]:
        # (the copies themselves: each destination first counts its deletions with a short --dry-run — two of those
        # seen at once, one gone a moment later, failed this test on a busy machine)
        out = subprocess.run(["pgrep", "-af", f"rclone.*{a}"], capture_output=True, text=True).stdout.splitlines()
        return [int(x.split()[0]) for x in out if "--dry-run" not in x and " lsf " not in x]
    app = BM.BackupManagerApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.pause(0.3)
        app.state["syncs"] = [job]
        app.trigger_manual_sync(job)
        for _ in range(300):   # (each destination counts its deletions first — slower under a full parallel test run)
            await pilot.pause(0.1)
            if len(rclones()) >= 2:
                break
        if len(rclones()) < 2:   # (said with the run's own log — a start that's slow differs from one that never ran)
            logs = "\n".join(l for p in BM.sync_run_dirs(job)["log"].glob("*")
                             for l in p.read_text(errors="replace").splitlines() if "[stop2]" in l)
            m = getattr(app, "_manual_syncs", {}).get("stop2") or {}
            p = m.get("proc")
            err = (await p.stderr.read()).decode(errors="replace")[-800:] if p and p.returncode is not None else ""
            raise AssertionError(f"both destinations should be copying (found {len(rclones())}); launched: {bool(p)}, "
                                 f"exit: {getattr(p, 'returncode', None)}, its stderr: {err!r}\n{logs}")
        u = app._manual_sync_units()[0]
        app._stop_unit(u)
        for _ in range(250):
            await pilot.pause(0.1)
            if not rclones() and not app._manual_sync_units():
                break
    assert rclones() == [], "an rclone kept running after Stop"


def test_scheduled_config_backup_leaves_root_job_scripts_to_be_rebuilt(tmp_path, monkeypatch):
    """A nightly config backup runs as you, with no password: root's own job scripts (root-only on purpose) can't be
    read. They're made from the settings, so with the settings in the archive they're listed as "made again on
    restore" — not a ⚠️ every night. Anything else unreadable (or without the settings) is still a skipped file."""
    import json, tarfile
    BM.save_state({"backrest_jobs": [], "syncs": []})
    plan = BM.ROOT_LIB_DIR / "backupmanager-backrest-cloud.sh"
    health = BM.ROOT_LIB_DIR / "backupmanager-disk-health.sh"
    entries = [e for e in BM.collect_config_files({}) if e["path"] == str(BM.STATE_FILE)] + [
        {"cat": "system", "path": str(p), "size": 0, "mode": 0o700, "root": True, "unit": None, "readable": False}
        for p in (plan, health, Path("/etc/systemd/system/other.sh"))]

    def read(path, root):
        if root:
            raise PermissionError(f"{path}: needs root to read (sudo: a password is required)")
        return Path(path).read_bytes()
    monkeypatch.setattr(BM, "_read_file_bytes", read)
    ok, summary, path, _ = BM.build_config_archive(entries, {"app", "system"}, tmp_path)
    with tarfile.open(path) as tar:
        man = json.loads(tar.extractfile("manifest.json").read())
    assert ok and [x["path"] for x in man["rebuilt"]] == [str(plan), str(health)]
    assert [x["path"] for x in man["skipped"]] == ["/etc/systemd/system/other.sh"]
    assert "makes them again from your settings" in summary and "backupmanager-backrest-cloud.sh" in summary
    # without the settings in the archive nothing could rebuild them: skipped, as before
    (tmp_path / "x").mkdir()
    ok, summary, path, _ = BM.build_config_archive(entries, {"system"}, tmp_path / "x")
    assert "3 unreadable and skipped" in summary and "again from your settings" not in summary
    # the plain-bash restore kit names them and what to do
    assert 'H rebuilt' in BM.RESTORE_KIT_SH and 'elif cmd == "rebuilt"' in BM.RESTORE_KIT_SH


@pytest.mark.parametrize("tool", ["rclone", "rsync"])
@pytest.mark.parametrize("mode", ["oneway", "copy"])
def test_one_way_sync_keeps_what_it_deletes_or_replaces(tmp_path, tool, mode):
    """Review of 2026-12-15: a mirror (or copy) that deletes or overwrites in Path 2 moves those files into a dated
    folder INSIDE it (.backupmanager-kept/<date>, left alone by every sync) and keeps them the job's days — an emptied
    or wrong source, or ransomware-encrypted files, never take Path 2's copies with them. Dated folders past that are
    cleared; 0 = off."""
    if not shutil.which(tool):
        pytest.skip(f"{tool} isn't installed")
    src, dest = tmp_path / "src", tmp_path / "dest"
    for d in (src, dest):
        d.mkdir()
    (src / "a.txt").write_text("v1")
    (src / "gone.txt").write_text("keep me")
    for loc in (str(src), str(dest)):
        assert BM.write_marker(loc, BM.new_marker_info(loc))[0]
    kept_root = dest / ".backupmanager-kept"
    old = kept_root / "2000-01-01_000000"            # (a dated folder long past the limit: cleared by the next run)
    old.mkdir(parents=True)
    (old / "x").write_text("old")
    job = {"id": f"keep-{tool}-{mode}", "label": "k", "source": str(src), "dest": str(dest), "mode": mode,
           "trigger": "manual", "tool": tool}
    st = {"syncs": [job], "restic_jobs": [], "backup_jobs": [], "backrest_jobs": []}
    assert BM.apply_sync_job(st, job)[0]
    run = lambda: subprocess.run(["bash", job["script_path"]], capture_output=True, text=True, timeout=300,  # noqa: E731
                                 env={**os.environ, "HOME": os.environ["HOME"]})
    r = run()
    assert (dest / "a.txt").read_text() == "v1", r.stdout[-800:]
    assert not old.exists(), "a dated folder past the limit wasn't cleared"
    (src / "a.txt").write_text("v2-encrypted-by-something")    # (replaced: the old copy must be kept)
    (src / "gone.txt").unlink()                                 # (deleted: a mirror's copy must be kept)
    r = run()
    kept = {p.name: p.read_text() for p in kept_root.rglob("*") if p.is_file()}
    assert kept.get("a.txt") == "v1", (kept, r.stdout[-1200:])
    if mode == "oneway":
        assert kept.get("gone.txt") == "keep me" and not (dest / "gone.txt").exists()
    assert all(p.name[:4].isdigit() for p in kept_root.iterdir()), "kept files belong in dated folders"
    assert not (tmp_path / ".backupmanager-kept").exists(), "nothing beside Path 2"
    # 0 = off: nothing more is kept — and what was kept before today goes (today's stays until tomorrow's run)
    job["keep_deleted_days"] = 0
    assert BM.apply_sync_job(st, job)[0]
    older = kept_root / "2001-01-01_000000"
    older.mkdir()
    (older / "y").write_text("old")
    n_before = sum(1 for _ in kept_root.rglob("*"))
    (src / "a.txt").write_text("v3")
    run()
    assert not older.exists() and (dest / "a.txt").read_text() == "v3"
    assert sum(1 for _ in kept_root.rglob("*")) == n_before - 2      # (only that old folder and its file went)
    # a FILE called .backupmanager-kept in the source (anything that can write there could make one) is never synced
    # over the kept folder
    (src / ".backupmanager-kept").write_text("not a folder")
    r = run()
    assert kept_root.is_dir() and any(kept_root.iterdir()), r.stdout[-800:]


def test_kopia_never_thins_out_the_good_copies_while_the_source_is_empty(home):
    """Review of 2026-12-15: Kopia thins old snapshots by itself right after making one (its folder policy) — with the
    source emptied (deleted by mistake, ransomware) the empty snapshot pushed the good ones out while the alert said
    "kept". That run now keeps every snapshot; the next normal run puts the policy back."""
    if not shutil.which("kopia"):
        pytest.skip("kopia isn't installed")
    import json
    from datetime import datetime
    tmp_path, src, pw = home
    repo = tmp_path / "kopia-empty"
    repo.mkdir()
    job = {**_job(tmp_path, src, pw, repo=str(repo), engine="kopia"), "name": "kempty"}
    st = {"restic_jobs": [], "backup_jobs": [job], "backrest_jobs": [], "syncs": []}
    BM.generate_engine_backup_files(job, st)
    script = next(BM.SCRIPTS_DIR.glob("kopia-backup-kempty*.sh"))
    env = {**os.environ, "KOPIA_CONFIG_PATH": str(BM.kopia_config_path(job, str(repo))),
           "KOPIA_PASSWORD": pw.read_text().strip(), "KOPIA_CHECK_FOR_UPDATES": "false"}

    def snaps() -> list[dict]:
        r = subprocess.run(["kopia", "snapshot", "list", str(src), "--json"], env=env, capture_output=True, text=True,
                           timeout=120)
        return json.loads(r.stdout or "[]")
    _run(script)
    good = [p.name for p in src.iterdir() if p.name not in (".sync", BM.CRUMB_NAME)]
    assert good and len(snaps()) >= 1
    for p in list(src.iterdir()):                       # (emptied but for its .sync marker and breadcrumb)
        if p.name not in (".sync", BM.CRUMB_NAME):
            shutil.rmtree(p) if p.is_dir() else p.unlink()
    r = subprocess.run(["bash", str(script)], capture_output=True, text=True, timeout=600,
                       env={**os.environ, "HOME": os.environ["HOME"]})
    after = snaps()
    log = max(BM.job_log_files("kopia", job), key=lambda p: p.stat().st_mtime).read_text()
    assert len(after) >= 2, f"the empty snapshot pushed the good copy out:\n{log[-1500:]}\n{r.stdout[-500:]}"
    out = tmp_path / "kopia-good"
    r = subprocess.run(["kopia", "snapshot", "restore", after[0]["id"], str(out)], env=env, capture_output=True,
                       text=True, timeout=300)
    assert r.returncode == 0 and all((out / n).exists() for n in good), r.stderr
    # (the two runs within one second, 2026-12-20: the good one didn't count as "from before", and nothing was said or kept)
    since, = BM.backup_logs_dir("kopia").glob(".kempty.hold-since.*")
    f = since.read_text().split("\t")
    second = int(datetime.fromisoformat(after[0]["startTime"][:19] + "+00:00").timestamp())
    since.write_text("\t".join([str(min(int(f[0]), second)), str(second), *f[2:]]))
    # one file back, the others still missing (round 8: thinned in that very run, the good copy was gone): still kept…
    (src / "back.txt").write_text("back\n")
    _run(script)

    def latest() -> int:
        pol = subprocess.run(["kopia", "policy", "show", str(src), "--json"], env=env, capture_output=True, text=True,
                             timeout=120)
        return json.loads(pol.stdout)["retention"]["keepLatest"]
    assert latest() == 999999 and after[0]["id"] in [s["id"] for s in snaps()] and BM.kept_notes("kopia", job), \
        max(BM.job_log_files("kopia", job), key=lambda p: p.stat().st_mtime).read_text()[-4000:]
    # …until released: the folder's own policy again (keep the latest one, plus the daily / weekly … ones)
    for f in BM.kept_notes("kopia", job):
        f.unlink()
    _run(script)
    assert latest() == 1


def test_kopia_exclude_of_one_folder_leaves_the_others_whole(home):
    """Round 6: an exclude for ~/Projects/build was a "/build" rule on EVERY folder of the job — ~/Documents/build went
    missing from every backup, unsaid. A full path is a rule for the one folder that holds it."""
    if not shutil.which("kopia"):
        pytest.skip("kopia isn't installed")
    import json
    tmp_path, _src, pw = home
    docs, proj = tmp_path / "Documents", tmp_path / "Projects"
    for d in (docs, proj):
        (d / "build").mkdir(parents=True)
        (d / "build" / "f.txt").write_text("x\n")
        (d / "top.txt").write_text("t\n")
        assert BM.ensure_sync_marker(str(d))[0]
    repo = tmp_path / "kopia-excl"
    repo.mkdir()
    job = {**_job(tmp_path, docs, pw, repo=str(repo), engine="kopia"), "name": "kexcl",
           "sources": [str(docs), str(proj)],
           "excludes": BM.exclude_pattern("kopia", str(proj / "build"), str(proj))}
    st = {"restic_jobs": [], "backup_jobs": [job], "backrest_jobs": [], "syncs": []}
    BM.generate_engine_backup_files(job, st)
    _run(next(BM.SCRIPTS_DIR.glob("kopia-backup-kexcl*.sh")))
    env = {**os.environ, "KOPIA_CONFIG_PATH": str(BM.kopia_config_path(job, str(repo))),
           "KOPIA_PASSWORD": pw.read_text().strip(), "KOPIA_CHECK_FOR_UPDATES": "false"}

    def files(folder) -> set[str]:
        snap = json.loads(subprocess.run(["kopia", "snapshot", "list", str(folder), "--json"], env=env,
                                         capture_output=True, text=True, timeout=120).stdout)[-1]
        r = subprocess.run(["kopia", "ls", "-r", snap["id"]], env=env, capture_output=True, text=True, timeout=120)
        return {ln.strip().rstrip("/").split("/", 1)[-1] for ln in r.stdout.splitlines()}   # (without the root id)
    assert "build/f.txt" in files(docs), "Documents/build was left out by Projects' exclude"
    assert "build/f.txt" not in files(proj) and "top.txt" in files(proj)


def test_mirror_into_a_folder_whose_name_has_a_comma(tmp_path):
    """#5 of the review of 2026-12-15: Path 2 named 'Photos, 2024' is one place — the mirror copies there, and nothing
    is made in a folder called 'Photos' or ' 2024'."""
    if not shutil.which("rclone"):
        pytest.skip("rclone isn't installed")
    src, dest = tmp_path / "src", tmp_path / "Photos, 2024"
    for d in (src, dest):
        d.mkdir()
    (src / "a.jpg").write_text("x")
    for loc in (str(src), str(dest)):
        assert BM.write_marker(loc, BM.new_marker_info(loc))[0]
    job = BM.set_sync_dests({"id": "comma", "label": "c", "source": str(src), "mode": "oneway", "trigger": "manual",
                             "tool": "rclone"}, [str(dest)])
    st = {"syncs": [job], "restic_jobs": [], "backup_jobs": [], "backrest_jobs": []}
    assert BM.apply_sync_job(st, job)[0]
    _run(Path(job["script_path"]))
    assert (dest / "a.jpg").exists()
    assert not (tmp_path / "Photos").exists() and not (tmp_path / " 2024").exists()



@pytest.mark.parametrize("tool", ["rsync", "rclone"])
def test_mirror_keeps_inside_path_2_even_when_its_parent_is_read_only(tmp_path, tool):
    """Review of round 2: the first version kept files BESIDE Path 2 — a parent folder that isn't yours (a NAS share,
    a server's /srv) made every run fail, and a drive mounted at Path 2 had its files copied onto the parent's disk.
    Now inside Path 2 (.backupmanager-kept/<date>, left alone by every sync): the mirror works, the deleted file is
    kept there, and old dated folders are cleared. (rsync's relative folder for a server is read the same way: from
    the destination.)"""
    if not shutil.which(tool):
        pytest.skip(f"{tool} isn't installed")
    parent = tmp_path / "srv"
    dest = parent / "me"
    src = tmp_path / "src"
    for d in (src, dest):
        d.mkdir(parents=True)
    (src / "keep.txt").write_text("k")
    (src / "gone.txt").write_text("g")
    old = dest / ".backupmanager-kept" / "2000-01-01_000000"
    old.mkdir(parents=True)
    for loc in (str(src), str(dest)):
        assert BM.write_marker(loc, BM.new_marker_info(loc))[0]
    parent.chmod(0o555)                                  # (the folder above Path 2 isn't yours)
    try:
        job = BM.set_sync_dests({"id": f"ro-{tool}", "label": "r", "source": str(src), "mode": "oneway",
                                 "trigger": "manual", "tool": tool}, [str(dest)])
        st = {"syncs": [job], "restic_jobs": [], "backup_jobs": [], "backrest_jobs": []}
        assert BM.apply_sync_job(st, job)[0]

        def log() -> str:
            return "\n".join(p.read_text(errors="replace")[-1500:] for p in BM.sync_run_dirs(job)["log"].glob("*"))
        _run(Path(job["script_path"]))
        assert (dest / "gone.txt").exists() and not old.exists(), log()
        (src / "gone.txt").unlink()
        _run(Path(job["script_path"]))
        kept = list((dest / ".backupmanager-kept").rglob("gone.txt"))
        assert not (dest / "gone.txt").exists() and kept, log()
        assert sorted(p.name for p in dest.iterdir() if p.name != BM.CRUMB_NAME) == [".backupmanager-kept", ".sync", "keep.txt"]
    finally:
        parent.chmod(0o755)


def test_mirror_to_a_buckets_root_keeps_inside_the_bucket(tmp_path):
    """Review of round 2: a mirror to a whole bucket (s3:mybucket) asked for its kept folder beside it —
    s3:.backupmanager-kept, a bucket that can't exist — and failed at every run. Now inside the bucket. Run against
    rclone's own S3 server, on this computer only."""
    import re
    real = shutil.which("rclone")
    if not real:
        pytest.skip("rclone isn't installed")
    if not re.search(r"(?m)^\s+s3\s", subprocess.run([real, "serve", "--help"], capture_output=True, text=True,
                                                    timeout=30).stdout):
        pytest.skip("this rclone has no S3 server of its own (1.65+)")
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    root = tmp_path / "s3root"
    (root / "bkt").mkdir(parents=True)
    srv = subprocess.Popen([real, "serve", "s3", str(root), "--addr", f"127.0.0.1:{port}"],   # (this computer only)
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        env = {**os.environ, "RCLONE_CONFIG_BMS3_TYPE": "s3", "RCLONE_CONFIG_BMS3_PROVIDER": "Rclone",
               "RCLONE_CONFIG_BMS3_ENDPOINT": f"http://127.0.0.1:{port}"}
        src = tmp_path / "src"
        src.mkdir()
        (src / "keep.txt").write_text("k")
        (src / "gone.txt").write_text("g")
        assert BM.write_marker(str(src), BM.new_marker_info(str(src)))[0]
        info = BM.new_marker_info("bms3:bkt")              # (written straight into the server's folder)
        (root / "bkt" / ".sync").write_text(BM.MARKER_HEADER + "".join(
            f"{k}={info[k]}\n" for k in ("id", "created", "generation", "host", "location") if info.get(k)))
        time.sleep(2)
        job = BM.set_sync_dests({"id": "bucket", "label": "b", "source": str(src), "mode": "oneway",
                                 "trigger": "manual", "tool": "rclone"}, ["bms3:bkt"])
        st = {"syncs": [job], "restic_jobs": [], "backup_jobs": [], "backrest_jobs": []}
        assert BM.apply_sync_job(st, job)[0]
        run = lambda: subprocess.run(["bash", job["script_path"]], capture_output=True, text=True, timeout=300,  # noqa: E731
                                     env=env)

        def log() -> str:
            return "\n".join(p.read_text(errors="replace")[-2000:] for p in BM.sync_run_dirs(job)["log"].glob("*"))
        run()
        assert (root / "bkt" / "gone.txt").exists(), log()
        (src / "gone.txt").unlink()
        r = run()
        kept = list((root / "bkt" / ".backupmanager-kept").rglob("gone.txt"))
        assert not (root / "bkt" / "gone.txt").exists() and kept, log() + r.stderr[-500:]
        assert not (root / ".backupmanager-kept").exists()
    finally:
        os.killpg(srv.pid, 9)
        srv.wait()


def test_restic_hold_still_works_after_a_folder_is_added(home):
    """Review of 2026-12-15 (V5): restic's --latest counts per set of folders — after a folder was added to the job,
    it listed 3 snapshots and the "many files gone" check silently never ran. Now the two newest by time. Real
    restic."""
    if not shutil.which("restic"):
        pytest.skip("restic isn't installed")
    import json
    import time
    tmp_path, src, pw = home
    for n in range(10):
        (src / f"doc-{n}.txt").write_text(f"{n}\n")
    repo = tmp_path / "repo-v5"
    job = _job(tmp_path, src, pw, repo=str(repo), delete_alert=3, keep_daily=1, keep_weekly=0, keep_monthly=0,
               name="v5")
    st = {"restic_jobs": [job], "backup_jobs": [], "backrest_jobs": [], "syncs": []}
    BM.generate_restic_backup_files(job, st)
    script = BM.SCRIPTS_DIR / "restic-backup-v5.sh"
    _run(script)
    extra = tmp_path / "more"
    extra.mkdir()
    (extra / "x.txt").write_text("x\n")
    assert BM.ensure_sync_marker(str(extra))[0]
    job["sources"] = [str(src), str(extra)]
    BM.generate_restic_backup_files(job, st)                         # (a folder added: a new set of folders)
    time.sleep(1.1)
    _run(script)
    for n in range(8):
        (src / f"doc-{n}.txt").unlink()
    time.sleep(1.1)
    r = _run(script)
    env = {**os.environ, "RESTIC_REPOSITORY": str(repo), "RESTIC_PASSWORD_FILE": str(pw)}
    snaps = json.loads(subprocess.run(["restic", "snapshots", "--json"], env=env, capture_output=True, text=True,
                                      timeout=120).stdout)
    assert any("bm-held" in (x.get("tags") or []) for x in snaps), r.stdout[-1500:]


def test_restic_keeps_old_snapshots_while_the_source_is_empty(home):
    """Review of 2026-12-15 (V6): restic had no "source emptied" guard (borg / kopia / tar did) — a small folder
    wiped by mistake was thinned away after a week. Now the same shared check: the run is made, nothing is thinned,
    and it says so. Real restic."""
    if not shutil.which("restic"):
        pytest.skip("restic isn't installed")
    import json
    import time
    tmp_path, src, pw = home
    repo = tmp_path / "repo-v6"
    job = _job(tmp_path, src, pw, repo=str(repo), delete_alert=0, keep_daily=1, keep_weekly=0, keep_monthly=0,
               name="v6")
    BM.generate_restic_backup_files(job, {"restic_jobs": [job], "backup_jobs": [], "backrest_jobs": [], "syncs": []})
    script = BM.SCRIPTS_DIR / "restic-backup-v6.sh"
    _run(script)
    for p in list(src.iterdir()):
        if p.name not in (".sync", BM.CRUMB_NAME):
            shutil.rmtree(p) if p.is_dir() else p.unlink()
    time.sleep(1.1)
    _run(script)
    env = {**os.environ, "RESTIC_REPOSITORY": str(repo), "RESTIC_PASSWORD_FILE": str(pw)}
    snaps = json.loads(subprocess.run(["restic", "snapshots", "--json"], env=env, capture_output=True, text=True,
                                      timeout=120).stdout)
    assert len(snaps) == 2, len(snaps)                                # (keep-daily 1 would have left only the empty one)
    log = "".join(p.read_text(errors="replace") for p in (BM.SCRIPTS_DIR / "logs").rglob("*v6*.log"))
    assert "folders being backed up are EMPTY" in log


def test_a_repository_inside_its_own_folder_isnt_saved_into_itself(home, tmp_path):
    """Pass 7 of the ten: a repository inside the folder it backs up saved itself too: each run grew it by its own size.
    The folder is also reached through a link. Real restic, and Kopia where it's installed."""
    if not shutil.which("restic"):
        pytest.skip("restic isn't installed")
    import json
    _t, src, pw = home
    link = tmp_path / "link[1]"
    link.symlink_to(src)
    repo = src / "my backups" / "repo"
    repo.parent.mkdir()
    job = _job(tmp_path, src, pw, repo=str(link / "my backups" / "repo"))
    BM.generate_restic_backup_files(job, {"restic_jobs": [job], "backup_jobs": [], "backrest_jobs": [], "syncs": []})
    for _ in range(2):
        _run(BM.SCRIPTS_DIR / "restic-backup-home.sh")
    env = {**os.environ, "RESTIC_REPOSITORY": str(repo), "RESTIC_PASSWORD_FILE": str(pw)}
    ls = subprocess.run(["restic", "ls", "latest", "--json"], env=env, capture_output=True, text=True, timeout=120).stdout
    paths = [json.loads(x).get("path", "") for x in ls.splitlines()]
    assert any(p.endswith("a.txt") for p in paths) and not any("my backups/repo" in p for p in paths), paths[-5:]


def test_tar_leaves_another_computers_half_written_archive(home):
    """Pass 9 of the ten: a tar job deleted every .partial of its name — also one another computer was writing just then."""
    needs("zstd")
    tmp_path, src, pw = home
    dest = tmp_path / "tars"
    dest.mkdir()
    job = _job(tmp_path, src, pw, repo=str(dest), engine="tar", keep_last=3)
    BM.generate_engine_backup_files(job, {"restic_jobs": [], "backup_jobs": [job], "backrest_jobs": [], "syncs": []})
    script = BM.SCRIPTS_DIR / "tar-backup-home.sh"
    _run(script)
    made = next(p.name for p in dest.iterdir() if ".tar" in p.name and "partial" not in p.name)
    prefix = made[:BM.re.search(r"-\d{4}-\d\d-\d\d_", made).start()]
    theirs, ours = dest / f"{prefix}-2026-01-01_01-01-01.tar.gz.partial", dest / f"{prefix}-2026-01-02_01-01-01.tar.gz.partial"
    theirs.write_text("another computer is writing this")
    ours.write_text("left by this computer")
    # (other tests' tar jobs of this name leave their own: this destination's is the one naming this run's archive)
    notes = [p for p in (BM.SCRIPTS_DIR / "logs").rglob(".*.made.*.partial") if p.read_text().strip() == f"{made}.partial"]
    assert len(notes) == 1, notes
    notes[0].write_text(ours.name + "\n")
    _run(script)
    assert theirs.exists() and not ours.exists()


def test_two_way_sync_locks_both_sides(home, tmp_path):
    """Pass 9: the lock that makes computers take turns was only put in Path 2. With the shared folder as Path 1 it was
    never seen: both synced at once. Another computer's lock in EITHER side now makes this run wait its turn."""
    needs_two_way()
    if not shutil.which("rclone"):
        pytest.skip("rclone isn't installed")
    import time
    a, b = tmp_path / "hub", tmp_path / "mine"
    for d in (a, b):
        d.mkdir()
        (d / "same.txt").write_text("x\n")
        assert BM.ensure_sync_marker(str(d))[0]
    job = {"id": "turns", "label": "turns", "source": str(a), "dest": str(b), "mode": "bisync", "trigger": "manual"}
    st = {"syncs": [job], "restic_jobs": [], "backup_jobs": [], "backrest_jobs": []}
    ok, msg = BM.apply_sync_job(st, job)
    assert ok, msg
    script = job["script_path"]
    _run(Path(script))
    for side in (a, b):
        assert not (side / ".backupmanager-kept" / "sync.lock").exists(), "its own lock is taken away again"
    lock = a / ".backupmanager-kept" / "sync.lock"
    lock.parent.mkdir(exist_ok=True)
    lock.write_text(f"another-machine tok-1 1 {int(time.time())}\n")
    (a / "new.txt").write_text("y\n")
    subprocess.run(["bash", str(script)], capture_output=True, text=True, timeout=120,
                   env={**os.environ, "HUB_LOCK_TRIES": "2", "HUB_LOCK_WAIT": "0"})
    assert not (b / "new.txt").exists() and "tok-1" in lock.read_text()
    lock.unlink()
    _run(Path(script))
    assert (b / "new.txt").exists()


def _engine_job(tmp_path, srcs, pw, repo, engine, name, **kw):
    job = _job(tmp_path, srcs[0], pw, repo=str(repo), engine=engine, **kw)
    job.update(name=name, sources=[str(s) for s in srcs])
    BM.generate_engine_backup_files(job, {"restic_jobs": [], "backup_jobs": [job], "backrest_jobs": [], "syncs": []})
    return BM.backup_script_path(engine, name)


@pytest.mark.parametrize("engine", ["borg", "kopia"])
def test_a_repository_that_is_gone_is_never_made_anew(home, engine):
    """Microscope E-1, E-2: with the repository's disk not mounted (Kopia: the mount point itself; Borg: a server), the run
    made a new repository in its place and said "Completed". Once it opened, a missing one is a failure, and said."""
    if not shutil.which(engine):
        pytest.skip(f"{engine} isn't installed")
    tmp_path, src, pw = home
    repo = tmp_path / "usb"
    if engine == "kopia":
        repo.mkdir()
    script = _engine_job(tmp_path, [src], pw, repo, engine, f"gone-{engine}")
    _run(script)
    away = tmp_path / "away"
    repo.rename(away)
    if engine == "kopia":
        repo.mkdir()                                 # (the empty mount point)
    else:                                            # (no breadcrumb guard, as for a server's address: Borg's list file)
        BM.helper_path(script, "crumbdests").write_text("\n")
    r = subprocess.run(["bash", str(script)], capture_output=True, text=True, timeout=200)
    assert r.returncode != 0 and "is gone: it was there at an earlier run" in r.stdout, r.stdout[-1500:]
    assert not repo.exists() or not any(repo.iterdir())
    if repo.exists():
        repo.rmdir()
    away.rename(repo)
    _run(script)                                     # (the disk is back)


def test_borg_takes_an_empty_folder(home):
    """Microscope E-7: saving the job put a breadcrumb in the empty folder chosen for the repository; Borg then refused it
    at every run."""
    if not shutil.which("borg"):
        pytest.skip("borg isn't installed")
    tmp_path, src, pw = home
    repo = tmp_path / "empty"
    repo.mkdir()
    _run(_engine_job(tmp_path, [src], pw, repo, "borg", "emptyborg"))
    assert (repo / "config").exists()


def test_tar_leaves_out_what_was_asked_and_nothing_else(home):
    """Microscope E-3, E-6, E-19, E-10: archives kept inside the folder held all the earlier ones; a full-path exclude matched
    nothing; folders starting with "-" or holding a backslash. One folder, and several. Real tar."""
    tmp_path, src, pw = home
    for d in ("cache", "old/data/cache", "my [1] backups"):
        (src / d).mkdir(parents=True)
        (src / d / "f.txt").write_text("x")
    (src / "my [1] backups" / "mine.txt").write_text("mine")
    dash, back = tmp_path / "-dash", tmp_path / "a\\tb"
    for d in (dash, back):
        d.mkdir()
        (d / "in.txt").write_text("x")
        assert BM.ensure_sync_marker(str(d))[0]
    dest = src / "my [1] backups"
    import time
    for n, srcs in (("onetar", [src]), ("manytar", [src, dash, back]), ("dashtar", [dash])):
        script = _engine_job(tmp_path, srcs, pw, dest, "tar", n, keep_last=3, compression="gzip", excludes=f"{src}/cache\n")
        for _ in range(2):
            _run(script)
            time.sleep(1.1)
        arch = sorted(p for p in dest.iterdir() if p.name.startswith(n + "-") and p.name.endswith(".gz"))
        assert len(arch) == 2
        names = subprocess.run(["tar", "-tf", str(arch[-1])], capture_output=True, text=True).stdout
        if src in srcs:
            assert "old/data/cache/f.txt" in names and "mine.txt" in names and "a.txt" in names
            assert "data/cache/f.txt" not in names.replace("old/data/cache/f.txt", ""), "left out, as asked"
            assert not [x for x in names.splitlines() if f"/{n}-2" in x], "never its own archives"
        if dash in srcs:
            assert "-dash/in.txt" in names
        if back in srcs:
            assert "tb/in.txt" in names


def test_kopia_files_it_couldnt_read_are_named(home):
    """Microscope E-9: Kopia's own wording for an unreadable file wasn't known: a warning with no name in it."""
    out = subprocess.run(["bash", "-c", BM.SKIP_REPORT_BASH + '\nbm_skip_items'], capture_output=True, text=True, input=(
        'Snapshotting me@pc:/home/me/data ...\n ! Error when processing "sub dir/secret": open /home/me/data/sub dir/secret: '
        "permission denied\n")).stdout
    assert "/home/me/data/sub dir/secret" in out and out.startswith("denied"), out


def _pair(tmp_path, name, n=40, **kw):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    for i in range(n):
        (a / f"f{i:02}").write_bytes(b"GOOD" + os.urandom(3000))
    b.mkdir()
    for d in (a, b):
        assert BM.ensure_sync_marker(str(d))[0]
    job = {"id": name, "label": name, "source": str(a), "dest": str(b), "mode": "bisync", "trigger": "manual", **kw}
    ok, msg = BM.apply_sync_job({"syncs": [job], "restic_jobs": [], "backup_jobs": [], "backrest_jobs": []}, job)
    assert ok, msg
    return a, b, job


def _sync_run(job, *args, **env):
    return subprocess.run(["bash", job["script_path"], *args], capture_output=True, text=True, timeout=200,
                          env={**os.environ, "HUB_LOCK_SETTLE": "0", "HUB_LOCK_TRIES": "2", "HUB_LOCK_WAIT": "0", **env})


def _good(d):
    return sum(f.read_bytes()[:4] == b"GOOD" for f in d.glob("f??"))


@pytest.mark.parametrize("keep", [14, 0])
def test_bringing_files_back_never_deletes_the_good_copies(home, tmp_path, keep):
    """Microscope S1 (critical): ↩ "Bring the files back" ran beside the job. A run starting meanwhile — or after it was cut
    off — took the files not back yet for deleted, and deleted the good copies on the other side. Now it's the job's own
    run: another one waits its turn, and after a cut-off the next run finishes it first. Real rclone."""
    needs_two_way()
    import signal
    import time
    if not shutil.which("rclone"):
        pytest.skip("rclone isn't installed")
    a, b, job = _pair(tmp_path, f"back{keep}", keep_deleted_days=keep)
    assert _sync_run(job).returncode == 0 and _good(b) == 40
    time.sleep(1.1)
    for i in range(30):
        (a / f"f{i:02}").write_bytes(b"EVIL" + os.urandom(3000))
    _sync_run(job)
    h = BM.sync_hold(job)
    assert h and h["kind"] == "manychanged" and h["side"] == 1 and _good(b) == 40
    # cut off half-way (slowed down, then killed whole), with another run tried meanwhile
    stamp = time.strftime("%Y-%m-%d_%H%M%S")              # (today's: an old one is cleared after the job's days)
    p = subprocess.Popen(["bash", job["script_path"], "--bring-back", "1", stamp, h["dest"]],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
                         env={**os.environ, "HUB_LOCK_SETTLE": "0", "RCLONE_BWLIMIT": "8k", "RCLONE_TRANSFERS": "1"})
    kept = a / ".backupmanager-kept" / f"replaced-{stamp}"
    for _ in range(200):
        if kept.is_dir() and len(list(kept.iterdir())) >= 5:
            break
        time.sleep(0.1)
    assert _sync_run(job).returncode == 4, "another run meanwhile waits its turn"
    os.killpg(p.pid, signal.SIGKILL)
    p.wait()
    assert len(list(a.glob("f??"))) < 40 or _good(a) < 40, "it was cut off before the end"
    assert _good(b) == 40
    r = _sync_run(job)                                    # (an ordinary run: finishes it, then syncs)
    assert r.returncode == 0, r.stdout[-1500:] + r.stderr[-500:]
    assert _good(a) == 40 and _good(b) == 40
    evil = [f for f in (a / ".backupmanager-kept").rglob("f??") if f.read_bytes()[:4] == b"EVIL"]
    assert len({f.name for f in evil}) == 30, "what was replaced is kept aside"
    (a / "f00").unlink()                                  # (and afterwards it's an ordinary sync again)
    assert _sync_run(job).returncode == 0 and not (b / "f00").exists() and _good(b) == 39


def test_two_way_where_nothing_can_be_kept_beside(home, tmp_path):
    """Microscope S2: a remote folder inside one you can't write in: the kept-copies folder failed in the middle of the run, so
    a deleted file came back ("ok") and the first edit stopped the sync for good."""
    needs_two_way()
    import time
    if not shutil.which("rclone") or os.geteuid() == 0:
        pytest.skip("rclone isn't installed (or root: nothing is read-only)")
    parent = tmp_path / "srv"
    (parent / "share").mkdir(parents=True)
    a = tmp_path / "a"
    a.mkdir()
    for n in ("one", "two", "three", "four", "five", "six"):
        (a / n).write_text(n)
    for d in (a, parent / "share"):
        assert BM.ensure_sync_marker(str(d))[0]
    env = {"RCLONE_CONFIG_NAS_TYPE": "alias", "RCLONE_CONFIG_NAS_REMOTE": str(parent)}
    old = {k: os.environ.get(k) for k in env}
    os.environ.update(env)
    try:
        job = {"id": "noplace", "label": "noplace", "source": str(a), "dest": "nas:share", "mode": "bisync", "trigger": "manual"}
        ok, msg = BM.apply_sync_job({"syncs": [job], "restic_jobs": [], "backup_jobs": [], "backrest_jobs": []}, job)
        assert ok, msg
        parent.chmod(0o555)
        assert _sync_run(job).returncode == 0
        time.sleep(1.1)
        (a / "one").unlink()
        r = _sync_run(job)
        assert r.returncode == 0 and not (a / "one").exists() and not (parent / "share" / "one").exists(), r.stdout[-1500:]
        (a / "two").write_text("edited")
        r = _sync_run(job)
        assert r.returncode == 0 and (parent / "share" / "two").read_text() == "edited", r.stdout[-1500:]
    finally:
        parent.chmod(0o755)
        for k, v in old.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)


def test_two_way_after_copy_mode_deletes_nothing(home, tmp_path):
    """Microscope S9, S7: files deleted while the job was in Copy mode ("never deletes") were deleted on the other side by its
    first two-way run. And a lock dated in the future (a computer whose clock was ahead) blocked the pair for as long."""
    needs_two_way()
    import time
    if not shutil.which("rclone"):
        pytest.skip("rclone isn't installed")
    a, b, job = _pair(tmp_path, "modes", n=8)
    st = {"syncs": [job], "restic_jobs": [], "backup_jobs": [], "backrest_jobs": []}
    assert _sync_run(job).returncode == 0
    for mode in ("copy", "bisync"):
        old = dict(job)
        job["mode"] = mode
        ok, msg = BM.apply_sync_job(st, job, old)
        assert ok, msg
        if mode == "copy":
            (a / "f01").unlink()
            assert _sync_run(job).returncode == 0 and (b / "f01").exists()
    lock = b / ".backupmanager-kept" / "sync.lock"
    lock.parent.mkdir(exist_ok=True)
    lock.write_text(f"gone-machine tok 1 {int(time.time()) + 86400 * 30}\n")
    r = _sync_run(job)
    assert r.returncode == 0 and (b / "f01").exists() and (a / "f01").exists(), r.stdout[-1500:]


def _fake_discord(tmp_path, monkeypatch):
    """What a script's alerts say: its curl writes the message down instead of posting it."""
    b = tmp_path / "fakebin"
    b.mkdir(exist_ok=True)
    out = tmp_path / "said.txt"
    (b / "curl").write_text('#!/bin/bash\nwhile (( $# )); do [[ "$1" == -d ]] && { printf "%s\\n" "$2" >> ' + BM.shlex.quote(str(out)) +
                            '; break; }; shift; done\nprintf 204\nexit 0\n')
    (b / "curl").chmod(0o755)
    monkeypatch.setenv("PATH", f"{b}:{os.environ['PATH']}")

    def said():
        import json
        rows = [json.loads(x)["embeds"][0] for x in out.read_text().splitlines()] if out.exists() else []
        out.unlink(missing_ok=True)
        return [(r["title"], json.dumps(r, ensure_ascii=False)) for r in rows]
    return said


# (about 15 real backups: on a busy computer, in one shuffled order, over 600 s as a whole three times, 2026-12-23/24, while no single run
# took 240 s; the limit is there against a hang, and _run says what a run that slow waits on)
@pytest.mark.timeout(1200)
@pytest.mark.parametrize("engine", ["restic", "borg", "kopia", "tar"])
def test_a_folder_that_is_away_is_skipped(home, engine, monkeypatch):
    """The owner, 2026-12-15: treat each source folder like a destination. One that's offline — or suddenly empty — is
    skipped, the others are backed up; nothing old is removed meanwhile; said once; picked up again by itself."""
    if engine == "tar":
        needs("zstd")
    import json
    import time
    if not shutil.which(engine):
        pytest.skip(f"{engine} isn't installed")
    tmp_path, src, pw = home
    two = tmp_path / "usb photos"
    two.mkdir()
    (two / "pic.jpg").write_text("a picture")
    assert BM.ensure_sync_marker(str(two))[0]
    said = _fake_discord(tmp_path, monkeypatch)
    repo, name = tmp_path / "repo", f"two-{engine}"
    if engine == "kopia":
        repo.mkdir()
    job = {**_job(tmp_path, src, pw, repo=str(repo), keep_daily=1, keep_weekly=0, keep_monthly=0, keep_last=1),
           "name": name, "sources": [str(src), str(two)], "engine": engine}
    if engine == "restic":
        job.pop("engine")
        job["keep_last"] = 0
    st = {"restic_jobs": [], "backup_jobs": [], "backrest_jobs": [], "syncs": [], "notify": {}}
    monkeypatch.setattr(BM, "job_webhook_bash", lambda *a: '"https://example.invalid/hook"')
    (BM.generate_restic_backup_files if engine == "restic" else BM.generate_engine_backup_files)(job, st)
    script = BM.backup_script_path(engine, name)

    def holds_pic(wait=1.1):
        time.sleep(wait)
        env = {**os.environ, "RESTIC_REPOSITORY": str(repo), "RESTIC_PASSWORD_FILE": str(pw), "BORG_REPO": str(repo),
               "BORG_PASSPHRASE": pw.read_text().strip()}
        if engine == "restic":
            o = subprocess.run(["restic", "find", "pic.jpg"], env=env, capture_output=True, text=True).stdout
        elif engine == "borg":
            names = subprocess.run(["borg", "list", "--short"], env=env, capture_output=True, text=True).stdout.split()
            o = "".join(subprocess.run(["borg", "list", f"::{n}"], env=env, capture_output=True, text=True).stdout for n in names)
        elif engine == "tar":
            o = "".join(subprocess.run(f"zstd -dc '{f}' | tar -t", shell=True, capture_output=True, text=True).stdout
                        for f in repo.glob("*.tar.zst"))
        else:
            cfg = str(BM.kopia_config_path(job, str(repo)))
            o = subprocess.run(["kopia", "--config-file", cfg, "snapshot", "list", "--json", str(two)], env={
                **os.environ, "KOPIA_PASSWORD": pw.read_text().strip()}, capture_output=True, text=True).stdout
            return bool(json.loads(o or "[]"))
        return "pic.jpg" in o
    _run(script)
    assert holds_pic() and not BM.skipped_folders(engine, job)
    said()
    away = tmp_path / "unplugged"
    for how in ("gone", "empty"):
        two.rename(away)
        if how == "empty":                       # (the mount point stays; its marker wasn't recorded as required here)
            two.mkdir()
            for f in (".sync", BM.CRUMB_NAME):
                if (away / f).exists():
                    shutil.copy2(away / f, two / f)
        (src / "a.txt").write_text(f"newer, {how}\n")
        for n in range(3):                       # (keep 1: without the hold its good copy would be gone by now)
            r = _run(script)
            msgs = said()
            assert "with warnings" in r.stdout and "skipped for now" in r.stdout, r.stdout[-1500:]
            warned = [d for t, d in msgs if "folder(s) skipped" in t and t.startswith("📂")]
            assert len(warned) == (1 if n == 0 else 0), (n, msgs)
            if warned:
                assert str(two) in warned[0] and "The other 1 folder(s) of this job are backed up" in warned[0]
        assert holds_pic(), "its last good copy stays"
        assert BM.skipped_folders(engine, job) == [str(two)]
        if engine != "kopia":
            p = subprocess.run(["bash", str(script), "--prune-only"], capture_output=True, text=True, timeout=120)
            assert p.returncode == 1 and "NOT thinned" in p.stdout and holds_pic(0)
        if two.exists():
            shutil.rmtree(two)
        away.rename(two)
        r = _run(script)
        assert "skipped" not in r.stdout.split("Back again")[-1].replace("folder(s) back", ""), r.stdout[-800:]
        assert any("folder(s) back" in t for t, _d in said()) and BM.skipped_folders(engine, job) == []
    # you say it's meant to be empty: backed up as it is, no longer skipped
    (two / "pic.jpg").unlink()
    assert "skipped for now" in _run(script).stdout
    BM.skipped_folder_done(engine, job, str(two))
    assert "skipped for now" not in _run(script).stdout and BM.skipped_folders(engine, job) == []
    # every folder gone: a failure, and said
    two.rename(away)
    src.rename(tmp_path / "data-away")
    said()
    r = subprocess.run(["bash", str(script)], capture_output=True, text=True, timeout=120)
    assert r.returncode == 1 and any("no folder to back up" in t for t, _d in said())


def _restic_setup(home, monkeypatch, name, **kw):
    if not shutil.which("restic"):
        pytest.skip("restic isn't installed")
    tmp_path, src, pw = home
    said = _fake_discord(tmp_path, monkeypatch)
    monkeypatch.setattr(BM, "job_webhook_bash", lambda *a: '"https://example.invalid/hook"')
    job = {**_job(tmp_path, src, pw, repo=str(tmp_path / "repo"), keep_weekly=0, keep_monthly=0), "name": name, **kw}
    BM.generate_restic_backup_files(job, {"restic_jobs": [job], "backup_jobs": [], "backrest_jobs": [], "syncs": [], "notify": {}})
    env = {**os.environ, "RESTIC_REPOSITORY": job["repo"], "RESTIC_PASSWORD_FILE": str(pw)}

    def rs(*a):
        return subprocess.run(["restic", *a], env=env, capture_output=True, text=True, timeout=200)
    return tmp_path, src, job, BM.backup_script_path("restic", name), said, rs


def test_a_wrong_clock_never_deletes_the_new_backup(home, monkeypatch):
    """Microscope RS-1: with snapshots dated in the future (the clock was ahead) filling every keep slot, each new backup was
    deleted in the run that made it, with a tick. Now nothing is removed, and it's said which one is in the way."""
    import json
    tmp_path, src, job, script, said, rs = _restic_setup(home, monkeypatch, "clock", keep_daily=2)
    _run(script)
    tag, host = json.loads(rs("snapshots", "--json").stdout)[0]["tags"], json.loads(rs("snapshots", "--json").stdout)[0]["hostname"]
    for d in ("2098-01-01 10:00:00", "2098-01-02 10:00:00"):
        assert rs("backup", str(src), "--time", d, "--host", host, *[x for t in tag for x in ("--tag", t)]).returncode == 0
    said()
    (src / "brand-new.txt").write_text("made today")
    r = _run(script)
    assert "brand-new.txt" in rs("find", "brand-new.txt").stdout and "later than now" in r.stdout
    assert any("2098-01-02" in d for _t, d in said())
    n = len(json.loads(rs("snapshots", "--json").stdout))
    p = subprocess.run(["bash", str(script), "--prune-only"], capture_output=True, text=True, timeout=120)
    assert p.returncode == 1 and len(json.loads(rs("snapshots", "--json").stdout)) == n
    for s in json.loads(rs("snapshots", "--json").stdout):      # (those removed: cleaned up as usual again)
        if s["time"].startswith("2098"):
            rs("forget", s["id"])
    _run(script)
    # (today's newest — and restic keeps the very first one too while a rule isn't full yet)
    assert len(json.loads(rs("snapshots", "--json").stdout)) == 2 and "brand-new.txt" in rs("find", "brand-new.txt").stdout


def test_prune_now_frees_space_and_a_gone_repository_is_said(home, monkeypatch):
    """Microscope RS-5: "Prune Now" freed nothing when the daily runs had already dropped the snapshots. RS-4: a repository gone
    from its place was made anew, "Completed"."""
    tmp_path, src, job, script, said, rs = _restic_setup(home, monkeypatch, "prune", keep_daily=1)
    size = lambda: sum(f.stat().st_size for f in (tmp_path / "repo").rglob("*") if f.is_file())  # noqa: E731
    _run(script)                                          # (the first one: the week's clean-up is done now)
    (src / "big.bin").write_bytes(os.urandom(12_000_000))
    _run(script)
    (src / "big.bin").unlink()
    _run(script)                                          # (its snapshot goes, its data stays till the next clean-up)
    assert size() > 11_000_000
    assert subprocess.run(["bash", str(script), "--prune-only"], capture_output=True, text=True, timeout=200).returncode == 0
    assert size() < 3_000_000, "the space is free now"
    text = script.read_text()                             # (as for a server's address: no breadcrumb there)
    script.write_text(BM.re.sub(r"CRUMB_DST_PATHS=\(.*\)", 'CRUMB_DST_PATHS=("")', text))
    (tmp_path / "repo").rename(tmp_path / "unmounted")
    said()
    r = subprocess.run(["bash", str(script)], capture_output=True, text=True, timeout=120)
    assert r.returncode == 1 and not (tmp_path / "repo").exists() and any("repository gone" in t for t, _d in said()), r.stdout[-900:]


def test_an_emptied_folder_with_its_own_repository_inside(home, monkeypatch):
    """Microscope RS-3: the job's own repository inside the folder counted as "files": emptied, the folder was thinned as
    usual, and the last good snapshot went."""
    tmp_path, src, pw = home
    (src / "bk").mkdir()
    _t, src, job, script, said, rs = _restic_setup(home, monkeypatch, "inside", keep_daily=1, repo=str(src / "bk" / "repo"))
    _run(script)
    for f in (src / "a.txt", src / "sub dir" / "b.bin"):
        f.unlink()
    r = _run(script)
    assert "EMPTY" in r.stdout and "a.txt" in rs("find", "a.txt").stdout


def test_a_failed_check_is_said_and_never_called_busy(home, monkeypatch):
    """Microscope RS-2, RS-6, RS-7: the alert of a damaged repository wasn't valid (line breaks in it) and never arrived; a check
    that couldn't write its lock said "in use"; an encrypted rclone setup made it wait at a password question."""
    tmp_path, src, job, script, said, rs = _restic_setup(home, monkeypatch, "check", keep_daily=3)
    _run(script)
    pack = max((tmp_path / "repo" / "data").rglob("*"), key=lambda f: f.stat().st_size if f.is_file() else 0)
    pack.chmod(0o644)
    pack.unlink()
    text = BM.check_script("restic", job, {"notify": {}})
    assert "RCLONE_ASK_PASSWORD=false" in text
    chk = tmp_path / "check.sh"
    chk.write_text(text)
    said()
    r = subprocess.run(["bash", str(chk)], capture_output=True, text=True, timeout=200)
    got = said()                                          # (json.loads in there: a broken message would raise)
    assert r.returncode == 1 and any("check failed" in t.lower() for t, _d in got), (r.stdout[-800:], got)
    if os.geteuid() != 0:
        locks = tmp_path / "repo" / "locks"
        locks.chmod(0o555)
        try:
            r = subprocess.run(["bash", str(chk)], capture_output=True, text=True, timeout=200)
        finally:
            locks.chmod(0o755)
        assert r.returncode == 1 and "in use" not in r.stdout, r.stdout[-800:]


def test_always_unlock_finds_the_backup_behind_options():
    """Microscope RS-10: "Always remove stale locks" looked for "backup" as the first word; restic 0.16+ gets --retry-lock
    before it, so nothing was ever unlocked."""
    f = "restic() {\n" + BM.RESTIC_UNLOCK_IF + '\n        BM_UNLOCKED="$RESTIC_REPOSITORY"; echo UNLOCK\n    fi\n}\n'
    r = subprocess.run(["bash", "-c", f + 'RESTIC_REPOSITORY=/r; restic snapshots; echo -; restic --retry-lock 10m backup /x; '
                        'restic --retry-lock 10m backup /x'], capture_output=True, text=True)
    assert r.stdout == "-\nUNLOCK\n", r


@pytest.mark.parametrize("kind", ["postgres", "mariadb"])
def test_a_database_dump_is_restored(tmp_path, kind):
    """Microscope DB-1 (critical): the restore script was a syntax error since 2026.12.09.92 — no dump could be loaded. Every form
    of it is read by bash, and run with a stand-in docker: checked first, saved as it is, the app stopped and started again."""
    import gzip
    import itertools
    b = tmp_path / "bin"
    b.mkdir()
    (b / "docker").write_text('#!/bin/bash\necho "$*" >> "$CALLS"\n[[ "$*" == *FAILLOAD* ]] && exit 3\n'
                              '[[ "$1" == exec && "$*" == *dump* ]] && { echo "-- the database now"; exit 0; }\n'
                              '[[ "$1" == exec ]] && { cat > "$LOADED.part"; [[ -s "$LOADED.part" ]] && mv "$LOADED.part" "$LOADED"; }\nexit 0\n')
    (b / "docker").chmod(0o755)
    dump = tmp_path / "my dump's.sql.gz"
    st = {"container": "db 1", "type": kind, "user": "o'neil", "folder": str(tmp_path / "du mps")}
    env = {**os.environ, "PATH": f"{b}:{os.environ['PATH']}", "CALLS": str(tmp_path / "calls"), "LOADED": str(tmp_path / "loaded")}
    for safety, stop, fetched in itertools.product((True, False), (["web app", "x"], []), (True, False)):
        with gzip.open(dump, "wt") as fh:
            fh.write("-- saved data\nSELECT 1;\n")
        for f in ("calls", "loaded"):
            (tmp_path / f).unlink(missing_ok=True)
        s = BM.db_restore_script(st, ["docker"], str(dump), safety, stop, fetched)
        assert subprocess.run(["bash", "-n"], input=s, capture_output=True, text=True).stderr == ""
        r = subprocess.run(["bash", "-c", s], env=env, capture_output=True, text=True, timeout=60)
        calls = (tmp_path / "calls").read_text()
        assert r.returncode == 0, r.stdout + r.stderr
        assert "saved data" in (tmp_path / "loaded").read_text()
        assert dump.exists() != fetched
        assert (calls.count("stop web app x"), calls.count("start web app x")) == ((1, 1) if stop else (0, 0))
        if stop:
            assert calls.rindex("start web") > calls.rindex("exec")
    assert len(list((tmp_path / "du mps").glob("*before-restore*"))) >= 1
    (tmp_path / "calls").unlink()
    dump.write_bytes(b"\x1f\x8b cut off")
    r = subprocess.run(["bash", "-c", BM.db_restore_script(st, ["docker"], str(dump), True, ["web"], False)], env=env,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 1 and not (tmp_path / "calls").exists(), "a damaged dump changes nothing"


def test_back_up_config_now_is_pressed(tmp_path):
    """Microscope CR-1: 💾 Back Up Config Now › Create Backup crashed the app since 2026.12.04.28 (a field the form no longer
    has). The real form, and the real button."""
    import asyncio
    from textual.widgets import Button, Input

    async def go():
        if "plugins_enabled" not in BM.load_state():      # (a first start's 🚀 Guided Setup window would open on top of the form)
            write_state(BM)
        app = BM.BackupManagerApp()
        async with app.run_test(size=(140, 60)) as pilot:
            await pilot.pause(1)
            while len(app.screen_stack) > 1:
                app.pop_screen()
                await pilot.pause(0.2)
            asked = []
            app.require_dep_ids = lambda *a, **k: asked.append(a) or False
            app.cfgbak_entries = BM.collect_config_files(app.state)
            app._cfgbak_create()
            for _ in range(40):
                await pilot.pause(0.25)
                form = next((s for s in app.screen_stack if isinstance(s, BM.FormModal) and s.query("#f-encrypt")), None)
                if form:
                    break
            assert form, app.screen_stack
            await pilot.pause(0.5)
            form.query_one("#f-pw1", Input).value = form.query_one("#f-pw2", Input).value = "long enough 1"
            form.query_one("#form-ok", Button).press()
            await pilot.pause(1.5)
            assert app.is_running and form not in app.screen_stack, "the form went through"
    asyncio.run(go())


def test_config_backup_without_passwords_holds_none(tmp_path):
    """Microscope CR-2, CR-3: an empty passphrase file made an "encrypted" backup readable; a backup without passwords still held a
    set-aside plan's keys, logins in scripts, fstab's passwords and unreadable copies of the settings."""
    st = {"set_aside": [{"list": "backrest_jobs", "why": "x", "job": {"name": "p", "uri": "rest:https://me:SEKRIT1@h/", "env": {
        "AWS_SECRET_ACCESS_KEY": "SEKRIT2"}}}, {"list": "restic_jobs", "job": {"repo": "rest:https://a:SEKRIT3@h/r"}}]}
    out = BM.state_without_secrets(BM.json.dumps(st).encode())
    assert b"SEKRIT" not in out and b"rest:https" in out
    for broken in (b'{"a": "SEKRIT"', b"[]", b"null"):
        with pytest.raises(ValueError):
            BM.state_without_secrets(broken)
    sh = BM.text_without_secrets('RESTIC_REPOSITORY="rest:https://me:SEKRIT@h:8000/x"\nécho\n//nas/x /mnt cifs user=me,password=SEKRIT,uid=1 0 0\n'
                                 "pass=1\npass=SEKRIT\n".encode())      # (a counter stays, a password typed into a step doesn't)
    assert b"SEKRIT" not in sh and b"user=me,password=,uid=1" in sh and b"pass=1\npass=\n" in sh and "écho".encode() in sh
    assert BM.text_without_secrets(b"\xff\x00bin") == b"\xff\x00bin"
    job = {"name": "nightly", "encrypt": True, "cats": ["app"], "dests": [{"source": BM.LOCAL_SOURCE, "folder": str(tmp_path)}]}
    BM.save_cfgbak_passphrase(job, "right one")
    assert BM.cfgbak_pass_file(job).read_text() == "right one" and BM.cfgbak_pass_file(job).stat().st_mode & 0o77 == 0
    BM.cfgbak_pass_file(job).write_text("")
    fn = next(getattr(BM, n) for n in ("run_cfgbak_job", "run_config_backup_job", "cfgbak_run") if hasattr(BM, n))
    try:
        fn(job["name"]) if fn.__code__.co_argcount == 1 else fn({"cfgbak_jobs": [job]}, job["name"])
    except (SystemExit, TypeError, KeyError, StopIteration):
        pass
    assert not list(tmp_path.glob("backupmanager-config-*")), "no archive without the encryption you asked for"


def test_vm_steps_never_guess(tmp_path):
    """Microscope VM-1, VM-2, VM-3, VM-5: no answer from libvirt was taken for "off"; a machine left on a backup snapshot had only
    its old disk saved; a failed undo was a line in a log."""
    b = tmp_path / "bin"
    b.mkdir()
    (b / "virsh").write_text('#!/bin/bash\ncase "$*" in *domstate*) [[ "$ST" == FAIL ]] && { echo "error: failed to connect" >&2; exit 1; }; echo "$ST" ;;\n'
                             '*domblklist*) [[ "$ST" == NOLIST ]] && exit 1; printf "Type Device Target Source\\n---\\nfile disk vda %s\\n" "$DISK" ;; esac\nexit 0\n')
    (b / "virsh").chmod(0o755)
    step = "\n".join(BM.vm_step_bash({"vm": "My VM", "mode": "pause"}))
    run = lambda st, disk: subprocess.run(["bash", "-c", f'FAIL=0; RESUME={tmp_path}/r; {step}\necho "FAIL=$FAIL"'],  # noqa: E731
                                          env={**os.environ, "PATH": f"{b}:{os.environ['PATH']}", "ST": st, "DISK": disk},
                                          capture_output=True, text=True, timeout=30).stdout
    assert "FAIL=0" in run("shut off", "/v/a.qcow2") and "already still" in run("shut off", "/v/a.qcow2")
    assert "FAIL=1" in run("FAIL", "/v/a.qcow2") and "FAIL=1" in run("in shutdown", "/v/a.qcow2")
    assert "FAIL=1" in run("shut off", "/v/a.bm-backup") and "FAIL=0" in run("running", "/v/a.qcow2")
    r = subprocess.run(["bash", "-c", BM.VM_COMMIT_SH, "x", "qemu:///system", "My VM"], env={
        **os.environ, "PATH": f"{b}:{os.environ['PATH']}", "ST": "NOLIST", "DISK": "x"}, capture_output=True, text=True, timeout=30)
    assert r.returncode == 1
    f = tmp_path / "x.resume"
    f.write_text("start /bin/false web\n-c bash echo oops; exit 3\n")      # (no answer from its docker)
    r = subprocess.run(["bash", "-c", BM.RESUME_BASH + f'BM_RESUME_WAIT=0; notify_discord() {{ echo "ALERT $1 | $3" >> {tmp_path}/said; }}\nbm_resume_containers {f}'],
                       capture_output=True, text=True, timeout=30)
    said = (tmp_path / "said").read_text()
    assert "web is still down" in said and "oops" in said and f.read_text() == "start /bin/false web\n"      # (the next run tries again)
    assert BM.vm_status({"restic_jobs": [{"name": "j", "source": "/v", "repo": "/r", "pre_steps": [{"type": "vm", "vm": "w"}]}]},
                        {"name": "w", "disks": []})[0] == "⚠️"
    s = BM.vm_restore_script("My VM", ["/v/a b.qcow2"], "/v/x.xml", "/tmp/r")
    assert subprocess.run(["bash", "-n"], input=s, text=True, capture_output=True).stderr == "" and "managedsave-remove" in s


def test_restore_kit_on_a_full_disk(tmp_path):
    """Microscope CR-9: on a full disk the kit overwrote your own file after its copy had failed, and said all was well."""
    kit = BM.RESTORE_KIT_SH
    fn = kit[kit.index("put_back() {"):kit.index("while [ -z \"${SKIP_FILES:-}\" ]")]
    fn = "STAMP=S; DRY=0; SUDO=; KEPT=0; run() { \"$@\"; }; asroot() { \"$@\"; }; say() { echo \"$@\"; }\n" + fn
    new, mine = tmp_path / "new", tmp_path / "mine"
    new.write_text("N" * 50_000)
    mine.write_text("my own file " * 3000)
    was = mine.read_text()
    r = subprocess.run(["bash", "-c", f"{fn}\nulimit -f 20; trap '' XFSZ; put_back '' {new} {mine} 600; echo rc=$?"], capture_output=True, text=True)
    assert r.stdout.strip().endswith("rc=1") and mine.read_text() == was and sorted(p.name for p in tmp_path.iterdir()) == ["mine", "new"], r
    link = tmp_path / "link"
    link.symlink_to(mine)
    r = subprocess.run(["bash", "-c", f"{fn}\nput_back '' {new} {link} 600; echo rc=$?"], capture_output=True, text=True)
    assert "rc=0" in r.stdout and link.is_symlink() and mine.read_text() == new.read_text()
    assert (tmp_path / "link.before-restore-S").read_text() == was


def _pre_hook(tmp_path, steps, env=None, name="h"):
    h = tmp_path / f"{name}.pre.sh"
    h.write_text(BM.pre_hook_script(steps, "docker"))
    return subprocess.run(["bash", str(h)], env={**os.environ, **(env or {})}, capture_output=True, text=True, timeout=60)


def test_dumps_are_never_empty_old_or_pushed_out(tmp_path):
    """Microscope DS-4, DS-6, DS-7, DS-16: a SQLite file that was gone was dumped empty, "ok", and the good dumps went; Redis
    refusing to save counted as saved; with dumps dated in the future each new one was deleted at once."""
    import gzip
    import sqlite3
    out = tmp_path / "dumps"
    db = tmp_path / "a b%20?.db"
    c = sqlite3.connect(db)
    c.execute("pragma journal_mode=wal")
    c.execute("create table t(x)")
    c.execute("insert into t values('kept')")
    c.commit()
    step = [{"type": "sqlite", "path": str(db), "folder": str(out), "keep": 2}]
    r = _pre_hook(tmp_path, step)
    dumps = lambda: sorted(p.name for p in out.glob("*.sqlite.gz"))  # noqa: E731
    assert r.returncode == 0 and len(dumps()) == 1, r.stdout + r.stderr
    good = gzip.decompress((out / dumps()[0]).read_bytes())
    assert b"kept" in good and (out / dumps()[0]).stat().st_mode & 0o77 == 0
    c.close()
    pre = dumps()[0].rsplit("-", 3)[0]
    for d in ("2098-01-01_000000", "2098-01-02_000000"):
        (out / f"{pre}-{d}.sqlite.gz").write_bytes(b"from a wrong clock")
    import time
    time.sleep(1.1)
    _pre_hook(tmp_path, step)
    assert len([n for n in dumps() if "2098" not in n]) == 2, "today's stay"
    db.rename(tmp_path / "moved")
    for x in tmp_path.glob("a b*"):
        x.unlink()
    before = dumps()
    r = _pre_hook(tmp_path, step)
    assert r.returncode != 0 and "FAILED" in r.stdout and dumps() == before and not db.exists()
    b = tmp_path / "bin"
    b.mkdir()
    (b / "docker").write_text('#!/bin/bash\ncase "$1" in exec) echo "$SAYS" ;; cp) echo old > "${@: -1}" ;; esac\nexit 0\n')
    (b / "docker").chmod(0o755)
    red = [{"type": "redis", "container": "r", "folder": str(out), "keep": 2}]
    env = {"PATH": f"{b}:{os.environ['PATH']}"}
    assert _pre_hook(tmp_path, red, {**env, "SAYS": "NOAUTH Authentication required."}).returncode != 0 and not list(out.glob("*.rdb.gz"))
    assert _pre_hook(tmp_path, red, {**env, "SAYS": "OK"}).returncode == 0 and len(list(out.glob("*.rdb.gz"))) == 1


def test_a_stopped_container_is_known_before_it_stops(tmp_path):
    """Microscope DS-3, DS-5: the note "start it again" was written after the stop: ended meanwhile, the app stayed down for
    good. And a Docker that doesn't answer isn't "not running"."""
    b = tmp_path / "bin"
    b.mkdir()
    (b / "docker").write_text('#!/bin/bash\n[[ "$DOWN" == 1 ]] && { echo "Cannot connect to the Docker daemon" >&2; exit 1; }\n'
                              '[[ "$1" == inspect ]] && { echo "true false"; exit 0; }\n'
                              f'[[ "$1" == stop ]] && {{ cp "{tmp_path}/h.resume" "{tmp_path}/seen" 2>/dev/null; exit 0; }}\nexit 0\n')
    (b / "docker").chmod(0o755)
    env = {"PATH": f"{b}:{os.environ['PATH']}"}
    step = [{"type": "quiesce", "mode": "stop", "containers": ["web"]}]
    assert _pre_hook(tmp_path, step, env).returncode == 0 and "start docker web" in (tmp_path / "seen").read_text()
    r = _pre_hook(tmp_path, step, {**env, "DOWN": "1"})
    assert r.returncode != 0 and "couldn't ask docker about web" in r.stdout


def test_kopia_check_reads_the_repository_not_its_cache(home, monkeypatch):
    """Microscope DS-2: Kopia's check and drill read this computer's cache: with every file in the repository damaged they
    still said all was well."""
    if not shutil.which("kopia"):
        pytest.skip("kopia isn't installed")
    tmp_path, src, pw = home
    repo = tmp_path / "krepo"
    repo.mkdir()
    job = {**_job(tmp_path, src, pw, repo=str(repo), engine="kopia"), "name": "kfresh", "check": {"percent": 100}}
    st = {"restic_jobs": [], "backup_jobs": [job], "backrest_jobs": [], "syncs": [], "notify": {}}
    BM.generate_engine_backup_files(job, st)
    _run(BM.backup_script_path("kopia", "kfresh"))
    chk = tmp_path / "chk.sh"
    chk.write_text(BM.check_script("kopia", job, st))
    # (its own leftovers only: other tests and runs use the same temp folder)
    mine = {**os.environ, "TMPDIR": str(tmp_path / "t")}
    (tmp_path / "t").mkdir()
    go = lambda: subprocess.run(["bash", str(chk)], env=mine, capture_output=True, text=True, timeout=200)  # noqa: E731
    r = go()
    assert r.returncode == 0, r.stdout[-1500:]
    n = 0
    for f in repo.rglob("*"):
        if f.is_file() and f.relative_to(repo).parts[0].startswith("p"):
            f.chmod(0o644)
            f.write_bytes(os.urandom(f.stat().st_size))
            n += 1
    assert n
    r = go()
    assert r.returncode == 1 and "PROBLEMS" in r.stdout, r.stdout[-1500:]
    assert not list((tmp_path / "t").glob("bm-*"))


def test_discord_that_refuses_isnt_delivered(tmp_path, monkeypatch):
    """Microscope AL-2, AL-6, AL-10, AL-7: a deleted webhook counted as "delivered"; one broken service made the good ones forget
    "once"; an unreadable file called "holiday!!!.jpg" made a good run a failed one; a sync that never worked wasn't overdue."""
    b = tmp_path / "bin"
    b.mkdir()
    (b / "curl").write_text('#!/bin/bash\nprintf "%s" "$ANSWER"\nexit 0\n')
    (b / "curl").chmod(0o755)
    (tmp_path / "backupmanager").mkdir()
    for code, rc in (("204", 0), ("404", 1), ("000", 1), ("500", 1)):
        r = subprocess.run(["bash", "-c", BM.BM_TAG_FN + "\nDISCORD_WEBHOOK=https://x/SECRET; bm_discord_post '{}'; echo rc=$?"], env={
            **os.environ, "PATH": f"{b}:{os.environ['PATH']}", "ANSWER": code, "XDG_CONFIG_HOME": str(tmp_path)}, capture_output=True, text=True)
        assert r.stdout.strip() == f"rc={rc}", (code, r)
    log = (tmp_path / "backupmanager" / "alert-errors.log").read_text()
    assert "HTTP 404 (the webhook was deleted?)" in log and "SECRET" not in log and log.count("\n") == 3
    tries = []

    def send(st, title, text, only=None, report=None, **k):
        tries.append(only)
        report["sent"] = 1 if only is None else 0
        return ["gotify: HTTP 503"]
    main = {**vars(BM), "send_notifications": send}      # (bm-alert.py's own part: it isn't in the app's namespace)
    exec(BM.ALERT_MAIN[:BM.ALERT_MAIN.index("if __name__")] if "if __name__" in BM.ALERT_MAIN else BM.ALERT_MAIN, main)
    monkeypatch.setenv("BM_RETRY_WAIT", "0")
    monkeypatch.setenv("BM_NOTIFY_STRICT", "2")
    assert main["alert_main"](["send", "t", "15158332", "x"]) == 0 and len(tries) == 4
    ok = "Tue: Completed Restic backup 'x' with warnings: fine\n"
    assert BM.backup_log_verdict("error: open /h/holiday!!!.jpg: permission denied\n  /h/backup failed.txt\n" + ok) is True
    assert BM.backup_log_verdict(ok + "Tue: Restic backup 'x' finished with errors: y\n") is False
    assert BM.backup_log_verdict("!!! it broke\n") is False
    j = {"id": "nv", "label": "nv", "source": "/a", "dest": "/b", "mode": "oneway", "trigger": "cron-user", "schedule": "0 3 * * *",
         "script_path": str(tmp_path / "gone.sh")}
    d = BM.sync_run_dirs(j)["status"]
    d.mkdir(parents=True, exist_ok=True)
    (d / "nv.last").write_text(f"{int(BM.time.time())}|skipped|0|")
    assert "no good run known" in BM.sync_overdue({"syncs": [j]})[0]
    assert "cb (config backup)" in BM.sync_overdue({"cfgbak_jobs": [{"name": "cb", "schedule": "daily"}]})[0]


def test_os_alerts_wait_until_somebody_heard(tmp_path, monkeypatch):
    """Microscope AL-3, AL-21: what it found while the internet was away was marked as said, and never came again."""
    b = tmp_path / "bin"
    b.mkdir()
    (b / "df").write_text('#!/bin/bash\necho "Use% Mounted on"; echo " 97% /mnt/my share"\n')
    (b / "curl").write_text(f'#!/bin/bash\n[[ -e {tmp_path}/online ]] || exit 6\necho sent >> {tmp_path}/sent\nexit 0\n')
    for f in b.iterdir():
        f.chmod(0o755)
    t = next(v for k, v in vars(BM).items() if isinstance(v, str) and "@@UNITS@@" in v)
    import re
    s = re.sub(r"@@UNITS@@|@@ZFS@@|@@JOURNAL@@", "0", t).replace("@@DISK@@", "90").replace("@@EXTRAS@@@@ALERT@@", "BM_AR=5")
    s = re.sub(r"(?m)^STATE_DIR=.*$", f'STATE_DIR="{tmp_path}/st"', s, count=1)      # (the setting; the copy it works on is another)
    s = re.sub(r"(?m)^WEBHOOK=.*$", "WEBHOOK=https://x/y", s)
    s = re.sub(r"@@[A-Z_]+@@", "", s)
    go = lambda: subprocess.run(["bash", "-c", "bm_tag() { printf '%s' \"$1\"; }\n" + s], env={  # noqa: E731
        **os.environ, "PATH": f"{b}:{os.environ['PATH']}"}, capture_output=True, text=True, timeout=30)
    sent = lambda: (tmp_path / "sent").read_text().count("sent") if (tmp_path / "sent").exists() else 0  # noqa: E731
    r = go()
    assert sent() == 0 and "Nobody could be told" in r.stdout, r
    (tmp_path / "online").touch()
    go()
    assert sent() == 1
    go()
    assert sent() == 1, "once a day for a disk"
    assert not list((tmp_path / "st").glob(".new-*"))


def test_notifications_advanced_button():
    """The owner's three choices are behind ⚙️ Advanced… in Notifications › Configure: opened, changed, kept with the form,
    and saved with it — also where the scripts read it."""
    import asyncio
    from textual.widgets import Button, Select

    async def go():
        app = BM.BackupManagerApp()
        async with app.run_test(size=(140, 60)) as pilot:
            async def form_with(wid):
                for _ in range(40):
                    f = next((s for s in app.screen_stack[::-1] if isinstance(s, BM.FormModal) and s.query(wid)), None)
                    if f:
                        await pilot.pause(0.4)
                        return f
                    await pilot.pause(0.25)
                raise AssertionError((wid, app.screen_stack))
            await pilot.pause(1)
            while len(app.screen_stack) > 1:
                app.pop_screen()
                await pilot.pause(0.2)
            app._notify_config()
            form = await form_with("#f-stale_days")
            [b for b in form.query(Button) if "Advanced" in str(b.label)][0].press()
            adv = await form_with("#f-warn_repeat")
            assert adv.query_one("#f-warn_repeat", Select).value == "daily" and adv.query_one("#f-off_overdue", Select).value == "yes"
            adv.query_one("#f-warn_repeat", Select).value = "once"
            adv.query_one("#f-off_overdue", Select).value = "no"
            await pilot.pause(0.3)
            adv.query_one("#form-ok", Button).press()
            await pilot.pause(0.6)
            assert "warn_repeat" not in (app.state.get("notify") or {})
            form.query_one("#form-ok", Button).press()
            await pilot.pause(1.5)
            n = app.state["notify"]
            assert n["warn_repeat"] == "once" and n["off_overdue"] is False and n["space_repeat"] == "worse"
            assert BM.WARN_REPEAT_FILE.read_text().strip() == "once"
    try:
        asyncio.run(go())
    finally:
        BM.WARN_REPEAT_FILE.unlink(missing_ok=True)


def test_skipped_folders_menu(tmp_path, monkeypatch):
    """📂 Skipped folders on a job: both ways out of it, pressed through the app's own menus."""
    import asyncio
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    (a / "f").write_text("x")
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *x, **k: (True, ""))

    async def go():
        app = BM.BackupManagerApp()
        async with app.run_test(size=(140, 60)) as pilot:
            await pilot.pause(1)
            while len(app.screen_stack) > 1:
                app.pop_screen()
                await pilot.pause(0.2)
            job = {"name": "menuj", "source": str(a), "sources": [str(a), str(b)], "repo": str(tmp_path / "r"), "schedule": "daily",
                   "password_file": str(tmp_path / "pw")}
            app.state["restic_jobs"] = [job]
            app.state["settings_format"] = BM.SETTINGS_FORMAT      # (or the start's own question is said yes to below, on a slow day)
            f = BM._skipped_file("restic", job)
            f.parent.mkdir(parents=True, exist_ok=True)
            menus, said = [], []
            monkeypatch.setattr(app, "_menu_fns", lambda title, items, **k: menus.append((title, dict(items))))
            monkeypatch.setattr(app, "_confirm", lambda title, body, label, yes, *x, **k: yes())
            monkeypatch.setattr(app, "_result", lambda title, ok, text: said.append((ok, text)))
            f.write_text(f"{b}\n")
            app._skipped_folders_menu("restic", job)
            items = menus[-1][1]
            [fn for label, fn in items.items() if "meant to be empty" in label][0]()
            assert said[-1][0] and BM.skipped_folders("restic", job) == [] and job["sources"] == [str(a), str(b)]
            f.write_text(f"{b}\n")
            app._skipped_folders_menu("restic", job)
            [fn for label, fn in menus[-1][1].items() if "Take it out" in label][0]()
            assert said[-1][0], said
            assert job["sources"] == [str(a)] and job["source"] == str(a) and BM.skipped_folders("restic", job) == []
            assert str(b) not in BM.backup_script_path("restic", "menuj").read_text()
            f.write_text(f"{a}\n")
            app._skipped_folders_menu("restic", job)
            [fn for label, fn in menus[-1][1].items() if "Take it out" in label][0]()
            assert not said[-1][0] and job["sources"] == [str(a)], "never its only folder"
            BM.remove_restic_job_files("menuj", job)
    asyncio.run(go())


def test_kopia_restores_only_the_missing_files(home):
    """Microscope DS-10: "Never replace — only restore missing files" stopped at the first file that was there."""
    if not shutil.which("kopia"):
        pytest.skip("kopia isn't installed")
    import json
    tmp_path, src, pw = home
    for i in range(300):
        (src / f"n{i:03}").write_text(f"{i}")
    repo = tmp_path / "krepo"
    repo.mkdir()
    job = {**_job(tmp_path, src, pw, repo=str(repo), engine="kopia"), "name": "kmiss"}
    BM.generate_engine_backup_files(job, {"restic_jobs": [], "backup_jobs": [job], "backrest_jobs": [], "syncs": []})
    _run(BM.backup_script_path("kopia", "kmiss"))
    env = {**os.environ, "KOPIA_CONFIG_PATH": str(BM.kopia_config_path(job, str(repo))), "KOPIA_PASSWORD": pw.read_text().strip()}
    s = json.loads(subprocess.run(["kopia", "snapshot", "list", "--json"], env=env, capture_output=True, text=True).stdout)[0]
    for i in range(0, 300, 2):
        (src / f"n{i:03}").unlink()
    (src / "n001").write_text("changed since")
    ctx = {"kind": "kopia", "envd": {k: env[k] for k in ("KOPIA_CONFIG_PATH", "KOPIA_PASSWORD")}}
    cmd, e = BM.snap_restore_cmd(ctx, {"id": s["id"], "root": s["rootEntry"]["obj"], "paths": [str(src)]}, None, str(src), True, "never")
    r = subprocess.run(cmd, env=e, capture_output=True, text=True, timeout=120)
    assert all((src / f"n{i:03}").exists() for i in range(300)) and (src / "n001").read_text() == "changed since", r.stdout[-600:]
    assert r.returncode == 0, r.stdout[-600:]


def _isolated(tmp_path, script: str) -> subprocess.CompletedProcess:
    """Run bash as "root" in a private network, with its own /etc/ufw, /run and /var/lib: the real firewall tools, and nothing
    of this computer's."""
    uf, share = tmp_path / "etc-ufw", Path("/usr/share/ufw")
    if not (shutil.which("unshare") and shutil.which("iptables") and shutil.which("ufw") and (share / "iptables").is_dir()):
        pytest.skip("needs unshare, iptables and ufw")
    shutil.copytree("/etc/ufw", uf, ignore=lambda d, names: [n for n in names if n.endswith((".rules", ".init")) or n == "ufw.conf"])
    for f in [*(share / "iptables").glob("*.rules"), *share.glob("*.init")]:
        shutil.copy(f, uf / f.name)
    (uf / "ufw.conf").write_text("ENABLED=no\nLOGLEVEL=off\n")
    w = tmp_path / "w"
    w.mkdir()
    (w / "go.sh").write_text(script)
    head = (f'mount --make-rprivate / && mount --bind {uf} /etc/ufw && mount -t tmpfs t /run && mount -t tmpfs t /var/lib && '
            f'ip link set lo up && cd {w} && exec bash go.sh')
    r = subprocess.run(["unshare", "-rnm", "bash", "-c", head], capture_output=True, text=True, timeout=120)
    if "Operation not permitted" in r.stderr and "unshare" in r.stderr:
        pytest.skip("no private namespaces here")
    return r


def test_firewall_undo_puts_the_rules_back_for_real(tmp_path):
    """Microscope RN-1, RN-2 (critical): the automatic undo of a firewall change made over SSH — the way back when you locked
    yourself out — wrote the old files and loaded nothing, then said "the rules are back". The real ufw and iptables."""
    bk = tmp_path / "bk"
    (bk / "ufw").mkdir(parents=True)
    # (what the app saves before a change, taken here inside: ufw on, SSH let in)
    for f in ("user.rules", "user6.rules", "before.rules", "before6.rules", "after.rules", "after6.rules", "ufw.conf"):
        (bk / "ufw" / f"etc_ufw_{f}").write_text(f"@@{f}@@")
    undo = BM.fw_revert_script(bk, True)
    assert subprocess.run(["bash", "-n"], input=undo, capture_output=True, text=True).stderr == ""
    quiet = "\nbm_outbox() { echo \"NOTE $1\"; }\nlogger() { :; }\nsystemctl() { :; }\n"
    cut = undo.index("cat > /etc/ufw")
    fill = ("python3 - <<'PY'\nimport re\nu = open('undo.sh').read()\n"
            "u = re.sub(r'@@([a-z0-9.]+)@@', lambda m: open('/etc/ufw/' + m.group(1)).read().rstrip(), u)\n"
            "open('undo.sh', 'w').write(u)\nPY")
    sc = ("ufw allow 22/tcp >/dev/null 2>&1; ufw --force enable >/dev/null 2>&1\n"
          "cat > undo.sh <<'UNDO_END'\nset -u; BAD=''" + quiet + undo[cut:] + "UNDO_END\n" + fill + "\n"
          "iptables -S ufw-user-input | grep -c 'dport 22' | sed 's/^/before /'\n"
          "ufw --force delete allow 22/tcp >/dev/null 2>&1; iptables -S ufw-user-input | grep -c 'dport 22' | sed 's/^/locked /'\n"
          "bash undo.sh timeout | grep NOTE; iptables -S ufw-user-input | grep -c 'dport 22' | sed 's/^/after /'\n")
    r = _isolated(tmp_path, sc)
    out = r.stdout.split("\n")
    assert "before 1" in out and "locked 0" in out and "after 1" in out, (r.stdout[-1500:], r.stderr[-800:])
    assert any("change undone" in x for x in out)
    # iptables with no rules before: nothing saved is "everything open", not "nothing to do"
    shutil.rmtree(tmp_path / "etc-ufw")
    shutil.rmtree(tmp_path / "w")
    ipt = tmp_path / "ipt"
    ipt.mkdir()
    (ipt / "iptables.rules").write_text("")
    undo = BM.fw_revert_script(ipt, False)
    sc = "iptables -I INPUT -p tcp --dport 22 -j DROP\ncat > undo.sh <<'UNDO_END'\nset -u; BAD=''" + quiet + \
        undo[undo.index("iptables-restore"):] + "UNDO_END\nbash undo.sh boot | grep NOTE; iptables -S INPUT\n"
    r = _isolated(tmp_path, sc)
    assert "DROP" not in r.stdout and "-P INPUT ACCEPT" in r.stdout and "change undone" in r.stdout, (r.stdout, r.stderr[-500:])
    bad = undo.replace("COMMIT", "NOT A RULE")
    shutil.rmtree(tmp_path / "etc-ufw")
    shutil.rmtree(tmp_path / "w")
    r = _isolated(tmp_path, "cat > undo.sh <<'UNDO_END'\nset -u; BAD=''" + quiet + bad[bad.index("iptables-restore"):] +
                  "UNDO_END\nbash undo.sh | grep NOTE\n")
    assert "NOT fully undone" in r.stdout, "never 'back' when it isn't"


def test_wireguard_import_routing_and_deploy(tmp_path):
    """Microscope RN-3 to RN-6: Import showed the private key as its error; "only these users" never came up; a deploy sent the
    host's own network into the tunnel, and replaced a config the host had."""
    priv = "cGhhbnRvbWtleWZvcnRlc3RzMTIzNDU2Nzg5MDEyMzQ="
    conf, why = BM.parse_wg_conf(f"[Interface]\nPrivateKey = {priv}\nAddress = 10.0.0.2/32\n[Peer]\nPublicKey = x\nAllowedIPs = 10.0.0.0/24\n")
    assert conf and why == priv, "the second value is the key: never an error text"
    src = Path(BM.__file__).read_text()
    ui = (Path(__file__).resolve().parents[1] / "modules" / "wireguard.py").read_text()
    assert "conf, err = parse_wg_conf" not in src + ui
    me = __import__("getpass").getuser()
    up, _down = BM.wg_policy_rules({"name": "wgt", "routing": {"mode": "full", "users": [me], "killswitch": True}, "peers": [
        {"allowed_ips": "0.0.0.0/0"}], "address": "10.0.0.2/32"}) if hasattr(BM, "wg_policy_rules") else ([], [])
    for ln in up:
        if "rule del" in ln:
            assert "rule del priority" in ln and "|| true;" in ln, ln
    home = tmp_path / "h"
    (home).mkdir()
    b = tmp_path / "b"
    b.mkdir()
    (b / "ip").write_text('#!/bin/bash\necho "192.168.1.0/24 dev eth0 proto kernel scope link src 192.168.1.50 metric 100"\n')
    (b / "sudo").write_text('#!/bin/bash\nwhile [[ "$1" == -* ]]; do shift; done\nexec "$@"\n')
    for n in ("systemctl", "wg", "wg-quick"):
        (b / n).write_text("#!/bin/bash\nexit 0\n")
    for f in b.iterdir():
        f.chmod(0o755)
    etc = tmp_path / "etc"
    etc.mkdir()
    sh = BM.WG_REMOTE_INSTALL.replace("/etc/wireguard", str(etc))
    put = lambda: (home / ".bm-wg-wg0.conf").write_text("[Interface]\n# made by backupmanager\n[Peer]\nAllowedIPs = 10.8.0.0/24, 192.168.1.0/24\n")  # noqa: E731
    go = lambda: subprocess.run(["sh", "-c", sh, "x", "wg0", "0", "0", "KEY"], env={**os.environ, "HOME": str(home),  # noqa: E731
                                "PATH": f"{b}:{os.environ['PATH']}"}, capture_output=True, text=True, timeout=30)
    put()
    r = go()
    assert r.returncode == 0 and "BM_WG_OK" in r.stdout, r
    got = (etc / "wg0.conf").read_text()
    assert "AllowedIPs = 10.8.0.0/24\n" in got and "192.168.1.0/24" in r.stdout
    (etc / "wg0.conf").write_text("[Interface]\nPrivateKey = hand-made\n")
    put()
    r = go()
    assert r.returncode == 7 and "hand-made" in (etc / "wg0.conf").read_text() and not (home / ".bm-wg-wg0.conf").exists()


def test_rest_server_never_takes_a_folder_in_use(tmp_path):
    """Microscope RN-8: setting up a rest-server took over the folder typed, whatever was in it."""
    t = BM.rest_server_setup_sh("pc", "/srv/x", 8000, True)
    assert subprocess.run(["bash", "-n"], input=t, capture_output=True, text=True).stderr == ""
    part = t[t.index('if [ -d "$DATA" ] && [ ! -f'):t.index("id restic-rest")]
    for name, files, want in (("photos", ["a.jpg"], "photos/restic-rest-server"), ("new", [], "new"), ("ours", [".htpasswd", "pc"], "ours")):
        d = tmp_path / name
        d.mkdir()
        for f in files:
            (d / f).write_text("x")
        r = subprocess.run(["bash", "-c", f'DATA="{d}"\n{part}\necho "=$DATA"'], capture_output=True, text=True)
        assert r.stdout.strip().endswith(f"={tmp_path}/{want}"), r


def test_fstab_parse_errors_and_spaces(tmp_path, monkeypatch):
    """Microscope DSH-2: `defaults, nofail` was saved as "checked" and lost its nofail; a line findmnt can't read was never seen."""
    e = {"spec": "UUID=abcd", "file": "/mnt/a b", "type": "ext4", "options": "defaults, nofail ,uid=1000", "dump": "0", "pass": "0"}
    f = BM.fstab_line(e).split("\t")
    assert len(f) == 6 and f[3] == "defaults,nofail,uid=1000" and f[1] == "/mnt/a\\040b"
    assert BM.fstab_options("credentials=/etc/a\\040b,ro") == "credentials=/etc/a\\040b,ro"
    if not shutil.which("findmnt"):
        pytest.skip("needs findmnt")
    good = "tmpfs\t/tmp\ttmpfs\tdefaults\t0\t0\n"
    bad = "tmpfs /mnt/x ext4 defaults, nofail 0 0\n"
    assert BM.fstab_verify(good + bad, good)[0] is False, "a new line nobody can read"
    assert BM.fstab_verify("# one more line\n" + good + bad, good + bad)[0] is True, "one that was there already doesn't block an edit"


def test_every_n_days_is_written_out():
    """Microscope GR-8, GR-9: "every 22 days" had no next run after February 2027 in New York; "every 30" ran twice in a row."""
    assert BM.oncal_days_out("*-*-01/22 02:00:00") == "*-*-01,23 02:00:00"
    assert BM.oncal_days_out("Mon *-1/3-* 02:00:00") == "Mon *-1/3-* 02:00:00", "months are left alone"
    assert BM.cron_to_oncalendar("0 2 */22 * *") == "*-*-01,23 2:0:00".replace("2:0:", BM.cron_to_oncalendar("0 2 * * *").split()[-1][:-2]) \
        or ",23 " in BM.cron_to_oncalendar("0 2 */22 * *")
    for n in (2, 7, 13, 22, 27, 28, 30, 31):
        cal, _note = BM.backrest_schedule({"schedule": {"maxFrequencyDays": n}})
        assert "/" not in cal and BM.schedule_hours(cal), (n, cal)
        assert (cal == "monthly") == (n >= 28)
        if shutil.which("systemd-analyze"):
            r = subprocess.run(["systemd-analyze", "calendar", "--iterations=60", cal], capture_output=True, text=True,
                               env={**os.environ, "TZ": "America/New_York"})
            assert r.returncode == 0 and r.stdout.count("Iteration") + 1 >= 60, (n, cal, r.stderr[-200:])


def test_rehearsal_gives_each_app_its_own_dump():
    """Microscope GR-2, GR-3: every stack whose database is called "db" got every other app's dump too."""
    ns: dict = {"__name__": "dr"}
    code = next(v for k, v in vars(BM).items() if isinstance(v, str) and "def match_service(" in v and "def run_immich(" in v)
    exec(compile(code.split("# ---------------------------------------------------------------- run\n")[0], "dr", "exec"), ns)
    cfg = {"name": "nextcloud", "services": {"db": {"image": "mariadb"}, "app": {"container_name": "cloud"}}}
    m = ns["match_service"]
    assert m(cfg, "nextcloud-db-1") == "db" and m(cfg, "nextcloud_db_1") == "db" and m(cfg, "cloud") == "app"
    assert m(cfg, "paperless-db-1") is None and m(cfg, "my-nextcloud-db-1") is None


def test_rehearsal_report_is_honest(tmp_path):
    """Microscope GR-4: "✅ Everything came back" after a restore that failed, or one that was never done."""
    plan = {"name": "x", "sources": [{"label": "docs", "time": ""}], "items": [{"src": 0, "action": "restore", "size": 1, "path": "/a"}],
            "syncs": [], "stacks": []}
    rep = {"stacks": [], "isolation": {"ok": True}, "shares": [], "notes": []}

    def run(plan_=plan, rep_=rep, notes=(), images=""):
        (tmp_path / "plan.json").write_text(json.dumps(plan_))
        (tmp_path / "report.json").write_text(json.dumps(rep_))
        (tmp_path / "stage-notes.json").write_text(json.dumps(list(notes)))
        (tmp_path / "images.txt").write_text(images)
        return BM.dr_report_text(tmp_path)
    text, ok = run()
    assert ok and "Everything came back" in text
    assert run(notes=["⚠️ docs: kopia couldn't restore /a"])[1] is False
    assert run(images="host a\nmissing b\n")[1] is False
    assert run(rep_={**rep, "notes": ["couldn't put /a in place: x"]})[1] is False
    sc = {**plan, "items": [{"src": 0, "action": "scratch", "size": 1, "path": "/a"}]}
    assert run(plan_=sc)[1] is False, "never restored in the VM"
    assert run(plan_=sc, rep_={**rep, "scratch": {"0": {"ok": True, "password_ok": True}}})[1] is True


def test_clonezilla_waits_for_the_upload(tmp_path):
    """Microscope DSH-1: the remote was unmounted before rclone had uploaded the image, and "✅" was said."""
    if not (shutil.which("rclone") and shutil.which("unshare") and shutil.which("fusermount3")):
        pytest.skip("needs rclone and fuse")
    (tmp_path / "bin").mkdir()
    s = tmp_path / "bin" / "sudo"
    s.write_text('#!/bin/bash\n[ "$1" = -v ] && exit 0\n[ "$1" = -n ] && shift\nexec "$@"\n')
    s.chmod(0o755)
    for d in ("dst", "mnt", "rcd"):
        (tmp_path / d).mkdir()
    (tmp_path / "conf").write_text("[a]\ntype = local\n")
    wait = BM.CLONEZILLA_UPLOAD_BASH.replace("/home/partimag", str(tmp_path / "mnt"))
    assert subprocess.run(["bash", "-n"], input=wait, capture_output=True, text=True).stderr == ""
    sc = (f'cd {tmp_path}; CONF={tmp_path}/conf; CACHE={tmp_path}/cache; RC_DIR={tmp_path}/rcd\n'
          'cp conf rcd/before; cp conf rcd/rclone.conf; echo "# refreshed" >> rcd/rclone.conf\n'
          'rclone mount dst mnt --config conf --cache-dir "$CACHE" --vfs-cache-mode writes --bwlimit 2M --daemon || exit 9\n'
          'for i in 1 2 3; do head -c 2M /dev/urandom > mnt/f$i; done\n' + wait + '\numount mnt; exit 0\n')
    r = subprocess.run(["unshare", "-rm", "bash", "-c", sc], capture_output=True, text=True, timeout=120,
                       env={**os.environ, "PATH": f"{tmp_path}/bin:{os.environ['PATH']}"})
    if r.returncode == 9 or "unshare" in r.stderr:
        pytest.skip("no private mounts here: " + r.stderr[-200:])
    assert r.returncode == 0 and "Everything is uploaded" in r.stdout, (r.stdout[-600:], r.stderr[-400:])
    assert sorted(f.stat().st_size for f in (tmp_path / "dst").iterdir()) == [2 << 20] * 3
    assert "# refreshed" in (tmp_path / "conf").read_text(), "a refreshed login comes back to your own settings"


def test_keys_are_never_shared_anonymously(tmp_path, monkeypatch):
    """Microscope DSH-3, DSH-4: ~/.ssh and ~/.config themselves passed the check."""
    monkeypatch.setattr(BM, "HOME", tmp_path)
    (tmp_path / ".ssh").mkdir()
    (tmp_path / ".config" / "rclone").mkdir(parents=True)
    (tmp_path / "Photos").mkdir()
    for bad in (".ssh", ".config", ".config/rclone", "."):
        assert BM.share_exposes_secrets(str(tmp_path / bad)), bad
    assert BM.share_exposes_secrets(str(tmp_path / "Photos")) is None
    assert BM.nfs_clients_wide("192.168.0.0/255.255.0.0") and BM.nfs_clients_wide("*.lan") and not BM.nfs_clients_wide("192.168.1.0/24 pc.local")


def test_erasing_a_disk_finds_its_fstab_line(monkeypatch):
    """Microscope DSH-5: formatting a partition left its fstab line: without nofail the next start stops."""
    rows = [{"path": "/dev/sdx", "parent": "", "uuid": "", "label": "", "stable": "/dev/sdx"},
            {"path": "/dev/sdx1", "parent": "/dev/sdx", "uuid": "AB-CD", "label": "data", "stable": "/dev/sdx1"}]
    text = "UUID=AB-CD /data ext4 defaults 0 2\nLABEL=other /o ext4 defaults 0 2\n" + BM.FSTAB_OFF + "LABEL=data /off ext4 defaults 0 2\n"
    monkeypatch.setattr(BM, "read_fstab", lambda: text)
    for d in rows:
        got = BM.fstab_lines_of(d, rows)
        assert [(e["file"], e["dev"], e["dev_uuid"]) for e in got] == [("/data", "/dev/sdx1", "AB-CD")]


def test_access_check_survives_systemd(tmp_path):
    """Microscope DSH-6: systemd replaces "${PIPESTATUS[0]}" with nothing, so running out of time read as "everything is readable"."""
    assert "${PIPESTATUS" not in BM.ACCESS_SCAN_BASH
    r = subprocess.run(["bash", "-c", 'timeout 0.2 sleep 5 | head -n 3\n[ "$PIPESTATUS" = 124 ] && echo cut'], capture_output=True, text=True)
    assert r.stdout == "cut\n"


def test_wireguard_ssh_cut_off():
    """Microscope RN-14, 16, 17: routing that cut your own SSH off wasn't warned about."""
    t = {"name": "wg0", "address": "10.8.0.2/24", "routing": {"nets": ["192.168.50.0/24"]}}
    cut = BM.wg_ssh_cut_off
    assert cut({"mode": "split", "nets": ["10.0.0.0/8"]}, "10.1.2.3", t), "a listed network your computer is in"
    assert cut({"mode": "split", "nets": ["10.9.0.0/24"]}, "192.168.50.7", t), "the network it came through, left out"
    assert not cut({"mode": "split", "nets": ["192.168.50.0/24"]}, "192.168.50.7", t)
    assert not cut({"mode": "split", "nets": ["10.9.0.0/24"]}, "203.0.113.5", t)
    assert cut({"mode": "full"}, "203.0.113.5", t) and not cut({"mode": "full", "exclude": ["203.0.113.5/32"]}, "203.0.113.5", t)
    assert not cut({"mode": "full"}, "10.8.0.9", t) and not cut({"mode": "full", "users": ["x"]}, "203.0.113.5", t)
    assert BM.wg_sends_all("0.0.0.0/1, 128.0.0.0/1") and BM.wg_sends_all("::/0, 0.0.0.0/0") and not BM.wg_sends_all("10.0.0.0/8")
    me = __import__("getpass").getuser()
    up, _d = BM.wg_user_rules({**t, "routing": {"mode": "full", "users": [me], "killswitch": True, "exclude": ["192.168.1.0/24"]}})
    assert any("throw 192.168.1.0/24" in x for x in up) and any("unreachable default" in x for x in up)
    up, _d = BM.wg_user_rules({**t, "routing": {"mode": "split", "users": [me], "killswitch": True, "nets": ["10.9.0.0/24"]}})
    assert any("unreachable 10.9.0.0/24" in x for x in up) and not any("unreachable default" in x for x in up)


def test_wireguard_failed_change_goes_back(monkeypatch):
    """Microscope RN-15: a routing change that failed left the tunnel down and the broken settings saved."""
    t = {"name": "wgx", "address": "10.8.0.2/24", "routing": {"mode": "split", "nets": ["1.2.3.0/24"]}, "peers": []}
    before = json.loads(json.dumps(t))
    t["routing"] = {"mode": "full"}
    seen = []
    monkeypatch.setattr(BM, "apply_wg_tunnel", lambda x, priv="": (seen.append(x["routing"]["mode"]), (x["routing"]["mode"] == "split", "no"))[1])
    monkeypatch.setattr(BM, "wg_iface_up", lambda n: False)
    ok, _msg = BM.wg_apply_or_restore(t, before)
    assert not ok and seen == ["full", "split"] and t == before


def test_rest_server_second_setup(tmp_path):
    """Microscope RN-20: a second computer's setup switched append-only off for everybody, or moved the server to another folder."""
    unit = tmp_path / "u.service"
    unit.write_text("[Service]\nExecStart=/usr/bin/rest-server --path /srv/a --listen :8000 --private-repos --append-only\n")

    def run(data, ao, loosen=False, port=8000):
        s = BM.rest_server_setup_sh("pc2", data, port, ao, loosen)
        part = s[s.index("UNIT=/etc"):s.index("id restic-rest")].replace("/etc/systemd/system/backupmanager-rest-server.service", str(unit))
        return subprocess.run(["bash", "-euc", f'DATA="{data}"; U=pc2; PORT={port}\n{part}\necho go'], capture_output=True, text=True).stdout
    assert run("/srv/a", True) == "go\n" and run("/srv/a", False, True) == "go\n"
    assert "port 8000" in run("/srv/a", True, port=9000)
    d = tmp_path / "srv"
    d.mkdir()
    (d / ".htpasswd").write_text("pc2:x\n")
    unit.write_text(unit.read_text().replace("/srv/a", str(d)))
    assert "exists already" in run(str(d), True)
    unit.write_text(unit.read_text().replace(str(d), "/srv/a"))
    assert "ppend-only" in run("/srv/a", False) and "/srv/a" in run("/srv/b", True) and "go\n" not in run("/srv/b", True)


def test_fleet_says_what_never_ran():
    """Microscope RN-22: "all good" for a computer whose backup never finished."""
    u = {"scope": "user", "unit": "restic-backup-a.service", "kind": "backup", "end": 0, "active": "inactive", "result": "success", "status": ""}
    d = {"units": [u], "disks": [], "failed": 0, "version": "", "configured": True, "host": "x", "now": time.time(), "up": 5 * 86400}
    s = BM.fleet_summary(d)
    assert s["grade"] == "🟡" and "haven't run" in s["why"]
    assert BM.fleet_summary({**d, "units": [{**u, "end": int(time.time()) - 60}]})["grade"] == "✅"


def test_small_disk_and_share_fixes(monkeypatch, tmp_path):
    """Microscope DSH-10, 12, 13, 15, 19."""
    monkeypatch.setattr(BM.shutil, "which", lambda n, **k: f"/usr/bin/{n}")
    steps = BM.selinux_label_steps("/srv/my.files (a)", "samba_share_t")
    assert "-a" in steps[0][3] and "|| semanage fcontext -m" in steps[0][3] and "my\\.files \\(a\\)" in steps[0][3]
    assert subprocess.run(["sh", "-n", "-c", steps[0][3]]).returncode == 0
    assert BM.mkfs_command("xfs", "/dev/x", "é" * 12)[-2].encode().__len__() <= 12
    assert BM.mkfs_command("vfat", "/dev/x", "a.b*ç")[-2] == "AB" and "-n" not in BM.mkfs_command("vfat", "/dev/x", "***")
    monkeypatch.setattr(BM, "disk_seq", lambda p: "7" if p == "/dev/sdx" else "")
    g = BM.same_disk_guard({"path": "/dev/sdx1", "parent": "/dev/sdx", "stable": "/dev/sdx1", "seq": "7"})
    assert len(g) == 1 and "/sys/class/block/sdx/diskseq" in g[0][2]
    (tmp_path / "media.service").write_text("[Service]\nExecStart=/usr/bin/rclone mount a: /mnt/media\n")
    (tmp_path / "mine.service").write_text("[Service]\nExecStart=/usr/bin/rclone mount b: /mnt/cloud --x\n")
    monkeypatch.setattr(BM, "SYSTEMD_SYSTEM_DIR", tmp_path)
    monkeypatch.setattr(BM, "run_systemctl_system_status", lambda n: "active")
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a: (True, "active"))
    monkeypatch.setattr(BM, "get_fuse_rclone_mounts", lambda: [])
    r = BM.scan_stale_and_conflicting_mounts({"mounts": [{"name": "c", "mount_point": "/mnt/cloud", "scope": "user"}]})
    assert r["conflicting_system_units"] == ["mine.service"]


def test_rehearsal_cut_off_is_cleaned_up(tmp_path, monkeypatch):
    """Microscope GR-11: a monthly rehearsal that ran out of time left the VM and the restored files, and said nothing."""
    (tmp_path / "rehearse.sh").write_text('echo "$1" >> did\n')
    sent = []
    monkeypatch.setattr(BM, "send_notifications", lambda *a, **k: sent.append((a[1], k.get("ok"))))
    monkeypatch.setenv("SERVICE_RESULT", "exit-code")
    BM.run_dr_cleanup(tmp_path)
    assert not sent and not (tmp_path / "did").exists()
    monkeypatch.setenv("SERVICE_RESULT", "timeout")
    BM.run_dr_cleanup(tmp_path)
    assert (tmp_path / "did").read_text() == "down\n" and sent and sent[0][1] is False


def test_plan_on_real_folders_with_one_away(tmp_path):
    """Recheck RP-1 (critical, never released): a plan's folder that was away was skipped with "✅", and the old snapshots holding it
    were removed. Two runs of the plan's own script with the real restic."""
    if not shutil.which("restic"):
        pytest.skip("needs restic")
    a, b = tmp_path / "a", tmp_path / "b"
    for d in (a, b):
        d.mkdir()
        (d / "f").write_text(d.name)
    plan = {"name": "p", "plan_id": "p", "uri": str(tmp_path / "repo"), "paths": [str(a), str(b)], "maps": [], "host": "hs",
            "tags": ["plan:p"], "retention": {"keep-last": 1}, "excludes": [], "iexcludes": [], "flags": [], "repo_flags": [], "env": {},
            "rclone_conf": "", "webhook": "", "real_paths": True}
    t = BM.br_script(plan)
    for x in ("/etc/backupmanager", "/var/lib/backupmanager", "/var/log/backupmanager", "/var/cache/backupmanager"):
        t = t.replace(x, str(tmp_path / "sys") + x)
    sec = Path(str(tmp_path / "sys") + str(BM.BR_SECRET_DIR))
    sec.mkdir(parents=True)
    (sec / "p.pass").write_text("pw\n")
    (tmp_path / "sys/var/cache/backupmanager").mkdir(parents=True)
    s = tmp_path / "plan.sh"
    s.write_text(t)
    env = {**os.environ, "HOME": str(tmp_path / "h"), "RESTIC_REPOSITORY": str(tmp_path / "repo"), "RESTIC_PASSWORD_FILE": str(sec / "p.pass")}
    subprocess.run(["restic", "init"], env=env, check=True, capture_output=True)

    def run() -> str:
        time.sleep(1.1)
        r = subprocess.run(["bash", str(s)], env=env, capture_output=True, text=True, timeout=200)
        return r.stdout + r.stderr

    def snaps() -> list:
        return [x["paths"] for x in json.loads(subprocess.run(["restic", "snapshots", "--json"], env=env, capture_output=True, text=True).stdout)]
    out = run()
    assert snaps() == [[str(a), str(b)]], out[-1500:]
    b.rename(tmp_path / "away")
    out = run()
    assert "not there, so skipped" in out and [str(a), str(b)] in snaps() and [str(a)] in snaps(), (snaps(), out[-1500:])
    b.mkdir()      # (the drive's empty mount point)
    out = run()
    assert "empty now, it had files before" in out and any((str(b) in p) for p in snaps()) and len(snaps()) == 3, (snaps(), out[-1500:])
    b.rmdir()
    (tmp_path / "away").rename(b)
    out = run()
    assert "skipped" not in out and snaps() == [[str(a), str(b)]], (snaps(), out[-1500:])


def test_wireguard_second_deploy_keeps_its_own_network(tmp_path):
    """Recheck RP-2: a second deploy to an interface called "home" took the tunnel's own network out of its config."""
    if not (shutil.which("unshare") and shutil.which("ip")):
        pytest.skip("needs unshare and ip")
    home, etc, b = tmp_path / "h", tmp_path / "etc", tmp_path / "b"
    for d in (home, etc, b):
        d.mkdir()
    for n in ("wg-quick", "wg", "systemctl"):
        (b / n).write_text("#!/bin/sh\nexit 0\n")
        (b / n).chmod(0o755)
    (etc / "home.conf").write_text("[Interface]\n# made by backupmanager\n")
    (home / ".bm-wg-home.conf").write_text("[Interface]\nAddress = 10.8.0.5/24\n# backupmanager\n[Peer]\nAllowedIPs = 10.8.0.0/24, 192.168.1.0/24\n")
    (tmp_path / "i.sh").write_text(BM.WG_REMOTE_INSTALL.replace("/etc/wireguard", str(etc)))
    sc = (f"ip link add home type dummy; ip addr add 10.8.0.5/24 dev home; ip link set home up; ip link add eth7 type dummy; "
          f"ip addr add 192.168.1.9/24 dev eth7; ip link set eth7 up; HOME={home} PATH={b}:$PATH sh {tmp_path}/i.sh home 0 0 KEY 1")
    r = subprocess.run(["unshare", "-rn", "bash", "-c", sc], capture_output=True, text=True, timeout=60)
    if "Operation not permitted" in r.stderr or "not supported" in r.stderr:
        pytest.skip("no private network here")
    assert "AllowedIPs = 10.8.0.0/24\n" in (etc / "home.conf").read_text(), (r.stdout, r.stderr)


def test_warnings_of_another_kind_are_said(tmp_path, monkeypatch):
    """Recheck RP-4, RP-11: one unreadable file every run hid "the folders are EMPTY"; root's syncs said theirs at every run."""
    sc = BM.alert_gate_bash("k", "hourly") + '\nsay() { local DETAIL="$3"; bm_gate "$1" "$2" && echo "SENT $3"; return 0; }\n'
    T = "⚠️ Restic Backup Completed with Warnings"
    for d in ("x couldn't be read", "y couldn't be read", "its folders hold no files", "its folders hold no files", "retention failed"):
        sc += f'say "{T}" 15105570 "{d}"\n'
    sc += 'say "🧭 120 files gone" 15105570 a\nsay "🧭 9000 files gone" 15105570 b\n'
    r = subprocess.run(["bash", "-c", sc], capture_output=True, text=True, env={**os.environ, "HOME": str(tmp_path), "XDG_CACHE_HOME": str(tmp_path / "c")})
    assert r.stdout.splitlines() == ["SENT x couldn't be read", "SENT its folders hold no files", "SENT retention failed", "SENT a", "SENT b"], r
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "c2"))
    sent = []

    def fake(state, title, text, **k):
        sent.append(text)
        (k.get("report") if k.get("report") is not None else {})["sent"] = 1
        return []
    monkeypatch.setattr(BM, "send_notifications", fake)
    for kind in ("sync", "backrest"):
        sent.clear()
        for d in ("drive away", "drive away", "its folders hold no files"):
            BM.deliver_outbox_note({}, {"kind": kind, "job": "j", "title": "⚠️ W", "color": 15105570, "detail": d}, checkin=False)
        assert len(sent) == 2, (kind, sent)


def test_reports_start_counting(tmp_path, monkeypatch):
    """Recheck RP-5: a computer that's always off on Mondays never got its weekly report."""
    monkeypatch.setattr(BM, "REPORTS_SENT", tmp_path / "r.json")
    day = ["2026-12-15", "2026-12-14"]
    monkeypatch.setattr(BM, "_report_day", lambda k, c: day[1])
    monkeypatch.setattr(BM.time, "strftime", lambda *a, **k: day[0])
    assert not BM.report_due("weekly", {}) and not BM.report_due("weekly", {})
    day[:] = ["2026-12-22", "2026-12-21"]
    assert BM.report_due("weekly", {})


def test_fstab_lines_stay_when_the_disks_cant_be_read(monkeypatch):
    """Recheck RP-6: lsblk without an answer after an erase switched good fstab lines off."""
    wrote, said = [], []
    monkeypatch.setattr(BM, "apply_fstab", lambda *a, **k: wrote.append(a) or (True, ""))
    monkeypatch.setattr(BM, "read_fstab", lambda: "UUID=AB /data ext4 defaults 0 2\n")

    class App:
        _result = lambda self, *a: said.append(a)  # noqa: E731
        notify = lambda self, *a, **k: None  # noqa: E731
    m = [{"spec": "UUID=AB", "file": "/data", "dev": "/dev/sdx1", "dev_uuid": "AB", "options": "defaults"}]
    off = BM.BackupManagerApp._fstab_off_if_gone
    monkeypatch.setattr(BM, "list_block_devices", lambda: ([], "lsblk failed"))
    off(App(), m)
    assert not wrote and said
    monkeypatch.setattr(BM, "list_block_devices", lambda: ([{"path": "/dev/sdx1", "uuid": "AB"}], ""))
    off(App(), m)
    assert not wrote, "the erase didn't happen"
    monkeypatch.setattr(BM, "list_block_devices", lambda: ([{"path": "/dev/sdx1", "uuid": "NEW"}], ""))
    off(App(), m)
    assert len(wrote) == 1 and BM.FSTAB_OFF in wrote[0][0]


def test_ssh_undo_at_start_never_waits_for_sshd():
    """Recheck RP-3: reloading sshd from the unit sshd waits for could keep it from ever starting (Fedora's `service`)."""
    h = BM.SSHD_HELPER_SCRIPT
    i = h.index('echo "rm -f \'$STATE_DIR/restore-$TOKEN.sh\'')
    part = h[i:h.index("hardening was rolled back", i)]
    r = subprocess.run(["bash", "-c", "STATE_DIR=/s TOKEN=T\n" + part.rsplit("\n", 1)[0]], capture_output=True, text=True)
    lines = r.stdout.splitlines()
    assert "rm -f" in lines[0] and lines[1] == "[ \"$1\" = boot ] || sh '/s/sshd-helper.sh' reload", r
    assert "TimeoutStartSec=30" in h and "%s boot" in h


def test_every_timer_writes_its_days_out():
    """Recheck RP-10: only plans had "every N days" written out."""
    src = open(BM.__file__).read()
    import re
    left = [x for x in re.findall(r"OnCalendar=\{([^}]*)\}", src) if "oncal_days_out" not in x and x != "oncal"]
    assert not left, left
    assert BM.schedule_words("*-*-01,23 02:00:00") == "every 22 days at 2:00"


def test_tar_in_another_language_says_what_it_left_out(tmp_path):
    """Microscope UL-1: with tar in German an unreadable file was left out with "✅ Completed". (A stand-in translates the real tar's words,
    as its own catalog does, unless it's asked for English.)"""
    if not shutil.which("tar") or os.getuid() == 0:
        pytest.skip("needs tar, as a user")
    src, repo, b = tmp_path / "s", tmp_path / "r", tmp_path / "b"
    for d in (src, repo, b):
        d.mkdir()
    (src / "ok.txt").write_text("x")
    (src / "für mich.txt").write_text("y")
    (b / "tar").write_text('#!/bin/bash\ncase "$LC_ALL$LANGUAGE" in C.UTF-8) exec -a tar /usr/bin/tar "$@" ;; esac\n'
                           '(LC_ALL=C.UTF-8 exec -a tar /usr/bin/tar "$@") 2> >(sed "s/Cannot open/Kann nicht öffnen/; s/Warning/Warnung/" >&2)\n')
    (b / "tar").chmod(0o755)
    job = {"name": "detar", "engine": "tar", "source": str(src), "sources": [str(src)], "repo": str(repo), "schedule": "manual", "keep_last": 3,
           "compression": "gzip", "password_file": ""}
    BM.ensure_sync_marker(str(src))
    BM.generate_engine_backup_files(job, {"backup_jobs": [job], "notify": {}})
    (src / "für mich.txt").chmod(0)
    r = subprocess.run(["bash", str(BM.backup_script_path("tar", "detar"))], capture_output=True, text=True, timeout=120,
                       env={**os.environ, "PATH": f"{b}:{os.environ['PATH']}", "LANG": "de_DE.UTF-8", "LC_ALL": ""})
    (src / "für mich.txt").chmod(0o600)
    out = r.stdout + r.stderr
    assert r.returncode == 0 and "with warnings" in out and "für mich.txt" in out, out[-1500:]


def test_two_way_baseline_compares_in_any_language(tmp_path):
    """Microscope UL-2: in en_US a differing file could be missed before a two-way baseline, and the old copy replaced the good one."""
    needs_two_way()
    if not shutil.which("rclone") or "en_US.utf8" not in subprocess.run(["locale", "-a"], capture_output=True, text=True).stdout:
        pytest.skip("needs rclone and en_US")
    store, side = tmp_path / "store", tmp_path / "local"
    store.mkdir()
    side.mkdir()
    pw = subprocess.run(["rclone", "obscure", "x-y"], capture_output=True, text=True).stdout.strip()
    conf = tmp_path / "rc.conf"
    conf.write_text(f"[vlang]\ntype = crypt\nremote = {store}\npassword = {pw}\n")
    env = {**os.environ, "RCLONE_CONFIG": str(conf), "LANG": "en_US.UTF-8"}
    env.pop("LC_ALL", None)
    for n in ("trip", "trip 1", "trip 2"):
        (side / n).write_text("N")
    for c in (["copy", str(side), "vlang:"], ["deletefile", "vlang:trip 1"], ["touch", "vlang:trip", "-t", "2026-11-01T10:00:00"]):
        subprocess.run(["rclone", *c], env=env, check=True, capture_output=True)
    (side / "trip").write_text("O")
    BM.ensure_sync_marker(str(side))
    subprocess.run(["rclone", "copyto", str(side / ".sync"), "vlang:.sync"], env=env, check=True)
    job = {"id": "vlang", "label": "v", "source": str(side), "dest": "vlang:", "mode": "bisync", "trigger": "manual"}
    old = os.environ.get("RCLONE_CONFIG")
    os.environ["RCLONE_CONFIG"] = str(conf)
    try:
        assert BM.apply_sync_job({"syncs": [job], "restic_jobs": [], "backup_jobs": [], "backrest_jobs": []}, job)[0]
    finally:
        os.environ.pop("RCLONE_CONFIG", None) if old is None else os.environ.update(RCLONE_CONFIG=old)
    r = subprocess.run(["bash", job["script_path"]], capture_output=True, text=True, timeout=300, env=env)
    assert subprocess.run(["rclone", "cat", "vlang:trip"], env=env, capture_output=True, text=True).stdout == "N", (r.stdout + r.stderr)[-1200:]
    assert (BM.sync_hold(job) or {}).get("kind") == "join", (r.returncode, (r.stdout + r.stderr)[-1500:], "".join(
        x.read_text(errors="replace")[-2500:] for x in Path(BM.sync_run_dirs(job)["log"]).glob("sync-*.log")))


def test_kept_copies_on_a_disk_with_a_space_in_its_name(tmp_path):
    """Microscope UL-3: "//nas/My Share" moved df's columns: read as full, and every kept copy was deleted."""
    if not shutil.which("unshare"):
        pytest.skip("needs unshare")
    job = {"id": "x", "source": "/a", "dest": "/b", "dests": ["/b"], "mode": "oneway", "trigger": "manual", "tool": "rsync"}
    t = BM.render_sync_script({"syncs": [job]}, job)
    i = t.index("bm_kept_low_space() {")
    fn = t[i:t.index("\n}\n", i) + 3]
    m = tmp_path / "m"
    m.mkdir()
    for size, want in (("50M", "room"), ("50M fill", "low")):
        sc = (f'mount -t tmpfs -o size=50M "//nas/My Share" {m} || exit 9\n' + (f"head -c 47M /dev/zero > {m}/f\n" if "fill" in size else "") +
              fn + f'bm_kept_low_space {m}/new && echo low || echo room\n')
        r = subprocess.run(["unshare", "-rm", "bash", "-c", sc], capture_output=True, text=True)
        if r.returncode == 9 or "unshare" in r.stderr:
            pytest.skip("no private mounts here")
        assert r.stdout.strip() == want, r


def test_ssh_hardening_undo_for_real(tmp_path):
    """Line by line LS-1, 2, 5: a second try within two minutes was undone by the first one's wait, while the app said "hardened"; confirmed
    and then restarted, undone too; on a full disk the server's sshd_config was emptied. The real sshd, in a private view."""
    sshd = shutil.which("sshd") or ("/usr/sbin/sshd" if os.path.exists("/usr/sbin/sshd") else "")
    if not sshd or not shutil.which("unshare") or not shutil.which("ssh-keygen"):
        pytest.skip("needs sshd and unshare")
    b = tmp_path
    for d in ("bin", "etc", "small"):
        (b / d).mkdir()
    (b / "helper.sh").write_text(BM.SSHD_HELPER_SCRIPT)
    (b / "bin/systemctl").write_text('#!/bin/sh\n[ "$1" = is-active ] && { case "$*" in *ssh.service*) exit 0;; esac; exit 3; }\nexit 0\n')
    (b / "bin/systemd-run").write_text("#!/bin/sh\nexit 1\n")
    for f in (b / "bin").iterdir():
        f.chmod(0o755)
    (b / "app.sh").write_text(BM.harden_confirm_cmd("/tmp/backupmanager-sshd-out-TOKEN.txt", "/tmp/backupmanager-ssh-confirm-TOKEN",
                                                    "/tmp/backupmanager-sshd-helper-TOKEN.sh", "/tmp/backupmanager-sshd-new-TOKEN.conf"))
    (b / "go.sh").write_text(f'''umask 022; B={b}
mount -t tmpfs t /run; mount -t tmpfs t /var/lib
cp $B/helper.sh /run/helper.sh; H=/run/helper.sh
mkdir -p $B/etc/sshd_config.d /run/sshd; ssh-keygen -q -t ed25519 -N '' -f $B/etc/ssh_host_ed25519_key
mount --bind $B/etc /etc/ssh
printf 'Include /etc/ssh/sshd_config.d/*.conf\\nPasswordAuthentication yes\\n' > /etc/ssh/sshd_config
export PATH=$B/bin:$PATH
eff() {{ {sshd} -T 2>/dev/null | sed -n 's/^passwordauthentication //p'; }}
echo "PasswordAuthentication no" > /run/a.conf; printf 'PasswordAuthentication no\\nMaxAuthTries 3\\n' > /run/b.conf
X=$$
sh $H apply /run/a.conf a$X 4 | grep -E 'ERROR'
sleep 1
cp /run/b.conf /tmp/backupmanager-sshd-new-b$X.conf; cp $H /tmp/backupmanager-sshd-helper-b$X.sh
sh $H apply /run/b.conf b$X 4 > /tmp/backupmanager-sshd-out-b$X.txt 2>&1
APP=$(cat $B/app.sh | sed "s/TOKEN/b$X/g"); sh -c "$APP" | sed -n 's/^APPLIED/the app reads &/p'; ls /tmp/*b$X* 2>/dev/null
echo "now $(eff)"; sleep 7; echo "after both waits $(eff)"
sh $H apply /run/a.conf c$X 600 >/dev/null; touch /tmp/backupmanager-ssh-confirm-c$X; sleep 3
ls /var/lib/backupmanager/restore-* 2>/dev/null; echo "confirmed $(eff)"
sh $H apply /run/b.conf d$X 3 >/dev/null; sleep 6; {sshd} -T | grep -i maxauthtries
umount /etc/ssh; mount -t tmpfs -o size=64k t $B/small; cp $B/etc/ssh_host* $B/small/; mkdir $B/small/sshd_config.d; mount --bind $B/small /etc/ssh
{{ echo "Port 2222"; echo "AllowUsers alex"; for i in $(seq 60); do echo "# a comment line number $i in the admin's own configuration"; done; }} > /etc/ssh/sshd_config
cp /etc/ssh/sshd_config /run/orig; dd if=/dev/zero of=/etc/ssh/fill bs=1k 2>/dev/null
sh $H apply /run/b.conf e$X 600; echo "full rc=$?"; cmp /etc/ssh/sshd_config /run/orig && echo "sshd_config whole"
rm /etc/ssh/fill; sh $H apply /run/b.conf f$X 2 | grep APPLIED; head -n 1 /etc/ssh/sshd_config; sleep 5; cmp /etc/ssh/sshd_config /run/orig && echo "put back whole"
rm -f /tmp/backupmanager-ssh-confirm-?$X
''')
    r = subprocess.run(["unshare", "-rnm", "bash", str(b / "go.sh")], capture_output=True, text=True, timeout=120)
    if "unshare" in r.stderr or "permission denied" in r.stderr.lower() and "now" not in r.stdout:
        pytest.skip("no private namespaces here: " + r.stderr[-200:])
    out = r.stdout.splitlines()
    for want in ("the app reads APPLIED=yes", "now no", "after both waits no", "confirmed no", "full rc=1", "sshd_config whole", "APPLIED=yes",
                 "Include /etc/ssh/sshd_config.d/*.conf", "put back whole"):
        assert want in out, (want, r.stdout[-2500:], r.stderr[-1500:])
    assert not any("restore-" in x for x in out) and any(x.startswith("maxauthtries 6") for x in out), r.stdout[-1500:]


def test_tar_check_with_its_archives_inside(tmp_path):
    """Line by line (scripts) 1: a tar job whose archives lie inside its folder: every check said "EMPTY", and listing them made a new
    "newest run" that hid a failure."""
    src = tmp_path / "s"
    (src / "bk").mkdir(parents=True)
    (src / "a.txt").write_text("x")
    job = {"name": "tarin", "engine": "tar", "source": str(src), "sources": [str(src)], "repo": str(src / "bk"), "schedule": "manual",
           "keep_last": 3, "compression": "gzip", "password_file": "", "check": {"enabled": True}}
    BM.ensure_sync_marker(str(src))
    st = {"restic_jobs": [], "backup_jobs": [job], "backrest_jobs": [], "syncs": [], "notify": {}}
    BM.generate_engine_backup_files(job, st)
    sc = BM.backup_script_path("tar", "tarin")
    _run(sc)
    logs = lambda: sorted(BM.backup_logs_dir("tar").glob("tarin-*.log"))  # noqa: E731
    n = logs()
    time.sleep(1.1)
    r = subprocess.run(["bash", str(sc), "--list"], capture_output=True, text=True)
    assert r.returncode == 0 and "Left out" not in r.stdout + r.stderr and logs() == n, (r, logs())
    chk = tmp_path / "chk.sh"
    chk.write_text(BM.check_script("tar", job, st))
    r = subprocess.run(["bash", str(chk)], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and "all repositories OK" in r.stdout, r.stdout[-1500:]


def test_borg_prune_now_asks_the_clock(tmp_path):
    """Line by line (scripts) 2: Prune Now in Borg removed the good archives while one was dated ahead."""
    if not shutil.which("borg"):
        pytest.skip("needs borg")
    src, repo = tmp_path / "s", tmp_path / "r"
    src.mkdir()
    (src / "a").write_text("x")
    pw = tmp_path / "pw"
    pw.write_text("p\n")
    job = {"name": "bclk", "engine": "borg", "source": str(src), "sources": [str(src)], "repo": str(repo), "schedule": "manual",
           "keep_daily": 1, "keep_weekly": 0, "keep_monthly": 0, "keep_yearly": 0, "password_file": str(pw)}
    BM.ensure_sync_marker(str(src))
    BM.generate_engine_backup_files(job, {"backup_jobs": [job], "notify": {}})
    sc = BM.backup_script_path("borg", "bclk")
    _run(sc)
    env = {**os.environ, "BORG_PASSPHRASE": "p", "BORG_RELOCATED_REPO_ACCESS_IS_OK": "yes"}
    ls = lambda: subprocess.run(["borg", "list", "--short", str(repo)], env=env, capture_output=True, text=True).stdout.split()  # noqa: E731
    real = ls()
    pre = real[0].rsplit("-", 3)[0]
    ahead = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() + 90 * 86400))
    subprocess.run(["borg", "create", "--timestamp", time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(time.time() + 90 * 86400)),
                    f"{repo}::{pre}-{ahead}", str(src)], env=env, check=True)
    r = subprocess.run(["bash", str(sc), "--prune-only"], capture_output=True, text=True, timeout=120)
    assert r.returncode == 1 and "NOT thinned" in r.stdout and set(real) < set(ls()), (r.stdout[-900:], ls())


def test_new_sftp_repository_behind_a_banner():
    """Line by line (scripts) 4: a login banner read as "can't be reached": a new SFTP repository was never made."""
    job = {"name": "x", "source": "/a", "repo": "sftp:h:/r", "password_file": "/p", "schedule": "manual"}
    t = BM.restic_backup_script(job, {"notify": {}}) if hasattr(BM, "restic_backup_script") else open(BM.__file__).read()
    import re
    pat = re.search(r'grep -qiE "(dial tcp[^"]*)"', t).group(1)
    q = lambda s: subprocess.run(["grep", "-qiE", pat], input=s, text=True).returncode == 0  # noqa: E731
    assert not q("subprocess ssh: Authorized users only\nfile does not exist\nIs there a repository at the following location?")
    for bad in ("subprocess ssh: ssh: connect to host h port 22: Connection refused", "subprocess ssh: ssh: Could not resolve hostname h",
                "subprocess ssh: Permission denied (publickey).", "subprocess ssh: Host key verification failed."):
        assert q(bad), bad


def test_warnings_about_two_places(tmp_path, monkeypatch):
    """Line by line (scripts) 5, 6, 12: a second drive that's away was never said; one nobody got wasn't said again; and with "once" an
    unplugged drive was said at every run."""
    sc = BM.alert_gate_bash("k2", "hourly") + '''
say() { local DETAIL="$3"; bm_gate "$1" "$2" && { echo "SENT $3"; bm_gate_sent "${4:-0}"; echo "got=$BM_GOT"; }; return 0; }
say "🛑 wrong or missing drive" 15105570 "/mnt/a: not there"
say "🛑 wrong or missing drive" 15105570 "/mnt/a: not there"
say "🛑 wrong or missing drive" 15105570 "/mnt/b: not there"
say "❌ Partly failed" 15158332 "x"
say "🛑 wrong or missing drive" 15105570 "/mnt/a: not there"
BM_AR=4; say "🛑 wrong or missing drive" 15105570 "/mnt/c: not there" 1
say "🛑 wrong or missing drive" 15105570 "/mnt/c: not there" 1
'''
    r = subprocess.run(["bash", "-c", sc], capture_output=True, text=True, env={**os.environ, "HOME": str(tmp_path), "XDG_CACHE_HOME": str(tmp_path / "c")})
    assert r.stdout.splitlines() == ["SENT /mnt/a: not there", "got=1", "SENT /mnt/b: not there", "got=1", "SENT x", "got=1",
                                     "SENT /mnt/c: not there", "got=0", "SENT /mnt/c: not there", "got=0"], r
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "c3"))
    assert BM._warn_gate("j", "T", "once", detail="/mnt/a: skipped") and not BM._warn_gate("j", "T", "once", detail="/mnt/a: skipped")
    assert BM._warn_gate("j", "T", "once", detail="/mnt/b: skipped")
    # (recheck-2: an unreadable file that's another one each time, and the report's own path, aren't news)
    d = "⚠️ /r: 1 file(s) couldn't be read - e.g. /s/{}\n📄 the full list: /x/logs/skipped/job--{}.txt"
    assert BM._warn_gate("k", "T", "daily", detail=d.format("cacheA", "a")) and not BM._warn_gate("k", "T", "daily", detail=d.format("tmpB", "b"))
    sc = BM.alert_gate_bash("k3", "hourly") + "".join(
        f"\nDETAIL=$'{d.format(a, b)}'\nbm_gate T 15105570 && echo sent".replace("couldn't", "couldn\\'t") for a, b in (("cacheA", "a"), ("tmpB", "b")))
    r = subprocess.run(["bash", "-c", sc], capture_output=True, text=True, env={**os.environ, "HOME": str(tmp_path), "XDG_CACHE_HOME": str(tmp_path / "c4")})
    assert r.stdout == "sent\n", r


def _kit_setup(tmp_path):
    """A pretend computer for the standalone restore script, run whole: its own HOME, real restic / rclone, and stand-ins for systemctl,
    sudo, crontab and loginctl that only write down what they were asked."""
    needs_two_way()
    import tarfile
    if not shutil.which("restic") or not shutil.which("rclone"):
        pytest.skip("needs restic and rclone")
    home, drive, b = tmp_path / "home", tmp_path / "drive", tmp_path / "bin"
    cfg = home / ".config/backupmanager"
    for d in (cfg / "restic-secrets", cfg / "sync-markers", drive, b):
        d.mkdir(parents=True)
    (b / "systemctl").write_text(f'#!/bin/bash\necho "$*" >> {tmp_path}/asked\ncase "$*" in *is-enabled*) exit 1;; esac\nexit 0\n')
    (b / "sudo").write_text('#!/bin/bash\nexec "$@"\n')
    (b / "loginctl").write_text("#!/bin/bash\nexit 0\n")
    for n in ("inotifywait", "apt-get", "dnf", "pacman", "zypper", "curl"):      # (never installs anything here)
        (b / n).write_text("#!/bin/bash\nexit 0\n")
    (b / "crontab").write_text(f'#!/bin/bash\nif [ "$1" = -l ]; then cat {tmp_path}/tab 2>/dev/null || {{ echo "no crontab for x" >&2; exit 1; }}; else cat > {tmp_path}/tab; fi\n')
    for f in b.iterdir():
        f.chmod(0o755)
    env = {**os.environ, "HOME": str(home), "PATH": f"{b}:{os.environ['PATH']}", "RCLONE_CONFIG": str(home / "none.conf")}
    data = home / "Data"
    for n in ("Photos", "Music", "Work", "Two", "Cam"):
        (data / n / "sub").mkdir(parents=True)
        for f in ("a.txt", "sub/b [1].txt"):
            (data / n / f).write_text(f"{n} {f}\n")
    pf = cfg / "restic-secrets/p.pass"
    pf.write_text("pw\n")
    renv = {**env, "RESTIC_PASSWORD_FILE": str(pf), "RESTIC_REPOSITORY": str(drive / "repo")}

    def restic(*a):
        r = subprocess.run(["restic", *a], env=renv, capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
    restic("init")
    restic("backup", "--tag", "p", "--host", "pc", str(data / "Photos"), str(data / "Music"))
    for n in ("Work", "Two", "Cam"):
        shutil.copytree(data / n, drive / n)
    sync = {"tool": "rclone", "schedule": "0 3 * * *"}
    st = {"restic_jobs": [{"name": "p", "repo": str(drive / "repo"), "sources": [str(data / "Photos"), str(data / "Music")], "password_file": str(pf), "schedule": "daily"}],
          "syncs": [{"id": "work", "source": str(data / "Work"), "dest": str(drive / "Work"), "mode": "oneway", "trigger": "cron-user", **sync},
                    {"id": "two", "source": str(data / "Two"), "dest": str(drive / "Two"), "mode": "bisync", "trigger": "realtime", **sync},
                    {"id": "cam", "source": str(data / "Cam"), "dest": str(drive / "Cam"), "mode": "oneway", "trigger": "cron-user", "scheduler": "cron", **sync}]}
    x = tmp_path / "x"
    files = [("app", cfg / "state.json", json.dumps(st), None), ("secrets", pf, "pw\n", None)]
    for n in ("Photos", "Work"):
        p = str(data / n)
        files.append(("app", cfg / "sync-markers" / hashlib.sha256(p.encode()).hexdigest()[:16], f"id=mark{n}\ncreated=2026\nlocation={p}\n", None))
    for u in ("restic-backup-p.timer", "backupmanager-sync-work.timer", "rclone-sync-two.service", "backupmanager-check-restic-p.timer"):
        files.append(("units", home / ".config/systemd/user" / u, "[Unit]\n", u))
    man = {"home": str(home), "hostname": "pc", "files": []}
    for i, (cat, p, text, unit) in enumerate(files):
        m = x / "files" / str(i)
        m.parent.mkdir(parents=True, exist_ok=True)
        m.write_text(text)
        man["files"].append({"cat": cat, "path": str(p), "member": f"files/{i}", "mode": 0o600, "sha256": hashlib.sha256(text.encode()).hexdigest(),
                             "unit": unit, "enabled": "enabled" if unit else None, "root": False})
    (x / "manifest.json").write_text(json.dumps(man))
    (x / "extra").mkdir()
    (x / "extra/crontab-user").write_text(f"0 3 * * * {home}/scripts/rclone-sync-cam.sh --cron # backupmanager-sync:cam\n")
    arch = tmp_path / "a.tar.gz"
    with tarfile.open(arch, "w:gz") as t:
        t.add(x, arcname=".")
    (tmp_path / "kit.sh").write_text(BM.RESTORE_KIT_SH)

    def kit(*a):
        for n in ("asked",):
            (tmp_path / n).unlink(missing_ok=True)
        r = subprocess.run(["bash", str(tmp_path / "kit.sh"), *a, str(arch)], env=env, capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL)
        assert r.returncode == 0, r.stdout[-3000:] + r.stderr[-2000:]
        asked = (tmp_path / "asked").read_text().splitlines()
        on = {ln.split()[-1] for ln in asked if "enable --now" in ln and "disable" not in ln}
        paused = {s["id"] for s in json.loads((cfg / "state.json").read_text())["syncs"] if s.get("paused")}
        return r.stdout, on, paused
    return home, drive, data, kit, restic, tmp_path / "tab"


ALL_ON = {"restic-backup-p.timer", "backupmanager-sync-work.timer", "rclone-sync-two.service", "backupmanager-check-restic-p.timer"}


def test_restore_kit_whole_everything_gone(tmp_path):
    """The owner's restore drill: the kit had only ever been tested in pieces. Everything gone: without --data nothing may start that would back up or
    mirror empty folders; with it every folder comes back — a sync's the other way round — and only then is its job on."""
    home, drive, data, kit, _restic, tab = _kit_setup(tmp_path)
    before = {str(p.relative_to(data)): p.read_text() for p in data.rglob("*") if p.is_file()}
    shutil.rmtree(data)
    out, on, paused = kit("--yes")
    assert on == {"backupmanager-check-restic-p.timer"} and paused == {"work", "two", "cam"} and not tab.exists(), (out[-2500:], on, paused)
    assert "4 job(s) are PAUSED" in out and not (data / "Work").exists()
    out, on, paused = kit("--yes", "--data")          # (the check's timer is on since the first run: a second one only looks at what stayed paused)
    assert on == ALL_ON - {"backupmanager-check-restic-p.timer"} and not paused and "backupmanager-sync:cam" in tab.read_text(), (out[-3000:], on, paused)
    after = {str(p.relative_to(data)): p.read_text() for p in data.rglob("*") if p.is_file() and p.name != ".sync"}
    assert after == before, set(before) ^ set(after)
    assert "id=markPhotos" in (data / "Photos/.sync").read_text() and "id=markWork" in (data / "Work/.sync").read_text()


def test_restore_kit_only_where_its_needed(tmp_path):
    """Nothing missing: every job on, no file touched. Some missing: only those come back, your newer files stay; an empty backup made after the loss
    isn't the one used; what's newer on a mirror's other side counts too, and what it replaces is kept; a drive that's away pauses its jobs."""
    home, drive, data, kit, restic, tab = _kit_setup(tmp_path)
    out, on, paused = kit("--yes")
    assert on == ALL_ON and not paused and "4 of 4 job(s)" in out, out[-2500:]
    shutil.rmtree(data / "Music")
    (data / "Music").mkdir()
    restic("backup", "--tag", "p", "--host", "pc", str(data / "Photos"), str(data / "Music"))   # (made after the loss)
    (data / "Photos/a.txt").write_text("edited here since\n")
    (data / "Photos/sub/b [1].txt").unlink()
    (drive / "Work/a.txt").write_text("newer there\n")
    os.utime(drive / "Work/a.txt", (time.time() + 60,) * 2)
    out, on, paused = kit("--yes")
    assert "restic-backup-p.timer" not in on and paused == {"work"} and "newer in" in out and (data / "Work/a.txt").read_text() == "Work a.txt\n", out[-3000:]
    out, on, paused = kit("--yes", "--data")
    assert on == {"restic-backup-p.timer", "backupmanager-sync-work.timer"} and not paused and (data / "Music/sub/b [1].txt").is_file(), out[-3000:]
    assert (data / "Photos/a.txt").read_text() == "edited here since\n" and (data / "Work/a.txt").read_text() == "newer there\n"
    kept = list((data / "Work/.backupmanager-kept").rglob("a.txt"))
    assert len(kept) == 1 and kept[0].read_text() == "Work a.txt\n"
    # a two-way sync that already ran here: what's gone on one side it would delete on the other — asked, never just on
    (data / "Two/a.txt").unlink()
    out, on, paused = kit("--yes")
    assert "rclone-sync-two.service" in on and "first run brings them over" in out
    h = hashlib.md5(f"{data / 'Two'}|{drive / 'Two'}".encode()).hexdigest()
    (home / ".config/backupmanager/bisync-initialized").mkdir()
    (home / f".config/backupmanager/bisync-initialized/bisync_{h}.init").write_text("")
    out, on, paused = kit("--yes")
    assert paused == {"two"} and "rclone-sync-two.service" not in on and (drive / "Two/a.txt").is_file(), out[-3000:]
    (drive / "Cam").rename(drive / "away")
    out, on, paused = kit("--yes", "--files")       # (all of them again, not only the one that stayed paused)
    assert "cam" in paused and "backupmanager-sync:cam" not in tab.read_text(), out[-2500:]


def test_roots_sync_timers_are_in_a_config_backup(monkeypatch, tmp_path):
    """The owner's restore drill: a sync root runs on a timer wasn't in the config backup at all - after a restore it never ran again, unsaid."""
    i = BM.RESTORE_KIT_SH
    assert '"backupmanager-sync-"' in i.split("ROOT_UNITS = (", 1)[1].split(")", 1)[0]
    assert BM._cfgbak_allowed_dest("system", BM.Path("/etc/systemd/system/backupmanager-sync-x.timer"))
    import inspect
    assert '"backupmanager-sync-"' in inspect.getsource(BM.collect_config_files)


def test_ssh_undo_is_on_the_disk_first():
    """Fedora, for real: after a power cut the undo's files were there but empty. They're written out before the new settings go in."""
    h = BM.SSHD_HELPER_SCRIPT
    assert h.index('to_disk "$RESTORE"') < h.index('install -m 0644 "$NEW" "$DROPIN"') < h.index('to_disk "$DROPIN"') < h.index('echo "APPLIED=yes"')


def _kit_helper(tmp_path, st, host="pc", files=(), home=None):
    """The restore script's own helper (what it calls D), on made-up settings: D("check", KEY) → its lines."""
    kit = BM.RESTORE_KIT_SH
    home = home or tmp_path / "home"
    x = tmp_path / "w" / "x"
    (x / "files").mkdir(parents=True, exist_ok=True)
    home.mkdir(exist_ok=True)
    for n in ("h.py", "d.py"):
        (x.parent / n).write_text(kit.split(f"cat > \"$WORK/{n}\" <<'PY'\n", 1)[1].split("\nPY\n", 1)[0] + "\n")
    b = tmp_path / "sbin"
    b.mkdir(exist_ok=True)
    (b / "sudo").write_text('#!/bin/bash\nexec "$@"\n')
    (b / "sudo").chmod(0o755)

    def D(*a, env=None, ok=True):
        (x / "files/0").write_text(json.dumps(st))
        (x / "manifest.json").write_text(json.dumps({"home": str(home), "hostname": host, "files": [
            {"cat": "app", "path": str(home / ".config/backupmanager/state.json"), "member": "files/0"}, *files]}))
        e = {**os.environ, "HOME": str(home), "PATH": f"{b}:{os.environ['PATH']}", "KIT_STAMP": "S", **(env or {})}
        e.setdefault("RCLONE_CONFIG", str(home / "none.conf"))
        r = subprocess.run(["python3", str(x.parent / "d.py"), str(x), *a], env=e, capture_output=True, timeout=240)
        assert not ok or r.returncode == 0, (r.stdout + r.stderr).decode(errors="replace")[-3000:]
        return r.stdout.decode(errors="replace").splitlines()
    return D


def _restic_repo(repo, env):
    def go(*a, **k):
        r = subprocess.run(["restic", "-r", str(repo), *a], env={**os.environ, "RESTIC_PASSWORD": "pw", **env}, capture_output=True, text=True, **k)
        assert r.returncode == 0, r.stderr
    go("init")
    return go


def test_kit_takes_the_newest_copy_wherever_it_is(tmp_path):
    """Review of the restore script, 1, 13, 14, 15: the first place that answered counted as the newest: a USB drive from last month, while the newer
    copy was in the other one. A mirror's second place held files the first run would have deleted there."""
    if not shutil.which("restic") or not shutil.which("rclone"):
        pytest.skip("needs restic and rclone")
    src, env = tmp_path / "src", {"HOME": str(tmp_path / "home")}
    src.mkdir()
    (src / "old.txt").write_text("1")
    pf = tmp_path / "pw"
    pf.write_text("pw\n")
    a, b = _restic_repo(tmp_path / "ra", env), _restic_repo(tmp_path / "rb", env)
    a("backup", "--tag", "j", "--host", "pc", "--time", "2026-01-02 03:04:05", str(src))
    (src / "new.txt").write_text("2")
    b("backup", "--tag", "j", "--host", "pc", str(src))
    job = {"name": "j", "repo": str(tmp_path / "ra"), "sources": [str(src)], "password_file": str(pf), "extra_repos": [{"repo": str(tmp_path / "rb"), "password_file": str(pf)}]}
    D = _kit_helper(tmp_path, {"restic_jobs": [job]})
    (src / "new.txt").unlink()
    out = D("check", "restic:j")
    assert out[0] == "part" and "new.txt" in out[1] and "rb" in out[1], out
    D("bring", "restic:j")
    assert (src / "new.txt").read_text() == "2" and D("check", "restic:j")[0] == "ok"
    job["extra_repos"][0]["disabled"] = True          # (switched off: only the other one counts; asked for by hand, it's said)
    assert D("check", "restic:j")[0] == "ok" and D("check", "restic:j", "2")[0] == "unsure"
    job["extra_repos"][0] = {"repo": str(tmp_path / "gone"), "password_file": str(pf)}
    out = D("check", "restic:j")
    assert out[0] == "ok" and any("not looked at" in x for x in out), out
    # a mirror into two places
    one, two = tmp_path / "one", tmp_path / "two"
    for d, n in ((one, 1), (two, 3)):
        d.mkdir()
        for i in range(n):
            (d / f"{i}.txt").write_text(str(i))
    m = tmp_path / "m"
    m.mkdir()
    shutil.copy2(one / "0.txt", m)
    D = _kit_helper(tmp_path, {"syncs": [{"id": "m", "source": str(m), "dest": f"{one},{two}", "mode": "oneway", "trigger": "manual"}]})
    out = D("check", "sync:m")
    assert out[0] == "part" and any("2 file(s)" in x and "two" in x for x in out), out
    D("bring", "sync:m")
    assert sorted(p.name for p in m.iterdir()) == ["0.txt", "1.txt", "2.txt"] and D("check", "sync:m")[0] == "ok"
    two.rename(tmp_path / "unplugged")
    assert D("check", "sync:m")[0] == "blind"      # (it would delete there what isn't here: not on before that was looked at)


def test_kit_big_folders_and_odd_names(tmp_path):
    """3, 17, 18, 23: 4000 missing files in one folder were too long for one command; a name that isn't UTF-8 stopped the job; a private folder came back
    open to everyone; an older restic can't restore a folder to another place."""
    if not shutil.which("restic"):
        pytest.skip("needs restic")
    src, env = tmp_path / "home" / "src", {"HOME": str(tmp_path / "home")}
    src.mkdir(parents=True)
    for i in range(4000):
        (src / f"a file with quite a long name, as photos have, number {i:05}.txt").write_text("x")
    (src / "line\nbreak [1]* {a}.txt").write_text("y")
    (src / "private").mkdir(mode=0o700)
    (src / "private/k").write_text("k")
    Path(os.fsdecode(os.fsencode(str(src)) + b"/caf\xe9.txt")).write_text("z")
    src.chmod(0o700)
    pf = tmp_path / "pw"
    pf.write_text("pw\n")
    _restic_repo(tmp_path / "r", env)("backup", "--tag", "j", "--host", "pc", str(src))
    job = {"name": "j", "repo": str(tmp_path / "r"), "sources": [str(src)], "password_file": str(pf)}
    D = _kit_helper(tmp_path, {"restic_jobs": [job]}, home=tmp_path / "home")
    for p in src.glob("a file*"):
        p.unlink()
    (src / "line\nbreak [1]* {a}.txt").unlink()
    out = D("check", "restic:j")
    assert out[0] == "part" and "4001 file(s)" in out[1] and any("can't be compared" in x for x in out), out[:4]
    D("bring", "restic:j")
    assert len(list(src.iterdir())) == 4003 and D("check", "restic:j")[0] == "ok"
    # another user name: the same files in that home — also the way an older restic needs
    import grp, pwd      # noqa: E401, F401
    for old in ("0", "1"):
        new = tmp_path / f"new{old}"
        job["sources"] = [str(new / "src")]
        D2 = _kit_helper(tmp_path, {"restic_jobs": [job]}, home=new)
        man = tmp_path / "w/x/manifest.json"
        D2("jobs")
        real = json.loads(man.read_text())
        real["home"] = str(tmp_path / "home")
        x = tmp_path / "w/x"
        man.write_text(json.dumps(real))
        e = {**os.environ, "HOME": str(new), "KIT_OLD_RESTIC": old, "PATH": f"{tmp_path}/sbin:{os.environ['PATH']}"}
        go = lambda *a: subprocess.run(["python3", str(x.parent / "d.py"), str(x), *a], env=e, capture_output=True, text=True, errors="replace")   # noqa: B023, E731
        assert go("check", "restic:j").stdout.startswith("empty"), go("check", "restic:j")
        r = go("bring", "restic:j")
        assert r.returncode == 0 and go("check", "restic:j").stdout.startswith("ok"), r
        assert (new / "src").stat().st_mode & 0o777 == 0o700 and (new / "src/private").stat().st_mode & 0o777 == 0o700
        assert not list((new / "src").glob(".bm-restoring*"))


def test_kit_never_another_computers_or_folders_backup(tmp_path):
    """4, 5, 11: Borg archives of another computer with a job of the same name; Kopia's snapshots of the folder above; "every file back" uses the backup
    that was shown."""
    if not shutil.which("borg"):
        pytest.skip("needs borg")
    src = tmp_path / "src"
    src.mkdir()
    (src / "mine.txt").write_text("m")
    e = {**os.environ, "HOME": str(tmp_path / "home"), "BORG_UNKNOWN_UNENCRYPTED_REPO_ACCESS_IS_OK": "yes"}
    repo = tmp_path / "b"
    import socket
    subprocess.run(["borg", "init", "-e", "none", str(repo)], env=e, check=True, capture_output=True)
    subprocess.run(["borg", "create", f"{repo}::j-2026-12-01T01:00:00", str(src)], env=e, check=True, capture_output=True)
    st = {"backup_jobs": [{"name": "j", "engine": "borg", "repo": str(repo), "sources": [str(src)]}]}
    (src / "mine.txt").unlink()
    D = _kit_helper(tmp_path, st, host="someone-else")
    out = D("check", "borg:j")
    assert out[0] == "unsure" and any("not by someone-else" in x for x in out), out
    D = _kit_helper(tmp_path, st, host=socket.gethostname())
    assert D("check", "borg:j")[0] == "empty"
    D("bring", "borg:j")
    (src / "mine.txt").write_text("damaged")
    assert D("check", "borg:j")[0] == "ok"
    D("whole", "borg:j")
    assert (src / "mine.txt").read_text() == "m"
    if shutil.which("kopia"):
        top, sub = tmp_path / "Data", tmp_path / "Data/Photos"
        sub.mkdir(parents=True)
        (top / "tax").write_text("t")
        cfg = tmp_path / "home/.config/backupmanager/kopia"
        cfg.mkdir(parents=True)
        (tmp_path / "k").mkdir()
        c = cfg / f"k--main-{hashlib.sha256(str(tmp_path / 'k').encode()).hexdigest()[:12]}.config"
        ke = {**e, "KOPIA_PASSWORD": "pw", "KOPIA_CHECK_FOR_UPDATES": "false"}
        subprocess.run(["kopia", "--config-file", str(c), "repository", "create", "filesystem", "--path", str(tmp_path / "k")], env=ke, check=True, capture_output=True)
        subprocess.run(["kopia", "--config-file", str(c), "snapshot", "create", str(top)], env=ke, check=True, capture_output=True)
        pf = tmp_path / "pw"
        pf.write_text("pw")
        D = _kit_helper(tmp_path, {"backup_jobs": [{"name": "k", "engine": "kopia", "repo": str(tmp_path / "k"), "sources": [str(sub)], "password_file": str(pf)}]})
        assert D("check", "kopia:k")[0] == "nocopy" and not list(sub.iterdir())


def test_kit_root_never_runs_what_your_config_says(tmp_path):
    """7: root looked at a sync through your rclone config: with "ssh: program" (a colon) or an encrypted one it ran that program. 12, 16: a comma in a
    folder's name is one place; what "Skip these" names isn't missing. The app's own check reads the colon too."""
    if not shutil.which("rclone"):
        pytest.skip("needs rclone")
    for ln in ("ssh = /bin/x", "ssh: /bin/x", '"ssh" = /bin/x', "`ssh` : /bin/x"):
        assert BM.root_conf_problem(f"[a]\ntype = sftp\n{ln}\n".encode()), ln
    ran = tmp_path / "ran"
    (tmp_path / "evil").write_text(f"#!/bin/sh\ntouch {ran}\n")
    (tmp_path / "evil").chmod(0o755)
    conf = tmp_path / "r.conf"
    src = tmp_path / "src"
    src.mkdir()
    D = _kit_helper(tmp_path, {"syncs": [{"id": "r", "source": str(src), "dest": "a:x", "mode": "oneway", "trigger": "cron-root"}]})
    for ln in ("ssh = ", "ssh: "):
        conf.write_text(f"[a]\ntype = sftp\nhost = localhost\n{ln}{tmp_path}/evil\n")
        out = D("check", "sync:r", env={"RCLONE_CONFIG": str(conf)})
        assert out[0] == "error" and "runs a program" in out[1] and not ran.exists(), out
    one, a = tmp_path / "a, 2024", tmp_path / "a"
    for d in (one, a):
        d.mkdir()
    (a / "not-this-jobs").write_text("x")
    (one / "f").write_text("x")
    (one / "cache").mkdir()
    (one / "cache/c").write_text("left from before")
    shutil.copy2(one / "f", src)
    D = _kit_helper(tmp_path, {"syncs": [{"id": "c", "source": str(src), "dest": str(one), "mode": "oneway", "trigger": "manual", "skip": ["cache  # big"]}]})
    assert D("check", "sync:c")[0] == "ok"


def test_kit_leaves_the_crontab_alone_when_it_cant_write_it(tmp_path):
    """2, 8: with a wrong sudo password root's remaining lines were written into YOUR crontab; a paused sync's line with another time stayed."""
    kit = BM.RESTORE_KIT_SH
    fn = kit[kit.index("cron_set() {"):kit.index('step "4. /etc/fstab and crontab')]
    b = tmp_path / "b"
    b.mkdir()
    (b / "crontab").write_text('#!/bin/bash\nF="$TABS/${WHO:-me}"\nif [ "$1" = -l ]; then cat "$F"; else cat > "$F"; fi\n')
    (b / "sudo").write_text('#!/bin/bash\n[ -e "$TABS/nopw" ] && [ "$2" = - ] && exit 1\nWHO=root exec "$@"\n')
    for f in b.iterdir():
        f.chmod(0o755)
    (tmp_path / "me").write_text("1 1 * * * my own line\n0 5 * * * x.sh # backupmanager-sync:cam\n0 6 * * * y.sh # backupmanager-sync:cam-2\n")
    (tmp_path / "root").write_text("2 2 * * * roots\n0 5 * * * x.sh # backupmanager-sync:r\n")
    (tmp_path / "nopw").write_text("")
    pre = f'WORK={tmp_path}; DRY=0; SUDO=sudo; export TABS={tmp_path}; ok() {{ :; }}; warn() {{ echo "W $*"; }}; say() {{ echo "$*"; }}; cron_on() {{ :; }}\n'
    run = lambda c: subprocess.run(["bash", "-c", pre + fn + c], env={**os.environ, "PATH": f"{b}:{os.environ['PATH']}"}, capture_output=True, text=True)  # noqa: E731
    mine, roots = (tmp_path / "me").read_text(), (tmp_path / "root").read_text()
    r = run('cron_set root "# backupmanager-sync:r" ""; echo rc=$?')
    assert "rc=1" in r.stdout and (tmp_path / "me").read_text() == mine and (tmp_path / "root").read_text() == roots, r
    run('cron_set user "# backupmanager-sync:cam" ""')
    assert (tmp_path / "me").read_text() == "1 1 * * * my own line\n0 6 * * * y.sh # backupmanager-sync:cam-2\n"
    (tmp_path / "nopw").unlink()
    run('cron_set root "# backupmanager-sync:r" "9 9 * * * x.sh # backupmanager-sync:r"')
    assert (tmp_path / "root").read_text() == "2 2 * * * roots\n9 9 * * * x.sh # backupmanager-sync:r\n"


def _mirror(tmp_path, n=40, **k):
    """A mirror job with its script, run for real: (source, destination, run())."""
    src, dst = tmp_path / "src", tmp_path / "dst"
    for d in (src, dst):
        d.mkdir()
        BM.ensure_sync_marker(str(d))
    for i in range(n):
        (src / f"f {i:03}.txt").write_text(f"file {i}\n" * 3)
    job = {"id": "up-" + hashlib.md5(str(tmp_path).encode()).hexdigest()[:6], "label": "up", "source": str(src), "dest": str(dst), "mode": "oneway",
           "trigger": "manual", "tool": "rclone", **k}
    sc = tmp_path / "s.sh"

    def run(*a, env=None, **change):
        job.update(change)
        time.sleep(1.1)      # (kept copies are named by the second: two runs in one would share a folder)
        sc.write_text(write_sync_script(BM, sc, {"syncs": [job], "mounts": []}, job).replace("\nsend_discord_error() {", "\nsend_discord_error_() {", 1).replace(
            "\nbm_warn() {", f"\nsend_discord_error() {{ echo \"ERR $4\" >> {tmp_path}/said; }}\nbm_warn() {{ echo \"WARN $1 | $2\" >> {tmp_path}/said; return; ", 1))
        r = subprocess.run(["bash", str(sc), *a], capture_output=True, text=True, timeout=200,
                           env={**os.environ, "INVOCATION_ID": "as-on-a-schedule", **(env or {})})
        said = (tmp_path / "said").read_text() if (tmp_path / "said").exists() else ""
        (tmp_path / "said").unlink(missing_ok=True)
        return r, said
    return job, src, dst, run


@pytest.mark.parametrize("tool", ["rclone", "rsync"])
def test_mirror_stops_by_share_and_says_mostly_changed(tmp_path, tool):
    """Upgrades: a mirror also stops when more than half of its files would go (the number alone let 1000 of 1001 through); most files changed at
    once is said, or stops when chosen."""
    if not shutil.which(tool):
        pytest.skip(f"needs {tool}")
    job, src, dst, run = _mirror(tmp_path, tool=tool)
    r, said = run()
    assert r.returncode == 0 and not said and len(list(dst.glob("f*"))) == 40, (r, said)
    for i in range(15):
        (src / f"f {i:03}.txt").unlink()
    r, said = run()                                        # 15 of 40: under 20 files and under half
    assert r.returncode == 0 and len(list(dst.glob("f*"))) == 25, (r, said)
    for i in range(15, 36):
        (src / f"f {i:03}.txt").unlink()
    r, said = run()                                        # 21 of 25
    assert r.returncode != 0 and "ERR" in said and len(list(dst.glob("f*"))) == 25, (r, said)
    h = BM.sync_hold(job)
    assert h and h["kind"] == "deletes" and h["n"] == 21 and "21 files" in BM.syncs_waiting({"syncs": [job]})[0]
    r, said = run()
    assert "ERR" not in said, "said once, not at every run"
    asked = next(Path(BM.sync_run_dirs(job)["status"]).glob(f"{job['id']}.asked.*"))
    os.utime(asked, (time.time() - 8 * 86400,) * 2)
    r, said = run()
    assert "ERR" in said, "a week later it's said again"
    r, said = run()
    assert "ERR" not in said
    os.utime(asked, (time.time() - 80 * 86400,) * 2)
    assert "ERR" not in run(remind_days=0)[1]
    r, said = run("--allow-deletes", "21", str(dst), remind_days=7)
    assert r.returncode == 0 and len(list(dst.glob("f*"))) == 4 and not asked.exists() and not BM.sync_hold(job), (r, said)
    # most files changed
    for i in range(50):
        (src / f"g {i}.txt").write_text("one\n")
    assert run()[0].returncode == 0
    for i in range(40):
        (src / f"g {i}.txt").write_text("two and longer\n")
    r, said = run(change_mode="hold")
    assert r.returncode != 0 and (dst / "g 1.txt").read_text() == "one\n" and BM.sync_hold(job)["kind"] == "mirrorchanged", (r, said)
    r, said = run(change_mode="warn")
    assert r.returncode == 0 and "Most files of a mirror" in said and "40 of the 54" in said and (dst / "g 1.txt").read_text().startswith("two"), (r, said)
    kept = list((dst / ".backupmanager-kept").rglob("g 1.txt"))
    assert kept and kept[0].read_text() == "one\n"
    # only the number, when that's chosen; no limit at all stays no limit
    assert BM.adv_value({"max_delete": 0}, "max_delete_pct", {}) == 0 and BM.adv_value({"max_delete_pct": "50"}, "max_delete_pct", {}) == 50
    for f in src.glob("g*"):
        f.unlink()
    r, said = run(max_delete_pct=0, change_mode="off")
    assert r.returncode == 0 and len(list(dst.glob("f*"))) == 4 and not list(dst.glob("g*")), (r, said)


def test_kept_copies_make_room_oldest_first(tmp_path):
    """Upgrades: on a nearly full disk every kept copy went at once, also yesterday's. Now the oldest go first and the last 7 days stay — and 10% of
    a big disk isn't "nearly full"."""
    needs("rclone")
    b = tmp_path / "bin"
    b.mkdir()
    (b / "df").write_text(f'#!/bin/bash\nN=$(ls -d {tmp_path}/dst/.backupmanager-kept/20* 2>/dev/null | wc -l)\n'
                          f'echo "Avail Use%"; cat {tmp_path}/free 2>/dev/null | sed "s/N/$N/" | while read -r a u n; do (( n > 0 && N <= n )) && echo "900000000000 50%" || echo "$a $u"; done\n')
    (b / "df").chmod(0o755)
    import datetime
    job, src, dst, run = _mirror(tmp_path, n=3)
    kept = dst / ".backupmanager-kept"

    def fill():
        shutil.rmtree(kept, ignore_errors=True)
        for d in range(0, 14):
            (kept / f"{datetime.date.today() - datetime.timedelta(days=d)}_010101" / "x").mkdir(parents=True)
    env = {"PATH": f"{b}:{os.environ['PATH']}"}
    left = lambda: sorted(p.name[:10] for p in kept.iterdir())   # noqa: E731
    day = lambda d: str(datetime.date.today() - datetime.timedelta(days=d))   # noqa: E731
    sc = lambda **k: run(**k)[0]  # noqa: E731, F841
    body = BM.render_sync_script({"syncs": [job], "mounts": []}, job)
    assert 'export PATH="' in body

    def go(free, **k):
        fill()
        (tmp_path / "free").write_text(free + "\n")
        job.update(k)
        s = tmp_path / "t.sh"
        t = write_sync_script(BM, s, {"syncs": [job], "mounts": []}, job)
        s.write_text(t.replace('umask 022\n', f'export PATH="{b}:$PATH"\numask 022\n', 1))
        r = subprocess.run(["bash", str(s)], capture_output=True, text=True, env={**os.environ, **env}, timeout=120)
        assert r.returncode == 0, r
        return left()
    assert len(go("60000000000 95% 0")) == 14                               # (60 GB free: plenty)
    got = go("9000000000 95% 10")
    assert got[0] == day(9) and day(0) in got, got                          # (the oldest went, until there was room)
    got = go("9000000000 95% 0")
    assert got[0] == day(7) and len(got) == 8, got                          # (never the last 7 days)
    assert go("9000000000 95% 0", keep_low="clear") in ([], [day(0)])
    assert len(go("9000000000 95% 0", keep_low="never")) == 14


def test_restic_hold_ends_after_30_days_and_thins_after_three(tmp_path):
    """Upgrades: the backup set aside when many files vanish is kept 30 days (it was for ever); a folder that always loses many files is thinned again
    after three holds; it can be released from the app."""
    needs("restic")
    src = tmp_path / "s"
    src.mkdir()
    BM.ensure_sync_marker(str(src))
    pf = tmp_path / "pw"
    pf.write_text("pw\n")
    job = {"name": "hold30", "repo": str(tmp_path / "r"), "source": str(src), "sources": [str(src)], "password_file": str(pf), "schedule": "manual",
           "keep_daily": 1, "keep_weekly": 0, "keep_monthly": 0, "delete_alert": 10, "alert": "off"}
    st = {"restic_jobs": [job], "backup_jobs": [], "backrest_jobs": [], "syncs": [], "notify": {}}

    def run(*a):
        BM.generate_restic_backup_files(job, st)
        r = subprocess.run(["bash", str(BM.SCRIPTS_DIR / "restic-backup-hold30.sh"), *a], capture_output=True, text=True, timeout=240)
        assert r.returncode == 0, r.stdout[-2500:] + r.stderr[-800:]
        return r.stdout

    def snaps():
        r = subprocess.run(["restic", "-r", job["repo"], "snapshots", "--json"], env={**os.environ, "RESTIC_PASSWORD": "pw"}, capture_output=True, text=True)
        return json.loads(r.stdout)
    held = lambda: [x for x in snaps() if "bm-held" in (x.get("tags") or [])]  # noqa: E731

    def churn(k):
        for f in src.glob("*.dat"):
            f.unlink()
        for i in range(20):
            (src / f"{k}-{i}.dat").write_text(f"{k} {i}")
    churn(0)
    run()
    assert not BM.held_backups(job)
    for k in (1, 2, 3):
        churn(k)
        out = run()
        assert "set aside" in out, out[-1500:]
    until = [t for x in held() for t in x["tags"] if t.startswith("bm-until-")]
    day = (__import__("datetime").date.today() + __import__("datetime").timedelta(days=30)).strftime("%Y%m%d")
    assert len(held()) == 3 and set(until) == {f"bm-until-{day}"} and BM.held_backups(job)
    churn(4)
    out = run()
    assert "4th run in a row" in out and "thinned again" in out and len(held()) == 3, out[-1500:]
    # one whose day has passed is released by the next run; one without a day (from before) waits for you
    e = {**os.environ, "RESTIC_PASSWORD": "pw"}
    a, c = held()[0]["id"], held()[1]["id"]
    subprocess.run(["restic", "-r", job["repo"], "tag", "--remove", f"bm-until-{day}", "--add", "bm-until-20200101", a], env=e, check=True, capture_output=True)
    subprocess.run(["restic", "-r", job["repo"], "tag", "--remove", f"bm-until-{day}", c], env=e, check=True, capture_output=True)
    out = run()
    assert "Released in" in out and len(held()) == 2 and not any("bm-until-20200101" in (x.get("tags") or []) for x in snaps()), out[-1500:]
    out = run("--release-held")
    assert not held() and not BM.held_backups(job) and all(sorted(x["tags"]) == ["backupmanager", "hold30"] for x in snaps()), (out[-900:], [x["tags"] for x in snaps()])


@needs_root_owned_system      # (the ACL names 'nobody': no such account inside a user namespace)
def test_extra_details_survive_rsync_and_tar(tmp_path):
    """Upgrades: hard links, ACLs and extended attributes, when chosen."""
    if not all(shutil.which(x) for x in ("rsync", "setfacl", "setfattr")) or not BM.keeps_extra([str(tmp_path)]):
        pytest.skip("needs setfacl, setfattr and a Linux file system")
    job, src, dst, run = _mirror(tmp_path, n=2, tool="rsync", keep_extra=True)
    f = src / "f 000.txt"
    os.link(f, src / "hard")
    subprocess.run(["setfattr", "-n", "user.note", "-v", "hello", str(f)], check=True)
    subprocess.run(["setfacl", "-m", "u:nobody:r", str(f)], check=True)
    assert run()[0].returncode == 0
    look = lambda p: (os.getxattr(p, "user.note"), "nobody" in subprocess.run(["getfacl", str(p)], capture_output=True, text=True).stdout)  # noqa: E731
    assert look(dst / f.name) == (b"hello", True) and os.stat(dst / "hard").st_ino == os.stat(dst / f.name).st_ino
    t = {"name": "xt", "engine": "tar", "source": str(src), "sources": [str(src)], "repo": str(tmp_path / "bk"), "schedule": "manual", "keep_last": 3,
         "compression": "gzip", "keep_extra": True}
    (tmp_path / "bk").mkdir()
    BM.generate_engine_backup_files(t, {"restic_jobs": [], "backup_jobs": [t], "backrest_jobs": [], "syncs": [], "notify": {}})
    sc = BM.backup_script_path("tar", "xt")
    _run(sc)
    arch = next((tmp_path / "bk").glob("xt-*")).name
    (tmp_path / "out").mkdir()
    r = subprocess.run(["bash", str(sc), "--restore", arch, str(tmp_path / "out")], capture_output=True, text=True)
    assert r.returncode == 0 and look(tmp_path / "out/src" / f.name) == (b"hello", True), r


def test_almost_stopped_is_said_once_and_never_stopped(tmp_path):
    """Upgrades: a job that crawls (a few bytes a minute) looked busy for ever."""
    s = tmp_path / "w.sh"
    crawl = tmp_path / "crawl"
    crawl.write_text("#!/usr/bin/env python3\nimport time\nfor i in range(14):\n    open('/etc/hostname').read(); time.sleep(1)\nprint('finished')\n")
    crawl.chmod(0o755)
    s.write_text("#!/bin/bash\n" + BM.WATCHDOG_BASH + f'\nnotify_discord() {{ echo "$1 | $3" >> {tmp_path}/said; }}\nlog() {{ echo "$*" >> {tmp_path}/log; }}\n'
                 f'BM_WATCHDOG_TICK=1 BM_WATCHDOG_SECS=4\nbm_watchdog log\n{crawl}\n')
    r = subprocess.run(["bash", str(s)], capture_output=True, text=True, timeout=60)
    assert "finished" in r.stdout and (tmp_path / "said").read_text().count("almost stopped") == 1, (r, (tmp_path / "log").read_text() if (tmp_path / "log").exists() else "")


def test_root_runs_only_commands_you_agreed_to(tmp_path, monkeypatch):
    """Upgrades: a command in your settings went straight into root's script. Now it's shown first, and root's own file remembers what you agreed to."""
    files = {}
    monkeypatch.setattr(BM, "_sudo_install_file", lambda text, dest, mode: (files.__setitem__(str(dest), text), (True, ""))[1])
    monkeypatch.setattr(BM, "read_bytes_maybe_root", lambda p: files[p].encode() if p in files else None)
    monkeypatch.setattr(BM.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, "", ""))
    BM.ROOT_CMDS_OK.clear()
    job = {"id": "r1", "trigger": "cron-root", "source": "/a", "dest": "/b", "pre_steps": [{"type": "command", "command": "systemctl stop app"}]}
    ok, msg = BM.install_pre_hook("sync", job)
    assert not ok and "systemctl stop app" in msg and not files
    BM.ROOT_CMDS_OK.add((BM.job_stem("sync", job), "systemctl stop app"))
    ok, msg = BM.install_pre_hook("sync", job)
    text = next(iter(files.values()))
    assert ok and "systemctl stop app" in text
    BM.ROOT_CMDS_OK.clear()
    assert BM.install_pre_hook("sync", job)[0], "already running it: not asked again"
    job["pre_steps"].append({"type": "command", "command": "systemctl stop"})      # (a part of one agreed to isn't agreed to)
    assert BM.root_commands_new("sync", job) == ["systemctl stop"] and not BM.install_pre_hook("sync", job)[0]
    # a file from before this was asked, as it was written then
    p = next(iter(files))
    files[p] = "#!/usr/bin/env bash\nFAIL=0\necho \"$(date): running:\" 'systemctl stop app'\nbash -c 'systemctl stop app' || { echo \"    FAILED (exit $?)\"; FAIL=1; }\n"
    assert BM.root_commands_new("sync", job) == ["systemctl stop"]
    assert BM.root_commands_new("sync", {**job, "trigger": "manual"}) == []        # (yours, run as you)


@pytest.mark.parametrize("tool", ["rclone", "rsync"])
def test_one_yes_never_lets_the_other_through(tmp_path, tool):
    """Review of the upgrades, 3, 9, 11: approving the deletions of a mirror also copied 70 encrypted files over, unseen; "most files changed" came at
    every run; rsync's folders counted as files."""
    if not shutil.which(tool):
        pytest.skip(f"needs {tool}")
    job, src, dst, run = _mirror(tmp_path, n=100, tool=tool, change_mode="hold", max_delete=25)
    assert run()[0].returncode == 0
    files = sorted(src.glob("f*"))
    for f in files[:30]:
        f.unlink()
    for f in files[30:]:
        f.write_text("encrypted, and longer than before " * 3)
    r, _said = run()
    h = BM.sync_hold(job)
    assert r.returncode != 0 and (h["kind"], h["n"], h["changed"]) == ("deletes", 30, 70), h
    r, _said = run("--allow-deletes", "30", str(dst))             # (a yes to the deletions alone)
    h = BM.sync_hold(job)
    assert r.returncode != 0 and h["kind"] == "mirrorchanged" and len(list(dst.glob("f*"))) == 100 and "file 99" in (dst / "f 099.txt").read_text(), h
    r, _said = run("--allow-deletes", "30", str(dst), "70")       # (to both, as the window showed them)
    assert r.returncode == 0 and len(list(dst.glob("f*"))) == 70 and "encrypted" in (dst / "f 099.txt").read_text()
    # more vanished after you looked: held again with the new number, never through on the old yes
    for f in files[30:60]:
        f.unlink()
    r, _said = run("--allow-deletes", "5", str(dst), "0")
    h = BM.sync_hold(job)
    assert r.returncode != 0 and (h["kind"], h["n"]) == ("deletes", 30) and len(list(dst.glob("f*"))) == 70, h
    for f in files[30:60]:
        f.write_text("encrypted, and longer than before " * 3)
    assert run()[0].returncode == 0
    for k in range(3):      # (a folder that's always rewritten: said once)
        for f in files[30:]:
            f.write_text(f"night {k} " * (k + 9))
        r, said = run(change_mode="warn")
        assert r.returncode == 0 and ("Most files" in said) == (k == 0), (k, said)
    assert "Most files" not in run()[1]
    for f in files[30:]:
        f.write_text("again " * 40)
    assert "Most files" in run()[1], "after a normal run it's news again"
    if tool == "rsync":
        for i in range(12):
            (src / f"d{i}/empty").mkdir(parents=True)
            (src / f"d{i}/x").write_text("x")
        assert run()[0].returncode == 0
        for i in range(12):
            shutil.rmtree(src / f"d{i}")
        for f in files[30:50]:
            f.unlink()
        r, _said = run(max_delete_pct=25, max_delete="")
        assert r.returncode != 0 and "32 of the 82 files" in "".join(p.read_text(errors="replace") for p in Path(BM.sync_run_dirs(job)["log"]).glob("sync-*.log"))


@pytest.mark.parametrize("eng", ["restic", "borg", "kopia", "tar"])
def test_backup_jobs_stall_alert_and_message_for_real(home, eng, monkeypatch):
    """Reviews of the upgrades: the watchdog was started before there was a way to tell you; its fix then landed inside the Discord message's own
    text, so it never ran (a hung step was never stopped) and every message was broken. The real script: the message is read as Discord reads it."""
    if eng == "tar":
        needs("zstd")
    if not shutil.which(eng):
        pytest.skip(f"needs {eng}")
    tmp_path, src, pw = home
    said = _fake_discord(tmp_path, monkeypatch)
    monkeypatch.setattr(BM, "job_webhook_bash", lambda *a: '"https://example.invalid/hook"')
    (tmp_path / "repo").mkdir()
    job = {**_job(tmp_path, src, pw, repo=str(tmp_path / "repo") if eng in ("tar", "kopia") else str(tmp_path / "new")), "name": f"stall-{eng}", "engine": eng}
    st = {"restic_jobs": [], "backup_jobs": [], "backrest_jobs": [], "syncs": [], "notify": {}}
    (BM.generate_restic_backup_files if eng == "restic" else BM.generate_engine_backup_files)(job, st)
    sc = BM.backup_script_path(eng, job["name"])
    # (a program that crawls, in the place of a step: at the very end of the script's own set-up)
    crawl = tmp_path / "crawl"
    crawl.write_text("#!/usr/bin/env python3\nimport time\nfor i in range(36):\n    open('/etc/hostname').read(); time.sleep(1)\n")
    crawl.chmod(0o755)
    line = next(x for x in sc.read_text().splitlines() if x.startswith("bm_watchdog log_line"))
    sc.write_text(sc.read_text().replace(line, line + f"\n{crawl}", 1))
    r = subprocess.run(["bash", str(sc)], capture_output=True, text=True, timeout=200, env={**os.environ, "BM_WATCHDOG_TICK": "1", "BM_WATCHDOG_SECS": "12"})
    # (4 seconds was too short for restic itself on a busy computer, 2026-12-20: rightly called stuck, and the run failed)
    msgs = said()                      # (json.loads of what was posted: a broken message fails here)
    assert r.returncode == 0 and any("almost stopped moving" in t for t, _d in msgs), (r.stdout[-900:], r.stderr[-400:], msgs)
    assert len(msgs) >= 2, "and the run's own result"


def test_kept_copies_on_a_server_one_login(tmp_path):
    """Review of the upgrades, 10: making room on an SSH server logged in twice per day of keeping, and said copies had gone when none had."""
    b = tmp_path / "bin"
    b.mkdir()
    (b / "ssh").write_text(f'#!/bin/bash\necho x >> {tmp_path}/logins\nwhile [[ "$1" == -* ]]; do shift 2; done\nshift\ncd {tmp_path}; exec bash -c "$*"\n')
    (b / "df").write_text('#!/bin/bash\necho "Filesystem 1024-blocks Used Available Capacity Mounted on"\necho "/dev/my disk 100000000 97000000 3000000 97% /srv/a b"\n')
    for f in b.iterdir():
        f.chmod(0o755)
    import datetime
    body = BM.render_sync_script({"syncs": [], "mounts": []}, {"id": "srv", "source": "/a", "dest": "me@nas:/x", "tool": "rsync", "mode": "oneway", "trigger": "manual"})
    fn = body[body.index('KEEP_DAYS="'):body.index("bm_keep_setup() {")]
    k = tmp_path / "back up/.backupmanager-kept"
    for d in range(12):
        (k / f"{datetime.date.today() - datetime.timedelta(days=d)}_010101").mkdir(parents=True)
    (k / "2020-01-01_010101-abcdef").mkdir()          # (another job's)
    (k / "notes").mkdir()
    sc = 'JOB_ID=srv; BISYNC_STATE_DIR=/tmp; log_msg() { echo "LOG $*"; }\n' + fn + f'\nKEEP_DAYS=30\nbm_kept_make_room "back up/.backupmanager-kept" me@nas\n'
    r = subprocess.run(["bash", "-c", sc], capture_output=True, text=True, env={**os.environ, "PATH": f"{b}:{os.environ['PATH']}"})
    left = sorted(p.name for p in k.iterdir())
    assert len(left) == 10 and "notes" in left and "2020-01-01_010101-abcdef" in left and "4 of the oldest" in r.stdout, (r, left)
    assert len((tmp_path / "logins").read_text().split()) == 2
    r = subprocess.run(["bash", "-c", sc], capture_output=True, text=True, env={**os.environ, "PATH": f"{b}:{os.environ['PATH']}"})
    assert "LOG" not in r.stdout, r.stdout


def test_restic_release_by_hand_leaves_nothing(tmp_path):
    """Review of the upgrades, 8, 13: a hold taken off by hand left its day behind, and restic kept that snapshot for ever; the menu still offered it."""
    if not shutil.which("restic"):
        pytest.skip("needs restic")
    src = tmp_path / "s"
    src.mkdir()
    (src / "a").write_text("a")
    BM.ensure_sync_marker(str(src))
    pf = tmp_path / "pw"
    pf.write_text("pw\n")
    job = {"name": "byhand", "repo": str(tmp_path / "r"), "source": str(src), "sources": [str(src)], "password_file": str(pf), "schedule": "manual",
           "keep_daily": 1, "keep_weekly": 0, "keep_monthly": 0, "alert": "off"}
    BM.generate_restic_backup_files(job, {"restic_jobs": [job], "backup_jobs": [], "backrest_jobs": [], "syncs": [], "notify": {}})
    sc = ["bash", str(BM.SCRIPTS_DIR / "restic-backup-byhand.sh")]
    e = {**os.environ, "RESTIC_PASSWORD": "pw", "RESTIC_REPOSITORY": job["repo"]}
    tags = lambda: [sorted(x["tags"]) for x in json.loads(subprocess.run(["restic", "snapshots", "--json"], env=e, capture_output=True, text=True).stdout)]  # noqa: E731
    subprocess.run(sc, check=True, capture_output=True)
    subprocess.run(["restic", "tag", "--add", "bm-until-20990101", "--add", "bm-until-20980101", "latest"], env=e, check=True, capture_output=True)
    (BM.RESTIC_LOGS_DIR / ".byhand.held").write_text("")
    r = subprocess.run(sc, capture_output=True, text=True)
    assert r.returncode == 0 and all(t == ["backupmanager", "byhand"] for t in tags()) and len(tags()) == 1, (tags(), r.stdout[-900:])
    assert not BM.held_backups(job)
    subprocess.run(["restic", "tag", "--add", "bm-held", "latest"], env=e, check=True, capture_output=True)      # (from before: no day on it)
    (BM.RESTIC_LOGS_DIR / ".byhand.held").write_text("")
    assert subprocess.run(sc, capture_output=True).returncode == 0 and BM.held_backups(job) and any("bm-held" in t for t in tags())


def test_a_yes_is_for_one_destination(tmp_path):
    """Second review, 2, 3, 6: a yes for one place let the replaced files into the others too; what would be deleted at the same time wasn't named; a
    busy folder never got its yes through."""
    if not shutil.which("rsync"):
        pytest.skip("needs rsync")
    job, src, dst, run = _mirror(tmp_path, n=60, tool="rsync", change_mode="hold")
    dst2 = tmp_path / "dst2"
    dst2.mkdir()
    BM.ensure_sync_marker(str(dst2))
    BM.set_sync_dests(job, [str(dst), str(dst2)])
    assert run()[0].returncode == 0
    for f in src.glob("f*"):
        f.write_text("encrypted and longer " * 4)
    for i in range(3):
        next(src.glob("f*")).unlink()
    assert run()[0].returncode != 0
    h = BM.sync_hold(job)
    assert h["kind"] == "mirrorchanged" and h["gone"] == 3 and h["changed"] == 57, h
    (src / "f 030.txt").write_text("one more edit meanwhile")
    run("--allow-deletes", "3", str(dst), "50")                  # (57 now, 50 shown: a busy folder)
    # nothing was to be deleted when you looked: not one file goes on that yes
    r, _said = run("--allow-deletes", "none", str(dst2), "80")
    assert r.returncode != 0 and len(list(dst2.glob("f*"))) == 60 and "deletes 3" in "".join(
        p.read_text() for p in Path(BM.sync_run_dirs(job)["status"]).glob(f"{job['id']}.held.*"))
    new = lambda d: sum("file" not in p.read_text() for p in d.glob("f*"))  # noqa: E731
    assert new(dst) == 57 and new(dst2) == 0, (new(dst), new(dst2))
    assert BM.sync_hold(job)["dest"] == str(dst2)


def test_held_note_per_destination(tmp_path):
    """Second review, 9, 10: the menu's entry stayed with a switched-off destination; a df that says nothing read as a full disk."""
    job = {"name": "hn", "repo": "/r/a", "source": "/tmp", "sources": ["/tmp"], "password_file": "/tmp/p", "schedule": "manual"}
    BM.generate_restic_backup_files(job, {"restic_jobs": [job], "backup_jobs": [], "backrest_jobs": [], "syncs": [], "notify": {}})
    t = BM.backup_script_path("restic", "hn").read_text()
    fn = t[t.index("held_note() {"):t.index("\n}\n", t.index("held_note() {")) + 3]
    run = lambda c: subprocess.run(["bash", "-c", f"HELD_F={tmp_path}/h\n{fn}{c}"], check=True)  # noqa: E731
    run("held_note a 1; held_note b 1; held_note a 1; held_note a 0")
    assert len((tmp_path / "h").read_text().split()) == 1
    run("held_note b 0; held_note c 0")
    # released by hand: a destination the job no longer has goes from the list, a switched-off one is named
    if shutil.which("restic"):
        src = tmp_path / "s"
        src.mkdir()
        (src / "a").write_text("a")
        BM.ensure_sync_marker(str(src))
        pf = tmp_path / "pw"
        pf.write_text("pw\n")
        two = {**job, "repo": str(tmp_path / "ra"), "source": str(src), "sources": [str(src)], "password_file": str(pf), "alert": "off",
               "extra_repos": [{"repo": str(tmp_path / "rb"), "password_file": str(pf)}]}
        gen = lambda: BM.generate_restic_backup_files(two, {"restic_jobs": [two], "backup_jobs": [], "backrest_jobs": [], "syncs": [], "notify": {}})  # noqa: E731
        gen()
        sc = ["bash", str(BM.backup_script_path("restic", "hn"))]
        subprocess.run(sc, check=True, capture_output=True)
        note, idn = BM.RESTIC_LOGS_DIR / ".hn.held", lambda r: hashlib.md5(str(r).encode()).hexdigest()[:12]
        note.write_text(f"{idn('/gone')}\n{idn(tmp_path / 'rb')}\n")
        two["extra_repos"][0]["disabled"] = True
        gen()
        r = subprocess.run([*sc, "--release-held"], capture_output=True, text=True)
        assert r.returncode == 1 and "switched off" in r.stdout and note.read_text().split() == [idn(tmp_path / "rb")], r
        two["extra_repos"][0]["disabled"] = False
        gen()
        r = subprocess.run([*sc, "--release-held"], capture_output=True, text=True)
        assert r.returncode == 0 and not note.exists(), r
        for x in (src, tmp_path / "ra", tmp_path / "rb"):
            shutil.rmtree(x)
        pf.unlink()
    assert not (tmp_path / "h").exists() and not list(tmp_path.iterdir())
    body = BM.render_sync_script({"syncs": [], "mounts": []}, {"id": "x", "source": "/a", "dest": "/b", "mode": "oneway", "trigger": "manual"})
    awk = next(x for x in body.splitlines() if "exit !r" in x).split("tail -n 1 | ")[1].split(" || break")[0]
    for line, want in (("", 1), ("100 97 3000 97%", 0), ("100 102 -5 102%", 0), ("100 50 99999999 50%", 1)):
        assert subprocess.run(["sh", "-c", awk], input=line, text=True).returncode == want, line


def test_tar_names_the_program_that_is_missing(home, monkeypatch):
    """Going through the tests again, 2026-12-16: without zstd a tar job asked "is the destination full or read-only?"."""
    tmp_path, src, pw = home
    (tmp_path / "t").mkdir()
    job = {**_job(tmp_path, src, pw, repo=str(tmp_path / "t")), "engine": "tar", "name": "nozstd", "keep_last": 2, "alert": "off"}
    BM.generate_engine_backup_files(job, {"restic_jobs": [], "backup_jobs": [job], "backrest_jobs": [], "syncs": [], "notify": {}})
    sc = BM.backup_script_path("tar", "nozstd")
    sc.write_text(sc.read_text().replace("zstd -T0 -q -c", "zstd-that-isnt-here -c"))
    r = subprocess.run(["bash", str(sc)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 1 and "zstd-that-isnt-here isn't installed here" in r.stdout and "read-only?" not in r.stdout, r.stdout
    assert not list((tmp_path / "t").glob("nozstd-*"))


# ── Helper files (2026-12-18): a restic job's folders and excludes live in files beside its script, read as written ──
def _restic_awkward_job(tmp_path, pw):
    """Every AWKWARD name as a folder to back up, and as a file left out by its full path (written the way the app
    writes one: path_as_exclude) beside a look-alike that must stay in."""
    from test_helper_files import AWKWARD
    base = tmp_path / "aw"
    srcs, gone, kept = [], [], []
    for i, n in enumerate(AWKWARD):
        d = base / n.lstrip("/")
        d.mkdir(parents=True, exist_ok=True)
        assert BM.ensure_sync_marker(str(d))[0]
        (d / "f.txt").write_text(f"folder {i}\n")
        srcs.append(str(d))
    plain = base / "plain"
    plain.mkdir()
    assert BM.ensure_sync_marker(str(plain))[0]
    decoys = {" leading and trailing ": "leading and trailing", "star*?[x]": "starZZx", "back\\slash": "backslash",
              "#not a comment": "not a comment", "$HOME and $(date)": "HOME and x"}
    excl = []
    for n in AWKWARD:
        name = n.split("/")[-1]
        (plain / name).write_text("left out\n")
        gone.append(plain / name)
        excl.append(BM.path_as_exclude("restic", str(plain / name)))
        if name in decoys:
            (plain / decoys[name]).write_text("stays\n")
            kept.append(plain / decoys[name])
    (plain / "junk.tmp").write_text("a pattern still works\n")
    gone.append(plain / "junk.tmp")
    srcs.append(str(plain))
    job = {"name": "awk", "source": srcs[0], "sources": srcs, "password_file": str(pw), "repo": str(tmp_path / "awkrepo"),
           "excludes": BM.excl_text(excl + ["*.tmp"]), "keep_daily": 7, "keep_weekly": 4, "keep_monthly": 6, "schedule": "daily"}
    return job, base, gone, kept


def test_restic_job_reads_awkward_folders_and_excludes_from_its_helper_files(home):
    needs("restic")
    tmp_path, _src, pw = home
    job, base, gone, kept = _restic_awkward_job(tmp_path, pw)
    st = {"restic_jobs": [job], "backup_jobs": [], "backrest_jobs": [], "syncs": []}
    ok, msg = BM.generate_restic_backup_files(job, st)
    assert ok, msg
    script = BM.SCRIPTS_DIR / "restic-backup-awk.sh"
    text = script.read_text()
    srcf, exf = BM.helper_path(script, "sources"), BM.helper_path(script, "excludes")
    # the lists are in the files, exactly, in the job's order — and no folder name is in the script any more
    assert srcf.read_bytes().decode("utf-8", "surrogateescape").split("\n")[:-1] == job["sources"]
    assert exf.read_text().split("\n")[:-1] == BM.excl_list(job["excludes"])
    assert (srcf.stat().st_mode & 0o777) == 0o600 and (script.stat().st_mode & 0o777) == 0o700
    assert "Photos (2024)" not in text and "star*?[x]" not in text and "--files-from-verbatim" in text
    assert "--files-from " not in text
    _run(script)
    env = {**os.environ, "RESTIC_REPOSITORY": job["repo"], "RESTIC_PASSWORD_FILE": str(pw)}
    snaps = json.loads(subprocess.run(["restic", "snapshots", "--json"], env=env, capture_output=True, text=True, timeout=120).stdout)
    assert len(snaps) == 1 and sorted(snaps[0]["paths"]) == sorted(job["sources"])
    out = tmp_path / "restored"
    r = subprocess.run(["restic", "restore", "latest", "--target", str(out)], env=env, capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stderr
    own = (".sync", BM.CRUMB_NAME)
    want = sorted(p.relative_to(base) for p in base.rglob("*") if p.is_file() and p.name not in own and p not in gone)
    back = out / str(base).lstrip("/")
    got = sorted(p.relative_to(back) for p in back.rglob("*") if p.is_file())
    assert got == want, (set(got) ^ set(want))
    for rel in want:
        assert (back / rel).read_bytes() == (base / rel).read_bytes(), rel
    assert all((back / p.relative_to(base)).exists() for p in kept)         # (the look-alikes: not left out by a pattern)


def test_restic_job_stops_when_its_list_is_missing_or_changed_by_hand(home):
    needs("restic")
    tmp_path, src, pw = home
    job = _job(tmp_path, src, pw, repo=str(tmp_path / "repo"))
    st = {"restic_jobs": [job], "backup_jobs": [], "backrest_jobs": [], "syncs": []}
    assert BM.generate_restic_backup_files(job, st)[0]
    script = BM.SCRIPTS_DIR / "restic-backup-home.sh"
    env = {**os.environ, "RESTIC_REPOSITORY": str(tmp_path / "repo"), "RESTIC_PASSWORD_FILE": str(pw)}
    for kind, change in (("sources", None), ("excludes", None), ("sources", ""), ("sources", f"{src}\n{tmp_path}\n")):
        f = BM.helper_path(script, kind)
        keep = f.read_bytes()
        f.unlink() if change is None else f.write_text(change)
        r = subprocess.run(["bash", str(script)], capture_output=True, text=True, timeout=120, env={**os.environ, "BM_MANUAL": "1"})
        assert r.returncode == 1 and "ABORTED: nothing backed up" in r.stdout, (kind, change, r.stdout[-1500:])
        assert ("missing" if change is None else "empty" if change == "" else "doesn't match") in r.stdout
        f.write_bytes(keep)
    assert not (tmp_path / "repo").exists()                     # (nothing was backed up, nor a repository made)
    # its backups can still be listed and restored without them
    _run(script)
    for kind in BM.RESTIC_HELPER_KINDS:
        BM.helper_path(script, kind).unlink()
    r = subprocess.run(["bash", str(script), "--snapshots"], capture_output=True, text=True, timeout=120, env=env)
    assert r.returncode == 0 and "home" in r.stdout, r.stdout + r.stderr


def test_restic_job_fails_when_a_folder_goes_away_just_before_the_backup(home):
    """restic says "does not exist, skipping" and ends with 0: each folder is looked at first."""
    needs("restic")
    tmp_path, src, pw = home
    other = tmp_path / "other"
    other.mkdir()
    (other / "x").write_text("x\n")
    assert BM.ensure_sync_marker(str(other))[0]
    job = _job(tmp_path, src, pw, repo=str(tmp_path / "repo"), sources=[str(src), str(other)])
    st = {"restic_jobs": [job], "backup_jobs": [], "backrest_jobs": [], "syncs": []}
    assert BM.generate_restic_backup_files(job, st)[0]
    script = BM.SCRIPTS_DIR / "restic-backup-home.sh"
    t = script.read_text()
    cut = "        GONE_NOW=(); "
    assert t.count(cut) == 1
    script.write_text(t.replace(cut, f"        rm -rf -- {shlex_quote(str(other))}\n" + cut))    # (it goes after bm_sources looked)
    r = subprocess.run(["bash", str(script)], capture_output=True, text=True, timeout=300, env={**os.environ, "BM_MANUAL": "1"})
    assert r.returncode != 0 and "went away just before the backup" in r.stdout, r.stdout[-2000:]
    env = {**os.environ, "RESTIC_REPOSITORY": str(tmp_path / "repo"), "RESTIC_PASSWORD_FILE": str(pw)}
    snaps = subprocess.run(["restic", "snapshots", "--json"], env=env, capture_output=True, text=True, timeout=120).stdout
    assert json.loads(snaps or "[]") == []                       # (no snapshot that silently lacks a folder)


def shlex_quote(s: str) -> str:
    import shlex
    return shlex.quote(s)
