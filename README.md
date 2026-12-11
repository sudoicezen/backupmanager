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
| ☁️ **Cloud & syncing** | Connects to about 60 cloud and storage services through rclone, and keeps folders in step — one way, both ways, or as soon as something changes. | Mirror Photos to a NAS; keep a folder the same on two machines. |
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
anything missing and installs it the right way for your distro (see Compatibility, under Requirements).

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
| Ubuntu | 22.04, 24.04 LTS | supported (tested on 24.04) | the packaged rclone is older than 1.66 (two-way sync) and 22.04's restic is 0.12: the app offers the official newer builds. A snap-installed rclone can't read its settings: use the .deb |
| Linux Mint / Zorin OS / Pop!_OS | built on Ubuntu 22.04 / 24.04 | supported (tested on Zorin 18.1) | as their Ubuntu base |
| Debian | 12 (bookworm), 13 (trixie) | supported | rclone is older than 1.66: the app offers a newer build. ZFS is in contrib (zfs-dkms + headers). Installed with a root password, Debian has no sudo: install it first (the app says how) |
| Fedora | the two current releases | supported | SELinux enforcing: handled (not yet checked on a real machine). ZFS: install kernel-devel first; new kernels can arrive before OpenZFS supports them — wait before rebooting a ZFS machine |
| Arch Linux | rolling | supported | installing a tool also updates the system (Arch has no partial upgrades). ZFS (zfs-dkms) and Kopia from the AUR; cron (cronie) isn't installed by default |
| Manjaro / EndeavourOS | rolling | should work | as Arch; Manjaro's ZFS comes as linuxXY-zfs for its own kernels |
| openSUSE | Tumbleweed, Leap 16 | should work | SELinux enforcing: handled (not yet checked on a real machine); sudo may ask for root's password. Leap 16 has no official restic / borg package: use the official builds. Leap 15.6 is past its end of life: not supported |
| Rocky / AlmaLinux / RHEL | 9, 10 | should work | 9 ships Python 3.9: install python3.12 (the app then starts with it on its own). EPEL + CRB are turned on for you. No Btrfs in RHEL / Rocky kernels (AlmaLinux 10.1+ has it); Syncthing isn't in EPEL 9 |
| Raspberry Pi OS (64-bit) | Debian 12 / 13 based | should work | Borg/Kopia compression is slower on a Pi; ZFS needs 4 GB+ RAM |
| Fedora Silverblue / Kinoite, openSUSE Aeon | image-based | partly | jobs work; tools can't be installed from the app: rpm-ostree install / transactional-update pkg install |

Not supported: distros without systemd (Alpine, Void, Artix, Devuan, Gentoo with OpenRC, antiX), NixOS and SteamOS, WSL without systemd (WSL 2 with systemd turned on works), macOS and the BSDs. The app says so when it starts on one.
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
### 2026.12.10.165

Fixes from researching every supported distro: Debian/Ubuntu (with Mint, Zorin and Pop!_OS), Fedora, Rocky/Alma/RHEL,
Arch (with Manjaro and EndeavourOS) and openSUSE. This changes job files, so the app asks once to write them again:
say yes. The compatibility table (README › Requirements) now states what's supported, what should work and what
isn't supported.

**Jobs that could fail without telling you:**
- **Root jobs on SELinux systems** (Fedora, Rocky/Alma/RHEL, openSUSE Tumbleweed and Leap 16): Backrest plans, their
  checks, replication, snapshot schedules and disk health. systemd started their scripts directly, and SELinux treats a
  script in `/usr/local/lib` as a library that may not be run. The job never started, and no alert said so. They now
  start through `/bin/bash`, which only reads them.
  - This comes from reading the SELinux policy. It hasn't been seen on a real machine yet: a Rocky VM check is next.
- **After a release upgrade** (Ubuntu 22.04→24.04, Mint 21→22, Debian 12→13), the app's private Python pointed at a
  different Python version. Rebuilding it then failed, so every timer that runs the app stopped until you opened it,
  including the uptime monitor. The rebuild now uses the system's own Python.
- **Units now run the app with its own Python**, never a bare `python3`, which is 3.9 on Rocky/Alma 9 and too old.
- **Alerts from root jobs on openSUSE Leap 15** (system Python 3.6) were lost. They now use a Python that can send them.
- **Restored cron jobs** never ran on Arch, Fedora and openSUSE, because the restore kit didn't start the cron service.
  It does now.
- **SSH hardening on openSUSE Tumbleweed / Leap 16:** the distro's sshd settings live in `/usr/etc`, and
  `/etc/ssh/sshd_config` may not exist. The app created one, so sshd lost every distro default, `Subsystem sftp`
  included, and SFTP backups stopped. It now leaves that file alone there.

**Getting started:**
- **Rocky/Alma 9 (Python 3.9):** the app starts itself with a newer Python when one is installed, and otherwise
  says to `dnf install python3.12`. The right pip package is installed for it.
- **Debian installed with a root password** has no sudo. The app crashed on first start; it now says what to run as
  root. Inside the app, an action that needs sudo says how to get it.
- **Arch:** installing a tool also updates the system in the same step, because Arch doesn't support installing
  against an old package list (failed downloads, mixed versions). pacman shows what it will do and asks.
- **openSUSE:** the app installs the package that gives Python's venv its pip. Older installs ask for root's password
  at sudo, and the app now says so.
- **Systems without systemd** (Alpine, Void, Artix, Devuan) and **image-based ones** (Silverblue, Aeon, NixOS,
  SteamOS) are told so at start and in the Doctor. The app no longer offers to install systemd.

**Package notes, per distro:**
- **ZFS:**
  - Debian: needs contrib and kernel headers.
  - Fedora: install kernel-devel first, and Secure Boot needs the module signed.
  - Arch: installs the kernel headers zfs-dkms needs.
  - Manjaro: uses its own linuxXY-zfs packages.
  - Ubuntu: a newer HWE kernel's module is no longer reported as a problem.
- **Rocky/Alma:** EPEL now covers apprise, ufw, qrencode and ntfs-3g, and CRB is turned on with it. Btrfs (not in
  RHEL/Rocky kernels), Syncthing (not in EPEL 9) and Docker each get a note.
- **Kopia** is in Tumbleweed's own repositories.
- **A snap-installed rclone or restic** is flagged. It can't read its settings in your home folder, or root's
  folders, and `rclone mount` doesn't work in it.
- **The WireGuard `resolvconf` hint** names the right package for each distro.
- **Desktop popups** say when notify-send isn't installed.
- **The firewall module** is also detected by firewalld.
- **Restic "copy to a second repository" jobs** warn when restic is older than 0.14 (Ubuntu 22.04's is 0.12).

**Restore kit:**
- installs `tar` when it's missing (Rocky/Alma minimal installs)
- turns on EPEL and CRB on Rocky/Alma before installing restic, rclone or borg
- starts the cron service
- warns when the distro's rclone is too old for two-way syncs

**Btrfs:**
- A snapshot schedule warns about subvolumes mounted inside its folder (openSUSE's `/home` and `/var`, Arch's
  `@home`). A Btrfs snapshot doesn't include them.
- A folder's existing `.snapshots` (usually snapper's) is never used for this app's snapshots.

**SELinux:**
- Restore drills no longer fail just because restic can't set SELinux labels in the test folder (restic 0.17+;
  not checked on a real system yet).
- Sharing a folder installs `semanage` when it's missing. Labels set the fallback way are lost at the next full
  relabel.

### 2026.12.10.164

Two extra options, picked by the owner.

**💾 Back up an encrypted disk's header** (Disks page → Enter on an encrypted disk)
- The first megabytes of a LUKS disk hold the keys its passwords unlock. If they're damaged (a bad sector, a tool that
  wrote to the wrong disk), the data can't be opened, even with the right password. A copy brings the disk back.
- The copy is saved in your settings folder, readable only by you, and filed with your passwords. A config backup
  carries it only when it includes passwords, so keep those encrypted.
- With the copy, any password the disk had when it was saved still opens the disk, even after you change it. The
  dialog says so: after changing a password, save a new copy and delete the old one.
- The restore kit says how to put a copy back. The Doctor notes an encrypted disk that has no copy.
- Root writes the copy only into a folder of its own, and the app then copies it out as you. Root never writes into
  your folder, because a link swapped in there could turn root's write into one on any file.

**🔑 Scheduled jobs with an encrypted rclone config** (Doctor → the "rclone settings" row)
- Type the password once. It's checked against your rclone settings, then stored in a file only you can read. Jobs
  that run on their own read it into rclone's environment, never onto a command line. Root's jobs get root's own copy.
- The trade-off, said in the dialog: anything running as you can read it, the same as an unencrypted config. The
  encryption still protects copies of the settings that leave this computer.
- Saving it writes every job's files again, so existing jobs pick it up. Nobody else gets a new rewrite prompt.
- If the stored password stops working (you changed it), the Doctor shows it in red, and a failed run's hint says to
  store it again. Removing it removes root's copy too.

**Checked on real tools:**
- cryptsetup: saving a header copy, a damaged header that no longer opens, and the restore command opening it again,
  all on a test file.
- rclone 1.76: an encrypted config opened by the right password, refused with a wrong one, and opened by a job script
  through the stored file.

### 2026.12.10.163

The rest of the research follow-ups: app-only, so no job files to rewrite.

- **Doctor:**
  - It warns when your rclone settings are encrypted and cloud jobs run without you (on a schedule or in real time).
    Such a job can't type the password, so it fails.
  - It notes a Google Drive remote that uses rclone's shared Google app, which Google limits and rclone is retiring.
  - It notes a B2 bucket that may keep (and bill) every deleted file as an old version.
  - Both notes also find a remote used through an encrypted remote.
- **Failed-run hints** now cover:
  - a cloud login that ran out (`invalid_grant`): reconnect it
  - encrypted rclone settings
  - a server that redirects from https to plain http, which rclone 1.76+ refuses
- **New encrypted remotes on OneDrive or Dropbox** use rclone's shorter spelling for encrypted names, so longer file
  names fit. Existing remotes are unchanged.
- **Desktop popups** now also work on systems without systemd's per-user message bus. The address is read from one of
  your own desktop programs.
- **WireGuard:** saving a tunnel now warns when:
  - it sets DNS but no `resolvconf` command is installed, so the tunnel wouldn't come up
  - the server is given by name while its address is kept outside a full tunnel, since a changing address would cut the
    tunnel off
- **Samba:** the guest-share note explains that a mistyped user name logs in as a guest.

**Left out:** a Doctor row for restic snapshots under this computer's old name. Finding them means opening every
repository, which is too slow for the Doctor. The Integrity check is the place for it if it's wanted.

### 2026.12.10.162

The follow-ups to last release's research: the recommended ones plus the smaller fixes that touch job scripts. This
changes job scripts again, so the app asks once more to write your job files: say yes.

**ZFS replication**
- **A transfer cut off midway is resumed.** A network drop during a big first copy used to mean starting over from
  zero. What arrived is now kept on the copy, and the next run carries on from there before making a new snapshot.
  - If resuming fails again, what arrived stays for the run after.
  - Only a part that can't be resumed at all (its snapshot gone here) is thrown away and sent again.
  - With a protected copy, that last step is left for you to do on that machine.
- **A tiny bookmark is kept after each run.** If the replication snapshots here are deleted (by hand, or by another
  tool), the copy carries on from the bookmark instead of needing a full resend.
- **"Protect the copy's history"** (new replications, ZFS): the other machine lets this one only add snapshots, and
  each arriving snapshot is held there. If this computer is ever taken over, it can't delete the copy's history.
  - The copy then keeps every snapshot. The setup text shows how to thin them on that machine.
  - Holds were used because the stricter "receive:append" right isn't in most ZFS versions yet (not in 2.2).
  - The ransomware check lists ZFS replications and whether their history is protected.
  - It can't be combined with "use sudo on the other machine": with sudo, this computer would act as root there and
    could delete the copy after all.
- **New ZFS pools stay readable by OpenZFS 2.1**, so an older rescue system (Ubuntu 22.04, for example) can still
  import them. The newest features stay off until you turn them on.
- **The monthly ZFS scrub** now waits until it's done, so it shows as running (OpenZFS 2.0+; older ones start it as
  before). A scrub that's already running is no longer a failure.

**Btrfs**
- When an incremental replication fails and a full copy goes across instead, you're now told, because it points to a
  problem on the other side.
- The daily disk check warns when part of a Btrfs filesystem is stored with a different layout than the rest (written
  while a disk was missing), and shows the command to convert it back.

**restic**
- **Prune weekly:** old snapshots are still picked every run, but their space is freed (prune) once a week. Prune reads
  and rewrites the repository's data, which is slow and, on cloud storage, costs downloads. "Remove old snapshots now"
  still prunes at once, and the weekly count starts again from there.
- **Locks:** another restic working on the same repository is waited for (up to 10 minutes) instead of failing at once
  (restic 0.16+). A leftover lock is cleared only when no other restic runs on this computer. restic counts a lock as
  stale when it can't signal its owner, so another user's or root's restic, still working, would look stale.
- **Samba / Windows shares:** a folder or repository on one gets restic's own fix for its "interrupted system call"
  errors.

**Hung connections:** a connection that dies in the middle of a Borg or rsync run is noticed within about 3 minutes.
Before, the run could hang forever, holding its lock, and every later run was skipped.

**Borg:** a repository another computer is backing up to right now is waited for (10 minutes) instead of failing after
one second.

**Two-way sync:** kept copies are used only where the cloud service can move files on its own. Elsewhere every run
failed instead. Kept copies are switched off only when rclone says the service can't move files. If rclone couldn't
answer (a network blip), they stay on. The answer is remembered for a week, because asking connects to the server.

**Alerts:** when a note from a root job reached some services but not others (a desktop popup worked, Discord was
down), only the ones it missed are tried again, with the same title (a "✅ Recovered" stays one). Before, it counted as
sent. A popup isn't tried again later: it would pop up out of context.

**Smaller fixes**
- **rsync before 3.2.4** (older distributions): remote paths with spaces work. The fix is used only for such paths,
  because it also stops `~` from being expanded on the other side.
- **Encrypted tar archives:** the password isn't left in gpg's cache, so a restore test right after a backup proves the
  password, not the cache.
- **Scheduled syncs (cron):** a `%` in a path or name works. Cron reads it as "new line", even inside quotes.
- **Encrypted rclone config:** a sync job gets a clear error instead of waiting for a password nobody can type.
- **rclone's live-progress connection** now needs a login made up for each run, so other users of this computer can't
  see which files are being copied. The trade-off: a sync that runs as root no longer shows live progress in the
  app, because the app can't read root's login.

**Decided against:** Borg and tar archive names in UTC, to avoid a clash at the autumn clock change.
- For tar jobs, switching would make the newest archive sort before older local-time names, so "keep the newest N"
  could delete the new one.
- The clash it would prevent needs a timer to fire at the exact same second twice.

**Checked on real tools:**
- restic's `--retry-lock` (0.16.4) and Borg's `--lock-wait` (1.2.8) are confirmed in their help.
- The new rclone progress login was tested with rclone 1.76: refused without the login, answered with it.
- `rclone backend features` was run for real.
- The ZFS resume, bookmark and protected-history behaviour are new checks in `tools/root-checks.sh`. Run it again to
  verify them on real ZFS.

### 2026.12.10.161

Fixes from research into how the tools this app drives behave in real use: their docs, change logs, source code
and bug reports. Each one was checked against the code here. This changes job scripts, so the app asks once to write
your job files again: say yes.

**Could lose data. Fixed:**
- **VM backups (snapshot mode):** merging the backup snapshot back now goes only into the VM's own disk file. Before,
  libvirt's default merged all the way down. When a VM's disk is built on a shared base image (linked clones,
  cloud-image VMs), the merge went into that base and damaged every other VM built on it.
- **VM backups, more:**
  - A backup snapshot still in place (from a run that was killed, or another backup of the same VM still going) now
    fails the step loudly, with the command to fix it. It is not merged back automatically: it may be another job's,
    still being read.
  - When the guest agent answers but can't freeze the file systems, the snapshot is taken without freezing, and the
    log says so. Before, the backup failed or hung.
  - In shutdown mode the VM is always started again afterwards. When it's still shutting down at that point, the
    start waits for it to be off (up to 5 minutes).
  - The saved VM definition is now the one to `define` from.
  - The base-image check now also works for VMs that are switched off.
- **restic, "keep all" (-1) on restic older than 0.16:** old versions took -1, then forgot snapshots they should have
  kept. It's now a number no schedule reaches.
- **restic, other computers' snapshots:** old snapshots are thinned only for this computer. Another computer backing up
  into the same repository under the same job name keeps its own. Snapshots made under this computer's earlier name
  (after a rename) are no longer thinned: thin them by hand if the repository grows.
- **restic, missing source folder:** restic skips a source folder that's gone and backs up the rest. The run now says
  "a source folder is missing" instead of looking fine.
- **ZFS replication, snapshots taken on the copy:** receiving destroys every snapshot on the copy that's newer than the
  common one, whatever its name. Only the app's own snapshots were checked. The copy's own snapshots (its own schedule,
  or ones made by hand) were silently destroyed each run. Now the run stops and says why.
- **ZFS replication, other changes:**
  - Only the replication snapshots go across. Other snapshots piled up on the copy, never pruned.
  - An encrypted dataset is sent raw: the copy stays encrypted, needs no key there, and replication no longer fails
    after each reboot.
  - Raw sends are used only for new copies, or copies that were already made that way. Switching an existing copy
    would break its chain.
- **Btrfs RAID1C3:** a new filesystem now keeps three copies of its own metadata too. With two copies, losing 2 disks
  lost everything, the very case RAID1C3 is chosen for.
- **tar archives:**
  - A remote archive is written under a temporary name and renamed only when complete. A run that was cut off used to
    leave a short archive that counted as a kept one and pushed out a good older one.
  - Local archives are written to disk before the rename, so a power cut can't leave a short one either.
- **rsync, deletion limit:** rsync's exit code keeps only one reason, so "files vanished" could hide "deletion limit
  reached". The log is checked for it now.
- **Two-way sync retries:** each retry is now judged by its own lines in the run log. An earlier try's "too many
  deletes" could have decided the next step.
- **Google Drive shortcuts:** a mirror into Google Drive leaves them out. A mirror deletes what isn't on your side, and
  deleting a shortcut deletes the files in the folder it points to, wherever that folder is (rclone's own warning).
  Two-way jobs and copies from Drive are unchanged: for them, leaving shortcuts out would look like deleted files.
- **Wiping a disk:** each partition is wiped first, then the disk. Old pool and filesystem records inside partitions
  came back when a new partition was made in the same place.
- **Borg, other computers' locks:** a leftover lock is broken only when this computer made it (Borg's own name for the
  computer). With a repository shared by several computers, another computer's running backup could lose its lock.

**Could fail without telling you. Fixed:**
- **Discord, long messages:** a message over Discord's limits (a long log tail, many folders) was refused whole, so the
  alert never arrived. Messages are now cut to fit.
- **Discord, many at once:** when Discord says "too many at once", the message is sent again after the wait it asks
  for. This happens when several jobs fail together.
- **Doctor, logged out:** it now warns when scheduled jobs that run as you won't run while nobody is logged in, and
  shows the fix.
- **Timer runs after start-up:** a missed run caught up at start-up waits up to 2 minutes for the network.
- **Borg:**
  - Exit codes are read the classic way whatever your settings say.
  - Borg 2 is refused at save, with a clear reason: its commands and repositories differ.
- **Kopia:**
  - "Saved, but some files couldn't be read" is now a warning, not a failure.
  - Its check no longer passes when Kopia found errors.
- **Backrest import:**
  - Options and environment settings that would make root run a program are refused, and so are options that read a
    file in a home folder. Files elsewhere, such as /etc, are fine.
  - Settings that Backrest fills in from its own environment (`${…}`) are flagged.
  - Its repository-wide thinning rule is pointed out.
- **Restore kit:** it warns when restic is too old to open the repository (older than 0.14).
- **rclone remotes:** names with spaces and remotes with a description are read correctly.
- **rclone version notes:** they now mention the SFTP and Seafile fixes in newer rclone.
- **Daily disk check:**
  - It no longer wakes sleeping disks.
  - It warns when an SSD has used 90% of its rated writes.
- **Two-way sync, kept copies:**
  - A local side keeps them beside the folder (same disk) instead of in your home folder's cache. Copies already kept
    in the cache are still cleared after 30 days.
  - When the cloud side can't keep copies at all, the run carries on without them.
- **Alert services:**
  - The Gotify token is sent in a header, so it stays out of web server logs.
  - ntfy titles keep their emoji.
  - Long ntfy messages arrive as text, not an attachment.

**Checked on real tools:** the VM snapshot flags (virsh help), the base-image chain (qemu-img), Borg's lock owner
(Borg 1.2.8), rclone's remote list (1.76), and smartctl's sleep option (its manual). Kopia's "Created snapshot with root"
line comes from its source and hasn't been seen in a real run yet. ZFS raw sends and the copy's-own-snapshots refusal are
in `tools/root-checks.sh`: run it again to verify them on real ZFS.
<!-- recent-changes:end -->

## License

MIT — see [LICENSE](LICENSE).
