    # --- One-off "Copy Files" (rclone copy) ---
    def _open_copy_dialog(self) -> None:
        def handle(v: dict | None) -> None:
            if not v:
                return
            problem = sync_loop_problem(v["src"], [v["dst"]], self.state.get("mounts", []))
            if problem:
                self.push_screen(ResticSnapshotsModal("Copy blocked", problem))
                return
            if v["save"]:
                self._save_copy_mapping(v["src"], v["dst"])
            self.run_copy_worker(v["src"], v["dst"], v["flags"], v["dry"])

        self.push_screen(CopyModal(self.remotes_list), handle)

    def _save_copy_mapping(self, src: str, dst: str) -> None:
        """'Save as a sync job' from the Copy dialog: open the job editor so the user picks when it runs."""
        self._open_sync_editor(prefill={"label": f"copy to {dst}", "source": src, "dest": dst, "dests": [dst], "mode": "copy",
                                        "trigger": "manual" if is_rclone_remote(src) else "realtime"})

    @work(group="copy")
    async def run_copy_worker(self, src: str, dst: str, flags: list[str], dry: bool) -> None:
        COPY_LOGS_DIR.mkdir(parents=True, exist_ok=True)
        log_file = COPY_LOGS_DIR / f"copy-{datetime.now():%Y-%m-%d_%H-%M-%S}{'-dryrun' if dry else ''}.log"
        port = _free_local_port()
        cmd = [
            "rclone", "copy", src, dst, *flags,
            "--exclude", ".sync",
            "--transfers=4", "--checkers=16", "--retries=3", "--timeout=30m",   # (a slow server's answer, as syncs)
            "--rc", f"--rc-addr=127.0.0.1:{port}",          # live progress in the Active Jobs table
            "--stats=1m", "--stats-one-line",
            "--log-level=INFO", f"--log-file={log_file}",
        ] + (["--dry-run"] if dry else [])
        what = "Dry run" if dry else "Copy"
        if self.current_view != "view-syncs":
            self._switch_to_view("view-syncs")
        self.set_status(f"⏳ {what}: {src} ⇢ {dst} (see Active Running Sync Jobs below; log: {log_file})")
        try:
            while True:
                proc = await asyncio.create_subprocess_exec(
                    *cmd, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
                    env={**os.environ, "RCLONE_RC_USER": "bm", "RCLONE_RC_PASS": secrets.token_hex(12)}
                )
                self.refresh_active_jobs_table()
                _, stderr = await proc.communicate()
                # (its port was taken meanwhile: the same copy goes on without the live progress)
                if proc.returncode and "--rc" in cmd and "failed to start remote control" in (
                        log_file.read_text(errors="replace") if log_file.exists() else "").lower():
                    cmd = [x for x in cmd if not x.startswith("--rc")]
                    log_file.unlink(missing_ok=True)
                    continue
                break
        except Exception as e:
            self.set_status(f"❌ Couldn't start rclone copy: {e}")
            return
        self.refresh_active_jobs_table()
        try:
            log_text = log_file.read_text(errors="replace")
        except OSError:
            log_text = ""
        if dry:
            would = parse_dry_run_items(log_text)
            if proc.returncode != 0:
                err = (stderr.decode(errors="replace").strip().splitlines() or ["see log"])[-1]
                self.set_status(f"❌ Dry run failed ({proc.returncode}): {err} — log: {log_file}")
                return
            if not would:
                self.set_status(f"✅ Dry run: nothing to copy — {dst} is already up to date.")
                return
            shown = "\n".join(would[:300]) + (f"\n… and {len(would) - 300} more" if len(would) > 300 else "")

            def go(v: dict | None) -> None:
                if v is not None:
                    self.run_copy_worker(src, dst, flags, False)
                else:
                    self.set_status("Copy cancelled after the dry run — nothing was changed.")

            self.push_screen(FormModal(
                f"📋 Dry run: {len(would)} item(s) would be copied",
                [{"kind": "note", "value": f"[bold]{src}[/bold] ⇢ [bold]{dst}[/bold]"},
                 {"kind": "text", "value": shown},
                 {"kind": "note", "value": "Nothing has been changed yet. Run the copy for real?"}],
                "Copy Now", "success",
            ), go)
            return
        copied = sum(1 for ln in log_text.splitlines() if ": Copied (" in ln)
        errors = sum(1 for ln in log_text.splitlines() if " ERROR " in ln)
        unsafe = ""
        if proc.returncode == 0 and copied and dst.startswith("/"):
            self.set_status(f"⏳ Copied {copied} file(s) to {dst} - writing them out to the disk…")
            unsafe = await asyncio.to_thread(on_disk_problem, dst)
        if unsafe:
            self.set_status(f"❌ {copied} file(s) were copied to {dst}, but {unsafe}. A power cut now would damage them: copy again.")
        elif proc.returncode == 0:
            self.set_status(f"✅ Copy finished: {copied} file(s) copied to {dst}. Log: {log_file}")
        else:
            err = (stderr.decode(errors="replace").strip().splitlines() or [f"{errors} error(s)"])[-1]
            self.set_status(f"❌ Copy finished with errors ({copied} copied, exit {proc.returncode}): {err} — log: {log_file}")

    # --- Remote SSH hardening ---
    def _remote_put(self, h: dict, path: str, content: str) -> tuple[bool, str]:
        """Upload a small file over a key-only (BatchMode) connection."""
        try:
            res = subprocess.run(
                [*ssh_base_args(h), f"{h['user']}@{h['host']}", f"umask 077; cat > {shlex.quote(path)}"],
                input=content, capture_output=True, text=True, timeout=30,
            )
        except subprocess.TimeoutExpired:
            return False, "timed out"
        return res.returncode == 0, (res.stderr.strip().splitlines() or [""])[-1]

    def _remote_run_batch(self, h: dict, command: str) -> tuple[int, str]:
        """A brand-new login every time (never an existing shared connection from ~/.ssh/config's
        ControlMaster) — after SSH hardening, this is the test that the new settings still let you in."""
        try:
            res = subprocess.run([*ssh_base_args(h), "-o", "ControlMaster=no", "-o", "ControlPath=none",
                                  f"{h['user']}@{h['host']}", command],
                                 capture_output=True, text=True, timeout=30)
        except subprocess.TimeoutExpired:
            return -1, "timed out"
        return res.returncode, res.stdout + res.stderr

    def _remote_sudo(self, h: dict, helper_args: str, out_path: str) -> int:
        """Run the helper as root in an interactive session (so sudo can ask for its password).

        Output goes to a file owned by the login user; sudo's prompt still reaches the terminal.
        Must be called inside self.suspend().
        """
        script = (
            'IP=${SSH_CLIENT%% *}; '
            'if [ "$(id -u)" = 0 ]; then S=""; else S=sudo; fi; '
            f'$S sh {helper_args} > {shlex.quote(out_path)} 2>&1; '
            f'echo "EXIT=$?" >> {shlex.quote(out_path)}'
        )
        return subprocess.run([*ssh_base_args(h, batch=False), "-t", f"{h['user']}@{h['host']}",
                               "sh -c " + shlex.quote(script)]).returncode

    def _ssh_harden_selected(self) -> None:
        """First tell the user a login is needed; the options are built from what the host reports."""
        if not self.ssh_hosts_view:
            self.push_screen(ResticSnapshotsModal(
                "🛡️ Harden SSH — no hosts yet",
                "There are no SSH hosts to harden yet.\n\n"
                "Use ≡ Actions › '➕ Add Host…' on this page (type its address or scan your network) to set up a key "
                "login to a host first. It will then appear in the hosts table — select it and press "
                "'🛡️ Harden SSH on Selected Host…' again."))
            return
        h = self._ssh_selected_host()
        if not h:
            return
        target = f"{h['user']}@{h['host']}"

        def checked(why: str | None) -> None:
            if why:
                self._result("SSH key required", False, f"Hardening {target} needs a key login first (hardening "
                                                        f"turns password logins off). {why}")
                return

            def answer(v: dict | None) -> None:
                if v is None:
                    self.set_status("SSH hardening cancelled — nothing was changed.")
                else:
                    self._harden_login_and_open(h)

            self.push_screen(FormModal(f"🛡️ Harden SSH on {target}", [
                {"kind": "note", "value":
                    f"To show the hardening options, backupmanager first needs to [bold]log in to {target}[/bold] and "
                    "read its current SSH settings, so the options can start from what the host has now."},
                {"kind": "note", "value":
                    "What happens next:\n"
                    f"  1. It logs in with your SSH key (port {h['port']}).\n"
                    f"  2. The screen switches to the terminal — enter [bold]{h['user']}'s sudo password on {h['host']}"
                    "[/bold] if asked. That's needed to read the SSH server's settings.\n"
                    "  3. You're brought back here with the options: password login, root login, whitelisted / "
                    "blacklisted IPs and whitelisted / blacklisted users.\n\n"
                    "[dim]Nothing is changed on the host until you review a preview and press Apply.[/dim]"},
            ], "Log In & Continue", "primary"), answer)

        self._in_background(lambda: ssh_host_problem(h), checked, f"Checking the key login to {h['host']}…")

    def _harden_login_and_open(self, h: dict) -> None:
        target = f"{h['user']}@{h['host']}"
        token = secrets.token_hex(8)
        helper = f"/tmp/backupmanager-sshd-helper-{token}.sh"
        out = f"/tmp/backupmanager-sshd-out-{token}.txt"
        ok, err = self._remote_put(h, helper, SSHD_HELPER_SCRIPT)
        if not ok:
            self.push_screen(ResticSnapshotsModal(
                f"🛡️ Couldn't log in to {target}",
                f"Logging in to {target} with your SSH key failed:\n\n    {err or 'no detail from ssh'}\n\n"
                "Hardening needs a working key login (it's what keeps you able to log in once passwords are "
                "turned off). Select the host and press '🔑 Re-run Key Setup for Host', then try again."))
            self.set_status(f"❌ Couldn't log in to {target} with your SSH key.")
            return
        with self.suspend():
            print(f"\n>>> Reading the current SSH settings on {target}")
            print(f"    (enter {h['user']}'s sudo password on {h['host']} if asked)\n")
            self._remote_sudo(h, f"{helper} status \"$IP\"", out)
        rc, text = self._remote_run_batch(h, f"cat {shlex.quote(out)}; rm -f {shlex.quote(out)}")
        st = parse_harden_status(text)
        if st["errors"] or not st["openssh"]:
            self._remote_run_batch(h, f"rm -f {shlex.quote(helper)}")
            self.push_screen(ResticSnapshotsModal(f"SSH settings on {target} — couldn't read them",
                                                  text.strip() or "No output (was the sudo password accepted?)"))
            self.set_status(f"❌ Couldn't read the SSH settings on {target}.")
            return
        self._open_harden_form(h, st, token, helper)

    def _open_harden_form(self, h: dict, st: dict, token: str, helper: str) -> None:
        target = f"{h['user']}@{h['host']}"
        prev = h.get("hardening") or next(
            (x.get("hardening") for x in self.state.get("ssh_hosts", [])
             if (x["user"], x["host"], str(x["port"])) == (h["user"], h["host"], str(h["port"]))), None) or {}
        prev = _migrate_hardening_opts(prev)
        me_ip = st["client_ip"]
        me_user = h["user"]
        fields = [
            {"kind": "note", "value": f"Host [bold]{target}[/bold] · OpenSSH {st['openssh'] or '?'} · "
                                      f"it sees you connecting from [bold]{me_ip or 'unknown'}[/bold]\n"
                                      f"[dim]Current:[/dim] {summarize_effective(st)}\n"
                                      "[dim]Everything below is optional. It goes into one settings file on the host, "
                                      "written anew each time: for anything left blank or on 'not set here' the host's "
                                      "own setting counts — also when this page had set it before.[/dim]"},
            *([{"kind": "note", "value": "[bold yellow]⚠️ This host has hardening already that this computer has no record "
                                         "of[/bold yellow] (made from another computer, or the record was lost), so the options "
                                         "below don't show it. The new file replaces it: set again here what should stay."},
               {"kind": "text", "value": "\n".join(x for x in st["dropin_lines"] if x.strip() and not x.startswith("#"))}]
              if st.get("dropin_lines") and not prev else []),
            {"kind": "note", "value": "[bold]Login methods[/bold]"},
            {"kind": "select", "id": "password", "label": "Password logins:",
             "options": [("Not set here (the host's own setting counts)", "keep"),
                         ("Disable — SSH keys only (your key login was just verified)", "no"),
                         ("Disable — except from the IPs / networks below", "except")],
             "value": prev.get("password", "keep")},
            {"kind": "input", "id": "pw_nets",
             "label": "…IPs / networks that may still log in with a password (only used with the option above):",
             "value": ", ".join(prev.get("pw_nets", [])) or
                      (str(ipaddress.ip_network(f"{me_ip}/24", strict=False)) if me_ip and "." in me_ip else ""),
             "placeholder": "e.g. 192.168.1.0/24, 10.0.0.5"},
            {"kind": "select", "id": "root", "label": "Root login:",
             "options": [("Not set here (the host's own setting counts)", "keep"),
                         ("Key only (prohibit-password)", "prohibit-password"),
                         ("Never allow root to log in", "no")],
             "value": prev.get("root", "keep")},
            {"kind": "note", "value": "[bold]IP addresses[/bold]"},
            {"kind": "note", "value": "[bold yellow]⚠️ Before blocking by address:[/bold yellow] the computer you SSH "
                                      "from needs a [bold]static IP[/bold] (or a DHCP reservation on your router). If "
                                      "its address changes, it's no longer on the allowed list and you're locked "
                                      "out of this host."},
            {"kind": "select", "id": "ip_mode", "label": "Block by address:", "options": IP_BLOCK_MODES,
             "value": prev.get("ip_mode", "none")},
            {"kind": "input", "id": "allow_nets",
             "label": "Allowed IPs / networks — exceptions that the block option above never blocks:",
             "value": ", ".join(prev.get("allow_nets", [])), "placeholder": "e.g. 192.168.1.10, 203.0.113.5, 10.8.0.0/24"},
            {"kind": "checkbox", "id": "include_me_ip",
             "label": f"Include my current address in the allowed exceptions — {me_ip or 'unknown'}",
             "value": prev.get("include_me_ip", True)},
            {"kind": "input", "id": "deny_nets",
             "label": "Blocked IPs / networks — blacklist (always refused, even inside an allowed network):",
             "value": ", ".join(prev.get("deny_nets", [])), "placeholder": "e.g. 203.0.113.0/24, 192.168.1.50"},
            {"kind": "note", "value": "[bold]Users[/bold]"},
            {"kind": "input", "id": "allow_users",
             "label": "Allowed users — whitelist. If you fill this in, only these users can log in:",
             "value": ", ".join(prev.get("allow_users", [])), "placeholder": f"e.g. {me_user}, backup"},
            {"kind": "checkbox", "id": "include_me_user",
             "label": f"Include my login user ({me_user}) in the whitelist",
             "value": prev.get("include_me_user", True)},
            {"kind": "input", "id": "deny_users", "label": "Blocked users — blacklist (never allowed to log in):",
             "value": ", ".join(prev.get("deny_users", [])), "placeholder": "e.g. guest, test, ubuntu"},
            {"kind": "note", "value": "[bold]Extra limits[/bold]"},
            {"kind": "checkbox", "id": "max_tries", "label": "Allow at most 3 login attempts per connection",
             "value": prev.get("max_tries", False)},
            {"kind": "checkbox", "id": "grace", "label": "Give 30 seconds to finish logging in (default is 2 minutes)",
             "value": prev.get("grace", False)},
            {"kind": "checkbox", "id": "no_x11", "label": "Turn off X11 forwarding", "value": prev.get("no_x11", False)},
            {"kind": "note", "value": "[dim]If a change locks you out anyway, the host restores its old settings by "
                                      f"itself within {HARDEN_ROLLBACK_SECONDS // 60} minutes.[/dim]"},
        ]

        def collect(v: dict) -> tuple[dict | None, str | None]:
            allow_users, err = parse_user_list(v.get("allow_users", ""))
            if err:
                return None, err
            deny_users, err = parse_user_list(v.get("deny_users", ""))
            if err:
                return None, err
            allow_nets, err = parse_networks(v.get("allow_nets", ""))
            if err:
                return None, err
            deny_nets, err = parse_networks(v.get("deny_nets", ""))
            if err:
                return None, err
            both = set(allow_users) & set(deny_users)
            if both:
                return None, f"{', '.join(sorted(both))} is in both the allowed and blocked users."
            if allow_nets and v.get("ip_mode", "none") == "none":
                return None, ("Allowed IPs are exceptions to a 'Block by address' option — pick one "
                              "(e.g. 'Block ALL addresses' for a strict whitelist), or clear the allowed IPs.")
            pw_nets, err = parse_networks(v.get("pw_nets", "")) if v.get("password") == "except" else ([], None)
            if err:
                return None, err
            if v.get("password") == "except" and not pw_nets:
                return None, "List the IPs / networks that may still use a password (e.g. 192.168.1.0/24)."
            opts = {
                "ip_mode": v.get("ip_mode", "none"), "pw_nets": pw_nets,
                "password": v.get("password", "keep"), "root": v.get("root", "keep"),
                "allow_users": allow_users, "deny_users": deny_users,
                "allow_nets": allow_nets, "deny_nets": deny_nets,
                "include_me_user": bool(v.get("include_me_user")), "include_me_ip": bool(v.get("include_me_ip")),
                "max_tries": bool(v.get("max_tries")), "grace": bool(v.get("grace")), "no_x11": bool(v.get("no_x11")),
            }
            if hardening_is_empty(opts):
                return None, "Nothing selected — choose at least one option (or Cancel)."
            conf_preview, _ = build_sshd_dropin(opts, me_user, me_ip)
            for line in conf_preview.splitlines():
                if line.startswith(("AllowUsers ", "DenyUsers ")) and len(line.split()) - 1 > 256:
                    return None, ("Too many combinations of users × addresses (sshd allows at most 256). "
                                  "Use wider networks (e.g. a /24) or fewer users.")
            problem = hardening_lockout_problem(opts, me_user, me_ip)
            if problem:
                return None, problem
            return opts, None

        def validate(v: dict) -> str | None:
            return collect(v)[1]

        def handle(v: dict | None) -> None:
            if v is None:
                self._remote_run_batch(h, f"rm -f {shlex.quote(helper)}")
                self.set_status("SSH hardening cancelled — nothing was changed.")
                return
            opts, _ = collect(v)
            conf, notes = build_sshd_dropin(opts, me_user, me_ip)
            self._confirm_harden(h, opts, conf, notes, token, helper, sshd_dropin_lost(st.get("dropin_lines") or [], conf))

        self.push_screen(FormModal(f"🛡️ Harden SSH on {target}", fields, "Preview Changes →", "primary", validate),
                         handle)

    def _confirm_harden(self, h: dict, opts: dict, conf: str, notes: list[str], token: str, helper: str,
                        lost: list[str] | None = None) -> None:
        target = f"{h['user']}@{h['host']}"
        body = [{"kind": "note", "value": f"This file will be written on [bold]{target}[/bold] as "
                                          "/etc/ssh/sshd_config.d/01-backupmanager-hardening.conf:"},
                {"kind": "text", "value": conf}]
        for n in notes:
            body.append({"kind": "note", "value": f"[yellow]• {n}[/yellow]"})
        if lost:
            body.append({"kind": "note", "value": "[bold red]⚠️ The hardening that's on the host now is replaced. These "
                                                  "settings of it go or change:[/bold red]"})
            body.append({"kind": "text", "value": "\n".join(lost)})
        ip_limited = opts.get("ip_mode", "none") != "none" or opts.get("password") == "except"
        if ip_limited:
            body.append({"kind": "note", "value": "[bold red]⚠️ These settings let you in only from certain IP addresses. "
                                                  "Make sure every computer you SSH from has a static IP or a DHCP "
                                                  "reservation — if its address changes you'll be locked out (the "
                                                  "automatic rollback only covers the next few minutes).[/bold red]"})
            body.append({"kind": "checkbox", "id": "ack_ip",
                         "label": "The computers I SSH from have static / reserved IP addresses", "value": False})
        body.append({"kind": "note", "value": "Then: sshd checks the file → a rollback is armed → sshd reloads "
                                              "(open sessions stay connected) → a brand-new key login is tested. Only "
                                              "if that works is the rollback cancelled."})

        def handle(v: dict | None) -> None:
            if v is None:
                self._remote_run_batch(h, f"rm -f {shlex.quote(helper)}")
                self.set_status("SSH hardening cancelled — nothing was changed.")
                return
            self._apply_harden(h, opts, conf, token, helper)

        def validate(v: dict) -> str | None:
            if ip_limited and not v.get("ack_ip"):
                return "Confirm the static-IP point (or go back and loosen the address rules)."
            return None

        self.push_screen(FormModal("🛡️ Apply SSH hardening?", body, "Apply to Host", "warning", validate), handle)

    def _apply_harden(self, h: dict, opts: dict, conf: str, token: str, helper: str) -> None:
        target = f"{h['user']}@{h['host']}"
        new_conf = f"/tmp/backupmanager-sshd-new-{token}.conf"
        out = f"/tmp/backupmanager-sshd-out-{token}.txt"
        confirm = f"/tmp/backupmanager-ssh-confirm-{token}"
        ok, err = self._remote_put(h, new_conf, conf)
        if not ok:
            self.set_status(f"❌ Couldn't upload the settings to {target}: {err}")
            return
        result = ""
        confirmed = False
        relogin_failed = False
        with self.suspend():
            print(f"\n>>> Applying SSH hardening on {target}")
            print(f"    (enter {h['user']}'s sudo password on {h['host']} if asked)\n")
            checks = " ".join(shlex.quote(c) for c in password_exception_checks(opts, h["user"]))
            self._remote_sudo(h, f"{helper} apply {new_conf} {token} {HARDEN_ROLLBACK_SECONDS} {checks}".rstrip(), out)
            print(">>> Testing a brand-new key login…")
            q = shlex.quote
            rc, result = self._remote_run_batch(
                h, harden_confirm_cmd(out, confirm, helper, new_conf))
            st = parse_harden_status(result)
            confirmed = rc == 0 and st["applied"]
            relogin_failed = rc != 0
            if confirmed:
                print("✅ New login works — the changes are kept and the rollback is cancelled.")
            elif relogin_failed or st["applied"]:
                print("❌ Couldn't log in again with the new settings.")
                print(f"   The host will restore its previous SSH settings by itself within "
                      f"{HARDEN_ROLLBACK_SECONDS // 60} minutes. Nothing else to do.")
            else:
                print("Nothing was changed on the host:")
                for e in st["errors"] or [result.strip()[-300:] or "no output"]:
                    print("   " + e)
            press_enter()

        st = parse_harden_status(result)
        if not confirmed and relogin_failed:
            self.set_status(f"⚠️ Couldn't log in to {target} again after applying. If the settings were applied, the "
                            f"host rolls them back by itself within {HARDEN_ROLLBACK_SECONDS // 60} minutes — "
                            "then check with 🧪 Test Connection.")
            return
        if confirmed:
            key = (h["user"], h["host"], str(h["port"]))
            if not any((x["user"], x["host"], str(x["port"])) == key for x in self.state.get("ssh_hosts", [])):
                self._record_ssh_host(h["user"], h["host"], str(h["port"]), h.get("key_file", ""))
            for x in self.state.get("ssh_hosts", []):
                if (x["user"], x["host"], str(x["port"])) == key:
                    x["hardening"] = {**opts, "applied": datetime.now().strftime("%Y-%m-%d %H:%M")}
            save_state(self.state)
            self.refresh_ssh_page()
            extra = "".join(f"\n• {n}" for n in st["notes"])
            if st["checks"]:
                extra += "\n\nPassword login, as the host's own sshd answers (sshd -T -C):"
                for c in st["checks"]:
                    inside = _ip_in_any(c["addr"], opts.get("pw_nets", []))
                    want = "yes" if inside else "no"
                    ok_mark = "✅" if c["password"] == want else "⚠️ unexpected"
                    extra += (f"\n  {ok_mark} from {c['addr']} ({'listed' if inside else 'not listed'}): "
                              f"password {'allowed' if c['password'] == 'yes' else 'refused' if c['password'] == 'no' else c['password']}")
            # (what's really in force, not what was written: a line above the Include in sshd_config wins, and it said "hardened" while
            # passwords still worked)
            eff = {k.lower(): " ".join(v).lower() for k, v in st["effective"].items()}
            asked = {}
            for ln in conf.splitlines():
                if ln.strip().lower().startswith("match "):     # (from here on: only for some addresses)
                    break
                w = ln.split("#", 1)[0].split()
                if len(w) >= 2:
                    asked.setdefault(w[0].lower(), w[1].lower())
            alike = {"without-password": "prohibit-password"}
            wrong = [f"{k} is '{eff[k]}', not '{asked[k]}'" for k in ("passwordauthentication", "kbdinteractiveauthentication",
                                                                     "permitrootlogin", "pubkeyauthentication")
                     if k in asked and k in eff and alike.get(eff[k], eff[k]) != alike.get(asked[k], asked[k])]
            if wrong:
                for x in self.state.get("ssh_hosts", []):
                    if (x["user"], x["host"], str(x["port"])) == key:
                        x["hardening"]["not_in_force"] = wrong
                save_state(self.state)
                self._result(f"⚠️ NOT fully in force on {target}", False, "The settings were written, but the host's SSH server says: "
                             + "; ".join(wrong) + ".\n\nThey're set earlier, in /etc/ssh/sshd_config itself (above its Include line) or "
                             "in a file that comes first in /etc/ssh/sshd_config.d. The first one counts. Take that line out there, then "
                             "apply the hardening again." + extra)
                self.set_status(f"⚠️ {target}: hardening written, but not in force — see the message.")
                return
            self.push_screen(ResticSnapshotsModal(
                f"SSH hardening applied on {target}",
                "Effective settings now:\n\n" + "\n".join(
                    f"{k} {' '.join(v)}" for k, v in sorted(st["effective"].items())) + extra))
            self.set_status(f"🛡️ SSH hardened on {target}. Undo any time with '🔓 Undo Hardening' on the SSH page.")
        elif st["applied"]:
            self.set_status(f"⚠️ Couldn't reconnect to {target}; it will roll back automatically within "
                            f"{HARDEN_ROLLBACK_SECONDS // 60} minutes.")
        else:
            self.set_status(f"❌ Nothing changed on {target}: {(st['errors'] or ['see details'])[0]}")

    def _ssh_unharden_selected(self) -> None:
        h = self._ssh_selected_host()
        if not h:
            return
        target = f"{h['user']}@{h['host']}"

        def go() -> None:
            token = secrets.token_hex(8)
            helper = f"/tmp/backupmanager-sshd-helper-{token}.sh"
            out = f"/tmp/backupmanager-sshd-out-{token}.txt"
            ok, err = self._remote_put(h, helper, SSHD_HELPER_SCRIPT)
            if not ok:
                self.set_status(f"❌ Couldn't log in to {target} with your SSH key: {err}")
                return
            with self.suspend():
                print(f"\n>>> Removing backupmanager's SSH hardening on {target}")
                print(f"    (enter {h['user']}'s sudo password on {h['host']} if asked)\n")
                self._remote_sudo(h, f"{helper} remove", out)
            q = shlex.quote
            _, text = self._remote_run_batch(h, f"cat {q(out)}; rm -f {q(out)} {q(helper)}")
            st = parse_harden_status(text)
            if st["removed"].startswith("yes"):
                for x in self.state.get("ssh_hosts", []):
                    if (x["user"], x["host"], str(x["port"])) == (h["user"], h["host"], str(h["port"])):
                        x.pop("hardening", None)
                save_state(self.state)
                self.refresh_ssh_page()
                self.set_status(f"🔓 Removed SSH hardening on {target} (its old settings file is kept as a backup).")
            elif st["removed"]:
                self.set_status(f"Nothing to undo on {target}: {st['removed']}")
            else:
                self.set_status(f"❌ Couldn't undo on {target}: {(st['errors'] or [text.strip()[-120:]])[0]}")

        self._confirm("🔓 Undo SSH hardening?",
                      f"Removes the backupmanager settings file on [bold]{target}[/bold] and reloads sshd, going back "
                      "to the host's own SSH settings (password login may be allowed again).",
                      "Undo Hardening", go, variant="warning")

    # Buttons that run external tools re-scan their utility's dependencies first, so a
    # "Skip for now" earlier can't lead to a crash or a half-applied change later.
    ACTION_DEPS: dict[str, str] = {
        "btn-rclone-config": "view-remotes",
        "btn-add-mount": "view-mounts",
        "btn-edit-mount": "view-mounts",
        "btn-start-mount": "view-mounts",
        "btn-add-sync": "view-syncs",
        "btn-edit-sync": "view-syncs",
        "btn-audit-sync": "view-syncs",
        "btn-sync-now": "view-syncs",
        "btn-bisync-resync": "view-syncs",
        "btn-restart-sync": "view-syncs",
        "btn-sync-markers": "view-syncs",
        "btn-sync-checkmarkers": "view-syncs",
        "btn-sync-lost": "view-syncs",
        "btn-remote-mount": "view-mounts",
        "btn-remote-sync": "view-syncs",
        "btn-save-settings": "view-settings",
        "btn-add-restic": "view-restic",
        "btn-edit-restic": "view-restic",
        "btn-run-restic": "view-restic",
        "btn-sync-wipe": "view-syncs",
        "btn-snap-restic": "view-restic",
        "btn-prune-restic": "view-restic",
        "btn-restic-key": "view-restic",
        "btn-toggle-restic-timer": "view-restic",
        "btn-zfs-create": "view-zfs",
        "btn-zfs-edit": "view-zfs",
        "btn-zfs-tune-sql": "view-zfs",
        "btn-zfs-pstatus": "view-zfs",
        "btn-zfs-pexport": "view-zfs",
        "btn-zfs-pimport": "view-zfs",
        "btn-zfs-unlock": "view-zfs",
        "btn-zfs-newpool": "view-zfs",
        "btn-btrfs-create": "view-btrfs",
        "btn-btrfs-newfs": "view-btrfs",
        "btn-btrfs-edit": "view-btrfs",
        "btn-btrfs-tune-sql": "view-btrfs",
    }

    # Pages whose buttons stay as they are (controls you use constantly, or very few buttons).
    COMPACT_SKIP = {"view-notify", "view-home", "view-logs", "view-settings", "view-health", "view-perms", "view-osalerts",
                    "view-syscheck", "view-updates"}
    COMPACT_MIN = 3      # pages with at least this many toolbar buttons get an Actions menu
    COMPACT_PIN = 0      # buttons kept on the page next to ≡ Actions — none: pages are for monitoring
    COMPACT_PINNED: dict[str, list[str]] = {}

    def _compact_toolbars(self) -> None:
        """Keep each busy page tidy: a ≡ Actions… button opens a grouped menu with the less-used buttons.
        (Pages that aren't built yet were tidied when they were made — see LazyPane.)"""
        self.__dict__.setdefault("action_menus", {})
        try:
            base = self.screen_stack[0]
        except Exception:
            return
        for pane in base.query(".view-pane"):
            if getattr(pane, "built", True):
                self._compact_pane(pane)

    def _compact_pane(self, pane, unmounted: list | None = None) -> None:
        """Tidy one page's toolbars. unmounted: the page's widgets before they're mounted (a LazyPane)."""
        menus = self.__dict__.setdefault("action_menus", {})
        done = self.__dict__.setdefault("_compacted", set())
        pid = pane.id or ""
        if pid in self.COMPACT_SKIP or pid in done:
            return
        if unmounted is not None:
            every = walk_unmounted(unmounted)
            kids = _pending_kids
            hidden = lambda c: not c.display or c.has_class("hidden")      # (styles aren't applied yet)
        else:
            every = list(pane.query("*"))
            kids = lambda w: list(w.children)
            hidden = lambda c: not c.display
        rows = [w for w in every if isinstance(w, Horizontal) and w.has_class("toolbar")]
        btns = [c for r in rows for c in kids(r) if isinstance(c, Button) and c.id and not hidden(c)]
        done.add(pid)
        if len(btns) < self.COMPACT_MIN:
            return
        pinned: list[Button] = []
        if pid in self.COMPACT_PINNED:
            pinned = [b for want in self.COMPACT_PINNED[pid] for b in btns if b.id == want]
        else:
            for want in ("add", "run"):
                b = next((x for x in btns if action_group(str(x.label)) == want and x not in pinned), None)
                if b is not None and len(pinned) < self.COMPACT_PIN:
                    pinned.append(b)
        moved = [b for b in btns if b not in pinned]
        for b in moved:
            b.display = False
        menus[pid] = [b.id for b in moved]
        first_row = next(r for r in rows if any(c in btns for c in kids(r)))
        act = Button(f"≡ Actions ({len(moved)})…", variant="primary", id=f"btn-actions-{pid}")
        hint = Label("[dim]or select a row and press Enter for its actions[/dim]", classes="inline-chk") \
            if any(isinstance(w, DataTable) for w in every) else None
        first_btn = next((c for c in kids(first_row) if c in btns), None)
        if unmounted is not None:
            lst = first_row._pending_children
            i = lst.index(first_btn) if first_btn is not None else len(lst)
            lst[i:i] = [act] + ([hint] if hint else [])
            index = self.__dict__.setdefault("_lazy_index", {})
            index[act.id] = (act, pane)
        else:
            if first_btn is not None:
                first_row.mount(act, before=first_btn)
            else:
                first_row.mount(act)
            if hint:
                first_row.mount(hint, after=act)
        for r in rows:
            if r is not first_row and kids(r) and all(isinstance(c, Button) and hidden(c) for c in kids(r)):
                r.display = False   # nothing left in this row

    def _restic_running_now(self) -> list[tuple[str, dict | None, dict | None]]:
        """(label, in-app run, systemd unit) for every restic job backing up right now."""
        out: list[tuple[str, dict | None, dict | None]] = []
        keys = set()
        for r in getattr(self, "_running_jobs", []):
            if r.get("job_key") and r.get("proc") is not None and r["proc"].returncode is None:
                out.append((r["title"], r, None))
                keys.add(r["job_key"])
        for u in running_backup_units(self.state):
            if u["kind"] in ("restic", "restic (root)"):
                out.append((f"{u['label']} — started by its timer", None, u))
        return out

    def _restic_show_progress(self) -> None:
        """Open the full progress window (with Cancel) for a running backup — also one its timer started."""
        running = self._restic_running_now()
        if not running:
            self.set_status("No restic backup is running right now.")
            return

        def open_one(i: int) -> None:
            _label, run, unit = running[i]
            if run is not None:
                if not run["modal"].is_attached:
                    self.action_show_progress_for(run)
            else:
                self._watch_unit(unit)

        if len(running) == 1:
            open_one(0)
            return
        self.push_screen(ActionMenuModal([(lbl, str(i)) for i, (lbl, _r, _u) in enumerate(running)], None,
                                         "📈 Which running backup?"),
                         lambda v: open_one(int(v)) if v is not None else None)

    def _pick_restic_jobs_to_run(self) -> None:
        """Backup Now: tick one or more restic jobs (yours and plans imported from Backrest) or run them all."""
        rj = self.state.get("restic_jobs", [])
        bj = self.state.get("backrest_jobs", [])
        items = [(f"{j['name']}  —  {sources_display(j)} → {_no_login(j['repo'])}"[:110], f"r:{i}") for i, j in enumerate(rj)]
        items += [(f"{j['name']} ⟵ Backrest  —  {', '.join(j.get('paths', []))} → {_no_login(j['uri'])}"[:110], f"b:{i}")
                  for i, j in enumerate(bj)]
        if not items:
            self.set_status("There are no restic jobs yet — add one from ≡ Actions.")
            return
        pre: set[str] = set()
        try:
            row = self.query_one("#restic-table", DataTable).cursor_row
            if row is not None and 0 <= row < len(items):
                pre.add(items[row][1])
        except Exception:
            pass

        def chosen(keys: list[str] | None) -> None:
            if not keys:
                return
            if not shutil.which("restic"):
                self.check_utility_dependencies("view-restic", silent_if_ok=False)
                return
            if any(k.startswith("b:") for k in keys) and not self._prime_sudo():
                return
            self._run_restic_queue([(rj[int(k[2:])] if k[0] == "r" else bj[int(k[2:])], k[0]) for k in keys])

        self.push_screen(JobChecklistModal("💾 Back up now — which jobs?", items, pre), chosen)

    def _queue_run(self, title: str, job_key: str) -> dict:
        """The run a queue just waited for — looked up by its name: the newest one can be another task's."""
        return next((r for r in reversed(getattr(self, "_running_jobs", [])) if r.get("title") == title and
                     r.get("job_key") == job_key), {})

    def _queue_close(self, run: dict) -> None:
        """Close a finished run's window — only when it's the one in front: dismiss() closes whatever is on top, which can be
        another queue's window, its question, or a form somebody is typing in."""
        m = run.get("modal")
        if m is not None and m is self.screen:
            m.dismiss(None)

    # (not exclusive: a second "back up now" cancelled the first queue, and its other jobs never ran, unsaid. Two on one
    # repository: the second one asks — _run_backup_with_progress)
    @work(group="restic-queue")
    async def _run_restic_queue(self, queue: list[tuple[dict, str]]) -> None:
        results: list[str] = []
        for n, (job, kind) in enumerate(queue, 1):
            prefix = f"[{n}/{len(queue)}] " if len(queue) > 1 else ""
            if kind == "r":
                script = SCRIPTS_DIR / f"restic-backup-{job['name']}.sh"
                if not script.exists():
                    ok_g, msg_g = generate_restic_backup_files(job, self.state)
                    if not ok_g:      # (r2-app-b-8: a full disk — said, and the next job in the queue still runs)
                        results.append(f"❌ {job['name']} — not run: {msg_g}")
                        self._result(f"{prefix}💾 Restic backup — {job['name']}", False, f"Not run: {msg_g}")
                        continue
                title, key = f"{prefix}💾 Restic backup — {job['name']}", f"restic:{job['name']}"
                rc, _o = await self._run_backup_with_progress(title, [str(script)], {**os.environ, "REPO_INDEX": "1", "BM_MANUAL": "1"},
                                                              RESTIC_LOGS_DIR, job["name"], restic=True,
                                                              job_key=key)
            else:
                script = str(ROOT_LIB_DIR / f"{br_unit_base(job)}.sh")
                title, key = f"{prefix}💾 Backing up {job['plan_id']} (from Backrest)", f"br:{job['name']}"
                rc, _o = await self._run_backup_with_progress(
                    title, ["sudo", "-n", "env", "RESTIC_PROGRESS_FPS=0.5", "BM_MANUAL=1", script], dict(os.environ), BR_LOG_DIR,
                    br_unit_base(job), True, job_key=key)
            run = self._queue_run(title, key)
            cancelled = rc == 130      # (never from the list of runs: an older, cancelled one of the same name may be in it)
            name = job.get("plan_id") or job["name"]
            results.append(("⏹ " if cancelled else "✅ " if rc in (0, 3) else "❌ ") + name +
                           ("" if rc in (0, 3) or cancelled else f" (exit {rc})"))
            if cancelled:
                results += [f"⏭ {(j.get('plan_id') or j['name'])} — skipped" for j, _k in queue[n:]]
                break
            # close a finished window before the next job's opens (failed ones stay so you can read them)
            if n < len(queue) and rc in (0, 3):
                self._queue_close(run)
        self.refresh_all()
        if len(queue) > 1:
            self.set_status(f"💾 Done: {sum(1 for r in results if r.startswith('✅'))} of {len(queue)} job(s) backed up.")
            self._show_text("💾 Backup results", "\n".join(results))

    def _pick_restic_job_to_edit(self) -> None:
        """✏️ Edit Jobs…: choose the job from a list, then open its editor."""
        rj = self.state.get("restic_jobs", [])
        bj = self.state.get("backrest_jobs", [])
        items = [(f"{j['name']}  —  {sources_display(j)} → {_no_login(j['repo'])}"[:110], str(i)) for i, j in enumerate(rj)]
        items += [(f"{j['name']} ⟵ Backrest  —  {', '.join(j.get('paths', []))} → {_no_login(j['uri'])}"[:110], str(len(rj) + i))
                  for i, j in enumerate(bj)]
        if not items:
            self.set_status("There are no restic jobs yet — add one from ≡ Actions.")
            return

        def chosen(v: str | None) -> None:
            if v is None:
                return
            try:
                self.query_one("#restic-table", DataTable).move_cursor(row=int(v))
            except Exception:
                return
            self._edit_picked = True
            b = self.query_one("#btn-edit-restic", Button)
            b.post_message(Button.Pressed(b))

        self.push_screen(ActionMenuModal(items, None, "✏️ Which job do you want to edit?"), chosen)

    # Actions that work on "the selected row" ask which row first when chosen from ≡ Actions (from a row's own
    # Enter pop-out the row is already chosen). Only on pages with a single table, so the right list is used.
    ROW_PICK_SKIP = {"btn-fh-trash", "btn-trash-files",
                     "btn-ff-stop", "btn-ex-stop", "btn-up-start", "btn-up-web", "btn-hub-find",   # whole-page actions
                     "btn-edit-restic", "btn-run-restic", "btn-restic-progress", "btn-borg-run", "btn-kopia-run",
                     "btn-tar-run", "btn-borg-progress", "btn-kopia-progress", "btn-tar-progress"}
    ROW_PICK_RE = re.compile(r"selected|\bjob\b|remove|delete|edit|toggle|timer|snapshots|restore|prune|run now|"
                             r"backup now|start|stop|details|status|last log|last run|destinations|password|\bkey\b|"
                             r"\bmount\b|unmount|rename|test|enable|disable|show config|routing|wipe|forget|"
                             r"connect|deploy|harden|manage|view script|pre-backup|repository check|retention preview|limits|drill|unlock|repair|this computer's rclone|real paths", re.I)
    # Whole-page actions whose label sounds like a row action ("restore", "connect", "password"…): they stay in
    # ≡ Actions and are left out of a row's own menu. (btn-trash-open-* — ↩ Bring Back a Removed Job — counts too.)
    PAGE_WIDE = {"btn-cfgbak-prune", "btn-cfgbak-kit", "btn-fw-restore", "btn-fs-restore", "btn-nfs-info",
                 "btn-smb-info", "btn-smb-pass", "btn-rec-costs", "btn-rec-forecast", "btn-rec-passwords",
                 "btn-sshc-other", "btn-sshc-deploy", "btn-zfs-unlock", "btn-zfs-newpool", "btn-btrfs-newfs",
                 "btn-fw-ufw-del", "btn-fw-ipt-del"}      # (these two read the rules and offer a pick themselves)

    def _page_wide(self, bid: str) -> bool:
        return bid in self.PAGE_WIDE or bid.startswith(("btn-trash-open-", "btn-disk-"))

    ROW_PICK_NOT_RE = re.compile(r"\ball\b|refresh|scan|find|install|\badd\b|\bnew\b|create|import|check now|"
                                 r"missing|update|setup|set up|browse", re.I)

    # Pages with two tables: each table's own row menu, (label, button) — the buttons act on THAT table's selected row.
    TABLE_ACTIONS: dict[str, list[tuple[str, str]]] = {
        "zfs-pools-table": [("🩺 Status of this pool", "btn-zfs-pstatus"),
                            ("🧹 Remove this pool from this computer…", "btn-zfs-pexport")],
        "zfs-datasets-table": [("✏️ Edit properties / mountpoint / tune…", "btn-zfs-edit"),
                               ("🗄 SQL OLTP tuning preset", "btn-zfs-tune-sql")],
        # (their row menus are hand-made now — module_row_menus wins — but these keep the per-row buttons out of ≡ Actions)
        "btrfs-fs-table": [],
        "btrfs-subvols-table": [("✏️ Edit properties / mountpoint / tune…", "btn-btrfs-edit"),
                                ("🗄 SQL OLTP tuning preset", "btn-btrfs-tune-sql")],
        "zsnap-table": [("⏪ Roll back to this snapshot…", "btn-zsnap-rollback"),
                        ("🧬 Clone it to a new dataset…", "btn-zsnap-clone"),
                        ("📤 Send it to a file / remote…", "btn-zsnap-send"),
                        ("- Delete this snapshot…", "btn-zsnap-destroy")],
        "bsnap-table": [("📂 Restore it as a writable copy…", "btn-bsnap-copy"),
                        ("📤 Send it to a file / remote…", "btn-bsnap-send"),
                        ("- Delete this snapshot…", "btn-bsnap-destroy")],
        "zsched-table": [("✏️ Edit this schedule…", "btn-zsched-edit"), ("▶ Run it now", "btn-zsched-run"),
                         ("🧹 Prune its old snapshots now", "btn-zsched-prune"),
                         ("- Remove this schedule…", "btn-zsched-del")],
        "bsched-table": [("✏️ Edit this schedule…", "btn-bsched-edit"), ("▶ Run it now", "btn-bsched-run"),
                         ("🧹 Prune its old snapshots now", "btn-bsched-prune"),
                         ("- Remove this schedule…", "btn-bsched-del")],
        "cz-locs-table": [("💽 Launch Clonezilla on this location", "btn-cz-launch"),
                          ("- Remove this location", "btn-cz-del-loc")],
        "cz-images-table": [],
        "wg-table": [("▶ Bring it up", "btn-wg-up"), ("⏹ Take it down", "btn-wg-down"),
                     ("⏯ Start at boot on / off", "btn-wg-boot"), ("📊 Status", "btn-wg-status"),
                     ("📄 Show its config", "btn-wg-show"), ("➕ Add a device to it…", "btn-wg-peer"),
                     ("📦 Deploy it to hosts…", "btn-wg-deploy"), ("🧭 Routing…", "btn-wg-routing"),
                     ("⚙ Connection settings (MTU, server address, keep-alive)…", "btn-wg-settings"),
                     ("🛠 Take over its management…", "btn-wg-takeover"), ("🗑 Remove this tunnel…", "btn-wg-del")],
        "wg-peers-table": [("🗑 Remove this device…", "btn-wg-delpeer")],
    }
    # long row menus: these groups open as sub-menus (see _open_actions_menu)
    ROW_SUBMENUS = {"change": "⚙ Settings ›", "maint": "🛠 Upkeep & repository ›", "more": "… More ›"}
    # per-item buttons whose label doesn't sound like one (their row's hand-written menu has them)
    ROW_ONLY = {"btn-ssh-open", "btn-ssh-mkremote", "btn-ssh-resetup"}
    # tables whose row menu is listed by hand in _custom_row_items
    CUSTOM_ROW_TABLES = {"active-jobs-table", "cfgbak-archives-table", "cfgbak-sched-table", "cfgbak-files-table",
                         "remotes-table", "syncs-table"}

    def _table_has_own_menu(self, table_id: str) -> bool:
        return (table_id == "restic-table" or table_id in self.TABLE_ACTIONS or table_id in self.CUSTOM_ROW_TABLES or
                table_id in getattr(self, "module_row_menus", {}))

    def _custom_row_items(self, table_id: str) -> list[tuple[str, str]] | None:
        """A sync job's own menu: only what makes sense for that job (None = use the generic filter)."""
        prov = getattr(self, "module_row_menus", {}).get(table_id)
        if prov:   # a module's table: provider gives (label, callable)
            items = prov() or []
            self._row_fns = [fn for _l, fn in items]
            return [(lbl, f"__fn:{i}") for i, (lbl, _fn) in enumerate(items)]
        if table_id in self.TABLE_ACTIONS:
            base = self.screen_stack[0]
            out = []
            for lbl, bid in self.TABLE_ACTIONS[table_id]:
                try:
                    if not base.query_one(f"#{bid}", Button).disabled:
                        out.append((lbl, bid))
                except Exception:
                    pass
            return out
        if table_id == "active-jobs-table":
            return [("⏹ Safely stop this sync (SIGINT)", "btn-stop-active-job")]
        if table_id == "cfgbak-archives-table":
            return [("♻️ Restore this backup…", "btn-cfgbak-restore"), ("🗑 Delete this backup…", "btn-cfgbak-delete")]
        if table_id == "cfgbak-sched-table":
            return [("▶ Run this schedule now", "btn-cfgbak-sched-run"), ("✏️ Edit this schedule…", "btn-cfgbak-sched-edit"),
                    ("📜 Its last run", "btn-cfgbak-sched-log"), ("🧹 Prune its old backups now…", "btn-cfgbak-sched-prune"),
                    ("🛡 Also back up / sync its archives…", "btn-cfgbak-sched-protect"),
                    ("- Remove this schedule", "btn-cfgbak-sched-del")]
        if table_id == "cfgbak-files-table":
            return []
        if table_id == "remotes-table":
            if not self._rclone_selected_name():
                return []
            return [("📂 Browse it (look at its folders and files)", "btn-remote-browse"),
                    ("✏️ Edit this remote's settings", "__rc:edit"), ("🧪 Test it (list what's at its top level)", "__rc:test"),
                    ("🔄 Reconnect / refresh login", "__rc:reconnect"), ("🏷 Rename it (updates your jobs)", "__rc:rename"),
                    ("📑 Copy it", "__rc:copy"), ("🗂️ Mount it…", "btn-remote-mount"), ("🔁 Sync it…", "btn-remote-sync"),
                    ("🔎 Find backups on it…", "btn-remote-find-backups"),
                    ("🔐 Add an encrypted folder on it…", "btn-remote-crypt"),
                    ("🖥 Open the classic 'rclone config' in the terminal", "__rc:classic"),
                    ("- Remove this remote", "btn-del-remote")]
        if table_id != "syncs-table":
            return None
        job = self._selected_sync_job(quiet=True)
        if not job:
            return []
        gone = sync_emptied(job) if job.get("mode") == "bisync" else 0
        hold = sync_hold(job)
        if hold:
            held = [((f"🗑 Approve the {hold['n']} held deletions in Path 2 (typed confirm)…" if hold["kind"] == "deletes"
                      else "🔀 Files differ on the two sides (a two-way baseline) — check, then approve (newer copy kept)…"
                      if hold["kind"] == "join"
                      else "⚡ Files differ after a power cut — check them, then approve to sync on…"
                      if hold["kind"] == "cutoff"
                      else "✏️ Every file changed on one side — check, then approve copying it across…"
                      if hold["kind"] == "allchanged"
                      else f"🕰 One side looks like an older copy ({hold['older']} files went back in time) — check, then approve using it…"
                      if hold["kind"] == "manychanged" and hold.get("older")
                      else f"✏️ {hold.get('changed', 'Many')} files changed or deleted on one side (ransomware?) — check, "
                      "then approve copying it across…" if hold["kind"] == "manychanged"
                      else f"✏️ {hold.get('changed', 'Most')} files of this mirror changed at once (ransomware?) — check, then approve replacing them…"
                      if hold["kind"] == "mirrorchanged"
                      else "🗑 Many files were deleted on one side — approve copying that across once…"),
                     "__sync:hold-apply")]
            if hold["kind"] == "toomany":
                held.append(("↩ Bring the deleted files back from the other side", "__sync:emptied-back"))
            if hold["kind"] == "manychanged":
                held.append(("↩ Not what I want — bring the newer files back from the other side…" if hold.get("older") else
                             "↩ Not me (ransomware?) — bring the files back from the other side…", "__sync:many-back"))
            gone_items = held
        else:
            gone_items = []
        # (bringing them back first: it's what loses nothing)
        held = ([(f"↩ Everything in Path {gone} was deleted — bring the files back from the other side",
                  "__sync:emptied-back"),
                 (f"🗑 Everything in Path {gone} was deleted — delete it on the other side too "
                  f"(kept there {sync_keep_days(job) or 1} day(s))…", "__sync:emptied-apply")] if gone else [])
        items = gone_items + held + [("▶ Sync this job now", "btn-sync-now"), ("✏️ Edit this job", "btn-edit-sync"),
                 (("▶ Resume it (its watcher / schedule comes back)" if job.get("paused") else
                   "⏸ Pause it (keeps everything — runs only when you start it)"), "__sync:pause")]
        if job.get("trigger") == "realtime":
            items.append(("🔄 Restart its real-time service", "btn-restart-sync"))
        if job.get("mode") == "bisync":
            items.append(("♻️ Rebuild the two-way baseline…", "btn-bisync-resync"))
            items.append(("🗂 Kept copies — what it didn't throw away (and cleaning old ones)…", "__sync:kept"))
        items += [("🔍 What can it read and write? (permissions check)", "__sync:access"),
                  ("🧷 Its .sync markers (see, check, put back)…", "btn-sync-jobmarkers"),
                  ("🧷 Create this job's missing .sync markers", "btn-sync-markers"),
                  ("📜 View its script", "btn-sync-viewscript"),
                  ("🗑 Remove this job", "btn-del-sync")]
        if any(is_remote_location(d) for d in [job["source"]] + sync_dests(job)):
            items.append(("🧨 Remove this job & wipe its remote copy…", "btn-sync-wipe"))
        return items

    # labels in a job's own menu (Enter on a row)
    ROW_LABELS = {"btn-run-restic": "▶ Back up this job now", "btn-edit-restic": "✏️ Edit this job",
                  "btn-del-restic": "🗑 Remove this job", "del": "🗑 Remove this job",
                  "run": "▶ Back up this job now", "edit": "✏️ Edit this job",
                  "btn-toggle-restic-timer": "⏯ Pause / resume its schedule (the job stays)",
                  "timer": "⏯ Pause / resume its schedule (the job stays)"}
    ROW_ALWAYS = {"btn-borg-list", "btn-kopia-list", "btn-tar-list"}

    def _is_row_action(self, b: Button, label: str) -> bool:
        if b.id in self.ROW_PICK_SKIP or b.id in self.ROW_ALWAYS:
            return True
        return bool(self.ROW_PICK_RE.search(label)) and not self.ROW_PICK_NOT_RE.search(label)

    def _row_direct_action(self, bid: str) -> bool:
        """From a job's own menu, Back up / Edit act on that job instead of asking which one."""
        if bid == "btn-run-restic":
            if not shutil.which("restic"):
                self.check_utility_dependencies("view-restic", silent_if_ok=False)
                return True
            brj = self._restic_row_backrest_job()
            if brj is not None:
                if self._prime_sudo():
                    self._run_restic_queue([(brj, "b")])
                return True
            job = self._table_row("restic-table", self.state.get("restic_jobs", []))
            if job:
                self._run_restic_queue([(job, "r")])
            return True
        if bid == "btn-edit-restic":
            self._edit_picked = True
            return False
        m = re.match(r"^btn-(borg|kopia|tar)-run$", bid)
        if m:
            job = self._table_row(f"{m.group(1)}-table", self._engine_jobs(m.group(1)))
            if job:
                self._run_engine_queue(m.group(1), [job])
            return True
        return False

    def _needs_row_pick(self, pid: str, b: Button) -> bool:
        if b.id in self.ROW_PICK_SKIP or (b.id or "").startswith("btn-disk-") or self._page_wide(b.id or ""):
            return False      # (disk buttons ask for themselves; a whole-page action never asks for a row)
        try:
            tables = list(self.screen_stack[0].query_one(f"#{pid}").query(DataTable))
        except Exception:
            return False
        if len(tables) != 1 or tables[0].row_count < 2:
            return False
        label = re.sub(r"\s+", " ", str(b.label))
        return bool(self.ROW_PICK_RE.search(label)) and not self.ROW_PICK_NOT_RE.search(label)

    def _pick_row_then_press(self, pid: str, b: Button) -> None:
        t = self.screen_stack[0].query_one(f"#{pid}").query_one(DataTable)

        def names() -> list[str]:
            """Each row by its first cell with a letter in it (before that: a ✅ / ⚠️, which can change, or its number in the list),
            and by the whole row where several have the same one (a tunnel's devices)."""
            rows = [[str(c) for c in t.get_row_at(i)] for i in range(t.row_count)]
            short = [next((c for c in r if re.search(r"[^\W\d_]", c)), "") for r in rows]
            return [n if n and short.count(n) == 1 else " · ".join(r) for n, r in zip(short, rows)]
        before = names()
        items = []
        for i in range(t.row_count):
            try:
                cells = [re.sub(r"\s+", " ", str(c)).strip() for c in t.get_row_at(i)]
            except Exception:
                continue
            text = "  —  ".join(c for c in cells[:3] if c)
            items.append((text[:110] or f"Row {i + 1}", str(i)))
        label = re.sub(r"\s+", " ", str(b.label)).strip().rstrip("…")

        def picked(v: str | None) -> None:
            if v is None:
                return
            # (the list can change under the open menu: the row that was picked is looked up by its name)
            want, now = before[int(v)], names()
            at = int(v) if now[int(v):int(v) + 1] == [want] else now.index(want) if now.count(want) == 1 else None
            if at is None:
                self._result("≡ Menu", False, f"The list changed while this menu was open, so nothing was done. Pick {want} again.")
                return
            t.move_cursor(row=at)
            b.post_message(Button.Pressed(b))

        self.push_screen(ActionMenuModal(items, None, f"{label} — which one?"), picked)

    def _open_actions_menu(self, pid: str, title: str = "", extra: list[tuple[str, str]] | None = None,
                           row_text: str = "", table_id: str = "") -> None:
        ids = getattr(self, "action_menus", {}).get(pid, [])
        items = []
        base = self.screen_stack[0]
        from_row = bool(title)
        custom = self._custom_row_items(table_id) if from_row else None
        if custom is not None:   # a page whose job menus are listed by hand (sync jobs)
            ids = []
            items = [("", lbl, bid) for lbl, bid in custom]
        br_row = from_row and pid == "view-restic" and self._restic_row_backrest_job() is not None
        # ≡ Actions lists what works on the whole page; what works on one item is in that row's own menu (Enter).
        # (A page with several tables: only once each of them has its own row menu, so nothing acts on the wrong one.)
        try:
            tables = list(base.query_one(f"#{pid}").query(DataTable))
        except Exception:
            tables = []
        one_table = len(tables) == 1 or (len(tables) > 1 and all(self._table_has_own_menu(t.id or "")
                                                                  for t in tables))
        page_only = not from_row and one_table
        row_only = 0
        in_rows = set()           # buttons a table of this page lists in its own row menu: not page-wide
        if page_only:
            for tb in tables:
                in_rows |= {b for _l, b in self.TABLE_ACTIONS.get(tb.id or "", [])}
            in_rows |= self.ROW_ONLY
        for bid in ids:
            try:
                b = base.query_one(f"#{bid}", Button)
            except Exception:
                continue
            if b.disabled or bid.endswith("-presteps"):   # pre-backup steps live in the add / edit forms
                continue
            label = re.sub(r"\s+", " ", str(b.label)).strip()
            if page_only and not self._page_wide(bid) and bid not in self.ROW_PICK_SKIP and \
                    bid not in self.ROW_ALWAYS and (self._is_row_action(b, label) or bid in in_rows):
                row_only += 1
                continue
            if from_row:   # a job's own menu: only what applies to that job
                if not self._is_row_action(b, label) or self._page_wide(bid):
                    continue
                if br_row and self.RESTIC_TO_BACKREST.get(bid, None) == "":
                    continue
                if not br_row and bid in ("btn-restic-userconf", "btn-restic-brreal"):
                    continue
                label = self.ROW_LABELS.get(bid.split("-")[-1] if bid.startswith(("btn-borg", "btn-kopia", "btn-tar"))
                                            else bid, label)
            items.append((action_group(label), label, bid))
        order = [k for k, _h in ACTION_GROUPS]
        if custom is None:
            items.sort(key=lambda it: order.index(it[0]))
        made = self._row_job(table_id) if from_row else None
        if made:
            items.append(("", "📄 What this made — its files & how to run it by hand", "__made"))
            if made[0] in ("restic", "borg", "kopia", "tar", "backrest"):
                items.append(("", "✏️ Rename this job…", "__rename"))
            if made[0] in JOB_EXPORT_KINDS:
                items.append(("", "📤 Copy this job to another computer…", "__copy"))
            if (made[0] == "restic" and len(restic_repos(made[1])) > 1) or \
                    (made[0] == "backrest" and made[1].get("merged_plans")):
                items.append(("", "✂️ Split a destination off into its own job…", "__split"))
            if made[0] in ("restic", "borg", "kopia", "backrest"):
                items.append(("", "🔍 What changed between two backups…", "__diff"))
            if made[0] in ("borg", "kopia"):     # restic / Backrest: 🔑 Password & Keys… (above) does it
                items.append(("", "🔑 Password & keys…", "__pw"))
            if made[0] in ("restic", "borg", "kopia", "tar"):     # (only while there is one)
                if n := len({*skipped_folders(*made), *emptied_folders(*made)}):
                    items.append(("run", f"📂 Skipped folders ({n})…" if skipped_folders(*made) else f"📂 Skipped folders: empty ({n})…", "__skipped"))
                if held_backups(made[1], made[0]):
                    items.append(("run", "🔓 Release the backup set aside (many files were gone)…", "__release"))
        # 🧩 what add-ons add to this menu (the page's ≡ Actions, or this row's menu)
        addon_items = self._addon_entries(self._addon_where(pid, from_row, table_id)) if LOCAL_PLUGINS else []
        if row_only:
            self.set_status("Tip: what you can do with one item is in its own menu — select its row and press Enter.")
        if not items and not addon_items and not (from_row and extra):
            self.set_status("No more actions on this page." + (" For one item: select its row and press Enter."
                                                               if row_only else ""))
            return
        anchor = None
        if not title:  # from the ≡ Actions button: drop down under it; from a row: a centred window
            try:
                ab = base.query_one(f"#btn-actions-{pid}", Button)
                r = ab.region
                anchor = (max(0, r.x), r.y + r.height)
            except Exception:
                pass

        # A long row menu (a backup job has ~25 entries): what you do most stays at the top (run, look, remove);
        # settings, upkeep and the rest open as sub-menus.
        subs: dict[str, list[tuple[str, str]]] = {}
        if from_row and custom is None and len(items) > 12:
            regroup = {"__made": "more", "__copy": "more", "__rename": "change", "__split": "change",
                       "__pw": "change", "__diff": "view"}
            items = [(regroup.get(bid, g), lbl, bid) for g, lbl, bid in items]
            # getting files back is a main action (not upkeep); markers and drills are occasional
            items = [("run" if re.search(r"\brestore\b", lbl, re.I) and not re.search(r"drill|deleted", lbl, re.I)
                      else "more" if re.search(r"markers", lbl, re.I) else
                      "maint" if re.search(r"\bdrill\b|\bunlock\b|repository check", lbl, re.I) else
                      "change" if re.search(r"limits", lbl, re.I) else
                      "view" if lbl.startswith("✏️ Edit this job") else g, lbl, bid) for g, lbl, bid in items]
            for g, lbl, bid in items:
                if g in self.ROW_SUBMENUS:
                    subs.setdefault(g, []).append((lbl, bid))
            subs = {g: v for g, v in subs.items() if len(v) > 1}
            top = [it for it in items if it[0] not in subs]
            rank = ["run", "view", "add", "", *self.ROW_SUBMENUS, "remove"]
            top += [(g, self.ROW_SUBMENUS[g], f"__grp:{g}") for g in self.ROW_SUBMENUS if g in subs]
            items = sorted(top, key=lambda it: rank.index(it[0]) if it[0] in rank else len(rank))
        items = items + [("", lbl, f"__addon:{i}") for i, (lbl, _f) in enumerate(addon_items)]

        def chosen(bid: str | None) -> None:
            nonlocal made
            if not bid:
                return
            if made:      # (a save that ended meanwhile put a new object in the list: the old one was renamed, split…)
                now = current_job(self.state, made[0], made[1])
                if now is None:
                    self._result("≡ Menu", False, "That job isn't there any more, so nothing was done.")
                    return
                made = (made[0], now)
            if bid.startswith("__addon:"):
                fns = [f for _l, f in addon_items]      # (this menu's own — never another menu's)
                i = int(bid[8:])
                if 0 <= i < len(fns):
                    fns[i]()
                return
            if bid.startswith("__grp:"):
                g = bid[6:]
                self.push_screen(ActionMenuModal(subs.get(g, []), None,
                                                 f"{title} › {self.ROW_SUBMENUS.get(g, '').rstrip(' ›')}"), same_row)
                return
            if bid == "__copyrow__":
                self._copy_text_with_feedback(row_text, "selected table row")
                return
            if bid == "__made" and made:
                self._show_made(*made)
                return
            if bid == "__rename" and made:
                self._rename_job(*made)
                return
            if bid == "__split" and made:
                self._split_job(*made)
                return
            if bid == "__copy" and made:
                self._job_export(*made)
                return
            if bid == "__diff" and made:
                self._diff_backups(*made)
                return
            if bid == "__pw" and made:
                if made[0] == "borg":
                    self._menu_fns(f"🔑 {made[1]['name']}: password & key", [
                        ("🔑 Change the password…", lambda: self._change_repo_password(*made)),
                        ("📤 Export the repository key (keep a copy elsewhere)…", lambda: self._borg_key_export(made[1]))])
                else:
                    self._change_repo_password(*made)
                return
            if bid.startswith("__rc:"):
                self._rclone_row_action(bid[5:])
                return
            if bid == "__release":
                if made:
                    self._release_held(made[1], made[0])
                return
            if bid == "__skipped":
                if made:
                    self._skipped_folders_menu(*made)
                return
            if bid == "__sync:pause":
                self._sync_pause_toggle()
                return
            if bid == "__sync:access":
                job = self._selected_sync_job()
                if job:
                    self._access_check("sync", job)
                return
            if bid == "__sync:kept":
                job = self._selected_sync_job()
                if job:
                    self._sync_kept(job)
                return
            if bid == "__sync:hold-apply":
                job = self._selected_sync_job()
                if job:
                    self._sync_hold_apply(job)
                return
            if bid == "__sync:many-back":
                job = self._selected_sync_job()
                if job:
                    self._sync_manychanged_back(job)
                return
            if bid in ("__sync:emptied-apply", "__sync:emptied-back"):
                job = self._selected_sync_job()
                if job:
                    (self._sync_emptied_apply if bid.endswith("apply") else self._sync_emptied_back)(job)
                return
            if bid.startswith("__fn:"):
                fns = getattr(self, "_row_fns", [])
                i = int(bid[5:])
                if 0 <= i < len(fns):
                    fns[i]()
                return
            try:
                b = base.query_one(f"#{bid}", Button)
            except Exception:
                return
            if from_row and self._row_direct_action(bid):
                return
            if not from_row and self._needs_row_pick(pid, b):
                self._pick_row_then_press(pid, b)
                return
            b.post_message(Button.Pressed(b))

        opened = self._cursor_job(table_id) if from_row else None

        def same_row(bid: str | None) -> None:
            # (a save going on in the background can change the list under an open menu: it then acted on another job)
            if bid and opened is not None and self._cursor_job(table_id) != opened:
                self._result("≡ Menu", False, f"The list changed while this menu was open, so nothing was done. Pick {opened} again.")
                return
            chosen(bid)
        self.push_screen(ActionMenuModal([(lbl, bid) for _g, lbl, bid in items] + (extra or []), anchor, title), same_row)

    def _cursor_job(self, table_id: str) -> str | None:
        """The name in the cursor's row, for the tables of jobs (others: None)."""
        if table_id not in ("restic-table", "borg-table", "kopia-table", "tar-table", "syncs-table", "br-table",
                            "active-jobs-table"):      # (the last one: by its PID)
            return None
        with contextlib.suppress(Exception):
            t = self.query_one(f"#{table_id}", DataTable)
            return str(t.get_row_at(t.cursor_row)[0])
        return None

    RESTIC_TO_BACKREST = {
        "btn-run-restic": "btn-br-run", "btn-snap-restic": "btn-br-snaps", "btn-restic-restore": "btn-br-restore",
        "btn-edit-restic": "btn-br-edit", "btn-toggle-restic-timer": "btn-br-timer", "btn-del-restic": "btn-br-del",
        "btn-restic-key": "btn-br-key", "btn-prune-restic": "btn-br-prune", "btn-restic-dests": "", "btn-restic-markers": "",
        "btn-restic-presteps": "btn-br-presteps", "btn-restic-check": "btn-br-check",
        "btn-restic-retprev": "btn-br-retprev", "btn-restic-limits": "btn-br-limits", "btn-restic-drill": "btn-br-drill", "btn-restic-unlock": "btn-br-unlock", "btn-restic-repair": "btn-br-repair", "btn-restic-userconf": "btn-br-userconf",
        "btn-restic-brreal": "btn-br-realpaths",
    }

    def _restic_row_backrest_job(self) -> dict | None:
        """The migrated Backrest plan selected in the restic table (its rows come after the restic jobs)."""
        try:
            row = self.query_one("#restic-table", DataTable).cursor_row
        except Exception:
            return None
        n = len(self.state.get("restic_jobs", []))
        brj = self.state.get("backrest_jobs", [])
        if row is not None and n <= row < n + len(brj):
            return brj[row - n]
        return None

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id

        if bid and bid.startswith("btn-actions-"):
            self._open_actions_menu(bid[len("btn-actions-"):])
            return
        if bid == "btn-tasks-running":
            self.action_show_progress()
            return
        if bid == "btn-fav-toggle":
            self.action_toggle_fav_page()
            return
        if bid and self._handle_addon_button(bid):
            return
        if bid and self._handle_module_button(bid):
            return
        if bid and self._handle_trash_button(bid):
            return
        if bid and self._handle_fh_button(bid):
            return
        if bid and self._handle_vm_button(bid):
            return
        if bid == "btn-sched-refresh":
            self._sched_refresh()
            return
        if bid == "btn-dh-refresh":
            self._dh_refresh()
            return
        if bid == "btn-dh-alerts":
            self._dh_alerts()
            return
        if bid == "btn-dh-forget":
            self._dh_forget_pick()
            return
        if bid in ("btn-st-start", "btn-st-share", "btn-st-web", "btn-st-refresh"):
            if bid == "btn-st-web":
                if graphical_session() and shutil.which("xdg-open"):
                    subprocess.Popen(["xdg-open", "http://127.0.0.1:8384"], stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL, start_new_session=True)
                self.set_status("Syncthing's page: http://127.0.0.1:8384 (from another computer: "
                                "ssh -L 8384:127.0.0.1:8384 this-computer)")
            else:
                {"btn-st-start": self._st_start, "btn-st-share": self._st_share,
                 "btn-st-refresh": self._st_refresh}[bid]()
            return
        if bid == "btn-rec-passwords":
            self._password_page()
            return
        if bid in ("btn-srv-rest", "btn-srv-pbs", "btn-srv-provider"):
            {"btn-srv-rest": self._srv_rest_new, "btn-srv-pbs": self._srv_pbs_menu,
             "btn-srv-provider": self._srv_provider}[bid]()
            return
        if bid in ("btn-zrep-open", "btn-brep-open", "btn-srv-zrep", "btn-srv-brep"):
            self._rep_menu("zfs" if bid in ("btn-zrep-open", "btn-srv-zrep") else "btrfs")
            return
        if bid.startswith("btn-up-") and bid != "btn-up-notify" and not self._ns_offer("uptime"):
            return
        if bid in ("btn-up-switches", "btn-up-report", "btn-up-web"):
            {"btn-up-switches": self._up_switches, "btn-up-report": self._up_report, "btn-up-web": self._up_web}[bid]()
            return
        if bid in ("btn-up-add", "btn-up-discover", "btn-up-check", "btn-up-start", "btn-up-notify"):
            if bid == "btn-up-notify":
                self._switch_to_view("view-notify")
            elif bid == "btn-up-start":
                ok, msg = install_watch_timer(self.state)
                self._result("🚦 Uptime Monitor", ok, msg)
                self._up_refresh()
            else:
                {"btn-up-add": self._up_form, "btn-up-discover": self._up_discover,
                 "btn-up-check": self._up_check_now}[bid]()
            return
        if bid in ("btn-hub-new", "btn-hub-find", "btn-hub-merge", "btn-hub-refresh"):
            if bid == "btn-hub-find":
                self._switch_to_view("view-findfile")
            else:
                {"btn-hub-new": self._hub_new, "btn-hub-merge": self._merge_all,
                 "btn-hub-refresh": self._hub_refresh}[bid]()
            return
        if bid in ("btn-dbg-toggle", "btn-dbg-report", "btn-dbg-clear"):
            if bid == "btn-dbg-toggle":
                on = debug_on()
                if on:
                    DEBUG_FLAG.unlink(missing_ok=True)
                else:
                    DEBUG_FLAG.parent.mkdir(parents=True, exist_ok=True)
                    DEBUG_FLAG.write_text(time.strftime("%Y-%m-%d %H:%M"))
                log_activity("Debug", "Debug mode " + ("off" if on else "on"))
            elif bid == "btn-dbg-report":
                self._debug_report()
            else:
                DEBUG_LOG.unlink(missing_ok=True)
            self._dbg_show()
            return
        if bid.startswith("btn-dr-"):
            if not self._ns_offer("vmlab"):
                return
            {"new": self._dr_new, "run": self._dr_run, "report": self._dr_report, "ssh": self._dr_ssh,
             "down": self._dr_down}.get(bid[len("btn-dr-"):], lambda: None)()
            return
        if bid in ("btn-sec-refresh", "btn-sec-fix"):
            self._sec_refresh() if bid == "btn-sec-refresh" else self._sec_fix_simple()
            return
        if bid == "btn-ransom-immutable":
            self._immutable_pick()
            return
        if bid in ("btn-ransom-refresh", "btn-ransom-guide"):
            if bid == "btn-ransom-guide":
                self._show_text("📖 Protecting backups from ransomware", RANSOM_GUIDE)
            else:
                self._ransom_refresh()
            return
        if bid in ("btn-ff-search", "btn-ff-stop", "btn-ex-scan", "btn-ex-stop"):
            if bid == "btn-ff-search":
                self._ff_search_ask()
            elif bid == "btn-ex-scan":
                self._ex_scan()
            else:
                ev = getattr(self, "_ff_cancel" if bid == "btn-ff-stop" else "_ex_cancel", None)
                if ev is not None:
                    ev.set()
                    self.set_status("⏹ Stopping after the current job…")
            return
        if bid == "btn-doctor-debug":
            self._debug_menu()
            return
        if bid == "btn-doctor-rewrite":
            self._doctor_rewrite_all()
            return
        if bid == "btn-doctor-mergeall":
            self._merge_all()
            return
        if bid in ("btn-doctor-run", "btn-doctor-files", "btn-doctor-crumbs"):
            {"btn-doctor-run": self._doctor_run, "btn-doctor-files": self._doctor_files,
             "btn-doctor-crumbs": self._crumb_find}[bid]()
            return
        if bid == "btn-fleet-refresh":
            self._fleet_refresh()
            return
        if bid == "btn-rec-forecast":
            self._space_window()
            return
        if bid in ("btn-rec-sheet", "btn-act-sheet"):
            self._recovery_sheet_make()
            return
        if bid == "btn-rec-kit":
            self._emergency_kit()
            return
        if bid == "btn-rec-costs":
            self._costs_show()
            return
        if bid and bid.startswith("btn-act-"):
            {"btn-act-refresh": self._act_refresh, "btn-act-filter": self._act_filter_ask,
             "btn-act-clear": self._act_clear}.get(bid, lambda: None)()
            return
        if bid in ("btn-rec-refresh", "btn-rec-rule"):
            if bid == "btn-rec-rule":
                self._show_text("📖 The 3-2-1 rule", RULE_321)
            else:
                self._rec_refresh()
            return
        if bid and bid in getattr(self, "module_buttons", {}):   # buttons on a module's page
            self.module_buttons[bid]()
            return
        if bid in ("btn-restic-sizes", "btn-borg-sizes", "btn-kopia-sizes", "btn-tar-sizes"):
            self._handle_home_running_button(bid)
            return
        if bid == "btn-run-restic":
            self._pick_restic_jobs_to_run()
            return
        if bid == "btn-restic-progress":
            self._restic_show_progress()
            return
        if bid == "btn-edit-restic" and not getattr(self, "_edit_picked", False):
            self._pick_restic_job_to_edit()
            return
        self._edit_picked = False
        if bid == "btn-restic-backrest":
            if self._ns_offer("backrestimport"):   # (the importer is an add-on)
                self._br_import_file()
            return
        if bid in self.RESTIC_TO_BACKREST:
            brj = self._restic_row_backrest_job()
            if brj is not None:
                target = self.RESTIC_TO_BACKREST[bid]
                if not target:
                    self.set_status("A plan from Backrest keeps its destinations in ✏️ Edit this job.")
                else:
                    self._handle_backrest_button(target, brj)
                return

        if bid == "btn-restic-retprev":
            job = self._table_row("restic-table", self.state.get("restic_jobs", []))
            if job:
                self._retention_preview("restic", job)
            return
        if bid == "btn-restic-brreal":   # a Backrest row is routed to btn-br-realpaths above
            self._result("Not a Backrest plan", True, "This is one of your own restic jobs — it already backs up "
                         "the real folders. This action is for plans imported from Backrest (rows marked ⟵ Backrest).")
            return
        if bid == "btn-restic-userconf":   # a Backrest row is routed to btn-br-userconf above
            job = self._table_row("restic-table", self.state.get("restic_jobs", []))
            self._result("Already using your rclone config", True,
                         f"{(job or {}).get('name', 'This job')} is one of your own restic jobs — it already uses this "
                         f"computer's rclone config ({rclone_config_path()}), so there's nothing to switch.\n\n"
                         "This action is for plans imported from Backrest (the rows marked ⟵ Backrest).")
            return
        if bid in ("btn-restic-limits", "btn-restic-drill", "btn-restic-unlock", "btn-restic-repair"):
            job = self._table_row("restic-table", self.state.get("restic_jobs", []))
            if job:
                {"limits": self._limits_dialog, "drill": self._drill_dialog, "unlock": self._unlock_dialog,
                 "repair": self._repair_dialog}[bid.rsplit("-", 1)[1]]("restic", job)
            return
        if bid in ("btn-restic-presteps", "btn-restic-check"):
            job = self._table_row("restic-table", self.state.get("restic_jobs", []))
            if job:
                (self._presteps_dialog if bid.endswith("presteps") else self._check_dialog)("restic", job)
            return

        if bid in self.ACTION_DEPS and not self.require_deps(self.ACTION_DEPS[bid]):
            return

        extra_view = self._extra_button_view(bid or "")
        if extra_view and not self.require_deps(extra_view):
            return
        if self._handle_extra_button(bid or ""):
            return

        for handle in (self._handle_log_button, self._handle_remote_mount_button, self._handle_sync_button,
                       self._handle_restic_button, self._handle_zfs_btrfs_button, self._handle_settings_button):
            if handle(bid or ""):
                return

    def _handle_log_button(self, bid: str) -> bool:
        """Buttons of the system check, copying the log, live view, clearing logs; False when the button isn't one of them."""
        if bid == "btn-check-current-deps":
            # Straight to the full summary: what's missing, which package provides it, what it's for.
            self.nav_cat = "cat-system"
            self._switch_to_view("view-syscheck")

        # --- LOGS TAB ---
        elif bid == "btn-copy-selected":
            if self.select_mode:
                sel_text = self.query_one("#log-selectable", TextArea).selected_text
                if sel_text:
                    self._copy_text_with_feedback(sel_text, "selected log text")
                else:
                    self.set_status("Highlight text in the log box first, or click 'Copy Errors' / 'Copy Last 50'.")
            else:
                self.query_one("#chk-select-mode", Checkbox).value = True

        elif bid == "btn-copy-errors":
            err_lines = [
                line for line in self.raw_log_buffer
                if any(k in line for k in ("ERROR", "Failed", "CRITICAL", "WARNING", "Transport endpoint", "fusermount", "already mounted"))
            ]
            self._copy_text_with_feedback("\n".join(err_lines[-100:]), "error/warning log lines")

        elif bid == "btn-copy-recent":
            recent = list(self.raw_log_buffer)[-50:]
            self._copy_text_with_feedback("\n".join(recent), "last 50 log lines")

        elif bid == "btn-toggle-stream":
            btn = self.query_one("#btn-toggle-stream", Button)
            if self.log_streaming:
                self.log_streaming = False
                btn.label = "Resume Stream"
                btn.variant = "success"
                self.run_worker(self._stop_all_log_procs())
                self._append_log_entry("⏸ Stream paused.", "[bold yellow]⏸ Stream paused.[/bold yellow]")
                if self.select_mode:
                    self._sync_selectable_log_view()
            else:
                self.log_streaming = True
                btn.label = "Pause Stream"
                btn.variant = "warning"
                self.restart_log_stream()

        elif bid == "btn-skipped-reports":
            self._skipped_reports_menu()

        elif bid == "btn-clear-logs":
            self.raw_log_buffer.clear()
            self._log_pending.clear()
            self.query_one("#log-viewer", RichLog).clear()
            self.query_one("#log-selectable", TextArea).load_text("")

        # --- REMOTES & DISCOVERY ---
        else:
            return False
        return True

    def _handle_remote_mount_button(self, bid: str) -> bool:
        """Buttons of rclone remotes, mounts and stopping running jobs; False when the button isn't one of them."""
        if bid == "btn-rclone-config":
            if not shutil.which("rclone"):
                self.check_utility_dependencies("view-remotes", silent_if_ok=False)
                return True
            self._rclone_menu()


        elif bid in ("btn-remote-mount", "btn-remote-sync"):
            rt = self.query_one("#remotes-table", DataTable)
            if rt.cursor_row is None or not (0 <= rt.cursor_row < len(self.remotes_list)):
                self.set_status("Select a remote row first.")
                return True
            rname = self.remotes_list[rt.cursor_row]["name"]
            if bid == "btn-remote-mount":
                def handle_new_mount(res: dict | None) -> None:
                    if res:
                        self._mount_guard("rclone", res["remote"], res["mount_point"], None,
                                          lambda: self._save_mount_entry(res))

                self.push_screen(MountEditorModal(remotes=self.remotes_list, preset_remote=rname,
                                                  validate=lambda r: self._validate_mount(r, None)),
                                 handle_new_mount)
            else:
                self._open_sync_editor(prefill={"dest": rname, "dests": [rname]})

        elif bid == "btn-del-remote":
            rt = self.query_one("#remotes-table", DataTable)
            if rt.cursor_row is not None and 0 <= rt.cursor_row < len(self.remotes_list):
                target_remote = self.remotes_list[rt.cursor_row]["name"]
                deps = find_remote_dependents(self.state, target_remote)

                def handle_remote_del(choice: str | None) -> None:
                    if choice in ("cascade", "only"):
                        self._confirm(f"Delete the remote {target_remote}?",
                                      f"Removes {target_remote} (and its saved login) from your rclone config"
                                      + (" and removes the mounts, sync jobs and backup jobs that use it (copies of "
                                         "those jobs are kept for ↩ Bring Back a Removed Job)." if choice == "cascade" else ".")
                                      + " Files stored on the remote itself aren't deleted.", "Delete Remote",
                                      lambda: self._delete_remote_and_cascade(target_remote,
                                                                              cascade=(choice == "cascade")),
                                      footer="[bold yellow]No files are deleted — not here, not on the remote. "
                                             "What's lost is the remote's saved login: to use it again you'd set it "
                                             "up again (🔐 rclone config). Jobs removed with it are kept for "
                                             "↩ Bring Back a Removed Job.[/bold yellow]")

                self.push_screen(RemoteRemovalModal(deps), handle_remote_del)
            else:
                self.set_status("Select a remote row first.")

        elif bid == "btn-scan-services":
            summary = scan_existing_services(self.state)
            notes = migrate_legacy_sync_setup(self.state) + fix_mount_unit_names(self.state)
            self.refresh_all()
            self.set_status(
                f"🔍 Scan complete: {summary['total_mounts']} mount(s) ({summary['new_mounts']} new), "
                f"{summary['total_syncs']} sync job(s) ({summary['new_syncs']} new)."
                + (f" 🔧 {'; '.join(notes)}" if notes else "")
            )

        elif bid == "btn-scan-deps":
            self.check_utility_dependencies(all_deps=True, silent_if_ok=False)

        elif bid == "btn-refresh-remotes":
            self.refresh_all()
            self.set_status("Remotes refreshed.")

        # --- MOUNTS ---
        elif bid == "btn-fix-stale-mounts":
            report = scan_stale_and_conflicting_mounts(self.state)

            def handle_stale_fix(action: str | None) -> None:
                if action == "fix":
                    self._execute_stale_mount_fix(report)

            self.push_screen(StaleMountsModal(report), handle_stale_fix)

        elif bid == "btn-diagnose-mounts":
            diag = diagnose_mount_crash_history(self.state)
            self.push_screen(MountCrashDiagnosisModal(diag))

        elif bid == "btn-add-mount":
            def handle_mount_result(res: dict | None) -> None:
                if res:
                    self._mount_guard("rclone", res["remote"], res["mount_point"], None,
                                      lambda: self._save_mount_entry(res))

            self.push_screen(MountEditorModal(remotes=self.remotes_list,
                                              validate=lambda r: self._validate_mount(r, None)),
                             handle_mount_result)

        elif bid == "btn-edit-mount":
            mt = self.query_one("#mounts-table", DataTable)
            if mt.cursor_row is not None and len(self.state["mounts"]) > 0:
                target_mount = self.state["mounts"][mt.cursor_row]

                def handle_edit_result(res: dict | None) -> None:
                    if res:
                        self._mount_guard("rclone", res["remote"], res["mount_point"], target_mount,
                                          lambda: self._save_mount_then_carry(target_mount, res))

                self.push_screen(MountEditorModal(existing=target_mount, remotes=self.remotes_list,
                                                  validate=lambda r: self._validate_mount(r, target_mount)),
                                 handle_edit_result)
            else:
                self.set_status("Select a mount service row first.")

        elif bid == "btn-del-mount":
            mt = self.query_one("#mounts-table", DataTable)
            if mt.cursor_row is not None and 0 <= mt.cursor_row < len(self.state["mounts"]):
                self._remove_mount(self.state["mounts"][mt.cursor_row])

        elif bid == "btn-start-mount":
            mt = self.query_one("#mounts-table", DataTable)
            if mt.cursor_row is not None and len(self.state["mounts"]) > 0:
                mount = self.state["mounts"][mt.cursor_row]
                svc = mount.get("unit_name") or f"rclone-mount-{mount['name']}.service"
                if mount.get("scope") == "system":
                    if not self._prime_sudo():
                        return True
                    self._sudo_systemctl("reset-failed", svc)
                    ok, out = self._sudo_systemctl("restart", svc)
                    self.refresh_all()
                    self.set_status(f"Restarted {svc} (system service)" if ok else f"Error: {out}")
                    return True
                run_systemctl_user("reset-failed", svc)
                ok, out = run_systemctl_user("restart", svc)
                self.refresh_all()
                self.set_status(f"Restarted {svc}" if ok else f"Error: {out}")

        elif bid == "btn-stop-mount":
            mt = self.query_one("#mounts-table", DataTable)
            if mt.cursor_row is not None and len(self.state["mounts"]) > 0:
                mount = self.state["mounts"][mt.cursor_row]
                svc = mount.get("unit_name") or f"rclone-mount-{mount['name']}.service"
                if mount.get("scope") == "system":
                    if not self._prime_sudo():
                        return True
                    ok, out = self._sudo_systemctl("stop", svc)
                else:
                    ok, out = run_systemctl_user("stop", svc)
                unmount_path_lazy(mount["mount_point"])
                self.refresh_all()
                self.set_status(f"Stopped {svc}" if ok else f"Error: {out}")

        # --- SYNCS & ACTIVE JOBS ---
        elif bid == "btn-stop-active-job":
            ajt = self.query_one("#active-jobs-table", DataTable)
            if not self.active_jobs:
                self.set_status("No active sync jobs are currently running.")
                return True
            gone, at = getattr(self, "_active_ended", (0, 0.0))
            self._active_ended = (0, 0.0)
            if gone and time.monotonic() - at < 15:
                self.set_status(f"The sync you had chosen (PID {gone}) just ended by itself, so nothing was stopped. Choose another one to stop it.")
                return True
            if ajt.cursor_row is not None and 0 <= ajt.cursor_row < len(self.active_jobs):
                target_job = self.active_jobs[ajt.cursor_row]
                self.stop_jobs_worker([target_job])
            else:
                self.set_status("Select an active job row first.")

        elif bid == "btn-stop-all-jobs":
            if not self.active_jobs:
                self.set_status("No active sync jobs are currently running.")
                return True
            self.stop_jobs_worker(list(self.active_jobs))

        elif bid == "btn-refresh-jobs":
            self.refresh_active_jobs_table()
            self.set_status("Refreshing active sync jobs…")
        else:
            return False
        return True

    def _handle_sync_button(self, bid: str) -> bool:
        """Buttons of the sync jobs page; False when the button isn't one of them."""
        if bid == "btn-add-sync":
            self._open_sync_editor()

        elif bid == "btn-edit-sync":
            job = self._selected_sync_job()
            if job:
                self._open_sync_editor(existing=job)

        elif bid == "btn-audit-sync":
            scan_existing_services(self.state)
            migrate_legacy_sync_setup(self.state)

            def handle_audit_action(action: str | None) -> None:
                if action in ("fix_markers", "fix_all"):
                    self._create_sync_markers(list(self.state["syncs"]), reapply=(action == "fix_all"))

            self.push_screen(SyncAuditModal(self.state), handle_audit_action)

        elif bid == "btn-del-sync":
            job = self._selected_sync_job()
            if job:
                self._confirm_remove_sync_job(job)

        elif bid == "btn-sync-wipe":
            job = self._selected_sync_job()
            if job:
                sides = [loc for loc in [job["source"]] + sync_dests(job) if is_remote_location(loc)]
                if not sides:
                    self.set_status("Both sides of this job are on this computer — there's no remote copy to wipe. "
                                    "Use '- Remove Job' (it never deletes files).")
                else:
                    self.set_status("⏳ Measuring what's stored on the remote side(s)…")
                    self._wipe_measure_worker(job, sides)

        elif bid == "btn-sync-now":
            job = self._selected_sync_job()
            if job:
                if job.get("trigger") == "cron-root" and not self._prime_sudo():
                    return True
                self.trigger_manual_sync(job, force_resync=False)

        elif bid == "btn-bisync-resync":
            job = self._selected_sync_job()
            if job:
                if job.get("mode") != "bisync":
                    self.set_status("⚠️ 'Rebuild Two-Way Baseline' only applies to two-way (bisync) jobs.")
                    return True
                def go() -> None:
                    if job.get("trigger") == "cron-root" and not self._prime_sudo():
                        return
                    self.trigger_manual_sync(job, force_resync=True)

                self._confirm(
                    "Rebuild the two-way baseline (--resync)?",
                    "This is a repair tool, not a stronger 'sync now'. It forgets what bisync remembered about both "
                    "sides and makes them match by [bold]copying anything that is missing on either side[/bold] — "
                    "it never deletes.\n\n[yellow]So files you recently deleted on one side will come back from "
                    "the other side.[/yellow]\n\nOnly use it when the log says bisync needs --resync. To pass on "
                    "new files, edits and deletions, use ▶ Sync Selected Now instead.",
                    "Rebuild Baseline", go, variant="warning")

        elif bid == "btn-restart-sync":
            job = self._selected_sync_job()
            if job:
                if job.get("trigger") != "realtime":
                    self.set_status("Only real-time jobs have a service to restart. Use ▶ Sync Selected Now.")
                    return True
                self._apply_sync_jobs_worker([(job, dict(job))], "Restarted")

        elif bid == "btn-sync-markers":
            job = self._selected_sync_job(quiet=True)
            self._create_sync_markers([job] if job else list(self.state["syncs"]), reapply=False)

        elif bid == "btn-sync-checkmarkers":
            self._check_sync_markers(announce=True)

        elif bid == "btn-sync-jobmarkers":
            self._job_markers_selected("sync")

        elif bid == "btn-sync-lost":
            self._open_lost_markers()

        elif bid == "btn-sync-viewscript":
            job = self._selected_sync_job()
            if job:
                path = Path(job.get("script_path") or sync_script_path(self.state, job))
                try:
                    text = path.read_text(errors="replace")
                except OSError as e:
                    text = f"Couldn't read {path}: {e.strerror or e}"
                self.push_screen(ResticSnapshotsModal(f"{path}", text))

        elif bid == "btn-settings-browse-scripts":
            inp = self.query_one("#cfg-scripts-dir", Input)

            def chosen(path: str | None) -> None:
                if path is not None:
                    inp.value = path

            self.push_screen(FolderBrowserModal(LOCAL_SOURCE, "Local disk", inp.value.strip() or str(HOME),
                                                title="📂 Folder for Generated Sync Scripts"), chosen)

        # --- RESTIC BACKUPS ---
        else:
            return False
        return True

    def _handle_restic_button(self, bid: str) -> bool:
        """Buttons of the backup jobs page; False when the button isn't one of them."""
        if bid == "btn-add-restic":
            def handle_add_restic(res: dict | None) -> None:
                if res:
                    self._save_restic_entry(res)

            self.push_screen(ResticJobModal(), handle_add_restic)

        elif bid == "btn-edit-restic":
            rst = self.query_one("#restic-table", DataTable)
            jobs = self.state.get("restic_jobs", [])
            if rst.cursor_row is not None and 0 <= rst.cursor_row < len(jobs):
                target_job = jobs[rst.cursor_row]

                def handle_edit_restic(res: dict | None) -> None:
                    if res:   # on/off switches and the timer are saved with the rest (see _commit_restic_entry)
                        self._save_restic_entry(res)

                self.push_screen(ResticJobModal(existing=target_job), handle_edit_restic)
            else:
                self.set_status("Select a Restic backup job row first.")

        elif bid == "btn-restic-find":
            self._open_repo_finder("restic")

        elif bid == "btn-run-restic":
            rst = self.query_one("#restic-table", DataTable)
            jobs = self.state.get("restic_jobs", [])
            if rst.cursor_row is not None and 0 <= rst.cursor_row < len(jobs):
                self.run_restic_action_worker(jobs[rst.cursor_row], mode="backup")
            else:
                self.set_status("Select a Restic backup job row first.")

        elif bid == "btn-snap-restic":
            rst = self.query_one("#restic-table", DataTable)
            jobs = self.state.get("restic_jobs", [])
            if rst.cursor_row is not None and 0 <= rst.cursor_row < len(jobs):
                job = jobs[rst.cursor_row]
                self._pick_restic_repo(job, "Show snapshots from which repository?",
                                       lambda idx: self._open_snapshot_browser(self._restic_ctx_for_job(job, idx)))
            else:
                self.set_status("Select a Restic backup job row first.")

        elif bid == "btn-restic-key":
            job = self._table_row("restic-table", self.state.get("restic_jobs", []))
            if job:
                places = [{"label": _no_login(r["repo"]), "repo": r["repo"], "pass_file": r["password_file"], "sudo": False,
                           "env": read_env_file(r.get("env_file", "")), "env_file": r.get("env_file", "")}
                          for r in restic_repos(job)
                          if r.get("password_file")]
                self._restic_key_dialog(f"restic job '{job['name']}'", places)
        elif bid == "btn-prune-restic":
            rst = self.query_one("#restic-table", DataTable)
            jobs = self.state.get("restic_jobs", [])
            if rst.cursor_row is not None and 0 <= rst.cursor_row < len(jobs):
                pj = jobs[rst.cursor_row]
                self._confirm(f"Prune '{pj['name']}' now?", "Deletes the snapshots the retention policy no longer "
                              "keeps and frees their space in the repository — they can't be restored afterwards. "
                              "(🗓 Retention Preview shows which ones first.)", "Prune",
                              lambda: self.run_restic_action_worker(pj, mode="prune"))
            else:
                self.set_status("Select a Restic backup job row first.")

        elif bid == "btn-toggle-restic-timer":
            rst = self.query_one("#restic-table", DataTable)
            jobs = self.state.get("restic_jobs", [])
            if rst.cursor_row is not None and 0 <= rst.cursor_row < len(jobs):
                job = jobs[rst.cursor_row]
                tstat = get_restic_timer_status(job["name"])
                if tstat["timer_active"] == "active":
                    run_systemctl_user("disable", "--now", tstat["timer_name"])
                    # Persist it, or the next "Save Settings" regenerates and re-enables it.
                    job["timer_enabled"] = False
                    save_state(self.state)
                    self.refresh_all()
                    self.set_status(f"⏸ Disabled timer {tstat['timer_name']}.")
                else:
                    if job.get("schedule", "manual").lower() == "manual":
                        job["schedule"] = "*-*-* 02:00:00"
                    job["timer_enabled"] = True
                    save_state(self.state)
                    ok, msg = generate_restic_backup_files(job, self.state)
                    self.refresh_all()
                    self.set_status(f"✅ {msg}" if ok else f"⚠️ {msg}")
            else:
                self.set_status("Select a Restic backup job row first.")

        elif bid == "btn-del-restic":
            rst = self.query_one("#restic-table", DataTable)
            jobs = self.state.get("restic_jobs", [])
            if rst.cursor_row is not None and 0 <= rst.cursor_row < len(jobs):
                victim = jobs[rst.cursor_row]

                def go_rm() -> None:
                    if victim not in self.state.get("restic_jobs", []):
                        return
                    self.state["restic_jobs"].remove(victim)
                    remove_restic_job_files(victim["name"], victim)
                    save_state(self.state)
                    self.refresh_all()
                    if self.log_streaming:
                        self.restart_log_stream()
                    self.set_status(f"Removed Restic backup job '{victim['name']}' (repository data & password file "
                                    "preserved).")
                self._confirm(f"Remove Restic job '{victim['name']}'?", "Stops its timer and deletes its script and "
                              "schedule. The backups already in the repository stay (a copy of the job is kept — "
                              "↩ Bring Back a Removed Job brings it back).", "Remove Job", go_rm, footer=AGREE_RESTORABLE)
            else:
                self.set_status("Select a Restic backup job row first.")

        # --- ZFS MANAGER ---
        else:
            return False
        return True

    def _handle_zfs_btrfs_button(self, bid: str) -> bool:
        """Buttons of ZFS and Btrfs snapshot pages; False when the button isn't one of them."""
        if bid in ("btn-zfs-newpool", "btn-btrfs-newfs"):      # (the same guided steps as on Disks & Partitions)
            self._storage_new("zfs" if bid == "btn-zfs-newpool" else "btrfs")

        elif bid in ("btn-zfs-pstatus", "btn-zfs-pexport", "btn-zfs-pimport"):
            if not shutil.which("zpool"):
                self.check_utility_dependencies("view-zfs", silent_if_ok=False)
                return True
            if bid == "btn-zfs-pimport":
                self._zpool_import()
                return True
            pool = self._table_row("zfs-pools-table", getattr(self, "zfs_pools", []))
            if not pool:
                self.set_status("Select a pool in the ZFS Pools table first.")
                return True
            if bid == "btn-zfs-pstatus":
                self._show_text(f"🩺 zpool status {pool['name']}", zpool_status_text(pool["name"]))
            else:
                self._zpool_remove(pool)

        elif bid == "btn-zfs-unlock":
            self._zfs_unlock()

        elif bid == "btn-zfs-refresh":
            self.check_utility_dependencies("view-zfs", silent_if_ok=True)
            self.refresh_zfs_tables()
            self.set_status(f"Refreshed ZFS ({len(self.zfs_pools)} pool(s), {len(self.zfs_datasets)} dataset(s)/zvol(s)).")

        elif bid == "btn-zfs-create":
            if not shutil.which("zfs"):
                self.check_utility_dependencies("view-zfs", silent_if_ok=False)
                return True
            pool_names = [p["name"] for p in self.zfs_pools]

            def handle_zfs_create(res: dict | None) -> None:
                if not res:
                    return
                if not self._prime_sudo():
                    self.set_status("❌ sudo authentication failed; nothing was changed.")
                    return
                ok, msg = create_zfs_item(
                    res["name"],
                    kind=res["kind"],
                    size=res["size"],
                    mountpoint=res["mountpoint"],
                    compression=res["compression"],
                )
                self.refresh_zfs_tables()
                self.set_status(f"✅ {msg}" if ok else f"❌ {msg}")
                if ok and res["kind"] == "volume":
                    zpath = f"/dev/zvol/{res['name']}"
                    self._confirm(f"Partition and format {res['name']} now?",
                                  f"The new volume appears as [bold]{zpath}[/bold]. Give it a partition table, a "
                                  "partition and a filesystem, and add it to fstab — or leave it raw (for a VM disk, "
                                  "iSCSI, swap…).", "Partition & Format…",
                                  lambda: self._disk_prepare_new(zpath), "primary")

            self.push_screen(ZfsCreateModal(pool_names), handle_zfs_create)

        elif bid == "btn-zfs-edit":
            if not shutil.which("zfs"):
                self.check_utility_dependencies("view-zfs", silent_if_ok=False)
                return True
            zdt = self.query_one("#zfs-datasets-table", DataTable)
            if zdt.cursor_row is not None and 0 <= zdt.cursor_row < len(self.zfs_datasets):
                ds = self.zfs_datasets[zdt.cursor_row]
                cur_props = get_zfs_dataset_properties(ds["name"])

                def handle_zfs_edit(props: dict | None) -> None:
                    if not props:
                        return
                    if not self._prime_sudo():
                        self.set_status("❌ sudo authentication failed; nothing was changed.")
                        return
                    ok, msg = apply_zfs_properties(ds["name"], props)
                    self.refresh_zfs_tables()
                    self.set_status(f"✅ {msg}" if ok else f"❌ {msg}")

                self.push_screen(
                    ZfsEditTuneModal(ds["name"], cur_props, is_volume=ds["type"] == "volume"),
                    handle_zfs_edit,
                )
            else:
                self.set_status("Select a ZFS dataset or volume row first.")

        elif bid == "btn-zfs-tune-sql":
            if not shutil.which("zfs"):
                self.check_utility_dependencies("view-zfs", silent_if_ok=False)
                return True
            zdt = self.query_one("#zfs-datasets-table", DataTable)
            if zdt.cursor_row is not None and 0 <= zdt.cursor_row < len(self.zfs_datasets):
                ds = self.zfs_datasets[zdt.cursor_row]
                if ds["type"] == "volume":
                    self.set_status("⚠️ The SQL preset sets recordsize/atime, which don't exist on zvols.")
                    return True
                if not self._prime_sudo():
                    self.set_status("❌ sudo authentication failed; nothing was changed.")
                    return True
                ok, msg = apply_zfs_properties(ds["name"], ZFS_TUNING_PRESETS["sql_oltp"]["props"])
                self.refresh_zfs_tables()
                self.set_status(f"✅ SQL OLTP tuning applied to '{ds['name']}': {msg}" if ok else f"❌ {msg}")
            else:
                self.set_status("Select a ZFS dataset row first.")

        # --- BTRFS MANAGER ---
        elif bid == "btn-btrfs-refresh":
            self.check_utility_dependencies("view-btrfs", silent_if_ok=True)
            self._prime_sudo()  # subvolume listing needs root
            self.refresh_btrfs_tables()
            self.set_status(f"Refreshed Btrfs ({len(self.btrfs_filesystems)} FS, {len(self.btrfs_subvolumes)} subvolume(s)).")

        elif bid == "btn-btrfs-create":
            if not shutil.which("btrfs"):
                self.check_utility_dependencies("view-btrfs", silent_if_ok=False)
                return True
            roots = [m["mountpoint"] for m in self.btrfs_mounts if m.get("mountpoint")]

            def handle_btrfs_create(res: dict | None) -> None:
                if not res:
                    return
                if not self._prime_sudo():
                    self.set_status("❌ sudo authentication failed; nothing was changed.")
                    return
                root_entry = next((m for m in self.btrfs_mounts if m["mountpoint"] == res["root"].rstrip("/")), None)
                ok, msg = create_btrfs_subvolume(
                    res["root"],
                    res["name"],
                    mountpoint=res["mountpoint"],
                    device=root_entry["device"] if root_entry else "",
                    parent_subvol=root_entry["subvol"] if root_entry else "/",
                )
                self.refresh_btrfs_tables()
                self.set_status(f"✅ {msg}" if ok else f"❌ {msg}")

            self.push_screen(BtrfsCreateSubvolModal(roots), handle_btrfs_create)

        elif bid == "btn-btrfs-edit":
            if not shutil.which("btrfs"):
                self.check_utility_dependencies("view-btrfs", silent_if_ok=False)
                return True
            bst = self.query_one("#btrfs-subvols-table", DataTable)
            if bst.cursor_row is not None and 0 <= bst.cursor_row < len(self.btrfs_subvolumes):
                sv = self.btrfs_subvolumes[bst.cursor_row]
                if sv.get("error"):
                    self.set_status(f"⚠️ {sv['path']}")
                    return True
                target = self._btrfs_subvol_path(sv)
                if not target:
                    self.set_status(f"⚠️ {sv['path']} isn't mounted here — mount it first.")
                    return True

                def handle_btrfs_edit(cfg: dict | None) -> None:
                    if not cfg:
                        return
                    if not self._prime_sudo():
                        self.set_status("❌ sudo authentication failed; nothing was changed.")
                        return
                    msgs: list[str] = []
                    all_ok = True
                    if cfg.get("props"):
                        ok_p, msg_p = apply_btrfs_properties(target, cfg["props"])
                        msgs.append(msg_p)
                        if not ok_p:
                            all_ok = False
                    if cfg.get("mountpoint"):
                        ok_m, msg_m = set_btrfs_subvolume_mountpoint(
                            sv["device"],
                            sv["path"],
                            cfg["mountpoint"],
                            mount_opts=cfg.get("mount_opts", "defaults"),
                            persist_fstab=bool(cfg.get("persist_fstab", False)),
                        )
                        msgs.append(msg_m)
                        if not ok_m:
                            all_ok = False
                    self.refresh_btrfs_tables()
                    summary = " | ".join(msgs) or "No changes selected."
                    self.set_status(f"✅ {summary}" if all_ok else f"❌ {summary}")

                self.push_screen(BtrfsEditTuneModal(target), handle_btrfs_edit)
            else:
                self.set_status("Select a Btrfs subvolume row first.")

        elif bid == "btn-btrfs-tune-sql":
            if not shutil.which("btrfs"):
                self.check_utility_dependencies("view-btrfs", silent_if_ok=False)
                return True
            bst = self.query_one("#btrfs-subvols-table", DataTable)
            if bst.cursor_row is not None and 0 <= bst.cursor_row < len(self.btrfs_subvolumes):
                sv = self.btrfs_subvolumes[bst.cursor_row]
                if sv.get("error"):
                    self.set_status(f"⚠️ {sv['path']}")
                    return True
                target = self._btrfs_subvol_path(sv)
                if not target:
                    self.set_status(f"⚠️ {sv['path']} isn't mounted here — mount it first.")
                    return True
                if not self._prime_sudo():
                    self.set_status("❌ sudo authentication failed; nothing was changed.")
                    return True
                ok, msg = apply_btrfs_properties(target, BTRFS_TUNING_PRESETS["sql_oltp"]["props"])
                self.refresh_btrfs_tables()
                self.set_status(f"✅ SQL OLTP tuning applied to '{target}': {msg}" if ok else f"❌ {msg}")
            else:
                self.set_status("Select a Btrfs subvolume row first.")

        # --- SETTINGS ---
        else:
            return False
        return True

    def _handle_settings_button(self, bid: str) -> bool:
        """Buttons of the settings page; False when the button isn't one of them."""
        if bid == "btn-save-settings":
            take_in_settings(self.state)
            try:
                # (all read before any is set: a refused Save had changed some already, and the next save kept them)
                new = {k: int(self.query_one(f"#{i}", Input).value) for k, i in (
                    ("settle_seconds", "cfg-settle"), ("max_wait_seconds", "cfg-maxwait"), ("bisync_poll_seconds", "cfg-bisync-poll"),
                    ("max_concurrent_jobs", "cfg-jobs"))}
                # an empty field means the default limit, not "no limit" (0 has to be typed on purpose)
                md = self.query_one("#cfg-maxdel", Input).value.strip()
                new["max_delete"] = int(md) if md else SYNC_MAX_DELETE_DEFAULT
                if min(new.values()) < 0:
                    raise ValueError
            except ValueError:
                self.set_status("Nothing was saved: use whole numbers here, 0 or more (like 30).")
                return True
            new_dir = os.path.expanduser(self.query_one("#cfg-scripts-dir", Input).value.strip()) or str(SCRIPTS_DIR)
            if not os.path.isabs(new_dir):
                self.set_status("Error: the sync scripts folder must be a full path (starting with /).")
                return True
            try:
                Path(new_dir).mkdir(parents=True, exist_ok=True)
            except OSError as e:
                self.set_status(f"Error: can't use {new_dir}: {e.strerror or e}")
                return True
            new.update(auto_fix_stale_mounts=self.query_one("#cfg-autofix-mounts", Checkbox).value,
                       sync_scripts_dir=new_dir if Path(new_dir) != SCRIPTS_DIR else "")
            was = {k: self.state[k] for k in new if k in self.state}
            self.state.update(new)
            try:
                save_state(self.state)
            except OSError as e:      # (a full disk)
                for k in new:
                    self.state.pop(k, None)
                self.state.update(was)
                self.set_status(f"❌ Nothing was saved: the settings file can't be written ({e.strerror or e}).")
                return True
            self.__dict__.pop("_cfg_shown", None)      # (saved: the fields show the settings again from the next refresh)

            errs: list[str] = []
            for rj in self.state.get("restic_jobs", []):
                try:
                    ok, msg = generate_restic_backup_files(rj, self.state)
                except OSError as e:
                    ok, msg = False, f"its files couldn't be written: {e.strerror or e}"
                if not ok:
                    errs.append(f"{rj['name']}: {msg}")
            jobs = list(self.state.get("syncs", []))
            root = [j for j in jobs if j.get("trigger") == "cron-root"]
            if root and not self._prime_sudo():
                jobs = [j for j in jobs if j.get("trigger") != "cron-root"]
                errs += [f"{j.get('label') or j['id']}: not written (root runs it, and sudo wasn't allowed) — it runs with the "
                         "old settings until you save again with sudo" for j in root]
            self._apply_sync_jobs_worker([(j, dict(j)) for j in jobs], "Settings saved; regenerated", errs)
        else:
            return False
        return True


