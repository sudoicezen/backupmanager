"""Shared set-up for the headless screen tests.

backupmanager is loaded from the repository with HOME pointed at a throw-away folder, so nothing on the test
machine is touched. Root, terminal and network actions are stubbed: the tests check that every page, button,
menu and dialog works, not that sudo or a real disk does.
"""
import builtins
import contextlib
import importlib.util
import json
import os
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
# In a user namespace (the test wall) root's files show as "nobody" and / as yours: a check that a folder is root's
# own can't pass there. Everywhere else (CI, a plain run) these tests run as always.
ROOT_OWNS_SYSTEM = os.stat("/usr").st_uid == 0 and os.stat("/").st_uid == 0
needs_root_owned_system = pytest.mark.skipif(not ROOT_OWNS_SYSTEM, reason="root's files don't show as root's here (a user namespace)")
_HOME = tempfile.mkdtemp(prefix="bm-test-home-")
os.environ["HOME"] = _HOME
# (the runtime folder too: private login files and the outbox's spare copy go there — never into this computer's own)
os.environ["XDG_RUNTIME_DIR"] = str(Path(_HOME) / ".run")
(Path(_HOME) / ".run").mkdir(mode=0o700)
os.environ.pop("SSH_CONNECTION", None)
(Path(_HOME) / ".config" / "backupmanager").mkdir(parents=True, exist_ok=True)


def _stand_ins() -> None:
    """Nothing a test starts reaches the real desktop, session or root, also from inside a bash script (a made-up "storage
    full" alert popped up on somebody's screen). A test's own stand-ins go in front of these."""
    folder = Path(_HOME) / ".stand-ins"
    folder.mkdir()
    for names, body in ((("notify-send", "xdg-open", "zenity", "kdialog"), "exit 0"),
                        (("sudo", "pkexec", "systemctl", "systemd-run", "crontab"),
                         'echo "${0##*/} is disabled in tests" >&2; exit 1')):
        for n in names:
            (folder / n).write_text(f"#!/bin/sh\n{body}\n")
            (folder / n).chmod(0o755)
    # (curl only to this computer: a made-up alert address was really asked, on GitHub, and here each try took two minutes)
    (folder / "curl").write_text('''#!/bin/bash
for a in "$@"; do
    u="${a#url = }"; u="${u#\\"}"
    [[ "$u" =~ ^https?://(127\\.0\\.0\\.1|localhost|\\[::1\\])([:/]|$) ]] && continue
    [[ "$u" =~ ^(https?|ftp):// ]] && { echo "curl to $u is disabled in tests" >&2; exit 6; }
done
export PATH="${PATH//"$(dirname "$0")":/}"; exec curl "$@"
''')
    (folder / "curl").chmod(0o755)
    os.environ["PATH"] = f"{folder}:{os.environ.get('PATH', '/usr/bin:/bin')}"
    for k in ("DISPLAY", "WAYLAND_DISPLAY"):
        os.environ.pop(k, None)


_stand_ins()
_HOME_OWN = (".stand-ins", ".run")     # (made fresh by each run: never kept, never brought in)


def _messy_home() -> None:
    """The messy-home run (tools/messy-home.sh): BM_DIRTY_HOME=FOLDER starts every worker's home as a copy of what an
    earlier whole run left behind (kept with BM_KEEP_HOME), so a test that only passes in a clean home fails at once,
    instead of in one shuffled order out of many. (2026-12-20: six such tests were found one shuffled run at a time.)"""
    src = os.environ.get("BM_DIRTY_HOME")
    if not src or os.environ.get("BM_DIRTY_HOME_DONE"):     # (a program a test starts gets a clean home, as in any run: each one
        return                                             # copied all kept homes again, ~90 s, and terminal tests ran out of time, 2026-12-22)
    import shutil
    homes = sorted(p for p in Path(src).iterdir() if p.is_dir())
    assert homes, f"BM_DIRTY_HOME={src}: no kept home in it"
    for h in homes:                    # (every worker's leftovers, one over the other)
        try:
            shutil.copytree(h, _HOME, symlinks=True, dirs_exist_ok=True, ignore_dangling_symlinks=True,
                            ignore=lambda d, names: [n for n in names if d == str(h) and n in _HOME_OWN])
        except shutil.Error as e:      # (a link both homes have, like kopia's latest.log: the later one wins)
            for a, b, why in e.args[0]:
                if not (os.path.islink(a) and "File exists" in why):
                    raise
                os.unlink(b)
                os.symlink(os.readlink(a), b)
    # The clock notes say when this computer last ran something: in a home kept days ago, that's days ago with gaps of seconds,
    # which the app rightly takes for a clock that jumped, and it holds every clean-up by age for 14 days. Not leftovers of
    # a test, only of the home's age: they go. (2026-12-24: two tests failed only because the kept home was 3 days old.)
    home = Path(_HOME)
    for note in [home / ".cache" / "backupmanager" / "clock", *home.glob("scripts/logs/*/.*.clock")]:
        note.unlink(missing_ok=True)


_messy_home()


@pytest.fixture(autouse=True, scope="session")
def _messy_home_only_here():
    """Set only where tests run (the workers, or the one process): the programs they start skip _messy_home()."""
    if os.environ.get("BM_DIRTY_HOME"):
        os.environ["BM_DIRTY_HOME_DONE"] = "1"
    yield


_KEPT = []


def _keep_test_home() -> None:
    import shutil
    keep = os.environ.get("BM_KEEP_HOME")
    if keep and not _KEPT:             # (what this worker's tests left behind, for a messy-home run)
        _KEPT.append(1)
        to = Path(keep) / os.environ.get("PYTEST_XDIST_WORKER", "main")
        shutil.rmtree(to, ignore_errors=True)
        try:
            shutil.copytree(_HOME, to, symlinks=True, ignore=shutil.ignore_patterns(*_HOME_OWN),
                            ignore_dangling_symlinks=True)
        except (OSError, shutil.Error) as e:      # (a socket or unreadable file: what could be copied stays)
            print(f"BM_KEEP_HOME: not all of the home was kept: {e}"[:300], file=sys.stderr)
        import threading                   # (threads still running then hold the worker at exit: name them)
        left = [f"{t.name} {getattr(t, '_target', None)!r}" for t in threading.enumerate()
                if t.is_alive() and not t.daemon and t is not threading.main_thread()]
        if left:
            Path(f"{to}.threads").write_text("\n".join(left) + "\n")


def pytest_sessionfinish(session) -> None:
    # kept here, not only at exit: a worker whose tests left a thread running waits for it at exit and is ended
    # by pytest-xdist before an exit handler runs (test_messy_home.py shows it; one home of three went missing)
    _keep_test_home()


def _remove_test_home() -> None:     # (each run made its own throw-away HOME and left it behind: 1 GB after a while)
    import shutil
    _keep_test_home()                  # (a run that ended before its session finished)
    shutil.rmtree(_HOME, ignore_errors=True)


import atexit  # noqa: E402
atexit.register(_remove_test_home)


def load_bm():
    if "bm_under_test" in sys.modules:
        return sys.modules["bm_under_test"]
    spec = importlib.util.spec_from_file_location("bm_under_test", ROOT / "backupmanager.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["bm_under_test"] = mod
    sys.argv = ["backupmanager.py"]
    spec.loader.exec_module(mod)
    for mid in ("vmlab", "wireguard", "firewall", "sharing", "backrestimport", "uptime", "remotehealth", "disktools"):                 # built modules (modules/<name>.py): the lab & rehearsal, WireGuard
        ok, why = mod.load_namespace_module(mid)
        assert ok, why
    return mod


def write_sync_script(bm, path, state: dict, job: dict) -> str:
    """A sync's script written at `path` with its helper files beside it (as apply_sync_job writes them), for a test that
    runs a script it rendered itself. Returns the script's text."""
    path = Path(path)
    text = bm.render_sync_script(state, job, path)
    for kind, data in bm.sync_helper_files(state, job).items():
        bm.helper_path(path, kind).write_text(data, encoding="utf-8", errors="surrogateescape")
    path.write_text(text)
    return text


def write_state(bm) -> None:
    st = json.loads(json.dumps(bm.DEFAULT_STATE))
    st.update({"update_check": False, "tool_update_check": False, "plugins_enabled": sorted(bm.PLUGINS),
               "plugins_known": sorted(bm.PLUGINS), "modules_enabled": [], "addons_moved": ["uptime", "disktools"],
               "settings_format": bm.SETTINGS_FORMAT})     # (a current setup: not asked to rewrite older job files)
    bm.save_state(st)


ARGV_LEAKS: list[str] = []   # commands that only pretend to run (blocked or faked in tests) are checked here


def note_argv(cmd) -> None:
    """Any command a test blocks or fakes still goes through the secret check (they're the ones most likely to carry
    one: sudo env …, rclone config …)."""
    flat = " ".join(map(str, cmd)) if isinstance(cmd, (list, tuple)) else str(cmd)
    if "bmS3cr3tMark" in flat:
        ARGV_LEAKS.append(flat[:300])


@pytest.fixture()
def bm(monkeypatch):
    mod = load_bm()
    write_state(mod)
    App = mod.BackupManagerApp
    monkeypatch.setattr(App, "_prime_sudo", lambda self: False)            # no sudo in tests
    monkeypatch.setattr(App, "_run_terminal_steps", lambda self, steps, intro="": [note_argv(s) for s in steps] and False)

    @contextlib.contextmanager
    def no_suspend(self):
        yield
    monkeypatch.setattr(App, "suspend", no_suspend)                          # no real terminal hand-over

    def no_input(*_a, **_k):
        raise EOFError
    monkeypatch.setattr(builtins, "input", no_input)
    real_run = mod.subprocess.run

    def guarded_run(cmd, *a, **k):
        # never run anything that asks for a password or touches disks / firewalls for real
        c = cmd if isinstance(cmd, list) else [str(cmd)]
        note_argv(c)
        first = os.path.basename(str(c[0])) if c else ""
        # (systemctl too: `systemctl --user` would talk to the real session of whoever runs the tests)
        if first in ("sudo", "ssh", "scp", "rclone", "parted", "wipefs", "dd", "mkfs.ext4", "zpool", "ufw",
                     "iptables", "cryptsetup", "blkdiscard", "docker", "podman", "systemctl"):
            return mod.subprocess.CompletedProcess(c, 1, "", "disabled in tests")
        k.setdefault("timeout", 20)
        try:
            return real_run(cmd, *a, **k)
        except (mod.subprocess.TimeoutExpired, OSError) as e:
            return mod.subprocess.CompletedProcess(c, 1, "", str(e))
    monkeypatch.setattr(mod.subprocess, "run", guarded_run)
    return mod


def pytest_runtest_logreport(report):
    """On GitHub, turn each failure into an annotation (readable on the commit without logging in)."""
    if report.failed and os.environ.get("GITHUB_ACTIONS"):
        text = str(report.longrepr)
        tail = text[-1800:].replace("%", "%25").replace("\r", "").replace("\n", "%0A")
        print(f"\n::error title={report.nodeid[-90:]}::{tail}")


def pytest_terminal_summary(terminalreporter):
    if os.environ.get("GITHUB_ACTIONS"):
        st = terminalreporter.stats
        print(f"\n::notice title=screen tests::{len(st.get('passed', []))} passed, "
              f"{len(st.get('failed', []))} failed, {len(st.get('error', []))} errors")


# Secrets in tests carry this mark. Whatever a test does, no command it starts may have one on its command line
# (`ps` shows it to every user, sudo writes it to its log), and none may reach the activity log.
SECRET_MARK = "bmS3cr3tMark"
BLOCKED = {"sudo", "systemctl", "systemd-run", "crontab"}


@pytest.fixture(autouse=True)
def _no_secret_leaves_by_argv_or_log(monkeypatch):
    import subprocess
    leaked: list[str] = []
    ARGV_LEAKS.clear()
    # (the app module is loaded once per worker: a "you edited it by hand" notice another test left waiting popped up
    # in the next test's app — a stray menu that turned the Escape test red)
    if "bm_under_test" in sys.modules:
        sys.modules["bm_under_test"].HAND_EDIT_EVENTS.clear()
    orig = subprocess.Popen.__init__

    def init(self, args, *a, **k):
        flat = " ".join(map(str, args)) if isinstance(args, (list, tuple)) else str(args)
        if SECRET_MARK in flat:
            leaked.append(flat[:300])
        # sudo, systemctl, systemd-run and crontab never run for real, whichever way a test starts them (run, Popen,
        # check_output, a shell string): on GitHub's runners sudo needs no password — a test reaching an app function
        # that runs `sudo -n …` would really do it as root there; systemctl --user / systemd-run --user and crontab
        # would reach the real session and crontab of whoever runs the tests. (A test that fakes subprocess.run
        # itself still can.)
        words = flat.replace(";", " ").replace("&&", " ").replace("|", " ").split()
        first = os.path.basename(words[0]) if words else ""
        if first in BLOCKED or (k.get("shell") and any(os.path.basename(w) in BLOCKED for w in words)):
            args = ["sh", "-c", f"echo '{first or 'that'} is disabled in tests' >&2; exit 1"]
            k.pop("shell", None)
            k.pop("executable", None)
        return orig(self, args, *a, **k)
    monkeypatch.setattr(subprocess.Popen, "__init__", init)
    yield leaked
    mod = sys.modules.get("bm_under_test")
    log = getattr(mod, "ACTIVITY_LOG", None) if mod else None
    if log is not None and Path(log).exists():
        assert SECRET_MARK not in Path(log).read_text(), "a secret reached the activity log"
    leaked += ARGV_LEAKS
    assert not leaked, "a secret was put on a command line:\n" + "\n".join(leaked)


@pytest.fixture(autouse=True)
def _no_damaged_settings_left(request):
    """A settings file put aside as damaged changes how the app starts (a window, a Doctor row): never left for the worker's next test."""
    yield
    folder = os.path.join(os.environ.get("HOME", "/nonexistent"), ".config", "backupmanager")
    if "bm-test-home" in folder and os.path.isdir(folder):
        for f in os.listdir(folder):
            if f.startswith("state.corrupt-") or f == ".damaged-said":
                os.unlink(os.path.join(folder, f))


@pytest.fixture(autouse=True)
def _no_record_of_a_remote_marker_left():
    """A test's remote (an rclone S3 server, an alias, a crypt) is new each time, under a name other tests use too (s:bkt/x,
    farbisync:x): the app's record of the .sync marker it saw there would make the next test's new storage "not the one
    recorded" (found by the messy-home run, 2026-12-21). Records of this computer's folders name a test's own tmp_path: kept.
    Before the test too: a home left by an earlier run may hold them."""
    def forget():
        folder = Path(os.environ.get("HOME", "/nonexistent"), ".config", "backupmanager", "sync-markers")
        if "bm-test-home" in str(folder) and folder.is_dir():
            for f in folder.iterdir():
                try:
                    where = next((ln[9:] for ln in f.read_text(errors="replace").splitlines() if ln.startswith("location=")), "/")
                except OSError:
                    continue
                if not where.startswith("/"):
                    f.unlink(missing_ok=True)
    forget()
    yield
    forget()


@pytest.fixture(autouse=True)
def _no_alert_memory_left():
    """What was said before, per job name (~/.cache/backupmanager/alert-gate: "still failing", "said today"): tests use the
    same job names, so a failure alert came out as "still failing: 2 times", or not at all (found by the messy-home run,
    2026-12-21). A test that checks repeats makes them itself."""
    def forget():
        folder = Path(os.environ.get("HOME", "/nonexistent"), ".cache", "backupmanager", "alert-gate")
        if "bm-test-home" in str(folder) and folder.is_dir():
            for f in folder.iterdir():
                if f.is_file():
                    f.unlink(missing_ok=True)
    forget()
    yield
    forget()


@pytest.fixture(autouse=True)
def _no_alert_address_left():
    """An alert address a test saved: gone after it. Every sync and backup of the worker's later tests sent its alerts there."""
    mod = sys.modules.get("bm_under_test")
    folder = Path(mod.DEFAULT_CHANNEL_FILE).parent if mod else None
    before = {f: f.read_bytes() for f in folder.iterdir() if f.is_file()} if folder and folder.is_dir() else {}
    yield
    mod = sys.modules.get("bm_under_test")
    folder = Path(mod.DEFAULT_CHANNEL_FILE).parent if mod else None
    if folder and "bm-test-home" in str(folder) and folder.is_dir():
        for f in folder.iterdir():
            if f.is_file() and f not in before:
                f.unlink()
        for f, text in before.items():
            f.write_bytes(text)


@pytest.fixture(autouse=True)
def _no_old_settings_left():
    """Settings with jobs that a test saved without the format stamp: the next test's app asked "📦 Settings from an older version"
    2.5 s after it started, over whatever that test was doing (the markers test, 2026-12-23; the Programs page's tick and the
    stop-a-sync test on GitHub, 2026-12-25). Stamped before and after each test; a test about that question writes its own."""
    def stamp():
        mod = sys.modules.get("bm_under_test")
        f = Path(mod.STATE_FILE) if mod else None
        if not (f and "bm-test-home" in str(f) and f.is_file()):
            return
        try:
            st = json.loads(f.read_text())
        except (OSError, ValueError):
            return
        if isinstance(st, dict) and st.get("settings_format") != mod.SETTINGS_FORMAT:
            st["settings_format"] = mod.SETTINGS_FORMAT
            f.write_text(json.dumps(st, indent=2))
    stamp()
    yield
    stamp()


def _patient_pauses() -> None:
    """A pause in a screen test counts only the time the app could work. (GitHub, 2026-12-20: computers so busy that a button still
    had to be scrolled to after 0.6 s; right later, so red for nothing.) A slice that ends late wasn't quiet; 20 s more at most."""
    import asyncio
    import time

    from textual.pilot import Pilot
    plain = Pilot.pause

    async def pause(self, delay: "float | None" = None) -> None:
        if delay:
            quiet, end = 0.0, time.monotonic() + delay + 20
            while quiet < delay - 0.001 and time.monotonic() < end:
                part, t = min(0.05, delay - quiet), time.monotonic()
                await asyncio.sleep(part)
                if time.monotonic() - t < part + 0.03:
                    quiet += part
        await plain(self, 0 if delay is not None else None)
    Pilot.pause = pause


_patient_pauses()


def pytest_collection_modifyitems(items) -> None:
    """BM_SHUFFLE=NUMBER: the tests in another order, the same one for the same number (tools/shuffle-tests.sh). One that only passes after
    another, or breaks the next, shows up. (2026-12-20: a test passed in every full run and failed on its own.)"""
    seed = os.environ.get("BM_SHUFFLE")
    if seed:
        import random
        random.Random(seed).shuffle(items)


async def on_top(app, pilot, kind, wait: float = 10) -> None:
    """Wait until a window of that kind is the one showing. Use it instead of a fixed pause before looking at a window (2026-12-21:
    a fixed pause was too short on GitHub's busy computers, again; folder browsers list their folders in a thread, which
    no pause notices). Wait until a dialog of that kind is the one showing (a slow CI runner: a key sent before it was there went
    to the page behind it)."""
    for _ in range(int(wait / 0.05)):
        if isinstance(app.screen, kind) and app.screen.is_mounted:
            await pilot.pause(0.1)
            return
        await pilot.pause(0.05)
    raise AssertionError(f"{kind.__name__} never showed: {app.screen_stack}")
