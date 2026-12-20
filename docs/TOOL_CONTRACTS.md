# What we rely on in the programs we use

backupmanager writes scripts that run rclone, restic, Borg, Kopia and rsync, and reads what they answer. Each line here is one thing a
feature depends on. When a program changes it, that feature breaks, often without a word.

**Rules**
- No line without a test. `tests/test_tool_contracts.py` runs the real program for each id; a test checks that the two match.
- The tests run with the oldest version people get (Ubuntu's own) and with the newest one (`tests/newest-tools.txt`, fetched by
  `tools/newest-tools.sh`; the same list here and on GitHub), and as on a schedule (`INVOCATION_ID` set).
- Found a new habit of a program? Add the line and its test first, then fix the script.
- Prefer, in this order: an exit code, output made for programs (`--json`, `--use-json-log`, `--differ FILE`), and only then log text.

Basic Linux tools (find, stat, sed…) are in [LINUX_TOOLS.md](LINUX_TOOLS.md).

## rclone

Oldest we support: 1.60 (Ubuntu 24.04 and 26.04). Two-way syncs need 1.66.

| Id | What we rely on | Who needs it | What differs |
| --- | --- | --- | --- |
| RC-1 | A log line on the screen is `DATE TIME LEVEL : NAME: TEXT` | the word about a mirror whose files changed at once; "the earlier one was put back" | 1.60 drops the date and writes `<5>NOTICE:` when `INVOCATION_ID` is set (every run by systemd). Newer ones go by `JOURNAL_STREAM`. A sync's script passes neither on |
| RC-2 | `--log-file` always has the form of RC-1 | counts, the list of changed files, what's put back | nothing so far |
| RC-3 | `--dry-run` says "Skipped copy as --dry-run" and "Skipped delete as --dry-run", a line for each file | how many files a mirror would delete or replace, before it does | nothing so far |
| RC-4 | Exit code 3: no such folder; 4 or 3: no such file | "there is no lock" against "couldn't look" | nothing so far |
| RC-5 | `--backup-dir` moves the old version aside BEFORE the new one has arrived | the put-back after a failed run | all versions do |
| RC-6 | `move` out of a folder inside the one it goes to: refused with "overlapping remotes", or done | the put-back (it copies when refused) | 1.60 refuses, newer ones do it |
| RC-7 | `--files-from-raw` takes names with spaces at the ends, `#` and `;` as they are | every run over a list of files | nothing so far |
| RC-8 | `check --differ FILE` writes the names that differ, one a line | files damaged by a power cut | nothing so far |
| RC-9 | A source file that can't be read: exit code not 0, and a mirror says "not deleting files as there were IO errors" | a mirror never deletes after a half-read source | nothing so far |
| RC-10 | `--max-delete N` stops a mirror with exit code not 0 | the last brake against mass deletion | nothing so far |
| RC-11 | `lsf` with a separator gives size, time and name in the order asked for | comparing sides, half-sent files | nothing so far |
| RC-12 | `backend features` is JSON with "Move" and "Copy" | whether a storage can keep old versions | nothing so far |

## restic

Oldest we support: 0.16 (Ubuntu 24.04).

| Id | What we rely on | Who needs it | What differs |
| --- | --- | --- | --- |
| RE-1 | No repository: exit code 10, or "Is there a repository at the following location" | making a new repository only when there really is none | 0.16 has exit code 1 only, so its words count |
| RE-2 | A wrong password: exit code 12, or "wrong password" / "no key found" | never a new repository beside the old one; the alert's reason | 0.16 has exit code 1 only |
| RE-3 | A file that can't be read: exit code 3, and the snapshot is made | "backed up, but some files couldn't be read" | nothing so far |
| RE-4 | `snapshots --json` is a list with `id`, `short_id`, `time`, `tags`, `hostname`, `paths`; with nothing in it, `[]` or `null` | which backups there are, how old, whose | the time ends in `Z` or `+02:00` |
| RE-5 | `--tag a,b` means both tags, `--tag a --tag b` one of them | snapshots marked to be kept | nothing so far |
| RE-6 | `tag --add` gives the snapshot a new id; `original` holds the first one | finding a kept snapshot again | nothing so far |
| RE-7 | `forget` removes nothing without a keep rule, and never one named by `--keep-tag` | retention, snapshots marked to be kept | nothing so far |
| RE-8 | The help of `forget` says "unlimited" beside `keep-last` when it takes that word | "keep all" | older than 0.16 doesn't take it: a very high number then |
| RE-9 | `--no-lock` reads while another run holds the lock, and leaves none | looking without getting in the way | nothing so far |
| RE-10 | `ls --json`: one JSON object a line, files with `path`, `type`, `size` | the backup browser, restore drills, the restore script | nothing so far |

## Borg

Oldest we support: 1.2 (Ubuntu 24.04). Borg 2 is another program in many ways and isn't supported.

| Id | What we rely on | Who needs it | What differs |
| --- | --- | --- | --- |
| BO-1 | No repository: "does not exist"; a folder with something else in it: "not a valid repository" | making a new repository only when there really is none | nothing so far |
| BO-2 | Exit code 1 is a warning and the archive is made; 2 and up is an error | "finished with warnings" against "failed" | 1.4 can give finer codes (100 and up for warnings), only when `BORG_EXIT_CODES=modern` is set |
| BO-3 | `list --json` has `archives` with `name` and `time`, and `repository` with `id` | which backups there are | nothing so far |
| BO-4 | `prune --glob-archives` leaves every other archive alone | several jobs in one repository | nothing so far |
| BO-5 | `diff` starts a missing file's line with "removed", a space and more, then its path | "are files missing since last time?" | nothing so far |
| BO-6 | A lock that stays: "Failed to create/acquire the lock … (timeout)" | "busy" against "can't be reached" | nothing so far |
| BO-7 | `config REPO additional_free_space 64M` is kept in the repository's `config` file | a full drive never gives a broken backup | nothing so far |

## Kopia

| Id | What we rely on | Who needs it | What differs |
| --- | --- | --- | --- |
| KO-1 | "Created snapshot with root … and ID …" for each one made | checking that it really is in the repository | nothing so far |
| KO-2 | `snapshot list --json` is a list with `id`, `startTime`, `source` | which backups there are, how old | nothing so far |
| KO-3 | `diff` starts a missing file's line with "removed " | "are files missing since last time?" | nothing so far |
| KO-4 | With `--show-identical`, `snapshot list --json` has every snapshot, also one equal to the one before | counting and checking them | nothing so far |
| KO-5 | A wrong password: "invalid repository password" | the alert's reason and what to do | nothing so far |

## rsync

| Id | What we rely on | Who needs it | What differs |
| --- | --- | --- | --- |
| SY-1 | `--itemize-changes`: `>f… NAME` for a copied file, `*deleting   NAME` for a deleted one | the list and count of changed files | nothing so far |
| SY-2 | `--max-delete` reached: exit code 25 and "Deletions stopped due to --max-delete limit" | the brake against mass deletion | nothing so far |
| SY-3 | A source folder that can't be read: exit code 23, and nothing in its copy is deleted (what's really gone elsewhere may be) | a mirror never deletes what it couldn't look at | nothing so far |
| SY-4 | `--backup-dir` with `--delete` keeps replaced and deleted files | kept copies | nothing so far |
| SY-5 | The first line of `--version` has the number, three parts | a remote path with spaces (needs a flag before 3.2.4) | nothing so far |
