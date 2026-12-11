#!/usr/bin/env python3
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

APP_VERSION = "2026.12.10.165"  # shown in the title bar and by --version; bump on every release
if "--version" in sys.argv[1:]:
    print(f"backupmanager {APP_VERSION}")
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


def _has_modern_textual(python_bin: str) -> bool:
    res = subprocess.run([python_bin, "-c", _TEXTUAL_CHECK], capture_output=True)
    if res.returncode == 3 and Path(python_bin) == VENV_PYTHON:   # ours, but too old for this version: upgrade it
        if not sys.stdin.isatty():
            return True   # a timer (every minute, maybe offline): use it as it is — upgrading is for when you start it
        with _VenvLock():
            res = subprocess.run([python_bin, "-c", _TEXTUAL_CHECK], capture_output=True)   # done meanwhile?
            if res.returncode != 3:
                return res.returncode == 0
            return _upgrade_venv_textual(python_bin)
    return res.returncode == 0


def _upgrade_venv_textual(python_bin: str) -> bool:
    print("Updating the 'textual' TUI library for this version of backupmanager…", flush=True)
    subprocess.run([python_bin, "-m", "pip", "install", "--quiet", "--upgrade", "textual"])
    res = subprocess.run([python_bin, "-c", _TEXTUAL_CHECK], capture_output=True)
    if res.returncode == 3:   # offline? an older one is better than none: try it
        print("  (couldn't update it — trying the installed one)", flush=True)
        return True
    return res.returncode == 0


def _try_build_venv() -> bool:
    with _VenvLock():
        if VENV_PYTHON.exists() and subprocess.run([str(VENV_PYTHON), "-c", _TEXTUAL_CHECK],
                                                   capture_output=True).returncode == 0:
            return True   # another start just built it
        return _build_venv()


def _build_venv() -> bool:
    base = _base_python()
    shutil.rmtree(VENV_DIR, ignore_errors=True)
    VENV_DIR.parent.mkdir(parents=True, exist_ok=True)
    res = subprocess.run(
        [base, "-m", "venv", str(VENV_DIR)],
        capture_output=True,
        text=True,
    )
    if res.returncode != 0:
        shutil.rmtree(VENV_DIR, ignore_errors=True)
        return False
    pip_res = subprocess.run(
        [str(VENV_PYTHON), "-m", "pip", "install", "--quiet", "--upgrade", "textual"],
    )
    # (checked directly: _has_modern_textual would wait for the lock this start already holds)
    if pip_res.returncode != 0 or subprocess.run([str(VENV_PYTHON), "-c", _TEXTUAL_CHECK],
                                                 capture_output=True).returncode not in (0, 3):
        shutil.rmtree(VENV_DIR, ignore_errors=True)
        return False
    return True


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
        os.execv(str(VENV_PYTHON), [str(VENV_PYTHON), sys.argv[0], "--bootstrapped", *sys.argv[1:]])
    if old_ok and not sys.stdin.isatty():
        return   # a timer / service: run with the installed (older) Textual; setting up a newer one is for you

    print("First-run setup: installing 'textual' TUI library...", flush=True)

    if _try_build_venv():
        os.execv(str(VENV_PYTHON), [str(VENV_PYTHON), sys.argv[0], "--bootstrapped", *sys.argv[1:]])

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
                subprocess.run(cmd, check=False)
            if _try_build_venv():
                os.execv(str(VENV_PYTHON), [str(VENV_PYTHON), sys.argv[0], "--bootstrapped", *sys.argv[1:]])

    pip_cmd = [sys.executable, "-m", "pip", "install", "--user", "--upgrade", "textual"]
    print("Fallback: install 'textual' into your user site-packages:\n  " + " ".join(pip_cmd))
    if not _confirm("Run it?"):
        if old_ok:
            print("Using the older 'textual' that's installed (some screens may not work right).", flush=True)
            return
        print("Aborted: 'textual' is required to run the TUI.", file=sys.stderr)
        sys.exit(1)
    res = subprocess.run(pip_cmd, check=False)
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
import fnmatch
import faulthandler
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
from datetime import datetime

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


_bm_cell_markup()

# Debian/Ubuntu give non-root users a PATH without the sbin dirs, where zfs, zpool and
# clonezilla live — without this they'd be reported "missing" even when installed.
for _sbin in ("/usr/local/sbin", "/usr/sbin", "/sbin"):
    if _sbin not in os.environ.get("PATH", "").split(":") and Path(_sbin).is_dir():
        os.environ["PATH"] = os.environ.get("PATH", "") + ":" + _sbin

