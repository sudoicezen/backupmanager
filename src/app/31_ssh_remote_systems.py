    # =========================================================================================
    # --- SSH: KEYS & REMOTE HOSTS PAGE ---
    # =========================================================================================
    def _compose_ssh_pane(self) -> ComposeResult:
        with LazyPane(id="view-ssh", classes="view-pane"):
            yield self._ssh_tabbar("view-ssh")
            yield Label(
                "Set up passwordless SSH logins (used by rclone SFTP remotes, Borg over ssh:// and restic sftp:). "
                "≡ Actions › ➕ Add Host: type its address, or scan your network for it. "
                "After a key is set up on a host you'll be offered an rclone remote for it. To lock a host's SSH "
                "server down, select it below and press 🛡️ Harden SSH on Selected Host.",
                classes="hint",
            )
            with Horizontal(classes="toolbar"):
                yield Button("➕ Add Host…", variant="success", id="btn-ssh-add")
                yield Button("+ Generate New Key", variant="primary", id="btn-ssh-genkey")
                yield Button("📋 Copy Public Key", id="btn-ssh-copykey")
                yield Button("🩺 Check My Keys", id="btn-ssh-checkkeys")
                yield Button("🗝 Keys Allowed Here", id="btn-ssh-allowedhere")
                yield Button("Refresh", id="btn-ssh-refresh")
            yield Label("Local SSH Keys (~/.ssh):", classes="section-header")
            yield DataTable(id="ssh-keys-table")
            yield Label("SSH Hosts & rclone SFTP Remotes:", classes="section-header")
            with Horizontal(classes="toolbar"):
                yield Button("🛡️ Harden SSH on Selected Host…", variant="warning", id="btn-ssh-harden")
                yield Button("🔓 Undo Hardening", id="btn-ssh-unharden")
                yield Label("[dim]Keys-only login, allowed/blocked users & IPs — with automatic rollback.[/dim]",
                            classes="inline-chk")
            with Horizontal(classes="toolbar"):
                yield Button("🖥️ Open SSH Session", variant="success", id="btn-ssh-open")
                yield Button("🧪 Test Connection", variant="primary", id="btn-ssh-test")
                yield Button("☁️ Create rclone Remote for Host…", variant="success", id="btn-ssh-mkremote")
                yield Button("🔑 Re-run Key Setup for Host", id="btn-ssh-resetup")
                yield Button("- Forget Host", variant="error", id="btn-ssh-forget-del")
            with Horizontal(classes="toolbar"):
                yield Button("⬆ scp: Upload Files to a Host…", id="btn-ssh-scp-up")
                yield Button("⬇ scp: Download Files from a Host…", id="btn-ssh-scp-down")
                yield Button("📜 scp: Recent File Copies", id="btn-ssh-scp-history")
            yield DataTable(id="ssh-hosts-table")

    def _compose_ssh_connect_pane(self) -> ComposeResult:
        with LazyPane(id="view-ssh-connect", classes="view-pane"):
            yield self._ssh_tabbar("view-ssh-connect")
            yield Label("Open an interactive SSH session with any host you've set up here, any rclone SFTP remote, "
                        "or any host named in ~/.ssh/config: press Enter on a host to connect. The app steps aside while you're connected; type "
                        "'exit' (or press Ctrl+D) to come back.", classes="hint")
            with Horizontal(classes="toolbar"):
                yield Button("Connect to Another Host…", variant="primary", id="btn-sshc-other")
                yield Button("➕ Add Host…", id="btn-sshc-add")
                yield Button("📋 Copy ssh Command", id="btn-sshc-copy")
                yield Button("Refresh", id="btn-sshc-refresh")
            with Horizontal(classes="toolbar"):
                yield Button("🛰️ Manage Remote System", variant="warning", id="btn-sshc-manage")
                yield Button("📦 Deploy to Hosts…", variant="success", id="btn-sshc-deploy")
                yield Button("🧹 Remove from Host…", id="btn-sshc-undeploy")
                yield Button("🔍 Check Remote Versions", id="btn-sshc-versions")
            with Horizontal(classes="toolbar"):
                yield Button("⬆ scp: Upload Files to a Host…", id="btn-sshc-scp-up")
                yield Button("⬇ scp: Download Files from a Host…", id="btn-sshc-scp-down")
                yield Button("📜 scp: Recent File Copies", id="btn-sshc-scp-history")

            with Horizontal(classes="toolbar"):
                yield Label("Run a command instead of a shell (optional):", classes="inline-chk")
                yield Input(placeholder="e.g. htop, or sudo apt update && sudo apt upgrade", id="sshc-cmd")
            yield DataTable(id="sshc-table")

    def refresh_ssh_connect(self) -> None:
        if not getattr(self, "ssh_hosts_view", None):
            self.refresh_ssh_page()  # builds the hosts list (backupmanager hosts + rclone SFTP remotes)
        seen = set()
        rows: list[dict] = []
        for h in self.ssh_hosts_view:
            key = (h.get("user", ""), h["host"], str(h.get("port") or 22))
            seen.add(key)
            rows.append({**h, "from": "rclone remote " + h["remote"] if h.get("remote") else "backupmanager"})
        for h in ssh_config_hosts():
            key = (h.get("user", ""), h["host"], str(h.get("port") or 22))
            if key in seen:
                continue
            rows.append({**h, "from": "~/.ssh/config"})
        self.sshc_hosts = rows
        t = self.query_one("#sshc-table", DataTable)
        t.clear()
        known = self.state.get("remote_versions", {})
        for h in rows:
            name = h.get("alias") or h["host"]
            t.add_row(name, h.get("host") or "-", h.get("user") or "(default)", str(h.get("port") or 22),
                      h.get("key_file") or "(default)", h["from"], remote_status_text(known.get(self._remote_key(h))))
        if not rows:
            t.add_row("No hosts yet", "-", "-", "-", "-", "Add some on SSH → 🔑 Hosts & Keys", "")

    def _ssh_open_session(self, h: dict, command: str = "") -> None:
        args = ssh_session_command(h, command)
        who = h.get("alias") or (f"{h['user']}@{h['host']}" if h.get("user") else h["host"])
        why = ssh_host_problem(h)
        if why:   # only the initial SSH setup (installing a key) may use a password
            self._result("SSH key required", False, f"Sessions to {who} need a key login. {why}")
            return
        with self.suspend():
            print("\033[2J\033[H", end="")
            print(f">>> {' '.join(shlex.quote(a) for a in args)}")
            print(">>> Type 'exit' or press Ctrl+D to return to backupmanager.\n")
            try:
                res = subprocess.run(args)
                rc = 130 if res.returncode == -signal.SIGINT else res.returncode     # (Ctrl+C: you ended it)
            except FileNotFoundError:
                rc = 127
                print("ssh is not installed.")
            except KeyboardInterrupt:
                rc = 130
            if rc not in (0, 130):
                try:
                    input(f"\nssh exited with code {rc}. Press Enter to return to backupmanager… ")
                except EOFError:
                    pass
        self.set_status(f"Closed SSH session with {who}" + (f" (exit code {rc})" if rc not in (0, 130) else "") + ".")

    # --- Manage a remote system: run this backupmanager there ---
    @staticmethod
    def _remote_key(h: dict) -> str:
        return h.get("alias") or f"{h.get('user', '')}@{h['host']}:{h.get('port') or 22}"

    @work(thread=True, exclusive=True, group="remote-versions")
    def _remote_versions_worker(self, hosts: list[dict]) -> None:
        results: dict[str, dict] = {}
        lock = threading.Lock()

        def one(h: dict) -> None:
            info = probe_remote_batch(h)
            with lock:
                results[self._remote_key(h)] = info

        threads = [threading.Thread(target=one, args=(h,), daemon=True) for h in hosts]
        for th in threads:
            th.start()
        for th in threads:
            th.join(timeout=30)
        self.call_from_thread(self._remote_versions_done, results)

    def _remote_versions_done(self, results: dict) -> None:
        self.state.setdefault("remote_versions", {}).update(results)
        save_state(self.state)
        self.refresh_ssh_connect()
        older = [k for k, v in results.items() if "older" in remote_status_text(v) or v.get("version") == ""
                 and not v.get("error")]
        self.set_status(f"✅ Checked {len(results)} host(s)." + (f" Not installed or older on: {', '.join(older)} — "
                        "🛰️ Manage Remote System installs/updates it." if older else "")
                        + " Hosts that need a password show 'needs password/key' (Manage still works).")

    def _remote_install(self, h: dict, data: bytes, digest: str) -> tuple[dict | None, str]:
        """Inside a suspended terminal: probe the host and install/update this script. (info, problem)."""
        who = h.get("alias") or (f"{h['user']}@{h['host']}" if h.get("user") else h["host"])
        print(f">>> Checking {who} (Python, OS, installed backupmanager)…", flush=True)
        try:
            res = subprocess.run(remote_ssh(h, REMOTE_PROBE), text=True, stdout=subprocess.PIPE, timeout=120)
        except (OSError, subprocess.TimeoutExpired) as e:
            print(f"!!! Couldn't run ssh: {e}")
            res = None
        if res is None or res.returncode == 255:
            note = f"Couldn't connect to {who}."
            print(f"\n!!! {note} Check the host, your key or password, and that sshd runs there.")
            return None, note
        info = parse_remote_probe(res.stdout)
        print(f"    OS: {info['os'] or 'unknown'} · Python: {info['pyver'] or 'none'} · "
              f"backupmanager: {info['version'] or 'not installed'}")
        if not info["python"] or (info["pyver"] and version_tuple(info["pyver"]) < REMOTE_MIN_PY):
            note = f"{who} needs Python 3.10 or newer."
            print(f"\n!!! {note} On that machine run:\n      {remote_python_hint(info['osid'])}\n    then try again.")
            return info, note
        rv = info["version"]
        if rv and version_tuple(rv) > version_tuple(APP_VERSION):
            print(f"    {who} already has a newer backupmanager ({rv}); keeping it.")
            return info, ""
        if rv == APP_VERSION:
            print("    Already up to date.")
            return info, ""
        print(f">>> {'Updating' if rv else 'Installing'} backupmanager {APP_VERSION} at {REMOTE_SCRIPT} on {who}…",
              flush=True)
        copy = ('set -e; d="$HOME/.local/bin"; mkdir -p "$d"; cat > "$d/.backupmanager.py.tmp"; '
                'sum=$(sha256sum "$d/.backupmanager.py.tmp" | cut -d" " -f1); '
                f'if [ "$sum" != "{digest}" ]; then rm -f "$d/.backupmanager.py.tmp"; '
                'echo "CHECKSUM MISMATCH"; exit 3; fi; '
                'chmod 755 "$d/.backupmanager.py.tmp"; '
                '[ -f "$d/backupmanager.py" ] && cp -p "$d/backupmanager.py" "$d/backupmanager.py.bak" || true; '
                'sync "$d/.backupmanager.py.tmp" 2>/dev/null || sync; '
                'mv -f "$d/.backupmanager.py.tmp" "$d/backupmanager.py"; echo COPIED')
        try:
            cp = subprocess.run(remote_ssh(h, copy), input=data, stdout=subprocess.PIPE, timeout=300)
            copied = cp.returncode == 0 and b"COPIED" in cp.stdout
        except (OSError, subprocess.TimeoutExpired):
            copied = False
        if not copied:
            note = f"Copying to {who} failed."
            print(f"\n!!! {note} Nothing was changed there.")
            return info, note
        print("    Copied and checksum verified.")
        info["version"] = APP_VERSION
        return info, ""

    def _remote_login_setup(self, h: dict, mode: str, add_cmd: bool, purge: bool = False) -> tuple[dict, str]:
        """Inside a suspended terminal: set (or remove) the SSH-login hook and the `backupmanager` command."""
        args = [mode, "1" if add_cmd else "0"] + (["purge"] if purge else [])
        try:
            res = subprocess.run(remote_ssh(h, "python3 - " + " ".join(args)), input=REMOTE_LOGIN_SETUP, text=True,
                                 stdout=subprocess.PIPE, timeout=60)
        except (OSError, subprocess.TimeoutExpired) as e:
            return {}, f"couldn't change the login files: {e}"
        out = parse_remote_probe("")
        warn = ""
        for line in res.stdout.splitlines():
            k, _, v = line.partition("=")
            if k == "BM_EDITED":
                print(f"    Updated {v} (a backup of the original is kept as {os.path.basename(v)}.bak-backupmanager)")
            elif k == "BM_CMD":
                out["command"] = "yes" if v == "yes" else ""
                print("    Added the `backupmanager` command." if v == "yes" else "    Removed the `backupmanager` command.")
            elif k == "BM_SCRIPT":
                print("    Removed ~/.local/bin/backupmanager.py.")
            elif k == "BM_WARN":
                warn = v
                print(f"    ⚠️ Note: {v}.")
        if res.returncode != 0 or "BM_DONE=1" not in res.stdout:
            return out, "couldn't change the login files there"
        out["login"] = "" if mode in ("off", "remove") else mode
        return out, ""

    def _remote_close(self, h: dict) -> None:
        cmd = remote_ssh_close(h)
        if not cmd:
            return
        try:
            subprocess.run(cmd, capture_output=True, timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            pass

    def _local_script_bytes(self) -> tuple[bytes, str] | None:
        try:
            data = running_script_path().read_bytes()
        except OSError as e:
            self.set_status(f"⚠️ Can't read this script ({running_script_path()}): {e.strerror or e}")
            return None
        return data, hashlib.sha256(data).hexdigest()

    def _remember_remote(self, h: dict, info: dict | None, extra: dict | None = None) -> None:
        if info:
            self.state.setdefault("remote_versions", {})[self._remote_key(h)] = {**info, **(extra or {})}

    def _manage_remote(self, h: dict) -> None:
        who = h.get("alias") or (f"{h['user']}@{h['host']}" if h.get("user") else h["host"])
        why = ssh_host_problem(h)
        if why:
            self._result("SSH key required", False, f"Managing {who} needs a key login. {why}")
            return
        got = self._local_script_bytes()
        if not got:
            return
        data, digest = got
        note = ""
        with self.suspend():
            print("\033[2J\033[H", end="")
            print(f"🛰️  Managing {who} with backupmanager {APP_VERSION}\n")
            info, note = self._remote_install(h, data, digest)
            if info is not None and not note:
                print(f"\n>>> Starting backupmanager on {who}. Quit it (q) to come back here.\n"
                      "    The first start there sets up its interface library, as it did here.\n", flush=True)
                time.sleep(1.5)
                try:
                    rc = subprocess.run(remote_ssh(h, "BACKUPMANAGER_RUNNING=1 python3 ~/.local/bin/backupmanager.py",
                                                   tty=True)).returncode
                    rc = 130 if rc == -signal.SIGINT else rc
                except (OSError, KeyboardInterrupt):
                    rc = 130
                if rc not in (0, 130):
                    note = f"backupmanager on {who} exited with code {rc}."
            self._remote_close(h)
            if note:
                try:
                    input("\nPress Enter to return to backupmanager… ")
                except EOFError:
                    pass
        self._remember_remote(h, info)
        save_state(self.state)
        self.refresh_ssh_connect()
        self.set_status(("⚠️ " + note) if note else f"Back from {who}.")

    # --- Deploy to one or more hosts (no session), with an optional start-at-SSH-login ---
    def _deploy_dialog(self) -> None:
        hosts = [h for h in getattr(self, "sshc_hosts", []) if h.get("host")]
        if not hosts:
            self.set_status("No hosts yet — add some on SSH → 🔑 Hosts & Keys first.")
            return
        sel = self._query_selected_sshc_index()
        fields = [{"kind": "note", "value": f"Installs or updates backupmanager {APP_VERSION} at {REMOTE_SCRIPT} on each "
                                            "ticked host (checksum-verified, never downgrades). Hosts that use a "
                                            "password ask for it once in the terminal."}]
        for i, h in enumerate(hosts):
            name = h.get("alias") or (f"{h['user']}@{h['host']}" if h.get("user") else h["host"])
            known = remote_status_text(self.state.get("remote_versions", {}).get(self._remote_key(h)))
            fields.append({"kind": "checkbox", "id": f"h{i}", "label": f"{name}  [{known}]", "value": i == sel})
        fields += [
            {"kind": "checkbox", "id": "cmd", "label": "Add a `backupmanager` command there (in ~/.local/bin)",
             "value": True},
            {"kind": "select", "id": "mode", "label": "When you log in to these hosts over SSH:", "options": LOGIN_MODES},
            {"kind": "note", "value": "[dim]Starting at login only happens for an interactive `ssh host` with a "
                                      "terminal — never for scp, rsync, sftp, commands run over ssh, or tmux/screen. "
                                      "It's a small block at the end of ~/.bashrc (and ~/.zshrc if used), clearly "
                                      "marked, with a backup of the original; change or remove it here any time.[/dim]"},
        ]

        def validate(v):
            return None if any(v.get(f"h{i}") for i in range(len(hosts))) else "Tick at least one host."

        def go(v):
            if not v:
                return
            chosen = [h for i, h in enumerate(hosts) if v.get(f"h{i}")]
            self._deploy_run(chosen, v["mode"], v["cmd"])

        self.push_screen(FormModal("📦 Deploy backupmanager to hosts", fields, "Deploy", "success", validate), go)

    def _query_selected_sshc_index(self) -> int:
        try:
            r = self.query_one("#sshc-table", DataTable).cursor_row
            return r if r is not None else 0
        except Exception:
            return 0

    def _deploy_run(self, hosts: list[dict], mode: str, add_cmd: bool) -> None:
        got = self._local_script_bytes()
        if not got:
            return
        data, digest = got
        results = []
        with self.suspend():
            print("\033[2J\033[H", end="")
            print(f"📦 Deploying backupmanager {APP_VERSION} to {len(hosts)} host(s)\n")
            for h in hosts:
                who = h.get("alias") or (f"{h['user']}@{h['host']}" if h.get("user") else h["host"])
                print(f"━━━ {who} ━━━")
                info, note = self._remote_install(h, data, digest)
                extra = {}
                if info is not None and not note:
                    extra, note = self._remote_login_setup(h, mode, add_cmd)
                    if not note:
                        how = {"off": "doesn't start at login", "ask": "asks at SSH login",
                               "always": "starts at SSH login"}[mode]
                        print(f"    ✅ Ready — {how}" + (". Run `backupmanager` there any time." if add_cmd else "."))
                self._remote_close(h)
                self._remember_remote(h, info, {k: v for k, v in extra.items() if k in ("login", "command")})
                results.append((who, note))
                print()
            ok = [w for w, n in results if not n]
            bad = [f"{w}: {n}" for w, n in results if n]
            print(f"Done: {len(ok)} of {len(results)} host(s) deployed." + ("\nProblems:\n  " + "\n  ".join(bad) if bad else ""))
            try:
                input("\nPress Enter to return to backupmanager… ")
            except EOFError:
                pass
        save_state(self.state)
        self.refresh_ssh_connect()
        bad = [w for w, n in results if n]
        self.set_status(f"📦 Deployed to {len(results) - len(bad)} of {len(results)} host(s)."
                        + (f" ⚠️ Problems: {', '.join(bad)}." if bad else ""))

    def _undeploy_dialog(self, h: dict) -> None:
        who = h.get("alias") or (f"{h['user']}@{h['host']}" if h.get("user") else h["host"])
        fields = [
            {"kind": "note", "value": f"Removes backupmanager's login block from ~/.bashrc / ~/.zshrc on [bold]{who}[/bold] "
                                      "and the `backupmanager` command."},
            {"kind": "checkbox", "id": "purge", "label": "Also delete ~/.local/bin/backupmanager.py there", "value": False},
            {"kind": "note", "value": "[dim]Its settings, jobs, mounts and timers on that machine "
                                      "(~/.config/backupmanager, systemd units) are not touched — remove those from "
                                      "backupmanager on that host first if you want them gone.[/dim]"},
        ]

        def go(v):
            if v is None:
                return
            note = ""
            with self.suspend():
                print("\033[2J\033[H", end="")
                print(f"🧹 Removing backupmanager's login setup from {who}\n")
                extra, note = self._remote_login_setup(h, "remove", False, purge=v["purge"])
                self._remote_close(h)
                print("\n" + (f"!!! {note}" if note else "✅ Done."))
                try:
                    input("\nPress Enter to return to backupmanager… ")
                except EOFError:
                    pass
            known = self.state.setdefault("remote_versions", {}).get(self._remote_key(h))
            if known and not note:
                known["login"] = ""
                known["command"] = ""
                if v["purge"]:
                    known["version"] = ""
            save_state(self.state)
            self.refresh_ssh_connect()
            self.set_status(f"⚠️ {who}: {note}" if note else f"🧹 Removed backupmanager's login setup from {who}.")

        self.push_screen(FormModal(f"🧹 Remove from {who}", fields, "Remove", "warning", agree=True), go)

    def _sshc_selected(self) -> dict | None:
        return self._table_row("sshc-table", getattr(self, "sshc_hosts", []))

    def _handle_sshc_button(self, bid: str) -> bool:
        if not bid.startswith("btn-sshc-") and bid != "btn-ssh-open":
            return False
        if bid == "btn-sshc-add":
            self._ssh_add_host()
            return True
        cmd = self.query_one("#sshc-cmd", Input).value.strip()
        if bid == "btn-ssh-open":
            h = self._ssh_selected_host()
            if h:
                self._ssh_open_session(h)
        elif bid == "btn-sshc-connect":
            h = self._sshc_selected()
            if h:
                self._ssh_open_session(h, cmd)
        elif bid == "btn-sshc-copy":
            h = self._sshc_selected()
            if h:
                self._copy_text_with_feedback(" ".join(shlex.quote(a) for a in ssh_session_command(h, cmd)),
                                              "ssh command")
        elif bid == "btn-sshc-manage":
            h = self._sshc_selected()
            if h and h.get("host") and h["host"] != "-":
                self._manage_remote(h)
        elif bid == "btn-sshc-deploy":
            self._deploy_dialog()
        elif bid == "btn-sshc-undeploy":
            h = self._sshc_selected()
            if h and h.get("host"):
                self._undeploy_dialog(h)
        elif bid == "btn-sshc-versions":
            hosts = [h for h in getattr(self, "sshc_hosts", []) if h.get("host")]
            if not hosts:
                self.set_status("No hosts to check yet.")
            else:
                self.set_status(f"🔍 Checking backupmanager on {len(hosts)} host(s) (key-based logins only)…")
                self._remote_versions_worker(hosts)
        elif bid == "btn-sshc-refresh":
            self.refresh_ssh_page()
            self.refresh_ssh_connect()
            self.set_status("Host list refreshed.")
        elif bid == "btn-sshc-other":
            def go(v: dict | None) -> None:
                if not v:
                    return
                target = v["target"].strip()
                user, _, rest = target.rpartition("@")
                host, _, port = rest.partition(":")
                if not port.isdecimal():
                    host, port = rest, v.get("port") or "22"
                self._ssh_open_session({"user": user, "host": host, "port": port, "key_file": v.get("key", "")},
                                       cmd)

            self.push_screen(FormModal("🖥️ Connect to Another Host", [
                {"kind": "input", "id": "target", "label": "Host (user@host, host, or user@host:port):",
                 "value": "", "placeholder": f"{os.environ.get('USER', 'user')}@192.168.1.50"},
                {"kind": "input", "id": "port", "label": "Port (if not given above):", "value": "22"},
                {"kind": "input", "id": "key", "label": "Key file (optional):", "value": "",
                 "placeholder": "blank = ssh's defaults / ~/.ssh/config"},
            ], "Connect", "success",
                lambda v: None if v["target"].strip() else "Type a host to connect to."), go)
        return True

    def _setup_ssh_tables(self) -> None:
        self.ssh_keys: list[dict] = []
        self.ssh_hosts_view: list[dict] = []
        for tid, cols in (
            ("ssh-keys-table", ("Key", "Type", "Comment", "Check", "Public Key File")),
            ("ssh-hosts-table", ("Host", "User", "Port", "Key File", "rclone Remote", "Last Verified", "Hardening")),
            ("sshc-table", ("Name", "Host", "User", "Port", "Key File", "From", "backupmanager")),
        ):
            t = self.query_one(f"#{tid}", DataTable)
            t.add_columns(*cols)
            t.cursor_type = "row"

    def refresh_ssh_page(self) -> None:
        self._health_hosts_looked = False      # (a host added or removed: the Health page looks again)
        self.ssh_keys = list_local_ssh_pubkeys()
        kt = self.query_one("#ssh-keys-table", DataTable)
        kt.clear()
        for k in self.ssh_keys:
            adv = ssh_key_advice(k)
            kt.add_row(k["name"], k["key_type"], k["comment"] or "-",
                       f"⚠️ {len(adv)} to look at" if adv else "✅", k["pub_path"])
        if not self.ssh_keys:
            kt.add_row("No SSH keys yet", "-", "Use ➕ Add Host (it makes one) or + Generate New Key", "-", "-")

        # Hosts set up here, plus any SFTP remotes already in rclone's config.
        rows: dict[tuple, dict] = {}
        for h in self.state.get("ssh_hosts", []):
            rows[(h["user"], h["host"], str(h["port"]))] = dict(h)
        for name, cfg in rclone_remote_info().items():
            if cfg.get("type") != "sftp" or not cfg.get("host"):
                continue
            key = (cfg.get("user") or os.environ.get("USER", ""), cfg["host"], str(cfg.get("port") or "22"))
            row = rows.setdefault(key, {"user": key[0], "host": key[1], "port": key[2],
                                        "key_file": cfg.get("key_file", ""), "verified": ""})
            row["remote"] = ", ".join(filter(None, [row.get("remote", ""), f"{name}:"]))
        self.ssh_hosts_view = list(rows.values())
        ht = self.query_one("#ssh-hosts-table", DataTable)
        ht.clear()
        for h in self.ssh_hosts_view:
            ht.add_row(h["host"], h["user"], str(h["port"]), h.get("key_file") or "-",
                       h.get("remote") or "—", h.get("verified") or "-", self._hardening_summary(h.get("hardening")))
        if not self.ssh_hosts_view:
            ht.add_row("No hosts yet", "-", "-", "-", "-", "-", "-")

    @staticmethod
    def _hardening_summary(hd: dict | None) -> str:
        if not hd:
            return "—"
        hd = _migrate_hardening_opts(hd)
        parts = []
        if hd.get("password") == "no":
            parts.append("keys only")
        elif hd.get("password") == "except":
            parts.append(f"passwords only from {len(hd.get('pw_nets', []))} net(s)")
        if hd.get("root") in ("prohibit-password", "no"):
            parts.append("root " + ("key-only" if hd["root"] == "prohibit-password" else "off"))
        mode_label = {"private": "private IPs blocked", "public": "public IPs blocked", "all": "all IPs blocked"}
        if hd.get("ip_mode", "none") in mode_label:
            parts.append(mode_label[hd["ip_mode"]] + (f" except {len(hd.get('allow_nets', []))}"
                                                     if hd.get("allow_nets") else ""))
        for key, label in (("allow_users", "user(s) allowed"), ("deny_users", "user(s) blocked"),
                           ("deny_nets", "IP(s) blocked")):
            if hd.get(key):
                parts.append(f"{len(hd[key])} {label}")
        # (written, but a line in the host's own sshd_config wins: never shown as if it counted)
        return ("⚠️ NOT fully in force: " if hd.get("not_in_force") else "🛡️ ") + (", ".join(parts) or "limits only")

    def _ssh_selected_host(self) -> dict | None:
        if not self.ssh_hosts_view:
            self.set_status("No hosts yet — use ➕ Add Host… first.")
            return None
        return self._table_row("ssh-hosts-table", self.ssh_hosts_view)

    def _record_ssh_host(self, user: str, host: str, port: str, key_file: str, verified: str | None = None) -> None:
        hosts = self.state.setdefault("ssh_hosts", [])
        mine = [h for h in hosts if (h["user"], h["host"], str(h["port"])) == (user, host, str(port))]
        # (updated in place: a second key setup lost the record of its hardening, and the next hardening undid it)
        entry = mine[0] if mine else {}
        entry.update({"user": user, "host": host, "port": str(port), "key_file": key_file,
                      "verified": datetime.now().strftime("%Y-%m-%d %H:%M") if verified is None else verified})
        hosts[:] = [h for h in hosts if not any(h is x for x in mine[1:])] + ([] if mine else [entry])
        save_state(self.state)

    def _ssh_edit_host(self, h: dict) -> None:
        """✏️ Edit a host's connection: tested with the key first; jobs that keep their own copy of the old address
        are listed (not changed behind your back)."""
        old = (h.get("user", ""), h.get("host", ""), str(h.get("port") or 22))
        mine = next((x for x in self.state.get("ssh_hosts", [])
                     if (x.get("user"), x.get("host"), str(x.get("port") or 22)) == old), None)
        if mine is None and h.get("remote"):
            self._result("✏️ Edit the connection", False,
                         f"{old[0]}@{old[1]} comes from the rclone remote {h['remote']} — change its address there "
                         "(☁️ Remotes › Enter on it › ✏️ Edit), and this row follows.")
            return

        def validate(v: dict) -> str | None:
            if not REP_HOST_RE.fullmatch(v["host"].strip()):
                return "The address: an IP like 192.168.1.50 or a name like nas.local (the user goes below)."
            if not v["port"].strip().isdecimal() or not 1 <= int(v["port"]) <= 65535:
                return "The port is a number from 1 to 65535 (SSH's usual one is 22)."
            if not REP_USER_RE.fullmatch(v["user"].strip()):
                return "Type the user name to log in as on that host (letters, digits and . _ - only)."
            return None

        def go(v: dict | None) -> None:
            if not v:
                return
            new = {"user": v["user"].strip(), "host": v["host"].strip(), "port": v["port"].strip(),
                   "key_file": v["key_file"].strip()}
            self.set_status(f"🧪 Testing {new['user']}@{new['host']}:{new['port']} with the key…")

            def work() -> None:
                # (a new address has a host key we haven't seen: trusted on first contact, like ➕ Add Host)
                rc, out = _run_quiet(ssh_base_args(new, batch=True) + ["-o", "StrictHostKeyChecking=accept-new",
                                                                        f"{new['user']}@{new['host']}",
                                                                        "echo SSH_KEY_AUTH_OK"], timeout=25)
                self.call_from_thread(tested, new, rc == 0 and "SSH_KEY_AUTH_OK" in out,
                                      (out.strip().splitlines() or ["no answer"])[-1])
            self.run_worker(work, thread=True, group="ssh-edit")

        def save(new: dict, verified: str | None) -> None:
            hosts = self.state.setdefault("ssh_hosts", [])
            entry = mine if mine is not None else {}
            if mine is None:
                hosts.append(entry)
            # (updated in place: its hardening record, name and anything else it carries stay)
            entry.update(new)
            entry["verified"] = datetime.now().strftime("%Y-%m-%d %H:%M") if verified is None else verified
            # the health monitor's list is ours (it only watches): it follows the edit
            hm = (self.state.get("health") or {}).get("hosts")
            old_key, new_key = f"{old[0]}@{old[1]}:{old[2]}", f"{new['user']}@{new['host']}:{new['port']}"
            moved_health = isinstance(hm, list) and old_key in hm
            if moved_health:
                hm[hm.index(old_key)] = new_key
            save_state(self.state)
            log_activity("SSH", f"Edited host {old_key} → {new_key}")
            self.refresh_ssh_page()
            users = [u for u in places_using_host(self.state, old[1]) if u != "the health monitor"] \
                if (new["user"], new["host"], new["port"]) != old else []
            self._result("✏️ Host changed", True, f"{new_key} saved." +
                         (" The health monitor follows it." if moved_health else "") + (
                "\n\nThese still name the old " + (f"address {old[1]}" if new["host"] != old[1] else
                                                   f"login {old[0]}@{old[1]}:{old[2]}") +
                " (they keep their own copy) — edit each one:\n  • " + "\n  • ".join(users) if users else ""))

        def tested(new: dict, ok: bool, why: str) -> None:
            if ok:
                save(new, None)
                return
            self._menu_fns(f"🧪 The key login to {new['user']}@{new['host']}:{new['port']} didn't work: {why}", [
                ("Save it anyway (fix the login later: 🔑 Re-run Key Setup)", lambda: save(new, "")),
                ("✖ Don't save — keep the host as it was", lambda: self.set_status("Nothing changed."))])
        self.push_screen(FormModal(f"✏️ Edit {old[0]}@{old[1]}", [
            {"kind": "note", "value": "The new settings are tried with your key first. Jobs and remotes that keep "
                                      "their own copy of the address are listed afterwards — they aren't changed "
                                      "for you."},
            {"kind": "input", "id": "host", "label": "Address (IP or name):", "value": old[1]},
            {"kind": "input", "id": "user", "label": "Log in as:", "value": old[0]},
            {"kind": "input", "id": "port", "label": "SSH port:", "value": old[2]},
            {"kind": "input", "id": "key_file", "label": "Key file (private key, on this computer):",
             "value": h.get("key_file", ""), "browse": "file", "browse_start": str(SSH_DIR)},
        ], "Test & Save", "primary", validate), go)

    def _ssh_add_host(self) -> None:
        """➕ Add Host: one place to add a host — type its address, or find it on the network."""
        self._menu_fns("➕ Add an SSH host", [
            ("✏️ Type the address (IP or name) — I know where it is…", self._ssh_add_manual),
            ("🔍 Scan my network for SSH servers — pick one or several…", self._ssh_add_scan)])

    def _ssh_add_scan(self) -> None:
        def picked(v: dict | None) -> None:
            if v:
                self._open_ssh_setup(v["target"], v["port"])
        self.push_screen(NetworkScanModal(), picked)

    @staticmethod
    def _ssh_key_cfg(user: str, host: str, port: str, key: str) -> dict:
        """What the key wizard is asked for a host and a key file (none = the key you have, or the usual name for a new one)."""
        mine = list_local_ssh_pubkeys() if not key else []
        path = os.path.expanduser(key) if key else mine[0]["priv_path"] if mine else str(SSH_DIR / "id_ed25519")
        if path.endswith(".pub"):      # (the public half was picked)
            path = path[:-4]
        path = path if os.path.isabs(path) else str(SSH_DIR / path)
        have = os.path.lexists(path) or os.path.exists(f"{path}.pub")      # (only the .pub: the key is on a stick, or in an agent)
        return {"target": f"{user}@{host}", "port": port, "gen_new": not have, "key_name": path, "selected_pub": f"{path}.pub" if have else ""}

    def _ssh_add_manual(self) -> None:
        keys = list_local_ssh_pubkeys()
        default_key = keys[0]["pub_path"][:-4] if keys else str(SSH_DIR / "id_ed25519")
        home = str(HOME)
        if default_key.startswith(home + "/"):
            default_key = "~" + default_key[len(home):]

        def validate(v: dict) -> str | None:
            host = v["host"].strip()
            if "@" in host:
                u_, host = host.split("@", 1)
                if not REP_USER_RE.fullmatch(u_):
                    return "The user name: letters, digits and . _ - only."
            if not host or not REP_HOST_RE.fullmatch(host):
                return ("Type the host's address: an IP like 192.168.1.50, or a name like nas.local (letters, digits "
                        "and . - _ : only).")
            if not v["port"].strip().isdecimal() or not 1 <= int(v["port"]) <= 65535:
                return "The port is a number from 1 to 65535 (SSH's usual one is 22)."
            if not REP_USER_RE.fullmatch(v["user"].strip()):
                return "Type the user name to log in as on that host (letters, digits and . _ - only)."
            return None

        def go(v: dict | None) -> None:
            if v is None:
                return
            host, user, port = v["host"].strip(), v["user"].strip(), v["port"].strip()
            if "@" in host:
                user, host = host.split("@", 1)
            key = v["key_file"].strip()
            if v["how"] == "copy":
                self._run_ssh_key_wizard(self._ssh_key_cfg(user, host, port, key))
            elif v["how"] == "have":
                self._ssh_add_test(user, host, port, key)
            else:
                self._record_ssh_host(user, host, port, key, verified="")
                self.refresh_ssh_page()
                self._result("➕ Host added", True,
                             f"{user}@{host}:{port} is in the list. The key login hasn't been checked: select it and "
                             "🧪 Test Connection, or 🔑 Re-run Key Setup for Host to copy your key to it. Backups, "
                             "copies and sessions need a working key login.")

        self.push_screen(FormModal("✏️ Add an SSH host by its address", [
            {"kind": "note", "value": "The host must be switched on and run an SSH server (on Linux: the "
                                      "'openssh-server' package)."},
            {"kind": "input", "id": "host", "label": "Address (IP or name):", "value": "",
             "placeholder": "e.g. 192.168.1.50 or nas.local"},
            {"kind": "input", "id": "user", "label": "Log in as (user on that host):",
             "value": os.environ.get("USER", "")},
            {"kind": "input", "id": "port", "label": "SSH port:", "value": "22"},
            {"kind": "input", "id": "key_file", "label": "Key file (private key, on this computer):",
             "value": default_key, "browse": "file", "browse_start": str(SSH_DIR)},
            {"kind": "select", "id": "how", "label": "Key login:", "value": "copy", "options": [
                ("Set it up now — copy my key to the host (asks its password once)", "copy"),
                ("My key already works there — just test it and add the host", "have"),
                ("Only add it to the list for now (no test)", "list")]},
            {"kind": "note", "value": "[dim]No key yet? 'Set it up now' makes one (an Ed25519 key with the name "
                                      "above).[/dim]"},
        ], "Add Host", "success", validate), go)

    @work(thread=True, group="ssh-add-test")
    def _ssh_add_test(self, user: str, host: str, port: str, key: str) -> None:
        h = {"user": user, "host": host, "port": port, "key_file": key}
        self.call_from_thread(self.set_status, f"🧪 Testing the key login to {user}@{host}…")
        rc, out = _run_quiet(ssh_base_args(h, batch=True) + ["-o", "StrictHostKeyChecking=accept-new", f"{user}@{host}", "echo SSH_KEY_AUTH_OK"], timeout=25)
        if rc == 0 and "SSH_KEY_AUTH_OK" in out:
            def ok() -> None:
                self._record_ssh_host(user, host, port, key)
                self.refresh_ssh_page()
                self.set_status(f"✅ {user}@{host} added — the key login works.")
                self._offer_rclone_remote(user, host, port, key)
            self.call_from_thread(ok)
            return
        why = (out.strip().splitlines() or ["no answer"])[-1]

        def failed() -> None:
            self._confirm("❌ The key login didn't work",
                          f"{user}@{host}:{port} said: {why}\n\nCopy your key to it now? (It asks the host's "
                          "password once.) Cancel = the host isn't added.", "Copy My Key",
                          lambda: self._run_ssh_key_wizard(self._ssh_key_cfg(user, host, port, key)), "primary")
        self.call_from_thread(failed)

    def _handle_ssh_button(self, bid: str) -> bool:
        if bid in ("btn-ssh-add", "btn-sshc-add"):
            self._ssh_add_host()
        elif bid == "btn-ssh-netscan":
            self._ssh_add_scan()
        elif bid == "btn-ssh-setup":
            self._open_ssh_setup()
        elif bid == "btn-ssh-checkkeys":
            self._ssh_keys_check()
        elif bid == "btn-ssh-allowedhere":
            self._ssh_allowed_here()
        elif bid == "btn-ssh-genkey":
            self._ssh_generate_key()
        elif bid == "btn-ssh-copykey":
            k = self._table_row("ssh-keys-table", self.ssh_keys) if self.ssh_keys else None
            if k:
                self._copy_text_with_feedback(Path(k["pub_path"]).read_text(errors="replace").strip(),
                                              f"public key {k['name']}.pub")
        elif bid == "btn-ssh-refresh":
            self.refresh_ssh_page()
            self.set_status("Refreshed SSH keys & hosts.")
        elif bid == "btn-ssh-test":
            h = self._ssh_selected_host()
            if h:
                self.ssh_test_worker(h)
        elif bid == "btn-ssh-mkremote":
            h = self._ssh_selected_host()
            if h:
                self._offer_rclone_remote(h["user"], h["host"], str(h["port"]), h.get("key_file", ""), asked=True)
        elif bid == "btn-ssh-resetup":
            h = self._ssh_selected_host()
            if h:
                self._open_ssh_setup(f"{h['user']}@{h['host']}", str(h["port"]))
        elif bid == "btn-ssh-harden":
            self._ssh_harden_selected()
        elif bid == "btn-ssh-unharden":
            self._ssh_unharden_selected()
        elif bid == "btn-ssh-forget-del":
            h = self._ssh_selected_host()
            if h:
                self.state["ssh_hosts"] = [
                    x for x in self.state.get("ssh_hosts", [])
                    if (x["user"], x["host"], str(x["port"])) != (h["user"], h["host"], str(h["port"]))
                ]
                save_state(self.state)
                self.refresh_ssh_page()
                if h.get("remote"):
                    self._result("- Forget this host", False,
                                 f"{h['user']}@{h['host']} stays in this list: it comes from the rclone remote {h['remote']} "
                                 "— remove that under ☁️ Remotes when nothing uses it any more, and the row goes too." +
                                 ("\n\nWhat this page itself kept about the host (its key file, its hardening record) is "
                                  "forgotten." if h.get("verified") or h.get("hardening") else ""))
                else:
                    self.set_status(f"Forgot {h['user']}@{h['host']} (keys on the server were not touched).")
        else:
            return False
        return True

    def _open_ssh_setup(self, target: str = "", port: str = "22") -> None:
        def handle_ssh_wizard(cfg: dict | None) -> None:
            if cfg:
                self._run_ssh_key_wizard(cfg)

        self.push_screen(SshKeyWizardModal(list_local_ssh_pubkeys(), target=target, port=port), handle_ssh_wizard)

    def _ssh_generate_key(self) -> None:
        def handle(v: dict | None) -> None:
            if not v:
                return
            name = sanitize_slug(v["name"]) or "id_ed25519"
            priv = SSH_DIR / name
            if priv.exists():
                self.set_status(f"❌ {priv} already exists — choose another name.")
                return
            SSH_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
            cmd = ["ssh-keygen", "-t", v["type"], "-f", str(priv), "-C", v["comment"] or ssh_key_label()]
            if v["type"] == "rsa":
                cmd[3:3] = ["-b", "4096"]
            with self.suspend():
                print(f"\n>>> {' '.join(cmd)}\n")
                print("A passphrase means a stolen copy of the key is useless. Leave it empty only for a key that\n"
                      "rclone or scheduled backups must use on their own (then keep it for backups only).\n")
                res = subprocess.run(cmd)
                fsync_folder(priv, f"{priv}.pub", SSH_DIR)
                press_enter()
            self.refresh_ssh_page()
            self.set_status(f"✅ Created {priv}" if res.returncode == 0 else "❌ ssh-keygen did not complete.")

        self.push_screen(FormModal("+ Generate New SSH Key", [
            {"kind": "input", "id": "name", "label": "Key file name (inside ~/.ssh):", "value": "id_ed25519"},
            {"kind": "select", "id": "type", "label": "Key type:",
             "options": [("Ed25519 (recommended)", "ed25519"), ("RSA 4096 (for old servers)", "rsa")], "value": "ed25519"},
            {"kind": "note", "value": "One key per computer, made on that computer: never copy a private key to "
                                      "another one. Then a lost computer is one key to revoke."},
            {"kind": "input", "id": "comment", "label": "Label (shown on the server — say which computer it's on):",
             "value": ssh_key_label()},
        ], "Generate", "success"), handle)

    @work(thread=True, group="ssh-test")
    def ssh_test_worker(self, h: dict) -> None:
        target = f"{h['user']}@{h['host']}"
        self.call_from_thread(self.set_status, f"🧪 Testing SSH to {target}…")
        cmd = ["ssh", "-p", str(h["port"]), "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "-o", "StrictHostKeyChecking=accept-new"]
        if h.get("key_file"):
            cmd += ["-i", os.path.expanduser(h["key_file"])]
        try:
            res = subprocess.run([*cmd, target, "echo SSH_KEY_AUTH_OK"], capture_output=True, text=True, timeout=20)
            ok = res.returncode == 0 and "SSH_KEY_AUTH_OK" in res.stdout
            detail = (res.stderr or res.stdout).strip().splitlines()[-1:] if not ok else []
        except subprocess.TimeoutExpired:
            ok, detail = False, ["timed out"]
        msg = (f"✅ Passwordless SSH to {target} works." if ok
               else f"❌ SSH to {target} failed: {detail[0] if detail else 'unknown error'}")
        self.call_from_thread(self.set_status, msg)

    def _offer_rclone_remote(self, user: str, host: str, port: str, key_file: str, asked: bool = False) -> None:
        """Ask whether to make an rclone remote for a host that now accepts the SSH key."""
        existing_names = {r["name"].rstrip(":") for r in get_rclone_remotes_detailed()}
        default_name = default_remote_name(host, existing_names)

        def validate(v: dict) -> str | None:
            if v.get("action") == "auto":
                name = v.get("name", "").strip().rstrip(":")
                if not re.fullmatch(r"[A-Za-z0-9_.-]+( [A-Za-z0-9_.-]+)*", name or ""):
                    return "Remote names may use letters, digits, '-', '_', '.' and single spaces."
                if name in existing_names:
                    return f"An rclone remote named '{name}' already exists."
            return None

        def handle(v: dict | None) -> None:
            if v is None:
                self.set_status(f"No rclone remote created for {host}. You can do it later from SSH → 🔑 Hosts & Keys.")
                return
            if not self.require_dep_ids(["rclone"], "rclone remote"):
                return
            if v["action"] == "wizard":
                with self.suspend():
                    print("\nIn the wizard choose: n (New remote) → sftp, then use:")
                    print(f"  host = {host}\n  user = {user}\n  port = {port}\n  key_file = {key_file}\n")
                    fh_keep(rclone_config_path(), "before the rclone config wizard")
                    subprocess.run(["rclone", "config"])
                self.refresh_all()
                self.refresh_ssh_page()
                self.set_status("Returned from rclone config.")
                return
            name = v["name"].strip().rstrip(":")
            ok, msg = rclone_create_sftp_remote(name, host, user, port, key_file)
            self.refresh_all()
            self.refresh_ssh_page()
            if ok:
                self.set_status(f"✅ Created rclone remote '{name}:' → {user}@{host}:{port}. "
                                "Use 🔎 Find Backups on the Remotes page to look for existing backups on it.")
            else:
                self.set_status(f"❌ {msg}")

        intro = (f"Passwordless SSH to [bold]{user}@{host}[/bold] is set up." if not asked
                 else f"Host: [bold]{user}@{host}:{port}[/bold]")
        self.push_screen(FormModal("☁️ Configure an rclone remote for this host?", [
            {"kind": "note", "value": intro + "\nWould you like an rclone SFTP remote for it, so it can be used for "
                                              "mounts, syncs and backups? (Cancel = not now.)"},
            {"kind": "select", "id": "action", "label": "How:",
             "options": [("Create the SFTP remote automatically (recommended)", "auto"),
                         ("Open the interactive 'rclone config' wizard", "wizard")], "value": "auto"},
            {"kind": "input", "id": "name", "label": "Remote name (for automatic creation):", "value": default_name},
            {"kind": "note", "value": f"[dim]Uses host={host}, user={user}, port={port}, "
                                      f"key_file={key_file or '(ssh default)'}[/dim]"},
        ], "Continue", "success", validate), handle)

    def _offer_rclone_remotes_batch(self, hosts: list[dict], key_file: str) -> None:
        """One dialog to create rclone SFTP remotes for several freshly set-up hosts."""
        taken = {r["name"].rstrip(":") for r in get_rclone_remotes_detailed()}
        existing = set(taken)
        fields: list[dict] = [{"kind": "note", "value":
            f"Passwordless SSH works on [bold]{len(hosts)}[/bold] host(s). Create an rclone SFTP remote for each "
            "one you tick (Cancel = not now; you can do it later from the hosts table)."}]
        for i, h in enumerate(hosts):
            name = default_remote_name(h["host"], taken)
            taken.add(name)
            fields.append({"kind": "checkbox", "id": f"mk{i}", "label": f"{format_ssh_target(h)}", "value": True})
            fields.append({"kind": "input", "id": f"name{i}", "label": "      remote name:", "value": name})
        fields.append({"kind": "note", "value": f"[dim]All remotes use key_file={key_file}[/dim]"})

        def validate(v: dict) -> str | None:
            chosen = [v[f"name{i}"].strip().rstrip(":") for i in range(len(hosts)) if v.get(f"mk{i}")]
            for name in chosen:
                if not re.fullmatch(r"[A-Za-z0-9_.-]+( [A-Za-z0-9_.-]+)*", name or ""):
                    return f"'{name}' isn't a valid remote name (letters, digits, - _ . and single spaces)."
                if name in existing:
                    return f"An rclone remote named '{name}' already exists."
            if len(set(chosen)) != len(chosen):
                return "Each remote needs a different name."
            return None

        def handle(v: dict | None) -> None:
            if v is None:
                self.set_status("No rclone remotes created. You can create them later from the SSH hosts table.")
                return
            if not self.require_dep_ids(["rclone"], "rclone remotes"):
                return
            made, failed = [], []
            for i, h in enumerate(hosts):
                if not v.get(f"mk{i}"):
                    continue
                name = v[f"name{i}"].strip().rstrip(":")
                ok, msg = rclone_create_sftp_remote(name, h["host"], h["user"], h["port"], key_file)
                (made if ok else failed).append(f"{name}:" if ok else f"{name} ({msg})")
            self.refresh_all()
            self.refresh_ssh_page()
            if failed:
                self.notify("Failed: " + "; ".join(failed), severity="error", timeout=10)
            self.set_status(f"✅ Created {len(made)} rclone remote(s): {', '.join(made)}" if made
                            else "⚠️ No rclone remotes were created.")

        self.push_screen(FormModal("☁️ Create rclone remotes for these hosts?", fields,
                                   "Create Selected Remotes", "success", validate), handle)

