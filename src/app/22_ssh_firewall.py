    # =========================================================================================
    # --- WIREGUARD & REMOTE HEALTH MONITOR (pages) ---
    # =========================================================================================
    def _compose_wg_health_panes(self) -> ComposeResult:
        with LazyPane(id="view-firewall", classes="view-pane"):
            yield Label("Firewall: what's active, what collides, and the rules. Every change shows exactly what it "
                        "does, asks first, and saves the current rules beforehand (🕘 Restore puts them back).",
                        classes="hint")
            with Horizontal(classes="toolbar"):
                yield Button("🔄 Refresh (reads rules — sudo)", variant="primary", id="btn-fw-refresh")
                yield Button("📖 ufw vs iptables — which one?", id="btn-fw-guide")
                yield Button("💾 Back Up Rules Now", id="btn-fw-backup")
                yield Button("🕘 Restore Rules…", id="btn-fw-restore")
                yield Button("📜 Show All Rules", id="btn-fw-showall")
            with Horizontal(classes="toolbar"):
                yield Button("✅ ufw: Turn On…", variant="success", id="btn-fw-ufw-on")
                yield Button("⏹ ufw: Turn Off…", id="btn-fw-ufw-off")
                yield Button("➕ ufw: Allow / Deny / Limit…", variant="primary", id="btn-fw-ufw-add")
                yield Button("🗑 ufw: Delete a Rule…", variant="error", id="btn-fw-ufw-del")
                yield Button("⚙ ufw: Defaults & Logging…", id="btn-fw-ufw-defaults")
                yield Button("♻ ufw: Reset…", variant="error", id="btn-fw-ufw-reset")
            with Horizontal(classes="toolbar"):
                yield Button("➕ iptables: Allow a Port…", id="btn-fw-ipt-add")
                yield Button("🗑 iptables: Delete a Rule…", variant="error", id="btn-fw-ipt-del")
                yield Button("💾 iptables: Make Permanent…", id="btn-fw-ipt-save")
            yield TextArea("", id="fw-status", read_only=True)
            yield DataTable(id="fw-table")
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
            with Horizontal(classes="toolbar"):
                yield Button("✅ Choose Hosts to Monitor…", variant="success", id="btn-health-hosts")
                yield Button("🔄 Refresh Now", variant="primary", id="btn-health-refresh")
                yield Checkbox("Auto-refresh", value=True, id="health-auto")
                yield Label("every", classes="inline-chk")
                yield Select([("5 s", 5), ("10 s", 10), ("30 s", 30), ("60 s", 60)], value=10, allow_blank=False,
                             id="health-interval")
            yield DataTable(id="health-table")
            yield TextArea("", id="health-detail", read_only=True)

    # ----- SSH tabs + 📁 scp -----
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

    def refresh_scp_page(self) -> None:
        try:
            t = self.query_one("#scp-table", DataTable)
        except Exception:
            return
        t.clear()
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
                h = next((x for x in self._scp_hosts() if self._scp_target(x) == e["target"]), None)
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
                    ("➕ Add a host (makes a key if you have none)…", self._ssh_add_host)]
        k = self._table_row("ssh-keys-table", keys)
        if not k:
            return []
        return [("📋 Copy the public key (to paste on a host or a website)",
                 lambda: self._handle_ssh_button("btn-ssh-copykey")),
                ("➕ Add a host…", self._ssh_add_host),
                ("👁 Show the public key", lambda: self._show_text(f"🔑 {k['name']}.pub", Path(k["pub_path"]).read_text(
                    errors="replace"))),
                ("+ Generate another key…", lambda: self._handle_ssh_button("btn-ssh-genkey"))]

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
                ("☁️ Create an rclone remote for it…", lambda: act("btn-ssh-mkremote")),
                ("🔑 Re-run the key setup", lambda: act("btn-ssh-resetup")),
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
        name = os.path.basename(src.rstrip("/")) or src

        def check() -> tuple[str | None, bool]:   # over ssh: in the background
            why = ssh_host_problem(h)
            if why:
                return why, False
            if direction == "up":
                rc, out = self._scp_ssh(h, f"cd {self._rq(dst)} 2>/dev/null && "
                                           f"test -e {shlex.quote(name)} && echo EXISTS || echo FREE")
                return None, "EXISTS" in out
            return None, os.path.exists(os.path.join(dst, name))
        self._in_background(check, lambda res: self._scp_checked(h, direction, src, dst, o, name, *res),
                            f"⏳ Checking {self._scp_target(h)}…")

    def _scp_checked(self, h: dict, direction: str, src: str, dst: str, o: dict, name: str, why: str | None,
                     exists: bool) -> None:
        self.set_status("")
        if why:   # checked again here, so 🔁 Run Selected Again can't skip it either
            self._result("SSH key required", False, f"Copying files needs a key login to {self._scp_target(h)}. {why}")
            return
        where = f"{self._scp_target(h)}:{dst.rstrip('/')}/{name}" if direction == "up" else os.path.join(dst, name)
        if exists:
            self._confirm("Overwrite?", f"{where} already exists. Copying replaces it — and for a folder, the files "
                          "with the same names inside it.", "Overwrite", lambda: self._scp_run(h, direction, src, dst, o))
        else:
            self._scp_run(h, direction, src, dst, o)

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
        return [("🔁 Run it again", lambda: self._handle_scp_button("btn-scp-again"))]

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
                      "Delete It", rm, "warning")

    def _scp_run(self, h: dict, direction: str, src: str, dst: str, o: dict) -> None:
        t = self._scp_target(h)
        args = ["scp"] + self._scp_mux() + self._scp_args(h) + ["-r", "-q"]
        if o.get("preserve"):
            args.append("-p")
        if o.get("compress"):
            args.append("-C")
        if o.get("limit"):
            args += ["-l", str(int(float(o["limit"]) * 8192))]     # scp counts Kbit/s
        rsrc = f"{t}:{src}" if direction == "down" else src
        rdst = f"{t}:{dst}" if direction == "up" else dst
        args += [rsrc, rdst]
        name = os.path.basename(src.rstrip("/")) or src
        target = os.path.join(dst, name) if direction == "down" else f"{dst.rstrip('/')}/{name}"
        hist = self.state.setdefault("scp_history", [])
        entry = {"when": time.time(), "dir": direction, "target": t, "host_label": h.get("alias") or h["host"],
                 "src": src, "dst": dst, "opts": o, "result": "⏳", "id": f"{time.time():.6f}"}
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
                self.call_from_thread(self.refresh_scp_page)
                self.call_from_thread(modal.finish, False, "⏹ Cancelled before anything was copied.")
                return
            try:
                run["proc"] = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            except FileNotFoundError:
                self.call_from_thread(modal.finish, False, "scp isn't installed.")
                return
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
            err = (run["proc"].stderr.read() or "").strip()
            rc = run["proc"].returncode
            el = time.time() - started
            ok = rc == 0 and not run["cancelled"]
            entry["result"] = "✅" if ok else ("⏹" if run["cancelled"] else "❌")
            save_state(self.state)
            self.call_from_thread(self.refresh_scp_page)
            if ok:
                msg = (f"✅ Done — {human_size(total)} in {fmt_duration(int(el))}"
                       + (f" ({human_size(total / max(el, 0.1))}/s)" if total else "") + f"\n{rsrc} → {rdst}")
            elif run["cancelled"]:
                msg = f"⏹ Stopped. Part of {name} may already be at {rdst} — copy it again to finish."
            else:
                msg = f"❌ scp failed (exit {rc}): {err[-600:]}"
            self.scp_active.pop(entry["id"], None)
            self.call_from_thread(self.refresh_scp_page)
            self.call_from_thread(modal.finish, ok, msg)
            self.call_from_thread(self.notify, msg.splitlines()[0], severity="information" if ok else "error",
                                  timeout=10)
            if run["cancelled"] and not before:      # it wasn't there before: offer to remove the partial copy
                self.call_from_thread(self._scp_cleanup_partial, h, direction, target, name)
        self.run_worker(work, thread=True, group="scp")

    # ----- 🔥 Firewall -----
    def refresh_fw_page(self, prompt: bool = True) -> None:
        root = (prompt and self._prime_sudo()) or \
            subprocess.run(["sudo", "-n", "true"], capture_output=True).returncode == 0
        try:
            self.query_one("#fw-status", TextArea).load_text("⏳ Reading the firewall…")
        except Exception:
            return
        self._fw_worker(root)

    @work(thread=True, exclusive=True, group="fw")
    def _fw_worker(self, root: bool) -> None:
        rep = firewall_report(root)
        self.call_from_thread(self._fw_show, rep)

    def _fw_show(self, r: dict) -> None:
        self.fw = r
        ufw = {None: "not installed", "inactive": "installed, OFF", "active": "ON", "active?": "running (🔄 Refresh "
               "with sudo to read its rules)"}[r["ufw"]]
        lines = [f"ufw:        {ufw}" + (f"   (defaults: {r.get('ufw_defaults')})" if r.get("ufw_defaults") else ""),
                 f"firewalld:  {'ON' if r['firewalld'] else 'off'}",
                 f"iptables:   {r['variant'] or 'not found'} variant" + (f", {len(r['ipt_rules'])} INPUT rule(s)"
                                                                       if r["root"] else ""),
                 f"nftables:   " + (", ".join(t.replace('table ', '') for t in r["nft_tables"]) or "no tables")
                 + ("   · nftables.service enabled" if r["nft_service"] else ""),
                 f"Also:       Docker {'running' if r['docker'] else 'off'} · fail2ban "
                 f"{'running' if r['fail2ban'] else 'off'} · iptables-persistent "
                 f"{'installed' if r['persistent'] else 'not installed'}"
                 + (f" · SSH on port {r['ssh_port']}" if r["root"] else ""), ""]
        if not r["root"]:
            lines.append("🔒 Rules need sudo to read — press 🔄 Refresh.")
        lines += ["Collisions & notes:" if r["collisions"] else "✅ No collisions found."] + \
                 [f"  {c}" for c in r["collisions"]]
        lines += ["", "Not sure which to use? 📖 ufw vs iptables — which one? explains the pros, cons and collisions."]
        self.query_one("#fw-status", TextArea).load_text("\n".join(lines))
        t = self.query_one("#fw-table", DataTable)
        t.clear()
        self.fw_rows = []
        for n, rule in r["ufw_rules"]:
            self.fw_rows.append(("ufw", n, rule))
            t.add_row(n, "ufw", rule)
        for i, rule in enumerate(r["ipt_rules"], 1):
            if r["ufw"] == "active" and "ufw-" in rule:
                continue        # ufw's own plumbing — managed above
            self.fw_rows.append(("iptables", str(i), rule))
            t.add_row(str(i), "iptables (by hand)" if r["ufw"] == "active" else "iptables", rule)

    def _fw_need(self, then, ufw: bool = False) -> None:
        """Read the firewall as it is right now — in the background (about ten sudo / systemctl / sshd commands; one
        that hangs used to freeze the whole screen) — then call then(report). Nothing is called when sudo isn't
        given or ufw is needed but not installed."""
        if getattr(self, "_fw_busy", False):   # a second press while the first is still reading / changing
            self.set_status("⏳ The firewall is still busy with the last step — a moment…")
            return
        if not self._prime_sudo():
            self.set_status("The firewall needs sudo.")
            return
        self._fw_busy = True
        self.set_status("⏳ Reading the firewall…")
        self._fw_need_worker(then, ufw, False)

    @work(thread=True, group="fw-need")
    def _fw_need_worker(self, then, ufw: bool, installed: bool) -> None:
        try:
            r = firewall_report(True)
        except Exception as e:  # noqa: BLE001 — never leave the page stuck as "busy"
            self.call_from_thread(self._fw_need_failed, str(e))
            return
        self.call_from_thread(self._fw_need_done, then, ufw, installed, r)

    def _fw_need_failed(self, err: str) -> None:
        self._fw_busy = False
        self._result("🔥 Firewall", False, f"Couldn't read the firewall: {err}")

    def _fw_need_done(self, then, ufw: bool, installed: bool, r: dict) -> None:
        self.fw = r
        self.set_status("")
        if ufw and r["ufw"] is None:
            if not installed and self.require_dep_ids(["ufw"], "ufw"):
                self._fw_need_worker(then, ufw, True)   # read it again now that ufw is there
                return
            self._fw_busy = False
            if installed:
                self.set_status("⚠️ ufw still isn't found after installing it — check the install output.")
            return
        self._fw_busy = False
        then(r)

    def _fw_after(self, title: str, rc: int, out: str, backup: str) -> None:
        self._fw_busy = False
        self.refresh_fw_page(prompt=False)

        self._result(title, rc == 0, (out.strip()[-2500:] or ("Done." if rc == 0 else f"exit {rc}"))
                     + (f"\n\nThe rules from before are saved in {backup} (🕘 Restore Rules… puts them back)."
                        if backup and os.path.isdir(backup) else "\n\nNo copy of the rules from before was saved."))
        if getattr(self, "_fw_armed", False):
            self._fw_armed = False

            def keep() -> None:
                self._in_background(lambda: fw_revert_disarm(False), lambda r: self.set_status(
                    "✅ New firewall rules kept." if r[0] else f"⚠️ {r[1]}"))

            def undo() -> None:
                self._in_background(lambda: fw_revert_disarm(True), lambda r: (self.refresh_fw_page(prompt=False),
                                    self.set_status("↩️ The rules from before are back." if r[0] else
                                                    f"⚠️ Couldn't undo: {r[1][-200:]}")))
            self._menu_fns(f"🛟 Can you still reach this computer? (no answer = undone in {FW_REVERT_MINUTES} min)", [
                ("✅ Yes — keep the new rules", keep),
                ("↩️ Undo now — put the rules from before back", undo)])
            self.set_status(f"🛟 Firewall changed over SSH: it's undone by itself in {FW_REVERT_MINUTES} minutes "
                            "unless you choose Keep.")

    def _fw_run(self, title: str, cmds: list[list[str]], no_backup: bool = False) -> None:
        """Make the change in the background (a backup of the rules first, then each command — up to a minute
        each): the screen stays usable meanwhile."""
        if getattr(self, "_fw_busy", False):
            self.set_status("⏳ The firewall is still busy with the last step — a moment…")
            return
        self._fw_busy = True
        self.set_status(f"⏳ Firewall: {title}…")
        self._fw_run_worker(title, cmds, no_backup)

    def _fw_no_backup(self, title: str, cmds: list[list[str]], why: str) -> None:
        self._fw_busy = False
        self.set_status("")
        self._confirm("⚠️ The current rules couldn't be saved",
                      f"Before changing the firewall, its rules are saved so 🕘 Restore Rules… can put them back. "
                      f"That didn't work:\n{why}\n\nNothing was changed. Change it anyway, with no way back?",
                      "Change it anyway", lambda: self._fw_run(title, cmds, no_backup=True), "warning")

    @work(thread=True, group="fw-run")
    def _fw_run_worker(self, title: str, cmds: list[list[str]], no_backup: bool = False) -> None:
        backup, outs, rc = "", [], 0
        try:
            if not no_backup:
                backup = fw_backup(title)
                if backup.startswith("("):   # no copy to go back to: asked first, nothing changed yet
                    self.call_from_thread(self._fw_no_backup, title, cmds, backup)
                    return
            armed = False
            ufw = any(c and c[0] == "ufw" for c in cmds)
            if os.environ.get("SSH_CONNECTION") and backup and os.path.isdir(backup) and \
                    (ufw or any(c and c[0] in ("iptables", "ip6tables", "iptables-restore", "ip6tables-restore")
                                for c in cmds)):
                # 🛟 over SSH: the rules from before come back by themselves unless you confirm you can still connect
                armed, why = fw_revert_arm(backup, ufw)
                if not armed:
                    outs.append(f"(the automatic undo couldn't be set up: {why})")
            for c in cmds:
                rc, out = _sudo_out(*c, timeout=60)
                outs.append(f"$ {shlex.join(c)}\n{out.strip()}")
                if rc != 0:
                    break
            if armed and rc != 0:   # (the change failed: nothing new to keep — the undo puts back what was there)
                _run_quiet(["sudo", "-n", "/bin/bash", str(fw_revert_path()), "failed"], timeout=60)
                _run_quiet(["sudo", "-n", "systemctl", "stop", f"{fw_revert_unit()}.timer"], timeout=20)
                armed = False
            self._fw_armed = armed
            log_activity("Firewall", f"{title}" + ("" if rc == 0 else " (failed)"),
                         "\n".join(shlex.join(c) for c in cmds),
                         [{"type": "fw", "path": backup}] if backup and os.path.isdir(backup) else [])
        except Exception as e:  # noqa: BLE001
            rc = rc or 1
            outs.append(f"error: {e}")
        self.call_from_thread(self._fw_after, title, rc, "\n\n".join(outs), backup)

    def _handle_fw_button(self, bid: str) -> bool:
        if not bid.startswith("btn-fw-"):
            return False
        if bid == "btn-fw-guide":
            self._show_text("📖 ufw vs iptables — which one?", FW_GUIDE)
            return True
        if bid == "btn-fw-refresh":
            self.refresh_fw_page()
            return True
        handler = {"btn-fw-backup": self._fw_backup_now, "btn-fw-restore": self._fw_restore,
                   "btn-fw-showall": self._fw_show_all, "btn-fw-ufw-on": self._ufw_on, "btn-fw-ufw-off": self._ufw_off,
                   "btn-fw-ufw-add": self._ufw_add, "btn-fw-ufw-del": lambda: self._fw_delete("ufw"),
                   "btn-fw-ufw-defaults": self._ufw_defaults, "btn-fw-ufw-reset": self._ufw_reset,
                   "btn-fw-ipt-add": self._ipt_add, "btn-fw-ipt-del": lambda: self._fw_delete("iptables"),
                   "btn-fw-ipt-save": self._ipt_save}.get(bid)
        if handler:
            handler()
        return True

    def _fw_backup_now(self) -> None:
        if self._prime_sudo():
            self.set_status("⏳ Saving the firewall rules…")
            self._fw_backup_worker()

    @work(thread=True, group="fw-read")
    def _fw_backup_worker(self) -> None:   # (sudo commands: never on the screen's thread)
        d = fw_backup("manual")
        self.call_from_thread(self._result, "💾 Firewall rules", not d.startswith("("),
                              f"Saved to {d}" if not d.startswith("(") else d.strip("()"))

    def _fw_show_all(self) -> None:
        if self._prime_sudo():
            self.set_status("⏳ Reading every firewall rule…")
            self._fw_show_all_worker()

    @work(thread=True, group="fw-read")
    def _fw_show_all_worker(self) -> None:
        parts = []
        if shutil.which("ufw"):
            parts.append("=== ufw status verbose ===\n" + _sudo_out("ufw", "status", "verbose")[1])
        parts.append("=== iptables -S ===\n" + _sudo_out("iptables", "-S")[1])
        if shutil.which("nft"):
            parts.append("=== nft list ruleset ===\n" + _sudo_out("nft", "list", "ruleset", timeout=30)[1])
        self.call_from_thread(self._show_text, "📜 All firewall rules", "\n\n".join(parts)[-60000:])

    # -- ufw
    def _ufw_on(self, r: dict | None = None) -> None:
        if r is None:   # read the firewall first (in the background), then come back here
            self._fw_need(lambda rep: self._ufw_on(r=rep), ufw=True)
            return
        if not r:
            return
        if r["ufw"] == "active":
            self._result("ufw", True, "ufw is already on.")
            return
        ports = r.get("ssh_ports") or []
        port = ", ".join(f"{p}/tcp" for p in ports) or "?"
        over_ssh = bool(os.environ.get("SSH_CONNECTION"))
        fields = [{"kind": "note", "value": "Turning ufw on blocks every incoming connection that no rule allows "
                                            "(outgoing traffic is still allowed by default)."}]
        if r["firewalld"]:
            fields.append({"kind": "note", "value": "[bold red]❌ firewalld is running — two firewalls at once "
                                                    "collide. Turn firewalld off first (sudo systemctl disable --now "
                                                    "firewalld).[/bold red]"})
        for c in r["collisions"]:
            if c.startswith("⚠️") or c.startswith("❌"):
                fields.append({"kind": "note", "value": c})
        if not ports:
            fields.append({"kind": "input", "id": "ssh_port_in", "value": "", "placeholder": "22",
                           "label": "[yellow]Couldn't read which port SSH listens on (sshd -T failed).[/yellow] "
                                    "SSH port(s), comma-separated — check /etc/ssh/sshd_config:"})
        fields += [{"kind": "checkbox", "id": "ssh", "value": True,
                    "label": f"Allow SSH (port {port}) first" + (" — you're connected over SSH right now; "
                                                                "without this you'd be locked out" if over_ssh else "")},
                   {"kind": "checkbox", "id": "limit", "value": True,
                    "label": "…with rate limiting (ufw limit: blocks an address after 6 tries in 30 s)"}]
        extra_ports = []
        if self.state.get("smb_shares"):
            extra_ports.append(("Samba", "Samba / SMB shares you set up here"))
        if self.state.get("nfs_exports"):
            extra_ports.append(("nfs", "NFS exports you set up here"))
        for t in self.state.get("wg_tunnels", []):
            if t.get("listen_port"):
                extra_ports.append((f"{t['listen_port']}/udp", f"WireGuard {t['name']}"))
        for i, (pt, why) in enumerate(extra_ports):
            fields.append({"kind": "checkbox", "id": f"x{i}", "value": True, "label": f"Allow {pt} — {why}"})

        def validate(v: dict) -> str | None:
            if r["firewalld"]:
                return "firewalld is running — turn it off first."
            if over_ssh and not v["ssh"]:
                return "You're connected over SSH — leaving SSH out would lock you out. Tick it."
            if v["ssh"] and not ports:
                given = [x.strip() for x in (v.get("ssh_port_in") or "").split(",") if x.strip()]
                if not given or not all(x.isdigit() and 0 < int(x) < 65536 for x in given):
                    return "Type the port(s) SSH listens on (e.g. 22) — guessing wrong would lock you out."
            return None

        def go(v: dict | None) -> None:
            if not v:
                return
            cmds = []
            use = ports or [x.strip() for x in (v.get("ssh_port_in") or "").split(",") if x.strip()]
            if v["ssh"]:
                for p in use:
                    cmds.append(["ufw", "limit" if v["limit"] else "allow", f"{p}/tcp", "comment", "SSH"])
            for i, (pt, why) in enumerate(extra_ports):
                if v.get(f"x{i}"):
                    cmds.append(["ufw", "allow", pt, "comment", why[:60]])
            cmds.append(["ufw", "--force", "enable"])
            self._fw_run("ufw on", cmds)
        self.push_screen(FormModal("✅ Turn ufw on", fields, "Turn On", "warning", validate), go)

    def _ufw_off(self, r: dict | None = None) -> None:
        if r is None:   # read the firewall first (in the background), then come back here
            self._fw_need(lambda rep: self._ufw_off(r=rep), ufw=True)
            return
        if r:
            self._confirm("⏹ Turn ufw off?", "Every listening service becomes reachable from the network until it's "
                          "turned on again. Its rules are kept.", "Turn Off",
                          lambda: self._fw_run("ufw off", [["ufw", "disable"]]), "warning")

    def _ufw_add(self, r: dict | None = None) -> None:
        if r is None:   # read the firewall first (in the background), then come back here
            self._fw_need(lambda rep: self._ufw_add(r=rep), ufw=True)
            return
        if not r:
            return
        fields = [
            {"kind": "select", "id": "action", "label": "Action:", "value": "allow", "options": [
                ("Allow", "allow"), ("Deny (drop silently)", "deny"), ("Reject (tell the sender)", "reject"),
                ("Limit — allow, but block an address after 6 tries in 30 s (good for SSH)", "limit")]},
            {"kind": "input", "id": "port", "label": "Port, range or service name (22, 8000:8100, samba, http):",
             "value": ""},
            {"kind": "select", "id": "proto", "label": "Protocol:", "value": "tcp", "options": [
                ("TCP", "tcp"), ("UDP", "udp"), ("Both", "any")]},
            {"kind": "input", "id": "src", "label": "Only from (blank = anywhere; an address or network like "
                                                    "192.168.1.0/24):", "value": ""},
            {"kind": "input", "id": "comment", "label": "Note (shown in the list):", "value": ""},
        ]
        if r["ufw"] != "active":
            fields.insert(0, {"kind": "note", "value": "ufw is off — the rule is stored and works once ufw is on."})
        over_ssh = bool(os.environ.get("SSH_CONNECTION"))
        sshp = session_ssh_ports(r)
        if over_ssh:
            fields += [{"kind": "note", "value": f"[bold yellow]⚠️ You're connected over SSH (port "
                                                 f"{', '.join(sshp)}). Denying or rejecting that port stops new SSH "
                                                 "logins to this computer.[/bold yellow]"},
                       {"kind": "checkbox", "id": "agree", "value": False,
                        "label": "I understand — I may block my own SSH logins"}]

        def validate(v: dict) -> str | None:
            pt = v["port"].strip()
            if over_ssh and v["action"] in ("deny", "reject") and not v.get("agree") and \
                    rule_blocks_ssh(pt, v["proto"], v["src"], sshp):
                return "This rule blocks SSH — the way you're connected. Tick 'I understand' to add it anyway."
            if not re.fullmatch(r"\d{1,5}(:\d{1,5})?|[A-Za-z][A-Za-z0-9 ._-]*", pt):
                return "Port: a number, a range like 8000:8100, or a service name like samba."
            if ":" in pt and v["proto"] == "any":
                return "A port range needs TCP or UDP."
            if v["src"].strip():
                try:
                    ipaddress.ip_network(v["src"].strip(), strict=False)
                except ValueError:
                    return "'Only from' must be an address or network (192.168.1.0/24)."
            return None

        def go(v: dict | None) -> None:
            if not v:
                return
            pt, src = v["port"].strip(), v["src"].strip()
            cmd = ["ufw", v["action"]]
            if src or pt.replace(":", "").isdigit():
                if v["proto"] != "any" and pt.replace(":", "").isdigit():
                    cmd += ["proto", v["proto"]]
                cmd += ["from", src or "any", "to", "any"]
                cmd += ["port", pt] if pt.replace(":", "").isdigit() else ["app", pt]
            else:
                cmd.append(pt)
            if v["comment"].strip():
                cmd += ["comment", v["comment"].strip()[:60]]
            self._fw_run(f"ufw {v['action']} {pt}", [cmd])
        self.push_screen(FormModal("➕ ufw rule", fields, "Add Rule", "primary", validate), go)

    def _ufw_defaults(self, r: dict | None = None) -> None:
        if r is None:   # read the firewall first (in the background), then come back here
            self._fw_need(lambda rep: self._ufw_defaults(r=rep), ufw=True)
            return
        if not r:
            return
        fields = [
            {"kind": "note", "value": f"Now: {r.get('ufw_defaults') or 'unknown (ufw is off)'}"},
            {"kind": "select", "id": "in", "label": "Incoming (nothing matches a rule):", "value": "deny",
             "options": [("deny — recommended", "deny"), ("reject", "reject"), ("allow — no protection", "allow")]},
            {"kind": "select", "id": "out", "label": "Outgoing:", "value": "allow",
             "options": [("allow — recommended", "allow"), ("deny — you must allow everything you use", "deny")]},
            {"kind": "select", "id": "log", "label": "Logging:", "value": "low",
             "options": [("off", "off"), ("low", "low"), ("medium", "medium"), ("high", "high")]},
        ]

        over_ssh = bool(os.environ.get("SSH_CONNECTION"))
        # the rules in force (ufw on) or the ones it will use when turned on (ufw off)
        texts = [t for _n, t in r.get("ufw_rules") or []] + list(r.get("ufw_added") or [])
        ssh_ok = any(_ufw_rule_is_ssh(text, r.get("ssh_ports") or []) and
                     not re.search(r"\b(deny|reject|limit-?out|out)\b", text, re.I) and
                     ufw_rule_lets_client(text) for text in texts)   # (a rule only for other addresses doesn't)
        if over_ssh and not ssh_ok:
            fields += [{"kind": "note", "value": "[bold red]⚠️ You're connected over SSH and no ufw rule allows SSH. "
                                                 "With incoming 'deny' or 'reject' (and ufw on), new SSH logins stop "
                                                 "working — add an SSH rule first (➕ Add Rule).[/bold red]"},
                       {"kind": "checkbox", "id": "agree", "value": False,
                        "label": "I understand — apply anyway"}]

        def validate(v: dict) -> str | None:
            if over_ssh and not ssh_ok and v["in"] != "allow" and not v.get("agree"):
                return "Add an SSH rule first, or tick 'I understand'."
            return None

        def go(v: dict | None) -> None:
            if v:
                self._fw_run("ufw defaults", [["ufw", "default", v["in"], "incoming"],
                                              ["ufw", "default", v["out"], "outgoing"], ["ufw", "logging", v["log"]]])
        self.push_screen(FormModal("⚙ ufw defaults & logging", fields, "Apply", "warning", validate), go)

    def _ufw_reset(self, r: dict | None = None) -> None:
        if r is None:   # read the firewall first (in the background), then come back here
            self._fw_need(lambda rep: self._ufw_reset(r=rep), ufw=True)
            return
        if r:
            self._confirm("♻ Reset ufw?", "Turns ufw off and deletes ALL its rules (ufw keeps .rules backups in "
                          "/etc/ufw, and this tool saves a copy too). Everything becomes reachable until you turn it on "
                          "again.", "Reset ufw", lambda: self._fw_run("ufw reset", [["ufw", "--force", "reset"]]))

    # -- iptables
    def _ipt_add(self, r: dict | None = None) -> None:
        if r is None:   # read the firewall first (in the background), then come back here
            self._fw_need(lambda rep: self._ipt_add(r=rep))
            return
        if not r:
            return
        manager = "ufw" if r["ufw"] == "active" else ("firewalld" if r["firewalld"] else "")
        fields = [
            {"kind": "input", "id": "port", "label": "Port or range (22, 8000:8100):", "value": ""},
            {"kind": "select", "id": "proto", "label": "Protocol:", "value": "tcp", "options": [("TCP", "tcp"),
                                                                                               ("UDP", "udp")]},
            {"kind": "input", "id": "src", "label": "Only from (blank = anywhere):", "value": ""},
            {"kind": "select", "id": "target", "label": "Action:", "value": "ACCEPT",
             "options": [("ACCEPT (allow)", "ACCEPT"), ("DROP (block silently)", "DROP"),
                         ("REJECT (block, tell the sender)", "REJECT")]},
            {"kind": "note", "value": "[dim]Added at the top of INPUT, so it wins over later rules. Gone after a reboot "
                                      "unless you 💾 Make Permanent.[/dim]"},
        ]
        if manager:
            fields.insert(0, {"kind": "note", "value": f"[bold yellow]⚠️ {manager} is managing this firewall. A rule "
                                                       f"added here sits outside {manager}: it doesn't show in "
                                                       f"{manager}, isn't saved by it, and can be overridden or "
                                                       f"cleared when {manager} reloads. Usually you want "
                                                       f"{'➕ Allow / Deny / Limit (ufw)' if manager == 'ufw' else 'firewall-cmd'} "
                                                       "instead.[/bold yellow]"})
            fields.append({"kind": "checkbox", "id": "anyway", "value": False,
                           "label": f"Add it with iptables anyway — I understand it's outside {manager}"})
        over_ssh = bool(os.environ.get("SSH_CONNECTION"))
        sshp = session_ssh_ports(r)
        if over_ssh:
            fields += [{"kind": "note", "value": f"[bold red]⚠️ You're connected over SSH (port {', '.join(sshp)}). "
                                                 "A DROP or REJECT rule for that port goes before everything else — "
                                                 "it cuts this session off at once.[/bold red]"},
                       {"kind": "checkbox", "id": "agree", "value": False,
                        "label": "I understand — I may lose this SSH session"}]

        def validate(v: dict) -> str | None:
            if not re.fullmatch(r"\d{1,5}(:\d{1,5})?", v["port"].strip()):
                return "Port: a number or a range like 8000:8100."
            if over_ssh and v["target"] != "ACCEPT" and not v.get("agree") and \
                    rule_blocks_ssh(v["port"].strip(), v["proto"], v["src"], sshp):
                return "This rule blocks SSH — the session you're using. Tick 'I understand' to add it anyway."
            if v["src"].strip():
                try:
                    ipaddress.ip_network(v["src"].strip(), strict=False)
                except ValueError:
                    return "'Only from' must be an address or network."
            if manager and not v.get("anyway"):
                return f"Tick the box to add it outside {manager} — or use {manager} instead."
            return None

        def go(v: dict | None) -> None:
            if not v:
                return
            cmd = ["iptables", "-I", "INPUT", "1", "-p", v["proto"], "--dport", v["port"].strip()]
            if v["src"].strip():
                cmd += ["-s", v["src"].strip()]
            cmd += ["-m", "comment", "--comment", "backupmanager", "-j", v["target"]]
            self._fw_run(f"iptables {v['target']} {v['port'].strip()}", [cmd])
        self.push_screen(FormModal("➕ iptables rule", fields, "Add Rule", "warning", validate), go)

    def _ipt_save(self, r: dict | None = None) -> None:
        if r is None:   # read the firewall first (in the background), then come back here
            self._fw_need(lambda rep: self._ipt_save(r=rep))
            return
        if not r:
            return
        manager = "ufw" if r["ufw"] == "active" else ("firewalld" if r["firewalld"] else "")
        body = ("Saves the current iptables rules so they're loaded again at boot (iptables-persistent / "
                "netfilter-persistent).")
        if manager:
            body += (f"\n\n[bold red]⚠️ {manager} is active.[/bold red] Saving its rules with iptables-persistent too "
                     f"means both load rules at boot — duplicates and contradictions. Use {manager}'s own rules "
                     "instead unless you know you want this.")
        if not shutil.which("netfilter-persistent"):
            body += ("\n\nnetfilter-persistent isn't installed — install the 'iptables-persistent' package (Debian / "
                     "Ubuntu) or 'iptables-services' (Fedora / RHEL) first; this saves to /etc/iptables/rules.v4 / "
                     "rules.v6 either way.")
        cmds = [["netfilter-persistent", "save"]] if shutil.which("netfilter-persistent") else \
            [["sh", "-c", "mkdir -p /etc/iptables && iptables-save > /etc/iptables/rules.v4 && "
                          "ip6tables-save > /etc/iptables/rules.v6"]]
        self._confirm("💾 Make iptables rules permanent?", body, "Save Rules",
                      lambda: self._fw_run("iptables save", cmds), "error" if manager else "warning")

    # -- delete a rule (either kind)
    def _fw_delete(self, kind: str, preset: tuple | None = None, r: dict | None = None) -> None:
        if r is None:   # read the firewall first (in the background), then come back here
            self._fw_need(lambda rep: self._fw_delete(kind=kind, preset=preset, r=rep), ufw=(kind == "ufw"))
            return
        if not r:
            return
        if kind == "ufw":   # numbers from ufw right now: an older list may be off by one after any change
            rows = [("ufw", n, text) for n, text in r.get("ufw_rules") or []]
            if preset and (preset[1], preset[2]) not in {(x[1], x[2]) for x in rows}:
                self._result("Delete a rule", False, "The rules changed since this list was shown — nothing was "
                             "deleted. The page is refreshed; pick the rule again.")
                self.refresh_fw_page(False)
                return
        else:
            rows = [x for x in getattr(self, "fw_rows", []) if x[0] == kind]
        if not rows:
            self._result("Delete a rule", True, f"No {kind} rules to delete." + (" (ufw is off.)" if kind == "ufw" and
                                                                                 r["ufw"] != "active" else ""))
            return

        def do(key: str) -> None:
            row = preset if preset and preset[1] == key and kind != "ufw" else \
                next((x for x in rows if x[1] == key), None)
            if row is None:
                self._result("Delete a rule", False, "That rule isn't in the list any more — nothing was deleted.")
                self.refresh_fw_page(False)
                return
            if kind == "ufw":
                title, cmd = f"Delete ufw rule {row[1]}?", [["ufw", "--force", "delete", row[1]]]
            else:
                spec = row[2].split(None, 2)[2] if row[2].startswith("-A ") else row[2]
                title, cmd = "Delete this iptables rule?", [["iptables", "-D", "INPUT", *shlex.split(spec)]]
            warn = ""
            ports = session_ssh_ports(r) or ["22"]   # (22 only when not on SSH at all: just for the hint)
            ipt_ssh = kind != "ufw" and "ACCEPT" in row[2] and (
                re.search(r"--dports? (?:\S*,)?(?:" + "|".join(map(re.escape, ports)) + r")\b", row[2])
                or re.search(r"\bssh\b", row[2])
                or re.search(r"\bESTABLISHED\b", row[2]))   # "keep open connections": your SSH session is one
            if (ipt_ssh or (kind == "ufw" and _ufw_rule_is_ssh(row[2], ports))) and \
                    os.environ.get("SSH_CONNECTION"):
                warn = "\n\n[bold red]⚠️ This looks like the SSH rule and you're connected over SSH — deleting it " \
                       "can lock you out.[/bold red]"
            def checked(rep: dict) -> None:
                # ufw deletes by number: read the rules again right before, so a rule added in the meantime (fail2ban,
                # another admin) can't shift the numbers and make this delete a different rule — the SSH one, say
                if kind == "ufw" and (row[1], row[2]) not in {(n, t) for n, t in rep.get("ufw_rules") or []}:
                    self._result("Delete a rule", False, "The rules changed while you were deciding — nothing was "
                                 "deleted. The page is refreshed; pick the rule again.")
                    self.refresh_fw_page(False)
                    return
                self._fw_run(f"delete {kind} rule", cmd)
            self._confirm(title, f"{row[2]}{warn}", "Delete Rule",
                          lambda: self._fw_need(checked, ufw=True) if kind == "ufw" else checked({}))
        if preset:
            do(preset[1])
            return
        self.push_screen(FormModal(f"🗑 Delete a {kind} rule", [
            {"kind": "select", "id": "rule", "label": "Rule:", "options": [(f"{x[1]}. {x[2]}"[:110], x[1]) for x in rows],
             "value": rows[0][1]}], "Next ›", "primary"), lambda v: v and do(v["rule"]))

    def _fw_row_menu(self) -> list:
        row = self._table_row("fw-table", getattr(self, "fw_rows", []))
        if not row:
            return []
        return [(f"🗑 Delete this {row[0]} rule…", lambda: self._fw_delete(row[0], row))]

    def _fw_restore(self, pick: str = "", r: dict | None = None) -> None:
        if not self._prime_sudo():
            return
        dirs = sorted((d for d in FW_BACKUP_DIR.iterdir() if d.is_dir()), reverse=True) if FW_BACKUP_DIR.is_dir() else []
        if not dirs:
            self._result("🕘 Restore", True, "No saved rules yet — they're saved automatically before every change, "
                         "or with 💾 Back Up Rules Now.")
            return
        if r is None:   # read the firewall first (in the background), then come back here
            self._fw_need(lambda rep: self._fw_restore(pick, rep))
            return
        opts = [(d.name.replace("_", " "), str(d)) for d in dirs[:40]]
        fields = [{"kind": "select", "id": "dir", "label": "Saved rules:", "options": opts,
                   "value": pick if pick in [o[1] for o in opts] else opts[0][1]},
                  {"kind": "select", "id": "what", "label": "Restore:", "value": "ufw" if shutil.which("ufw") else "ipt",
                   "options": [("ufw's rule files, then reload ufw (when ufw manages the firewall)", "ufw"),
                               ("The whole iptables rule set (iptables-restore)", "ipt")]},
                  {"kind": "note", "value": "[dim]Restoring the whole iptables set also replaces rules Docker, "
                                            "WireGuard or fail2ban added since — restart those services afterwards. "
                                            "With ufw active, restore ufw's files instead.[/dim]"}]
        over_ssh = bool(os.environ.get("SSH_CONNECTION"))
        sshp = session_ssh_ports(r)
        if over_ssh:
            fields += [{"kind": "note", "value": f"[bold red]⚠️ You're connected over SSH (port {', '.join(sshp)}). "
                                                 "If the saved rules don't let SSH in, restoring them cuts this "
                                                 "session off.[/bold red]"},
                       {"kind": "checkbox", "id": "agree_ssh", "value": False,
                        "label": "I understand — I may lose this SSH session"}]

        v6 = ":" in (os.environ.get("SSH_CONNECTION") or "").split(" ")[0]   # (this session came in over IPv6)

        def saved_text(v: dict) -> str:
            d = Path(v["dir"])
            if v["what"] != "ufw":
                files = [d / ("ip6tables.rules" if v6 else "iptables.rules")]
            else:
                files = [f for f in (d / "ufw").glob("*user*.rules") if ("user6" in f.name) == v6]
            try:
                return "\n".join(f.read_text(errors="replace") for f in files if f.exists())
            except OSError:
                return ""

        def validate(v: dict) -> str | None:
            if over_ssh and not v.get("agree_ssh") and not backup_allows_ssh(saved_text(v), sshp):
                return ("Those saved rules don't seem to let SSH in on port " + ", ".join(sshp or ["?"]) +
                        " — restoring them would cut you off. Tick 'I understand' to restore them anyway.")
            return None

        def go(v: dict | None) -> None:
            if not v:
                return
            d = Path(v["dir"])
            if v["what"] == "ufw":
                files = list((d / "ufw").glob("*")) if (d / "ufw").is_dir() else []
                if not files:
                    self._result("🕘 Restore", False, "That backup has no ufw files.")
                    return
                cmds = [["install", "-m", "640", str(f), "/" + f.name.replace("_", "/", 2)] for f in files] + \
                       [["ufw", "reload"]]
            else:
                if not (d / "iptables.rules").exists():
                    self._result("🕘 Restore", False, "That backup has no iptables rules.")
                    return
                cmds = [["iptables-restore", str(d / "iptables.rules")]]
                if (d / "ip6tables.rules").exists():
                    cmds.append(["ip6tables-restore", str(d / "ip6tables.rules")])
            self._fw_run("restore", cmds)
        self.push_screen(FormModal("🕘 Restore firewall rules", fields, "Restore", "warning", validate, agree=True), go)

