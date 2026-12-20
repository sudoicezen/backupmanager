# =========================================================================================
# --- 🔁 ZFS / BTRFS REPLICATION: incremental snapshots to another machine (root timer, plain script) ---
# =========================================================================================
REP_PREFIX = "bmrep"


def rep_unit_base(job: dict) -> str:
    return f"backupmanager-replicate-{re.sub(r'[^A-Za-z0-9_.-]', '_', job['name'])}"


def rep_script(job: dict, user: str | None = None) -> str:
    """The replication script: snapshot, send what's new since the last snapshot both sides have, prune."""
    q = shlex.quote
    user = user or getpass_user()
    key, known = rep_root_files(job)   # root's own copies: never a key or known_hosts file in your home folder
    ssh = ["ssh", "-i", str(key), "-p", str(job.get("port") or 22), "-o", "BatchMode=yes",
           "-o", f"UserKnownHostsFile={known}", "-o", "StrictHostKeyChecking=accept-new",
           "-o", "IdentitiesOnly=yes",
           # (a network that drops without closing the connection: noticed in ~3 minutes, not ~15 — the resume token
           # is kept, so the next run carries on where this one stopped)
           "-o", "ServerAliveInterval=30", "-o", "ServerAliveCountMax=6", f"{job['user']}@{job['host']}"]
    rs = "sudo -n " if job.get("remote_sudo") else ""
    head = f"""#!/usr/bin/env bash
# backupmanager: replicate {job['fs']} {job['source']} → {job['user']}@{job['host']}:{job['target']}
# Runs as root (zfs/btrfs send need it); talks to the other machine with root's copy of {user}'s SSH key. Plain script —
# it works without backupmanager. Snapshots it makes are named {REP_PREFIX}-DATE; it keeps the newest {job.get('keep', 7)}.
set -uo pipefail
R=({' '.join(q(x) for x in ssh)})
SRC={q(job['source'])}
DST={q(job['target'])}
KEEP={max(2, _int_or(job.get('keep'), 7) or 7)}   # (never fewer than 2 — 0 would have removed every snapshot there)
NOW={REP_PREFIX}-$(date +%Y%m%d-%H%M%S)
{outbox_bash("replication", job['name'], "Replication")}
SNAP_MADE=""
# what the receiving side said: kept for the alert, and shown in this run's log at the end (removed only when it
# really was made: never /dev/null)
if RXERR=$(mktemp 2>/dev/null); then
    trap '[ -s "$RXERR" ] && {{ echo "--- {job['host']} said:"; cat "$RXERR"; }} >&2; rm -f "$RXERR"' EXIT
else
    RXERR=/dev/null
fi
{WATCHDOG_BASH}
bm_wd_log() {{ logger -t {q(rep_unit_base(job))} -- "$*" 2>/dev/null; }}   # (its own output is closed: the journal)
# ⏱ a step where nothing moves for 30 minutes is stopped (ZFS keeps where it got to; Btrfs: only said — not proven yet)
bm_watchdog bm_wd_log {'say-only' if job['fs'] == 'btrfs' else ''}
rx_why() {{   # its last words — plain text only (it comes from the other computer: no links or markup), and what
    # they mean: a full disk there has its own way out
    local W; W=$(tail -n 4 "$RXERR" 2>/dev/null | tr '\n' ' ' | tr -cd '[:alnum:][:space:].,:;/=_+-' | cut -c1-300)
    if grep -qiE "out of space|no space left|quota exceeded" "$RXERR" 2>/dev/null; then
        echo " - the disk on {job['host']} is FULL: free space there (or remove old snapshots there), then run again{"; what arrived is kept and the next run carries on - to throw it away instead: zfs receive -A $DST there" if job.get('fs') == 'zfs' else ""}"
    elif [ -n "$W" ]; then
        echo " - {job['host']} said: $W"
    fi
}}
fail() {{
    echo "REPLICATION FAILED: $*"
    # (ZFS) the snapshot this run made never got there: removed, so failed runs don't pile up and pin deleted data
    [ -n "$SNAP_MADE" ] && zfs destroy "$SNAP_MADE" >/dev/null 2>&1
    bm_outbox "❌ Replication {job['name']} failed on $(uname -n)" 15158332 "$*" fail   # sent on as you (📮 outbox)
    exit 1
}}
echo "=== $(date) — replicating $SRC to {job['host']}:$DST"
"""
    if job["fs"] == "zfs":
        protect = bool(job.get("protect"))
        uh = (job.get('user') + '@' if job.get('user') else '') + job['host']
        if protect:
            keep_there = f"""# (history protected: every snapshot that arrives is held there — this computer may add holds but not release
# them, so nothing from here (a hacked computer either) can delete the copy's history. Thinning it is done there.)
"${{R[@]}}" "{rs}zfs hold bm-keep $DST@$NOW" || echo "(couldn't hold $DST@$NOW on {job['host']} — is 'hold' allowed there?)"
"${{R[@]}}" "for s in \\$(zfs list -H -t snapshot -o name -d 1 $DST | grep '@{REP_PREFIX}-'); do zfs holds -H \\"\\$s\\" | grep -q bm-keep || {rs}zfs hold bm-keep \\"\\$s\\"; done" 2>/dev/null
echo "(history protected: the copy on {job['host']} keeps every snapshot — thin it there when it grows)"
"""
        else:
            keep_there = f"""# keep the newest $KEEP there too (never the one just sent)
"${{R[@]}}" "zfs list -H -t snapshot -o name -s createtxg -d 1 $DST | grep '@{REP_PREFIX}-' | head -n -$KEEP | \\
    while LC_ALL=C read -r s; do {rs}zfs destroy \\"\\$s\\"; done" || {{ echo "(couldn't prune on {job['host']})"; bm_outbox "⚠️ Replication {job['name']}: old snapshots stay on {job['host']}" 15105570 "The new snapshot arrived, but old ones there couldn't be removed. They keep using space until that's fixed - see the replication log." || true; }}
"""
        body = f"""# a transfer cut off last time (a network drop): carried on from where it stopped instead of starting over (-s keeps
# what arrived). Done before this run's snapshot: a resume that fails again ends the run, keeping what arrived (and
# leaving no new snapshot behind); only a part that can't be resumed at all (its snapshot gone here) is thrown away.
TOKEN=$("${{R[@]}}" "zfs get -H -o value receive_resume_token $DST" 2>>"$RXERR"); TRC=$?
# (255 = ssh itself: no connection. Nothing is snapshotted then: each failed run left one, for as long as the other
# machine was off)
[ "$TRC" -eq 255 ] && fail "can't reach {job['host']} - nothing was sent; the next run tries again$(rx_why)"
# The token comes from the OTHER machine, and zfs resumes whatever it names (by its guid, in any dataset here) and
# decrypts unless it says "rawok": never trusted as it came. It must name one of THIS job's snapshots, that very
# snapshot's guid, and — when this side is encrypted — stay raw (still encrypted). Anything else: not resumed.
token_ok() {{
    local INFO TN TG LG E
    INFO=$(zfs send -nvt "$TOKEN" 2>&1) || return 1
    TN=$(printf '%s\n' "$INFO" | sed -n 's/^[[:space:]]*toname = //p' | head -n 1)
    TG=$(printf '%s\n' "$INFO" | sed -n 's/^[[:space:]]*toguid = //p' | head -n 1)
    [[ "$TN" == "$SRC@{REP_PREFIX}-"* && -n "$TG" ]] || return 1
    LG=$(zfs get -Hp -o value guid "$TN" 2>/dev/null) || return 1
    command -v python3 >/dev/null 2>&1 || return 1      # (guids are 64-bit: compared exactly, never by shell arithmetic)
    python3 -I -c 'import sys; sys.exit(0 if int(sys.argv[1], 0) == int(sys.argv[2], 0) else 1)' "$TG" "$LG" || return 1
    E=$(zfs get -H -o value encryption "$SRC" 2>/dev/null)
    if [ -n "$E" ] && [ "$E" != off ] && [ "$E" != - ]; then
        printf '%s\n' "$INFO" | grep -qE '^[[:space:]]*rawok' || return 1
    fi
}}
if [ -n "$TOKEN" ] && [ "$TOKEN" != - ] && zfs send -nt "$TOKEN" >/dev/null 2>&1 && ! token_ok; then
    {('fail "the half-finished transfer on ' + job['host'] + ' points at something other than this job sends (a damaged copy there, or a changed machine) - not resumed. The copy is protected, so it is not thrown away from here: check ' + job['host'] + ', then run zfs receive -A $DST there and run again"') if protect else ('echo "(the half-finished transfer there points at something other than this job sends - not resumed; thrown away and sent again)"; "${R[@]}" "' + rs + 'zfs receive -A $DST" >/dev/null 2>&1; TOKEN=-')}
fi
if [ -n "$TOKEN" ] && [ "$TOKEN" != - ]; then
    if zfs send -nt "$TOKEN" >/dev/null 2>&1; then
        echo "resuming the transfer that was cut off last time"
        zfs send -t "$TOKEN" | "${{R[@]}}" "{rs}zfs receive -s -u $DST" 2>>"$RXERR" || fail "resuming the transfer failed again - what arrived is kept, the next run carries on$(rx_why)"
        echo "resumed and finished"
        "${{R[@]}}" "{rs}zfs set readonly=on $DST" >/dev/null 2>&1 || true
    else
        {('fail "a transfer cut off last time can no longer be resumed (its snapshot is gone here). The copy is protected, so it is not thrown away from here: on ' + job['host'] + ' run zfs receive -A $DST, then run again"') if protect else ('echo "(the transfer cut off last time can no longer be resumed — that part is thrown away and sent again)"; "${R[@]}" "' + rs + 'zfs receive -A $DST" >/dev/null 2>&1')}
    fi
fi
KIDS=$(zfs list -H -o name -t filesystem,volume -r "$SRC" 2>/dev/null | tail -n +2 | head -n 20 | paste -sd ' ')
[ -n "$KIDS" ] && echo "NOT in this replication (datasets inside $SRC, each needs its own): $KIDS"
# (two replications of one dataset that start in the same second want the same name: the second one takes the next)
for T in 1 2 3 4 5 6; do
    zfs snapshot "$SRC@$NOW" 2>>"$RXERR" && {{ SNAP_MADE="$SRC@$NOW"; break; }}
    zfs list -H "$SRC@$NOW" >/dev/null 2>&1 || break
    sleep "$((RANDOM % 3 + 1)).$((RANDOM % 10))"; NOW={REP_PREFIX}-$(date +%Y%m%d-%H%M%S)
done
[ -n "$SNAP_MADE" ] || fail "couldn't snapshot $SRC"
# its bookmark BEFORE it's sent: a connection that drops at the very end leaves the snapshot whole on the copy while this run
# counts as failed and removes it here (or another replication prunes it). The next run then carries on from the bookmark;
# without it every run from then on stopped at "newer than this side's" until you rolled the copy back by hand
zfs bookmark "$SRC@$NOW" "$SRC#$NOW" 2>/dev/null || echo "(couldn't make a bookmark of $SRC@$NOW)"
# (the order they were MADE in — createtxg, never their clock time: after one run with the clock ahead, that snapshot
# stayed "the newest" for as long, and every run after it threw away the one before on the copy)
# the newest replication snapshot that is on BOTH machines (not just the newest there: a rollback here removes the
# newer ones on this side, and that's no reason to give up — or to throw the copy there away). A snapshot here that
# was deleted still counts through its bookmark (a tiny marker kept after each run): the copy carries on from it.
LAST=""; FROM=""
for S in $("${{R[@]}}" "zfs list -H -t snapshot -o name -s createtxg -d 1 $DST 2>/dev/null" | \\
           sed -n "s|^$DST@\\({REP_PREFIX}-.*\\)$|\\1|p" | tac); do
    if zfs list -H "$SRC@$S" >/dev/null 2>&1; then LAST="$S"; FROM="$SRC@$S"; break
    elif zfs list -H -t bookmark "$SRC#$S" >/dev/null 2>&1; then LAST="$S"; FROM="$SRC#$S"; break; fi
done
NEWEST=$("${{R[@]}}" "zfs list -H -t snapshot -o name -s createtxg -d 1 $DST 2>/dev/null" | \\
         sed -n "s|^$DST@\\({REP_PREFIX}-.*\\)$|\\1|p" | tail -1)
# any snapshot there newer than the common one — whatever its name: they're in the way of the next one
OTHER=""
[ -n "$LAST" ] && OTHER=$("${{R[@]}}" "zfs list -H -t snapshot -o name -s createtxg -d 1 $DST 2>/dev/null" | \\
    sed -n "\\|^$DST@$LAST\\$|,\\$p" | tail -n +2 | grep -v "@{REP_PREFIX}-" | sed 's|.*@||' | head -3 | paste -sd ' ')
# raw (still encrypted, needs no key loaded) when this side is encrypted — kept the same way the copy was made
RAW=""
ENC=$(zfs get -H -o value encryption "$SRC" 2>/dev/null)
if [ -n "$ENC" ] && [ "$ENC" != off ] && [ "$ENC" != - ]; then
    if [ -z "$LAST" ] || [ "$("${{R[@]}}" "zfs get -H -o value encryptionroot $DST" 2>/dev/null)" = "$DST" ]; then RAW=-w; fi
fi
# a send that failed but left a resumable part there: this run's snapshot stays (the next run resumes from it)
# (thrown away only when the other machine positively says there's nothing to resume ("-"): with the network still
# down the question gets no answer — keeping the snapshot is what lets the next run carry on from what arrived)
keep_partial() {{ local T RC; T=$("${{R[@]}}" "zfs get -H -o value receive_resume_token $DST" 2>/dev/null); RC=$?
    if [ -n "$T" ] && [ "$T" != "-" ]; then SNAP_MADE=""; elif [ $RC -eq 255 ]; then SNAP_MADE=""; fi; }}
if [ -n "$OTHER" ]; then
    fail "the copy on {job['host']} has snapshots taken there after the last replication ($OTHER). Replicating would delete them. The copy's history comes from this side: stop taking snapshots of $DST there (or keep them somewhere else), then remove them - ssh {uh} {rs}zfs rollback -r $DST@$LAST - and run again"
elif [ -n "$LAST" ] && [ "$LAST" != "$NEWEST" ]; then
    # newer replication snapshots there than here (a rollback here): carrying on would delete them there — not done
    # behind your back
    fail "the copy on {job['host']} has replication snapshots newer than this side's (a rollback here?). The newest both have is $LAST. To carry on, roll the copy back to it there - it removes only those newer snapshots: ssh {uh} {rs}zfs rollback -r $DST@$LAST - then run again"
elif [ -n "$LAST" ] && {'false' if protect else 'true'} && W=$("${{R[@]}}" "zfs get -Hp -o value written $DST" 2>/dev/null) && \
        [[ "$W" =~ ^[0-9]+$ ]] && (( W > 0 )); then
    # (the copy was used after a failover, say: what was written there is never thrown away behind your back — it's
    # also received without -F, which would roll it back)
    fail "the copy on {job['host']} was changed since the last replication ($W bytes written there - used after a failover?). Replicating would throw that away. Copy off what you need from $DST there, then undo the changes and make the copy read-only so it can't happen again (just browsing it counts too): ssh {uh} {rs}zfs rollback $DST@$LAST and ssh {uh} {rs}zfs set readonly=on $DST - then run again"
elif [ -n "$LAST" ]; then
    echo "incremental: $LAST → $NOW"
    [[ "$FROM" == *#* ]] && echo "(from the bookmark of $LAST — that snapshot was deleted here)"
    # (-i: only the replication snapshots go across — other snapshots here would pile up there, never pruned)
    zfs send ${{RAW:--c}} -i "$FROM" "$SRC@$NOW" | "${{R[@]}}" "{rs}zfs receive -s -u $DST" 2>>"$RXERR" || {{ keep_partial; fail "send/receive failed$(rx_why) (was the copy changed there? set readonly=on on it)"; }}
elif "${{R[@]}}" "zfs list -H $DST" >/dev/null 2>&1; then
    fail "$DST exists on {job['host']} but has no snapshot in common with $SRC — rename or remove it there, then run again"
else
    echo "first run: full copy of $SRC@$NOW"
    [ -n "$RAW" ] && echo "(encrypted: sent as it is — the copy stays encrypted and needs no key there)"
    # (the copy is received read-only: nothing is written on it by accident — and a later run never has to throw
    # changes away)
    zfs send ${{RAW:--c}} "$SRC@$NOW" | "${{R[@]}}" "{rs}zfs receive -s -u $DST" 2>>"$RXERR" || {{ keep_partial; fail "the first full send failed$(rx_why)"; }}
    "${{R[@]}}" "{rs}zfs set readonly=on $DST" >/dev/null 2>&1 || echo "(couldn't make the copy read-only there - nothing's lost; to stop changes there being thrown away, on {job['host']}: zfs set readonly=on $DST)"
fi
SNAP_MADE=""   # it's there now: the base for the next run (and its bookmark, should it be deleted here: by hand, another tool)
# held for THIS job (its next run's base): another replication of the same dataset prunes these snapshots too, and
# ZFS never destroys a held one — this job's earlier base is let go
HOLD={q(REP_PREFIX + '-job-' + job['name'])}
if zfs hold "$HOLD" "$SRC@$NOW" 2>/dev/null; then   # (its earlier base let go only once this one is held)
    zfs list -H -t snapshot -o name -d 1 "$SRC" | grep "@{REP_PREFIX}-" | grep -vxF "$SRC@$NOW" | \\
        while LC_ALL=C read -r s; do zfs release "$HOLD" "$s" 2>/dev/null; done
else
    echo "(couldn't hold $SRC@$NOW for this job — another replication of $SRC could prune it; its bookmark stays)"
fi
# keep the newest $KEEP here (never the one just sent); a snapshot another replication still needs (held) stays
zfs list -H -t snapshot -o name -s createtxg -d 1 "$SRC" | grep "@{REP_PREFIX}-" | head -n -"$KEEP" | \\
    while LC_ALL=C read -r s; do
        zfs destroy "$s" 2>/dev/null && continue
        if [ -n "$(zfs holds -H "$s" 2>/dev/null)" ]; then echo "(kept $s: another replication still needs it)"
        else echo "(couldn't remove $s — see: zfs destroy $s)"; fi
    done
# bookmarks are tiny: many more are kept — a replication whose base snapshot went (another job's pruning before
# holds, a rollback, by hand) carries on from its bookmark instead of sending everything again
zfs list -H -t bookmark -o name -s creation -d 1 "$SRC" 2>/dev/null | grep "#{REP_PREFIX}-" | head -n -500 | \\
    while LC_ALL=C read -r s; do zfs destroy "$s"; done
{keep_there}"""
    else:
        # (recorded where the folder really is: one swapped for a link later would send something else)
        same_place = "" if not os.path.isdir(job["source"]) else (
            f'[ "$(realpath -e -- "$SRC" 2>/dev/null)" = {q(os.path.realpath(job["source"]))} ] || '
            'fail "$SRC leads somewhere else now than when this replication was saved - not sent. If you moved it, save the '
            'replication again"\n')
        body = f"""UP=$(dirname "$SRC"); SNAPDIR="${{UP%/}}/.{REP_PREFIX}-$(basename "$SRC")"   # (right under /, like /home: one slash)
# (a disk mounted at its own folder, /mnt/data: the folder beside it is on another disk, and Btrfs can't put a snapshot
# there - its snapshots go in a folder inside it instead)
fs_of() {{ findmnt -nvo UUID -T "$1" 2>/dev/null | tail -n 1; }}
FS=$(fs_of "$SRC")
if [ -n "$FS" ] && [ "$FS" != "$(fs_of "$(dirname "$SRC")")" ]; then
    SNAPDIR="$SRC/.{REP_PREFIX}"
    echo "(the snapshots are kept in $SNAPDIR - leave it out of other backups of $SRC)"
fi
# (its own ending: two jobs, or two computers, sending to one folder in the same second took each other's name there)
NOW="$NOW-$(printf '%s' "$(uname -n) "{q(job['name'])} | md5sum | cut -c1-4)"
{ROOT_DIR_GUARD_BASH}
# root's own folder, worked in by name only (./…): nothing in a folder your user owns can aim its deletes elsewhere
bm_enter_root_dir "$SNAPDIR" 700 || fail "can't use $SNAPDIR safely"
{same_place}KIDS=$(btrfs subvolume list -o "$SRC" 2>/dev/null | sed 's/^.* path //' | grep -vE '(^|/)\\.{REP_PREFIX}/{REP_PREFIX}-' | head -n 20 | paste -sd ' ')
[ -n "$KIDS" ] && echo "NOT in this replication (subvolumes inside $SRC arrive as empty folders, each needs its own): $KIDS"
btrfs subvolume snapshot -r "$SRC" "./$NOW" >/dev/null || fail "couldn't snapshot $SRC"
sync
# the newest snapshot that is on BOTH machines and was received completely (a run that failed or was killed
# can leave one here that never got there, or a half-received one there; using either as the base breaks every
# later run). Completed sends are listed in .sent-ok; older setups without that list trust the names.
# quoted for the other machine's shell (sh, dash, bash…: plain single quotes); ~/x is relative to its home anyway
RDST="$DST"; case "$RDST" in "~") RDST=. ;; "~/"*) RDST="${{RDST:2}}" ;; esac
QDST="'$RDST'"   # (a target can't contain quotes or spaces: the form refuses them)
# (this job's own list: another replication of the same subvolume shares this folder — its sends aren't ours)
OKLIST={q('./.sent-ok-' + job['name'])}
[ ! -f "$OKLIST" ] && [ -f ./.sent-ok ] && cp ./.sent-ok "$OKLIST"   # (from before lists were per job)
# what this job sent and is still there, oldest first. Only these are ever deleted there: the folder may hold another
# job's copies, or another computer's, under the same kind of name. (A job from before this list: what it sent lately)
THERELIST={q('./.sent-there-' + job['name'])}; SENDING={q('./.sending-' + job['name'])}
if [ ! -f "$THERELIST" ]; then {{ [ -f "$OKLIST" ] && cat "$OKLIST"; }} > "$THERELIST"; fi
cleanup_failed() {{
    "${{R[@]}}" "{rs}btrfs subvolume delete $QDST/$NOW" >/dev/null 2>&1
    btrfs subvolume delete "./$NOW" >/dev/null 2>&1
}}
THERE=$("${{R[@]}}" "ls -1 $QDST" 2>/dev/null | grep "^{REP_PREFIX}-")
HERE=$(ls -1 . | grep "^{REP_PREFIX}-" | sort | grep -vxF "$NOW")
# (the last one sent — the list's order, not the date in the name: the clock may have been ahead for a while)
PREV=$({{ if [ -f "$OKLIST" ]; then cat "$OKLIST"; else printf '%s\\n' "$HERE"; fi; }} | grep -Fxf <(printf '%s\\n' "$HERE") |
       grep -Fxf <(printf '%s\\n' "$THERE") | tail -1)
echo "$NOW" >> "$SENDING"   # (cut off half-way: the half copy there is known as ours, and a later run removes it)
if [ -n "$PREV" ]; then
    echo "incremental: $PREV → $NOW"
    if ! btrfs send -q -p "./$PREV" "./$NOW" | "${{R[@]}}" "{rs}btrfs receive $QDST" 2>>"$RXERR"; then
        # the base there may be damaged (a half-received copy from an older version): once more, as a full copy
        echo "incremental failed - trying a full copy of $NOW instead"
        "${{R[@]}}" "{rs}btrfs subvolume delete $QDST/$NOW" >/dev/null 2>&1
        btrfs send -q "./$NOW" | "${{R[@]}}" "{rs}btrfs receive $QDST" 2>>"$RXERR" || {{ cleanup_failed; fail "send/receive failed$(rx_why)"; }}
        # (it worked — but a whole copy each time costs time and space there, and points at a problem there: said)
        bm_outbox "⚠️ Replication {job['name']}: sent as a full copy" 15105570 "The incremental send to {job['host']} failed, so $NOW went across whole. If it keeps happening, the base there was changed or damaged (a received snapshot made writable?) - see the replication log."
    fi
else
    echo "full copy of $NOW"
    btrfs send -q "./$NOW" | "${{R[@]}}" "{rs}btrfs receive $QDST" 2>>"$RXERR" || {{ cleanup_failed; fail "send/receive failed$(rx_why)"; }}
fi
# (what arrived is only in that computer's memory for up to half a minute: on its disk before it counts, and before older copies
# go - a power cut there left an empty one as the newest. A computer that can't be asked is told apart from a disk that refuses)
ONDISK=$(timeout -k 10 1500 "${{R[@]}}" "E=\\$(LC_ALL=C sync -f $QDST 2>&1) && echo bm-on-disk || case \\"\\$E\\" in *'nput/output error'*|*'o space left'*|*'uota exceeded'*) echo \\"\\$E\\" ;; *) sync; echo bm-on-disk ;; esac" 2>/dev/null)
case "$ONDISK" in
    *bm-on-disk*) ;;
    *) cleanup_failed; fail "$NOW arrived, but {job['host']} couldn't say that it's on its disk (${{ONDISK:-no answer}}) - it isn't counted, and no older copy was removed; the next run sends again" ;;
esac
echo "$NOW" >> "$THERELIST"
echo "$NOW" >> "$OKLIST"
# the snapshots here, in the order they were made. One dated later than this run's comes from days the clock was ahead:
# it's older all the same (by name alone, every new one was "the oldest", and deleted right after it was sent)
by_age() {{ ls -1 . | grep "^{REP_PREFIX}-" | LC_ALL=C sort | LC_ALL=C awk -v now="$NOW" '($0 "") > (now "") {{print; next}} {{a[++n] = $0}} END {{for (i = 1; i <= n; i++) print a[i]}}'; }}
# keep the newest $KEEP — and every replication's newest sent one (the base of its next run)
# (and the shared list from before lists were per job — another replication may not have run since — for 30 days
# after it was last written; then it goes, so it can't keep a snapshot forever)
[ -f ./.sent-ok ] && [ -z "$(find ./.sent-ok -mtime -30 2>/dev/null)" ] && rm -f ./.sent-ok
NEEDED=$(for f in ./.sent-ok ./.sent-ok-*; do [ -f "$f" ] && tail -n 1 "$f"; done)
by_age | head -n -"$KEEP" | grep -vxF -f <(printf '%s\\n' "$NEEDED") | \\
    while LC_ALL=C read -r s; do [ -L "./$s" ] || btrfs subvolume delete -c "./$s" >/dev/null; done
# forget the ones pruned here
if ls -1 . | grep "^{REP_PREFIX}-" > "$OKLIST.new"; then
    grep -Fxf "$OKLIST.new" "$OKLIST" > "$OKLIST.tmp"; mv -f "$OKLIST.tmp" "$OKLIST"
fi
rm -f "$OKLIST.new"
# there: the newest $KEEP of what this job sent stay; older ones go, and what a cut-off run left half-sent
THERE=$("${{R[@]}}" "ls -1 $QDST" 2>/dev/null | grep "^{REP_PREFIX}-"); PRUNED=1
OLD=$({{ grep -Fxf <(printf '%s\\n' "$THERE") "$THERELIST" | head -n -"$KEEP"
         grep -vxFf "$THERELIST" "$SENDING" | grep -Fxf <(printf '%s\\n' "$THERE"); }} |
      grep -vxF "$NOW" | grep -xE '[A-Za-z0-9-]+' | head -n 200 | paste -sd ' ')
[ -n "$THERE" ] || PRUNED=""      # (no answer)
if [ -n "$OLD" ]; then
    GONE=$("${{R[@]}}" "for s in $OLD; do {rs}btrfs subvolume delete $QDST/\\$s >/dev/null && echo \\$s; done" | grep "^{REP_PREFIX}-")
    [ "$(wc -w <<< "$GONE")" -eq "$(wc -w <<< "$OLD")" ] || PRUNED=""
    if [ -n "$GONE" ]; then
        for f in "$THERELIST" "$SENDING"; do grep -vxFf <(printf '%s\\n' "$GONE") "$f" > "$f.tmp"; mv -f "$f.tmp" "$f"; done
    fi
fi
[ -n "$THERE" ] && {{ grep -vxFf "$THERELIST" "$SENDING" | grep -Fxf <(printf '%s\\n' "$THERE") > "$SENDING.tmp"; mv -f "$SENDING.tmp" "$SENDING"; }}
[ -n "$PRUNED" ] || {{ echo "(couldn't prune on {job['host']})"; bm_outbox "⚠️ Replication {job['name']}: old snapshots stay on {job['host']}" 15105570 "The new snapshot arrived, but old ones there couldn't be removed. They keep using space until that's fixed - see the replication log." || true; }}
"""
    # (a success says so too: the repeat rule starts over — a later failure is reported, not taken for "still
    # failing" or dropped — and a check-in service hears it worked)
    return head + body + 'echo "=== done: $NOW is on the other machine"\nbm_outbox "" "" "" ok || true\n'


def zfs_children_left_out(state: dict, source: str, names: list[str] | None = None) -> list[str]:
    """Datasets inside a replicated one that no replication sends: only the dataset you pick goes across, and nothing
    said so."""
    if names is None:
        rc, out = _run_quiet(["zfs", "list", "-H", "-o", "name", "-t", "filesystem,volume", "-r", source], timeout=20)
        names = out.split() if rc == 0 else []
    own = {j.get("source") for j in state.get("replications", []) if j.get("fs") == "zfs"}
    return [n for n in names if n.startswith(source.rstrip("/") + "/") and n not in own]


def rep_remote_prep(job: dict) -> str:
    """What the receiving machine needs, once (shown to the user — run there)."""
    u = job["user"]
    if job["fs"] == "zfs":
        parent = job["target"].rsplit("/", 1)[0] if "/" in job["target"] else job["target"]
        if job.get("protect"):
            # (no destroy / rollback / release: it can add snapshots and hold them, never remove one)
            return (f"On {job['host']}, once — let {u} only ADD to {parent} (no deleting, no releasing holds):\n"
                    f"    sudo zfs allow {u} create,mount,receive,hold,readonly {parent}\n"
                    f"(The pool there must exist; {job['target']} itself is created by the first run. Every snapshot "
                    "that arrives is held, so the copy keeps them all. To thin them there, as root on that machine: "
                    f"zfs release bm-keep {job['target']}@SNAPSHOT, then zfs destroy {job['target']}@SNAPSHOT.)")
        return (f"On {job['host']}, once — let {u} receive into {parent} without sudo (ZFS delegation):\n"
                f"    sudo zfs allow {u} create,mount,receive,destroy,snapshot,hold,release,rollback,readonly {parent}\n"
                f"(The pool there must exist; {job['target']} itself is created by the first run.)")
    return (f"On {job['host']}, once — the target folder must be on Btrfs, and {u} needs to run btrfs receive / "
            f"delete with sudo, no password:\n    sudo mkdir -p {job['target']}\n"
            f"    B=$(PATH=\"$PATH:/usr/sbin:/sbin\" command -v btrfs)   # /usr/bin/btrfs on most systems, /usr/sbin/btrfs on some\n"
            f"    echo \"{u} ALL=(root) NOPASSWD: $B receive *, $B subvolume delete *\" | "
            f"sudo tee /etc/sudoers.d/backupmanager-replicate\n    sudo chmod 440 /etc/sudoers.d/backupmanager-replicate")


ROOT_REP_DIR = Path("/var/lib/backupmanager/replication")


def rep_root_files(job: dict) -> tuple[Path, Path]:
    """Where root keeps its own copy of the job's SSH key and known_hosts."""
    base = rep_unit_base(job)
    return ROOT_REP_DIR / f"{base}.key", ROOT_REP_DIR / f"{base}.known_hosts"


def install_rep_root_files(job: dict) -> tuple[bool, str]:
    """Copy the SSH key (and the host keys you already trust) for root. Root using the files in your home folder
    would let anything running as you swap them: a known_hosts link aims root's writes at any file, a key link
    makes root log in with root's own key."""
    key, known = rep_root_files(job)
    try:
        kdata = Path(os.path.expanduser(job["key_file"])).read_bytes()
    except OSError as e:
        return False, f"Couldn't read the SSH key {job['key_file']}: {e.strerror or e}"
    subprocess.run(["sudo", "-n", "install", "-d", "-m", "700", str(ROOT_REP_DIR)], capture_output=True)
    ok, err = _sudo_install_bytes(kdata, key, 0o600)
    if not ok:
        return False, f"Couldn't give root its copy of the SSH key: {err}"
    try:
        hosts = (HOME / ".ssh" / "known_hosts").read_bytes()
    except OSError:
        hosts = b""
    ok, err = _sudo_install_bytes(hosts, known, 0o600)
    return ok, "" if ok else f"Couldn't give root its copy of known_hosts: {err}"


# a host: a name, an IPv4 address or an IPv6 one (fe80::1%eth0, [fe80::1]); a user: a login name
REP_HOST_RE = re.compile(r"[A-Za-z0-9_:\[][A-Za-z0-9._:%\[\]-]*")
REP_USER_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]*")
SAFE_NAME_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")
SAFE_ID_RE = re.compile(r"(?!\.\.?$)[A-Za-z0-9_.-]+")    # (Backrest's own plan ids: also starting with . or -)


def root_job_problem(job) -> str | None:
    """No line break or control character ANYWHERE in a job root's files are written from (nested lists and dicts
    too: merged plans, destinations, pre-steps, environment): one would end a comment or a line early and add a line
    of its own — run as root. Your settings file is yours: anything running as you could change it."""
    def walk(v, where: str) -> str | None:
        if isinstance(v, dict):
            for k, x in v.items():
                bad = walk(str(k), f"{where} key") or walk(x, f"{where}.{k}")
                if bad:
                    return bad
        elif isinstance(v, (list, tuple)):
            for i, x in enumerate(v):
                bad = walk(x, f"{where}[{i}]")
                if bad:
                    return bad
        elif isinstance(v, str) and re.search(r"[\x00-\x1f\x7f]", v):
            return f"{where.lstrip('.')} has a line break or a control character"
        return None
    return walk(job, "")


def root_text_problem(**fields) -> str | None:
    """A value from your settings that root's script or unit is written from: no line break, control character or
    shell character that could add a line or a command of its own (your settings file is yours — anything running
    as you could change it)."""
    for k, v in fields.items():
        if re.search(r"[\x00-\x1f\x7f]", str(v or "")):
            return f"the {k} {v!r} has a line break or a control character"
        if re.search(r"[$`\"\\]", str(v or "")):
            return f"the {k} {v!r} has a character root's script can't take ($ ` \" \\)"
    return None


REP_SHELL_SPECIAL = re.compile(r"[\s;&|<>()*?\[\]{}!#'\"`$\\]")


def rep_name_chars_problem(v: str) -> str | None:
    if not v:
        return "is empty"
    if REP_SHELL_SPECIAL.search(v):
        return "can't have spaces, quotes or any of ; & | < > ( ) * ? [ ] { } ! # $ ` \\"
    if v.startswith(("-", "~")):
        return "can't start with - or ~"
    return None


def rep_names_problem(job: dict) -> str | None:
    """Everything root's replication script and unit are built from, checked before they're written."""
    if job.get("fs") not in ("zfs", "btrfs"):
        return f"the kind {job.get('fs')!r} isn't zfs or btrfs"
    bad = root_job_problem(job)
    if bad:
        return bad
    if not REP_HOST_RE.fullmatch(str(job.get("host", ""))):
        return f"the host name {job.get('host')!r} can only have letters, digits and . _ - : % [ ]"
    if job.get("user") and not REP_USER_RE.fullmatch(str(job["user"])):
        return f"the user name {job.get('user')!r} can only have letters, digits and . _ -"
    if not SAFE_NAME_RE.fullmatch(str(job.get("name", ""))):
        return f"the name {job.get('name')!r} can only have letters, digits and . _ -"
    # (both go into commands the OTHER computer's shell runs — zfs list … $DST: nothing that shell treats specially —
    # ; & | < > ( ) * ? [ ] { } ! # ' spaces — could run commands there. Btrfs's @home and letters like ü are fine)
    for what, v in (("what to replicate", job.get("source")), ("where to", job.get("target"))):
        if v is None:
            continue
        why = rep_name_chars_problem(str(v))
        if why:
            return f"{what} {str(v)[:60]!r} {why}"
    return root_text_problem(source=job.get("source"), target=job.get("target"), schedule=job.get("schedule"))


def install_replication(job: dict) -> tuple[bool, str]:
    bad = rep_names_problem(job)
    if bad:
        return False, (f"Replication '{job.get('name')}' not written: {bad}. Its old script keeps running as it was; "
                       "to change it, remove the replication and add it again (🏠 Own Servers & Replication).")
    base = rep_unit_base(job)
    script = ROOT_LIB_DIR / f"{base}.sh"
    ok, err = install_rep_root_files(job)
    if not ok:
        return False, err
    install_outbox()   # its alerts are sent on by your backupmanager (📮 outbox)
    steps = [(rep_script(job), script, "0700"),
             (f"[Unit]\nDescription=backupmanager: replicate {job['source']} to {job['host']}\n"
              "After=network-online.target\nWants=network-online.target\n\n"
              f"[Service]\nType=oneshot\nNice=10\nIOSchedulingClass=idle\nExecStart=/bin/bash {script}\n",
              Path(f"/etc/systemd/system/{base}.service"), "0644")]
    if job.get("schedule") and job["schedule"] != "manual":
        steps.append((f"[Unit]\nDescription=Schedule for {base}\n\n[Timer]\nOnCalendar={oncal_days_out(job['schedule'])}\n"
                      "Persistent=true\nRandomizedDelaySec=2m\n\n[Install]\nWantedBy=timers.target\n",
                      Path(f"/etc/systemd/system/{base}.timer"), "0644"))
    for content, dest, mode in steps:
        ok, err = _sudo_install_file(content, dest, mode)
        if not ok:
            return False, f"Could not install {dest}: {err}"
    subprocess.run(["sudo", "-n", "systemctl", "daemon-reload"], capture_output=True)
    if len(steps) == 3:
        r = root_systemctl("enable", "--now", f"{base}.timer")
        if r.returncode != 0:
            return False, f"Installed, but enabling {base}.timer failed: {(r.stderr or r.stdout).strip()}"
        return True, f"Scheduled: {job['schedule']} ({base}.timer)."
    return True, f"Installed — runs only when you start it ({base}.service)."


def remove_replication(job: dict, renamed_to: str = "") -> None:
    """Take its timer, script and notes away. renamed_to: it goes on under that name, and its lists of what it sent too
    (without them, what is there already would never be thinned)."""
    base = rep_unit_base(job)
    root_systemctl("disable", "--now", f"{base}.timer")
    if job.get("fs") == "zfs" and not rep_names_problem(job):
        # its hold on its last base: let go, or that snapshot would never be pruned (the snapshots themselves stay
        # — another replication's runs, or yours, prune them)
        tag, src = shlex.quote(f"{REP_PREFIX}-job-{job['name']}"), shlex.quote(job["source"])
        subprocess.run(["sudo", "-n", "sh", "-c", f"zfs list -H -t snapshot -o name -d 1 {src} | grep '@{REP_PREFIX}-' | "
                        f"while LC_ALL=C read -r s; do zfs release {tag} \"$s\" 2>/dev/null; done"], capture_output=True)
    if job.get("fs") == "btrfs" and not rep_names_problem(job):   # (its own list of what it sent)
        src = job["source"].rstrip("/")
        for snapdir in (os.path.join(os.path.dirname(src), f".{REP_PREFIX}-{os.path.basename(src)}"),
                        os.path.join(src, f".{REP_PREFIX}")):      # (inside it: a disk mounted at its own folder)
            for lst in (".sent-ok-", ".sent-there-", ".sending-"):
                f = os.path.join(snapdir, lst + job["name"])
                subprocess.run(["sudo", "-n", "mv", "-f", "--", f, os.path.join(snapdir, lst + renamed_to)] if renamed_to
                               else ["sudo", "-n", "rm", "-f", "--", f], capture_output=True)
    subprocess.run(["sudo", "-n", "rm", "-f", f"/etc/systemd/system/{base}.timer",
                    f"/etc/systemd/system/{base}.service", str(ROOT_LIB_DIR / f"{base}.sh"),
                    *map(str, rep_root_files(job))], capture_output=True)
    subprocess.run(["sudo", "-n", "systemctl", "daemon-reload"], capture_output=True)



