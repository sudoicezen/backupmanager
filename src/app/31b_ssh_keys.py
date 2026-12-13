    # --- SSH KEYS: CHECK, BEST PRACTICES, REVOKE ---
    def _ssh_keys_check(self) -> None:
        """Every key of this computer, what's worth changing about each, then the habits behind it."""
        keys = list_local_ssh_pubkeys()
        lines = ["THIS COMPUTER'S KEYS", ""]
        for k in keys:
            adv = ssh_key_advice(k)
            lines.append(f"{'⚠️' if adv else '✅'} {k['name']}  ({k['comment'] or 'no label'})")
            lines += [f"     • {a}" for a in adv] or ["     Nothing to change."]
            lines.append("")
        if not keys:
            lines += ["No keys yet: ➕ Add Host makes one for this computer.", ""]
        self._show_text("🩺 SSH keys: a check and the best practices", "\n".join(lines) + "\n" + SSH_KEY_BEST_PRACTICES)

    @staticmethod
    def _ssh_login_key_path(h: dict) -> str:
        """The private key this computer logs in to h with: its key file, or — none set — the first of ssh's default
        keys that exists (what ssh itself tries)."""
        if h.get("key_file"):
            return os.path.expanduser(h["key_file"])
        for n in ("id_ed25519", "id_ecdsa", "id_ed25519_sk", "id_ecdsa_sk", "id_rsa"):
            if (SSH_DIR / n).exists():
                return str(SSH_DIR / n)
        return ""

    def _ssh_read_host_keys(self, h: dict) -> tuple[list[dict] | None, str]:
        """(the keys h allows — both files sshd reads by default —, or None and why). Off the screen's thread."""
        rc, out = self._scp_ssh(h, remote_sh(SSH_READ_KEYS))
        if rc != 0 or "BM-READ-OK" not in out:
            return None, (out.strip()[-300:] or "no answer")
        bad = [ln.split(" ", 1)[1] for ln in out.splitlines() if ln.startswith("BM-UNREADABLE ")]
        if bad:
            return None, f"{', '.join(bad)} can't be read by this user (only root can?)"
        seen, ents = set(), []
        for e in authorized_keys_entries(out.replace("BM-READ-OK", "")):
            if (e["blob"], e["options"]) not in seen:      # (authorized_keys2 linked to authorized_keys: once)
                seen.add((e["blob"], e["options"]))
                ents.append(e)
        return ents, ""

    @staticmethod
    def _ssh_mine_blobs() -> dict:
        mine = {}
        for k in list_local_ssh_pubkeys():
            try:
                f = ssh_key_fields(Path(k["pub_path"]).read_text(errors="replace"))
            except OSError:
                f = None
            if f:
                mine[f["blob"]] = k["name"]
        return mine

    @staticmethod
    def _ssh_after_revoke(entries: list[dict], blob: str, mine: dict) -> tuple[bool, bool, list[str]]:
        """What's left on a host once blob is gone: (one of this computer's keys still logs in, any plain key still
        logs in, the limited keys left — for a command, an address…: no shell login with those)."""
        left = [x for x in entries if x["blob"] != blob]
        plain = [x for x in left if not x["options"]]
        return (any(x["blob"] in mine for x in plain), bool(plain),
                [x["comment"] or x["fp"][:19] for x in left if x["options"]])

    def _ssh_host_keys(self, h: dict) -> None:
        """The keys a host allows for that user (~/.ssh/authorized_keys and authorized_keys2): which computer each
        belongs to, and revoke one."""
        target = self._scp_target(h)

        def got(res: tuple) -> None:
            entries, why = res
            self.set_status("")
            if entries is None:
                self._result("🗝 Keys allowed on this host", False, f"Couldn't read the allowed keys on {target}: {why}")
                return
            if not entries:
                self._result("🗝 Keys allowed on this host", True, f"There are no keys in ~/.ssh/authorized_keys on "
                             f"{target}. If you log in there with a key anyway, that server keeps its keys elsewhere "
                             "(its sshd_config's AuthorizedKeysFile, or Dropbear on routers): remove one there by hand.")
                return
            mine = self._ssh_mine_blobs()
            login = ""
            lk = self._ssh_login_key_path(h)
            try:
                lf = ssh_key_fields(Path(lk + ".pub").read_text(errors="replace")) if lk else None
                login = lf["blob"] if lf else ""
            except OSError:
                pass
            items = []
            for e in entries:
                tags = []
                if e["blob"] in mine:
                    tags.append(f"this computer's key {mine[e['blob']]}")
                if e["blob"] == login:
                    tags.append("you log in with it")
                if e["options"]:
                    tags.append("limited")
                label = (f"🚫 {e['comment'] or '(no label)'} · {e['type'].replace('ssh-', '')} · {e['fp'][:19]}…"
                         + (f"  [{', '.join(tags)}]" if tags else ""))
                items.append((label, lambda e=e: self._ssh_revoke_ask(h, e, entries, mine)))
            items.append(("📘 Which one is which? (SSH key best practices)", self._ssh_keys_check))
            self._menu_fns(f"🗝 Keys {target} allows — pick one to revoke", items)
        self._in_background(lambda: self._ssh_read_host_keys(h), got, f"⏳ Reading the allowed keys on {target}…")

    def _ssh_revoke_ask(self, h: dict, e: dict, entries: list[dict], mine: dict) -> None:
        target = self._scp_target(h)
        warn = []
        mine_left, plain_left, limited = self._ssh_after_revoke(entries, e["blob"], mine)
        lose = e["blob"] in mine and not mine_left
        if lose:
            warn.append("⚠️ Afterwards none of this computer's keys is allowed there: this computer can't log in "
                        "there with a key any more (scheduled backups to this host stop). Replacing it? Set the new "
                        "key up first (🔑 Re-run Key Setup with a new key), test it, then revoke this one.")
        if not plain_left:
            warn.append("⚠️ No other key can log in to a shell there as this user afterwards"
                        + (f" (left: {', '.join(limited)} — limited to a command or an address)" if limited else "") +
                        ". If the server only accepts keys (hardened), only its own console is left.")
        body = (f"Remove this key from ~/.ssh/authorized_keys (and authorized_keys2) on {target}:\n\n"
                f"  {e['comment'] or '(no label)'}\n  {e['type']}  {e['fp']}\n" +
                (f"  limited by: {e['options'][:200]}\n" if e["options"] else "") +
                "\nWhoever holds its private key can't log in there with it any more — for a computer that's lost, "
                "stolen or retired, or a key you replaced. A dated copy of the file is kept next to it on the host "
                "(authorized_keys.before-revoke-…).\n" + ("\n" + "\n\n".join(warn) if warn else ""))
        self._confirm("🚫 Revoke this SSH key?", body, "Revoke it",
                      lambda: self._ssh_revoke_run(h, e, lose), "error",
                      footer="Undo: put the line back from the dated copy on the host.")

    def _ssh_unverify(self, h: dict) -> None:
        for x in self.state.get("ssh_hosts", []):
            if (x.get("user"), x.get("host"), str(x.get("port"))) == (h.get("user"), h.get("host"), str(h.get("port"))):
                x["verified"] = ""
        save_state(self.state)

    def _ssh_revoke_run(self, h: dict, e: dict, was_login: bool) -> None:
        target = self._scp_target(h)

        def done(res: tuple[int, str]) -> None:
            rc, out = res
            self.set_status("")
            lines = out.strip().splitlines() or ["no answer"]
            last = lines[-1]
            part = next((x for x in lines if x.startswith("PARTLY ")), "")
            if part:
                if was_login:
                    self._ssh_unverify(h)
                self._result("🚫 Revoke: partly done", False, f"{target}: the key was removed from one file, then: "
                             f"{last[:300]}\nThe file(s) before the change, on the host:{part[len('PARTLY'):]}")
                log_activity("SSH", f"SSH key partly revoked on {target}", f"{e['comment'] or '(no label)'} {e['fp']}")
                return
            if rc == 0 and last.startswith("REVOKED "):
                if was_login:
                    self._ssh_unverify(h)
                self._result("🚫 Key revoked", True, f"{e['comment'] or e['fp']} was removed from {target}'s list of "
                             f"allowed keys.\nThe file(s) before the change, on the host:{last[len('REVOKED'):]}"
                             + ("\n\nThis computer used that key there: set up a new one (🔑 Re-run Key Setup)."
                                if was_login else ""))
                log_activity("SSH", f"SSH key revoked on {target}", f"{e['comment'] or '(no label)'} {e['fp']}")
                self.refresh_ssh_page()
            else:
                self._result("🚫 Revoke", False, f"{target}: {last[:300]}")
        try:
            cmd = remote_sh(ssh_revoke_command(e["blob"]))
        except ValueError as err:
            self._result("🚫 Revoke", False, str(err))
            return
        self._in_background(lambda: self._scp_ssh(h, cmd), done, f"⏳ Revoking the key on {target}…")

    def _ssh_key_revoke_everywhere(self, k: dict) -> None:
        """Retire one of THIS computer's keys: remove it from every host set up here. Each host's keys are read
        first, so the warnings (the only key there, the one this computer logs in with) are the same as for one host."""
        try:
            f = ssh_key_fields(Path(k["pub_path"]).read_text(errors="replace"))
        except OSError:
            f = None
        if not f:
            self._result("🚫 Revoke", False, f"Can't read {k['pub_path']}.")
            return
        allh = getattr(self, "ssh_hosts_view", None) or []
        hosts = [h for h in allh if not h.get("alias")]
        aliases = [h["alias"] for h in allh if h.get("alias")]
        if not hosts:
            self._result("🚫 Revoke", False, "No hosts are set up here. To revoke it on a host by hand, remove the "
                         f"line ending in '{f['comment']}' from that host's ~/.ssh/authorized_keys.")
            return

        def read_all() -> list[tuple[dict, list[dict] | None, str]]:
            return [(h, *self._ssh_read_host_keys(h)) for h in hosts]

        def ask(found: list) -> None:
            self.set_status("")
            there = [(h, ents) for h, ents, _w in found if ents is not None and any(x["blob"] == f["blob"] for x in ents)]
            unread = [f"{self._scp_target(h)} ({w[:80]})" for h, ents, w in found if ents is None]
            if not there:
                self._result("🚫 Revoke", True, f"{k['name']} isn't allowed on any host set up here that could be read."
                             + ("\n\nCouldn't read: " + "; ".join(unread) if unread else ""))
                return
            mine = self._ssh_mine_blobs()
            after = {self._scp_target(h): self._ssh_after_revoke(ents, f["blob"], mine) for h, ents in there}
            only = [t for t, (_m, plain, _l) in after.items() if not plain]
            uses = [t for t, (m, _p, _l) in after.items() if not m]
            body = (f"Remove {k['name']} ({f['comment'] or 'no label'}, {f['fp']}) from ~/.ssh/authorized_keys (and "
                    "authorized_keys2) on:\n  "
                    + "\n  ".join(self._scp_target(h) for h, _e in there) +
                    "\n\nA dated copy of the file is kept on each host first." +
                    (f"\n\n⚠️ Afterwards this computer has no key allowed on: {', '.join(uses)} — it can't log in "
                     "there with a key (scheduled backups there stop). Replacing it? Set up the new key on them first, "
                     "then revoke this one." if uses else "")
                    + (f"\n\n⚠️ No other key can log in to a shell as that user afterwards on: {', '.join(only)} (keys "
                       "limited to a command or an address don't count). If those servers only accept keys (hardened), "
                       "only their own console is left." if only else "")
                    + ("\n\nCouldn't be read (not changed): " + "; ".join(unread) if unread else "")
                    + (f"\n\nNot included (set up in ~/.ssh/config, use 🗝 on each): {', '.join(aliases)}" if aliases
                       else "")
                    + "\n\nThe key files stay on this computer; delete them yourself when you no longer need them.")

            def go() -> None:
                def work_() -> list[tuple[dict, bool, str]]:
                    out = []
                    for h, _e in there:
                        rc, txt = self._scp_ssh(h, remote_sh(ssh_revoke_command(f["blob"])))
                        last = (txt.strip().splitlines() or ["no answer"])[-1]
                        part = next((x for x in txt.splitlines() if x.startswith("PARTLY ")), "")
                        out.append((h, rc == 0 and last.startswith("REVOKED "),
                                    ("partly done (one file changed), then: " if part else "") + last[:200]))
                    return out

                def shown(out: list) -> None:
                    self.set_status("")
                    good = [h for h, ok, _l in out if ok]
                    for h, ok, last in out:
                        if (ok or last.startswith("partly")) and self._scp_target(h) in uses:
                            self._ssh_unverify(h)
                    if good:
                        log_activity("SSH", f"SSH key {k['name']} revoked on {len(good)} host(s)",
                                     f"{f['fp']} — " + ", ".join(self._scp_target(h) for h in good))
                    lines = [f"{'✅' if ok else '❌'} {self._scp_target(h)}: " + ("revoked" if ok else last)
                             for h, ok, last in out]
                    allok = len(good) == len(out)
                    self._result("🚫 Key revoked" if allok else "🚫 Revoke: not everywhere", allok, "\n".join(lines))
                    self.refresh_ssh_page()
                self._in_background(work_, shown, f"⏳ Revoking {k['name']} on {len(there)} host(s)…")
            self._confirm(f"🚫 Revoke {k['name']} on every host?", body, "Revoke it everywhere", go, "error",
                          footer="Undo: put the line back from the dated copy on each host.")
        self._in_background(read_all, ask, f"⏳ Reading the allowed keys on {len(hosts)} host(s)…")

    # ── 📤 Your key onto a computer you can't log in to yet (keys only; you have its console) ──
    def _ssh_key_console(self, k: dict) -> None:
        self._menu_fns(f"📤 Put {k['name']}.pub on a computer you can't log in to yet", [
            ("⌨ A one-line command to type or paste at its console", lambda: self._ssh_console_cmd(k)),
            ("💾 Save a script + instructions to a USB stick or folder…", lambda: self._ssh_console_usb(k)),
            ("📖 How this works", lambda: self._show_text("📤 Your key on a computer you can't log in to yet",
                                                         SSH_CONSOLE_HOWTO))])

    def _ssh_console_cmd(self, k: dict) -> None:
        try:
            cmd = console_authorize_cmd(Path(k["pub_path"]).read_text(errors="replace"))
        except (OSError, ValueError) as e:
            self._result("📤 Console command", False, str(e))
            return
        self._copy_text_with_feedback(cmd, "the console command")
        self._show_text("⌨ Type this at the other computer's console", (
            "1. At the other computer's console, log in as the user you'll connect as.\n"
            "2. Type (or paste, in a VM window or a remote-management console) this ONE line, then Enter:\n\n"
            f"{cmd}\n\n"
            "3. It answers \"OK - key allowed for <user>\". It made ~/.ssh if needed, kept a dated copy of\n"
            "   authorized_keys, added your key (running it twice is harmless) and set the permissions. It says\n"
            "   NOT ADDED when a limited copy of the key is there already (a backup-only key, say): sshd uses the\n"
            "   first one, so that line has to go first — check what it's for before removing it.\n"
            "4. Back here: ➕ Add Host with that computer's address and user, then 🧪 Test Connection.\n\n"
            "Copied to your clipboard too. Typing it by hand? The long part is your key: one wrong letter and it\n"
            "won't match — the USB stick way (💾) avoids typing it.\n"
            "Its login shell is fish? Type  bash  first, then the line.\n\n"
            "Only your PUBLIC key is in it — safe to show or send. Your private key never leaves this computer."))

    def _ssh_console_usb(self, k: dict) -> None:
        import getpass
        me = getpass.getuser()
        guess = next((str(p) for p in sorted(Path("/media", me).glob("*")) + sorted(Path("/run/media", me).glob("*"))
                      if p.is_dir()), str(Path.home()))
        fields = [
            {"kind": "note", "value": f"Writes 3 files for [b]{k['name']}[/b]: authorize-{k['name']}.sh (allows the key "
                                      f"there), {k['name']}.pub and README-authorize-{k['name']}.txt (the steps). Your "
                                      "private key is never written there."},
            {"kind": "input", "id": "dir", "label": "Folder (a USB stick is usually under /media/<you>/):", "value": guess,
             "browse": True},
        ]

        def validate(v):
            d = Path(os.path.expanduser((v.get("dir") or "").strip()))
            if not d.is_dir():
                return f"{d} isn't a folder (plugged in and mounted?)."
            return None if os.access(d, os.W_OK) else f"You can't write in {d}."

        def go(v):
            if not v:
                return
            d = Path(os.path.expanduser(v["dir"].strip()))
            try:
                pub = Path(k["pub_path"]).read_text(errors="replace")
                _, _, label = console_key_line(pub)
                files = {f"authorize-{k['name']}.sh": console_authorize_script(pub, k["name"]),
                         f"{k['name']}.pub": pub if pub.endswith("\n") else pub + "\n",
                         f"README-authorize-{k['name']}.txt": console_readme(k["name"], label)}
                for n, text in files.items():
                    (d / n).write_text(text)
                (d / f"authorize-{k['name']}.sh").chmod(0o755)
            except (OSError, ValueError) as e:
                self._result("💾 Save to a USB stick", False, f"Couldn't write the files in {d}: {e}")
                return
            log_activity("SSH", f"Key {k['name']} saved for a console-only computer", str(d))
            self._result("💾 Saved", True, f"In {d}:\n  " + "\n  ".join(files) + "\n\nAt the other computer's console:\n"
                         f"  1. log in as the user you'll connect as\n  2. plug the stick in, find it:  lsblk -o NAME,"
                         f"MOUNTPOINTS\n  3. sh /<where it is>/authorize-{k['name']}.sh\n  4. back here: ➕ Add Host, then "
                         "🧪 Test Connection.\nEverything is in the README on the stick. Eject the stick before you pull "
                         "it out.")
        self.push_screen(FormModal("💾 Save to a USB stick or folder", fields, "Save", "primary", validate), go)

    # ── 🗝 The keys allowed to log in to THIS computer (yours, and root's) ──
    def _ssh_allowed_here(self) -> None:
        def read() -> tuple:
            mine, bad = local_authorized_keys(Path.home())
            root, root_why = [], ""
            rc, out = _run_quiet(["sudo", "-n", "sh", "-c", "for f in /root/.ssh/authorized_keys /root/.ssh/authorized_keys2; "
                                  "do [ -f \"$f\" ] && echo \"==> $f\" && cat \"$f\" && echo; done; echo BM-READ-OK"],
                                 timeout=15)
            if rc == 0 and "BM-READ-OK" in out:
                seen = set()
                for part in re.split(r"^==> ", out, flags=re.M)[1:]:
                    fname, _, text = part.partition("\n")
                    for e in authorized_keys_entries(text):
                        if (e["blob"], e["options"]) not in seen:
                            seen.add((e["blob"], e["options"]))
                            root.append({**e, "file": fname.strip()})
            else:
                root_why = "needs sudo"
            return mine, bad, root, root_why

        def got(res: tuple) -> None:
            mine_e, bad, root_e, root_why = res
            self.set_status("")
            own = self._ssh_mine_blobs()
            hosts = {}
            for h in self.state.get("ssh_hosts", []):
                hosts.setdefault(h.get("host", ""), h)
            items = []
            for who, entries in ((os.environ.get("USER") or "you", mine_e), ("root", root_e)):
                for e in entries:
                    tags = []
                    if e["blob"] in own:
                        tags.append(f"this computer's own key {own[e['blob']]}")
                    if e["type"] == "ssh-dss" or (e["type"] == "ssh-rsa" and 0 < e.get("bits", 0) < 3072):
                        tags.append("⚠️ old/weak type")
                    tags.append("limited" if e["options"] else "can do anything")
                    label = (f"🗝 {who}: {e['comment'] or '(no label)'} · {e['type'].replace('ssh-', '')} · "
                             f"{e['fp'][:19]}…  [{', '.join(tags)}]")
                    items.append((label, lambda e=e, who=who: self._ssh_allowed_here_ask(e, who)))
            if root_why:
                items.append(("🔐 Also show root's keys (asks for your password once)…", self._ssh_allowed_here_root))
            if bad:
                items.append((f"⚠️ Couldn't read: {', '.join(bad)}", lambda: None))
            if not mine_e and not root_e:
                items.insert(0, ("No keys are allowed to log in here" + (" (yours)" if root_why else "") +
                                 " — other computers log in with a password, or not at all.", lambda: None))
            items.append(("📘 Which one is which? (SSH key best practices)", self._ssh_keys_check))
            self._menu_fns("🗝 Keys allowed to log in to THIS computer — pick one to see or revoke", items)
        self._in_background(read, got, "⏳ Reading the keys allowed here…")

    def _ssh_allowed_here_root(self) -> None:
        if self._prime_sudo():
            self._ssh_allowed_here()

    def _ssh_allowed_here_ask(self, e: dict, who: str) -> None:
        body = (f"Another computer logs in to THIS one as {who} with this key:\n\n"
                f"  {e['comment'] or '(no label)'}\n  {e['type']}  {e['fp']}\n" +
                (f"  limited by: {e['options'][:200]}\n" if e["options"] else
                 "  not limited: it can run anything as " + who + "\n") +
                f"  in {e['file']}\n\n"
                "Revoke it when that computer is lost, stolen, retired, or you don't know it. A dated copy of the file "
                "is kept next to it (authorized_keys.before-revoke-…).\n\n"
                "⚠️ A computer that backs up or syncs TO this one with this key stops being able to — its jobs fail "
                "until it gets a new key.")
        self._confirm(f"🚫 Revoke this key for {who} on this computer?", body, "Revoke it",
                      lambda: self._ssh_allowed_here_revoke(e, who), "error",
                      footer="Undo: put the line back from the dated copy.")

    def _ssh_allowed_here_revoke(self, e: dict, who: str) -> None:
        try:
            script = ssh_revoke_command(e["blob"])
        except ValueError as err:
            self._result("🚫 Revoke", False, str(err))
            return
        if who == "root":
            ok = self._run_terminal_steps([["sudo", "env", "HOME=/root", "sh", "-c", script]],
                                          "Removing the key from root's ~/.ssh/authorized_keys (a dated copy is kept):")
            self._result("🚫 Revoke", ok, "Removed from root's allowed keys." if ok else "It didn't go through — see "
                         "what the terminal said.")
            if not ok:
                return
        else:
            rc, out = _run_quiet(["sh", "-c", script], timeout=20)
            last = (out.strip().splitlines() or ["no answer"])[-1]
            self._result("🚫 Revoke", rc == 0, "Removed from your allowed keys.\nThe file before the change:"
                         + last[len("REVOKED"):] if rc == 0 else last[:300])
            if rc != 0:
                return
        log_activity("SSH", f"Key allowed here revoked ({who})", f"{e['comment'] or '(no label)'} {e['fp']}")
