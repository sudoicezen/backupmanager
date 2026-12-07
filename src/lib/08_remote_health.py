# =========================================================================================
# --- REMOTE HEALTH MONITOR (CPU, memory, disks, network, GPU over SSH) ---
# =========================================================================================
HEALTH_PROBE = r"""
cpu() { awk '/^cpu /{t=0; for(i=2;i<=NF;i++) t+=$i; print t, $5+$6}' /proc/stat; }
net() { awk 'NR>2{gsub(":", " "); print $1, $2, $10}' /proc/net/dev; }
C1=$(cpu); N1=$(net); sleep 1; C2=$(cpu); N2=$(net)
echo "HOST=$(hostname 2>/dev/null || cat /proc/sys/kernel/hostname)"
echo "UPTIME=$(cut -d. -f1 /proc/uptime)"
echo "LOAD=$(cut -d' ' -f1-3 /proc/loadavg)"
echo "CPUS=$(grep -c ^processor /proc/cpuinfo)"
echo "CPU=$C1 $C2"
awk '/^(MemTotal|MemAvailable|SwapTotal|SwapFree):/{sub(":", "", $1); print "MEM_" $1 "=" $2}' /proc/meminfo
T=""; command -v timeout >/dev/null 2>&1 && T="timeout 8"
$T df -P -k -l -x tmpfs -x devtmpfs -x squashfs -x overlay -x efivarfs 2>/dev/null | awk 'NR>1{print "DISK=" $6 "|" $2 "|" $3}' \
  || $T df -P -k 2>/dev/null | awk 'NR>1 && $1 ~ /^\//{print "DISK=" $6 "|" $2 "|" $3}'
echo "$N1" | sed 's/^/NET1=/'
echo "$N2" | sed 's/^/NET2=/'
if command -v nvidia-smi >/dev/null 2>&1; then
  nvidia-smi --query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu --format=csv,noheader,nounits 2>/dev/null | sed 's/^/NVGPU=/'
fi
for d in /sys/class/drm/card[0-9]*/device; do
  [ -r "$d/gpu_busy_percent" ] || continue
  echo "AMDGPU=$(cat $d/gpu_busy_percent 2>/dev/null)|$(cat $d/mem_info_vram_used 2>/dev/null)|$(cat $d/mem_info_vram_total 2>/dev/null)|$(cat $d/product_name 2>/dev/null)"
done
for d in /sys/class/drm/card[0-9]*/device; do
  [ "$(cat $d/vendor 2>/dev/null)" = "0x8086" ] && { echo "INTELGPU=1"; break; }
done
M=0; for z in /sys/class/thermal/thermal_zone*/temp; do [ -r "$z" ] && v=$(cat "$z") && [ "$v" -gt "$M" ] 2>/dev/null && M=$v; done
echo "TEMP=$M"
"""


def parse_health(out: str) -> dict:
    h: dict = {"disks": [], "gpus": [], "net": {}, "mem": {}}
    n1: dict = {}
    n2: dict = {}
    for line in out.splitlines():
        k, _, v = line.partition("=")
        v = v.strip()
        try:
            if k == "HOST":
                h["host"] = v
            elif k == "UPTIME":
                h["uptime"] = int(v or 0)
            elif k == "LOAD":
                h["load"] = v
            elif k == "CPUS":
                h["cpus"] = int(v or 1)
            elif k == "CPU":
                t1, i1, t2, i2 = (float(x) for x in v.split())
                h["cpu"] = max(0.0, min(100.0, 100.0 * (1 - (i2 - i1) / (t2 - t1)))) if t2 > t1 else 0.0
            elif k.startswith("MEM_"):
                h["mem"][k[4:]] = int(v.split()[0]) * 1024 if v.split() else 0
            elif k == "DISK":
                mp, tot, used = v.split("|")
                if int(tot) > 0:
                    h["disks"].append({"mount": mp, "total": int(tot) * 1024, "used": int(used) * 1024})
            elif k in ("NET1", "NET2"):
                f = v.split()
                if len(f) >= 3:
                    (n1 if k == "NET1" else n2)[f[0]] = (int(f[1]), int(f[2]))
            elif k == "NVGPU":
                f = [x.strip() for x in v.split(",")]
                h["gpus"].append({"name": f[0], "util": float(f[1]), "mem_used": float(f[2]) * 1048576,
                                  "mem_total": float(f[3]) * 1048576, "temp": f[4] if len(f) > 4 else ""})
            elif k == "AMDGPU":
                f = v.split("|")
                h["gpus"].append({"name": f[3] or "AMD GPU", "util": float(f[0] or 0),
                                  "mem_used": float(f[1] or 0), "mem_total": float(f[2] or 0), "temp": ""})
            elif k == "INTELGPU" and not h["gpus"]:
                h["gpus"].append({"name": "Intel GPU (no usage counter without intel_gpu_top)", "util": None,
                                  "mem_used": 0, "mem_total": 0, "temp": ""})
            elif k == "TEMP":
                h["temp"] = int(v or 0) / 1000 if v and v != "0" else None
        except (ValueError, IndexError):
            continue
    for iface, (rx2, tx2) in n2.items():
        if iface == "lo" or iface not in n1:
            continue
        rx1, tx1 = n1[iface]
        h["net"][iface] = (max(0, rx2 - rx1), max(0, tx2 - tx1))
    return h


def fetch_health(h: dict | None) -> dict:
    """One sample from a host (h None = this computer). Takes ~1 s (CPU and network are measured over 1 s)."""
    try:
        if h is None:
            res = subprocess.run(["sh", "-c", HEALTH_PROBE], capture_output=True, text=True, timeout=25)
        else:
            res = subprocess.run(remote_ssh(h, HEALTH_PROBE, batch=True), capture_output=True, text=True,
                                 timeout=25)
    except subprocess.TimeoutExpired:
        return {"error": "timed out"}
    except OSError as e:
        return {"error": str(e)}
    if h is not None and res.returncode == 255:
        err = res.stderr.lower()
        return {"error": "needs a key login (password hosts can't be polled)"
                if ("permission denied" in err or "password" in err or "publickey" in err) else "unreachable"}
    data = parse_health(res.stdout)
    if "cpu" not in data:
        return {"error": (res.stderr.strip().splitlines() or ["no data"])[-1][:120]}
    data["time"] = time.time()
    return data


FLEET_PROBE = r"""
echo "HOST=$(hostname 2>/dev/null || cat /proc/sys/kernel/hostname)"
echo "NOW=$(date +%s)"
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
df -P -k -l -x tmpfs -x devtmpfs -x squashfs -x overlay -x efivarfs 2>/dev/null | awk 'NR>1 && $2>0{print "DISK=" $6 "|" int(100*$3/$2)}'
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
    d: dict = {"units": [], "disks": [], "failed": 0, "version": "", "configured": False, "host": "", "now": 0}
    for line in out.splitlines():
        k, _, v = line.partition("=")
        if k == "HOST":
            d["host"] = v.strip()
        elif k == "NOW":
            d["now"] = int(v or 0) if v.strip().isdigit() else 0
        elif k == "BMVER":
            d["version"] = v.strip()
        elif k == "BMCFG":
            d["configured"] = True
        elif k.startswith("FAILED_"):
            d["failed"] += int(v) if v.strip().isdigit() else 0
        elif k == "DISK":
            mp, _, pct = v.rpartition("|")
            if pct.isdigit():
                d["disks"].append((mp, int(pct)))
        elif k == "UNIT":
            scope, unit, ts, rest = (v.split("|", 3) + ["", "", "", ""])[:4]
            props = dict(x.split("=", 1) for x in rest.split("|") if "=" in x)
            d["units"].append({"scope": scope, "unit": unit, "kind": _fleet_kind(unit),
                               "end": int(ts) if ts.isdigit() else 0, "active": props.get("ActiveState", ""),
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
    full = [(m, p) for m, p in d["disks"] if p >= 90]
    why = []
    if bad:
        why.append(f"{len(bad)} job(s) failed")
    if stale:
        why.append(f"{len(stale)} backup(s) older than {FLEET_STALE_DAYS} days")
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
        return {"error": "needs a key login (set it up on the SSH page)"
                if ("permission denied" in err or "password" in err or "publickey" in err) else "unreachable"}
    d = parse_fleet(res.stdout)
    if not d["now"]:
        return {"error": (res.stderr.strip().splitlines() or ["no answer"])[-1][:120]}
    d["time"] = time.time()
    return d


def fmt_rate(bps: float) -> str:
    return human_size(bps).replace(" B", " B") + "/s"


