    # ---------------- SMB shares (server) ----------------
    def refresh_smbshares_page(self) -> None:
        mine = self.state.setdefault("smb_shares", [])
        svc = smb_service()
        active = run_systemctl_system_active(svc)
        fw = firewall_kind()
        line = (f"Samba service ({svc}): {'[green]running[/green]' if active else '[yellow]not running[/yellow]'}"
                f" · firewall: {fw or 'none detected'}"
                + (" · SELinux: enforcing" if selinux_enforcing() else ""))
        if not shutil.which("smbd"):
            line = "[yellow]Samba isn't installed — Share a Folder… offers to install it.[/yellow]"
        self.query_one("#smb-status", Label).update(line)
        t = self.query_one("#smb-table", DataTable)
        t.clear()
        names = {s["name"].lower() for s in mine}
        self.smb_rows = []
        for sh in mine:
            who = ", ".join(sh.get("users", []))   # (not `names`: that's the set of shares made here, used below)
            if sh.get("guest"):
                access = "⚠️ anonymous read & write" + (f" + {who}" if who else "")
            elif sh.get("anon_ro"):
                access = (who + " + " if who else "") + "⚠️ anonymous read-only"
            else:
                access = who or "?"
            t.add_row(sh["name"], sh["path"], access, "read-only" if sh.get("readonly") else "read-write",
                      "✅ backupmanager")
            self.smb_rows.append(sh)
        for sh in smb_existing_shares() if shutil.which("testparm") else []:
            if sh["name"].lower() not in names and sh["name"].lower() not in ("homes", "printers", "print$"):
                t.add_row(sh["name"], sh["path"], "—", "—", "other (smb.conf)")
                self.smb_rows.append({**sh, "external": True})

    def _smb_selected(self) -> dict | None:
        t = self.query_one("#smb-table", DataTable)
        rows = getattr(self, "smb_rows", [])
        if rows and t.cursor_row is not None and 0 <= t.cursor_row < len(rows):
            r = rows[t.cursor_row]
            if r.get("external"):
                self.set_status(f"'{r['name']}' is defined in your own smb.conf — edit it there.")
                return None
            return r
        self.set_status("Select a share first.")
        return None

    def _smb_wizard(self, existing: dict | None = None) -> None:
        if not self.require_dep_ids(["samba", "sudo"], "Share a folder over SMB"):
            return
        cur = existing or {}
        others = {s["name"].lower() for s in self.state.get("smb_shares", []) if s is not existing}
        fields = [
            {"kind": "note", "value": "Step 1 of 3 — the folder and the name other computers see."},
            {"kind": "paths", "id": "path", "label": "Folder to share (one):", "value": [cur["path"]] if cur else []},
            {"kind": "input", "id": "name", "label": "Share name (what others see):", "value": cur.get("name", "")},
            {"kind": "input", "id": "comment", "label": "Description (optional):", "value": cur.get("comment", "")},
            {"kind": "checkbox", "id": "readonly", "label": "Read-only (others can't change files)",
             "value": cur.get("readonly", False)},
            {"kind": "select", "id": "anon", "label": "Anonymous access (no password needed):",
             "value": "rw" if cur.get("guest") else ("ro" if cur.get("anon_ro") else "off"),
             "options": [("Off — only named users with a Samba password (recommended)", "off"),
                         ("Read-only — anyone can read; named users log in to change files", "ro"),
                         ("Read and write — anyone can read, change and delete files", "rw")]},
            {"kind": "note", "value": "[dim]Both anonymous choices show a security warning you must confirm before "
                                      "anything is applied.[/dim]"},
            {"kind": "checkbox", "id": "browseable", "label": "Visible when browsing the network",
             "value": cur.get("browseable", True)},
        ]

        def validate(v):
            if len(v["path"]) != 1:
                return "Choose exactly one folder."
            if v["path"][0] in ("/", "/etc", "/root", "/boot", "/usr", "/var"):
                return "Don't share a system folder."
            bad = share_path_problem(v["path"][0], samba=True)
            if bad:
                return bad
            if v.get("anon") in ("ro", "rw"):
                why = share_exposes_secrets(v["path"][0])
                if why:
                    return (f"Not anonymously: {why}. Anyone on the network could read them (and ssh stops using a "
                            "key others can read). Share a folder inside it instead, or keep access to named users.")
            name = v["name"] or os.path.basename(v["path"][0])
            if not re.match(r"^[A-Za-z0-9][A-Za-z0-9 _.-]{0,79}$", name):
                return "Share names use letters, digits, spaces, _ . - (max 80)."
            if name.lower() in others | {"global", "homes", "printers", "print$", "ipc$"}:
                return f"A share called '{name}' already exists."
            return None

        def step1(v):
            if not v:
                return
            self._smb_wizard2({**v, "path": v["path"][0], "name": v["name"] or os.path.basename(v["path"][0])},
                              existing)

        self.push_screen(FormModal("📤 Share a folder (SMB)", fields, "Next ›", "primary", validate), step1)

    def _smb_wizard2(self, v: dict, existing: dict | None) -> None:
        cur = existing or {}
        me = os.environ.get("USER", "")
        fw, se = firewall_kind(), selinux_enforcing()
        subnet = default_subnet()
        fields = [
            {"kind": "note", "value": "Step 2 of 3 — who may connect."},
            {"kind": "note", "value": {
                "off": "[dim]Anonymous access: off — only the named users below can connect.[/dim]",
                "ro": "[bold yellow]Anonymous access: READ-ONLY[/bold yellow] (chosen on the previous screen) — named "
                      "users below log in to change files (optional).",
                "rw": "[bold red]Anonymous access: READ AND WRITE[/bold red] (chosen on the previous screen) — anyone "
                      "can change files; named users below are optional.",
            }[v.get("anon", "off")]},
            {"kind": "input", "id": "users",
             "label": "Named users (space separated, must exist on this computer)"
                      + (":" if v.get("anon", "off") == "off" else " — optional:"),
             "value": " ".join(cur.get("users", [me] if me else []))},
            {"kind": "input", "id": "hosts", "label": f"Only allow this network (optional, e.g. {subnet or '192.168.1.0/24'}):",
             "value": cur.get("hosts_allow", "")},
        ]
        perm_probs = guest_access_problems(v["path"])
        if perm_probs:
            fields.append({"kind": "note", "value": "[yellow]If you choose a password-less option:[/yellow] anonymous "
                                                    "visitors read files as the 'nobody' user, and right now "
                                                    + "; ".join(perm_probs) + "."})
            fields.append({"kind": "checkbox", "id": "chmod",
                           "label": f"Let everyone read files in {v['path']} (chmod -R o+rX) — optional, changes permissions",
                           "value": False})
        fields += firewall_fields(fw, "Samba", "TCP 445 and 139")
        if se:
            fields.append({"kind": "checkbox", "id": "se",
                           "label": "Label the folder for Samba (SELinux samba_share_t — required on Fedora/RHEL)",
                           "value": True})
        known = {u[0] for u in local_users()} | {"root"}

        def validate(x):
            us = x["users"].split()
            if v.get("anon", "off") == "off" and not us:
                return "Name at least one user, or go back and allow anonymous access."
            bad = [u for u in us if u not in known]
            if bad:
                return f"No such local user: {', '.join(bad)}."
            if x["hosts"] and not re.match(r"^[0-9A-Fa-f.:/ ]+$", x["hosts"]):
                return "Networks look like 192.168.1.0/24 (space separated)."
            return None

        def step2(x):
            if not x:
                return
            try:
                owner = Path(v["path"]).owner() if Path(v["path"]).exists() else me
            except (KeyError, OSError):
                owner = me
            anon = v.get("anon", "off")
            share = {"name": v["name"], "path": v["path"], "comment": v["comment"], "readonly": v["readonly"],
                     "browseable": v["browseable"],
                     # "guest" = anonymous read & write; "anon_ro" = anonymous read-only (named users may write).
                     "guest": anon == "rw", "anon_ro": anon == "ro",
                     "users": x["users"].split(),
                     # Anonymous writers act as the folder's owner, so their files are usable afterwards.
                     "force_user": owner if anon == "rw" else "", "hosts_allow": x["hosts"].strip()}
            self._smb_review(share, existing, bool(x.get("fw")), bool(x.get("se")), fw, bool(x.get("chmod")))

        self.push_screen(FormModal("📤 Share a folder (SMB)", fields, "Next ›", "primary", validate), step2)

    @staticmethod
    def _smb_writer(share: dict) -> str:
        """Who a new shared folder is made for ("" = you): you when you may use it or it's anonymous, else the first one named."""
        me, users = os.environ.get("USER", ""), [u for u in share.get("users") or [] if u != "root"]
        return "" if share.get("guest") or me in users or not users else users[0]

    def _smb_apply_plan(self, shares: list[dict], new_share: dict | None, open_fw: bool, label_se: bool,
                        fw: str, chmod: bool = False) -> tuple[list[list[str]], list[str], str]:
        """(steps, temp files to delete afterwards, error). Validates with testparm first."""
        # (one that only root may read was taken for "there's none", and a nearly empty one written over it)
        raw = read_bytes_maybe_root(str(SMB_CONF))
        if raw is None and (SMB_CONF.exists() or not os.access(SMB_CONF.parent, os.X_OK) and SMB_CONF.parent.exists()):
            return [], [], f"{SMB_CONF} couldn't be read, so nothing was changed (it would have been replaced)."
        cur_conf = raw.decode(errors="surrogateescape") if raw is not None else None
        need_guest = any(sh.get("guest") or sh.get("anon_ro") for sh in shares)
        new_conf = smb_conf_with_include(cur_conf, need_guest)
        shares_text = smb_shares_conf(shares)
        ok, report = smb_validate(new_conf, shares_text)
        if not ok:
            return [], [], f"testparm rejected the new configuration, so nothing was changed:\n\n{report}"
        tmps = []
        steps: list[list[str]] = []
        stamp = time.strftime("%Y%m%d-%H%M%S")
        look = path_look(new_share["path"]) if new_share else "dir"
        if look == "":
            steps.append(share_new_folder_step(new_share["path"], self._smb_writer(new_share)))
        elif look == "?":      # (it may be there, closed to you: install -d would give it another owner)
            steps.append(["sudo", "mkdir", "-p", new_share["path"]])
        if new_conf != (cur_conf or ""):
            tmp = write_temp(new_conf)
            tmps.append(tmp)
            if cur_conf is not None:
                steps.append(["sudo", "cp", "-p", str(SMB_CONF), f"{SMB_CONF}.bak-backupmanager-{stamp}"])
            try:      # (it keeps its own permissions: one readable by root only stays like that)
                mode = f"{SMB_CONF.stat().st_mode & 0o7777:o}"
            except OSError:
                mode = "644"
            steps.append(["sudo", "install", "-D", "-m", mode, tmp, str(SMB_CONF)])
        tmp = write_temp(shares_text)
        tmps.append(tmp)
        steps.append(["sudo", "install", "-D", "-m", "644", tmp, str(SMB_SHARES_CONF)])
        if shutil.which("restorecon"):
            steps.append(["sudo", "restorecon", str(SMB_CONF), str(SMB_SHARES_CONF)])
        if new_share and label_se:
            steps += selinux_share_steps(new_share["path"])
        if new_share and chmod and (new_share.get("guest") or new_share.get("anon_ro")) and \
                not share_exposes_secrets(new_share["path"]):    # (never over your keys and saved passwords)
            steps.append(["sudo", "chmod", "-R", "o+rX", new_share["path"]])
        if new_share and open_fw:
            # one rule per allowed network (only networks: a name or '*' would mean opening it to everyone)
            steps += share_firewall_steps(fw, "samba", ["445/tcp", "139/tcp"], new_share.get("hosts_allow", ""))
        svc = smb_service()
        steps += [["sudo", "systemctl", "enable", "--now", svc], ["sudo", "systemctl", "reload-or-restart", svc]]
        if new_share and new_share.get("users"):
            # Samba keeps its own passwords: ask only for users who don't have one yet.
            loop = "; ".join(f"sudo pdbedit -L -u {shlex.quote(u)} >/dev/null 2>&1 || "
                             f"{{ echo; echo \"Set a Samba password for {u}:\"; sudo smbpasswd -a {shlex.quote(u)}; }}"
                             for u in new_share["users"])
            steps.append(["bash", "-c", loop])
        return steps, tmps, ""

    def _smb_review(self, share: dict, existing: dict | None, open_fw: bool, label_se: bool, fw: str,
                    chmod: bool = False) -> None:
        shares = [s for s in self.state.get("smb_shares", []) if s is not existing] + [share]
        if open_fw and fw == "ufw":
            self._prime_sudo()      # (its rules are read first, to put the new one where it counts)
        steps, tmps, err = self._smb_apply_plan(shares, share, open_fw, label_se, fw, chmod)
        if err:
            self._show_text("SMB share not created", err)
            return
        text = ("Share definition (in /etc/samba/backupmanager-shares.conf):\n\n" + smb_share_section(share)
                + "\nThese commands run in the terminal (you'll be asked for passwords there):\n\n"
                + "\n".join(shlex.join(c) for c in steps))
        if share.get("guest") and not share.get("readonly"):
            text += ("\n\n⚠️ Anyone on your network can change and delete files in this folder. Files they create "
                     f"belong to {share.get('force_user') or 'the folder owner'}.")
        if not Path(share["path"]).exists():
            who = self._smb_writer(share) or os.environ.get("USER", "you")
            more = [u for u in share.get("users") or [] if u not in (who, "root")]
            text += f"\n\nThe folder is new and belongs to {who}."
            if more and not share.get("readonly") and not share.get("guest"):
                text += (f" {', '.join(more)} can read in it, not write: to let them, give it a group they're all in (sudo chgrp GROUP "
                         f"{shlex.quote(share['path'])}, then sudo chmod g+ws).")
        if label_se:
            text += selinux_note(share["path"])
        text += firewall_review_text(fw, open_fw, steps, "Samba", "TCP 445 and 139")
        anonymous = share.get("guest") or share.get("anon_ro")
        fields = []
        if anonymous:
            where = f" from {share['hosts_allow']}" if share.get("hosts_allow") else " on your network (or beyond, if this port is reachable from the internet)"
            warn = ANON_WARNING.format(where=where)
            if share.get("guest") and not share.get("readonly"):
                warn += ("\nREAD AND WRITE: they can also CHANGE, OVERWRITE and DELETE every file — including by "
                         "accident, a virus or ransomware on any machine on your network. Keep backups of this folder "
                         "and use it only for scratch / drop-box files.")
            if not share.get("hosts_allow"):
                warn += "\nYou left 'Only allow this network' empty — consider going back and setting it."
            try:
                cur_conf = SMB_CONF.read_text(errors="replace") if SMB_CONF.exists() else ""
            except OSError:
                cur_conf = ""
            mtg = smb_map_to_guest(cur_conf)
            if mtg and mtg not in ("bad user", "bad password"):
                warn += (f"\nYour smb.conf sets 'map to guest = {mtg}', which backupmanager leaves alone; with it, "
                         "visitors without an account may be refused.")
            elif not mtg:
                text += ("\n\n[global] gets 'map to guest = bad user' so visitors without an account become the guest user. "
                         "(It also means a mistyped user name logs in as a guest — to guest shares — instead of being "
                         "refused: if a login to a private share seems to 'work' but shows nothing, check the name.)")
            probs = guest_access_problems(share["path"])
            if probs and not chmod:
                warn += "\nAnonymous visitors probably can't read it yet: " + "; ".join(probs) + "."
            fields.append({"kind": "note", "value": f"[bold red]{warn}[/bold red]"})
            fields.append({"kind": "checkbox", "id": "ack",
                           "label": ("I understand anyone can read, change and delete files in this share without a "
                                     "password" if share.get("guest") and not share.get("readonly") else
                                     "I understand anyone can read this share without a password"), "value": False})
        fields.append({"kind": "text", "value": text})

        def validate(v):
            return None if not anonymous or v.get("ack") else \
                "Tick the box to confirm you understand the security warning (or Cancel)."

        def go(v):
            for_cleanup = list(tmps)
            if v is None:
                for t in for_cleanup:
                    os.unlink(t)
                return
            ok = self._run_terminal_steps(steps, f"Setting up the SMB share '{share['name']}'…")
            for t in for_cleanup:
                os.unlink(t)
            live = not ok and (read_bytes_maybe_root(str(SMB_SHARES_CONF)) or b"").decode(errors="replace") == smb_shares_conf(shares)
            if live:      # (its configuration is in place: it IS shared, whatever failed after that — "wasn't changed" was said)
                self.state["smb_shares"] = shares
                save_state(self.state)
                self._result("📤 Share a folder (SMB)", False, f"'{share['name']}' is set up, but a later step failed (see the terminal "
                             "output): a Samba password, the firewall, or Samba itself. ✏️ Edit it and Apply again to redo those, or "
                             "🗑 stop sharing it.")
            elif ok:
                self.state["smb_shares"] = shares
                save_state(self.state)
                self.set_status(f"✅ Sharing {share['path']} as '{share['name']}'. Use 🔗 How to Connect for the address.")
            else:
                self.set_status("⚠️ Setup stopped early — see the terminal output; the share list wasn't changed.")
            self.refresh_smbshares_page()

        self.push_screen(FormModal("📤 Share a folder (SMB) — Step 3 of 3", fields,
                                   "Apply", "warning" if anonymous else "success", validate), go)

    def _smb_remove(self, share: dict) -> None:
        shares = [s for s in self.state.get("smb_shares", []) if s is not share]
        labelled = selinux_undo_text(share["path"]) if selinux_enforcing() and share_exposes_secrets(share["path"]) else ""

        def go() -> None:      # (the plan, and its copies of the settings, only once it's confirmed: Cancel leaves none behind)
            steps, tmps, err = self._smb_apply_plan(shares, None, False, False, "")
            if err:
                self._show_text("Not changed", err)
                return
            ok = self._run_terminal_steps(steps, f"Removing the SMB share '{share['name']}'…")
            for t in tmps:
                os.unlink(t)
            if ok:
                self.state["smb_shares"] = shares
                save_state(self.state)
            self.set_status(f"✅ Stopped sharing '{share['name']}' (the folder and its files are untouched)."
                            if ok else "⚠️ Didn't finish — see the terminal output.")
            self.refresh_smbshares_page()

        self._confirm("Stop sharing?", f"Removes the share [bold]{share['name']}[/bold] ({share['path']}). The folder "
                      "and its files stay. Firewall rules and Samba passwords are left as they are." + labelled.replace("[", "\\["), "Stop Sharing", go, "warning")

    def _connect_info(self, kind: str) -> None:
        rc, out = _run_quiet(["hostname", "-I"], timeout=5)
        ips = [ip for ip in out.split() if "." in ip] or ["<this-computer's-IP>"]
        host = socket.gethostname()
        if kind == "smb":
            items = self.state.get("smb_shares", [])
            if not items:
                self.set_status("No shares yet.")
                return
            lines = []
            for sh in items:
                lines.append(f"[{sh['name']}]  ({sh['path']})")
                for addr in [host] + ips:
                    lines.append(f"   Windows Explorer:  \\\\{addr}\\{sh['name']}")
                    lines.append(f"   macOS Finder (⌘K) / Linux file manager:  smb://{addr}/{sh['name']}")
                lines.append("   Another Linux PC with backupmanager: fstab → Add Mount → SMB")
                lines.append("   Log in with: " + ("no password (guest)" if sh.get("guest") else
                                                   f"{' or '.join(sh.get('users', []))} + their Samba password"))
                if sh.get("anon_ro"):
                    lines.append("   Or read-only without a password: connect as guest / anonymous "
                                 "(Linux: mount -o guest; Windows 11 Pro blocks this by default)")
                lines.append("")
            self._show_text("How to connect (SMB)", "\n".join(lines))
        else:
            items = self.state.get("nfs_exports", [])
            if not items:
                self.set_status("No exports yet.")
                return
            lines = []
            for ex in items:
                lines.append(f"{ex['path']}  (allowed: {ex['clients']})")
                for addr in ips:
                    lines.append(f"   sudo mount -t nfs {addr}:{ex['path']} /mnt/somewhere")
                lines.append("   Another Linux PC with backupmanager: fstab → Add Mount → NFS "
                             f"(server {ips[0]}, export {ex['path']})")
                lines.append("")
            self._show_text("How to connect (NFS)", "\n".join(lines))

    def _handle_smb_button(self, bid: str) -> bool:
        if not bid.startswith("btn-smb-"):
            return False
        if bid == "btn-smb-refresh":
            self.refresh_smbshares_page()
        elif bid == "btn-smb-add":
            self._smb_wizard()
        elif bid == "btn-smb-info":
            self._connect_info("smb")
        elif bid == "btn-smb-pass":
            users = [u[0] for u in local_users()]
            if not users:
                self.set_status("No regular users found.")
                return True

            def go(v):
                if v:
                    self._run_terminal_steps([["sudo", "smbpasswd", "-a", v["user"]]],
                                             f"Set the Samba password for {v['user']} (separate from the login password):")
                    self.set_status(f"Samba password for {v['user']} updated (if it was accepted in the terminal).")

            self.push_screen(FormModal("👤 Samba password", [
                {"kind": "note", "value": "Samba keeps its own passwords. Pick a user; you type the password in the "
                                          "terminal."},
                {"kind": "select", "id": "user", "label": "User:", "options": [(u, u) for u in users]}],
                "Set Password…", "primary"), go)
        elif bid in ("btn-smb-edit", "btn-smb-del"):
            sh = self._smb_selected()
            if sh:
                if bid == "btn-smb-edit":
                    self._smb_wizard(sh)
                else:
                    self._smb_remove(sh)
        return True

    # ---------------- NFS exports (server) ----------------
    def refresh_nfsexports_page(self) -> None:
        mine = self.state.setdefault("nfs_exports", [])
        svc = nfs_server_service()
        active = run_systemctl_system_active(svc)
        fw = firewall_kind()
        line = (f"NFS server ({svc}): {'[green]running[/green]' if active else '[yellow]not running[/yellow]'}"
                f" · firewall: {fw or 'none detected'}")
        if not shutil.which("exportfs"):
            line = "[yellow]The NFS server isn't installed — Share a Folder… offers to install it.[/yellow]"
        self.query_one("#nfs-status", Label).update(line)
        t = self.query_one("#nfs-table", DataTable)
        t.clear()
        self.nfs_rows = []
        squash = {"root": "remote root → nobody", "all": "⚠️ anonymous read & write (as owner)",
                  "anon_ro": "anonymous read-only (as nobody)", "none": "remote root trusted"}
        for ex in mine:
            t.add_row(ex["path"], ex["clients"], "read-only" if ex.get("readonly") else "read-write",
                      squash.get(ex.get("squash", "root"), "?"), "✅ backupmanager")
            self.nfs_rows.append(ex)
        files = [Path("/etc/exports")] + sorted(Path("/etc/exports.d").glob("*.exports"))
        for f in files:
            if f == NFS_EXPORTS_FILE:
                continue
            try:
                for line_ in f.read_text(errors="replace").splitlines():
                    s_ = line_.strip()
                    if s_ and not s_.startswith("#"):
                        parts = s_.split(None, 1)
                        t.add_row(parts[0], parts[1] if len(parts) > 1 else "", "—", "—", f"other ({f.name})")
                        self.nfs_rows.append({"path": parts[0], "external": True, "file": str(f)})
            except OSError:
                continue

    def _nfs_selected(self) -> dict | None:
        t = self.query_one("#nfs-table", DataTable)
        rows = getattr(self, "nfs_rows", [])
        if rows and t.cursor_row is not None and 0 <= t.cursor_row < len(rows):
            r = rows[t.cursor_row]
            if r.get("external"):
                self.set_status(f"That export is in {r['file']} — edit it there.")
                return None
            return r
        self.set_status("Select an export first.")
        return None

    def _nfs_wizard(self, existing: dict | None = None) -> None:
        if not self.require_dep_ids(["nfs-server", "sudo"], "Share a folder over NFS"):
            return
        cur = existing or {}
        subnet = default_subnet()
        fw = firewall_kind()
        fields = [
            {"kind": "note", "value": "Step 1 of 2 — the folder and who may connect."},
            {"kind": "paths", "id": "path", "label": "Folder to share (one):", "value": [cur["path"]] if cur else []},
            {"kind": "input", "id": "clients",
             "label": "Allowed machines (network like 192.168.1.0/24, IPs or names; space separated; * = anyone):",
             "value": cur.get("clients", subnet or "")},
            {"kind": "checkbox", "id": "readonly", "label": "Read-only", "value": cur.get("readonly", False)},
            {"kind": "select", "id": "squash", "label": "How remote users map to users here:",
             "value": cur.get("squash", "root"), "options": [
                 ("Remote root becomes 'nobody' (default, safest)", "root"),
                 ("Anonymous READ-ONLY: everyone acts as 'nobody' and can only read", "anon_ro"),
                 ("Anonymous READ & WRITE: everyone acts as this folder's owner (simplest on a home network)", "all"),
                 ("Trust remote root (no_root_squash) — only for machines you fully trust", "none")]},
        ]
        fields.append({"kind": "checkbox", "id": "keys_ok", "value": False,
                       "label": "Only for a folder holding my keys (like my home folder): I understand the machines let in can read them"})
        fields += firewall_fields(fw, "NFS", "TCP 2049")
        others = {e["path"] for e in self.state.get("nfs_exports", []) if e is not existing}

        def validate(v):
            if len(v["path"]) != 1:
                return "Choose exactly one folder."
            if v["path"][0] in ("/", "/etc", "/root", "/boot", "/usr", "/var"):
                return "Don't export a system folder."
            bad = share_path_problem(v["path"][0])
            if bad:
                return bad
            if v["squash"] in ("all", "anon_ro") and share_exposes_secrets(v["path"][0]):
                # (anonymous: whoever connects reads it, acting as you — on your home network too)
                return (f"Not anonymously: {share_exposes_secrets(v['path'][0])}. Every machine let in could read your keys. Share a "
                        "folder inside it instead, or pick the first choice (remote root becomes 'nobody').")
            if share_exposes_secrets(v["path"][0]) and not v.get("keys_ok"):
                return (f"{share_exposes_secrets(v['path'][0])}. NFS believes the user number a machine tells it: anyone on a machine "
                        "let in can read your keys. Share a folder inside it, or tick 'I understand' below.")
            wide = nfs_clients_wide(v["clients"])
            if wide and share_exposes_secrets(v["path"][0]):
                return (f"Not to a whole network: {share_exposes_secrets(v['path'][0])}. Name the machines that may "
                        "connect, or export a folder inside it.")
            if v["path"][0] in others:
                return "That folder is already exported."
            if not v["clients"].strip():
                return "Say which machines may connect (* for anyone)."
            if not re.match(r"^[A-Za-z0-9.:/*_ -]+$", v["clients"]):
                return "Machines look like 192.168.1.0/24, 192.168.1.20 or pc.local."
            return None

        def step1(v):
            if not v:
                return
            path = v["path"][0]
            try:
                st_ = os.stat(path)
                uid, gid = st_.st_uid, st_.st_gid
            except OSError:
                uid, gid = os.getuid(), os.getgid()
            ex = {"path": path, "clients": " ".join(v["clients"].split()),
                  "readonly": v["readonly"] or v["squash"] == "anon_ro",
                  "squash": v["squash"], "anonuid": uid, "anongid": gid}
            self._nfs_review(ex, existing, bool(v.get("fw")), fw)

        self.push_screen(FormModal("📤 Share a folder (NFS)", fields, "Next ›", "primary", validate), step1)

    def _nfs_apply_plan(self, exports: list[dict], new_ex: dict | None, open_fw: bool,
                        fw: str) -> tuple[list[list[str]], list[str]]:
        tmp = write_temp(nfs_exports_text(exports), ".exports")
        steps: list[list[str]] = []
        look = path_look(new_ex["path"]) if new_ex else "dir"
        if look == "":
            steps.append(share_new_folder_step(new_ex["path"], ""))
        elif look == "?":      # (it may be there, closed to you: install -d would give it another owner)
            steps.append(["sudo", "mkdir", "-p", new_ex["path"]])
        svc = nfs_server_service()
        f = str(NFS_EXPORTS_FILE)
        # Install, apply; if exportfs rejects it, put the previous file back and re-apply.
        steps.append(["bash", "-c",
                      f"set -e; sudo mkdir -p /etc/exports.d; "
                      f"[ -f {f} ] && sudo cp -p {f} {f}.prev || sudo rm -f {f}.prev; "
                      f"sudo install -m 644 {shlex.quote(tmp)} {f}; "
                      f"command -v restorecon >/dev/null && sudo restorecon {f} || true; "
                      f"sudo systemctl enable --now {svc}; "
                      f"if ! sudo exportfs -ra; then echo 'exportfs rejected it — restoring the previous exports'; "
                      f"if [ -f {f}.prev ]; then sudo mv -f {f}.prev {f}; else sudo rm -f {f}; fi; "
                      f"sudo exportfs -ra; exit 1; fi; sudo rm -f {f}.prev; echo; sudo exportfs -v"])
        if new_ex and open_fw:
            steps += share_firewall_steps(fw, "nfs", ["2049/tcp"], new_ex["clients"])
        return steps, [tmp]

    def _nfs_review(self, ex: dict, existing: dict | None, open_fw: bool, fw: str) -> None:
        exports = [e for e in self.state.get("nfs_exports", []) if e is not existing] + [ex]
        if open_fw and fw == "ufw":
            self._prime_sudo()
        steps, tmps = self._nfs_apply_plan(exports, ex, open_fw, fw)
        text = (f"Export line (in {NFS_EXPORTS_FILE}):\n\n{nfs_export_line(ex)}\n\n"
                "These commands run in the terminal:\n\n" + "\n".join(shlex.join(c) for c in steps))
        if ex["squash"] == "none":
            text += "\n\n⚠️ no_root_squash: root on an allowed machine can read and change everything in this folder."
        if ex["clients"] == "*":
            text += "\n\n⚠️ '*' lets any machine that can reach this computer mount the folder."
        text += firewall_review_text(fw, open_fw, steps, "NFS", "TCP 2049")
        fields = []
        anon_rw = ex["squash"] == "all" and not ex.get("readonly")
        if anon_rw or ex["squash"] == "anon_ro":
            where = "any machine" if ex["clients"] == "*" else f"any machine in {ex['clients']}"
            warn = (f"⚠️ SECURITY — anonymous access: NFS has no passwords, so {where} can mount this folder and "
                    + ("READ, CHANGE, OVERWRITE and DELETE every file in it (all as this folder's owner) — including "
                       "by accident, a virus or ransomware. Keep backups and use it only for files you can lose."
                       if anon_rw else "read every file in it. Only share files you'd be happy for those machines to have."))
            fields += [{"kind": "note", "value": f"[bold red]{warn}[/bold red]"},
                       {"kind": "checkbox", "id": "ack", "value": False,
                        "label": "I understand these machines get anonymous " + ("read & write" if anon_rw else "read") +
                                 " access"}]
        fields.append({"kind": "text", "value": text})

        needs_ack = len(fields) > 1

        def validate(v):
            if needs_ack and not v.get("ack"):
                return "Tick the box to confirm you understand the security warning (or Cancel)."
            return None

        def go(v):
            if v is None:
                for t in tmps:
                    os.unlink(t)
                return
            ok = self._run_terminal_steps(steps, f"Exporting {ex['path']} over NFS…")
            for t in tmps:
                os.unlink(t)
            live = not ok and (read_bytes_maybe_root(str(NFS_EXPORTS_FILE)) or b"").decode(errors="replace") == nfs_exports_text(exports)
            if live:
                self.state["nfs_exports"] = exports
                save_state(self.state)
                self._result("📤 Share a folder (NFS)", False, f"{ex['path']} IS shared, but a later step failed (see the terminal output), "
                             "like the firewall rule. ✏️ Edit it and Apply again, or stop sharing it.")
            elif ok:
                self.state["nfs_exports"] = exports
                save_state(self.state)
                self.set_status(f"✅ {ex['path']} is shared over NFS. 🔗 How to Connect shows the mount command.")
            else:
                self.set_status("⚠️ Didn't finish — see the terminal output; the export list wasn't changed.")
            self.refresh_nfsexports_page()

        self.push_screen(FormModal("📤 Share a folder (NFS) — Step 2 of 2", fields,
                                   "Apply", "warning" if len(fields) > 1 else "success", validate), go)

    def _handle_nfs_button(self, bid: str) -> bool:
        if not bid.startswith("btn-nfs-"):
            return False
        if bid == "btn-nfs-refresh":
            self.refresh_nfsexports_page()
        elif bid == "btn-nfs-add":
            self._nfs_wizard()
        elif bid == "btn-nfs-info":
            self._connect_info("nfs")
        elif bid in ("btn-nfs-edit", "btn-nfs-del"):
            ex = self._nfs_selected()
            if not ex:
                return True
            if bid == "btn-nfs-edit":
                self._nfs_wizard(ex)
            else:
                exports = [e for e in self.state.get("nfs_exports", []) if e is not ex]

                def go() -> None:      # (planned once it's confirmed: Cancel leaves no copy behind)
                    steps, tmps = self._nfs_apply_plan(exports, None, False, "")
                    ok = self._run_terminal_steps(steps, f"Removing the NFS export {ex['path']}…")
                    for t in tmps:
                        os.unlink(t)
                    if ok:
                        self.state["nfs_exports"] = exports
                        save_state(self.state)
                    self.set_status(f"✅ Stopped exporting {ex['path']} (files untouched)." if ok
                                    else "⚠️ Didn't finish — see the terminal output.")
                    self.refresh_nfsexports_page()

                self._confirm("Stop sharing?", f"Stops exporting [bold]{ex['path']}[/bold]. Machines that have it "
                              "mounted lose access; the folder and files stay.", "Stop Sharing", go, "warning")
        return True

