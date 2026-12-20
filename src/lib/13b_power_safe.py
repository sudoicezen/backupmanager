# --- ⚡ SAFE FROM A POWER CUT: "done" is only said once it's on the disk, and what a cut-off run left is looked at ---

# A program that "wrote" a file handed it to the computer's memory; the disk gets it up to half a minute later (a slow USB
# disk: minutes). After a power cut in between, ext4 shows the file with its right size and date, and nothing but zeros in
# it. rclone and rsync don't wait for the disk. restic, Borg and Kopia do, for every file of a repository (looked at with
# strace, 2026-12-16), so their runs need nothing from here.
# `sync -f` (syncfs) writes out one filesystem, and fails when the disk refused something. Over NFS and SMB it hands
# over what isn't there yet, as does closing a file. A FUSE filesystem passes nothing on: one that stores on this computer
# (mergerfs, encrypted folders) is done by its disks; sshfs, rclone and the like have their server.
FLUSH_BASH = r"""# "done" is said when it's on the disk, not while it's only in this computer's memory (a power cut then leaves files of zeros)
bm_bounded() {   # bm_bounded SECONDS OUTPUT COMMAND… → its exit code, or 124 when it took longer. Not `timeout`: what waits
    # for a disk can't be ended, and timeout would wait with it. (It holds none of this script's locks)
    local MAX="$1" OUT="$2" PID T0=$SECONDS W=0.02; shift 2
    ( for F in /proc/self/fd/*; do F="${F##*/}"; [[ "$F" =~ ^[0-9]+$ ]] && (( F > 2 )) && eval "exec $F>&-"; done 2>/dev/null
      exec "$@" >"$OUT" 2>&1 <"${BM_IN:-/dev/null}" ) &
    PID=$!
    while kill -0 "$PID" 2>/dev/null; do
        if (( SECONDS - T0 >= MAX )); then kill "$PID" 2>/dev/null; disown "$PID" 2>/dev/null; return 124; fi
        sleep "$W"; if (( SECONDS - T0 > 5 )); then W=1; else W=0.1; fi
    done
    wait "$PID"
}
bm_flush_one() {   # bm_flush_one PATH [file]: the filesystem it's on, or that one file or folder alone. 0 on the disk; 1 refused;
    # 2 not done in time (BM_FLUSH_WHY)
    local E RC MAX="${BM_FLUSH_SECS:-1500}"     # (25 minutes: less than the watchdog's 30. Memory holds no more than a slow disk takes in that time)
    BM_FLUSH_WHY=""
    E=$(mktemp) || { BM_FLUSH_WHY="no room for a temporary file"; return 2; }
    bm_bounded "$MAX" "$E" env LC_ALL=C sync $([[ "${2:-}" == file ]] || echo -f) -- "$1"; RC=$?
    if (( RC != 0 && RC != 124 )) && [[ -e "$1" ]] && grep -qiE "invalid option|extra operand|unrecognized|unexpected argument|usage:|error opening|cannot open|can't open|permission denied|invalid argument|not supported|not implemented|inappropriate" "$E"; then
        bm_bounded "$MAX" "$E" env LC_ALL=C sync; RC=$?      # (a sync that can't do one filesystem - coreutils before 8.24 -, a folder it may not open, or a share that can't do folders: all of them)
    fi
    if (( RC == 124 )); then BM_FLUSH_WHY="the disk of $1 didn't have it all after $(( MAX / 60 )) minutes"; RC=2
    elif (( RC != 0 )); then BM_FLUSH_WHY="the disk of $1 refused it: $(head -n 1 "$E" | cut -c1-200)"; RC=1; fi
    rm -f -- "$E"
    return $RC
}
bm_rclone_left() {   # bm_rclone_left PATH: how many files the rclone mount holding PATH still has to upload from its cache here
    # ("Dirty" in its cache's notes, as rclone keeps them), or "?" when that can't be seen. Where this mount's own notes can't be told
    # apart, every mount's are counted: it waits longer, never says "arrived" too early. (Clonezilla's upload wait counts the same marks)
    local T SRC PID A A1 C="" NEXT="" D FOUND=""
    # (-r: names with a space come escaped, \x20 — printf %b gives them back as they are)
    T=$(printf '%b' "$(findmnt -rn -o TARGET --target "$1" 2>/dev/null | tail -n 1)"); SRC=$(printf '%b' "$(findmnt -rn -o SOURCE --target "$1" 2>/dev/null | tail -n 1)")
    [[ -n "$T" ]] || { echo '?'; return; }
    for PID in $(pgrep -u "$EUID" -x rclone 2>/dev/null); do      # (the rclone serving this mount: its own --cache-dir, if it has one)
        mapfile -d '' -t A < "/proc/$PID/cmdline" 2>/dev/null || continue
        D=""; for A1 in "${A[@]}"; do [[ "${A1%/}" == "${T%/}" ]] && D=1; done
        [[ -n "$D" ]] || continue
        FOUND=1
        for D in "${A[@]}"; do
            if [[ -n "$NEXT" ]]; then C="$D"; NEXT=""; elif [[ "$D" == --cache-dir ]]; then NEXT=1; elif [[ "$D" == --cache-dir=* ]]; then C="${D#--cache-dir=}"; fi
        done
        break
    done
    [[ -n "$FOUND" ]] || { echo '?'; return; }     # (not our rclone, or one we can't look into: not guessed)
    C="${C:-${XDG_CACHE_HOME:-$HOME/.cache}/rclone}/vfsMeta"
    [[ -d "$C" ]] || { echo 0; return; }       # (nothing ever waited in it)
    [[ "$SRC" == ?*:* && -d "$C/${SRC%%:*}" ]] && C="$C/${SRC%%:*}"
    LC_ALL=C grep -rlsE '"Dirty": *true' -- "$C" 2>/dev/null | wc -l
}
bm_rclone_settle() {   # bm_rclone_settle PATH: give an rclone mount's upload a little time (BM_UPLOAD_SECS, 2 minutes); what's still
    # waiting then is said in BM_UPLOADING. Not a failure: it's safe in the cache here and goes on uploading while the mount runs
    local N T0=$SECONDS MAX="${BM_UPLOAD_SECS:-120}"
    N=$(bm_rclone_left "$1")
    while [[ "$N" =~ ^[0-9]+$ ]] && (( N > 0 && SECONDS - T0 < MAX )); do sleep 3; N=$(bm_rclone_left "$1"); done
    if [[ "$N" =~ ^[1-9][0-9]*$ ]]; then
        BM_UPLOADING="$N file(s) written to $1 are still uploading to $(printf '%b' "$(findmnt -rn -o SOURCE --target "$1" 2>/dev/null | tail -n 1)"): they are safe in this computer's rclone cache, NOT on the other side yet. Keep the mount running until they're up"
    fi
    return 0
}
bm_flush() {   # bm_flush PATH: what was written there is on the disk (0), or BM_FLUSH_WHY says why not
    local T
    BM_FLUSH_WHY=""
    case "$(findmnt -n -o FSTYPE --target "$1" 2>/dev/null | tail -n 1)" in
        fuse.rclone) bm_rclone_settle "$1" ;;      # ("copied" means arrived: a mount uploads after the copy said done)
        fuse.sshfs|fuse.s3fs|fuse.gcsfuse|fuse.goofys|fuse.curlftpfs|fuse.davfs*|fuse.gvfsd-fuse|fuse.glusterfs|fuse.ceph*) return 0 ;;
        fuse|fuse.*)      # (which disks are under it isn't known: every one of this computer)
            while IFS= LC_ALL=C read -r T; do bm_flush_one "$(printf '%b' "$T")" || return; done < <(
                findmnt -rn -o TARGET -t ext2,ext3,ext4,xfs,btrfs,zfs,f2fs,bcachefs,jfs,vfat,exfat,ntfs,ntfs3,fuseblk 2>/dev/null) ;;
        *) bm_flush_one "$1" ;;
    esac
}
bm_place() {   # bm_place TEMP FINAL: a finished file gets its name: written out, renamed, and the name written out too
    BM_FLUSH_WHY="it couldn't be renamed"
    bm_flush_one "$1" file && mv -f -- "$1" "$2" && bm_flush_one "$(dirname -- "$2")" file
}
"""

# One file or folder, in plain sh, for a script's small steps (dumps) run as the folder's owner: $1 is on the disk, or exit 1.
# (a sync that knows no files - coreutils before 8.24 -, or a place that can't do one file: everything)
FLUSH_FILE_SH = ("E=$(LC_ALL=C sync -- \"$1\" 2>&1) || case \"$E\" in *\"nput/output error\"*|*\"o space left\"*|*\"uota exceeded\"*) "
                 "echo \"    $E\" >&2; exit 1 ;; *) sync ;; esac")

# A restore counts as done when its files are on the disk: RESTORE_FLUSH_SH N PLACE… N FOLDER-ABOVE… COMMAND…
# (restic gives the folders above what it brings back the owner and permissions of the backup: one you closed since was open again, and as root
# /home/you got the old computer's user number. They're put back, also when the restore is stopped in the middle)
RESTORE_FLUSH_SH = FLUSH_BASH + r"""
N=$1; shift; P=("${@:1:N}"); shift "$N"
N=$1; shift; UP=("${@:1:N}"); shift "$N"
N=$1; shift; IN=("${@:1:N}"); shift "$N"
WAS=(); for d in "${UP[@]}"; do [[ -d "$d" && ! -L "$d" ]] && WAS+=("$(stat -c '%i %u:%g %a' -- "$d") $d"); done
# (and the folders that are there already, at and inside what's restored: restic gives them the backup's owner and
# permissions — a folder you closed since was open to others again)
for t in "${IN[@]}"; do
    [[ -d "$t" && ! -L "$t" ]] || continue
    while IFS= LC_ALL=C read -r -d '' w; do WAS+=("$w"); done < <(find "$t" -xdev -type d -printf '%i %U:%G %m %p\0' 2>/dev/null)
done
up_back() {
    local w i o m d I O M
    for w in "${WAS[@]}"; do
        read -r i o m d <<<"$w"; d="${w#"$i $o $m "}"
        [[ -d "$d" && ! -L "$d" ]] && read -r I O M < <(stat -c '%i %u:%g %a' -- "$d") && [[ "$I" == "$i" ]] || continue
        [[ "$O" == "$o" ]] || chown -- "$o" "$d" 2>/dev/null
        [[ "$O $M" == "$o $m" ]] || chmod -- "$m" "$d"
    done
}
trap up_back EXIT
"$@" <&0 & C=$!
trap 'kill "$C" 2>/dev/null' INT TERM HUP
while :; do wait "$C"; R=$?; kill -0 "$C" 2>/dev/null || break; done
trap - INT TERM HUP
up_back
(( R == 0 )) || exit "$R"
for p in "${P[@]}"; do
    while [[ ! -e "$p" && "$p" == /?* ]]; do p=$(dirname -- "$p"); done
    bm_flush "$p" || { echo "ERROR: the files were put back, but $BM_FLUSH_WHY. They may not survive a power cut: check that disk, then restore again."; exit 1; }
done
exit 0"""


def restore_on_disk(cmd: list[str], places: list[str]) -> list[str]:
    """A restore's command that ends well only when what it wrote is on the disk (root's stays one root command)."""
    sudo = cmd[:2] if cmd[:2] == ["sudo", "-n"] else []
    where: dict = {}
    for p in places:      # (one per filesystem)
        q = os.path.abspath(p)
        while not os.path.lexists(q) and q != "/":
            q = os.path.dirname(q)
        try:
            where.setdefault(os.stat(q).st_dev, p)
        except OSError:
            where.setdefault(p, p)
    at = [os.path.abspath(p) for p in places]
    above = sorted({d for p in at for d in map(str, Path(p).parents) if not any(d == x or d.startswith(x.rstrip("/") + "/") for x in at)}, key=len)
    return [*sudo, "bash", "-c", RESTORE_FLUSH_SH, "restore", str(len(where)), *where.values(), str(len(above)), *above,
            str(len(at)), *at, *cmd[len(sudo):]]


def on_disk_problem(path: str, root: bool = False) -> str:
    """What was just written at this place: "" once it's on the disk, else why not. May take minutes (never on the app's own thread).
    root: written as root - asked as root too (a folder closed to you can't be looked at: a good restore was called damaged)."""
    rc, out = _run_quiet([*(["sudo", "-n"] if root else []), "bash", "-c", FLUSH_BASH + 'bm_flush "$1" || { echo "$BM_FLUSH_WHY"; exit 1; }', "flush", path], timeout=1800)
    return "" if rc == 0 else out.strip()[-300:] or "the disk gave no answer"


def flush_fd(fd: int) -> None:
    """A file to its disk. OSError when the disk refused it — not for a filesystem that has no such thing."""
    import errno
    try:
        os.fsync(fd)
    except OSError as e:
        if e.errno not in (errno.EINVAL, errno.ENOTSUP, errno.ENOSYS):
            raise


# Clearing by age ("older than N days") trusts today's date. A wrong one for a single run (an empty clock battery, a small
# computer without one) made every copy look old, and all of them went. So each job notes when it ran: after a jump nothing is
# cleared for its age for 14 days. A copy dated by the wrong clock then still gets 14 days too.
# The same rule in bash and in Python, over the same note: "last run, longest usual gap, a jump not yet known to be real, hold until".
CLOCK_BASH = r"""bm_clock_steady() {   # bm_clock_steady NOTE: may things go for their age? 0 yes; 1 no, the date just jumped; 2 no, it did in the last 14 days
    local N L G P H X R=0 FIRST=1 HOLD=$(( 14 * 86400 ))
    N=$(date +%s)
    [[ -e "$1" ]] && FIRST=0
    { read -r L G P H X < <(tr -d '\0' < "$1"); } 2>/dev/null
    if (( FIRST )); then L=$N G=0 P=0 H=0      # (the first run: nothing to compare with)
    elif [[ ! "$L $G $P $H" =~ ^[0-9]{1,12}\ [0-9]{1,12}\ [0-9]{1,12}\ [0-9]{1,12}$ ]]; then L=$N G=0 P=0 H=$((N + HOLD)) R=1      # (a damaged note)
    elif (( N < L - 86400 )); then      # (back in time: it was ahead before, or is behind now. Some hours do no harm: a computer that
        # also runs Windows starts with them wrong every time, and would never have cleared anything again)
        G=0 P=0 H=$((N + HOLD)) R=1
    else
        (( P > G )) && G=$(( P < 7776000 ? P : 7776000 ))      # (it went on from there: the computer was off that long, and may be again. 90 days at most)
        P=0
        if (( N - L > 2 * G + 3 * 86400 )); then P=$((N - L)) H=$((N + HOLD)) R=1      # (much longer than ever between two runs)
        else (( N - L > G )) && G=$((N - L)); (( N < H )) && R=2; fi
    fi
    { mkdir -p -- "${1%/*}" && printf '%s %s %s %s\n' "$N" "$G" "$P" "$H" > "$1.tmp" && mv -f -- "$1.tmp" "$1"; } 2>/dev/null
    return $R
}
"""
CLOCK_NOTE = HOME / ".cache" / "backupmanager" / "clock"      # (the app's own; a job's script keeps one beside its status)


def clock_steady(note: Path | None = None) -> bool:
    """bm_clock_steady in Python: may things go for their age today?"""
    note = note or CLOCK_NOTE
    now, hold, steady = int(time.time()), 14 * 86400, True
    last, gap, jump, until = now, 0, 0, 0
    with contextlib.suppress(FileNotFoundError):
        try:
            last, gap, jump, until = (int(x) for x in note.read_text().split())
        except (OSError, ValueError) as e:
            if isinstance(e, FileNotFoundError):
                raise
            until, steady = now + hold, False
    if not steady:
        pass
    elif now < last - 86400:
        gap, jump, until, steady = 0, 0, now + hold, False
    else:
        gap, jump = max(gap, min(jump, 90 * 86400)), 0
        if now - last > 2 * gap + 3 * 86400:
            jump, until, steady = now - last, now + hold, False
        else:
            gap, steady = max(gap, now - last), now >= until
    with contextlib.suppress(OSError):
        note.parent.mkdir(parents=True, exist_ok=True)
        tmp = note.with_name(f"{note.name}.{os.getpid()}.tmp")
        tmp.write_text(f"{now} {gap} {jump} {until}\n")
        os.replace(tmp, note)
    return steady


def write_flushed(path: Path, text: str) -> None:
    """A small file, on the disk when this returns: what's noted about it elsewhere counts on it."""
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
        fh.flush()
        flush_fd(fh.fileno())


def flush_folder(folder: Path) -> None:
    """The names in a folder, to its disk."""
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        flush_fd(fd)
    finally:
        os.close(fd)


# A sync that was cut off. A note says when a run began to write; it goes when the run's files are on the disk. One
# that's still there after a restart: files changed on the copy since then are compared by what's IN them, once, and put
# right from the good side (rclone and rsync compare size and date, and both are right on a file of zeros).
CUT_BASH = r"""bm_boot_id() { cat /proc/sys/kernel/random/boot_id 2>/dev/null || echo unknown; }
bm_note_places() {   # this pair's folders on this computer, one per line: the ones it writes into; then, each after a "<", the ones it reads
    local S M
    for M in "" "<"; do
        for S in "$SOURCE" "$DEST"; do
            [[ "$SYNC_MODE" == bisync || "$S" == "$([[ -z "$M" ]] && printf '%s' "$DEST" || printf '%s' "$SOURCE")" ]] || continue
            [[ "$S" == /* && "$S" != *$'\n'* ]] && printf '%s%s\n' "$M" "$(realpath -m -- "$S" 2>/dev/null || printf '%s' "$S")"
        done
    done
    return 0
}
bm_overlap() { [[ -n "$1" && -n "$2" && ( "${1%/}/" == "${2%/}/"* || "${2%/}/" == "${1%/}/"* ) ]]; }      # (one folder is the other, or inside it)
bm_waits_for() {   # syncs in a chain (A to B, then B to C): B may hold files a power cut emptied, and the sync that writes there hasn't
    # put them right yet. Copied on now, they'd stay damaged in C: their size and date are right, so nobody looks again. True:
    # this run waits (UP_JOB, UP_PLACE) - for a day at most, that sync may never run again
    local F T B L R HIT STAMP="${STATUS_FILE%.last}.waits" NOW
    local -a READS=() W=() OWN=()
    UP_JOB="" UP_PLACE=""
    for R in "$SOURCE" "$([[ "$SYNC_MODE" == bisync ]] && printf '%s' "${DESTS[0]}")"; do
        [[ "$R" == /* ]] && READS+=("$(realpath -m -- "$R" 2>/dev/null || printf '%s' "$R")")
    done
    for F in "${STATUS_FILE%.last}".writing.*; do [[ -f "$F" ]] && mapfile -t -O "${#OWN[@]}" OWN < <(tail -n +2 -- "$F" 2>/dev/null | tr -d '\0' | grep -a '^/'); done
    (( ${#READS[@]} )) && for F in "${STATUS_FILE%/*}"/*.writing.* "@@ROOT_STATUS@@"/*.writing.*; do
        [[ -f "$F" && "$F" != *.tmp && "$F" != "${STATUS_FILE%.last}".writing.* ]] || continue
        mapfile -t W < <(tr -d '\0' < "$F" 2>/dev/null)
        read -r T B _ <<<"${W[0]:-}"
        [[ "$B" == "$(bm_boot_id)" ]] && continue      # (it's running, or it was only ended: nothing is lost)
        HIT=""
        for L in "${W[@]:1}"; do
            for R in "${READS[@]}"; do bm_overlap "$L" "$R" && { HIT="$L"; break 2; }; done
        done
        [[ -n "$HIT" ]] || continue
        # (stopped, or it was going on while this computer was shut down as it should be: everything got to the disk)
        [[ "$B" != failed && "$T" =~ ^[0-9]{1,12}$ && "$(bm_last_stop "$T")" == clean ]] && continue
        # (a circle - two two-way syncs with a folder in common, or A to B and B to A - both cut off: one of them has to go first)
        if [[ "${F##*/}" > "$JOB_ID.writing." ]]; then
            for L in "${W[@]:1}"; do
                [[ "$L" == "<"* ]] && for R in "${OWN[@]}"; do bm_overlap "${L#<}" "$R" && continue 3; done
            done
        fi
        UP_JOB="${F##*/}" UP_JOB="${UP_JOB%%.writing.*}" UP_PLACE="$HIT"; break
    done
    if [[ -z "$UP_JOB" ]]; then rm -f -- "$STAMP"; return 1; fi
    NOW=$(date +%s)
    [[ -e "$STAMP" ]] || { : > "$STAMP"; give_back "$STAMP"; }
    L=$(stat -c %Y -- "$STAMP" 2>/dev/null || echo 0)
    (( NOW - L < 86400 && L <= NOW + 600 )) && return 0
    [[ -s "$STAMP" ]] || { echo said > "$STAMP"; touch -d "@$(( L < NOW ? L : NOW - 86401 ))" -- "$STAMP"
        log_msg "WARNING: $UP_PLACE may hold files a power cut damaged - sync $UP_JOB, which writes there, hasn't run since. This sync waited a day for it and goes on now"
        send_sync_warning "Sync $JOB_ID went on without its check" "A power cut may have damaged files in $UP_PLACE. The sync '$UP_JOB', which writes there and puts them right, hasn't run for a day, so this one went on and may have copied damaged files. Run '$UP_JOB', then compare the two sides once."; }
    return 1
}
bm_note_begin() {   # before the first thing a run writes: the note, on the disk itself. One that's there stays (its time counts)
    BM_WROTE=1
    [[ -e "$WNOTE" ]] && return 0
    MYNOTE=1
    if { { printf '%s %s\n' "$(date +%s)" "$(bm_boot_id)"; bm_note_places; } > "$WNOTE.tmp" && mv -f -- "$WNOTE.tmp" "$WNOTE"; } 2>/dev/null; then
        give_back "$WNOTE"
        bm_bounded 60 /dev/null env LC_ALL=C sync -- "$WNOTE" "${WNOTE%/*}" && return 0
    fi
    log_msg "Note: couldn't write down that this run began ($WNOTE) - after a power cut during it, the next run wouldn't know what to check"
}
bm_note_failed() {   # bm_note_failed [SIDE]: files that run wrote may be lost, on both sides or that one (1 or 2) - compared by the next run
    { printf '%s failed %s\n%s\n' "$(head -n 1 "$WNOTE" 2>/dev/null | grep -oaE '^[0-9]+' || date +%s)" "${1:-}" "$(bm_note_places)" > "$WNOTE"; give_back "$WNOTE"; } 2>/dev/null
}
bm_note_end() {   # all of it is on the disk: the note goes, for good (one that came back after a power cut would undo saved lists that are right)
    rm -f -- "$WNOTE"; bm_bounded 60 /dev/null env LC_ALL=C sync -- "${WNOTE%/*}"; return 0
}
bm_ssh_path() { local P="$1"; [[ "$P" == "~" ]] && P=.; P="${P#"~/"}"; printf '%s' "${P:-.}" | sed "s/'/'\\\\''/g"; }   # (in single quotes for the far shell)
bm_flush_ssh() {   # bm_flush_ssh HOST FOLDER: the same on the server (rsync over SSH). One that can't be asked: only said
    local O RC MAX="${BM_FLUSH_SECS:-1500}"
    O=$(mktemp) || { BM_FLUSH_WHY="no room for a temporary file"; return 2; }
    cat > "$O.in" <<'BMSYNC'
E=$(LC_ALL=C sync -f -- "$1" 2>&1) && { echo bm-on-disk; exit; }
case "$E" in *"nput/output error"*|*"o space left"*|*"uota exceeded"*) echo "bm-refused $E" ;; *) sync; echo bm-on-disk ;; esac
BMSYNC
    BM_IN="$O.in" bm_bounded "$MAX" "$O" ssh -o BatchMode=yes -o ConnectTimeout=15 -o ServerAliveInterval=30 -o ServerAliveCountMax=6 \
        "$1" "sh -s -- '$(bm_ssh_path "$2")'"; RC=$?
    if (( RC == 124 )); then BM_FLUSH_WHY="$1 didn't have it all on its disk after $(( MAX / 60 )) minutes"; RC=2
    elif grep -q '^bm-on-disk' "$O"; then RC=0
    elif grep -q '^bm-refused' "$O"; then BM_FLUSH_WHY="the disk on $1 refused it: $(sed -n 's/^bm-refused //p' "$O" | head -n 1 | cut -c1-200)"; RC=1
    elif (( RC == 255 )); then BM_FLUSH_WHY="$1 couldn't be reached any more"; RC=2
    else log_msg "Note: $1 can't be asked whether the files are on its disk (rsync only?) - a power cut there in the next minute may damage what was just copied"; RC=0; fi
    rm -f -- "$O" "$O.in"
    return $RC
}
bm_flush_tree() {   # bm_flush_tree FOLDER: its filesystem, and those of this computer mounted inside it
    local D T
    bm_flush "$1" || return
    D=$(realpath -e -- "$1" 2>/dev/null) || return 0
    D=$(printf '%s' "${D%/}" | sed 's/\\/\\134/g; s/ /\\040/g; s/\t/\\011/g')
    while IFS= LC_ALL=C read -r T; do bm_flush "$(printf '%b' "$T")" || return; done < <(
        BM_D="$D/" LC_ALL=C awk 'BEGIN { d = ENVIRON["BM_D"] } { t = ""; for (i = 7; i < NF; i++) if ($i == "-") { t = $(i + 1); break }
            if (index($5, d) == 1 && $5 != d && t !~ /^(nfs4?|cifs|smb3|autofs|proc|sysfs|tmpfs|devtmpfs|ramfs|squashfs|iso9660|cgroup2?|devpts|fuse[.].*)$/) print $5 }' /proc/self/mountinfo 2>/dev/null)
    return 0
}
bm_flush_sides() {   # every place this pair writes
    local S
    for S in "$DEST" "$([[ "$SYNC_MODE" == bisync ]] && printf '%s' "$SOURCE")"; do
        if [[ "$S" == /* ]]; then bm_flush_tree "$S" || return
        elif [[ "$SYNC_TOOL" == rsync && "$S" == *:* && "$S" != *::* ]]; then bm_flush_ssh "${S%%:*}" "${S#*:}" || return; fi
    done
    return 0
}
bm_wrote_some() {   # did this run write anything? (nothing at all: no disk is woken for it). Anything the log says about a file counts
    (( EXIT_CODE == 0 )) || return 0
    if [[ "$SYNC_TOOL" == rsync ]]; then LC_ALL=C grep -aqE '^([<>ch.][fdLDS][^ ]{4,} |\*deleting)' "$RUN_LOG"
    else LC_ALL=C grep -aE ' (INFO|NOTICE|ERROR|CRITICAL) *: .*: [^ ]' "$RUN_LOG" | grep -avqE ' INFO *: lock file renewed for [^:]*[.] New expiration: '; fi
}
bm_run_end() {   # after every run, whatever it ended with: on the disk, both sides still there - only then is it ok, and its note goes
    local F=0 SAY
    if (( BM_WROTE )); then
        # (first this: a drive that's gone by the time both sides are looked at didn't get it)
        if [[ "$MYNOTE" == 1 ]] && ! bm_wrote_some; then F=0; else bm_flush_sides || F=$?; fi
    fi
    if ! bm_sides_end; then        # (the note stays: what was written may be lost - on a drive that was pulled out, though the computer never went off)
        (( BM_WROTE )) && [[ "$SIDE_GONE" == /* && ( $SIDE_N == 2 || "$SYNC_MODE" == bisync ) ]] && bm_note_failed "$SIDE_N"
        return 1
    fi
    (( BM_WROTE )) || return 0
    if (( F == 0 && ! CUT_FAILED )); then
        # (two ways: rclone's lists too, and before the note goes. Emptied by a power cut, every edit since was a question for you)
        if (( BM_RAN && EXIT_CODE == 0 )) && SAY=$(bm_lists); then
            bm_bounded 60 /dev/null env LC_ALL=C sync -- "$SAY".path[12].lst "$SAY".path[12].lst-old "${SAY%/*}"
        fi
        if [[ "$MYNOTE" == 1 ]] && ! bm_wrote_some; then rm -f -- "$WNOTE"; else bm_note_end; fi
        BM_WROTE=0 MYNOTE=0
        return 0
    fi
    SAY="ERROR: files that a run which was cut off wrote in $DEST couldn't all be looked at or put right (see above). The next run tries again."
    (( F )) && SAY="ERROR: what was copied isn't safely on the disk: $BM_FLUSH_WHY. A power cut now would damage it. The next run tries again."
    # (refused: those files may be lost although the computer never went off - compared by the next run, like after a power cut)
    (( F == 1 )) && bm_note_failed
    log_msg "$SAY"
    (( EXIT_CODE == 0 )) || return 0      # (it failed already: what it said counts)
    EXIT_CODE=109 QUIET_ALERT=0
    echo "$SAY" >> "$RUN_LOG"
    return 1
}
bm_zeros() { (( $2 == 0 )) || cmp -s -n "$2" -- "$1" /dev/zero; }   # bm_zeros FILE SIZE: empty, or nothing but zeros (stops at the first other byte)
bm_which_lost() {   # bm_which_lost X Y [BYTES]: two files that differ → x or y: that one has only zeros wherever they differ; else mixed
    # (the first million differing bytes decide: a damaged file of many GB is told in a second)
    LC_ALL=C cmp -l ${3:+-n "$3"} -- "$1" "$2" 2>/dev/null | head -n 1000000 |
        awk '$2 == 0 && $3 != 0 { a = 1; next } $3 == 0 && $2 != 0 { b = 1; next } { c = 1; exit } END { print (c || a == b) ? "mixed" : a ? "x" : "y" }'
}
bm_last_stop() {   # bm_last_stop SINCE: how this computer went off since then: "crash TIME-IT-CAME-BACK", clean or unknown (some systems' list
    # of starts is missing, or leaves this out). Not the last time alone: a power cut, then a proper shutdown before the sync ran again
    local L K T N="" NT="" NEWEST="" CRASH="" DOWN=0 D
    L=$(LC_ALL=C last -x --time-format iso shutdown reboot 2>/dev/null) || L=$(LC_ALL=C last -x shutdown reboot 2>/dev/null)
    while LC_ALL=C read -r K T; do
        [[ "$K" == shutdown ]] && DOWN=1
        if [[ "$N" == reboot && "$K" == reboot ]]; then      # (two starts and no shutdown between them)
            D=""; [[ "$NT" == ????-??-??T* ]] && D=$(date -d "$NT" +%s 2>/dev/null)
            if [[ -z "$CRASH" ]] && { [[ "$NEWEST" == 1 ]] || { [[ -n "$D" ]] && (( D >= $1 )); }; }; then CRASH="crash ${D:-$CBOOT}"; fi
        fi
        [[ "$K" == reboot ]] && NEWEST=$(( ${NEWEST:-0} + 1 ))
        N="$K" NT="$T"
    done < <(grep -E '^(shutdown|reboot) ' <<<"$L" | head -n 200 |
        awk '{ t = ""; for (i = 2; i <= NF; i++) if ($i ~ /^[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T/) { t = $i; break } print $1, t }')
    if (( ! DOWN )) || [[ -z "$NEWEST" ]]; then echo unknown; else echo "${CRASH:-clean}"; fi
}
bm_zeros_lost() {   # bm_zeros_lost FILE SIZE CHANGED SIZE-OF-THE-OTHER: two ways, an empty file or one of zeros that differs from the good
    # side's in size or date: damaged (it would go over the good one), or somebody's own? Zeros with a size are nobody's. Emptied on
    # purpose happens (a log): only one from right before this computer went off, unless it's known that it was shut down as it should be
    (( CSURE || CFAR || $4 == 0 )) && return 1
    (( $3 <= CBOOT + 60 || $3 > $(date +%s) + 60 )) || return 1      # (from before the restart - or dated ahead, by a wrong clock)
    if (( $2 == 0 )); then
        [[ "$CSTOP" == crash* || ( "$CSTOP" == unknown && "$CLIGHT" == 0 ) ]] && (( $3 >= CSINCE - 3600 )) && { [[ "$CSTOP" != "crash "* ]] || (( $3 <= ${CSTOP#crash } + 60 || $3 > $(date +%s) + 60 )); }
        return
    fi
    bm_zeros "$1" "$2"
}
bm_fat() { case "$(stat -f -c %T -- "$1" 2>/dev/null)" in msdos|vfat|exfat|fat) return 0 ;; esac; return 1; }
bm_cut_files() {   # bm_cut_files SIDE SINCE: files there that changed since then, by name (NUL after each). Change time: no tool can set it back.
    # (a time of its own, not "so long ago": right also where the clock is behind now)
    local A=() M T F
    while IFS= LC_ALL=C read -r M; do [[ -n "$M" ]] && A+=(-o -path "$(bm_glob_literal "$M")"); done < <(bm_net_mounts "$1")
    A=("${1%/}/" \( -name .backupmanager-kept -o -name .rsync-partial "${A[@]}" \) -prune -o -type f ! -name .sync ! -name .backupmanager-crumb.json)
    if bm_fat "$1"; then
        # (FAT and exFAT keep no change time: after a restart it's the file's own date. They keep when a file was made, and a copy is always
        # a new file. A system that can't tell: every file)
        ( cd -- "$1" && find "${A[@]}" -printf '%P\0' 2>/dev/null | sed -z 's|^|./|' | xargs -0 -r stat --printf '%W %Z %n\0' -- 2>/dev/null ) |
            while LC_ALL=C read -r -d '' T M F; do
                [[ "$T" =~ ^[1-9][0-9]*$ ]] && (( T < $2 && M < $2 )) || printf '%s\0' "${F#./}"
            done
    else find "${A[@]}" -newerct "@$2" -printf '%P\0' 2>/dev/null; fi
}
bm_cut_stat() {   # bm_cut_stat FAT FILE: size, date, and when it was last written here (FAT: see above; not known = now)
    local S T C W
    read -r S T C W < <(stat -c '%s %Y %Z %W' -- "$2" 2>/dev/null) && [[ -n "$C" ]] || return 1
    if (( $1 )); then [[ "$W" =~ ^[1-9][0-9]*$ ]] || W=$CNOW; (( W > C )) && C=$W; fi
    echo "$S $T $C"
}
bm_cut_first() {   # bm_cut_first SIDE: of the files in $CT/w, only those that are empty or begin with a zero (their first bytes, read in one go)
    local F B
    ( cd -- "$1" && sed -z 's|^|./|' < "$CT/w" | xargs -0 -r stat --printf '%s %n\0' -- 2>/dev/null ) > "$CT/x"
    ( cd -- "$1" && sed -z '/^0 /d; s|^[0-9]* ||' < "$CT/x" | xargs -0 -r head -q -c 1 -- 2>/dev/null ) | od -An -v -w1 -tu1 > "$CT/y"
    (( $(sed -z '/^0 /d' < "$CT/x" | tr -dc '\0' | wc -c) == $(wc -l < "$CT/y") )) || return 0      # (one couldn't be read: each by itself)
    sed -z -n 's|^0 \./||p' < "$CT/x" > "$CT/w"
    while IFS= LC_ALL=C read -r -d '' F <&3 && read -r B <&4; do (( B == 0 )) && printf '%s\0' "${F#./}"; done 3< <(sed -z '/^0 /d; s|^[0-9]* ||' < "$CT/x") 4< "$CT/y" >> "$CT/w"
}
bm_cut_compare() {   # bm_cut_compare X Y: X's files (names in $CT/w) against Y's, both folders here. → $CT/fix (X's is
    # damaged, Y's is good), $CT/orig (Y's is the damaged one), $CT/unsure (nobody can tell). Uses CSINCE CBOOT CLIGHT CSURE
    local X="$1" Y="$2" F SX TX CX SY TY CY V NEAR B XF=0 YF=0 MANY=0
    bm_fat "${X:-/}" && XF=1; bm_fat "${Y:-/}" && YF=1
    (( $(tr -dc '\0' < "$CT/w" | wc -c) > 300 )) && MANY=1
    if (( CDROP )) && ! ( cd -- "${X:-/}" && python3 -I -c 'import os, sys
for n in sys.stdin.buffer.read().split(b"\0"):
    try: f = os.open(n, os.O_RDONLY | os.O_NONBLOCK)
    except OSError: continue
    try: os.posix_fadvise(f, 0, 0, os.POSIX_FADV_DONTNEED)
    except OSError: pass
    os.close(f)' < "$CT/w" ) 2>/dev/null; then      # (read from the disk, not from memory. Without Python: a program for each file)
        while IFS= LC_ALL=C read -r -d '' F; do dd if="$X/$F" of=/dev/null iflag=nocache count=0 status=none 2>/dev/null; done < "$CT/w"
    fi
    if (( CLIGHT && MANY )); then bm_cut_first "${X:-/}"
    elif (( MANY )); then
        # (very many: by checksum in one go - a program started for each of a million files takes hours - and only those that differ one by one)
        ( cd -- "${X:-/}" && xargs -0 -r md5sum -zb -- < "$CT/w" 2>/dev/null | LC_ALL=C sort -z ) > "$CT/x"
        ( cd -- "${Y:-/}" && xargs -0 -r md5sum -zb -- < "$CT/w" 2>/dev/null | LC_ALL=C sort -z ) > "$CT/y"
        if [[ -s "$CT/x" && -s "$CT/y" ]]; then LC_ALL=C comm -z -23 "$CT/x" "$CT/y" | cut -z -b35- > "$CT/w"; fi
    fi
    while IFS= LC_ALL=C read -r -d '' F; do
        [[ -f "$Y/$F" && ! -L "$Y/$F" ]] || continue
        read -r SX TX CX < <(bm_cut_stat $XF "$X/$F") && read -r SY TY CY < <(bm_cut_stat $YF "$Y/$F") || continue
        if (( CLIGHT )); then      # (no run was cut off: only what looks like zeros is worth a look - its first and last block are read)
            B=$(( SX < 4096 ? SX : 4096 ))
            bm_zeros "$X/$F" "$B" || cmp -s -n "$B" -- <(tail -c "$B" -- "$X/$F" 2>/dev/null) /dev/zero || continue
        fi
        NEAR=0; (( TX - TY <= 2 && TY - TX <= 2 )) && NEAR=1
        V=""
        if (( SX == SY )); then
            cmp -s -- "$X/$F" "$Y/$F"; case $? in 0) continue ;; 1) ;; *) CBAD=$((CBAD + 1)); continue ;; esac
            (( NEAR )) && V=$(bm_which_lost "$X/$F" "$Y/$F")
        elif (( NEAR && ! CSURE && SX < SY )); then      # (the same date, and shorter: cut short)
            { (( SX == 0 )) || cmp -s -n "$SX" -- "$X/$F" "$Y/$F" || [[ $(bm_which_lost "$X/$F" "$Y/$F" "$SX") == x ]]; } && V=x
        fi
        [[ -z "$V" ]] && bm_zeros_lost "$X/$F" "$SX" "$CX" "$SY" && ! bm_zeros "$Y/$F" "$SY" && V=x      # (another size or date)
        # (the same date, shorter, and not the beginning of the other: rclone would rename both, and none kept its name)
        [[ -z "$V" ]] && (( NEAR && ! CSURE && ! CLIGHT && SX < SY )) && V=mixed
        case "$V" in
            x) printf '%s\0' "$F" >> "$CT/fix" ;;
            y) (( CSURE )) && printf '%s\0' "$F" >> "$CT/orig" ;;
            mixed)   # (good: the side nobody touched since well before that run. One way that's the source's anyway, when the copy is kept aside)
                if (( CY < CSINCE - 120 )) || { (( CSURE )) && [[ -n "$CKEEP" ]]; }; then printf '%s\0' "$F" >> "$CT/fix"
                elif (( CSURE || CX >= CSINCE - 120 )); then printf '%s\0' "$F" >> "$CT/unsure"; fi ;;      # (else: seen from the other side)
        esac
    done < "$CT/w"
}
bm_cut_carried() {   # bm_cut_carried SIDE NAMES-FILE: only those this sync carries (rclone's own list, its filters and skip list); lines
    local O LO=() RC
    for O in "${OPTS[@]}"; do case "$O" in --rc|--rc-*|--stats=*|--stats-one-line|--log-level=*) ;; *) LO+=("$O") ;; esac; done
    rclone lsf -R --files-only "$1" "${LO[@]}" > "$CT/all" 2>/dev/null; RC=$?
    (( RC == 0 )) || [[ -s "$CT/all" ]] || return 1        # (a folder it may not read: what it did list counts)
    # (a name with a line break can't be given to rclone: left as it is)
    LC_ALL=C comm -12 <(sed -z '/\n/d' < "$2" | tr '\0' '\n' | LC_ALL=C sort -u) <(LC_ALL=C sort -u "$CT/all")
}
bm_cut_listed() { rclone lsf -R --files-only --format pst --separator $'\t' --files-from-raw "$CT/n" "$1" 2>/dev/null | LC_ALL=C sort -t $'\t' -k1,1; }
bm_cut_far() {   # bm_cut_far X Y: X a folder here, Y a place rclone reaches → $CT/fix
    local X="$1" Y="$2" F SX TX SY TY D CX
    bm_cut_carried "$X" "$CT/w" > "$CT/n" || return 1
    [[ -s "$CT/n" ]] || return 0
    ( set -o pipefail; bm_cut_listed "$X" ) > "$CT/x" && ( set -o pipefail; bm_cut_listed "$Y" ) > "$CT/y" || return 1
    LC_ALL=C join -t $'\t' "$CT/x" "$CT/y" > "$CT/j"        # (name, size and date here, size and date there)
    : > "$CT/same"; : > "$CT/d"
    while IFS=$'\t' LC_ALL=C read -r F SX TX SY TY; do
        [[ "$SX" =~ ^[0-9]+$ && "$SY" =~ ^[0-9]+$ ]] || continue
        if (( SX == SY )) && { (( CSURE )) || [[ "${TX:0:19}" == "${TY:0:19}" ]]; }; then
            (( CLIGHT )) && ! bm_zeros "${X%/}/$F" "$SX" && continue
            printf '%s\n' "$F" >> "$CT/same"
        elif (( ! CSURE && SX < SY && (SX == 0 || ! CLIGHT) )) && [[ "${TX:0:19}" == "${TY:0:19}" ]]; then printf '%s\0' "$F" >> "$CT/fix"
        elif CX=$(stat -c %Z -- "${X%/}/$F" 2>/dev/null) && bm_zeros_lost "${X%/}/$F" "$SX" "$CX" "$SY"; then printf '%s\0' "$F" >> "$CT/fix"; fi
    done < "$CT/j"
    [[ -s "$CT/same" ]] || return 0
    for D in "" --download; do      # (by checksum; where both know none, by what's in them: these few files are read from there)
        : > "$CT/d"; rclone check "$X" "$Y" --one-way --files-from-raw "$CT/same" $D --differ "$CT/d" > "$CT/o" 2>&1
        grep -qiE "no common hash|could not be checked|hashes could not" "$CT/o" || break
    done
    tr '\n' '\0' < "$CT/d" >> "$CT/fix"
    return 0
}
bm_cut_rsync() {   # bm_cut_rsync FROM TO NAMES FLAGS…: rsync of these files alone, with the job's own excludes; what it says → $CT/o
    local A="$1" B="$2" N="$3"; shift 3
    sed -z 's|^|./|' < "$N" > "$CT/names"      # (a name that starts with # is no comment)
    @@VR@@rsync -a --timeout=600@@BWLIMIT_RSYNC@@ --partial-dir=.rsync-partial@@RSYNC_EXTRA@@ "${RSX[@]}" --from0 --files-from="$CT/names" --ignore-missing-args -8 \
        --modify-window=2 -e "ssh -o BatchMode=yes -o ConnectTimeout=15 -o ServerAliveInterval=30 -o ServerAliveCountMax=6" "$@" "${A%/}/" "${B%/}/" > "$CT/o" 2> "$CT/e"
}
bm_cut_by_rsync() {   # bm_cut_by_rsync X Y: one of them on a server → $CT/fix, $CT/orig (files of the same size and date that differ)
    local F RC S
    bm_cut_rsync "$2" "$1" "$CT/w" -n -c --out-format='%i %n'; RC=$?
    (( RC == 0 || RC == 23 || RC == 24 )) || return 1
    while IFS= LC_ALL=C read -r F; do
        F="${F#./}"
        if [[ "$2" == /* ]] && S=$(stat -c %s -- "${2%/}/$F" 2>/dev/null) && bm_zeros "${2%/}/$F" "$S"; then printf '%s\0' "$F" >> "$CT/orig"
        else printf '%s\0' "$F" >> "$CT/fix"; fi
    done < <(LC_ALL=C sed -nE 's/^[<>]fc\.\.[^ ]* //p' "$CT/o")
    return 0
}
bm_cut_there() {   # bm_cut_there HOST FOLDER MINUTES SECONDS: changed files on the server → $CT/w. 1: it never went off since; 2: couldn't look
    ssh -o BatchMode=yes -o ConnectTimeout=15 -o ServerAliveInterval=30 -o ServerAliveCountMax=6 "$1" "sh -s -- '$(bm_ssh_path "$2")' $3 $4" > "$CT/w" 2>/dev/null <<'BMCUT'
cd -- "$1" 2>/dev/null || exit 1
u=$(cut -d. -f1 /proc/uptime 2>/dev/null)
[ -n "$u" ] && [ "$u" -gt "$3" ] && { printf 'bm-up\0'; exit; }
set -- -cmin -"$2"; case "$(stat -f -c %T . 2>/dev/null)" in msdos|vfat|exfat|fat) set -- ;; esac      # (those keep no change time: every file)
find . \( -name .backupmanager-kept -o -name .rsync-partial \) -prune -o -type f ! -name .sync ! -name .backupmanager-crumb.json "$@" -print0 2>/dev/null
printf 'bm-end\0'
BMCUT
    case "$(tail -c 12 "$CT/w" | tr '\0' '\n' | tail -n 1)" in bm-up) return 1 ;; bm-end) ;; *) return 2 ;; esac
    sed -i -z '/^bm-end$/d; s|^\./||' "$CT/w"
}
bm_list_opts() {   # → LIST_OPTS: the job's rclone settings (password prompt off, time-outs, speed limit…) for a run over a list of files:
    # without its excludes (a list of files and excludes don't go together), its remote control, its own retries and how it logs (each
    # run over a list says that itself: rclone refuses -v beside --log-level)
    local O SKIPNEXT=0
    LIST_OPTS=()
    for O in "${OPTS[@]}"; do
        (( SKIPNEXT )) && { SKIPNEXT=0; continue; }
        case "$O" in --exclude|--filter|--include) SKIPNEXT=1 ;;
            --rc|--rc-*|--exclude=*|--filter=*|--include=*|--retries=*|--log-level=*|--log-file=*|--stats=*|--stats-one-line|-v|-vv) ;;
            *) LIST_OPTS+=("$O") ;; esac
    done
}
bm_move_back() {   # bm_move_back KEPT SIDE NAMES: the old versions in KEPT back to SIDE, where none is (LIST_OPTS: bm_list_opts). What rclone said
    local N A=("$1" "$2" "${LIST_OPTS[@]}" --ignore-existing --files-from-raw "$3" --retries=1 -v)
    N=$(JOURNAL_STREAM="" @@VR@@rclone move "${A[@]}" 2>&1)
    # (Ubuntu 24.04's rclone, 1.60, moves nothing out of a folder inside the one it goes to; it does copy. The kept one stays as well)
    grep -q 'overlapping remotes' <<<"$N" && N=$(JOURNAL_STREAM="" @@VR@@rclone copy "${A[@]}" 2>&1)
    printf '%s\n' "$N"
}
bm_cut_put() {   # bm_cut_put GOOD DAMAGED: the files in $CT/fix, from the good side. What's replaced is kept aside. → $CT/done: their names
    local A="$1" B="$2" RC K=() CO=() LIST_OPTS
    if [[ "$SYNC_TOOL" == rsync ]]; then
        [[ -n "$CKEEP" ]] && K=(--backup --backup-dir="$CKEEP")
        bm_cut_rsync "$A" "$B" "$CT/fix" -I --out-format='%n' "${K[@]}"; RC=$?
        LC_ALL=C grep -v '/$' "$CT/o" > "$CT/done"
        (( RC == 0 || RC == 24 )) && return 0
        log_msg "rsync: $(tail -n 2 "$CT/e" | paste -sd ' ' | cut -c1-300)"; return 1
    fi
    bm_cut_carried "$B" "$CT/fix" > "$CT/done" || return 1
    [[ -s "$CT/done" ]] || return 0
    bm_list_opts; CO=("${LIST_OPTS[@]}")
    [[ -n "$CKEEP" ]] && K=(--backup-dir "$CKEEP")
    @@VR@@rclone copy "$A" "$B" "${CO[@]}" --retries=3 --files-from-raw "$CT/done" --ignore-times "${K[@]}" --log-file="$CT/e" && return 0
    log_msg "rclone: $(grep -aE 'ERROR|CRITICAL' "$CT/e" | tail -n 2 | paste -sd ' ' | cut -c1-300)"
    # (rclone moves the damaged one aside BEFORE the good one has arrived: cut short, a file was in neither place, and missing counts as
    # deleted. The damaged one goes back - this repair is still owed and is tried again - and a good one that did arrive stays)
    [[ -n "$CKEEP" ]] && bm_move_back "$CKEEP" "$B" "$CT/done" >/dev/null
    return 1
}
bm_cut_ours() {   # bm_cut_ours X Y FILE: of the names in FILE, those this sync carries at all; a line for each
    if [[ "$SYNC_TOOL" == rsync ]]; then bm_cut_rsync "$2" "$1" "$3" -n -I --out-format='%n' && { LC_ALL=C grep -v '/$' "$CT/o" > "$CT/n2"; true; }
    else bm_cut_carried "$1" "$3" > "$CT/n2"; fi || tr '\0' '\n' < "$3" > "$CT/n2"       # (couldn't tell: all of them)
    mv -f -- "$CT/n2" "$3"
}
bm_cut_odd() {   # names in $CT/fix that can't be given to rclone (a line break, or bytes that aren't UTF-8)
    local F
    while IFS= LC_ALL=C read -r -d '' F; do
        [[ "$F" != *$'\n'* ]] && iconv -f UTF-8 -t UTF-8 <<<"$F" >/dev/null 2>&1 || printf '%q\n' "$F"
    done < "$CT/fix"
}
bm_lists() {   # where rclone keeps its saved lists of this pair (without .path1.lst); nothing when that isn't certain
    local D="${XDG_CACHE_HOME:-$HOME/.cache}/rclone/bisync" N='*' M='*' L F=() A B
    [[ "$SOURCE" == /* ]] && N=$(bm_list_name "$SOURCE"); [[ "$DEST" == /* ]] && M=$(bm_list_name "$DEST")
    for A in "" local__; do for B in "" local__; do      # (a folder here is named either way: by the options it was opened with)
        [[ ( "$N" == '*' && -n "$A" ) || ( "$M" == '*' && -n "$B" ) ]] && continue
        while IFS= LC_ALL=C read -r -d '' L; do F+=("$L"); done < <(find "$D" -maxdepth 1 -type f -name "$A$N..$B$M.path1.lst" -print0 2>/dev/null)
    done; done
    (( ${#F[@]} == 1 )) && printf '%s' "${F[0]%.path1.lst}"
}
bm_list_name() { local P="${1#/}"; printf '%s' "${P%/}" | sed -E 's#[[:space:]\\/:?*]#_#g; s/[][]/\\&/g'; }      # (as rclone names them, as a pattern)
bm_lists_back() {   # two ways: rclone saves its lists before what it copied is on the disk. After a cut they can name files a side never got, or a
    # newer one than it has: taken for YOUR deletion, or your edit, and the good side's was deleted or replaced. Its lists from before that run
    # (it keeps them, as .lst-old) tell it right; without them both sides are compared afresh (nothing is deleted)
    local L I OK=1
    [[ "$SYNC_MODE" == bisync && -f "$BISYNC_MARKER" ]] || return 0
    if L=$(bm_lists); then
        (( $(stat -c %Y -- "$L.path1.lst" 2>/dev/null || echo 0) >= CSINCE || $(stat -c %Y -- "$L.path2.lst" 2>/dev/null || echo 0) >= CSINCE )) || return 0      # (cut off before it saved them)
        for I in 1 2; do [[ "$(head -c 17 -- "$L.path$I.lst-old" 2>/dev/null | tr -d '\0')" == "# bisync listing " ]] || OK=0; done
        if (( OK )) && cp -- "$L.path1.lst-old" "$L.path1.lst.bm" && cp -- "$L.path2.lst-old" "$L.path2.lst.bm" &&
                mv -f -- "$L.path1.lst.bm" "$L.path1.lst" && mv -f -- "$L.path2.lst.bm" "$L.path2.lst"; then
            log_msg "The two-way sync goes by its lists from before the run that was cut off"; return 0
        fi
    fi
    rm -f -- "$BISYNC_MARKER"
    log_msg "The two-way sync's lists from before the run that was cut off aren't there: both sides are compared afresh (nothing is deleted)"
}
bm_stumps() {   # two ways with a cloud or server only rclone reaches: an upload the last run couldn't finish (the line went dead, rclone was ended)
    # can leave its first part there under the file's own name, dated now. "The newer one wins" then put that stump over the whole file here
    # (which was kept as .conflict1). Such a file - smaller, not older, changed here since the last good run, and exactly the beginning of
    # the one here - is sent again before anything is compared. 0: go on; 1: couldn't (tried again by the next run)
    local L R N S CT LIST_OPTS
    [[ "$SYNC_MODE" == bisync && -e "$UNSENT" ]] || return 0
    if [[ "$SOURCE" == /* && "$DEST" != /* ]]; then L="${SOURCE%/}" R="$DEST"; elif [[ "$DEST" == /* && "$SOURCE" != /* ]]; then L="${DEST%/}" R="$SOURCE"; else return 0; fi
    bm_both_there once || return 0      # (the run says so itself; the note stays)
    CT=$(mktemp -d) || { log_msg "ERROR: no room for temporary files"; return 1; }
    if ! bm_into "$CT/here" out rclone lsf -R --files-only --format stp --separator $'\t' "$L" "${OPTS[@]}" || \
       ! bm_into "$CT/there" out rclone lsf -R --files-only --format stp --separator $'\t' "$R" "${OPTS[@]}" || \
       ! { if [[ -f "$BISYNC_MARKER" ]]; then find "$L/" -type f -newerct "@$(( $(stat -c %Y -- "$BISYNC_MARKER") - 3600 ))" -printf '%P\n'; else cut -f3- "$CT/here"; fi > "$CT/new" 2>/dev/null; [[ -e "$CT/new" ]]; } || \
       ! LC_ALL=C awk -F'\t' '{ n = substr($0, length($1) + length($2) + 3) } FILENAME == ARGV[1] { new[$0] = 1; next }
            FILENAME == ARGV[2] { if (n in new) { size[n] = $1; at[n] = $2 } next }
            (n in size) && $1 + 0 < size[n] + 0 && $2 >= at[n] { print $1 "\t" n }' "$CT/new" "$CT/here" "$CT/there" > "$CT/maybe"; then
        log_msg "Couldn't look for half-sent files on $R after a run that didn't finish"; rm -rf -- "$CT"; return 1
    fi
    : > "$CT/fix"
    while IFS=$'\t' LC_ALL=C read -r S N; do
        if [[ "$S" != 0 ]]; then
            rclone cat "${R%/}$([[ "$R" == *: ]] || echo /)$N" 2>/dev/null </dev/null | cmp -s -n "$S" -- - "$L/$N"
            [[ "${PIPESTATUS[*]}" == "0 0" ]] || continue      # (something else than its beginning, or it can't be read: both versions stay, as ever)
        fi
        printf '%s\n' "$N" >> "$CT/fix"
    done < "$CT/maybe"
    if [[ -s "$CT/fix" ]]; then
        bm_list_opts; N=$(grep -c '' "$CT/fix")
        if ! rclone copy "$L" "$R" "${LIST_OPTS[@]}" --retries=3 --files-from-raw "$CT/fix" --ignore-times --log-file="$CT/e"; then
            log_msg "ERROR: $N half-sent file(s) on $R couldn't be sent again: $(grep -aE 'ERROR|CRITICAL' "$CT/e" | tail -n 2 | paste -sd ' ' | cut -c1-300)"
            rm -rf -- "$CT"; return 1
        fi
        log_msg "$N file(s) had only half arrived on $R when an earlier run stopped, and were sent again: $(head -n 10 "$CT/fix" | paste -sd ',' | cut -c1-400)"
    fi
    rm -rf -- "$CT"; return 0
}
bm_cut_names() { head -n 10 < "$1"; }
bm_after_cut() {   # before a run does anything: what a run that was cut off may have damaged is put right.
    # 0: go on; 1: couldn't, and nothing may be synced; 7: you decide (CUT_N files, named in the log)
    local CSINCE="" CB="" CNOW CBOOT CLIGHT=0 CSURE=1 CDROP=0 CBAD=0 CFAR=0 CSTOP="" CSIDE="" FROM CKEEP="" CT X Y RC=0 I N MINS NAMES SAID="" SAIDN=0 BS=0 TAG
    local BRINGS="${STATUS_FILE%.last}.bringing.${PAIR_HASH:0:12}"
    local -a XS=("$DEST") YS=("$SOURCE")
    CNOW=$(date +%s); CBOOT="${BM_BOOT_TIME:-$(awk '/^btime / { print $2 }' /proc/stat 2>/dev/null)}"; [[ "$CBOOT" =~ ^[0-9]+$ ]] || CBOOT=$CNOW
    if [[ -e "$WNOTE" ]]; then
        read -r CSINCE CB CSIDE < <(tr -d '\0' < "$WNOTE" 2>/dev/null)
        [[ "$CSINCE" =~ ^[0-9]{1,12}$ ]] || { CSINCE=$(stat -c %Y -- "$WNOTE" 2>/dev/null || echo 0); CB=""; }      # (the cut damaged the note itself: its date)
        [[ "$CB" == failed ]] && CDROP=1 CBOOT=$CNOW
        # (it waits for your answer already: compared again once an hour, not at every change)
        [[ "$WAS_HELD" == cutoff* && -n "$(find "$HOLD.checked" -mmin -60 2>/dev/null)" ]] && (( ! ALLOWED )) && { read -r _ CUT_N _ <<<"$WAS_HELD"; return 7; }
        bm_both_there once || { CUT_FAILED=1; return 0; }      # (a side that isn't there: the run says so; the note stays)
        if [[ -n "$CB" && "$CB" == "$(bm_boot_id)" ]]; then
            # (that run was ended, the computer wasn't: nothing is lost, it only has to get to the disk)
            bm_flush_sides || { log_msg "ERROR: what an earlier run copied isn't on the disk yet: $BM_FLUSH_WHY"; return 1; }
            [[ "$SYNC_TOOL" == rsync && "$DEST" != /* ]] || { bm_note_end; return 0; }
        fi
    elif [[ "$SYNC_MODE" == bisync && -f "$BISYNC_MARKER" && ! -e "$BRINGS" ]] && CSINCE=$(stat -c %Y -- "$BISYNC_MARKER" 2>/dev/null) && (( CSINCE < CBOOT )); then
        [[ "$(bm_last_stop "$CSINCE")" == clean ]] && return 0
        CLIGHT=1      # (restarted since the last good run: a file of yours a power cut emptied must not go over the good one on the other side)
    else return 0; fi
    # (written down by a clock that was ahead: from the last good run on; never one: every file)
    # (or it's behind now - a small computer without a battery, before it reached the network: the last good run is "in the future" too, and still right)
    (( CSINCE > CNOW + 60 )) && { I=$(head -n 1 "${STATUS_FILE%.last}.ok" 2>/dev/null); if [[ ! "$I" =~ ^[0-9]{1,12}$ ]]; then CSINCE=0; elif (( I < CSINCE )); then CSINCE=$I; fi; }
    FROM=$(( CSINCE - (CLIGHT ? 3660 : 86460) )); (( FROM > 0 )) || FROM=0       # (a day more: a clock that was wrong. Each restart: an hour is room enough)
    MINS=$(( (CNOW > CSINCE ? CNOW - CSINCE : 0) / 60 + 1441 ))       # (the same, for another computer with its own clock)
    if [[ "$SYNC_MODE" == bisync ]]; then
        CSURE=0 XS=("$DEST" "$SOURCE") YS=("$SOURCE" "$DEST")
        # (files were being brought back to one side: the other one is the good one)
        [[ -e "$BRINGS" ]] && { read -r BS < "$BRINGS"; CSURE=1; }
        if [[ "$BS" == 1 ]]; then XS=("$SOURCE") YS=("$DEST"); elif [[ "$BS" == 2 ]]; then XS=("$DEST") YS=("$SOURCE"); fi
    fi
    CSTOP=$(bm_last_stop "$CSINCE"); (( CDROP )) && CSTOP=crash
    CT=$(mktemp -d) || { log_msg "ERROR: no room for temporary files"; return 1; }
    (( CLIGHT )) || log_msg "A run that began $(date -d "@$CSINCE" '+%Y-%m-%d %H:%M') was cut off, or its disk refused it: files written since are compared by what's in them, once"
    TAG=$(date +%Y-%m-%d_%H%M%S)
    for I in "${!XS[@]}"; do
        X="${XS[$I]}" Y="${YS[$I]}"
        [[ "$CSIDE" == [12] && "$X" != "$([[ "$CSIDE" == 1 ]] && echo "$SOURCE" || echo "$DEST")" ]] && continue      # (only that side's drive went away)
        : > "$CT/fix"; : > "$CT/orig"; : > "$CT/unsure"; : > "$CT/w"; : > "$CT/done"
        if [[ "$X" == /* ]]; then bm_cut_files "$X" "$FROM" > "$CT/w"
        elif [[ "$SYNC_TOOL" == rsync && "$X" != *::* ]]; then
            bm_cut_there "${X%%:*}" "${X#*:}" "$MINS" $(( CNOW > CSINCE ? CNOW - CSINCE + 60 : 60 )); case $? in
                1) continue ;;
                2) log_msg "Note: couldn't look on ${X%%:*} for files the cut-off run left there - if that computer went off too, check the newest files in ${X#*:}"; continue ;; esac
        else continue; fi      # (a cloud, or a server only rclone reaches: how its files lie on its disks can't be asked)
        [[ -s "$CT/w" ]] || continue
        CFAR=0      # (a share: this computer's power cut empties no file there; somebody did)
        case "$([[ "$X" == /* ]] && findmnt -n -o FSTYPE --target "$X" 2>/dev/null | tail -n 1)" in nfs*|cifs|smb3|9p|fuse.sshfs|fuse.rclone|fuse.davfs*|fuse.gvfsd-fuse|ceph|fuse.ceph*|glusterfs|fuse.glusterfs) CFAR=1 ;; esac
        if [[ "$SYNC_MODE" == bisync ]]; then CKEEP="${X%/}/.backupmanager-kept/replaced-$TAG"
        elif [[ "$SYNC_TOOL" == rsync ]]; then CKEEP=$(bm_mirror_kept "$DEST" "$TAG" rsync)
        else CKEEP=$(bm_mirror_kept "$DEST" "$TAG"); fi
        if [[ "$X" == /* && "$Y" == /* ]]; then bm_cut_compare "${X%/}" "${Y%/}"
        elif [[ "$SYNC_TOOL" == rsync ]]; then bm_cut_by_rsync "$X" "$Y" || RC=1
        else bm_cut_far "$X" "$Y" || RC=1; fi
        (( RC )) && { log_msg "ERROR: couldn't compare $X with $Y after the cut-off run"; break; }
        (( CBAD )) && log_msg "Note: $CBAD file(s) in $X or $Y couldn't be read, so they weren't compared"
        for N in orig unsure; do [[ ! -s "$CT/$N" ]] || bm_cut_ours "$X" "$Y" "$CT/$N"; done      # (what this sync leaves out is no question of its)
        if [[ -s "$CT/orig" ]]; then
            NAMES=$(bm_cut_names "$CT/orig"); N=$(grep -c '' "$CT/orig")
            log_msg "WARNING: $N file(s) in $Y hold zeros where the copy in $X has data - the originals were damaged (a power cut?). The copies are left alone: $(paste -sd ',' <<<"$NAMES" | cut -c1-400)"
            send_sync_warning "Sync $JOB_ID: $N original(s) damaged by a power cut" "These files in $Y hold zeros; the copy in $X has the data and was left alone. Copy them back from there." "$NAMES"
        fi
        if [[ -s "$CT/unsure" ]]; then
            CUT_N=$(grep -c '' "$CT/unsure"); NAMES=$(bm_cut_names "$CT/unsure")
            log_msg "WARNING: $CUT_N file(s) differ between $X and $Y although their date is the same, and nobody can tell from here which one is right: $(paste -sd ',' <<<"$NAMES" | cut -c1-400)"
            if [[ "$SYNC_MODE" != bisync ]]; then send_sync_warning "Sync $JOB_ID: $CUT_N file(s) to look at after a power cut" "They differ between $X and $Y although their date is the same. Nothing was changed: open them on both sides." "$NAMES"
            elif (( ! ALLOWED )); then : > "$HOLD.checked"; give_back "$HOLD.checked"; RC=7; break; fi
        fi
        [[ -s "$CT/fix" ]] || continue
        bm_cut_put "$Y" "$X" || { log_msg "ERROR: files the cut-off run damaged in $X couldn't be put right from $Y"; RC=1; break; }
        if [[ "$SYNC_TOOL" != rsync ]] && NAMES=$(bm_cut_odd) && [[ -n "$NAMES" ]]; then
            log_msg "WARNING: damaged by a power cut, and not put right, because rclone can't be given names like these: $(head -n 10 <<<"$NAMES" | paste -sd ',' | cut -c1-400)"
            send_sync_warning "Sync $JOB_ID: $(grep -c '' <<<"$NAMES") damaged file(s) to copy by hand" "A power cut damaged these in $X, and their names (a line break, or letters that aren't UTF-8) can't be given to rclone. Copy them from $Y yourself." "$(head -n 10 <<<"$NAMES")"
        fi
        N=$(grep -c '' "$CT/done"); (( N > 0 )) || continue
        NAMES=$(head -n 10 "$CT/done"); SAID+="${SAID:+$'\n'}$NAMES"; SAIDN=$((SAIDN + N))
        log_msg "WARNING: $N file(s) in $X were damaged by a power cut or a disk error (they had the right size and date, or were empty, but not the right content) and were copied again from $Y: $(paste -sd ',' <<<"$NAMES" | cut -c1-400)"
        bm_flush_sides || { log_msg "ERROR: $BM_FLUSH_WHY"; RC=1; break; }
    done
    rm -f -- "$CT/w" "$CT/fix" "$CT/orig" "$CT/unsure" "$CT/done" "$CT/all" "$CT/n" "$CT/x" "$CT/y" "$CT/j" "$CT/same" "$CT/d" "$CT/o" "$CT/e" "$CT/names" "$CT/n2"
    rmdir -- "$CT" 2>/dev/null
    (( SAIDN )) && send_sync_warning "Sync $JOB_ID: $SAIDN file(s) damaged by a power cut, put right" "A run was cut off and left files that looked fine but weren't. They were copied again from the good side." "$(head -n 10 <<<"$SAID")"
    (( CLIGHT || RC )) || bm_lists_back
    # (a one-way run goes on at once and writes again; two ways too - but its note must be its own: what it saves from here on is right)
    if (( RC == 0 )); then bm_note_end; return 0; fi
    # (one way: the source is the good side whatever comes; the run goes on, but it isn't ok, and the note stays)
    (( RC == 1 )) && [[ "$SYNC_MODE" != bisync ]] && { CUT_FAILED=1; return 0; }
    return $RC
}
"""

# Borg's own cache (not the repository): a cut leaves one of its files empty, and every command then ends with an error of Python.
BORG_CACHE_BASH = r"""bm_borg_cache_aside() {   # bm_borg_cache_aside OUTPUT: Borg crashed over its own cache → set that aside (0: try again)
    # Only for a crash while it read the cache - never for what Borg says about a repository (moved, replaced, another key):
    # those are its own words, without a crash. Its "security" folder, which tells a replaced repository, is never touched.
    local OUT="$1" D ID="" C
    grep -q '^Traceback' <<<"$OUT" && grep -q 'borg/cache\.py' <<<"$OUT" || return 1
    D=$(grep -oE "/[^\"']*/[0-9a-f]{64}/(config|chunks|files|README|txn\.active|chunks\.archive\.d)" <<<"$OUT" | grep -v '/security/' | tail -n 1 | sed -E 's|(/[0-9a-f]{64})/.*|\1|')
    if [[ -z "$D" ]]; then      # (it doesn't always name it: the folder of this repository's id)
        if [[ "$BORG_REPO" == /* ]]; then ID=$(sed -n 's/^id = //p' "$BORG_REPO/config" 2>/dev/null | head -n 1)
        else ID=$(borg list --lock-wait 600 --json --last 1 "$BORG_REPO" 2>/dev/null | tr -d ' \n' | sed -nE 's/.*"repository":\{"id":"([0-9a-f]{64})".*/\1/p'); fi
        C="${BORG_CACHE_DIR:-}"
        if [[ -z "$C" ]]; then if [[ -n "${BORG_BASE_DIR:-}" ]]; then C="$BORG_BASE_DIR/.cache/borg"; else C="${XDG_CACHE_HOME:-$HOME/.cache}/borg"; fi; fi
        [[ "$ID" =~ ^[0-9a-f]{64}$ ]] && D="$C/$ID"
    fi
    # (surely one of Borg's caches: named by an id, in the folder Borg marks as a cache; and no other Borg at work in it)
    [[ -n "$D" && -d "$D" && ! -L "$D" && "${D##*/}" =~ ^[0-9a-f]{64}$ && ! -e "$D/data" && -e "${D%/*}/CACHEDIR.TAG" ]] || return 1
    for C in "$D"/lock.exclusive/*; do      # (the lock names who holds it: …<process>-<thread>. The crash leaves its own)
        C="${C##*.}"; C="${C%%-*}"; [[ "$C" =~ ^[0-9]+$ && "$(cat "/proc/$C/comm" 2>/dev/null)" == borg ]] && return 1
    done
    mv -T -- "$D" "$D.damaged-$(date +%Y%m%d-%H%M%S)" || return 1
    log_line "Borg's cache for $BORG_REPO was damaged (a power cut?): set aside as $D.damaged-…, safe to delete. The repository itself isn't touched; Borg makes the cache anew, which takes longer this once."
}
"""
