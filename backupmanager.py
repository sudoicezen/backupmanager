#!/usr/bin/env python3
import os
import shutil
import subprocess
import sys
from pathlib import Path

APP_VERSION = "2026.12.03.6"  # shown in the title bar and by --version; bump on every release
if "--version" in sys.argv[1:]:
    print(f"backupmanager {APP_VERSION}")
    sys.exit(0)

# --- STARTUP BOOTSTRAPPER (ONLY ENSURES PYTHON/TEXTUAL CAN RUN THE TUI) ---
# The rest of this file uses PEP 604 annotations (`str | None`) that are evaluated at
# definition time, so anything older than 3.10 crashes with a TypeError after bootstrap.
MIN_PYTHON = (3, 10)
if sys.version_info < MIN_PYTHON:
    print(
        f"ERROR: backupmanager needs Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]}+ "
        f"(found {sys.version_info.major}.{sys.version_info.minor}).",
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


def _confirm(prompt: str) -> bool:
    if not sys.stdin.isatty():
        return False
    try:
        return input(f"{prompt} [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def _has_modern_textual(python_bin: str) -> bool:
    res = subprocess.run(
        [
            python_bin,
            "-c",
            "from textual import work; from textual.widgets import Select, TextArea",
        ],
        capture_output=True,
    )
    return res.returncode == 0


def _try_build_venv() -> bool:
    shutil.rmtree(VENV_DIR, ignore_errors=True)
    VENV_DIR.parent.mkdir(parents=True, exist_ok=True)
    res = subprocess.run(
        [sys.executable, "-m", "venv", str(VENV_DIR)],
        capture_output=True,
        text=True,
    )
    if res.returncode != 0:
        shutil.rmtree(VENV_DIR, ignore_errors=True)
        return False
    pip_res = subprocess.run(
        [str(VENV_PYTHON), "-m", "pip", "install", "--quiet", "--upgrade", "textual"],
    )
    if pip_res.returncode != 0 or not _has_modern_textual(str(VENV_PYTHON)):
        shutil.rmtree(VENV_DIR, ignore_errors=True)
        return False
    return True


def _bootstrap_textual() -> None:
    try:
        from textual import work  # noqa: F401
        from textual.widgets import Select, TextArea  # noqa: F401
        return
    except Exception:
        pass

    if "--bootstrapped" in sys.argv:
        print(
            "ERROR: Could not load 'textual' after automatic setup.\n"
            "Try running: sudo apt install -y python3-venv && rm -rf ~/.config/backupmanager/venv",
            file=sys.stderr,
        )
        sys.exit(1)

    if VENV_PYTHON.exists() and _has_modern_textual(str(VENV_PYTHON)):
        os.execv(str(VENV_PYTHON), [str(VENV_PYTHON), sys.argv[0], "--bootstrapped", *sys.argv[1:]])

    print("First-run setup: installing 'textual' TUI library...", flush=True)

    if _try_build_venv():
        os.execv(str(VENV_PYTHON), [str(VENV_PYTHON), sys.argv[0], "--bootstrapped", *sys.argv[1:]])

    py_ver = f"python{sys.version_info.major}.{sys.version_info.minor}-venv"
    venv_install: list[list[str]] = []
    if shutil.which("apt-get"):
        venv_install = [
            ["sudo", "apt-get", "update"],
            ["sudo", "apt-get", "install", "-y", py_ver, "python3-venv"],
        ]
    elif shutil.which("dnf"):
        venv_install = [["sudo", "dnf", "install", "-y", "python3-virtualenv"]]
    elif shutil.which("pacman"):
        venv_install = [["sudo", "pacman", "-S", "--noconfirm", "python-virtualenv"]]
    elif shutil.which("zypper"):
        venv_install = [["sudo", "zypper", "install", "-y", "python3-virtualenv"]]
    elif shutil.which("apk"):
        venv_install = [["sudo", "apk", "add", "py3-virtualenv", "py3-pip"]]

    if venv_install:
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
        print("Aborted: 'textual' is required to run the TUI.", file=sys.stderr)
        sys.exit(1)
    res = subprocess.run(pip_cmd, check=False)
    if res.returncode != 0:
        # Newer distros mark the system Python as externally managed (PEP 668).
        subprocess.run([*pip_cmd, "--break-system-packages"], check=False)
    os.execv(sys.executable, [sys.executable, sys.argv[0], "--bootstrapped", *sys.argv[1:]])


_bootstrap_textual()
sys.argv = [arg for arg in sys.argv if arg != "--bootstrapped"]

import asyncio
import concurrent.futures
import copy
import errno
import faulthandler
import hashlib
import io
import ipaddress
import json
import re
import secrets
import shlex
import signal
import socket
import tarfile
import threading
import tempfile
import time
import urllib.request
from collections import deque
from contextlib import contextmanager
from datetime import datetime

from textual import events, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Container, Horizontal, Vertical
from textual.coordinate import Coordinate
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

# Debian/Ubuntu give non-root users a PATH without the sbin dirs, where zfs, zpool and
# clonezilla live — without this they'd be reported "missing" even when installed.
for _sbin in ("/usr/local/sbin", "/usr/sbin", "/sbin"):
    if _sbin not in os.environ.get("PATH", "").split(":") and Path(_sbin).is_dir():
        os.environ["PATH"] = os.environ.get("PATH", "") + ":" + _sbin

# --- PATHS & STATE ---
HOME = Path.home()
CONFIG_DIR = APP_CONFIG_DIR
STATE_FILE = CONFIG_DIR / "state.json"
RESTIC_SECRETS_DIR = CONFIG_DIR / "restic-secrets"
SYSTEMD_USER_DIR = HOME / ".config" / "systemd" / "user"
SYSTEMD_SYSTEM_DIR = Path("/etc/systemd/system")
SCRIPTS_DIR = HOME / "scripts"
SYNC_LOGS_DIR = SCRIPTS_DIR / "logs" / "rclone-sync"
RESTIC_LOGS_DIR = SCRIPTS_DIR / "logs" / "restic-backup"
SYNC_SCRIPT_PATH = SCRIPTS_DIR / "rclone-sync.sh"
COPY_LOGS_DIR = SCRIPTS_DIR / "logs" / "rclone-copy"
SYNC_SERVICE_PATH = SYSTEMD_USER_DIR / "rclone-sync.service"
# Per-user runtime dir avoids predictable shared /tmp paths other users could pre-create.
_RUNTIME_DIR = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
LOCK_DIR = (_RUNTIME_DIR if _RUNTIME_DIR.is_dir() else Path("/tmp")) / "rclone-sync-locks"
BISYNC_STATE_DIR = CONFIG_DIR / "bisync-initialized"
SSH_DIR = HOME / ".ssh"

DEFAULT_STATE = {
    "discord_webhook": "",
    "settle_seconds": 30,
    "max_wait_seconds": 300,
    "max_concurrent_jobs": 4,
    "bisync_poll_seconds": 900,
    "auto_fix_stale_mounts": True,
    "mounts": [],
    "syncs": [],
    "restic_jobs": [],
    "backup_jobs": [],          # borg / kopia / tar jobs ({"engine": ..., ...})
    "snapshot_jobs": [],        # automatic ZFS / Btrfs snapshot schedules (root timers)
    "clonezilla_locations": [],
    "ssh_hosts": [],            # hosts set up on the SSH page (user, host, port, key_file, verified)
    "discovered_sync_units": [],
    "update_check": True,       # look on GitHub for a newer version at start-up (at most once a day)
    "last_update_check": 0,
    "update_skip": "",          # a version the user chose to skip
    "theme": "textual-dark",
}

# --- CATEGORY & UTILITY DEFINITIONS ---
MENU_CATEGORIES: list[tuple[str, str]] = [
    ("Home", "cat-home"),
    ("Rclone", "cat-cloud"),
    ("SSH", "cat-ssh"),
    ("Encrypted Backups", "cat-backup"),
    ("Filesystems & Volumes", "cat-fs"),
    ("Logs & System", "cat-system"),
]

CATEGORY_UTILITIES: dict[str, list[tuple[str, str]]] = {
    "cat-home": [
        ("Welcome & Overview", "view-home"),
    ],
    "cat-cloud": [
        ("Rclone: Remotes & Discovery", "view-remotes"),
        ("Rclone: Systemd Mounts", "view-mounts"),
        ("Rclone: Real-Time Sync & Jobs", "view-syncs"),
        ("Rclone: Global Sync Settings", "view-settings"),
    ],
    "cat-ssh": [
        ("SSH: Keys, Hosts & Network Scan", "view-ssh"),
        ("SSH: Open a Session", "view-ssh-connect"),
    ],
    "cat-backup": [
        ("Restic: Backups & Schedules", "view-restic"),
        ("Borg: Backups & Schedules", "view-borg"),
        ("Kopia: Backups & Schedules", "view-kopia"),
        ("Tar: Archive Backups", "view-tar"),
        ("Clonezilla: Disk Images", "view-clonezilla"),
        ("Find Existing Backups (Remotes & Paths)", "view-discover"),
    ],
    "cat-fs": [
        ("ZFS: Pools, Datasets & Volumes", "view-zfs"),
        ("ZFS: Snapshots & Schedules", "view-zfs-snap"),
        ("Btrfs: Subvolumes & Mounts", "view-btrfs"),
        ("Btrfs: Snapshots & Schedules", "view-btrfs-snap"),
    ],
    "cat-system": [
        ("Live Service & Sync Logs", "view-logs"),
        ("Config Backup & Restore (reinstall / new PC)", "view-cfgbak"),
        ("Check for Updates", "view-updates"),
    ],
}

VIEW_TO_CATEGORY: dict[str, str] = {
    view_id: cat_id
    for cat_id, items in CATEGORY_UTILITIES.items()
    for _, view_id in items
}

# Checked once at startup: without these the TUI itself can't do its job
# (manage user units, read journald, tail logs, take locks, run generated bash scripts).
STARTUP_DEPS: list[str] = ["bash", "systemd", "coreutils", "flock"]

VIEW_TO_DEPS: dict[str, list[str]] = {
    "view-home": [],
    "view-remotes": ["rclone"],
    "view-ssh": ["ssh"],
    "view-ssh-connect": ["ssh"],
    "view-mounts": ["rclone", "fuse", "systemd"],
    # inotifywait / cron / sudo are added per job (real-time / scheduled / root) in _deps_for_view.
    "view-syncs": ["rclone", "flock", "curl", "coreutils", "systemd"],
    "view-settings": ["rclone", "flock", "curl", "coreutils", "systemd"],
    "view-restic": ["restic", "curl", "flock", "systemd"],
    "view-zfs": ["zfs", "sudo"],
    "view-btrfs": ["btrfs", "e2fsprogs", "mount", "sudo"],
    "view-logs": ["systemd", "coreutils"],
    "view-borg": ["borg", "flock", "systemd"],
    "view-kopia": ["kopia", "flock", "systemd"],
    "view-tar": ["tar", "flock", "systemd", "coreutils"],
    "view-clonezilla": ["clonezilla", "sudo", "mount"],
    "view-discover": ["rclone"],
    "view-zfs-snap": ["zfs", "sudo", "systemd"],
    "view-btrfs-snap": ["btrfs", "sudo", "systemd", "mount"],
    # Archives are built with Python's tarfile; gpg (encryption), rclone (remote folders) and
    # sudo (system files) are added per action / per chosen location.
    "view-cfgbak": ["systemd"],
    "view-updates": [],  # pure Python (urllib); nothing to install
}

# --- PER-UTILITY DEPENDENCY DEFINITIONS ---
DEPENDENCIES = [
    # "require": "all" -> every binary must exist; "any" (default) -> one is enough.
    {
        "id": "rclone",
        "bins": ["rclone"],
        "purpose": "Core cloud sync, bisync & VFS mount engine",
        # --conflict-resolve / --conflict-loser / --recover used by the generated bisync
        # worker were added in rclone v1.66. Debian 12 / Ubuntu 24.04 ship v1.60.
        "min_version": (1, 66, 0),
        "version_cmd": ["rclone", "version"],
        "upgrade_hint": "sudo -v && curl https://rclone.org/install.sh | sudo bash",
        "packages": {
            "apt": "rclone",
            "dnf": "rclone",
            "pacman": "rclone",
            "zypper": "rclone",
            "apk": "rclone",
        },
    },
    {
        "id": "restic",
        "bins": ["restic"],
        "purpose": "Encrypted deduplicated snapshot backups",
        "packages": {
            "apt": "restic",
            "dnf": "restic",
            "pacman": "restic",
            "zypper": "restic",
            "apk": "restic",
        },
    },
    {
        "id": "zfs",
        "bins": ["zfs", "zpool"],
        "require": "all",
        "purpose": "ZFS pool, dataset & zvol management",
        "pm_note": {
            "dnf": "Fedora/RHEL need the OpenZFS repo (zfsonlinux.org) enabled first.",
            "pacman": "Arch ships zfs-utils in the AUR / archzfs repo, not the official repos.",
            "zypper": "openSUSE needs the filesystems OBS repo enabled first.",
        },
        "packages": {
            "apt": "zfsutils-linux",
            "dnf": "zfs",
            "pacman": "zfs-utils",
            "zypper": "zfs",
            "apk": "zfs",
        },
    },
    {
        "id": "btrfs",
        "bins": ["btrfs"],
        "purpose": "Btrfs filesystem, subvolume & property management",
        "packages": {
            "apt": "btrfs-progs",
            "dnf": "btrfs-progs",
            "pacman": "btrfs-progs",
            "zypper": "btrfsprogs",
            "apk": "btrfs-progs",
        },
    },
    {
        "id": "inotifywait",
        "bins": ["inotifywait"],
        "purpose": "Real-time filesystem event watcher",
        "packages": {
            "apt": "inotify-tools",
            "dnf": "inotify-tools",
            "pacman": "inotify-tools",
            "zypper": "inotify-tools",
            "apk": "inotify-tools",
        },
    },
    {
        "id": "fuse",
        "bins": ["fusermount3", "fusermount"],
        "purpose": "FUSE userspace filesystem support for rclone mount",
        "packages": {
            "apt": "fuse3",
            "dnf": "fuse3",
            "pacman": "fuse3",
            "zypper": "fuse3",
            "apk": "fuse3",
        },
    },
    {
        "id": "curl",
        "bins": ["curl"],
        "purpose": "Discord webhook HTTP notifications",
        "packages": {
            "apt": "curl",
            "dnf": "curl",
            "pacman": "curl",
            "zypper": "curl",
            "apk": "curl",
        },
    },
    {
        "id": "flock",
        "bins": ["flock"],
        "purpose": "Concurrent sync, backup & log file locking",
        "packages": {
            "apt": "util-linux",
            "dnf": "util-linux",
            "pacman": "util-linux",
            "zypper": "util-linux",
            "apk": "util-linux",
        },
    },
    {
        "id": "ssh",
        "bins": ["ssh", "ssh-keygen", "ssh-copy-id"],
        "require": "all",
        "purpose": "SSH key generation & remote SFTP setup",
        "packages": {
            "apt": "openssh-client",
            "dnf": "openssh-clients",
            "pacman": "openssh",
            "zypper": "openssh",
            "apk": "openssh-client",
        },
    },
    {
        "id": "bash",
        "bins": ["bash"],
        "purpose": "Runs the generated rclone-sync-*.sh and backup scripts",
        "packages": {"apt": "bash", "dnf": "bash", "pacman": "bash", "zypper": "bash", "apk": "bash"},
    },
    {
        "id": "systemd",
        "bins": ["systemctl", "journalctl"],
        "require": "all",
        "purpose": "User services/timers for mounts, sync daemon & backups; journald log viewer",
        "packages": {"apt": "systemd", "dnf": "systemd", "pacman": "systemd", "zypper": "systemd", "apk": "systemd"},
        "pm_note": {"apk": "Alpine uses OpenRC; the generated units need a systemd-based distro."},
    },
    {
        "id": "coreutils",
        "bins": ["tail", "md5sum", "mktemp"],
        "require": "all",
        "purpose": "Log tailing, sync lock hashing & temp files in generated scripts",
        "packages": {"apt": "coreutils", "dnf": "coreutils", "pacman": "coreutils", "zypper": "coreutils", "apk": "coreutils"},
    },
    {
        "id": "e2fsprogs",
        "bins": ["chattr"],
        "purpose": "chattr +C (nodatacow) for Btrfs database / VM tuning",
        "packages": {"apt": "e2fsprogs", "dnf": "e2fsprogs", "pacman": "e2fsprogs", "zypper": "e2fsprogs", "apk": "e2fsprogs-extra"},
    },
    {
        "id": "mount",
        "bins": ["mount", "umount", "findmnt"],
        "require": "all",
        "purpose": "Mounting Btrfs subvolumes & resolving filesystem UUIDs",
        "packages": {"apt": "mount", "dnf": "util-linux", "pacman": "util-linux", "zypper": "util-linux", "apk": "util-linux"},
    },
    {
        "id": "sudo",
        "bins": ["sudo"],
        "purpose": "Privileged ZFS / Btrfs / fstab operations",
        "packages": {"apt": "sudo", "dnf": "sudo", "pacman": "sudo", "zypper": "sudo", "apk": "sudo"},
    },
]

DEPENDENCIES.extend([
    {
        "id": "borg",
        "bins": ["borg"],
        "purpose": "Borg deduplicating encrypted backups",
        "packages": {"apt": "borgbackup", "dnf": "borgbackup", "pacman": "borg", "zypper": "borgbackup", "apk": "borgbackup"},
        # Jobs use Borg 1.2+ commands (borg compact). Borg 2 changed the CLI and repo format.
        "min_version": (1, 2, 0),
        "max_version": (2, 0, 0),
        "version_cmd": ["borg", "--version"],
        "upgrade_hint": "install Borg 1.2–1.4 from your distro (or pip install 'borgbackup<2')",
    },
    {
        "id": "kopia",
        "bins": ["kopia"],
        "purpose": "Kopia deduplicating encrypted snapshots",
        "packages": {"apt": "kopia", "dnf": "kopia", "pacman": "kopia", "zypper": "kopia", "apk": "kopia"},
        "pm_note": {"*": "Kopia usually isn't in the default repos: add Kopia's own apt/rpm repo first "
                         "(kopia.io/docs/installation), or on Arch install kopia-bin from the AUR."},
    },
    {
        "id": "tar",
        "bins": ["tar"],
        "purpose": "Tar archive backups",
        "packages": {"apt": "tar", "dnf": "tar", "pacman": "tar", "zypper": "tar", "apk": "tar"},
    },
    {
        "id": "zstd",
        "bins": ["zstd"],
        "purpose": "zstd compression for tar archives & snapshot sends",
        "packages": {"apt": "zstd", "dnf": "zstd", "pacman": "zstd", "zypper": "zstd", "apk": "zstd"},
    },
    {
        "id": "gzip",
        "bins": ["gzip"],
        "purpose": "gzip compression for tar archives",
        "packages": {"apt": "gzip", "dnf": "gzip", "pacman": "gzip", "zypper": "gzip", "apk": "gzip"},
    },
    {
        "id": "xz",
        "bins": ["xz"],
        "purpose": "xz compression for tar archives",
        "packages": {"apt": "xz-utils", "dnf": "xz", "pacman": "xz", "zypper": "xz", "apk": "xz"},
    },
    {
        "id": "gpg",
        "bins": ["gpg"],
        "purpose": "Encrypting tar archives",
        "packages": {"apt": "gnupg", "dnf": "gnupg2", "pacman": "gnupg", "zypper": "gpg2", "apk": "gnupg"},
    },
    {
        "id": "clonezilla",
        "bins": ["clonezilla", "ocs-sr"],
        "require": "all",
        "purpose": "Clonezilla disk & partition imaging",
        "packages": {"apt": "clonezilla", "dnf": "clonezilla", "pacman": "clonezilla", "zypper": "clonezilla", "apk": "clonezilla"},
        "pm_note": {"*": "Clonezilla is only packaged for Debian/Ubuntu. Elsewhere, boot the Clonezilla Live ISO "
                         "(clonezilla.org) — this view can still find and organise your images.",
                    "apt": ""},
    },
])

DEPENDENCIES.append({
    "id": "clipboard",
    "bins": ["wl-copy", "xclip", "xsel"],
    "purpose": "Copy buttons (commands, logs) into your desktop clipboard",
    "packages": ({"apt": "wl-clipboard", "dnf": "wl-clipboard", "pacman": "wl-clipboard",
                  "zypper": "wl-clipboard", "apk": "wl-clipboard"}
                 if os.environ.get("WAYLAND_DISPLAY") else
                 {"apt": "xclip", "dnf": "xclip", "pacman": "xclip", "zypper": "xclip", "apk": "xclip"}),
})
DEPENDENCIES.append({
    "id": "cron",
    "bins": ["crontab"],
    "purpose": "Scheduled sync jobs (user or root crontab)",
    "packages": {"apt": "cron", "dnf": "cronie", "pacman": "cronie", "zypper": "cronie", "apk": "cronie"},
    "pm_note": {"*": "After installing, start the cron daemon: sudo systemctl enable --now cronie "
                     "(or crond on Fedora).",
                "apt": "After installing, make sure it runs: sudo systemctl enable --now cron"},
})
DEPENDENCIES.append({
    "id": "gpg",
    "bins": ["gpg", "gpg2"],
    "purpose": "Encrypting / decrypting config backups with a passphrase",
    "packages": {"apt": "gnupg", "dnf": "gnupg2", "pacman": "gnupg", "zypper": "gpg2", "apk": "gnupg"},
    "min_version": (2, 2, 7),  # --no-symkey-cache / loopback pinentry
    "version_cmd": ["gpg", "--version"],
    "upgrade_hint": "install GnuPG 2.2.7 or newer from your distro",
})

DEPENDENCY_BY_ID: dict[str, dict] = {d["id"]: d for d in DEPENDENCIES}


def human_size(n: int | float) -> str:
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def _parse_version(text: str) -> tuple[int, ...] | None:
    m = re.search(r"v?(\d+)\.(\d+)(?:\.(\d+))?", text)
    if not m:
        return None
    return tuple(int(g or 0) for g in m.groups())


def _installed_version(dep: dict) -> tuple[int, ...] | None:
    try:
        res = subprocess.run(dep["version_cmd"], capture_output=True, text=True, timeout=5)
        first = (res.stdout or res.stderr).splitlines()
        return _parse_version(first[0]) if first else None
    except Exception:
        return None


def detect_package_manager() -> tuple[str | None, list[str]]:
    if shutil.which("apt-get"):
        return "apt", ["sudo", "apt-get", "install", "-y"]
    if shutil.which("dnf"):
        return "dnf", ["sudo", "dnf", "install", "-y"]
    if shutil.which("pacman"):
        return "pacman", ["sudo", "pacman", "-S", "--noconfirm"]
    if shutil.which("zypper"):
        return "zypper", ["sudo", "zypper", "install", "-y"]
    if shutil.which("apk"):
        return "apk", ["sudo", "apk", "add"]
    return None, []


def scan_dependencies(dep_ids: list[str] | None = None) -> list[dict]:
    pm_name, _ = detect_package_manager()
    selected = DEPENDENCIES if dep_ids is None else [d for d in DEPENDENCIES if d["id"] in dep_ids]
    results = []
    for dep in selected:
        present = [b for b in dep["bins"] if shutil.which(b)]
        missing_bins = [b for b in dep["bins"] if b not in present]
        if dep.get("require", "any") == "all":
            installed = not missing_bins
        else:
            installed = bool(present)
        pkg = dep["packages"].get(pm_name or "apt", dep["id"])

        version_str = ""
        outdated = False
        if installed and (dep.get("min_version") or dep.get("max_version")):
            ver = _installed_version(dep)
            if ver is not None:
                version_str = ".".join(str(x) for x in ver)
                if dep.get("min_version") and ver < dep["min_version"]:
                    outdated = True
                if dep.get("max_version") and ver >= dep["max_version"]:
                    outdated = True
        req_parts = []
        if dep.get("min_version"):
            req_parts.append("≥ " + ".".join(str(x) for x in dep["min_version"]))
        if dep.get("max_version"):
            req_parts.append("< " + ".".join(str(x) for x in dep["max_version"]))
        notes = dep.get("pm_note", {})
        pm_note = notes.get(pm_name or "", notes.get("*", ""))

        results.append({
            "id": dep["id"],
            "installed": installed,
            "found_bin": present[0] if present else None,
            "missing_bins": missing_bins if not installed else [],
            "purpose": dep["purpose"],
            "package": pkg,
            "version": version_str,
            "outdated": outdated,
            "min_version": " and ".join(req_parts),
            "upgrade_hint": dep.get("upgrade_hint", ""),
            "pm_note": pm_note,
        })
    return results


def check_runtime_environment(view_id: str | None = None) -> list[str]:
    """Non-package problems a binary check can't see (kernel features, session bus)."""
    problems: list[str] = []
    startup = view_id is None
    if (startup or view_id in ("view-mounts", "view-syncs", "view-settings", "view-restic", "view-logs",
                               "view-cfgbak")) \
            and shutil.which("systemctl"):
        try:
            res = subprocess.run(
                ["systemctl", "--user", "show-environment"], capture_output=True, text=True, timeout=5
            )
            if res.returncode != 0:
                problems.append(
                    "No systemd user session reachable (systemctl --user failed). Mounts, the sync "
                    "daemon and backup timers won't work. Log in via a full session, or run "
                    "'loginctl enable-linger $USER' and re-login."
                )
        except Exception:
            pass
    if startup and shutil.which("loginctl"):
        try:
            res = subprocess.run(
                ["loginctl", "show-user", os.environ.get("USER", ""), "-p", "Linger", "--value"],
                capture_output=True, text=True, timeout=5,
            )
            if res.returncode == 0 and res.stdout.strip() == "no":
                problems.append(
                    "User lingering is off: mounts, the sync daemon and backup timers only run while "
                    "you're logged in. Enable with 'sudo loginctl enable-linger $USER' if this is a server."
                )
        except Exception:
            pass
    if view_id == "view-mounts" and not Path("/dev/fuse").exists():
        problems.append("/dev/fuse is missing (FUSE kernel module not loaded, or running in a container).")
    if view_id == "view-zfs" and shutil.which("zfs") and not Path("/dev/zfs").exists():
        problems.append("/dev/zfs is missing: the ZFS kernel module isn't loaded (try 'sudo modprobe zfs').")
    return problems


def load_state() -> dict:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    if STATE_FILE.exists():
        try:
            data = {**copy.deepcopy(DEFAULT_STATE), **json.loads(STATE_FILE.read_text())}
            for s in data.get("syncs", []):
                if "mode" not in s:
                    s["mode"] = "oneway"
            normalize_sync_jobs(data)
            return data
        except json.JSONDecodeError:
            # Keep the broken file instead of silently overwriting it on the next save
            # (restic jobs are not re-discoverable from disk).
            backup = STATE_FILE.with_name(f"state.corrupt-{int(time.time())}.json")
            STATE_FILE.rename(backup)
            print(f"WARNING: {STATE_FILE} was unreadable; moved to {backup}", file=sys.stderr)
    return copy.deepcopy(DEFAULT_STATE)


def save_state(state: dict) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    tmp = STATE_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state, indent=2))
    os.replace(tmp, STATE_FILE)


def get_rclone_remotes_detailed() -> list[dict]:
    if not shutil.which("rclone"):
        return []
    try:
        res = subprocess.run(
            ["rclone", "listremotes", "--long"], capture_output=True, text=True, check=True
        )
        remotes = []
        for line in res.stdout.splitlines():
            line = line.strip()
            if not line:
                continue
            parts = line.split(None, 1)
            rname = parts[0].strip()
            rtype = parts[1].strip() if len(parts) > 1 else "Configured Remote"
            remotes.append({"name": rname, "type": rtype})
        return remotes
    except Exception:
        try:
            res = subprocess.run(
                ["rclone", "listremotes"], capture_output=True, text=True, check=True
            )
            return [{"name": r.strip(), "type": "Configured Remote"} for r in res.stdout.splitlines() if r.strip()]
        except Exception:
            return []


def run_systemctl_user(*args: str) -> tuple[bool, str]:
    try:
        res = subprocess.run(
            ["systemctl", "--user", *args], capture_output=True, text=True
        )
        return res.returncode == 0, (res.stdout + res.stderr).strip()
    except Exception as e:
        return False, str(e)


def run_systemctl_system_status(unit: str) -> str:
    try:
        res = subprocess.run(
            ["systemctl", "is-active", unit], capture_output=True, text=True
        )
        return res.stdout.strip() or "inactive"
    except Exception:
        return "unknown"


def get_restic_timer_status(slug: str) -> dict:
    timer_name = f"restic-backup-{slug}.timer"
    service_name = f"restic-backup-{slug}.service"
    timer_path = SYSTEMD_USER_DIR / timer_name
    installed = timer_path.exists()
    _, timer_active = run_systemctl_user("is-active", timer_name)
    _, timer_enabled = run_systemctl_user("is-enabled", timer_name)
    _, svc_active = run_systemctl_user("is-active", service_name)
    return {
        "installed": installed,
        "timer_name": timer_name,
        "service_name": service_name,
        "timer_active": timer_active or "inactive",
        "timer_enabled": timer_enabled or "disabled",
        "svc_active": svc_active or "inactive",
    }


def graphical_session() -> str:
    """'wayland', 'x11' or '' (SSH / console: no clipboard tool can reach your desktop)."""
    if os.environ.get("WAYLAND_DISPLAY"):
        return "wayland"
    if os.environ.get("DISPLAY"):
        return "x11"
    return ""


def _clipboard_backends() -> list[tuple[str, list[str], list[str], list[str]]]:
    """(name, copy cmd, read-back cmd, primary-selection cmd) usable in this session, best first."""
    out = []
    session = graphical_session()
    if session == "wayland" and shutil.which("wl-copy"):
        out.append(("wl-copy", ["wl-copy"], ["wl-paste", "--no-newline"], ["wl-copy", "--primary"]))
    if os.environ.get("DISPLAY"):  # also XWayland: X tools work there, but come second
        if shutil.which("xclip"):
            out.append(("xclip", ["xclip", "-selection", "clipboard"], ["xclip", "-selection", "clipboard", "-o"],
                        ["xclip", "-selection", "primary"]))
        if shutil.which("xsel"):
            out.append(("xsel", ["xsel", "--clipboard", "--input"], ["xsel", "--clipboard", "--output"],
                        ["xsel", "--primary", "--input"]))
    if sys.platform == "darwin" and shutil.which("pbcopy"):
        out.append(("pbcopy", ["pbcopy"], ["pbpaste"], []))
    return out


def write_system_clipboard(text: str) -> tuple[str, bool]:
    """Copy text and read it back. Returns (backend, verified).

    The clipboard tools fork a helper that keeps serving the text; its output must go to
    /dev/null (an inherited pipe made the call hang, the terminal got stray output) and it gets
    its own session so quitting the TUI doesn't take the clipboard contents with it.
    """
    data = text.encode("utf-8")
    quiet = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "start_new_session": True}
    for name, copy_cmd, read_cmd, primary_cmd in _clipboard_backends():
        try:
            subprocess.run(copy_cmd, input=data, check=True, timeout=3, **quiet)
            got = subprocess.run(read_cmd, stdin=subprocess.DEVNULL, capture_output=True, timeout=3).stdout
        except Exception:
            continue
        if got.rstrip(b"\n") == data.rstrip(b"\n"):
            if primary_cmd:  # middle-click paste too; best effort
                try:
                    subprocess.run(primary_cmd, input=data, timeout=3, **quiet)
                except Exception:
                    pass
            return name, True
    return "OSC-52", False


def clipboard_result_message(what: str, backend: str, verified: bool) -> tuple[str, str]:
    """(message, severity) telling the user honestly whether the copy really happened."""
    if verified:
        return f"📋 Copied {what} to the clipboard ({backend}, checked).", "information"
    session = graphical_session()
    if session:
        tool = "wl-clipboard" if session == "wayland" else "xclip"
        return (f"⚠️ Couldn't confirm {what} was copied: no working clipboard tool for your {session} session. "
                f"Install '{tool}' (or use 🖥️ Show in Terminal and copy it with the mouse).", "warning")
    return (f"⚠️ {what.capitalize()} was sent with OSC 52, which only some terminals accept (kitty, WezTerm, foot, "
            "iTerm2, Windows Terminal, tmux with set-clipboard on; not GNOME Terminal/Konsole by default). Over "
            "SSH no desktop clipboard is reachable — if paste is empty, use 🖥️ Show in Terminal and copy it "
            "with the mouse.", "warning")


# --- ZFS SCANNING & MANAGEMENT HELPERS ---
ZFS_TUNING_PRESETS: dict[str, dict[str, str]] = {
    "sql_oltp": {
        "label": "SQL Database / OLTP (16K recordsize, noatime, lz4)",
        "props": {
            "recordsize": "16K",
            "atime": "off",
            "compression": "lz4",
            "logbias": "throughput",
        },
    },
    "vm_zvol": {
        "label": "VM / Block Storage Zvol (16K volblocksize, lz4)",
        "props": {
            "volblocksize": "16K",
            "compression": "lz4",
        },
    },
    "media_large": {
        "label": "Media / Large Files (1M recordsize, noatime, zstd)",
        "props": {
            "recordsize": "1M",
            "atime": "off",
            "compression": "zstd",
        },
    },
    "general_balanced": {
        "label": "General Purpose (lz4 compression, noatime)",
        "props": {
            "compression": "lz4",
            "atime": "off",
        },
    },
}


def scan_zfs_pools_and_datasets() -> dict:
    pools: list[dict] = []
    datasets: list[dict] = []

    if shutil.which("zpool"):
        res = subprocess.run(
            ["zpool", "list", "-H", "-o", "name,size,alloc,free,health"],
            capture_output=True,
            text=True,
        )
        if res.returncode == 0:
            for line in res.stdout.splitlines():
                parts = line.split("\t")
                if len(parts) >= 5:
                    pools.append({
                        "name": parts[0],
                        "size": parts[1],
                        "alloc": parts[2],
                        "free": parts[3],
                        "health": parts[4],
                    })

    if shutil.which("zfs"):
        res = subprocess.run(
            [
                "zfs", "list", "-H", "-t", "filesystem,volume",
                "-o", "name,type,used,avail,mountpoint,compression,recordsize,volblocksize",
            ],
            capture_output=True,
            text=True,
        )
        if res.returncode == 0:
            for line in res.stdout.splitlines():
                parts = line.split("\t")
                if len(parts) >= 8:
                    datasets.append({
                        "name": parts[0],
                        "type": parts[1],
                        "used": parts[2],
                        "avail": parts[3],
                        "mountpoint": parts[4],
                        "compression": parts[5],
                        "recordsize": parts[6],
                        "volblocksize": parts[7],
                    })

    return {"pools": pools, "datasets": datasets}


def get_zfs_dataset_properties(dataset_name: str) -> dict[str, str]:
    if not shutil.which("zfs"):
        return {}
    res = subprocess.run(
        [
            "zfs", "get", "-H", "-o", "property,value",
            "mountpoint,compression,recordsize,volblocksize,atime,logbias,sync,primarycache",
            dataset_name,
        ],
        capture_output=True,
        text=True,
    )
    props: dict[str, str] = {}
    if res.returncode == 0:
        for line in res.stdout.splitlines():
            parts = line.split("\t", 1)
            if len(parts) == 2:
                props[parts[0].strip()] = parts[1].strip()
    return props


def create_zfs_item(
    name: str,
    kind: str = "filesystem",
    size: str = "",
    mountpoint: str = "",
    compression: str = "lz4",
) -> tuple[bool, str]:
    if not shutil.which("zfs"):
        return False, "zfs binary not found"
    cmd = ["zfs", "create"]
    if kind == "volume":
        if not size:
            return False, "Volume size (e.g. 20G) is required for a ZFS volume."
        cmd.extend(["-V", size])
    if compression and compression != "default":
        cmd.extend(["-o", f"compression={compression}"])
    if kind == "filesystem" and mountpoint:
        cmd.extend(["-o", f"mountpoint={mountpoint}"])
    cmd.append(name)

    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode == 0:
        return True, f"Created ZFS {kind} '{name}'."
    err = (res.stderr or res.stdout).strip()
    if "permission" in err.lower():
        res2 = subprocess.run(["sudo", "-n", *cmd], capture_output=True, text=True)
        if res2.returncode == 0:
            return True, f"Created ZFS {kind} '{name}' (via sudo)."
        err = (res2.stderr or res2.stdout).strip()
    return False, f"Failed to create ZFS {kind} '{name}': {err}"


def apply_zfs_properties(dataset_name: str, props: dict[str, str]) -> tuple[bool, str]:
    if not shutil.which("zfs"):
        return False, "zfs binary not found"
    if not props:
        return True, "No properties to update."

    cmds = [["zfs", "set", f"{k}={v}", dataset_name] for k, v in props.items() if v]
    for cmd in cmds:
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            err = (res.stderr or res.stdout).strip()
            if "permission" in err.lower():
                res2 = subprocess.run(["sudo", "-n", *cmd], capture_output=True, text=True)
                if res2.returncode != 0:
                    return False, f"Failed {' '.join(cmd)}: {(res2.stderr or res2.stdout).strip()}"
            else:
                return False, f"Failed {' '.join(cmd)}: {err}"
    return True, f"Updated {len(cmds)} property setting(s) on '{dataset_name}'."


# --- BTRFS SCANNING & MANAGEMENT HELPERS ---
BTRFS_TUNING_PRESETS: dict[str, dict] = {
    "sql_oltp": {
        "label": "SQL Database / OLTP (nodatacow, noatime)",
        "props": {"nodatacow": "true"},
        "mount_opts": "noatime,nodatacow",
    },
    "vm_images": {
        "label": "VM / Large Disk Images (nodatacow, noatime)",
        "props": {"nodatacow": "true"},
        "mount_opts": "noatime,nodatacow",
    },
    "general_zstd": {
        "label": "General / Compressed (compress=zstd:3, noatime)",
        "props": {"compression": "zstd:3"},
        "mount_opts": "noatime,compress=zstd:3",
    },
    "default_clean": {
        "label": "Standard / Default (noatime)",
        "props": {},
        "mount_opts": "noatime",
    },
}


def scan_btrfs_filesystems_and_subvolumes() -> dict:
    filesystems: list[dict] = []
    subvolumes: list[dict] = []

    if not shutil.which("btrfs"):
        return {"filesystems": filesystems, "subvolumes": subvolumes}

    res_fs = subprocess.run(["btrfs", "filesystem", "show"], capture_output=True, text=True)
    if res_fs.returncode == 0:
        cur_uuid = ""
        cur_total = "-"
        cur_used = "-"
        devs: list[str] = []
        for line in res_fs.stdout.splitlines():
            m_hdr = re.match(r"^Label:\s*(.*?)\s+uuid:\s*([0-9a-fA-F-]+)", line)
            if m_hdr:
                if cur_uuid:
                    filesystems.append({
                        "uuid": cur_uuid,
                        "total": cur_total,
                        "used": cur_used,
                        "devices": ", ".join(devs) or "-",
                    })
                cur_uuid = m_hdr.group(2)
                cur_total = "-"
                cur_used = "-"
                devs = []
                continue
            m_tot = re.search(r"Total devices\s+\d+\s+FS bytes used\s+([0-9.]+[KMGTP]?i?B?)", line)
            if m_tot:
                cur_used = m_tot.group(1)
            m_dev = re.search(r"devid\s+\d+\s+size\s+([^\s]+)\s+used\s+([^\s]+)\s+path\s+(.+)$", line)
            if m_dev:
                cur_total = m_dev.group(1)
                devs.append(m_dev.group(3).strip())
        if cur_uuid:
            filesystems.append({
                "uuid": cur_uuid,
                "total": cur_total,
                "used": cur_used,
                "devices": ", ".join(devs) or "-",
            })

    btrfs_mounts: list[dict] = []
    if Path("/proc/mounts").exists():
        for line in Path("/proc/mounts").read_text(errors="replace").splitlines():
            parts = line.split()
            if len(parts) >= 4 and parts[2] == "btrfs":
                mp = _decode_proc_mount_path(parts[1])
                opts = parts[3]
                m_sv = re.search(r"subvolid=(\d+)", opts)
                m_path = re.search(r"(?:^|,)subvol=([^,]*)", opts)
                btrfs_mounts.append({
                    "device": parts[0],
                    "mountpoint": mp,
                    "opts": opts,
                    "subvolid": m_sv.group(1) if m_sv else "",
                    "subvol": m_path.group(1) if m_path else "/",
                })

    # `btrfs subvolume list -p -u` prints e.g.
    #   ID 256 gen 812 parent 5 top level 5 uuid 1f0e... path @home
    # The original regex required a non-existent "gc N" field, so nothing ever matched.
    # Extra columns are tolerated in case a btrfs-progs version adds some.
    row_re = re.compile(
        r"^ID\s+(\d+)\s+gen\s+\d+\s+(?:cgen\s+\d+\s+)?parent\s+(\d+)\s+top level\s+(\d+)"
        r"(?:\s+\S+\s+\S+)*?\s+uuid\s+([0-9a-fA-F-]+)\s+path\s+(.+)$"
    )
    seen_devices: set[str] = set()
    for bm in btrfs_mounts:
        mp = bm["mountpoint"]
        if bm["device"] in seen_devices:
            continue  # one listing per filesystem is enough; it covers all subvolumes
        seen_devices.add(bm["device"])
        res_sv = subprocess.run(
            ["btrfs", "subvolume", "list", "-p", "-u", mp],
            capture_output=True,
            text=True,
        )
        if res_sv.returncode != 0:
            err = (res_sv.stderr or res_sv.stdout).strip()
            subvolumes.append({
                "id": "-", "parent_id": "-", "root_mount": mp, "mountpoint": "-",
                "path": f"(listing failed: {err[:60]} — needs root?)", "uuid": "",
                "device": bm["device"], "error": True,
            })
            continue
        for line in res_sv.stdout.splitlines():
            m_row = row_re.match(line.strip())
            if not m_row:
                continue
            sv_id, parent_id, _, uuid_str, rel_path = m_row.groups()
            matched_mp = next(
                (x["mountpoint"] for x in btrfs_mounts
                 if x["subvolid"] == sv_id and x["device"] == bm["device"]),
                "-",
            )
            subvolumes.append({
                "id": sv_id,
                "parent_id": parent_id,
                "root_mount": mp,
                "mountpoint": matched_mp,
                "path": rel_path.strip(),
                "uuid": uuid_str,
                "device": bm["device"],
            })

    return {"filesystems": filesystems, "subvolumes": subvolumes, "mounts": btrfs_mounts}


def _run_maybe_sudo(cmd: list[str]) -> subprocess.CompletedProcess:
    """Run as the user; on a permission error retry with non-interactive sudo.

    The app primes sudo credentials (sudo -v, outside the TUI) before calling helpers
    that use this, so `sudo -n` never blocks on a hidden password prompt.
    """
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode == 0:
        return res
    err = (res.stderr or res.stdout).lower()
    if any(k in err for k in ("permission", "not permitted", "only root", "must be superuser")):
        return subprocess.run(["sudo", "-n", *cmd], capture_output=True, text=True)
    return res


def _mkdir_maybe_sudo(path: Path) -> tuple[bool, str]:
    try:
        path.mkdir(parents=True, exist_ok=True)
        return True, ""
    except PermissionError:
        res = subprocess.run(["sudo", "-n", "mkdir", "-p", str(path)], capture_output=True, text=True)
        if res.returncode == 0:
            return True, ""
        return False, (res.stderr or res.stdout).strip() or f"Permission denied creating {path}"
    except OSError as e:
        return False, str(e)


def create_btrfs_subvolume(
    parent_mount: str,
    subvol_name: str,
    mountpoint: str = "",
    device: str = "",
    parent_subvol: str = "/",
) -> tuple[bool, str]:
    if not shutil.which("btrfs"):
        return False, "btrfs binary not found"
    target = Path(parent_mount) / subvol_name.lstrip("/")
    ok_dir, err_dir = _mkdir_maybe_sudo(target.parent)
    if not ok_dir:
        return False, f"Cannot create parent directory '{target.parent}': {err_dir}"
    res = _run_maybe_sudo(["btrfs", "subvolume", "create", str(target)])
    if res.returncode != 0:
        return False, f"Failed to create subvolume '{target}': {(res.stderr or res.stdout).strip()}"

    if mountpoint:
        if not device:
            return False, f"Created subvolume '{target}', but its device is unknown so it wasn't mounted."
        rel = "/".join(p for p in (parent_subvol.strip("/"), subvol_name.strip("/")) if p)
        ok_m, msg_m = set_btrfs_subvolume_mountpoint(device, rel, mountpoint, persist_fstab=False)
        if not ok_m:
            return False, f"Created subvolume '{target}', but mount failed: {msg_m}"
        return True, f"Created subvolume '{target}' and mounted at '{mountpoint}'."
    return True, f"Created Btrfs subvolume '{target}'."


def _fs_uuid_for_device(device: str) -> str:
    if not shutil.which("findmnt"):
        return ""
    res = subprocess.run(["findmnt", "-n", "-o", "UUID", "--source", device],
                         capture_output=True, text=True)
    lines = res.stdout.split()
    return lines[0] if res.returncode == 0 and lines else ""


def set_btrfs_subvolume_mountpoint(
    device: str,
    subvol_rel: str,
    mountpoint: str,
    mount_opts: str = "defaults",
    persist_fstab: bool = False,
) -> tuple[bool, str]:
    """Mount a subvolume by device + subvol= option.

    `mount /some/dir /mnt/x` (what the original code did) fails with "not a block device";
    a subvolume has to be mounted from the filesystem's device with -o subvol=<path>.
    """
    if not shutil.which("mount"):
        return False, "mount binary not found"
    mp_path = Path(os.path.expanduser(mountpoint))
    ok_dir, err_dir = _mkdir_maybe_sudo(mp_path)
    if not ok_dir:
        return False, f"Cannot create mountpoint '{mp_path}': {err_dir}"

    clean_opts = [o for o in mount_opts.split(",") if o and o != "defaults"
                  and not o.startswith(("subvol=", "subvolid="))]
    full_opts = ",".join([f"subvol=/{subvol_rel.strip('/')}", *clean_opts])
    res = _run_maybe_sudo(["mount", "-o", full_opts, device, str(mp_path)])
    if res.returncode != 0:
        return False, f"Mount failed: {(res.stderr or res.stdout).strip()}"

    if persist_fstab:
        uuid = _fs_uuid_for_device(device)
        source = f"UUID={uuid}" if uuid else device
        fstab_line = f"{source}  {mp_path}  btrfs  {full_opts}  0  0\n"
        try:
            existing = Path("/etc/fstab").read_text(errors="replace")
            already = any(
                len(ln.split()) >= 2 and ln.split()[1] == str(mp_path)
                for ln in existing.splitlines() if not ln.lstrip().startswith("#")
            )
            if not already:
                helper_cmd = (
                    f"cp /etc/fstab /etc/fstab.bak.backupmanager && "
                    f"printf '%s' {shlex.quote(fstab_line)} >> /etc/fstab"
                )
                f_res = subprocess.run(["sudo", "-n", "sh", "-c", helper_cmd], capture_output=True, text=True)
                if f_res.returncode != 0:
                    return True, f"Mounted at '{mp_path}', but /etc/fstab update failed: {(f_res.stderr or f_res.stdout).strip()}"
        except Exception as e:
            return True, f"Mounted at '{mp_path}', but could not update /etc/fstab: {e}"

    return True, f"Mounted subvolume '/{subvol_rel.strip('/')}' at '{mp_path}' ({full_opts})."


def apply_btrfs_properties(target_path: str, props: dict[str, str]) -> tuple[bool, str]:
    if not shutil.which("btrfs"):
        return False, "btrfs binary not found"
    if not props:
        return True, "No Btrfs properties to update."

    notes: list[str] = []
    for k, v in props.items():
        if k == "nodatacow" and v.lower() in ("true", "1", "yes", "on"):
            if not shutil.which("chattr"):
                return False, "chattr not found (install e2fsprogs) — needed for nodatacow."
            cmd = ["chattr", "+C", target_path]
            notes.append("+C only affects files created after this point")
        else:
            cmd = ["btrfs", "property", "set", target_path, k, v]
        res = _run_maybe_sudo(cmd)
        if res.returncode != 0:
            return False, f"Failed {' '.join(cmd)}: {(res.stderr or res.stdout).strip()}"
    suffix = f" ({'; '.join(notes)})" if notes else ""
    return True, f"Applied {len(props)} Btrfs setting(s) on '{target_path}'{suffix}."


# --- SSH KEY DISCOVERY ---
def list_local_ssh_pubkeys() -> list[dict]:
    keys: list[dict] = []
    if not SSH_DIR.exists():
        return keys
    preferred = ["id_ed25519.pub", "id_ecdsa.pub", "id_rsa.pub"]
    pub_files = sorted(
        SSH_DIR.glob("*.pub"),
        key=lambda p: (0 if p.name in preferred else 1, p.name),
    )
    for pub in pub_files:
        priv = pub.with_suffix("")
        if priv.exists():
            try:
                pub_line = pub.read_text(errors="replace").strip()
                parts = pub_line.split()
                key_type = parts[0] if parts else "ssh-key"
                comment = parts[2] if len(parts) > 2 else ""
            except Exception:
                key_type = "ssh-key"
                comment = ""
            keys.append({
                "pub_path": str(pub),
                "priv_path": str(priv),
                "name": priv.name,
                "key_type": key_type,
                "comment": comment,
            })
    return keys


# --- REMOTE REFERENCE FINDER ---
def _remote_prefix(remote_name: str) -> str:
    return remote_name if remote_name.endswith(":") else f"{remote_name}:"


def _spec_uses_remote(spec: str, prefix: str) -> bool:
    for part in spec.split(","):
        cleaned = part.strip()
        if cleaned.startswith("rclone:"):
            cleaned = cleaned[len("rclone:"):]
        if cleaned == prefix or cleaned.startswith(prefix):
            return True
    return False


def find_remote_dependents(state: dict, remote_name: str) -> dict:
    prefix = _remote_prefix(remote_name)
    affected_mounts = [
        m for m in state.get("mounts", [])
        if _spec_uses_remote(m.get("remote", ""), prefix)
    ]
    affected_syncs = []
    for idx, s in enumerate(state.get("syncs", [])):
        if _spec_uses_remote(s.get("source", ""), prefix) or _spec_uses_remote(s.get("dest", ""), prefix):
            affected_syncs.append((idx, s))
    affected_restic = [
        rj for rj in state.get("restic_jobs", [])
        if _spec_uses_remote(rj.get("repo", ""), prefix)
    ]
    affected_backups = [
        bj for bj in state.get("backup_jobs", [])
        if _spec_uses_remote(bj.get("repo", ""), prefix)
    ]
    return {
        "remote": prefix,
        "mounts": affected_mounts,
        "syncs": affected_syncs,
        "restic": affected_restic,
        "backups": affected_backups,
    }


# --- STALE & DUPLICATE MOUNT SCANNER, CLEANER & ROOT-CAUSE DIAGNOSTICS ---
def _decode_proc_mount_path(raw_path: str) -> str:
    return (
        raw_path.replace("\\040", " ")
        .replace("\\011", "\t")
        .replace("\\012", "\n")
        .replace("\\134", "\\")
    )


def get_fuse_rclone_mounts() -> list[dict]:
    entries: list[dict] = []
    proc_mounts = Path("/proc/mounts")
    if not proc_mounts.exists():
        return entries

    try:
        lines = proc_mounts.read_text(errors="replace").splitlines()
    except Exception:
        return entries

    for line in lines:
        parts = line.split()
        if len(parts) < 3:
            continue
        source, target_raw, fstype = parts[0], parts[1], parts[2]
        if "rclone" in fstype or "rclone" in source:
            target = _decode_proc_mount_path(target_raw)
            entries.append({
                "source": source,
                "mount_point": target,
                "fstype": fstype,
            })
    return entries


def check_mount_point_health(mount_point: str) -> tuple[str, str]:
    try:
        os.stat(mount_point)
        return "healthy", "Accessible"
    except FileNotFoundError:
        return "missing", "Directory does not exist"
    except OSError as e:
        if e.errno in (errno.ENOTCONN, errno.EIO, errno.ESTALE):
            return "stale", f"Stale FUSE endpoint ({os.strerror(e.errno)})"
        return "stale", f"OS error ({os.strerror(e.errno)})"


def scan_stale_and_conflicting_mounts(state: dict) -> dict:
    active_fuse = get_fuse_rclone_mounts()
    fuse_by_target: dict[str, list[dict]] = {}
    for item in active_fuse:
        norm = item["mount_point"].rstrip("/") or "/"
        fuse_by_target.setdefault(norm, []).append(item)

    issues: list[dict] = []
    seen_targets: set[str] = set()

    for m in state.get("mounts", []):
        mp = m["mount_point"].rstrip("/") or "/"
        seen_targets.add(mp)
        svc = m.get("unit_name") or f"rclone-mount-{m['name']}.service"
        scope = m.get("scope", "user")
        health, detail = check_mount_point_health(mp)
        mounted_entries = fuse_by_target.get(mp, [])

        if scope == "user":
            ok, unit_state = run_systemctl_user("is-active", svc)
        else:
            unit_state = run_systemctl_system_status(svc)
            ok = unit_state == "active"

        if health == "stale":
            issues.append({
                "mount_point": mp,
                "service": svc,
                "scope": scope,
                "category": "Stale FUSE Endpoint",
                "detail": detail,
                "restart_user_unit": scope == "user",
            })
        elif len(mounted_entries) > 1:
            issues.append({
                "mount_point": mp,
                "service": svc,
                "scope": scope,
                "category": "Duplicate Stacked Mount",
                "detail": f"{len(mounted_entries)} stacked rclone mounts on same path",
                "restart_user_unit": scope == "user",
            })
        elif len(mounted_entries) == 1 and not ok:
            issues.append({
                "mount_point": mp,
                "service": svc,
                "scope": scope,
                "category": "Blocking Mount (Service Failed)",
                "detail": f"Already mounted ({mounted_entries[0]['source']}) while {svc} is '{unit_state}'",
                "restart_user_unit": scope == "user",
            })

    for mp, entries in fuse_by_target.items():
        if mp in seen_targets:
            continue
        health, detail = check_mount_point_health(mp)
        if health == "stale" or len(entries) > 1:
            issues.append({
                "mount_point": mp,
                "service": "(unmanaged mount)",
                "scope": "external",
                "category": "Stale Unmanaged FUSE Mount",
                "detail": detail if health == "stale" else f"{len(entries)} stacked mounts",
                "restart_user_unit": False,
            })

    conflicting_system_units: list[str] = []
    if SYSTEMD_SYSTEM_DIR.exists():
        for unit_file in sorted(SYSTEMD_SYSTEM_DIR.glob("*.service")):
            try:
                content = unit_file.read_text(errors="replace")
            except Exception:
                continue
            if "rclone" in content and "mount" in content:
                status = run_systemctl_system_status(unit_file.name)
                if status in ("active", "activating", "restarting"):
                    conflicting_system_units.append(unit_file.name)

    return {
        "active_fuse": active_fuse,
        "issues": issues,
        "conflicting_system_units": conflicting_system_units,
    }


def unmount_path_lazy(mount_point: str) -> tuple[bool, str]:
    fusermount_bin = shutil.which("fusermount3") or shutil.which("fusermount")
    cmds: list[list[str]] = []
    if fusermount_bin:
        cmds.append([fusermount_bin, "-uz", mount_point])
    if shutil.which("umount"):
        cmds.append(["umount", "-l", mount_point])

    last_err = "No unmount binary found"
    for cmd in cmds:
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode == 0:
            return True, f"Unmounted {mount_point} via {' '.join(cmd)}"
        last_err = (res.stderr or res.stdout).strip()
    return False, f"Failed to unmount {mount_point}: {last_err}"


def diagnose_mount_crash_history(state: dict) -> dict:
    causes: list[dict] = []
    evidence_lines: list[str] = []

    sys_units = []
    if SYSTEMD_SYSTEM_DIR.exists():
        for uf in sorted(SYSTEMD_SYSTEM_DIR.glob("*.service")):
            try:
                txt = uf.read_text(errors="replace")
                if "rclone" in txt and "mount" in txt:
                    st = run_systemctl_system_status(uf.name)
                    sys_units.append((uf.name, st))
            except Exception:
                continue

    active_sys = [u for u, st in sys_units if st in ("active", "activating", "restarting")]
    if active_sys:
        causes.append({
            "title": "Duplicate System-Level vs. User-Level Mount Units",
            "detail": f"Active system units ({', '.join(active_sys)}) already mounted the folders, causing user units to fail with 'directory already mounted'.",
            "prevention": "Disable the system-level units so only your user-level systemd units manage those paths.",
        })

    unit_args = []
    for m in state.get("mounts", []):
        svc = m.get("unit_name") or f"rclone-mount-{m['name']}.service"
        unit_args.extend(["-u", svc])

    journal_text = ""
    if unit_args:
        try:
            res = subprocess.run(
                ["journalctl", "--user", *unit_args, "-n", "250", "--no-pager", "-o", "short-iso"],
                capture_output=True,
                text=True,
            )
            journal_text = res.stdout
        except Exception:
            pass

    if "directory already mounted" in journal_text:
        causes.append({
            "title": "Orphaned Kernel Mount Entry Left After Restart/Crash",
            "detail": "Logs show 'Fatal error: directory already mounted'. When rclone exited while files were open or before ExecStartPre lazy-unmount existed, the kernel kept the mount point occupied.",
            "prevention": "Regenerate unit files via 'Edit & Optimize Selected' so ExecStartPre=-fusermount3 -uz clears dead endpoints automatically.",
        })

    if "Resource busy" in journal_text or "Transport endpoint is not connected" in journal_text:
        causes.append({
            "title": "Open File Handles During Service Stop ('Resource busy')",
            "detail": "A process (terminal shell, sync script, or app) held an open file handle inside the mount when rclone stopped, leaving a disconnected FUSE socket.",
            "prevention": "ExecStop=fusermount3 -uz detaches busy mounts lazily without hanging or poisoning the mount path.",
        })

    if any(k in journal_text for k in ("SIGKILL", "status=9/KILL", "out-of-memory", "oom-kill")):
        causes.append({
            "title": "Process Killed by SIGKILL / Linux OOM Killer",
            "detail": "rclone was abruptly terminated with SIGKILL (bypassing cleanup), often caused by high --buffer-size or --vfs-read-ahead during parallel scans.",
            "prevention": "Keep --buffer-size at 64M and ensure swap/RAM headroom is available.",
        })

    if any(k in journal_text for k in ("connection reset", "i/o timeout", "TLS handshake timeout", "502 Bad Gateway", "504 Gateway")):
        causes.append({
            "title": "Upstream Remote / Network Connection Dropouts",
            "detail": "Logs show network or HTTP gateway timeouts communicating with your remote server.",
            "prevention": "Restart=on-failure with ExecStartPre lazy-unmount automatically recovers from transient network drops.",
        })

    for line in journal_text.splitlines():
        if any(k in line for k in ("Fatal error", "ERROR", "Failed", "SIGKILL", "oom", "Resource busy", "Transport endpoint")):
            evidence_lines.append(line)

    try:
        dmesg_res = subprocess.run(["dmesg", "-T"], capture_output=True, text=True)
        if dmesg_res.returncode == 0:
            for line in dmesg_res.stdout.splitlines():
                if any(k in line.lower() for k in ("rclone", "oom-killer", "out of memory")):
                    evidence_lines.append(f"[dmesg] {line}")
    except Exception:
        pass

    return {
        "causes": causes,
        "evidence": evidence_lines[-12:],
    }


# --- ACTIVE SYNC JOB RC TELEMETRY & SAFE TERMINATION ---
def _format_elapsed(seconds: float) -> str:
    total = max(0, int(seconds))
    hrs, rem = divmod(total, 3600)
    mins, secs = divmod(rem, 60)
    if hrs > 0:
        return f"{hrs}h {mins:02d}m {secs:02d}s"
    return f"{mins}m {secs:02d}s"


def _format_bytes(num_bytes: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(num_bytes) < 1024.0:
            return f"{num_bytes:.2f}{unit}"
        num_bytes /= 1024.0
    return f"{num_bytes:.2f}PB"


def _query_rclone_rc_stats(rc_addr: str) -> dict | None:
    if not rc_addr:
        return None
    url = f"http://{rc_addr}/core/stats"
    req = urllib.request.Request(url, data=b"{}", headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=0.35) as resp:
            if resp.status == 200:
                return json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception:
        return None
    return None


def get_active_sync_jobs() -> list[dict]:
    jobs: list[dict] = []
    proc_root = Path("/proc")
    if not proc_root.exists():
        return jobs

    try:
        boot_stat = Path("/proc/stat").read_text()
        btime_match = re.search(r"^btime\s+(\d+)", boot_stat, re.MULTILINE)
        boot_time = float(btime_match.group(1)) if btime_match else time.time()
        clk_tck = os.sysconf(os.sysconf_names["SC_CLK_TCK"])
    except Exception:
        boot_time = time.time()
        clk_tck = 100

    for entry in proc_root.iterdir():
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        try:
            cmdline_bytes = (entry / "cmdline").read_bytes()
            if not cmdline_bytes:
                continue
            args = [a.decode("utf-8", errors="replace") for a in cmdline_bytes.split(b"\x00") if a]
        except Exception:
            continue

        if len(args) < 4:
            continue
        exe_name = Path(args[0]).name
        if exe_name != "rclone":
            continue

        subcmd = next((tok for tok in args[1:3] if tok in ("sync", "bisync", "copy")), None)
        if not subcmd:
            continue

        try:
            sync_idx = args.index(subcmd)
        except ValueError:
            continue

        positionals: list[str] = []
        temp_log_file = ""
        rc_addr = ""
        skip_next_for = ""
        value_flags = {
            "--transfers", "--checkers", "--timeout", "--contimeout",
            "--retries", "--low-level-retries", "--exclude", "--include",
            "--filter", "--log-file", "--log-level", "--config",
            "--bwlimit", "--tpslimit", "--backup-dir", "--max-delete",
            "--rc-addr", "--rc-user", "--rc-pass", "--conflict-resolve",
            "--conflict-loser", "--workdir",
        }
        for tok in args[sync_idx + 1:]:
            if skip_next_for:
                if skip_next_for == "--log-file":
                    temp_log_file = tok
                elif skip_next_for == "--rc-addr":
                    rc_addr = tok
                skip_next_for = ""
                continue
            if tok.startswith("--log-file="):
                temp_log_file = tok.split("=", 1)[1]
                continue
            if tok.startswith("--rc-addr="):
                rc_addr = tok.split("=", 1)[1]
                continue
            if tok in ("--log-file", "--rc-addr"):
                skip_next_for = tok
                continue
            if tok.startswith("-"):
                if "=" not in tok and tok in value_flags:
                    skip_next_for = tok
                continue
            positionals.append(tok)

        if len(positionals) < 2:
            continue

        source, dest = positionals[0], positionals[1]

        elapsed_str = "-"
        try:
            stat_text = (entry / "stat").read_text()
            after_comm = stat_text.rsplit(")", 1)[1].split()
            starttime_ticks = float(after_comm[19])
            start_epoch = boot_time + (starttime_ticks / clk_tck)
            elapsed_str = _format_elapsed(time.time() - start_epoch)
        except Exception:
            pass

        progress_str = "Scanning..."
        speed_str = "-"
        eta_str = "-"
        latest_activity = f"[{subcmd}] Checking files..."

        rc_stats = _query_rclone_rc_stats(rc_addr)
        if rc_stats:
            done_bytes = float(rc_stats.get("bytes") or 0)
            total_bytes = float(rc_stats.get("totalBytes") or 0)
            speed_bps = float(rc_stats.get("speed") or 0)
            eta_sec = rc_stats.get("eta")
            transfers_done = int(rc_stats.get("transfers") or 0)
            total_transfers = int(rc_stats.get("totalTransfers") or 0)

            if total_bytes > 0:
                pct = min(100.0, (done_bytes / total_bytes) * 100.0)
                progress_str = f"{pct:5.1f}% ({_format_bytes(done_bytes)}/{_format_bytes(total_bytes)})"
            elif total_transfers > 0:
                pct = min(100.0, (transfers_done / total_transfers) * 100.0)
                progress_str = f"{pct:5.1f}% ({transfers_done}/{total_transfers} files)"
            else:
                progress_str = f"0.0% ({_format_bytes(done_bytes)})"

            if speed_bps > 0:
                speed_str = f"{speed_bps / (1024 * 1024):.2f} MB/s"
            else:
                speed_str = "0.00 MB/s"

            if isinstance(eta_sec, (int, float)) and eta_sec >= 0:
                eta_str = _format_elapsed(float(eta_sec))
            else:
                eta_str = "Calculating..."

            active_transfers = rc_stats.get("transferring") or []
            if active_transfers:
                first = active_transfers[0]
                fname = Path(first.get("name", "")).name
                fpct = first.get("percentage", 0)
                extra = f" (+{len(active_transfers) - 1} more)" if len(active_transfers) > 1 else ""
                latest_activity = f"[{subcmd} {fpct}%] {fname}{extra}"
            elif int(rc_stats.get("checks") or 0) > 0:
                latest_activity = f"[{subcmd}] Checked {rc_stats.get('checks')} / {rc_stats.get('totalChecks', '?')} files"
        elif temp_log_file and Path(temp_log_file).exists():
            try:
                lines = Path(temp_log_file).read_text(errors="replace").splitlines()
                for line in reversed(lines[-15:]):
                    clean = line.strip()
                    if clean:
                        latest_activity = f"[{subcmd}] {clean[-52:]}"
                        break
            except Exception:
                pass

        pair_hash = hashlib.md5(f"{source}|{dest}".encode("utf-8")).hexdigest()
        lock_file = LOCK_DIR / f"sync_{pair_hash}.lock"

        jobs.append({
            "pid": pid,
            "subcmd": subcmd,
            "source": source,
            "dest": dest,
            "elapsed": elapsed_str,
            "progress": progress_str,
            "speed": speed_str,
            "eta": eta_str,
            "activity": latest_activity,
            "rc_addr": rc_addr,
            "lock_file": str(lock_file) if lock_file.exists() else "",
            "temp_log": temp_log_file,
        })

    return jobs


async def safely_terminate_sync_job(job: dict, timeout: float = 10.0) -> tuple[bool, str]:
    pid = job["pid"]
    lock_path = Path(job["lock_file"]) if job.get("lock_file") else None

    def _pid_alive(target_pid: int) -> bool:
        try:
            os.kill(target_pid, 0)
            return True
        except ProcessLookupError:
            return False
        except PermissionError:
            return True

    if not _pid_alive(pid):
        if lock_path and lock_path.exists():
            lock_path.unlink(missing_ok=True)
        return True, f"PID {pid} had already finished."

    try:
        os.kill(pid, signal.SIGINT)
    except ProcessLookupError:
        return True, f"PID {pid} exited cleanly."
    except PermissionError as e:
        return False, f"Permission denied signaling PID {pid}: {e}"

    deadline = time.monotonic() + (timeout * 0.6)
    while time.monotonic() < deadline:
        if not _pid_alive(pid):
            if lock_path and lock_path.exists():
                lock_path.unlink(missing_ok=True)
            return True, f"PID {pid} stopped gracefully via SIGINT (partial files cleaned)."
        await asyncio.sleep(0.25)

    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        if lock_path and lock_path.exists():
            lock_path.unlink(missing_ok=True)
        return True, f"PID {pid} stopped cleanly."

    deadline2 = time.monotonic() + (timeout * 0.4)
    while time.monotonic() < deadline2:
        if not _pid_alive(pid):
            if lock_path and lock_path.exists():
                lock_path.unlink(missing_ok=True)
            return True, f"PID {pid} terminated via SIGTERM."
        await asyncio.sleep(0.25)

    return False, f"PID {pid} is still shutting down (waiting on remote I/O)."


# --- SERVICE & SCRIPT PARSERS / AUDITORS ---
def _unfold_unit_lines(text: str) -> dict[str, list[str]]:
    unfolded = re.sub(r"\\\s*\n\s*", " ", text)
    directives: dict[str, list[str]] = {}
    for raw_line in unfolded.splitlines():
        line = raw_line.strip()
        if not line or line.startswith(("#", ";", "[")):
            continue
        if "=" in line:
            k, v = line.split("=", 1)
            directives.setdefault(k.strip(), []).append(v.strip())
    return directives


def _extract_flag_value(tokens: list[str], flag: str) -> str | None:
    for i, tok in enumerate(tokens):
        if tok == flag and i + 1 < len(tokens):
            return tokens[i + 1]
        if tok.startswith(flag + "="):
            return tok.split("=", 1)[1]
    return None


def parse_mount_unit_file(unit_path: Path, scope: str = "user") -> dict | None:
    try:
        raw = unit_path.read_text(errors="replace")
    except Exception:
        return None

    directives = _unfold_unit_lines(raw)
    exec_starts = directives.get("ExecStart", [])
    mount_cmd = next((cmd for cmd in exec_starts if "rclone" in cmd and "mount" in cmd), None)
    if not mount_cmd:
        return None

    try:
        tokens = shlex.split(mount_cmd)
    except ValueError:
        tokens = mount_cmd.split()

    try:
        mount_idx = tokens.index("mount")
    except ValueError:
        return None

    positionals: list[str] = []
    skip_next = False
    value_flags = {
        "--vfs-cache-mode", "--vfs-cache-max-size", "--vfs-read-ahead",
        "--vfs-cache-max-age", "--dir-cache-time", "--poll-interval",
        "--vfs-cache-poll-interval", "--buffer-size", "--transfers",
        "--checkers", "--multi-thread-streams", "--config", "--log-file",
        "--log-level", "--umask", "--uid", "--gid", "--attr-timeout",
        "--vfs-write-back", "--tpslimit", "--bwlimit",
        "--vfs-read-chunk-size", "--vfs-read-chunk-size-limit",
    }
    for tok in tokens[mount_idx + 1:]:
        if skip_next:
            skip_next = False
            continue
        if tok.startswith("-"):
            if "=" not in tok and tok in value_flags:
                skip_next = True
            continue
        positionals.append(tok)

    if len(positionals) < 2:
        return None

    remote, mount_point = positionals[0], positionals[1]
    unit_filename = unit_path.name
    slug = re.sub(r"^rclone-mount-", "", unit_filename)
    slug = re.sub(r"\.service$", "", slug)

    vfs_mode = _extract_flag_value(tokens, "--vfs-cache-mode") or "off"
    cache_size = _extract_flag_value(tokens, "--vfs-cache-max-size") or "10G"
    cache_age = _extract_flag_value(tokens, "--vfs-cache-max-age") or "48h"
    dir_cache = _extract_flag_value(tokens, "--dir-cache-time") or "60s"
    poll_interval = _extract_flag_value(tokens, "--poll-interval") or "30s"
    buffer_size = _extract_flag_value(tokens, "--buffer-size") or "64M"
    read_ahead = _extract_flag_value(tokens, "--vfs-read-ahead") or "128M"
    transfers = _extract_flag_value(tokens, "--transfers") or "8"
    read_chunk = _extract_flag_value(tokens, "--vfs-read-chunk-size") or ""
    read_chunk_limit = _extract_flag_value(tokens, "--vfs-read-chunk-size-limit") or ""
    attr_timeout = _extract_flag_value(tokens, "--attr-timeout") or ""
    has_fast_list = "--fast-list" in tokens
    unit_type = (directives.get("Type") or ["simple"])[-1]
    exec_stops = directives.get("ExecStop", [])
    exec_pres = directives.get("ExecStartPre", [])
    has_lazy_unmount = any("fusermount" in s and "-u" in s for s in exec_stops)
    has_pre_unmount = any("fusermount" in s and "-u" in s for s in exec_pres)
    has_mkdir_pre = any("mkdir" in s for s in exec_pres)
    restart_policy = (directives.get("Restart") or ["no"])[-1]

    return {
        "name": slug,
        "unit_name": unit_filename,
        "unit_path": str(unit_path),
        "scope": scope,
        "remote": remote,
        "mount_point": mount_point,
        "vfs_cache_mode": vfs_mode,
        "cache_size": cache_size,
        "cache_age": cache_age,
        "dir_cache_time": dir_cache,
        "poll_interval": poll_interval,
        "buffer_size": buffer_size,
        "read_ahead": read_ahead,
        "transfers": transfers,
        "read_chunk_size": read_chunk,
        "read_chunk_limit": read_chunk_limit,
        "attr_timeout": attr_timeout,
        "fast_list": has_fast_list,
        "unit_type": unit_type,
        "has_lazy_unmount": has_lazy_unmount,
        "has_pre_unmount": has_pre_unmount,
        "has_mkdir_pre": has_mkdir_pre,
        "restart_policy": restart_policy,
    }


def audit_mount_config(mount: dict) -> list[dict]:
    findings: list[dict] = []

    if mount.get("vfs_cache_mode", "off") != "full":
        findings.append({
            "severity": "HIGH",
            "issue": f"--vfs-cache-mode is '{mount.get('vfs_cache_mode', 'off')}' (breaks random writes/renames/app locks).",
            "fix": "Set --vfs-cache-mode full for full POSIX read/write compatibility.",
        })

    if mount.get("unit_type") != "notify":
        findings.append({
            "severity": "HIGH",
            "issue": f"Systemd Type={mount.get('unit_type', 'simple')} reports active before FUSE mount is ready.",
            "fix": "Set Type=notify so dependent services wait until rclone finishes mounting.",
        })

    if not mount.get("has_lazy_unmount"):
        findings.append({
            "severity": "HIGH",
            "issue": "Missing ExecStop lazy unmount (fusermount3 -uz); restarts can leave stale FUSE endpoints.",
            "fix": "Add ExecStop=fusermount3 -uz \"<mount_point>\".",
        })

    if not mount.get("has_pre_unmount"):
        findings.append({
            "severity": "MED",
            "issue": "Missing ExecStartPre=-fusermount3 -uz cleanup (can fail with 'directory already mounted' after crash).",
            "fix": "Add ExecStartPre=-fusermount3 -uz \"<mount_point>\" before mounting.",
        })

    if not mount.get("has_mkdir_pre"):
        findings.append({
            "severity": "MED",
            "issue": "Missing ExecStartPre=/bin/mkdir -p; service fails if mount directory is missing.",
            "fix": "Add ExecStartPre=/bin/mkdir -p \"<mount_point>\".",
        })

    if mount.get("restart_policy") in ("no", "", None):
        findings.append({
            "severity": "MED",
            "issue": "No Restart=on-failure policy configured.",
            "fix": "Add Restart=on-failure and RestartSec=5.",
        })

    if mount.get("fast_list"):
        findings.append({
            "severity": "LOW",
            "issue": "--fast-list is present on mount command (rclone ignores --fast-list on mounts and logs a NOTICE).",
            "fix": "Remove --fast-list from rclone mount service.",
        })

    if (not mount.get("buffer_size") or mount.get("buffer_size") in ("16M", "0")) \
            and mount.get("preset") != "small":  # the small-files preset uses 16M on purpose
        findings.append({
            "severity": "LOW",
            "issue": f"Default/small --buffer-size ({mount.get('buffer_size', '16M')}) limits streaming throughput.",
            "fix": "Increase --buffer-size to 64M and --vfs-read-ahead to 128M.",
        })

    if mount.get("scope") == "system":
        findings.append({
            "severity": "INFO",
            "issue": f"System-level unit ({mount.get('unit_path')}) requires root to overwrite directly.",
            "fix": "Saving here will create/manage a user-level unit.",
        })

    return findings


def _bash_undq(value: str) -> str:
    """Reverse _bash_dq (values written into the script are backslash-escaped)."""
    return re.sub(r"\\(.)", r"\1", value)


def parse_existing_sync_script(script_path: Path) -> dict | None:
    if not script_path.exists():
        return None
    try:
        text = script_path.read_text(errors="replace")
    except Exception:
        return None

    parsed: dict = {"syncs": []}

    wh = re.search(r'^DISCORD_WEBHOOK="((?:[^"\\]|\\.)*)"', text, re.MULTILINE)
    if wh:
        parsed["discord_webhook"] = _bash_undq(wh.group(1))

    for key, var in (
        ("settle_seconds", "SETTLE_SECONDS"),
        ("max_wait_seconds", "MAX_WAIT_SECONDS"),
        ("max_concurrent_jobs", "MAX_CONCURRENT_JOBS"),
        ("bisync_poll_seconds", "BISYNC_POLL_SECONDS"),
    ):
        m = re.search(rf"^{var}=(\d+)", text, re.MULTILINE)
        if m:
            parsed[key] = int(m.group(1))

    arr_match = re.search(r"SYNC_MAPPINGS=\((.*?)\)", text, re.DOTALL)
    if arr_match:
        block = arr_match.group(1)
        pending_label = ""
        for raw_line in block.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            if line.startswith("#"):
                pending_label = line.lstrip("#").strip()
                continue
            field = r'((?:[^"\\|]|\\.)+)'  # escape-aware (values are _bash_dq-escaped)
            m3 = re.match(rf'^"{field}\|{field}\|([^"]+)"$', line)
            if m3:
                mode_val = m3.group(3).strip().lower()
                if mode_val not in ("oneway", "bisync", "copy"):
                    mode_val = "oneway"
                parsed["syncs"].append({
                    "label": pending_label,
                    "source": _bash_undq(m3.group(1).strip()),
                    "dest": _bash_undq(m3.group(2).strip()),
                    "mode": mode_val,
                })
                pending_label = ""
                continue
            m2 = re.match(rf'^"{field}\|{field}"$', line)
            if m2:
                parsed["syncs"].append({
                    "label": pending_label,
                    "source": _bash_undq(m2.group(1).strip()),
                    "dest": _bash_undq(m2.group(2).strip()),
                    "mode": "oneway",
                })
                pending_label = ""

    return parsed


def scan_existing_services(state: dict) -> dict:
    found_mounts: list[dict] = []
    found_sync_units: list[dict] = []

    search_dirs = [(SYSTEMD_USER_DIR, "user"), (SYSTEMD_SYSTEM_DIR, "system")]
    for directory, scope in search_dirs:
        if not directory.exists():
            continue
        for unit_file in sorted(directory.glob("*.service")):
            try:
                content = unit_file.read_text(errors="replace")
            except Exception:
                continue

            if "rclone" in content and "mount" in content:
                parsed_mount = parse_mount_unit_file(unit_file, scope=scope)
                if parsed_mount:
                    found_mounts.append(parsed_mount)
            elif (
                "rclone-sync" in unit_file.name
                or "rclone-sync.sh" in content
                or ("rclone" in content and "sync" in content)
            ):
                directives = _unfold_unit_lines(content)
                exec_start = (directives.get("ExecStart") or [""])[-1]
                found_sync_units.append({
                    "unit_name": unit_file.name,
                    "unit_path": str(unit_file),
                    "scope": scope,
                    "exec_start": exec_start,
                    "kill_mode": (directives.get("KillMode") or ["mixed"])[-1],
                    "restart": (directives.get("Restart") or ["no"])[-1],
                    "has_lock_cleanup": any("rclone-sync-locks" in x for x in directives.get("ExecStartPre", [])),
                })

    existing_by_name = {m["name"]: m for m in state.get("mounts", [])}
    new_mounts_added = 0
    for fm in found_mounts:
        if fm["name"] in existing_by_name:
            existing_by_name[fm["name"]] = {**existing_by_name[fm["name"]], **fm}
        else:
            existing_by_name[fm["name"]] = fm
            new_mounts_added += 1

    state["mounts"] = list(existing_by_name.values())
    state["discovered_sync_units"] = found_sync_units

    candidate_scripts = [SYNC_SCRIPT_PATH]
    for su in found_sync_units:
        exe = su["exec_start"].split()[0] if su["exec_start"] else ""
        if exe.endswith(".sh") and Path(exe).exists():
            p = Path(exe)
            if p not in candidate_scripts:
                candidate_scripts.append(p)

    new_syncs_added = 0
    existing_pairs = {(s["source"], s["dest"]) for s in state.get("syncs", [])}
    for sp in candidate_scripts:
        parsed_script = parse_existing_sync_script(sp)
        if not parsed_script:
            continue
        if not state.get("discord_webhook") and parsed_script.get("discord_webhook"):
            state["discord_webhook"] = parsed_script["discord_webhook"]
        for k in ("settle_seconds", "max_wait_seconds", "max_concurrent_jobs", "bisync_poll_seconds"):
            if k in parsed_script and state.get(k) == DEFAULT_STATE[k]:
                state[k] = parsed_script[k]
        for pair in parsed_script.get("syncs", []):
            key = (pair["source"], pair["dest"])
            if key not in existing_pairs:
                state["syncs"].append(pair)
                existing_pairs.add(key)
                new_syncs_added += 1

    normalize_sync_jobs(state)
    save_state(state)
    return {
        "total_mounts": len(state["mounts"]),
        "new_mounts": new_mounts_added,
        "total_syncs": len(state["syncs"]),
        "new_syncs": new_syncs_added,
        "sync_units": found_sync_units,
    }


def audit_sync_setup(state: dict) -> list[dict]:
    findings: list[dict] = []
    jobs = state.get("syncs", [])
    ours = {sync_unit_name(j) for j in jobs}

    for su in state.get("discovered_sync_units", []):
        if su["unit_name"] in ours:
            continue
        if su["unit_name"] == "rclone-sync.service":
            findings.append({
                "severity": "MED",
                "issue": "The old combined rclone-sync.service is still installed.",
                "fix": "Apply fixes: it's replaced by one script (and service, if real-time) per sync job.",
            })
            continue
        if su.get("kill_mode") != "control-group":
            findings.append({
                "severity": "MED",
                "issue": f"{su['unit_name']} (not managed here): KillMode is '{su.get('kill_mode')}' "
                         "(rclone child processes can survive a stop/restart).",
                "fix": "Set KillMode=control-group and TimeoutStopSec=30 in that unit.",
            })

    for j in jobs:
        name = j.get("label") or j["id"]
        script = Path(j.get("script_path") or sync_script_path(state, j))
        if j.get("trigger") != "cron-root" and not script.exists():
            findings.append({"severity": "HIGH", "issue": f"{name}: its script {script} is missing.",
                             "fix": "Apply fixes to regenerate it."})
        trig = j.get("trigger")
        if trig == "realtime":
            _, active = run_systemctl_user("is-active", sync_unit_name(j))
            if active != "active":
                findings.append({"severity": "HIGH",
                                 "issue": f"{name}: real-time service {sync_unit_name(j)} is {active or 'not installed'}.",
                                 "fix": "Apply fixes to reinstall and start it (check Live Logs if it keeps failing)."})
        elif trig == "cron-user" and cron_entry_present(j["id"]) is False:
            findings.append({"severity": "HIGH", "issue": f"{name}: its entry in your crontab is missing.",
                             "fix": "Apply fixes to add it back."})
        for side, loc in [("Path 1", j["source"])] + [("Path 2", d) for d in sync_dests(j)]:
            if not is_rclone_remote(loc) and not Path(os.path.expanduser(loc), ".sync").is_file():
                findings.append({"severity": "HIGH",
                                 "issue": f"{name}: no .sync marker in {side} ({loc}), so the job is skipped.",
                                 "fix": "Create the missing .sync markers (remote sides are checked in the table)."})
        problem = sync_loop_problem(j["source"], sync_dests(j), state.get("mounts", []))
        if problem:
            findings.append({"severity": "HIGH", "issue": f"{name}: {problem}",
                             "fix": "Edit the job so neither side is inside a mount of the other side."})
    if any(j.get("trigger") in ("cron-user", "cron-root") for j in jobs) and shutil.which("crontab") \
            and not cron_daemon_running():
        findings.append({"severity": "HIGH", "issue": "Scheduled sync jobs exist, but no cron daemon is running.",
                         "fix": "Start it: sudo systemctl enable --now cron (Debian/Ubuntu) or crond (Fedora/Arch)."})

    if not state.get("discord_webhook"):
        findings.append({
            "severity": "LOW",
            "issue": "Discord webhook URL is empty (sync errors & missing-drive alerts won't notify you).",
            "fix": "Configure a Discord webhook URL in Global Sync Settings.",
        })

    if state.get("settle_seconds", 30) < 10:
        findings.append({
            "severity": "LOW",
            "issue": f"Settle delay is very short ({state.get('settle_seconds')}s), which can trigger redundant syncs during multi-file writes.",
            "fix": "Use 20–30s settle_seconds with a 300s max_wait cap.",
        })

    return findings


# --- RCLONE MOUNT PERFORMANCE PRESETS ---
# Read chunk size = how much rclone asks the remote for per request (it doubles up to the limit
# while a file is read sequentially). Big chunks suit streaming big files; small chunks stop rclone
# downloading far more than a small file needs. Read-ahead / buffer = how far ahead it reads.
MOUNT_TUNABLES: list[str] = [
    "vfs_cache_mode", "cache_size", "cache_age", "dir_cache_time", "poll_interval", "buffer_size",
    "read_ahead", "read_chunk_size", "read_chunk_limit", "transfers", "attr_timeout",
]
MOUNT_PRESETS: dict[str, dict] = {
    "media": {
        "label": "🎬 Large media library — movies & TV (multi-GB files, streaming)",
        "desc": "Big read-ahead and chunks for smooth playback and seeking, a large week-long cache so "
                "re-watched files come from disk, and a 12h folder cache (libraries change rarely; "
                "remotes that support change polling still show new files within a minute).",
        "cache_gb": 100,
        "values": {"vfs_cache_mode": "full", "cache_age": "168h", "dir_cache_time": "12h", "poll_interval": "1m",
                   "buffer_size": "64M", "read_ahead": "512M", "read_chunk_size": "64M",
                   "read_chunk_limit": "2G", "transfers": "4", "attr_timeout": "10s"},
    },
    "music": {
        "label": "🎵 Music & photo library (1–50 MB files)",
        "desc": "Medium chunks and read-ahead: a whole song or photo arrives in one or two requests "
                "without over-fetching. 3-day cache, 1h folder cache.",
        "cache_gb": 30,
        "values": {"vfs_cache_mode": "full", "cache_age": "72h", "dir_cache_time": "1h", "poll_interval": "1m",
                   "buffer_size": "32M", "read_ahead": "128M", "read_chunk_size": "32M",
                   "read_chunk_limit": "512M", "transfers": "8", "attr_timeout": "5s"},
    },
    "general": {
        "label": "📄 Documents & general use (mixed sizes, read & write)",
        "desc": "Balanced defaults for everyday files that you also edit: changes made elsewhere show "
                "up within minutes, uploads go 8 at a time.",
        "cache_gb": 10,
        "values": {"vfs_cache_mode": "full", "cache_age": "48h", "dir_cache_time": "5m", "poll_interval": "30s",
                   "buffer_size": "32M", "read_ahead": "64M", "read_chunk_size": "16M",
                   "read_chunk_limit": "256M", "transfers": "8", "attr_timeout": "1s"},
    },
    "small": {
        "label": "🗂️ Many small files (code, notes, configs, thumbnails)",
        "desc": "Small chunks and little read-ahead so opening a tiny file doesn't download megabytes, "
                "16 parallel uploads for lots of small writes, and short folder caching so "
                "changes from other devices appear quickly.",
        "cache_gb": 5,
        "values": {"vfs_cache_mode": "full", "cache_age": "24h", "dir_cache_time": "1m", "poll_interval": "15s",
                   "buffer_size": "16M", "read_ahead": "16M", "read_chunk_size": "4M",
                   "read_chunk_limit": "64M", "transfers": "16", "attr_timeout": "1s"},
    },
}
MOUNT_CUSTOM = "custom"
RCLONE_MOUNT_FLAG_DEFAULTS = {"read_chunk_size": "128M", "read_chunk_limit": "off", "attr_timeout": "1s"}
VFS_CACHE_MODES = [
    ("full — reads & writes cached; works with every app (recommended)", "full"),
    ("writes — only writes cached; reads stream straight from the remote", "writes"),
    ("minimal — only files opened read/write are cached", "minimal"),
    ("off — no cache; many apps can't write files", "off"),
]


def rclone_cache_dir() -> Path:
    return Path(os.environ.get("XDG_CACHE_HOME") or HOME / ".cache") / "rclone"


def suggest_cache_size(preset_gb: int) -> str:
    """The preset's cache size, capped at a quarter of the free space where rclone keeps its cache."""
    probe = rclone_cache_dir()
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    try:
        free_gb = shutil.disk_usage(probe).free / 1024 ** 3
    except OSError:
        return f"{preset_gb}G"
    return f"{max(1, min(preset_gb, int(free_gb * 0.25)))}G"


def detect_mount_preset(m: dict) -> str:
    for pid, p in MOUNT_PRESETS.items():
        if all(str(m.get(k, "")) == v for k, v in p["values"].items()):
            return pid
    return MOUNT_CUSTOM


def split_remote_spec(spec: str) -> tuple[str, str]:
    """'gdrive:Movies/4K' -> ('gdrive:', 'Movies/4K')."""
    if ":" not in spec:
        return "", spec
    name, _, sub = spec.partition(":")
    return name + ":", sub.strip("/")


def safe_unit_slug(text: str, fallback: str = "mount") -> str:
    """Letters, digits, - and _ only: a ':' from a remote name ("thor:") must never reach a unit name."""
    return re.sub(r"[^A-Za-z0-9_-]+", "-", text or "").strip("-_") or fallback


def default_mount_name(remote_spec: str) -> str:
    name, sub = split_remote_spec(remote_spec)
    return safe_unit_slug("-".join(x for x in (name.rstrip(":"), sub.replace("/", "-")) if x), "mount")


def fix_mount_unit_names(state: dict) -> list[str]:
    """Rename mounts saved with unsafe names (rclone-mount-thor:.service) to safe, unique ones."""
    notes: list[str] = []
    mounts = state.get("mounts", [])
    taken = {m["name"] for m in mounts}
    for m in mounts:
        if m.get("scope", "user") != "user":
            continue
        unit = m.get("unit_name") or f"rclone-mount-{m['name']}.service"
        if not unit.startswith("rclone-mount-"):
            continue  # a unit someone else named; leave it
        if re.fullmatch(r"[A-Za-z0-9_-]+", m["name"]) and unit == f"rclone-mount-{m['name']}.service":
            continue
        taken.discard(m["name"])
        new = unique_slug(safe_unit_slug(m["name"]) if m["name"].strip(":") else default_mount_name(m["remote"]),
                          taken)
        _, enabled = run_systemctl_user("is-enabled", unit)
        _, active = run_systemctl_user("is-active", unit)
        run_systemctl_user("disable", "--now", unit)
        old_path = Path(m.get("unit_path") or SYSTEMD_USER_DIR / unit)
        if old_path.exists() and old_path.parent == SYSTEMD_USER_DIR:
            old_path.unlink()
        m["name"] = new
        taken.add(new)
        p = generate_mount_service(m)
        m["unit_name"], m["unit_path"] = p.name, str(p)
        run_systemctl_user("daemon-reload")
        if enabled.strip() == "enabled" or active.strip() == "active":
            run_systemctl_user("enable", "--now", p.name)
        run_systemctl_user("reset-failed", unit)
        notes.append(f"{unit} → {p.name}")
    if notes:
        save_state(state)
    return notes


# --- FILE GENERATORS (MOUNT, SYNC & RESTIC BACKUP) ---
def generate_mount_service(mount: dict) -> Path:
    SYSTEMD_USER_DIR.mkdir(parents=True, exist_ok=True)
    mount["name"] = safe_unit_slug(mount["name"])  # e.g. "thor:" made "rclone-mount-thor:.service"
    service_name = f"rclone-mount-{mount['name']}.service"
    service_path = SYSTEMD_USER_DIR / service_name

    fusermount_bin = shutil.which("fusermount3") or shutil.which("fusermount") or "/bin/fusermount"
    rclone_bin = shutil.which("rclone") or "/usr/bin/rclone"

    vfs_mode = mount.get("vfs_cache_mode", "full")
    cache_size = mount.get("cache_size", "10G")
    cache_age = mount.get("cache_age", "48h")
    dir_cache = mount.get("dir_cache_time", "60s")
    poll_interval = mount.get("poll_interval", "30s")
    buffer_size = mount.get("buffer_size", "64M")
    read_ahead = mount.get("read_ahead", "128M")
    transfers = mount.get("transfers", "8")
    # Older entries don't have these; leave the flag out so rclone keeps its own default.
    extra_flags = "".join(
        f" \\\n  {flag} {mount[key]}"
        for key, flag in (("read_chunk_size", "--vfs-read-chunk-size"),
                          ("read_chunk_limit", "--vfs-read-chunk-size-limit"),
                          ("attr_timeout", "--attr-timeout"))
        if str(mount.get(key) or "").strip()
    )

    content = f"""[Unit]
Description=Rclone Mount ({mount['name']})
After=network-online.target
Wants=network-online.target

[Service]
Type=notify
Environment=RCLONE_CONFIG={rclone_config_path()}
ExecStartPre=-{fusermount_bin} -uz "{mount['mount_point']}"
ExecStartPre=/bin/mkdir -p "{mount['mount_point']}"
ExecStart={rclone_bin} mount "{mount['remote']}" "{mount['mount_point']}" \\
  --vfs-cache-mode {vfs_mode} \\
  --vfs-cache-max-size {cache_size} \\
  --vfs-read-ahead {read_ahead} \\
  --vfs-cache-max-age {cache_age} \\
  --dir-cache-time {dir_cache} \\
  --poll-interval {poll_interval} \\
  --vfs-cache-poll-interval 5m \\
  --buffer-size {buffer_size} \\
  --multi-thread-streams 8 \\
  --transfers {transfers}{extra_flags}
ExecStop={fusermount_bin} -uz "{mount['mount_point']}"
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target
"""
    service_path.write_text(content)
    return service_path


def _bash_dq(value: str) -> str:
    """Escape a value for use inside a bash double-quoted string."""
    return (
        str(value).replace("\\", "\\\\").replace('"', '\\"').replace("$", "\\$").replace("`", "\\`")
    )


# =========================================================================================
# --- SYNC JOBS: one script per job, run manually, in real time (systemd) or from cron ---
# =========================================================================================
SYNC_LOCK_DIR = HOME / ".cache" / "backupmanager" / "sync-locks"
SYNC_STATUS_DIR = HOME / ".cache" / "backupmanager" / "sync-status"
SYNC_TRIGGERS: list[tuple[str, str]] = [
    ("manual", "▶️ Manual — only when you press Sync Now"),
    ("realtime", "⚡ Automatic — watch for changes (choose Path 1, Path 2 or both below; systemd user service)"),
    ("cron-user", "🕒 Automatic, scheduled — your user crontab"),
    ("cron-root", "🕒 Automatic, scheduled — root's crontab (runs as root)"),
]
SYNC_TRIGGER_SHORT = {"manual": "▶️ Manual", "realtime": "⚡ Real-time", "cron-user": "🕒 Cron (user)",
                      "cron-root": "🕒 Cron (root)"}
SYNC_SCHEDULES: list[tuple[str, str]] = [
    ("Every 15 minutes", "*/15 * * * *"),
    ("Every 30 minutes", "*/30 * * * *"),
    ("Every hour", "0 * * * *"),
    ("Every 6 hours", "0 */6 * * *"),
    ("Every day at 02:00", "0 2 * * *"),
    ("Every Sunday at 03:00", "0 3 * * 0"),
]
SYNC_MODES: list[tuple[str, str]] = [
    ("→ One-Way Sync (rclone sync: Path 2 becomes an exact copy of Path 1)", "oneway"),
    ("↔ Two-Way Sync (rclone bisync: changes on either side go to the other)", "bisync"),
    ("⇢ Copy (rclone copy: Path 1 → Path 2, never deletes at Path 2)", "copy"),
]
CRON_MARK = "# backupmanager-sync:"
SYNC_SCRIPT_TEMPLATE = r'''#!/usr/bin/env bash
# Auto-generated by backupmanager: sync job "@@JOB_ID@@". Change the job in backupmanager, not here
# (your edits would be overwritten the next time the job is saved).
#
#   this-script            run once (manual run / cron)
#   this-script --resync   two-way jobs: rebuild the bisync baseline
#   this-script --watch    real-time: watch Path 1 with inotifywait (used by the systemd service)
#   this-script --check    show whether the .sync safety marker exists on every side

JOB_ID="@@JOB_ID@@"
SOURCE="@@SOURCE@@"
DESTS=(@@DESTS@@)
SYNC_MODE="@@MODE@@"
WATCH_SIDES="@@WATCH@@"   # real-time: path1, path2 or both
BISYNC_EXTRA=(@@BISYNC_EXTRA@@)   # e.g. checksum comparison for remotes without modification times
DISCORD_WEBHOOK="@@WEBHOOK@@"
LOG_DIR="@@LOG_DIR@@"
LOCK_DIR="@@LOCK_DIR@@"
BISYNC_STATE_DIR="@@BISYNC_DIR@@"
SETTLE_SECONDS=@@SETTLE@@
MAX_WAIT_SECONDS=@@MAXWAIT@@
BISYNC_POLL_SECONDS=@@POLL@@
MAX_CONCURRENT_JOBS=@@JOBS@@
STATUS_FILE="@@STATUS_DIR@@/$JOB_ID.last"   # read by backupmanager's "Last Run" column
OWNER="@@OWNER@@"   # files this script creates while running as root are handed back to this user
export RCLONE_CONFIG="@@RCLONE_CONFIG@@"
export PATH="@@PATH@@:/usr/local/bin:/usr/bin:/bin:$PATH"

umask 022
mkdir -p "$LOG_DIR" "$LOCK_DIR" "$BISYNC_STATE_DIR"

give_back() {
    [[ $EUID -eq 0 ]] && chown "$OWNER" "$@" 2>/dev/null
    return 0
}
give_back "$LOG_DIR" "$LOCK_DIR" "$BISYNC_STATE_DIR"

# One line "epoch|state|files changed|detail" (state: running, ok, error, skipped, busy).
set_status() {
    mkdir -p "${STATUS_FILE%/*}"
    give_back "${STATUS_FILE%/*}"
    echo "$(date +%s)|$1|$2|$3" > "$STATUS_FILE.tmp.$$" && mv -f "$STATUS_FILE.tmp.$$" "$STATUS_FILE"
    give_back "$STATUS_FILE"
}

# Lock files are shared by user and root runs of the same job, so make them openable by both.
lock_file() {
    [[ -e "$1" ]] || { : >> "$1"; chmod 666 "$1" 2>/dev/null; }
}

say() { [[ -t 1 ]] && echo "$1"; return 0; }

log_msg() {
    local F="$LOG_DIR/sync-$(date +%Y-%m-%d).log"
    lock_file "$LOCK_DIR/main_log.lock"
    (
        flock -x 201
        echo "$(date): [$JOB_ID] $1" >> "$F"
    ) 201>>"$LOCK_DIR/main_log.lock"
    give_back "$F"
    say "$1"
}

append_log_file() {
    local F="$LOG_DIR/sync-$(date +%Y-%m-%d).log"
    lock_file "$LOCK_DIR/main_log.lock"
    (
        flock -x 201
        cat "$1" >> "$F"
    ) 201>>"$LOCK_DIR/main_log.lock"
    give_back "$F"
}

json_escape() {
    if command -v python3 >/dev/null 2>&1; then
        printf '%s' "$1" | python3 -c 'import json,sys; print(json.dumps(sys.stdin.read())[1:-1])'
    else
        printf '%s' "$1" | sed 's/\\/\\\\/g; s/"/\\"/g' | awk '{printf "%s\\n", $0}' | sed 's/\\n$//'
    fi
}

post_to_discord() {
    [[ -z "$DISCORD_WEBHOOK" ]] && return
    local RESP_FILE HTTP_STATUS
    RESP_FILE=$(mktemp)
    HTTP_STATUS=$(curl -s -o "$RESP_FILE" -w "%{http_code}" -H "Content-Type: application/json" -X POST -d "$1" "$DISCORD_WEBHOOK")
    if [[ "$HTTP_STATUS" != "204" && "$HTTP_STATUS" != "200" ]]; then
        log_msg "Discord webhook failed (HTTP $HTTP_STATUS): $(cat "$RESP_FILE")"
    fi
    rm -f "$RESP_FILE"
}

send_discord_error() {
    local SRC="$1" DST="$2" MODE="$3" CODE="$4" RUN_LOG="$5"
    local LAST_ERR HOST PAYLOAD
    LAST_ERR=$(grep -E "ERROR|Failed" "$RUN_LOG" | tail -n 1)
    [[ -z "$LAST_ERR" ]] && LAST_ERR="Check log file for details."
    LAST_ERR=$(json_escape "$LAST_ERR")
    HOST=$(hostname)
    PAYLOAD=$(cat <<EOF
{
  "username": "Rclone Sync Bot",
  "embeds": [{
    "title": "⚠️ Rclone Sync Failed ($MODE, job $JOB_ID) on $HOST",
    "color": 15158332,
    "fields": [
      { "name": "Path 1", "value": "\`$SRC\`", "inline": false },
      { "name": "Path 2", "value": "\`$DST\`", "inline": false },
      { "name": "Exit Code", "value": "\`$CODE\`", "inline": true },
      { "name": "Last Error", "value": "\`\`\`$LAST_ERR\`\`\`", "inline": false }
    ],
    "timestamp": "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  }]
}
EOF
)
    post_to_discord "$PAYLOAD"
}

send_discord_missing_marker() {
    local WHERE="$1" SIDE="$2"
    # At most one alert per location per hour, even across restarts.
    local STAMP="$BISYNC_STATE_DIR/alerted_$(printf '%s' "$WHERE" | md5sum | awk '{print $1}')"
    if [[ -f "$STAMP" ]] && (( $(date +%s) - $(stat -c %Y "$STAMP") < 3600 )); then
        return
    fi
    touch "$STAMP"
    give_back "$STAMP"
    local HOST PAYLOAD
    HOST=$(hostname)
    PAYLOAD=$(cat <<EOF
{
  "username": "Rclone Sync Bot",
  "embeds": [{
    "title": "🛑 Sync Skipped: Missing .sync File on $HOST",
    "color": 15105570,
    "description": "The \`.sync\` safety marker wasn't found in $SIDE, so job $JOB_ID didn't run (protects against syncing an unmounted drive or wrong folder).",
    "fields": [
      { "name": "Missing in", "value": "\`$WHERE\`", "inline": false }
    ],
    "timestamp": "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  }]
}
EOF
)
    post_to_discord "$PAYLOAD"
}

send_discord_success() {
    local SRC="$1" DST="$2" MODE="$3" RUN_LOG="$4"
    local ITEMS TOTAL LIST SAFE HOST PAYLOAD
    ITEMS=$(grep -E "INFO[[:space:]]+: .*: (Copied|Deleted|Moved|Updated)" "$RUN_LOG" | sed -E 's/^.*INFO[[:space:]]+: (.*): (Copied|Deleted|Moved|Updated).*$/• [\2] \1/')
    [[ -z "$ITEMS" || -z "$DISCORD_WEBHOOK" ]] && return
    TOTAL=$(printf '%s\n' "$ITEMS" | wc -l | tr -d ' ')
    LIST=$(printf '%s\n' "$ITEMS" | head -n 15)
    if [ "$TOTAL" -gt 15 ]; then
        LIST="${LIST}"$'\n'"...and $((TOTAL - 15)) more file(s)."
    fi
    SAFE=$(json_escape "$LIST")
    HOST=$(hostname)
    PAYLOAD=$(cat <<EOF
{
  "username": "Rclone Sync Bot",
  "embeds": [{
    "title": "✅ Rclone Sync Completed ($MODE, job $JOB_ID) on $HOST",
    "color": 3066993,
    "fields": [
      { "name": "Path 1", "value": "\`$SRC\`", "inline": false },
      { "name": "Path 2", "value": "\`$DST\`", "inline": false },
      { "name": "Transferred Files ($TOTAL)", "value": "\`\`\`$SAFE\`\`\`", "inline": false }
    ],
    "timestamp": "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  }]
}
EOF
)
    post_to_discord "$PAYLOAD"
}

is_remote() { [[ "$1" =~ ^[^/:]+: ]]; }

# The .sync marker must exist on BOTH sides before anything runs.
has_marker() {
    local P="${1%/}"
    if is_remote "$P"; then
        local OUT
        OUT=$(rclone lsf --files-only --max-depth 1 --include "/.sync" "$P" 2>/dev/null)
        give_back "$RCLONE_CONFIG"
        grep -qx '.sync' <<< "$OUT"
    else
        [[ -f "$P/.sync" ]]
    fi
}

# A global limit on rclone processes shared by every sync job (MAX_CONCURRENT_JOBS slots).
acquire_slot() {
    local i
    while true; do
        for (( i = 1; i <= MAX_CONCURRENT_JOBS; i++ )); do
            lock_file "$LOCK_DIR/slot.$i"
            exec {SLOT_FD}>>"$LOCK_DIR/slot.$i"
            if flock -n "$SLOT_FD"; then
                return 0
            fi
            exec {SLOT_FD}>&-
        done
        sleep 2
    done
}

sync_worker() {
    local DEST="$1" FORCE_RESYNC="${2:-0}"
    local PAIR_HASH PAIR_LOCK BISYNC_MARKER RC_PORT
    PAIR_HASH=$(printf '%s|%s' "$SOURCE" "$DEST" | md5sum | awk '{print $1}')
    PAIR_LOCK="$LOCK_DIR/pair_${PAIR_HASH}.lock"
    # Root keeps its own bisync listings (in /root/.cache), so it needs its own "initialised" flag.
    if [[ $EUID -eq 0 ]]; then
        BISYNC_MARKER="$BISYNC_STATE_DIR/bisync_${PAIR_HASH}.root.init"
    else
        BISYNC_MARKER="$BISYNC_STATE_DIR/bisync_${PAIR_HASH}.init"
    fi
    RC_PORT=$((40000 + (16#${PAIR_HASH:0:6} % 20000)))
    lock_file "$PAIR_LOCK"
    (
        flock -n 200 || {
            log_msg "SKIPPED $SOURCE -> $DEST (an earlier run of this sync is still going)"
            echo "Already running: an earlier run of $SOURCE -> $DEST is still going (see Active Running Sync Jobs)" >&2
            exit 4
        }
        acquire_slot
        local OPTS=(
            --transfers=4
            --checkers=16
            --timeout=1m
            --contimeout=30s
            --retries=3
            --low-level-retries=10
            --exclude "*.tmp"
            --exclude "*.part"
            --exclude "*~"
            --exclude ".sync"
            --rc
            --rc-addr="127.0.0.1:${RC_PORT}"
            --stats=1m
            --stats-one-line
            --log-level=INFO
        )
        local RUN_LOG EXIT_CODE=0
        RUN_LOG=$(mktemp)
        if [[ "$SYNC_MODE" == "bisync" ]]; then
            # --max-lock: rclone renews its lock while running, so a lock left by a run that was
            # killed part-way expires after 2 minutes instead of blocking this pair forever.
            local BOPTS=(--conflict-resolve newer --conflict-loser num --resilient --recover --max-lock 2m "${BISYNC_EXTRA[@]}")
            # A baseline (--resync) never deletes anything; "newer" keeps the newest copy of files
            # that differ instead of letting Path 1 always win.
            local RESYNC_OPTS=(--resync --resync-mode newer)
            if [[ "$FORCE_RESYNC" == "1" || ! -f "$BISYNC_MARKER" ]]; then
                log_msg "Two-way bisync (--resync baseline) $SOURCE <-> $DEST (RC: 127.0.0.1:${RC_PORT})"
                rclone bisync "$SOURCE" "$DEST" "${OPTS[@]}" "${BOPTS[@]}" "${RESYNC_OPTS[@]}" --log-file="$RUN_LOG"
                EXIT_CODE=$?
            else
                log_msg "Two-way bisync $SOURCE <-> $DEST (RC: 127.0.0.1:${RC_PORT})"
                rclone bisync "$SOURCE" "$DEST" "${OPTS[@]}" "${BOPTS[@]}" --log-file="$RUN_LOG"
                EXIT_CODE=$?
                if [ $EXIT_CODE -ne 0 ] && grep -qi "prior lock file found" "$RUN_LOG"; then
                    # We hold this pair's flock, so no run of this job can be using that lock; if no
                    # other rclone bisync of these paths is running either, it's left over from a run
                    # that was stopped part-way. Remove it and try again.
                    local LCK
                    LCK=$(grep -oiE "prior lock file found: [^ ]+\.lck" "$RUN_LOG" | tail -n 1 | sed -E 's/^prior lock file found: //I')
                    if [[ -n "$LCK" && -f "$LCK" ]] && ! pgrep -f "rclone bisync $SOURCE " >/dev/null 2>&1; then
                        log_msg "Removing stale bisync lock left by an interrupted run: $LCK"
                        rm -f "$LCK"
                        rclone bisync "$SOURCE" "$DEST" "${OPTS[@]}" "${BOPTS[@]}" --log-file="$RUN_LOG"
                        EXIT_CODE=$?
                    else
                        log_msg "Bisync lock is held by another running rclone bisync of these paths - try again when it finishes"
                    fi
                fi
                if [ $EXIT_CODE -ne 0 ] && grep -qiE "must run --resync|cannot find prior|listing.*(missing|corrupt)" "$RUN_LOG"; then
                    log_msg "Bisync's saved state is unusable (interrupted run?) - rebuilding the baseline with --resync (nothing is deleted)"
                    rclone bisync "$SOURCE" "$DEST" "${OPTS[@]}" "${BOPTS[@]}" "${RESYNC_OPTS[@]}" --log-file="$RUN_LOG"
                    EXIT_CODE=$?
                fi
            fi
            if [ $EXIT_CODE -eq 0 ]; then
                touch "$BISYNC_MARKER"
                give_back "$BISYNC_MARKER"
            fi
        elif [[ "$SYNC_MODE" == "copy" ]]; then
            log_msg "One-way copying (never deletes) $SOURCE -> $DEST (RC: 127.0.0.1:${RC_PORT})"
            rclone copy "$SOURCE" "$DEST" "${OPTS[@]}" --log-file="$RUN_LOG"
            EXIT_CODE=$?
        else
            log_msg "One-way syncing $SOURCE -> $DEST (RC: 127.0.0.1:${RC_PORT})"
            rclone sync "$SOURCE" "$DEST" "${OPTS[@]}" --log-file="$RUN_LOG"
            EXIT_CODE=$?
        fi
        give_back "$RCLONE_CONFIG"   # rclone may rewrite it (token refresh) while running as root
        if [[ -n "$COUNT_FILE" ]]; then
            # "files changed" plus, for two-way syncs, how many changes rclone found on each side
            local C1 C2
            C1=$(grep -oE "Path1: +[0-9]+ changes" "$RUN_LOG" | grep -oE "[0-9]+" | tail -n 1)
            C2=$(grep -oE "Path2: +[0-9]+ changes" "$RUN_LOG" | grep -oE "[0-9]+" | tail -n 1)
            echo "$(grep -cE "INFO +: .*: (Multi-thread )?(Copied|Deleted|Moved|Updated)" "$RUN_LOG") ${C1:-0} ${C2:-0}" >> "$COUNT_FILE"
        fi
        append_log_file "$RUN_LOG"
        if [ $EXIT_CODE -ne 0 ]; then
            log_msg "ERROR syncing ($SYNC_MODE) $SOURCE <-> $DEST (exit code $EXIT_CODE)"
            grep -E "ERROR|Failed" "$RUN_LOG" | tail -n 3 >&2
            send_discord_error "$SOURCE" "$DEST" "$SYNC_MODE" "$EXIT_CODE" "$RUN_LOG"
        else
            log_msg "Finished syncing ($SYNC_MODE) $SOURCE <-> $DEST"
            send_discord_success "$SOURCE" "$DEST" "$SYNC_MODE" "$RUN_LOG"
        fi
        rm -f "$RUN_LOG"
        exit $EXIT_CODE
    ) 200>>"$PAIR_LOCK"
}

COUNT_FILE=""
run_job() {
    local FORCE="${1:-0}" RC=0 D P N
    find "$LOG_DIR" -name "sync-*.log" -type f -mtime +60 -delete 2>/dev/null
    set_status running 0 ""
    if ! has_marker "$SOURCE"; then
        log_msg "SKIPPED - no .sync marker in Path 1: $SOURCE (unmounted drive or wrong folder?)"
        echo "Missing .sync marker in Path 1: $SOURCE" >&2
        send_discord_missing_marker "$SOURCE" "Path 1"
        set_status skipped 0 "no .sync marker in Path 1"
        return 3
    fi
    local READY=() PIDS=()
    for D in "${DESTS[@]}"; do
        if has_marker "$D"; then
            READY+=("$D")
        else
            log_msg "SKIPPED $SOURCE -> $D - no .sync marker in Path 2: $D"
            echo "Missing .sync marker in Path 2: $D" >&2
            send_discord_missing_marker "$D" "Path 2"
            RC=3
        fi
    done
    COUNT_FILE=$(mktemp)
    for D in "${READY[@]}"; do
        sync_worker "$D" "$FORCE" &
        PIDS+=($!)
    done
    for P in "${PIDS[@]}"; do
        wait "$P" || RC=$?
    done
    N=$(awk '{s += $1} END {print s + 0}' "$COUNT_FILE" 2>/dev/null)
    local SIDES
    SIDES=$(awk '{a += $2; b += $3} END {print a + 0 "," b + 0}' "$COUNT_FILE" 2>/dev/null)
    rm -f "$COUNT_FILE"
    COUNT_FILE=""
    case "$RC" in
        0) set_status ok "${N:-0}" "$([[ "$SYNC_MODE" == "bisync" ]] && echo "sides=$SIDES")" ;;
        3) set_status skipped "${N:-0}" "no .sync marker in Path 2" ;;
        4) set_status busy 0 "an earlier run was still going" ;;
        *) set_status error "${N:-0}" "exit code $RC" ;;
    esac
    return $RC
}

POLL_PID=""
on_exit() {
    [[ -n "$POLL_PID" ]] && kill "$POLL_PID" 2>/dev/null
    local KIDS
    KIDS=$(jobs -rp)
    [[ -n "$KIDS" ]] && kill $KIDS 2>/dev/null
    give_back "$RCLONE_CONFIG"
}
trap on_exit EXIT
trap 'exit 130' INT TERM

case "$1" in
    --check)
        RC=0
        for P in "$SOURCE" "${DESTS[@]}"; do
            if has_marker "$P"; then echo "OK       $P"; else echo "MISSING  $P"; RC=3; fi
        done
        exit $RC
        ;;
    --resync)
        log_msg "Bisync --resync requested"
        run_job 1
        exit $?
        ;;
    --watch)
        ;;
    *)
        log_msg "Run started (${1:-manual})"
        run_job 0
        exit $?
        ;;
esac

# --- real-time mode ---
# Local sides are watched with inotifywait (instant); remote sides can't be watched, so they are
# checked every BISYNC_POLL_SECONDS. Which sides is chosen per job (Path 1, Path 2 or both).
WATCH_LOCAL=()
WATCH_REMOTE=()
add_watch() {
    if is_remote "$1"; then WATCH_REMOTE+=("$1"); else WATCH_LOCAL+=("$1"); fi
}
[[ "$WATCH_SIDES" != "path2" ]] && add_watch "$SOURCE"
if [[ "$WATCH_SIDES" != "path1" ]]; then
    for D in "${DESTS[@]}"; do add_watch "$D"; done
fi
for W in "${WATCH_LOCAL[@]}"; do
    if [[ ! -d "$W" ]]; then
        # Exiting at once would make systemd restart us every 10s and re-send alerts each time.
        log_msg "WARNING: $W does not exist (drive unmounted?) - re-checking in 5 minutes."
        sleep 300
        exit 1
    fi
done
if (( ${#WATCH_LOCAL[@]} == 0 && (${#WATCH_REMOTE[@]} == 0 || BISYNC_POLL_SECONDS <= 0) )); then
    log_msg "ERROR: nothing to watch (remote sides need a remote check interval above 0 in Global Sync Settings)."
    exit 1
fi
WATCH_DESC=""
(( ${#WATCH_LOCAL[@]} > 0 )) && WATCH_DESC="watching ${WATCH_LOCAL[*]}"
(( ${#WATCH_REMOTE[@]} > 0 )) && WATCH_DESC="${WATCH_DESC:+$WATCH_DESC; }checking ${WATCH_REMOTE[*]} every ${BISYNC_POLL_SECONDS}s"
log_msg "Real-time: $WATCH_DESC"

run_job 0
if (( ${#WATCH_REMOTE[@]} > 0 && BISYNC_POLL_SECONDS > 0 )); then
    (
        while true; do
            echo "$(( $(date +%s) + BISYNC_POLL_SECONDS ))" > "$STATUS_FILE.next"
            give_back "$STATUS_FILE.next"
            sleep "$BISYNC_POLL_SECONDS"
            log_msg "Checking ${WATCH_REMOTE[*]} for changes (every ${BISYNC_POLL_SECONDS}s)"
            run_job 0
        done
    ) &
    POLL_PID=$!
fi
if (( ${#WATCH_LOCAL[@]} == 0 )); then
    wait "$POLL_PID"
    exit $?
fi

inotifywait -m -r -q -e modify,create,delete,move --exclude '/\.sync$' --format '%w%f' "${WATCH_LOCAL[@]}" |
while read -r FIRST_CHANGED; do
    log_msg "Change detected ($FIRST_CHANGED). Waiting ${SETTLE_SECONDS}s for it to settle..."
    START=$SECONDS
    while read -r -t "$SETTLE_SECONDS" _; do
        if (( SECONDS - START >= MAX_WAIT_SECONDS )); then
            log_msg "Max wait (${MAX_WAIT_SECONDS}s) reached - syncing now."
            break
        fi
    done
    run_job 0
done
'''


def sync_dests(job: dict) -> list[str]:
    return [d.strip() for d in str(job.get("dest", "")).split(",") if d.strip()]


def sync_scripts_dir(state: dict) -> Path:
    return Path(os.path.expanduser(state.get("sync_scripts_dir") or str(SCRIPTS_DIR)))


def sync_script_path(state: dict, job: dict) -> Path:
    base = ROOT_LIB_DIR if job.get("trigger") == "cron-root" else sync_scripts_dir(state)
    return base / f"rclone-sync-{job['id']}.sh"


def sync_unit_name(job: dict) -> str:
    return f"rclone-sync-{job['id']}.service"


def slugify(text: str, fallback: str = "job") -> str:
    s = re.sub(r"[^A-Za-z0-9_-]+", "-", text or "").strip("-_").lower()
    return s[:48].strip("-_") or fallback


def unique_slug(base: str, taken: set[str]) -> str:
    slug, n = base, 2
    while slug in taken:
        slug = f"{base}-{n}"
        n += 1
    return slug


def make_sync_id(job: dict, taken: set[str]) -> str:
    if job.get("label"):
        base = slugify(job["label"])
    else:
        def short(p: str) -> str:
            if is_rclone_remote(p):
                name, sub = split_remote_spec(p)
                return name.rstrip(":") + ("-" + sub.rsplit("/", 1)[-1] if sub else "")
            return Path(p.rstrip("/")).name or "root"
        dests = sync_dests(job)
        base = slugify(f"{short(job.get('source', ''))}-to-{short(dests[0]) if dests else 'dest'}")
    return unique_slug(base, taken)


def normalize_sync_jobs(state: dict) -> bool:
    """Give every sync job an id and a trigger (older versions had one shared script)."""
    changed = False
    taken = {s["id"] for s in state.get("syncs", []) if s.get("id")}
    legacy_service = SYNC_SERVICE_PATH.exists()
    for s in state.get("syncs", []):
        if not s.get("id"):
            s["id"] = make_sync_id(s, taken)
            taken.add(s["id"])
            changed = True
        if s.get("trigger") not in dict(SYNC_TRIGGERS):
            local_src = not is_rclone_remote(s.get("source", ""))
            s["trigger"] = "realtime" if legacy_service and local_src else "manual"
            changed = True
        if s.get("mode") not in ("oneway", "bisync", "copy"):
            s["mode"] = "oneway"
            changed = True
        if s.get("mode") == "bisync" and len(sync_dests(s)) > 1:
            s["mode"] = "oneway"
            changed = True
        s.setdefault("schedule", "0 * * * *")
    return changed


SYNC_WATCH_CHOICES = {
    "both": "Both paths",
    "path1": "Path 1 only",
    "path2": "Path 2 only",
}


SYNC_TIMING_DEFAULTS = {"settle_seconds": 30, "max_wait_seconds": 300, "bisync_poll_seconds": 900}


def sync_timing(state: dict, job: dict, key: str) -> int:
    """A job's own timing if it has one, else the global setting (Global Sync Settings)."""
    val = job.get(key)
    if val not in (None, ""):
        try:
            return max(0, int(val))
        except (TypeError, ValueError):
            pass
    return int(state.get(key, SYNC_TIMING_DEFAULTS[key]))


def parse_duration(text: str) -> int | None:
    """'45', '45s', '2m', '1h30m' -> seconds; None if it can't be read."""
    t = (text or "").strip().lower().replace(" ", "")
    if not t:
        return None
    if t.isdigit():
        return int(t)
    m = re.fullmatch(r"(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?", t)
    if not m or not any(m.groups()):
        return None
    h, mi, se = (int(x or 0) for x in m.groups())
    return h * 3600 + mi * 60 + se


def fmt_duration(sec: int) -> str:
    if sec <= 0:
        return "0s"
    h, rem = divmod(int(sec), 3600)
    m, s_ = divmod(rem, 60)
    return "".join(f"{v}{u}" for v, u in ((h, "h"), (m, "m"), (s_, "s")) if v)


def sync_watch_sides(job: dict) -> str:
    """Which side(s) a real-time job watches. Only two-way jobs may watch Path 2."""
    w = job.get("watch")
    if job.get("mode") != "bisync":
        return "path1"
    return w if w in SYNC_WATCH_CHOICES else "both"


def realtime_watch_problem(job: dict, poll_seconds: int) -> str | None:
    """Why this job can't run in real time, or None."""
    sides = sync_watch_sides(job)
    locs = ([job["source"]] if sides != "path2" else []) + (sync_dests(job) if sides != "path1" else [])
    if any(not is_rclone_remote(x) for x in locs):
        return None
    if poll_seconds > 0:
        return None
    return ("The side(s) it watches are all remotes, which can only be checked periodically — set the remote "
            "check interval in Global Sync Settings above 0, or watch a local side.")


def remote_compare_limits(location: str) -> dict:
    """What rclone can use to notice changed files on a remote: {'modtime': bool, 'hash': bool}."""
    if not is_rclone_remote(location) or not shutil.which("rclone"):
        return {"modtime": True, "hash": True}
    name, _ = split_remote_spec(location)
    try:
        res = subprocess.run(["rclone", "backend", "features", name], capture_output=True, text=True, timeout=30)
        feats = json.loads(res.stdout)
    except Exception:
        return {"modtime": True, "hash": True}
    precision = int(feats.get("Precision") or 0)
    return {"modtime": 0 < precision < 365 * 24 * 3600 * 10 ** 9, "hash": bool(feats.get("Hashes"))}


def render_sync_script(state: dict, job: dict) -> str:
    rclone_bin = shutil.which("rclone")
    extra_path = ":".join(dict.fromkeys(
        str(Path(b).parent) for b in (rclone_bin, shutil.which("inotifywait"), shutil.which("flock")) if b))
    vals = {
        "JOB_ID": job["id"],
        "SOURCE": job["source"],
        "DESTS": " ".join(f'"{_bash_dq(d)}"' for d in sync_dests(job)),
        "MODE": job.get("mode", "oneway"),
        "WATCH": sync_watch_sides(job),
        "BISYNC_EXTRA": '"--compare" "size,checksum" "--download-hash"' if job.get("download_hash") else "",
        "WEBHOOK": state.get("discord_webhook", ""),
        "LOG_DIR": str(SYNC_LOGS_DIR),
        "LOCK_DIR": str(SYNC_LOCK_DIR),
        "STATUS_DIR": str(SYNC_STATUS_DIR),
        "BISYNC_DIR": str(BISYNC_STATE_DIR),
        "SETTLE": str(sync_timing(state, job, "settle_seconds")),
        "MAXWAIT": str(sync_timing(state, job, "max_wait_seconds")),
        "POLL": str(sync_timing(state, job, "bisync_poll_seconds")),
        "JOBS": str(max(1, int(state.get("max_concurrent_jobs", 4)))),
        "OWNER": f"{os.getuid()}:{os.getgid()}",
        "RCLONE_CONFIG": str(rclone_config_path()),
        "PATH": extra_path or "/usr/bin",
    }
    out = SYNC_SCRIPT_TEMPLATE
    for key, val in vals.items():
        # Values land inside "double quotes" (DESTS items are quoted by us; numbers need none).
        safe = val if key in ("DESTS", "SETTLE", "MAXWAIT", "POLL", "JOBS", "BISYNC_EXTRA") else _bash_dq(val)
        out = out.replace(f"@@{key}@@", safe)
    return out


def _write_user_script(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Write a new file and swap it in: rewriting in place can corrupt a bash process that is
    # still reading the old one (a running real-time job).
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(content)
    tmp.chmod(0o755)
    os.replace(tmp, path)


CRON_RE = re.compile(r"^(@(reboot|yearly|annually|monthly|weekly|daily|midnight|hourly)|(\S+\s+){4}\S+)$")


def valid_cron_expr(expr: str) -> bool:
    expr = (expr or "").strip()
    if not CRON_RE.match(expr):
        return False
    if expr.startswith("@"):
        return True
    return all(re.fullmatch(r"[\d*/,\-A-Za-z]+", f) for f in expr.split())


def _crontab_cmd(root: bool, *args: str) -> list[str]:
    return (["sudo", "-n", "crontab", "-u", "root"] if root else ["crontab"]) + list(args)


def crontab_read(root: bool = False) -> tuple[bool, str]:
    if not shutil.which("crontab"):
        return False, "crontab is not installed"
    res = subprocess.run(_crontab_cmd(root, "-l"), capture_output=True, text=True)
    if res.returncode != 0:
        if "no crontab" in (res.stderr + res.stdout).lower():
            return True, ""
        return False, (res.stderr or res.stdout).strip() or "crontab -l failed"
    return True, res.stdout


def crontab_set_entry(job_id: str, line: str | None, root: bool = False) -> tuple[bool, str]:
    """Add/replace (line) or remove (None) this job's line; other cron lines are left untouched."""
    ok, current = crontab_read(root)
    if not ok:
        return False, current
    tag = f"{CRON_MARK}{job_id}"
    kept = [ln for ln in current.splitlines() if not ln.rstrip().endswith(tag)]
    if line is None and len(kept) == len(current.splitlines()):
        return True, "no cron entry"
    if line:
        kept.append(f"{line} {tag}")
    text = "\n".join(kept).strip("\n")
    text = text + "\n" if text else ""
    res = subprocess.run(_crontab_cmd(root, "-"), input=text, capture_output=True, text=True)
    if res.returncode != 0:
        return False, (res.stderr or res.stdout).strip() or "crontab write failed"
    return True, "updated"


def cron_entry_present(job_id: str, root: bool = False) -> bool | None:
    ok, text = crontab_read(root)
    if not ok:
        return None
    return any(ln.rstrip().endswith(f"{CRON_MARK}{job_id}") for ln in text.splitlines())


def cron_daemon_running() -> bool:
    for unit in ("cron", "crond", "cronie"):
        try:
            if subprocess.run(["systemctl", "is-active", "--quiet", unit], timeout=5).returncode == 0:
                return True
        except Exception:
            pass
    return subprocess.run(["pgrep", "-x", "cron|crond"], capture_output=True).returncode == 0 \
        if shutil.which("pgrep") else True


def teardown_sync_job(job: dict, keep_trigger: str | None = None, keep_script: Path | None = None) -> list[str]:
    """Remove what a job's previous setup installed (service, cron lines, old script)."""
    notes: list[str] = []
    unit = sync_unit_name(job)
    if keep_trigger != "realtime" and (SYSTEMD_USER_DIR / unit).exists():
        run_systemctl_user("disable", "--now", unit)
        (SYSTEMD_USER_DIR / unit).unlink(missing_ok=True)
        run_systemctl_user("daemon-reload")
        run_systemctl_user("reset-failed", unit)
        notes.append(f"removed {unit}")
    if keep_trigger != "cron-user" and shutil.which("crontab") and cron_entry_present(job["id"]):
        ok, msg = crontab_set_entry(job["id"], None)
        notes.append("removed user cron entry" if ok else f"couldn't edit your crontab: {msg}")
    if keep_trigger != "cron-root" and job.get("trigger") == "cron-root" and shutil.which("crontab"):
        ok, msg = crontab_set_entry(job["id"], None, root=True)
        notes.append("removed root cron entry" if ok else f"couldn't edit root's crontab: {msg}")
    old = job.get("script_path")
    if old and (keep_script is None or Path(old) != keep_script) and Path(old).exists():
        if Path(old).parent in (ROOT_LIB_DIR, _LEGACY_ROOT_LIB_DIR):
            subprocess.run(["sudo", "-n", "rm", "-f", old], capture_output=True)
        else:
            Path(old).unlink(missing_ok=True)
        notes.append(f"removed old script {old}")
    return notes


def apply_sync_job(state: dict, job: dict, old: dict | None = None) -> tuple[bool, str]:
    """(Re)write the job's script and install its trigger; cleans up whatever the old setup used."""
    trigger = job.get("trigger", "manual")
    script = sync_script_path(state, job)
    notes = teardown_sync_job(old or job, keep_trigger=trigger, keep_script=script)
    content = render_sync_script(state, job)
    if trigger == "cron-root":
        ok, err = _sudo_install_bytes(content.encode(), script, 0o755)
        if not ok:
            return False, f"Couldn't install {script} as root: {err}"
    else:
        try:
            _write_user_script(script, content)
        except OSError as e:
            return False, f"Couldn't write {script}: {e.strerror or e}"
    job["script_path"] = str(script)

    if trigger == "realtime":
        problem = realtime_watch_problem(job, sync_timing(state, job, "bisync_poll_seconds"))
        if problem:
            return False, problem
        SYSTEMD_USER_DIR.mkdir(parents=True, exist_ok=True)
        unit = sync_unit_name(job)
        (SYSTEMD_USER_DIR / unit).write_text(f"""[Unit]
Description=backupmanager real-time sync job {job['id']}
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
ExecStart="{script}" --watch
Restart=always
RestartSec=10
KillMode=control-group
TimeoutStopSec=30

[Install]
WantedBy=default.target
""")
        run_systemctl_user("daemon-reload")
        run_systemctl_user("enable", unit)
        ok, out = run_systemctl_user("restart", unit)
        if not ok:
            return False, f"Saved, but {unit} didn't start: {out}"
        notes.insert(0, f"{unit} running")
    elif trigger in ("cron-user", "cron-root"):
        expr = job.get("schedule", "0 * * * *")
        if not valid_cron_expr(expr):
            return False, f"'{expr}' isn't a valid cron schedule."
        line = f"{expr} {shlex.quote(str(script))} --cron >/dev/null 2>&1"
        ok, msg = crontab_set_entry(job["id"], line, root=(trigger == "cron-root"))
        if not ok:
            return False, f"Saved the script, but couldn't update the crontab: {msg}"
        notes.insert(0, f"{'root' if trigger == 'cron-root' else 'user'} cron: {expr}")
    else:
        notes.insert(0, "manual (Sync Now)")
    return True, f"{script.name} — " + "; ".join(notes)


def remove_sync_job(job: dict) -> list[str]:
    return teardown_sync_job(job)


def sync_last_run(job: dict) -> str:
    """Human summary of the job's last run, from the status line its script writes."""
    try:
        raw = (SYNC_STATUS_DIR / f"{job['id']}.last").read_text().strip()
        ts, state, count, detail = (raw.split("|", 3) + ["", "", "", ""])[:4]
        when_ts = int(ts)
    except (OSError, ValueError):
        return "— never run"
    age = time.time() - when_ts
    when = time.strftime("%H:%M:%S" if age < 86400 else "%b %d %H:%M", time.localtime(when_ts))
    n = int(count) if count.isdigit() else 0
    files = "no changes" if n == 0 else f"{n} file{'s' if n != 1 else ''} changed"
    m = re.fullmatch(r"sides=(\d+),(\d+)", detail or "")
    if m and state == "ok" and n:
        c1, c2 = int(m.group(1)), int(m.group(2))
        bits = []
        if c1:
            bits.append(f"{c1} from Path 1 → Path 2")
        if c2:
            bits.append(f"{c2} from Path 2 → Path 1")
        if bits:
            files = ", ".join(bits)
    nxt = ""
    if job.get("trigger") == "realtime":
        try:
            due = int((SYNC_STATUS_DIR / f"{job['id']}.last.next").read_text().strip())
            if due > time.time():
                nxt = f" · next remote check {time.strftime('%H:%M:%S', time.localtime(due))}"
        except (OSError, ValueError):
            pass
    return {
        "running": f"⏳ running since {when}",
        "ok": f"✅ {when} · {files}{nxt}",
        "skipped": f"🛑 {when} · skipped: {detail}{nxt}",
        "busy": f"⏳ {when} · skipped: {detail}",
        "error": f"❌ {when} · {detail or 'failed'} (see Live Logs)",
    }.get(state, f"? {when} {state}")


def sync_job_status(job: dict) -> str:
    trig = job.get("trigger", "manual")
    if trig == "realtime":
        _, active = run_systemctl_user("is-active", sync_unit_name(job))
        return f"● {active}" if active == "active" else f"○ {active or 'not installed'}"
    if trig == "cron-user":
        present = cron_entry_present(job["id"])
        return "● scheduled" if present else ("○ cron entry missing" if present is False else "? crontab unreadable")
    if trig == "cron-root":
        return "● scheduled (root)" if job.get("script_path") else "○ not installed"
    return "○ manual"


def migrate_legacy_sync_setup(state: dict) -> list[str]:
    """Split the old single rclone-sync.sh / rclone-sync.service into one script (+ trigger) per job."""
    notes: list[str] = []
    changed = normalize_sync_jobs(state)
    had_service = SYNC_SERVICE_PATH.exists()
    if had_service:
        run_systemctl_user("disable", "--now", "rclone-sync.service")
        SYNC_SERVICE_PATH.unlink(missing_ok=True)
        run_systemctl_user("daemon-reload")
        notes.append("replaced rclone-sync.service with one service per real-time job")
    if SYNC_SCRIPT_PATH.exists():
        bak = SYNC_SCRIPT_PATH.with_name("rclone-sync.sh.legacy-bak")
        os.replace(SYNC_SCRIPT_PATH, bak)
        notes.append(f"old combined script kept as {bak.name}")
    if had_service or notes or changed:
        for job in state.get("syncs", []):
            if job.get("trigger") == "cron-root":
                continue  # needs sudo; installed when the job is next saved
            if not job.get("script_path") or not Path(job["script_path"]).exists() or had_service:
                ok, msg = apply_sync_job(state, job)
                if not ok:
                    notes.append(f"{job['id']}: {msg}")
        save_state(state)
    return notes


# --- MARKERS & SYNC-LOOP GUARD ---
def ensure_sync_marker(location: str) -> tuple[bool, str]:
    """Create the .sync safety marker in a local folder or remote path (and the folder itself)."""
    if is_rclone_remote(location):
        if not shutil.which("rclone"):
            return False, "rclone is not installed"
        target = join_location(location, ".sync")
        subprocess.run(["rclone", "mkdir", location], capture_output=True, text=True, timeout=120)
        res = subprocess.run(["rclone", "touch", target], capture_output=True, text=True, timeout=120)
        if res.returncode != 0:
            return False, (res.stderr or res.stdout).strip().splitlines()[-1:][0] if (res.stderr or res.stdout).strip() else "rclone touch failed"
        return True, ""
    try:
        p = Path(os.path.expanduser(location))
        p.mkdir(parents=True, exist_ok=True)
        (p / ".sync").touch(exist_ok=True)
        return True, ""
    except OSError as e:
        return False, e.strerror or str(e)


def sync_marker_present(location: str) -> bool | None:
    """True/False, or None when it couldn't be checked (rclone missing / remote unreachable)."""
    if is_rclone_remote(location):
        if not shutil.which("rclone"):
            return None
        try:
            res = subprocess.run(["rclone", "lsf", "--files-only", "--max-depth", "1", "--include", "/.sync",
                                  location.rstrip("/")], capture_output=True, text=True, timeout=60)
        except subprocess.TimeoutExpired:
            return None
        if res.returncode != 0:
            return False if "not found" in res.stderr.lower() else None
        return ".sync" in res.stdout.split()
    return Path(os.path.expanduser(location), ".sync").is_file()


def _norm_rel(p: str) -> str:
    return "/".join(x for x in p.strip().split("/") if x and x != ".")


def resolve_sync_endpoint(location: str, mounts: list[dict]) -> tuple[str, str, dict | None]:
    """(namespace, path, mount): a local folder inside an rclone mount *is* that remote path."""
    if is_rclone_remote(location):
        name, sub = split_remote_spec(location)
        return name, _norm_rel(sub), None
    p = os.path.normpath(os.path.abspath(os.path.expanduser(location)))
    best = None
    for m in mounts:
        mp = os.path.normpath(os.path.abspath(os.path.expanduser(m.get("mount_point", ""))))
        if mp and (p == mp or p.startswith(mp.rstrip("/") + "/")):
            if best is None or len(mp) > len(best[0]):
                best = (mp, m)
    if best:
        mp, m = best
        name, sub = split_remote_spec(m.get("remote", ""))
        rel = p[len(mp):].strip("/")
        return name, _norm_rel("/".join(x for x in (sub, rel) if x)), m
    return "local", p, None


def _paths_overlap(a: str, b: str) -> bool:
    if a == b or not a or not b:
        return True
    a2, b2 = a.rstrip("/") + "/", b.rstrip("/") + "/"
    return a2.startswith(b2) or b2.startswith(a2)


def sync_loop_problem(source: str, dests: list[str], mounts: list[dict]) -> str | None:
    """Block syncs whose two sides are really the same place (e.g. a mount of the very remote path)."""
    src = resolve_sync_endpoint(source, mounts)
    for d in dests:
        dst = resolve_sync_endpoint(d, mounts)
        if src[0] != dst[0] or not _paths_overlap(src[1], dst[1]):
            continue
        via = [(loc, r) for loc, r in ((source, src), (d, dst)) if r[2]]
        if not via:
            return (f"Path 1 ({source}) and Path 2 ({d}) are the same folder or one is inside the other. "
                    "Syncing them would copy the folder into itself.")
        loc, r = via[0]
        unit = r[2].get("unit_name") or f"rclone-mount-{r[2].get('name')}.service"
        other = d if loc == source else source
        return (f"Sync loop blocked: {loc} is inside the rclone mount {unit}, so it really is "
                f"{r[0]}{r[1]}, which overlaps {other}. rclone would be syncing the remote onto itself "
                "through the mount. Pick a folder outside the mount, or sync remote-to-remote instead.")
    return None


# --- RESTIC BACKUP SCRIPT & SYSTEMD TIMER GENERATORS ---
def ensure_restic_password_file(
    slug: str, custom_pass_file: str = "", raw_password: str = "", generate_if_missing: bool = True
) -> Path:
    """Shared by Restic, Borg, Kopia and encrypted tar jobs.

    generate_if_missing=False is used when importing an existing repository: inventing a
    random password there would just lock the job out of its own backups.
    """
    RESTIC_SECRETS_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    if custom_pass_file:
        p = Path(os.path.expanduser(custom_pass_file))
        if raw_password or (not p.exists() and generate_if_missing):
            # A custom path that doesn't exist yet would make every restic call fail.
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text((raw_password or secrets.token_urlsafe(32)) + "\n")
            p.chmod(0o600)
        return p

    pass_path = RESTIC_SECRETS_DIR / f"{slug}.pass"
    if raw_password:
        pass_path.write_text(raw_password + "\n")
        pass_path.chmod(0o600)
    elif not pass_path.exists() and generate_if_missing:
        pass_path.write_text(secrets.token_urlsafe(32) + "\n")
        pass_path.chmod(0o600)
    return pass_path


def restic_repos(job: dict) -> list[dict]:
    """The job's repositories: the main one first, then any extra destinations."""
    main = {"repo": job["repo"], "password_file": job.get("password_file", ""),
            "import_existing": bool(job.get("import_existing"))}
    return [main] + [r for r in job.get("extra_repos", []) if r.get("repo")]


def generate_restic_backup_files(job: dict, state: dict) -> tuple[bool, str]:
    SCRIPTS_DIR.mkdir(parents=True, exist_ok=True)
    RESTIC_LOGS_DIR.mkdir(parents=True, exist_ok=True)
    SYSTEMD_USER_DIR.mkdir(parents=True, exist_ok=True)

    slug = job["name"]
    script_path = SCRIPTS_DIR / f"restic-backup-{slug}.sh"
    service_path = SYSTEMD_USER_DIR / f"restic-backup-{slug}.service"
    timer_path = SYSTEMD_USER_DIR / f"restic-backup-{slug}.timer"

    pass_file = job["password_file"]
    sources = job_sources(job)
    repo = job["repo"]
    excludes = [e.strip() for e in job.get("excludes", "").split(",") if e.strip()]
    keep_daily = int(job.get("keep_daily", 7))
    keep_weekly = int(job.get("keep_weekly", 4))
    keep_monthly = int(job.get("keep_monthly", 6))
    schedule = job.get("schedule", "daily").strip()
    discord_webhook = state.get("discord_webhook", "")

    # Each line carries its own continuation so an empty list leaves no blank line
    # (a blank line would end the `restic backup` command early).
    exclude_flags = "".join(f'        --exclude "{_bash_dq(ex)}" \\\n' for ex in excludes)
    timer_wanted = bool(job.get("timer_enabled", True))
    allow_init = "0" if job.get("import_existing") else "1"

    repos = restic_repos(job)
    repo_list = _bash_array([r["repo"] for r in repos])
    pass_list = _bash_array([r["password_file"] for r in repos])
    init_list = " ".join("0" if r.get("import_existing") else "1" for r in repos)

    script_content = f"""#!/usr/bin/env bash
set -o pipefail

# --- RESTIC BACKUP JOB: {slug} (Auto-generated by backupmanager) ---
# Backs the same folders up to every repository below, one after another. A repository that
# fails doesn't stop the others. --snapshots / --restore use repository 1 unless REPO_INDEX=N
# (1-based) is set; --prune-only prunes all of them.
REPOS=({repo_list})
PASS_FILES=({pass_list})
ALLOW_INITS=({init_list})   # 0 = imported existing repository: never initialise it

SOURCE_DIRS=({_bash_array(sources)})
SOURCE_DIR="${{SOURCE_DIRS[*]}}"   # for messages
LOG_DIR="{RESTIC_LOGS_DIR}"
LOCK_FILE="/tmp/restic-backup-{slug}.lock"
DISCORD_WEBHOOK="{_bash_dq(discord_webhook)}"
KEEP_DAILY={keep_daily}
KEEP_WEEKLY={keep_weekly}
KEEP_MONTHLY={keep_monthly}

mkdir -p "$LOG_DIR"
RUN_LOG="$LOG_DIR/{slug}-$(date +%Y-%m-%d_%H-%M-%S).log"

log_line() {{
    echo "$(date): $1" | tee -a "$RUN_LOG"
}}

json_escape() {{
    if command -v python3 >/dev/null 2>&1; then
        printf '%s' "$1" | python3 -c 'import json,sys; print(json.dumps(sys.stdin.read())[1:-1])'
    else
        printf '%s' "$1" | sed 's/\\\\/\\\\\\\\/g; s/"/\\\\"/g' | awk '{{printf "%s\\\\n", $0}}' | sed 's/\\\\n$//'
    fi
}}

notify_discord() {{
    local TITLE="$1" COLOR="$2" DETAIL="$3"
    [[ -z "$DISCORD_WEBHOOK" ]] && return
    local SAFE_DETAIL=$(json_escape "$DETAIL")
    local SAFE_SRC=$(json_escape "$SOURCE_DIR")
    local SAFE_REPO=$(json_escape "${{RESTIC_REPOSITORY:-${{REPOS[*]}}}}")
    local HOST=$(hostname)
    local PAYLOAD
    PAYLOAD=$(cat <<EOF
{{
  "username": "Restic Backup Bot",
  "embeds": [{{
    "title": "$TITLE on $HOST",
    "color": $COLOR,
    "fields": [
      {{ "name": "Job", "value": "\\`{slug}\\`", "inline": true }},
      {{ "name": "Source", "value": "\\`$SAFE_SRC\\`", "inline": false }},
      {{ "name": "Repository", "value": "\\`$SAFE_REPO\\`", "inline": false }},
      {{ "name": "Details", "value": "\\`\\`\\`$SAFE_DETAIL\\`\\`\\`", "inline": false }}
    ],
    "timestamp": "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  }}]
}}
EOF
)
    curl -s -H "Content-Type: application/json" -X POST -d "$PAYLOAD" "$DISCORD_WEBHOOK" >/dev/null 2>&1
}}

use_repo() {{
    export RESTIC_REPOSITORY="${{REPOS[$1]}}"
    export RESTIC_PASSWORD_FILE="${{PASS_FILES[$1]}}"
    ALLOW_INIT="${{ALLOW_INITS[$1]}}"
}}

# Only initialise when restic says the repository doesn't exist (exit 10 on restic >= 0.17,
# or the "does not exist" message on older versions). Any other failure (wrong password,
# network down) must surface as an error instead of attempting 'restic init'.
ensure_repo() {{
    local MODE="$1" CHECK RC
    CHECK=$(restic cat config 2>&1 >/dev/null)
    RC=$?
    (( RC == 0 )) && return 0
    if [[ $RC -eq 10 ]] || grep -qiE "does not exist|Is there a repository at the following location" <<< "$CHECK"; then
        if [[ -n "$MODE" || "$ALLOW_INIT" != "1" ]]; then
            log_line "Repository $RESTIC_REPOSITORY has not been initialised yet (run a backup first)."
            return 1
        fi
        log_line "Initializing new Restic repository at $RESTIC_REPOSITORY..."
        if ! restic init >>"$RUN_LOG" 2>&1; then
            log_line "ERROR: restic init failed for $RESTIC_REPOSITORY."
            notify_discord "⚠️ Restic Init Failed" 15158332 "$(tail -n 5 "$RUN_LOG")"
            return 1
        fi
        return 0
    fi
    log_line "ERROR: cannot open repository $RESTIC_REPOSITORY (exit $RC): $CHECK"
    notify_discord "⚠️ Restic Repository Unreachable" 15158332 "$CHECK"
    return 1
}}

exec 200>"$LOCK_FILE"
if ! flock -n 200; then
    log_line "SKIPPED: Another backup for '{slug}' is already running."
    exit 0
fi

find "$LOG_DIR" -name "{slug}-*.log" -type f -mtime +60 -delete

IDX=$(( ${{REPO_INDEX:-1}} - 1 ))
if (( IDX < 0 || IDX >= ${{#REPOS[@]}} )); then
    echo "REPO_INDEX must be between 1 and ${{#REPOS[@]}}"
    exit 2
fi

if [[ "$1" == "--snapshots" ]]; then
    use_repo "$IDX"
    ensure_repo list || exit 1
    # All snapshots, not just this job's tag, so imported repositories show their history.
    restic snapshots
    exit $?
fi

if [[ "$1" == "--restore" ]]; then
    if [[ -z "$2" || -z "$3" ]]; then
        echo "usage: [REPO_INDEX=N] $0 --restore SNAPSHOT_ID TARGET_DIR"
        exit 2
    fi
    use_repo "$IDX"
    ensure_repo restore || exit 1
    mkdir -p "$3" || exit 1
    restic restore "$2" --target "$3"
    exit $?
fi

if [[ "$1" == "--prune-only" ]]; then
    RC_ALL=0
    for (( i = 0; i < ${{#REPOS[@]}}; i++ )); do
        use_repo "$i"
        ensure_repo prune || {{ RC_ALL=1; continue; }}
        log_line "Running manual forget & prune for '{slug}' on $RESTIC_REPOSITORY..."
        restic forget --prune --tag "{slug}" --group-by host,tags --keep-daily "$KEEP_DAILY" --keep-weekly "$KEEP_WEEKLY" --keep-monthly "$KEEP_MONTHLY" >>"$RUN_LOG" 2>&1 || RC_ALL=1
    done
    exit $RC_ALL
fi

# Every source folder must exist and carry its .sync marker, or nothing is backed up.
for S in "${{SOURCE_DIRS[@]}}"; do
    if [[ ! -d "$S" ]]; then
        log_line "ERROR: Source directory $S does not exist."
        notify_discord "⚠️ Restic Backup Failed" 15158332 "Source directory $S does not exist."
        exit 1
    fi
    if [[ ! -f "${{S%/}}/.sync" ]]; then
        log_line "ABORTED: Missing .sync safety marker in $S"
        notify_discord "🛑 Restic Backup Aborted (Missing .sync)" 15105570 "Missing .sync safety marker in $S"
        exit 1
    fi
done

OK_REPOS=()
FAILED_REPOS=()
for (( i = 0; i < ${{#REPOS[@]}}; i++ )); do
    use_repo "$i"
    if ! ensure_repo; then
        FAILED_REPOS+=("$RESTIC_REPOSITORY (can't open)")
        continue
    fi
    log_line "Starting Restic backup ($((i + 1))/${{#REPOS[@]}}): $SOURCE_DIR -> $RESTIC_REPOSITORY"
    restic backup "${{SOURCE_DIRS[@]}}" \\
        --exclude ".sync" \\
{exclude_flags}        --tag "backupmanager" \\
        --tag "{slug}" >>"$RUN_LOG" 2>&1
    BACKUP_RC=$?
    # 3 = some files couldn't be read; the snapshot was still made.
    if [[ $BACKUP_RC -ne 0 && $BACKUP_RC -ne 3 ]]; then
        log_line "ERROR: Restic backup to $RESTIC_REPOSITORY failed (exit code $BACKUP_RC)."
        notify_discord "⚠️ Restic Backup Failed" 15158332 "$(tail -n 8 "$RUN_LOG")"
        FAILED_REPOS+=("$RESTIC_REPOSITORY (backup exit $BACKUP_RC)")
        continue
    fi
    log_line "Applying retention policy on $RESTIC_REPOSITORY (daily=$KEEP_DAILY, weekly=$KEEP_WEEKLY, monthly=$KEEP_MONTHLY)..."
    restic forget --prune \\
        --tag "{slug}" --group-by host,tags \\
        --keep-daily "$KEEP_DAILY" \\
        --keep-weekly "$KEEP_WEEKLY" \\
        --keep-monthly "$KEEP_MONTHLY" >>"$RUN_LOG" 2>&1
    PRUNE_RC=$?
    (( PRUNE_RC != 0 )) && log_line "WARNING: forget/prune on $RESTIC_REPOSITORY exited $PRUNE_RC (the backup itself succeeded)."
    OK_REPOS+=("$RESTIC_REPOSITORY")
done
unset RESTIC_REPOSITORY

SUMMARY="Backed up to ${{#OK_REPOS[@]}} of ${{#REPOS[@]}} repositories."
for R in "${{OK_REPOS[@]}}"; do SUMMARY+=$'\\n'"✓ $R"; done
for R in "${{FAILED_REPOS[@]}}"; do SUMMARY+=$'\\n'"✗ $R"; done
if (( ${{#FAILED_REPOS[@]}} > 0 )); then
    log_line "Restic backup '{slug}' finished with errors: $SUMMARY"
    notify_discord "⚠️ Restic Backup Partly Failed" 15158332 "$SUMMARY"
    exit 1
fi
log_line "Completed Restic backup '{slug}': $SUMMARY"
notify_discord "✅ Restic Backup Completed" 3066993 "$SUMMARY"
exit 0
"""
    script_path.write_text(script_content)
    script_path.chmod(0o755)

    service_content = f"""[Unit]
Description=Restic Encrypted Backup ({slug})
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
ExecStart={script_path}
StandardOutput=journal
StandardError=journal
"""
    service_path.write_text(service_content)

    if schedule and schedule.lower() != "manual" and timer_wanted:
        timer_content = f"""[Unit]
Description=Scheduled Restic Backup Timer ({slug})

[Timer]
OnCalendar={schedule}
Persistent=true
RandomizedDelaySec=2m

[Install]
WantedBy=timers.target
"""
        timer_path.write_text(timer_content)
        run_systemctl_user("daemon-reload")
        ok, out = run_systemctl_user("enable", "--now", timer_path.name)
        if not ok:
            return False, f"Saved script, but timer enable failed: {out}"
        return True, f"Saved {script_path.name} & enabled timer ({schedule})"
    else:
        run_systemctl_user("disable", "--now", timer_path.name)
        if timer_path.exists():
            timer_path.unlink()
        run_systemctl_user("daemon-reload")
        why = "timer paused" if schedule.lower() != "manual" else "manual schedule"
        return True, f"Saved {script_path.name} ({why} — timer disabled)"


def remove_restic_job_files(slug: str) -> None:
    timer_name = f"restic-backup-{slug}.timer"
    service_name = f"restic-backup-{slug}.service"
    run_systemctl_user("disable", "--now", timer_name)
    run_systemctl_user("stop", service_name)
    for p in (
        SYSTEMD_USER_DIR / timer_name,
        SYSTEMD_USER_DIR / service_name,
        SCRIPTS_DIR / f"restic-backup-{slug}.sh",
    ):
        if p.exists():
            p.unlink()
    run_systemctl_user("daemon-reload")


# =====================================================================================
# --- SNAPSHOTS, EXTRA BACKUP ENGINES (BORG / KOPIA / TAR), CLONEZILLA & DISCOVERY ---
# =====================================================================================
SCHEDULE_PRESETS: list[tuple[str, str]] = [
    ("Daily at 2:00 AM (*-*-* 02:00:00)", "*-*-* 02:00:00"),
    ("Hourly (hourly)", "hourly"),
    ("Every 6 Hours (*-*-* 00/6:00:00)", "*-*-* 00/6:00:00"),
    ("Weekly — Sunday 3:00 AM (Sun *-*-* 03:00:00)", "Sun *-*-* 03:00:00"),
    ("Manual Only (no systemd timer)", "manual"),
    ("Custom OnCalendar expression (edit below)", "CUSTOM"),
]


def sanitize_slug(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "-", (name or "").strip()).strip("-.")


def is_rclone_remote(spec: str) -> bool:
    """True for 'remote:' / 'remote:path' (not local paths, not ssh:// or rclone:remote: specs)."""
    if not spec or spec.startswith(("/", "~", ".")) or "://" in spec or spec.startswith("rclone:"):
        return False
    return re.match(r"^[^/:]+:", spec) is not None


def join_location(base: str, rel: str) -> str:
    rel = rel.strip("/")
    if not rel:
        return base
    if base.endswith((":", "/")):
        return base + rel
    return f"{base}/{rel}"


def parent_location(loc: str) -> str:
    if is_rclone_remote(loc):
        remote, _, path = loc.partition(":")
        path = path.rstrip("/")
        return f"{remote}:{path.rpartition('/')[0]}" if "/" in path else f"{remote}:"
    return str(Path(loc).parent)


BACKUP_ENGINES: dict[str, dict] = {
    "borg": {
        "label": "Borg",
        "view": "view-borg",
        "dwm": True,
        "password": True,
        "repo_label": "Borg repository (local path, a path inside one of your rclone Mounts, or ssh://user@host:port/path):",
        "repo_placeholder": "/mnt/backup/borg-repo   or   ssh://user@nas:22/~/borg-repo",
        "list_label": "List Archives",
        "id_label": "Archive name to restore (first column):",
        "blurb": "Deduplicated, compressed, encrypted archives (Borg 1.x). Borg can't talk to rclone remotes "
                 "directly: use a mounted remote's path, or an SSH server that has borg installed.",
    },
    "kopia": {
        "label": "Kopia",
        "view": "view-kopia",
        "dwm": True,
        "password": True,
        "repo_label": "Kopia repository (local path, or rclone:remote:path via Kopia's rclone backend):",
        "repo_placeholder": "rclone:gdrive:kopia-repo   or   /mnt/backup/kopia",
        "list_label": "List Snapshots",
        "id_label": "Snapshot root object ID to restore (first column):",
        "blurb": "Deduplicated, encrypted snapshots with Kopia. Each job keeps its own connection config "
                 "under ~/.config/backupmanager/kopia/.",
    },
    "tar": {
        "label": "Tar",
        "view": "view-tar",
        "dwm": False,
        "password": False,
        "repo_label": "Archive destination folder (local path or rclone remote:path):",
        "repo_placeholder": "/mnt/backup/archives   or   gdrive:archives",
        "list_label": "List Archives",
        "id_label": "Archive file name to restore:",
        "blurb": "Plain .tar archives, optionally compressed and GPG-encrypted. Portable and simple, but every "
                 "run is a full copy, so keep the retention count modest.",
    },
}

TAR_COMPRESSION: dict[str, tuple[str, str, str | None]] = {
    # name: (extension, compress command, dependency id)
    "zstd": (".zst", "zstd -T0 -q -c", "zstd"),
    "gzip": (".gz", "gzip -c", "gzip"),
    "xz": (".xz", "xz -T0 -c", "xz"),
    "none": ("", "cat", None),
}


def backup_unit_base(engine: str, slug: str) -> str:
    return f"{engine}-backup-{slug}"


def backup_script_path(engine: str, slug: str) -> Path:
    return SCRIPTS_DIR / f"{backup_unit_base(engine, slug)}.sh"


def backup_logs_dir(engine: str) -> Path:
    return SCRIPTS_DIR / "logs" / f"{engine}-backup"


def get_unit_timer_status(unit_base: str) -> dict:
    timer_name = f"{unit_base}.timer"
    service_name = f"{unit_base}.service"
    _, timer_active = run_systemctl_user("is-active", timer_name)
    _, timer_enabled = run_systemctl_user("is-enabled", timer_name)
    _, svc_active = run_systemctl_user("is-active", service_name)
    return {
        "installed": (SYSTEMD_USER_DIR / timer_name).exists(),
        "timer_name": timer_name,
        "service_name": service_name,
        "timer_active": timer_active or "inactive",
        "timer_enabled": timer_enabled or "disabled",
        "svc_active": svc_active or "inactive",
    }


def timer_status_label(tstat: dict, schedule: str) -> str:
    if tstat["svc_active"] == "activating":
        return "⚡ running..."
    if (schedule or "manual").lower() == "manual" or not tstat["installed"]:
        return "○ Manual only"
    if tstat["timer_active"] == "active":
        return f"● {tstat['timer_active']} ({tstat['timer_enabled']})"
    return f"○ {tstat['timer_active']}"


def _write_user_backup_units(
    unit_base: str, description: str, script_path: Path, schedule: str, timer_wanted: bool
) -> tuple[bool, str]:
    SYSTEMD_USER_DIR.mkdir(parents=True, exist_ok=True)
    service_path = SYSTEMD_USER_DIR / f"{unit_base}.service"
    timer_path = SYSTEMD_USER_DIR / f"{unit_base}.timer"
    service_path.write_text(f"""[Unit]
Description={description}
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
ExecStart={script_path}
StandardOutput=journal
StandardError=journal
""")
    if schedule and schedule.lower() != "manual" and timer_wanted:
        timer_path.write_text(f"""[Unit]
Description=Schedule for {description}

[Timer]
OnCalendar={schedule}
Persistent=true
RandomizedDelaySec=2m

[Install]
WantedBy=timers.target
""")
        run_systemctl_user("daemon-reload")
        ok, out = run_systemctl_user("enable", "--now", timer_path.name)
        if not ok:
            return False, f"Saved {script_path.name}, but timer enable failed: {out}"
        return True, f"Saved {script_path.name} & enabled timer ({schedule})"
    run_systemctl_user("disable", "--now", timer_path.name)
    if timer_path.exists():
        timer_path.unlink()
    run_systemctl_user("daemon-reload")
    why = "timer paused" if (schedule or "manual").lower() != "manual" else "manual schedule"
    return True, f"Saved {script_path.name} ({why} — timer disabled)"


def remove_backup_job_files(engine: str, slug: str) -> None:
    base = backup_unit_base(engine, slug)
    run_systemctl_user("disable", "--now", f"{base}.timer")
    run_systemctl_user("stop", f"{base}.service")
    for p in (
        SYSTEMD_USER_DIR / f"{base}.timer",
        SYSTEMD_USER_DIR / f"{base}.service",
        backup_script_path(engine, slug),
    ):
        if p.exists():
            p.unlink()
    run_systemctl_user("daemon-reload")


def job_sources(job: dict) -> list[str]:
    """All folders a backup job saves (older jobs only have 'source')."""
    srcs = [x for x in (job.get("sources") or []) if x]
    return srcs or ([job["source"]] if job.get("source") else [])


def sources_display(job: dict) -> str:
    srcs = job_sources(job)
    return srcs[0] + (f"  (+{len(srcs) - 1} more)" if len(srcs) > 1 else "") if srcs else "-"


def parse_source_lines(text: str) -> list[str]:
    """One folder per line → clean absolute paths, duplicates dropped (order kept)."""
    out: list[str] = []
    for line in (text or "").splitlines():
        p = line.strip().strip('"').strip("'")
        if not p:
            continue
        p = os.path.expanduser(p)
        p = p.rstrip("/") or "/"
        if p not in out:
            out.append(p)
    return out


def sources_problem(paths: list[str]) -> str | None:
    if not paths:
        return "Add at least one folder to back up."
    for p in paths:
        if not os.path.isabs(p):
            return f"'{p}' isn't a full path — use one starting with / (or ~)."
        if is_rclone_remote(p):
            return f"'{p}' is a remote; back-up sources must be local folders (mount the remote first)."
    for a in paths:
        for b in paths:
            if a != b and (b.rstrip("/") + "/").startswith(a.rstrip("/") + "/"):
                return f"{b} is inside {a}, so it would be saved twice — remove one of them."
    return None


def _bash_array(paths: list[str]) -> str:
    return " ".join(f'"{_bash_dq(p)}"' for p in paths)


def _backup_script_preamble(engine_label: str, slug: str, unit_base: str, sources: list[str],
                            target_display: str, discord_webhook: str, log_dir: Path) -> str:
    return f"""#!/usr/bin/env bash
set -o pipefail

# --- {engine_label.upper()} BACKUP JOB: {slug} (Auto-generated by backupmanager) ---
# Modes: (none)=backup+prune | --list | --restore ID TARGET_DIR | --prune-only
SOURCE_DIRS=({_bash_array(sources)})
SOURCE_DIR="${{SOURCE_DIRS[*]}}"   # for messages
TARGET_DISPLAY="{_bash_dq(target_display)}"
LOG_DIR="{log_dir}"
LOCK_FILE="${{XDG_RUNTIME_DIR:-/tmp}}/{unit_base}.lock"
DISCORD_WEBHOOK="{_bash_dq(discord_webhook)}"

mkdir -p "$LOG_DIR"
RUN_LOG="$LOG_DIR/{slug}-$(date +%Y-%m-%d_%H-%M-%S).log"

log_line() {{
    echo "$(date): $1" | tee -a "$RUN_LOG"
}}

json_escape() {{
    if command -v python3 >/dev/null 2>&1; then
        printf '%s' "$1" | python3 -c 'import json,sys; print(json.dumps(sys.stdin.read())[1:-1])'
    else
        printf '%s' "$1" | sed 's/\\\\/\\\\\\\\/g; s/"/\\\\"/g' | awk '{{printf "%s\\\\n", $0}}' | sed 's/\\\\n$//'
    fi
}}

notify_discord() {{
    local TITLE="$1" COLOR="$2" DETAIL="$3"
    [[ -z "$DISCORD_WEBHOOK" ]] && return
    local SAFE_DETAIL=$(json_escape "$DETAIL")
    local SAFE_SRC=$(json_escape "$SOURCE_DIR")
    local SAFE_TGT=$(json_escape "$TARGET_DISPLAY")
    local HOST=$(hostname)
    local PAYLOAD
    PAYLOAD=$(cat <<EOF
{{
  "username": "{engine_label} Backup Bot",
  "embeds": [{{
    "title": "$TITLE on $HOST",
    "color": $COLOR,
    "fields": [
      {{ "name": "Job", "value": "\\`{slug}\\`", "inline": true }},
      {{ "name": "Source", "value": "\\`$SAFE_SRC\\`", "inline": false }},
      {{ "name": "Target", "value": "\\`$SAFE_TGT\\`", "inline": false }},
      {{ "name": "Details", "value": "\\`\\`\\`$SAFE_DETAIL\\`\\`\\`", "inline": false }}
    ],
    "timestamp": "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  }}]
}}
EOF
)
    curl -s -H "Content-Type: application/json" -X POST -d "$PAYLOAD" "$DISCORD_WEBHOOK" >/dev/null 2>&1
}}

exec 200>"$LOCK_FILE"
if ! flock -n 200; then
    log_line "SKIPPED: Another run of '{slug}' is already in progress."
    exit 0
fi

find "$LOG_DIR" -name "{slug}-*.log" -type f -mtime +60 -delete

require_source() {{
    # Every source folder must exist and carry its .sync marker, or nothing is backed up.
    local S
    for S in "${{SOURCE_DIRS[@]}}"; do
        if [[ ! -d "$S" ]]; then
            log_line "ERROR: Source directory $S does not exist."
            notify_discord "⚠️ {engine_label} Backup Failed" 15158332 "Source directory $S does not exist."
            exit 1
        fi
        if [[ ! -f "${{S%/}}/.sync" ]]; then
            log_line "ABORTED: Missing .sync safety marker in $S"
            notify_discord "🛑 {engine_label} Backup Aborted (Missing .sync)" 15105570 "Missing .sync safety marker in $S"
            exit 1
        fi
    done
}}

restore_args_or_die() {{
    if [[ -z "$1" || -z "$2" ]]; then
        echo "usage: $0 --restore ID TARGET_DIR"
        exit 2
    fi
    mkdir -p "$2" || exit 1
}}
"""


def _engine_driver(label: str, kind_word: str) -> str:
    """Shared run logic for Borg / Kopia / Tar: every destination in turn, like Restic.

    Each engine body defines use_repo N, repo_ready [create], backup_current, prune_current,
    list_current and restore_current ID DIR, and sets TARGET_NAME in use_repo.
    """
    return f"""
IDX=$(( ${{REPO_INDEX:-1}} - 1 ))
if (( IDX < 0 || IDX >= N_REPOS )); then
    echo "REPO_INDEX must be between 1 and $N_REPOS"
    exit 2
fi

case "$1" in
    --list)
        use_repo "$IDX"
        repo_ready || exit 1
        list_current
        exit $?
        ;;
    --restore)
        restore_args_or_die "$2" "$3"
        use_repo "$IDX"
        repo_ready || exit 1
        restore_current "$2" "$3"
        exit $?
        ;;
    --prune-only)
        RC_ALL=0
        for (( i = 0; i < N_REPOS; i++ )); do
            use_repo "$i"
            repo_ready || {{ RC_ALL=1; continue; }}
            log_line "Running manual prune for '$JOB_SLUG' on $TARGET_NAME..."
            prune_current || RC_ALL=1
        done
        exit $RC_ALL
        ;;
esac

require_source

OK_REPOS=()
FAILED_REPOS=()
NOTES=""
for (( i = 0; i < N_REPOS; i++ )); do
    use_repo "$i"
    if ! repo_ready create; then
        FAILED_REPOS+=("$TARGET_NAME (can't open)")
        continue
    fi
    log_line "Starting {label} backup ($((i + 1))/$N_REPOS): $SOURCE_DIR -> $TARGET_NAME"
    BACKUP_NOTE=""
    backup_current
    RC=$?
    if (( RC != 0 )); then
        log_line "ERROR: {label} backup to $TARGET_NAME failed (exit code $RC)."
        notify_discord "⚠️ {label} Backup Failed" 15158332 "$(tail -n 8 "$RUN_LOG")"
        FAILED_REPOS+=("$TARGET_NAME (exit $RC)")
        continue
    fi
    [[ -n "$BACKUP_NOTE" ]] && NOTES+=$'\\n'"$TARGET_NAME: $BACKUP_NOTE"
    prune_current || log_line "WARNING: pruning old {kind_word} on $TARGET_NAME failed (the backup itself succeeded)."
    OK_REPOS+=("$TARGET_NAME")
done

SUMMARY="Backed up to ${{#OK_REPOS[@]}} of $N_REPOS destination(s)."
for R in "${{OK_REPOS[@]}}"; do SUMMARY+=$'\\n'"✓ $R"; done
for R in "${{FAILED_REPOS[@]}}"; do SUMMARY+=$'\\n'"✗ $R"; done
SUMMARY+="$NOTES"
if (( ${{#FAILED_REPOS[@]}} > 0 )); then
    log_line "{label} backup '$JOB_SLUG' finished with errors: $SUMMARY"
    notify_discord "⚠️ {label} Backup Partly Failed" 15158332 "$SUMMARY"
    exit 1
fi
log_line "Completed {label} backup '$JOB_SLUG': $SUMMARY"
notify_discord "✅ {label} Backup Completed" 3066993 "$SUMMARY"
exit 0
"""


def _borg_script_body(job: dict) -> str:
    slug = job["name"]
    excludes = [e.strip() for e in job.get("excludes", "").split(",") if e.strip()]
    exclude_flags = "".join(f'        --exclude "{_bash_dq(ex)}" \\\n' for ex in excludes)
    repos = restic_repos(job)
    return f"""
JOB_SLUG="{slug}"
REPOS=({_bash_array([r['repo'] for r in repos])})
PASS_FILES=({_bash_array([r['password_file'] for r in repos])})
ALLOW_INITS=({" ".join("0" if r.get("import_existing") else "1" for r in repos)})   # 0 = existing: never init
N_REPOS=${{#REPOS[@]}}
# Never block on interactive questions inside a timer.
export BORG_RSH="ssh -o BatchMode=yes"
export BORG_RELOCATED_REPO_ACCESS_IS_OK=yes
KEEP_DAILY={int(job.get('keep_daily', 7))}
KEEP_WEEKLY={int(job.get('keep_weekly', 4))}
KEEP_MONTHLY={int(job.get('keep_monthly', 6))}

use_repo() {{
    export BORG_REPO="${{REPOS[$1]}}"
    export BORG_PASSPHRASE="$(cat "${{PASS_FILES[$1]}}" 2>/dev/null)"
    ALLOW_INIT="${{ALLOW_INITS[$1]}}"
    TARGET_NAME="$BORG_REPO"
}}

repo_ready() {{
    local OUT RC
    OUT=$(borg info "$BORG_REPO" 2>&1 >/dev/null)
    RC=$?
    [[ $RC -eq 0 ]] && return 0
    if grep -qi "does not exist" <<< "$OUT"; then
        if [[ "$1" == "create" && "$ALLOW_INIT" == "1" ]]; then
            log_line "Initializing new Borg repository at $BORG_REPO (repokey-blake2)..."
            if borg init --encryption=repokey-blake2 "$BORG_REPO" >>"$RUN_LOG" 2>&1; then
                return 0
            fi
            notify_discord "⚠️ Borg Init Failed" 15158332 "$(tail -n 5 "$RUN_LOG")"
            return 1
        fi
        log_line "Borg repository $BORG_REPO does not exist (yet)."
        return 1
    fi
    log_line "ERROR: cannot open Borg repository $BORG_REPO (exit $RC): $OUT"
    notify_discord "⚠️ Borg Repository Unreachable" 15158332 "$OUT"
    return 1
}}

backup_current() {{
    borg create --stats --compression zstd,6 --exclude-caches \\
        --exclude "*/.sync" \\
{exclude_flags}        "$BORG_REPO::{slug}-{{now:%Y-%m-%dT%H:%M:%S}}" "${{SOURCE_DIRS[@]}}" >>"$RUN_LOG" 2>&1
    local RC=$?
    # borg: 0 = ok, 1 = warning (e.g. a file changed while reading), >=2 = error
    (( RC == 1 )) && BACKUP_NOTE="finished with warnings — see log"
    (( RC >= 2 )) && return $RC
    return 0
}}

prune_current() {{
    # Only this job's archives (prefix match) are pruned; others in a shared repo are untouched.
    log_line "Applying retention on $BORG_REPO (daily=$KEEP_DAILY, weekly=$KEEP_WEEKLY, monthly=$KEEP_MONTHLY)..."
    borg prune --list --glob-archives "{slug}-*" \\
        --keep-daily "$KEEP_DAILY" --keep-weekly "$KEEP_WEEKLY" --keep-monthly "$KEEP_MONTHLY" >>"$RUN_LOG" 2>&1
    local RC=$?
    borg compact "$BORG_REPO" >>"$RUN_LOG" 2>&1
    return $RC
}}

list_current() {{ borg list "$BORG_REPO"; }}
restore_current() {{ cd "$2" && borg extract --list "$BORG_REPO::$1"; }}
""" + _engine_driver("Borg", "archives")


def kopia_config_path(job: dict, repo: str) -> Path:
    """Kopia keeps one connection file per repository; the main one keeps its original name."""
    if repo == job.get("repo"):
        return CONFIG_DIR / "kopia" / f"{job['name']}.config"
    return CONFIG_DIR / "kopia" / f"{job['name']}--{slugify(repo, 'repo')}.config"


def _kopia_script_body(job: dict) -> str:
    slug = job["name"]
    excludes = [".sync"] + [e.strip() for e in job.get("excludes", "").split(",") if e.strip()]
    ignore_flags = " ".join(f'--add-ignore "{_bash_dq(ex)}"' for ex in excludes)
    repos = restic_repos(job)
    return f"""
JOB_SLUG="{slug}"
REPOS=({_bash_array([r['repo'] for r in repos])})
PASS_FILES=({_bash_array([r['password_file'] for r in repos])})
CONFIGS=({_bash_array([str(kopia_config_path(job, r['repo'])) for r in repos])})
ALLOW_CREATES=({" ".join("0" if r.get("import_existing") else "1" for r in repos)})   # 0 = existing: never create
N_REPOS=${{#REPOS[@]}}
export KOPIA_CHECK_FOR_UPDATES=false

use_repo() {{
    export KOPIA_CONFIG_PATH="${{CONFIGS[$1]}}"
    export KOPIA_PASSWORD="$(cat "${{PASS_FILES[$1]}}" 2>/dev/null)"
    REPO_SPEC="${{REPOS[$1]}}"
    ALLOW_CREATE="${{ALLOW_CREATES[$1]}}"
    TARGET_NAME="$REPO_SPEC"
    mkdir -p "$(dirname "$KOPIA_CONFIG_PATH")"
    if [[ "$REPO_SPEC" == rclone:* ]]; then
        REPO_ARGS=(rclone --remote-path="${{REPO_SPEC#rclone:}}")
    else
        REPO_ARGS=(filesystem --path="$REPO_SPEC")
    fi
}}

repo_ready() {{
    kopia repository status >/dev/null 2>&1 && return 0
    local OUT
    OUT=$(kopia repository connect "${{REPO_ARGS[@]}}" 2>&1) && return 0
    if grep -qi "not initialized" <<< "$OUT"; then
        if [[ "$1" == "create" && "$ALLOW_CREATE" == "1" ]]; then
            log_line "Creating new Kopia repository at $REPO_SPEC..."
            [[ "$REPO_SPEC" != rclone:* ]] && mkdir -p "$REPO_SPEC"
            if kopia repository create "${{REPO_ARGS[@]}}" >>"$RUN_LOG" 2>&1; then
                return 0
            fi
            notify_discord "⚠️ Kopia Repository Create Failed" 15158332 "$(tail -n 5 "$RUN_LOG")"
            return 1
        fi
        log_line "Kopia repository at $REPO_SPEC is not initialised."
        return 1
    fi
    log_line "ERROR: cannot connect to Kopia repository $REPO_SPEC: $OUT"
    notify_discord "⚠️ Kopia Repository Unreachable" 15158332 "$OUT"
    return 1
}}

backup_current() {{
    local S
    for S in "${{SOURCE_DIRS[@]}}"; do   # Kopia keeps a policy and snapshot history per folder
        kopia policy set "$S" --keep-latest 1 --keep-hourly 0 \\
            --keep-daily {int(job.get('keep_daily', 7))} --keep-weekly {int(job.get('keep_weekly', 4))} \\
            --keep-monthly {int(job.get('keep_monthly', 6))} --keep-annual 0 --clear-ignore >>"$RUN_LOG" 2>&1
        kopia policy set "$S" {ignore_flags} >>"$RUN_LOG" 2>&1
    done
    kopia snapshot create "${{SOURCE_DIRS[@]}}" >>"$RUN_LOG" 2>&1
}}

prune_current() {{
    local S RC=0
    for S in "${{SOURCE_DIRS[@]}}"; do
        kopia snapshot expire "$S" --delete >>"$RUN_LOG" 2>&1 || RC=$?
    done
    kopia maintenance run >>"$RUN_LOG" 2>&1
    return $RC
}}

list_current() {{ kopia snapshot list --all --json; }}
restore_current() {{ kopia snapshot restore "$1" "$2"; }}
""" + _engine_driver("Kopia", "snapshots")


def _tar_script_body(job: dict) -> str:
    slug = job["name"]
    comp = job.get("compression", "zstd")
    ext, comp_cmd, _ = TAR_COMPRESSION.get(comp, TAR_COMPRESSION["zstd"])
    encrypt = bool(job.get("encrypt"))
    full_ext = f".tar{ext}{'.gpg' if encrypt else ''}"
    excludes = [e.strip() for e in job.get("excludes", "").split(",") if e.strip()]
    exclude_flags = " ".join(f'--exclude="{_bash_dq(ex)}"' for ex in excludes)
    slug_re = slug.replace(".", "[.]")
    dests = [r["repo"] for r in restic_repos(job)]
    return f"""
JOB_SLUG="{slug}"
DESTS=({_bash_array(dests)})
N_REPOS=${{#DESTS[@]}}
KEEP_LAST={max(1, int(job.get('keep_last', 5)))}
EXT="{full_ext}"
COMPRESS_CMD="{comp_cmd}"
ENCRYPT={1 if encrypt else 0}
PASS_FILE="{_bash_dq(job.get('password_file', ''))}"
NAME_PATTERN='^{slug_re}-[0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}}_[0-9]{{2}}-[0-9]{{2}}-[0-9]{{2}}[.](tar|tgz)'

use_repo() {{
    DEST="${{DESTS[$1]}}"
    TARGET_NAME="$DEST"
}}
is_remote() {{ [[ "$DEST" != /* && "$DEST" == *:* ]]; }}
dest_path() {{
    if [[ "$DEST" == *: ]]; then echo "$DEST$1"; else echo "${{DEST%/}}/$1"; fi
}}
repo_ready() {{
    if is_remote; then
        [[ "$1" == "create" ]] && rclone mkdir "$DEST" >>"$RUN_LOG" 2>&1
        if ! rclone lsf --max-depth 1 "$DEST" >/dev/null 2>>"$RUN_LOG"; then
            log_line "ERROR: can't reach $DEST"
            notify_discord "⚠️ Tar Destination Unreachable" 15158332 "Can't reach $DEST"
            return 1
        fi
    elif [[ "$1" == "create" ]]; then
        mkdir -p "$DEST" || return 1
    elif [[ ! -d "$DEST" ]]; then
        log_line "$DEST does not exist."
        return 1
    fi
    return 0
}}
list_archives() {{
    if is_remote; then
        rclone lsf --files-only "$DEST" 2>/dev/null
    else
        ls -1 "$DEST" 2>/dev/null
    fi | grep -E "$NAME_PATTERN" | sort
}}
decompressor() {{
    case "${{1%.gpg}}" in
        *.zst) echo "zstd -dc" ;;
        *.gz|*.tgz) echo "gzip -dc" ;;
        *.xz) echo "xz -dc" ;;
        *.bz2) echo "bzip2 -dc" ;;
        *) echo "cat" ;;
    esac
}}
encrypt_stream() {{
    if [[ "$ENCRYPT" == "1" ]]; then
        gpg --batch --yes --pinentry-mode loopback --passphrase-file "$PASS_FILE" --symmetric --cipher-algo AES256 -o -
    else
        cat
    fi
}}
decrypt_stream() {{
    if [[ "$1" == *.gpg ]]; then
        gpg --batch --yes --pinentry-mode loopback --passphrase-file "$PASS_FILE" -d
    else
        cat
    fi
}}
fetch_archive() {{
    if is_remote; then rclone cat "$(dest_path "$1")"; else cat "$(dest_path "$1")"; fi
}}
prune_current() {{
    local ALL N A
    mapfile -t ALL < <(list_archives)
    N=${{#ALL[@]}}
    if (( N > KEEP_LAST )); then
        for A in "${{ALL[@]:0:N-KEEP_LAST}}"; do
            log_line "Removing old archive $A from $DEST"
            if is_remote; then rclone deletefile "$(dest_path "$A")" >>"$RUN_LOG" 2>&1; else rm -f "$(dest_path "$A")"; fi
        done
    fi
    return 0
}}
list_current() {{ list_archives; }}
restore_current() {{ fetch_archive "$1" | decrypt_stream "$1" | $(decompressor "$1") | tar -x -C "$2"; }}

# One folder: stored as <name>/... (as before). Several: stored by full path (home/you/Photos/...),
# so folders with the same name can't collide and a restore shows where each came from.
TAR_ARGS=()
if (( ${{#SOURCE_DIRS[@]}} == 1 )); then
    ONE="${{SOURCE_DIRS[0]%/}}"
    TAR_ARGS=(-C "$(dirname "$ONE")" --exclude="$(basename "$ONE")/.sync" "$(basename "$ONE")")
else
    TAR_ARGS=(-C /)
    for S in "${{SOURCE_DIRS[@]}}"; do R="${{S%/}}"; TAR_ARGS+=(--exclude="${{R#/}}/.sync"); done
    for S in "${{SOURCE_DIRS[@]}}"; do R="${{S%/}}"; TAR_ARGS+=("${{R#/}}"); done
fi

# Each destination gets its own archive, written straight there (no big local temp copy).
backup_current() {{
    local NAME TARGET TAR_ERR RCS TAR_RC PIPE_FAIL R
    NAME="{slug}-$(date +%Y-%m-%d_%H-%M-%S)$EXT"
    TARGET=$(dest_path "$NAME")
    TAR_ERR=$(mktemp)
    if is_remote; then
        tar {exclude_flags} -cf - "${{TAR_ARGS[@]}}" 2>"$TAR_ERR" \\
            | $COMPRESS_CMD | encrypt_stream | rclone rcat "$TARGET" 2>>"$RUN_LOG"
        RCS=("${{PIPESTATUS[@]}}")
    else
        tar {exclude_flags} -cf - "${{TAR_ARGS[@]}}" 2>"$TAR_ERR" \\
            | $COMPRESS_CMD | encrypt_stream > "$TARGET.partial"
        RCS=("${{PIPESTATUS[@]}}")
    fi
    cat "$TAR_ERR" >> "$RUN_LOG"; rm -f "$TAR_ERR"
    TAR_RC=${{RCS[0]}}
    PIPE_FAIL=0
    for R in "${{RCS[@]:1}}"; do (( R != 0 )) && PIPE_FAIL=1; done
    # GNU tar: 1 = some files changed while being archived (archive still usable), 2 = fatal
    if (( TAR_RC > 1 || PIPE_FAIL )); then
        if is_remote; then rclone deletefile "$TARGET" >/dev/null 2>&1; else rm -f "$TARGET.partial"; fi
        return 1
    fi
    is_remote || mv "$TARGET.partial" "$TARGET"
    BACKUP_NOTE="created $NAME"
    (( TAR_RC == 1 )) && BACKUP_NOTE="$BACKUP_NOTE (some files changed while archiving)"
    return 0
}}
""" + _engine_driver("Tar", "archives")


def generate_engine_backup_files(job: dict, state: dict) -> tuple[bool, str]:
    engine = job["engine"]
    slug = job["name"]
    SCRIPTS_DIR.mkdir(parents=True, exist_ok=True)
    log_dir = backup_logs_dir(engine)
    log_dir.mkdir(parents=True, exist_ok=True)
    unit_base = backup_unit_base(engine, slug)
    body = {"borg": _borg_script_body, "kopia": _kopia_script_body, "tar": _tar_script_body}[engine](job)
    label = BACKUP_ENGINES[engine]["label"]
    script = _backup_script_preamble(
        label, slug, unit_base, job_sources(job), ", ".join(r["repo"] for r in restic_repos(job)),
        state.get("discord_webhook", ""), log_dir
    ) + body
    script_path = backup_script_path(engine, slug)
    script_path.write_text(script)
    script_path.chmod(0o700)  # holds no secrets itself, but reads the password file
    return _write_user_backup_units(
        unit_base, f"{label} Backup ({slug})", script_path,
        job.get("schedule", "manual"), bool(job.get("timer_enabled", True)),
    )


def format_kopia_listing(raw: str) -> tuple[str, str]:
    try:
        items = json.loads(raw)
    except json.JSONDecodeError:
        return raw, ""
    lines = []
    newest = ""
    for it in sorted(items, key=lambda x: x.get("startTime", "")):
        obj = (it.get("rootEntry") or {}).get("obj", "?")
        src = it.get("source") or {}
        size = ((it.get("rootEntry") or {}).get("summ") or {}).get("size")
        size_s = _format_bytes(float(size)) if isinstance(size, (int, float)) else "-"
        lines.append(f"{obj}  {it.get('startTime', '')[:19]}  {src.get('userName', '')}@{src.get('host', '')}:{src.get('path', '')}  {size_s}")
        newest = obj
    return "\n".join(lines) or "No snapshots in this repository yet.", newest


def format_restore_listing(kind: str, raw: str) -> tuple[str, str]:
    if kind == "restic":
        return raw or "No snapshots found.", "latest"
    if kind == "kopia":
        return format_kopia_listing(raw)
    lines = [ln for ln in raw.splitlines() if ln.strip()]
    if not lines:
        return "Nothing found.", ""
    default = lines[-1].split()[0] if kind == "borg" else lines[-1].strip()
    return raw, default


# --- EXISTING-REPOSITORY CHECK (run before saving a job) ---
# Without a password a probe still learns whether a repository is there: it tries a dummy
# password, and "wrong password" then means "something exists here".
PROBE_DUMMY_PASSWORD = "backupmanager-probe-not-the-real-password"
PROBE_TIMEOUT = 90


def read_password_file(path: str) -> str | None:
    p = Path(os.path.expanduser(path)) if path else None
    if not p or not p.is_file():
        return None
    try:
        lines = p.read_text(errors="replace").splitlines()
    except OSError:
        return None
    return lines[0].rstrip("\r") if lines else ""


def _probe_run(cmd: list[str], env: dict, data: bytes | None = None) -> tuple[int, str]:
    try:
        res = subprocess.run(
            cmd, env=env, input=data, stdin=None if data is not None else subprocess.DEVNULL,
            capture_output=True, timeout=PROBE_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        return -1, "timed out"
    except OSError as e:
        return -1, str(e)
    out = (res.stderr or b"").decode("utf-8", "replace") + (res.stdout or b"").decode("utf-8", "replace")
    return res.returncode, out


def _last_line(text: str) -> str:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    return lines[-1][:200] if lines else "unknown error"


def probe_repository(kind: str, repo: str, password: str | None, encrypt: bool = False) -> tuple[str, str]:
    """Look at a backup location before a job is saved.

    Returns (state, detail) where state is one of:
      ok       repository exists and the password unlocks it
      exists   repository exists (no password was available to test)
      badpass  repository exists and the password is wrong
      missing  nothing there yet (a new repository will be created)
      error    couldn't tell (unreachable, tool error) — detail says why
      skipped  nothing to check (tool not installed, unencrypted tar)
    """
    pw = password if password else PROBE_DUMMY_PASSWORD
    tested = bool(password)

    if kind == "restic":
        if not shutil.which("restic"):
            return "skipped", "restic is not installed"
        env = {k: v for k, v in os.environ.items() if k not in ("RESTIC_PASSWORD_FILE", "RESTIC_PASSWORD_COMMAND")}
        env.update(RESTIC_REPOSITORY=repo, RESTIC_PASSWORD=pw)
        rc, out = _probe_run(["restic", "cat", "config"], env)
        low = out.lower()
        if rc == 0:
            return "ok", ""
        if rc == 10 or "does not exist" in low or "is there a repository" in low:
            return "missing", ""
        if rc == 12 or "wrong password" in low or "no key found" in low:
            return ("badpass" if tested else "exists"), ""
        return "error", _last_line(out)

    if kind == "borg":
        if not shutil.which("borg"):
            return "skipped", "borg is not installed"
        env = {k: v for k, v in os.environ.items() if k not in ("BORG_PASSCOMMAND", "BORG_PASSPHRASE_FD")}
        env.update(
            BORG_PASSPHRASE=pw,
            BORG_RSH="ssh -o BatchMode=yes",
            BORG_RELOCATED_REPO_ACCESS_IS_OK="yes",
            BORG_UNKNOWN_UNENCRYPTED_REPO_ACCESS_IS_OK="yes",
            BORG_DISPLAY_PASSPHRASE="no",
        )
        rc, out = _probe_run(["borg", "info", repo], env)
        low = out.lower()
        if rc == 0:
            return "ok", ""
        if "does not exist" in low:
            return "missing", ""
        if "incorrect" in low and "passphrase" in low:
            return ("badpass" if tested else "exists"), ""
        return "error", _last_line(out)

    if kind == "kopia":
        if not shutil.which("kopia"):
            return "skipped", "kopia is not installed"
        if repo.startswith("rclone:"):
            args = ["rclone", f"--remote-path={repo[len('rclone:'):]}"]
        else:
            if not Path(os.path.expanduser(repo)).exists():
                return "missing", ""
            args = ["filesystem", f"--path={os.path.expanduser(repo)}"]
        with tempfile.TemporaryDirectory(prefix="backupmanager-kopia-probe-") as td:
            cfg = os.path.join(td, "probe.config")
            env = dict(os.environ, KOPIA_PASSWORD=pw, KOPIA_CHECK_FOR_UPDATES="false")
            rc, out = _probe_run(
                ["kopia", "repository", "connect", *args, "--config-file", cfg,
                 "--cache-directory", os.path.join(td, "cache")], env,
            )
            if rc == 0:
                _probe_run(["kopia", "repository", "disconnect", "--config-file", cfg], env)
                return "ok", ""
        low = out.lower()
        if "not initialized" in low:
            return "missing", ""
        if "password" in low and ("invalid" in low or "incorrect" in low):
            return ("badpass" if tested else "exists"), ""
        return "error", _last_line(out)

    if kind == "tar":
        if not encrypt:
            return "skipped", ""
        if is_rclone_remote(repo):
            if not shutil.which("rclone"):
                return "skipped", "rclone is not installed"
            rc, out = _probe_run(["rclone", "lsf", "--files-only", repo], dict(os.environ))
            if rc != 0:
                low = out.lower()
                return ("missing", "") if "not found" in low else ("error", _last_line(out))
            names = out.splitlines()
        else:
            d = Path(os.path.expanduser(repo))
            names = [p.name for p in d.iterdir()] if d.is_dir() else []
        encrypted = sorted(n.strip() for n in names if re.search(r"\.tar(\.[a-z0-9]+)?\.gpg$", n.strip()))
        if not encrypted:
            return "missing", ""
        if not tested:
            return "exists", f"{len(encrypted)} encrypted archive(s)"
        if not shutil.which("gpg"):
            return "skipped", "gpg is not installed, so the password couldn't be tested"
        newest = encrypted[-1]
        if is_rclone_remote(repo):
            try:
                head = subprocess.run(["rclone", "cat", "--head", "65536", join_location(repo, newest)],
                                      capture_output=True, timeout=PROBE_TIMEOUT).stdout
            except Exception as e:
                return "error", str(e)
        else:
            with open(Path(os.path.expanduser(repo)) / newest, "rb") as fh:
                head = fh.read(65536)
        with tempfile.NamedTemporaryFile("w", delete=False) as pf:
            pf.write(pw)
            pass_path = pf.name
        try:
            os.chmod(pass_path, 0o600)
            # Only the start of the archive is fed in: a wrong passphrase fails immediately with
            # "bad session key"; the right one gets past that and then just hits the truncation.
            _, out = _probe_run(["gpg", "--batch", "--no-symkey-cache", "--pinentry-mode", "loopback",
                                 "--passphrase-file", pass_path, "-d", "-o", "/dev/null"], dict(os.environ), head)
        finally:
            os.unlink(pass_path)
        low = out.lower()
        if "bad session key" in low or "bad passphrase" in low:
            return "badpass", ""
        return "ok", ""

    return "skipped", ""


# --- LOCAL NETWORK SCAN FOR SSH HOSTS ---
NETSCAN_MAX_HOSTS = 4096
CUSTOM_CHOICE = "__custom__"
SSH_PORT_CHOICES: list[tuple[str, str]] = [
    ("22 — standard SSH", "22"),
    ("2222 — common alternate (containers, NAS apps)", "2222"),
    ("22 and 2222", "22,2222"),
    ("8022 — Termux / Android", "8022"),
    ("✏️ Custom port(s)…", CUSTOM_CHOICE),
]  # refuse anything bigger than a /20 so a typo can't start a huge scan


def local_ipv4_networks() -> list[dict]:
    """IPv4 networks this computer is on (skips loopback and container/VM bridges)."""
    nets: list[dict] = []
    skip_prefixes = ("lo", "docker", "veth", "br-", "virbr", "vnet", "cni", "flannel", "podman", "tailscale", "zt")
    if shutil.which("ip"):
        try:
            res = subprocess.run(["ip", "-4", "-o", "addr", "show"], capture_output=True, text=True, timeout=5)
            for line in res.stdout.splitlines():
                m = re.search(r"^\d+:\s+(\S+)\s+inet\s+(\d+\.\d+\.\d+\.\d+/\d+)", line)
                if not m or m.group(1).startswith(skip_prefixes):
                    continue
                iface = ipaddress.ip_interface(m.group(2))
                if iface.ip.is_loopback or iface.ip.is_link_local:
                    continue
                net = iface.network
                note = ""
                if net.prefixlen < 22:
                    # Very large LANs: scan the /24 around this computer by default.
                    net = ipaddress.ip_network(f"{iface.ip}/24", strict=False)
                    note = f" (narrowed from /{iface.network.prefixlen})"
                nets.append({"cidr": str(net), "iface": m.group(1), "ip": str(iface.ip), "note": note})
        except Exception:
            pass
    if not nets:
        # Fallback: the address used for outbound traffic (no packets are actually sent).
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect(("192.0.2.1", 9))
                ip = s.getsockname()[0]
            if not ip.startswith("127."):
                nets.append({"cidr": str(ipaddress.ip_network(f"{ip}/24", strict=False)), "iface": "?",
                             "ip": ip, "note": ""})
        except OSError:
            pass
    seen: set[str] = set()
    return [n for n in nets if not (n["cidr"] in seen or seen.add(n["cidr"]))]


def parse_ports(text: str) -> list[int]:
    ports = []
    for part in re.split(r"[,\s]+", text.strip()):
        if part.isdigit() and 0 < int(part) < 65536:
            ports.append(int(part))
    return list(dict.fromkeys(ports)) or [22]


def scan_network_for_ssh(cidr: str, ports: list[int], progress: dict, cancel: threading.Event,
                         workers: int = 128, timeout: float = 0.6) -> tuple[list[dict], str]:
    """TCP-connect to each address/port; anything that answers with an SSH banner is listed."""
    try:
        net = ipaddress.ip_network(cidr.strip(), strict=False)
    except ValueError as e:
        return [], f"Not a valid network: {e}"
    if net.version != 4:
        return [], "Only IPv4 networks can be scanned."
    hosts = list(net.hosts()) or [net.network_address]
    if len(hosts) > NETSCAN_MAX_HOSTS:
        return [], f"{cidr} has {len(hosts)} addresses — use a /20 or smaller (e.g. a /24)."
    targets = [(str(ip), p) for ip in hosts for p in ports]
    lock = threading.Lock()
    progress.update(total=len(targets), done=0, found=0, phase=f"Scanning {net} on port(s) {', '.join(map(str, ports))}")

    def probe(target: tuple[str, int]) -> dict | None:
        ip, port = target
        if cancel.is_set():
            return None
        result = None
        try:
            with socket.create_connection((ip, port), timeout=timeout) as s:
                s.settimeout(1.5)
                try:
                    banner = s.recv(256).decode("utf-8", "replace").strip()
                except (socket.timeout, OSError):
                    banner = ""
            result = {"ip": ip, "port": port, "banner": banner, "ssh": banner.startswith("SSH-")}
        except OSError:
            pass
        with lock:
            progress["done"] += 1
            if result and result["ssh"]:
                progress["found"] += 1
        return result

    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
        found = [r for r in ex.map(probe, targets) if r and r["ssh"]]
    if cancel.is_set():
        progress["phase"] = "Stopped"
    else:
        progress["phase"] = "Looking up host names…"

        def name_of(ip: str) -> str:
            try:
                return socket.gethostbyaddr(ip)[0]
            except OSError:
                return ""

        with concurrent.futures.ThreadPoolExecutor(max_workers=32) as ex:
            names = dict(zip([r["ip"] for r in found], ex.map(name_of, [r["ip"] for r in found])))
        for r in found:
            r["name"] = names.get(r["ip"], "")
    for r in found:
        r.setdefault("name", "")
    found.sort(key=lambda r: (ipaddress.ip_address(r["ip"]), r["port"]))
    return found, ""


def _free_local_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


_DRY_RUN_RE = re.compile(r"(?:NOTICE|INFO)\s*:\s*(.+?): Skipped (?:copy|update modification time)")


def parse_dry_run_items(log_text: str) -> list[str]:
    """Paths rclone reported it *would* copy in a --dry-run log."""
    items = []
    for ln in log_text.splitlines():
        m = _DRY_RUN_RE.search(ln)
        if m:
            items.append(m.group(1).strip())
    return items


# --- REMOTE SSH HARDENING ---
# This helper is uploaded to the host and run there with sudo. It writes one drop-in file and
# never edits sshd_config itself (except adding the standard Include line if it's missing).
# Before reloading sshd it arms a rollback that restores the old settings unless the app
# proves, with a brand-new connection, that it can still log in.
SSHD_HELPER_SCRIPT = r'''#!/bin/sh
# backupmanager remote sshd hardening helper. Run as root:
#   sh helper status [CLIENT_IP] | apply NEW_DROPIN TOKEN [WAIT_SECONDS] | remove | reload
set -u
SSH_ETC=${BACKUPMANAGER_SSH_ETC:-/etc/ssh}
STATE_DIR=${BACKUPMANAGER_STATE_DIR:-/var/lib/backupmanager}
DROPIN_DIR="$SSH_ETC/sshd_config.d"
DROPIN="$DROPIN_DIR/01-backupmanager-hardening.conf"
MAIN="$SSH_ETC/sshd_config"
STAMP=$(date +%Y%m%d-%H%M%S)
SSHD=$(command -v sshd 2>/dev/null || echo /usr/sbin/sshd)
INCLUDE_RE='^[[:space:]]*Include[[:space:]]+/etc/ssh/sshd_config\.d/\*\.conf'

die() { echo "ERROR: $*"; exit 1; }

[ "$(id -u)" = 0 ] || die "this helper must run as root (via sudo)"
[ -x "$SSHD" ] || die "sshd was not found on this host"
# sshd -t / -T refuse to run without this directory (missing while a socket-activated sshd is idle).
[ -d /run/sshd ] || mkdir -p -m 0755 /run/sshd 2>/dev/null

VER=$(ssh -V 2>&1 | sed -n 's/^OpenSSH_\([0-9][0-9]*\)\.\([0-9][0-9]*\).*/\1.\2/p')
if [ -n "$VER" ]; then MAJ=${VER%%.*}; MIN=${VER#*.}; else MAJ=0; MIN=0; fi

reload_sshd() {
    if command -v systemctl >/dev/null 2>&1; then
        for u in ssh sshd; do
            if systemctl is-active --quiet "$u.service" 2>/dev/null; then
                systemctl reload "$u.service" && return 0
            fi
        done
        for u in ssh sshd; do
            # Socket-activated and idle: the next connection starts sshd with the new settings.
            systemctl is-active --quiet "$u.socket" 2>/dev/null && return 0
        done
    fi
    for f in /run/sshd.pid /var/run/sshd.pid; do
        [ -f "$f" ] && kill -HUP "$(cat "$f")" 2>/dev/null && return 0
    done
    service ssh reload 2>/dev/null || service sshd reload 2>/dev/null || rc-service sshd reload 2>/dev/null
}

show_effective() {
    "$SSHD" -T 2>/dev/null | grep -Ei '^(port|passwordauthentication|kbdinteractiveauthentication|permitrootlogin|pubkeyauthentication|allowusers|denyusers|allowgroups|denygroups|maxauthtries|logingracetime|x11forwarding) ' | sed 's/^/EFFECTIVE /'
}

case "${1:-}" in
status)
    echo "OPENSSH=$VER"
    echo "CLIENT_IP=${2:-}"
    if [ -f "$DROPIN" ]; then echo "DROPIN=present"; sed 's/^/DROPIN_LINE /' "$DROPIN"; else echo "DROPIN=absent"; fi
    if grep -Eq "$INCLUDE_RE" "$MAIN" 2>/dev/null; then echo "INCLUDE=yes"; else echo "INCLUDE=no"; fi
    show_effective
    ;;
apply)
    NEW=${2:?new config file}; TOKEN=${3:?token}; WAIT=${4:-120}
    if [ "$MAJ" -lt 8 ] || { [ "$MAJ" -eq 8 ] && [ "$MIN" -lt 2 ]; }; then
        die "OpenSSH ${VER:-unknown} is too old: settings files in sshd_config.d need OpenSSH 8.2 or newer"
    fi
    mkdir -p "$DROPIN_DIR" "$STATE_DIR" || die "cannot create $DROPIN_DIR"
    cp "$0" "$STATE_DIR/sshd-helper.sh"
    RESTORE="$STATE_DIR/restore-$TOKEN.sh"
    ADDED=0
    {
        echo '#!/bin/sh'
        if [ -f "$DROPIN" ]; then
            cp -p "$DROPIN" "$DROPIN.bak-$STAMP"
            echo "mv -f '$DROPIN.bak-$STAMP' '$DROPIN'"
        else
            echo "rm -f '$DROPIN'"
        fi
        if ! grep -Eq "$INCLUDE_RE" "$MAIN"; then
            cp -p "$MAIN" "$MAIN.bak-backupmanager-$STAMP"
            { echo "Include /etc/ssh/sshd_config.d/*.conf"; cat "$MAIN.bak-backupmanager-$STAMP"; } > "$MAIN"
            echo "cp -p '$MAIN.bak-backupmanager-$STAMP' '$MAIN'"
            ADDED=1
        fi
        echo "sh '$STATE_DIR/sshd-helper.sh' reload"
        echo "echo 'backupmanager: SSH hardening was rolled back'"
    } > "$RESTORE"
    install -m 0644 "$NEW" "$DROPIN" || { sh "$RESTORE" >/dev/null 2>&1; die "could not write $DROPIN"; }
    if ! ERR=$("$SSHD" -t 2>&1); then
        sh "$RESTORE" >/dev/null 2>&1
        die "sshd rejected the new settings, so nothing was changed: $ERR"
    fi
    CONFIRM="/tmp/backupmanager-ssh-confirm-$TOKEN"
    TMPFILES="/tmp/backupmanager-sshd-helper-$TOKEN.sh /tmp/backupmanager-sshd-new-$TOKEN.conf /tmp/backupmanager-sshd-out-$TOKEN.txt"
    WATCH="sleep $WAIT; if [ -f '$CONFIRM' ]; then rm -f '$CONFIRM' '$RESTORE'; else sh '$RESTORE'; fi; rm -f $TMPFILES"
    if command -v systemd-run >/dev/null 2>&1 && \
       systemd-run --quiet --unit="backupmanager-ssh-rollback-$TOKEN" /bin/sh -c "$WATCH" 2>/dev/null; then
        echo "ROLLBACK=armed (systemd, ${WAIT}s)"
    else
        setsid /bin/sh -c "$WATCH" >/dev/null 2>&1 </dev/null &
        echo "ROLLBACK=armed (background, ${WAIT}s)"
    fi
    if ! reload_sshd; then
        sh "$RESTORE" >/dev/null 2>&1
        die "could not reload sshd; the old settings were restored"
    fi
    [ "$ADDED" = 1 ] && echo "NOTE=added 'Include /etc/ssh/sshd_config.d/*.conf' to the top of $MAIN (backup kept)"
    echo "APPLIED=yes"
    show_effective
    # Optional checks: "user=U,host=H,addr=A" specs, answered by sshd's own Match evaluation.
    shift 4 2>/dev/null || shift $#
    for SPEC in "$@"; do
        V=$("$SSHD" -T -C "$SPEC" 2>/dev/null | awk 'tolower($1)=="passwordauthentication"{print $2; exit}')
        echo "CHECK $SPEC passwordauthentication=${V:-unknown}"
    done
    ;;
remove)
    if [ -f "$DROPIN" ]; then
        mv -f "$DROPIN" "$DROPIN.removed-$STAMP"
        if ! ERR=$("$SSHD" -t 2>&1); then
            mv -f "$DROPIN.removed-$STAMP" "$DROPIN"
            die "sshd config test failed, nothing was changed: $ERR"
        fi
        reload_sshd
        echo "REMOVED=yes (old file kept as $DROPIN.removed-$STAMP)"
    else
        echo "REMOVED=nothing to remove"
    fi
    show_effective
    ;;
reload)
    reload_sshd
    ;;
*)
    die "usage: $0 status|apply|remove|reload"
    ;;
esac
'''

HARDEN_ROLLBACK_SECONDS = 120


def ssh_config_hosts(path: Path | None = None) -> list[dict]:
    """Named hosts from ~/.ssh/config (wildcard patterns skipped), with HostName/User/Port if set."""
    path = path or (SSH_DIR / "config")
    try:
        lines = path.read_text(errors="replace").splitlines()
    except OSError:
        return []
    hosts: list[dict] = []
    current: list[dict] = []
    for raw in lines:
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        key, _, val = line.partition(" ")
        if "=" in key:
            key, _, val = line.partition("=")
        key, val = key.strip().lower(), val.strip()
        if key == "match":
            current = []
        elif key == "host":
            current = [{"alias": a, "host": a, "user": "", "port": "", "key_file": ""}
                       for a in val.split() if not any(ch in a for ch in "*?!")]
            hosts.extend(current)
        elif current and key in ("hostname", "user", "port", "identityfile"):
            for h in current:
                h[{"hostname": "host", "identityfile": "key_file"}.get(key, key)] = val
    return hosts


def ssh_session_command(h: dict, command: str = "") -> list[str]:
    """An interactive ssh command line for a host from any of the lists."""
    if h.get("alias"):
        args = ["ssh", h["alias"]]  # let ~/.ssh/config supply user, port, key and options
    else:
        args = ssh_base_args(h, batch=False) + [f"{h['user']}@{h['host']}" if h.get("user") else h["host"]]
    if command:
        args = args[:1] + ["-t"] + args[1:] + [command]
    return args


def ssh_base_args(h: dict, batch: bool = True) -> list[str]:
    args = ["ssh", "-p", str(h.get("port") or 22), "-o", "ConnectTimeout=10"]
    if batch:
        args += ["-o", "BatchMode=yes"]
    if h.get("key_file"):
        args += ["-i", os.path.expanduser(h["key_file"])]
    return args


def parse_networks(text: str) -> tuple[list[str], str]:
    """'192.168.1.0/24, 10.0.0.5' -> normalised networks, or an error message."""
    nets: list[str] = []
    for tok in re.split(r"[,\s]+", (text or "").strip()):
        if not tok:
            continue
        try:
            nets.append(str(ipaddress.ip_network(tok, strict=False)))
        except ValueError:
            return [], f"'{tok}' isn't an IP address or network (use forms like 10.0.0.5 or 192.168.1.0/24)."
    return list(dict.fromkeys(nets)), ""


def parse_user_list(text: str) -> tuple[list[str], str]:
    users = [u for u in re.split(r"[,\s]+", (text or "").strip()) if u]
    for u in users:
        if not re.fullmatch(r"[a-z_][a-z0-9_.-]*\$?", u, re.IGNORECASE):
            return [], f"'{u}' isn't a valid user name."
    return list(dict.fromkeys(users)), ""


def _ip_in_any(ip: str, nets: list[str]) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return any(addr in ipaddress.ip_network(n, strict=False) for n in nets)


# "Private" = addresses that can only come from a local/internal network. Loopback is never
# blocked (local tunnels and port forwards must keep working).
PRIVATE_NETS = ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10", "169.254.0.0/16",
                "fc00::/7", "fe80::/10"]
LOOPBACK_NETS = ["127.0.0.0/8", "::1/128"]
IP_BLOCK_MODES = [
    ("Don't block by category", "none"),
    ("Block all private / LAN addresses (except the allowed IPs below)", "private"),
    ("Block all public / internet addresses (except the allowed IPs below)", "public"),
    ("Block ALL addresses (except the allowed IPs below) — strict whitelist", "all"),
]


def ip_category_blocks(ip: str, mode: str) -> bool:
    """Would `ip` be caught by the blanket block `mode` (before exceptions)?"""
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    if _ip_in_any(ip, LOOPBACK_NETS):
        return False
    is_private = _ip_in_any(ip, PRIVATE_NETS)
    return {"all": True, "private": is_private, "public": not is_private}.get(mode, False)


def _migrate_hardening_opts(prev: dict) -> dict:
    """Saved settings from earlier versions used different keys."""
    if prev and "password" in prev and "ip_mode" not in prev:
        # Second version: an allow list meant "block every other address".
        return {**prev, "ip_mode": "all" if prev.get("allow_nets") else "none"}
    if not prev or "allow_users" in prev or "password" in prev:
        return prev or {}
    extras = bool(prev.get("extras"))
    return {
        "password": "no" if prev.get("disable_password") else "keep",
        "root": prev.get("root", "keep"),
        "allow_users": prev.get("users", []), "deny_users": [],
        "allow_nets": prev.get("nets", []), "deny_nets": prev.get("blocked", []),
        "ip_mode": "all" if prev.get("nets") else "none",
        "max_tries": extras, "grace": extras, "no_x11": extras,
        "include_me_user": True, "include_me_ip": True,
    }


def build_sshd_dropin(opts: dict, me_user: str, me_ip: str) -> tuple[str, list[str]]:
    """Make the drop-in text. Only options the user chose are written.

    Allow lists: sshd lets nobody else in once AllowUsers is set, so an IP whitelist also blocks
    every other address. Deny lists win over allow lists (block one PC inside an allowed network).
    """
    notes: list[str] = []
    mode = opts.get("ip_mode", "none")
    allow_users = list(opts.get("allow_users", []))
    allow_nets = list(opts.get("allow_nets", []))
    if allow_users and opts.get("include_me_user", True) and me_user and me_user not in allow_users:
        allow_users.append(me_user)
        notes.append(f"Your login user '{me_user}' is included in the allowed users.")
    if (mode != "none" and opts.get("include_me_ip", True) and me_ip and ip_category_blocks(me_ip, mode)
            and not _ip_in_any(me_ip, allow_nets)):
        allow_nets.append(str(ipaddress.ip_network(me_ip)))
        notes.append(f"Your current address {me_ip} is added to the allowed exceptions.")
    if mode == "all":
        notes.append("Every address that isn't an allowed exception is blocked (strict whitelist).")
    elif mode == "private":
        notes.append("Private / LAN addresses are blocked unless they're an allowed exception. "
                     "Loopback (127.0.0.1, ::1) is never blocked.")
    elif mode == "public":
        notes.append("Public / internet addresses are blocked unless they're an allowed exception. "
                     "Loopback (127.0.0.1, ::1) is never blocked.")

    lines = [
        "# Managed by backupmanager. Delete this file (or use 'Undo Hardening') to undo.",
        f"# Written {datetime.now():%Y-%m-%d %H:%M}",
    ]
    pw_nets = list(opts.get("pw_nets", []))
    if opts.get("password") in ("no", "except"):
        lines += ["PubkeyAuthentication yes", "PasswordAuthentication no", "KbdInteractiveAuthentication no"]
    if opts.get("password") == "except":
        notes.append("Password login is off, except from: " + ", ".join(pw_nets) + ". Everyone else needs a key.")
    if opts.get("root") in ("prohibit-password", "no"):
        lines.append(f"PermitRootLogin {opts['root']}")
    # "Block ALL except" is an allow list (sshd lets nobody else in once AllowUsers is set).
    if mode == "all" and allow_users:
        allow = [f"{u}@{n}" for u in allow_users for n in allow_nets + LOOPBACK_NETS]
    elif mode == "all":
        allow = [f"*@{n}" for n in allow_nets + LOOPBACK_NETS]
    else:
        allow = allow_users
    if allow:
        lines.append("AllowUsers " + " ".join(allow))
    # Private/public blankets are deny rules with the exceptions negated inside the same
    # pattern list (a separate allow rule couldn't override them: deny always wins in sshd).
    exceptions = [f"!{n}" for n in allow_nets]
    category = []
    if mode == "private":
        category = ["*@" + ",".join(PRIVATE_NETS + exceptions)]
    elif mode == "public":
        category = ["*@" + ",".join(["*"] + [f"!{n}" for n in PRIVATE_NETS + LOOPBACK_NETS] + exceptions)]
    deny = list(opts.get("deny_users", [])) + category + [f"*@{n}" for n in opts.get("deny_nets", [])]
    if deny:
        lines.append("DenyUsers " + " ".join(deny))
    if opts.get("max_tries"):
        lines.append("MaxAuthTries 3")
    if opts.get("grace"):
        lines.append("LoginGraceTime 30")
    if opts.get("no_x11"):
        lines.append("X11Forwarding no")
    if opts.get("password") == "except" and pw_nets:
        # A Match block must come after every global setting. "Match all" closes it, so any lines
        # that follow this file in sshd_config are global again.
        lines += [
            "",
            "# Password login is still allowed from these addresses:",
            "Match Address " + ",".join(pw_nets),
            "    PasswordAuthentication yes",
            "    KbdInteractiveAuthentication yes",
            "Match all",
        ]
    return "\n".join(lines) + "\n", notes


def password_exception_checks(opts: dict, user: str) -> list[str]:
    """sshd -T -C specs: one address inside the password exception list, one outside it."""
    nets = opts.get("pw_nets", [])
    if opts.get("password") != "except" or not nets:
        return []
    inside = []
    for n in nets[:2]:
        net = ipaddress.ip_network(n, strict=False)
        # hosts() is a generator for most networks but a plain list for /32 and /31, so wrap it.
        inside.append(str(next(iter(net.hosts()), net.network_address)))
    outside = next((c for c in ("198.51.100.7", "203.0.113.77", "192.0.2.33")
                    if not _ip_in_any(c, nets)), None)
    addrs = inside + ([outside] if outside else [])
    return [f"user={user},host={a},addr={a}" for a in addrs]


def hardening_lockout_problem(opts: dict, me_user: str, me_ip: str) -> str | None:
    """Return why these settings would lock out the current login, or None."""
    allow_users, allow_nets = opts.get("allow_users", []), opts.get("allow_nets", [])
    if me_user in opts.get("deny_users", []):
        return f"'{me_user}' is the user you're logged in as — blocking it would lock you out."
    if me_ip and _ip_in_any(me_ip, opts.get("deny_nets", [])):
        return f"Your own address {me_ip} is in the blocked list — that would lock you out."
    if allow_users and not opts.get("include_me_user", True) and me_user not in allow_users:
        return (f"The allowed users don't include '{me_user}', the user you're logged in as. Tick "
                "'Include my login user' or add it.")
    mode = opts.get("ip_mode", "none")
    if (mode != "none" and me_ip and ip_category_blocks(me_ip, mode) and not opts.get("include_me_ip", True)
            and not _ip_in_any(me_ip, allow_nets)):
        return (f"That block option would block your current address {me_ip}. Tick "
                "'Include my current address' or add it to the allowed exceptions.")
    if mode == "all" and not allow_nets and not (opts.get("include_me_ip", True) and me_ip):
        return "'Block ALL addresses' needs at least one allowed exception."
    if me_user == "root" and opts.get("root") == "no":
        return "You're logging in as root, so 'Never allow root' would lock you out. Set up a normal user first."
    return None


def hardening_is_empty(opts: dict) -> bool:
    return not (opts.get("password") in ("no", "except") or opts.get("root") in ("prohibit-password", "no")
                or opts.get("ip_mode", "none") != "none"
                or opts.get("allow_users") or opts.get("deny_users")
                or opts.get("deny_nets") or opts.get("max_tries") or opts.get("grace") or opts.get("no_x11"))


def parse_harden_status(text: str) -> dict:
    st: dict = {"openssh": "", "client_ip": "", "dropin": False, "include": None, "effective": {},
                "dropin_lines": [], "errors": [], "notes": [], "applied": False, "rollback": "", "removed": "",
                "checks": []}
    for raw in text.splitlines():
        line = raw.rstrip("\r")
        if line.startswith("OPENSSH="):
            st["openssh"] = line.split("=", 1)[1]
        elif line.startswith("CLIENT_IP="):
            st["client_ip"] = line.split("=", 1)[1].strip()
        elif line.startswith("DROPIN="):
            st["dropin"] = line.endswith("present")
        elif line.startswith("INCLUDE="):
            st["include"] = line.endswith("yes")
        elif line.startswith("DROPIN_LINE "):
            st["dropin_lines"].append(line[len("DROPIN_LINE "):])
        elif line.startswith("EFFECTIVE "):
            parts = line[len("EFFECTIVE "):].split(None, 1)
            if parts:
                st["effective"].setdefault(parts[0].lower(), []).append(parts[1] if len(parts) > 1 else "")
        elif line.startswith("ERROR:") or line.startswith("sudo:"):
            st["errors"].append(line)
        elif line.startswith("NOTE="):
            st["notes"].append(line.split("=", 1)[1])
        elif line.startswith("APPLIED=yes"):
            st["applied"] = True
        elif line.startswith("ROLLBACK="):
            st["rollback"] = line.split("=", 1)[1]
        elif line.startswith("CHECK "):
            m = re.search(r"addr=([^,\s]+).*passwordauthentication=(\S+)", line)
            if m:
                st["checks"].append({"addr": m.group(1), "password": m.group(2)})
        elif line.startswith("REMOVED="):
            st["removed"] = line.split("=", 1)[1]
    return st


def summarize_effective(st: dict) -> str:
    eff = st.get("effective", {})
    def one(k: str, default: str = "?") -> str:
        return (eff.get(k) or [default])[0]
    allow = " ".join(eff.get("allowusers", [])) or "anyone"
    deny = " ".join(eff.get("denyusers", [])) or "none"
    return (f"Password login: [bold]{one('passwordauthentication')}[/bold] · Root login: [bold]{one('permitrootlogin')}"
            f"[/bold] · Max tries: {one('maxauthtries')}\nAllowed: {allow}\nBlocked: {deny}")


# --- DISCOVERY OF EXISTING BACKUPS ON REMOTES / PATHS ---
DISCOVERY_INCLUDES = [
    "config", "keys/*", "README", "kopia.repository.f", "clonezilla-img",
    "*.tar", "*.tar.gz", "*.tgz", "*.tar.zst", "*.tar.xz", "*.tar.bz2", "*.tar.gpg", "*.tar.*.gpg",
]
TAR_NAME_RE = re.compile(r"^(?P<slug>[A-Za-z0-9_.-]+?)-\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}\.(tar|tgz)")


def rclone_remote_info() -> dict[str, dict]:
    if not shutil.which("rclone"):
        return {}
    try:
        res = subprocess.run(["rclone", "config", "dump"], capture_output=True, text=True, timeout=20)
        return json.loads(res.stdout) if res.returncode == 0 else {}
    except Exception:
        return {}


def rclone_config_path() -> str:
    try:
        res = subprocess.run(["rclone", "config", "file"], capture_output=True, text=True, timeout=10)
        for line in reversed(res.stdout.splitlines()):
            if line.strip().endswith(".conf"):
                return line.strip()
    except Exception:
        pass
    return str(HOME / ".config" / "rclone" / "rclone.conf")


def _rclone_head(path: str, nbytes: int = 400) -> str:
    try:
        res = subprocess.run(["rclone", "cat", "--head", str(nbytes), path],
                             capture_output=True, text=True, timeout=60)
        return res.stdout
    except Exception:
        return ""


LOCAL_SOURCE = "__local__"


def source_location(source: str, path: str) -> str:
    """Combine a scan source (LOCAL_SOURCE or 'remote:') with a folder path inside it."""
    path = (path or "").strip()
    if source == LOCAL_SOURCE:
        p = os.path.expanduser(path or "~")
        return p if os.path.isabs(p) else str(HOME / p)
    if is_rclone_remote(path):
        return path  # a full remote:path was typed; use it as-is
    return join_location(source, path.strip("/"))


def list_subfolders(source: str, path: str) -> tuple[list[str], str]:
    """Folder names directly inside `path` (local filesystem or an rclone remote)."""
    if source == LOCAL_SOURCE:
        try:
            names = [e.name for e in os.scandir(path or "/") if e.is_dir()]
        except OSError as e:
            return [], e.strerror or str(e)
    else:
        if not shutil.which("rclone"):
            return [], "rclone is not installed"
        try:
            res = subprocess.run(
                ["rclone", "lsf", "--dirs-only", "--max-depth", "1", source_location(source, path)],
                capture_output=True, text=True, timeout=120,
            )
        except subprocess.TimeoutExpired:
            return [], "listing timed out"
        if res.returncode != 0:
            return [], (res.stderr or "listing failed").strip().splitlines()[-1]
        names = [ln.strip().rstrip("/") for ln in res.stdout.splitlines() if ln.strip()]
    return sorted(names, key=lambda n: (n.startswith("."), n.lower())), ""


def parse_ssh_targets(text: str, default_user: str = "", default_port: str = "22") -> list[dict]:
    """'nas.local, pi@raspberrypi, root@10.0.0.5:2222' -> [{"user", "host", "port"}, ...]."""
    targets: list[dict] = []
    seen: set[tuple] = set()
    for token in re.split(r"[,\s]+", text.strip()):
        if not token:
            continue
        user, _, hostport = token.rpartition("@")
        host, port = hostport, default_port
        m = re.fullmatch(r"\[(.+)\](?::(\d+))?", hostport)  # [IPv6]:port
        if m:
            host, port = m.group(1), m.group(2) or default_port
        elif hostport.count(":") == 1:
            h, _, p = hostport.partition(":")
            if p.isdigit():
                host, port = h, p
        t = {"user": user or default_user, "host": host, "port": str(port)}
        key = (t["user"], t["host"], t["port"])
        if host and key not in seen:
            seen.add(key)
            targets.append(t)
    return targets


def format_ssh_target(t: dict) -> str:
    host = f"[{t['host']}]" if ":" in t["host"] else t["host"]
    port = f":{t['port']}" if str(t["port"]) != "22" else ""
    return f"{t['user']}@{host}{port}"


def default_remote_name(host: str, taken: set[str]) -> str:
    try:
        ipaddress.ip_address(host)
        base = "sftp-" + host.replace(".", "-").replace(":", "-")
    except ValueError:
        base = sanitize_slug(host.split(".")[0]) or "sftp"
    name, n = base, 2
    while name in taken:
        name = f"{base}-{n}"
        n += 1
    return name


def rclone_create_sftp_remote(name: str, host: str, user: str, port: str, key_file: str) -> tuple[bool, str]:
    """Create an SFTP remote non-interactively (rclone config create NAME sftp key=value ...)."""
    if not shutil.which("rclone"):
        return False, "rclone is not installed"
    cmd = ["rclone", "config", "create", name, "sftp", f"host={host}", f"user={user}", f"port={port}"]
    if key_file:
        cmd.append(f"key_file={os.path.expanduser(key_file)}")
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return False, "rclone config create timed out"
    if res.returncode != 0:
        return False, f"rclone config create failed: {(res.stderr or res.stdout).strip()}"
    return True, f"Created remote {name}:"


def borg_repo_for_location(loc: str, state: dict) -> tuple[str, str]:
    """Borg can't speak rclone: map a remote location to a mount path or ssh:// URL."""
    if not is_rclone_remote(loc):
        return loc, ""
    for m in state.get("mounts", []):
        mr = m.get("remote", "")
        if not mr:
            continue
        base = mr if mr.endswith(":") else mr.rstrip("/") + "/"
        if loc == mr or loc.startswith(base):
            rest = loc[len(mr):].lstrip("/")
            return str(Path(m["mount_point"]) / rest), f"via your mount at {m['mount_point']}"
    remote_name, _, path = loc.partition(":")
    info = rclone_remote_info().get(remote_name, {})
    if info.get("type") == "sftp" and info.get("host"):
        user = info.get("user") or os.environ.get("USER", "")
        port = info.get("port") or "22"
        url_path = path if path.startswith("/") else f"/~/{path}"
        return f"ssh://{user}@{info['host']}:{port}{url_path}", "via SSH (the server needs borg installed)"
    return "", "Borg can't read rclone remotes directly — add a Mount for this remote, then scan again"


DISCOVERY_TIMEOUT_SECONDS = 900


def discover_backups(
    location: str,
    state: dict,
    max_depth: int = 5,
    progress: dict | None = None,
    cancel: threading.Event | None = None,
) -> tuple[list[dict], str]:
    """Scan a remote/path for backup repositories.

    `progress` is a dict this function keeps updated (phase, files seen, last path, deadline)
    so the UI can render live feedback; `cancel` aborts the scan when set.
    """
    prog = progress if progress is not None else {}
    if not shutil.which("rclone"):
        return [], "rclone is not installed"
    cmd = ["rclone", "lsf", "-R", "--files-only", "--fast-list", "--max-depth", str(max_depth)]
    for pat in DISCOVERY_INCLUDES:
        cmd += ["--include", pat]
    cmd.append(location)

    prog.update({
        "phase": f"Listing {location}",
        "seen": 0,
        "last": "",
        "deadline": time.monotonic() + DISCOVERY_TIMEOUT_SECONDS,
    })
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    except OSError as e:
        return [], str(e)

    out_lines: list[str] = []
    err_chunks: list[str] = []

    def read_stdout() -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            out_lines.append(line)
            prog["seen"] = prog.get("seen", 0) + 1
            prog["last"] = line.strip()

    def read_stderr() -> None:
        assert proc.stderr is not None
        err_chunks.append(proc.stderr.read())

    readers = [threading.Thread(target=read_stdout, daemon=True), threading.Thread(target=read_stderr, daemon=True)]
    for t in readers:
        t.start()
    while proc.poll() is None:
        if cancel is not None and cancel.is_set():
            proc.kill()
            return [], "cancelled"
        if time.monotonic() > prog["deadline"]:
            proc.kill()
            return [], f"scan timed out after {DISCOVERY_TIMEOUT_SECONDS // 60} min (try a sub-path or a smaller depth)"
        time.sleep(0.2)
    for t in readers:
        t.join(timeout=5)
    stdout = "".join(out_lines)
    stderr = "".join(err_chunks)
    if proc.returncode != 0 and not stdout:
        return [], (stderr or "rclone lsf failed").strip().splitlines()[-1]

    files_by_dir: dict[str, set[str]] = {}
    keys_parents: set[str] = set()
    for line in stdout.splitlines():
        rel = line.strip()
        if not rel:
            continue
        d, _, name = rel.rpartition("/")
        files_by_dir.setdefault(d, set()).add(name)
        if d == "keys" or d.endswith("/keys"):
            keys_parents.add(d.rpartition("/")[0] if "/" in d else "")

    remote = is_rclone_remote(location)
    findings: list[dict] = []
    prog["phase"] = f"Identifying backups in {location} ({len(files_by_dir)} folder(s) to check)"
    for d, names in sorted(files_by_dir.items()):
        if cancel is not None and cancel.is_set():
            return findings, "cancelled"
        prog["last"] = d or location
        loc = join_location(location, d)
        default_name = sanitize_slug(Path(d).name if d else location.rstrip(":/").split(":")[-1].split("/")[-1]) or "imported"

        if "config" in names and d in keys_parents:
            findings.append({
                "tool": "restic", "location": loc, "detail": "Restic repository (config + keys/)",
                "import": {"name": default_name, "repo": f"rclone:{loc}" if remote else loc, "import_existing": True},
            })
        elif "config" in names and "README" in names:
            if "borg" in _rclone_head(join_location(loc, "README")).lower():
                repo, note = borg_repo_for_location(loc, state)
                findings.append({
                    "tool": "borg", "location": loc,
                    "detail": f"Borg repository{(' — ' + note) if note else ''}",
                    "import": {"name": default_name, "repo": repo, "import_existing": True} if repo else None,
                })

        if "kopia.repository.f" in names:
            findings.append({
                "tool": "kopia", "location": loc, "detail": "Kopia repository",
                "import": {"name": default_name, "repo": f"rclone:{loc}" if remote else loc, "import_existing": True},
            })

        if "clonezilla-img" in names:
            findings.append({
                "tool": "clonezilla", "location": loc,
                "detail": f"Clonezilla image '{Path(d).name or loc}'",
                "import": {"location": parent_location(loc)},
            })

        tar_groups: dict[str, list[str]] = {}
        foreign_tars = 0
        for n in names:
            if ".tar" not in n and not n.endswith(".tgz"):
                continue
            m = TAR_NAME_RE.match(n)
            if m:
                tar_groups.setdefault(m.group("slug"), []).append(n)
            else:
                foreign_tars += 1
        for slug, files in sorted(tar_groups.items()):
            newest = sorted(files)[-1]
            comp = next((c for c, (ext, _, _) in TAR_COMPRESSION.items() if ext and f".tar{ext}" in newest), "none")
            if newest.endswith(".tgz"):
                comp = "gzip"
            findings.append({
                "tool": "tar", "location": loc,
                "detail": f"{len(files)} '{slug}' archive(s), newest {newest}",
                "import": {"name": slug, "repo": loc, "compression": comp,
                           "encrypt": newest.endswith(".gpg"), "import_existing": True},
            })
        if foreign_tars:
            findings.append({
                "tool": "tar", "location": loc,
                "detail": f"{foreign_tars} other tar archive(s) (naming not from backupmanager — restore manually)",
                "import": None,
            })
    return findings, ""


def scan_clonezilla_location(loc: str) -> tuple[list[dict], str]:
    images: list[dict] = []
    if not is_rclone_remote(loc):
        base = Path(os.path.expanduser(loc))
        if not base.is_dir():
            return [], "folder does not exist"
        for marker in sorted(base.glob("*/clonezilla-img")):
            img = marker.parent
            detail = ""
            for f in ("disk", "parts"):
                if (img / f).exists():
                    detail = f"{f}: {(img / f).read_text(errors='replace').strip()}"
                    break
            images.append({"name": img.name, "location": loc, "detail": detail})
        return images, ""
    if not shutil.which("rclone"):
        return [], "rclone is not installed"
    res = subprocess.run(
        ["rclone", "lsf", "-R", "--files-only", "--max-depth", "2",
         "--include", "clonezilla-img", "--include", "disk", "--include", "parts", loc],
        capture_output=True, text=True, timeout=300,
    )
    if res.returncode != 0:
        return [], (res.stderr or "listing failed").strip().splitlines()[-1]
    by_dir: dict[str, set[str]] = {}
    for line in res.stdout.splitlines():
        d, _, name = line.strip().rpartition("/")
        by_dir.setdefault(d, set()).add(name)
    for d, names in sorted(by_dir.items()):
        if "clonezilla-img" not in names or not d:
            continue
        detail = ""
        for f in ("disk", "parts"):
            if f in names:
                detail = f"{f}: {_rclone_head(join_location(loc, f'{d}/{f}'), 200).strip()}"
                break
        images.append({"name": d, "location": loc, "detail": detail})
    return images, ""


# --- ZFS / BTRFS SNAPSHOT HELPERS ---
def _priv(cmd: list[str], ok_msg: str) -> tuple[bool, str]:
    res = _run_maybe_sudo(cmd)
    if res.returncode == 0:
        return True, ok_msg
    return False, f"{' '.join(cmd)} failed: {(res.stderr or res.stdout).strip()}"


def scan_zfs_snapshots() -> list[dict]:
    if not shutil.which("zfs"):
        return []
    res = subprocess.run(
        ["zfs", "list", "-H", "-t", "snapshot", "-o", "name,used,refer,creation", "-s", "creation"],
        capture_output=True, text=True,
    )
    snaps = []
    if res.returncode == 0:
        for line in res.stdout.splitlines():
            parts = line.split("\t")
            if len(parts) >= 4 and "@" in parts[0]:
                snaps.append({
                    "name": parts[0], "dataset": parts[0].split("@", 1)[0],
                    "used": parts[1], "refer": parts[2], "creation": parts[3],
                })
    return snaps


def zfs_snapshot_create(dataset: str, snap_name: str, recursive: bool) -> tuple[bool, str]:
    cmd = ["zfs", "snapshot"] + (["-r"] if recursive else []) + [f"{dataset}@{snap_name}"]
    return _priv(cmd, f"Created snapshot {dataset}@{snap_name}{' (recursive)' if recursive else ''}.")


def zfs_snapshot_destroy(snap: str) -> tuple[bool, str]:
    return _priv(["zfs", "destroy", snap], f"Destroyed {snap}.")


def zfs_snapshot_rollback(snap: str) -> tuple[bool, str]:
    return _priv(["zfs", "rollback", "-r", snap], f"Rolled back to {snap}.")


def zfs_snapshot_clone(snap: str, new_dataset: str) -> tuple[bool, str]:
    return _priv(["zfs", "clone", snap, new_dataset], f"Cloned {snap} to {new_dataset}.")


def scan_btrfs_snapshots(btrfs_mounts: list[dict]) -> list[dict]:
    snaps: list[dict] = []
    seen: set[str] = set()
    for bm in btrfs_mounts:
        if bm["device"] in seen:
            continue
        seen.add(bm["device"])
        res = _run_maybe_sudo(["btrfs", "subvolume", "list", "-s", bm["mountpoint"]])
        if res.returncode != 0:
            snaps.append({
                "error": True, "id": "-", "otime": "-", "root_mount": bm["mountpoint"], "device": bm["device"],
                "path": f"(listing needs root — click Refresh to authenticate: {(res.stderr or '').strip()[:50]})",
            })
            continue
        for line in res.stdout.splitlines():
            m_id = re.search(r"\bID\s+(\d+)", line)
            m_ot = re.search(r"\botime\s+(\S+\s+\S+)", line)
            m_p = re.search(r"\bpath\s+(.+)$", line)
            if m_id and m_p:
                path = m_p.group(1).strip()
                if path.startswith("<FS_TREE>/"):
                    path = path[len("<FS_TREE>/"):]
                snaps.append({
                    "id": m_id.group(1), "otime": m_ot.group(1) if m_ot else "-",
                    "path": path, "root_mount": bm["mountpoint"], "device": bm["device"], "mountpoint": "-",
                })
    return snaps


def btrfs_snapshot_create(source: str, dest_dir: str, name: str, readonly: bool) -> tuple[bool, str]:
    ok_dir, err = _mkdir_maybe_sudo(Path(dest_dir))
    if not ok_dir:
        return False, f"Cannot create {dest_dir}: {err}"
    target = str(Path(dest_dir) / name)
    cmd = ["btrfs", "subvolume", "snapshot"] + (["-r"] if readonly else []) + [source, target]
    return _priv(cmd, f"Created {'read-only ' if readonly else ''}snapshot {target}.")


def btrfs_subvol_delete(path: str) -> tuple[bool, str]:
    return _priv(["btrfs", "subvolume", "delete", path], f"Deleted {path}.")


def btrfs_snapshot_copy(snapshot: str, dest: str) -> tuple[bool, str]:
    ok_dir, err = _mkdir_maybe_sudo(Path(dest).parent)
    if not ok_dir:
        return False, err
    return _priv(["btrfs", "subvolume", "snapshot", snapshot, dest],
                 f"Created writable copy {dest} — swap it in when ready.")


# --- AUTOMATIC SNAPSHOT SCHEDULES (root systemd timers) ---
# Snapshots need root, so these run as system units. The script is installed root-owned
# under /usr/local/lib so a user-writable file is never executed as root.
ROOT_LIB_DIR = Path("/usr/local/lib/backupmanager")
_LEGACY_ROOT_LIB_DIR = Path("/usr/local/lib/rclone-tui")


def snapshot_unit_base(job: dict) -> str:
    """Timer/service name. Schedules created before the rename keep their original names."""
    return job.get("unit_base") or f"rclone-tui-snap-{job['name']}"


def _snapshot_lib_dir(base: str) -> Path:
    return _LEGACY_ROOT_LIB_DIR if base.startswith("rclone-tui-") else ROOT_LIB_DIR


def _sudo_install_file(content: str, dest: Path, mode: str) -> tuple[bool, str]:
    with tempfile.NamedTemporaryFile("w", delete=False) as tmp:
        tmp.write(content)
        tmp_path = tmp.name
    try:
        res = subprocess.run(
            ["sudo", "-n", "install", "-D", "-m", mode, "-o", "root", "-g", "root", tmp_path, str(dest)],
            capture_output=True, text=True,
        )
    finally:
        os.unlink(tmp_path)
    return res.returncode == 0, (res.stderr or res.stdout).strip()


def _snapshot_script(job: dict) -> str:
    slug = job["name"]
    keep = max(1, int(job.get("keep", 24)))
    if job["fs"] == "zfs":
        rflag = "-r" if job.get("recursive") else ""
        return f"""#!/bin/bash
# backupmanager automatic ZFS snapshot job: {slug}
set -o pipefail
DS="{_bash_dq(job['target'])}"
PREFIX="auto-{slug}-"
KEEP={keep}
SNAP="$DS@${{PREFIX}}$(date +%Y-%m-%d_%H%M%S)"
zfs snapshot {rflag} "$SNAP" || {{ echo "Snapshot of $DS failed"; exit 1; }}
echo "Created $SNAP"
mapfile -t SNAPS < <(zfs list -H -t snapshot -o name -s creation -d 1 "$DS" | grep -F "$DS@$PREFIX")
N=${{#SNAPS[@]}}
if (( N > KEEP )); then
    for S in "${{SNAPS[@]:0:N-KEEP}}"; do
        zfs destroy {rflag} "$S" && echo "Destroyed $S"
    done
fi
"""
    return f"""#!/bin/bash
# backupmanager automatic Btrfs snapshot job: {slug}
set -o pipefail
SRC="{_bash_dq(job['target'])}"
DEST="{_bash_dq(job['dest_dir'])}"
PREFIX="auto-{slug}-"
KEEP={keep}
mkdir -p "$DEST" || exit 1
NAME="${{PREFIX}}$(date +%Y-%m-%d_%H%M%S)"
btrfs subvolume snapshot -r "$SRC" "$DEST/$NAME" || {{ echo "Snapshot of $SRC failed"; exit 1; }}
mapfile -t SNAPS < <(find "$DEST" -mindepth 1 -maxdepth 1 -name "${{PREFIX}}*" -printf '%f\\n' | sort)
N=${{#SNAPS[@]}}
if (( N > KEEP )); then
    for S in "${{SNAPS[@]:0:N-KEEP}}"; do
        btrfs subvolume delete "$DEST/$S"
    done
fi
"""


def generate_snapshot_job(job: dict) -> tuple[bool, str]:
    job.setdefault("unit_base", f"backupmanager-snap-{job['name']}")
    base = snapshot_unit_base(job)
    script_dest = _snapshot_lib_dir(base) / f"{base}.sh"
    what = f"{job['fs'].upper()} snapshots of {job['target']}"
    steps = [
        (_snapshot_script(job), script_dest, "0755"),
        (f"""[Unit]
Description=backupmanager: {what}

[Service]
Type=oneshot
ExecStart={script_dest}
""", Path(f"/etc/systemd/system/{base}.service"), "0644"),
        (f"""[Unit]
Description=Schedule for backupmanager {what}

[Timer]
OnCalendar={job['schedule']}
Persistent=true
RandomizedDelaySec=1m

[Install]
WantedBy=timers.target
""", Path(f"/etc/systemd/system/{base}.timer"), "0644"),
    ]
    for content, dest, mode in steps:
        ok, err = _sudo_install_file(content, dest, mode)
        if not ok:
            return False, f"Could not install {dest}: {err}"
    subprocess.run(["sudo", "-n", "systemctl", "daemon-reload"], capture_output=True)
    res = subprocess.run(["sudo", "-n", "systemctl", "enable", "--now", f"{base}.timer"],
                         capture_output=True, text=True)
    if res.returncode != 0:
        return False, f"Installed, but enabling {base}.timer failed: {(res.stderr or res.stdout).strip()}"
    return True, f"Enabled {base}.timer ({job['schedule']}, keep {job.get('keep')})."


def remove_snapshot_job(job: dict) -> tuple[bool, str]:
    base = snapshot_unit_base(job)
    subprocess.run(["sudo", "-n", "systemctl", "disable", "--now", f"{base}.timer"], capture_output=True)
    res = subprocess.run(
        ["sudo", "-n", "rm", "-f", f"/etc/systemd/system/{base}.timer",
         f"/etc/systemd/system/{base}.service", str(_snapshot_lib_dir(base) / f"{base}.sh")],
        capture_output=True, text=True,
    )
    subprocess.run(["sudo", "-n", "systemctl", "daemon-reload"], capture_output=True)
    if res.returncode != 0:
        return False, (res.stderr or res.stdout).strip()
    return True, f"Removed {base} (existing snapshots were kept)."


# =========================================================================================
# --- CONFIG BACKUP & RESTORE (everything this tool creates or relies on) ---
# =========================================================================================
CFGBAK_FORMAT = 1
CFGBAK_PREFIX = "backupmanager-config-"
CFGBAK_DEFAULT_DIR = HOME / "backupmanager-config-backups"
CFGBAK_REFERENCE_DIR = HOME / "backupmanager-restored-reference"

# (id, label, restored automatically?)
CFGBAK_CATEGORIES: list[tuple[str, str]] = [
    ("app", "backupmanager settings & job list"),
    ("secrets", "Backup repository passwords (restic / borg / kopia keyfiles)"),
    ("kopia", "Kopia repository connection files"),
    ("rclone", "rclone remotes (rclone.conf)"),
    ("units", "systemd user units (mounts, sync daemon, backup timers)"),
    ("scripts", "Generated scripts in ~/scripts"),
    ("ssh", "SSH client config, known_hosts & authorized_keys"),
    ("sshkeys", "SSH key pairs (private keys!)"),
    ("system", "Snapshot schedules & system mount units (root files)"),
    ("reference", "/etc/fstab (saved for reference, never written back)"),
]
CFGBAK_CATEGORY_LABEL = dict(CFGBAK_CATEGORIES)
CFGBAK_SENSITIVE = {"secrets", "rclone", "sshkeys", "kopia"}
# Text files whose contents may hold the old home folder path (rewritten if the username changed).
CFGBAK_REMAP_CATS = {"app", "units", "scripts", "kopia", "ssh", "system", "rclone"}


def rclone_config_path() -> Path:
    if shutil.which("rclone"):
        try:
            res = subprocess.run(["rclone", "config", "file"], capture_output=True, text=True, timeout=10)
            for line in reversed(res.stdout.splitlines()):
                line = line.strip()
                if line.startswith("/"):
                    return Path(line)
        except Exception:
            pass
    env = os.environ.get("RCLONE_CONFIG")
    if env:
        return Path(env).expanduser()
    return HOME / ".config" / "rclone" / "rclone.conf"


def _portable_path(p: Path) -> str:
    """Home-relative paths are stored as ~/... so a restore works under another username."""
    try:
        return "~/" + str(p.relative_to(HOME))
    except ValueError:
        return str(p)


def _cfgbak_unit_enabled(unit: str, system: bool = False) -> str:
    cmd = ["systemctl"] + ([] if system else ["--user"]) + ["is-enabled", unit]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
        return (res.stdout.strip().splitlines() or ["unknown"])[0]
    except Exception:
        return "unknown"


def collect_config_files(state: dict, rclone_conf: Path | None = None) -> list[dict]:
    """Every file backupmanager created or depends on, grouped by category.

    Not included on purpose: the Python venv (rebuilt automatically), logs, bisync 'initialized'
    markers (rclone's own bisync listings live elsewhere, so a restored marker would make the
    first bisync fail instead of doing the needed --resync), and *.bak / *.tmp leftovers.
    """
    found: dict[str, dict] = {}

    def add(cat: str, p: Path, root: bool = False, unit: str | None = None) -> None:
        try:
            if not p.is_file():
                return
            st = p.stat()
        except OSError:
            return
        key = str(p)
        if key in found:
            return
        found[key] = {"cat": cat, "path": key, "size": st.st_size, "mode": st.st_mode & 0o7777,
                      "root": root, "unit": unit, "readable": os.access(p, os.R_OK)}

    skip_dirs = {"venv", "bisync-initialized", "__pycache__"}
    if CONFIG_DIR.is_dir():
        for dirpath, dirnames, filenames in os.walk(CONFIG_DIR):
            rel_parts = Path(dirpath).relative_to(CONFIG_DIR).parts
            dirnames[:] = [d for d in dirnames if d not in skip_dirs]
            for fn in filenames:
                if fn.endswith((".tmp", ".lock", ".log")) or fn.startswith("state.corrupt-") or ".bak-" in fn:
                    continue
                top = rel_parts[0] if rel_parts else ""
                cat = {"restic-secrets": "secrets", "kopia": "kopia"}.get(top, "app")
                if top == "" and fn.endswith(".pass"):
                    cat = "secrets"
                add(cat, Path(dirpath) / fn)

    add("rclone", rclone_conf or rclone_config_path())

    unit_patterns = ("rclone-mount-*.service", "rclone-sync.service", "rclone-copy*.service",
                     "rclone-copy*.timer", "*-backup-*.service", "*-backup-*.timer")
    if SYSTEMD_USER_DIR.is_dir():
        for pat in unit_patterns:
            for p in SYSTEMD_USER_DIR.glob(pat):
                add("units", p, unit=p.name)
    for m in state.get("mounts", []) + state.get("discovered_sync_units", []):
        up = m.get("unit_path")
        if not up:
            continue
        if m.get("scope", "user") == "system":
            add("system", Path(up), root=True, unit=Path(up).name)
        else:
            add("units", Path(up), unit=Path(up).name)

    if SCRIPTS_DIR.is_dir():
        for pat in ("rclone-*.sh", "*-backup-*.sh"):
            for p in SCRIPTS_DIR.glob(pat):
                add("scripts", p)
    for j in state.get("syncs", []):  # sync scripts can live in a folder of the user's choosing
        if j.get("script_path"):
            sp = Path(j["script_path"])
            add("system" if sp.parent in (ROOT_LIB_DIR, _LEGACY_ROOT_LIB_DIR) else "scripts", sp,
                root=sp.parent in (ROOT_LIB_DIR, _LEGACY_ROOT_LIB_DIR))

    for name in ("config", "known_hosts", "authorized_keys"):
        add("ssh", SSH_DIR / name)
    key_files: set[Path] = set()
    if SSH_DIR.is_dir():
        for pub in SSH_DIR.glob("*.pub"):
            key_files.add(pub)
            priv = pub.with_suffix("")
            if priv.exists():
                key_files.add(priv)
    for h in state.get("ssh_hosts", []):
        if h.get("key_file"):
            kp = Path(os.path.expanduser(h["key_file"]))
            key_files.update({kp, kp.with_name(kp.name + ".pub")})
    for kp in sorted(key_files):
        add("sshkeys", kp)

    sysd = Path("/etc/systemd/system")
    for prefix in ("backupmanager-snap-", "rclone-tui-snap-"):
        for ext in ("service", "timer"):
            for p in sysd.glob(f"{prefix}*.{ext}"):
                add("system", p, root=True, unit=p.name)
    for lib in (ROOT_LIB_DIR, _LEGACY_ROOT_LIB_DIR):
        if lib.is_dir():
            for p in lib.glob("*.sh"):
                add("system", p, root=True)
    add("reference", Path("/etc/fstab"), root=True)

    order = {c: i for i, (c, _) in enumerate(CFGBAK_CATEGORIES)}
    items = sorted(found.values(), key=lambda e: (order.get(e["cat"], 99), e["path"]))
    for e in items:
        if e["unit"]:
            e["enabled"] = _cfgbak_unit_enabled(e["unit"], system=e["root"])
    return items


def _read_file_bytes(path: str, root: bool) -> bytes:
    try:
        return Path(path).read_bytes()
    except PermissionError:
        if not root:
            raise
        res = subprocess.run(["sudo", "-n", "cat", path], capture_output=True)
        if res.returncode != 0:
            raise PermissionError(f"{path}: needs root to read ({res.stderr.decode(errors='replace').strip()})")
        return res.stdout


def _member_name(portable: str) -> str:
    if portable.startswith("~/"):
        return "files/home/" + portable[2:]
    return "files/root" + portable


def gpg_binary() -> str | None:
    return shutil.which("gpg") or shutil.which("gpg2")


def _gpg_run(args: list[str], passphrase: str) -> tuple[bool, str]:
    gpg = gpg_binary()
    if not gpg:
        return False, "gpg is not installed"
    with tempfile.TemporaryDirectory(prefix="bm-gpg-") as gh:
        # A throwaway GNUPGHOME: symmetric mode needs no keyring, and this avoids a gpg-agent
        # pinentry popping up over the TUI or caching the passphrase.
        os.chmod(gh, 0o700)
        res = subprocess.run(
            [gpg, "--homedir", gh, "--batch", "--yes", "--no-symkey-cache", "--pinentry-mode", "loopback",
             "--passphrase-fd", "0", *args],
            input=passphrase + "\n", capture_output=True, text=True,
        )
    if res.returncode != 0:
        err = (res.stderr or res.stdout).strip().splitlines()
        return False, (err[-1] if err else f"gpg exited {res.returncode}")
    return True, ""


def create_config_backup(entries: list[dict], cats: set[str], dest_dir: str, source: str,
                         passphrase: str = "", progress=None) -> tuple[bool, str, str]:
    """Write a .tar.gz (or .tar.gz.gpg) of the chosen categories. Returns (ok, message, final location)."""
    chosen = [e for e in entries if e["cat"] in cats]
    if not chosen:
        return False, "Nothing selected to back up.", ""
    host = re.sub(r"[^A-Za-z0-9.-]", "-", socket.gethostname() or "host")
    stamp = time.strftime("%Y%m%d-%H%M%S")
    name = f"{CFGBAK_PREFIX}{host}-{stamp}.tar.gz" + (".gpg" if passphrase else "")
    manifest = {
        "format": CFGBAK_FORMAT, "app_version": APP_VERSION, "created": time.strftime("%Y-%m-%d %H:%M:%S %z"),
        "hostname": socket.gethostname(), "user": os.environ.get("USER", ""), "home": str(HOME),
        "files": [], "skipped": [],
    }
    with tempfile.TemporaryDirectory(prefix="bm-cfgbak-") as td:
        os.chmod(td, 0o700)
        tar_path = Path(td) / "backup.tar.gz"
        with tarfile.open(tar_path, "w:gz") as tar:
            for i, e in enumerate(chosen):
                if progress:
                    progress(f"Reading {i + 1}/{len(chosen)}: {e['path']}")
                try:
                    data = _read_file_bytes(e["path"], e["root"])
                except Exception as ex:
                    manifest["skipped"].append({"path": e["path"], "error": str(ex)})
                    continue
                portable = _portable_path(Path(e["path"]))
                member = _member_name(portable)
                ti = tarfile.TarInfo(member)
                ti.size = len(data)
                ti.mode = 0o600
                ti.mtime = int(time.time())
                tar.addfile(ti, io.BytesIO(data))
                manifest["files"].append({
                    "cat": e["cat"], "path": portable, "member": member, "mode": e["mode"],
                    "sha256": hashlib.sha256(data).hexdigest(), "size": len(data), "root": e["root"],
                    "unit": e.get("unit"), "enabled": e.get("enabled"),
                })
            mbytes = json.dumps(manifest, indent=2).encode()
            ti = tarfile.TarInfo("manifest.json")
            ti.size = len(mbytes)
            ti.mode = 0o600
            ti.mtime = int(time.time())
            tar.addfile(ti, io.BytesIO(mbytes))
            readme = (
                "backupmanager configuration backup\n\n"
                "Restore with backupmanager: Logs & System -> Config Backup & Restore.\n"
                "manifest.json maps every file under files/ to its original location\n"
                "(files/home/... = your home folder, files/root/... = absolute system paths).\n"
            ).encode()
            ti = tarfile.TarInfo("README.txt")
            ti.size = len(readme)
            ti.mode = 0o644
            tar.addfile(ti, io.BytesIO(readme))

        final = tar_path
        if passphrase:
            if progress:
                progress("Encrypting with gpg (AES-256)…")
            enc = Path(td) / (name)
            ok, err = _gpg_run(["--symmetric", "--cipher-algo", "AES256", "-o", str(enc), str(tar_path)], passphrase)
            if not ok:
                return False, f"Encryption failed: {err}", ""
            final = enc

        n_ok, n_skip = len(manifest["files"]), len(manifest["skipped"])
        summary = f"{n_ok} file(s)" + (f", {n_skip} unreadable and skipped" if n_skip else "")
        if source == LOCAL_SOURCE:
            out_dir = Path(os.path.expanduser(dest_dir or str(CFGBAK_DEFAULT_DIR)))
            try:
                out_dir.mkdir(parents=True, exist_ok=True)
                dest = out_dir / name
                shutil.copyfile(final, dest)
                os.chmod(dest, 0o600)
            except OSError as ex:
                return False, f"Couldn't write to {out_dir}: {ex.strerror or ex}", ""
            return True, summary, str(dest)
        dest_loc = join_location(source_location(source, dest_dir), name)
        if progress:
            progress(f"Uploading to {dest_loc}…")
        res = subprocess.run(["rclone", "copyto", str(final), dest_loc], capture_output=True, text=True)
        if res.returncode != 0:
            return False, f"Upload failed: {(res.stderr or res.stdout).strip()[-300:]}", ""
        return True, summary, dest_loc


def list_config_backups(source: str, folder: str) -> tuple[list[dict], str]:
    """Config backup archives in a local folder or on a remote, newest first."""
    out: list[dict] = []
    if source == LOCAL_SOURCE:
        d = Path(os.path.expanduser(folder or str(CFGBAK_DEFAULT_DIR)))
        if not d.is_dir():
            return [], f"{d} doesn't exist yet"
        for p in d.iterdir():
            if p.name.startswith(CFGBAK_PREFIX) and p.name.endswith((".tar.gz", ".tar.gz.gpg")) and p.is_file():
                st = p.stat()
                out.append({"name": p.name, "location": str(p), "size": st.st_size,
                            "modified": time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime))})
    else:
        if not shutil.which("rclone"):
            return [], "rclone is not installed"
        loc = source_location(source, folder)
        try:
            res = subprocess.run(["rclone", "lsf", "--files-only", "--format", "pst", "--separator", "\t",
                                  "--include", f"{CFGBAK_PREFIX}*", loc],
                                 capture_output=True, text=True, timeout=120)
        except subprocess.TimeoutExpired:
            return [], "rclone timed out listing the folder"
        if res.returncode != 0:
            return [], (res.stderr or res.stdout).strip().splitlines()[-1:][0] if (res.stderr or res.stdout).strip() else "rclone lsf failed"
        for line in res.stdout.splitlines():
            parts = line.split("\t")
            if len(parts) < 3 or not parts[0].endswith((".tar.gz", ".tar.gz.gpg")):
                continue
            try:
                size = int(parts[1])
            except ValueError:
                size = 0
            out.append({"name": parts[0], "location": join_location(loc, parts[0]), "size": size,
                        "modified": parts[2][:16]})
    out.sort(key=lambda a: a["name"], reverse=True)  # names carry a sortable timestamp
    return out, ""


def fetch_config_backup(location: str, workdir: Path, passphrase: str = "") -> tuple[Path | None, str]:
    """Copy (if remote) and decrypt (if .gpg) an archive into workdir; returns the plain .tar.gz."""
    name = location.rstrip("/").rsplit("/", 1)[-1]
    local = Path(location)
    if is_rclone_remote(location):
        local = workdir / name
        res = subprocess.run(["rclone", "copyto", location, str(local)], capture_output=True, text=True)
        if res.returncode != 0:
            return None, f"Download failed: {(res.stderr or res.stdout).strip()[-300:]}"
    if not local.is_file():
        return None, f"{location} not found"
    if name.endswith(".gpg"):
        plain = workdir / name[:-4]
        ok, err = _gpg_run(["--decrypt", "-o", str(plain), str(local)], passphrase)
        if not ok:
            if "bad session key" in err.lower() or "decryption failed" in err.lower():
                return None, "Wrong passphrase (gpg couldn't decrypt the archive)."
            return None, f"Decryption failed: {err}"
        return plain, ""
    return local, ""


def read_config_backup(tar_path: Path) -> tuple[dict | None, dict[str, bytes], str]:
    """Manifest + file contents, each checked against its recorded SHA-256."""
    try:
        with tarfile.open(tar_path, "r:gz") as tar:
            mf = tar.extractfile("manifest.json")
            if mf is None:
                return None, {}, "manifest.json missing — not a backupmanager config backup"
            manifest = json.loads(mf.read())
            if manifest.get("format", 0) > CFGBAK_FORMAT:
                return None, {}, "This backup was made by a newer backupmanager; update the script first."
            blobs: dict[str, bytes] = {}
            for f in manifest.get("files", []):
                fh = tar.extractfile(f["member"])
                if fh is None:
                    return None, {}, f"{f['member']} missing from archive"
                data = fh.read()
                if hashlib.sha256(data).hexdigest() != f["sha256"]:
                    return None, {}, f"Checksum mismatch for {f['path']} — the archive is damaged."
                blobs[f["member"]] = data
    except (tarfile.TarError, OSError, json.JSONDecodeError, KeyError) as e:
        return None, {}, f"Couldn't read archive: {e}"
    return manifest, blobs, ""


def _cfgbak_allowed_dest(cat: str, dest: Path) -> bool:
    """Refuse to write anywhere a config backup has no business touching (crafted archives)."""
    if ".." in dest.parts or not dest.is_absolute():
        return False
    def under(base: Path) -> bool:
        try:
            dest.relative_to(base)
            return True
        except ValueError:
            return False
    if cat in ("app", "secrets", "kopia"):
        return under(CONFIG_DIR) and not under(CONFIG_DIR / "venv")
    if cat == "rclone":
        return under(HOME) and dest.name.endswith(".conf")
    if cat == "units":
        return dest.parent == SYSTEMD_USER_DIR and dest.suffix in (".service", ".timer")
    if cat == "scripts":
        if dest.parent == SCRIPTS_DIR and dest.suffix == ".sh":
            return True
        # per-job sync scripts may sit in a custom folder inside your home
        return dest.name.startswith("rclone-sync-") and dest.suffix == ".sh" and \
            str(dest).startswith(str(HOME).rstrip("/") + "/")
    if cat in ("ssh", "sshkeys"):
        return dest.parent == SSH_DIR
    if cat == "system":
        if dest.parent == Path("/etc/systemd/system") and dest.suffix in (".service", ".timer"):
            return True
        return dest.parent in (ROOT_LIB_DIR, _LEGACY_ROOT_LIB_DIR) and dest.suffix == ".sh"
    if cat == "reference":
        return True  # never written to its original path (goes to CFGBAK_REFERENCE_DIR)
    return False


def cfgbak_dest_for(entry: dict) -> Path:
    p = entry["path"]
    return HOME / p[2:] if p.startswith("~/") else Path(p)


def remap_home(data: bytes, old_home: str, new_home: str) -> bytes:
    if not old_home or old_home == new_home:
        return data
    return re.sub(re.escape(old_home.encode()) + rb"(?=[/\"'\s:]|$)", new_home.encode(), data)


def plan_config_restore(manifest: dict, blobs: dict[str, bytes]) -> list[dict]:
    """Per file: what restoring it would do (new / same / changed / refused)."""
    plan = []
    old_home = manifest.get("home", "")
    for f in manifest.get("files", []):
        dest = cfgbak_dest_for(f)
        data = blobs.get(f["member"], b"")
        if f["cat"] in CFGBAK_REMAP_CATS:
            data = remap_home(data, old_home, str(HOME))
        item = {**f, "dest": str(dest), "data": data}
        if f["cat"] == "reference":
            item["dest"] = str(CFGBAK_REFERENCE_DIR / (dest.name + ".from-backup"))
            item["status"] = "reference"
        elif not _cfgbak_allowed_dest(f["cat"], dest):
            item["status"] = "refused"
        else:
            try:
                cur = _read_file_bytes(str(dest), f.get("root", False)) if dest.exists() else None
            except Exception:
                cur = None
            item["status"] = "new" if cur is None and not dest.exists() else (
                "same" if cur == data else "changed")
        plan.append(item)
    return plan


def _sudo_install_bytes(data: bytes, dest: Path, mode: int, keep_bak: str = "") -> tuple[bool, str]:
    with tempfile.NamedTemporaryFile(delete=False) as tmp:
        tmp.write(data)
        tmp_path = tmp.name
    try:
        if keep_bak and dest.exists():
            subprocess.run(["sudo", "-n", "cp", "-p", str(dest), f"{dest}{keep_bak}"], capture_output=True)
        res = subprocess.run(
            ["sudo", "-n", "install", "-D", "-m", f"{mode:o}", "-o", "root", "-g", "root", tmp_path, str(dest)],
            capture_output=True, text=True,
        )
    finally:
        os.unlink(tmp_path)
    return res.returncode == 0, (res.stderr or res.stdout).strip()


def apply_config_restore(plan: list[dict], cats: set[str], keep_bak: bool, reenable: bool,
                         progress=None) -> dict:
    """Write the chosen categories back. Returns counts and per-file notes for the report."""
    rep = {"written": [], "same": 0, "refused": [], "failed": [], "baks": 0, "enabled": [],
           "enable_failed": [], "skipped_enable": [], "reference": []}
    suffix = ".bak-" + time.strftime("%Y%m%d-%H%M%S")
    user_units = system_units = False
    for i, it in enumerate(p for p in plan if p["cat"] in cats):
        if progress:
            progress(f"Restoring {i + 1}: {it['path']}")
        st = it["status"]
        dest = Path(it["dest"])
        if st == "refused":
            rep["refused"].append(it["path"])
            continue
        if st == "same":
            rep["same"] += 1
            continue
        try:
            if st == "reference":
                CFGBAK_REFERENCE_DIR.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(it["data"])
                rep["reference"].append(str(dest))
                continue
            if it.get("root"):
                ok, err = _sudo_install_bytes(it["data"], dest, it["mode"] or 0o644,
                                              suffix if keep_bak and st == "changed" else "")
                if not ok:
                    rep["failed"].append(f"{it['path']}: {err}")
                    continue
                system_units |= bool(it.get("unit"))
            else:
                if dest.parent == SSH_DIR or dest.parent.name in ("restic-secrets",):
                    dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                else:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                if keep_bak and st == "changed":
                    shutil.copy2(dest, dest.with_name(dest.name + suffix))
                    rep["baks"] += 1
                tmp = dest.with_name(f".{dest.name}.restore-tmp")
                fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(fd, "wb") as fh:
                    fh.write(it["data"])
                os.chmod(tmp, it["mode"] or 0o600)
                os.replace(tmp, dest)
                user_units |= bool(it.get("unit"))
            rep["written"].append(it["path"])
        except OSError as e:
            rep["failed"].append(f"{it['path']}: {e.strerror or e}")

    if user_units:
        run_systemctl_user("daemon-reload")
    if system_units:
        subprocess.run(["sudo", "-n", "systemctl", "daemon-reload"], capture_output=True)
    if reenable:
        engine_bins = {"restic-backup-": "restic", "borg-backup-": "borg", "kopia-backup-": "kopia",
                       "tar-backup-": "tar", "rclone-": "rclone"}
        for it in plan:
            if it["cat"] not in cats or not it.get("unit") or it.get("enabled") != "enabled":
                continue
            if it["path"] not in rep["written"] and it["status"] != "same":
                continue
            unit = it["unit"]
            need = next((b for pre, b in engine_bins.items() if unit.startswith(pre)), None)
            if need and not shutil.which(need):
                rep["skipped_enable"].append(f"{unit} (install {need} first)")
                continue
            if it.get("root"):
                res = subprocess.run(["sudo", "-n", "systemctl", "enable", "--now", unit],
                                     capture_output=True, text=True)
                ok, out = res.returncode == 0, (res.stderr or res.stdout).strip()
            else:
                ok, out = run_systemctl_user("enable", "--now", unit)
            (rep["enabled"] if ok else rep["enable_failed"]).append(unit if ok else f"{unit}: {out[-200:]}")
    return rep


# =========================================================================================
# --- SELF-UPDATE FROM GITHUB ---
# =========================================================================================
UPDATE_REPO = "sudoicezen/backupmanager"
UPDATE_BRANCH = "main"
UPDATE_SCRIPT_NAME = "backupmanager.py"
UPDATE_CHECK_INTERVAL = 20 * 3600  # automatic checks at most about once a day


def _update_url(path: str) -> str:
    return f"https://raw.githubusercontent.com/{UPDATE_REPO}/{UPDATE_BRANCH}/{path}"


def version_tuple(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", v or ""))


def _http_get(url: str, timeout: float = 15, max_bytes: int | None = None) -> bytes:
    headers = {"User-Agent": f"backupmanager/{APP_VERSION}", "Cache-Control": "no-cache"}
    if max_bytes:
        headers["Range"] = f"bytes=0-{max_bytes - 1}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read(max_bytes) if max_bytes else resp.read()


def _version_in(text: str) -> str:
    m = re.search(r'^APP_VERSION\s*=\s*"([^"]+)"', text, re.MULTILINE)
    return m.group(1) if m else ""


def changelog_since(readme: str, current: str) -> str:
    """The README's changelog entries for versions newer than `current`."""
    m = re.search(r"^## Changelog\s*$(.*?)(?=^## |\Z)", readme, re.MULTILINE | re.DOTALL)
    if not m:
        return ""
    cur = version_tuple(current)
    out: list[str] = []
    for block in re.split(r"(?=^### )", m.group(1), flags=re.MULTILINE):
        head = block.strip().splitlines()[0] if block.strip() else ""
        if not head.startswith("### "):
            continue
        versions = [version_tuple(v) for v in re.findall(r"\d{4}\.\d{2}\.\d{2}\.\d+", head)]
        if versions and max(versions) > cur:
            out.append(block.strip())
    return "\n\n".join(out)


def check_for_update() -> dict:
    """{'latest', 'newer', 'changelog', 'error'} — never raises."""
    result = {"latest": "", "newer": False, "changelog": "", "error": "", "unversioned": False}
    try:
        # The version line is near the top, so the first 16 KB is enough (no 600 KB download).
        head = _http_get(_update_url(UPDATE_SCRIPT_NAME), timeout=10, max_bytes=16384).decode("utf-8", "replace")
        latest = _version_in(head)
        if not latest:
            # Files from before version numbers existed: whatever is there is older than this copy.
            result["unversioned"] = True
            return result
        result["latest"] = latest
        result["newer"] = version_tuple(latest) > version_tuple(APP_VERSION)
        if result["newer"]:
            try:
                readme = _http_get(_update_url("README.md")).decode("utf-8", "replace")
                result["changelog"] = changelog_since(readme, APP_VERSION)
            except Exception:
                pass
    except Exception as e:
        result["error"] = getattr(e, "reason", None) and str(e.reason) or str(e)
    return result


def running_script_path() -> Path:
    return Path(os.path.abspath(sys.argv[0] if sys.argv and sys.argv[0].endswith(".py") else __file__))


def install_update(expected_version: str) -> tuple[bool, str, str]:
    """Download the newest script and swap it in. Returns (ok, message, backup path).

    The download must carry the expected version and compile as Python before anything on disk
    changes; the old script is kept next to it as <name>.bak-<old version>.
    """
    target = running_script_path()
    try:
        data = _http_get(_update_url(UPDATE_SCRIPT_NAME), timeout=60)
    except Exception as e:
        return False, f"Download failed: {getattr(e, 'reason', None) or e}", ""
    text = data.decode("utf-8", "replace")
    got = _version_in(text)
    if not got or (expected_version and got != expected_version):
        return False, f"The downloaded file reports version '{got or '?'}', expected {expected_version}.", ""
    try:
        compile(text, str(target), "exec")
    except SyntaxError as e:
        return False, f"The downloaded file isn't valid Python (line {e.lineno}); nothing was changed.", ""
    backup = target.with_name(f"{target.name}.bak-{APP_VERSION}")
    try:
        if not os.access(target.parent, os.W_OK) or not os.access(target, os.W_OK):
            fallback = HOME / "Downloads" / f"backupmanager-{got}.py"
            fallback.parent.mkdir(parents=True, exist_ok=True)
            fallback.write_bytes(data)
            fallback.chmod(0o755)
            return False, (f"{target} isn't writable by you, so the new version was saved to {fallback} — "
                           f"copy it over the old one (e.g. with sudo)."), ""
        shutil.copy2(target, backup)
        tmp = target.with_name(f".{target.name}.update-tmp")
        tmp.write_bytes(data)
        tmp.chmod(target.stat().st_mode & 0o777 or 0o755)
        os.replace(tmp, target)
    except OSError as e:
        return False, f"Couldn't replace {target}: {e.strerror or e}", ""
    return True, f"Updated {target.name} to {got}.", str(backup)


# --- MODALS ---
class ZfsCreateModal(ModalScreen[dict | None]):
    def __init__(self, pool_names: list[str]):
        super().__init__()
        self.pool_names = pool_names

    def compose(self) -> ComposeResult:
        with Container(id="modal-box-wide"):
            yield Label("⚡ Create ZFS Dataset or Zvol", classes="modal-title")
            yield Label("Full Dataset / Volume Name (e.g. tank/db or tank/vm-disk0):")
            default_prefix = f"{self.pool_names[0]}/" if self.pool_names else "tank/"
            yield Input(value=default_prefix, placeholder="tank/dataset-name", id="zfs-c-name")

            yield Label("Type:")
            yield Select(
                [
                    ("Filesystem Dataset (zfs create)", "filesystem"),
                    ("Block Volume / Zvol (zfs create -V)", "volume"),
                ],
                value="filesystem",
                allow_blank=False,
                id="zfs-c-type",
            )

            yield Label("Volume Size (required for Zvol, e.g. 20G, 500M):")
            yield Input(value="20G", placeholder="20G", id="zfs-c-size")

            yield Label("Mountpoint (for filesystem dataset, e.g. /mnt/db or 'none'):")
            yield Input(value="", placeholder="Default ZFS inheritance (leave blank)", id="zfs-c-mp")

            yield Label("Compression:")
            yield Select(
                [
                    ("lz4 (Fast, recommended)", "lz4"),
                    ("zstd (High ratio)", "zstd"),
                    ("off", "off"),
                    ("Inherit / Default", "default"),
                ],
                value="lz4",
                allow_blank=False,
                id="zfs-c-comp",
            )

            with Horizontal(classes="modal-buttons"):
                yield Button("Create", variant="success", id="create")
                yield Button("Cancel", id="cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "cancel":
            self.dismiss(None)
            return
        name = self.query_one("#zfs-c-name", Input).value.strip()
        kind_sel = self.query_one("#zfs-c-type", Select)
        kind = str(kind_sel.value) if kind_sel.value != Select.BLANK else "filesystem"
        size = self.query_one("#zfs-c-size", Input).value.strip()
        mp = self.query_one("#zfs-c-mp", Input).value.strip()
        comp_sel = self.query_one("#zfs-c-comp", Select)
        comp = str(comp_sel.value) if comp_sel.value != Select.BLANK else "lz4"
        if name:
            self.dismiss({
                "name": name,
                "kind": kind,
                "size": size,
                "mountpoint": mp,
                "compression": comp,
            })


class ZfsEditTuneModal(ModalScreen[dict | None]):
    # Properties that don't exist on zvols, and ones fixed at creation time.
    FILESYSTEM_ONLY = {"recordsize", "atime", "mountpoint"}
    READ_ONLY_AFTER_CREATE = {"volblocksize"}

    def __init__(self, dataset_name: str, current_props: dict[str, str], is_volume: bool = False):
        super().__init__()
        self.dataset_name = dataset_name
        self.current_props = current_props
        self.is_volume = is_volume

    def compose(self) -> ComposeResult:
        p = self.current_props
        preset_opts = [(v["label"], k) for k, v in ZFS_TUNING_PRESETS.items()]
        with Container(id="modal-box-wide"):
            yield Label(f"🛠️ Edit ZFS Properties & Tuning: {self.dataset_name}", classes="modal-title")

            yield Label("Performance Tuning Preset (populates fields below):")
            yield Select(preset_opts, prompt="Select workload preset...", allow_blank=True, id="zfs-preset")

            yield Label("Mountpoint (e.g. /mnt/postgres, /tank/data, or 'none'):")
            yield Input(value=p.get("mountpoint", ""), id="zfs-p-mp")

            with Horizontal(classes="form-row"):
                with Vertical(classes="form-col"):
                    yield Label("Recordsize (e.g. 16K, 128K, 1M):")
                    yield Input(value=p.get("recordsize", "128K"), id="zfs-p-recsize")
                with Vertical(classes="form-col"):
                    yield Label("Compression (lz4, zstd, off):")
                    yield Input(value=p.get("compression", "lz4"), id="zfs-p-comp")
                with Vertical(classes="form-col"):
                    yield Label("Atime (on / off):")
                    yield Input(value=p.get("atime", "on"), id="zfs-p-atime")

            with Horizontal(classes="form-row"):
                with Vertical(classes="form-col"):
                    yield Label("Logbias (latency / throughput):")
                    yield Input(value=p.get("logbias", "latency"), id="zfs-p-logbias")
                with Vertical(classes="form-col"):
                    yield Label("Custom Extra Property (e.g. volblocksize=16K or sync=always):")
                    yield Input(value="", placeholder="prop=value", id="zfs-p-extra")

            with Horizontal(classes="modal-buttons"):
                yield Button("Apply ZFS Settings", variant="primary", id="save")
                yield Button("Cancel", id="cancel")

    def on_select_changed(self, event: Select.Changed) -> None:
        if event.select.id == "zfs-preset" and event.value != Select.BLANK:
            preset = ZFS_TUNING_PRESETS.get(str(event.value))
            if preset:
                pr = preset["props"]
                if "recordsize" in pr:
                    self.query_one("#zfs-p-recsize", Input).value = pr["recordsize"]
                if "volblocksize" in pr:
                    self.query_one("#zfs-p-extra", Input).value = f"volblocksize={pr['volblocksize']}"
                if "compression" in pr:
                    self.query_one("#zfs-p-comp", Input).value = pr["compression"]
                if "atime" in pr:
                    self.query_one("#zfs-p-atime", Input).value = pr["atime"]
                if "logbias" in pr:
                    self.query_one("#zfs-p-logbias", Input).value = pr["logbias"]

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "cancel":
            self.dismiss(None)
            return

        candidates: dict[str, str] = {}
        mp = self.query_one("#zfs-p-mp", Input).value.strip()
        if mp:
            candidates["mountpoint"] = os.path.expanduser(mp) if mp != "none" else "none"
        candidates["recordsize"] = self.query_one("#zfs-p-recsize", Input).value.strip()
        candidates["compression"] = self.query_one("#zfs-p-comp", Input).value.strip()
        candidates["atime"] = self.query_one("#zfs-p-atime", Input).value.strip()
        candidates["logbias"] = self.query_one("#zfs-p-logbias", Input).value.strip()
        extra = self.query_one("#zfs-p-extra", Input).value.strip()
        if extra and "=" in extra:
            ek, ev = extra.split("=", 1)
            candidates[ek.strip()] = ev.strip()

        props: dict[str, str] = {}
        skipped: list[str] = []
        for k, v in candidates.items():
            if not v or v == "-" or v == self.current_props.get(k):
                continue  # unchanged or not applicable ("-" is what zfs reports for N/A)
            if self.is_volume and k in self.FILESYSTEM_ONLY:
                skipped.append(k)
                continue
            if k in self.READ_ONLY_AFTER_CREATE:
                skipped.append(f"{k} (fixed at creation)")
                continue
            props[k] = v
        if skipped:
            self.app.notify(f"Skipped: {', '.join(skipped)}", severity="warning")
        self.dismiss(props)


class BtrfsCreateSubvolModal(ModalScreen[dict | None]):
    def __init__(self, mount_roots: list[str]):
        super().__init__()
        self.mount_roots = mount_roots

    def compose(self) -> ComposeResult:
        default_root = self.mount_roots[0] if self.mount_roots else "/mnt/btrfs"
        with Container(id="modal-box-wide"):
            yield Label("🌿 Create Btrfs Subvolume", classes="modal-title")
            yield Label("Parent Btrfs Mount Root:")
            yield Input(value=default_root, id="bt-c-root")

            yield Label("Subvolume Name / Relative Path (e.g. @pgdata or apps/immich):")
            yield Input(value="", placeholder="@pgdata", id="bt-c-name")

            yield Label("Optional Mountpoint Path (mounts immediately after creation):")
            yield Input(value="", placeholder="/mnt/pgdata", id="bt-c-mp")

            with Horizontal(classes="modal-buttons"):
                yield Button("Create Subvolume", variant="success", id="create")
                yield Button("Cancel", id="cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "cancel":
            self.dismiss(None)
            return
        root = os.path.expanduser(self.query_one("#bt-c-root", Input).value.strip())
        name = self.query_one("#bt-c-name", Input).value.strip()
        mp = self.query_one("#bt-c-mp", Input).value.strip()
        if root and name:
            self.dismiss({
                "root": root,
                "name": name,
                "mountpoint": os.path.expanduser(mp) if mp else "",
            })


class BtrfsEditTuneModal(ModalScreen[dict | None]):
    def __init__(self, target_path: str):
        super().__init__()
        self.target_path = target_path

    def compose(self) -> ComposeResult:
        preset_opts = [(v["label"], k) for k, v in BTRFS_TUNING_PRESETS.items()]
        with Container(id="modal-box-wide"):
            yield Label(f"🛠️ Edit Btrfs Properties, Mountpoint & Tuning: {self.target_path}", classes="modal-title")

            yield Label("Workload Tuning Preset:")
            yield Select(preset_opts, prompt="Select workload preset...", allow_blank=True, id="bt-preset")

            yield Label("Btrfs Property (e.g. compression, ro, label):")
            yield Input(value="compression", id="bt-prop-key")

            yield Label("Property Value (e.g. zstd:3, lzo, zlib, true, false):")
            yield Input(value="zstd:3", id="bt-prop-val")

            yield Label("Mountpoint Path (leave blank to only apply property):")
            yield Input(value="", placeholder="/mnt/subvol-target", id="bt-mountpoint")

            yield Label("Mount Options (for mount/fstab):")
            yield Input(value="noatime,compress=zstd:3", id="bt-mount-opts")

            yield Checkbox("Persist mount entry in /etc/fstab", value=False, id="bt-fstab")
            yield Label("A backup copy is kept as /etc/fstab.bak.backupmanager.", classes="check-hint")

            with Horizontal(classes="modal-buttons"):
                yield Button("Apply Btrfs Settings", variant="primary", id="save")
                yield Button("Cancel", id="cancel")

    def on_select_changed(self, event: Select.Changed) -> None:
        if event.select.id == "bt-preset" and event.value != Select.BLANK:
            preset = BTRFS_TUNING_PRESETS.get(str(event.value))
            if preset:
                self.query_one("#bt-mount-opts", Input).value = preset["mount_opts"]
                pr = preset["props"]
                if "nodatacow" in pr:
                    self.query_one("#bt-prop-key", Input).value = "nodatacow"
                    self.query_one("#bt-prop-val", Input).value = "true"
                elif "compression" in pr:
                    self.query_one("#bt-prop-key", Input).value = "compression"
                    self.query_one("#bt-prop-val", Input).value = pr["compression"]

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "cancel":
            self.dismiss(None)
            return

        prop_key = self.query_one("#bt-prop-key", Input).value.strip()
        prop_val = self.query_one("#bt-prop-val", Input).value.strip()
        mp = self.query_one("#bt-mountpoint", Input).value.strip()
        m_opts = self.query_one("#bt-mount-opts", Input).value.strip() or "defaults"
        persist = self.query_one("#bt-fstab", Checkbox).value

        props: dict[str, str] = {}
        if prop_key and prop_val:
            props[prop_key] = prop_val

        self.dismiss({
            "props": props,
            "mountpoint": os.path.expanduser(mp) if mp else "",
            "mount_opts": m_opts,
            "persist_fstab": persist,
        })


class RemoteRemovalModal(ModalScreen[str | None]):
    def __init__(self, deps: dict):
        super().__init__()
        self.deps = deps
        self.remote = deps["remote"]
        self.mounts = deps["mounts"]
        self.syncs = deps["syncs"]
        self.restic = deps.get("restic", [])
        self.backups = deps.get("backups", [])

    def compose(self) -> ComposeResult:
        with Container(id="modal-box-wide"):
            yield Label(f"🗑️ Remove Rclone Remote: {self.remote}", classes="modal-title")
            yield Label(
                f"This will delete [bold]{self.remote}[/bold] from your rclone configuration (`rclone config delete`)."
            )

            if self.mounts or self.syncs or self.restic or self.backups:
                yield Label(
                    f"\n[bold yellow]⚠️ Found Dependent Configurations Using {self.remote}:[/bold yellow]"
                )
                if self.mounts:
                    yield Label(f"[bold]Systemd Mount Services ({len(self.mounts)}):[/bold]")
                    for m in self.mounts:
                        svc = m.get("unit_name") or f"rclone-mount-{m['name']}.service"
                        yield Label(f"  • {svc} ({m['remote']} → {m['mount_point']})")

                if self.syncs:
                    yield Label(f"\n[bold]Sync jobs using it ({len(self.syncs)}):[/bold]")
                    for _, s in self.syncs:
                        lbl = f"[{s['label']}] " if s.get("label") else ""
                        arrow = "↔" if s.get("mode") == "bisync" else "→"
                        yield Label(f"  • {lbl}{s['source']} {arrow} {s['dest']}")

                if self.restic:
                    yield Label(f"\n[bold]Restic Backup Jobs ({len(self.restic)}):[/bold]")
                    for rj in self.restic:
                        yield Label(f"  • restic-backup-{rj['name']} ({rj['source']} → {rj['repo']})")

                if self.backups:
                    yield Label(f"\n[bold]Kopia / Tar Backup Jobs ({len(self.backups)}):[/bold]")
                    for bj in self.backups:
                        yield Label(f"  • {backup_unit_base(bj['engine'], bj['name'])} ({bj['source']} → {bj['repo']})")

                yield Label(
                    "\nWould you also like to remove these dependent mount services, sync mappings, and Restic jobs?"
                )
            else:
                yield Label(
                    "\n[green]No mount services, sync mappings, or Restic jobs reference this remote.[/green]"
                )

            with Horizontal(classes="modal-buttons"):
                if self.mounts or self.syncs or self.restic or self.backups:
                    yield Button(
                        "Remove Remote + Clean Dependents",
                        variant="error",
                        id="remove-cascade",
                    )
                    yield Button(
                        "Remove Remote Only",
                        variant="warning",
                        id="remove-only",
                    )
                else:
                    yield Button("Confirm Remove Remote", variant="error", id="remove-only")
                yield Button("Cancel", id="cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "remove-cascade":
            self.dismiss("cascade")
        elif event.button.id == "remove-only":
            self.dismiss("only")
        else:
            self.dismiss(None)


class SshKeyWizardModal(ModalScreen[dict | None]):
    def __init__(self, existing_keys: list[dict], target: str = "", port: str = "22"):
        super().__init__()
        self.existing_keys = existing_keys
        self.target = target
        self.port = port

    def compose(self) -> ComposeResult:
        with Container(id="modal-box-wide"):
            yield Label("🔑 SSH Key & Remote Host Setup (for Rclone SFTP/SSH)", classes="modal-title")

            if self.existing_keys:
                yield Label(f"[bold green]✅ Found {len(self.existing_keys)} Local SSH Key Pair(s) in ~/.ssh:[/bold green]")
                options = [
                    (f"{k['name']} ({k['key_type']}) — {k['comment'] or k['pub_path']}", k["pub_path"])
                    for k in self.existing_keys
                ]
                yield Select(options, value=options[0][1], allow_blank=False, id="ssh-key-select")
                yield Checkbox(
                    "Generate a brand-new Ed25519 SSH key pair instead",
                    value=False,
                    id="ssh-gen-new",
                )
            else:
                yield Label(
                    "[bold yellow]⚠️ No SSH key pair found in ~/.ssh.[/bold yellow]\n"
                    "This wizard will generate a new Ed25519 key pair (`~/.ssh/id_ed25519`) first."
                )
                yield Checkbox(
                    "Generate new Ed25519 SSH key pair (~/.ssh/id_ed25519)",
                    value=True,
                    disabled=True,
                    id="ssh-gen-new",
                )

            yield Label("\nNew Key Filename (if generating new, inside ~/.ssh/):")
            yield Input(value="id_ed25519", placeholder="id_ed25519", id="ssh-key-name")

            yield Label("\nRemote SSH Target(s) — `user@host`, or several separated by commas "
                        "(`user@host:port` allowed; no user = your login name):")
            yield Input(value=self.target, placeholder="user@192.168.1.50", id="ssh-target")

            yield Label("Default SSH Port (for targets without :port):")
            yield Input(value=self.port, placeholder="22", id="ssh-port")

            yield Label("[dim]Once the key works you'll be asked whether to create an rclone remote for this host.[/dim]")

            with Horizontal(classes="modal-buttons"):
                yield Button("Run SSH Key Setup & Sync to Remote", variant="success", id="run-ssh")
                yield Button("Cancel", id="cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "cancel":
            self.dismiss(None)
            return

        gen_new = self.query_one("#ssh-gen-new", Checkbox).value
        key_name = self.query_one("#ssh-key-name", Input).value.strip() or "id_ed25519"
        target = self.query_one("#ssh-target", Input).value.strip()
        port = self.query_one("#ssh-port", Input).value.strip() or "22"

        selected_pub = ""
        if self.existing_keys and not gen_new:
            sel = self.query_one("#ssh-key-select", Select)
            if sel.value != Select.BLANK:
                selected_pub = str(sel.value)

        self.dismiss({
            "gen_new": gen_new,
            "key_name": key_name,
            "selected_pub": selected_pub,
            "target": target,
            "port": port,
        })


class ResticJobModal(ModalScreen[dict | None]):
    SCHEDULE_PRESETS = [
        ("Daily at 2:00 AM (*-*-* 02:00:00)", "*-*-* 02:00:00"),
        ("Hourly (hourly)", "hourly"),
        ("Every 6 Hours (*-*-* 00/6:00:00)", "*-*-* 00/6:00:00"),
        ("Weekly — Sunday 3:00 AM (Sun *-*-* 03:00:00)", "Sun *-*-* 03:00:00"),
        ("Manual Only (no systemd timer)", "manual"),
        ("Custom OnCalendar expression (edit below)", "CUSTOM"),
    ]

    def __init__(self, existing: dict | None = None, prefill: dict | None = None, notice: str = ""):
        super().__init__()
        self.existing = existing
        self.prefill = prefill
        self.notice = notice

    def compose(self) -> ComposeResult:
        j = self.prefill or self.existing or {}
        cur_sched = j.get("schedule", "*-*-* 02:00:00")
        preset_values = {val for _, val in self.SCHEDULE_PRESETS if val != "CUSTOM"}
        initial_preset = cur_sched if cur_sched in preset_values else "CUSTOM"

        with Container(id="modal-box-wide"):
            yield Label(
                f"🛡️ Edit Restic Backup Job: {j.get('name')}" if self.existing
                else ("📥 Import Existing Restic Repository" if self.prefill else "🛡️ Create Restic Backup Job & Schedule"),
                classes="modal-title",
            )
            if self.notice:
                yield Label(f"[bold red]⚠️ {self.notice}[/bold red]")

            yield Label("Job Slug (e.g. documents):")
            yield Input(value=j.get("name", ""), placeholder="documents", id="r-name", disabled=bool(self.existing))

            yield Label("Folders to back up (one per line — all go into the same snapshot):")
            yield TextArea("\n".join(job_sources(j)), id="r-src", classes="form-paths")
            with Horizontal(classes="toolbar"):
                yield Button("📂 Add Folder…", variant="primary", id="r-src-add")
                yield Label("[dim]Each folder needs its own .sync marker (ticked below).[/dim]", classes="inline-chk")

            yield Label("Restic Repository Path or Remote (local path, rclone:remote:path, or sftp:user@host:/path):")
            yield Input(
                value=j.get("repo", ""),
                placeholder="rclone:myremote:restic-repo",
                id="r-repo",
            )

            yield Label("Schedule Preset:")
            yield Select(
                self.SCHEDULE_PRESETS,
                value=initial_preset,
                allow_blank=False,
                id="r-sched-preset",
            )

            yield Label("Systemd OnCalendar Expression (or 'manual'):")
            yield Input(value=cur_sched, placeholder="*-*-* 02:00:00", id="r-sched-custom")

            with Horizontal(classes="form-row"):
                with Vertical(classes="form-col"):
                    yield Label("Keep Daily Snapshots:")
                    yield Input(value=str(j.get("keep_daily", 7)), id="r-daily")
                with Vertical(classes="form-col"):
                    yield Label("Keep Weekly Snapshots:")
                    yield Input(value=str(j.get("keep_weekly", 4)), id="r-weekly")
                with Vertical(classes="form-col"):
                    yield Label("Keep Monthly Snapshots:")
                    yield Input(value=str(j.get("keep_monthly", 6)), id="r-monthly")

            yield Label("Exclude Patterns (comma-separated, e.g. *.tmp,*.cache,node_modules):")
            yield Input(value=j.get("excludes", "*.tmp,*.part,*~"), id="r-excludes")

            yield Label("Repository Password File Path (leave blank to auto-generate in ~/.config/backupmanager/restic-secrets/):")
            yield Input(value=j.get("password_file", ""), placeholder="Auto-managed secure keyfile", id="r-passfile")

            yield Label("Repository Password (needed for an existing repository; blank = keep current, "
                        "or generate one for a brand-new repository):")
            yield Input(value="", password=True, placeholder="Leave blank unless setting a specific passphrase", id="r-rawpass")

            yield Checkbox(
                "Existing repository — import it",
                value=bool(j.get("import_existing")),
                id="r-import",
            )
            yield Label("[dim]   Never initialises a new repository; enter the repository's existing password above.[/dim]")
            yield Checkbox("Ensure a .sync safety marker exists in every source folder", value=True, id="r-marker")

            with Horizontal(classes="modal-buttons"):
                yield Button("Save & Initialize Backup Job", variant="success", id="save")
                yield Button("Cancel", id="cancel")

    def on_select_changed(self, event: Select.Changed) -> None:
        if event.select.id == "r-sched-preset" and event.value != Select.BLANK:
            val = str(event.value)
            if val != "CUSTOM":
                self.query_one("#r-sched-custom", Input).value = val

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if event.button.id == "cancel":
            self.dismiss(None)
            return
        if event.button.id == "r-src-add":
            add_folder_to_textarea(self, self.query_one("#r-src", TextArea))
            return
        if event.button.id != "save":
            return

        name = self.query_one("#r-name", Input).value.strip().replace(" ", "-")
        sources = parse_source_lines(self.query_one("#r-src", TextArea).text)
        problem = sources_problem(sources)
        if problem:
            self.app.notify(problem, severity="error", timeout=10)
            return
        source = sources[0]
        repo = self.query_one("#r-repo", Input).value.strip()
        if ":" not in repo:
            repo = os.path.expanduser(repo)
        schedule = self.query_one("#r-sched-custom", Input).value.strip() or "manual"
        excludes = self.query_one("#r-excludes", Input).value.strip()
        custom_pass_file = self.query_one("#r-passfile", Input).value.strip()
        raw_pass = self.query_one("#r-rawpass", Input).value
        create_marker = self.query_one("#r-marker", Checkbox).value
        import_existing = self.query_one("#r-import", Checkbox).value

        if import_existing and not raw_pass:
            pf = custom_pass_file or (self.existing or {}).get("password_file", "")
            if not pf or not Path(os.path.expanduser(pf)).exists():
                self.app.notify("Importing an existing repository needs its password (or an existing password file).",
                                severity="error", timeout=8)
                return

        try:
            keep_daily = int(self.query_one("#r-daily", Input).value.strip() or "7")
            keep_weekly = int(self.query_one("#r-weekly", Input).value.strip() or "4")
            keep_monthly = int(self.query_one("#r-monthly", Input).value.strip() or "6")
        except ValueError:
            keep_daily, keep_weekly, keep_monthly = 7, 4, 6

        if name and source and repo:
            self.dismiss({
                "name": name,
                "source": source,
                "sources": sources,
                "repo": repo,
                "schedule": schedule,
                "keep_daily": keep_daily,
                "keep_weekly": keep_weekly,
                "keep_monthly": keep_monthly,
                "excludes": excludes,
                "custom_pass_file": custom_pass_file,
                "raw_pass": raw_pass,
                "create_marker": create_marker,
                "import_existing": import_existing,
            })


class ResticDestinationsModal(ModalScreen[dict | None]):
    """Lists a backup job's destinations (Restic/Borg/Kopia repositories or Tar folders/remotes).

    Returns {"action": "add"} / {"action": "remove", "index": i}.
    """

    def __init__(self, job: dict, kind: str = "restic"):
        super().__init__()
        self.job = job
        self.kind = kind
        self.repos = restic_repos(job)

    def compose(self) -> ComposeResult:
        with Container(id="modal-box-wide"):
            yield Label(f"🗂️ Backup Destinations — {self.job['name']}", classes="modal-title")
            if self.kind == "tar":
                yield Label("Every run writes a fresh archive of the same folders to each destination below, one "
                            "after another, and keeps the last N archives in each. One that fails doesn't stop the "
                            "others. The first one is the job's main destination (change it with Edit).")
            else:
                yield Label("Every run backs the same folders up to each repository below, one after another. "
                            "Each repository keeps its own password and its own history; one that fails doesn't "
                            "stop the others. The first one is the job's main repository (change it with Edit).")
            yield DataTable(id="rd-table")
            with Horizontal(classes="modal-buttons"):
                yield Button("+ Add Destination…", variant="success", id="rd-add")
                yield Button("- Remove Selected", variant="error", id="rd-remove")
                yield Button("Close", id="rd-close")

    def on_mount(self) -> None:
        t = self.query_one("#rd-table", DataTable)
        t.add_columns("#", "Repository", "Type", "Password file")
        t.cursor_type = "row"
        for i, r in enumerate(self.repos):
            kind = "main" if i == 0 else "extra"
            if self.kind != "tar":
                kind += " · existing" if r.get("import_existing") else " · created by this job"
            t.add_row(str(i + 1), r["repo"], kind, r.get("password_file") or "-")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        bid = event.button.id
        if bid == "rd-add":
            self.dismiss({"action": "add"})
        elif bid == "rd-remove":
            row = self.query_one("#rd-table", DataTable).cursor_row
            if row is None or row < 1 or row >= len(self.repos):
                self.app.notify("Select an extra destination (row 2 or later) — the main repository is changed "
                                "with Edit.", severity="warning")
                return
            self.dismiss({"action": "remove", "index": row})
        else:
            self.dismiss(None)



# --- PER-PAGE HELP (❓ Help button / F1) ---
VIEW_HELP: dict[str, str] = {
    "view-home": """
# Welcome to Backup Manager

Backup Manager sets up and runs **rclone** (cloud storage, mounts, syncs), **encrypted backups**
(Restic, Borg, Kopia, Tar, Clonezilla), **filesystem snapshots** (ZFS, Btrfs) and **SSH** access —
all from one place, without writing scripts or systemd units by hand.

## Getting around
- **☰ Menu** (or `m`): pick a category, then a utility. The coloured box in the top bar shows
  where you are.
- **❓ Help** (or `F1`): explains the page you're on.
- **Dependency button** (top bar): green when every tool this page needs is installed; it flashes
  red/yellow when something is missing — click it to see what and install it.
- `r` refreshes, `q` quits, `Esc` leaves a text box.

## A typical first run
1. **Rclone → Remotes & Discovery**: press *Launch 'rclone config' Wizard* to add your cloud
   accounts (or set up an SFTP host under **SSH** first).
2. **Rclone → Systemd Mounts** or **Real-Time Sync & Jobs** to use those remotes.
3. **Encrypted Backups** to back folders up on a schedule.
4. **Logs & System → Config Backup & Restore** to save all of this somewhere safe.

## Safety
Syncs and backups only run when a `.sync` marker file exists in the folders involved, so an
unmounted drive can't wipe your copies. Destructive actions always ask first.
""",
    "view-remotes": """
# Rclone: Remotes & Discovery

Your rclone **remotes** (cloud accounts, SFTP servers, …) and what uses each of them.

- **Launch 'rclone config' Wizard** — rclone's own interactive setup to add/edit remotes. When it
  finishes you're offered a scan for existing backups on any new remote.
- **🗂️ Mount Selected Remote…** / **🔁 Sync Selected Remote…** — start a mount or a sync job for
  the highlighted remote; you type the path inside it.
- **🔎 Find Backups on Selected Remote…** — opens *Find Existing Backups* for this remote.
- **Remove Selected Remote** — deletes it from rclone's config, optionally with every mount, sync
  and backup job that uses it.
- **Scan Existing Mount & Sync Services** — imports rclone mounts and syncs you created by hand.
- The **Used In** column shows how many mounts/syncs/backups depend on each remote.
""",
    "view-mounts": """
# Rclone: Systemd Mounts

Makes a remote appear as a normal folder, kept running by a systemd **user** service
(`rclone-mount-<name>.service`) that starts at login and restarts if it crashes.

1. **+ Add Mount** — pick the remote, type the folder inside it (or Browse), choose the local
   mount point, and pick a **performance preset** for what's stored there (large media, music &
   photos, documents, many small files). Every value stays editable.
2. Save — the service is created, enabled and started. If it fails, its journal is shown.

Other buttons: **Edit & Optimize** (with an audit of recommended settings), **Start / Restart**,
**Stop**, **Remove**, **Scan & Fix Stale Mounts** (cleans up "transport endpoint is not connected"),
and **Inspect Crash Reasons**.

Each mount needs its own service name and its own empty mount point.
""",
    "view-syncs": """
# Rclone: Real-Time Sync & Jobs

**Sync jobs** keep two locations in step. Each side can be a local folder or any rclone remote.

- **Modes:** One-Way (Path 2 becomes a copy of Path 1), Two-Way (changes either side go to the
  other), Copy (adds/updates, never deletes).
- **When it runs:** manually (▶ Sync Selected Now), automatically when files change (watch Path 1,
  Path 2 or both, with your own delay), or on a schedule from your or root's crontab.
- **Safety:** a job only runs when the `.sync` marker exists on **both** sides — the editor can
  create them, and *🧷 Create Missing .sync Markers* fixes any gaps. Syncs that would loop through a
  mount of the same remote are refused.
- **Last Run** shows what each job did last; **Status** shows its service/cron state.
- **Rebuild Two-Way Baseline** is a repair tool — it restores files missing on either side, so
  recent deletions come back. Use it only when the log asks for `--resync`.
- **Copy Files…** does a one-off copy between any two places.

The table at the bottom shows rclone transfers running right now (speed, ETA), which you can stop.
""",
    "view-settings": """
# Rclone: Global Sync Settings

Defaults for every sync job (each job can override the timing ones in its editor):

- **Discord webhook** — failure, missing-marker and completion notifications.
- **Wait after the last local change** — how long a folder must be quiet before syncing.
- **Sync anyway after** — upper limit while files keep changing.
- **Remote check interval** — how often watched remote sides are checked.
- **Max concurrent rclone jobs** — shared by all jobs.
- **Folder for generated sync scripts** — where `rclone-sync-<job>.sh` files go.

**Save & Regenerate** rewrites every job's script and restarts real-time jobs.
""",
    "view-ssh": """
# SSH: Keys, Hosts & Network Scan

Sets up passwordless SSH logins (used by rclone SFTP remotes, Borg over `ssh://` and Restic `sftp:`).

1. **🔍 Scan Network for SSH Hosts…** — finds SSH servers on your network; tick one or several.
   Or **🔑 Set Up Key on a Host…** to type one in.
2. You log in once with the host's password; your public key is installed and a key login is
   tested. You're then offered an rclone SFTP remote for the host.

Also here: generate or copy keys, **Test Connection**, **Open SSH Session**, **Forget Host**, and
**🛡️ Harden SSH on Selected Host** — key-only login (optionally with password exceptions for given
addresses), root-login rules, allowed/blocked users and IP ranges. Changes are checked with
`sshd -t`, rolled back automatically if a fresh login fails, and can be undone with one click.
""",
    "view-ssh-connect": """
# SSH: Open a Session

Opens a normal interactive SSH session in this terminal.

- The list combines hosts set up in Backup Manager, rclone SFTP remotes and named hosts from
  `~/.ssh/config` (those connect with that file's settings).
- **Connect** (or Enter on a row). Type `exit` or press Ctrl+D to come back.
- **Run a command instead of a shell** — e.g. `htop` or `sudo apt update`.
- **Connect to Another Host…** — any `user@host[:port]`.
- **📋 Copy ssh Command** — the exact command line for use elsewhere.
""",
    "view-restic": """
# Restic: Backups & Schedules

Encrypted, deduplicated snapshots of one or more folders, on a systemd timer.

1. **+ Add Restic Backup Job** — folders to back up (one per line, or 📂 Add Folder), the
   repository (`rclone:remote:path`, `sftp:user@host:/path` or a local path), schedule, retention
   and excludes. For an **existing** repository tick *Existing repository* and give its password —
   it's checked before saving and never re-initialised.
2. **🗂️ Destinations…** — back the same folders up to more repositories too (each with its own
   password). One failing doesn't stop the others.

**Backup Now**, **View Snapshots**, **Restore…** (into a new, empty folder), **Prune Now** and
**Enable / Toggle Timer** act on the selected job. Each source folder needs a `.sync` marker.
""",
    "view-borg": """
# Borg: Backups & Schedules

Encrypted, deduplicated, compressed archives (Borg 1.2–1.4), on a systemd timer.

- **+ Add Borg Job** — folders, repository (local path or `ssh://user@host/path`), schedule,
  daily/weekly/monthly retention, excludes. Existing repositories are checked and imported, never
  re-initialised.
- **🗂️ Destinations…** — more repositories for the same folders.
- **Backup Now**, **List Archives**, **Restore…**, **Prune Now**, **Toggle Timer**.

Borg can't write to rclone remotes directly — mount the remote first (Rclone → Systemd Mounts)
and use the mount path, or use SSH.
""",
    "view-kopia": """
# Kopia: Backups & Schedules

Encrypted, deduplicated snapshots with per-folder policies, on a systemd timer.

- **+ Add Kopia Job** — folders, repository (local path or `rclone:remote:path`), schedule,
  retention, excludes. Existing repositories are checked and connected, never re-created.
- **🗂️ Destinations…** — more repositories for the same folders (each keeps its own connection).
- **Backup Now**, **List Snapshots**, **Restore…**, **Prune Now** (expire + maintenance),
  **Toggle Timer**.
""",
    "view-tar": """
# Tar: Archive Backups

Plain `.tar` archives (zstd/gzip/xz/bzip2, optionally gpg-encrypted) — readable anywhere without
special tools.

- **+ Add Tar Job** — folders, destination folder or rclone remote, compression, encryption,
  how many archives to keep, schedule.
- **🗂️ Destinations…** — write a fresh archive to more folders/remotes on each run.
- **Backup Now**, **List Archives**, **Restore…**, **Prune Now**, **Toggle Timer**.

Every run makes a complete new archive, so tar uses more space than Restic/Borg/Kopia.
""",
    "view-clonezilla": """
# Clonezilla: Disk Images

Finds Clonezilla disk images and launches Clonezilla to make or restore them.

- **+ Add Image Location** — a local folder or rclone remote that holds (or will hold) images.
- **Rescan Images** lists what's there.
- **💽 Launch Clonezilla on Selected Location** mounts the location at `/home/partimag` and starts Clonezilla.

Clonezilla can't image the disk you're running from — use Clonezilla Live for that. Restoring
overwrites the target disk completely.
""",
    "view-discover": """
# Find Existing Backups

Scans a remote or local folder for backups you already have — Restic, Borg and Kopia
repositories, Clonezilla images and tar archives — so you can use them here.

1. Pick the **source** (local disk or a remote) and a **folder** (type or 📂 Browse).
2. **Depth** = how many folder levels to search. Press **🔎 Scan** (it shows progress; Cancel any time).
3. Select a result and **Import Selected** — as a new job, or as an extra destination of an
   existing job.
""",
    "view-zfs": """
# ZFS: Pools, Datasets & Volumes

Shows your pools and datasets/zvols with their key properties.

- **+ Create Dataset / Zvol** — with optional tuning presets.
- **Edit Properties / Mountpoint / Tune** — compression, recordsize, atime, mountpoint, …
- **SQL OLTP Tune Preset** — settings suited to databases.

Changes run with `sudo`; you'll be asked for your password in the terminal.
""",
    "view-zfs-snap": """
# ZFS: Snapshots & Schedules

- **+ Take Snapshot**, **Rollback to Selected** (lists the newer snapshots it will destroy first),
  **Clone to Dataset**, **Send to File / Remote**, **- Delete Selected**.
- **+ Add Schedule** creates a root systemd timer (`backupmanager-snap-*`) that snapshots a dataset
  automatically and keeps the newest N; **Run Now** runs it immediately.
""",
    "view-btrfs": """
# Btrfs: Subvolumes & Mounts

Lists Btrfs filesystems and subvolumes.

- **+ Create Subvolume**, **Edit Properties / Mountpoint / Tune** (compression, nodatacow, …),
  **SQL OLTP Tune Preset**.
- Mount a subvolume somewhere, optionally adding it to `/etc/fstab` (a backup copy is kept).

Changes run with `sudo`; you'll be asked for your password in the terminal.
""",
    "view-btrfs-snap": """
# Btrfs: Snapshots & Schedules

- **+ Take Snapshot** (read-only by default — required for Send), **Restore as Writable Copy**,
  **Send to File / Remote**, **- Delete Selected**.
- **+ Add Schedule** creates a root systemd timer that snapshots a subvolume automatically and keeps
  the newest N; **Run Now** runs it immediately.
""",
    "view-logs": """
# Live Service & Sync Logs

Live output from the mount, sync and backup services (journald) plus the sync log files.

- Pick **All** or a single service in the dropdown.
- **Select & Copy Mode** switches to a selectable text view; **Copy Errors** / **Copy Last 50**
  copy straight to the clipboard.
- **Pause Stream** freezes the view; **Clear** empties it.
""",
    "view-cfgbak": """
# Config Backup & Restore

Saves everything Backup Manager set up — settings and jobs, repository passwords, `rclone.conf`,
generated services and scripts, SSH config and keys, snapshot timers — into one archive, and puts
it back after reinstalling your OS or moving to a new computer.

- **Back up:** choose a local folder/USB drive or a remote, tick what to include, and set a
  passphrase (strongly recommended — the archive holds passwords and private keys).
- **Restore:** pick the folder, **List Backups in Folder**, select one, **Restore**. You'll see
  which files are new or would replace something (replaced files are kept as `.bak-<date>`);
  services and timers are turned back on and missing tools are offered for install.
- After a reinstall, copy the archive over (or reconnect its remote once with `rclone config`).
""",
    "view-updates": """
# Check for Updates

Looks for a newer `backupmanager.py` on GitHub (sudoicezen/backupmanager).

- **Check Now**; when there's a newer version you'll see what's new, then **Download & Install**.
  The current file is kept as `backupmanager.py.bak-<version>` and the app restarts.
- **Skip This Version** hides that version's reminder.
- Automatic checks happen at start-up at most once a day; untick the box to turn them off.
""",
}


def help_for(view_id: str) -> str:
    return VIEW_HELP.get(view_id, "# Help\n\nNo help has been written for this page yet.").strip()


class HelpModal(ModalScreen[None]):
    BINDINGS = [Binding("escape", "close", "Close"), Binding("f1", "close", "Close", show=False)]

    def __init__(self, view_id: str):
        super().__init__()
        self.view_id = view_id

    def compose(self) -> ComposeResult:
        with Container(id="modal-box-wide", classes="help-box"):
            yield Label(f"❓ Help — {nav_location(self.view_id)}", classes="modal-title")
            with Vertical(id="help-scroll"):
                yield Markdown(help_for(self.view_id))
            with Horizontal(classes="modal-buttons"):
                yield Button("Close", variant="primary", id="help-close")

    def action_close(self) -> None:
        self.dismiss(None)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.dismiss(None)


def _textual_version() -> str:
    try:
        from importlib.metadata import version
        return version("textual")
    except Exception:
        return "unknown"


def about_markdown() -> str:
    py = ".".join(str(x) for x in sys.version_info[:3])
    lines = [
        "# Backup Manager",
        "",
        "A terminal app for rclone remotes, mounts and syncs, encrypted backups (Restic, Borg, Kopia, Tar, "
        "Clonezilla), ZFS/Btrfs snapshots and SSH access.",
        "",
        f"- **Version:** {APP_VERSION}",
        f"- **Project:** https://github.com/{UPDATE_REPO}",
        f"- **Running from:** `{running_script_path()}`",
        f"- **Python:** {py}  ·  **Textual:** {_textual_version()}",
        f"- **Settings & jobs:** `{CONFIG_DIR}`",
        f"- **Generated scripts:** `{SCRIPTS_DIR}`  ·  **Logs:** `{SCRIPTS_DIR / 'logs'}`",
        f"- **systemd user units:** `{SYSTEMD_USER_DIR}`",
        "",
        "## License",
        "",
        "MIT License — Copyright (c) 2026 sudoicezen.",
        "",
        "Permission is hereby granted, free of charge, to any person obtaining a copy of this software and "
        "associated documentation files (the \"Software\"), to deal in the Software without restriction, "
        "including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, "
        "and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, "
        "subject to the following conditions:",
        "",
        "The above copyright notice and this permission notice shall be included in all copies or substantial "
        "portions of the Software.",
        "",
        "THE SOFTWARE IS PROVIDED \"AS IS\", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT "
        "LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO "
        "EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER "
        "IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR "
        "THE USE OR OTHER DEALINGS IN THE SOFTWARE.",
        "",
        "## Built with",
        "",
        "[Textual](https://textual.textualize.io/) (MIT) for the interface. It drives tools you install "
        "separately, each under its own license: rclone (MIT), restic (BSD-2-Clause), Borg (BSD-3-Clause), "
        "Kopia (Apache-2.0), Clonezilla (GPL-2.0), OpenZFS (CDDL), btrfs-progs (GPL-2.0), OpenSSH (BSD), "
        "GnuPG (GPL-3.0), inotify-tools (GPL-2.0).",
    ]
    return "\n".join(lines)


class AboutModal(ModalScreen[str | None]):
    BINDINGS = [Binding("escape", "close", "Close")]

    def compose(self) -> ComposeResult:
        with Container(id="modal-box-wide", classes="help-box"):
            yield Label("ℹ️ About Backup Manager", classes="modal-title")
            with Vertical(id="help-scroll"):
                yield Markdown(about_markdown())
            with Horizontal(classes="modal-buttons"):
                yield Button("⬆ Check for Updates", variant="success", id="about-updates")
                yield Button("📋 Copy Version Info", id="about-copy")
                yield Button("Close", variant="primary", id="about-close")

    def action_close(self) -> None:
        self.dismiss(None)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        bid = event.button.id
        if bid == "about-updates":
            self.dismiss("updates")
        elif bid == "about-copy":
            info = (f"backupmanager {APP_VERSION} · Python {'.'.join(map(str, sys.version_info[:3]))} · "
                    f"Textual {_textual_version()} · {platform_summary()}")
            self.app.copy_to_clipboard(info)
            backend, verified = write_system_clipboard(info)
            self.app.notify(clipboard_result_message("the version info", backend, verified)[0], timeout=6)
        else:
            self.dismiss(None)


def platform_summary() -> str:
    try:
        txt = Path("/etc/os-release").read_text()
        m = re.search(r'^PRETTY_NAME="?([^"\n]+)', txt, re.MULTILINE)
        if m:
            return m.group(1)
    except OSError:
        pass
    return sys.platform


def short_tool_label(cat_label: str, label: str) -> str:
    """'Rclone: Systemd Mounts' under the Rclone category reads better as 'Systemd Mounts'."""
    return label[len(cat_label) + 2:] if label.startswith(f"{cat_label}: ") else label


NAV_MENU_BUTTON = "☰ Menu  (m)"


def nav_location(view_id: str) -> str:
    """'Rclone › Systemd Mounts' — shown next to the Menu button."""
    cat = VIEW_TO_CATEGORY.get(view_id, "")
    cat_label = dict((c, l) for l, c in MENU_CATEGORIES).get(cat, "")
    tool_label = dict((v, l) for l, v in CATEGORY_UTILITIES.get(cat, [])).get(view_id, view_id)
    return f"{cat_label} › {short_tool_label(cat_label, tool_label)}"



# --- THEMES ---
# Colour themes registered with Textual. The Windows 95/98 one also switches on extra styling
# (bevelled buttons, sunken fields, navy title bars) via the App class "-win95".
CUSTOM_THEMES: list[dict] = [
    {"name": "win95", "label": "Windows 95 / 98", "dark": False,
     "primary": "#000080", "secondary": "#808080", "accent": "#000080", "foreground": "#000000",
     "background": "#008080", "surface": "#c0c0c0", "panel": "#c0c0c0", "boost": "#dfdfdf",
     "success": "#008000", "warning": "#808000", "error": "#800000",
     "variables": {"footer-background": "#c0c0c0", "footer-foreground": "#000000",
                   "footer-key-foreground": "#000080", "footer-description-foreground": "#000000",
                   "block-cursor-background": "#000080", "block-cursor-foreground": "#ffffff",
                   "input-selection-background": "#000080 60%", "scrollbar": "#808080",
                   "scrollbar-background": "#dfdfdf"}},
    {"name": "dos-blue", "label": "DOS / Norton Commander", "dark": True,
     "primary": "#00aaaa", "secondary": "#aaaaaa", "accent": "#ffff55", "foreground": "#ffffff",
     "background": "#0000aa", "surface": "#0000aa", "panel": "#000080", "boost": "#0000cc",
     "success": "#55ff55", "warning": "#ffff55", "error": "#ff5555",
     "variables": {"block-cursor-background": "#00aaaa", "block-cursor-foreground": "#000000",
                   "footer-background": "#00aaaa", "footer-foreground": "#000000",
                   "footer-key-foreground": "#ffffff"}},
    {"name": "amber", "label": "Amber Terminal", "dark": True,
     "primary": "#ffb000", "secondary": "#cc8c00", "accent": "#ffcc33", "foreground": "#ffb000",
     "background": "#000000", "surface": "#0d0900", "panel": "#1a1200", "boost": "#261a00",
     "success": "#ffb000", "warning": "#ffcc33", "error": "#ff6600"},
    {"name": "phosphor", "label": "Green Phosphor", "dark": True,
     "primary": "#33ff33", "secondary": "#22aa22", "accent": "#66ff66", "foreground": "#33ff33",
     "background": "#000000", "surface": "#001a00", "panel": "#002600", "boost": "#003300",
     "success": "#33ff33", "warning": "#ccff33", "error": "#ff5533"},
]
CUSTOM_THEME_NAMES = {t["name"] for t in CUSTOM_THEMES}
# Textual's own themes worth offering (only those present in the installed Textual are shown).
BUILTIN_THEME_LABELS: list[tuple[str, str]] = [
    ("textual-dark", "Default (dark)"),
    ("textual-light", "Default (light)"),
    ("nord", "Nord"),
    ("dracula", "Dracula"),
    ("gruvbox", "Gruvbox"),
    ("tokyo-night", "Tokyo Night"),
    ("catppuccin-mocha", "Catppuccin Mocha"),
    ("monokai", "Monokai"),
    ("solarized-light", "Solarized Light"),
]


def make_custom_themes() -> list:
    if Theme is None:
        return []
    out = []
    for t in CUSTOM_THEMES:
        kwargs = {k: v for k, v in t.items() if k not in ("label",)}
        try:
            out.append(Theme(**kwargs))
        except TypeError:
            kwargs.pop("variables", None)
            kwargs.pop("boost", None)
            out.append(Theme(**kwargs))
    return out


class ThemeItem(Button):
    """A theme in the picker; hovering or moving onto it previews the theme."""

    def __init__(self, label: str, name: str, current: bool):
        super().__init__(("● " if current else "  ") + label, classes="nav-tool theme-item")
        self.theme_name = name

    def on_enter(self, event: events.Enter) -> None:
        self.screen.preview(self.theme_name)

    def on_focus(self, event: events.Focus) -> None:
        self.screen.preview(self.theme_name)


class ThemePickerModal(ModalScreen[str | None]):
    """Pick a theme with live preview; Esc puts the old one back."""

    BINDINGS = [
        Binding("escape", "cancel", "Cancel"),
        Binding("down", "app.focus_next", "Next", show=False),
        Binding("up", "app.focus_previous", "Previous", show=False),
    ]

    def __init__(self, choices: list[tuple[str, str]], current: str):
        super().__init__()
        self.choices = choices
        self.original = current

    def compose(self) -> ComposeResult:
        with Container(id="modal-box"):
            yield Label("🎨 Choose a Theme", classes="modal-title")
            yield Label("Move over a theme to preview it · Enter or click to keep it · Esc to cancel.",
                        classes="hint")
            with Vertical(id="theme-list"):
                for name, label in self.choices:
                    yield ThemeItem(label, name, name == self.original)

    def on_mount(self) -> None:
        cur = next((b for b in self.query(ThemeItem) if b.theme_name == self.original), None)
        if cur:
            cur.focus()

    def preview(self, name: str) -> None:
        self.app.bm_apply_theme(name, save=False)

    def action_cancel(self) -> None:
        self.app.bm_apply_theme(self.original, save=False)
        self.dismiss(None)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if isinstance(event.button, ThemeItem):
            self.dismiss(event.button.theme_name)


class NavCategoryItem(Button):
    """A category in the main menu: hovering, focusing or clicking it shows its utilities."""

    def __init__(self, label: str, cat_id: str):
        super().__init__(f"{label}  ›", id=f"navcat-{cat_id}", classes="nav-cat")
        self.cat_id = cat_id

    def on_enter(self, event: events.Enter) -> None:
        self.screen.show_category(self.cat_id)

    def on_focus(self, event: events.Focus) -> None:
        self.screen.show_category(self.cat_id)


class NavToolItem(Button):
    """A utility in the main menu; choosing it opens that page."""

    def __init__(self, label: str, view_id: str, current: bool):
        super().__init__(("● " if current else "  ") + label, classes="nav-tool")
        self.view_id = view_id


class NavMenuModal(ModalScreen[str | None]):
    """One menu instead of two dropdowns: categories on the left, the hovered one's utilities on the right."""

    BINDINGS = [
        Binding("escape", "close", "Close"),
        Binding("down", "app.focus_next", "Next", show=False),
        Binding("up", "app.focus_previous", "Previous", show=False),
        Binding("right", "into_tools", "Utilities", show=False),
        Binding("left", "back_to_categories", "Categories", show=False),
    ]

    def __init__(self, current_view: str):
        super().__init__()
        self.current_view = current_view
        self.current_cat = VIEW_TO_CATEGORY.get(current_view, MENU_CATEGORIES[0][1])
        self.shown_cat = ""

    def compose(self) -> ComposeResult:
        with Horizontal(id="nav-menu-box"):
            with Vertical(id="nav-menu-cats"):
                for label, cat_id in MENU_CATEGORIES:
                    yield NavCategoryItem(label, cat_id)
            with Vertical(id="nav-menu-tools"):
                for cat_label, cat_id in MENU_CATEGORIES:
                    with Vertical(id=f"navtools-{cat_id}", classes="nav-tools-group hidden"):
                        for label, view_id in CATEGORY_UTILITIES[cat_id]:
                            yield NavToolItem(short_tool_label(cat_label, label), view_id,
                                              view_id == self.current_view)

    def on_mount(self) -> None:
        self.show_category(self.current_cat)
        cur = next((b for b in self.query(NavToolItem) if b.view_id == self.current_view), None)
        if cur:
            cur.focus()

    def show_category(self, cat_id: str) -> None:
        if cat_id == self.shown_cat:
            return
        self.shown_cat = cat_id
        for g in self.query(".nav-tools-group"):
            g.set_class(g.id != f"navtools-{cat_id}", "hidden")
        for c in self.query(NavCategoryItem):
            c.set_class(c.cat_id == cat_id, "nav-active")

    def _tools_of_shown(self) -> list:
        return list(self.query_one(f"#navtools-{self.shown_cat}").query(NavToolItem))

    def action_into_tools(self) -> None:
        tools = self._tools_of_shown()
        if tools:
            tools[0].focus()

    def action_back_to_categories(self) -> None:
        self.query_one(f"#navcat-{self.shown_cat}", NavCategoryItem).focus()

    def action_close(self) -> None:
        self.dismiss(None)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        b = event.button
        if isinstance(b, NavToolItem):
            self.dismiss(b.view_id)
        elif isinstance(b, NavCategoryItem):
            self.show_category(b.cat_id)
            self.action_into_tools()

    def on_click(self, event: events.Click) -> None:
        # A click on the dimmed background (outside the menu) closes it.
        try:
            widget, _ = self.get_widget_at(event.screen_x, event.screen_y)
        except Exception:
            return
        if widget is self:
            self.dismiss(None)


class ResticSnapshotsModal(ModalScreen[None]):
    def __init__(self, job_name: str, output_text: str):
        super().__init__()
        self.job_name = job_name
        self.output_text = output_text

    def compose(self) -> ComposeResult:
        with Container(id="modal-box-wide"):
            yield Label(f"📦 {self.job_name}", classes="modal-title")
            yield TextArea(self.output_text, read_only=True, id="snap-text")
            with Horizontal(classes="modal-buttons"):
                yield Button("Close", variant="primary", id="close")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(None)


class MountCrashDiagnosisModal(ModalScreen[None]):
    def __init__(self, diag: dict):
        super().__init__()
        self.diag = diag
        self.causes = diag.get("causes", [])
        self.evidence = diag.get("evidence", [])

    def compose(self) -> ComposeResult:
        with Container(id="modal-box-wide"):
            yield Label("🔬 Mount Crash & Stale Endpoint Root-Cause Analysis", classes="modal-title")

            if self.causes:
                for c in self.causes:
                    yield Label(f"[bold yellow]• {c['title']}[/bold yellow]")
                    yield Label(f"  [white]Why it happened:[/white] {c['detail']}")
                    yield Label(f"  [green]How it's prevented:[/green] {c['prevention']}\n")
            else:
                yield Label(
                    "[bold green]No recent crash signatures found in journald or dmesg.[/bold green]\n"
                    "[dim]Common causes of stale FUSE mounts include ungraceful restarts while files are open, "
                    "duplicate system vs. user mount units, or network drops during active transfers.[/dim]\n"
                )

            if self.evidence:
                yield Label("[bold cyan]Recent Error / Kernel Evidence:[/bold cyan]")
                for line in self.evidence:
                    safe = line.replace("[", "\\[")
                    yield Label(f"  [dim]{safe}[/dim]")

            with Horizontal(classes="modal-buttons"):
                yield Button("Close", variant="primary", id="close")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(None)


class StaleMountsModal(ModalScreen[str | None]):
    def __init__(self, report: dict):
        super().__init__()
        self.report = report
        self.issues = report.get("issues", [])
        self.sys_units = report.get("conflicting_system_units", [])
        self.active_fuse = report.get("active_fuse", [])

    def compose(self) -> ComposeResult:
        with Container(id="modal-box-wide"):
            yield Label("🩺 Stale & Conflicting Mount Diagnostics", classes="modal-title")

            if self.active_fuse:
                yield Label(f"[bold]Active /proc/mounts Rclone Entries ({len(self.active_fuse)}):[/bold]")
                for item in self.active_fuse:
                    health, detail = check_mount_point_health(item["mount_point"])
                    badge = "[green]OK[/green]" if health == "healthy" else f"[bold red]{detail}[/bold red]"
                    yield Label(f"  • {item['source']} → {item['mount_point']} ({badge})")
            else:
                yield Label("[dim]No active fuse.rclone entries found in /proc/mounts.[/dim]")

            yield Label("")
            if self.sys_units:
                yield Label(
                    f"[bold yellow]⚠️ Conflicting System-Level Units ({len(self.sys_units)}):[/bold yellow]"
                )
                for su in self.sys_units:
                    yield Label(f"  • /etc/systemd/system/{su} (active — blocks user mount services)")

            if self.issues:
                yield Label(
                    f"\n[bold red]🔍 Found {len(self.issues)} Stale / Blocking Mount Issue(s):[/bold red]"
                )
                for iss in self.issues:
                    yield Label(
                        f"  • [bold]{iss['mount_point']}[/bold] [{iss['category']}]: {iss['detail']}"
                    )
            elif not self.sys_units:
                yield Label(
                    "[bold green]✅ All mount endpoints are healthy with zero stale or duplicate mounts.[/bold green]"
                )

            with Horizontal(classes="modal-buttons"):
                if self.issues or self.sys_units:
                    yield Button(
                        "✨ Clean Stale Mounts & Restart Services",
                        variant="success",
                        id="fix-mounts",
                    )
                yield Button("Close", id="close")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "fix-mounts":
            self.dismiss("fix")
        else:
            self.dismiss(None)


class DependencyModal(ModalScreen[list[str] | None]):
    def __init__(
        self,
        missing: list[dict],
        pm_name: str | None,
        install_prefix: list[str],
        context_label: str = "",
        outdated: list[dict] | None = None,
        env_problems: list[str] | None = None,
    ):
        super().__init__()
        self.missing = missing
        self.pm_name = pm_name
        self.install_prefix = install_prefix
        self.context_label = context_label
        self.outdated = outdated or []
        self.env_problems = env_problems or []
        self.packages = list(dict.fromkeys(m["package"] for m in missing))

    def compose(self) -> ComposeResult:
        title = (
            f"⚠️ Dependency Check: {self.context_label}"
            if self.context_label
            else "⚠️ Missing System Dependencies Detected"
        )
        with Container(id="modal-box-wide"):
            yield Label(title, classes="modal-title")

            if not (self.missing or self.outdated or self.env_problems):
                yield Label("[bold green]✅ Everything this page needs is installed.[/bold green]")

            if self.missing:
                yield Label("[bold]Missing tools:[/bold]")
                for item in self.missing:
                    bins = ", ".join(item.get("missing_bins") or []) or item["id"]
                    yield Label(
                        f"  • [bold]{item['id']}[/bold] (missing: {bins}; pkg: [cyan]{item['package']}[/cyan]) — {item['purpose']}"
                    )
                    if item.get("pm_note"):
                        yield Label(f"      [yellow]Note:[/yellow] {item['pm_note']}")

            if self.outdated:
                yield Label("\n[bold]Installed, but an unsupported version:[/bold]")
                for item in self.outdated:
                    yield Label(
                        f"  • [bold]{item['id']}[/bold] {item['version']} (need {item['min_version']}) — {item['purpose']}"
                    )
                    if item.get("upgrade_hint"):
                        yield Label(f"      Distro packages are often older. Upgrade with: [yellow]{item['upgrade_hint']}[/yellow]")

            if self.env_problems:
                yield Label("\n[bold]System checks:[/bold]")
                for prob in self.env_problems:
                    yield Label(f"  • {prob}")

            if self.missing and self.pm_name:
                yield Label(f"\nDetected package manager: [bold green]{self.pm_name}[/bold green]")
                yield Label("Command that 'Install Missing Packages' will run:")
                # A wrapping, selectable box: long commands were clipped when shown in a Label.
                yield TextArea(self._command_text(), read_only=True, soft_wrap=True,
                               show_line_numbers=False, id="dep-cmd")
            elif self.missing:
                yield Label(
                    "\n[bold red]No supported package manager detected (apt/dnf/pacman/zypper/apk).[/bold red]\n"
                    "Please install the packages above manually."
                )

            with Horizontal(classes="modal-buttons"):
                if self.missing and self.pm_name:
                    yield Button("Install Missing Packages", variant="success", id="install")
                if self._copyable_text():
                    yield Button("📋 Copy Command(s)", id="copy-cmd")
                    yield Button("🖥️ Show in Terminal", id="show-cmd")
                yield Button("Skip for Now" if self.missing else "OK", id="skip")

    def _command_text(self) -> str:
        cmd = " ".join([*self.install_prefix, *self.packages])
        return f"sudo apt-get update && {cmd}" if self.pm_name == "apt" else cmd

    def _copyable_text(self) -> str:
        lines = []
        if self.missing and self.pm_name:
            lines.append(self._command_text())
        lines += [o["upgrade_hint"] for o in self.outdated if o.get("upgrade_hint")]
        return "\n".join(lines)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if event.button.id == "copy-cmd":
            text = self._copyable_text()
            self.app.copy_to_clipboard(text)  # OSC 52 as well, for terminals that support it
            backend, verified = write_system_clipboard(text)
            msg, severity = clipboard_result_message("the command", backend, verified)
            self.app.notify(msg, severity=severity, timeout=6 if verified else 15)
        elif event.button.id == "show-cmd":
            # Leave the TUI so the terminal's own mouse selection / Ctrl+Shift+C works everywhere.
            with self.app.suspend():
                print("\033[2J\033[H", end="")
                print("Select the command below with your mouse and copy it (usually Ctrl+Shift+C),")
                print("or just run it in another terminal:\n")
                print(self._copyable_text())
                try:
                    input("\nPress Enter to return to backupmanager… ")
                except EOFError:
                    pass
        elif event.button.id == "install":
            self.dismiss([*self.install_prefix, *self.packages])
        else:
            self.dismiss(None)


class MountEditorModal(ModalScreen[dict | None]):
    FIELD_IDS = {  # mount dict key -> Input id
        "cache_size": "m-cache", "cache_age": "m-cacheage", "dir_cache_time": "m-dircache",
        "poll_interval": "m-poll", "buffer_size": "m-buffer", "read_ahead": "m-readahead",
        "read_chunk_size": "m-chunk", "read_chunk_limit": "m-chunklimit", "transfers": "m-transfers",
        "attr_timeout": "m-attr",
    }
    DEFAULTS = {**MOUNT_PRESETS["general"]["values"], "cache_size": "10G"}

    def __init__(self, existing: dict | None = None, remotes: list[dict] | None = None,
                 preset_remote: str = "", validate=None):
        super().__init__()
        self.existing = existing
        self.preset_remote = preset_remote
        self.validate = validate
        self.findings = audit_mount_config(existing) if existing else []
        self.remotes = remotes if remotes is not None else get_rclone_remotes_detailed()
        self._auto_name = ""
        self._auto_path = ""
        self._preset_cache = ""

    def _remote_options(self, current: str) -> list[tuple[str, str]]:
        opts = [(f"☁️ {r['name']}  ({r['type']})", r["name"]) for r in self.remotes]
        if current and current not in [v for _, v in opts]:
            opts.insert(0, (f"⚠️ {current}  (not in your rclone config)", current))
        return opts

    def compose(self) -> ComposeResult:
        m = self.existing or {}
        title = (
            f"Edit & Optimize Mount: {m.get('unit_name', m.get('name'))}"
            if self.existing
            else "Create Rclone Mount Service"
        )
        cur_remote, cur_sub = split_remote_spec(m.get("remote", "") or self.preset_remote)
        # An existing unit without a flag runs on rclone's own default for it — show that, not a preset value.
        base = {**self.DEFAULTS, **RCLONE_MOUNT_FLAG_DEFAULTS} if self.existing else self.DEFAULTS
        vals = {**base, **{k: str(v) for k, v in m.items() if k in MOUNT_TUNABLES and v not in ("", None)}}
        preset = detect_mount_preset(vals) if self.existing else "general"
        if not self.existing:
            self._preset_cache = vals["cache_size"] = suggest_cache_size(MOUNT_PRESETS["general"]["cache_gb"])

        with Container(id="modal-box-wide"):
            yield Label(title, classes="modal-title")

            if self.existing:
                if self.findings:
                    yield Label(
                        f"[bold yellow]🔍 Audit Found {len(self.findings)} Suggested Fix(es) / Enhancement(s):[/bold yellow]"
                    )
                    for f in self.findings:
                        color = {"HIGH": "red", "MED": "yellow", "LOW": "cyan"}.get(f["severity"], "white")
                        yield Label(f"  [{color}][{f['severity']}][/{color}] {f['issue']}")
                        yield Label(f"      [green]→ Suggestion:[/green] {f['fix']}")
                    yield Button(
                        "✨ Apply All Recommended Fixes & Enhancements",
                        variant="success",
                        id="apply-fixes",
                    )
                else:
                    yield Label("[bold green]✅ Health Check Passed: All recommended VFS & systemd flags are active.[/bold green]")

            yield Label("\nRclone remote to mount:")
            opts = self._remote_options(cur_remote)
            if opts:
                yield Select(opts, value=cur_remote if cur_remote else opts[0][1], allow_blank=False, id="m-remote")
            else:
                yield Select([], prompt="No rclone remotes configured", allow_blank=True, id="m-remote")
                yield Label("[yellow]No rclone remotes found. Create one on Rclone: Remotes & Discovery "
                            "(➕ / rclone config), then come back.[/yellow]")
            yield Label("Full path inside the remote to mount (blank = the whole remote):")
            with Horizontal(classes="form-row"):
                yield Input(value=cur_sub, placeholder="e.g. Media/Movies", id="m-subpath")
                yield Button("📂 Browse…", id="m-browse")
            with Horizontal(classes="form-row"):
                with Vertical(classes="form-col"):
                    yield Label("Service name — unique; letters, digits, - _ (unit: rclone-mount-<name>.service):")
                    yield Input(value=m.get("name", ""), placeholder="myremote", id="m-name",
                                disabled=bool(self.existing))
                with Vertical(classes="form-col"):
                    yield Label("Local mount point:")
                    yield Input(value=m.get("mount_point", str(HOME / "mounts" / "remote")), id="m-path")

            yield Label("\n[bold]Performance preset[/bold] — what kind of files does this remote hold?")
            yield Select([(p["label"], pid) for pid, p in MOUNT_PRESETS.items()]
                         + [("✏️ Custom — keep the values below as I set them", MOUNT_CUSTOM)],
                         value=preset, allow_blank=False, id="m-preset")
            yield Label(self._preset_desc(preset), id="m-preset-desc", classes="hint")

            yield Label("VFS cache mode:")
            yield Select(VFS_CACHE_MODES, value=vals["vfs_cache_mode"] if vals["vfs_cache_mode"] in
                         [v for _, v in VFS_CACHE_MODES] else "full", allow_blank=False, id="m-vfsmode")
            rows = [
                (("cache_size", "Max cache size on disk (e.g. 10G):"), ("cache_age", "Keep cached files for (e.g. 48h):")),
                (("dir_cache_time", "Folder listing cache (e.g. 5m):"), ("poll_interval", "Check remote for changes every:")),
                (("buffer_size", "Memory buffer per open file (e.g. 32M):"), ("read_ahead", "Read ahead on disk (e.g. 64M):")),
                (("read_chunk_size", "First read chunk (e.g. 16M):"), ("read_chunk_limit", "Chunk grows up to (e.g. 256M, off):")),
                (("transfers", "Parallel uploads:"), ("attr_timeout", "File info cache (e.g. 1s):")),
            ]
            for row in rows:
                with Horizontal(classes="form-row"):
                    for key, label in row:
                        with Vertical(classes="form-col"):
                            yield Label(label)
                            yield Input(value=vals.get(key, ""), id=self.FIELD_IDS[key])

            yield Checkbox("Enable & Start/Restart systemd user service immediately", value=True, id="m-enable")

            with Horizontal(classes="modal-buttons"):
                yield Button("Save Mount Service", variant="primary", id="save")
                yield Button("Cancel", id="cancel")

    def on_mount(self) -> None:
        if not self.existing:
            self._autofill_from_remote()

    @staticmethod
    def _preset_desc(pid: str) -> str:
        if pid == MOUNT_CUSTOM:
            return "Your own values. Pick a preset above to load recommended settings."
        p = MOUNT_PRESETS[pid]
        return f"{p['desc']} Cache size is capped at a quarter of your free disk space."

    def _remote_value(self) -> str:
        v = self.query_one("#m-remote", Select).value
        return "" if v == Select.BLANK else str(v)

    def _autofill_from_remote(self) -> None:
        """New mounts: name the service and mount point after the remote until the user types their own."""
        remote = self._remote_value()
        if not remote:
            return
        sub = self.query_one("#m-subpath", Input).value.strip().strip("/")
        base = default_mount_name(remote + sub)
        name_in = self.query_one("#m-name", Input)
        path_in = self.query_one("#m-path", Input)
        if name_in.value.strip() in ("", self._auto_name):
            name_in.value = self._auto_name = base
        default_path = str(HOME / "mounts" / "remote")
        if path_in.value.strip() in ("", default_path, self._auto_path):
            path_in.value = self._auto_path = str(HOME / "mounts" / base)

    def _apply_preset(self, pid: str) -> None:
        p = MOUNT_PRESETS[pid]
        for key, val in p["values"].items():
            if key == "vfs_cache_mode":
                self.query_one("#m-vfsmode", Select).value = val
            else:
                self.query_one(f"#{self.FIELD_IDS[key]}", Input).value = val
        self._preset_cache = suggest_cache_size(p["cache_gb"])
        self.query_one("#m-cache", Input).value = self._preset_cache

    def _matches_preset(self, pid: str) -> bool:
        p = MOUNT_PRESETS[pid]
        for key, val in p["values"].items():
            if key == "vfs_cache_mode":
                if str(self.query_one("#m-vfsmode", Select).value) != val:
                    return False
            elif self.query_one(f"#{self.FIELD_IDS[key]}", Input).value.strip() != val:
                return False
        return True

    def on_select_changed(self, event: Select.Changed) -> None:
        event.stop()
        sid = event.select.id
        if sid == "m-preset" and event.value != Select.BLANK:
            pid = str(event.value)
            self.query_one("#m-preset-desc", Label).update(self._preset_desc(pid))
            if pid != MOUNT_CUSTOM and not self._matches_preset(pid):
                self._apply_preset(pid)
        elif sid == "m-remote":
            if not self.existing:
                self._autofill_from_remote()
        elif sid == "m-vfsmode":
            self._maybe_mark_custom()

    def on_input_changed(self, event: Input.Changed) -> None:
        event.stop()
        if event.input.id == "m-subpath" and not self.existing:
            self._autofill_from_remote()
        elif event.input.id in self.FIELD_IDS.values() and event.input.id != "m-cache":
            self._maybe_mark_custom()

    def _maybe_mark_custom(self) -> None:
        """Typing your own value switches the preset dropdown to Custom so it never lies."""
        sel = self.query_one("#m-preset", Select)
        pid = "" if sel.value == Select.BLANK else str(sel.value)
        if pid in MOUNT_PRESETS and not self._matches_preset(pid):
            with self.prevent(Select.Changed):
                sel.value = MOUNT_CUSTOM
            self.query_one("#m-preset-desc", Label).update(self._preset_desc(MOUNT_CUSTOM))

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if event.button.id == "cancel":
            self.dismiss(None)
            return

        if event.button.id == "m-browse":
            remote = self._remote_value()
            if not remote:
                self.app.notify("Pick a remote first.", severity="warning")
                return
            sub_in = self.query_one("#m-subpath", Input)

            def chosen(path: str | None) -> None:
                if path is not None:
                    sub_in.value = path

            self.app.push_screen(FolderBrowserModal(remote, remote, sub_in.value.strip(),
                                                    title="📂 Choose the Folder to Mount"), chosen)
            return

        if event.button.id == "apply-fixes":
            self.query_one("#m-vfsmode", Select).value = "full"
            for key, default in (("cache_size", "10G"), ("dir_cache_time", "60s"), ("poll_interval", "30s")):
                inp = self.query_one(f"#{self.FIELD_IDS[key]}", Input)
                if not inp.value.strip():
                    inp.value = default
            if (self.existing or {}).get("preset") != "small" and \
                    self.query_one("#m-buffer", Input).value.strip() in ("", "16M", "0"):
                self.query_one("#m-buffer", Input).value = "64M"
            if self.query_one("#m-readahead", Input).value.strip() in ("", "0"):
                self.query_one("#m-readahead", Input).value = "128M"
            self.query_one("#m-enable", Checkbox).value = True
            event.button.label = "✔ Fixes Populated — Click 'Save Mount Service'"
            event.button.disabled = True
            return

        if event.button.id != "save":
            return
        name = re.sub(r"[^A-Za-z0-9_-]+", "-", self.query_one("#m-name", Input).value.strip()).strip("-")
        remote_name = self._remote_value()
        sub = self.query_one("#m-subpath", Input).value.strip().strip("/")
        if is_rclone_remote(sub):  # a full remote:path was typed into the folder box
            remote_name, sub = split_remote_spec(sub)
        path = os.path.expanduser(self.query_one("#m-path", Input).value.strip())
        if not remote_name:
            self.app.notify("Choose an rclone remote to mount.", severity="error")
            return
        if not name or not path:
            self.app.notify("Fill in the service name and mount point.", severity="error")
            return
        vals = {k: self.query_one(f"#{fid}", Input).value.strip() or self.DEFAULTS.get(k, "")
                for k, fid in self.FIELD_IDS.items()}
        vals["cache_size"] = vals["cache_size"] or "10G"
        vfs = self.query_one("#m-vfsmode", Select).value
        vals["vfs_cache_mode"] = "full" if vfs == Select.BLANK else str(vfs)
        if not vals["transfers"].isdigit():
            self.app.notify("Parallel uploads must be a number.", severity="error")
            return
        preset_sel = self.query_one("#m-preset", Select).value
        result = {
            "name": name,
            "remote": remote_name + sub,
            "mount_point": path,
            **vals,
            "preset": MOUNT_CUSTOM if preset_sel == Select.BLANK else str(preset_sel),
            "fast_list": False,
            "unit_type": "notify",
            "has_lazy_unmount": True,
            "has_pre_unmount": True,
            "has_mkdir_pre": True,
            "restart_policy": "on-failure",
            "scope": "user",
            "enable": self.query_one("#m-enable", Checkbox).value,
        }
        if self.validate:
            err = self.validate(result)
            if err:
                self.app.notify(err, severity="error", timeout=15)
                return
        self.dismiss(result)


class SyncAuditModal(ModalScreen[str | None]):
    def __init__(self, state: dict):
        super().__init__()
        self.state = state
        self.findings = audit_sync_setup(state)

    def compose(self) -> ComposeResult:
        with Container(id="modal-box-wide"):
            yield Label("🔍 Sync Services & Script Health Audit", classes="modal-title")

            units = self.state.get("discovered_sync_units", [])
            if units:
                yield Label("[bold]Detected Sync Systemd Units:[/bold]")
                for u in units:
                    yield Label(f"  • {u['unit_name']} ({u['scope']}) → {u['exec_start']}")
            else:
                yield Label("[yellow]No active sync systemd units detected yet.[/yellow]")

            yield Label("")
            if self.findings:
                yield Label(f"[bold yellow]Found {len(self.findings)} Suggested Fix(es) / Enhancement(s):[/bold yellow]")
                for f in self.findings:
                    color = {"HIGH": "red", "MED": "yellow", "LOW": "cyan"}.get(f["severity"], "white")
                    yield Label(f"  [{color}][{f['severity']}][/{color}] {f['issue']}")
                    yield Label(f"      [green]→ Suggestion:[/green] {f['fix']}")
            else:
                yield Label("[bold green]✅ All sync services, scripts, and .sync markers are healthy and optimized![/bold green]")

            with Horizontal(classes="modal-buttons"):
                if self.findings:
                    yield Button("✨ Apply Recommended Fixes & Regenerate", variant="success", id="fix-all")
                yield Button("Create Missing .sync Markers Only", variant="warning", id="fix-markers")
                yield Button("Close", id="close")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "fix-all":
            self.dismiss("fix_all")
        elif event.button.id == "fix-markers":
            self.dismiss("fix_markers")
        else:
            self.dismiss(None)


class SyncJobModal(ModalScreen[dict | None]):
    """Add / edit a sync job: pick local or an rclone remote for each side, then type the path in it."""

    TRIGGER_HINTS = {
        "manual": "Runs only when you press ▶ Sync Selected Now (or run its script yourself).",
        "realtime": "A systemd user service syncs whenever the watched side(s) change, a few seconds after "
                    "changes settle, and once at start-up.",
        "cron-user": "Runs on the schedule below from your own crontab, as you.",
        "cron-root": "Runs on the schedule below from root's crontab, as root — only for folders your user "
                     "can't read. Files it creates locally are owned by root. Its script is installed to "
                     "/usr/local/lib/backupmanager. You'll be asked for your sudo password.",
    }

    def __init__(self, existing: dict | None = None, remotes: list[dict] | None = None,
                 prefill: dict | None = None, validate=None):
        super().__init__()
        self.existing = existing
        self.remotes = remotes if remotes is not None else get_rclone_remotes_detailed()
        self.prefill = prefill or {}
        self.validate = validate

    def _kind_options(self, current: str) -> list[tuple[str, str]]:
        opts = [("💻 Local folder", LOCAL_SOURCE)] + [
            (f"☁️ {r['name']}  ({r['type']})", r["name"]) for r in self.remotes]
        if current and current not in [v for _, v in opts]:
            opts.append((f"⚠️ {current}  (not in your rclone config)", current))
        return opts

    @staticmethod
    def _split(loc: str) -> tuple[str, str]:
        if not loc:
            return LOCAL_SOURCE, ""
        if is_rclone_remote(loc):
            return split_remote_spec(loc)
        return LOCAL_SOURCE, loc

    def _side(self, key: str, title: str, loc: str) -> ComposeResult:
        kind, path = self._split(loc)
        yield Label(f"[bold]{title}[/bold]")
        with Horizontal(classes="form-row"):
            yield Select(self._kind_options(kind), value=kind, allow_blank=False, id=f"s-{key}-kind",
                         classes="sync-kind")
            yield Input(value=path, id=f"s-{key}-path", classes="sync-path")
            yield Button("📂 Browse…", id=f"s-{key}-browse", classes="sync-browse")
        yield Label("", id=f"s-{key}-hint", classes="hint")

    def compose(self) -> ComposeResult:
        s = {**self.prefill, **(self.existing or {})}
        dests = sync_dests(s)
        mode = s.get("mode", "oneway") if s.get("mode") in ("oneway", "bisync", "copy") else "oneway"
        trigger = s.get("trigger", "manual") if s.get("trigger") in dict(SYNC_TRIGGERS) else "manual"
        sched = s.get("schedule", "0 * * * *")
        sched_values = [v for _, v in SYNC_SCHEDULES]
        with Container(id="modal-box-wide"):
            yield Label(f"Edit Sync Job: {s.get('label') or s.get('id')}" if self.existing else "Add Sync Job",
                        classes="modal-title")
            with Horizontal(classes="form-row"):
                with Vertical(classes="form-col"):
                    yield Label("Name (optional):")
                    yield Input(value=s.get("label", ""), placeholder="e.g. Photos to Thor", id="s-label")
                with Vertical(classes="form-col"):
                    yield Label("Mode:")
                    yield Select(SYNC_MODES, value=mode, allow_blank=False, id="s-mode")
            yield from self._side("src", "Path 1 — from (source)", s.get("source", ""))
            yield from self._side("dst", "Path 2 — to (destination)", dests[0] if dests else "")
            yield Label("Also send Path 1 to (optional, one-way/copy only — full locations, comma-separated):")
            yield Input(value=", ".join(dests[1:]), placeholder="e.g. gdrive:Backups/Photos, /mnt/usb/photos",
                        id="s-extra")
            yield Label("\n[bold]When should it run?[/bold]")
            # SYNC_TRIGGERS is (id, label); a Select wants (label, value).
            yield Select([(label, tid) for tid, label in SYNC_TRIGGERS], value=trigger, allow_blank=False,
                         id="s-trigger")
            with Horizontal(classes="form-row", id="s-watch-row"):
                yield Label("Watch for changes in:", classes="inline-chk")
                yield Select(self._watch_options(mode), value=sync_watch_sides({**s, "mode": mode}),
                             allow_blank=False, id="s-watch")
            with Horizontal(classes="form-row", id="s-timing-row"):
                for key, label, ph in (
                        ("settle_seconds", "Wait after the last change", "settle"),
                        ("max_wait_seconds", "Sync anyway after (busy folder)", "maxwait"),
                        ("bisync_poll_seconds", "Check remote sides every", "poll")):
                    g = int(self._app_state().get(key, SYNC_TIMING_DEFAULTS[key]))
                    with Vertical(classes="form-col"):
                        yield Label(f"{label}:")
                        yield Input(value=fmt_duration(int(s[key])) if s.get(key) not in (None, "") else "",
                                    placeholder=f"default {fmt_duration(g)} (e.g. 10s, 2m, 1h)", id=f"s-{ph}")
            with Horizontal(classes="form-row", id="s-sched-row"):
                yield Select(SYNC_SCHEDULES + [("✏️ Custom cron schedule…", CUSTOM_CHOICE)],
                             value=sched if sched in sched_values else CUSTOM_CHOICE, allow_blank=False,
                             id="s-sched")
                yield Input(value=sched, placeholder="min hour day month weekday, e.g. 30 1 * * *", id="s-cron")
            yield Label("", id="s-trigger-hint", classes="hint")
            yield Checkbox("Two-way: compare files by checksum (slow)", value=bool(s.get("download_hash")),
                           id="s-dlhash")
            yield Label("Downloads remote files to hash them, so it uses data on every run. Only needed for "
                        "remotes like Seafile that can't report modification times, where an edit that keeps "
                        "the file size would otherwise never be noticed.", classes="check-hint")
            yield Checkbox("Create the .sync safety markers now", value=True, id="s-marker")
            yield Label("Puts a .sync file in Path 1 and Path 2. A job only runs when BOTH sides have one — "
                        "this protects against syncing an unmounted drive or the wrong folder.", classes="check-hint")
            with Horizontal(classes="modal-buttons"):
                yield Button("Save Sync Job", variant="primary", id="save")
                yield Button("Cancel", id="cancel")

    def on_mount(self) -> None:
        for key in ("src", "dst"):
            self._update_side_hint(key)
        self._update_trigger_ui()

    def _kind(self, key: str) -> str:
        v = self.query_one(f"#s-{key}-kind", Select).value
        return LOCAL_SOURCE if v == Select.BLANK else str(v)

    def _update_side_hint(self, key: str) -> None:
        kind = self._kind(key)
        inp = self.query_one(f"#s-{key}-path", Input)
        hint = self.query_one(f"#s-{key}-hint", Label)
        if kind == LOCAL_SOURCE:
            inp.placeholder = "Full path, e.g. /home/you/Photos"
            hint.update("Type the full folder path on this computer (or Browse).")
        else:
            inp.placeholder = f"Path inside {kind}, e.g. Backups/Photos (blank = the whole remote)"
            hint.update(f"Type the folder inside [bold]{kind}[/bold] → {self._location(key) or kind}")

    def _location(self, key: str) -> str:
        kind = self._kind(key)
        raw = self.query_one(f"#s-{key}-path", Input).value.strip()
        if kind == LOCAL_SOURCE:
            if is_rclone_remote(raw):
                return raw
            return os.path.expanduser(raw) if raw else ""
        if is_rclone_remote(raw):  # a full remote:path was pasted in
            return raw
        return join_location(kind, raw.strip("/"))

    def _app_state(self) -> dict:
        return getattr(self.app, "state", None) or {}

    def _timing_value(self, key: str) -> int:
        """The value typed in the editor, else the global default."""
        ids = {"settle_seconds": "s-settle", "max_wait_seconds": "s-maxwait", "bisync_poll_seconds": "s-poll"}
        try:
            v = parse_duration(self.query_one(f"#{ids[key]}", Input).value)
        except Exception:
            v = None
        return v if v is not None else int(self._app_state().get(key, SYNC_TIMING_DEFAULTS[key]))

    @staticmethod
    def _watch_options(mode: str) -> list[tuple[str, str]]:
        if mode != "bisync":
            return [("Path 1 (the source) — one-way and copy jobs only send Path 1's changes", "path1")]
        return [("Both paths — recommended for two-way sync", "both"),
                ("Path 1 only", "path1"), ("Path 2 only", "path2")]

    def _watch_desc(self) -> str:
        """How each watched side is watched: local folders instantly, remotes on an interval."""
        wv = self.query_one("#s-watch", Select).value
        sides = "path1" if wv == Select.BLANK else str(wv)
        poll = self._timing_value("bisync_poll_seconds")
        parts = []
        for key, label, want in (("src", "Path 1", sides != "path2"), ("dst", "Path 2", sides != "path1")):
            if not want:
                continue
            if self._kind(key) == LOCAL_SOURCE:
                parts.append(f"{label}: changes noticed instantly, synced {fmt_duration(self._timing_value('settle_seconds'))}"
                             f" after the last one (at most {fmt_duration(self._timing_value('max_wait_seconds'))} "
                             "while it keeps changing)")
            elif poll > 0:
                parts.append(f"{label}: a remote, checked every {fmt_duration(poll)}")
            else:
                parts.append(f"{label}: a remote — [red]never checked (remote check interval is 0)[/red]")
        return "\n".join(parts)

    def _update_trigger_ui(self) -> None:
        tv = self.query_one("#s-trigger", Select).value
        trig = "manual" if tv == Select.BLANK else str(tv)
        row = self.query_one("#s-sched-row")
        if trig.startswith("cron-"):
            row.remove_class("hidden")
        else:
            row.add_class("hidden")
        custom = self.query_one("#s-sched", Select).value == CUSTOM_CHOICE
        cron_in = self.query_one("#s-cron", Input)
        if custom:
            cron_in.remove_class("hidden")
        else:
            cron_in.add_class("hidden")
        hint = self.TRIGGER_HINTS.get(trig, "")
        for rid in ("#s-watch-row", "#s-timing-row"):
            row = self.query_one(rid)
            if trig == "realtime":
                row.remove_class("hidden")
            else:
                row.add_class("hidden")
        if trig == "realtime":
            hint = f"{hint}\n{self._watch_desc()}"
        self.query_one("#s-trigger-hint", Label).update(hint)

    def on_select_changed(self, event: Select.Changed) -> None:
        event.stop()
        sid = event.select.id or ""
        if sid in ("s-src-kind", "s-dst-kind"):
            key = sid.split("-")[1]
            inp = self.query_one(f"#s-{key}-path", Input)
            if self._kind(key) != LOCAL_SOURCE and inp.value.startswith(("/", "~")):
                inp.value = ""
            self._update_side_hint(key)
            self._update_trigger_ui()
        elif sid == "s-mode":
            sel = self.query_one("#s-watch", Select)
            mode = str(event.value)
            cur = sel.value
            opts = self._watch_options(mode)
            with self.prevent(Select.Changed):
                sel.set_options(opts)
                sel.value = cur if cur in [v for _, v in opts] else opts[0][1]
            self._update_trigger_ui()
        elif sid in ("s-trigger", "s-sched", "s-watch"):
            if sid == "s-sched" and event.value not in (Select.BLANK, CUSTOM_CHOICE):
                self.query_one("#s-cron", Input).value = str(event.value)
            self._update_trigger_ui()

    def on_input_changed(self, event: Input.Changed) -> None:
        event.stop()
        if event.input.id in ("s-src-path", "s-dst-path"):
            self._update_side_hint(event.input.id.split("-")[1])
        elif event.input.id in ("s-settle", "s-maxwait", "s-poll"):
            self._update_trigger_ui()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        bid = event.button.id or ""
        if bid == "cancel":
            self.dismiss(None)
            return
        if bid in ("s-src-browse", "s-dst-browse"):
            key = bid.split("-")[1]
            kind = self._kind(key)
            inp = self.query_one(f"#s-{key}-path", Input)
            start = inp.value.strip()
            if kind == LOCAL_SOURCE and not start:
                start = str(HOME)

            def chosen(path: str | None) -> None:
                if path is not None:
                    inp.value = path

            self.app.push_screen(FolderBrowserModal(kind, "Local disk" if kind == LOCAL_SOURCE else kind, start,
                                                    title=f"📂 Choose {'Path 1' if key == 'src' else 'Path 2'}"),
                                 chosen)
            return
        if bid != "save":
            return

        src, dst = self._location("src"), self._location("dst")
        if not src or (not is_rclone_remote(src) and not os.path.isabs(src)):
            self.app.notify("Path 1: type a full local path (starting with /) or pick a remote.", severity="error")
            return
        if not dst or (not is_rclone_remote(dst) and not os.path.isabs(dst)):
            self.app.notify("Path 2: type a full local path (starting with /) or pick a remote.", severity="error")
            return
        extra = [x.strip() for x in self.query_one("#s-extra", Input).value.split(",") if x.strip()]
        extra = [x if is_rclone_remote(x) else os.path.expanduser(x) for x in extra]
        if any(not is_rclone_remote(x) and not os.path.isabs(x) for x in extra):
            self.app.notify("Extra destinations must be full paths (/…) or remote:path.", severity="error")
            return
        mode = str(self.query_one("#s-mode", Select).value)
        if mode == "bisync" and extra:
            self.app.notify("Two-way sync works between exactly two places — remove the extra destinations "
                            "or use one-way / copy.", severity="error")
            return
        tv = self.query_one("#s-trigger", Select).value
        trigger = "manual" if tv == Select.BLANK else str(tv)
        wv = self.query_one("#s-watch", Select).value
        watch = "path1" if wv == Select.BLANK else str(wv)
        timing: dict = {}
        for key, iid, label in (("settle_seconds", "s-settle", "Wait after the last change"),
                                ("max_wait_seconds", "s-maxwait", "Sync anyway after"),
                                ("bisync_poll_seconds", "s-poll", "Check remote sides every")):
            raw = self.query_one(f"#{iid}", Input).value.strip()
            if not raw:
                timing[key] = ""  # use the global setting
                continue
            val = parse_duration(raw)
            if val is None:
                self.app.notify(f"{label}: '{raw}' isn't a duration — use e.g. 45, 45s, 2m or 1h.", severity="error")
                return
            timing[key] = val
        if trigger == "realtime":
            settle, maxw = self._timing_value("settle_seconds"), self._timing_value("max_wait_seconds")
            if settle < 1:
                self.app.notify("Wait after the last change must be at least 1 second.", severity="error")
                return
            if maxw < settle:
                self.app.notify("'Sync anyway after' must be at least as long as the wait after the last change.",
                                severity="error")
                return
            problem = realtime_watch_problem({"source": src, "dest": ",".join([dst] + extra), "mode": mode,
                                              "watch": watch}, self._timing_value("bisync_poll_seconds"))
            if problem:
                self.app.notify(problem, severity="error", timeout=12)
                return
        sv = self.query_one("#s-sched", Select).value
        schedule = self.query_one("#s-cron", Input).value.strip() if sv == CUSTOM_CHOICE else str(sv)
        if trigger.startswith("cron-") and not valid_cron_expr(schedule):
            self.app.notify(f"'{schedule}' isn't a valid cron schedule (5 fields: min hour day month weekday, "
                            "or @hourly / @daily / @weekly).", severity="error")
            return
        res = {
            "label": self.query_one("#s-label", Input).value.strip(),
            "source": src.rstrip("/") if src != "/" else src,
            "dest": ",".join([dst] + extra),
            "mode": mode,
            "trigger": trigger,
            "schedule": schedule,
            "create_marker": self.query_one("#s-marker", Checkbox).value,
            "download_hash": mode == "bisync" and self.query_one("#s-dlhash", Checkbox).value,
            "watch": watch if mode == "bisync" else "path1",
            **timing,
        }
        if self.validate:
            err = self.validate(res)
            if err:
                self.app.notify(err, severity="error", timeout=15)
                return
        self.dismiss(res)


class NetworkScanModal(ModalScreen[dict | None]):
    """Find SSH servers on the local network, or type a host; returns {"target", "port"}."""

    def __init__(self) -> None:
        super().__init__()
        self.networks = local_ipv4_networks()
        self.my_ips = {n["ip"] for n in self.networks}
        self.results: list[dict] = []
        self.checked: set[int] = set()
        self.progress: dict = {}
        self.cancel: threading.Event | None = None
        self.timer = None

    def compose(self) -> ComposeResult:
        default_cidr = self.networks[0]["cidr"] if self.networks else "192.168.1.0/24"
        with Container(id="modal-box-wide"):
            yield Label("🔍 Find SSH Hosts on Your Network", classes="modal-title")
            yield Label("[dim]Checks each address on the chosen network for an SSH server. Only scan networks "
                        "you own or manage.[/dim]")
            # One control per row so nothing has to squeeze. Typing boxes only appear for "Custom…".
            net_opts = [(f"{n['cidr']}  —  {n['iface']}, this computer is {n['ip']}{n['note']}", n["cidr"])
                        for n in self.networks] + [("✏️ Custom range…", CUSTOM_CHOICE)]
            with Horizontal(classes="ns-row"):
                yield Label("Network:", classes="ns-label")
                yield Select(net_opts, value=self.networks[0]["cidr"] if self.networks else CUSTOM_CHOICE,
                             allow_blank=False, id="ns-net")
            with Horizontal(classes="ns-row" + ("" if not self.networks else " hidden"), id="ns-custom-net-row"):
                yield Label("Range:", classes="ns-label")
                yield Input(value=default_cidr, placeholder="e.g. 192.168.1.0/24 or 10.0.5.0/24", id="ns-cidr")
            with Horizontal(classes="ns-row"):
                yield Label("SSH port:", classes="ns-label")
                yield Select(SSH_PORT_CHOICES, value="22", allow_blank=False, id="ns-port-choice")
            with Horizontal(classes="ns-row hidden", id="ns-custom-port-row"):
                yield Label("Port(s):", classes="ns-label")
                yield Input(value="22", placeholder="e.g. 22, 2222, 8022", id="ns-ports")
            with Horizontal(classes="modal-buttons ns-actions"):
                yield Button("🔍 Scan", variant="primary", id="ns-scan")
                yield Button("Stop", variant="error", id="ns-stop", disabled=True)
            yield ProgressBar(total=100, show_eta=False, id="ns-progress")
            yield Label("Press 🔍 Scan to search, or type a host below.", id="ns-status")
            with Horizontal(classes="toolbar"):
                yield Button("Select All", id="ns-all")
                yield Button("Clear Selection", id="ns-none")
                yield Label("[dim]Enter/click a row to tick or untick it — you can set up several hosts at once.[/dim]",
                            classes="inline-chk")
            yield DataTable(id="ns-table")
            yield Label("Hosts to set up — ticked rows above, plus any you type (comma-separated):",
                        classes="section-header")
            with Horizontal(classes="ns-row"):
                yield Label("Log in as:", classes="ns-label")
                yield Input(value=os.environ.get("USER", ""), placeholder="user name on the host(s)", id="ns-user")
            with Horizontal(classes="ns-row"):
                yield Label("Extra hosts:", classes="ns-label")
                yield Input(placeholder="optional: nas.local, 192.168.1.60:2222, pi@raspberrypi", id="ns-host")
            with Horizontal(classes="modal-buttons"):
                yield Button("Continue to Key Setup →", variant="success", id="ns-continue")
                yield Button("Close", id="ns-close")

    def on_mount(self) -> None:
        t = self.query_one("#ns-table", DataTable)
        t.add_columns("✓", "Address", "Host Name", "Port", "SSH Server")
        t.cursor_type = "row"
        self.timer = self.set_interval(0.3, self._tick, pause=True)

    def _selected_cidr(self) -> str:
        val = self.query_one("#ns-net", Select).value
        if val == CUSTOM_CHOICE or val == Select.BLANK:
            return self.query_one("#ns-cidr", Input).value.strip()
        return str(val)

    def _selected_ports(self) -> list[int]:
        val = self.query_one("#ns-port-choice", Select).value
        if val == CUSTOM_CHOICE or val == Select.BLANK:
            return parse_ports(self.query_one("#ns-ports", Input).value)
        return parse_ports(str(val))

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        if event.input.id in ("ns-cidr", "ns-ports"):
            self._start_scan()

    def on_select_changed(self, event: Select.Changed) -> None:
        event.stop()
        if event.select.id == "ns-net":
            custom = event.value == CUSTOM_CHOICE
            self.query_one("#ns-custom-net-row").set_class(not custom, "hidden")
            if custom:
                self.query_one("#ns-cidr", Input).focus()
        elif event.select.id == "ns-port-choice":
            custom = event.value == CUSTOM_CHOICE
            self.query_one("#ns-custom-port-row").set_class(not custom, "hidden")
            if custom:
                self.query_one("#ns-ports", Input).focus()

    def _start_scan(self) -> None:
        if self.cancel is not None:
            return
        cidr = self._selected_cidr()
        ports = self._selected_ports()
        self.results = []
        self.checked = set()
        self.query_one("#ns-table", DataTable).clear()
        self.progress = {"total": 1, "done": 0, "found": 0, "phase": "Starting…", "started": time.monotonic()}
        self.cancel = threading.Event()
        self.query_one("#ns-scan", Button).disabled = True
        self.query_one("#ns-stop", Button).disabled = False
        self.timer.resume()
        self._scan_worker(cidr, ports, self.progress, self.cancel)

    @work(thread=True, exclusive=True)
    def _scan_worker(self, cidr: str, ports: list[int], progress: dict, cancel: threading.Event) -> None:
        found, err = scan_network_for_ssh(cidr, ports, progress, cancel)
        self.app.call_from_thread(self._scan_done, found, err, cancel)

    def _tick(self) -> None:
        p = self.progress
        if not p:
            return
        self.query_one("#ns-progress", ProgressBar).update(total=max(1, p["total"]), progress=p["done"])
        elapsed = _format_elapsed(time.monotonic() - p["started"])
        self.query_one("#ns-status", Label).update(
            f"{p['phase']} — {p['done']}/{p['total']} checked, [green]{p['found']} SSH host(s)[/green] found · {elapsed}"
        )

    def _scan_done(self, found: list[dict], err: str, cancel: threading.Event) -> None:
        if not self.is_mounted:
            return
        self._tick()
        self.timer.pause()
        stopped = cancel.is_set()
        self.cancel = None
        self.query_one("#ns-scan", Button).disabled = False
        self.query_one("#ns-stop", Button).disabled = True
        self.results = found
        t = self.query_one("#ns-table", DataTable)
        t.clear()
        for r in found:
            me = " (this computer)" if r["ip"] in self.my_ips else ""
            t.add_row("☐", r["ip"] + me, r["name"] or "-", str(r["port"]), r["banner"][:60])
        status = self.query_one("#ns-status", Label)
        if err:
            status.update(f"[red]{err}[/red]")
        elif stopped:
            status.update(f"Stopped — {len(found)} SSH host(s) found before stopping.")
        elif found:
            status.update(f"[green]Found {len(found)} SSH host(s).[/green] Tick the ones to set up "
                          "(Enter/click, or Select All), then Continue.")
            t.focus()
        else:
            status.update("No SSH servers answered. Check the network/port, or type the host below.")

    def _render_checks(self) -> None:
        t = self.query_one("#ns-table", DataTable)
        for i in range(len(self.results)):
            t.update_cell_at(Coordinate(i, 0), "☑" if i in self.checked else "☐")
        n = len(self.checked)
        self.query_one("#ns-continue", Button).label = (
            f"Continue to Key Setup ({n} selected) →" if n else "Continue to Key Setup →")

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        event.stop()  # keep the app's copy-row handler out of this
        idx = event.cursor_row
        if 0 <= idx < len(self.results):
            self.checked ^= {idx}
            self._render_checks()

    def _chosen_targets(self) -> list[dict]:
        user = self.query_one("#ns-user", Input).value.strip()
        port = str(self._selected_ports()[0])  # typed hosts without :port use the chosen SSH port
        picked = []
        for i in sorted(self.checked):
            r = self.results[i]
            host = r["name"] if r["name"] and r["name"] != "localhost" else r["ip"]
            picked.append({"user": user, "host": host, "port": str(r["port"])})
        typed = parse_ssh_targets(self.query_one("#ns-host", Input).value, user, port)
        seen, out = set(), []
        for t in picked + typed:
            key = (t["user"], t["host"], t["port"])
            if key not in seen:
                seen.add(key)
                out.append(t)
        return out

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        bid = event.button.id
        if bid == "ns-scan":
            self._start_scan()
        elif bid == "ns-stop":
            if self.cancel is not None:
                self.cancel.set()
                self.query_one("#ns-status", Label).update("Stopping…")
        elif bid == "ns-close":
            if self.cancel is not None:
                self.cancel.set()
            self.dismiss(None)
        elif bid == "ns-all":
            self.checked = set(range(len(self.results)))
            self._render_checks()
        elif bid == "ns-none":
            self.checked = set()
            self._render_checks()
        elif bid == "ns-continue":
            targets = self._chosen_targets()
            if not targets:
                self.app.notify("Tick hosts in the list or type at least one host.", severity="error")
                return
            if any(not t["user"] for t in targets):
                self.app.notify("Enter the user name to log in as (or write user@host).", severity="error")
                return
            if self.cancel is not None:
                self.cancel.set()
            self.dismiss({"target": ", ".join(format_ssh_target(t) for t in targets), "port": "22",
                          "count": len(targets)})


class CopyModal(ModalScreen[dict | None]):
    """Pick a source and a destination (local disk or any remote), each typed or browsed."""

    def __init__(self, remotes: list[dict], src: dict | None = None, dst: dict | None = None):
        super().__init__()
        self.remotes = remotes
        self.init = {"src": src or {"kind": LOCAL_SOURCE, "path": str(HOME)},
                     "dst": dst or {"kind": "", "path": ""}}

    def _kind_options(self) -> list[tuple[str, str]]:
        return [("💻 Local disk", LOCAL_SOURCE)] + [
            (f"☁️ {r['name']} ({r['type']})", r["name"]) for r in self.remotes
        ]

    def compose(self) -> ComposeResult:
        opts = self._kind_options()
        values = [v for _, v in opts]
        with Container(id="modal-box-wide"):
            yield Label("📋 Copy Files (rclone copy)", classes="modal-title")
            yield Label("[dim]Copies new and changed files from → to. Nothing is ever deleted at the destination. "
                        "Type a path or use 📂 Browse… for either side.[/dim]")
            for side, title in (("src", "From:"), ("dst", "To:")):
                cur = self.init[side]
                kind = cur["kind"] if cur["kind"] in values else (LOCAL_SOURCE if side == "src" else
                                                                     (values[1] if len(values) > 1 else LOCAL_SOURCE))
                with Horizontal(classes="ns-row"):
                    yield Label(title, classes="ns-label")
                    yield Select(opts, value=kind, allow_blank=False, id=f"cp-{side}-kind")
                with Horizontal(classes="ns-row"):
                    yield Label("", classes="ns-label")
                    yield Input(value=cur["path"] if cur["kind"] == kind else ("" if kind != LOCAL_SOURCE else str(HOME)),
                                placeholder=self._placeholder(kind), id=f"cp-{side}-path")
                    yield Button("📂 Browse…", id=f"cp-{side}-browse")
            yield Label("", id="cp-preview")
            yield Checkbox("Do a dry run first (lists what would be copied; changes nothing)", value=True, id="cp-dry")
            yield Checkbox("Don't overwrite files that are newer at the destination (--update)", value=False,
                           id="cp-update")
            yield Checkbox("Skip files that already exist at the destination (--ignore-existing)", value=False,
                           id="cp-ignore-existing")
            yield Checkbox("Also save as a Copy sync job", value=False, id="cp-save")
            yield Label("Opens the sync job editor afterwards so you can choose manual, real-time or scheduled.",
                        classes="check-hint")
            with Horizontal(classes="modal-buttons"):
                yield Button("Start Copy", variant="success", id="cp-start")
                yield Button("Cancel", id="cp-cancel")

    @staticmethod
    def _placeholder(kind: str) -> str:
        if kind == LOCAL_SOURCE:
            return "/path/on/this/computer"
        return f"folder inside {kind} (blank = its top level)"

    def on_mount(self) -> None:
        self._update_preview()

    def _side(self, side: str) -> tuple[str, str]:
        kind = self.query_one(f"#cp-{side}-kind", Select).value
        kind = LOCAL_SOURCE if kind == Select.BLANK else str(kind)
        return kind, self.query_one(f"#cp-{side}-path", Input).value.strip()

    def _location(self, side: str) -> str:
        kind, path = self._side(side)
        if kind == LOCAL_SOURCE and not path:
            return ""
        return source_location(kind, path)

    def _update_preview(self) -> None:
        src, dst = self._location("src"), self._location("dst")
        esc = lambda x: (x or "?").replace("[", chr(92) + "[")
        self.query_one("#cp-preview", Label).update(f"Will run: [bold]rclone copy {esc(src)} → {esc(dst)}[/bold]")

    def on_select_changed(self, event: Select.Changed) -> None:
        event.stop()
        side = "src" if event.select.id == "cp-src-kind" else "dst" if event.select.id == "cp-dst-kind" else ""
        if not side:
            return
        kind = str(event.value)
        path_input = self.query_one(f"#cp-{side}-path", Input)
        path_input.placeholder = self._placeholder(kind)
        if kind == LOCAL_SOURCE:
            if not path_input.value.startswith(("/", "~")):
                path_input.value = str(HOME)
        elif path_input.value.startswith(("/", "~")):
            path_input.value = ""
        self._update_preview()

    def on_input_changed(self, event: Input.Changed) -> None:
        event.stop()
        if event.input.id in ("cp-src-path", "cp-dst-path"):
            self._update_preview()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        bid = event.button.id
        if bid in ("cp-src-browse", "cp-dst-browse"):
            side = bid.split("-")[1]
            kind, path = self._side(side)
            label = "Local disk" if kind == LOCAL_SOURCE else kind

            def chosen(p: str | None) -> None:
                if p is not None:
                    self.query_one(f"#cp-{side}-path", Input).value = p
                    self._update_preview()

            self.app.push_screen(FolderBrowserModal(kind, label, path), chosen)
        elif bid == "cp-cancel":
            self.dismiss(None)
        elif bid == "cp-start":
            src, dst = self._location("src"), self._location("dst")
            if not src or not dst:
                self.app.notify("Choose both a From and a To location.", severity="error")
                return
            if src.rstrip("/") == dst.rstrip("/"):
                self.app.notify("From and To are the same place.", severity="error")
                return
            save = self.query_one("#cp-save", Checkbox).value
            if save and is_rclone_remote(src):
                self.app.notify("Real-time mappings need a local source (changes are watched on this computer).",
                                severity="error", timeout=8)
                return
            if not is_rclone_remote(src) and not Path(src).exists():
                self.app.notify(f"{src} doesn't exist.", severity="error")
                return
            flags = []
            if self.query_one("#cp-update", Checkbox).value:
                flags.append("--update")
            if self.query_one("#cp-ignore-existing", Checkbox).value:
                flags.append("--ignore-existing")
            self.dismiss({"src": src, "dst": dst, "flags": flags,
                          "dry": self.query_one("#cp-dry", Checkbox).value, "save": save})


class FolderBrowserModal(ModalScreen[str | None]):
    """Browse folders on the local disk or an rclone remote; returns the chosen folder path.

    For a remote the result is relative to the remote ('' = its root); for local it's absolute.
    """

    def __init__(self, source: str, source_label: str, start: str = "", title: str = "📂 Choose a Folder to Scan"):
        super().__init__()
        self.title_text = title
        self.source = source
        self.source_label = source_label
        self.local = source == LOCAL_SOURCE
        self.current = (os.path.expanduser(start) if start else str(HOME)) if self.local else start.strip("/")
        self.folders: list[str] = []

    def _shown(self, path: str) -> str:
        return path if self.local else source_location(self.source, path)

    def _child(self, name: str) -> str:
        return os.path.join(self.current, name) if self.local else "/".join(p for p in (self.current, name) if p)

    def _parent_path(self) -> str:
        if self.local:
            return str(Path(self.current).parent)
        return self.current.rpartition("/")[0]

    def compose(self) -> ComposeResult:
        with Container(id="modal-box-wide"):
            yield Label(f"{self.title_text} — {self.source_label}", classes="modal-title")
            yield Label("", id="fb-current")
            with Horizontal(classes="toolbar"):
                yield Button("⬆ Up", id="fb-up")
                yield Input(placeholder="Type a folder path and press Enter to jump there", id="fb-input")
            yield Label("", id="fb-status")
            yield DataTable(id="fb-table")
            with Horizontal(classes="modal-buttons"):
                yield Button("✔ Select Highlighted Folder", variant="success", id="fb-select")
                yield Button("Use Current Folder", variant="primary", id="fb-select-current")
                yield Button("Cancel", id="fb-cancel")

    def on_mount(self) -> None:
        t = self.query_one("#fb-table", DataTable)
        t.add_columns("Folder")
        t.cursor_type = "row"
        self._load(self.current)

    def _load(self, path: str) -> None:
        self.current = path
        self.folders = []
        self.query_one("#fb-current", Label).update(f"Current folder: [bold]{self._shown(path)}[/bold]")
        self.query_one("#fb-status", Label).update("⏳ Listing folders…" + ("" if self.local else " (asking rclone)"))
        self.query_one("#fb-table", DataTable).clear()
        self.query_one("#fb-up", Button).disabled = (path in ("", "/")) if not self.local else path == "/"
        self._update_select_buttons()
        self._list_worker(path)

    @work(thread=True, exclusive=True)
    def _list_worker(self, path: str) -> None:
        folders, err = list_subfolders(self.source, path)
        self.app.call_from_thread(self._show_folders, path, folders, err)

    def _show_folders(self, path: str, folders: list[str], err: str) -> None:
        if path != self.current or not self.is_mounted:
            return  # the user already moved on to another folder
        self.folders = folders
        t = self.query_one("#fb-table", DataTable)
        t.clear()
        for name in folders:
            t.add_row(f"📁 {name}")
        status = self.query_one("#fb-status", Label)
        if err:
            status.update(f"[red]Couldn't list this folder: {err}[/red]")
        elif not folders:
            status.update("[dim]No subfolders here — 'Use Current Folder' picks this one.[/dim]")
        else:
            status.update(f"{len(folders)} folder(s). Arrow keys highlight · Enter/click opens · "
                          "✔ picks the highlighted folder · 'Use Current Folder' picks the one you're in.")
        t.focus()
        self._update_select_buttons()

    def _highlighted(self) -> str | None:
        t = self.query_one("#fb-table", DataTable)
        idx = t.cursor_row
        if self.folders and idx is not None and 0 <= idx < len(self.folders):
            return self._child(self.folders[idx])
        return None

    @staticmethod
    def _short(path: str) -> str:
        name = path.rstrip("/").rsplit("/", 1)[-1] or path
        return name if len(name) <= 28 else name[:25] + "…"

    def _update_select_buttons(self) -> None:
        hl = self._highlighted()
        sel = self.query_one("#fb-select", Button)
        sel.disabled = hl is None
        sel.label = f"✔ Select '{self._short(hl)}'" if hl else "✔ Select Highlighted Folder"
        cur = self.current or (self.source if not self.local else "/")
        self.query_one("#fb-select-current", Button).label = f"Use Current Folder ('{self._short(cur)}')"

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        event.stop()
        self._update_select_buttons()

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        event.stop()  # don't let the app's copy-row-to-clipboard handler see this
        idx = event.cursor_row
        if 0 <= idx < len(self.folders):
            self._load(self._child(self.folders[idx]))

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        val = event.value.strip()
        if not val:
            return
        if self.local:
            target = os.path.expanduser(val)
            self._load(target if os.path.isabs(target) else os.path.join(self.current, target))
        else:
            if val.startswith(self.source):
                val = val[len(self.source):]
            self._load(val.strip("/"))
        event.input.value = ""

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if event.button.id == "fb-up":
            self._load(self._parent_path())
        elif event.button.id == "fb-select":
            # The highlighted row — what people expect "Select" to mean (it used to return the
            # folder you were *in*, e.g. /home/you instead of the highlighted /home/you/Photos).
            self.dismiss(self._highlighted() or self.current)
        elif event.button.id == "fb-select-current":
            self.dismiss(self.current)
        elif event.button.id == "fb-cancel":
            self.dismiss(None)


def add_folder_to_textarea(screen, area) -> None:
    """Open the folder browser and append the chosen folder as a new line of `area`."""
    lines = parse_source_lines(area.text)
    start = lines[-1] if lines else str(HOME)

    def chosen(path: str | None) -> None:
        if not path:
            return
        cur = parse_source_lines(area.text)
        if path not in cur:
            cur.append(path)
        area.load_text("\n".join(cur))

    screen.app.push_screen(FolderBrowserModal(LOCAL_SOURCE, "Local disk", start,
                                              title="📂 Add a Folder to Back Up"), chosen)


def split_checkbox_label(text: str, limit: int = 70) -> tuple[str, str]:
    """Split a long checkbox label into (short label, explanation shown below it)."""
    if len(text) <= limit:
        return text, ""
    i = text.find(" — ")
    if 0 < i <= limit:
        rest = text[i + 3:].strip()
        return text[:i].rstrip(), rest[:1].upper() + rest[1:]
    if text.endswith(")"):
        i = text.rfind(" (")
        if 0 < i <= limit:
            rest = text[i + 2:-1].strip()
            return text[:i].rstrip(), rest[:1].upper() + rest[1:]
    cut = text.rfind(" ", 0, limit)
    return text[:cut] + "…", "…" + text[cut + 1:]


class FormModal(ModalScreen[dict | None]):
    """Generic form used by the snapshot, Borg/Kopia/Tar, Clonezilla and restore dialogs.

    fields: list of dicts with "kind" in {input, select, checkbox, note, text}.
      input:    id, label, value, placeholder, password, disabled
      select:   id, label, options [(label, value)], value
      checkbox: id, label, value
      note:     value (markup line)          text: value (read-only scrollable box)
    validate(values) -> error message or None. Returns {} when there are no fields.
    """

    def __init__(self, title: str, fields: list[dict], confirm_label: str = "OK",
                 confirm_variant: str = "primary", validate=None):
        super().__init__()
        self.title_text = title
        self.fields = fields
        self.confirm_label = confirm_label
        self.confirm_variant = confirm_variant
        self.validate = validate

    def compose(self) -> ComposeResult:
        with Container(id="modal-box-wide"):
            yield Label(self.title_text, classes="modal-title")
            for f in self.fields:
                kind = f["kind"]
                if kind == "note":
                    yield Label(f["value"])
                elif kind == "text":
                    yield TextArea(f["value"], read_only=True, classes="form-text")
                elif kind == "input":
                    yield Label(f["label"])
                    yield Input(
                        value=str(f.get("value", "")),
                        placeholder=f.get("placeholder", ""),
                        password=bool(f.get("password")),
                        disabled=bool(f.get("disabled")),
                        id=f"f-{f['id']}",
                    )
                elif kind == "select":
                    yield Label(f["label"])
                    opts = f["options"]
                    if not opts:
                        yield Label("[red]Nothing available to choose from.[/red]")
                        continue
                    values = [v for _, v in opts]
                    val = f.get("value") if f.get("value") in values else values[0]
                    yield Select(opts, value=val, allow_blank=False, id=f"f-{f['id']}")
                elif kind == "paths":
                    yield Label(f["label"])
                    yield TextArea("\n".join(f.get("value") or []), id=f"f-{f['id']}", classes="form-paths")
                    with Horizontal(classes="toolbar"):
                        yield Button("📂 Add Folder…", variant="primary", id=f"f-{f['id']}-add")
                        yield Label("[dim]One folder per line — type paths or add them with the browser.[/dim]",
                                    classes="inline-chk")
                elif kind == "checkbox":
                    # Checkbox labels can't wrap: keep the box label short, explain underneath.
                    short, rest = split_checkbox_label(f["label"])
                    yield Checkbox(short, value=bool(f.get("value")), id=f"f-{f['id']}")
                    if rest:
                        yield Label(rest, classes="check-hint")
            with Horizontal(classes="modal-buttons"):
                yield Button(self.confirm_label, variant=self.confirm_variant, id="form-ok")
                yield Button("Cancel", id="form-cancel")

    def on_select_changed(self, event: Select.Changed) -> None:
        event.stop()
        if event.select.id == "f-sched-preset" and event.value != Select.BLANK and str(event.value) != "CUSTOM":
            try:
                self.query_one("#f-sched-custom", Input).value = str(event.value)
            except Exception:
                pass

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if event.button.id == "form-cancel":
            self.dismiss(None)
            return
        bid = event.button.id or ""
        if bid.startswith("f-") and bid.endswith("-add"):
            add_folder_to_textarea(self, self.query_one(f"#{bid[:-4]}", TextArea))
            return
        if bid != "form-ok":
            return
        values: dict = {}
        for f in self.fields:
            if f["kind"] not in ("input", "select", "checkbox", "paths"):
                continue
            try:
                w = self.query_one(f"#f-{f['id']}")
            except Exception:
                continue
            if isinstance(w, Input):
                values[f["id"]] = w.value if f.get("password") else w.value.strip()
            elif isinstance(w, Select):
                values[f["id"]] = "" if w.value == Select.BLANK else str(w.value)
            elif isinstance(w, Checkbox):
                values[f["id"]] = bool(w.value)
            elif isinstance(w, TextArea):
                values[f["id"]] = parse_source_lines(w.text)
        if self.validate:
            err = self.validate(values)
            if err:
                self.app.notify(err, severity="error", timeout=8)
                return
        self.dismiss(values)


# --- MAIN TUI APP ---
class BackupManagerApp(App):
    TITLE = "Backup Manager"
    SUB_TITLE = f"v{APP_VERSION} · rclone · restic · borg · kopia · snapshots"
    CSS = """
    /* Textual's default "tall" borders are drawn with partial-block characters that many terminal
       fonts render a little too wide/narrow, so boxes looked notched (sticking out on the left,
       cut in on the right). Plain rounded line borders render evenly everywhere. */
    Input, TextArea {
        border: round $primary 60%;
    }
    Input:focus, TextArea:focus {
        border: round $accent;
    }
    Input.-invalid {
        border: round $error 60%;
    }
    Input.-invalid:focus {
        border: round $error;
    }
    SelectCurrent {
        border: round $primary 60%;
    }
    Select:focus > SelectCurrent {
        border: round $accent;
    }
    SelectOverlay {
        border: round $accent;
    }
    ModalScreen {
        align: center middle;
    }
    NavMenuModal {
        align: left top;
        background: $background 40%;
    }
    #nav-menu-box {
        margin: 3 0 0 1;
        width: auto;
        height: auto;
        border: round $accent;
        background: $panel;
    }
    #nav-menu-cats {
        width: auto;
        height: auto;
        border-right: solid $primary;
    }
    #nav-menu-tools {
        width: auto;
        height: auto;
    }
    .nav-tools-group {
        width: auto;
        height: auto;
    }
    .nav-tools-group.hidden {
        display: none;
    }
    .nav-cat, .nav-tool {
        width: 100%;
        min-width: 28;
        height: 1;
        border: none;
        background: $panel;
        content-align: left middle;
        text-style: none;
        padding: 0 1;
    }
    .nav-tool {
        min-width: 44;
    }
    .nav-cat.nav-active {
        background: $primary 60%;
        text-style: bold;
    }
    .nav-cat:hover, .nav-tool:hover, .nav-cat:focus, .nav-tool:focus {
        background: $accent;
        text-style: bold;
    }
    #modal-box {
        width: 90;
        max-width: 96%;
        height: auto;
        max-height: 90%;
        overflow-y: auto;
        border: thick $accent;
        background: $surface;
        padding: 1 2;
    }
    #modal-box-wide {
        width: 120;
        max-width: 96%;
        height: auto;
        max-height: 92%;
        overflow-y: auto;
        border: thick $accent;
        background: $surface;
        padding: 1 2;
    }
    /* Labels size to their content by default, so long lines (install commands, paths,
       hints) were clipped at the modal edge. Make them fill the box so the text wraps. */
    #modal-box Label, #modal-box-wide Label {
        width: 100%;
    }
    /* Checkbox labels are one line sized to their text, so long ones were cut off at the
       dialog edge. Full width + auto height lets them wrap. */
    #modal-box Checkbox, #modal-box-wide Checkbox {
        width: 100%;
        height: auto;
    }
    .modal-buttons Button {
        width: auto;
    }
    #dep-cmd {
        height: 5;
        border: solid $warning;
        background: $surface-darken-1;
    }
    .form-row {
        height: auto;
        width: 100%;
    }
    .form-col {
        width: 1fr;
        height: auto;
        margin-right: 1;
    }
    .modal-title {
        text-style: bold;
        color: $accent;
        margin-bottom: 1;
    }
    .modal-buttons {
        margin-top: 1;
        height: auto;
        align: right middle;
    }
    .modal-buttons Button {
        margin-left: 1;
    }
    #top-nav-bar {
        height: auto;
        background: $panel;
        border-bottom: solid $primary;
        padding: 0 1;
        align: left middle;
    }
    #nav-menu {
        min-width: 14;
        margin-right: 1;
        text-style: bold;
    }
    #nav-location-wrap {
        width: 1fr;
        height: auto;
        align: center middle;
    }
    /* The page you're on, centred in a coloured box. */
    #nav-location {
        width: auto;
        padding: 0 2;
        background: #7e3fb4;
        color: #ffffff;
        text-style: bold;
        border: round #b783e6;
    }
    #btn-help, #btn-about {
        min-width: 10;
        margin-left: 1;
    }
    .help-box {
        height: 90%;
    }
    #help-scroll {
        height: 1fr;
        overflow-y: auto;
    }
    #home-md {
        height: auto;
        margin: 0 1;
    }
    #btn-check-current-deps {
        text-style: bold;
    }
    #btn-check-current-deps.dep-ok {
        background: $success-darken-2;
        color: $text;
    }
    #btn-check-current-deps.dep-warn {
        background: $warning-darken-2;
        color: $text;
    }
    #btn-check-current-deps.dep-flash-red {
        background: $error;
        color: $text;
    }
    #btn-check-current-deps.dep-flash-yellow {
        background: $warning;
        color: $background;
    }
    #content-switcher {
        height: 1fr;
    }
    .view-pane {
        height: 1fr;
        padding: 0 1;
    }
    .toolbar {
        height: auto;
        margin: 1 0;
        align: left middle;
    }
    .toolbar Button {
        margin-right: 1;
        min-width: 6;
    }
    /* Textual doesn't wrap rows of buttons; anything past the right edge used to be cut off.
       Let toolbars scroll sideways on narrow terminals so every button stays reachable. */
    .toolbar, .modal-buttons {
        overflow-x: auto;
        overflow-y: hidden;
        scrollbar-size-horizontal: 1;
    }
    .section-header {
        text-style: bold;
        color: $accent;
        margin-top: 1;
    }
    #log-unit-select {
        width: 34;
        margin-right: 1;
    }
    .inline-chk {
        width: auto;
        margin-right: 1;
        border: none;
        padding: 0 1;
    }
    #log-viewer {
        height: 1fr;
        border: solid $primary;
        background: $surface-darken-1;
        padding: 0 1;
    }
    #log-selectable, #snap-text {
        height: 22;
        border: solid $accent;
        background: $surface-darken-1;
    }
    .hidden {
        display: none;
    }
    #status-bar {
        dock: bottom;
        height: 1;
        background: $primary-darken-2;
        color: $text;
        padding: 0 1;
    }
    #syncs-table {
        height: 1fr;
    }
    #active-jobs-table {
        height: 10;
        border: solid $warning;
    }
    #zfs-pools-table, #btrfs-fs-table {
        height: 8;
        border: solid $primary;
    }
    DataTable {
        height: 1fr;
    }
    .hint {
        color: $text-muted;
        margin-top: 1;
        width: 100%;
    }
    /* Labels size to their text by default, so long page headers were cut off at the edge. */
    .view-pane > Label {
        width: 100%;
    }
    .form-text {
        height: 14;
        border: solid $accent;
        background: $surface-darken-1;
    }
    #disc-remote {
        width: 34;
        margin-right: 1;
    }
    #disc-path {
        width: 1fr;
        margin-right: 1;
    }
    .sync-kind {
        width: 34;
        margin-right: 1;
    }
    .sync-path {
        width: 1fr;
        margin-right: 1;
    }
    .sync-browse {
        width: auto;
    }

    /* ---------- Windows 95 / 98 theme extras ---------- */
    App.-win95 Screen {
        background: #008080;
    }
    App.-win95 Header {
        background: #000080;
        color: #ffffff;
        text-style: bold;
    }
    App.-win95 #top-nav-bar {
        background: #c0c0c0;
        border-bottom: solid #808080;
    }
    App.-win95 .view-pane {
        background: #c0c0c0;
        color: #000000;
        margin: 1 1 0 1;
        border-top: solid #ffffff;
        border-left: solid #ffffff;
        border-bottom: solid #404040;
        border-right: solid #404040;
    }
    App.-win95 Button {
        background: #c0c0c0;
        color: #000000;
        text-style: none;
        border-top: solid #ffffff;
        border-left: solid #ffffff;
        border-bottom: solid #404040;
        border-right: solid #404040;
    }
    App.-win95 Button:hover {
        background: #d4d0c8;
    }
    App.-win95 Button:focus {
        text-style: bold underline;
    }
    App.-win95 Button.-active {
        border-top: solid #404040;
        border-left: solid #404040;
        border-bottom: solid #ffffff;
        border-right: solid #ffffff;
    }
    App.-win95 Button:disabled {
        color: #808080;
    }
    App.-win95 Input, App.-win95 TextArea, App.-win95 SelectCurrent {
        background: #ffffff;
        color: #000000;
        border-top: solid #808080;
        border-left: solid #808080;
        border-bottom: solid #ffffff;
        border-right: solid #ffffff;
    }
    App.-win95 Input:focus, App.-win95 TextArea:focus, App.-win95 Select:focus > SelectCurrent {
        border-top: solid #000000;
        border-left: solid #000000;
    }
    App.-win95 SelectOverlay {
        background: #ffffff;
        color: #000000;
        border: solid #000000;
    }
    App.-win95 DataTable {
        background: #ffffff;
        color: #000000;
    }
    App.-win95 DataTable > .datatable--header {
        background: #c0c0c0;
        color: #000000;
        text-style: bold;
    }
    App.-win95 DataTable > .datatable--cursor {
        background: #000080;
        color: #ffffff;
    }
    App.-win95 Checkbox {
        background: #c0c0c0;
        color: #000000;
    }
    App.-win95 #modal-box, App.-win95 #modal-box-wide {
        background: #c0c0c0;
        color: #000000;
        border-top: thick #ffffff;
        border-left: thick #ffffff;
        border-bottom: thick #404040;
        border-right: thick #404040;
    }
    /* Dialog titles look like a Windows title bar. */
    App.-win95 .modal-title {
        width: 100%;
        background: #000080;
        color: #ffffff;
        padding: 0 1;
    }
    App.-win95 #nav-location {
        background: #000080;
        color: #ffffff;
        border: solid #ffffff;
    }
    App.-win95 #nav-menu-box {
        background: #c0c0c0;
        border-top: solid #ffffff;
        border-left: solid #ffffff;
        border-bottom: solid #404040;
        border-right: solid #404040;
    }
    App.-win95 .nav-cat, App.-win95 .nav-tool {
        background: #c0c0c0;
        color: #000000;
        border: none;
    }
    App.-win95 .nav-cat:hover, App.-win95 .nav-tool:hover, App.-win95 .nav-cat:focus,
    App.-win95 .nav-tool:focus, App.-win95 .nav-cat.nav-active {
        background: #000080;
        color: #ffffff;
    }
    App.-win95 .hint, App.-win95 .check-hint {
        color: #404040;
    }
    App.-win95 .section-header {
        color: #000080;
    }
    App.-win95 #status-bar {
        background: #c0c0c0;
        color: #000000;
        border-top: solid #808080;
    }
    App.-win95 RichLog {
        background: #ffffff;
        color: #000000;
    }
    #theme-list {
        height: auto;
        max-height: 24;
        overflow-y: auto;
    }
    #btn-theme {
        min-width: 10;
        margin-left: 1;
    }
    #upd-changelog {
        height: 1fr;
        border: solid $primary;
    }
    #btn-update-available {
        margin-left: 1;
    }
    .form-paths {
        height: 6;
        border: solid $accent;
    }
    .check-hint {
        color: $text-muted;
        padding: 0 0 1 4;
    }
    #s-watch {
        width: 1fr;
    }
    #s-sched {
        width: 40;
        margin-right: 1;
    }
    #s-cron {
        width: 1fr;
    }
    #cfg-scripts-dir {
        width: 1fr;
        margin-right: 1;
    }
    #m-subpath {
        width: 1fr;
        margin-right: 1;
    }
    #m-browse {
        width: auto;
    }
    #m-preset-desc {
        margin-top: 0;
        margin-bottom: 1;
    }
    #cfgbak-source {
        width: 34;
        margin-right: 1;
    }
    #cfgbak-folder {
        width: 1fr;
        margin-right: 1;
    }
    #cfgbak-archives-table {
        height: 8;
        border: solid $primary;
    }
    #disc-target {
        width: 1fr;
        padding: 1 1 0 1;
    }
    .ns-row {
        height: auto;
        width: 100%;
        margin-bottom: 1;
    }
    .ns-row.hidden {
        display: none;
    }
    /* Needs the #modal-box-wide prefix to beat the "dialog labels fill the width" rule. */
    #modal-box-wide .ns-label {
        width: 14;
        padding: 1 1 0 0;
    }
    /* Small inline labels inside dialog rows must stay their natural size; at full width they
       overflowed the row and caused sideways scrollbars. */
    #modal-box .inline-chk, #modal-box-wide .inline-chk {
        width: auto;
    }
    #ns-net, #ns-port-choice, #ns-cidr, #ns-ports, #ns-user, #ns-host {
        width: 1fr;
    }
    #cp-src-kind, #cp-dst-kind, #cp-src-path, #cp-dst-path {
        width: 1fr;
        margin-right: 1;
    }
    #cp-preview {
        width: 100%;
        margin: 1 0;
    }
    .ns-actions {
        align: left middle;
        margin-top: 0;
        margin-bottom: 1;
    }
    #ns-progress {
        width: 100%;
    }
    #ns-status {
        width: 100%;
    }
    #ns-table {
        height: 12;
        border: solid $primary;
    }

    #fb-current, #fb-status {
        width: 100%;
    }
    #fb-input {
        width: 1fr;
    }
    #fb-table {
        height: 16;
        border: solid $primary;
    }
    #disc-depth {
        width: 8;
        margin-right: 1;
    }
    #disc-progress-row {
        height: auto;
        margin-bottom: 1;
    }
    #disc-progress {
        width: 1fr;
        margin-right: 2;
    }
    #disc-progress-label {
        width: 100%;
        margin-bottom: 1;
    }
    #zsnap-table, #bsnap-table, #cz-images-table {
        height: 1fr;
    }
    #zsched-table, #bsched-table, #cz-locs-table {
        height: 8;
        border: solid $primary;
    }
    """

    BINDINGS = [
        Binding("q", "quit", "Quit"),
        Binding("m", "open_menu", "Menu"),
        Binding("f1", "show_help", "Help"),
        Binding("r", "refresh_all", "Refresh"),
        # Work everywhere, even while typing in a text box or with a dialog open.
        Binding("ctrl+q", "quit", "Quit", show=False, priority=True),
        Binding("ctrl+r", "refresh_all", "Refresh", show=False, priority=True),
        Binding("escape", "leave_field", "Leave field", show=False),
    ]

    def query_one(self, selector, expect_type=None):  # type: ignore[override]
        """App code only ever targets widgets on the main screen.

        App.query_one() searches the *active* screen, so while any dialog was open, timers and
        background-scan callbacks (progress strip, active-jobs table, scan results) couldn't find
        their widgets and raised NoMatches, which crashes a Textual app.
        """
        stack = self.screen_stack
        base = stack[0] if stack else self.screen
        if expect_type is None:
            return base.query_one(selector)
        return base.query_one(selector, expect_type)

    @contextmanager
    def suspend(self):
        """Mark intentional pauses (sudo, ssh-copy-id…) so the freeze recorder ignores them."""
        self._in_suspend = True
        try:
            with super().suspend():
                yield
        finally:
            self._in_suspend = False
            self._heartbeat = time.monotonic()

    FREEZE_LOG = CONFIG_DIR / "freeze-reports.log"
    FREEZE_THRESHOLD_SECONDS = 8.0

    def _beat(self) -> None:
        now = time.monotonic()
        if self._freeze_started is not None:
            lasted = now - self._freeze_started
            self._freeze_started = None
            self.notify(f"The screen was unresponsive for about {lasted:.0f}s. Details were saved to "
                        f"{self.FREEZE_LOG} — please share that file.", severity="warning", timeout=12)
        self._heartbeat = now

    def _start_freeze_watchdog(self) -> None:
        """Background thread: if the UI loop stops ticking, record where every thread is stuck."""
        self.set_interval(1.0, self._beat)

        def watch() -> None:
            while True:
                time.sleep(1.0)
                lag = time.monotonic() - self._heartbeat
                if self._in_suspend or lag < self.FREEZE_THRESHOLD_SECONDS or self._freeze_started is not None:
                    continue
                self._freeze_started = self._heartbeat
                try:
                    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
                    with open(self.FREEZE_LOG, "a") as fh:
                        fh.write(f"\n===== UI unresponsive for {lag:.1f}s at {datetime.now():%Y-%m-%d %H:%M:%S} "
                                 f"(view: {self.current_view}) =====\n")
                        fh.flush()
                        faulthandler.dump_traceback(file=fh, all_threads=True)
                except Exception:
                    pass

        threading.Thread(target=watch, name="freeze-watchdog", daemon=True).start()

    def action_refresh_all(self) -> None:
        # 'r' was bound to "refresh_all" but no action_refresh_all existed, so it did nothing.
        self.refresh_all()
        if self.current_view in ("view-zfs", "view-btrfs"):
            pass  # refresh_all already rescans the visible filesystem view
        elif self.current_view == "view-syncs":
            self.refresh_active_jobs_table()
        else:
            self._on_extra_view_opened(self.current_view)
        self.set_status(f"🔄 Refreshed ({datetime.now():%H:%M:%S}).")

    def action_leave_field(self) -> None:
        """Esc: step out of a text box / dropdown so single-key shortcuts (q, r) work again."""
        if isinstance(self.screen, ModalScreen):
            return
        self._focus_view_table(self.current_view)

    def _focus_view_table(self, view_id: str) -> None:
        """Put focus on the view's main table.

        After choosing a utility from the top dropdowns, focus stayed on the dropdown (or on a
        text box), which swallowed 'q'/'r'. A table doesn't use those keys.
        """
        try:
            pane = self.query_one(f"#{view_id}")
            tables = list(pane.query(DataTable))
            if tables:
                tables[0].focus()
            else:
                self.screen_stack[0].set_focus(None)
        except Exception:
            pass

    def __init__(self):
        super().__init__()
        self.state = load_state()
        self.remotes_list: list[dict] = []
        self.active_jobs: list[dict] = []
        self.zfs_pools: list[dict] = []
        self.zfs_datasets: list[dict] = []
        self.btrfs_filesystems: list[dict] = []
        self.btrfs_subvolumes: list[dict] = []
        self.btrfs_mounts: list[dict] = []
        self.current_view: str = "view-home"
        self._dep_report: dict = {}
        self._dep_flashing = False
        self._core_env_problems: list[str] | None = None
        self.journal_proc: asyncio.subprocess.Process | None = None
        self.file_proc: asyncio.subprocess.Process | None = None
        self.log_streaming: bool = True
        self.tail_sync_files: bool = True
        self.select_mode: bool = False
        self.selected_log_unit: str = "ALL"
        self.raw_log_buffer: deque[str] = deque(maxlen=2500)
        self._log_pending: list[str] = []
        self._heartbeat = time.monotonic()
        self._in_suspend = False
        self._freeze_started: float | None = None
        self._freeze_reported_at: float | None = None

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Horizontal(id="top-nav-bar"):
            yield Button(NAV_MENU_BUTTON, variant="primary", id="nav-menu")
            with Horizontal(id="nav-location-wrap"):
                yield Label(nav_location("view-home"), id="nav-location")
            yield Button("Checking dependencies…", id="btn-check-current-deps")
            yield Button("⬆ Update", variant="success", id="btn-update-available", classes="hidden")
            yield Button("🎨 Theme", id="btn-theme")
            yield Button("❓ Help", id="btn-help")
            yield Button("ℹ️ About", id="btn-about")

        with ContentSwitcher(initial="view-home", id="content-switcher"):
            with Vertical(id="view-home", classes="view-pane"):
                with Vertical(id="help-scroll"):
                    yield Markdown(help_for("view-home"), id="home-md")
                with Horizontal(classes="toolbar"):
                    yield Button("☰ Open the Menu", variant="primary", id="btn-home-menu")
                    yield Button("☁️ Rclone Remotes", id="btn-home-go-view-remotes")
                    yield Button("🔁 Sync Jobs", id="btn-home-go-view-syncs")
                    yield Button("🛡️ Restic Backups", id="btn-home-go-view-restic")
                    yield Button("🔑 SSH", id="btn-home-go-view-ssh")
                    yield Button("💾 Config Backup", id="btn-home-go-view-cfgbak")
                    yield Button("🎨 Change Theme", id="btn-home-theme")
            with Vertical(id="view-remotes", classes="view-pane"):
                with Horizontal(classes="toolbar"):
                    yield Button("Launch 'rclone config' Wizard", variant="primary", id="btn-rclone-config")
                    yield Button("🗂️ Mount Selected Remote…", variant="success", id="btn-remote-mount")
                    yield Button("🔁 Sync Selected Remote…", variant="success", id="btn-remote-sync")
                    yield Button("🔎 Find Backups on Selected Remote…", variant="primary", id="btn-remote-find-backups")
                    yield Button("- Remove Selected Remote", variant="error", id="btn-del-remote")
                    yield Button("Scan Existing Mount & Sync Services", variant="success", id="btn-scan-services")
                    yield Button("Scan All Dependencies", variant="warning", id="btn-scan-deps")
                    yield Button("Refresh", id="btn-refresh-remotes")
                yield DataTable(id="remotes-table")

            with Vertical(id="view-mounts", classes="view-pane"):
                with Horizontal(classes="toolbar"):
                    yield Button("+ Add Mount", variant="success", id="btn-add-mount")
                    yield Button("Edit & Optimize Selected", variant="warning", id="btn-edit-mount")
                    yield Button("Scan & Fix Stale Mounts", variant="warning", id="btn-fix-stale-mounts")
                    yield Button("Inspect Crash Reasons", variant="primary", id="btn-diagnose-mounts")
                    yield Button("- Remove Selected", variant="error", id="btn-del-mount")
                    yield Button("Start / Restart", variant="primary", id="btn-start-mount")
                    yield Button("Stop", id="btn-stop-mount")
                yield DataTable(id="mounts-table")

            with Vertical(id="view-syncs", classes="view-pane"):
                with Horizontal(classes="toolbar"):
                    yield Button("+ Add Sync Job", variant="success", id="btn-add-sync")
                    yield Button("Edit Job", variant="primary", id="btn-edit-sync")
                    yield Button("- Remove Job", variant="error", id="btn-del-sync")
                    yield Button("▶ Sync Selected Now", variant="primary", id="btn-sync-now")
                    yield Button("Rebuild Two-Way Baseline…", variant="warning", id="btn-bisync-resync")
                    yield Button("🧷 Create Missing .sync Markers", variant="warning", id="btn-sync-markers")
                    yield Button("Audit & Optimize", variant="warning", id="btn-audit-sync")
                with Horizontal(classes="toolbar"):
                    yield Label("Sync jobs: checking...", id="sync-svc-status-label")
                    yield Button("🔄 Restart Selected Real-time Job", variant="primary", id="btn-restart-sync")
                    yield Button("📜 View Script", id="btn-sync-viewscript")
                    yield Button("🔍 Re-check Markers", id="btn-sync-checkmarkers")
                with Horizontal(classes="toolbar"):
                    yield Button("📋 Copy Files…", variant="success", id="btn-copy-files")
                    yield Label("[dim]One-off rclone copy between any local folder or remote — browse or type "
                                "both paths. Nothing is deleted at the destination.[/dim]", classes="inline-chk")
                yield DataTable(id="syncs-table")

                yield Label("⚡ Active Running Sync Jobs (Live RC Telemetry — Refreshes every 2s):", classes="section-header")
                with Horizontal(classes="toolbar"):
                    yield Button("Safely Stop Selected Job (SIGINT)", variant="error", id="btn-stop-active-job")
                    yield Button("Safely Stop All Active Jobs", variant="warning", id="btn-stop-all-jobs")
                    yield Button("Refresh Jobs", id="btn-refresh-jobs")
                yield DataTable(id="active-jobs-table")

            with Vertical(id="view-settings", classes="view-pane"):
                yield Label("Discord Webhook URL (leave blank to disable):")
                yield Input(value=self.state["discord_webhook"], id="cfg-webhook")
                yield Label("Default wait after the last local change before syncing, seconds (jobs can override):")
                yield Input(value=str(self.state["settle_seconds"]), id="cfg-settle")
                yield Label("Default 'sync anyway after' while files keep changing, seconds (jobs can override):")
                yield Input(value=str(self.state["max_wait_seconds"]), id="cfg-maxwait")
                yield Label("Default remote check interval for real-time jobs that watch a remote side, seconds "
                            "(e.g. 900 = 15m, 0 = never; jobs can override):")
                yield Input(value=str(self.state.get("bisync_poll_seconds", 900)), id="cfg-bisync-poll")
                yield Label("Max Concurrent Rclone Jobs:")
                yield Input(value=str(self.state["max_concurrent_jobs"]), id="cfg-jobs")
                yield Checkbox(
                    "Automatically fix stale/blocking user mounts on TUI startup",
                    value=bool(self.state.get("auto_fix_stale_mounts", True)),
                    id="cfg-autofix-mounts",
                )
                yield Label("Folder for generated sync scripts (one rclone-sync-<job>.sh per job):")
                with Horizontal(classes="toolbar"):
                    yield Input(value=str(sync_scripts_dir(self.state)), id="cfg-scripts-dir")
                    yield Button("📂 Browse…", id="btn-settings-browse-scripts")
                yield Label("[dim]Root-scheduled jobs always keep their script in /usr/local/lib/backupmanager. "
                            "Each job's own trigger (manual, real-time or cron) is set in the job itself.[/dim]")
                yield Button("Save & Regenerate Sync Scripts", variant="primary", id="btn-save-settings")

            with Vertical(id="view-restic", classes="view-pane"):
                with Horizontal(classes="toolbar"):
                    yield Button("+ Add Restic Backup Job", variant="success", id="btn-add-restic")
                    yield Button("Edit Selected Job", variant="primary", id="btn-edit-restic")
                    yield Button("Backup Now", variant="success", id="btn-run-restic")
                    yield Button("View Snapshots", variant="primary", id="btn-snap-restic")
                    yield Button("Prune Now", variant="warning", id="btn-prune-restic")
                    yield Button("Restore…", variant="warning", id="btn-restic-restore")
                    yield Button("🗂️ Destinations…", variant="primary", id="btn-restic-dests")
                    yield Button("Enable / Toggle Timer", variant="primary", id="btn-toggle-restic-timer")
                    yield Button("- Remove Job", variant="error", id="btn-del-restic")
                yield DataTable(id="restic-table")

            with Vertical(id="view-zfs", classes="view-pane"):
                with Horizontal(classes="toolbar"):
                    yield Button("+ Create Dataset / Zvol", variant="success", id="btn-zfs-create")
                    yield Button("Edit Properties / Mountpoint / Tune", variant="primary", id="btn-zfs-edit")
                    yield Button("SQL OLTP Tune Preset", variant="warning", id="btn-zfs-tune-sql")
                    yield Button("Refresh ZFS", id="btn-zfs-refresh")
                yield Label("ZFS Pools:", classes="section-header")
                yield DataTable(id="zfs-pools-table")
                yield Label("ZFS Filesystems & Volumes:", classes="section-header")
                yield DataTable(id="zfs-datasets-table")

            with Vertical(id="view-btrfs", classes="view-pane"):
                with Horizontal(classes="toolbar"):
                    yield Button("+ Create Subvolume", variant="success", id="btn-btrfs-create")
                    yield Button("Edit Properties / Mountpoint / Tune", variant="primary", id="btn-btrfs-edit")
                    yield Button("SQL OLTP Tune Preset", variant="warning", id="btn-btrfs-tune-sql")
                    yield Button("Refresh Btrfs", id="btn-btrfs-refresh")
                yield Label("Btrfs Filesystems:", classes="section-header")
                yield DataTable(id="btrfs-fs-table")
                yield Label("Btrfs Subvolumes & Mountpoints:", classes="section-header")
                yield DataTable(id="btrfs-subvols-table")

            yield from self._compose_ssh_pane()
            yield from self._compose_ssh_connect_pane()
            yield from self._compose_extra_panes()
            yield from self._compose_cfgbak_pane()
            yield from self._compose_updates_pane()

            with Vertical(id="view-logs", classes="view-pane"):
                with Horizontal(classes="toolbar"):
                    yield Select(
                        [("All Rclone & Backup Services", "ALL")],
                        value="ALL",
                        allow_blank=False,
                        id="log-unit-select",
                    )
                    yield Checkbox("Tail sync-*.log", value=True, id="chk-tail-file", classes="inline-chk")
                    yield Checkbox("Select & Copy Mode", value=False, id="chk-select-mode", classes="inline-chk")
                    yield Button("Copy Selection", variant="success", id="btn-copy-selected")
                    yield Button("Copy Errors", variant="error", id="btn-copy-errors")
                    yield Button("Copy Last 50", variant="primary", id="btn-copy-recent")
                    yield Button("Pause Stream", variant="warning", id="btn-toggle-stream")
                    yield Button("Clear", id="btn-clear-logs")
                yield RichLog(id="log-viewer", highlight=False, markup=True, wrap=True, max_lines=2500)
                yield TextArea("", read_only=True, show_line_numbers=True, id="log-selectable", classes="hidden")

        yield Static("Ready.", id="status-bar")
        yield Footer()

    def on_mount(self) -> None:
        rt = self.query_one("#remotes-table", DataTable)
        rt.add_columns("Remote Name", "Type", "Used In")
        rt.cursor_type = "row"

        mt = self.query_one("#mounts-table", DataTable)
        mt.add_columns("Service Unit", "Remote", "Mount Point", "VFS / Cache", "Health & Suggestions", "Status")
        mt.cursor_type = "row"

        st = self.query_one("#syncs-table", DataTable)
        st.add_columns("Job", "Mode", "Path 1", "Path 2", "Runs", "Status", "Last Run", ".sync Markers (1 · 2)")
        st.cursor_type = "row"

        ajt = self.query_one("#active-jobs-table", DataTable)
        ajt.add_columns("PID", "Source", "Destination", "Progress", "Speed", "ETA", "Elapsed", "Current Transfer")
        ajt.cursor_type = "row"

        rst = self.query_one("#restic-table", DataTable)
        rst.add_columns("Job Slug", "Source", "Repository", "Schedule", "Retention (D/W/M)", "Timer Status")
        rst.cursor_type = "row"

        zpt = self.query_one("#zfs-pools-table", DataTable)
        zpt.add_columns("Pool", "Size", "Allocated", "Free", "Health")
        zpt.cursor_type = "row"

        zdt = self.query_one("#zfs-datasets-table", DataTable)
        zdt.add_columns("Name", "Type", "Used", "Avail", "Mountpoint", "Compression", "Record / Volblock")
        zdt.cursor_type = "row"

        bft = self.query_one("#btrfs-fs-table", DataTable)
        bft.add_columns("UUID", "Total", "Used", "Devices")
        bft.cursor_type = "row"

        bst = self.query_one("#btrfs-subvols-table", DataTable)
        bst.add_columns("ID", "Parent ID", "Path", "Mountpoint", "Root Mount")
        bst.cursor_type = "row"

        self._setup_extra_tables()
        self._setup_ssh_tables()

        summary = scan_existing_services(self.state)
        stale_report = scan_stale_and_conflicting_mounts(self.state)
        sys_units = stale_report["conflicting_system_units"]
        issues = stale_report["issues"]

        if self.state.get("auto_fix_stale_mounts", True) and issues and not sys_units:
            self._execute_stale_mount_fix(stale_report, quiet_startup=True)
        else:
            self.refresh_all()
            self.refresh_active_jobs_table()
            self.restart_log_stream()
            if sys_units or issues:
                def handle_startup_stale(action: str | None) -> None:
                    if action == "fix":
                        self._execute_stale_mount_fix(stale_report)

                self.push_screen(StaleMountsModal(stale_report), handle_startup_stale)
                self.set_status(
                    f"⚠️ Found {len(issues)} stale mount(s) & {len(sys_units)} conflicting system unit(s)."
                )
            else:
                self.set_status(
                    f"Ready — {summary['total_mounts']} mount(s), {summary['total_syncs']} sync(s) & {len(self.state.get('restic_jobs', []))} Restic job(s)."
                )

        self.set_interval(2.0, self._tick_active_jobs)
        # 1) One startup scan: can this machine run the TUI and its generated scripts at all?
        # 2) Then the per-utility scan for the view we open on (repeated on every view switch).
        self._focus_view_table("view-home")
        # Startup + per-page dependency scans feed the top-bar indicator (no pop-ups).
        self.update_dependency_indicator("view-home")
        self.set_interval(0.6, self._flash_dependency_indicator)
        self.set_interval(0.25, self._flush_log_entries)
        self._start_freeze_watchdog()
        self._startup_sync_and_mount_fixes()
        self._setup_themes()
        self._maybe_auto_check_updates()

    def _tick_active_jobs(self) -> None:
        # The /proc walk + per-job RC HTTP calls block the UI; only do it when visible.
        if self.current_view == "view-syncs":
            self.refresh_active_jobs_table()
            self._refresh_last_run_column()

    def _refresh_last_run_column(self) -> None:
        """Cheap (one small file per job): keeps 'Last Run' current even for runs shorter than a tick."""
        st = self.query_one("#syncs-table", DataTable)
        jobs = self.state.get("syncs", [])
        if st.row_count != len(jobs):
            return
        for row, j in enumerate(jobs):
            try:
                st.update_cell_at(Coordinate(row, 6), sync_last_run(j))
            except Exception:
                return

    def _switch_to_view(self, view_id: str) -> None:
        if view_id not in VIEW_TO_CATEGORY:
            return
        self.current_view = view_id
        self.query_one("#content-switcher", ContentSwitcher).current = view_id

        self.query_one("#nav-location", Label).update(nav_location(view_id))

        if view_id == "view-zfs":
            self.refresh_zfs_tables()
        elif view_id == "view-btrfs":
            self.refresh_btrfs_tables()
        elif view_id == "view-syncs":
            self.refresh_active_jobs_table()
        self._on_extra_view_opened(view_id)

        # After the dropdown closes it re-focuses itself, so move focus once that has happened.
        self.call_after_refresh(self._focus_view_table, view_id)
        # Re-scan on every visit (tools may have been installed/removed meanwhile).
        self.check_utility_dependencies(view_id, silent_if_ok=True)

    def set_status(self, msg: str) -> None:
        self.query_one("#status-bar", Static).update(msg)

    def _copy_text_with_feedback(self, text: str, label: str) -> None:
        if not text.strip():
            self.set_status(f"Nothing to copy for {label}.")
            return
        self.copy_to_clipboard(text)
        backend, verified = write_system_clipboard(text)
        line_count = len(text.splitlines())
        msg, severity = clipboard_result_message(f"{label} ({line_count} line(s))", backend, verified)
        self.set_status(msg)
        if not verified:
            self.notify(msg.replace("🖥️ Show in Terminal", "Select & Copy Mode"), severity=severity, timeout=12)

    LOG_FLUSH_MAX_LINES = 300

    def _append_log_entry(self, plain_line: str, formatted_markup: str) -> None:
        # Lines are queued and drawn in batches by _flush_log_entries. Writing each line straight
        # into the RichLog froze the UI when a finished sync appended thousands of lines at once.
        self.raw_log_buffer.append(plain_line)
        self._log_pending.append(formatted_markup)

    def _flush_log_entries(self) -> None:
        if not self._log_pending:
            return
        pending, self._log_pending = self._log_pending, []
        skipped = len(pending) - self.LOG_FLUSH_MAX_LINES
        if skipped > 0:
            pending = pending[-self.LOG_FLUSH_MAX_LINES:]
            pending.insert(0, f"[dim]… {skipped} earlier line(s) skipped in this burst "
                              "(the last 2,500 lines are kept for Copy / Select mode) …[/dim]")
        self.query_one("#log-viewer", RichLog).write("\n".join(pending))

    def _sync_selectable_log_view(self) -> None:
        ta = self.query_one("#log-selectable", TextArea)
        ta.load_text("\n".join(self.raw_log_buffer))
        ta.scroll_end(animate=False)

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        if event.data_table.id == "sshc-table":
            h = self._sshc_selected()
            if h:
                self._ssh_open_session(h, self.query_one("#sshc-cmd", Input).value.strip())
            return
        try:
            row_vals = event.data_table.get_row(event.row_key)
            row_text = " | ".join(str(v) for v in row_vals)
            self._copy_text_with_feedback(row_text, "selected table row")
        except Exception:
            pass

    def _deps_for_view(self, view_id: str) -> list[str]:
        deps = list(VIEW_TO_DEPS.get(view_id, []))
        if view_id == "view-cfgbak" and self._cfgbak_source() != LOCAL_SOURCE:
            deps.append("rclone")
        if view_id == "view-logs" and graphical_session():
            deps.append("clipboard")  # the copy buttons; over SSH no clipboard tool could help
        if view_id in ("view-syncs", "view-settings"):
            trig = {j.get("trigger") for j in self.state.get("syncs", [])}
            if "realtime" in trig:
                deps.append("inotifywait")
            if trig & {"cron-user", "cron-root"}:
                deps.append("cron")
            if "cron-root" in trig:
                deps.append("sudo")
        if not self.state.get("discord_webhook"):
            deps = [d for d in deps if d != "curl"]  # only used for Discord notifications
        if view_id == "view-restic":
            # A restic repo on an rclone remote or sftp needs those tools too.
            for rj in self.state.get("restic_jobs", []):
                for r in restic_repos(rj):
                    repo = r.get("repo", "")
                    if repo.startswith("rclone:") and "rclone" not in deps:
                        deps.append("rclone")
                    if repo.startswith("sftp:") and "ssh" not in deps:
                        deps.append("ssh")
        engine = next((e for e, cfg in BACKUP_ENGINES.items() if cfg["view"] == view_id), None)
        if engine:
            for j in self.state.get("backup_jobs", []):
                if j.get("engine") != engine:
                    continue
                for r in restic_repos(j):
                    repo = r.get("repo", "")
                    if repo.startswith("rclone:") or is_rclone_remote(repo):
                        deps.append("rclone")
                    if repo.startswith("ssh://"):
                        deps.append("ssh")
                if engine == "tar":
                    comp_dep = TAR_COMPRESSION.get(j.get("compression", "zstd"), (None, None, None))[2]
                    if comp_dep:
                        deps.append(comp_dep)
                    if j.get("encrypt"):
                        deps.append("gpg")
            if self.state.get("discord_webhook"):
                deps.append("curl")
        if view_id == "view-clonezilla" and any(is_rclone_remote(l) for l in self.state.get("clonezilla_locations", [])):
            deps += ["rclone", "fuse"]
        return list(dict.fromkeys(deps))

    def check_utility_dependencies(
        self,
        view_id: str | None = None,
        silent_if_ok: bool = False,
        all_deps: bool = False,
        startup: bool = False,
        force_prompt: bool = False,
        dep_ids_override: list[str] | None = None,
        label_override: str = "",
    ) -> bool:
        """Scan dependencies. Returns True when every required binary is present.

        Automatic checks (page switches, startup, after saving a job) never open a dialog —
        they only update the flashing indicator button in the top bar. A dialog opens only when
        the user asks (indicator / "Scan All Dependencies") or presses a button that can't work
        without a missing tool (force_prompt).
        """
        if silent_if_ok and not force_prompt and dep_ids_override is None and not all_deps:
            report = self.update_dependency_indicator()
            return not report["missing"]

        target_view = view_id or self.current_view
        if dep_ids_override is not None:
            dep_ids: list[str] | None = dep_ids_override
            context_label = label_override or "This action"
            env_problems: list[str] = []
        elif startup:
            dep_ids = STARTUP_DEPS
            context_label = "Startup (core requirements)"
            env_problems = check_runtime_environment(None)
        elif all_deps:
            dep_ids = None
            context_label = "All Utilities"
            env_problems = check_runtime_environment(None)
        else:
            report = self._dependency_report(target_view)
            self._open_dependency_modal(report["dep_ids"], report["label"], report["missing"],
                                        report["outdated"], report["env"])
            return not report["missing"]

        scan = scan_dependencies(dep_ids=dep_ids) if dep_ids != [] else []
        missing = [item for item in scan if not item["installed"]]
        outdated = [item for item in scan if item["installed"] and item["outdated"]]
        self._open_dependency_modal(dep_ids, context_label, missing, outdated, env_problems)
        return not missing

    # --- dependency indicator (top bar) ---
    def _view_label(self, view_id: str) -> str:
        return dict((v, label) for items in CATEGORY_UTILITIES.values() for label, v in items).get(view_id, view_id)

    def _dependency_report(self, view_id: str | None = None) -> dict:
        """Core requirements + the given page's tools, plus system warnings."""
        view_id = view_id or self.current_view
        dep_ids = list(dict.fromkeys(STARTUP_DEPS + self._deps_for_view(view_id)))
        scan = scan_dependencies(dep_ids=dep_ids)
        if self._core_env_problems is None:
            self._core_env_problems = check_runtime_environment(None)
        env = list(dict.fromkeys(self._core_env_problems + check_runtime_environment(view_id)))
        return {
            "view": view_id,
            "label": f"{self._view_label(view_id)} (+ core requirements)",
            "dep_ids": dep_ids,
            "missing": [d for d in scan if not d["installed"]],
            "outdated": [d for d in scan if d["installed"] and d["outdated"]],
            "env": env,
        }

    def update_dependency_indicator(self, view_id: str | None = None) -> dict:
        report = self._dependency_report(view_id)
        self._dep_report = report
        btn = self.query_one("#btn-check-current-deps", Button)
        for cls in ("dep-ok", "dep-warn", "dep-flash-red", "dep-flash-yellow"):
            btn.remove_class(cls)
        n_bad = len(report["missing"]) + len(report["outdated"])
        if report["missing"]:
            btn.label = f"⚠️ {len(report['missing'])} Missing Dependenc{'y' if len(report['missing']) == 1 else 'ies'}"
        elif report["outdated"]:
            btn.label = f"⚠️ {len(report['outdated'])} Unsupported Version{'s' if len(report['outdated']) > 1 else ''}"
        elif report["env"]:
            btn.label = f"⚠️ {len(report['env'])} System Warning{'s' if len(report['env']) > 1 else ''}"
            btn.add_class("dep-warn")
        else:
            btn.label = "✅ Dependencies OK"
            btn.add_class("dep-ok")
        self._dep_flashing = n_bad > 0
        if self._dep_flashing:
            btn.add_class("dep-flash-red")
        return report

    def _flash_dependency_indicator(self) -> None:
        if not self._dep_flashing:
            return
        btn = self.query_one("#btn-check-current-deps", Button)
        if btn.has_class("dep-flash-red"):
            btn.remove_class("dep-flash-red")
            btn.add_class("dep-flash-yellow")
        else:
            btn.remove_class("dep-flash-yellow")
            btn.add_class("dep-flash-red")

    def show_dependency_report(self) -> None:
        """Indicator clicked: re-check everything for this page and show the details."""
        self._core_env_problems = None  # re-run the system checks too
        report = self.update_dependency_indicator()
        self._open_dependency_modal(report["dep_ids"], report["label"], report["missing"],
                                    report["outdated"], report["env"])

    def _open_dependency_modal(self, dep_ids, context_label: str, missing: list[dict],
                               outdated: list[dict], env_problems: list[str]) -> None:
        pm_name, install_prefix = detect_package_manager()

        def handle_install_choice(cmd: list[str] | None) -> None:
            if not cmd:
                if missing:
                    self.set_status(f"⚠️ Not installed: {', '.join(m['id'] for m in missing)} "
                                    "(the flashing button in the top bar shows this again).")
                return
            with self.suspend():
                print(f"\n>>> Running: {' '.join(cmd)}\n")
                if pm_name == "apt":
                    subprocess.run(["sudo", "apt-get", "update"])
                res = subprocess.run(cmd)
                input("\nPress Enter to return to Backup Manager...")
            post_scan = scan_dependencies(dep_ids=dep_ids)
            still_missing = [m["id"] for m in post_scan if not m["installed"]]
            self.refresh_all()
            self.update_dependency_indicator()
            if not still_missing and res.returncode == 0:
                self.set_status(f"✅ Installed all missing dependencies for {context_label}!")
            else:
                self.set_status(f"⚠️ Still missing for {context_label}: {', '.join(still_missing)}")

        self.push_screen(
            DependencyModal(missing, pm_name, install_prefix, context_label=context_label,
                            outdated=outdated, env_problems=env_problems),
            handle_install_choice,
        )

    def require_deps(self, view_id: str | None = None) -> bool:
        """Gate an action: re-scan right now and prompt if anything required is missing."""
        target = view_id or self.current_view
        dep_ids = self._deps_for_view(target)
        missing = [d for d in scan_dependencies(dep_ids=dep_ids) if not d["installed"]]
        if not missing:
            return True
        self.check_utility_dependencies(target, silent_if_ok=True, force_prompt=True)
        return False

    def _prime_sudo(self) -> bool:
        """Cache sudo credentials outside the TUI so helpers can use `sudo -n`.

        A plain `sudo` launched while Textual owns the terminal prompts invisibly and hangs.
        """
        if os.geteuid() == 0 or not shutil.which("sudo"):
            return True
        if subprocess.run(["sudo", "-n", "true"], capture_output=True).returncode == 0:
            return True
        with self.suspend():
            print("\n>>> Root privileges are needed for this operation.\n")
            ok = subprocess.run(["sudo", "-v"]).returncode == 0
        return ok

    def refresh_zfs_tables(self) -> None:
        zpt = self.query_one("#zfs-pools-table", DataTable)
        zdt = self.query_one("#zfs-datasets-table", DataTable)
        zpt.clear()
        zdt.clear()

        data = scan_zfs_pools_and_datasets()
        self.zfs_pools = data["pools"]
        self.zfs_datasets = data["datasets"]

        for p in self.zfs_pools:
            zpt.add_row(p["name"], p["size"], p["alloc"], p["free"], p["health"])

        for d in self.zfs_datasets:
            sz_col = d["volblocksize"] if d["type"] == "volume" else d["recordsize"]
            zdt.add_row(
                d["name"],
                d["type"],
                d["used"],
                d["avail"],
                d["mountpoint"],
                d["compression"],
                sz_col,
            )

    def refresh_btrfs_tables(self) -> None:
        bft = self.query_one("#btrfs-fs-table", DataTable)
        bst = self.query_one("#btrfs-subvols-table", DataTable)
        bft.clear()
        bst.clear()

        data = scan_btrfs_filesystems_and_subvolumes()
        self.btrfs_filesystems = data["filesystems"]
        self.btrfs_subvolumes = data["subvolumes"]
        self.btrfs_mounts = data.get("mounts", [])

        for f in self.btrfs_filesystems:
            bft.add_row(f["uuid"], f["total"], f["used"], f["devices"])

        for sv in self.btrfs_subvolumes:
            bst.add_row(
                sv["id"],
                sv["parent_id"],
                sv["path"],
                sv["mountpoint"],
                sv["root_mount"],
            )

    def _btrfs_subvol_path(self, sv: dict) -> str:
        """Where a subvolume is reachable on disk.

        `sv["path"]` is relative to the filesystem's top level, but root_mount may itself be
        a subvolume (e.g. / mounted with subvol=/@), so strip that prefix before joining.
        """
        if sv["mountpoint"] != "-":
            return sv["mountpoint"]
        root = next((m for m in self.btrfs_mounts if m["mountpoint"] == sv["root_mount"]), None)
        root_sub = (root or {}).get("subvol", "/").strip("/")
        rel = sv["path"].strip("/")
        if root_sub and (rel == root_sub or rel.startswith(root_sub + "/")):
            rel = rel[len(root_sub):].lstrip("/")
        return str(Path(sv["root_mount"]) / rel)

    def _execute_stale_mount_fix(self, report: dict, quiet_startup: bool = False) -> None:
        sys_units = report.get("conflicting_system_units", [])
        issues = report.get("issues", [])

        if sys_units:
            with self.suspend():
                print(f"\n>>> Disabling conflicting system-level units: {', '.join(sys_units)}\n")
                subprocess.run(["sudo", "systemctl", "disable", "--now", *sys_units])
                input("\nPress Enter to continue cleaning stale mounts in Backup Manager...")

        unmount_targets = list(dict.fromkeys(iss["mount_point"] for iss in issues))
        services_to_restart = list(
            dict.fromkeys(iss["service"] for iss in issues if iss.get("restart_user_unit"))
        )

        for svc in services_to_restart:
            run_systemctl_user("stop", svc)

        failed_unmounts = []
        for mp in unmount_targets:
            ok, msg = unmount_path_lazy(mp)
            if not ok:
                failed_unmounts.append(msg)

        run_systemctl_user("reset-failed")
        for svc in services_to_restart:
            run_systemctl_user("restart", svc)

        self.refresh_all()
        if self.log_streaming:
            self.restart_log_stream()

        prefix = "🔄 Startup auto-fix: " if quiet_startup else "✅ "
        if failed_unmounts:
            self.set_status(f"⚠️ Partial cleanup: {failed_unmounts[0]}")
        else:
            self.set_status(
                f"{prefix}Cleared {len(unmount_targets)} stale mount(s) & restarted {len(services_to_restart)} service(s)!"
            )

    def _delete_remote_and_cascade(self, remote_name: str, cascade: bool) -> None:
        clean_name = remote_name.rstrip(":")
        prefix = _remote_prefix(remote_name)

        res = subprocess.run(
            ["rclone", "config", "delete", clean_name],
            capture_output=True,
            text=True,
        )
        if res.returncode != 0:
            err = (res.stderr or res.stdout).strip()
            self.set_status(f"❌ Failed to delete remote {clean_name}: {err}")
            return

        removed_mounts = 0
        removed_syncs = 0
        removed_restic = 0

        if cascade:
            keep_mounts = []
            for m in self.state.get("mounts", []):
                if _spec_uses_remote(m.get("remote", ""), prefix):
                    svc = m.get("unit_name") or f"rclone-mount-{m['name']}.service"
                    run_systemctl_user("disable", "--now", svc)
                    unmount_path_lazy(m["mount_point"])
                    svc_file = SYSTEMD_USER_DIR / svc
                    if svc_file.exists():
                        svc_file.unlink()
                    removed_mounts += 1
                else:
                    keep_mounts.append(m)
            if removed_mounts > 0:
                self.state["mounts"] = keep_mounts
                run_systemctl_user("daemon-reload")

            updated_syncs = []
            for s in self.state.get("syncs", []):
                if _spec_uses_remote(s.get("source", ""), prefix):
                    removed_syncs += 1
                    remove_sync_job(s)
                    continue
                dest_parts = sync_dests(s)
                remaining_dests = [d for d in dest_parts if not _spec_uses_remote(d, prefix)]
                if len(remaining_dests) < len(dest_parts):
                    removed_syncs += 1
                    if remaining_dests:
                        old = dict(s)
                        s["dest"] = ",".join(remaining_dests)
                        apply_sync_job(self.state, s, old)
                        updated_syncs.append(s)
                    else:
                        remove_sync_job(s)
                else:
                    updated_syncs.append(s)

            if removed_syncs > 0:
                self.state["syncs"] = updated_syncs

            keep_restic = []
            for rj in self.state.get("restic_jobs", []):
                if _spec_uses_remote(rj.get("repo", ""), prefix):
                    remove_restic_job_files(rj["name"])
                    removed_restic += 1
                else:
                    keep_restic.append(rj)
            if removed_restic > 0:
                self.state["restic_jobs"] = keep_restic

            keep_backups = []
            for bj in self.state.get("backup_jobs", []):
                if _spec_uses_remote(bj.get("repo", ""), prefix):
                    remove_backup_job_files(bj["engine"], bj["name"])
                    removed_restic += 1
                else:
                    keep_backups.append(bj)
            self.state["backup_jobs"] = keep_backups

            save_state(self.state)

        self.refresh_all()
        if self.log_streaming:
            self.restart_log_stream()

        if cascade and (removed_mounts or removed_syncs or removed_restic):
            self.set_status(
                f"✅ Deleted '{clean_name}' + removed {removed_mounts} mount(s), {removed_syncs} sync(s) & {removed_restic} backup job(s)."
            )
        else:
            self.set_status(f"✅ Deleted remote '{clean_name}' from rclone config.")

    def _run_ssh_key_wizard(self, cfg: dict) -> None:
        port = cfg.get("port", "22").strip() or "22"
        gen_new = cfg.get("gen_new", False)
        key_name = cfg.get("key_name", "id_ed25519").strip() or "id_ed25519"
        selected_pub = cfg.get("selected_pub", "")
        targets = parse_ssh_targets(cfg.get("target", ""), os.environ.get("USER", ""), port)

        if not targets or any(not t["user"] for t in targets):
            self.set_status("❌ Enter at least one target as user@host (e.g. user@192.168.1.50).")
            return

        if not shutil.which("ssh-keygen") or not shutil.which("ssh-copy-id"):
            self.require_deps("view-ssh")
            return

        SSH_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
        if gen_new or not selected_pub:
            priv_path = SSH_DIR / key_name
            pub_path = Path(f"{priv_path}.pub")
        else:
            pub_path = Path(selected_pub)
            priv_path = pub_path.with_suffix("")

        results: list[tuple[dict, str]] = []  # (target, "ok" | "copy-failed" | "verify-failed: why")
        with self.suspend():
            many = len(targets) > 1
            print(f"\n=== Guided SSH Key Setup — {len(targets)} host(s) ===\n")
            if gen_new or not pub_path.exists():
                print(f">>> Generating Ed25519 SSH key pair at {priv_path}")
                print("    (leave the passphrase empty if rclone/scheduled backups must use it unattended)\n")
                gen_res = subprocess.run(
                    ["ssh-keygen", "-t", "ed25519", "-f", str(priv_path), "-C", f"backupmanager@{os.uname().nodename}"]
                )
                if gen_res.returncode != 0 or not pub_path.exists():
                    print("\n❌ SSH key generation did not complete.")
                    input("Press Enter to return to Backup Manager...")
                    self.refresh_all()
                    return
            else:
                print(f">>> Using existing public key {pub_path}\n")
            if many:
                print("You'll be asked for each host's password once (and to accept new host keys).\n")

            for i, t in enumerate(targets, start=1):
                target = f"{t['user']}@{t['host']}"
                print(f"\n--- [{i}/{len(targets)}] {target} (port {t['port']}) ---")
                copy_res = subprocess.run(["ssh-copy-id", "-i", str(pub_path), "-p", t["port"], target])
                if copy_res.returncode != 0:
                    print("❌ ssh-copy-id failed (check host, port, user and password).")
                    results.append((t, "copy-failed"))
                    continue
                test_res = subprocess.run(
                    ["ssh", "-i", str(priv_path), "-p", t["port"], "-o", "BatchMode=yes",
                     "-o", "ConnectTimeout=8", target, "echo SSH_KEY_AUTH_OK"],
                    capture_output=True, text=True,
                )
                if test_res.returncode == 0 and "SSH_KEY_AUTH_OK" in test_res.stdout:
                    print("✅ Passwordless SSH authentication verified!")
                    results.append((t, "ok"))
                else:
                    why = (test_res.stderr or "").strip().splitlines()[-1:] or ["unknown error"]
                    print(f"⚠️ Key copied, but the login test failed: {why[0]}")
                    results.append((t, f"verify-failed: {why[0]}"))

            if many:
                print("\n=== Summary ===")
                for t, res in results:
                    mark = "✅" if res == "ok" else "❌"
                    print(f"  {mark} {format_ssh_target(t):40} {res if res != 'ok' else 'ready'}")
            input("\nPress Enter to return to Backup Manager...")

        verified = [t for t, res in results if res == "ok"]
        for t in verified:
            self._record_ssh_host(t["user"], t["host"], t["port"], str(priv_path))
        self.refresh_all()
        self.refresh_ssh_page()
        failed = len(results) - len(verified)
        if not verified:
            self.set_status(f"⚠️ SSH key setup didn't succeed for {len(results)} host(s).")
            return
        self.set_status(f"✅ SSH key verified on {len(verified)} host(s)"
                        + (f", {failed} failed" if failed else "") + f" (key: {priv_path}).")
        if len(verified) == 1:
            t = verified[0]
            self._offer_rclone_remote(t["user"], t["host"], t["port"], str(priv_path))
        else:
            self._offer_rclone_remotes_batch(verified, str(priv_path))

    # --- SYNC JOBS (app side) ---
    def _selected_sync_job(self, quiet: bool = False) -> dict | None:
        st = self.query_one("#syncs-table", DataTable)
        jobs = self.state.get("syncs", [])
        if st.cursor_row is not None and 0 <= st.cursor_row < len(jobs):
            return jobs[st.cursor_row]
        if not quiet:
            self.set_status("Select a sync job row first.")
        return None

    def _marker_cell(self, job: dict) -> str:
        cache = getattr(self, "sync_marker_cache", {})
        parts = []
        for loc in [job["source"]] + sync_dests(job):
            if is_rclone_remote(loc):
                v = cache.get(loc, "?")
            else:
                v = Path(os.path.expanduser(loc), ".sync").is_file()
            parts.append({True: "✅", False: "❌", None: "⚠️"}.get(v, "…"))
        return f"{parts[0]} · {' '.join(parts[1:])}"

    def _render_syncs_table(self) -> None:
        st = self.query_one("#syncs-table", DataTable)
        prev = st.cursor_row
        st.clear()
        for j in self.state.get("syncs", []):
            mode_label = {"bisync": "↔ Two-Way", "copy": "⇢ Copy"}.get(j.get("mode"), "→ One-Way")
            runs = SYNC_TRIGGER_SHORT.get(j.get("trigger", "manual"), "▶️ Manual")
            if j.get("trigger") == "realtime":
                runs += (f" ({SYNC_WATCH_CHOICES[sync_watch_sides(j)].lower()}, "
                         f"{fmt_duration(sync_timing(self.state, j, 'settle_seconds'))} delay)")
            if j.get("trigger", "").startswith("cron-"):
                runs += f" {j.get('schedule', '')}"
            st.add_row(j.get("label") or j["id"], mode_label, j["source"], j["dest"], runs,
                       sync_job_status(j), sync_last_run(j), self._marker_cell(j))
        if prev is not None and 0 <= prev < len(self.state.get("syncs", [])):
            st.move_cursor(row=prev)

    def _update_sync_summary_label(self) -> None:
        jobs = self.state.get("syncs", [])
        n = {t: sum(1 for j in jobs if j.get("trigger") == t) for t in dict(SYNC_TRIGGERS)}
        self.query_one("#sync-svc-status-label", Label).update(
            f"{len(jobs)} job(s): {n['realtime']} real-time, {n['cron-user'] + n['cron-root']} scheduled, "
            f"{n['manual']} manual · scripts in {sync_scripts_dir(self.state)}")

    def _check_sync_markers(self) -> None:
        remote_locs = sorted({loc for j in self.state.get("syncs", []) for loc in [j["source"]] + sync_dests(j)
                              if is_rclone_remote(loc)})
        if not remote_locs:
            self._render_syncs_table()
            return
        if not shutil.which("rclone"):
            return
        self.set_status(f"🔍 Checking .sync markers on {len(remote_locs)} remote location(s)…")
        self._sync_marker_worker(remote_locs)

    @work(thread=True, exclusive=True, group="sync-markers")
    def _sync_marker_worker(self, locs: list[str]) -> None:
        results = {loc: sync_marker_present(loc) for loc in locs}
        self.call_from_thread(self._sync_markers_checked, results)

    def _sync_markers_checked(self, results: dict) -> None:
        self.sync_marker_cache = {**getattr(self, "sync_marker_cache", {}), **results}
        self._render_syncs_table()
        missing = [loc for loc, v in results.items() if v is False]
        self.set_status(f"⚠️ No .sync marker in: {', '.join(missing)}" if missing
                        else "✅ Remote .sync markers checked.")

    def _validate_sync_job(self, res: dict, editing: dict | None) -> str | None:
        problem = sync_loop_problem(res["source"], sync_dests(res), self.state.get("mounts", []))
        if problem:
            return problem
        for j in self.state.get("syncs", []):
            if j is editing:
                continue
            if j["source"] == res["source"] and set(sync_dests(j)) & set(sync_dests(res)):
                return f"Job '{j.get('label') or j['id']}' already syncs {res['source']} to that destination."
        return None

    def _open_sync_editor(self, existing: dict | None = None, prefill: dict | None = None) -> None:
        def handle(res: dict | None) -> None:
            if res:
                self._save_sync_job(res, existing)

        self.push_screen(SyncJobModal(existing=existing, remotes=self.remotes_list, prefill=prefill,
                                      validate=lambda r: self._validate_sync_job(r, existing)), handle)

    def _save_sync_job(self, res: dict, existing: dict | None) -> None:
        create_marker = res.pop("create_marker", False)
        trigger = res["trigger"]
        need = {"realtime": ["inotifywait"], "cron-user": ["cron"], "cron-root": ["cron", "sudo"]}.get(trigger, [])
        locs = [res["source"]] + sync_dests(res)
        if any(is_rclone_remote(x) for x in locs):
            need.append("rclone")
        note = ""
        if need and not self.require_dep_ids(need, f"Sync job ({SYNC_TRIGGER_SHORT[trigger]})"):
            res["trigger"] = "manual"
            note = (f" Saved as manual for now — install what's missing (see the prompt), then Edit the job and "
                    f"choose {SYNC_TRIGGER_SHORT[trigger]} again.")
        if res["trigger"] == "cron-root" or (existing or {}).get("trigger") == "cron-root":
            if not self._prime_sudo():
                self.set_status("Root-scheduled jobs need sudo; nothing was changed.")
                return
        old = dict(existing) if existing else None
        if existing:
            existing.update(res)
            job = existing
        else:
            job = {**res}
            job["id"] = make_sync_id(job, {j["id"] for j in self.state["syncs"]})
            self.state["syncs"].append(job)
        save_state(self.state)
        self.set_status(f"⏳ Saving sync job {job['id']}…")
        self._sync_save_worker(job, old, create_marker, note)

    @work(thread=True, group="sync-save")
    def _sync_save_worker(self, job: dict, old: dict | None, create_marker: bool, note: str) -> None:
        marker_errs = []
        if create_marker:
            for loc in [job["source"]] + sync_dests(job):
                ok, err = ensure_sync_marker(loc)
                if not ok:
                    marker_errs.append(f"{loc}: {err}")
        ok, msg = apply_sync_job(self.state, job, old)
        cron_warn = job.get("trigger", "").startswith("cron-") and not cron_daemon_running()
        if job.get("mode") == "bisync" and not job.get("download_hash"):
            for loc in [job["source"]] + sync_dests(job):
                lim = remote_compare_limits(loc)
                if not lim["modtime"] and not lim["hash"]:
                    note += (f" ⚠️ {split_remote_spec(loc)[0]} can't tell rclone modification times or checksums, so "
                             "two-way sync only notices new, deleted or resized files there (and 'newer wins' "
                             "can't apply). Edit the job and tick 'compare files by checksum' to catch every edit.")
                    break
        self.call_from_thread(self._sync_saved, job, ok, msg, marker_errs, note, cron_warn)

    def _sync_saved(self, job: dict, ok: bool, msg: str, marker_errs: list[str], note: str, cron_warn: bool) -> None:
        save_state(self.state)
        self.refresh_all()
        self._check_sync_markers()
        if self.log_streaming:
            self.restart_log_stream()
        extra = ""
        if marker_errs:
            extra += " ⚠️ Couldn't create .sync marker(s): " + "; ".join(marker_errs)
        if cron_warn:
            extra += (" ⚠️ No cron daemon is running, so the schedule won't fire — start it with "
                      "'sudo systemctl enable --now cron' (or crond).")
        self.set_status((f"✅ Saved {job['id']}: {msg}" if ok else f"⚠️ {job['id']}: {msg}") + note + extra)
        if ok and job.get("trigger") == "realtime":
            self._verify_unit_started(sync_unit_name(job))

    def _create_sync_markers(self, jobs: list[dict], reapply: bool) -> None:
        if not jobs:
            self.set_status("No sync jobs yet.")
            return
        if reapply and any(j.get("trigger") == "cron-root" for j in jobs) and not self._prime_sudo():
            jobs = [j for j in jobs if j.get("trigger") != "cron-root"]
        self.set_status("🧷 Creating missing .sync markers…")
        self._sync_markers_create_worker(jobs, reapply)

    @work(thread=True, group="sync-save")
    def _sync_markers_create_worker(self, jobs: list[dict], reapply: bool) -> None:
        made, errs = [], []
        for j in jobs:
            for loc in [j["source"]] + sync_dests(j):
                if sync_marker_present(loc):
                    continue
                ok, err = ensure_sync_marker(loc)
                (made if ok else errs).append(loc if ok else f"{loc}: {err}")
        if reapply:
            migrate_legacy_sync_setup(self.state)
            for j in jobs:
                ok, msg = apply_sync_job(self.state, j, dict(j))
                if not ok:
                    errs.append(f"{j['id']}: {msg}")
        self.call_from_thread(self._sync_markers_created, made, errs, reapply)

    def _sync_markers_created(self, made: list[str], errs: list[str], reapply: bool) -> None:
        save_state(self.state)
        self.refresh_all()
        self._check_sync_markers()
        msg = f"✅ Created {len(made)} .sync marker(s)" if made else "✅ Every side already had its .sync marker"
        if reapply:
            msg += "; regenerated every job's script and trigger"
        if errs:
            msg += ". ⚠️ " + "; ".join(errs)
        self.set_status(msg + ".")

    def _apply_sync_jobs_worker(self, pairs: list[tuple[dict, dict]], verb: str) -> None:
        self.set_status(f"⏳ {verb} {len(pairs)} sync job(s)…")
        self._apply_sync_jobs_thread(pairs, verb)

    @work(thread=True, group="sync-save")
    def _apply_sync_jobs_thread(self, pairs: list[tuple[dict, dict]], verb: str) -> None:
        errs = []
        for job, old in pairs:
            ok, msg = apply_sync_job(self.state, job, old)
            if not ok:
                errs.append(f"{job['id']}: {msg}")
        self.call_from_thread(self._sync_jobs_applied, len(pairs), errs, verb)

    def _sync_jobs_applied(self, n: int, errs: list[str], verb: str) -> None:
        save_state(self.state)
        self.refresh_all()
        if self.log_streaming:
            self.restart_log_stream()
        self.set_status(f"✅ {verb} {n} sync job(s)." if not errs else f"⚠️ {verb}: " + "; ".join(errs))

    @work(thread=True, group="verify-unit")
    def _verify_unit_started(self, unit: str) -> None:
        """A unit that fails right after starting: show the user why (from the journal)."""
        time.sleep(4)
        _, state = run_systemctl_user("is-active", unit)
        if state in ("active", "activating"):
            return
        try:
            res = subprocess.run(["journalctl", "--user", "-u", unit, "-n", "40", "--no-pager", "-o", "cat"],
                                 capture_output=True, text=True, timeout=10)
            journal = res.stdout.strip() or res.stderr.strip()
        except Exception as e:
            journal = str(e)
        _, status = run_systemctl_user("status", "--no-pager", "-n", "0", unit)
        text = (f"{unit} is '{state or 'inactive'}' a few seconds after starting.\n\n"
                f"--- systemctl --user status ---\n{status}\n\n--- last journal lines ---\n{journal or '(none)'}")
        self.call_from_thread(lambda: self.push_screen(ResticSnapshotsModal(f"⚠️ {unit} didn't start", text)))

    def _startup_sync_and_mount_fixes(self) -> None:
        notes = migrate_legacy_sync_setup(self.state)
        renamed = fix_mount_unit_names(self.state)
        if renamed:
            notes.append("renamed mount unit(s): " + ", ".join(renamed))
        if notes:
            self.refresh_all()
            self.set_status("🔧 " + "; ".join(notes))

    def refresh_active_jobs_table(self) -> None:
        # Scanning /proc and querying each rclone's stats endpoint happens in a thread.
        self._active_jobs_worker()

    @work(thread=True, exclusive=True, group="active-jobs")
    def _active_jobs_worker(self) -> None:
        jobs = get_active_sync_jobs()
        self.call_from_thread(self._render_active_jobs, jobs)

    def _render_active_jobs(self, jobs: list[dict]) -> None:
        ajt = self.query_one("#active-jobs-table", DataTable)
        prev_row = ajt.cursor_row
        self.active_jobs = jobs
        ajt.clear()

        if not self.active_jobs:
            ajt.add_row("-", "No sync jobs currently running", "-", "-", "-", "-", "-", "Idle")
            return

        for job in self.active_jobs:
            ajt.add_row(
                str(job["pid"]),
                job["source"],
                job["dest"],
                job["progress"],
                job["speed"],
                job["eta"],
                job["elapsed"],
                job["activity"],
            )

        if prev_row is not None and 0 <= prev_row < len(self.active_jobs):
            ajt.move_cursor(row=prev_row)

    @work
    async def stop_jobs_worker(self, jobs_to_stop: list[dict]) -> None:
        if not jobs_to_stop:
            self.set_status("No active sync jobs to stop.")
            return

        pids_str = ", ".join(str(j["pid"]) for j in jobs_to_stop)
        self.set_status(f"⏳ Sending safe SIGINT to sync job(s) PID {pids_str} (cleaning partial files)...")

        results = await asyncio.gather(
            *(safely_terminate_sync_job(j) for j in jobs_to_stop)
        )
        self.refresh_active_jobs_table()

        ok_count = sum(1 for ok, _ in results if ok)
        last_msg = results[-1][1] if results else ""
        if ok_count == len(results):
            self.set_status(f"✅ {last_msg}")
        else:
            self.set_status(f"⚠️ Stopped {ok_count}/{len(results)} jobs: {last_msg}")

    def _build_log_unit_options(self) -> list[tuple[str, str]]:
        options = [
            ("All Rclone & Backup Services", "ALL"),
        ]
        for j in self.state.get("syncs", []):
            if j.get("trigger") == "realtime":
                options.append((sync_unit_name(j), sync_unit_name(j)))
        for m in self.state["mounts"]:
            svc = m.get("unit_name") or f"rclone-mount-{m['name']}.service"
            options.append((svc, svc))
        for rj in self.state.get("restic_jobs", []):
            rsvc = f"restic-backup-{rj['name']}.service"
            options.append((rsvc, rsvc))
        for bj in self.state.get("backup_jobs", []):
            bsvc = f"{backup_unit_base(bj['engine'], bj['name'])}.service"
            options.append((bsvc, bsvc))
        return options

    def refresh_all(self) -> None:
        rt = self.query_one("#remotes-table", DataTable)
        rt.clear()
        self.remotes_list = get_rclone_remotes_detailed()
        for r in self.remotes_list:
            deps = find_remote_dependents(self.state, r["name"])
            usage_parts = []
            if deps["mounts"]:
                usage_parts.append(f"{len(deps['mounts'])} mount(s)")
            if deps["syncs"]:
                usage_parts.append(f"{len(deps['syncs'])} sync(s)")
            if deps["restic"]:
                usage_parts.append(f"{len(deps['restic'])} restic")
            if deps["backups"]:
                usage_parts.append(f"{len(deps['backups'])} kopia/tar")
            usage_str = ", ".join(usage_parts) if usage_parts else "Unused"
            rt.add_row(r["name"], r["type"], usage_str)

        mt = self.query_one("#mounts-table", DataTable)
        mt.clear()
        for m in self.state["mounts"]:
            svc = m.get("unit_name") or f"rclone-mount-{m['name']}.service"
            scope = m.get("scope", "user")
            if scope == "system":
                active_state = run_systemctl_system_status(svc)
                status_str = f"● {active_state} [sys]" if active_state == "active" else f"○ {active_state} [sys]"
            else:
                ok, active_state = run_systemctl_user("is-active", svc)
                status_str = f"● {active_state}" if ok else f"○ {active_state or 'inactive'}"

            ep_health, ep_detail = check_mount_point_health(m["mount_point"])
            findings = audit_mount_config(m)
            if ep_health == "stale":
                health_str = f"🛑 {ep_detail}"
            elif findings:
                health_str = f"⚠️ {len(findings)} suggestion(s)"
            else:
                health_str = "✅ Optimized"

            vfs_summary = f"{m.get('vfs_cache_mode', 'full')} / {m.get('cache_size', '10G')}"
            preset_id = m.get("preset") or detect_mount_preset(m)
            if preset_id in MOUNT_PRESETS:
                vfs_summary += " · " + MOUNT_PRESETS[preset_id]["label"].split(" — ")[0].split(" (")[0]
            mt.add_row(svc, m["remote"], m["mount_point"], vfs_summary, health_str, status_str)

        self._render_syncs_table()

        rst = self.query_one("#restic-table", DataTable)
        rst.clear()
        for rj in self.state.get("restic_jobs", []):
            tstat = get_restic_timer_status(rj["name"])
            if tstat["svc_active"] == "activating":
                status_str = "⚡ backing up..."
            elif rj.get("schedule", "manual").lower() == "manual" or not tstat["installed"]:
                status_str = "○ Manual only"
            elif tstat["timer_active"] == "active":
                status_str = f"● {tstat['timer_active']} ({tstat['timer_enabled']})"
            else:
                status_str = f"○ {tstat['timer_active']}"

            ret_str = f"{rj.get('keep_daily', 7)}d / {rj.get('keep_weekly', 4)}w / {rj.get('keep_monthly', 6)}m"
            n_repos = len(restic_repos(rj))
            rst.add_row(
                rj["name"],
                sources_display(rj),
                rj["repo"] + (f"  (+{n_repos - 1} more)" if n_repos > 1 else ""),
                rj.get("schedule", "manual"),
                ret_str,
                status_str,
            )

        self._update_sync_summary_label()

        self.query_one("#cfg-webhook", Input).value = self.state.get("discord_webhook", "")
        self.query_one("#cfg-settle", Input).value = str(self.state.get("settle_seconds", 30))
        self.query_one("#cfg-maxwait", Input).value = str(self.state.get("max_wait_seconds", 300))
        self.query_one("#cfg-bisync-poll", Input).value = str(self.state.get("bisync_poll_seconds", 900))
        self.query_one("#cfg-jobs", Input).value = str(self.state.get("max_concurrent_jobs", 4))
        self.query_one("#cfg-autofix-mounts", Checkbox).value = bool(
            self.state.get("auto_fix_stale_mounts", True)
        )
        self.query_one("#cfg-scripts-dir", Input).value = str(sync_scripts_dir(self.state))

        select = self.query_one("#log-unit-select", Select)
        options = self._build_log_unit_options()
        valid_values = {val for _, val in options}
        if self.selected_log_unit not in valid_values:
            self.selected_log_unit = "ALL"
        select.set_options(options)
        select.value = self.selected_log_unit
        self.refresh_active_jobs_table()
        self.refresh_engine_tables()
        self._refresh_discovery_remotes()
        if self.current_view == "view-zfs":
            self.refresh_zfs_tables()
        elif self.current_view == "view-btrfs":
            self.refresh_btrfs_tables()

    # --- ONE-SHOT MANUAL SYNC & RESTIC WORKERS ---
    @work(group="sync-now")
    async def trigger_manual_sync(self, job: dict, force_resync: bool = False) -> None:
        script = Path(job.get("script_path") or sync_script_path(self.state, job))
        if job.get("trigger") != "cron-root" and not script.exists():
            ok, msg = await asyncio.to_thread(apply_sync_job, self.state, job, dict(job))
            save_state(self.state)
            if not ok:
                self.set_status(f"❌ Couldn't create the job's script: {msg}")
                return
            script = Path(job["script_path"])
        cmd = [str(script)] + (["--resync"] if force_resync else [])
        if job.get("trigger") == "cron-root":
            cmd = ["sudo", "-n"] + cmd
        arrow = "<->" if job.get("mode") == "bisync" else "->"
        label = "Bisync --resync" if force_resync else f"Sync ({job.get('mode', 'oneway')})"
        where = f"{job['source']} {arrow} {job['dest']}"
        self.set_status(f"{label} running: {where} ...")
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            _, stderr = await proc.communicate()
            self.refresh_active_jobs_table()
            err = stderr.decode("utf-8", errors="replace").strip()
            if proc.returncode == 0:
                self.set_status(f"✅ {label} finished: {where} — {sync_last_run(job).split('· ', 1)[-1]}")
                self._refresh_last_run_column()
            elif proc.returncode == 4:
                self.set_status("⏳ Not started: an earlier run of this job is still going (maybe one you stopped "
                                "the app during). Check ⚡ Active Running Sync Jobs below — stop it there if it's "
                                "stuck or syncing the wrong folder — then run it again.")
            elif proc.returncode == 3 and "marker" in err:
                self.set_status(f"🛑 Skipped — {err.splitlines()[0]}. Use 🧷 Create Missing .sync Markers if "
                                "that location is correct.")
            else:
                self.set_status(f"❌ {label} exited ({proc.returncode}): {(err.splitlines() or ['See Live Logs'])[-1]}")
        except Exception as e:
            self.set_status(f"❌ Error launching sync: {e}")

    @work
    async def run_restic_action_worker(self, job: dict, mode: str = "backup", repo_index: int = 1) -> None:
        if not shutil.which("restic"):
            self.check_utility_dependencies("view-restic", silent_if_ok=False)
            return

        slug = job["name"]
        script_path = SCRIPTS_DIR / f"restic-backup-{slug}.sh"
        if not script_path.exists():
            generate_restic_backup_files(job, self.state)

        cmd = [str(script_path)]
        if mode == "snapshots":
            cmd.append("--snapshots")
            self.set_status(f"⏳ Fetching Restic snapshots for '{slug}'...")
        elif mode == "prune":
            cmd.append("--prune-only")
            self.set_status(f"⏳ Running Restic forget & prune for '{slug}'...")
        else:
            self.set_status(f"⏳ Running Restic backup '{slug}' ({job['source']} → {job['repo']})...")

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                env={**os.environ, "REPO_INDEX": str(repo_index)},
            )
            stdout, _ = await proc.communicate()
            output = stdout.decode("utf-8", errors="replace").strip()
            self.refresh_all()
            if mode == "snapshots":
                self.push_screen(
                    ResticSnapshotsModal(f"Restic Snapshots — {slug}", output or "No snapshots found in repository yet.")
                )
                self.set_status(f"Loaded snapshots for '{slug}'.")
            elif proc.returncode == 0:
                self.set_status(f"✅ Restic {mode} completed for '{slug}'.")
            else:
                last_line = output.splitlines()[-1] if output else f"Exit code {proc.returncode}"
                self.set_status(f"❌ Restic {mode} failed for '{slug}': {last_line}")
        except Exception as e:
            self.set_status(f"❌ Error running Restic {mode}: {e}")

    # --- LIVE LOG STREAMING ---
    async def _terminate_proc(self, proc: asyncio.subprocess.Process | None) -> None:
        if proc and proc.returncode is None:
            try:
                proc.terminate()
                await asyncio.wait_for(proc.wait(), timeout=2.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    async def _stop_all_log_procs(self) -> None:
        await asyncio.gather(
            self._terminate_proc(self.journal_proc),
            self._terminate_proc(self.file_proc),
        )
        self.journal_proc = None
        self.file_proc = None

    def _format_log_line(self, source_tag: str, raw_line: str) -> str:
        safe = raw_line.replace("[", "\\[")
        if any(k in raw_line for k in ("ERROR", "Failed", "CRITICAL")):
            return f"{source_tag} [bold red]{safe}[/bold red]"
        if any(k in raw_line for k in ("WARNING", "SKIPPED", "ABORTED")):
            return f"{source_tag} [yellow]{safe}[/yellow]"
        if any(k in raw_line for k in ("Completed", "Started", "Copied", "Moved", "Finished syncing")):
            return f"{source_tag} [green]{safe}[/green]"
        return f"{source_tag} {safe}"

    async def _stream_journal_task(self, unit_filter: str) -> None:
        cmd = ["journalctl", "--user", "-n", "100", "-f", "-o", "short-iso"]
        if unit_filter == "ALL":
            for j in self.state.get("syncs", []):
                if j.get("trigger") == "realtime":
                    cmd.extend(["-u", sync_unit_name(j)])
            for m in self.state["mounts"]:
                if m.get("scope", "user") == "user":
                    svc = m.get("unit_name") or f"rclone-mount-{m['name']}.service"
                    cmd.extend(["-u", svc])
            for rj in self.state.get("restic_jobs", []):
                cmd.extend(["-u", f"restic-backup-{rj['name']}.service"])
            for bj in self.state.get("backup_jobs", []):
                cmd.extend(["-u", f"{backup_unit_base(bj['engine'], bj['name'])}.service"])
        else:
            cmd.extend(["-u", unit_filter])

        header_plain = f"[journald] {' '.join(cmd)}"
        self._append_log_entry(header_plain, f"[bold magenta]▶ Journald:[/bold magenta] {' '.join(cmd)}")
        try:
            self.journal_proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
            assert self.journal_proc.stdout is not None
            while True:
                line_bytes = await self.journal_proc.stdout.readline()
                if not line_bytes:
                    break
                line = line_bytes.decode("utf-8", errors="replace").rstrip()
                self._append_log_entry(
                    f"[journald] {line}",
                    self._format_log_line("[magenta][journald][/magenta]", line),
                )
        except asyncio.CancelledError:
            await self._terminate_proc(self.journal_proc)
        except FileNotFoundError:
            self._append_log_entry("journalctl command not found.", "[bold red]journalctl command not found.[/bold red]")

    async def _stream_sync_file_task(self) -> None:
        SYNC_LOGS_DIR.mkdir(parents=True, exist_ok=True)
        current_date = ""

        while self.log_streaming and self.tail_sync_files:
            today_str = datetime.now().strftime("%Y-%m-%d")
            target_file = SYNC_LOGS_DIR / f"sync-{today_str}.log"

            if today_str != current_date:
                await self._terminate_proc(self.file_proc)
                current_date = today_str
                self._append_log_entry(
                    f"[sync.log] {target_file}",
                    f"[bold cyan]▶ File Tail:[/bold cyan] {target_file}",
                )

                try:
                    self.file_proc = await asyncio.create_subprocess_exec(
                        "tail", "-n", "100", "-F", str(target_file),
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.DEVNULL,
                    )
                except FileNotFoundError:
                    # An uncaught error in a @work worker exits the whole app.
                    self._append_log_entry(
                        "tail not found (install coreutils).",
                        "[bold red]tail not found (install coreutils) — file log tail disabled.[/bold red]",
                    )
                    return

            assert self.file_proc is not None and self.file_proc.stdout is not None
            try:
                line_bytes = await asyncio.wait_for(
                    self.file_proc.stdout.readline(), timeout=5.0
                )
                if line_bytes:
                    line = line_bytes.decode("utf-8", errors="replace").rstrip()
                    self._append_log_entry(
                        f"[sync.log] {line}",
                        self._format_log_line("[cyan][sync.log][/cyan]", line),
                    )
                else:
                    # EOF: tail has exited. Reading again returns instantly without yielding, so
                    # without this sleep the loop spun forever and froze the whole UI (and the
                    # exit status could never be collected, so it never broke out).
                    await asyncio.sleep(1.0)
                    current_date = ""
            except asyncio.TimeoutError:
                continue
            except asyncio.CancelledError:
                await self._terminate_proc(self.file_proc)
                break

    def restart_log_stream(self) -> None:
        self.run_log_workers(self.selected_log_unit, self.tail_sync_files)

    @work(exclusive=True)
    async def run_log_workers(self, unit_filter: str, include_file_logs: bool) -> None:
        await self._stop_all_log_procs()
        if not self.log_streaming:
            return

        self.raw_log_buffer.clear()
        self._log_pending.clear()
        self.query_one("#log-viewer", RichLog).clear()
        if self.select_mode:
            self.query_one("#log-selectable", TextArea).load_text("")

        tasks = [asyncio.create_task(self._stream_journal_task(unit_filter))]
        if include_file_logs:
            tasks.append(asyncio.create_task(self._stream_sync_file_task()))

        try:
            await asyncio.gather(*tasks)
        except asyncio.CancelledError:
            for t in tasks:
                t.cancel()
            await self._stop_all_log_procs()

    def on_select_changed(self, event: Select.Changed) -> None:
        if event.value == Select.BLANK:
            return
        if event.select.id == "disc-remote":
            self._on_discovery_source_changed(str(event.value))
        elif event.select.id == "cfgbak-source":
            inp = self.query_one("#cfgbak-folder", Input)
            inp.value = str(CFGBAK_DEFAULT_DIR) if str(event.value) == LOCAL_SOURCE else "backupmanager-config"
            self._cfgbak_list_archives()
        elif event.select.id == "log-unit-select":
            new_val = str(event.value)
            if new_val != self.selected_log_unit:
                self.selected_log_unit = new_val
                if self.log_streaming:
                    self.restart_log_stream()

    def on_checkbox_changed(self, event: Checkbox.Changed) -> None:
        if event.checkbox.id == "upd-auto":
            self.state["update_check"] = bool(event.value)
            save_state(self.state)
            self.set_status("Automatic update checks " + ("on." if event.value else "off."))
            return
        if event.checkbox.id == "chk-tail-file":
            self.tail_sync_files = event.value
            if self.log_streaming:
                self.restart_log_stream()
        elif event.checkbox.id == "chk-select-mode":
            self.select_mode = event.value
            rich_log = self.query_one("#log-viewer", RichLog)
            sel_area = self.query_one("#log-selectable", TextArea)
            if self.select_mode:
                self._sync_selectable_log_view()
                rich_log.add_class("hidden")
                sel_area.remove_class("hidden")
                sel_area.focus()
                self.set_status("Select & Copy Mode active: click/drag or Shift+Arrows to select, then click 'Copy Selection' or press Ctrl+C.")
            else:
                sel_area.add_class("hidden")
                rich_log.remove_class("hidden")
                self.set_status("Returned to live color log stream.")

    async def action_quit(self) -> None:
        # Stop a running backup scan first: its rclone child could otherwise keep the process
        # alive after the screen closes.
        if getattr(self, "_disc_cancel", None) is not None:
            self._disc_cancel.set()
        try:
            await asyncio.wait_for(self._stop_all_log_procs(), timeout=3.0)
        except Exception:
            pass
        self.exit()

    def _validate_mount(self, res: dict, editing: dict | None) -> str | None:
        others = [m for m in self.state.get("mounts", []) if m is not editing and m["name"] != (editing or {}).get("name")]
        if not editing and any(m["name"] == res["name"] for m in others):
            return (f"A mount named '{res['name']}' already exists (rclone-mount-{res['name']}.service). "
                    "Each mount needs its own service name — e.g. add the folder: "
                    f"{default_mount_name(res['remote'])}.")
        mp = os.path.normpath(res["mount_point"])
        for m in others:
            omp = os.path.normpath(os.path.expanduser(m.get("mount_point", "")))
            if mp == omp or mp.startswith(omp.rstrip("/") + "/") or omp.startswith(mp.rstrip("/") + "/"):
                return (f"{res['mount_point']} overlaps the mount point of {m.get('unit_name') or m['name']} "
                        f"({m['mount_point']}). Use a separate folder for each mount.")
        mounts_after = others + [res]
        for j in self.state.get("syncs", []):
            problem = sync_loop_problem(j["source"], sync_dests(j), mounts_after)
            if problem:
                return (f"This mount would turn sync job '{j.get('label') or j['id']}' into a loop. {problem}")
        return None

    def _save_mount_entry(self, res: dict) -> None:
        old = next((m for m in self.state["mounts"] if m["name"] == res["name"]), None)
        unit_path = generate_mount_service(res)
        notes: list[str] = []
        if old and old.get("unit_name") and old["unit_name"] != unit_path.name:
            # The discovered unit had a different filename (or was a system unit). Leaving it
            # running next to the new rclone-mount-*.service stacks two mounts on one path.
            if old.get("scope", "user") == "user":
                run_systemctl_user("disable", "--now", old["unit_name"])
                old_file = Path(old.get("unit_path") or SYSTEMD_USER_DIR / old["unit_name"])
                if old_file.exists():
                    old_file.rename(old_file.with_name(old_file.name + ".bak-backupmanager"))
                notes.append(f"replaced {old['unit_name']} (backup kept as .bak-backupmanager)")
            else:
                notes.append(
                    f"system unit {old['unit_name']} still exists — disable it via 'Scan & Fix Stale Mounts'"
                )
        res["unit_name"] = unit_path.name
        res["unit_path"] = str(unit_path)
        self.state["mounts"] = [
            m for m in self.state["mounts"] if m["name"] != res["name"]
        ]
        self.state["mounts"].append(res)
        save_state(self.state)
        run_systemctl_user("daemon-reload")
        if res.get("enable", True):
            run_systemctl_user("reset-failed", unit_path.name)
            run_systemctl_user("enable", "--now", unit_path.name)
            run_systemctl_user("restart", unit_path.name)
            self._verify_unit_started(unit_path.name)
        self.refresh_all()
        if self.selected_log_unit == "ALL" and self.log_streaming:
            self.restart_log_stream()
        extra = f" ({'; '.join(notes)})" if notes else ""
        self.set_status(f"✅ Saved & applied {unit_path.name}{extra}")

    def _commit_restic_entry(self, res: dict) -> None:
        if not shutil.which("restic"):
            self.check_utility_dependencies("view-restic", silent_if_ok=False)

        sources = res.get("sources") or [res["source"]]
        for src in sources:
            try:
                Path(src).mkdir(parents=True, exist_ok=True)
                if res.get("create_marker", True):
                    (Path(src) / ".sync").touch(exist_ok=True)
            except OSError as e:
                self.notify(f"Couldn't prepare {src}: {e.strerror or e}", severity="warning")

        pass_path = ensure_restic_password_file(
            res["name"],
            custom_pass_file=res.get("custom_pass_file", ""),
            raw_password=res.get("raw_pass", ""),
            generate_if_missing=not res.get("import_existing"),
        )
        job_entry = {
            "name": res["name"],
            "source": sources[0],
            "sources": sources,
            "repo": res["repo"],
            "schedule": res["schedule"],
            "keep_daily": res["keep_daily"],
            "keep_weekly": res["keep_weekly"],
            "keep_monthly": res["keep_monthly"],
            "excludes": res["excludes"],
            "password_file": str(pass_path),
            "timer_enabled": True,
            "import_existing": bool(res.get("import_existing")),
        }
        previous = next((j for j in self.state.get("restic_jobs", []) if j["name"] == res["name"]), None)
        if previous and previous.get("extra_repos"):
            # Editing the job must keep its extra destinations (managed under 🗂️ Destinations).
            job_entry["extra_repos"] = [r for r in previous["extra_repos"] if r.get("repo") != res["repo"]]
        self.state["restic_jobs"] = [
            j for j in self.state.get("restic_jobs", []) if j["name"] != res["name"]
        ]
        self.state["restic_jobs"].append(job_entry)
        save_state(self.state)

        ok, msg = generate_restic_backup_files(job_entry, self.state)
        self.refresh_all()
        if self.selected_log_unit == "ALL" and self.log_streaming:
            self.restart_log_stream()
        self.set_status(f"✅ {msg} (Keyfile: {pass_path})" if ok else f"⚠️ {msg}")

    # =========================================================================================
    # --- SNAPSHOTS, BORG / KOPIA / TAR, CLONEZILLA & BACKUP DISCOVERY (APP SIDE) ---
    # =========================================================================================
    EXTRA_BUTTON_VIEWS: list[tuple[str, str]] = [
        ("btn-borg-", "view-borg"), ("btn-kopia-", "view-kopia"), ("btn-tar-", "view-tar"),
        ("btn-cz-", "view-clonezilla"), ("btn-disc-", "view-discover"),
        ("btn-remote-find-backups", "view-discover"),
        ("btn-zsnap-", "view-zfs-snap"), ("btn-zsched-", "view-zfs-snap"),
        ("btn-bsnap-", "view-btrfs-snap"), ("btn-bsched-", "view-btrfs-snap"),
        ("btn-restic-restore", "view-restic"),
        ("btn-restic-dests", "view-restic"),
        ("btn-ssh-", "view-ssh"),
        ("btn-sshc-", "view-ssh-connect"),
        ("btn-cfgbak-", "view-cfgbak"),
    ]

    def _extra_button_view(self, bid: str) -> str | None:
        if bid.endswith(("-del", "-del-loc")):
            return None  # removing config must work even if the tool is gone
        for prefix, view in self.EXTRA_BUTTON_VIEWS:
            if bid.startswith(prefix):
                return view
        return None

    def require_dep_ids(self, dep_ids: list[str], context_label: str) -> bool:
        """Gate a single action on specific tools (e.g. zstd + rclone for 'Send to remote')."""
        missing = [d for d in scan_dependencies(dep_ids=dep_ids) if not d["installed"]]
        if not missing:
            return True
        self.check_utility_dependencies(
            silent_if_ok=True, force_prompt=True, dep_ids_override=dep_ids, label_override=context_label
        )
        return False

    def _confirm(self, title: str, body: str, confirm_label: str, on_yes, variant: str = "error") -> None:
        self.push_screen(
            FormModal(title, [{"kind": "note", "value": body}], confirm_label, variant),
            lambda v: on_yes() if v is not None else None,
        )

    def _table_row(self, table_id: str, items: list) -> object | None:
        t = self.query_one(f"#{table_id}", DataTable)
        if t.cursor_row is not None and 0 <= t.cursor_row < len(items):
            return items[t.cursor_row]
        self.set_status("Select a row first.")
        return None

    # --- compose / mount wiring ---
    def _compose_extra_panes(self) -> ComposeResult:
        for eng_id, eng in BACKUP_ENGINES.items():
            with Vertical(id=eng["view"], classes="view-pane"):
                yield Label(eng["blurb"], classes="hint")
                with Horizontal(classes="toolbar"):
                    yield Button(f"+ Add {eng['label']} Job", variant="success", id=f"btn-{eng_id}-add")
                    yield Button("Edit", variant="primary", id=f"btn-{eng_id}-edit")
                    yield Button("Backup Now", variant="success", id=f"btn-{eng_id}-run")
                    yield Button(eng["list_label"], variant="primary", id=f"btn-{eng_id}-list")
                    yield Button("Restore…", variant="warning", id=f"btn-{eng_id}-restore")
                    yield Button("Prune Now", variant="warning", id=f"btn-{eng_id}-prune")
                    yield Button("🗂️ Destinations…", variant="primary", id=f"btn-{eng_id}-dests")
                    yield Button("Toggle Timer", id=f"btn-{eng_id}-timer")
                    yield Button("- Remove", variant="error", id=f"btn-{eng_id}-del")
                yield DataTable(id=f"{eng_id}-table")

        with Vertical(id="view-clonezilla", classes="view-pane"):
            yield Label(
                "Clonezilla images whole disks/partitions. It can't image the disk you're booted from — use "
                "Clonezilla Live for that. While it runs, the selected location is mounted at /home/partimag "
                "(Clonezilla's image folder).", classes="hint",
            )
            with Horizontal(classes="toolbar"):
                yield Button("+ Add Image Location", variant="success", id="btn-cz-add-loc")
                yield Button("Rescan Images", variant="primary", id="btn-cz-rescan")
                yield Button("💽 Launch Clonezilla on Selected Location", variant="warning", id="btn-cz-launch")
                yield Button("- Remove Location", variant="error", id="btn-cz-del-loc")
            yield Label("Image Locations (local folders or rclone remote:path):", classes="section-header")
            yield DataTable(id="cz-locs-table")
            yield Label("Detected Clonezilla Images:", classes="section-header")
            yield DataTable(id="cz-images-table")

        with Vertical(id="view-discover", classes="view-pane"):
            yield Label(
                "Scan an rclone remote (or a local path) for existing Restic, Borg, Kopia, Clonezilla and tar "
                "backups, then import them as jobs. Depth = how many folder levels deep to look.", classes="hint",
            )
            with Horizontal(classes="toolbar"):
                yield Label("Source:", classes="inline-chk")
                yield Select([], prompt="Local disk or remote…", allow_blank=True, id="disc-remote")
                yield Label("Folder:", classes="inline-chk")
                yield Input(placeholder="Pick a source first", id="disc-path")
                yield Button("📂 Browse…", variant="primary", id="btn-disc-browse")
            with Horizontal(classes="toolbar"):
                yield Label("Depth:", classes="inline-chk")
                yield Input(value="5", id="disc-depth")
                yield Button("🔎 Scan", variant="primary", id="btn-disc-scan")
                yield Button("Import Selected", variant="success", id="btn-disc-import")
                yield Label("", id="disc-target", classes="inline-chk")
            with Horizontal(id="disc-progress-row", classes="hidden"):
                yield ProgressBar(total=None, show_eta=False, show_percentage=False, id="disc-progress")
                yield Button("✖ Cancel Scan", variant="error", id="btn-disc-cancel")
            yield Label("", id="disc-progress-label", classes="hidden")
            yield DataTable(id="disc-table")

        for fs, label in (("z", "ZFS"), ("b", "Btrfs")):
            with Vertical(id=f"view-{'zfs' if fs == 'z' else 'btrfs'}-snap", classes="view-pane"):
                with Horizontal(classes="toolbar"):
                    yield Button("+ Take Snapshot", variant="success", id=f"btn-{fs}snap-create")
                    if fs == "z":
                        yield Button("Rollback to Selected", variant="warning", id="btn-zsnap-rollback")
                        yield Button("Clone to Dataset", variant="primary", id="btn-zsnap-clone")
                    else:
                        yield Button("Restore as Writable Copy", variant="primary", id="btn-bsnap-copy")
                    yield Button("Send to File / Remote", variant="primary", id=f"btn-{fs}snap-send")
                    yield Button("- Delete Selected", variant="error", id=f"btn-{fs}snap-destroy")
                    yield Button("Refresh", id=f"btn-{fs}snap-refresh")
                yield Label(f"{label} Snapshots:", classes="section-header")
                yield DataTable(id=f"{fs}snap-table")
                yield Label(f"Automatic {label} Snapshot Schedules (root systemd timers):", classes="section-header")
                with Horizontal(classes="toolbar"):
                    yield Button("+ Add Schedule", variant="success", id=f"btn-{fs}sched-add")
                    yield Button("Run Now", variant="primary", id=f"btn-{fs}sched-run")
                    yield Button("- Remove Schedule", variant="error", id=f"btn-{fs}sched-del")
                yield DataTable(id=f"{fs}sched-table")

    def _setup_extra_tables(self) -> None:
        self.discovery_results: list[dict] = []
        self._disc_progress: dict = {}
        self._disc_cancel: threading.Event | None = None
        self._disc_timer = None
        self.cz_locations_view: list[str] = []
        self.cz_images: list[dict] = []
        self.zfs_snapshots: list[dict] = []
        self.btrfs_snapshots: list[dict] = []
        self.cfgbak_entries: list[dict] = []
        self.sync_marker_cache: dict = {}
        self.cfgbak_archives: list[dict] = []
        cols = {
            "cfgbak-files-table": ("What", "File", "Size", "Notes"),
            "cfgbak-archives-table": ("Backup", "Date", "Size", "Encrypted"),
            **{f"{e}-table": ("Job", "Source", "Repository / Destination", "Schedule", "Retention", "Timer")
               for e in BACKUP_ENGINES},
            "cz-locs-table": ("Location", "Type", "Images"),
            "cz-images-table": ("Image", "Location", "Disk / Partitions"),
            "disc-table": ("Tool", "Location", "Details", "Importable"),
            "zsnap-table": ("Snapshot", "Used", "Refer", "Created"),
            "bsnap-table": ("ID", "Created", "Path on Disk", "Device"),
            "zsched-table": ("Job", "Dataset", "Recursive", "Schedule", "Keep", "Timer"),
            "bsched-table": ("Job", "Subvolume", "Snapshot Folder", "Schedule", "Keep", "Timer"),
        }
        for tid, columns in cols.items():
            t = self.query_one(f"#{tid}", DataTable)
            t.add_columns(*columns)
            t.cursor_type = "row"

    def _on_extra_view_opened(self, view_id: str) -> None:
        if view_id == "view-updates":
            self.refresh_updates_page()
        elif view_id == "view-syncs":
            self._check_sync_markers()
        elif view_id == "view-ssh-connect":
            self.refresh_ssh_connect()
        elif view_id == "view-cfgbak":
            self.refresh_cfgbak_page()
        elif view_id == "view-ssh":
            self.refresh_ssh_page()
        elif view_id in (e["view"] for e in BACKUP_ENGINES.values()):
            self.refresh_engine_tables()
        elif view_id == "view-clonezilla":
            self.refresh_clonezilla()
        elif view_id == "view-discover":
            self._refresh_discovery_remotes()
        elif view_id == "view-zfs-snap":
            self.refresh_zfs_snapshots()
        elif view_id == "view-btrfs-snap":
            self.refresh_btrfs_snapshots()

    # =========================================================================================
    # --- CONFIG BACKUP & RESTORE (APP SIDE) ---
    # =========================================================================================
    CFGBAK_SHORT = {
        "app": "⚙️ App settings", "secrets": "🔑 Repo passwords", "kopia": "📦 Kopia config",
        "rclone": "☁️ rclone remotes", "units": "🧩 User units", "scripts": "📜 Scripts",
        "ssh": "🖧 SSH config", "sshkeys": "🔐 SSH keys", "system": "🛡️ System (root)",
        "reference": "📄 Reference only",
    }

    def _compose_cfgbak_pane(self) -> ComposeResult:
        with Vertical(id="view-cfgbak", classes="view-pane"):
            yield Label(
                "Save everything backupmanager set up or relies on — rclone remotes, mounts, sync & backup jobs and "
                "their passwords, SSH keys & hosts, snapshot schedules — into one archive, and put it back after "
                "reinstalling your OS. Keep the archive OFF this computer (USB drive or a cloud remote) and encrypt "
                "it: it holds passwords and private keys.", classes="hint",
            )
            with Horizontal(classes="toolbar"):
                yield Button("💾 Back Up Config Now…", variant="success", id="btn-cfgbak-create")
                yield Button("♻️ Restore Selected Backup…", variant="warning", id="btn-cfgbak-restore")
                yield Button("🔍 List Backups in Folder", variant="primary", id="btn-cfgbak-list")
                yield Button("🔄 Rescan Files", id="btn-cfgbak-rescan")
            with Horizontal(classes="toolbar"):
                yield Label("Location:", classes="inline-chk")
                yield Select([("💻 This computer / USB drive", LOCAL_SOURCE)], value=LOCAL_SOURCE,
                             allow_blank=False, id="cfgbak-source")
                yield Label("Folder:", classes="inline-chk")
                yield Input(value=str(CFGBAK_DEFAULT_DIR), placeholder="Folder to save backups in / restore from",
                            id="cfgbak-folder")
                yield Button("📂 Browse…", variant="primary", id="btn-cfgbak-browse")
            yield Label("", id="cfgbak-summary")
            yield DataTable(id="cfgbak-files-table")
            yield Label("Backups in the folder above — select one, then ♻️ Restore:", classes="section-header")
            yield DataTable(id="cfgbak-archives-table")

    def _cfgbak_source(self) -> str:
        try:
            val = self.query_one("#cfgbak-source", Select).value
        except Exception:
            return LOCAL_SOURCE
        return LOCAL_SOURCE if val == Select.BLANK else str(val)

    def _cfgbak_folder(self) -> str:
        val = self.query_one("#cfgbak-folder", Input).value.strip()
        if self._cfgbak_source() == LOCAL_SOURCE:
            return val or str(CFGBAK_DEFAULT_DIR)
        return val

    def refresh_cfgbak_page(self) -> None:
        sel = self.query_one("#cfgbak-source", Select)
        opts = [("💻 This computer / USB drive", LOCAL_SOURCE)] + [
            (f"☁️ {r['name']} ({r['type']})", r["name"]) for r in self.remotes_list
        ]
        with self.prevent(Select.Changed):
            cur = sel.value
            sel.set_options(opts)
            sel.value = cur if cur in [v for _, v in opts] else LOCAL_SOURCE
        self.query_one("#cfgbak-summary", Label).update("⏳ Looking for configuration files…")
        self._cfgbak_scan_worker()
        self._cfgbak_list_archives()

    @work(thread=True, exclusive=True, group="cfgbak-scan")
    def _cfgbak_scan_worker(self) -> None:
        entries = collect_config_files(self.state)
        self.call_from_thread(self._cfgbak_show_files, entries)

    def _cfgbak_show_files(self, entries: list[dict]) -> None:
        self.cfgbak_entries = entries
        t = self.query_one("#cfgbak-files-table", DataTable)
        t.clear()
        counts: dict[str, int] = {}
        total = 0
        for e in entries:
            counts[e["cat"]] = counts.get(e["cat"], 0) + 1
            total += e["size"]
            notes = []
            if e["cat"] in CFGBAK_SENSITIVE:
                notes.append("🔒 secret")
            if e.get("enabled") and e["enabled"] not in ("unknown",):
                notes.append(e["enabled"])
            if not e["readable"]:
                notes.append("needs sudo to read")
            t.add_row(self.CFGBAK_SHORT.get(e["cat"], e["cat"]), _portable_path(Path(e["path"])),
                      human_size(e["size"]), ", ".join(notes) or "-")
        parts = [f"{n} {self.CFGBAK_SHORT.get(c, c).split(' ', 1)[-1].lower()}" for c, n in counts.items()]
        self.query_one("#cfgbak-summary", Label).update(
            f"[bold]{len(entries)} file(s), {human_size(total)}[/bold] will be backed up: " + ", ".join(parts)
            if entries else "No configuration files found yet."
        )

    def _cfgbak_list_archives(self) -> None:
        src, folder = self._cfgbak_source(), self._cfgbak_folder()
        if src != LOCAL_SOURCE and not self.require_dep_ids(["rclone"], "List config backups on a remote"):
            return
        t = self.query_one("#cfgbak-archives-table", DataTable)
        t.clear()
        self.cfgbak_archives = []
        self.set_status(f"🔍 Looking for config backups in {source_location(src, folder)}…")
        self._cfgbak_list_worker(src, folder)

    @work(thread=True, exclusive=True, group="cfgbak-list")
    def _cfgbak_list_worker(self, src: str, folder: str) -> None:
        archives, err = list_config_backups(src, folder)
        self.call_from_thread(self._cfgbak_show_archives, src, folder, archives, err)

    def _cfgbak_show_archives(self, src: str, folder: str, archives: list[dict], err: str) -> None:
        if (src, folder) != (self._cfgbak_source(), self._cfgbak_folder()):
            return  # the location changed while we were listing
        self.cfgbak_archives = archives
        t = self.query_one("#cfgbak-archives-table", DataTable)
        t.clear()
        for a in archives:
            t.add_row(a["name"], a["modified"], human_size(a["size"]),
                      "🔒 yes" if a["name"].endswith(".gpg") else "no")
        where = source_location(src, folder)
        if err:
            self.set_status(f"No config backups listed in {where}: {err}")
        else:
            self.set_status(f"{len(archives)} config backup(s) in {where}.")

    def _cfgbak_browse(self) -> None:
        src = self._cfgbak_source()
        if src != LOCAL_SOURCE and not self.require_dep_ids(["rclone"], "Browse a remote"):
            return
        inp = self.query_one("#cfgbak-folder", Input)
        start = inp.value.strip()
        if src != LOCAL_SOURCE and is_rclone_remote(start):
            start = start.split(":", 1)[1] if start.startswith(src) else ""

        def chosen(path: str | None) -> None:
            if path is None:
                return
            inp.value = path
            self._cfgbak_list_archives()

        self.push_screen(FolderBrowserModal(src, "Local disk" if src == LOCAL_SOURCE else src, start,
                                            title="📂 Choose the Config Backup Folder"), chosen)

    # --- back up ---
    def _cfgbak_create(self) -> None:
        entries = getattr(self, "cfgbak_entries", None)
        if not entries:
            self.set_status("Still scanning for configuration files — try again in a moment.")
            return
        src, folder = self._cfgbak_source(), self._cfgbak_folder()
        if src != LOCAL_SOURCE and not self.require_dep_ids(["rclone"], "Upload config backup"):
            return
        counts: dict[str, int] = {}
        for e in entries:
            counts[e["cat"]] = counts.get(e["cat"], 0) + 1
        fields: list[dict] = [
            {"kind": "note", "value": f"Saving to [bold]{source_location(src, folder)}[/bold]"},
            {"kind": "note", "value": "[bold]Include:[/bold]"},
        ]
        for cat, label in CFGBAK_CATEGORIES:
            if counts.get(cat):
                fields.append({"kind": "checkbox", "id": f"cat-{cat}", "value": True,
                               "label": f"{label} — {counts[cat]} file(s)"})
        has_gpg = bool(gpg_binary())
        fields += [
            {"kind": "select", "id": "encrypt", "label": "Encryption:", "value": "gpg",
             "options": [("🔒 Encrypt with a passphrase (AES-256 via gpg) — recommended", "gpg"),
                         ("No encryption (anyone with the file can read your passwords & keys)", "none")]},
            {"kind": "input", "id": "pw1", "label": "Passphrase (you'll need it to restore — don't lose it):",
             "password": True},
            {"kind": "input", "id": "pw2", "label": "Passphrase again:", "password": True},
        ]
        if not has_gpg:
            fields.append({"kind": "note", "value": "[yellow]gpg isn't installed — choosing encryption will "
                                                    "offer to install it.[/yellow]"})
        if src == LOCAL_SOURCE and os.path.expanduser(folder).startswith(str(HOME)):
            fields.append({"kind": "note", "value": "[yellow]⚠️ This folder is in your home folder — copy the "
                                                    "archive somewhere else too, or a reinstall will wipe it.[/yellow]"})

        def validate(v: dict) -> str | None:
            if not any(v.get(f"cat-{c}") for c in counts):
                return "Pick at least one thing to back up."
            if v["encrypt"] == "gpg":
                if len(v["pw1"]) < 8:
                    return "Use a passphrase of at least 8 characters."
                if v["pw1"] != v["pw2"]:
                    return "The two passphrases don't match."
            return None

        def go(v: dict | None) -> None:
            if v is None:
                return
            cats = {c for c in counts if v.get(f"cat-{c}")}
            pw = v["pw1"] if v["encrypt"] == "gpg" else ""
            if pw and not self.require_dep_ids(["gpg"], "Encrypt config backup"):
                return
            self.set_status("💾 Creating config backup…")
            self._cfgbak_create_worker(entries, cats, folder, src, pw)

        self.push_screen(FormModal("💾 Back Up backupmanager Configuration", fields, "Create Backup",
                                   "success", validate), go)

    @work(thread=True, exclusive=True, group="cfgbak-run")
    def _cfgbak_create_worker(self, entries: list[dict], cats: set[str], folder: str, src: str, pw: str) -> None:
        def progress(msg: str) -> None:
            self.call_from_thread(self.set_status, f"💾 {msg}")

        ok, msg, where = create_config_backup(entries, cats, folder, src, pw, progress)
        self.call_from_thread(self._cfgbak_created, ok, msg, where, bool(pw))

    def _cfgbak_created(self, ok: bool, msg: str, where: str, encrypted: bool) -> None:
        if not ok:
            self.set_status(f"⚠️ Config backup failed: {msg}")
            self.push_screen(ResticSnapshotsModal("Config Backup Failed", msg))
            return
        self.set_status(f"✅ Config backup saved: {where} ({msg})")
        self._cfgbak_list_archives()
        self.push_screen(ResticSnapshotsModal("Config Backup Saved", "\n".join([
            f"Saved {msg} to:", f"  {where}", "",
            "🔒 Encrypted with your passphrase." if encrypted else
            "⚠️ NOT encrypted — it contains passwords and private keys. Store it somewhere safe.",
            "",
            "To restore after reinstalling your OS:",
            "  1. Install backupmanager again (see the README) and start it.",
            "  2. Copy this archive to the new system, or reconnect the cloud remote it's on once",
            "     with 'rclone config'.",
            "  3. Open Logs & System → Config Backup & Restore, pick the folder, select the backup",
            "     and press ♻️ Restore Selected Backup.",
        ])))

    # --- restore ---
    def _cfgbak_restore_clicked(self) -> None:
        arch = self._table_row("cfgbak-archives-table", getattr(self, "cfgbak_archives", []))
        if not arch:
            self.set_status("Pick the folder holding your backup, press 🔍 List Backups in Folder, then select one.")
            return
        remote = is_rclone_remote(arch["location"])
        if remote and not self.require_dep_ids(["rclone"], "Download config backup"):
            return
        if arch["name"].endswith(".gpg"):
            if not self.require_dep_ids(["gpg"], "Decrypt config backup"):
                return

            def got_pw(v: dict | None) -> None:
                if v is not None:
                    self.set_status("🔓 Decrypting backup…")
                    self._cfgbak_load_worker(arch, v["pw"])

            self.push_screen(FormModal(f"🔒 {arch['name']}",
                                       [{"kind": "input", "id": "pw", "label": "Passphrase for this backup:",
                                         "password": True}], "Open Backup", "primary",
                                       lambda v: None if v["pw"] else "Enter the passphrase."), got_pw)
        else:
            self.set_status("📦 Opening backup…")
            self._cfgbak_load_worker(arch, "")

    @work(thread=True, exclusive=True, group="cfgbak-run")
    def _cfgbak_load_worker(self, arch: dict, pw: str) -> None:
        with tempfile.TemporaryDirectory(prefix="bm-cfgrestore-") as td:
            os.chmod(td, 0o700)
            tar_path, err = fetch_config_backup(arch["location"], Path(td), pw)
            manifest, blobs, plan = None, {}, []
            if tar_path:
                manifest, blobs, err = read_config_backup(tar_path)
                if manifest:
                    plan = plan_config_restore(manifest, blobs)
        self.call_from_thread(self._cfgbak_show_plan, arch, manifest, plan, err)

    def _cfgbak_show_plan(self, arch: dict, manifest: dict | None, plan: list[dict], err: str) -> None:
        if not manifest:
            self.set_status(f"⚠️ {err}")
            self.push_screen(ResticSnapshotsModal("Can't Open Config Backup", err))
            return
        self.set_status(f"Opened {arch['name']} — choose what to restore.")
        by_cat: dict[str, list[dict]] = {}
        for it in plan:
            by_cat.setdefault(it["cat"], []).append(it)
        fields: list[dict] = [{"kind": "note", "value":
            f"Backup of [bold]{manifest.get('hostname', '?')}[/bold] (user {manifest.get('user', '?')}), "
            f"made {manifest.get('created', '?')} by backupmanager {manifest.get('app_version', '?')}."}]
        if manifest.get("home") and manifest["home"] != str(HOME):
            fields.append({"kind": "note", "value": f"Your home folder changed ({manifest['home']} → {HOME}); "
                                                    "paths inside restored files will be updated to match."})
        if manifest.get("skipped"):
            fields.append({"kind": "note", "value": f"[yellow]{len(manifest['skipped'])} file(s) couldn't be read "
                                                    "when this backup was made and aren't in it.[/yellow]"})
        fields.append({"kind": "note", "value": "[bold]Restore:[/bold]"})
        for cat, label in CFGBAK_CATEGORIES:
            items = by_cat.get(cat)
            if not items:
                continue
            n = {s: sum(1 for i in items if i["status"] == s) for s in ("new", "changed", "same", "refused")}
            bits = [f"{n['new']} new"] if n["new"] else []
            if n["changed"]:
                bits.append(f"{n['changed']} will replace a different version")
            if n["same"]:
                bits.append(f"{n['same']} already identical")
            if n["refused"]:
                bits.append(f"{n['refused']} refused (unsafe path)")
            if cat == "reference":
                bits = [f"saved to {CFGBAK_REFERENCE_DIR} for you to compare by hand"]
            fields.append({"kind": "checkbox", "id": f"cat-{cat}", "value": True,
                           "label": f"{label} — " + ", ".join(bits)})
        fields += [
            {"kind": "checkbox", "id": "keep_bak", "value": True,
             "label": "Keep a .bak-<date> copy of every file that gets replaced"},
            {"kind": "checkbox", "id": "reenable", "value": True,
             "label": "Turn back on mounts, timers & services — the ones that were enabled when the backup was made"},
        ]
        if any(i.get("root") and i["cat"] != "reference" for i in plan):
            fields.append({"kind": "note", "value": "System files are written with sudo — you may be asked for "
                                                    "your password in the terminal."})
        tag = {"new": "NEW    ", "changed": "REPLACE", "same": "SAME   ", "refused": "REFUSED", "reference": "REF    "}
        fields.append({"kind": "text", "value": "\n".join(
            f"{tag.get(i['status'], i['status'])}  {i['path']}" for i in plan)})

        def validate(v: dict) -> str | None:
            return None if any(v.get(f"cat-{c}") for c in by_cat) else "Pick at least one thing to restore."

        def go(v: dict | None) -> None:
            if v is None:
                return
            cats = {c for c in by_cat if v.get(f"cat-{c}")}
            needs_root = any(i.get("root") and i["cat"] in cats and i["cat"] != "reference"
                             and i["status"] in ("new", "changed") for i in plan)
            note = ""
            if needs_root:
                if not self.require_dep_ids(["sudo"], "Restore system files"):
                    return
                if not self._prime_sudo():
                    cats.discard("system")
                    note = "sudo wasn't available, so the system files were skipped."
            self.set_status("♻️ Restoring configuration…")
            self._cfgbak_apply_worker(plan, cats, v["keep_bak"], v["reenable"], note)

        self.push_screen(FormModal(f"♻️ Restore {arch['name']}", fields, "Restore Selected", "warning",
                                   validate), go)

    @work(thread=True, exclusive=True, group="cfgbak-run")
    def _cfgbak_apply_worker(self, plan: list[dict], cats: set[str], keep_bak: bool, reenable: bool,
                             note: str) -> None:
        def progress(msg: str) -> None:
            self.call_from_thread(self.set_status, f"♻️ {msg}")

        # Every file is written first; units are re-enabled only after that (inside apply_config_restore).
        rep = apply_config_restore(plan, cats, keep_bak, reenable, progress)
        self.call_from_thread(self._cfgbak_restored, rep, cats, note)

    def _cfgbak_restored(self, rep: dict, cats: set[str], note: str) -> None:
        if "app" in cats and any(p.startswith(_portable_path(STATE_FILE)) for p in rep["written"]):
            self.state = load_state()
            save_state(self.state)
            # Crontab lines aren't files we can restore, so re-create every sync job's trigger.
            jobs = [j for j in self.state.get("syncs", []) if j.get("trigger") != "cron-root"]
            for j in jobs:
                if j.get("trigger") == "cron-user" and not shutil.which("crontab"):
                    continue
                ok, msg = apply_sync_job(self.state, j, dict(j))
                if not ok:
                    rep["enable_failed"].append(f"sync job {j['id']}: {msg}")
                elif j.get("trigger") in ("realtime", "cron-user"):
                    rep["enabled"].append(f"sync job {j['id']} ({SYNC_TRIGGER_SHORT[j['trigger']]})")
            if any(j.get("trigger") == "cron-root" for j in self.state.get("syncs", [])):
                rep["skipped_enable"].append("root-scheduled sync jobs: open each one with Edit and Save "
                                             "to reinstall it (needs sudo)")
            save_state(self.state)
        self.refresh_all()
        self.refresh_cfgbak_page()
        missing = self._deps_missing_for_state()
        lines = [f"✅ Restored {len(rep['written'])} file(s); {rep['same']} were already identical."]
        if rep["baks"]:
            lines.append(f"   Replaced files were kept as *.bak-<date> next to the originals ({rep['baks']}).")
        if note:
            lines.append(f"⚠️ {note}")
        for title, key in (("❌ Failed", "failed"), ("⛔ Refused (path not allowed)", "refused")):
            if rep[key]:
                lines += ["", f"{title}:"] + [f"   {x}" for x in rep[key]]
        if rep["reference"]:
            lines += ["", "📄 Saved for reference only (compare by hand, never applied automatically):"] + [
                f"   {x}" for x in rep["reference"]]
        if rep["enabled"]:
            lines += ["", "▶️ Turned back on:"] + [f"   {x}" for x in rep["enabled"]]
        if rep["skipped_enable"]:
            lines += ["", "⏸️ Not turned on yet (missing tool):"] + [f"   {x}" for x in rep["skipped_enable"]]
        if rep["enable_failed"]:
            lines += ["", "⚠️ Couldn't turn on:"] + [f"   {x}" for x in rep["enable_failed"]]
        if missing:
            lines += ["", "🧰 Your restored setup needs tools that aren't installed yet: " + ", ".join(missing),
                      "   Close this window to see the install command. Afterwards, use Start on the Mounts",
                      "   page / Toggle Timer on the backup pages for anything listed under 'Not turned on yet'."]
        self.set_status(f"✅ Config restore finished: {len(rep['written'])} file(s) restored.")

        def after(_=None) -> None:
            if missing:
                self.check_utility_dependencies(silent_if_ok=True, force_prompt=True, dep_ids_override=missing,
                                                label_override="Restored configuration")

        self.push_screen(ResticSnapshotsModal("Config Restore Report", "\n".join(lines)), after)

    def _deps_missing_for_state(self) -> list[str]:
        """Tools needed by the jobs in the (restored) state that aren't installed."""
        views: list[str] = []
        st = self.state
        if st.get("mounts"):
            views.append("view-mounts")
        if st.get("syncs"):
            views.append("view-syncs")
        if st.get("restic_jobs"):
            views.append("view-restic")
        for j in st.get("backup_jobs", []):
            eng = BACKUP_ENGINES.get(j.get("engine", ""))
            if eng:
                views.append(eng["view"])
        for j in st.get("snapshot_jobs", []):
            views.append("view-zfs-snap" if j.get("fs") == "zfs" else "view-btrfs-snap")
        if st.get("ssh_hosts"):
            views.append("view-ssh")
        if st.get("clonezilla_locations"):
            views.append("view-clonezilla")
        ids: list[str] = []
        for v in dict.fromkeys(views):
            for d in self._deps_for_view(v):
                if d not in ids:
                    ids.append(d)
        return [d["id"] for d in scan_dependencies(dep_ids=ids) if not d["installed"]] if ids else []

    def _handle_cfgbak_button(self, bid: str) -> bool:
        handlers = {
            "btn-cfgbak-create": self._cfgbak_create,
            "btn-cfgbak-restore": self._cfgbak_restore_clicked,
            "btn-cfgbak-list": self._cfgbak_list_archives,
            "btn-cfgbak-rescan": self.refresh_cfgbak_page,
            "btn-cfgbak-browse": self._cfgbak_browse,
        }
        h = handlers.get(bid)
        if h:
            h()
            return True
        return False

    # --- Restic: extra backup destinations ---
    def _restic_destinations_selected(self) -> None:
        job = self._table_row("restic-table", self.state.get("restic_jobs", []))
        if job:
            self._open_restic_destinations(job)

    def _open_restic_destinations(self, job: dict) -> None:
        self._open_destinations("restic", job)

    def _regenerate_job(self, kind: str, job: dict) -> tuple[bool, str]:
        if kind == "restic":
            return generate_restic_backup_files(job, self.state)
        return generate_engine_backup_files(job, self.state)

    def _open_destinations(self, kind: str, job: dict) -> None:
        def handle(v: dict | None) -> None:
            if not v:
                return
            if v["action"] == "add":
                self._add_destination(kind, job)
            elif v["action"] == "remove":
                extra = job.get("extra_repos", [])
                idx = v["index"] - 1
                if 0 <= idx < len(extra):
                    removed = extra.pop(idx)
                    save_state(self.state)
                    ok, msg = self._regenerate_job(kind, job)
                    self.refresh_all()
                    self.set_status(f"Removed destination {removed['repo']} from '{job['name']}' (what's already "
                                    "stored there was left untouched)." if ok else f"⚠️ {msg}")
                self._open_destinations(kind, job)

        self.push_screen(ResticDestinationsModal(job, kind), handle)

    def _restic_add_destination(self, job: dict, prefill: dict | None = None, notice: str = "") -> None:
        self._add_destination("restic", job, prefill, notice)

    def _add_destination(self, kind: str, job: dict, prefill: dict | None = None, notice: str = "") -> None:
        pre = prefill or {}
        label = "Restic" if kind == "restic" else BACKUP_ENGINES[kind]["label"]
        has_pass = kind in ("restic", "borg", "kopia")
        taken = {r["repo"] for r in restic_repos(job)}
        found = [r["import"]["repo"] for r in getattr(self, "discovery_results", [])
                 if r.get("tool") == kind and r.get("import") and r["import"].get("repo")
                 and r["import"]["repo"] not in taken]
        placeholder = {"restic": "rclone:myremote:restic-repo", "borg": "ssh://user@host/~/borg-repo or /mnt/backup/borg",
                       "kopia": "rclone:myremote:kopia-repo or /mnt/backup/kopia",
                       "tar": "myremote:tar-backups or /mnt/usb/tar-backups"}[kind]
        what = "folder or remote" if kind == "tar" else "repository"
        fields: list[dict] = []
        if notice:
            fields.append({"kind": "note", "value": f"[bold red]⚠️ {notice}[/bold red]"})
        fields.append({"kind": "note", "value": f"Add another {label} {what} for [bold]{job['name']}[/bold] — "
                       f"{sources_display(job)} will be backed up there too, on the same schedule."})
        if found and not pre.get("repo"):
            fields.append({"kind": "select", "id": "found", "label": f"{label} backups found by 'Find Existing Backups':",
                           "options": [("— type a location below instead —", "")] + [(f, f) for f in found],
                           "value": ""})
        fields.append({"kind": "input", "id": "repo", "label": f"Location of the {what}:",
                       "value": pre.get("repo", ""), "placeholder": placeholder})
        if has_pass:
            fields += [
                {"kind": "input", "id": "rawpass", "label": "Its password (required for an existing repository; "
                 "blank = generate one for a new repository):", "value": "", "password": True},
                {"kind": "input", "id": "passfile", "label": "…or an existing password file (optional):",
                 "value": pre.get("password_file", ""),
                 "placeholder": "blank = stored in ~/.config/backupmanager/restic-secrets/"},
                {"kind": "checkbox", "id": "import", "label": "Existing repository — use it as-is, never initialise it",
                 "value": pre.get("import_existing", True)},
            ]
        elif job.get("encrypt"):
            fields.append({"kind": "note", "value": "[dim]Archives are encrypted with this job's own passphrase, "
                                                    "the same for every destination.[/dim]"})

        def clean(v: dict) -> str:
            repo = (v.get("found") or v.get("repo") or "").strip()
            if kind == "kopia" and is_rclone_remote(repo):
                repo = f"rclone:{repo}"
            if not is_rclone_remote(repo) and not repo.startswith(("rclone:", "ssh://", "sftp:")):
                repo = os.path.expanduser(repo)
            return repo

        def validate(v: dict) -> str | None:
            repo = clean(v)
            if not repo:
                return f"Enter (or pick) a {what} location."
            if repo in taken:
                return "That's already one of this job's destinations."
            if kind == "borg" and (is_rclone_remote(repo) or repo.startswith("rclone:")):
                return ("Borg can't use rclone remotes directly. Mount the remote under 'Rclone: Systemd Mounts' "
                        "and use the mount path, or use ssh://user@host/path.")
            return None

        def handle(v: dict | None) -> None:
            if not v:
                self._open_destinations(kind, job)
                return
            repo = clean(v)
            prefix = "" if kind == "restic" else f"{kind}-"
            secret_name = f"{prefix}{job['name']}--{slugify(repo, 'dest')}"

            def save(mark_import: bool, force_new: bool) -> None:
                imported = False if force_new else (mark_import or bool(v.get("import")))
                pass_path = ""
                if has_pass:
                    pass_path = str(ensure_restic_password_file(
                        secret_name, custom_pass_file=v.get("passfile", ""), raw_password=v.get("rawpass", ""),
                        generate_if_missing=not imported))
                job.setdefault("extra_repos", []).append(
                    {"repo": repo, "password_file": pass_path, "import_existing": imported})
                save_state(self.state)
                ok, msg = self._regenerate_job(kind, job)
                self.refresh_all()
                self.update_dependency_indicator()
                state = ("existing repository" if imported else "new — created on the next run") if has_pass \
                    else "archives go there from the next run"
                self.set_status(f"✅ Added {repo} to '{job['name']}' ({state})." if ok else f"⚠️ {msg}")
                self._open_destinations(kind, job)

            if not has_pass:
                save(False, False)
                return
            password = self._probe_password(v.get("rawpass", ""), v.get("passfile", ""),
                                            str(RESTIC_SECRETS_DIR / f"{secret_name}.pass"))

            def reopen(msg: str) -> None:
                self._add_destination(kind, job, {"repo": repo, "password_file": v.get("passfile", ""),
                                                  "import_existing": bool(v.get("import"))}, msg)

            self._check_repo_then(kind, label, repo, password, False, bool(v.get("import")), save, reopen)

        self.push_screen(FormModal(f"🗂️ Add {label} Destination", fields, "Check & Add" if has_pass else "Add",
                                   "success", validate), handle)

    # =========================================================================================
    # --- UPDATES (APP SIDE) ---
    # =========================================================================================
    def _compose_updates_pane(self) -> ComposeResult:
        with Vertical(id="view-updates", classes="view-pane"):
            yield Label(f"Looks for a newer backupmanager.py at github.com/{UPDATE_REPO} ({UPDATE_BRANCH} branch). "
                        "Installing keeps your current version next to it as backupmanager.py.bak-<version>; "
                        "your settings and jobs are untouched.", classes="hint")
            yield Label("", id="upd-status")
            with Horizontal(classes="toolbar"):
                yield Button("🔄 Check Now", variant="primary", id="btn-upd-check")
                yield Button("⬇ Download & Install", variant="success", id="btn-upd-install", disabled=True)
                yield Button("Skip This Version", id="btn-upd-skip", disabled=True)
            yield Checkbox("Check for updates when backupmanager starts (at most once a day)",
                           value=bool(self.state.get("update_check", True)), id="upd-auto")
            yield Label("What's new:", classes="section-header")
            yield TextArea("", read_only=True, id="upd-changelog")

    def _update_status_text(self) -> str:
        info = getattr(self, "update_info", None) or {}
        last = self.state.get("last_update_check") or 0
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(last)) if last else "never"
        line = f"Installed: [bold]{APP_VERSION}[/bold]   ·   Last checked: {when}"
        if getattr(self, "update_checking", False):
            line += f"\n⏳ Checking github.com/{UPDATE_REPO}…"
        elif info.get("unversioned"):
            line += ("\n[yellow]The backupmanager.py on GitHub is older than this one (it's from before version "
                     "numbers were added), so there's nothing newer to install.[/yellow] Push this version to "
                     "GitHub; from then on, newer pushes show up here.")
        elif info.get("error"):
            line += f"\n[yellow]Couldn't check: {info['error']}[/yellow]"
        elif info.get("newer"):
            line += f"\n[bold green]Version {info['latest']} is available.[/bold green]"
        elif info.get("latest"):
            line += f"\n[green]You're up to date[/green] (GitHub has {info['latest']})."
        path = running_script_path()
        if (path.parent / ".git").exists():
            line += f"\n[dim]{path.parent} is a git checkout — 'git pull' there works too.[/dim]"
        return line

    def refresh_updates_page(self) -> None:
        info = getattr(self, "update_info", None) or {}
        self.query_one("#upd-status", Label).update(self._update_status_text())
        newer = bool(info.get("newer"))
        checking = getattr(self, "update_checking", False)
        self.query_one("#btn-upd-check", Button).disabled = checking
        self.query_one("#btn-upd-check", Button).label = "⏳ Checking…" if checking else "🔄 Check Now"
        inst = self.query_one("#btn-upd-install", Button)
        inst.disabled = not newer
        inst.label = f"⬇ Download & Install {info['latest']}" if newer else "⬇ Download & Install (no update found)"
        self.query_one("#btn-upd-skip", Button).disabled = not newer
        text = info.get("changelog") or ("" if not newer else "(No changelog entry found for this version.)")
        self.query_one("#upd-changelog", TextArea).load_text(text)

    def _maybe_auto_check_updates(self) -> None:
        if not self.state.get("update_check", True):
            return
        if time.time() - float(self.state.get("last_update_check") or 0) < UPDATE_CHECK_INTERVAL:
            return
        self._update_check_worker(False)

    @work(thread=True, exclusive=True, group="update-check")
    def _update_check_worker(self, manual: bool) -> None:
        info = check_for_update()
        self.call_from_thread(self._update_checked, info, manual)

    def _update_checked(self, info: dict, manual: bool) -> None:
        self.update_info = info
        self.update_checking = False
        if not info.get("error"):  # includes "GitHub's copy is older/unversioned"
            self.state["last_update_check"] = int(time.time())
            save_state(self.state)
        btn = self.query_one("#btn-update-available", Button)
        show = info.get("newer") and (manual or info.get("latest") != self.state.get("update_skip"))
        if show:
            btn.label = f"⬆ Update {info['latest']}"
            btn.remove_class("hidden")
            if not manual:
                self.notify(f"backupmanager {info['latest']} is available (you have {APP_VERSION}). "
                            "Click ⬆ Update in the top bar to see what's new.", timeout=10)
        else:
            btn.add_class("hidden")
        if self.current_view == "view-updates":
            self.refresh_updates_page()
        if manual:
            if info.get("unversioned"):
                self.set_status("ℹ️ GitHub has an older, unversioned backupmanager.py — nothing newer to install.")
            elif info.get("error"):
                self.set_status(f"⚠️ Couldn't check for updates: {info['error']}")
            elif info.get("newer"):
                self.set_status(f"⬆ Version {info['latest']} is available.")
            else:
                self.set_status(f"✅ You're up to date ({APP_VERSION}).")

    def _handle_update_button(self, bid: str) -> bool:
        if bid == "btn-update-available":
            self._switch_to_view("view-updates")
        elif bid == "btn-upd-check":
            self.update_checking = True
            self.refresh_updates_page()
            self.set_status("🔄 Checking GitHub for updates…")
            self._update_check_worker(True)
        elif bid == "btn-upd-skip":
            info = getattr(self, "update_info", None) or {}
            self.state["update_skip"] = info.get("latest", "")
            save_state(self.state)
            self.query_one("#btn-update-available", Button).add_class("hidden")
            self.set_status(f"Skipping {info.get('latest')} — you'll be told about the next version after it.")
        elif bid == "btn-upd-install":
            info = getattr(self, "update_info", None) or {}
            if not info.get("newer"):
                return True
            self._confirm(f"Install backupmanager {info['latest']}?",
                          f"Downloads backupmanager.py {info['latest']} from GitHub and replaces "
                          f"[bold]{running_script_path()}[/bold]. Your current version is kept as "
                          f"{running_script_path().name}.bak-{APP_VERSION}, and your settings and jobs are untouched."
                          "\n\nbackupmanager restarts afterwards.",
                          "Download & Install", lambda: self._update_install_worker(info["latest"]), variant="success")
        else:
            return False
        return True

    @work(thread=True, exclusive=True, group="update-install")
    def _update_install_worker(self, version: str) -> None:
        self.call_from_thread(self.set_status, f"⬇ Downloading backupmanager {version}…")
        ok, msg, backup = install_update(version)
        self.call_from_thread(self._update_installed, ok, msg, backup)

    def _update_installed(self, ok: bool, msg: str, backup: str) -> None:
        if not ok:
            self.set_status(f"⚠️ {msg}")
            self.push_screen(ResticSnapshotsModal("Update not installed", msg))
            return
        self.set_status(f"✅ {msg}")

        def restart() -> None:
            self.restart_after_exit = True
            self.exit()

        self._confirm("Update installed", f"{msg}\nThe previous version was saved as {backup}.\n\n"
                      "Restart backupmanager now to use it?", "Restart Now", restart, variant="success")

    def action_open_menu(self) -> None:
        if isinstance(self.screen, NavMenuModal) or len(self.screen_stack) > 1:
            return  # not over another dialog

        def chosen(view_id: str | None) -> None:
            if view_id:
                self._switch_to_view(view_id)
            else:
                self.call_after_refresh(self._focus_view_table, self.current_view)

        self.push_screen(NavMenuModal(self.current_view), chosen)

    def _setup_themes(self) -> None:
        for t in make_custom_themes():
            try:
                self.register_theme(t)
            except Exception:
                pass
        self.bm_apply_theme(self.state.get("theme") or "textual-dark", save=False)

    def bm_theme_choices(self) -> list[tuple[str, str]]:
        available = set(getattr(self, "available_themes", {}) or {})
        out = [(n, l) for n, l in BUILTIN_THEME_LABELS[:2] if n in available]
        out += [(t["name"], t["label"]) for t in CUSTOM_THEMES if t["name"] in available]
        out += [(n, l) for n, l in BUILTIN_THEME_LABELS[2:] if n in available]
        return out

    def bm_apply_theme(self, name: str, save: bool = True) -> None:
        if Theme is None:
            return
        try:
            self.theme = name
        except Exception:
            self.theme = "textual-dark"
            name = "textual-dark"
        self.set_class(name == "win95", "-win95")
        if save and self.state.get("theme") != name:
            self.state["theme"] = name
            save_state(self.state)

    def action_pick_theme(self) -> None:
        if Theme is None:
            self.notify("Themes need a newer Textual (0.86+). Delete ~/.config/backupmanager/venv and restart "
                        "to get the latest.", severity="warning", timeout=10)
            return
        if len(self.screen_stack) > 1:
            return

        def chosen(name: str | None) -> None:
            if name:
                self.bm_apply_theme(name, save=True)
                label = dict(self.bm_theme_choices()).get(name, name)
                self.set_status(f"🎨 Theme: {label}")

        self.push_screen(ThemePickerModal(self.bm_theme_choices(), self.theme), chosen)

    def action_show_help(self) -> None:
        if len(self.screen_stack) > 1:
            return
        self.push_screen(HelpModal(self.current_view))

    def action_show_about(self) -> None:
        if len(self.screen_stack) > 1:
            return

        def done(v: str | None) -> None:
            if v == "updates":
                self._switch_to_view("view-updates")

        self.push_screen(AboutModal(), done)

    def _handle_extra_button(self, bid: str) -> bool:
        if bid in ("nav-menu", "btn-home-menu"):
            self.action_open_menu()
            return True
        if bid == "btn-help":
            self.action_show_help()
            return True
        if bid in ("btn-theme", "btn-home-theme"):
            self.action_pick_theme()
            return True
        if bid == "btn-about":
            self.action_show_about()
            return True
        if bid.startswith("btn-home-go-"):
            self._switch_to_view(bid[len("btn-home-go-"):])
            return True
        if self._handle_update_button(bid):
            return True
        if self._handle_cfgbak_button(bid):
            return True
        if self._handle_sshc_button(bid):
            return True
        if self._handle_ssh_button(bid):
            return True
        if self._handle_engine_button(bid):
            return True
        handlers = {
            "btn-restic-restore": self._restic_restore_selected,
            "btn-restic-dests": self._restic_destinations_selected,
            "btn-copy-files": lambda: self.require_dep_ids(["rclone"], "Copy Files") and self._open_copy_dialog(),
            "btn-remote-find-backups": self._find_backups_on_selected_remote,
            "btn-disc-scan": self._discovery_scan_clicked,
            "btn-disc-import": self._discovery_import_selected,
            "btn-disc-cancel": self._discovery_cancel,
            "btn-disc-browse": self._discovery_browse,
            "btn-cz-add-loc": self._cz_add_location,
            "btn-cz-del-loc": self._cz_remove_location,
            "btn-cz-rescan": self.refresh_clonezilla,
            "btn-cz-launch": self._cz_launch_selected,
            "btn-zsnap-create": self._zsnap_create,
            "btn-zsnap-rollback": self._zsnap_rollback,
            "btn-zsnap-clone": self._zsnap_clone,
            "btn-zsnap-send": lambda: self._snap_send("zfs"),
            "btn-zsnap-destroy": self._zsnap_destroy,
            "btn-zsnap-refresh": self.refresh_zfs_snapshots,
            "btn-bsnap-create": self._bsnap_create,
            "btn-bsnap-copy": self._bsnap_copy,
            "btn-bsnap-send": lambda: self._snap_send("btrfs"),
            "btn-bsnap-destroy": self._bsnap_destroy,
            "btn-bsnap-refresh": lambda: (self._prime_sudo(), self.refresh_btrfs_snapshots()),
            "btn-zsched-add": lambda: self._sched_add("zfs"),
            "btn-zsched-run": lambda: self._sched_run("zfs"),
            "btn-zsched-del": lambda: self._sched_remove("zfs"),
            "btn-bsched-add": lambda: self._sched_add("btrfs"),
            "btn-bsched-run": lambda: self._sched_run("btrfs"),
            "btn-bsched-del": lambda: self._sched_remove("btrfs"),
        }
        fn = handlers.get(bid)
        if not fn:
            return False
        fn()
        return True

    # --- Borg / Kopia / Tar jobs ---
    def _engine_jobs(self, engine: str) -> list[dict]:
        return [j for j in self.state.get("backup_jobs", []) if j.get("engine") == engine]

    def refresh_engine_tables(self) -> None:
        for engine, eng in BACKUP_ENGINES.items():
            t = self.query_one(f"#{engine}-table", DataTable)
            t.clear()
            for j in self._engine_jobs(engine):
                tstat = get_unit_timer_status(backup_unit_base(engine, j["name"]))
                if eng["dwm"]:
                    ret = f"{j.get('keep_daily', 7)}d / {j.get('keep_weekly', 4)}w / {j.get('keep_monthly', 6)}m"
                else:
                    ret = f"last {j.get('keep_last', 5)}"
                    if engine == "tar":
                        ret += f" · {j.get('compression', 'zstd')}{' · gpg' if j.get('encrypt') else ''}"
                n_repos = len(restic_repos(j))
                t.add_row(j["name"], sources_display(j),
                          j["repo"] + (f"  (+{n_repos - 1} more)" if n_repos > 1 else ""),
                          j.get("schedule", "manual"), ret,
                          timer_status_label(tstat, j.get("schedule", "manual")))

    def _backup_job_fields(self, engine: str, j: dict, editing: bool) -> list[dict]:
        eng = BACKUP_ENGINES[engine]
        cur_sched = j.get("schedule", "*-*-* 02:00:00")
        preset_values = {v for _, v in SCHEDULE_PRESETS if v != "CUSTOM"}
        fields: list[dict] = [
            {"kind": "note", "value": f"[dim]{eng['blurb']}[/dim]"},
            {"kind": "input", "id": "name", "label": "Job Slug (letters, digits, - _ .):",
             "value": j.get("name", ""), "placeholder": "documents", "disabled": editing},
            {"kind": "paths", "id": "source", "label": "Folders to back up (one per line — all go into the same backup):",
             "value": job_sources(j)},
            {"kind": "input", "id": "repo", "label": eng["repo_label"],
             "value": j.get("repo", ""), "placeholder": eng["repo_placeholder"]},
            {"kind": "select", "id": "sched-preset", "label": "Schedule Preset:", "options": SCHEDULE_PRESETS,
             "value": cur_sched if cur_sched in preset_values else "CUSTOM"},
            {"kind": "input", "id": "sched-custom", "label": "Systemd OnCalendar Expression (or 'manual'):",
             "value": cur_sched},
        ]
        if eng["dwm"]:
            fields += [
                {"kind": "input", "id": "keep_daily", "label": "Keep Daily:", "value": j.get("keep_daily", 7)},
                {"kind": "input", "id": "keep_weekly", "label": "Keep Weekly:", "value": j.get("keep_weekly", 4)},
                {"kind": "input", "id": "keep_monthly", "label": "Keep Monthly:", "value": j.get("keep_monthly", 6)},
            ]
        else:
            fields.append({"kind": "input", "id": "keep_last", "label": "Keep the newest N archives:",
                           "value": j.get("keep_last", 5)})
        if engine == "tar":
            fields += [
                {"kind": "select", "id": "compression", "label": "Compression:",
                 "options": [("zstd (fast, good ratio)", "zstd"), ("gzip (most compatible)", "gzip"),
                             ("xz (smallest, slow)", "xz"), ("none", "none")],
                 "value": j.get("compression", "zstd")},
                {"kind": "checkbox", "id": "encrypt",
                 "label": "Encrypt archives with GPG (AES-256, uses the password below)",
                 "value": j.get("encrypt", False)},
            ]
        fields += [
            {"kind": "input", "id": "excludes", "label": "Exclude Patterns (comma-separated):",
             "value": j.get("excludes", "*.tmp,*.part,*~")},
            {"kind": "input", "id": "passfile",
             "label": "Password File (blank = auto-generate under ~/.config/backupmanager/restic-secrets/):",
             "value": j.get("password_file", ""), "placeholder": "Auto-managed keyfile"},
            {"kind": "input", "id": "rawpass",
             "label": "Repository Password (needed for an existing repository; blank = keep current, "
                      "or generate one for a brand-new repository):",
             "value": "", "password": True, "placeholder": "Leave blank to keep existing / auto-generate"},
            {"kind": "note", "value": "[dim]Tick the next box for a repository that already exists: it is never "
                                      "re-initialised, and its existing password is required.[/dim]"},
            {"kind": "checkbox", "id": "import",
             "label": "Existing repository — import it",
             "value": j.get("import_existing", False)},
            {"kind": "checkbox", "id": "marker", "label": "Ensure a .sync safety marker exists in every source folder",
             "value": True},
        ]
        return fields

    def _open_backup_job_modal(self, engine: str, existing: dict | None = None, prefill: dict | None = None,
                               notice: str = "") -> None:
        eng = BACKUP_ENGINES[engine]
        editing = existing is not None
        base = prefill or existing or {}

        def validate(v: dict) -> str | None:
            name = sanitize_slug(v.get("name") or base.get("name", ""))
            if not name or not v.get("repo"):
                return "Slug and repository/destination are required."
            problem = sources_problem(v.get("source") or [])
            if problem:
                return problem
            if not editing and any(j["name"] == name for j in self._engine_jobs(engine)):
                return f"A {eng['label']} job named '{name}' already exists."
            try:
                for k in ("keep_daily", "keep_weekly", "keep_monthly", "keep_last"):
                    if k in v:
                        int(v[k])
            except ValueError:
                return "Retention values must be whole numbers."
            if engine == "borg" and (is_rclone_remote(v["repo"]) or v["repo"].startswith("rclone:")):
                return ("Borg can't use rclone remotes directly. Mount the remote under 'Rclone: Systemd Mounts' "
                        "and use the mount path, or use ssh://user@host/path.")
            needs_pass = eng["password"] or (engine == "tar" and v.get("encrypt"))
            if needs_pass and v.get("import") and not v.get("rawpass"):
                pf = v.get("passfile") or ""
                if not pf or not Path(os.path.expanduser(pf)).exists():
                    return "Importing an existing repository needs its password (or an existing password file)."
            return None

        def handle(v: dict | None) -> None:
            if v:
                self._save_backup_entry(engine, v, existing)

        title = f"🛡️ Edit {eng['label']} Job: {existing['name']}" if editing else (
            f"📥 Import Existing {eng['label']} Backup" if prefill else f"🛡️ New {eng['label']} Backup Job")
        fields = self._backup_job_fields(engine, base, editing)
        if notice:
            fields.insert(0, {"kind": "note", "value": f"[bold red]⚠️ {notice}[/bold red]"})
        self.push_screen(FormModal(title, fields, "Save Job", "success", validate), handle)

    def _commit_backup_entry(self, engine: str, v: dict, existing: dict | None) -> None:
        eng = BACKUP_ENGINES[engine]
        name = sanitize_slug(v.get("name") or (existing or {}).get("name", ""))
        sources = list(v["source"])
        source = sources[0]
        repo = v["repo"].strip()
        if engine == "kopia" and is_rclone_remote(repo):
            repo = f"rclone:{repo}"
        if not is_rclone_remote(repo) and not repo.startswith(("rclone:", "ssh://")):
            repo = os.path.expanduser(repo)

        for src in sources:
            try:
                Path(src).mkdir(parents=True, exist_ok=True)
                if v.get("marker"):
                    (Path(src) / ".sync").touch(exist_ok=True)
            except OSError as e:
                self.notify(f"Could not prepare source folder {src}: {e.strerror or e}", severity="warning")

        needs_pass = eng["password"] or (engine == "tar" and v.get("encrypt"))
        pass_file = ""
        if needs_pass:
            pass_file = str(ensure_restic_password_file(
                f"{engine}-{name}",
                custom_pass_file=v.get("passfile", ""),
                raw_password=v.get("rawpass", ""),
                generate_if_missing=not v.get("import"),
            ))
        job = {
            "engine": engine,
            "name": name,
            "source": source,
            "sources": sources,
            "repo": repo,
            "schedule": v.get("sched-custom") or "manual",
            "excludes": v.get("excludes", ""),
            "password_file": pass_file,
            "import_existing": bool(v.get("import")),
            "timer_enabled": True,
        }
        if eng["dwm"]:
            job.update({k: int(v[k]) for k in ("keep_daily", "keep_weekly", "keep_monthly")})
        else:
            job["keep_last"] = int(v["keep_last"])
        if engine == "tar":
            job["compression"] = v.get("compression", "zstd")
            job["encrypt"] = bool(v.get("encrypt"))

        jobs = self.state.setdefault("backup_jobs", [])
        previous = next((j for j in jobs if j.get("engine") == engine and j["name"] == name), None)
        if previous and previous.get("extra_repos"):
            # Editing must keep the job's extra destinations (managed under 🗂️ Destinations).
            job["extra_repos"] = [r for r in previous["extra_repos"] if r.get("repo") != repo]
        self.state["backup_jobs"] = [j for j in jobs if not (j.get("engine") == engine and j["name"] == name)]
        self.state["backup_jobs"].append(job)
        save_state(self.state)
        ok, msg = generate_engine_backup_files(job, self.state)
        self.refresh_all()
        if self.selected_log_unit == "ALL" and self.log_streaming:
            self.restart_log_stream()
        extra = f" (Keyfile: {pass_file})" if pass_file and not v.get("import") else ""
        self.set_status(f"✅ {msg}{extra}" if ok else f"⚠️ {msg}")
        # Make sure any tool this particular job needs (rclone, gpg, zstd, ssh...) is present.
        self.update_dependency_indicator()

    def _handle_engine_button(self, bid: str) -> bool:
        m = re.match(r"^btn-(borg|kopia|tar)-(add|edit|run|list|restore|prune|timer|del|dests)$", bid)
        if not m:
            return False
        engine, action = m.groups()
        if action == "add":
            self._open_backup_job_modal(engine)
            return True
        job = self._table_row(f"{engine}-table", self._engine_jobs(engine))
        if not job:
            return True
        if action == "edit":
            self._open_backup_job_modal(engine, existing=job)
        elif action == "dests":
            self._open_destinations(engine, job)
        elif action == "list":
            self._pick_restic_repo(job, "List backups in which destination?",
                                   lambda idx: self.run_engine_script_worker(engine, job, "list", idx))
        elif action in ("run", "prune"):
            self.run_engine_script_worker(engine, job, action)
        elif action == "restore":
            self._pick_restic_repo(job, "Restore from which destination?",
                                   lambda idx: self.restore_flow_worker(engine, job, idx))
        elif action == "timer":
            tstat = get_unit_timer_status(backup_unit_base(engine, job["name"]))
            if tstat["timer_active"] == "active":
                run_systemctl_user("disable", "--now", tstat["timer_name"])
                job["timer_enabled"] = False
                save_state(self.state)
                self.refresh_engine_tables()
                self.set_status(f"⏸ Disabled timer {tstat['timer_name']}.")
            else:
                if job.get("schedule", "manual").lower() == "manual":
                    job["schedule"] = "*-*-* 02:00:00"
                job["timer_enabled"] = True
                save_state(self.state)
                ok, msg = generate_engine_backup_files(job, self.state)
                self.refresh_engine_tables()
                self.set_status(f"✅ {msg}" if ok else f"⚠️ {msg}")
        elif action == "del":
            def do_remove() -> None:
                remove_backup_job_files(engine, job["name"])
                self.state["backup_jobs"] = [j for j in self.state.get("backup_jobs", []) if j is not job]
                save_state(self.state)
                self.refresh_all()
                self.set_status(f"Removed {engine} job '{job['name']}' (repository data & password file kept).")

            self._confirm(f"Remove {BACKUP_ENGINES[engine]['label']} job '{job['name']}'?",
                          "The script, service and timer are removed. Your backups and password file are kept.",
                          "Remove Job", do_remove)
        return True

    @work
    async def run_engine_script_worker(self, engine: str, job: dict, action: str, repo_index: int = 1) -> None:
        script = backup_script_path(engine, job["name"])
        if not script.exists():
            generate_engine_backup_files(job, self.state)
        args = {"run": [], "list": ["--list"], "prune": ["--prune-only"]}[action]
        label = {"run": "backup", "list": "listing", "prune": "prune"}[action]
        self.set_status(f"⏳ Running {engine} {label} for '{job['name']}'...")
        try:
            proc = await asyncio.create_subprocess_exec(
                str(script), *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
                env={**os.environ, "REPO_INDEX": str(repo_index)},
            )
            stdout, _ = await proc.communicate()
        except Exception as e:
            self.set_status(f"❌ Could not run {script.name}: {e}")
            return
        output = stdout.decode("utf-8", errors="replace").strip()
        self.refresh_engine_tables()
        if action == "list":
            text = format_kopia_listing(output)[0] if engine == "kopia" and proc.returncode == 0 else output
            self.push_screen(ResticSnapshotsModal(
                f"{BACKUP_ENGINES[engine]['label']} — {job['name']}", text or "Nothing found."))
            self.set_status(f"Loaded {engine} listing for '{job['name']}'.")
        elif proc.returncode == 0:
            self.set_status(f"✅ {engine} {label} completed for '{job['name']}'.")
        else:
            last = output.splitlines()[-1] if output else f"exit code {proc.returncode}"
            self.set_status(f"❌ {engine} {label} failed for '{job['name']}': {last}")

    # --- Restore (Restic / Borg / Kopia / Tar) ---
    def _restic_restore_selected(self) -> None:
        jobs = self.state.get("restic_jobs", [])
        job = self._table_row("restic-table", jobs)
        if job:
            self._pick_restic_repo(job, "Restore from which repository?",
                                   lambda idx: self.restore_flow_worker("restic", job, idx))

    def _pick_restic_repo(self, job: dict, title: str, then) -> None:
        """Jobs with several destinations: ask which repository; otherwise use the main one."""
        repos = restic_repos(job)
        if len(repos) == 1:
            then(1)
            return
        self.push_screen(FormModal(title, [
            {"kind": "select", "id": "idx", "label": "Repository:",
             "options": [(f"{i + 1}. {r['repo']}" + (" (main)" if i == 0 else ""), str(i + 1))
                         for i, r in enumerate(repos)], "value": "1"},
        ], "Continue", "primary"), lambda v: then(int(v["idx"])) if v else None)

    @work
    async def restore_flow_worker(self, kind: str, job: dict, repo_index: int = 1) -> None:
        if kind == "restic":
            script = SCRIPTS_DIR / f"restic-backup-{job['name']}.sh"
            if not script.exists():
                generate_restic_backup_files(job, self.state)
            list_args = ["--snapshots"]
            id_label = "Snapshot ID to restore (or 'latest'):"
        else:
            script = backup_script_path(kind, job["name"])
            if not script.exists():
                generate_engine_backup_files(job, self.state)
            list_args = ["--list"]
            id_label = BACKUP_ENGINES[kind]["id_label"]
        self.set_status(f"⏳ Loading restore points for '{job['name']}'...")
        try:
            proc = await asyncio.create_subprocess_exec(
                str(script), *list_args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
                env={**os.environ, "REPO_INDEX": str(repo_index)},
            )
            stdout, _ = await proc.communicate()
        except Exception as e:
            self.set_status(f"❌ Could not run {script.name}: {e}")
            return
        out = stdout.decode("utf-8", errors="replace").strip()
        if proc.returncode != 0:
            self.set_status(f"❌ Couldn't list restore points: {out.splitlines()[-1] if out else proc.returncode}")
            return
        listing, default_id = format_restore_listing(kind, out)
        live = [Path(x).resolve() for x in job_sources(job)]

        def validate(v: dict) -> str | None:
            if not v.get("rid") or not v.get("target"):
                return "Choose a restore point and a target directory."
            target = Path(os.path.expanduser(v["target"])).resolve()
            for source in live:
                if target == source or source in target.parents or target in source.parents:
                    return (f"Restore into a separate folder — not a live source ({source}), inside it, "
                            "or above it.")
            if target.exists() and any(target.iterdir()):
                return "Target folder isn't empty — pick a new folder."
            return None

        def handle(v: dict | None) -> None:
            if v:
                self._run_restore_in_terminal(script, v["rid"], os.path.expanduser(v["target"]), repo_index)

        self.push_screen(FormModal(
            f"♻️ Restore — {job['name']} ({kind})",
            [
                {"kind": "text", "value": listing},
                {"kind": "input", "id": "rid", "label": id_label, "value": default_id},
                {"kind": "input", "id": "target", "label": "Restore into (new, empty folder):",
                 "value": str(HOME / "restore" / f"{kind}-{job['name']}")},
            ],
            "Restore", "warning", validate,
        ), handle)
        self.set_status("Pick a restore point.")

    def _run_restore_in_terminal(self, script: Path, rid: str, target: str, repo_index: int = 1) -> None:
        with self.suspend():
            print(f"\n>>> Restoring '{rid}' into {target}\n")
            res = subprocess.run([str(script), "--restore", rid, target],
                                 env={**os.environ, "REPO_INDEX": str(repo_index)})
            print("\n✅ Restore finished." if res.returncode == 0 else f"\n❌ Restore exited with code {res.returncode}.")
            input("\nPress Enter to return to Backup Manager...")
        self.set_status(f"✅ Restored into {target}" if res.returncode == 0 else f"❌ Restore failed ({res.returncode}).")

    # --- Discovery of existing backups ---
    def _refresh_discovery_remotes(self) -> None:
        sel = self.query_one("#disc-remote", Select)
        opts = [("💻 Local disk (this computer)", LOCAL_SOURCE)] + [
            (f"☁️ {r['name']} ({r['type']})", r["name"]) for r in self.remotes_list
        ]
        with self.prevent(Select.Changed):
            cur = sel.value
            sel.set_options(opts)
            if cur != Select.BLANK and cur in [v for _, v in opts]:
                sel.value = cur
        self._update_discovery_target()

    def _discovery_source(self) -> str:
        val = self.query_one("#disc-remote", Select).value
        return "" if val == Select.BLANK else str(val)

    def _update_discovery_target(self) -> None:
        """Show the exact location that 'Scan' will use, next to the buttons."""
        src = self._discovery_source()
        label = self.query_one("#disc-target", Label)
        if not src:
            label.update("[dim]Choose a source to scan[/dim]")
            return
        loc = source_location(src, self.query_one("#disc-path", Input).value)
        label.update(f"Will scan: [bold]{loc.replace('[', chr(92) + '[')}[/bold]")

    def _on_discovery_source_changed(self, src: str) -> None:
        path_input = self.query_one("#disc-path", Input)
        if src == LOCAL_SOURCE:
            path_input.placeholder = "Folder on this computer, e.g. /mnt/usb/backups (blank = home folder)"
            if not path_input.value.startswith(("/", "~")):
                path_input.value = str(HOME)
        else:
            path_input.placeholder = f"Folder inside {src} (blank = whole remote), or use Browse…"
            if path_input.value.startswith(("/", "~")) or is_rclone_remote(path_input.value):
                path_input.value = ""
        self._update_discovery_target()

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "disc-path":
            self._update_discovery_target()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "cfgbak-folder":
            self._cfgbak_list_archives()

    def _discovery_browse(self) -> None:
        src = self._discovery_source()
        if not src:
            self.set_status("Pick a source (local disk or a remote) first, then Browse.")
            return
        path_input = self.query_one("#disc-path", Input)
        start = path_input.value.strip()
        if src != LOCAL_SOURCE and is_rclone_remote(start):
            start = start.split(":", 1)[1] if start.startswith(src) else ""
        label = "Local disk" if src == LOCAL_SOURCE else src

        def handle(chosen: str | None) -> None:
            if chosen is None:
                return
            path_input.value = chosen
            self._update_discovery_target()
            self.set_status(f"Folder set to {source_location(src, chosen)} — click Scan.")

        self.push_screen(FolderBrowserModal(src, label, start), handle)

    def _find_backups_on_selected_remote(self) -> None:
        """Open the scan page with this remote chosen as the source — but don't scan yet.

        Scanning a whole remote can take a long time, so the user picks a folder first
        (type it, or use Browse…) and then presses Scan.
        """
        r = self._table_row("remotes-table", self.remotes_list)
        if not r:
            self.set_status("Select a remote row first.")
            return
        self._switch_to_view("view-discover")
        self._refresh_discovery_remotes()  # make sure this remote is in the Source list
        with self.prevent(Select.Changed):
            self.query_one("#disc-remote", Select).value = r["name"]
        self.query_one("#disc-path", Input).value = ""
        self._on_discovery_source_changed(r["name"])
        # Runs after the view switch's own focus change, so the Browse button ends up focused.
        self.call_after_refresh(lambda: self.query_one("#btn-disc-browse", Button).focus())
        self.set_status(
            f"Source set to {r['name']} — choose a folder (type it or press 📂 Browse…), then press 🔎 Scan."
        )

    def _discovery_scan_clicked(self) -> None:
        src = self._discovery_source()
        path = self.query_one("#disc-path", Input).value.strip()
        if src:
            loc = source_location(src, path)
        elif path:
            loc = path if is_rclone_remote(path) else os.path.expanduser(path)
        else:
            loc = ""
        if not loc:
            self.set_status("Pick a source (local disk or a remote) to scan.")
            return
        try:
            depth = max(1, min(12, int(self.query_one("#disc-depth", Input).value or "5")))
        except ValueError:
            depth = 5
        self._start_discovery([loc], depth)

    def _start_discovery(self, locations: list[str], depth: int = 5) -> None:
        if self.current_view != "view-discover":
            self._switch_to_view("view-discover")
        if not self.require_deps("view-discover"):
            return
        if self._disc_cancel is not None:
            self._disc_cancel.set()  # stop a scan that's still running before starting another
        t = self.query_one("#disc-table", DataTable)
        t.clear()
        t.add_row("…", ", ".join(locations), f"Scanning (depth {depth})…", "")
        self.discovery_results = []
        self._disc_cancel = threading.Event()
        self._disc_progress = {
            "started": time.monotonic(), "index": 0, "total": len(locations), "depth": depth,
            "phase": "Starting rclone…", "seen": 0, "last": "",
            "deadline": time.monotonic() + DISCOVERY_TIMEOUT_SECONDS,
        }
        self.query_one("#disc-progress-row").remove_class("hidden")
        self.query_one("#disc-progress-label").remove_class("hidden")
        self.query_one("#btn-disc-scan", Button).disabled = True
        if self._disc_timer is None:
            self._disc_timer = self.set_interval(0.5, self._render_discovery_progress)
        else:
            self._disc_timer.resume()
        self._render_discovery_progress()
        self.discover_worker(locations, depth, self._disc_progress, self._disc_cancel)

    def _render_discovery_progress(self) -> None:
        p = self._disc_progress
        if not p:
            return
        now = time.monotonic()
        elapsed = _format_elapsed(now - p["started"])
        remaining = _format_elapsed(max(0.0, p["deadline"] - now))
        where = f"location {p['index']}/{p['total']} · " if p["total"] > 1 else ""
        last = p.get("last", "")
        if len(last) > 70:
            last = "…" + last[-69:]
        cancelling = self._disc_cancel is not None and self._disc_cancel.is_set()
        lines = [
            f"[bold]{'Cancelling…' if cancelling else p['phase']}[/bold]",
            f"{where}elapsed [cyan]{elapsed}[/cyan] · gives up in {remaining} · depth {p['depth']} · "
            f"[green]{p.get('seen', 0)}[/green] backup-marker file(s) seen so far",
        ]
        if last:
            lines.append(f"[dim]last seen: {last.replace('[', chr(92) + '[')}[/dim]")
        self.query_one("#disc-progress-label", Label).update("\n".join(lines))
        self.set_status(f"🔎 Scanning… {elapsed} elapsed, {p.get('seen', 0)} marker file(s) seen")

    def _discovery_cancel(self) -> None:
        if self._disc_cancel is not None and not self._disc_cancel.is_set():
            self._disc_cancel.set()
            self._render_discovery_progress()
        else:
            self.set_status("No scan is running.")

    @work(thread=True, exclusive=True, group="discover")
    def discover_worker(self, locations: list[str], depth: int, progress: dict, cancel: threading.Event) -> None:
        results: list[dict] = []
        errors: list[str] = []
        for i, loc in enumerate(locations, start=1):
            if cancel.is_set():
                break
            progress["index"] = i
            found, err = discover_backups(loc, self.state, depth, progress=progress, cancel=cancel)
            results.extend(found)
            if err:
                errors.append(f"{loc}: {err}")
        self.call_from_thread(self._show_discovery_results, results, errors, cancel)

    def _show_discovery_results(self, results: list[dict], errors: list[str],
                                cancel: threading.Event | None = None) -> None:
        if cancel is not None and cancel is not self._disc_cancel:
            return  # results from a scan that was superseded by a newer one
        elapsed = _format_elapsed(time.monotonic() - self._disc_progress.get("started", time.monotonic()))
        self._disc_progress = {}
        self._disc_cancel = None
        if self._disc_timer is not None:
            self._disc_timer.pause()
        self.query_one("#disc-progress-row").add_class("hidden")
        self.query_one("#disc-progress-label").add_class("hidden")
        self.query_one("#btn-disc-scan", Button).disabled = False
        if cancel is not None and cancel.is_set():
            errors = [e for e in errors if not e.endswith("cancelled")]
            self.set_status(f"✖ Scan cancelled after {elapsed} — showing anything found so far.")
        self.discovery_results = results
        t = self.query_one("#disc-table", DataTable)
        t.clear()
        for r in results:
            t.add_row(r["tool"], r["location"], r["detail"], "✅ Yes" if r.get("import") else "—")
        if not results:
            was_cancelled = cancel is not None and cancel.is_set()
            t.add_row("-", "Scan cancelled — nothing found yet" if was_cancelled else "No existing backups found",
                      "; ".join(errors) or ("" if was_cancelled else "Try a deeper scan or a sub-path"), "")
        if cancel is not None and cancel.is_set():
            return
        msg = f"🔎 Found {len(results)} backup location(s) in {elapsed}."
        if errors:
            msg += f" Errors: {'; '.join(errors)[:120]}"
        self.set_status(msg + (" Select one and click 'Import Selected'." if results else ""))

    def _discovery_import_selected(self) -> None:
        r = self._table_row("disc-table", self.discovery_results)
        if not r:
            return
        if not r.get("import"):
            self.set_status(f"Can't import this one: {r['detail']}")
            return
        tool = r["tool"]
        prefill = dict(r["import"])
        if tool == "restic":
            def handle_restic(res: dict | None) -> None:
                if res:
                    self._save_restic_entry(res)

            def new_job() -> None:
                self._switch_to_view("view-restic")
                self.push_screen(ResticJobModal(prefill=prefill), handle_restic)

            jobs = self.state.get("restic_jobs", [])
            if not jobs:
                new_job()
                return

            def chosen(v: dict | None) -> None:
                if not v:
                    return
                if v["target"] == "__new__":
                    new_job()
                    return
                job = next((j for j in jobs if j["name"] == v["target"]), None)
                if job:
                    self._switch_to_view("view-restic")
                    self._restic_add_destination(job, {"repo": prefill["repo"], "import_existing": True})

            self.push_screen(FormModal("📥 Import Restic Repository", [
                {"kind": "note", "value": f"Found a Restic repository at [bold]{prefill['repo']}[/bold]."},
                {"kind": "select", "id": "target", "label": "Use it for:",
                 "options": [("A new backup job", "__new__")] + [
                     (f"An extra destination of job '{j['name']}' ({sources_display(j)})", j["name"]) for j in jobs],
                 "value": "__new__"},
            ], "Continue", "primary"), chosen)
        elif tool in BACKUP_ENGINES:
            jobs = self._engine_jobs(tool)
            label = BACKUP_ENGINES[tool]["label"]

            def new_engine_job() -> None:
                self._switch_to_view(BACKUP_ENGINES[tool]["view"])
                self._open_backup_job_modal(tool, prefill=prefill)

            if not jobs or not prefill.get("repo"):
                new_engine_job()
                return

            def chosen_engine(v: dict | None) -> None:
                if not v:
                    return
                if v["target"] == "__new__":
                    new_engine_job()
                    return
                job = next((j for j in jobs if j["name"] == v["target"]), None)
                if job:
                    self._switch_to_view(BACKUP_ENGINES[tool]["view"])
                    self._add_destination(tool, job, {"repo": prefill["repo"], "import_existing": True})

            self.push_screen(FormModal(f"📥 Import {label} Backup", [
                {"kind": "note", "value": f"Found a {label} backup at [bold]{prefill['repo']}[/bold]."},
                {"kind": "select", "id": "target", "label": "Use it for:",
                 "options": [("A new backup job", "__new__")] + [
                     (f"An extra destination of job '{j['name']}' ({sources_display(j)})", j["name"]) for j in jobs],
                 "value": "__new__"},
            ], "Continue", "primary"), chosen_engine)
        elif tool == "clonezilla":
            locs = self.state.setdefault("clonezilla_locations", [])
            if prefill["location"] not in locs:
                locs.append(prefill["location"])
                save_state(self.state)
            self._switch_to_view("view-clonezilla")
            self.set_status(f"✅ Added {prefill['location']} as a Clonezilla image location.")

    # --- Clonezilla ---
    def _clonezilla_locations(self) -> list[str]:
        locs = list(self.state.get("clonezilla_locations", []))
        if Path("/home/partimag").is_dir() and "/home/partimag" not in locs:
            locs.insert(0, "/home/partimag")
        return locs

    def refresh_clonezilla(self) -> None:
        self.cz_locations_view = self._clonezilla_locations()
        lt = self.query_one("#cz-locs-table", DataTable)
        lt.clear()
        for loc in self.cz_locations_view:
            lt.add_row(loc, "rclone remote" if is_rclone_remote(loc) else "local folder", "scanning…")
        self.query_one("#cz-images-table", DataTable).clear()
        if self.cz_locations_view:
            self.clonezilla_scan_worker(list(self.cz_locations_view))

    @work(thread=True, exclusive=True, group="clonezilla")
    def clonezilla_scan_worker(self, locs: list[str]) -> None:
        results = {loc: scan_clonezilla_location(loc) for loc in locs}
        self.call_from_thread(self._show_clonezilla, results)

    def _show_clonezilla(self, results: dict) -> None:
        lt = self.query_one("#cz-locs-table", DataTable)
        it = self.query_one("#cz-images-table", DataTable)
        lt.clear()
        it.clear()
        self.cz_images = []
        for loc in self.cz_locations_view:
            images, err = results.get(loc, ([], ""))
            lt.add_row(loc, "rclone remote" if is_rclone_remote(loc) else "local folder",
                       f"⚠️ {err}" if err else str(len(images)))
            for img in images:
                self.cz_images.append(img)
                it.add_row(img["name"], img["location"], img["detail"] or "-")

    def _cz_add_location(self) -> None:
        def handle(v: dict | None) -> None:
            if not v or not v.get("loc"):
                return
            loc = v["loc"] if is_rclone_remote(v["loc"]) else os.path.expanduser(v["loc"])
            locs = self.state.setdefault("clonezilla_locations", [])
            if loc not in locs:
                locs.append(loc)
                save_state(self.state)
            self.refresh_clonezilla()
            if is_rclone_remote(loc):
                self.update_dependency_indicator()

        self.push_screen(FormModal("➕ Add Clonezilla Image Location", [
            {"kind": "note", "value": "The folder that CONTAINS image folders (like Clonezilla's /home/partimag)."},
            {"kind": "input", "id": "loc", "label": "Local folder or rclone remote:path:",
             "placeholder": "/mnt/usb/partimag   or   nas:clonezilla"},
        ], "Add"), handle)

    def _cz_remove_location(self) -> None:
        loc = self._table_row("cz-locs-table", self.cz_locations_view)
        if not loc:
            return
        if loc not in self.state.get("clonezilla_locations", []):
            self.set_status("/home/partimag is Clonezilla's default folder and is always listed.")
            return
        self.state["clonezilla_locations"].remove(loc)
        save_state(self.state)
        self.refresh_clonezilla()
        self.set_status(f"Removed location {loc} (images were not touched).")

    def _cz_launch_selected(self) -> None:
        loc = self._table_row("cz-locs-table", self.cz_locations_view)
        if not loc:
            return
        if is_rclone_remote(loc) and not self.require_dep_ids(["rclone", "fuse"], "Clonezilla on a remote"):
            return
        self._confirm(
            "💽 Launch Clonezilla",
            f"Image location: [bold]{loc}[/bold] → mounted at /home/partimag for this session.\n\n"
            "• Saving: the disk/partitions you image must NOT be mounted. You can't image the running system "
            "disk from here — use Clonezilla Live for that.\n"
            "• Restoring OVERWRITES the target disk completely. Double-check the device name.\n"
            "• Choose 'device-image' and 'skip' (use existing /home/partimag) when Clonezilla asks.",
            "Launch Clonezilla", lambda: self._launch_clonezilla(loc), variant="warning",
        )

    def _launch_clonezilla(self, loc: str) -> None:
        ocs = "/home/partimag"
        q = shlex.quote
        lines = [f"sudo mkdir -p {ocs} || exit 1"]
        mounted = False
        if loc.rstrip("/") != ocs:
            mounted = True
            lines.append(f'if findmnt -rn {ocs} >/dev/null; then echo "{ocs} is already a mount point — unmount it first."; exit 1; fi')
            if is_rclone_remote(loc):
                lines.append(f"sudo rclone mount {q(loc)} {ocs} --config {q(rclone_config_path())} "
                             f"--vfs-cache-mode writes --daemon || {{ echo 'Could not mount {loc}'; exit 1; }}")
            else:
                lines.append(f"sudo mount --bind {q(loc)} {ocs} || {{ echo 'Could not bind-mount {loc}'; exit 1; }}")
        lines += ["sudo clonezilla", "RC=$?"]
        if mounted:
            lines.append(f"sudo umount {ocs} 2>/dev/null || sudo umount -l {ocs}")
        lines.append("exit $RC")
        with self.suspend():
            print(f"\n>>> Clonezilla with image location {loc}\n")
            res = subprocess.run(["bash", "-c", "\n".join(lines)])
            input("\nPress Enter to return to Backup Manager...")
        self.set_status("✅ Clonezilla session ended." if res.returncode == 0 else f"⚠️ Clonezilla exited with {res.returncode}.")
        self.refresh_clonezilla()

    # --- ZFS snapshots ---
    def refresh_zfs_snapshots(self) -> None:
        t = self.query_one("#zsnap-table", DataTable)
        t.clear()
        self.zfs_snapshots = scan_zfs_snapshots()
        for s in self.zfs_snapshots:
            t.add_row(s["name"], s["used"], s["refer"], s["creation"])
        if not self.zfs_snapshots:
            t.add_row("No ZFS snapshots found", "-", "-", "-")
        self._refresh_snapshot_schedules("zfs")

    def _zfs_dataset_names(self) -> list[str]:
        return [d["name"] for d in scan_zfs_pools_and_datasets()["datasets"]]

    def _zsnap_selected(self) -> dict | None:
        return self._table_row("zsnap-table", self.zfs_snapshots)

    def _zsnap_create(self) -> None:
        datasets = self._zfs_dataset_names()
        if not datasets:
            self.set_status("No ZFS datasets found.")
            return

        def handle(v: dict | None) -> None:
            if not v or not self._prime_sudo():
                return
            ok, msg = zfs_snapshot_create(v["dataset"], sanitize_slug(v["name"]) or "manual", bool(v.get("recursive")))
            self.refresh_zfs_snapshots()
            self.set_status(f"✅ {msg}" if ok else f"❌ {msg}")

        self.push_screen(FormModal("📸 Take ZFS Snapshot", [
            {"kind": "select", "id": "dataset", "label": "Dataset / Zvol:", "options": [(d, d) for d in datasets]},
            {"kind": "input", "id": "name", "label": "Snapshot name:",
             "value": f"manual-{datetime.now():%Y-%m-%d_%H%M%S}"},
            {"kind": "checkbox", "id": "recursive", "label": "Recursive (-r): include child datasets", "value": False},
        ], "Take Snapshot", "success"), handle)

    def _zsnap_destroy(self) -> None:
        s = self._zsnap_selected()
        if not s:
            return

        def go() -> None:
            if self._prime_sudo():
                ok, msg = zfs_snapshot_destroy(s["name"])
                self.refresh_zfs_snapshots()
                self.set_status(f"✅ {msg}" if ok else f"❌ {msg}")

        self._confirm("Destroy ZFS snapshot?", f"[bold]{s['name']}[/bold] will be permanently destroyed.",
                      "Destroy", go)

    def _zsnap_rollback(self) -> None:
        s = self._zsnap_selected()
        if not s:
            return
        same = [x for x in self.zfs_snapshots if x["dataset"] == s["dataset"]]
        newer = same[same.index(s) + 1:] if s in same else []
        body = (f"Roll [bold]{s['dataset']}[/bold] back to [bold]{s['name']}[/bold].\n\n"
                "[red]All changes made since that snapshot are lost.[/red]")
        if newer:
            body += f"\n[red]{len(newer)} newer snapshot(s) will also be destroyed:[/red] " + \
                    ", ".join(x["name"].split("@", 1)[1] for x in newer[:8]) + (" …" if len(newer) > 8 else "")

        def go() -> None:
            if self._prime_sudo():
                ok, msg = zfs_snapshot_rollback(s["name"])
                self.refresh_zfs_snapshots()
                self.set_status(f"✅ {msg}" if ok else f"❌ {msg}")

        self._confirm("⏪ Roll back ZFS dataset?", body, "Roll Back", go)

    def _zsnap_clone(self) -> None:
        s = self._zsnap_selected()
        if not s:
            return

        def handle(v: dict | None) -> None:
            if v and v.get("target") and self._prime_sudo():
                ok, msg = zfs_snapshot_clone(s["name"], v["target"])
                self.refresh_zfs_snapshots()
                self.set_status(f"✅ {msg}" if ok else f"❌ {msg}")

        self.push_screen(FormModal(f"🧬 Clone {s['name']}", [
            {"kind": "note", "value": "Creates a new writable dataset from the snapshot (the snapshot can't be "
                                      "destroyed while the clone exists)."},
            {"kind": "input", "id": "target", "label": "New dataset name:",
             "value": f"{s['dataset']}-restore-{datetime.now():%Y%m%d}"},
        ], "Clone", "primary"), handle)

    # --- Btrfs snapshots ---
    def refresh_btrfs_snapshots(self) -> None:
        if not self.btrfs_mounts:
            data = scan_btrfs_filesystems_and_subvolumes()
            self.btrfs_filesystems = data["filesystems"]
            self.btrfs_subvolumes = data["subvolumes"]
            self.btrfs_mounts = data.get("mounts", [])
        t = self.query_one("#bsnap-table", DataTable)
        t.clear()
        self.btrfs_snapshots = scan_btrfs_snapshots(self.btrfs_mounts)
        for s in self.btrfs_snapshots:
            disk_path = s["path"] if s.get("error") else self._btrfs_subvol_path(s)
            s["disk_path"] = disk_path
            t.add_row(s["id"], s["otime"], disk_path, s["device"])
        if not self.btrfs_snapshots:
            t.add_row("-", "-", "No Btrfs snapshots found" if self.btrfs_mounts else "No Btrfs filesystems mounted", "-")
        self._refresh_snapshot_schedules("btrfs")

    def _btrfs_snapshot_sources(self) -> list[str]:
        paths = [m["mountpoint"] for m in self.btrfs_mounts]
        for sv in self.btrfs_subvolumes:
            if not sv.get("error"):
                paths.append(self._btrfs_subvol_path(sv))
        snap_paths = {s.get("disk_path") for s in self.btrfs_snapshots}
        return [p for p in dict.fromkeys(paths) if "/.snapshots/" not in p and p not in snap_paths]

    def _bsnap_selected(self) -> dict | None:
        s = self._table_row("bsnap-table", self.btrfs_snapshots)
        if s and s.get("error"):
            self.set_status("Click Refresh to authenticate with sudo first.")
            return None
        return s

    def _bsnap_create(self) -> None:
        if not self.btrfs_mounts:
            self.refresh_btrfs_snapshots()
        sources = self._btrfs_snapshot_sources()
        if not sources:
            self.set_status("No Btrfs subvolumes found (click Refresh to authenticate with sudo).")
            return

        def handle(v: dict | None) -> None:
            if not v or not self._prime_sudo():
                return
            dest = os.path.expanduser(v.get("dest") or str(Path(v["source"]) / ".snapshots"))
            ok, msg = btrfs_snapshot_create(v["source"], dest, sanitize_slug(v["name"]) or "manual",
                                            bool(v.get("readonly")))
            self.refresh_btrfs_snapshots()
            self.set_status(f"✅ {msg}" if ok else f"❌ {msg}")

        self.push_screen(FormModal("📸 Take Btrfs Snapshot", [
            {"kind": "select", "id": "source", "label": "Subvolume to snapshot:", "options": [(p, p) for p in sources]},
            {"kind": "input", "id": "dest", "label": "Snapshot folder (blank = <subvolume>/.snapshots):", "value": ""},
            {"kind": "input", "id": "name", "label": "Snapshot name:",
             "value": f"manual-{datetime.now():%Y-%m-%d_%H%M%S}"},
            {"kind": "checkbox", "id": "readonly",
             "label": "Read-only — required for 'Send', and protects the snapshot from changes", "value": True},
        ], "Take Snapshot", "success"), handle)

    def _bsnap_destroy(self) -> None:
        s = self._bsnap_selected()
        if not s:
            return

        def go() -> None:
            if self._prime_sudo():
                ok, msg = btrfs_subvol_delete(s["disk_path"])
                self.refresh_btrfs_snapshots()
                self.set_status(f"✅ {msg}" if ok else f"❌ {msg}")

        self._confirm("Delete Btrfs snapshot?", f"[bold]{s['disk_path']}[/bold] will be permanently deleted.",
                      "Delete", go)

    def _bsnap_copy(self) -> None:
        s = self._bsnap_selected()
        if not s:
            return
        src = Path(s["disk_path"])

        def handle(v: dict | None) -> None:
            if v and v.get("dest") and self._prime_sudo():
                ok, msg = btrfs_snapshot_copy(str(src), os.path.expanduser(v["dest"]))
                self.refresh_btrfs_snapshots()
                self.set_status(f"✅ {msg}" if ok else f"❌ {msg}")

        self.push_screen(FormModal(f"♻️ Restore {src.name} as a Writable Copy", [
            {"kind": "note", "value": "Btrfs has no in-place rollback. This makes a writable subvolume from the "
                                      "snapshot; then swap it in (e.g. rename folders or change the subvol= mount "
                                      "option) when you're ready."},
            {"kind": "input", "id": "dest", "label": "New subvolume path:",
             "value": str(src.parent.parent / f"{src.name}-restored")},
        ], "Create Copy", "primary"), handle)

    # --- Send snapshot to a file or rclone remote ---
    def _snap_send(self, fs: str) -> None:
        if fs == "zfs":
            s = self._zsnap_selected()
            if not s:
                return
            snap_id, short = s["name"], s["name"].replace("/", "_").replace("@", "_")
            src_cmd = f"zfs send -c {shlex.quote(snap_id)}"
            ext, restore_hint = "zfs.zst", "zstd -dc FILE | sudo zfs receive pool/new-dataset"
        else:
            s = self._bsnap_selected()
            if not s:
                return
            snap_id, short = s["disk_path"], Path(s["disk_path"]).name
            src_cmd = f"btrfs send {shlex.quote(snap_id)}"
            ext, restore_hint = "btrfs.zst", "zstd -dc FILE | sudo btrfs receive /path/to/dir"

        def handle(v: dict | None) -> None:
            if not v or not v.get("dest"):
                return
            dest = v["dest"]
            needs = ["zstd"] + (["rclone"] if is_rclone_remote(dest) else [])
            if not self.require_dep_ids(needs, "Send snapshot"):
                return
            if is_rclone_remote(dest):
                sink = f"rclone rcat {shlex.quote(dest)}"
            else:
                dest = os.path.expanduser(dest)
                Path(dest).parent.mkdir(parents=True, exist_ok=True)
                sink = f"cat > {shlex.quote(dest)}"
            cmd = f"sudo {src_cmd} | zstd -T0 -c | {sink}"
            with self.suspend():
                print(f"\n>>> {cmd}\n")
                res = subprocess.run(["bash", "-o", "pipefail", "-c", cmd])
                print("\n✅ Sent." if res.returncode == 0 else f"\n❌ Failed (exit {res.returncode}).")
                input("\nPress Enter to return to Backup Manager...")
            self.set_status(f"✅ Sent {snap_id} to {dest}" if res.returncode == 0 else "❌ Snapshot send failed.")

        self.push_screen(FormModal(f"📤 Send {snap_id}", [
            {"kind": "note", "value": f"Streams a full send of the snapshot, compressed with zstd.\n"
                                      f"[dim]Restore later with: {restore_hint}[/dim]"},
            {"kind": "input", "id": "dest", "label": "Destination file (local path or rclone remote:path/file):",
             "value": str(HOME / f"{short}.{ext}")},
        ], "Send", "primary"), handle)

    # --- Automatic snapshot schedules ---
    def _snapshot_jobs(self, fs: str) -> list[dict]:
        return [j for j in self.state.get("snapshot_jobs", []) if j.get("fs") == fs]

    def _refresh_snapshot_schedules(self, fs: str) -> None:
        t = self.query_one(f"#{'z' if fs == 'zfs' else 'b'}sched-table", DataTable)
        t.clear()
        for j in self._snapshot_jobs(fs):
            state = run_systemctl_system_status(f"{snapshot_unit_base(j)}.timer")
            third = ("yes" if j.get("recursive") else "no") if fs == "zfs" else j.get("dest_dir", "")
            t.add_row(j["name"], j["target"], third, j["schedule"], str(j.get("keep")),
                      f"● {state}" if state == "active" else f"○ {state}")

    def _sched_add(self, fs: str) -> None:
        if fs == "zfs":
            targets = self._zfs_dataset_names()
        else:
            if not self.btrfs_mounts:
                self.refresh_btrfs_snapshots()
            targets = self._btrfs_snapshot_sources()
        if not targets:
            self.set_status(f"No {fs} datasets/subvolumes found.")
            return
        fields: list[dict] = [
            {"kind": "note", "value": "Runs as a root systemd timer and keeps the newest N automatic snapshots "
                                      "(manual snapshots are never touched)."},
            {"kind": "input", "id": "name", "label": "Schedule name (slug):", "value": ""},
            {"kind": "select", "id": "target", "label": "Dataset:" if fs == "zfs" else "Subvolume:",
             "options": [(x, x) for x in targets]},
        ]
        if fs == "btrfs":
            fields.append({"kind": "input", "id": "dest", "label": "Snapshot folder (blank = <subvolume>/.snapshots):",
                           "value": ""})
        fields += [
            {"kind": "select", "id": "sched-preset", "label": "Schedule Preset:",
             "options": [o for o in SCHEDULE_PRESETS if o[1] != "manual"], "value": "hourly"},
            {"kind": "input", "id": "sched-custom", "label": "Systemd OnCalendar Expression:", "value": "hourly"},
            {"kind": "input", "id": "keep", "label": "Keep newest N automatic snapshots:", "value": "24"},
        ]
        if fs == "zfs":
            fields.append({"kind": "checkbox", "id": "recursive", "label": "Recursive (-r): include child datasets",
                           "value": False})
        existing = {j["name"] for j in self.state.get("snapshot_jobs", [])}

        def validate(v: dict) -> str | None:
            name = sanitize_slug(v.get("name", ""))
            if not name:
                return "Give the schedule a name."
            if name in existing:
                return f"A snapshot schedule named '{name}' already exists."
            if not v.get("sched-custom") or v["sched-custom"].lower() == "manual":
                return "Enter an OnCalendar schedule."
            try:
                if int(v.get("keep", "0")) < 1:
                    return "Keep must be at least 1."
            except ValueError:
                return "Keep must be a whole number."
            return None

        def handle(v: dict | None) -> None:
            if not v or not self._prime_sudo():
                return
            job = {
                "name": sanitize_slug(v["name"]), "fs": fs, "target": v["target"],
                "schedule": v["sched-custom"], "keep": int(v["keep"]), "recursive": bool(v.get("recursive")),
            }
            if fs == "btrfs":
                job["dest_dir"] = os.path.expanduser(v.get("dest") or str(Path(v["target"]) / ".snapshots"))
            ok, msg = generate_snapshot_job(job)
            if ok:
                self.state.setdefault("snapshot_jobs", []).append(job)
                save_state(self.state)
            self._refresh_snapshot_schedules(fs)
            self.set_status(f"✅ {msg}" if ok else f"❌ {msg}")

        self.push_screen(FormModal(f"⏱️ New Automatic {fs.upper() if fs == 'zfs' else 'Btrfs'} Snapshot Schedule",
                                   fields, "Create Schedule", "success", validate), handle)

    def _sched_selected(self, fs: str) -> dict | None:
        return self._table_row(f"{'z' if fs == 'zfs' else 'b'}sched-table", self._snapshot_jobs(fs))

    def _sched_run(self, fs: str) -> None:
        j = self._sched_selected(fs)
        if not j or not self._prime_sudo():
            return
        res = subprocess.run(["sudo", "-n", "systemctl", "start", f"{snapshot_unit_base(j)}.service"],
                             capture_output=True, text=True)
        (self.refresh_zfs_snapshots if fs == "zfs" else self.refresh_btrfs_snapshots)()
        self.set_status(f"✅ Ran snapshot schedule '{j['name']}'." if res.returncode == 0
                        else f"❌ {(res.stderr or res.stdout).strip()}")

    def _sched_remove(self, fs: str) -> None:
        j = self._sched_selected(fs)
        if not j:
            return

        def go() -> None:
            if not self._prime_sudo():
                return
            ok, msg = remove_snapshot_job(j)
            self.state["snapshot_jobs"] = [x for x in self.state.get("snapshot_jobs", []) if x is not j]
            save_state(self.state)
            self._refresh_snapshot_schedules(fs)
            self.set_status(f"✅ {msg}" if ok else f"⚠️ Removed from config, but cleanup reported: {msg}")

        self._confirm(f"Remove snapshot schedule '{j['name']}'?",
                      "The timer and script are removed. Snapshots already taken are kept.", "Remove", go)

    # --- Check the repository before saving a job (password safety) ---
    @work(thread=True, group="repo-probe")
    def _probe_worker(self, kind: str, repo: str, password: str | None, encrypt: bool, on_done) -> None:
        state, detail = probe_repository(kind, repo, password, encrypt)
        self.call_from_thread(on_done, state, detail)

    @staticmethod
    def _probe_password(raw: str, *files: str) -> str | None:
        """The password to test with: what was typed, else the first password file that exists."""
        if raw:
            return raw
        for f in files:
            pw = read_password_file(f) if f else None
            if pw is not None:
                return pw
        return None

    def _check_repo_then(self, kind: str, label: str, repo: str, password: str | None, encrypt: bool,
                         import_ticked: bool, save, reopen) -> None:
        """Probe `repo`, then call save(mark_import, force_new) or reopen(notice).

        Outcomes:
          exists, password works  -> save as an import (never initialised)
          exists, no password     -> reopen the form asking for the existing password
          exists, wrong password  -> reopen the form saying so
          nothing there           -> save as new (or ask, if "import" was ticked)
          couldn't check          -> ask whether to save anyway
        """
        self.set_status(f"🔍 Checking for an existing {label} repository at {repo}…")

        def done(state: str, detail: str) -> None:
            if state == "ok":
                save(True, False)
            elif state == "exists":
                what = f" ({detail})" if detail else ""
                reopen(f"A {label} repository already exists at {repo}{what}. Enter its password — it will be "
                       "imported and used as-is, never re-created.")
            elif state == "badpass":
                reopen(f"That password doesn't unlock the {label} repository at {repo}. Check it and try again.")
            elif state == "missing":
                if not import_ticked:
                    save(False, False)
                    return

                def answer(v: dict | None) -> None:
                    if v is None:
                        reopen(f"No {label} repository was found at {repo}. Check the location.")
                    else:
                        save(False, True)

                self.push_screen(FormModal(
                    "No repository found",
                    [{"kind": "note", "value": f"You marked this as an existing repository, but nothing was found at "
                                               f"[bold]{repo}[/bold].\n\nCreate a new {label} repository there instead?"}],
                    "Create New Repository", "warning",
                ), answer)
            elif state == "error":
                def answer_err(v: dict | None) -> None:
                    if v is None:
                        reopen(f"Couldn't check {repo}: {detail}")
                    else:
                        save(import_ticked, False)

                self.push_screen(FormModal(
                    "Couldn't check the repository",
                    [{"kind": "note", "value": f"Checking [bold]{repo}[/bold] failed:\n{detail}\n\n"
                                               "Save the job anyway? (Backups will fail until the location and "
                                               "password are right.)"}],
                    "Save Anyway", "warning",
                ), answer_err)
            else:  # skipped
                if detail:
                    self.notify(f"Repository not checked: {detail}", severity="warning", timeout=6)
                save(import_ticked, False)

        self._probe_worker(kind, repo, password, encrypt, done)

    def _save_restic_entry(self, res: dict) -> None:
        existing = next((j for j in self.state.get("restic_jobs", []) if j["name"] == res["name"]), None)
        password = self._probe_password(
            res.get("raw_pass", ""),
            res.get("custom_pass_file", ""),
            (existing or {}).get("password_file", ""),
            str(RESTIC_SECRETS_DIR / f"{res['name']}.pass"),
        )

        def save(mark_import: bool, force_new: bool) -> None:
            res["import_existing"] = False if force_new else (mark_import or bool(res.get("import_existing")))
            self._commit_restic_entry(res)

        def reopen(notice: str) -> None:
            job_like = {
                "name": res["name"], "source": res["source"], "sources": res.get("sources") or [res["source"]],
                "repo": res["repo"], "schedule": res["schedule"],
                "keep_daily": res["keep_daily"], "keep_weekly": res["keep_weekly"],
                "keep_monthly": res["keep_monthly"], "excludes": res["excludes"],
                "password_file": res.get("custom_pass_file", ""), "import_existing": True,
            }

            def handle(again: dict | None) -> None:
                if again:
                    self._save_restic_entry(again)

            self.push_screen(ResticJobModal(existing=existing, prefill=job_like, notice=notice), handle)
            self.set_status("⚠️ " + notice)

        self._check_repo_then("restic", "Restic", res["repo"], password, False,
                              bool(res.get("import_existing")), save, reopen)

    def _save_backup_entry(self, engine: str, v: dict, existing: dict | None) -> None:
        eng = BACKUP_ENGINES[engine]
        name = sanitize_slug(v.get("name") or (existing or {}).get("name", ""))
        repo = v["repo"].strip()
        if engine == "kopia" and is_rclone_remote(repo):
            repo = f"rclone:{repo}"
        if not is_rclone_remote(repo) and not repo.startswith(("rclone:", "ssh://")):
            repo = os.path.expanduser(repo)
        encrypt = bool(v.get("encrypt"))
        needs_pass = eng["password"] or (engine == "tar" and encrypt)

        def save(mark_import: bool, force_new: bool) -> None:
            v["import"] = False if force_new else (mark_import or bool(v.get("import")))
            self._commit_backup_entry(engine, v, existing)

        if not needs_pass:
            save(False, False)
            return

        password = self._probe_password(
            v.get("rawpass", ""),
            v.get("passfile", ""),
            (existing or {}).get("password_file", ""),
            str(RESTIC_SECRETS_DIR / f"{engine}-{name}.pass"),
        )

        def reopen(notice: str) -> None:
            job_like = {
                "name": name, "sources": list(v.get("source") or []),
                "source": (list(v.get("source") or []) or [""])[0], "repo": v.get("repo", ""),
                "schedule": v.get("sched-custom") or "manual", "excludes": v.get("excludes", ""),
                "password_file": v.get("passfile", ""), "import_existing": True,
                "compression": v.get("compression", "zstd"), "encrypt": encrypt,
            }
            for k in ("keep_daily", "keep_weekly", "keep_monthly", "keep_last"):
                if k in v:
                    job_like[k] = v[k]
            self._open_backup_job_modal(engine, existing=existing, prefill=job_like, notice=notice)
            self.set_status("⚠️ " + notice)

        self._check_repo_then(engine, eng["label"], repo, password, encrypt,
                              bool(v.get("import")), save, reopen)

    # =========================================================================================
    # --- SSH: KEYS & REMOTE HOSTS PAGE ---
    # =========================================================================================
    def _compose_ssh_pane(self) -> ComposeResult:
        with Vertical(id="view-ssh", classes="view-pane"):
            yield Label(
                "Set up passwordless SSH logins (used by rclone SFTP remotes, Borg over ssh:// and restic sftp:). "
                "After a key is set up on a host you'll be offered an rclone remote for it. To lock a host's SSH "
                "server down, select it below and press 🛡️ Harden SSH on Selected Host.",
                classes="hint",
            )
            with Horizontal(classes="toolbar"):
                yield Button("🔍 Scan Network for SSH Hosts…", variant="primary", id="btn-ssh-netscan")
                yield Button("🔑 Set Up Key on a Host…", variant="success", id="btn-ssh-setup")
                yield Button("+ Generate New Key", variant="primary", id="btn-ssh-genkey")
                yield Button("📋 Copy Public Key", id="btn-ssh-copykey")
                yield Button("Refresh", id="btn-ssh-refresh")
            yield Label("Local SSH Keys (~/.ssh):", classes="section-header")
            yield DataTable(id="ssh-keys-table")
            yield Label("SSH Hosts & rclone SFTP Remotes:", classes="section-header")
            with Horizontal(classes="toolbar"):
                yield Button("🛡️ Harden SSH on Selected Host…", variant="warning", id="btn-ssh-harden")
                yield Button("🔓 Undo Hardening", id="btn-ssh-unharden")
                yield Label("[dim]Keys-only login, allowed/blocked users & IPs — with automatic rollback.[/dim]",
                            classes="inline-chk")
            with Horizontal(classes="toolbar"):
                yield Button("🖥️ Open SSH Session", variant="success", id="btn-ssh-open")
                yield Button("🧪 Test Connection", variant="primary", id="btn-ssh-test")
                yield Button("☁️ Create rclone Remote for Host…", variant="success", id="btn-ssh-mkremote")
                yield Button("🔑 Re-run Key Setup for Host", id="btn-ssh-resetup")
                yield Button("- Forget Host", variant="error", id="btn-ssh-forget-del")
            yield DataTable(id="ssh-hosts-table")

    def _compose_ssh_connect_pane(self) -> ComposeResult:
        with Vertical(id="view-ssh-connect", classes="view-pane"):
            yield Label("Open an interactive SSH session with any host you've set up here, any rclone SFTP remote, "
                        "or any host named in ~/.ssh/config. The app steps aside while you're connected; type "
                        "'exit' (or press Ctrl+D) to come back.", classes="hint")
            with Horizontal(classes="toolbar"):
                yield Button("🖥️ Connect to Selected Host", variant="success", id="btn-sshc-connect")
                yield Button("Connect to Another Host…", variant="primary", id="btn-sshc-other")
                yield Button("📋 Copy ssh Command", id="btn-sshc-copy")
                yield Button("Refresh", id="btn-sshc-refresh")
            with Horizontal(classes="toolbar"):
                yield Label("Run a command instead of a shell (optional):", classes="inline-chk")
                yield Input(placeholder="e.g. htop, or sudo apt update && sudo apt upgrade", id="sshc-cmd")
            yield DataTable(id="sshc-table")

    def refresh_ssh_connect(self) -> None:
        if not getattr(self, "ssh_hosts_view", None):
            self.refresh_ssh_page()  # builds the hosts list (backupmanager hosts + rclone SFTP remotes)
        seen = set()
        rows: list[dict] = []
        for h in self.ssh_hosts_view:
            key = (h.get("user", ""), h["host"], str(h.get("port") or 22))
            seen.add(key)
            rows.append({**h, "from": "rclone remote " + h["remote"] if h.get("remote") else "backupmanager"})
        for h in ssh_config_hosts():
            key = (h.get("user", ""), h["host"], str(h.get("port") or 22))
            if key in seen:
                continue
            rows.append({**h, "from": "~/.ssh/config"})
        self.sshc_hosts = rows
        t = self.query_one("#sshc-table", DataTable)
        t.clear()
        for h in rows:
            name = h.get("alias") or h["host"]
            t.add_row(name, h.get("host") or "-", h.get("user") or "(default)", str(h.get("port") or 22),
                      h.get("key_file") or "(default)", h["from"])
        if not rows:
            t.add_row("No hosts yet", "-", "-", "-", "-", "Add some on 'SSH: Keys, Hosts & Network Scan'")

    def _ssh_open_session(self, h: dict, command: str = "") -> None:
        args = ssh_session_command(h, command)
        who = h.get("alias") or (f"{h['user']}@{h['host']}" if h.get("user") else h["host"])
        with self.suspend():
            print("\033[2J\033[H", end="")
            print(f">>> {' '.join(shlex.quote(a) for a in args)}")
            print(">>> Type 'exit' or press Ctrl+D to return to backupmanager.\n")
            try:
                res = subprocess.run(args)
                rc = res.returncode
            except FileNotFoundError:
                rc = 127
                print("ssh is not installed.")
            except KeyboardInterrupt:
                rc = 130
            if rc not in (0, 130):
                try:
                    input(f"\nssh exited with code {rc}. Press Enter to return to backupmanager… ")
                except EOFError:
                    pass
        self.set_status(f"Closed SSH session with {who}" + (f" (exit code {rc})" if rc not in (0, 130) else "") + ".")

    def _sshc_selected(self) -> dict | None:
        return self._table_row("sshc-table", getattr(self, "sshc_hosts", []))

    def _handle_sshc_button(self, bid: str) -> bool:
        if not bid.startswith("btn-sshc-") and bid != "btn-ssh-open":
            return False
        cmd = self.query_one("#sshc-cmd", Input).value.strip()
        if bid == "btn-ssh-open":
            h = self._ssh_selected_host()
            if h:
                self._ssh_open_session(h)
        elif bid == "btn-sshc-connect":
            h = self._sshc_selected()
            if h:
                self._ssh_open_session(h, cmd)
        elif bid == "btn-sshc-copy":
            h = self._sshc_selected()
            if h:
                self._copy_text_with_feedback(" ".join(shlex.quote(a) for a in ssh_session_command(h, cmd)),
                                              "ssh command")
        elif bid == "btn-sshc-refresh":
            self.refresh_ssh_page()
            self.refresh_ssh_connect()
            self.set_status("Host list refreshed.")
        elif bid == "btn-sshc-other":
            def go(v: dict | None) -> None:
                if not v:
                    return
                target = v["target"].strip()
                user, _, rest = target.rpartition("@")
                host, _, port = rest.partition(":")
                if not port.isdigit():
                    host, port = rest, v.get("port") or "22"
                self._ssh_open_session({"user": user, "host": host, "port": port, "key_file": v.get("key", "")},
                                       cmd)

            self.push_screen(FormModal("🖥️ Connect to Another Host", [
                {"kind": "input", "id": "target", "label": "Host (user@host, host, or user@host:port):",
                 "value": "", "placeholder": f"{os.environ.get('USER', 'user')}@192.168.1.50"},
                {"kind": "input", "id": "port", "label": "Port (if not given above):", "value": "22"},
                {"kind": "input", "id": "key", "label": "Key file (optional):", "value": "",
                 "placeholder": "blank = ssh's defaults / ~/.ssh/config"},
            ], "Connect", "success",
                lambda v: None if v["target"].strip() else "Type a host to connect to."), go)
        return True

    def _setup_ssh_tables(self) -> None:
        self.ssh_keys: list[dict] = []
        self.ssh_hosts_view: list[dict] = []
        for tid, cols in (
            ("ssh-keys-table", ("Key", "Type", "Comment", "Public Key File")),
            ("ssh-hosts-table", ("Host", "User", "Port", "Key File", "rclone Remote", "Last Verified", "Hardening")),
            ("sshc-table", ("Name", "Host", "User", "Port", "Key File", "From")),
        ):
            t = self.query_one(f"#{tid}", DataTable)
            t.add_columns(*cols)
            t.cursor_type = "row"

    def refresh_ssh_page(self) -> None:
        self.ssh_keys = list_local_ssh_pubkeys()
        kt = self.query_one("#ssh-keys-table", DataTable)
        kt.clear()
        for k in self.ssh_keys:
            kt.add_row(k["name"], k["key_type"], k["comment"] or "-", k["pub_path"])
        if not self.ssh_keys:
            kt.add_row("No SSH keys yet", "-", "Use 'Set Up Key on a Host' or 'Generate New Key'", "-")

        # Hosts set up here, plus any SFTP remotes already in rclone's config.
        rows: dict[tuple, dict] = {}
        for h in self.state.get("ssh_hosts", []):
            rows[(h["user"], h["host"], str(h["port"]))] = dict(h)
        for name, cfg in rclone_remote_info().items():
            if cfg.get("type") != "sftp" or not cfg.get("host"):
                continue
            key = (cfg.get("user") or os.environ.get("USER", ""), cfg["host"], str(cfg.get("port") or "22"))
            row = rows.setdefault(key, {"user": key[0], "host": key[1], "port": key[2],
                                        "key_file": cfg.get("key_file", ""), "verified": ""})
            row["remote"] = ", ".join(filter(None, [row.get("remote", ""), f"{name}:"]))
        self.ssh_hosts_view = list(rows.values())
        ht = self.query_one("#ssh-hosts-table", DataTable)
        ht.clear()
        for h in self.ssh_hosts_view:
            ht.add_row(h["host"], h["user"], str(h["port"]), h.get("key_file") or "-",
                       h.get("remote") or "—", h.get("verified") or "-", self._hardening_summary(h.get("hardening")))
        if not self.ssh_hosts_view:
            ht.add_row("No hosts yet", "-", "-", "-", "-", "-", "-")

    @staticmethod
    def _hardening_summary(hd: dict | None) -> str:
        if not hd:
            return "—"
        hd = _migrate_hardening_opts(hd)
        parts = []
        if hd.get("password") == "no":
            parts.append("keys only")
        elif hd.get("password") == "except":
            parts.append(f"passwords only from {len(hd.get('pw_nets', []))} net(s)")
        if hd.get("root") in ("prohibit-password", "no"):
            parts.append("root " + ("key-only" if hd["root"] == "prohibit-password" else "off"))
        mode_label = {"private": "private IPs blocked", "public": "public IPs blocked", "all": "all IPs blocked"}
        if hd.get("ip_mode", "none") in mode_label:
            parts.append(mode_label[hd["ip_mode"]] + (f" except {len(hd.get('allow_nets', []))}"
                                                     if hd.get("allow_nets") else ""))
        for key, label in (("allow_users", "user(s) allowed"), ("deny_users", "user(s) blocked"),
                           ("deny_nets", "IP(s) blocked")):
            if hd.get(key):
                parts.append(f"{len(hd[key])} {label}")
        return "🛡️ " + (", ".join(parts) or "limits only")

    def _ssh_selected_host(self) -> dict | None:
        if not self.ssh_hosts_view:
            self.set_status("No hosts yet — use 'Set Up Key on a Host…' first.")
            return None
        return self._table_row("ssh-hosts-table", self.ssh_hosts_view)

    def _record_ssh_host(self, user: str, host: str, port: str, key_file: str) -> None:
        hosts = self.state.setdefault("ssh_hosts", [])
        hosts[:] = [h for h in hosts if (h["user"], h["host"], str(h["port"])) != (user, host, str(port))]
        hosts.append({"user": user, "host": host, "port": str(port), "key_file": key_file,
                      "verified": datetime.now().strftime("%Y-%m-%d %H:%M")})
        save_state(self.state)

    def _handle_ssh_button(self, bid: str) -> bool:
        if bid == "btn-ssh-netscan":
            def picked(v: dict | None) -> None:
                if v:
                    self._open_ssh_setup(v["target"], v["port"])

            self.push_screen(NetworkScanModal(), picked)
        elif bid == "btn-ssh-setup":
            self._open_ssh_setup()
        elif bid == "btn-ssh-genkey":
            self._ssh_generate_key()
        elif bid == "btn-ssh-copykey":
            k = self._table_row("ssh-keys-table", self.ssh_keys) if self.ssh_keys else None
            if k:
                self._copy_text_with_feedback(Path(k["pub_path"]).read_text(errors="replace").strip(),
                                              f"public key {k['name']}.pub")
        elif bid == "btn-ssh-refresh":
            self.refresh_ssh_page()
            self.set_status("Refreshed SSH keys & hosts.")
        elif bid == "btn-ssh-test":
            h = self._ssh_selected_host()
            if h:
                self.ssh_test_worker(h)
        elif bid == "btn-ssh-mkremote":
            h = self._ssh_selected_host()
            if h:
                self._offer_rclone_remote(h["user"], h["host"], str(h["port"]), h.get("key_file", ""), asked=True)
        elif bid == "btn-ssh-resetup":
            h = self._ssh_selected_host()
            if h:
                self._open_ssh_setup(f"{h['user']}@{h['host']}", str(h["port"]))
        elif bid == "btn-ssh-harden":
            self._ssh_harden_selected()
        elif bid == "btn-ssh-unharden":
            self._ssh_unharden_selected()
        elif bid == "btn-ssh-forget-del":
            h = self._ssh_selected_host()
            if h:
                self.state["ssh_hosts"] = [
                    x for x in self.state.get("ssh_hosts", [])
                    if (x["user"], x["host"], str(x["port"])) != (h["user"], h["host"], str(h["port"]))
                ]
                save_state(self.state)
                self.refresh_ssh_page()
                self.set_status(f"Forgot {h['user']}@{h['host']} (keys on the server and rclone remotes were not touched).")
        else:
            return False
        return True

    def _open_ssh_setup(self, target: str = "", port: str = "22") -> None:
        def handle_ssh_wizard(cfg: dict | None) -> None:
            if cfg:
                self._run_ssh_key_wizard(cfg)

        self.push_screen(SshKeyWizardModal(list_local_ssh_pubkeys(), target=target, port=port), handle_ssh_wizard)

    def _ssh_generate_key(self) -> None:
        def handle(v: dict | None) -> None:
            if not v:
                return
            name = sanitize_slug(v["name"]) or "id_ed25519"
            priv = SSH_DIR / name
            if priv.exists():
                self.set_status(f"❌ {priv} already exists — choose another name.")
                return
            SSH_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
            cmd = ["ssh-keygen", "-t", v["type"], "-f", str(priv), "-C", v["comment"] or f"backupmanager@{os.uname().nodename}"]
            if v["type"] == "rsa":
                cmd[3:3] = ["-b", "4096"]
            with self.suspend():
                print(f"\n>>> {' '.join(cmd)}\n")
                print("Tip: leave the passphrase empty if rclone or scheduled backups must use this key unattended.\n")
                res = subprocess.run(cmd)
                input("\nPress Enter to return to Backup Manager...")
            self.refresh_ssh_page()
            self.set_status(f"✅ Created {priv}" if res.returncode == 0 else "❌ ssh-keygen did not complete.")

        self.push_screen(FormModal("+ Generate New SSH Key", [
            {"kind": "input", "id": "name", "label": "Key file name (inside ~/.ssh):", "value": "id_ed25519"},
            {"kind": "select", "id": "type", "label": "Key type:",
             "options": [("Ed25519 (recommended)", "ed25519"), ("RSA 4096 (for old servers)", "rsa")], "value": "ed25519"},
            {"kind": "input", "id": "comment", "label": "Comment (shown on the server):",
             "value": f"backupmanager@{os.uname().nodename}"},
        ], "Generate", "success"), handle)

    @work(thread=True, group="ssh-test")
    def ssh_test_worker(self, h: dict) -> None:
        target = f"{h['user']}@{h['host']}"
        self.call_from_thread(self.set_status, f"🧪 Testing SSH to {target}…")
        cmd = ["ssh", "-p", str(h["port"]), "-o", "BatchMode=yes", "-o", "ConnectTimeout=8"]
        if h.get("key_file"):
            cmd += ["-i", os.path.expanduser(h["key_file"])]
        try:
            res = subprocess.run([*cmd, target, "echo SSH_KEY_AUTH_OK"], capture_output=True, text=True, timeout=20)
            ok = res.returncode == 0 and "SSH_KEY_AUTH_OK" in res.stdout
            detail = (res.stderr or res.stdout).strip().splitlines()[-1:] if not ok else []
        except subprocess.TimeoutExpired:
            ok, detail = False, ["timed out"]
        msg = (f"✅ Passwordless SSH to {target} works." if ok
               else f"❌ SSH to {target} failed: {detail[0] if detail else 'unknown error'}")
        self.call_from_thread(self.set_status, msg)

    def _offer_rclone_remote(self, user: str, host: str, port: str, key_file: str, asked: bool = False) -> None:
        """Ask whether to make an rclone remote for a host that now accepts the SSH key."""
        existing_names = {r["name"].rstrip(":") for r in get_rclone_remotes_detailed()}
        default_name = default_remote_name(host, existing_names)

        def validate(v: dict) -> str | None:
            if v.get("action") == "auto":
                name = v.get("name", "").strip().rstrip(":")
                if not re.fullmatch(r"[A-Za-z0-9_.-]+( [A-Za-z0-9_.-]+)*", name or ""):
                    return "Remote names may use letters, digits, '-', '_', '.' and single spaces."
                if name in existing_names:
                    return f"An rclone remote named '{name}' already exists."
            return None

        def handle(v: dict | None) -> None:
            if v is None:
                self.set_status(f"No rclone remote created for {host}. You can do it later from SSH → Keys, Hosts & Network Scan.")
                return
            if not self.require_dep_ids(["rclone"], "rclone remote"):
                return
            if v["action"] == "wizard":
                with self.suspend():
                    print("\nIn the wizard choose: n (New remote) → sftp, then use:")
                    print(f"  host = {host}\n  user = {user}\n  port = {port}\n  key_file = {key_file}\n")
                    subprocess.run(["rclone", "config"])
                self.refresh_all()
                self.refresh_ssh_page()
                self.set_status("Returned from rclone config.")
                return
            name = v["name"].strip().rstrip(":")
            ok, msg = rclone_create_sftp_remote(name, host, user, port, key_file)
            self.refresh_all()
            self.refresh_ssh_page()
            if ok:
                self.set_status(f"✅ Created rclone remote '{name}:' → {user}@{host}:{port}. "
                                "Use 🔎 Find Backups on the Remotes page to look for existing backups on it.")
            else:
                self.set_status(f"❌ {msg}")

        intro = (f"Passwordless SSH to [bold]{user}@{host}[/bold] is set up." if not asked
                 else f"Host: [bold]{user}@{host}:{port}[/bold]")
        self.push_screen(FormModal("☁️ Configure an rclone remote for this host?", [
            {"kind": "note", "value": intro + "\nWould you like an rclone SFTP remote for it, so it can be used for "
                                              "mounts, syncs and backups? (Cancel = not now.)"},
            {"kind": "select", "id": "action", "label": "How:",
             "options": [("Create the SFTP remote automatically (recommended)", "auto"),
                         ("Open the interactive 'rclone config' wizard", "wizard")], "value": "auto"},
            {"kind": "input", "id": "name", "label": "Remote name (for automatic creation):", "value": default_name},
            {"kind": "note", "value": f"[dim]Uses host={host}, user={user}, port={port}, "
                                      f"key_file={key_file or '(ssh default)'}[/dim]"},
        ], "Continue", "success", validate), handle)

    def _offer_rclone_remotes_batch(self, hosts: list[dict], key_file: str) -> None:
        """One dialog to create rclone SFTP remotes for several freshly set-up hosts."""
        taken = {r["name"].rstrip(":") for r in get_rclone_remotes_detailed()}
        existing = set(taken)
        fields: list[dict] = [{"kind": "note", "value":
            f"Passwordless SSH works on [bold]{len(hosts)}[/bold] host(s). Create an rclone SFTP remote for each "
            "one you tick (Cancel = not now; you can do it later from the hosts table)."}]
        for i, h in enumerate(hosts):
            name = default_remote_name(h["host"], taken)
            taken.add(name)
            fields.append({"kind": "checkbox", "id": f"mk{i}", "label": f"{format_ssh_target(h)}", "value": True})
            fields.append({"kind": "input", "id": f"name{i}", "label": "      remote name:", "value": name})
        fields.append({"kind": "note", "value": f"[dim]All remotes use key_file={key_file}[/dim]"})

        def validate(v: dict) -> str | None:
            chosen = [v[f"name{i}"].strip().rstrip(":") for i in range(len(hosts)) if v.get(f"mk{i}")]
            for name in chosen:
                if not re.fullmatch(r"[A-Za-z0-9_.-]+( [A-Za-z0-9_.-]+)*", name or ""):
                    return f"'{name}' isn't a valid remote name (letters, digits, - _ . and single spaces)."
                if name in existing:
                    return f"An rclone remote named '{name}' already exists."
            if len(set(chosen)) != len(chosen):
                return "Each remote needs a different name."
            return None

        def handle(v: dict | None) -> None:
            if v is None:
                self.set_status("No rclone remotes created. You can create them later from the SSH hosts table.")
                return
            if not self.require_dep_ids(["rclone"], "rclone remotes"):
                return
            made, failed = [], []
            for i, h in enumerate(hosts):
                if not v.get(f"mk{i}"):
                    continue
                name = v[f"name{i}"].strip().rstrip(":")
                ok, msg = rclone_create_sftp_remote(name, h["host"], h["user"], h["port"], key_file)
                (made if ok else failed).append(f"{name}:" if ok else f"{name} ({msg})")
            self.refresh_all()
            self.refresh_ssh_page()
            if failed:
                self.notify("Failed: " + "; ".join(failed), severity="error", timeout=10)
            self.set_status(f"✅ Created {len(made)} rclone remote(s): {', '.join(made)}" if made
                            else "⚠️ No rclone remotes were created.")

        self.push_screen(FormModal("☁️ Create rclone remotes for these hosts?", fields,
                                   "Create Selected Remotes", "success", validate), handle)

    # --- One-off "Copy Files" (rclone copy) ---
    def _open_copy_dialog(self) -> None:
        def handle(v: dict | None) -> None:
            if not v:
                return
            problem = sync_loop_problem(v["src"], [v["dst"]], self.state.get("mounts", []))
            if problem:
                self.push_screen(ResticSnapshotsModal("Copy blocked", problem))
                return
            if v["save"]:
                self._save_copy_mapping(v["src"], v["dst"])
            self.run_copy_worker(v["src"], v["dst"], v["flags"], v["dry"])

        self.push_screen(CopyModal(self.remotes_list), handle)

    def _save_copy_mapping(self, src: str, dst: str) -> None:
        """'Save as a sync job' from the Copy dialog: open the job editor so the user picks when it runs."""
        self._open_sync_editor(prefill={"label": f"copy to {dst}", "source": src, "dest": dst, "mode": "copy",
                                        "trigger": "manual" if is_rclone_remote(src) else "realtime"})

    @work(group="copy")
    async def run_copy_worker(self, src: str, dst: str, flags: list[str], dry: bool) -> None:
        COPY_LOGS_DIR.mkdir(parents=True, exist_ok=True)
        log_file = COPY_LOGS_DIR / f"copy-{datetime.now():%Y-%m-%d_%H-%M-%S}{'-dryrun' if dry else ''}.log"
        port = _free_local_port()
        cmd = [
            "rclone", "copy", src, dst, *flags,
            "--exclude", ".sync",
            "--transfers=4", "--checkers=16", "--retries=3",
            "--rc", f"--rc-addr=127.0.0.1:{port}",          # live progress in the Active Jobs table
            "--stats=1m", "--stats-one-line",
            "--log-level=INFO", f"--log-file={log_file}",
        ] + (["--dry-run"] if dry else [])
        what = "Dry run" if dry else "Copy"
        if self.current_view != "view-syncs":
            self._switch_to_view("view-syncs")
        self.set_status(f"⏳ {what}: {src} ⇢ {dst} (see Active Running Sync Jobs below; log: {log_file})")
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE
            )
            self.refresh_active_jobs_table()
            _, stderr = await proc.communicate()
        except Exception as e:
            self.set_status(f"❌ Couldn't start rclone copy: {e}")
            return
        self.refresh_active_jobs_table()
        try:
            log_text = log_file.read_text(errors="replace")
        except OSError:
            log_text = ""
        if dry:
            would = parse_dry_run_items(log_text)
            if proc.returncode != 0:
                err = (stderr.decode(errors="replace").strip().splitlines() or ["see log"])[-1]
                self.set_status(f"❌ Dry run failed ({proc.returncode}): {err} — log: {log_file}")
                return
            if not would:
                self.set_status(f"✅ Dry run: nothing to copy — {dst} is already up to date.")
                return
            shown = "\n".join(would[:300]) + (f"\n… and {len(would) - 300} more" if len(would) > 300 else "")

            def go(v: dict | None) -> None:
                if v is not None:
                    self.run_copy_worker(src, dst, flags, False)
                else:
                    self.set_status("Copy cancelled after the dry run — nothing was changed.")

            self.push_screen(FormModal(
                f"📋 Dry run: {len(would)} item(s) would be copied",
                [{"kind": "note", "value": f"[bold]{src}[/bold] ⇢ [bold]{dst}[/bold]"},
                 {"kind": "text", "value": shown},
                 {"kind": "note", "value": "Nothing has been changed yet. Run the copy for real?"}],
                "Copy Now", "success",
            ), go)
            return
        copied = sum(1 for ln in log_text.splitlines() if ": Copied (" in ln)
        errors = sum(1 for ln in log_text.splitlines() if " ERROR " in ln)
        if proc.returncode == 0:
            self.set_status(f"✅ Copy finished: {copied} file(s) copied to {dst}. Log: {log_file}")
        else:
            err = (stderr.decode(errors="replace").strip().splitlines() or [f"{errors} error(s)"])[-1]
            self.set_status(f"❌ Copy finished with errors ({copied} copied, exit {proc.returncode}): {err} — log: {log_file}")

    # --- Remote SSH hardening ---
    def _remote_put(self, h: dict, path: str, content: str) -> tuple[bool, str]:
        """Upload a small file over a key-only (BatchMode) connection."""
        try:
            res = subprocess.run(
                [*ssh_base_args(h), f"{h['user']}@{h['host']}", f"umask 077; cat > {shlex.quote(path)}"],
                input=content, capture_output=True, text=True, timeout=30,
            )
        except subprocess.TimeoutExpired:
            return False, "timed out"
        return res.returncode == 0, (res.stderr.strip().splitlines() or [""])[-1]

    def _remote_run_batch(self, h: dict, command: str) -> tuple[int, str]:
        try:
            res = subprocess.run([*ssh_base_args(h), f"{h['user']}@{h['host']}", command],
                                 capture_output=True, text=True, timeout=30)
        except subprocess.TimeoutExpired:
            return -1, "timed out"
        return res.returncode, res.stdout + res.stderr

    def _remote_sudo(self, h: dict, helper_args: str, out_path: str) -> int:
        """Run the helper as root in an interactive session (so sudo can ask for its password).

        Output goes to a file owned by the login user; sudo's prompt still reaches the terminal.
        Must be called inside self.suspend().
        """
        script = (
            'IP=${SSH_CLIENT%% *}; '
            'if [ "$(id -u)" = 0 ]; then S=""; else S=sudo; fi; '
            f'$S sh {helper_args} > {shlex.quote(out_path)} 2>&1; '
            f'echo "EXIT=$?" >> {shlex.quote(out_path)}'
        )
        return subprocess.run([*ssh_base_args(h, batch=False), "-t", f"{h['user']}@{h['host']}",
                               "sh -c " + shlex.quote(script)]).returncode

    def _ssh_harden_selected(self) -> None:
        """First tell the user a login is needed; the options are built from what the host reports."""
        if not self.ssh_hosts_view:
            self.push_screen(ResticSnapshotsModal(
                "🛡️ Harden SSH — no hosts yet",
                "There are no SSH hosts to harden yet.\n\n"
                "Use '🔍 Scan Network for SSH Hosts…' or '🔑 Set Up Key on a Host…' on this page to set up a key "
                "login to a host first. It will then appear in the hosts table — select it and press "
                "'🛡️ Harden SSH on Selected Host…' again."))
            return
        h = self._ssh_selected_host()
        if not h:
            return
        target = f"{h['user']}@{h['host']}"

        def answer(v: dict | None) -> None:
            if v is None:
                self.set_status("SSH hardening cancelled — nothing was changed.")
            else:
                self._harden_login_and_open(h)

        self.push_screen(FormModal(f"🛡️ Harden SSH on {target}", [
            {"kind": "note", "value":
                f"To show the hardening options, backupmanager first needs to [bold]log in to {target}[/bold] and "
                "read its current SSH settings, so the options can start from what the host has now."},
            {"kind": "note", "value":
                "What happens next:\n"
                f"  1. It logs in with your SSH key (port {h['port']}).\n"
                f"  2. The screen switches to the terminal — enter [bold]{h['user']}'s sudo password on {h['host']}"
                "[/bold] if asked. That's needed to read the SSH server's settings.\n"
                "  3. You're brought back here with the options: password login, root login, whitelisted / "
                "blacklisted IPs and whitelisted / blacklisted users.\n\n"
                "[dim]Nothing is changed on the host until you review a preview and press Apply.[/dim]"},
        ], "Log In & Continue", "primary"), answer)

    def _harden_login_and_open(self, h: dict) -> None:
        target = f"{h['user']}@{h['host']}"
        token = secrets.token_hex(8)
        helper = f"/tmp/backupmanager-sshd-helper-{token}.sh"
        out = f"/tmp/backupmanager-sshd-out-{token}.txt"
        ok, err = self._remote_put(h, helper, SSHD_HELPER_SCRIPT)
        if not ok:
            self.push_screen(ResticSnapshotsModal(
                f"🛡️ Couldn't log in to {target}",
                f"Logging in to {target} with your SSH key failed:\n\n    {err or 'no detail from ssh'}\n\n"
                "Hardening needs a working key login (it's what keeps you able to log in once passwords are "
                "turned off). Select the host and press '🔑 Re-run Key Setup for Host', then try again."))
            self.set_status(f"❌ Couldn't log in to {target} with your SSH key.")
            return
        with self.suspend():
            print(f"\n>>> Reading the current SSH settings on {target}")
            print(f"    (enter {h['user']}'s sudo password on {h['host']} if asked)\n")
            self._remote_sudo(h, f"{helper} status \"$IP\"", out)
        rc, text = self._remote_run_batch(h, f"cat {shlex.quote(out)}; rm -f {shlex.quote(out)}")
        st = parse_harden_status(text)
        if st["errors"] or not st["openssh"]:
            self._remote_run_batch(h, f"rm -f {shlex.quote(helper)}")
            self.push_screen(ResticSnapshotsModal(f"SSH settings on {target} — couldn't read them",
                                                  text.strip() or "No output (was the sudo password accepted?)"))
            self.set_status(f"❌ Couldn't read the SSH settings on {target}.")
            return
        self._open_harden_form(h, st, token, helper)

    def _open_harden_form(self, h: dict, st: dict, token: str, helper: str) -> None:
        target = f"{h['user']}@{h['host']}"
        prev = h.get("hardening") or next(
            (x.get("hardening") for x in self.state.get("ssh_hosts", [])
             if (x["user"], x["host"], str(x["port"])) == (h["user"], h["host"], str(h["port"]))), None) or {}
        prev = _migrate_hardening_opts(prev)
        me_ip = st["client_ip"]
        me_user = h["user"]
        fields = [
            {"kind": "note", "value": f"Host [bold]{target}[/bold] · OpenSSH {st['openssh'] or '?'} · "
                                      f"it sees you connecting from [bold]{me_ip or 'unknown'}[/bold]\n"
                                      f"[dim]Current:[/dim] {summarize_effective(st)}\n"
                                      "[dim]Everything below is optional — anything left blank or on "
                                      "'leave as it is' is not changed.[/dim]"},
            {"kind": "note", "value": "[bold]Login methods[/bold]"},
            {"kind": "select", "id": "password", "label": "Password logins:",
             "options": [("Leave as it is", "keep"),
                         ("Disable — SSH keys only (your key login was just verified)", "no"),
                         ("Disable — except from the IPs / networks below", "except")],
             "value": prev.get("password", "keep")},
            {"kind": "input", "id": "pw_nets",
             "label": "…IPs / networks that may still log in with a password (only used with the option above):",
             "value": ", ".join(prev.get("pw_nets", [])) or
                      (str(ipaddress.ip_network(f"{me_ip}/24", strict=False)) if me_ip and "." in me_ip else ""),
             "placeholder": "e.g. 192.168.1.0/24, 10.0.0.5"},
            {"kind": "select", "id": "root", "label": "Root login:",
             "options": [("Leave as it is", "keep"),
                         ("Key only (prohibit-password)", "prohibit-password"),
                         ("Never allow root to log in", "no")],
             "value": prev.get("root", "keep")},
            {"kind": "note", "value": "[bold]IP addresses[/bold]"},
            {"kind": "select", "id": "ip_mode", "label": "Block by address:", "options": IP_BLOCK_MODES,
             "value": prev.get("ip_mode", "none")},
            {"kind": "input", "id": "allow_nets",
             "label": "Allowed IPs / networks — exceptions that the block option above never blocks:",
             "value": ", ".join(prev.get("allow_nets", [])), "placeholder": "e.g. 192.168.1.10, 203.0.113.5, 10.8.0.0/24"},
            {"kind": "checkbox", "id": "include_me_ip",
             "label": f"Include my current address in the allowed exceptions — {me_ip or 'unknown'}",
             "value": prev.get("include_me_ip", True)},
            {"kind": "input", "id": "deny_nets",
             "label": "Blocked IPs / networks — blacklist (always refused, even inside an allowed network):",
             "value": ", ".join(prev.get("deny_nets", [])), "placeholder": "e.g. 203.0.113.0/24, 192.168.1.50"},
            {"kind": "note", "value": "[bold]Users[/bold]"},
            {"kind": "input", "id": "allow_users",
             "label": "Allowed users — whitelist. If you fill this in, only these users can log in:",
             "value": ", ".join(prev.get("allow_users", [])), "placeholder": f"e.g. {me_user}, backup"},
            {"kind": "checkbox", "id": "include_me_user",
             "label": f"Include my login user ({me_user}) in the whitelist",
             "value": prev.get("include_me_user", True)},
            {"kind": "input", "id": "deny_users", "label": "Blocked users — blacklist (never allowed to log in):",
             "value": ", ".join(prev.get("deny_users", [])), "placeholder": "e.g. guest, test, ubuntu"},
            {"kind": "note", "value": "[bold]Extra limits[/bold]"},
            {"kind": "checkbox", "id": "max_tries", "label": "Allow at most 3 login attempts per connection",
             "value": prev.get("max_tries", False)},
            {"kind": "checkbox", "id": "grace", "label": "Give 30 seconds to finish logging in (default is 2 minutes)",
             "value": prev.get("grace", False)},
            {"kind": "checkbox", "id": "no_x11", "label": "Turn off X11 forwarding", "value": prev.get("no_x11", False)},
            {"kind": "note", "value": "[dim]If a change locks you out anyway, the host restores its old settings by "
                                      f"itself within {HARDEN_ROLLBACK_SECONDS // 60} minutes.[/dim]"},
        ]

        def collect(v: dict) -> tuple[dict | None, str | None]:
            allow_users, err = parse_user_list(v.get("allow_users", ""))
            if err:
                return None, err
            deny_users, err = parse_user_list(v.get("deny_users", ""))
            if err:
                return None, err
            allow_nets, err = parse_networks(v.get("allow_nets", ""))
            if err:
                return None, err
            deny_nets, err = parse_networks(v.get("deny_nets", ""))
            if err:
                return None, err
            both = set(allow_users) & set(deny_users)
            if both:
                return None, f"{', '.join(sorted(both))} is in both the allowed and blocked users."
            if allow_nets and v.get("ip_mode", "none") == "none":
                return None, ("Allowed IPs are exceptions to a 'Block by address' option — pick one "
                              "(e.g. 'Block ALL addresses' for a strict whitelist), or clear the allowed IPs.")
            pw_nets, err = parse_networks(v.get("pw_nets", "")) if v.get("password") == "except" else ([], None)
            if err:
                return None, err
            if v.get("password") == "except" and not pw_nets:
                return None, "List the IPs / networks that may still use a password (e.g. 192.168.1.0/24)."
            opts = {
                "ip_mode": v.get("ip_mode", "none"), "pw_nets": pw_nets,
                "password": v.get("password", "keep"), "root": v.get("root", "keep"),
                "allow_users": allow_users, "deny_users": deny_users,
                "allow_nets": allow_nets, "deny_nets": deny_nets,
                "include_me_user": bool(v.get("include_me_user")), "include_me_ip": bool(v.get("include_me_ip")),
                "max_tries": bool(v.get("max_tries")), "grace": bool(v.get("grace")), "no_x11": bool(v.get("no_x11")),
            }
            if hardening_is_empty(opts):
                return None, "Nothing selected — choose at least one option (or Cancel)."
            conf_preview, _ = build_sshd_dropin(opts, me_user, me_ip)
            for line in conf_preview.splitlines():
                if line.startswith(("AllowUsers ", "DenyUsers ")) and len(line.split()) - 1 > 256:
                    return None, ("Too many combinations of users × addresses (sshd allows at most 256). "
                                  "Use wider networks (e.g. a /24) or fewer users.")
            problem = hardening_lockout_problem(opts, me_user, me_ip)
            if problem:
                return None, problem
            return opts, None

        def validate(v: dict) -> str | None:
            return collect(v)[1]

        def handle(v: dict | None) -> None:
            if v is None:
                self._remote_run_batch(h, f"rm -f {shlex.quote(helper)}")
                self.set_status("SSH hardening cancelled — nothing was changed.")
                return
            opts, _ = collect(v)
            conf, notes = build_sshd_dropin(opts, me_user, me_ip)
            self._confirm_harden(h, opts, conf, notes, token, helper)

        self.push_screen(FormModal(f"🛡️ Harden SSH on {target}", fields, "Preview Changes →", "primary", validate),
                         handle)

    def _confirm_harden(self, h: dict, opts: dict, conf: str, notes: list[str], token: str, helper: str) -> None:
        target = f"{h['user']}@{h['host']}"
        body = [{"kind": "note", "value": f"This file will be written on [bold]{target}[/bold] as "
                                          "/etc/ssh/sshd_config.d/01-backupmanager-hardening.conf:"},
                {"kind": "text", "value": conf}]
        for n in notes:
            body.append({"kind": "note", "value": f"[yellow]• {n}[/yellow]"})
        body.append({"kind": "note", "value": "Then: sshd checks the file → a rollback is armed → sshd reloads "
                                              "(open sessions stay connected) → a brand-new key login is tested. Only "
                                              "if that works is the rollback cancelled."})

        def handle(v: dict | None) -> None:
            if v is None:
                self._remote_run_batch(h, f"rm -f {shlex.quote(helper)}")
                self.set_status("SSH hardening cancelled — nothing was changed.")
                return
            self._apply_harden(h, opts, conf, token, helper)

        self.push_screen(FormModal("🛡️ Apply SSH hardening?", body, "Apply to Host", "warning"), handle)

    def _apply_harden(self, h: dict, opts: dict, conf: str, token: str, helper: str) -> None:
        target = f"{h['user']}@{h['host']}"
        new_conf = f"/tmp/backupmanager-sshd-new-{token}.conf"
        out = f"/tmp/backupmanager-sshd-out-{token}.txt"
        confirm = f"/tmp/backupmanager-ssh-confirm-{token}"
        ok, err = self._remote_put(h, new_conf, conf)
        if not ok:
            self.set_status(f"❌ Couldn't upload the settings to {target}: {err}")
            return
        result = ""
        confirmed = False
        relogin_failed = False
        with self.suspend():
            print(f"\n>>> Applying SSH hardening on {target}")
            print(f"    (enter {h['user']}'s sudo password on {h['host']} if asked)\n")
            checks = " ".join(shlex.quote(c) for c in password_exception_checks(opts, h["user"]))
            self._remote_sudo(h, f"{helper} apply {new_conf} {token} {HARDEN_ROLLBACK_SECONDS} {checks}".rstrip(), out)
            print(">>> Testing a brand-new key login…")
            q = shlex.quote
            rc, result = self._remote_run_batch(
                h, f"if grep -q '^APPLIED=yes' {q(out)}; then touch {q(confirm)}; fi; "
                   f"cat {q(out)}; rm -f {q(out)} {q(helper)} {q(new_conf)}")
            st = parse_harden_status(result)
            confirmed = rc == 0 and st["applied"]
            relogin_failed = rc != 0
            if confirmed:
                print("✅ New login works — the changes are kept and the rollback is cancelled.")
            elif relogin_failed or st["applied"]:
                print("❌ Couldn't log in again with the new settings.")
                print(f"   The host will restore its previous SSH settings by itself within "
                      f"{HARDEN_ROLLBACK_SECONDS // 60} minutes. Nothing else to do.")
            else:
                print("Nothing was changed on the host:")
                for e in st["errors"] or [result.strip()[-300:] or "no output"]:
                    print("   " + e)
            input("\nPress Enter to return to Backup Manager...")

        st = parse_harden_status(result)
        if not confirmed and relogin_failed:
            self.set_status(f"⚠️ Couldn't log in to {target} again after applying. If the settings were applied, the "
                            f"host rolls them back by itself within {HARDEN_ROLLBACK_SECONDS // 60} minutes — "
                            "then check with 🧪 Test Connection.")
            return
        if confirmed:
            key = (h["user"], h["host"], str(h["port"]))
            if not any((x["user"], x["host"], str(x["port"])) == key for x in self.state.get("ssh_hosts", [])):
                self._record_ssh_host(h["user"], h["host"], str(h["port"]), h.get("key_file", ""))
            for x in self.state.get("ssh_hosts", []):
                if (x["user"], x["host"], str(x["port"])) == key:
                    x["hardening"] = {**opts, "applied": datetime.now().strftime("%Y-%m-%d %H:%M")}
            save_state(self.state)
            self.refresh_ssh_page()
            extra = "".join(f"\n• {n}" for n in st["notes"])
            if st["checks"]:
                extra += "\n\nPassword login, as the host's own sshd answers (sshd -T -C):"
                for c in st["checks"]:
                    inside = _ip_in_any(c["addr"], opts.get("pw_nets", []))
                    want = "yes" if inside else "no"
                    ok_mark = "✅" if c["password"] == want else "⚠️ unexpected"
                    extra += (f"\n  {ok_mark} from {c['addr']} ({'listed' if inside else 'not listed'}): "
                              f"password {'allowed' if c['password'] == 'yes' else 'refused' if c['password'] == 'no' else c['password']}")
            self.push_screen(ResticSnapshotsModal(
                f"SSH hardening applied on {target}",
                "Effective settings now:\n\n" + "\n".join(
                    f"{k} {' '.join(v)}" for k, v in sorted(st["effective"].items())) + extra))
            self.set_status(f"🛡️ SSH hardened on {target}. Undo any time with '🔓 Undo Hardening' on the SSH page.")
        elif st["applied"]:
            self.set_status(f"⚠️ Couldn't reconnect to {target}; it will roll back automatically within "
                            f"{HARDEN_ROLLBACK_SECONDS // 60} minutes.")
        else:
            self.set_status(f"❌ Nothing changed on {target}: {(st['errors'] or ['see details'])[0]}")

    def _ssh_unharden_selected(self) -> None:
        h = self._ssh_selected_host()
        if not h:
            return
        target = f"{h['user']}@{h['host']}"

        def go() -> None:
            token = secrets.token_hex(8)
            helper = f"/tmp/backupmanager-sshd-helper-{token}.sh"
            out = f"/tmp/backupmanager-sshd-out-{token}.txt"
            ok, err = self._remote_put(h, helper, SSHD_HELPER_SCRIPT)
            if not ok:
                self.set_status(f"❌ Couldn't log in to {target} with your SSH key: {err}")
                return
            with self.suspend():
                print(f"\n>>> Removing backupmanager's SSH hardening on {target}")
                print(f"    (enter {h['user']}'s sudo password on {h['host']} if asked)\n")
                self._remote_sudo(h, f"{helper} remove", out)
            q = shlex.quote
            _, text = self._remote_run_batch(h, f"cat {q(out)}; rm -f {q(out)} {q(helper)}")
            st = parse_harden_status(text)
            if st["removed"].startswith("yes"):
                for x in self.state.get("ssh_hosts", []):
                    if (x["user"], x["host"], str(x["port"])) == (h["user"], h["host"], str(h["port"])):
                        x.pop("hardening", None)
                save_state(self.state)
                self.refresh_ssh_page()
                self.set_status(f"🔓 Removed SSH hardening on {target} (its old settings file is kept as a backup).")
            elif st["removed"]:
                self.set_status(f"Nothing to undo on {target}: {st['removed']}")
            else:
                self.set_status(f"❌ Couldn't undo on {target}: {(st['errors'] or [text.strip()[-120:]])[0]}")

        self._confirm("🔓 Undo SSH hardening?",
                      f"Removes the backupmanager settings file on [bold]{target}[/bold] and reloads sshd, going back "
                      "to the host's own SSH settings (password login may be allowed again).",
                      "Undo Hardening", go, variant="warning")

    # Buttons that run external tools re-scan their utility's dependencies first, so a
    # "Skip for now" earlier can't lead to a crash or a half-applied change later.
    ACTION_DEPS: dict[str, str] = {
        "btn-rclone-config": "view-remotes",
        "btn-add-mount": "view-mounts",
        "btn-edit-mount": "view-mounts",
        "btn-start-mount": "view-mounts",
        "btn-add-sync": "view-syncs",
        "btn-edit-sync": "view-syncs",
        "btn-audit-sync": "view-syncs",
        "btn-sync-now": "view-syncs",
        "btn-bisync-resync": "view-syncs",
        "btn-restart-sync": "view-syncs",
        "btn-sync-markers": "view-syncs",
        "btn-sync-checkmarkers": "view-syncs",
        "btn-remote-mount": "view-mounts",
        "btn-remote-sync": "view-syncs",
        "btn-save-settings": "view-settings",
        "btn-add-restic": "view-restic",
        "btn-edit-restic": "view-restic",
        "btn-run-restic": "view-restic",
        "btn-snap-restic": "view-restic",
        "btn-prune-restic": "view-restic",
        "btn-toggle-restic-timer": "view-restic",
        "btn-zfs-create": "view-zfs",
        "btn-zfs-edit": "view-zfs",
        "btn-zfs-tune-sql": "view-zfs",
        "btn-btrfs-create": "view-btrfs",
        "btn-btrfs-edit": "view-btrfs",
        "btn-btrfs-tune-sql": "view-btrfs",
    }

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id

        if bid in self.ACTION_DEPS and not self.require_deps(self.ACTION_DEPS[bid]):
            return

        extra_view = self._extra_button_view(bid or "")
        if extra_view and not self.require_deps(extra_view):
            return
        if self._handle_extra_button(bid or ""):
            return

        if bid == "btn-check-current-deps":
            self.show_dependency_report()

        # --- LOGS TAB ---
        elif bid == "btn-copy-selected":
            if self.select_mode:
                sel_text = self.query_one("#log-selectable", TextArea).selected_text
                if sel_text:
                    self._copy_text_with_feedback(sel_text, "selected log text")
                else:
                    self.set_status("Highlight text in the log box first, or click 'Copy Errors' / 'Copy Last 50'.")
            else:
                self.query_one("#chk-select-mode", Checkbox).value = True

        elif bid == "btn-copy-errors":
            err_lines = [
                line for line in self.raw_log_buffer
                if any(k in line for k in ("ERROR", "Failed", "CRITICAL", "WARNING", "Transport endpoint", "fusermount", "already mounted"))
            ]
            self._copy_text_with_feedback("\n".join(err_lines[-100:]), "error/warning log lines")

        elif bid == "btn-copy-recent":
            recent = list(self.raw_log_buffer)[-50:]
            self._copy_text_with_feedback("\n".join(recent), "last 50 log lines")

        elif bid == "btn-toggle-stream":
            btn = self.query_one("#btn-toggle-stream", Button)
            if self.log_streaming:
                self.log_streaming = False
                btn.label = "Resume Stream"
                btn.variant = "success"
                self.run_worker(self._stop_all_log_procs())
                self._append_log_entry("⏸ Stream paused.", "[bold yellow]⏸ Stream paused.[/bold yellow]")
                if self.select_mode:
                    self._sync_selectable_log_view()
            else:
                self.log_streaming = True
                btn.label = "Pause Stream"
                btn.variant = "warning"
                self.restart_log_stream()

        elif bid == "btn-clear-logs":
            self.raw_log_buffer.clear()
            self.query_one("#log-viewer", RichLog).clear()
            self.query_one("#log-selectable", TextArea).load_text("")

        # --- REMOTES & DISCOVERY ---
        elif bid == "btn-rclone-config":
            if not shutil.which("rclone"):
                self.check_utility_dependencies("view-remotes", silent_if_ok=False)
                return
            before = {r["name"] for r in get_rclone_remotes_detailed()}
            with self.suspend():
                subprocess.run(["rclone", "config"])
            self.refresh_all()
            new_remotes = [r["name"] for r in self.remotes_list if r["name"] not in before]
            if new_remotes:
                self.set_status(f"Added remote(s): {', '.join(new_remotes)}")
                self._confirm(
                    "🔎 Look for existing backups?",
                    f"New remote(s): [bold]{', '.join(new_remotes)}[/bold]\n\n"
                    "Scan them for existing Restic, Borg, Kopia, Clonezilla and tar backups so you can import them "
                    "as jobs? (Large remotes can take a few minutes.)",
                    "Scan Now", lambda: self._start_discovery(new_remotes), variant="success",
                )
            else:
                self.set_status("Returned from rclone config.")

        elif bid in ("btn-remote-mount", "btn-remote-sync"):
            rt = self.query_one("#remotes-table", DataTable)
            if rt.cursor_row is None or not (0 <= rt.cursor_row < len(self.remotes_list)):
                self.set_status("Select a remote row first.")
                return
            rname = self.remotes_list[rt.cursor_row]["name"]
            if bid == "btn-remote-mount":
                def handle_new_mount(res: dict | None) -> None:
                    if res:
                        self._save_mount_entry(res)

                self.push_screen(MountEditorModal(remotes=self.remotes_list, preset_remote=rname,
                                                  validate=lambda r: self._validate_mount(r, None)),
                                 handle_new_mount)
            else:
                self._open_sync_editor(prefill={"dest": rname})

        elif bid == "btn-del-remote":
            rt = self.query_one("#remotes-table", DataTable)
            if rt.cursor_row is not None and 0 <= rt.cursor_row < len(self.remotes_list):
                target_remote = self.remotes_list[rt.cursor_row]["name"]
                deps = find_remote_dependents(self.state, target_remote)

                def handle_remote_del(choice: str | None) -> None:
                    if choice in ("cascade", "only"):
                        self._delete_remote_and_cascade(target_remote, cascade=(choice == "cascade"))

                self.push_screen(RemoteRemovalModal(deps), handle_remote_del)
            else:
                self.set_status("Select a remote row first.")

        elif bid == "btn-scan-services":
            summary = scan_existing_services(self.state)
            notes = migrate_legacy_sync_setup(self.state) + fix_mount_unit_names(self.state)
            self.refresh_all()
            self.set_status(
                f"🔍 Scan complete: {summary['total_mounts']} mount(s) ({summary['new_mounts']} new), "
                f"{summary['total_syncs']} sync job(s) ({summary['new_syncs']} new)."
                + (f" 🔧 {'; '.join(notes)}" if notes else "")
            )

        elif bid == "btn-scan-deps":
            self.check_utility_dependencies(all_deps=True, silent_if_ok=False)

        elif bid == "btn-refresh-remotes":
            self.refresh_all()
            self.set_status("Remotes refreshed.")

        # --- MOUNTS ---
        elif bid == "btn-fix-stale-mounts":
            report = scan_stale_and_conflicting_mounts(self.state)

            def handle_stale_fix(action: str | None) -> None:
                if action == "fix":
                    self._execute_stale_mount_fix(report)

            self.push_screen(StaleMountsModal(report), handle_stale_fix)

        elif bid == "btn-diagnose-mounts":
            diag = diagnose_mount_crash_history(self.state)
            self.push_screen(MountCrashDiagnosisModal(diag))

        elif bid == "btn-add-mount":
            def handle_mount_result(res: dict | None) -> None:
                if res:
                    self._save_mount_entry(res)

            self.push_screen(MountEditorModal(remotes=self.remotes_list,
                                              validate=lambda r: self._validate_mount(r, None)),
                             handle_mount_result)

        elif bid == "btn-edit-mount":
            mt = self.query_one("#mounts-table", DataTable)
            if mt.cursor_row is not None and len(self.state["mounts"]) > 0:
                target_mount = self.state["mounts"][mt.cursor_row]

                def handle_edit_result(res: dict | None) -> None:
                    if res:
                        self._save_mount_entry(res)

                self.push_screen(MountEditorModal(existing=target_mount, remotes=self.remotes_list,
                                                  validate=lambda r: self._validate_mount(r, target_mount)),
                                 handle_edit_result)
            else:
                self.set_status("Select a mount service row first.")

        elif bid == "btn-del-mount":
            mt = self.query_one("#mounts-table", DataTable)
            if mt.cursor_row is not None and len(self.state["mounts"]) > 0:
                idx = mt.cursor_row
                mount = self.state["mounts"].pop(idx)
                svc = mount.get("unit_name") or f"rclone-mount-{mount['name']}.service"
                run_systemctl_user("disable", "--now", svc)
                unmount_path_lazy(mount["mount_point"])
                svc_file = SYSTEMD_USER_DIR / svc
                if svc_file.exists():
                    svc_file.unlink()
                run_systemctl_user("daemon-reload")
                save_state(self.state)
                self.refresh_all()
                if self.log_streaming:
                    self.restart_log_stream()
                self.set_status(f"Removed {svc}")

        elif bid == "btn-start-mount":
            mt = self.query_one("#mounts-table", DataTable)
            if mt.cursor_row is not None and len(self.state["mounts"]) > 0:
                mount = self.state["mounts"][mt.cursor_row]
                svc = mount.get("unit_name") or f"rclone-mount-{mount['name']}.service"
                run_systemctl_user("reset-failed", svc)
                ok, out = run_systemctl_user("restart", svc)
                self.refresh_all()
                self.set_status(f"Restarted {svc}" if ok else f"Error: {out}")

        elif bid == "btn-stop-mount":
            mt = self.query_one("#mounts-table", DataTable)
            if mt.cursor_row is not None and len(self.state["mounts"]) > 0:
                mount = self.state["mounts"][mt.cursor_row]
                svc = mount.get("unit_name") or f"rclone-mount-{mount['name']}.service"
                ok, out = run_systemctl_user("stop", svc)
                unmount_path_lazy(mount["mount_point"])
                self.refresh_all()
                self.set_status(f"Stopped {svc}" if ok else f"Error: {out}")

        # --- SYNCS & ACTIVE JOBS ---
        elif bid == "btn-stop-active-job":
            ajt = self.query_one("#active-jobs-table", DataTable)
            if not self.active_jobs:
                self.set_status("No active sync jobs are currently running.")
                return
            if ajt.cursor_row is not None and 0 <= ajt.cursor_row < len(self.active_jobs):
                target_job = self.active_jobs[ajt.cursor_row]
                self.stop_jobs_worker([target_job])
            else:
                self.set_status("Select an active job row first.")

        elif bid == "btn-stop-all-jobs":
            if not self.active_jobs:
                self.set_status("No active sync jobs are currently running.")
                return
            self.stop_jobs_worker(list(self.active_jobs))

        elif bid == "btn-refresh-jobs":
            self.refresh_active_jobs_table()
            self.set_status("Refreshing active sync jobs…")

        elif bid == "btn-add-sync":
            self._open_sync_editor()

        elif bid == "btn-edit-sync":
            job = self._selected_sync_job()
            if job:
                self._open_sync_editor(existing=job)

        elif bid == "btn-audit-sync":
            scan_existing_services(self.state)
            migrate_legacy_sync_setup(self.state)

            def handle_audit_action(action: str | None) -> None:
                if action in ("fix_markers", "fix_all"):
                    self._create_sync_markers(list(self.state["syncs"]), reapply=(action == "fix_all"))

            self.push_screen(SyncAuditModal(self.state), handle_audit_action)

        elif bid == "btn-del-sync":
            job = self._selected_sync_job()
            if job:
                def go() -> None:
                    if job.get("trigger") == "cron-root" and not self._prime_sudo():
                        self.set_status("Removing a root-scheduled job needs sudo.")
                        return
                    notes = remove_sync_job(job)
                    self.state["syncs"] = [j for j in self.state["syncs"] if j is not job]
                    save_state(self.state)
                    self.refresh_all()
                    if self.log_streaming:
                        self.restart_log_stream()
                    self.set_status(f"Removed sync job {job['id']}" + (f" ({'; '.join(notes)})" if notes else "")
                                    + ". The .sync markers and your files were left alone.")

                self._confirm("Remove sync job?", f"Remove [bold]{job.get('label') or job['id']}[/bold]\n"
                              f"{job['source']} → {job['dest']}\n\nIts script, service and cron entry are "
                              "removed. No files are deleted on either side.", "Remove", go)

        elif bid == "btn-sync-now":
            job = self._selected_sync_job()
            if job:
                if job.get("trigger") == "cron-root" and not self._prime_sudo():
                    return
                self.trigger_manual_sync(job, force_resync=False)

        elif bid == "btn-bisync-resync":
            job = self._selected_sync_job()
            if job:
                if job.get("mode") != "bisync":
                    self.set_status("⚠️ 'Rebuild Two-Way Baseline' only applies to two-way (bisync) jobs.")
                    return
                def go() -> None:
                    if job.get("trigger") == "cron-root" and not self._prime_sudo():
                        return
                    self.trigger_manual_sync(job, force_resync=True)

                self._confirm(
                    "Rebuild the two-way baseline (--resync)?",
                    "This is a repair tool, not a stronger 'sync now'. It forgets what bisync remembered about both "
                    "sides and makes them match by [bold]copying anything that is missing on either side[/bold] — "
                    "it never deletes.\n\n[yellow]So files you recently deleted on one side will come back from "
                    "the other side.[/yellow]\n\nOnly use it when the log says bisync needs --resync. To pass on "
                    "new files, edits and deletions, use ▶ Sync Selected Now instead.",
                    "Rebuild Baseline", go, variant="warning")

        elif bid == "btn-restart-sync":
            job = self._selected_sync_job()
            if job:
                if job.get("trigger") != "realtime":
                    self.set_status("Only real-time jobs have a service to restart. Use ▶ Sync Selected Now.")
                    return
                self._apply_sync_jobs_worker([(job, dict(job))], "Restarted")

        elif bid == "btn-sync-markers":
            job = self._selected_sync_job(quiet=True)
            self._create_sync_markers([job] if job else list(self.state["syncs"]), reapply=False)

        elif bid == "btn-sync-checkmarkers":
            self._check_sync_markers()

        elif bid == "btn-sync-viewscript":
            job = self._selected_sync_job()
            if job:
                path = Path(job.get("script_path") or sync_script_path(self.state, job))
                try:
                    text = path.read_text(errors="replace")
                except OSError as e:
                    text = f"Couldn't read {path}: {e.strerror or e}"
                self.push_screen(ResticSnapshotsModal(f"{path}", text))

        elif bid == "btn-settings-browse-scripts":
            inp = self.query_one("#cfg-scripts-dir", Input)

            def chosen(path: str | None) -> None:
                if path is not None:
                    inp.value = path

            self.push_screen(FolderBrowserModal(LOCAL_SOURCE, "Local disk", inp.value.strip() or str(HOME),
                                                title="📂 Folder for Generated Sync Scripts"), chosen)

        # --- RESTIC BACKUPS ---
        elif bid == "btn-add-restic":
            def handle_add_restic(res: dict | None) -> None:
                if res:
                    self._save_restic_entry(res)

            self.push_screen(ResticJobModal(), handle_add_restic)

        elif bid == "btn-edit-restic":
            rst = self.query_one("#restic-table", DataTable)
            jobs = self.state.get("restic_jobs", [])
            if rst.cursor_row is not None and 0 <= rst.cursor_row < len(jobs):
                target_job = jobs[rst.cursor_row]

                def handle_edit_restic(res: dict | None) -> None:
                    if res:
                        self._save_restic_entry(res)

                self.push_screen(ResticJobModal(existing=target_job), handle_edit_restic)
            else:
                self.set_status("Select a Restic backup job row first.")

        elif bid == "btn-run-restic":
            rst = self.query_one("#restic-table", DataTable)
            jobs = self.state.get("restic_jobs", [])
            if rst.cursor_row is not None and 0 <= rst.cursor_row < len(jobs):
                self.run_restic_action_worker(jobs[rst.cursor_row], mode="backup")
            else:
                self.set_status("Select a Restic backup job row first.")

        elif bid == "btn-snap-restic":
            rst = self.query_one("#restic-table", DataTable)
            jobs = self.state.get("restic_jobs", [])
            if rst.cursor_row is not None and 0 <= rst.cursor_row < len(jobs):
                job = jobs[rst.cursor_row]
                self._pick_restic_repo(job, "Show snapshots from which repository?",
                                       lambda idx: self.run_restic_action_worker(job, mode="snapshots", repo_index=idx))
            else:
                self.set_status("Select a Restic backup job row first.")

        elif bid == "btn-prune-restic":
            rst = self.query_one("#restic-table", DataTable)
            jobs = self.state.get("restic_jobs", [])
            if rst.cursor_row is not None and 0 <= rst.cursor_row < len(jobs):
                self.run_restic_action_worker(jobs[rst.cursor_row], mode="prune")
            else:
                self.set_status("Select a Restic backup job row first.")

        elif bid == "btn-toggle-restic-timer":
            rst = self.query_one("#restic-table", DataTable)
            jobs = self.state.get("restic_jobs", [])
            if rst.cursor_row is not None and 0 <= rst.cursor_row < len(jobs):
                job = jobs[rst.cursor_row]
                tstat = get_restic_timer_status(job["name"])
                if tstat["timer_active"] == "active":
                    run_systemctl_user("disable", "--now", tstat["timer_name"])
                    # Persist it, or the next "Save Settings" regenerates and re-enables it.
                    job["timer_enabled"] = False
                    save_state(self.state)
                    self.refresh_all()
                    self.set_status(f"⏸ Disabled timer {tstat['timer_name']}.")
                else:
                    if job.get("schedule", "manual").lower() == "manual":
                        job["schedule"] = "*-*-* 02:00:00"
                    job["timer_enabled"] = True
                    save_state(self.state)
                    ok, msg = generate_restic_backup_files(job, self.state)
                    self.refresh_all()
                    self.set_status(f"✅ {msg}" if ok else f"⚠️ {msg}")
            else:
                self.set_status("Select a Restic backup job row first.")

        elif bid == "btn-del-restic":
            rst = self.query_one("#restic-table", DataTable)
            jobs = self.state.get("restic_jobs", [])
            if rst.cursor_row is not None and 0 <= rst.cursor_row < len(jobs):
                removed = jobs.pop(rst.cursor_row)
                remove_restic_job_files(removed["name"])
                save_state(self.state)
                self.refresh_all()
                if self.log_streaming:
                    self.restart_log_stream()
                self.set_status(f"Removed Restic backup job '{removed['name']}' (repository data & password file preserved).")
            else:
                self.set_status("Select a Restic backup job row first.")

        # --- ZFS MANAGER ---
        elif bid == "btn-zfs-refresh":
            self.check_utility_dependencies("view-zfs", silent_if_ok=True)
            self.refresh_zfs_tables()
            self.set_status(f"Refreshed ZFS ({len(self.zfs_pools)} pool(s), {len(self.zfs_datasets)} dataset(s)/zvol(s)).")

        elif bid == "btn-zfs-create":
            if not shutil.which("zfs"):
                self.check_utility_dependencies("view-zfs", silent_if_ok=False)
                return
            pool_names = [p["name"] for p in self.zfs_pools]

            def handle_zfs_create(res: dict | None) -> None:
                if not res:
                    return
                if not self._prime_sudo():
                    self.set_status("❌ sudo authentication failed; nothing was changed.")
                    return
                ok, msg = create_zfs_item(
                    res["name"],
                    kind=res["kind"],
                    size=res["size"],
                    mountpoint=res["mountpoint"],
                    compression=res["compression"],
                )
                self.refresh_zfs_tables()
                self.set_status(f"✅ {msg}" if ok else f"❌ {msg}")

            self.push_screen(ZfsCreateModal(pool_names), handle_zfs_create)

        elif bid == "btn-zfs-edit":
            if not shutil.which("zfs"):
                self.check_utility_dependencies("view-zfs", silent_if_ok=False)
                return
            zdt = self.query_one("#zfs-datasets-table", DataTable)
            if zdt.cursor_row is not None and 0 <= zdt.cursor_row < len(self.zfs_datasets):
                ds = self.zfs_datasets[zdt.cursor_row]
                cur_props = get_zfs_dataset_properties(ds["name"])

                def handle_zfs_edit(props: dict | None) -> None:
                    if not props:
                        return
                    if not self._prime_sudo():
                        self.set_status("❌ sudo authentication failed; nothing was changed.")
                        return
                    ok, msg = apply_zfs_properties(ds["name"], props)
                    self.refresh_zfs_tables()
                    self.set_status(f"✅ {msg}" if ok else f"❌ {msg}")

                self.push_screen(
                    ZfsEditTuneModal(ds["name"], cur_props, is_volume=ds["type"] == "volume"),
                    handle_zfs_edit,
                )
            else:
                self.set_status("Select a ZFS dataset or volume row first.")

        elif bid == "btn-zfs-tune-sql":
            if not shutil.which("zfs"):
                self.check_utility_dependencies("view-zfs", silent_if_ok=False)
                return
            zdt = self.query_one("#zfs-datasets-table", DataTable)
            if zdt.cursor_row is not None and 0 <= zdt.cursor_row < len(self.zfs_datasets):
                ds = self.zfs_datasets[zdt.cursor_row]
                if ds["type"] == "volume":
                    self.set_status("⚠️ The SQL preset sets recordsize/atime, which don't exist on zvols.")
                    return
                if not self._prime_sudo():
                    self.set_status("❌ sudo authentication failed; nothing was changed.")
                    return
                ok, msg = apply_zfs_properties(ds["name"], ZFS_TUNING_PRESETS["sql_oltp"]["props"])
                self.refresh_zfs_tables()
                self.set_status(f"✅ SQL OLTP tuning applied to '{ds['name']}': {msg}" if ok else f"❌ {msg}")
            else:
                self.set_status("Select a ZFS dataset row first.")

        # --- BTRFS MANAGER ---
        elif bid == "btn-btrfs-refresh":
            self.check_utility_dependencies("view-btrfs", silent_if_ok=True)
            self._prime_sudo()  # subvolume listing needs root
            self.refresh_btrfs_tables()
            self.set_status(f"Refreshed Btrfs ({len(self.btrfs_filesystems)} FS, {len(self.btrfs_subvolumes)} subvolume(s)).")

        elif bid == "btn-btrfs-create":
            if not shutil.which("btrfs"):
                self.check_utility_dependencies("view-btrfs", silent_if_ok=False)
                return
            roots = [m["mountpoint"] for m in self.btrfs_mounts if m.get("mountpoint")]

            def handle_btrfs_create(res: dict | None) -> None:
                if not res:
                    return
                if not self._prime_sudo():
                    self.set_status("❌ sudo authentication failed; nothing was changed.")
                    return
                root_entry = next((m for m in self.btrfs_mounts if m["mountpoint"] == res["root"].rstrip("/")), None)
                ok, msg = create_btrfs_subvolume(
                    res["root"],
                    res["name"],
                    mountpoint=res["mountpoint"],
                    device=root_entry["device"] if root_entry else "",
                    parent_subvol=root_entry["subvol"] if root_entry else "/",
                )
                self.refresh_btrfs_tables()
                self.set_status(f"✅ {msg}" if ok else f"❌ {msg}")

            self.push_screen(BtrfsCreateSubvolModal(roots), handle_btrfs_create)

        elif bid == "btn-btrfs-edit":
            if not shutil.which("btrfs"):
                self.check_utility_dependencies("view-btrfs", silent_if_ok=False)
                return
            bst = self.query_one("#btrfs-subvols-table", DataTable)
            if bst.cursor_row is not None and 0 <= bst.cursor_row < len(self.btrfs_subvolumes):
                sv = self.btrfs_subvolumes[bst.cursor_row]
                if sv.get("error"):
                    self.set_status(f"⚠️ {sv['path']}")
                    return
                target = self._btrfs_subvol_path(sv)

                def handle_btrfs_edit(cfg: dict | None) -> None:
                    if not cfg:
                        return
                    if not self._prime_sudo():
                        self.set_status("❌ sudo authentication failed; nothing was changed.")
                        return
                    msgs: list[str] = []
                    all_ok = True
                    if cfg.get("props"):
                        ok_p, msg_p = apply_btrfs_properties(target, cfg["props"])
                        msgs.append(msg_p)
                        if not ok_p:
                            all_ok = False
                    if cfg.get("mountpoint"):
                        ok_m, msg_m = set_btrfs_subvolume_mountpoint(
                            sv["device"],
                            sv["path"],
                            cfg["mountpoint"],
                            mount_opts=cfg.get("mount_opts", "defaults"),
                            persist_fstab=bool(cfg.get("persist_fstab", False)),
                        )
                        msgs.append(msg_m)
                        if not ok_m:
                            all_ok = False
                    self.refresh_btrfs_tables()
                    summary = " | ".join(msgs) or "No changes selected."
                    self.set_status(f"✅ {summary}" if all_ok else f"❌ {summary}")

                self.push_screen(BtrfsEditTuneModal(target), handle_btrfs_edit)
            else:
                self.set_status("Select a Btrfs subvolume row first.")

        elif bid == "btn-btrfs-tune-sql":
            if not shutil.which("btrfs"):
                self.check_utility_dependencies("view-btrfs", silent_if_ok=False)
                return
            bst = self.query_one("#btrfs-subvols-table", DataTable)
            if bst.cursor_row is not None and 0 <= bst.cursor_row < len(self.btrfs_subvolumes):
                sv = self.btrfs_subvolumes[bst.cursor_row]
                if sv.get("error"):
                    self.set_status(f"⚠️ {sv['path']}")
                    return
                target = self._btrfs_subvol_path(sv)
                if not self._prime_sudo():
                    self.set_status("❌ sudo authentication failed; nothing was changed.")
                    return
                ok, msg = apply_btrfs_properties(target, BTRFS_TUNING_PRESETS["sql_oltp"]["props"])
                self.refresh_btrfs_tables()
                self.set_status(f"✅ SQL OLTP tuning applied to '{target}': {msg}" if ok else f"❌ {msg}")
            else:
                self.set_status("Select a Btrfs subvolume row first.")

        # --- SETTINGS ---
        elif bid == "btn-save-settings":
            self.state["discord_webhook"] = self.query_one("#cfg-webhook", Input).value.strip()
            try:
                self.state["settle_seconds"] = int(self.query_one("#cfg-settle", Input).value)
                self.state["max_wait_seconds"] = int(self.query_one("#cfg-maxwait", Input).value)
                self.state["bisync_poll_seconds"] = int(self.query_one("#cfg-bisync-poll", Input).value)
                self.state["max_concurrent_jobs"] = int(self.query_one("#cfg-jobs", Input).value)
            except ValueError:
                self.set_status("Error: Timers, poll interval, and job counts must be integers.")
                return
            self.state["auto_fix_stale_mounts"] = self.query_one("#cfg-autofix-mounts", Checkbox).value
            new_dir = os.path.expanduser(self.query_one("#cfg-scripts-dir", Input).value.strip()) or str(SCRIPTS_DIR)
            if not os.path.isabs(new_dir):
                self.set_status("Error: the sync scripts folder must be a full path (starting with /).")
                return
            try:
                Path(new_dir).mkdir(parents=True, exist_ok=True)
            except OSError as e:
                self.set_status(f"Error: can't use {new_dir}: {e.strerror or e}")
                return
            self.state["sync_scripts_dir"] = new_dir if Path(new_dir) != SCRIPTS_DIR else ""
            save_state(self.state)

            for rj in self.state.get("restic_jobs", []):
                generate_restic_backup_files(rj, self.state)
            jobs = list(self.state.get("syncs", []))
            if any(j.get("trigger") == "cron-root" for j in jobs) and not self._prime_sudo():
                jobs = [j for j in jobs if j.get("trigger") != "cron-root"]
            self._apply_sync_jobs_worker([(j, dict(j)) for j in jobs], "Settings saved; regenerated")


if __name__ == "__main__":
    app = BackupManagerApp()
    app.run()
    if getattr(app, "restart_after_exit", False):
        # Start the freshly installed version (through the bootstrap, in case it needs new packages).
        script = str(running_script_path())
        os.execv(sys.executable, [sys.executable, script, *[a for a in sys.argv[1:] if a != "--bootstrapped"]])
