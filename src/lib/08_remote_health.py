# =========================================================================================
# --- 🛰 YOUR OTHER COMPUTERS' BACKUP TIMERS over SSH (for the recovery scorecard; the live health dashboard is an add-on) ---
# =========================================================================================
FLEET_PROBE = r"""
echo "HOST=$(hostname 2>/dev/null || cat /proc/sys/kernel/hostname)"
echo "NOW=$(date +%s)"
echo "UP=$(cut -d. -f1 /proc/uptime 2>/dev/null)"
V=""
for f in "$HOME/backupmanager/backupmanager.py" "$HOME/Downloads/backupmanager/backupmanager.py" \
         "$HOME/.local/bin/backupmanager" /opt/backupmanager/backupmanager.py "$(command -v backupmanager 2>/dev/null)"; do
  [ -n "$f" ] && [ -r "$f" ] || continue
  V=$(sed -n 's/^APP_VERSION = "\([^"]*\)".*/\1/p' "$f" 2>/dev/null | head -n 1)
  [ -n "$V" ] && break
done
echo "BMVER=$V"
[ -r "$HOME/.config/backupmanager/state.json" ] && echo "BMCFG=1"
for scope in user system; do
  if [ "$scope" = user ]; then S="systemctl --user"; else S="systemctl"; fi
  for u in $($S list-units --all --plain --no-legend --type=service 'restic-backup-*' 'borg-backup-*' \
             'kopia-backup-*' 'tar-backup-*' 'rclone-sync-*' 'rclone-mount-*' 'backupmanager-*' \
             'rclone-tui-snap-*' 2>/dev/null | awk '{print $1}'); do
    P=$($S show -p ActiveState -p Result -p ExecMainStatus -p ExecMainExitTimestamp "$u" 2>/dev/null | tr '\n' '|')
    TS=$($S show -p ExecMainExitTimestamp --value "$u" 2>/dev/null)
    T=""; [ -n "$TS" ] && T=$(date -d "$TS" +%s 2>/dev/null)
    echo "UNIT=$scope|$u|$T|$P"
  done
  echo "FAILED_$scope=$($S --failed --plain --no-legend 2>/dev/null | grep -c .)"
done
# (busybox's df knows no -l and -x, and says nothing then: the plain one, real disks only. A squashfs system image is always 100% full)
# (a share that doesn't answer makes the plain df wait for ever; an old busybox's timeout wants -t: then without)
T=""; timeout 8 true >/dev/null 2>&1 && T="timeout 8"
D=$($T df -P -k -l -x tmpfs -x devtmpfs -x squashfs -x overlay -x efivarfs -x iso9660 -x udf -x erofs 2>/dev/null)
[ -n "$D" ] || D=$($T df -P -k 2>/dev/null | awk 'm{if ($3 == "squashfs") sq[$2] = 1; next} FNR == 1 || $1 ~ /^\// && !($6 in sq)' m=1 /proc/mounts m=0 -)
echo "$D" | awk 'NR>1 && $2>0{print "DISK=" $6 "|" int(100*$3/$2)}'
"""
FLEET_STALE_DAYS = 3


def _fleet_kind(unit: str) -> str:
    for pre, kind in (("restic-backup-", "backup"), ("borg-backup-", "backup"), ("kopia-backup-", "backup"),
                      ("tar-backup-", "backup"), ("backupmanager-backrest-", "backup"), ("rclone-sync-", "sync"),
                      ("rclone-mount-", "mount"), ("rclone-tui-snap-", "snapshot"), ("backupmanager-cfgbak-", "backup")):
        if unit.startswith(pre):
            return kind
    return "other"


def parse_fleet(out: str) -> dict:
    d: dict = {"units": [], "disks": [], "failed": 0, "version": "", "configured": False, "host": "", "now": 0, "up": 0}
    for line in out.splitlines():
        k, _, v = line.partition("=")
        if k == "HOST":
            d["host"] = v.strip()
        elif k == "NOW":
            d["now"] = int(v or 0) if v.strip().isdecimal() else 0
        elif k == "UP":
            d["up"] = int(v) if v.strip().isdecimal() else 0
        elif k == "BMVER":
            d["version"] = v.strip()
        elif k == "BMCFG":
            d["configured"] = True
        elif k.startswith("FAILED_"):
            d["failed"] += int(v) if v.strip().isdecimal() else 0
        elif k == "DISK":
            mp, _, pct = v.rpartition("|")
            if pct.isdecimal():
                d["disks"].append((mp, int(pct)))
        elif k == "UNIT":
            scope, unit, ts, rest = (v.split("|", 3) + ["", "", "", ""])[:4]
            props = dict(x.split("=", 1) for x in rest.split("|") if "=" in x)
            d["units"].append({"scope": scope, "unit": unit, "kind": _fleet_kind(unit),
                               "end": int(ts) if ts.isdecimal() else 0, "active": props.get("ActiveState", ""),
                               "result": props.get("Result", ""), "status": props.get("ExecMainStatus", "")})
    return d


def fleet_summary(d: dict) -> dict:
    """What a dashboard row says: ok / needs a look, and why."""
    now = d.get("now") or time.time()
    backups = [u for u in d["units"] if u["kind"] in ("backup", "sync", "snapshot")]
    bad = [u for u in d["units"] if u["active"] == "failed" or (u["result"] not in ("", "success") and
                                                                 u["kind"] != "mount")]
    mounts_down = [u for u in d["units"] if u["kind"] == "mount" and u["active"] != "active"]
    ends = [u["end"] for u in backups if u["end"] and u["result"] in ("", "success")]
    newest = max(ends) if ends else 0
    oldest = min(ends) if ends else 0
    stale = [u for u in backups if u["kind"] == "backup" and u["end"] and now - u["end"] > FLEET_STALE_DAYS * 86400]
    # (no end time: it hasn't finished once since that computer started — it counted as neither old nor failed: "all good")
    never = [u for u in backups if u["kind"] == "backup" and not u["end"] and u["active"] not in ("active", "activating", "failed")]
    full = [(m, p) for m, p in d["disks"] if p >= 90]
    why = []
    if bad:
        why.append(f"{len(bad)} job(s) failed")
    if stale:
        why.append(f"{len(stale)} backup(s) older than {FLEET_STALE_DAYS} days")
    if never and (d.get("up", 0) > FLEET_STALE_DAYS * 86400 or (
            not 0 < d.get("up", 0) < 26 * 3600 and len(never) == len([u for u in backups if u["kind"] == "backup"]))):
        days = d.get("up", 0) // 86400
        why.append(f"{len(never)} backup(s) haven't run since it started" + (f" ({days} days ago)" if days else ""))
    if mounts_down:
        why.append(f"{len(mounts_down)} mount(s) down")
    if full:
        why.append("disk " + ", ".join(f"{m} {p}%" for m, p in full[:2]))
    if d["failed"] and not bad:
        why.append(f"{d['failed']} failed service(s)")
    if not backups:
        why.append("no backup jobs found")
    grade = "✅" if not why else ("❌" if bad or not backups else "🟡")
    return {"grade": grade, "why": "; ".join(why) or "all good", "jobs": len(backups), "bad": bad, "stale": stale,
            "newest": newest, "oldest": oldest, "disk": max((p for _m, p in d["disks"]), default=0), "now": now}


def fetch_fleet(h: dict | None) -> dict:
    try:
        cmd = ["bash", "-c", FLEET_PROBE] if h is None else remote_ssh(h, FLEET_PROBE, batch=True)
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=40)
    except subprocess.TimeoutExpired:
        return {"error": "timed out"}
    except OSError as e:
        return {"error": str(e)}
    if h is not None and res.returncode == 255:
        err = res.stderr.lower()
        if ssh_key_changed(err):
            return {"error": "⚠️ its host key changed — reinstalled? If not, look at it before you log in"}
        return {"error": "needs a key login (set it up on the SSH page)"
                if ("permission denied" in err or "password" in err or "publickey" in err) else "unreachable"}
    d = parse_fleet(res.stdout)
    if not d["now"]:
        return {"error": (res.stderr.strip().splitlines() or ["no answer"])[-1][:120]}
    d["time"] = time.time()
    return d
