# backupmanager

**Backups for Linux that you can understand, check and trust — set up from one friendly screen in your terminal.**

![backupmanager's home screen](https://raw.githubusercontent.com/sudoicezen/backupmanager/screenshots/01-home.svg)

## What is it?

backupmanager helps you keep copies of the things that matter — your photos, documents, projects, the data of the
apps you run — somewhere safe, and helps you get them back when something goes wrong.

You tell it **what** to protect and **where** to keep the copies (a USB drive, another computer, a NAS, or a cloud
service). It sets everything up, runs it on a schedule, checks that it really works, tells you when something
fails, and walks you through getting files back.

It isn't a new backup program. It's a guide for the well-known, trusted free tools that Linux already has (restic,
Borg, rclone, ZFS and others). It writes their setup for you as ordinary files you can read, and those keep
working even if you remove backupmanager.

## What it can do for you

| Area | In plain words | For example |
|---|---|---|
| 💾 **Backups** | Saves dated copies of your folders, encrypted, and keeps a sensible history (last 7 days, 4 weeks, 6 months…). Uses restic, Borg, Kopia or plain tar archives. | Every night, copy `~/Documents` and `~/Pictures` to a USB drive *and* to the cloud. |
| ♻️ **Getting files back** | Browse any backup like a folder, find a file by name across all of them, and put back one file or everything. | "I deleted last week's spreadsheet" → find it, restore it. |
| ☁️ **Cloud & syncing** | Connects to about 60 cloud and storage services through rclone, and keeps folders in step — one way, both ways, or as soon as something changes. **Same folders on all your computers**, like OneDrive, through a place you choose. | Keep Documents and Pictures the same on your laptop and desktop. |
| 📂 **Cloud drives as folders** | Opens a cloud drive or another computer's files as a normal folder on your computer. | Your cloud storage appears under `~/mounts/cloud`. |
| 📸 **Snapshots** | On ZFS and Btrfs disks, takes instant "photos" of a folder you can roll back to, and can copy them to a second machine. | Undo a bad update in seconds. |
| 🩺 **Health & alerts** | Watches your disks for early signs of failure, checks backups really can be restored, and sends alerts (Discord, email, ntfy, Gotify, webhooks). | A message on your phone if last night's backup failed. |
| 🖧 **Other computers** | Sets up secure (key-based) logins to your other machines, and shows the backup status of all of them in one table. | Back up a home server from your laptop. |
| 🗄️ **Disks** | Lists your drives, their health and space; formats, partitions and creates ZFS / Btrfs storage — with clear warnings before anything is erased. | Prepare a new USB drive for backups. |
| 🧰 **Rebuilding a computer** | Saves its own settings, and a stand-alone restore script, so a new or repaired computer can be set up again — with or without backupmanager. | After a disk failure: one script brings your jobs and your data back. |

**Optional extras** (turn on only what you need under 🧩 Plugins): a firewall helper, WireGuard VPN, virtual
machines, an uptime monitor for websites and services, Samba / NFS sharing, Syncthing, Docker and Podman, a
**practice lab** with throw-away virtual machines to learn on safely, and a **recovery rehearsal** that rebuilds
your setup in a sandbox to prove your backups work.

### What's at its heart

The **core** is five things: **backups, getting files back, syncing, snapshots and alerts** — and what keeps them
trustworthy (disk health, restore drills, the recovery scorecard, the config backup and restore kit). Everything
else is an optional extra you turn on only if you want it. New features have to make backing up or restoring
safer or easier; the aim is a tool that stays small enough to be safe.

### Safe by design

- **Your data and your passwords come first.** Anything that could erase or overwrite explains what will happen
  and asks you to type a confirmation; you're never silently blocked, and never surprised.
- **No lock-in.** Everything it sets up is an ordinary script, timer or settings line you can read, edit and run
  without it. Your backups keep running even if you remove backupmanager — see
  [what keeps working without it](#what-keeps-working-without-it), including which alerts.
- **Passwords stay private.** They're kept in files only you (or root) can read — never shown on screen, in logs
  or in the list of running programs.
- **It checks itself.** Restore drills, a recovery scorecard ("am I protected?") and a ransomware check ("can my
  backups be deleted?") tell you whether your backups would actually save you.

New here? See [Quick start](#quick-start) — one command to download, and a 🚀 Guided Setup that asks what your
computer is for.

## For the technically inclined

What backupmanager adds on top of the tools it drives:

- **Plain artifacts, no daemon.** Every job is a generated bash script plus a systemd user/system timer or a cron
  line. There's no background service of its own: uninstalling it leaves every job running. A config backup
  carries a stand-alone `backupmanager-restore.sh` (bash + python3) that rebuilds a machine and restores data
  without the app.
- **Sealed root jobs.** Anything root runs on a schedule (Backrest plans, root-cron syncs, ZFS/Btrfs snapshot
  schedules and replication, disk health) never reads, writes or executes anything in your home folder at run
  time. What it needs is copied into root-owned places when you save the job, and its alerts are handed back to
  you through a root-owned 📮 outbox delivered by a service running as you.
- **Secrets hygiene.** Repository passwords, cloud keys and logins in repository addresses never appear on a
  command line (`ps`, sudo's log): they go through files, environment or stdin. The activity log and the debug
  report are redacted; config backups can leave every secret out.
- **Multi-destination backups.** One job, several repositories (local + cloud), with "copy" mode so the cloud
  copy is made from the local one; restores prefer the destination you choose. Retention preview shows what a
  policy would delete before you apply it.
- **Proving backups work.** Scheduled repository checks (`--read-data-subset`), restore drills that restore random
  files and compare them with the live ones, and a full **recovery rehearsal**: a throw-away VM restored from your
  real backups, with your containers' databases loaded back in, checked and reported.
- **Wrong-drive and wipe-out protection.** `.sync` markers on both sides of every sync and breadcrumb ids on backup
  drives catch an unmounted or swapped drive before a mirror deletes everything; two-way syncs keep a baseline
  and stop on mass deletions; syncs that would loop through a mount are refused.
- **Application-aware backups.** Pre-backup steps dump PostgreSQL / MySQL / MariaDB / MongoDB / Redis containers and
  SQLite files consistently, pause or freeze services, wake a sleeping NAS (Wake-on-LAN) and put it back to sleep.
- **Snapshots and replication.** ZFS and Btrfs snapshot schedules with exact-prefix retention, and
  incremental `zfs send` / `btrfs send` replication to another host, with a dedicated SSH key and a narrow sudo
  rule on the receiving side.
- **Real-time sync.** `inotifywait` watchers with settle delays for local folders, polling for remotes, a shared
  limit on parallel transfers, and live progress.
- **Verified updates and modules.** Optional pages (practice lab, WireGuard, firewall, Samba/NFS sharing, Docker, Podman) are downloaded as
  modules pinned by SHA-256 and run only if the fingerprint matches; the self-updater checks what it downloads
  before swapping the one-file script.
- **One file, many pieces.** `backupmanager.py` is a single file you can copy to a rescue machine and run; it's
  built from ~85 source slices in `src/`, with 200+ headless tests (every page and button), a demo mode, and CI.

<details>
<summary><b>Full feature list</b> (every page, in detail)</summary>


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
  safe and unique (`rclone-mount-nas-media.service`, not `rclone-mount-nas:.service`), so one remote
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

  A job only runs when the recorded `.sync` safety marker exists on **both** sides (local folders
  and remotes); the editor can create both for you, and the table shows each side's status
  (✅ OK, ❌ none yet, 🚫 LOST, ⛔ REPLACED). A global
  limit on parallel rclone processes is shared by all jobs, plus Discord notifications and live
  progress/speed/ETA for running jobs. Syncs that would loop through a mount — e.g. syncing
  `~/mounts/nas` (a mount of `nas:media`) with `nas:media` — are blocked, and so is creating a mount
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
  clone, send to a file or remote) and automatic snapshot schedules with rotation (keep newest N
  and/or delete after N days, edit, prune now).
- **Btrfs:** subvolumes, mounts and properties; snapshots (take, restore as a writable copy, send)
  and automatic snapshot schedules with the same rotation options.

**WireGuard & monitoring** (SSH / Security)
- WireGuard tunnels (server or client), devices with QR codes, deploy to SSH hosts, and routing by network or
  by Linux user with a kill switch.
- Remote Health Monitor for opted-in hosts: CPU, memory, disks, network, GPU, temperature.

**Disks, mounts & permissions** (Filesystems & Volumes)
- Disks & Partitions: partition tables, partitions, formatting, wiping and mounting for disks, USB drives and
  ZFS volumes, using stable device names; the system/boot/home disks are protected.
- fstab → Add Mount: SMB, NFS or a local drive / partition / zvol.
- Ownership & Permissions: presets for common uses, with a preview of every command.

**Backrest → restic migration** (Restic: Backups & Schedules → 📥 Import from Backrest…)
- Turns Backrest plans into plain restic jobs that continue the same repositories and snapshot history,
  including Backrest's container paths, without re-uploading.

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
  `rclone config`), then restore — that brings back all your other remotes. Encrypted archives ask for
  their passphrase.
- Scheduled config backups to several remotes and local folders at once (a USB drive is skipped while
  it isn't plugged in), with optional encryption, rotation (keep newest N / delete after N days) and
  Discord alerts on failure; **Prune Old Backups…** cleans up a folder by hand.

**Copy buttons** use `wl-copy` (Wayland) or `xclip`/`xsel` (X11) and read the clipboard back to
confirm the copy worked; if they can't (e.g. over SSH), they say so instead of pretending, and the
dependency dialog's **🖥️ Show in Terminal** prints the command so you can select it with the mouse.

**Local or remote?** A badge at the top left always shows where backupmanager is running: green
**🖥️ LOCAL · hostname**, or orange-red **🛰️ REMOTE · hostname · IP** when you're on a machine over SSH or mosh
(the window title says so too). It's detected from the SSH session — including under sudo or inside tmux —
and About shows where you connected from.

**Manage other machines:** SSH → Open a Session → **🛰️ Manage Remote System** runs backupmanager on the
selected host, so every feature (shares, fstab, rclone, mounts, syncs, backups, Tool Updates) works there with
that machine's own distro detected. It checks the host's Python (3.10+) and installs or updates this version at
`~/.local/bin/backupmanager.py` (checksum-verified, previous copy kept as `.bak`, never downgrades), sharing one
SSH connection so you type a password at most once. **📦 Deploy to Hosts…** installs or updates it on several hosts at once
without opening it, can add a `backupmanager` command there, and can make it start when you log in over SSH —
*ask each time* (no after 30 s) or *every time* (Enter within 3 s gives a plain shell). That's a marked block
at the end of `~/.bashrc` / `~/.zshrc` (original backed up) that only runs for an interactive `ssh host` — never
for scp, rsync, sftp, commands run over ssh, or tmux/screen. **🧹 Remove from Host…** undoes it (optionally
deleting the script too). **🔍 Check Remote Versions** shows each key-based host's version and login setting.

**Network Shares:**
- **fstab: Mounts & Network Drives** — lists `/etc/fstab` with each entry's state (mounted, on access,
  disabled). Guided **Connect SMB / Windows Share…** and **Connect NFS Share…** ask for the server, list its
  shares/exports when it allows it, and choose where it appears, who owns the files, the SMB/NFS version and
  when to mount (on first access by default). The connection is test-mounted before anything is saved. SMB
  passwords go in a root-only file under `/etc/backupmanager/credentials/`, never in fstab. Network entries get
  `_netdev,nofail` and a 30 s timeout so an offline NAS can't hang booting. Edit, enable/disable (comment
  out), remove, mount and unmount any entry; system entries (`/`, `/boot`, swap…) need extra confirmation, and
  an entry for a disk that isn't connected is refused without `nofail`. Every change is checked with
  `findmnt --verify` (only new problems block it), the previous fstab is kept (last 10) and can be restored.
- **SMB: Share a Folder** — guided Samba share: folder, name, and who may connect — named users (Samba
  passwords asked for in the terminal), named users **plus anonymous read-only access**, or full guest access —
  and an optional allowed network. The password-less choices show a security warning you must confirm, add
  `map to guest = bad user` to `[global]` if it isn't set, and offer (unticked) to make the folder readable by
  "others" when it isn't. Shares live in `/etc/samba/backupmanager-shares.conf`
  (included from `smb.conf`, which is created on Arch where the package has none), are checked with `testparm`,
  and the right service (`smbd` / `smb`) and SELinux label (`samba_share_t`) are handled. Your firewall is
  only changed if you opt in: the wizard warns when firewalld/ufw may block Samba and offers an unticked option. **How to Connect** shows the Windows/macOS/Linux addresses.
- **NFS: Share a Folder** — guided export: folder, allowed machines (your LAN suggested), read-only, and how
  remote users map (root squash, everyone as the folder owner, or trusted root). Written to
  `/etc/exports.d/backupmanager.exports`, applied with `exportfs -ra` and rolled back if rejected; service
  `nfs-kernel-server` / `nfs-server` is handled, and the firewall only with your opt-in.
- All root changes run in the terminal so you see every command; your own `/etc/exports` and `smb.conf`
  shares are shown but left alone.

**Tool Updates:** Logs & System → Tool Updates lists each tool backupmanager uses (rclone, restic, Borg,
Kopia, ZFS, btrfs-progs, FUSE, …) with the installed version, what your distro's repositories offer and the
newest upstream release. It knows how each one was installed (distro package, AUR, or a manual binary such as
rclone's own installer), flags versions too old for backupmanager, ZFS tools that don't match the loaded
kernel module, and updates that would break things (Borg 2 is held back). Each tool has notes on what to
watch for before updating (e.g. never `zpool upgrade` a pool GRUB boots from; rclone before 1.76 loses
OneDrive for Business downloads after April 2027). Updating runs your package manager in the terminal —
`apt-get install --only-upgrade`, `dnf upgrade`, or a full `pacman -Syu` on Arch (with held packages
`--ignore`d) — or `rclone selfupdate` / `restic self-update` for manual binaries, then offers to restart
rclone mounts and real-time syncs. On Debian/Ubuntu/RHEL, where the distro's rclone is too old, it can
install rclone.org's own .deb/.rpm. A daily background check (can be turned off) tells you when something
needs attention.

**Updates:** backupmanager checks GitHub for a newer version (at most once a day; Logs & System →
Check for Updates to check now, install, skip a version or turn the check off). Updating keeps the
previous file as `backupmanager.py.bak-<version>`.

**Throughout:** each page checks the tools it needs. A flashing indicator in the top bar shows
anything missing and installs it the right way for your distro (see Supported distributions).

</details>

## You never depend on backupmanager

backupmanager is a guide that **writes ordinary files for you** — bash scripts, systemd user / system units, cron
lines, fstab entries, rclone remotes. Everything it sets up keeps working if you delete it, and every file is
plain text you can read and edit.

To rebuild a computer **without** it, use the config backup plus `backupmanager-restore.sh` — a standalone bash
script that's saved next to every config backup (and inside it, and in `tools/` here):

```bash
bash backupmanager-restore.sh backupmanager-config-<host>-<date>.tar.gz.gpg      # asks before each step
bash backupmanager-restore.sh ARCHIVE --yes            # no questions (settings only)
bash backupmanager-restore.sh ARCHIVE --data           # …and put the data back from the newest backups
bash backupmanager-restore.sh ARCHIVE --dry-run        # just show what it would do
bash backupmanager-restore.sh ARCHIVE --data --from=local   # jobs with several destinations: restore from the USB / local one
```

It unpacks the archive (asking for the passphrase), installs rclone / restic / borg / fuse with your package
manager, puts back the rclone remotes, repository passwords, scripts, systemd units, SSH config & keys and
root files (an existing different file is kept as `*.before-restore-<date>`), adds only the **missing** fstab and
crontab lines (shown first), turns timers and mounts back on as they were, and — with `--data`, after you type
"I agree" — restores each job's newest backup to where its files were. Needs only bash, tar and python3 (gpg for
encrypted archives).

### What keeps working without it

| Keeps working with backupmanager removed | Needs backupmanager's helper copy (`~/.config/backupmanager/bin/backupmanager.py`) |
|---|---|
| Your backup jobs (restic, Borg, Kopia, tar), syncs, snapshot schedules and replication: plain scripts + systemd timers / cron | Scheduled **config backups** and **restore drills** (their timers run that copy) |
| **Every alert:** Discord, ntfy, Gotify, email, the JSON webhook and Apprise (when it's installed), from your own jobs **and** from jobs root runs (the 📮 outbox), sent by `bm-alert.py`, a small helper in plain Python | The uptime monitor, "a backup is overdue" alerts and the status web page |
| Check-ins to a monitoring service (`bm-checkin.sh`) | Extras on top of an alert: Prometheus metrics, the "unusual backup size" check, the AI explanation of a failure |
| Logs and status files, and the restore kit (`backupmanager-restore.sh`) | |

`bm-alert.py` is written by backupmanager from its own alert code (one implementation, not a copy that can drift),
needs only the computer's `python3`, and reads your settings and passwords from your private files when it runs. The
helper copy of backupmanager is kept separately from the one you downloaded, so deleting or moving your own copy
changes nothing.

## Requirements

- Linux with **systemd** (user services are used for mounts, the sync daemon and backup timers)
- **Python 3.10+**
- Everything else (rclone, restic, borg, kopia, zfs, btrfs-progs, inotify-tools, …) is optional
  and only needed for the pages that use it. The app tells you what's missing.

### Compatibility

<!-- compat:start -->
Python 3.10 or newer · systemd (timers, user services, systemd-run) · util-linux (setpriv, lsblk) · sudo. Two-way sync needs rclone 1.66+, repository repair restic 0.16+ (the app offers newer versions when the distro's are older). Kernel: no minimum of its own — any kernel these releases ship. ZFS needs an OpenZFS build that matches your kernel (rolling distros can run ahead of it).

| Distro | Releases | Status | Notes |
|---|---|---|---|
| Ubuntu | 22.04, 24.04, 26.04 LTS | tested on 24.04 | the packaged rclone is older than 1.66 on 22.04 and 24.04 (restic 0.12 on 22.04): the app offers the official newer builds |
| Debian | 12 (bookworm), 13 (trixie) | supported | 12's rclone (1.60) and restic (0.14) are older: the app offers newer builds. ZFS from contrib (zfs-dkms) |
| Linux Mint | 21.x, 22.x | supported | as its Ubuntu base (22.04 / 24.04) |
| Fedora | the two current releases | supported | new kernels can arrive before OpenZFS supports them — wait before rebooting a ZFS machine |
| RHEL / Rocky / AlmaLinux | 9, 10 | 9: extra step · 10: supported | 9 ships Python 3.9: `sudo dnf install python3.12`, then run the app with `python3.12`. EPEL is enabled for you |
| Arch / Manjaro / EndeavourOS | rolling | supported | ZFS from the AUR (zfs-dkms); Kopia as kopia-bin |
| openSUSE | Leap 15.6, Leap 16.0, Tumbleweed | 15.6: extra step · 16.0 / Tumbleweed: supported | 15.6 ships Python 3.6: `sudo zypper install python311`, run with `python3.11`. Package names are best-effort |
| Pop!_OS | 22.04, 24.04 | supported | as its Ubuntu base |
| Raspberry Pi OS (64-bit) | Debian 12 / 13 based | supported | Borg/Kopia compression is slower on a Pi; ZFS needs 4 GB+ RAM |
| Zorin OS | 17, 18 | tested on 18.1 | as its Ubuntu base (22.04 / 24.04) |

Not supported: distros without systemd (Alpine, Void, Gentoo with OpenRC, Devuan, antiX), WSL without systemd (WSL 2 with systemd turned on works), macOS and the BSDs.
<!-- compat:end -->

How missing tools are installed: `apt-get` (Debian family; Kopia needs its own apt repo), `dnf` (Fedora; RHEL family with **EPEL** enabled automatically), `pacman` (Arch; Kopia and ZFS through paru/yay from the AUR), `zypper` (openSUSE, best-effort package names). The detected distro is shown in
the dependency dialog and in About. On SELinux systems (Fedora/RHEL) files written to `/etc` are
relabelled with `restorecon`.

First run on Fedora/RHEL/Arch: if the Python virtual environment can't be built, the app offers to
install `python3-pip` (Fedora/RHEL) or `python-pip` (Arch); on Debian/Ubuntu it's `python3-venv`.

## Quick start

```bash
curl -O https://raw.githubusercontent.com/sudoicezen/backupmanager/main/backupmanager.py
chmod +x backupmanager.py
./backupmanager.py
```

Check which version you have with `./backupmanager.py --version` (it's also shown in the title bar).

On first start it offers to install itself as a command: it copies itself to `~/.local/bin/backupmanager.py`
and makes `backupmanager`, so from then on you just type `backupmanager` (also under Check for Updates ›
📌 `backupmanager` Command…). That's the same place it uses when you install it on another computer over SSH.

On first run the script creates a private virtual environment in `~/.config/backupmanager/venv` and
installs Textual there. It asks before running anything with `sudo`.

Then **🚀 Guided Setup** asks what the computer is for — backups, cloud & sync, storage, network, containers,
monitoring, the practice lab and recovery rehearsal — with whatever it finds installed already ticked. Only what you
pick goes in the menu; change it any time under *🧩 Plugins › 🚀 Guided Setup*.

### Keys

| Key | Action |
|---|---|
| `m` | Open the menu (categories → utilities) |
| `F1` | Help for the current page |
| `Enter` on a row | Everything you can do with that item (job, disk, rule…). A page's **≡ Actions** holds what works on the whole page |
| `Ctrl+P` | Jump to any page or button by typing part of its name |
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
| `/etc/backupmanager/backrest/` | Passwords and settings of migrated Backrest plans (root only) |
| `/var/log/backupmanager/` | Logs of migrated Backrest plans |
| `~/.config/backupmanager/cfgbak-passwords/` | Passphrases of scheduled, encrypted config backups (mode 600) |
| `~/.config/backupmanager/bin/backupmanager.py` | Copy of the script that the scheduled config backups run (kept up to date) |
| `~/.config/systemd/user/backupmanager-cfgbak-*` | Scheduled config backup timers |
| `~/.config/backupmanager/freeze-reports.log` | Diagnostics if the UI ever becomes unresponsive |

## Safety notes

- Sync jobs only run when both sides contain a `.sync` marker file, and backups only for marked
  sources. This stops an unmounted drive's empty folder (or a wrong remote path) from wiping the
  other copy. The marker itself is never synced.
- Each marker has a random id, and backupmanager records it (in `~/.config/backupmanager/sync-markers/`,
  with when it was made and which disk/mount the folder was on). A marker that disappears is
  **LOST**; a different one in its place (a fresh `touch .sync`, a copied marker) is **REPLACED**.
  Either blocks every job using that folder, and backupmanager never recreates it on its own —
  *Create Missing .sync Markers* only fills folders that never had one, and refuses folders whose
  drive, fstab mount or rclone mount isn't mounted. When a drive comes back, its marker matches
  again and jobs carry on. If the folder really did change, **🛟 Lost .sync Markers…** (Sync page)
  shows what was recorded next to what's there now (item count, which disk it's on) and only
  re-establishes the ones you tick; two-way jobs then rebuild their baseline, which deletes nothing.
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

## Signed releases (optional)

To make your computers accept only updates you signed:

1. After the last change of a release, run `tools/sign-release.sh` (uses `~/.ssh/id_ed25519`, or pass another
   private key). It writes `SHA256SUMS` and `SHA256SUMS.sig`; commit and push both with the release.
2. On each computer: *Logs & System › Check for Updates › 🔏 Signed Updates…* and trust that key's **public**
   key (`.pub`).

From then on an update that isn't signed by that key — or doesn't match `SHA256SUMS` — is refused and nothing
changes. Plugins are already pinned by checksum inside the script, so they're covered too.


## Working on the code

`backupmanager.py` ships as **one file** on purpose: one download installs it, the updater swaps that one
file, and you can copy it to a rescue machine and run it. To make it readable and reviewable, the same code
also lives in [`src/`](src/) as ~80 pieces by topic (`src/lib/` — features, `src/app/` — the screens,
`src/main.py` — start-up), listed in order in `src/PARTS`. Joining them gives back `backupmanager.py` byte for byte.

- Edit a piece in `src/`, then `python3 tools/build.py` to rebuild `backupmanager.py`.
- Or edit `backupmanager.py` directly, then `python3 tools/build.py --split` to update `src/`.
- `python3 tools/build.py --check` — CI runs it and fails if the two don't match. Commit both.

The pieces are slices of one file, not separate modules: they share one namespace, and those in `src/app/` are
methods of `BackupManagerApp` (so they start indented). Tests: `cd tests && python -m pytest -q`.

**Built modules.** Big features nobody needs on a rescue machine are kept out of the one file. The pieces after an
`@module <name>` line in `src/PARTS` are built into `modules/<name>.py` instead. Today that's `vmlab` (the practice
lab and the recovery rehearsal), `wireguard`, `firewall` and `sharing`. The build writes each module's SHA-256 into `MODULE_INDEX`. The app downloads a
module from this repository only when you turn on a plugin that uses it, and runs it only if its fingerprint
matches. The pages' layout stays in the main file, so without the module they show an "📦 Install" button. A
`modules/` folder next to the script (a git checkout) is used as it is, with no download.

## Screenshots

Made by the demo mode (`./backupmanager.py --screenshots`) — a made-up home server, refreshed on every push.

| | |
|---|---|
| ![Home](https://raw.githubusercontent.com/sudoicezen/backupmanager/screenshots/01-home.svg) | ![Menu](https://raw.githubusercontent.com/sudoicezen/backupmanager/screenshots/02-menu.svg) |
| ![All my backups](https://raw.githubusercontent.com/sudoicezen/backupmanager/screenshots/04-all-my-backups-job-menu.svg) | ![Recovery scorecard](https://raw.githubusercontent.com/sudoicezen/backupmanager/screenshots/05-recovery-scorecard.svg) |
| ![Recovery rehearsal report](https://raw.githubusercontent.com/sudoicezen/backupmanager/screenshots/06-recovery-rehearsal-report.svg) | ![Uptime monitor](https://raw.githubusercontent.com/sudoicezen/backupmanager/screenshots/08-uptime-monitor.svg) |
| ![Restic](https://raw.githubusercontent.com/sudoicezen/backupmanager/screenshots/09-restic.svg) | ![Snapshot browser](https://raw.githubusercontent.com/sudoicezen/backupmanager/screenshots/10-snapshot-browser.svg) |

More: [every page on the screenshots branch](https://github.com/sudoicezen/backupmanager/tree/screenshots).

## Changelog

The newest releases are below; the full history is in [CHANGELOG.md](CHANGELOG.md).

<!-- recent-changes:start -->
### 2026.12.10.130 — bridge-1

- **Settings now carry a format number, and this release is the "bridge".** Over time backupmanager has collected
  many small fix-ups that update settings and job scripts written by older versions (alert channels, the old
  single sync service, hooks added to old scripts…). Every start runs them all, even on setups that never needed
  them. From now on, once they've all run cleanly, your settings are stamped "format 1". A new setup starts there.
- *Why:* a later release can then remove the old fix-up code, keeping the program smaller and easier to keep safe,
  without leaving anyone behind. A setup that hasn't been through this release is recognised, nothing is changed,
  and you're offered to run this version (the bridge, kept in git as `bridge-1`) once before going on. This release
  removes nothing. The fix-ups that patch scripts now run one after another, so two never write the same script at
  the same time.
- From review, the stamp is strict, because a wrong one could later skip a fix-up your setup still needs. Every
  fix-up now records any script it couldn't read or write; then nothing is stamped, and the next start tries
  again. With Backrest plans, it also waits until root's copies of their scripts are put right (that needs sudo
  once). A settings file that was unreadable and replaced isn't treated as a new setup, because the old job
  scripts are still there. A malformed format number can't stop the app from starting.

### 2026.12.10.129

- **📁 Same folders on all my computers** (Sync page › ≡ Actions): your Documents, Pictures, Videos and Music,
  kept the same on every computer you use, through one place you choose (Seafile, Nextcloud, OneDrive, Google
  Drive, your own server…), like OneDrive. Run it on each computer: the first fills the place, the next ones join
  it, and their first run merges both sides without deleting anything.
  - It uses your desktop's own folder names (`Dokumente`, `Images`…). Desktop and Downloads are optional and kept
    **per computer** (`machines/<name>/…`), so one laptop's desktop doesn't land on another's.
  - Each folder becomes an ordinary two-way sync job that you can edit or remove like any other. Its "Skip these"
    list starts with what's best left out, each with its reason: drives mounted inside, caches, other jobs'
    folders, and the lock files of open documents (`~$*.docx`, `.~lock.*#`), which only make conflicts between
    computers.
  - **Asked once for all the folders:** 🔐 encrypt, 🏠 "I trust it" (plain files you can edit in its web page), or
    plain. A place another computer already uses with plain files is joined as it is: encrypting would need the
    same encrypted remote and passwords on every computer, and the guide says so.
  - **Old versions:** if the place keeps its own history (Seafile, Nextcloud, OneDrive, Dropbox, Google Drive…),
    the guide names it as your undo. Either way it ends by offering a backup of the folders. *Why:* a sync is not a
    backup, because a deletion or a scrambled file reaches every computer.
- **From review, for every two-way sync job:** a first run, or a rebuilt baseline, settles a file that differs
  on the two sides by keeping the newer copy. Until now the other copy was simply overwritten. It's now kept in a
  dated `.backupmanager-kept` folder beside that side (a remote) or with the job's own state (this computer).
  That's done with rclone's backup-folder options, so it needs rclone 1.66 or newer; older rclone works as
  before. Existing two-way jobs get this when their scripts are rewritten.
  Kept copies stay as private as the files were (even for jobs root runs). Absolute paths on a remote stay
  absolute. Every job skips `.backupmanager-kept` folders, so a job that syncs a parent folder doesn't copy them
  around.
- From review, for the guide: the shared folders get the same name on every computer (`Documents`, `Pictures`…),
  whatever each computer calls them locally, so a German and an English computer meet. You give this computer a
  name for its own Desktop / Downloads, and you're asked if that name is already used there (fresh installs are
  often all called `ubuntu`). If the place already holds encrypted folders from another computer, you're asked to
  set up the encrypted remote with the SAME passwords. A new key, or plain copies next to them, would split or
  undo them. A chosen folder inside another (Downloads in Documents) is skipped by the outer job.
- **Fixed (owner's report): the Setup Doctor said a Backrest plan's password file was missing while its backups
  worked.** Backrest plans keep their passwords in a folder only root may open. When sudo needed your password,
  the check couldn't look, and reported that as "missing". Now not knowing is said as such ("🔒 not checked: only
  root may look there"). A file that's really missing, in a folder you may look into, is still ❌. "What this job
  made" shows the same.

### 2026.12.10.128

- **When a job with several destinations fails, the log and the alert now say which one, and why, in plain
  words.** Before, the summary said "✗ b2:bucket (backup exit 1)", and the real cause was buried in the tool's
  output. Now it says, for example:
  - "✗ b2:bucket - login rejected - it may have expired: reconnect the remote (… invalid_grant …)"
  - "✗ /mnt/usb/backups - no space left there (…)"
  - other reasons: wrong password, locked by another run, can't reach it (network, server or drive), no repository
    there (wrong address or not the right drive), not allowed to read or write there, a folder or file isn't there.
  - When none of those fits, the tool's last error line is shown as it is.
  The tool's own line is always kept in brackets, so nothing is hidden. Each destination's reason comes only from
  its own part of the log, so a second destination's line never repeats the first one's problem.
- **Unreadable files are named.** "Backed up, but 3 file(s) couldn't be read - e.g. /home/alex/.ssh/agent.sock:
  permission denied". Before, restic and Backrest only said "some files couldn't be read".
- This covers restic, Borg, Kopia and tar jobs, Backrest plans, and sync jobs (each destination's line names it).
  Logins in repository addresses stay hidden, as before.
- From review: only lines that report a problem are used. Progress lines like "401 files 1.1 GiB", or a file
  called "forbidden.txt" in a copy list, can no longer decide the reason. After retries the last error counts.
  A bare "HTTP 401 / 403" is now recognised, with a pattern every `grep` understands (Alpine's included). A
  repository that was never set up says so.
- *Existing jobs* get the clearer messages when their scripts are next written (editing the job, or 🩺 Setup Doctor
  › 🔄 Rewrite All Job Files). Nothing else about them changes.

### 2026.12.10.127

- **The daily health check also warns before a sync destination fills up.** When a place your syncs copy to has
  less than 10% free, you get "💾 A place your syncs use is almost full" (one line per disk or remote). Drives that
  aren't plugged in are left alone. Syncs keep no size history, so the plain level is what counts.
- **Cloud backup destinations are watched too**, where the provider reports its free space (Google Drive,
  OneDrive, Dropbox, SFTP…): "fills up in about N days" now covers them, not only local disks.
- *Why there's no daily "spending guard" for Backblaze B2 / S3:* finding out how much is stored there means listing
  the bucket, and that listing is billed too, every day. The monthly report already shows each backup
  repository's size from its own statistics, at no cost.
- Turned on with "Overdue-backup alerts" (Notifications), like the space forecast it joins.
- From review: the provider is asked for free space only when a job's growth gives something to forecast, and only
  once per remote. restic's own addresses (`azure:`, `gs:`, `swift:`…) and Borg / SSH logins (`me@nas:repo`) are
  never sent to rclone, where a same-named remote would give the wrong numbers. Each part of the daily check runs on
  its own, so a surprise in one can't stop the digest or the monthly report.

### 2026.12.10.126

- **📏 Will it fit? After you add a sync or backup job, the app measures it in the background** (up to 30 seconds,
  from file sizes and modification dates; no file is read) and tells you once:
  - how much it copies;
  - how much changes a day (from the last 7 days);
  - how much is free where it goes (the disk, or the provider's figure when the provider gives one).
- If the first copy won't fit, or would leave less than 10% free, you get a clear warning with what to do (a
  bigger place, skip or exclude big folders, keep fewer old backups). Nothing is changed for you. The job's skip
  list and drives mounted inside are left out of the count.
- **Pay-per-use storage** (Backblaze B2, S3, Azure, Google Cloud Storage…) has no "free space", so the check says
  what's billed instead: the stored size, the fact that every request is billed (many small files cost more), and
  that B2 keeps old file versions unless a lifecycle rule removes them. For syncs and tar it adds that each run
  copies whole changed files, while restic stores only the changed pieces. *Why no prices:* they change, and a
  wrong figure in a backup tool is worse than none.
- tar jobs are reminded that every run writes the full size.
- From review: a destination in a folder only root may open no longer crashes the app (the check runs in the
  background, so any error there is caught). A backup of `/` isn't measured through `/proc`, where one file claims
  to be 128 TB; kernel and memory file systems inside are skipped. An unplugged USB drive says "isn't mounted, the
  space can't be checked" instead of reporting the system disk's space. Hard links count once. The 30-second limit
  is kept inside big folders too. `rclone:` destinations get their pay-per-use notes. For restic, Borg and Kopia, a
  "may not fit" warning says the real first backup is usually smaller.
<!-- recent-changes:end -->

## License

MIT — see [LICENSE](LICENSE).
