"""Found by the full-disk runs (2026-12-19): Kopia prints "Created snapshot" before its last pieces are written. With the disk full nothing
was saved, and the job said "saved, but some files couldn't be read"."""
import os
import shutil
import subprocess

from conftest import load_bm
from test_real_runs import home, needs, _job  # noqa: F401  (home: a fixture)

BM = load_bm()


def made(home, name):  # noqa: F811
    needs("kopia")
    tmp, src, pw = home
    repo = tmp / "krepo"
    repo.mkdir()
    job = {**_job(tmp, src, pw, repo=str(repo)), "name": name, "engine": "kopia"}
    ok, why = BM.generate_engine_backup_files(job, {"restic_jobs": [], "backup_jobs": [job], "backrest_jobs": [], "syncs": []})
    assert ok, why
    script = BM.backup_script_path("kopia", name)

    def run(path=""):
        env = {**os.environ, "PATH": (f"{path}:" if path else "") + os.environ["PATH"]}
        return subprocess.run(["bash", str(script)], env=env, capture_output=True, text=True, timeout=300)
    r = run()
    assert r.returncode == 0, r.stdout + r.stderr
    return tmp, src, repo, run


def test_a_snapshot_that_never_reached_the_disk_is_a_failed_backup(home):  # noqa: F811
    tmp, src, repo, run = made(home, "kfull")
    (src / "new.txt").write_text("new")
    real = shutil.which("kopia")
    for n, last in enumerate(("flush error: error flushing contents: can't save pack data blob: no space left on device", "ERROR something else")):
        fake = tmp / f"bin{n}"
        fake.mkdir()
        (fake / "kopia").write_text('#!/bin/bash\nif [[ " $* " == *" snapshot create "* ]]; then\n'
                                    '  echo "Created snapshot with root k0022c0a59395eb92728fefdd10efe0ec and ID c23baddd29d03ef41ce08799a40c0912 in 0s" >&2\n'
                                    f'  echo "{last}" >&2; exit 1\nfi\nexec {real} "$@"\n')
        (fake / "kopia").chmod(0o755)
        r = run(str(fake))
        assert r.returncode != 0 and "saved, but" not in r.stdout and "0 of 1" in r.stdout, r.stdout[-1500:]
    r = run()
    assert r.returncode == 0, r.stdout


def test_a_file_that_cant_be_read_is_still_a_warning(home):  # noqa: F811
    """Kopia ends with an error then too, and the snapshot is there."""
    tmp, src, repo, run = made(home, "kread")
    (src / "new.txt").write_text("new")
    (src / "closed.txt").write_text("x")
    (src / "closed.txt").chmod(0)
    r = run()
    assert r.returncode == 0 and "saved, but some files couldn't be read" in r.stdout, r.stdout[-1500:]
