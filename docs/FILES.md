# Where backupmanager puts things

Everything backupmanager makes is a plain file you can read: scripts, systemd units, a settings file. This page lists
every place it writes, so you know what's on your computer and what to look at (or remove) by hand.

**The short version:**

- **Your backups and syncs run from scripts in `~/scripts/`** and are started by systemd timers in
  `~/.config/systemd/user/`. They don't need backupmanager to run.
- **Its settings and passwords live in `~/.config/backupmanager/`** — private to you (folder mode `700`, secret files
  `600`).
- **Outside your home folder it writes only for things you set up that need root** (a job that backs up root-only
  files, a network share in `/etc/fstab`, a ZFS snapshot schedule…) — and only after you've seen the command and typed
  your sudo password in the terminal.
- **Backups only read your folders.** The app writes into them only when you restore (to a place you choose) and when
  a sync mirrors them (that's what a sync is for). Each folder you back up gets two small marker files (below).

`~` means your home folder (for example `/home/alex`). `<job>` is a job's name, `<id>` a sync's id.

---

## In your home folder

### `~/scripts/` — the jobs themselves

| What | Files |
|---|---|
| Backup scripts | `restic-backup-<job>.sh`, `borg-backup-<job>.sh`, `kopia-backup-<job>.sh`, `tar-backup-<job>.sh` |
| Sync scripts | `rclone-sync-<id>.sh` (rclone and rsync syncs) |
| Before-a-backup steps you add (a database dump…) | `~/.config/backupmanager/hooks/` (see below) |
| Logs, one file per run | `~/scripts/logs/restic-backup/`, `borg-backup/`, `kopia-backup/`, `tar-backup/`, `rclone-sync/`, `rclone-copy/` |
| What a run couldn't read, and why (📄 Skipped Files) | `~/scripts/logs/skipped/` — the newest 5 per job, none older than 30 days |
| Restore-drill and check logs | next to the job's logs, named `drill-<job>-<date>.log` / `check-…` |

### `~/.config/systemd/user/` — what starts them

One `.service` (what runs) and one `.timer` (when) per scheduled job:

- `restic-backup-<job>`, `borg-backup-<job>`, `kopia-backup-<job>`, `tar-backup-<job>`
- `rclone-sync-<id>` (syncs), `rclone-mount-<name>.service` (a cloud drive mounted as a folder)
- `backupmanager-*` for the app's own helpers, each only when you turn its feature on: `-health` (daily alerts, the
  weekly summary, sizes and storage limits), `-heartbeat` (a check-in that says the computer is alive), `-cfgbak-<name>`
  (config backups), `-drill-<job>` (scheduled restore drills), `-deleted-cleanup` and `-file-history-cleanup`,
  `-os-alerts` (failed logins, a full disk), and the add-ons' `-watch` / `-status` (uptime monitor).

`systemctl --user list-timers` shows them all with their next run.

### `~/.config/backupmanager/` — settings and secrets

| File or folder | What's in it |
|---|---|
| `state.json` | All your settings: jobs, destinations, schedules, plugins. Saved safely (written to a temporary file first). |
| `measured.json` | Sizes the daily check measured (only it writes this file). |
| `restic-secrets/`, `secrets/`, `cfgbak-passwords/` | Repository and server passwords, one file each, mode `600`. **Keep a copy of these somewhere else** — a backup can't be opened without its password. |
| `notify-secrets.json`, `discord-channels/` | Alert logins (mail password, ntfy / Discord addresses). |
| `bin/` | `backupmanager.py` — the copy your timers run (so moving or updating the one you downloaded never breaks a timer), `bm-alert.py` (sends alerts), `bm-checkin.sh`. |
| `hooks/` | The steps before a backup (database dumps, pausing containers or VMs). |
| `modules/`, `official-plugins/` | Add-ons you turned on, each checked against its fingerprint before it's loaded. |
| `plugins/` | Your own plugins (only loaded after you approve each file). |
| `activity.log`, `activity-snapshots/` | What was changed with the app and when, and the settings as they were before each change. |
| `deleted/` | Jobs and stacks you removed, kept for a while so you can bring them back. |
| `file-history/` | Earlier versions of files the app changed for you (unit files, configs), so "put the original back" works. |
| `generated.json` | A fingerprint of every script and unit the app wrote — how it tells its own files from yours. |
| `venv/` | The Python libraries the app's window needs (Textual), installed for you on first start. |
| `debug.log` | Only while debug logging is on (🐞 Debug). |
| Smaller ones | `sync-markers/`, `bisync-initialized/`, `outbox-seen.json`, `tasks/`, `compose-history/`, `luks-headers/`, `firewall-backups/` and `wireguard/` (add-ons), `status-web.key` (uptime add-on) |

### Other places in your home folder

| Place | When |
|---|---|
| `.sync` and `.backupmanager-crumb.json` in each folder you back up or sync, and at each destination | Always. The marker says "this is the right folder" — if a drive isn't plugged in, a job refuses to run instead of backing up an empty mount point. Never backed up themselves. |
| `~/.config/rclone/rclone.conf` | When you add a cloud account or remote (rclone's own settings file). |
| `~/.ssh/` | When you set up a key login to another computer: one key per computer (`id_ed25519…`) and `known_hosts`. |
| `~/.cache/backupmanager/` | Sync locks and status (safe to delete when nothing runs). |
| `~/backupmanager-config-backups/` | The default place for the app's own config backups (you can choose another). |
| `~/.local/bin/backupmanager` | Only if you install the launcher (so `backupmanager` works in any terminal). |
| `~/.bashrc` / `~/.zshrc` | Only if you turn on "open at login": one marked block; the old file is kept as `*.bak-backupmanager`. |
| `~/.local/share/backupmanager/backupmanager.prom` | Only if you turn on Prometheus metrics. |
| `~/backupmanager-rehearsal/` | Only if you use the recovery rehearsal add-on. |

---

## Outside your home folder (root — only for what needs it)

Nothing here is written without sudo, and the app shows each command before it runs. Root's jobs are **sealed**:
at run time they never read or run anything from your home folder; what they need is copied into root-owned places
when you save the job.

| Place | What, and when |
|---|---|
| `/etc/systemd/system/` | Root's jobs: `backupmanager-backrest-<plan>` (imported Backrest plans), `-check-` and `-drill-` (their checks and drills), `-snap-` (ZFS / Btrfs snapshot schedules), `-replicate-` (ZFS replication), `-disk-health` (SMART checks), `-outbox-<you>` (delivers root's alerts to you), `rclone-sync-<id>` (a sync you chose to run as root). |
| `/usr/local/lib/backupmanager/` | The scripts those units run — owned by root, so nothing running as you can change what root runs. |
| `/etc/backupmanager/` | `backrest/` (imported plans' passwords and logins, root only), `credentials/` (logins for network shares you mount). |
| `/var/lib/backupmanager/` | `outbox/<your uid>/` (alerts from root's jobs, waiting to be sent by you), `root-sync/` (root syncs' copy of your rclone settings), `replication/`. |
| `/var/log/backupmanager/` | Logs of root's jobs (`sync/` for root syncs). |
| `/var/cache/backupmanager/restic` | restic's cache for root's jobs. |
| `/etc/fstab` | Network shares you mount (Samba / NFS): one line each, marked `backupmanager`. |
| root's crontab | Only syncs set up on root's cron by older versions (the Doctor offers to move them to timers). |
| Add-ons only | `/etc/wireguard/` (WireGuard), `/etc/samba/backupmanager-shares.conf` + one include line in `smb.conf` and `/etc/exports.d/backupmanager.exports` (sharing folders), firewall rules (the firewall add-on — never without a warning and a way out). |

---

## What it never does

- It never keeps a password on a command line or in a log (`ps` and sudo's log would show it).
- It never changes a script or unit you wrote yourself — files it didn't write (by its fingerprint in `generated.json`)
  are left alone, even when their names look like its own.
- It never deletes a backup to tidy up: removing a job leaves its backups where they are.

## Removing it

**⬆ Check for Updates (and Uninstall) › 🧹 Uninstall** lists everything above that it set up, then removes the
scripts, units and settings — never your backups, and never a file it didn't write. Root's parts are removed with the
commands it shows. Keep your repository passwords (`restic-secrets/`, `secrets/`) somewhere else first if you want to
open those backups later.
