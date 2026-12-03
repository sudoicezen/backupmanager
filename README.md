# backupmanager

A terminal UI (built with [Textual](https://textual.textualize.io/)) for setting up and running
rclone remotes, mounts and real-time syncs, encrypted backups, filesystem snapshots, and SSH
access, all from one place on Linux.

## Features

**Rclone**
- **Remotes:** launch `rclone config`, see where each remote is used, remove a remote together with
  everything that depends on it, find existing backups on a remote, and start a mount or a sync job
  for the selected remote (you type the full path inside the remote to use).
- **Systemd mounts:** create and audit `rclone mount` user services, fix stale or duplicate FUSE
  mounts, and diagnose why a mount crashed. Pick the remote from a list (with a folder browser
  for the path inside it) and start from a performance preset matched to what's stored there:

  | Preset | For | Highlights |
  |---|---|---|
  | 🎬 Large media | movies & TV, multi-GB files | 512M read-ahead, 64M→2G read chunks, 1-week cache, 12h folder cache |
  | 🎵 Music & photos | 1–50 MB files | 128M read-ahead, 32M→512M chunks, 3-day cache |
  | 📄 Documents & general | mixed files you also edit | 64M read-ahead, 16M→256M chunks, 5m folder cache |
  | 🗂️ Many small files | code, notes, configs | 4M→64M chunks, 16 parallel uploads, 1m folder cache |

  Every value stays editable (changing one switches the preset to Custom), and the cache size is
  capped at a quarter of the free disk space where rclone keeps its cache. Service names are always
  safe and unique (`rclone-mount-thor-media.service`, not `rclone-mount-thor:.service`), so one remote
  can be mounted several times; older unsafe names are renamed automatically on startup. If a mount
  fails to start, its systemd status and journal lines are shown right away.
- **Sync jobs:** One-Way (sync), Two-Way (bisync) and Copy (never deletes) between any local folder
  or rclone remote — for each side pick "Local folder" or a remote from the list, then type the path.
  Each job gets its **own script** (`rclone-sync-<job>.sh`, in a folder you choose in Global Sync
  Settings) and runs:
  - **manually** (▶ Sync Selected Now),
  - **in real time** — a per-job systemd user service watches Path 1, Path 2 or both (two-way jobs):
    local folders instantly with `inotifywait`, remote sides on the remote check interval. A change
    syncs once the folder has been quiet for the settle delay (default 30s, synced anyway after 5m of
    nonstop changes); remotes are checked every 15m by default. Each job can override all three,
  - **on a schedule** from your **user crontab** or **root's crontab** (root jobs keep their script in
    `/usr/local/lib/backupmanager` and hand any files they create in your log/lock folders back to you).

  A job only runs when the `.sync` safety marker exists on **both** sides (local folders and
  remotes); the editor can create both for you, and the table shows each side's status. A global
  limit on parallel rclone processes is shared by all jobs, plus Discord notifications and live
  progress/speed/ETA for running jobs. Syncs that would loop through a mount — e.g. syncing
  `~/mounts/thor` (a mount of `thor:media`) with `thor:media` — are blocked, and so is creating a mount
  that would turn an existing job into such a loop. Older setups with one combined `rclone-sync.sh`
  are split into per-job scripts automatically.
- **Copy Files:** one-off `rclone copy` between any local folder or remote, with folder browsers,
  dry runs and live progress.

**SSH**
- Generate keys, scan your network for SSH servers, set up passwordless login on one or many
  hosts at once, and create rclone SFTP remotes for them automatically.
- **Open a Session:** connect to any saved host, rclone SFTP remote or `~/.ssh/config` host in
  your terminal (optionally running one command), or copy the exact `ssh` command.
- **Harden SSH on a host** (🛡️ button on the SSH page): every option is optional: key-only login (everywhere, or except from listed IPs/networks — checked afterwards with the host's own `sshd -T -C`), root login rules, allowed
  and blocked users, blanket blocking of all private/LAN, all public/internet or all addresses with
  allowed-IP exceptions, specific blocked IPs/networks, and stricter login limits. Loopback is never
  blocked. Settings go in their own file
  (`/etc/ssh/sshd_config.d/01-backupmanager-hardening.conf`), are checked with `sshd -t` first, and
  are rolled back automatically if a fresh login fails afterwards. One click undoes it.

**Encrypted Backups**
- **Restic, Borg, Kopia and Tar** jobs with systemd timers, retention, list/prune/restore, and
  Discord notifications. A job can back up **several folders at once** (one per line, or add them
  with the folder browser); they go into the same snapshot/archive, and every folder needs its own
  `.sync` marker. Use this rather than a folder of symlinks: restic, Borg and Kopia save a symlink
  as a link, not the files it points to.
- **Several destinations per job** (all four tools). 🗂️ Destinations… adds more repositories —
  rclone remotes, sftp/ssh or local, new or pre-existing, each with its own password (Tar: more
  folders or remotes, sharing the job's encryption passphrase). Every run backs the same folders up
  to each one in turn and applies retention there; one that fails doesn't stop the others, and the
  run reports "Backed up to N of M destinations". Backups found by "Find Existing Backups" can be
  added to an existing job instead of becoming a new job, and listing / restoring asks which
  destination to use.
- **Clonezilla:** find disk images and launch Clonezilla with a local or remote image folder.
- **Find Existing Backups:** scan a remote or local path for Restic/Borg/Kopia repositories,
  Clonezilla images and tar archives, and import them as jobs. Repositories are checked before
  saving, so an existing repository is never re-initialised or given a made-up password.

**Filesystems**
- **ZFS:** pools, datasets and zvols; properties and tuning presets; snapshots (take, rollback,
  clone, send to a file or remote) and automatic snapshot schedules.
- **Btrfs:** subvolumes, mounts and properties; snapshots (take, restore as a writable copy, send)
  and automatic snapshot schedules.

**Config Backup & Restore** (Logs & System)
- Saves everything backupmanager set up or relies on into one archive: settings and job list,
  repository password files, Kopia connection files, `rclone.conf`, the generated mount/sync/backup
  units and scripts, SSH config, known_hosts, authorized_keys and key pairs, and root snapshot
  schedules. `/etc/fstab` is included for reference only and is never written back.
- Save to a local folder/USB drive or any rclone remote, encrypted with a passphrase (AES-256 via
  gpg) — recommended, as the archive holds passwords and private keys.
- Restore after reinstalling: choose which parts to put back, see which files are new, identical
  or will be replaced (replaced files are kept as `.bak-<date>`), turn back on the mounts and
  timers that were enabled, and get prompted to install the tools your restored jobs need. If
  your username/home folder changed, paths inside the restored files are updated to match.
- After a fresh install, copy the archive to the new system (or reconnect its remote once with
  `rclone config`), then restore — that brings back all your other remotes.

**Copy buttons** use `wl-copy` (Wayland) or `xclip`/`xsel` (X11) and read the clipboard back to
confirm the copy worked; if they can't (e.g. over SSH), they say so instead of pretending, and the
dependency dialog's **🖥️ Show in Terminal** prints the command so you can select it with the mouse.

**Updates:** backupmanager checks GitHub for a newer version (at most once a day; Logs & System →
Check for Updates to check now, install, skip a version or turn the check off). Updating keeps the
previous file as `backupmanager.py.bak-<version>`.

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

Check which version you have with `./backupmanager.py --version` (it's also shown in the title bar).

On first run the script creates a private virtual environment in `~/.config/backupmanager/venv` and
installs Textual there. It asks before running anything with `sudo`.

### Keys

| Key | Action |
|---|---|
| `m` | Open the menu (categories → utilities) |
| `F1` | Help for the current page |
| `q` / `Ctrl+Q` | Quit |
| `r` / `Ctrl+R` | Refresh |
| `Esc` | Leave a text box so `q`/`r` work again |

## Where things go

| Path | Contents |
|---|---|
| `~/.config/backupmanager/state.json` | App settings and job definitions |
| `~/.config/backupmanager/restic-secrets/` | Auto-generated repository passwords (mode 600) |
| `~/scripts/` | Generated backup scripts, and sync scripts unless you choose another folder |
| `/usr/local/lib/backupmanager/` | Scripts for root-scheduled sync jobs and snapshot schedules |
| `~/scripts/logs/` | Sync, copy and backup logs |
| `~/.config/systemd/user/` | Generated mount (`rclone-mount-*`), real-time sync (`rclone-sync-*`) and backup units |
| your / root's crontab | Scheduled sync jobs (lines tagged `# backupmanager-sync:<job>`) |
| `/etc/systemd/system/backupmanager-snap-*` | Automatic snapshot timers (root) |
| `~/backupmanager-config-backups/` | Default folder for config backups (copy them elsewhere too) |
| `~/.config/backupmanager/freeze-reports.log` | Diagnostics if the UI ever becomes unresponsive |

## Safety notes

- Sync jobs only run when both sides contain a `.sync` marker file, and backups only for marked
  sources. This stops an unmounted drive's empty folder (or a wrong remote path) from wiping the
  other copy. The marker itself is never synced.
- ZFS rollback and Btrfs/ZFS delete actions always ask for confirmation, and rollback lists the
  newer snapshots it will destroy.
- Only scan networks you own or manage.
- SSH hardening keeps your own user and current IP allowed, refuses to disable passwords unless
  your key login works, and arms a 2-minute automatic rollback before reloading sshd.
- Clonezilla restores overwrite the target disk completely.
- Config restores only write to the places backupmanager uses (its config folder, `rclone.conf`,
  its own units and scripts, `~/.ssh`, and its snapshot timers); anything else in an archive is
  refused. Every file is checked against the SHA-256 recorded when the backup was made.

### Upgrading from rclone-tui / rclone-manager

Earlier versions kept their settings in `~/.config/rclone-tui`. On first run, backupmanager moves
that folder to `~/.config/backupmanager` and leaves a link at the old name, so existing jobs,
scripts and password files keep working. Snapshot schedules created earlier keep their original
`rclone-tui-snap-*` timer names.

## Changelog

Versions are dated (`YYYY.MM.DD.N`); check yours with `./backupmanager.py --version`.

### 2026.12.02.10 – 2026.12.03.6

**New**
- **Config Backup & Restore** (Logs & System): one archive, optionally gpg-encrypted, with the
  app's settings, repository passwords, `rclone.conf`, generated units and scripts, SSH config and
  keys, and snapshot timers — saved locally or to a remote, restored with a preview, `.bak` copies,
  home-folder path fixes and re-enabled services.
- **Sync jobs rebuilt:** one script per job (folder of your choice) instead of one combined
  `rclone-sync.sh`; each job runs manually, in real time (watching Path 1, Path 2 or both, with its
  own delay / max wait / remote check interval) or from your or root's crontab. Pick "Local
  folder" or a remote for each side and type the path. `.sync` markers are required — and can be
  created — on **both** sides. A **Last Run** column shows what each job last did (files changed,
  direction, next remote check). Existing setups are converted automatically.
- **Sync-loop guard:** syncs, copies and new mounts that would sync a remote onto itself through
  an rclone mount are refused.
- **Mounts:** pick the remote from a list, start from a performance preset (large media, music &
  photos, documents, many small files), and see the journal if a mount fails to start.
- **Remotes page:** Mount Selected Remote… and Sync Selected Remote… buttons.
- **Backups:** several source folders per job, and several destinations per job, for Restic,
  Borg, Kopia and Tar (see Features).
- **Two-way sync with Seafile and similar remotes:** optional checksum comparison for remotes that
  can't report modification times; a warning when saving explains the limitation.
- **SSH → Open a Session** utility, plus an Open SSH Session button on the main SSH page.
- **Updates from GitHub:** at start-up (at most once a day, can be turned off) backupmanager checks
  this repository for a newer version and shows an "⬆ Update" button; Logs & System → Check for
  Updates shows what's new and downloads/installs it, keeping the old file as
  `backupmanager.py.bak-<version>`, then restarts.

**Fixed / changed**
- One menu instead of the Category and Utility dropdowns: click **☰ Menu** in the top bar (or
  press `m`), hover or arrow over a category to see its utilities, click or Enter to open one.
  The page you're on is shown in a purple box in the middle of the top bar.
- **Themes:** 🎨 Theme in the top bar (live preview, remembered): **Windows 95 / 98** (silver
  windows on a teal desktop, bevelled buttons, sunken fields, navy title bars), **DOS / Norton
  Commander**, **Amber Terminal**, **Green Phosphor**, plus Textual's own (default dark/light, Nord,
  Dracula, Gruvbox, Tokyo Night, Catppuccin, Monokai, Solarized Light).
- **Home page** on start-up with a short introduction and shortcuts; **❓ Help** (or `F1`) explains
  every page; **ℹ️ About** shows the version, paths, license and the tools it builds on.
- Mount unit names are always safe and unique (no more `rclone-mount-thor:.service`); old ones
  are renamed on start-up.
- Two-way sync recovers by itself from a run that was stopped part-way (stale lock, damaged
  state); "Force Bisync --resync" is now "Rebuild Two-Way Baseline…" with a warning that it
  brings back recently deleted files.
- Folder browser: "Select" picks the highlighted folder; the Up button no longer crashes.
- SSH hardening no longer crashes when the password exception list is a single address
  (e.g. `192.168.1.4/32`).
- Copy buttons check the clipboard really changed (and say so if not); dependency dialogs gain
  "Show in Terminal".
- Crash opening the sync job editor fixed; long checkbox labels and page headers no longer get
  cut off.
- Text boxes and dropdowns use plain rounded borders, so they no longer look notched in terminal
  fonts that draw Textual's block-character borders unevenly.
- Restic retention is grouped per job (host + tags), so changing a job's folders doesn't leave an
  old snapshot history behind.
- New dependencies, checked like all others: `gpg` (config backup encryption), `cron` (scheduled
  syncs), a clipboard tool on desktop sessions.

**After upgrading:** open each sync job with **Edit** → **Save** once so its script picks up the
latest fixes.

## License

MIT — see [LICENSE](LICENSE).
