# Design decisions

Why the app works the way it does, when the choice wasn't obvious. Each entry says what was chosen, what was given
up, and what it means for people already using the app. Newest first.

Dates are the day a decision was made. Releases are named by version (`YYYY.MM.DD.N`); from December 10 to 14 the
date part stayed `2026.12.10` while the last number kept counting (to .254); from 2026.12.15.1 it is the release date.

## Contents

- [A backup's mark explains itself, and what you chose not to set up can be silenced (a user, via the owner, 2026-12-27)](#a-backups-mark-explains-itself-and-what-you-chose-not-to-set-up-can-be-silenced-a-user-via-the-owner-2026-12-27)
- [Stop refuses only while the cursor stays where the app put it (decided 2026-12-25)](#stop-refuses-only-while-the-cursor-stays-where-the-app-put-it-decided-2026-12-25)
- [The nightly config backup holds the imported plans' passwords from a copy of your own (owner, 2026-12-23)](#the-nightly-config-backup-holds-the-imported-plans-passwords-from-a-copy-of-your-own-owner-2026-12-23)
- [A stack's other settings files are edited in the Docker add-on (owner, 2026-12-22)](#a-stacks-other-settings-files-are-edited-in-the-docker-add-on-owner-2026-12-22)
- [A device's config, locked with a password to send by email (owner, 2026-12-22)](#a-devices-config-locked-with-a-password-to-send-by-email-owner-2026-12-22)
- [The "is it a secret?" answer is remembered per file (owner, 2026-12-22)](#the-is-it-a-secret-answer-is-remembered-per-file-owner-2026-12-22)
- [Stopped containers start again last-stopped-first (owner, 2026-12-21)](#stopped-containers-start-again-last-stopped-first-owner-2026-12-21)
- [NAT's interface is picked from a list, never only typed (owner, 2026-12-21)](#nats-interface-is-picked-from-a-list-never-only-typed-owner-2026-12-21)
- [A restic copy names one snapshot without the job's tag (decided 2026-12-21)](#a-restic-copy-names-one-snapshot-without-the-jobs-tag-decided-2026-12-21)
- [The weekly check tells the owner (decided 2026-12-20)](#the-weekly-check-tells-the-owner-decided-2026-12-20)
- [A backup script answers "can you run?" (2026-12-20)](#a-backup-script-answers-can-you-run-2026-12-20)
- [What no job covers: stopped containers, and no answer (2026-12-20)](#what-no-job-covers-stopped-containers-and-no-answer-2026-12-20)
- ["Does Backrest still run these?" is asked once (2026-12-20)](#does-backrest-still-run-these-is-asked-once-2026-12-20)
- [A stuck run has a reason of its own (2026-12-20)](#a-stuck-run-has-a-reason-of-its-own-2026-12-20)
- [Three checks on the work itself (decided 2026-12-20)](#three-checks-on-the-work-itself-decided-2026-12-20)
- [Snapshot schedules keep their names in the script (decided 2026-12-20)](#snapshot-schedules-keep-their-names-in-the-script-decided-2026-12-20)
- [Two backups within one second (decided 2026-12-20)](#two-backups-within-one-second-decided-2026-12-20)
- [Pre-backup steps and imported plans keep their names in the script (decided 2026-12-20)](#pre-backup-steps-and-imported-plans-keep-their-names-in-the-script-decided-2026-12-20)
- [Kopia's and tar's folders live in files beside the script too (decided 2026-12-20)](#kopias-and-tars-folders-live-in-files-beside-the-script-too-decided-2026-12-20)
- [An alert says what to do next (decided 2026-12-20)](#an-alert-says-what-to-do-next-decided-2026-12-20)
- [Tests with the old tools and the newest, from one list (decided 2026-12-20)](#tests-with-the-old-tools-and-the-newest-from-one-list-decided-2026-12-20)
- [A cloud that doesn't answer is given up on soon (decided 2026-12-19)](#a-cloud-that-doesnt-answer-is-given-up-on-soon-decided-2026-12-19)
- [One page for the programs the app uses (decided 2026-12-19)](#one-page-for-the-programs-the-app-uses-decided-2026-12-19)
- [An empty list is only wrong when it ought to hold something (decided 2026-12-20)](#an-empty-list-is-only-wrong-when-it-ought-to-hold-something-decided-2026-12-20)
- [A form's own buttons are looked at first (decided 2026-12-20)](#a-forms-own-buttons-are-looked-at-first-decided-2026-12-20)
- [A test's pause counts only the time the app could work (decided 2026-12-20)](#a-tests-pause-counts-only-the-time-the-app-could-work-decided-2026-12-20)
- [Two windows that depended on who was faster (decided 2026-12-20)](#two-windows-that-depended-on-who-was-faster-decided-2026-12-20)
- [Scheduled syncs read the older rclone's log again (decided 2026-12-20)](#scheduled-syncs-read-the-older-rclones-log-again-decided-2026-12-20)
- [Every loop in the scripts reads names as plain bytes (decided 2026-12-19)](#every-loop-in-the-scripts-reads-names-as-plain-bytes-decided-2026-12-19)
- [A half-sent file on a cloud is sent again before a two-way sync compares (decided 2026-12-19)](#a-half-sent-file-on-a-cloud-is-sent-again-before-a-two-way-sync-compares-decided-2026-12-19)
- [A restic that waits for itself is stopped (decided 2026-12-19)](#a-restic-that-waits-for-itself-is-stopped-decided-2026-12-19)
- [restic works without its cache when this computer's own disk is almost full (decided 2026-12-19)](#restic-works-without-its-cache-when-this-computers-own-disk-is-almost-full-decided-2026-12-19)
- [Borg keeps 64 MB free on a drive of this computer (decided 2026-12-19)](#borg-keeps-64-mb-free-on-a-drive-of-this-computer-decided-2026-12-19)
- [A Kopia backup counts only when it's in the repository (decided 2026-12-19)](#a-kopia-backup-counts-only-when-its-in-the-repository-decided-2026-12-19)
- [A backup waits for a clean-up that was cut off, and then removes its lock (decided 2026-12-19)](#a-backup-waits-for-a-clean-up-that-was-cut-off-and-then-removes-its-lock-decided-2026-12-19)
- [The stop at half the files is on for mirrors from before too, and says so (decided 2026-12-18)](#the-stop-at-half-the-files-is-on-for-mirrors-from-before-too-and-says-so-decided-2026-12-18)
- [A job's folders live in plain files beside its script, never in its text (decided 2026-12-18)](#a-jobs-folders-live-in-plain-files-beside-its-script-never-in-its-text-decided-2026-12-18)
- ["Copied" means arrived, also through a cloud mount (decided 2026-12-18)](#copied-means-arrived-also-through-a-cloud-mount-decided-2026-12-18)
- [Disk health reads ext4's own error count (decided 2026-12-18)](#disk-health-reads-ext4s-own-error-count-decided-2026-12-18)
- [A file of yours that's a link stays a link when it's put back (decided 2026-12-18)](#a-file-of-yours-thats-a-link-stays-a-link-when-its-put-back-decided-2026-12-18)
- [A safety copy that can't be kept is said; the change still goes ahead (decided 2026-12-18)](#a-safety-copy-that-cant-be-kept-is-said-the-change-still-goes-ahead-decided-2026-12-18)
- [What you type on Settings stays until you save (decided 2026-12-18)](#what-you-type-on-settings-stays-until-you-save-decided-2026-12-18)
- [For Borg, "?" in a name is one character it couldn't give (decided 2026-12-18)](#for-borg--in-a-name-is-one-character-it-couldnt-give-decided-2026-12-18)
- [Advanced keeps only what you changed (decided 2026-12-18)](#advanced-keeps-only-what-you-changed-decided-2026-12-18)
- [Folders that are there keep their permissions after a restore (decided 2026-12-18)](#folders-that-are-there-keep-their-permissions-after-a-restore-decided-2026-12-18)
- [--self-test only looks (decided 2026-12-18)](#--self-test-only-looks-decided-2026-12-18)
- [Undo refuses what Removed Jobs refuses (decided 2026-12-18)](#undo-refuses-what-removed-jobs-refuses-decided-2026-12-18)
- [The app's own restore isn't taken for an older drive (decided 2026-12-17)](#the-apps-own-restore-isnt-taken-for-an-older-drive-decided-2026-12-17)
- [A login that can't be kept private stops the command (decided 2026-12-17)](#a-login-that-cant-be-kept-private-stops-the-command-decided-2026-12-17)
- [A backup's folders are looked at again after it, and a mirror's count must be whole (decided 2026-12-17)](#a-backups-folders-are-looked-at-again-after-it-and-a-mirrors-count-must-be-whole-decided-2026-12-17)
- [A new password is typed twice (decided 2026-12-17)](#a-new-password-is-typed-twice-decided-2026-12-17)
- [The second full review: what was decided while fixing it (decided 2026-12-17)](#the-second-full-review-what-was-decided-while-fixing-it-decided-2026-12-17)
- [How fixes are made and when a review is done (decided 2026-12-16)](#how-fixes-are-made-and-when-a-review-is-done-decided-2026-12-16)
- [The restore script looks at every folder before it turns a job on (decided 2026-12-16)](#the-restore-script-looks-at-every-folder-before-it-turns-a-job-on-decided-2026-12-16)
- [The microscope review: what was decided while fixing it (decided 2026-12-15)](#the-microscope-review-what-was-decided-while-fixing-it-decided-2026-12-15)
- [Ten review passes, 7 and 9: odd data, and two things at once (decided 2026-12-15)](#ten-review-passes-7-and-9-odd-data-and-two-things-at-once-decided-2026-12-15)
- [Past decisions looked at again: safe defaults, with the choice shown (decided 2026-12-15, built 2026-12-16)](#past-decisions-looked-at-again-safe-defaults-with-the-choice-shown-decided-2026-12-15-built-2026-12-16)
- [When fixes go round in circles: choose, or let the user choose (decided 2026-12-15)](#when-fixes-go-round-in-circles-choose-or-let-the-user-choose-decided-2026-12-15)
- [A sync waits up to 30 minutes for a server's answer (decided 2026-12-15)](#a-sync-waits-up-to-30-minutes-for-a-servers-answer-decided-2026-12-15)
- [Round 7 of the review: what was decided while fixing it (decided 2026-12-15)](#round-7-of-the-review-what-was-decided-while-fixing-it-decided-2026-12-15)
- [A plan backed up from a ZFS snapshot stays a root plan (decided 2026-12-15)](#a-plan-backed-up-from-a-zfs-snapshot-stays-a-root-plan-decided-2026-12-15)
- [Job scripts stay self-contained: no shared script library (decided 2026-12-15)](#job-scripts-stay-self-contained-no-shared-script-library-decided-2026-12-15)
- [Coding practices: what the research changed, and what it didn't (decided 2026-12-15)](#coding-practices-what-the-research-changed-and-what-it-didnt-decided-2026-12-15)
- [Logs rotate, kept copies have fixed rules, root's files are judged by root (decided 2026-12-15)](#logs-rotate-kept-copies-have-fixed-rules-roots-files-are-judged-by-root-decided-2026-12-15)
- [One-way and copy syncs keep what they delete or replace (decided 2026-12-15)](#one-way-and-copy-syncs-keep-what-they-delete-or-replace-decided-2026-12-15)
- [The full review of 2026-12-15: what was decided while fixing it (decided 2026-12-15)](#the-full-review-of-2026-12-15-what-was-decided-while-fixing-it-decided-2026-12-15)
- [Versions carry the real release date (decided 2026-12-15)](#versions-carry-the-real-release-date-decided-2026-12-15)
- [Root job scripts in a config backup without a password: rebuilt, not missing (decided 2026-12-15)](#root-job-scripts-in-a-config-backup-without-a-password-rebuilt-not-missing-decided-2026-12-15)
- [Versions are tags only; no GitHub pre-releases (decided 2026-12-15)](#versions-are-tags-only-no-github-pre-releases-decided-2026-12-15)
- [Add-ons have their own versions; every app version a pre-release; fewer, batched app versions (decided 2026-12-14)](#add-ons-have-their-own-versions-every-app-version-a-pre-release-fewer-batched-app-versions-decided-2026-12-14)
- [Drive encryption stays as it is (decided 2026-12-14)](#drive-encryption-stays-as-it-is-decided-2026-12-14)
- [The first-backup guide backs up apps, databases and VMs too (decided 2026-12-14)](#the-first-backup-guide-backs-up-apps-databases-and-vms-too-decided-2026-12-14)
- [Syncs show their progress like backups (decided 2026-12-14)](#syncs-show-their-progress-like-backups-decided-2026-12-14)
- [The first-backup guide starts with the tool (decided 2026-12-14)](#the-first-backup-guide-starts-with-the-tool-decided-2026-12-14)
- [Restic is the one backup tool for new jobs; Borg, Kopia and tar become an add-on (decided 2026-12-14)](#restic-is-the-one-backup-tool-for-new-jobs-borg-kopia-and-tar-become-an-add-on-decided-2026-12-14)
- [The first-backup guide ends with a restore (decided 2026-12-14)](#the-first-backup-guide-ends-with-a-restore-decided-2026-12-14)
- [Storage limits you set; sizes measured daily (decided 2026-12-14)](#storage-limits-you-set-sizes-measured-daily-decided-2026-12-14)
- [No prices at all; restore times stay (decided 2026-12-14)](#no-prices-at-all-restore-times-stay-decided-2026-12-14)
- [Containers write files as you: by default where the image is made for it, user: by choice (decided 2026-12-14)](#containers-write-files-as-you-by-default-where-the-image-is-made-for-it-user-by-choice-decided-2026-12-14)
- [Home shows three things: get a file back, set up a backup, am I protected? (decided 2026-12-14)](#home-shows-three-things-get-a-file-back-set-up-a-backup-am-i-protected-decided-2026-12-14)
- [Partitioning and secure wipe: an add-on, but what a recovery needs stays built in (decided 2026-12-14)](#partitioning-and-secure-wipe-an-add-on-but-what-a-recovery-needs-stays-built-in-decided-2026-12-14)
- [The remote health monitor is its own add-on; its SSH tab stays, offering it (decided 2026-12-14)](#the-remote-health-monitor-is-its-own-add-on-its-ssh-tab-stays-offering-it-decided-2026-12-14)
- [The uptime monitor is an add-on; its timer never downloads, and is never silent when it can't run (decided 2026-12-14)](#the-uptime-monitor-is-an-add-on-its-timer-never-downloads-and-is-never-silent-when-it-cant-run-decided-2026-12-14)
- [The practice lab is retired: its VMs removed on request, its folder only listed (decided 2026-12-14)](#the-practice-lab-is-retired-its-vms-removed-on-request-its-folder-only-listed-decided-2026-12-14)
- [Syncs root runs get ProtectHome= (decided 2026-12-14)](#syncs-root-runs-get-protecthome-decided-2026-12-14)
- [Files a backup can't read: never silent, a report of what and why, then a way to read them (decided 2026-12-14)](#files-a-backup-cant-read-never-silent-a-report-of-what-and-why-then-a-way-to-read-them-decided-2026-12-14)
- [Source folders keep their real paths in backups; a moved folder is handled, not translated (decided 2026-12-13)](#source-folders-keep-their-real-paths-in-backups-a-moved-folder-is-handled-not-translated-decided-2026-12-13)
- [A lock left by a run that was cut off is removed on its own (decided 2026-12-13)](#a-lock-left-by-a-run-that-was-cut-off-is-removed-on-its-own-decided-2026-12-13)
- [Scheduled syncs run on systemd timers, not cron (decided 2026-12-13)](#scheduled-syncs-run-on-systemd-timers-not-cron-decided-2026-12-13)
- [A stuck job is noticed by its lack of progress, never by a fixed time limit (decided 2026-12-13)](#a-stuck-job-is-noticed-by-its-lack-of-progress-never-by-a-fixed-time-limit-decided-2026-12-13)
- [Backrest import: Backrest's data comes in, your choices stay (decided 2026-12-13)](#backrest-import-backrests-data-comes-in-your-choices-stay-decided-2026-12-13)
- [A two-way sync holds when many files change on one side (decided 2026-12-13)](#a-two-way-sync-holds-when-many-files-change-on-one-side-decided-2026-12-13)
- [Syncs check the other side first and stay out of the way (decided 2026-12-12)](#syncs-check-the-other-side-first-and-stay-out-of-the-way-decided-2026-12-12)
- [Jobs on the same folder: a write lock and a note, not a forced gap (decided 2026-12-12)](#jobs-on-the-same-folder-a-write-lock-and-a-note-not-a-forced-gap-decided-2026-12-12)
- [Root reads your folders only through a pinned view (decided 2026-12-12)](#root-reads-your-folders-only-through-a-pinned-view-decided-2026-12-12)
- [Back up from a snapshot (📸), ZFS first (decided 2026-12-12)](#back-up-from-a-snapshot--zfs-first-decided-2026-12-12)
- [Calm words: pause before stop (decided 2026-12-12)](#calm-words-pause-before-stop-decided-2026-12-12)
- [Build on the standard Linux tools first (decided 2026-12-12)](#build-on-the-standard-linux-tools-first-decided-2026-12-12)
- [Docker stacks: one folder for all of them (decided 2026-12-12)](#docker-stacks-one-folder-for-all-of-them-decided-2026-12-12)
- [SSH keys: one per computer, and revoking is part of it (decided 2026-12-12)](#ssh-keys-one-per-computer-and-revoking-is-part-of-it-decided-2026-12-12)
- [Two-way syncs between computers: never guess (decided 2026-12-12)](#two-way-syncs-between-computers-never-guess-decided-2026-12-12)
- [When existing jobs are asked to rewrite their files (decided 2026-12-11 to 2026-12-12)](#when-existing-jobs-are-asked-to-rewrite-their-files-decided-2026-12-11-to-2026-12-12)
- [Shared destinations: each computer only ever deletes its own backups (decided 2026-12-12)](#shared-destinations-each-computer-only-ever-deletes-its-own-backups-decided-2026-12-12)
- [The Backrest importer becomes an add-on; imported plans stay core (decided 2026-12-12)](#the-backrest-importer-becomes-an-add-on-imported-plans-stay-core-decided-2026-12-12)
- [The trim: a feature freeze, a short home page, add-ons and retirements (decided 2026-12-11)](#the-trim-a-feature-freeze-a-short-home-page-add-ons-and-retirements-decided-2026-12-11)
- [Hosting other people's backups: retired (decided 2026-12-11)](#hosting-other-peoples-backups-retired-decided-2026-12-11)
- [Your own plugins, approved file by file; official plugins pinned (decided 2026-12-11)](#your-own-plugins-approved-file-by-file-official-plugins-pinned-decided-2026-12-11)
- [One person per computer (decided 2026-12-11)](#one-person-per-computer-decided-2026-12-11)
- [The first-backup guide: what first, then where, and the password saved elsewhere (decided 2026-12-11)](#the-first-backup-guide-what-first-then-where-and-the-password-saved-elsewhere-decided-2026-12-11)
- [Release tags, and the changelog as the release notes (decided 2026-12-10)](#release-tags-and-the-changelog-as-the-release-notes-decided-2026-12-10)
- [No comparisons with other products by name (decided 2026-12-10)](#no-comparisons-with-other-products-by-name-decided-2026-12-10)
- [The settings format, the bridge-1 release, and rewriting instead of patching (decided 2026-12-10)](#the-settings-format-the-bridge-1-release-and-rewriting-instead-of-patching-decided-2026-12-10)
- [Same Folders on All My Computers: removed (decided 2026-12-10)](#same-folders-on-all-my-computers-removed-decided-2026-12-10)
- [Smaller calls from the research follow-ups (decided 2026-12-10)](#smaller-calls-from-the-research-follow-ups-decided-2026-12-10)
- [Existing jobs are never changed behind your back (decided 2026-12-10)](#existing-jobs-are-never-changed-behind-your-back-decided-2026-12-10)
- [Encrypting cloud syncs: asked before saving, your choice remembered (decided 2026-12-10)](#encrypting-cloud-syncs-asked-before-saving-your-choice-remembered-decided-2026-12-10)
- [Space checks: measured and warned, no prices, no billed listings (decided 2026-12-10)](#space-checks-measured-and-warned-no-prices-no-billed-listings-decided-2026-12-10)
- [Config backups stay, even when your home folder is backed up (decided 2026-12-10)](#config-backups-stay-even-when-your-home-folder-is-backed-up-decided-2026-12-10)
- [Menus: ≡ Actions is for the whole page, Enter on a row is for that item (decided 2026-12-10)](#menus--actions-is-for-the-whole-page-enter-on-a-row-is-for-that-item-decided-2026-12-10)
- [The core, the feature budget, and optional modules (decided 2026-12-10)](#the-core-the-feature-budget-and-optional-modules-decided-2026-12-10)
- [Alerts keep working without the app (decided 2026-12-10)](#alerts-keep-working-without-the-app-decided-2026-12-10)
- [Supported distros, and systemd only (decided 2026-12-10)](#supported-distros-and-systemd-only-decided-2026-12-10)
- [Your security and data come first; warn and confirm instead of blocking (decided 2026-12-10)](#your-security-and-data-come-first-warn-and-confirm-instead-of-blocking-decided-2026-12-10)
- [Remote lockouts: undo is armed before the change (decided 2026-12-09)](#remote-lockouts-undo-is-armed-before-the-change-decided-2026-12-09)
- [Network mounts are left out at run time, not with one-file-system (decided 2026-12-09)](#network-mounts-are-left-out-at-run-time-not-with-one-file-system-decided-2026-12-09)
- [Secrets: private files, never on a command line (decided 2026-12-09)](#secrets-private-files-never-on-a-command-line-decided-2026-12-09)
- [Root jobs are sealed, and their alerts go through an outbox (decided 2026-12-09)](#root-jobs-are-sealed-and-their-alerts-go-through-an-outbox-decided-2026-12-09)
- [When many files disappear: hold, don't thin (decided 2026-12-08)](#when-many-files-disappear-hold-dont-thin-decided-2026-12-08)
- [One file to install, readable source in src/ (decided 2026-12-06)](#one-file-to-install-readable-source-in-src-decided-2026-12-06)
- [Guide, don't own (decided from the start)](#guide-dont-own-decided-from-the-start)

---

## A backup's mark explains itself, and what you chose not to set up can be silenced (a user, via the owner, 2026-12-27)

**What:** a click on a backup on the home page opens "why this mark": ❌ fix this (a failed run, a damaged index, a check or
drill that found problems), ⚠️ have a look (late, files left out, a check or drill set up but not finished), 💡 could be safer
(no repository check, no restore drill, no off-site copy, fewer than 3 copies, every copy on one disk), ✅ what's fine.
Each 💡 has "🔕 Don't remind me" for that job: it's kept in the job (`quiet`), stops counting on the home page and in 🛟 Am
I Protected?, and is still listed there as 🔕 with a way back ("🔔 Remind me again"). The home page's check column says
"not set up" instead of "never checked" when there is no check.

**Why:** a user found the marks unclear: they couldn't tell a real problem from advice. Some people choose not to run drills
or keep an off-site copy, and a reminder they can't answer teaches them to ignore every mark.

**Given up / limits:** a failure or a late backup can never be silenced (safety first; the owner agreed, 2026-12-27): only
things you chose not to set up. A folder's 💡 is silenced only when every backup with history of it was told so (until 2026-12-28: any one of them, so one job's 🔕 hid what another job of the folder never chose). A 🔕 for "no check" or "no drill" ends once one is set up: from then on a drill or check that failed or never passed is a problem, never a silenced tip (found by the review of 2026-12-28: a failed drill could leave 🛟 at ✅). Turning off "late" alerts stays in ✅ What's Checked.
A folder that only a sync covers is never told to run a restore drill (a sync has none; a user found the Doctor asking for one, 2026-12-28): it's told it has no history, and to add a backup that keeps history, which a drill can then prove.
Existing users: nothing changes until they choose 🔕; no job file is written again.

## Stop refuses only while the cursor stays where the app put it (decided 2026-12-25)

**What:** when the sync you had chosen ends by itself, "Safely Stop" still refuses the sync the cursor moved onto, for 15
seconds (so it never stops one you didn't choose). It no longer refuses once you pick a row yourself: the app remembers
which sync it put the cursor on and refuses only while the cursor is still there.
The app reads where the cursor really is: when the last row ends, the table moves the cursor up onto another sync by itself.
That case had slipped through (found on 2026-12-25 while checking which broken lines no test noticed).

**Why:** found by a test on GitHub, where an rclone left by another test ended just before the test pressed Stop: every
stop was refused for 15 seconds. The same happens to anyone whose sync ends while they pick another.

**Also, the freeze watchdog** holds the app weakly and ends when the app has ended. For users nothing changes (closing the
app ends the process). In the tests every app stayed in memory: one worker reached 4.7 GB and the computer ran out of swap.

**For existing users:** nothing to do.

## The nightly config backup holds the imported plans' passwords from a copy of your own (owner, 2026-12-23)

Imported Backrest plans keep their password, environment and rclone files in `/etc/backupmanager/backrest/`, root's
only (root jobs are sealed). A scheduled config backup runs as you without a password, so it couldn't read them; on the
owner's server each night's backup named them as left out. On 2026-12-21 the owner approved the shelved "read any file"
job (`CAP_DAC_READ_SEARCH`, below) for this. Weighed again before building it, it was dropped.

- **Why not the read-any-file job:** the config backup takes the list of what to read from your own settings and
  folders. With the right to read any file, anything running as you could add `/etc/shadow` or root's SSH keys to that
  list and find them in the next night's archive, which you can read. Keeping the list root's own would need a second,
  sealed copy of the whole config backup.
- **Chosen:** a copy of those files that only you can read (`~/.config/backupmanager/backrest-secrets/`, folder 0700,
  files 0600), made with sudo whenever the app has your password: listing the config backup's files with sudo (Run Now,
  its page), the Doctor's fix, and a check every 30 seconds while the app was given your password in the last ten
  minutes. That check never asks and never tries sudo otherwise (each `sudo -n` is logged). Since 2026-12-28 (a review
  of the changes): the check runs only when a config backup holds passwords (nothing else reads the copy, so nobody
  else gets one made by itself), and after a failed copy waits ten minutes instead of 30 seconds (each try is a line
  in the system's log).
- **A plan's run notes have their own folder (the owner, 2026-12-28):** a plan whose steps stop containers wrote its notes
  (what to start again, "after" actions) beside its passwords, so the folder changed every night and the copy never counted
  as current: those passwords were left out (said, never a false ✅). They now go to `/var/lib/backupmanager/plan-notes/`
  (root's, 0700); a run first moves over notes an older version left, so a container a cut-off run stopped is still started
  again. Settings format 48: plans' scripts are written again (the usual one-time question). A hand edit of a password
  file in place (`sudo nano`) still isn't seen until the next refresh.
- **Never a stale copy:** every write into root's folder ends with a rename there (`ROOT_INSTALL_SH`), and so does a
  delete, so the folder's change time (with its inode) says when it moved on. The copy is stamped with it, only when the
  folder didn't change while it was read; the nightly backup uses the copy only while the stamp matches, also checked
  again just before each file is read. A stale copy is left out and named, as before. Writing the same password again
  also counts as a change (the install script's work file), which only means one more refresh.
- **What it costs:** those passwords now also sit in your home folder, like every other job's. They're filed as secrets
  everywhere (never in 🗂 file history, left out of a backup without passwords). Root's own folder stays root's.
- **Users:** looked at the config backup (list, archive, restore: the archive holds them under root's path, so a restore
  puts them back there), the Doctor (one row, nothing when current), file history (secret), the uninstall (the settings
  folder goes as a whole). Job scripts, units and the restore kit don't change: no new settings format.
- Tested on a throw-away VM with real sudo and a root folder: copy, a night with a current copy (both files in), a new
  password (left out), refreshed (the new one in).

## A stack's other settings files are edited in the Docker add-on (owner, 2026-12-22)

Pangolin keeps its settings beside its compose file: config/config.yml, and Traefik's traefik_config.yml and
dynamic_config.yml. The editor only opened the compose file and .env. The owner chose to build it into the Docker add-on,
not a separate one.

- **Which files:** what the stack's containers have mounted from inside its folder (read from the containers themselves,
  so it's what they really use, whatever .env or override made them); a stack that's down: its folder. Left out:
  databases (db/, *.sqlite), logs, caches, links, binary files and files over 256 KB; nothing outside the folder.
- **Never opened:** acme.json, *.key, *.pem, *.p12, *.pfx: listed with a 🔒 and why. On the screen a key can be read over a
  shoulder or stay in the scrollback, and one changed byte breaks it; the program that made it looks after it.
- **Before saving:** YAML, JSON and TOML are read as such; a file that doesn't read is asked about ("Save anyway"). Without
  Python's YAML reader only tabs are caught, and the window says it wasn't checked.
- **Kept versions:** per file, under its path in the folder (two config.yml never mix), beside the compose file's.
- **Restart:** 💾 Save & 🔄 Restart restarts only the containers that have the file mounted (`compose restart` of their
  services), never the whole stack. A file mounted on its own is replaced when it's saved, so its containers see it only
  after a restart: the window says so.
- **For existing users:** nothing changes until they press 📂 Other Files…. Docker add-on 15; no app version.

## A device's config, locked with a password to send by email (owner, 2026-12-22)

The owner wanted to email a WireGuard config to a relative ("couldn't we just tar it with a password?"). A config holds
the device's private key: whoever has the file can use the tunnel.

- **Chosen:** 🔒 Save a copy locked with a password (from 📤 in the device's config window, after ➕ Add Device and from the
  device's own menu). It's gpg's own password lock (`--symmetric`, AES-256, the slowest password stretching gpg offers),
  the same tool the config backup already uses. The app makes the password: 7 words from a list of 256 everyday words
  (56 bits, easy to read out on the phone) and shows it once; it's kept nowhere. The window says to tell it by phone or
  text, never in the same email. 📥 Import Config… opens a `.gpg` file with its password (into a folder only you can read,
  removed at once); without the app, `gpg -d` does, and the window says so.
- **Not chosen:** a zip or 7z with a password (zip's old lock is weak, and 7z isn't on every Linux); a password the user
  types (people pick short ones, and the file travels by email). A QR code stays the way for phones.
- **For existing users:** nothing changes until they use it; the device files themselves are left as they were. The
  window after ➕ Add Device now has one 📤 button for the QR code and the locked copy (it was "Show QR Code").
- WireGuard add-on 15; no app version.

## The "is it a secret?" answer is remembered per file (owner, 2026-12-22)

Writing all job files again (the once-per-format rewrite) loads the file history for every file it saves, and every load
asked `fh_secret_path` about every entry: about 1.2 million questions and over 7 minutes with ~4,600 entries, found when
the Doctor test timed out in a cluttered home. The answer is now remembered per path, together with the folders it depends
on (tests move them), so a moved settings folder never gets an old answer. SSH keys are asked each time: whether a key is
private depends on a `.pub` beside it, which may come later. Weighed: loading the index once for the whole rewrite — a
bigger change to how history is saved, for the same gain. A test counts the questions and proves secrets still stay out.

## Stopped containers start again last-stopped-first (owner, 2026-12-21)

A pre-backup step that stops containers started them again in the order it had stopped them. On the owner's VPS the
Pangolin stack's traefik runs inside gerbil's network (`network_mode: service:gerbil`); stopped traefik, gerbil, pangolin,
it was started traefik first, couldn't join a network that wasn't there, and stayed down after the backup (the alert said
"start it by hand"; a reboot didn't help either).

**Chosen:** the last one stopped is started first, and one that still won't start is tried once more after all the others.
Reading `depends_on` / `network_mode` from compose files was weighed: more code and more ways to be wrong, while the two
simple rules cover any order a step lists. The Doctor's "left stopped" rows list them in the same order. Asked first, the
owner said: fix it if other stacks can meet it too.

**For the owner's own stack:** stopping isn't needed at all there — the backup's way home runs through those containers.
A ➕ Dump SQLite step copies Pangolin's database while it runs.

**For people already using it:** their job files are written again with the settings-format 47 rewrite of this release.

## NAT's interface is picked from a list, never only typed (owner, 2026-12-21)

A WireGuard server's NAT sends the tunnel's traffic out of one network interface. It was a text box, filled in with the
one the internet goes through; a name typed over it was never checked. On the owner's server `br0` was saved for
`bridge0`: the tunnel came up, NAT did nothing, and a phone reached the server but nothing behind it.

**Chosen:** a list of this computer's own interfaces with their addresses, the internet one first, chosen already. Left
out: loopback, tunnels (by name and by kind, as the LAN list already did — one shared rule now), containers' and VMs'
bridges. "✏️ Another name" stays for an interface the list doesn't show, and a name that isn't on this computer is
refused. NAT and its interface can be changed later in ⚙ Settings (a tunnel had to be made again for it). A tunnel saved
with a missing name says so on the page.

**For people already using it:** nothing changes until they open ⚙ Settings; a wrong saved name shows ⚠️ on the page.

## A restic copy names one snapshot without the job's tag (decided 2026-12-21)

restic 0.20 refuses a `copy` that names a snapshot and also filters by tag ("explicit snapshot ids are given") — and it
says so only after copying, with exit code 1. A copy destination names the run's own snapshot once its last copy went
through (2026.12.10.195), with the job's tag beside it. So on restic 0.20 every copy after the first counted as failed:
a false alert each run, and the next run copied every snapshot again — the ones the destination's retention had
removed came back. Older restic accepted both.

**Chosen:** the tag only when no snapshot is named (the first copy, or after one that didn't happen); a named snapshot
is this job's already. Tried on restic 0.16.4 and 0.20.0: the copied snapshot keeps its tag either way.
Found by GitHub's newest-tools run; this computer's restic (0.16.4) never showed it.

**For people already using it:** settings format 47 — the job files are written again once, after a yes.

## The weekly check tells the owner (decided 2026-12-20)

The project is looked after in runs with months between them. Until now the weekly GitHub run only tried the newest
Textual, and a failure there told nobody. Now, every Monday, everything runs again (the app's tests, the real tools,
the oldest and newest Python, the newest Textual), `tools/upstream-check.sh` looks whether a newer rclone, restic, Borg,
Kopia or Textual is out than `tests/newest-tools.txt` and `tests/requirements.txt` name, and the `tell-the-owner` job
opens one issue in plain words (or adds to the open one) that names the repository's owner, so GitHub emails them.
Each line says whether it's urgent (a backup or restore broke) or can wait for the next run.

GitHub turns off a public project's scheduled runs after 60 days without activity (its own docs say so), which a
pause of months would hit: `keep-the-weekly-run-on` switches the workflow on again every week. Whether that alone resets
GitHub's count isn't proven; GitHub also emails the owner before it turns it off, and the email says what to press. A
**practice run** (Actions › tests › Run workflow › practice) sends the email at once, to see that it arrives.
`tests/test_weekly_check.py` runs the steps as GitHub does (`bash -eo pipefail`): run without `-e`, a newer tool ended the
version step before it said so, and the tests had passed. `tools/sabotage-weekly.py` breaks the check 22 ways: all caught.

Given up: nothing for users; a few GitHub minutes a week. The screenshots stay push-only. Users still get Textual
only up to the tested major (`TEXTUAL_SPEC`), so a new major shows up in the email before it can reach anyone.

## A backup script answers "can you run?" (2026-12-20)

`script --check` (restic, Borg, Kopia, tar; syncs had one for their markers): programs, lists, passwords, folders with their `.sync` marker, and
destinations on this computer. It only looks, right after reading its lists: no lock, log, alert or network. Exit 0 or 3. A person can run it without
the app (guide, don't own). The Doctor asks it too, which proves the script itself starts, but only a script that has `--check` and wasn't edited by
hand (an older one takes the word for "back up now"), and with BM_CHECK_FILES=1: no folders, where a hung network share would hang the Doctor. It
names only what the Doctor doesn't already say (a missing program), plus a script that doesn't start. Backrest plans (root's) and the marker ids
(lost or replaced, read at the run) aren't in it.

## What no job covers: stopped containers, and no answer (2026-12-20)

The scorecard's list of places without a backup asked only for running containers, and took "Docker doesn't answer" for "no containers". Now stopped
ones count (marked so), and no answer is a line of its own, which can be hidden like the others. Anonymous volumes and volumes no container uses
stay out: mostly leftovers, and a list nobody reads helps nobody.

## "Does Backrest still run these?" is asked once (2026-12-20)

The Doctor's line about Backrest still running came on every visit on the owner's server, where Backrest has no plans left. Whether it still has them
can only be read in its settings, which belong to root and whose place isn't kept. So it's a question, answered with Enter, kept for exactly those plans
(`br_moved_ok`); a plan moved later, or moved again, is asked about. The wrong answer costs history, so nothing is assumed.

## A stuck run has a reason of its own (2026-12-20)

A test run on a busy computer failed once: restic had been stopped as stuck, and the alert said "no space left there". The watchdog's own sentence
asks whether the disk is full, and `bm_why` took that for restic's answer. Now the watchdog's lines are kept apart: what the tool itself said decides
first, then "it got stuck and was stopped". The job files change (settings format 46, not released yet). The test gave restic four
seconds for a sign of life; now twelve.

## Three checks on the work itself (decided 2026-12-20)

*Added the same day:* a fourth, **the messy-home run** (`tools/messy-home.sh`). The tests of one worker share a home folder, and six
tests were found, one shuffled order at a time, that only passed because an earlier test hadn't left something there. Now a whole
run keeps what each home ends with (`BM_KEEP_HOME`), and the next starts every home from that (`BM_DIRTY_HOME`). Its own tests
(`tests/test_messy_home.py`) were checked by breaking it six ways; the one that went unnoticed got a test.
The checks themselves got tests too (`tests/test_check_tools.py`, 21): that found three holes, now closed. The shuffle said "checked"
after a run narrowed by a marker or `--ignore` (now only arguments known not to choose tests are allowed), sabotage said
"checked" after breaking nothing, and the push check didn't ask for the messy-home run. Each test was proven to fail on the old tool.
*2026-12-21:* the first messy-home run had 113 failures, and most were the check's own. Behind the wall, `/tmp` starts empty, so the
temp folders got the very names the earlier run's had, and the kept settings "knew" them: 34 of 35 in three files went away with
fresh names. The script now gives each run a temp folder of its own (`--basetemp`). It also said "checked" after a narrowed run. The
shuffle's rule for that is now one file both use (`tools/whole-run.sh`). Saving a home at exit lost a worker's whole home when a
test left a thread running, so it's saved when the session ends. Two homes holding the same link crashed the start. Each has a test that
failed on the old tool. What was left, 11 tests, were all faults of the tests: the app did the safe thing each time (it won't
trust a storage that isn't the one recorded, won't overwrite a password file, counts repeated alerts). Two of them were the same
cause in many tests, so they're fixed once in `tests/conftest.py`: records of a remote's `.sync` marker and the alert memory per job
name are cleared before and after every test.
The same day, sabotage was found writing "checked" after a run in which a break went unnoticed (the push check took that as a pass). Now only a run where every break was noticed counts; its test said the opposite and was corrected, and the break it missed (`repo_key("/")`) got a test.

The owner found two faults within minutes of updating to 2026.12.20.3, both in places thousands of tests had gone past: a button inside a window
nobody pressed, and the Doctor calling healthy syncs broken. The owner asked for tools and rules, not intentions. Agreed before any new feature:

- **Sabotage** (`tools/sabotage.py`): breaks one line at a time in a copy and says which breaks no test notices. Its first run, on the fix of that
  same day with its new test: 9 of 11 unnoticed. Some don't matter (a fallback, a word in a text); each is looked at.
- **Another order** (`tools/shuffle-tests.sh`): the tests shuffled, or every file on its own. One test turned out to pass only after others.
- **The walk, part 1** (`tests/test_walk_healthy.py`): every kind of job, healthy: the Doctor says nothing red, also after all files were written
  again. And the other way round: each file taken away or emptied is said. Its first run found 17 emptied lists of Borg, Kopia, tar and restic jobs
  that nobody was told about, among them the one that keeps a backup off the wrong drive. `job_list_texts` now says for every kind what a list
  ought to hold, and the Doctor asks only that.
- **The walk, part 2** (`tools/walk.py`): the demo's made-up home server, every page, every button, row menu, window and the buttons inside it,
  OK and a typed "I agree", window after window. `tests/test_walk_pages.py` puts the Browse fault back and the walk has to find it. Its first
  version didn't: it skipped buttons that leave a window ("Back"), and so every "Back Up…" button. A check is tried on a known fault first.
- **Asked for before a push** (`tools/before-push.sh`): when the app file changed, the logs of all three for exactly that file.

The rules that go with them are 8 to 14 in CLAUDE.md, "Fixing and reviewing". They cost time before a release, not for users.

## Snapshot schedules keep their names in the script (decided 2026-12-20)

Backup jobs read their folders from small files beside the script, because they have lists of them. A snapshot schedule has one name, or
two on Btrfs, each quoted in one place, and root runs it: a file more would be one more thing root has to trust. So they stay in
the script, as with pre-backup steps. Proven by real runs with quotes, `$(…)`, line breaks and the like in both folder names
(tests/test_awkward_steps.py), with a stand-in for the `btrfs` and `zfs` commands. Existing schedules don't change.

## An empty list is only wrong when it ought to hold something (decided 2026-12-20)

The Doctor looks for files a power cut left empty. For syncs it looked at every list beside the script, and "Skip these" is empty for most
people: after the update to 2026.12.20.3 the owner's server showed two red rows for each healthy sync, and "Write the job's files again" couldn't
take them away. Restic and Borg had this right. Now the Doctor works out what each list should hold (`sync_helper_files`) and only calls one
empty when it shouldn't be. So a "Skip these" list that really was emptied is still said, and that one matters: skipped files
would be copied or deleted.

Released in 2026.12.20.4. Jobs and settings don't change.

## A form's own buttons are looked at first (decided 2026-12-20)

Reported by the owner: 📂 Browse in "Back Up Config Now" closed the app. Beside a text box `x`, a form puts a button `f-x-browse`; this form's own
button had the id `browse`, so `f-browse` was read as "the Browse of a box called f". Broken since 2026.12.07.56. Not renamed but put right in
`FormModal`: the buttons a form brings itself are looked up first, so no id can be mistaken any more. The test that presses every button on
every page now also presses the buttons in the windows those open; before, it only opened and closed them.

Released in 2026.12.20.4. Jobs and settings don't change.

## A test's pause counts only the time the app could work (decided 2026-12-20)

GitHub's runs of 2026.12.20.3 each had one red screen test, a different one, and each passed in the other run: the Save button of
Settings wasn't scrolled to yet after 0.6 s, and a dialog's focus wasn't on its button yet after 1.2 s. Timed on one processor core
kept busy on purpose, both screens always ended up right, the button once after 1.7 s. So the tests were wrong, not the app.
Instead of longer pauses in two tests, `conftest.py` makes every pause count only the time the app could work, with 20 seconds more
at most. A screen that never gets there still fails. Nothing changes in the app.

## After a first sync you're asked who should hear about trouble (the owner, 2026-12-17)

Released in 2026.12.20.1.

- Only the first-backup guide asked this. Somebody with syncs alone could have one stop and wait for an answer without knowing. Now a new sync asks the same question when no alerts are set up: once, and not for a sync whose own alerts are off.
- The desktop notification is recommended only where it can show (a desktop session, and notify-send installed). Otherwise phone or email comes first, also in the first-backup guide, which recommended the desktop on servers too.

## What a sync leaves behind when a drive is away, half there, or the wrong one (decided 2026-12-17)

Released in 2026.12.20.1. Found by pulling and swapping drives in a test computer.

- A real-time sync no longer gives up on a change. After its ten quick tries it looks every 5 minutes whether the missing side is back, and only then runs: no run, no log line and no alert in between. A run that failed for another reason (a full disk) is tried again after 6 hours. A new change still starts a run at once.
- rclone moves the old version of a file aside before the new one has arrived. One file it couldn't read was then missing in the copy, at every run. After a failed run the old versions whose new ones never came go back. What the run deleted stays deleted. rsync never had this.
- rclone 1.60 (Ubuntu 24.04's own) moves nothing out of a folder inside the one it goes to, so there the old version is copied back, and the kept one stays as well. It's tidied away with the other kept copies. One shared function does this for the sync and its check after a power cut; the restore kit does the same.
- In a two-way sync such an old version isn't asked about afterwards, but only while it's untouched and the other side's is newer. Edited since, it's asked about like any other file that differs. On a side that isn't a local folder it's always asked about.
- A two-way sync stops and asks when 3 or more files on a local side are older than at its last run, and more went back than forward. An older clone of the drive has the same .sync marker, so the marker can't tell. Cost: putting a folder back from a backup is asked about once too. Whole-hour steps at the same size don't count (drives that keep local time). Switching off the "many files changed" check switches this off as well.
- Not chosen: a run number written into the .sync marker at every run. It would tell a clone for certain, but several jobs and computers share one marker, and a pulled plug between two writes would raise false alarms.
- What stays: a one-way mirror with an older clone as its destination just brings it up to date, which is right. An older clone as its source replaces newer files with older ones (kept aside where the job keeps them).

## Two backups within one second (decided 2026-12-20)

After a folder was empty or away, the backup from before is looked up by time: one made before the second in which the first
empty run began. When both fell in the same second there was none "before", so nothing was compared, kept or said. Seen
twice in the Kopia test on fast computers; on a schedule runs don't come that close. Now, when no earlier backup is found, the
first one from that very second is taken. An earlier one still goes first, because this run's own (empty) backup can carry
that same second too. The choice is in `bm_before`, shared by restic, Backrest plans, Borg, Kopia and tar. Existing jobs get it when their
files are written again (settings format 46).

## Pre-backup steps and imported plans keep their names in the script (decided 2026-12-20)

They were next for helper files. Claude looked first at what the files cured: lists cut short, names quoted inside double quotes, and code that
read values back out of a script. Neither has any of it:

- A pre-backup step holds single values (one container, one database, one folder), each put in as one safely quoted word.
- An imported Backrest plan is written the same way. It runs as root, so files beside it would be one more thing to keep sealed, for no gain.
- Instead of rebuilding them, `tests/test_awkward_steps.py` runs the steps for real with the worst names. For plans and other root scripts,
  `test_hostile_values_never_reach_root` already does.

Claude's choice, the owner can change it. Nothing changes for people using the app.

## Kopia's and tar's folders live in files beside the script too (decided 2026-12-20)

The last two engines of the change the owner chose on 2026-12-18: a name is never part of a script's text. `ENGINE_HELPERS`
(src/lib/17_snapshots_engines.py) says which files each engine has, and one function writes the lines that read them.

- tar's options to leave something out are lines in `.excludes`, as tar gets them. Kopia's rules for one folder only are pairs of lines.
- A folder name with a line break can't be used any more, as with the other engines: you're told when you save, with a command to rename it.
- A tar job that isn't encrypted says so in `.passfiles`: an empty list there would look like a file a power cut emptied.
- The config backup and the restore script know the two new endings (`.folderexcludes`, `.emptyprune`), in both copies.
- Found by the new real runs: the first-backup guide wrote a folder to leave out so that tar never matched it, when the job's own folder
  has `[`, `*` or `?` in its name. It was backed up all the same.

Planned for the next release. Job files are written again once (settings format 46, not released yet).

## An alert says what to do next (decided 2026-12-20)

An alert is read on a phone, away from the app. It said what went wrong, not where to go. The app's windows already did.

- `NEXT_STEPS` (src/lib/16_restic_scripts.py) has one step for each reason `bm_why` gives. Syncs, backup jobs and Backrest plans all use it.
- Two steps at most. None when there's nothing to do (a lock goes by itself). A server that isn't the one it was is said alone: "try again" would
  be the wrong advice beside it.
- A step never says to delete or to make something new. Where that's tempting (no repository there), it says not to.
- A new reason without a step fails `tests/test_next_steps.py`.

Planned for the next release. Job files are written again once (settings format 46, not released yet).

## Tests with the old tools and the newest, from one list (decided 2026-12-20)

The owner's question: why can't GitHub's tests use the same versions as ours? Until now its groups took whatever was newest that
day, and the distro's own rclone (years older, and what many people have) was tested by accident only.

- `tests/newest-tools.txt` names the newest rclone, restic, Borg and Kopia with their checksums. `tools/newest-tools.sh` fetches them,
  here and on GitHub. They're raised on purpose, not by the day a test happens to run.
- On GitHub the "screens" group runs everything with the distro's own tools, "real-tools" the job scripts with the newest.
- What we rely on in each program is a list with a test for each line: [TOOL_CONTRACTS.md](TOOL_CONTRACTS.md) (the owner's idea).
- Given up: hearing about a new release the day it comes out. Somebody has to raise the list.

Nothing changes for people using the app.

## A cloud that doesn't answer is given up on soon (decided 2026-12-19)

Planned for the next release. Torture test: a WebDAV server that took the connection and then said nothing. Nothing was lost, but a two-way sync needed two hours to say so.

- The time went into small things: reading the .sync marker, reading and writing the lock that makes computers take turns, listing the kept folders. With rclone's own limits each took up to half an hour, and each was tried several times.
- Those small calls now give up after two minutes (`bm_small`: one retry, 20 seconds to connect, 60 seconds of silence).
- A lock that can't be read three times in a row means nobody is there. The run ends with an error and an alert. Before, it said that another computer was syncing.
- The copying itself keeps its 30 minutes: some servers need that long to put a big upload together, and giving up sooner sent 9 GB again and again.
- Existing jobs get it when their files are written again (settings format 46).

## One page for the programs the app uses (decided 2026-12-19)

Planned for the next release. The owner's wish: somebody new couldn't tell "System Check: Packages & Warnings" from "Tool Updates", and a
third page updates the app itself. The first two answer one question ("do I have the programs I need, and are they good?"), so they are one
page now: what your own jobs need comes first, programs nobody here uses are hidden, and what's ticked is installed or updated in one run.

**Never ticked for you:** an update with a warning. **Can't be ticked:** one that would break your jobs.
**Arch:** one program can't be updated by itself there; the whole system goes along, and the page says so before it starts.
**Moved:** warnings about the computer itself are in the Setup Doctor. A ⭐ on the old page opens the new one.
## Two windows that depended on who was faster (decided 2026-12-20)

GitHub's computers have other speeds than ours, and two windows there did something they never did here.

- The window shown while a mirror's preview runs closed itself when the work was over, and again when Textual told it that it was open.
  When the work was faster, the second time closed the app (since 2026.12.10.223). It now closes once, and only itself.
- A form put the focus on a button, Textual scrolled to that button, and we scrolled back to the top, in whatever order the computer
  got to it. A form now gives the focus itself, without scrolling.
- Both tests make the slow or the fast side happen on purpose, so they don't depend on luck.

Released in 2026.12.20.3. Jobs and settings don't change.

## Scheduled syncs read the older rclone's log again (decided 2026-12-20)

Released in 2026.12.20.2. Found by GitHub's tests, which run as a system service.

- rclone 1.60 (what Ubuntu 24.04 and 26.04 install) looks at INVOCATION_ID, which systemd sets for everything it starts. With it, rclone writes "<5>NOTICE: ..." without a date. The scripts look for the usual form. Newer rclones go by JOURNAL_STREAM, which was covered.
- What it did, only on a schedule and only with that rclone: "most files of a mirror changed" was never noticed, so a mirror set to stop for it didn't. The put-back of an earlier version worked, but wasn't said.
- A sync's script no longer passes either of the two on to the programs it starts (`export -n`). Not chosen: patterns for both forms at every place, which the next new place would forget.
- The tests now run every sync as on a schedule.

## Every loop in the scripts reads names as plain bytes (decided 2026-12-19)

Released in 2026.12.20.1. Found by the whole test suite on a second computer, where the files happened to lie in another order.

- bash 5.2 (Ubuntu 24.04, Debian 12) in a UTF-8 language: a name that ends in a broken letter (an old-style "é" from a Windows disk or an old archive) swallows the name after it when a script reads a list, ended by a line break or by NUL. bash 5.3 is right again.
- What it did: after a power cut, a damaged copy whose name came right after such a name wasn't looked at, and nothing said so. In a list of folders, two became one that doesn't exist.
- Every `while ... read` in the job scripts and the restore script now says `LC_ALL=C read`: for that one command only. Names keep their letters, and the rest of the script keeps its language. Cost: 10 seconds for a million names.
- `tests/test_code_rules.py` refuses a loop without it. Not chosen: LC_ALL=C for the whole script, which changes what other tools print and how letters are counted.
- Existing jobs get it when their files are written again after the update (settings format 44).

## A half-sent file on a cloud is sent again before a two-way sync compares (decided 2026-12-19)

Torture test: the line to a WebDAV server went dead in the middle of an upload. The server kept the first megabyte under the file's real name,
dated now. The next two-way run saw two versions, "the newer one wins", and put the stump over the whole file; that one was kept as
`.conflict1`. Nothing was lost, but the file you open was broken, on both sides.

A two-way run now leaves a note until it went well. When the note is there, the next run first looks for such files: smaller than here, not
older, changed here since the last good run, and **exactly the beginning** of the file here. They are sent again in full.

**Why so strict:** anything else could be somebody's edit, and then both versions stay, as before. **Never by deleting the stump:** a deletion
there could be carried back to this side. **Given up:** somebody who shortened a file on the cloud by cutting off its end, between the failed
run and the next one, while it had changed here too, gets the whole file back.
**Not covered:** a sync between two clouds (neither side's files are here to compare with). One-way syncs always copied such a file again.
**Existing users:** the job files are written again with this update (settings format 44).

## A restic that waits for itself is stopped (decided 2026-12-19)

When the computer's own disk fills up in the middle of a backup, restic 0.18.1 can wait for itself for ever (torture test: 1 of 4 rounds).
The job then never ends, and every later run finds it "still going". The watchdog for stuck steps didn't stop it: it acts when nothing at
all moves, and restic still woke for its progress line. It only warned that the job had "almost stopped".

So restic has its own limit: under 64 KB read, under 128 KB written and under 5 seconds computed in 30 minutes (`BM_WATCHDOG_MIN`) is stuck.
It is asked to end (it then removes its own lock), killed a minute later if it doesn't, and an alert says so.

**Given up:** a backup over a line that moves less than about 100 bytes a second is stopped too; it would never have finished.
**Only restic:** the other tools weren't seen doing this, and rclone gives up by itself. They are still told about, never stopped for it.
**Existing users:** the job files are written again with this update (settings format 44), so every restic job and Backrest plan gets it.

## restic works without its cache when this computer's own disk is almost full (decided 2026-12-19)

restic keeps a cache on the computer's own disk. With no room there (torture test), 5 of 6 backups failed although the backup drive had
plenty, and one waited for itself for ever (restic 0.18.1). With `--no-cache`, 6 of 6 worked. So a job looks at the free space each time it
turns to a repository: under 200 MB, restic runs without the cache, and the log says so.

**Given up:** speed. Without the cache restic reads the repository's lists again; on a slow line that takes longer and downloads more. A
backup that's slow is better than none, and the cache is used again as soon as there's room. A plan with its own `--cache-dir` is left alone.
**A disk that fills up in the middle of a run** can still make that run fail; one that hangs is stopped (the entry above).
**Existing users:** the job files are written again with this update (settings format 44), so every restic job and Backrest plan gets it.

## Borg keeps 64 MB free on a drive of this computer (decided 2026-12-19)

**What happened.** Borg 1.2 and 1.4 read a file and write it to the repository under one error handler. On a local drive that fills up in the
middle of a file, "no space left" counted as "this file can't be read": Borg went on, finished a broken backup and ended with a warning.
The job said "finished with warnings", and the repository stayed damaged: later runs couldn't open it, or built on the broken pieces.

**Chosen.** Before each backup the job sets Borg's own `additional_free_space` to 64M, once, in a local repository that has none. Borg then
refuses to finish on a full drive and takes back what it wrote. A number of your own stays. A warning that says "no space left" or "over
quota" is a failed backup. Over SSH the server's error ends the run by itself, so nothing is set there.

**Given up.** 64 MB of the drive. Borg also refuses to remove anything with less than that free, so this job's clean-up (🧹 by hand too) sets
it to 0 for a moment when Borg says so, and back after. Someone running `borg delete` by hand on a full drive does the same:
`borg config REPO additional_free_space 0`.

**Not chosen.** Repairing by itself after it happened: `borg check --repair` can drop data, so it's a person's decision. The app says the
repository is damaged and gives the command.

**For existing jobs.** Job files are written again by this version anyway (settings format 44).

## A Kopia backup counts only when it's in the repository (decided 2026-12-19)

Kopia ends with an error both when one file couldn't be read (the backup is there) and when its last pieces couldn't be written (it isn't: a full
disk), and prints "Created snapshot" in both cases. The job went by that line, so on a full disk it said "saved, but some files couldn't be
read" when nothing was saved. Now, after any Kopia error, each new snapshot is looked up in the repository (`kopia_saved`); one that isn't there
is a failed backup.

**For existing users:** the job files are written again with the update (settings format 44). A Kopia job on a full disk now fails and says so.

## A backup waits for a clean-up that was cut off, and then removes its lock (decided 2026-12-19)

When the power goes while old restic snapshots are being cleared out (or during a check), the repository stays locked in the strict way: no
backup can be made there. For its first six minutes nobody can tell such a lock from one in use, so it isn't touched. A job then waited ten
minutes and failed; a Backrest plan failed at once. Now both look before the backup (`bm_lock_wait`): they wait at most ten minutes, a lock in
use goes by itself, and a leftover is removed as soon as it's certain. The rules for what counts as a leftover (`RESTIC_LOCK_LEFT_PY`) stay as
they were. Not chosen: removing a lock from before this start of the computer at once — another computer with the same name may share the
repository. Other locks don't stand in a backup's way and aren't waited for.

**For existing users:** the job files are written again with the update (settings format 44). Your services that a job stops first stay stopped
while it waits, only after such a cut.

## The stop at half the files is on for mirrors from before too, and says so (decided 2026-12-18)

A mirror stops and asks before it deletes more than half the files on the other side (20 files or more). That's on for mirrors made
before this setting too, because a source that lost its files by mistake looks the same for an old job as for a new one.

**Given up:** switching it off for existing mirrors. Nothing would have changed for them, but they'd have gone without the protection.

**For existing users:** a mirror of files that are replaced all the time (dated database dumps) is held at every run. So the note after
the update names the mirrors concerned, and the held sync's own message says where to change it: Edit › Advanced.

## A job's folders live in plain files beside its script, never in its text (decided 2026-12-18)

Syncs, restic and Borg jobs used to have their folders, destinations and lists written into the script's own text, quoted for
bash, and the app sometimes read them back out of an installed script. That was where most quoting bugs came from: a folder
called `Photos (2024)` once cut a list short. Now each job keeps them in small files beside its script, one per line, and the
script reads them with bash's own `mapfile`. A value read from a file is never run as code, so brackets, quotes, `$`, `#`,
backslashes and spaces at either end are taken exactly as written.

- Syncs: six files (`.source`, `.dests`, `.own-excludes`, `.skip`, `.watch-exclude`, `.places`). Two-way syncs keep their
  memory: the exclude arrays are rebuilt with the same items, so the pair's signature and baseline name don't change.
  Root's syncs get root-owned files (0600) in root's own folder; nothing under your home is read at run time.
- Restic: `.sources` (given to restic with `--files-from-verbatim`, never `--files-from`, which trims spaces, treats `#` as a
  comment and expands wildcards) and `.excludes`. Because restic skips a folder that's gone and still says OK, the script
  checks each folder itself right before the backup; one that vanished then fails that destination loudly.
- Borg: six files (`.sources`, `.repos`, `.passfiles`, `.crumbdests`, `.excludes`, `.emptyskip`), excludes through
  `--exclude-from`, which reads them as `--exclude` does.
- Excludes stay patterns, as before (`*.tmp` keeps working). Excluding one exact path keeps working as it was written.
- A list that's missing, empty where it can't be, or changed by hand so it no longer fits the script stops the run with the
  job's usual failure alert. It never runs with an empty or old list. Saving the job again writes it.
- A name with a line break (a folder name that runs over two lines) can't be one line: it's refused when you save the job,
  with a ready-to-copy `mv` command to rename it. Decided with the owner: nobody makes such names on purpose. For Borg, a
  folder or exclude name that isn't valid UTF-8 is refused too: Borg 1.2 stops with an error on it at every run.
- Config backups carry the files and the restore kit lets them back, so a restored job runs without being saved again.
- Kopia, tar and imported Backrest plans are unchanged in this release (Backrest plans run the owner's main system; they move
  only after this has held up in a release).
- What it means for you: existing jobs get their files when this version rewrites them (settings format 44, asked once).
  Until then an old script keeps working as it did.

## "Copied" means arrived, also through a cloud mount (decided 2026-12-18)

A job writing into a folder that's an rclone mount (with its cache, as the app sets mounts up) was done as soon as the files
were in the cache on this computer. The upload happens afterwards, and only while the mount runs. Proven with a real run: a
copy said done in 0.07 seconds with nothing on the other side. Until it's up, the "off-site" copy is only on this computer.

Now the job's end waits for that mount's pending uploads, up to 2 minutes, so small runs end with a plain ✅ that's true.
What's still uploading after that is said: a sync logs a warning (and alerts once a day while it lasts), a backup ends
"completed with warnings" naming the destination. It isn't a failure: the files are safe in the cache here and keep
uploading. The count is rclone's own "not uploaded yet" mark in that mount's cache. Where one mount's can't be told from
another's, all are counted (it waits longer, never says "arrived" too early); when the mount isn't one of your rclone's, it
isn't guessed.

## Disk health reads ext4's own error count (decided 2026-12-18)

The kernel keeps how many errors an ext4 filesystem met, with the first and last one's time, until it's checked with the disk
unmounted (`/sys/fs/ext4/<disk>/errors_count`). An I/O error, a damaged folder or a bad cable shows there before files are lost,
and SMART may know nothing of it. The daily disk check reads it (no disk is woken, nothing is written): above 0 is a warning, once,
with what to do (back up first, then `e2fsck -f` with the disk unmounted, which also resets the count). It clears when the count is
0 again. The 5 % reserve and spare superblocks (road map 13, 14) stay for later.

## A file of yours that's a link stays a link when it's put back (decided 2026-12-18)

Restoring a config backup, or putting an earlier version back from 🗂 Changed Files, used to replace a file such as `~/.bashrc`,
`~/.ssh/config` or `rclone.conf` with a plain file when it was a link into a dotfiles folder. The link was gone, and the dotfiles
folder kept the old text. Now, when the link leads to a regular file of yours inside your home folder, the restored text goes into
that file and the link stays. The report says which links were kept and where the text went.

Any other link (one leading out of your home, to someone else's file, to a folder or to nothing) is still replaced by a plain file,
as before: writing through it could change a file the restore was never meant to touch. Root's files are unchanged (they are
installed by `sudo install`, which never follows a link).

## A safety copy that can't be kept is said; the change still goes ahead (decided 2026-12-18)

Before backupmanager changes a file of yours (~/.bashrc, rclone.conf, fstab…) it keeps a copy, and "keeping a copy must
not stop the change" stays: a fix you asked for isn't refused because a USB drive is away. But a copy that couldn't be
kept was silent — and with the copies folder on a drive that wasn't connected, the folder was made on this disk under
the empty mount point and "copy saved" was said. Now a chosen copies folder that isn't there is never made (choosing it
makes it), and every copy that couldn't be kept is said on screen and in the activity log: the change went ahead and
can't be undone from Changed Files. "Save a copy now" lists what wasn't saved and why.

## What you type on Settings stays until you save (decided 2026-12-18)

A backup or a saved sync ending refreshes every page, and that put the saved values back into the Settings fields while
you typed. Now a field is filled in only while it still shows what was filled in last time; one you changed keeps your
text until you save (then they all follow the settings again). Chosen over "never refresh that page": a value changed
elsewhere (a config backup restored) still shows.

## For Borg, "?" in a name is one character it couldn't give (decided 2026-12-18)

Borg 1.2 lists a name that isn't UTF-8 (an old résumé.doc from a Latin-1 computer) with "?" for each such byte (checked
with Borg 1.2.8), so the restore kit called those files missing. For Borg only, a name with "?" counts as there when a
file of that shape is there; one that's really gone is still said. Not for the other tools: there "?" is a real "?".
Kopia's listing is read with a line break inside a name as part of that name (Kopia 0.23.1 prints the rest of such a
name as a line of its own; checked), and the line break that ends the listing is not part of the last name. Kopia gives
a byte that isn't UTF-8 as "�": that name is said as "can't be compared: look yourself", never as missing.

## Advanced keeps only what you changed (decided 2026-12-18)

⚙️ Advanced on a new rsync job shows "keep hard links and ACLs" as worked out from the folders typed so far — maybe none.
"Use These" kept that guess, so a job between two Linux disks no longer kept them. Now it's kept only when you changed
it; otherwise saving works it out from the folders you filled in.

## Folders that are there keep their permissions after a restore (decided 2026-12-18)

restic gives every folder it restores into the owner and permissions in the backup. A folder you made private (700)
after the backup was open to others (775) again after the app's own restore to the original place. The restore kit
already kept them; the app kept only the folders *above* what it restored. Now the app's restores (Get a File Back, the
snapshot browser, a plan's whole restore) note the owner and permissions of every folder that's there at and inside
what's restored, and put them back afterwards, also when the restore is stopped. Folders the restore makes new get the
backup's. Given up: restoring a folder's old permissions on purpose; chmod it by hand afterwards.

## --self-test only looks (decided 2026-12-18)

`--self-test` is how someone checks a newer download before installing it. It replaced the installed copy and the copy
the timers run, wrote the launcher and the alert helper and changed ~/.bashrc, so the version being tried became the
one the jobs use. Now start-up's own installs and fix-ups (those, moving old settings on, the file-history clean-up and
its timer, your own plugins) are left out with it. Its pages are opened with the settings as they are.
Saving the settings and the activity log do nothing during it either (a page or a timer would otherwise still save:
the tool update check did on a computer without network), and the checks that run commands or delete are skipped: the
update checks, the stale-mount fix, emptying the bin, tidying leftovers, the freeze report. Kept at the shared place, not
in each caller, so a new start-up step can't bring the writing back.

## Undo refuses what Removed Jobs refuses (decided 2026-12-18)

A plan merged into another leaves no copy in Removed Jobs, but the activity log's ↩ Undo brought it back as a plan of
its own: two timers backing up and thinning one history, and removing it again deleted the password file the merged
plan's destination uses. Undo now asks the same question Removed Jobs asks (`job_back_blocked`) and says why it can't.
Removing a merged plan removes every destination's password and cloud-key files (it said it did; only the first went).

## The app's own restore isn't taken for an older drive (decided 2026-12-17)

Released in 2026.12.20.1. Found by the second check of the day's fixes; the owner chose the note.

- A two-way sync stops when one side "looks like an older copy" (a clone of the drive put in its place). A restore puts files back
  with the dates they had then, so the next run after the app's own restore stopped and asked too: a warning when nothing is wrong.
- Now every restore that replaces files leaves a note beside each of your two-way syncs it writes into. The next run sees it, doesn't
  take those dates for an older drive, says so in its log, and the restored version wins on both sides. The note is for that one run.
- Not for root's syncs: their status folders are root's alone, and the app never writes there as you. Their warning now names a
  restore first. Restores done outside the app (`cp -p`, another tool) still ask, as they should: the app can't tell those from a clone.

## A login that can't be kept private stops the command (decided 2026-12-17)

Released in 2026.12.20.1. Found by the test wall, whose runtime folder couldn't be written.

- Your own restic commands read a repository's login (cloud keys, an address with its password) from a private file. When that file
  couldn't be written, the command went ahead with the login on its command line, where `ps`, sudo's log and the activity log show it.
- Now every safe place is tried in turn (the runtime folder, then `/dev/shm`, then the private settings folder), and if none can be
  written the command doesn't run and says why. No override: a typed "I agree" would still put the secret where every user on the
  computer can read it, and freeing space or fixing a folder's permissions is the way out. Nothing changes for anyone whose runtime
  folder works, which is nearly everyone.

## A backup's folders are looked at again after it, and a mirror's count must be whole (decided 2026-12-17)

Released in 2026.12.20.1. Found by pulling drives and filling disks in a test computer.

- A job looked at its folders before the backup only. A drive that went after that gave an empty or partial backup, and the clean-up in the same run removed the last whole one. Every engine now looks again right after the backup: a folder that went counts as "away", so the rule for those holds (nothing old goes, unless the job chose otherwise). None of the folders left: the backup doesn't count and the run is a failure.
- Kopia thins while it makes a backup, so nothing could be held afterwards. It now keeps every one while it runs, and the job's own rule is set again after the look. A run that's cut off in between leaves "keep every one" until the next run: more space for a day, nothing lost.
- A mirror reads how many files it would delete from a list in the temporary folder. With a full system disk rclone and rsync write nothing and still end well, so it read "none". A list that couldn't be written whole now stops the run, and says which disk is full. The same for the comparison before a two-way baseline.
- What stays: a drive that goes between that count and the mirror's own listing can cost about 20 files more than counted (kept aside where the job keeps them). No tool here can look and delete in one step.

## A new password is typed twice (decided 2026-12-17)

Released in 2026.12.20.1. The owner's wish: people make typing mistakes, and these boxes hide what is typed. A mistake
in a new repository's password becomes its real password, and shows only when the backup is needed on another computer.

- **Asked twice wherever a new password is chosen:** the restic window, the Borg / Kopia / tar form, another destination, and
  an encrypted rclone folder (its second password too). The first-backup guide, a password change and config backups did so already.
- **Asked once for a repository that already exists** ("Existing repository" ticked): a wrong password fails there at once.
- **Nothing is asked when the boxes stay empty:** the app makes a password, as before.
- One shared check, `password_again_problem`, except where a window had its own. Existing jobs aren't touched.

## The second full review: what was decided while fixing it (decided 2026-12-17)

Every fix was run by somebody else than its author. Released in 2026.12.20.1. By area:

### Sync run

- The tries of a sync are the script's, not rclone's. rclone's own --retries lists a drive that just dropped out again, finds its empty mount folder and deletes everything on the other side (720 of 720 files, exit 0). rclone now tries once; the script tries up to three times and looks at both .sync markers before each. Two-way runs keep rclone's own retries: as I understand rclone (not checked in its source), those only copy what was queued, and the check after the run covers them.
- A mirror deletes no more than it just counted, plus 10% and 20 files, also when no limit is set. The exact number would have made a folder in use (mail, a browser's files) fail at ordinary runs. An approved run still never goes over the approved number. Where files can't be moved aside in one go (S3, another disk inside the destination), rclone counts moves as deletions, so the limit there is twice that plus the replaced files.
- A side that is gone after a run makes the run an error (exit code 108), never ok and never a question to approve. A side that couldn't be ASKED (no answer from the server, after three tries over about 25 seconds) is an error too, but a two-way pair keeps its state, so a network hiccup never brings deleted files back.
- After a two-way run whose drive went away, the baseline is dropped when the run had ended ok or files are in the bare folder, or when the side is a remote or holds another .sync. The next run deletes nothing, and files deleted since the last good run come back. Nothing written there: the state stays.
- A backup counts only when its destination is still the same place right after it: same disk, same breadcrumb, and for restic the repository still opens. Otherwise that destination failed, nothing is thinned, and no breadcrumb is written there. What was written into the bare folder is said in the message, never deleted.

### Sync settings

- Sync now of a root sync runs as a systemd unit of its own (bm-sync-now-<id>-<random>), started from the app's session. Why: sudo remembers the password per terminal and session, so the new session from .252 made sudo refuse. Stop must still reach everything a sync started (.252's reason), so it signals the unit. For existing users: no job file changes. A sudoers rule that allows only the sync script itself, without a password, no longer covers Sync now; it needs systemd-run and systemctl.
- A manual run of a root sync on a systemd timer gets the same HOME and the same wall before the home folders (ProtectHome) as its scheduled run; one on cron gets HOME=/root and no wall. Why: both runs then see the same folders and the same rclone state.
- An undo that can't be set up puts the current settings back instead of showing the older ones with a warning. Why: the page must show what really runs. A removed sync brought back by undo stays listed with the warning, so its settings aren't lost.
- A leftover root timer of a sync that is now yours is only named, with the command to remove it, never deleted by itself. Why: from here it is only known that this job isn't root's. Your own leftover timer of a root sync is removed.

### Backrest plans

- A folder a Backrest plan names itself is backed up whatever it is on (network share, tmpfs, someone's FUSE mount). 'Names itself' means: one of its paths, or a mapping inside one of its paths that the plan doesn't exclude. A share that just happens to be mounted inside a folder, or that only a mapping outside the plan's paths leads to, is still left out. Existing users: the next run uploads what was missed so far.
- A link named as a folder is followed, not refused: the place it leads to is recorded when the plan is saved, and only that place is read. Why: an imported plan without mappings has no field to change its folders, so refusing would have meant a warning nobody could end. A link into the system's folders or another person's home is asked about first, through the existing typed question. New snapshots show that folder under its real path; older snapshots stay as they are.
- A link that leads elsewhere after saving: the recorded place is still backed up, with a warning and no thinning. Before, the whole run was refused on real paths, so the other folders got no backup either. Root still never follows the new target.
- From a snapshot (ZFS): when a folder the plan names is on a share inside a ZFS folder, the run reads the live files and says why. The snapshot laid over it would show that share as an empty folder.
- Convert to a normal job: refused with the reason when a network share is mounted inside one of the plan's folders and named by it, because a normal job leaves such shares out.

### Convert steps

- One step writes everything of a job (write_whole_job): steps and limits first, then the script and its timer. Why: a script says nothing when its steps' file is missing, so a run in between went without the database dump. If steps or limits can't be written, the convert or merge doesn't happen. Existing jobs: nothing changes until they're saved; the Doctor names the ones whose steps or limits don't apply.
- Convert to a Normal Job is all or nothing: any failure, also an unexpected one, takes the job's files and password copies away and switches the plan on again. This includes the case where only the new timer can't be switched on. If the plan can't be switched on (sudo forgot the password), that's said, the plan stays marked as cut off, and a button switches it on again.
- Convert never makes .sync markers itself: the folder may be a disk that isn't mounted at that moment. It opens the marker window and says the job doesn't run until they're there.
- Convert refuses a repository on this computer that holds files you can't read or folders you can't write to, and gives the chown command. Why: restic skips such files and still ends well, and then every run of the new job failed.
- A real file or folder turned into an exclude is escaped for each tool. Patterns people typed themselves, and a plan's own excludes, are left as they are.
- Testing unsaved steps of a Backrest plan follows the same rule as saving them: a command root doesn't run yet is shown and asked about first.

### Root's rclone settings

- Root's rclone settings are an allow-list. Seven changes had each blocked one more spelling. Now only settings known to be safe go to root, read the way rclone reads them. Anything else is shown exactly and needs a typed 'I agree', and a changed value is asked about again. What makes rclone run a program here is never root's. The yes is kept in a file only root can change, as a hash, so nothing running as you can add one and no secret is stored.
- Existing root jobs: when a setting isn't allowed yet, nothing is installed and the earlier script and earlier copy go on running. The message names the setting, never its value, and says where it is asked: Setup Doctor > Rewrite All Job Files. Such a job counts as not rewritten, so the older-settings question comes back until you allow the setting or take it out.
- Left out of the list on purpose, so they are asked about: the cache backend's folders, unix_socket and kerberos_ccache. They are places on this computer root would write to or follow.
- An encrypted rclone config that can't be opened to look at it is refused, with how to store its password. Before, it passed unread and a plan's own password could open it later.
- OPENSSL_*, KRB5_CONFIG: accepted in a plan only when root alone can change the file or folder, because they can name code to load. The refusal says why; what is installed goes on running.
- An imported plan is switched to your own rclone config only when that config can go to root. Otherwise it keeps Backrest's, and your config isn't touched.

### Replication, tar, disks, WireGuard

- An extended partition can only be deleted. Format, Wipe, NUKE, a pool, Btrfs or a mirror on it are refused with no override, because writing to it destroys the list of every partition inside and the window could only show an empty 1 KB partition. People keep control: 'Delete Partition' takes it with everything in it (all named, typed confirmation, override when it holds the system), and each partition inside can be handled on its own. A mounted partition inside blocks the delete even when it is protected, as the partition table can't change under it.
- Where a tar archive's files belong is read from the archive: if the folder itself is in it, it was stored as one folder; if not, by full path. When it can't be told (two folders of the same name in the job, or an archive made by something else), the job's own layout today is used. A file put in a wrong, empty place can be put right; one written over somebody's live files can't.
- A tunnel is known by what it is (ip's types wireguard and tun), not only by its name: an imported tunnel is called after its file. So the networks of an OpenVPN or other tun tunnel no longer count as 'my local network' either, whatever its name. Names starting with tun or tap were already left out.
- The check for a folder that was swapped stays as strict as it was. Only the two leading slashes, which bash keeps and realpath doesn't, are treated as one.

### The restore script

- The restore script brings files again that it had begun itself (an exception to 'Nothing that's there is replaced or deleted', 2026-12-16). Why: a file was judged by its name, so one cut off half-way counted as there, its job was turned on, and a mirror could put it over the good copy. Only files changed while that restore ran are replaced. A file written after it is left alone and named. One only touched since is kept beside as *.before-restore-*. 'It's fine as it is' ends it.
- After a cut-off restore, tar and restic bring every file of that restore again. Borg and Kopia keep the ones that were finished, except those from the last two minutes. Why: tar and restic can give a file its date even when an error cut it short, so the date proves nothing. Given up: time on a second run.
- When the tool gave an error while bringing files back, the job stays paused even if everything looks there. 'It's fine as it is: turn it on' is still offered.
- An fstab line whose mount fails is taken out of /etc/fstab again, unless it can't stop a start (network, nofail, noauto, automount). No nofail is added to any line. Why: nofail also drops the waiting, so services and jobs could start before their disk is there. Running the script again offers the line again.
- A mergerfs pool is held back as a whole when one of its drives isn't connected. Why: step 6 would take the missing drive's files for lost and bring them back onto the other drives.
- The app asks, and doesn't block, when 'never replace' is chosen for a place where an earlier restore didn't finish. 'Replace the files that differ' comes first, and its label says that it also replaces files you changed since. 'Leave every file that's there' is second.

### Repository passwords

- Changing a repository's password is one shared function for both windows (the owner, 2026-12-16). Who else uses the repository (repo_key) or the password file is looked up first; the old file is copied beside itself, dated and private, and stays, root's too. If that copy can't be made, nothing is changed. A file another backup needs is never written over: this repository's jobs get their own file in restic-secrets. No setting.
- Restic: all changes now add the new password, test it, store it everywhere, and only then remove the old key. 'restic key passwd' is no longer used, because it takes the old password away before any job has the new one. The old key stays while any job or plan couldn't get the new password. As a result 'password only' and 'both: new key' in the key window now do the same thing; both choices were left in place.
- Borg and Kopia know only one password, so it changes in one go. Until every file has the new one it is kept in restic-secrets/new-password-…, which the Doctor names after a cut-off change.
- A password typed in an Edit or Add destination window for a file that also opens another backup goes into a file of the job's own, and this is said. If the old password can't be copied first, nothing is saved. An encrypted tar job gets its '.changed' note, so its next run accepts the new password.
- No SETTINGS_FORMAT change: the job files are the same (the fingerprint test passes).

### Root's plans and restores

- One gate for root's restic commands: the app's own root actions (browse, restore, repair, unlock, key change, sizes, drills) refuse a plan whose options, address or directly passed environment could make root run a program or read your files. No override, as when the plan is saved; the message names the setting and where to take it out. Only those things are checked, not names, folders or unused environment entries: an old imported plan must still give its files back.
- Root restoring into the original place: links that stand where the backup has folders or files are named, and the restore goes on after a typed yes. Not refused, because a folder you moved looks the same. Not restored as the folder's owner, because container data has several owners. What stays open: a link made while the restore runs; a private mount view would close that, and is a bigger change.
- Find a File, copying back as root from a ZFS or Btrfs snapshot: with a link on the way to the original place it stops and points to a separate folder, without an override.
- Root's logs (/var/log/backupmanager): readable by root and this one user only, like root's sync logs. No umask for the whole plan script, because that would change the files your own steps write.
- Command steps are logged by number, not by text or label (the label is made from the command), and handed over in the environment so `ps` doesn't show them.
- Bringing back a removed restic job or plan: refused only when another job goes on with the same backups. Borg, Kopia and tar keep the refusal for any shared repository, because their clean-up wasn't shown to stay within one job.
- A system mount whose entry names something other than a .service directly in /etc/systemd/system: the entry is dropped and no file is touched; the scan can't have written such an entry.
- The file history reads as root only files backupmanager itself writes as root (its scripts, system units, fstab, crypttab, Samba and NFS files) and their kept originals.
- An old imported plan may need ssh options for its login. Those that can't start a program (a key in /root or /etc, a port, keep-alive) are let through for browsing and restoring, in the app and the restore script; every other `sftp.args` is refused, and for a plan's own timed run all of them, as before.

### Config backups and passwords

- Config backup without passwords, one gate: a file is judged by what it is. In the settings folder only names on a list are let in; everything else stays out and is named. Why: each earlier leak came from a place nobody had listed. A new file or folder there must be put on the open list or among the secrets; a test fails until it is.
- Kept versions, crontab lines and .py plugins go in exactly as they are or not at all. Why: a version's name is its checksum, the restore script adds crontab lines next to existing ones, and a changed plugin might not load. Scripts, units, fstab and the settings are still cleaned in place, so a command missing its password should fail visibly instead of a step going missing silently.
- What the gate leaves out is named in the summary and the run's log but is not a warning: no alert every night, and the archive counts as whole for rotation. A plugin with a login used to be a warning on every run. Only unreadable settings (state.json) are still a warning.
- Rclone.conf and SSH keys have their own tick boxes and go in as they are when ticked. Before, a login inside an address in rclone.conf was cut out, which left that remote broken after a restore.
- Renaming a job does not carry a hand edit into the new script: it is kept as a copy and named, because the old text holds the old name in its paths.

### Health checks and alerts

- Disk health, the rule: a warning that was told stays open until the same disk, Btrfs filesystem or ZFS pool was checked again and passed. Asleep, unplugged, unreadable, not mounted or a missing tool is 'not checked': nothing is cleared, nothing is sent, no 'ok' check-in. Key: serial number; serial + WWN (else the port, else the device name) where two disks share a serial or have none; Btrfs by UUID, pools by name. Given up: the 30-day limit. A disk gone for good keeps the check-in from going back to 'ok' until it's forgotten.
- 'Forget this disk' also covers a Btrfs filesystem or ZFS pool that isn't connected, because the same rule would otherwise keep it open for ever. When it can't be told whether something is connected, nothing is offered. After the last open warning is forgotten, the next daily check sends the 'ok' check-in, so the monitor doesn't stay red.
- An alert names warnings still open on disks that weren't checked today, by model and serial instead of sdb, because that name may belong to another disk by now.
- Known limit: where two disks share both serial and WWN, they're told apart by the port. If they swap bays, the healthy one's pass ends the other's warning; the failing disk is then reported as new at its next check.
- A sync that waits for an answer isn't called overdue while its last run is recent and ended as held: its own reminder (weekly, daily or once) covers it. This narrows S7, 'overdue counts from the last good run'.
- Reports say 'all healthy' only when every job was looked at. With a paused sync, or a job that never ran or is switched off, they say 'no problem found'.

### Firewall, WireGuard, shares, SSH keys

- The order of ufw's rules (one rule instead of a fourth patch). ufw takes the first rule that fits, and adds new ones at the end. (1) One rule per port, protocol and sender: a new one replaces it. (2) What is about less (one sender, one port) stands above what is about more and includes it. (3) A ban stays above every allow and limit it touches, unless rule 2 says otherwise; limit counts as letting in. (4) A new ban goes above every allow and limit it touches. Where an allow would have to go above a narrower ban to work, nothing is changed and the page says what to do. If the rules can't be read, an allow or limit goes to the end and that is said. Used by Add Rule, Turn ufw on, shares and WireGuard. Existing rules are never reordered by themselves.
- Ufw_rule_cmds and its helpers moved from the firewall add-on to the core (src/lib/11_firewall.py), because shares and WireGuard need the order too and work without the firewall add-on.
- WireGuard deploy to a host whose tunnel runs: 'Restart it now with the new key' (default) or 'Not now' = nothing is installed there and the old key stays on both sides. If the new config doesn't start there, the old one is put back and started. If this computer can't take the new keys, no host is contacted. A running interface of that name that isn't from /etc/wireguard (NetworkManager's) is never taken down: another interface name is asked for.
- WireGuard tunnels with several servers: 'Everything' goes to the peer that already gets all traffic, remembered for later; the others keep their own networks with every choice. 'Keep it as it is' is always offered for such tunnels.
- The WireGuard kill switch blocks its users from the moment it is saved, also when the tunnel is down, as the form says. Before, a newly ticked one counted only after the tunnel's first start.
- Key setup never makes a key over an existing one. If you ask for a brand-new key under a name that is taken, it is refused with the reason, with no override: another name does the same without locking anyone out.
- SELinux: a shared folder that holds the home folder or keys isn't given Samba's label, because sshd is expected to refuse key logins then. For homes the switch samba_enable_home_dirs is used instead. What an earlier version labelled isn't undone by itself; the review and Stop Sharing show the two commands.
- A new shared folder belongs to the person sharing it (or the first named user), not to root. Several named users: the SMB review says who can only read, and how to use a group.

### Mounts, remotes and tools

- A mount service you made yourself (or a system one) is never rewritten by a rename, a moved folder, the Doctor or 'rewrite all'. The app names the file and says to change it by hand. Why: editing someone's hand-written unit can break it, and a second unit next to it took the first one's mount away. For existing users: after renaming a remote, such a mount needs one change by hand.
- Editing your own mount service in the form still makes one of ours in its place. Flags the app has no box for are carried over as they are, what can't be carried over is listed before you save, and your file is kept as .bak-backupmanager.
- Not carried over on purpose: --daemon (and -wait, -timeout) because systemd starts and watches the mount itself, --ask-password because nobody sees the question, --fast-list because it does nothing on a mount.
- In restic, Backrest, Borg and Kopia addresses only rclone:NAME: is an rclone remote. A bare b2:, s3: or nas: there belongs to the tool itself.
- Deleting a remote together with its jobs asks for sudo first when root runs one of those syncs. Without it nothing is deleted.
- A tool installed as a snap gets no update offer: its note already advises removing the snap, and the two would contradict each other.
- Finding a file no longer stops at 30 snapshots per folder. The 5-minute limit stays, and what wasn't searched is said.

### Containers and the rehearsal

- Two jobs that stop the same container: the last one starts it. Each running job writes NAME.held (its process and the containers it needs stopped) beside its .resume note; the one that ends first leaves the container to the other. Only within one side: root's jobs and your own still share nothing, as decided on 2026-12-12. Across that line, a container that ran again before the backup ended is logged and alerted. Given up: a counter shared by root's and your jobs, which would let one side hold up the other.
- A container that couldn't be started again stays noted and is tried at the job's next run; the Setup Doctor and the daily health check say it until then. Only containers: undo steps of virtual machines aren't repeated, because running them twice may not be safe. One that doesn't exist any more is said once. Nothing starts a container right after a reboot by itself: it's the next run, or you.
- A sync with steps, and every Backrest plan, runs once at a time from before its steps on. A second run started by hand ends with 'already running' (exit 4). A plan's timer run that finds one going ends quietly, and the third in a row alerts, as the other engines do.
- One recovery rehearsal at a time per computer (all share one network address). The monthly one waits up to 3 hours for another to end and up to 10 minutes for its VM to go, then says why it didn't run. Given up: an address for each rehearsal, because networks already defined on people's computers would have to be changed.
- A container page that loses its connection keeps showing the last lists, marked as from before, and never asks for the sudo password on its own timed refresh: only 🔄 Refresh or opening the page does.
- A rehearsal stack that holds only backup, sync or update tools counts as fine (left out on purpose). A service that should run but never got a container makes its stack a problem.
- Whether a database is ready is asked over TCP inside its container (the image's first-start server doesn't listen there). A database set up to listen on its socket only would be reported as not started.

### Power cuts: copies

- 'Done' means on the disk. `sync -f` writes out one filesystem; a sync without -f (coreutils before 8.24) writes out everything. From the documentation and kernel behaviour, not tested on real mounts: over NFS it also commits on the server, over SMB it only hands the data over. FUSE passes nothing on, so for mergerfs and the like every local disk is written out, and sshfs or rclone mounts are skipped. rsync's --fsync was not used: it flushes file by file and needs 3.2.4 on both ends.
- The limit is 25 minutes, under the watchdog's 30. Over it, the run is an error and the next one tries again. A disk that refuses data makes the next run compare by content even without a restart, because those files may be lost.
- A server that can't be asked (rsync only, no shell) gets a line in the log, never a failed run: existing jobs must not start failing for ever. rclone remotes are not flushed and their files are not looked at after a cut.
- One way, the source is the good side. If the files differ only by zeros in the source, the copy is left alone and it is said. If neither looks damaged, the source wins only when it was untouched since well before the run, or the old copy is kept aside; otherwise nothing is changed and it is said.
- Two-way, when nobody can tell which file is right: the sync stops with a question (hold 'cutoff'). Approving leaves both files as they are and syncs on. Looked at again once an hour at most.
- Two-way, an empty file with a new date may be somebody's own (a log that was emptied). It counts as damage only when it dates from right before the computer went off and `last -x` doesn't show a clean shutdown; with no cut-off run noted, only when `last -x` shows a crash. A file with a size and nothing but zeros always counts as damage.
- The note of a cut-off run stays when a job is removed, like '.bringing': the next run on the same folders must still look.
- Borg's damaged cache is renamed, not deleted, and only after a crash in Borg's cache code, never after one of Borg's own messages about a repository. The renamed folder can be large and is not cleaned up by itself.
- An empty or all-zero password check of encrypted tar archives is made again with the present password; one that can't be read still stops the backup.

### Power cuts: job files

- One way to put a file in place (2026-12-17): put_file for yours, root_install for root's. Beside its place, flushed, moved over the old one, the folder flushed. Reason: real power cuts left every script, unit and password file of the last 15 seconds empty, and systemd never runs an empty unit. Used for what a job, an alert, a login or a restore needs; not for logs, caches, run status and notes a job makes again.
- Each file is flushed by itself, not the whole disk once per save: `sync -f` also waits for a backup that is being written, which can take minutes. Cost: about 0.3 s for a save of yours and 0.1 s per root file on a slow hard disk. Exception: your own crontab, which only the crontab program can open, so its disk is flushed, for at most half a minute.
- The same content with the same rights is not written again, only flushed (an older version may have left it unflushed). Its date then stays, so a job that never ran counts as overdue from when its files last really changed.
- A job with an empty script, service or timer counts as overdue at once, also when its last backup is from yesterday: it will not run again. A job left out of the overdue check on purpose stays left out.
- Files that are gone are only reported at the start when this app wrote them on this computer (generated.json) and the job's schedule is on. Settings brought to a new computer don't set it off.
- An empty file is never kept as 'your version' of a hand-edited file and never remembered as ours.
- A unit masked by hand stays masked when one of your own jobs is saved (as before). Root's is still unmasked by a save (as before); the Doctor now tells how to unmask instead of offering a button that fails.
- Copies in Changed Files are not flushed one by one (cost); the one original kept beside a file is.

## How fixes are made and when a review is done (decided 2026-12-16)

The owner asked whether the reviews were fixing the same things again. Of the 252 findings of the line-by-line review, 118
were old mistakes found for the first time, 90 had been fixed before (48 in another place, 42 not completely), 26 were
made by an earlier patch and 18 came with a feature.

- **Chosen:** seven rules and a finish line, in `CLAUDE.md` under "Fixing and reviewing". A fix covers every place with the
  same cause; its history is looked up first; somebody else runs it; its reason is written down with it; tests can't
  reach the real computer; small batches; a rule becomes a test where it can.
- **Whose they are:** Claude's proposals, agreed by the owner. They're open to review, unlike the owner's own rules.

  | Rule | Why it was added |
  |---|---|
  | 1. Everywhere, not the spot | 90 of 252 findings had been fixed before |
  | 2. Look back first | 26 of 252 were made by an earlier patch (sharpens the owner's fix-loop rule of 2026-12-15) |
  | 3. Somebody else runs it | the checkers found 2 critical and 5 high mistakes in the first round's own patches |
  | 4. Reason with the fix | the first round's reasons weren't written down (repeats the owner's rule on decisions) |
  | 5. Never the real computer | a made-up alert and crash notices showed up on the owner's screen |
  | 6. Small batches | with 278 fixes merged at once it was hard to see what broke what |
  | 7. Rules into tests | Claude's remark that the owner made a rule; folding duplicates together is the owner's idea |
  | The finish line | every full pass finds something, so "nothing left" never comes |

- **Look at them again:** before the last batch of the second review's fixes, and before the next big release. Keep a rule
  that stopped something, replace it by its test where there is one, drop it when it only costs time.
- **Given up:** speed for each fix, and the idea that a review ends when nothing at all is found: every full pass finds
  something. A release waits for "nothing critical or high in the new changes", and what is left is listed.
- **For people using the app:** nothing changes by itself; fewer fixes that need a fix.

## The restore script looks at every folder before it turns a job on (decided 2026-12-16)

**Why:** the owner asked whether the restore had ever been tried with the script alone. It hadn't, only in pieces. It turned every timer on first and
offered the data after, knew nothing about syncs, and lost root's sync timers (the config backup never had them).

**The owner's rule:** look first whether a restore is needed at all, syncs included. Not needed: the job is turned on. Needed: the flow is reversed to bring
the files back, or the scripts are restored and the job is paused.

**What was chosen:**
- Backups are looked at before syncs: they hold permissions and links, most sync copies don't. Then a sync's other side, which may be newer.
- Nothing that's there is replaced or deleted. What a sync's newer copy replaces goes to `.backupmanager-kept`. "Every file back as it was" asks for "I agree".
- Every place a job writes to is compared, not only the first that answers. A mirror stays off until all of them were: its first run deletes there what
  isn't here. A backup goes on with a place missing, and that's said (it deletes nothing that way).
- A two-way sync that already ran on this computer is asked about when files are missing (its next run would delete them on the other side). On a new
  computer its first run never deletes, so it's just turned on.
- `--yes` never guesses: files missing without `--data`, files that only differ, archives made by another computer: paused.
- Root uses your rclone config only after rclone itself was asked what's in it, and nothing in it runs a program.
- rclone too old for two-way syncs (Ubuntu's, Debian's): the current one is offered from rclone.org, checked against its published checksum.

**For people who already use it:** the script beside the newest config backup is the new one from the next config backup on. Root's syncs on a timer are in
config backups made from this version on: make a new one after updating.

**Given up:** a file you deleted yourself since the last backup counts as missing too; nothing can tell the two apart.

## The microscope review: what was decided while fixing it (decided 2026-12-15)

- **A repository that opened once is never made again by a run.** Missing means "the disk isn't mounted", not "start
  afresh". Given up: someone who deletes a repository on purpose has to remove one small note; the alert names it.
- **Replication never uses `zfs receive -F`.** A copy that was changed there fails and is said, instead of being rolled back.
- **Keep 0 = keep everything, in every engine** (tar kept one, Kopia the newest). Existing jobs with 0 grow from now on;
  the forms ask for at least one. A full disk is said, a deleted backup can't be undone.
- **tar leaves out only its own archives** inside a folder it backs up, not the folder they're in: other files there are yours.
- **A source folder is treated like a destination (the owner's idea).** Away, or empty when it had files before: that folder is skipped,
  the others are backed up, and it's said. While one is skipped nothing old is thinned, so its last good copies stay. Given up: the
  repository grows until you connect the folder or say "take it out" / "it's meant to be empty".
- **Three alert defaults, the owner's choice, others under Advanced:** a warning that keeps coming back once a day; "alerts off" still says
  when a job has stopped running; a nearly full place only when it gets worse, and weekly.
- **Root's scripts never look at those choices.** Root passes every warning on; the delivery, which runs as you, applies them. A setting in your
  home folder is something root would otherwise read.
- **A remote path keeps its leading /.** On an SSH server it's another folder. Config backups keep their old rule (always without), so existing
  ones stay where they are. Given up: syncs an earlier edit already moved can't be recognised; the release notes ask people to look.
- **Erasing a partition offers to switch its fstab line off** (ticked), after the erase and only for what's really gone.
- **Keys are never shared anonymously**, whatever the network; over NFS for named machines only with "I understand".
- **A deploy never replaces a WireGuard config it didn't write**, and a second rest-server setup never loosens "append-only" for everyone
  unless that's ticked.
- **"From scratch" in the rehearsal only for repositories you can open yourself.** A Backrest plan's is opened by root; its files are restored
  here and copied in instead.
- **After a config restore, jobs made later stay in the list** (named), instead of running on unseen.
- **Config backups name the password files they don't hold** instead of taking them along: the restore's list of allowed places stays small.
- **Bringing files back comes first in every menu that also offers deleting them.**
- **Merging two syncs takes the more careful setting of each:** the longer keep time, the lower deletion limit. The other destination's kept
  copies may take more room; that's said before the merge.
- **A removed job that's brought back gets a new script from its settings**, never the old one. Changes made by hand in the old script are lost
  with it (a copy stays beside, as at every save).

## Ten review passes, 7 and 9: odd data, and two things at once (decided 2026-12-15)

- **Two windows save the settings: both sides' changes are kept.** Compared with what each window last read, item by item
  in the lists of jobs; where both changed the same thing, the one saving last counts. Given up: refusing a second window
  (the timers save settings too).
- **A damaged "keep" number means keep everything**, never the usual default: a guess would delete backups. A job that
  can't be used (no name, no address) is set aside in the settings and named by the Doctor, not dropped.
- **Two mirrors into one place: a typed warning, not a refusal.** Someone may empty one on purpose. Existing pairs are
  asked only when their places or mode change.
- **A two-way sync locks both sides**, in an order that depends only on their names, so two computers can't each hold one
  and wait for the other. Given up: a little time on a slow remote that is Path 1.
- **A job's own repository inside the folder it backs up is left out**, without asking: saving it has no use and doubles
  it every run. Existing jobs get this when their files are written again (settings format 43).
- **A destination that isn't a full path is refused only when it's new.** An existing one is named by the Doctor: changing
  it without asking could start an empty repository next to the real one.

## Past decisions looked at again: safe defaults, with the choice shown (decided 2026-12-15, built 2026-12-16)

An independent review went through the past decisions; the owner answered on the decisions page. The rule he set for
all of them: **the recommended choice is the default, and the user can pick another** — on the page where that backup or
sync is configured, behind an "Advanced" button at the bottom that the form makes people aware of, each choice with what
it costs.

| Question | Default | Other choices offered |
|---|---|---|
| Kept copies when a disk is nearly full (changes KI4) | low = under 10% AND under 50 GB free; room is made oldest first, the last 7 days stay, and it's said | as before (all cleared at once); never cleared early |
| When a mirror stops and asks | over 1,000 files, or more than half of them (from 20 files) | another number; only the number |
| restic, many files gone | that backup is held 30 days, can be released in the app; after 3 holds in a row it thins again and says so | held for good, with the button; as before |
| A waiting sync reminds you | every week, and in the weekly summary | every day; once |
| Kept copies on a server / cloud | 14 days; servers checked over SSH; the form says what it can cost | 7 days; off; no warning |
| Most files of a mirror changed at once | copied, with a warning | stop and ask; nothing |
| A job that has almost stopped moving | told after 30 minutes, never stopped | — (no setting asked for) |
| Waiting for a slow server | 30 minutes | the user's own choice |
| Temporary files in a sync | skipped, and said on the form | — |
| A new or changed command that root will run | shown, and asked about, before it's installed | — |

Built for the release after 2026.12.16.1 (settings format 44). Holds and kept copies made before it stay as they are.

Decided while building it:
- **"No limit" for the number of deletions means no limit by share either**, unless that's chosen too: people who said 0 meant it.
- **A mirror held for its deletions also says how many files would be replaced**, and one yes covers only what the window showed. A run you approved counts
  again: more changed meanwhile, it asks again.
- **"Most files changed" is said once**, then monthly while every run is like that (a folder of nightly dumps).
- **A real-time sync's reminder comes from the daily check**: it runs only when something changes.
- **What root agreed to run is remembered in root's own file**, never in your settings. Commands root ran before this count as agreed. Cancel saves nothing.
- **Hard links, ACLs and extended attributes (rsync -H -A -X, tar --acls --xattrs --sparse):** on for new jobs between Linux disks, off for existing jobs
  and wherever a share or a FAT stick is involved. Given up: rsync uses more memory on folders with millions of files.

## When fixes go round in circles: choose, or let the user choose (decided 2026-12-15)

The owner: when a fix breaks something else and the next one leads back to the first, stop. Write down what each way costs, then
either take the lesser of the two evils (the user's data first), or — when the right answer depends on someone's own setup — show
it as a setting where that backup, sync or remote host is configured, with a safe default and one plain sentence on what each
choice costs. A setting is for a real trade-off (how long to wait for a slow server, how long to keep copies), never a way
round fixing a bug. It adds to the earlier rule: fixes at the shared place, a 4th regression in one area goes to the owner.

## A sync waits up to 30 minutes for a server's answer (decided 2026-12-15)

rclone's `--timeout` is also how long it waits for the answer after an upload. Ours was 1 minute (rclone's own default:
5). A server that first puts a big file together — measured on a user's Seafile: about 75 s for 9 GB, 4–5 minutes for
20–25 GB — was cut off, and the whole file sent again and again. 5 minutes would still be too short for the biggest, so
30. The cost: a server that hangs without closing the connection is noticed later (a dead one still at once:
`--contimeout` 30 s and the system's own checks). Fixed during the freeze: it stopped a sync from ever finishing.
Existing jobs get it with the rewrite for settings format 41.

## Round 7 of the review: what was decided while fixing it (decided 2026-12-15)

- **bm-alert.py and bm-checkin.sh go back into config backups** (round 6 had left all of bin/ out): a restore with
  the kit alone must still send alerts and check-ins — "never depend on backupmanager to restore". backupmanager.py's
  copy and everything else in bin/ stay out; the app writes its own bm-alert.py over an older one at its next start.
  The risk weighed: an archive could bring back a changed helper — but an archive's units already name what runs.
- **A password change keeps the old key** whenever any job or plan on the repository couldn't get the new one (said,
  with what to do) — a locked-out job is worse than an old key left valid.
- **Kopia's repository folder is made only when you add the destination**, never when job files are written again: a
  rewrite with the disk unplugged must never put a repository on the internal disk.
- **The emptied check for imported Backrest plans** runs on the real folders only when every folder of the plan maps
  to one that's there; otherwise no check — never a hold on a guess (the owner's main system runs such plans).
- **Drill and check logs are kept 400 days** (the scorecard needs the last drill for 90).
- **A sync's kept-folder tag includes this computer's name** (`uname -n`, not machine-id: a reinstall or restore
  usually keeps the name, so its old kept copies stay its own).
- **WireGuard re-deploy keeps the host's tunnel address**: both keys listed, the old one last (WireGuard gives an
  address to the last peer naming it) until the new one is confirmed.
  Not confirmed (a lost connection): the host is asked which key it installed; no answer — the address stays with the
  key that worked, never a guess.
- **Fixes are committed only after the WHOLE suite ran** — a selection of tests let a crash of every SSH key page in.
- **An add-on's core_min never goes down** between builds (the last committed index is the floor).
- **What a config restore may put in ordinary folders** (the owner, after my recommendation): SSH keys only when the
  file really is one, 🗂 file history only as its own files (index.json, v/<version>), neither ever runnable. Normal
  backups come back as before; a key in a form the app doesn't know is listed as refused and can be copied by hand.
- **After round 7 the code is frozen until the weekly release** (the owner agreed): one narrow review of round 7's
  changes, a trial on the test VM, then only serious fixes — several of round 7's findings came from round 6's fixes.

## A plan backed up from a ZFS snapshot stays a root plan (decided 2026-12-15)

A read-only permissions check (as the user, nothing changed) of a real imported plan found it almost ready to run as
the user: one root-only cache folder and a root-owned dump folder in the way. But the plan has 📸 (back up from a ZFS
snapshot) on, which only root can do: it's what keeps a photo library and the database dump taken just before it
from the same moment. The owner chose to leave it as a root plan. What it means: Convert keeps refusing 📸 plans (no
change); for such a plan, staying root is the safer default — the snapshot outweighs not needing root.

## Job scripts stay self-contained: no shared script library (decided 2026-12-15)

Weighed: splitting the generated scripts into one shared bash library plus thin per-job scripts. The owner agreed
with the recommendation not to.

- **What it would have bought:** shorter job scripts, a fix reaching every job without rewriting files, one copy of
  the shared bash to check. Little of that is new: the shared code already lives once, in the app's Python, and is
  written into each script; a fix that old scripts need raises `SETTINGS_FORMAT`, which rewrites every job file
  (a file that fails is a ⚠️ note); ShellCheck already checks every script the app writes.
- **What it would have cost:** a script that can't be read, copied to a rescue machine and run on its own (against
  "guide, don't own"); one bad library update breaking every job at once, scheduled ones included, where a rewrite
  fails file by file and says which; version mismatches between old scripts and a new library; a second root-owned
  copy for sealed root jobs; one file every job — root's too — runs code from, a high-value target.
- **What it means:** each job script keeps everything it needs. If scripts get hard to read, the answer is clearer
  section headers and comments in the generated text, not a library. Revisit only if the format rewrite stops being
  enough.

## Coding practices: what the research changed, and what it didn't (decided 2026-12-15)

The owner asked for research on coding practices in general, in Python and in bash, applied here. Sources: Google's
Shell Style Guide, Greg's Wiki BashFAQ/105 (`set -e`), the Fedora defensive-coding guide, DataCamp's coding
practices guide, Ruff/mypy guidance. Measured against the code first (Ruff 0.17.7, ShellCheck 0.11 at warning level),
then weighed:

- **Already followed, now guarded by tests:** one place for each rule (DRY — the fix-loop rule), plain scripts
  (KISS), the feature budget (YAGNI), tests for every fix, pinned tools, secrets never in code or argv, input
  checked where it's used. New: `tests/test_code_rules.py` runs Ruff's bug-finding rules (bare except, mutable
  defaults, return in finally, shell=True, eval, requests without timeout… — none in the code today); ShellCheck now
  also fails on the warnings that are bugs in a backup script (`rm -rf "$X/"` with X empty, a `cd` that fails and goes
  on, trap quoting, unquoted arrays — none today). Style rules stay off on purpose: generated scripts have deliberate
  constants and split flag lists, and a formatter over 66,000 lines would bury every real change in a diff.
- **Checked and kept as is:** Ruff's "loop variable in a closure" hits (24) are all used before the loop moves on;
  the fixed-looking `/tmp` names carry random tokens; the unquoted expansions ShellCheck lists are flag lists and
  numbers meant to split.
- **Not adopted: `set -e` / "strict mode" in generated scripts.** The style guides that recommend it disagree with
  BashFAQ/105: `set -e` is skipped inside `if`, `&&`, `||` and functions called from them, and changes between bash
  versions. A backup script must decide on every exit code (rsync 23/24, restic 3, a held run) — the scripts check each
  one by hand and use `pipefail` where a pipe's failure matters. Adding `set -e` now would make some failures exit
  silently half-way (no alert, no log line).
- **The three larger clean-ups (the owner: "go with your recommendation", 2026-12-15):**
  - *Long functions:* only the button dispatcher was split (886 → 228 lines; its tail became six page handlers,
    `_handle_log_button` … `_handle_settings_button`, tried in the old order; every `return` that ended a button now
    says True so the next handler isn't tried). The other long ones stay: `compose` is the page layout, and
    `br_script`, `generate_restic_backup_files`, `_tar_script_body`, `doctor_checks`, `dr_files` are mostly the text
    of a script or a list of checks — splitting them moves text around for no safety gain, and the job fingerprint
    would flag every slip. `test_app_methods_stay_readable` keeps app methods under 300 lines from now on.
  - *Errors kept quiet:* not all 98 changed — a screen refresh that fails is redrawn a second later, and logging those
    would bury the useful lines. The 15 that hide a missing check, alert, copy or update (the activity log of a save,
    location crumbs, a hand-edit copy, the Doctor's marker and encryption-header checks, "what uses this dataset /
    host", update fetches, metrics) now call `debug_swallowed(where)`: in 🐞 debug mode the error goes into the
    (redacted) debug log; otherwise nothing changes. The Discord sender now says why a message didn't go (never with
    the webhook in it): the "Test" button said "sent" even when it failed.
  - *Type checking:* mypy was run once over the whole app (1,134 messages). Nearly all come from settings kept as
    plain dicts; among the rest was ONE real bug — `_inside()` was defined twice in the shared namespace, and the
    second (scorecard) copy silently replaced the first for every page: it read "/a/b" as outside "/a/b/" and an
    empty folder as holding everything. Now one copy with both rules right; the Backrest importer's own `_int_or`
    (same name as the core's, so it replaced it while the add-on was on) is gone, and a Textual method name
    (`anchor`) is no longer overwritten by the menu. Not adopted as a test: 1,100 messages of noise to annotate for
    no other finding. What it found is now a cheap test instead: `test_no_name_is_defined_twice` (the core and every
    built add-on — they share one namespace). mypy can be run by hand again before a big refactor.

## Logs rotate, kept copies have fixed rules, root's files are judged by root (decided 2026-12-15)

The owner: logs must not fill a user's disk and should rotate; kept copies must really be deleted, with an opt-out;
and stop fix loops. Details in [REVIEW-2026-12-15.md](REVIEW-2026-12-15.md) (round 5).
- **Logs:** every job's own logs (backups, syncs, root's Backrest plans, checks, drills) 60 days and the newest 200,
  by one shared helper in every script; the syncs' day log stops taking full detail past 20 MB and all sync logs stay
  under 200 MB; what no script reaches (copy logs, logs of removed jobs, the app's update copies) is tidied in the
  background at start-up; half-written dumps go after a day. Given up: very old logs — 60 days covers a month's
  problems, and the activity log keeps the history of changes.
- **Kept copies:** seven fixed rules (KI1–KI7: only what the sync would delete or replace; on Path 2's own disk, never
  home; deleted after the job's days, also after failed runs and when switched off; nothing kept below 10% free;
  never the cause of a failed run; never written by root into a folder that isn't root's alone; per-job 7/14/30/off).
  A finding that breaks a rule is a bug; one no rule covers goes to the owner; a rule breaking again on a new kind of
  storage switches keeping off there instead of a new design.
- **Root's files:** whether root may use a file directly (an rclone.conf at every run) is decided by root itself (sudo)
  in one place; with no sudo at hand root uses its own copy; a copy root has is kept when its source goes away. "Always
  a copy" was not taken: OAuth remotes that rotate their refresh token (OneDrive) would break on a native Backrest that
  shares /root's config. This area changed three times in one day — a fourth regression goes to the owner as a choice.
- **The owner's answers to the two open questions:** (1) the folders "apply the deletion" / "bring them back" make
  inside a two-way job's sides (`deleted-<date>`, `replaced-<date>`) follow the kept-copy rules automatically —
  cleared after the job's days (also when keeping is off: the next day), and at once on a disk with less than 10%
  free; (2) the safest option: with keeping off, a two-way job still keeps the copies a baseline rebuild or a forced
  "every file changed" run settles — the riskiest moment — and clears them at the next run (never on a disk below
  10% free).
- **Two loops ended by the owner's choice (round 6, the 4th regression in each):** (1) root's files — the strict
  rule: any link on the way to a file root would use, or a file that's missing, means root's own copy (a native
  Backrest's real /root/.config/rclone/rclone.conf is still used directly); a key file a config names that's missing
  or refused is rewritten or refused, never left pointing into a home folder; command lines (`ssh =`) in a config
  going to root are checked like Backrest's options. Given up: a config reached through a link no longer shares token
  refreshes with root (a rotating OAuth token there may need the job saved again). (2) Moving a Docker stack to Podman
  that isn't running is refused — "start it under Docker first, so the move can be checked". A stack that is partly
  down (a finished one-time step) still moves: what runs now must run under Podman.
- **Kept copies nothing clears any more are offered for deletion (the owner, round 6):** removing a sync job, or
  changing its destination (or mode), leaves its `.backupmanager-kept` folders with no run to clear them. The app
  offers to delete them — their size shown, typed "I agree"; declined, they stay and the app says where (also in the
  activity log). Dated folders of one-way and copy jobs now carry the job's tag, as two-way ones do, so two jobs into
  one Path 2 never clear each other's; folders made before tags are still cleared by the job's days.
- **The "source emptied" check has no exceptions (round 6, the C1 loop):** it ran only when a deletion limit was set,
  only when its count worked, and not for sources over SSH — each gap let a mirror empty Path 2. Now the count runs
  for every mirror; a count that fails or is stopped holds the run ("couldn't count — nothing was synced"); "0 = no
  limit" means no number limit, never no check; an SSH source is listed over SSH. Rclone's leave-alone list is one
  constant (`RCLONE_BUILTIN_EXCLUDES`) for the run, its preview and every check the app makes of a side. Backups'
  check skips the same leftovers (editor locks, temp files) and the job's plain excludes — counting too little only
  means one run keeps every old backup. Backrest plans got the check too.
- **A sync mode that can't run as saved becomes "copy", never a mirror** (two-way with several destinations, an
  unknown mode): copying never deletes; said in the activity log. Before, it became a mirror, which deletes on Path 2.
- **Add-ons changed since the last release get the new app as their oldest supported version** — the build compares
  each add-on with what the last release pinned, not with the last commit (round 6: built between releases, they
  kept .254 and older apps would have taken code that needs the new one).
- **A config backup never carries the program's own files** (`bin/`, `official-plugins/`, `modules/`, `venv/`):
  an older copy put back there is code the timers run. The app and the kit each keep the list; a test keeps them
  equal. **"Without passwords" cleans every text value** (a login up to the last `@`, `?token=` and similar), not a
  list of fields — the third leak came from a field nobody had listed; on the same computer the app puts them back.
  The standalone kit warns that it can't, and keeps this computer's update trust as the app does.
- **Anonymous shares never act as root:** a root-owned folder's guests (Samba) and clients (NFS) act as nobody.
- **Importing job files was removed (the owner, round 6):** it broke four times in one day (C3, V2, W7, then a job
  file's script path deleting any file, and Wake-on-LAN steps running commands) — a file from another computer could
  make this one run, write or delete what it said. An allow-list of the editor's own fields was weighed; removal was
  chosen (the feature budget: fewer things to keep safe). Exporting a job's settings stays, without passwords — to
  read, or to set the job up by hand elsewhere.
- **Fixes go into the shared place** every caller passes through (an imported job checked like the editor's; the
  same-drive check inside the disk-write step builder; one exclude list for a run and its preview; one "source
  emptied" check for every engine) — six repeats in round 5 came from fixes made at one caller.

## One-way and copy syncs keep what they delete or replace (decided 2026-12-15)

The owner agreed to the changes suggested after the review. The worst findings (C1, C2) ended with a mirror deleting
Path 2; any future bug of that kind would too. So what a one-way or copy run deletes or overwrites in Path 2 is moved
(rclone `--backup-dir`, rsync `--backup --backup-dir`) into `.backupmanager-kept/<date>` **inside** Path 2 — a folder
every sync leaves alone — and dated folders past the job's days are cleared (also after a failed run).
- **Inside, not beside** (as two-way jobs keep theirs): the first version kept them beside Path 2, and a review of it
  showed that fails — an rsync mirror to a server folder whose parent is root's failed every run, an rclone mirror to
  a bucket's root failed every run, and a drive mounted at Path 2 had its kept files copied onto the parent's disk
  (`/`, or your home folder). Inside is always the same disk and as writable as the sync itself is.
- **14 days by default**; the job's editor offers 7, 14, 30 or off. Given up: space — a folder whose big files change
  every run (a VM disk, a database) keeps a copy per run for that long; the editor and the help say so, and off turns
  it off for such a job.
- A storage that can't move files on its own keeps nothing (said in the log); a kept folder that's there but isn't
  this run's own (a link, someone else's) keeps nothing; a run that fails because of the kept folder runs again
  without it.
- **Existing syncs get it** with the same one-time rewrite of job files (settings format 41).

Also from the same suggestions: ShellCheck (errors only) on every generated script in the tests, and a test that every
download is checked before use (the restore kit no longer suggests `curl … | sudo bash` for rclone). Kopia was already
installed in CI's real-run job; what was missing was a test for its emptied-source case — added, and it fails on the
old code.

## The full review of 2026-12-15: what was decided while fixing it (decided 2026-12-15)

Every finding and fix is in [REVIEW-2026-12-15.md](REVIEW-2026-12-15.md). The calls that weren't obvious:
- **Releases stay weekly (the owner)** unless a flaw is major; these fixes are committed locally until then. The two
  sync findings (a mirror deleting Path 2) were offered to the owner as reasons to release early.
- **A plan's saved settings that name the plan script's own variables are left out of root's copy, not refused.**
  Refusing was safer on paper, but an imported plan with such a name would never be written again — the owner's main
  system runs plans imported by an early release. Variables programs read settings from (TMPDIR, XDG_*) stay allowed.
- **A Borg repository append-only on this computer is 🟡, not ✅.** `borg config` only works there, and this computer
  can switch it back or delete the folder: it slows a mistake, it doesn't stop ransomware.
- **A sync's destinations are a list** (`dests`, written by the editor, filled in once for older settings when they
  load), next to `dest`, the same joined for everything that only shows it. First the comma was refused (the quick
  fix); the owner then asked for the list. Given up: nothing — but `sync_dests()` uses the list only while it still
  matches `dest`, so code that changes `dest` alone is read the old way and never syncs to a stale list. Extra
  destinations in the editor are separated by commas, or by `;` when one has a comma in its name.
- **Kopia, source empty: that run keeps every snapshot** (keep-latest set high, put back on the next run) rather than
  skipping the snapshot — the run still says the folders are empty, and nothing is pushed out. Not run with real Kopia
  yet (not installed on the test machine).
- **Settings format 41**, so the script fixes reach existing jobs (their files are written again once).
- **Downloads installed as root are checked first:** rest-server against SHA-256s pinned in the code (checked against
  the release's SHA256SUMS and GitHub's digests); the rehearsal's Ubuntu image against Ubuntu's SHA256SUMS.

## Versions carry the real release date (decided 2026-12-15)

The owner asked for the format projects use. Checked against what installed copies do (they can't be changed after
the fact): they turn a version into numbers compared left to right, and show update notes only for changelog headings
shaped `YYYY.MM.DD.N`.
- **Semantic versions (`1.0.0`) ruled out:** every installed copy would see 1 < 2026 and never update again; a bridge
  release would still strand anyone who skipped it.
- **Date only (`2026.12.15`):** offered as newer, but the update notes would be empty. **Unpadded (`2026.12.9.1`):**
  seen as older than `.10.254`.
- **Chosen:** the same four-part shape with the real release date and that day's count (`2026.12.15.1`). It is calendar
  versioning, which tools that release often use; it says when a version came out, and every existing copy handles it.
  The date had stayed `2026.12.10` by habit, not by a decision. A test checks each new version is a real date and newer
  than the one before.
- **For people using the app:** nothing to do; 2026.12.15.1 is offered as an ordinary update.

## Root job scripts in a config backup without a password: rebuilt, not missing (decided 2026-12-15)

A scheduled config backup runs as you; root's job scripts (`/usr/local/lib/backupmanager`, mode 0700 — kept root-only)
can't be read without a password, so every nightly run reported them as left out. Options weighed: make them readable
(changes the root jobs' design, and only fixes new installs); store the password (never); or treat them as what they
are — made from the settings. **Chosen:** with the settings in the archive, an unreadable script backupmanager wrote
for a root job is listed in the manifest as `rebuilt`, the run is ✅, and a restore (in the app or the bash kit) says
which ones and runs/points to 🔄 Rewrite All Job Files. Given up: a script root runs that you edited by hand isn't in a
password-less backup (run it once by hand to include it). The rewrite also brings back the disk-health check when only
its timer was restored.

## Versions are tags only; no GitHub pre-releases (decided 2026-12-15)

The owner asked for this. Publishing every version as a GitHub pre-release (from 2026-12-14) notified everyone watching
the repository's releases. A git tag alone notifies nobody. So the CI pre-release workflow was removed: each version
is tagged as before and shows under the repository's Tags with its source. Milestones the owner names are still full
releases (`tools/milestone-release.py`; 2026.12.10.254 was the first).
- **Given up:** a downloadable `backupmanager.py` attached to every version (the tag's source still has it).
- **For people using the app:** nothing changes. ⬆ Check for Updates reads the repository, not GitHub Releases.

## Add-ons have their own versions; every app version a pre-release; fewer, batched app versions (decided 2026-12-14)

**Status:** shipped in 2026.12.10.254.

The owner: "the main body of the app changes when the core of it is changed but the plugins get their own version
history", and to slow down releases on GitHub — "a single version release like before but label those as
pre-releases".

- **Why every add-on change used to mean an app release:** the app pins each add-on's SHA-256 — the trust anchor (an
  add-on runs with your rights; some do root steps through sudo). Those pins are now the **baseline** a version was
  released with, refreshed by `tools/build.py` only when `APP_VERSION` changes.
- **Newer add-ons need the same protection:** a newer one is accepted only from the repository's `modules/index.json`
  (version, SHA-256, the oldest app it works with) when you take it in ⬆ Check for Updates — and with a trusted
  signing key, only if the index and the file are in the signed `SHA256SUMS` of the same commit. A checkout's own
  index next to the script counts like the script itself; the downloaded modules folder's never does.
- **Compatibility:** built add-ons run inside the main script and call its functions, so each version names the
  oldest app it works with (`core_min`); one needing a newer app isn't offered.
- **The build guards it:** an add-on whose file changed without a raised version in `modules/versions.json` stops the
  build.
- **GitHub:** (superseded 2026-12-15: tags only, see above) CI published every version tag as a pre-release; milestones are promoted to full releases
  (`tools/milestone-release.py`). Checked: GitHub notifies release watchers about pre-releases too — so app versions
  are **batched** (a finished feature or a day's fixes, not one per fix), and add-on fixes make no release at all.
- **Cost:** combinations — the tests run the newest app with the newest add-ons; an add-on's `core_min` must be
  honest.

## Drive encryption stays as it is (decided 2026-12-14)

The owner asked whether the storage pages should offer disk encryption. What exists: the disk-tools add-on's guided
layout makes an encrypted (LUKS2) data disk; the Disks page unlocks one and backs up its header; new ZFS pools can use
ZFS encryption. Proposed and **declined by the owner** ("let it be"): LUKS in the core Format, unlock-at-boot for
an encrypted backup drive (a key file + crypttab `nofail`), and a security-check note for plain copies (syncs, tar) on
an unencrypted removable drive. Never proposed: encrypting the system disk in place (an install-time choice).

Why it can wait: restic, Borg and Kopia backups are encrypted already — a stolen drive of them shows nothing; only
mirror / two-way syncs and plain tar archives on a drive are readable. Look at this again if someone asks for
offsite drive rotation with syncs.

Also from the question before it (rclone config passwords): the security check's note on an unencrypted rclone.conf
said "Malware that copies it gets your cloud logins", as if encrypting stopped that. With the password stored for
jobs that run on their own, it doesn't — reworded: encryption protects copies that leave the computer; being readable
only by you is what matters on it.

## The first-backup guide backs up apps, databases and VMs too (decided 2026-12-14)

**Status:** shipped in 2026.12.10.253 (the owner: "go ahead with everything else", after the tool-first guide).

- **Inside "what", not a new front door:** the tool stays step 1 (the owner's choice); "What kind of thing?" adds an
  app, a database or a VM next to folders. Each becomes a preset — what's backed up, the steps before each backup,
  what's left out — exactly the path a plugin's preset (Immich) takes, so where / when / password / proof are shared.
- **Built on what exists:** running compose apps (`dr_host_stacks`), database detection with the user to dump as
  (`detect_databases`), the dump and VM steps, the VM page's rules (block devices can't be file-backed).
- **Named volumes are said, not followed:** their folder is root's; backing it up needs a root job or a move to a
  folder — the Docker page has both. A dump makes a database restorable; its live files are left out.

## Syncs show their progress like backups (decided 2026-12-14)

**Status:** shipped in 2026.12.10.252 (the owner asked for it while a long sync ran on their server; saved for later,
then "go ahead").

- **Running syncs join ⚡ Running now and 📈 progress:** systemd's running `rclone-sync-*` units (yours and root's),
  plus syncs ▶ started in this window (not units — kept in the app while they run).
- **Numbers from rclone's own stats while it runs** (every sync already runs with `--rc` on a local port with a
  per-run login in its environment, readable only by its own user). The log isn't used: rclone writes into a
  temporary file that's added to the log when the run ends.
- **Not done, and said instead of a bar:** rsync (no live progress without changing every sync script and its log
  size) and root syncs (their stats login is root's; reading it would need sudo every two seconds). Both could get a
  progress file written by the script later — a job-file change, so a settings-format bump; not worth it until asked.

## The first-backup guide starts with the tool (decided 2026-12-14)

**Status:** shipped in 2026.12.10.251.

The owner: "what if each backup option was a choice to enable" — the guide was bloated by choosing the tool in the
middle (which tool suits which place, borg missing on the server, a plugin's excludes, installing halfway through).

- **The tool is step 1:** restic first and recommended; Borg, Kopia and tar each say they turn their plugin on. The
  cost — a newcomer is asked something they can't judge yet — is met by "recommended" and restic being the default.
- **Then the guide is that tool's:** "where" lists only the places the tool can use (FB_ENGINE_FOR), so nothing is
  offered and then refused; what a tool needs at a place (borg on the server, rclone, gpg) is checked right after it.
- **The proof at the end works for every tool** (the drill code handles all four).
- A plugin's preset keeps restic and starts at "where" (its excludes are full paths).

## Restic is the one backup tool for new jobs; Borg, Kopia and tar become an add-on (decided 2026-12-14)

**Status:** shipped in 2026.12.10.250.

The owner agreed with the recommendation: every safety feature was built four times (skipped-files report, watchdog,
drills, job-file fingerprints, real-run tests) — once per tool. Restic is the one new jobs are made with (the guide
already recommends it; Backrest plans are restic too).

- **Existing Borg, Kopia and tar jobs keep working, untouched:** their scripts and timers are plain files that don't
  need the app; their pages, editing, restores and drills stay. Nobody's data is stranded.
- **Making a new one** (and the guide offering them) moves into a "More backup tools" add-on, off by default and kept
  on for anyone who already has such a job.
- Restoring from any of the four stays core: a recovery may happen on a fresh computer with only the app.
- **What "add-on" means here:** the plugins (pages) are grouped as 📦 More backup tools, off unless used, never
  switched on just because the program is installed, and the guide offers them only when on. The code stays built
  in: restores, drills and the Doctor share it across all four tools, and a recovery must work offline — moving it
  out would risk existing jobs for little gain. No new features for them (the feature freeze).

## The first-backup guide ends with a restore (decided 2026-12-14)

**Status:** shipped in 2026.12.10.250.

"Am I protected?" answered on day one: the guide's recommended last step runs the first backup, restores 3 of its
files into a temporary folder and compares them with the originals (the restore drill's own code), and writes the
drill log the Scorecard reads. Restic jobs only (the tool new jobs use); the other tools keep "run it now".

## Storage limits you set; sizes measured daily (decided 2026-12-14)

The owner: keep a sensor on source and destination sizes, estimate the space left on cloud storage, and let people set
storage limits on storage like Backblaze.

- **A limit belongs to a place, not a job:** a bucket (`b2:<bucket>`, `s3:<host>/<bucket>`), an rclone remote, another
  computer. Several jobs in one bucket share it; used = the sum of their measured sizes (a job with two destinations
  counts its size at each — about the same). Never a login in the key (`rest:` addresses can carry a password).
- **Where the provider reports its size too** (rclone about: Drive, OneDrive…), the smaller free space counts.
- **A warning, never a stop:** stopping backups to save money would trade the user's data for a bill. Only the
  provider's own cap can stop the bill; the dialog says where (B2: Caps & Alerts).
- **Provider units:** limits are shown and typed 1000-based (TB, GB), as providers bill. Shown 1024-based, "2 TB" came
  back as "1.8 TB" and, saved again, shrank the limit (found in testing).
- **Measured daily, by the health check as you:** restic and Kopia (index reads; on B2 a few class B/C requests a day —
  never a bucket listing, which the "space checks" decision of 2026-12-10 ruled out), tar on a local disk, and the
  sources (30 s each). Not Borg (its info takes a lock a running backup would wait for) and not root's plans (they need
  sudo): those stay on 📏. A limit turns the daily check on by itself.
- **From the review:** the check writes `measured.json`, never the settings file (a save from its copy, loaded up to
  an hour earlier, would undo a job added meanwhile); loading takes the newest measurement of each. `restic --no-lock
  stats` (a lock held while it reads could make a running backup's prune give up); the repository's own login file
  and the stored rclone password, never a prompt; 5 minutes per repository, 20 in all, after the other alerts; each
  repository counted once; an alert is marked sent only when it was.

## No prices at all; restore times stay (decided 2026-12-14)

The 💰 Costs & Restore Times window (from before the 2026-12-10 "no prices" decision) still had a built-in price
list. The owner: "dump the price list all together". Gone: the list, the prices you could type in (removed from
settings the next time the download speed is saved), the monthly totals. Kept: how long a full restore takes at your
download speed (only your own numbers) and a line that cloud storage may charge for downloads.

**Also decided with it (the owner agreed to the order 2026-12-14):** a lint check in the tests (pyflakes, errors only)
→ .248; limits you set on cloud storage (B2 and other pay-per-use storage reports no size) → .249; then the first-backup guide ending with a real restore of one file; then the
decision on one recommended backup tool for new jobs.

## Containers write files as you: by default where the image is made for it, user: by choice (decided 2026-12-14)

The queue's last item ("containers as your user"), in the Docker / Podman add-on (the owner: "this will be part of
the docker plugin right?" — yes: that's where containers are made, and it's off for people without containers).

- **Chosen:** new containers and stacks default to "files are yours" only by ways tested to work: PUID/PGID for
  LinuxServer and hotio images; Podman `userns_mode: keep-id` for an image with its own user, and keep-id +
  `user: "0:0"` + PUID/PGID for LinuxServer images (tested: PUID alone gave sub-id files; keep-id alone or PUID=0
  broke the app). Rootless Podman/Docker with a plain image needs nothing (root inside = you).
- **Not the default:** `user: "uid:gid"` for any other image — the official nginx won't start that way (tested).
  It's a choice in ➕ Run a new container, a commented line in ➕ New stack, and a 🪄 fix in the compose check.
- **Existing containers are explained, not changed:** 🧑 Make the files it writes yours shows the compose lines and
  the one-time chown (`sudo chown -R` for Docker; `podman unshare chown -R 0:0` for rootless) — shown, never run.
  The converter that would change them (old owners saved, typed confirmation) stays a possible later step.
- **Databases** are left as they are: their own user is on purpose; they're backed up with a dump step.
- **A Docker → Podman converter — shipped as the Docker / Podman add-on's version 3** (the owner asked about it,
  then "go ahead with everything else"; the first add-on-only release, no new backupmanager). Built the careful way
  recommended below: one stack, checks first, the plan agreed to, an undo script before anything changes, the Docker
  copy stopped with restart 'no' and kept, rolled back if Podman can't start it. Only `podman-compose` — never
  `podman compose`, which may hand the work to Docker's own compose tool and so to the Docker daemon (found in a real
  run). It doesn't make backups safer, and a
  half-done move (two copies on one folder, a live database copied) is how data gets lost: images, volumes,
  networks, restart after reboot (Podman needs podman-restart or Quadlet units), ports below 1024 and the Docker
  socket all differ. If wanted later: one stack at a time, checks first, the Docker copy kept until removed by you.

## Home shows three things: get a file back, set up a backup, am I protected? (decided 2026-12-14)

**Status:** shipped in 2026.12.10.246 — the last step of the trim.

### What was chosen

- **Three buttons**, in this order: ♻️ Get a File Back (what people come for under stress: first), 🚀 Set Up a Backup,
  🛟 Am I Protected? (the Recovery Scorecard, until now only a menu path).
- **What stays listed under them:** backup health and sync jobs — they *are* the short answer to "am I protected?";
  "Running now" only while something runs (so a runaway job can still be stopped from Home).
- **Moved off Home:** the mounts and remotes tables (their own pages show the same, and the remotes table made a
  network check of every remote every 5 minutes just for Home) and the 🔔 Notifications button (menu).
- Kept: the label's scorecard summary (🔴/🟡 counts) now points at the 🛟 button below.

### What it means for existing users

Nothing they set up changes; three things they glanced at on Home are one level deeper (≡ Menu), as the trim asked.

---

## Partitioning and secure wipe: an add-on, but what a recovery needs stays built in (decided 2026-12-14)

**Status:** shipped in 2026.12.10.245.

The trim listed "partitioning + secure wipe" as an add-on. In 2026.12.10.119 the disk tools had stayed core for a
reason that still holds: replacing a failed disk means preparing the new one *before* restoring, often on a rescue
machine running a copied backupmanager.py, perhaps offline, where an add-on can't be downloaded.

### What was chosen (the owner picked the split)

- **Add-on (`disktools`):** new partition tables, adding and deleting partitions, guided partitioning, 🧨 Wipe and
  ☢ NUKE.
- **Built in:** 🧹 Format, the 🖥 partition editor (`cfdisk` / `parted`, standard tools), 💿 the bootable USB, new ZFS
  pools and Btrfs filesystems, every read-only view. A new disk can still be prepared (the editor, then Format)
  from the one file.
- Rejected: moving everything (offline recovery onto a new disk would need the add-on installed beforehand) and
  keeping everything (against the trim).
- **The buttons stay** and offer the add-on; the row menu shows one "🧩 add-on" entry in place of the five tools.
  Hiding them was rejected: the page's ≡ Actions menu is built once, and a button that explains itself is easier to
  find. A new zvol without the add-on is offered a plain format of the whole volume.
- **Existing setups:** nothing records having used these tools, so the add-on is off for everyone, with a one-time
  note at the next start.

---

## The remote health monitor is its own add-on; its SSH tab stays, offering it (decided 2026-12-14)

**Status:** shipped in 2026.12.10.244.

The trim listed the remote health monitor as an add-on. It was a tab of the SSH plugin (core: remote logins protect
backups), so it became its own plugin, `health`, with the module `remotehealth`.

### What was chosen

- **Moved:** the live probe (`HEALTH_PROBE`, `fetch_health`, its parser) and the page's methods. **Stayed core:** the
  look at your other computers' backup timers (`fetch_fleet`, used by the recovery scorecard) and the list of hosts
  (`_health_all_hosts`, which the scorecard uses too).
- **The tab stays on the SSH page** even when the add-on is off; opening it offers to turn it on. Hiding the tab was
  rejected: the SSH page builds its tab bar once, and a tab that comes and goes with a plugin is harder to find than
  one that explains itself. It's already one level deeper than the menu, as the trim asks.
- **Existing setups:** hosts opted in → kept on, file fetched, a note (the same rule as the Backrest importer). None →
  off.
- No timer or service is involved (it only polls while its page is open), so nothing can stop silently.

---

## The uptime monitor is an add-on; its timer never downloads, and is never silent when it can't run (decided 2026-12-14)

**Status:** shipped in 2026.12.10.243.

The trim made the uptime monitor an add-on. It's the first add-on with a timer that runs on its own (every minute), so
it's the first time a scheduled run depends on a module file.

### What was chosen

- **The split:** what *runs* moved into `modules/uptime.py` (the checks, their timer, the status web server and its
  actions); what's *read* stayed core: the saved monitors and their last results, the health report,
  `backupmanager status`, the status data, hiding logins in addresses, and the backup-size alerts. So "am I
  protected?" never depends on the add-on.
- **The timer loads the add-on's file from this computer**, checked against this version's fingerprint, and never
  downloads it (the owner's rule for this add-on). The self-updater already keeps installed add-on files in step.
- **A run that can't load it is never silent:** `--watch` first hands on root's 📮 outbox notes (it used to deliver
  them too), then — once the file has been missing for 20 minutes (right after an update the app fetches it at its
  next start; alerting at once would worry everyone who updates) — alerts once a day through the normal channels;
  the Doctor shows a ❌ row while monitors are on, checking the file the timer itself uses. The status web service
  exits cleanly instead (its unit restarts on failure every 15 s, for ever) and the app restarts it when the file
  arrives. Turning the page off keeps the file in `modules_enabled` while monitors or the status page run, so
  updates keep it in step; a job-file rewrite that can't reach the add-on leaves a ⚠️ note (format not stamped). Rejected: downloading at run time (the rule), or failing quietly (a monitor that stops
  without saying so is worse than none).
- **The gap this covers:** an update from .242 or older swaps the timer's copy of the script at once but can't know
  to fetch a file that didn't exist before. Until the app is opened once, the checks are paused, and you're told.
- **Existing setups, once:** used (monitors or the status page on) → kept on, file fetched, with a note; its page
  stays off if you'd turned it off. Never used → out of the menu. New setups choose in 🚀 Guided Setup.

### What it means for existing users

People with monitors see one note at the next start, and their checks carry on. Turning the page off later leaves the
timer and its file alone (as for every plugin), so monitors keep running.

---

## The practice lab is retired: its VMs removed on request, its folder only listed (decided 2026-12-14)

**Status:** shipped in 2026.12.10.242.

The trim retired the practice lab. Retiring must never leave running pieces behind, but the lab's leftovers are
whole virtual machines and a folder the user picked, so neither is removed silently.

### What was chosen

- **VMs and network:** a ⚠️ Setup Doctor row while any are there; its fix runs the lab's own `lab-down.sh --all`
  (or the same `virsh` destroy/undefine/net-destroy commands, visible in the terminal) after a typed "I agree".
- **Only the lab's exact names** (lab-main, lab-nas, lab-cloud, lab-desktop, network `bmlab`). A pattern like
  `lab-*` was rejected: a user's own VM called `lab-web` would have lost its disks (`--remove-all-storage`).
- **The folder is never deleted for you:** it's a place the user chose and may have put things in; the Doctor lists
  it with the `rm -r` command to run by hand.
- **`backupmanager-lab` / `--lab`** prints that the lab was retired and exits, rather than disappearing silently.
- The recovery rehearsal stays in the `vmlab` add-on (it shares the cloud-image and VM-storage code).
- Passwords: the "lab password inside a lab VM" shortcut went with the lab; new passwords are always random.

### What it means for existing users

Anyone who never built the lab sees nothing. Anyone who did gets one Doctor row until the VMs are gone; their
backups and jobs are unaffected (lab VMs were never backup targets).

---

## Syncs root runs get ProtectHome= (decided 2026-12-14)

**Status:** shipped in 2026.12.10.240.

Root syncs were already sealed (nothing of yours runs or is read unguarded), but nothing stopped a root sync's
service from seeing the home folders at all. systemd's `ProtectHome=` adds that wall, chosen per sync so it never
breaks one or makes it delete anything (a review of the first draft found both): `yes` (home folders, `/root` and
`/run/user` hidden; `HOME` in `/var/lib/backupmanager/root-sync`) only for a one-way / copy sync between folders on this
computer, none in or holding a home folder, with no before-sync steps — a mirror of `/` that saw `/home` empty would
have deleted its copy at the destination; `read-only` for any other one-way / copy sync that writes nothing into a home
folder (all visible, so nothing looks empty; root's own ssh keys and settings still read); unchanged for two-way syncs
(their saved listings live under root's home) and for anything that writes into a home folder, a before-sync step's
dump folder included. `/home` that is a link (`/var/home` on Fedora Silverblue) is recognised both ways. Tested in a VM with real rclone (mirror, bisync) and rsync.
## Files a backup can't read: never silent, a report of what and why, then a way to read them (decided 2026-12-14)

**Status:** the warning level, the skipped-files report and its attachment shipped in 2026.12.10.234 for restic,
Borg, Kopia and tar jobs (plus the file-history fix below). 2026.12.10.235: the same for imported Backrest plans (root,
the report travels with the 📮 outbox note), the config backup and before-backup steps, and the 🔍 permissions check
(below). Order of the rest, owner-approved 2026-12-14: Backrest "convert" (check first) → a check of a stack's compose
file → the read-any-file job last.

**The read-any-file job: shelved (owner, 2026-12-14), and dropped for the config backup (2026-12-23: see "The nightly config backup holds the imported plans' passwords from a copy of your own").** Weighed again after the rest shipped: most data is in home
folders (a normal job reads it); Docker set up the recommended way (PUID/PGID, folders made by you, bind mounts) writes
readable files; the owner's own main plan turned out readable as him but for one cache folder; the root-owned leftovers
have better fixes the 🔍 check already explains (`chown` once, PUID / `user:`, a dump step for databases — a live
database's files aren't a reliable backup even with full access — bind mounts instead of named volumes). Imported
Backrest plans keep running as sealed root jobs and read everything; a plan the convert can't turn into a job that
runs as you simply stays a plan. The tested design (system job as you, only `CAP_DAC_READ_SEARCH`, root-owned script,
`ProtectHome=yes`, nothing it runs taken from your home folder — 10/10 in a VM) stays here, and if real demand shows,
the first step would rather be "a backup that runs as root" from the plan engine (📸, dumps and SFTP included). Why
not now: it adds a second privileged job type to keep safe for a small group of users — too much complication for
what the app is for.

### Background

Every regular job runs as you. A file only root may read (common: Docker containers running as root write their
folders as root) is skipped by restic, Borg, Kopia and tar: the backup is made without it. Tested on Ubuntu 24.04 with
restic 0.16.4: a root-only folder isn't in the snapshot at all, not even its name. The app counted that run as ✅:
the "N files couldn't be read" note travelled inside the green "completed" alert, which people who switch success
alerts off never see, and the job tables had no state between "worked" and "failed". An audit of every engine found
the same pattern in several places (the config backup, file history, before-backup steps, syncs' built-in skips).

### Decided

- **A run that made its backup but left something out is "⚠️ completed with warnings"**: its own warning alert
  (warnings still arrive when success alerts are off), "… with warnings" in its log, and ⚠️ in the job tables, the
  Home health list and the health report. A run that left nothing out is ✅ as before.
- **A report of what wasn't backed up and why** (the owner's request): one text file per run that skipped something,
  in `~/scripts/logs/skipped/` (only you can read the folder: file names can be private). It sorts each item by
  reason in plain words (only another user can read it, with its owner and permissions; the disk couldn't read it; a
  folder you picked isn't there; it changed or vanished during the run), with what to do about each. It's attached
  to the ⚠️ alert on Discord, email, ntfy (where the server takes attachments) and Apprise, and listed under
  Logs › 📄 Skipped Files.
- **Reports clean themselves up:** a job keeps its newest 5, none older than 30 days, and all of a job's reports go
  as soon as a run of that job skips nothing (the problem is fixed). Removing the job removes them too.
- **Only a report is ever attached:** a plain file named like one, in a folder called `skipped` (or root's outbox) —
  never another file, whatever an alert asks for. Over ~7 MB it's cut, with a line saying where the whole list is.
- **File history never takes an unreadable file for a new one.** A file that's there but couldn't be read (a
  root-only file without cached sudo) used to be recorded as "made by backupmanager", so "put the original back"
  would have deleted it. It's now left unrecorded.

### For root-owned files (the order of work, after real tests in a throw-away VM)

| Way | Result |
|---|---|
| sudo from a scheduled job (you're in the sudo group) | doesn't work: it needs your password |
| a sealed root job | reads everything, but root may also write and delete anywhere |
| **a system job that runs as you with "read any file" (`CAP_DAC_READ_SEARCH`)** — planned | read everything; couldn't write, delete or restore over root's files; you can't change, start or borrow it; `ProtectHome=yes` keeps it out of your home folder. restic's own docs prefer this way |
| `setcap` on restic | refused: any user (even one outside the sudo group) could read `/etc/shadow` with it |
| ACLs | refused: files a database creates as private (mode 600) still can't be read |

New containers are better run as you (`user:`, PUID/PGID, Podman's `keep-id`): tested, their files come out yours.
"Rootless" alone doesn't do it: an image that switches to its own user writes files as a sub-uid neither you nor
root owns. A converter for existing containers is a possible later add-on: one container at a time, old owners saved
first so it can be undone, typed confirmation.

### The 🔍 permissions check: before a run, not only after (owner, 2026-12-14)

A backup needs to read each file and open (`x`) each folder, every folder on the way from `/` too; a sync also needs to
write on its other side (both sides for a two-way sync). After a job is saved, and on demand from its menu, the app asks
the kernel (`find -readable / -executable / -writable`: ACLs and every group count) **as the job runs**, through
`systemd-run --user`: a group you were added to reaches your background services only after they restart, so the app's
own window can see more than your timer. Each item is explained by the rule Linux used (owner first, then group, then
everyone else: it never takes the best of the three, so a file you own with `---rwx---` is closed to you) and the fix
that fits. It never suggests joining the `docker` group to read files: that group can do anything root can.

### Containers: what makes files root's (tested, 2026-12-14)

Sonarr and Prowlarr (LinuxServer) and hotio's Sonarr with PUID/PGID 1000 wrote nothing as root in their folders. Root's
files came from around them: Docker making a folder that didn't exist (`-v`, Compose's short syntax, and the long one
unless `create_host_path: false`); a plain `docker exec`; containers without PUID or `user:`; named volumes (in a
folder only root may open). A database's folder (its own user, mode 700) is the real exception: those are backed up
through a dump, not as files.

### The last quiet gaps from the audit (2026.12.10.239)

- **Syncs** that can't read a file already failed visibly (rclone exit 1, rsync 23), but said "not allowed to read or
  write there" and listed nothing. They now get the same 📄 report as backups (written at every failed run, attached
  when the alert goes out, cleared by a clean run). Found in a real test: an rclone mirror then also deletes nothing at
  the destination ("not deleting files as there were IO errors"), so the alert says that too.
- **The stuck-job watchdog now covers Borg, Kopia and tar jobs** (it was restic, syncs, plans and replication). Safe
  there: Borg waits for a lock 10 minutes at most, and a waiting program isn't a stuck one. Proven on a hung
  compressor in a real tar job.
- **Syncthing's API key never leaves this computer:** the app only asks Syncthing at an address this computer holds
  (a GUI address that moved or a name DNS points elsewhere is skipped), with one time limit for the whole check.

- **Syncthing** never told the app about files it couldn't sync. Its page and the Doctor now read each folder's
  errors from Syncthing's own REST API on this computer (its key from its own settings, sent in a header, never
  shown): ⚠️ on the folder, and what didn't sync, and why, from its menu. Checked against a real Syncthing.
- **Proxmox Backup Server** jobs: `proxmox-backup-client` never crosses into another filesystem by itself (its docs:
  "does not automatically include mount points"), so a disk mounted inside a chosen folder was skipped without a
  word. Local disks inside the folders are now passed with `--include-dev`, as restic backs them up; network and
  cloud mounts stay out, and the log says which.

### The 🔍 check names the container (2026.12.10.238; replaces the separate compose-file check)

Instead of a separate page that reads compose files, the 🔍 check looks at the running containers (`docker` /
`podman inspect`, only where you can run them without sudo) when something can't be read: a file inside a folder a
container mounts is explained by that container — it runs as root (no PUID, no `user:`), its PUID isn't you, it
keeps the data in a named volume, or its PUID is you and the file still isn't (the image ignores PUID, or a plain
`docker exec` made it) — with the setting that fixes it. Why not read compose files: they don't say what really runs
(images that ignore PUID, Dockhand's case), and reading them needs to know where each stack lives; the running
container is the truth, and the check already has the file that's wrong. Folders Docker would make as root on the
next `compose up` aren't predicted; once made, the check and the run's report catch them.

### Imported Backrest plans: check first, then the least power that works (owner, 2026-12-14)

"Convert to a regular job" runs the permissions check on the plan's folders as you. Everything readable: it becomes a
normal job that runs as you (no root, no sealed copies; folders under your home are simply read). A few root-owned
folders: the report names them, and you fix them once (`chown`, typed confirmation) or keep the plan running as root
for now. Database folders: left out, a dump step instead. Same repository, password and history either way, nothing
uploaded again; plans that aren't converted keep running exactly as before. The read-any-file job stays planned, for
data that has to stay root's (`/etc`, named volumes), and comes last.

**Added 2026-12-14 (my call, after reading the owner's own plan):** a job running as you can't back up from a ZFS
snapshot (📸): taking and mounting one needs root. Converting a plan that uses 📸 would trade one-moment backups for
live files, a step down for data like Immich's. So: (1) folders can be **added to an imported plan directly** (✏️ Edit ›
➕ Added folders, 2026.12.10.236): it keeps root, 📸 and the pinned view; each added folder goes to every destination
after the plan's own folders, which stay untouched (their history continues); only in a plan that reads the real
folders (🔁), where each folder is pinned and read behind root's own layer; and every run continues from the plan's
newest snapshot (`--parent`), so adding a folder reads only that folder, not the rest again (tested: 1 file new, 1
unchanged). (2) "Convert" refuses — with the reason and what to do instead — when the plan would lose something (📸,
access the destination only grants root).

**Shipped in 2026.12.10.237:** 🔄 Convert to a Normal Job. Normal restic jobs gained what a plan needs to carry on
unchanged: a host name per destination (Backrest's, so restic's own parent pick and the retention filter see one
history), hourly and "keep the last N" retention, and "keep everything" (a plan without rules becomes keep-last
unlimited — never "keep none"). The old snapshots get the app's tag (`restic tag --add backupmanager`), so retention
groups old and new together; a repository where that fails keeps its old snapshots untouched (they still restore).
Every destination is opened as you, with the plan's own password and settings, before anything changes. The plan is
switched off, not removed: the way back.

### What it means for you

- Jobs whose runs skip files now say so with ⚠️ and a list, where they used to show ✅. Nothing changes for jobs that
  read everything.
- Existing jobs are asked once to have their files rewritten (settings format 34), as with every change to the
  scripts.
- The reports hold file names; they stay in your own folder and go only to your own alert channels.

## Source folders keep their real paths in backups; a moved folder is handled, not translated (decided 2026-12-13)

**Status:** decided. The moved-folder handling is planned (built with the Backrest conversion).

### Background

The question: should restic and Borg see `/folder1/folder2/folder3/sourcefolder` as just `/sourcefolder`, so a moved
folder or a rebuilt computer carries on as if nothing changed? A first answer said yes; weighing it again against a
real test and what the app already does turned it around.

### Options weighed

| | Keep real paths + handle moves (chosen) | Translate every source to a short name |
|---|---|---|
| Retention after a move | already one history: it groups by host and tags, not paths | the same |
| First run after a move | normal, once the script names the last snapshot (`--parent`) | normal |
| Privacy of folder names in the repository | full paths stored | restic still stores the full path in each snapshot (tested): only Borg would hide it |
| Restore without the app | paths are where the files belong | needs a name-to-path map |
| Same-named sources (`/a/photos`, `/b/photos`) | no issue | must be renamed apart |
| Extra code on every backup | small (find the last snapshot) | excludes, "skip other drives" and 📸 must all translate |
| Browsing across a move | two paths in the history | one path |

### What it means

- Backups keep recording each folder's real path, so a restore with plain restic or Borg puts files where they belong.
- When a job's folder moves, the script will point restic at that job's last snapshot (found by its tag), so the move
  costs no more than a normal run; the app notes the old path in the job and the crumbs.
- Root jobs that need other names keep the existing mount view (imported Backrest real-folder plans keep their
  container names); the Backrest conversion reuses it as it is.

### When to look at this again

If seeing two paths in the history after a move confuses people in practice.

---

## A lock left by a run that was cut off is removed on its own (decided 2026-12-13)

**Status:** shipped in 2026.12.10.228 (settings format 31); a lock from before this boot no longer waits for another
user's restic to finish in 2026.12.10.230 (settings format 32).

### Background

Restic locks a repository while it works. A run killed by a power cut, a restart or a lost network leaves its lock
behind. The VM power-cut test (2026-12-13) showed what followed: your own backups waited 10 minutes at every run, and
Backrest plans failed to remove old snapshots at every run, so their repositories kept growing. Plans only removed
leftover locks with "always unlock" on; your own jobs only when no restic at all ran on the computer, and after a
restart every timer starts at once, so that was never true.

### Options weighed

| | Check each lock (chosen) | Only when no restic runs here | "Always unlock" for everyone |
|---|---|---|---|
| After a power cut | removed at the next run | skipped: every timer starts at once | removed |
| A run still going, here or elsewhere | never touched | never touched | another user's run can be taken for stale (restic can't signal its process) |
| Another computer's lock | never touched | never touched | removed when older than 30 minutes |

### What it means

- A lock is counted as left over only when it was made on this computer and: it's over 30 minutes old (a run still
  going renews its lock every 5 minutes), or its process is no longer a running restic and it was made before this
  restart, or no restic runs on this computer at all. A restic in a container shows other process numbers, so while
  any restic runs, a lock from after this restart is left alone. Only when **every** lock there passes does the run
  call `restic unlock`, which removes stale locks only.
- Never while another user's restic that started in the last 2 minutes runs (restic can't signal it and would count
  its lock as stale; one running longer already holds its own lock, which is seen and left alone), and nothing when
  the system hides other users' processes (`hidepid`). (2026.12.10.230: after a power cut root's plans start together
  with your jobs; a flat "never while another user's restic runs" made your clean-up wait 10 minutes.)
- Never a lock whose process is still a running restic, whatever the clock says, and never one renewed in the last
  ~6 minutes (a second computer with the same name sharing the repository may still be using it). The list of locks
  must be the same right before the unlock.
- Turning on "always unlock" still works as before (restic's own rule).
- Left: a second or so between the check and the unlock in which another user's restic could start on the same
  repository. Sharing one repository between your jobs and root's is rare, and that run would simply start again.
- Needs `python3` on the computer to read the locks; without it, nothing is removed (as before).

### When to look at this again

If restic gains its own "remove locks from before this boot" option.

---

## Scheduled syncs run on systemd timers, not cron (decided 2026-12-13)

**Status:** shipped in 2026.12.10.229. Not done yet: `ProtectHome=` for root syncs (below).

### Background

Every backup the app sets up already runs on a systemd timer with `Persistent=true`. That covers restic backups,
imported Backrest plans, replication, snapshot schedules, restore drills and disk health. Scheduled **syncs** were the
exception: they were cron lines, either in your own crontab or in root's.

A power-cut and network-drop test in throw-away virtual machines made the difference clear. When the power was off at
the time a job was due:

- a timer job ran its missed run once the computer was back on;
- a cron job skipped its missed run without any notice, and its status could stay on "running" after the reboot.

### Options weighed

1. **Keep cron.** Fix its gaps one by one: a catch-up check at boot, and a status cleanup at boot.
2. **Offer both** and let each person choose for each sync.
3. **Timers only for new syncs** (chosen).

| | Timers only | Both | Cron |
|---|---|---|---|
| A run missed during a power cut happens later | yes | only if a timer was picked | no |
| A second run can't start while one is still going | systemd prevents it | cron relies on the script's lock | script's lock only |
| Status after a reboot is right | yes | needs a separate fix for cron | needs a separate fix |
| Logs | journal (`journalctl --user -u …`) | split | cron mail / log file |
| Root syncs kept out of your home folder by systemd itself (`ProtectHome=`) | yes, when the sync doesn't read your folders | only for timers | no |
| Needs a cron daemon (minimal Fedora and Arch installs don't come with one) | no | yes | yes |
| Paths to test and keep safe | one | two, in every sync feature, test, Doctor row and the VM test | one |
| Runs while you're logged out, without "linger" | no (see below) | cron does | yes |

Cron's only real advantage is the last row. In practice it rarely matters: desktop users are logged in when their
syncs run, and people running a server have admin rights, so they can turn linger on. It wasn't worth a second path in
everything that touches syncs, and cron's missing catch-up after a power cut would stay. Choosing cron is also
something most people can't judge well when they set up a sync.

### What it means

- **New scheduled syncs:** each one is a systemd service plus a timer. User syncs use your own systemd instance
  (`~/.config/systemd/user/`); root syncs use system units. They're still plain files you can read, change and run
  without the app, so nothing changes about "guide, don't own".
- **Your schedule is kept.** A cron schedule is converted to systemd's `OnCalendar` form. The app shows the result
  before saving, and `systemd-analyze calendar` checks it.
- **Existing cron syncs are not moved automatically.** They keep running exactly as before. The Doctor shows an ℹ️
  "move this sync to a timer" offer for each one, and the move happens only when you choose it. The move installs the
  timer first and removes the cron line only after the timer is in place; if a step fails, the sync stays on cron and a
  ⚠️ note says why. Doing it in one step is what keeps a sync from running twice, once from cron and once from the
  timer.
- **Cron syncs that remain** still get the fix that shows "interrupted" instead of "running" after a reboot.
- **Linger:** a user's systemd timers run only while that user is logged in, unless lingering is on
  (`loginctl enable-linger`). When you save a scheduled sync and linger is off, the app says so plainly and shows the
  command. The Doctor keeps warning about it. A run missed while you were logged out happens at your next login,
  because of `Persistent=true`.
- **Root syncs** don't need linger. Root jobs stay sealed as before. Planned, not in 2026.12.10.229: where the sync
  doesn't read your folders, `ProtectHome=` would make systemd itself keep it out of home folders, on top of the
  script's own checks. It also hides `/root`, so every place a root sync uses has to be checked first.
- **A schedule systemd can't write the same way** ("the 1st of the month or Mondays": cron runs when either matches)
  stays on cron, and saving it says so.
- **Restoring a config backup** sets each sync up the way it was saved: cron syncs stay on cron, and the Doctor
  offers the move.
- **Later:** once no saved syncs depend on cron, a cleanup release can remove the remaining cron code, the same way
  the bridge-1 release ended the old patching code.
- **Cron is no longer needed** for new setups, so the app stops installing it for them.
- **Backups don't change.** They stay on timers only. A missed backup is a gap in your protection, so catching up after
  a power cut matters even more there. A cron option for backups would add a second path without making them safer.

### When to look at this again

If a real setup turns up where linger can't be turned on and syncs have to run without a login, the first answer is
a root sync (system timer). Cron would come back only if that doesn't fit, and then as a clearly marked advanced
choice, not as the default.

---

## A stuck job is noticed by its lack of progress, never by a fixed time limit (decided 2026-12-13)

**Status:** shipped in 2026.12.10.231 for your own restic backups, imported Backrest plans, syncs and replication.
Not yet for Borg, Kopia and tar backups.

### Background

A job can hang: a network share stops answering, an SSH connection dies without closing, a disk stops responding.
A hung run keeps its lock, so every later run of that job is skipped until someone notices. Borg and rsync already
notice a dead connection within about 3 minutes (2026.12.10.162), but other steps can still hang.

The common fix is a fixed time limit on the whole run, for example systemd's `TimeoutStartSec=12h` (the Linux tools
reference in `docs/LINUX_TOOLS.md` suggests that). But the first copy of a big folder can take days: tens of
terabytes over a home internet line.

### Options weighed

| | Watch for progress (chosen) | Fixed time limit |
|---|---|---|
| A long first copy (tens of TB) | keeps running while it makes progress | killed half-way, and again at every run |
| A run that hangs | stopped once nothing has moved for a while | stopped, but only when the limit runs out |
| Picking a number | how long "no progress" may last | how long the biggest job could ever take: nobody knows |

### What it means

- A job that is still copying is never stopped for taking long.
- **Progress** is anything the job's working programs read (files, pipes and network replies alike), any CPU they
  use, or a new step starting, as the kernel counts it (`/proc/<pid>/io` rchar, `/proc/<pid>/stat`). It works the same
  for every tool, with no need to understand each one's output. Writes don't count: a hung restic or rclone keeps
  printing progress lines and ssh keeps sending keepalives (found in the review, measured with real restic and
  rclone). Only the working programs are judged: never the script's own shells, its log's `tee`, or lock and timer
  waits (`flock`, `sleep`), so waiting for another job's lock is never stuck. Unverified so far: that every upload
  phase reads or computes something within 30 minutes; a real run that's stopped while working would show it.
- **Stuck** = nothing at all moved for 30 minutes. A transfer that's alive keeps reading and writing even when it's
  slow, so a long first copy is never touched. The 30 minutes is longer than restic's own 10-minute wait for a lock.
  `BM_WATCHDOG_MIN` in the job's environment changes it; 0 turns it off.
- **Then** only the stuck program is stopped (TERM, then KILL a minute later if it's still the same process). The
  script itself carries on, reports the step as failed and alerts as usual, so the next run starts afresh instead of
  being blocked by the hung one's lock. A Backrest destination that ends any unusual way counts as failed. The power-cut test
  showed restic, rclone one-way, rsync and ZFS replication all cope with being cut off mid-run.
- **Also counted as stuck:** a pre-backup step silent for 30 minutes (a database dump blocked on a lock, a scrub
  that waits) and a restore that hangs for 30 minutes (what it already wrote stays in the target folder). Stopping
  those is safe; the job reports it.
- **Not seen (it then does nothing, the safe side):** the script's own shell stuck on a dead network mount, or a
  process that left the job's process tree.
- **Only a message, never stopped,** for two-way syncs and Btrfs replication: being cut off mid-run hasn't been
  proven safe for them yet. The log and the failure alert say it's stuck; you stop it by hand.
- Chosen over a log-line check (a tool can be silent for hours while working) and over per-tool progress output
  (each tool's format differs and changes between versions).
- The same idea already guides the preview a new mirror runs before it's saved (2026.12.10.223): it lost its
  10-minute limit and got a ⏹ Cancel button instead.

### When to look at this again

When Borg, Kopia and tar get it (their scripts are next), and if a real job is ever stopped while it was working:
the 30 minutes then needs to be longer, or that tool's quiet phase needs to count as progress.

---

## Backrest import: Backrest's data comes in, your choices stay (decided 2026-12-13)

**Status:** shipped in 2026.12.10.226 and 2026.12.10.227.

### Background

People import their Backrest plans, then change them here: a schedule, retention, a merge with other plans. Later
they may import again (Backrest's address or login changed). A re-import used to be able to make a second job on
the same repository, or undo what had been changed here.

### Options weighed

1. **Replace the job with Backrest's version.** Simple, but it throws away your choices, and a different retention
   rule could thin more history at once.
2. **Refuse a plan that's already here.** Safe, but then a changed repository address or login can't be brought in.
3. **Update in place** (chosen): only where the data lives and how to reach it is refreshed (repository address,
   login, folders). Schedule, retention, timer on/off, alerts, excludes, checks, merges, pre-backup steps, drills,
   limits and 📸 stay as set here.

### What it means

- A re-import never thins more history and never stops a running timer. Where Backrest's schedule, retention or
  excludes differ, a note says so; yours are kept.
- A plan that was merged into another job is seen as "already here" and isn't offered again.
- The old job is replaced only once the new one is installed; if that fails, the old files are put back.
- **Merging onto a faster schedule:** "keep the last N" covers less time when a job runs more often. The merge
  preview says so and gives the number that keeps the same history. When a Backrest schedule is converted and runs
  more often than before, "keep the last N" is raised so the same stretch of time is kept (2026.12.10.226).
- **Backrest still running:** the Doctor notes when Backrest itself runs on this computer, because two tools thinning
  one repository each keep only part of the history.
- **Cache folders** (`--exclude-caches`, as Backrest does) only for newly imported plans. Plans imported earlier are
  left as they are, so their backups don't change without a word.

### When to look at this again

When the importer moves into an add-on (see "The Backrest importer becomes an add-on" below).

---

## A two-way sync holds when many files change on one side (decided 2026-12-13)

**Status:** shipped in 2026.12.10.225 (settings format 29).

### Background

Ransomware doesn't delete files; it rewrites them. rclone's own stop in a two-way sync fired only when *every*
file changed, or many were deleted. A folder partly encrypted went straight to every other computer. What was
overwritten there was kept aside for 30 days, but the damage still spread.

### Options weighed

| | Hold the run (chosen) | Warn after the run |
|---|---|---|
| Damage on the other computers | none until you decide | already copied |
| Cost when you changed many files on purpose | one look and one approval | none |
| Undo | approve once, or bring the files back from the other side | by hand from the kept copies |

### What it means

- Each folder a two-way sync covers is compared with its list of the day. When more than 30% of the files it
  already had changed or were deleted (in a folder of at least 20 files), the run is held, nothing changes, and
  you get one alert.
- You decide in the app: approve it once, or bring the files back from the other side (whatever is replaced there
  is moved into a hidden kept folder, never destroyed).
- Comparing with the *day's* list also catches encryption spread over many small live runs; the day's list isn't
  renewed while many files are changed, so slow encryption can't become "normal" a day at a time.
- New files don't count, small folders never hold, and a listing that fails never triggers it.
- The share can be changed (`sync_change_hold_pct`), and 0 turns it off.
- Bring-back for syncs root runs is by hand for now.

### When to look at this again

If people often hit it on purpose (big reorganisations), look at the threshold before looking at removing it.

---

## Syncs check the other side first and stay out of the way (decided 2026-12-12)

**Status:** shipped in 2026.12.10.224 (settings format 28).

### Background

A real test against a Seafile server and several WebDAV servers showed that some places keep neither file times
nor checksums. A sync there can only compare sizes, so an edit that keeps a file's size is never noticed. Other
problems only showed after a run that looked fine: a WebDAV proxy that breaks every rename, or a disk that filled
up.

### What it means

- **Places that can only compare sizes ("blind" remotes)** are found for real when a sync is new or its places or
  mode change. A one-way sync gets a note (fine for photos and films, not for documents). A two-way sync must turn on
  "compare files by checksum" or agree by typing, because an edit there could be lost silently.
- **A WebDAV place where a test file can't be moved** is reported before saving. The test file goes into
  `.backupmanager-kept/` and is always removed.
- **An almost-full disk is skipped, not filled.** A sync into a folder on this computer with less than 2 GB or 0.5%
  free doesn't start that run; its status and an alert (at most once a day) say why, and it tries again next time.
  A sync that fills a disk leaves half-written files, and a full system disk stops the whole computer.
- **Lower priority, but not "idle".** Syncs run with lower CPU priority, and lower disk priority where the disk's
  scheduler supports it (many SSDs and NVMe drives don't use one). The "idle" class was left out on purpose: a busy
  disk could starve the sync for hours.
- **A speed limit for each sync** (MB/s, optional, empty = none) leaves room on a slow upload line.

### When to look at this again

If someone needs a different free-space floor, it can become a setting; the default stays.

---

## Jobs on the same folder: a write lock and a note, not a forced gap (decided 2026-12-12)

**Status:** shipped in 2026.12.10.223 (settings format 27).

### Background

A mirror and a copy into the same folder, or a two-way sync and another job on its folder, could write at the
same moment and overwrite each other's files part-way.

### Options weighed

| | Write lock + note (chosen) | Force a gap (for example 5 minutes) between jobs |
|---|---|---|
| Two writers at once | the second waits for the first (at most 60 minutes, then that run is skipped and says why) | prevented only if the first finished within the gap |
| A long backup or a live sync | handled: the lock lasts as long as the run | not caught: a gap can't know how long a run takes |
| Two jobs that only read | run at once, unharmed | held apart for nothing |

### What it means

- Two jobs never write into the same folder at once. Reading the same folder at once isn't held up.
- Saving a scheduled sync whose start is within 5 minutes of another job on the same folder gets a note and the offer
  of a free minute, or keep it as it is. It's a note, not a rule: running at once is safe; it only loads the disk twice.
- **📸 jobs starting at the same moment are safe.** Each run takes its own snapshot under its own name and reads it
  in its own private view; tested on real ZFS with two jobs started 0–3 seconds apart, and a job overlapping
  itself.
- Root jobs and your own jobs keep their locks apart on purpose: a lock both could open would let one block the
  other at will.
- It's the same folder by name: a folder reached by two names (a link, a second mount) isn't covered.

### When to look at this again

If the folder-by-name limit causes a real clash.

---

## Root reads your folders only through a pinned view (decided 2026-12-12)

**Status:** shipped in 2026.12.10.220 and 2026.12.10.221 (settings formats 25 and 26).

### Background

A Backrest plan runs as root and reads folders you own. So does a root sync you agreed may read your folders.
Something running as you (malware, say) could swap one of those folders for a link to `/root` or `/etc`, and the
next root backup would copy root-only files somewhere you can read.

### Options weighed

1. **Check the folder right before the backup starts** (the first step, .220). It still leaves a gap: the folder
   can be swapped *while* the backup reads it.
2. **Pin each folder for the whole run** (chosen, .221). Each folder's real place is recorded when the job is
   saved; at run time root opens it, checks it, and reads it through a private view where nothing of yours can be
   swapped.

### What it means

- Renaming or swapping your folders while root reads changes nothing. restic still records the same paths, so your
  snapshot history continues.
- **The cost:** if you move a folder yourself, it isn't backed up until you open the job and save it again. Saving
  shows "was …, now …" and asks for a typed "I agree". Rewriting all job files never records a moved folder
  silently.
- Refused, with the reason: a folder of the job inside another of its folders, and a folder of yours directly inside
  a folder everyone shares (like `/tmp`).
- Not covered yet: two-way root syncs that read your folders keep the simpler check. Running a sync as you is the
  safer choice and is offered when saving.

### When to look at this again

When two-way root syncs get the same shield.

---

## Back up from a snapshot (📸), ZFS first (decided 2026-12-12)

**Status:** shipped for Backrest plans in 2026.12.10.213 (with fixes in .214–.216, .219, .220) and for root
one-way and copy syncs in 2026.12.10.217. Btrfs is planned.

### Background

A backup reads files one by one while they keep changing. A big one can capture a folder half-reorganised, or an
app's database and the files it points to from different moments. A ZFS snapshot freezes every file at one moment,
instantly.

### What it means

- **Off by default.** A job without it gets exactly the script it had. The Doctor suggests it for plans on ZFS.
- **Never a false label.** When a snapshot can't be taken, the live files are backed up and the alert says why. If
  a snapshot is taken but can't be shown, nothing is backed up from it: never the live files under a "from a
  snapshot" label.
- **Same paths as always**, so restic continues the same history and restores work as before.
- **Shorter downtime:** what a pre-backup step paused is started again right after the snapshot, not after the whole
  upload.
- **Only for jobs root runs:** making a snapshot needs root. Your own restic, Borg, Kopia and tar jobs run as you.
- **Syncs: one-way and copy only.** A two-way sync writes back into the folder, and a snapshot is read-only. Live
  syncs don't get it on purpose: their runs are small and frequent, so there's little to gain and a lot of snapshot
  churn.
- **Folders on two pools** are snapshotted a moment apart; the app suggests a pause step for the app that writes to
  both (2026.12.10.214). **Plans with some folders not on ZFS** freeze the ZFS ones and read the others live, and the
  log says which (2026.12.10.215).
- Anything mounted inside a 📸 sync's folder that the snapshot can't freeze is refused, because the snapshot would
  hide it and a mirror would delete its copies.

### When to look at this again

When Btrfs support is built.

---

## Calm words: pause before stop (decided 2026-12-12)

**Status:** shipped in 2026.12.10.217; a rule for all new text.

### Background

The pre-backup step used to read "stop containers". A backup tool announcing it will stop your apps sounds
alarming, even when a gentler option exists. Most of the time, pausing an app for the moment a copy takes is all a
consistent copy needs.

### What it means

- The step reads "⏸ Pause containers while it runs", and pausing is the first, recommended choice. "⏹ Stop them
  instead" is second, for an app that really needs a clean shutdown.
- Existing steps keep whichever you chose.
- The rule for menus, tips and the changelog: lead with the least alarming accurate action; name the harsher one as
  a clear second choice with its reason. Never hide what something does, only order and phrase it calmly.

### When to look at this again

No plan to.

---

## Build on the standard Linux tools first (decided 2026-12-12)

**Status:** a working rule. The reference is `docs/LINUX_TOOLS.md`.

### Background

Every supported distro ships the same core tools (coreutils, util-linux, findutils, systemd's tools, diff, flock…).
They need no download, and you can run the same command by hand without the app, which keeps "guide, don't own"
true. They can also hurt: different flags between versions, output that changes with the language setting, tools
missing on minimal installs.

### What it means

- Before building something new, check whether a standard tool already does it (for example `diff -u` to compare two
  versions of a file), and read its traps in `docs/LINUX_TOOLS.md`.
- Where it helps, the app shows the exact command it runs.
- Behaviour that hasn't been checked on a real system is marked as such until a real run confirms it. An example of
  why: lowering disk priority with `ionice` does nothing on most SSDs, so syncs use it only where it works and
  don't rely on it (2026.12.10.224).

### When to look at this again

No plan to.

---

## Docker stacks: one folder for all of them (decided 2026-12-12)

**Status:** shipped in 2026.12.10.211 and 2026.12.10.218 (Docker and Podman are an optional part of the app).

### Background

Compose stacks spread over many folders are hard to back up completely, and a rebuilt computer needs every
stack's compose file, settings and data back.

### What it means

- The page asks once where your stacks live: one folder, one subfolder per stack. One backup of that folder holds
  everything, and one restore brings it all back.
- Stacks living elsewhere can be moved in. Before anything is touched, compose itself is asked where every path
  would point from the new place; anything that would point elsewhere stops the move. Moving a running stack asks
  for a typed "I agree", because it's an outage.
- **Stacks run by a manager** (Dockge, Portainer and the like) are never moved by the app, since the manager would
  lose track of them. Changing them from here asks for a typed "I agree" first, because compose would read their
  files from a different path.
- Moving between disks is left to you, with the commands: copying data (including files only root can read) is
  where things go wrong.

### When to look at this again

No plan to.

---

## SSH keys: one per computer, and revoking is part of it (decided 2026-12-12)

**Status:** shipped in 2026.12.10.210 and 2026.12.10.222.

### Background

A key copied between computers means a lost laptop can't be shut out without shutting out the others too.

### What it means

- The advice in the app: one key per computer, made on that computer and never copied; Ed25519; a label that says
  where the key lives; a passphrase, except for keys that scheduled backups use, which should be limited on the
  server instead.
- New keys are labelled with the user, the computer and the date, so a server's list shows which key is whose.
- **Revoking** a key on one host or on every host keeps a dated copy of the file first and warns when it's the key
  you log in with.
- **Not added on purpose:** a server-wide revocation list (sshd's `RevokedKeys`). A mistake there (an unreadable
  file) locks every user out of key logins on that server, so it stays a tip for experienced users.
- **A server that only accepts keys** can get yours from its console or a USB stick. Only the public key travels.
- Advanced SSH features need key login. Only the first key setup may use a password.

### When to look at this again

No plan to.

---

## Two-way syncs between computers: never guess (decided 2026-12-12)

**Status:** shipped in 2026.12.10.207, .208 and .209.

### Background

A dedicated test with real rclone and three simulated computers sharing one folder found ways to lose an edit
without a warning.

### What it means

- **Taking turns.** Each two-way sync holds a lock on the shared folder while it runs, so two computers syncing at
  the same moment both keep their edits (one as a conflict copy). Cloud storage has no true lock, so this *lowers*
  the risk rather than ruling it out, and the changelog says so. Scheduled two-way syncs also start up to 90 seconds
  apart.
- **The first sync never guesses.** When both sides already hold files that differ, nothing changes until you've
  looked. A first version made "the destination" win; the review showed either side can be the old copy (an old
  USB copy gets a fresh file time), so nothing is guessed now.
- **Private files stay private** between folders this computer reaches: permissions are only ever tightened, never
  loosened. Not for root jobs: root changing permissions in your folders could be tricked, through a link, into
  changing system files. A first version used rclone's own metadata copying; the review showed it also copied file
  owners and extended attributes through encrypted remotes, so it was dropped.
- **Small folders go ahead.** A folder of 5 files or fewer (a password database alone in its folder) used to stop
  for good after its first edit, because "every file changed". Bigger folders still hold.
- **Data a two-way sync can damage** (a database in use, a Git repository, virtual machine disks) is pointed out
  when saving, with a typed override.

### When to look at this again

If cloud providers offer a real lock that rclone can use.

---

## When existing jobs are asked to rewrite their files (decided 2026-12-11 to 2026-12-12)

**Status:** a rule used at every release that changes a job script.

### Background

Raising the settings format asks everyone to rewrite their job files once (root jobs need sudo for it). Releases
come several a day, so asking at every change would wear people out, and a question asked too often gets clicked
through.

### Options weighed

1. **Raise the format at every script change.** Everyone gets every fix at once, but the question loses its weight.
2. **Never raise it; jobs pick fixes up when next saved.** Quiet, but a job that is losing data right now keeps
   losing it.
3. **Raise it when existing jobs are at risk now** (chosen).

### What it means

- The format goes up when an existing job could lose data or leak a secret until it's rewritten. Examples: a second
  ask right after another (2026.12.10.195), because the first fix protects your files; "why again so soon"
  (2026.12.10.206), because a merged job was losing history; "if two of your computers already share a destination
  this way, they're deleting each other's backups right now" (2026.12.10.204).
- It stays when the gain is small: "a third ask in a row isn't worth it" for a stale restic lock that clears by
  itself after 30 minutes (2026.12.10.196), "a fourth ask in two days isn't worth it" (2026.12.10.207), and new
  notices only (2026.12.10.200).
- The changelog says which it was and why, every time. A test renders the job files for a fixed sample setup and
  fails when they change while the format stays the same, until the changelog says why existing jobs don't need it.

### When to look at this again

No plan to.

---


**Reviewed 2026-12-14 (owner):** the weekly "clean up old migration code" reminder was retired. The patch-in-place
migrations went in 2026.12.10.132; what's left is kept on purpose: `migrate_alert_channels` (a config backup from
before 2026.12.08.64 brings the old alert shape back on restore) and `autostart_refresh` (not an old-version patch: it
keeps the autostart block current for every future change). Both say so in their own comments.
## Shared destinations: each computer only ever deletes its own backups (decided 2026-12-12)

**Status:** shipped in 2026.12.10.204, .205 and .206.

### Background

Two computers often back up to one NAS folder or one repository, sometimes with the same job name or the same
hostname (Backrest's example setup uses "backrest"). Retention picked backups by name alone, so one computer's job
deleted the other's: in one real run, 4 of 5 snapshots were gone.

### What it means

- **tar:** each computer removes only archives it made itself (it keeps its own list). Archives from before this
  change, or from another computer, are never removed automatically.
- **Borg:** borg is asked which computer made each archive before pruning. When that's unclear, nothing old is
  removed, with its own warning. (A first design, an owner file, protected only one side; the review caught it.)
- **Backrest plans:** retention also requires the plan's `created-by:` tag, as Backrest does. That only ever selects
  fewer snapshots; very old snapshots without the tag are kept.
- **restic merges:** a repository written two ways (`/srv/repo` and `local:/srv/repo`) is recognised as one and
  can't be merged into itself, which had let one job thin the other's history.
- Kopia keeps each computer's snapshots apart by itself, so it was left alone.
- The rule: when the app can't tell whose a backup is, it keeps it.

### When to look at this again

No plan to.

---

## The Backrest importer becomes an add-on; imported plans stay core (decided 2026-12-12)

**Status:** shipped in 2026.12.10.232 (the `backrestimport` add-on). Anyone with imported plans has it turned on
automatically; plans already imported run without it (tested by loading the app without the add-on). Next in the
add-on: converting imported plans into standard backup jobs.

### Background

Importing Backrest plans is something a person does once. Running them is what matters every day. Some people's
main backups run on plans imported by an early release (around 2026.12.03.30), in the shape that release saved.

### What it means

- **Becomes an add-on:** reading Backrest's `config.json`, finding Backrest's container, mapping its paths, and the
  "migrate plans" screens.
- **Stays core:** everything an imported plan needs to run and be looked after: its script, editing, merge and
  split, drills, Doctor rows, and the "Backrest still runs these" check. Imported plans never depend on the add-on.
- **Old plans keep working.** Every change is checked against plans saved by the first releases that had the
  import, not only fresh ones. Behaviour changes reach them only through the one-time rewrite you approve,
  explained in the changelog, and never delete more snapshots than the old script did.
- A plan with an unusual saved setting is still saved and updated: refusing it would have kept its old script
  without the fixes (2026.12.10.205).

### When to look at this again

When the move happens.

---

## The trim: a feature freeze, a short home page, add-ons and retirements (decided 2026-12-11)

**Status:** decided. Done so far: the freeze and this plan written down, "Back Up Someone Else Here" retired
(2026.12.10.189), the AI assistant retired (2026.12.10.241), the practice lab retired (2026.12.10.242), the uptime monitor an add-on (2026.12.10.243), the remote health monitor an add-on (2026.12.10.244), partitioning + wipe an add-on (2026.12.10.245), Home shows three things (2026.12.10.246). The trim is done.

### Background

The app had grown into two things at once: a home-lab control panel and a backup guide for beginners. The worst
bugs the reviews found were in edge features far from backups. Every feature has to be kept safe for as long as it
exists.

### What it means

- **Feature freeze:** nothing new outside the core (backups, restores, syncs, snapshots, alerts and what protects
  them) unless the owner asks for it.
- **Home shows three things:** set up a backup, get a file back, am I protected? Everything else is one level
  deeper.
- **Become add-ons** (off and out of the menu until turned on): Docker/Podman, firewall, WireGuard, sharing folders
  (Samba/NFS), the Remote Health monitor, the uptime monitor, partitioning and secure wipe, and the recovery
  rehearsal. The read-only disk views and the rescue USB stay core. The uptime monitor's timer works from the local
  add-on file, never a download at run time.
- **If you already use one,** it stays on for you, with a one-time note.
- **Immich** stays an official add-on; setting up a new Immich is kept but not extended.
- **Retired:** the practice lab (it may continue in a separate learning project; gone in 2026.12.10.242, see its own entry) and the AI assistant. (The AI assistant went in 2026.12.10.241: its key file deleted and its settings dropped at the next start, with a reminder to revoke the key at the provider.)
- **Retiring never leaves anything behind:** what a retired feature set up on the computer is undone, or listed with
  how to remove it by hand.

### When to look at this again

Each move is its own release, with what changes for existing users in the changelog.

---

## Hosting other people's backups: retired (decided 2026-12-11)

**Status:** retired in 2026.12.10.189. It existed from 2026.12.10.176 to .188.

### Background

"Back Up Someone Else Here" turned this computer into a backup server for someone you know. It ended with one script
for their computer, with an SSH key inside it, limited on the server to append-only backups in their own folder.
Review after review found risks in it; the last one found a way for a guest to become root.

### Options weighed

1. **Keep fixing it.** Each fix added checks (refused folders, storage limits, checked three times) and the risk
   kept coming back.
2. **Retire it** (chosen). Hosting other people's data with root-level setup is a security risk this tool shouldn't
   carry.

### What it means

- Nothing new can be set up.
- **No guest's access is left behind:** any guest still set up shows in the Setup Doctor, and revoking it removes
  its key, locks its account and stops what it runs. Their data stays, for you to remove when you're sure.
- Revoking a guest that was already revoked by an older version does no harm.

### When to look at this again

Only on the owner's request.

---

## Your own plugins, approved file by file; official plugins pinned (decided 2026-12-11)

**Status:** shipped in 2026.12.10.177 and 2026.12.10.178. The contract is in `PLUGINS.md`.

### Background

People want support for one more program or place, sometimes written with their own LLM. The app's model so far
was that only files it pins by SHA-256 may run.

### What it means

- **Your own plugins** live in `~/.config/backupmanager/plugins/`. One never loads by itself: you see the whole file
  as plain text and approve it with a typed "I agree". The approval is for that exact file: if one byte changes, it
  asks again. A file anyone else could change is refused.
- An approved plugin can do anything you can, and `PLUGINS.md` says so plainly.
- **Official plugins** (in this repository) are pinned by each version like the modules, live in their own folder,
  and load only as the exact pinned file, without the approval step. A plugin of yours with the same name stays
  yours.
- **Immich** is the first official plugin, kept in step with Immich's own backup docs, and checked in CI with
  Immich's own database image.
- Plugins load only in the screen app, never in background services (the uptime monitor, the 📮 outbox).
- A plugin's mistakes never stop the app; `--no-plugins` starts without any.
- Restoring a config backup asks about each plugin again, so a changed archive can't slip one in
  (2026.12.10.198).

### When to look at this again

No plan to.

---

## One person per computer (decided 2026-12-11)

**Status:** decided; written down in 2026.12.10.173.

### Background

The jobs root runs for you (root syncs, Backrest plans, replications, snapshot schedules) are named after the job,
not after you. If two accounts on one computer each make one with the same name, the second replaces the first.

### Options weighed

1. **Name root's files per user.** Clean in theory, but renaming files on existing installs risks a job running
   twice.
2. **Assume one person per computer and say so** (chosen).

### What it means

- The README says it under Requirements, and the Setup Doctor warns when another account on the computer has root
  jobs too.
- Secrets stay separated per user as they are (each user's own copies, for example of the rclone config).

### When to look at this again

Only if the app is meant for shared computers one day.

---

## The first-backup guide: what first, then where, and the password saved elsewhere (decided 2026-12-11)

**Status:** shipped in 2026.12.10.175 and 2026.12.10.185.

### Background

"Set Up My First Backup" was one form with three questions, restic only. A cloud account meant "go set one up
first, then come back". And the password it made was kept only on this computer: if the computer died, the backup
couldn't be opened.

### What it means

- A step-by-step guide in the order most guided backup tools have settled on: what to protect, then where it goes
  (that decides which failures it survives), then the tool, schedule and password, and a summary before anything is
  made.
- The last step shows the password and asks how you'll keep it (password manager, or written down somewhere safe)
  before going on. You can still close that step: you're told what it means, and the Setup Doctor warns until it's
  saved.
- The disaster-recovery sheet never holds passwords.

### When to look at this again

No plan to.

---

## Release tags, and the changelog as the release notes (decided 2026-12-10)

**Status:** in place; every release since the first has a `v…` tag (older ones were added on 2026-12-10).

### What it means

- Every release commit gets an annotated tag `vYYYY.MM.DD.N`, pushed with it. Tags are rollback points, exact copies
  for a rescue machine, and a fixed reference for bug reports.
- **GitHub Releases for milestones only** (changed 2026-12-14 — before, no release pages at all): every build is
  still tagged, but a release page is published only when the owner says so (after a batch of features), with every
  changelog entry since the last release as its notes and `backupmanager.py` attached: `tools/milestone-release.py`.
  Why the change: the project is being shown to testers — "Watch → Releases" tells them about real milestones (not
  five builds a day), and the repo shows a latest release. A page per build would still clutter; `CHANGELOG.md` stays
  the full notes, and the README carries the newest 5 entries (older installs read their update notes there).
- The `bridge-1` tag is kept for good (see the settings format entry below).
- Version numbers: the date part has stayed `2026.12.10` while the last number kept counting, so dates in this file
  come from the release commits, not from the version number.

### When to look at this again

No plan to.

---

## No comparisons with other products by name (decided 2026-12-10)

**Status:** a rule for app text, the README and new changelog entries.

### What it means

- Features are described by what they do ("the same folders on all your computers, through a cloud account or your
  own server"), never "like" a named product. The app works alike in places, but it isn't their code, and naming
  them could cause trouble.
- Provider names used as facts (picking an rclone remote type, Seafile's limits) are fine.
- Older changelog entries are left as history.

### When to look at this again

No plan to.

---

## The settings format, the bridge-1 release, and rewriting instead of patching (decided 2026-12-10)

**Status:** shipped: 2026.12.10.130 is the bridge (git tag `bridge-1`, never deleted); 2026.12.10.132 removed the
old patches.

### Background

Over time the app had collected fix-ups that patched job scripts written by older versions. They ran at every
start, even on setups that never needed them, and each one was more code to keep safe.

### Options weighed

1. **Keep every fix-up forever.** No one is left behind, but the code only grows.
2. **A bridge download:** an old setup first runs the bridge version once, then updates. This was the first plan.
3. **Rewrite the job files with today's code** (chosen). Today's code writes everything the old patches added, and
   more, without a download or a second program to run.

### What it means

- `state.json` carries a settings format number. Settings below the current one (with jobs) are asked once to have
  their job files written again. They're marked up to date only when every file was written cleanly; otherwise the
  Setup Doctor keeps a ⚠️ until it's done. The same check runs after restoring a config backup.
- A file you edited by hand is kept as a copy next to it.
- **Kept on purpose:** conversions of old *settings* (alert channels, the old single sync service, old mount names,
  plugin and SSH-hardening settings). They change settings, not scripts. The old single sync service matters most:
  a rewrite alone would leave it running next to the new per-job syncs, and files would be synced twice.
- Any future change that needs old files put right raises the format.

### When to look at this again

No plan to.

---

## Same Folders on All My Computers: removed (decided 2026-12-10)

**Status:** added in 2026.12.10.129, removed in 2026.12.10.156.

### Background

The guide kept your Documents, Pictures and so on the same on every computer through one place. A two-way rclone
sync on a schedule can't be what a provider's own sync app is: those follow every change as it happens on a server
built for it, and handle conflicts, empty folders and mass deletions themselves. The week after it shipped kept
running into exactly those gaps.

### What it means

- The guide, its page and its buttons are gone.
- **Two-way sync jobs stay**, with the fixes that came out of it (empty sides, held deletions, checking by content).
- Jobs the guide made keep running as ordinary two-way syncs; nothing was stopped or changed.

### When to look at this again

Only on the owner's request.

---

## Smaller calls from the research follow-ups (decided 2026-12-10)

**Status:** shipped in 2026.12.10.162 and 2026.12.10.164.

### What it means

- **restic frees space weekly.** Old snapshots are still picked every run, but `prune` (slow, and on cloud storage it
  costs downloads) runs once a week. "Remove old snapshots now" still prunes at once.
- **Decided against:** Borg and tar archive names in UTC. For tar, switching would make the newest archive sort
  before older local-time names, so "keep the newest N" could delete the new one; the clash it would prevent needs
  a timer to fire at the exact same second twice.
- **rclone's live-progress connection needs a login made for each run,** so other users can't see which files are
  copied. The cost: a sync root runs no longer shows live progress in the app.
- **Protecting a ZFS copy's history** uses holds, because the stricter "append only" right isn't in most ZFS
  versions yet. It can't be combined with sudo on the other machine, which would let this computer delete the copy
  after all.
- **New ZFS pools stay readable by OpenZFS 2.1,** so an older rescue system can still import them.
- **An encrypted rclone config for scheduled jobs:** the password is typed once and stored in a file only you can
  read. The trade-off, said in the dialog: anything running as you can read it, the same as an unencrypted config;
  the encryption still protects copies of the settings that leave the computer.
- **An encrypted disk's header copy** is written by root only into a folder of its own, then copied out as you:
  root never writes into your folder.

### When to look at this again

No plan to.

---

## Existing jobs are never changed behind your back (decided 2026-12-10)

**Status:** a rule; examples shipped in 2026.12.10.123 to .139 and later.

### Background

A new safety rule or option can look like it should apply to every job at once. But changing how an existing job
works can delete snapshots, write to a different place, or change what's in a backup without anyone deciding it.

### What it means

- **Overlapping backups are explained, never changed** (2026.12.10.125). Leaving a folder out of one job because
  another covers it makes the first depend on the second: remove that job, and the folder isn't backed up anywhere.
  Merging jobs with different folders would change how their existing snapshots are grouped and thinned.
- **Being backed up doesn't mean skipped from a sync** (2026.12.10.123): sync and backup do different jobs.
- **New retention styles apply to new jobs only:** tiered snapshot rotation is the default for new schedules
  (2026.12.10.136) because switching an existing one deletes the snapshots that don't fit; yearly retention starts
  at 0 (2026.12.10.138).
- **Editing an SSH host lists the jobs that use the old address** instead of changing them (2026.12.10.139): a job
  pointed somewhere else behind your back could write to the wrong place.
- **Two Borg jobs on one repository and schedule get a warning, not a fix** (2026.12.10.125): the fix would mean
  rewriting your job scripts.
- **The skip list** changes nothing for existing jobs until you edit them (2026.12.10.123).

### When to look at this again

No plan to.

---

## Encrypting cloud syncs: asked before saving, your choice remembered (decided 2026-12-10)

**Status:** shipped in 2026.12.10.124.

### Background

Plain files on a public cloud can be read by the provider. But on your own server, plain files are what let you
open, edit and share them in its web page. Encrypting there would take that away without making them safer.

### What it means

- A new sync to a cloud place asks about encryption *before* it's saved, so nothing plain is uploaded first.
- Three answers: 🔐 encrypt, plain, or **🏠 I trust it** (your own server), remembered for that place.
- The question says what encryption costs: no editing, sharing, search or preview in the provider's web page, and a
  lost password means nobody can read the files.
- A place that already has plain files isn't offered an encrypted folder, which would start empty and hide them.

### When to look at this again

No plan to.

---

## Space checks: measured and warned, no prices, no billed listings (decided 2026-12-10)

**Status:** shipped in 2026.12.10.126 and 2026.12.10.127.

### What it means

- After a new job, the app measures in the background (file sizes and dates; no file is read) how much it copies,
  how much changes a day and how much is free where it goes. Too little room gets a clear warning; nothing is
  changed for you.
- **No prices** for pay-per-use storage: they change, and a wrong figure in a backup tool is worse than none. The
  check says what's billed instead.
- **No daily "spending guard" for B2 or S3:** finding out how much is stored means listing the bucket, and that
  listing is billed too, every day. The monthly report shows each repository's size from its own statistics.

### When to look at this again

No plan to.

---

## Config backups stay, even when your home folder is backed up (decided 2026-12-10)

**Status:** shipped in 2026.12.10.131. The restore kit's rules shipped in 2026.12.10.108.

### Background

A config backup can look like a duplicate when your home folder is already backed up. But it's tiny, and it holds
the passwords that open your other backups. After a disk failure, it's what you restore first.

### What it means

- Config backups stay, and the page says why.
- **A lock-in warning:** when a config backup leaves the computer only inside a repository whose password it holds,
  you'd need the password to get the password. The security check flags that, and one that never leaves the disk
  it's meant to rebuild.
- **The restore kit only writes where a config backup belongs** (an allow-list), rather than asking about every
  file: a tampered archive can make a long list look normal, and most people just press Enter.
- **The kit stays plain bash** and works without the app. Root's own copies of keys and configs are rebuilt by
  "Rewrite All Job Files" after the kit, instead of duplicating that logic in the kit.

### When to look at this again

No plan to.

---

## Menus: ≡ Actions is for the whole page, Enter on a row is for that item (decided 2026-12-10)

**Status:** shipped in 2026.12.10.120 to .122.

### What it means

- One rule everywhere: whole-page actions (add, find, import) in ≡ Actions; what you do with one job, disk or share
  in that row's own menu.
- One-table pages went first. Pages with two tables kept their old way in until their row menus were right,
  because taking actions out before that would have left only the broken way in.
- Long row menus are grouped, but **restore stays at the top**: getting files back is why backups exist.

### When to look at this again

No plan to.

---

## The core, the feature budget, and optional modules (decided 2026-12-10)

**Status:** shipped in 2026.12.10.117 to .119. Extended by the trim (above) on 2026-12-11.

### Background

Every review found its risks in parts far from backups (firewall, disk tools, virtual machines). Each part has to be
kept safe for as long as it exists, so a smaller core is safer for your data.

### What it means

- **The core:** backups, restores, syncs, snapshots and alerts, plus what protects them (sealed root jobs, the
  outbox, the restore kit and config backup, disk health, restore drills, the recovery scorecard, SSH keys).
- **The feature budget:** a new feature must make backing up or restoring safer or easier, or replace something
  that exists. "Advanced" options only when asked for.
- **Moved into optional modules,** downloaded and checked against the version's SHA-256 fingerprint when turned on:
  the firewall (2026.12.10.118) and sharing folders from this computer (2026.12.10.119). Nothing was deleted, and
  what you'd set up kept working.
- **Stayed built in, after weighing it:** mounting another computer's share (a common backup destination);
  Syncthing (a way of syncing, and small); the Virtual machines page (it's VM backup and restore, and the recovery
  scorecard warns about unprotected VMs with it); the disk tools (a rescue USB is made *during* a recovery, maybe
  from an offline copy that can't download a module).

### When to look at this again

Superseded in part by the trim.

---

## Alerts keep working without the app (decided 2026-12-10)

**Status:** shipped in 2026.12.10.116.

### Background

Only Discord alerts worked without backupmanager. The others, and every alert from root's jobs, quietly stopped if
the app's helper copy was removed: exactly the silent failure alerts exist to prevent.

### Options weighed

1. **Send alerts from bash** in each script. Email needs a verified TLS connection and a login; in bash that means a
   password on a command line or a lot of fragile code.
2. **A second, hand-written alert helper.** Two copies of the alert logic would drift apart.
3. **A small Python helper, `bm-alert.py`, written from the app's own alert code** (chosen). It needs only the
   computer's `python3` (3.9 or newer, which every supported distro has).

### What it means

- Every channel (Discord, ntfy, Gotify, email, the JSON webhook, Apprise) works from your jobs and from root's jobs
  without the app.
- If the helper ever fails, the app's copy (when it's there) sends the alert instead.
- The README lists what still needs the app (config-backup and drill timers, the uptime monitor, overdue alerts,
  the status page).

### When to look at this again

No plan to.

---

## Supported distros, and systemd only (decided 2026-12-10)

**Status:** in place; the list is in the README and comes from one list in the code (2026.12.10.110).

### Background

Every timer the app writes needs systemd. The app had install maps for many package managers, but no promise about
where it works.

### What it means

- **Supported:** Ubuntu LTS (and Mint, Zorin, Pop!_OS), Debian, current Fedora, Arch.
- **Should work:** openSUSE, Rocky and AlmaLinux, Manjaro and EndeavourOS, Raspberry Pi OS. Image-based systems
  (Silverblue and the like) only partly.
- **Not supported:** distros without systemd (Alpine, Void, Artix, Devuan…), NixOS, macOS and the BSDs. The app
  says so when it starts on one.
- "Tested" is only claimed where it really was, and a test fails if the README table and the code's list differ.
- x86 first; ARM (a Raspberry Pi) should keep working.

### When to look at this again

When a distro release goes out of support or a new LTS arrives.

---

## Your security and data come first; warn and confirm instead of blocking (decided 2026-12-10)

**Status:** the first rule of the project.

### Background

It's a backup tool: every review found ways to lose data or leak a secret, often in features far from backups. But
a tool that refuses things outright gets in the way of people who know what they're doing, and "too child safe" is
a complaint too.

### What it means

- When a choice trades the safety of your data or secrets against a feature, convenience or speed, safety wins.
  Fixes for data loss or leaks come before new features.
- Nothing is silently blocked. A risky action gets a clear warning, a safe default, and a typed "I agree" to go
  ahead anyway.
- **For disks, you type the device's name**, not "I agree" (2026.12.10.110): naming the exact device catches the
  real mistake (the wrong disk), while a generic phrase can be typed on autopilot.
- Firewall changes always come with a clear warning and an opt-out.

### When to look at this again

No plan to.

---

## Remote lockouts: undo is armed before the change (decided 2026-12-09)

**Status:** shipped in 2026.12.10.109 and 2026.12.10.115 (the firewall and WireGuard are optional parts now).

### What it means

- **Firewall changes over SSH undo themselves** unless you answer "I can still reach it" within 3 minutes. The undo
  is armed *before* the change: if the change cuts your session, there'd be no "after" to set it up from. The saved
  rules live in a root-only script, so root never reads your home folder. A second change cancels the first undo,
  because two undos racing could leave a mix of both.
- **WireGuard "route everything" over SSH keeps your SSH session direct by default,** instead of only warning: a
  warning still leaves a beginner one Enter away from losing a remote machine. A tick box allows every packet in the
  tunnel for those who want it.

### When to look at this again

No plan to.

---

## Network mounts are left out at run time, not with one-file-system (decided 2026-12-09)

**Status:** shipped in 2026.12.10.113 and 2026.12.10.114.

### Background

A cloud drive or network share mounted inside a folder you back up made every backup download and store that whole
remote drive.

### Options weighed

1. **Turn on `--one-file-system`.** It would also silently skip a separate `/home` disk when backing up `/`: a
   data-loss trap of its own.
2. **Find network and cloud mounts each time the job runs and leave them out** (chosen). This also catches mounts
   made after the job was saved.

### What it means

- Network and cloud mounts inside a backed-up folder are left out, and the log says so. Local disks mounted there
  stay included. A folder that is itself such a mount, chosen on purpose, is backed up as asked.
- Kopia keeps track of the rules it added, so your own Kopia rules are never wiped, and a rule you take out of the
  job is really removed.

### When to look at this again

No plan to.

---

## Secrets: private files, never on a command line (decided 2026-12-09)

**Status:** shipped in 2026.12.10.107 and 2026.12.10.114, and a rule since.

### Background

A command line can be read by every account on the computer (`ps`) and lands in sudo's log. Settings files, logs
and config backups can leak too.

### What it means

- Secrets go through environment variables, private files or standard input, never on a command line, and never into
  the activity log. Tests check that no marked secret appears in any command a test starts.
- `state.json` and the settings folder are readable by you only.
- **Backrest keys stay in `state.json`** (now private) instead of a separate file: moving them would mean an older
  copy of the app, opened later, could rewrite a plan with empty keys and break it.
- **Every setting rclone marks "sensitive"** goes into its config file, not onto its command line. It's rclone's own
  list, so new secret options are covered without guessing names.
- **"Leave out passwords" in a config backup leaves out more** (webhooks, tokens, WireGuard keys): restored on a new
  computer, you set them again. That's the point of leaving them out.
- **Encrypted ZFS data is unlocked by hand** after a restart, not with a stored key file: a key on the same
  computer would unlock it for anyone who takes the computer.

### When to look at this again

A key file for unattended ZFS unlock may come later as an advanced option, with the trade-off spelled out.

---

## Root jobs are sealed, and their alerts go through an outbox (decided 2026-12-09)

**Status:** shipped in 2026.12.09.94, and a rule since.

### Background

Root problems kept coming back, one fix at a time. A root job that reads files you control could be tricked,
through a swapped folder or a link, into reading or overwriting system files.

### What it means

- Anything root runs on a schedule (Backrest plans and their checks and drills, root syncs, replication, snapshot
  schedules, disk health) never runs, reads or writes anything in your home folder at run time, not even by
  switching to your user. Everything it needs is copied into root-owned places when the job is saved.
- **Alerts from root** are a short note in a root-owned folder; a service running as you sends it on. Your webhook
  addresses and tokens never leave your user.
- When root has to write into a folder that isn't root's, it does it as that folder's owner.
- A test checks that no root script or unit names a home folder.
- Restoring a deleted root job rebuilds its files from the job's settings, not from a copy in your folder
  (2026.12.10.171).

### When to look at this again

No plan to.

---

## When many files disappear: hold, don't thin (decided 2026-12-08)

**Status:** shipped in 2026.12.08.84 and made stronger in 2026.12.10.190, .191 and .195.

### Background

A backup faithfully records what's there. If ransomware, a bad script or a mistaken `rm -rf` empties a folder, the
next run records an empty folder, a mirror empties its copy, and retention thins out the good backups over the
following weeks.

### Options weighed

1. **A deletion limit that only slows things down** (the first version): over the limit, each run deleted up to the
   limit, so a few runs later the copy was gone and the last run was green.
2. **Hold the whole run** (chosen): over the limit, nothing is deleted until you approve.

### What it means

- **Mirrors:** over the deletion limit (1000 files by default; 0 = none), nothing is deleted and the sync waits for
  your typed approval. An approved run deletes no more than the number approved. A source that suddenly emptied is
  held too.
- **restic:** when many files are gone, the check now runs *before* old snapshots are removed; nothing is removed
  anywhere that run, and the backup from before is kept (tagged `bm-held`) until you release it.
- **tar, Borg, Kopia:** while the source is empty, old archives are kept and the run says so loudly.
- Two syncs that mirror against each other are refused: each run would delete what the other just copied.

### When to look at this again

No plan to.

---

## One file to install, readable source in src/ (decided 2026-12-06)

**Status:** in place since 2026.12.06.45; optional modules since 2026.12.04.29.

### Background

The app is installed as one file on purpose: one download, the self-updater swaps that one file, and you can copy it
to a rescue machine and run it. But one file of tens of thousands of lines is hard to read and review.

### What it means

- The same code lives in `src/` in about 85 pieces by topic. `tools/build.py` joins them into `backupmanager.py`, and
  CI fails if the two differ.
- **Optional modules** (the firewall, WireGuard, sharing, the practice lab today) are built into separate files.
  They're downloaded only when turned on, and run only if their SHA-256 matches the fingerprint built into that
  version.
- Updates can also be checked against a maintainer's signature (2026.12.04.58), and a download that doesn't match its
  published checksum is refused (2026.12.10.190).
- Since 2026.12.10.188, the `backupmanager` command is a short launcher, so a Raspberry Pi doesn't recompile the whole
  file at every start.

### When to look at this again

No plan to.

---

## Guide, don't own (decided from the start)

**Status:** the founding rule.

### Background

A backup you can only run or restore through one program is a backup that depends on that program still working,
being installed, and being trusted on the day you need it.

### What it means

- The app writes ordinary files: bash scripts, systemd units, cron lines, fstab entries, rclone remotes. Everything it
  sets up keeps working if you delete it, and every file is plain text you can read and edit.
- A standalone `backupmanager-restore.sh` rebuilds a computer from a config backup without the app. It needs only
  bash, tar and python3 (gpg for encrypted archives).
- The README's "What keeps working without it" table says exactly what still needs the app.
- User-facing text uses plain words and explains the idea before the command.

### When to look at this again

Never: if a feature can't be done this way, the feature changes, not the rule.
