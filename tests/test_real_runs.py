"""Real runs: each engine's GENERATED job script, run for real against a local repository (restic, borg, tar, kopia
when installed), then its backups listed and restored and compared with the source; a sync job's script with real
rclone (local folders). The other tests mostly check what the scripts say — these check what they do.

Nothing here touches the real system: HOME is the throw-away one conftest.py made, every repository and folder is
inside it, and the app's own calls to systemctl are replaced (the scripts are run by hand, as their timers would)."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from conftest import load_bm

BM = load_bm()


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
    r = subprocess.run(["bash", str(script)], capture_output=True, text=True, timeout=timeout,
                       env={**os.environ, "HOME": os.environ["HOME"]})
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
    _run(script)                                                   # second run: a new snapshot
    env = {**os.environ, "RESTIC_REPOSITORY": str(repo), "RESTIC_PASSWORD_FILE": str(pw)}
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


def test_tar_job_script_writes_a_complete_archive(home):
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
