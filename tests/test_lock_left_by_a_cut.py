"""Found while reading the results of the power-cut runs (2026-12-19): a clean-up or check that was cut off leaves an exclusive lock.
The next backup waited 10 minutes for it and then failed (a job), or failed at once (a Backrest plan)."""
import json
import os
import signal
import subprocess
import time

import pytest

from conftest import load_bm
from test_real_runs import home, needs, _job  # noqa: F401  (home: a fixture)

BM = load_bm()


def quick(text: str) -> str:
    """The script as it is, with minutes turned into seconds (and blind to the restics of the tests beside this one)."""
    for a, b in (("if age < 400:", "if age < 9:"), ("others = True", "others = False"), ("--retry-lock 10m", "--retry-lock 2s")):
        assert a in text or a.startswith("--"), a
        text = text.replace(a, b)
    return text


def whole(locks) -> list[str]:
    """The locks written to the end (restic writes "…-tmp-…" first: cut off there, nothing is locked)."""
    return [n for n in os.listdir(locks) if len(n) == 64]


def cut_off_check(env: dict) -> None:
    """A real `restic check`, killed the moment it holds its lock."""
    locks = os.path.join(env["RESTIC_REPOSITORY"], "locks")
    for _ in range(20):
        p = subprocess.Popen(["restic", "check", "--read-data"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        while p.poll() is None and not whole(locks):
            time.sleep(0.002)
        p.send_signal(signal.SIGKILL)
        p.wait()
        if whole(locks):
            return
    raise AssertionError("couldn't leave a lock behind")


def snaps(env: dict) -> int:
    return len(json.loads(subprocess.run(["restic", "--no-lock", "snapshots", "--json"], env=env, capture_output=True, text=True).stdout))


def test_a_job_goes_on_after_a_clean_up_that_was_cut_off(home, monkeypatch):  # noqa: F811
    needs("restic")
    tmp, src, pw = home
    repo = tmp / "repo"
    job = {**_job(tmp, src, pw, repo=str(repo)), "name": "cutlock"}
    BM.generate_restic_backup_files(job, {"restic_jobs": [job], "backup_jobs": [], "backrest_jobs": [], "syncs": []})
    script = BM.backup_script_path("restic", "cutlock")
    script.write_text(quick(script.read_text()))
    env = {**os.environ, "RESTIC_REPOSITORY": str(repo), "RESTIC_PASSWORD_FILE": str(pw), "BM_LOCK_POLL": "1"}
    r = subprocess.run(["bash", str(script)], env=env, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    cut_off_check(env)
    r = subprocess.run(["bash", str(script)], env=env, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and snaps(env) == 2, r.stdout + r.stderr
    assert not whole(repo / "locks")


@pytest.mark.parametrize("left", ["cut off", "in use"])
def test_a_plan_waits_for_the_lock_and_never_takes_a_live_one(tmp_path, left):
    """The plan's own function. A lock that's in use stays, and the wait ends by itself."""
    needs("restic")
    job = {"name": "docs", "plan_id": "docs", "uri": "/r", "env": {}, "rclone_conf": "", "paths": ["/srv/d"], "maps": [], "tags": ["plan:docs"],
           "excludes": [], "iexcludes": [], "flags": [], "repo_flags": [], "retention": {"keep-last": 1}, "host": "h", "webhook": ""}
    text = BM.br_script(job)
    fn = quick(text[text.index("bm_lock_wait() {"):text.index("\n}\n", text.index("bm_lock_wait() {")) + 3])
    assert text.count("\n    bm_lock_wait\n") == 1 and text.index("\n    bm_lock_wait\n") < text.index("export BM_PARENT; BM_PARENT=$(bm_last_snap)")
    (tmp_path / "pw").write_text("pw\n")
    (tmp_path / "d").mkdir()
    (tmp_path / "d" / "f").write_bytes(os.urandom(3_000_000))
    env = {**os.environ, "RESTIC_REPOSITORY": str(tmp_path / "repo"), "RESTIC_PASSWORD_FILE": str(tmp_path / "pw"), "BM_LOCK_POLL": "1"}
    subprocess.run(["restic", "init"], env=env, check=True, capture_output=True)
    live = None
    if left == "cut off":
        cut_off_check(env)
    else:
        # (a check that really goes on: its process is stopped in the middle, its lock stays and is its own)
        locks = tmp_path / "repo" / "locks"
        for _ in range(20):
            live = subprocess.Popen(["restic", "check", "--read-data"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            while live.poll() is None and not whole(locks):
                time.sleep(0.002)
            live.send_signal(signal.SIGSTOP)
            time.sleep(0.1)
            if whole(locks):
                break
            live.kill()
            live.wait()
        env["BM_LOCK_WAIT"] = "12"
    t0 = time.time()
    try:
        r = subprocess.run(["bash", "-c", f"FLAGS=()\n{fn}\nbm_lock_wait"], env=env, capture_output=True, text=True, timeout=120)
        assert r.returncode == 0 and "waiting" in r.stdout, r.stdout + r.stderr
        if live:
            assert whole(locks) and "Stale" not in r.stdout and time.time() - t0 >= 11, r.stdout
            return
    finally:
        if live:
            live.kill()
            live.wait()
    b = subprocess.run(["restic", "backup", "-q", str(tmp_path / "d")], env=env, capture_output=True, text=True, timeout=60)
    assert b.returncode == 0 and "Stale locks left" in r.stdout, r.stdout + b.stderr


def test_no_lock_no_waiting(tmp_path):
    """A repository with no lock, one that can't be read, and a lock that doesn't stand in the way: on at once."""
    fake = tmp_path / "restic"
    fn = BM.restic_lock_wait_bash("restic", "echo")
    for body in ("exit 0", "exit 1",
                 """case "$*" in *list*) echo abc;; *cat*) echo '{"exclusive": false, "hostname": "another", "time": "2026-01-01T00:00:00Z", "pid": 1}';; esac"""):
        fake.write_text(f"#!/bin/bash\n{body}\n")
        fake.chmod(0o755)
        r = subprocess.run(["bash", "-c", f"{fn}\nbm_lock_wait"], env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "BM_LOCK_POLL": "30"},
                           capture_output=True, text=True, timeout=20)
        assert r.returncode == 0 and not r.stdout, body + r.stdout + r.stderr
