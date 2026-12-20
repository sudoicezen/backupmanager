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
machines, an uptime monitor for websites and services, Samba / NFS sharing, Syncthing, Docker and Podman, and a
**recovery rehearsal** that rebuilds your setup in a sandbox to prove your backups work.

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

## Coming next

What's being worked on for the next weekly release. It's a plan, not a promise: details can still change.

- 🎛️ **More say in how careful it is.** The safe choice stays the default, and a new "Advanced" button on a job's page offers
  the others, each with what it costs: when a mirror stops and asks, how long deleted files are kept, and more.
- ⏰ **A sync that waits for your answer reminds you** every week, instead of telling you once.
- 🔔 **You hear about a job that has almost stopped moving.**
- 🔐 **You see what will run as root.** A new or changed command is shown, and asked about, before it's installed.
- 🔗 **rsync and tar: keep hard links and extra permission details**, as a choice.

Already out: see the [changelog](#changelog).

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
monitoring, the recovery rehearsal — with whatever it finds installed already ticked. Only what you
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

**Where it puts things:** scripts in `~/scripts/`, timers in `~/.config/systemd/user/`, settings and passwords in
`~/.config/backupmanager/` — and outside your home folder only for what needs root, after you've seen the command.
Every file and folder it writes, and what it never touches: **[docs/FILES.md](docs/FILES.md)**.

To rebuild a computer **without** it, use the config backup plus `backupmanager-restore.sh` — a standalone bash
script that's saved next to every config backup (and inside it, and in `tools/` here):

```bash
bash backupmanager-restore.sh backupmanager-config-<host>-<date>.tar.gz.gpg      # asks before each step
bash backupmanager-restore.sh ARCHIVE --yes            # no questions; a job with files missing stays paused
bash backupmanager-restore.sh ARCHIVE --data           # …and bring back the files that are missing
bash backupmanager-restore.sh ARCHIVE --dry-run        # just show what it would do
bash backupmanager-restore.sh ARCHIVE --data --from=local   # jobs with several destinations: restore from the USB / local one
```

It unpacks the archive (asking for the passphrase), installs rclone / restic / borg / fuse with your package
manager, puts back the rclone remotes, repository passwords, scripts, systemd units, SSH config & keys and
root files (an existing different file is kept as `*.before-restore-<date>`), adds only the **missing** fstab and
crontab lines (shown first), turns mounts back on. Then it
compares every job's folders with its newest copy, syncs included: nothing missing, the job is on again; files missing, it
offers to bring them back (a sync runs the other way round, once) or leaves the job paused. Nothing that's there is replaced. Needs only bash, tar and python3 (gpg for encrypted archives).

### What keeps working without it

| Keeps working with backupmanager removed | Needs backupmanager's helper copy (`~/.config/backupmanager/bin/backupmanager.py`) |
|---|---|
| Your backup jobs (restic, Borg, Kopia, tar), syncs, snapshot schedules and replication: plain scripts + systemd timers (older syncs: cron) | Scheduled **config backups** and **restore drills** (their timers run that copy) |
| **Every alert:** Discord, ntfy, Gotify, email, the JSON webhook and Apprise (when it's installed), from your own jobs **and** from jobs root runs (the 📮 outbox), sent by `bm-alert.py`, a small helper in plain Python | The uptime monitor, "a backup is overdue" alerts and the status web page |
| Check-ins to a monitoring service (`bm-checkin.sh`) | Extras on top of an alert: Prometheus metrics and the "unusual backup size" check |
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

**Programs: what's missing or old, ticked and installed in one go**

![Programs: what's missing or old, ticked and installed in one go](https://raw.githubusercontent.com/sudoicezen/backupmanager/screenshots/20-programs.svg)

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

I'm not a programmer. I can write a decent script, not much more. So I turned to Claude, which wrote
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
### 2026.12.20.1

**A safety release. Please update.** Two full reviews read every part of the program line by line and ran it, and then read the fixes
again. Most of what they found is fixed here. Your job files are written again once, after you say yes (settings format 44); until
then they keep running as they are.

**Look at these yourself after updating:**

1. **Cloud mounts.** A backup or sync into a folder that's an rclone mount used to say ✅ while files were still uploading. Now it
   waits up to 2 minutes and says when some are still on their way. If such a job says so, keep the mount running.
2. **Held backups from before.** A backup set aside because many files vanished, by an older version, could stay for ever without
   a way to release it. The next run finds it and offers **🔓 Release** (Enter on the job).
3. **"Every 18 hours" from Backrest.** A plan imported with a step that doesn't fit a day ran at uneven times. It now runs at the
   nearest even step (every 12 hours for 13 to 23), which its note says. If you keep "the last N" snapshots, that reaches back less far.
4. **A mirror whose files are replaced all the time.** Dated database dumps, for example. Mirrors now stop and ask when more than half the files
   on the other side would be deleted (20 files or more). If that's normal for one of yours, change it under **✏️ Edit › Advanced**.
5. **"Skip these" lines with a `*`.** Do you have a line like `2019*` in an rclone sync? It used to skip only files with such a name.
   Now it also skips folders, like `2019-trip`, with everything in them. The update names each sync this touches. To go on copying
   such a folder, change the line.

**Any folder name works now.** A sync's, restic job's or Borg job's folders and lists are kept in small text files beside its script,
and the script reads them instead of having them written into it. Brackets, quotes, `$`, `#` and spaces at either end can't cut a
list short any more. If one of those files goes missing, the job stops and tells you, instead of backing up the wrong thing. Config
backups carry them. A folder name with a line break in it can't be used: you're told when you save, with a command to rename it.

**"Done" means it's on the disk, and whole.**
- When this computer's own disk was full, restic backups failed or hung for ever, even with plenty of room on the backup drive. Now they
  work, a bit slower, and the log tells you to free some space.
- When that disk fills up in the middle of a restic backup, the backup could get stuck and block every later one. Now a stuck one is
  stopped within the hour, you get an alert, and the next backup starts as usual.
- A copy is finished only when it's really on the disk, also after a power cut. What a cut-off run left half-written is compared by
  content and made again.
- If a file name has a broken letter at the end (an old-style "é", for example), the check after a power cut could skip the file that came
  after it, so a damaged copy stayed. Now every file is checked.
- A drive or a folder that's away is never taken for "you deleted everything": nothing old is removed until it's back and compared,
  for every kind of backup. A drive that goes away while a backup runs is a failed backup, not a ✅.
- A restic folder that disappears just before the backup starts fails that destination instead of being left out silently.
- After the clock jumps, nothing is cleared for its age.
- Copying ZFS snapshots to another computer carries on by itself when the connection dropped at the very end. Until now it kept failing until
  you repaired the copy by hand.
- If the power goes out while a restic backup is clearing out old backups, the next backup goes through. It may first wait a few
  minutes, to be sure nothing is still using the repository. Until now that next backup could fail.
- When the drive is full, a Kopia backup now says it failed. It could say "saved, but some files couldn't be read" when nothing had
  been saved.
- When the drive fills up during a Borg backup, that backup fails and the older ones stay safe. Until now Borg could save a broken backup,
  say "warning", and leave the whole repository damaged. Borg now keeps 64 MB of the drive free for this.
- A tar archive from a run that was cut off at the very end is cleaned up later like any other. It used to stay for ever.

**Two-way syncs**
- If one side of a two-way sync is a cloud drive you mounted as a folder, the sync could stop and warn about ransomware although nothing
  was wrong. That false alarm is gone. A real one still stops the sync.
- If the line to a cloud went dead while a file was being sent, some clouds kept the first part of it under its real name. The next run
  took that for the newer version, and your whole file was set aside as a `.conflict1` copy. Now such a file is sent again in full.
- When everything on one side is deleted, the sync waits for your answer. It no longer says "failed, try again".
- A side that went back in time (an older copy of a drive) is asked about.
- When a two-way sync deletes a file, it keeps a copy for a while, in case you want it back. For some cloud drives, the app didn't show
  you those copies. Now it does.
- A sync goes on by itself once a drive that was away is back.
- When a sync can't read the new version of a file, its earlier version stays in the copy. Until now that file could be missing there until
  the sync went through.
- A sync that waits for your answer reminds you every week, also when its alerts are set to "once".
- A "Skip these" line with a TAB in the name is really skipped. Until now rclone copied that folder all the same.
- If you choose a running sync to stop and it ends by itself first, the app no longer stops the next one in the list.
- You can pause a root sync whose folder was moved. Until now the pause was refused, and the alerts kept coming.

**Restoring**
- The restore script looks at every job's folders first. It brings back what's missing (also in the other direction for a sync), or
  leaves the job paused. It's safe after a power cut, and running it again goes on where it was.
- A file that was a link into your dotfiles stays a link when it's put back.
- Find a File can put a file back into its original place when the whole folder was deleted.
- Kopia backups are listed in your own time, not UTC, so "the one from before the mistake" really is.
- A scan for existing backups says when it couldn't read everything. Until now it showed what it found as if that were all.
- Kopia's "Restore Whole Snapshot" says it's one folder, and names the job's others.

**Secrets**
- A login with `@` in its password no longer shows in logs and alerts; addresses in menus and lists never show a login.
- Config backups made "without passwords" leave out every password, also in scripts, crontab lines and plugins' logins, and name what
  couldn't be checked.
- What root may use from an rclone config is checked against a list of safe settings before root runs.

**Also new**
- An **Advanced** button for syncs and restic jobs, with a safe choice already picked: a mirror stops when it would delete more than half
  the files; kept copies on a full disk go oldest first; a held sync reminds you every week; "keep it until I release it".
- rsync and tar can keep hard links, ACLs and extended attributes (on for new jobs between Linux disks).
- The warning about far more changed files than usual works again after the computer's clock was wrong.
- A storage limit warning is sent again the next day if nobody could get it.
- If a job has almost stopped moving, you get a message. The job goes on, unless it's a restic that's completely frozen.
- The daily disk check reads ext4's own error count, which can show a failing disk or cable before files are lost.
- Folder names with brackets, like `Batman [#404]`, are shown whole, also where you confirm a deletion.
- The recovery scorecard knows a USB disk you put away after the backup is another disk.
- **Find Backups on Selected Remote** no longer closes the app on a slow computer.
- Merging and splitting jobs say what stops being kept or checked before you agree.

**Add-ons** (update them under 🧩 Plugins): Docker / Podman 14, Backrest importer 14, WireGuard 13 and others. See `modules/CHANGES.md`.

Tested in a virtual computer whose power was cut, whose drives were pulled out or filled up, and whose network was cut off, in the
middle of backups and syncs, more than a hundred times. After each time every file was compared. That's how several of the mistakes above were found.

Also tested on Fedora 45 (restic 0.19, Borg 1.4, Kopia 0.23) as a full restore onto a new computer: every job back, every file the same.

### 2026.12.16.1

**Please update. This release fixes mistakes that could lose files or lock you out.** Every part of the program was read line by line
and run, and then the fixes were read again. Three things to look at yourself:

**1. Syncs and mounts on an SSH server (SFTP).** Opening one and saving it dropped the first `/` of its path: `nas:/srv/photos` became
`nas:srv/photos`, a folder in your home there. If you edited one with a full path, look where it points. Other cloud services aren't affected.

**2. Two-way syncs to an encrypted remote.** When the sync was first set up, a file that differed on the two sides could be missed, and the old copy
replaced the newer one. The replaced copies are in `.backupmanager-kept` for the job's days.

**3. Shares with a space in their name** (like `//nas/My Share`). Their disk was read as full, so files a sync deleted or replaced weren't kept.

**Made easier**

- ♻️ The restore script (`backupmanager-restore.sh`, for rebuilding a computer without this app) now looks at every job's folders before it turns the job on,
  syncs too. Nothing missing: on. Files missing: it brings them back, a sync the other way round, or leaves the job paused. Tested whole on blank Fedora and
  Ubuntu machines. **After updating, make a new config backup:** syncs that root runs on a timer weren't in the older ones.
- 📁 A job with several folders skips one that's away (a drive that's unplugged) and backs up the others. You're told which, and again when
  it's back. Until then no old backups are removed.
- 🎛️ Notifications › Advanced: how often a warning that keeps coming back is said, whether "alerts off" still tells you that a job has stopped
  running, and when a filling disk is worth a message.
- 🪟 Two open windows no longer overwrite each other's changes. Esc closes every window. The pages work in a small terminal.

**Could lose files**

- SSH hardening's undo didn't work after a power cut.
- The firewall's and SSH's automatic undo, for when a change locks you out: the firewall's loaded nothing and said it was done.
- A two-way sync with one side emptied: three presses of Enter removed the good side too. It now asks for "I agree".
- Merging two syncs dropped the other one's "keep deleted files" days.
- "Bring the files back": another run of the same sync could delete good files meanwhile.
- A wrong clock could delete each new restic backup as it was made. Kopia and Borg made a new, empty repository where the disk wasn't connected.
- Clonezilla to a cloud: disconnected before the image was uploaded.
- 🗄 Restore a database never worked since 2026.12.09.92.
- SSH hardening tried a second time within two minutes was undone by the first try, while the app said "hardened"; on a full disk the server's SSH settings
  were emptied.
- Borg's "Prune now" could remove the good archives when one was dated ahead. "Merge all" could stop scheduled jobs.
- Syncs that root runs on a timer were missing from config backups.

**Said ✅ when it wasn't**

- The first-backup guide with a folder left out; tar on a computer that isn't in English; the recovery rehearsal after a failed restore;
  Kopia's check, which read its own cache; a check whose alert never arrived; "Test" for notifications with nothing set up.

Existing jobs: their files are written again once, after you say yes (settings format 43). Everything found, and what's still open: docs/REVIEW-2026-12-15.md.

### 2026.12.15.3

**Please update: two serious bugs with restic jobs.**

**1. A restic job saved from its form was named "Yearly"**, whatever you typed (since 2026.12.10.138). A second job
replaced the first one, and editing a job made a second one next to it. **If you have a job called "Yearly" (or "the Last
N"):** open 🛟 Backups › Restic and check which folders it backs up. Jobs it replaced no longer run: add them again, with
their old repository and password (the password is kept as `Yearly.pass.old-<date>` in
`~/.config/backupmanager/restic-secrets`, and the backups themselves aren't touched). Jobs made with the first-backup
guide, and Borg, Kopia, tar and Backrest jobs, were never affected.

**2. A restic job with every "keep" number at 0 could lose all its backups.** With 0 for daily, weekly,
monthly and yearly there is no rule for what to keep. restic then keeps everything, and so did this app — until
2026.12.10.195. Since then one run removed **every** backup of that job and reported success. Now nothing is removed, the
log says why, and the form asks for at least one number (or -1 to keep them all). Jobs with any number above 0 were
never affected. At its first start this version asks to write your job files again: say yes, that brings the fix to them.

**Also fixed**
- **Updating while a backup was running** could break that run without an alert: scripts are now swapped in whole.
- **Real-time syncs** no longer miss a file saved during a long first run, or while ▶ Sync now was running.
- **Two-way syncs:** a folder that couldn't be listed for a moment was taken for an empty one, so an older copy could
  win over a newer file. Now nothing is changed, and the next run tries again.
- **tar backups to a slow server** get 30 minutes for its answer too, instead of being sent again and again.
- Restore drills wait for a repository that's in use instead of reporting a failed restore. A first backup that takes
  days is no longer "overdue" while it runs.
- Merging a converted Backrest plan into another job keeps its own rules for what to keep.
- One job file that can't be written no longer stops the others from being rewritten; Proxmox Backup Server jobs are
  rewritten too.
- Add-on **WireGuard**: setting a host up again through its own tunnel no longer cuts it off.

### 2026.12.15.2

**A safety release: please update.** The whole app was reviewed several times over; this fixes what was found. Some of
it could lose data. At its first start it asks to write your job files again — say yes: that's what brings these fixes
to your existing jobs.

**Your data**
- **A mirror never empties your copy by mistake.** When the source folder turns out empty (an unplugged drive, files
  deleted by accident), the mirror stops and asks. That check was off with a deletion limit of 0, for a source on
  another computer, and when counting the deletions failed.
- **Backups get the same check.** When a job's folders are suddenly empty, its old backups are not thinned that run —
  for restic, Borg, Kopia, tar and Backrest plans.
- **Big files to a slow server arrive.** A sync gave a server 1 minute to answer after an upload; one that needs longer
  (Seafile with files of many GB) got the same file again and again, and the sync never finished. Now 30 minutes.
- **Mirrors and copy syncs keep what they delete or replace** for 14 days, in a hidden `.backupmanager-kept` folder at the
  destination (7, 14, 30 days or off, per sync). Nothing is kept on a disk with less than 10% free. Removing a sync, or
  changing its destination, offers to delete its kept copies.
- **Changing a repository's password never locks out another job:** the old password stays valid until every job on
  that repository has the new one, and you're told which one hasn't.
- **Borg** excludes with a folder in them (`.local/share/Trash`) work; a **Kopia** exclude for one folder no longer
  applies to the others, and its repository folder is only made when you add the destination.
- **Restoring a container stack** can no longer write outside its own folders.

**Security**
- **Shared folders (Samba / NFS): anonymous guests never act as root**, also not in a folder that belongs to root.
  If you share one, save the share again after updating.
- **What root runs reads only root's own files:** never one behind a link or in your home folder, and never an rclone
  setup that starts a program.
- **Config backups "without passwords" leave out every login:** in any address, and in old copies of your settings.
- **Restoring a config backup** puts only real SSH keys and saved versions into ordinary folders, never as programs.
- **Importing a job from a file is gone:** such a file could decide what this computer runs or deletes. Exporting
  stays, and using an existing repository works as before.

**Also**
- A restore with the plain-bash kit alone brings back the alert sender, so failed backups are reported at once.
- Logs no longer grow for ever: 60 days and the newest 200 per job (checks and restore drills 400 days).
- The Discord test says when the message didn't go. A folder name with a comma is one folder.
- Add-ons: **Docker/Podman** (works with podman-compose; a stopped stack isn't moved; a volume is emptied only after its
  backup was read in full), **WireGuard** (setting a host up again keeps its address and its working tunnel),
  **sharing**, **Backrest importer**, **disk tools** and **rehearsal**.

Everything found, with its fix: [docs/REVIEW-2026-12-15.md](docs/REVIEW-2026-12-15.md); the choices made:
[docs/DECISIONS.md](docs/DECISIONS.md).

### 2026.12.15.1

**A nightly config backup no longer fails over root's job scripts.** A scheduled 🛡 Config Backup runs as you, with no
password, so the scripts root runs for your jobs (Backrest plans, their checks and restore drills, disk health — kept
root-only on purpose) couldn't be read, and every night ended "made, but files were left out".
- Those scripts are made from your settings, which are in the backup. So now they're listed as "made again from your
  settings on restore", not as missing files, and the run is ✅ (anything else that can't be read is still a ⚠️, and
  without the settings in the archive they're still counted as missing).
- **After a restore** the app names them and opens 🩺 Setup Doctor › 🔄 Rewrite All Job Files, which writes them again
  (it asks for your password). The plain-bash restore kit lists them and says the same (no settings rewrite needed
  for it: every config backup carries its own copy of the kit, so the next one has it).
- 🔄 Rewrite All Job Files now also brings back the daily disk-health check on a new computer (only its timer came back
  from the backup; its script was rewritten only when it was already there).

**Version numbers carry the real date again:** `2026.12.15.1` is the first release of December 15 (the date part had
stayed `2026.12.10` since the 10th). Same shape as before, so every installed copy still sees it as newer and shows
these notes. Versions are git tags; GitHub releases only for milestones.
<!-- recent-changes:end -->

## License

MIT — see [LICENSE](LICENSE).
