# backupmanager

A terminal UI (built with [Textual](https://textual.textualize.io/)) for setting up and running
rclone remotes, mounts and real-time syncs, encrypted backups, filesystem snapshots, and SSH
access, all from one place on Linux.

## Features

**Rclone**
- **Remotes:** launch `rclone config`, see where each remote is used, remove a remote together with
  everything that depends on it, and find existing backups on a remote.
- **Systemd mounts:** create and audit `rclone mount` user services, fix stale or duplicate FUSE
  mounts, and diagnose why a mount crashed.
- **Real-time sync:** an inotify-driven daemon with One-Way (sync), Two-Way (bisync) and Copy
  (never deletes) mappings, per-folder `.sync` safety markers, Discord notifications, and live
  progress/speed/ETA for running jobs.
- **Copy Files:** one-off `rclone copy` between any local folder or remote, with folder browsers,
  dry runs and live progress.

**SSH**
- Generate keys, scan your network for SSH servers, set up passwordless login on one or many
  hosts at once, and create rclone SFTP remotes for them automatically.
- **Harden SSH on a host** (SSH → Harden Remote Hosts): every option is optional: key-only login, root login rules, allowed
  and blocked users, blanket blocking of all private/LAN, all public/internet or all addresses with
  allowed-IP exceptions, specific blocked IPs/networks, and stricter login limits. Loopback is never
  blocked. Settings go in their own file
  (`/etc/ssh/sshd_config.d/01-backupmanager-hardening.conf`), are checked with `sshd -t` first, and
  are rolled back automatically if a fresh login fails afterwards. One click undoes it.

**Encrypted Backups**
- **Restic, Borg, Kopia and Tar** jobs with systemd timers, retention, list/prune/restore, and
  Discord notifications.
- **Clonezilla:** find disk images and launch Clonezilla with a local or remote image folder.
- **Find Existing Backups:** scan a remote or local path for Restic/Borg/Kopia repositories,
  Clonezilla images and tar archives, and import them as jobs. Repositories are checked before
  saving, so an existing repository is never re-initialised or given a made-up password.

**Filesystems**
- **ZFS:** pools, datasets and zvols; properties and tuning presets; snapshots (take, rollback,
  clone, send to a file or remote) and automatic snapshot schedules.
- **Btrfs:** subvolumes, mounts and properties; snapshots (take, restore as a writable copy, send)
  and automatic snapshot schedules.

**Throughout:** each page checks the tools it needs. A flashing indicator in the top bar shows
anything missing and can install it with your package manager (apt, dnf, pacman, zypper or apk).

## Requirements

- Linux with **systemd** (user services are used for mounts, the sync daemon and backup timers)
- **Python 3.10+**
- Everything else (rclone, restic, borg, kopia, zfs, btrfs-progs, inotify-tools, …) is optional
  and only needed for the pages that use it. The app tells you what's missing.

## Quick start

```bash
curl -O https://raw.githubusercontent.com/sudoicezen/backupmanager/main/backupmanager.py
chmod +x backupmanager.py
./backupmanager.py
```

On first run the script creates a private virtual environment in `~/.config/backupmanager/venv` and
installs Textual there. It asks before running anything with `sudo`.

### Keys

| Key | Action |
|---|---|
| `q` / `Ctrl+Q` | Quit |
| `r` / `Ctrl+R` | Refresh |
| `Esc` | Leave a text box so `q`/`r` work again |

## Where things go

| Path | Contents |
|---|---|
| `~/.config/backupmanager/state.json` | App settings and job definitions |
| `~/.config/backupmanager/restic-secrets/` | Auto-generated repository passwords (mode 600) |
| `~/scripts/` | Generated sync and backup scripts |
| `~/scripts/logs/` | Sync, copy and backup logs |
| `~/.config/systemd/user/` | Generated mount, sync and backup units |
| `/etc/systemd/system/backupmanager-snap-*` | Automatic snapshot timers (root) |
| `~/.config/backupmanager/freeze-reports.log` | Diagnostics if the UI ever becomes unresponsive |

## Safety notes

- Syncs and backups only run for folders that contain a `.sync` marker file. This stops an
  unmounted drive's empty folder from wiping your remote copy.
- ZFS rollback and Btrfs/ZFS delete actions always ask for confirmation, and rollback lists the
  newer snapshots it will destroy.
- Only scan networks you own or manage.
- SSH hardening keeps your own user and current IP allowed, refuses to disable passwords unless
  your key login works, and arms a 2-minute automatic rollback before reloading sshd.
- Clonezilla restores overwrite the target disk completely.

### Upgrading from rclone-tui / rclone-manager

Earlier versions kept their settings in `~/.config/rclone-tui`. On first run, backupmanager moves
that folder to `~/.config/backupmanager` and leaves a link at the old name, so existing jobs,
scripts and password files keep working. Snapshot schedules created earlier keep their original
`rclone-tui-snap-*` timer names.

## License

MIT — see [LICENSE](LICENSE).
