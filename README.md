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
### 2026.12.10.233

The README and the screenshots, made easier to read.
- **Screenshots show again.** The pictures had no size of their own, so GitHub showed them as tiny boxes (or not at
  all in the README's table). Each now carries its real size, the README shows four key screens one per row, and the
  screenshots branch has a gallery page with every screen, large.
- **The README starts with what a newcomer needs:** why backups matter, ten reasons, a fit check, what it does and
  the quick start, which used to sit two-thirds of the way down. It now also mentions surviving power cuts and hangs.
  The technical details (what it adds on top of the tools, the full feature list, where every file goes, signed
  releases, working on the code) moved to [docs/TECHNICAL.md](docs/TECHNICAL.md).
- Out-of-date lines corrected: schedules are systemd timers (cron only for older syncs), the Backrest importer is an
  add-on, 400+ tests.

### 2026.12.10.232

**The Backrest importer is now an add-on** (🧩 Plugins › "Backrest importer"), as decided in the trim: importing is
something you do once, running your plans is what matters every day.
- **Plans you've already imported don't need it and keep running exactly as before**, including plans imported by
  the earliest releases and merged plans: their scripts, timers, editing, merging and splitting, drills, the Doctor's
  checks and "Switch to Real Paths" are all still built in. A test loads the app without the add-on and runs them.
- If you have imported plans, the add-on stays on for you: its checked file is fetched once at start-up, with a
  one-time note saying so. Nothing disappears from your menus.
- Without it, the import buttons offer to turn it on (a checked download, like the other add-ons).
- Next in this add-on: converting imported plans into standard backup jobs, as if they had always been set up here
  (same repositories, no re-upload).
- Job files don't change (no settings-format step).

### 2026.12.10.231

**A stuck job is now noticed and stopped, and a long one never is.** A job could hang (a network share that stopped
answering, a connection that died without closing, a disk that stopped responding) and keep its lock, so every later
run was skipped until someone noticed. Now a watchdog runs beside each of your restic backups, imported Backrest plans,
syncs and replications:
- It watches the job's working programs (restic, rclone, rsync, zfs, a database dump…): what they read (files and
  network replies alike) and the CPU they use. As long as anything moves, the job runs, for days if it has to (a
  first copy of tens of terabytes is never cut short). What they write doesn't count: a hung restic or rclone still
  prints progress lines, and ssh still sends keepalives.
- If nothing at all moves for 30 minutes, only that stuck program is stopped. The job itself carries on: it reports
  the step as failed (a Backrest destination stopped part-way can never pass for a success), you get the usual alert
  with "no progress for 30 minutes in <program>" as the reason, and the next run starts afresh. Waiting for another
  job's lock is waiting, not stuck: it's never stopped. A pre-backup step that sits silent for 30 minutes (a database
  dump blocked on a lock) counts as stuck too.
- Two-way syncs and Btrfs replication are only reported, not stopped: stopping them mid-run hasn't been proven safe
  yet.
- Why this way and not a time limit: [docs/DECISIONS.md](docs/DECISIONS.md). Borg, Kopia and tar backups get it next.
- Settings format 33: your job files are written again once, so existing jobs get the watchdog.

### 2026.12.10.230

The power-cut test again, this time with scheduled syncs on systemd timers (2026.12.10.229): the timer syncs, as you and
as root, ran their missed run 18–20 seconds after the restart, the cron ones didn't (as expected), interrupted syncs
showed "⏹ stopped before it finished", and nothing was lost. Imported Backrest plans now remove the lock left by the
power cut at their next run and clean up as usual. One gap was left:
- **Your own restic backups waited 10 minutes to remove old snapshots after a power cut** when root's Backrest plans
  were running at the same moment (they all start together after a restart). The leftover-lock check refused while
  another user's restic ran, even for a lock made before the restart. Now only another user's restic that started
  in the last 2 minutes holds it back (one running longer already holds its own lock, which is seen and left alone),
  and the check runs again right before removing old snapshots, so the clean-up goes ahead instead of waiting.
- **Safer in three rare cases** (from the review): a lock whose process is still a running restic is never removed,
  whatever the clock says (a clock that jumps forward at start-up, a paused virtual machine); a lock renewed in the
  last ~6 minutes is left alone (a second computer with the same name sharing the repository could still be using it);
  and the list of locks must be the same right before the unlock, so a run that started meanwhile keeps its lock.
- Settings format 32: your job files are written again once, so existing backups get this.

### 2026.12.10.229

**Scheduled syncs run on systemd timers instead of cron.** The power-cut test showed that cron skips a run that was
due while the computer was off (zero runs after the restart), while timers ran it within a minute or two. Why, and
what it means: [docs/DECISIONS.md](docs/DECISIONS.md).
- **New scheduled syncs** (as you or as root) get a systemd timer with your schedule. A run missed during a power cut
  happens soon after the restart, and a run still going is never started a second time. The sync form says
  "Scheduled" instead of "Cron"; a custom schedule is still typed the cron way (`30 1 * * *`) and converted.
- **Syncs already on cron keep running exactly as before.** Nothing is moved behind your back: the 🩺 Setup Doctor
  shows an ℹ️ "Move it to a systemd timer" offer on each one. The move puts the timer in place first and only then
  removes the cron line; if the line can't be removed (or your crontab can't even be read), the timer is taken away
  again and the sync stays on cron (it never runs twice and is never left without a schedule). A timer that couldn't
  be started is removed again, never left half set up.
- **One thing cron did that a timer of your own doesn't:** cron ran your syncs while nobody was logged in. Your own
  timer runs only while you're logged in, unless lingering is on (a run missed meanwhile happens when you log in).
  Moving a sync that runs as you asks first when lingering is off, with the command for a server
  (`sudo loginctl enable-linger $USER`); saving one says so too. Root syncs don't need it.
- A schedule systemd can't write the same way ("the 1st of the month **or** Mondays") stays on cron, and saving it
  says so. `@daily`, `@hourly`, `@weekly` and `@monthly` convert, and so do weekday ranges that start on Sunday
  (`0-3`) — also for Backrest plans imported from now on.
- Like the cron line (`>/dev/null`), the timer sends nothing to the system journal: the sync writes its own log, and
  root's output names your files. Root's timer gets `HOME=/root`, as cron gave it.
- No cron daemon is needed any more for new setups; the app only asks for it while a sync still runs from cron.
- Pausing or deleting a sync takes its timer away; uninstalling removes root's sync timers too; "What this job made"
  lists the timer and its service.
- Restoring a config backup sets scheduled syncs up the way they were saved (cron ones stay on cron; the Doctor then
  offers the move).
- Existing job files don't change (no settings-format step): only syncs you move or save as new get a timer.
<!-- recent-changes:end -->

## License

MIT — see [LICENSE](LICENSE).
