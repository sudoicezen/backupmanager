# How backupmanager is tested

Last updated for version 2026.12.21.1.

A backup tool is only worth something if restores work, so most of the testing runs the real tools on real data.
This page says what's tested, how often, what a dedicated test campaign found, and which release fixed each
problem. The numbers are measured (test files, GitHub's own run times), not estimated.

## On every change

Every push runs the full test suite on GitHub (workflow `tests`), and every release is tagged and tested again.
A release goes out only when its tests pass locally first; each change since 2026.12.10.193 was also reviewed
by an independent reviewer **before** it was pushed (those reviews found real bugs in most of them, all fixed
before release).

| Job | What it does | Time per run (measured) |
| --- | --- | --- |
| **screens** | Builds `backupmanager.py` from `src/` and checks they match; opens every page, presses every button, opens every row menu and dialog, headless; runs every unit test | about 5 min |
| **real-tools** | Runs each engine's generated job script for real (restic, borg, kopia, tar, rclone, rsync: back up, restore, compare the files); root checks on throw-away ZFS pools and Btrfs filesystems made from files; Immich's database dump and restore with Immich's own Postgres image | about 3½ min |
| **python-versions** | The whole suite on Python 3.10 (oldest supported) and the newest Python | about 3–4 min each |
| **newest-textual** | The suite against the newest Textual release (users get the newest; tests pin one) | weekly |
| **Every Monday** | All of the above again, plus a look for newer rclone, restic, Borg, Kopia and Textual; anything red opens one issue that tells the maintainer | weekly |

Together that's about **15 minutes of test jobs per push**. GitHub's records for the last 58 test runs (releases
.180 to .204) add up to about 5½ hours of wall-clock test time.

### What the suite contains

| Part | Count | Examples |
| --- | --- | --- |
| Screen and logic tests (`tests/test_screens.py`) | 321 test functions (several run once per page: 370+ cases) | every page and button; forms refuse bad input; alerts, repeat rules, outbox; the security guards below |
| Real runs (`tests/test_real_runs.py`) | 176 | a restic backup restored and compared byte for byte; a sync with names like `[draft].txt`; a ZFS resume token from the other side refused; Immich-style Postgres restores; a tar archive with `Müller.jpg` found and restored |
| The other test files (80 of them) | 1279 | each area on its own: syncs, restores, add-ons, power cuts, odd folder names |
| Root checks (`tools/root-checks.sh`) | 101 checks | replication on real ZFS (incremental, resume, bookmarks, protected history); Btrfs snapshots; root jobs never reading your home folder |
| Immich check (`tools/immich-check.sh`) | 10 checks | the add-on's dump step and the app's own restore, against Immich's real Postgres image |
| Job fingerprint (`tests/test_job_fingerprint.py`) | 1 | any change to the job files the app writes must come with a settings-format bump or a reason in the changelog |

Guards that run in **every** test: no secret may appear on a command line or in the activity log; tests run in a
throw-away home folder and can't touch the real system (sudo, systemctl, disks and the network are blocked).

### Checks on the tests themselves (before every release, since 2026.12.21.1)

Passing tests only mean something if they would fail when the app is wrong. `tools/before-push.sh` refuses a release until four checks
have passed on that very app file:

| Check | What it does |
| --- | --- |
| **walk** (`tools/walk.py`) | opens every page of the demo and presses every button in every window, as a person would |
| **sabotage** (`tools/sabotage.py`) | breaks lines of the app one at a time; some test must notice each break |
| **shuffle** (`tools/shuffle-tests.sh`) | all tests in a random order: a test that passes only after another one is found |
| **messy home** (`tools/messy-home.sh`) | all tests again, each starting in the leftovers of a whole earlier run, as a real computer is |

The checks have tests of their own (`tests/test_check_tools.py`, `tests/test_messy_home.py`, `tests/test_weekly_check.py`).

### On real systems

`tools/distro-checks.sh` runs the app in throw-away virtual machines of the supported distributions (Ubuntu LTS,
Debian, Fedora, Arch and others). It's run by hand before bigger releases, not on every push.

The restore drill (2026-12-16): the standalone restore script was run whole on blank Fedora 44 and Ubuntu 24.04 machines, with 22 jobs of every shape (root's too),
and every file was compared afterwards: see docs/REVIEW-2026-12-15.md. Run by hand when that script changes.

### Breaking things on purpose (December 2026)

A virtual computer with about 22 jobs of every kind, two backup drives and a small cloud of its own. Something is broken in the middle of a
run, the computer is started again, every job runs once more, and then every file and every backup is compared. Run by hand before bigger releases.

| What was done | What it found (all fixed in 2026.12.20.1) |
|---|---|
| Power cut, drive pulled out, or both | a copy that looked whole but wasn't; a lock left behind by restic's clean-up |
| A backup drive, or the computer's own disk, that's full or fills up meanwhile | Borg finished a broken backup with a warning; restic failed, or froze for ever |
| The network gone for seconds, minutes or for good | a half-sent file on a cloud won over the whole one in a two-way sync |
| A cloud mounted as a folder, and the power cut while it uploads | a two-way sync took every file for changed |
| Sleep and a jumping clock | nothing |
| Bytes changed inside finished backups, 120 times | the checks noticed 112; the other 8 harmed no file |

## The test campaign (December 2026)

Six testers each took one area and tried to break it, comparing what they found with problems people report for
the same tools online. About 95 problems were found. Every serious one is fixed; smaller ones are still being
worked through. The table lists what broke and the release that fixed it (details in [CHANGELOG.md](CHANGELOG.md)).

| Area | What broke (worst first) | Severity | Fixed in |
| --- | --- | --- | --- |
| Syncs | A mirror deleted files whose names had `[ ] { }` in them; an emptied source could wipe the copy; deleted files came back in two-way syncs; an encrypted rclone config could hang a sync | Data loss | .190 |
| Syncs | A file changed on both sides kept two copies silently; links (shortcuts) left out without a word | Warning | .200 |
| Root jobs, ZFS, Btrfs | A forged resume token from the other computer could have sent an encrypted dataset decrypted; a root sync could read your files through a swapped link; changes on the copy were rolled back | Security, data loss | .190 |
| Root jobs | A replication name could run commands on the other computer; root's alerts were readable by a shared group; a boot-USB write could hit a different drive | Security | .197 |
| Root jobs | A full disk on the other computer wasn't explained | Clarity | .199 |
| Disk health | A failed self-test showed as healthy; USB disks weren't checked | Missed failure | .193 |
| Engines | tar: an emptied source pushed out good archives; borg/kopia could make a repository with an empty password; tar archives were readable by everyone | Data loss, security | .190–.191 |
| Engines | restic: many files gone — retention removed the only copy with them; copy destinations re-copied what their retention removed; stale locks | Data loss | .195 |
| Engines | tar: accented names not found or checked; a changed password went unnoticed; two computers with the same job name deleted each other's backups | Data loss | .201, .202, .204 |
| Alerts, updates, install | ntfy/Gotify tokens followed redirects; an email login in clear text; a tampered update would install; uninstall deleted your own files | Security, data loss | .190 |
| Alerts | Failed alerts left no trace; root jobs never said "Recovered"; a clock ahead muted alerts | Missed alerts | .193 |
| Uptime monitor | Logins and tokens in monitored addresses went out in alerts | Security | .199 |
| Add-ons, Docker, Immich | Compose override files dropped; Postgres restores reported success on errors; an add-on could close the app | Data loss | .191–.192 |
| Add-ons, Docker | A stopped stack restored without its database; a `$` in a password changed by compose; rootless Podman switched to root's containers | Data loss | .196, .203 |
| Config backup | A restore could bring an add-on back already approved | Security | .198 |
| App | Clickable markup in file names; several crashes | Security, crash | .190, .193, .194 |
| Backrest import (a second campaign, Dec 12) | A migrated plan could delete another computer's snapshots in a shared repository; its saved settings could point root into a home folder; flags with a space failed every run | Data loss, security | .205 |
| Merged restic jobs (a second campaign, Dec 12) | One repository written two ways merged into itself (history thinned); the deletion hold protected only the first destination; copy mode offered where it can't work; different repositories on one server called "the same" | Data loss | .206 |
| Merged restic jobs | Copy into a repository with backups can double its space; old snapshots of a merged-in job never thinned; rename after a merge | Storage, annoyance | in progress |
| Two-way sync (a third campaign, Dec 12: real rclone, three simulated computers, a real Seafile server) | Two computers syncing at the same moment lost an edit | Data loss | .207 |
| Two-way sync | A computer joining with old files overwrote newer ones; editor lock files synced; conflict copies lost their file type; false "both changed" alerts | Data loss, annoyance | .208 |
| Root jobs | A plan (or an agreed root sync) followed a folder of yours swapped for a link: something running as you could get root-only files into a repository you can read | Security | .220 |
| 📸 snapshots | A sync to several destinations at once stopped with exit 97 on one of them (each copy mounted the snapshot in a view of its own; two mounts collided) — nothing was lost | Failed run | .219 |
| Backrest plans | A dataset (or subvolume) nested inside a folder a plan backs up at its container path was backed up as an empty folder (a plain bind mount) | Data loss | .212 |
| Syncs | Private files (600) and folders (700) arrived readable by everyone (now kept private between local folders, warned about for remotes); a small folder (one password database) stopped syncing for good after its first edit; databases in use, Git repositories and VM disks were two-way synced without a word | Leak, data loss | .209 |
| Two-way sync | Databases corrupted; one-file folders stuck; deletes and overwrites under 50% not held; permissions lost; same-size edits lost on servers without file times (Seafile, plain WebDAV) | Data loss, privacy | in progress |
| Backrest import | Re-import duplicates; schedules systemd refuses; a repository-level retention policy ignored; merging onto a faster schedule shortens "keep last" history; crashes on odd configs | Data loss, broken jobs | in progress |

### Known gaps

- The distro VM checks aren't run on every push (they need a machine that can run virtual machines).
- macOS, Windows and Linux without systemd are not supported and not tested.
- Some of the campaign's smaller findings (wording, small UI items) are still open; they're listed as they're fixed
  in the changelog.

This page is updated with every release (a test fails when it names an older version).
