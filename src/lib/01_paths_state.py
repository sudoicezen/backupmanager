# --- PATHS & STATE ---
HOME = Path.home()
CONFIG_DIR = HOME / ".config" / "backupmanager" if DEMO else APP_CONFIG_DIR
STATE_FILE = CONFIG_DIR / "state.json"
RESTIC_SECRETS_DIR = CONFIG_DIR / "restic-secrets"
SYSTEMD_USER_DIR = HOME / ".config" / "systemd" / "user"
SYSTEMD_SYSTEM_DIR = Path("/etc/systemd/system")
SCRIPTS_DIR = HOME / "scripts"
SYNC_LOGS_DIR = SCRIPTS_DIR / "logs" / "rclone-sync"
RESTIC_LOGS_DIR = SCRIPTS_DIR / "logs" / "restic-backup"
SYNC_SCRIPT_PATH = SCRIPTS_DIR / "rclone-sync.sh"
COPY_LOGS_DIR = SCRIPTS_DIR / "logs" / "rclone-copy"
# what a backup run did NOT back up, and why (one report per run that skipped something; a job keeps its newest 5,
# none older than 30 days, and all of them go once a run of that job skips nothing) — attached to its ⚠️ alert
SKIPPED_DIR = SCRIPTS_DIR / "logs" / "skipped"
SKIPPED_KEEP, SKIPPED_DAYS = 5, 30
SYNC_SERVICE_PATH = SYSTEMD_USER_DIR / "rclone-sync.service"
# Per-user runtime dir avoids predictable shared /tmp paths other users could pre-create.
_RUNTIME_DIR = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
LOCK_DIR = (_RUNTIME_DIR if _RUNTIME_DIR.is_dir() else Path("/tmp")) / "rclone-sync-locks"
BISYNC_STATE_DIR = CONFIG_DIR / "bisync-initialized"
SSH_DIR = HOME / ".ssh"


def _int_or(v, default: int = 0) -> int:
    """A saved number, or the default when it's missing or not a number ("", "abc", null — settings edited by hand):
    a job's script is always written, never a crash for every job after it."""
    try:
        return int(v) if v not in (None, "") else default
    except (TypeError, ValueError, OverflowError):      # (1e999 in a JSON file is "infinite")
        return default

def path_look(path) -> str:
    """What is there, as far as you can see: "dir", "file", "" (nothing there) or "?" (couldn't look: a folder on the way is closed to you,
    a share doesn't answer). For paths people type: Path.exists / is_dir / is_file end the app on a folder only root may open."""
    try:
        return "dir" if stat.S_ISDIR(os.stat(os.path.expanduser(str(path))).st_mode) else "file"
    except (FileNotFoundError, NotADirectoryError, ValueError):
        return ""
    except OSError:
        return "?"


def cant_look_text(path) -> str:
    return f"{path} can't be looked at: only another user (root?) may open it, or the folder it's in (or its drive or share doesn't answer)"


def read_typed_file(path: str) -> tuple[str, str]:
    """(the text of a file someone typed, why it can't be read: "" = it was)."""
    look = path_look(path)
    if look != "file":
        return "", cant_look_text(path) if look == "?" else f"{path} isn't a file"
    try:
        return Path(os.path.expanduser(str(path))).read_text(errors="replace"), ""
    except PermissionError:
        return "", cant_look_text(path)
    except OSError as e:
        return "", f"{path} can't be read: {e.strerror or e}"


def excl_list(value) -> list[str]:
    """A job's exclude patterns. Saved one per line now (a folder named "Invoices, 2024" stays ONE pattern); a list
    saved by an older version — comma-separated, no line break — is read exactly as before."""
    if isinstance(value, (list, tuple)):
        return [str(x).strip() for x in value if str(x).strip()]
    s = str(value or "")
    parts = s.splitlines() if "\n" in s else s.split(",")
    return [x.strip() for x in parts if x.strip()]


def excl_text(items) -> str:
    """Patterns as they're saved: one per line (the line break also marks the new way of reading them)."""
    items = excl_list(items)
    return "\n".join(items) + "\n" if items else ""


# The settings' format: raised when a version needs settings or files written by older versions put right first.
# Format 1 = the job files were written by 2026.12.10.130 or newer (the git tag "bridge-1" is the last version that
# still patched older scripts in place). Settings below it: their job files are written again (_settings_format_check).
# Format 2 (2026.12.10.154): two-way sync scripts handle a side with no files (rclone refuses to run on one).
# Format 3 (2026.12.10.155): …and hold "everything deleted on one side" for you to decide.
# Format 4 (2026.12.10.157): the audit's script fixes (alerts that went missing, links, stale locks, tar .partial,
# held deletions for mirrors and two-way, the watcher, rsync --partial-dir).
# Format 5 (2026.12.10.158): pre-step commands logged quoted (part of one could run again, as root); replication
# scripts only from safe host / user names.
# Format 6 (2026.12.10.160): alert repeats, expected size, skipped-run warnings, kept copies on every two-way run,
# rsync exit 24.
# Format 7 (2026.12.10.161): from research into how these tools behave in real use — VM snapshot merges only
# into the VM's own disk, restic 'keep all' on old versions, ZFS snapshots taken on the copy, raw sends of encrypted
# data, tar archives finished under a temporary name, rsync's hidden deletion limit, alerts that fit Discord.
# Format 8 (2026.12.10.162): ZFS resume / bookmarks / protected history, restic weekly prune + lock waits, ssh
# keep-alives, kept copies only where the storage can, outbox retries per service, rclone progress login.
# Format 9 (2026.12.10.165): root's units start their scripts through /bin/bash (SELinux), units run the app's
# own Python (never a too-old python3), a stored rclone config password line.
# Format 10 (2026.12.10.172): replications hold their own base (two of one dataset), VM snapshot-mode fixes (paths
# with spaces, failed merges said), *.bm-backup overlays left out of backups, Backrest plans thin by their plan tag,
# Kopia connections named after their repository.
# Format 11 (2026.12.10.173): root-run syncs' logs in a folder only their user can read.
# Format 12 (2026.12.10.174): root-run syncs find the rclone that was checked first; VM snapshot steps wait for a
# late snapshot and time out the guest-agent question.
# Format 13 (2026.12.10.184): review fixes — root-job ok notes, Backrest weekly prune any day, lock waits, tar check
#   without /tmp, restore without the backup lock.
# Format 14 (2026.12.10.187): restic copy logins, two-way start-over result, tar remote delete failures, disk
#   health wakes a sleeping disk weekly.
# Format 15 (2026.12.10.188): the uptime monitor's every-minute command loads the app safely (its own folder
#   first on sys.path, before any import).
# Format 16 (2026.12.10.190): sync skip lists with [ ] { } in names, the emptied-source hold for mirrors, no rclone
#   password questions (RCLONE_ASK_PASSWORD=false), rclone mount units read a stored config password.
# Format 17 (2026.12.10.191): borg/kopia/tar keep old archives while every source is empty.
# Format 31 (2026.12.10.228): leftover restic locks (power cut, killed run) removed on their own; SSH keepalive for
#   restic over SFTP and for replication.
# Format 32 (2026.12.10.230): a restic lock from before this boot is removed even while another user's restic runs.
# Format 33 (2026.12.10.231): the stuck-job watchdog in restic, Backrest, sync and replication scripts.
# Format 43 (after 2026.12.15.3): a backup never saves its own repository into itself; root's checks, locks by the real
# place, a two-way sync takes turns on both sides, tar's own half-written archives only.
# Format 41 (review of 2026-12-15): a mirror's "source emptied" check uses the sync's own exclude list; "keep all" on
# restic < 0.16; the scheduled restic check finds its address; copy destinations thinned by repository 1's host; Kopia
# keeps every snapshot on a run whose source is empty.
# Format 44 (after 2026.12.16.1): the advanced choices (a mirror stops by share too, kept copies make room oldest first, reminders), restic's
# 30-day hold, and a word when a job has almost stopped moving.
# Format 45 (2026.12.20.2): a sync's programs aren't told that systemd started the run (rclone 1.60 wrote its log another way then).
# Format 46 (after 2026.12.20.2): the small calls to a cloud (marker, lock, kept folders) give up after two minutes; a failure alert says what to do next.
# Format 47 (after 2026.12.21.1): a restic copy destination names one snapshot without the job's tag (restic 0.20 refused both
#   together: every copy after the first was a failure, and the next run copied everything again).
# Format 48 (after 2026.12.28.1): a Backrest plan's run notes (containers to start again, "after" actions) go to root's
#   plan-notes folder, not beside its passwords (the config backup's copy of them looked out of date after every run).
SETTINGS_FORMAT = 48
LOADED_SETTINGS_FORMAT = SETTINGS_FORMAT     # (what the settings on disk said when loaded; set by load_state)

DEFAULT_STATE = {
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
    "replications": [],         # ZFS / Btrfs replication to another machine (root timers)
    "monitors": [],             # 🚦 uptime monitor: containers, VMs, services, hosts, web pages
    "rest_servers": [],         # restic rest-servers set up on your machines
    "pbs_jobs": [],             # Proxmox Backup Server jobs (user timers)
    "cfgbak_jobs": [],          # scheduled config backups (user timers)
    "notify": {},               # extra notification channels (ntfy, Gotify, email) and alert settings
    "repo_sizes": {},           # measured repository sizes (with history for growth)
    "wg_tunnels": [],           # WireGuard tunnels managed here (configs live in /etc/wireguard)
    "backrest_jobs": [],        # Backrest plans migrated to plain restic (root timers)
    "health": {"hosts": [], "interval": 10, "auto": True},  # remote health monitor (opt-in per host)
    "clonezilla_locations": [],
    "ssh_hosts": [],            # hosts set up on the SSH page (user, host, port, key_file, verified)
    "discovered_sync_units": [],
    "update_check": True,       # look on GitHub for a newer version at start-up (at most once a day)
    "last_update_check": 0,
    "tool_update_check": True,
    "last_tool_check": 0,
    "update_skip": "",          # a version the user chose to skip
    "theme": "textual-dark",
}

