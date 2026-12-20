# ── Backing up from a snapshot (ZFS): every file from the same moment ───────────────────────────────────────────
# A backup reads files one by one while they change; a big one takes minutes or hours, so a folder reorganised or a
# database written meanwhile ends up half before, half after. With this, a root job first takes ONE atomic ZFS
# snapshot of the dataset holding each folder AND every dataset nested inside it (a snapshot of the outer one shows
# the inner ones as empty folders), then runs only the backup command in a private mount namespace where each
# snapshot is mounted read-only at its dataset's usual path — so restic sees /home/alex/data as always (same paths:
# same retention series, same parent snapshot, same restores). The snapshots are destroyed afterwards; a run killed
# half-way leaves its snapshot, which the job's next run removes first. Anything that can't be covered (another kind
# of disk mounted inside, a folder not on ZFS, a destination inside the folder) is refused with the reason — never a
# backup of empty folders. Pre-backup steps (database dumps) run BEFORE the snapshot, on the live files, so the dump
# is in it. Only for jobs root runs: making and mounting snapshots needs root.

SNAPVIEW_BASH = r"""
# bm_view_start TAG FOLDER… — snapshot every ZFS dataset the folders need, at one moment. Sets BM_VIEW_LIST (a file:
# "dataset<TAB>where to show it<TAB>the folder inside the snapshot" per line, parents first: a folder is shown as ITS
# part of its dataset's snapshot — never the whole dataset, which may hold the repository or a cache) and BM_VIEW_TAG; returns 1 with the reason in BM_VIEW_WHY when it
# can't. Call it directly — NOT in $( ): what it sets must reach the backup and the clean-up.
_bm_view_start() {
    local TAG="$1"; shift
    BM_VIEW_WHY=""; BM_VIEW_TAG=""; BM_VIEW_LIVE=""
    local S FS DS MP L C N M T SNAPS=() OLD
    command -v zfs >/dev/null 2>&1 || { BM_VIEW_WHY="zfs isn't installed"; return 1; }
    BM_VIEW_LIST=$(mktemp) || { BM_VIEW_WHY="no temporary file"; return 1; }
    chmod 600 "$BM_VIEW_LIST"
    for S in "$@"; do
        S=$(realpath -m -- "$S"); S="${S%/}"
        # (one file, mounted from inside another of the folders: it's in that one's snapshot)
        if [[ -f "$S" ]]; then for N in "$@"; do N=$(realpath -m -- "$N"); [[ "$S" == "${N%/}"/* ]] && continue 2; done; fi
        [[ -d "$S" ]] || { BM_VIEW_WHY="$S isn't there"; return 1; }
        FS=$(findmnt -n -o FSTYPE --target "$S" 2>/dev/null | tail -n 1); DS=$(findmnt -n -o SOURCE --target "$S" 2>/dev/null | tail -n 1)
        MP=$(findmnt -n -o TARGET --target "$S" 2>/dev/null | tail -n 1)
        # (a folder not on ZFS is read live, as without 📸 — said in the log; only when NONE is on ZFS is there nothing
        # to freeze)
        if [[ "$FS" != zfs ]]; then BM_VIEW_LIVE+="${BM_VIEW_LIVE:+, }$S"; continue; fi
        [[ "$S" != / ]] || { BM_VIEW_WHY="the whole computer (/) can't be shown from a snapshot"; return 1; }
        L="${S#"${MP%/}"}"; L="${L#/}"
        printf '%s\t%s\t%s\n' "$DS" "$S" "$L" >> "$BM_VIEW_LIST"
        # every dataset mounted inside the folder: snapshotted too (else it'd be an empty folder in the view)
        while IFS=$'\t' LC_ALL=C read -r N M T; do
            [[ "$T" == yes && "$M" == "$S"/* ]] && printf '%s\t%s\t\n' "$N" "$M" >> "$BM_VIEW_LIST"
        done < <(zfs list -H -r -o name,mountpoint,mounted "$DS" 2>/dev/null)
        # anything ELSE mounted inside: the snapshot laid over the folder would HIDE it (an empty folder — a mirror
        # would delete its copies). Only what's known is let through: its own ZFS datasets, network / cloud mounts
        # (left out of every backup and sync anyway) and the kernel's own; anything else is refused, with the reason.
        while LC_ALL=C read -r M T; do
            M=$(printf '%b' "$M")
            [[ "$M" == "$S"/* ]] || continue
            # (a snapshot someone just looked into: ZFS mounts it by itself for some minutes, in its own hidden folder)
            [[ "$T" == zfs && "$M" == */.zfs/snapshot/* ]] && continue
            case "$T" in
                zfs) grep -qxF "$M" < <(cut -f2 "$BM_VIEW_LIST") || { BM_VIEW_WHY="the ZFS dataset at $M isn't part of $DS's pool tree - can't be frozen with it"; return 1; } ;;
                fuse.rclone|fuse.sshfs|fuse.s3fs|fuse.gcsfuse|fuse.goofys|fuse.davfs|davfs|nfs|nfs4|cifs|smb3|fuse.glusterfs|glusterfs|ceph|fuse.ceph|9p|virtiofs|smbfs|fuse.gvfsd-fuse|fuse.kio-fuse|fuse.blobfuse2|fuse.mountpoint-s3|fuse.juicefs|afs|lustre)
                    # (left out anyway — but one of the folders asked for is read as asked: not from under the snapshot)
                    for N in "$@"; do N=$(realpath -m -- "$N"); [[ "$N" == "$M" || "$N" == "$M"/* ]] && { BM_VIEW_WHY="$N is on a network share inside $S - the snapshot would hide it"; return 1; }; done ;;
                proc|sysfs|devtmpfs|devpts|cgroup|cgroup2|debugfs|tracefs|bpf|nsfs|binfmt_misc|securityfs|pstore|efivarfs|configfs|fusectl|mqueue|hugetlbfs|autofs) ;;
                *) BM_VIEW_WHY="$M ($T) is mounted inside $S and isn't a ZFS dataset of it - the snapshot would hide it"; return 1 ;;
            esac
        done < <(findmnt -rn -o TARGET,FSTYPE 2>/dev/null)
    done
    [[ -s "$BM_VIEW_LIST" ]] || { BM_VIEW_WHY="none of its folders is on ZFS"; return 1; }
    sort -u -t $'\t' -k2,2 "$BM_VIEW_LIST" | awk -F'\t' '{ print length($2) "\t" $0 }' | sort -n -k1,1 | cut -f2- > "$BM_VIEW_LIST.s" \
        && mv -f "$BM_VIEW_LIST.s" "$BM_VIEW_LIST"
    # this job's leftovers (a run killed half-way): removed first — its own snapshots only, by their name
    while IFS= LC_ALL=C read -r OLD; do
        # (a run of this job that's still going — a manual run next to the timer's — keeps its snapshot: the name
        # ends in its process number)
        kill -0 "${OLD##*-}" 2>/dev/null && continue
        pkill -f "bm-view-hold:${OLD#*@}" 2>/dev/null && sleep 0.5    # (its view, left by a killed run, holds it)
        zfs destroy "$OLD" 2>/dev/null && echo "    removed a leftover snapshot: $OLD" >&2
    done < <(zfs list -H -t snapshot -o name 2>/dev/null | grep -F "@$TAG-")
    BM_VIEW_TAG="$TAG-$(date +%Y%m%d-%H%M%S)-$BASHPID"   # (this very process: a run still going keeps its snapshot)
    BM_VIEW_STAGE=$(mktemp -d) || { BM_VIEW_WHY="no staging folder"; return 1; }
    # one command per pool: every dataset of a pool frozen at the SAME moment (zfs snapshot of several datasets is
    # atomic within a pool; two pools are taken one right after the other — said in the log)
    local P POOLS=()
    while IFS=$'\t' LC_ALL=C read -r N M L; do
        [[ " ${SNAPS[*]} " == *" $N@$BM_VIEW_TAG "* ]] || SNAPS+=("$N@$BM_VIEW_TAG")
    done < "$BM_VIEW_LIST"
    mapfile -t POOLS < <(printf '%s\n' "${SNAPS[@]}" | cut -d/ -f1 | cut -d@ -f1 | sort -u)
    BM_VIEW_NOTE=""; (( ${#POOLS[@]} > 1 )) && BM_VIEW_NOTE=" - ${#POOLS[@]} pools, each frozen at its own moment, a moment apart"
    [[ -n "$BM_VIEW_LIVE" ]] && BM_VIEW_NOTE+="; not on ZFS, read live as before: $BM_VIEW_LIVE"
    local PS
    for P in "${POOLS[@]}"; do
        mapfile -t PS < <(printf '%s\n' "${SNAPS[@]}" | awk -v p="$P" 'index($0, p "/") == 1 || index($0, p "@") == 1')
        C=$(zfs snapshot "${PS[@]}" 2>&1) || {
            BM_VIEW_WHY="zfs snapshot failed: $C"
            printf '%s\n' "${SNAPS[@]}" | while LC_ALL=C read -r X; do zfs destroy "$X" 2>/dev/null; done
            BM_VIEW_TAG=""; return 1; }
    done
    export BM_VIEW_TAG BM_VIEW_LIST BM_VIEW_STAGE BM_VIEW_NOTE
    BM_VIEW_NS=""
    return 0
}

# bm_view_run CMD… — CMD in a private mount namespace where every snapshot is shown (read-only) at its dataset's
# usual path, parents first. Not one mount fails quietly: then nothing runs (never a backup of the live or of
# half-shown folders).
bm_view_start() {
    _bm_view_start "$@" && _bm_view_hold && return 0
    [[ -n "${BM_VIEW_TAG:-}" && -f "${BM_VIEW_LIST:-}" ]] && bm_view_end >/dev/null 2>&1   # (taken, not shown: removed)
    rm -f "${BM_VIEW_LIST:-}"; BM_VIEW_LIST=""; BM_VIEW_TAG=""
    [[ -d "${BM_VIEW_STAGE:-}" ]] && rm -rf --one-file-system -- "$BM_VIEW_STAGE"; BM_VIEW_STAGE=""
    return 1
}

# ONE private view for the whole run: a process holds a private mount namespace where every snapshot is mounted once;
# every command of the run (each destination's copy, its checks) enters that same view. (Each command mounting the
# snapshots in a view of its own made two mounts of one snapshot collide when a sync's destinations ran at once.)
_bm_view_hold() {
    local i ME
    ME=$(readlink /proc/self/ns/mnt)
    unshare --mount --propagation private -- bash -c 'exec -a "bm-view-hold:$1" sleep 2147483647' _ "$BM_VIEW_TAG" 200>&- 204>&- &
    # (never the job's own lock: left behind by a run that was killed, it would keep every later run out)
    BM_VIEW_NS=$!
    for i in $(seq 1 50); do
        [[ "$(readlink "/proc/$BM_VIEW_NS/ns/mnt" 2>/dev/null)" != "$ME" ]] && break
        sleep 0.1
    done
    if [[ "$(readlink "/proc/$BM_VIEW_NS/ns/mnt" 2>/dev/null)" == "$ME" ]] || ! kill -0 "$BM_VIEW_NS" 2>/dev/null; then
        kill "$BM_VIEW_NS" 2>/dev/null; BM_VIEW_NS=""; BM_VIEW_WHY="the private view for the snapshot couldn't be made"
        return 1
    fi
    local OUT
    if ! OUT=$(nsenter -t "$BM_VIEW_NS" -m -- bash -c "$(declare -f bm_view_mounts); bm_view_mounts" 2>&1); then
        kill "$BM_VIEW_NS" 2>/dev/null; BM_VIEW_NS=""
        BM_VIEW_WHY="the snapshot couldn't be shown ($(tr '\n' ' ' <<<"$OUT" | cut -c1-200))"
        return 1
    fi
    export BM_VIEW_NS
    return 0
}

bm_view_mounts() {   # inside a private mount namespace: every snapshot at its dataset's usual path, parents first
    # (nothing is shown unless EVERY snapshot is: never a "from a snapshot" backup of the live files)
    [ -n "${BM_VIEW_TAG:-}" ] && [ -s "${BM_VIEW_LIST:-}" ] || { echo "The snapshot view wasn't set up - nothing was backed up." >&2; return 97; }
    [ -d "${BM_VIEW_STAGE:-}" ] || { echo "The snapshot view has no staging folder - nothing was backed up." >&2; return 97; }
    local N M L NM=0 D
    declare -A SEEN=()
    while IFS=$'\t' LC_ALL=C read -r N M L; do
        # (ZFS won't mount over a folder that isn't empty: the snapshot goes on an empty staging folder, then its part
        # for this folder is laid over the folder with a bind mount — both only in this private view)
        # (two folders of one dataset: its snapshot is mounted once, each folder bound from it)
        D="${SEEN[$N]:-}"
        if [ -z "$D" ]; then
            NM=$((NM + 1)); D="$BM_VIEW_STAGE/$NM"; mkdir -p "$D"
            mount -t zfs -o ro "$N@$BM_VIEW_TAG" "$D" || { echo "Couldn't show the snapshot of $N - nothing was backed up." >&2; return 97; }
            SEEN[$N]="$D"
        fi
        # (the folder's part of the snapshot, with no link on the way: a link planted in it can't point the view
        # at /root or /etc)
        if [ -n "$L" ] && [ "$(realpath -e -- "$D/$L" 2>/dev/null)" != "$D/$L" ]; then
            echo "Couldn't show the snapshot of $N at $M: $L in it leads elsewhere (a link?) - nothing was backed up." >&2
            return 97
        fi
        # (both ends held open and checked, then mounted as they are (-c): the folder of yours this is laid over (M) can't
        # be swapped for a link — to /etc, say — between the snapshot and the mount)
        # (in braces: "exec 8<… 2>/dev/null" silences this shell for good, and the reason below was lost)
        { exec 8<"$D/$L/." 9<"$M/."; } 2>/dev/null \
            && [ "$(readlink /proc/self/fd/8)" = "$(realpath -m -- "$D/$L")" ] && [ "$(readlink /proc/self/fd/9)" = "$M" ] \
            && mount -c --bind /proc/self/fd/8 /proc/self/fd/9 \
            || { exec 8<&- 9<&-; echo "Couldn't show the snapshot of $N at $M (it leads elsewhere now?) - nothing was backed up." >&2; return 97; }
        exec 8<&- 9<&-
    done < "$BM_VIEW_LIST" || { echo "The snapshot list couldn't be read - nothing was backed up." >&2; return 97; }
    [ "$NM" -gt 0 ] || { echo "No snapshot was shown - nothing was backed up." >&2; return 97; }
    return 0
}
bm_view_run() {   # CMD… inside the run's one private view (nothing runs without it: never live files under 📸)
    if [[ -z "${BM_VIEW_NS:-}" ]] || ! kill -0 "$BM_VIEW_NS" 2>/dev/null; then
        echo "The snapshot view is gone - nothing was backed up." >&2
        return 97
    fi
    nsenter -t "$BM_VIEW_NS" -m -- "$@"
}

# bm_view_end — the snapshots are destroyed (this run's only)
bm_view_end() {
    local N M
    [[ -n "${BM_VIEW_TAG:-}" && -f "${BM_VIEW_LIST:-}" ]] || return 0
    if [[ -n "${BM_VIEW_NS:-}" ]]; then        # (the view ends: its mounts go with it)
        kill "$BM_VIEW_NS" 2>/dev/null
        for _ in $(seq 1 50); do kill -0 "$BM_VIEW_NS" 2>/dev/null || break; sleep 0.1; done
        BM_VIEW_NS=""
    fi
    local T
    while IFS=$'\t' LC_ALL=C read -r N M L; do
        zfs list -H -o name "$N@$BM_VIEW_TAG" >/dev/null 2>&1 || continue      # (two folders of one dataset: once)
        for T in 1 2 3 4 5 6; do                 # (the view's mounts are released a moment after it ends)
            zfs destroy "$N@$BM_VIEW_TAG" 2>/dev/null && break
            sleep 0.5
        done
        zfs list -H -o name "$N@$BM_VIEW_TAG" >/dev/null 2>&1 && echo "    ⚠️ couldn't remove the snapshot $N@$BM_VIEW_TAG (the next run removes it)" >&2
    done < "$BM_VIEW_LIST"
    rm -f "$BM_VIEW_LIST"; BM_VIEW_TAG=""
    # (the staging folders were mounted only inside the view, which is gone: here they're empty folders)
    [[ -d "${BM_VIEW_STAGE:-}" ]] && find "$BM_VIEW_STAGE" -mindepth 1 -maxdepth 1 -type d -empty -delete 2>/dev/null
    rmdir "${BM_VIEW_STAGE:-/nonexistent}" 2>/dev/null; BM_VIEW_STAGE=""
}
"""


SNAPVIEW_ALLOWED_INSIDE = {   # (the same list the script lets through inside a ZFS folder; anything else is refused)
    "zfs", "fuse.rclone", "fuse.sshfs", "fuse.s3fs", "fuse.gcsfuse", "fuse.goofys", "fuse.davfs", "davfs", "nfs", "nfs4",
    "cifs", "smb3", "fuse.glusterfs", "glusterfs", "ceph", "fuse.ceph", "9p", "virtiofs", "smbfs", "fuse.gvfsd-fuse",
    "fuse.kio-fuse", "fuse.blobfuse2", "fuse.mountpoint-s3", "fuse.juicefs", "afs", "lustre", "proc", "sysfs",
    "devtmpfs", "devpts", "cgroup", "cgroup2", "debugfs", "tracefs", "bpf", "nsfs", "binfmt_misc", "securityfs",
    "pstore", "efivarfs", "configfs", "fusectl", "mqueue", "hugetlbfs", "autofs"}


def snapview_split(paths: list[str]) -> tuple[list[str], list[str]]:
    """(the folders on ZFS — frozen with 📸, the others — read live as before)."""
    zfs, live = [], []
    for p in paths:
        try:
            fs = subprocess.run(["findmnt", "-n", "-o", "FSTYPE", "--target", p], capture_output=True, text=True,
                                timeout=10).stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            fs = ""
        (zfs if fs == "zfs" else live).append(p)
    return zfs, live


def snapview_tag(kind: str, name: str) -> str:
    """The snapshots' name for one job: bm-view-<kind>-<a short hash> (its leftovers are found by it)."""
    import hashlib
    return f"bm-view-{kind}-{hashlib.sha256(name.encode()).hexdigest()[:10]}"


def snapview_problem(paths: list[str], dest_paths: list[str] | None = None) -> str | None:
    """Why these folders can't be backed up from a snapshot (None: they can) — checked when it's switched on; the
    script checks again at each run (and then backs up the live files, saying why)."""
    if not shutil.which("zfs"):
        return "ZFS isn't installed here (only ZFS for now — Btrfs comes later)"
    if not paths:
        return "the plan has no folders"
    on_zfs, _live = snapview_split(paths)
    if not on_zfs:
        return "none of its folders is on ZFS — only ZFS for now (Btrfs comes later)"
    # (a disk of another kind mounted INSIDE a ZFS folder can't be frozen with it — the script would refuse at every
    # run: said here, before it's switched on)
    try:
        mounts = subprocess.run(["findmnt", "-rn", "-o", "TARGET,FSTYPE"], capture_output=True, text=True,
                                timeout=10).stdout.splitlines()
    except (OSError, subprocess.TimeoutExpired):
        mounts = []
    for ln in mounts:
        parts = ln.rsplit(" ", 1)
        if len(parts) != 2 or parts[1] in SNAPVIEW_ALLOWED_INSIDE:
            continue
        m = decode_findmnt(parts[0])
        for p in on_zfs:
            if m.startswith(os.path.realpath(p).rstrip("/") + "/"):
                return f"{m} ({parts[1]}) is mounted inside {p} and isn't a ZFS dataset of it — the snapshot would hide it"
    for p in on_zfs:
        rp = os.path.realpath(p)
        if rp == "/":
            return "the whole computer (/) can't be shown from a snapshot"
        for inside in ("/var/cache/backupmanager", os.environ.get("TMPDIR") or "/tmp"):
            if (inside.rstrip("/") + "/").startswith(rp.rstrip("/") + "/"):
                return f"{inside} (restic's cache or temporary files) is inside {p} — in the snapshot it's read-only"
    for d in dest_paths or []:
        if d.startswith("/") and any((os.path.realpath(d) + "/").startswith(os.path.realpath(p).rstrip("/") + "/")
                                     for p in on_zfs):
            return f"the backup goes to {d}, inside a folder it backs up — in the snapshot that's read-only"
    return None


def snapview_pools(paths: list[str]) -> list[str]:
    """The ZFS pools these folders are on (a snapshot is one moment only within a pool; two pools are a moment apart)."""
    pools = []
    for p in paths:
        try:
            src = subprocess.run(["findmnt", "-n", "-o", "FSTYPE,SOURCE", "--target", p], capture_output=True,
                                 text=True, timeout=10).stdout.split(None, 1)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if len(src) >= 2 and src[0] == "zfs":
            pool = src[1].split("/")[0].split("@")[0]      # (the pool's name has no spaces; a dataset's may)
            if pool not in pools:
                pools.append(pool)
    return pools


def snapview_pause_tip(job: dict, live: list[str]) -> str:
    """'' — or why a 📸 plan whose folders are on two (or more) pools would like a pause step: each pool is frozen at
    its own moment, a moment apart; an app paused for those seconds writes to neither in between."""
    pools = snapview_pools(live)
    if len(pools) < 2:
        return ""
    if job.get("snap_no_pause_tip") or any(st.get("type") in ("quiesce", "vm") for st in job.get("pre_steps") or []):
        return ""        # (paused or stopped while the snapshots are taken: one moment for that app, either way)
    return (f"Its folders are on {len(pools)} ZFS pools ({', '.join(pools)}). Each pool is frozen at its own moment, "
            "a moment apart, so an app that writes to both (a database on one, its files on the other) could change "
            "in between. Add a pre-backup step that PAUSES that app's containers (🗄 Pre-backup Steps › ⏸ Pause containers "
            "while it runs › ⏸ Pause them): with 📸 it's frozen only while the snapshots are taken and runs again right "
            "after them, usually a second or two. (If a snapshot can't be taken at some run, the live files are backed "
            "up and the app stays paused until that backup ends, as without 📸.) No app writes to both? Tick 'no app "
            "writes to both pools' in ✏️ Edit.")


PLACE_SYSTEM_RE = re.compile(r"^/(root|etc|boot|usr|bin|sbin|lib|lib32|lib64|proc|sys|dev|run|"
                             r"var/(lib|backups|spool|log|mail|cache|tmp|db))(/|$)")


def place_first_record_problem(h: str, r: str) -> str:
    """'' — or why a folder's place, recorded for the first time (a script from before 2026.12.10.220), should be
    looked at before root trusts it: it leads into the system's own folders, into another person's home, or root
    sees it somewhere else than you do."""
    home = str(Path.home()).rstrip("/")
    mine = (os.path.realpath(home) + "/", home + "/")
    if PLACE_SYSTEM_RE.match(r):
        return f"{h}: leads into the system's folders ({r}) - expected?"
    if r.startswith("/home/") and not r.startswith(mine) and (h.rstrip("/") + "/").startswith(mine):
        return f"{h}: leads into another person's home ({r}) - expected?"
    if os.path.realpath(h) != r and os.path.exists(h):
        return f"{h}: root sees it at {r}, you see it at {os.path.realpath(h)} - expected?"
    return ""


# ── The shield: a root job reads folders of yours at their usual paths — with nothing on the way left for you to swap
# A path like /home/alex/immich passes folders you own (/home/alex): something running as you could rename one and put
# a link in its place WHILE root reads (a check before the read can't stop that, and a mount of root's in its own
# view doesn't stop a rename made outside it). So the command runs in a private view where the first folder on the
# way that you could change is covered by root's own (empty, read-only) layer, the folders on the way are made again
# there by root, and each folder is attached at its usual path from a handle opened — and checked — beforehand. The
# recorded paths stay the same (restic's history continues); nothing between / and the folder is yours any more.
SHIELD_BASH = r"""
bm_cover_point() {   # REAL (a recorded place: no links in it) → the first folder on the way whose contents a user
    # could change — covered by root's layer. Every folder above it is root's alone, so it can't be renamed either.
    # 2: a link on the way (not a recorded place); 3: a folder of a user's right inside a shared folder like /tmp
    local D="" C SHARED=0
    local -a PARTS
    IFS=/ read -ra PARTS <<<"${1#/}"
    for C in "${PARTS[@]:0:${#PARTS[@]}-1}"; do
        [[ -n "$C" ]] || continue
        D="$D/$C"
        [[ -L "$D" ]] && return 2
        if [[ "$(stat -c %u -- "$D" 2>/dev/null)" == 0 && -z "$(find "$D" -maxdepth 0 -perm /022 2>/dev/null)" ]]; then
            SHARED=0; continue                                     # (root's alone)
        fi
        if [[ "$(stat -c %u -- "$D" 2>/dev/null)" == 0 && -n "$(find "$D" -maxdepth 0 -perm -1000 2>/dev/null)" ]]; then
            SHARED=1; continue                                     # (root's, shared with the sticky bit: like /tmp)
        fi
        (( SHARED )) && return 3        # (yours, right inside /tmp-like: you may rename your own folder there)
        printf '%s\n' "$D"; return 0
    done
    (( SHARED )) && [[ "$(stat -c %u -- "$1" 2>/dev/null)" != 0 ]] && return 3
    return 1
}
bm_shield() {   # (in a private view) BM_SHIELD_PAIRS — "path::recorded real place" lines — and BM_SHIELD_EXTRA — folders
    # that must stay reachable (a local repository) → each on root's own skeleton, attached from a handle checked first
    local L P R R2 A fd rc
    local -A FD=() PATH_OF=() COVER=()
    while IFS= LC_ALL=C read -r L; do
        [[ -n "$L" ]] || continue
        P="${L%%::*}"; R="${L#*::}"
        # (in braces: "exec {fd}<… 2>/dev/null" silences this shell for good — and it's the one restic or rsync then runs in:
        # every reason they gave for a failure was lost)
        { exec {fd}<"$R/."; } 2>/dev/null || { echo "REFUSED: $P isn't a folder there now - nothing read"; return 22; }
        [[ "$(readlink /proc/self/fd/$fd)" == "$R" ]] || { echo "REFUSED: $P now leads to $(readlink /proc/self/fd/$fd), not where it did when the job was saved ($R) - a folder swapped for a link? Nothing read."; return 22; }
        FD[$R]=$fd; PATH_OF[$R]=$P
    done <<<"${BM_SHIELD_PAIRS:-}"
    for R in "${!PATH_OF[@]}"; do for R2 in "${!PATH_OF[@]}"; do
        [[ "$R2" == "$R"/* ]] && { echo "REFUSED: ${PATH_OF[$R2]} is inside ${PATH_OF[$R]} - root can't read it on its own safely (it's read through folders you can change). Remove ${PATH_OF[$R2]} from the job: it's backed up with ${PATH_OF[$R]} anyway. Nothing read."; return 22; }
    done; done
    while IFS= LC_ALL=C read -r P; do
        P="${P#local:}"
        [[ "$P" == /* && -d "$P" ]] || continue
        { exec {fd}<"$P/."; } 2>/dev/null || continue
        R=$(readlink /proc/self/fd/$fd)
        L=0; for R2 in "${!PATH_OF[@]}"; do [[ "$R" == "$R2" || "$R" == "$R2"/* ]] && L=1; done
        if (( L )) || [[ -n "${FD[$R]:-}" ]]; then exec {fd}<&-; else FD[$R]=$fd; fi
    done <<<"${BM_SHIELD_EXTRA:-}"
    for R in "${!FD[@]}"; do
        A=$(bm_cover_point "$R"); rc=$?
        case $rc in
            0) COVER[$A]=1 ;;
            3) echo "REFUSED: ${PATH_OF[$R]:-$R} is a folder of a user's right inside a folder everyone shares (like /tmp) - it could be renamed while root reads it. Move it somewhere else. Nothing read."; return 22 ;;
            2) echo "REFUSED: ${PATH_OF[$R]:-$R} - its recorded place has a link in it now. Nothing read."; return 22 ;;
        esac
    done
    for A in "${!COVER[@]}"; do
        mount -t tmpfs -o mode=755,size=1m,nosuid,nodev bm-shield "$A" || { echo "Couldn't shield $A - nothing read"; return 21; }
    done
    while IFS= LC_ALL=C read -r R; do
        [[ -n "$R" ]] || continue
        for A in "${!COVER[@]}"; do
            if [[ "$R" == "$A"/* ]]; then
                mkdir -p -- "$R" && mount -c --rbind "/proc/self/fd/${FD[$R]}" "$R" \
                    || { echo "Couldn't attach ${PATH_OF[$R]:-$R} - nothing read"; return 21; }
                break
            fi
        done
    done < <(printf '%s\n' "${!FD[@]}" | awk '{ print length, $0 }' | sort -n | cut -d' ' -f2-)
    for fd in "${FD[@]}"; do exec {fd}<&-; done
    for A in "${!COVER[@]}"; do mount -o remount,ro,bind "$A" 2>/dev/null; done   # (root's skeleton itself: read-only)
    # (last: each path, as the command will use it, leads to its recorded place — nothing on the way is yours now)
    for R in "${!PATH_OF[@]}"; do
        [[ "$(realpath -e -- "${PATH_OF[$R]}" 2>/dev/null)" == "$R" ]] || { echo "REFUSED: ${PATH_OF[$R]} doesn't lead to $R behind root's layer (a link of yours on the way?) - nothing read."; return 22; }
    done
    return 0
}
bm_shielded() {   # CMD… with nothing of yours on the way to its folders (in the 📸 view when there is one)
    local PRE=()
    # (not root — a run by hand as yourself: nothing to shield, it reads only what you may read anyway)
    if [[ $EUID -ne 0 ]]; then ${BM_VIEW_NS:+bm_view_run} "$@"; return; fi
    if [[ -n "${BM_VIEW_TAG:-}" || -n "${BM_VIEW_NS:-}" ]]; then
        if [[ -z "${BM_VIEW_NS:-}" ]] || ! kill -0 "$BM_VIEW_NS" 2>/dev/null; then
            echo "The snapshot view is gone - nothing was backed up." >&2; return 97
        fi
        PRE=(nsenter -t "$BM_VIEW_NS" -m --)
    fi
    BM_SHIELD_PAIRS="${BM_SHIELD_PAIRS:-}" BM_SHIELD_EXTRA="${BM_SHIELD_EXTRA:-}" "${PRE[@]}" \
        unshare --mount --propagation private -- bash -c "$(declare -f bm_cover_point bm_shield)
bm_shield >&2 || exit \$?
exec \"\$@\"" bm-shield "$@"
}
"""
