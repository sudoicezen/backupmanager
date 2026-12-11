    # ----- Remote health monitor -----
    def _health_cfg(self) -> dict:
        cfg = self.state.setdefault("health", {})
        cfg.setdefault("hosts", [])
        cfg.setdefault("interval", 10)
        cfg.setdefault("auto", True)
        return cfg

    def _health_all_hosts(self) -> list[tuple[str, str, dict | None]]:
        """(key, label, host or None for this computer)."""
        # (looked up once: with no SSH hosts the list stays empty — rebuilding the SSH page, and its rclone call,
        # every second on the screen's own thread made the Health page stutter)
        if not getattr(self, "sshc_hosts", None) and not getattr(self, "_health_hosts_looked", False):
            try:
                self.refresh_ssh_connect()
                self._health_hosts_looked = True     # (only once it worked: a failed look is tried again)
            except Exception:
                pass
        out: list[tuple[str, str, dict | None]] = [("__local__", f"💻 This computer ({socket.gethostname()})", None)]
        for h in getattr(self, "sshc_hosts", []):
            if h.get("host"):
                out.append((self._remote_key(h), h.get("alias") or
                            (f"{h['user']}@{h['host']}" if h.get("user") else h["host"]), h))
        return out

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

