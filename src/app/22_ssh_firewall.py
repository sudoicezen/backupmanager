    # =========================================================================================
    # --- WIREGUARD & REMOTE HEALTH MONITOR (pages) ---
    # =========================================================================================
    def _compose_wg_health_panes(self) -> ComposeResult:
        with LazyPane(id="view-firewall", classes="view-pane"):
            yield Label("Firewall: what's active, what collides, and the rules. Every change shows exactly what it "
                        "does, asks first, and saves the current rules beforehand (🕘 Restore puts them back).",
                        classes="hint")
            yield from self._ns_install_note("firewall")
            with Horizontal(classes="toolbar ns-needs"):
                yield Button("🔄 Refresh (reads rules — sudo)", variant="primary", id="btn-fw-refresh")
                yield Button("📖 ufw vs iptables — which one?", id="btn-fw-guide")
                yield Button("💾 Back Up Rules Now", id="btn-fw-backup")
                yield Button("🕘 Restore Rules…", id="btn-fw-restore")
                yield Button("📜 Show All Rules", id="btn-fw-showall")
            with Horizontal(classes="toolbar ns-needs"):
                yield Button("✅ ufw: Turn On…", variant="success", id="btn-fw-ufw-on")
                yield Button("⏹ ufw: Turn Off…", id="btn-fw-ufw-off")
                yield Button("➕ ufw: Allow / Deny / Limit…", variant="primary", id="btn-fw-ufw-add")
                yield Button("🗑 ufw: Delete a Rule…", variant="error", id="btn-fw-ufw-del")
                yield Button("⚙ ufw: Defaults & Logging…", id="btn-fw-ufw-defaults")
                yield Button("♻ ufw: Reset…", variant="error", id="btn-fw-ufw-reset")
            with Horizontal(classes="toolbar ns-needs"):
                yield Button("➕ iptables: Allow a Port…", id="btn-fw-ipt-add")
                yield Button("🗑 iptables: Delete a Rule…", variant="error", id="btn-fw-ipt-del")
                yield Button("💾 iptables: Make Permanent…", id="btn-fw-ipt-save")
            yield TextArea("", id="fw-status", read_only=True, classes="ns-needs")
            yield DataTable(id="fw-table", classes="ns-needs")
        with LazyPane(id="view-wg", classes="view-pane"):
            yield Label("WireGuard VPN tunnels: run a server, connect to one, add devices, deploy configs to your "
                        "SSH hosts and choose which traffic uses the tunnel.", classes="hint")
            yield from self._ns_install_note("wireguard")
            with Horizontal(classes="toolbar ns-needs"):
                yield Button("➕ New Tunnel…", variant="success", id="btn-wg-new")
                yield Button("📥 Import Config…", variant="primary", id="btn-wg-import")
                yield Button("🔍 Add Existing Tunnels…", variant="primary", id="btn-wg-find")
                yield Button("🛠 Take Over Management…", id="btn-wg-takeover")
                yield Button("➕ Add Device…", variant="success", id="btn-wg-peer")
                yield Button("📦 Deploy to Hosts…", variant="success", id="btn-wg-deploy")
                yield Button("🧭 Routing…", variant="primary", id="btn-wg-routing")
                yield Button("⚙ Connection Settings…", id="btn-wg-settings")
            with Horizontal(classes="toolbar ns-needs"):
                yield Button("▶ Up", id="btn-wg-up")
                yield Button("⏹ Down", id="btn-wg-down")
                yield Button("⏯ Start at Boot", id="btn-wg-boot")
                yield Button("📊 Status", id="btn-wg-status")
                yield Button("📄 Show Config", id="btn-wg-show")
                yield Button("🗑 Remove Device…", variant="error", id="btn-wg-delpeer")
                yield Button("🗑 Remove Tunnel…", variant="error", id="btn-wg-del")
                yield Button("🔄 Refresh", id="btn-wg-refresh")
            yield DataTable(id="wg-table", classes="ns-needs")
            yield Label("Peers / devices (select one for Remove Device):", classes="section-header ns-needs")
            yield DataTable(id="wg-peers-table", classes="ns-needs")
        with LazyPane(id="view-scp", classes="view-pane"):
            yield self._ssh_tabbar("")
            yield Label("Recent file copies (scp). Start one from a host's own menu (Enter on it) or ≡ Actions on the "
                        "SSH tabs — key login only, like every SSH feature. You're asked before anything existing is "
                        "overwritten.", classes="hint")
            with Horizontal(classes="toolbar"):
                yield Button("⏹ Cancel a Running Transfer…", variant="error", id="btn-scp-cancel")
                yield Button("📈 Show a Transfer's Progress…", id="btn-scp-show")
                yield Button("⬆ Upload to a Host…", variant="success", id="btn-scp-up")
                yield Button("⬇ Download from a Host…", variant="primary", id="btn-scp-down")
                yield Button("🔁 Run Selected Again", id="btn-scp-again")
                yield Button("🗑 Clear History", id="btn-scp-clear")
            yield Label("Recent copies:", classes="section-header")
            yield DataTable(id="scp-table")
        with LazyPane(id="view-health", classes="view-pane"):
            yield self._ssh_tabbar("view-health")
            yield Label("Live CPU, memory, disk, network and GPU use of the hosts you opt in. Refreshes while this "
                        "page is open; nothing is installed on the hosts.", classes="hint")
            yield from self._ns_install_note("health")
            with Horizontal(classes="toolbar ns-needs"):
                yield Button("✅ Choose Hosts to Monitor…", variant="success", id="btn-health-hosts")
                yield Button("🔄 Refresh Now", variant="primary", id="btn-health-refresh")
                yield Checkbox("Auto-refresh", value=True, id="health-auto")
                yield Label("every", classes="inline-chk")
                yield Select([("5 s", 5), ("10 s", 10), ("30 s", 30), ("60 s", 60)], value=10, allow_blank=False,
                             id="health-interval")
            yield DataTable(id="health-table", classes="ns-needs")
            yield TextArea("", id="health-detail", read_only=True, classes="ns-needs")

    # ----- SSH tabs + 📁 scp -----
    def _health_all_hosts(self) -> list[tuple[str, str, dict | None]]:
        """(key, label, host or None for this computer): this computer and your SSH hosts (the health monitor
        add-on and the recovery scorecard's look at your other computers)."""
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

    def _ssh_tabbar(self, current: str) -> Horizontal:
        return Horizontal(*[Button(lbl, id=f"btn-sshtab-{v}" if current else f"btn-sshtab-{v}-scp",
                                   variant="primary" if v == current else "default")
                            for lbl, v in SSH_TABS], classes="ssh-tabs")

    def _scp_hosts(self) -> list[dict]:
        try:
            self.refresh_ssh_connect()
        except Exception:  # noqa: BLE001
            pass
        return [h for h in getattr(self, "sshc_hosts", []) if h.get("host") or h.get("alias")]

    @staticmethod
    def _scp_target(h: dict) -> str:
        return h["alias"] if h.get("alias") else (f"{h['user']}@{h['host']}" if h.get("user") else h["host"])

    @staticmethod
    def _scp_args(h: dict) -> list[str]:
        if h.get("alias"):
            return ["-o", "BatchMode=yes"]
        args = ["-P", str(h.get("port") or 22), "-o", "BatchMode=yes", "-o", "ConnectTimeout=10"]
        if h.get("key_file"):
            args += ["-i", os.path.expanduser(h["key_file"])]
        return args

    @staticmethod
    def _rq(path: str) -> str:
        """Quote a remote path for the shell, keeping ~ (the home folder) working."""
        if path in ("~", ""):
            return "~"
        if path.startswith("~/"):
            return "~/" + shlex.quote(path[2:])
        return shlex.quote(path)

    def _scp_ssh(self, h: dict, cmd: str, timeout: int = 30) -> tuple[int, str]:
        base = ["ssh", h["alias"], "-o", "BatchMode=yes"] if h.get("alias") else \
            ssh_base_args(h, batch=True) + [self._scp_target(h)]
        return _run_quiet(base + ["--", cmd], timeout=timeout)

    def _scp_lost(self) -> list[dict]:
        return [e for e in self.state.get("scp_history", []) if e.get("result") == "⏳" and
                e.get("id") not in getattr(self, "scp_active", {}) and
                not (proc_still(e.get("proc")) or proc_still(e.get("app_proc")))]

    def refresh_scp_page(self) -> None:
        try:
            t = self.query_one("#scp-table", DataTable)
        except Exception:
            return
        t.clear()
        # (a copy from a window that was closed: nobody is left to write down how it ended. Read again first: another window
        # may have written it meanwhile)
        if self._scp_lost():
            take_in_settings(self.state)
            lost = self._scp_lost()
            for e in lost:
                e["result"] = "❔ the app was closed"
            if lost:
                save_state(self.state)
        self.scp_rows = list(reversed(self.state.get("scp_history", [])))
        for e in self.scp_rows:
            t.add_row(time.strftime("%m-%d %H:%M", time.localtime(e.get("when", 0))),
                      "⬆ upload" if e["dir"] == "up" else "⬇ download", e["host_label"], e["src"][:60], e["dst"][:60],
                      (f"⏳ {self.scp_active[e['id']]['pct']}" if e.get("id") in getattr(self, "scp_active", {})
                       else e.get("result", "")))
        if not self.scp_rows:
            t.add_row("", "", "No copies yet", "⬆ Upload or ⬇ Download to start", "", "")

    def _handle_scp_button(self, bid: str) -> bool:
        if bid.startswith("btn-sshtab-"):
            v = bid[len("btn-sshtab-"):].removesuffix("-scp")
            if v == getattr(self, "current_view", ""):
                {"view-ssh": self.refresh_ssh_page, "view-ssh-connect": self.refresh_ssh_connect}.get(v, lambda: None)()
                self.set_status(f"You're on {SUB_VIEW_LABELS.get(v, v)} — refreshed. The other tabs are next to it.")
            else:
                self._switch_to_view(v)
            return True
        if bid in ("btn-ssh-scp-up", "btn-ssh-scp-down", "btn-sshc-scp-up", "btn-sshc-scp-down"):
            self._scp_start("up" if bid.endswith("-up") else "down")      # asks which host
            return True
        if bid in ("btn-ssh-scp-history", "btn-sshc-scp-history"):
            self._switch_to_view("view-scp")
            return True
        if not bid.startswith("btn-scp-"):
            return False
        if bid in ("btn-scp-up", "btn-scp-down"):
            self._scp_start("up" if bid == "btn-scp-up" else "down")
        elif bid == "btn-scp-clear":
            self.state["scp_history"] = []
            save_state(self.state)
            self.refresh_scp_page()
        elif bid in ("btn-scp-cancel", "btn-scp-show"):
            act = getattr(self, "scp_active", {})
            if not act:
                self._result("📁 scp", True, "No transfer is running.")
                return True
            opts = [(f"{a['title']} — {a['pct']}", k) for k, a in act.items()]
            fn = self._scp_cancel if bid == "btn-scp-cancel" else self._scp_show
            if len(opts) == 1:
                fn(opts[0][1])
            else:
                self.push_screen(FormModal("Which transfer?", [{"kind": "select", "id": "k", "label": "Transfer:",
                                                                "options": opts, "value": opts[0][1]}],
                                           "Next ›", "primary"), lambda v: v and fn(v["k"]))
        elif bid == "btn-scp-again":
            e = self._table_row("scp-table", getattr(self, "scp_rows", []))
            if e:
                # (noted with an IPv6 address in brackets, as scp wants it)
                h = next((x for x in self._scp_hosts() if self._scp_target(x) == re.sub(r"[\[\]]", "", e["target"])), None)
                if not h:
                    self._result("📁 scp", False, f"{e['host_label']} isn't in the host list any more.")
                    return True
                self._scp_check_and_run(h, e["dir"], e["src"], e["dst"], e.get("opts", {}))
        return True

    def _scp_for_host(self, h: dict, direction: str) -> None:
        why = ssh_host_problem(h)
        if why:
            self._result("SSH key required", False, f"Copying files needs a key login to {self._scp_target(h)}. {why}")
            return
        self._scp_form(h, direction)

    def _sshc_row_menu(self) -> list:
        """Enter on a host (Sessions tab): everything for that host, scp included."""
        h = self._sshc_selected()
        if not h:
            return []
        cmd = self.query_one("#sshc-cmd", Input).value.strip()
        return [(f"🖥 Open an SSH session" + (f" and run: {cmd[:40]}" if cmd else ""),
                 lambda: self._ssh_open_session(h, cmd)),
                ("⬆ scp: Upload files to this host…", lambda: self._scp_for_host(h, "up")),
                ("⬇ scp: Download files from this host…", lambda: self._scp_for_host(h, "down")),
                ("🛰 Manage this remote system (run backupmanager there)",
                 lambda: self._press_with_row("btn-sshc-manage")),
                ("📋 Copy the ssh command", lambda: self._press_with_row("btn-sshc-copy")),
                ("🧹 Remove backupmanager from this host…", lambda: self._undeploy_dialog(h)),
                ("📜 Recent file copies", lambda: self._switch_to_view("view-scp"))] + self._scp_host_running(h)

    def _scp_host_running(self, h: dict) -> list:
        t = self._scp_target(h)
        return [(f"⏹ Cancel: {a['title']} ({a['pct']})…", (lambda k=k: self._scp_cancel(k)))
                for k, a in getattr(self, "scp_active", {}).items() if f" {t}" in a["title"]]

    def _press_with_row(self, bid: str) -> None:
        self._handle_sshc_button(bid)

    def _ssh_keys_row_menu(self) -> list:
        """Enter on a key (Hosts & Keys tab)."""
        keys = getattr(self, "ssh_keys", None) or []
        if not keys:
            return [("+ Generate a new key…", lambda: self._handle_ssh_button("btn-ssh-genkey")),
                    ("🗝 Keys allowed to log in to THIS computer…", self._ssh_allowed_here),
                    ("➕ Add a host (makes a key if you have none)…", self._ssh_add_host)]
        k = self._table_row("ssh-keys-table", keys)
        if not k:
            return []
        return [("📋 Copy the public key (to paste on a host or a website)",
                 lambda: self._handle_ssh_button("btn-ssh-copykey")),
                ("👁 Show the public key", lambda: self._show_text(f"🔑 {k['name']}.pub", Path(k["pub_path"]).read_text(
                    errors="replace"))),
                ("📤 Put this key on a computer you can't log in to yet (console / USB stick)…",
                 lambda: self._ssh_key_console(k)),
                ("🩺 Check this key (and SSH key best practices)", self._ssh_keys_check),
                ("🗝 Keys allowed to log in to THIS computer…", self._ssh_allowed_here),
                ("🚫 Revoke this key on every host set up here (retire it)…",
                 lambda: self._ssh_key_revoke_everywhere(k))]

    def _ssh_hosts_row_menu(self) -> list:
        """Enter on a host (Hosts & Keys tab): everything for that host, scp included."""
        if not getattr(self, "ssh_hosts_view", None):
            return [("➕ Add a host — type its address or scan your network…", self._ssh_add_host)]
        h = self._ssh_selected_host()
        if not h:
            return []
        act = self._handle_ssh_button
        return [("🖥️ Open an SSH session", lambda: self._handle_sshc_button("btn-ssh-open")),
                ("⬆ scp: Upload files to this host…", lambda: self._scp_for_host(h, "up")),
                ("⬇ scp: Download files from this host…", lambda: self._scp_for_host(h, "down")),
                ("🧪 Test the connection", lambda: act("btn-ssh-test")),
                ("✏️ Edit the connection (address, user, port, key)…", lambda: self._ssh_edit_host(h)),
                ("☁️ Create an rclone remote for it…", lambda: act("btn-ssh-mkremote")),
                ("🔑 Re-run the key setup", lambda: act("btn-ssh-resetup")),
                ("🗝 Keys allowed on this host — see which computer each is, revoke one…",
                 lambda: self._ssh_host_keys(h)),
                ("🛡️ Harden its SSH server…", lambda: act("btn-ssh-harden")),
                ("🔓 Undo the hardening", lambda: act("btn-ssh-unharden")),
                ("📜 Recent file copies", lambda: self._switch_to_view("view-scp")),
                ("- Forget this host", lambda: act("btn-ssh-forget-del"))] + self._scp_host_running(h)

    def _scp_start(self, direction: str) -> None:
        hosts = self._scp_hosts()
        if not hosts:
            self._result("📁 scp", False, "No SSH hosts yet — set one up on 🔑 Hosts & Keys (🔑 Set Up Key on a "
                         "Host…).")
            return
        opts = [(f"{h.get('alias') or h['host']}  ({self._scp_target(h)}, {h.get('from', '')})", str(i))
                for i, h in enumerate(hosts)]

        def picked(v: dict | None) -> None:
            if not v:
                return
            h = hosts[int(v["h"])]

            def checked(why: str | None) -> None:
                if why:   # same rule as every other SSH feature: key login only
                    self._result("SSH key required", False, f"Copying files needs a key login to "
                                 f"{self._scp_target(h)}. {why}")
                    return
                self._scp_form(h, direction)
            self._in_background(lambda: ssh_host_problem(h), checked, f"Checking the key login to {h['host']}…")
        self.push_screen(FormModal("⬆ Upload to which host?" if direction == "up" else "⬇ Download from which host?",
                                   [{"kind": "select", "id": "h", "label": "Host:", "options": opts,
                                     "value": opts[0][1]}], "Next ›", "primary"), picked)

    def _in_background(self, fn, then, status: str = "") -> None:
        """Run fn() (ssh, sudo… anything that can take a while) off the screen's thread, then then(result) on it.
        The screen stays responsive even when a host is slow or unreachable."""
        if status:
            self.set_status(status)

        def work_() -> None:
            res = fn()
            self.call_from_thread(then, res)
        self.run_worker(work_, thread=True, group="bg-ssh")

    def _scp_remote_browse(self, h: dict, start: str, then) -> None:
        """Walk folders on the host (ls over ssh) and pick one — or a file when downloading."""
        def show(path: str) -> None:
            self._in_background(lambda: self._scp_ssh(h, f"cd {self._rq(path)} 2>/dev/null && pwd && ls -1Ap"),
                                lambda res: shown(path, *res), f"⏳ Listing {path} on {self._scp_target(h)}…")

        def shown(path: str, rc: int, out: str) -> None:
            self.set_status("")
            if rc != 0 or not out.strip():
                self._result("📂 Browse", False, f"Couldn't list {path} on {self._scp_target(h)}: "
                             f"{out.strip()[-200:]}")
                return
            lines = out.splitlines()
            cwd, entries = lines[0], [x for x in lines[1:] if x]
            dirs = [x[:-1] for x in entries if x.endswith("/")]
            files = [x for x in entries if not x.endswith("/")]
            items = [(f"✅ Use this folder: {cwd}", lambda: then(cwd))]
            if cwd != "/":
                items.append(("⬆ ..", lambda: show(os.path.dirname(cwd.rstrip("/")) or "/")))
            items += [(f"📁 {d}/", (lambda d=d: show(os.path.join(cwd, d)))) for d in dirs[:150]]
            items += [(f"📄 {f}", (lambda f=f: then(os.path.join(cwd, f)))) for f in files[:150]]
            self._menu_fns(f"📂 {self._scp_target(h)}:{cwd}", items)
        show(start or "~")

    def _scp_form(self, h: dict, direction: str, prefill: dict | None = None) -> None:
        pf = prefill or {}
        chosen = {"local": pf.get("local", str(HOME)), "remote": pf.get("remote", "")}

        def browse_local(modal) -> None:
            def got(path: str | None) -> None:
                if path:
                    chosen["local"] = path
                    modal.set_status("blocal", f"→ {path}")
            self.push_screen(FolderBrowserModal(LOCAL_SOURCE, "Local disk", chosen["local"],
                                                title="📂 Folder on this computer"), got)

        def browse_remote(modal) -> None:
            def got(path: str) -> None:
                chosen["remote"] = path
                modal.set_status("bremote", f"→ {path}")
            self._scp_remote_browse(h, chosen["remote"] or "~", got)

        if direction == "up":
            fields = [
                {"kind": "button", "id": "blocal", "label": "📂 Local folder…", "status": f"→ {chosen['local']}",
                 "on_press": browse_local},
                {"kind": "input", "id": "name", "label": "…and the file or folder inside it to send (blank = the whole "
                                                         "folder above):", "value": pf.get("name", "")},
                {"kind": "button", "id": "bremote", "label": f"📂 Destination folder on {self._scp_target(h)}…",
                 "status": f"→ {chosen['remote'] or '(your home folder there)'}", "on_press": browse_remote},
                {"kind": "input", "id": "remote", "label": "…or type the destination folder there:", "value": ""},
            ]
        else:
            fields = [
                {"kind": "button", "id": "bremote", "label": f"📂 File or folder on {self._scp_target(h)}…",
                 "status": f"→ {chosen['remote'] or '(pick one)'}", "on_press": browse_remote},
                {"kind": "input", "id": "remote", "label": "…or type its path there:", "value": ""},
                {"kind": "button", "id": "blocal", "label": "📂 Save into this folder here…",
                 "status": f"→ {chosen['local']}", "on_press": browse_local},
            ]
        fields += [
            {"kind": "checkbox", "id": "preserve", "value": True, "label": "Keep modification times and permissions (-p)"},
            {"kind": "checkbox", "id": "compress", "value": False, "label": "Compress on the way (-C) — helps on slow links"},
            {"kind": "input", "id": "limit", "label": "Speed limit in MB/s (blank = none):", "value": ""},
        ]

        def validate(v: dict) -> str | None:
            if v["limit"].strip() and not re.fullmatch(r"\d+(\.\d+)?", v["limit"].strip()):
                return "Speed limit: a number of MB/s."
            if direction == "down" and not (v.get("remote", "").strip() or chosen["remote"]):
                return "Pick the file or folder to download (📂) or type its path."
            if direction == "up":
                src = os.path.join(chosen["local"], v["name"].strip()) if v["name"].strip() else chosen["local"]
                if not os.path.exists(os.path.expanduser(src)):
                    return f"{src} doesn't exist here."
            return None

        def go(v: dict | None) -> None:
            if not v:
                return
            o = {"preserve": v["preserve"], "compress": v["compress"], "limit": v["limit"].strip()}
            remote = v.get("remote", "").strip() or chosen["remote"]
            if direction == "up":
                src = os.path.expanduser(os.path.join(chosen["local"], v["name"].strip()) if v["name"].strip()
                                         else chosen["local"])
                self._scp_check_and_run(h, "up", src, remote or "~", o)
            else:
                self._scp_check_and_run(h, "down", remote, chosen["local"], o)

        self.push_screen(FormModal(("⬆ Upload to " if direction == "up" else "⬇ Download from ") + self._scp_target(h),
                                   fields, "Copy", "success", validate), go)

    def _scp_check_and_run(self, h: dict, direction: str, src: str, dst: str, o: dict) -> None:
        """Find out whether the copy would overwrite something, ask if so, then copy."""
        def check() -> tuple[str, str | None, bool | None]:   # over ssh: in the background
            # (three answers: there, not there, or not known — a timeout, a refused login, a folder it couldn't
            # enter. "Not known" is never "not there": a cancelled copy is offered for deleting only when it was new)
            why = ssh_host_problem(h)
            if why:
                return src, why, False
            name = os.path.basename(src.rstrip("/")) or src
            if direction == "down" and (name in ("/", ".", "..") or src.rstrip("/").startswith("~") and "/" not in src.rstrip("/")):
                # ("~" has no name of its own: scp put what's in it straight into the folder here, over files with the same names,
                # and none of them was asked about. Its real name makes it a folder, and what is looked for below)
                rc, out = self._scp_ssh(h, f"cd {self._rq(src.rstrip('/') or '/')} 2>/dev/null && printf 'AT:%s\\n' \"$(pwd)\"")
                real = next((ln[3:] for ln in out.splitlines() if ln.startswith("AT:/")), "") if rc == 0 else ""
                if not real.strip("/"):
                    return src, (f"Nothing was copied: {src} " + ("is the whole computer. Pick a folder in it." if real else
                                 "couldn't be looked up there. Type the full path.")), None
                return real, None, os.path.lexists(os.path.join(dst, os.path.basename(real)))
            if direction == "up":
                rc, out = self._scp_ssh(h, f"cd {self._rq(dst)} 2>/dev/null || {{ echo NOCD; exit 0; }}; "
                                           f"test -e {shlex.quote(name)} || test -L {shlex.quote(name)} && echo EXISTS || echo FREE")
                words = out.split()
                return src, None, (True if "EXISTS" in words else False if rc == 0 and words == ["FREE"] else None)
            return src, None, os.path.lexists(os.path.join(dst, name))
        self._in_background(check, lambda res: self._scp_checked(h, direction, res[0], dst, o, os.path.basename(res[0].rstrip("/")) or
                                                                 res[0], *res[1:]), f"⏳ Checking {self._scp_target(h)}…")

    def _scp_checked(self, h: dict, direction: str, src: str, dst: str, o: dict, name: str, why: str | None,
                     exists: bool | None) -> None:
        self.set_status("")
        if why and exists is None:
            self._result("⬇ Download", False, why)
            return
        if why:   # checked again here, so 🔁 Run Selected Again can't skip it either
            self._result("SSH key required", False, f"Copying files needs a key login to {self._scp_target(h)}. {why}")
            return
        where = f"{self._scp_target(h)}:{dst.rstrip('/')}/{name}" if direction == "up" else os.path.join(dst, name)
        if exists is None:   # (couldn't find out: treated as there)
            self._confirm("Overwrite?", f"Couldn't check whether {where} already exists. If it does, copying replaces "
                          "it — and for a folder, the files with the same names inside it.", "Copy Anyway",
                          lambda: self._scp_run(h, direction, src, dst, o, existed=True))
        elif exists:
            self._confirm("Overwrite?", f"{where} already exists. Copying replaces it — and for a folder, the files "
                          "with the same names inside it.", "Overwrite",
                          lambda: self._scp_run(h, direction, src, dst, o, existed=True))
        else:
            self._scp_run(h, direction, src, dst, o, existed=False)

    def _scp_mux(self) -> list[str]:
        """Share one SSH connection between scp and the size checks (no extra logins)."""
        d = ssh_control_dir()
        return [] if d is None else \
            ["-o", "ControlMaster=auto", "-o", f"ControlPath={d}/bm-ssh-%C", "-o", "ControlPersist=60"]

    def _scp_size(self, h: dict, path: str, remote: bool) -> int:
        """Bytes in a file or folder (here, or on the host). 0 if it doesn't exist (yet)."""
        if remote:
            base = (["ssh", h["alias"], "-o", "BatchMode=yes"] if h.get("alias") else
                    ssh_base_args(h, batch=True) + [self._scp_target(h)])
            rc, out = _run_quiet(base[:1] + self._scp_mux() + base[1:] +
                                 ["--", f"du -sb {self._rq(path)} 2>/dev/null | tail -1"], timeout=30)
        else:
            rc, out = _run_quiet(["du", "-sb", path], timeout=30) if os.path.exists(path) else (1, "")
        try:
            return int(out.split()[0]) if rc == 0 and out.strip() else 0
        except (ValueError, IndexError):
            return 0

    def _scp_cancel(self, key: str) -> None:
        a = getattr(self, "scp_active", {}).get(key)
        if a:
            self._confirm("⏹ Cancel the transfer?", f"{a['title']} ({a['pct']}) stops now. Whatever was already "
                          "copied stays on the other side — you'll be asked whether to delete that partial copy.",
                          "Cancel Transfer", a["cancel"], "warning")

    def _scp_show(self, key: str) -> None:
        a = getattr(self, "scp_active", {}).get(key)
        if a and a["modal"] not in self.screen_stack:
            self.push_screen(a["modal"])

    def _scp_row_menu(self) -> list:
        e = self._table_row("scp-table", getattr(self, "scp_rows", []))
        if not e or not e.get("src"):
            return []
        if e.get("id") in getattr(self, "scp_active", {}):
            return [("📈 Show its progress", lambda: self._scp_show(e["id"])),
                    ("⏹ Cancel this transfer…", lambda: self._scp_cancel(e["id"]))]
        if e.get("result") == "⏳" and proc_still(e.get("proc")):      # (started by a window that was closed, or another one)
            return [("⏹ Stop this transfer…", lambda: self._scp_stop_other(e))]
        return [("🔁 Run it again", lambda: self._handle_scp_button("btn-scp-again"))]

    def _scp_stop_other(self, e: dict) -> None:
        def stop() -> None:
            if proc_still(e.get("proc")):      # (still that very scp: its number could be another program's by now)
                with contextlib.suppress(OSError):
                    os.kill(int(e["proc"][0]), signal.SIGTERM)
            e["result"] = "⏹"
            save_state(self.state)
            self.refresh_scp_page()
        self._confirm("⏹ Stop the transfer?", f"{e['src']} → {e['dst']} ({e['host_label']}) was started by another "
                      "backupmanager window, or by one that was closed. It stops now; whatever was already copied stays.",
                      "Stop Transfer", stop, "warning")

    def _scp_cleanup_partial(self, h: dict, direction: str, target: str, name: str) -> None:
        where = target if direction == "down" else f"{self._scp_target(h)}:{target}"

        def rm() -> None:
            if direction == "down":
                try:
                    shutil.rmtree(target) if os.path.isdir(target) and not os.path.islink(target) else os.unlink(target)
                    ok, out = True, ""
                except OSError as e:
                    ok, out = False, e.strerror or str(e)
            else:
                rc, out = self._scp_ssh(h, f"rm -rf -- {self._rq(target)}")
                ok = rc == 0
            self._result("🗑 Partial copy", ok, f"Deleted {where}." if ok else f"Couldn't delete {where}: {out[-300:]}")
        self._confirm("Delete the partial copy?", f"The transfer was stopped, so {where} is incomplete. It didn't "
                      "exist before this transfer started, so deleting it removes only the unfinished copy.",
                      "Delete It", rm, "error")

    def _scp_run(self, h: dict, direction: str, src: str, dst: str, o: dict, existed: bool = True) -> None:
        t = self._scp_target(h)
        if not h.get("alias") and ":" in str(h.get("host") or ""):      # (an IPv6 address: in brackets, or scp takes its first part as the host)
            t = (f"{h['user']}@" if h.get("user") else "") + f"[{str(h['host']).strip('[]')}]"
        args = ["scp"] + self._scp_mux() + self._scp_args(h) + ["-r", "-q"]
        if o.get("preserve"):
            args.append("-p")
        if o.get("compress"):
            args.append("-C")
        if o.get("limit"):
            args += ["-l", str(int(float(o["limit"]) * 8192))]     # scp counts Kbit/s
        # (scp before OpenSSH 9 hands the remote name to a shell there: a space broke it, and a name like $(…) was run)
        ver = re.search(r"OpenSSH_(\d+)\.(\d+)", subprocess.run(["ssh", "-V"], capture_output=True, text=True).stderr or "")
        v = (int(ver.group(1)), int(ver.group(2))) if ver else (9, 0)
        far = self._rq if v < (9, 0) else str
        if (8, 7) <= v < (9, 0):      # (there both ways exist, and which is the default depends on the distribution: the old one, said)
            args.insert(1, "-O")
        shown_src = f"{t}:{src}" if direction == "down" else src
        # (from OpenSSH 9 on, [ ] * ? in the name of a download are a pattern: "report[1].pdf" brought report1.pdf, over the one here)
        rsrc = src if direction == "up" else f"{t}:" + (re.sub(r"([\\*?\[\]])", r"\\\1", src) if far is str else far(src))
        rdst = f"{t}:{far(dst)}" if direction == "up" else dst
        args += [rsrc, rdst]
        name = os.path.basename(src.rstrip("/")) or src
        target = os.path.join(dst, name) if direction == "down" else f"{dst.rstrip('/')}/{name}"
        hist = self.state.setdefault("scp_history", [])
        entry = {"when": time.time(), "dir": direction, "target": t, "host_label": h.get("alias") or h["host"],
                 "src": src, "dst": dst, "opts": o, "result": "⏳", "id": f"{time.time():.6f}",
                 "app_proc": proc_stamp(os.getpid())}
        hist.append(entry)
        del hist[:-30]
        save_state(self.state)
        self.refresh_scp_page()
        title = f"📁 {'Uploading' if direction == 'up' else 'Downloading'} {name} " \
                f"{'to' if direction == 'up' else 'from'} {t}"
        run = {"proc": None, "cancelled": False}

        def cancel() -> None:
            run["cancelled"] = True
            if run["proc"] is not None:
                run["proc"].terminate()
        modal = BackupProgressModal(title, cancel)
        self.push_screen(modal)
        self.scp_active = getattr(self, "scp_active", {})
        self.scp_active[entry["id"]] = {"title": title, "pct": "starting", "cancel": cancel, "modal": modal}

        def show(pct, status) -> None:
            if entry["id"] in self.scp_active:
                self.scp_active[entry["id"]]["pct"] = f"{pct:.0f}%" if pct is not None else "running"
            try:
                modal.set_progress(pct, status, [])
                modal.query_one("#bp-hide", Button).label = "Hide (keeps copying — ⏹ Cancel is also in Recent copies)"
            except Exception:  # noqa: BLE001
                pass
            if self.current_view == "view-scp":
                self.refresh_scp_page()

        def work() -> None:
            self.call_from_thread(show, None, "Measuring…")
            total = self._scp_size(h, src, remote=(direction == "down"))
            before = self._scp_size(h, target, remote=(direction == "up"))   # an existing copy being replaced
            started = time.time()
            if run["cancelled"]:            # cancelled while measuring
                self.scp_active.pop(entry["id"], None)
                entry["result"] = "⏹"
                save_state(self.state)
                self.call_from_thread(self.refresh_scp_page)
                self.call_from_thread(modal.finish, False, "⏹ Cancelled before anything was copied.")
                return
            # (its messages go to a file: a pipe nobody reads until the end is full after some 600 "Permission denied" lines,
            # and scp then waited for ever)
            said = tempfile.TemporaryFile()
            try:
                run["proc"] = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=said)
            except OSError as e:
                said.close()
                self.scp_active.pop(entry["id"], None)
                entry["result"] = "❌"
                save_state(self.state)
                self.call_from_thread(self.refresh_scp_page)
                self.call_from_thread(modal.finish, False, "scp isn't installed." if isinstance(e, FileNotFoundError)
                                      else f"scp couldn't be started: {e.strerror or e}")
                return
            entry["proc"] = proc_stamp(run["proc"].pid)
            save_state(self.state)
            if run["cancelled"]:      # (pressed in the moment it started)
                run["proc"].terminate()
            last = 0
            while run["proc"].poll() is None:
                time.sleep(1.5 if direction == "down" else 3)
                if run["proc"].poll() is not None:
                    break
                done = max(0, self._scp_size(h, target, remote=(direction == "up")) - (before if before < total
                                                                                       else 0))
                el = max(time.time() - started, 0.1)
                speed = done / el
                if total:
                    pct = min(99.0, done * 100 / total)
                    left = (total - done) / speed if speed > 0 else 0
                    status = (f"{human_size(done)} of {human_size(total)} · {human_size(speed)}/s"
                              + (f" · about {fmt_duration(int(left))} left" if speed > 0 and left >= 1 else ""))
                else:
                    pct, status = None, f"{human_size(done)} copied · {human_size(speed)}/s"
                if done != last or total:
                    self.call_from_thread(show, pct, status)
                last = done
            with said:
                said.seek(max(0, said.seek(0, os.SEEK_END) - 4000))
                err = said.read().decode("utf-8", "replace").strip()
            rc = run["proc"].returncode
            el = time.time() - started
            ok = rc == 0 and not run["cancelled"]
            entry["result"] = "✅" if ok else ("⏹" if run["cancelled"] else "❌")
            save_state(self.state)
            self.call_from_thread(self.refresh_scp_page)
            if ok:
                msg = (f"✅ Done — {human_size(total)} in {fmt_duration(int(el))}"
                       + (f" ({human_size(total / max(el, 0.1))}/s)" if total else "") + f"\n{shown_src} → {rdst}")
            elif run["cancelled"]:
                msg = f"⏹ Stopped. Part of {name} may already be at {rdst} — copy it again to finish."
            else:
                msg = f"❌ scp failed (exit {rc}): {err[-600:]}"
            self.scp_active.pop(entry["id"], None)
            self.call_from_thread(self.refresh_scp_page)
            self.call_from_thread(modal.finish, ok, msg)
            self.call_from_thread(self.notify, msg.splitlines()[0], severity="information" if ok else "error",
                                  timeout=10)
            # (it wasn't there before — as the overwrite check found, never judged by a measured size of 0: a size check
            # that timed out on a big folder says 0 too): offer to remove the partial copy
            if run["cancelled"] and not existed and not before:
                self.call_from_thread(self._scp_cleanup_partial, h, direction, target, name)
        self.run_worker(work, thread=True, group="scp")
