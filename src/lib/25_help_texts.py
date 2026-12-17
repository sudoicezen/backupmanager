# --- PER-PAGE HELP (❓ Help button / F1) ---
RCLONE_VS_RSYNC = """
## rclone or rsync?

Both copy and sync folders; they're good at different things.

| | **rclone** | **rsync** |
|---|---|---|
| Where it copies | 70+ cloud services and protocols (Google Drive, OneDrive, S3, Seafile, SFTP, WebDAV…) plus local folders | Local folders, other disks, and other machines over **SSH** (`user@host:/path`) |
| Two-way sync | ✅ `bisync` (Real-Time Sync & Jobs, mode Two-Way) | ❌ one direction only (mirror or copy) |
| Changed files | Re-copies whole files | Sends only the **changed parts** of a file (delta transfer) — much faster for big files that change a little |
| Linux details | Times and (with options) permissions; no hard links, owners or ACLs on most clouds | Keeps permissions, owners, times and symlinks (`-a`). Hard links, ACLs and extended attributes too when that is ticked under ⚙️ Advanced (new jobs between two Linux disks start with it on); otherwise hard links become separate files |
| Encryption / mounting | Can encrypt (crypt remotes) and mount remotes as folders | No; relies on SSH for encryption in transit |
| Setup | An rclone remote per service | Nothing but SSH access (keys) to the other machine |

**Use rclone** for cloud storage, two-way sync, or encrypted remotes. **Use rsync** for local disks, a NAS or
server you reach over SSH, and big files that change a little (VM images, databases, mailboxes).
In backupmanager both are sync jobs with the same triggers, `.sync` safety markers and logs; the **Tool**
column on Real-Time Sync & Jobs says which one a job uses.
"""

VIEW_HELP: dict[str, str] = {
    "view-debug": """
# 🐞 Debug Report & Debug Mode

For when something doesn't work and you want to show someone (or an AI) what's going on.

**Debug mode** notes every command the app runs, with its result, in `debug.log` (in backupmanager's settings
folder, at most 2 MB). **The debug report** is one text file: versions, every job with its destinations, switches,
merged plans and folder mappings, timers, the settings part of each job's script, the end of each job's last log
(Backrest plans' too — tick it, it asks for sudo), Setup Doctor's findings, why jobs weren't merged, recent
activity and the debug log.

**Personal details are replaced before it's written**: your user name, home folder and host name, IP addresses,
domains, bucket and rclone remote names, e-mail addresses, logins in addresses, webhooks and anything that looks
like a password, token or key — with placeholders that stay the same (<ip-1>, <bucket-1>…), so it still shows
what's the same and what's different. Add your own words to hide. Password and key files are never read. You see
the report before you send it; only you can read the file (`~/backupmanager-debug-DATE.txt`).

The same menu is also on 🩺 Setup Doctor (🐞 Debug Report / Debug Mode…).
""",
    "view-rehearsal": """
# 🚑 Disaster Recovery Rehearsal

Proves you could get running again — not just that the files exist. A throw-away VM is rebuilt from your backups:

1. **➕ Plan a Rehearsal**: pick the backups (restic, Backrest plans, borg, kopia — the newest restore point of
   each). It lists what's in them and suggests what to do with each folder: **copy** it into the VM (configs,
   compose files, app data), **share it read-only** straight from the backup (big folders: movies, photos — nothing
   is copied; it also proves those files really are in the backup), or **leave it out**. Sync jobs: their copy can
   stand in for the source, read-only — the report reminds you a sync isn't a backup (it mirrors deletions).
2. **Container stacks** found in the backup are started; **database dumps** (🗄️ pre-backup steps, Immich's own) are
   loaded into fresh databases. Stacks this computer runs whose compose file isn't in any backup are listed too — a
   finding in itself.
3. **Immich**: the database is restored with Immich's documented steps, **OAuth is switched off and password login
   on** (its login server can't be reached from the sandbox), the admin password is reset for you, and every photo
   and video in its database is checked for its file.
4. **Cut off**: the VM reaches the internet only while Docker is installed, before anything of yours is in it. Then it
   moves to a network with no route anywhere; only this computer can reach it — and that's checked before anything
   starts. Every restored backup job, sync and timer is switched off; backup / sync / update containers aren't
   started; rclone's settings are renamed.
5. The **recovery report**: what came back, time to recover, databases and their tables, web pages answering, files
   missing, and how to open each app from your desktop (`ssh -L PORT:192.168.124.10:PORT you@this-computer`).

**💡 Light or 📦 Full**: light copies configs and app data and shares the big folders read-only; full really restores
everything onto a data disk of its own (restored on this computer, handed to the VM, put in place with bind mounts
— no second copy). Full shows how much space it needs against what's free, and warns: the whole restore point is
read (cloud providers may charge for downloads); a lack of space needs "I agree".

**Where the disks go** (asked each time): a **ZFS pool** — a zvol per disk, thin, 16K blocks, lz4, `volmode=dev`
(the host never scans what's inside), metadata-only caching; removing the VM is `zfs destroy` — a **Btrfs** file
system (a subvolume with copy-on-write off), libvirt's usual folder, or a folder you name (it must be reachable by
libvirt's own user — checked).

**Your backups are only read** (restic `--no-lock`, borg `--bypass-lock`), on this computer. The VM never gets your
repository passwords or cloud logins (no rclone settings passed in), so nothing in the sandbox can change or delete a
backup.

**🔑 From scratch**: the real test of a disaster — you restore, inside the VM, with only your repository passwords
(from your password sheet). The VM never gets your cloud or ssh logins: this computer opens a **read-only gateway**
to your real repositories (rclone serves each one, append-only, on localhost; a proxy in front lets only reads
through) and an ssh tunnel brings it into the VM as `rest:http://127.0.0.1:8900/`. You get logged in with a guide;
`sudo dr-restore` asks for each password and restores (or do it by hand with restic). Log out and everything is
started and checked; the report says whether the password worked, how long it took, how much was read — and how
many attempts to change a repository were refused. restic (and Backrest plans) only; borg and kopia jobs are
restored by this computer as in Light. No firewall change is needed: the tunnel rides on this computer's own ssh
connection to the VM.

**🖥 Log In** to look around; **🧹 End It** removes the VM and the restored copies (they hold your passwords).
**🗓 Every month** (Enter on one): runs unattended and sends the report — needs sudo without a password.

Everything is a plain script in the rehearsal's folder (`rehearse.sh all | ssh | report | down`). Needs libvirt /
KVM, virtiofsd (shared folders) and rsync. Shares from restic / borg / kopia need `user_allow_other` in
/etc/fuse.conf (asked first).
""",
    "view-uptime": """
# 🚦 Uptime Monitor

Like Uptime Kuma, built in. Every minute a background check (a user timer running backupmanager's
`--watch`) looks at each monitor:

- **🐳 Container** — running, and not "unhealthy" (if it has a health check). Docker or Podman.
- **🖥 Virtual machine** — running (libvirt / virsh).
- **⚙️ systemd service** — active.
- **📶 Ping** — answers. **🔌 Port** — accepts connections (host:port).
- **🌐 Web page** — answers with an OK status (200-399 by default), optionally containing a word you choose.

**Grace time**: an alert goes out only when it's been down that long (a restart or update that takes 30 seconds
stays quiet). Then a reminder every N hours while it stays down, and a 🟢 "back after …" when it recovers.
Alerts go wherever 🔔 Notifications sends (Discord, ntfy, Gotify, email, Apprise).

🔍 **Find Containers & VMs** adds them all in one go. ⏸ Pause one during maintenance (Enter on it).
Containers are asked as you — be in the docker group (or use rootless Podman).

**✅ What's Checked** — one list of everything: every container, VM, service, host and page (and the containers /
VMs found here that aren't watched yet — tick to watch), and every backup job. Untick to pause a monitor or to
leave a backup job out of overdue alerts, the health report and the status page. "Pause every monitor" for
maintenance in one go.

**📄 Health Report** — monitors (status, how long, uptime), backups (last success, overdue, size) and space at the
destinations, in one text: show it, save it, send it now — or weekly (🔔 Notifications › Weekly summary).

**🌐 Status Web Page** — opt-in, off by default. A read-only page like Uptime Kuma's status page, plus JSON at
`/api/status` for n8n, Home Assistant, Homepage… Password-protected; "only this computer" by default (reach it
with `ssh -L 8787:localhost:8787 server`). Your firewall isn't changed.

**n8n & co**: 🔔 Notifications › Webhook sends every alert as JSON to an n8n (Home Assistant, Node-RED…) webhook.
The status page can also take **actions** (opt-in, its own token): `POST /api/action` with `{"action":"report"}`,
`{"action":"check","monitor":"name"}` or `{"action":"backup","job":"name"}` — only the jobs you tick.

**Ports**: the status page's settings list every port in use here (and the ones containers publish, even stopped
ones), suggest a free one that isn't the usual port of a popular app (n8n, Uptime Kuma, Home Assistant…), and refuse
a taken one.

""",
    "view-backups": """
# 📋 All My Backups

Every backup job in one table — restic and Backrest plans, borg, kopia, tar, Proxmox Backup Server, ZFS / Btrfs
replication and snapshot schedules — with what it protects, where it goes (+N more when there are several
destinations), when it runs, its health (✅ ⚠️ ❌) and when it last succeeded.

**Enter on a job**: back up now, edit (folders, schedule, switch destinations on / off), snapshots, restore,
destinations, split a destination off, what changed between two backups, copy it to another computer, what it
made. They open on the job's own tool page with the job selected — everything else is there too.

**➕ New Backup** asks what you want to protect and where it should go, then recommends the tool (the first one
is the one to pick if unsure) and opens its form. **🔀 Merge Duplicates** finds jobs that back up the same folders.
""",
    "view-seccheck": """
# 🔐 Security Check

Every backup job, sync and the program's own settings checked for the safeguards that are usually recommended:

- **3-2-1**: an off-site copy, and not just one copy; never on the same disk as the data it protects.
- **The password**: private (chmod 600), not stored on or inside the backup drive.
- **Encryption** wherever files leave in readable form (tar archives, syncs to a cloud).
- **Proof**: a scheduled repository check and a restore drill.
- **Being told**: failure notifications, overdue-backup alerts.
- **Starting over**: a backup of backupmanager's settings and a printed recovery sheet.

🔧 marks fixes made right here — they only change things on this computer (permissions, timers, scripts) and
can be switched off again on the job's page. **🔧 Fix the Simple Ones** applies all of them after showing the
list. The rest open the right place (Destinations, Notifications, Config Backup…).

An **undeletable (append-only) copy** is listed only as 💡 optional: nothing can be pruned there, so it suits an
extra copy, not everyday backups — and it needs a change in the cloud account.
""",
    "view-findfile": """
# Find a File in Any Backup

Type part of a name (or wildcards: `*.jpg`, `invoice-2024*`, `Documents/taxes*`). Every version in every backup
job — restic, Backrest, Borg, Kopia and tar — and in ZFS / Btrfs snapshots is listed, grouped by file, newest
first. Restic searches all snapshots at once; Borg, Kopia and tar read each backup whole, so they search the
newest N (10 by default).

**Enter** on a result: restore that version — to a separate folder (nothing existing is touched) or back where
it was — or show just that file's versions to pick the right day.
""",
    "view-exclude": """
# Exclude Advisor

Scans each backup job's folders (about a minute per job) for things that are big and come back by themselves:
caches, node_modules, Python environments, the trash, Flatpak apps, Docker / Podman image layers, search
indexes — plus Steam games and disk / ISO images (unticked: your call). It flags backups kept inside what a job
backs up, and jobs that copy the same folder to the same place.

**Enter** on a job to tick what to leave out; its script is rewritten with the new excludes in that tool's own
syntax. Older backups keep what they already have.
""",
    "view-fleet": """
# All My Computers: Backup Status

One row for this computer and one for every host on the SSH page that has a key login. Each is asked (over SSH,
read-only) for the state of its backup, sync, snapshot and mount services — the ones backupmanager makes:
did the last run fail, when did each last finish, are mounts up, how full is the fullest disk, and which
backupmanager version it has.

* ✅ all good · 🟡 a backup hasn't finished in 3 days, a mount is down or a disk is over 90% · ❌ a job failed,
  no backup jobs at all, or the host can't be reached.
* **Enter** on a row: its jobs one by one, an SSH session, or the log of a failed job.

Hosts with password logins can't be checked — set up a key on the SSH page first.
""",
    "view-doctor": """
# Setup Doctor

Checks that everything backupmanager set up still fits together — the plain files it wrote are the real
setup, so this is what keeps it trustworthy:

* every job's script and systemd unit files exist and aren't empty — a power cut right after saving could leave them
  empty before 2026-12-17, and such a job never ran again (❌ → 🔄 rewrite them from the job's settings; looked for
  at every start of the app too)
* timers are on, nothing has failed, mounts are running (🔧 turn on / start / show the log)
* the rclone remotes a job uses still exist
* password files exist, aren't empty and are private (🔧 chmod 600)
* scheduled syncs still have their timer (or crontab line); mount points exist; a sync still on cron gets an
    ℹ️ offer to move it to a timer
* every sync and backup folder still has its `.sync` marker (❌ missing / lost / replaced → the job doesn't
  run: 🔀 check the folder, then make or re-establish it)
* ✋ files you've edited by hand — that's fine: when a job is saved, backupmanager keeps a copy of your version
  first and asks whether to put it back (or to always keep it)

**🔄 Rewrite All Job Files…** writes every job's script, timer, check, restore-drill timer and limits file again
from its current settings. Run it after updating backupmanager, so fixes reach jobs you made earlier; it also
removes leftovers (like the check and drill timers of Backrest plans merged into another). Backups aren't touched;
files you edited by hand are kept as a copy. (The same thing as 🔔 Notifications › 🔄 Apply to All Jobs Now.)

**Enter** on a line to fix it, or to see **📄 what that job is made of** — every file, and how to run it by hand
without backupmanager. The same 📄 is in every job's own menu (Enter on a job).
""",
    "view-activity": """
# Activity Log

Every change made with backupmanager, newest first: jobs and mounts added, edited or removed, settings and
notification changes, firewall changes, compose / .env edits, rclone remotes renamed or deleted, and every
command it ran as admin. Nothing secret is written to the log (webhooks and passwords show as *(hidden)*).

**Enter on a line** for its details and, where a copy from before was kept:
* **↩ Undo** — puts that one job or setting back the way it was (and rewrites its script / timer).
* **♻ Restore** — for removed jobs, opens Removed Jobs with it selected (brings back its files too).
* **🛡** — puts the firewall rules back from the copy saved just before.
* **📄** — shows the earlier compose / .env file.

**🧾 Disaster-Recovery Sheet** writes a printable page (HTML + Markdown, in your home folder) listing every
repository, what it backs up, where the password FILE is (never the password), remotes, SSH hosts, mounts and
restore commands — what you'd need if this computer were gone.

The log keeps the newest 2000 lines; the settings copies the newest 200. Press **Ctrl+P** anywhere to jump
to any page or button by typing part of its name.
""",
    "view-files": """
# 🗂 Changed Files: Originals & Earlier Versions

The idea: backupmanager should never leave you unable to go back. So **before it changes one of your files** —
/etc/fstab, rclone.conf, your crontab, a shell start-up file, a job's script or systemd unit — it keeps:

* **The original** — the file as it was *before backupmanager ever touched it* — right next to the file, as
  `<name>.old-<date-time>`. Kept **forever** by default. This is how you put your computer back the way it was
  before you used this program. (Files that backupmanager itself created have no original: putting the
  "original" back removes them.)
* **A copy of each version** in a separate folder (`~/.config/backupmanager/file-history` unless you choose
  another one). Kept **30 days** by default. The copies are part of the 💾 Config Backup. (A crontab isn't a file
  you can keep something beside: its original is in that folder too, and is kept as long as the originals.)

**Enter on a file** to look at it, see its versions, compare one with the file as it is now, put one back,
save a copy now, or delete copies.

**Putting a version back** first shows you the differences and what may break. An example: you renamed an rclone
remote, and backupmanager changed your mount's systemd service to the new name. If you now put back the
*original* rclone.conf (with the old name), the mount would point at a remote that no longer exists — so you're
told which files use the new name. Files changed in the same step can be put back together. The file as it is
now is saved first, so a put-back can be undone too.

**⚙ Keep Settings** — originals: forever / a number of days / not at all; copies: a number of days / forever /
not at all; and where the copies go. Turning these off is **at your own risk**: it's strongly recommended to
keep both. A small daily timer (`backupmanager-file-history-cleanup`) deletes copies past their time — the
originals next to your files are never touched by it.

Without this program: the originals are plain files next to yours (`sudo cp /etc/fstab.old-… /etc/fstab`), and
the copies are plain files in the copies folder (`index.json` there says which file each one is).
""",
    "view-docker": """
# Docker

Managed by the optional **docker** module (with **container_common**). Install it from this page or
*Modules: Install, Update & Remove*. Then: containers (Enter on one for start / stop / restart / logs / shell /
remove…), compose stacks (up / down / restart / update), images, volumes and networks, and a clean-up that shows
what would go before anything is deleted.

**One folder for all your stacks.** The first time, you're asked where your compose stacks live: one folder, one
subfolder per stack (e.g. `/srv/stacks/jellyfin/compose.yaml` with its `.env` and `./data` next to it). Then one
backup of that folder holds every stack, and a rebuilt computer gets them all back. New stacks go there; a stack
living elsewhere is marked 📦 — Enter on it › 📦 Move it into the stacks folder (stopped, moved on the same disk,
started again with the same project name and volumes; moved back if it doesn't start). Change the folder any time:
☰ Actions › 🧩 Compose stacks › 📁.

**Files a container writes: yours.** A backup runs as you, so it can only read files you can read. A container
running as root (or as a user of its own) writes files your backup skips. So:

- **➕ Run a new container / ➕ New stack** make it run as you where the image is made for that: PUID/PGID for
  LinuxServer and hotio images; under Podman `userns_mode: keep-id` (with `user: "0:0"` for LinuxServer images).
  Rootless Podman's root inside a container is you outside, so plain images need nothing. For any other image you
  can choose `user: "you"` — not every image starts that way (the official nginx doesn't): if it won't, take the
  line out. Its folders are made by you before it starts (a folder Docker makes is root's).
- **Enter on a container › 🧑 Make the files it writes yours** says who owns what it writes now, what to add to its
  compose file, and the one-time command that gives the files it already made back to you (shown, never run).
- **The compose check** (📝 Edit, ✔ Check every compose file) flags a service that writes into your folders as root,
  with a 🪄 fix for `user:`.
- Databases (postgres, mariadb, redis…) are the exception: they write as their own user on purpose — back them up
  with a dump step (💾 Back up a container's data), not as files.
""",
    "view-podman": """
# Podman

The same pages as Docker, for Podman (rootless or rootful), from the optional **podman** module.
""",
    "view-k8s": """
# Kubernetes

A Kubernetes module (kubectl: contexts, namespaces, pods, deployments, logs, scale, rollout restart) is planned.
""",
    "view-modules": """
# Plugins

Every feature area is a plugin; only the ones that are on are in the menu. The core (All My Backups, Restore,
Scorecard, Notifications, Logs, Doctor, Debug, Updates…) is always there.

- **🚀 Guided Setup…** asks what this computer is for, in plain words, with what it finds here (programs installed,
  pools, containers, jobs you already have) ✔ ticked. Untick to hide pages — nothing they set up is changed.
- When a program shows up later (say you install Docker), the next start offers its pages once.
- A plugin only adds pages. The programs it works with are installed only when you say so on its page.

## Downloaded plugins

Optional parts of backupmanager that you download only if you need them. Each download is checked against the
SHA-256 fingerprint that this version of backupmanager expects — a file that doesn't match is refused and never
run. Modules come from the same GitHub repository and release as backupmanager; ⟳ Check for Updates keeps them in
step. A modules/ folder next to backupmanager.py (e.g. a git clone) is used without downloading, after the same check.
""",
    "view-vms": """
# 🖥 Virtual machines

Every libvirt / KVM virtual machine on this computer (the ones virt-manager shows), and whether a backup really
protects it.

- **✅ protected**: a backup job makes it still before the backup, saves its definition (XML), and copies its disks.
- **⚠️ half**: frozen, but the disk files aren't in the job's folders; or the job runs as you and only root can read
  the disks; or a disk is a block device (zvol / LVM), which a file backup can't read — use ZFS snapshots +
  replication for those.
- **❗ not backed up**: no job touches it. It's also listed on the 🛟 Recovery Scorecard.

**🛡 Back Up Selected VM…** picks a job (or a new Restic job just for VMs), how to keep the VM still during the
backup — a live snapshot (it keeps running), a pause, or a shutdown — and where to save its definition. It adds the
disk folders, the definition folder and the step to the job, and opens the job's editor to check and Save. If only
root can read the disks, it offers to add a read-only permission for you (an ACL, shown before it runs), or you can
skip that and use a job that runs as root.

**♻️ Restore Selected VM…** writes a plain script (in the scripts folder) that gets the disks and definition out of
the backup (Restic jobs do this step themselves), keeps the current disks as `.before-restore`, copies the restored
ones into place, re-creates the VM with `virsh define` and starts it — asking before every step. Read it, then run
it in a terminal; it doesn't need backupmanager.
""",
    "view-osalerts": """
**OS Error Alerts** send a message (Discord, and ntfy / Gotify / email if set up under 🔔 Notifications) when
the operating system reports a problem.

- **System log errors:** new journal entries with priority *err* or worse since the last check (the first
  check starts from "now", so old history isn't sent). Add words to *Ignore* for noisy, harmless messages.
- **Failed services:** system and user systemd services that newly enter the *failed* state.
- **Disks almost full:** any filesystem at or above the threshold (reported once a day per disk).
- **ZFS:** `zpool status -x` reports a problem (reported again only if it changes).
- Everything found in one check goes into **one** message. A systemd user timer runs the check.
- Reading the whole system log needs your user in the `systemd-journal` group (Debian/Ubuntu also accept
  `adm`): `sudo usermod -aG systemd-journal $USER`, then log out and in. The page tells you if that's needed.
- **Check Now (preview)** shows what would be sent without sending it; **Send Test Message** checks the Discord webhook.
- Where they go: the universal Discord webhook, a webhook of their own, or off — and whether email / ntfy get them too.
""",
    "view-rsync": """
**rsync jobs** copy folders between this computer, other disks and SSH hosts.

- **➕ New rsync Job…** opens the sync job editor with the tool set to rsync. Each side is a local folder or an
  SSH host written as `user@host:/full/path` (set up an SSH key for it first — jobs run unattended).
- **One-Way (mirror)** makes Path 2 match Path 1 and **deletes** files at Path 2 that aren't in Path 1
  (`--delete`); **Copy** only adds and updates, never deletes. rsync has no two-way mode — use rclone for that.
- **🧪 Preview (dry run)** shows exactly what would be copied and deleted without changing anything — worth
  doing before the first mirror run.
- Triggers, `.sync` safety markers (checked over SSH for remote sides), locks, logs and Discord alerts work
  exactly like rclone jobs, and rsync jobs also show on Real-Time Sync & Jobs.
- Real-time rsync watches Path 1, so Path 1 must be on this computer.
""" + RCLONE_VS_RSYNC,
    "view-syscheck": """
**System Check** lists every tool backupmanager can use, so you can see at a glance what's missing.

- **Status:** ✅ installed, ❌ missing, ⚠️ installed but a version backupmanager can't use.
- **Package on this distro** is what your package manager installs (it differs between Debian/Ubuntu,
  Fedora/RHEL and Arch); "see note" means it needs an extra repository or the AUR.
- **Used for / Needed by** say what each tool does and which pages need it. Nothing is required for pages you
  don't use.
- **Install All Missing…** / **Install Selected…** show the exact commands first and run them in the terminal.
- System warnings (no systemd user session, no desktop clipboard, …) are listed at the top.
- The ⚠️ button in the top bar opens this page.
""",
    "view-fstab": """
**fstab** lists what your computer mounts at boot (`/etc/fstab`) and lets you add network drives safely.

- **➕ Add Mount…** asks what to mount: an **SMB / Windows share**, an **NFS share**, or a **local drive /
  partition / ZFS volume**. Network shares walk you through the server, which share (listed for you when the
  server allows it), where it appears on this computer, who owns the files, and when to mount; the
  connection is **tested before anything is saved**.
- Local drives are listed with their size, filesystem, label and kernel name (sda, vdb, zd0…) so you can tell
  them apart, but fstab gets a **stable name**: `/dev/zvol/<pool>/<volume>` for ZFS volumes and
  `/dev/disk/by-id/…` for everything else. Names like `sda` / `vdb` can swap when a disk is added or removed,
  and the wrong disk would be mounted. (UUID=… is offered too.) New entries get `nofail`, so a missing USB
  drive can't stop the boot.
- SMB passwords go in a root-only file (`/etc/backupmanager/credentials/`), never in fstab, which every user
  can read.
- Network entries get `_netdev,nofail` and a 30 s timeout, so a NAS that's off can't stop your PC booting.
  "On first access" (automount, the default) mounts the share the moment something opens the folder.
- Every change is checked with `findmnt --verify` first, and the previous fstab is kept
  (`/etc/fstab.bak-backupmanager-…`, last 10) — **Backups / Restore…** puts one back.
- **Disable** comments an entry out without deleting it. Entries for `/`, `/boot`, `/home`, swap etc. ask for
  extra confirmation: a mistake there can stop the system from booting.
""",
    "view-disks": """
# Disks & Partitions

Every disk, partition, LVM volume, RAID and ZFS volume (zvol), with its **stable name** (`/dev/disk/by-id/…`,
`/dev/zvol/…`), kernel name, size, filesystem, label and where it's mounted.

Built in: **🧹 Format…**, **📂 Mount (fstab)…**, **🖥 Partition Editor** (`cfdisk`), **💿 Bootable USB**, new ZFS
pools and Btrfs filesystems — enough to prepare a new disk during a recovery, even offline. Partition tables,
adding / deleting partitions, guided partitioning, Wipe and NUKE are the **🧩 disk tools add-on**: their buttons
offer to turn it on.

- **🧩 New Partition Table…** — start a new disk or zvol: GPT (or MBR), optionally one partition filling it,
  formatted (ext4, xfs, btrfs, exFAT, FAT32, NTFS) and added to fstab.
- **➕ Add Partition…** — a new partition in free space (size like `20G`, or `100%`).
- **🧹 Format…**, **🗑 Delete Partition…**, **📂 Mount (fstab)…**.
- **An extended partition** (older MBR disks) holds no files, only the list of the partitions inside it (`sda5`, `sda6`…).
  It can only be deleted, and they all go with it: the window names each one.
- **🧨 Wipe…** — erase filesystem signatures (fast), zero the first 10 MiB, or zero the whole device with
  `dd`. `dd` doesn't create partitions — partitions are made with `parted`; `dd` only erases (or images).
- **🖥 Partition Editor** opens `cfdisk` (or `parted`) in the terminal for anything else.
- **Creating a ZFS volume** (ZFS page → Create Dataset / Zvol) offers to partition and format it right away
  (without the disk tools add-on: to format it whole).
  Btrfs has no block volumes — its subvolumes are folders, so there's nothing to partition; format a partition
  as btrfs here and manage subvolumes on the Btrfs page.

**Protection:** 🛡 marks devices holding the running system, /boot, the EFI partition, /home, your home folder
or swap — including the whole disk they're on. Changing those needs an override box *and* typing the device
name. Mounted devices can't be changed at all until they're unmounted.
""",
    "view-perms": """
# Ownership & Permissions

Pick a file or folder, see who owns it and its permissions (and any ACLs), then apply a preset:
private, readable by everyone, team folder (setgid group), website files, anonymous share, drop folder (sticky),
read-only archive, scripts, container data, SSH folder repair — or your own owner / group / modes.

- Recursive changes use `find -xdev`: drives mounted inside the folder and symlinks are left alone.
- You see the exact commands and how many files they touch (and how many belong to someone else) before
  anything changes; `sudo` is used only when needed.
- 🛡 `/`, system folders, your home folder (and folders containing it) and `~/.ssh`, `~/.config`… are
  protected: they need an override box and typing the folder name.
""",

    "view-notify": """
# Notifications & Backup Alerts

Where backupmanager sends news about your backups. Everything is set up here, once:

- **💬 Discord Webhooks** — add your Discord webhook (in Discord: the channel's ⚙ Edit Channel › Integrations ›
  Webhooks › New Webhook › Copy Webhook URL) under a short name like `backups`. The first one is the ⭐
  **universal** webhook: every job sends to it. A Discord webhook always posts to one channel, so add more
  webhooks only if some alerts should go to another channel.
- **📋 Who Alerts Where** — one list of every job (syncs, backups, Backrest plans, config backups, OS alerts):
  *Use the universal webhook* (the normal case), *Off* (no alerts for that job at all, whatever the global
  settings say), or *a webhook of its own* — and whether it also goes to email / ntfy / the others. Each
  job's own editor has the same two settings.
- The webhook addresses are kept in private files in `~/.config/backupmanager/discord-channels/`; the backup
  scripts read them when they run, so no address is written into a script. Changing the universal webhook or
  a webhook's address takes effect at once.
- **ntfy** (ntfy.sh or your own server — phone push), **Gotify**, and **email** (any SMTP server).
- Every backup failure (and, if you want, every success) goes to all of them — except for jobs where you
  unticked *other services*.
- **Overdue-backup alerts**: once a day, any scheduled job whose last *successful* backup is older than expected
  (daily jobs: more than ~2 days) is reported — this catches a timer that silently stopped.
- **Weekly summary**: every job's last success, repository check result and size.
- **🧪 Send Test** checks every webhook and service; **📰 Send Summary Now** sends the summary immediately.

Tokens and the SMTP password are kept readable only by you in `~/.config/backupmanager/notify-secrets.json`.
""",
    "view-wg": """
# WireGuard: VPN Tunnels

- **➕ New Tunnel…** — a **server** (other devices connect to this computer) or a **client** (this computer
  connects to a WireGuard server). Keys are generated for you; the private key is stored root-only in
  `/etc/wireguard/<name>.key` and never shown.
- **📥 Import Config…** — a `.conf` file from a VPN provider or another WireGuard server.
- **➕ Add Device…** (server tunnels) — creates the device's keys and config, shows it (and a QR code for
  phones if `qrencode` is installed) and saves it in `~/.config/backupmanager/wireguard/`.
- **📦 Deploy to Hosts…** — for a server tunnel: creates a peer for each ticked SSH host, copies its config to
  `/etc/wireguard/` there (installing wireguard-tools if you allow it) and starts it. Where the tunnel runs already, you
  choose: restart it now with the new key, or not now, and then nothing changes on either side.
- **🧭 Routing…** (client tunnels) — choose what uses the tunnel: **everything** (optionally keeping your local
  network direct), **only certain networks / hosts**, or **only the tunnel's own network**; and optionally
  **only certain Linux users** (policy routing by user — run a program as that user, e.g.
  `sudo -u torrent qbittorrent`, to send just that program through the tunnel), with a **kill switch** that
  blocks those users' traffic while the tunnel is down.
- Opening the firewall port and letting devices reach your network/internet through a server (IP forwarding +
  NAT) are **opt-in**, with a warning; nothing is changed otherwise.
""",
    "view-health": """
# SSH › Health Monitor

CPU, load, memory, disk usage, network throughput, GPU (NVIDIA via `nvidia-smi`, AMD via sysfs) and
temperature of the hosts you choose — refreshed automatically while this page is open.

- **Choose Hosts…** — monitoring is **opt-in** per host (and for this computer). Untick a host to stop.
- Hosts need a **key login** (set it up on SSH → 🔑 Hosts & Keys); password-only hosts can't be
  polled in the background. Nothing is installed on the hosts — a small read-only shell snippet runs over
  SSH (one connection is reused between refreshes).
- Select a row for every disk, network interface and GPU of that host.
""",
    "view-smbshares": """
**SMB shares** make a folder on this computer available to Windows, macOS and Linux machines (Samba).

- **Share a Folder…** asks for the folder, a share name, who may connect (named users with a Samba password,
  or anyone without a password) and optionally which network may connect.
- backupmanager keeps its shares in `/etc/samba/backupmanager-shares.conf`, included from `smb.conf`, so your
  own settings are left alone. Every change is checked with `testparm` before Samba reloads.
- Distro differences are handled for you: Arch has no `smb.conf` (a minimal one is created), the service is
  `smbd` on Debian/Ubuntu and `smb` elsewhere, and on Fedora/RHEL the folder is labelled `samba_share_t` so
  SELinux lets Samba read it.
- **Your firewall is never changed unless you opt in.** If firewalld or ufw is running, the wizard warns that it
  may block Samba and offers an optional (unticked) rule; the review step shows the exact command. Rules you
  add this way aren't removed when you stop sharing.
- **Anonymous read-only** (optional): named users log in to change files, and anyone else can read without a
  password. You get a security warning to confirm first; limit it to your own network. Windows 11 Pro blocks
  password-less connections by default, so it mainly helps Linux, macOS, phones and TVs. If the folder isn't
  readable by "others", an optional `chmod -R o+rX` is offered (unticked).
- Samba users need a **Samba password** (separate from the login password) — you're asked for it in the
  terminal the first time, or use **Samba Password…**.
- **How to Connect** shows the addresses to use from other computers.
""",
    "view-nfsexports": """
**NFS exports** share a folder with other Linux/Unix machines over NFS.

- **Share a Folder…** asks for the folder, which machines may connect (your local network is suggested),
  read-only or read-write, and how remote users map to local ones.
- "Map everyone to the folder's owner" is simplest on a home network; "trust remote root" (no_root_squash)
  lets root on the client act as root here — only for machines you fully trust.
- Exports live in `/etc/exports.d/backupmanager.exports` (your `/etc/exports` is left alone). Changes are
  applied with `exportfs -ra`; if that fails the previous file is put back.
- The NFS service is `nfs-kernel-server` on Debian/Ubuntu and `nfs-server` elsewhere.
- **Your firewall is never changed unless you opt in** (an unticked option with a warning, shown when firewalld
  or ufw is running).
- On the other machine, use **fstab → Add Mount → NFS** to mount it.
""",
    "view-toolupdates": """
**Tool Updates** compares each tool backupmanager uses (rclone, restic, Borg, Kopia, ZFS, btrfs-progs, …) with
what your distro offers and with the newest upstream release.

- **Installed** is what you have; **Distro has** is the newest version in your distro's repositories (that's
  the normal, supported choice); **Upstream** is the project's newest release.
- Debian/Ubuntu and RHEL keep versions fixed for a whole release and back-port security fixes, so being
  behind upstream there is normal (ℹ️). Fedora and Arch follow upstream closely.
- ⚠️ means a version is too old for backupmanager (or ZFS tools and kernel module differ); ⛔ means an
  available update would break your jobs (for example Borg 2), so it's held back.
- **Details & Warnings** shows what to watch out for before updating — like never running `zpool upgrade`
  on a pool GRUB boots from.
- **Update Selected / Update All** run your package manager in the terminal so you see everything it does.
  On Arch that's a full `pacman -Syu`, because Arch doesn't support updating single packages.
  Afterwards backupmanager offers to restart rclone mounts and real-time sync jobs.
- **Refresh Package Lists** runs `apt-get update` / `dnf makecache` so "Distro has" is current.
""",
    "view-home": """
# Welcome to Backup Manager

**Back up your files, get them back, and know they're safe.** It sets up trusted backup tools for you, checks they
work, and tells you when something goes wrong. Everything it makes keeps working without it.

## The three buttons below
1. **♻️ Get a File Back**: find a lost or older file in any backup, and put it back.
2. **🚀 Set Up a Backup**: what to back up, where to, and how often — it walks you through.
3. **🛟 Am I Protected?**: what's safe, and what isn't yet (the Recovery Scorecard).

Your backups and syncs are listed under them; something running shows on top.

## Everything else
- **≡ Menu** (or `m`), by topic: alerts, syncs, snapshots, disks, add-ons… **❓ Help** (`F1`) explains any page.
- **Ctrl+P**: type a few letters of anything (a page, a button, a job) and go straight there.
- **Enter on a row**: what you can do with that item. `h` comes back here, `Esc` closes a window, `q` quits.
- Emoji showing as boxes (over SSH, or the Linux console)? 🎨 Theme → plain symbols.

**It never removes or overwrites without asking** — and for anything that can't be undone, you type "I agree".
""",
    "view-remotes": """
# Rclone: Remotes & Discovery

Your rclone **remotes** (cloud accounts, SFTP servers, …) and what uses each of them.

- **⚙️ Remote Setup…** — add a remote step by step, change one, or open rclone's own setup. When it
  finishes you're offered a scan for existing backups on any new remote.
- **🗂️ Mount Selected Remote…** / **🔁 Sync Selected Remote…** — start a mount or a sync job for
  the highlighted remote; you type the path inside it.
- **📂 Browse Selected Remote…** — look inside the highlighted remote: its folders and files, with sizes. Read-only, nothing is changed.
- **SFTP remotes:** the setup form has a list of the SSH hosts you already set up (picking one fills in host, user, port and key_file), and key files have a 📂 Browse… button that opens your ~/.ssh folder.
- **🔎 Find Backups on Selected Remote…** — opens *Find Existing Backups* for this remote.
- **Remove Selected Remote** — deletes it from rclone's config, optionally with every mount, sync
  and backup job that uses it.
- **Scan Existing Mount & Sync Services** — imports rclone mounts and syncs you created by hand.
- The **Used In** column shows how many mounts/syncs/backups depend on each remote.
""",
    "view-mounts": """
# Rclone: Systemd Mounts

Makes a remote appear as a normal folder, kept running by a systemd **user** service
(`rclone-mount-<name>.service`) that starts at login and restarts if it crashes.

1. **+ Add Mount** — pick the remote, type the folder inside it (or Browse), choose the local
   mount point, and pick a **performance preset** for what's stored there (large media, music &
   photos, documents, many small files). Every value stays editable.
2. Save — the service is created, enabled and started. If it fails, its journal is shown.

Other buttons: **Edit & Optimize** (with an audit of recommended settings), **Start / Restart**,
**Stop**, **Remove**, **Scan & Fix Stale Mounts** (cleans up "transport endpoint is not connected"),
and **Inspect Crash Reasons**.

Each mount needs its own service name and its own empty mount point.
""",
    "view-syncs": """
# Rclone: Real-Time Sync & Jobs

**Sync jobs** keep two locations in step. Each side can be a local folder or any rclone remote.

- **Modes:** One-Way (Path 2 becomes a copy of Path 1), Two-Way (changes either side go to the
  other), Copy (adds/updates, never deletes).
- **When it runs:** manually (▶ Sync Selected Now), automatically when files change (watch Path 1,
  Path 2 or both, with your own delay), or on a schedule (a systemd timer, as you or as root: a run missed
  while the computer was off happens when it's back on; syncs saved before 2026.12.10.229 stay on cron until
  you move them — 🩺 Setup Doctor offers it).
- **Safety:** a job only runs when the `.sync` marker exists on **both** sides — the editor can
  create them, and *🧷 Create Missing .sync Markers* fixes gaps in folders that never had one.
  Each marker has an id that backupmanager records, so a marker that disappears (🚫 LOST — e.g. an
  unplugged drive or dropped rclone mount) or is swapped for another (⛔ REPLACED) blocks the job
  and is **not** recreated automatically. Reconnect the drive and *Re-check Markers*; if the folder
  really changed, *🛟 Lost .sync Markers…* (every job) or *🧷 .sync Markers of the Job…* (Enter on a
  job) shows what was recorded and what's there now and lets you re-establish it. Saving a job whose
  side has no marker asks right away. Syncs that would loop through a mount of the same remote are refused.
- **A sync that runs as root** uses root's own copy of your rclone settings, and only settings known to be safe for it.
  One it doesn't know (an option of a newer rclone, say) is shown exactly as it is, and you decide: *Allow This One Too*.
  Until you do, root's syncs go on with the copy they have. Settings that make rclone start a program are never root's.
- **Skip these** (in the job's editor): names, paths or patterns the job leaves alone — never copied, and
  never deleted on the other side either. For a new job it suggests what to leave out, each with its reason
  (drives mounted inside, folders another sync job handles, caches, the trash); delete any line you want
  synced. Network and cloud drives mounted inside a folder are always left out, at every run.
- **Two-way** keeps two places in step (for example a folder here and the same folder on your own server). It's
  not a replacement for a provider's own sync app: when every file on one side is deleted it holds the sync and asks
  you (apply it on the other side — moved aside there, not destroyed — or bring the files back).
- **One-way and Copy keep what they delete or replace** in Path 2 — moved into a dated folder inside it,
  `.backupmanager-kept/<date>` (every sync leaves that folder alone), and kept 14 days (the job's editor: 7, 14,
  30 days or off). A source emptied by mistake, or files encrypted by ransomware, can't take Path 2's copies with
  them: get a file back by copying it out of that folder.
- **📏 After you add a job** it measures (in the background) how much it copies, how much changes a day, and
  whether that fits where it goes — a warning if it won't fit or leaves less than 10% free.
- **Last Run** shows what each job did last; **Status** shows its service/cron state.
- **Rebuild Two-Way Baseline** is a repair tool — it restores files missing on either side, so
  recent deletions come back. Use it only when the log asks for `--resync`.
- **Copy Files…** does a one-off copy between any two places.

The table at the bottom shows rclone transfers running right now (speed, ETA), which you can stop.
""",
    "view-settings": """
# Rclone: Global Sync Settings

Defaults for every sync job (each job can override the timing ones in its editor):

- Discord and other alerts are set up on **🔔 Notifications** (💬 Discord Webhooks, 📋 Who Alerts Where).
- **Wait after the last local change** — how long a folder must be quiet before syncing.
- **Sync anyway after** — upper limit while files keep changing.
- **Remote check interval** — how often watched remote sides are checked.
- **Max concurrent rclone jobs** — shared by all jobs.
- **Folder for generated sync scripts** — where `rclone-sync-<job>.sh` files go.

**Save & Regenerate** rewrites every job's script and restarts real-time jobs.
""",
    "view-ssh": """
# SSH › Hosts & Keys

The SSH page has four tabs along its top: 🔑 Hosts & Keys · 🖥 Sessions & Remote Systems · 📁 Copy Files
(scp) · 📈 Health Monitor.

Sets up passwordless SSH logins (used by rclone SFTP remotes, Borg over `ssh://` and Restic `sftp:`).

1. **≡ Actions › ➕ Add Host…** — two ways:
   * **✏️ Type the address** (IP or name), the user and port, and the key file (📂 Browse). Then choose:
     set up the key login now (copies your key, asks the host's password once), *my key already works* (just
     tests it), or only add it to the list.
   * **🔍 Scan my network** — finds SSH servers on your network; tick one or several (you can also type
     extra hosts there).
2. When a key is set up, a key login is tested. You're then offered an rclone SFTP remote for the host.

The tabs along the top switch between the SSH pages; pressing the tab you're on refreshes it.

Also here: generate or copy keys, **Test Connection**, **Open SSH Session**, **Forget Host**, and
**🛡️ Harden SSH on Selected Host** — key-only login (optionally with password exceptions for given
addresses), root-login rules, allowed/blocked users and IP ranges. Changes are checked with
`sshd -t`, rolled back automatically if a fresh login fails, and can be undone with one click.

**Keys: one per computer, revoke what's no longer used.**
* **🩺 Check My Keys** — each key of this computer: weak types (DSA, short RSA), a key whose label says another
  computer made it (copied keys mean a lost computer costs every computer its key), a private key others can
  read, no passphrase. Then the best practices, in plain words. The **Check** column shows the short answer.
* **Enter on a host › 🗝 Keys allowed on this host** — every key the host accepts for that user, with its label
  and fingerprint, marked when it's this computer's or the one you log in with. Pick one to revoke it (a lost or
  retired computer, a replaced key): a dated copy of the host's file is kept first.
* **Enter on a key › 🚫 Revoke this key on every host** — retire one of this computer's keys everywhere it's set
  up. Replacing a key: set the new one up first, test it, then revoke the old one.
* **🗝 Keys Allowed Here** — the other way round: the keys other computers may log in to THIS one with (your
  `~/.ssh/authorized_keys`, and root's after your password once): label, fingerprint, old/weak types, and whether
  a key is limited to one command or can do anything. Pick one to revoke it (a dated copy is kept). A computer
  that backs up to this one with that key stops being able to — you're told first.

**A computer you can't log in to yet** (it only accepts keys, and you have its console — keyboard and screen, a VM
window, a remote-management console): **Enter on a key › 📤 Put this key on a computer you can't log in to yet**.
* **⌨ One line to type or paste** at its console, logged in as the user you'll connect as. It makes `~/.ssh` with
  the right permissions, keeps a dated copy of `authorized_keys`, adds your key once and fixes SELinux labels. It's
  copied to your clipboard too.
* **💾 A USB stick:** writes `authorize-<key>.sh`, your `.pub` and a README with every step (finding the stick
  with `lsblk`, mounting it on a server without a desktop, what to do on "Permission denied"). At the console:
  `sh /<stick>/authorize-<key>.sh` — read it first, it's short.
* Then here: **➕ Add Host** with its address and user, choose *my key already works*, and it's tested.
Only the PUBLIC key travels — safe to carry and show. Your private key never leaves this computer.
""",
    "view-scp": """
# SSH › Recent File Copies (scp)

Copy files and folders to or from any SSH host from the lists (hosts set up here, rclone SFTP remotes,
~/.ssh/config). Start a copy from a host's own menu (Enter on it, on 🔑 Hosts & Keys or 🖥 Sessions), from
≡ Actions there (scp: Upload / Download — asks which host), or with the buttons on this page.

- **⬆ Upload** — pick a local folder (📂) and optionally a file or folder inside it, then the destination
  folder on the host (📂 browses the host's folders over SSH, or type a path).
- **⬇ Download** — pick a file or folder on the host (📂), then the folder here to save it in.
- Folders are copied with everything inside (-r). Options: keep times and permissions (-p), compress (-C) and a
  speed limit in MB/s.
- If the copy would replace something that already exists, you're asked first (type "I agree").
- Like every SSH feature here, it needs a **key login** to the host.
- **Recent copies** lists the last 30; 🔁 Run Selected Again repeats one.
""",
    "view-ssh-connect": """
# SSH › Sessions & Remote Systems

Opens a normal interactive SSH session in this terminal.

- The list combines hosts set up in Backup Manager, rclone SFTP remotes and named hosts from
  `~/.ssh/config` (those connect with that file's settings).
- **Connect** (or Enter on a row). Type `exit` or press Ctrl+D to come back.
- **Run a command instead of a shell** — e.g. `htop` or `sudo apt update`.
- **Connect to Another Host…** — any `user@host[:port]`.
- **📋 Copy ssh Command** — the exact command line for use elsewhere.

## Managing another machine

**🛰️ Manage Remote System** runs backupmanager *on the selected host*, so everything in this app —
SMB/NFS shares, fstab, rclone remotes and mounts, sync jobs, restic/Borg/Kopia, Tool Updates — works on
that machine, with its own distro detected there.

- It checks the host's Python (3.10+ needed) and backupmanager version, then installs or updates this
  version at `~/.local/bin/backupmanager.py` there (the copy is checksum-verified; the previous one is kept
  as `backupmanager.py.bak`). A newer version already on the host is kept.
- One SSH connection is shared by the check, the copy and the session, so a password is asked for once.
- Quit the remote backupmanager (q) to come back here. sudo prompts there are for that machine.
- Each machine keeps its own jobs and settings; use Config Backup on each one.
- **📦 Deploy to Hosts…** installs or updates backupmanager on one or more hosts without opening it, can add a
  `backupmanager` command there, and can make it start when you log in over SSH: *ask each time* (no after
  30 s) or *every time* (press Enter within 3 s for a plain shell). That's a marked block at the end of
  `~/.bashrc` (and `~/.zshrc`), with a backup of the original, and it never runs for scp/rsync/sftp, commands
  run over ssh, or tmux/screen. Run Deploy again to change it.
- **🧹 Remove from Host…** takes the login block and command out again (and optionally the script; its jobs
  and settings on that machine stay).
- **🔍 Check Remote Versions** fills the *backupmanager* column for hosts you reach with an SSH key (it also
  shows whether a host asks or starts at login).
- On the remote, copy buttons can't reach this computer's clipboard — use *Show in Terminal* there.
""",
    "view-restic": """
# Restic: Backups & Schedules

Encrypted, deduplicated snapshots of one or more folders, on a systemd timer.

1. **+ Add Restic Backup Job** — folders to back up (one per line, or 📂 Browse & Add Folders — tick several at once), where to back
   up — press **📍 Choose…** and pick a repository you already use, a folder or USB drive (a
   `restic-<job>` folder is made inside it unless it's empty), a cloud remote or an SSH server; no
   typing needed — and, optionally, **Also back up to** more places (➕ Add Another Destination),
   then schedule, retention and excludes. For an **existing** repository tick *Existing repository* and give its password —
   it's checked before saving and never re-initialised.
2. **🗂️ Destinations…** — back the same folders up to more repositories too (each with its own
   password). One failing doesn't stop the others.

**Backup Now**, **View Snapshots**, **Restore…** (into a new, empty folder), **Prune Now** and
**Enable / Toggle Timer** act on the selected job. Each source folder needs a `.sync` marker:
**🧷 .sync Markers of the Job…** (or Enter on the job) shows them and makes / re-establishes a missing
one — after you've checked the folder holds the files you want backed up. Saving a job whose folder has
no marker asks the same right away.

## Import from Backrest (📥 Import from Backrest…)

Backrest stores its backups in ordinary restic repositories, so you can switch to plain restic **without
uploading anything again** and without losing history.

1. Point it at Backrest's `config.json`. If a Backrest container (Docker or
   Podman) uses that file, its folder mappings are read automatically; otherwise you fill in the
   `host:container` lines (pre-filled with every path your plans use). A Backrest that ran directly on this computer needs no mappings.
   Relative plan paths (`dockhand/`) are handled, and each plan's Discord webhook comes along (failures only).
2. Pick the plans. For each one you see its repository, folders, schedule and retention, and any problem
   (e.g. a password that isn't in the config).
3. backupmanager checks each repository **as root** and finds Backrest's latest snapshot of the plan — its
   host name, tags and paths.
4. It creates a root backup job per plan (`backupmanager-backrest-<plan>` service + timer) that runs restic
   with the **same repository, password, host name, tags and paths** as Backrest.

**Why the same paths matter:** Backrest ran inside a container, so its snapshots contain paths like
`/sonarr`. The job shows your real folders at exactly those paths (read-only bind mounts in a private
mount namespace that only the backup sees and that disappears when it ends; recursive, so datasets or disks mounted
inside a folder come along). restic then finds Backrest's
last snapshot as the parent and only reads and uploads what changed; retention keeps treating old and new
snapshots as one series. The empty mount-point folders (e.g. `/sonarr`) stay behind on your system.

- Secrets are stored root-only in `/etc/backupmanager/backrest/`; logs in `/var/log/backupmanager/`.
- Retention runs after each backup (`forget` for the plan's tag), and `prune` once a week (with the first run after 7 days).
- **📸 Back up from a snapshot (ZFS)** — ✏️ Edit the plan and tick it: each folder (and every dataset nested inside)
  is snapshotted at one moment (per pool) after the pre-backup steps, backed up at its usual paths, then removed;
  apps keep running, and what a step paused is started again right after the snapshot. If a snapshot can't be taken, the live files are backed up and the alert says why. More in
  docs/BACKUP_OPTIONS.md.
- **Turn the plans off in Backrest** (or stop its container) once you've migrated, or both will back up.
- **♻️ Restore…** restores a snapshot into a folder you choose (paths inside keep Backrest's names, e.g.
  `<folder>/sonarr/…`).

Migrated plans appear in the table after your own jobs, marked **⟵ Backrest**. Backup Now, View
Snapshots, Prune, Restore, Edit, Toggle Timer, Password & Keys and Remove all work on them (they run as root).
""",
    "view-borg": """
# Borg: Backups & Schedules

Encrypted, deduplicated, compressed archives (Borg 1.2–1.4), on a systemd timer.

- **+ Add Borg Job** — folders, repository (local path or `ssh://user@host/path`), schedule,
  daily/weekly/monthly retention, excludes. Existing repositories are checked and imported, never
  re-initialised.
- **🗂️ Destinations…** — more repositories for the same folders.
- **Backup Now**, **List Archives**, **Restore…**, **Prune Now**, **Toggle Timer**.

Borg can't write to rclone remotes directly — mount the remote first (Sync & Cloud → Rclone: Systemd Mounts)
and use the mount path, or use SSH.
""",
    "view-kopia": """
# Kopia: Backups & Schedules

Encrypted, deduplicated snapshots with per-folder policies, on a systemd timer.

- **+ Add Kopia Job** — folders, repository (local path or `rclone:remote:path`), schedule,
  retention, excludes. Existing repositories are checked and connected, never re-created.
- **🗂️ Destinations…** — more repositories for the same folders (each keeps its own connection).
- **Backup Now**, **List Snapshots**, **Restore…**, **Prune Now** (expire + maintenance),
  **Toggle Timer**.
""",
    "view-tar": """
# Tar: Archive Backups

Plain `.tar` archives (zstd/gzip/xz/bzip2, optionally gpg-encrypted) — readable anywhere without
special tools.

- **+ Add Tar Job** — folders, destination folder or rclone remote, compression, encryption,
  how many archives to keep, schedule.
- **🗂️ Destinations…** — write a fresh archive to more folders/remotes on each run.
- **Backup Now**, **List Archives**, **Restore…**, **Prune Now**, **Toggle Timer**.

Every run makes a complete new archive, so tar uses more space than Restic/Borg/Kopia.
""",
    "view-clonezilla": """
# Clonezilla: Disk Images

Finds Clonezilla disk images and launches Clonezilla to make or restore them.

- **+ Add Image Location** — a local folder or rclone remote that holds (or will hold) images.
- **Rescan Images** lists what's there.
- **💽 Launch Clonezilla on Selected Location** mounts the location at `/home/partimag` and starts Clonezilla.

Clonezilla can't image the disk you're running from — use Clonezilla Live for that. Restoring
overwrites the target disk completely.
""",
    "view-discover": """
# Find Existing Backups

Scans a remote or local folder for backups you already have — Restic, Borg and Kopia
repositories, Clonezilla images and tar archives — so you can use them here.

1. Pick the **source** (local disk or a remote) and a **folder** (type or 📂 Browse).
2. **Depth** = how many folder levels to search. Press **🔎 Scan** (it shows progress; Cancel any time).
3. Select a result and **Import Selected** — as a new job, or as an extra destination of an
   existing job.
""",
    "view-zfs": """
# ZFS: Pools, Datasets & Volumes

Shows your pools and datasets/zvols with their key properties. This is ZFS's home: making a pool, protecting it
(snapshots, replication, scrubs), repairing it and removing it all start here — **🗄 New Pool…** uses the same
guided steps as Disks & Partitions.

**Enter on a pool** — its own menu, the usual next step first (a sick pool: its repair): 🩺 Status ·
📸 **schedule snapshots of it** / see its snapshots · 🔁 **replicate it** to another machine · 🧽 **Scrub now** (reads every block and repairs it from the
redundant copy) · 🔁 **Replace a disk** (a failing or missing one first; the new disk is checked like when making a
pool and you type its name to confirm; ZFS then copies the data onto it) · 🧹 Clear error counts (after the cause is
fixed) · 🗓 the monthly scrub schedule · 🏷 **use stable disk names** (a pool made with /dev/sdb-style names is
re-imported from /dev/disk/by-id — the data isn't touched) · 🧹 **remove** it (detach: the data stays, 📥 Import
brings it back) · 💥 **destroy** it (erases everything on it; you type DESTROY and its name).

**Disk names**: pools are made with /dev/disk/by-id names (model + serial), which don't change when disks are added
or reordered. A disk without a serial number (most virtual disks) is named by its port / slot (/dev/disk/by-path) —
for a VM, give each virtual disk a serial number. One disk is enough for a pool (no redundancy); 2+ disks make a
mirror, 3+ / 4+ / 5+ RAID-Z1 / Z2 / Z3.

**Enter on a dataset** — 📸 schedule snapshots / see them · 🔁 replicate it · 🛟 **back up its files** (into a new or
existing restic / Borg / Kopia / tar job) · a volume that's a VM's disk points to Virtual Machines · ✏️ properties ·
📏 **space limits** (quota: the most it may use; reservation: space kept
free for it) · ✏️ rename (warns which jobs use its folder) · 🗑 **delete** (says what goes — data, datasets inside,
snapshots, jobs using it — and you type its name; a protected folder needs an override). A pool's own top dataset is
the pool itself: remove that from the pool's menu.

- **+ Create Dataset / Zvol** — with optional tuning presets.
- **Edit Properties / Mountpoint / Tune** — compression, recordsize, atime, mountpoint, …
- **SQL OLTP Tune Preset** — settings suited to databases.
- **🩺 Pool Status** — `zpool status` for the selected pool (which disk is missing or failing).
- **🧹 Remove Missing / Unwanted Pool…** — makes the system forget a pool whose disk is gone (e.g. a virtual
  disk removed from a VM), or detaches a healthy one (`zpool export`; the data stays on the disks). It can also
  disable fstab entries for the pool's volumes and remove its snapshot schedules. The pool running the system
  can't be removed; one holding /boot or a home folder needs an override.
- **📥 Import a Pool…** — brings back an exported pool, or one from another computer.

Changes run with `sudo`; you'll be asked for your password in the terminal.
""",
    "view-zfs-snap": """
# ZFS: Snapshots & Schedules

- **+ Take Snapshot**, **Rollback to Selected** (lists the newer snapshots it will destroy first),
  **Clone to Dataset**, **Send to File / Remote**, **- Delete Selected**.
- **+ Add Schedule** creates a root systemd timer (`backupmanager-snap-*`) that snapshots a dataset
  automatically; **Run Now** runs it immediately.
- **Rotation:** each schedule keeps the newest N automatic snapshots and can also delete ones older
  than N days. The newest one always survives; snapshots you take by hand are never touched.
  **✏️ Edit** changes the schedule or limits, **🧹 Prune Now** applies the limits without taking a
  new snapshot.
""",
    "view-btrfs": """
# Btrfs: Filesystems & Subvolumes

Lists Btrfs filesystems and subvolumes — Btrfs's home. **🌳 New Btrfs Filesystem…** makes one from a free disk.

**Enter on a filesystem** — 📸 snapshots & schedules · 🗓 its monthly scrub · ➕ a new subvolume · 💽 add a disk.
**Enter on a subvolume** — 📸 schedule snapshots of it · 🔁 replicate it · 🛟 back up its files · ✏️ properties.

- **+ Create Subvolume**, **Edit Properties / Mountpoint / Tune** (compression, nodatacow, …),
  **SQL OLTP Tune Preset**.
- Mount a subvolume somewhere, optionally adding it to `/etc/fstab` (a backup copy is kept).

Changes run with `sudo`; you'll be asked for your password in the terminal.
""",
    "view-btrfs-snap": """
# Btrfs: Snapshots & Schedules

- **+ Take Snapshot** (read-only by default — required for Send), **Restore as Writable Copy**,
  **Send to File / Remote**, **- Delete Selected**.
- **+ Add Schedule** creates a root systemd timer that snapshots a subvolume automatically;
  **Run Now** runs it immediately.
- **Rotation:** each schedule keeps the newest N automatic snapshots and can also delete ones older
  than N days. The newest one always survives; snapshots you take by hand are never touched.
  **✏️ Edit** changes the schedule or limits, **🧹 Prune Now** applies the limits without taking a
  new snapshot.
""",
    "view-logs": """
# Live Service & Sync Logs

Live output from the mount, sync and backup services (journald) plus the sync log files.

- Pick **All** or a single service in the dropdown.
- **Select & Copy Mode** switches to a selectable text view; **Copy Errors** / **Copy Last 50**
  copy straight to the clipboard.
- **Pause Stream** freezes the view; **Clear** empties it.
""",
    "view-cfgbak": """
# Config Backup & Restore

Saves everything Backup Manager set up — settings and jobs, repository passwords, `rclone.conf`,
generated services and scripts, SSH config and keys, snapshot timers — into one archive, and puts
it back after reinstalling your OS or moving to a new computer.

- **Back up:** choose a local folder/USB drive or a remote, tick what to include, and set a
  passphrase (strongly recommended — the archive holds passwords and private keys).
- **Restore:** pick the folder, **Refresh the Backups List**, select one, **Restore**. You'll see
  which files are new or would replace something (replaced files are kept as `.bak-<date>`);
  services and timers are turned back on and missing tools are offered for install.
- After a reinstall, copy the archive over (or reconnect its remote once with `rclone config`).
- **Password protection:** an encrypted archive asks for its passphrase when you restore it — even if
  the file was renamed and lost its `.gpg` ending.
- **Scheduled config backups:** **+ Add Schedule** backs up on a timer to any number of remotes and
  local folders (USB drive, second disk). A folder on a separate drive is skipped while that drive
  isn't mounted. The passphrase is stored readable only by you in
  `~/.config/backupmanager/cfgbak-passwords/`, because a timer can't ask for it. Failures go to the
  job's Discord webhook (or the universal one).
- **Rotation:** each schedule keeps the newest N archives per destination and/or deletes ones older
  than N days; only that schedule's own archives are touched, and the newest always survives.
  **🧹 Prune Old Backups…** does the same by hand for the folder above (backups of other computers
  in the folder are left alone), and shows the list before deleting anything.
- User timers run only while you're logged in, unless lingering is on
  (`sudo loginctl enable-linger $USER`).
""",
    "view-updates": """
# Check for Updates

Looks for a newer `backupmanager.py` on GitHub (sudoicezen/backupmanager).

- **Check Now**; when there's a newer version you'll see what's new, then **Download & Install**.
  The current file is kept as `backupmanager.py.bak-<version>` and the app restarts.
- **Skip This Version** hides that version's reminder.
- Automatic checks happen at start-up at most once a day; untick the box to turn them off.
- **📌 `backupmanager` Command…** puts the program in `~/.local/bin/backupmanager.py` (the same place 🛰️ Manage
  Remote System installs it on other computers) and makes a `backupmanager` command, so you can type
  `backupmanager` in any terminal. Started from another copy (say one in Downloads) that's newer, it brings the
  installed one up to date.
- **🚀 Open Automatically…** opens backupmanager when a terminal starts or you log in over SSH; with *ask first*
  it waits 30 s for an answer, then opens.
""",
}


for _vid in ("view-syncs", "view-remotes"):
    if _vid in VIEW_HELP:
        VIEW_HELP[_vid] += RCLONE_VS_RSYNC


def help_for(view_id: str) -> str:
    return VIEW_HELP.get(view_id, "# Help\n\nNo help has been written for this page yet.").strip()


class HelpModal(ModalScreen[None]):
    BINDINGS = [Binding("escape", "close", "Close"), Binding("f1", "close", "Close", show=False)]

    def __init__(self, view_id: str):
        super().__init__()
        self.view_id = view_id

    def compose(self) -> ComposeResult:
        with Container(id="modal-box-wide", classes="help-box"):
            yield Label(f"❓ Help — {nav_location(self.view_id)}", classes="modal-title")
            with Vertical(id="help-scroll"):
                yield Markdown(help_for(self.view_id))
            with Horizontal(classes="modal-buttons"):
                yield Button("Close", variant="primary", id="help-close")

    def action_close(self) -> None:
        self.dismiss(None)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.dismiss(None)


def _textual_version() -> str:
    try:
        from importlib.metadata import version
        return version("textual")
    except Exception:
        return "unknown"


# 🐧 Compatibility — the 10 distros you'll most often meet. Status: tested (CI + the project's test machine),
# supported (meets every requirement, package names kept up to date, not tested on every release), extra step
# (works after one thing you do once), no (missing what the app is built on). Keep README "Compatibility" in step:
# tests check it.
COMPAT_NEEDS = ("Python 3.10 or newer · systemd (timers, user services, systemd-run) · util-linux (setpriv, lsblk) · "
                "sudo. Two-way sync needs rclone 1.66+, repository repair restic 0.16+ (the app offers newer "
                "versions when the distro's are older). Kernel: no minimum of its own — any kernel these releases "
                "ship. ZFS needs an OpenZFS build that matches your kernel (rolling distros can run ahead of it).")
COMPAT_DISTROS: list[tuple[str, str, str, str]] = [
    # (distro, releases, status, notes) — "supported" ones are checked for every release; "should work" now and then
    ("Ubuntu", "22.04, 24.04 LTS", "supported (tested on 24.04)",
     "the packaged rclone is older than 1.66 (two-way sync) and 22.04's restic is 0.12: the app offers the official "
     "newer builds. A snap-installed rclone can't read its settings: use the .deb"),
    ("Linux Mint / Zorin OS / Pop!_OS", "built on Ubuntu 22.04 / 24.04", "supported (tested on Zorin 18.1)",
     "as their Ubuntu base"),
    ("Debian", "12 (bookworm), 13 (trixie)", "supported",
     "rclone is older than 1.66: the app offers a newer build. ZFS is in contrib (zfs-dkms + headers). Installed "
     "with a root password, Debian has no sudo: install it first (the app says how)"),
    ("Fedora", "the two current releases", "supported",
     "SELinux enforcing: handled (not yet checked on a real machine). ZFS: install kernel-devel first; new kernels can arrive before OpenZFS supports "
     "them — wait before rebooting a ZFS machine"),
    ("Arch Linux", "rolling", "supported",
     "installing a tool also updates the system (Arch has no partial upgrades). ZFS (zfs-dkms) and Kopia from the "
     "AUR; cron (cronie) isn't installed by default"),
    ("Manjaro / EndeavourOS", "rolling", "should work",
     "as Arch; Manjaro's ZFS comes as linuxXY-zfs for its own kernels"),
    ("openSUSE", "Tumbleweed, Leap 16", "should work",
     "SELinux enforcing: handled (not yet checked on a real machine); sudo may ask for root's password. Leap 16 has no official restic / borg "
     "package: use the official builds. Leap 15.6 is past its end of life: not supported"),
    ("Rocky / AlmaLinux / RHEL", "9, 10", "should work",
     "9 ships Python 3.9: install python3.12 (the app then starts with it on its own). EPEL + CRB are turned on for "
     "you. No Btrfs in RHEL / Rocky kernels (AlmaLinux 10.1+ has it); Syncthing isn't in EPEL 9"),
    ("Raspberry Pi OS (64-bit)", "Debian 12 / 13 based", "should work",
     "Borg/Kopia compression is slower on a Pi; ZFS needs 4 GB+ RAM"),
    ("Fedora Silverblue / Kinoite, openSUSE Aeon", "image-based", "partly",
     "jobs work; tools can't be installed from the app: rpm-ostree install / transactional-update pkg install"),
]
COMPAT_NOT = ("Not supported: distros without systemd (Alpine, Void, Artix, Devuan, Gentoo with OpenRC, antiX), "
              "NixOS and SteamOS, WSL without systemd (WSL 2 with systemd turned on works), macOS and the BSDs. "
              "The app says so when it starts on one.")


def compat_markdown(here: bool = True) -> str:
    """The compatibility list as Markdown; here: say which line is this computer."""
    lines = ["| Distro | Releases | Status | Notes |", "|---|---|---|---|"]
    lines += [f"| {d} | {r} | {s} | {n} |" for d, r, s, n in COMPAT_DISTROS]
    out = [COMPAT_NEEDS, "", *lines, "", COMPAT_NOT]
    if here:
        info = os_release()
        fam = distro_family(info)
        py_ok = sys.version_info >= (3, 10)
        sd = os.path.isdir("/run/systemd/system")
        out = [f"**This computer:** {distro_name()} ({DISTRO_FAMILY_LABELS.get(fam, fam)}) · Python "
               f"{'.'.join(map(str, sys.version_info[:2]))} {'✅' if py_ok else '❌'} · systemd "
               f"{'✅' if sd else '❌ — timers and services won’t work'}", "", *out]
    return "\n".join(out)


def about_markdown() -> str:
    py = ".".join(str(x) for x in sys.version_info[:3])
    lines = [
        "# Backup Manager",
        "",
        "A terminal app for rclone remotes, mounts and syncs, encrypted backups (Restic, Borg, Kopia, Tar, "
        "Clonezilla), ZFS/Btrfs snapshots and SSH access.",
        "",
        f"- **Version:** {APP_VERSION}",
        f"- **Project:** https://github.com/{UPDATE_REPO}",
        f"- **Session:** {session_summary(session_info())}",
        f"- **Running from:** `{running_script_path()}`",
        f"- **Python:** {py}  ·  **Textual:** {_textual_version()}",
        f"- **Settings & jobs:** `{CONFIG_DIR}`",
        f"- **Generated scripts:** `{SCRIPTS_DIR}`  ·  **Logs:** `{SCRIPTS_DIR / 'logs'}`",
        f"- **systemd user units:** `{SYSTEMD_USER_DIR}`",
        "",
        "## Compatibility",
        "",
        compat_markdown(),
        "",
        "## License",
        "",
        "MIT License — Copyright (c) 2026 sudoicezen.",
        "",
        "Permission is hereby granted, free of charge, to any person obtaining a copy of this software and "
        "associated documentation files (the \"Software\"), to deal in the Software without restriction, "
        "including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, "
        "and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, "
        "subject to the following conditions:",
        "",
        "The above copyright notice and this permission notice shall be included in all copies or substantial "
        "portions of the Software.",
        "",
        "THE SOFTWARE IS PROVIDED \"AS IS\", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT "
        "LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO "
        "EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER "
        "IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR "
        "THE USE OR OTHER DEALINGS IN THE SOFTWARE.",
        "",
        "## Built with",
        "",
        "[Textual](https://textual.textualize.io/) (MIT) for the interface. It drives tools you install "
        "separately, each under its own license: rclone (MIT), restic (BSD-2-Clause), Borg (BSD-3-Clause), "
        "Kopia (Apache-2.0), Clonezilla (GPL-2.0), OpenZFS (CDDL), btrfs-progs (GPL-2.0), OpenSSH (BSD), "
        "GnuPG (GPL-3.0), inotify-tools (GPL-2.0).",
    ]
    return "\n".join(lines)


class AboutModal(ModalScreen[str | None]):
    BINDINGS = [Binding("escape", "close", "Close")]

    def compose(self) -> ComposeResult:
        with Container(id="modal-box-wide", classes="help-box"):
            yield Label("ℹ️ About Backup Manager", classes="modal-title")
            with Vertical(id="help-scroll"):
                yield Markdown(about_markdown())
            with Horizontal(classes="modal-buttons"):
                yield Button("⬆ Check for Updates", variant="success", id="about-updates")
                yield Button("📋 Copy Version Info", id="about-copy")
                yield Button("Close", variant="primary", id="about-close")

    def action_close(self) -> None:
        self.dismiss(None)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        bid = event.button.id
        if bid == "about-updates":
            self.dismiss("updates")
        elif bid == "about-copy":
            info = (f"backupmanager {APP_VERSION} · Python {'.'.join(map(str, sys.version_info[:3]))} · "
                    f"Textual {_textual_version()} · {platform_summary()} · {session_summary(session_info())}")
            self.app.copy_to_clipboard(info)
            backend, verified = write_system_clipboard(info)
            self.app.notify(clipboard_result_message("the version info", backend, verified)[0], timeout=6)
        else:
            self.dismiss(None)


