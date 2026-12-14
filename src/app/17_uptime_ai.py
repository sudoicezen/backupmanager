    # ----- 🚦 Uptime Monitor -----
    def _up_refresh(self) -> None:
        mons = self.state.get("monitors", [])
        ws = load_watch_state()
        self.up_items = mons
        try:
            t = self.query_one("#up-table", DataTable)
        except Exception:
            return
        t.clear()
        now = time.time()
        down = 0
        for m in mons:
            st = ws.get(m["id"], {})
            s = st.get("status", "")
            icon = "⏸" if not m.get("enabled", True) else {"up": "🟢", "down": "🔴", "pending": "🟡"}.get(s, "⚪")
            down += s == "down"
            since = st.get("up_since") or st.get("down_since")
            hist = st.get("hist", "")
            upt = f"{100 * hist.count('1') / len(hist):.1f}%" if hist else "—"
            t.add_row(icon, m["name"], WATCH_TYPES.get(m["type"], m["type"]).split(" ", 1)[1], m["target"][:48],
                      _fmt_dur(now - since) if since else "—", upt,
                      (f"{st['ms']:.0f} ms · " if st.get("ms") else "") + (st.get("detail") or "not checked yet")[:50])
        if not mons:
            t.add_row("", "Nothing watched yet — ➕ Add a Monitor or 🔍 Find Containers & VMs", "", "", "", "", "")
        tm = run_systemctl_user("is-active", f"{WATCH_UNIT}.timer")[1].strip() == "active"
        try:
            self.query_one("#up-summary", Label).update(
                f"{len(mons)} monitor(s)" + (f" — 🔴 {down} down" if down else (" — all up" if mons else "")) +
                ("   ·   checks every minute ✅" if tm else ("   ·   ⚠️ the background checks aren't running "
                                                            "(▶ Start Checking)" if mons else "")))
        except Exception:
            pass

    def _up_form(self, m: dict | None = None, preset: dict | None = None) -> None:
        cur = {**{"type": "http", "name": "", "target": "", "grace_min": 2, "repeat_h": 6, "every_min": 1,
                  "keyword": "", "codes": "200-399", "verify_tls": True, "cli": "", "scope": "system"},
               **(preset or {}), **(m or {})}
        fields = [
            {"kind": "select", "id": "type", "label": "What to watch:", "value": cur["type"],
             "options": [(v, k) for k, v in WATCH_TYPES.items()]},
            {"kind": "input", "id": "name", "label": "Name (shown in alerts):", "value": cur["name"]},
            {"kind": "input", "id": "target", "label": "Container / VM / service name, IP or host, host:port, or URL:",
             "value": cur["target"]},
            {"kind": "input", "id": "grace", "label": "Alert when it's been down for (minutes, 0 = at once):",
             "value": str(cur["grace_min"])},
            {"kind": "input", "id": "repeat", "label": "Remind me every (hours) while it stays down (0 = once):",
             "value": str(cur["repeat_h"])},
            {"kind": "input", "id": "every", "label": "Check every (minutes):", "value": str(cur["every_min"])},
            {"kind": "note", "value": "[dim]Web pages:[/dim]"},
            {"kind": "input", "id": "codes", "label": "   OK status codes:", "value": cur["codes"]},
            {"kind": "input", "id": "keyword", "label": "   …and the page must contain (optional):", "value": cur["keyword"]},
            {"kind": "checkbox", "id": "tls", "value": bool(cur["verify_tls"]),
             "label": "   Check the HTTPS certificate (untick for self-signed ones)"},
            {"kind": "note", "value": "[dim]Containers use docker or podman as you (you need to be in the docker group); "
                                      "VMs use virsh (the libvirt group). Alerts go to 🔔 Notifications.[/dim]"},
        ]

        def validate(v: dict) -> str | None:
            if not v["name"].strip() or not v["target"].strip():
                return "Give it a name and what to watch."
            for k in ("grace", "repeat", "every"):
                if not re.match(r"^\d+(\.\d+)?$", v[k].strip()):
                    return "Minutes and hours are numbers."
            if v["type"] == "http" and not v["target"].strip().startswith(("http://", "https://")):
                return "A web page starts with http:// or https://"
            if v["type"] == "tcp" and not re.match(r"^.+:\d+$", v["target"].strip()):
                return "host:port, e.g. 192.168.1.10:22"
            if v["codes"].strip() and not valid_status_codes(v["codes"]):
                return "OK status codes: numbers and ranges, like 200-399 or 200,301,302."
            return None

        def go(v: dict | None) -> None:
            if not v:
                return
            # starts from the monitor as it was: what the form doesn't show (podman vs docker, user scope, …) stays
            new = {**(m or {}), "id": (m or {}).get("id") or secrets.token_hex(4), "type": v["type"],
                   "name": v["name"].strip(),
                   "target": v["target"].strip(), "grace_min": float(v["grace"]), "repeat_h": float(v["repeat"]),
                   "every_min": max(1, int(float(v["every"]))), "codes": v["codes"].strip() or "200-399",
                   "keyword": v["keyword"].strip(), "verify_tls": bool(v["tls"]), "enabled": (m or {}).get("enabled", True)}
            mons = self.state.setdefault("monitors", [])
            if m:
                mons[mons.index(m)] = new
            else:
                mons.append(new)
            save_state(self.state)
            ok, msg = install_watch_timer(self.state)
            log_activity("Uptime", f"Monitor {'changed' if m else 'added'}: {new['name']} ({new['target']})", msg)
            self._up_refresh()
            self._up_check_now([new])
        self.push_screen(FormModal("🚦 Watch something" if not m else f"✏️ {m['name']}", fields, "Save", "success",
                                   validate), go)

    def _up_check_now(self, mons: list[dict] | None = None) -> None:
        mons = mons if mons is not None else [m for m in self.state.get("monitors", []) if m.get("enabled", True)]
        self.set_status(f"🚦 Checking {len(mons)} monitor(s)…")

        def w() -> None:
            now = time.time()
            results = [(m, *watch_check(m)) for m in mons]
            # read the state only now, right before writing it back: the timer's own run may have saved alerts,
            # rollbacks or a pending "is back" while these checks ran — those must not be overwritten
            ws = load_watch_state()
            for m, up, detail, ms in results:
                st = ws.setdefault(m["id"], {})
                st["last_check"], st["detail"], st["ms"] = now, detail, ms
                if up:
                    if st.get("status") != "down":   # (a monitor that's down stays down until the background
                        st["status"] = "up"         # check says it's back — and its down time keeps counting)
                        st.setdefault("up_since", now)
                        st.pop("down_since", None)
                elif st.get("status") not in ("down",):
                    st["status"] = "pending"
                    st.setdefault("down_since", now)
                    st.pop("up_since", None)
            _save_watch_state(ws)
            self.call_from_thread(self._up_refresh)
            self.call_from_thread(self.set_status, "🚦 Checked. (Alerts come from the background checks, after the "
                                                   "grace time.)")
        self.run_worker(w, thread=True, group="uptime")

    def _up_discover(self) -> None:
        have = {(m["type"], m["target"]) for m in self.state.get("monitors", [])}
        found = discover_watchables(have)
        if not found:
            self._result("🔍 Find containers & VMs", True, "Nothing new found (or docker / podman / virsh can't be asked "
                         "as you — then add them by name).")
            return
        fields = [{"kind": "note", "value": "Tick what to watch. Alerts after the grace time below; change each one "
                                            "later with ✏️ Edit."},
                  {"kind": "input", "id": "grace", "label": "Alert when down for (minutes):", "value": "3"}] + \
            [{"kind": "checkbox", "id": f"f{i}", "value": True,
              "label": f"{'🐳' if t == 'container' else '🖥'} {n}" + (f"  ({cli})" if cli else "")}
             for i, (t, n, cli) in enumerate(found)]

        def go(v: dict | None) -> None:
            if not v:
                return
            g = float(v["grace"]) if re.match(r"^\d+(\.\d+)?$", v["grace"].strip()) else 3
            add = [{"id": secrets.token_hex(4), "type": t, "name": n, "target": n, "cli": cli, "grace_min": g,
                    "repeat_h": 6, "every_min": 1, "enabled": True}
                   for i, (t, n, cli) in enumerate(found) if v.get(f"f{i}")]
            self.state.setdefault("monitors", []).extend(add)
            save_state(self.state)
            ok, msg = install_watch_timer(self.state)
            log_activity("Uptime", f"Watching {len(add)} container(s) / VM(s)", msg)
            self._up_refresh()
            self._up_check_now(add)
        self.push_screen(FormModal("🔍 Watch these containers & VMs", fields, "Watch them", "success"), go)

    def _up_row_menu(self) -> list:
        m = self._table_row("up-table", getattr(self, "up_items", []))
        if not m:
            return []

        def toggle() -> None:
            m["enabled"] = not m.get("enabled", True)
            save_state(self.state)
            install_watch_timer(self.state)
            self._up_refresh()

        def remove() -> None:
            self.state["monitors"] = [x for x in self.state.get("monitors", []) if x is not m]
            save_state(self.state)
            install_watch_timer(self.state)
            log_activity("Uptime", f"Monitor removed: {m['name']}")
            self._up_refresh()

        def history() -> None:
            st = load_watch_state().get(m["id"], {})
            h = st.get("hist", "")
            bars = "".join("█" if c == "1" else "▁" for c in h[-120:])
            self._show_text(f"🚦 {m['name']}", f"{m['target']}\nLast {len(h)} checks (newest right; █ up, ▁ down):\n"
                            f"{bars or '—'}\n\nUptime: {100 * h.count('1') / len(h):.2f}%\n" if h else "Not checked yet.")
        return [("▶ Check it now", lambda: self._up_check_now([m])), ("✏️ Edit…", lambda: self._up_form(m)),
                ("📈 Its last checks", history),
                (("▶ Resume watching" if not m.get("enabled", True) else "⏸ Pause (e.g. during maintenance)"), toggle),
                ("🗑 Remove", lambda: self._confirm(f"Stop watching {m['name']}?", "Its history goes too.", "Remove",
                                                    remove, variant="warning"))]

    def _up_switches(self) -> None:
        """✅ Switch the health checks of every monitor and backup job on or off — and watch new containers / VMs."""
        mons = self.state.get("monitors", [])
        jobs = health_jobs(self.state)
        found = discover_watchables({(m["type"], m["target"]) for m in mons})
        groups = [("container", "🐳 Containers"), ("vm", "🖥 Virtual machines"), ("service", "⚙️ Services"),
                  ("ping", "📶 Hosts"), ("tcp", "🔌 Ports"), ("http", "🌐 Web pages")]
        fields = [{"kind": "note", "value": "Ticked = checked. Unticked monitors are paused (no checks, no alerts — "
                                            "e.g. during maintenance); unticked backup jobs are left out of the "
                                            "overdue alerts, the health report and the status page (a job's own "
                                            "failure message still comes)."},
                  {"kind": "select", "id": "all", "label": "Quick:", "value": "ticks",
                   "options": [("Use the ticks below", "ticks"), ("Switch everything on", "on"),
                               ("Pause every monitor (maintenance)", "pause"), ("Switch everything off", "off")]}]
        for t, label in groups:
            ms = [(i, m) for i, m in enumerate(mons) if m["type"] == t]
            fs = [(i, f) for i, f in enumerate(found) if f[0] == t]
            if not ms and not fs:
                continue
            fields.append({"kind": "note", "value": f"[bold]{label}[/bold]"})
            fields += [{"kind": "checkbox", "id": f"m{i}", "value": m.get("enabled", True),
                        "label": f"{m['name']}" + (f"  ({m['target']})" if m["target"] != m["name"] else "")}
                       for i, m in ms]
            fields += [{"kind": "checkbox", "id": f"n{i}", "value": False,
                        "label": f"{n}  [dim](not watched yet — tick to watch)[/dim]"} for i, (_t, n, _c) in fs]
        if jobs:
            fields.append({"kind": "note", "value": "[bold]🛟 Backup jobs[/bold]"})
            fields += [{"kind": "checkbox", "id": f"j{i}", "value": not j.get("health_off"),
                        "label": f"{j.get('plan_id') or j['name']}  [dim]({'restic (Backrest)' if k == 'backrest' else k})[/dim]"}
                       for i, (k, j) in enumerate(jobs)]
        if len(fields) == 2:
            self._result("✅ What's checked", True, "Nothing to check yet — add a monitor or a backup job first.")
            return

        def go(v: dict | None) -> None:
            if not v:
                return
            mode = v.get("all", "ticks")
            for i, m in enumerate(mons):
                m["enabled"] = {"on": True, "pause": False, "off": False}.get(mode, bool(v.get(f"m{i}")))
            for i, (_k, j) in enumerate(jobs):
                if {"on": True, "pause": not j.get("health_off"), "off": False}.get(mode, bool(v.get(f"j{i}"))):
                    j.pop("health_off", None)
                else:
                    j["health_off"] = True
            add = [{"id": secrets.token_hex(4), "type": t, "name": n, "target": n, "cli": cli, "grace_min": 3,
                    "repeat_h": 6, "every_min": 1, "enabled": True}
                   for i, (t, n, cli) in enumerate(found) if v.get(f"n{i}") or mode == "on"]
            mons.extend(add)
            self.state["monitors"] = mons
            save_state(self.state)
            ok, msg = install_watch_timer(self.state)
            on_m = sum(m.get("enabled", True) for m in mons)
            on_j = sum(not j.get("health_off") for _k, j in jobs)
            log_activity("Uptime", f"Health checks: {on_m}/{len(mons)} monitors, {on_j}/{len(jobs)} backup jobs", msg)
            self._up_refresh()
            if add:
                self._up_check_now(add)
            self.set_status(f"✅ Checking {on_m} of {len(mons)} monitor(s) and {on_j} of {len(jobs)} backup job(s). "
                            + msg)
        self.push_screen(FormModal("✅ What's checked", fields, "Save", "success"), go)

    def _up_report(self) -> None:
        """📄 One health report of everything — read it, save it or send it."""
        def make(then) -> None:
            self.set_status("📄 Putting the health report together…")

            def w() -> None:
                text, bad = everything_report(self.state)
                self.call_from_thread(then, text, bad)
            self.run_worker(w, thread=True, group="report")

        def show(text: str, bad: int) -> None:
            self.set_status("")
            self._show_text("📄 Health report" + (f" — {bad} need attention" if bad else " — all good"), text)

        def save(text: str, _bad: int) -> None:
            p = HOME / f"backupmanager-health-{time.strftime('%Y-%m-%d-%H%M')}.txt"
            fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as fh:
                fh.write(text)
            self._result("📄 Health report", True, f"Saved: {p}\n\n{text[:1500]}")

        def send(text: str, bad: int) -> None:
            def w() -> None:
                errs = send_notifications(self.state, f"📄 Health report — {socket.gethostname()}" +
                                          (f" ({bad} need attention)" if bad else ""), text, ok=not bad,
                                          source="Health report")
                self.call_from_thread(self._result, "📄 Health report", not errs,
                                      "Sent." if not errs else "Not everywhere:\n" + "\n".join(errs))
            self.run_worker(w, thread=True, group="report-send")
        self._menu_fns("📄 Health report — monitors, backups, space", [
            ("👀 Show it", lambda: make(show)), ("💾 Save it to a file in your home folder", lambda: make(save)),
            ("📨 Send it now (🔔 Notifications)", lambda: make(send)),
            ("🗓 Send it every week… (🔔 Notifications › Weekly summary)", lambda: self._switch_to_view("view-notify"))])

    def _up_web(self) -> None:
        """🌐 The opt-in status web page."""
        cfg = status_cfg(self.state)
        used = {**container_ports(), **listening_ports()}
        mine = status_web_running(self.state)
        if mine:
            used.pop(cfg["port"], None)
        port0 = cfg["port"] if (self.state.get("status_web") and (mine or cfg["port"] not in used)) else \
            suggest_port(self.state, used=used)
        taken = ", ".join(f"{p} ({w.split(' (')[0]})" for p, w in sorted(used.items())[:24]) or "none found"
        jobs = [(k, j) for k, j in health_jobs(self.state) if k in ("restic", "borg", "kopia", "tar")]
        fields = [
            {"kind": "note", "value": "A read-only page with every monitor and backup and how it's doing — like Uptime "
                                      "Kuma's status page — plus the same as JSON at /api/status (for n8n, Home "
                                      "Assistant, Homepage, Grafana…). Nothing can be changed from it. It's off "
                                      "unless you switch it on here."},
            {"kind": "checkbox", "id": "enabled", "value": cfg["enabled"], "label": "🌐 Switch the status web page on"},
            {"kind": "select", "id": "bind", "label": "Who can open it:", "value": cfg["bind"],
             "options": [("Only this computer (127.0.0.1) — from elsewhere: ssh -L 8787:localhost:8787 this-computer",
                          "127.0.0.1"), ("Every device on my network (0.0.0.0)", "0.0.0.0")]},
            {"kind": "input", "id": "port", "label": f"Port (free, suggested: {port0}):", "value": str(port0)},
            {"kind": "note", "value": f"[dim]In use on this computer (and by containers, running or not): {taken}"
                                      + (" …" if len(used) > 24 else "") + ". A taken port is refused.[/dim]"},
            {"kind": "checkbox", "id": "show_targets", "value": cfg["show_targets"],
             "label": "Show what each monitor points at (addresses, URLs) — off: names and status only"},
            {"kind": "checkbox", "id": "new_pw", "value": False,
             "label": "🔑 Make a new password (the old one stops working)"},
            {"kind": "note", "value": "[bold]🔧 Let n8n & co start things[/bold] (advanced, off) — POST /api/action "
                                      "with its own token (separate from the page password). Only what you tick."},
            {"kind": "checkbox", "id": "actions", "value": bool(cfg.get("actions")),
             "label": "Allow actions"},
            {"kind": "checkbox", "id": "act_report", "value": bool(cfg.get("act_report", True)),
             "label": "   📄 make / send the health report"},
            {"kind": "checkbox", "id": "act_check", "value": bool(cfg.get("act_check", True)),
             "label": "   🚦 check a monitor now"},
        ] + [{"kind": "checkbox", "id": f"ab{i}", "value": f"{k}:{j['name']}" in (cfg.get("act_backup") or []),
              "label": f"   ▶ start a backup: {j['name']} ({k})"} for i, (k, j) in enumerate(jobs)] + [
            {"kind": "checkbox", "id": "new_akey", "value": False,
             "label": "🔑 Make a new actions token (the old one stops working)"},
            {"kind": "note", "value": "[dim]It always asks for a password (shown after you save). It's plain http: "
                                      "keep it on your own network, never forward it to the internet — put it behind "
                                      "a reverse proxy with HTTPS if you need that. Your firewall isn't touched: if "
                                      "one blocks the port, opening it is up to you.[/dim]"},
        ]

        def validate(v: dict) -> str | None:
            if not v["port"].strip().isdigit():
                return "The port is a number from 1024 to 65535."
            if v["actions"] and not v["enabled"]:
                return "Actions go through the status page — switch it on too."
            if v["enabled"]:
                why = port_problem(self.state, int(v["port"]), v["bind"], used)
                if why:
                    return why + f" Free and suggested: {suggest_port(self.state, used=used)}."
            return None

        def apply(v: dict) -> None:
            self.state["status_web"] = {
                "enabled": bool(v["enabled"]), "bind": v["bind"], "port": int(v["port"]),
                "show_targets": bool(v["show_targets"]), "actions": bool(v["actions"]),
                "act_report": bool(v["act_report"]), "act_check": bool(v["act_check"]),
                "act_backup": [f"{k}:{j['name']}" for i, (k, j) in enumerate(jobs) if v.get(f"ab{i}")]}
            save_state(self.state)
            pw = status_password(new=bool(v.get("new_pw"))) if v["enabled"] or v.get("new_pw") else ""
            akey = status_password(new=bool(v.get("new_akey")), path=STATUS_ACTION_KEY) if v["actions"] else ""
            self.set_status("🌐 Starting the status page…" if v["enabled"] else "🌐 Switching the status page off…")

            def w() -> None:
                ok, msg = install_status_web(self.state)
                log_activity("Status page", "on" if v["enabled"] else "off", msg)
                if not v["enabled"]:
                    self.call_from_thread(self._result, "🌐 Status web page", ok, msg)
                    return
                port = int(v["port"])
                hosts = ["localhost"]
                if v["bind"] == "0.0.0.0":
                    hosts += [a for a in _run_quiet(["hostname", "-I"], timeout=5)[1].split() if ":" not in a][:3]
                urls = "\n".join(f"   http://{h}:{port}/" for h in hosts)
                linger = "" if linger_enabled() else (
                    "\n\nℹ️ Like the uptime checks, it runs while you're logged in. On a server, keep it running "
                    "with:  sudo loginctl enable-linger $USER")
                self.call_from_thread(
                    self._result, "🌐 Status web page", ok,
                    (f"{msg}\n\nOpen:\n{urls}\nUser: anything (e.g. status)   Password: {pw}\n\n"
                     f"JSON for n8n & co:\n   curl -u status:{pw} http://localhost:{port}/api/status\n"
                     f"   (or the header  Authorization: Bearer {pw})\n"
                     f"The password is kept in {STATUS_KEY} (only you can read it)."
                     + (f"\n\n🔧 Actions token: {akey}\n   curl -X POST -H 'Authorization: Bearer {akey}' "
                        f"-d '{{\"action\":\"report\"}}' http://localhost:{port}/api/action\n"
                        "   actions: report (\"send\": true to also send it) · check (\"monitor\": name) · backup "
                        "(\"job\": name)\n"
                        f"   kept in {STATUS_ACTION_KEY}" if akey else "") + linger) if ok else msg)
            self.run_worker(w, thread=True, group="status-web")

        def go(v: dict | None) -> None:
            if not v:
                return
            if v["actions"] and not cfg.get("actions"):
                self._confirm("🔧 Let other programs start things?",
                              "Anything that has the actions token can then make reports, check monitors and start "
                              "the backups you ticked — nothing else: no commands, no settings, no deleting. Keep the "
                              "token like a password; every action is written to 📜 Activity. A backup can be asked "
                              "for at most every 2 minutes.", "Allow them", lambda: go2(v), variant="warning")
            else:
                go2(v)

        def go2(v: dict) -> None:
            if v["enabled"] and v["bind"] == "0.0.0.0" and cfg["bind"] != "0.0.0.0":
                self._confirm("🌐 Open it to your whole network?",
                              "Every device on your network can then reach the page and try the password, and it "
                              "names your containers, VMs and backups. The connection isn't encrypted (http), so "
                              "someone on the same network could read the password on its way. Fine on a home "
                              "network you trust; on a shared one choose 'Only this computer' and use ssh -L.\n\n"
                              "Your firewall isn't changed.", "Open it to my network", lambda: apply(v),
                              variant="warning")
            else:
                apply(v)
        self.push_screen(FormModal("🌐 Status web page", fields, "Save", "success", validate), go)

    def _dbg_show(self) -> None:
        try:
            n = len(DEBUG_LOG.read_text(errors="replace").splitlines())
        except OSError:
            n = 0
        try:
            self.query_one("#dbg-status", Label).update(
                ("🔴 Debug mode is ON — every command the app runs is noted" if debug_on() else "⚪ Debug mode is off")
                + f"   ·   debug log: {n} line(s) ({DEBUG_LOG})")
        except Exception:
            pass

