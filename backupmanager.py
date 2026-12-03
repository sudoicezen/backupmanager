#!/usr/bin/env python3
import os
import shutil
import subprocess
import sys
from pathlib import Path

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
import ipaddress
import json
import re
import secrets
import shlex
import signal
import socket
import threading
import tempfile
import time
import urllib.request
from collections import deque
from contextlib import contextmanager
from datetime import datetime

from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Container, Horizontal, Vertical
from textual.coordinate import Coordinate
from textual.screen import ModalScreen
from textual.widgets import (
    Button,
    Checkbox,
    ContentSwitcher,
    DataTable,
    Footer,
    Header,
    Input,
    Label,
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
}

# --- CATEGORY & UTILITY DEFINITIONS ---
MENU_CATEGORIES: list[tuple[str, str]] = [
    ("Rclone", "cat-cloud"),
    ("SSH", "cat-ssh"),
    ("Encrypted Backups", "cat-backup"),
    ("Filesystems & Volumes", "cat-fs"),
    ("Logs & System", "cat-system"),
]

CATEGORY_UTILITIES: dict[str, list[tuple[str, str]]] = {
    "cat-cloud": [
        ("Rclone: Remotes & Discovery", "view-remotes"),
        ("Rclone: Systemd Mounts", "view-mounts"),
        ("Rclone: Real-Time Sync & Jobs", "view-syncs"),
        ("Rclone: Global Sync Settings", "view-settings"),
    ],
    "cat-ssh": [
        ("SSH: Keys, Hosts & Network Scan", "view-ssh"),
        ("SSH: Harden Remote Hosts", "view-ssh-harden"),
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
    "view-remotes": ["rclone"],
    "view-ssh": ["ssh"],
    "view-ssh-harden": ["ssh"],
    "view-mounts": ["rclone", "fuse", "systemd"],
    "view-syncs": ["rclone", "inotifywait", "flock", "curl", "coreutils", "systemd"],
    "view-settings": ["rclone", "inotifywait", "flock", "curl", "coreutils", "systemd"],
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
        "purpose": "Runs the generated rclone-sync.sh and restic-backup-*.sh scripts",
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

DEPENDENCY_BY_ID: dict[str, dict] = {d["id"]: d for d in DEPENDENCIES}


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
    if (startup or view_id in ("view-mounts", "view-syncs", "view-settings", "view-restic", "view-logs")) \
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


def get_sync_service_status() -> dict:
    installed = SYNC_SERVICE_PATH.exists()
    _, active_out = run_systemctl_user("is-active", "rclone-sync.service")
    _, enabled_out = run_systemctl_user("is-enabled", "rclone-sync.service")
    return {
        "installed": installed,
        "active": active_out or "inactive",
        "enabled": enabled_out or "disabled",
    }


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


def write_system_clipboard(text: str) -> str:
    for cmd in (
        ["wl-copy"],
        ["xclip", "-selection", "clipboard"],
        ["xsel", "--clipboard", "--input"],
        ["pbcopy"],
    ):
        if shutil.which(cmd[0]):
            try:
                subprocess.run(cmd, input=text.encode("utf-8"), check=True, timeout=1.5)
                return cmd[0]
            except Exception:
                continue
    return "OSC-52"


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

    if not mount.get("buffer_size") or mount.get("buffer_size") in ("16M", "0"):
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
    sync_units = state.get("discovered_sync_units", [])

    if not sync_units and not SYNC_SERVICE_PATH.exists():
        findings.append({
            "severity": "HIGH",
            "issue": "No rclone-sync.service systemd unit found.",
            "fix": "Generate and enable ~/.config/systemd/user/rclone-sync.service.",
        })

    for su in sync_units:
        if su.get("kill_mode") != "control-group":
            findings.append({
                "severity": "HIGH",
                "issue": f"{su['unit_name']}: KillMode is '{su.get('kill_mode')}' (child rclone workers can survive service stop/restart).",
                "fix": "Set KillMode=control-group and TimeoutStopSec=30.",
            })
        if not su.get("has_lock_cleanup"):
            findings.append({
                "severity": "MED",
                "issue": f"{su['unit_name']}: Missing ExecStartPre lock cleanup (/tmp/rclone-sync-locks).",
                "fix": "Add ExecStartPre=/bin/rm -rf /tmp/rclone-sync-locks to prevent stale flock deadlocks.",
            })
        if su.get("restart") != "always":
            findings.append({
                "severity": "MED",
                "issue": f"{su['unit_name']}: Restart policy is '{su.get('restart')}' (daemon won't auto-recover on crash).",
                "fix": "Set Restart=always and RestartSec=10.",
            })

    if SYNC_SCRIPT_PATH.exists():
        txt = SYNC_SCRIPT_PATH.read_text(errors="replace")
        if "--exclude \".sync\"" not in txt:
            findings.append({
                "severity": "HIGH",
                "issue": "rclone-sync.sh does not exclude '.sync' marker file from uploads.",
                "fix": "Add --exclude \".sync\" to BASE_RCLONE_OPTS.",
            })
        if "--rc-addr" not in txt:
            findings.append({
                "severity": "MED",
                "issue": "rclone-sync.sh lacks --rc telemetry (live speed, ETA, and % progress unavailable).",
                "fix": "Regenerate rclone-sync.sh to enable localhost --rc stats per sync worker.",
            })

    missing_markers = [
        s["source"] for s in state.get("syncs", [])
        if not Path(s["source"], ".sync").exists()
    ]
    if missing_markers:
        findings.append({
            "severity": "HIGH",
            "issue": f"{len(missing_markers)} sync source(s) are missing their .sync safety marker and will be skipped: {', '.join(missing_markers)}",
            "fix": "Create .sync marker files in valid source directories.",
        })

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


# --- FILE GENERATORS (MOUNT, SYNC & RESTIC BACKUP) ---
def generate_mount_service(mount: dict) -> Path:
    SYSTEMD_USER_DIR.mkdir(parents=True, exist_ok=True)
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

    content = f"""[Unit]
Description=Rclone Mount ({mount['name']})
After=network-online.target
Wants=network-online.target

[Service]
Type=notify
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
  --transfers {transfers}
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


def write_sync_script_only(state: dict) -> Path:
    SCRIPTS_DIR.mkdir(parents=True, exist_ok=True)
    BISYNC_STATE_DIR.mkdir(parents=True, exist_ok=True)

    mappings_lines = []
    for s in state["syncs"]:
        if s.get("label"):
            mappings_lines.append(f'    # {s["label"].replace(")", "]").replace("(", "[")}')
        mode = s.get("mode", "oneway")
        if mode not in ("oneway", "bisync", "copy"):
            mode = "oneway"
        if "," in s["dest"] and mode == "bisync":
            mode = "oneway"  # bisync works between exactly two paths
        mappings_lines.append(f'    "{_bash_dq(s["source"])}|{_bash_dq(s["dest"])}|{mode}"')
    mappings_block = "\n".join(mappings_lines)

    bisync_poll = int(state.get("bisync_poll_seconds", 900))

    script_content = f"""#!/usr/bin/env bash

# --- CONFIGURATION (Auto-generated by backupmanager) ---
DISCORD_WEBHOOK="{_bash_dq(state['discord_webhook'])}"

# Format: "Local_Source|Remote_Dest|Mode (oneway|bisync|copy)"
SYNC_MAPPINGS=(
{mappings_block}
)

LOG_DIR="{SYNC_LOGS_DIR}"
LOCK_DIR="{LOCK_DIR}"
BISYNC_STATE_DIR="{BISYNC_STATE_DIR}"
SETTLE_SECONDS={state['settle_seconds']}
MAX_WAIT_SECONDS={state['max_wait_seconds']}
MAX_CONCURRENT_JOBS={state['max_concurrent_jobs']}
BISYNC_POLL_SECONDS={bisync_poll}

mkdir -p "$LOG_DIR" "$LOCK_DIR" "$BISYNC_STATE_DIR"

log_msg() {{
    local MAIN_LOG_FILE="$LOG_DIR/sync-$(date +%Y-%m-%d).log"
    (
        flock -x 201
        echo "$(date): $1" >> "$MAIN_LOG_FILE"
    ) 201>"$LOCK_DIR/main_log.lock"
}}

append_log_file() {{
    local SRC_LOG="$1"
    local MAIN_LOG_FILE="$LOG_DIR/sync-$(date +%Y-%m-%d).log"
    (
        flock -x 201
        cat "$SRC_LOG" >> "$MAIN_LOG_FILE"
    ) 201>"$LOCK_DIR/main_log.lock"
}}

json_escape() {{
    if command -v python3 >/dev/null 2>&1; then
        printf '%s' "$1" | python3 -c 'import json,sys; print(json.dumps(sys.stdin.read())[1:-1])'
    else
        printf '%s' "$1" | sed 's/\\\\/\\\\\\\\/g; s/"/\\\\"/g' | awk '{{printf "%s\\\\n", $0}}' | sed 's/\\\\n$//'
    fi
}}

post_to_discord() {{
    local PAYLOAD="$1"
    [[ -z "$DISCORD_WEBHOOK" ]] && return

    local RESP_FILE
    RESP_FILE=$(mktemp)
    local HTTP_STATUS
    HTTP_STATUS=$(curl -s -o "$RESP_FILE" -w "%{{http_code}}" -H "Content-Type: application/json" -X POST -d "$PAYLOAD" "$DISCORD_WEBHOOK")

    if [[ "$HTTP_STATUS" != "204" && "$HTTP_STATUS" != "200" ]]; then
        log_msg "Discord webhook failed (HTTP $HTTP_STATUS): $(cat "$RESP_FILE")"
    fi
    rm -f "$RESP_FILE"
}}

send_discord_error() {{
    local SRC="$1" DST="$2" MODE="$3" CODE="$4" RUN_LOG="$5"
    local LAST_ERR
    LAST_ERR=$(grep -E "ERROR|Failed" "$RUN_LOG" | tail -n 1)
    [[ -z "$LAST_ERR" ]] && LAST_ERR="Check log file for details."
    LAST_ERR=$(json_escape "$LAST_ERR")
    local HOST=$(hostname)

    local PAYLOAD
    PAYLOAD=$(cat <<EOF
{{
  "username": "Rclone Sync Bot",
  "embeds": [{{
    "title": "⚠️ Rclone Sync Failed ($MODE) on $HOST",
    "color": 15158332,
    "fields": [
      {{ "name": "Source / Path 1", "value": "\\`$SRC\\`", "inline": false }},
      {{ "name": "Destination / Path 2", "value": "\\`$DST\\`", "inline": false }},
      {{ "name": "Exit Code", "value": "\\`$CODE\\`", "inline": true }},
      {{ "name": "Last Error", "value": "\\`\\`\\`$LAST_ERR\\`\\`\\`", "inline": false }}
    ],
    "timestamp": "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  }}]
}}
EOF
)
    post_to_discord "$PAYLOAD"
}}

send_discord_missing_marker() {{
    local SRC="$1"
    # At most one alert per source per hour, even across service restarts.
    local STAMP="$BISYNC_STATE_DIR/alerted_$(printf '%s' "$SRC" | md5sum | awk '{{print $1}}')"
    if [[ -f "$STAMP" ]] && (( $(date +%s) - $(stat -c %Y "$STAMP") < 3600 )); then
        return
    fi
    touch "$STAMP"
    local HOST=$(hostname)
    local PAYLOAD
    PAYLOAD=$(cat <<EOF
{{
  "username": "Rclone Sync Bot",
  "embeds": [{{
    "title": "🛑 Sync Aborted: Missing .sync File on $HOST",
    "color": 15105570,
    "description": "The required \\`.sync\\` marker file was not found. Syncing is paused for this directory to prevent accidental data loss or unmounted drive syncs.",
    "fields": [
      {{ "name": "Skipped Source", "value": "\\`$SRC\\`", "inline": false }}
    ],
    "timestamp": "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  }}]
}}
EOF
)
    post_to_discord "$PAYLOAD"
}}

send_discord_success() {{
    local SRC="$1" DST="$2" MODE="$3" RUN_LOG="$4"
    local TRANSFERRED_ITEMS
    TRANSFERRED_ITEMS=$(grep -E "INFO[[:space:]]+: .*: (Copied|Deleted|Moved|Updated)" "$RUN_LOG" | sed -E 's/^.*INFO[[:space:]]+: (.*): (Copied|Deleted|Moved|Updated).*$/• [\\2] \\1/')
    [[ -z "$TRANSFERRED_ITEMS" ]] && return

    local TOTAL_COUNT=$(printf '%s\\n' "$TRANSFERRED_ITEMS" | wc -l | tr -d ' ')
    local DISPLAY_LIST=$(printf '%s\\n' "$TRANSFERRED_ITEMS" | head -n 15)

    if [ "$TOTAL_COUNT" -gt 15 ]; then
        local REMAINING=$((TOTAL_COUNT - 15))
        DISPLAY_LIST="${{DISPLAY_LIST}}"$'\\n'"...and $REMAINING more file(s)."
    fi

    local SAFE_LIST=$(json_escape "$DISPLAY_LIST")
    local HOST=$(hostname)

    local PAYLOAD
    PAYLOAD=$(cat <<EOF
{{
  "username": "Rclone Sync Bot",
  "embeds": [{{
    "title": "✅ Rclone Sync Completed ($MODE) on $HOST",
    "color": 3066993,
    "fields": [
      {{ "name": "Source / Path 1", "value": "\\`$SRC\\`", "inline": false }},
      {{ "name": "Destination / Path 2", "value": "\\`$DST\\`", "inline": false }},
      {{ "name": "Transferred Files ($TOTAL_COUNT)", "value": "\\`\\`\\`$SAFE_LIST\\`\\`\\`", "inline": false }}
    ],
    "timestamp": "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  }}]
}}
EOF
)
    post_to_discord "$PAYLOAD"
}}

sync_worker() {{
    local LOCAL_PATH="$1"
    local REMOTE_PATH="$2"
    local SYNC_MODE="${{3:-oneway}}"
    local FORCE_RESYNC="${{4:-0}}"
    local PAIR_HASH=$(printf '%s|%s' "$LOCAL_PATH" "$REMOTE_PATH" | md5sum | awk '{{print $1}}')
    local PAIR_LOCK="$LOCK_DIR/sync_${{PAIR_HASH}}.lock"
    local BISYNC_MARKER="$BISYNC_STATE_DIR/bisync_${{PAIR_HASH}}.init"
    local RC_PORT=$((40000 + (16#${{PAIR_HASH:0:6}} % 20000)))

    (
        flock -n 200 || {{
            log_msg "SKIPPED $LOCAL_PATH <-> $REMOTE_PATH (Sync already in progress)"
            exit 0
        }}
        local BASE_RCLONE_OPTS=(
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
            --rc-addr="127.0.0.1:${{RC_PORT}}"
            --stats=1m
            --stats-one-line
            --log-level=INFO
        )

        local TEMP_RUN_LOG=$(mktemp)
        local EXIT_CODE=0

        if [[ "$SYNC_MODE" == "bisync" ]]; then
            local BISYNC_OPTS=(
                --conflict-resolve newer
                --conflict-loser num
                --resilient
                --recover
            )
            if [[ "$FORCE_RESYNC" == "1" || ! -f "$BISYNC_MARKER" ]]; then
                log_msg "Two-way bisync (--resync baseline) $LOCAL_PATH <-> $REMOTE_PATH (RC: 127.0.0.1:${{RC_PORT}})"
                BISYNC_OPTS+=(--resync)
            else
                log_msg "Two-way bisync $LOCAL_PATH <-> $REMOTE_PATH (RC: 127.0.0.1:${{RC_PORT}})"
            fi
            rclone bisync "$LOCAL_PATH" "$REMOTE_PATH" "${{BASE_RCLONE_OPTS[@]}}" "${{BISYNC_OPTS[@]}}" --log-file="$TEMP_RUN_LOG"
            EXIT_CODE=$?
            if [ $EXIT_CODE -eq 0 ]; then
                touch "$BISYNC_MARKER"
            fi
        elif [[ "$SYNC_MODE" == "copy" ]]; then
            log_msg "One-way copying (never deletes) $LOCAL_PATH -> $REMOTE_PATH (RC: 127.0.0.1:${{RC_PORT}})"
            rclone copy "$LOCAL_PATH" "$REMOTE_PATH" "${{BASE_RCLONE_OPTS[@]}}" --log-file="$TEMP_RUN_LOG"
            EXIT_CODE=$?
        else
            log_msg "One-way syncing $LOCAL_PATH -> $REMOTE_PATH (RC: 127.0.0.1:${{RC_PORT}})"
            rclone sync "$LOCAL_PATH" "$REMOTE_PATH" "${{BASE_RCLONE_OPTS[@]}}" --log-file="$TEMP_RUN_LOG"
            EXIT_CODE=$?
        fi

        append_log_file "$TEMP_RUN_LOG"

        if [ $EXIT_CODE -ne 0 ]; then
            log_msg "ERROR syncing ($SYNC_MODE) $LOCAL_PATH <-> $REMOTE_PATH (Exit code: $EXIT_CODE)"
            send_discord_error "$LOCAL_PATH" "$REMOTE_PATH" "$SYNC_MODE" "$EXIT_CODE" "$TEMP_RUN_LOG"
        else
            log_msg "Finished syncing ($SYNC_MODE) $LOCAL_PATH <-> $REMOTE_PATH"
            send_discord_success "$LOCAL_PATH" "$REMOTE_PATH" "$SYNC_MODE" "$TEMP_RUN_LOG"
        fi
        rm -f "$TEMP_RUN_LOG"
    ) 200>"$PAIR_LOCK"
}}

if [[ "$1" == "--once" && -n "$2" && -n "$3" ]]; then
    CLEAN_LOCAL="${{2%/}}"
    MODE_ARG="${{4:-oneway}}"
    RESYNC_ARG="${{5:-0}}"
    if [[ ! -f "$CLEAN_LOCAL/.sync" ]]; then
        log_msg "SKIPPED manual sync for $CLEAN_LOCAL - Missing .sync marker file!"
        send_discord_missing_marker "$CLEAN_LOCAL"
        exit 1
    fi
    log_msg "Manual sync triggered via TUI ($MODE_ARG): $2 <-> $3"
    IFS=',' read -ra ONCE_DESTS <<< "$3"
    if (( ${{#ONCE_DESTS[@]}} > 1 )) && [[ "$MODE_ARG" == "bisync" ]]; then
        MODE_ARG="oneway"
    fi
    for ONCE_DEST in "${{ONCE_DESTS[@]}}"; do
        sync_worker "$2" "$ONCE_DEST" "$MODE_ARG" "$RESYNC_ARG"
    done
    exit 0
fi

if (( ${{#SYNC_MAPPINGS[@]}} == 0 )); then
    log_msg "No sync mappings configured. Exiting."
    exit 0
fi

mapfile -t ALL_LOCAL_DIRS < <(
    for mapping in "${{SYNC_MAPPINGS[@]}}"; do
        echo "${{mapping%%|*}}"
    done | sort -u
)
LOCAL_DIRS=()
for D in "${{ALL_LOCAL_DIRS[@]}}"; do
    if [[ -d "$D" ]]; then
        LOCAL_DIRS+=("$D")
    else
        log_msg "WARNING: source $D does not exist (drive unmounted?) - not watching it."
    fi
done
if (( ${{#LOCAL_DIRS[@]}} == 0 )); then
    # Exiting here would make systemd restart us every 10s and re-send alerts each time.
    log_msg "No sync source directories exist. Re-checking in 5 minutes."
    sleep 300
    exit 1
fi

dispatch_syncs() {{
    local MODE_FILTER="$1"
    shift
    local CHANGED_PATHS=("$@")
    find "$LOG_DIR" -name "sync-*.log" -type f -mtime +60 -delete
    declare -A ALERTED_MISSING

    for mapping in "${{SYNC_MAPPINGS[@]}}"; do
        IFS='|' read -r LOCAL_PATH DEST_LIST SYNC_MODE <<< "$mapping"
        [[ -z "$SYNC_MODE" ]] && SYNC_MODE="oneway"
        if [[ "$MODE_FILTER" != "ALL" && "$SYNC_MODE" != "$MODE_FILTER" ]]; then
            continue
        fi
        CLEAN_LOCAL="${{LOCAL_PATH%/}}"

        if (( ${{#CHANGED_PATHS[@]}} > 0 )); then
            local MATCH_FOUND=0
            for C_PATH in "${{CHANGED_PATHS[@]}}"; do
                if [[ "$C_PATH" == "$CLEAN_LOCAL" || "$C_PATH" == "$CLEAN_LOCAL/"* ]]; then
                    MATCH_FOUND=1
                    break
                fi
            done
            (( MATCH_FOUND == 0 )) && continue
        fi

        if [[ ! -f "$CLEAN_LOCAL/.sync" ]]; then
            log_msg "SKIPPED $CLEAN_LOCAL - Missing .sync marker file!"
            if [[ -z "${{ALERTED_MISSING[$CLEAN_LOCAL]}}" ]]; then
                send_discord_missing_marker "$CLEAN_LOCAL"
                ALERTED_MISSING["$CLEAN_LOCAL"]=1
            fi
            continue
        fi

        IFS=',' read -ra DESTS <<< "$DEST_LIST"
        for REMOTE_PATH in "${{DESTS[@]}}"; do
            while (( $(jobs -rp | wc -l) >= MAX_CONCURRENT_JOBS )); do
                wait -n 2>/dev/null || sleep 1
            done
            sync_worker "$LOCAL_PATH" "$REMOTE_PATH" "$SYNC_MODE" "0" &
        done
    done
}}

dispatch_syncs "ALL"

POLL_PID=""
HAS_BISYNC=0
for mapping in "${{SYNC_MAPPINGS[@]}}"; do
    [[ "$mapping" == *"|bisync" ]] && HAS_BISYNC=1
done

if (( HAS_BISYNC == 1 && BISYNC_POLL_SECONDS > 0 )); then
    (
        while true; do
            sleep "$BISYNC_POLL_SECONDS"
            log_msg "Periodic bisync remote poll triggered (every ${{BISYNC_POLL_SECONDS}}s)..."
            dispatch_syncs "bisync"
            wait
        done
    ) &
    POLL_PID=$!
fi

cleanup_children() {{
    [[ -n "$POLL_PID" ]] && kill "$POLL_PID" 2>/dev/null
    kill $(jobs -rp) 2>/dev/null
}}
trap cleanup_children EXIT INT TERM

inotifywait -m -r -e modify,create,delete,move --format '%w%f' "${{LOCAL_DIRS[@]}}" | while read -r FIRST_CHANGED_FILE
do
    log_msg "Change detected ($FIRST_CHANGED_FILE). Waiting to settle..."
    declare -A AFFECTED_DIRS
    AFFECTED_DIRS["${{FIRST_CHANGED_FILE%/*}}"]=1

    START_TIME=$SECONDS
    while read -r -t "$SETTLE_SECONDS" NEXT_CHANGED_FILE; do
        AFFECTED_DIRS["${{NEXT_CHANGED_FILE%/*}}"]=1
        if (( SECONDS - START_TIME >= MAX_WAIT_SECONDS )); then
            log_msg "Max wait cap (${{MAX_WAIT_SECONDS}}s) reached. Forcing sync..."
            break
        fi
    done

    dispatch_syncs "ALL" "${{!AFFECTED_DIRS[@]}}"
    unset AFFECTED_DIRS
done
"""
    # Write a new file and swap it in: rewriting the file in place can corrupt a bash process
    # that is still reading it (the running sync daemon).
    tmp_path = SYNC_SCRIPT_PATH.with_name(SYNC_SCRIPT_PATH.name + ".tmp")
    tmp_path.write_text(script_content)
    tmp_path.chmod(0o755)
    os.replace(tmp_path, SYNC_SCRIPT_PATH)
    return SYNC_SCRIPT_PATH


def install_sync_user_service(state: dict, enable_now: bool = True) -> tuple[bool, str]:
    write_sync_script_only(state)
    SYSTEMD_USER_DIR.mkdir(parents=True, exist_ok=True)
    service_content = f"""[Unit]
Description=Real-time Parallel Rclone Sync Service
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
ExecStartPre=/bin/rm -rf {LOCK_DIR}
ExecStopPost=/bin/rm -rf {LOCK_DIR}
ExecStart={SYNC_SCRIPT_PATH}
Restart=always
RestartSec=10
KillMode=control-group
TimeoutStopSec=30
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=default.target
"""
    SYNC_SERVICE_PATH.write_text(service_content)
    run_systemctl_user("daemon-reload")
    if enable_now:
        ok, out = run_systemctl_user("enable", "--now", "rclone-sync.service")
        ok2, out2 = run_systemctl_user("restart", "rclone-sync.service")
        if ok and ok2:
            return True, "Installed, enabled, and started rclone-sync.service"
        return False, out2 or out
    return True, "Generated ~/.config/systemd/user/rclone-sync.service"


def remove_sync_user_service() -> tuple[bool, str]:
    run_systemctl_user("disable", "--now", "rclone-sync.service")
    if SYNC_SERVICE_PATH.exists():
        SYNC_SERVICE_PATH.unlink()
    run_systemctl_user("daemon-reload")
    run_systemctl_user("reset-failed", "rclone-sync.service")
    return True, "Disabled and removed user rclone-sync.service (rclone-sync.sh kept on disk)."


def regenerate_sync_files(state: dict, ensure_service: bool = False) -> None:
    write_sync_script_only(state)
    if ensure_service or SYNC_SERVICE_PATH.exists():
        install_sync_user_service(state, enable_now=True)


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


def generate_restic_backup_files(job: dict, state: dict) -> tuple[bool, str]:
    SCRIPTS_DIR.mkdir(parents=True, exist_ok=True)
    RESTIC_LOGS_DIR.mkdir(parents=True, exist_ok=True)
    SYSTEMD_USER_DIR.mkdir(parents=True, exist_ok=True)

    slug = job["name"]
    script_path = SCRIPTS_DIR / f"restic-backup-{slug}.sh"
    service_path = SYSTEMD_USER_DIR / f"restic-backup-{slug}.service"
    timer_path = SYSTEMD_USER_DIR / f"restic-backup-{slug}.timer"

    pass_file = job["password_file"]
    source = job["source"]
    repo = job["repo"]
    excludes = [e.strip() for e in job.get("excludes", "").split(",") if e.strip()]
    keep_daily = int(job.get("keep_daily", 7))
    keep_weekly = int(job.get("keep_weekly", 4))
    keep_monthly = int(job.get("keep_monthly", 6))
    schedule = job.get("schedule", "daily").strip()
    discord_webhook = state.get("discord_webhook", "")

    # Each line carries its own continuation so an empty list leaves no blank line
    # (a blank line would end the `restic backup` command early).
    exclude_flags = "".join(f'    --exclude "{_bash_dq(ex)}" \\\n' for ex in excludes)
    timer_wanted = bool(job.get("timer_enabled", True))
    allow_init = "0" if job.get("import_existing") else "1"

    script_content = f"""#!/usr/bin/env bash
set -o pipefail

# --- RESTIC BACKUP JOB: {slug} (Auto-generated by backupmanager) ---
export RESTIC_REPOSITORY="{_bash_dq(repo)}"
export RESTIC_PASSWORD_FILE="{_bash_dq(pass_file)}"

SOURCE_DIR="{_bash_dq(source)}"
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
      {{ "name": "Source", "value": "\\`$SOURCE_DIR\\`", "inline": false }},
      {{ "name": "Repository", "value": "\\`$RESTIC_REPOSITORY\\`", "inline": false }},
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
    log_line "SKIPPED: Another backup for '{slug}' is already running."
    exit 0
fi

find "$LOG_DIR" -name "{slug}-*.log" -type f -mtime +60 -delete

# Only initialise when restic says the repository doesn't exist (exit 10 on restic >= 0.17,
# or the "does not exist" message on older versions). Any other failure (wrong password,
# network down) must surface as an error instead of attempting 'restic init'.
REPO_CHECK=$(restic cat config 2>&1 >/dev/null)
REPO_RC=$?
if [[ $REPO_RC -ne 0 ]]; then
    if [[ $REPO_RC -eq 10 ]] || grep -qiE "does not exist|Is there a repository at the following location" <<< "$REPO_CHECK"; then
        if [[ -n "$1" || "{allow_init}" != "1" ]]; then
            echo "Repository $RESTIC_REPOSITORY has not been initialised yet (run a backup first)."
            exit 1
        fi
        log_line "Initializing new Restic repository at $RESTIC_REPOSITORY..."
        if ! restic init >>"$RUN_LOG" 2>&1; then
            LAST_ERR=$(tail -n 5 "$RUN_LOG")
            log_line "ERROR: restic init failed."
            notify_discord "⚠️ Restic Init Failed" 15158332 "$LAST_ERR"
            exit 1
        fi
    else
        log_line "ERROR: cannot open repository (exit $REPO_RC): $REPO_CHECK"
        notify_discord "⚠️ Restic Repository Unreachable" 15158332 "$REPO_CHECK"
        exit 1
    fi
fi

if [[ "$1" == "--snapshots" ]]; then
    # All snapshots, not just this job's tag, so imported repositories show their history.
    restic snapshots
    exit $?
fi

if [[ "$1" == "--restore" ]]; then
    if [[ -z "$2" || -z "$3" ]]; then
        echo "usage: $0 --restore SNAPSHOT_ID TARGET_DIR"
        exit 2
    fi
    mkdir -p "$3" || exit 1
    restic restore "$2" --target "$3"
    exit $?
fi

if [[ "$1" == "--prune-only" ]]; then
    log_line "Running manual forget & prune for '{slug}'..."
    restic forget --prune --tag "{slug}" --keep-daily "$KEEP_DAILY" --keep-weekly "$KEEP_WEEKLY" --keep-monthly "$KEEP_MONTHLY" >>"$RUN_LOG" 2>&1
    exit $?
fi

if [[ ! -d "$SOURCE_DIR" ]]; then
    log_line "ERROR: Source directory $SOURCE_DIR does not exist."
    notify_discord "⚠️ Restic Backup Failed" 15158332 "Source directory $SOURCE_DIR does not exist."
    exit 1
fi

if [[ ! -f "${{SOURCE_DIR%/}}/.sync" ]]; then
    log_line "ABORTED: Missing .sync safety marker in $SOURCE_DIR"
    notify_discord "🛑 Restic Backup Aborted (Missing .sync)" 15105570 "Missing .sync safety marker in $SOURCE_DIR"
    exit 1
fi

log_line "Starting Restic backup: $SOURCE_DIR -> $RESTIC_REPOSITORY"
restic backup "$SOURCE_DIR" \\
    --exclude ".sync" \\
{exclude_flags}    --tag "backupmanager" \\
    --tag "{slug}" >>"$RUN_LOG" 2>&1
BACKUP_RC=$?

if [[ $BACKUP_RC -ne 0 && $BACKUP_RC -ne 3 ]]; then
    LAST_ERR=$(tail -n 8 "$RUN_LOG")
    log_line "ERROR: Restic backup failed (exit code $BACKUP_RC)."
    notify_discord "⚠️ Restic Backup Failed" 15158332 "$LAST_ERR"
    exit $BACKUP_RC
fi

log_line "Applying retention policy (daily=$KEEP_DAILY, weekly=$KEEP_WEEKLY, monthly=$KEEP_MONTHLY)..."
restic forget --prune \\
    --tag "{slug}" \\
    --keep-daily "$KEEP_DAILY" \\
    --keep-weekly "$KEEP_WEEKLY" \\
    --keep-monthly "$KEEP_MONTHLY" >>"$RUN_LOG" 2>&1
PRUNE_RC=$?

SUMMARY=$(grep -E "Files:|Added to the repository:|processed" "$RUN_LOG" | tail -n 3)
[[ -z "$SUMMARY" ]] && SUMMARY="Snapshot completed (exit code $BACKUP_RC, prune code $PRUNE_RC)."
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


def _backup_script_preamble(engine_label: str, slug: str, unit_base: str, source: str,
                            target_display: str, discord_webhook: str, log_dir: Path) -> str:
    return f"""#!/usr/bin/env bash
set -o pipefail

# --- {engine_label.upper()} BACKUP JOB: {slug} (Auto-generated by backupmanager) ---
# Modes: (none)=backup+prune | --list | --restore ID TARGET_DIR | --prune-only
SOURCE_DIR="{_bash_dq(source)}"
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
    if [[ ! -d "$SOURCE_DIR" ]]; then
        log_line "ERROR: Source directory $SOURCE_DIR does not exist."
        notify_discord "⚠️ {engine_label} Backup Failed" 15158332 "Source directory $SOURCE_DIR does not exist."
        exit 1
    fi
    if [[ ! -f "${{SOURCE_DIR%/}}/.sync" ]]; then
        log_line "ABORTED: Missing .sync safety marker in $SOURCE_DIR"
        notify_discord "🛑 {engine_label} Backup Aborted (Missing .sync)" 15105570 "Missing .sync safety marker in $SOURCE_DIR"
        exit 1
    fi
}}

restore_args_or_die() {{
    if [[ -z "$1" || -z "$2" ]]; then
        echo "usage: $0 --restore ID TARGET_DIR"
        exit 2
    fi
    mkdir -p "$2" || exit 1
}}
"""


def _borg_script_body(job: dict) -> str:
    slug = job["name"]
    excludes = [e.strip() for e in job.get("excludes", "").split(",") if e.strip()]
    exclude_flags = "".join(f'    --exclude "{_bash_dq(ex)}" \\\n' for ex in excludes)
    allow_init = "0" if job.get("import_existing") else "1"
    return f"""
export BORG_REPO="{_bash_dq(job['repo'])}"
PASS_FILE="{_bash_dq(job['password_file'])}"
export BORG_PASSPHRASE="$(cat "$PASS_FILE" 2>/dev/null)"
# Never block on interactive questions inside a timer.
export BORG_RSH="ssh -o BatchMode=yes"
export BORG_RELOCATED_REPO_ACCESS_IS_OK=yes
KEEP_DAILY={int(job.get('keep_daily', 7))}
KEEP_WEEKLY={int(job.get('keep_weekly', 4))}
KEEP_MONTHLY={int(job.get('keep_monthly', 6))}
ALLOW_INIT={allow_init}

repo_ready() {{
    local OUT RC
    OUT=$(borg info "$BORG_REPO" 2>&1 >/dev/null)
    RC=$?
    [[ $RC -eq 0 ]] && return 0
    if grep -qi "does not exist" <<< "$OUT"; then
        if [[ "$1" == "init" && "$ALLOW_INIT" == "1" ]]; then
            log_line "Initializing new Borg repository at $BORG_REPO (repokey-blake2)..."
            if borg init --encryption=repokey-blake2 "$BORG_REPO" >>"$RUN_LOG" 2>&1; then
                return 0
            fi
            notify_discord "⚠️ Borg Init Failed" 15158332 "$(tail -n 5 "$RUN_LOG")"
            return 1
        fi
        echo "Borg repository $BORG_REPO does not exist (yet)."
        return 1
    fi
    log_line "ERROR: cannot open Borg repository (exit $RC): $OUT"
    notify_discord "⚠️ Borg Repository Unreachable" 15158332 "$OUT"
    return 1
}}

prune_archives() {{
    # Only this job's archives (prefix match) are pruned; others in a shared repo are untouched.
    borg prune --list --glob-archives "{slug}-*" \\
        --keep-daily "$KEEP_DAILY" --keep-weekly "$KEEP_WEEKLY" --keep-monthly "$KEEP_MONTHLY" >>"$RUN_LOG" 2>&1
    local RC=$?
    borg compact "$BORG_REPO" >>"$RUN_LOG" 2>&1
    return $RC
}}

case "$1" in
    --list)
        repo_ready || exit 1
        borg list "$BORG_REPO"
        exit $?
        ;;
    --restore)
        repo_ready || exit 1
        restore_args_or_die "$2" "$3"
        cd "$3" && borg extract --list "$BORG_REPO::$2"
        exit $?
        ;;
    --prune-only)
        repo_ready || exit 1
        log_line "Running manual prune & compact for '{slug}'..."
        prune_archives
        exit $?
        ;;
esac

require_source
repo_ready init || exit 1

log_line "Starting Borg backup: $SOURCE_DIR -> $BORG_REPO"
borg create --stats --compression zstd,6 --exclude-caches \\
    --exclude "*/.sync" \\
{exclude_flags}    "$BORG_REPO::{slug}-{{now:%Y-%m-%dT%H:%M:%S}}" "$SOURCE_DIR" >>"$RUN_LOG" 2>&1
RC=$?

# borg: 0 = ok, 1 = warning (e.g. a file changed while reading), >=2 = error
if (( RC >= 2 )); then
    LAST_ERR=$(tail -n 8 "$RUN_LOG")
    log_line "ERROR: Borg backup failed (exit code $RC)."
    notify_discord "⚠️ Borg Backup Failed" 15158332 "$LAST_ERR"
    exit $RC
fi

log_line "Applying retention (daily=$KEEP_DAILY, weekly=$KEEP_WEEKLY, monthly=$KEEP_MONTHLY)..."
prune_archives
PRUNE_RC=$?

SUMMARY=$(grep -E "Archive name:|This archive:|Number of files:" "$RUN_LOG" | tail -n 3)
[[ -z "$SUMMARY" ]] && SUMMARY="Archive created (exit $RC, prune $PRUNE_RC)."
(( RC == 1 )) && SUMMARY="$SUMMARY (with warnings — see log)"
log_line "Completed Borg backup '{slug}': $SUMMARY"
notify_discord "✅ Borg Backup Completed" 3066993 "$SUMMARY"
exit 0
"""


def _kopia_script_body(job: dict) -> str:
    slug = job["name"]
    excludes = [".sync"] + [e.strip() for e in job.get("excludes", "").split(",") if e.strip()]
    ignore_flags = " ".join(f'--add-ignore "{_bash_dq(ex)}"' for ex in excludes)
    allow_create = "0" if job.get("import_existing") else "1"
    config_path = CONFIG_DIR / "kopia" / f"{slug}.config"
    return f"""
export KOPIA_CONFIG_PATH="{_bash_dq(str(config_path))}"
export KOPIA_CHECK_FOR_UPDATES=false
PASS_FILE="{_bash_dq(job['password_file'])}"
export KOPIA_PASSWORD="$(cat "$PASS_FILE" 2>/dev/null)"
REPO_SPEC="{_bash_dq(job['repo'])}"
ALLOW_CREATE={allow_create}
mkdir -p "$(dirname "$KOPIA_CONFIG_PATH")"

if [[ "$REPO_SPEC" == rclone:* ]]; then
    REPO_ARGS=(rclone --remote-path="${{REPO_SPEC#rclone:}}")
else
    REPO_ARGS=(filesystem --path="$REPO_SPEC")
fi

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
        echo "Kopia repository at $REPO_SPEC is not initialised."
        return 1
    fi
    log_line "ERROR: cannot connect to Kopia repository: $OUT"
    notify_discord "⚠️ Kopia Repository Unreachable" 15158332 "$OUT"
    return 1
}}

case "$1" in
    --list)
        repo_ready || exit 1
        kopia snapshot list --all --json
        exit $?
        ;;
    --restore)
        repo_ready || exit 1
        restore_args_or_die "$2" "$3"
        kopia snapshot restore "$2" "$3"
        exit $?
        ;;
    --prune-only)
        repo_ready || exit 1
        log_line "Expiring snapshots per policy & running maintenance for '{slug}'..."
        kopia snapshot expire "$SOURCE_DIR" --delete >>"$RUN_LOG" 2>&1
        RC=$?
        kopia maintenance run >>"$RUN_LOG" 2>&1
        exit $RC
        ;;
esac

require_source
repo_ready create || exit 1

kopia policy set "$SOURCE_DIR" --keep-latest 1 --keep-hourly 0 \\
    --keep-daily {int(job.get('keep_daily', 7))} --keep-weekly {int(job.get('keep_weekly', 4))} \\
    --keep-monthly {int(job.get('keep_monthly', 6))} --keep-annual 0 --clear-ignore >>"$RUN_LOG" 2>&1
kopia policy set "$SOURCE_DIR" {ignore_flags} >>"$RUN_LOG" 2>&1

log_line "Starting Kopia snapshot: $SOURCE_DIR -> $REPO_SPEC"
kopia snapshot create "$SOURCE_DIR" >>"$RUN_LOG" 2>&1
RC=$?
if [[ $RC -ne 0 ]]; then
    LAST_ERR=$(tail -n 8 "$RUN_LOG")
    log_line "ERROR: Kopia snapshot failed (exit code $RC)."
    notify_discord "⚠️ Kopia Backup Failed" 15158332 "$LAST_ERR"
    exit $RC
fi

SUMMARY=$(grep -iE "Created snapshot|files|uploaded" "$RUN_LOG" | tail -n 3)
[[ -z "$SUMMARY" ]] && SUMMARY="Snapshot created."
log_line "Completed Kopia backup '{slug}': $SUMMARY"
notify_discord "✅ Kopia Backup Completed" 3066993 "$SUMMARY"
exit 0
"""


def _tar_script_body(job: dict) -> str:
    slug = job["name"]
    comp = job.get("compression", "zstd")
    ext, comp_cmd, _ = TAR_COMPRESSION.get(comp, TAR_COMPRESSION["zstd"])
    encrypt = bool(job.get("encrypt"))
    full_ext = f".tar{ext}{'.gpg' if encrypt else ''}"
    excludes = [e.strip() for e in job.get("excludes", "").split(",") if e.strip()]
    exclude_flags = " ".join(f'--exclude="{_bash_dq(ex)}"' for ex in excludes)
    slug_re = slug.replace(".", "[.]")
    return f"""
DEST="{_bash_dq(job['repo'])}"
KEEP_LAST={max(1, int(job.get('keep_last', 5)))}
EXT="{full_ext}"
COMPRESS_CMD="{comp_cmd}"
ENCRYPT={1 if encrypt else 0}
PASS_FILE="{_bash_dq(job.get('password_file', ''))}"
NAME_PATTERN='^{slug_re}-[0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}}_[0-9]{{2}}-[0-9]{{2}}-[0-9]{{2}}[.](tar|tgz)'

is_remote() {{ [[ "$DEST" != /* && "$DEST" == *:* ]]; }}
dest_path() {{
    if [[ "$DEST" == *: ]]; then echo "$DEST$1"; else echo "${{DEST%/}}/$1"; fi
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
prune_archives() {{
    local ALL N A
    mapfile -t ALL < <(list_archives)
    N=${{#ALL[@]}}
    if (( N > KEEP_LAST )); then
        for A in "${{ALL[@]:0:N-KEEP_LAST}}"; do
            log_line "Removing old archive $A"
            if is_remote; then rclone deletefile "$(dest_path "$A")" >>"$RUN_LOG" 2>&1; else rm -f "$(dest_path "$A")"; fi
        done
    fi
}}

case "$1" in
    --list)
        list_archives
        exit 0
        ;;
    --restore)
        restore_args_or_die "$2" "$3"
        fetch_archive "$2" | decrypt_stream "$2" | $(decompressor "$2") | tar -x -C "$3"
        exit $?
        ;;
    --prune-only)
        prune_archives
        exit 0
        ;;
esac

require_source
NAME="{slug}-$(date +%Y-%m-%d_%H-%M-%S)$EXT"
PARENT=$(dirname "${{SOURCE_DIR%/}}")
BASE=$(basename "${{SOURCE_DIR%/}}")
TARGET=$(dest_path "$NAME")
TAR_ERR=$(mktemp)
log_line "Starting tar backup: $SOURCE_DIR -> $TARGET"

if is_remote; then
    tar -C "$PARENT" --exclude="$BASE/.sync" {exclude_flags} -cf - "$BASE" 2>"$TAR_ERR" \\
        | $COMPRESS_CMD | encrypt_stream | rclone rcat "$TARGET" 2>>"$RUN_LOG"
    RCS=("${{PIPESTATUS[@]}}")
else
    mkdir -p "$DEST"
    tar -C "$PARENT" --exclude="$BASE/.sync" {exclude_flags} -cf - "$BASE" 2>"$TAR_ERR" \\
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
    LAST_ERR=$(tail -n 8 "$RUN_LOG")
    log_line "ERROR: tar backup failed (exit codes: ${{RCS[*]}})."
    notify_discord "⚠️ Tar Backup Failed" 15158332 "$LAST_ERR"
    exit 1
fi
is_remote || mv "$TARGET.partial" "$TARGET"

SUMMARY="Created $NAME"
(( TAR_RC == 1 )) && SUMMARY="$SUMMARY (some files changed while archiving)"
prune_archives
log_line "Completed tar backup '{slug}': $SUMMARY"
notify_discord "✅ Tar Backup Completed" 3066993 "$SUMMARY"
exit 0
"""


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
        label, slug, unit_base, job["source"], job["repo"], state.get("discord_webhook", ""), log_dir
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
    if opts.get("password") == "no":
        lines += ["PubkeyAuthentication yes", "PasswordAuthentication no", "KbdInteractiveAuthentication no"]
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
    return "\n".join(lines) + "\n", notes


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
    return not (opts.get("password") == "no" or opts.get("root") in ("prohibit-password", "no")
                or opts.get("ip_mode", "none") != "none"
                or opts.get("allow_users") or opts.get("deny_users")
                or opts.get("deny_nets") or opts.get("max_tries") or opts.get("grace") or opts.get("no_x11"))


def parse_harden_status(text: str) -> dict:
    st: dict = {"openssh": "", "client_ip": "", "dropin": False, "include": None, "effective": {},
                "dropin_lines": [], "errors": [], "notes": [], "applied": False, "rollback": "", "removed": ""}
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

            yield Checkbox("Persist mount entry in /etc/fstab (creates backup /etc/fstab.bak.backupmanager)", value=False, id="bt-fstab")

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
                    yield Label(f"\n[bold]Sync Mappings in rclone-sync.sh ({len(self.syncs)}):[/bold]")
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


class EnableSyncServicePromptModal(ModalScreen[bool]):
    def compose(self) -> ComposeResult:
        with Container(id="modal-box"):
            yield Label("⚙️ Enable User Systemd Service for Sync Script?", classes="modal-title")
            yield Label(
                "Your sync script (`~/scripts/rclone-sync.sh`) has been updated, "
                "but `rclone-sync.service` is not currently installed as a user systemd service.\n\n"
                "Would you like to install, enable, and start `~/.config/systemd/user/rclone-sync.service` "
                "so real-time file watching & remote polling run automatically in the background?"
            )
            with Horizontal(classes="modal-buttons"):
                yield Button("Yes, Enable User Service", variant="success", id="yes")
                yield Button("No, Keep Script Only", id="no")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "yes")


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

            yield Label("Local Source Directory to Back Up:")
            yield Input(value=j.get("source", ""), placeholder="/home/user/documents", id="r-src")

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
            yield Checkbox("Ensure .sync safety marker exists in source folder", value=True, id="r-marker")

            with Horizontal(classes="modal-buttons"):
                yield Button("Save & Initialize Backup Job", variant="success", id="save")
                yield Button("Cancel", id="cancel")

    def on_select_changed(self, event: Select.Changed) -> None:
        if event.select.id == "r-sched-preset" and event.value != Select.BLANK:
            val = str(event.value)
            if val != "CUSTOM":
                self.query_one("#r-sched-custom", Input).value = val

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "cancel":
            self.dismiss(None)
            return

        name = self.query_one("#r-name", Input).value.strip().replace(" ", "-")
        source = os.path.expanduser(self.query_one("#r-src", Input).value.strip())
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
                    yield Button("Copy Command(s)", id="copy-cmd")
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
            self.app.copy_to_clipboard(text)
            backend = write_system_clipboard(text)
            self.app.notify(f"Copied to clipboard (via {backend}).", timeout=4)
        elif event.button.id == "install":
            self.dismiss([*self.install_prefix, *self.packages])
        else:
            self.dismiss(None)


class MountEditorModal(ModalScreen[dict | None]):
    def __init__(self, existing: dict | None = None):
        super().__init__()
        self.existing = existing
        self.findings = audit_mount_config(existing) if existing else []

    def compose(self) -> ComposeResult:
        m = self.existing or {}
        title = (
            f"Edit & Optimize Mount: {m.get('unit_name', m.get('name'))}"
            if self.existing
            else "Create Rclone Mount Service"
        )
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

            yield Label("\nService Slug (e.g. myremote):")
            yield Input(value=m.get("name", ""), placeholder="myremote", id="m-name", disabled=bool(self.existing))
            yield Label("Rclone Remote & Subpath (e.g. myremote:):")
            yield Input(value=m.get("remote", ""), placeholder="myremote:", id="m-remote")
            yield Label("Local Mount Point:")
            yield Input(value=m.get("mount_point", str(HOME / "mounts" / "remote")), id="m-path")

            with Horizontal(classes="form-row"):
                with Vertical(classes="form-col"):
                    yield Label("VFS Cache Mode (full/writes/minimal/off):")
                    yield Input(value=m.get("vfs_cache_mode", "full"), id="m-vfsmode")
                with Vertical(classes="form-col"):
                    yield Label("VFS Max Cache Size (e.g. 10G):")
                    yield Input(value=m.get("cache_size", "10G"), id="m-cache")

            with Horizontal(classes="form-row"):
                with Vertical(classes="form-col"):
                    yield Label("Dir Cache Time (e.g. 60s):")
                    yield Input(value=m.get("dir_cache_time", "60s"), id="m-dircache")
                with Vertical(classes="form-col"):
                    yield Label("Poll Interval (e.g. 30s):")
                    yield Input(value=m.get("poll_interval", "30s"), id="m-poll")

            with Horizontal(classes="form-row"):
                with Vertical(classes="form-col"):
                    yield Label("Buffer Size (e.g. 64M):")
                    yield Input(value=m.get("buffer_size", "64M"), id="m-buffer")
                with Vertical(classes="form-col"):
                    yield Label("VFS Read Ahead (e.g. 128M):")
                    yield Input(value=m.get("read_ahead", "128M"), id="m-readahead")

            yield Checkbox("Enable & Start/Restart systemd user service immediately", value=True, id="m-enable")

            with Horizontal(classes="modal-buttons"):
                yield Button("Save Mount Service", variant="primary", id="save")
                yield Button("Cancel", id="cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "cancel":
            self.dismiss(None)
            return

        if event.button.id == "apply-fixes":
            self.query_one("#m-vfsmode", Input).value = "full"
            if not self.query_one("#m-cache", Input).value.strip():
                self.query_one("#m-cache", Input).value = "10G"
            if not self.query_one("#m-dircache", Input).value.strip():
                self.query_one("#m-dircache", Input).value = "60s"
            if not self.query_one("#m-poll", Input).value.strip():
                self.query_one("#m-poll", Input).value = "30s"
            if self.query_one("#m-buffer", Input).value.strip() in ("", "16M", "0"):
                self.query_one("#m-buffer", Input).value = "64M"
            if self.query_one("#m-readahead", Input).value.strip() in ("", "0"):
                self.query_one("#m-readahead", Input).value = "128M"
            self.query_one("#m-enable", Checkbox).value = True
            event.button.label = "✔ Fixes Populated — Click 'Save Mount Service'"
            event.button.disabled = True
            return

        name = self.query_one("#m-name", Input).value.strip().replace(" ", "-")
        remote = self.query_one("#m-remote", Input).value.strip()
        path = os.path.expanduser(self.query_one("#m-path", Input).value.strip())
        vfs_mode = self.query_one("#m-vfsmode", Input).value.strip() or "full"
        cache = self.query_one("#m-cache", Input).value.strip() or "10G"
        dir_cache = self.query_one("#m-dircache", Input).value.strip() or "60s"
        poll_interval = self.query_one("#m-poll", Input).value.strip() or "30s"
        buffer_size = self.query_one("#m-buffer", Input).value.strip() or "64M"
        read_ahead = self.query_one("#m-readahead", Input).value.strip() or "128M"
        enable = self.query_one("#m-enable", Checkbox).value

        if name and remote and path:
            self.dismiss({
                "name": name,
                "remote": remote,
                "mount_point": path,
                "vfs_cache_mode": vfs_mode,
                "cache_size": cache,
                "cache_age": (self.existing or {}).get("cache_age", "48h"),
                "dir_cache_time": dir_cache,
                "poll_interval": poll_interval,
                "buffer_size": buffer_size,
                "read_ahead": read_ahead,
                "transfers": (self.existing or {}).get("transfers", "8"),
                "fast_list": False,
                "unit_type": "notify",
                "has_lazy_unmount": True,
                "has_pre_unmount": True,
                "has_mkdir_pre": True,
                "restart_policy": "on-failure",
                "scope": "user",
                "enable": enable,
            })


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


class AddSyncModal(ModalScreen[dict | None]):
    def __init__(self, existing: dict | None = None):
        super().__init__()
        self.existing = existing

    def compose(self) -> ComposeResult:
        s = self.existing or {}
        current_mode = s.get("mode", "oneway")
        if current_mode not in ("oneway", "bisync", "copy"):
            current_mode = "oneway"
        with Container(id="modal-box"):
            yield Label("Edit Sync Mapping" if self.existing else "Add Sync Mapping", classes="modal-title")
            yield Label("Description / Label (optional):")
            yield Input(value=s.get("label", ""), placeholder="photos to myremote", id="s-label")
            yield Label("Sync Direction / Mode:")
            yield Select(
                [
                    ("One-Way Sync (rclone sync — Local → Dest)", "oneway"),
                    ("Two-Way Sync (rclone bisync — Bidirectional ↔)", "bisync"),
                    ("Copy (rclone copy — Local → Dest, never deletes at Dest)", "copy"),
                ],
                value=current_mode,
                allow_blank=False,
                id="s-mode",
            )
            yield Label("Local Source Directory (Path 1):")
            yield Input(value=s.get("source", ""), placeholder="/home/user/data/library", id="s-src")
            yield Label("Destination (Path 2 — Rclone remote:path OR local path):")
            yield Input(value=s.get("dest", ""), placeholder="myremote:pictures", id="s-dst")
            yield Label(
                "[dim]Note: Two-way bisync runs an automatic --resync baseline on first run, "
                "uses --conflict-resolve newer, and polls remotely per Global Sync Settings.[/dim]"
            )
            yield Checkbox("Ensure .sync safety marker exists in source folder", value=True, id="s-marker")
            with Horizontal(classes="modal-buttons"):
                yield Button("Save Sync Pair", variant="primary", id="save")
                yield Button("Cancel", id="cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "cancel":
            self.dismiss(None)
            return
        label = self.query_one("#s-label", Input).value.strip()
        mode_sel = self.query_one("#s-mode", Select)
        mode = str(mode_sel.value) if mode_sel.value != Select.BLANK else "oneway"
        src = os.path.expanduser(self.query_one("#s-src", Input).value.strip())
        dst = self.query_one("#s-dst", Input).value.strip()
        if ":" not in dst:
            dst = os.path.expanduser(dst)
        if "," in dst and mode == "bisync":
            mode = "oneway"
        marker = self.query_one("#s-marker", Checkbox).value
        if src and dst:
            self.dismiss({
                "label": label,
                "source": src,
                "dest": dst,
                "mode": mode,
                "create_marker": marker,
            })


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
            yield Checkbox("Also save as a real-time Copy mapping (local source only — keeps copying new changes)",
                           value=False, id="cp-save")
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

    def __init__(self, source: str, source_label: str, start: str = ""):
        super().__init__()
        self.source = source
        self.source_label = source_label
        self.local = source == LOCAL_SOURCE
        self.current = (os.path.expanduser(start) if start else str(HOME)) if self.local else start.strip("/")
        self.folders: list[str] = []

    def _shown(self, path: str) -> str:
        return path if self.local else source_location(self.source, path)

    def _child(self, name: str) -> str:
        return os.path.join(self.current, name) if self.local else "/".join(p for p in (self.current, name) if p)

    def _parent(self) -> str:
        if self.local:
            return str(Path(self.current).parent)
        return self.current.rpartition("/")[0]

    def compose(self) -> ComposeResult:
        with Container(id="modal-box-wide"):
            yield Label(f"📂 Choose a Folder to Scan — {self.source_label}", classes="modal-title")
            yield Label("", id="fb-current")
            with Horizontal(classes="toolbar"):
                yield Button("⬆ Up", id="fb-up")
                yield Input(placeholder="Type a folder path and press Enter to jump there", id="fb-input")
            yield Label("", id="fb-status")
            yield DataTable(id="fb-table")
            with Horizontal(classes="modal-buttons"):
                yield Button("Select This Folder", variant="success", id="fb-select")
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
        self._list_worker(path)

    @work(thread=True, exclusive=True)
    def _list_worker(self, path: str) -> None:
        folders, err = list_subfolders(self.source, path)
        self.app.call_from_thread(self._show, path, folders, err)

    def _show(self, path: str, folders: list[str], err: str) -> None:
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
            status.update("[dim]No subfolders here. 'Select This Folder' scans this one.[/dim]")
        else:
            status.update(f"{len(folders)} folder(s). Enter/click opens one; 'Select This Folder' picks the current one.")
        t.focus()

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
            self._load(self._parent())
        elif event.button.id == "fb-select":
            self.dismiss(self.current)
        elif event.button.id == "fb-cancel":
            self.dismiss(None)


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
                elif kind == "checkbox":
                    yield Checkbox(f["label"], value=bool(f.get("value")), id=f"f-{f['id']}")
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
        if event.button.id != "form-ok":
            return
        values: dict = {}
        for f in self.fields:
            if f["kind"] not in ("input", "select", "checkbox"):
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
        if self.validate:
            err = self.validate(values)
            if err:
                self.app.notify(err, severity="error", timeout=8)
                return
        self.dismiss(values)


# --- MAIN TUI APP ---
class BackupManagerApp(App):
    TITLE = "Backup Manager"
    SUB_TITLE = "rclone · restic · borg · kopia · snapshots"
    CSS = """
    ModalScreen {
        align: center middle;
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
    #nav-cat-select {
        width: 28;
        margin-right: 1;
    }
    #nav-tool-select {
        width: 38;
        margin-right: 1;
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
        self.current_view: str = "view-remotes"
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
            yield Label("Category:", classes="inline-chk")
            yield Select(
                MENU_CATEGORIES,
                value="cat-cloud",
                allow_blank=False,
                id="nav-cat-select",
            )
            yield Label("Utility:", classes="inline-chk")
            yield Select(
                CATEGORY_UTILITIES["cat-cloud"],
                value="view-remotes",
                allow_blank=False,
                id="nav-tool-select",
            )
            yield Button("Checking dependencies…", id="btn-check-current-deps")

        with ContentSwitcher(initial="view-remotes", id="content-switcher"):
            with Vertical(id="view-remotes", classes="view-pane"):
                with Horizontal(classes="toolbar"):
                    yield Button("Launch 'rclone config' Wizard", variant="primary", id="btn-rclone-config")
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
                    yield Button("+ Add Pair", variant="success", id="btn-add-sync")
                    yield Button("Edit Pair", variant="primary", id="btn-edit-sync")
                    yield Button("- Remove Pair", variant="error", id="btn-del-sync")
                    yield Button("Audit & Optimize Syncs", variant="warning", id="btn-audit-sync")
                    yield Button("Sync Selected Now", variant="primary", id="btn-sync-now")
                    yield Button("Force Bisync --resync", variant="warning", id="btn-bisync-resync")
                    yield Button("Restart Sync Daemon", variant="primary", id="btn-restart-sync")
                with Horizontal(classes="toolbar"):
                    yield Label("Sync User Service: checking...", id="sync-svc-status-label")
                    yield Button("Install / Enable User Service", variant="success", id="btn-enable-sync-svc")
                    yield Button("Disable / Remove User Service", variant="error", id="btn-disable-sync-svc")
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
                yield Label("Settle Seconds (debounce delay after local file change):")
                yield Input(value=str(self.state["settle_seconds"]), id="cfg-settle")
                yield Label("Max Wait Seconds (force sync cap during continuous edits):")
                yield Input(value=str(self.state["max_wait_seconds"]), id="cfg-maxwait")
                yield Label("Two-Way Bisync Remote Poll Interval Seconds (e.g. 900 = 15m, 0 = disabled):")
                yield Input(value=str(self.state.get("bisync_poll_seconds", 900)), id="cfg-bisync-poll")
                yield Label("Max Concurrent Rclone Jobs:")
                yield Input(value=str(self.state["max_concurrent_jobs"]), id="cfg-jobs")
                yield Checkbox(
                    "Automatically fix stale/blocking user mounts on TUI startup",
                    value=bool(self.state.get("auto_fix_stale_mounts", True)),
                    id="cfg-autofix-mounts",
                )
                yield Checkbox(
                    "Run rclone-sync.sh as an enabled user systemd service (rclone-sync.service)",
                    value=SYNC_SERVICE_PATH.exists(),
                    id="cfg-enable-sync-service",
                )
                yield Button("Save & Regenerate Sync Script", variant="primary", id="btn-save-settings")

            with Vertical(id="view-restic", classes="view-pane"):
                with Horizontal(classes="toolbar"):
                    yield Button("+ Add Restic Backup Job", variant="success", id="btn-add-restic")
                    yield Button("Edit Selected Job", variant="primary", id="btn-edit-restic")
                    yield Button("Backup Now", variant="success", id="btn-run-restic")
                    yield Button("View Snapshots", variant="primary", id="btn-snap-restic")
                    yield Button("Prune Now", variant="warning", id="btn-prune-restic")
                    yield Button("Restore…", variant="warning", id="btn-restic-restore")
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
            yield from self._compose_extra_panes()

            with Vertical(id="view-logs", classes="view-pane"):
                with Horizontal(classes="toolbar"):
                    yield Select(
                        [("All Rclone & Backup Services", "ALL"), ("rclone-sync.service", "rclone-sync.service")],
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
        st.add_columns("Label", "Mode", "Local Source", "Destination", ".sync Marker")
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
        self._focus_view_table("view-remotes")
        # Startup + per-page dependency scans feed the top-bar indicator (no pop-ups).
        self.update_dependency_indicator("view-remotes")
        self.set_interval(0.6, self._flash_dependency_indicator)
        self.set_interval(0.25, self._flush_log_entries)
        self._start_freeze_watchdog()
        self._upgrade_old_sync_script()

    def _upgrade_old_sync_script(self) -> None:
        """Older generated scripts logged rclone stats every second, flooding the log viewer."""
        try:
            text = SYNC_SCRIPT_PATH.read_text(errors="replace") if SYNC_SCRIPT_PATH.exists() else ""
        except OSError:
            return
        if ("Auto-generated by rclone-tui" in text or "Auto-generated by backupmanager" in text) \
                and "--stats=1s" in text:
            write_sync_script_only(self.state)
            self.set_status("🔧 Updated rclone-sync.sh (quieter progress logging). Use 'Restart Sync Daemon' "
                            "on the Syncs page to apply it now.")

    def _tick_active_jobs(self) -> None:
        # The /proc walk + per-job RC HTTP calls block the UI; only do it when visible.
        if self.current_view == "view-syncs":
            self.refresh_active_jobs_table()

    def _switch_to_view(self, view_id: str) -> None:
        if view_id not in VIEW_TO_CATEGORY:
            return
        self.current_view = view_id
        self.query_one("#content-switcher", ContentSwitcher).current = view_id

        cat_id = VIEW_TO_CATEGORY[view_id]
        cat_sel = self.query_one("#nav-cat-select", Select)
        tool_sel = self.query_one("#nav-tool-select", Select)
        # Programmatic changes must not re-trigger on_select_changed: set_options() on a
        # non-blank Select resets its value to the first option, which posted a Changed
        # event that could bounce the user back to the category's first utility.
        with self.prevent(Select.Changed):
            if cat_sel.value != cat_id:
                cat_sel.value = cat_id
            tool_sel.set_options(CATEGORY_UTILITIES[cat_id])
            if tool_sel.value != view_id:
                tool_sel.value = view_id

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
        backend = write_system_clipboard(text)
        line_count = len(text.splitlines())
        self.set_status(f"📋 Copied {label} ({line_count} line(s)) to clipboard via {backend}.")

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
        try:
            row_vals = event.data_table.get_row(event.row_key)
            row_text = " | ".join(str(v) for v in row_vals)
            self._copy_text_with_feedback(row_text, "selected table row")
        except Exception:
            pass

    def _deps_for_view(self, view_id: str) -> list[str]:
        deps = list(VIEW_TO_DEPS.get(view_id, []))
        if not self.state.get("discord_webhook"):
            deps = [d for d in deps if d != "curl"]  # only used for Discord notifications
        if view_id == "view-restic":
            # A restic repo on an rclone remote or sftp needs those tools too.
            for rj in self.state.get("restic_jobs", []):
                repo = rj.get("repo", "")
                if repo.startswith("rclone:") and "rclone" not in deps:
                    deps.append("rclone")
                if repo.startswith("sftp:") and "ssh" not in deps:
                    deps.append("ssh")
        engine = next((e for e, cfg in BACKUP_ENGINES.items() if cfg["view"] == view_id), None)
        if engine:
            for j in self.state.get("backup_jobs", []):
                if j.get("engine") != engine:
                    continue
                repo = j.get("repo", "")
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
                    continue
                dest_parts = [d.strip() for d in s.get("dest", "").split(",") if d.strip()]
                remaining_dests = [d for d in dest_parts if not _spec_uses_remote(d, prefix)]
                if len(remaining_dests) < len(dest_parts):
                    removed_syncs += 1
                    if remaining_dests:
                        updated_syncs.append({**s, "dest": ",".join(remaining_dests)})
                else:
                    updated_syncs.append(s)

            if removed_syncs > 0:
                self.state["syncs"] = updated_syncs
                regenerate_sync_files(self.state)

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

    def _offer_enable_sync_service_if_missing(self, base_status: str) -> None:
        if SYNC_SERVICE_PATH.exists():
            self.set_status(base_status)
            return

        def handle_service_choice(should_enable: bool) -> None:
            if should_enable:
                ok, msg = install_sync_user_service(self.state, enable_now=True)
                self.refresh_all()
                if self.log_streaming:
                    self.restart_log_stream()
                self.set_status(f"✅ {msg}" if ok else f"⚠️ {msg}")
            else:
                self.set_status(f"{base_status} (Service not enabled; run ~/scripts/rclone-sync.sh manually or enable anytime.)")

        self.push_screen(EnableSyncServicePromptModal(), handle_service_choice)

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
            ("rclone-sync.service", "rclone-sync.service"),
        ]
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
            mt.add_row(svc, m["remote"], m["mount_point"], vfs_summary, health_str, status_str)

        st = self.query_one("#syncs-table", DataTable)
        st.clear()
        for s in self.state["syncs"]:
            marker_exists = Path(s["source"], ".sync").exists()
            mode_label = {"bisync": "↔ Two-Way (bisync)", "copy": "⇢ Copy (no deletes)"}.get(
                s.get("mode"), "→ One-Way (sync)")
            st.add_row(
                s.get("label", "-"),
                mode_label,
                s["source"],
                s["dest"],
                "✅ Present" if marker_exists else "❌ Missing",
            )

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
            rst.add_row(
                rj["name"],
                rj["source"],
                rj["repo"],
                rj.get("schedule", "manual"),
                ret_str,
                status_str,
            )

        svc_info = get_sync_service_status()
        svc_label = self.query_one("#sync-svc-status-label", Label)
        if svc_info["installed"]:
            icon = "●" if svc_info["active"] == "active" else "○"
            svc_label.update(
                f"User Systemd Service (rclone-sync.service): {icon} {svc_info['active']} ({svc_info['enabled']})"
            )
        else:
            svc_label.update("User Systemd Service (rclone-sync.service): ○ Not installed (script-only mode)")

        self.query_one("#cfg-webhook", Input).value = self.state.get("discord_webhook", "")
        self.query_one("#cfg-settle", Input).value = str(self.state.get("settle_seconds", 30))
        self.query_one("#cfg-maxwait", Input).value = str(self.state.get("max_wait_seconds", 300))
        self.query_one("#cfg-bisync-poll", Input).value = str(self.state.get("bisync_poll_seconds", 900))
        self.query_one("#cfg-jobs", Input).value = str(self.state.get("max_concurrent_jobs", 4))
        self.query_one("#cfg-autofix-mounts", Checkbox).value = bool(
            self.state.get("auto_fix_stale_mounts", True)
        )
        self.query_one("#cfg-enable-sync-service", Checkbox).value = svc_info["installed"]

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
    @work
    async def trigger_manual_sync(
        self, source: str, dest: str, mode: str = "oneway", force_resync: bool = False
    ) -> None:
        if not SYNC_SCRIPT_PATH.exists():
            write_sync_script_only(self.state)

        arrow = "<->" if mode == "bisync" else "->"
        resync_flag = "1" if force_resync else "0"
        label = "Bisync --resync" if force_resync else f"Sync ({mode})"
        self.set_status(f"{label} running: {source} {arrow} {dest} ...")
        try:
            proc = await asyncio.create_subprocess_exec(
                str(SYNC_SCRIPT_PATH),
                "--once",
                source,
                dest,
                mode,
                resync_flag,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            _, stderr = await proc.communicate()
            self.refresh_active_jobs_table()
            if proc.returncode == 0:
                self.set_status(f"✅ {label} finished: {source} {arrow} {dest}")
            else:
                err_detail = stderr.decode("utf-8", errors="replace").strip()
                self.set_status(
                    f"❌ {label} exited ({proc.returncode}): {err_detail or 'See Live Logs'}"
                )
        except Exception as e:
            self.set_status(f"❌ Error launching manual sync: {e}")

    @work
    async def run_restic_action_worker(self, job: dict, mode: str = "backup") -> None:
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
            cmd.extend(["-u", "rclone-sync.service"])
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
        if event.select.id == "nav-cat-select":
            cat_id = str(event.value)
            opts = CATEGORY_UTILITIES.get(cat_id, [])
            if opts:
                self._switch_to_view(opts[0][1])
        elif event.select.id == "nav-tool-select":
            self._switch_to_view(str(event.value))
        elif event.select.id == "disc-remote":
            self._on_discovery_source_changed(str(event.value))
        elif event.select.id == "log-unit-select":
            new_val = str(event.value)
            if new_val != self.selected_log_unit:
                self.selected_log_unit = new_val
                if self.log_streaming:
                    self.restart_log_stream()

    def on_checkbox_changed(self, event: Checkbox.Changed) -> None:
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
            run_systemctl_user("enable", "--now", unit_path.name)
            run_systemctl_user("restart", unit_path.name)
        self.refresh_all()
        if self.selected_log_unit == "ALL" and self.log_streaming:
            self.restart_log_stream()
        extra = f" ({'; '.join(notes)})" if notes else ""
        self.set_status(f"✅ Saved & applied {unit_path.name}{extra}")

    def _commit_restic_entry(self, res: dict) -> None:
        if not shutil.which("restic"):
            self.check_utility_dependencies("view-restic", silent_if_ok=False)

        src_path = Path(res["source"])
        src_path.mkdir(parents=True, exist_ok=True)
        if res.get("create_marker", True):
            (src_path / ".sync").touch(exist_ok=True)

        pass_path = ensure_restic_password_file(
            res["name"],
            custom_pass_file=res.get("custom_pass_file", ""),
            raw_password=res.get("raw_pass", ""),
            generate_if_missing=not res.get("import_existing"),
        )
        job_entry = {
            "name": res["name"],
            "source": res["source"],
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
        ("btn-ssh-", "view-ssh"),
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
        cols = {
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
        if view_id in ("view-ssh", "view-ssh-harden"):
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

    def _handle_extra_button(self, bid: str) -> bool:
        if self._handle_ssh_button(bid):
            return True
        if self._handle_engine_button(bid):
            return True
        handlers = {
            "btn-restic-restore": self._restic_restore_selected,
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
                t.add_row(j["name"], j["source"], j["repo"], j.get("schedule", "manual"), ret,
                          timer_status_label(tstat, j.get("schedule", "manual")))

    def _backup_job_fields(self, engine: str, j: dict, editing: bool) -> list[dict]:
        eng = BACKUP_ENGINES[engine]
        cur_sched = j.get("schedule", "*-*-* 02:00:00")
        preset_values = {v for _, v in SCHEDULE_PRESETS if v != "CUSTOM"}
        fields: list[dict] = [
            {"kind": "note", "value": f"[dim]{eng['blurb']}[/dim]"},
            {"kind": "input", "id": "name", "label": "Job Slug (letters, digits, - _ .):",
             "value": j.get("name", ""), "placeholder": "documents", "disabled": editing},
            {"kind": "input", "id": "source", "label": "Local Source Directory to Back Up:",
             "value": j.get("source", ""), "placeholder": str(HOME / "documents")},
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
            {"kind": "checkbox", "id": "marker", "label": "Ensure .sync safety marker exists in source folder",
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
            if not name or not v.get("source") or not v.get("repo"):
                return "Slug, source and repository/destination are all required."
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
        source = os.path.expanduser(v["source"])
        repo = v["repo"].strip()
        if engine == "kopia" and is_rclone_remote(repo):
            repo = f"rclone:{repo}"
        if not is_rclone_remote(repo) and not repo.startswith(("rclone:", "ssh://")):
            repo = os.path.expanduser(repo)

        src_path = Path(source)
        try:
            src_path.mkdir(parents=True, exist_ok=True)
            if v.get("marker"):
                (src_path / ".sync").touch(exist_ok=True)
        except OSError as e:
            self.set_status(f"⚠️ Could not prepare source folder {source}: {e}")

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
        m = re.match(r"^btn-(borg|kopia|tar)-(add|edit|run|list|restore|prune|timer|del)$", bid)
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
        elif action in ("run", "list", "prune"):
            self.run_engine_script_worker(engine, job, action)
        elif action == "restore":
            self.restore_flow_worker(engine, job)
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
    async def run_engine_script_worker(self, engine: str, job: dict, action: str) -> None:
        script = backup_script_path(engine, job["name"])
        if not script.exists():
            generate_engine_backup_files(job, self.state)
        args = {"run": [], "list": ["--list"], "prune": ["--prune-only"]}[action]
        label = {"run": "backup", "list": "listing", "prune": "prune"}[action]
        self.set_status(f"⏳ Running {engine} {label} for '{job['name']}'...")
        try:
            proc = await asyncio.create_subprocess_exec(
                str(script), *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT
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
            self.restore_flow_worker("restic", job)

    @work
    async def restore_flow_worker(self, kind: str, job: dict) -> None:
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
                str(script), *list_args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT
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
        source = Path(job["source"]).resolve()

        def validate(v: dict) -> str | None:
            if not v.get("rid") or not v.get("target"):
                return "Choose a restore point and a target directory."
            target = Path(os.path.expanduser(v["target"])).resolve()
            if target == source or source in target.parents or target in source.parents:
                return "Restore into a separate folder — not the live source, inside it, or above it."
            if target.exists() and any(target.iterdir()):
                return "Target folder isn't empty — pick a new folder."
            return None

        def handle(v: dict | None) -> None:
            if v:
                self._run_restore_in_terminal(script, v["rid"], os.path.expanduser(v["target"]))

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

    def _run_restore_in_terminal(self, script: Path, rid: str, target: str) -> None:
        with self.suspend():
            print(f"\n>>> Restoring '{rid}' into {target}\n")
            res = subprocess.run([str(script), "--restore", rid, target])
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

            self._switch_to_view("view-restic")
            self.push_screen(ResticJobModal(prefill=prefill), handle_restic)
        elif tool in BACKUP_ENGINES:
            self._switch_to_view(BACKUP_ENGINES[tool]["view"])
            self._open_backup_job_modal(tool, prefill=prefill)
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
             "label": "Read-only (required for 'Send', protects the snapshot from changes)", "value": True},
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
                "name": res["name"], "source": res["source"], "repo": res["repo"], "schedule": res["schedule"],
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
                "name": name, "source": v.get("source", ""), "repo": v.get("repo", ""),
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
                "After a key is set up on a host you'll be offered an rclone remote for it. To lock a host down, "
                "use SSH → Harden Remote Hosts.",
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
                yield Button("🧪 Test Connection", variant="primary", id="btn-ssh-test")
                yield Button("☁️ Create rclone Remote for Host…", variant="success", id="btn-ssh-mkremote")
                yield Button("🔑 Re-run Key Setup for Host", id="btn-ssh-resetup")
                yield Button("- Forget Host", variant="error", id="btn-ssh-forget-del")
            yield DataTable(id="ssh-hosts-table")

        with Vertical(id="view-ssh-harden", classes="view-pane"):
            yield Label(
                "Lock down the SSH server on a host you've set up a key for. Every option is optional: key-only "
                "login, root login rules, allowed/blocked users, blocking all private, public or all addresses "
                "with exceptions, specific blocked IPs, and login limits. Your own user and address are always "
                "kept allowed, and if a change would lock you out the host rolls it back by itself within 2 minutes.",
                classes="hint",
            )
            with Horizontal(classes="toolbar"):
                yield Button("🛡️ Harden Selected Host…", variant="warning", id="btn-ssh-harden")
                yield Button("🔓 Undo Hardening", id="btn-ssh-unharden")
                yield Button("🧪 Test Connection", variant="primary", id="btn-ssh-h-test")
                yield Button("Refresh", id="btn-ssh-h-refresh")
            yield Label("Hosts (set up keys for more hosts under SSH → Keys, Hosts & Network Scan):",
                        classes="section-header")
            yield DataTable(id="ssh-harden-table")

    def _setup_ssh_tables(self) -> None:
        self.ssh_keys: list[dict] = []
        self.ssh_hosts_view: list[dict] = []
        for tid, cols in (
            ("ssh-keys-table", ("Key", "Type", "Comment", "Public Key File")),
            ("ssh-hosts-table", ("Host", "User", "Port", "Key File", "rclone Remote", "Last Verified", "Hardening")),
            ("ssh-harden-table", ("Host", "User", "Port", "Hardening", "Applied")),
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
        hh = self.query_one("#ssh-harden-table", DataTable)
        hh.clear()
        for h in self.ssh_hosts_view:
            hd = h.get("hardening") or {}
            hh.add_row(h["host"], h["user"], str(h["port"]), self._hardening_summary(hd), hd.get("applied", "-"))
        if not self.ssh_hosts_view:
            hh.add_row("No hosts yet — set up a key first under SSH → Keys, Hosts & Network Scan", "-", "-", "-", "-")

    @staticmethod
    def _hardening_summary(hd: dict | None) -> str:
        if not hd:
            return "—"
        hd = _migrate_hardening_opts(hd)
        parts = []
        if hd.get("password") == "no":
            parts.append("keys only")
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
            self.set_status("No hosts yet — set up a key under SSH → Keys, Hosts & Network Scan first.")
            return None
        table = "ssh-harden-table" if self.current_view == "view-ssh-harden" else "ssh-hosts-table"
        return self._table_row(table, self.ssh_hosts_view)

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
        elif bid == "btn-ssh-h-test":
            h = self._ssh_selected_host()
            if h:
                self.ssh_test_worker(h)
        elif bid == "btn-ssh-h-refresh":
            self.refresh_ssh_page()
            self.set_status("Refreshed hosts.")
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
            if v["save"]:
                self._save_copy_mapping(v["src"], v["dst"])
            self.run_copy_worker(v["src"], v["dst"], v["flags"], v["dry"])

        self.push_screen(CopyModal(self.remotes_list), handle)

    def _save_copy_mapping(self, src: str, dst: str) -> None:
        src_path = Path(src)
        try:
            (src_path / ".sync").touch(exist_ok=True)  # the real-time daemon only syncs marked folders
        except OSError as e:
            self.notify(f"Couldn't create the .sync marker in {src}: {e}", severity="warning")
        if not any(m["source"] == src and m["dest"] == dst for m in self.state["syncs"]):
            self.state["syncs"].append({"label": f"copy to {dst}", "source": src, "dest": dst, "mode": "copy"})
            save_state(self.state)
            regenerate_sync_files(self.state)
            self.refresh_all()
            self._offer_enable_sync_service_if_missing(f"✅ Saved real-time Copy mapping {src} ⇢ {dst}.")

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
        h = self._ssh_selected_host()
        if not h:
            return
        target = f"{h['user']}@{h['host']}"
        token = secrets.token_hex(8)
        helper = f"/tmp/backupmanager-sshd-helper-{token}.sh"
        out = f"/tmp/backupmanager-sshd-out-{token}.txt"
        ok, err = self._remote_put(h, helper, SSHD_HELPER_SCRIPT)
        if not ok:
            self.set_status(f"❌ Couldn't log in to {target} with your SSH key ({err or 'no detail'}). Hardening needs a "
                            "working key login first — use '🔑 Re-run Key Setup for Host'.")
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
                         ("Disable — SSH keys only (your key login was just verified)", "no")],
             "value": prev.get("password", "keep")},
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
             "label": f"Include my current address ({me_ip or 'unknown'}) in the allowed exceptions",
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
            opts = {
                "ip_mode": v.get("ip_mode", "none"),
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
            self._remote_sudo(h, f"{helper} apply {new_conf} {token} {HARDEN_ROLLBACK_SECONDS}", out)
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
            self.push_screen(ResticSnapshotsModal(
                f"SSH hardening applied on {target}",
                "Effective settings now:\n\n" + "\n".join(
                    f"{k} {' '.join(v)}" for k, v in sorted(st["effective"].items())) + extra))
            self.set_status(f"🛡️ SSH hardened on {target}. Undo any time with '🔓 Undo Hardening' (SSH → Harden Remote Hosts).")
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
        "btn-enable-sync-svc": "view-syncs",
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
            self.refresh_all()
            self.set_status(
                f"🔍 Scan complete: {summary['total_mounts']} mount(s) ({summary['new_mounts']} new), "
                f"{summary['total_syncs']} sync pair(s) ({summary['new_syncs']} new)."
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

            self.push_screen(MountEditorModal(), handle_mount_result)

        elif bid == "btn-edit-mount":
            mt = self.query_one("#mounts-table", DataTable)
            if mt.cursor_row is not None and len(self.state["mounts"]) > 0:
                target_mount = self.state["mounts"][mt.cursor_row]

                def handle_edit_result(res: dict | None) -> None:
                    if res:
                        self._save_mount_entry(res)

                self.push_screen(MountEditorModal(existing=target_mount), handle_edit_result)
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
        elif bid == "btn-enable-sync-svc":
            ok, msg = install_sync_user_service(self.state, enable_now=True)
            self.refresh_all()
            if self.log_streaming:
                self.restart_log_stream()
            self.set_status(f"✅ {msg}" if ok else f"⚠️ {msg}")

        elif bid == "btn-disable-sync-svc":
            ok, msg = remove_sync_user_service()
            self.refresh_all()
            if self.log_streaming:
                self.restart_log_stream()
            self.set_status(f"✅ {msg}" if ok else f"⚠️ {msg}")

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
            def handle_sync_result(res: dict | None) -> None:
                if not res:
                    return
                src_path = Path(res["source"])
                src_path.mkdir(parents=True, exist_ok=True)
                if res["create_marker"]:
                    (src_path / ".sync").touch(exist_ok=True)

                self.state["syncs"].append({
                    "label": res["label"],
                    "source": res["source"],
                    "dest": res["dest"],
                    "mode": res.get("mode", "oneway"),
                })
                save_state(self.state)
                regenerate_sync_files(self.state)
                self.refresh_all()
                mode_tag = {"bisync": "Two-Way (bisync)", "copy": "Copy (no deletes)"}.get(res.get("mode"), "One-Way (sync)")
                self._offer_enable_sync_service_if_missing(f"✅ Added {mode_tag} pair to rclone-sync.sh.")

            self.push_screen(AddSyncModal(), handle_sync_result)

        elif bid == "btn-edit-sync":
            st = self.query_one("#syncs-table", DataTable)
            if st.cursor_row is not None and len(self.state["syncs"]) > 0:
                idx = st.cursor_row
                current_pair = self.state["syncs"][idx]

                def handle_edit_sync(res: dict | None) -> None:
                    if not res:
                        return
                    src_path = Path(res["source"])
                    src_path.mkdir(parents=True, exist_ok=True)
                    if res["create_marker"]:
                        (src_path / ".sync").touch(exist_ok=True)
                    self.state["syncs"][idx] = {
                        "label": res["label"],
                        "source": res["source"],
                        "dest": res["dest"],
                        "mode": res.get("mode", "oneway"),
                    }
                    save_state(self.state)
                    regenerate_sync_files(self.state)
                    self.refresh_all()
                    mode_tag = {"bisync": "Two-Way (bisync)", "copy": "Copy (no deletes)"}.get(res.get("mode"), "One-Way (sync)")
                    self._offer_enable_sync_service_if_missing(f"✅ Updated {mode_tag} pair in rclone-sync.sh.")

                self.push_screen(AddSyncModal(existing=current_pair), handle_edit_sync)
            else:
                self.set_status("Select a sync pair row first.")

        elif bid == "btn-audit-sync":
            scan_existing_services(self.state)

            def handle_audit_action(action: str | None) -> None:
                if action == "fix_markers":
                    for s in self.state["syncs"]:
                        p = Path(s["source"])
                        p.mkdir(parents=True, exist_ok=True)
                        (p / ".sync").touch(exist_ok=True)
                    self.refresh_all()
                    self.set_status("✅ Created missing .sync safety markers for all configured sources.")
                elif action == "fix_all":
                    for s in self.state["syncs"]:
                        p = Path(s["source"])
                        p.mkdir(parents=True, exist_ok=True)
                        (p / ".sync").touch(exist_ok=True)
                    regenerate_sync_files(self.state, ensure_service=True)
                    scan_existing_services(self.state)
                    self.refresh_all()
                    self.set_status("✅ Regenerated hardened rclone-sync.sh & rclone-sync.service and restarted!")

            self.push_screen(SyncAuditModal(self.state), handle_audit_action)

        elif bid == "btn-del-sync":
            st = self.query_one("#syncs-table", DataTable)
            if st.cursor_row is not None and len(self.state["syncs"]) > 0:
                removed = self.state["syncs"].pop(st.cursor_row)
                save_state(self.state)
                regenerate_sync_files(self.state)
                self.refresh_all()
                self.set_status(f"Removed sync pair: {removed['source']} -> {removed['dest']}")

        elif bid == "btn-sync-now":
            st = self.query_one("#syncs-table", DataTable)
            if st.cursor_row is not None and len(self.state["syncs"]) > 0:
                pair = self.state["syncs"][st.cursor_row]
                if not Path(pair["source"], ".sync").exists():
                    self.set_status(f"🛑 Aborted: Missing .sync marker file in {pair['source']}")
                    return
                self.trigger_manual_sync(
                    pair["source"],
                    pair["dest"],
                    mode=pair.get("mode", "oneway"),
                    force_resync=False,
                )
            else:
                self.set_status("Select a sync pair row first.")

        elif bid == "btn-bisync-resync":
            st = self.query_one("#syncs-table", DataTable)
            if st.cursor_row is not None and len(self.state["syncs"]) > 0:
                pair = self.state["syncs"][st.cursor_row]
                if pair.get("mode") != "bisync":
                    self.set_status("⚠️ 'Force Bisync --resync' only applies to Two-Way (bisync) pairs. Edit the pair first to set Two-Way mode.")
                    return
                if not Path(pair["source"], ".sync").exists():
                    self.set_status(f"🛑 Aborted: Missing .sync marker file in {pair['source']}")
                    return
                self.trigger_manual_sync(
                    pair["source"],
                    pair["dest"],
                    mode="bisync",
                    force_resync=True,
                )
            else:
                self.set_status("Select a two-way sync pair row first.")

        elif bid == "btn-restart-sync":
            ok, msg = install_sync_user_service(self.state, enable_now=True)
            self.refresh_all()
            self.set_status(f"✅ {msg}" if ok else f"Error: {msg}")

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
                self.run_restic_action_worker(jobs[rst.cursor_row], mode="snapshots")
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
            want_sync_service = self.query_one("#cfg-enable-sync-service", Checkbox).value
            save_state(self.state)

            for rj in self.state.get("restic_jobs", []):
                generate_restic_backup_files(rj, self.state)

            if want_sync_service:
                ok, msg = install_sync_user_service(self.state, enable_now=True)
                self.refresh_all()
                self.set_status(f"✅ Settings saved & {msg}" if ok else f"⚠️ Settings saved, service error: {msg}")
            else:
                write_sync_script_only(self.state)
                if SYNC_SERVICE_PATH.exists():
                    remove_sync_user_service()
                self.refresh_all()
                self.set_status("✅ Settings saved & rclone-sync.sh regenerated (user service disabled).")


if __name__ == "__main__":
    BackupManagerApp().run()
