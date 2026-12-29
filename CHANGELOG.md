# Changelog

Every release of backupmanager, newest first. Versions are `YYYY.MM.DD.N`: the release date and that day's count
(from 2026.12.15.1 — before it the date part stayed `2026.12.10` while the count went up to .254). Entries for the tough calls say why that direction was taken.

Versions are dated (`YYYY.MM.DD.N`); check yours with `./backupmanager.py --version`.

### 2026.12.29.1

**A restore drill that failed can't hide behind an old 🔕 any more.** If you had chosen "don't remind me" for a missing
restore drill or repository check, and later set one up, that choice now ends: a drill that fails, or never passed,
shows again. And one backup's 🔕 no longer silences the same reminder for another backup of the same folder.

**A folder that only a sync covers is no longer told to run a restore drill.** A sync keeps no history, so there's
nothing to drill. 🛟 Am I Protected? now says so, and suggests adding a backup that keeps history (restic, Borg or
Kopia). Thanks to the user who reported it.

**Backrest plans keep their run notes in their own folder.** A plan that stops containers before it runs left small
notes beside its passwords. That made the nightly config backup think its copy of those passwords was out of date, so
it left them out (it said so, it never showed a false ✅). The notes now live in a separate root-only folder, and old
ones are moved there on the plan's next run. **After updating, the app asks once to write your job files again**;
root jobs need your sudo password for that.

- **The Doctor** no longer shows ❌ "doesn't start" when a backup script's own check only ran out of time on a slow or
  busy disk.
- **Imported plans' passwords** are copied for the config backup only when that backup keeps passwords, and after a
  failed try it waits ten minutes. A copy that hangs on sudo no longer crashes.
- **WireGuard add-on 16:** turning NAT on in ⚙ Settings now shows the same warning as the new-server form: this computer
  becomes a router for the tunnel, and devices can reach everything it can.

### 2026.12.28.1

**Click a backup on the home page to see why it has its mark.** It says, in plain words, what's wrong and how much it
matters: ❌ fix this (a failed run, a damaged index, a check or restore drill that found problems), ⚠️ have a look (late,
files left out), 💡 could be safer (no repository check, no restore drill, no off-site copy, fewer than 3 copies), and ✅
what's fine. A 💡 is fine if you chose it: **🔕 Don't remind me** stops it counting for that job, and it's still listed
as 🔕 with a way back. A failed or late backup can never be silenced. The check column now says "not set up" instead
of "never checked" when a job has no check.

**Stop works on the sync you pick, also just after another one ended.** When the sync you had chosen on the Syncs page
ended by itself, "Safely Stop" refused for 15 seconds, so it wouldn't stop the one that moved into its row. It also
refused the sync you then picked yourself. Now it refuses only while the cursor is still where the app put it.
And when the sync in the last row ended, the cursor moved up onto another one, and Stop stopped that one without a word.
Now it refuses that too.

- **The freeze watchdog ends with the app.** A small helper that writes a report when the screen stops answering held
  on to the app for good. You never noticed (closing the app ends it), but the tests start many apps in one process, and
  each stayed in memory. A test worker grew to 4.7 GB. After an app had ended it could also write a false "the screen was
  unresponsive" report.
- **Tests:** a test no longer gets another test's leftovers: the "settings from an older version" question, a sync that's
  really running, or a clock limit too tight for a busy computer.

### 2026.12.23.1

**The scheduled config backup now holds your imported Backrest plans' passwords.** Only root can read them, and a
backup that runs on a timer has no password to ask root with, so each night's backup left them out (and said so). Now
the app keeps a copy of them that only you can read, made whenever it has your password: when you save a plan, run a
config backup by hand, or use the Doctor's fix. The nightly backup uses that copy, but only while it's the same as
root's: once root's files change, it's left out again, with a warning, until the app has your password again. A
restore puts them back in root's folder.

Why not a night job with "read any file" rights, as once planned: that job would take its list of files from your own
settings, so anything running as you could slip `/etc/shadow` into a backup you can read. The copy only holds your own
passwords, which your other jobs keep in your home folder anyway.

- **The Doctor** says once when the copy is missing or older than root's files, with a fix that asks for your password
  once. When everything is current, it says nothing.
- **The app never tries sudo on its own for this:** it refreshes the copy only within ten minutes of you giving it your
  password (each try is written in the system's log).
- **Add-ons since 2026.12.22.1:** WireGuard (15) saves a device's config as a copy locked with a password, to send by
  email, and 📥 Import Config… opens it. Docker / Podman (15): 📂 Other Files… in a stack's editor opens the other settings
  files its containers use from its folder (Pangolin's config.yml, Traefik's files), checked before saving, with kept
  versions and a restart of only the containers that use the file.

### 2026.12.22.1

**A restic backup that also copies to a second place no longer fails every night with restic 0.20.** The newest restic
refuses a copy that names one snapshot and also gives the job's tag. It copied the snapshot, then reported an error. So
every copy after the first was called a failure, and the next run copied every snapshot again, bringing back the old ones
your second place's own clean-up had just removed. Now only the snapshot is named. Your job files are written again once,
after you say yes (settings format 47).

- **Containers a backup stopped are started again last-stopped-first,** and one that still won't start is tried again after
  the others. A container that runs inside another one's network (Pangolin's traefik inside gerbil's) was started before
  that one, couldn't start, and stayed down after every backup. (The same job-file rewrite as above.)
- **WireGuard add-on (14): NAT's network interface is picked from a list** of this computer's own, each with its address,
  the one to the internet first. A typed name that wasn't there (`br0` for `bridge0`) left NAT doing nothing, without a
  word. Such a name is now refused, a tunnel saved with one says so on the page, and it can be changed later in ⚙ Settings.
- **Writing all job files again no longer seems stuck with a long file history.** The app checked every saved version for
  passwords each time it saved a file, which could take minutes with a few thousand versions. Now each file is checked once,
  and secrets are still left out.

### 2026.12.21.1

**One page for the programs the app uses.** System had two pages for them: "Packages & Warnings" and "Tool Updates". Now there is one:
**📦 Programs This App Uses**. It shows what your own jobs need first, what's missing and what has an update. Tick one or several, and one
button installs or updates them all. On a computer where nothing can be installed from here, it says so for each program. Warnings
about your system moved to the Setup Doctor.

**A failure alert now says what to do next,** in one or two lines: where to go in the app, or what to check first. A wrong Kopia
password is named as one.

**A backup that got stuck says so.** When restic did nothing for half an hour and was stopped, the alert said the destination was full,
even when it had plenty of room. Now it says the backup got stuck, and what to look at.

**Ask a backup whether it can run.** Each backup script now understands `--check`. It only looks: are its programs, lists, password,
folders, safety markers and destination there? Nothing is backed up and nothing is changed. The Setup Doctor asks each script this way,
so a broken script or a missing program shows there.

- When a cloud stops answering, a sync notices within minutes, before it starts copying. It could take two hours. And it no longer
  says that another computer is syncing when really nobody is answering.
- **Any folder name works in Kopia and tar jobs too.** Their folders and lists are now in small text files beside the script, as with
  the other backups. A folder name with a line break in it can't be used: you're told when you save, with a command to rename it.
- A tar job made in the first-backup guide now really leaves out the folders you unticked, also when its main folder has `[`, `*` or
  `?` in the name.
- The Setup Doctor tells you when a power cut emptied one of the small list files beside a Borg, Kopia, tar or restic job.
- Two backups within one second: the one from before files went missing is found and kept then too.
- **Hiding a progress window can no longer close the app.** It could happen when you pressed Hide just as an update came in, or when a
  copy to another computer finished after you had hidden its window. The copy itself was not harmed.
- **Backrest still running?** The Setup Doctor asks once whether Backrest still runs the plans you moved here. Press Enter on that line
  to answer; it doesn't ask again for those plans.
- **"Not backed up" sees more.** 🛟 Am I Protected? now also lists the data of stopped containers, and says so when Docker or Podman
  doesn't answer. Before, it then looked as if there was nothing to back up.

Your job files are written again once, after you say yes (settings format 46); until then they keep running as they are.

**Add-ons** (update them under 🧩 Plugins): Backrest importer 15 (a plan moved again is asked about again).

Behind the scenes: every Monday GitHub now runs all the tests again and looks for new versions of rclone, restic, Borg, Kopia and
Textual, and tells the maintainer when something needs a look. `docs/AI-TRANSPARENCY.md` says how this app is made with an AI, and
what each side brought.

### 2026.12.20.4

**You can choose the folder for your config backup again.** When you pressed "📂 Browse for the folder…" in 💾 Back Up Config Now…, the whole
app closed. Nothing was saved, and nothing was lost.

**The Setup Doctor no longer calls healthy syncs broken.** Since 2026.12.20.1 it showed red rows for a sync that has nothing to skip: a file was
"empty" and the sync "doesn't run". It did run. You don't have to do anything: the rows go away with this update. Your jobs stay as they are.

### 2026.12.20.3

**Saving a one-way sync could close the app.** Before it's saved, you're shown what it would copy and delete. With small folders that look
was sometimes over before its window had opened, and then the whole app stopped. Nothing was copied or deleted, but the sync wasn't
saved either. If that happened to you, set it up again.

On a slow computer, a long question could open at its last lines. It now always opens at the first. Your jobs stay as they are.

### 2026.12.20.2

**A mirror on a schedule stops again when most of its files changed.** You can set a mirror to stop and ask when most files suddenly
changed, which can mean ransomware. With the older rclone that Ubuntu 24.04 and 26.04 install, it only stopped when you started the sync
yourself. On a schedule it went on, and you weren't told. Now it stops both ways.

A scheduled sync also tells you again when it put back the earlier version of a file it couldn't replace. With a newer rclone, both already
worked. Your job files are written again once, after you say yes (settings format 45).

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

### 2026.12.10.254

**Add-ons have their own versions.** A fix to an add-on (Docker / Podman, firewall, WireGuard, the monitors, the disk
tools…) now ships as that add-on's new version — not as a new backupmanager.
- **⬆ Check for Updates** lists add-on updates separately ("🧩 Docker/Podman 2 → 3", with what's new) and **🧩 Update
  Add-ons** takes them; they're used from the next start.
- **Every add-on file is still checked before it's used:** the version this backupmanager was released with (built
  in — offline and first installs), or a newer one checked against the add-on list in the repository and, when you
  trust a signing key (🔏 Signed Updates), against the signed checksums. One that needs a newer backupmanager isn't
  offered. How it works: [docs/ADDONS.md](docs/ADDONS.md).
- **GitHub:** every version is published as a pre-release; milestones become full releases (the repo's "Latest
  release").
- Made safe before release (an independent review): an add-on list next to the script counts only in a real git
  checkout whose folder, list and add-on files are yours alone — a backupmanager.py downloaded into a shared folder
  like /tmp can never be made to load another account's add-on code; an add-on changed together with a new app
  version is never offered to older apps (it may use what's new); odd values in a list never crash the start-up.
- The security check's note on an unencrypted rclone.conf no longer suggests encrypting it stops programs running as
  you: with the password stored for jobs that run on their own, it doesn't — it protects copies that leave the
  computer.
- Tests: the guide's new app test no longer needs restic installed (it failed only on CI's Python-version runs).

### 2026.12.10.253

**🚀 Set Up a Backup can back up an app, a database or a virtual machine** — not only folders. "What should be backed
up?" starts with "What kind of thing?":
- **🐳 An app running in Docker / Podman:** pick a running compose app — its compose folder and the data folders its
  containers use are backed up, its database is dumped before every backup (and its live database files left out),
  and data kept in named volumes is named (root-only folders: not in a file backup — said, never silently skipped).
- **🗄️ A database in a container** (PostgreSQL, MySQL / MariaDB): dumped before every backup (the newest 7 kept),
  and the dumps backed up — no dump, no backup.
- **💻 A virtual machine:** its disks and definition, with a live snapshot, a pause or a shut-down while they're
  copied (a disk on a zvol or LVM volume is explained, not attempted).
- Then the usual steps — where, how often, the password — and the proof at the end (a few files restored and
  compared).
- Made safe before release (an independent review): the data folders an app's containers use are **ticked by you**
  (a media library may belong in its own backup), and a container that mounts `/` or your home folder never turns
  "this app" into "the whole computer"; an app's database is dumped even when it lives in a named volume; a stack in
  a root-owned folder (`/opt/<app>`) dumps into your home folder; a VM gets its base image too and only its own
  disks (not other VMs' in the same folder); a VM whose disks only root can read is explained, not "proven"; Docker
  that only answers to sudo is said up front; and a backup that couldn't read everything ends with ⚠️, not ✅.
- Kopia or tar picked in step 1 and a backup that must leave folders out by full path: you're asked to use restic
  for it, never switched silently.

### 2026.12.10.252

**Syncs show their progress like backups.**
- A running sync is listed under 🏠 Home › **⚡ Running now** (and in the top bar's ⏳ count) — started by its timer,
  by ▶ Sync now, or from another window — with its percent, and **📈 Show Progress** opens its live window: how much is
  copied, the speed, the time left, and the files it's on as it goes. ⏹ Stop works there too (rclone is stopped the
  safe way first).
- The numbers come from rclone itself while it runs (a sync's log is written when it ends). Two kinds can't report
  them, and say so instead of a bar: **rsync** syncs (rsync tells nothing while it runs; its log lists every file at
  the end) and syncs you chose to run **as root** (root's live numbers stay root's).
- From the review, before release: ⏹ Stop on a sync started here now stops **everything** it started — each
  destination runs on its own inside the script, and stopping only the script left them going (tested for real with
  two destinations); a sync's numbers are matched by its exact source and destination (two syncs from one folder never
  swap numbers — or a Stop); pressing ▶ twice keeps the first run listed; a root sync is stopped through sudo.

### 2026.12.10.251

**🚀 Set Up a Backup starts with the tool** (the owner's idea: each backup tool is a choice to turn on).
- Step 1 is "Which tool?": **restic** (recommended, always there) or Borg, Kopia or plain tar archives — picking one of
  those turns its plugin on (📦 More backup tools), and offers to install the program if it's missing.
- Then the guide is that tool's own: "Where?" lists only the places it can use (Borg: a drive, a folder or another
  computer — no cloud storage), and there's no "which tool?" in the middle any more. Borg over SSH says right away
  when borg isn't on the other computer, with the ways back.
- The proof at the end (the first backup, then 3 of its files restored and compared) now works for every tool.
- A plugin's preset (Immich) still starts at "where", with restic.
- From the review: a Borg backup that failed is never "proven" (its script's exit 1 is a failure — borg's own warnings
  are already 0); "Just run the first backup" no longer crashes for Borg, Kopia and tar (an old mistake, now on the
  main path); changing the tool keeps the place you typed when the new tool can use it; a tool's plugin is turned on
  when the job is made, not at step 1 (nothing is made before "Create it").
- **New: [docs/FILES.md](docs/FILES.md)** — every place backupmanager writes (in your home folder and, only for what
  needs root, outside it), what's in each, and what it never touches. Linked from the README.

### 2026.12.10.250

**🚀 Set Up a Backup ends with proof.** Its last step's first choice is now "▶ Run the first backup now and prove it
works": the backup runs with its progress window, then 3 of its files are restored into a temporary folder and
compared with yours. "✅ Your backup works" lists them; a failed backup or restore says so plainly — a backup you
can't restore from doesn't protect anything yet. The result is the same drill log 🧪 Restore Drill writes, so the 🛟
Recovery Scorecard counts the restore as proven from day one. "Just run the first backup" is still there.

**Restic is the backup tool for new jobs** (the owner's choice: every safety feature was being built four times).
- 🚀 Set Up a Backup offers restic. Borg, Kopia and plain tar archives are now 🧩 Plugins › **📦 More backup tools**:
  offered in the guide only when their plugin is on, and no longer switched on just because the program is
  installed.
- **Nothing changes for jobs you already have:** a Borg, Kopia or tar job keeps its plugin on, its page, its
  schedule, editing, restores and drills. Their scripts never needed this app to run.

### 2026.12.10.249

**📐 Storage limits you set, and a daily size check.**
- **Your own limit for cloud storage** (🛟 Recovery Scorecard › 💾 When Do the Destinations Fill Up? › 📐 Set a
  storage limit): pay-per-use storage — Backblaze B2, S3, Wasabi — has no size of its own, so nothing could say it was
  filling up. Set the most you want to store in a bucket (or an rclone remote, or another computer): the space left is
  your limit minus what your backups there measure, all of them together. Sizes are in the provider's units (2 TB =
  2,000 GB).
- **Warned, never stopped:** 3 weeks before it's reached, at 90 % and when it's over — once each, again only after it
  went back down. Backups keep running; to make the provider itself stop charging more, set its own cap too (Backblaze:
  Caps & Alerts). The check after you save a new job, the weekly summary and the monthly report count the limit too.
- **Sizes are measured every day** by the daily health check (it now runs when a limit is set, too): your restic and
  Kopia repositories (a read of their index — on B2 a few cheap requests, never a listing of the bucket), tar archives
  on a local disk, and the folders each backup copies (30 s at most each). The window shows what each backup copies
  next to what its backup holds. Borg repositories and root's plans are still measured only with 📏 (Borg would hold
  a lock a running backup waits for; root's need your password). The measuring reads without a lock (a running
  backup's clean-up never waits for it), never asks for a password (an encrypted rclone config uses its stored one),
  gives each repository 5 minutes at most, runs after the day's other alerts, and writes only a file of its own
  (`measured.json`) — never your settings, so nothing you change in the app meanwhile is undone.
- Repositories several jobs share (Backrest plans often do) are counted once; a limit alert that couldn't be sent
  (no network after a boot) is tried again the next day.
- Tests: the lint check installs on Python 3.10 too (.248's CI failed there only: the pyflakes it pinned needs 3.11).
- **🚀 Set Up a Backup, first page:** the extra-folder box now says what it does — "You can also choose another folder
  here — it's added to what you picked above, or backed up on its own if you untick everything above" (it read like
  you could only pick one way).

### 2026.12.10.248

- **No more prices.** 🛟 Recovery Scorecard › 💰 Costs & Restore Times is now **⏱ Restore Times**: how long getting
  each backup back takes at your download speed. The built-in price list (B2, S3, Wasabi…) and the prices you could
  type in are gone: prices change, and a wrong figure in a backup tool is worse than none — your provider's price
  page has the real ones. The recovery runbook and `backupmanager.py restore-times` say the same (`costs` still
  works as its old name).
- **A check for code that would crash** (`tests/test_lint.py`, in CI): every file that ships is read for names that
  don't exist and variables used before they're set — the mistake behind the "Turn a container into a compose
  stack" crash fixed in .247, which no screen test reached. The add-ons are checked joined to the main script, the
  way they run.

### 2026.12.10.247

**Containers that write files as you (Docker / Podman add-on).** A backup runs as you, so it can only read files you
can read; a container running as root writes files your backup skips. Now:
- **➕ Run a new container** and **➕ New stack** ask whose its files should be, and default to you where the image
  is made for it: PUID/PGID for LinuxServer and hotio images; under Podman `userns_mode: keep-id` (plus
  `user: "0:0"` for LinuxServer images). Plain images under rootless Podman need nothing: root inside is you outside.
  Its folders are made by you before it starts (a folder Docker makes is root's).
- `user: "you"` for any other image is your choice, not the default: not every image starts that way (the official
  nginx doesn't — tested). A new stack gets the line written with a `#` in front, and how to switch it on.
- **Enter on a container › 🧑 Make the files it writes yours** says who owns what it writes now, what to add to its
  compose file, and the one-time command that gives the files it already made back to you — shown, never run, and
  only for a folder of yours (inside your home or the stack's folder): never for `/`, a system or a shared folder.
- **The compose check** flags a service that writes into your folders as root, with a 🪄 fix for `user:` (not for
  read-only mounts, the Docker socket or the clock: `user:` would cut Traefik or Portainer off from the socket).
- Under Podman a new container's image is pulled first, so its own user is known (it decides keep-id).
- The 🔍 permissions check points to the new guide when it names a container.
- Databases are left alone on purpose: they write as their own user; back them up with a dump step.
- **Fixed:** 🧩 Turn a container into a compose stack failed before doing anything (a variable used before it was
  set) — with or without "switch over now".

Why these ways, tested for real on rootless Podman with a LinuxServer image: PUID alone wrote files as a sub-id that
neither you nor root owns; keep-id alone, or PUID=0, broke the app; keep-id + `user: "0:0"` + PUID gave your files
and a working app (with `podman-compose` too).

### 2026.12.10.246

**The trim, part 6 (the last): Home shows three things.**
- Three buttons: **♻️ Get a File Back**, **🚀 Set Up a Backup** and **🛟 Am I Protected?** (new: it opens the Recovery
  Scorecard; before, it was only a menu path). Your backups and sync jobs are listed under them, and "Running now"
  shows only while something runs.
- Moved off Home (still in ≡ Menu, unchanged): the mounts and remotes lists and the 🔔 Notifications button. Home no
  longer checks every remote over the network every 5 minutes.
- The welcome text is shorter.

### 2026.12.10.245

**The trim, part 5: partitioning, Wipe and NUKE are an add-on** (🧩 disk tools).
- Moved: new partition tables, adding and deleting partitions, guided partitioning, 🧨 Wipe and ☢ NUKE. Their buttons
  stay on the Disks page and offer to turn the add-on on; you're told once at the next start.
- **Still built in, on purpose:** 🧹 Format, the 🖥 partition editor (`cfdisk`), 💿 the bootable USB, new ZFS pools and
  Btrfs filesystems, and every read-only view. Replacing a failed disk means preparing a new one before restoring,
  often on a rescue computer that may be offline and can't download an add-on, so what's needed for that stays in
  the one file.
- A new ZFS volume without the add-on is offered a plain format (whole volume) in place of a partition table.

### 2026.12.10.244

**The trim, part 4: the remote health monitor is an add-on** (live CPU, memory, disks and network of your other
computers: useful, but it isn't backups).
- **If you picked hosts to watch,** it stays on: its checked file is fetched once at the next start, with a note.
- **If you never did,** the 📈 Health Monitor tab under SSH stays where it is and offers to turn the add-on on when you
  open it.
- Nothing ran in the background before, and nothing does now: it only looks while its page is open. The SSH pages
  (keys, hosts, sessions, file copies) and the recovery scorecard's look at your other computers' backups stay core.

### 2026.12.10.243

**The trim, part 3: the uptime monitor is an add-on** (as decided in the trim: it watches other things, not your
backups).
- **If you use it** (monitors, or the status web page), it stays on: the app fetches its checked file once at the next
  start and says so. Your monitors keep running. If you'd turned its page off, the page stays off; only the file its
  timer needs is fetched.
- **If you never used it,** its page leaves the menu; 🧩 Plugins › Uptime monitor brings it back.
- **If you use monitors: open (or restart) backupmanager once after this update.** That's when it fetches the
  add-on's file. Until then the checks wait.
- **The every-minute checks never download anything.** They run the add-on's file from your computer. If that file is
  missing or doesn't match this version for more than 20 minutes, the checks don't just stop quietly: you get an
  alert (once a day) and a ❌ row in 🩺 Setup Doctor saying open backupmanager once to fetch it. Alerts from root's
  jobs (the 📮 outbox) still go out either way. The status web page waits quietly instead of restarting over and
  over, and starts again on its own once the file is back.
- Turning the Uptime page off later keeps the add-on's file up to date while your monitors still run.
- Still core, with or without the add-on: `backupmanager status`, the health report's view of your backups, and the
  alert when a backup suddenly changes far more than usual.

### 2026.12.10.242

**The trim, part 2: the practice lab is retired** (as decided in the trim: it taught the app, it didn't back
anything up, and its throw-away VMs were a lot to keep safe). It may carry on in a separate learning project.
- Gone: the 🧪 Practice Lab page, its exercises and guide window, and `backupmanager-lab` (it now only says the lab
  was retired). The recovery rehearsal stays: it's still in the same add-on.
- **Nothing is left running behind your back:** if the lab's VMs or network are still on this computer, 🩺 Setup
  Doctor shows a ⚠️ row. Its fix runs the lab's own remove script (or the same `virsh` commands, shown) after you type
  "I agree". Only the lab's own VMs (lab-main, lab-nas, lab-cloud, lab-desktop) and its `bmlab` network are touched.
- The lab's folder (default `~/backupmanager-lab`) is **never deleted for you**: it's a folder you chose, so the
  Doctor lists it with the command to remove it yourself.
- New passwords the app makes are always strong random ones now (inside a lab VM they used to be the lab password).

### 2026.12.10.241

**The trim, part 1: the AI assistant is retired** (as decided in the trim: it wasn't part of what this app is for).
- Gone: its settings (🩺 Setup Doctor › 🤖 AI Assistant), the "🤖 Explain…" entries on jobs, monitors and the health
  report, the automatic explanations after a failure, and the AI summary in the weekly report.
- **Nothing is left behind:** at the next start the app deletes its API key file from this computer and drops its
  settings, and says so once. The key may still work at your AI provider: if you made it for backupmanager, revoke it
  there.
- Everything else works as before.

### 2026.12.10.240

**An extra wall around syncs root runs: your home folders hidden from them, or read-only.**
- A one-way or copy sync root runs on a schedule now has systemd's `ProtectHome=`: between folders on this computer,
  none of them in (or holding) a home folder, with no before-sync steps, your home folders, root's and `/run/user`
  are hidden from it; any other one-way or copy sync that writes nothing into a home folder sees them read-only: it
  can read, never change (everything stays visible, so a mirror of `/` never sees `/home` empty).
- Left as before, so nothing breaks: two-way syncs (their saved listings), and syncs that write into a home folder
  (a destination, or a before-sync step's dump folder).
- Tested for real in a throw-away VM: a mirror, a two-way sync and rsync with the home folders hidden; the read-only
  one copies your folder and can't write to it.
- Settings format 40: existing jobs are asked once to have their files rewritten (root syncs pick up the wall).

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

### 2026.12.10.234

**Backups no longer leave files out quietly.**
- **A run that made its backup but couldn't read some files now says so with ⚠️**, as its own warning alert, instead
  of a note tucked inside the green "completed" message (which you never saw if you'd switched success alerts off).
  The job tables, the Home health list and the health report show it as ⚠️ too. Restic, Borg, Kopia and tar jobs.
- **📄 A report of what wasn't backed up, and why**, attached to that alert (Discord, email, ntfy, Apprise) and under
  Logs › 📄 Skipped Files. Each item is sorted by reason in plain words (only another user, often root, may read it;
  the disk couldn't read it; a folder isn't there; it changed or vanished during the run) with what to do about it.
- **The reports clean up after themselves:** the newest 5 per job, none older than 30 days, and all of a job's
  reports are removed as soon as a run of it skips nothing.
- **A restic run that exits with "some files couldn't be read" is always reported**, even when restic words it in a
  way the app didn't recognise.
- **File history fix:** a file that was there but couldn't be read (root-only) was recorded as one backupmanager had
  made, so putting "the original" back would have deleted it. It isn't recorded any more.
- Why: see [docs/DECISIONS.md](docs/DECISIONS.md), "Files a backup can't read". Next in the same direction: imported
  Backrest plans, the config backup and syncs; a check when a job is saved; and a way to read root-owned files.
- Settings format 34: existing jobs are asked once to have their files rewritten.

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

### 2026.12.10.228

Fixes from a power-cut and network-drop test in throw-away virtual machines: every kind of job was cut off
mid-transfer by pulling the plug twice, and the network was dropped silently for 30 seconds, 5 minutes and 30
minutes. **No data was lost or damaged anywhere**: every repository passed `restic check`, every sync matched its
source, and ZFS replication resumed where it was cut off. Backups on timers caught up within 1–2 minutes of the
restart. What it found:
- **A lock left by a run that was cut off no longer blocks the clean-up.** Restic leaves a lock behind when a run is
  killed. Your own backups then waited 10 minutes at every run, and imported Backrest plans failed to remove old
  snapshots at every run, so the repository kept growing. Now each run removes such a lock on its own, but only when
  *every* lock there was made on this computer and is clearly left over: over 30 minutes old (a run still going renews
  its lock every 5 minutes), or no longer held by a running restic and made before this restart (or no restic runs
  here at all). Another computer's lock is never touched, nor anything while another user's restic runs, a restic in a
  container could be using it, or the system hides other processes. Before, this only happened when no restic at all
  was running on the computer, and after a restart every timer starts at once, so it never did.
- **A sync no longer shows "⏳ running" after a power cut.** It shows "⏹ stopped before it finished" when the run
  started before the restart or no process runs it any more; the next run picks it up.
- **A silent network drop is noticed in about 3 minutes, not 15**, for restic over SFTP and for ZFS/Btrfs
  replication (SSH keepalive, as rsync and Borg already had). Replication keeps its resume point, so the next run
  carries on. Restic versions that don't know the option are left as they were.
- **Saving a scheduled backup (restic, Borg, Kopia, tar) tells you when it only runs while you're logged in** (lingering off), with the one
  command that changes it. Until now only the Doctor said so.
- Settings format 31: your job files are written again once, so existing backups, Backrest plans and replications
  get these fixes.
- Still to come: scheduled syncs move from cron to systemd timers, so a sync missed during a power cut runs after it
  (cron skipped it; see `docs/DECISIONS.md`), and a watchdog for jobs that stop making progress.

### 2026.12.10.227

Backrest fixes, part 2 (from the import test campaign). Plans imported earlier keep working as they are; nothing in
their scripts changes, so no rewrite is asked for.
- **Importing a plan again never duplicates or drops it:**
  - a plan merged into another job is seen as already here (it runs as one of that job's destinations) — it isn't
    offered again; importing it anyway is skipped with a note ("split it off there first"), not a second job with its
    own timer on the same repository;
  - the job it's already in is updated in place: only where the plan's data lives and how to reach it is refreshed
    (repository address, login, folders); everything you decide here stays — schedule (a merged one too), retention,
    timer on/off, alerts, excludes, check, tags, merged destinations, real folders, pre-backup steps, drill, limits,
    📸. Where Backrest's schedule, retention or excludes differ, a note says so (yours are kept: a re-import never
    thins more history or stops a running timer);
  - the old job is only replaced once the new one is installed; if that install fails, the old job's files are put
    back, so what runs is what's shown;
  - the same repository written another way (`/srv/repo` and `local:/srv/repo`), or a remote renamed when your rclone
    setup was adopted, counts as the same (matched by Backrest's repository id too).
- **Backrest still running:** the Doctor notes (ℹ️) when Backrest runs on this computer while plans moved here are on
  — if it still runs them too, both back up and both thin the same snapshots (each keeps half the history). It can't
  see which plans Backrest still runs, and it may not see a Backrest started by root where other users' processes are
  hidden.
- **Merging onto a faster schedule:** the preview says when a plan's "keep the last N" would cover less time (a daily
  plan now running every 6 hours keeps a quarter of the history) and the number that keeps the same history.
- **Splitting a merged plan brings back its repository check** (the merge had taken its timer away); a note says the
  pre-backup steps stay on the plan it was merged into.

### 2026.12.10.226

Backrest import fixes (from the import test campaign). Plans imported earlier keep working as they are; only the
weekly prune marker of their scripts changes (see the last point).
- **Schedules systemd refused are converted right:** every 2 days (`*/2` in the day of the month), every 3 months,
  "every 48 hours", "every 40 days" made timers systemd won't run. Days and months now count from 1, 24-hour steps
  become days, longer gaps become monthly or daily, and every result is checked with `systemd-analyze calendar`
  first — anything it wouldn't take becomes daily, with a note. Where that runs more often than Backrest did, "keep the
  last N" is raised so the same stretch of time is kept (36 hours with keep-last 30 → keep-last 45).
  A cron that says "the 1st OR Mondays" (cron's rule when both are set) isn't squeezed into "Mondays that are the 1st"
  any more. A plan whose clock is UTC in Backrest runs at that same moment here.
- **A repository's own thinning rule is used:** in Backrest it overrides the plans' (the plan's own rule was never
  used then), so the importer took the wrong one — e.g. "keep the last 3" where Backrest kept everything. Only when
  Backrest really runs it (a cron or a frequency set) — a rule it has switched off isn't used.
- **Odd configs never crash the import:** a plan that can't be read is named and left out; one path written as text,
  hooks that aren't objects, numbers written as text, `null` rules — all read safely (an unreadable rule keeps
  everything). A second Discord hook, repository hooks, `skipIfUnchanged` and `commandPrefix` are listed as not
  migrated; a Docker-volume plan without folders is refused (nothing to back up), not saved to fail at every run.
- **Cache folders stay out, as in Backrest:** Backrest always passes `--exclude-caches`; newly imported plans do too.
  (Plans imported earlier are left as they are — add it under their flags if you like.)
- **A check that reads 0.5% of the data reads 1%** (it was cut to none).
- **Each plan prunes on its own schedule marker:** two plans with the same Backrest id (two Backrest setups) shared
  one, so only one of them was ever pruned. Settings format 30: plan scripts are written again once (asks for sudo);
  the first run after it may prune once more than usual — that only frees space.

### 2026.12.10.225

- **A two-way sync stops when many files were changed or deleted on one side** — what ransomware encrypting a folder
  looks like. rclone's own stop only fired when *every* file changed (or many were deleted); a folder partly
  rewritten went straight to every other computer (kept aside there for 30 days, but spread). Now each folder on
  this computer that a two-way sync covers is compared with its list of the day: when more than 30% of the files
  it already had were changed or deleted (in a folder of at least 20 files), the run is held — nothing changed, the
  first changed files named in its log, one alert — and you decide in backupmanager: approve it once after a look
  (what's overwritten on the other side is kept aside), or **↩ bring the files back from the other side** (that side
  made the same as the other again; whatever is replaced there is moved into a hidden kept folder, never destroyed).
  Comparing with the day's list, not only the last run, also catches encryption spread over many small live runs;
  the day's list isn't renewed while many files changed since the last one, so slow encryption can't become the new
  normal a day at a time. New files don't count; small folders never hold; a listing that fails or a change of what
  the sync leaves out never raises it; everything deleted keeps its own hold. The lists are private (root's syncs
  too). (A setting `sync_change_hold_pct` changes the share; 0 turns it off.) Bring-back for root-run syncs: by
  hand for now.
  - Why a hold and not just a warning: a warning after the copy can't undo it on the other computers, and a hold
    costs one look when you reorganised a folder on purpose.
- Settings format 29: sync scripts are written again once (asks for sudo for root ones).

### 2026.12.10.224

- **What the other side can't do is checked before a sync is saved** (looked at for real, when a job is new or its
  places or mode change):
  - a remote that keeps neither file times nor checksums — Seafile (its own rclone type and WebDAV alike, tested on a
    real Seafile server) and many WebDAV servers: a file edited without changing its size is never noticed there.
    One-way: a note (fine for photos and movies, not for documents). Two-way: turn on "compare files by checksum", or
    agree by typing — an edit like that would be lost silently;
  - a WebDAV place it writes to where a test file can't be moved (a proxy in front dropping the port): every
    overwrite, rename and delete would fail there too — said before it's saved, not after a run that looked fine.
    The test file goes into `.backupmanager-kept/` (no sync carries it) and is always removed.
- **A sync into an almost-full disk isn't started** (a folder on this computer, less than 2 GB or 0.5% free): a sync
  that fills a disk leaves half-written files, and a full system disk stops the whole computer. Its status and an
  alert say why (the alert at most once a day); it runs again next time — its first run too, checked on the disk the
  new folder will be on. A run skipped after waiting for another job writing into the same folder now alerts too.
- **Syncs run at lower priority:** lower CPU priority, and lower disk priority where the disk's scheduler supports it
  (many SSDs and NVMe drives don't use one) — not the "idle" class, which a busy disk could starve for hours.
- **A speed limit per sync** (MB/s, optional): leaves room on a slow upload line. Empty = none.
- Settings format 28: sync scripts are written again once (asks for sudo for root ones).

### 2026.12.10.223

- **A new mirror's safety check is shown while it runs.** Before a new one-way sync is saved, a practice run (dry
  run) works out what its first real run would copy and DELETE — that used to happen unseen (a line in the status
  bar, a row in ⚡ Active Running Sync Jobs), so the new job seemed missing for minutes on a big folder. Now a box
  says what's going on, counts what it finds as it goes, shows how long it's been running and has ⏹ Cancel
  (nothing is saved, and you're told so); the row in ⚡ Active Running Sync Jobs says "👁 preview (dry run) —
  nothing is changed". The old 10-minute limit on that check is gone (Cancel instead).
- **Two jobs never write into the same folder at once.** A mirror and a copy into one folder, or a two-way sync and
  another job on its folder, would overwrite each other's files part-way. Now the second waits for the first (at
  most 60 minutes, then that run is skipped and its status says why). Reading the same folder at once isn't held
  up. It's the same folder by name: a folder inside another, or one place reached by two names (a link, a second
  mount), isn't covered. Root jobs and your own jobs each wait for their own kind (they keep their locks apart on purpose: a lock file
  both could open would let one block the other at will).
- **The space check counts what a sync's destination already holds.** A mirror to a place that already has the
  files from earlier syncs was told "the first copy won't fit" (it compared the whole folder with the free space);
  files already there aren't copied again, so now only what's missing has to fit.
- Fixed before release (review): ⏹ Cancel pressed as the dry run ended still cancels; the box closes even when a menu
  was open on top, and quitting the app stops its dry run; rsync's own exit code 13 isn't mistaken for "another job
  was writing"; locks are always taken in one order; your sync locks are yours alone (another account on the
  computer can't hold one to stop your syncs).
- **Jobs on the same folder starting within 5 minutes:** saving a scheduled sync says so and offers a free minute —
  or keep it as it is. Why a note and not a rule: running at once is safe (each 📸 run reads its own snapshot,
  writers wait for each other) and a fixed gap wouldn't catch a long backup or a live sync anyway; it only loads
  the same disk twice.
- **Proven on real ZFS (CI):** two 📸 jobs on one dataset started 0, 1, 2 and 3 seconds apart, and the same job
  overlapping itself — each reads exactly its own snapshot, neither stops the other, nothing is left behind.
- Settings format 27: sync scripts are written again once (asks for sudo for root ones), so every job takes part
  in the write lock.

### 2026.12.10.222

- **📤 Put your key on a computer you can't log in to yet.** A server that only accepts keys can't receive yours
  over SSH — but you can sit at its console. 🔑 Hosts & Keys › Enter on a key › 📤:
  - **⌨ one line** to type or paste at its console (copied to your clipboard, with the steps): makes `~/.ssh` with
    the right permissions, keeps a dated copy of `authorized_keys`, adds your key (twice is harmless), never
    glues it onto a key without a last newline, fixes SELinux labels, leaves the console's own settings alone;
    a disabled (commented-out) copy doesn't count; a LIMITED copy already there (a backup-only key) stops it and
    says so — sshd uses the first matching line, so it would stay limited;
  - **💾 a USB stick**: `authorize-<key>.sh` (short, says what it did and what's next; asks before adding a key
    for root), your `.pub` and a README with every step — finding and mounting the stick, running it, testing the
    login, and what to do on "Permission denied";
  - only the public key travels; a key label that could break out of the command is cleaned first.
- **🗝 Keys Allowed Here:** the keys other computers may log in to THIS one with — yours, and root's after your
  password once (a computer that backs up here often logs in as root): label, fingerprint, old/weak types, limited
  or "can do anything". Revoke one after a typed "I agree", with a dated copy kept and a warning that a computer
  backing up here with it stops.
- F1 help on the SSH page explains both.

### 2026.12.10.221

- **Security: root reads your folders with nothing of yours on the way (closes what 2026.12.10.220 left open).**
  A plan that backs up its real folders, and a one-way / copy root sync you agreed may read your folders, used to
  check each folder right before restic or rclone started — but something running as you could still rename the
  folder, or a folder above it, and put a link to a root-only folder there *while* it was read. Now the read runs
  in a private view: worked out from each folder's recorded real place (no links in it), the first folder on the
  way that you could change is covered by root's own read-only layer, the folders on the way are made again there
  by root, and each folder is attached from a handle opened and checked beforehand. Last, each path is checked to
  lead to its recorded place inside that view. Renaming or swapping folders of yours while it reads changes nothing.
  - restic still records the same paths: your snapshot history continues, nothing is uploaded again;
  - with 📸, the same happens inside the snapshot view;
  - **refused, with why and what to do** (rare): a folder of the job inside another of its folders (it's read
    through folders you can change — remove the inner one, it's backed up with the outer one anyway), and a folder
    of yours right inside a folder everyone shares, like `/tmp` (you may rename your own folder there);
  - **still not covered:** two-way root syncs you agreed may read your folders keep the check from .220 (rare; a
    two-way sync writes back into both sides through many steps — shielding it safely is a bigger change).
  - Tested for real (root, CI), each swap made by an ordinary user while root reads: the folder itself, a folder
    above it, and the folder a link of root's leads to — root still reads the user's files, never the secret; a
    folder name with a space works; the two refusals above; a whole real-folder plan backs up at its usual path.
  - Found by two security reviews of this release before it went out.
- Settings format 26: plan and root-sync scripts are written again once (asks for sudo).

### 2026.12.10.220

- **Security: root never follows a folder of yours that was swapped for a link.** A Backrest plan runs as root and reads
  folders you own (shown at Backrest's container paths, or read directly). Something running as you, malware say,
  could replace one of those folders with a link to `/root` or `/etc`, and the next root backup would copy root-only
  files into a repository you can read. The same was true for a root sync you'd agreed may read your folders. Now:
  - when a plan is saved, each folder's real location is recorded in its root script;
  - at every run, root opens that exact place (a folder, nothing else), checks what it really opened, and mounts
    that very folder (container paths), so nothing can be swapped between the check and the mount — airtight, 📸
    included;
  - **not airtight yet:** plans on their real folders and agreed root syncs are checked right before restic or
    rclone starts, but a folder (or a folder above it) swapped *while they run* isn't caught, and 📸 doesn't change
    that (a snapshot freezes what's inside a folder, not the path to it). The next release pins those folders for
    the length of the run, so they can't be renamed or swapped at all;
  - each folder's real place is worked out as root sees it; a first record (scripts from before this version) that
    leads into the system's own folders (/etc, /root, /var/lib, /var/backups…), into another person's home, or that
    root sees somewhere else than you do, is shown to you first;
  - a folder that now leads elsewhere is refused (not backed up) and the alert says why; 📸 snapshots are only taken
    when every folder is still in place, and a link planted inside a snapshot can't point the view elsewhere;
  - a folder that was already reached through a link when the plan was saved (a home folder that's a link, say)
    keeps working.
- **If you move a folder yourself:** open the plan or the agreed root sync and save it (✏️ Edit › Save). It shows what changed ("was …, now …")
  and asks for a typed "I agree" before root backs up the new place. "Rewrite All Job Files" never records a moved
  folder silently: it stops and points you to ✏️ Edit › Save. Cost: a folder you moved isn't backed up until you
  save the plan again.
- **Security fix (existed since 2026.12.10.213): a 📸 view could be pointed at a system folder.** Between taking the
  snapshot and showing it, the folder of yours it's laid over could be swapped for a link (to `/etc`, say); the view
  then laid your snapshot over that folder, and a planted library could get code run as root inside the backup's
  view. Now both ends of each view mount are opened, checked and mounted as they are; a swapped folder is refused.
  For 📸 syncs, the folder is checked before the snapshot is taken. (Found by the security review before release.)
- Settings format 25: plan and root-sync scripts are written again once (asks for sudo), so existing jobs get this.
- Tested for real in CI: a plan (container paths and real folders) whose folder is swapped for a link to a root-only
  folder is refused and nothing of the secret reaches the repository; a folder reached through a link since it was
  saved keeps working; an agreed root sync with a swapped source copies nothing; a folder swapped between the
  snapshot and the view is refused.

### 2026.12.10.219

- **Fixed: a 📸 sync to several destinations could stop with exit 97 on one of them.** A sync's destinations run at
  the same time, and each copy mounted the snapshot in a private view of its own; two mounts of one snapshot at the
  same moment collided, so one destination stopped with "couldn't show the snapshot — nothing was backed up" (the
  others synced fine). Nothing was lost; that destination just wasn't updated that run. Now the snapshots are mounted
  once per run, in one private view that every destination and check enters (`nsenter`). Backrest plans use the same
  single view. If even that view can't be set up, the run backs up the live files and the alert says why, instead of
  stopping. A run that's killed leaves its view behind; the next run ends it with the leftover snapshot.
- Tested for real in CI: a root sync to three destinations at once, with rclone and with rsync, all from the snapshot.
  (The first test had one destination, which is why this slipped through.)

### 2026.12.10.218

- **Docker: stacks run by a manager (Dockhand, Dockge, Portainer…) are found in their real folders.** A manager that
  runs compose from inside its own container records that container's paths in the stack (`/app/data/stacks/x`), not
  the folder on this computer. So the stacks folder counted those stacks as living elsewhere ("14 not in there yet",
  though they were), and ▶ Up / Edit from here couldn't find their compose files. Their real folders are now found
  through the manager container's own mounts.
- Such a stack is never moved by this app: its row says "(run by dockhand)", and the move points you to its manager,
  which would otherwise lose track of it. ▶ Up, ⬆ Update, ♻ Restore and 🗑 Delete on it first say to do it in the
  manager, and need a typed "I agree" to go ahead from here: done from this computer, compose reads the stack's files
  from a different path, so `./data` can point to another folder (the app could come back on different data). Restart,
  logs and ⏹ Down work as before. "Update every running stack" leaves managed stacks to their manager and says so.
- If several containers mount something at the same path, the one that controls Docker (the manager) is the one
  used; if two real folders still fit, nothing is guessed ("more than one container could hold its folder"). A stack
  whose recorded folder exists nowhere on this computer (an old Dockge path, say) is marked "its folder isn't on this
  computer" instead of "outside the stacks folder". The manager is remembered while a stack is stopped, and a refresh
  that can't look at the containers never overwrites the real folder found before. (Found by the review before
  release.)

### 2026.12.10.217

- **📸 Sync from a snapshot (ZFS), for root one-way and copy syncs.** The same idea as for Backrest plans: after the
  pre-sync steps, the source folder (and every dataset nested inside) is frozen in a ZFS snapshot, every destination
  copies from it at the usual paths, and it's removed afterwards. What a pre-sync step paused runs again right after
  the snapshot. If one can't be taken, the live files are synced and the alert says why. Tick it in the sync's editor
  (next to 🗄️ Pre-sync Steps). Only for syncs root runs on a schedule (making a snapshot needs root), one-way or
  copy (a two-way sync writes back into the folder, and a snapshot is read-only), from a folder on this computer.
  Live syncs don't get it on purpose: their runs are small and frequent, so there's little to gain and a lot of
  snapshot churn. A sync without it gets exactly the script it had.
- **"Pause" first, not "stop".** The pre-backup and pre-sync step now reads "⏸ Pause containers while it runs", and
  pausing is the first, recommended choice; "⏹ Stop them instead" is second, for an app that really needs a clean
  shutdown. A backup tool announcing it will stop your apps sounds alarming; most of the time a pause (frozen in
  place for the moment it takes) is all a consistent copy needs. Existing steps keep whichever you chose.
- With 📸, the checks that protect a mirror's destination (a source that suddenly emptied, how many files would be
  deleted) read the same snapshot as the copy, never the live folder next to it. Anything mounted inside a folder
  that 📸 can't freeze is refused with the reason; only its own ZFS datasets, network mounts (left out anyway) and
  the kernel's own are allowed, since the snapshot would hide anything else and a mirror would delete its copies.
  Switching a 📸 sync to two-way or to your own crontab is refused instead of silently reading live files. (Found by
  the review before release.)
- Tested for real in CI: a root one-way sync's own script, with rclone and with rsync, from a ZFS folder with a nested
  dataset, synced from the snapshot, with nothing left behind; a tmpfs mounted inside a folder is refused.

### 2026.12.10.216

- **Doctor: "its root-only files weren't checked" explained, with a button.** A root job (a Backrest plan, say) keeps
  its repository password and its script in folders only root may open: that's what keeps them safe from anything
  running as you. The Doctor runs as you, so it can only look there with sudo, and it never asks for your password
  by itself; it said "weren't checked" in words that read like a warning. Now the note starts with "not a problem",
  and Enter on it › 🔧 Check now (sudo) asks for your sudo password once and checks every root job's files: the note
  goes away for that check, or becomes a real finding (❌) if something is missing. It comes back on a later check
  once sudo has forgotten your password (usually after 15 minutes), still marked "not a problem".
- **📸 in the plan editor, clearer.** The option now sits right above the 🗄️ Pre-backup Steps button, where a pause
  step is added. The two-pool note appears only when the plan's folders really are on two pools: it names them,
  says why a pause helps, and gives the exact clicks (🗄️ Pre-backup Steps › ⏸ Stop containers while it runs › tick
  the app's containers › ⏸ Pause them). Its box reads "I'm sure no app writes to both, so don't remind me".
- **Doctor: read any finding in full.** The table cuts long findings off. Enter on any row › 📖 Read the whole finding
  shows all of it: what's wrong, what to do, and which job it's about.

### 2026.12.10.215

- **📸 for plans whose folders aren't all on ZFS.** A plan backing up, say, an app's data on ZFS and a few config
  folders on the system disk (ext4) couldn't use 📸 at all, and the Doctor didn't suggest it: every folder had to be
  on ZFS. Now the folders on ZFS are frozen in the snapshot and the others are read live, as they always were. The
  log of each run, the note when you switch 📸 on, and the Doctor name which folders are which. Only a plan with no
  folder on ZFS is turned away. (A disk of another kind mounted *inside* a ZFS folder still can't be frozen with it;
  such a run backs up the live files and says why.)
- Tested for real in CI: a ZFS folder and an ext4 folder in one run; the ZFS one comes from the snapshot, the other is
  read live, and the log says so. And a copy of a real setup: a plan saved by the first import (2026.12.03.30, with
  only the keys it wrote), merged to four destinations, Backrest container paths for an app's data on two pools and
  three config folders on the system disk. Run without 📸 and then with it, every destination kept the same paths,
  restic continued from its previous snapshot, and nothing was left behind.
- The switch-on check now also refuses a disk of another kind mounted inside a ZFS folder (the script would turn it
  away at every run).

### 2026.12.10.214

- **📸 Plans on two ZFS pools: a pause step is suggested.** ZFS freezes datasets at one moment only within a pool;
  folders on two pools (for example an app's database on one and its files on the other) are snapshotted one right
  after the other, a moment apart. If the app writes in between, the two can disagree slightly. When you save a 📸
  plan like that, and in the Doctor, you're now told so, with the fix: a pre-backup step that pauses the app's
  containers (🗄 Pre-backup Steps › ⏸ Stop containers while it runs › ⏸ Pause them). With 📸, the app is frozen only
  while the snapshots are taken and runs again right after them, usually a second or two. Not suggested when the
  folders are on one pool, when the plan already pauses or stops something, or when you tick "no app writes to both
  pools" in ✏️ Edit. (If at some run a snapshot can't be taken, the live files are backed up and the app stays
  paused until that backup ends, as without 📸: the copy stays consistent.)
- **Fixed (from 2026.12.10.213):** with 📸 on, the pre-backup steps' *after* actions ran right after the snapshot,
  together with starting paused containers again. One of them is "send the woken NAS / server back to sleep": a 📸
  plan that wakes its backup server first could put it back to sleep before the backup was written. Only paused or
  stopped containers and VMs are started early now; the after actions wait for the end, as always. (Plans pick this
  up when their script is written again: the Doctor offers it for plans with 📸 on.)
- docs/BACKUP_OPTIONS.md: databases on a snapshot (what a dump still adds) and two pools.

### 2026.12.10.213

- **📸 Back up from a snapshot (ZFS), for Backrest plans.** A backup reads files one by one while they keep changing,
  so a big one can capture a folder half-reorganised, or an app's database and the files it points to from
  different moments. With this on (✏️ Edit the plan › 📸), the plan first takes a ZFS snapshot of each folder: an
  instant, read-only copy of every file at one moment. That includes every dataset nested inside, frozen in the
  same atomic `zfs snapshot` (per pool: folders on two pools are taken one right after the other, and the log says
  so). The plan backs up from it, then removes it. Apps keep running.
  - The backup sees the snapshot at the usual paths (in a private view only the backup sees), so restic records
    `/home/alex/data/...` as always: the same retention series, the same parent snapshot, the same restores.
  - The snapshot is taken after the pre-backup steps, so a database dump is in it. A dump is still the best copy of
    a database; the snapshot gives everything else one moment.
  - **Shorter downtime:** what a pre-backup step paused or stopped for a consistent copy (a container, a VM) is
    started again right after the snapshot, not after the whole backup. The snapshot already holds it, so the app is
    down for seconds instead of the length of the upload.
  - Only each folder itself is shown from the snapshot, never its whole dataset: a repository or cache next to the
    folder on the same dataset stays writable. `/` itself can't be shown from a snapshot and is refused, as is a
    folder holding restic's cache or temporary files. Two runs of one plan at once (a manual one next to the
    timer's) leave each other's snapshots alone.
  - When a snapshot can't be taken at a run (a folder not on ZFS, another kind of disk mounted inside), the live
    files are backed up as before and the alert says why. If a snapshot is taken but can't be shown, nothing is
    backed up from it: never the live files under a "from a snapshot" label.
  - A run that's killed halfway leaves its snapshot; the plan's next run removes it first.
  - The Doctor suggests it (💡) for plans whose folders are all on ZFS. It's off by default, and a plan without it
    gets exactly the script it had (nothing to rewrite).
  - ZFS only for now; root one-way syncs come next, Btrfs after that. Your own restic, Borg, Kopia and tar jobs run as
    you, and snapshots need root.
- Tested for real in CI on throw-away ZFS datasets three levels deep: a change made during the backup isn't in it,
  nested datasets' files are backed up at their usual paths, restores give the snapshot's content, nothing is left
  behind (also after a `kill -9`), and a folder not on ZFS or an ext4 disk inside is refused. A plan's own script
  backs up from a snapshot both at its container path and at its real folders, and starts what a pre-backup step
  paused right after the snapshot. A repository next to the folder on the same dataset stays writable, and two
  folders of one dataset come from its one snapshot. Two reviews found six problems first, all fixed.
- docs/BACKUP_OPTIONS.md describes it as released.

### 2026.12.10.212

- **Imported Backrest plans now back up nested filesystems inside their folders.** A plan that backs up a folder at
  Backrest's container path (e.g. `/immich`) shows the real folder there with a mount that exists only for the
  backup. That mount was a plain bind, which doesn't carry along anything mounted *inside* the folder. So a ZFS
  dataset nested in it (say `~/data/media/movies` inside `~/data`), or a Btrfs subvolume or another disk *mounted*
  inside it, appeared as an empty folder and was backed up empty, without a word. Backrest itself didn't have this
  problem, because Docker's mounts include what's nested. The mount is now recursive (`--rbind`). What isn't your
  files is still left out, and the log says which: network and cloud mounts, system and temporary filesystems,
  automount points, and FUSE mounts someone mounted as themselves (a locked vault, which even root can't read).
  If your plans' folders have nothing mounted inside them, nothing changes for you. If they do, the next backup
  includes those files: it may take longer and add data, once.
- How to tell whether it affected you: take the folder *on this computer* that a plan's container path points to
  (backupmanager shows it next to the plan, e.g. `/home/alex/data` for `/data`), and on the computer that runs the
  plans run `findmnt -rn -o TARGET,FSTYPE | grep -F '/home/alex/data/'` (with your folder, ending in `/`; a space in a
  name shows as `\x20`). Each line is something mounted inside it: local ones (zfs, btrfs, ext4, xfs…) are what was
  missing. Its files are missing from the
  backups the plan made since it was imported into backupmanager, and are included from this version on.
  (Snapshots Backrest itself made earlier have them. Plans switched to their real folders with 🔁 were never
  affected.)
- Settings format 24: plan scripts are written again once (needs sudo, as always for root jobs).
- Tested for real in CI on a throw-away ZFS pool: a plan with a nested dataset backs up its files at the container
  path, and nothing stays mounted afterwards.

### 2026.12.10.211

- **Docker and Podman: one folder for all your compose stacks.** The first time you open the page, it asks where your
  stacks live: one folder, one subfolder per stack (e.g. `/srv/stacks/jellyfin/compose.yaml`, with its `.env` and
  `./data` next to it). Why: one backup of that folder holds every stack's compose file, settings and data, and a
  rebuilt computer gets them all back from one restore. It's remembered, and used for new stacks, "run a container
  as a stack" and the backups. Right after choosing it, you're offered a backup of the whole folder. Change it any
  time: ☰ Actions › 🧩 Compose stacks › 📁.
- **Stacks living elsewhere are marked 📦, and can be moved in**: Enter on one › 📦 Move it into the stacks folder.
  First, compose itself is asked where every path the stack uses would point from the new place (`compose config`,
  run from the folder, once as it is and once as if moved, with the same `.env` and every profile): bind mounts,
  build folders, secrets, and the settings env files give. Whatever would point somewhere else stops the move
  before anything is touched, whether it's written as the folder's full path, `~/…`, `$HOME/…` or `../…` (after a
  move those would start the stack on an empty folder; `${PWD}/…` and `./…` move with it). What the existing
  containers really have mounted must match too (they may have been made with another `.env` or an override), and
  leftover containers of services no longer in the compose file are named (remove them first). A
  stack with containers (stopped ones too, checked again just before) is taken down, its folder moved (same disk: a
  rename, nothing copied), and a running one started again from there under the same project name, so its named
  volumes and networks stay its own. If it doesn't start from the new place, it's moved back and started as before.
  Also refused up front: another disk (copying data, including files only root can read, is left to you, with the
  commands), a folder you can't write in, a folder that's a link, a stack of that name already there, or a compose
  that can't do this (Ubuntu 24.04's podman-compose). Moving a stack with containers asks for a typed "I agree" (an
  outage). The services that were running are exactly the ones started again. Afterwards, backups of any kind
  (restic, borg, kopia, tar, Backrest plans, syncs either way) that covered its old folder, or a folder in it, and
  now miss it are named.
- The stacks folder can't be a system folder (`/etc`, `/var/lib/docker`…), and the backup offers say how many of your
  stacks the folder actually holds (until they're moved in, a backup of it doesn't cover them).
- Tested for real: the path check with the real `docker compose` (here and in CI), and a running stack with a named
  volume moved in CI (it's back up from the new folder with the same volume).
- New: [docs/BACKUP_OPTIONS.md](docs/BACKUP_OPTIONS.md), linked from the README. It explains, in plain words, the
  backup options that need more than a line: backing up from a ZFS / Btrfs snapshot (the next release), database
  dumps, the deletion hold, one folder to several destinations, hard-to-delete backups, sealed root jobs, sync
  safety, the Docker stacks folder and SSH keys.

### 2026.12.10.210

- **Revoke an SSH key.** On 🔑 Hosts & Keys, Enter on a host › **🗝 Keys allowed on this host** lists the keys in
  that user's `~/.ssh/authorized_keys` (and `authorized_keys2`, which sshd also reads by default), with each one's
  label and fingerprint, marked when it's this computer's key or the one you log in with. Pick one to revoke it:
  for a computer that's lost, stolen or retired, or a key you replaced. A dated copy of each file is kept next to it
  first, only that key's line is removed, and you're warned when it's the key you log in with or the only key there.
  Enter on one of this computer's keys › **🚫 Revoke this key on every host** retires it everywhere it's set up
  here: each host is read first, so you get the same warnings, and a host only counts as done when it confirms the
  removal. A server that keeps its keys elsewhere (its `AuthorizedKeysFile` setting, Dropbear on routers) is said
  so: remove the key there by hand.
- **🩺 Check My Keys**, and a new **Check** column: each key of this computer is checked for an old or short key
  type (DSA, RSA under 3072 bits), a label naming another computer (maybe a copied key; e-mail labels aren't
  counted), a private key file others can read, and no passphrase (not for hardware keys, which need the token). Then the best practices in plain words: one key per computer, made on that computer
  and never copied, so a lost computer is one key to revoke; Ed25519; a label that says where the key lives; a
  passphrase except for keys scheduled backups use, which should be limited on the server instead (`restrict`,
  `from=`, `command=`); revoking what's no longer used; checking a server's fingerprint the first time.
- New keys are labelled with who, which computer and the date (e.g. `alex@laptop 2026-12-12`) instead of
  `backupmanager@…`, so a server's list of keys shows which computer each one belongs to. Key creation explains when
  to use a passphrase.
- Not added on purpose: a server-wide revocation list (sshd's `RevokedKeys`). A mistake there (an unreadable file)
  locks every user out of key logins on that server, so it stays a tip for experienced users.
- (No job files change: the settings format stays 23.)

### 2026.12.10.209

- **Private files stay private when synced between folders.** A file only you could read (like a key, permission
  600) or a private folder (700) arrived on the other side readable by everyone on that computer. When both sides
  are folders this computer reaches, on drives or shares with Linux permissions, what's private on one side is now
  made private on the other after each sync, including files synced before this update. It only ever tightens,
  never loosens, never changes the owner, and touches only what the sync carries (not skipped folders, never through
  a link). (In a two-way sync, to make a file readable again, change it on both sides.) Not for root jobs: root
  changing permissions in your folders could be tricked, through a link, into changing system files. Over SFTP,
  WebDAV or a cloud, and on drives or shares without Linux permissions (exFAT, NTFS, most Windows shares),
  permissions can't be carried: saving such a sync now warns when it holds private files, and the log says so. (A first version used rclone's own metadata copying. The review showed it also copied file
  owners for root jobs and extended attributes, such as a download's web address, unencrypted through an
  encrypted remote; it was dropped.)
- **A small folder no longer stops syncing after one edit.** rclone's two-way sync stops when *every* file on a
  side changed. In a folder holding just a password database, that was its first edit, and it never synced again.
  Folders of 5 files or fewer now go ahead (what's overwritten is kept aside for 30 days, and you get an alert). In bigger folders
  every file changing can mean ransomware, so it's held: you check, then approve it once in backupmanager.
- **Saving a two-way sync warns about data it can damage**: a database in use (it's two files, the database and
  its `-wal` journal, synced apart: rows lost or a database that won't open), a Git repository (its history
  splits; use git push/pull), a virtual machine disk (copied while it's written). You can put them on the skip
  list (patterns like `*.qcow2` count), or save anyway after a typed confirmation. The look is quick and bounded,
  stays on one filesystem, and runs in the background, so a share that stopped answering can't freeze the app.
- Settings format 23: existing syncs are offered a one-time rewrite so they get the first two fixes.
- Test infrastructure: the Immich database check waits up to 3 minutes for its container (a slow CI machine
  timed out at 90 seconds once; nothing in the app changed).

### 2026.12.10.208

More two-way sync fixes.
- **A first two-way sync never overwrites newer files with an old copy.** It kept the "newer" file by time, and an
  old copy brought over from a USB stick gets a fresh time, so it could replace the newest version on every
  computer, with no warning. Now, when both sides already hold files that differ, a two-way baseline is held:
  nothing is changed, the differing files are listed in its log, and you decide in backupmanager. That covers the
  first sync and the rebuilds the script starts by itself after its saved state was lost. A rebuild only because you
  changed how files are compared or what's left out works as before. Content is compared
  by checksum, or by size and time where the two sides share no checksum. A comparison that fails changes nothing. Approving keeps the newer
  copy of each and puts the other aside in `.backupmanager-kept` (30 days). Sides that match go through as before.
  (A first version made "the destination" win. The review showed either side can be the old copy, so nothing is
  guessed now.)
- **Editors' lock and swap files aren't synced:** `~$report.docx`, `.~lock.report.odt#`, `.notes.txt.swp`, Emacs's
  `.#file`, `*.crdownload`, `*.partial`. Synced, they made the document look "locked by someone else" on the other
  computer. They no longer start a live sync's run either. (A real file named like that, e.g. `~$notes.txt`, isn't
  synced any more either: rename it.) On an existing sync, the first run after this update may find those files
  "deleted"; if that trips rclone's "too many deletes" stop, the baseline is rebuilt once, which deletes nothing.
- **Conflict copies keep their type:** `report.conflict1.docx` instead of `report.docx.conflict1`, so they still
  open in the right app.
- **No more false "changed on both sides" alerts.** The newest rclone describes identical files a second way, and
  that wasn't recognised.
- **Closing the app can't raise an error from a late background result,** anywhere. When the app is already closing
  there's simply nothing to show it in. Seen once more in CI.
- (The settings format stays 22: the first-sync hold matters for a sync's first run, which always uses a freshly
  written script. Existing syncs get the rest the next time they're saved.)

### 2026.12.10.207

The first of the two-way sync fixes, from a dedicated test with real rclone and three simulated computers.
- **Two computers syncing with one shared folder take turns, and no edit is lost.** When both ran at the same
  moment (the offered schedules start every computer at the same minute), one computer's edit ended up only in the
  kept folder, with no conflict copy and no warning.
  - Each two-way sync now holds a lock on the shared folder while it runs, so the next one sees both changes and
    keeps both (one as a conflict copy).
  - The lock names the computer by its machine id (two computers can share a name, like "raspberrypi") and the run
    by a random token. A run waits up to 2 minutes for another to finish, then skips with its own message ("another
    computer was syncing") and tries again next time. A live sync retries every minute.
  - A lock that can't be read is never taken as "no lock". A lock older than 15 minutes, or left by a run of this
    computer that crashed, is stale.
  - When systemd stops a sync, rclone is let finish before the lock goes.
  - It lowers the risk rather than ruling it out: cloud storage has no atomic lock, so two computers writing within
    moments of each other are caught by reading the lock back after twice the write's own time.
    The lock's age is judged by each computer's own clock, so keep clocks in sync: a clock wrong by more than 15
    minutes can misjudge it.
  - The lock lives in `.backupmanager-kept/`, which every version leaves out of syncing. rsync mirrors now leave
    that folder alone too.
  - Scheduled two-way syncs start up to 90 seconds apart. "Sync Now" never waits for that.
  - A root-run sync on a folder of yours doesn't use the lock: root never writes into your folders.
- (The settings format stays 22: existing two-way syncs get this the next time they're saved. A fourth "write your
  job files again" in two days isn't worth it here. Syncs saved since .206's rewrite already carry it.)

### 2026.12.10.206

Fixes to merged restic jobs, found by a dedicated test of merging. Settings format 22: you're asked once to write
your job files again. Why again so soon: a merged job that already has the first problem below is losing history
right now.
- **A repository can't be "merged" into itself.** The same repository written two ways (`/srv/repo` and
  `local:/srv/repo`, `sftp:alex@nas:/r` and `sftp:nas:/r`, `s3:https://host/b` and `s3:host/b`) was offered as a
  merge. In copy mode, the merged-in job's retention then thinned the first job's own history (a real run cut 6
  daily snapshots to 1).
  - Merging now compares the exact repository, however it's written.
  - A job that already has it refuses the copy at run time (restic's own repository id tells), and touches
    nothing. The same applies to two copy destinations that are one repository written two ways.
- **Different repositories on one server are no longer called "the same repository — remove one".** That advice
  could have led someone to delete their only job going to a second repository.
- **The "many files disappeared" hold protects every destination,** not just the first. Each keeps its own
  snapshot from before (its own backup, or its copy of the held one), with how to release it in the log. Before,
  a merged-in destination thinned its own away on the next run, which is the copy that matters when the first one
  is the disk that was hit. If marking a snapshot fails, the log says so instead of claiming it's kept. The release
  command now works: it releases by the `bm-held` mark (`restic tag --tag bm-held --remove bm-held`). The old one
  named a snapshot id that marking had already changed, so it quietly did nothing.
- **Copy mode is no longer offered when it can't work.** When both jobs need a cloud login of the same kind (two
  AWS logins, say), every run failed and the merged-in destination stopped getting backups. Every destination's
  login is checked, including the merged-in job's extra ones. And copy mode now says
  its cost where it's chosen: copying into a repository that already has backups can take up to twice the space
  there, and its first run sends the whole history once.

### 2026.12.10.205

Fixes to migrated Backrest plans, found by a dedicated test of the Backrest import. Settings format 21: you're asked
once to write your job files again, so plans you imported earlier get these fixes too. All of them are checked with
plans saved by the first releases that had the import, as well as new ones.
- **A migrated plan never thins another computer's snapshots.** Several computers' Backrest often share the
  hostname "backrest" (its own example setup), and can share one repository. Retention picked snapshots by plan
  and host alone, so one computer's job deleted the others' snapshots (seen in a real run: 4 of 5 gone). It now
  also requires the plan's `created-by:` tag, the way Backrest itself does. That only ever selects fewer snapshots.
  Very old snapshots without that tag (from older Backrest versions) are now kept rather than thinned. The restore
  kit, restore drills, the snapshot browser, the retention preview and the import's own first look at a
  repository pick snapshots the same way. Before, the restore kit could have restored another computer's newest
  snapshot onto this one.
- **A plan's saved settings can't make root read or write in a home folder.** Its environment settings came after
  root's own password file, so a `RESTIC_PASSWORD_FILE` or cache folder there could point root at a home folder.
  The script's own password, repository and cache folder now always win, and any setting pointing into a person's
  home folder is left out (said in the log). This applies to backups, the scheduled check, drills and the browser.
  System folders like `/var/backups` are fine. A plan with such a setting is still saved and updated: refusing it
  would have kept its old script, without these fixes.
- **Flags with a space work.** Backrest reads each flag entry the way a shell would (`--compression max` is two
  words); the import passed it as one word, so restic refused it and every run failed. Applied everywhere the
  flags are used (backups, drills, the restore kit, checks).
- Decided: the Backrest *importer* becomes an add-on once its remaining fixes are in. Imported plans stay part of
  the app, and won't depend on it.

### 2026.12.10.204

Settings format 20: you're asked once to write your job files again, so existing borg and tar jobs get the fix
below. Why ask again: if two of your computers already share a destination this way, they're deleting each
other's backups right now.
- **Two computers with the same job name never delete each other's backups.** Two computers with a borg or tar
  job called "home", backing up to one NAS folder, used the same archive names, and each one's retention removed
  the other's archives.
  - tar: each computer now removes only archives it made itself (it keeps its own list). Archives from before this
    update, or another computer's, are never removed automatically. You're told once; delete them by hand when you
    no longer need them.
  - borg: borg records which computer made each archive, and it's asked before pruning (exactly the archives
    retention would remove). If another computer's archives carry the same names, or borg can't be asked, nothing
    old is removed. That comes as its own warning, not inside the green "completed" alert, with how to check whose
    archives they are. If they're this computer's under an earlier name (renamed, reinstalled), you can mark that
    name as its own.
  - (The first design, an owner file, protected only one side. The review caught it before release.)
  - Kopia keeps each computer's snapshots apart by itself, so it's unchanged.
- **New: [TESTING.md](TESTING.md)**, which says how the app is tested: what runs on every change and how long it
  takes (measured), what the December test campaign found, and which release fixed each problem. The README links
  to it, and a test makes sure it's updated with every release.
- Tests: a timing-dependent test of the recovery gateway's read-only proxy waits for its count (it failed once in CI).

### 2026.12.10.203

- **Rootless Podman trouble is no longer "fixed" with sudo.** When `podman` (as you) failed with "permission
  denied", the app retried with sudo. That switches to root's storage, which is a different set of containers, so
  the wrong ones were listed, backed up and restored without a word. It now says what went wrong and how to check
  it (`podman ps`; after a podman update, `podman system migrate`, which stops your running containers). Docker is
  unchanged: there, sudo reaches the same containers.
- **A new stack from a container whose name has a dot works.** Compose refused the project name (`my.app`). The
  stack is now named `my-app`; the container keeps its own name. Checked with real compose. One naming rule is
  used everywhere, so a stack is saved and run under the same name, and a name that would become an existing
  stack's (`my.app` next to `my-app`) is refused instead of taking that stack over.

### 2026.12.10.202

- **An encrypted tar job notices a changed password.** If the password file changed, the job carried on with the
  new one. The destination then held archives under two passwords, and the older ones were lost to anyone with
  only the new password. Now a small check file in the destination is made with the first password, and each
  backup must open it, or nothing is backed up. The alert says what to do.
  - Listing and restoring are never blocked by it: gpg judges whether a password opens an archive.
  - A check file that's there but can't be read (a network hiccup, permissions) means no backup this time. It's
    never replaced with whatever password is current.
  - It's written whole, under a temporary name first.
- **Changing a password in the job editor keeps the old one.** It's kept beside the password file, dated and
  readable by you only, because backups made before still need it. The activity log says where. An encrypted tar
  job's next run then takes the new password for its check (once every destination has it, a later change is
  noticed again).
- Existing encrypted tar jobs get the check the next time they're saved. The settings format stays 19: until then
  they run as before.

### 2026.12.10.201

- **tar backups: files with accents or unusual characters are found and checked.** tar lists such names in an
  escaped form (`M\303\274ller` for Müller). The backup browser, "Find a File in Any Backup" and restore drills
  used them like that, so an accented file was never found and a drill could "fail" on one.
  Restoring one file from a tar backup now passes its real name to tar as it is (`--no-unquote`, and `--` so a
  name starting with `-` is never read as an option).
- **Closing the app can't raise an error from the Tool Updates page.** A table highlight arriving as the app
  closed looked for a screen that was already gone. Seen once in CI on Python 3.10.

### 2026.12.10.200

- **A two-way sync tells you when a file was changed on both sides.** rclone keeps both copies (one gets a new
  name, like `notes.txt.conflict1`) and reports "success", so nobody knew there were now two versions. You now
  get a warning naming the files, so you can keep the right one.
- **A sync tells you about links (shortcuts) it left out.** rclone doesn't copy links by default and said
  nothing. It's now said, once a week at most, with what was left out.
- **The drop-down list fix from .194 is safe on its own retry too.** When the list's label part still wasn't ready
  a moment later, the retry raised the same error. It now tries again a few times and never stops the app.
- (The settings format stays 19: these are new notices only. Existing syncs get them the next time they're
  saved.)

### 2026.12.10.199

- **Uptime monitor alerts never carry a login or token.** An address like `https://user:pw@host` or `…?token=…`
  went out in full in every alert, to chat channels and phones. They're hidden now (`https://host`,
  `?token=***`), and so are they in the activity log and on the status web page.
- **The uptime monitor can check an address with a login in it.** It was always "down": Python doesn't send a
  login written in the address. It now sends it the way sites expect, and never along a redirect to another
  address.
- **Replication to a full disk says so** (ZFS and Btrfs). Every run used to say just "send/receive failed".
  What the other computer said now comes along, as plain text only, since it comes from another machine: no links
  or markup. A full disk says how to get out (free space there; for ZFS, or throw away the half-finished part with
  `zfs receive -A`). What it said also appears at the end of the run's log. (The settings format stays 19: only what the alert says changed.
  Existing replications get it the next time they're saved.)

### 2026.12.10.198

- **Restoring a config backup never approves an add-on for you.** Your own add-ons came back together with their
  approvals, so a changed archive (on a cloud drive, say) could slip in one that runs as you without asking.
  They still come back, but each is shown and asked about again, in the app and in the standalone restore kit.
  (A first version of this also left out the app's program files in `bin/`. The review showed that broke alerts and
  check-ins after a restore on a new computer, while protecting nothing: the restored job scripts run as you
  either way. So those come back as before.)
  The restore kit changed, but the settings format stays 19: the kit is packed fresh into every config backup,
  so the next one carries it.
- **Started without a terminal, the app says so instead of hanging.** A timer or script that runs `backupmanager`
  with a mistyped option used to start the screen app, which waited forever for keys. It now names the option and
  exits (code 2). Over SSH, use `ssh -t`. The commands that work without a terminal are listed by
  `backupmanager help`. `backupmanager | tee log` still works.

### 2026.12.10.197

Root-job and disk fixes from the test campaign.
- **Replication names can't run commands on the other computer.** "Where to" goes into commands the other
  computer's shell runs. Only `$`, quotes, `\` and line breaks were refused, so a name like `pool/x;reboot` or
  `pool/x(…)` got through. Now nothing the shell treats specially is accepted: no spaces, quotes or
  `; & | < > ( ) * ? [ ] { } ! # $`. Btrfs's `@home` and letters like ü are still fine. Renaming a replication
  checks the new name before anything is removed.
- **Root's notes for you stay yours where your main group is shared.** Root's jobs leave their alerts in a folder
  your group could read. On systems where every account shares one group (openSUSE's "users"), that let other
  people read them. There, the folder and notes are opened to your account alone, with an ACL. Where no ACL can
  be set (the `acl` package missing, or a file system without ACLs), it stays as before, so alerts keep arriving,
  and 🩺 Setup Doctor says what to install. Computers where your group is yours alone are unchanged.
- **Writing a boot USB or wiping a drive checks it's still the same drive.** The write went to `/dev/sdX`, so a
  different drive plugged in while the SHA-256 check ran (it can take minutes) would have been written instead.
  The drive's own name is checked right before writing, and `dd` writes by that name and never creates a file
  when the drive is gone. That's only when the name comes from the hardware: one from an LVM or RAID label on the
  drive is erased by the wipe itself.

### 2026.12.10.196

Add-on fixes from the test campaign.
- **Restoring a stack that's stopped or removed brings its database back too.** The restore used to match
  database dumps and folders to the stack's running containers only. With the stack down, the dump wasn't loaded,
  so the app started with an empty database, and folders outside the stack's own weren't restored. Both are now
  read from its compose files (this needs Docker Compose; podman-compose still goes by what's running).
- **A new container's settings keep a `$` as typed.** "Run a new container" as a stack wrote its .env file
  unquoted, so compose changed a password with `$` in it before the container saw it. Checked with real compose.
- **A new stack never replaces an existing .env file** in the folder you pick.
- **A stack restore never puts back `/`, your home folder, a folder above the stack's own, or system folders**,
  even when a container mounts one (a file browser, a monitor). Restoring overwrites what's there, and those
  folders are only borrowed. Read-only mounts are left out too. A folder it uses that's missing (a rebuilt
  computer) is restored, not skipped. If its compose files can't be read, the confirmation says so: restore its
  folder first, then run the restore again.
- **A stopped database is given time to start** before its dump is loaded. Postgres is asked until it answers,
  instead of a fixed 15 seconds that loaded nothing on a slow computer.
- **"Switch over to compose" only removes the container once its stack was really written.** A container's
  settings, passwords included, live only in it.
- **Restic: a lock from this computer whose run is gone no longer holds up the next backup.** This is restic's
  own rule for a stale lock: before, the backup could wait 10 minutes and fail. Another computer's lock is still
  never touched.
  (The settings format stays 19: existing restic jobs get this the next time they're saved. A third "write your
  job files again" in a row isn't worth it for this, because without it a stale lock still clears after 30 minutes.)
- **No more freezes from the Immich add-on.** "Set up a new Immich" and "How to put Immich back" looked for
  Immich on the screen's thread, which could freeze the app while docker answered.

### 2026.12.10.195

Backup engine fixes from the test campaign. Settings format 19: you're asked once to write your job files again,
so existing restic and tar jobs get these fixes. That's a second ask right after .193, but the first fix below
protects your files.
- **Many files gone? Nothing old is removed that run (restic).** The "many files disappeared since the last
  backup" check used to run after old snapshots were removed. With "keep one a day", that removed the earlier
  backup of the same day, which was the only one holding files made and then wiped since (ransomware between
  two runs). The check now comes first. When it fires, nothing is removed anywhere that run, and the backup
  from before the deletion is kept for good, tagged `bm-held`, until you release it (the alert says how). Without
  that, the next run would compare with a backup that already lacks the files and remove the last one that has them.
- **A copy destination no longer gets back what its own retention removed (restic).** Each run copied every
  snapshot the copy didn't have, including the older ones its own rules had just removed. Once a copy has gone
  through, only that run's new snapshot is copied. If the last copy didn't happen (the drive was unplugged, say),
  every snapshot it's missing is copied, to catch up.
- **Stale restic locks are cleared before a backup.** A lock left by a run that was killed (a power cut, a reboot)
  could block every backup from then on with older restic versions. A lock is only removed when every lock there
  was made by this computer and is over 30 minutes old, and no restic is running here. Another computer's lock is
  never touched, even one with the same name, and neither is a live one. Checked with real restic: newer versions
  skip such a lock by themselves.
- **A tar archive that can't be written says why.** On a read-only or full destination, the error now lands in
  the job's log instead of vanishing. A disk that fills up at the last moment no longer reports "created" for
  an archive that isn't there.

### 2026.12.10.194

- **Closing the app always ends the Live Logs page's reading of the sync log.** On Python 3.10, a quirk in how
  Python waits with a time limit could swallow the "stop" signal. The reader then kept going forever, and a
  `tail` was left running after the app closed. This was the real cause of the test runs that hung on 3.10 in
  .190 to .193; removing .190's catch-all in .192 wasn't the fix.
- **A very long line in the sync log no longer closes the app** while Live Logs is open (a huge rclone error,
  over 64 KB). It's skipped with a note.
- **A form with a drop-down list can't close the app as it opens.** Now and then, Textual shows a drop-down's
  value before the part that holds it is there, and that error stopped the whole app. The value is now shown a
  moment later instead.
- Tests: the Escape test waits until each dialog is really showing before pressing a key. On a slow machine, a
  key sent too early went to the Home page behind it.

### 2026.12.10.193

More fixes from the test campaign. Settings format 18: you're asked once to write your job files again, so your
disk health check and your jobs' alerts get the fixes below.
- **Disk health tells you about a failed self-test.** smartctl's exit code also reports "a value is past its
  failure limit", "errors in its error log" and "the last self-test failed". These were ignored, and the logs were
  never read, so a disk that had failed its self-test still showed as healthy. Both logs are read now.
- **USB disks are checked too.** Many USB enclosures only pass SMART through when asked a particular way. It's now
  tried the ways smartmontools lists, and a USB disk that's asleep is left asleep, as other disks are. If a disk
  still can't be read for a week, you're told it isn't being watched (the week follows the disk, not its sdX name).
  External backup disks are the ones that most need watching.
- **A Btrfs disk mounted at a path with a space in it is checked**, once, even if it's mounted in two places.
- **Root jobs say "✅ Recovered"** after a failure, as your own jobs already did. Before, they went quiet, so you
  never learned the problem was fixed.
- **Alerts that couldn't be sent are written down.** A wrong mail password or a revoked token used to lose every
  alert without a trace. 🩺 Setup Doctor now shows it, with the reason. Addresses, logins and quoted parts are
  blanked out, so a password in a service's address never lands in the file.
- **A clock that was ahead can't mute alerts.** A "last alerted" time in the future (a dual-boot PC, a wrong
  clock) held back "still failing" alerts for as long as the clock had been ahead.
- **A huge log line can't stop an alert from being sent.** Its text is capped. Before, "Argument list too long"
  lost the alert on every channel.
- **Schedules are checked when you save them.** systemd itself is asked. A typo like 25:99 used to be saved, and
  the job then never ran.
- **Borg refuses "keep nothing".** With all retention numbers at 0, its prune failed, and so did the job, on every
  run.
- **"I agree" warnings wrap** instead of being cut off at the edge of the box.
- **A failed setup no longer leaves the app without its Python libraries.** The new copy is built beside the old
  one and swapped in only once it works. Before, the old copy was deleted first, and a rebuild that failed
  (offline, say) left nothing for the timers to use.

### 2026.12.10.192

Fixes to .191, found by its review.
- **A stack restore whose database failed can't end in "running".** The new database load reused the name the
  stack restore collects failures in, so a failure before it was wiped out. It now keeps its own names.
- **Database loads show their progress, and the errors themselves.** psql's lines appear as they come (a big load
  no longer looks hung), and if it didn't load cleanly, the errors are listed.
- **sys.exit() in an add-on's menu action no longer closes the app.** .191 had covered every other place, but not
  this one.
- **Background commands are started without the keyboard one by one** (running a backup, loading its restore points,
  a sync), instead of through one catch-all added in .190 that made Python 3.10 hang when the app closed.
- **CI's Immich check waits for Postgres properly.** Its image runs a short-lived server while it sets itself up,
  then restarts; the check now waits for the real one.
- **Proven for real in CI:** the app's own database restore loads Immich's real dump (from Immich's own Postgres
  image) into a fresh database, cleanly, and all the rows come back.

### 2026.12.10.191

**More fixes from the test campaign.** Existing jobs' files are written again once (🩺 Setup Doctor asks at
start-up): borg, kopia and tar scripts changed.
- **An emptied source no longer pushes out the good copies** (tar, borg, kopia). With only its .sync marker left,
  deleted by mistake or by ransomware, each run used to thin old archives as usual. With "keep the last 5", five
  runs left nothing good. Now old ones are kept while the source is empty, and the run says so loudly. Checked with
  real tar runs.
- **Docker:**
  - "Only the compose file(s) + .env" can go into a 📦 tarball, but no longer into a backup job or sync. A job of
    single files failed at every run, and adding them to an existing job broke that whole job. Every job editor now
    refuses a file and asks for its folder.
  - **Compose override files are kept.** Docker gives a container's labels as one "k=v,k=v" string, and compose's
    own list of files is comma-separated too. The override was cut off, so ▶ Up, ⬆ Update and restoring a stack
    ran without it: its volumes, ports and settings. An app could come back on empty data.
- **Database restores (Postgres) are done the way Immich's docs say, and checked.**
  - The search_path fix is applied before loading (without it, Immich's extensions fail to load).
  - Any error other than "role already exists" now fails the restore. It used to run on past every error and say
    "restored" over a partly loaded database.
- **Add-ons:**
  - An add-on's mistakes never close the app: sys.exit() in one, a row menu of the wrong shape, or a file in your
    plugins folder that can't be read (or is over 1 MB).
  - **`--no-plugins`** (or BM_NO_PLUGINS=1) starts without any add-on, a way in if one breaks the start.

### 2026.12.10.190

**Sync fixes from the test campaign** (real runs with rclone 1.76 and rsync 3.2). Existing jobs' files, and your
rclone mounts' units, are written again once: 🩺 Setup Doctor asks at start-up.
- **Skip-list names with [ ] or { } are skipped now.** A name like "Photos [old]" or "{draft}" was read as a
  pattern that matched nothing, so a mirror deleted it on the other side.
  - Only * and ? make a line a pattern now.
  - rsync has no {a,b}, so "*.{iso,img}" is written out for it ("*.iso", "*.img").
- **A mirror whose source was emptied holds instead of emptying the other side.** Everything gone but its .sync
  marker (rm -rf Folder/*) used to be deleted on the other side too, as long as it was under the deletion limit
  (1000 files). Approve it in backupmanager if it's really what you want, the same as a two-way sync.
- **A file being written during a sync no longer breaks it** (rclone's --local-no-check-updated: copied as it is,
  and again at the next run).
  - A two-way sync used to stop with a "critical error" and lose its saved state. Only a start-over brought it
    back, and that brought back files you'd deleted.
  - A mirror failed at every run while a log or database in it was in use.
  - Checked for real with rclone 1.76: without the flag, the next runs fail too; with it, both runs succeed and the
    deleted files stay deleted.
- **An encrypted rclone config never waits for a password.**
  - Every generated script now says RCLONE_ASK_PASSWORD=false, and "▶ Sync now" no longer gives rclone your
    keyboard. It used to wait for ever, under a timer or on the app's own screen. Now it stops and says what's
    missing.
  - rclone mounts read the config's stored password through rclone's own --password-command: the file is named,
    never the password. They used to fail and restart every 5 seconds.
  - Mount paths with % or $ in them are kept as they are by systemd.

**Root jobs and snapshots** (from the test campaign):
- **ZFS replication never trusts the other machine's "resume" token.** zfs resumes whatever the token names, and
  decrypts unless the token says not to. A hacked copy could have asked for the plain text of an encrypted dataset,
  or for another dataset. The token must now name one of this job's own snapshots, by its exact ID, and stay
  encrypted for an encrypted source. Otherwise it isn't used.
- **A root-run sync never reads a folder a regular user controls, unless you agreed.** That user (or malware
  running as them) could swap a folder there for a link to /etc or /root, and root would copy passwords and keys
  to the other side.
  - Saving such a job shows the warning, with a typed "I agree".
  - The safer choice is offered: run it as you. It reads your folders just the same.
  - A job saved before this refuses to run as root on such a folder until you choose.
- **ZFS replication never throws away changes made on the copy.** Receiving rolls the copy back to its last
  snapshot, so anything written there since (after a failover, say) used to be lost silently. Now it stops and
  says what to do: roll it back, then make it read-only (just browsing a copy counts as a change too). New copies
  are made read-only, so it can't happen by accident. If the other machine won't allow that, it's said, never
  fatal; the setup steps now allow it.
- **A dropped connection during a big first copy no longer throws away what arrived.** The part is kept so the
  next run carries on. It used to be thrown away whenever the other machine didn't answer, so on a flaky line a
  big first copy might never finish.

**Backups** (from the test campaign):
- **Borg and Kopia never make or open a repository without its password.** A missing or empty password file made
  Borg create a repository anyone could open, and report success. Encrypted tar archives are refused the same way.
- **Plain tar archives are readable by you only.** They hold copies of private files (~/.ssh, .env), and used to
  be readable by every account on the computer. A restore still gives files back their own permissions.

**Alerts, updates, config backups and uninstall** (from the test campaign):
- **Alert tokens never follow a redirect.** urllib passed ntfy's and Gotify's tokens on to whatever server a
  redirect named, even over plain http, and the alert was lost while counted as sent. Now a redirect is an error
  that says which address to use instead (usually the https:// one). Checked with two local servers.
- **Email never sends your login unencrypted.** Security "None" with a login to a server elsewhere put the password
  on the network in clear text. It's now refused, said in the form and in 🩺 Setup Doctor; a relay on this
  computer still works.
- **One slow alert service can't hold up the others** (or the backup sending them): each gets 45 seconds in all.
- **A self-update whose download doesn't match its published checksum is refused.** It used to be installed when
  no signing key was trusted.
- **A damaged config backup can't crash the app** when you open it, in the middle of a recovery. It says so, with
  "try an older backup".
- **Uninstall removes only what backupmanager made.** It used to delete anything named like its files, and most
  rclone guides name their own mount units rclone-mount-…. Units and scripts of yours are listed as left alone.

**The app** (from the test campaign):
- **Clickable markup in a file name can't do anything.** A file named "[@click=app.quit]…" in a backup could quit
  the app (or run another app action) when its menu title was clicked in Find a File. Such tags are now shown as
  plain text everywhere.
- **The Disk Health page no longer crashes the app** when SMART can't be read (sudo's password expired, or demo
  mode).
- **A very long job name no longer crashes the save** and leaves a half-made job. A new job's name is kept to 100
  characters; existing jobs keep theirs.
- **Esc closes a text window at once.** When the text inside had the focus, the first Esc only left the text and a
  second one was needed. Found by CI on a slower machine.

### 2026.12.10.189

**🏠 Back Up Someone Else Here is retired.** Hosting other people's backups on your computer is a security risk this
tool shouldn't carry: the last review found a way for a guest to become root. It was the owner's call.
- **Nothing new can be set up:** the guide and its Home button are gone.
- **No guest's access is left behind:** any guest still set up here shows as ⚠️ in 🩺 Setup Doctor, whether it's in
  your settings or only left as an account folder. Enter on the row › 🚫 Revoke it: its key is removed, its account is
  locked, and anything it's running is stopped. Their data stays, for you to remove when you're sure.
  - It can't tell a guest you already revoked with an older version from one that's still active, so those show too.
    Revoking again does no harm.
  - The revoke now locks the account and stops it first, and never deletes through a link the guest may have planted
    in its own folder. That's checked for real in CI, on a throw-away account.
- **The app's direction is written down** in CLAUDE.md (the project's own notes):
  - a feature freeze: nothing new outside backups, restores, syncs, snapshots and alerts unless asked for;
  - which areas become optional add-ons in the next releases;
  - which retire: the practice lab and the AI assistant.

### 2026.12.10.188

**Quicker to start** (the review's last finding).
- **Before:** the `backupmanager` command was a link to the 3 MB script, so Python compiled all of it again at every
  start before switching to backupmanager's own Python. That's about half a second on a fast computer, and well over a
  second (plus a short burst of ~275 MB of memory) on a Raspberry Pi.
- **Now:** the command is a three-line launcher that starts it with its own Python, keeping the compiled copy. On
  this computer that part went from 0.55 s to 0.03 s. Before its own Python is set up (the very first run), it uses
  python3 as before.
- **Older installs** switch by themselves at the next start, when the command is still the link the app made. A
  file of your own called `backupmanager` is never touched.
- **Security fix (found in this release's review, older versions affected):** when backupmanager restarted itself
  with its own Python (on a first start, and when started with a Python whose Textual is too old), a file called
  `importlib.py` in the folder you started it from would have run, as you. The app's own folder now comes first
  before anything is loaded. The same applies to the new launcher and to the uptime monitor's every-minute command.
  A test plants such a file and checks it never runs.
  The uptime monitor's timer is written again once, through the usual 🩺 Setup Doctor question at start-up.
- **Uninstall** removes the launcher and its compiled copy. On another computer you set up, its command can be
  removed again once it's become the launcher.
- **When the command can't be written** (a read-only folder, a full disk), that's what you're told, not "a
  different file is in the way".

### 2026.12.10.187

**The last safety findings of the review.** Existing jobs' files are written again once (🩺 Setup Doctor asks at
start-up): sync and tar scripts, and disk health, changed.
- **Restic "copy" destinations with cloud logins:** restic reads the first repository's login (AWS_*, B2_*…) from the
  same settings as the copy's destination; restic's own help has no "--from-" option for them. So "1 = S3, 2 = copy
  to a USB disk" failed at every run, and its login is now loaded for the copy. Two logins of the same kind can't
  work in restic: refused, with what to do (make that destination its own backup).
- **Two-way sync:** a start-over that failed when both sides were empty was marked ✅. Now it says it failed.
- **Plain archives on a remote:** old archives that couldn't be deleted (an expired login, a bucket that refuses
  deletes) are now said ("retention failed"). The destination used to grow unnoticed.
- **Restore drills of your own jobs** alert where the job's alerts go (its channel, its services), and not at all
  when its alerts are off.
- **Disk health:** a disk that's asleep at every daily check (a backup disk that spins down early) is woken once a
  week. It used to never be checked, without a word.
- **📸 Immich, "only this computer":** if Immich's compose file ever gives its port a different way, the setup
  stops ("nothing was written") rather than starting Immich open to the network.

### 2026.12.10.186

**Easier for someone new to Linux** (the review's ease-of-use findings).
- **Esc closes windows:** forms, text windows, the folder picker and the "programs needed" window. A form you've
  typed in asks first ("Press Esc again to close without saving"), so a stray key never loses your typing.
- **Enter in a text box presses OK.** A form never starts on a tick box, so Enter on the first-backup guide's first
  step no longer unticks "My whole home folder".
- **Home page:**
  - Plain words first: "Back up your files, get them back, and know they're safe", then three steps.
  - The old "typical first run" pointed to menu entries that no longer exist. It's gone.
  - The duplicate 🎨 Theme button is gone (it's in the top bar).
  - The health line tells one story: "all fine" never sits next to a red mark any more. What isn't protected yet
    is said as such, with where to look.
- **"↩ Bring Back a Removed Job"** is the new name for "♻ Restore Deleted", which brought back removed *jobs*, not
  files. It sat next to getting files back, where someone looking for a lost file would pick it. It's now in the
  Backups overview part of the menu.
- **Schedules in plain words:** "every day at 1:30" and "Sundays at 3:00", not "*-*-* 01:30:00". The Restic
  table's headings say "Job" and "Keeps", not "Job Slug" and "Retention (D/W/M)".
- **First-backup guide:**
  - Cloud storage without rclone offers to install it right there and keeps your answers. It used to send you to a
    "🔧 Tools" menu that doesn't exist, and throw your answers away.
  - The tool it set up is turned on quietly. No "this plugin is off" question right after your first backup.
- **Small terminals (80x24):** the first-run window's list scrolls, so its buttons stay on the screen.
- **Esc in a guide asks first:** a step of the first-backup guide, and its password step, always ask before Esc
  closes them. Closing a step ends the guide, and your earlier answers with it. The folder picker asks too once
  you've ticked folders.
- **The home line never says "ran fine"** for a job that hasn't run yet or is switched off.
- **Removed Jobs:** "↩ Bring Back" on its page too, with a pointer to ♻️ Get a File Back for lost files. Choosing
  it from ≡ Actions no longer asks "which row?" first: it's a whole-page action.
- **More schedules in plain words:** "every 6 hours", "every 3 days at 2:00", and jobs whose timer is off.

**Lighter on the computer** (the review's speed findings — they count most on a Raspberry Pi):
- **The Health page** ran an rclone command on the screen's own thread every second when there were no SSH hosts:
  now it looks once.
- **Fewer systemctl calls:**
  - Each backup job's timer is checked with one call instead of three, each time a page refreshes.
  - "What's running right now" is asked once every few seconds and shared. The badge, Home and the backup pages
    each used to ask on their own, every 2–4 seconds.
- **/etc/os-release is read once,** not about 40 times on every page switch.
- **Installing an official add-on** that has to be downloaded runs in the background, so the screen doesn't
  freeze on a slow line.
- **Live Logs** doesn't follow the whole computer's journal when there are no jobs yet. That was everything else on
  the computer (sudo's lines too, with their commands), and work in the background for nothing.


### 2026.12.10.185

**🔑 The password the first-backup guide makes is saved somewhere else before the guide finishes** (found in the
review).
- **The problem:** the guide makes your backup's password and kept it only on this computer. Saving it was one
  optional choice of four at the end. If this computer died or was stolen, the backup couldn't be opened.
- **Now:** the guide's last step shows the password and asks how you'll keep it:
  - in your password manager;
  - written down, somewhere safe.

  Tick that it's saved, then the guide goes on: alerts, then the first run. The 🧾 Disaster-Recovery Sheet still
  never holds passwords (keep this one with it, separately). Its label no longer says it has the password: it didn't.
- **You can still close that step.** You're told plainly what that means, and 🩺 Setup Doctor shows ⚠️ until it's
  saved.
  - Enter on that row shows the password again, or says "✅ It's saved now".
  - The reminder follows a renamed job and goes with a removed one.
  - Quitting the app at that step leaves the reminder too.
- **A password you typed yourself** isn't asked about: you already know it.

### 2026.12.10.184

**📸 Immich's backup didn't work: fixed, and a job made before is repaired in one press** (found in the review).
- **What was wrong:** a job made with "📸 Protect my Immich" failed at every run, so nothing of Immich was backed up.
  - It listed Immich's compose file and .env as things to back up, but backup scripts take folders.
  - Immich keeps its photos in root's folders, where the small .sync safety file every backup checks for couldn't be
    written.
- **Now:**
  - **Folders only:** Immich's own folder (which holds the compose file and .env), the photo folders that matter, and
    the database dumps.
  - **Left out:** the live database folder (the dump is what restores; its raw files can't be read anyway), and the
    thumbnails and videos Immich makes again from your photos.
  - **Root's folders:** a folder you can read but not write in gets its .sync file put there with sudo, in the
    terminal, before the job is made. If that doesn't happen, nothing is set up, rather than a job that can't work.
  - **No dump, no backup:** if the database dump fails, the backup stops and tells you. Photos saved without their
    database can't be put back, as Immich's own docs say.
  - **Podman:** the dump uses the tool Immich runs under, even when docker is also installed.
- **Restic or borg:** Immich is offered with these two only. Kopia's and tar's rules can't leave out Immich's live
  database folder by its full path.
- **A job made before:** 🩺 Setup Doctor shows it as ❌, and Immich's page says "made by an older version". 🧩 Add-ons ›
  Immich › 🔧 Repair my Immich backup puts it right and writes its files again. Run it once afterwards to check.
  - It merges into the job: other folders and other steps you added stay.
  - Jobs you made by hand, and Backrest plans, are never touched.
**Fixes from the code review** (the rest of the top 10, and more). The job files of existing jobs are written again
once (a 🩺 Setup Doctor question at start-up): replication, disk health, Backrest plans, repository checks and every
backup script changed.
- **Alerts you could miss:**
  - **Root jobs reported only failures** (replication, disk health). After one failure the repeat rule stayed on
    "failing": the next failure came as "still failing", and with "once — then quiet" it was dropped forever. Now a
    success starts the rule over (quietly), so the next failure is reported. Replication also checks in with your
    check-in service.
  - **Repository checks of your own jobs alerted only through Discord.** They now go where the job's alerts go:
    email, ntfy, Gotify, the desktop…
- **A locked repository isn't damage:**
  - Borg waited one second for a repository another backup was using, then said "Repository Unreachable". It now
    waits up to 10 minutes, like the backup itself, and then says "busy".
  - Repository checks wait up to 30 minutes for a lock. If it's still held they say "in use — not checked this
    time", never "PROBLEMS FOUND". Real damage found after a wait is still reported as damage (checked with real
    restic), and a full or read-only disk is never taken for "busy".
- **Backrest plans:**
  - **Space was freed only on Sundays.** A plan that never ran on a Sunday never freed space, and its repository
    grew until the disk was full. Now it's once a week, whatever the day.
  - **Every destination switched off** reported "✅ Backup completed". Now it's ❌ "Nothing backed up".
- **Restoring and listing no longer take the backup's lock** (restic, kopia and tar). A long restore no longer makes
  scheduled backups skip, and a check isn't turned away by a backup that's running. Borg keeps it: a borg restore
  locks the repository itself, so a backup during one is still skipped quietly rather than failing.
- **The tar repository check reads the newest archive whole without writing it anywhere.** It used to unpack it into
  /tmp, which is memory on many computers: a big archive could fill it.
- **Getting a file back:**
  - **♻️ Get a File Back…** is the first button on the home page.
  - When a backup can't be opened, you're told why and what to do ("is its drive plugged in?"), not just its path.
  - Restoring into a new or empty folder no longer asks for a typed "I agree": nothing of yours is touched there.
    The original location, or a folder with files in it, still asks.
  - "Nothing found" suggests what to try next.
- **Secrets never on a command line:**
  - A MongoDB dump with tools too old to read the password from a file is refused, with what to update. It used to
    put the password on the command line, where every account can read it.
  - Docker's "plain container" passes its settings (passwords too) in a file only you can read, not on the command
    line.
- **An encrypted rclone config no longer freezes the app.** rclone waited for its password on the app's own
  screen. Now it says it needs the password and stops.
- **Your settings survive a power cut.** state.json is on the disk before it replaces the old one.
- **Add-ons:**
  - Every list of an add-on's actions is checked and guarded, so a mistake in one never stops the app.
  - A copy of the Immich add-on you edited in your own plugins folder stays yours. It used to be moved and then
    replaced by "Update".
  - PLUGINS.md now says plainly that an approved plugin can do anything you can, including sudo while sudo still
    remembers your password.
- **Docker:**
  - Installing it says that the docker group can become root without a password, and how to undo it.
  - On Debian 11/12, Docker Compose points to Docker's own repository. Debian's own package is version 1, which
    Immich can't use.

- **🏠 Back Up Someone Else Here is safer** (found in the review).
  - **Folders that are refused:** the guest owns its folder, so it can't be inside (or hold) places root reads or
    runs: /etc, /usr, /var/lib, /var/lib/backupmanager, /root and the like. Before, a guest given such a folder could
    plant files there and become root.
  - **Checked three times:** in the guide, again right before the setup script is written, and by the setup script
    itself, which follows links on the way.
  - **A storage limit:** a guest's backups have a limit (500 GB unless you change it; 0 = none), so their computer,
    or something gone wrong on it, can't fill your disk and make your own backups fail.
  - **Not in your home, and never inside another guest's folder:** with a sync, a guest could otherwise plant
    programs that run as you, or one guest could move another's files.
  - **Revoke still works** for a guest set up earlier in a place that's now refused.
  - **Their script:** this computer's name is checked before it's written into their script, and their password
    file's path works with spaces in it.
- **Proven for real:** a test now runs the real backup script on an Immich-shaped folder (photos in a folder you
  can't write in, a database folder you can't read). It checks that the photos, compose file, .env and dump are in
  the backup, and the database files and thumbnails aren't.

### 2026.12.10.183

**🧩 Add-ons can add to the rest of the app** (your idea: fully integrated, not only in their own corner).
- **Any page's menu:** an add-on can add entries to a page's ≡ Actions (the Docker and Podman pages' ☰ Actions too).
- **A row's own menu:** an add-on can add entries to what Enter on a row offers. It's told that row's text, and when
  the row is a backup job, a copy of the job.
- **The rules:**
  - Each entry says which add-on it comes from: "🧩 Immich: …".
  - An add-on can only add entries; it can never change or hide the app's own buttons.
  - At most 8 entries per add-on in each menu.
  - Entries run only while their add-on is on, and a mistake in one is caught and shown, never stopping the app.
- **📸 Immich does this now:**
  - the Docker page's ☰ Actions: 🚀 Set up a new Immich here;
  - Enter on Immich's stack or containers: 📸 Protect this Immich, and its status page;
  - the Restic page's ≡ Actions: 📸 Protect my Immich.
- **PLUGINS.md** explains `contributes(app, where)`: which page, which table, what's in the row.
- **The Docker / Podman module** is updated for this; the app offers the new module.

### 2026.12.10.182

**🧩 Add-ons in the menu, each with its own page** (your idea).
- **The words:** add-ons are the files you add, your own or official ones like 📸 Immich. Plugins are still the app's
  built-in page groups (Restic, Docker…). Both are managed on one page, now called "Plugins & Add-ons".
- **The menu:** a new 🧩 Add-ons section lists each add-on that's on, with "Manage add-ons" at its end. It's only there
  when an add-on is on.
- **Its own page:** an add-on can describe a page — a short intro, a table, what each row offers, and its actions. The
  app draws it the same way as every other page.
  - Everything an add-on writes is shown exactly as written (never read as styling).
  - A mistake in an add-on shows an empty page that says so, and never stops the app.
  - An add-on you turn off or stop trusting stops at once, even on a page that's already open: none of its actions
    run any more.
  - ⭐ Favorites and the top bar know each add-on's page by its name.
  - An add-on without a page opens its actions as a menu.
- **📸 Immich's page:**
  - whether Immich is running, and its image;
  - its database and where its photos are, with the free space there;
  - which backup protects it;
  - how old the last database dump is (⚠️ after two days);
  - which Immich version the backup was made with.

  Enter on a row offers what fits that row, such as 📸 Protect or ♻️ how to put it back.
- **Ctrl+P finds add-ons** and every action they offer.
- **PLUGINS.md** explains `page(app)`, so you or your LLM can give your own add-on a page.

### 2026.12.10.181

**Docker Compose is in the dependency list** (your report: it wasn't).
- **The problem:** Docker showed ✓ even without Compose, and Ubuntu's `docker.io` comes without it. Yet the Docker
  plugin's stacks and setting up Immich need it.
- **Now:** it's its own dependency, needed by the Docker plugin and the Immich plugin.
- **How it's found:** as the `docker-compose` program, or as Docker's own Compose plugin file (Compose v2 isn't a
  program on your PATH).
- **What it installs:** `docker-compose-v2` on Ubuntu and its family (Mint, Pop!_OS, Zorin), `docker-compose` on
  Debian, Fedora, Arch and openSUSE, `docker-cli-compose` on Alpine. With Docker's own repository it's
  `docker-compose-plugin`, as the note says.
- **The Docker page** checks for it and offers it, along with Docker.
- **Setting up Immich without Compose** now offers to install it first, and a Compose installed a moment ago is found.
- **Compose version 1 is refused before anything is written.** That's Debian 12's `docker-compose`, and Immich needs
  version 2. The message says what to install instead: `docker-compose-plugin` from Docker's own repository, which is
  also the way on Rocky and Alma.

### 2026.12.10.180

**📸 Immich plugin: 🚀 Set up a new Immich here, through the Docker plugin.** Click Immich in 🧩 Plugins.

It follows Immich's own install:
- **The files:** its `docker-compose.yml` and `example.env` **from its latest release**, not from `main`, which may
  not match a release.
- **The settings (`.env`):**
  - your photo folder;
  - the database on a **local disk** (a network share is refused, since Immich doesn't support that);
  - a random database password of letters and digits, as Immich asks;
  - your time zone;
  - the **exact version pinned**, so updates happen when you choose, and a backup always knows which version made it.
- **How it's made:** with the Docker plugin's own "new stack" (`.env` readable by you only), then started. The first
  start downloads Immich, which takes a few minutes.
- **Who can open its web page (port 2283):**
  - **Phones and computers on your network:** Immich's default.
  - **Only this computer:** the port is bound to 127.0.0.1. Docker opens its ports itself, past this computer's
    firewall, so this is what really keeps it off the network.
- **The Docker page connects first,** in the background. If Docker isn't usable here, nothing is written.
- **Refused:** a database folder that already holds data, and an existing "immich" stack.
- **Immich's hardware-acceleration files** come along too, for when you turn that on.
- **Afterwards:** 📸 Protect it now, which backs up its database and photos together.

It needs the Docker plugin on. Not checked against a full Immich start here; the pieces are tested against Immich's
real current `example.env` and release layout.

### 2026.12.10.179

**Clicking a plugin in 🧩 Plugins now gives that plugin's own actions** (your report: it didn't offer to install it).
- **The rule:** this follows the rule the menus already keep. ≡ Actions holds page-wide things; clicking a row (or
  Enter) gives what can be done with that item.
- **A plugin's menu:**
  - Install it (or Update it), or Turn it on;
  - open its pages;
  - turn it off, or remove a downloaded one;
  - what it's for.
  - For Immich, also its own actions: 📸 Protect my Immich, ♻️ how to put it back.
- **≡ Actions** keeps 🚀 Guided Setup, 🧩 Your Own Plugins and 🔄 Refresh. The "…Selected" buttons are gone, since the
  plugin's own menu does that.

### 2026.12.10.178

**📸 Immich is an official plugin, maintained with backupmanager.** It's now listed with the others: a row in the
🧩 Plugins table (✅ Install / Turn On, ⏸ Turn Off, 🗑 Remove), and a line in 🚀 Guided Setup, ticked when a running
Immich is found.
- **✅ on a plugin that's already on** opens its actions (📸 Protect my Immich, ♻️ how to put it back).
- **Turning it off** stops it loading. A backup job it set up is an ordinary job: it stays and keeps running.
- **🧩 Your Own Plugins** now lists only the plugins you added yourself.
- **Official plugins live in their own folder** (`~/.config/backupmanager/official-plugins/`), and load only as the
  exact file this version pins. A plugin of yours named `immich.py` stays yours: it's never shown, run or overwritten
  as the official one.
- **An update after you turned it off** installs and loads in one press.
- **🚀 Guided Setup** doesn't tick a plugin you turned off just because its program runs.

### 2026.12.10.177

**🧩 Your own plugins.** A plugin adds support for one more program or place. Anyone can write one, or have their
LLM write one, for their own computer.

- **Where:** a plugin is one Python file in `~/.config/backupmanager/plugins/`.
- **How it's trusted:**
  - **It never loads by itself.** Under 🧩 Plugins › 🧩 Your Own Plugins you see what it says it is (read without
    running it), where it is, and its first lines, and you approve it with a typed "I agree".
  - **The approval is for that exact file.** If one byte changes, it isn't loaded until you approve it again.
  - **A file anyone but you could change is refused.**
  - **A plugin's mistakes are logged,** and never stop the app.
- **How to write one:** [PLUGINS.md](PLUGINS.md) describes the contract (`PLUGIN`, `actions(app)`, `doctor_rows`), the
  app's building blocks worth using, and the rules to keep. Point your LLM at it.
- **Official plugins** (in this repository) are pinned by each version like the modules, and install without the
  approval step.

**📸 The first official plugin: Immich**, the worked example. It backs up Immich the way Immich's own docs say.
- **What it finds:** your running Immich (Docker or Podman), its compose folder and `.env`.
- **What it backs up together:**
  - its **database**, dumped before every backup with `pg_dumpall`, the dump Immich's docs recommend;
  - the photo folders that matter (`library`, `upload`, `profile`, `backups`). Thumbnails and transcoded video are
    left out, since Immich makes them again.
  - its `.env` and compose file;
  - **which Immich version** made the backup, because a dump must go back into the same version.
- **The rest:** where the backup goes, which tool, how often and the password are picked in the first-backup guide
  you already know.
- **Putting it back:** "♻️ How to put Immich back" gives the steps from Immich's docs.
- **🩺 The Setup Doctor** says when Immich runs here but nothing backs up its database.
- **Checked for real on every change (CI):** Immich's own Postgres image (the tag read from Immich's latest release)
  gets 500 rows. The plugin's generated dump step runs, the dump is restored into a fresh database following the
  plugin's restore steps, and all 500 rows come back.
- **Next:** deploying Immich through the Docker plugin (optional).

**Made safe in review, before release:**
- **What you approve is what runs.**
  - The whole file is shown, as plain text, before the question. Nothing in it can style itself out of sight.
  - A file that sets PLUGIN more than once, or not at the top, is refused, so what it says it is can't differ from
    what runs.
- **Untrusting an official plugin sticks.** An official plugin from an older version is offered as an update.
- **Plugins load only for the screen app,** never for the background services (the uptime monitor, the 📮 outbox).
- **A plugin's bad Setup Doctor rows are dropped,** and can't break the Doctor.
- **Immich:**
  - it's found under Docker and Podman, also right after an image update;
  - every compose file is kept;
  - the restore steps use the names found here;
  - the version recorded is the image's exact ID and version, not just a tag like "release";
  - the search doesn't freeze the screen.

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

### 2026.12.10.171

Root and safety fixes from a focused review of the code that runs as root or deletes things. Each fix was reviewed
again before release.

**Restoring a deleted job never copies root's files back from your folder.**
- **The problem:** deleted jobs keep copies of their files under `~/.config/backupmanager/deleted/`, a folder your
  user can write to. ♻ Restore put root's files back from there, with the path and permissions stored there, and
  enabled the system units named there. A deleted compose stack did the same with sudo.
- **Why it mattered:** anything running as you could have planted a file that root then installed. A Backrest
  plan's `.env` is even read by root's script.
- **Backrest plans and snapshot schedules:** their root files are written again from the job's settings, through the
  same checks as saving it. Only the plan's repository password comes from the stored copy, as data. A copy without
  it isn't restored, so you don't get a plan whose every run fails.
- **A rebuild that fails** takes away whatever it got to write, so no timer runs for a job that isn't listed.
- **A system mount** isn't restored: set it up again on the Mounts page.
- **A compose file that needs root** to put back: you get the command, to run after looking at the file.

**A snapshot schedule's name can no longer aim root's files outside their folders.** Names with `/` or `..` are
refused before anything is written. Names made in the app were already safe.

**Two-way syncs run by root only keep old file versions in folders nobody else can change.**
- **What it does:** a two-way sync keeps the versions it replaced in `.backupmanager-kept`, beside each side.
- **Now, for root:** every folder from `/` down to there must be root's own and closed to others. Root then uses the
  resolved path, so another user can't swap in a link.
- **Otherwise:** the copies are kept with the job's own state.

**Clean uninstall can no longer empty root's whole crontab.**
- **The problem:** it read root's crontab twice. If the second read failed (sudo cancelled), an empty crontab
  replaced all of root's other lines.
- **Now:** it reads once and writes only if that worked.
- **Also removed now:** root's copy of the rclone config password.

**"Remove job & wipe remote" refuses whole system, disk and home folders, however they're written.**
- **Spellings now caught:** `//home/x`, `/home/x/../x`, `remote:.`.
- **Places now refused:**
  - any top-level folder;
  - anything right inside a system folder or a mount point (`/usr/local`, `/var/lib`, `/mnt/usb`);
  - home folders and their hidden folders (`/home/x/.ssh`, `/var/home/x`);
  - NAS volumes and homes.
- **Where:** over SSH and as absolute paths on SFTP/SMB remotes.
- **Also refused:**
  - whole disks at the usual mount points (`/media/<user>/<disk>`);
  - hidden folders in an SFTP login's home folder (`nas:.ssh`);
  - paths with `..`;
  - rclone remotes that are folders on this computer (type local or alias);
  - remotes whose kind can't be read (locked rclone settings, `name,option=…:` remotes).

**A root-scheduled sync whose crontab line couldn't be taken down stays listed, and it isn't switched to another
schedule (both would run).** This covers removing it, merging it, pausing it, changing how it runs, and removing the
remote it uses. Before, it could disappear from the app while root kept running it.

### 2026.12.10.170

**Restore kit: putting back your settings works the same on minimal systems without `cmp`.**
- **What it does:** before overwriting a file, the kit compares it with the saved copy. When they differ, it keeps the
  current one as `….before-restore-<time>`.
- **The problem:** that comparison used `cmp`, from diffutils, which some minimal installs leave out. openSUSE
  Tumbleweed's minimal image is one. Without it, every file looked "different" and got an extra copy. Nothing was lost,
  but it was noisy.
- **Now:** where `cmp` is missing, the kit compares SHA-256 sums instead. A sum that can't be made counts as
  "different", so the old file is always kept.

**All seven distros checked in real throw-away VMs:** Ubuntu 24.04 and 22.04, Debian 12, Fedora 45, Rocky 9.9, Arch
and openSUSE Tumbleweed.
- **What was checked:** the app starts and its self-test opens every page; its install plan really installs restic and
  rclone; a real backup and restore works; the restore kit parses; root jobs start.
- **SELinux:** on Fedora, Rocky and openSUSE, with SELinux enforcing, a root job's script in /usr/local/lib also ran
  when started directly. So the switch to starting them through `/bin/bash` (2026.12.10.165) wasn't required. It stays
  as a harmless precaution.
- **tools/distro-checks.sh:**
  - Rocky 9 and openSUSE Tumbleweed boot with UEFI.
  - On openSUSE, the user-side checks run with SELinux permissive, because there cloud-init itself may not switch user.
    The root-unit checks still run with it enforcing.
  - When the backup-and-restore check fails, it now shows restic's message.

### 2026.12.10.169

**Closing the app while a background check is still running no longer ends in a crash message.**
- **The problem:** a check's result (Tool Updates, for example) could arrive after its page and the status bar had
  already been taken down. Updating them then crashed the app on its way out.
- **Now:** a result like that still runs, so anything it saves is still saved. Only "that's no longer on the screen"
  is ignored.
- **How it was found:** CI on Python 3.14 caught it.

### 2026.12.10.168

**The app still couldn't start on Python 3.10 (Ubuntu 22.04 and its family): fixed for real this time.**
- **What 2026.12.10.167 missed:** two more lines put the f-string's own quote inside `{…}`, but only inside another
  string, like `"Couldn't …"` within `f'…'`. Python 3.12+ reads that; 3.10 doesn't.
- **How it was found:** a real Ubuntu 22.04 machine (a throw-away VM) running the app, not just a check.
- **Guard:** the test that looks for these now also catches that case, and it checks `tools/` too. CI still compiles on
  3.10.
- **No change to what the app does:** the ZFS scrub schedule's command and the VM-restore script come out exactly as
  before.

**A saved Backrest plan without a folder list no longer stops the app from starting.** Before, it crashed while
filling the Backrest table.

**tools/distro-checks.sh (for development):** Debian's cloud images and the newer x86-64-v2 distros (Rocky 9,
openSUSE Tumbleweed) now really run their checks.
- **Debian:** its trimmed cloud kernel couldn't read the virtual CD with the setup. It now comes as a disk.
- **Rocky 9 and openSUSE Tumbleweed:** the VM gets the host's CPU type.

### 2026.12.10.167

**The app couldn't start on Python 3.10, which is Ubuntu 22.04's** (and so Mint 21, Zorin 17 and Pop!_OS 22.04).
- **Cause:** a few lines used a form of Python's f-strings, a backslash or a quote inside `{…}`, that only Python 3.12+
  accepts. On 3.10 the whole file fails to load with a syntax error.
- **When:** the first of them had been there since the project's first build. The new CI run on Python 3.10 found it.
- **Fixed:** all five places.
- **Guarded:** a test reads the code with Python's own tokenizer and fails if such an f-string comes back, even where
  CI's 3.10 run is skipped.

### 2026.12.10.166

Fixes and polish from researching Python and Textual, the toolkit the app is built on. App-only: no job files to
rewrite.

**Two bugs:**
- **Text in brackets could crash the whole app.** A path like `[/srv/restic]`, a file "song [live].mp3" or a name in
  brackets, shown in the status line, a message or a label, was read as styling. An unmatched one stopped the app; a
  matched one silently disappeared. Now:
  - The status line and messages keep only the app's own styling and show everything else as typed.
  - Anywhere else, text that can't be read as styling is shown plainly, instead of stopping the app.
- **"Nothing picked" in drop-down lists was checked wrongly.** Textual 8 renamed its "nothing picked" value, and the
  old name quietly became `False`. Picking a discovery source or a remote could hand on the text "Select.NULL" as if it
  were a real value. All 27 checks now recognise it on any Textual version.

- **Start-up checks ran in the folder you started the app from.** Python looks there first, so a `json.py` or
  `shutil.py` lying in, say, Downloads would have been imported and run as you. It could also make a working setup
  look broken and get it rebuilt. Every start-up check and install now runs from `/`, and the app's own start sets
  Python's module search to its own folder. Found while reviewing this release's faster start, which had the same
  flaw.

**Polish:**
- **Ctrl+P "Search actions":** finds any page, button or job by typing a few letters. It's shown in the footer
  (Textual's own hint just said "palette") and explained on the Home help.
- **Tables keep your place** when they refresh (`r`, or after an action). The cursor goes back to the same item,
  matched by its first column, instead of jumping to the top. The folder listings and the snapshot list are left out,
  because their rows change meaning.
- **`/` in a table finds the next row** containing your text. It never hides rows, because a row menu must always act
  on the row you see.
- **Small terminals** (80 columns, a phone over SSH): the less-used top-bar buttons (Theme, About, ☆) step aside. Ctrl+P
  still finds them.
- **No backups yet:** "🚀 Set Up My First Backup" has the focus, so Enter starts it.
- **The Linux text console and terminals without UTF-8** get plain symbols automatically, since emoji show as boxes
  there. A choice made in 🎨 Theme always wins.
- **Over SSH:** no animations.
- **The missing-tools button** stays red instead of blinking.
- **`--help` and `-h`** print the commands at once, without starting the program or setting anything up.
- **About half a second faster start:** Python now keeps its compiled copy of the app (1.7 s to 1.1 s measured here).
- **Textual updates:** users get the newest Textual of the tested major version (8.x) only. A new major renames things
  and has to be tested first. CI now runs the tests weekly against the newest Textual, and on Python 3.10 and 3.14 as
  well as 3.12 (new in CI, not yet run).
- **The self-test** (`--self-test`) no longer stops on a page that asks for sudo. It never asks for sudo now; it changes
  nothing.

### 2026.12.10.165

Fixes from researching every supported distro: Debian/Ubuntu (with Mint, Zorin and Pop!_OS), Fedora, Rocky/Alma/RHEL,
Arch (with Manjaro and EndeavourOS) and openSUSE. This changes job files, so the app asks once to write them again:
say yes. The compatibility table (README › Requirements) now states what's supported, what should work and what
isn't supported.

**Jobs that could fail without telling you:**
- **Root jobs on SELinux systems** (Fedora, Rocky/Alma/RHEL, openSUSE Tumbleweed and Leap 16): Backrest plans, their
  checks, replication, snapshot schedules and disk health. systemd started their scripts directly, and SELinux treats a
  script in `/usr/local/lib` as a library that may not be run. The job never started, and no alert said so. They now
  start through `/bin/bash`, which only reads them.
  - This comes from reading the SELinux policy. It hasn't been seen on a real machine yet: a Rocky VM check is next.
- **After a release upgrade** (Ubuntu 22.04→24.04, Mint 21→22, Debian 12→13), the app's private Python pointed at a
  different Python version. Rebuilding it then failed, so every timer that runs the app stopped until you opened it,
  including the uptime monitor. The rebuild now uses the system's own Python.
- **Units now run the app with its own Python**, never a bare `python3`, which is 3.9 on Rocky/Alma 9 and too old.
- **Alerts from root jobs on openSUSE Leap 15** (system Python 3.6) were lost. They now use a Python that can send them.
- **Restored cron jobs** never ran on Arch, Fedora and openSUSE, because the restore kit didn't start the cron service.
  It does now.
- **SSH hardening on openSUSE Tumbleweed / Leap 16:** the distro's sshd settings live in `/usr/etc`, and
  `/etc/ssh/sshd_config` may not exist. The app created one, so sshd lost every distro default, `Subsystem sftp`
  included, and SFTP backups stopped. It now leaves that file alone there.

**Getting started:**
- **Rocky/Alma 9 (Python 3.9):** the app starts itself with a newer Python when one is installed, and otherwise
  says to `dnf install python3.12`. The right pip package is installed for it.
- **Debian installed with a root password** has no sudo. The app crashed on first start; it now says what to run as
  root. Inside the app, an action that needs sudo says how to get it.
- **Arch:** installing a tool also updates the system in the same step, because Arch doesn't support installing
  against an old package list (failed downloads, mixed versions). pacman shows what it will do and asks.
- **openSUSE:** the app installs the package that gives Python's venv its pip. Older installs ask for root's password
  at sudo, and the app now says so.
- **Systems without systemd** (Alpine, Void, Artix, Devuan) and **image-based ones** (Silverblue, Aeon, NixOS,
  SteamOS) are told so at start and in the Doctor. The app no longer offers to install systemd.

**Package notes, per distro:**
- **ZFS:**
  - Debian: needs contrib and kernel headers.
  - Fedora: install kernel-devel first, and Secure Boot needs the module signed.
  - Arch: installs the kernel headers zfs-dkms needs.
  - Manjaro: uses its own linuxXY-zfs packages.
  - Ubuntu: a newer HWE kernel's module is no longer reported as a problem.
- **Rocky/Alma:** EPEL now covers apprise, ufw, qrencode and ntfs-3g, and CRB is turned on with it. Btrfs (not in
  RHEL/Rocky kernels), Syncthing (not in EPEL 9) and Docker each get a note.
- **Kopia** is in Tumbleweed's own repositories.
- **A snap-installed rclone or restic** is flagged. It can't read its settings in your home folder, or root's
  folders, and `rclone mount` doesn't work in it.
- **The WireGuard `resolvconf` hint** names the right package for each distro.
- **Desktop popups** say when notify-send isn't installed.
- **The firewall module** is also detected by firewalld.
- **Restic "copy to a second repository" jobs** warn when restic is older than 0.14 (Ubuntu 22.04's is 0.12).

**Restore kit:**
- installs `tar` when it's missing (Rocky/Alma minimal installs)
- turns on EPEL and CRB on Rocky/Alma before installing restic, rclone or borg
- starts the cron service
- warns when the distro's rclone is too old for two-way syncs

**Btrfs:**
- A snapshot schedule warns about subvolumes mounted inside its folder (openSUSE's `/home` and `/var`, Arch's
  `@home`). A Btrfs snapshot doesn't include them.
- A folder's existing `.snapshots` (usually snapper's) is never used for this app's snapshots.

**SELinux:**
- Restore drills no longer fail just because restic can't set SELinux labels in the test folder (restic 0.17+;
  not checked on a real system yet).
- Sharing a folder installs `semanage` when it's missing. Labels set the fallback way are lost at the next full
  relabel.

### 2026.12.10.164

Two extra options, picked by the owner.

**💾 Back up an encrypted disk's header** (Disks page → Enter on an encrypted disk)
- The first megabytes of a LUKS disk hold the keys its passwords unlock. If they're damaged (a bad sector, a tool that
  wrote to the wrong disk), the data can't be opened, even with the right password. A copy brings the disk back.
- The copy is saved in your settings folder, readable only by you, and filed with your passwords. A config backup
  carries it only when it includes passwords, so keep those encrypted.
- With the copy, any password the disk had when it was saved still opens the disk, even after you change it. The
  dialog says so: after changing a password, save a new copy and delete the old one.
- The restore kit says how to put a copy back. The Doctor notes an encrypted disk that has no copy.
- Root writes the copy only into a folder of its own, and the app then copies it out as you. Root never writes into
  your folder, because a link swapped in there could turn root's write into one on any file.

**🔑 Scheduled jobs with an encrypted rclone config** (Doctor → the "rclone settings" row)
- Type the password once. It's checked against your rclone settings, then stored in a file only you can read. Jobs
  that run on their own read it into rclone's environment, never onto a command line. Root's jobs get root's own copy.
- The trade-off, said in the dialog: anything running as you can read it, the same as an unencrypted config. The
  encryption still protects copies of the settings that leave this computer.
- Saving it writes every job's files again, so existing jobs pick it up. Nobody else gets a new rewrite prompt.
- If the stored password stops working (you changed it), the Doctor shows it in red, and a failed run's hint says to
  store it again. Removing it removes root's copy too.

**Checked on real tools:**
- cryptsetup: saving a header copy, a damaged header that no longer opens, and the restore command opening it again,
  all on a test file.
- rclone 1.76: an encrypted config opened by the right password, refused with a wrong one, and opened by a job script
  through the stored file.

### 2026.12.10.163

The rest of the research follow-ups: app-only, so no job files to rewrite.

- **Doctor:**
  - It warns when your rclone settings are encrypted and cloud jobs run without you (on a schedule or in real time).
    Such a job can't type the password, so it fails.
  - It notes a Google Drive remote that uses rclone's shared Google app, which Google limits and rclone is retiring.
  - It notes a B2 bucket that may keep (and bill) every deleted file as an old version.
  - Both notes also find a remote used through an encrypted remote.
- **Failed-run hints** now cover:
  - a cloud login that ran out (`invalid_grant`): reconnect it
  - encrypted rclone settings
  - a server that redirects from https to plain http, which rclone 1.76+ refuses
- **New encrypted remotes on OneDrive or Dropbox** use rclone's shorter spelling for encrypted names, so longer file
  names fit. Existing remotes are unchanged.
- **Desktop popups** now also work on systems without systemd's per-user message bus. The address is read from one of
  your own desktop programs.
- **WireGuard:** saving a tunnel now warns when:
  - it sets DNS but no `resolvconf` command is installed, so the tunnel wouldn't come up
  - the server is given by name while its address is kept outside a full tunnel, since a changing address would cut the
    tunnel off
- **Samba:** the guest-share note explains that a mistyped user name logs in as a guest.

**Left out:** a Doctor row for restic snapshots under this computer's old name. Finding them means opening every
repository, which is too slow for the Doctor. The Integrity check is the place for it if it's wanted.

### 2026.12.10.162

The follow-ups to last release's research: the recommended ones plus the smaller fixes that touch job scripts. This
changes job scripts again, so the app asks once more to write your job files: say yes.

**ZFS replication**
- **A transfer cut off midway is resumed.** A network drop during a big first copy used to mean starting over from
  zero. What arrived is now kept on the copy, and the next run carries on from there before making a new snapshot.
  - If resuming fails again, what arrived stays for the run after.
  - Only a part that can't be resumed at all (its snapshot gone here) is thrown away and sent again.
  - With a protected copy, that last step is left for you to do on that machine.
- **A tiny bookmark is kept after each run.** If the replication snapshots here are deleted (by hand, or by another
  tool), the copy carries on from the bookmark instead of needing a full resend.
- **"Protect the copy's history"** (new replications, ZFS): the other machine lets this one only add snapshots, and
  each arriving snapshot is held there. If this computer is ever taken over, it can't delete the copy's history.
  - The copy then keeps every snapshot. The setup text shows how to thin them on that machine.
  - Holds were used because the stricter "receive:append" right isn't in most ZFS versions yet (not in 2.2).
  - The ransomware check lists ZFS replications and whether their history is protected.
  - It can't be combined with "use sudo on the other machine": with sudo, this computer would act as root there and
    could delete the copy after all.
- **New ZFS pools stay readable by OpenZFS 2.1**, so an older rescue system (Ubuntu 22.04, for example) can still
  import them. The newest features stay off until you turn them on.
- **The monthly ZFS scrub** now waits until it's done, so it shows as running (OpenZFS 2.0+; older ones start it as
  before). A scrub that's already running is no longer a failure.

**Btrfs**
- When an incremental replication fails and a full copy goes across instead, you're now told, because it points to a
  problem on the other side.
- The daily disk check warns when part of a Btrfs filesystem is stored with a different layout than the rest (written
  while a disk was missing), and shows the command to convert it back.

**restic**
- **Prune weekly:** old snapshots are still picked every run, but their space is freed (prune) once a week. Prune reads
  and rewrites the repository's data, which is slow and, on cloud storage, costs downloads. "Remove old snapshots now"
  still prunes at once, and the weekly count starts again from there.
- **Locks:** another restic working on the same repository is waited for (up to 10 minutes) instead of failing at once
  (restic 0.16+). A leftover lock is cleared only when no other restic runs on this computer. restic counts a lock as
  stale when it can't signal its owner, so another user's or root's restic, still working, would look stale.
- **Samba / Windows shares:** a folder or repository on one gets restic's own fix for its "interrupted system call"
  errors.

**Hung connections:** a connection that dies in the middle of a Borg or rsync run is noticed within about 3 minutes.
Before, the run could hang forever, holding its lock, and every later run was skipped.

**Borg:** a repository another computer is backing up to right now is waited for (10 minutes) instead of failing after
one second.

**Two-way sync:** kept copies are used only where the cloud service can move files on its own. Elsewhere every run
failed instead. Kept copies are switched off only when rclone says the service can't move files. If rclone couldn't
answer (a network blip), they stay on. The answer is remembered for a week, because asking connects to the server.

**Alerts:** when a note from a root job reached some services but not others (a desktop popup worked, Discord was
down), only the ones it missed are tried again, with the same title (a "✅ Recovered" stays one). Before, it counted as
sent. A popup isn't tried again later: it would pop up out of context.

**Smaller fixes**
- **rsync before 3.2.4** (older distributions): remote paths with spaces work. The fix is used only for such paths,
  because it also stops `~` from being expanded on the other side.
- **Encrypted tar archives:** the password isn't left in gpg's cache, so a restore test right after a backup proves the
  password, not the cache.
- **Scheduled syncs (cron):** a `%` in a path or name works. Cron reads it as "new line", even inside quotes.
- **Encrypted rclone config:** a sync job gets a clear error instead of waiting for a password nobody can type.
- **rclone's live-progress connection** now needs a login made up for each run, so other users of this computer can't
  see which files are being copied. The trade-off: a sync that runs as root no longer shows live progress in the
  app, because the app can't read root's login.

**Decided against:** Borg and tar archive names in UTC, to avoid a clash at the autumn clock change.
- For tar jobs, switching would make the newest archive sort before older local-time names, so "keep the newest N"
  could delete the new one.
- The clash it would prevent needs a timer to fire at the exact same second twice.

**Checked on real tools:**
- restic's `--retry-lock` (0.16.4) and Borg's `--lock-wait` (1.2.8) are confirmed in their help.
- The new rclone progress login was tested with rclone 1.76: refused without the login, answered with it.
- `rclone backend features` was run for real.
- The ZFS resume, bookmark and protected-history behaviour are new checks in `tools/root-checks.sh`. Run it again to
  verify them on real ZFS.

### 2026.12.10.161

Fixes from research into how the tools this app drives behave in real use: their docs, change logs, source code
and bug reports. Each one was checked against the code here. This changes job scripts, so the app asks once to write
your job files again: say yes.

**Could lose data. Fixed:**
- **VM backups (snapshot mode):** merging the backup snapshot back now goes only into the VM's own disk file. Before,
  libvirt's default merged all the way down. When a VM's disk is built on a shared base image (linked clones,
  cloud-image VMs), the merge went into that base and damaged every other VM built on it.
- **VM backups, more:**
  - A backup snapshot still in place (from a run that was killed, or another backup of the same VM still going) now
    fails the step loudly, with the command to fix it. It is not merged back automatically: it may be another job's,
    still being read.
  - When the guest agent answers but can't freeze the file systems, the snapshot is taken without freezing, and the
    log says so. Before, the backup failed or hung.
  - In shutdown mode the VM is always started again afterwards. When it's still shutting down at that point, the
    start waits for it to be off (up to 5 minutes).
  - The saved VM definition is now the one to `define` from.
  - The base-image check now also works for VMs that are switched off.
- **restic, "keep all" (-1) on restic older than 0.16:** old versions took -1, then forgot snapshots they should have
  kept. It's now a number no schedule reaches.
- **restic, other computers' snapshots:** old snapshots are thinned only for this computer. Another computer backing up
  into the same repository under the same job name keeps its own. Snapshots made under this computer's earlier name
  (after a rename) are no longer thinned: thin them by hand if the repository grows.
- **restic, missing source folder:** restic skips a source folder that's gone and backs up the rest. The run now says
  "a source folder is missing" instead of looking fine.
- **ZFS replication, snapshots taken on the copy:** receiving destroys every snapshot on the copy that's newer than the
  common one, whatever its name. Only the app's own snapshots were checked. The copy's own snapshots (its own schedule,
  or ones made by hand) were silently destroyed each run. Now the run stops and says why.
- **ZFS replication, other changes:**
  - Only the replication snapshots go across. Other snapshots piled up on the copy, never pruned.
  - An encrypted dataset is sent raw: the copy stays encrypted, needs no key there, and replication no longer fails
    after each reboot.
  - Raw sends are used only for new copies, or copies that were already made that way. Switching an existing copy
    would break its chain.
- **Btrfs RAID1C3:** a new filesystem now keeps three copies of its own metadata too. With two copies, losing 2 disks
  lost everything, the very case RAID1C3 is chosen for.
- **tar archives:**
  - A remote archive is written under a temporary name and renamed only when complete. A run that was cut off used to
    leave a short archive that counted as a kept one and pushed out a good older one.
  - Local archives are written to disk before the rename, so a power cut can't leave a short one either.
- **rsync, deletion limit:** rsync's exit code keeps only one reason, so "files vanished" could hide "deletion limit
  reached". The log is checked for it now.
- **Two-way sync retries:** each retry is now judged by its own lines in the run log. An earlier try's "too many
  deletes" could have decided the next step.
- **Google Drive shortcuts:** a mirror into Google Drive leaves them out. A mirror deletes what isn't on your side, and
  deleting a shortcut deletes the files in the folder it points to, wherever that folder is (rclone's own warning).
  Two-way jobs and copies from Drive are unchanged: for them, leaving shortcuts out would look like deleted files.
- **Wiping a disk:** each partition is wiped first, then the disk. Old pool and filesystem records inside partitions
  came back when a new partition was made in the same place.
- **Borg, other computers' locks:** a leftover lock is broken only when this computer made it (Borg's own name for the
  computer). With a repository shared by several computers, another computer's running backup could lose its lock.

**Could fail without telling you. Fixed:**
- **Discord, long messages:** a message over Discord's limits (a long log tail, many folders) was refused whole, so the
  alert never arrived. Messages are now cut to fit.
- **Discord, many at once:** when Discord says "too many at once", the message is sent again after the wait it asks
  for. This happens when several jobs fail together.
- **Doctor, logged out:** it now warns when scheduled jobs that run as you won't run while nobody is logged in, and
  shows the fix.
- **Timer runs after start-up:** a missed run caught up at start-up waits up to 2 minutes for the network.
- **Borg:**
  - Exit codes are read the classic way whatever your settings say.
  - Borg 2 is refused at save, with a clear reason: its commands and repositories differ.
- **Kopia:**
  - "Saved, but some files couldn't be read" is now a warning, not a failure.
  - Its check no longer passes when Kopia found errors.
- **Backrest import:**
  - Options and environment settings that would make root run a program are refused, and so are options that read a
    file in a home folder. Files elsewhere, such as /etc, are fine.
  - Settings that Backrest fills in from its own environment (`${…}`) are flagged.
  - Its repository-wide thinning rule is pointed out.
- **Restore kit:** it warns when restic is too old to open the repository (older than 0.14).
- **rclone remotes:** names with spaces and remotes with a description are read correctly.
- **rclone version notes:** they now mention the SFTP and Seafile fixes in newer rclone.
- **Daily disk check:**
  - It no longer wakes sleeping disks.
  - It warns when an SSD has used 90% of its rated writes.
- **Two-way sync, kept copies:**
  - A local side keeps them beside the folder (same disk) instead of in your home folder's cache. Copies already kept
    in the cache are still cleared after 30 days.
  - When the cloud side can't keep copies at all, the run carries on without them.
- **Alert services:**
  - The Gotify token is sent in a header, so it stays out of web server logs.
  - ntfy titles keep their emoji.
  - Long ntfy messages arrive as text, not an attachment.

**Checked on real tools:** the VM snapshot flags (virsh help), the base-image chain (qemu-img), Borg's lock owner
(Borg 1.2.8), rclone's remote list (1.76), and smartctl's sleep option (its manual). Kopia's "Created snapshot with root"
line comes from its source and hasn't been seen in a real run yet. ZFS raw sends and the copy's-own-snapshots refusal are
in `tools/root-checks.sh`: run it again to verify them on real ZFS.

### 2026.12.10.160

**Fewer, better alerts — and backups that notice when something's off.** This version asks once to rewrite your job
files (the changes are in the scripts) — say yes.

- **The same failure no longer alerts again and again.** A sync to an offline NAS alerted every few minutes — and
  Discord then blocks the channel, so other jobs' alerts were lost too. Now each job has **"When it keeps failing"**
  (in its alert settings): once, then "still failing" every hour (the default) · once, then quiet · every time.
  When it works again you get one **"✅ Recovered"** — even where success messages are off. Root's jobs (through the
  📮 outbox) follow the same rule.
- **A backup that reads no files, far fewer than usual (under half) or far more (3×) says so** — "⚠️ Unusual size".
  It catches an emptied or unplugged source, a folder that became a link, a forgotten download folder or VM image.
  Each job remembers its last 5 runs. (restic and Borg — they report how many files they read.)
- **"Skipped — an earlier run is still going"** used to be silent. Started by hand it now says it didn't run, and
  three skips in a row send a ⚠️ (one may be stuck).
- **Two-way syncs keep what every run deletes or overwrites** on a side — not only the first run did: a dated folder
  (🗂 Kept copies on the job), cleared after 30 days by its date. A deletion that reached both sides by mistake can
  be fetched back.
- **rsync: "some files vanished while copying"** (exit 24 — normal for a folder in use) no longer counts as a failed
  sync.
- A new test feeds hostile values ($( ), backticks, quotes, line breaks) into every root-script generator.

### 2026.12.10.159

**Making the everyday path work — from the review of the app as a new user meets it.** (No job files change.)

- **🚀 Set Up My First Backup works the first time.** It now makes the `.sync` safety marker for the folder you just
  picked (the first run used to stop: "no .sync marker"). If nothing would tell you when a backup fails, it asks
  first: a desktop notification, your phone / email, or nobody for now. "🧾 Print the DR sheet" opens the sheet.
- **🖥 Desktop notifications** — a new alert channel with nothing to set up (🔔 Alerts › Configure). Sent from timers
  and root's jobs too, while you're logged in.
- **A failed run says how to fix it.** The progress window shows the likely cause in one line (a missing marker, a
  locked repository, a wrong password, a full or unreachable destination, held deletions…) with **🔧 Show Me the
  Job**. Syncs started by hand say it on the status line.
- **Names show as typed in every table.** A file called `song [live].mp3` lost `[live]`, a remote `gdrive:Notes:`
  became an emoji, and some names crashed the table. The ✅ / ⚠️ on 📋 All My Backups was always blank — fixed.
- **The Doctor no longer calls Borg / Kopia `ssh://` repositories "a missing rclone remote".**
- **A new job shows "just created — first run to come"**, not "⚠️ never — overdue". With no backups at all, the
  Doctor and the Security Check say "No backups yet → 🚀 Set Up My First Backup" instead of "all fine".
- **Excludes are one per line.** Comma-separated, a folder named `Invoices, 2024` became two patterns — one could
  skip files you wanted, and the folder still went in. Older jobs' lists are read exactly as before until you edit
  them.
- **The tool's version is checked when a job is saved**: a two-way sync with rclone older than 1.66 says so then —
  not by failing at every run.
- **The Recovery Scorecard shows when each backup was last proven** (a restore drill): "✅ drill 12d ago", and ⚠️
  once it's more than 90 days.
- **🗂 Kept copies** (Enter on a two-way sync): what it kept instead of throwing away — and deleting the ones older
  than 30 days (they were never cleared).
- **A mirror shows what it would do before it's saved** (new, or switched from two-way): a dry run — and if it
  would delete files on Path 2, how many and which, with a typed "I agree".
- `tools/root-checks.sh` — the checks that need root (ZFS / Btrfs replication and snapshot rotation, with the app's
  own scripts) on throw-away file-backed disks only.

### 2026.12.10.158

**Security fixes and disk tools — from the hard review.** This version asks once more to rewrite your job files
(two of the fixes are in root's scripts) — say yes.

Security:
- **A pre-backup command with quotes could partly run a second time, as root, in the wrong folder.** The line that
  logs it pasted the command into a double-quoted `echo` — so `sh -c "cd /srv/app && rm -rf ./sub/*"` deleted in the
  script's own folder from the log line alone. It's logged safely now.
- **A replication host name could run commands as root** (`nas$(…)` was accepted, and root's script was built from
  it). Host and user names are letters, digits and `. _ - : %` now (IPv6 addresses work) — in the SSH forms, and
  again before any root script is made, together with every other value root's replication and Backrest scripts
  are written from (no line breaks or shell characters; names only letters, digits, `. _ -`). One that doesn't pass
  isn't written — its old script keeps running, and the message says how to set it up again. Container names and
  step labels in database-dump steps are quoted too.
- **A shared folder's name could add settings to Samba's config** (a line break in a folder name). Refused now, for
  NFS too.
- **Sharing your home folder (or a folder holding `.ssh`, your saved passwords or rclone's config) to anyone** —
  with "make it readable" — exposed your keys and passwords and made ssh refuse them (SSH backups stopped). Refused
  for anonymous / everyone; named users are fine.

Disks and VMs:

- **Every disk tool checks the drive again just before it acts**: still the same drive under that name, and still
  not in use. A USB drive re-plugged while a form was open can get another drive's name (`/dev/sdb`) — before, the
  action ran on whatever had that name now. Now: "nothing was done", pick it afresh. (The new-pool form too.)
- **The second disk of a mounted multi-disk Btrfs counted as free** — only one of its disks shows as mounted. The
  others are treated as in use now (Delete Partition could change one while the filesystem was mounted).
- **☢ NUKE asks you to type the drive's name**, like Wipe and Format (it already asked for "I agree").
- **A VM whose disk is layered on a base image** (an external snapshot, a VM made from a cloud image) **was marked ✅
  even when the base image wasn't in the backup** — a restore wouldn't start it. It's ⚠️ now, naming the image.

### 2026.12.10.157

**Fixes from a hard review (real restic, Borg, rclone and rsync runs).** This version asks once on start to rewrite
your job files — say yes: most fixes are in the scripts themselves.

Backups and restores:
- **Alerts from scheduled jobs could be lost** (ntfy, Gotify, email, check-ins — Discord wasn't affected). They were
  sent in the background, and systemd stops everything left in a timer's job the moment the script ends. Now they're
  sent before the job ends — and an alert no longer keeps the job's lock, which made a quick re-run skip itself.
- **A source folder that's a link (`Documents -> /data/docs`) gave an empty backup marked ✅** — only the link was
  saved. Now a backup stops with a clear error naming the folder it points to, and saving a job (new or edited)
  switches a link to that folder — excludes written under the link follow it. The one-time rewrite this version
  asks for does the same for existing jobs (and says which). (Following the link silently at run
  time was tried and dropped: excludes and archive paths would quietly change.)
- **A lock left by a killed restic run stopped old snapshots from being removed, for good** — while every run said ✅.
  When a lock is what's in the way, stale locks are removed and the clean-up runs once more (a running backup keeps
  its lock); a clean-up that still fails shows as ⚠️ in the summary and the alert, with its own reason.
- **Tar: a half-written archive from an interrupted run counted as a kept archive** — so a good one was deleted
  instead. Never again; leftovers are cleared at the next run.
- **The restore kit could restore another computer's newest snapshot** (a repository shared by several computers):
  it takes this computer's now.
- A read-only backup drive was reported as "locked by another run" — it says "not allowed to write there" now.
- Restore with restic before 0.17 (Ubuntu 24.04's) replaces files that exist where it restores, with no choice — the
  form said "safe": it now says so plainly.

Syncs:
- **A mirror's deletion limit only slowed a wipe down.** After an accidental `rm -rf` in the source, each run
  deleted up to the limit — a few runs later the whole copy was gone, and the last run was green. Now the deletions
  are counted first: over the limit, **nothing is deleted** and the sync is held until you approve it (Enter on the
  job → 🗑 Approve, typed "I agree") — for each destination on its own, and an approved run deletes no more than the
  number you approved. rclone and rsync mirrors alike.
- **A two-way sync stopped by "too many deletes"** (a big rename looks like that) stayed stuck for good. Now it's held:
  approve it once (what's deleted on the other side is kept aside where rclone can) or bring the files back.
- **A drive that drops out during a two-way run** is no longer taken for "everything deleted": its `.sync` marker is
  checked first (and again before 🗑 applies anything).
- **The real-time watcher set itself off**: changes in folders the job skips, a cloud drive mounted inside the folder
  (every change in the cloud), rclone's own half-written files. It ignores all of those now.
- **rsync: a transfer that was cut off replaced the good copy with half a file.** It keeps the partial file aside now.
- A port another program uses no longer makes a sync fail every run.

Storage:
- **"Rewrite your job files" skipped snapshot schedules** — the root scripts that delete old snapshots never got a
  fix, yet the settings were marked current. They're rewritten now (and without sudo they count as not done).
- **ZFS replication after a rollback here stopped for good, and its advice was to remove the copy there** — throwing
  away the replica and its history. It now finds the newest snapshot both sides have, and when the copy there has
  newer ones (made before your rollback) it tells you the exact command that rolls the copy back to it — nothing is
  deleted there behind your back.
- **OS error alerts' "Check Now (preview)" used up what the timer would report** — what you saw in the preview was
  never sent. A preview works on a copy now.

### 2026.12.10.156

**"Same Folders on All My Computers" is gone** (the owner's call). A two-way rclone sync on a schedule can't be what
a provider's own sync app is — those follow every change as it happens on a server built for it, and handle
conflicts, empty folders and mass deletions themselves. This week kept running into exactly those gaps, so the guide,
its page, its menu entry and its Home / sync-page buttons are removed.

- **Two-way sync jobs stay**, with this week's fixes: a folder that's empty on a side no longer fails, "everything
  deleted on one side" is held for you to decide, and places without file times can be checked by content.
- **Jobs made by the guide keep running** as ordinary two-way sync jobs — nothing was stopped or changed. Pause or
  remove them on ☁️ Sync & Cloud › Rclone: Real-Time Sync & Jobs if you don't want them (removing a job never
  deletes files).

### 2026.12.10.155

**Deleting everything in a synced folder is held for you to decide** (owner's report: deletes didn't reach the
other computer). Deleting files one by one goes across as always. But when *every* file on one side is gone,
rclone's two-way sync refuses to copy that — it can't tell a deliberate clear-out from a mistake or a wiped folder
— so the sync stopped with "Empty current Path1 listing", over and over. (.154 would even have brought the files
back on its own: safe, but not what you meant.)

- Now that's **held**: nothing is changed on either side, the log and the alert say what happened, and the job
  shows "⏸ everything deleted — Enter to decide" (Same Folders page) / two new row choices (sync jobs page):
  - **🗑 Delete them on the other side too** — the other side's files are **moved** into a hidden
    `.backupmanager-kept/deleted-<date>` folder there (never synced, nothing destroyed — delete it once you're sure).
  - **↩ Bring the files back** from the other side.
- Safety around 🗑: it only moves files if the emptied side is *still* empty right then (a file put back since →
  nothing is moved); a hold is about the last run only (cleared at every run, and when the job's places change);
  the move leaves alone what the sync itself leaves alone (its own logs, the skip list, drives mounted inside);
  a held job alerts once, not on every check.
- When both sides end up empty, the sync's record is started over empty — the next file on either side is simply
  copied across.
- A failed run that makes rclone rebuild its record brings back files deleted since the last good run (rclone's
  design: it never deletes when it isn't sure) — the log now says so.
- **Same folders on all my computers** skips `__pycache__`, `node_modules` and `.venv` by default (caches and
  program environments: thousands of files, rebuilt by themselves). A Downloads folder holding one kept failing on
  the server, and each failure made the sync rebuild its record — bringing deleted files back. Existing jobs: add
  them to the skip list (Edit the job), or set the folders up again.

Existing sync jobs: this version asks once on start to rewrite your job files (again, if you had .154) — say yes.

### 2026.12.10.154

**Two-way syncs with an empty folder no longer fail** (owner's report: "Empty current Path1 listing … Bisync
aborted"). rclone's two-way sync refuses to run when a side has no files at all — it can't tell "never had any"
from "everything was just deleted". So a folder that's empty on both sides (an empty Music or Videos) failed every
run, and a computer that joined "same folders on all my computers" with an empty Documents never received the files
the other computer put there.

- **Both sides empty**: "Nothing to sync yet" — a normal, successful run. It starts by itself once either side has
  a file.
- **One side empty, the other has files**: they're copied over with a fresh baseline — it never deletes anything;
  where both have a file, the newer one stays and the other is kept aside. (If you emptied one side on purpose,
  the files come back from the other — delete them again once it's in step; losing nothing is the safer mistake.)
- **A side that can't be read** (drive or server not there): nothing is changed and the error stays.

**Places that can't tell when a file changed (Seafile, for one) — check by content.** rclone warned "Modtime compare
was requested but at least one remote does not support it": such a place keeps no modification times, so a
two-way sync notices edits by size alone (an edit that keeps a file's exact size is missed) and "the newer one wins"
can't apply (when both computers change a file, both copies are kept).

- **📁 Same folders on all my computers** asks, for such a place: check **Documents & Desktop by content**
  (recommended — small folders, edited in place), **every folder** (catches everything, but downloads Pictures,
  Videos… at each check), or **size only**.
- **Its page**: Enter on a folder → 🔍 check it by content / stop (🔍 in the list marks the ones that do). Every
  sync job's own form already had "compare files by checksum".
- Checking by content keeps file times in the comparison too, so where a place does keep them "the newer one wins"
  still works (a review caught that checksums alone switch that off — then an older copy from a computer that
  joins could replace a newer one).
- Switching it on or off can make rclone see every file as changed and stop ("all files were changed"): the script
  then rebuilds the baseline once — only when the comparison itself changed (nothing is deleted).

Existing sync jobs need their script written again: on its first start this version asks once to **rewrite your
job files** (the settings format went up — why: without it, every existing two-way sync keeps the old script).

### 2026.12.10.153

**📁 Same Folders on All My Computers has its own page** — it was a button deep on the sync jobs page.

- At the top of **☁️ Sync & Cloud**, and a button on **Home**: your Documents, Pictures, Desktop… kept the same on
  every computer you use, through one place they all reach (a cloud account or your own server).
- The page lists the folders set up that way, where they meet, whether each is running and how its last run went.
  Enter on one: sync it now, pause / resume it, or open it on the sync jobs page. The set-up guide (add folders,
  join another computer) starts from here.
- The app's own text (and the README) no longer compares itself to other products by name; it says what it does.

### 2026.12.10.152

**🚀 First backup: 📂 Browse follows what you picked** (owner's report).

- Step 2's Browse opened this computer's folders even with a cloud account (Seafile) picked above it. It now opens
  **the place picked**: the cloud account's folders, the drive, or this computer — and the backup gets its own
  `<computer>-restic` folder inside the one you choose.
- Step 1 had the same trap: a folder you browsed to was ignored unless the menu above said "A folder I'll type". A
  folder filled in is now what's backed up (and step 2's, where it goes).
- **Fixed: a cloud backup made by this guide got a broken address** — `rclone:seafile::backups/…` (two colons:
  rclone lists remotes as `seafile:` and the guide added another). It's `rclone:seafile:backups/…` now.
- **Every form checked for the same mistake.** The ones that pick a place and browse already followed it; three
  boxes that take a folder on a remote had no Browse at all and now browse the remote picked beside them: the config
  backup's "folder on the remote", the folders-everywhere hub's "folder there", and a snapshot send's destination
  file (you browse to its folder; the file name is kept).
- **The same double-colon mix-up, in two more places**: the 🐞 debug report didn't hide rclone remote names (they
  often contain a person's name) — it does now; and the practice lab never ticked its "make a remote" steps.

### 2026.12.10.151

**Browse what you back up, and where it goes.**

- **📂 Browse & Add Folders** (restic, Borg, Kopia and tar jobs, config backup, folders to share): a browser that
  shows the files too, with their sizes, so you see what's in a folder before you pick it — and **ticks several
  folders at once** (Space), even in different places. Files are shown but not ticked: a backup takes whole folders
  (each gets its .sync safety marker) — leave things out with the job's skip / exclude list.
- **Destinations show what's already there**: choosing a folder or a cloud remote for a backup, a sync's two sides,
  the config backup's place and "find existing backups" now list the files in each folder (dimmed, with sizes) next
  to the folders you can pick.
- **📂 Browse on the plain folder boxes**: restore targets, mount points (fstab, network shares), the Btrfs snapshot
  folder, the changed-files copies folder, the guided first backup, Syncthing's folder. The Clonezilla location,
  which takes a folder here or remote:path, asks where first — this computer or one of your rclone remotes.

### 2026.12.10.150

**The rest of the menu is grouped the way Storage is** — headings inside each category, related pages together;
nothing moved to another category.

- **🛟 Backups**: 📋 Overview (All my backups, 🩺 Setup Doctor, Schedule, All my computers) · ♻ Restore (find a
  file, changed files, deleted jobs, config backup) · 🛡 Am I safe? (scorecard, security check, ransomware, rehearsal).
  The Setup Doctor is listed here as well as under System — "is everything still wired up?" is about your backups.
- **🧰 Backup Tools**: 🛠 Backup engines · 🌍 Where backups go · 🧹 Tune.
- **☁️ Sync & Cloud**: ☁ Rclone (remotes, sync jobs, mounts, and its global settings — moved up next to them) ·
  🔄 Other ways to sync (rsync, Syncthing).
- **⚙️ System**: 🔔 Alerts & monitoring · 🩺 Health & logs · ⬆ Updates.
- 🔐 Remote & Security and 🐳 Containers & VMs have three or four pages each — left as they are.

### 2026.12.10.149

**A new ZFS pool or Btrfs filesystem is one form**: pick the layout (single disk, mirror, RAID-Z1 / Z2 / Z3, stripe;
Btrfs single / RAID1 / RAID1C3 / RAID10) and tick its disks on the same screen. The number ticked must fit the layout
— RAID-Z1 needs 3 disks, Z2 4, Z3 5, a mirror 2, a single disk exactly 1 — and it says so before anything is erased.
Only free disks are listed (nothing mounted or holding the system); a protected one only when you started from it,
with the override. It replaces the two-step "pick a disk, then more devices?" (which is where the "Tick at least
one" dead end was). Opens the same from the ZFS / Btrfs pages, the Disks page button, and Enter on a disk (that disk
comes ticked). The final "I agree" names exactly which disks are erased (their stable names and sizes); a
protected disk is listed with 🛡 and needs the override when ticked.

### 2026.12.10.148

- **A one-disk ZFS pool (or Btrfs filesystem) can be made again when other disks are free.** The "More devices for
  this pool?" step says "leave all unticked to use just this one", but pressing Next with nothing ticked only said
  "Tick at least one." Now nothing ticked means just the disk you started with.

### 2026.12.10.147

**ZFS: destroy a pool, and stable disk names everywhere.**

- **💥 Destroy this pool** (Enter on a pool): erases everything on it. It says what goes (datasets, snapshots, the
  jobs using it, protected folders) and you type `DESTROY <pool>`. A plain `zpool destroy` runs first — it refuses
  while a program still uses the pool; forcing is offered only after that, with a typed "I agree". fstab entries and
  snapshot schedules are cleaned up only once it's really gone. A pool whose disks are missing can't be destroyed
  (the command would hang): you're shown how to remove it and wipe the disks instead. 🧹 Remove now says it keeps
  the data.
- **Disks without a serial number (most virtual disks) no longer end up in a pool as /dev/vdb.** They had no
  /dev/disk/by-id name, so the kernel name was used — and that can point at another disk after a reboot or when a
  disk is added. They now get /dev/disk/by-path (their port / slot) or, for partitions, /dev/disk/by-partuuid. The
  pool form lists the exact names it will use and says when a disk has no serial (for a VM: give it one).
- **🏷 Use stable disk names** (Enter on a pool): a pool made with /dev/sdb-style names is re-imported from
  /dev/disk/by-id (by-path for disks without a serial). The data isn't touched. Why it matters even though ZFS finds
  its disks by their own labels: 🩺 Status and 🔁 Replace show those names, so the wrong disk could be pulled.
- **fstab and drives without a serial number**: "stable name" now uses the filesystem's UUID for them (a port name
  would mount whatever disk is plugged into that port next). USB / removable drives never get a port name.
- 🏷 Stable names re-imports encrypted pools with their passphrase asked in the terminal and mounts fstab-mounted
  datasets again; it only says "done" when the pool really uses the new names.
- The pool form says plainly that one disk is fine (no redundancy), and how many disks a mirror / RAID-Z1 / Z2 / Z3
  needs.

### 2026.12.10.146

**Removing a healthy ZFS pool no longer forces it.** It used `zpool export -f` for every pool, which unmounts the
datasets even while a program is still writing to them, and the terminal showed a long command talking about a
"missing disk" that had nothing to do with a healthy pool.

- A healthy pool now gets a plain `zpool export`: if something still uses the pool it refuses, you're told, and
  **⚠️ Force It** is offered with a typed "I agree" (whatever that program was writing is cut off; the pool is fine).
- Its fstab entries and snapshot schedules are only cleaned up once the pool is really gone (before, they were
  removed even when the export failed and the pool stayed).
- The wording says what happens: the pool is **detached, nothing is erased** — 📥 Import a Pool… brings it back.
- The same for a DEGRADED pool (a mirror with one disk gone still works and may be in use). A pool that can't be
  used at all (its disks missing) keeps the forced, time-limited export.

### 2026.12.10.145

**Storage: one home for each kind of storage.** ZFS was spread over four places — making a pool was only on Disks &
Partitions, snapshots on their own page, the scrub on Disk Health, replication under Backup Tools.

- **💾 Storage menu grouped**: 🗄 ZFS (pools & datasets, snapshots), 🌳 Btrfs, 💽 Disks (partitions, health),
  📂 Mounts & permissions, 🤝 Sharing.
- **🗄 New Pool… on the ZFS page** (and 🌳 New Btrfs Filesystem… on the Btrfs page) — the same guided steps as on
  Disks & Partitions, which keeps them too (that's where you start with a new drive). No pools yet → the page says so.
- **Enter on a pool / dataset / Btrfs filesystem or subvolume offers the next step from there**: schedule snapshots of
  it (the form starts on it), see its snapshots, replicate it to another machine, back up its files, its scrub
  schedule. A sick pool shows its repair (replace a disk) first. A ZFS volume that's a VM's disk points to Virtual
  Machines.
- **Disks & Partitions**: a disk that's already something (part of a pool, Btrfs, a ZFS volume, encrypted) offers its
  own page first; an empty disk offers what people usually make of it first (a pool, Btrfs, guided partitioning).
  Destructive tools stay last.

Why shortcuts rather than moving things: each feature still lives in one place (one version of the code to keep safe);
the other pages just jump there, already on the right pool or dataset. Disk Health stays its own page (SMART is for
every disk) and replication stays a backup tool (it sends to another machine) — both reachable from the pool now.

### 2026.12.10.144

Fixes from the 12th full review (five reviewers, one area each, real restic / Borg / rclone / tar runs).

- **Security — the monthly scrub could be made to run a fake program as root.** It looked up `zpool` / `btrfs` in *your*
  program path, so something running as you could put a fake one in `~/.local/bin` and root would run it. Now root only
  takes them from root-owned system folders.
- **A paused sync that you edited kept its old script**: ▶ Sync now still synced the old place (in its old mode).
  Pausing now still writes the script with the current settings; only what starts it is taken away.
- **"Keep all" (-1) stopped restic from ever pruning**: restic 0.16+ refuses -1 and wants "unlimited". The script now
  says it the way your restic understands (the retention preview too); Kopia gets a very large number.
- **A WireGuard change that failed could leave the tunnel down** (a server's devices, or SSH through it, cut off). It
  now puts the old settings back *and* starts the tunnel again, and says plainly if it couldn't. With "Everything"
  routing, a new server name that can't be looked up is refused instead of making a tunnel that swallows itself.
  Re-issuing a device keeps how it routed.
- **Two-way first runs on a remote whose parent folder isn't writable (or a whole bucket)** failed every time: the
  folder for kept copies couldn't be made. It now goes ahead without it and says so in the log.
- **tar**: one unreadable file failed the whole archive and blamed the destination. Now the archive is made and the
  file is named as unreadable, like restic and Borg do.
- **A symlinked backup folder with a network drive inside**: the log said the drive was left out but it was backed
  up. The drive is now named the way the backup walks it, so it really is left out.
- **Doctor**: no longer says "the next run should pass" when a newer run stopped early (a missing source drive).
- **Uptime monitor**: a certificate warning that reached nobody is sent again next time.
- **VMs**: starting, resuming or stopping a VM while a backup is working on it asks first in every backup mode
  (it only noticed the snapshot mode before).
- **Snapshot rotation**: a change that keeps fewer asks for a typed "I agree" (it deletes snapshots for good).
- **ZFS**: deleting a volume that's a VM's disk lists that VM; raising quota and reservation together works; the
  replace dialog reads mirrors with a disk being replaced correctly.
- Smaller: Backrest alerts hide passwords inside addresses; WireGuard only ever deletes old key files inside
  /etc/wireguard; skip lines may contain "#" in a name (a note needs a space after it); more "skip everything"
  patterns are refused; SSH user / address can't start with "-".

Not changed, on purpose: Kopia's first-run ignore cleanup (Kopia is still untested here — next time it's installed).

### 2026.12.10.143

- From review of .142: a certificate check that hangs no longer holds the uptime monitor's run open until systemd
  stops it. It's noted as stuck, and the run ends on time. A certificate that couldn't be read no longer shows an
  old day count. Removing a replication from its row on the own-servers page updates the table straight away.

### 2026.12.10.142

- **Fixed (found in review of .141): a mistyped https address in the uptime monitor could stop every check.**
  The new certificate check crashed on an address like `https://[fe80::1` before the round was saved, so no monitor
  was checked or alerted, every minute. If you're on .141 and use the uptime monitor, update. Certificate checks
  also run only in calm rounds now: no alerts waiting to go out, the site up, and a hard time limit each. "Is
  down" / "is back" alerts always come first, and a certificate alert can't swallow a pending "is back". An
  expired certificate shows "EXPIRED" (not "-3 days left"), and the figure is cleared when it's no longer
  checked.
- **The last tables get their own row menus** (Enter on a row):
  - **Own servers & providers:** a replication's actions (run now, show the script, what the other machine
    needs, remove), a Proxmox Backup job's (run now, script, remove), and a rest-server's (check it answers,
    details).
  - **Syncthing:** a folder can be ⏸ paused or ▶ resumed on this computer, or shared with another device; a device
    opens Syncthing's own page.
  - **The health monitor:** check now, open an SSH session, or stop watching that host.

### 2026.12.10.141

- **Virtual machines: turn them on and off from their row** (Enter on a VM): ▶ Start, ⏻ Shut down (asks the system
  inside to stop cleanly), ⛔ Force off, and 🔁 start with the computer on / off. *Why force-off asks you to type "I
  agree":* it's like pulling the plug, so whatever the system inside hasn't saved is lost. Shut down is offered
  first. It runs `virsh` as you, and with sudo when libvirt asks for it. Each action is written to the activity
  log.
- From review: if a backup is using the VM right now (it has moved the VM's disks onto a temporary layer it merges
  back afterwards), stopping or starting it asks first, with a typed "I agree". Stopping it then can leave the
  layer behind, and its next backups fail. A paused VM gets ▶ Resume instead of Start. When libvirt needs sudo, the
  app asks for your password properly.
- **The uptime monitor watches HTTPS certificates.** Every web check of an https address also looks at the site's
  certificate, once a day. When it's about to expire you get an alert at 14, 7, 3 and 1 day(s) left (once per
  step), and "has expired" after. The monitor's table shows the days left once it's within 30. A renewed
  certificate starts over. *Why:* an expired certificate stops a site working for everyone, and automatic renewal
  quietly breaking is a common way to find out too late.

### 2026.12.10.140

- **WireGuard: a device's own menu (Enter on a device).** While the device's config file still exists,
  **📱 Show its config / QR code again**. **🔁 Re-issue it** gives it new keys and a fresh config (its address stays),
  and its old config stops working. That's the step for a lost phone, or for a device whose config file you deleted
  as advised. *Why not just "show the QR again" always:* the device's private key is deliberately not kept once you
  delete its file, so a new QR means new keys.
- **⚙ Connection settings for a tunnel:** its MTU, and for a tunnel to a server, that server's address (when it
  moved) and the keep-alive. Before, changing those meant making the tunnel again. If applying fails, the tunnel
  and its record stay as they were.
- From review:
  - A device set up on another computer by 📦 Deploy isn't re-keyed here, since that computer would be cut off. Use
    Deploy again, which re-keys it and sends the new config there.
  - Re-issuing drops an old preshared key the new config doesn't have, and is only offered on tunnels this
    computer serves.
  - The new device config is swapped in only once the tunnel took the new key. A failed apply puts the tunnel back
    as it was, on disk too.
  - Changing the server address with "Everything" routing keeps the new server outside the tunnel, as 🧭 Routing
    does; otherwise the tunnel would swallow its own packets.
  - When your SSH session runs through the tunnel, you have to tick "I understand" first.

### 2026.12.10.139

- **SSH: ✏️ Edit the connection** (Enter on a host). Change its address, user, port or key file without forgetting
  the host and adding it again. The new settings are tried with your key first. If the login doesn't work, you're
  asked before anything is saved. Jobs and remotes that keep their own copy of the old address (rsync and sync
  jobs, SFTP or REST backup repositories, replications, the health monitor, rclone SFTP remotes) are listed
  afterwards, so you can update each. *Why they aren't changed for you:* changing a job's destination behind your
  back could make it write to the wrong place. Listing them keeps you in charge.
- From review: editing keeps everything else stored with the host (its hardening record, its name on the recovery
  sheet). The health monitor's own watch list follows the edit. The list of jobs to update also appears when
  only the user or port changed. A host that only exists as an rclone SFTP remote says to edit that remote
  instead. A new address's host key is trusted on first contact, as when adding a host, so the test doesn't
  always fail.

### 2026.12.10.138

- **Yearly retention for restic, Borg and Kopia jobs.** Next to daily, weekly and monthly, a job can now keep one
  backup per year ("Keep Yearly", in the job's editor), for example the last 5 years for photos or documents. It
  appears in the tables ("7d / 4w / 6m / 5y"), the retention preview and each destination's own settings. *Existing
  jobs:* 0, so nothing changes until you set it. Both restic and Borg were checked to accept 0 as "none".
- From review: in the restic job editor, a typo in any "Keep" box now stops the save with a message. Before, a bad
  value quietly reset all four to their defaults, and the next run could delete backups the old values kept.

### 2026.12.10.137

- **Borg: 📤 Export the repository key** (Enter on a Borg job › ⚙ Settings › 🔑 Password & keys). Borg keeps its
  encryption key inside the repository. If that part of the repository is ever damaged, the backups can't be
  opened, even with the right password. The export saves a paper copy (`borg key export --paper`) as a file only you
  can read. Print it or put it in your password manager, somewhere other than this computer and the backup drive.
  The key is protected by your password, so it's useless to anyone without it.
- The Setup Doctor reminds you (ℹ️) for each Borg job that has backed up but whose key was never exported.
- From review: each destination of a job has its own key, so its own file, and the reminder stays until each is
  exported (a destination that moved counts as not exported). Changing the password brings the reminder back,
  because the old export needs the old password. The file is always private, even if one with that name existed.
  An unencrypted repository says it has no key, instead of failing.

### 2026.12.10.136

- **Tiered snapshot rotation for ZFS and Btrfs schedules.** A schedule can now keep the newest snapshot of each of
  the last H hours, D days, W weeks and M months, the way restic and Borg keep backups. For example 24,7,4,6 reaches
  back about half a year with roughly 40 snapshots. Before, "keep the newest 24" on an hourly schedule reached back
  only one day: a mistake noticed three days later had no snapshot left to undo it from. *Why it's the default for
  new schedules only:* existing schedules keep "newest N" until you choose tiered (✏️ Edit). Switching deletes the
  snapshots that don't fit the new rule at the next run, so it's your call. The newest snapshot always survives,
  and manual snapshots are never touched. The schedules table shows "tiered 24h/7d/4w/6m".
- From review: tier numbers are capped and written plainly. A huge number would have wrapped around inside the
  script and kept *nothing*, and "08" was read as octal. The "also delete older than N days" limit applies to
  tiered schedules too. Changing an existing schedule's rule asks first, and says that whatever doesn't fit is
  deleted at the next run.

### 2026.12.10.135

- **⏸ Pause / ▶ Resume for sync jobs** (Enter on a job). Pausing takes away only what starts it (its watcher or
  cron line). The job, its script and every setting stay, and ▶ Sync now still works by hand. The table shows
  "⏸ PAUSED · was …", and Resume brings back exactly what it had. For example, a sync to a computer that's away
  for a while can be paused instead of failing at every change. *Why a separate switch:* changing "When" to
  Manual meant remembering the old setting later. Before this, sync jobs had no pause at all, even though one was
  suggested here earlier. Backup jobs had one already, and their row menus now call it the same: "⏯ Pause /
  resume its schedule".
- **The Setup Doctor and a destination you've switched off since a failed run** (owner's report). A Backrest plan
  whose last run failed only at a destination you've since switched off is no longer a ❌ until the next run. It's
  an ℹ️ "failed only at dads-server — switched off since, so the next run should pass". When a run failed at a
  destination that's still on, the ❌ now names it.
- From review: pausing only takes the trigger away, so no other check can refuse it and leave the watcher
  running. A paused job is never offered for merging, where its destination could start running again. The sync
  check, the recovery scorecard, the status column and the config-restore report treat a paused job as paused,
  not broken. Saving an edited paused job no longer warns that its watcher "didn't start". The Doctor's reading of
  a run is exact (`/mnt/usb/r` isn't `/mnt/usb/r-old`, and paths may contain spaces). It only reads the last run:
  if that went through, or stopped before any destination, or every destination is off, there's no "should pass"
  note.

### 2026.12.10.134

- **ZFS: a dataset's own menu (Enter on a dataset).**
  - **📏 Space limits:** a *quota* (the most it may use, snapshots and datasets inside it included, so one folder
    can't fill the whole pool) and a *reservation* (space kept free for it, whatever else fills up).
  - **✏️ Rename** within its pool. It first lists the backup and sync jobs, snapshot schedules and replications
    that use it, because they'd look in the old folder until edited.
  - **🗑 Delete** says exactly what goes: its data, the datasets inside it, its snapshots, and the jobs that use
    it. You type its name to confirm, and a dataset holding a protected system folder needs an override too.
    There's no undo, and the screen says so.
  - A pool's own top dataset has no rename or delete: that's the pool itself (remove it from the pool's menu).
- From review: delete checks **every** dataset it would take with it, not only the one you picked. A dataset inside
  it mounted at `/` or `/home` (or through fstab, "legacy") needs the override, and the jobs using any of them are
  listed. What goes is counted in the background with a longer time limit, so the screen doesn't freeze. If it
  can't be counted, it says so. A delete that stops part-way says it may be partly done (snapshots and datasets
  inside go first). Volumes only get a reservation (a quota doesn't apply to them). The rename warning now says
  which jobs use the folder (they keep looking in the old one) and which use the name (snapshot schedules and
  replications fail until edited).

### 2026.12.10.133

- **ZFS: a pool's own menu (Enter on a pool).** Next to Status and Remove, it now has:
  - **🧽 Scrub now:** reads every block and repairs what's damaged from the redundant copy, in the background.
  - **🔁 Replace a disk:** the failing or missing disk is listed first. The new disk goes through the same checks
    as making a pool (a disk in use, or part of another pool, is refused; one holding the system needs an
    override), and you type its name to confirm. ZFS then copies the data onto it from the other disks. A
    missing disk is replaced by its ZFS number, which `zpool status` shows as "was /dev/…".
  - **🧹 Clear error counts:** for after the cause is fixed, such as a loose cable or a replaced disk.
  - **🗓 The monthly scrub schedule:** opens the Disk Health page.
- *Why these first:* they're what you need when a disk starts failing. Until now, replacing one meant using the
  terminal at exactly the moment the pool had the least redundancy.
- From review: the new disk can't be any disk that holds part of an imported pool, nor a partition on such a disk.
  Otherwise "both copies" could end up on one physical disk, and the pool would look healthy without being
  redundant. Only real data disks are offered as the one to replace (not cache / log devices, nor one being
  replaced right now), and a pool with a number for a name isn't mistaken for a disk. A disk that isn't mirrored
  is marked so: if it failed, the screen says its data can only come from a backup. A failed replace says the new
  disk may already have been erased.

### 2026.12.10.132

- **The old fix-ups that patched job scripts from older versions are gone.** That's seven of them (alert hooks,
  pre-backup steps, progress lines, message levels, stale-lock handling, unlock limits, Backrest message types),
  about 180 lines that ran at every start. Today's code writes everything they used to add.
- **Settings from an older version** (from before 2026.12.10.130, the "bridge-1" release kept in git) are asked
  once: "rewrite your job files with this version?" Your jobs, settings and backups stay exactly as they are; a
  file you edited by hand is kept as a copy next to it. Only when every file was written cleanly are the settings
  marked as up to date. If one failed, or root jobs needed a sudo password you didn't give, the Setup Doctor keeps a
  ⚠️ with the same button until it's done. The same question comes after restoring an old config backup.
- *Why rewriting instead of downloading the bridge version first, as first planned:* writing the files fresh with
  today's code covers everything the old patches did, and more, without a download or a second program to run.
- *What stays on purpose:* the conversions of old settings (alert channels, the old single sync service, old
  mount names, plugin and SSH-hardening settings). They change settings, not scripts. The old single sync service
  matters most: a rewrite alone would leave it running next to the new per-job syncs, and files would be synced
  twice.
- Rewriting all job files now reports every script it couldn't write (as a ⚠️ line) instead of only counting the
  ones it could.
- From review: settings that were unreadable and replaced, while old job scripts are still on disk, aren't marked
  up to date. A pre-backup-steps file that couldn't be written counts as a failure. The question says that
  running real-time syncs restart. Demo mode doesn't show the reminder.

### 2026.12.10.131

- **Config backups when your home folder is already backed up.** They stay, and the config backup page now says
  why: they're tiny, and they hold the passwords that open your other backups. After a disk failure they're what you
  restore first.
- **The security check warns about a config backup that would lock you out.** That's when its copies all stay on
  this computer's own disk and leave it only inside a backup repository (say your home backup to B2) whose
  password is kept in those very archives. You'd need the password to get the password. The fix: also send it to a
  USB drive or a cloud remote (encrypted), or keep the repository passwords in a password manager or on the
  printable password page. A config backup that only stays on this computer's own disk, covered by no backup, is
  flagged too: it would be lost together with the disk it's meant to rebuild.
- From review: the lock-in warning appears only when the archive really holds that repository's password (the
  categories you chose). A sync or tar job that copies the archives off the disk counts as a copy elsewhere, and a
  repository on this same disk doesn't count as leaving it. Enter on the row opens the config backup page.

### 2026.12.10.130 — bridge-1

- **Settings now carry a format number, and this release is the "bridge".** Over time backupmanager has collected
  many small fix-ups that update settings and job scripts written by older versions (alert channels, the old
  single sync service, hooks added to old scripts…). Every start runs them all, even on setups that never needed
  them. From now on, once they've all run cleanly, your settings are stamped "format 1". A new setup starts there.
- *Why:* a later release can then remove the old fix-up code, keeping the program smaller and easier to keep safe,
  without leaving anyone behind. A setup that hasn't been through this release is recognised, nothing is changed,
  and you're offered to run this version (the bridge, kept in git as `bridge-1`) once before going on. This release
  removes nothing. The fix-ups that patch scripts now run one after another, so two never write the same script at
  the same time.
- From review, the stamp is strict, because a wrong one could later skip a fix-up your setup still needs. Every
  fix-up now records any script it couldn't read or write; then nothing is stamped, and the next start tries
  again. With Backrest plans, it also waits until root's copies of their scripts are put right (that needs sudo
  once). A settings file that was unreadable and replaced isn't treated as a new setup, because the old job
  scripts are still there. A malformed format number can't stop the app from starting.

### 2026.12.10.129

- **📁 Same folders on all my computers** (Sync page › ≡ Actions): your Documents, Pictures, Videos and Music,
  kept the same on every computer you use, through one place you choose (Seafile, Nextcloud, OneDrive, Google
  Drive, your own server…), like OneDrive. Run it on each computer: the first fills the place, the next ones join
  it, and their first run merges both sides without deleting anything.
  - It uses your desktop's own folder names (`Dokumente`, `Images`…). Desktop and Downloads are optional and kept
    **per computer** (`machines/<name>/…`), so one laptop's desktop doesn't land on another's.
  - Each folder becomes an ordinary two-way sync job that you can edit or remove like any other. Its "Skip these"
    list starts with what's best left out, each with its reason: drives mounted inside, caches, other jobs'
    folders, and the lock files of open documents (`~$*.docx`, `.~lock.*#`), which only make conflicts between
    computers.
  - **Asked once for all the folders:** 🔐 encrypt, 🏠 "I trust it" (plain files you can edit in its web page), or
    plain. A place another computer already uses with plain files is joined as it is: encrypting would need the
    same encrypted remote and passwords on every computer, and the guide says so.
  - **Old versions:** if the place keeps its own history (Seafile, Nextcloud, OneDrive, Dropbox, Google Drive…),
    the guide names it as your undo. Either way it ends by offering a backup of the folders. *Why:* a sync is not a
    backup, because a deletion or a scrambled file reaches every computer.
- **From review, for every two-way sync job:** a first run, or a rebuilt baseline, settles a file that differs
  on the two sides by keeping the newer copy. Until now the other copy was simply overwritten. It's now kept in a
  dated `.backupmanager-kept` folder beside that side (a remote) or with the job's own state (this computer).
  That's done with rclone's backup-folder options, so it needs rclone 1.66 or newer; older rclone works as
  before. Existing two-way jobs get this when their scripts are rewritten.
  Kept copies stay as private as the files were (even for jobs root runs). Absolute paths on a remote stay
  absolute. Every job skips `.backupmanager-kept` folders, so a job that syncs a parent folder doesn't copy them
  around.
- From review, for the guide: the shared folders get the same name on every computer (`Documents`, `Pictures`…),
  whatever each computer calls them locally, so a German and an English computer meet. You give this computer a
  name for its own Desktop / Downloads, and you're asked if that name is already used there (fresh installs are
  often all called `ubuntu`). If the place already holds encrypted folders from another computer, you're asked to
  set up the encrypted remote with the SAME passwords. A new key, or plain copies next to them, would split or
  undo them. A chosen folder inside another (Downloads in Documents) is skipped by the outer job.
- **Fixed (owner's report): the Setup Doctor said a Backrest plan's password file was missing while its backups
  worked.** Backrest plans keep their passwords in a folder only root may open. When sudo needed your password,
  the check couldn't look, and reported that as "missing". Now not knowing is said as such ("🔒 not checked: only
  root may look there"). A file that's really missing, in a folder you may look into, is still ❌. "What this job
  made" shows the same.

### 2026.12.10.128

- **When a job with several destinations fails, the log and the alert now say which one, and why, in plain
  words.** Before, the summary said "✗ b2:bucket (backup exit 1)", and the real cause was buried in the tool's
  output. Now it says, for example:
  - "✗ b2:bucket - login rejected - it may have expired: reconnect the remote (… invalid_grant …)"
  - "✗ /mnt/usb/backups - no space left there (…)"
  - other reasons: wrong password, locked by another run, can't reach it (network, server or drive), no repository
    there (wrong address or not the right drive), not allowed to read or write there, a folder or file isn't there.
  - When none of those fits, the tool's last error line is shown as it is.
  The tool's own line is always kept in brackets, so nothing is hidden. Each destination's reason comes only from
  its own part of the log, so a second destination's line never repeats the first one's problem.
- **Unreadable files are named.** "Backed up, but 3 file(s) couldn't be read - e.g. /home/alex/.ssh/agent.sock:
  permission denied". Before, restic and Backrest only said "some files couldn't be read".
- This covers restic, Borg, Kopia and tar jobs, Backrest plans, and sync jobs (each destination's line names it).
  Logins in repository addresses stay hidden, as before.
- From review: only lines that report a problem are used. Progress lines like "401 files 1.1 GiB", or a file
  called "forbidden.txt" in a copy list, can no longer decide the reason. After retries the last error counts.
  A bare "HTTP 401 / 403" is now recognised, with a pattern every `grep` understands (Alpine's included). A
  repository that was never set up says so.
- *Existing jobs* get the clearer messages when their scripts are next written (editing the job, or 🩺 Setup Doctor
  › 🔄 Rewrite All Job Files). Nothing else about them changes.

### 2026.12.10.127

- **The daily health check also warns before a sync destination fills up.** When a place your syncs copy to has
  less than 10% free, you get "💾 A place your syncs use is almost full" (one line per disk or remote). Drives that
  aren't plugged in are left alone. Syncs keep no size history, so the plain level is what counts.
- **Cloud backup destinations are watched too**, where the provider reports its free space (Google Drive,
  OneDrive, Dropbox, SFTP…): "fills up in about N days" now covers them, not only local disks.
- *Why there's no daily "spending guard" for Backblaze B2 / S3:* finding out how much is stored there means listing
  the bucket, and that listing is billed too, every day. The monthly report already shows each backup
  repository's size from its own statistics, at no cost.
- Turned on with "Overdue-backup alerts" (Notifications), like the space forecast it joins.
- From review: the provider is asked for free space only when a job's growth gives something to forecast, and only
  once per remote. restic's own addresses (`azure:`, `gs:`, `swift:`…) and Borg / SSH logins (`me@nas:repo`) are
  never sent to rclone, where a same-named remote would give the wrong numbers. Each part of the daily check runs on
  its own, so a surprise in one can't stop the digest or the monthly report.

### 2026.12.10.126

- **📏 Will it fit? After you add a sync or backup job, the app measures it in the background** (up to 30 seconds,
  from file sizes and modification dates; no file is read) and tells you once:
  - how much it copies;
  - how much changes a day (from the last 7 days);
  - how much is free where it goes (the disk, or the provider's figure when the provider gives one).
- If the first copy won't fit, or would leave less than 10% free, you get a clear warning with what to do (a
  bigger place, skip or exclude big folders, keep fewer old backups). Nothing is changed for you. The job's skip
  list and drives mounted inside are left out of the count.
- **Pay-per-use storage** (Backblaze B2, S3, Azure, Google Cloud Storage…) has no "free space", so the check says
  what's billed instead: the stored size, the fact that every request is billed (many small files cost more), and
  that B2 keeps old file versions unless a lifecycle rule removes them. For syncs and tar it adds that each run
  copies whole changed files, while restic stores only the changed pieces. *Why no prices:* they change, and a
  wrong figure in a backup tool is worse than none.
- tar jobs are reminded that every run writes the full size.
- From review: a destination in a folder only root may open no longer crashes the app (the check runs in the
  background, so any error there is caught). A backup of `/` isn't measured through `/proc`, where one file claims
  to be 128 TB; kernel and memory file systems inside are skipped. An unplugged USB drive says "isn't mounted, the
  space can't be checked" instead of reporting the system disk's space. Hard links count once. The 30-second limit
  is kept inside big folders too. `rclone:` destinations get their pay-per-use notes. For restic, Borg and Kopia, a
  "may not fit" warning says the real first backup is usually smaller.

### 2026.12.10.125

- **Backups that cover the same folders are explained, never changed.** When you add a backup job that covers
  folders another job already backs up, a note says what that means:
  - *same repository:* stored only once (restic, Borg and Kopia keep identical data once), so almost no extra
    space;
  - *somewhere else:* an extra copy in another place, which is the 3-2-1 rule;
  - *tar into the same place:* stored twice.
- *Why nothing is left out automatically, and nothing is merged:* leaving a folder out of one job because another
  job covers it makes the first depend on the second. Remove or pause that job, and the folder isn't backed up
  anywhere. Merging two jobs with different folders into one would change how their existing snapshots are grouped
  and cleaned up. Your existing backups and repositories stay exactly as they are. (Jobs with *identical* folders
  going to different places still get the merge offer they always had.)
- **The Setup Doctor flags the overlaps that cost something:** two Borg jobs writing into the same repository on
  the same schedule (Borg lets only one in at a time, so one fails every run), and tar jobs that store the same
  folder twice in one place. Jobs that run only by hand, or whose timer is paused, aren't flagged. *Why a warning
  and not a fix:* making Borg wait for its lock would mean rewriting your existing job scripts.
- Destinations you've switched off don't count as "the same repository".

### 2026.12.10.124

- **A new sync to a cloud remote asks about encryption *before* it's saved.** Before, it asked a moment after
  saving, so a real-time or scheduled job could already have uploaded plain files while the question said "nothing
  has been copied yet".
- **Two-way syncs are asked too** (they weren't). If the folder on the remote already has files, the app doesn't
  offer an encrypted folder: one would start empty and hide what's there. It tells you instead.
- **New answer: "🏠 I trust it"**, for your own server or one you want to use like OneDrive (for example Seafile or
  Nextcloud, editing files in its web page). It's remembered for that remote: no more questions, the security check
  stops flagging plain files there, and the remotes table shows 🏠 (encrypted remotes show 🔐). Self-hosted kinds
  (Seafile, WebDAV, SFTP, SMB, FTP) are asked "your own server?"; public clouds are told the provider can read the
  files.
- **The question says what encryption costs:** you can't open, edit or share the files in the provider's web
  page or app, and it can't search or preview them. Lose the encryption password and nobody can read them (it's on
  the printable password page). *Why the choice stays yours:* for a trusted server, plain files are what make the
  "edit anywhere" experience work. Encrypting them there would take that away without making them safer.
- From review: the question now comes before every other check when saving. That means a root job's "writes in
  folders others control" warning and the "saved as manual, install what's missing" note each appear once. A job
  with several cloud destinations is asked about each one. After switching to an encrypted folder, the job is
  checked again, since another job may already use that place. Cancelling (including Escape, or cancelling the
  encrypted-folder setup) says the job wasn't saved, instead of dropping it silently.
- Encrypting an existing job (from the security check) now says that the files already copied stay there,
  unencrypted, until you delete them.
- Fixed: the remote-type lookup had two versions, and the one in use ignored a path (`seafile:Library/x`). That
  meant creating a folder inside a Seafile library never used its library workaround.

### 2026.12.10.123

- **Sync jobs have a "Skip these" list** (in the job's editor): one line per name (`node_modules`), path from the
  top of the folder (`/Videos/raw`) or pattern (`*.iso`), with an optional `# note`. Whatever is skipped is left
  alone on **both** sides: never copied, and never deleted on the other side. This was tested with the real
  rclone and rsync, for mirrors and for copies.
- **New jobs suggest what to skip, each with its reason:** drives mounted inside the folder, folders another sync
  job already handles, caches and the trash. The list follows the folder you pick until you edit it. Nothing is
  skipped without being shown, and you can delete any line. A line that would skip everything (`*`, `/`) is
  refused.
- **Network and cloud drives mounted inside a synced folder are now always left out, at every run, and the log
  says so.** *Why this matters:* a mirror of your home folder would have deleted files on a cloud drive mounted
  inside it (they aren't in the source). A two-way sync would have copied the whole cloud drive, and if the drive
  dropped, its empty folder looked like everything had been deleted. Backups got this protection in .113.
- **Existing jobs:** nothing changes until you edit them. A job without a list keeps exactly the same two-way
  check value as before, so no baseline rebuild after the update. Two syncs of the same folder are only offered
  to be merged when they skip the same things.
- From review: a skip line can't start with `+ `, `- ` or `!`. rsync reads those as rules (`+ ` stops skipping, `!`
  forgets every exclude, including the protection for mounted drives), so in a mirror they could have deleted
  files. Drives mounted inside count toward a two-way job's check value, so the safe baseline rebuild can step in
  when one appears; without that, the job could get stuck failing. Removing a line from a mirror's list warns that
  the mirror will now delete those files' copies on Path 2. Lines you typed are kept when the suggestions follow
  a new folder.
- *Why being backed up doesn't mean skipped from a sync:* sync and backup do different jobs, and you usually want
  a folder like Documents both synced and backed up.

### 2026.12.10.122

- **Menus, step 3: long menus are grouped.** A backup job's own menu (restic, Borg, Kopia, tar: about 25
  entries) now keeps what you do most at the top: back up now, restore, look at snapshots, progress, what
  changed, edit, remove. The rest opens in three sub-menus: **⚙ Settings ›** (destinations, password & keys, timer,
  limits, rename), **🛠 Upkeep & repository ›** (restore drill, repository check, unlock, prune, repair) and
  **… More ›** (.sync markers, what the job made, copy to another computer). *Why restore stays at the top:*
  getting files back is why backups exist, so it should never be hidden in a sub-menu.
- **The restic page and WireGuard follow the menu rule now.** ≡ Actions is whole-page only (add, find, import,
  measure sizes, restore deleted…). A WireGuard tunnel's own menu has up / down, start at boot, status, config,
  add a device, deploy, routing, take over and remove. A device's menu has remove. Before, a device row's menu
  offered "Remove Tunnel".
- The monthly scrub timer (Disk Health › a pool's menu) is now written by one tested function. It finds `zpool`
  where your system keeps it (it assumed `/sbin`), and a Btrfs mount point with a `%` in its name no longer breaks
  the unit.
- "🔁 Backrest Plan: Switch to Real Paths…" is in a migrated Backrest job's own menu now. Before, from ≡ Actions it
  worked on whichever job row happened to be highlighted.
- A row's menu title names the item, not its status mark (All Backups showed "≡ ✅").
- Demo mode: the Disks page no longer fails. The pretend drive list gave sizes as "1.8T" where the page asks for
  bytes.
- Fixed: .120 kept "🛠 Take Over Management" in ≡ Actions as a whole-page action, but it works on the highlighted
  tunnel. It's in the tunnel's menu now.

### 2026.12.10.121

- **Menus, step 2: pages with two tables.** On ZFS (pools + datasets), Btrfs, ZFS / Btrfs snapshots (snapshots +
  schedules) and Clonezilla, each table's rows now have their own menu: only what works on *that* item. Then
  ≡ Actions on those pages, and on SSH Hosts & Keys, sync jobs, config backups and the recovery scorecard (whose
  rows already had their own menus), follows the rule from .120: whole-page actions only.
- **Fixed:** a ZFS **pool** row's menu offered "Edit Properties", which edited whichever **dataset** happened to be
  highlighted in the other table. The same went for a Btrfs filesystem row and the subvolume table. A pool's menu
  now has 🩺 Status and 🧹 Remove this pool, which it never offered before.
- A sync job's menu now reaches "🧷 Its .sync markers" (see, check, put back). Before, that was only in ≡ Actions.
- An SSH key's menu no longer lists "Add a host" and "Generate another key"; those are whole-page actions in
  ≡ Actions.
- From review: per-item actions whose names don't sound like it (🧹 Remove this pool, the SQL tuning preset, send /
  clone a snapshot, open an SSH session…) are out of ≡ Actions on those pages too. A row with nothing of its own
  (a Btrfs filesystem, a Clonezilla image) still offers "📋 Copy this row" on Enter.
- Still to do: the restic page and WireGuard (their main tables still use the mixed list), then grouping long row
  menus.

### 2026.12.10.120

- **Menus, step 1: ≡ Actions is for the whole page, Enter on a row is for that item.** On pages with one table,
  ≡ Actions now lists only what works on the whole page (add, find, import, restore deleted…). What you do with
  one job, disk, rule or share is in that row's own menu: select it and press Enter. A tip in the status bar says
  so when Actions leaves something out.
- Whole-page actions that only *sound* like row actions (♻ Restore Deleted, 🕘 Backups / Restore, Connect to Another
  Host, Samba Password, How to Connect, Unlock Encrypted…) stay in ≡ Actions and no longer clutter every row's menu.
- *Why one-table pages first:* pages with two tables (ZFS pools + datasets, SSH hosts + keys, WireGuard tunnels +
  devices, snapshots + schedules…) still mix both tables' actions in a row's menu. On some of them, a pool row's
  "Edit" even acts on the highlighted dataset. Those pages get their own row menus next, and only then follow the
  same rule. Taking the actions out of their ≡ Actions before that would leave only the broken way in.
- A host's own menu (SSH sessions) now has "🧹 Remove backupmanager from this host…". "📦 Deploy to Hosts" and the
  firewall's "Delete a Rule" buttons stay in ≡ Actions: they ask what to work on themselves, even before the table
  has been filled.
- The practice lab's pre-backup-step exercise now points to where that setting really is (the job's ✏️ Edit form).

### 2026.12.10.119

- **Sharing folders from this computer (Samba shares, NFS exports) is now an optional module**
  (`modules/sharing.py`), downloaded and fingerprint-checked only when the 📡 SMB & NFS shares plugin is on. The
  main file is about 800 lines smaller. If you use those pages, press "📦 Install the Sharing module" once. Shares
  you've already set up keep working; they're your own Samba / NFS settings.
- *What stays built in, and why:* **mounting** another computer's share (the fstab page's SMB / NFS wizards) stays,
  because a NAS is a common backup destination. **Syncthing** stays too: it's a way of syncing, which is core. It's
  small, and the practice lab uses it. The original plan listed Syncthing with sharing; this is the middle ground.
- **The end of moving pages out, and what stayed on purpose.** After the firewall and sharing, two more were planned,
  and both stay built in:
  - *Virtual machines:* that page is about backing VMs up and restoring them. The recovery scorecard uses it to
    warn you when a VM isn't backed up. As a download, that warning would disappear for anyone without it.
  - *Disk tools* (guided partitioning, bootable USB, secure wipe): you make a rescue USB *during* a recovery,
    possibly from an offline copy of the app that can't download anything. The wipe is still behind the safety
    checks and a typed "I agree".
- Fixes for .118's firewall module (found in review): after you install a module from its page, the page shows its
  buttons straight away, instead of the install note until you left and came back. Toolbar rows that the
  ≡ Actions menu had emptied no longer come back as blank space.

### 2026.12.10.118

- **The firewall page is now an optional module** (the first step in moving the extras out of the main file).
  Its code lives in `modules/firewall.py`, downloaded only when you turn the 🔥 Firewall plugin on, and checked
  against this version's fingerprint before it runs. The main file is about 1,000 lines smaller.
- **If you use the firewall page:** after this update it shows a "📦 Install the Firewall module" button. One
  press downloads it, and the page works as before. Your firewall rules themselves never depended on
  backupmanager. A change already counting down to its automatic undo still undoes itself, because that undo
  runs on its own.
- *Why this and not deleting it:* the firewall helper protects you while you open ports for sharing or SSH, so it
  stays available. But most people never need it, and it shouldn't be in the code everyone runs. Sharing pages
  still open their own ports without the module: those few helpers stay in the main file.

### 2026.12.10.117

- **What the app is for, written down.** The README now says what's at its heart: backups, getting files back,
  syncing, snapshots and alerts, plus what keeps them trustworthy. Everything else is an optional extra.
- **A rule for new features:** a new feature has to make backing up or restoring safer or easier, or replace
  something that's already there. *Why:* every review so far found its risks in parts far from backups (firewall,
  disk tools, VMs). Each part has to be kept safe for as long as it exists, so a smaller core is safer for your
  data. Next, those non-core pages become optional modules, off unless you turn them on. Nothing is deleted.

### 2026.12.10.116
Data safety, part 4: alerts keep arriving without backupmanager.
- **Every alert channel now works without the app:** Discord, ntfy, Gotify, email, the JSON webhook and Apprise,
  from your own jobs and from jobs root runs. Before, only Discord and some check-ins did; the others, and every
  alert from root's jobs, quietly stopped if backupmanager's helper copy was removed.
- **How:** a small helper, `~/.config/backupmanager/bin/bm-alert.py`, is written by backupmanager from **its own
  alert code**, the same lines the app runs, so the two can never drift apart. It needs only the computer's
  `python3`, reads your settings and passwords from your private files when it runs, and is readable by you only.
  - Your jobs' scripts send through it, then let backupmanager (if it's there) add its extras: metrics, the
    unusual-size check, the AI explanation.
  - The 📮 outbox service (alerts from root's jobs) runs it instead of backupmanager.
  - Proxmox Backup Server and OS-error alerts use it too.
- **Safety nets around the helper:**
  - If it ever fails to run, backupmanager's copy (when it's there) sends the alert in full instead, so a broken
    helper can't cost you an alert.
  - It runs on older system Pythons too (3.9, as on RHEL 9).
  - Text cut in the middle of a character (a long message shortened, an odd file name) no longer stops ntfy or
    email.
  - An older copy of backupmanager, opened later, never puts its older helper back.
- **Existing setups:** run 🩺 Setup Doctor › 🔄 Rewrite All Job Files once, so your jobs' scripts and the outbox
  service switch over. Until then they keep sending through backupmanager's copy, as before.
- **The GitHub page** says what still needs backupmanager: config-backup and restore-drill timers, the uptime
  monitor, overdue alerts, the status page, and the alert extras.
- **Why these directions:**
  - *Python, not bash.* Email needs a verified TLS connection and a login; done in bash, that means either a
    password on a command line or a lot of fragile code. The computer's own `python3` does it safely; every
    supported distro has one (3.9 or newer).
  - *Written from the app's own code, not a second copy.* Two copies of alert logic would drift apart, and a
    missed alert is exactly the failure this is meant to prevent.

### 2026.12.10.115
Data safety, part 3: firewall changes over SSH can undo themselves.
- **🛟 Automatic undo:** when you change the firewall while connected over SSH (ufw or iptables), the rules from
  just before are saved into a root-only "put it back" script and a 3-minute timer starts *before* the change is
  made. Afterwards you're asked "Can you still reach this computer?":
  - ✅ **Keep** — the timer is stopped;
  - ↩️ **Undo now** — the rules from before come back at once;
  - no answer (your session was cut off) — after 3 minutes the rules from before come back by themselves, and a
    note reaches you through the 📮 outbox.
  A change made on the computer itself (not over SSH) works as before.
- **Details of the automatic undo:**
  - The question comes up on top of the result window (closing the result can't dismiss it by accident), and
    says that no answer means "undone in 3 minutes".
  - **Keep** only reports "kept" if the undo hadn't already happened, and says so if it couldn't be stopped.
  - Undoing a `ufw disable` or reset turns ufw back on.
  - The note says why the change was undone (no answer, Undo now, or the change failed part-way), and reaches you
    even if no other job of yours runs as root.
  - If the rules from before couldn't be saved in a form that can be put back, no undo is set up, rather than
    one that would claim a success it can't deliver.
- **The GitHub page** now says exactly what keeps working without backupmanager, including which alerts and
  timers don't (yet). See "What keeps working without it".
- **The changelog moved to `CHANGELOG.md`.** The README keeps the newest 5 releases, so copies already installed
  still see what's new when they offer an update; newer copies read the full changelog.
- **Removed a stray file** from the repository (`backupmanager.py.bak-2026.12.07.55`, an old self-update rollback
  copy committed by mistake), and copies like it can't be committed again.
- **Setup Doctor:** locked encrypted ZFS data is ❌ when a Backrest plan, sync destination or mount uses it too
  (not only backup jobs).
- **Fixes to .114:**
  - 🔓 Unlock Encrypted… crashed for datasets below the pool (`tank/secret`); it opens now.
  - Unlocking asks each passphrase in turn: a wrong one no longer skips the others, and everything unlocked is
    always mounted.
  - Setup Doctor marks locked data ❌ only when a job uses it; otherwise ℹ️ (a received backup copy is often kept
    locked on purpose). Its row offers the unlock instead of crashing.
  - Locked data is found with one `zfs` call instead of one per dataset.
  - Borg skip patterns written with a style prefix (`re:`, `sh:`, `pp:`…) are kept exactly as written again.
- **Why these directions:**
  - *Armed before the change, not after.* If the change itself cuts the session, there'd be no "after" to set up
    the undo from.
  - *The saved rules live inside the root-only script*, so root never reads your home folder (sealed root jobs).
  - *A second change cancels the first undo.* You're plainly still connected, and two undos racing each other
    could leave a mix of both.

### 2026.12.10.114
Data safety, part 2: encrypted ZFS data, and fixes to .113.
- **Encrypted ZFS data after a restart:** ZFS keeps it locked until its passphrase is typed, and nothing used to
  say so; backups and snapshot schedules using it simply failed. Now:
  - the ZFS page shows "🔒 locked" next to the pool;
  - **🔓 Unlock Encrypted…** asks for the passphrase in the terminal (never stored) and mounts it;
  - 🩺 Setup Doctor lists locked data as a problem, with the fix.
- **Fixes to .113 (network mounts left out of backups):**
  - Backrest plans that back up the real folders now leave network and cloud mounts out too (a root-run plan can
    read NFS/SMB shares under your home).
  - More mount types are recognised: VirtualBox and VMware shared folders, virtiofs, smbfs, GNOME/KDE network
    folders, Azure/S3/JuiceFS FUSE mounts, AFS, Lustre. A source reached through a link is checked by its real path.
  - Kopia: a mount is only left out of the folder it's really in (a folder called `data2` no longer counts as inside
    `data`), a backup of `/` leaves them out too, names with `[`, `*` or `?` are written as Kopia reads them, and the
    list of rules it added is only updated once Kopia accepted every change.
  - The "left out" note no longer leaked into the exclude lists.
- **Borg:** a skip entry without a slash (`build`) now matches that name in any folder, as with restic, Kopia and tar;
  before, it never matched anything.
- **Why these directions:**
  - *Unlock by hand, not a stored key file.* Keeping the passphrase on the same computer would unlock the data for
    anyone who takes the computer, which defeats the encryption; typing it after a restart is the honest price.
    (A key file for unattended unlock can come later as an Advanced option, with that trade-off spelled out.)

### 2026.12.10.113
Data safety, part 1: what backups take along.
- **Cloud drives and network shares inside your folders are left out.** An rclone, sshfs, NFS or SMB mount inside a
  folder you back up (say `~/mounts/cloud` inside your home) used to make every restic, Borg, Kopia or tar backup
  download and store that whole remote drive. The scripts now find such mounts when they run, leave them out, and
  say so in the log. Disks mounted there stay included. A folder that is itself such a mount, which you chose to
  back up, is backed up as asked.
- **Cache folders are skipped by restic and tar too** (Borg already did this): only folders that mark themselves as
  caches (a `CACHEDIR.TAG` file, as browsers and build tools write).
- **Kopia:**
  - Your backups are now compressed (zstd); before, they were stored uncompressed.
  - Ignore rules you set yourself in Kopia are kept. Before, every run wiped them and put the job's own back. Now
    only the rules this job added are changed, and one you take out of the job is removed again.
- **Why these directions:**
  - *Leave out network mounts at run time, not `--one-file-system`.* Turning that on would have silently skipped a
    separate `/home` disk when backing up `/`, a data-loss trap of its own. Detecting at run time also catches
    mounts made after the job was saved.
  - *Kopia tracks the rules it added*, rather than simply no longer wiping them: otherwise an exclude you removed
    from the job would stay in Kopia and silently keep those files out of every backup.

### 2026.12.10.112
- **A new front page.** It starts with what backupmanager is and what it can do for you, in plain words, one line
  per area with an everyday example, and how it keeps your data safe. A section for the technically inclined
  follows, showing what it adds on top of the tools it drives. The detailed feature list is still there, folded
  under "Full feature list".
- **Why:** the page opened with rclone read-ahead sizes, which lost most people in the first screen. Someone
  deciding whether to trust a backup tool needs to know what it does and how it protects them first; the detail
  is one click away.

### 2026.12.10.111
Eleventh review, step 6: tests and CI.
- **CI now runs the real-tool tests** (restic, borg, rclone are installed there); before, they were quietly
  skipped. Any test that is skipped is listed in the CI log.
- **Tests run in parallel** (about 2 minutes instead of 6, locally and in CI).
- **Root jobs never name your home folder:** a root-scheduled sync script no longer contains your home path even
  in the run-as-you part it never uses, and the guard test now also looks for your real home folder (the tests run
  with a temporary one).
- **Why:** a test that is silently skipped protects nothing — the two real-restic tests had never run in CI.

### 2026.12.10.110
Eleventh review, step 5: the rest, plus a compatibility list.
- **New ZFS pool and every other erase on the Disks page:**
  - A disk that belongs to a ZFS pool in use is refused, naming the pool.
  - Disks from a pool not imported here, software RAID, LVM or an open encrypted volume need the override box.
  - Every erase (pool, Btrfs, format, wipe, new partition table, delete partition, bootable USB) now asks you to
    type the device's name.
- **Compatibility:** About and the README list the 10 distros you'll most often meet, with the releases, whether
  each is tested, supported or needs one extra step, and what to do. About also says how this computer measures up.
- **Uninstall** no longer deletes your own `*.pre.sh` / `*.limits.sh` files in `~/scripts` (backupmanager's own
  hooks have always lived in its settings folder).
- **A ZFS pool in use** is also recognised behind an open encrypted (LUKS) volume or next to a RAID partition on
  the same disk, and found even where `zpool` needs root to list pools.
- **Disk health** reads the drive's answer from smartctl's exit status. A USB bridge or VM disk that can't answer
  SMART questions is no longer reported as "failing".
- **Sync jobs with strict pre-sync steps:** a failed step now sends an alert and a failed check-in, not only a status.
- **Backrest:** each run's per-destination results go in a private folder of their own, not guessable names in `/tmp`.
- **Two new jobs sharing a destination that doesn't exist yet** agree on its marker id, so the second one no
  longer stops with "a different folder or drive is at …". A job saved while its USB drive is unplugged keeps the
  id that drive already carries.
- **Opening an older copy** of backupmanager no longer replaces the newer script your timers run, or its plugin
  files.
- **Git checkouts:** a plugin enabled from a checkout's `modules/` folder is also copied where the timers' copy
  looks, so the monthly recovery rehearsal finds it.
- **Fixes to .109's lockout checks:**
  - A ufw **LIMIT** rule only for other addresses, or a forwarding rule, no longer counts as letting your SSH
    session in.
  - WireGuard: a session that comes in **through** the tunnel (from the tunnel's own network) is no longer "kept
    direct". That would have cut it off; with "Everything" it stays in the tunnel, as before.
  - Importing a config: the peer that really sends everything is the one adjusted, IPv6 goes through the tunnel
    only if the config had it, and you're told when the server's address couldn't be looked up.
  - Rehearsal: a failed move now says why (a link on the way, a folder already there, or sudo needing a password).
- **Why these directions:**
  - *Type the device's name, not "I agree".* For disks, naming the exact device is the check that catches the
    real mistake (the wrong disk); a generic phrase can be typed on autopilot.
  - *Kept `zpool create -f`.* The new member check already refuses disks of a pool in use, and a pool's leftover
    labels on a disk you chose to erase would otherwise make the create fail half-way.
  - *Compatibility as one list in the code.* The README table is generated from it and a test fails if they
    differ, so the two can't drift apart. "Tested" is only claimed where it really was.

### 2026.12.10.109
Eleventh review, step 4: lockouts and root safety.
- **WireGuard › Routing "Everything" over SSH:** a new box (ticked) keeps this SSH connection direct, adding your
  address to the networks that skip the tunnel. Unticked, or on an IPv6 session it can't keep out, it needs an
  "I understand" tick first. Importing a config that sends everything gets the same choice when you start it.
- **Recovery rehearsal:** root's move of a restored file is now race-free. Each end is entered and checked, then
  held open, and the move goes by the held folders, so a link swapped in after the check can't aim it elsewhere.
- **Firewall › ufw Defaults:** an SSH rule counts as "SSH allowed" only if it lets your address in (its source
  network and IPv4/IPv6). A rule for another network no longer hides the lockout warning.
- **SSH key checks** before copying files or hardening run in the background, so an unreachable host no longer
  freezes the screen for up to 20 seconds.
- **Why these directions:**
  - *Keep the SSH session direct by default, rather than only warning.* A warning still leaves a beginner one
    Enter away from losing a remote machine; excluding one address from "Everything" costs nothing they'd notice.
    The tick box stays, for people who really want every packet in the tunnel.
  - *Held folders instead of a better check.* Any "check, then act" leaves a gap; going through the opened folder
    closes it outright. It's a few lines of plain bash, readable in the rehearsal's own files.

### 2026.12.10.108
Eleventh review, step 3: restoring a config backup.
- **The restore kit only writes where a config backup belongs:**
  - It uses the same allow-list as the app: your settings folder, your systemd user units, `~/scripts`, `~/.ssh`,
    rclone configs in your home, and backupmanager's own root units, scripts and Backrest files.
  - Anything else in an archive is refused and named, such as `/etc/sudoers.d/…`, `/root/.ssh/…` or a system
    unit that isn't ours.
  - Step 3 now asks before putting files back, saying how many go in as root. `--yes` still skips the question.
- **The app's own restore** also only puts back system units with backupmanager's names (it accepted any
  `.service` in `/etc/systemd/system` before).
- **Backrest data restore from the kit:** a repository address with a login is read by restic from root's own
  copy (`.repo`) or a private file of the kit's. It's never on a sudo command line or shown on screen.
- **Jobs root runs, after a restore on a new computer:** 🩺 Setup Doctor › 🔄 Rewrite All Job Files now also puts
  back root's own copies of their keys and configs (replication keys, root's rclone config and `.sync` records,
  Backrest login files) and the 📮 alert outbox. The app's restore summary and the kit both point to it.
- **The kit turns on only what it put back:** step 5 asks first, and never starts a unit whose file was refused or
  skipped. Root's crontab gets only backupmanager's own sync lines, and only if you say yes (the default is no).
- **Restored again:** SSH keys a host uses that you keep elsewhere in your home (not hidden rc/settings files), the
  file history, and `.path` units of sync jobs.
- **Mount / sync units of the system that backupmanager found** (not made) are now kept "for reference" in a
  config backup: shown and saved, never put back as root by themselves.
- **Rewrite All asks for sudo** whenever root runs one of your jobs (replication and snapshot schedules too), and
  says so when putting back root's copies failed.
- **Why these directions:**
  - *Allow-list rather than "ask for every file".* A tampered archive can make a long list look normal; refusing
    unexpected places outright protects people who just press Enter. The list matches what backupmanager itself
    backs up, so a real archive restores completely.
  - *Root's copies are rebuilt by Rewrite All, not by the kit.* The kit stays plain bash (it must work without
    the app); making those copies needs the app's knowledge of each job. Running one menu item after the kit is
    the smaller cost than duplicating that logic in a script that has to stay readable.
  - *Found system units become "reference only".* Their names come from the archive's own settings, so allowing
    them would let a crafted archive name any root service. Copying one back by hand is a one-line command; the
    archive keeps the file.

### 2026.12.10.107
Eleventh review, step 2: secrets.
- **Your settings are private:** `state.json` is now created readable by you only, and the settings folder
  (`~/.config/backupmanager`) is closed to other users. Older installs are fixed on the next start.
- **Activity Log:** a Backrest plan's cloud keys, key IDs and logins in addresses are no longer written into change
  entries. Plain settings like the region stay visible. Older entries are cleaned once, keeping every entry and link.
- **New cloud remotes:** every setting rclone itself marks sensitive (storj access grants, Azure connection strings,
  mega sessions, iCloud cookies, internxt recovery phrases…) goes into the config file, never onto rclone's command
  line, and is hidden on screen.
- **Config backups without passwords really leave them out:**
  - Alert webhooks and tokens, Discord channels, config-backup passphrases, server passwords, WireGuard client keys
    and the Activity Log's saved copies are now filed under 🔒 passwords.
  - The settings file in such a backup carries no Backrest keys, logins or ntfy topic. Restoring it onto a computer
    that has them keeps them; on a new computer you set them again.
  - Private one-command settings files are never backed up; without a runtime folder they live in memory
    (`/dev/shm`), and old ones are removed.
  - The trash of deleted jobs is filed under 🔒 passwords too (a deleted plan still holds its cloud keys).
  - The "passwords" category is now called "Passwords, keys & webhooks". If a scheduled config backup of yours has
    only settings ticked, it now leaves all of these out.
- **Why these directions (the tough calls):**
  - *Backrest keys stay in `state.json`* (now private) instead of moving to a separate file. Moving them would mean
    an older copy of the app, opened later, could rewrite a plan with empty keys and break it. Stripping them only
    from backups made without passwords protects the copies that leave the computer, with nothing to migrate.
  - *The Activity Log hides key IDs and account IDs too, but keeps the region and other plain settings.* Hiding the
    whole cloud login block would also hide harmless changes you may want to see.
  - *Every setting rclone marks "sensitive" goes into the file*, including some that aren't secret (host, user).
    It's rclone's own list, so new secret options are covered without guessing names; the cost is that the printed
    command shows `******` for a few harmless values.
  - *Private one-command files go in memory (`/dev/shm`) when there's no runtime folder*, falling back to your
    settings folder if someone else already made the memory folder — never back onto the command line.
  - *"Leave out passwords" now leaves out more.* A config backup made that way and restored on a new computer
    comes back without alert webhooks, Discord channels and WireGuard client keys; set them again there. That's
    the point of leaving passwords out, so it's the honest behaviour.
- **Logs, alerts and debug reports:**
  - Passwords containing `@` are hidden completely.
  - Debug reports also hide self-hosted ntfy topics, IFTTT keys, `/hook/` addresses, GitLab/GitHub/Slack tokens,
    netrc passwords, and spaced values after "… password:".
  - `mount -o …password=…` lines keep their share and mount point.

### 2026.12.10.106
Eleventh review, step 1: backups of one job could be deleted by another.
- **Borg:** a job's clean-up (and the snapshot browser) now matches only its own `<job>-<date>T<time>` archives.
  Before, job `home` also thinned out the archives of a job called `home-2024` in the same repository.
- **SQLite copies before a backup:** each database's dumps now carry a short fingerprint of where it lives
  (`db.a1b2c3-<date>.sqlite.gz`). Two apps that both have a `db.sqlite3` no longer share one set of dumps, where
  "keep the newest 3" deleted one app's dumps. Dumps made before keep their old names and are left alone; remove
  them yourself when you like. A job can't copy the same database twice.
- **Renamed jobs:** a job's old name stays taken while its backups are still filed under it. A new job with that
  name would have shared the tag, and its clean-up would have thinned the renamed job's backups.

### 2026.12.09.105
Step 10 of the tenth review: the remaining small fixes.
- **Firewall › Restore Rules over SSH:** the check that the saved rules still let you in is now precise.
  - It reads only the incoming rules. The `nat` table's INPUT policy, FORWARD and Docker's chains no longer count.
  - A rule only for other addresses doesn't count either.
  - It checks the IPv6 rules when your SSH session came in over IPv6.
- **Sharing over firewalld** with an IPv6 network now writes an IPv6 rule.
- **Disk health:** a test alert no longer makes a real problem get reported a second time.
- **Email alerts:** the connection is closed even when the login is refused.
- **Config backups:** earlier versions of your rclone.conf in file history go along only when you back up your
  rclone remotes.
- **Logs, alerts and debug reports:** repository passwords that contain spaces are now hidden too.

### 2026.12.09.104
Step 9 of the tenth review: secrets kept off command lines (where `ps` shows them to everyone on the computer).
- **Your restic jobs:** a repository address with a login in it, or cloud keys, now go to restic through a
  private file only you can read, kept in memory and gone when you log out. They're never put on its command line.
- **MySQL / MariaDB dumps and restores:** the password goes through `MYSQL_PWD` inside the container instead of
  `-p…`.
- **New cloud remotes that sign in through the browser:** a custom client secret is written into the rclone
  config file first, never passed as an argument.
- **Check-ins:** the helper script that holds your ping key is now readable only by you. Older installs are fixed
  the next time it runs. Its `wget` fallback reads the address from stdin.
- **Repository maintenance output** shows addresses without their login.
- If your rclone config is encrypted, browser sign-in remotes are still added the old way: rclone asks for the
  config password itself.

### 2026.12.09.103
Step 8 of the tenth review: root and links.
- **Restoring with "make the files mine":** root now only reads the backup (`restic dump`), and the files are
  unpacked by you, as yours. Root never writes into your folder, so a link put there mid-restore can't redirect
  it, and nothing already in the folder changes owner. A single file goes to a temporary name first, so a
  failed restore never empties the old one. Links stay links, and "only if newer" and "never replace" are
  respected.
- **Recovery rehearsal:** root moves a restored file into the rehearsal's folder only when both ends really are
  inside it (no link on the way).
- **Pre-backup dumps run by root:** a dump folder that leads through a link into a folder root owns is refused,
  with a note to give the real path.

### 2026.12.09.102
Step 7 of the tenth review: shared repositories.
- **Recovery rehearsal:** on a restic repository shared with other jobs or computers, it now rebuilds this job's own
  newest backup from this computer (as the drills already do), not whatever is newest in the repository.
- **Borg:** the snapshot browser, drills and restore pickers list only this job's own archives (`<job>-<date>`), so
  job "home" never shows "home-docs" archives. A repository you added as an existing one still shows all its
  archives, including older ones made by another tool.

### 2026.12.09.101
Step 6 of the tenth review: the debug report's redaction.
- **No longer shown:**
  - base64 keys with `/` in them
  - ntfy topics and Healthchecks ping addresses
  - webhook addresses (n8n and the like)
  - notification-service addresses (Apprise `tgram://`, `pover://`…)
  - passwords given as command arguments (`curl -u`, `sshpass -p`, `mysql -p…`, `--pass …`, `rclone obscure …`)
  - whole private-key blocks
  - password commands (`BORG_PASSCOMMAND`)
- **No longer hidden:**
  - the command after `PGPASSWORD=… pg_dump`
  - systemd unit names with escapes
  - version numbers that look like IP addresses
  - the other settings after a secret in a URL (`?api_key=…&user=…`)

### 2026.12.09.100
Step 5 of the tenth review: alerts.
- **Discord message types:** if you untick every type, root's jobs send nothing to Discord too (before, they then
  sent everything). PBS jobs now follow the ticked types.
- **Snapshot schedules:**
  - ZFS and Btrfs schedules check in after a good run, so a check that went "down" after one failure comes back up.
  - A failed ZFS snapshot now sends an alert, as Btrfs ones already did.
- **Uninstall** also removes the daily disk health check and its scrub timers.

### 2026.12.09.99
Step 4 of the tenth review: the last two root items.
- **Long tasks that run as root** (repairs and checks started with sudo):
  - Their script is no longer a file in your folder that something could change before root runs it.
  - What they write into your task folder (log, exit code) is written as you.
- **Root's copies of rclone configs:** for root-scheduled syncs and Backrest plans, the files a remote names now
  get root's own copies too. These are an SFTP `key_file`, a `service_account_file`, a `known_hosts_file` and the
  like. Root then never reads them from your home folder.

After updating, run **🩺 Setup Doctor › 🔄 Rewrite All Job Files** once to refresh root's copies.

### 2026.12.09.98
Step 3 of the tenth review: sync jobs.
- **Two-way real-time sync with your home folder:** the job's own logs, status and state are never synced any more.
  Before, it copied them to the other side, saw them change there, and ran again without end. This applies only
  to two-way jobs, and only to those run folders (your settings are synced as before). If a job's first run after
  updating stops at rclone's "too many deletes" safety check because of this, it rebuilds its two-way baseline
  once (which never deletes anything).
- **Switching a sync job to root's schedule:** if that fails (sudo timed out, say), the old setup now stays
  running, and the page shows the job as it really is.
- **Status of a stopped run:** a run that's stopped part-way (killed, a reboot, a timeout) now shows
  "stopped before it finished" instead of "running".
- **A host that can't be found** (`no such host`) is reported as "couldn't check", not as a lost `.sync` marker.

### 2026.12.09.97
Step 2 of the tenth review.
- **Database dumps are told apart exactly:**
  - Before, a container called `db-old` counted as one of `db`'s. `db`'s step could delete `db-old`'s dumps, and a
    restore of `db` could load `db-old`'s newest dump.
  - Only names made of the container's name plus a date count now.
  - Safety copies made before a restore (`…-before-restore-…`) are never pruned.
- **Changing a repository's password** also updates the other jobs that use that same repository with a password
  file of their own: a second job, an imported one, a Backrest plan. Before, they kept the old password and failed
  once it was removed. A password file that also opens a different repository is left alone, with a note.
- **Old dumps are pruned again in folders with a space in their name** (before, nothing was removed there).
- **The recovery rehearsal** picks each container's own newest dump too.

### 2026.12.09.96
Step 1 of the tenth review: fixes for mistakes in .95.
- **Encrypted rclone config:** adding a remote with a password no longer breaks an encrypted rclone.conf.
  backupmanager now leaves an encrypted file alone and asks you to add the remote with `rclone config`.
- **Removing a ZFS pool:** switching off several of its fstab entries works again. The entries are found again in
  the file as it is now, and an fstab you can't read is reported instead of crashing.
- **📮 Outbox:** each note is remembered as soon as it's sent, so a delivery that's stopped halfway never sends it
  again. The every-minute uptime check gives the outbox at most 15 seconds, so it can't crowd out the checks.
- **Restoring Backrest files to their original location:** a container path that no folder mapping covers is
  refused again (.95 put it under / on this computer). The same restore is never run twice.
- **Tests:** commands that tests block or fake (sudo, rclone, docker…) are now checked for marked secrets too.

### 2026.12.09.95
The ninth review: fixes for the redesign and the open items.
- **📮 Outbox:**
  - One delivery at a time, so an alert is never sent twice.
  - A retry timer (at boot, then every 15 minutes) picks up notes that came in at boot or couldn't be sent.
  - Each check-in is sent once, never repeated on retries.
  - Root-scheduled syncs check in under their name again.
  - Disk health only counts an alert as handed over when the note was really written.
- **File history** works again when the WireGuard module isn't installed.
- **Root and your folders:**
  - Saving a root-scheduled sync that writes into a folder another user owns now warns first, and you choose.
  - Root's sqlite pre-step copies the database as the folder's owner. Paths through a linked folder work again,
    and a failing step no longer skips the rest.
  - The Btrfs snapshot guard never changes an existing folder's permissions, and refuses one that was swapped
    while being opened.
  - A snapshot schedule's folder is checked when you save it, and a failed run now sends an alert.
  - Root's copy of the rclone config is now one per user.
  - Uninstall only removes this user's root jobs and cron lines.
- **Firewall:**
  - Restore Rules checks the saved rules let SSH in before restoring them over SSH.
  - The SSH port comes from your own session, never a guess of 22.
  - Share wizards open the firewall only for the networks you allowed.
- **fstab:** a change that would remove most of `/etc/fstab` is refused, and an unreadable fstab is read with sudo
  or the change is refused.
- **Secrets:**
  - Backrest scripts no longer contain a rest-server login.
  - Webhook and check-in addresses no longer show on curl's command line.
  - New rclone remotes' passwords and keys are written into rclone.conf, not passed on the command line.
  - The MongoDB dump uses a password file when its tools support it.
  - Repository checks no longer show a login on `env`'s command line.
  - Email can skip the certificate check for a self-signed mail server, if you choose.
- **Restores:**
  - The rehearsal reaches Backrest rest-server repositories again.
  - Restoring to the original location works after "switch to real paths".
  - A stack restore through a symlinked folder restores the right files.
  - Tar's "Never replace" no longer reports failure.
  - The VM restore script keeps the rest-server login and picks this job's backup.
  - Drills and restore pickers use only this job's and this computer's backups on shared repositories.
  - A Backrest password change also updates merged destinations.
- **Sync jobs:**
  - A real-time job no longer triggers itself through its own log and status files.
  - A refused save leaves the old schedule running.
  - A replaced marker shows as "skipped" with the right advice.
  - A network failure isn't reported as a lost marker.
  - rsync jobs send success alerts and include error text in failures.
- **Debug report:** no more leaks from quoted `Environment=` values, short passwords, or `/` in passwords. Unit
  names, folder paths and `PWD=` stay readable.
- **Uptime:**
  - A reversed status range is refused.
  - The keyword check works on 401/404 pages.
  - Check now shows the right up/down time.
- **Config backups** include the outbox and replication units, and a restore sets the outbox up again.
- **Autostart** handles quoted paths.

After updating, run **🩺 Setup Doctor › 🔄 Rewrite All Job Files** once with your sudo password.

### 2026.12.09.94
**A new design for everything that runs as root**, so the root and secrets problems can't keep coming back.
- **Root jobs are sealed.** Backrest plans with their checks and drills, root-scheduled syncs, replication,
  snapshot schedules and the disk health check never touch your home folder while they run. Everything they need
  is copied into root's own folders when you save the job.
- **📮 Alerts from root jobs go through an outbox.** A root job only leaves a short note in a folder that only
  root can write to and only your group can read.
  - A small service that runs as you sends it on the moment it arrives. It goes to Discord and your other
    services, as the job's alert setting says: its own channel, or nothing for jobs set to "off".
  - The service also does the check-in.
  - Your webhook addresses and tokens never leave your user.
  - Root-scheduled syncs and drills now reach email, ntfy, Gotify and the rest too, not only Discord.
- **Pre-backup steps run by root** (database dumps, VM definitions) write into your folders as you, and a database
  file given through a link is refused.
- **Btrfs snapshot schedules and Btrfs replication** only work inside a folder that only root can change, so a
  link put in their folder can't redirect a delete.
- **"Run drill now" for a Backrest plan** runs the plan's root-owned drill script, never your copy of backupmanager.
- **Secrets:**
  - The recovery rehearsal no longer puts a rest-server login on a command line.
  - kopia's new password goes through the environment.
  - Logins are stripped from the activity log.
  - Passwords and keys are never copied into your file history (copies an older version kept are removed).
- **Email alerts check the mail server's certificate.**
- **Smaller fixes:** PBS alerts reach Discord; OS alerts no longer create a check-in that stays failed; uninstall
  removes root's copies of your SSH keys and the outbox.
- **Tests:** every root script and unit is checked for any mention of your home folder, and every command any test
  starts is checked for marked secrets on its command line.

After updating, run **🩺 Setup Doctor › 🔄 Rewrite All Job Files** once and enter your sudo password. It sets up
the outbox and rewrites the root jobs. Root jobs rewritten by it send their alerts through the outbox.

### 2026.12.09.93
Fixes for mistakes in the last two releases (found by the seventh review):
- **Autostart (Fedora / RHEL):** it could be rewritten to run `python3 /etc/bashrc`, because a line from the rest of
  `~/.bashrc` was taken for its program. Now only backupmanager's own block is read.
- **App run as root:** your own sync jobs restarted themselves without end when the app itself ran as root. They
  now run normally, and a guard stops any repeat.
- **Root-scheduled two-way syncs:** saving one now needs rclone 1.66 or newer for root (before: 1.58, which still
  fails on the flags two-way syncs use).
- **Backrest addresses with a login:** the "repository is busy" check and the stale-lock clean-up after stopping a
  run recognise them again.
- **Debug log:** long output is cut from its end after hiding secrets, never in the middle.
- **Firewall:** after "Change it anyway" it no longer says a copy of the old rules was saved.

### 2026.12.09.92
The rest of the sixth review.
- **VM restore:** the restored disk is copied next to the current one first, so a failed copy never touches the
  current disk. The current disk is then kept as `.before-restore-<date>` every time, and an older safety copy is
  never overwritten.
- **Stack restore:**
  - It stops if the stack couldn't be stopped.
  - It only loads a database dump that came out of the backup whole.
  - It no longer says "running" when the stack didn't start.
- **Single database restore:** a damaged or cut-off dump is refused before anything changes.
- **Firewall:**
  - Adding a deny / DROP rule for the SSH port you're connected through now asks first.
  - If the current rules can't be saved before a change, you're asked before going on.
  - "Back up now" and "Show all rules" no longer freeze the screen.
- **SMB shares:** the wizard tests with a temporary login file. A typo no longer overwrites a working share's
  saved login, and adding a second mount of the same share gets its own login file.
- **Config restore:** restoring a backup that holds Backrest's private files no longer crashes on Python 3.12 and
  older, and those files still get their backup copy.
- **Debug report:**
  - User names in addresses (`sftp://user@…`), Azure SAS tokens and signatures are hidden.
  - So are passwords with spaces, cut-off quoted passwords and passwords in mount options.
  - S3 addresses now hide the bucket and keep the endpoint.
- **Uptime:**
  - The state file is always written whole, so the timer and Check now can't break it.
  - A typo in "OK status codes" is caught in the form.
- **Snapshots and drills:**
  - A tar archive's starting folder is remembered when the browser is opened again.
  - Drills now use the right starting folder.
  - "Make files mine" only changes what was restored.
- **Updates:**
  - The program, its checksums and their signature come from the same commit.
  - The copy the timers run is updated too.
- **Restore kit:** if your crontab can't be read, it's left alone instead of being replaced.
- **Smaller fixes:**
  - rclone / rsync exit codes 3 and 4 show as failures.
  - Settle time is at least 1 second.
  - Backup locks moved out of `/tmp`.
  - A failed ZFS replication removes its snapshot.
  - The Btrfs sudoers line names the real `btrfs`.
  - Autostart keeps the copy it already opens.
  - The uninstall script gets a private temporary file.
  - Promoting a copy-mode destination keeps the right tag.

### 2026.12.09.91
One rule for everything that runs as root, so the same kind of hole can't come back: **root never runs or reads a
file your user can change.** Before, several root jobs used files in your home folder, and anything running as you
could have swapped one of them to get root's rights.
- **Root's own copies:** Backrest plans, their checks and drills, root-scheduled syncs and replication now use copies
  that only root can change. These cover rclone configs, SSH keys and known_hosts, and repository addresses with a
  login. The copies are made when you save the job.
- **Your things run as you:** when a root job sends an alert, does a check-in, reads your Discord settings or
  records a `.sync` marker, that part runs as your user and never with root's rights.
- **Restore drills for Backrest plans:** the scheduled drill is now a small root-owned script run by the system's
  Python. It no longer starts your copy of backupmanager with your Python as root. Failed drills (and failed
  replication runs) now also reach Discord.
- **Your own sync job started with `sudo`:** it now restarts itself as you.
- **No logins on the command line:** repository addresses with a password, and cloud keys, no longer appear in the
  commands backupmanager runs with sudo (seen by `ps` and in sudo's log). This covers browsing and restoring
  Backrest snapshots, password changes, size checks and repository tests.
- **Root-scheduled two-way syncs:** saving one now checks the rclone that root will really use, and refuses one that
  is too old for two-way syncs.
- **Discord alerts:** they only go to `https://` addresses, and a failed send no longer copies the server's reply
  into the log.
- **Tests:** new tests build every root script and unit and fail if any of them uses a file in your home folder,
  or if a sudo command carries a password.

After updating, run **🩺 Setup Doctor › 🔄 Rewrite All Job Files** once and enter your sudo password: it makes
root's copies and rewrites the root scripts.

### 2026.12.09.90
Fixes from a fifth review:
- **Root cron syncs and Backrest plans use root's own copy of your rclone config.** Before, root ran rclone with
  your own `rclone.conf` — a file anything running as you can change (an sftp remote's `ssh =` line would run as
  root). The copy is made when the job is saved (and by 🩺 Setup Doctor › 🔄 Rewrite All Job Files); after changing a
  remote, save the job again. Root cron syncs also only run programs from system folders: if rclone is only in a
  folder of yours (`~/.local/bin`), saving asks you to install it system-wide first. (Remotes whose login rotates,
  like OneDrive, may now and then need `rclone config reconnect` on one side.)
- **VM restore:** running the restore script again after a failed copy keeps the disk from before.
- **Restores and snapshot browsing** no longer put cloud keys or a rest-server login on the command line (where the
  screen, the activity log and sudo's log showed them): they're read from the login file when the command runs.
- **Debug report / log:** a secret argument (a crypt password with spaces…) is hidden whole; `PGPASSWORD`,
  `ADMINPASS`, `API_KEYS`, `Authorization: Token …`, passwords in `postgres://` / `mailtos://` addresses and
  `password: several words` are hidden; folder names like `Expansion5TB` and ZFS names like `tank/data@snap` stay.
- **Restic:** a job can no longer be left with its only destination switched off (removing / splitting off the last
  one that was on); typing another destination's address as the main one uses that destination's password and tag.
- **Uptime monitor:** an alert that reached Discord while a slow channel (email…) was still trying no longer repeats
  every minute; a pending "is back" isn't sent while the monitor is down again; "Check now" doesn't overwrite what the
  timer just saved.
- **Stack restore:** if restoring the files fails, the stack stays stopped instead of starting on half-restored files.
- **tar restores** to the original place work out where the archive's paths start from the archive itself (they went
  to the wrong folder after the job's folder list changed).
- **Smaller:** moving a network share's mount point no longer freezes the screen; SSH ports are found under runit /
  s6 and in containers; a sync of yours run with sudo makes its folders as you; the real-time watcher's back-off also
  catches a slow "too many folders" failure.

### 2026.12.09.89
Fixes from a fourth review (several in the last version's own fixes):
- **Root cron syncs:** files are handed back to you only from inside your own folder, so swapping a folder for a
  link at the right moment can no longer make root hand over a system file. Markers in a service's folder are
  written with that account's own group.
- **Debug report:** finds secrets inside other values (`?token=…` in a monitor's address, `Environment=…_PASS=…`)
  and in `--password=` / `--password-command` options; long paths and unit names stay readable instead of turning
  into `<secret>`; no line, however long or strange, slows it down.
- **Uptime monitor:** what was checked is saved before alerts go out (a slow alert channel can no longer make the
  same alerts repeat every minute); alerts go out side by side within the run's time; an "is back" that reached
  nobody is sent again; the longest-unchecked monitors go first.
- **Restic editor:** making another destination the main one now brings its own password and snapshot tag; a job
  can't end up with every destination switched off — and a run where that happens is reported as an error.
- **Copy mode** reads from a first repository with a login in its address (rest-server) — passed privately.
- **fstab:** a mount-point move that was cancelled (sudo not given) can no longer happen on a later save.
- **SSH:** closing a remote session never closes a shared connection of your own; SSH ports are found on systems
  without systemd too.
- **Smaller:** timers don't retry a Python package upgrade every minute when offline; the real-time watcher cleans
  up its temp file; uninstall isn't put off by a leftover end line; a full /tmp can't break Apprise alerts.

### 2026.12.09.88
Fixes from a third review (some of them in last two versions' fixes):
- **Debug report:** hides secrets again without hiding useful settings (`key_file=`, `password_file=`,
  `StrictHostKeyChecking`… stay readable); a whole quoted password is hidden, not just its first word; and no line,
  however strange, can make it slow.
- **Root cron syncs** hand a symlinked `rclone.conf` (dotfiles managers) back to you properly, and record `.sync`
  markers in folders another service owns (www-data, postgres…) as that service — or say why they couldn't.
- **Turning ufw on** only allows the ports the SSH server itself listens on — not the ones your own login opened
  for X11 or `-R` forwarding.
- **Restic editor:** a form that reopens after a wrong password keeps a paused timer paused and your on/off
  switches as you left them; making one of the other destinations the main one keeps its own login settings and
  switches.
- **Merging jobs** keeps every distinct pre-backup step (two VMs, two SQLite files…) and the "don't back up if a
  step fails" setting.
- **Uptime monitor:** a "down" alert that couldn't be delivered (the network that went down took it with it) is
  tried again next minute; with many monitors, checks that never got their turn aren't counted as down.
- **Rest-server passwords** no longer appear in backup summaries, and copy mode works with them again.
- **Backrest plans:** each destination forgets the previous one's login settings.
- **Btrfs replication:** a target like `~/snaps` works again, and a failed incremental is retried once as a full copy
  (also heals a damaged base from older versions).
- **SSH:** connection sharing is skipped when no safe folder has a short enough path (instead of every ssh failing).
- **Real-time syncs** that can't start watching (too many folders for the inotify limit) say why and wait 5 minutes,
  instead of re-running every few seconds.
- **Smaller:** a copy next to a two-way sync is allowed whichever way round it was typed; disk-health alerts never
  start an AI explanation of an unrelated job; a full disk while saving the debug report shows a message; deleting
  the iptables "established connections" rule over SSH warns; a start waiting on another start's setup says so;
  uninstall leaves a `.bashrc` with a stray backupmanager line alone (and says so).

### 2026.12.09.87
The rest of the second review's fixes:
- **Restore Deleted** no longer refuses a job just because another job uses the same bucket, server or SSH host
  (it compares the exact repository now).
- **Backrest "Prune"** prunes every destination of a merged plan, skipping the ones switched off.
- **Repository checks** never print a repository's login (`rest:https://user:password@…`) in their log or alert, and
  each destination's login settings stay with that destination (also in Restic backups).
- **Health scorecard:** a real-time sync of a folder that simply didn't change is no longer red (it's red when its
  watcher isn't running); syncs on `@weekly` / `@monthly` / `@reboot` or a list of months are judged correctly.
- **Start-up:** a computer that only has an older Textual uses it when a newer one can't be set up, instead of
  refusing to start; timers no longer try to build the program's Python every minute, and two starts at once can't
  break it.
- **Live Logs** shows root-cron syncs too.
- **fstab:** an edit is always checked against the fstab it was made from (also when a dialog was open meanwhile).
- **Uptime monitor:** a check that hangs can't keep the every-minute run alive until systemd kills it; a result that
  came in right at the deadline still counts.
- **Restic editor:** switching destinations on/off or the timer is saved with the rest of the edit — cancelling
  changes nothing.
- **SSH / scp:** shared connections never use /tmp, and a home folder with a space in its name works.
- **Deletion limit:** an empty field means the default (1000), not "no limit".
- **Firewall:** changes run in the background (no frozen screen); a second press waits for the first; no false
  "no SSH rule" warning while ufw is off; deleting an iptables SSH rule over SSH warns like ufw does.
- **Syncs:** an unplugged Path 1 no longer stops you from editing the job (a warning instead); an rsync mirror stopped
  by the deletion limit says so; a file name can't fake the limit message; root syncs' lock files are root-only.
- **Uninstall** mentions a damaged backupmanager block in `~/.bashrc`, and keeps the first `.bak` copy of it.
- **Restore kit:** home-folder paths after `:` / `;` are fixed too, no grep warnings, and Backrest's secrets folder
  is restored root-only.

### 2026.12.09.86
Fixes from a second full review (the most serious ones):
- **Splitting a Restic job** no longer gives the new job the first destination's login file (it could back up to the
  wrong repository). Changing a job's main location in the editor drops the old location's login file too.
- **Real-time syncs restart properly** when a drive or mount comes back: the watcher now really stops and systemd
  starts a fresh one (before, it kept running but saw nothing).
- **Root cron syncs never hand files over through a symlink**, and write markers in your folders as you, not as root.
- **Disk health alerts aren't lost** when no alert channel works: the problem is only marked as reported once
  something really arrived (otherwise the check fails, and tries again tomorrow).
- **Debug report:** hides more secrets (`password2=`, `secret_access_key`, `…_PASS=`, `KEY: value`, Bearer tokens,
  IPv4-in-IPv6), can no longer hang on long lines, no longer garbles words that contain a host name, and a problem
  while making it shows a message instead of closing the app.
- **Merging Backrest plans** keeps both plans' pre-backup steps (a database dump, for example).
- **Mirror safety:** editing a mirror onto a new Path 2 checks for an empty Path 1 again; a Copy job against a mirror
  going the other way is refused; resetting a root job's two-way baseline says so when it couldn't.
- **Btrfs replication** cleans up after a failed send, and only uses snapshots that really arrived as the base, so
  one failed run no longer blocks every later one.
- **Firewall:** SSH ports set on a `ListenAddress` line (or by ssh.socket) are found, and a ufw rule is checked again
  right before it's deleted, so a rule added meanwhile can't make it delete a different one.

### 2026.12.08.85
- **The firewall page and file copies no longer freeze the screen.** Reading the firewall (about ten sudo /
  systemctl / sshd commands) before Turn On, Add / Delete Rule, Defaults, Reset, iptables and Restore now happens
  in the background ("⏳ Reading the firewall…"), and the dialog opens when the answer is in. Browsing a remote
  host's folders and checking a copy before it starts work the same way. A slow or unreachable host, or a command
  that hangs, used to freeze the whole app for up to half a minute. The safety checks are unchanged.

### 2026.12.08.84 — more safety nets
After updating, run **🩺 Setup Doctor › 🔄 Rewrite All Job Files** once.

- **One-way mirrors have a deletion limit:** a mirror stops before deleting more than 1000 files in Path 2 in one
  run (an emptied or wrong Path 1 can't wipe the copy). Change it under Settings (0 = no limit); the job's alert
  says when it stopped.
- Two syncs that mirror against each other (A→B and B→A, or a mirror next to a two-way sync of the same folders)
  are refused — each run would delete what the other just copied.
- Prune-only and repository checks skip destinations that are switched off or append-only, and prune checks the
  destination drive is the right one.
- Syncs run by root's cron keep their logs, status and locks in root-owned folders (/var/log/backupmanager/sync,
  /var/lib/backupmanager/root-sync), and never write through a symlink as root.
- The debug report also hides IPv6 addresses, JSON-style passwords ("password": "…"), more kinds of domain names,
  and your SSH hosts' and monitors' single-word names.
- Database dumps made during a restore are kept in a private folder instead of readable by everyone in /tmp.
- Restore kit: timers that run backupmanager work before the app has been opened once on the new machine, and
  a new home folder name no longer changes look-alike paths (/home/alex vs /home/alexander).
- An older Textual is upgraded when this version needs a newer one.
- The every-minute uptime check keeps a compiled copy of the program (about a second of CPU less per minute).
- rclone's own package is checked against rclone's published checksums before it's installed.
- The "open automatically" block and the SSH-login block no longer both open backupmanager on one login.
- Deploying WireGuard with 🌍 Everything to your hosts asks you to confirm — it can make an internet-reached host
  unreachable.

### 2026.12.08.83 — no more silent failures
After updating, run **🩺 Setup Doctor › 🔄 Rewrite All Job Files** once.

- **Uptime monitor:** all checks now run at the same time with one time limit. When several things were down at
  once — exactly when you need the alert — checking them one by one ran past the time limit and nothing was saved
  or sent. A check that doesn't answer at all now counts as down.
- **Disk health:** a problem is only marked "reported" once the alert really went out (a network or Discord outage
  no longer swallows it), and it now also goes to email / ntfy / the other services.
- **Overdue backups:** "how long is too long" now comes from systemd itself, so every-N-days, weekdays-only,
  twice-a-month and monthly-on-the-10th schedules are judged right (before, some waited 33 days before warning).
  This also fixes "the most frequent schedule" when merging jobs on newer systemd versions.
- Repository-check, drill and AI-explain results no longer come from another job whose name starts the same.
- Recovery Scorecard: a sync copy now goes stale when the sync hasn't succeeded for longer than its schedule.
- Backrest plans: when restic reports unreadable files (the snapshot is still saved), old snapshots are now still
  cleaned up — before, the repository grew forever.
- Btrfs replication continues from the newest snapshot both machines have, instead of sending everything again
  after one failed run.
- Real-time syncs restart their watcher when a drive or mount comes back, so changes are seen again.
- Restoring a file or folder whose name has [ ] * ? in it works (it restored nothing and said OK).
- Switching Tar encryption off keeps the key, so older encrypted archives can still be restored.
- "Stop that job, then break the lock" never breaks the lock while the job is still running — it asks again.
- 🧹 Uninstall leaves rclone mount units you wrote yourself alone.
- Editing an uptime monitor keeps settings the form doesn't show (podman vs docker).
- Alerts no longer fail when text is cut in the middle of a non-English character, and sync alerts work for paths
  with quotes in them.
- A damaged backupmanager block in ~/.bashrc is left alone instead of cutting off everything after it.

### 2026.12.08.82 — safety fixes from a full review
After updating, run **🩺 Setup Doctor › 🔄 Rewrite All Job Files** once so your existing jobs get these fixes.

**Syncs**
- A one-way sync never creates its Path 1 any more. A mistyped or missing Path 1 used to be created empty, and the
  first mirror then deleted everything in Path 2. A new mirror with an empty Path 1 is refused too (use Copy mode).
- Overriding the "protected location" warning now counts only for the places you approved: a new protected place
  (like / or your home folder) asks again.
- Syncs run by root's cron now keep their pre-sync steps in a root-owned file. Before, a file your user could edit
  was run as root.

**Backups**
- A rest-server password no longer shows up in backup logs or Discord alerts.
- Borg retention can no longer delete another job's archives when job names start the same (home / home-media).
- Adding a Restic job with a name that's already taken is refused (it used to silently replace that job).
- Deleting a job now also removes its repository-check and restore-drill timers, pre-backup steps and limits
  (they go to ♻ Deleted Jobs with it). Before, the check kept running and a new job with the same name picked up
  the old job's steps and limits.
- Renaming a job keeps its extra destinations' snapshots under retention.
- Merging keeps each destination's login file, append-only and switched-off settings; splitting a destination off
  gives it its own tag and login. Bringing back a deleted job whose repository another job now uses is refused
  (✂️ Split instead).
- ♻ Deleted Jobs now also keeps a Backrest plan's root-only files.

**SSH & firewall**
- The SSH-hardening "new login" test always makes a really new connection, so a broken key login is caught even if
  your ssh config shares connections.
- The shared SSH connection socket moved out of /tmp into your private runtime folder.
- ufw: Turn On allows every port SSH listens on (and asks when it can't tell, instead of assuming 22); Defaults warns
  before blocking SSH; deleting a rule uses ufw's current numbering, so a rule added meanwhile can't shift it.

**fstab, config restore, restore kit**
- An fstab change is refused if /etc/fstab changed since the page read it (it would have undone that change).
- Config restore puts Backrest plans' password and login files back.
- The restore kit: renamed jobs, rest-server and S3/B2 logins, and every destination of a merged Backrest plan work;
  Tar jobs are no longer reported as restored when nothing was restored; every Kopia folder counts.
- Fixed: the Virtual Machines page crashed when offering read access to VM disk folders.

### 2026.12.08.81
- **Discord: "webhooks", not "channels".** backupmanager posts through Discord webhooks (no bot), and a webhook
  always posts to one channel, so the wording now says what it is: 🔔 Notifications › **💬 Discord Webhooks**.
  - The first webhook is the ⭐ **universal** one: every job sends to it unless it's switched off or given its own.
  - Per job (its editor, or 📋 Who Alerts Where): *Use the universal webhook* (the normal case), *Off* (no alerts
    for that job at all, whatever the global settings say), or *its own webhook* if you've added another one.
  - Nothing changes in how alerts are sent; existing settings stay as they are.

### 2026.12.08.80
- **🩺 Setup Doctor › 🔄 Rewrite All Job Files…** writes every job's script, timer, check, restore-drill timer and
  limits file again from its current settings. Use it after updating backupmanager so fixes reach the jobs you made
  earlier; it also removes leftovers (like merged Backrest plans' old check and drill timers). It was only on the
  Alerts page as 🔄 Apply to All Jobs Now, which now does the same, restore-drill timers and limits files included.

### 2026.12.08.79
- **Restore drills test every destination.** A job with several destinations (merged, made with "Also back up to", or a
  merged Backrest plan) used to drill only the first one. Now each switched-on destination restores its own sample of
  files and gets its own line in the log; an alert names the destination that failed. Destinations that receive
  *copies* of the first one's snapshots are tested too. To save downloads from paid cloud storage, untick "Test every
  destination" in 🧪 Restore Drill.
- **Merged Backrest plans: the repository check covers every destination**, each with its own password, login file,
  rclone config and flags (before: only the first).
- **Leftover check and drill timers of plans merged into another** are removed the next time the plan is installed
  (✏️ Edit › Save, or 🩺 Setup Doctor › 🔄 Rewrite All Job Files). Their drills would have failed ("No backrest job called …").
- The Recovery Scorecard counts the merged plan's own drill and check for every destination.

### 2026.12.08.78
- **Fixed: saving a backup job in its editor lost settings the editor doesn't show.** Editing a Restic, Borg, Kopia or
  Tar job rebuilt it from the form alone, dropping its Limits & Conditions (including 🔁 Always unlock), its alert
  channel, its snapshot tag, and its check and drill settings, and switching its timer back on. A job that had been
  renamed or merged also lost the tag that keeps its old snapshots under retention. Now only what the editor shows
  changes. If you edited a job recently, check those settings once.
- **🔓 Always unlock is now in the editors** of Restic jobs, Borg jobs and Backrest plans (it's still under
  ≡ Actions › 🔓 Unlock Repository too).

### 2026.12.08.77
- **📌 A `backupmanager` command.** backupmanager now has one installed place, `~/.local/bin/backupmanager.py`, with
  a `backupmanager` command next to it. It's the same place 🛰️ Manage Remote System already used on other computers.
  - The first time you start it from somewhere else (like Downloads), it offers to install itself there; also under
    Check for Updates › 📌 `backupmanager` Command….
  - If you keep starting a copy from somewhere else and it's newer, the installed one is brought up to date, so the
    command and 🚀 Open Automatically never open an old version.
  - 🚀 Open Automatically opens the installed copy.
  - 🧹 Uninstall (with "remove the program") also removes the command and the PATH line.
- **The automatic-start question waits 30 seconds** (it was 5 s). On remote hosts, "ask each time I log in" waits 30 s
  too (it was 10 s). Existing set-ups are updated the next time backupmanager starts.
- Fixed: updating backupmanager when it was started through the `backupmanager` command replaced the command (a link)
  instead of the program.

### 2026.12.08.76
- **Recovery Scorecard (3-2-1) counted too few copies:**
  - A merged Backrest plan now counts every destination, not only the first one. Each destination's own drills and checks count.
  - A folder inside a backed-up folder (for example a synced photo library inside a backed-up app folder) now also counts that backup, with its history and drills, unless the backup excludes it. Before, such folders showed "only mirrored (no history)" and "never proven restorable".
  - The details view says "as part of …" for copies that come from a parent folder.

### 2026.12.08.75
- **The debug report now says why backups and syncs failed.**
  - Each backup job: how its newest run went, when it last succeeded, and how many of its recent runs worked or failed. If an older run failed, that run's log is shown too, not only the newest one.
  - New sync section: each sync's newest result, its last success, and the error lines from its last failed or skipped run (from the daily sync logs).
  - Failed services: the end of their systemd journal.
- Fixed: the report could show another job's log when one job's name starts with another's (`photos` and `photos-cloud`).

### 2026.12.08.74
- **Merging jobs keeps "Always unlock".** If either job had 🔁 Always unlock on, the merged job has it too (the merge summary says so). Before, only the kept job's setting survived.
- **Always unlock now reaches every destination:** restic destinations that get *copies* of the first one's snapshots are unlocked before the copy, and merged Backrest plans unlock each repository just before backing it up (before, only the first).
- **🔓 Unlock now on a merged Backrest plan** unlocks all of its repositories, and the "is it busy?" check looks at all of them.
- Backrest plans pick up the change after 🔄 Apply to All Jobs Now; restic jobs update on their own.

### 2026.12.08.73

- **You choose where database dumps go.** 🔍 Detect databases now asks, for each database you tick, which
  folder its dumps go to (a suggestion is filled in; 📂 Browse picks any folder). Adding a dump by hand
  (Postgres / MySQL, SQLite, MongoDB, Redis) no longer insists on a folder inside the job.
- **If the job doesn't back that folder up, you're asked:** ➕ add it to the folders the job backs up
  (recommended — the folder and its .sync marker are made, the job's script is updated, and inside an editor
  it shows up in the folder list), keep it outside (the dumps are made but not backed up by this job), or
  choose another folder. Excluded folders don't count as backed up.

### 2026.12.08.72

- **Choose where a backup goes — no typing.** New **📍 Choose…** next to the repository in the Restic, Borg,
  Kopia and tar job editors and in 🗂️ Add Destination: pick a repository you already use (its password comes
  along), a folder on this computer / a second disk / a USB drive (a `restic-<job>` folder is made inside it
  unless it's empty), a cloud remote (browse its folders) or an SSH server. Typing still works.
- **One Restic job, several places from the start:** a new job has **Also back up to** (➕ Add Another
  Destination) — the same folders go to each place on every run, each with its own history.
- **.sync markers, per job.** **🧷 .sync Markers of the Job…** on the Restic, Borg, Kopia, tar, rclone sync and
  rsync pages (and Enter on a job, and 📋 All My Backups) shows every folder the job needs a marker in and
  makes a missing one or re-establishes a lost one — only after you tick that you've checked the folder holds
  the files you want (it shows how many items are in it, warns when it's empty, when a drive looks unplugged,
  and when a one-way mirror would delete what's missing).
- **Saving a job whose folder has no marker now says so right away** and offers the same dialog.
- **The 🩺 Setup Doctor now finds missing / lost / replaced .sync markers** (those jobs don't run) and opens
  the dialog to fix them.

### 2026.12.08.71

- **🔍 Detect Databases is more accurate.** Backing up a folder of compose / .env files no longer counts as
  backing up the databases they define: those are listed as "only its compose / .env files are in this
  backup, not its data" and aren't ticked. Ticked now: a database whose own data folder is in the backup, or
  whose app's other data is (e.g. Immich's photos — dump its database so the two match). Your excludes count
  too (Backrest's container paths included): an excluded database folder isn't reported as "live database
  files in this backup".

### 2026.12.08.70

- **Fix: 📅 Schedule crashed** (`TypeError: '<' not supported between instances of 'dict' and 'dict'`) when two
  jobs start at exactly the same time — e.g. a Backrest plan and the nightly config backup both at 02:00. Runs
  at the same moment are now simply listed together.

### 2026.12.08.69

- **Installing a plugin's tools no longer fails because of one broken package source.** Before, `apt-get
  update` ran before every install, and if any one of your package sources was broken (a third-party
  repository with an expired key or a dead address), it stopped right there and never installed anything. Now:
  - the package lists are only refreshed when they're more than a day old (a refresh by apt, nala or your
    system's daily job counts);
  - if refreshing fails, you're told which source is broken and the install goes ahead anyway;
  - if an install fails on lists that weren't refreshed, they're refreshed and it's tried once more.
  The same applies to 🔄 Tool Updates and the first-run setup. (Thanks for the report!)

### 2026.12.08.68

- **Alerts moved to ⚙️ System:** **🔔 Alerts & Notifications** (Discord channels, who alerts where, email,
  ntfy…) is now at the top of ⚙️ System, next to **🚨 OS Error Alerts** — all alert settings in one place.
  (It was under 🛟 Backups.)

### 2026.12.08.67

- **Fix: ✏️ Rename crashed** (`KeyError: 'name'`) when you had any sync job — sync jobs are known by their id,
  and the "is this name already taken?" check didn't expect that. The same check also crashed ✂️ splitting a
  destination off a Restic job and the quick "back up my files" setup; the recovery guide could crash on a sync
  job with a pre-sync step. All fixed; a new name is now also checked against sync job names.

### 2026.12.08.66

- Behind the scenes: the units installed as root — migrated Backrest plans with their checks and restore
  drills, replication, snapshot schedules and the daily disk health check — are now checked by
  `systemd-analyze verify` in the tests as well (nothing is installed or run as root to do it).

### 2026.12.08.65

- Behind the scenes: every kind of systemd unit backupmanager writes (backups, syncs, OS alerts, config
  backups) is now checked by systemd's own `systemd-analyze verify` in the tests, and the tests run with fixed
  Textual / pytest versions, so a new release of those can't break them unnoticed.

### 2026.12.08.64

- **Alerts are set up in one place: named Discord channels.** 🔔 Notifications › **💬 Discord Channels** —
  add each Discord channel you want alerts in (its webhook) under a short name such as `backups` or `urgent`;
  one is the ⭐ default. **📋 Who Alerts Where** lists every job (syncs, backups, Backrest plans, config
  backups, OS alerts): *use the default*, *off*, or its own channel — and whether it also goes to email / ntfy /
  Apprise. Each job's editor has the same two settings. Gone: the webhook box in Global Sync Settings, the
  per-job URL boxes, and the "override" and "clear" options.
- Webhook addresses are no longer written into the scripts: they're kept in private files
  (`~/.config/backupmanager/discord-channels/`) that the scripts read when they run, so changing the default
  or a channel's address works at once. Your old webhooks move over by themselves (the global one becomes
  `#main`, a job's own one becomes a channel named after the job) and your scripts are rewritten once.
- **Sync jobs can now alert email / ntfy / Gotify / Apprise too**, not only Discord (root cron syncs: Discord only).
- **SSH › Sessions & Remote Systems:** the *Connect to Selected Host* button is gone (press Enter on a host),
  and ➕ Add Host moved into ≡ Actions.

### 2026.12.08.63

- **SSH: ➕ Add Host moved to ≡ Actions.** The 🔑 Hosts & Keys page no longer shows it as a separate button;
  open ≡ Actions › ➕ Add Host… (or press Enter on an empty hosts list). The Sessions tab keeps its button.

### 2026.12.07.62

- **Merged Backrest plans: one alert that covers every destination.** When several Backrest plans were merged
  into one job, the alert only described the job it was merged into. Now each run sends one message that lists
  every destination with its result: ✅ the snapshot saved and how much was added, ❌ failed with the reason,
  ⏸ switched off. The title says how many failed, e.g. "Backup failed for 1 of 4 destinations". A failed
  retention or weekly prune shows up as a warning on that destination's line. Plan scripts written by older
  versions are rewritten the next time backupmanager starts with sudo ready (or with 🩺 Setup Doctor › Rewrite).
- **`h` takes you back to the home page** from anywhere (not while a dialog is open or you're typing in a box).

### 2026.12.07.61

- **🗂 Changed Files: every file backupmanager changes can be put back.** Before backupmanager changes one of your
  files (/etc/fstab, rclone.conf, your crontab, a shell start-up file, a job's script or systemd unit) it now keeps:
  - **the original**, as it was before backupmanager ever touched it, right next to the file as
    `<name>.old-<date-time>`. Kept **forever** by default, so you can always put your computer back the way it was.
  - **a copy of each version** in a separate folder (`~/.config/backupmanager/file-history`). Kept **30 days** by
    default and included in the 💾 Config Backup.
  
  The new page **🛟 Backups › 🗂 Changed Files** lists the files. Enter on one to look at it, compare a version
  with the file now, put a version back, save a copy now or delete copies. **Putting one back first shows the
  differences and what would break.** For example, if a mount uses a renamed rclone remote, putting back the old
  rclone.conf would break the mount, and it tells you so. Files changed in the same step can go back together, and
  the current version is saved first, so a put-back can be undone too. **⚙ Keep Settings** chooses how long each is
  kept (or not at all, with clear warnings — keeping both is strongly recommended). A small daily timer deletes old
  copies; it never touches the originals.
- **♻ Deleted Jobs is still there** (🛟 Backups › ♻ Deleted Jobs: Restore, or ♻ Restore Deleted… on each job
  page). The two pages now link to each other.
- **SSH: one ➕ Add Host… button.** Type the address (IP or name, user, port, key file with 📂 Browse) or scan your
  network. When you type the address, you choose: set up the key login now (asks the host's password once), *my key
  already works* (it just tests it), or only add it to the list. The button now stays on the page instead of hiding
  in ≡ Actions. Enter on an empty hosts list offers to add one, and Enter on a key gives that key's actions.
  Pressing the tab you're already on refreshes it and says so.

### 2026.12.07.60

- **Fixed crashes in several dialogs.** Changing a dropdown in *Find SSH Hosts on Your Network*, the sync job
  dialog or the copy dialog closed the app, and so did 📂 Browse… for the SSH key file when setting up an SFTP
  remote. Both came from 2026.12.07.56 and are fixed; a new test covers them.

### 2026.12.07.59

- **WireGuard is now a module too.** The WireGuard pages (tunnels, devices, deploy, routing) moved out of
  `backupmanager.py` into `modules/wireguard.py`, about 75 KB. It's downloaded only when you use WireGuard and is
  checked against this version's fingerprint, like the other modules.
  - **After updating:** if you use WireGuard, its page shows **📦 Install the WireGuard VPN module** once. Your
    tunnels keep running either way: they're plain wg-quick configs and never needed backupmanager.
  - The recovery sheet still lists your tunnels without the module.

### 2026.12.07.58

- **The app opens about five times faster.** It used to build all of its ~58 pages (almost 1,000 buttons, tables
  and boxes) before showing anything, about 2.8 seconds. Now it builds only the page you see, in about half a second.
  Every other page is built the first time you open it, which takes a fraction of a second, and stays built after
  that. Nothing else changes: the Ctrl+P palette still finds every button, and ≡ Actions menus are there from the
  start.
  - If a page ever looks wrong, start backupmanager with `BM_EAGER=1 ./backupmanager.py` to build every page at
    start-up as before, and please report it (🐞 Debug report).

### 2026.12.07.57

- **A smaller main file: the practice lab and the recovery rehearsal are now a module.** About 3,700 lines (240 KB)
  moved out of `backupmanager.py` into `modules/vmlab.py`. It's downloaded only when you turn on 🧪 Practice Lab or
  🚑 Recovery Rehearsal, and it runs only if its fingerprint matches the one this version expects, like the Docker and
  Podman modules. So the file you copy to a rescue machine carries only what a rescue needs.
  - **After updating:** if you use either of them, their page shows **📦 Install the … module**. One press
    downloads it, and from then on it's updated together with backupmanager. Nothing you set up changes.
  - The practice lab copies the module to lab-main for you (🖥 Open lab-main).
  - Turning off one of the two leaves the module in place while the other one still uses it.
- **For developers:** `src/PARTS` can now list `@module <name>` sections. `tools/build.py` builds those pieces into
  `modules/<name>.py` and keeps every module's fingerprint in `MODULE_INDEX` up to date by itself (the hand-written
  Docker and Podman modules too). `--split` and `--check` cover the modules as well.

### 2026.12.07.56

- **New remotes: pick the SSH host from a list.** When you add an SFTP remote, the form now starts with a list of
  the hosts you already set up on the SSH page (and in `~/.ssh/config`). Picking one fills in host, user, port and
  key file; you can still type them yourself.
- **Key files: a sensible default and a 📂 Browse… button.** `key_file` starts as `~/.ssh/id_ed25519` (or whichever
  key you have), and every key-file box can browse for the file, starting in your `~/.ssh` folder.
- **One question at a time after a new remote.** First "Add an encrypted folder on it too?" (with a clear
  **✖ No — keep it plain**), then "Look for existing backups?". They used to pop up on top of each other.
- **📂 Browse Selected Remote…** on *Remotes & Discovery* shows a remote's folders and files, with sizes.
- **🧪 Test it** now shows files as well as folders, and says plainly when a remote is simply empty.
- **🧪 Practice lab:**
  - The SSH exercise now uses both ways: type lab-nas in yourself, and find lab-cloud with **🔍 Scan Network**. One
    host gets its rclone remote from the question right after the key setup; the other is made by hand in the
    rclone exercise.
  - The rclone steps match what you see: which question comes first after **Create**, what to pick, and what
    **🧪 Test it** should show. Remote 3 says clearly that its name is `lab-local`.
  - The guide panel on the right scrolls sideways in a narrow terminal, its buttons are on two rows so none are cut
    off, **⇔ Wider** makes it wider and **📖 Read in full** opens the whole exercise in a large window.
  - Closed the instructions window by mistake? *Practice Lab › 🪟 Re-open the Instructions Window* opens it again.

### 2026.12.07.55

- **🧪 The lab builds much faster.**
  - **Each package is downloaded once.** lab-cloud now runs a package cache (apt-cacher-ng) and is built first;
    lab-main, lab-nas and lab-desktop fetch their packages through it, so the first VM downloads a package from
    Ubuntu and the others get it over the lab network. If the cache isn't there, they download directly as before.
  - **Less installed up front**: Docker, Borg, Syncthing and Apprise are installed by the exercise that uses them
    (backupmanager offers it on the page; the steps say so), so the VMs are ready sooner.

### 2026.12.07.54

- **Fixed: 🧪 ▶ Build / Start It showed the list of exercises instead of building.** Chosen from ≡ Actions, a
  button whose name has "start" in it was taken for one that works on the selected row, so it first asked "which
  one?" — and on the lab page the rows are the exercises. The lab's buttons never ask that now, and ▶ Build / Start
  It and 🖥 Open lab-main sit on the page itself. Same fix for other whole-page buttons that were wrongly asking:
  ▶ Start Checking and 🌐 Status Web Page (uptime), ⏹ Stop (Find a File, Excludes) and 🔎 Restore a File.

### 2026.12.07.53

- **🧪 ▶ Build / Start It does what it says.**
  - A lab that's already built is just started.
  - A lab that isn't built yet first opens the lab form, so you choose where the VMs' disks go every time; then it
    builds straight away. Before, it rebuilt from the scripts made last time, so it reused that place without asking.
  - Afterwards it asks whether to open lab-main and the exercises, instead of opening the instructions window by
    itself.

### 2026.12.07.52

- **🧪 Lab VMs have a screen in virt-manager.** They used to have only a serial console, so virt-manager showed a
  blank window ("no graphical console"). New labs get a small local-only display (VNC on 127.0.0.1): double-click a
  VM to see its text login (user lab). The serial console (`virsh console lab-main`) still works. A lab built
  earlier keeps working as it is.

### 2026.12.07.51

- **🧪 Lab & 🚑 rehearsal: where the VMs' disks go is asked every time.** Nothing is pre-picked — not the last
  place, not the first ZFS pool. Choose a ZFS pool (zvols), a Btrfs file system or a folder; the lab form shows
  where it was last time. If a lab already exists in another place, it warns first: the old VMs and disks stay
  there and lab-down.sh would no longer find them, so remove the lab before moving it.

### 2026.12.07.50

- **🧪 Lab: you can see what the first boot is doing.** While lab-up.sh waits for the VMs, it now says every 30
  seconds where each one is — booting, has its address, up and installing (with the line it's on) — instead of
  sitting silently. If a VM can't reach the internet (so it can't install anything — usually Docker's firewall
  blocking the lab network), it says so with the commands to check and a fix to read first; it changes no firewall
  rule itself. A VM that isn't running, finishes with errors, or isn't ready after 25 minutes is reported with what
  to look at, instead of "ready".

### 2026.12.07.49

- **🧪 Lab: a slow image download no longer takes forever.** The ~600 MB base image download now resumes where it
  stopped (Ctrl+C is safe — run lab-up.sh again), drops a transfer that crawls below 50 KB/s for a minute and
  starts it again, and falls back to IPv4 (a broken IPv6 route is the usual cause of "days remaining"). If it still
  stalls, it prints the link to download it yourself and `LAB_IMAGE=/path/to/file ./lab-up.sh` uses that file.

### 2026.12.07.48

- **🖥 Virtual Machines page** (a plugin; 🐳 Containers & VMs in the menu, and in 🚀 Guided Setup when libvirt is
  installed). Every libvirt / KVM VM with its state, disks and size, and whether a backup really protects it:
  ✅ protected · ⚠️ half (frozen but the disks aren't in the job, the job can't read root-only disks, or a disk is a
  zvol / LVM volume) · ❗ not backed up.
  - **🛡 Back it up**: pick a job or a new Restic job just for VMs, and how to keep the VM still (live snapshot,
    pause or shutdown). The disk folders, the definition folder and the step are added together, and the job's
    editor opens to check and Save. Root-only disks: it offers a read-only permission for you (an ACL, shown first)
    — or skip it. zvol / LVM disks get pointed to ZFS snapshots + replication instead.
  - **♻️ Restore it**: writes a plain script that gets the disks and definition out of the backup (Restic jobs do
    this themselves), keeps the current disks as `.before-restore`, puts the restored ones in place, re-creates the
    VM and starts it — asking before every step. It never deletes anything and doesn't need backupmanager.
  - Unprotected VMs show on the 🛟 Recovery Scorecard (with 🛡 Back up this VM), and the recovery runbook points to
    the restore script. Demo mode has three VMs (one protected, one not, one on a zvol), and a screenshot.

### 2026.12.07.47

- **🧪 A lab for beginners.**
  - **Every exercise starts with a short "what is this and why"** in plain words — what a remote, a key, a pool, a
    snapshot, a dump or an append-only server is — in the pop-up, the guide panel, the instructions window and
    README-LAB.md.
  - **Exercise 3 (rclone) rewritten**: what a remote is, then each of the three remotes as numbered steps with the
    exact name, type and the only fields to fill in (everything else stays empty), what the encryption step makes,
    and how to check it worked.
  - **One simple password for the whole lab**: `backuplab123` — user lab on every VM, MinIO, and everything the app
    would otherwise generate inside the lab (repository passwords, encryption, the restic server, the status page).
    The VMs are reachable only from your computer, and the lab is never for real data. Outside the lab, passwords
    are still strong and random. A lab you built earlier keeps its password (in `lab-password`).
  - The folders the exercises use (~/cloud-sim, ~/Documents, ~/shared) are made when the lab is built, so no step
    needs a shell just for `mkdir`.

### 2026.12.06.46

- **🚀 Guided setup**: the first start asks what this computer is for, in plain words and grouped (📦 Back up,
  ☁️ Cloud & sync, 💽 Storage, 🌐 Network & remote, 🐳 Containers, 🚦 Monitoring, 🧪 Learn & test). Things it finds
  here are ✔ ticked with the reason — restic or Docker installed, a ZFS pool, a mounted Btrfs, SSH hosts you've used,
  jobs you already have. Only what you pick goes in the menu. Run it again any time: *🧩 Plugins › 🚀 Guided Setup…*.
  If nothing backup-related is found, Restic is pre-ticked, and picking it leads into the 3-question first backup.
- **Found later, offered once**: when a program appears after setup (you install Docker, Syncthing, libvirt…), the
  next start offers its pages — once, never nagging.
- **More plugins**: the practice lab, recovery rehearsal, uptime monitor (with status page and AI), OS error alerts,
  Syncthing and own servers / replication can now be switched off too. The core (All My Backups, Restore,
  Scorecard, Notifications, Logs, Doctor, Debug, Updates) always stays. Existing setups keep every page they had.

### 2026.12.06.45

- **Readable source**: the code is now also kept in `src/` — about 80 files by topic (each feature, each group of
  screens), joined by `tools/build.py` into the same single `backupmanager.py` as before. Nothing changes for
  using or installing it; CI checks that the two always match. See *Working on the code*.

### 2026.12.06.44

- **🎬 Demo mode**: `./backupmanager.py --demo` opens a made-up home server — restic jobs with several destinations,
  a merged Backrest plan, borg, syncs, mounts, ZFS, containers with one down, a recovery-rehearsal report — in a
  throw-away home folder. Every outside command gets a canned answer, so nothing on your computer is read or
  changed: click anything. `./backupmanager.py --screenshots [folder]` saves a picture (SVG) of 18 main pages,
  plus the status web page as HTML. On GitHub they're refreshed on every push (the `screenshots` branch).

### 2026.12.06.43

- **🖥 Virtual machines, backed up consistently** (≡ Actions › Pre-backup Steps › 🖥 Back up a virtual machine): a
  running VM's disk changes while it's copied, and the copy may not boot. Before the backup the VM is made still —
  📸 **live snapshot** (keeps running on an overlay while the backup reads the frozen disks; file systems quiesced
  when the guest agent runs; merged back afterwards with `virsh blockcommit`), ⏸ **paused**, or ⏹ **shut down** — and
  the backup script undoes it when it ends, also after a failure. Its definition (XML) is saved too. The form says if
  the disks aren't in the job's folders yet, or can only be read by root.
- **🧾 Recovery Runbook** (🛟 Recovery Scorecard; was the disaster-recovery sheet): the steps to get everything back
  on a new computer, in order — now with every destination of merged Backrest plans, container stacks and how to
  load their database dumps, VMs and how to re-create them, your last rehearsals, and what a full restore costs and
  takes. Still no passwords.
- **✉️ Emergency Access Kit**: a page for someone you trust — the program to install, where each copy is, and the
  exact commands to get your files back. Passwords only if you choose (with a clear warning: print, seal, delete
  the file); otherwise it says where they are.
- **💰 Costs & Restore Times**: per destination, what storing it costs a month, what downloading all of it would
  cost, and how long a full restore takes at your download speed — approximate list prices (B2, S3, Wasabi, Azure,
  Google Cloud; fixed plans and your own disks are free), all adjustable.
- **Command line**: `backupmanager.py status | list | run NAME [--wait] | doctor | runbook | costs` (`--json` where it
  makes sense; `doctor` and `status` exit 1 when something's wrong) — for scripts, cron and quick checks over ssh.
- **🔤 Plain symbols** (🎨 Theme): every emoji drawn with plain characters of exactly the same width — for terminals
  that draw emoji crooked, shifted or notched, and for screen readers. Also: `BM_PLAIN=1`.

### 2026.12.06.42

- **Merged Backrest plans: 📜 Snapshots, ♻️ Restore, 🔍 Compare and 🔎 Find a File now ask which destination** —
  before, they only ever opened the first one (so a merged plan looked as if it only backed up there). Find a File
  searches every destination.
- **Excludes on destinations that read the real folders**: an exclude written as a relative pattern naming a
  container folder (`immich/core/database`) matched nothing once the destination read the real folders — so that
  folder (e.g. Immich's live database) was backed up after all. It now becomes the real folder. 🩺 Setup Doctor flags
  a Backrest plan whose installed script is older than what this version writes, with a one-click rewrite.
- **Setup Doctor no longer says rclone remotes "don't exist any more"** when they do (newer rclone lists them as
  `name:` — the colon made every remote look missing).
- **Debug report**: for each job's last run it now shows every line that tells what happened in the whole run
  (each destination, saved snapshots, errors, retention, prune), then the last lines — progress-bar lines left out.
  restic's version shows correctly.

### 2026.12.06.41

- **🐞 debug.log is now safe to send as it is** — personal details (user name, home folder, host name, IP addresses,
  domains…) are taken out as each line is written, like in the debug report. And it's readable: the status checks
  that run every few seconds (running backups, container checks) are written once per 10 minutes with how often
  they ran, instead of filling the file; failed commands are always written.

### 2026.12.06.40

- **No more notched buttons in the top bar.** The cause: the top bar's boxes share the same terminal lines, and a
  few characters are measured differently by this program and by many terminals — ☰ (a newer Unicode made it wide)
  and symbols turned into emoji by U+FE0F (🖥️ ℹ️ ⚠️ ⚙️ ☁️). Each one shifted the rest of its line by a cell, so the
  boxes' middle rows stuck out on one side and left a notch on the other. The top bar now only uses characters
  that measure the same everywhere: ≡ Menu, 💻 LOCAL / 📡 REMOTE, ❗ warnings, 📘 About, and page names without
  U+FE0F (a test keeps it that way). ☰ Actions buttons are ≡ Actions too.

### 2026.12.06.39

- **🔑 Restore from scratch** (🚑 Recovery Rehearsal, a third choice next to Light and Full): the real disaster test —
  **you** restore, inside the VM, with nothing but your repository passwords (from your password sheet), as you would
  on a new computer. The VM still never gets your cloud or ssh logins: this computer opens a **read-only gateway** to
  your real repositories — rclone serves each one (`--append-only`) on localhost with the job's own settings, and a
  proxy in front of it lets only reads through (anything that would add, change or delete is refused and counted).
  An ssh tunnel on this computer's own connection to the VM brings it in as `rest:http://127.0.0.1:8900/` — no
  firewall change. You're logged in with a guide; `sudo dr-restore` asks for each password and restores (or do it by
  hand with restic — the guide shows the commands). Log out, and everything is started and checked. The report adds:
  did the password open it, how long it took, how much was read, and how many attempts to change a repository were
  refused. Works for restic repositories on rclone remotes, B2, S3, Azure, Google Cloud, SFTP, REST servers and local
  disks, and Backrest plans; borg and kopia jobs are restored by this computer as in Light. `./rehearse.sh check`
  re-runs the checks after you've done more by hand.

### 2026.12.06.38

- **💽 You choose where VMs' disks go** (🚑 Recovery Rehearsal and 🧪 Practice Lab): a **ZFS pool** — a zvol per
  disk: thin (`-s`), `volblocksize=16K`, `compression=lz4`, `volmode=dev` (this computer never scans what's inside the
  VM's disk), `primarycache=metadata` (the VM caches its own data); removing a VM is a `zfs destroy`, and the lab's
  snapshots become ZFS snapshots — a **Btrfs** file system (a subvolume of its own, copy-on-write off for the disks),
  libvirt's usual folder, or a folder you name. Detected pools and Btrfs file systems are offered first, with their
  free space; a folder libvirt's own user can't get into is caught before anything is built.
- **📦 Full restore rehearsal**: besides the light one (big folders read-only from the backup), the rehearsal can
  really restore everything — onto a data disk of its own (zvol or a thin file), restored on this computer, handed to
  the VM and put in place with bind mounts, so there's no second copy. It shows the space needed against what's free
  where the disks go (and in /var/tmp for a light one), checks again before it runs, and warns: the whole restore point
  is read (cloud providers may charge for downloads), a full copy of your data sits there until 🧹 End It; not
  enough space needs "I agree". Backups are only read (restic `--no-lock`, borg `--bypass-lock`) and the VM never
  gets repository passwords or cloud logins.
- **🐞 Debug Report & Debug Mode** has its own page under ⚙️ System, with the steps (also still on 🩺 Setup Doctor).

### 2026.12.06.37

- **🚑 Disaster Recovery Rehearsal** (🛟 Backups): proves you could get running again from your backups, in a
  throw-away VM that can't reach your network.
  - **Plan**: pick backups (restic, Backrest plans, borg, kopia — the newest restore point of each). Every folder gets
    a suggestion: **copy** into the VM (configs, compose files, app data), **share read-only** straight from the
    backup (big folders like movies and photos — nothing copied, and it proves they're really in the backup), or
    **leave out**. A big folder is shared whole unless a container stack or database files are inside it.
    **Sync jobs**: their copy (a local folder or an rclone remote) can stand in for the source, read-only; the report
    says plainly that a sync isn't a backup. Stacks this computer runs whose compose file isn't in any backup are
    flagged (and can be started from this computer's file, marked as such).
  - **Run**: Ubuntu + Docker is installed while the VM can still reach the internet — before anything of yours is in
    it. The chosen folders are restored on this computer, copied in, container images copied from this computer (the
    versions you run). Then the VM moves to a network with no route anywhere (only this computer reaches it), which
    is checked before anything starts; big folders appear read-only (virtiofs) with a throw-away writable layer.
  - **Inside**: every restored backup job, sync and timer is switched off (backupmanager settings, systemd user
    units, rclone's settings renamed); backup / sync / update containers (rclone, Syncthing, Duplicati, watchtower…)
    aren't started; database dumps (🗄️ pre-steps) are loaded into fresh databases; every stack is started and checked
    (containers running / healthy, tables per database, web pages answering).
  - **Immich**: database restored from Immich's own dump with its documented steps; **OAuth switched off and password
    login on** (its login server is out of reach); the admin password reset for you; every photo and video in its
    database checked for its file. Machine learning optional (off: small).
  - **Recovery report**: what came back, time to recover per step, network check, images, databases, missing files,
    and the `ssh -L` line to open each app from your desktop. **🖥 Log in** to look around, **🧹 End it** to remove
    the VM and the restored copies. **🗓 Monthly** (unattended, needs password-less sudo): runs, removes, reports.
  - Plain scripts in its folder (`rehearse.sh all | ssh | report | down`). Needs libvirt/KVM, virtiofsd, rsync;
    shares from restic / borg / kopia need `user_allow_other` in /etc/fuse.conf (asked first, with what it means).

### 2026.12.06.36

- **🔌 The status page never steps on another service**: its settings list every TCP port in use on this computer
  (with the program, from `ss`) and every port a container publishes — stopped containers too, since they take the
  port when they start. It suggests a free port that also isn't the usual port of a popular app (n8n 5678, Uptime
  Kuma 3001, Home Assistant 8123, Portainer, Grafana, Ollama, Backrest…). You can type your own; a taken one is
  refused with what holds it and a free alternative.
- **🧐 Unusual-backup alerts** (on by default; 🔔 Notifications): each restic run (borg best effort) is compared with
  that job's earlier runs — far more changed files, far more data added, or far fewer files than usual (ransomware,
  mass deletion, a missing drive) sends an alert right after the run, and shows in the health report and status page.
  "Far more" = 5× the usual by default, adjustable. Lab: 💥 › 🔒 Ransomware strikes /tank/data.
- **🤖 AI assistant — opt-in** (🩺 Setup Doctor › 🤖 AI Assistant): Ollama on your own hardware (nothing leaves your
  network), Claude (API key), or anything OpenAI-compatible (OpenAI, OpenRouter, LM Studio, llama.cpp, vLLM). It reads a
  job's newest log, a monitor's state and logs, or the health report — with personal details replaced, as in the
  debug report — and explains what's wrong and what to check. **It never runs or changes anything.** Before anything
  goes to a cloud AI you see exactly what's sent (can be switched off). Ask from: 📋 All My Backups › Enter on a job ›
  🤖 Explain its last run · 🚦 Uptime Monitor › Enter on a monitor · 📄 Health Report. Optional: an AI explanation as a
  second alert when a backup fails or a monitor goes down, and an AI "what needs attention first" on top of the
  weekly summary.
- **🔧 Actions for n8n & co — opt-in** (🌐 Status Web Page): `POST /api/action` with its own token (the page password
  can't do it): make / send the health report, check a monitor, start one of the backups you ticked. Nothing else —
  no commands, settings or deleting. A backup at most every 2 minutes; every action goes to 📜 Activity.

### 2026.12.06.35

- **✅ What's Checked** (🚦 Uptime Monitor): one list of everything the health checks look at — every container,
  VM, service, host and web page (plus containers / VMs found here that aren't watched yet: tick to watch), and
  every backup job. Untick to pause a monitor, or to leave a backup job out of overdue alerts, the health report and
  the status page. Quick choices: everything on, pause every monitor (maintenance), everything off.
- **📄 Health Report**: monitors (status, for how long, uptime), backups (last success, overdue, size) and space at
  the destinations in one text — show it, save it, send it now. The weekly summary now covers the monitors too.
- **🌐 Status Web Page — opt-in, off by default**: a read-only page like Uptime Kuma's status page, refreshing
  itself, plus JSON at `/api/status` for n8n, Home Assistant, Homepage, Grafana. Always password-protected
  (Basic or Bearer); "only this computer" by default (`ssh -L 8787:localhost:8787 server` to see it from your
  desktop); opening it to the network asks first and explains the risk. Addresses and URLs hidden unless you choose
  to show them. Your firewall isn't changed. Runs as a user service (`backupmanager-status`).
- **🪝 Webhook channel** (🔔 Notifications): every alert — failed backups, monitors down / back, overdue jobs,
  reports — is POSTed as JSON (title, text, ok, status, source, host, time) to an n8n / Home Assistant / Node-RED /
  Zapier / Make webhook.

### 2026.12.06.34

- **🐞 Debug report** (🩺 Setup Doctor › 🐞 Debug Report / Debug Mode…): one text file to send when something goes
  wrong — versions, every job with its destinations, switches, merged plans, tags and folder mappings, the state
  of each timer, the settings part of each job's script (e.g. which destinations a merged plan's script really
  knows), the end of each job's last log (Backrest plans' too, with sudo), Setup Doctor's findings, why jobs
  weren't merged, recent activity and the debug log. **Personal details are replaced before it's written**: your
  user name, home folder and host name, IP addresses, domains, bucket and rclone remote names, e-mail addresses,
  logins in addresses, webhooks and anything that looks like a password, token or key — with consistent
  placeholders (<ip-1>, <bucket-1>…), so it still shows what's the same and what's different. Add your own words to
  hide. Password and key files are never read; you see the report before you send it; only you can read the file.
- **🐞 Debug mode**: while it's on, every command the app runs is noted (with its result) in debug.log, which the
  report includes — turn it on, do what goes wrong, make the report.

### 2026.12.06.33

- **🚦 Uptime Monitor** (⚙️ System, first): Uptime-Kuma-style watching, built in. Containers (Docker / Podman —
  running and not "unhealthy"), VMs (libvirt), systemd services, hosts (ping), ports (host:port) and web pages
  (OK status codes, optionally a word that must be on the page; self-signed HTTPS allowed). Checked every minute
  by a background timer; **you choose how long something may be down before you're alerted** (restarts and updates
  stay quiet), get a reminder every N hours while it stays down and a 🟢 "back after 42 min" when it recovers —
  through 🔔 Notifications (Discord, ntfy, Gotify, email, Apprise). The page shows each one's state, how long, 24-hour
  uptime and response time; 🔍 Find Containers & VMs watches them all in one go; ⏸ Pause one during maintenance.
- The practice lab's failure exercise now watches MinIO's web page and the lab database container, and shows the
  alerts arrive when 💥 takes them down.

### 2026.12.06.32

- **✏️ Rename a job** — restic, borg, kopia, tar, migrated Backrest plans, Proxmox Backup Server jobs and
  replications (Enter on the job, on its page or in 📋 All My Backups). The new name goes to its script, timer,
  logs (the old ones move with it), password file, pre-backup steps and checks / drills. Its backups stay where
  they are with their whole history: the snapshots / archives stay filed under the old tag or prefix, so retention
  keeps working on all of them and nothing is uploaded again. A Backrest plan just gets a new name shown (its
  files and tags are Backrest's). It waits if the job is running.

### 2026.12.06.31

- **"Run on this schedule (timer on)" is in the add / edit forms** of restic jobs and Backrest plans — the schedule
  is when a job should run; the timer is the systemd unit that actually starts it then. Untick it to pause a job
  (it runs only when started by hand) without losing its schedule. 📋 All My Backups shows "⏸ timer off".
- **Fixed: merging could leave the merged job's timer off** — it kept the timer setting of the job that stayed, so
  if that one had been paused (e.g. one of the duplicates), the merged job stopped running on schedule. Now the
  merged job runs on schedule if any of the merged ones did.
- **🩺 Setup Doctor tells the two cases apart**: a timer you switched off is ℹ️ "runs only when started by hand";
  a job that's scheduled but whose timer isn't on is ⚠️ "scheduled, but it won't actually run then". Its fix
  ("Turn the timer on") is now remembered, so saving the job later keeps it on. A Backrest plan's timer that's
  switched off is now really off after saving, too.
- Fixed: the live log could crash the app when a dialog was open the moment new log lines arrived.

### 2026.12.06.30

- **The lab follows the menu by itself.** Every lab step that points at a page now looks up where that page is
  in today's menu (e.g. "🧰 Backup Tools › Restic"), in the pop-ups, the guide panel, the instructions window and
  README-LAB.md — so moving things in the menu can't leave the lab's instructions behind. A test fails if a lab
  step points at a page that isn't in the menu, or if any text still names a menu section that no longer exists.
- Messages that still named the old sections (Logs & System, Rclone, Network Shares, Filesystems & Volumes,
  Security) now name the new ones.

### 2026.12.06.29

- **A tidier menu, built around your backups.**
  - **🛟 Backups** — everything about your backups, whatever makes them: 📋 All My Backups, Restore (find a
    file), Recovery Scorecard, Security Check, Ransomware Protection, Notifications & Alerts, Schedule, All My
    Computers, Config Backup, Deleted Jobs.
  - **🧰 Backup Tools** — Restic, Borg, Kopia, Tar, Clonezilla, Own Servers & Replication, Find Existing
    Backups, Exclude Advisor.
  - **☁️ Sync & Cloud** (rclone, rsync, Syncthing) · **💾 Storage** (ZFS, Btrfs, disks, fstab, permissions,
    disk health, SMB / NFS shares) · **🔐 Remote & Security** (SSH, WireGuard, firewall) · Containers ·
    **⚙️ System** (logs, activity, Setup Doctor, OS alerts, updates & uninstall).
  - No page is listed twice any more (Config Backup and rclone Mounts were). Favorites and Ctrl+P work as before.
- **📋 All My Backups** (first under 🛟 Backups): one table with every job of every kind — restic, Backrest plans,
  borg, kopia, tar, Proxmox Backup Server, replication and snapshot schedules — what it protects, where it goes,
  when it runs, health and last success. Enter on one: back up now, edit (with the destination switches), snapshots,
  restore, destinations, split, what changed, copy to another computer, what it made — each opens on the job's own
  page with the job selected. **➕ New Backup** asks what to protect and where to, recommends a tool and opens its
  form; **🔀 Merge Duplicates** and **🔎 Restore a File** are one click away.

### 2026.12.06.28

- **Backrest plans merge even when Backrest reached the same folders by different paths** (/data in one plan,
  /backup/data in another): each destination of a merged plan keeps its own container paths and folder mappings,
  so every repository's history continues exactly. 🔁 Switch to Real Paths on a merged plan switches them all.
- **Destinations in the edit form, each with an on/off switch** (restic jobs and Backrest plans with more than one
  destination): untick one to stop backing up there for now — its backups and settings stay; at least one stays on.
- **Why weren't they merged?** 🔀 Merge All lists jobs that back up the same folders but stay separate, and why.

### 2026.12.06.27

- **🔀 Migrated Backrest plans can be merged too.** Plans that back up the same folders (read the same way) to
  different repositories become one plan: one timer, one row, and each run backs up to every destination in turn.
  Every destination keeps its own repository, password, host name, tags, excludes and retention, so each
  repository's history simply continues; one failing destination doesn't stop the others. 🩺 Setup Doctor › 🔀 Merge
  All Duplicate Jobs finds them (it asks for sudo — the plans run as root). The row shows "(+N more)".
- **✂️ Split a destination off again** (Enter on a merged restic job or Backrest plan): one destination — or all
  of them — becomes its own job / plan again, with its own retention and password; a Backrest plan comes back
  exactly as it was before the merge (its own schedule, timer and script).
- **🗄 Repositories** on the restic page: one row per repository (your jobs' and Backrest plans', merged ones
  included), who uses it, whether it runs as root, the last check. Enter on one: browse its snapshots, check the
  structure, check and read 5% or all of the data, statistics, show locks, remove stale locks, prune, rebuild the
  index, repair damaged snapshots (with a clear warning), password & keys. Anything that writes to it first checks
  whether something is using it.
- **🔑 One Password & Keys entry** instead of two: it asks what to change — only the password, both (a new key
  with a new password, the old key removed), or a second key that leaves the old password working — and covers
  every destination of a merged job or plan.

### 2026.12.06.26

- **🧪 The practice lab covers the new features** — 22 exercises now. New ones: **Syncthing** between lab-main
  and lab-nas (and how versioning saves a file deleted on the other side), **ZFS replication** to a pool on
  lab-nas (a ready-to-use copy, sent incrementally), **your own append-only rest-server** on lab-nas (then play
  ransomware and watch it refuse to delete), and a **clean uninstall** that leaves the backups in place. Added to
  existing exercises: merging duplicate jobs, a SQLite dump, copying a job to lab-nas and importing it there,
  Wake-on-LAN (and what happens when the NAS doesn't wake), Prometheus metrics, Apprise through the lab's ntfy
  inbox, the space forecast, and the printable password page. lab-nas gets a third blank disk (the replication
  pool), and the lab VMs get Syncthing and Apprise. The lab-nas terminal opens for each of these phases.
  Existing labs: 🏗 Create the Lab again (same folder), then on your computer `./lab-rebuild.sh nas`.

### 2026.12.06.25

- **🔄 Syncthing** (Rclone / Rsync › Syncthing): installs and starts it as your user, shows this device's ID, and
  shares a folder with another device in one form — with staggered versioning on by default, so a file deleted
  or overwritten on one device can be brought back. Lists your shared folders and devices; ▶ opens its own web page.
- **📤 Copy a job to another computer** (Enter on a backup or sync job): writes its settings to a small file —
  optionally with the repository passwords — and can send it straight to one of your SSH hosts. **📥 Import a Job**
  (Config Backup page) adds it there, renamed if the name is taken; it uses the existing repository (never creates
  a new one) and tells you which folders don't exist on that computer.
- **🔑 Printable password page** (Recovery Scorecard): every repository password, server login, Backrest
  plan password and rclone encrypted-remote password backupmanager knows, on one page to print — the other half
  of the disaster-recovery sheet. The file is readable only by you and deleted (shredded) when you say so.

### 2026.12.06.24

- **⏰ Wake-on-LAN before a backup** (☰ Actions › Pre-backup Steps › ⏰ Wake…): if the NAS / server doesn't
  answer, the job sends it a magic packet and waits until it's up; optionally runs a command afterwards to put it
  back to sleep — only when it was asleep before.
- **More databases dumped before a backup**: SQLite files (a consistent copy while the program keeps using it —
  Home Assistant, Vaultwarden, Jellyfin…), MongoDB containers (mongodump) and Redis containers (dump.rdb).
- **Apprise** (🔔 Notifications): one line of URLs reaches Telegram, Pushover, Slack, Matrix, Signal, Teams and
  100+ more. The URLs are kept with the other notification secrets, never on a command line.
- **📈 Prometheus metrics** (🔔 Notifications): a node_exporter textfile with each job's last success, last
  result, overdue flag, repository size and days until its destination is full — rewritten after every backup
  and daily.

### 2026.12.06.23

- **🧹 Clean uninstall** (Updates › 🧹 Uninstall…): removes everything backupmanager set up — its timers and
  services (yours and the system ones), scripts, unit files, cron lines and the terminal autostart — after showing
  you the exact script it runs. Every backup, rclone remote, SSH key and fstab line stays. Optionally also the
  settings folder (with a clear warning: it holds your repository password files) and the program itself.
- **💾 When do the destinations fill up?** From the size history it already keeps, backupmanager works out how
  fast each destination grows and when it'll be full (local disks, and cloud remotes that report their free
  space). It's in the monthly report, the 🔐 Security Check (under 60 days), the Recovery Scorecard
  (💾 button), and the daily overdue-backup check sends an alert three weeks before a disk is full.

### 2026.12.06.22

- **🔁 ZFS / Btrfs replication to another machine** (ZFS / Btrfs Snapshots › 🔁 Replicate…, or Backups › 🏠 Own
  Servers): every run takes a snapshot and sends only what changed since the last one both machines have
  (`zfs send -I` / `btrfs send -p`) over SSH key login, so the other machine holds a ready-to-use copy. A root
  timer runs a plain script; the newest N replication snapshots are kept on each side; failures are notified. It
  shows the one-time setup for the receiving machine (ZFS delegation with `zfs allow` — no sudo needed — or a
  narrow sudoers line for Btrfs).
- **🏠 Your own backup server** (Backups › 🏠 Own Servers, Providers & Replication): installs restic's
  rest-server on one of your machines over SSH — append-only by default, so this computer can add backups there
  but never delete them; ransomware protection with no cloud account — and adds it as a destination of a restic
  job. Its login lives in a private file (secrets/rest-HOST-PORT.env, chmod 600), never in a script. Any restic
  destination can now have such a file.
- **📦 Proxmox Backup Server jobs**: file-level backups with proxmox-backup-client (folders → .pxar archives), a
  user timer, optional retention, notifications; the password in a private file.
- **🏢 rsync.net, BorgBase, Hetzner Storage Box**: the right repository address for restic / borg, how to put
  your SSH key there (append-only keys where the provider has them), and one click to add it to a job.

### 2026.12.06.21

- **Fixed: merging jobs could leave them all in place.** When the merged job's script was written but systemd
  wouldn't switch its timer on (typical when backupmanager runs over SSH without a user session bus), the merge
  was rolled back completely and only a ❌ line said so. Now the merge goes through, the folded-in jobs are
  removed, and you're told the timer still needs switching on (Toggle Timer on the job's row, or the
  `systemctl --user enable --now …` line shown). A real failure to write the files still changes nothing — and
  now says that's what happened.

### 2026.12.06.20

- **🧪 The lab's steps show the lab password** wherever it's needed (SSH key setup to lab-nas and lab-cloud, the
  MinIO secret key, the desktop's SFTP login) — in the pop-ups, the guide panel and the instructions window. It's
  the lab's own throw-away password (kept on the lab VMs in /etc/backupmanager-lab-password); the lab is for
  practice, never for real data.

### 2026.12.06.19

- **🧪 A more guided lab.**
  - **Every new step pops up** in backupmanager-lab: what to do, with ▶ Take me there (and a "well done" when an
    exercise is finished). The side panel stays as the running checklist.
  - **An instructions window on your own computer** (`lab-guide.py`, started by 🖥 Open lab-main in a new terminal
    window): it follows your progress on lab-main and always shows the current step in full.
  - **Windows that come and go with the phases**: it opens a terminal on lab-nas while you set up SSH keys, the
    SFTP remote, syncs, backups and the Btrfs deployment — each one already watching where your files arrive —
    and a lab-main terminal watching the pool and drives during the failure exercise; they close when you move on.
  - **An optional desktop client VM** (lab-desktop, Xfce, logged in automatically): tick it when creating the lab.
    Its own exercise opens its screen by itself (virt-viewer — offered for install), has you reach the NAS from a
    file manager, back the desktop up to lab-nas with the normal backupmanager, and restore a deleted file; the
    screen closes again afterwards.

### 2026.12.06.18

- **🔀 Merge All Duplicate Jobs** (🩺 Setup Doctor): finds every group of backup jobs of the same kind (restic,
  borg, tar) — and one-way syncs — that copy the same folders to different places, however many are in a group,
  and turns each group into one job with all their destinations. One form for all of them: schedule (the most
  frequent in the group, so no destination gets backups less often — or the kept job's), differing exclude rules
  (default: only the rules they all share, so nothing is skipped that one of them backed up; or combined; or the
  kept job's), and how extra restic destinations are filled. It shows the whole plan before anything changes;
  each destination keeps its own history and retention, the folded-in jobs go to Deleted Jobs, and a group whose
  files can't be written is left exactly as it was. The one-pair merge from the Doctor's list still works.

### 2026.12.06.17

- **🔑 Change the password of a migrated Backrest plan's repository** too (Enter on the plan › 🔑). It asks for
  sudo (the repository and its password file belong to root), adds and tests the new password, and updates the
  password file of every migrated plan on that repository (old files kept as dated private copies). Because
  Backrest itself may still use the repository with the old password, the old one is **kept working by default**
  — untick to remove it once Backrest no longer runs the plan. For restic jobs the same choice is offered
  (removing the old password stays the default).

### 2026.12.06.16

- **💥 Failures on purpose (practice lab).** A new exercise and a 💥 button in backupmanager-lab's guide panel
  break lab-main in realistic ways — and 🩹 Undo puts everything back: pull out the USB drive, a disk of the ZFS
  mirror dies (DEGRADED), silent corruption that only a scrub finds (and repairs), the cloud goes offline, lab-nas
  goes offline, the USB drive fills up. You watch what each one does to the jobs, pages and alerts.
- **An alert inbox in the lab**: lab-cloud also runs ntfy (http://192.168.123.12:8080/lab-alerts), so every
  failure alert can be seen without a Discord or email account.
- **OS Error Alerts go everywhere now**: besides Discord they're sent to ntfy / Gotify / email (whatever is set up
  under 🔔 Notifications), and they can be turned on without a Discord webhook. ZFS pool problems, failed
  services and full disks reach you the same way failed backups do.

### 2026.12.06.15

- **🧪 backupmanager-lab — the guided lab version.** On lab-main the lab now starts `backupmanager-lab`: the
  same program in a guided mode (`--lab`). A panel on the right (F2 hides it) walks through 16 exercises
  step by step — starting with SSH keys and the three remote connections (SFTP, S3/MinIO, a local folder, an
  encrypted folder), then mounts, ZFS, snapshots, a pretend USB drive, syncs, backups, a database restore,
  deploying to lab-nas, moved drives, the security check, config backup and a full disaster recovery.
  ▶ Take me there opens the right page; steps tick themselves when they're really done (it checks — read-only),
  the rest you tick with ✔. The menu shows only the pages the exercises use.
- **It can't run on a real computer.** backupmanager-lab refuses to start unless it's inside a virtual machine
  (not real hardware, not a container) that carries the lab marker `/etc/backupmanager-lab` — which the lab's
  VMs get when they're built. There's no override. Plain `backupmanager.py` is unchanged.

### 2026.12.06.14

- **🧪 Practice lab opens itself**: when the build finishes, backupmanager logs in to lab-main (with the lab's
  key) and starts its copy there — copying this version over first so both match. Quit it to land in a shell
  on lab-main; log out to come back. **🖥 Open lab-main** does the same any time, and if the VMs are off (after a
  reboot) it offers to start them — ▶ Build / Start It now starts lab VMs that already exist.

### 2026.12.06.13

- **🧪 Practice lab: it gets its own tools ready.** ▶ Build / Start It first checks for libvirt, virt-install,
  qemu-img, curl and ssh and offers to install what's missing (with your package manager, like every other
  dependency); then, if needed, explains and offers to start the libvirt service and add you to the 'libvirt'
  group (the build runs with the group straight away — no logging out first), and warns when hardware
  virtualization (/dev/kvm) is off. The lab page's dependency button shows the same tools.

### 2026.12.06.12

**New**
- **🔐 Security Check** (Backups menu): every job, sync and the program's own settings checked for the usually
  recommended safeguards: an off-site copy and more than one copy, the backup not on the same disk as the data,
  a private password file that isn't stored on the backup drive, encryption where files leave readable (tar
  archives, syncs to a cloud), a scheduled repository check and restore drill, failure and overdue alerts, a
  backup of backupmanager's settings, a printed recovery sheet, a private (optionally encrypted) rclone.conf.
  🔧 marks what's fixed right here without touching any cloud account (permissions, check / drill timers, the
  overdue-alert timer, rewriting old scripts) — **Fix the Simple Ones** does them all after showing the list.
  The undeletable copy is only suggested as 💡 optional: nothing can be pruned there, so it's an extra copy,
  not for everyday backups.
- **🧪 Practice Lab** (Home menu): writes a folder of plain scripts that build three throw-away VMs with
  libvirt/KVM — lab-main (3 blank disks), lab-nas (2) and lab-cloud (MinIO as a pretend S3 cloud, with a normal
  and an Object-Lock bucket) — on a private network, plus `lab-ssh.sh`, `lab-snapshot.sh`, `lab-rebuild.sh` (wipe
  one VM: the disaster) and `lab-down.sh`. 16 exercises take you from a fresh system through SSH keys, ZFS and
  Btrfs, snapshots, deploying to another machine, rclone (S3, SFTP and a local-folder 'cloud'), mounts and moving
  a mount point, syncs, restic / borg backups, a database restore, moved drives, the security check and an
  undeletable copy, to a full disaster recovery — tick them off as you go. README-LAB.md in the folder has the
  same exercises and the steps for VirtualBox, Proxmox and other hypervisors.

### 2026.12.06.11

**New**
- **🗄 Restore a database dump**: Enter on a running Postgres / MySQL / MariaDB container (Docker or Podman), or
  ☰ Pre-steps on a job that dumps one, → pick a dump (from disk or from inside any backup) → optionally save a
  safety dump of what's there now → the app containers of the same compose stack are stopped, the dump is loaded,
  they're started again. Everything runs as a plain shell script you can see.
- **♻ Restore a whole Docker / Podman stack**: Enter on a stack → pick a backup → it shows the exact plan (compose
  down, restore the stack's folders, load its database dump, compose up) and runs it after you type I agree.
- **🔒 Undeletable cloud copies** (🛡 Ransomware page → Make a Cloud Copy Undeletable…): step-by-step for
  Backblaze B2 Object Lock, S3 Object Lock / no-delete keys, or an append-only rest-server. Mark the destination
  append-only and its script stops pruning there (the provider's lifecycle rules clean up), so backups never fail
  on a forbidden delete.
- **🔍 What changed between two backups**: Enter on a restic / borg / kopia / Backrest job → pick two restore
  points → added / removed / changed files with totals.
- **🔑 Change a repository's password safely**: the new password is added and tested before the old one is
  removed; the password file is updated and the old one kept as a private dated copy. If other jobs share the
  file they keep it, and this repository gets its own.
- **🗓 Monthly report**: Notifications → Monthly Report… previews it (runs, failures, size and growth, last
  check / restore drill per job); turn it on in ⚙️ Configure… to get it on the 1st of every month.
- **🚀 First backup in 3 questions**: on a computer with no jobs yet backupmanager offers it once (and the Home
  page has the button): what (home, documents, a folder), where (a drive it found, a cloud remote, a folder), how
  often → an encrypted restic job with a generated password, ready to run.

### 2026.12.02.10 – 2026.12.06.10

**New**
- **⛔ One thing at a time per repository** (2026.12.06.8, 2026.12.06.9): before a backup, restore, check, prune or
  repair starts, backupmanager looks at what's already using that repository — tasks from any backupmanager window,
  backups their timers started, and any restic / borg / kopia process on this computer — says what and for how
  long, and offers: 👀 watch it, ⏳ start this when it's finished, ⏹ stop it cleanly and start this (💥 kill it
  if it's stuck), start anyway, or don't. **Breaking a lock that's in use** first tells you what holds it, then
  lets you watch it, ⏹ stop it cleanly and break the lock, 💥 kill a stuck job and break the lock, or break the
  lock anyway (with "I agree") — so stuck jobs can always be cleared.

**Changed**
- Setup Doctor's **📄 All Jobs' Files (one list)** now opens a single scrollable window with every job and the
  files it's made of, instead of a list of jobs to pick from first (2026.12.06.7).

**New**
- **🧭 Breadcrumbs** (2026.12.06.6): every local source folder and local destination (USB drive, disk, pool) of a
  restic / borg / kopia / tar / sync job gets a small `.backupmanager-crumb.json` — a random id, the jobs using
  it, its original path and which disk / ZFS dataset / Btrfs subvolume / USB serial it's on (cloud destinations
  get none). They're never backed up or synced themselves.
  - **Backups refuse the wrong place**: a source that's missing or empty (drive not mounted) is never backed up
    as "nothing" — the run stops and alerts you, so retention can't prune your good backups. A destination whose
    breadcrumb is gone or different (wrong USB drive plugged in) is skipped with an alert.
  - **🧭 Find Moved Sources & Destinations** (Setup Doctor): looks through every mounted disk, pool and USB drive
    for the missing breadcrumbs and offers to point the jobs at where they are now.
  - **Files gone since the previous backup**: restic jobs warn when 500+ files that were in the previous
    snapshot have disappeared (accidental delete, failing disk, ransomware) — with the snapshot to restore from.
  - The standalone restore script finds a backup drive that's mounted somewhere else now by its breadcrumb.
- **🔐 Encrypted rclone folders, guided** (2026.12.06.5): after creating a cloud remote (and any time with
  Remotes › 🔐 Add Encryption to Selected Remote…) backupmanager offers an encrypted remote on top of it —
  `gdrive-crypt:` storing into `gdrive:encrypted` by default (the whole remote is possible but discouraged).
  Contents and file names are encrypted; strong passwords are generated (or type your own) and shown once to
  save. New **sync jobs** to a plain cloud remote are offered the encrypted folder instead; new **tar** jobs
  writing unencrypted archives to the cloud too. New **restic** jobs are told they're already encrypted, with
  the crypt layer as an advanced option. The recovery sheet lists which remotes are encrypted and what they
  wrap; config backups (and so the standalone restore script) include them — and warn to encrypt the backup.
- **Choose where to restore from** (2026.12.06.5): jobs that back up to several places ask which one —
  labelled 💽 USB / external drive, local disk, ☁️ cloud, 🖥 server, with ones that aren't connected marked —
  and can remember a ★ preferred destination ("ask each time, this one first" or "always use it, unless it
  can't be reached"). The standalone restore script asks the same per job, starts with your ★ preferred one
  (or the first that's connected), and takes `--from=local` / `--from=cloud` for unattended restores.
- **⭐ Favorites** (2026.12.06.4): the first entry of the main menu lists the utilities you use most. Add one
  by clicking ☆ next to the page name at the top (or pressing `*` on the page), or by pressing `*` / `f` on a
  utility in the menu (marked ★); the same again removes it.
- **🚀 Open backupmanager automatically** (2026.12.06.3, Check for Updates › 🚀 Open Automatically…, offered
  once on first start): when you open a terminal, log in over SSH, or both — optionally asking first
  ("Open backupmanager? [Y/n]", opens after 5 s). Quit it and you're at your normal prompt. It's a short,
  marked block in `~/.bashrc` (and `~/.zshrc` if you use zsh), so it works on its own and can be read or deleted;
  it never runs for scripts, scp / rsync / sftp, tmux / screen panes or shells backupmanager starts. Skip it
  once with `BM_NOAUTO=1`.
- **🔀 Merging now covers borg, tar and sync jobs too** (2026.12.06.2), offered when you save a new one and listed
  in Setup Doctor:
  - **Borg**: one run backs up to both repositories; each keeps its old archive names (and so its history) and
    its own retention.
  - **tar**: the archive is packed, compressed (and encrypted) **once** and copied to the other destination —
    this also applies to any tar job with several destinations. Each destination keeps its old file names and
    its own "keep the last N". Encrypted and unencrypted jobs are never merged.
  - **One-way and copy syncs** of the same folder with the same tool become one sync with both destinations
    (one schedule / real-time watcher, one set of steps, one status). Two-way syncs are left alone.
- **ℹ️ Heads-ups in Setup Doctor** (never merged): the same folders backed up by two different tools (fine if
  deliberate), a folder mirrored *and* backed up to the same cloud provider (stored twice there), and the same
  remote mounted twice.

**Changed**
- The ⏳ running badge (and **p**) now lists **everything** that's running — jobs started in this window, ones
  started earlier or in another backupmanager window, and backups their timers started — with how long each has
  been running; pick one to open its live progress. With just one running it opens straight away (2026.12.06.1).

**New**
- **🔀 Merge jobs that back up the same folders to different places** (2026.12.05.5): when you create a restic
  job that backs up exactly the same folders as another one (to a different repository), backupmanager offers to
  merge them; Setup Doctor lists existing pairs (🔀). The kept job takes over the other's repository as a second
  destination: one schedule, one set of pre-backup steps, **one database dump per run**. Each repository keeps
  its own history (its snapshots keep the old job's tag) and its own retention; exclude rules can be combined.
  The other destination can either get its own backup from the folders, or a `restic copy` of the first
  destination's new snapshots (files read only once). The absorbed job goes to Deleted Jobs; no snapshot is
  touched.

**Fixed**
- 🔁 Switch to Real Paths refused Backrest plans that back up a folder made of several mapped folders (the plan
  backs up `/app`, the container has `/app/core` and `/app/upload` mounted from two different places). That
  folder now becomes the mapped folders it's made of, so everything in it is still backed up (2026.12.05.4).

**New**
- **📄 What this made** (2026.12.05.3, Enter on any restic / borg / kopia / tar job, Backrest plan, sync job, mount
  or config-backup schedule): every plain file the job is made of — script, systemd service and timer, password
  files, pre-backup steps, check / drill units, crontab lines — with ❌ missing / ✋ edited marks, the commands
  to run it by hand and where its logs are.
- **✋ Hand edits are protected** (2026.12.05.3): backupmanager remembers every script and unit file as it wrote
  it. Edit one yourself, then save that job again: your version is kept as `<file>.hand-edited-<date>` before the
  file is rewritten, and you're asked — show the differences, put yours back once, **put yours back and always
  keep it**, or use the new one. Logged in the Activity Log.
- **🩺 Setup Doctor** (2026.12.05.3, Logs & System): checks every job's files exist, timers are on, nothing
  failed, mounts are up, the rclone remotes jobs use still exist, password files are there, non-empty and
  private, cron-run syncs still have their crontab line, mount points exist — and lists hand-edited files. Enter
  on a problem to fix it (rewrite the job's files, turn a timer on, start a mount, chmod 600, show the log).

**Changed**
- Every menu — the main menu, ☰ Actions drop-downs and Enter-on-a-row menus — is now left-aligned instead of
  centred (2026.12.05.1).
- Docker / Podman: ☰ Actions and its sub-menus drop down under the button instead of opening mid-screen; only
  Enter on a container, stack, image, volume or network opens a centred menu — with just that item's actions
  (2026.12.05.2).

**New**
- **⏳ Running badge in the top bar** (2026.12.04.63): on every page, how many backups / restores / repairs are
  running in any backupmanager window; click it (or press p) to watch one.

**Fixed**
- Repairs and restores of migrated Backrest plans (root jobs) now also run as their own background task, so they
  survive closing the window and show up in other windows (2026.12.04.61 left them attached to the window that
  started them, invisible elsewhere). Anything that still has to stay attached is now listed in other windows too
  (watch-only, with its live output).
- **🧰 Standalone restore script** (2026.12.04.62, Config Backup & Restore): `backupmanager-restore.sh` rebuilds
  everything from a config backup with plain bash — no backupmanager needed (see *You never depend on
  backupmanager* above). It's written next to every config backup (local folders and remotes) and inside the
  archive; 🧰 Standalone Restore Script… saves a copy to your home folder for a USB stick. Config backups now also
  include sync job units and timers, check / health / heartbeat timers, migrated Backrest plans' root units and
  password files, and the crontab lines that run your jobs.
- **Long jobs keep running when backupmanager closes — and any copy can watch them** (2026.12.04.61): backups
  started from the app, restores, repairs, checks and prunes now run as their own background task (a systemd
  unit with a log; root jobs as a system unit). Closing the window, the terminal or the SSH connection doesn't stop
  them. Open backupmanager again — on the computer or over SSH — and it says what's still running; **p** or
  Home › ⚡ Running now › 📈 Show Progress reopens the live progress window, and ⏹ Stop stops it cleanly.
  (Logging out of every session stops user tasks unless `loginctl enable-linger` is on — it tells you when that
  matters.)
- **🔁 Backrest plans: switch to real paths** (2026.12.04.60, a migrated plan's menu or the Backrest page): the
  plan stops showing your folders at Backrest's container paths (`/sonarr`) and backs up the real ones
  (`/home/you/docker/sonarr`) directly. Nothing is uploaded again — restic stores content, not paths — but the
  first run reads every file once, so it offers to run that one while you watch. Older snapshots stay as they
  are and still restore to the right folders, retention keeps old and new snapshots as one history, and absolute
  excludes follow the folders. (Turn the plan off in Backrest itself if it still runs.)
- **🔎 Find a File in Any Backup** (2026.12.04.59, Backups): type part of a name (or `*.jpg`, `invoice-2024*`)
  and every version in every restic, Backrest, Borg, Kopia and tar job — and every ZFS / Btrfs snapshot — is
  listed, grouped by file, newest first. Enter: restore that version to a separate folder or back where it was,
  or show only that file's versions. Restic searches all snapshots at once; Borg / Kopia / tar search the newest
  N backups (10 by default).
- **📡 Check-ins (dead-man's switch)** (2026.12.04.59, Notifications): a computer that's off or broken can't send
  an alert — so every backup reports in to **Healthchecks.io** (paste the ping key; a check per job is created
  automatically, failures report straight away) or an **Uptime Kuma** / any push URL, and that service tells you
  when one goes quiet. Optional heartbeat timer for the computer itself. Restic / Borg / Kopia / tar jobs report
  in right away; sync jobs and Backrest plans after 🔄 Update (offered after Save). Only job and computer names
  are sent.
- **🧹 Exclude Advisor** (2026.12.04.59, Backups): scans each backup job for big things that come back by
  themselves — caches, node_modules, Python environments, the trash, Flatpak apps, Docker / Podman image
  layers, search indexes — plus Steam games and disk / ISO images (your call), shows how much each saves, and
  adds the ones you tick in each tool's own exclude syntax. Also flags backups kept inside what a job backs up
  and two jobs copying the same folder to the same place.
- **🌐 All My Computers: Backup Status** (2026.12.04.58, Backups): this computer and every SSH host with a key
  login, in one table — failed backup / sync jobs, backups that haven't finished in 3 days, mounts that are down,
  the fullest disk and which backupmanager version each runs. Read-only (systemd status over SSH). Enter on a
  row: its jobs one by one, an SSH session, or the log of the failed job.
- **⏸ Stop containers while a backup runs** (2026.12.04.58, a job's Pre-backup / Pre-sync Steps): pick the
  containers (the ones whose data is in the job's folders are ticked) and stop — or pause — them for a
  consistent copy. They're started again when the backup ends, even when it fails or is cancelled; ones that
  weren't running are left alone; database dumps still run first. ▶ Test the steps stops and restarts them once.
- **🔏 Signed updates** (2026.12.04.58, Check for Updates › 🔏 Signed Updates…): trust a maintainer's SSH
  public key and an update is installed only if `SHA256SUMS` is signed by that key and the download matches.
  Releases are signed with `tools/sign-release.sh` (an `ssh-keygen -Y sign` signature); CI warns when
  `SHA256SUMS` is out of date. Without a trusted key nothing changes.
- **🕘 Activity Log: What Changed (and Undo)** (2026.12.04.57, Logs & System): every change made with the tool —
  jobs, mounts, SSH hosts and tunnels added / edited / removed, settings and notifications, firewall changes,
  compose / .env edits, rclone remotes renamed or deleted, commands run as admin. Secrets show as *(hidden)*.
  Enter on a line: **↩ Undo** puts that one job or setting back (and rewrites its script / timer), removed jobs
  open in Deleted Jobs, firewall changes restore from the copy saved just before, compose edits show the earlier
  file. Keeps the newest 2000 lines.
- **🧾 Disaster-Recovery Sheet** (2026.12.04.57, Recovery Scorecard and Activity Log): a printable page (HTML +
  Markdown in your home folder) with every repository, what it backs up, where its password *file* is (never the
  password), rclone remote names, SSH hosts, mounts, WireGuard tunnels, restore commands and the order to do
  things in if the computer is gone.
- **Ctrl+P: jump anywhere** (2026.12.04.57): type part of any page or button name — buttons tucked in ☰ Actions
  included — and Enter goes there and presses it.
- **📅 Schedule: When Everything Runs (and Clashes)** (2026.12.04.56, Logs & System): every backup, repository
  check, restore drill, Backrest plan, snapshot schedule, config backup, scrub, disk check and sync job (timers and
  cron; real-time syncs as "always") with its next run, schedule and how long it usually takes (measured from its
  last run). A day-by-day view of the next 7 days, and the clashes: two jobs needing the same repository's lock at
  once, a backup reading files a sync is changing at the same time, a scrub slowing a backup, or three or more heavy
  jobs at once.

**Fixed**
- 2026.12.04.55 (found by the new screen tests): the flashing dependency badge could crash the app with
  *NoMatches* when its timer fired while the screen was being rebuilt or closed.

**New**
- **🩺 Disk Health: SMART & Scrubs** (2026.12.04.54, Filesystems & Volumes): every disk's SMART verdict,
  temperature, age, last self-test and the warning counters that predict failure (reallocated / pending /
  uncorrectable sectors, cable errors, NVMe media errors, wear, spare blocks). Enter on a disk: full report, short or
  long self-test. ZFS pools and Btrfs filesystems with their last scrub and whether one is scheduled — Enter: scrub
  now, status, or 🗓 scrub every month (also recognises zfs-scrub / btrfs-scrub timers and the zfsutils cron).
  **🔔 Daily Check & Alerts** installs a small root timer that checks SMART, ZFS and Btrfs daily and sends a Discord
  alert (labelled "Disk health") when a new problem appears — not again every day for the same one.
- **🔒 Ransomware Protection** (2026.12.04.53, Backups): checks every backup and sync destination for whether
  something that takes over this computer could delete it — ✅ protected (e.g. an append-only Borg repository),
  🟡 depends on the server or the key (REST server, cloud storage, Borg over SSH), ❌ deletable from here (local
  folders, network shares, SFTP, mirrors). Enter on one for what to do: 🔒 make a Borg repository append-only (and
  back), the `authorized_keys` line that forces append-only on a Borg server, and a guide covering restic's
  append-only REST server, B2 / S3 keys without delete rights and Object Lock, offline USB copies and server-side
  snapshots.
- **🛟 Recovery Scorecard** (2026.12.04.52, Backups → first item; a 3-2-1 summary also shows on the home page):
  every folder your backup and one-way sync jobs protect, scored against the 3-2-1 rule — copies (3), kinds of
  storage (2: same disk / other disk / network share / remote), off-site (1) — plus whether the newest backup is
  recent and whether a 🧪 Restore Drill (or at least a repository check) proved it restorable. Mirrors (sync jobs)
  count as copies but are flagged for having no history. Enter on a folder: what protects it, what's missing and
  how to fix it, or ➕ add another backup of it.
- **🔍 Not backed up**: home folders, /etc, database folders (PostgreSQL, MySQL / MariaDB, MongoDB, Redis),
  /var/www, /srv, compose stacks, running containers' data and mounted data drives that no job covers — Enter on one
  to add it to an existing job or start a new one prefilled (it warns when the folder holds backups, so backups
  don't back up backups), or hide it from the list.
- **Automated screen tests** run on every push (GitHub Actions): every page is opened, every button pressed, every
  table's row menu opened and every dialog closed, headless, plus a regression test for the "I agree" window and a
  check that plugin fingerprints match their files.
- **Cancel a transfer from anywhere** (2026.12.04.51): besides ⏹ Cancel Transfer in the progress window, a running
  scp copy can be stopped (or its window shown again) from Recent File Copies (Enter on it — it shows ⏳ and the %),
  the ⏹ Cancel a Running Transfer… / 📈 Show a Transfer's Progress… actions, and the host's own menu. After a
  cancel you're offered to delete the partial copy — only when it didn't exist before the transfer started.
- **scp shows its progress** (2026.12.04.50): a progress window with a bar, how much is copied of the total, the
  speed and the time left (measured on the receiving side; the size is checked first). ⏹ Cancel stops the copy;
  Hide keeps it running and a notice says when it's done. scp and the size checks share one SSH connection, so
  there's no extra login.
- **scp from a host's own menu** (2026.12.04.49): Enter on a host — on 🔑 Hosts & Keys or 🖥 Sessions — opens
  that host's menu: open a session, ⬆ upload / ⬇ download files (scp), test, create an rclone remote, re-run the
  key setup, harden / undo, forget (Sessions: manage the remote system, copy the ssh command). On Sessions, Enter
  used to connect straight away; it now opens this menu (🖥 Open an SSH session is first).
- ☰ Actions on both SSH tabs has **scp: Upload Files to a Host…**, **scp: Download Files from a Host…** and
  **scp: Recent File Copies**. The 📁 Copy Files tab is gone from the top of the SSH page.

**Fixed**
- 2026.12.04.48: 📁 Copy Files' 🔁 Run Selected Again now checks for a key login too (scp's BatchMode already
  refused password logins, but the check is now explicit for every copy).
- 2026.12.04.47: confirming with "I agree" crashed with *ScreenError: Can't await screen.dismiss() from the
  screen's message handler* (e.g. when removing a mount). The confirmation callbacks no longer hand Textual a
  dismiss to await.
- 2026.12.04.47: the "I agree" warning said data would be lost even when nothing is deleted. Removing a mount,
  sync / rsync job, Restic / Borg / Kopia / Tar job, Backrest plan or snapshot schedule — and deleting only a
  stack's compose files — now says plainly that no files are deleted (here or on the remote), only this tool's
  settings and service / script files, and that ♻ Restore Deleted puts it back. Deleting a remote explains that
  its saved login is what's lost. Actions that really delete data keep the red can't-be-undone warning.

**New**
- **One SSH entry in the menu** (2026.12.04.46): Security → **SSH: Hosts, Sessions, File Copy & Health** opens a page
  with tabs along the top — 🔑 Hosts & Keys · 🖥 Sessions & Remote Systems · 📁 Copy Files (scp) · 📈 Health Monitor.
- **📁 Copy Files (scp)**: upload a file or folder to a host, or download one, with 📂 browsing on both sides (the
  host's folders are listed over SSH). Options: keep times & permissions, compress, speed limit. If the copy would
  replace something that already exists you're asked first ("I agree"). Needs a key login, like every SSH feature.
  The last 30 copies are listed; 🔁 Run Selected Again repeats one.
- **Security → Firewall: ufw, iptables & nftables** (2026.12.04.45; the "SSH / Security" menu is now "Security"):
  - Shows what's active (ufw, firewalld, iptables variant, nftables tables, Docker, fail2ban,
    iptables-persistent, the SSH port) and lists every **collision** it finds: ufw + firewalld, nftables.service
    flushing ufw's rules at boot, ufw + iptables-persistent, rules in both iptables-legacy and iptables-nft, rules
    added outside ufw, Docker-published ports bypassing ufw.
  - **📖 ufw vs iptables — which one?** explains the pros and cons of each and how they collide.
  - **ufw**: turn on (always allows SSH first — with rate limiting — and offers the ports of your Samba / NFS
    shares and WireGuard servers), turn off, allow / deny / reject / limit a port, range or service (optionally only
    from an address or network), delete a rule (warns if it's the SSH rule while you're connected over SSH),
    defaults & logging, reset.
  - **iptables**: allow / drop / reject a port, delete a rule, make the rules permanent — each warns when ufw or
    firewalld manages the firewall and needs a tick to go outside it.
  - The rules table lists ufw's rules and hand-made iptables rules; Enter on one to delete it.
  - Every change saves the current rules first (ufw files, iptables-save, nft ruleset) to
    `~/.config/backupmanager/firewall-backups`; **🕘 Restore Rules…** puts ufw's files or the whole iptables set back.
  - Nothing is changed unless you choose it on this page. The Firewall plugin is switched on once for existing setups
    (🧩 Plugins can turn it off).
- **Moving a mount point carries everything along** (2026.12.04.44): when an fstab entry's mount point changes (or
  an rclone mount's folder), the tool lists every mount, sync / rsync job, Restic / Borg / Kopia / Tar job, Backrest
  plan, config-backup schedule and compose stack that uses folders under the old place and — ticked by default —
  updates their settings and rewrites their scripts / units to the new place (including paths inside pre-backup
  steps; remote paths like `nas:/mnt/data` are left alone). For fstab it can also move the mount right away (unmount
  the old folder, mount at the new one — refused safely if busy). What it can't change itself is listed: SMB / NFS
  shares, snapshot schedules, paths written inside compose files, and running containers (▶ Up the stack).
- **"I agree" before anything that can lose data** (2026.12.04.43): one warning window explains what will be
  removed or overwritten — on this computer or a remote — and the button only works after typing **I agree**
  (Cancel / Esc backs out). It covers: removing mounts, sync / rsync / backup jobs, Backrest plans, snapshot
  schedules, config backups and their schedules, WireGuard tunnels and devices; deleting a remote; Remove & Wipe
  Remote; pruning (restic, Borg / Kopia / Tar, config backups); every restore; destroying / rolling back snapshots;
  removing a ZFS pool; every disk action (partition table, partitions, format, wipe, guided partitioning, bootable
  USB, ZFS / Btrfs creation, NUKE); containers, images, volumes, networks, stacks, container clean-up and volume
  restores. Typing the device name / `NUKE sdX` / the stack name is replaced by it. Non-destructive questions (stop
  a job, stop sharing, take a stack down, close the editor) stay a plain yes / cancel. Removing a Restic job and
  pruning now ask first (they didn't).
- **Bootable USB only lists USB drives** (2026.12.04.43) — internal disks can't be picked, even by mistake.
- **Disks & Partitions works per device** (2026.12.04.42): **Enter on a disk or partition** opens everything you can do
  with it — details, mount, unlock (LUKS), guided partitioning, new table, add partition, format, create a ZFS pool,
  add it to a ZFS pool as a mirror, create a Btrfs filesystem, add it to a mounted Btrfs filesystem, bootable USB,
  partition editor, delete, wipe, nuke. Devices in use only offer details and a way to the fstab page to unmount.
  The buttons (and ☰ Actions) no longer act on the highlighted row: each asks which device to use, listing only
  devices that fit and aren't in use.
- **🗄 New ZFS Pool** — single, mirror, stripe or RAID-Z1/2/3 across the devices you tick; ashift 12, lz4 / zstd
  compression, optional encryption; uses stable /dev/disk/by-id names. **🌳 New Btrfs Filesystem** — single, RAID1,
  RAID1C3 or RAID10 across several devices, then offers to mount it.
- **Disk tools** (2026.12.04.41, Filesystems & Volumes → Disks & Partitions):
  - **🧭 Guided Partitioning** — pick what the disk is for: a data disk, a USB drive shared with Windows / macOS
    (exFAT or FAT32 on MBR, typed so other systems recognise it), several partitions of your choice (`200G ext4 data`
    … `rest exfat share`, swap included), a Linux system layout (EFI + swap + root), or an encrypted LUKS2 data disk.
    It shows the exact plan before anything is written.
  - **💿 Make a Bootable USB** — finds .iso / .img files in Downloads and your home, optionally checks the
    SHA-256 first, writes the image and reads the USB back to verify it. Warns when the target isn't a USB /
    removable drive and that Windows ISOs need Ventoy / WoeUSB.
  - **☢ NUKE: Zero a Whole Drive** — zeros (one pass, or random + zeros), or for SSDs a full / secure discard;
    optional read-back proving every byte is zero. It lists what's on the drive, needs a tick and `NUKE <device>`
    typed, then asks a last time — and it never touches a drive that holds this system, its boot files or a home
    folder.
- **Universal notifications** (2026.12.04.41, Notifications → ⚙️ Configure): one Discord webhook for everything,
  with a **🔒 Override** that makes every system (sync jobs, backups, Backrest plans, repository checks, OS alerts,
  config backups) send there and ignore its own webhook (or 'off'), and **🧹 Clear** to remove every job's own
  webhook. **🔄 Apply to All Jobs Now** rewrites the scripts (root-owned ones with sudo).
- **Every alert says who sent it**: on Discord the sender reads `backupmanager · Restic backup` (Sync job, rsync
  job, Borg backup, Backrest plan, Repository check, OS error alerts, Config backup, Weekly summary…) with the job
  and computer in a header line; email / ntfy / Gotify put `[system]` in front of the subject.
- **🛠 Take over an existing WireGuard tunnel** (2026.12.04.40): converts a tunnel added with 🔍 Add Existing Tunnels
  into one this tool manages, so ➕ Add Device, 🧭 Routing, 📦 Deploy and 🗑 Remove Device work on it. The original
  config is copied to `<name>.conf.bak-before-backupmanager` first; the window lists what's kept — addresses, port,
  DNS, MTU, peers (names from the comments above them), your own PreUp / PostUp / PreDown / PostDown commands, Table,
  FwMark, and preshared keys (moved to root-only files) — and anything that can't be (e.g. SaveConfig = true). If
  applying fails the original is put back. NetworkManager tunnels stay with NetworkManager.
- **🗑 Delete a compose stack** (2026.12.04.40, Docker / Podman): from a stack's menu or ☰ Actions › Stacks. Takes
  it down and deletes its compose file(s) + `.env` — or its whole folder (only offered when it's safely the stack's
  own folder) and, if ticked, its named volumes; deleting data asks you to type the stack name. A copy of the compose
  file(s) and `.env` goes to the deleted-items safety net: **♻ Restore Deleted…** (compose toolbar, or Logs & System →
  ♻ Deleted Jobs) puts them back and lists the stack again. 💾 Back Up First… is right in the delete window, since
  data isn't copied.
- **Existing WireGuard tunnels are found** (2026.12.04.39): the WireGuard page looks for tunnels set up outside this
  tool — `/etc/wireguard/*.conf`, `wg-quick@` services, NetworkManager WireGuard connections and running interfaces —
  and lists them as 🔍 found. **🔍 Add Existing Tunnels…** adds the ones you tick without changing their config:
  ▶ Up, ⏹ Down, ⏯ Start at Boot, 📊 Status and 📄 Show Config (keys hidden) work on them (through nmcli for
  NetworkManager ones). Peers and routing stay in their own config, so they're never rewritten (PresharedKeys,
  PostUp rules and the like stay safe). Removing one only takes it off the list; unticked ones aren't suggested again.
- The deleted-jobs "How long to keep them" setting also clears the compose editor's earlier versions.
- **Clean-up for deleted-job copies** (2026.12.04.38): ♻ Deleted Jobs → ⚙ Settings → "How long to keep them":
  a number of days (default 30), **0** = until you delete them, or **N** = until the computer restarts. A small user
  timer (`backupmanager-deleted-cleanup.timer`, daily and after each start-up) clears them even when backupmanager
  isn't open; the app also clears them when it starts and every 6 hours while it runs.
- **rclone remote setup is two clear steps** (2026.12.04.38): the first menu is ➕ Add a NEW remote, 🗂 Work with an
  existing remote ›, or the classic `rclone config` — the list of existing remotes only appears after choosing to
  work with one, so adding a remote no longer looks like editing one.
- **♻ Deleted jobs can be restored** (2026.12.04.37): removing an rclone mount, sync / rsync job, Restic / Borg /
  Kopia / Tar job, Backrest plan or snapshot schedule first copies its settings and the files it needed (services,
  timers, scripts — root-owned ones with sudo) to `~/.config/backupmanager/deleted`. **♻ Restore Deleted…** on each
  of those pages (or Logs & System → ♻ Deleted Jobs: Restore) puts it back the way it was: files with their original
  owner and permissions, the job in its list, and timers / services that were on switched on again (sync jobs are
  re-installed from their settings). Restoring refuses if a job with the same name exists. Copies are kept 30 days by
  default; ⚙ Settings changes that or turns the copies off. Remote data and existing backups are never part of it —
  removing a job never deleted those.
- **Removing an rclone mount asks how** (2026.12.04.36): stop it, unmount it and delete its service — or only remove
  it from the list and leave the service running (it then isn't added back at start-up).

**Fixed**
- 2026.12.04.36: removing a mount whose service is a *system* service found on the computer (e.g.
  /etc/systemd/system/rclonemount.service) only dropped it from the list — the service file stayed, so it came back
  the next time the tool started. It's now stopped, disabled and deleted with sudo (and reported if it can't be).
  Start / Stop on such mounts use the system service too, and deleting a remote with its mounts handles them the
  same way.
- **New stacks follow your layout** (2026.12.04.35): a new stack (➕ New Stack, Run a new container, Turn a container
  into a compose stack) goes in the folder most of your stacks live in, in a subfolder named after the container,
  and its compose file uses the same name your other stacks use (e.g. `docker-compose.yml`) — `compose.yaml` only
  when there's nothing to copy. Everything is shown in the form first and can be changed.
- **☰ Actions on the Docker / Podman pages** (2026.12.04.34), plus a 🌐 Networks table:
  - **Containers:** run a new container (as a compose stack — recommended — or a plain container), turn an existing
    container into a compose stack (built from its settings; can switch it over), back up a container's folders &
    volumes, start / stop / restart several at once, restart the unhealthy ones, copy files in or out, port map.
  - **Stacks:** new stack, open a compose folder, back up compose files, update every running stack, check every
    compose file.
  - **Images:** pull, build from a folder with a Dockerfile, tag, save images to a file and load them back, remove
    images no container uses (with a preview).
  - **Networks:** create (bridge, macvlan, ipvlan — subnet, gateway, address range, internal), connect / disconnect a
    container (optionally with a fixed address), inspect, remove.
  - **Volumes:** create, back up (tarball, existing or new backup job, sync job), restore from a tarball (refuses while
    a running container uses the volume; keeps file owners).
  - **System:** disk use, engine info, live resource use, live events, registry login, clean up.
  - Container and volume menus (Enter on a row) gained the same backup / copy / network / to-compose entries.
- **Updating also updates plugins** (2026.12.04.33): Check for Updates now brings every installed plugin file
  (downloaded ones, and a `modules/` folder next to the script) up to the fingerprints the new version expects, in the
  same step, and lists them in the update report. A plugin download always finds the copy that matches the running
  version — from an earlier commit if the newest one has moved on — so a version that's behind still gets working
  plugins. Anything that couldn't be fetched is fetched again when the new version starts.
- **Compose editor & stack backups** (2026.12.04.32, Docker / Podman plugins):
  - **📝 Edit compose & .env** (Enter on a stack): the compose file and its `.env` side by side, checked as you type.
    Problems are listed with the line (Enter jumps to it) and a suggestion: tabs used for indenting, YAML syntax
    errors, misspelled settings (`enviroment` → `environment`), settings at the wrong depth, invalid `restart:`
    values, `depends_on` / networks / named volumes that don't exist, unquoted `true`/`false` in environment, ports
    like `22:22` that YAML can misread, `${VARS}` missing from `.env`, and `.env` lines that aren't `NAME=value`.
    🪄 fixes the simple ones. Saving runs `compose config` on the edited text first and warns if Compose would refuse
    it; **Save & Apply** also runs `up -d`. The previous version is kept (🕘 Earlier Versions brings it back).
    Root-owned files are read and saved with sudo, keeping their owner.
  - **💾 Back up** a stack (or every stack, from the toolbar): just the compose files + `.env`, the stack's folder, or
    the folder that holds all your stacks — as a tarball now (optionally gpg-encrypted, to a folder, USB drive or
    remote), added to an existing restic / borg / kopia / tar job, a new scheduled job, or an rclone / rsync sync job.
    Shows the size first, and offers sudo when some files are only readable by root.
  - Stacks stay listed after ▶ Down (⏹), **📂 Open a Compose Folder** adds a stack that isn't running, and
    **➕ New Stack** creates a folder with a commented `compose.yaml` and `.env`.
  - Plugin files that this version expects newer copies of are fetched (and fingerprint-checked) at start-up.
- **🧩 Plugins** (2026.12.04.31): every feature area (rclone, rsync, Restic, Borg, Kopia, Tar, Clonezilla, SSH,
  WireGuard, ZFS, Btrfs, Disks/fstab, SMB/NFS shares, Docker, Podman) is now a plugin you turn on or off under
  🧩 Plugins in the menu; only plugins that are on appear in the menu. The home page, config backups, logs, updates,
  system check and notifications are always there.
  - **Upgrading from an older version:** the first start switches on every plugin you already use (mounts, sync jobs,
    rclone remotes, backup jobs, SSH hosts, tunnels, snapshot schedules, ZFS pools…) and offers the ones whose
    programs are already installed on the computer. A new install asks which plugins you want.
  - **A plugin installs only the app's pages — never the programs it works with.** rclone, restic, Docker, ZFS… are
    installed only when you open that page and say yes to its install offer.
  - Turning a plugin off only hides its pages: jobs, timers and mounts it set up keep running. Opening a page of a
    plugin that's off asks whether to turn it on.
- **Containers menu & optional modules** (2026.12.04.29): Docker and Podman pages that you install only if you want
  them (Containers → Docker / Podman → 📦 Install, or Modules: Install, Update & Remove). Modules are downloaded from
  this repository's `modules/` folder and run only if their SHA-256 matches the fingerprint built into this version;
  a `modules/` folder next to backupmanager.py (a git clone) is used without downloading.
  - Containers with health, ports, CPU / memory and their compose stack; Enter on one: start / stop / restart, shell,
    logs (or follow them live), inspect, remove, recreate with a newer image.
  - Compose stacks: up, restart, update (pull + recreate), logs, show the compose file, down.
  - Images (pull newest, remove), volumes (inspect, delete unused), ⬆ check for newer images, 🧹 clean-up with a
    preview (stopped containers, dangling images, unused networks; unused volumes only if you tick them).
  - Works through sudo when your user isn't in the docker group. Kubernetes is planned as its own module.
  - 2026.12.04.30: the Docker / Podman pages check that docker / podman is installed and offer to install it (Docker:
    the service is started and you're added to the docker group), like the rclone and restic pages.
- **Back Up Config Now: pick the place and browse** (2026.12.04.28): a Save to drop-down (this computer / USB drive or
  any remote) and 📂 Browse for the folder…; without browsing it uses the default folder there. Folders picked by hand
  stay in the backups list.
- **Two kinds of config backup schedule** (2026.12.04.26): 💻 *On this computer* (default folder filled in) with an
  optional "also copy every new backup to" list of remotes / other folders, or ☁️ *Straight to remotes* with an
  optional (on by default) copy on this computer. Each run saves the archive to every destination itself, so no
  separate sync job is needed; the automatic "also protect" question is gone (a one-time tip remains for
  computer-only schedules).
- **Config backup → its sync job** (2026.12.04.25): a sync job made with 🛡 Also Back Up / Sync the Archives now runs
  right after every run of that config backup (scheduled or ▶ Run Now), and the run report shows its result.
- **Home page: Mounts and Remotes** (2026.12.04.24): rclone mounts and network / backupmanager-added fstab mounts
  with whether they're mounted right now, and every rclone remote with whether it answers (checked every 5 minutes).
- **No double mounts** (2026.12.04.24): a folder that is already a mount point (rclone mount, fstab entry, or
  anything mounted right now) can't be used for another mount — for rclone mounts, fstab entries, the Disks page
  and the SMB / NFS wizards. Mounting the same remote / share / device a second time somewhere else asks first
  ("Mount anyway").
- **Config Backup page without the Location / Folder row** (2026.12.04.23): 💾 Back Up Config Now asks where to save
  (this computer, any remote — in its backupmanager-config-backups folder — or another local folder); the list
  covers every known place automatically (and every remote's backupmanager-config-backups folder when there are no
  schedules yet, e.g. after a reinstall); 📂 Look for Backups Elsewhere… adds a USB stick or another folder;
  🧹 Prune works on the selected backup's folder.
- **Config Backup list covers every location** (2026.12.04.21): the default folder, the Location / Folder at the top
  and every schedule's destinations (local and remotes), with Schedule and Stored in columns; Enter on a backup to
  restore or delete it (wherever it is). Run reports start with the schedule's name and where the archive went.
- **New schedules save to ~/backupmanager-config-backups by default** (a ticked checkbox you can untick), and saving
  a schedule that shares a destination with another one asks whether to drop it from this schedule, from the other
  one, or keep both.
- **SSH sessions need a key too** (2026.12.04.21): only setting up SSH (installing a key) may use a password.
- **SSH key policy** (2026.12.04.20): mounts, sync jobs (rsync over SSH, rclone SFTP remotes), backup repositories
  (restic sftp:, borg ssh://, rclone SFTP remotes, extra destinations), Manage a Remote System, Harden SSH and
  WireGuard deployment only work with hosts that let you log in with an SSH key. An rclone SFTP remote that logs in
  with a password is refused for them. A password is still fine for setting SSH up (installing a key) and for an
  interactive session. Each refusal says how to set up the key.
- **Config Backup page** (2026.12.04.19): 🗑 Delete Selected Backup… (local file or on a remote); the backups list
  says where it's looking and how many it found; Enter on a backup offers Restore / Delete, on a schedule its own
  actions; switching Location to a remote fills in that remote's schedule folder. The schedule button is now
  "- Remove Selected Schedule" (it never deleted backups).
- **Scheduled config backups: fixed folder + 📂 per remote** (2026.12.04.18): on every remote the archives always go
  into a folder called backupmanager-config-backups; a 📂 Choose library / folder… button next to each remote picks
  where that folder lives (e.g. a Seafile library). The free-text remote folder field is gone.
- **The sync editor matches its page** (2026.12.04.15): Add on Rclone: Real-Time Sync & Jobs makes an rclone job
  (local folders and rclone remotes; one-way, two-way, copy); New rsync Job on Rsync: Sync & Copy Jobs makes an rsync
  job (local folders and SSH hosts; one-way, copy). The Tool drop-down is gone; editing a job keeps its own tool.
- Rclone: Systemd Mounts is now in the Rclone / Rsync menu too (it stays under Filesystems & Volumes) (2026.12.04.14).
- **Protect scheduled config backups** (2026.12.04.11): when a scheduled config backup saves to a local folder, the
  app offers to add that folder to one of your restic / borg / kopia / tar jobs or ⟵ Backrest plans (2026.12.04.12:
  shown at /backupmanager-config-backups in the plan's snapshots), or to create a one-way sync job
  that mirrors it to a remote (daily, an hour after the config backup, by default). Folders that a backup or sync
  job already covers are pointed out. Later: Config Backup → 🛡 Also Back Up / Sync the Archives….
- **Switching to your rclone config is tested** (2026.12.04.10): after a Backrest plan is switched (from the import,
  the start-up offer or 🔗 Use This Computer's rclone Config) it's tested as root with your config — rclone reaches
  the remote, the restic repository is there, and the password opens it (shows the newest snapshot). If the test
  fails, the plan goes back to Backrest's rclone config automatically and the result window says why.
- **Backrest import uses your rclone config** (2026.12.04.07): the import wizard copies each plan's remote from
  Backrest's rclone.conf into yours (an identical one is reused; a different one with the same name is copied as
  NAME-backrest) — on by default, with a checkbox to keep Backrest's file instead.
- Plans imported by an older version: on start-up the app offers (once) to switch them all to your rclone config.
- **Backrest plans and remote renames** (2026.12.04.06): renaming a remote can also rename it in the rclone config
  your imported Backrest plans use, and those plans are updated with everything else.
- **🔗 Use This Computer's rclone Config…** (☰ Actions on a ⟵ Backrest plan): copies the plan's remote from Backrest's
  rclone.conf into yours (under a new name if yours already has a different one with that name) and switches the plan
  to it, so Remote Setup's edit, test, reconnect and rename cover it. Backrest's file isn't changed. Plans that use
  your config keep it owned by you after root runs refresh a login token.
- **Renaming a remote updates everything that uses it** (2026.12.04.05, Remote Setup → Rename): mounts (unit
  rewritten and restarted), sync jobs (script, cron line or real-time service), restic / borg / kopia / tar jobs
  (scripts, check scripts, kopia connection files), Backrest plans that use this computer's rclone config, and
  scheduled config backups — with a report of what changed.
- **A remote's own menu** (Remotes & Discovery): Enter on (or click) a remote for Edit, Test, Reconnect, Rename,
  Copy, Mount, Sync, Find backups, the classic `rclone config`, and Remove.
- **A sync job's own menu** (2026.12.04.04, Real-time Sync & Jobs page): Enter on (or click) a job for ▶ Sync this
  job now, ✏️ Edit, 🔄 Restart its real-time service (real-time jobs), ♻️ Rebuild the two-way baseline (two-way jobs),
  🧷 its .sync markers, 📜 its script, 🗑 Remove, 🧨 Remove & wipe its remote copy (jobs with a remote side). A running
  sync's row offers ⏹ Safely stop. ☰ Actions is unchanged.
- **Pre-sync steps** (2026.12.04.03, the sync job's Add / Edit form → 🗄️ Pre-sync Steps / Detect Databases…): dump
  databases before a sync, like the backup jobs. Only for one-way sync or copy from a folder on this computer, run by
  hand or on a schedule no more often than every 3 hours — not two-way, not real-time.
- **Home page** split in half: the welcome text on top, and running jobs, backup health and sync jobs below in their
  own scrolling area.
- **Home page** (2026.12.04.02): a 🔁 Sync jobs table (status and last run of each) under 📋 Backup health; the
  shortcut buttons at the bottom are gone (the menu covers them) — Notifications & Alerts and Change Theme remain;
  the welcome text keeps a minimum height and scrolls.
- **📏 Measure Repository Sizes** moved to ☰ Actions on the restic / borg / kopia / tar pages; each page has a
  **Size (growth)** column next to Health.
- **A job's own menu** (2026.12.04.01): pressing Enter on (or clicking) a job lists only what applies to that job —
  ▶ Back up this job now, ✏️ Edit this job, snapshots, restore, prune, check, drill, unlock, repair… — and acts on it
  directly. Page-wide actions (add a job, import from Backrest, find existing repos) stay in ☰ Actions.
- Pre-backup Steps left both menus: they're set up in the add / edit job forms.
- **🛠 Repair Repository** (2026.12.03.57, ☰ Actions on the restic page, also for ⟵ Backrest plans): `restic repair
  index` (or `rebuild-index` on older restic), the slow read-every-pack variant, and `repair snapshots --forget` for
  data that's truly missing — stale locks are removed first and a check can run afterwards. When a backup, prune or
  check fails with an index error, the app offers the repair, and the Health column shows "index damaged".
- **Step-by-step repair** (2026.12.03.58): the repair is three steps — repair the index, repair it reading every
  stored file, repair the snapshots — each shown with its pros and cons. When a step (and the check after it) doesn't
  fix the repository, the app offers the next step; nothing escalates without your OK.
- **Prune and checks clear stale locks** (2026.12.03.56): Prune and Repository Check started from the app first remove
  stale restic locks (left by a killed run; locks in use are never touched — for borg only when no other borg runs on
  this computer). With 🔓 Unlock Repository → Always, scheduled prunes and checks do the same. Existing scripts are
  updated automatically (Backrest plans once the app has your sudo password).
- **🔓 Unlock Repository** (2026.12.03.54, ☰ Actions on the restic page — also for ⟵ Backrest plans — and the borg
  page): remove stale restic locks (safe), remove all locks, or break a borg lock; shows the lock count before and
  after. **Always unlock** option: removes stale restic locks (or a leftover borg lock when no other borg runs on this
  computer) before each backup.
- **Health column** on the restic (including ⟵ Backrest plans), borg, kopia and tar pages (2026.12.03.53): ✅ ok and
  how long ago, ⚠️ overdue, ❌ last run or check / drill failed, ○ never run — the same rules as the home page.
- **Discord message types** (2026.12.03.53, Notifications → Configure): choose failures, warnings and/or successes.
  Backrest plans now also send ✅ completed (with a short summary) and ⚠️ finished-with-warnings messages, and their
  pre-backup step alerts reach Discord. Existing scripts are updated automatically.
- **🗄️ Pre-backup Steps / Detect Databases…** button in the add and edit forms (2026.12.03.52) for restic, borg,
  kopia and tar jobs and Backrest plans: set up database dumps while creating or editing the job — detection uses
  the folders currently in the form, ▶ Test works before saving, and nothing is written until you press Save.
- **🔍 Detect databases** (2026.12.03.50, ☰ Actions → Pre-backup Steps): finds running Postgres / MySQL / MariaDB
  containers that belong to the job — by their compose project folder, a folder named after the container, or their
  data being inside the job's folders — reads the user name from the container's settings or the compose / .env
  files, and adds the dump steps you tick. Warns when the job backs up a database's live files, and about databases
  in compose files that aren't running.
- Pre-backup Steps is now a small menu with **▶ Test the steps now** at the top; MySQL / MariaDB dumps can use an
  app user (its own database) when there's no root password.
- **🚦 Limits & Conditions** (2026.12.03.49, ☰ Actions on the restic / borg / kopia / tar pages and for Backrest plans):
  upload and download speed limits, low CPU / disk priority, and — for scheduled runs — only run between certain
  hours, skip on battery, skip on a metered connection. Backup Now in the app ignores the skip rules.
- **🧪 Restore Drill** (2026.12.03.49): restores random files from the newest backup into a temporary folder and
  compares them with the files on this computer (files changed since the backup are reported, not failed); run now or
  on a schedule (monthly by default). Failures are notified; the last result shows in the home page's health table.
- **📋 Backup health** (2026.12.03.48, home page): every job's last success, age, overdue warnings, repository size
  and growth, last check / drill result.
- **🔔 Notifications** (2026.12.03.48): ntfy, Gotify or email for failures, optionally successes, overdue backups
  and a weekly digest (alongside the existing Discord webhooks).
- **🔍 Find / compare snapshots** (2026.12.03.48, snapshot browser): search every snapshot for a file name, see which
  snapshots contain it, and compare two snapshots (added / removed / changed).
- **🗓 Retention Preview** (2026.12.03.48): shows which snapshots a prune would keep and which it would remove,
  before anything is deleted.
- **🗄 Pre-backup Steps** (2026.12.03.46): dump PostgreSQL / MySQL / MariaDB containers (e.g. Immich, Nextcloud) or
  run your own command before each backup; keeps the newest N dumps; optionally skip the backup if a step fails.
- **🩺 Repository Check** (2026.12.03.46): run `restic check` / `borg check` / `kopia snapshot verify` now or on a
  schedule (monthly by default), optionally reading a percentage of the data.
- **`--self-test`** (2026.12.03.46): checks the installation, tools, jobs, scripts, timers and password files and
  prints a report.
- **Borg / kopia / tar parity** (2026.12.03.45): job checklist for Backup Now, ⚡ running indicator, progress window
  with Cancel, and the snapshot browser with restore.
- **Progress for timer-started backups** (2026.12.03.44): open the same progress window (with Cancel) for a backup
  that a schedule started.
- **Live progress in the jobs table** (2026.12.03.43) and a **Running now** panel on the home page (2026.12.03.42).
- **Backup Now / Edit Jobs pickers** (2026.12.03.40–.42): every action asks which job(s) in a pop-out; Backup Now
  lets you tick several jobs or run them all. Pages are now for monitoring; all actions live in ☰ Actions, and
  Enter on a row opens that row's actions.
- **Snapshot browser** (2026.12.03.34, restic jobs and plans imported from Backrest — View Snapshots / Restore…):
  all snapshots (date, host, paths, tags, size); open one and browse its folders and files inside the app; restore
  the **whole snapshot, a folder or a single file** to a separate folder or back to its original location (for
  Backrest plans: the real folders behind /sonarr etc.), choosing what happens to files that already exist. Restores
  run in the progress window (with Cancel).
- **☰ Actions menu on busy pages** (2026.12.03.33): pages with many buttons keep just the most used ones (the
  first "add" and "run" button) plus **☰ Actions…**, which opens a menu like the main one — groups (Add & Import,
  Run, View & Check, Change & Settings, Maintenance, Remove & Stop), then the actions, with Back.
- **Backup progress window:** a progress bar with percentage, files / size done and ETA (restic), the live log,
  and **⏹ Cancel Backup** (click twice) — stops the backup cleanly; restic removes its lock and the next run
  carries on. **Hide** keeps it running; the status bar shows its progress and **p** reopens the window.
- **🔑 Password / Key…** for restic repositories (2026.12.03.30, Restic page and Backrest migration page): change a
  repository's password, or replace its key (add a new key, check it, remove the old one), or list its keys.
  A strong random password can be generated; it's checked before anything old is removed, every stored copy
  (all jobs using that repository) is updated, and it's shown once so you can save it.
- **Import from Backrest** (2026.12.03.28; since .31 a button on *Restic: Backups & Schedules*, where the
  migrated plans are listed and managed alongside your own restic jobs): finds the Backrest container (Docker / Podman) or
  takes a config path and `host:container` mappings, reads its plans (repository, password, folders, excludes,
  schedule, retention), checks each repository as root and finds Backrest's last snapshot, then creates a root
  restic job per plan that uses the same repository, password, host name, tags **and paths** — the container
  paths are recreated for the backup only, in a private mount namespace — so the snapshot history continues
  and nothing is uploaded again. Run, dry run, snapshots, restore, edit, timer on/off and logs.
  **📥 Import Backrest config.json…** (2026.12.03.29) starts from the config file: the container's mappings are
  used when a running container uses that file, otherwise you fill in pre-filled `host:container` lines.
  Relative plan paths and each plan's Discord webhook are carried over.
- **ZFS pools** (2026.12.03.26): **🧹 Remove Missing / Unwanted Pool…** forgets a pool whose disk is gone (or
  detaches a healthy one), optionally disabling its fstab entries and snapshot schedules; **🩺 Pool Status** and
  **📥 Import a Pool…**. Pools that aren't ONLINE are flagged in the table.
- **WireGuard: VPN Tunnels** (2026.12.03.23, SSH / Security): create a server or client tunnel, import a provider's
  `.conf`, add devices (config file + QR code for phones), and **deploy** a server's peers to your SSH hosts
  (installs wireguard-tools there if you allow it, copies the config to `/etc/wireguard`, starts it). **Routing**
  decides what uses the tunnel: everything (optionally keeping your LAN direct), only certain networks / hosts,
  only the tunnel network — and optionally only certain Linux users' traffic, with a kill switch. Private keys
  stay root-only in `/etc/wireguard/<name>.key`. Firewall port and NAT / IP forwarding are opt-in with warnings.
- **SSH: Remote Health Monitor**: CPU, load, memory, disks, network throughput, GPU (NVIDIA / AMD) and
  temperature for the hosts you opt in (and this computer), refreshed every 5–60 s while the page is open.
  Nothing is installed on the hosts.
- **Remote Setup (rclone config)…** on the Remotes page: add a remote with forms built from rclone's own list of
  storage types and options (providers, required fields, passwords, advanced options; browser logins handled,
  including on headless servers), edit a remote's settings, test, reconnect, rename or copy — or open the
  classic `rclone config` in the terminal.
- **Disks & Partitions** (2026.12.03.22, Filesystems & Volumes): every disk, partition, LVM volume and ZFS volume
  with its stable name (`/dev/disk/by-id/…`, `/dev/zvol/…`), kernel name, size, filesystem, label and mounts.
  New partition table (GPT/MBR), add / delete partitions, format (ext4, xfs, btrfs, exFAT, FAT32, NTFS), wipe
  (signatures, first 10 MiB or the whole device with `dd`), a terminal partition editor, and mount via fstab.
  Partitions are made with `parted`; `dd` is only used to erase.
- **New ZFS volumes** can be partitioned, formatted and added to fstab straight after creating them.
- **➕ Add Mount…** on the fstab page replaces the separate SMB / NFS buttons and adds **local drives,
  partitions and ZFS volumes**: they're listed with size, filesystem, label and kernel name, and fstab gets
  the stable `/dev/zvol/…` or `/dev/disk/by-id/…` name (or UUID), with `nofail`.
- **Ownership & Permissions** (Filesystems & Volumes): see the owner, mode and ACLs of a file or folder and
  apply a preset — private, readable by all, team folder (setgid), website files, anonymous share, drop folder,
  read-only archive, scripts, container data, SSH folder repair, or custom. Shows the commands and how many
  files they touch first; recursive changes never cross into other drives or follow symlinks.
- **Boot disk & home protection:** partitioning, formatting, wiping, deleting partitions, recursive
  ownership/permission changes, mounting over a folder and mirror / two-way sync jobs refuse devices and
  folders that hold the system, /boot, EFI, /home, your home folder or swap (and system folders) unless you
  tick an override — device and folder changes also need the name typed. Mounted devices can't be changed.
- **Scheduled config backups** (2026.12.03.21, *Config Backup & Restore*): back up backupmanager's settings on a
  timer to any number of rclone remotes and local folders (USB drive, second disk), optionally encrypted with a
  passphrase (AES-256 via gpg). A folder on a separate drive is skipped and reported while the drive isn't
  mounted. **Run Now**, **Last Run** log, and Discord alerts on failure (the job's own webhook or the global one).
- **Rotation for config backups:** each schedule keeps the newest N archives per destination and/or deletes ones
  older than N days — only its own archives, never the newest. **🧹 Prune Old Backups…** does the same by hand
  for the folder you're viewing (only this computer's backups), with a list to confirm first.
- **Restore asks for the passphrase** whenever an archive is encrypted — also when it was renamed without
  `.gpg` — and asks again after a wrong one.
- **ZFS / Btrfs snapshot rotation:** schedules can also delete automatic snapshots older than N days (besides
  keeping the newest N), and have **✏️ Edit** (schedule and limits) and **🧹 Prune Now** (rotate without taking
  a snapshot). Rotation only touches that schedule's own snapshots.
- **rsync** (2026.12.03.20): a new *Rclone / Rsync → Rsync: Sync & Copy Jobs* page, and a **Tool** choice
  (rclone / rsync) in the sync job editor. rsync jobs copy between local folders, other disks and SSH hosts
  (`user@host:/path`), as a mirror (`--delete`) or a copy that never deletes, with the same triggers
  (manual, real-time, scheduled), `.sync` safety markers (checked over SSH too), locks, logs and Discord
  alerts as rclone jobs. **🧪 Preview (dry run)** shows what would be copied or deleted first. The help
  for Remotes, Sync Jobs and rsync explains when to use rclone and when rsync.
- **Per-job Discord webhooks:** each sync job can use its own webhook, the global one, or `off`.
- **OS Error Alerts** (Logs & System): Discord messages for new system-log errors, failed services, disks
  over a threshold and unhealthy ZFS pools, checked by a user timer, each problem reported once, with ignore
  patterns, a preview and a test message.
- **Find Existing Repos…** buttons on the Restic, Borg, Kopia and Tar pages open the backup finder filtered to
  that kind (new *Show:* filter on Find Existing Backups).
- **Remotes & Discovery:** a panel under the table shows, for the highlighted remote, what's mounted where
  (and whether it's mounted), every sync job using it (direction, tool, mode, schedule, last run) and the
  backups stored on it.
- **🧨 Remove & Wipe Remote…** (Real-Time Sync & Jobs): removes a job and deletes its remote copy — only
  rclone remotes / SSH hosts, never local folders or a whole remote; shows the size first, lists other jobs,
  mounts and backups using that place, and needs the job name typed to confirm.
- **Backup progress:** *Backup Now* opens a live progress window — a real percentage and ETA for Restic, and
  an activity bar with elapsed time and live output for Borg, Kopia and Tar. *Hide* keeps it running.
- **Menu reorganised** (2026.12.03.19): categories are now *Rclone / Rsync*, *SSH / Security*, *Backups*
  (Config Backup is also listed here, as well as under Logs & System), *Filesystems & Volumes* (now with
  fstab and rclone systemd mounts) and *Network Shares*. Choose a category in the menu to see its
  utilities, with **‹ Back to Main Menu** at the top (2026.12.03.25; Esc / ← also go back).
- **System Check page** (Logs & System): every tool backupmanager can use, whether it's installed, the
  package name on your distro, what it's for and which pages need it, with Install All Missing / Install
  Selected. The ⚠️ button in the top bar now opens it.
- **Sync jobs show their tool** (rclone sync / bisync / copy, or rsync) in a new *Tool* column.
- **Anonymous read & write shares:** SMB shares now offer *Anonymous access: Off / Read-only / Read and write*
  on the first screen; NFS exports offer *Anonymous read-only* and *Anonymous read & write*. Both show a
  stronger warning for read & write that must be confirmed.
- **SSH hardening:** blocking by IP address now warns that the computers you SSH from need static / reserved
  IPs, and asks you to confirm it.

**Fixed**
- 2026.12.04.27: removing a config backup schedule left the sync job made for it behind; it's now removed too, and
  leftovers from earlier are offered for removal when the app starts.
- 2026.12.04.22: "Also protect the config backups" popped up after every schedule save; it now only appears when the
  schedule saves to this computer alone (no remote), and not again after "No thanks".
- 2026.12.04.16: config backups to a remote failed when the folder didn't exist there yet. The folder is now created
  before uploading (2026.12.04.17: on Seafile, where the first folder is a library, it's made inside an existing
  library — My Library if there is one — when a new library can't be created, and the schedule is updated), checked as soon as a schedule is
  saved, and an empty / missing folder no longer counts as an error when listing or rotating.
- 2026.12.04.13: renaming or copying a remote failed with "command config needs 0 arguments maximum" — rclone has
  no rename / copy command (only its interactive menu does), so the app now edits rclone.conf itself (a backup is
  kept as rclone.conf.bak-backupmanager; password-protected configs are refused).
- 2026.12.04.08: changing a remote gave little or no feedback (and a rename asked to scan for backups instead of
  confirming) — editing, renaming, copying, reconnecting, creating a remote and switching Backrest plans to your
  rclone config now show a notification and a result window (2026.12.04.09: also when there's nothing to switch).
- 2026.12.03.55: the progress window's red button said "Cancel Backup" for checks, restores, drills and
  tests too; it now names the task (Cancel Check, Cancel Restore…).
- 2026.12.03.54: Limits & Conditions with only speed limits (no hours / battery / metered rules) wrote a
  file with a bash syntax error, so those jobs' backups failed to start.
- 2026.12.03.51: Check for Updates could report the previous version for a few minutes after a push
  (GitHub's file cache); it now asks for the newest commit directly.
- 2026.12.03.38: Backup Now crashed with "object Worker can't be used in 'await'".
- 2026.12.03.36: a stylesheet error (invalid border type) stopped the app from starting.
- Backup Now / Prune Now for restic jobs did nothing, and Backup Now for plans imported from Backrest crashed
  ("object Worker can't be used in 'await' expression") (2026.12.03.38).
- Backup Now, Prune and Restore for plans imported from Backrest left the app for the terminal; they now run in
  the in-app progress window (live progress and log), and View Snapshots opens in a window (2026.12.03.32).
- Removing a SUSPENDED ZFS pool (its disk vanished) hung the terminal: ZFS blocks every command on such a pool,
  so backupmanager now explains the way out (re-attach the disk, or reboot) instead, and never waits more than
  90 s for an export (2026.12.03.27).
- The menu's highlighted entry was an unreadable coloured block in some themes; it's now a solid bar with
  automatically contrasting text (2026.12.03.24).
- Snapshot rotation for a schedule named e.g. `web` could delete snapshots of a schedule named `web-2`
  (2026.12.03.21).
- Buttons no longer show a "notch": their frame is now drawn with rounded box lines (like the text boxes)
  instead of half-height block characters that many terminal fonts draw offset.
- SMB share wizard (2026.12.03.18): **"Allow anonymous READ-ONLY access"** is now on the first screen of Share a
  Folder / Edit, right under Read-only.
- If backupmanager.py is replaced by a newer version while the app is open, it says so and offers
  **⟳ Restart** (a running window keeps its old code until restarted).
- SMB share wizard (2026.12.03.17): anonymous read-only access is now a visible checkbox ("Also allow
  ANONYMOUS READ-ONLY access") instead of an entry hidden in the Access dropdown.
- **Local / remote badge** (2026.12.03.16): the top bar shows whether you're on this machine or a remote one,
  with the remote's name and IP.
- **Deploy to Hosts / start at SSH login** (2026.12.03.15): install or update backupmanager on several hosts at
  once, add a `backupmanager` command, and optionally ask or start it whenever you `ssh` in (safe for scp,
  rsync, sftp and tmux); **Remove from Host** undoes it.
- **Manage Remote System** (2026.12.03.14, SSH → Open a Session): installs/updates backupmanager on a host over
  SSH and runs it there, so every page works on that machine; plus a per-host version column.
- **Anonymous read-only SMB shares** (2026.12.03.13): named users keep write access, anyone else can read
  without a password — with a security warning to confirm, a permissions check, and a note that Windows 11
  Pro blocks guest connections by default.
- **Network Shares** category (2026.12.03.11): an fstab editor with guided SMB and NFS mounts (tested before
  saving, root-only credentials, boot-safe options, verified changes with automatic backups and restore), and
  guided SMB (Samba) and NFS sharing of local folders with distro-aware services and SELinux setup. Firewall
  rules are opt-in only (2026.12.03.12): off by default, with a warning and the exact rule shown first.
  New dependencies, checked like the others: cifs-utils, NFS client, smbclient (share listing), Samba, NFS server.
- **Tool Updates page** (2026.12.03.10, Logs & System): installed vs distro vs upstream versions for
  rclone, restic, Borg, Kopia, ZFS, btrfs-progs and the other tools, with distro-aware update commands,
  breaking-change warnings (Borg 2 held back, ZFS module/tools mismatch and `zpool upgrade` on boot
  pools, rclone < 1.66 / < 1.76), a once-a-day background check, and restarting mounts and real-time
  syncs after an rclone update.
- **.sync markers with identity** (2026.12.03.8): markers now carry an id that's recorded per
  folder, so a lost marker (unplugged drive, dropped rclone mount) or a replaced one blocks syncs and
  backups instead of being silently recreated. New **🛟 Lost .sync Markers…** dialog to review and
  re-establish them; **Create Missing .sync Markers** no longer creates folders and refuses spots
  where a drive or mount should be. Existing plain markers are upgraded automatically the first time
  they're seen, and existing sync scripts are regenerated on start (root-scheduled ones: Edit → Save
  once). Discord alerts and Last Run say whether a marker is missing, LOST or REPLACED.
- **Re-check Markers / Lost .sync Markers…** (2026.12.03.9) now show a pop-up when they start and
  finish, check every location at the same time with a 25-second limit each (a hung mount or slow
  remote is reported as "couldn't check" instead of stalling everything), and Lost .sync Markers
  always opens a list of every location's status, even when nothing is lost.
- **Arch, Red Hat and Debian support** (2026.12.03.7): the dependency installer knows which
  distro it's on. RHEL-family systems get EPEL enabled first; Arch uses `pacman --needed` and an
  AUR helper (paru/yay) for Kopia and ZFS; tools that need a third-party repo or a live ISO say so
  instead of failing. Cron's service is started under the right name (cron / crond / cronie).
  Files written to `/etc` (snapshot timers, restored config, SSH hardening) are relabelled on
  SELinux systems. First-run setup installs the right pip/venv package per distro. About shows the
  detected distro.
- **Config Backup & Restore** (Logs & System): one archive, optionally gpg-encrypted, with the
  app's settings, repository passwords, `rclone.conf`, generated units and scripts, SSH config and
  keys, and snapshot timers — saved locally or to a remote, restored with a preview, `.bak` copies,
  home-folder path fixes and re-enabled services.
- **Sync jobs rebuilt:** one script per job (folder of your choice) instead of one combined
  `rclone-sync.sh`; each job runs manually, in real time (watching Path 1, Path 2 or both, with its
  own delay / max wait / remote check interval) or from your or root's crontab. Pick "Local
  folder" or a remote for each side and type the path. `.sync` markers are required — and can be
  created — on **both** sides. A **Last Run** column shows what each job last did (files changed,
  direction, next remote check). Existing setups are converted automatically.
- **Sync-loop guard:** syncs, copies and new mounts that would sync a remote onto itself through
  an rclone mount are refused.
- **Mounts:** pick the remote from a list, start from a performance preset (large media, music &
  photos, documents, many small files), and see the journal if a mount fails to start.
- **Remotes page:** Mount Selected Remote… and Sync Selected Remote… buttons.
- **Backups:** several source folders per job, and several destinations per job, for Restic,
  Borg, Kopia and Tar (see Features).
- **Two-way sync with Seafile and similar remotes:** optional checksum comparison for remotes that
  can't report modification times; a warning when saving explains the limitation.
- **SSH → Open a Session** utility, plus an Open SSH Session button on the main SSH page.
- **Updates from GitHub:** at start-up (at most once a day, can be turned off) backupmanager checks
  this repository for a newer version and shows an "⬆ Update" button; Logs & System → Check for
  Updates shows what's new and downloads/installs it, keeping the old file as
  `backupmanager.py.bak-<version>`, then restarts.

**Fixed / changed**
- One menu instead of the Category and Utility dropdowns: click **☰ Menu** in the top bar (or
  press `m`), hover or arrow over a category to see its utilities, click or Enter to open one.
  The page you're on is shown in a purple box in the middle of the top bar.
- **Themes:** 🎨 Theme in the top bar (live preview, remembered): **Windows 95 / 98** (silver
  windows on a teal desktop, bevelled buttons, sunken fields, navy title bars), **DOS / Norton
  Commander**, **Amber Terminal**, **Green Phosphor**, plus Textual's own (default dark/light, Nord,
  Dracula, Gruvbox, Tokyo Night, Catppuccin, Monokai, Solarized Light).
- **Home page** on start-up with a short introduction and shortcuts; **❓ Help** (or `F1`) explains
  every page; **ℹ️ About** shows the version, paths, license and the tools it builds on.
- Mount unit names are always safe and unique (no more `rclone-mount-nas:.service`); old ones
  are renamed on start-up.
- Two-way sync recovers by itself from a run that was stopped part-way (stale lock, damaged
  state); "Force Bisync --resync" is now "Rebuild Two-Way Baseline…" with a warning that it
  brings back recently deleted files.
- Folder browser: "Select" picks the highlighted folder; the Up button no longer crashes.
- SSH hardening no longer crashes when the password exception list is a single address
  (e.g. `192.168.1.4/32`).
- Copy buttons check the clipboard really changed (and say so if not); dependency dialogs gain
  "Show in Terminal".
- Crash opening the sync job editor fixed; long checkbox labels and page headers no longer get
  cut off.
- Text boxes and dropdowns use plain rounded borders, so they no longer look notched in terminal
  fonts that draw Textual's block-character borders unevenly.
- Restic retention is grouped per job (host + tags), so changing a job's folders doesn't leave an
  old snapshot history behind.
- New dependencies, checked like all others: `gpg` (tar and config backup encryption — it was
  listed twice before), `cron` (scheduled syncs), a clipboard tool on desktop sessions.

**After upgrading:** open each sync job with **Edit** → **Save** once so its script picks up the
latest fixes (user-level sync scripts are refreshed automatically on start). Do the same for each
backup job so its script checks marker ids too.
