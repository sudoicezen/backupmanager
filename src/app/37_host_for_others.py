    # ----- 🏠 host backups for someone else: a locked-down account here + one script for their computer -----
    def _hfo_menu(self) -> None:
        guests = self.state.get("guests") or []
        items = [("➕ Let someone back up to this computer (a short guide)", self._hfo_start)]
        for g in guests:
            items.append((f"🚫 Revoke '{g['name']}' — they can't push any more (their data stays in {g['path']})",
                          lambda g=g: self._hfo_revoke(g)))
        items.append(("❓ How this works", lambda: self._show_text("🏠 Backups from someone else", HFO_LEARN["summary"])))
        self._menu_fns("🏠 Someone else's backups, kept here" + (f" — {len(guests)} guest(s)" if guests else ""), items)

    def _hfo_start(self) -> None:
        self._hfo = {"server_name": re.sub(r"[^A-Za-z0-9.-]", "-", socket.gethostname().split(".")[0]).strip("-.")
                     or "server"}
        self._hfo_who()

    def _hfo_form(self, step: int, title: str, fields: list[dict], on_ok, learn: str, back=None,
                  confirm: str = "Next ›", validate=None, variant: str = "primary") -> None:
        tail = []
        if back:
            tail.append({"kind": "button", "id": "hfo-back", "label": "‹ Back", "footer": True,
                         "on_press": lambda m: m.dismiss({"__back": True})})
        tail.append({"kind": "button", "id": "hfo-learn", "label": "❓ Explain", "footer": True,
                     "on_press": lambda m: self._show_text("❓ " + title, HFO_LEARN[learn])})

        def done(v: dict | None) -> None:
            if v is None:
                self.set_status("🏠 Nothing was set up.")
            elif v.get("__back"):
                back()
            else:
                on_ok(v)
        self.push_screen(FormModal(f"🏠 {title}", [{"kind": "note", "value": f"[dim]Step {step} of 5[/dim]"}] +
                                   fields + tail, confirm, variant, validate), done)

    def _hfo_who(self) -> None:
        taken = {g["name"] for g in self.state.get("guests") or []}
        fields = [{"kind": "input", "id": "name", "label": "A short name for them (their account here is bm-<name>):",
                   "value": self._hfo.get("name", ""), "placeholder": "mum   or   alex-laptop"}]

        def validate(v: dict) -> str | None:
            n = v["name"].strip().lower()
            if not re.fullmatch(r"[a-z][a-z0-9-]{1,20}", n):
                return "2–21 lowercase letters, digits and -, starting with a letter."
            if n in taken:
                return f"'{n}' is already a guest here (revoke it first to start over)."
            return None

        def ok(v: dict) -> None:
            self._hfo["name"] = v["name"].strip().lower()
            self._hfo_where()
        self._hfo_form(1, "Who will back up here?", fields, ok, "who", validate=validate)

    def _hfo_where(self) -> None:
        fields = [{"kind": "input", "browse": "folder", "id": "path", "label": "Their folder here (made if missing):",
                   "value": self._hfo.get("path") or f"/srv/backups/{self._hfo['name']}"}]

        def validate(v: dict) -> str | None:
            p = os.path.expanduser(v["path"].strip()).rstrip("/")
            if not re.fullmatch(r"/[A-Za-z0-9._/-]+", p) or any(x in (".", "..") for x in p.split("/")):
                return "A full path, with letters, digits and . _ - / only (e.g. /srv/backups/mum)."
            if p.startswith(str(GUESTS_HOME)):
                return "Not inside backupmanager's guest accounts — choose a folder of its own."
            why = hfo_path_problem(p, str(Path.home()),
                                   tuple(x.get("path", "") for x in self.state.get("guests") or []))
            if why:
                return f"Not there: {why}."
            try:
                if os.path.lexists(p) and (not os.path.isdir(p) or os.path.islink(p) or os.listdir(p)):
                    return f"{p} is there already and isn't empty — choose a new folder for them."
            except OSError:
                pass   # (not readable as you: the setup itself checks again, as root)
            if p in ("/", "/home", "/srv", "/root", "/etc", "/var", "/usr", "/tmp") or \
                    p == str(Path.home()) or str(Path.home()).startswith(p + "/"):
                return "Give them a folder of their own (e.g. /srv/backups/" + self._hfo["name"] + ")."
            return None

        def ok(v: dict) -> None:
            self._hfo["path"] = os.path.expanduser(v["path"].strip()).rstrip("/")
            self._hfo_method()
        self._hfo_form(2, "Where does their data go?", fields, ok, "where", back=self._hfo_who, validate=validate)

    def _hfo_method(self) -> None:
        fields = [{"kind": "select", "id": "method", "label": "Choose one:", "value": self._hfo.get("method", "backup"),
                   "options": [(label, k) for k, label in HFO_METHODS.items()]},
                  {"kind": "input", "id": "quota", "label": "Backup: the most it may use here, in GB (0 = no limit):",
                   "value": str(self._hfo.get("quota_gb", 500))},
                  {"kind": "note", "value": "[dim]A limit keeps their backups (or something gone wrong on their "
                                            "computer) from filling this disk — your own backups on it would fail. "
                                            "A sync has no limit of its own: give it a folder on a disk with room, or "
                                            "a ZFS dataset / Btrfs subvolume with a quota.[/dim]"}]

        def validate(v: dict) -> str | None:
            return None if v["quota"].strip().isascii() and v["quota"].strip().isdigit() else \
                "The limit: a number of GB (0 = no limit)."

        def ok(v: dict) -> None:
            self._hfo["method"] = v["method"]
            self._hfo["quota_gb"] = int(v["quota"].strip()) if v["method"] == "backup" else 0
            self._hfo_reach()
        self._hfo_form(3, "Backup or sync?", fields, ok, "method", back=self._hfo_where, validate=validate)

    def _hfo_reach(self) -> None:
        addrs = [f"{self._hfo['server_name']}.local"]
        rc, out = _run_quiet(["hostname", "-I"], timeout=5)
        addrs += [a for a in out.split() if rc == 0 and re.fullmatch(r"\d+\.\d+\.\d+\.\d+", a)]
        fields = [{"kind": "input", "id": "address", "label": "The name or address their computer will use for this one:",
                   "value": self._hfo.get("address") or addrs[0], "placeholder": "  ·  ".join(addrs[:4])},
                  {"kind": "note", "value": "[dim]This computer: " + "  ·  ".join(addrs[:4]) + "[/dim]"},
                  {"kind": "input", "id": "port", "label": "SSH port:", "value": self._hfo.get("port", "22")}]

        def validate(v: dict) -> str | None:
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]*", v["address"].strip()):
                return "A name or IPv4 address (letters, digits, . and -)."
            pt = v["port"].strip()
            if not (pt.isascii() and pt.isdigit() and 0 < int(pt) < 65536):
                return "The port is a number from 1 to 65535 (usually 22)."
            return None

        def ok(v: dict) -> None:
            self._hfo["address"], self._hfo["port"] = v["address"].strip(), str(int(v["port"].strip()))
            self._hfo_summary()
        self._hfo_form(4, "How do they reach this computer?", fields, ok, "reach", back=self._hfo_method,
                       validate=validate)

    def _hfo_summary(self) -> None:
        g = self._hfo
        text = "\n".join([f"Who:      {g['name']}  (account here: {hfo_account(g['name'])}, no password)",
                          f"Where:    {g['path']}", f"How:      {HFO_METHODS[g['method']]}",
                          f"They use: ssh {hfo_account(g['name'])}@{g['address']} -p {g['port']}",
                          f"Their key can only run: {hfo_forced_command(g['method'], g['path'], g.get('quota_gb', 0))}",
                          f"Script:   {Path.home() / ('backupmanager-for-' + g['name'] + '.sh')}  (readable by you only)"])
        self._hfo_form(5, "Ready — set it up", [{"kind": "text", "value": text}], lambda v: self._hfo_create(),
                       "summary", back=self._hfo_reach, confirm="Set it up", variant="success")

    def _hfo_create(self) -> None:
        g = dict(self._hfo)
        hostkey = next((p for p in (Path("/etc/ssh/ssh_host_ed25519_key.pub"), Path("/etc/ssh/ssh_host_ecdsa_key.pub"))
                        if p.is_file()), None)
        if not hostkey:
            self._result("🏠 Backups from someone else", False, "This computer has no SSH server yet (no host key in "
                         "/etc/ssh). Install openssh-server (in a terminal: sudo apt install openssh-server — or your system's package tool), then run this again.")
            return
        hk = " ".join(hostkey.read_text().split()[:2])
        known = (g["address"] if g["port"] == "22" else f"[{g['address']}]:{g['port']}") + " " + hk
        with tempfile.TemporaryDirectory(prefix="bm-guest-") as td:
            kp = Path(td) / "key"
            r = subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C",
                                f"backupmanager-guest-{g['name']}", "-f", str(kp)], capture_output=True, text=True)
            if r.returncode != 0:
                self._result("🏠 Backups from someone else", False, f"ssh-keygen failed: {r.stderr.strip()[-300:]}")
                return
            priv, pub = kp.read_text(), (Path(td) / "key.pub").read_text()
            setup = Path(td) / "setup.sh"
            setup.write_text(hfo_server_setup_sh(g, pub))
            ok = self._run_terminal_steps([["sudo", "bash", str(setup)]],
                                          f"🏠 Setting up '{g['name']}' here (their account, their folder, their one key):")
        if not ok:
            self._result("🏠 Backups from someone else", False, "The setup here didn't finish — see the terminal output. "
                         "Nothing was written for them.")
            return
        out = Path.home() / f"backupmanager-for-{g['name']}.sh"
        fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)   # (readable by you only: it holds the key)
        with os.fdopen(fd, "w") as f:
            f.write(hfo_client_sh(g, priv, known))
        os.chmod(out, 0o600)
        self.state.setdefault("guests", []).append({k: g[k] for k in ("name", "path", "method", "address", "port")
                                                    if k in g} | {"quota_gb": int(g.get("quota_gb") or 0)} |
                                                   {"created": int(time.time())})
        save_state(self.state)
        log_activity("Guest", f"'{g['name']}' can push {g['method']} to {g['path']} (script {out})")
        self._show_text(f"✅ '{g['name']}' can back up here", "\n".join([
            f"Their script: {out}",
            "",
            "Give it to them PRIVATELY — in person, on a USB stick, or in an encrypted message (not plain email): it",
            "holds the key that lets their computer push here (it can do nothing else here).",
            "",
            "They run it as themselves:   bash backupmanager-for-" + g["name"] + ".sh",
            "It asks which folders to send, sets up a daily push, and sends them the first time.",
            "" if g["method"] == "sync" else
            "Their backups are encrypted with a password made on their computer — you can't read them.",
            "",
            f"Stop them pushing any time: Home › 🏠 Back Up Someone Else Here… › Revoke '{g['name']}'.",
            "Delete the script from here once they have it."]))

    def _hfo_revoke(self, g: dict) -> None:
        try:
            hfo_check(g, revoke=True)
        except ValueError as e:
            self._result("🚫 Revoke", False, f"This guest's settings look changed by hand ({e}) — nothing was run.")
            return

        def go() -> None:
            with tempfile.TemporaryDirectory(prefix="bm-guest-") as td:
                p = Path(td) / "revoke.sh"
                p.write_text(hfo_revoke_sh(g))
                ok = self._run_terminal_steps([["sudo", "bash", str(p)]], f"🚫 Revoking '{g['name']}':")
            if ok:
                self.state["guests"] = [x for x in self.state.get("guests", []) if x["name"] != g["name"]]
                save_state(self.state)
                log_activity("Guest", f"'{g['name']}' revoked (data kept in {g['path']})")
            self._result(f"🚫 '{g['name']}'", ok, f"They can't push here any more. Their data stays in {g['path']}."
                         if ok else "Revoking didn't finish — see the terminal output.")
        self._confirm(f"🚫 Revoke '{g['name']}'?", f"Their key stops working and their account here is locked. "
                      f"Their data stays in {g['path']} — remove it yourself when you're sure.", "Revoke", go, "warning")
