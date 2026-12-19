"""Found by the full-disk runs (2026-12-19): on a drive that fills up in the middle of a file, Borg went on, finished a broken backup and
ended with a warning. The job said "finished with warnings", and the repository stayed damaged. (tools/root-checks.sh fills a real drive.)"""
import os
import shutil
import subprocess

from conftest import load_bm
from test_real_runs import home, needs, _job  # noqa: F401  (home: a fixture)

BM = load_bm()


def made(home, name, **more):  # noqa: F811
    needs("borg")
    tmp, src, pw = home
    repo = tmp / "brepo"
    job = {**_job(tmp, src, pw, repo=str(repo)), "name": name, "engine": "borg", **more}
    ok, why = BM.generate_engine_backup_files(job, {"restic_jobs": [], "backup_jobs": [job], "backrest_jobs": [], "syncs": []})
    assert ok, why
    script = BM.backup_script_path("borg", name)

    def run(*args, path=""):
        env = {**os.environ, "PATH": (f"{path}:" if path else "") + os.environ["PATH"]}
        return subprocess.run(["bash", str(script), *args], env=env, capture_output=True, text=True, timeout=300)
    r = run()
    assert r.returncode == 0, r.stdout + r.stderr
    return tmp, src, repo, run


def kept_free(repo):
    return [x.split("=")[1].strip() for x in (repo / "config").read_text().splitlines() if x.startswith("additional_free_space")]


def fake_borg(tmp, body):
    d = tmp / "fakebin"
    d.mkdir(exist_ok=True)
    (d / "borg").write_text(f'#!/bin/bash\nREAL={shutil.which("borg")}\n{body}\nexec "$REAL" "$@"\n')
    (d / "borg").chmod(0o755)
    return str(d)


def test_borg_keeps_some_space_free(home):  # noqa: F811
    tmp, src, repo, run = made(home, "broom")
    assert kept_free(repo) == ["64M"]
    cfg = repo / "config"
    cfg.write_text(cfg.read_text().replace("additional_free_space = 64M", "additional_free_space = 2G"))
    assert run().returncode == 0
    assert kept_free(repo) == ["2G"]            # (your own number)


def test_a_drive_that_filled_up_is_a_failed_backup(home):  # noqa: F811
    tmp, src, repo, run = made(home, "bfull")
    path = fake_borg(tmp, 'if [[ "$1" == create ]]; then "$REAL" "$@"; echo "a/b.bin: read: [Errno 28] No space left on device" >&2; exit 1; fi')
    r = run(path=path)
    assert r.returncode != 0 and "finished with warnings" not in r.stdout and "0 of 1" in r.stdout, r.stdout[-1500:]
    assert "no space left there" in r.stdout


def test_a_file_that_cant_be_read_is_still_a_warning(home):  # noqa: F811
    tmp, src, repo, run = made(home, "bread")
    path = fake_borg(tmp, 'if [[ "$1" == create ]]; then "$REAL" "$@"; echo "a/b.bin: open: [Errno 13] Permission denied" >&2; exit 1; fi')
    r = run(path=path)
    assert r.returncode == 0 and "couldn't be read" in r.stdout, r.stdout[-1500:]


def test_old_backups_can_go_from_a_full_drive(home):  # noqa: F811
    """With that space kept free, Borg refuses to remove anything on a full drive: the one thing that would help."""
    tmp, src, repo, run = made(home, "bthin", keep_daily=1, keep_weekly=0, keep_monthly=0, keep_yearly=0)
    path = fake_borg(tmp, 'if [[ "$1" =~ ^(prune|compact)$ ]] && grep -q "^additional_free_space = 64M" ' + f"'{repo}/config'" +
                     '; then\n  echo "Insufficient free space to complete transaction (required: 64.17 MB, available: 1.00 MB)." >&2; exit 2\nfi')
    r = run("--prune-only", path=path)
    assert r.returncode == 0, r.stdout[-1500:] + r.stderr[-500:]
    assert kept_free(repo) == ["64M"]           # (set again after)
    cfg = repo / "config"                       # a number of your own isn't touched: said, and left to you
    cfg.write_text(cfg.read_text().replace("additional_free_space = 64M", "additional_free_space = 3G"))
    path = fake_borg(tmp, 'if [[ "$1" == prune ]]; then echo "Insufficient free space to complete transaction (required: 3 GB, available: 1 MB)." >&2; exit 2; fi')
    assert run("--prune-only", path=path).returncode != 0
    assert kept_free(repo) == ["3G"]
