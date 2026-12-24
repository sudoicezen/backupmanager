# Mistakes we keep making

Read this before changing or reviewing code. One line per kind of mistake, with what to do instead. Keep it on one page: add to a
line before adding a new one, and take a line out when a test makes the mistake impossible (name the test in its place).
Ids are findings in the reviews of December 2026.

| The mistake | Seen in | Do this instead |
|---|---|---|
| Fixed for one engine, plan type or window; the others still had it | restic first, then Borg, Kopia and tar in later rounds; Backrest plans that never ran in a container | search for the cause first; one shared function, one test over all |
| Two versions of one action drift apart | two windows that change a password; convert, split, merge and the guide each write a job | one function per action |
| "✅" after a step that failed | put back after an undo, convert, rewrites | whoever calls something that can fail looks at its answer |
| "Couldn't look" taken for "nothing there" | containers, unreadable files, an unplugged disk that counted as healthy | three answers: yes, no, couldn't tell; the last one never deletes or clears anything |
| Checked before the run, not after | a drive that went away while files were copied | look again before another try and before saying it's done |
| A note a job keeps is forgotten when it's renamed, merged, split or converted | held backups, kept copies, breadcrumbs | one list of a job's notes, used by all four |
| Another spelling gets past a check | settings root may use from rclone | allow what's known to be safe, don't list what's bad |
| Two names for one place don't match | `/srv/repo` and `local:/srv/repo`, links, a slash at the end | compare with the shared function (`repo_key`), never with `==` |
| A folder right under `/`, or named like its parent | `/home` in Btrfs replication, `/data/nas/data` in tar | try both with every path rule |
| A warning that never ends, or comes when nothing is wrong | two-way syncs held after a change of time zone | for each warning: what ends it? what harmless thing sets it off? |
| A test leaves a setting in the worker's shared home folder; a later test there trips on it | a webhook left pointing at a stopped server: a sync test waited minutes on curl's retries, and "who should hear" wasn't asked (alerts looked set up) | put back what you change in the home folder (`finally`); a test that depends on a setting starts from a clean one; `tools/messy-home.sh` (every home starts as what a whole run left) finds them all at once, where a shuffled run found one per order |
| Tested only with the newest version of a tool | putting an old version back after a failed sync: right with rclone 1.76, refused by the 1.60 that Ubuntu 24.04 ships | run the whole suite in the copy of GitHub's system (its tools are the distribution's own) with every batch, not just before the release |
| The restore script changed in `src/`, not its copy in `tools/` | the whole suite failed an hour later on a one-second comparison | change both (`tools/backupmanager-restore.sh`), then `pytest -k restore_kit_embedded` before any long run |
| A window opened by a test, but nothing in it pressed | 📂 Browse in "Back Up Config Now" closed the app for two weeks; the user found it | a window's test goes the whole way: press its own buttons, fill it in, OK |
| A new check believed because it's green | the walk through all windows found nothing: it skipped every "Back Up…" button as if it were "Back" | put a known fault back first; the check has to find it |
| A test that depends on the order of files in a folder | a damaged file next to a name with a broken letter: passed on one computer, failed on another, and the failing one was right | a test that fails on only one computer is a finding until it's explained; put many files around the odd one |
| A limit raised in one place only | 10 minutes for each test in the local runs, 3 in three of GitHub's groups; the release before had gone red there and nobody looked | before a push: the last run on GitHub is explained, and its limits match the local ones |
| Tests started by hand, jobs started by systemd | rclone 1.60 writes its log another way then, and a mirror's stop never came; also the "copy of GitHub" was an older Ubuntu than GitHub's | tests set INVOCATION_ID as systemd does; the image is checked against "Image:" in GitHub's log |
| Found, noted, not fixed, found again | ST-16, ST-18, LA-18, RN-27 | every finding ends as fixed, decided against with the reason, or on the open list |
| A script tested in a different shell than the one that runs it | the weekly check's version step passed its tests under plain `bash -c`; GitHub runs `bash -eo pipefail`, where a newer tool ended the step before it said so | run a script in a test exactly as its real runner does (flags, shell, folder) — for GitHub steps, `GH_BASH` in tests/test_weekly_check.py |
| A check whose own conditions differ from a real run's, so its failures are its own | the first messy-home run: 113 failed, 34 of 35 in three files only because the wall's fresh `/tmp` gave the temp folders the names the earlier run's had, and the kept settings knew them; it also crashed on a link two homes shared, and lost a worker's home when a test left a thread running | before trusting a check's red, rerun a few of its failures with the check's own difference taken away (here `--basetemp`); a check gets tests for each such case (tests/test_check_tools.py, tests/test_messy_home.py) |
| A list of plans believed instead of the code | road map no. 15 was told to the owner as still to do, two days after it was built; again 2026-12-20: "cap the Textual users get" and "a weekly run on the newest Textual" proposed as new, both had existed for weeks (`TEXTUAL_SPEC`, the `newest-textual` job) | tick it in the commit that builds it; **before proposing** anything to the owner, not only before building it, `grep` the code and `.github/` for it |
| Only the tool versions here were tried; a newer one changed what it accepts | restic 0.20 refused a copy with a snapshot and a tag (here 0.16.4, so never seen; GitHub's newest-tools run found it) | keep the newest tools here too and run the real runs with them before a release |
| A window looked at after a fixed pause | three screen tests red on GitHub's busy computers: a folder browser lists in a thread no pause notices | `on_top(app, pilot, Kind)` from conftest, never a pause alone |
| A service's state read as the feature's | `systemctl is-active ufw` says active with ufw turned off | read the tool's own setting (`ENABLED=` in /etc/ufw/ufw.conf) or ask its status |
| A test that leaves something in the shared home | a test made `~/.bashrc` a link into its own temp folder; in a home kept for the next run the link pointed nowhere, and two later tests couldn't write `~/.bashrc` | a test takes away what it put in the home (a fixture), or uses its own folders (`monkeypatch.setattr(BM, "SYNC_LOGS_DIR", tmp_path / …)`) |
| A test reads every job's log in the shared home | the two-way-sync test read the whole day's sync log; another test's job had logged a file name that isn't UTF-8, and the read broke (full run, 2026-12-23) | read only your own job's lines (`[jobid]`), with `errors="replace"` |
| A test run whose count line was never printed | `-q` given twice (`pt.sh` has one already) hides pytest's "N passed" line; the run looked fine but gave no result | one `-q`; read the line with the numbers before calling a run green |
| Sped up a test by running its tool in parallel, without looking at memory | ShellCheck three at a time, ~1.8 GB each: with the other workers a 15 GB computer ran out of memory and a test worker was killed | measure a tool's memory before running several at once; time limits are cheaper than parallel runs |
| A test waits for any window or question, not its own | the markers test and the ZFS delete test stopped at the first question on screen; in a home where the app ran before, a start-up question came first and the test read the wrong one (shuffled and messy-home runs, 2026-12-23) | wait until the window holds what the test is about (its own path or name), then read it |
| A kept home used days later, with its clock notes | the app and the job scripts saw a home last used 3 days before (with runs seconds apart) as a clock that jumped, and held every clean-up by age: two tests failed only in the messy-home run (2026-12-24) | conftest drops the clock notes from a kept home; a note that says when it was made belongs to the home's age, not to the mess |

## Before a fix

1. Is it on this page, or in `docs/DECISIONS.md`? Search both, and the code's history.
2. Does a Linux tool already do it (`docs/LINUX_TOOLS.md`)? What do the tool's own documentation and other well-kept projects do? And what
   can two tools do together that neither does alone? Look at what each already knows or writes down: restic names a file by
   its checksum, so `sha256sum` can check a repository without the password. Discover before inventing.
3. Not sure, or the second try didn't hold? Say so, look outside or ask, and don't try a third guess.
