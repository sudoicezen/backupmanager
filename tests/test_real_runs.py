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
        assert not {x for x in set(os.listdir("/tmp")) - before if x.startswith("tmp")}   # (nothing unpacked there)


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


@pytest.mark.parametrize("method", ["backup", "sync"])
def test_guest_push_round_trip_through_real_sshd(tmp_path, method):
    """🏠 Back up someone else here (2026.12.10.176), for real: a private sshd (run as you, on a free local port, with
    its own host key — never the system's), the app's own restricted key line (forced command: borg serve
    --append-only --restrict-to-path / rrsync), and the generated client script run as "their" computer would. Checks
    the push arrives (and restores), and that the key can do nothing else: no shell command, no other folder."""
    import socket
    sshd = shutil.which("sshd") or ("/usr/sbin/sshd" if os.path.exists("/usr/sbin/sshd") else None)
    tool = "borg" if method == "backup" else "rsync"
    if not sshd or not shutil.which(tool) or not shutil.which("ssh-keygen") or \
            (method == "sync" and not shutil.which("rrsync")):
        pytest.skip(f"sshd / {tool} / rrsync not installed")
    me = os.environ.get("USER") or __import__("getpass").getuser()
    srv = tmp_path / "server"
    srv.mkdir()
    data = srv / "guest-data"
    data.mkdir(mode=0o700)
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(srv / "hostkey")], check=True)
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(srv / "guestkey")], check=True)
    # (the key line written by the setup script's OWN lines, run in bash — not rebuilt here)
    snippet = BM.hfo_key_write_bash(method, str(data), (srv / "guestkey.pub").read_text(), "guest1")
    subprocess.run(["bash", "-c", f'set -e; KEYFILE={srv / "authorized_keys"}; RR={shutil.which("rrsync") or ""}\n'
                    + snippet], check=True)
    (srv / "authorized_keys").chmod(0o600)
    assert (srv / "authorized_keys").read_text().count("\n") == 1
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    cfg = srv / "sshd_config"
    cfg.write_text(f"Port {port}\nListenAddress 127.0.0.1\nHostKey {srv / 'hostkey'}\n"
                   f"AuthorizedKeysFile {srv / 'authorized_keys'}\nPidFile {srv / 'sshd.pid'}\nUsePAM no\n"
                   "StrictModes no\nPasswordAuthentication no\nKbdInteractiveAuthentication no\n")
    proc = subprocess.Popen([sshd, "-D", "-e", "-f", str(cfg)], stderr=subprocess.PIPE, text=True)
    try:
        import time
        for _ in range(50):
            with socket.socket() as s:
                if s.connect_ex(("127.0.0.1", port)) == 0:
                    break
            time.sleep(0.1)
        g = {"name": "guest1", "path": str(data), "method": method, "address": "127.0.0.1", "port": str(port),
             "server_name": "homeserver"}
        hk = " ".join((srv / "hostkey.pub").read_text().split()[:2])
        script = BM.hfo_client_sh(g, (srv / "guestkey").read_text(), f"[127.0.0.1]:{port} {hk}")
        script = script.replace(f"ACCT={BM.hfo_account('guest1')}", f"ACCT={me}").replace(
            f"{BM.hfo_account('guest1')}@127.0.0.1", f"{me}@127.0.0.1")   # (this sshd lets in only you)
        client = tmp_path / "their-home"
        (client / "Documents" / "sub dir").mkdir(parents=True)
        (client / "Documents" / "a.txt").write_text("hello\n")
        (client / "Documents" / "sub dir" / "b.bin").write_bytes(os.urandom(100_000))
        fake = tmp_path / "fakebin"
        fake.mkdir()
        (fake / "systemctl").write_text("#!/bin/sh\nexit 0\n")   # (their timer: never the real session's)
        (fake / "systemctl").chmod(0o755)
        (tmp_path / "client.sh").write_text(script)
        env = {**os.environ, "HOME": str(client), "XDG_CONFIG_HOME": str(client / ".config"),
               "PATH": f"{fake}:{os.environ['PATH']}"}
        r = subprocess.run(["bash", str(tmp_path / "client.sh"), str(client / "Documents")], env=env,
                           capture_output=True, text=True, timeout=300)
        assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
        d = client / ".config" / "backupmanager-push" / "guest1-to-homeserver"
        key_opts = ["ssh", "-i", str(d / "key"), "-o", "IdentitiesOnly=yes", "-o",
                    f"UserKnownHostsFile={d / 'known_hosts'}", "-o", "StrictHostKeyChecking=yes", "-o",
                    "BatchMode=yes", "-p", str(port), f"{me}@127.0.0.1"]
        if method == "backup":
            benv = {**env, "BORG_RSH": " ".join(key_opts[:-1]), "BORG_PASSCOMMAND": f"cat {d / 'password'}"}
            target = f"ssh://{me}@127.0.0.1:{port}{data}"
            names = subprocess.run(["borg", "list", "--short", target], env=benv, capture_output=True, text=True,
                                   timeout=120)
            assert names.returncode == 0 and names.stdout.strip(), names.stderr
            out = tmp_path / "restored"
            out.mkdir()
            r2 = subprocess.run(["borg", "extract", f"{target}::{names.stdout.split()[-1]}"], cwd=out, env=benv,
                                capture_output=True, text=True, timeout=300)
            assert r2.returncode == 0, r2.stderr
            assert (out / str(client / "Documents" / "a.txt").lstrip("/")).read_text() == "hello\n"
            # the key can't make a repository anywhere else
            other = subprocess.run(["borg", "init", "-e", "none", f"ssh://{me}@127.0.0.1:{port}{srv}/elsewhere"],
                                   env=benv, capture_output=True, text=True, timeout=120)
            assert other.returncode != 0 and not (srv / "elsewhere").exists()
        else:
            assert (data / "Documents" / "a.txt").read_text() == "hello\n"
            assert (data / "Documents" / "sub dir" / "b.bin").read_bytes() == \
                (client / "Documents" / "sub dir" / "b.bin").read_bytes()
            # the key can't reach outside its folder
            esc = subprocess.run(["rsync", "-a", "-e", " ".join(key_opts[:-1]), str(client / "Documents") + "/",
                                  f"{me}@127.0.0.1:../escaped/"], capture_output=True, text=True, timeout=60)
            assert esc.returncode != 0 and not (srv / "escaped").exists()
        # no shell: whatever is asked, only the forced command runs
        shell = subprocess.run(key_opts + ["cat /etc/hostname; echo BM-SHELL-RAN"], capture_output=True, text=True,
                               timeout=60, stdin=subprocess.DEVNULL)
        assert "BM-SHELL-RAN" not in shell.stdout
    finally:
        proc.terminate()
        proc.wait(timeout=10)
        proc.stderr.close()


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
        script = (f'set -u\nRUN_LOG=/dev/stdout\nENV_FILES=({BM.shlex.quote(str(a))} {BM.shlex.quote(str(b))})\n'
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
    env = {**os.environ, "HOME": os.environ["HOME"]}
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
