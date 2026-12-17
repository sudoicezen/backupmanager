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

    def _fw_run(self, title: str, cmds: list[list[str]], no_backup: bool = False, plan: dict | None = None) -> None:
        """Make the change in the background (a backup of the rules first, then each command — up to a minute
        each): the screen stays usable meanwhile. plan: ufw_place's, for what takes a failed change back and what to say."""
        if getattr(self, "_fw_busy", False):
            self.set_status("⏳ The firewall is still busy with the last step — a moment…")
            return
        self._fw_busy = True
        self.set_status(f"⏳ Firewall: {title}…")
        self._fw_run_worker(title, cmds, no_backup, plan)

    def _fw_no_backup(self, title: str, cmds: list[list[str]], why: str, plan: dict | None = None) -> None:
        self._fw_busy = False
        self.set_status("")
        self._confirm("⚠️ The current rules couldn't be saved",
                      f"Before changing the firewall, its rules are saved so 🕘 Restore Rules… can put them back. "
                      f"That didn't work:\n{why}\n\nNothing was changed. Change it anyway, with no way back?",
                      "Change it anyway", lambda: self._fw_run(title, cmds, no_backup=True, plan=plan), "warning")

    @work(thread=True, group="fw-run")
    def _fw_run_worker(self, title: str, cmds: list[list[str]], no_backup: bool = False, plan: dict | None = None) -> None:
        backup, outs, rc = "", [], 0
        try:
            if not no_backup:
                backup = fw_backup(title)
                if backup.startswith("("):   # no copy to go back to: asked first, nothing changed yet
                    self.call_from_thread(self._fw_no_backup, title, cmds, backup, plan)
                    return
            armed = False
            # (planned anew on the rules as they are now: one added while the form was open, by fail2ban say, moves every number, and a
            # limit went above its ban)
            now = ufw_read_rules() if plan else None
            if plan and now:
                fresh = ufw_place_all(now, plan["specs"])
                if fresh["problem"]:
                    self._fw_armed = False
                    self.call_from_thread(self._fw_after, title, 1, fresh["problem"], backup)
                    return
                cmds, plan = fresh["cmds"] + cmds[len(plan["cmds"]):], fresh
            ufw = any(c and c[0] == "ufw" for c in cmds)
            if os.environ.get("SSH_CONNECTION") and backup and os.path.isdir(backup) and \
                    (ufw or any(c and c[0] in ("iptables", "ip6tables", "iptables-restore", "ip6tables-restore")
                                for c in cmds)):
                # 🛟 over SSH: the rules from before come back by themselves unless you confirm you can still connect
                armed, why = fw_revert_arm(backup, ufw)
                if not armed:
                    outs.append(f"(the automatic undo couldn't be set up: {why})")
            done = []
            for c in cmds:
                rc, out = _sudo_out(*c, timeout=60)
                if rc == 0 and c[0] == "ufw" and "Skipping inserting" in out:   # (exit 0, and nothing was changed)
                    rc = 1
                    out += "\nufw left the rule that was there as it is: this one was NOT added."
                done.append((c, out))
                outs.append(f"$ {shlex.join(c)}\n{out.strip()}")
                if rc != 0:
                    break
            if rc == 0 and plan:
                # (looked at again: is each rule really where it counts?)
                now = ufw_read_rules()
                if now and any(len(ufw_place(now, *s)["cmds"]) != 1 for s in plan["specs"]):
                    plan["notes"].append("⚠️ ufw put it in another place than asked: check the order in the list of rules, the first "
                                         "one that fits decides.")
                outs += plan["notes"]
            for c in ufw_put_back(done, (plan or {}).get("undo")) if rc != 0 and not armed else []:
                _rc, out = _sudo_out(*c, timeout=60)
                outs.append(f"(as it was before)\n$ {shlex.join(c)}\n{out.strip()}")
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
                if not given or not all(x.isdecimal() and 0 < int(x) < 65536 for x in given):
                    return "Type the port(s) SSH listens on (e.g. 22) — guessing wrong would lock you out."
            return None

        def go(v: dict | None) -> None:
            if not v:
                return
            specs = []
            use = ports or [x.strip() for x in (v.get("ssh_port_in") or "").split(",") if x.strip()]
            if v["ssh"]:
                for p in use:
                    specs.append(("limit" if v["limit"] else "allow", p, "tcp", "", "SSH"))
            for i, (pt, why) in enumerate(extra_ports):
                if v.get(f"x{i}"):
                    num, _, proto = pt.partition("/")
                    specs.append(("allow", num, proto or "any", "", why, r.get("ufw_apps")))
            plan = ufw_place_all(r.get("ufw_order"), specs)
            if plan["problem"]:
                self._result("ufw on", False, plan["problem"])
                return
            self._fw_run("ufw on", plan["cmds"] + [["ufw", "--force", "enable"]], plan=plan)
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
            {"kind": "note", "value": "[dim]The first rule that fits a connection decides. The rule is put where it counts: a ban above "
                                      "what it blocks, one computer's rule above the rule for everyone.[/dim]"},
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
            plan = ufw_place_all(r.get("ufw_order"), [(v["action"], pt, v["proto"], src, v["comment"].strip(), r.get("ufw_apps"))])
            if plan["problem"]:
                self._result("➕ ufw rule", False, plan["problem"])
                return
            self._fw_run(f"ufw {v['action']} {pt}", plan["cmds"], plan=plan)
        self.push_screen(FormModal("➕ ufw rule", fields, "Add Rule", "primary", validate), go)

    def _ufw_defaults(self, r: dict | None = None) -> None:
        if r is None:   # read the firewall first (in the background), then come back here
            self._fw_need(lambda rep: self._ufw_defaults(r=rep), ufw=True)
            return
        if not r:
            return
        now = {"in": "", "out": "", "log": "", **(r.get("ufw_now") or {})}

        def pick(key: str, label: str, options: list[tuple[str, str]]) -> dict:   # (starts as it is now, never at "our" value)
            known = now[key] in [o[1] for o in options]
            return {"kind": "select", "id": key, "label": label, "value": now[key] if known else "keep",
                    "options": options if known else [(f"leave as it is ({now[key] or 'unknown'})", "keep")] + options}
        was = r.get("ufw_defaults") or f"incoming {now['in'] or 'unknown'}, outgoing {now['out'] or 'unknown'} (ufw is off)"
        fields = [
            {"kind": "note", "value": f"Now: {was} · logging {now['log'] or 'unknown'}\nOnly what you change here is changed."},
            pick("in", "Incoming (nothing matches a rule):",
                 [("deny — recommended", "deny"), ("reject", "reject"), ("allow — no protection", "allow")]),
            pick("out", "Outgoing:",
                 [("allow — recommended", "allow"), ("deny — you must allow everything you use", "deny"),
                  ("reject — the same, but programs are told at once", "reject")]),
            pick("log", "Logging:",
                 [("off", "off"), ("low", "low"), ("medium", "medium"), ("high", "high"), ("full", "full")]),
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
            if over_ssh and not ssh_ok and v["in"] not in ("allow", "keep", now["in"]) and not v.get("agree"):
                return "Add an SSH rule first, or tick 'I understand'."
            return None

        def go(v: dict | None) -> None:
            if not v:
                return
            cmds = [["ufw", "default", v[k], word] for k, word in (("in", "incoming"), ("out", "outgoing"))
                    if v[k] not in ("keep", now[k])]
            if v["log"] not in ("keep", now["log"]):
                cmds.append(["ufw", "logging", v["log"]])
            if cmds:
                self._fw_run("ufw defaults", cmds)
            else:
                self.set_status("Nothing to change: the defaults and logging are as they were.")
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
        plan = r.get("ipt_save") or ipt_save_plan()
        body = f"Saves the current iptables rules to {plan['files']}"
        if plan["unit"] and plan["on"]:
            body += f", which {plan['unit']} loads again at every start."
        elif plan["unit"]:
            units = plan["unit"] + (" ip6tables.service" if plan["unit"] == "iptables.service" else "")
            body += (f".\n\n[bold yellow]⚠️ {plan['unit']}, which loads them when the computer starts, isn't switched on "
                     "(or not for IPv6 too): after a restart the rules are gone.[/bold yellow] Switch it on afterwards: "
                     f"sudo systemctl enable {units}")
        else:
            body += (".\n\n[bold yellow]⚠️ Nothing on this computer loads that file when it starts: after a restart the "
                     "rules are gone.[/bold yellow] To have them loaded, install 'iptables-persistent' (Debian / Ubuntu) "
                     "or 'iptables-services' (Fedora / RHEL) first, then come back here. Saving now only keeps a copy.")
        if manager:
            body += (f"\n\n[bold red]⚠️ {manager} is active.[/bold red] Saving its rules with iptables-persistent too "
                     f"means both load rules at boot — duplicates and contradictions. Use {manager}'s own rules "
                     "instead unless you know you want this.")
        self._confirm("💾 Make iptables rules permanent?", body, "Save Rules",
                      lambda: self._fw_run("iptables save", plan["cmds"]), "error" if manager else "warning")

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
                cmds = [["install", "-m", "644" if f.name in ("etc_ufw_ufw.conf", "etc_default_ufw") else "640", str(f), "/" + f.name.replace("_", "/", 2)] for f in files]
                cmds.append(["sync", "--", *(c[-1] for c in cmds)])      # (empty after a power cut, ufw starts without its rules)
                # (a copy made while ufw was off says so: "reload" then did nothing, and the next start had no firewall)
                off = next((bool(re.search(r"^ENABLED=no", f.read_text(errors="replace"), re.M)) for f in files
                            if f.name == "etc_ufw_ufw.conf"), False)
                try:
                    on_now = "ENABLED=yes" in Path("/etc/ufw/ufw.conf").read_text(errors="replace")
                except OSError:
                    on_now = True
                if off and not on_now:
                    pass           # (off then, off now: its rules are in the files, for when you switch it on)
                elif off and v.get("ufw_off"):
                    cmds.append(["ufw", "--force", "disable"])
                else:
                    cmds += [["ufw", "--force", "enable"], ["ufw", "reload"]]
            else:
                if not (d / "iptables.rules").exists():
                    self._result("🕘 Restore", False, "That backup has no iptables rules.")
                    return
                def load(tool: str, f: Path) -> list[str]:      # (a copy with no rules at all means "everything open")
                    if "*filter" in f.read_text(errors="replace"):
                        return [tool, str(f)]
                    return ["sh", "-c", f"{{ cat {shlex.quote(str(f))}; printf %s {shlex.quote(FW_EMPTY_RULES)}; }} | {tool}"]
                cmds = [load("iptables-restore", d / "iptables.rules")]
                if (d / "ip6tables.rules").exists():
                    cmds.append(load("ip6tables-restore", d / "ip6tables.rules"))
            self._fw_run("restore", cmds)
        fields.append({"kind": "checkbox", "id": "ufw_off", "value": False,
                       "label": "If that copy was made while ufw was off: switch ufw off too (unticked: its rules, and ufw stays on)"})
        self.push_screen(FormModal("🕘 Restore firewall rules", fields, "Restore", "warning", validate, agree=True), go)

