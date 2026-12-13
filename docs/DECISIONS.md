# Design decisions

Why the app works the way it does, when the choice wasn't obvious. Each entry says what was chosen, what was given
up, and what it means for people already using the app. Newest first.

---

## Scheduled syncs run on systemd timers, not cron (decided 2026-12-13)

**Status:** decided. Comes in the next release after 2026.12.10.227. Until that release is out, this section
describes the plan, not the current app.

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
- **Root syncs** don't need linger. Where the sync doesn't read your folders, `ProtectHome=` makes systemd itself keep
  it out of home folders, on top of the script's own checks. Root jobs stay sealed as before.
- **Cron is no longer needed** for new setups, so the app stops installing it for them.
- **Backups don't change.** They stay on timers only. A missed backup is a gap in your protection, so catching up after
  a power cut matters even more there. A cron option for backups would add a second path without making them safer.

### When to look at this again

If a real setup turns up where linger can't be turned on and syncs have to run without a login, the first answer is
a root sync (system timer). Cron would come back only if that doesn't fit, and then as a clearly marked advanced
choice, not as the default.
