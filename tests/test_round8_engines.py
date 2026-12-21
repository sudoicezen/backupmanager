"""Round 8, the Borg, Kopia and tar jobs and the restore drills: each thing run for real (the generated scripts, the
drills, the form's checks) in a throw-away folder."""
import asyncio
import hashlib
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest
from conftest import load_bm

BM = load_bm()


def needs(*tools):
    for t in tools:
        if not shutil.which(t):
            pytest.skip(f"{t} isn't installed")


@pytest.fixture()
def kopia(monkeypatch):
    k = shutil.which("kopia") or os.environ.get("BM_TEST_KOPIA")
    if not k:
        pytest.skip("kopia isn't installed")
    monkeypatch.setenv("PATH", os.path.dirname(k) + ":" + os.environ["PATH"])


@pytest.fixture()
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(BM, "run_systemctl_user", lambda *a, **k: (True, ""))
    src = tmp_path / "data"
    src.mkdir()
    (src / "a.txt").write_text("hello\n")
    assert BM.ensure_sync_marker(str(src))[0]
    pw = tmp_path / "pw"
    pw.write_text("test-password-123\n")
    pw.chmod(0o600)

    def job(engine, name, repo, **extra):
        return {"engine": engine, "name": name, "source": str(src), "sources": [str(src)], "repo": str(repo),
                "password_file": str(pw), "excludes": "", "schedule": "daily", "keep_daily": 7, "keep_weekly": 4,
                "keep_monthly": 6, "keep_last": 5, **extra}
    return tmp_path, src, pw, job


def run(job, want=0, env=None):
    assert BM.generate_engine_backup_files(job, {"backup_jobs": [job]})[0]
    r = subprocess.run(["bash", str(BM.backup_script_path(job["engine"], job["name"]))], capture_output=True, text=True,
                       env={**os.environ, **(env or {})}, timeout=240)
    assert r.returncode == want, r.stdout[-3000:] + r.stderr[-1000:]
    return r.stdout


def drill(monkeypatch, job, **kw):
    sent, lines = [], []
    monkeypatch.setattr(BM, "load_state", lambda: {"backup_jobs": [job]})
    monkeypatch.setattr(BM, "send_notifications", lambda st, title, text, **k: sent.append(f"{title}: {text}") or [])
    return BM.run_restore_drill(job["engine"], job["name"], log=lines.append, **kw), "\n".join(lines), sent


def k_ignores(job, repo, src):
    env = {**os.environ, "KOPIA_CONFIG_PATH": str(BM.kopia_config_path(job, str(repo))), "KOPIA_PASSWORD": "test-password-123"}
    out = subprocess.run(["kopia", "policy", "show", "--json", str(src)], env=env, capture_output=True, text=True, timeout=60).stdout
    return json.loads(out)["files"].get("ignore") or []


def test_kopia_rule_taken_out_goes_from_every_destination(world, kopia):
    """engines-1: 'videos' taken out of the excludes went from the first destination only, unsaid."""
    tmp, src, pw, job = world
    k1, k2, k3 = tmp / "k1", tmp / "k2", tmp / "k3"
    for k in (k1, k2, k3):
        k.mkdir()
    j = job("kopia", "r8k", k1, excludes="videos\n", extra_repos=[{"repo": str(k2), "password_file": str(pw)}])
    run(j)
    assert "videos" in k_ignores(j, k1, src) and "videos" in k_ignores(j, k2, src)
    # as an earlier version left it: one note for all destinations
    logs = BM.backup_logs_dir("kopia")
    shared = logs / (".r8k.kopia-ignores." + BM.hashlib.md5(str(src).encode()).hexdigest()[:12])
    for p in logs.glob(".r8k.kopia-ignores.*"):
        if p != shared:
            p.unlink()
    assert "videos" in shared.read_text()
    j["excludes"] = ""
    run(j)
    assert "videos" not in k_ignores(j, k1, src) and "videos" not in k_ignores(j, k2, src)
    # a destination that couldn't be reached at the run after the change still gets it later
    j["excludes"] = "films\n"
    run(j)
    j["excludes"] = ""
    k2.rename(tmp / "away")
    run(j, want=1)
    (tmp / "away").rename(k2)
    run(j)
    assert "films" not in k_ignores(j, k1, src) and "films" not in k_ignores(j, k2, src)
    # rules that aren't the job's (yours, in a repository added later): kept, and said — in the alert once
    env = {**os.environ, "KOPIA_CONFIG_PATH": str(tmp / "c3"), "KOPIA_PASSWORD": "test-password-123"}
    for cmd in (["repository", "create", "filesystem", "--path", str(k3), "--cache-directory", str(tmp / "cache3")],
                ["policy", "set", str(src), "--add-ignore=my own"]):
        assert subprocess.run(["kopia", *cmd], env=env, capture_output=True, timeout=60).returncode == 0
    j["extra_repos"].append({"repo": str(k3), "password_file": str(pw), "import_existing": True})
    out = run(j)
    assert "my own" in k_ignores(j, k3, src)
    assert "by rules this job didn't set: 'my own'" in out and "with warnings" in out and "--remove-ignore=" in out
    out = run(j)
    assert "by rules this job didn't set: 'my own'" in out and "with warnings" not in out
    assert "my own" in k_ignores(j, k3, src)


def test_two_long_kopia_addresses_never_share_a_connection(world, kopia):
    """Met on the way: the connection file's name held 48 letters of the address. Two places that start the same got one:
    the second never got a backup, and every run said it did."""
    tmp, src, pw, job = world
    deep = tmp / "a folder with quite a long name, longer than that"
    places = [deep / f"k{n}" for n in (1, 2, 3)]
    for p in places:
        p.mkdir(parents=True)
    j = job("kopia", "r8long", places[0], extra_repos=[{"repo": str(p), "password_file": str(pw)} for p in places[1:]])
    paths = [BM.kopia_config_path(j, str(p)) for p in places]
    assert len(set(paths)) == 3 and paths[1].name == f"r8long--{BM.slugify(str(places[1]))}.config"     # (as before, where it can)
    run(j)
    assert all(list(p.glob("kopia.repository*")) for p in places)
    assert [BM.kopia_config_path(j, str(p)) for p in places] == paths
    j["extra_repos"].pop(0)          # (the one with the plain name goes: the other never takes its connection over)
    assert BM.kopia_config_path(j, str(places[2])) == paths[2]


def test_tar_never_makes_an_empty_archive_of_the_root(world):
    """engines-2: "/" as a tar job's folder made an empty archive, "made, but 1 file couldn't be read"."""
    needs("zstd")
    tmp, src, pw, job = world
    dest = tmp / "t"
    dest.mkdir()
    j = job("tar", "r8root", dest)
    assert BM.generate_engine_backup_files(j, {"backup_jobs": [j]})[0]
    script = BM.backup_script_path("tar", "r8root")
    # (the folder as "/" where tar's arguments are made; a run on a real / needs a marker only root can make)
    t = script.read_text()
    cut, end = "TAR_ARGS=()\nif ", "\nNETX=()\n"
    assert t.count(cut) == 1 and t.count(end) == 1
    bin_dir = tmp / "bin"
    bin_dir.mkdir()
    real = shutil.which("tar")
    (bin_dir / "tar").write_text(f'#!/bin/sh\ncase " $* " in *" -C / "*) exit 9;; esac\nexec {real} "$@"\n')   # (never the real /)
    (bin_dir / "tar").chmod(0o755)
    script.write_text(t.replace(cut, "WERE=(\"${SOURCE_DIRS[@]}\"); SOURCE_DIRS=(/)\n" + cut).replace(end, "\nSOURCE_DIRS=(\"${WERE[@]}\")" + end))
    r = subprocess.run(["bash", str(script)], capture_output=True, text=True, timeout=120,
                       env={**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "BM_RETRY_WAIT": "0"})
    assert r.returncode == 1 and "can't back up / itself" in r.stdout, r.stdout[-2000:]
    assert not [p for p in dest.iterdir() if ".tar" in p.name]


def test_tar_leaves_out_a_folder_written_with_a_slash(world):
    """engines-8: "node_modules/" matched nothing. A lone "/" must not become a pattern that matches everything."""
    needs("zstd")
    tmp, src, _pw, job = world
    for d in ("node_modules", "keep"):
        (src / d).mkdir()
        (src / d / "f").write_text("x")
    dest = tmp / "t"
    run(job("tar", "r8slash", dest, excludes="node_modules/\n/\n", compression="none"))
    a = next(dest.glob("r8slash-*.tar"))
    names = subprocess.run(["tar", "-tf", str(a)], capture_output=True, text=True).stdout
    assert "keep/f" in names and "a.txt" in names and "node_modules" not in names


def test_tar_list_of_own_archives_survives_a_full_disk(world):
    """engines-11: with the disk of the list full, the cut list took its place: archives off it were never removed."""
    tmp, src, _pw, job = world
    dest = tmp / "t"
    j = job("tar", "r8full", dest, keep_last=2, compression="none")
    for _ in range(2):
        run(j)
        time.sleep(1.1)
    # (this job's own list: an earlier run's may be in the home too)
    ml = BM.backup_logs_dir("tar") / f".r8full.made.{hashlib.md5(str(dest).encode()).hexdigest()[:12]}"
    assert len(ml.read_text().split()) == 2
    # (a list that can't be written: its ".new" is the device that's always full)
    new = Path(str(ml) + ".new")
    new.symlink_to("/dev/full")
    out = run(j)
    assert "couldn't write" in out and len(ml.read_text().split()) == 3
    new.unlink(missing_ok=True)
    time.sleep(1.1)
    run(j)
    assert len([p for p in dest.iterdir() if p.name.endswith(".tar")]) == 2
    # and an archive that can't be noted at all is said
    ml.unlink()
    ml.mkdir()
    time.sleep(1.1)
    out = run(j)
    assert "couldn't be added to this computer's list" in out and "with warnings" in out
    ml.rmdir()                         # (not left in the worker's home for the next test)


def test_a_tar_run_cut_off_at_its_last_step_is_still_cleaned_up(world):
    """x-interrupted-11: killed between giving the archive its name and noting it as this computer's: it counted as another
    computer's for ever, and was never removed."""
    tmp, _src, _pw, job = world
    dest = tmp / "t"
    j = job("tar", "r11cut", dest, keep_last=2, compression="none")
    tars = lambda: sorted(p.name for p in dest.iterdir() if p.name.endswith(".tar"))  # noqa: E731
    run(j)
    time.sleep(1.1)
    script = Path(BM.backup_script_path("tar", "r11cut"))
    lines = script.read_text().split("\n")
    at = [i for i, ln in enumerate(lines) if ln.strip().startswith('bm_place "$TARGET.partial" "$TARGET" 2>>')]
    assert len(at) == 1
    lines.insert(at[0] + 1, "kill -9 $$")
    script.write_text("\n".join(lines))
    assert subprocess.run(["bash", str(script)], capture_output=True, timeout=100).returncode == -9
    cut = tars()[-1]
    assert len(tars()) == 2
    for _ in range(2):
        time.sleep(1.1)
        out = run(j)
    assert len(tars()) == 2 and cut not in tars() and "wasn't made by this computer" not in out


def test_an_archive_is_on_tars_list_once(world):
    """A copy that failed at its last step, then made from the folders: the same name twice would count as two to keep."""
    tmp, _src, _pw, job = world
    first, second = tmp / "t1", tmp / "t2"
    j = job("tar", "r11two", first, keep_last=2, compression="none", extra_repos=[{"repo": str(second)}])
    second.mkdir()
    assert BM.generate_engine_backup_files(j, {"backup_jobs": [j]})[0]
    script = Path(BM.backup_script_path("tar", "r11two"))
    t = script.read_text()
    a = 'bm_place "$TARGET.partial" "$TARGET"; }'
    assert t.count(a) == 1
    script.write_text(t.replace(a, "false; }"))        # (the second destination's copy fails right there, each time)
    for _ in range(3):
        r = subprocess.run(["bash", str(script)], capture_output=True, text=True, timeout=100)
        assert r.returncode == 0 and "Copying failed" in r.stdout + r.stderr, r.stdout[-2000:]
        time.sleep(1.1)
    for d in (first, second):
        assert len([p for p in d.iterdir() if p.name.endswith(".tar")]) == 2, d
    for ml in BM.backup_logs_dir("tar").glob(".r11two.made.*"):
        if not ml.name.endswith((".said", ".partial")):
            names = ml.read_text().split()
            assert len(names) == len(set(names))


def test_borg_leaves_out_the_jobs_other_repositories(world):
    """engines-10: a repository inside the backed-up folder was saved whole into the job's other one, every run."""
    needs("borg")
    tmp, src, pw, job = world
    inside, nas = src / "my backups" / "borg", tmp / "nas"
    inside.parent.mkdir()
    (src / "my backups" / "note").write_text("x")
    j = job("borg", "r8b", inside, extra_repos=[{"repo": str(nas), "password_file": str(pw)}])
    run(j)
    env = {**os.environ, "BORG_PASSCOMMAND": f"cat {pw}", "BORG_RELOCATED_REPO_ACCESS_IS_OK": "yes"}
    arc = subprocess.run(["borg", "list", "--short", str(nas)], env=env, capture_output=True, text=True, timeout=60).stdout.split()[-1]
    names = subprocess.run(["borg", "list", "--short", f"{nas}::{arc}"], env=env, capture_output=True, text=True, timeout=60).stdout
    assert "a.txt" in names and "my backups/note" in names and "my backups/borg" not in names, names


def gpg_home(tmp, monkeypatch):
    needs("gpg")
    g = tmp / "g"
    g.mkdir(mode=0o700)
    monkeypatch.setenv("GNUPGHOME", str(g))


def test_probe_tests_this_jobs_archives_only(world, monkeypatch):
    """engines-3: two encrypted jobs in one folder: 'docs' couldn't be edited, the check tried its password on 'photos'."""
    tmp, _src, pw, job = world
    gpg_home(tmp, monkeypatch)
    dest = tmp / "t"
    other = tmp / "pw2"
    other.write_text("another-password\n")
    run(job("tar", "docs", dest, encrypt=True, compression="none"))
    run(job("tar", "photos", dest, encrypt=True, compression="none", password_file=str(other)))
    probe = lambda p, name: BM.probe_repository("tar", str(dest), p, True, name)  # noqa: E731
    assert probe("test-password-123", "docs")[0] == "ok"
    assert probe("another-password", "docs")[0] == "badpass" and probe("another-password", "photos")[0] == "ok"
    assert probe(None, "docs")[0] == "exists"
    state, detail = probe("third", "music")
    assert state == "missing" and "2 encrypted archive(s)" in detail
    (dest / "docs.pwcheck.gpg").unlink()       # (from before that file: the job's newest archive)
    assert probe("test-password-123", "docs")[0] == "ok" and probe("another-password", "docs")[0] == "badpass"


def test_probe_of_a_place_you_cant_read_is_an_answer(tmp_path, kopia):
    """engines-4: a folder only root may open ended the app, the password in what it printed."""
    if os.geteuid() == 0:
        pytest.skip("root reads everything")
    locked = tmp_path / "locked"
    (locked / "in").mkdir(parents=True)
    d = tmp_path / "d"
    d.mkdir()
    (d / "j-2026-01-01_00-00-00.tar.gpg").write_bytes(b"x")
    (d / "j-2026-01-01_00-00-00.tar.gpg").chmod(0)
    locked.chmod(0)
    try:
        for kind, p in (("tar", locked), ("tar", locked / "in"), ("tar", d), ("kopia", locked), ("kopia", locked / "in")):
            state, why = BM.probe_repository(kind, str(p), "secret-pw", True, "j")
            assert state == "error" and why and "secret-pw" not in why, (kind, p, state, why)
    finally:
        locked.chmod(0o700)
    assert BM.probe_repository("tar", str(tmp_path / "none"), "x", True, "j") == ("missing", "")


def test_the_form_keeps_the_box_and_survives_a_failing_check(bm, monkeypatch, tmp_path):
    """engines-9: "Keep ACLs" came back unticked after a wrong password. engines-4: any error in the check is an answer.
    engines-3: the job's own name for its archives goes to the check. engines-2, engines-12: refused in the form."""
    opened, asked = [], []
    src = tmp_path / "s"
    src.mkdir()

    async def go():
        app = bm.BackupManagerApp()
        async with app.run_test(size=(140, 50)) as pilot:
            await pilot.pause(0.2)
            real = app._open_backup_job_modal
            monkeypatch.setattr(app, "_open_backup_job_modal", lambda *a, **k: opened.append(k))
            v = {"name": "t", "source": [str(src)], "repo": str(tmp_path / "r"), "encrypt": True, "keep_extra": True, "rawpass": "wrong",
                 "keep_last": "5", "sched-custom": "daily", "import": False}
            monkeypatch.setattr(bm, "probe_repository", lambda *a: asked.append(a) or ("badpass", ""))
            app._save_backup_entry("tar", dict(v), {"name": "t", "tag": "oldname", "repo": v["repo"]})
            for _ in range(60):
                await pilot.pause(0.05)
                if opened:
                    break
            assert opened and opened[0]["prefill"]["keep_extra"] is True
            assert asked[0][4] == "oldname"

            def boom(*a):
                raise RuntimeError("broken with wrong in it")
            monkeypatch.setattr(bm, "probe_repository", boom)
            got = []
            app._probe_worker("tar", v["repo"], "wrong", True, lambda s, d: got.append((s, d)))
            for _ in range(60):
                await pilot.pause(0.05)
                if got:
                    break
            assert got and got[0][0] == "error" and "wrong" not in got[0][1]
            forms = []
            monkeypatch.setattr(app, "push_screen", lambda s, *a, **k: forms.append(s))
            real("tar")
            real("kopia")
            tar, kop = (f.validate for f in forms)
            base = {"name": "n", "repo": str(tmp_path / "r"), "source": [str(src)], "keep_last": "5", "keep_daily": "7",
                    "keep_weekly": "0", "keep_monthly": "0", "keep_yearly": "0", "sched-custom": "daily"}
            assert tar(base) is None and "can't back up / itself" in tar({**base, "source": ["/"]})
            assert kop(base) is None and kop({**base, "repo": "nas:kopia"}) is None
            assert "Kopia can't use" in kop({**base, "repo": "user@nas:/srv/kopia"})
            forms.clear()
            app._add_destination("kopia", {"name": "n", "repo": "/r", "source": str(src), "sources": [str(src)]})
            add = forms[0].validate
            assert add({"repo": "/other"}) is None and "Kopia can't use" in add({"repo": "ssh://u@nas/srv"})
    asyncio.run(go())


def test_kopia_addresses():
    """engines-12: addresses Borg and restic take were saved as a Kopia folder; every run failed."""
    for bad in ("user@nas:/srv/k", "ssh://user@nas/srv/k", "sftp:user@nas:/srv/k", "rclone:sftp:user@nas:/srv/k", "sftp://u@nas//k", "backups"):
        assert BM.kopia_address_problem(bad), bad
    for good in ("/srv/k", "~/k", "nas:k", "rclone:nas:k", "sftp:k", "rclone:b2:bucket/k"):
        assert BM.kopia_address_problem(good) is None, good


@pytest.mark.parametrize("engine", ["tar", "borg"])
def test_drill_with_only_big_files_tests_one(world, monkeypatch, engine):
    """engines-5: only files over the limit: "No files to test", and an alert, on a healthy backup."""
    needs(*([engine] if engine == "borg" else []))
    tmp, src, _pw, job = world
    (src / "a.txt").unlink()
    for n, mb in (("film1", 3), ("film2", 2)):
        (src / n).write_bytes(os.urandom(mb << 20))
    j = job(engine, "r8big", tmp / "r", compression="none")
    run(j)
    code, log, sent = drill(monkeypatch, j, max_mb=1)
    assert code == 0 and "film2" in log and "RESULT: 1 identical, 0 changed since the backup, 0 failed" in log and not sent, log


def test_drill_removes_each_file_and_says_no_room(world, monkeypatch):
    """engines-7: twenty files stayed in /tmp until the end; a full /tmp was "couldn't restore correctly"."""
    tmp, src, _pw, job = world
    for n in range(4):
        (src / f"f{n}").write_bytes(os.urandom(1000))
    j = job("tar", "r8room", tmp / "r", compression="none")
    run(j)
    most, real = [0], BM._sha256_file

    def count(path, sudo):
        if "/bm-drill-" in path:
            td = Path("/".join(path.split("/")[:[i for i, x in enumerate(path.split("/")) if x.startswith("bm-drill-")][0] + 1]))
            most[0] = max(most[0], sum(1 for p in td.rglob("*") if p.is_file()))
        return real(path, sudo)
    monkeypatch.setattr(BM, "_sha256_file", count)
    code, log, sent = drill(monkeypatch, j)
    assert code == 0 and not sent and most[0] == 1, log
    usage = type("U", (), {"free": 1000})
    monkeypatch.setattr(BM.shutil, "disk_usage", lambda p: usage)
    code, log, sent = drill(monkeypatch, j)
    assert code == 1 and "RESULT: not tested" in log and "0 failed" not in log, log
    assert len(sent) == 1 and "couldn't test" in sent[0] and "failed" not in sent[0]


def test_drill_that_stops_still_gives_a_result_and_tries_the_next(world, monkeypatch):
    """engines-6: a listing over its time limit ended the drill: no result, no alert, the next destination not tried."""
    tmp, src, _pw, job = world
    j = job("tar", "r8stop", tmp / "r1", compression="none", extra_repos=[{"repo": str(tmp / "r2")}])
    run(j)
    real = BM.snap_list

    def slow(ctx):
        if ctx["repo"].endswith("r1"):
            raise subprocess.TimeoutExpired(["x"], 600)
        return real(ctx)
    monkeypatch.setattr(BM, "snap_list", slow)
    code, log, sent = drill(monkeypatch, j)
    assert code == 1 and "RESULT: 1 identical, 0 changed since the backup, 1 failed" in log, log
    assert len(sent) == 1 and "took over 10 minutes" in sent[0] and "r2" not in sent[0]


def odd_file(src):
    (src / "a.txt").unlink()
    try:
        with open(os.fsencode(str(src)) + b"/caf\xe9.txt", "w") as fh:
            fh.write("old name\n")
    except OSError:
        pytest.skip("this disk takes only UTF-8 names")


def test_drill_of_a_name_that_isnt_utf8(world, monkeypatch):
    """engines-6: such a name ended the drill where it was written to the log."""
    tmp, src, _pw, job = world
    odd_file(src)
    j = job("tar", "r8odd", tmp / "r", compression="none")
    run(j)
    code, log, sent = drill(monkeypatch, j)
    log.encode()                # (can be written anywhere)
    assert code == 0 and "caf\\udce9.txt" in log and "RESULT: 1 identical" in log and not sent, log


def test_borg_drill_passes_over_names_borg_cant_be_asked_for(world, monkeypatch):
    """engines-x1: Borg lists it as caf?.txt and can't restore that: "Restore drill failed" on a healthy backup."""
    needs("borg")
    tmp, src, _pw, job = world
    odd_file(src)
    j = job("borg", "r8oddb", tmp / "r")
    run(j)
    code, log, sent = drill(monkeypatch, j)
    assert "not tested" in log and "❌" not in log and not any("failed" in s for s in sent), log
    (src / "plain?.txt").write_text("a real question mark")
    time.sleep(1.1)
    run(j)
    code, log, sent = drill(monkeypatch, j)
    assert code == 0 and "plain?.txt" in log and "RESULT: 1 identical" in log and not sent, log


def test_roots_drill_removes_each_file_and_says_no_room(tmp_path):
    """engines-x2: root's own drill script kept every restored file too; and a step that breaks still gives a result."""
    live = tmp_path / "live"
    live.mkdir()
    for n in range(4):
        (live / f"f{n}").write_text(f"file {n}")
    fake = tmp_path / "restic"
    fake.write_text(f"""#!/usr/bin/env python3
import json, os, shutil, sys
a = sys.argv[1:]
if "snapshots" in a:
    print(json.dumps([{{"id": "s1", "short_id": "s1", "time": "2000-01-01T00:00:00Z"}}]))
elif "ls" in a:
    for n in range(4):
        print(json.dumps({{"type": "file", "path": "{live}/f%d" % n, "size": SIZE}}))
elif "restore" in a:
    t, p = a[a.index("--target") + 1], a[a.index("--include") + 1]
    up = os.path.dirname(t)
    if sum(len(f) for _d, _s, f in os.walk(up)):
        sys.exit("an earlier file is still there")
    os.makedirs(t + os.path.dirname(p), exist_ok=True)
    shutil.copy(p, t + p)
""")
    fake.chmod(0o755)
    text = fake.read_text()
    out = tmp_path / "outbox"
    out.mkdir()
    dest = {"show": "r1", "cmd": [str(fake)], "filter": [], "maps": []}

    def go(size, dests):
        fake.write_text(text.replace("SIZE", str(size)))
        cfg = {"title": "p", "name": "p", "n_files": 20, "max_mb": 1 << 40, "dests": dests, "outbox": {"dir": str(out), "gid": os.getgid()}}
        (tmp_path / "d.py").write_text(BM.BR_DRILL_PY.replace("@@TITLE@@", "p").replace("@@CFG@@", repr(json.dumps(cfg))))
        for f in out.iterdir():
            f.unlink()
        r = subprocess.run(["python3", "-I", str(tmp_path / "d.py")], capture_output=True, text=True, timeout=120,
                           env={**os.environ, "TMPDIR": str(tmp_path), "PATH": f"{tmp_path}:{os.environ['PATH']}"})
        return r, json.loads(next(out.glob("*.json")).read_text())
    r, note = go(6, [dest])
    assert r.returncode == 0 and "RESULT: 4 identical, 0 changed since the backup, 0 failed" in r.stdout, r.stdout + r.stderr
    assert note["checkin"] == "fine"
    r, note = go(1 << 60, [dest])
    assert r.returncode == 1 and "RESULT: not tested" in r.stdout and "0 failed" not in r.stdout, r.stdout + r.stderr
    assert "couldn't test" in note["title"] and "Not tested: r1" in note["detail"]
    r, note = go(6, [{**dest, "show": "r0", "maps": None}, dest])       # (something that breaks inside one destination)
    assert r.returncode == 1 and "RESULT: 4 identical, 0 changed since the backup, 1 failed" in r.stdout, r.stdout + r.stderr
    assert "failed" in note["title"] and "r0" in note["detail"] and "r1" not in note["detail"]


@pytest.mark.parametrize("several", [False, True])
def test_tar_exclude_with_a_slash_never_takes_more_than_it_says(world, several):
    """"data/" in a job for …/data became a pattern for the job's own folder: an empty archive, "made". "*/" took everything,
    ".*/" files like .env."""
    needs("tar")
    tmp, src, _pw, job = world
    for f in ("data/x", "deep/data/x", "keep/f", ".cache/x"):
        (src / f).parent.mkdir(parents=True, exist_ok=True)
        (src / f).write_text("x")
    (src / ".env").write_text("x")
    extra = {}
    if several:
        two = tmp / "two"
        two.mkdir()
        (two / "b.txt").write_text("x")
        assert BM.ensure_sync_marker(str(two))[0]
        extra["sources"] = [str(src), str(two)]
    dest = tmp / "t"
    run(job("tar", "r8more", dest, excludes="data/\n*/\n.*/\n", compression="none", **extra))
    names = subprocess.run(["tar", "-tf", str(next(dest.glob("r8more-*.tar")))], capture_output=True, text=True).stdout.split()
    has = lambda f: any(n.endswith("/data/" + f) or n == "data/" + f for n in names)  # noqa: E731
    assert has("a.txt") and has("keep/f") and has(".env"), names
    assert not has("data/x") and not has("deep/data/x") and not has(".cache/x"), names
    assert not several or any(n.endswith("two/b.txt") for n in names), names


def test_kopia_connection_of_the_same_place_written_otherwise(tmp_path, monkeypatch):
    """~/k is written into Kopia's file as the full path: taken for another repository, the app and the script named
    different connection files."""
    monkeypatch.setenv("HOME", str(tmp_path))
    cfg = tmp_path / "c.config"
    cfg.write_text(json.dumps({"storage": {"type": "filesystem", "config": {"path": str(tmp_path / "k")}}}))
    assert BM._kopia_connected_to(cfg, "~/k") is True and BM._kopia_connected_to(cfg, f"{tmp_path}//k/") is True
    assert BM._kopia_connected_to(cfg, f"{tmp_path}/k2") is False
