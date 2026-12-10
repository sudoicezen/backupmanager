    # ----- 📁 my folders everywhere: the same home folders on every computer, through one place -----
    def _everywhere(self) -> None:
        """Step 1: where they meet (the hub) and which folders. Each folder becomes an ordinary two-way sync job."""
        remotes = [r for r in getattr(self, "remotes_list", None) or get_rclone_remotes_detailed()
                   if r.get("type") not in ("alias", "union", "combine", "local")]
        if not remotes:
            self._result("📁 My folders everywhere", False,
                         "First connect the place your computers will share — a cloud service or your own server — "
                         "under ☁️ Remotes (➕ Add a remote). Then come back here.")
            return
        folders = home_folders()
        opts = [(f"{r['name'].rstrip(':')}  ({r.get('type', '?')})", r["name"].rstrip(":")) for r in remotes]
        fields = [
            {"kind": "note", "value": (
                "Keep the same folders on every computer you use, through one place they all reach — like OneDrive, "
                "but with your own choice of place. Run this on each computer: the first one fills the place, the "
                "next ones join it (their first run merges both sides: where the same file differs, the newer one is "
                "kept and the other is saved aside — nothing is thrown away).\n"
                "[dim]Each folder becomes an ordinary two-way sync job (you can edit or remove it like any other). "
                "A sync is not a backup: a deletion reaches every computer — the guide offers a backup too.[/dim]")},
            {"kind": "select", "id": "hub", "label": "The place they meet (an rclone remote):", "options": opts,
             "value": opts[0][1]},
            {"kind": "input", "id": "base", "label": "Folder there:", "value": "my-folders",
             "browse": browse_on_remote("hub")},
            {"kind": "input", "id": "machine", "label": "This computer's name (for its own Desktop / Downloads):",
             "value": re.sub(r"[^A-Za-z0-9._-]", "-", socket.gethostname()) or "this-computer"},
        ]
        for f in folders:
            where = "" if f["scope"] == "shared" else "  — this computer's own (not mixed with the others')"
            fields.append({"kind": "checkbox", "id": f"f-{f['key']}", "value": f["on"] and f["exists"],
                           "label": f"{f['label']}  ({f['path']}){where}" + ("" if f["exists"] else "  — not here")})
        fields.append({"kind": "select", "id": "trigger", "label": "When:", "value": "realtime", "options": [
            ("As soon as something changes (watched)", "realtime"), ("Every 15 minutes", "cron-user")]})

        def validate(v: dict) -> str | None:
            if not any(v.get(f"f-{f['key']}") for f in folders):
                return "Tick at least one folder."
            if not re.match(r"^[A-Za-z0-9 _.-]*$", v["base"].strip().strip("/")) or ".." in v["base"]:
                return "Use letters, digits, spaces, - _ . for the folder name."
            if not re.match(r"^[A-Za-z0-9._-]+$", v["machine"].strip()) or v["machine"].strip() in (".", ".."):
                return "Give this computer a name: letters, digits, - _ . (no spaces)."
            missing = [f["label"] for f in folders if v.get(f"f-{f['key']}") and not f["exists"]]
            if missing:
                return f"{', '.join(missing)} doesn't exist on this computer — make it first, or untick it."
            return None

        def go(v: dict | None) -> None:
            if not v:
                return
            chosen = [f for f in folders if v.get(f"f-{f['key']}")]
            need = ["rclone"] + (["inotifywait"] if v["trigger"] == "realtime" else ["cron"])
            if not self.require_dep_ids(need, "My folders everywhere"):
                return
            self._everywhere_look(v["hub"], v["base"].strip().strip("/"), chosen, v["trigger"], v["machine"].strip())
        self.push_screen(FormModal("📁 My folders everywhere", fields, "Next ›", "primary", validate), go)

    def _everywhere_look(self, hub: str, base: str, chosen: list[dict], trigger: str, machine: str = "") -> None:
        """Step 2 (in the background): is the place already used by another computer (so this one joins) — plain,
        or encrypted (then this computer needs the SAME encrypted remote, not a new one)? Is this computer's name
        already taken there?"""
        self.set_status(f"⏳ Looking at {hub}:{base}…")
        sub = lambda p: f"{p}/{base}" if base else p          # noqa: E731

        def has(loc: str) -> bool:
            rc, out = _run_quiet(["rclone", "lsf", "--max-depth", "1", loc], timeout=60)
            return rc == 0 and bool(out.strip())

        def work() -> None:
            joining = has(f"{hub}:{base}")
            c = crypt_for(hub)
            enc = has(f"{c}:{base}") if c else has(f"{hub}:encrypted")     # (encrypted by a computer set up earlier)
            taken = any(f["scope"] == "machine" for f in chosen) and has(f"{hub}:{sub('machines')}/{machine}")
            self.call_from_thread(self._everywhere_protect, hub, base, chosen, trigger, joining, enc, machine, taken)
        self.run_worker(work, thread=True, group="everywhere")

    def _everywhere_protect(self, hub: str, base: str, chosen: list[dict], trigger: str, joining: bool,
                            enc: bool = False, machine: str = "", taken: bool = False) -> None:
        """Step 3: encrypted, trusted or plain — asked once for all the folders."""
        if taken and not getattr(self, "_everywhere_name_ok", False):
            def same() -> None:
                self._everywhere_name_ok = True
                self._everywhere_protect(hub, base, chosen, trigger, joining, enc, machine, taken)
            self._menu_fns(f"💻 '{machine}' already has its own folders on {hub} (machines/{machine}). Is that THIS "
                           "computer (set up before)? If it's another computer with the same name, their Desktop / "
                           "Downloads would be mixed with this one's — go back and give this one another name.", [
                               ("✅ Yes, that's this computer", same),
                               ("✖ Go back — I'll pick another name", self._everywhere)])
            return
        self._everywhere_name_ok = False

        def finish(where: str, how: str) -> None:
            self._everywhere_save(where, base, chosen, trigger, joining, how, machine)
        c = crypt_for(hub)
        if enc and c:           # this computer already has the encrypted remote the other computers use
            finish(c, "encrypted")
            return
        if enc:
            self._menu_fns(
                f"🔐 {hub} already holds ENCRYPTED folders from another computer. To join them this computer needs the "
                "same encrypted remote with the SAME two passwords as your first computer (on the next screen choose "
                "'I'll type my own'). A new encrypted remote with new passwords couldn't read them — and plain copies "
                "next to them would undo the encryption.", [
                    ("🔐 Set up the encrypted remote with my passwords…", lambda: self._crypt_setup(
                        hub, lambda cr: finish(cr, "encrypted"), "Use the SAME two passwords as your other computer.",
                        on_cancel=lambda: self.set_status("My folders everywhere: nothing was set up."),
                        typed=True)),
                    ("✖ Cancel", lambda: self.set_status("My folders everywhere: nothing was set up."))])
            return
        if not plain_cloud_remote(hub + ":") or remote_trusted(self.state, hub):
            finish(hub, "as set up")
            return
        own = remote_type(hub) in SELF_HOSTED_TYPES
        head = (f"📁 Your folders will be kept on {hub} as they are." +
                (" Is it your own server, or one you trust? Then plain files are fine — and you can open and edit them "
                 "in its web page and apps, like OneDrive." if own else f" {hub}'s provider can read them."))
        if joining:
            head += ("\n(It's already used by another computer with plain files — so this one joins as plain files. "
                     "To encrypt, every computer would need the same encrypted remote and passwords.)")
        items = []
        if not joining:
            def encrypt() -> None:
                c = crypt_for(hub)
                if c:
                    finish(c, "encrypted")
                else:
                    self._crypt_setup(hub, lambda c: finish(c, "encrypted"),
                                      "For My folders everywhere. On your other computers, make the same encrypted "
                                      "remote with the SAME two passwords (they're shown next — keep them).",
                                      on_cancel=lambda: self.set_status("My folders everywhere: nothing was set up."))
            items.append((f"🔐 Encrypt them on {hub} (you can't open them in its web page then)", encrypt))

        def trust() -> None:
            self.state.setdefault("remote_trust", {})[hub] = "trusted"
            save_state(self.state)
            finish(hub, "trusted")
        items += [(f"🏠 I trust {hub} — plain files (my own server / I want to edit them in its web page)", trust),
                  ("Plain files, just for these folders", lambda: finish(hub, "plain")),
                  ("✖ Cancel", lambda: self.set_status("My folders everywhere: nothing was set up."))]
        fns = [fn for _l, fn in items]
        self.push_screen(ActionMenuModal([(lbl, str(i)) for i, (lbl, _f) in enumerate(items)], title=head),
                         lambda x: fns[int(x)]() if x is not None else
                         self.set_status("My folders everywhere: nothing was set up."))

    def _everywhere_save(self, hub: str, base: str, chosen: list[dict], trigger: str, joining: bool, how: str,
                         machine: str = "") -> None:
        """Step 4: one two-way sync job per folder (each checked like any job you add), then the backup question."""
        jobs = folders_everywhere_jobs(self.state, hub, base, chosen, machine or socket.gethostname(), trigger)
        ok_jobs, problems = [], []
        for j in jobs:
            why = self._validate_sync_job(j, None)
            (problems.append(f"• {j['label']}: {why}") if why else ok_jobs.append(j))
        for n, j in enumerate(ok_jobs):    # one after another (each saves, writes its script, starts its watcher)
            self.set_timer(0.4 + 1.2 * n, lambda j=j: self._save_sync_job({**j, "_crypt_asked": [hub]}, None))
        hist = PROVIDER_HISTORY.get(remote_type(hub), "")
        lines = [f"{'Joining' if joining else 'Setting up'} {len(ok_jobs)} folder(s) on {hub}:{base} ({how}):"]
        lines += [f"• {j['source']}  ⇄  {j['dest']}" for j in ok_jobs]
        if problems:
            lines += ["", "Not set up:"] + problems
        lines += ["", "Each one's skip list is filled with what's best left out (open the job to see why each line is "
                      "there). Lock files of open documents, caches and mounted drives aren't synced."]
        if joining:
            lines += ["", "Joining: the first run merges both sides. Where the same file differs, the newer one is kept "
                          "everywhere and the other copy is saved in a dated .backupmanager-kept folder (rclone 1.66 "
                          "or newer) — nothing is thrown away."]
        if hist:
            lines += ["", f"🕘 Old versions: {hist} — that's your undo for mistakes that reach every computer."]
        log_activity("Sync", f"My folders everywhere: {len(ok_jobs)} folder(s) on {hub}:{base}", how)

        def then() -> None:
            paths = [j["source"] for j in ok_jobs]
            if not paths:
                return
            self._menu_fns(
                "🛡 A sync is not a backup: a deletion or a scrambled file reaches every computer." +
                ("" if hist else f" {hub} doesn't keep old versions by itself.") +
                "\nBack these folders up too (encrypted, with old versions kept)?",
                [("🛡 Yes — back them up…", lambda: self._offer_backup_for(paths, "my folders")),
                 ("Not now", lambda: None)])
        self.push_screen(ResticSnapshotsModal("📁 My folders everywhere", "\n".join(lines)),
                         lambda _r=None: self.set_timer(0.5 + 1.2 * len(ok_jobs), then))
