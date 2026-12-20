#!/usr/bin/env python3
import os
import posixpath
import re
import shutil
import subprocess
import sys
from pathlib import Path

APP_VERSION = "2026.12.20.3"  # shown in the title bar and by --version; the release date + that day's count
CLI_HELP = """backupmanager — command line (the full program: run it without arguments)

  backupmanager.py status [--json]     health of everything: monitors, backups, space
  backupmanager.py list [--json]       every backup job, its schedule and last success
  backupmanager.py run NAME [--wait]   start a backup job now (as its timer would)
  backupmanager.py doctor [--json]     Setup Doctor's findings (exit code 1 if anything is broken)
  backupmanager.py runbook             the recovery runbook as text (markdown)
  backupmanager.py restore-times       how long getting each backup back takes at your download speed
  backupmanager.py --no-plugins        start without any add-on (if one goes wrong at start-up)
"""
if "--version" in sys.argv[1:]:
    print(f"backupmanager {APP_VERSION}")
    sys.exit(0)
if sys.argv[1:2] in (["-h"], ["--help"]):   # (answered at once — nothing set up, no window opened)
    print(f"backupmanager {APP_VERSION}\n\n{CLI_HELP}")
    sys.exit(0)

# --- STARTUP BOOTSTRAPPER (ONLY ENSURES PYTHON/TEXTUAL CAN RUN THE TUI) ---
# The rest of this file uses PEP 604 annotations (`str | None`) that are evaluated at
# definition time, so anything older than 3.10 crashes with a TypeError after bootstrap.
MIN_PYTHON = (3, 10)
if sys.version_info < MIN_PYTHON:
    # (an older system Python — Rocky / Alma 9 ship 3.9 — with a newer one installed next to it: use that one)
    import shutil as _sh
    for _v in ("3.15", "3.14", "3.13", "3.12", "3.11", "3.10"):
        _p = _sh.which("python" + _v)
        if _p and os.path.realpath(_p) != os.path.realpath(sys.executable):
            os.execv(_p, [_p, *sys.argv])
    print(
        f"ERROR: backupmanager needs Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]}+ "
        f"(found {sys.version_info.major}.{sys.version_info.minor}). Install a newer one next to it — "
        "Rocky / Alma / RHEL 9: sudo dnf install python3.12 — then start backupmanager again.",
        file=sys.stderr,
    )
    sys.exit(1)

# The project was renamed from "rclone-tui"/"rclone-manager" to "backupmanager". Move an existing
# config folder once and leave a link at the old name: generated scripts and the venv contain
# absolute paths into it (password files, kopia configs), and those must keep working.
_LEGACY_CONFIG_DIR = Path.home() / ".config" / "rclone-tui"
APP_CONFIG_DIR = Path.home() / ".config" / "backupmanager"
if _LEGACY_CONFIG_DIR.is_dir() and not _LEGACY_CONFIG_DIR.is_symlink() and not APP_CONFIG_DIR.exists():
    try:
        _LEGACY_CONFIG_DIR.rename(APP_CONFIG_DIR)
        _LEGACY_CONFIG_DIR.symlink_to(APP_CONFIG_DIR)
    except OSError:
        APP_CONFIG_DIR = _LEGACY_CONFIG_DIR  # couldn't move it: keep using the old folder
VENV_DIR = APP_CONFIG_DIR / "venv"
VENV_PYTHON = VENV_DIR / "bin" / "python3"


def app_python() -> str:
    """The Python a generated unit runs backupmanager with: its own venv's, or the one running it now (never just
    "python3" — on Rocky / Alma 9 that's 3.9, too old)."""
    return str(VENV_PYTHON) if VENV_PYTHON.exists() else sys.executable


def _base_python() -> str:
    """The system Python to build the venv with — never one inside the venv itself (after a release upgrade the
    venv's own python points at a different version, and it's deleted while rebuilding)."""
    for cand in (getattr(sys, "_base_executable", ""), sys.executable, shutil.which("python3") or ""):
        if cand and not os.path.realpath(cand).startswith(os.path.realpath(str(VENV_DIR)) + os.sep) and \
                not str(cand).startswith(str(VENV_DIR) + os.sep) and os.path.exists(cand):
            return cand
    return shutil.which("python3") or "/usr/bin/python3"


def _confirm(prompt: str) -> bool:
    if not sys.stdin.isatty():
        return False
    try:
        return input(f"{prompt} [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


MIN_TEXTUAL = (8, 0, 0)   # the oldest Textual this version works with (an older one is upgraded at start)
# (and the newest major it's tested with: each Textual major renames things — 8.0 made Select.BLANK a plain False —
# so the next one is taken only after a release has been tested with it; CI also runs the tests on the newest)
TEXTUAL_SPEC = "textual>=8,<9"
_TEXTUAL_CHECK = ("from textual import work; from textual.widgets import Select, TextArea; import textual, re, sys; "
                  "v = tuple(int(x) for x in re.findall(r'\\d+', textual.__version__)[:3]); "
                  f"sys.exit(0 if v >= {MIN_TEXTUAL!r} else 3)")


class _VenvLock:
    """One process at a time builds or upgrades the venv (a timer and you starting it at once mustn't delete the
    venv the other one is filling)."""
    def __enter__(self):
        self.fh = None
        try:
            import fcntl
            APP_CONFIG_DIR.mkdir(parents=True, exist_ok=True)
            self.fh = open(APP_CONFIG_DIR / ".venv.lock", "w")
            try:
                fcntl.flock(self.fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                print("Another backupmanager start is setting up its Python packages — waiting for it…", flush=True)
                fcntl.flock(self.fh, fcntl.LOCK_EX)
        except OSError:
            pass
        return self

    def __exit__(self, *_a):
        if self.fh:
            self.fh.close()


def _bsrun(cmd, *a, **k):
    """A start-up check or install, run from a folder of root's ("/"), never the one you started the app in: Python
    run with -c (or -m) looks there first — a json.py or shutil.py lying in your Downloads would be imported, run as
    you, and could make a working setup look broken (and get it rebuilt)."""
    k.setdefault("cwd", "/")
    return subprocess.run(cmd, *a, **k)


def _has_modern_textual(python_bin: str) -> bool:
    try:
        res = _bsrun([python_bin, "-c", _TEXTUAL_CHECK], capture_output=True)
    except OSError:      # (an empty or foreign python in there: made again)
        return False
    if res.returncode == 3 and Path(python_bin) == VENV_PYTHON:   # ours, but too old for this version: upgrade it
        if not sys.stdin.isatty():
            return True   # a timer (every minute, maybe offline): use it as it is — upgrading is for when you start it
        with _VenvLock():
            res = _bsrun([python_bin, "-c", _TEXTUAL_CHECK], capture_output=True)   # done meanwhile?
            if res.returncode != 3:
                return res.returncode == 0
            return _upgrade_venv_textual(python_bin)
    return res.returncode == 0


def _upgrade_venv_textual(python_bin: str) -> bool:
    print("Updating the 'textual' TUI library for this version of backupmanager…", flush=True)
    _bsrun([python_bin, "-m", "pip", "install", "--quiet", "--upgrade", TEXTUAL_SPEC])
    res = _bsrun([python_bin, "-c", _TEXTUAL_CHECK], capture_output=True)
    if res.returncode == 3:   # offline? an older one is better than none: try it
        print("  (couldn't update it — trying the installed one)", flush=True)
        return True
    return res.returncode == 0


def _try_build_venv() -> bool:
    with _VenvLock():
        try:
            if VENV_PYTHON.exists() and _bsrun([str(VENV_PYTHON), "-c", _TEXTUAL_CHECK],
                                               capture_output=True).returncode == 0:
                return True   # another start just built it
        except OSError:       # (an empty python in there, or one that may not be run: made again)
            pass
        return _build_venv()


_VENV_WHY = ""       # why the last try failed: "venv" (Python's own part is missing), "net" (no download), "disk: …"


def _build_venv() -> bool:
    global _VENV_WHY
    try:
        return _build_venv_here()
    except OSError as e:
        _VENV_WHY = f"disk: {e.strerror or e}"
        return False


def _build_venv_here() -> bool:
    """Built beside the old one and swapped in only once it works: a rebuild that failed (offline, no pip) used to
    leave NO copy — the one it deleted first may still have worked for the timers."""
    base = _base_python()
    new = VENV_DIR.with_name(VENV_DIR.name + ".new")
    old = VENV_DIR.with_name(VENV_DIR.name + ".old")
    shutil.rmtree(new, ignore_errors=True)
    VENV_DIR.parent.mkdir(parents=True, exist_ok=True)
    res = _bsrun([base, "-m", "venv", str(new)], capture_output=True, text=True)
    new_py = new / "bin" / "python"
    global _VENV_WHY
    if res.returncode != 0:
        said = (res.stdout or "") + (res.stderr or "")
        full = re.search(r"No space left on device|Read-only file system|Disk quota exceeded|Permission denied", said)
        _VENV_WHY = f"disk: {full.group(0)}" if full else "venv"
        shutil.rmtree(new, ignore_errors=True)
        return False
    pip_res = _bsrun([str(new_py), "-m", "pip", "install", "--quiet", "--upgrade", TEXTUAL_SPEC])
    # (checked directly: _has_modern_textual would wait for the lock this start already holds)
    if pip_res.returncode != 0 or _bsrun([str(new_py), "-c", _TEXTUAL_CHECK],
                                         capture_output=True).returncode not in (0, 3):
        try:
            room = shutil.disk_usage(new.parent).free > 60 << 20
        except OSError:
            room = True
        _VENV_WHY = "net" if room else "disk: No space left on device"
        shutil.rmtree(new, ignore_errors=True)
        return False
    def _drop(p: Path) -> None:      # (a symlinked venv folder: the link is removed — rmtree won't, quietly)
        if p.is_symlink():
            p.unlink()
        else:
            shutil.rmtree(p, ignore_errors=True)
    _drop(old)
    try:
        if VENV_DIR.exists() or VENV_DIR.is_symlink():
            os.rename(VENV_DIR, old)
        os.rename(new, VENV_DIR)
    except OSError:
        if not VENV_DIR.exists() and old.exists():
            os.rename(old, VENV_DIR)      # (put back as it was)
        shutil.rmtree(new, ignore_errors=True)
        return False
    _drop(old)
    return True


def _exec_in_venv() -> None:
    """Start again with the venv's Python — loaded so Python keeps its compiled copy (__pycache__): run as a plain
    script, all of this file is compiled again at every start (about half a second, more on a small computer)."""
    me = os.path.abspath(sys.argv[0])
    args = [me, "--bootstrapped", *sys.argv[1:]]
    # (sys.path[0] = the app's own folder, as a script run has it: with -c it'd be the folder you started from, and a
    # json.py or shutil.py lying there would be imported instead of Python's own — and run as you)
    # (sys.path first, before ANY import: under -c it starts as the folder you're in, and an importlib.py lying there
    # would be loaded — and run as you — by the import itself; sys is built in, nothing is looked up for it)
    code = (f"import sys; sys.path[0] = {os.path.dirname(me)!r}; import importlib.util as u; sys.argv = {args!r}; "
            f"s = u.spec_from_file_location('__main__', {me!r}); m = u.module_from_spec(s); "
            "sys.modules['__main__'] = m; s.loader.exec_module(m)")
    if os.path.isfile(me) and me.endswith(".py"):
        os.execv(str(VENV_PYTHON), [str(VENV_PYTHON), "-c", code])
    os.execv(str(VENV_PYTHON), [str(VENV_PYTHON), sys.argv[0], "--bootstrapped", *sys.argv[1:]])


def _bootstrap_textual() -> None:
    old_ok = False   # an older Textual imports fine: better than none if a newer one can't be set up
    try:
        from textual import work  # noqa: F401
        from textual.widgets import Select, TextArea  # noqa: F401
        import textual as _tx
        if tuple(int(x) for x in re.findall(r"\d+", _tx.__version__)[:3]) >= MIN_TEXTUAL or \
                "--bootstrapped" in sys.argv:
            return
        # an older Textual (e.g. the system's): use our own, newer one instead
        old_ok = True
    except Exception:
        pass

    if "--bootstrapped" in sys.argv:
        print(
            "ERROR: Could not load 'textual' after automatic setup.\n"
            "Install Python's venv + pip (Debian/Ubuntu: python3-venv, Fedora/RHEL: python3-pip, "
            "Arch: python-pip), then: rm -rf ~/.config/backupmanager/venv",
            file=sys.stderr,
        )
        sys.exit(1)

    if VENV_PYTHON.exists() and _has_modern_textual(str(VENV_PYTHON)):
        _exec_in_venv()
    if old_ok and not sys.stdin.isatty():
        return   # a timer / service: run with the installed (older) Textual; setting up a newer one is for you

    print("First-run setup: installing 'textual' TUI library...", flush=True)

    if _try_build_venv():
        _exec_in_venv()

    if _VENV_WHY == "net" or _VENV_WHY.startswith("disk"):      # (not a missing package: none is offered)
        print("Couldn't download 'textual' (the part that draws the screens). Is this computer online? Start backupmanager again when it is."
              if _VENV_WHY == "net" else f"Couldn't write to {VENV_DIR.parent}: {_VENV_WHY[6:]}. Make room or fix that, then start again.",
              file=sys.stderr)
        if old_ok:
            print("Using the older 'textual' that's installed (some screens may not work right).", flush=True)
            return
        sys.exit(1)
    py_ver = f"python{sys.version_info.major}.{sys.version_info.minor}-venv"
    venv_install: list[list[str]] = []
    if shutil.which("apt-get"):
        # Refresh the package lists only when they're over a day old (each command runs even if one fails,
        # so a broken package source can't stop the install).
        try:
            import time as _t
            _fresh = any(Path("/var/lib/apt/lists").glob("*_Packages*")) and \
                _t.time() - Path("/var/lib/apt/lists").stat().st_mtime < 86400
        except OSError:
            _fresh = False
        venv_install = ([] if _fresh else [["sudo", "apt-get", "update"]]) + [
            ["sudo", "apt-get", "install", "-y", py_ver, "python3-venv"],
        ]
    elif shutil.which("dnf"):
        # Fedora/RHEL ship venv in python3 itself; ensurepip needs the pip wheel package — the one of THIS Python
        # (Rocky / Alma 9 running python3.12: python3.12-pip, not the 3.9 one)
        _mm = f"{sys.version_info.major}.{sys.version_info.minor}"
        _own = os.path.realpath(sys.executable) == os.path.realpath(shutil.which("python3") or "")
        venv_install = [["sudo", "dnf", "install", "-y", "python3-pip" if _own else f"python{_mm}-pip"]]
    elif shutil.which("pacman"):
        venv_install = [["sudo", "pacman", "-Syu", "--needed", "python-pip"]]   # (Arch: no partial upgrades)
    elif shutil.which("zypper"):
        venv_install = [["sudo", "zypper", "install", "-y", "python3-pip"]]   # (gives venv its pip wheel)
    elif shutil.which("apk"):
        venv_install = [["sudo", "apk", "add", "py3-pip"]]

    if venv_install and os.geteuid() == 0:
        venv_install = [c[1:] if c[0] == "sudo" else c for c in venv_install]
    if venv_install and venv_install[0][0] == "sudo" and not shutil.which("sudo"):
        # (Debian installed with a root password has no sudo: say what to run as root, don't crash)
        print("Python's venv module is missing, and sudo isn't installed. As root (su -), run:")
        for cmd in venv_install:
            print("  " + " ".join(cmd[1:]))
        print("…then start backupmanager again. (To use sudo from now on: apt install sudo, then "
              "adduser YOUR-USER sudo, and log in again.)")
        venv_install = []
    elif venv_install:
        print("Python's venv module is missing. The following will be run:")
        for cmd in venv_install:
            print("  " + " ".join(cmd))
        if _confirm("Install it now?"):
            for cmd in venv_install:
                _bsrun(cmd, check=False)
            if _try_build_venv():
                _exec_in_venv()

    pip_cmd = [sys.executable, "-m", "pip", "install", "--user", "--upgrade", TEXTUAL_SPEC]
    print("Fallback: install 'textual' into your user site-packages:\n  " + " ".join(pip_cmd))
    if not _confirm("Run it?"):
        if old_ok:
            print("Using the older 'textual' that's installed (some screens may not work right).", flush=True)
            return
        print("Aborted: 'textual' is required to run the TUI.", file=sys.stderr)
        sys.exit(1)
    res = _bsrun(pip_cmd, check=False)
    if res.returncode != 0:
        # (newer distros protect the system Python (PEP 668): never forced — that would put Textual into every
        # script's Python; the venv is the way, and its package is named)
        print(f"That didn't work. Install Python's venv support ({py_ver} on Debian/Ubuntu, python3-pip on "
              "Fedora/RHEL, python-pip on Arch), then start backupmanager again.", file=sys.stderr)
        if not old_ok:
            sys.exit(1)
        return
    os.execv(sys.executable, [sys.executable, sys.argv[0], "--bootstrapped", *sys.argv[1:]])


_bootstrap_textual()
sys.argv = [arg for arg in sys.argv if arg != "--bootstrapped"]

# 🎬 Demo mode: made-up data in a throw-away home folder; every outside command is answered with canned text, so
# nothing on this computer is read or changed. (--screenshots also saves a picture of the main pages.)
DEMO = "--demo" in sys.argv[1:] or "--screenshots" in sys.argv[1:] or os.environ.get("BM_DEMO") == "1"
# --self-test only looks: start-up's own installs and fix-ups (the copy the timers run, the `backupmanager` command, ~/.bashrc,
# the alert helper, moving old settings on) are left out — the version being tried out never becomes the one your jobs use
SELF_TEST = "--self-test" in sys.argv[1:]
if DEMO:
    import tempfile as _tf
    _demo_home = os.environ.get("BM_DEMO_HOME") or _tf.mkdtemp(prefix="backupmanager-demo-")
    os.environ.update(HOME=_demo_home, USER="alex", LOGNAME="alex", BM_DEMO="1", BM_DEMO_HOME=_demo_home)

import asyncio
import concurrent.futures
import copy
import difflib
import contextlib
import errno
import fcntl
import fnmatch
import faulthandler
import functools
import hashlib
import html
import io
import ipaddress
import json
import re
import secrets
import shlex
import signal
import socket
import stat
import tarfile
import threading
import tempfile
import uuid
import time
import types
import urllib.request
from collections import deque
from contextlib import contextmanager
from datetime import datetime, timedelta

from textual import events, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Container, Horizontal, Vertical, VerticalScroll
from textual.coordinate import Coordinate
from textual.css.query import NoMatches
from textual.screen import ModalScreen

try:  # Themes arrived in Textual 0.86; older installs still run, just without the picker.
    from textual.theme import Theme
except Exception:  # pragma: no cover
    Theme = None
from textual.widgets import (
    Button,
    Checkbox,
    ContentSwitcher,
    DataTable,
    Footer,
    Header,
    Input,
    Label,
    Markdown,
    RichLog,
    Select,
    ProgressBar,
    Static,
    TextArea,
)


BM_TAG_WORDS = {"bold", "dim", "italic", "underline", "reverse", "strike", "blink", "not", "on", "default", "red",
                "green", "yellow", "blue", "cyan", "magenta", "white", "black", "grey50", "bright_red", "bright_green",
                "bright_yellow", "bright_cyan", "orange1", "dark_orange", "b", "i", "u", "s"}
_BM_TAG_RE = re.compile(r"(?<!\\)\[([^\[\]]*)\]")


def sel_empty(v) -> bool:
    """A Select with nothing picked (Textual 8 calls it Select.NULL; before, Select.BLANK — which Textual 8 turned
    into a plain False, so comparing with it is always wrong)."""
    return type(v).__name__ == "NoSelection"


def bm_plain(text: str) -> str:
    """Without the app's own styling tags; everything else in brackets (a name) stays as it is."""
    def drop(m) -> str:
        w = m.group(1).replace("/", " ", 1).split() if m.group(1).strip().startswith("/") else m.group(1).split()
        return "" if m.group(1).strip() == "/" or w and all(x in BM_TAG_WORDS for x in w) else m.group(0)
    return _BM_TAG_RE.sub(drop, str(text)).replace("\\[", "[")


def safe_markup(text: str) -> str:
    """Text for a markup widget (status line, toasts): the app's own styling tags ([bold], [red]…) stay; anything
    else in brackets — a path like [/srv/restic], a file "song [live].mp3", a name — shows as typed."""
    def keep(m) -> str:
        name = m.group(1).strip().lstrip("/").strip()
        if not name and m.group(1).strip() == "/":
            return m.group(0)
        if name and all(w in BM_TAG_WORDS for w in name.split()):
            return m.group(0)
        return "\\" + m.group(0)
    return _BM_TAG_RE.sub(keep, str(text))


def _bm_safe_content():
    """Anywhere else Textual reads text as markup (labels, buttons, notes with names in them): text it can't read
    as markup (an unmatched [/x]) is shown as plain text — instead of the whole app stopping with an error."""
    try:
        from textual.content import Content
        from textual.markup import MarkupError
    except Exception:  # noqa: BLE001
        return
    orig = Content.from_markup.__func__

    # (a tag that does something when clicked — [@click=app.quit], [link=…] — is never the app's own: it only comes
    # in with data, such as a file named that way in a backup, and clicking a menu title made the app run it. Shown
    # as plain text, wherever it appears.)
    act_re = re.compile(r"(?<!\\)\[(?=[^\[\]]*(?:@|\blink\b))")    # (anywhere in the tag: "[b @click=…]" too)

    # (and any other words in brackets are text: a folder "/srv/Photos [old]" was shown as "/srv/Photos" — also by the window that
    # asks whether to delete it. A tag needs a real style word or one of Textual's own $colours: "Batman [#404]", "Sale [50%]",
    # "x [$HOME]" and "Mix [auto]" are names too, and were cut short the same way)
    solid_re = re.compile(r"(?:ansi_|bright_)\w+|(?:rgb|hsl)a?\([\d.,%]+\)|"
                          r"\$(?:text|primary|secondary|accent|success|warning|error|foreground|background|surface|panel|boost)(?:-[a-z0-9-]+)?")
    tag_re = re.compile(r"(?<!\\)\[([^\[\]]*)\]")

    def keep(m) -> str:
        words = m.group(1).strip().lstrip("/").split()
        solid = [w for w in words if w in BM_TAG_WORDS or solid_re.fullmatch(w)]
        if (not words and m.group(1).strip() == "/") or solid and all(
                w in solid or w == "auto" or re.fullmatch(r"\d{1,3}%|#[0-9a-fA-F]{3,8}", w) for w in words):
            return m.group(0)
        return "\\" + m.group(0)

    def from_markup(cls, markup, **variables):
        if isinstance(markup, str) and "[" in markup:
            markup = act_re.sub(r"\\[", markup)
            markup = tag_re.sub(keep, markup)
        try:
            return orig(cls, markup, **variables)
        except MarkupError:
            return cls(markup) if isinstance(markup, str) else orig(cls, str(markup))
    Content.from_markup = classmethod(from_markup)


def _bm_select_label():
    """A drop-down list whose label part isn't there yet when it first shows its value (a Textual race: now and then,
    as a form opens) — Textual's own lookup raised NoMatches, which stops the whole app. The label is written a moment
    later instead."""
    try:
        from textual.css.query import NoMatches
        from textual.widgets._select import SelectCurrent
    except Exception:  # noqa: BLE001
        return
    orig = SelectCurrent.update

    def later(self, tries: int) -> None:     # (still not there after a refresh: tried again — never an error)
        if not self.is_attached:
            return
        try:
            orig(self, self.label)
        except NoMatches:
            if tries > 0:
                self.call_after_refresh(later, self, tries - 1)

    def update(self, label):
        try:
            return orig(self, label)
        except NoMatches:
            self.label = label
            self.call_after_refresh(later, self, 20)
    SelectCurrent.update = update


def _bm_cell_markup():
    """Table cells: Textual reads every text cell as Rich markup — a file called "song [live].mp3" lost "[live]",
    a remote "gdrive:Notes:" became an emoji, and "[/x]" in a name crashed the table. The app's own styling tags
    ([bold], [dim], [red on default]…) still work; anything else in brackets shows as typed; no :emoji: codes."""
    try:
        import textual.widgets._data_table as _dt
        from rich.style import Style
        from rich.text import Text
    except Exception:  # noqa: BLE001  (another Textual: its own formatter stays)
        return
    orig = _dt.default_cell_formatter
    tag_re = re.compile(r"(?<!\\)\[([^\[\]]*)\]")

    # only the words the app's own tags use (a file called "[b] notes" or "x [i].txt" stays as it is)
    words = {"bold", "dim", "italic", "underline", "reverse", "strike", "blink", "not", "on", "default", "red",
             "green", "yellow", "blue", "cyan", "magenta", "white", "black", "grey50", "bright_red", "bright_green",
             "bright_yellow", "bright_cyan", "orange1", "dark_orange"}

    def keep(m) -> str:
        name = m.group(1).strip().lstrip("/").strip()
        if not name and m.group(1).strip() == "/":
            return m.group(0)
        if name and all(w in words for w in name.split()):
            try:
                Style.parse(name)
                return m.group(0)
            except Exception:  # noqa: BLE001
                pass
        return "\\" + m.group(0)

    def fmt(obj, wrap: bool = True, height: int = 0):
        if not isinstance(obj, str):
            return orig(obj, wrap, height)
        try:
            text = Text.from_markup(tag_re.sub(keep, obj), emoji=False, end="")
        except Exception:  # noqa: BLE001
            text = Text(obj, end="")
        text.no_wrap = not wrap
        return text
    _dt.default_cell_formatter = fmt


def _bm_keep_cursor():
    """A table cleared and filled again (a refresh — 'r', or after an action) keeps your place: the cursor goes back
    to the row it was on, once the new rows reach it — instead of jumping to the top every time."""
    try:
        from textual.widgets import DataTable
    except Exception:  # noqa: BLE001
        return
    orig_clear, orig_add = DataTable.clear, DataTable.add_row

    # (tables whose rows change meaning when refilled — a folder listing, the snapshot list: never)
    skip = {"snap-files", "snap-list", "fb-table"}

    def first(cell) -> str:
        return str(getattr(cell, "plain", cell))

    def clear(self, columns: bool = False):
        back = None
        if getattr(self, "row_count", 0) and self.cursor_row > 0 and self.id not in skip:
            try:   # (the same ITEM, by its first column — not the same row number: the rows may be others now)
                back = [first(c) for c in self.get_row_at(self.cursor_row)]
            except Exception:  # noqa: BLE001
                back = None
        res = orig_clear(self, columns)
        self._bm_back_to, self._bm_best = back, 0
        if back is not None:   # (only for the refill that follows now — never a later, unrelated row)
            self.call_after_refresh(lambda: setattr(self, "_bm_back_to", None))
        return res

    def add_row(self, *cells, **kw):
        key = orig_add(self, *cells, **kw)
        back = getattr(self, "_bm_back_to", None)
        # (the row most like it: two users on one host have the same first column)
        like = sum(1 for a, b in zip(back or [], cells) if a == first(b)) if back and cells and first(cells[0]) == back[0] else 0
        if like > getattr(self, "_bm_best", 0):
            self._bm_best = like
            try:
                self.move_cursor(row=self.row_count - 1, animate=False)
            except Exception:  # noqa: BLE001
                pass
        return key
    DataTable.clear, DataTable.add_row = clear, add_row


_bm_cell_markup()
_bm_safe_content()
_bm_select_label()
_bm_keep_cursor()

# Debian/Ubuntu give non-root users a PATH without the sbin dirs, where zfs, zpool and
# clonezilla live — without this they'd be reported "missing" even when installed.
for _sbin in ("/usr/local/sbin", "/usr/sbin", "/sbin"):
    if _sbin not in os.environ.get("PATH", "").split(":") and Path(_sbin).is_dir():
        os.environ["PATH"] = os.environ.get("PATH", "") + ":" + _sbin

