"""Round 9, a repository's password: one shared function behind both windows. Run with the real tools in throw-away folders."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from conftest import SECRET_MARK, load_bm, write_state
from test_screens import close_popups

BM = load_bm()
pytestmark = pytest.mark.filterwarnings("ignore")
OLD, NEW = SECRET_MARK + "-old", SECRET_MARK + "-new"
ENGINES = ["restic", "borg", "kopia"]


class World:
    """Jobs on two repositories, and what opens them."""
    def __init__(self, engine: str, top: Path):
        self.engine, self.top, self.secrets = engine, top, top / "settings" / "restic-secrets"
        self.one, self.two = str(top / "one"), str(top / "two")

    def job(self, name: str, repo: str, pf, **more) -> dict:
        (self.top / "data").mkdir(exist_ok=True)
        return {"name": name, "engine": self.engine, "repo": repo, "password_file": str(pf), "source": str(self.top / "data"),
                "sources": [str(self.top / "data")], "excludes": "", "schedule": "manual", "keep_daily": 7, "keep_weekly": 4,
                "keep_monthly": 6, "keep_last": 3, **more}

    def state(self, *jobs, **more) -> dict:
        return {"restic_jobs" if self.engine == "restic" else "backup_jobs": list(jobs), **more}

    def env(self, password: str, n: int = 0, config="") -> dict:
        return {**os.environ, "RESTIC_PASSWORD": password, "BORG_PASSPHRASE": password, "KOPIA_PASSWORD": password, "KOPIA_CHECK_FOR_UPDATES": "false",
                "KOPIA_CONFIG_PATH": str(config or self.top / f"probe{n}" / "k.config"), "KOPIA_CACHE_DIRECTORY": str(self.top / f"probe{n}" / "c"),
                "BORG_BASE_DIR": str(self.top / f"probe{n}" / "borg"),
                "BORG_RELOCATED_REPO_ACCESS_IS_OK": "yes", "BORG_UNKNOWN_UNENCRYPTED_REPO_ACCESS_IS_OK": "yes"}

    def make(self, repo: str, password: str = OLD) -> None:
        cmd = {"restic": ["restic", "-r", repo, "init"], "borg": ["borg", "init", "-e", "repokey", repo],
               "kopia": ["kopia", "repository", "create", "filesystem", "--path", repo, "--no-persist-credentials"]}[self.engine]
        World._n += 1      # (Kopia: a connection and a cache of its own for each look)
        subprocess.run(cmd, env=self.env(password, World._n), check=True, capture_output=True)

    def connect(self, job: dict) -> None:
        """Kopia: the job's own connection, as its runs make it."""
        for r in BM.restic_repos(job) if self.engine == "kopia" else []:
            cfg = BM.kopia_config_path(job, r["repo"])
            cfg.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(["kopia", "repository", "connect", "filesystem", "--path", r["repo"], "--no-persist-credentials"],
                           env={**self.env(OLD, 0, cfg), "KOPIA_CACHE_DIRECTORY": str(cfg) + ".cache"}, check=True, capture_output=True)

    _n = 0

    def opens_now(self, repo: str, password: str, known: dict) -> bool:
        """opens(), asked once per state of what the password opens."""
        files = {"restic": "keys/*", "borg": "config", "kopia": "kopia.repository*"}[self.engine]
        key = (password, *(f.read_bytes() for f in sorted(Path(repo).glob(files))))
        if key not in known:
            known[key] = self.opens(repo, password)
        return known[key]

    def opens(self, repo: str, password: str) -> bool:
        World._n += 1
        cmd = {"restic": ["restic", "-r", repo, "cat", "config"], "borg": ["borg", "info", repo],
               "kopia": ["kopia", "repository", "connect", "filesystem", "--path", repo, "--no-persist-credentials"]}[self.engine]
        return subprocess.run(cmd, env=self.env(password, World._n), capture_output=True).returncode == 0

    def place(self, job: dict, i: int = 1) -> dict:
        app = BM.BackupManagerApp()
        app.state = {}
        return app._restic_ctx_for_job(job, i) if self.engine == "restic" else app._engine_ctx(self.engine, job, i)

    def change(self, state: dict, job: dict, action: str = "passwd", new: str = NEW, i: int = 1) -> dict:
        return BM.repo_password_change(state, self.engine, self.place(job, i), action, new, job["name"])

    def left(self) -> list[Path]:
        return list(self.secrets.glob("new-password-*"))


@pytest.fixture(params=ENGINES)
def world(request, tmp_path, monkeypatch):
    if not shutil.which(request.param):
        pytest.skip(f"{request.param} isn't installed")
    return _world(request.param, tmp_path, monkeypatch)


@pytest.fixture()
def rworld(tmp_path, monkeypatch):
    if not shutil.which("restic"):
        pytest.skip("restic isn't installed")
    return _world("restic", tmp_path, monkeypatch)


def _world(engine, tmp_path, monkeypatch) -> World:
    w = World(engine, tmp_path)
    w.secrets.mkdir(parents=True, mode=0o700)
    monkeypatch.setenv("RESTIC_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("BORG_BASE_DIR", str(tmp_path / "borg"))
    monkeypatch.setattr(BM, "CONFIG_DIR", tmp_path / "settings")
    monkeypatch.setattr(BM, "STATE_FILE", tmp_path / "settings" / "state.json")
    monkeypatch.setattr(BM, "ACTIVITY_LOG", tmp_path / "settings" / "activity.log")
    monkeypatch.setattr(BM, "RESTIC_SECRETS_DIR", w.secrets)
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a, **k: (True, ""))
    w.make(w.one)
    w.make(w.two)
    return w


def _file(p: Path, text: str = OLD + "\n") -> Path:
    p.write_text(text)
    p.chmod(0o600)
    return p


def _pw(path) -> str:
    return Path(path).read_text().strip()


def _root(monkeypatch, tmp_path) -> Path:
    """Root's folder for plans, in the test's own; what goes to root by "sudo -n" runs as you ("no-sudo" there: it wants the password)."""
    folder, real = tmp_path / "root-secrets", BM._run_quiet
    folder.mkdir(mode=0o700)

    def run(cmd, *a, **k):
        if cmd[:2] != ["sudo", "-n"]:
            return real(cmd, *a, **k)
        assert SECRET_MARK not in " ".join(cmd)
        return (1, "sudo: a password is required") if (tmp_path / "no-sudo").exists() else real(cmd[2:], *a, **k)
    monkeypatch.setattr(BM, "_run_quiet", run)
    monkeypatch.setattr(BM, "_sudo_install_bytes", lambda data, dest, mode, keep_bak="": (bool(Path(dest).write_bytes(data)), ""))
    monkeypatch.setattr(BM, "BR_SECRET_DIR", folder)
    return folder


# ----- the same file used by another destination, another job, an encrypted tar job; one repository written two ways -----
@pytest.mark.parametrize("sharer", ["destination", "job", "tar"])
def test_a_shared_password_file_still_opens_the_other_backup(world, sharer):
    w = world
    pf, mine = _file(w.secrets / "shared.pass"), _file(w.top / "second.pass")
    a, c = w.job("a", w.one, pf), w.job("c", w.one + "/", f"{w.top}/../{w.top.name}/second.pass")
    others = []
    if sharer == "destination":
        a["extra_repos"] = [{"repo": w.two, "password_file": str(pf)}]
    elif sharer == "job":
        others = [w.job("b", w.two, pf)]
    st = w.state(a, c, *others)
    if sharer == "tar":
        st.setdefault("backup_jobs", []).append(w.job("t", w.two, pf, engine="tar", encrypt=True))
    w.connect(a)
    w.connect(c)
    res = w.change(st, a)
    assert res["ok"] and not res["failed"] and not res["kept"] and not w.left(), res
    assert _pw(pf) == OLD and w.opens(w.two, _pw(pf))                        # the other backup: as it was
    assert a["password_file"] != str(pf) and _pw(a["password_file"]) == NEW and w.opens(w.one, NEW) and not w.opens(w.one, OLD)
    assert os.stat(a["password_file"]).st_mode & 0o077 == 0
    script = BM.SCRIPTS_DIR / "restic-backup-a.sh" if w.engine == "restic" else BM.backup_script_path(w.engine, "a")
    # (Borg reads its password files from a list beside the script since the helper files: 2026-12-18)
    assert a["password_file"] in script.read_text() + (BM.helper_path(script, "passfiles").read_text() if w.engine != "restic" else "")
    if sharer == "destination":
        assert a["extra_repos"][0]["password_file"] == str(pf)
    assert a["password_file"] in BM.STATE_FILE.read_text()                   # (saved)
    assert _pw(mine) == NEW                                                  # the job that writes the address another way
    copies = list(mine.parent.glob("second.pass.old-*"))
    assert len(copies) == 1 and _pw(copies[0]) == OLD and copies[0].stat().st_mode & 0o077 == 0 and str(copies[0]) in res["copies"].values()
    if w.engine == "kopia":      # (its connection kept the old password's answer for a quarter of an hour)
        assert BM.repo_password_opens("kopia", w.place(c))
    log = (w.top / "settings" / "activity.log").read_text()
    assert "Password changed for" in log and SECRET_MARK not in log


@pytest.mark.parametrize("action", ["passwd", "rotate", "add"])
def test_restic_keeps_a_copy_and_the_old_key_only_when_asked(rworld, action):
    w = rworld
    pf = _file(w.secrets / "a.pass")
    a = w.job("a", w.one, pf)
    res = w.change(w.state(a), a, action)
    assert res["ok"] and _pw(pf) == NEW and w.opens(w.one, NEW) and w.opens(w.one, OLD) == (action == "add")
    assert [_pw(c) for c in res["copies"].values()] == [OLD] and not w.left()


# ----- Backrest plans (native and imported, the old saved shape): root's files -----
def _plan(w, name: str, uri: str) -> dict:
    return {"plan_id": name, "name": name, "uri": uri, "host": "", "tags": [], "paths": ["/data"], "maps": [], "schedule": "", "retention": {}}


@pytest.mark.parametrize("start", ["job", "plan"])
def test_plans_and_jobs_on_one_repository(rworld, monkeypatch, start):
    w, root = rworld, _root(monkeypatch, rworld.top)
    pf = _file(w.secrets / "a.pass")
    files = [_file(root / f"{n}.pass", OLD) for n in ("plan", "merged")]
    a = w.job("a", w.one, pf)
    st = w.state(a, backrest_jobs=[{**_plan(w, "plan", f"local:{w.one}"), "merged_plans": [_plan(w, "merged", w.one + "/")]}])
    app = BM.BackupManagerApp()
    pl = w.place(a) if start == "job" else {**app._restic_ctx_for_br(st["backrest_jobs"][0]), "repo": f"local:{w.one}"}
    if start == "plan":
        assert pl["sudo"]
        pl["env"] = {**pl["env"], "RESTIC_CACHE_DIR": str(w.top / "cache")}
    (w.top / "no-sudo").touch()
    res = BM.repo_password_change(st, "restic" if start == "job" else "backrest", pl, "passwd", NEW, "x")
    assert not res["ok"] and w.opens(w.one, OLD) and _pw(pf) == OLD and not w.left()      # (root's old password can't be put aside: nothing)
    assert not list(w.secrets.glob("*.old-*"))
    (w.top / "no-sudo").unlink()
    real = BM.restic_key_op

    def forgets(*a_, **k):      # (a slow repository: sudo has forgotten your password meanwhile)
        got = real(*a_, **k)
        (w.top / "no-sudo").touch()
        return got
    with monkeypatch.context() as m:
        m.setattr(BM, "restic_key_op", forgets)
        res = BM.repo_password_change(st, "restic" if start == "job" else "backrest", pl, "passwd", NEW, "x")
    assert res["ok"] and len(res["failed"]) == 2 and all(f[2] for f in res["failed"])
    assert all(w.opens(w.one, _pw(f)) for f in [pf, *files]) and _pw(res["kept"]) == NEW   # nobody is locked out
    (w.top / "no-sudo").unlink()
    BM.store_repo_password(st, res, NEW)
    assert not res["failed"] and not w.left() and [_pw(f) for f in [pf, *files]] == [NEW] * 3
    assert w.opens(w.one, NEW) and not w.opens(w.one, OLD)
    assert [_pw(c) for c in root.glob("*.old-*")] == [OLD, OLD]


def test_a_plan_set_up_again_keeps_roots_old_password(monkeypatch, tmp_path):
    root = _root(monkeypatch, tmp_path)
    monkeypatch.setattr(BM, "br_plan_problem", lambda job: "")
    monkeypatch.setattr(BM, "br_script", lambda job: "#!/bin/bash\n")
    _file(root / "plan.pass", OLD)
    job = {"plan_id": "plan", "name": "plan", "uri": "/elsewhere", "paths": [], "maps": []}
    BM._install_br_job(job, OLD)
    assert not list(root.glob("*.old-*"))
    BM._install_br_job(job, NEW)
    assert [_pw(c) for c in root.glob("*.old-*")] == [OLD]
    # root doesn't answer: the old one can't be copied, so it isn't written over
    monkeypatch.setattr(BM, "_run_quiet", lambda *a, **k: (1, "sudo: a password is required"))
    ok, why = BM._install_br_job(job, NEW + "er")
    assert not ok and "password" in why and _pw(root / "plan.pass") == NEW


# ----- cut off before any step: some file on the disk opens each repository, and (restic) so does each job's own -----
def test_cut_off_at_every_step(world, monkeypatch):
    """What's on the disk right before each step (and each command that changes the repository) is what a power cut there leaves."""
    w, cuts, known, real_run = world, [], {}, BM._run_quiet
    pf, pf2 = _file(w.secrets / "shared.pass"), _file(w.secrets / "c.pass")
    a, b, c = w.job("a", w.one, pf), w.job("b", w.two, pf), w.job("c", w.one + "/", pf2)
    st = w.state(a, b, c)
    for j in (a, b, c):
        w.connect(j)
    BM.save_state(st)

    def cut() -> None:
        at = w.top / "cuts" / str(len(cuts))
        for name in ("one", "settings"):
            shutil.copytree(w.top / name, at / name, ignore=shutil.ignore_patterns("lock.*", "*.cache"))
        cuts.append(at)

    def stop_before(f):
        def run(*a_, **k):
            if f is not real_run or {"add", "remove", "change-passphrase", "change-password"} & set(a_[0]):
                cut()
            return f(*a_, **k)
        return run
    place = w.place(a)
    with monkeypatch.context() as m:
        for mod, names in ((BM.os, ("fsync", "replace", "unlink")), (BM, ("_run_quiet", "new_secret_file", "save_state",
                                                                          "generate_restic_backup_files", "generate_engine_backup_files"))):
            for f in names:
                m.setattr(mod, f, stop_before(getattr(mod, f)))
        res = BM.repo_password_change(st, w.engine, place, "passwd", NEW, "a")
    assert res["ok"] and not res["failed"]
    cut()
    was = set()
    for n, at in enumerate(cuts):
        secrets = at / "settings" / "restic-secrets"
        assert _pw(secrets / "shared.pass") == OLD, n                           # (the other repository's: never touched)
        there = {_pw(f) for f in secrets.iterdir() if ".kopia." not in f.name}
        opening = {p for p in there if p and w.opens_now(str(at / "one"), p, known)}
        assert opening, n
        was |= {frozenset(opening)}
        jobs = [j for _k, j in BM.all_jobs(BM.json.loads((at / "settings" / "state.json").read_text())) if j["repo"] != w.two]
        own = [_pw(j["password_file"].replace(str(w.top), str(at))) for j in jobs]
        assert len(own) == 2 and (w.engine != "restic" or set(own) <= opening), n   # (restic: no job is locked out at any moment)
        assert set(own) <= opening or list(secrets.glob("new-password-*")), n   # (else the Doctor names the file that has it)
    assert len(cuts) > 12 and opening == {NEW} and not w.left() and w.opens(w.two, OLD) and len(was) >= 2


# ----- a full disk -----
@pytest.mark.parametrize("full", ["own file", "settings", "stored file"])
def test_a_disk_that_fills_up_after_the_change(world, monkeypatch, full):
    w = world
    pf, pf2 = _file(w.secrets / "shared.pass"), _file(w.secrets / "c.pass")
    a, c = w.job("a", w.one, pf), w.job("c", w.one, pf2)
    st = w.state(a, w.job("b", w.two, pf), c)
    w.connect(a)
    w.connect(c)

    def no(*_a, **_k):
        raise OSError(28, "No space left on device")
    if full == "own file":
        monkeypatch.setattr(BM, "new_secret_file", no)
    elif full == "settings":
        monkeypatch.setattr(BM, "save_state", no)
    else:
        monkeypatch.setattr(BM, "write_secret_file", lambda *a_, **k: (False, "No space left on device"))
    res = w.change(st, a)
    assert res["ok"] and res["failed"] and "No space left" in str(res["failed"])
    assert _pw(res["kept"]) == NEW and w.opens(w.one, NEW) and w.opens(w.two, _pw(pf))
    if full != "stored file":
        assert a["password_file"] == str(pf)                                    # (the settings name a file that's there)
    assert w.opens(w.one, _pw(a["password_file"])) == (w.engine == "restic" or full == "stored file")
    assert any(_pw(x) == OLD for x in w.secrets.glob("c.pass*"))


# ----- Kopia writes two files at a change: stopped between them, neither password opens the repository -----
@pytest.mark.parametrize("where", ["folder", "rclone", "old"])      # (old: made before Kopia had the second file)
@pytest.mark.parametrize("then", ["the app lives on", "power cut"])
def test_kopia_stopped_between_its_two_files(tmp_path, monkeypatch, where, then):
    if not shutil.which("kopia") or (where == "rclone" and not shutil.which("rclone")):
        pytest.skip("kopia or rclone isn't installed")
    w = _world("kopia", tmp_path, monkeypatch)
    main, cfg = (Path(w.one) / n for n in BM.KOPIA_FORMAT)
    monkeypatch.setenv("KOPIA_PASSWORD", "")
    pf = _file(w.secrets / "a.pass")
    a = w.job("a", w.one, pf)
    if where == "rclone":
        (tmp_path / "rclone.conf").write_text("[disk]\ntype = local\n")
        monkeypatch.setenv("RCLONE_CONFIG", str(tmp_path / "rclone.conf"))
        a["repo"] = f"rclone:disk:{w.one}"
        conf = BM.kopia_config_path(a, a["repo"])
        conf.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["kopia", "repository", "connect", "rclone", f"--remote-path=disk:{w.one}", "--no-persist-credentials"],
                       env={**w.env(OLD, 0, conf), "KOPIA_CACHE_DIRECTORY": str(conf) + ".cache"}, check=True, capture_output=True)
    else:
        w.connect(a)
    if where == "old":
        cfg.unlink()
    st, place, real, before = w.state(a), w.place(a), BM._run_quiet, main.read_bytes()

    class PowerCut(BaseException):
        pass

    def cut(cmd, *x, **k):
        got = real(cmd, *x, **k)
        if "change-password" not in cmd:
            return got
        assert got[0] == 0, got
        main.write_bytes(before)                                                # (what a kill before the second file leaves)
        assert not w.opens(w.one, OLD) and not w.opens(w.one, NEW)
        if then == "power cut":
            raise PowerCut
        return 137, "Killed"
    with monkeypatch.context() as m:
        m.setattr(BM, "_run_quiet", cut)
        if then == "power cut":
            with pytest.raises(PowerCut):
                BM.repo_password_change(st, "kopia", place, "passwd", NEW, "a")
            assert _pw(next(w.secrets.glob("new-password-*.pass"))) == NEW and not w.opens(w.one, _pw(pf))
            left = next(w.secrets.glob("new-password-*.pass"))
            os.utime(left, (1, 1))
            said = [c for c in BM.doctor_checks(st) if left.name in str(c)]
            assert len(said) == 1 and "Change its password once more" in str(said[0])
        else:
            res = BM.repo_password_change(st, "kopia", place, "passwd", NEW, "a")
            assert not res["ok"] and not w.left() and w.opens(w.one, _pw(pf)) and _pw(pf) == OLD, res
    res = w.change(st, a)      # (once more: puts right what was left half done, then changes it)
    assert res["ok"] and w.opens(w.one, NEW) and not w.opens(w.one, OLD) and _pw(pf) == NEW, res
    assert not [f for f in w.secrets.iterdir() if ".kopia." in f.name]


def test_kopia_put_back_touches_nothing_else(tmp_path, monkeypatch):
    """Only the very state a cut-off change leaves is put right: never a repository whose password was changed since."""
    monkeypatch.setattr(BM, "RESTIC_SECRETS_DIR", tmp_path / "s")
    repo, kept = tmp_path / "r", str(tmp_path / "s" / "new-password-a-x.pass")
    repo.mkdir()
    (tmp_path / "s").mkdir()
    main, cfg = (repo / n for n in BM.KOPIA_FORMAT)
    main.write_bytes(b"one")
    cfg.write_bytes(b"two")
    assert BM.kopia_set_aside(str(repo), kept) == "" and BM.kopia_put_back(str(repo)) == ""      # (as it was)
    assert all(BM.cfgbak_is_secret(("restic-secrets",), f.name) for f in (tmp_path / "s").iterdir())
    main.write_bytes(b"changed")
    cfg.write_bytes(b"changed too")
    assert BM.kopia_put_back(str(repo)) == "" and cfg.read_bytes() == b"changed too"             # (changed as a whole)
    main.write_bytes(b"one")
    assert BM.kopia_put_back(str(repo)) == kept and cfg.read_bytes() == b"two"
    shutil.rmtree(repo)
    assert BM.kopia_set_aside(str(repo), kept) and not repo.exists()                             # (not plugged in: said, nothing made)


@pytest.mark.parametrize("engine", ["borg", "kopia"])
def test_a_change_that_took_too_long_keeps_the_new_password(tmp_path, monkeypatch, engine):
    """The old one still opens it now, but the far side may finish what it was asked."""
    if not shutil.which(engine):
        pytest.skip(f"{engine} isn't installed")
    w = _world(engine, tmp_path, monkeypatch)
    a = w.job("a", w.one, _file(w.secrets / "a.pass"))
    w.connect(a)
    place, real = w.place(a), BM._run_quiet
    monkeypatch.setattr(BM, "_run_quiet", lambda cmd, *x, **k: (127, str(subprocess.TimeoutExpired(cmd, 600)))
                        if {"change-passphrase", "change-password"} & set(cmd) else real(cmd, *x, **k))
    res = BM.repo_password_change(w.state(a), engine, place, "passwd", NEW, "a")
    assert not res["ok"] and _pw(res["kept"]) == NEW and _pw(a["password_file"]) == OLD and w.opens(w.one, OLD)


def test_a_space_at_the_end_is_another_password(monkeypatch, tmp_path):
    """Borg reads it: a file with one is copied before it's written over, and never counts as the same password."""
    monkeypatch.setattr(BM, "RESTIC_SECRETS_DIR", tmp_path / "s")
    root = _root(monkeypatch, tmp_path)
    for pf, is_root in ((_file(tmp_path / "b.pass", OLD + " \n"), False), (_file(root / "b.pass", OLD + " \n"), True)):
        copy, why = BM.keep_password_copy(str(pf), OLD, is_root)
        assert not why and Path(copy).read_text() == OLD + " \n"
        assert BM.keep_password_copy(str(pf), OLD + " ", is_root) == ("", "")
    pf = tmp_path / "b.pass"
    st = {"backup_jobs": [{"name": n, "engine": "borg", "repo": f"/r/{n}", "password_file": str(pf)} for n in "ab"]}
    assert BM.own_password_file(st, "borg", "a", "/r/a", "borg-a", str(pf), OLD)[1:] == ("", str(pf))


def test_the_settings_never_name_a_file_taken_back(rworld, monkeypatch):
    """Another window saved meanwhile (its changes are taken in: the destinations are new objects), and then the disk is full."""
    w = rworld
    pf = _file(w.secrets / "shared.pass")
    a = w.job("a", w.two, pf, extra_repos=[{"repo": w.one, "password_file": str(pf)}])
    st = w.state(a)

    def full(state):
        for j in state["restic_jobs"]:
            j["extra_repos"] = [dict(r) for r in j["extra_repos"]]
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(BM, "save_state", full)
    res = w.change(st, a, i=2)
    now = st["restic_jobs"][0]["extra_repos"][0]["password_file"]
    assert res["ok"] and res["failed"] and now == str(pf) and w.opens(w.one, _pw(now)) and _pw(res["kept"]) == NEW


def test_nothing_changes_when_the_old_password_cant_be_put_aside(world):
    if os.geteuid() == 0:
        pytest.skip("root may write anywhere")
    w = world
    (w.top / "locked").mkdir()
    pf = _file(w.top / "locked" / "a.pass")
    a = w.job("a", w.one, pf)
    w.connect(a)
    (w.top / "locked").chmod(0o500)
    try:
        res = w.change(w.state(a), a)
    finally:
        (w.top / "locked").chmod(0o700)
    assert not res["ok"] and "nothing was changed" in res["log"][-1] and w.opens(w.one, OLD) and not w.opens(w.one, NEW) and not w.left()


# ----- a password typed in ✏️ Edit / a new destination, for a file other backups use -----
def test_a_typed_password_never_goes_over_another_backups_file(monkeypatch, tmp_path):
    monkeypatch.setattr(BM, "RESTIC_SECRETS_DIR", tmp_path)
    app = BM.BackupManagerApp()
    said: list = []
    monkeypatch.setattr(app, "notify", lambda *a, **k: said.append(a))
    monkeypatch.setattr(app, "_result", lambda *a, **k: said.append(a))
    shared = _file(tmp_path / "a.pass")
    job = {"name": "a", "repo": "/r/one", "password_file": str(shared), "extra_repos": [{"repo": "/r/two", "password_file": str(shared)}]}
    app.state = {"restic_jobs": [job], "backup_jobs": [{"name": "t", "engine": "tar", "repo": "/x", "encrypt": True, "password_file": str(shared)}]}
    for kind, name, custom in (("restic", "a", ""), ("restic", "a", str(shared)), ("restic", "", str(shared)), ("borg", "n", str(shared)), ("tar", "t", str(shared))):
        got = app._job_password_file(kind, name, "/r/new", "a", custom, NEW, True)
        assert got != str(shared) and _pw(got) == NEW and _pw(shared) == OLD and said
        assert Path(got + ".changed").exists() == (kind == "tar")              # (a tar job takes the new one: changed on purpose)
        for f in (got, got + ".changed"):
            Path(f).unlink(missing_ok=True)
    said.clear()
    assert app._job_password_file("restic", "a", "/r/one", "a", "", "", True) == str(shared) and _pw(shared) == OLD
    job.pop("extra_repos")
    app.state["backup_jobs"] = []
    assert app._job_password_file("restic", "a", "/r/one", "a", "", NEW, True) == str(shared) and _pw(shared) == NEW and not said
    assert [_pw(c) for c in tmp_path.glob("a.pass.old-*")] == [OLD]
    # the old one can't be put aside: the file stays as it is, and it's said
    monkeypatch.setattr(BM, "keep_password_copy", lambda *a: ("", BM.NO_PASSWORD_COPY))
    assert app._job_password_file("restic", "a", "/r/one", "a", "", OLD + "3", True) == "" and _pw(shared) == NEW and said


# ----- the windows -----
async def _settled(pilot, cond) -> None:
    for _ in range(600):
        if cond():
            return
        await pilot.pause(0.1)
    raise AssertionError("not within a minute")


@pytest.mark.parametrize("window", ["key", "change"])
async def test_both_windows(bm, rworld, monkeypatch, window):
    w = rworld
    pf = _file(w.secrets / "shared.pass")
    a = w.job("a", w.one, pf, extra_repos=[{"repo": w.two, "password_file": str(pf)}])
    write_state(bm)      # (the settings are in the test's own folder: without any, the app starts with its first-start windows)
    app = bm.BackupManagerApp()
    async with app.run_test(size=(160, 70)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        app.state["restic_jobs"] = [a]
        shown: list = []
        monkeypatch.setattr(app, "_show_text", lambda title, text: shown.append((title, text)))
        if window == "key":
            app._restic_key_dialog("restic job 'a'", [{**w.place(a, i), "label": str(i)} for i in (1, 2)])
        else:
            app._change_repo_password_form("restic", a, 1)
        await _settled(pilot, lambda: isinstance(app.screen, bm.FormModal) and app.screen.query("#f-how"))
        await pilot.pause(0.3)
        form = app.screen
        one, two = ("pw1", "pw2") if window == "key" else ("p1", "p2")
        form.query_one("#f-how", bm.Select).value = "type" if window == "key" else "mine"
        for bad in (NEW + " ", " " + NEW):
            form.query_one(f"#f-{one}", bm.Input).value = form.query_one(f"#f-{two}", bm.Input).value = bad
            form.query_one("#form-ok", bm.Button).press()
            await pilot.pause(0.3)
            assert app.screen is form and not app.__dict__.get("_key_change")
        form.query_one(f"#f-{one}", bm.Input).value = form.query_one(f"#f-{two}", bm.Input).value = NEW
        form.query_one("#form-ok", bm.Button).press()
        await _settled(pilot, lambda: shown)
        job = app.state["restic_jobs"][0]
        assert "Done" in shown[0][0] and job["password_file"] != str(pf) and _pw(job["password_file"]) == NEW
    assert w.opens(w.one, NEW) and not w.opens(w.one, OLD) and w.opens(w.two, _pw(pf)) and _pw(pf) == OLD


async def test_a_new_destinations_password_has_no_space_at_its_ends(bm, tmp_path):
    app = bm.BackupManagerApp()
    async with app.run_test(size=(160, 70)) as pilot:
        await pilot.pause(0.3)
        await close_popups(app, pilot)
        for kind, existing, refused in (("restic", False, True), ("restic", True, True), ("borg", False, True), ("borg", True, False)):
            app._add_destination(kind, {"name": "a", "engine": kind, "repo": "/r/one", "password_file": "/r/pw", "source": "/d"}, {})
            await pilot.pause(0.3)
            form = app.screen
            values = {"repo": str(tmp_path / "x"), "rawpass": "my own password ", "passfile": "", "import": existing}
            assert bool(form.validate(values)) == refused, (kind, existing)
            app.pop_screen()
            await pilot.pause(0.1)
