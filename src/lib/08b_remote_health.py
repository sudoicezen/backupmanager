# --- 📈 REMOTE HEALTH MONITOR (add-on): live CPU, memory, disks, network and GPU of your other computers over SSH ---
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
T=""; timeout 8 true >/dev/null 2>&1 && T="timeout 8"      # (an old busybox's timeout wants -t: then without)
# (busybox's df knows no -l and -x, and says nothing then: the plain one, real disks only. A squashfs system image is always 100% full)
D=$($T df -P -k -l -x tmpfs -x devtmpfs -x squashfs -x overlay -x efivarfs -x iso9660 -x udf -x erofs 2>/dev/null)
[ -n "$D" ] || D=$($T df -P -k 2>/dev/null | awk 'm{if ($3 == "squashfs") sq[$2] = 1; next} FNR == 1 || $1 ~ /^\// && !($6 in sq)' m=1 /proc/mounts m=0 -)
echo "$D" | awk 'NR>1{print "DISK=" $6 "|" $2 "|" $3}'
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
        if "identification has changed" in err:      # (written out: an older backupmanager this add-on works with has no ssh_key_changed)
            return {"error": "⚠️ its host key changed — reinstalled? If not, look at it before you log in"}
        return {"error": "needs a key login (password hosts can't be polled)"
                if ("permission denied" in err or "password" in err or "publickey" in err) else "unreachable"}
    data = parse_health(res.stdout)
    if "cpu" not in data:
        return {"error": (res.stderr.strip().splitlines() or ["no data"])[-1][:120]}
    data["time"] = time.time()
    return data


def fmt_rate(bps: float) -> str:
    return human_size(bps).replace(" B", " B") + "/s"
