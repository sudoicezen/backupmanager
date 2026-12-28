#!/usr/bin/env bash
# backupmanager — checks that need root, on THROW-AWAY file-backed disks only.
#   sudo bash tools/root-checks.sh            (from the project folder; paste the output back)
# What it does: makes two small ZFS pools and two Btrfs filesystems inside files in a temporary folder, runs the
# app's own generated scripts (replication, snapshot rotation) against them, prints PASS / FAIL per check, and
# removes everything again. It never touches a real disk or pool: pools are made from files it creates, and it
# refuses to start if a pool with its test names already exists.
set -uo pipefail
[[ $EUID -eq 0 ]] || { echo "Run it with sudo: sudo bash $0"; exit 1; }
REPO=$(cd "$(dirname "$0")/.." && pwd)
PY="$REPO/.venv-tests/bin/python"
[[ -x "$PY" ]] || { echo "Needs the project's test environment first (as your user): python3 -m venv .venv-tests && .venv-tests/bin/pip install -r tests/requirements.txt"; exit 1; }
WORK=$(mktemp -d /var/tmp/bm-rootcheck.XXXXXX)
P1=bmchk_src P2=bmchk_dst
LOOPS=()
PASS=0 FAIL=0
ok()   { echo "PASS  $*"; PASS=$((PASS + 1)); }
bad()  { echo "FAIL  $*"; FAIL=$((FAIL + 1)); }
note() { echo "      $*"; }
cleanup() {
    for p in "$P1" "$P2"; do zpool list -H "$p" >/dev/null 2>&1 && zpool destroy -f "$p"; done
    for m in "$WORK/b1" "$WORK/b2" "$WORK/bfs"; do mountpoint -q "$m" 2>/dev/null && umount "$m"; done
    for l in "${LOOPS[@]}"; do losetup -d "$l" 2>/dev/null; done
    rmdir /bmchk-plan 2>/dev/null || true   # (the plan check's empty container-path folder)
    rm -rf "$WORK"
}
trap cleanup EXIT

echo "=== backupmanager root checks — $(date) ==="
echo "kernel $(uname -r) · $(zfs version 2>/dev/null | head -n 1 || echo 'zfs: not installed') · $(btrfs --version 2>/dev/null || echo 'btrfs: not installed')"
for p in "$P1" "$P2"; do
    zpool list -H "$p" >/dev/null 2>&1 && { echo "A pool called $p exists already — not touching it. Stopped."; trap - EXIT; rm -rf "$WORK"; exit 1; }
done

# the app's own generated scripts (HOME points into the throw-away folder: nothing of yours is read or written)
gen() {   # gen KIND JSON → script text on stdout
    HOME="$WORK/home" "$PY" - "$REPO/backupmanager.py" "$1" "$2" <<'PYEOF'
import importlib.util, json, os, sys
os.makedirs(os.environ["HOME"], exist_ok=True)
spec = importlib.util.spec_from_file_location("bm", sys.argv[1])
bm = importlib.util.module_from_spec(spec)
sys.argv = [sys.argv[0], sys.argv[2], sys.argv[3]]
spec.loader.exec_module(bm)
job = json.loads(sys.argv[2])
print(bm.rep_script(job, "root") if sys.argv[1] == "rep" else bm._snapshot_script(job))
PYEOF
}
no_outbox() {   # (their alerts go to a folder inside the throw-away one — never the real outbox)
    sed -e "s|/var/lib/backupmanager|$WORK/varlib|g"
}
local_remote() {   # the replication script talks to "the other machine" over ssh — here: this machine, no ssh
    sed -e 's|^R=(.*)$|R=(bash -c)|' -e 's|^SNAP_MADE=""$|bm_outbox() { echo "ALERT: $1 — $3"; }\nSNAP_MADE=""|' \
        -e "s|/var/lib/backupmanager|$WORK/varlib|g"
}

if command -v zpool >/dev/null 2>&1; then
    echo; echo "--- ZFS ---"
    truncate -s 256M "$WORK/z1" "$WORK/z2"
    if zpool create -f -o ashift=12 -m none "$P1" "$WORK/z1" && zpool create -f -o ashift=12 -m none "$P2" "$WORK/z2"; then
        ok "test pools made from files ($P1, $P2)"
        zfs create -o mountpoint="$WORK/zsrc" "$P1/data" && zfs create -o mountpoint=none "$P2/rep"
        echo one > "$WORK/zsrc/a.txt"
        # 1. replication: the real generated script, full then incremental
        REP=$(gen rep "{\"name\": \"chk\", \"fs\": \"zfs\", \"source\": \"$P1/data\", \"host\": \"localhost\", \"user\": \"root\", \"target\": \"$P2/rep/data\", \"keep\": 7, \"schedule\": \"hourly\"}" | local_remote)
        printf '%s\n' "$REP" > "$WORK/rep.sh"
        if bash -n "$WORK/rep.sh"; then ok "replication script: bash -n"; else bad "replication script: bash -n"; fi
        bash "$WORK/rep.sh" > "$WORK/r1.log" 2>&1 && grep -q "first run" "$WORK/r1.log" && ok "replication: first run (full send)" || { bad "replication: first run"; tail -n 5 "$WORK/r1.log" | sed 's/^/      /'; }
        sleep 1; echo two > "$WORK/zsrc/b.txt"
        bash "$WORK/rep.sh" > "$WORK/r2.log" 2>&1 && grep -q "incremental" "$WORK/r2.log" && ok "replication: second run (incremental)" || { bad "replication: second run"; tail -n 5 "$WORK/r2.log" | sed 's/^/      /'; }
        sleep 1; bash "$WORK/rep.sh" > "$WORK/r3.log" 2>&1
        N=$(zfs list -H -t snapshot -o name -d 1 "$P2/rep/data" | grep -c bmrep-)
        note "the copy has $N replication snapshot(s)"
        # 2. a rollback here: the script must refuse with the exact advice — never remove the copy
        FIRST=$(zfs list -H -t snapshot -o name -s creation -d 1 "$P1/data" | grep bmrep- | head -n 1)
        # (by hand, as the changelog says: the replication's hold on a newer snapshot is let go first — or ZFS
        # refuses with "dataset is busy"; the app's own Roll back does this itself)
        for s in $(zfs list -H -t snapshot -o name -d 1 "$P1/data" | grep "@bmrep-"); do
            [ "$s" = "$FIRST" ] || for t in $(zfs holds -H "$s" | cut -f2 | grep '^bmrep-job-'); do zfs release "$t" "$s"; done
        done
        zfs rollback -r "$FIRST" && note "rolled $P1/data back to ${FIRST#*@} (newer snapshots there are gone)"
        sleep 1; bash "$WORK/rep.sh" > "$WORK/r4.log" 2>&1
        if grep -q "newer than this side" "$WORK/r4.log"; then
            ok "replication after a rollback: refuses, with the rollback advice"
            ADV=$(grep -o "zfs rollback -r [^ ]*" "$WORK/r4.log" | head -n 1)
            note "advice: $ADV"
            $ADV && ok "the advised rollback runs on the copy" || bad "the advised rollback: $ADV"
            sleep 1; bash "$WORK/rep.sh" > "$WORK/r5.log" 2>&1 && grep -q incremental "$WORK/r5.log" \
                && ok "replication carries on (incremental) after the advised rollback" \
                || { bad "replication after the advised rollback"; tail -n 5 "$WORK/r5.log" | sed 's/^/      /'; }
        else
            bad "replication after a rollback — expected the refusal with advice; got:"; tail -n 5 "$WORK/r4.log" | sed 's/^/      /'
        fi
        zfs list -H "$P2/rep/data" >/dev/null 2>&1 && ok "the copy is still there" || bad "the copy is gone"
        # 2b. a snapshot taken ON the copy (its own schedule, by hand): never destroyed behind your back
        zfs snapshot "$P2/rep/data@mine-onthecopy"
        sleep 1; bash "$WORK/rep.sh" > "$WORK/r6.log" 2>&1
        grep -q "taken there after the last replication" "$WORK/r6.log" && ok "a snapshot taken on the copy: refuses, says why" \
            || { bad "a snapshot taken on the copy — expected the refusal; got:"; tail -n 4 "$WORK/r6.log" | sed 's/^/      /'; }
        zfs list -H "$P2/rep/data@mine-onthecopy" >/dev/null 2>&1 && ok "the copy's own snapshot is still there" || bad "the copy's own snapshot was destroyed"
        zfs destroy "$P2/rep/data@mine-onthecopy"
        # 2c. -i: other snapshots here don't go across (they'd pile up there, never pruned)
        zfs snapshot "$P1/data@hourly-between"; sleep 1; echo three > "$WORK/zsrc/c.txt"
        bash "$WORK/rep.sh" > "$WORK/r7.log" 2>&1 && grep -q incremental "$WORK/r7.log" && ok "replication carries on after the copy's snapshot is removed" \
            || { bad "replication after removing the copy's snapshot"; tail -n 4 "$WORK/r7.log" | sed 's/^/      /'; }
        zfs list -H "$P2/rep/data@hourly-between" >/dev/null 2>&1 && bad "another snapshot went across (-I)" || ok "only replication snapshots go across"
        # 2e. a transfer cut off midway: the next run resumes it (no full resend)
        head -c 20000000 /dev/urandom > "$WORK/zsrc/big.bin"
        BASE=$(zfs list -H -t snapshot -o name -s creation -d 1 "$P2/rep/data" | grep bmrep- | tail -n 1 | sed 's|.*@||')
        zfs snapshot "$P1/data@bmrep-29990101-000000"
        zfs send -c -i "$P1/data@$BASE" "$P1/data@bmrep-29990101-000000" 2>/dev/null | head -c 300000 | \
            zfs receive -s -u "$P2/rep/data" >/dev/null 2>&1
        T=$(zfs get -H -o value receive_resume_token "$P2/rep/data")
        if [[ -n "$T" && "$T" != - ]]; then
            sleep 1; bash "$WORK/rep.sh" > "$WORK/r8.log" 2>&1
            grep -q "resumed and finished" "$WORK/r8.log" && ok "a transfer cut off midway is resumed" \
                || { bad "resuming a cut-off transfer"; tail -n 5 "$WORK/r8.log" | sed 's/^/      /'; }
            zfs list -H "$P2/rep/data@bmrep-29990101-000000" >/dev/null 2>&1 && ok "the resumed snapshot arrived whole" || bad "the resumed snapshot isn't there"
        else
            note "(couldn't make a cut-off transfer here: resume check skipped)"
        fi
        # 2f. the snapshots here deleted (by hand, another tool): the bookmark carries the copy on
        for s in $(zfs list -H -t snapshot -o name -d 1 "$P1/data" | grep "@bmrep-"); do   # (by hand: its holds first)
            for t in $(zfs holds -H "$s" | cut -f2); do zfs release "$t" "$s"; done; zfs destroy "$s"; done
        zfs list -H -t bookmark -o name -d 1 "$P1/data" | grep -q "#bmrep-" && ok "bookmarks kept after each run" || bad "no bookmarks here"
        sleep 1; echo four > "$WORK/zsrc/d.txt"
        bash "$WORK/rep.sh" > "$WORK/r9.log" 2>&1 && grep -q "from the bookmark" "$WORK/r9.log" \
            && ok "snapshots here deleted: carries on from the bookmark (no full resend)" \
            || { bad "carrying on from a bookmark"; tail -n 5 "$WORK/r9.log" | sed 's/^/      /'; }
        # 2g. protected history: every snapshot held there, nothing pruned there
        REPP=$(gen rep "{\"name\": \"chkp\", \"fs\": \"zfs\", \"source\": \"$P1/data\", \"host\": \"localhost\", \"user\": \"root\", \"target\": \"$P2/rep/prot\", \"keep\": 2, \"schedule\": \"hourly\", \"protect\": true}" | local_remote)
        printf '%s\n' "$REPP" > "$WORK/repp.sh"
        for i in 1 2 3; do sleep 1.2; bash "$WORK/repp.sh" > "$WORK/p$i.log" 2>&1 || { bad "protected: run $i"; tail -n 4 "$WORK/p$i.log" | sed 's/^/      /'; }; done
        NP=$(zfs list -H -t snapshot -o name -d 1 "$P2/rep/prot" 2>/dev/null | grep -c bmrep-)
        NH=$(for s in $(zfs list -H -t snapshot -o name -d 1 "$P2/rep/prot" 2>/dev/null); do zfs holds -H "$s"; done | grep -c bm-keep)
        [[ "$NP" == 3 && "$NH" == 3 ]] && ok "protected history: all 3 snapshots kept there, each held" || bad "protected history: $NP snapshot(s), $NH held (wanted 3 and 3)"
        for s in $(zfs list -H -t snapshot -o name -d 1 "$P2/rep/prot" 2>/dev/null); do zfs release bm-keep "$s" 2>/dev/null; done
        # 2h. two replications of the same dataset (two copies elsewhere): one pruning hard never takes the other's
        # base — each holds its own last one here
        mk2() { gen rep "{\"name\": \"$1\", \"fs\": \"zfs\", \"source\": \"$P1/data\", \"host\": \"localhost\", \"user\": \"root\", \"target\": \"$P2/rep/$1\", \"keep\": 1, \"schedule\": \"hourly\"}" | local_remote > "$WORK/$1.sh"; }
        mk2 twoa; mk2 twob
        sleep 1.2; bash "$WORK/twob.sh" > "$WORK/tb1.log" 2>&1 || { bad "two jobs: B's first run"; tail -n 4 "$WORK/tb1.log" | sed 's/^/      /'; }
        for i in 1 2 3; do sleep 1.2; echo "a$i" > "$WORK/zsrc/two.txt"; bash "$WORK/twoa.sh" > "$WORK/ta$i.log" 2>&1 || { bad "two jobs: A's run $i"; tail -n 4 "$WORK/ta$i.log" | sed 's/^/      /'; }; done
        sleep 1.2; echo b2 > "$WORK/zsrc/two.txt"
        bash "$WORK/twob.sh" > "$WORK/tb2.log" 2>&1 && grep -q "incremental" "$WORK/tb2.log" \
            && ok "two replications of one dataset: the other's base survives, it carries on incrementally" \
            || { bad "two replications of one dataset: B lost its base"; tail -n 4 "$WORK/tb2.log" | sed 's/^/      /'; }
        NHELD=$(for s in $(zfs list -H -t snapshot -o name -d 1 "$P1/data" | grep "@bmrep-"); do zfs holds -H "$s"; done | grep -c "bmrep-job-two")
        [[ "$NHELD" == 2 ]] && ok "each job holds just its own last base here (2 holds)" || bad "holds here: $NHELD (wanted 2)"
        # 2i. the same two jobs, started in the same second: both go through (they wanted the same snapshot name)
        BADP=0
        for i in 1 2 3 4 5; do
            sleep 1.1; echo "p$i" > "$WORK/zsrc/two.txt"
            bash "$WORK/twoa.sh" > "$WORK/pa.log" 2>&1 & PA=$!
            bash "$WORK/twob.sh" > "$WORK/pb.log" 2>&1 & PB=$!
            wait $PA || { BADP=$((BADP + 1)); tail -n 3 "$WORK/pa.log" | sed 's/^/      /'; }
            wait $PB || { BADP=$((BADP + 1)); tail -n 3 "$WORK/pb.log" | sed 's/^/      /'; }
        done
        [[ $BADP == 0 ]] && ok "two replications of one dataset in the same second: both go through (5 pairs)" || bad "two replications in the same second: $BADP of 10 failed"
        # 2j. the connection drops when the snapshot has just arrived whole: the run counts as failed, the next one carries on
        # (LOST: that one answer; DOWN: nothing gets through any more until the file is gone)
        printf '%s\n' '#!/bin/bash' "W=$WORK" '[ -e "$W/DOWN" ] && exit 255' \
            'case "$1" in *"zfs receive -s"*) bash -c "$1"; RC=$?; [ -e "$W/CUT" ] && { [ "$(cat "$W/CUT")" = down ] && touch "$W/DOWN"; rm -f "$W/CUT"; exit 255; }; exit $RC ;; esac' \
            'exec bash -c "$1"' > "$WORK/lossy"; chmod +x "$WORK/lossy"
        sed -i "s|^R=(bash -c)|R=($WORK/lossy)|" "$WORK/twob.sh"
        for HOW in lost down; do
            sleep 1.1; echo "cut $HOW" > "$WORK/zsrc/two.txt"; echo "$HOW" > "$WORK/CUT"
            bash "$WORK/twob.sh" > "$WORK/c1.log" 2>&1 && bad "a connection lost at the end ($HOW): not said"
            rm -f "$WORK/DOWN"
            # (meanwhile the other job runs and clears old snapshots here)
            for i in 1 2 3; do sleep 1.1; echo "$HOW $i" > "$WORK/zsrc/two.txt"; bash "$WORK/twoa.sh" > "$WORK/c2.log" 2>&1 || bad "the other job meanwhile ($HOW)"; done
            sleep 1.1
            if bash "$WORK/twob.sh" > "$WORK/c3.log" 2>&1 && grep -q incremental "$WORK/c3.log"; then
                ok "a connection lost just after everything arrived ($HOW): the next run carries on by itself"
            else
                bad "a connection lost just after everything arrived ($HOW): the next run fails"; tail -n 4 "$WORK/c3.log" | sed 's/^/      /'
            fi
        done
        # 2d. an encrypted dataset: sent raw — the copy stays encrypted, no key there
        head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n' > "$WORK/key"
        if zfs create -o encryption=on -o keyformat=hex -o keylocation="file://$WORK/key" -o mountpoint="$WORK/zsec" "$P1/sec" 2>/dev/null; then
            echo secret > "$WORK/zsec/s.txt"
            REPE=$(gen rep "{\"name\": \"chke\", \"fs\": \"zfs\", \"source\": \"$P1/sec\", \"host\": \"localhost\", \"user\": \"root\", \"target\": \"$P2/rep/sec\", \"keep\": 7, \"schedule\": \"hourly\"}" | local_remote)
            printf '%s\n' "$REPE" > "$WORK/repe.sh"
            bash "$WORK/repe.sh" > "$WORK/e1.log" 2>&1 && grep -q "sent as it is" "$WORK/e1.log" && ok "encrypted: first run sent raw" \
                || { bad "encrypted: first run"; tail -n 4 "$WORK/e1.log" | sed 's/^/      /'; }
            [[ "$(zfs get -H -o value encryptionroot "$P2/rep/sec" 2>/dev/null)" == "$P2/rep/sec" && \
               "$(zfs get -H -o value keystatus "$P2/rep/sec" 2>/dev/null)" == unavailable ]] \
                && ok "encrypted: the copy is still encrypted, no key loaded there" || bad "encrypted: the copy isn't a raw (still encrypted) copy"
            sleep 1; echo more > "$WORK/zsec/t.txt"
            bash "$WORK/repe.sh" > "$WORK/e2.log" 2>&1 && grep -q incremental "$WORK/e2.log" && ok "encrypted: second run (incremental, raw)" \
                || { bad "encrypted: second run"; tail -n 4 "$WORK/e2.log" | sed 's/^/      /'; }
        else
            note "(encryption not available here: raw-send check skipped)"
        fi
        # 3. snapshot rotation: keep 3; manual snapshots and other jobs' never touched
        zfs snapshot "$P1/data@manual-keepme"; zfs snapshot "$P1/data@auto-other-20200101-000000"
        SNAP=$(gen snap "{\"name\": \"chk\", \"fs\": \"zfs\", \"target\": \"$P1/data\", \"keep\": 3, \"schedule\": \"hourly\"}" | no_outbox)
        printf '%s\n' "$SNAP" > "$WORK/snap.sh"
        bash -n "$WORK/snap.sh" && ok "snapshot script: bash -n" || bad "snapshot script: bash -n"
        for i in 1 2 3 4 5; do bash "$WORK/snap.sh" > "$WORK/s$i.log" 2>&1; sleep 1.2; done
        A=$(zfs list -H -t snapshot -o name -d 1 "$P1/data" | grep -c "@auto-chk-")
        [[ "$A" == 3 ]] && ok "snapshot rotation keeps 3" || { bad "snapshot rotation kept $A (wanted 3)"; tail -n 4 "$WORK/s5.log" | sed 's/^/      /'; }
        zfs list -H "$P1/data@manual-keepme" >/dev/null 2>&1 && ok "a manual snapshot is never rotated" || bad "a manual snapshot was deleted"
        zfs list -H "$P1/data@auto-other-20200101-000000" >/dev/null 2>&1 && ok "another job's snapshot is never rotated" || bad "another job's snapshot was deleted"
        # 4. export / import and the path the app reads disks with
        zpool status -P "$P1" | grep -q "$WORK/z1" && ok "zpool status -P shows full device paths" || bad "zpool status -P"
        zpool export "$P2" && zpool import -d "$WORK" "$P2" >/dev/null 2>&1 && ok "export + import -d (the 'stable names' switch)" || bad "export / import -d"
    else
        bad "couldn't make the test pools"
    fi
else
    echo; echo "--- ZFS: not installed — skipped ---"
fi

if command -v mkfs.btrfs >/dev/null 2>&1; then
    echo; echo "--- Btrfs ---"
    truncate -s 300M "$WORK/b1.img" "$WORK/b2.img"
    L1=$(losetup -f --show "$WORK/b1.img") && LOOPS+=("$L1"); L2=$(losetup -f --show "$WORK/b2.img") && LOOPS+=("$L2")
    mkdir -p "$WORK/b1" "$WORK/b2"
    if mkfs.btrfs -q -f "$L1" && mkfs.btrfs -q -f "$L2" && mount "$L1" "$WORK/b1" && mount "$L2" "$WORK/b2"; then
        ok "test Btrfs filesystems made from files"
        btrfs subvolume create "$WORK/b1/data" >/dev/null && echo one > "$WORK/b1/data/a.txt"
        mkdir -p "$WORK/b2/rep"
        REP=$(gen rep "{\"name\": \"bchk\", \"fs\": \"btrfs\", \"source\": \"$WORK/b1/data\", \"host\": \"localhost\", \"user\": \"root\", \"target\": \"$WORK/b2/rep\", \"keep\": 7, \"schedule\": \"hourly\"}" | local_remote)
        printf '%s\n' "$REP" > "$WORK/brep.sh"
        bash -n "$WORK/brep.sh" && ok "Btrfs replication script: bash -n" || bad "Btrfs replication script: bash -n"
        bash "$WORK/brep.sh" > "$WORK/br1.log" 2>&1 && ok "Btrfs replication: first run" || { bad "Btrfs replication: first run"; tail -n 6 "$WORK/br1.log" | sed 's/^/      /'; }
        sleep 1.2; echo two > "$WORK/b1/data/b.txt"
        bash "$WORK/brep.sh" > "$WORK/br2.log" 2>&1 && ok "Btrfs replication: second run" || { bad "Btrfs replication: second run"; tail -n 6 "$WORK/br2.log" | sed 's/^/      /'; }
        N=$(ls "$WORK/b2/rep" 2>/dev/null | grep -c bmrep- || true)
        [[ "$N" -ge 1 ]] && ok "Btrfs copy received ($N snapshot(s) there)" || bad "nothing received on the Btrfs copy"
        F=$(ls -d "$WORK"/b2/rep/bmrep-* 2>/dev/null | tail -n 1)
        [[ -n "$F" && -f "$F/b.txt" ]] && ok "the newest received snapshot has the new file" || bad "the newest received snapshot misses the new file"
        # two replications of the same subvolume: one pruning hard never takes the other's base
        mkdir -p "$WORK/b2/twoa" "$WORK/b2/twob"
        for j in twoa twob; do gen rep "{\"name\": \"$j\", \"fs\": \"btrfs\", \"source\": \"$WORK/b1/data\", \"host\": \"localhost\", \"user\": \"root\", \"target\": \"$WORK/b2/$j\", \"keep\": 1, \"schedule\": \"hourly\"}" | local_remote > "$WORK/b$j.sh"; done
        sleep 1.2; bash "$WORK/btwob.sh" > "$WORK/btb1.log" 2>&1 || { bad "Btrfs two jobs: B's first run"; tail -n 4 "$WORK/btb1.log" | sed 's/^/      /'; }
        for i in 1 2 3; do sleep 1.2; echo "a$i" > "$WORK/b1/data/two.txt"; bash "$WORK/btwoa.sh" > "$WORK/bta$i.log" 2>&1 || bad "Btrfs two jobs: A's run $i"; done
        sleep 1.2; echo b2 > "$WORK/b1/data/two.txt"
        bash "$WORK/btwob.sh" > "$WORK/btb2.log" 2>&1 && grep -q "incremental" "$WORK/btb2.log" \
            && ok "Btrfs: two replications of one subvolume — the other's base survives, it carries on incrementally" \
            || { bad "Btrfs: two replications of one subvolume — B lost its base"; tail -n 4 "$WORK/btb2.log" | sed 's/^/      /'; }
    else
        bad "couldn't make / mount the test Btrfs filesystems"
    fi
else
    echo; echo "--- Btrfs: not installed — skipped ---"
fi

# --- Backrest plans at their container paths: a dataset NESTED in the folder is backed up with its files (a plain bind
# mount showed it as an empty folder — 2026.12.10.212) — the app's own plan script, a throw-away restic repository ---
if command -v zfs >/dev/null 2>&1 && command -v restic >/dev/null 2>&1 && zpool list -H "$P1" >/dev/null 2>&1; then
    echo; echo "--- Backrest plan: nested dataset inside a mapped folder ---"
    zfs create -o mountpoint="$WORK/plan" "$P1/plan" && zfs create "$P1/plan/nested"
    echo top > "$WORK/plan/top.txt"; echo inner > "$WORK/plan/nested/inner.txt"
    mkdir -p "$WORK/etc/backrest" "$WORK/repo"
    echo "test-only-pw" > "$WORK/etc/backrest/bmchk.pass"; chmod 600 "$WORK/etc/backrest/bmchk.pass"
    RESTIC_PASSWORD_FILE="$WORK/etc/backrest/bmchk.pass" restic init -r "$WORK/repo" >/dev/null 2>&1
    HOME="$WORK/home" "$PY" - "$REPO/backupmanager.py" "$WORK" <<'PYEOF'
import importlib.util, os, sys
os.makedirs(os.environ["HOME"], exist_ok=True)
spec = importlib.util.spec_from_file_location("bm", sys.argv[1]); bm = importlib.util.module_from_spec(spec)
work = sys.argv[2]
sys.argv = [sys.argv[0], "--bootstrapped"]; spec.loader.exec_module(bm)
job = {"name": "bmchk", "plan_id": "bmchk", "uri": f"{work}/repo", "env": {}, "rclone_conf": "",
       "paths": ["/bmchk-plan"], "maps": [{"host": f"{work}/plan", "snap": "/bmchk-plan"}], "tags": ["plan:bmchk"],
       "excludes": [], "iexcludes": [], "flags": [], "repo_flags": [], "retention": {}, "host": "bmchk", "webhook": ""}
open(f"{work}/plan.sh", "w").write(bm.br_script(job))
PYEOF
    sed -i -e "s|/etc/backupmanager|$WORK/etc|g" -e "s|/var/log/backupmanager|$WORK/log|g" \
           -e "s|/var/cache/backupmanager|$WORK/cache|g" -e "s|/var/lib/backupmanager|$WORK/varlib|g" "$WORK/plan.sh"
    chmod 700 "$WORK/plan.sh"   # (it starts itself again inside the private namespace — as installed, executable)
    bash "$WORK/plan.sh" > "$WORK/plan.log" 2>&1
    LS=$(RESTIC_PASSWORD_FILE="$WORK/etc/backrest/bmchk.pass" restic -r "$WORK/repo" ls latest 2>/dev/null)
    grep -qx "/bmchk-plan/top.txt" <<<"$LS" && ok "plan: the folder's own file is backed up (at the container path)" \
        || { bad "plan: top.txt missing"; sed 's/^/      /' "$WORK/plan.log" | tail -n 15; }
    grep -qx "/bmchk-plan/nested/inner.txt" <<<"$LS" && ok "plan: the NESTED dataset's file is backed up too" \
        || { bad "plan: the nested dataset was backed up empty"; sed 's/^/      /' "$WORK/plan.log" | tail -n 15; }
    [[ ! -e /bmchk-plan ]] || [[ -z "$(ls -A /bmchk-plan 2>/dev/null)" ]] && ok "plan: nothing shows at the container path outside the backup" \
        || bad "plan: the container path is still mounted outside the backup"
    # 📸 the same plan from a snapshot (2026.12.10.213) — at its container path, and switched to its real folders
    for MODE in maps real; do
        HOME="$WORK/home" "$PY" - "$REPO/backupmanager.py" "$WORK" "$MODE" <<'PYEOF'
import importlib.util, os, sys
os.makedirs(os.environ["HOME"], exist_ok=True)
spec = importlib.util.spec_from_file_location("bm", sys.argv[1]); bm = importlib.util.module_from_spec(spec)
work, mode = sys.argv[2], sys.argv[3]
sys.argv = [sys.argv[0], "--bootstrapped"]; spec.loader.exec_module(bm)
job = {"name": "bmchk", "plan_id": "bmchk", "uri": f"{work}/repo", "env": {}, "rclone_conf": "",
       "paths": ["/bmchk-plan"], "maps": [{"host": f"{work}/plan", "snap": "/bmchk-plan"}], "tags": ["plan:bmchk"],
       "excludes": [], "iexcludes": [], "flags": [], "repo_flags": [], "retention": {}, "host": "bmchk", "webhook": "",
       "snap_view": True, "real_paths": mode == "real"}
open(f"{work}/plan.sh", "w").write(bm.br_script(job))
PYEOF
        sed -i -e "s|/etc/backupmanager|$WORK/etc|g" -e "s|/var/log/backupmanager|$WORK/log|g" \
               -e "s|/var/cache/backupmanager|$WORK/cache|g" -e "s|/var/lib/backupmanager|$WORK/varlib|g" "$WORK/plan.sh"
        chmod 700 "$WORK/plan.sh"
        echo "v-$MODE" > "$WORK/plan/nested/inner.txt"
        # (a pre-backup step paused something: its "start it again" runs when the script ends — 📸 on or not)
        rm -f "$WORK/resumed" "$WORK/aftered"; printf -- '-c bash touch %s/resumed\n' "$WORK" > "$WORK/etc/backrest/bmchk.resume"
        # (and an "after" action — e.g. sending a woken NAS back to sleep — runs at the END, not right after the snapshot)
        printf 'ls "%s/repo/config" >/dev/null 2>&1 && touch "%s/aftered"\n' "$WORK" "$WORK" > "$WORK/etc/backrest/bmchk.after"
        bash "$WORK/plan.sh" > "$WORK/plan.log" 2>&1
        # (left beside the passwords by an older version: moved to the plan's notes folder, and done from there)
        [[ ! -e "$WORK/etc/backrest/bmchk.resume" && ! -e "$WORK/etc/backrest/bmchk.after" ]] \
            && ok "plan from a snapshot ($MODE): notes an older version left beside the passwords were taken over" \
            || bad "plan from a snapshot ($MODE): old notes left beside the passwords"
        [[ -f "$WORK/aftered" ]] && ok "plan from a snapshot ($MODE): the steps' after action ran at the end" \
            || bad "plan from a snapshot ($MODE): the after action didn't run"
        [[ -f "$WORK/resumed" ]] && grep -q "started again now - the snapshot holds it" "$WORK/plan.log" \
            && ok "plan from a snapshot ($MODE): what a pre-backup step paused is started again right after the snapshot" \
            || { bad "plan from a snapshot ($MODE): the pre-backup steps' 'start again' didn't run"; tail -n 8 "$WORK/plan.log" | sed 's/^/      /'; }
        WANT=$([[ $MODE == maps ]] && echo /bmchk-plan || echo "$WORK/plan")
        grep -q "📸 Backing up from a snapshot" "$WORK/plan.log" && \
            [[ "$(RESTIC_PASSWORD_FILE="$WORK/etc/backrest/bmchk.pass" restic -r "$WORK/repo" dump latest "$WANT/nested/inner.txt" 2>/dev/null)" == "v-$MODE" ]] \
            && ok "plan from a snapshot ($MODE): nested dataset's file backed up at $WANT" \
            || { bad "plan from a snapshot ($MODE)"; sed 's/^/      /' "$WORK/plan.log" | tail -n 15; }
        [[ -z "$(zfs list -H -t snapshot -o name | grep -F '@bm-view-backrest-')" ]] && ok "plan from a snapshot ($MODE): no snapshot left" \
            || bad "plan from a snapshot ($MODE): snapshots left"
    done
    rmdir /bmchk-plan 2>/dev/null || true
    zfs destroy -r "$P1/plan"
else
    echo; echo "--- Backrest plan, nested dataset: skipped (needs zfs, restic and the test pool) ---"
fi

# --- Backing up from a snapshot (2026.12.10.213): every file from one moment, nested datasets included, the usual
# paths, nothing left behind — the app's own bash, on throw-away datasets three levels deep ---
if command -v zfs >/dev/null 2>&1 && zpool list -H "$P1" >/dev/null 2>&1; then
    echo; echo "--- Backing up from a snapshot (ZFS) ---"
    HOME="$WORK/home" "$PY" - "$REPO/backupmanager.py" "$WORK" <<'PYEOF'
import importlib.util, os, sys
os.makedirs(os.environ["HOME"], exist_ok=True)
spec = importlib.util.spec_from_file_location("bm", sys.argv[1]); bm = importlib.util.module_from_spec(spec)
work = sys.argv[2]
sys.argv = [sys.argv[0], "--bootstrapped"]; spec.loader.exec_module(bm)
open(f"{work}/view.sh", "w").write(bm.SNAPVIEW_BASH)
PYEOF
    zfs create -o mountpoint="$WORK/sv" "$P1/sv" && zfs create "$P1/sv/a" && zfs create "$P1/sv/a/b"
    echo before > "$WORK/sv/top.txt"; echo before > "$WORK/sv/a/mid.txt"; echo before > "$WORK/sv/a/b/deep.txt"
    VT=bm-view-chk
    (   . "$WORK/view.sh"
        bm_view_start "$VT" "$WORK/sv" || { echo "START-FAILED: $BM_VIEW_WHY" > "$WORK/view.out"; exit 1; }
        echo after > "$WORK/sv/top.txt"; echo after > "$WORK/sv/a/b/deep.txt"     # (changed while the backup runs)
        bm_view_run bash -c 'cat "$1/top.txt" "$1/a/mid.txt" "$1/a/b/deep.txt"' _ "$WORK/sv" > "$WORK/view.out" 2>&1
        echo "rc=$?" >> "$WORK/view.out"
        if command -v restic >/dev/null 2>&1; then
            echo test-only-pw > "$WORK/vpw"; RESTIC_PASSWORD_FILE="$WORK/vpw" restic init -r "$WORK/vrepo" >/dev/null 2>&1
            RESTIC_PASSWORD_FILE="$WORK/vpw" bm_view_run restic -r "$WORK/vrepo" backup "$WORK/sv" >/dev/null 2>&1
            RESTIC_PASSWORD_FILE="$WORK/vpw" restic -r "$WORK/vrepo" ls latest > "$WORK/vls" 2>/dev/null
            RESTIC_PASSWORD_FILE="$WORK/vpw" restic -r "$WORK/vrepo" dump latest "$WORK/sv/a/b/deep.txt" > "$WORK/vdeep" 2>/dev/null
        fi
        bm_view_end
    )
    grep -q "START-FAILED" "$WORK/view.out" 2>/dev/null && { bad "snapshot view: couldn't start"; sed 's/^/      /' "$WORK/view.out"; }
    [[ "$(head -n 3 "$WORK/view.out")" == $'before\nbefore\nbefore' ]] && ok "the backup sees every file as it was at the snapshot (changes made meanwhile aren't in it)" \
        || { bad "snapshot view: wrong content"; sed 's/^/      /' "$WORK/view.out"; }
    if [[ -f "$WORK/vls" ]]; then
        grep -qx "$WORK/sv/a/b/deep.txt" "$WORK/vls" && ok "restic records the usual paths, the nested datasets' files included" \
            || { bad "restic paths / nested files"; sed 's/^/      /' "$WORK/vls" | head; }
        [[ "$(cat "$WORK/vdeep")" == before ]] && ok "restored content is the snapshot's" || bad "restored content: $(cat "$WORK/vdeep")"
    fi
    [[ "$(cat "$WORK/sv/a/b/deep.txt")" == after ]] && ok "the live files are untouched" || bad "live files changed"
    [[ -z "$(zfs list -H -t snapshot -o name 2>/dev/null | grep -F "@$VT-")" ]] && ok "no snapshot is left behind" \
        || bad "snapshots left: $(zfs list -H -t snapshot -o name | grep -F "@$VT-" | tr '\n' ' ')"
    # the guard: a view that wasn't set up (no snapshot list) never runs the backup on the live files
    R=$( . "$WORK/view.sh"; BM_VIEW_TAG=""; BM_VIEW_LIST=""; bm_view_run echo RAN-ON-LIVE 2>&1; echo "rc=$?" )
    [[ "$R" != *RAN-ON-LIVE* && "$R" == *rc=97* ]] && ok "a view that wasn't set up runs nothing (exit 97)" || bad "ran without a view: $R"
    # a run killed half-way leaves its snapshot: the next run removes it first
    (   . "$WORK/view.sh"; bm_view_start "$VT" "$WORK/sv" >/dev/null; kill -9 $BASHPID )
    [[ -n "$(zfs list -H -t snapshot -o name | grep -F "@$VT-")" ]] && note "(a killed run left its snapshot, as expected)"
    (   . "$WORK/view.sh"; bm_view_start "$VT" "$WORK/sv" >/dev/null 2>&1; N=$(zfs list -H -t snapshot -o name | grep -cF "@$VT-"); bm_view_end; echo "$N" > "$WORK/vn" )
    [[ "$(cat "$WORK/vn")" == 3 ]] && ok "a killed run's leftover is removed by the next run (only its own 3 snapshots then)" \
        || bad "leftovers: $(cat "$WORK/vn") snapshots during the next run (want 3)"
    [[ -z "$(zfs list -H -t snapshot -o name | grep -F "@$VT-")" ]] || bad "snapshots left after the second run"
    # (review of .213) a folder INSIDE a dataset mounted above it, with the repository on that same dataset next to
    # the folder: only the folder is shown from the snapshot — the repository stays writable, the backup works
    if command -v restic >/dev/null 2>&1; then
        zfs create -o mountpoint="$WORK/up" "$P1/up"; mkdir -p "$WORK/up/folder"; echo one > "$WORK/up/folder/f.txt"
        echo test-only-pw > "$WORK/upw"; RESTIC_PASSWORD_FILE="$WORK/upw" restic init -r "$WORK/up/repo" >/dev/null 2>&1
        (   . "$WORK/view.sh"
            bm_view_start "$VT" "$WORK/up/folder" || { echo "START-FAILED $BM_VIEW_WHY"; exit 1; }
            echo two > "$WORK/up/folder/f.txt"
            RESTIC_PASSWORD_FILE="$WORK/upw" bm_view_run restic -r "$WORK/up/repo" backup "$WORK/up/folder" >/dev/null 2>&1
            echo "rc=$?"; bm_view_end ) > "$WORK/up.out" 2>&1
        [[ "$(RESTIC_PASSWORD_FILE="$WORK/upw" restic -r "$WORK/up/repo" dump latest "$WORK/up/folder/f.txt" 2>/dev/null)" == one ]] \
            && ok "a folder inside a bigger dataset: only the folder is from the snapshot, the repository next to it stays writable" \
            || { bad "folder inside a bigger dataset"; sed 's/^/      /' "$WORK/up.out"; }
        # (two folders of ONE dataset: its snapshot is mounted once, each folder shown from it)
        mkdir -p "$WORK/up/other"; echo uno > "$WORK/up/other/g.txt"
        (   . "$WORK/view.sh"
            bm_view_start "$VT" "$WORK/up/folder" "$WORK/up/other" || { echo "START-FAILED $BM_VIEW_WHY"; exit 1; }
            echo dos > "$WORK/up/other/g.txt"
            RESTIC_PASSWORD_FILE="$WORK/upw" bm_view_run restic -r "$WORK/up/repo" backup "$WORK/up/folder" "$WORK/up/other" >/dev/null 2>&1
            echo "rc=$?"; bm_view_end ) > "$WORK/up2.out" 2>&1
        [[ "$(RESTIC_PASSWORD_FILE="$WORK/upw" restic -r "$WORK/up/repo" dump latest "$WORK/up/other/g.txt" 2>/dev/null)" == uno ]] \
            && ok "two folders of one dataset: both shown from its one snapshot" \
            || { bad "two folders of one dataset"; sed 's/^/      /' "$WORK/up2.out"; }
        [[ -z "$(zfs list -H -t snapshot -o name | grep -F "@$VT-")" ]] || bad "two folders of one dataset: snapshot left"
        zfs destroy -r "$P1/up"
    fi
    # (review of .220 — it existed since .217) the folder a snapshot is laid over, swapped for a link to a root-only folder
    # BETWEEN the snapshot and the view: the view must refuse, never lay the snapshot over the other folder
    mkdir -p "$WORK/rootonly"; chmod 700 "$WORK/rootonly"; echo keep > "$WORK/rootonly/k.txt"
    zfs create -o mountpoint="$WORK/tg" "$P1/tg"; mkdir -p "$WORK/tg/folder"; echo mine > "$WORK/tg/folder/m.txt"
    (   . "$WORK/view.sh"
        _bm_view_start "$VT" "$WORK/tg/folder" || { echo "START-FAILED $BM_VIEW_WHY"; exit 1; }
        mv "$WORK/tg/folder" "$WORK/tg/folder.moved"; ln -s "$WORK/rootonly" "$WORK/tg/folder"   # (the swap)
        if _bm_view_hold; then echo "VIEW-MADE"; bm_view_run cat "$WORK/rootonly/k.txt"; else echo "REFUSED: $BM_VIEW_WHY"; fi
        bm_view_end ) > "$WORK/tg.out" 2>&1
    grep -q "^REFUSED: " "$WORK/tg.out" && ! grep -q "VIEW-MADE" "$WORK/tg.out" && [[ "$(cat "$WORK/rootonly/k.txt")" == keep ]] \
        && ok "📸: a folder swapped for a link between the snapshot and the view is refused (the view never lands on the other folder)" \
        || { bad "📸 target swap"; sed 's/^/      /' "$WORK/tg.out"; }
    [[ -z "$(zfs list -H -t snapshot -o name | grep -F "@$VT-")" ]] || bad "target swap: snapshot left"
    rm -f "$WORK/tg/folder"; zfs destroy -r "$P1/tg"
    # refused, never half-done: a folder not on ZFS, and another kind of disk mounted inside
    mkdir -p "$WORK/plainfs"
    R=$( . "$WORK/view.sh"; bm_view_start "$VT" "$WORK/plainfs" && echo ACCEPTED; echo "$BM_VIEW_WHY" )
    [[ "$R" != *ACCEPTED* && -n "$R" ]] && ok "refused: $R" || bad "a folder not on ZFS was accepted"
    # (2026.12.10.215) a plan with folders on ZFS AND elsewhere: the ZFS ones from the snapshot, the others read live
    echo live-before > "$WORK/plainfs/p.txt"; echo before > "$WORK/sv/top.txt"
    (   . "$WORK/view.sh"
        bm_view_start "$VT" "$WORK/sv" "$WORK/plainfs" || { echo "START-FAILED $BM_VIEW_WHY"; exit 1; }
        echo "NOTE:$BM_VIEW_NOTE"
        echo after > "$WORK/sv/top.txt"; echo live-after > "$WORK/plainfs/p.txt"
        bm_view_run bash -c 'cat "$1/top.txt" "$2/p.txt"' _ "$WORK/sv" "$WORK/plainfs"
        bm_view_end ) > "$WORK/mixed.out" 2>&1
    grep -q "^before$" "$WORK/mixed.out" && grep -q "^live-after$" "$WORK/mixed.out" && grep -q "read live as before: $WORK/plainfs" "$WORK/mixed.out" \
        && ok "folders on ZFS and elsewhere: the ZFS one from the snapshot, the other read live (and said)" \
        || { bad "mixed folders"; sed 's/^/      /' "$WORK/mixed.out"; }
    [[ -z "$(zfs list -H -t snapshot -o name | grep -F "@$VT-")" ]] || bad "mixed folders: snapshot left"
    truncate -s 64M "$WORK/e4.img" && mkfs.ext4 -q -F "$WORK/e4.img" && mkdir -p "$WORK/sv/disk" && mount -o loop "$WORK/e4.img" "$WORK/sv/disk" && {
        R=$( . "$WORK/view.sh"; bm_view_start "$VT" "$WORK/sv" && echo ACCEPTED; echo "$BM_VIEW_WHY" )
        [[ "$R" != *ACCEPTED* && -n "$R" ]] && ok "refused: $R" || bad "an ext4 disk inside was accepted"
        umount "$WORK/sv/disk"; }
    mkdir -p "$WORK/sv/tmpd" && mount -t tmpfs tmpfs "$WORK/sv/tmpd" && {
        R=$( . "$WORK/view.sh"; bm_view_start "$VT" "$WORK/sv" && echo ACCEPTED; echo "$BM_VIEW_WHY" )
        [[ "$R" != *ACCEPTED* && "$R" == *tmpfs* ]] && ok "refused (it would be hidden): $R" || bad "a tmpfs inside was accepted: $R"
        umount "$WORK/sv/tmpd"; }
    [[ -z "$(zfs list -H -t snapshot -o name | grep -F "@$VT-")" ]] || bad "a refused start left a snapshot"
    # (2026.12.10.217) a ROOT one-way sync from a snapshot: the app's own sync script, a nested dataset, rclone to a
    # local folder — synced from the snapshot, nothing left behind
    if command -v rclone >/dev/null 2>&1; then
        zfs create -o mountpoint="$WORK/ss" "$P1/ss" && zfs create "$P1/ss/inner"
        echo outer > "$WORK/ss/o.txt"; echo inner > "$WORK/ss/inner/i.txt"; mkdir -p "$WORK/sdst"
      for TOOL in rclone rsync; do
        command -v "$TOOL" >/dev/null 2>&1 || continue
        rm -rf "$WORK/sdst" "$WORK/sdst2" "$WORK/sdst3"; mkdir -p "$WORK/sdst" "$WORK/sdst2" "$WORK/sdst3"
        rm -rf "$WORK/varlib/root-sync" "$WORK/log"
        HOME="$WORK/home" "$PY" - "$REPO/backupmanager.py" "$WORK" "$TOOL" <<'PYEOF'
import importlib.util, os, sys
os.makedirs(os.environ["HOME"], exist_ok=True)
spec = importlib.util.spec_from_file_location("bm", sys.argv[1]); bm = importlib.util.module_from_spec(spec)
work, tool = sys.argv[2], sys.argv[3]
sys.argv = [sys.argv[0], "--bootstrapped"]; spec.loader.exec_module(bm)
for p in (f"{work}/ss", f"{work}/sdst", f"{work}/sdst2", f"{work}/sdst3"):
    bm.write_marker(p, bm.new_marker_info(p))
# (THREE destinations, synced at the same time — the owner's sync failed with exit 97 on one of three: each copy
# mounted the snapshot in a view of its own and two mounts collided)
job = {"id": "bmchksync", "label": "bmchksync", "source": f"{work}/ss",
       "dest": f"{work}/sdst,{work}/sdst2,{work}/sdst3", "mode": "oneway",
       "trigger": "cron-root", "snap_view": True, "tool": tool,
       "root_reads_user": True}   # (the throw-away folder is under /var/tmp, writable by all: agreed, as a user would)
sh = f"{work}/sync.sh"   # (and its lists beside it: the script reads its folders from them)
open(sh, "w").write(bm.render_sync_script({"syncs": [job]}, job, sh))
for kind, text in bm.sync_helper_files({"syncs": [job]}, job).items():
    open(str(bm.helper_path(sh, kind)), "w", encoding="utf-8", errors="surrogateescape").write(text)
PYEOF
        sed -i -e "s|/var/lib/backupmanager|$WORK/varlib|g" -e "s|/var/log/backupmanager|$WORK/log|g" \
               -e "s|/usr/local/lib/backupmanager|$WORK/usrlib|g" -e "s|/run/backupmanager|$WORK/run-bm|g" "$WORK/sync.sh"
        chmod 700 "$WORK/sync.sh"
        bash "$WORK/sync.sh" > "$WORK/sync.out" 2>&1; echo "rc=$?" >> "$WORK/sync.out"
        SL=$(find "$WORK/log" "$WORK/varlib/root-sync" -name '*.log' -type f -exec cat {} + 2>/dev/null; cat "$WORK/sync.out"
             echo "dest: $(ls -R "$WORK/sdst" 2>/dev/null | tr '\n' ' ')")
        grep -q "📸 Syncing from a snapshot" <<<"$SL" && grep -q "^rc=0$" "$WORK/sync.out" && \
            [[ "$(cat "$WORK/sdst/inner/i.txt" "$WORK/sdst2/inner/i.txt" "$WORK/sdst3/inner/i.txt" 2>/dev/null | tr -d '\n')" == innerinnerinner ]] \
            && ok "root one-way sync from a snapshot ($TOOL): 3 destinations at once, all from it, nested dataset included" \
            || { bad "root one-way sync from a snapshot ($TOOL)"; tail -n 20 <<<"$SL" | sed 's/^/      /'; }
        [[ -z "$(zfs list -H -t snapshot -o name | grep -F '@bm-view-sync-')" ]] && ok "root one-way sync from a snapshot ($TOOL): no snapshot left" \
            || bad "root one-way sync ($TOOL): snapshots left"
      done
        zfs destroy -r "$P1/ss"
    fi
    # (owner, 2026-12-12) two 📸 jobs on the SAME dataset at once, and started 1, 2 and 3 seconds apart (timers drift
    # when the computer is busy) — and the same job overlapping itself (a second run's clean-up must never remove a
    # snapshot a run still uses). Each reads its own snapshot; none stops the other; nothing is left behind.
    snapjob() {   # TAG OUTFILE — one job's whole 📸 life: snapshot, view, a 5-second read, clean-up
        (   . "$WORK/view.sh"
            bm_view_start "$1" "$WORK/sv" || { echo "START-FAILED: $BM_VIEW_WHY"; exit 1; }
            bm_view_run bash -c 'sleep 5; cat "$1/top.txt"; cat "$1/a/b/deep.txt"' _ "$WORK/sv"; echo "rc=$?"
            bm_view_end ) > "$2" 2>&1
    }
    for CASE in "0 A B" "1 A B" "2 A B" "3 A B" "1 A A" "2 A A" "3 A A"; do
        read -r OFF T1 T2 <<<"$CASE"
        WHAT=$([[ $T1 == "$T2" ]] && echo "the same job twice" || echo "two jobs")
        echo first > "$WORK/sv/top.txt"; echo first > "$WORK/sv/a/b/deep.txt"
        snapjob "bm-view-chk$T1" "$WORK/cc1.out" & J1=$!
        sleep "$OFF"
        if (( OFF > 0 )); then echo second > "$WORK/sv/top.txt"; echo second > "$WORK/sv/a/b/deep.txt"; fi
        sleep 0.3
        snapjob "bm-view-chk$T2" "$WORK/cc2.out" & J2=$!
        sleep 0.5; echo late > "$WORK/sv/top.txt"; echo late > "$WORK/sv/a/b/deep.txt"   # (after both snapshots)
        wait $J1 $J2
        W2=$( (( OFF > 0 )) && echo second || echo first )
        if [[ "$(grep -v '^rc=' "$WORK/cc1.out" | tr '\n' ' ')" == "first first " && "$(grep -v '^rc=' "$WORK/cc2.out" | tr '\n' ' ')" == "$W2 $W2 " ]] \
           && grep -qx "rc=0" "$WORK/cc1.out" && grep -qx "rc=0" "$WORK/cc2.out"; then
            ok "📸 $WHAT on one dataset, started ${OFF}s apart: each reads its own snapshot, neither stops the other"
        else
            bad "📸 $WHAT started ${OFF}s apart"; sed 's/^/      1: /' "$WORK/cc1.out"; sed 's/^/      2: /' "$WORK/cc2.out"
        fi
        LEFT=$(zfs list -H -t snapshot -o name | grep -F "@bm-view-chk"; pgrep -af "bm-view-hold:bm-view-chk"; grep -F "$P1/sv@" /proc/mounts)
        [[ -z "$LEFT" ]] || { bad "📸 $WHAT ${OFF}s apart: left behind"; sed 's/^/      /' <<<"$LEFT"; }
    done
    zfs destroy -r "$P1/sv"
else
    echo; echo "--- Backing up from a snapshot: skipped (needs zfs and the test pool) ---"
fi

# --- The owner's own shape (2026.12.10.215): a plan saved by the FIRST import (2026.12.03.30: no newer keys), merged
# with three others (4 destinations), Backrest container paths /dockhand /immich/core /immich/upload /radarr /sonarr —
# Immich's two folders on TWO pools, the other three on the system disk. Run without 📸, then with it: same paths in
# every repository, restic continues from its parent, Immich's folders from the snapshot, the rest read live ---
if command -v zfs >/dev/null 2>&1 && command -v restic >/dev/null 2>&1 && zpool list -H "$P1" >/dev/null 2>&1 \
        && zpool list -H "$P2" >/dev/null 2>&1; then
    echo; echo "--- The owner's plan shape: first-import plan, merged to 4 destinations, 2 pools + system disk ---"
    zfs create -o mountpoint="$WORK/own/immich" "$P1/owncore" && zfs create -o mountpoint="$WORK/own/data/immich" "$P2/ownup"
    mkdir -p "$WORK/own/dockerconfig/dockhand/stacks" "$WORK/own/dockerconfig/radarr" "$WORK/own/dockerconfig/sonarr"
    echo core-v1 > "$WORK/own/immich/db.txt"; echo photo-v1 > "$WORK/own/data/immich/p.jpg"
    echo stack > "$WORK/own/dockerconfig/dockhand/stacks/compose.yaml"
    echo r > "$WORK/own/dockerconfig/radarr/b.zip"; echo s > "$WORK/own/dockerconfig/sonarr/b.zip"
    mkdir -p "$WORK/etc/backrest"
    for n in own1 own2 own3 own4; do
        echo "test-only-pw" > "$WORK/etc/backrest/$n.pass"; chmod 600 "$WORK/etc/backrest/$n.pass"
        RESTIC_PASSWORD_FILE="$WORK/etc/backrest/$n.pass" restic init -r "$WORK/ownrepo-$n" >/dev/null 2>&1
    done
    for SNAPV in 0 1; do
        HOME="$WORK/home" "$PY" - "$REPO/backupmanager.py" "$WORK" "$SNAPV" <<'PYEOF'
import importlib.util, os, sys
os.makedirs(os.environ["HOME"], exist_ok=True)
spec = importlib.util.spec_from_file_location("bm", sys.argv[1]); bm = importlib.util.module_from_spec(spec)
work, snapv = sys.argv[2], sys.argv[3] == "1"
sys.argv = [sys.argv[0], "--bootstrapped"]; spec.loader.exec_module(bm)
o = f"{work}/own"
maps = [{"host": f"{o}/dockerconfig/dockhand/stacks", "snap": "/dockhand"}, {"host": f"{o}/immich", "snap": "/immich/core"},
        {"host": f"{o}/data/immich", "snap": "/immich/upload"},
        {"host": f"{o}/dockerconfig/radarr", "snap": "/radarr"}, {"host": f"{o}/dockerconfig/sonarr", "snap": "/sonarr"}]
def first_import(n):   # exactly the keys 2026.12.03.30 saved (adc2749: the import's job dict)
    return {"plan_id": n, "repo_id": n, "uri": f"{work}/ownrepo-{n}", "env": {}, "rclone_conf": "",
            "paths": ["/dockhand", "/immich", "/radarr", "/sonarr"], "maps": maps, "excludes": [], "iexcludes": [],
            "flags": [], "repo_flags": [], "schedule": "*-*-* 02:00:00", "retention": {"keep-daily": 7},
            "max_unused": 10, "name": n, "host": "backrest-box", "tags": [f"plan:{n}", "created-by:backrest-box"],
            "webhook": "", "prune_weekly": True, "timer_enabled": True}
job = first_import("own1")
job["merged_plans"] = [first_import(n) for n in ("own2", "own3", "own4")]   # (merged later — same sources, 4 places)
if snapv:
    job["snap_view"] = True
open(f"{work}/own.sh", "w").write(bm.br_script(job))
PYEOF
        sed -i -e "s|/etc/backupmanager|$WORK/etc|g" -e "s|/var/log/backupmanager|$WORK/log|g" \
               -e "s|/var/cache/backupmanager|$WORK/cache|g" -e "s|/var/lib/backupmanager|$WORK/varlib|g" "$WORK/own.sh"
        chmod 700 "$WORK/own.sh"
        [[ $SNAPV == 1 ]] && { echo core-v2 > "$WORK/own/immich/db.txt"; echo photo-v2 > "$WORK/own/data/immich/p.jpg"; }
        bash "$WORK/own.sh" > "$WORK/own-$SNAPV.log" 2>&1; echo "rc=$?" >> "$WORK/own-$SNAPV.log"
    done
    L=$WORK/own-1.log
    grep -q "📸 Backing up from a snapshot" "$L" && grep -q "2 pools, each frozen at its own moment" "$L" \
        && grep -q "read live as before: .*dockerconfig/dockhand/stacks" "$L" && grep -q "^rc=0$" "$L" \
        && ok "owner's shape: 📸 run — Immich's 2 pools frozen, the 3 config folders read live, all said; exit 0" \
        || { bad "owner's shape: the 📸 run"; tail -n 25 "$L" | sed 's/^/      /'; }
    for n in own1 own2 own3 own4; do
        R=(restic -r "$WORK/ownrepo-$n"); export RESTIC_PASSWORD_FILE="$WORK/etc/backrest/$n.pass"
        IFS=$'\t' read -r CNT PA PB < <("${R[@]}" snapshots --json 2>/dev/null | "$PY" -c 'import json,sys; s=json.load(sys.stdin); print(len(s), "|".join(sorted(s[0]["paths"])), "|".join(sorted(s[-1]["paths"])), sep="\t")')
        CORE=$("${R[@]}" dump latest /immich/core/db.txt 2>/dev/null); UP=$("${R[@]}" dump latest /immich/upload/p.jpg 2>/dev/null)
        ST=$("${R[@]}" dump latest /dockhand/compose.yaml 2>/dev/null)
        [[ "$CNT" == 2 && -n "$PA" && "$PA" == "$PB" && "$CORE" == core-v2 && "$UP" == photo-v2 && "$ST" == stack ]] \
            && ok "owner's shape, destination $n: 2 snapshots with the SAME paths ($PA), new content backed up" \
            || bad "owner's shape, destination $n: count=$CNT paths before=$PA after=$PB core=$CORE up=$UP stack=$ST"
        unset RESTIC_PASSWORD_FILE
    done
    grep -q "using parent snapshot" "$L" && ok "owner's shape: restic continued from the previous snapshot (no full re-read)" \
        || note "(restic didn't print 'using parent snapshot' — older restic prints it differently)"
    [[ -z "$(zfs list -H -t snapshot -o name | grep -F '@bm-view-backrest-')" ]] && ok "owner's shape: no snapshot left" || bad "owner's shape: snapshots left"
    for m in /dockhand /immich/core /immich/upload /immich /radarr /sonarr; do rmdir "$m" 2>/dev/null; done
    zfs destroy -r "$P1/owncore"; zfs destroy -r "$P2/ownup"
else
    echo; echo "--- The owner's plan shape: skipped (needs zfs, restic and both test pools) ---"
fi

# --- A folder swapped for a link (2026.12.10.220): something running as you replaces a plan's (or an agreed root
# sync's) folder with a link to a root-only folder — root refuses it, nothing of the secret reaches the repository,
# and the reason is said. A folder that was ALREADY reached through a link when the plan was saved keeps working. ---
if command -v restic >/dev/null 2>&1; then
    echo; echo "--- A folder swapped for a link (plans, both modes; an agreed root sync) ---"
    G="$WORK/guard"; mkdir -p "$G/secret" "$G/realhome/data" "$G/etc/backrest"; chmod 700 "$G/secret"
    echo TOP-SECRET > "$G/secret/shadow-copy.txt"; echo mine > "$G/realhome/data/f.txt"
    ln -s "$G/realhome" "$G/linkhome"            # (a home reached through a link — fine, it was so when saved)
    for MODE in maps real; do
        rm -rf "$G/repo"; echo "test-only-pw" > "$G/etc/backrest/bmguard.pass"; chmod 600 "$G/etc/backrest/bmguard.pass"
        RESTIC_PASSWORD_FILE="$G/etc/backrest/bmguard.pass" restic init -r "$G/repo" >/dev/null 2>&1
        [[ -L "$G/realhome/data" ]] && { rm "$G/realhome/data"; mv "$G/realhome/data.moved" "$G/realhome/data"; }
        HOME="$WORK/home" "$PY" - "$REPO/backupmanager.py" "$G" "$MODE" <<'PYEOF'
import importlib.util, os, sys
os.makedirs(os.environ["HOME"], exist_ok=True)
spec = importlib.util.spec_from_file_location("bm", sys.argv[1]); bm = importlib.util.module_from_spec(spec)
g, mode = sys.argv[2], sys.argv[3]
sys.argv = [sys.argv[0], "--bootstrapped"]; spec.loader.exec_module(bm)
job = {"name": "bmguard", "plan_id": "bmguard", "uri": f"{g}/repo", "env": {}, "rclone_conf": "",
       "paths": ["/bmguard"], "maps": [{"host": f"{g}/linkhome/data", "snap": "/bmguard"}], "tags": ["plan:bmguard"],
       "excludes": [], "iexcludes": [], "flags": [], "repo_flags": [], "retention": {}, "host": "bmguard", "webhook": "",
       "real_paths": mode == "real"}
open(f"{g}/plan.sh", "w").write(bm.br_script(job))
PYEOF
        sed -i -e "s|/etc/backupmanager|$G/etc|g" -e "s|/var/log/backupmanager|$G/log|g" \
               -e "s|/var/cache/backupmanager|$G/cache|g" -e "s|/var/lib/backupmanager|$G/varlib|g" "$G/plan.sh"
        chmod 700 "$G/plan.sh"
        bash "$G/plan.sh" > "$G/run1.log" 2>&1; R1=$?
        # something running as you swaps the folder for a link to the root-only one
        mv "$G/realhome/data" "$G/realhome/data.moved"; ln -s "$G/secret" "$G/realhome/data"
        bash "$G/plan.sh" > "$G/run2.log" 2>&1; R2=$?
        LS=$(RESTIC_PASSWORD_FILE="$G/etc/backrest/bmguard.pass" restic -r "$G/repo" ls latest 2>/dev/null)
        [[ $R1 == 0 ]] && ok "guard ($MODE): a folder reached through a link since it was saved still backs up" \
            || { bad "guard ($MODE): the normal run failed"; tail -n 8 "$G/run1.log" | sed 's/^/      /'; }
        [[ $R2 != 0 ]] && grep -q "REFUSED: .* now leads to" "$G/run2.log" && ! grep -q "shadow-copy" <<<"$LS" \
            && ! RESTIC_PASSWORD_FILE="$G/etc/backrest/bmguard.pass" restic -r "$G/repo" ls --json latest 2>/dev/null | grep -q TOP-SECRET \
            && ok "guard ($MODE): the swapped folder is refused, the secret never reaches the repository, the reason is said" \
            || { bad "guard ($MODE): swapped folder (rc=$R2)"; tail -n 10 "$G/run2.log" | sed 's/^/      /'; grep shadow <<<"$LS" | sed 's/^/      LEAKED: /'; }
        rm "$G/realhome/data"; mv "$G/realhome/data.moved" "$G/realhome/data"
        rmdir /bmguard 2>/dev/null || true
    done
    # an agreed root sync (root_reads_user) whose source is swapped for a link: refused, nothing copied
    for STOOL in rclone rsync; do
        command -v $STOOL >/dev/null 2>&1 || continue
        rm -rf "$G/sdst" "$G/varlib" "$G/log"; mkdir -p "$G/sdst"
        HOME="$WORK/home" "$PY" - "$REPO/backupmanager.py" "$G" "$STOOL" <<'PYEOF'
import importlib.util, os, sys
os.makedirs(os.environ["HOME"], exist_ok=True)
spec = importlib.util.spec_from_file_location("bm", sys.argv[1]); bm = importlib.util.module_from_spec(spec)
g, tool = sys.argv[2:4]
sys.argv = [sys.argv[0], "--bootstrapped"]; spec.loader.exec_module(bm)
for p in (f"{g}/realhome/data", f"{g}/sdst"):
    bm.write_marker(p, bm.new_marker_info(p))
job = {"id": "bmguardsync", "label": "bmguardsync", "source": f"{g}/realhome/data", "dest": f"{g}/sdst",
       "mode": "oneway", "tool": tool, "trigger": "cron-root", "root_reads_user": True}
sh = f"{g}/sync.sh"   # (and its lists beside it: the script reads its folders from them)
open(sh, "w").write(bm.render_sync_script({"syncs": [job]}, job, sh))
for kind, text in bm.sync_helper_files({"syncs": [job]}, job).items():
    open(str(bm.helper_path(sh, kind)), "w", encoding="utf-8", errors="surrogateescape").write(text)
PYEOF
        sed -i -e "s|/var/lib/backupmanager|$G/varlib|g" -e "s|/var/log/backupmanager|$G/log|g" \
               -e "s|/usr/local/lib/backupmanager|$G/usrlib|g" -e "s|/run/backupmanager|$G/run-bm|g" "$G/sync.sh"
        chmod 700 "$G/sync.sh"
        # (first, as it is every day: nothing swapped, so it copies. Only the refusal was tested until 2026-12-18, and an update broke the
        # rest: exit 127 at every run)
        echo every-day > "$G/realhome/data/every-day.txt"; echo gone > "$G/sdst/not-in-source.txt"
        bash "$G/sync.sh" > "$G/sync0.out" 2>&1; R0=$?
        [[ $R0 == 0 && "$(cat "$G/sdst/every-day.txt" 2>/dev/null)" == every-day && ! -e "$G/sdst/not-in-source.txt" ]] \
            && ok "guard (agreed root sync, $STOOL): the normal run copies and mirrors" \
            || { bad "guard (agreed root sync, $STOOL): the normal run (rc=$R0)"; tail -n 8 "$G/sync0.out" | sed 's/^/      /'; }
        cp "$G/realhome/data/.sync" "$G/secret/.sync" 2>/dev/null
        mv "$G/realhome/data" "$G/realhome/data.moved"; ln -s "$G/secret" "$G/realhome/data"
        bash "$G/sync.sh" > "$G/sync.out" 2>&1
        SLOG=$(find "$G/log" -name '*.log' -type f -exec cat {} + 2>/dev/null)
        [[ ! -e "$G/sdst/shadow-copy.txt" ]] && grep -q "REFUSED: .* now leads somewhere else" <<<"$SLOG$(cat "$G/sync.out")" \
            && ok "guard (agreed root sync, $STOOL): the swapped source is refused, nothing of the secret copied" \
            || { bad "guard (agreed root sync, $STOOL)"; tail -n 10 "$G/sync.out" | sed 's/^/      /'; ls "$G/sdst" | sed 's/^/      dest: /'; }
        rm "$G/realhome/data"; mv "$G/realhome/data.moved" "$G/realhome/data"
    done
    # (2026.12.10.221 — reviews of .220/.221) swaps made WHILE root reads, by an ordinary user (nobody) in a folder
    # that's theirs: the folder itself, a folder above it, the folder a link of root's leads to; a name with a space;
    # a folder of theirs right in a shared /tmp-like folder and a folder inside another (both refused). Behind root's
    # own layer the read sees the user's files — never the secret.
    chmod 711 "$WORK" "$G"
    U="$G/u"; mkdir -p "$U/docs/My Data" "$G/secret/My Data" "$G/st"; chmod 1777 "$G/st"
    echo mine > "$U/docs/My Data/f.txt"; echo TOP-SECRET > "$G/secret/My Data/f.txt"; chown -R nobody "$U"
    ln -s "$U/docs" "$G/rootlink"                               # (root's link, in root's folder, into the user's)
    "$PY" -c "import importlib.util,sys,os; os.environ['HOME']='$WORK/home'; sys.argv=['x','--bootstrapped']; \
s=importlib.util.spec_from_file_location('bm','$REPO/backupmanager.py'); m=importlib.util.module_from_spec(s); \
s.loader.exec_module(m); open('$G/shield.sh','w').write(m.SHIELD_BASH)" 2>/dev/null
    asnobody() { runuser -u nobody -- bash -c "$1"; }
    for SWAP in folder parent target; do
        P="$U/docs/My Data"; [[ $SWAP == target ]] && P="$G/rootlink/My Data"
        (   . "$G/shield.sh"
            BM_SHIELD_PAIRS="$P::$U/docs/My Data" bm_shielded bash -c 'sleep 3; cat "$1/f.txt"' _ "$P" ) > "$G/sw-$SWAP.out" 2>&1 &
        sleep 1.5
        case $SWAP in
            folder) asnobody "mv '$U/docs/My Data' '$U/docs/My Data.x' && ln -s '$G/secret/My Data' '$U/docs/My Data'" ;;
            parent) asnobody "mv '$U/docs' '$U/docs.x' && ln -s '$G/secret' '$U/docs'" ;;
            target) asnobody "mv '$U/docs' '$U/docs.x' && mkdir '$U/docs' && ln -s '$G/secret/My Data' '$U/docs/My Data'" ;;
        esac || bad "shield: the user's swap itself failed ($SWAP)"
        wait
        case $SWAP in   # (put back as it was)
            folder) asnobody "rm '$U/docs/My Data' && mv '$U/docs/My Data.x' '$U/docs/My Data'" ;;
            parent) asnobody "rm '$U/docs' && mv '$U/docs.x' '$U/docs'" ;;
            target) asnobody "rm -r '$U/docs' && mv '$U/docs.x' '$U/docs'" ;;
        esac
        [[ "$(cat "$U/docs/My Data/f.txt" 2>/dev/null)" == mine ]] || bad "shield: test folder not put back ($SWAP)"
        grep -qx mine "$G/sw-$SWAP.out" && ! grep -q TOP-SECRET "$G/sw-$SWAP.out" \
            && ok "shield: '$SWAP' swapped for a link by the user WHILE root reads — root still reads the user's files, never the secret" \
            || { bad "shield ($SWAP swapped during the read)"; sed 's/^/      /' "$G/sw-$SWAP.out"; }
    done
    mkdir -p "$G/st/foo/bar"; chown -R nobody "$G/st/foo"
    ( . "$G/shield.sh"; BM_SHIELD_PAIRS="$G/st/foo/bar::$G/st/foo/bar" bm_shielded true ) > "$G/st.out" 2>&1; RS=$?
    [[ $RS != 0 ]] && grep -q "folder everyone shares" "$G/st.out" && ok "shield: a user's folder right inside a shared /tmp-like folder is refused, with why" \
        || { bad "shield: sticky folder (rc=$RS)"; sed 's/^/      /' "$G/st.out"; }
    ( . "$G/shield.sh"; BM_SHIELD_PAIRS="$U/docs::$U/docs"$'\n'"$U/docs/My Data::$U/docs/My Data" bm_shielded true ) > "$G/nest.out" 2>&1; RN=$?
    [[ $RN != 0 ]] && grep -q "is inside" "$G/nest.out" && ok "shield: a folder inside another of the job's is refused, with what to do" \
        || { bad "shield: nested (rc=$RN)"; sed 's/^/      /' "$G/nest.out"; }
    # …and a whole plan in real-folder mode, behind the layer: backs up, and restic records the usual path (history continues)
    rm -rf "$G/repo"; RESTIC_PASSWORD_FILE="$G/etc/backrest/bmguard.pass" restic init -r "$G/repo" >/dev/null 2>&1
    bash "$G/plan.sh" > "$G/run3.log" 2>&1; R3=$?
    LS=$(RESTIC_PASSWORD_FILE="$G/etc/backrest/bmguard.pass" restic -r "$G/repo" ls latest 2>/dev/null)
    [[ $R3 == 0 ]] && grep -qx "$G/linkhome/data/f.txt" <<<"$LS" \
        && ok "shield: a real-folder plan backs up behind root's layer, at the usual path (restic's history continues)" \
        || { bad "shield: real-folder plan (rc=$R3)"; tail -n 10 "$G/run3.log" | sed 's/^/      /'; echo "$LS" | head -5 | sed 's/^/      ls: /'; }
    grep -q "bm-shield" /proc/mounts && bad "shield: its layer is visible outside the run" || true
else
    echo; echo "--- A folder swapped for a link: skipped (needs restic) ---"
fi

# --- 🏠 Back Up Someone Else Here is retired (.189): a guest left from .176–.188 can still be revoked — for real, on a
# throw-away account: its key goes, its account is locked, and a link it planted is never followed by root ---
GCHK=bmchkguest
if [[ -n "${SUDO_USER:-}" ]] && ! id "bm-$GCHK" >/dev/null 2>&1; then
    echo; echo "--- 🏠 Revoking a guest left from an older version (a throw-away account bm-$GCHK) ---"
    GH="/var/lib/backupmanager/guests/$GCHK"
    useradd -r -U -M -d "$GH" -s /bin/sh "bm-$GCHK"
    install -d -m 700 -o "bm-$GCHK" -g "bm-$GCHK" "$GH" "$GH/.ssh"
    echo "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIexample chk" > "$GH/.ssh/authorized_keys"
    chown "bm-$GCHK" "$GH/.ssh/authorized_keys"
    HOME="$WORK/home" "$PY" - "$REPO/backupmanager.py" "$GCHK" "$WORK" <<'PYEOF'
import importlib.util, os, sys
os.makedirs(os.environ["HOME"], exist_ok=True)
spec = importlib.util.spec_from_file_location("bm", sys.argv[1]); bm = importlib.util.module_from_spec(spec)
name, work = sys.argv[2], sys.argv[3]
sys.argv = [sys.argv[0], "--bootstrapped"]; spec.loader.exec_module(bm)
open(f"{work}/grevoke.sh", "w").write(bm.hfo_revoke_sh({"name": name, "path": ""}))
PYEOF
    bash "$WORK/grevoke.sh" > "$WORK/grevoke.log" 2>&1 && ok "revoke ran" || { bad "revoke"; sed 's/^/      /' "$WORK/grevoke.log"; }
    [[ ! -e "$GH/.ssh/authorized_keys" ]] && ok "its key is gone" || bad "its key is still there"
    passwd -S "bm-$GCHK" 2>/dev/null | awk '{print $2}' | grep -q '^L' && ok "its account is locked" || bad "its account isn't locked"
    # a guest that made its .ssh a link (to someone else's keys): root must never delete through it
    DECOY="$WORK/decoy-keys"; echo "keep me" > "$DECOY"
    rm -rf "$GH/.ssh"; ln -s "$WORK" "$GH/.ssh"; cp "$DECOY" "$WORK/authorized_keys"
    bash "$WORK/grevoke.sh" > "$WORK/grevoke2.log" 2>&1
    [[ -f "$WORK/authorized_keys" ]] && ok "a planted .ssh link isn't followed" || bad "root deleted a file through the guest's link"
    pkill -KILL -u "bm-$GCHK" 2>/dev/null; userdel "bm-$GCHK" 2>/dev/null; groupdel "bm-$GCHK" 2>/dev/null
    rm -rf "$GH"; rmdir /var/lib/backupmanager/guests 2>/dev/null || true
else
    echo; echo "--- 🏠 Guest revoke: skipped (needs sudo from your user) ---"
fi

# --- Borg on a drive that fills up (2026.12.20.1): it took "no space left" for a file it can't read and finished a broken backup — the
# app's own job on a small drive (a file), filled to within a little; nothing broken may stay, and old backups can still go ---
if command -v borg >/dev/null 2>&1 && command -v mkfs.ext4 >/dev/null 2>&1; then
    echo; echo "--- Borg on a drive that fills up ---"
    mkdir -p "$WORK/bfs" "$WORK/bsrc"; BAD=0; SAIDOK=0; BT=0
    export BORG_BASE_DIR="$WORK/borgbase" BORG_UNKNOWN_UNENCRYPTED_REPO_ACCESS_IS_OK=yes BORG_RELOCATED_REPO_ACCESS_IS_OK=yes BORG_PASSPHRASE=bmchk
    HOME="$WORK/home" "$PY" - "$REPO/backupmanager.py" "$WORK" <<'PYEOF'
import importlib.util, os, sys
os.makedirs(os.environ["HOME"], exist_ok=True)
spec = importlib.util.spec_from_file_location("bm", sys.argv[1]); bm = importlib.util.module_from_spec(spec)
work = sys.argv[2]; sys.argv = [sys.argv[0], "--bootstrapped"]; spec.loader.exec_module(bm)
pw = f"{work}/bpw"; open(pw, "w").write("bmchk\n"); os.chmod(pw, 0o600)
job = {"name": "fills", "engine": "borg", "sources": [f"{work}/bsrc"], "repo": f"{work}/bfs/r", "password_file": pw, "allow_init": True,
       "keep_daily": 1, "keep_weekly": 0, "keep_monthly": 0, "keep_yearly": 0}
ok, why = bm.generate_engine_backup_files(job, {"restic_jobs": [], "backup_jobs": [job], "backrest_jobs": [], "syncs": []})
print(bm.backup_script_path("borg", "fills") if ok else f"FAILED {why}")
PYEOF
    BJ=$(find "$WORK/home" -name borg-backup-fills.sh | head -n 1)
    brun() { HOME="$WORK/home" bash "$BJ" "$@" > "$WORK/brun.log" 2>&1; }
    : > "$WORK/bsrc/.sync"; head -c 3M /dev/urandom > "$WORK/bsrc/old"
    truncate -s 400M "$WORK/bfs.img"; mkfs.ext4 -q -F -m 0 "$WORK/bfs.img" && mount -o loop "$WORK/bfs.img" "$WORK/bfs" || bad "a small drive for Borg"
    brun || { bad "Borg's first backup on the small drive"; tail -n 15 "$WORK/brun.log" | sed 's/^/      /'; }
    # (each round from that same drive: with ten half-empty pieces in a repository, Borg itself wants 545 MB free for any clean-up)
    umount "$WORK/bfs"; cp --sparse=always "$WORK/bfs.img" "$WORK/bfs0.img"; cp -a "$WORK/borgbase" "$WORK/borgbase0"
    for ROOM in 300 600 1000 1500 2000 3000 4000 6000; do
        rm -rf "${WORK:?}/borgbase"; cp -a "$WORK/borgbase0" "$WORK/borgbase"; cp --sparse=always "$WORK/bfs0.img" "$WORK/bfs.img"
        mount -o loop "$WORK/bfs.img" "$WORK/bfs" || { bad "the small drive doesn't mount again"; break; }
        for i in 1 2 3 4 5 6 7 8; do head -c $(( (RANDOM % 4000 + 1) * 1024 )) /dev/urandom > "$WORK/bsrc/new$i"; done; head -c 7M /dev/urandom > "$WORK/bsrc/new9"
        A=$(df -B1 --output=avail "$WORK/bfs" | tail -n 1); fallocate -l $(( A - ROOM * 1024 )) "$WORK/bfs/FILL"
        brun && { SAIDOK=$((SAIDOK + 1)); note "room ${ROOM}K: said ok"; }
        if (( ROOM >= 1000 )); then brun --prune-only || { bad "old Borg backups can't go from a full drive (room ${ROOM}K)"; tail -n 8 "$WORK/brun.log" | sed 's/^/      /'; }; fi
        rm -f "$WORK/bfs/FILL"
        borg check "$WORK/bfs/r" > "$WORK/bcheck.log" 2>&1 || { BAD=$((BAD + 1)); note "room ${ROOM}K: $(head -n 1 "$WORK/bcheck.log")"; }
        brun && borg check --verify-data "$WORK/bfs/r" >/dev/null 2>&1 || { BAD=$((BAD + 1)); note "room ${ROOM}K: the next backup isn't whole"; }
        BT=$((BT + 1)); umount "$WORK/bfs"
    done
    (( BT == 8 && SAIDOK == 0 )) && ok "a full drive is a failed Borg backup ($BT times)" || bad "a full drive: Borg's job said ok $SAIDOK times of $BT"
    (( BT == 8 && BAD == 0 )) && ok "the Borg repository stayed whole, and the next backup went through" || bad "Borg on a full drive: $BAD broken"
else
    echo; echo "--- Borg on a drive that fills up: skipped (needs borg) ---"
fi

echo; echo "=== $PASS passed, $FAIL failed — everything made for the checks is removed now ==="
exit $(( FAIL > 0 ))   # (CI: a failed check fails the run)
