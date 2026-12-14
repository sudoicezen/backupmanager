# backupmanager

**Backups for Linux that you can understand, check and trust — set up from one friendly screen in your terminal.**

![backupmanager's home screen](https://raw.githubusercontent.com/sudoicezen/backupmanager/screenshots/01-home.svg)

## A server is only as good as its backups

Disks wear out. Updates go wrong. A mistyped command deletes the wrong folder, ransomware encrypts everything it can
reach, and a laptop gets left on a train. None of that is rare. What decides whether it's a bad afternoon or a lost
ten years of photos is one question: **is there a recent copy you can actually get back?**

Most people mean to set that up properly and never quite do, because it's fiddly, and because a backup that silently
stopped working looks exactly like one that works. backupmanager exists to close that gap. Why I built it: [About the author](#about-the-author).

## Ten reasons to use it

| | What it does | Why it matters |
|---|---|---|
| 🧭 | **Guides you from one screen.** You say what to protect and where to keep it; it sets up the rest. | Backups that are easy to start are backups that actually get made. |
| 🔐 | **Encrypted backups with history.** Dated copies (last 7 days, 4 weeks, 6 months…) on a USB drive, another computer, a NAS or about 60 cloud services. | A copy of yesterday doesn't help if the file broke last week. History does. |
| ♻️ | **Gets files back easily.** Browse any backup like a folder, search all of them by name, put back one file or everything. | A backup you can't restore isn't a backup. |
| ✅ | **Proves your backups work.** Restore drills, and an "am I protected?" scorecard. | Most people find out their backups were broken on the day they need them. |
| 🛡️ | **Guards against ransomware and big mistakes.** Checks whether your backups could be deleted from this computer, and holds a sync instead of copying a mass deletion or mass change to the other side. | The copy you fall back on mustn't be damaged by the same thing that damaged the original. |
| 🔔 | **Tells you when something fails, and copes when things go wrong.** Alerts by Discord, email, ntfy, Gotify or webhooks, even without the app open. After a power cut, a scheduled run that was missed happens once the computer is back on; a backup, sync or replication that hangs is noticed and reported (and stopped where that's proven safe), while a long one that's still copying is left alone. | A silent failure is the most dangerous kind, and power cuts and dropped connections happen. |
| 🔓 | **No lock-in.** Everything it sets up is an ordinary script, timer or settings line, run by trusted free tools (restic, Borg, Kopia, rclone, ZFS). | Your backups keep running, and stay restorable, even if you remove backupmanager. |
| ⚠️ | **Safe by default.** Anything that could erase asks for a typed confirmation, mirrors have a deletion limit, and two syncs never write into the same folder at once. | You stay in control without being one wrong keypress from a disaster. |
| 📸 | **Snapshots on ZFS and Btrfs.** Instant restore points you can roll back to, copied to a second machine; on ZFS, backups and syncs can read from a snapshot so files that change mid-copy are saved at one moment. | Undo a bad update in seconds; back up running apps without stopping them for long. |
| 🖧 | **Looks after the whole setup.** Secure key logins to your other computers, disk health warnings, and a restore kit that rebuilds a computer's jobs after a failure. | Recovering from a dead disk is a checklist, not a weekend of guesswork. |

## Is it right for you?

An honest fit check, so you don't spend an evening finding out:

| A good fit if… | Probably not the right tool if… |
|---|---|
| You run Linux with systemd: a desktop, a laptop or a home server. | You're on Windows, macOS, a BSD or a Linux without systemd. |
| You want backups done properly but don't want to learn every tool's options first. | You want a point-and-click window or a web page: this runs in the terminal (keyboard and mouse both work). |
| You're comfortable in a terminal, or want to become so, and like seeing what runs. | You manage a fleet of servers for a company: a configuration-management tool suits that better. |
| One person uses the computer (the usual home setup). | Several people each set up their own jobs on the same computer. |
| You'd like to keep full control: plain files, no account, no subscription. | You want someone else to hold and manage your backups for you. |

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
- **It survives power cuts and dropped connections.** Pulling the plug mid-backup and cutting the network for up to
  30 minutes was tested in a throw-away virtual machine with every kind of job running: nothing was lost, missed runs
  of jobs on a timer happened after the restart (older syncs still on cron don't catch up), a lock left by a cut-off
  run is cleared on its own, an interrupted sync says so instead of "running", and a silent network drop on an SSH
  connection is noticed in about 3 minutes.
- **It's tested on the real tools.** Every change runs each engine's backup and restore for real, on real ZFS
  and Btrfs, plus every page and button — see [how it's tested](TESTING.md), including what a dedicated test
  campaign found and which release fixed each problem.
- **Want the details?** [Backup options in depth](docs/BACKUP_OPTIONS.md) explains each one: backing up from a
  ZFS / Btrfs snapshot, database dumps, the deletion hold, several destinations, hard-to-delete backups, sealed
  root jobs, sync safety, Docker stacks and SSH keys. **Why it works the way it does:** every design decision, what
  was weighed and what it means for you, in [docs/DECISIONS.md](docs/DECISIONS.md).

New here? See [Quick start](#quick-start) — one command to download, and a 🚀 Guided Setup that asks what your
computer is for.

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

## For the technically inclined

How it works under the hood — plain artifacts, sealed root jobs, secrets hygiene, resilient runs, the full feature
list, where every file goes, signed releases and working on the code — is in **[docs/TECHNICAL.md](docs/TECHNICAL.md)**.
How it's tested, with what each test campaign found: **[TESTING.md](TESTING.md)**. Why it works the way it does:
**[docs/DECISIONS.md](docs/DECISIONS.md)**.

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
| Your backup jobs (restic, Borg, Kopia, tar), syncs, snapshot schedules and replication: plain scripts + systemd timers (older syncs: cron) | Scheduled **config backups** and **restore drills** (their timers run that copy) |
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

## Your own plugins

A plugin adds support for one more program or place — like the official **Immich** plugin, which backs up Immich's
database and photos together. You (or your LLM) can write one: see **[PLUGINS.md](PLUGINS.md)** and the worked
example `modules/plugin_immich.py`. Put the file in `~/.config/backupmanager/plugins/` and approve it under
🧩 Plugins › 🧩 Your Own Plugins. It never loads by itself, and a changed file is asked about again.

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

## Screenshots

Made by the demo mode (`./backupmanager.py --screenshots`): a made-up home server, refreshed on every push.

**The home screen: set up a backup, get a file back, am I protected?**

![The home screen: set up a backup, get a file back, am I protected?](https://raw.githubusercontent.com/sudoicezen/backupmanager/screenshots/01-home.svg)

**The recovery scorecard: would your backups actually save you?**

![The recovery scorecard: would your backups actually save you?](https://raw.githubusercontent.com/sudoicezen/backupmanager/screenshots/05-recovery-scorecard.svg)

**Restic backups and their schedules**

![Restic backups and their schedules](https://raw.githubusercontent.com/sudoicezen/backupmanager/screenshots/09-restic.svg)

**The Setup Doctor: problems found, each with its fix**

![The Setup Doctor: problems found, each with its fix](https://raw.githubusercontent.com/sudoicezen/backupmanager/screenshots/16-setup-doctor.svg)

More: **[every screen, large, in the gallery](https://github.com/sudoicezen/backupmanager/tree/screenshots#backupmanager-screenshots)**.

## Coming from Backrest?

backupmanager can take your Backrest plans over: they run as plain restic jobs on this computer, without Backrest,
continuing the same repositories and history, and nothing is uploaded again. **[What carries over, what doesn't, and
whether to keep a plan or start over](docs/BACKREST.md).**

## About the author

I built backupmanager for two reasons: so that people new to Linux have an easy, safe way to make backups, and so
that the more complicated backups can be done more easily and safely too.

It started with my own needs. I used Backrest for my restic backups, and I wasn't sure how long it would keep being
maintained. I didn't want my backups to depend on that. Moving away meant writing yet more scripts, next to the ones
I already had for backups and syncs that don't use restic. Worse, Backrest runs in a Docker container, so the folders
it backs up have different paths inside the container than on the computer itself. Turning those backups into plain
local ones, without starting over, was a daunting job, and I doubt I'm the only one set up that way.

I also help with support for Immich, an open-source photo app, and I kept seeing the same question from new users on
Reddit: how do I do proper 3-2-1 backups? I got tired of answering it over and over.

Linux already has powerful commands and tools built in, and trusted programs like restic add more. Together they make
excellent backup scripts. For someone new, though, it's a lot at once: writing the script, the command line, knowing
the tools, putting every file and setting in the right place, and then running it all from a cron job or a systemd
service. I knew there had to be a way to build a program that does that work for people, so others could benefit from
what I'd learned.

I'm not a programmer. I can write a decent script, not much more. So I turned to Claude, Anthropic's AI, which wrote
the code while I set the direction. It wasn't always smooth. Some problems were page layouts; others came from what I
didn't know about every Linux command and what the tools underneath can really do. I also had to learn how to work
with AI: give it guide wires, a structure and an outline of what I wanted, and a rule that every part of the project
gets researched first.

What I asked for above all:
- **Guide people.** Take what the user wants and walk them through setting up their backups.
- **Use what Linux offers.** Every suitable tool, for the most flexibility, but above all backups that are safe,
  reliable and stable, and that you can be sure to get back.
- **Plain scripts.** Ones you can read and run yourself, even after backupmanager is removed. It's built to make
  itself unnecessary.
- **An easy way back.** A simple, guided way to get your files back, down to a single script that rebuilds a whole
  computer.

The result is a pretty decent piece of software. If it saves you from losing something that matters, it has done its
job.

## Changelog

The newest releases are below; the full history is in [CHANGELOG.md](CHANGELOG.md).

<!-- recent-changes:start -->
### 2026.12.10.239

**The last quiet gaps: syncs, Syncthing and Proxmox Backup Server.**
- **A sync that can't read a file now says which and why.** It fails as before, but the alert names the real cause
  ("N items in Path 1 couldn't be read", not a vague "not allowed to read or write there", which sounded like the
  destination) with the 📄 list attached, as backups do, and under Logs › 📄 Skipped Files; a run that reads
  everything clears it. An rclone mirror that hits such a file also says it removed nothing at the destination that
  run (rclone's own safety), so deleted files piling up there are no longer a mystery.
- **Syncthing folders with files that don't sync now show it:** ⚠️ on the 🔄 Syncthing page (and a row in the
  Doctor), and Enter on the folder › "What didn't sync, and why" lists each file with Syncthing's own reason (a file
  only root may read, a name the other system doesn't allow…). Read from Syncthing on this computer; nothing changes
  in its settings.
- **Proxmox Backup Server jobs back up disks mounted inside your folders.** Its client never crosses into another
  filesystem by itself, so such a disk was skipped without a word. Local disks are now included (as restic jobs do);
  network and cloud mounts stay out, and the run's log names them.
- **Borg, Kopia and tar jobs get the stuck-job watchdog** restic jobs and syncs already have: a step where nothing is
  read or computed for 30 minutes (a hung network share or disk) is stopped and the run reports it, instead of
  hanging until the next one. A long backup that's moving is never touched. A stopped tar run now says a step was
  stopped, not "is the destination full?".
- Settings format 39: existing jobs are asked once to have their files rewritten (syncs pick up the report);
  PBS scripts are written again when the job is saved.

### 2026.12.10.238

**🐳 The permissions check names the container behind a file you can't read.**
- When something a backup or sync can't read sits in a folder a running container uses, the 🔍 check says which
  container and why its files aren't yours: it runs as root (no PUID, no `user:`), its PUID isn't you (the fix: your
  id), it keeps the data in a named volume (a folder only root may open), or its PUID is you and the file still
  isn't (the image ignores PUID, or a plain `docker exec` made it: use `docker exec -u`).
- It reads the containers as they really run (`docker` / `podman inspect`, where you can use them without sudo), not
  their compose files: those don't show an image that ignores its PUID.
- **Syncs say what they skip by name.** Files with a temporary-file name (`*.tmp`, `*.part`, `*~`, `~$*`,
  `*.crdownload`…) are never synced, on purpose; a run now names them in its log (a real file that happens to be
  called `report.part` used to be left out without a word).
- Settings format 38: existing jobs are asked once to have their files rewritten (syncs pick up the note).

### 2026.12.10.237

**🔄 Convert an imported Backrest plan into a normal job that runs as you**, keeping its history.
- Backrest page › 🔄 Convert to a Normal Job: same repositories, passwords, host name, tags and retention, so the
  plan's history goes on and nothing is uploaded again. The old snapshots get the app's tag, so they're thinned with
  the new ones, by the plan's own rules.
- **It checks first.** It refuses, with the reason and what to do instead, when the plan would lose something: a
  ZFS snapshot backup (📸 needs root), Backrest's own restic options, case-insensitive excludes, destinations that
  back up different folders, an rclone remote only Backrest's config has. It opens every destination as you before
  anything changes, lists what you can't read (🔍), and says whether the first run is quick or reads everything once.
- **The plan is switched off, not removed:** turning it back on undoes the convert. You confirm by typing.
- Normal restic jobs can now keep hourly backups and "the last N", and carry a host name per destination (what a
  converted plan needs). A converted job's editor shows those two rules, so they can be seen and changed.
- The migration-cleanup reminder is retired: the old patch-in-place code went in .132; the two pieces left are kept
  on purpose, and their comments say why.
- Settings format 37: existing jobs are asked once to have their files rewritten.

### 2026.12.10.236

**➕ Add folders to an imported Backrest plan**, without making a new job.
- ✏️ Edit the plan › **➕ Added folders**: real folders on this computer, one per line. They're backed up to every
  destination of the plan, after the plan's own folders, which stay exactly as they were, so their history goes on.
- **Adding a folder doesn't read everything again.** Each run now continues from the plan's newest snapshot, so the
  next run reads only the new folder; nothing already stored is uploaded again either way.
- The plan keeps running as root, from a ZFS snapshot (📸) if it does, behind the same safeguards. Added folders need
  the plan to read the real folders (🔁 Switch to Real Paths); a folder over one of Backrest's container paths, one
  that isn't there, or one that's already the plan's own is refused with the reason.
- Why not "convert the plan to a normal job" first: a job running as you can't back up from a ZFS snapshot, so a plan
  using 📸 would lose that. See [docs/DECISIONS.md](docs/DECISIONS.md).
- New guide, [docs/BACKREST.md](docs/BACKREST.md): what carries over from Backrest, what doesn't, and whether to
  keep an imported plan or start over (linked from the README's "Coming from Backrest?").
- Settings format 36: existing jobs are asked once to have their files rewritten (plans pick up the "continue from
  the newest snapshot" step).

### 2026.12.10.235

**🔍 Know before it runs what a job can't read**, and no more quiet gaps in root jobs, the config backup or dumps.
- **A permissions check for every backup and sync.** Right after you save a job, and any time from its menu
  ("🔍 What can it read?"), the app lists what the job won't be able to read (or, for a sync, write), checked the way
  your scheduled jobs run, and says why for each item in plain words: whether you're the owner, in its group, or
  neither, and which of the three rules Linux used (it never takes the best one: a file you own with `---rwx---` is
  closed to you). Each comes with the fix that fits. A group you were just added to that your timers don't have yet is
  spotted too. It never suggests joining the `docker` group to read files: that group can do anything root can.
- **Imported Backrest plans** (they run as root) now send the 📄 skipped-files report too: it travels with the plan's
  ⚠️ alert through the outbox; root keeps its own copy in `/var/log/backupmanager/skipped`. Logs › 📄 Skipped Files
  lists both.
- **A failed before-backup step** (a database dump) still lets the backup run, but the run now ends ⚠️ instead of ✅:
  that backup may not hold the dump.
- **The scheduled config backup** says when it couldn't read some files (root-only ones on a timer), naming them,
  instead of a quiet "ok": the restore kit would have lacked them.
- Fix: the report attached on Discord was named `….txt_`, so Discord didn't show it as text. It's `….txt` now.
- Settings format 35: existing jobs are asked once to have their files rewritten.
<!-- recent-changes:end -->

## License

MIT — see [LICENSE](LICENSE).
