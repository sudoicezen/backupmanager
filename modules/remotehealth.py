"""backupmanager module: remotehealth — the remote health monitor (live CPU, memory, disks, network, GPU of other computers over SSH)

BUILT by tools/build.py from the src/ pieces listed under "@module remotehealth" in src/PARTS: edit those,
not this file. It runs inside backupmanager.py's own namespace, after its SHA-256 matched the one
that version of backupmanager.py expects; its page methods are added to BackupManagerApp."""
MODULE_KIND = "namespace"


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
class _ModuleAppMethods:     # (methods of BackupManagerApp — copied onto it when the module loads)
    # ----- 📈 Remote health monitor (the remotehealth add-on) -----
    def _health_cfg(self) -> dict:
        cfg = self.state.setdefault("health", {})
        cfg.setdefault("hosts", [])
        cfg.setdefault("interval", 10)
        cfg.setdefault("auto", True)
        return cfg

    def _health_opened(self) -> None:
        cfg = self._health_cfg()
        try:
            with self.prevent(Checkbox.Changed, Select.Changed):
                self.query_one("#health-auto", Checkbox).value = bool(cfg["auto"])
                self.query_one("#health-interval", Select).value = int(cfg["interval"])
        except Exception:
            pass
        if not getattr(self, "_health_timer", None):
            self._health_last = 0.0
            self._health_busy = False
            self._health_timer = self.set_interval(1.0, self._health_tick)
        self._health_render()
        self._health_poll()

    def _health_tick(self) -> None:
        if getattr(self, "current_view", "") != "view-health" or self._health_busy:
            return
        cfg = self._health_cfg()
        try:
            cfg["auto"] = self.query_one("#health-auto", Checkbox).value
            iv = self.query_one("#health-interval", Select).value
            cfg["interval"] = int(iv) if not sel_empty(iv) else 10
        except Exception:
            pass
        if cfg["auto"] and time.time() - self._health_last >= cfg["interval"]:
            self._health_poll()

    def _health_poll(self) -> None:
        if getattr(self, "_health_busy", False):
            return
        self._health_last = time.time()      # (also with nothing to look at: not tried again every second)
        targets = [x for x in self._health_all_hosts() if x[0] in self._health_cfg()["hosts"]]
        if not targets:
            return
        self._health_busy = True

        def work_() -> None:
            res: dict = {}
            lock = threading.Lock()

            def one(key: str, h: dict | None) -> None:
                d = fetch_health(h)
                with lock:
                    res[key] = d

            ths = [threading.Thread(target=one, args=(k, h), daemon=True) for k, _l, h in targets]
            for th in ths:
                th.start()
            for th in ths:
                th.join(timeout=30)
            self.call_from_thread(self._health_done, res)

        self.run_worker(work_, thread=True, group="health")

    def _health_done(self, res: dict) -> None:
        self._health_busy = False
        data = getattr(self, "health_data", {})
        data.update(res)
        self.health_data = data
        self._health_render()

    def _health_render(self) -> None:
        try:
            t = self.query_one("#health-table", DataTable)
        except Exception:
            return
        cfg = self._health_cfg()
        rows = [x for x in self._health_all_hosts() if x[0] in cfg["hosts"]]
        self.health_rows = rows
        cur = t.cursor_row
        t.clear()
        data = getattr(self, "health_data", {})
        for key, label, _h in rows:
            d = data.get(key)
            if not d:
                t.add_row(label, "⏳ waiting", "", "", "", "", "", "", "", "")
                continue
            if d.get("error"):
                t.add_row(label, f"⚠️ {d['error']}", "", "", "", "", "", "", "", "")
                continue
            mem = d.get("mem", {})
            mt, ma = mem.get("MemTotal", 0), mem.get("MemAvailable", 0)
            mem_s = f"{100 * (mt - ma) / mt:.0f}% of {human_size(mt)}" if mt else "?"
            disks = sorted(d.get("disks", []), key=lambda x: x["used"] / x["total"], reverse=True)
            disk_s = (f"{100 * disks[0]['used'] / disks[0]['total']:.0f}% {disks[0]['mount']}" if disks else "—")
            rx = sum(v[0] for v in d.get("net", {}).values())
            tx = sum(v[1] for v in d.get("net", {}).values())
            gpus = d.get("gpus", [])
            gpu_s = ", ".join(f"{g['util']:.0f}%" if g.get("util") is not None else "n/a" for g in gpus) or "—"
            warn = (d["cpu"] > 90) or (mt and (mt - ma) / mt > 0.92) or (disks and disks[0]["used"] / disks[0]["total"] > 0.9)
            t.add_row(label, "⚠️ busy" if warn else "✅ ok", f"{d['cpu']:.0f}%",
                      f"{d.get('load', '').split(' ')[0]} / {d.get('cpus', '?')} CPU", mem_s, disk_s,
                      f"{fmt_rate(rx)} / {fmt_rate(tx)}", gpu_s,
                      f"{d['temp']:.0f}°C" if d.get("temp") else "—", time.strftime("%H:%M:%S", time.localtime(d["time"])))
        if not rows:
            t.add_row("Nothing monitored yet", "Press ✅ Choose Hosts to Monitor…", "", "", "", "", "", "", "", "")
        if cur is not None and rows:
            try:
                t.move_cursor(row=min(cur, len(rows) - 1))
            except Exception:
                pass
        self._health_detail()

    def _health_row_menu(self) -> list:
        rows = getattr(self, "health_rows", []) or []
        row = self._table_row("health-table", rows)
        if not row:
            return []
        key, label, h = row

        def forget() -> None:
            cfg = self._health_cfg()
            cfg["hosts"] = [k for k in cfg["hosts"] if k != key]
            save_state(self.state)
            self._health_render()
            self.set_status(f"🙈 {label} isn't watched any more (✅ Choose Hosts to Monitor… brings it back).")

        def press(bid: str) -> None:
            b = self.query_one(f"#{bid}", Button)
            b.post_message(Button.Pressed(b))
        items = [("🔄 Check now", lambda: press("btn-health-refresh"))]
        if h:
            items.append(("🖥 Open an SSH session", lambda: self._ssh_open_session(h, "")))
        items.append(("🙈 Stop watching it", forget))
        return items

    def _health_detail(self) -> None:
        try:
            t = self.query_one("#health-table", DataTable)
            box = self.query_one("#health-detail", TextArea)
        except Exception:
            return
        rows = getattr(self, "health_rows", [])
        if t.cursor_row is None or not (0 <= t.cursor_row < len(rows)):
            box.text = ""
            return
        key, label, _h = rows[t.cursor_row]
        d = getattr(self, "health_data", {}).get(key) or {}
        if not d or d.get("error"):
            box.text = f"{label}: {d.get('error', 'no data yet')}"
            return
        up = d.get("uptime", 0)
        lines = [f"{label} — {d.get('host', '')} · up {up // 86400}d {up % 86400 // 3600}h · load {d.get('load', '')} · "
                 f"{d.get('cpus', '?')} CPUs · CPU {d['cpu']:.0f}%"]
        mem = d.get("mem", {})
        if mem.get("MemTotal"):
            lines.append(f"Memory: {human_size(mem['MemTotal'] - mem.get('MemAvailable', 0))} used of "
                         f"{human_size(mem['MemTotal'])}" + (f" · swap {human_size(mem.get('SwapTotal', 0) - mem.get('SwapFree', 0))}"
                                                            f" of {human_size(mem['SwapTotal'])}" if mem.get("SwapTotal") else ""))
        lines.append("Disks:")
        for x in sorted(d.get("disks", []), key=lambda x: x["mount"]):
            pct = 100 * x["used"] / x["total"]
            bar = "█" * int(pct / 5) + "░" * (20 - int(pct / 5))
            lines.append(f"  {bar} {pct:5.1f}%  {human_size(x['used']):>10} / {human_size(x['total']):<10} {x['mount']}")
        lines.append("Network (per second):")
        for iface, (rx, tx) in sorted(d.get("net", {}).items()):
            lines.append(f"  {iface:<16} ↓ {fmt_rate(rx):>12}   ↑ {fmt_rate(tx):>12}")
        if d.get("gpus"):
            lines.append("GPUs:")
            for g in d["gpus"]:
                u = f"{g['util']:.0f}%" if g.get("util") is not None else "n/a"
                m = f" · VRAM {human_size(g['mem_used'])} / {human_size(g['mem_total'])}" if g.get("mem_total") else ""
                tmp = f" · {g['temp']}°C" if g.get("temp") else ""
                lines.append(f"  {g['name']}: {u}{m}{tmp}")
        box.text = "\n".join(lines)

    def _handle_health_button(self, bid: str) -> bool:
        if not bid.startswith("btn-health-"):
            return False
        if bid == "btn-health-refresh":
            self._health_poll()
            self.set_status("🔄 Refreshing…")
        elif bid == "btn-health-hosts":
            cfg = self._health_cfg()
            allh = self._health_all_hosts()
            fields = [{"kind": "note", "value": "Tick the hosts to monitor (opt-in). Unticked hosts are never "
                                                "contacted. Hosts need a key login; nothing is installed on them."}]
            for i, (key, label, _h) in enumerate(allh):
                fields.append({"kind": "checkbox", "id": f"h{i}", "label": label, "value": key in cfg["hosts"]})

            def go(v: dict | None) -> None:
                if v is None:
                    return
                cfg["hosts"] = [key for i, (key, _l, _h) in enumerate(allh) if v.get(f"h{i}")]
                save_state(self.state)
                self._health_render()
                self._health_poll()
                self.set_status(f"Monitoring {len(cfg['hosts'])} host(s)." if cfg["hosts"]
                                else "Monitoring is off — no hosts are contacted.")

            self.push_screen(FormModal("✅ Choose Hosts to Monitor", fields, "Save", "success"), go)
        return True


_attach_app_methods(_ModuleAppMethods)
