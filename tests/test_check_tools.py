"""The checks on the work itself, checked: tools/before-push.sh refuses what it should, tools/shuffle-tests.sh says "checked"
only after a whole run in a new order, and tools/sabotage.py tells a noticed break from an unnoticed one (and says
"checked" only when it broke something). Each runs on a copy with stand-ins for git's remote, gh and pytest."""
import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "init.defaultBranch=main",
       "-c", "commit.gpgsign=false"]


def _sh(cmd, cwd, **kw):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=120, **kw)


# --- tools/before-push.sh ---------------------------------------------------------------------------------------

def _repo(tmp_path, app="app v2\n", origin_app="app v1\n", timeout="600"):
    """A small project: before-push.sh, a stand-in build.py, the workflow's time limit, an app file; origin/main has
    ORIGIN_APP. Returns (folder, env, the app's hash)."""
    r = tmp_path / "r"
    (r / "tools").mkdir(parents=True)
    (r / ".github" / "workflows").mkdir(parents=True)
    shutil.copy(ROOT / "tools" / "before-push.sh", r / "tools")
    (r / "tools" / "build.py").write_text("import os, sys\nsys.exit(int(os.environ.get('BUILD_RC', '0')))\n")
    (r / ".github" / "workflows" / "tests.yml").write_text(f"run: pytest --timeout={timeout}\n")
    (r / "backupmanager.py").write_text(origin_app)
    _sh(GIT + ["init", "-q"], r)
    _sh(GIT + ["add", "-A"], r)
    _sh(GIT + ["commit", "-qm", "one"], r)
    _sh(GIT + ["clone", "-q", "--bare", str(r), str(tmp_path / "origin.git")], tmp_path)
    _sh(GIT + ["remote", "add", "origin", str(tmp_path / "origin.git")], r)
    _sh(GIT + ["fetch", "-q", "origin"], r)
    (r / "backupmanager.py").write_text(app)
    _sh(GIT + ["commit", "-qam", "two"], r)
    b = tmp_path / "bin"
    b.mkdir()
    (b / "gh").write_text('#!/bin/bash\n[ -n "${GH_LAST:-}" ] || exit 1\nprintf "%s\\n" "$GH_LAST"\n')
    (b / "gh").chmod(0o755)
    checks = tmp_path / "checks"
    checks.mkdir()
    env = {"PATH": f"{b}:{os.environ['PATH']}", "HOME": str(tmp_path), "BM_CHECKS": str(checks),
           "GH_LAST": "completed success 7"}
    return r, env, hashlib.sha256(app.encode()).hexdigest()[:16]


def _stamp(env, app, *kinds, name="run.log"):
    Path(env["BM_CHECKS"], name).write_text("".join(f"some output\nchecked app {app}: {k}\n" for k in kinds))


def _push(r, env, *args):
    p = _sh(["bash", "tools/before-push.sh", *args], r, env=env)
    return p.returncode, p.stdout


ALL = ("walk", "sabotage", "shuffle", "messy")


def test_before_push_ready_when_all_is_done(tmp_path):
    r, env, app = _repo(tmp_path)
    _stamp(env, app, *ALL)
    rc, out = _push(r, env)
    assert rc == 0 and out.rstrip().endswith("Ready to push.") and "❌" not in out, out


def test_before_push_each_missing_check_is_refused_by_name(tmp_path):
    for k in ALL:
        r, env, app = _repo(tmp_path / k)
        _stamp(env, app, *[x for x in ALL if x != k])
        rc, out = _push(r, env)
        assert rc == 1 and f"❌ {k}: not run" in out and out.count("❌") == 1, (k, out)


def test_before_push_a_check_on_another_app_file_doesnt_count(tmp_path):
    r, env, app = _repo(tmp_path)
    _stamp(env, "0123456789abcdef", *ALL)
    _stamp(env, app, "walk", "sabotage", "messy", name="b.log")
    Path(env["BM_CHECKS"], "c.log").write_text(f"checked app {app}: shuffle (only part of it)\n")   # (not the whole line)
    rc, out = _push(r, env)
    assert rc == 1 and "❌ shuffle" in out and "❌ walk" not in out, out


def test_before_push_tests_only_need_no_checks(tmp_path):
    r, env, _app = _repo(tmp_path, app="same\n", origin_app="same\n")
    (r / "notes.txt").write_text("x")
    _sh(GIT + ["add", "-A"], r)
    _sh(GIT + ["commit", "-qm", "a text"], r)
    rc, out = _push(r, env)
    assert rc == 0 and "tests or texts only" in out, out


def test_before_push_refuses_what_was_forgotten(tmp_path):
    cases = {"uncommitted": ({}, "not everything is committed"),
             "build": ({"BUILD_RC": "1"}, "don't match src/"),
             "red": ({"GH_LAST": "completed failure 9"}, "isn't green"),
             "no answer": ({"GH_LAST": ""}, "couldn't ask GitHub"),
             "running": ({"GH_LAST": "in_progress  9"}, "isn't green")}
    for name, (extra, words) in cases.items():
        r, env, app = _repo(tmp_path / name.replace(" ", "-"))
        _stamp(env, app, *ALL)
        if name == "uncommitted":
            (r / "new.txt").write_text("x")
        rc, out = _push(r, env | extra)
        assert rc == 1 and words in out and out.rstrip().endswith("Not ready: don't push."), (name, out)


def test_before_push_shorter_time_limit_on_github_is_refused(tmp_path):
    r, env, app = _repo(tmp_path, timeout="180")
    _sh(GIT + ["commit", "-qam", "x", "--allow-empty"], r)
    _stamp(env, app, *ALL)
    rc, out = _push(r, env)
    assert rc == 1 and "less time" in out and "180" in out, out


def test_before_push_a_red_run_once_explained_is_let_through(tmp_path):
    r, env, app = _repo(tmp_path)
    _stamp(env, app, *ALL)
    rc, out = _push(r, env | {"GH_LAST": "completed failure 9"}, "--red-explained", "a slow runner")
    assert rc == 0 and "explained: a slow runner" in out, out


# --- tools/shuffle-tests.sh -------------------------------------------------------------------------------------

def _shuffle(tmp_path, *args, rc=0, files=("test_a.py", "test_b.py")):
    """Runs a copy of shuffle-tests.sh with a stand-in python that records how it was called."""
    (tmp_path / "tools").mkdir(parents=True, exist_ok=True)
    (tmp_path / "tests").mkdir(exist_ok=True)
    shutil.copy(ROOT / "tools" / "shuffle-tests.sh", tmp_path / "tools")
    shutil.copy(ROOT / "tools" / "whole-run.sh", tmp_path / "tools")
    (tmp_path / "backupmanager.py").write_text("app\n")
    for f in files:
        (tmp_path / "tests" / f).write_text("")
    py = tmp_path / "py"
    py.write_text(f'#!/bin/bash\necho "BM_SHUFFLE=${{BM_SHUFFLE:-}} $*" >> "{tmp_path}/calls"\necho "3 passed"\nexit {rc}\n')
    py.chmod(0o755)
    p = _sh(["bash", str(tmp_path / "tools" / "shuffle-tests.sh"), *args], tmp_path, env={"PATH": os.environ["PATH"], "PY": str(py)})
    calls = (tmp_path / "calls").read_text().splitlines() if (tmp_path / "calls").exists() else []
    return p.returncode, p.stdout, calls


STAMP = f"checked app {hashlib.sha256(b'app' + bytes([10])).hexdigest()[:16]}: shuffle"


def test_shuffle_a_whole_run_in_a_new_order_says_checked(tmp_path):
    for i, args in enumerate([("355",), ("355", "-rs", "-n", "3"), ("7", "-q", "-x", "-n3", "--timeout=900", "-p", "no:cacheprovider")]):
        rc, out, calls = _shuffle(tmp_path / str(i), *args)
        assert rc == 0 and STAMP in out.splitlines(), (args, out)
        assert calls and calls[0].startswith(f"BM_SHUFFLE={args[0]} "), calls       # (the order really is asked for)


def test_shuffle_a_choice_of_tests_never_says_checked(tmp_path):
    for i, args in enumerate([("1", "-k", "sync"), ("1", "-m", "slow"), ("1", "--ignore=test_a.py"), ("1", "test_a.py"),
                              ("1", "--lf"), ("1", "--deselect", "x"), ("1", "-p", "no:randomly"), ("1", "-n"),
                              ("1", "tests/"), ("1", "-ktest")]):
        rc, out, _calls = _shuffle(tmp_path / str(i), *args)
        assert rc == 0 and "checked app" not in out, (args, out)


def test_shuffle_a_failed_run_never_says_checked(tmp_path):
    rc, out, _ = _shuffle(tmp_path, "5", rc=1)
    assert rc == 1 and "checked app" not in out


def test_shuffle_alone_runs_every_file_by_itself(tmp_path):
    rc, out, calls = _shuffle(tmp_path / "ok", "--alone")
    assert rc == 0 and STAMP in out and len(calls) == 2 and calls[0].endswith("test_a.py") and calls[1].endswith("test_b.py")
    rc, out, _ = _shuffle(tmp_path / "bad", "--alone", rc=1)
    assert rc == 1 and "❌ test_a.py" in out and "checked app" not in out


def test_the_order_hook_really_shuffles(monkeypatch):
    from conftest import pytest_collection_modifyitems as hook
    def order(seed):
        items = list(range(60))
        if seed is None:
            monkeypatch.delenv("BM_SHUFFLE", raising=False)
        else:
            monkeypatch.setenv("BM_SHUFFLE", seed)
        hook(items)
        return items
    assert order(None) == list(range(60))
    assert order("355") != list(range(60)) and sorted(order("355")) == list(range(60))
    assert order("355") == order("355") and order("355") != order("356")


def _messy(tmp_path, *args, rc=0):
    """Runs a copy of messy-home.sh from tests/ (as the wall does) with a stand-in python that records how it was called."""
    (tmp_path / "tools").mkdir(parents=True, exist_ok=True)
    (tmp_path / "tests").mkdir(exist_ok=True)
    (tmp_path / "kept" / "gw0").mkdir(parents=True, exist_ok=True)
    for t in ("messy-home.sh", "whole-run.sh"):
        shutil.copy(ROOT / "tools" / t, tmp_path / "tools")
    (tmp_path / "backupmanager.py").write_text("app\n")
    py = tmp_path / "py"
    py.write_text(f'#!/bin/bash\necho "BM_DIRTY_HOME=${{BM_DIRTY_HOME:-}} $*" >> "{tmp_path}/calls"\necho "3 passed"\nexit {rc}\n')
    py.chmod(0o755)
    p = _sh(["bash", "../tools/messy-home.sh", str(tmp_path / "kept"), *args], tmp_path / "tests",
            env={"PATH": os.environ["PATH"], "PY": str(py), "TMPDIR": str(tmp_path)})
    calls = (tmp_path / "calls").read_text().splitlines() if (tmp_path / "calls").exists() else []
    return p.returncode, p.stdout, calls


def test_messy_a_whole_run_says_checked_and_uses_temp_folders_of_its_own(tmp_path):
    names = set()
    for i in range(2):
        rc, out, calls = _messy(tmp_path / str(i), "-n", "3")
        assert rc == 0 and STAMP.replace(": shuffle", ": messy") in out.splitlines(), out
        assert calls[0].startswith(f"BM_DIRTY_HOME={tmp_path / str(i) / 'kept'} "), calls
        base = [a for a in calls[0].split() if a.startswith("--basetemp=")]
        assert len(base) == 1 and not Path(base[0][11:]).exists(), calls     # (new each time: pytest empties it)
        names.add(Path(base[0][11:]).name)
    assert len(names) == 2                                                    # (never the names of an earlier run)


def test_messy_a_choice_of_tests_or_a_failed_run_never_says_checked(tmp_path):
    for i, args in enumerate([("-k", "sync"), ("test_a.py",), ("--lf",), ("-m", "slow")]):
        rc, out, _ = _messy(tmp_path / str(i), *args)
        assert rc == 0 and "checked app" not in out, (args, out)
    rc, out, _ = _messy(tmp_path / "bad", rc=1)
    assert rc == 1 and "checked app" not in out


# --- tools/sabotage.py ------------------------------------------------------------------------------------------

REPO_KEY = "src/lib/37_snapshot_browser_find_exclude.py"


def _lines_of(name: str, what: str) -> tuple[int, int]:
    lines = (ROOT / name).read_text().splitlines()
    first = next(i for i, ln in enumerate(lines, 1) if ln.startswith(what))
    last = next(i for i in range(first, len(lines)) if not lines[i].strip()) or first
    return first, last


def _sabotage(where, *args):
    p = subprocess.run([sys.executable, str(ROOT / "tools" / "sabotage.py"), where, "--max", "2", *args],
                       capture_output=True, text=True, timeout=1800, env=os.environ | {"PY": sys.executable})
    return p.returncode, p.stdout


def test_sabotage_that_breaks_nothing_never_says_checked():
    first, _last = _lines_of(REPO_KEY, "def repo_key")
    rc, out = _sabotage(f"{REPO_KEY}:{first + 1}-{first + 2}", "-k", "nothing")      # (its doc text: nothing to break)
    assert rc == 2 and "could be broken" in out and "checked app" not in out, out


@pytest.mark.timeout(1800)   # (only against a hang: two sabotage runs, each several pytest runs, took >600 s on a busy computer, 2026-12-22)
def test_sabotage_tells_noticed_from_unnoticed():
    first, last = _lines_of(REPO_KEY, "def repo_key")
    rc, out = _sabotage(f"{REPO_KEY}:{first}-{last}", "--files", "test_screens.py", "-k", "test_review2_tier2_and_3")
    assert "unbroken: 1 passed" in out and "✅" in out and "checked app" in out, out
    rc, out = _sabotage(f"{REPO_KEY}:{first}-{last}", "--files", "test_weekly_check.py", "-k", "quiet_week")
    assert rc == 1 and "❌ nobody noticed" in out and "2 of 2 breaks went unnoticed" in out, out
    assert "checked app" not in out, out        # (a break nobody noticed: not a pass — it said "checked" until 2026-12-21)


def test_sabotage_on_tests_that_fail_already_teaches_nothing():
    first, last = _lines_of(REPO_KEY, "def repo_key")
    rc, out = _sabotage(f"{REPO_KEY}:{first}-{last}", "-k", "there_is_no_test_by_this_name")
    assert rc == 2 and "don't pass on the code as it is" in out and "checked app" not in out, out


@pytest.mark.parametrize("tool", ["before-push.sh", "shuffle-tests.sh", "sabotage.py", "messy-home.sh", "walk.py", "upstream-check.sh"])
def test_every_check_has_tests_of_its_own(tool):
    """A check nobody has tested is a promise, not a check (the owner, 2026-12-20)."""
    text = "".join(p.read_text() for p in (ROOT / "tests").glob("test_*.py"))
    assert f"tools/{tool}" in text or f'"{tool}"' in text, f"tools/{tool} has no test that runs it"


# --- tools/real-sudo-check.py -------------------------------------------------------------------------------------

def _real_sudo_check():
    import importlib.util
    spec = importlib.util.spec_from_file_location("real_sudo_check", ROOT / "tools" / "real-sudo-check.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_real_sudo_check_types_only_into_sudos_own_question():
    """Its first version typed the test password whenever a line said "password" (a step's name, sudo's "3 incorrect
    password attempts"): into the terminal with echo on, so it was printed, and two steps were lost."""
    prompt = _real_sudo_check().PROMPT
    for asks in (b"[sudo] password for bmsudo: ", b"[sudo: authenticate] Password: ", b"Password:"):
        assert prompt.search(asks), asks
    for says in (b'@@{"step": "refuses-before-password", "ok": true', b"sudo: 3 incorrect password attempts",
                 b"Sorry, try again.", b"[sudo] password for bmsudo: \r\nok"):
        assert not prompt.search(says), says


def test_real_sudo_check_runs_only_on_a_marked_throwaway_computer(tmp_path, monkeypatch):
    mod = _real_sudo_check()
    monkeypatch.setattr(mod, "MARK", str(tmp_path / "not-there"))
    ran = []
    monkeypatch.setattr(mod, "sh", lambda *a, **k: ran.append(a))
    monkeypatch.setattr(sys, "argv", ["real-sudo-check.py"])
    assert mod.main() == 2
    assert ran == []          # (not even sudo -n true: nothing touched before the mark is seen)
