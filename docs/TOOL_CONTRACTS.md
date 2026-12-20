# What we rely on in the programs we use

backupmanager writes scripts that run rclone, restic, Borg, Kopia and rsync, and reads what they answer. Each line here is one thing a
feature depends on. When a program changes it, that feature breaks, often without a word.

**Rules**
- No line without a test. `tests/test_tool_contracts.py` runs the real program for each id; a test checks that the two match.
- The tests run with the oldest version people get (Ubuntu's own) and with the newest one, and as on a schedule (`INVOCATION_ID` set).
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

## restic, Borg, Kopia, rsync

Not written yet. Until then: [DECISIONS.md](DECISIONS.md) and the comments in the scripts.
