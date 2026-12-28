# =========================================================================================
# --- 🩺 DISK HEALTH: SMART, scrubs and a daily check with alerts ---
# =========================================================================================
DISK_HEALTH_UNIT = "backupmanager-disk-health"
SMART_WATCH = {5: "reallocated sectors", 187: "uncorrectable errors", 197: "pending sectors",
               198: "offline-uncorrectable sectors", 199: "cable (CRC) errors"}


def smart_disk(dev: str) -> dict:
    """SMART summary of one disk (needs cached sudo)."""
    rc, out = _run_quiet(["sudo", "-n", "smartctl", "-j", "-a", dev], timeout=60)
    try:
        d = json.loads(out)
    except ValueError:
        return {"dev": dev, "model": "", "ok": None, "temp": "", "hours": "", "issues": [],
                "note": "SMART not readable (no sudo, or not supported)"}
    r = {"dev": dev, "model": d.get("model_name") or d.get("model_family") or "", "ok": None, "temp": "",
         "hours": "", "issues": [], "note": ""}
    st = d.get("smart_status") or {}
    if "passed" in st:
        r["ok"] = bool(st["passed"])
        if not st["passed"]:
            r["issues"].append("SMART says it's FAILING — back it up and replace it")
    elif "smart_support" in d and not (d["smart_support"] or {}).get("enabled", True):
        r["note"] = "SMART is switched off on this disk"
    t = (d.get("temperature") or {}).get("current")
    if t is not None:
        r["temp"] = f"{t}°C"
        if t >= 60:
            r["issues"].append(f"hot ({t}°C)")
    h = (d.get("power_on_time") or {}).get("hours")
    if h is not None:
        r["hours"] = f"{h / 8766:.1f} y" if h > 8766 else f"{h} h"
    for a in (d.get("ata_smart_attributes") or {}).get("table", []):
        raw = (a.get("raw") or {}).get("value", 0) or 0
        if a.get("id") in SMART_WATCH and raw > 0:
            r["issues"].append(f"{raw} {SMART_WATCH[a['id']]}")
    nv = d.get("nvme_smart_health_information_log") or {}
    if nv:
        if nv.get("critical_warning"):
            r["issues"].append(f"NVMe critical warning {nv['critical_warning']:#x}")
        if (nv.get("media_errors") or 0) > 0:
            r["issues"].append(f"{nv['media_errors']} media errors")
        if (nv.get("percentage_used") or 0) >= 90:
            r["issues"].append(f"{nv['percentage_used']}% of its rated writes used")
        if nv.get("available_spare") is not None and nv.get("available_spare_threshold") is not None and \
                nv["available_spare"] <= nv["available_spare_threshold"]:
            r["issues"].append("spare blocks used up")
    tests = ((d.get("ata_smart_self_test_log") or {}).get("standard") or {}).get("table") or \
        ((d.get("nvme_self_test_log") or {}).get("table") or [])
    if tests:
        last = tests[0]
        r["last_test"] = (last.get("type") or {}).get("string", "") + ": " + \
            ((last.get("status") or {}).get("string", "") or str(last.get("self_test_result", {}).get("string", "")))
    return r


def findmnt_text(s: str) -> str:
    """A path as `findmnt -r` writes it (a space is \\x20), as it really is."""
    return re.sub(rb"\\x([0-9a-fA-F]{2})", lambda m: bytes([int(m.group(1), 16)]), os.fsencode(s)).decode("utf-8", "surrogateescape")


def scrub_targets() -> list[dict]:
    """ZFS pools and mounted Btrfs filesystems, with their last scrub and whether one is scheduled."""
    out = []
    if shutil.which("zpool"):
        rc, pools = _run_quiet(["zpool", "list", "-H", "-o", "name"], timeout=15)
        for p in pools.split() if rc == 0 else []:
            rc, st = _run_quiet(["zpool", "status", p], timeout=20)
            m = re.search(r"scan: (.*)", st)
            sched = run_systemctl_system_enabled(f"zfs-scrub-monthly@{p}.timer") and "monthly (zfs-scrub-monthly)" or \
                run_systemctl_system_enabled(f"zfs-scrub-weekly@{p}.timer") and "weekly (zfs-scrub-weekly)" or \
                run_systemctl_system_enabled(f"{DISK_HEALTH_UNIT}-scrub-zfs-{p}.timer") and "monthly (backupmanager)" or \
                (Path("/etc/cron.d/zfsutils-linux").exists() and "monthly (zfsutils cron)") or ""
            errs = "errors: No known data errors" not in st
            out.append({"kind": "zfs", "name": p, "target": p, "last": (m.group(1).strip() if m else "never"),
                        "schedule": sched, "problem": errs})
    seen = set()
    for mp, src in btrfs_mount_points():
        dev = src.split("[")[0]
        if dev in seen:
            continue
        seen.add(dev)
        rc, st = _run_quiet(["btrfs", "scrub", "status", mp], timeout=20) if shutil.which("btrfs") else (1, "")
        m = re.search(r"Scrub (?:started|resumed):\s+(.*)", st)
        # (a schedule made before the path was decoded has the undecoded one in its name)
        raw = mp.replace("\\", "\\x5c").replace(" ", "\\x20")
        escs = [_run_quiet(["systemd-escape", "-p", p], timeout=5)[1].strip() for p in dict.fromkeys((mp, raw))]
        sched = run_systemctl_system_enabled(f"btrfs-scrub@{escs[0]}.timer") and "monthly (btrfs-scrub)" or \
            any(run_systemctl_system_enabled(f"{DISK_HEALTH_UNIT}-scrub-btrfs-{e}.timer") for e in escs) and \
            "monthly (backupmanager)" or ""
        out.append({"kind": "btrfs", "name": shown_path(mp), "target": mp, "last": m.group(1).strip() if m else "never",
                    "schedule": sched, "problem": "Error summary:" in st and "no errors found" not in st})
    return out


def disk_health_units(script: Path) -> tuple[str, str]:
    """The daily disk health check's service and timer (installed as root)."""
    svc = f"[Unit]\nDescription=backupmanager: daily disk health check\n\n[Service]\nType=oneshot\nExecStart=/bin/bash {script}\n"
    tmr = ("[Unit]\nDescription=Daily disk health check\n\n[Timer]\nOnCalendar=daily\nRandomizedDelaySec=1h\n"
           "Persistent=true\n\n[Install]\nWantedBy=timers.target\n")
    return svc, tmr


def install_disk_health(state: dict) -> tuple[bool, str]:
    """The daily check's script, service and timer (needs cached sudo)."""
    install_outbox()   # its alerts are sent on by your backupmanager (📮 outbox)
    script = ROOT_LIB_DIR / f"{DISK_HEALTH_UNIT}.sh"
    svc, tmr = disk_health_units(script)
    for text, dest, mode in ((disk_health_script(state), script, "0700"), (svc, SYSTEMD_SYSTEM_DIR / f"{DISK_HEALTH_UNIT}.service", "0644"),
                             (tmr, SYSTEMD_SYSTEM_DIR / f"{DISK_HEALTH_UNIT}.timer", "0644")):
        ok, err = _sudo_install_file(text, dest, mode)
        if not ok:
            return False, err
    return _root_timer_on(f"{DISK_HEALTH_UNIT}.timer")


def install_scrub(kind: str, target: str, name: str, esc: str) -> tuple[bool, str]:
    """A monthly scrub's service and timer (needs cached sudo)."""
    base, svc, tmr = scrub_units(kind, target, name, esc)
    for text, ext in ((svc, "service"), (tmr, "timer")):
        ok, err = _sudo_install_file(text, SYSTEMD_SYSTEM_DIR / f"{base}.{ext}", "0644")
        if not ok:
            return False, err
    return _root_timer_on(f"{base}.timer")


def _root_timer_on(timer: str) -> tuple[bool, str]:
    _run_quiet(["sudo", "-n", "systemctl", "daemon-reload"], timeout=30)
    rc, out = _run_quiet(["sudo", "-n", "systemctl", "enable", "--now", timer], timeout=30)
    return rc == 0, out


def root_tool(name: str) -> str:
    """A program root may run: from a root-owned system folder only (never the first one in YOUR program path —
    something running as you could put a fake zpool in ~/.local/bin). The bare name otherwise: systemd then looks
    in its own fixed path."""
    for d in ("/usr/sbin", "/sbin", "/usr/bin", "/bin"):
        p = Path(d, name)
        if p.is_file() and os.access(p, os.X_OK) and root_safe_dir(d):
            return str(p)
    return name


def scrub_units(kind: str, target: str, name: str, esc: str) -> tuple[str, str, str]:
    """A monthly scrub of a ZFS pool / Btrfs filesystem (installed as root): (unit base name, service, timer).
    `esc` is the target as `systemd-escape -p` wrote it (Btrfs mount points) — the pool name for ZFS."""
    base = f"{DISK_HEALTH_UNIT}-scrub-{kind}-{esc}"
    # (-w is OpenZFS 2.0+: an older one starts it without waiting)
    # (ZFS: -w waits until it's done, so the unit shows it running and its low priority applies; one already running
    # — another schedule's, or yours — is fine, not a failure)
    zp = root_tool('zpool')
    tq = shlex.quote(target)
    zfs_inner = f'{zp} scrub -w {tq} || {zp} scrub {tq} || {zp} status {tq} | grep -q "scrub in progress"'
    cmd = (f"/bin/sh -c {shlex.quote(zfs_inner)}"
           if kind == "zfs" else
           f"{root_tool('btrfs')} scrub start -B {shlex.quote(target)}")
    pct = lambda s: s.replace("%", "%%")       # systemd reads % as a placeholder
    svc = (f"[Unit]\nDescription=backupmanager: scrub {pct(name)}\n\n[Service]\nType=oneshot\nNice=19\n"
           f"IOSchedulingClass=idle\nExecStart={pct(cmd)}\n")
    tmr = (f"[Unit]\nDescription=Monthly scrub of {pct(name)}\n\n[Timer]\nOnCalendar=*-*-01 03:00:00\n"
           "RandomizedDelaySec=2h\nPersistent=true\n\n[Install]\nWantedBy=timers.target\n")
    return base, svc, tmr


DISK_STATE_DIR = Path("/var/lib/backupmanager")      # (the daily check's memory: root writes it, the Disk Health page reads it)

# THE RULE: what the daily check remembers, by which key, and for how long (decided 2026-12-16; docs/DECISIONS.md). Change it here, nowhere else.
# - WHAT: every warning that was told, until the same thing was CHECKED AGAIN AND PASSED: one file disk-said-KEY, its first line
#   "#device|model|serial|date", then one warning per line (@DISK@ for the name the device has today).
# - NOT CHECKED (asleep, unplugged, SMART or the counters can't be read, not mounted, the tool is missing) clears nothing, is never called
#   healthy, and sends no "ok" check-in. It's no news either: nothing is sent for it, and the same warning isn't news when it's back.
# - KEY: a disk by its serial number. Where two disks gave the same one (a dock with one chip for both bays; noted in disk-twins-SERIAL), or it
#   has none: with its WWN, or else the port it's on (udev's ID_PATH), or its name. A Btrfs filesystem by its UUID, a ZFS pool by its name.
# - HOW LONG: no limit. It ends with a check that passed, or with "Forget this disk" on the Disk Health page (a disk that's gone for good).
# - An alert goes out when a warning is found that isn't in the file. The file is written once the alert was handed over.
# - "ok" is checked in once, when no warning is open any more.
DISK_KEYS_BASH = r"""
dkey() { head -n 1 | tr -d '\n' | tr -cd 'A-Za-z0-9_.-'; }
disk_keys() {   # "DEVICE KEY SERIAL" (- = none) for each disk SMART can be asked about
    local d s w p m; local -a D=(); local -A S=() W=() NS=() NW=()
    # (no SMART to read: compressed-memory swap, loop / network block devices, a virtual machine's own disks — else a
    # "can't be read for a week" line every day that never goes away)
    # (ZFS volumes, SD cards / eMMC, network and mirrored block devices have none either; a bcache's own disks are listed too)
    for d in $(lsblk -dnpo NAME,TYPE 2>/dev/null | awk '$2=="disk"{print $1}'); do
        case "$(basename "$d")" in zd*|mmcblk*|rbd*|drbd*|bcache*|zram*|loop*|nbd*|ram*|vd*|xvd*) continue ;; esac
        D+=("$d"); s=$(lsblk -dno SERIAL "$d" 2>/dev/null | dkey); S[$d]=$s
        [ -n "$s" ] && NS[$s]=$(( ${NS[$s]:-0} + 1 ))
    done
    for d in "${D[@]}"; do
        s=${S[$d]}; W[$d]=""
        [ -n "$s" ] && (( NS[$s] == 1 )) && [ ! -e "$STATE/disk-twins-$s" ] && continue
        W[$d]=$(lsblk -dno WWN "$d" 2>/dev/null | dkey); w="$s~${W[$d]}"; NW[$w]=$(( ${NW[$w]:-0} + 1 ))
    done
    for d in "${D[@]}"; do
        s=${S[$d]}; w="$s~${W[$d]}"
        if [ -n "$s" ] && (( NS[$s] == 1 )) && [ ! -e "$STATE/disk-twins-$s" ]; then echo "$d $s $s"; continue; fi
        m=""; [ -n "$s" ] && m=$(cat "$STATE/disk-twins-$s" 2>/dev/null)
        if [ -n "${W[$d]}" ] && (( NW[$w] == 1 )) && [ "$m" != port ]; then p=$w; m=wwn
        else
            p=$(udevadm info -q property -n "$d" 2>/dev/null | sed -n 's/^ID_PATH=//p' | dkey); p="$s~${p:-${d##*/}}"; m=port
        fi
        # (noted for good: alone in its dock tomorrow, it's still this one of the two)
        [ -n "$s" ] && [ -w "$STATE" ] && [ -z "${BM_LOOK:-}" ] && echo "$m" > "$STATE/disk-twins-$s"
        echo "$d $p ${s:--}"
    done
}
"""


def disk_health_script(state: dict) -> str:
    return f"""#!/usr/bin/env bash
export LC_ALL=C   # (numbers as 1,234: other languages write 1.234, and a worn disk wasn't reported)
# backupmanager: daily disk health check (SMART, ZFS, Btrfs, ext4) — alerts when something changes
{outbox_bash("disk-health", "", "Disk health")}
STATE=/var/lib/backupmanager; mkdir -p "$STATE"
MSG=(); SIGS=(); NEW=0; NOTCHK=()
declare -A NOW=() INFO=() PASSED=() FRESH=()      # (by key: today's warnings; what it is; really checked today; has a new warning)
# What was told is kept in disk-said-KEY until that disk, filesystem or pool was checked again and passed. Asleep, unplugged, unreadable is
# "not checked": it clears nothing and is never called healthy. (A disk that's gone for good: "Forget this disk" in backupmanager.)
{DISK_KEYS_BASH.strip()}
found() {{   # found KEY NAME WARNING [SERIAL-ONLY KEY]: a warning seen today (@DISK@ in it = NAME)
    local L="${{3//$'\\n'/ | }}"
    MSG+=("${{3//@DISK@/"$2"}}"); SIGS+=("$1 $L"); NOW[$1]+="$L"$'\\n'
    grep -qxF -- "$L" "$STATE/disk-said-$1" 2>/dev/null && return
    [ -n "${{4:-}}" ] && grep -qxF -- "$L" "$STATE/disk-said-$4" 2>/dev/null && return      # (told before the two disks were told apart)
    NEW=1; FRESH[$1]=1
}}
remember() {{   # remember [told]: without "told", what's new stays unwritten (nobody has heard of it: it's news again tomorrow)
    local K F L
    for K in "${{!PASSED[@]}}" "${{!NOW[@]}}"; do
        F="$STATE/disk-said-$K"
        [ -n "${{FRESH[$K]:-}}" ] && [ "${{1:-}}" != told ] && continue
        if [ -n "${{PASSED[$K]:-}}" ]; then
            [ -z "${{NOW[$K]:-}}" ] && {{ rm -f "$F"; continue; }}
            printf '#%s\\n%s' "${{INFO[$K]:-}}" "${{NOW[$K]}}" > "$F.tmp" && mv -f "$F.tmp" "$F"
        else      # (only a part of it could be read: what it had stays)
            [ -s "$F" ] || printf '#%s\\n' "${{INFO[$K]:-}}" > "$F"
            while IFS= LC_ALL=C read -r L; do [ -n "$L" ] && ! grep -qxF -- "$L" "$F" && printf '%s\\n' "$L" >> "$F"; done <<< "${{NOW[$K]}}"
        fi
    done
}}
open_elsewhere() {{   # what's still open on what wasn't checked today, each with the name it had
    local F K H L D M S
    for F in "$STATE"/disk-said-*; do
        [ -f "$F" ] && [[ "$F" != *.tmp ]] || continue
        K="${{F##*/disk-said-}}"; [ -n "${{PASSED[$K]:-}}" ] && continue
        H=$(head -n 1 "$F"); D="" M="" S=""; [[ "$H" == "#"* ]] && IFS='|' read -r D M S _ <<< "${{H#\\#}}"
        M="${{M:-$D}}"; M="${{M:-disk}}"; S="${{S:-$K}}"
        while IFS= LC_ALL=C read -r L; do
            [[ -z "$L" || "$L" == "#"* ]] && continue
            [[ $'\\n'"${{NOW[$K]:-}}" == *$'\\n'"$L"$'\\n'* ]] && continue      # (named above)
            printf '%s %s\\n' "$K" "${{L//@DISK@/"$M ($S)"}}"
        done < "$F"
    done
}}
command -v smartctl >/dev/null || NOTCHK+=("every disk's SMART values: smartctl isn't installed")
mapfile -t DISKS < <(command -v smartctl >/dev/null && disk_keys)
(( ${{#DISKS[@]}} )) || ! command -v smartctl >/dev/null || NOTCHK+=("SMART: no disk here has any (a virtual machine's disks, SD cards), or the list of disks couldn't be read")
declare -A ALIKE=() ALIKE_OK=()      # (the key an older check used for this disk → how many disks it stood for, how many were read today)
for ROW in "${{DISKS[@]}}"; do
    read -r d ID SERIAL <<< "$ROW"
    OLD=$SERIAL; [ "$OLD" = - ] && OLD=$(basename "$d"); [ "$OLD" = "$ID" ] && OLD=""
    [ -n "$OLD" ] && ALIKE[$OLD]=$(( ${{ALIKE[$OLD]:-0}} + 1 ))
    DL=()
    # (one question, and none to a disk that's asleep: asking would spin it up — it's checked on a day it's awake;
    # -n standby,7: exit status 7 = it was asleep, left alone)
    # (-l error / -l selftest: only when the logs are read does smartctl's exit status report errors in them and a
    # failed self-test)
    A=$(smartctl -n standby,7 -H -A -l error -l selftest "$d" 2>/dev/null); HRC=$?
    K="$STATE/disk-checked-$ID"      # (by its key: the name sdb may be another disk tomorrow)
    if (( HRC == 7 )); then
        # (asleep at every daily check for a week — a backup disk that spins down early: woken once, so it's never
        # left unchecked for good)
        [ -n "$(find "$K" -mtime -7 2>/dev/null)" ] && {{ NOTCHK+=("$d: asleep"); continue; }}
        A=$(smartctl -H -A -l error -l selftest "$d" 2>/dev/null); HRC=$?
    fi
    # (a USB enclosure or adapter that doesn't pass SMART through by itself — external backup disks, the very ones
    # to watch: asked again the ways smartmontools lists for them)
    # ("Unknown USB bridge" exits 1, a device that can't be opened 2; 7 = asleep — it answered, the usual rule follows)
    if (( HRC != 7 && (HRC & 3) )); then
        for T in sat sntjmicron sntasmedia sntrealtek; do
            B=$(smartctl -d "$T" -n standby,7 -H -A -l error -l selftest "$d" 2>/dev/null); BRC=$?
            if (( BRC == 7 )); then
                [ -n "$(find "$K" -mtime -7 2>/dev/null)" ] && {{ HRC=7; break; }}
                B=$(smartctl -d "$T" -H -A -l error -l selftest "$d" 2>/dev/null); BRC=$?
            fi
            if (( ! (BRC & 3) )); then A="$B"; HRC=$BRC; break; fi
        done
        (( HRC == 7 )) && {{ NOTCHK+=("$d: asleep"); continue; }}      # (asleep, and checked within the week: left alone)
    fi
    INFO[$ID]="$d|$(lsblk -dno MODEL "$d" 2>/dev/null | head -n 1 | tr -d '|' | sed 's/ *$//')|$SERIAL|$(date +%F)"
    U="$STATE/disk-unreadable-$ID"
    if (( HRC & 3 )); then
        # (still unreadable: said once it's been so for a week — never left out without a word)
        [ -e "$U" ] || touch "$U" 2>/dev/null
        NOTCHK+=("$d: its SMART values can't be read")
        [ -z "$(find "$U" -mtime -7 2>/dev/null)" ] && found "$ID" "$d" "⚠️ @DISK@: its health (SMART) can't be read here for a week now — a USB enclosure that doesn't pass it through? It isn't being watched."
        continue
    fi
    rm -f "$U"
    # (bit 2 = a part of it couldn't be read: that's a check only when both the verdict — passed, or failed as the exit status says too —
    # and the values came)
    if (( ! (HRC & 4) )) || grep -q 'SMART Health Status: *OK' <<< "$A" ||
            {{ {{ grep -q 'self-assessment test result: PASSED' <<< "$A" || {{ (( HRC & 24 )) && grep -q 'self-assessment test result: FAILED' <<< "$A"; }}; }} && grep -qE '^(ID# ATTRIBUTE_NAME|Critical Warning:)' <<< "$A"; }}; then
        touch "$K" 2>/dev/null; PASSED[$ID]=1; [ -n "$OLD" ] && ALIKE_OK[$OLD]=$(( ${{ALIKE_OK[$OLD]:-0}} + 1 ))
    else NOTCHK+=("$d: only a part of its SMART values can be read"); fi
    # (exit status bit 3 = "SMART status: disk failing"; bits 0-2 = smartctl couldn't ask — not the disk's fault)
    (( HRC & 8 )) && DL+=("❌ @DISK@: SMART says the disk is failing — back it up and replace it")
    # (the other warnings smartctl's exit status carries — smartctl(8) RETURN VALUES)
    (( HRC & 16 )) && DL+=("❌ @DISK@: a SMART value that predicts failure is past its limit NOW — back it up and replace it")
    (( HRC & 64 )) && DL+=("⚠️ @DISK@: errors in its SMART error log — keep an eye on it (smartctl -l error @DISK@)")
    (( HRC & 128 )) && DL+=("❌ @DISK@: its last self-test FAILED — back it up and replace it (smartctl -l selftest @DISK@)")
    for pair in "5:reallocated sectors" "187:uncorrectable errors" "197:pending sectors" "198:offline-uncorrectable sectors" "199:cable (CRC) errors"; do
        id=${{pair%%:*}}; what=${{pair#*:}}
        v=$(awk -v id="$id" '$1==id{{print $10}}' <<< "$A" | head -1)
        [[ "$v" =~ ^[0-9]+$ ]] && [ "$v" -gt 0 ] && DL+=("⚠️ @DISK@: $v $what")
    done
    me=$(awk -F: '/Media and Data Integrity Errors/{{gsub(/[ ,]/,"",$2); print $2}}' <<< "$A")
    [[ "$me" =~ ^[0-9]+$ ]] && [ "$me" -gt 0 ] && DL+=("⚠️ @DISK@: $me NVMe media errors")
    cw=$(awk -F: '/Critical Warning/{{gsub(/ /,"",$2); print $2}}' <<< "$A")
    [ -n "$cw" ] && [ "$cw" != "0x00" ] && DL+=("❌ @DISK@: NVMe critical warning $cw")
    pu=$(awk -F: '/Percentage Used/{{gsub(/[ %]/,"",$2); print $2}}' <<< "$A")
    [[ "$pu" =~ ^[0-9]+$ ]] && [ "$pu" -ge 90 ] && DL+=("⚠️ @DISK@: the SSD has used $pu% of its rated writes — plan to replace it")
    for L in "${{DL[@]}}"; do found "$ID" "$d" "$L" "$OLD"; done
done
# (a note under the shared serial number, from before the disks were told apart: it ends once each of them was checked. Only one of the two is
# here today: which of them had it can't be told, so it stays)
for OLD in "${{!ALIKE[@]}}"; do [ -e "$STATE/disk-twins-$OLD" ] && (( ${{ALIKE[$OLD]}} < 2 )) && continue; [ "${{ALIKE[$OLD]}}" = "${{ALIKE_OK[$OLD]:-0}}" ] && PASSED[$OLD]=1; done
if command -v zpool >/dev/null; then
    Z=$(zpool status -x 2>/dev/null)
    if grep -q "no pools available" <<< "$Z"; then :
    elif [ -z "$Z" ]; then      # (no pool at all is said on the error output; without its module and a list of known pools there's none either)
        ZE=$(zpool status -x 2>&1 >/dev/null)
        grep -q "no pools available" <<< "$ZE" || {{ grep -qi "modules.*loaded" <<< "$ZE" && [ ! -e /etc/zfs/zpool.cache ]; }} ||
            NOTCHK+=("ZFS pools: zpool gave no answer")
    else
        mapfile -t BADP < <(grep -q "all pools are healthy" <<< "$Z" || {{ sed -n 's/^ *pool: //p' <<< "$Z" | grep . || echo; }})
        # (each pool that's here and isn't named was checked and is fine; an exported one, or one whose disk is away, isn't on this list)
        PASSED[zfs-pools]=1
        while IFS= LC_ALL=C read -r P; do [ -n "$P" ] && PASSED["zfs-$(tr -c 'A-Za-z0-9_.-' _ <<< "$P" | sed 's/_$//')"]=1; done < <(zpool list -H -o name 2>/dev/null)
        for P in "${{BADP[@]}}"; do
            PK=zfs-pools; T="$Z"
            [ -n "$P" ] && {{ PK="zfs-$(tr -c 'A-Za-z0-9_.-' _ <<< "$P" | sed 's/_$//')"
                T=$(awk -v p="$P" '/^ *pool: /{{n = $0; sub(/^ *pool: /, "", n); on = (n == p)}} on' <<< "$Z"); }}
            PASSED[$PK]=1; INFO[$PK]="ZFS pool $P||$P|$(date +%F)"
            found "$PK" "$P" "❌ ZFS: $(head -n 6 <<< "$T")"
        done
    fi
fi
if command -v btrfs >/dev/null; then
    # (one line per filesystem — once, even mounted at / and /home — and a mount path with a space in it decoded:
    # findmnt writes it as \x20, which btrfs couldn't open, so that disk was never checked)
    while LC_ALL=C read -r mraw FK; do
        m=$(printf '%b' "$mraw"); FK="btrfs-$(tr -cd 'A-Za-z0-9_.-' <<< "$FK")"; INFO[$FK]="Btrfs filesystem at $m||${{FK#btrfs-}}|$(date +%F)"
        ST=$(btrfs device stats "$m" 2>/dev/null); SRC=$?
        E=$(awk '$2!=0' <<< "$ST" | grep .)
        [ -n "$E" ] && found "$FK" "$m" "⚠️ Btrfs @DISK@ has errors: $(head -n 4 <<< "$E")"
        # data kept two ways at once (e.g. RAID1 and single): written while a disk was missing — those parts have
        # one copy only until converted back
        DF=$(btrfs filesystem df "$m" 2>/dev/null); DRC=$?
        MIX=$(awk -F'[,:]' '/^(Data|Metadata)/ && $0 !~ /used=0\\.00/ {{print $1}}' <<< "$DF" | sort | uniq -d | paste -sd ' ')
        [ -n "$MIX" ] && found "$FK" "$m" "⚠️ Btrfs @DISK@: some $MIX is stored with a different layout than the rest (written while a disk was missing?) - convert it back: btrfs balance start -dconvert=raid1,soft -mconvert=raid1,soft @DISK@ (use your layout)"
        if (( SRC == 0 && DRC == 0 )); then PASSED[$FK]=1; else NOTCHK+=("Btrfs $m: its error counters can't be read"); fi
    done < <(findmnt -rn -t btrfs -o TARGET,UUID | awk '{{k = ($2 == "" ? $1 : $2)}} !seen[k]++ {{print $1, k}}')
    # (one per filesystem: by its UUID — or by its path, when findmnt has no UUID for it)
fi
# (ext4 counts its own errors in its superblock, kept until it's checked with the disk unmounted: read from the kernel, no disk woken.
# An I/O error, a damaged folder or a bad cable shows here long before files are lost — and SMART may know nothing of it)
for X in /sys/fs/ext4/*/errors_count; do
    [ -e "$X" ] || continue
    XD="${{X%/errors_count}}"; XN="${{XD##*/}}"
    N=$(cat "$X" 2>/dev/null); [[ "$N" =~ ^[0-9]+$ ]] || {{ NOTCHK+=("ext4 /dev/$XN: its error count can't be read"); continue; }}
    XU=$(lsblk -no UUID "/dev/$XN" 2>/dev/null | head -n 1); FK="ext4-$(tr -cd 'A-Za-z0-9_.-' <<< "${{XU:-$XN}}")"
    XM=$(printf '%b' "$(findmnt -rn -o TARGET --source "/dev/$XN" 2>/dev/null | head -n 1)")
    INFO[$FK]="ext4 filesystem on /dev/$XN|$XM|${{XU:-$XN}}|$(date +%F)"
    PASSED[$FK]=1
    if (( N > 0 )); then
        F1=$(cat "$XD/first_error_time" 2>/dev/null); L1=$(cat "$XD/last_error_time" 2>/dev/null)
        W="⚠️ ext4 @DISK@ has recorded $N error(s)"
        [[ "$F1" =~ ^[1-9][0-9]*$ ]] && W+=", the first on $(date -d "@$F1" '+%F %R')"
        [[ "$L1" =~ ^[1-9][0-9]*$ && "$L1" != "$F1" ]] && W+=", the last on $(date -d "@$L1" '+%F %R')"
        W+=" — a failing disk or cable? Back it up first, then check it with the disk unmounted: e2fsck -f /dev/$XN (for the system disk, from a live USB). That check also resets the count"
        found "$FK" "/dev/$XN${{XM:+ ($XM)}}" "$W"
    fi
done
mapfile -t HELD < <(open_elsewhere)      # ("KEY warning": open, and not checked today)
SIG=$(printf '%s\\n' "${{SIGS[@]}}" "${{HELD[@]}}" | grep . | sort | md5sum | cut -c1-12)
BEFORE=$(cat "$STATE/disk-health.sig" 2>/dev/null)
[ "$1" = "--test" ] && MSG=("This is a test from backupmanager's disk health check on $(uname -n).") && SIG=test && HELD=()
if [ "$1" = "--dry-run" ]; then      # (only looks: what it finds counts as told after an alert)
    if [ ${{#MSG[@]}} -gt 0 ]; then printf '%s\\n' "${{MSG[@]}}"
    elif (( ${{#HELD[@]}} + ${{#NOTCHK[@]}} )); then echo "Nothing wrong on what could be checked."
    else echo "All disks look healthy."; fi
    (( ${{#HELD[@]}} )) && {{ echo; echo "Still open, not checked now:"; printf '  %s\\n' "${{HELD[@]#* }}"; }}
    (( ${{#NOTCHK[@]}} )) && {{ echo; echo "Not checked now:"; printf '  %s\\n' "${{NOTCHK[@]}}"; }}
    exit 0
fi
if [ "$SIG" != test ]; then
    # (what was reported before warnings were kept for each disk: the same ones aren't sent again)
    (( NEW )) && [ "$BEFORE" = "$(printf '%s\\n' "${{MSG[@]}}" | md5sum | cut -c1-12)" ] && {{ NEW=0; FRESH=(); }}
    remember      # (what passed is cleared; new warnings are written once they're handed over)
    if (( ! NEW )); then
        if (( ${{#MSG[@]}} + ${{#HELD[@]}} )); then      # (known already, or on something that wasn't checked: nothing to say)
            [ -n "$BEFORE" ] && printf '%s\\n' "$SIG" > "$STATE/disk-health.sig"; exit 0
        fi
        # (every warning ended with a check that passed: said once)
        [ -f "$STATE/disk-health.sig" ] && {{ bm_outbox "" "" "" ok || exit 0; }}; rm -f "$STATE/disk-health.sig"; exit 0
    fi
fi
TEXT=$(printf '%s\\n' "${{MSG[@]}}" | head -c 1800)
(( ${{#HELD[@]}} )) && TEXT+=$'\\n\\nStill open, not checked today (asleep, unplugged or unreadable):\\n'$(printf '%s\\n' "${{HELD[@]#* }}" | head -c 800)
SENT=0
# handed to your backupmanager (📮 outbox): it sends it on as you — Discord and the other services — and keeps
# trying for two days if they can't be reached
bm_outbox "🩺 Disk health problem on $(uname -n)" 15158332 "$TEXT" && SENT=1
# remembered once it's handed over (not handed over — no outbox yet: tried again tomorrow)
# (a test never replaces what was last reported: a real problem isn't sent again because of it)
if [ "$SENT" = 1 ]; then [ "$SIG" = test ] || {{ remember told; echo "$SIG" > "$STATE/disk-health.sig"; }}; else
    printf '%s\\n' "${{MSG[@]}}"; exit 1
fi
"""


def disks_connected() -> set[str] | None:
    """The keys (and serial numbers) of every disk, Btrfs filesystem and ZFS pool that's here now, as the daily check names them.
    None: it can't be told."""
    # (no disk with SMART left is an answer: an SD card or a virtual machine's disk is all that's here now. No block device at all isn't)
    rc, out = _run_quiet(["lsblk", "-dnpo", "NAME"], timeout=15)
    if rc != 0 or "/dev/" not in out:
        return None
    script = f"STATE={shlex.quote(str(DISK_STATE_DIR))}; BM_LOOK=1\n{DISK_KEYS_BASH}\ndisk_keys; echo done"
    rc, out = _run_quiet(["bash", "-c", script], timeout=30)
    if rc != 0 or not out.rstrip().endswith("done"):
        return None
    rows = [l.split() for l in out.splitlines() if l.startswith("/dev/") and len(l.split()) == 3]
    here = {x for r in rows for x in (r[1], r[0].rsplit("/", 1)[-1])}
    # (a note under the serial number two disks share: it may be about the one that isn't here, unless both are)
    here |= {r[2] for r in rows if sum(x[2] == r[2] for x in rows) > 1} - {"-"}
    rc, out = _run_quiet(["lsblk", "-rno", "UUID"], timeout=15)
    if rc != 0:
        return None
    here |= {f"btrfs-{u.strip()}" for u in out.split()}
    if shutil.which("zpool"):
        rc, out = _run_quiet(["zpool", "list", "-H", "-o", "name"], timeout=15)
        if rc == 0:
            here |= {"zfs-" + re.sub(r"[^A-Za-z0-9_.-]", "_", p) for p in out.splitlines() if p.strip()} | {"zfs-pools"}
        else:
            here |= {f.name[len("disk-said-"):] for f in DISK_STATE_DIR.glob("disk-said-zfs-*")}      # (couldn't look: counts as here)
    return here


def disks_away() -> list[dict]:
    """What has an open warning and isn't connected now: {key, name, serial, seen, lines}. Empty when that can't be told."""
    out = []
    try:
        files = [f for f in sorted(DISK_STATE_DIR.glob("disk-said-*")) if f.suffix != ".tmp"]
        here = disks_connected() if files else set()
        for f in files if here is not None else []:
            key = f.name[len("disk-said-"):]
            if key in here or not re.fullmatch(r"[A-Za-z0-9_.~-]+", key):
                continue
            text = f.read_text(errors="replace").splitlines()
            head = (text[0][1:].split("|") + [""] * 4)[:4] if text and text[0].startswith("#") else [""] * 4
            dev, model, serial, seen = (x.strip() for x in head)
            serial = key if serial in ("", "-") else serial
            name = model or (dev if not dev.startswith("/dev/") else "") or "Disk"
            lines = [l.replace("@DISK@", name) for l in text if l.strip() and not l.startswith("#")]
            out.append({"key": key, "name": name, "serial": serial, "seen": seen or time.strftime("%Y-%m-%d", time.localtime(f.stat().st_mtime)),
                        "lines": lines})
    except OSError:
        debug_swallowed("disks_away")
    return out


def forget_disk(key: str) -> tuple[bool, str]:
    """Drop the open warning of a disk that isn't connected (looked at once more). Needs cached sudo. Plugged in again, it's checked like any other."""
    if key not in {d["key"] for d in disks_away()}:
        return False, "It's connected now (or that can't be told), so nothing was changed. The next daily check looks at it."
    files = [str(DISK_STATE_DIR / f"disk-{what}-{key}") for what in ("said", "unreadable", "checked")]
    rc, out = _run_quiet(["sudo", "-n", "rm", "-f", "--", *files], timeout=30)
    return rc == 0, "" if rc == 0 else out.strip()[-300:]


# =========================================================================================
# --- 📅 SCHEDULE OVERVIEW: every timer and cron job over the next week, and what collides ---
# =========================================================================================
SCHED_DEFAULT_MIN = {"backup": 30, "prune": 20, "check": 60, "drill": 15, "sync": 10, "snapshot": 2, "config": 2,
                     "scrub": 180, "health": 2}


def _systemctl_show(unit: str, scope: str, props: list[str]) -> dict:
    cmd = ["systemctl"] + (["--user"] if scope == "user" else []) + ["show", unit] + [f"-p{p}" for p in props]
    rc, out = _run_quiet(cmd, timeout=10)
    return dict(l.split("=", 1) for l in out.splitlines() if "=" in l) if rc == 0 else {}


def oncalendar_problem(expr: str) -> str | None:
    """A schedule the timer can't run (a typo, 25:99): asked of systemd itself, before it's written — a bad one was
    saved, and the job then never ran on its schedule. 'manual' / empty / no systemd-analyze here: nothing to check."""
    e = (expr or "").strip()
    if not e or e.lower() == "manual" or not shutil.which("systemd-analyze"):
        return None
    rc, out = _run_quiet(["systemd-analyze", "calendar", e], timeout=10)
    # (only systemd's own "can't parse it" — a slow or busy computer (timeout) never refuses a good schedule)
    if rc != 0 and "Failed to parse" in out:
        return (f"'{e}' isn't a schedule systemd understands (e.g. daily, Mon *-*-* 02:00, *-*-* 01:30:00) — "
                "check it with: systemd-analyze calendar '…'")
    return None


def timer_schedule_problem(expr: str) -> str | None:
    """The same, where it's a timer that's asked for: empty or "manual" never runs."""
    return "Enter a schedule." if (expr or "").strip().lower() in ("", "manual") else oncalendar_problem(expr)


def _calendar_runs(expr: str, days: int = 7) -> list[float]:
    """Start times of an OnCalendar expression over the next 'days' days."""
    rc, out = _run_quiet(["systemd-analyze", "calendar", "--iterations=400", expr], timeout=15)
    runs, limit = [], time.time() + days * 86400
    for m in re.finditer(r"(?:Next elapse|Iteration #\d+): \w{3} (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)", out or ""):
        t = time.mktime(time.strptime(m.group(1), "%Y-%m-%d %H:%M:%S"))
        if t > limit:
            break
        runs.append(t)
    return runs


def _cron_runs(expr: str, days: int = 7) -> list[float]:
    f = expr.split()
    if len(f) != 5:
        return []
    mins, hrs = _cron_field_values(f[0], 0, 59), _cron_field_values(f[1], 0, 23)
    doms, mons, dows = _cron_field_values(f[2], 1, 31), _cron_field_values(f[3], 1, 12), _cron_field_values(f[4], 0, 7)
    if None in (mins, hrs, doms, mons, dows):
        return []
    dows = {d % 7 for d in dows}
    out, t0 = [], int(time.time() // 60 + 1) * 60
    for k in range(days * 1440):
        tm = time.localtime(t0 + k * 60)
        dow = (tm.tm_wday + 1) % 7
        dom_any, dow_any = f[2] == "*", f[4] == "*"
        day_ok = (tm.tm_mday in doms or dow in dows) if not (dom_any or dow_any) else \
            (tm.tm_mday in doms and dow in dows)
        if tm.tm_min in mins and tm.tm_hour in hrs and tm.tm_mon in mons and day_ok:
            out.append(t0 + k * 60)
            if len(out) > 500:
                break
    return out


def _last_duration_min(unit: str, scope: str) -> float | None:
    d = _systemctl_show(unit, scope, ["ExecMainStartTimestampMonotonic", "ExecMainExitTimestampMonotonic"])
    try:
        a, b = int(d.get("ExecMainStartTimestampMonotonic", 0)), int(d.get("ExecMainExitTimestampMonotonic", 0))
        return (b - a) / 60e6 if b > a > 0 else None
    except ValueError:
        return None


def schedule_items(state: dict) -> list[dict]:
    """Everything that runs by itself: which unit, what it touches, when it runs next week, how long it takes."""
    items: list[dict] = []

    def timer(unit: str, scope: str, what: str, kind: str, repos=(), reads=(), writes=()) -> None:
        d = _systemctl_show(f"{unit}.timer", scope, ["TimersCalendar", "ActiveState", "UnitFileState"])
        if not d or d.get("ActiveState") != "active":
            return
        m = re.search(r"OnCalendar=([^;]+?)\s*;", d.get("TimersCalendar", ""))
        if not m:
            return
        expr = m.group(1).strip()
        dur = _last_duration_min(f"{unit}.service", scope)
        items.append({"what": what, "kind": kind, "unit": unit, "scope": scope, "schedule": expr,
                      "runs": _calendar_runs(expr), "minutes": dur or SCHED_DEFAULT_MIN.get(kind, 15),
                      "measured": dur is not None, "repos": [r for r in repos if r], "reads": list(reads),
                      "writes": list(writes)})
    for j in state.get("restic_jobs", []):
        repos = [r["repo"] for r in restic_repos(j)]
        timer(f"restic-backup-{j['name']}", "user", f"Restic backup {j['name']}", "backup", repos, job_sources(j))
        timer(check_unit_base("restic", j), "user", f"Check of {j['name']}", "check", repos)
        timer(drill_unit_base("restic", j), "user", f"Restore drill of {j['name']}", "drill", repos)
    for j in state.get("backup_jobs", []):
        eng = j.get("engine", "borg")
        repos = [r["repo"] for r in restic_repos(j)]
        timer(backup_unit_base(eng, j["name"]), "user", f"{eng.capitalize()} backup {j['name']}", "backup", repos,
              job_sources(j))
        timer(check_unit_base(eng, j), "user", f"Check of {j['name']}", "check", repos)
        timer(drill_unit_base(eng, j), "user", f"Restore drill of {j['name']}", "drill", repos)
    for j in state.get("backrest_jobs", []):
        repos = [j.get("uri") or j.get("repo", "")]
        timer(br_unit_base(j), "system", f"Backrest plan {j.get('plan_id') or j['name']}", "backup", repos,
              j.get("paths") or [])
        timer(check_unit_base("backrest", j), "system", f"Check of {j['name']}", "check", repos)
    for j in state.get("snapshot_jobs", []):
        timer(snapshot_unit_base(j), "system", f"Snapshots {j['name']}", "snapshot")
    for j in state.get("cfgbak_jobs", []):
        timer(cfgbak_unit_base(j), "user", f"Config backup {j['name']}", "config")
    timer(DISK_HEALTH_UNIT, "system", "Disk health check", "health")
    rc, tl = _run_quiet(["systemctl", "list-timers", "--all", "--no-legend", "--plain"], timeout=10)
    for line in tl.splitlines() if rc == 0 else []:
        mm = re.search(r"((?:zfs-scrub-(?:monthly|weekly)@|btrfs-scrub@|" + re.escape(DISK_HEALTH_UNIT) +
                       r"-scrub-)\S+)\.timer", line)
        if mm:
            timer(mm.group(1), "system", f"Scrub ({mm.group(1).split('@')[-1].split('-scrub-')[-1]})", "scrub")
    for j in state.get("syncs", []):
        name = f"{'rsync' if j.get('tool') == 'rsync' else 'Sync'} {j.get('label') or j['id']}"
        rw = ([j["source"]] + sync_dests(j)) if j.get("mode") == "bisync" else sync_dests(j)
        if j.get("trigger") in ("cron-user", "cron-root") and j.get("schedule"):
            on_timer = sync_scheduler(j) == "timer"
            items.append({"what": name, "kind": "sync",
                          "unit": sync_timer_paths(j)[1].name if on_timer else f"cron ({j['id']})",
                          "scope": ("system" if j.get("trigger") == "cron-root" else "user") if on_timer else "cron",
                          "schedule": j["schedule"], "runs": _cron_runs(j["schedule"]), "minutes": 10, "measured": False,
                          "repos": [], "reads": [j["source"]], "writes": rw})
        elif j.get("trigger") == "realtime":
            items.append({"what": name, "kind": "sync", "unit": sync_unit_name(j), "scope": "user",
                          "schedule": "real time (on every change)", "runs": [], "minutes": 0, "measured": False,
                          "repos": [], "reads": [j["source"]], "writes": rw, "continuous": True})
    return items


def schedule_clashes(items: list[dict]) -> list[dict]:
    """Pairs (and crowds) of runs that overlap in time and get in each other's way."""
    runs = [(t, t + max(i["minutes"], 1) * 60, i) for i in items for t in i["runs"]]
    runs.sort(key=lambda x: x[0])
    clashes, seen = [], set()

    def touches(a: list[str], b: list[str]) -> bool:
        na, nb = [_norm(x) if x.startswith(("/", "~")) else x.rstrip("/") for x in a], \
            [_norm(x) if x.startswith(("/", "~")) else x.rstrip("/") for x in b]
        return any(x == y or _inside(x, y) or _inside(y, x) for x in na for y in nb)
    for i, (s1, e1, a) in enumerate(runs):
        crowd = [a]
        for s2, e2, b in runs[i + 1:]:
            if s2 >= e1:
                break
            crowd.append(b)
            if a is b:
                continue
            key = tuple(sorted((a["unit"], b["unit"])))
            why = ""
            if a["repos"] and b["repos"] and touches(a["repos"], b["repos"]):
                why = "both use the same repository — one waits for (or fails on) the other's lock"
            elif touches(a["reads"], b["writes"]) or touches(b["reads"], a["writes"]):
                why = "one backs up / syncs files while the other is changing them"
            elif {a["kind"], b["kind"]} & {"scrub"} and {a["kind"], b["kind"]} & {"backup", "check"}:
                why = "a scrub keeps the disks busy — the other runs much slower"
            if why and key not in seen:
                seen.add(key)
                clashes.append({"when": max(s1, s2), "a": a, "b": b, "why": why})
        heavy = [c for c in crowd if c["kind"] in ("backup", "check", "scrub", "drill")]
        names = tuple(sorted({c["unit"] for c in heavy}))
        if len(names) >= 3 and names not in seen:
            seen.add(names)
            clashes.append({"when": s1, "a": heavy[0], "b": None, "crowd": heavy,
                            "why": f"{len(names)} heavy jobs at once — they compete for disk, CPU and network"})
    for it in items:
        for c in clashes:
            if c["a"] is it or c.get("b") is it or it in c.get("crowd", []):
                it.setdefault("clash", c["why"])
    return clashes


def health_flag(r: dict) -> str:
    if r.get("off"):
        return "⏸"
    if r["last_ok"] is False or r.get("needs_repair") or "❌" in (r.get("check") or ""):
        return "❌"
    if r["stale"] or r.get("warned"):
        return "⚠️"
    if r.get("running"):   # (past its time, but its script is at work — a first copy that takes days)
        return "⏳"
    return "○" if r["last_time"] is None else "✅"


def home_check_cell(r: dict) -> str:
    """The home page's "Repository check" cell: a job with no check set up says so (🔕 when you chose not to be reminded)."""
    c = r.get("check") or ""
    j = r.get("job") or {}
    if c in ("", "never checked") and not (isinstance(j.get("check"), dict) and j["check"].get("enabled")):
        return "not set up" + (" 🔕" if "check" in (j.get("quiet") or []) else "")
    return c


def health_cell(r: dict) -> str:
    """Short text for a jobs table: ✅ ok 5h ago / ⚠️ overdue / ❌ last run failed / ○ never run."""
    f = health_flag(r)
    if f == "⏸":
        return "⏸ not checked (✅ What's Checked)"
    if f == "❌":
        if r.get("needs_repair"):
            return "❌ index damaged — ≡ Actions → Repair"
        return "❌ last run failed" if r["last_ok"] is False else "❌ " + next(
            x.strip() for x in r["check"].split("·") if "❌" in x).replace("❌", "").strip()
    if f == "⏳":
        return f"⏳ running, started {fmt_age((time.time() - r['running']) / 86400)}"
    if f == "⚠️" and not r["stale"]:   # (it ran, but left things out: 📄 the list is in Logs › Skipped files)
        return f"⚠️ made {fmt_age(r['age'])}, not everything — 📄 skipped files"
    if f == "⚠️" and r.get("broken"):
        return "⚠️ doesn't run: a file of it is empty — 🩺 Setup Doctor"
    if f == "⚠️":
        return "⚠️ overdue — never succeeded" if r["age"] is None else f"⚠️ overdue — last ok {fmt_age(r['age'])}"
    if f == "○":
        return "○ never run"
    return f"✅ ok {fmt_age(r['age'])}"


def size_cell(r: dict) -> str:
    if not r.get("size"):
        return "— (≡ Actions → Measure)"
    return human_size(r["size"]) + (f" ({r['growth']})" if r.get("growth") else "")


def health_cells(state: dict, kinds: tuple[str, ...]) -> dict[str, tuple[str, str]]:
    """{'kind:name': (health cell, size cell)} for the jobs of these kinds."""
    return {r["key"]: (health_cell(r), size_cell(r)) for r in backup_health(state, kinds)}


def size_growth(sz: dict) -> str:
    hist = sz.get("history") or []
    if len(hist) < 2:
        return ""
    (t0, b0), (t1, b1) = hist[0], hist[-1]
    days = max(1, round((t1 - t0) / 86400))
    d = b1 - b0
    return f"{'+' if d >= 0 else '−'}{human_size(abs(d))} in {days}d"


def fmt_age(days: float | None) -> str:
    if days is None:
        return "never"
    if days < 1 / 24:
        return "just now"
    if days < 1:
        return f"{int(days * 24)}h ago"
    return f"{days:.0f}d ago" if days >= 2 else "1d ago"


def health_report(state: dict) -> tuple[str, int]:
    rows = backup_health(state)
    bad = [r for r in rows if health_flag(r) in ("❌", "⚠️")]
    lines = []
    for r in rows:
        flag = health_flag(r)
        if flag == "⏸":
            lines.append(f"⏸ {r['name']} ({r['kind']}): not checked (switched off)")
            continue
        lines.append(f"{flag} {r['name']} ({r['kind']}): last success {fmt_age(r['age'])}"
                     + (f", size {human_size(r['size'])}" if r["size"] else "")
                     + (f" ({r['growth']})" if r["growth"] else "") + (f" — check {r['check']}" if r["check"] else "")
                     + (" — the last run skipped files (📄 Logs › Skipped files)" if r.get("warned") else ""))
    return "\n".join(lines) or "No backup jobs.", len(bad)


def month_runs(kind: str, job: dict, days: int = 31) -> tuple[int, int]:
    """(runs, failed runs) in the last `days` days, from the job's logs."""
    log_dir, slug = _job_logs(kind, job)
    cut = time.time() - days * 86400
    n = bad = 0
    try:
        pat = re.compile(rf"^{re.escape(slug)}-\d{{4}}-\d\d-\d\d")
        logs = [p for p in Path(log_dir).glob(f"{slug}-*.log") if pat.match(p.name) and p.stat().st_mtime >= cut]
    except OSError:
        return 0, 0
    for lp in logs:
        try:
            with open(lp, "rb") as fh:
                fh.seek(max(0, lp.stat().st_size - 6000))
                tail = fh.read().decode("utf-8", "replace")
        except OSError:
            continue
        if "SKIPPED:" in tail and "Completed" not in tail:
            continue
        n += 1
        if backup_log_verdict(tail) is False:      # (the script's own words — not a file's name that holds them)
            bad += 1
    return n, bad


def _growth_per_day(history: list) -> float | None:
    """Bytes per day from [time, size] points (least squares); None without at least a day of history."""
    pts = [(float(t), float(s)) for t, s in history or [] if s is not None]
    if len(pts) < 2 or pts[-1][0] - pts[0][0] < 86400:
        return None
    n = len(pts)
    mt, ms = sum(t for t, _ in pts) / n, sum(s for _, s in pts) / n
    den = sum((t - mt) ** 2 for t, _ in pts)
    return (sum((t - mt) * (s - ms) for t, s in pts) / den) * 86400 if den else None


_ABOUT_CACHE: dict[str, tuple[float, tuple[int | None, int | None]]] = {}


def _about_remote(dest: str) -> str | None:
    """The rclone remote whose free space `rclone about` can be asked for — None for local paths, restic's own
    backends (sftp: rest: s3: b2: azure: gs: swift:) and logins like user@host:path (Borg, rsync over SSH)."""
    d = (dest or "").strip()
    if d.startswith("rclone:"):
        d = d[len("rclone:"):]
    elif d.startswith(("sftp:", "rest:", "s3:", "b2:", "azure:", "gs:", "swift:", "ssh://")) or \
            re.match(r"^[^/:]*@[^/:]+:", d):
        return None
    m = re.match(r"^([A-Za-z0-9_.@ +-]+):", d)
    return m.group(1) if m and not d.startswith(("/", "~")) and shutil.which("rclone") else None


def _about(remote: str) -> tuple[int | None, int | None]:
    """(free, total) of an rclone remote, asked once per remote per 10 minutes."""
    hit = _ABOUT_CACHE.get(remote)
    if hit and time.time() - hit[0] < 600:
        return hit[1]
    rc, out = _run_quiet(["rclone", "about", "--json", f"{remote}:"], timeout=40)
    try:
        info = json.loads(out) if rc == 0 else {}
        res = ((int(info["free"]) if info.get("free") is not None else None),
               (int(info["total"]) if info.get("total") is not None else None))
    except (ValueError, TypeError, AttributeError, KeyError):
        res = (None, None)
    _ABOUT_CACHE[remote] = (time.time(), res)
    return res


def _free_bytes(dest: str) -> int | None:
    """Free space where a destination lives: local folders directly; rclone remotes when the provider says."""
    d = os.path.expanduser(dest or "")
    if d.startswith("/"):
        p = Path(d)
        for q in [p, *p.parents]:
            try:
                if q.exists():
                    return shutil.disk_usage(q).free
            except OSError:
                return None
        return None
    r = _about_remote(d)
    return _about(r)[0] if r else None


# ----- 📏 how big is it, how fast does it change, will it fit? -----
# per-use storage (no fixed size to fill): what the provider charges by, and its catches
PAY_PER_USE_TYPES = {"b2", "s3", "azureblob", "gcs", "swift", "oos", "storj", "qingstor", "cloudinary"}


def dest_space(dest: str, state: dict | None = None) -> tuple[int | None, int | None]:
    """(free, total) bytes where a destination lives — a local disk, or a remote whose provider reports it
    (rclone about), or under the limit you set for it (state given; the smaller of the two counts). (None, None) when
    it can't be known (most per-use storage without a limit)."""
    lim = limit_space(state, dest) if state else None
    rep = _dest_space_reported(dest)
    if lim and (rep[0] is None or lim[0] < rep[0]):
        return lim
    return rep


def _dest_space_reported(dest: str) -> tuple[int | None, int | None]:
    d = os.path.expanduser(dest or "")
    if d.startswith("/"):
        for q in [Path(d), *Path(d).parents]:
            try:
                if q.exists():
                    u = shutil.disk_usage(q)
                    return u.free, u.total
            except OSError:          # (a folder only root may look into)
                return None, None
        return None, None
    r = _about_remote(d)
    return _about(r) if r else (None, None)


def dest_not_mounted(dest: str) -> bool:
    """A local destination under /media, /mnt or /run/media whose drive isn't mounted right now (its space would be
    the system disk's, not the drive's)."""
    d = os.path.realpath(os.path.expanduser(dest or ""))
    if not d.startswith(("/media/", "/mnt/", "/run/media/")):
        return False
    q = d
    while q not in ("/", ""):
        try:
            if os.path.ismount(q):
                return q in ("/media", "/mnt", "/run/media", "/run")
        except OSError:
            return False
        q = os.path.dirname(q)
    return True


# kernel / memory file systems: never copied, and their sizes are made up (/proc/kcore says 128 TB)
PSEUDO_FS = {"proc", "sysfs", "devtmpfs", "tmpfs", "devpts", "cgroup", "cgroup2", "securityfs", "debugfs", "tracefs",
             "pstore", "bpf", "mqueue", "hugetlbfs", "configfs", "fusectl", "efivarfs", "autofs", "binfmt_misc", "ramfs",
             "nsfs", "rpc_pipefs", "squashfs", "overlay"}


def _pseudo_mounts() -> set[str]:
    out = set()
    try:
        for ln in Path("/proc/mounts").read_text(errors="surrogateescape").splitlines():
            f = ln.split()
            if len(f) >= 3 and f[2] in PSEUDO_FS:
                out.add(re.sub(r"\\([0-7]{3})", lambda x: chr(int(x.group(1), 8)), f[1]))
    except OSError:
        pass
    return out


def measure_tree(paths: list[str], skip: list[str] | None = None, budget: float = 30.0, cancel=None) -> dict:
    """One walk of the folders a job copies: total size and files, and what changed in the last 7 days (by
    modification time — nothing is read). Network / cloud drives mounted inside and the job's "Skip these" names
    are left out. {bytes, files, changed_bytes, changed_files, partial} — partial: stopped at the time budget."""
    deadline, week = time.time() + budget, time.time() - 7 * 86400
    out = {"bytes": 0, "files": 0, "changed_bytes": 0, "changed_files": 0, "partial": False}
    pats = [p for p in skip_patterns({"skip": skip or []}, "fnmatch")]
    for top in paths:
        top = os.path.realpath(os.path.expanduser(top))
        if not os.path.isdir(top):
            continue
        net_only = {m for m, _t in net_mounts_inside(os.path.dirname(top) or "/")}
        if top in net_only:
            out["partial"] = True       # (the folder itself is a network drive: not walked)
            continue
        # skipped INSIDE the walk (never the job's own folder — /tmp or a container's / can be one of these)
        nets = {m for m, _t in net_mounts_inside(top)} | {x for x in _pseudo_mounts() if x != top}
        seen_inodes: set[tuple[int, int]] = set()

        def skipped(rel: str, name: str) -> bool:
            for p in pats:
                if p.endswith("/**"):
                    continue
                if p.startswith("/") and fnmatch.fnmatch("/" + rel, p):
                    return True
                if not p.startswith("/") and (fnmatch.fnmatch(name, p) or fnmatch.fnmatch(rel, p)):
                    return True
            return False
        for root, dirs, files in os.walk(top, onerror=lambda e: None):
            if (cancel and cancel.is_set()) or time.time() > deadline:
                out["partial"] = True
                return out
            rel_root = os.path.relpath(root, top)
            rel_root = "" if rel_root == "." else rel_root
            dirs[:] = [d for d in dirs if os.path.join(root, d) not in nets and
                       not skipped(os.path.join(rel_root, d), d) and not os.path.islink(os.path.join(root, d))]
            for i, f in enumerate(files):
                if i % 2000 == 1999 and time.time() > deadline:
                    out["partial"] = True
                    return out
                if skipped(os.path.join(rel_root, f), f):
                    continue
                try:
                    st = os.lstat(os.path.join(root, f))
                except OSError:
                    continue
                if not stat.S_ISREG(st.st_mode):
                    continue
                if st.st_nlink > 1:            # a hard link: counted once
                    if (st.st_dev, st.st_ino) in seen_inodes:
                        continue
                    seen_inodes.add((st.st_dev, st.st_ino))
                out["bytes"] += st.st_size
                out["files"] += 1
                if st.st_mtime >= week:
                    out["changed_bytes"] += st.st_size
                    out["changed_files"] += 1
    return out


def dest_existing_bytes(place: str, timeout: int = 90) -> int | None:
    """How much is already in a sync's destination folder (from earlier copies): those files aren't copied again, so
    they need no more space. None: couldn't tell (not there yet, too slow, can't be listed)."""
    if is_rclone_remote(place) or is_ssh_location(place):
        rc, out = _run_quiet(["rclone", "size", "--json", place], timeout=timeout)
        try:
            return int(json.loads(out)["bytes"]) if rc == 0 else None
        except (ValueError, KeyError, TypeError):
            return None
    if not os.path.isdir(place):
        return None
    m = measure_tree([place], [])
    return None if m.get("partial") else m["bytes"]


def size_check(kind: str, m: dict, dests: list[tuple[str, int | None, int | None, str]],
               existing: dict | None = None) -> tuple[str, str]:
    """What to tell you about a job's size before it runs: ('ok' | 'warn', text). dests: (place, free, total,
    rclone type or ''). Backups with single copies (restic, Borg, Kopia) store changes only; tar and syncs copy
    whole files. existing: a sync's place → bytes already there (earlier copies: not copied again)."""
    existing = existing or {}
    at_least = "at least " if m.get("partial") else ""
    per_day = m["changed_bytes"] / 7
    lines = [f"📏 {at_least}{human_size(m['bytes'])} in {m['files']:,} files; about {human_size(per_day)} a day changes "
             f"(last 7 days: {m['changed_files']:,} files)."]
    sev = "ok"
    first = m["bytes"]
    for place, free, total, rtype in dests:
        first = m["bytes"]
        have = existing.get(place)
        if have:          # (already there from earlier copies: not copied again — only what's missing needs room)
            first = max(0, m["bytes"] - have)
            lines.append(f"ℹ️ {place}: {human_size(have)} is there already (earlier copies) — about "
                         f"{at_least}{human_size(first)} still to copy.")
        if free is not None:
            left = free - first
            pct = (left / total * 100) if total else None
            dedup = kind in ("restic", "borg", "kopia", "backrest")
            if left < 0:
                sev = "warn"
                lines.append(f"⚠️ {place}: only {human_size(free)} free — the first copy ({at_least}{human_size(first)}) "
                             + ("may not fit (it's usually smaller: compressed, identical data stored once, your "
                                "excludes left out — but check). " if dedup else "won't fit. ") +
                             "Choose a bigger place, skip / exclude big folders, or free space there first.")
            elif pct is not None and pct < 10:
                sev = "warn"
                lines.append(f"⚠️ {place}: {human_size(free)} free — after the first copy less than 10% is left "
                             f"({human_size(left)}). It fills up soon; keep fewer old backups or pick a bigger place.")
            else:
                lines.append(f"✅ {place}: {human_size(free)} free" + (f" of {human_size(total)}" if total else "") + ".")
        elif rtype in PAY_PER_USE_TYPES:
            lines.append(f"💳 {place}: pay-per-use storage — about {human_size(first)} stored to start with, plus what "
                         "changes. Every upload and download is a billed request there too, so many small files cost "
                         "more than few big ones." + (" Old file versions are kept (and billed) unless a lifecycle "
                                                     "rule removes them." if rtype == "b2" else "") +
                         (" Each run copies whole changed files (a backup with restic stores only the changed "
                          "pieces, packed — usually much cheaper there)." if kind in ("sync", "tar") else ""))
        elif rtype == "unmounted":
            lines.append(f"❔ {place}: its drive isn't plugged in / mounted right now — the space can't be checked.")
        else:
            lines.append(f"❔ {place}: its free space can't be read from here.")
    if kind == "tar" and dests:
        lines.append(f"ℹ️ tar writes the whole {at_least}{human_size(first)} at every run (no single copies) — "
                     "keep that in mind for how many runs you keep.")
    return sev, "\n".join(lines)


def sync_dests_low_on_space(state: dict, below: float = 0.10) -> list[tuple[str, int, int]]:
    """Places sync jobs copy to that have less than 10% free (their growth isn't recorded, so the plain level is what
    counts): (place, free, total). Drives that aren't plugged in are left alone; one line per disk / remote."""
    out, seen = [], set()
    for j in state.get("syncs", []):
        for d in sync_dests(j) + ([j["source"]] if j.get("mode") == "bisync" else []):
            if is_ssh_location(d) or dest_not_mounted(d):
                continue
            bare = d.removeprefix("rclone:")
            key = bare.split(":", 1)[0] + ":" if is_rclone_remote(bare) else None
            if key is None:
                try:
                    key = str(os.stat(next(q for q in [Path(os.path.expanduser(d)), *Path(os.path.expanduser(d)).parents]
                                           if q.exists())).st_dev)
                except (OSError, StopIteration):
                    continue
            if key in seen:
                continue
            seen.add(key)
            free, total = dest_space(d)
            if free is not None and total and free / total < below:
                out.append((d, free, total))
    return out


def disk_forecast(state: dict, remote: bool = False, growing_only: bool = False) -> list[dict]:
    """When does each job's (first) destination run out of space at the current growth? Soonest first."""
    out = []
    sizes = state.get("repo_sizes") or {}
    for kind, job in all_jobs(state):
        if kind not in ("restic", "borg", "kopia", "tar", "backrest"):
            continue
        key = f"{kind}:{job['name']}"
        e = sizes.get(key) or {}
        rate = _growth_per_day(e.get("history"))
        dest = job.get("uri") if kind == "backrest" else restic_repos(job)[0]["repo"]
        if not remote and not os.path.expanduser(dest or "").startswith("/"):
            continue
        if growing_only and not (rate and rate > 0):
            continue            # (nothing to forecast: no need to ask the provider)
        # (its drive isn't mounted: the free space found there would be the system disk's)
        free = None if str(dest).startswith(("/", "~")) and dest_not_mounted(dest) else _free_bytes(dest)
        days = (free / rate) if (free is not None and rate and rate > 0) else None
        out.append({"kind": kind, "job": job, "name": job.get("plan_id") or job["name"], "dest": dest,
                    "free": free, "rate": rate, "days": days, "size": e.get("bytes")})
    return sorted(out, key=lambda r: (r["days"] is None, r["days"] or 0))


def forecast_text(rows: list[dict]) -> str:
    lines = []
    for r in rows:
        if r["days"] is not None:
            lines.append(f"{'❌' if r['days'] < 14 else '⚠️' if r['days'] < 60 else '✅'} {r['name']} → {r['dest']}: "
                         f"full in about {int(r['days'])} days ({human_size(r['free'])} free, growing "
                         f"{human_size(r['rate'])}/day)")
        elif r["free"] is not None:
            lines.append(f"✅ {r['name']} → {r['dest']}: {human_size(r['free'])} free (not growing, or not measured "
                         "long enough yet)")
    return "\n".join(lines) or "No destination with enough size history yet (sizes are measured after backups)."


# ----- 📐 your own storage limits (the owner, 2026-12-14): pay-per-use storage (Backblaze B2, S3, Wasabi…) has no
# size of its own to report, so the space left there = the limit you set − what your backups there measure. A warning,
# never a stop: only the provider's own caps (B2: Caps & Alerts) stop a bill.
def dest_place(dest: str) -> str | None:
    """The storage a destination lives in, as one key for a limit: b2:<bucket>, s3:<host>/<bucket>, rclone:<remote>,
    sftp:<host>… — None for a local folder (its disk's real free space is known). Never a login or password."""
    d = (dest or "").strip()
    if not d or d.startswith(("/", "~")):
        return None
    m = re.match(r"^rclone:([^:/]+):", d)
    if m:       # (remote,key=VALUE:path — the part after "," can be a secret: never kept)
        return f"rclone:{m.group(1).split(',', 1)[0]}"
    m = re.match(r"^(b2|azure|gs|swift):([^:/]+)", d)
    if m:
        return f"{m.group(1)}:{m.group(2)}"
    m = re.match(r"^s3:(?:https?://)?([^/]+)/([^/]+)", d)
    if m:
        return f"s3:{m.group(1)}/{m.group(2)}"
    m = re.match(r"^(sftp|rest):(?://)?(?:https?://)?(?:[^@/]*@)?([^:/]+)", d)
    if m:
        return f"{m.group(1)}:{m.group(2)}"
    m = re.match(r"^ssh://(?:[^@/]*@)?([^/:]+)", d) or re.match(r"^[^/:@]*@([^/:]+):", d)
    if m:
        return f"ssh:{m.group(1)}"
    m = re.match(r"^([A-Za-z0-9_.+-]+):", d)      # (a bare rclone remote: remote:path)
    return f"rclone:{m.group(1)}" if m else None


def _backup_dests(kind: str, job: dict) -> list[str]:
    return [d.get("uri", "") for d in br_dests(job)] if kind == "backrest" else \
        [r["repo"] for r in restic_repos(job) if not r.get("disabled")]


BACKUP_KINDS = ("restic", "borg", "kopia", "tar", "backrest")


def backup_places(state: dict) -> dict[str, list[str]]:
    """Every storage place your backups use → the jobs in it."""
    out: dict[str, list[str]] = {}
    for kind, job in all_jobs(state):
        if kind in BACKUP_KINDS:
            for d in _backup_dests(kind, job):
                k = dest_place(d)
                if k and (job.get("plan_id") or job["name"]) not in out.setdefault(k, []):
                    out[k].append(job.get("plan_id") or job["name"])
    return out


def place_usage(state: dict, key: str) -> dict:
    """What your backups in one place measure: {used, rate (bytes/day, all of them together), jobs, unmeasured}.
    (A job's size is its repository's as last measured — about the same at each of its destinations.)"""
    sizes = state.get("repo_sizes") or {}
    out = {"used": 0, "rate": 0.0, "jobs": [], "unmeasured": []}
    per_repo: dict[str, tuple[int, float]] = {}   # (each repository once: plans sharing one count it once; a job with
    for kind, job in all_jobs(state):             # two repositories there counts both)
        if kind not in BACKUP_KINDS:
            continue
        here = [d for d in _backup_dests(kind, job) if dest_place(d) == key]
        if not here:
            continue
        name = job.get("plan_id") or job["name"]
        e = sizes.get(f"{kind}:{job['name']}") or {}
        out["jobs"].append(name)
        if not e.get("bytes"):
            out["unmeasured"].append(name)
            continue
        rate = max(0.0, _growth_per_day(e.get("history")) or 0.0)
        for d in here:
            b, r = per_repo.get(d.rstrip("/"), (0, 0.0))
            per_repo[d.rstrip("/")] = (max(b, int(e["bytes"])), max(r, rate))
    out["used"] = sum(b for b, _r in per_repo.values())
    out["rate"] = sum(r for _b, r in per_repo.values())
    return out


def limit_space(state: dict | None, dest: str) -> tuple[int, int] | None:
    """(free, limit) under the limit you set for the place a destination is in; None without one."""
    key = dest_place(dest)
    lim = ((state or {}).get("dest_limits") or {}).get(key) if key else None
    if not lim:
        return None
    return int(lim) - place_usage(state, key)["used"], int(lim)


def limit_rows(state: dict) -> list[dict]:
    out = []
    for key, lim in sorted((state.get("dest_limits") or {}).items()):
        if not lim:
            continue
        u = place_usage(state, key)
        free = int(lim) - u["used"]
        out.append({"place": key, "limit": int(lim), **u, "free": free, "pct": u["used"] / int(lim) * 100,
                    "days": (free / u["rate"]) if (u["rate"] > 0 and free > 0) else None})
    return out


def limit_level(r: dict) -> int:
    """0 fine, 1 full within 3 weeks, 2 at 90 % or more, 3 over the limit."""
    return 3 if r["pct"] >= 100 else 2 if r["pct"] >= 90 else 1 if (r["days"] is not None and r["days"] < 21) else 0


def limit_text(rows: list[dict]) -> str:
    lines = []
    for r in rows:
        flag = ("❌", "⚠️", "⚠️", "✅")[3 - limit_level(r)]
        line = (f"{flag} {r['place']}: {size_dec(r['used'])} of your {size_dec(r['limit'])} limit "
                f"({r['pct']:.0f} %)")
        if r["pct"] >= 100:
            line += f" — {size_dec(-r['free'])} over"
        elif r["days"] is not None:
            line += f" — full in about {int(r['days'])} days (growing {size_dec(r['rate'])}/day)"
        line += f"\n     {len(r['jobs'])} backup(s) there: {', '.join(r['jobs'])}"
        if r["unmeasured"]:
            line += (f"\n     not measured yet: {', '.join(r['unmeasured'])} (restic and Kopia are measured daily; "
                     "Borg and root's plans with 📏 Measure Sizes on their page)")
        lines.append(line)
    return "\n".join(lines)


def size_dec(n: int | float) -> str:
    """A size in 1000-based units, the way storage providers count and bill (1 TB = 10¹² bytes): a limit typed as
    "2 TB" is shown as 2 TB — never as 1.8 TB (1024-based), which saved again would shrink it."""
    n = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1000:
            return f"{n:.4g} {unit}"
        n /= 1000
    return f"{n:.4g} PB"


def parse_size_bytes(text: str) -> int | None:
    """'2 TB', '500GB', '1.5 TiB', '800 G' → bytes (TB/GB = 1000-based, as storage providers count; TiB/GiB =
    1024-based). None when it isn't a size."""
    m = re.match(r"^\s*(\d+(?:[.,]\d+)?)\s*([kmgtp]?)(i?)b?\s*$", (text or "").strip(), re.I)
    if not m:
        return None
    n = float(m.group(1).replace(",", "."))
    p = "kmgtp".find(m.group(2).lower()) + 1 if m.group(2) else 0
    return int(n * ((1024 if m.group(3) else 1000) ** p)) or None


def src_size_text(state: dict) -> str:
    """What each backup copies, as last measured on this computer (sources, not the repository)."""
    src = state.get("src_sizes") or {}
    sizes = state.get("repo_sizes") or {}
    lines = []
    for kind, job in all_jobs(state):
        if kind not in BACKUP_KINDS:
            continue
        key = f"{kind}:{job['name']}"
        s, r = src.get(key) or {}, sizes.get(key) or {}
        if not s.get("bytes") and not r.get("bytes"):
            continue
        lines.append(f"• {job.get('plan_id') or job['name']}: "
                     + (f"copies {'at least ' if s.get('partial') else ''}{human_size(s['bytes'])} in "
                        f"{s.get('files', 0):,} files" if s.get("bytes") else "its folders not measured yet")
                     + (f" → its backup holds {human_size(r['bytes'])} (all versions, compressed)" if r.get("bytes")
                        else ""))
    return "\n".join(lines)


SIZE_MAX_AGE = 20 * 3600


def refresh_sizes(state: dict, budget: float = 1200.0) -> int:
    """The daily look (in the health check, as you): sizes older than ~a day measured again — your own restic and
    Kopia repositories (a read of their index; on B2 a few cheap API calls, never a bucket listing), tar archives in a
    local folder, and the folders each backup copies (≤ 30 s each). Root's plans and Borg (it would hold a lock a
    running backup waits for) only when you press 📏. Returns how many were measured."""
    t0, n, now = time.monotonic(), 0, time.time()
    sizes, srcs = state.setdefault("repo_sizes", {}), state.setdefault("src_sizes", {})
    for kind, job in all_jobs(state):
        if kind not in ("restic", "kopia", "tar") or time.monotonic() - t0 > budget:
            continue
        key = f"{kind}:{job['name']}"
        if now - float((sizes.get(key) or {}).get("time") or 0) < SIZE_MAX_AGE:
            continue
        repos = restic_repos(job)
        if not repos or (kind == "tar" and not repos[0]["repo"].startswith("/")):
            continue
        if kind in ("restic", "kopia") and not os.access(repos[0].get("password_file") or "", os.R_OK):
            continue    # (a root job's password: not yours to read)
        left = budget - (time.monotonic() - t0)
        if left < 30:
            break
        size = measure_repo_size(kind, job, timeout=int(min(300, left)))   # (one stuck remote never holds the rest)
        if size:
            record_repo_size(state, key, size)
            n += 1
    for kind, job in all_jobs(state):
        if kind not in BACKUP_KINDS or kind == "backrest" or time.monotonic() - t0 > budget:
            continue
        key = f"{kind}:{job['name']}"
        if now - float((srcs.get(key) or {}).get("time") or 0) < SIZE_MAX_AGE:
            continue
        paths = [p for p in job_sources(job) if p.startswith("/")]
        if paths:
            m = measure_tree(paths, [], budget=30.0)
            srcs[key] = {"bytes": m["bytes"], "files": m["files"], "partial": m["partial"], "time": now}
            n += 1
    return n


def limit_alerts(state: dict) -> None:
    """Told once per step (near full in 3 weeks → 90 % → over), again only after it went back down."""
    told = state.setdefault("limit_alerted", {})
    host = socket.gethostname()
    for r in limit_rows(state):
        lv = limit_level(r)
        if lv > int(told.get(r["place"], 0)):
            send_notifications(state, ("❌ Over your storage limit" if lv == 3 else "⚠️ Near your storage limit")
                               + f" — {r['place']} ({host})",
                               limit_text([r]) + "\n\nThis is the limit you set in backupmanager (🛟 Recovery "
                               "Scorecard › 💾 When Do the Destinations Fill Up?). Backups keep running: raise the "
                               "limit, keep fewer old versions, or move a backup elsewhere.",
                               ok=False, source="Storage limit", report=(rep := {}))
            if not rep.get("sent"):
                continue        # (nobody got it — no network after a boot, nobody logged in, no service set up yet: tried again tomorrow)
            told[r["place"]] = lv
        elif lv == 0 and r["pct"] < 85:
            told[r["place"]] = 0
    for k in [k for k in told if k not in (state.get("dest_limits") or {})]:
        told.pop(k)



