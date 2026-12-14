# Coming from Backrest

Backrest is a web interface that runs restic for you. backupmanager can take its plans over so they run as plain
restic jobs on this computer, without Backrest, **continuing the same backups**: same repositories, same history,
nothing uploaded again. This page says what carries over, what doesn't, and when it's better to set your backups up
fresh instead.

The importer is an add-on (🧩 Plugins › "Backrest importer"). Plans you've imported keep running without it.

## What importing does

It reads Backrest's `config.json` (from its container, or a file you point to) and turns each plan you pick into a
**root job** on this computer: a script, a systemd service and a timer, all in root-owned places. Each plan keeps:

- **its repository and password**, so restic opens the same repository Backrest used;
- **its host name and tags** (`plan:…`, `created-by:…`), so its snapshots carry on as one history and its retention
  thins exactly the snapshots Backrest's did, never another computer's;
- **its folders as Backrest saw them.** Backrest runs in a container, so it saw your folders at container paths
  (`/immich` rather than `/home/you/data/immich`). The plan shows your real folders at those same paths, only for the
  length of the backup, so restic sees the same files in the same places and reads only what changed.

Nothing is uploaded again. restic stores data once, by content.

## What works

| | |
|---|---|
| Schedule | Backrest's cron schedule becomes a systemd timer (catches up after the computer was off) |
| Retention | every `keep-…` rule, hourly included; a "keep the last N" is adjusted if the schedule runs more often here |
| Destinations | every repository kind restic knows (local, SFTP, rest-server, S3, B2, rclone remotes…) |
| Several plans, one set of folders | 🔀 merge them into one plan with several destinations (each keeps its own repository, password and retention); ✂️ split one off again |
| Excludes | Backrest's excludes and case-insensitive excludes |
| Discord alerts | the plan's first Discord hook; alerts from root reach you through the 📮 outbox |
| 🔁 Real paths | switch a plan to back up the real folders instead of container paths (nothing uploaded again) |
| ➕ Added folders | add folders to a plan (from 2026.12.10.236); each run reads only what's new |
| 📸 From a snapshot | back up from a ZFS snapshot: every file from one moment |
| Upkeep | weekly prune, repository checks, restore drills, stale locks from a stopped run removed on their own |
| Safety | the stuck-job watchdog; the 📄 skipped-files report and ⚠️ alert when a run couldn't read something |
| Restores | ♻️ Restore, the snapshot browser, and plain `restic` (the script prints how) |

## What doesn't carry over

The import screen lists these per plan, before anything is changed:

- **Hooks other than Discord** (commands, Slack, Gotify…) and a repository's own hooks. Set alerts up again under 🔔
  Alerts; a command that ran before a backup becomes a 🗄️ Pre-backup Step.
- **A password that came from `RESTIC_PASSWORD_COMMAND`**, or from a file outside the folders mapped into the
  container: you type it in once.
- **Settings Backrest filled in from its own environment** (`${…}`): check them.
- **`skipIfUnchanged` and `commandPrefix`.** backupmanager already runs restic gently (low priority).
- **A plan with no folders** (for instance one that backs up Docker volumes only): refused, as there's nothing to
  back up.
- **Backrest's web interface itself.** You use backupmanager's pages, or restic directly.

## Things to know

- **Turn the plan off in Backrest** once it's imported, or stop Backrest. Otherwise both run it, and Backrest's
  retention would also thin the new snapshots, since they share the plan's tags. The Doctor reminds you while
  Backrest still runs.
- **Imported plans run as root.** They can read every file, Docker's folders included. They never run or read
  anything in your home folder except through a pinned, read-only view of the folders you chose.
- **🔄 Convert to a Normal Job** (Backrest page, from 2026.12.10.237) turns a plan into a normal backup job that runs
  as you, with the same repositories, password, host name, tags and retention, so its history goes on and nothing is
  uploaded again. It checks first:
  - it refuses, with the reason and what to do instead, when the plan backs up from a ZFS snapshot (📸, which needs
    root), uses Backrest's own restic options or case-insensitive excludes, has destinations that back up different
    folders, or uses an rclone remote only Backrest's config has;
  - it opens every destination **as you** with the plan's own password and settings, so a key or login only root has
    is caught before anything changes;
  - it lists what you can't read (🔍), and leaves it out only if you say so;
  - it tags the old snapshots with the app's tag, so the job's retention keeps thinning them as one history.

  The plan is switched off, not removed: turning its timer back on (and the job's off) undoes it.

## Keep the imported plan, or start over?

You can also leave Backrest's plans behind and set your backups up fresh in backupmanager. Two ways to start over:
a new job pointed at the **same repository** (same password), or a **new repository**.

| | Keep the imported plan | New job, same repository | New job, new repository |
|---|---|---|---|
| Uploads | nothing again | nothing again (restic finds the data it has) | **everything again** |
| First run | reads only what changed | **reads every file once** (new folder paths: no earlier snapshot to compare with) | reads and uploads everything |
| History | one timeline, old and new | old snapshots stay and still restore, but sit apart from the new ones (🔄 Convert joins them into one) | starts empty; the old repository stays until you remove it |
| Old snapshots thinned | yes, by the same rules | **no**: they carry Backrest's host name and tags, so the new job's retention never touches them; remove them once by hand when you no longer need them | not applicable |
| Runs as | root, sealed (reads every file) | you (files only root can read are left out and listed; 🔍 checks first) | you |
| 📸 From a ZFS snapshot | yes | not yet for jobs that run as you | not yet |
| Paths in restores | container paths for the old folders (`/immich`), real paths for added ones | real paths | real paths |
| Extra storage | none | none | a second full copy until the old one goes |

**Keep the imported plan** (the usual choice) when your backups are large, upload slowly, or you want one unbroken
history. Add folders to it as you go.

**Start over** when Backrest's setup was messy (plans overlapping each other, container paths you'd rather not see
in restores), when you want the job to run as you and its folders are all readable to you (🔍 checks that), or
when you're moving to a new repository anyway. With the same repository the first run is slower but nothing is
uploaded again. Remember to remove the old Backrest snapshots once you're sure.

For the reasons behind these choices, see [DECISIONS.md](DECISIONS.md): "Backrest import: Backrest's data comes in,
your choices stay", "Imported Backrest plans: check first, then the least power that works" and "Source folders
keep their real paths in backups".
