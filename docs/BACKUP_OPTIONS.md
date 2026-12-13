# Backup options in depth

The [README](../README.md) covers what backupmanager does. This page goes one level deeper. It covers the options
that decide how *good* a backup is: whether files are caught mid-change, what happens when files vanish
suddenly, how one folder reaches several places, and how two-way syncs avoid losing an edit.

Each section says what the option does, when you'd want it, and what it costs.

---

## Backing up from a snapshot (ZFS)

> **Since 2026.12.10.213** for Backrest plans whose folders are on ZFS (✏️ Edit › 📸 Back up from a snapshot), and
> since 2026.12.10.217 for root one-way and copy syncs (the sync's editor › 📸). Btrfs comes later.

**The problem.** A backup reads your files one by one while they keep changing. A big backup can take minutes
or hours. Anything that changes during that time goes into the backup as a mix of before and after: a photo
folder you reorganise halfway through, an app's database being written, a mail folder in use.

**What it does.** On a ZFS disk, the backup first takes a *snapshot*: an instant, read-only copy of every
file as it is at that moment. A snapshot uses no extra space at the start. The backup reads from the snapshot, and
afterwards the snapshot is deleted. Your apps keep running the whole time, and every file in the backup is from
the same moment, say 02:00:00.

**How it keeps your backups looking the same.** The snapshot is shown to the backup at your folders' usual paths,
in a private view only the backup can see. So restic records `/tank/photos` as always, not a snapshot path. That matters for more than looks:
- **Retention:** restic keeps snapshots per host and path, so a changed path would start a new, separate series.
- **Speed:** restic finds the previous backup by path, so a changed path would mean re-reading every file.
- **Restoring:** restores should show the paths you know.

**Folders inside folders.** ZFS datasets are separate filesystems, even when they sit inside your backup folder. A
snapshot of the outer one shows the inner ones as *empty folders*. So every dataset inside the folder is
snapshotted at the same instant (one atomic `zfs snapshot` per pool; folders on two pools are taken one right after
the other), each shown at its own path. Only each folder itself is shown from the snapshot, so a repository or
cache next to it on the same dataset stays writable. Another kind of disk
mounted inside the folder can't be frozen with it: then the backup isn't taken from a snapshot, and the alert
says why. It never quietly backs up empty folders.

**When it can't.** If a snapshot can't be taken at a run (a folder moved off ZFS, another disk mounted inside), the
plan backs up the live files as before, and the alert says why: an ordinary backup beats no backup. If a snapshot
is taken but can't be shown, nothing is backed up from it, never the live files under a "from a snapshot" label.

**When to use it.**
- Folders on ZFS that change while backups run: app data, Docker stacks, photo libraries you work on.
- Docker stacks especially: the stacks keep running and the backup still gets one consistent moment. If a
  pre-backup step pauses a container for a clean copy, it's started again right after the snapshot: seconds of
  downtime instead of the whole backup.

**What it doesn't replace.** A snapshot gives *crash-consistent* data: the state an app would find after a sudden
power cut. Databases such as Postgres, MariaDB and SQLite are built to recover from that, so the raw database folder
in the snapshot is a good second copy. Keep the dump (see the next section) anyway:
- a dump loads into a **newer** database version; a raw data folder only opens with the same major version (apps
  like Immich move to newer Postgres over time);
- a dump reads every row of every table, so damaged table data shows up as a failed dump instead of being backed up
  silently (damaged indexes aren't caught this way; the dump rebuilds them anyway);
- it's the restore path apps document, and it changes far less from night to night.

With a snapshot you no longer need to *stop* an app for a consistent copy; the dump runs while it's up.

**Two pools.** ZFS freezes datasets at one moment only within a pool. If a plan's folders are on two pools (say a
database on a fast pool, its files on a big one), they're frozen one right after the other. For an app that writes
to both, add a pre-backup step that pauses its containers: it's frozen while the snapshots are taken and runs
again right after them, usually a second or two. The app tells you when a plan needs this. (If at some run a
snapshot can't be taken, the live files are backed up and the app stays paused until that backup ends, as it would
without 📸: that keeps the copy consistent.)

**Limits.**
- ZFS only for now. A plain ext4 disk can't take snapshots; Btrfs support comes later.
- Only for jobs that run as root (today: Backrest plans), because making and mounting snapshots needs root. Your own
  restic, Borg, Kopia and tar jobs run as you.
- Off by default. The Doctor suggests it (💡) for plans with folders on ZFS. A plan's folders that aren't on ZFS are
  read live, as before; the log says which.
- The snapshots are named `bm-view-…` and removed after the backup. A run that's killed halfway leaves its
  snapshot, and the plan's next run removes it first.

---

## Database dumps before a backup

**The problem.** Copying a running database's files can catch them half-written. The copy may not open, or may be
missing recent rows.

**What it does.** A job's **🗄 Pre-backup Steps** run a dump first, such as `pg_dump` for Postgres or a
`mysqldump` for MariaDB, often inside the app's own container. The job then backs up the dump file along with
everything else. **🔍 Detect Databases** finds the databases in your containers and writes the step for you.

**When to use it.** For any database you'd be upset to lose: Immich, Nextcloud, Paperless, Home Assistant, and
anything else with a Postgres or MariaDB container.

---

## When many files disappear at once: the deletion hold

**The problem.** A backup faithfully records what's there. If ransomware, a bad script or a mistaken `rm -rf`
empties a folder, tonight's backup records an empty folder. Your retention rules may then thin out the older,
good backups over the following weeks.

**What it does.** Before a restic backup, the job compares what's there with the last backup. If a large share of
the files is gone, the previous backup is marked to be kept (tagged `bm-held`). Retention never thins it, in every
destination the job writes to. You get an alert. Once you've checked the change was intended, release the hold
from the app and normal retention applies again.

**Two-way syncs and mirrors** have their own versions of this; see [Syncs](#syncs-one-way-and-two-way) below.

---

## One folder, several destinations

A good backup lives in more than one place: for example, a USB drive *and* the cloud. A job can write to several
destinations at once. There are two ways it can do that.

| | **Back up to each** | **Back up once, then copy** |
|---|---|---|
| How | The job reads your files and backs them up to every destination separately | The job backs up to the first destination, then copies the new snapshots from there to the others (`restic copy`) |
| Reads your disk | Once per destination | Once |
| If the first destination is damaged | The others are independent | The copies only hold what reached the first one |
| Needs | Nothing special | Logins for both destinations that don't clash; offered only where it can work |

The app never "merges" two jobs that write to the *same* repository in different ways. That would thin its history
twice. At run time it also checks the repository's own ID, so a repository reached by two different addresses is
still recognised as one.

---

## Making backups hard to delete

**The problem.** If the computer being backed up is taken over, whoever holds it can usually delete its backups
too.

**What helps.**
- **Append-only access over SSH.** On the backup server, a line in `~/.ssh/authorized_keys` can force a key to run
  only the backup server in *append-only* mode (for restic's rest-server or `borg serve --append-only`). That
  key can then add backups, but not delete or rewrite them. **🧰 Tools** writes the line for you.
- **Limited SSH keys.** Options in front of a key (`restrict`, `from="…"`, `command="…"`) limit what it can do. See
  [SSH keys](#ssh-keys-one-per-computer) below.
- **The ransomware check** on the scorecard asks, for each backup, whether this computer could delete it.

---

## Root jobs are sealed

Jobs that run as root (Backrest plans, root-scheduled syncs, snapshot schedules, replication, disk health) never
read or write anything in your home folder at run time. Everything they need is copied into root-owned places when
you save the job.

Their alerts go through the **📮 outbox**: root writes a note into a root-owned folder, and a small service running
as *you* sends it on. Root never touches your settings or your alert details.

Why: a root job that reads files you control could be tricked, through a swapped folder or a link, into reading or
overwriting system files.

---

## Syncs: one-way and two-way

A sync is **not** a backup. It keeps two places the same, so a mistake on one side is copied to the other. Keep a
real backup as well. These options make syncs safer.

**One-way (mirror).**
- **Deletion limit:** a mirror stops when a run would delete more than the limit you set, instead of emptying the
  copy.
- **Emptied source:** a source that has suddenly become empty (an unmounted drive, a wiped folder) is never
  mirrored onto the copy.

**Two-way.**
- **The first sync never guesses.** When both sides already hold files that differ, the first sync (or a rebuild
  after lost state) is held. Nothing changes until you've looked; approving keeps the newer copy of each file and
  puts the other aside. Contents are compared by checksum, or by size and time where the two sides share no
  checksum.
- **Kept copies.** What a two-way sync overwrites or deletes is kept in `.backupmanager-kept` for 30 days.
- **Conflict copies.** A file changed on both sides keeps both versions, and the second keeps its type:
  `report.conflict1.docx`. You're told when it happens.
- **Taking turns.** Several computers syncing with one shared folder take turns, using a lock in that folder, so
  two runs at the same moment can't lose an edit. Another computer's turn is reported as "another computer was
  syncing", not as an error.
- **Big changes are held.** If many files vanish from one side, or every file changed (a big folder rewritten can
  mean ransomware), the sync stops until you approve it once. Folders of five files or fewer, such as a password
  database alone in its folder, go ahead, with what's overwritten kept aside and an alert sent.
- **Private files stay private** between folders this computer reaches: what's readable only by you on one side is
  made private on the other. Over SFTP, WebDAV or a cloud, and on drives without Linux permissions (exFAT, NTFS),
  permissions can't travel, so saving such a sync warns you when it carries private files.
- **Data a two-way sync can damage** is pointed out when you save: a database in use (synced as two separate files),
  a Git repository (use git push and pull instead) and virtual machine disks.
- **Left out on purpose:** editors' lock and swap files and half-finished downloads (`~$report.docx`,
  `.report.swp`, `*.partial`, `*.crdownload`…).

---

## Docker stacks: one folder for all of them

Keep every compose stack in one folder, one subfolder each:

```
/srv/stacks/jellyfin/compose.yaml   (+ .env, ./data)
/srv/stacks/immich/compose.yaml
```

Then **one backup of `/srv/stacks` holds every stack's compose file, settings and data**, and a rebuilt computer
gets everything back from one restore (`docker compose up -d` in each subfolder).

The Docker and Podman pages ask for that folder once. They mark stacks living elsewhere, and can move one in for
you. Compose itself is asked first where every path would point from the new place. A move that would leave a
path pointing somewhere else is refused before anything stops.

Keep each stack's data next to its compose file (`./data`), not scattered around the disk, so the one folder
really holds everything.

---

## SSH keys: one per computer

- **One key per computer, made on that computer, never copied.** Then a lost or retired computer is one key to
  revoke. **🔑 Hosts & Keys** › a host › **🗝 Keys allowed on this host** lists the keys a server accepts and
  revokes one. A dated copy of the server's key file is kept first.
- **Ed25519 keys**, labelled with who, which computer and when (`alex@laptop 2026-12-12`), so a server's list
  shows which computer each key belongs to.
- **A passphrase**, except for keys that scheduled backups use on their own. Limit those on the server instead:
  `restrict`, `from=`, `command=`.
- **🩺 Check My Keys** flags weak, copied or exposed keys and explains each point.

---

## Proving it works

- **Restore drills** restore a few random files from the newest backup on a schedule and compare them with the
  originals. A backup that can't be restored is found before you need it.
- **The recovery scorecard** answers "am I protected?" and lists what isn't yet: folders no job covers, backups
  that are old or unchecked, and drills that are overdue.
- **The restore kit and config backup** let a rebuilt computer get its jobs and data back, with or without
  backupmanager.

See also: [how backupmanager is tested](../TESTING.md) and [the Linux tools behind the scripts](LINUX_TOOLS.md).
