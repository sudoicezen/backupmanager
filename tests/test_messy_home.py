"""The messy-home run itself (BM_KEEP_HOME / BM_DIRTY_HOME in conftest.py, tools/messy-home.sh): what one run leaves in its
home is kept, and the next run starts from it, so a test that only passes in a clean home fails there."""
import os
import subprocess
import sys
from pathlib import Path

TESTS = Path(__file__).resolve().parent

LEAVE = '''import os
from pathlib import Path
def test_leave_something():
    h = Path(os.environ["HOME"])
    (h / ".config" / "backupmanager" / "restic-secrets").mkdir(parents=True, exist_ok=True)
    (h / ".config" / "backupmanager" / "restic-secrets" / "my-files.pass").write_text("left behind")
    (h / "scripts").mkdir(exist_ok=True)
    os.symlink("/nowhere/at/all", h / "scripts" / "dangling")
'''
NEEDS_CLEAN = '''import os
from pathlib import Path
def test_needs_a_clean_home():
    assert not (Path(os.environ["HOME"]) / ".config/backupmanager/restic-secrets/my-files.pass").exists()
def test_its_own_stand_ins_are_fresh():
    h = Path(os.environ["HOME"])
    assert "disabled in tests" in (h / ".stand-ins" / "sudo").read_text() and os.environ["PATH"].startswith(str(h / ".stand-ins"))
'''


STUCK = '''import threading, time
def test_leaves_a_thread_running():
    threading.Thread(target=time.sleep, args=(120,)).start()
'''


def _run(tmp_path, name: str, code: str, *more, **env) -> subprocess.CompletedProcess:
    (tmp_path / name).write_text(code)
    e = {k: v for k, v in os.environ.items() if k not in ("BM_KEEP_HOME", "BM_DIRTY_HOME", "PYTEST_XDIST_WORKER", "HOME")}
    e |= {"PYTHONPATH": str(TESTS), "HOME": str(tmp_path / "outer-home")} | env
    return subprocess.run([sys.executable, "-m", "pytest", "-q", "-rA", "-p", "no:cacheprovider", "-p", "conftest", "-p", "no:randomly",
                           "--rootdir", str(tmp_path), *more, str(tmp_path / name)], cwd=tmp_path, env=e,
                          capture_output=True, text=True, timeout=600)


def test_a_kept_home_makes_a_clean_home_test_fail(tmp_path):
    kept = tmp_path / "kept"
    r = _run(tmp_path, "test_one.py", LEAVE, BM_KEEP_HOME=str(kept))
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
    home = kept / "main"
    assert (home / ".config/backupmanager/restic-secrets/my-files.pass").read_text() == "left behind"
    assert (home / "scripts" / "dangling").is_symlink()                     # (kept as the link it was)
    assert not (home / ".stand-ins").exists() and not (home / ".run").exists()
    r = _run(tmp_path, "test_two.py", NEEDS_CLEAN)                         # (a clean home: passes)
    assert r.returncode == 0, r.stdout[-2000:]
    r = _run(tmp_path, "test_two.py", NEEDS_CLEAN, BM_DIRTY_HOME=str(kept))  # (the messy one: that test fails, the other not)
    assert r.returncode == 1 and "1 failed, 1 passed" in r.stdout, r.stdout[-2000:]
    assert "test_needs_a_clean_home" in r.stdout


def test_an_empty_messy_home_folder_is_said(tmp_path):
    (tmp_path / "empty").mkdir()
    r = _run(tmp_path, "test_two.py", NEEDS_CLEAN, BM_DIRTY_HOME=str(tmp_path / "empty"))
    assert r.returncode != 0 and "no kept home in it" in r.stdout + r.stderr


def test_a_kept_homes_own_stand_ins_never_replace_the_runs(tmp_path):
    kept = tmp_path / "kept" / "gw0"                       # (made by hand: a kept home never holds them, but if one did…)
    (kept / ".stand-ins").mkdir(parents=True)
    (kept / ".stand-ins" / "sudo").write_text("#!/bin/sh\nexec /usr/bin/sudo \"$@\"\n")
    r = _run(tmp_path, "test_two.py", NEEDS_CLEAN, BM_DIRTY_HOME=str(tmp_path / "kept"))
    assert r.returncode == 0, r.stdout[-2000:]          # (its own fresh stand-ins: "disabled in tests")


def test_a_worker_left_waiting_on_a_thread_still_keeps_its_home(tmp_path):
    kept = tmp_path / "kept"
    r = _run(tmp_path, "test_stuck.py", STUCK, "-n", "1", BM_KEEP_HOME=str(kept))
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
    assert (kept / "gw0").is_dir(), sorted(p.name for p in kept.iterdir()) if kept.exists() else "nothing kept"
    assert "sleep" in (kept / "gw0.threads").read_text()                    # (and the thread that held it is named)


def test_two_kept_homes_with_the_same_link_both_go_in(tmp_path):
    for w, to in (("gw0", "first"), ("gw1", "second")):        # (kopia's cli-logs/latest.log is in every worker's home)
        (tmp_path / "kept" / w / "logs").mkdir(parents=True)
        os.symlink(to, tmp_path / "kept" / w / "logs" / "latest.log")
    r = _run(tmp_path, "test_link.py", '''import os
from pathlib import Path
def test_the_later_link_won():
    assert os.readlink(Path(os.environ["HOME"]) / "logs" / "latest.log") == "second"
''', BM_DIRTY_HOME=str(tmp_path / "kept"))
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
