# Linux command-line tools for backup scripts: how they help, how they hurt

Reference for writing backupmanager's generated scripts (bash, systemd units, cron lines). Written 2026-12-12.

## How to read this

**Verification marks**

- **[v]**: checked on the reference machine (Ubuntu 24.04 base: coreutils 9.4, util-linux 2.39.3, GNU tar 1.35,
  rsync 3.2.8 (3.2.7 + Ubuntu patches), zstd 1.5.5, xz 5.4.5, GnuPG 2.4.4, OpenSSL 3.0.13, curl 8.5.0,
  OpenSSH 9.6p1, systemd 255, bash 5.2.21, BusyBox 1.36.1). Each was run, or read from `--help`/`man`.
- **[d]**: read from upstream docs or package pages: the coreutils NEWS, the Fedora `util-linux-core` file
  list, the Arch `base` package, the rsync/tar/smartctl man pages.
- **[m]**: from memory, not verified in this session. This includes most per-distro *versions* and default
  installs outside Ubuntu. Check these on a real install before you depend on them.

**Distro short names:** **U22/U24** Ubuntu 22.04/24.04, **D12** Debian 12, **F** current Fedora, **A** Arch,
**M** Manjaro, **TW** openSUSE Tumbleweed, **L15** Leap 15.6, **L16** Leap 16, **R9** Rocky/Alma 9, **BB** BusyBox.

**Version table [m]** (these matter for flags; the oldest one wins):

| | U22 | D12 | R9 | L15 | U24 | F / A / TW |
|---|---|---|---|---|---|---|
| coreutils | 8.32 | 9.1 | 8.32 | 8.32 | 9.4 [v] | 9.5+ |
| util-linux | 2.37 | 2.38 | 2.37 | 2.39 | 2.39 [v] | 2.40+ |
| GNU tar | 1.34 | 1.34 | 1.34 | 1.34 | 1.35 [v] | 1.35 |
| rsync | 3.2.7 | 3.2.7 | 3.2.3 | 3.2.7 | 3.2.7 [v] | 3.3+/3.4 |
| systemd | 249 | 252 | 252 | 254 | 255 [v] | 257+ |
| bash | 5.1 | 5.2 | 5.1 | **4.4** | 5.2 [v] | 5.2+ |
| OpenSSH | 8.9 | 9.2 | 8.7 | 9.6 | 9.6 [v] | 9.9+/10 |
| GnuPG | 2.2.27 | 2.2.40 | 2.3.3 | 2.4 | 2.4.4 [v] | 2.4 |
| curl | 7.81 | 7.88 | 7.76 | 8.x | 8.5 [v] | 8.x |
| zstd | 1.4.8 | 1.5.4 | 1.5.1 | 1.5 | 1.5.5 [v] | 1.5.7 |

Consequences for generated scripts: **target coreutils 8.32, util-linux 2.37, tar 1.34, rsync 3.2.3,
systemd 249, OpenSSH 8.7, bash 4.4 (Leap 15)**. Anything newer needs a feature check (`command -v`, `--help | grep`)
or a fallback.

**Golden header for every generated bash script:**

```bash
#!/usr/bin/env bash
set -Eeuo pipefail          # -E: ERR trap is inherited by functions/subshells
shopt -s inherit_errexit    # bash >= 4.4: $(...) inherits -e
umask 077                   # new files 0600, dirs 0700
export LC_ALL=C             # stable sort/compare/messages and parseable output
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin   # cron/systemd give a short PATH
IFS=$' \t\n'
```

(`LC_ALL=C` also makes tools print messages in English, which is good for logs you parse. If you show file
names to people, `C.UTF-8` is the gentler choice: it exists on Debian/Ubuntu/Fedora/Arch, and since glibc 2.35 it is
built in everywhere. On older glibc (R9 has 2.34) it may be missing; RHEL ships `C.utf8` [m].)

---

## 1. coreutils

Coreutils is present on every supported distro (it's required/essential). Minimal and container images may
use BusyBox (Alpine) or uutils (Ubuntu 25.10+ switched to the Rust `uutils` coreutils by default [m]; U22/U24 are GNU).
The uutils flag coverage is close to GNU but not complete. Guard any rare flag.

### cp: copy files
- **Helps:** `cp -a` gives a quick local copy that keeps mode, owner, times, links, xattrs/ACLs. `cp --reflink=always`
  makes an instant copy-on-write clone on Btrfs/XFS (and on bcachefs, plus ZFS 2.2+ with block cloning enabled [m]),
  which is ideal for a "before" copy of a database file or VM image on the same filesystem. `--sparse=always` keeps VM
  images small.
- **Hurts:**
  - `-a` = `-dR --preserve=all` [v]. When an attribute can't be kept (ACLs on a FAT/exFAT USB, ownership as non-root),
    GNU cp quietly drops it for `-a`. With an explicit `--preserve=xattr` it *fails*. A restore to FAT loses permissions
    silently.
  - **Reflink default changed:** since coreutils **9.0**, cp defaults to `--reflink=auto` [d]. On D12/U24/F/A, a "backup
    copy" on the same Btrfs/XFS is a clone that **shares blocks**. That isn't a second copy against media damage, so
    it's no protection against a bad sector. On 8.32 (U22/R9/L15) the default is a full copy. Use `--reflink=never`
    when you want independent bytes.
  - **`-n` changed meaning across versions [d][v]:** 9.2 made `cp -n` exit 1 when it skipped. 9.3 added an error message.
    9.5 reverted to a silent skip with exit 0 and added `--update=none-fail`. Debian/Ubuntu patch 9.4 so it prints
    "warning: behavior of -n is non-portable" and exits 0 [v]. Fedora 39/40 shipped 9.3/9.4 with the failing
    behaviour [m]. Don't use `-n` in scripts. `--update=none` exists only from 9.3 (missing on U22/D12/R9).
    Portable pattern: `[ -e "$dst" ] || cp -- "$src" "$dst"` (racy but clear), or `ln`/`mv -T` into a fresh temp
    name.
  - `cp -r` (without -a) follows nothing special but drops permissions. `cp -R` with `-L` follows symlinks and can pull
    in `/`.
  - `cp src dir` vs `cp src dir/`: if `dir` doesn't exist, the first makes a *file* called dir. Use `-T` (treat dest
    as the file) or `-t DIR` (copy into DIR) to make it explicit.
  - BusyBox cp: `-a` = `-dpR` [v]. No xattrs/ACLs, no `--reflink`, no `--sparse`, no `-x`.
- **Safe:** `cp -a --reflink=never -- "$src" "$dst.tmp" && sync -f "$dst.tmp" && mv -T -- "$dst.tmp" "$dst"`.
  On the same filesystem: `cp --reflink=always` (fails loudly if it can't clone).

### mv: move/rename
- **Helps:** on the **same filesystem**, `mv` is `rename(2)`: atomic. Write to `name.tmp`, then `mv -T name.tmp name`,
  and readers see either the old file or the new one, never half of it. That's how to publish state files, marker
  files and config safely.
- **Hurts:** **across filesystems**, mv copies and then deletes, so it isn't atomic. If it's interrupted (disk full,
  reboot) you can be left with a partial destination, and with directories a half-deleted source. `mv -n` has the
  same version trap as cp. `mv a b` where `b` is an existing dir moves *into* it (use `-T`). Atomic rename doesn't
  mean durable: without fsync, a power cut can leave a zero-length file on ext4/XFS.
- **Safe:** keep the tmp file in the **same directory** as the target: `tmp=$(mktemp -p "$(dirname -- "$f")")`;
  write; `sync -- "$tmp"`; `mv -fT -- "$tmp" "$f"`; `sync -f -- "$(dirname -- "$f")"` (syncs the filesystem, which
  covers the directory entry).

### rm: remove
- **Helps:** retention pruning and cleaning temp folders.
- **Hurts:** the classic data-loss tool.
  - `rm -rf "$DIR/"*` with `$DIR` empty or unset becomes `rm -rf /*`. `--preserve-root` (the default) protects only
    the literal `/`, not `/*`.
  - A mount inside the tree (a USB disk, NFS, the bind-mounted backup destination) gets wiped too.
    **`--one-file-system`** [v] skips directories on a different filesystem from the command-line argument. Bind mounts
    of the *same* filesystem share the device number and are **not** skipped. (This is from the man page's wording and
    the mechanism; not tested here.)
  - `--preserve-root=all` (coreutils ≥ 8.30 [v]) also refuses a command-line argument that is a mount point.
  - Busybox `rm` has only `-i -f -r` [v]: no `--one-file-system`, no `--`-safety issues beyond POSIX.
- **Safe:** `rm -rf --one-file-system -- "${dir:?}/${name:?}"`, after checking that `$dir` is the expected path
  (`realpath -e`) and, for root, that you `cd -P` into it first (the project's `ROOT_DIR_GUARD_BASH`). Always use `--`
  (a file named `-rf` exists somewhere).

### ln: links
- **Helps:** hard-link snapshots (`cp -al` / `rsync --link-dest`), and atomic "latest" symlinks:
  `ln -sfn target latest.tmp && mv -T latest.tmp latest`.
- **Hurts:** `ln -sf target existing_dir_link` creates the link *inside* the dir the link points to. Use `-n`/`-T`.
  With hard-linked backup trees, editing one file in place (not replacing it) changes **every** snapshot. Restore with
  tools that write new files, and never open old snapshots read-write. Hard links can't cross filesystems.
  `ln -s` with a relative target resolves relative to the link's directory, not your cwd.

### install: copy and set mode/owner in one step
- **Helps:** `install -D -m 0755 -o root -g root src /usr/local/sbin/job` writes a script with the right owner and mode
  (the project's root-file sealing).
- **Hurts:** it isn't atomic: it unlinks and recreates the destination. GNU install sets the mode after creating the
  file. The window is small, but write secrets with `umask 077` set anyway [m: exact order of operations not
  verified]. A directory that someone else can write lets them swap the file in between.
- **Safe:** install into root-owned dirs only. For secrets: `( umask 077; install -m 0600 -T -- src dst )`.

### mktemp: safe temp names
- **Helps:** unpredictable names. Files are created 0600 and dirs 0700 regardless of umask [v].
- **Hurts:** `/tmp` is tmpfs (RAM) on F/A (and D13+): a large dump to `/tmp` can fill RAM and swap, or vanish on
  reboot. systemd units with `PrivateTmp=yes` get their own `/tmp`, which is deleted when the unit stops. `mktemp -t`
  is deprecated in GNU (it means `--tmpdir`). BusyBox `mktemp` needs the template to end in `XXXXXX` and supports
  `-d -p -q -t` only [v]. A temp file in `/tmp` and the destination on another fs means the final `mv` isn't atomic.
- **Safe:** `tmp=$(mktemp -d -p "$DEST_DIR" .bm.XXXXXXXX)`; `trap 'rm -rf --one-file-system -- "$tmp"' EXIT`.

### stat: file metadata
- **Helps:** size/mtime/owner checks (`stat -c '%s %Y %U %a %d %i'`), device number to detect mount crossing
  (`%d`), `stat -f -c '%T'` for the filesystem type, `stat -L` to follow links.
- **Hurts:** GNU uses `-c`/`--printf`; **BSD/macOS uses `-f`** with different letters. BusyBox supports `-c` [v].
  `%Y` vs `%y`: `%y` is a human, locale-free but timezone-dependent string. Don't parse `ls` output.

### du / df: usage and free space
- **Helps:** a free-space pre-check before a backup:
  `df --output=avail -B1 -- "$dest" | tail -n1` [v] (coreutils ≥ 8.21). `du -sx --apparent-size -B1` for an estimate.
- **Hurts:** `df` free space on Btrfs/ZFS is an estimate (snapshots, compression, RAID profiles, ZFS reservations).
  On Btrfs use `btrfs filesystem usage -b`, on ZFS `zfs get -Hp available`. `du` counts hard-linked files once per
  run (so `du` of one snapshot dir in a hard-link set is "too big", and of all of them "too small" per dir). Plain
  `du` (not `-x`) crosses into mounts. `df` blocks on a dead NFS/SSHFS mount. Wrap it: `timeout 10 df ...`.
  BusyBox df has no `--output`: use `df -P -k` (POSIX format, 1K blocks) and `awk`. `df -h` output is locale-dependent
  (decimal comma).
- **Safe:** `avail=$(timeout 15 df -P -B1 -- "$dest" | awk 'NR==2{print $4}')`. On Btrfs/ZFS ask the filesystem tool.

### sync: flush to disk
- **Helps:** make sure a backup on a USB disk is really written before the "safe to unplug" message.
  `sync -f PATH` [v] (syncfs: just that filesystem, coreutils ≥ 8.24). `sync FILE` fsyncs that file, `sync -d FILE`
  fdatasyncs it.
- **Hurts:** a plain `sync` flushes **all** filesystems: on a dead NFS mount it hangs forever, and on a busy server
  it causes an I/O storm. It can't detect a lying cheap USB bridge. BusyBox sync supports `-d -f` in 1.36 [m].
- **Trap:** `timeout` can't end a `sync` that waits for a stuck disk: run it in the background and stop waiting instead (`bm_flush`).
- **Safe:** `sync -f -- "$dest"`, then `umount`, then check the umount exit code.

### timeout: limit run time
- **Helps:** stop hung SSH/NFS/rclone steps from blocking the next scheduled run forever.
- **Exit codes [v]:** 124 timed out; 125 timeout itself failed; 126 can't run; 127 not found; 137 got KILL.
  `--preserve-status` returns the command's own status instead of 124.
- **Hurts:** TERM may be ignored (a process stuck in D-state on NFS ignores even KILL). Always add `-k`/`--kill-after`.
  By default the command runs in the background (no tty input), and the signal goes to the whole process group.
  With `--foreground` the children are *not* killed. Killing restic/borg mid-write leaves a stale lock (restic: run
  `restic unlock` later; borg: `borg break-lock` only when sure no other run is alive). BusyBox:
  `timeout [-s SIG] [-k SECS] SECS PROG` [v] (old BusyBox < 1.30 used `-t SECS` [m]).
- **Safe:** `timeout --kill-after=60 6h restic backup ...; rc=$?; [ "$rc" = 124 ] && note "timed out"`.

### nice / nohup
- **Helps:** `nice -n 19` lowers CPU priority so the desktop stays usable.
- **Hurts:** `nice` doesn't touch I/O (see ionice, which doesn't do much on modern schedulers either). `nohup` writes
  `nohup.out` into the cwd (possibly a backup source) and doesn't detach from systemd's cgroup: when a unit stops,
  systemd kills nohup'd children anyway (KillMode). Use `systemd-run` for real detached work.
- **Safe:** in units use `Nice=19`, `IOSchedulingClass=idle`, `CPUWeight=20`, `IOWeight=20` (see ionice for the caveat).

### sha256sum / b2sum / md5sum: checksums
- **Helps:** a manifest of a tar backup to verify it later and after copying offsite: `sha256sum -- files > SHA256SUMS`;
  `sha256sum --check --strict --quiet SHA256SUMS` [v]. `b2sum` (BLAKE2b) is about 2-3x faster on 64-bit CPUs [m].
- **Hurts:** `--ignore-missing` [v] makes a check of a partly deleted backup *pass*. File names with newlines or
  backslashes get a leading `\` in the output (GNU escape), which other tools may not parse. md5/sha1 are fine against
  bit rot but not against a deliberate attacker. A checksum stored next to the data is no proof against tampering
  (sign or store it elsewhere). BusyBox has md5/sha1/sha256/sha512/sha3 but **no b2sum** [v].
- **Safe:** `LC_ALL=C sha256sum --tag -- "$f"` (BSD-style tagged lines are unambiguous); verify with `--strict` and
  check the exit status (1 = mismatch or a missing file).

### cmp
- **Helps:** a byte-exact check of a restored file: `cmp -s -- a b`. Exit **0 = same, 1 = differ, 2 = trouble**.
- **Hurts:** treating "nonzero" as "differs" hides I/O errors (2). It reads both files fully, which is slow over the
  network. `cmp -s` prints nothing on error, so check `rc==2` separately.

### tee
- **Helps:** log a step to a file and the journal at once.
- **Hurts:** in `cmd | tee log`, without `pipefail` the pipeline status is tee's (0), and **a failed backup looks
  successful**. tee dies on SIGPIPE if a reader goes away. `tee -a` appends; plain `tee` truncates.
- **Safe:** `set -o pipefail`; `cmd 2>&1 | tee -a -- "$log"`; or check `${PIPESTATUS[0]}`.

### sort / uniq / comm / join
- **Helps:** diffing file lists (what's new, what's gone), deduping, retention lists.
- **Hurts:** **locale-dependent order [v]**: `en_US.UTF-8` gives `a A b B _x`, `C` gives `A B _x a b`. `comm`/`join`
  *require* the same collation as the sort, or they silently give wrong answers (files "missing" that aren't, which
  can drive a wrong deletion). `uniq` only collapses *adjacent* lines. Sort spills to `$TMPDIR` (`/tmp` on tmpfs) for
  big inputs. Newlines in file names break line-based lists.
- **Safe:** `LC_ALL=C sort -z -u` with NUL-separated lists; `LC_ALL=C comm -z -23 a b` (coreutils ≥ 8.25 for `-z` in
  comm [m]); `sort -T "$bigdir"`. BusyBox sort supports `-z -u` [v].

### date: time stamps
- **Helps:** archive names and log stamps.
- **Hurts:** local-time names jump at DST (two "01:30" runs in autumn, or a name that sorts wrong). `%c`/`%x`
  are locale-dependent [v]. `date -d "string"` is GNU-only. BusyBox `-d` accepts only a few formats and BSD uses `-v`/`-j`.
  The timezone of a cron job or systemd unit can differ from your shell (TZ unset → `/etc/localtime`).
  A clock that isn't synced yet at boot (Pi without an RTC) makes a "1970" or past-dated archive that retention
  may delete first, or never.
- **Safe:** `date -u +%Y%m%dT%H%M%SZ` (sortable, unambiguous) [v]; `date -u +%s` for arithmetic. Check
  `timedatectl show -p NTPSynchronized --value` = `yes` before time-based retention.

### realpath / readlink
- **Helps:** resolve a path before a dangerous step (`realpath -e -- "$p"` fails if it doesn't exist) and compare it to
  an allow-list. `readlink -f` canonicalises.
- **Hurts:** a race: the path can change between check and use (TOCTOU). Use `cd -P` then relative operations, or
  `openat`-style tools. `realpath -m` accepts non-existent paths, so it never fails. BusyBox `realpath` has **no
  options** [v]. BusyBox `readlink` has only `-f -n -v` [v]. macOS (not supported here) lacks `readlink -f` before 12.3 [m].

### test / [ / [[
- **Hurts:** `[ -e link ]` is false for a dangling symlink (use `-L` too). Unquoted `[ $x = y ]` breaks on empty/space.
  `[ -n $x ]` (unquoted, empty) is *true*. `-nt`/`-ot` compare mtimes (equal times are "not newer"). In `[ ]`, `>`
  is a redirection (makes a file!). Use `[[ ]]` in bash for string compares, `(( ))` for numbers. `-a`/`-o` inside `[`
  are ambiguous: use `&&`/`||` between tests.

### chmod / chown / chgrp
- **Helps:** lock down repos/secrets (`chmod 600`, `chmod 700`), restore ownership.
- **Hurts:**
  - `chown -R` / `chmod -R` cross mount points (no `-x` option!) and can hit a whole USB disk or NFS share. Use
    `find -xdev ... -exec` (the project already does in `06_disks.py`).
  - `chown user file` on a symlink changes the **target** (use `-h`). With `-R`, the GNU default is `-P` (don't
    follow) [m].
  - Root running chown/chmod in a user-writable directory is a classic privilege-escalation race (user swaps in a
    symlink to `/etc/shadow`). Kernel `fs.protected_symlinks=1` only protects sticky world-writable dirs.
  - `chmod -R 600` makes directories untraversable (use `u=rwX,go=`).
- **Safe:** `find "$p" -xdev \( -type d -exec chmod 700 {} + \) -o \( -type f -exec chmod 600 {} + \)`;
  `chown -h --no-dereference`; as root, drop to the owner (`setpriv`/`runuser`) instead of chowning in a user's tree.

### umask
- **Helps:** `umask 077` at the top of every script makes every new file (logs, dumps, password files) private.
- **Hurts:** the default 022 (Debian/Ubuntu users: 002 with user-private groups) makes database dumps world-readable.
  `umask` in a subshell doesn't leak back. systemd units default to `UMask=0022`: set `UMask=0077` in the unit.

### truncate
- **Helps:** create sparse test files and pre-size images.
- **Hurts:** `truncate -s 0 file` destroys data instantly, with no confirmation, and `-s 10M` on a bigger file *cuts*
  it. Never point it at a variable you didn't validate.

### tr
- **Helps:** random tokens: `LC_ALL=C tr -dc 'A-Za-z0-9' </dev/urandom | head -c 32`.
- **Hurts:** ranges are locale-dependent on some implementations (always set `LC_ALL=C`). GNU tr works on bytes,
  not UTF-8 characters. With `set -o pipefail`, `tr ... </dev/urandom | head` gets SIGPIPE → exit 141, so the
  pipeline "fails". Wrap it or use `head -c 24 /dev/urandom | base64`.

### head / tail
- **Helps:** `tail -n 50 log` for alerts, `head -c 4096` to sniff a file header (e.g. "is this a restic repo /
  encrypted tar?").
- **Hurts:** `head -1`/`tail -1` (obsolete syntax) are deprecated by POSIX; use `-n 1`. `tail -n +2` (from line 2)
  vs `-n 2`. In pipelines with pipefail, `head` closing early makes the writer exit 141 (SIGPIPE). `tail -f` in
  scripts never ends (use `timeout`, or `--pid`).

### Others in coreutils worth knowing
- `dd`: `conv=fsync status=progress`. The **wrong `of=` destroys a disk**. Use `/dev/disk/by-id/...`, never
  `/dev/sdX` names (they change between boots).
- `shred`: useless on CoW/SSD/journaled filesystems (it rewrites in place). Don't promise secure deletion.
- `nproc`: use it to size `zstd -T`, but cgroup CPU limits aren't reflected in all versions [m].
- `env -i`: start a clean environment for a root job (no inherited `LD_PRELOAD`, `BASH_ENV`, `IFS`).
- `stdbuf -oL`: line-buffer a tool's output into a log pipeline.
- `fallocate` (util-linux): reserve space up front so a backup fails early instead of filling the disk mid-way.

---

## 2. util-linux (and bsdutils)

Present everywhere. **Fedora splits it [d]:** `util-linux-core` (minimal/container installs) contains only:
agetty, blkid, blockdev, chrt, dmesg, findmnt, flock, fsck, hardlink, ionice, ipcs, kill, logger, losetup, mkswap,
more, mount, mountpoint, nsenter, partx, renice, setsid, swapon/off, switch_root, taskset, umount, unshare. **Not in
core:** `lsblk`, `wipefs`, `fsfreeze`, `setpriv`, `script`, `getopt`, `rename`. Those are in the full `util-linux`
(installed on Workstation/Server [m]). Debian/Ubuntu: `logger` and `script` come from `bsdutils` (required) [v]. Some
newer tools are in `util-linux-extra` on Debian ≥ 12 / U24 [m]. BusyBox has **no `flock`** (not in the 1.36 applet list [v]). BusyBox has `mount umount losetup nsenter unshare setpriv taskset ionice getopt logger fsfreeze` [v].

### flock: lock so two runs never overlap
- **Helps:** stop a backup from starting while the previous one (or a prune, or a check) still runs on the same repo.
- **Exit:** with `-n`/`-w`, a conflict exits 1 by default. Use `-E 75` to tell "locked" apart from "the command
  failed" [v].
- **Hurts:**
  - **The fd is inherited:** any long-lived child (an ssh ControlMaster that forked into the background, a `sleep`,
    a daemon you started) **keeps holding the lock** after the script exits, and the next run says "locked" forever.
    Use `flock -o` (close the fd before running the command) [v], or `exec 9>&-` before launching daemons.
  - A lock file in `/tmp` with a fixed name: another user can create it first (DoS) or symlink it. Use
    `/run/lock/<name>` (root) or `$XDG_RUNTIME_DIR` (user).
  - `flock` on NFS is emulated with POSIX byte-range locks (Linux ≥ 2.6.12) [m]. It works only if lockd works, and
    never across different hosts' local files.
  - Deleting the lock file while it's held lets a second run lock a *new* inode. Never `rm` lock files.
- **Safe:**
  ```bash
  exec 9>"/run/lock/bm-$JOB.lock"
  flock -n -E 75 9 || { echo "already running"; exit 75; }
  ```
  or wrap it in the unit: `ExecStart=/usr/bin/flock -n -E 75 /run/lock/bm-x.lock /usr/local/sbin/job`
  (plus `SuccessExitStatus=75` if "skipped" shouldn't count as a failure).

### findmnt: ask the kernel what's mounted
- **Helps:** **the destination-is-really-mounted check**:
  `findmnt -n -o TARGET --mountpoint "$dest"` (exit 1 if not mounted). `findmnt -n -o SOURCE,FSTYPE -T "$path"`
  (which fs holds this path). `findmnt -n -o UUID -T` to make sure it's *the right disk*, not just *a* disk.
  `findmnt --verify` checks fstab (≥ 2.29) [v].
- **Hurts:** output columns need `-n`/`-o` to be parseable; use `-r` (raw) or `-J`/`-P` for strings with spaces.
  Special characters come escaped as `\x20`. Not in BusyBox.

### lsblk / blkid
- **Helps:** find the backup disk by UUID/serial (`lsblk -dno SERIAL,UUID,MODEL`), and refuse to work on the system
  disk.
- **Hurts:** `lsblk --json` changed shape across versions: util-linux 2.37 added `MOUNTPOINTS` (an array) next to
  `MOUNTPOINT` [v]; booleans changed from `"0"`/`"1"` strings to true/false in an earlier release [m]. Pin columns with
  `-o` and handle both. `blkid` uses a cache (`/run/blkid/blkid.tab`), so results can be stale; `blkid -p` probes the
  device directly (root). blkid exits 2 when nothing matches. `/dev/sdX` names change between boots: always store
  UUID/PARTUUID or `/dev/disk/by-id`.

### mount / umount
- **Helps:** mount the backup disk only for the job (less ransomware exposure), read-only mounts for restore browsing
  (`-o ro,noexec,nosuid,nodev`).
- **Hurts:**
  - **Unmounted destination trap:** if the disk isn't mounted, the backup writes into the empty mountpoint folder on
    the root disk (fills `/`), or **a mirror sync from an empty mountpoint deletes everything at the other end**.
    Always check with `mountpoint -q`/`findmnt` first. Make the mountpoint dir immutable (`chattr +i /mnt/backup`
    while unmounted) so nothing can be written into it.
  - **`umount -l` (lazy)** detaches the name at once, but the filesystem stays alive until the last file closes.
    Writes continue, the disk isn't safe to unplug, and `cryptsetup close` fails. Never use lazy unmount before
    unplugging or power-off. `umount -f` matters only for NFS.
  - `mount -o remount,ro` can fail when a file is open for writing.
  - A `mount` in a systemd service with `PrivateMounts=`/`ProtectSystem=` stays inside the unit's namespace.
- **Safe:** `mountpoint -q -- "$dest" || fail "not mounted"`; check the UUID; `umount -- "$dest"`, then check the exit
  code; for a USB disk `udisksctl power-off -b` (desktop) after the umount.

### mountpoint
- `mountpoint -q DIR` exits 0 if DIR is a mount point (bind mounts count; it reads mountinfo) [v]. **Not in BusyBox
  1.36** [v] (use `findmnt` or compare `stat -c %d dir` with `stat -c %d dir/..`). Fedora: in util-linux-core [d].
  A **stale NFS/SSHFS mount** makes it hang: wrap it in `timeout`.

### wipefs
- **Helps:** nothing in a backup run. It's a disk-prep tool.
- **Hurts:** `wipefs -a` erases filesystem/RAID/LUKS signatures. A LUKS header wiped without a header backup means the
  data is **gone**. `-n`/`--no-act` shows what it would do; `--backup` saves the erased signatures to
  `~/wipefs-*.bak`. Not in Fedora util-linux-core [d].

### fsfreeze / xfs_freeze
- **Helps:** a consistent LVM/dm snapshot of ext4/XFS (freeze → snapshot → thaw). **Btrfs/ZFS snapshots don't need
  it** (they're atomic).
- **Hurts:** freezing the filesystem the **script, its log, or journald** writes to deadlocks the script. Every write
  blocks, including the thaw step if it's on a frozen path. Always `trap 'fsfreeze -u "$m"' EXIT` and keep the frozen
  window to seconds. Freezing `/` on a desktop hangs the session. Not in Fedora util-linux-core [d]. `xfs_freeze` is a
  wrapper (xfsprogs).

### ionice
- **Helps:** in theory, `ionice -c3` (idle) makes a backup yield disk time to everything else.
- **Hurts:** I/O classes only work with the **BFQ** (or old CFQ) scheduler. On the reference machine every disk uses
  `none` or `mq-deadline` [v] (the usual defaults for NVMe and SATA on Ubuntu/Fedora [m]), where ionice is **silently
  ignored**. The same applies to systemd's `IOSchedulingClass=` and `IOWeight=` (io.weight needs BFQ). The settings
  that actually work: `nice`/`CPUWeight=`, `IOReadBandwidthMax=`/`IOWriteBandwidthMax=` (cgroup v2 io.max works on
  any scheduler), and the tools' own limits (`restic --limit-upload`, `rsync --bwlimit`).

### setpriv / runuser
- **Helps:** root dropping to a user for one command without `su`'s PAM session:
  `setpriv --reuid=1000 --regid=1000 --init-groups --no-new-privs --reset-env -- cmd` (`--reset-env` needs
  util-linux ≥ 2.33 [m]). `runuser -u user -- cmd` is the simpler alternative (also util-linux).
- **Hurts:** forgetting `--init-groups` keeps root's supplementary groups. Without `--reset-env`, `HOME` still points
  at `/root` (tools then write caches/configs to root's home). Not in Fedora util-linux-core [d]. Note: the project's
  rule is that sealed root jobs never run *as the user* in the user's home. `setpriv` is for writing into a
  non-root dump folder as its owner (what `bm_in` does), not for running the user's things.

### unshare / nsenter
- **Helps:** `unshare -m --propagation private` gives a private mount namespace, so a temporary mount (snapshot,
  restore image) disappears automatically when the script ends, even if it crashes. `nsenter -t PID -m -n` runs
  `pg_dump` inside a container's namespaces.
- **Hurts:** inside a private mount namespace, the mounts you make are invisible to other processes (a user browsing
  the restore won't see it). Busybox has both [v], with fewer flags. Needs root (or user namespaces, which are
  restricted by AppArmor on U24 [m]).

### script
- **Helps:** record a terminal session of a guided root step for later review.
- **Hurts:** it exits 0 even if the command failed, unless you pass **`-e`/`--return`** [v]. It writes the typed
  secrets (passwords at prompts are echo-off, but anything shown on screen is recorded) into the typescript file.
  Not in Fedora util-linux-core [d].

### logger / systemd-cat
- **Helps:** put job results into the journal/syslog with a tag: `logger -t bm-job -p user.err -- "msg"`.
- **Hurts:** each line of stdin becomes a separate message. Never log secrets (the journal is readable by
  `adm`/`systemd-journal` group members). The `--` matters (a message starting with `-`).

### rename
- **Hurts (portability):** two incompatible programs share the name. util-linux `rename FROM TO files` is `rename` on
  F/A/TW/R9 and **`rename.ul` on Debian/Ubuntu** [v]. The Perl `rename 's/a/b/' files` is the Debian/Ubuntu
  `rename` package (optional). **Never use it in generated scripts.** Use a bash loop with `mv -T --`.

### getopt
- `getopt -T` exits 4 for the enhanced util-linux getopt [v]. BusyBox getopt supports long options only if built
  with them. It's rarely needed in generated scripts (they take no arguments, or a fixed set).

### more / less
- Interactive pagers. Never call them from scripts; set `SYSTEMD_PAGER=cat` / use `--no-pager`, or they hang
  waiting for a tty under `script`/`ssh -t`.

### Other util-linux tools worth knowing
- `losetup -f --show -r image` to inspect disk images read-only.
- `blockdev --getsize64 /dev/x` for exact device sizes, `blockdev --setro`.
- `hardlink`: deduplicates by hard-linking identical files. **Dangerous on backup trees** (editing one changes all).
- `chrt -i 0` (SCHED_IDLE CPU policy) and `taskset -c 0-1` (pin to some CPUs) for heavy compression on small boxes.
- `dmesg --level=err,warn -T`: catch I/O errors during a backup. Since kernel 4.x / systemd, `dmesg` needs root or
  `kernel.dmesg_restrict=0` (Debian/Ubuntu set restrict=1 [m]). Use `journalctl -k -p warning --since` instead.

---

## 3. findutils

Present on all distros. The Ubuntu BusyBox 1.36 `find` has `-xdev -mmin -newer -print0 -exec … +` but **no `-delete`** [v]
(it's a build option); use `-exec rm -- {} +` there.

### find
- **Helps:** retention (`-mtime`), file lists for tar (`-print0`), permission fixes, "what changed since the last
  run" (`-newer stamp`).
- **Hurts:**
  - **`-delete` position:** `find dir -delete -name x` deletes **everything** (expressions are evaluated left to
    right; `-delete` comes first and is always true). Verified [v]: it deleted the whole test tree. Put `-delete`
    **last**.
  - `-delete` implies `-depth`, which makes `-prune` ineffective. Test the exact command with `-print` first.
  - Without `-xdev`, find walks into USB disks, NFS shares and `/proc`. `-xdev` = `-mount`.
  - `-mtime +7` means "more than 7 *whole* days old" (i.e. 8+ days, rounded). Clock jumps and restored mtimes
    (from tar/rsync, which keep the *original* times) make age-based pruning of copied data delete fresh backups.
    Base retention on names/time stamps the job wrote itself.
  - `-newer` compares mtime; a file copied with `cp -a` keeps its old mtime and is "not newer" (missed by an
    incremental). Use ctime (`-cnewer`) to catch it.
  - `-exec cmd {} \;` runs once per file (slow); `+` batches. `-execdir` is safer against path races.
  - `find $dir` unquoted, or an empty `$dir` → `find` searches `.` (the cwd!) in GNU.
- **Safe:** `find "${dir:?}" -xdev -mindepth 1 -maxdepth 1 -type f -name 'bm-*.tar.zst' -mtime +30 -print0`, review
  it, then run the same with `-delete` at the end. For lists: `-print0` piped to `xargs -0r` or `tar --null -T -`.

### xargs
- **Hurts:** without `-0`, names with spaces, quotes or newlines are split or **mangled** (quotes are interpreted!).
  Without `-r` (GNU), the command runs **once with no arguments** on empty input (`xargs rm -rf` with no input does
  nothing, but `xargs chmod 600` with no input errors). `-r` exists in GNU and BusyBox [v]. Exit 123 = some
  invocation failed, 124 = the command exited 255, 125/126/127 = killed / can't run / not found [m].
  `-P` parallel output interleaves.
- **Safe:** `find ... -print0 | xargs -0r -- cmd --`.

---

## 4. diffutils and patch

- **diff:** `diff -rq --no-dereference a b` gives a quick restore comparison. Exit **0 same, 1 different, 2 trouble**
  (like cmp). `diff -r` follows symlinks by default (≥ 3.3 has `--no-dereference` [m]). It doesn't compare
  owner/mode/xattrs, so for a real restore check use `rsync -nai --checksum` or compare `stat`/`getfacl` output.
  Present by default on Debian/Ubuntu (required) [m]. Fedora minimal: may be missing (`diffutils`) [m]. Arch: not in
  `base` [d], but pulled in by base-devel.
- **cmp:** see coreutils (actually it's in diffutils).
- **patch:** safe config edits. `patch --dry-run` first. A `patch` with path traversal (`../`) in a malicious patch
  file can write outside the tree (GNU patch has had CVEs here [m]); only apply patches you generated.

---

## 5. procps / psmisc

`procps` (Debian/Ubuntu: required [v]; Arch: `procps-ng` in base [d]; Fedora/openSUSE/RHEL: `procps-ng`, default).
`psmisc` (`fuser`, `killall`, `pstree`): Arch base [d], Ubuntu standard/optional [v], RHEL/Fedora default [m].
BusyBox has `ps pidof kill killall top` but **no pgrep/pkill** in the Ubuntu build [v].

### ps
- `ps -o pid=,etimes=,args= -p PID` gives parseable fields (the `=` drops headers). BusyBox `ps` ignores most
  options. Don't parse plain `ps aux`; it's width- and locale-dependent.

### pgrep / pkill
- **Hurts:**
  - `pgrep -x name` matches the **15-character** kernel `comm`. A longer name never matches, and procps 4 even
    warns about it [v].
  - `pgrep -f 'restic backup'` matches **its own shell**: the `bash -c` running it has that string in its command line
    (verified: it found 2 PIDs, the shell among them) [v]. It also matches editors, `journalctl -f | grep restic`,
    and other users' processes.
  - `pkill -f` therefore can **kill the wrong process**, including another user's or the user's interactive restore.
    Restrict with `-u USER`, `-P PPID`, or better use PID files from the job itself / systemd (`systemctl kill`).
- **Safe:** let systemd own processes (`systemctl stop bm-job.service`). For a check: `pgrep -u "$UID" -x restic`.
  Better still: `flock` the job and test the lock (`flock -n file true`).

### kill -0
- `kill -0 PID` sends no signal; it tests existence and permission. Exit 1 with **"Operation not permitted"** (EPERM)
  means the process **exists** but belongs to someone else. "No such process" (ESRCH) means it's gone. In bash both
  return 1 [v], so a "is the old job still running?" check by `kill -0` is wrong for root-owned PIDs checked by a
  user. **PIDs are reused**: a PID file from yesterday may name an unrelated process now. Compare
  `/proc/PID/stat` start time or use `flock`.

### fuser / lsof
- **Helps:** before backing up a database file or VM image: is it open for writing? `fuser -v file` (exit 0 if any
  process uses it); `lsof -t -- file`; `lsof +D dir` (recursive, slow). Before `umount`: `fuser -vm /mnt/x`.
- **Hurts:** as a normal user, you only see your own processes (another user's or root's open files are invisible),
  so "nothing open" is not proof. `lsof` on a hung NFS mount blocks (use `lsof -b` or `-e /mnt/nfs`). `fuser -k` kills
  everything using a mount (including your shell). lsof: Ubuntu standard [v]; Fedora/Arch not always installed [m].
  `lsof` output columns vary between versions: use `-F` (field output) or `-t` (PIDs only).
- **Safe:** `lsof -t -w -- "$file"` → non-empty means "open". Treat it as a **warning**, not a guarantee, and use
  application-level consistency (sqlite backup API, pg_dump, snapshots) instead.

### vmstat / free / uptime
- `vmstat 1 2` (procps): the second line shows current I/O wait and swap activity. Use it to skip or postpone a
  backup when the machine is swapping. `iostat -dx 1 2` is in **sysstat** (not installed by default on most distros
  [m]; Ubuntu priority standard but not on desktop installs).

---
## 6. systemd tools

Present on every supported distro (all are systemd-based). Container images usually have `systemctl` but no
running systemd (PID 1 is the app), so every `systemctl` call fails there. Check with `[ -d /run/systemd/system ]`.

### systemctl
- **Helps:** install timers instead of cron (logging, `Persistent=`, dependencies, sandboxing), `is-active`/
  `is-failed` for the scorecard, `show -p ActiveEnterTimestamp,Result,ExecMainStatus --value` for "last run".
- **Hurts:**
  - **`systemctl --user` with no session:** from cron, ssh without a login session, `sudo -u user`, or `su`, it fails
    with "Failed to connect to bus: No medium found" [v] (no `XDG_RUNTIME_DIR` / user bus). Fixes: `systemctl
    --user -M user@` (systemd ≥ 248 [m]: fine on U22 249+), or export
    `XDG_RUNTIME_DIR=/run/user/$UID`. **User timers stop when the user logs out** unless linger is on
    (`loginctl enable-linger user`). Without linger, a nightly user backup **never runs** on a server nobody logs into.
  - `systemctl enable` without `--now` does nothing until the next boot. `enable` a `.timer`, never the `.service`
    it triggers (or the backup also runs at every boot).
  - After editing a unit file: `daemon-reload`, or the old version keeps running.
  - `is-active` exits non-zero for "inactive", "failed" *and* "unknown unit". Read the text if it matters.
  - Default pager and colours: use `--no-pager` and parse `show ... --value`, not `status`.
  - `Type=oneshot` services have no timeout by default (`TimeoutStartSec=infinity` for oneshot [m]), so a hung
    backup blocks the next timer run forever. backupmanager doesn't use a fixed limit for the whole run (a first
    copy of tens of TB can take days): it watches for progress instead (`docs/DECISIONS.md`). `timeout` around
    short network steps (a listing, a check) is still fine.
- **Safe unit settings for backup jobs:** `Type=oneshot`, `Nice=19`, `UMask=0077`, no fixed `TimeoutStartSec=` for the whole run (see above),
  `OnFailure=` (alert), and in the timer `Persistent=true` (catch up after power-off) and `RandomizedDelaySec=`.
  `ProtectSystem=strict` + `ReadWritePaths=`, `PrivateTmp=yes`, `NoNewPrivileges=yes` are cheap hardening (check with
  `systemd-analyze security UNIT` [v]).

### systemd-run
- **Helps:** run a one-off restore/backup as a transient unit with limits and full logging:
  `systemd-run --unit=bm-restore-$$ -p Nice=19 -p IOWeight=10 -p MemoryMax=2G --wait --collect --pipe -- cmd` [v].
  `--scope` runs it in the foreground in its own cgroup (resource limits, but your terminal stays attached).
  `--user` for user units. `-p` sets any unit property. `--on-calendar=` makes a one-off timer.
- **Hurts:** a transient **service** runs with a clean environment (not your shell's PATH/variables) and cwd `/`. Use
  `--same-dir`/`-E VAR=...` (`--same-dir` ≥ 240 [m]). Without `--wait`, it returns immediately with exit 0 (only
  "queued"). Without `--collect`, failed transient units stay loaded and the unit name can't be reused. The
  `-p` properties are validated by the running systemd version; a property new in 255 fails on 249 (U22).
  It needs root or polkit for system units.

### systemd-analyze
- `systemd-analyze calendar 'Mon..Fri 02:30' --iterations=3` [v] shows the next real run times. Use it to show users
  when their schedule really fires (and that `daily` = 00:00 local [v]).
- `systemd-analyze verify unit.service` (the project already tests units with it). It needs the referenced binaries to
  exist; a missing `ExecStart` binary is an error.
- `systemd-analyze security unit` [v] gives an exposure score for hardening.
- `systemd-analyze timestamp` [v] validates a time for `--since`.

### systemd-cat
- `cmd | systemd-cat -t bm-job -p info` [v], or `systemd-cat -t bm-job -- cmd` (runs it, stdout/stderr to the
  journal; `--stderr-priority=warning` [v] ≥ 241 [m]). **Exit code:** with `-- cmd` it execs the command, so you get
  its status; in a pipe you need pipefail.

### journalctl
- **Helps:** collect a failed run's log for the alert: `journalctl -u bm-x.service --since "-1h" -o cat --no-pager`;
  `journalctl _SYSTEMD_INVOCATION_ID=$(systemctl show -p InvocationID --value bm-x)` gives exactly the last run;
  `--cursor-file=` [v] reads "only new lines since the last check" for monitors. `journalctl -k -p err --since` shows
  disk errors during the backup.
- **Hurts:** a normal user sees only their own user journal unless they're in `systemd-journal`/`adm`/`wheel`
  (distro-dependent). A user script asking about a root job's journal gets **nothing, with exit 0**. The journal can be
  volatile (`Storage=auto` without `/var/log/journal` on some minimal installs) and rotated, so don't store
  results only there. `--user-unit` vs `-u` (`--user -u` is fine). Times in `--since` are local time.

### timedatectl
- `timedatectl show -p NTPSynchronized --value` [v] → `yes`/`no`. Check it before time-based retention or naming on
  boards without an RTC (Pi). `timedatectl timesync-status` only works with systemd-timesyncd (not chrony: Fedora/RHEL
  use chronyd → `chronyc tracking`).

### loginctl
- `loginctl enable-linger USER` [v] lets user services and timers run without a login session (needed for user-level
  scheduled backups on headless boxes). `loginctl show-user USER -p Linger --value`. Enabling it for another user
  needs root/polkit. **Hurts:** linger keeps the user's whole `systemd --user` running at boot, including anything
  else they've enabled.

### systemd-inhibit: keep the computer awake during a backup
- **Helps:** a laptop/desktop that suspends at minute 20 of a 2-hour backup leaves restic/borg with a stale lock, a
  half-sent pack, a broken SSH connection, and on resume possibly a "failed" or hung run.
  `systemd-inhibit --what=sleep:idle:handle-lid-switch --who=backupmanager --why="Backup running" --mode=block -- cmd` [v].
- **Hurts:**
  - `block` mode is honoured by logind for automatic suspend and for `systemctl suspend` from unprivileged users.
    **Root can override** (`systemctl suspend -i`), and a desktop's critical-battery action ignores it [m]. That's
    acceptable; a "delay" lock only gives up to `InhibitDelayMaxSec` (5 s default).
  - Taking a `block` lock on `handle-lid-switch` means **closing the lid no longer suspends**, so a laptop goes into a
    bag running hot. Prefer `sleep:idle` only. Let the lid still suspend, and have the job resume/retry.
  - As a non-root user from a *system* service, taking a block inhibitor needs polkit permission
    (`org.freedesktop.login1.inhibit-block-sleep`, allowed for active local sessions by default [m]). Root jobs can
    always take one.
  - If the system bus isn't reachable (containers, chroot), systemd-inhibit fails, and the backup must not then be
    skipped. Use `command -v systemd-inhibit && [ -d /run/systemd/system ] && exec systemd-inhibit ... "$0" "$@"`.
  - `--list` [v] shows who's blocking: useful in the Doctor ("a backup is holding suspend").
- **Exit:** it returns the wrapped command's exit status.

### systemd-escape
- `systemd-escape --path "/mnt/My Disk"` → `mnt-My\x20Disk` [v]; `systemd-escape 'a-b c'` → `a\x2db\x20c` [v].
  Mount units **must** be named after the escaped path (the project's `fix_mount_unit_names`). Template instance names
  (`bm@INSTANCE.service`) need escaping too. **Hurts:** the `\x` sequences need quoting in shells and in unit files
  (a `\` in `ExecStart=` is an escape). Prefer simple job IDs (`[a-z0-9_]`) as instance names.

---

## 7. ACLs, extended attributes, file flags

Packages: `acl` (getfacl/setfacl), `attr` (getfattr/setfattr), `e2fsprogs` (chattr/lsattr). Ubuntu: acl/attr are
optional but installed on desktop/server images [v: present here]. Arch: `acl` and `attr` are dependencies of
coreutils [m], so they're present. Fedora/openSUSE/RHEL: acl and attr are default [m]. e2fsprogs: required on
Debian/Ubuntu [v]; present on any install with an ext4 fs [m]; may be missing on a pure Btrfs/XFS Fedora minimal [m].

### getfacl / setfacl
- **Helps:** save and restore ACLs separately from data, for restores to filesystems/tools that drop them:
  `(cd -- "$src" && getfacl -R -P -- . ) > acls.txt`; restore with `(cd -- "$target" && setfacl --restore=acls.txt)`.
- **Hurts:** `-L` (follow links) vs `-P` (physical walk) [v]: be explicit with `-P`. By default getfacl strips the
  leading `/`, and `setfacl --restore` applies the *paths stored in the file* relative to the cwd. With
  `-p`/`--absolute-names` [v] they restore to the **original location**, not your restore target. `chmod` on a file with ACLs changes the ACL mask (effective rights can
  silently shrink). Rsync needs `-A`, tar needs `--acls`, cp needs `-a`. FAT/exFAT and some NAS shares can't hold ACLs.

### getfattr / setfattr
- **Helps:** check that xattrs survived a restore (`getfattr -d -m - -h -- file`; `-m -` = all namespaces, not
  only `user.`).
- **Hurts:** the default `-m` pattern shows only `user.*`, so security.selinux / security.capability (file
  capabilities like ping's `cap_net_raw`) look "missing" when they're not. Restoring binaries without
  `security.capability` breaks them. SELinux labels: restore them with `restorecon -R` on Fedora/RHEL rather than
  copying labels across machines.

### chattr / lsattr: append-only and immutable flags
- **Helps (ransomware/accident protection):**
  - `chattr +i file`: nobody, **not even root**, can change, delete, rename or hard-link it until root removes the
    flag. Good for finished archives, the restore kit, and an empty unmounted mountpoint dir (nothing can be written
    there by accident when the disk is missing).
  - `chattr +a dir` (append-only): new files can be created in it, but existing ones can't be deleted/renamed. On a
    file, only appends. Idea: a local restic/borg repo where the job may add but a compromised user process can't
    delete. **But:** restic `prune`/`forget` and borg `compact` need to delete. They must run from a separate,
    privileged job that lifts the flag (`chattr -a`), prunes, and sets it again. Restic's own lock files and index
    rewrites (they create new files then delete the old ones) **fail with +a**. Test before offering it; restic's REST
    server `--append-only` mode or borg's `append_only` repo config are the purpose-built equivalents.
  - `chattr +C` (no CoW) on a Btrfs dir for VM images/databases (the project uses it). It must be set on an empty
    dir/file before data is written.
- **Hurts:** setting/clearing `+i`/`+a` needs **CAP_LINUX_IMMUTABLE (root)**. A root-level attacker removes it in one
  command, so it protects against user-level malware and mistakes, not root compromise. Supported on ext2/3/4, XFS,
  Btrfs, F2FS [m]; **not on ZFS** (use snapshots + `zfs allow` separation), NFS, FAT, SMB/FUSE. `lsattr` on those
  errors with "Operation not supported". Immutable files break package upgrades and `rm -rf` cleanups with confusing
  "Operation not permitted" *as root*. Tell users why. `lsattr -d` [v] shows a directory's own flags.
- **Safe:** `chattr +i -- "$archive"` after a verified write; the job that rotates/prunes does
  `chattr -i -- "$old" && rm -- "$old"`, and logs both.

---

## 8. Filesystem and disk tools

### btrfs (btrfs-progs): key pitfalls
- Default install: Fedora (Btrfs root) [m], openSUSE (Btrfs root + snapper) [m], Ubuntu present here [v]; Arch/Debian
  only if chosen.
- **Snapshots aren't backups** (same disk). Make them **read-only** (`btrfs subvolume snapshot -r`) to use with
  `btrfs send`. Send/receive needs a common read-only *parent* on both sides; deleting the last common parent forces a
  full resend.
- Snapshots don't descend into nested subvolumes: a snapshot of `/` doesn't contain `/home` if `@home` is separate
  (and `/var/lib/docker`, `/var/lib/machines`, Snapper's `.snapshots` are often separate subvolumes).
- `btrfs subvolume delete` is instant, with no trash. Check the path is a snapshot (`btrfs subvolume show`) and lives
  under the expected snapshot dir. Only `btrfs receive` streams you made yourself (a stream is a list of file operations; receive has had
  path-handling fixes over the years [m]).
- Free space is hard to read: `btrfs filesystem usage -b`. Running out of *metadata* space makes the fs read-only.
- `btrfs scrub start -B` (blocking) verifies checksums; schedule it monthly. Its exit status reports errors only
  with `-B`.
- Output formats changed across versions (btrfs-progs 5.x → 6.x). Use `--format json` where available
  (≥ 6.0 for some commands [m]) or `-b` raw bytes.

### zfs / zpool: key pitfalls
- Not in any default install (licence). Ubuntu ships `zfsutils-linux` [v: present here]; Debian contrib; Fedora/Arch
  via OpenZFS repos/DKMS; RHEL via the zfsonlinux repo. A kernel update can break the DKMS module and leave the pool
  unimportable until rebuilt (Fedora/Arch especially).
- `zfs destroy -r pool/ds` (no confirmation) deletes the dataset and all its snapshots. `zfs destroy pool/ds@snap%snap2`
  deletes a *range*. **Always dry run with `-nv`** [m]. `-R` also destroys clones elsewhere.
- `zfs send -R` / `-I` with `zfs receive -F` **rolls back and destroys** newer snapshots and data on the target that
  aren't in the stream. `-F` with `-R` destroys datasets on the target that don't exist on the source.
- Raw encrypted send (`zfs send -w`) keeps data encrypted at the destination, so the target never needs the key.
  Without `-w`, encrypted data is sent **decrypted**.
- Scripts: use `-H -p` (no headers, exact numbers) and `-o name,used` for parseable output.
- `zpool status -x` prints "all pools are healthy" (text, exit 0 either way [m]). Parse `zpool list -H -o health`.
- `zfs allow` delegation lets a non-root user snapshot/send without being able to destroy: good for sealed jobs.

### xfs_freeze
- See fsfreeze. `xfsprogs` is default on Fedora/RHEL (XFS root on R9) [m].

### e2fsck / fsck
- **Hurts:** running `e2fsck` on a **mounted** fs corrupts it (it refuses unless forced; never use `-f -y` on a
  mounted fs). `-y` answers yes to every fix, including deleting inodes. For checking a backup disk:
  `e2fsck -n` (read-only, on an unmounted device). Exit codes are a bitmask (1 corrected, 2 reboot, 4 uncorrected,
  8 operational error...) [m].

### tune2fs (reserved blocks)
- ext4 reserves **5%** for root by default. On a 4 TB backup disk that's 200 GB unusable by user jobs, which then fail
  with "no space" while `df` as root shows space. `tune2fs -m 1 /dev/disk/by-uuid/...` (or `-m 0` on a pure data
  disk) is safe on a mounted fs [m]. Root jobs can fill the last 5% and a user job then fails. Also:
  `tune2fs -l` shows the mount count / last check. Don't change `-c`/`-i` (fsck intervals) on others' disks.

### smartctl (smartmontools): disk health
- Not installed by default on Debian/Ubuntu desktop (optional) [v], Fedora Workstation (often pulled in by desktop tools [m]), Arch (no) [m].
- **Exit status is a bitmask [d]:** bit 0 command line error, 1 device open failed / no SMART, 2 a SMART command
  failed or checksum error, **3 disk failing ("SMART overall-health: FAILED")**, 4 prefail attributes at/below
  threshold, 5 attributes were past threshold in the past, 6 the error log has errors, 7 the self-test log has errors.
  A script that treats "non-zero" as "failed" alerts on old logged errors forever (bit 6/7), and one that checks
  `$? -eq 0` misses that bit 3 means **replace the disk now**.
  Decode: `rc=$?; (( rc & 8 )) && alert "disk failing"`.
- **Hurts:** USB bridges hide SMART: try `-d sat` (or `-d auto`; some bridges need `-d sat,12`). Polling a sleeping
  disk wakes it up: use `-n standby` (skip if spun down; exit 2 by default, settable as
  `-n standby,0`) [v: `-n MODE[,STATUS]` exists]. `smartctl --json` (≥ 7.0) gives stable parsing; U22 has 7.2 [m].
  NVMe drives report differently ("Critical Warning", "Percentage Used", "Media and Data Integrity Errors").
  Needs root.

### hdparm
- Mostly read-only use: `hdparm -C /dev/sdX` (is it spun down?). **Hurts:** many flags are destructive or dangerous
  (`--security-erase`, `--trim-sector-ranges`, `--fwdownload`, `-z`). Never generate those. Not default on Fedora/Arch [m].

### nvme-cli
- `nvme smart-log /dev/nvme0 -o json` for wear, media errors and critical warnings. Package `nvme-cli`; not installed
  here [v], usually not default [m]. **Hurts:** `nvme format`/`sanitize` erase the drive instantly. smartctl reads
  NVMe health too, so nvme-cli is optional.

---

## 9. Network and transfer

### ssh / scp / sftp (openssh-client)
Default on Ubuntu (standard) [v], Fedora/RHEL/openSUSE [m]. **Not in Arch `base`** [d] (`openssh` package). Debian
minimal: needs `openssh-client`.
- **Helps:** remote backup destinations, replication, remote checks.
- **Hurts / safe options for unattended jobs:**
  - `-o BatchMode=yes`: never prompt for a password or host key. Without it, a cron job **hangs** forever at a
    prompt. The default is `batchmode no` [v].
  - `-o ConnectTimeout=20` (default: none [v]), `-o ServerAliveInterval=30 -o ServerAliveCountMax=4` (default 0 =
    off [v]). Without them, a dropped link hangs the job for hours (TCP keepalive takes ~2 h).
  - `-o StrictHostKeyChecking=yes` with a pinned `UserKnownHostsFile=` for root jobs (the default `ask` [v] in
    BatchMode means "refuse unknown"). `accept-new` (OpenSSH ≥ 7.6) trusts the first key (TOFU). **Never
    `StrictHostKeyChecking=no`** (an attacker gets the backup).
  - `ControlMaster=auto` + `ControlPersist`: faster repeated connections, **but** the master forks into the
    background, **inherits the flock fd** (lock never released) and outlives the job. A stale control socket in a
    shared dir lets other processes of the same user ride the connection. For jobs: `ControlMaster=no`, or
    `ControlPath=$XDG_RUNTIME_DIR/...` + `ssh -O exit` in the EXIT trap.
  - `-o IdentitiesOnly=yes -i key`: otherwise ssh offers every agent key and may hit `MaxAuthTries` on the server.
  - In `authorized_keys` on the destination, restrict the key: `restrict,command="..."` (borg serve
    `--restrict-to-path`/`--append-only`, `rrsync` for rsync) so a stolen client key can't delete the backups.
  - **scp:** since OpenSSH 9.0 it uses the SFTP protocol by default [m] (U22 is 8.9, so legacy). Old scp interpreted
    remote file names through the remote shell (quoting/injection issues). Prefer `rsync` or `sftp -b`.
  - `ssh host cmd args`: the remote side **re-parses the string with a shell**. Quote with `printf %q` or pass data via
    stdin. A path with spaces or `;` is a command injection.
  - `sftp -b batchfile` exits non-zero on the first failing command (prefix a command with `-` to ignore its error).
  - Exit 255 = ssh's own error (connection/auth); anything else is the remote command's status.

### curl
- Default: Ubuntu (desktop/server) [v], Fedora, Arch (curl is a pacman dependency [m]); **Debian minimal: no** [m].
- **Hurts:**
  - Without `--fail`/`-f`, an HTTP 404/500 **exits 0** and saves the error page as your file (a "downloaded" module or
    a webhook that silently failed). `--fail-with-body` (≥ 7.76 [m]; R9 has 7.76.1) keeps the body for the log.
  - Following redirects (`-L`) to `file://` or other protocols: restrict with `--proto '=https' --proto-redir '=https'`
    [v].
  - **Secrets on the command line** (`-u user:pass`, `-H "Authorization: Bearer ..."`, webhook URLs with tokens) show
    in `ps` and sudo logs. Use `-K file` / `--config -` (read options from stdin) [v], `--netrc-file`, or `-H @file`
    (≥ 7.55 [m]).
  - No timeout by default: add `--connect-timeout 10 --max-time 60`. `--retry 3` only retries "transient" errors
    unless `--retry-all-errors` (≥ 7.71 [m]).
  - `-k`/`--insecure` disables TLS checks: never generate it.
- **Safe:** `curl --fail --silent --show-error --proto '=https' --proto-redir '=https' --connect-timeout 10 --max-time 60 --retry 3 -K "$cfg" -o "$tmp" -- "$url"`, then verify a SHA-256 before using the file.

### wget
- Ubuntu standard [v]; not default on Fedora/Arch minimal [m]. Fedora 40+ ships **wget2** as `wget` [m] (some flags
  differ). Exit: 0 ok, 4 network failure, 5 TLS, 8 server error response [m]. `-O file` truncates the file even when the
  download fails. Prefer curl for scripts.

### nc (netcat)
- Several incompatible variants: OpenBSD netcat (Debian/Ubuntu `nc` → `nc.openbsd` [v]), nmap `ncat` (Fedora/RHEL
  `nmap-ncat` [m]), GNU/traditional, BusyBox [v]. Flags (`-q`, `-N`, `-w`, `-z`) differ. Use it only for a "port open?"
  probe (`nc -z -w 5 host 22`), or use bash's `/dev/tcp/host/port` with `timeout`. Never send backups unencrypted
  through nc.

### ping
- In iputils on most distros; may need capabilities. ICMP is often blocked by firewalls, so "no ping" ≠ "host down".
  For "is the backup server up?" test the actual service (`ssh -o BatchMode=yes host true`, or a TCP probe).

### getent
- `getent passwd user` / `getent hosts name` (glibc). Use it instead of parsing `/etc/passwd` (LDAP/SSSD users, NSS).
  `getent passwd "$u" | cut -d: -f6` gives the home dir. BusyBox/Alpine (musl) has `getent` [m]. Exit 2 = not found.

### ip (iproute2)
- `ip -j route get 1.1.1.1` (JSON) shows which interface/gateway is used. Use it to skip a backup on a metered link or
  to require the home network (better: check the destination is reachable). `ifconfig`/`route` (net-tools) are
  missing on modern installs.

---

## 10. Archive and compression

### tar (GNU tar; bsdtar from libarchive)
GNU tar is in every distro's base [d: Arch base]. bsdtar: `libarchive-tools` (Debian/Ubuntu, not installed here
[v]), `bsdtar` (Fedora), `libarchive` (Arch). BusyBox tar is minimal [v].
- **Helps:** the simplest readable backup format; restores with nothing but tar.
- **Hurts:**
  - **Exit 1 = "some files differ"**: a file changed while being read [d]. The archive is complete, but those files
    may be inconsistent. **Exit 2 = fatal.** If a compressor (`-z`, `-I zstd`) fails, tar exits with *its* code [d].
    Treating 1 as fatal makes busy machines "fail" every night; treating it as success hides torn database files.
    Report 1 as a warning that names the files (`--warning=no-file-changed` silences it, which is a bad idea for
    databases).
  - A missing source path → exit 2 [v] ("Cannot stat"), but the archive of the rest is written. A *vanished* file
    during reading → warning, exit 1 or 0 depending on version [m].
  - **Defaults drop metadata:** xattrs, ACLs and SELinux labels are **not** stored unless `--xattrs --acls --selinux`
    [v] (and the same flags must be given on extract). File capabilities live in xattrs (`--xattrs
    --xattrs-include='*'`).
  - **Ownership:** extraction as root restores owners **by name** (looked up on the restore machine), so UID 1000
    "alex" becomes whoever is UID-named "alex" there. `--numeric-owner` [v] keeps numeric IDs (right for full-system
    restores and rescue systems where names don't exist).
  - `--one-file-system` [v] stops at mount points (otherwise a `tar /` walks `/proc`, `/sys`, the backup disk itself...).
  - Absolute names: GNU tar strips the leading `/` on create (warns). `-P` keeps it, and **extracting `-P` archives
    writes to absolute paths**. Never use `-P`.
  - **Extracting untrusted archives:** `..` members are refused by GNU tar, but symlink-then-write tricks have had
    CVEs [m]. Extract into a fresh empty dir and as a non-root user where possible. `--no-overwrite-dir`,
    `--keep-old-files` (`-k`) avoid clobbering.
  - Sparse files (VM images): `-S`/`--sparse` [v]. Without it a 100 GB sparse image becomes 100 GB in the archive.
  - File lists with odd names: `--null -T -` with `find -print0` [v]; `--verbatim-files-from` (≥ 1.29) so names
    starting with `-` aren't read as options [v].
  - Output of `tar -t` is quoted (`--quoting-style=escape` is the compiled-in default here [v]). Names with
    newlines/backslashes appear escaped (`\n`, `\\`), so a listing compared with `find` output "differs". GNU tar has
    no NUL-separated listing; parse with `--quoting-style=escape` and unescape, or `literal` and accept that a name
    with a newline breaks the line format (styles listed under `tar --help`: literal, shell, escape, c, locale...).
  - `--zstd` needs GNU tar ≥ 1.31 [m] (fine on all tier 1/2). `-I 'zstd -T0'` passes options (spaces inside the
    quotes).
  - **bsdtar differences:** different xattr/ACL handling (stores them by default in pax), `--numeric-owner` the same,
    bsdtar also has `--one-file-system` [m], but no
    `--listed-incremental`. GNU incremental (`--listed-incremental=snar`) archives can only be restored by GNU tar,
    in order, with `--listed-incremental=/dev/null` on extract.
  - BusyBox tar: no xattrs/ACLs/sparse, no `--one-file-system`, no zstd [v]. A restore kit on a BusyBox rescue system
    needs a static GNU tar + zstd or must not rely on them.
- **Safe create:** `tar --create --file=- --one-file-system --xattrs --acls --selinux --sparse --numeric-owner -C "$src" -- . | zstd -T0 -q -o "$tmp"`,
  with `pipefail`, and treat `PIPESTATUS[0]==1` as a warning.
- **Safe extract:** `tar --extract --file="$a" --numeric-owner --xattrs --acls --selinux -C "$empty_target"`; check the
  exit code; compare.

### gzip / pigz
- gzip is in every base. pigz (parallel) is optional: Ubuntu has it here [v], usually not default [m].
- **Hurts:** `gzip file` **replaces** the original (deletes it after compressing) unless `-k`. `gunzip` on a
  truncated file exits 1 with "unexpected end of file" but may have written partial output. pigz output is valid gzip.
  `gzip -t` tests integrity. `--rsyncable` exists in gzip ≥ 1.7 [m].

### zstd
- Default on Fedora/Arch [m] (systemd/pacman use it), Ubuntu here [v], Debian 12 optional [m].
- **Helps:** fast and strong. `-T0` = all cores (the default is 1 thread [v]); `--long=27` [v] for big archives (the
  *decompressor* then needs `--long=27` or `--memory=` too, or it fails with "Frame requires too much memory");
  `--rsyncable` [v] keeps a compressed file rsync/dedup-friendly. `zstd -t` tests.
- **Hurts:** like gzip, `--rm` [v] deletes the input. `zstd file` keeps the input by default; but `-f` overwrites the
  output silently. `-T0` on a small VPS steals all CPU (combine with nice/`CPUQuota=`). Old zstd (U22 1.4.8) lacks
  some flags (`--patch-from` ≥ 1.4.7, `--exclude-compressed`) [m]. Not in BusyBox [v].

### xz
- In every base (`xz-utils` on Debian/Ubuntu, `xz` elsewhere). The 2024 backdoor affected 5.6.0/5.6.1 only, on
  rolling releases (Arch/F40 beta/TW), long since fixed [m]. `xz -T0` for threads (5.4's default is 1 thread [v];
  5.6 changed the default to multi-threaded [m]). It's slow; zstd is the better default. xz memory use at `-9` is high
  (~674 MiB compress) [m].

### gpg (GnuPG 2.x)
- `gpg` default on Ubuntu desktop [v], Fedora (`gnupg2`), Arch (pacman dependency) [m]. Debian minimal has only `gpgv`.
- **Helps:** encrypting a tar backup or the restore kit for offsite: `gpg --symmetric --cipher-algo AES256`.
- **Hurts:**
  - **Pinentry:** GnuPG 2.1+ asks through gpg-agent/pinentry. In a cron/systemd job there's no tty, so it hangs or
    fails. For scripted passphrases: `--batch --pinentry-mode loopback --passphrase-fd 3 3<"$pwfile"` [v]. Never
    `--passphrase "$pw"` (shows in `ps`).
  - **Symmetric key cache:** gpg-agent **caches the passphrase** for symmetric encryption, so a later decrypt "works"
    without asking, and a *wrong* new passphrase can appear to work in a test. Use `--no-symkey-cache` [v] (≥ 2.2.7).
  - gpg-agent and `~/.gnupg`: a root job runs with root's `GNUPGHOME` (`/root/.gnupg`). Set `--homedir` to a
    root-owned dir (and never the user's).
  - Exit 2 also on "signature not verified" warnings, so check the status output (`--status-fd`) when verifying.
  - Decrypting a truncated file prints the plaintext so far then errors ("decryption failed"): pipe into a temp file
    and only move it into place on exit 0.
  - Default S2K iteration counts are fine. `--s2k-count` max for long-term archives [m].

### openssl enc: pitfalls (avoid for backups)
- **No authentication:** `openssl enc` has no AEAD/MAC (GCM isn't supported by `enc`) [m]. A corrupted or tampered
  file decrypts to garbage **with exit 0** in many cases (CBC padding errors catch some).
- **Weak key derivation by default:** without `-pbkdf2`, it uses one round of EVP_BytesToKey, a fast brute-force target.
  OpenSSL 3 warns "deprecated key derivation used" but **still exits 0** [v]. The default digest changed from MD5
  to SHA-256 in 1.1.0, so files made by older versions don't decrypt without `-md md5` [m].
- `-pass pass:secret` is visible in `ps`. Use `-pass file:` or `-pass fd:3`.
- **Verdict:** use restic/borg/kopia encryption, gpg, or `age` for files. Don't generate `openssl enc` backups.
  If you must: `openssl enc -aes-256-cbc -pbkdf2 -iter 600000 -salt -pass file:"$pw"` plus a separate HMAC/sha256
  signature.

---
## 11. Bash itself: the script-level traps

Bash: U22 5.1, D12 5.2, R9 5.1, **L15 4.4**, U24 5.2.21 [v]. `/bin/sh` is **dash** on Debian/Ubuntu and bash
elsewhere. A `#!/bin/sh` script tested on Fedora breaks on Ubuntu. Always `#!/usr/bin/env bash` or `#!/bin/bash`.
BusyBox/Alpine has `ash` (no arrays, no `pipefail` in older versions [m], no `[[`).

### `set -e`, `pipefail`, PIPESTATUS
- Without `pipefail`, `false | true` → 0 [v]. **`restic backup | tee log` "succeeds" when restic fails.** With
  `pipefail` → 1 [v].
- `pipefail` + a reader that exits early (`head`, `grep -q`) → the writer gets SIGPIPE → status 141, and the "error"
  is spurious. Use `grep -q` on a file, or `|| [ $? -eq 141 ]` carefully.
- **`set -e` is ignored** inside a function called from an `if`, `&&`, `||` or `!` context [v]: `f || true` runs every
  line of `f` even after failures. Also ignored: `local x=$(cmd)` (the status is `local`'s), `x=$(false)` in older
  bash without `inherit_errexit` (inside the substitution). Write `x=$(cmd) || fail`; split `local x; x=$(cmd)`.
- `PIPESTATUS` is overwritten by the **next** command (even `[`). Copy it at once: `st=("${PIPESTATUS[@]}")`.
- `set -u` + empty arrays: `"${arr[@]}"` on an empty array errors in bash < 4.4 ("unbound variable"), which matters
  on nothing supported except very old systems; L15 has 4.4, fine [m].

### trap, subshells, cleanup
- `trap cleanup EXIT` runs on normal exit and on `set -e` failure. On SIGTERM (systemd stop, timeout) bash runs the
  EXIT trap only if TERM is trapped too. Use `trap 'exit 143' TERM INT HUP` so EXIT runs. **SIGKILL runs nothing**:
  stale locks/temp files must be safe to find and clear later.
- Traps **are not inherited** by `( subshells )` / `$( )`, except that `ERR` is with `set -E`. A `cd` in a subshell
  doesn't affect the parent (a good thing for `(cd "$d" && rm ...)`).
- While bash waits for a foreground child, a trapped signal is handled only **after** the child exits. Long `restic`
  runs: run in the background + `wait $!` so the trap fires immediately, then forward the signal.
- `exit` inside `$( … )` or `| while` only leaves that subshell. The script continues.

### `read -r`, `IFS`, loops over files
- `while read line` mangles backslashes and trims spaces. **`while IFS= read -r -d '' f; do … done < <(find … -print0)`**
  is the safe form for file names.
- `for f in $(ls …)` / `for f in $(find …)` splits on spaces and globs the names. Never use it.
- `cmd | while read …; do count=…; done` runs the loop in a **subshell**: variables set inside are lost. Use
  `< <(cmd)` or `shopt -s lastpipe`.
- `read` returns 1 on a last line without a trailing newline, so it's skipped. Use `|| [ -n "$line" ]`.
- `IFS` modified globally breaks later word splitting; set it per command (`IFS=, read -r a b`).

### `printf` vs `echo`, `$'…'`
- `echo "$x"` treats `-n`, `-e` and backslashes differently between bash, dash (`sh` on Debian/Ubuntu interprets `\n`
  by default) and BusyBox. Use `printf '%s\n' "$x"` everywhere.
- `printf "$msg"` with user data is a format-string bug (`%` in a file name). Always `printf '%s' "$msg"`.
- `printf %q` makes a string safe to re-parse by bash (for `ssh host "cmd $(printf %q "$path")"`). It is bash-specific
  quoting and can emit `$'…'`, which dash doesn't understand (see below). If the remote login shell might not be bash,
  send data via stdin instead.
- `$'…'` (ANSI-C quotes: `$'\t'`, `$'\n'`) is bash/ksh/zsh. POSIX added it in 2024, but **dash 0.5.12 (U24's
  `/bin/sh`) prints it literally** [v] (`$a\tb`).

### Process substitution: the async trap
- `cmd > >(other)`: `other` runs **asynchronously**. When the line ends, `other` may still be writing. Verified [v]:
  `printf … > >(sleep 0.3; cat > out.txt); wc -l out.txt` saw **0 lines**; 0.5 s later the file had 2. A script that
  logs through `> >(tee -a log)` and then mails/uploads `log`, or that writes a manifest through `>(sha256sum > sums)`
  and then verifies `sums`, reads a **half-written file**. Its exit status is also ignored (not in `pipefail`).
- **Safe:** use a normal pipe/file. Or (bash ≥ 4.4) `exec {fd}> >(tee -a "$log"); pid=$!; … exec {fd}>&-; wait "$pid"`.
  `wait $!` on a process substitution works from bash 4.4 [m] (5.1 improved it).
- `<(cmd)` for *input* is safe in this respect (the reader finishes when it reads EOF), but `cmd`'s exit status is lost.

### Guards before deletion
- `rm -rf -- "${dir:?}/${sub:?}"`: `${var:?}` aborts if empty or unset. In a non-interactive bash this **exits the
  script** (status 127 seen here [v]; POSIX only says "non-zero"). Combine with `set -u`.
- `cd "$dir" || exit 1` before relative deletes: a failed `cd` without `|| exit` leaves you in the **previous dir**
  (maybe `$HOME` or `/`).
- **`shopt -s nullglob`**: without it, an unmatched `/backups/*.tar` stays as the literal string [v], so
  `for f in *.tar` runs once with `f='*.tar'`, and `rm -- *.tar` errors. With nullglob, `ls *.tar` with no matches
  lists the **current directory**, and `rm -f -- *.tar` (no args) is harmless, but `cp -- *.tar "$dst"` becomes
  `cp "$dst"`. Use arrays: `files=(*.tar); (( ${#files[@]} )) || …`. `failglob` is the stricter alternative.
- `dotglob`: off by default, so `*` misses dotfiles (`.config`!) in copy/compare scripts.

### inotifywait (inotify-tools)
- Optional on all distros (Ubuntu: installed here [v]; Fedora in EPEL for R9 [m]).
- **Helps:** trigger a sync after changes instead of polling:
  `inotifywait -q -m -r -e close_write,moved_to,delete --format '%w%f%0' --no-newline -- "$dir" | while IFS= read -r -d '' f; do …; done`
  (`%0` = NUL, from the 3.22 man page [v]).
- **Hurts:** one watch per **directory**. `fs.inotify.max_user_watches` is **65536 here** [v] (kernel ≥ 5.11 scales
  the default with RAM, up to 1,048,576 [m]); a big home tree fails with "upper limit on inotify watches reached".
  `max_user_instances` 128 [v] is shared with desktop apps (file managers, IDEs, Syncthing). **Events are lost**
  on queue overflow (`IN_Q_OVERFLOW`) and in the gap between start and watch setup. Doesn't see changes on NFS/SMB/
  FUSE made by other machines. `-r` setup on a huge tree takes minutes. Treat inotify as a *hint* and still run full
  periodic syncs. File names with newlines break line output: use the NUL format above.
  Systemd `.path` units (PathChanged=) are the lighter choice for one dir (no recursion).

---

## 12. Other useful tools

### rsync
Default: Ubuntu desktop/server [v], Fedora Workstation [m]; **not in Arch base** [d], not in Debian minimal, RHEL
minimal [m]. U22/D12 3.2.7, R9 3.2.3 [m].
- **Helps:** mirror/sync with deletes, hard-link snapshots (`--link-dest`), resumable copies.
- **Hurts:**
  - **`--delete` from the wrong/empty source wipes the destination.** An unmounted source disk = an empty dir → the
    mirror deletes everything. Guards: check the source is mounted and non-empty, use `--max-delete=N` (exit **25**
    when the limit stops deletions [v]; the project already counts first), a dry run (`-n --itemize-changes`) when the
    deletion count is high, and `--backup --backup-dir=../deleted-$(date -u +%F)` to keep what's deleted.
  - **Trailing slash:** `rsync -a src dst` makes `dst/src`; `rsync -a src/ dst` copies the *contents*. Combined with
    `--delete` the difference is data loss.
  - `-a` doesn't include `-H` (hard links), `-A` (ACLs), `-X` (xattrs) or `--numeric-ids`. For system restores:
    `-aHAX --numeric-ids` [v]. Without `--numeric-ids`, IDs are mapped **by name** on the receiver.
  - `-x`/`--one-file-system` [v] stays on one fs (twice, `-xx`, also skips the mount point dirs themselves).
  - **Exit codes [v]:** 23 = partial transfer due to error (some files not copied: permissions, I/O), 24 = source files
    vanished (normal on live systems; usually a warning), 25 = max-delete hit, 30/35 = timeouts, 10/12 = connection/
    protocol, 20 = killed. Treat 24 as warning and 23 as **failure** (with the list of files).
  - `--partial`/`-P`: a partly transferred file is kept **under its final name** (without `--partial-dir`), so it looks
    complete to anything reading the destination. Use `--partial-dir=.rsync-partial`. The default (no partial) is atomic
    per file (temp name + rename).
  - `--inplace` / `--append` overwrite the destination file directly: torn files on interruption; `--append` with
    a changed source makes a corrupted file (use `--append-verify`). Avoid them for backups, except big VM images on
    CoW storage.
  - Change detection is size+mtime only. A file changed in place with the same size and a restored mtime isn't
    copied. Use `--checksum` periodically for verification (slow).
  - Remote shell quoting: rsync ≥ 3.2.4 protects remote args by default (`--old-args` restores the old behaviour) [m].
    Paths with spaces behave differently against an older server. The `-s`/`--protect-args` flag works on both.
  - `--mkpath` [v] (≥ 3.2.3) creates missing destination dirs. **Hurts** when the destination is an unmounted mountpoint
    path: it happily creates it on the root fs.
  - `--fsync` [v] (3.2.4+ [m]): fsync each file (slow but durable on USB disks).
  - Receiver side `rrsync` (restricted rsync for authorized_keys `command=`) ships with rsync in `/usr/share/doc/...`
    or `/usr/bin/rrsync` (3.2.4+ packages it as a program [m]).
- **Safe mirror:** `rsync -aHAX --numeric-ids -x --delete-delay --max-delete="$N" --partial-dir=.rsync-partial --info=stats2 -- "$src/" "$dst/"`
  after `mountpoint -q` checks on both sides.

### at
- Not installed by default on Ubuntu desktop [v: missing here], Fedora/Arch [m]. `atd` must run. Skip it for scheduling;
  use `systemd-run --on-active=30m --unit=…` (transient timer) instead, which is always there.

### crontab (cron / cronie)
- Debian/Ubuntu `cron` (standard priority [v]; installed on server and desktop [m]). Fedora: `cronie` on most editions
  [m]. **Arch: no cron by default** [d: not in base]. openSUSE: cronie, and TW is moving to timers [m]. Minimal/
  container: none. Use systemd timers by default; cron only as an opt-in.
- **Hurts:**
  - **`%` is special:** in a crontab command line, `%` becomes a newline and everything after the first `%` is fed to
    stdin. `date +%F` in a cron line **silently breaks** the command. Escape it as `\%`, or put the command in a script.
  - Minimal **environment**: `PATH=/usr/bin:/bin`, `SHELL=/bin/sh` (dash on Debian/Ubuntu), no `XDG_RUNTIME_DIR`, no
    D-Bus, no ssh-agent, `HOME` from passwd, `LANG` unset. Scripts that work in a terminal fail in cron.
    `systemctl --user` fails (see systemctl).
  - Output is **mailed** (to a local mailbox nobody reads) or lost if no MTA. Redirect to a log or to `systemd-cat`.
    Failures are invisible otherwise.
  - Missed runs (powered off) never run later (no `Persistent=`; anacron only for daily/weekly in `/etc/cron.daily`).
  - Overlap: cron starts the next run even if the last one still runs. Wrap in `flock -n`.
  - Time zone: system local time. DST: a 02:30 job is skipped or run twice when clocks change (Vixie cron has special
    handling for jobs within the shift [m]). Use UTC-ish times (not 01:00-03:00) or systemd timers.
  - `crontab -r` (next to `-e` on the keyboard) deletes the whole crontab without asking. Edit programmatically with
    `crontab -l > tmp; edit; crontab tmp` and keep a backup. `crontab -l` exits 1 with "no crontab for user" (not
    an error to abort on).
  - The last line needs a trailing newline or cron ignores it [m].

### pv
- Not installed by default [v: missing here]. It shows pipe progress (`pv -n` for numeric progress to a log). It adds
  a pipe stage, so remember `pipefail`. Optional nicety only; `status=progress` (dd), `--info=progress2` (rsync) and the
  backup tools' own progress cover most needs.

### chrt / taskset / ionice
- `chrt --idle 0 cmd` (SCHED_IDLE) runs only when the CPU is otherwise idle. Good for compression on a desktop.
  `taskset -c 2,3 cmd` keeps a job off the cores a VM uses. Both util-linux (Fedora core [d]). Systemd equivalents:
  `CPUSchedulingPolicy=idle`, `CPUAffinity=`. **Hurts:** SCHED_IDLE jobs can starve for hours on a permanently busy
  box, and they hold repository locks meanwhile. Real-time policies (`-f`, `-r`) from a script can freeze the machine:
  never.

### lsof / fuser
- See procs section 5.

### sqlite3: consistent copies of app databases
- CLI: package `sqlite3` (Debian/Ubuntu, **not installed here** [v]), `sqlite` (Fedora/Arch/openSUSE [m]). Python's
  `sqlite3` module is always present where python3 is, and the project already uses the backup API that way.
- **Helps:** `sqlite3 app.db ".backup '/tmp/x/app.db'"` uses the online backup API: a consistent copy while the app
  runs. `VACUUM INTO '/path'` (SQLite ≥ 3.27) makes a compacted consistent copy. `PRAGMA integrity_check` (or
  `quick_check`) verifies a copy.
- **Hurts:** copying a live `app.db` with cp/rsync/restic gives a **torn** database. In WAL mode the recent
  transactions are in `app.db-wal` (missing it = lost data; copying the three files at different moments =
  corruption). `.backup` on a busy db restarts when the source changes (older versions could loop for a long time
  [m]). It needs read access plus the ability to take a shared lock (`-shm` file writable). A read-only mount of the
  app data fails in WAL mode. Quoting the path inside `.backup '…'` with a `'` in it breaks: use Python's API or
  `sqlite3 -cmd`.
- **Safe:** `python3 -c 'import sqlite3,sys; s=sqlite3.connect("file:"+sys.argv[1]+"?mode=ro",uri=True); d=sqlite3.connect(sys.argv[2]); s.backup(d); d.close()' "$db" "$tmp"`
  then `PRAGMA integrity_check` on `$tmp`. (`mode=ro` still needs the `-shm` to be writable for WAL dbs [m].)

### pg_dump / mysqldump basics
- **pg_dump:** `pg_dump -Fc -d db -f file` (custom format: compressed, selective restore with `pg_restore`). It's
  consistent by itself (one transaction snapshot). `pg_dumpall --globals-only` for roles/tablespaces (pg_dump
  **doesn't include roles**; a restore then fails on owners). The client version must be **≥ the server's major
  version**. A container's server 16 with a host client 14 fails. Run the dump *inside* the container
  (`docker exec … pg_dump`). Password via `~/.pgpass` (0600) or `PGPASSFILE`, never `PGPASSWORD` in a unit file/
  command line. Exit 0 = success. A truncated dump from a killed pg_dump is detectable with `pg_restore -l`.
- **mysqldump / mariadb-dump:** `--single-transaction --quick --routines --triggers --events`.
  `--single-transaction` is consistent **only for InnoDB** (MyISAM tables need `--lock-tables`). MariaDB ≥ 11
  renamed the tools (`mariadb-dump`; `mysqldump` is a deprecated symlink, removed in some packages [m]). Check both
  names. Password: `--defaults-extra-file=` (0600) as the **first** option, never `-pSECRET`. A dump that ends without
  `-- Dump completed` is truncated: check the last line.
- Both: write to a temp name, check the exit code **and** a sanity marker, then rename. Pipe into `zstd` with
  `pipefail`.

### dmesg / journalctl -k
- Look for I/O errors on the backup disk after a run (`journalctl -k -p err --since "$start"`). `dmesg` as a user is
  blocked where `kernel.dmesg_restrict=1` (Debian/Ubuntu default [m]).

### vmstat / iostat
- `vmstat` (procps, always present) for swap/iowait pre-checks. `iostat -dx` (sysstat; not default on most installs
  [m]) for a disk saturation view. Neither is needed in generated scripts. They're Doctor/diagnostic material.

### Others worth a line
- `udisksctl power-off -b /dev/sdX` (udisks2, desktops): spin down and detach a USB disk after unmount.
- `cryptsetup luksHeaderBackup`: a LUKS header backup is the single most valuable "tiny file" to keep offsite for
  encrypted backup disks.
- `age` (not default anywhere [m]): simple modern file encryption, a better choice than `openssl enc`.
- `restic`/`borg`/`kopia` exit codes: restic 3 = "some source files could not be read" (snapshot made but incomplete)
  [m: restic ≥ 0.10]; borg 1 = warning, 2 = error [m]; don't map all non-zero to "failed" or zero to "complete".

---

## 13. Availability matrix (default install)

✔ = present by default on a normal desktop/server install; ◐ = present on some editions or pulled in by
common packages; ✘ = install it (package name). Minimal/container images: assume only coreutils, bash (not always
on Alpine), findutils (BusyBox find on Alpine), util-linux-core, tar, gzip. **[m] unless marked**; Ubuntu column verified on an Ubuntu 24.04-based test machine
where a [v] is shown.

| tool | Debian 12 | Ubuntu 22/24 | Fedora | Arch/Manjaro | openSUSE | Rocky/Alma 9 | BusyBox applet |
|---|---|---|---|---|---|---|---|
| coreutils, findutils, tar, gzip, xz | ✔ | ✔ [v] | ✔ | ✔ [d] | ✔ | ✔ | ✔ (reduced) |
| util-linux (full) | ✔ | ✔ [v] | ◐ (core only on minimal [d]) | ✔ [d] | ✔ | ✔ | partly |
| flock | ✔ | ✔ [v] | ✔ [d] | ✔ | ✔ | ✔ | ✘ [v] |
| procps (pgrep) | ✔ | ✔ [v] | ✔ | ✔ [d] | ✔ | ✔ | ps only [v] |
| psmisc (fuser) | ◐ | ✔ [v] | ✔ | ✔ [d] | ✔ | ✔ | ✘ |
| lsof | ◐ | ✔ [v] | ◐ | ✘ `lsof` | ◐ | ◐ | ✘ |
| acl / attr | ◐ | ✔ [v] | ✔ | ✔ | ✔ | ✔ | ✘ |
| e2fsprogs (chattr) | ✔ | ✔ [v] | ◐ | ◐ | ◐ | ✔ | ✘ |
| diffutils | ✔ | ✔ | ◐ | ✘ `diffutils` [d: not in base] | ✔ | ✔ | diff, cmp [v] |
| openssh-client | ◐ | ✔ [v] | ✔ | ✘ `openssh` [d] | ✔ | ✔ | ✘ |
| rsync | ◐ | ✔ [v] | ✔ | ✘ `rsync` [d] | ✔ | ◐ | ✘ |
| curl | ◐ | ✔ [v] | ✔ | ✔ (pacman dep) | ✔ | ✔ | wget only [v] |
| zstd | ◐ | ✔ [v] | ✔ | ✔ | ✔ | ✔ | ✘ [v] |
| pigz | ✘ | ✔ [v here] | ✘ | ✘ | ✘ | ✘ | ✘ |
| gpg | ◐ (gpgv) | ✔ [v] | ✔ | ✔ | ✔ | ✔ | ✘ |
| cron | ✔ | ✔ [v] | ◐ cronie | ✘ `cronie` [d] | ◐ | ✔ cronie | crond [v] |
| sqlite3 CLI | ✘ `sqlite3` | ✘ [v] | ◐ `sqlite` | ◐ `sqlite` (lib yes) | ◐ | ✘ | ✘ |
| smartctl | ✘ `smartmontools` | ✘ (installed here [v]) | ◐ | ✘ | ◐ | ✘ | ✘ |
| inotifywait | ✘ `inotify-tools` | ✘ (here [v]) | ✘ | ✘ | ✘ | ✘ (EPEL) | ✘ |
| pv / at / nvme-cli | ✘ | ✘ [v] | ✘ | ✘ | ✘ | ✘ | ✘ |
| sysstat (iostat) | ✘ | ◐ | ✘ | ✘ | ✘ | ✘ | ✘ |
| btrfs-progs | ◐ | ◐ (here [v]) | ✔ | ◐ | ✔ | ✘ (not in RHEL 9) | ✘ |
| zfs | ✘ (contrib) | ✘ `zfsutils-linux` | ✘ (OpenZFS repo) | ✘ (AUR/archzfs) | ✘ | ✘ (zfsonlinux repo) | ✘ |
| xfsprogs | ◐ | ✔ [v] | ✔ | ◐ | ✔ | ✔ | ✘ |
| systemd-inhibit, systemd-run | ✔ | ✔ [v] | ✔ | ✔ | ✔ | ✔ | n/a |

Rule for generated scripts: everything a job needs at run time is checked when the job is **saved** (the app can
offer to install it), and the script itself checks with `command -v` and fails with a clear message (never a silent
skip of a safety step).

---

## 14. Ideas this enables for backupmanager (ranked by value to data safety)

Checked against `src/` with grep: `systemd-inhibit`, `fsfreeze`, `lsof` aren't used yet; `chattr` only for `+C`;
sqlite is done through Python's backup API (`27_prebackup_steps.py`); `--max-delete` counting exists
(`14_sync_jobs.py`); `find -xdev` is used for permission fixes (`06_disks.py`).

1. **Mounted-and-right-disk guard everywhere a destination or sync source is a mount point** (`mountpoint -q` +
   `findmnt -n -o UUID -T` == the saved UUID), and `chattr +i` on the **empty mountpoint directory** while unmounted,
   so a missing disk can never be written into or synced from. Highest value: it stops the "mirror an empty folder →
   delete everything" disaster and the "filled the root disk" one. (The project already uses mountpoint/findmnt in
   places. An audit that *every* generated script has the guard would be the action.)
2. **Exit-code mapping per tool, done once in `src/lib/`:** tar 1 = warning with the file list, rsync 23 = failure /
   24 = warning / 25 = deletion limit, restic 3 = incomplete snapshot, smartctl bit 3/4 = urgent and bit 6/7 = "old
   errors", cmp/diff 2 = trouble, `timeout` 124/137. The danger is the two-way error: false "OK" hides broken backups;
   false "failed" trains people to ignore alerts.
3. **`systemd-inhibit --what=sleep:idle --mode=block`** around user and root backup/prune/check runs on laptops and
   desktops (`[ -d /run/systemd/system ] && command -v systemd-inhibit` guard, run unwrapped if it fails). This
   prevents suspend mid-backup (stale locks, half-written packs, failed runs at 03:00 that nobody notices). Don't
   inhibit the lid switch. Show active inhibitors in the Doctor (`systemd-inhibit --list`).
4. **`set -Eeuo pipefail` + PIPESTATUS audit, and no `> >(…)` for anything read later** (logs mailed/uploaded,
   manifests). The verified async trap would produce silently truncated logs or checksum files.
5. **Consistent databases:** extend the pre-backup step to warn when a backup source contains a live SQLite file
   (`*.db`/`*.sqlite` with a `-wal` next to it, or `lsof -t -- file` non-empty) that isn't covered by a dump step;
   offer the existing backup-API dump. Same for Postgres/MariaDB data dirs (`PG_VERSION`, `ibdata1`) found in a
   source: "these files will be torn; add a dump step".
6. **Freshness and clock guard:** before time-based retention (`find -mtime`, keep-within), require
   `timedatectl show -p NTPSynchronized --value` = yes or a clock that isn't before the newest existing backup.
   A Pi booting in 1970 or a year in the future can make retention delete the wrong archives.
7. **`rm --one-file-system` and `find -xdev` in every generated recursive delete** (retention of tar/dump folders,
   temp cleanup), plus `${var:?}` and `--`. Cheap, prevents deleting through a mount inside a backup folder.
   BusyBox `rm` lacks it, so restore-kit scripts on rescue systems need `find -xdev … -exec rm`.
8. **Append-only/immutable local archives (opt-in, typed confirmation):** `chattr +i` on finished tar archives and
   the restore kit; the retention job lifts it (`chattr -i`) just before deleting, as root. For restic/borg prefer
   the tools' own append-only modes (borg `append_only`, restic rest-server `--append-only`, restricted SSH keys
   `restrict,command=`). `chattr +a` on a restic repo breaks its lock/index handling. Explain that it guards against
   user-level malware, not root.
9. **Restricted keys on remote destinations:** generate `authorized_keys` lines with
   `restrict,command="borg serve --append-only --restrict-to-path …"` / `rrsync -wo` so a stolen laptop key can't
   erase the offsite copy. Big ransomware win for the SSH paths.
10. **Disk-full and reserved-blocks pre-checks:** `df --output=avail` (or the btrfs/zfs equivalents) against the last
    run's size; on ext4 backup disks, show the 5% reservation and offer `tune2fs -m 0/1` (typed confirmation, data
    disks only).
11. **`sync -f` + checked `umount` + `udisksctl power-off`** at the end of USB-disk jobs, with a "safe to unplug"
    note only after all three succeed. Never `umount -l`.
12. **SMART polling that doesn't wake sleeping disks** (`smartctl -n standby,0`) and bitmask decoding; NVMe fields.
13. **`timeout --kill-after` around every network step** and `TimeoutStartSec=` in every oneshot unit, so a hung NFS/SSH
    never blocks future runs forever. Pair it with a stale-lock note (restic unlock / borg break-lock only after
    checking no run is alive via the flock).
14. **`flock -o`** (or closing the lock fd) when a job may leave background children (ssh ControlMaster, rclone
    mounts), so a lock is never held by a stray process.
15. **`unshare -m` for temporary mounts** in restore/verify steps (snapshot browse, image inspection), so a crashed
    script never leaves a mount behind.
16. **ACL/xattr completeness check after restore drills:** compare `getfacl -R -P` and `getfattr -d -m -` of a
    sample between source and restore. That catches `tar` without `--xattrs --acls`, and restores to FAT/exFAT.
17. **UTC sortable names everywhere** (`date -u +%Y%m%dT%H%M%SZ`) and `LC_ALL=C` around sort/comm/join in
    generated scripts (already done in at least one place, `17_snapshots_engines.py`).

---

## 15. Top 25 traps for backup scripts (with the safe pattern)

1. **Mirroring from an empty/unmounted source deletes the destination.** → `mountpoint -q "$src"` + UUID check +
   "source not empty" check + `rsync --max-delete=N` + `--backup-dir`.
2. **Writing into an unmounted mountpoint** fills `/` and the "backup" lives on the wrong disk. →
   `mountpoint -q "$dst" || exit`; `chattr +i` on the empty mountpoint dir.
3. **`rm -rf "$DIR/"*` with an empty `$DIR`.** → `rm -rf --one-file-system -- "${DIR:?}/"*` after `cd -P -- "$DIR"`
   and a path allow-list check; `set -u`.
4. **Pipelines hide failures** (`restic … | tee log` → 0). → `set -o pipefail`; inspect `PIPESTATUS` right away.
5. **`set -e` silently off** inside functions called with `||`/`&&`/`if`, and for `local x=$(cmd)`. → explicit
   `|| fail` on every critical command; `local x; x=$(cmd) || fail`.
6. **`find dir -delete -name x` deletes everything** (verified). → `-delete` last; dry run with `-print` first;
   `-xdev -mindepth 1`.
7. **Recursive deletes/chmods cross mount points** (USB, NFS, bind mounts). → `rm --one-file-system`, `find -xdev`,
   `rsync -x`, `tar --one-file-system`; remember bind mounts of the same fs are not caught.
8. **Copying live databases** (SQLite with WAL, Postgres/MySQL data dirs) gives torn, unrestorable copies. →
   sqlite backup API / `.backup` / `VACUUM INTO`; `pg_dump -Fc`; `mysqldump --single-transaction`; or a filesystem
   snapshot plus app-level freeze.
9. **Exit codes misread:** tar 1, rsync 23/24, restic 3, smartctl bitmask, cmp/diff 2, timeout 124/137, curl 0 on
   HTTP 404 without `--fail`. → a per-tool mapping into ok / warning / failed.
10. **`curl` without `--fail`** saves an error page as your download or "sends" a failed alert. →
    `curl --fail --proto '=https' --max-time …` and verify a SHA-256.
11. **Secrets on command lines** (`-pPASS`, `--passphrase`, `-u user:pass`, `PGPASSWORD=` in a unit, URL tokens)
    visible in `ps`, sudo logs, the journal and `systemctl show`. → files (0600) / fds / stdin: `--passphrase-fd`,
    `curl -K -`, `--defaults-extra-file`, `RESTIC_PASSWORD_FILE`, `LoadCredential=` in units.
12. **Interactive prompts in unattended jobs hang forever** (ssh host key/password, gpg pinentry, `rm -i` aliases,
    pagers). → `ssh -o BatchMode=yes`, `gpg --batch --pinentry-mode loopback`, `--no-pager`, `SYSTEMD_PAGER=`,
    stdin from `/dev/null`.
13. **No timeouts on network/disk steps** (dead NFS, a half-open SSH). → `ConnectTimeout`, `ServerAliveInterval`,
    `timeout --kill-after`, `TimeoutStartSec=` in oneshot units.
14. **Overlapping runs** (cron starts the next run while the last one still prunes). → `flock -n -E 75` on an fd in
    `/run/lock`; never delete lock files; watch inherited fds.
15. **Locale-dependent sort/comm** gives wrong "missing/extra" lists that drive deletes. → `LC_ALL=C` and
    NUL-separated lists (`sort -z`, `comm -z`, `find -print0`, `xargs -0r`).
16. **File names with spaces/newlines/leading dashes.** → quote every expansion, `--` before paths, `-print0`/
    `read -r -d ''`, `printf '%s\n'`, never `for f in $(ls)`.
17. **Process substitution is async**: `> >(tee log)` / `>(sha256sum > sums)` may be unfinished when the next line
    reads the file (verified). → normal pipes/files, or `wait` on the substitution's PID (bash ≥ 4.4).
18. **Metadata silently dropped:** tar without `--xattrs --acls --selinux`, rsync without `-HAX --numeric-ids`, cp to
    FAT/exFAT, restores that map owners by name. → explicit flags; `--numeric-owner`/`--numeric-ids` for system
    restores; check after restore drills.
19. **Non-atomic writes of state/marker/config files** (a power cut leaves a zero-length or half file). → temp file
    in the same dir → fsync (`sync FILE`) → `mv -T` → `sync -f DIR`.
20. **Suspend/shutdown mid-backup** (stale locks, half-written data, silent failures). → `systemd-inhibit --what=sleep:idle`;
    timers with `Persistent=true`; tools that resume (restic/borg) rather than half-copied tars.
21. **Clock problems**: local-time names across DST, unsynced clocks at boot (Pi), retention by mtime on restored
    files. → UTC names, `NTPSynchronized` check, retention by the job's own records, never by data mtimes.
22. **Wrong process killed** by `pkill -f`/`pgrep -f` (it matches itself, editors, other users) or stale PID files
    (PID reuse). → systemd owns the processes (`systemctl stop`), `flock` for "is it running", `-u`/`-x` when you must.
23. **User timers/`systemctl --user` don't run without a session** (no linger, cron/ssh without `XDG_RUNTIME_DIR`). →
    `loginctl enable-linger`, `systemctl --user -M user@`, or system units with `User=`.
24. **cron's `%`, PATH and environment**: `date +%F` breaks the line, tools aren't found, output mailed to nowhere. →
    call a script from cron, set `PATH` in the script, log to the journal, `flock` the job; prefer systemd timers.
25. **Root following user-controlled paths** (symlink swaps in a user-writable dir during chown/chmod/rm/tar
    extraction). → root jobs never act in user-writable trees (the project's sealed-root design); otherwise `cd -P` into
    a root-owned dir, `chown -h`, `find -xdev … -exec … {} +` with `-P`, `setpriv`/`runuser` to act as the owner, and
    extract archives into fresh empty dirs.

Honourable mentions: `umount -l` before unplugging; `gpg` symmetric key caching (`--no-symkey-cache`);
`openssl enc` without authentication or with weak KDF; `ionice`/`IOWeight=` doing nothing on mq-deadline/none
(use bandwidth limits); ext4's 5% reserved blocks; `cp -n` exit status differing by distro; `cp`'s
reflink default (9.0+) making "copies" that share blocks.

---

## Sources

- Local: `--help`, `--version` and man pages on the reference machine (Ubuntu 24.04 base), plus small experiments
  in a scratch directory (find -delete order, pipefail, process substitution timing, sort collation, pgrep -f
  self-match, nullglob, openssl KDF warning, mktemp modes, systemctl --user without a bus, ionice schedulers).
- GNU coreutils NEWS (cp -n history across 9.2-9.6, reflink=auto default in 9.0):
  https://raw.githubusercontent.com/coreutils/coreutils/master/NEWS
- Fedora `util-linux-core` file list: https://packages.fedoraproject.org/pkgs/util-linux/util-linux-core/
- Arch `base` dependencies: https://archlinux.org/packages/core/any/base/
- rsync(1), tar(1), smartctl(8) man pages (exit values) as installed.
- Everything marked [m] is from general knowledge and should be confirmed on that distro before code depends on it.
