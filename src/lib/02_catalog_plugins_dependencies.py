# --- CATEGORY & UTILITY DEFINITIONS ---
MENU_CATEGORIES: list[tuple[str, str]] = [
    ("Home", "cat-home"),
    ("🛟 Backups", "cat-backup"),
    ("🧰 Backup Tools", "cat-tools"),
    ("☁️ Sync & Cloud", "cat-cloud"),
    ("💾 Storage", "cat-fs"),
    ("🔐 Remote & Security", "cat-ssh"),
    ("🐳 Containers & VMs", "cat-containers"),
    ("⚙️ System", "cat-system"),
    ("🧩 Add-ons", "cat-addons"),     # (filled by the app: one entry per add-on that's on — none: not shown)
    ("🧩 Plugins", "cat-plugins"),
]

# headings inside a category's list: one home per kind of storage (a heading shows before the first page of its group
# that's on — a module that's off hides its pages, and a group with none left shows no heading)
MENU_GROUPS: dict[str, dict[str, str]] = {
    "cat-fs": {"view-zfs": "🗄 ZFS", "view-zfs-snap": "🗄 ZFS", "view-btrfs": "🌳 Btrfs", "view-btrfs-snap": "🌳 Btrfs",
               "view-disks": "💽 Disks", "view-diskhealth": "💽 Disks", "view-fstab": "📂 Mounts & permissions",
               "view-perms": "📂 Mounts & permissions", "view-smbshares": "🤝 Sharing", "view-nfsexports": "🤝 Sharing"},
    "cat-backup": {**{v: "📋 Overview" for v in ("view-backups", "view-doctor", "view-schedule", "view-fleet")},
                   **{v: "♻ Restore" for v in ("view-findfile", "view-files", "view-cfgbak")},
                   "view-trash": "📋 Overview",   # (removed JOBS — not files: never next to getting files back)
                   **{v: "🛡 Am I safe?" for v in ("view-recovery", "view-seccheck", "view-ransom", "view-rehearsal")}},
    "cat-tools": {**{v: "🛠 Backup engines" for v in ("view-restic", "view-borg", "view-kopia", "view-tar",
                                                     "view-clonezilla")},
                  **{v: "🌍 Where backups go" for v in ("view-servers", "view-discover")},
                  "view-exclude": "🧹 Tune"},
    "cat-cloud": {**{v: "☁ Rclone" for v in ("view-remotes", "view-syncs", "view-mounts", "view-settings")},
                  **{v: "🔄 Other ways to sync" for v in ("view-rsync", "view-syncthing")}},
    "cat-system": {**{v: "🔔 Alerts & monitoring" for v in ("view-notify", "view-osalerts", "view-uptime")},
                   **{v: "🩺 Health & logs" for v in ("view-doctor", "view-syscheck", "view-logs", "view-activity",
                                                     "view-debug")},
                   **{v: "⬆ Updates" for v in ("view-updates", "view-toolupdates")}},
}

CATEGORY_UTILITIES: dict[str, list[tuple[str, str]]] = {
    "cat-home": [
        ("Welcome & Overview", "view-home"),
    ],
    # everything about your backups, whatever tool makes them
    "cat-backup": [
        ("📋 All My Backups: Every Job in One Place", "view-backups"),
        ("🩺 Setup Doctor: Is Everything Still Wired Up?", "view-doctor"),
        ("📅 Schedule: When Everything Runs (and Clashes)", "view-schedule"),
        ("🌐 All My Computers: Backup Status", "view-fleet"),
        ("↩ Removed Jobs: Bring One Back", "view-trash"),
        ("🔎 Restore: Find a File in Any Backup", "view-findfile"),
        ("🗂 Changed Files: Originals & Earlier Versions", "view-files"),
        ("💾 Config Backup & Restore (reinstall / new PC)", "view-cfgbak"),
        ("🛟 Recovery Scorecard: Am I Protected?", "view-recovery"),
        ("🔐 Security Check: Missing Safeguards", "view-seccheck"),
        ("🔒 Ransomware Protection: Can My Backups Be Deleted?", "view-ransom"),
        ("🚑 Disaster Recovery Rehearsal (sandbox VM)", "view-rehearsal"),
    ],
    # the tools that make them, and where they go
    "cat-tools": [
        ("Restic: Backups & Schedules", "view-restic"),
        ("Borg: Backups & Schedules", "view-borg"),
        ("Kopia: Backups & Schedules", "view-kopia"),
        ("Tar: Archive Backups", "view-tar"),
        ("Clonezilla: Disk Images", "view-clonezilla"),
        ("🏠 Own Servers, Providers & Replication", "view-servers"),
        ("Find Existing Backups (Remotes & Paths)", "view-discover"),
        ("🧹 Exclude Advisor: Smaller, Faster Backups", "view-exclude"),
    ],
    "cat-cloud": [
        ("Rclone: Remotes & Discovery", "view-remotes"),
        ("Rclone: Real-Time Sync & Jobs", "view-syncs"),
        ("Rclone: Systemd Mounts", "view-mounts"),
        ("Rclone: Global Sync Settings", "view-settings"),
        ("Rsync: Sync & Copy Jobs", "view-rsync"),
        ("🔄 Syncthing: Two-way Sync Between Devices", "view-syncthing"),
    ],
    "cat-fs": [
        ("ZFS: Pools, Datasets & Volumes", "view-zfs"),
        ("ZFS: Snapshots & Schedules", "view-zfs-snap"),
        ("Btrfs: Filesystems & Subvolumes", "view-btrfs"),
        ("Btrfs: Snapshots & Schedules", "view-btrfs-snap"),
        ("Disks & Partitions (new drives, USB, wipe)", "view-disks"),
        ("🩺 Disk Health: SMART & Scrubs", "view-diskhealth"),
        ("fstab: Mounts & Network Drives", "view-fstab"),
        ("Ownership & Permissions", "view-perms"),
        ("SMB: Share a Folder (Samba)", "view-smbshares"),
        ("NFS: Share a Folder (exports)", "view-nfsexports"),
    ],
    "cat-ssh": [
        ("SSH: Hosts, Sessions, File Copy & Health", "view-ssh"),
        ("WireGuard: VPN Tunnels", "view-wg"),
        ("Firewall: ufw, iptables & nftables", "view-firewall"),
    ],
    "cat-containers": [
        ("Docker: Containers, Stacks & Images", "view-docker"),
        ("Podman: Containers, Stacks & Images", "view-podman"),
        ("🖥 Virtual Machines: Backup & Restore", "view-vms"),
        ("Kubernetes (plugin coming later)", "view-k8s"),
    ],
    "cat-addons": [],
    "cat-plugins": [
        ("Plugins & Add-ons: Install, Turn On / Off & Remove", "view-modules"),
    ],
    "cat-system": [
        ("🔔 Alerts & Notifications: Discord, Email, ntfy", "view-notify"),
        ("🚨 OS Error Alerts: Disks, Pools, Services", "view-osalerts"),
        ("🚦 Uptime Monitor: Containers, VMs, Services & Sites", "view-uptime"),
        ("🩺 Setup Doctor: Is Everything Still Wired Up?", "view-doctor"),
        ("System Check: Packages & Warnings", "view-syscheck"),
        ("Live Service & Sync Logs", "view-logs"),
        ("🕘 Activity Log: What Changed (and Undo)", "view-activity"),
        ("🐞 Debug Report & Debug Mode (send me what went wrong)", "view-debug"),
        ("Check for Updates (and Uninstall)", "view-updates"),
        ("Tool Updates (rclone, restic, ZFS…)", "view-toolupdates"),
    ],
}


# --- PLUGINS: each feature area can be switched on or off; only switched-on ones are in the menu ---
# A plugin is only the app's pages for something. Installing it never installs the programs it works with
# (rclone, restic, Docker, ZFS…) — each page offers that when you open it, and only does it if you say so.
PLUGINS: dict[str, dict] = {
    "restic": {"title": "Restic backups", "tools": ["restic"], "views": ["view-restic"],
               "group": "📦 Back up", "goal": "Back up my files — encrypted and versioned, to a drive, a server or the "
                                            "cloud (restic, recommended)"},
    # (📦 More backup tools — the owner, 2026-12-14: new jobs use restic; these stay for jobs you already have, on
    # for anyone who has one, and never pre-ticked just because the program is installed)
    "borg": {"title": "Borg backups", "tools": ["borg"], "views": ["view-borg"], "sense": False,
             "group": "📦 More backup tools", "goal": "Borg backups — for Borg jobs you already have (new jobs: restic)"},
    "kopia": {"title": "Kopia backups", "tools": ["kopia"], "views": ["view-kopia"], "sense": False,
              "group": "📦 More backup tools",
              "goal": "Kopia backups — for Kopia jobs you already have (new jobs: restic)"},
    "tar": {"title": "Tar archive backups", "tools": ["zstd", "gpg"], "views": ["view-tar"], "sense": False,
            "group": "📦 More backup tools",
            "goal": "Plain archive backups (tar, optionally encrypted) — for those you already have"},
    "clonezilla": {"title": "Clonezilla disk images", "tools": ["clonezilla"], "views": ["view-clonezilla"],
                   "group": "📦 Back up", "goal": "Whole-disk images (Clonezilla)"},
    "servers": {"title": "Own backup servers, providers & ZFS/Btrfs replication", "tools": ["restserver"],
                "views": ["view-servers"], "group": "📦 Back up",
                "goal": "Run my own backup server, use Proxmox Backup Server, or copy ZFS/Btrfs snapshots to another "
                        "machine"},
    "rclone": {"title": "rclone: remotes, mounts & sync jobs", "tools": ["rclone", "fuse", "inotifywait"],
               "views": ["view-remotes", "view-mounts", "view-syncs", "view-settings"],
               "group": "☁️ Cloud & sync", "goal": "Connect cloud storage, mount it as a folder, keep folders in sync "
                                                   "(rclone)"},
    "rsync": {"title": "rsync: sync & copy jobs", "tools": ["rsync"], "views": ["view-rsync"], "sense": False,
              "group": "☁️ Cloud & sync", "goal": "Copy or mirror folders to a drive or another machine (rsync)"},
    "syncthing": {"title": "Syncthing: two-way sync between devices", "tools": ["syncthing"],
                  "views": ["view-syncthing"], "group": "☁️ Cloud & sync",
                  "goal": "Keep folders the same on several devices (Syncthing)"},
    "zfs": {"title": "ZFS pools, datasets & snapshots", "tools": ["zfs"], "views": ["view-zfs", "view-zfs-snap"],
            "group": "💽 Storage", "goal": "ZFS pools, datasets and automatic snapshots"},
    "btrfs": {"title": "Btrfs subvolumes & snapshots", "tools": ["btrfs"], "views": ["view-btrfs", "view-btrfs-snap"],
              "sense": False, "group": "💽 Storage", "goal": "Btrfs subvolumes and automatic snapshots"},
    "disks": {"title": "Disks, fstab mounts, permissions & disk health", "tools": [],
              "views": ["view-disks", "view-fstab", "view-perms", "view-diskhealth"],
              "group": "💽 Storage", "goal": "Disks: new drives, partitions, mounts, permissions and disk health (SMART)"},
    "backrestimport": {"title": "Backrest importer: move Backrest plans here", "tools": [], "views": [],
                       "module": "backrestimport", "sense": False,
                       "group": "📦 Back up", "goal": "Move my Backrest plans here (same repositories, no re-upload)"},
    "shares": {"title": "SMB & NFS shares", "tools": ["samba", "nfs-server"], "views": ["view-smbshares", "view-nfsexports"],
               "module": "sharing",
               "group": "💽 Storage", "goal": "Share folders on my network (Samba / NFS)"},
    "ssh": {"title": "SSH: keys, hosts, sessions & file copies", "tools": ["ssh"],
            "views": ["view-ssh", "view-ssh-connect", "view-scp"], "sense": False,
            "group": "🌐 Network & remote", "goal": "Other machines over SSH: keys, sessions, file copies"},
    "disktools": {"title": "Disk tools: partitioning, Wipe and NUKE", "tools": [], "views": [], "module": "disktools",
                  "sense": False, "group": "💽 Storage",
                  "goal": "Partition new disks (guided), wipe them, or zero a whole drive before giving it away"},
    "health": {"title": "Remote health monitor (live CPU, memory, disks over SSH)", "tools": [], "views": ["view-health"],
               "module": "remotehealth", "sense": False,
               "group": "🌐 Network & remote", "goal": "Watch my other machines' CPU, memory, disks and network live"},
    "wireguard": {"title": "WireGuard VPN tunnels", "tools": ["wireguard"], "views": ["view-wg"], "module": "wireguard",
                  "group": "🌐 Network & remote", "goal": "WireGuard VPN tunnels"},
    "firewall": {"title": "Firewall: ufw, iptables & nftables", "tools": ["ufw", "firewall-cmd"], "views": ["view-firewall"],
                 "module": "firewall",
                 "group": "🌐 Network & remote", "goal": "See and change the firewall (always with a backup first)"},
    "docker": {"title": "Docker containers", "tools": ["docker", "docker-compose"], "views": ["view-docker"],
               "module": "docker",
               "group": "🐳 Containers & VMs", "goal": "Docker containers and compose stacks"},
    "podman": {"title": "Podman containers", "tools": ["podman"], "views": ["view-podman"], "module": "podman",
               "group": "🐳 Containers & VMs", "goal": "Podman containers and stacks"},
    "vms": {"title": "Virtual machines: backup & restore (libvirt / KVM)", "tools": ["libvirt"], "views": ["view-vms"],
            "group": "🐳 Containers & VMs", "goal": "Back up my virtual machines (libvirt / KVM): which are protected, "
                                                   "back them up consistently, restore one"},
    "uptime": {"title": "Uptime monitor & status page", "tools": [], "views": ["view-uptime"], "module": "uptime",
               "group": "🚦 Monitoring", "goal": "Watch containers, VMs, services and websites — alerts when one stays "
                                                "down, optional status web page"},
    "osalerts": {"title": "OS error alerts (disks, pools, services)", "tools": [], "views": ["view-osalerts"],
                 "group": "🚦 Monitoring", "goal": "Alerts for system trouble: failing disks, degraded pools, crashed "
                                                  "services"},
    "rehearsal": {"title": "Disaster-recovery rehearsal (sandbox VM)", "tools": ["libvirt"], "views": ["view-rehearsal"],
                  "module": "vmlab",
                  "group": "🧪 Learn & test", "goal": "Prove my backups really restore — rebuilt in a sandbox VM"},
}
PLUGIN_OF_VIEW = {v: pid for pid, p in PLUGINS.items() for v in p["views"]}
# Plugins that existed before "plugins_known" was kept; anything newer is switched on ONCE for setups that
# had it as a built-in page, so an update never makes a page disappear (they can be turned off under 🧩 Plugins).
LEGACY_PLUGINS = ("rclone", "rsync", "restic", "borg", "kopia", "tar", "clonezilla", "ssh", "wireguard", "zfs",
                  "btrfs", "disks", "shares", "docker", "podman")
NEW_PLUGINS_ON = ("firewall", "servers", "syncthing", "osalerts", "rehearsal")
DISKTOOLS_BUTTONS = {"btn-disk-table", "btn-disk-addpart", "btn-disk-delpart", "btn-disk-wipe", "btn-disk-guided",
                     "btn-disk-nuke"}   # (Disks page buttons whose code is the disktools add-on)
HIDDEN_VIEWS: set[str] = {"view-k8s"}      # pages of plugins that are off (kept up to date by the app)


def plugins_in_use(state: dict) -> set[str]:
    """What an existing setup already uses — these are switched on automatically."""
    used = set()
    if state.get("mounts") or any(j.get("tool") != "rsync" for j in state.get("syncs", [])):
        used.add("rclone")
    elif shutil.which("rclone"):
        try:
            if subprocess.run(["rclone", "listremotes"], capture_output=True, text=True, timeout=15).stdout.strip():
                used.add("rclone")
        except Exception:  # noqa: BLE001
            pass
    if any(j.get("tool") == "rsync" for j in state.get("syncs", [])):
        used.add("rsync")
    if state.get("restic_jobs") or state.get("backrest_jobs"):
        used.add("restic")
    if state.get("backrest_jobs"):
        used.add("backrestimport")   # (moved plans here before it became an add-on: it stays on for them)
    for j in state.get("backup_jobs", []):
        used.add(j.get("engine", "borg"))
    if state.get("clonezilla_locations"):
        used.add("clonezilla")
    if (state.get("health") or {}).get("hosts"):
        used.add("health")
    if state.get("ssh_hosts") or (state.get("health") or {}).get("hosts"):
        used.add("ssh")
    if state.get("wg_tunnels"):
        used.add("wireguard")
    for j in state.get("snapshot_jobs", []):
        used.add("btrfs" if j.get("fs") == "btrfs" or j.get("kind") == "btrfs" else "zfs")
    if shutil.which("zpool"):
        try:
            if subprocess.run(["zpool", "list", "-H", "-o", "name"], capture_output=True, text=True,
                              timeout=10).stdout.strip():
                used.add("zfs")
        except Exception:  # noqa: BLE001
            pass
    if any(m.startswith("/") for m in (fstab_backupmanager_entries() or [])):
        used.add("disks")
    for mid in state.get("modules_enabled", []):
        if mid in PLUGINS:
            used.add(mid)
    if state.get("rest_servers") or state.get("pbs_jobs") or state.get("replications"):
        used.add("servers")
    if state.get("monitors") or (state.get("status_web") or {}).get("enabled"):
        used.add("uptime")
    if (state.get("os_alerts") or {}).get("enabled"):
        used.add("osalerts")
    if state.get("rehearsals"):
        used.add("rehearsal")
    if any(st.get("type") == "vm" for _k, j in all_jobs(state) for st in j.get("pre_steps") or []):
        used.add("vms")
    return used


def _tool_present(dep_id: str) -> bool:
    """Is this program installed? (False for a name the dependency list doesn't know.)"""
    try:
        return any(d["id"] == dep_id for d in DEPENDENCIES) and dep_installed(dep_id)
    except Exception:  # noqa: BLE001
        return False


def plugin_detect(state: dict) -> dict[str, str]:
    """Which plugins fit this computer, and why — used to pre-tick them in the guided setup and to offer them
    when a program shows up later. Only looks (which / a quick list), never changes anything."""
    found = {pid: "you already use it" for pid in plugins_in_use(state)}
    for pid, p in PLUGINS.items():
        if pid in found or p.get("sense") is False:
            continue
        t = next((t for t in p["tools"][:1] if _tool_present(t)), "")
        if t:
            found[pid] = f"{t} is installed here"
    try:
        mounts = Path("/proc/mounts").read_text(errors="surrogateescape")
    except OSError:
        mounts = ""
    if "btrfs" not in found and any(len(f) > 2 and f[2] == "btrfs" for f in (l.split() for l in mounts.splitlines())):
        found["btrfs"] = "a Btrfs filesystem is mounted here"
    if "ssh" not in found:
        try:
            if (Path.home() / ".ssh" / "known_hosts").stat().st_size > 0:
                found["ssh"] = "you've connected to other machines over SSH"
        except OSError:
            pass
    if "uptime" not in found and any(x in found for x in ("docker", "podman", "rehearsal")):
        found["uptime"] = "there are containers or VMs here to watch"
    return found


def fstab_backupmanager_entries() -> list[str]:
    try:
        return [e["file"] for e in parse_fstab(fstab_raw()) if "backupmanager" in (e.get("label") or "")]
    except (OSError, NameError):
        return []


def refresh_hidden_views(state: dict) -> None:
    on = set(state.get("plugins_enabled") or [])
    HIDDEN_VIEWS.clear()
    HIDDEN_VIEWS.add("view-k8s")
    for pid, p in PLUGINS.items():
        if pid not in on:
            HIDDEN_VIEWS.update(p["views"])


VIEW_TO_CATEGORY: dict[str, str] = {}
for _cat_id, _items in CATEGORY_UTILITIES.items():
    for _label, _view_id in _items:
        VIEW_TO_CATEGORY.setdefault(_view_id, _cat_id)
VIEW_TO_CATEGORY["view-addon"] = "cat-addons"   # (an add-on's own page — opened from its 🧩 Add-ons entry)
# The SSH page is one menu entry with tabs along its top; each tab is its own pane.
SSH_TABS: list[tuple[str, str]] = [("🔑 Hosts & Keys", "view-ssh"), ("🖥 Sessions & Remote Systems", "view-ssh-connect"),
                                   ("📈 Health Monitor", "view-health")]
SUB_VIEW_LABELS = {v: f"SSH › {l.split(' ', 1)[1]}" for l, v in SSH_TABS}
SUB_VIEW_LABELS["view-scp"] = "SSH › Recent File Copies (scp)"
for _l, _v in SSH_TABS + [("", "view-scp")]:
    VIEW_TO_CATEGORY.setdefault(_v, "cat-ssh")

# Checked once at startup: without these the TUI itself can't do its job
# (manage user units, read journald, tail logs, take locks, run generated bash scripts).
STARTUP_DEPS: list[str] = ["bash", "systemd", "coreutils", "flock"]

VIEW_TO_DEPS: dict[str, list[str]] = {
    "view-home": [],
    "view-vms": ["libvirt"],
    "view-rehearsal": ["libvirt", "virtinst", "qemu-img", "curl", "ssh", "rsync"],
    "view-syncthing": ["syncthing"],
    "view-remotes": ["rclone"],
    "view-docker": ["docker", "docker-compose"],
    "view-podman": ["podman"],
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
    "view-toolupdates": [],  # read-only package queries; updates go through the package manager
    "view-syscheck": [],     # it's the page that installs everything else
    "view-rsync": ["rsync", "flock", "coreutils", "systemd"],
    "view-osalerts": ["curl", "systemd", "coreutils"],
    # cifs / nfs-client are checked when you connect a share of that kind.
    "view-fstab": ["mount", "sudo", "systemd"],
    # mkfs tools are checked per filesystem when you format.
    "view-disks": ["parted", "mount", "sudo"],
    "view-diskhealth": ["smartmontools", "sudo"],
    "view-wg": ["wireguard", "iproute2", "sudo", "systemd"],
    "view-firewall": ["sudo"],
    "view-scp": ["ssh"],
    "view-backrest": ["restic", "sudo", "systemd", "mount"],
    "view-health": ["ssh"],
    "view-perms": ["sudo", "coreutils"],
    "view-smbshares": ["samba", "sudo", "systemd"],
    "view-nfsexports": ["nfs-server", "sudo", "systemd"],
}

# --- PER-UTILITY DEPENDENCY DEFINITIONS ---
def getpass_user() -> str:
    import getpass
    return getpass.getuser()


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
        # (never a downloaded installer piped into a root shell: the Tool Updates page installs rclone.org's own
        # package — after checking it against the release's published checksums)
        "upgrade_hint": "System › Tool Updates — it installs rclone.org's own package, checked against its "
                        "published checksums",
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
DEPENDENCIES.extend([
    {"id": "apprise", "bins": ["apprise"], "purpose": "Notifications to 100+ services (Telegram, Pushover, Slack…)",
     "packages": {"apt": "apprise", "dnf": "apprise", "pacman": "apprise", "zypper": "python3-apprise",
                  "apk": "py3-apprise"}},
    {"id": "syncthing", "bins": ["syncthing"], "purpose": "Continuous two-way sync between your devices",
     "packages": {"apt": "syncthing", "dnf": "syncthing", "pacman": "syncthing", "zypper": "syncthing",
                  "apk": "syncthing"}},
    {"id": "libvirt", "bins": ["virsh"], "purpose": "Practice lab: KVM virtual machines (QEMU + libvirt)",
     "packages": {"apt": "qemu-system-x86 qemu-utils libvirt-daemon-system libvirt-clients",
                  "dnf": "qemu-kvm qemu-img libvirt", "pacman": "qemu-full libvirt dnsmasq",
                  "zypper": "qemu-kvm qemu-tools libvirt", "apk": "qemu-system-x86_64 qemu-img libvirt-daemon"},
     "pm_note": {"*": "After installing, the lab check starts the libvirt service and adds you to the 'libvirt' "
                      "group (it asks first)."}},
    {"id": "virtinst", "bins": ["virt-install"], "purpose": "Practice lab: creates the VMs from a cloud image",
     "packages": {"apt": "virtinst", "dnf": "virt-install", "pacman": "virt-install", "zypper": "virt-install",
                  "apk": "virt-install"}},
    {"id": "virt-viewer", "bins": ["virt-viewer", "remote-viewer"],
     "purpose": "Practice lab: shows the desktop VM's screen",
     "packages": {"apt": "virt-viewer", "dnf": "virt-viewer", "pacman": "virt-viewer", "zypper": "virt-viewer",
                  "apk": "virt-viewer"}},
    {"id": "qemu-img", "bins": ["qemu-img"], "purpose": "Practice lab: the VMs' disk files",
     "packages": {"apt": "qemu-utils", "dnf": "qemu-img", "pacman": "qemu-img", "zypper": "qemu-tools",
                  "apk": "qemu-img"}},
])
DEPENDENCIES.append({
    "id": "cron",
    "bins": ["crontab"],
    "purpose": "Scheduled sync jobs (user or root crontab)",
    "packages": {"apt": "cron", "dnf": "cronie", "pacman": "cronie", "zypper": "cronie", "apk": "cronie"},
    "pm_note": {"*": "The cron daemon is started for you after installing (cron on Debian/Ubuntu, "
                     "crond on Fedora/RHEL, cronie on Arch)."},
})
DEPENDENCIES.append({
    "id": "gpg",
    "bins": ["gpg", "gpg2"],
    "purpose": "Encrypting tar archives and config backups with a passphrase",
    "packages": {"apt": "gnupg", "dnf": "gnupg2", "pacman": "gnupg", "zypper": "gpg2", "apk": "gnupg"},
    "min_version": (2, 2, 7),  # --no-symkey-cache / loopback pinentry
    "version_cmd": ["gpg", "--version"],
    "upgrade_hint": "install GnuPG 2.2.7 or newer from your distro",
})

DEPENDENCIES.extend([
    {"id": "docker", "bins": ["docker"], "purpose": "Docker containers (the Docker plugin) — with compose",
     "packages": {"apt": "docker.io", "dnf": "moby-engine docker-compose",
                  "pacman": "docker docker-compose", "zypper": "docker docker-compose",
                  "apk": "docker docker-cli-compose"},
     "pm_note": {"*": "The docker service is started and your user is added to the 'docker' group (log out and in "
                      "again for that to take effect — until then the app uses sudo). ⚠️ The docker group can "
                      "become root without a password: anything running as you (a bad script, a hacked browser "
                      "add-on) could take over this computer. Rootless Docker or Podman avoid that. "
                      "Docker Compose is checked "
                      "separately. Docker's own repository (docs.docker.com/engine/install) has newer versions than "
                      "most distros."}},
    # (compose v2 is a docker PLUGIN — a file in a cli-plugins folder, not a program on PATH; v1 is `docker-compose`)
    {"id": "docker-compose", "bins": ["docker-compose"], "purpose": "Docker Compose — runs compose stacks (the Docker "
                                                                    "plugin's stacks; setting up Immich)",
     "plugin_files": ["/usr/libexec/docker/cli-plugins/docker-compose", "/usr/lib/docker/cli-plugins/docker-compose",
                      "/usr/local/lib/docker/cli-plugins/docker-compose",
                      "/usr/local/libexec/docker/cli-plugins/docker-compose", "~/.docker/cli-plugins/docker-compose",
                      "$DOCKER_CONFIG/cli-plugins/docker-compose"],
     "packages": {"apt": "docker-compose", "dnf": "docker-compose", "pacman": "docker-compose",
                  "zypper": "docker-compose", "apk": "docker-cli-compose"},
     "packages_distro": {"ubuntu": "docker-compose-v2"},   # (Ubuntu and its family: v2 has its own package name)
     "pm_note": {"*": "With Docker's own repository (docs.docker.com/engine/install) it's 'docker-compose-plugin'. "
                      "Debian 12's 'docker-compose' is the old version 1 — Immich and newer compose files need "
                      "version 2: use Docker's repository there."}},
    {"id": "podman", "bins": ["podman"], "purpose": "Podman containers (the Podman plugin) — with compose",
     "packages": {"apt": "podman podman-compose", "dnf": "podman podman-compose", "pacman": "podman podman-compose",
                  "zypper": "podman podman-compose", "apk": "podman podman-compose"}},
    {"id": "rsync", "bins": ["rsync"], "purpose": "rsync sync & copy jobs (local disks and SSH hosts)",
     "packages": {"apt": "rsync", "dnf": "rsync", "pacman": "rsync", "zypper": "rsync", "apk": "rsync"}},
    {"id": "wireguard", "bins": ["wg", "wg-quick"], "require": "all", "purpose": "WireGuard VPN tunnels",
     "packages": {"apt": "wireguard-tools", "dnf": "wireguard-tools", "pacman": "wireguard-tools",
                  "zypper": "wireguard-tools", "apk": "wireguard-tools"}},
    {"id": "qrencode", "bins": ["qrencode"], "purpose": "QR codes for setting up WireGuard on phones (optional)",
     "packages": {"apt": "qrencode", "dnf": "qrencode", "pacman": "qrencode", "zypper": "qrencode",
                  "apk": "libqrencode-tools"}},
    {"id": "iproute2", "bins": ["ip"], "purpose": "Routing rules for WireGuard (which traffic uses the tunnel)",
     "packages": {"apt": "iproute2", "dnf": "iproute", "pacman": "iproute2", "zypper": "iproute2",
                  "apk": "iproute2"}},
    {"id": "parted", "bins": ["parted"], "purpose": "Creating partition tables and partitions (Disks & Partitions)",
     "packages": {"apt": "parted", "dnf": "parted", "pacman": "parted", "zypper": "parted", "apk": "parted"}},
    {"id": "smartmontools", "bins": ["smartctl"], "purpose": "Disk health (SMART) checks and self-tests",
     "packages": {"apt": "smartmontools", "dnf": "smartmontools", "pacman": "smartmontools", "zypper": "smartmontools",
                  "apk": "smartmontools"}},
    {"id": "ufw", "bins": ["ufw"], "purpose": "Uncomplicated Firewall (Remote & Security → Firewall) — optional",
     "packages": {"apt": "ufw", "dnf": "ufw", "pacman": "ufw", "zypper": "ufw", "apk": "ufw"}},
    {"id": "cryptsetup", "bins": ["cryptsetup"], "purpose": "Encrypted (LUKS) partitions (Disks → Guided Partitioning)",
     "packages": {"apt": "cryptsetup", "dnf": "cryptsetup", "pacman": "cryptsetup", "zypper": "cryptsetup",
                  "apk": "cryptsetup"}},
    {"id": "xfsprogs", "bins": ["mkfs.xfs"], "purpose": "Formatting partitions as XFS",
     "packages": {"apt": "xfsprogs", "dnf": "xfsprogs", "pacman": "xfsprogs", "zypper": "xfsprogs", "apk": "xfsprogs"}},
    {"id": "dosfstools", "bins": ["mkfs.vfat"], "purpose": "Formatting partitions as FAT32 (EFI, old devices)",
     "packages": {"apt": "dosfstools", "dnf": "dosfstools", "pacman": "dosfstools", "zypper": "dosfstools",
                  "apk": "dosfstools"}},
    {"id": "exfatprogs", "bins": ["mkfs.exfat"], "purpose": "Formatting USB drives as exFAT",
     "packages": {"apt": "exfatprogs", "dnf": "exfatprogs", "pacman": "exfatprogs", "zypper": "exfatprogs",
                  "apk": "exfatprogs"}},
    {"id": "ntfs", "bins": ["mkfs.ntfs"], "purpose": "Formatting partitions as NTFS",
     "packages": {"apt": "ntfs-3g", "dnf": "ntfs-3g ntfsprogs", "pacman": "ntfs-3g", "zypper": "ntfs-3g",
                  "apk": "ntfs-3g-progs"}},
    {"id": "cifs", "bins": ["mount.cifs"], "purpose": "Mounting SMB / Windows shares",
     "packages": {"apt": "cifs-utils", "dnf": "cifs-utils", "pacman": "cifs-utils", "zypper": "cifs-utils",
                  "apk": "cifs-utils"}},
    {"id": "nfs-client", "bins": ["mount.nfs"], "purpose": "Mounting NFS shares",
     "packages": {"apt": "nfs-common", "dnf": "nfs-utils", "pacman": "nfs-utils", "zypper": "nfs-client",
                  "apk": "nfs-utils"}},
    {"id": "smbclient", "bins": ["smbclient"], "purpose": "Listing the shares on an SMB server",
     "packages": {"apt": "smbclient", "dnf": "samba-client", "pacman": "smbclient", "zypper": "samba-client",
                  "apk": "samba-client"}},
    {"id": "samba", "bins": ["smbd", "testparm", "smbpasswd"], "require": "all",
     "purpose": "Sharing folders over SMB (Windows / macOS / Linux file sharing)",
     "packages": {"apt": "samba", "dnf": "samba samba-common-tools", "pacman": "samba", "zypper": "samba",
                  "apk": "samba"}},
    {"id": "nfs-server", "bins": ["exportfs"], "purpose": "Sharing folders over NFS",
     "packages": {"apt": "nfs-kernel-server", "dnf": "nfs-utils", "pacman": "nfs-utils",
                  "zypper": "nfs-kernel-server", "apk": "nfs-utils"}},
])
DEPENDENCY_BY_ID: dict[str, dict] = {d["id"]: d for d in DEPENDENCIES}

# RHEL / Rocky / AlmaLinux / CentOS Stream / Oracle: these come from EPEL (Fedora has them itself).
EPEL_DEPS = {"rclone", "restic", "borg", "inotifywait", "clipboard", "apprise", "ufw", "qrencode", "ntfs",
             "podman"}   # (podman itself is in AppStream; podman-compose only in EPEL on Rocky / Alma 9)
# Arch family: not in the official repos; the AUR package names.
AUR_DEPS = {"kopia": "kopia-bin", "zfs": "zfs-dkms zfs-utils"}
# Per-distro "can't be installed automatically" notes; shown instead of installing a package.
MANUAL_DEPS: dict[str, dict[str, str]] = {
    "kopia": {
        "debian": "Kopia isn't in Debian/Ubuntu's repos: add Kopia's apt repository first "
                  "(kopia.io/docs/installation), then install kopia.",
        "fedora": "Kopia isn't in Fedora's repos: add Kopia's rpm repository first "
                  "(kopia.io/docs/installation), then install kopia.",
        "rhel": "Kopia isn't in RHEL/EPEL: add Kopia's rpm repository first "
                "(kopia.io/docs/installation), then install kopia.",
        "suse": "Kopia isn't in openSUSE's main repos: use Kopia's rpm repository (kopia.io/docs/installation).",
    },
    "zfs": {
        "fedora": "ZFS isn't in Fedora's repos: add the OpenZFS repository (openzfs.github.io → "
                  "Getting Started → Fedora), install kernel-devel for the running kernel FIRST, then zfs (its module "
                  "is built for your kernel — with Secure Boot on, it has to be signed / enrolled before it loads). "
                  "A new kernel can arrive before ZFS supports it: keep the previous kernel until it does.",
        "rhel": "ZFS isn't in RHEL/EPEL: add the OpenZFS repository for EL (openzfs.github.io → "
                "Getting Started → RHEL-based distro), then install zfs.",
        "suse": "openSUSE needs the filesystems OBS repository for ZFS (openzfs.github.io → Getting Started).",
    },
    "btrfs": {
        "rhel": "RHEL and Rocky kernels don't support Btrfs at all (AlmaLinux 10.1+ does). Use ZFS, or XFS + "
                "file-level backups, on these.",
    },
    "syncthing": {
        "rhel": "Syncthing isn't in EPEL for EL9 (it is for EL10): install it from syncthing.net's release "
                "(a single program), or use a two-way rclone sync instead.",
    },
    "docker-compose": {
        "rhel": "Docker Compose isn't in RHEL-family repos: add Docker's own repository (docs.docker.com → Install → "
                "RHEL / CentOS) and install docker-compose-plugin.",
    },
    "docker": {
        "rhel": "Docker isn't in RHEL-family repos: use Podman (installed the same way, mostly the same commands), "
                "or add Docker's own repository (docs.docker.com → Install → RHEL / CentOS).",
    },
    "clonezilla": {
        "fedora": "Clonezilla isn't packaged for Fedora: boot the Clonezilla Live ISO (clonezilla.org). "
                  "This page can still find and organise your images.",
        "rhel": "Clonezilla isn't packaged for RHEL-based distros: boot the Clonezilla Live ISO "
                "(clonezilla.org). This page can still find and organise your images.",
        "suse": "Clonezilla isn't packaged for openSUSE: boot the Clonezilla Live ISO (clonezilla.org).",
        "alpine": "Clonezilla isn't packaged for Alpine: boot the Clonezilla Live ISO (clonezilla.org).",
    },
}
CRON_SERVICE = {"debian": "cron", "fedora": "crond", "rhel": "crond", "arch": "cronie", "suse": "cron"}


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


