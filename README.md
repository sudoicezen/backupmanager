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

- **One person per computer.** backupmanager is made for a computer one person uses. The jobs root runs for you
  (syncs scheduled as root, Backrest plans, replications, snapshot schedules) are named after the job, not after you.
  If two accounts on the same computer each make one with the same name, the second replaces the first. The 🩺
  Setup Doctor warns when another account here has root jobs too.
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
- A ZFS replication holds the snapshot it last sent (`zfs hold`), so another job can't prune it. The app's own Roll
  back and Destroy let go of those holds. By hand, release them first (`zfs holds <snapshot>`, then
  `zfs release <tag> <snapshot>`), or ZFS refuses with "dataset is busy".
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
### 2026.12.10.176

**🏠 Back Up Someone Else Here (Home):** a short guide for when this computer is the backup server, and someone you
know wants to keep their backups on it. It ends with ONE script for their computer.

The five steps:
1. **Who.**
2. **Their folder here.**
3. **Backup or sync:**
   - **Backup (recommended):** borg keeps versions, encrypted on THEIR computer with a password made there, so you
     can't read their backups. It's append-only: if their computer is taken over, it can add backups but never delete
     the ones here.
   - **Sync:** rsync keeps a plain copy of their folders. There are no versions, so pair it with snapshots of that
     folder here.
4. **How they reach this computer:** your address and the SSH port. ❓ Explain covers the internet: a port forward,
   or WireGuard.
5. **A summary:** then the steps that run here as root are shown in a terminal: an account for them (no password),
   their folder, and their one key line.

**The script, readable only by you:**
- **It holds their key, by your choice:** you two know each other, so there's no back-and-forth handing keys over.
  Give it to them privately.
- **What it does on their computer:** installs borg or rsync, pins this server's identity (it can't be pointed at a
  stand-in), asks which folders to send, makes their backup password, sets a daily push and sends the first one.

**What their key can do here: one thing.** It is `restrict` + a forced command: `borg serve --append-only
--restrict-to-path <their folder>`, or `rrsync <their folder>`. It has no shell, no forwarding, and no other folder.
**🚫 Revoke** (same button) removes their key and locks their account; their data stays.

**Safety details:**
- **Their folder:** an existing folder is used only when it's empty. A folder with data in it is never handed to them.
- **Revoke:** it also ends anything they're running right now.
- **Adding a revoked guest again:** works.
- **What runs as root:** everything is checked again right before it runs, so a hand-edited setting can't become a
  root command.
- **On their computer:**
  - folders are typed one per line (spaces are fine), and `/` is refused;
  - two folders with the same name never land in the same place here;
  - the daily push also runs while they're logged out, where their system allows it.

**Checked for real:**
- **Locally:** a private SSH server (run as a normal user), the setup script's own key-writing lines, and the
  generated script pushing both ways. The backup was restored, and the key refused a shell command, a repository
  elsewhere and `../` paths.
- **On GitHub, as root, on every change:** the whole thing with the real SSH server. The setup script makes the real
  account, the client script pushes as an ordinary user, then a revoke, and the key no longer logs in.

**🚀 First-backup guide — Google Drive's "sign-in rate limit" (Error 403).**
- **The cause:** rclone signs in to Google through one app that all its users share, and Google caps that app's new
  sign-ins.
- **Now:** the Google Drive step takes your own Google client ID and secret (optional). ❓ "How to make my own Google
  client ID" gives the steps, including "Publish app": an app left in testing loses its sign-in after 7 days.
- **The secret** is written into your rclone settings, never on a command line.
- **A failed sign-in** offers these steps instead of a plain "try again".

**Next:** reaching you over the internet made easier, restic through rest-server, Syncthing (it gets through home
routers with no setup), and a clean-up timer here for append-only backups.

### 2026.12.10.175

**🚀 Set Up My First Backup is now a guide, step by step.**
- **Why:** it was one form with three questions, and restic only. A cloud account meant "go set one up first, then
  come back".
- **The order:** the one most guided backup tools have settled on. What to protect comes first, then where it goes,
  since that decides which failures the backup survives. That place gets its own short setup, then come the tool,
  the schedule and the password, and a summary before anything is made.

The seven steps:
1. **What:** your whole home folder (caches and the trash skipped; recommended), or the folders in it you tick, plus
   any other folder.
2. **Where:**
   - a USB or external drive;
   - another computer or a NAS over SSH (your own, or rsync.net or a Hetzner Storage Box; BorgBase is set up on the
     Borg page, since it's borg-only and its keys are added on its website);
   - Backblaze B2;
   - Amazon S3 or another S3-compatible service;
   - Google Drive, OneDrive or Dropbox;
   - a remote you already set up;
   - a folder on this computer;
   - or "a backup I already have" (it opens the Find Existing Backups page).
3. **That place, set up right there:**
   - **A drive:** each one is listed with its free space.
   - **SSH:** the guide checks that key login works over SFTP, as storage hosts allow, and if not it sets it up
     (asking for your password there once). It also checks whether borg is installed there. A full path such as
     `/volume1/backups` works.
   - **B2 and S3:** the keys go straight into your rclone settings, never on a command line, and the guide checks
     the bucket answers.
   - **Google Drive, OneDrive, Dropbox:** rclone signs in through your browser.
   - **Your own remotes:** 📂 Browse opens that remote's folders.
4. **The tool:** only the ones that work with that place are offered, the recommended one first (restic). Borg isn't
   offered for cloud storage, or for a server without borg.
5. **How often and how far back:** three plain choices for how long versions are kept.
6. **The password:** made for you (recommended) or your own, with a plain warning that it can't be recovered. Plain
   archives are encrypted too unless they're on your own drive.
7. **A summary:** then "Create it", the "who hears about a failure" question, and "run the first backup now".

**Each backup gets a folder of its own** inside the place picked (`<computer>-<tool>`, plus the job's name after
the first one). A name whose password file is still kept from a removed job is never reused, so its key can't be
replaced. A tool that isn't installed is offered for install at step 4, without losing your answers.

**Every step has ❓ Explain** (what the choice means, in plain words: 3-2-1, what each kind of place protects
against, what each tool is good at, why the password matters) and **‹ Back**.

**Not run against real cloud accounts here:** the SSH, B2 and S3 steps were checked against stand-ins. The Google
Drive, OneDrive and Dropbox sign-in uses rclone's own `config create`.

### 2026.12.10.174

Making the checks catch what the last review round found by hand: the generated scripts now run for real in CI.

**The job scripts run for real on every change.**
- **The problem:** almost every serious bug the review found was in code that had never run against the real tools,
  because the tests mostly checked what the scripts say.
- **Every engine:** a new set of tests runs each engine's generated job script for real (restic, borg, tar, Kopia),
  backs up twice, restores, and compares with the original. A sync job's script mirrors with real rclone, deletions
  included.
- **New on GitHub:** a `real-tools` step on every push runs those tests with all the tools installed. Kopia comes
  from its own release, checked against its checksums. The same step also runs the root checks
  (`tools/root-checks.sh`) on throw-away ZFS pools and Btrfs filesystems made from files.
- **A failed root check now fails the run.**

**A changed job script can't slip out without reaching existing jobs.** Existing jobs only get new scripts through
the one-time rewrite that a higher settings format asks for. A new test notices when what this version writes has
changed but the format hasn't (the review had caught that twice). It already caught this release's change, so the
format is 12, and **your job files are rewritten once**.

**Taking a sync job away has one way now.** Removing, wiping, merging and removing the remote it uses all go through
the same steps. A root-run sync whose schedule couldn't be taken down stays listed everywhere, and root's copies of
your logins go when none of your syncs is run by root. Before, each page did it its own way, and some missed a step.

**Tests can't run `sudo`, `systemctl`, `systemd-run` or `crontab` for real any more**, however they start them.
On GitHub's runners sudo needs no password, and the others would have reached the real session and crontab of
whoever runs the tests.

**Smaller fixes from the review:**
- **The 🩺 Setup Doctor** says when alerts from root-run jobs can't reach you (the 📮 outbox isn't running).
  Rewrite All Job Files sets it up again.
- **A root-run sync** uses the very rclone whose version was checked when it was saved.
- **Saving a root-run sync to Box or Jottacloud** warns that root's copy of the login and yours can make each other
  invalid.
- **VM snapshot mode:**
  - a snapshot that libvirt finishes after virsh gave up is looked for, for up to 30 seconds, and merged back;
  - asking the guest agent times out after 30 seconds.

### 2026.12.10.173

Smaller fixes for syncs run by root, from the same review.

**Root-run syncs' logs are yours only.**
- **Before:** they were in `/var/log/backupmanager/sync`, readable by every user of the computer, and they name every
  file copied or deleted, maybe in folders other users may not see.
- **Now:** each user's are in a folder of their own there, which only root and that user can read.
  - **How:** an ACL for that one user, where `setfacl` is there. Otherwise the user's own group, which may be shared
    on some systems.
  - **Older logs** stay where they were, but are no longer readable by everyone.
- **Your job files are rewritten once for this** (you're asked when the app starts).

**Root's copies of your logins go when root no longer needs them.** When no sync of yours is run by root any more
(it was removed, or changed to run as you), root's copies of your rclone config, its password and the key files it
named are removed.

**Saving a root-run sync tells you when its alerts can't reach you.** Before, it said ✅ even when the 📮 outbox
couldn't be set up, and every alert was then dropped.

**Saving a root-run sync that reaches another computer over SSH explains that root uses its own SSH setup.**
- **When:** an SSH address, or an SFTP remote with no key file or password of its own (root gets copies of those), or
  one that runs its own ssh command.
- **Why:** root uses `/root/.ssh`, not your key, known hosts or ssh-agent, so every run would fail until that's set
  up. The message says how to test it.

**"What this job made" shows a sync's real log folder.**

**One person per computer, said plainly.** backupmanager is made for a computer one person uses.
- **Why it matters:** the jobs root runs for you are named after the job, not after you. If two accounts each make
  one with the same name, the second replaces the first.
- **Why not changed:** renaming root's files per user risks a job running twice on existing installs, and isn't
  worth that for a one-person tool.
- **Where it's said:** in the README. The 🩺 Setup Doctor also warns when another account on this computer has root
  jobs too.

**Rolling back a replicated ZFS dataset by hand:** release the replication's hold on the newer snapshots first, or
ZFS refuses with "dataset is busy" (holds came in 2026.12.10.172). The app's own Roll back does this itself, and the
README's safety notes say how. `tools/root-checks.sh` now does the same before its hand rollback. Its other 32 checks
passed on real ZFS 2.2.2 and Btrfs 6.6.3, including the new two-replications checks.

### 2026.12.10.172

Data fixes from the focused review of features that hadn't run on a real system yet. Each was reviewed again before
release. **Your job files are rewritten once** (you're asked when the app starts), so existing jobs get these fixes
too. That includes setups with only replications or snapshot schedules, which weren't asked before.

**Two replications of the same dataset or subvolume no longer delete each other's base.**
- **The problem:** two copies of one dataset in different places (a common 3-2-1 setup) share the replication
  snapshots here, and each job thinned all of them. Within hours one job took the other's last common snapshot. Then
  ZFS refused to carry on (and suggested removing the copy there), and Btrfs sent a whole copy every run.
- **ZFS now:**
  - each job holds its own last base (`zfs hold`), and ZFS never destroys a held snapshot;
  - many more bookmarks are kept (500; they're tiny), so a replication whose base snapshot went anyway carries on
    from its bookmark instead of sending everything again;
  - the app's own Destroy and Roll back let go of these holds on the snapshots involved, and say so;
  - removing a replication or uninstalling lets go of its hold;
  - if you delete replication snapshots by hand, release their holds first (`zfs holds`, `zfs release`).
- **Btrfs now:**
  - each job keeps its own list of what it sent, and the newest one each job sent is never thinned;
  - the old shared list still counts for 30 days after it was last written, then it goes.
- **Checks:** `tools/root-checks.sh` has new checks for this; they run as root, on test pools.

**VM backups in snapshot mode (the VM keeps running), checked against a real throw-away VM:**
- **Disks whose path has a space** are merged back after the backup. Before, the VM was left running on its backup
  overlay, with no message.
- **A failed merge** shows its reason in the backup's log and says what to run, instead of being thrown away.
- **A snapshot file left from an earlier run** is named, with what to do. Before, the message wrongly said
  "qcow2 / raw file disks only".
- **A snapshot that finishes after its 5-minute timeout** is merged back too.
- **The VM's saved definition** is no longer replaced while it runs on a backup snapshot (it would point at the
  overlay).
- **The overlay files (`*.bm-backup`)** are left out of the job that makes them, Backrest plans included. Only that
  job: in any other backup, an overlay may hold a stuck VM's newest writes.
- **The guest agent** is asked through `domfsinfo` (a raw agent command marks a VM "tainted" in libvirt's logs).
- **The restore script** also brings back the base images a disk is built on (cloud images, linked clones). It puts
  them back only where they're missing; one that's there is left alone, because other VMs may share it.

**Kopia:**
- **A new repository in a local folder that doesn't exist yet:** the folder is now made when you save the job, if
  the folder it goes in exists. Before, the first run failed with "cannot connect".
- **A folder that's missing when a backup runs** stays an error: it may be an unplugged disk.
- **Changing a job's destination now really moves it there.** Before, its old connection stayed, and backups,
  checks and restores quietly went on to the old repository.
  - **How:** the connection file is named after the repository.
  - **Existing jobs:** each keeps its connection, and Kopia's saved password with it, when the connection is to
    exactly the same repository. Otherwise it connects afresh.
- **The restore kit** finds the connection under either name, so a config backup from before this version
  still works.
- **Not run against a real Kopia here:** downloading Kopia was refused. The fixes follow Kopia's documented
  behaviour.

**Migrated Backrest plans thin only their own snapshots.** Their thinning, preview and drills filter by the plan's
`plan:<id>` tag. Before, they used whichever tag came first; if that was Backrest's `created-by:` tag, every plan of
that Backrest instance was thinned as one. A plan's root-owned pre-backup steps are also rewritten now with the rest.
<!-- recent-changes:end -->

## License

MIT — see [LICENSE](LICENSE).
