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
                "Keep the same folders on every computer you use, through one place they all reach — a cloud "
                "account or your own server, your choice. Run this on each computer: the first one fills the place, the "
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
            # (can it tell when a file changed? — kept per place: a later run of the guide may pick another one)
            self._everywhere_times = {**getattr(self, "_everywhere_times", {}),
                                      hub: remote_compare_limits(f"{hub}:")["modtime"]}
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
            if getattr(self, "_everywhere_times", {}).get(hub, True):
                self._everywhere_save(where, base, chosen, trigger, joining, how, machine)
                return
            # the place can't tell rclone when a file changed: an edit that keeps a file's size would go unnoticed
            keys = {f["key"] for f in chosen}
            small = sorted(f["label"] for f in chosen if f["key"] in CHECKSUM_FOLDERS)
            save = lambda cs: self._everywhere_save(where, base, chosen, trigger, joining, how, machine,  # noqa: E731
                                                    checksum=cs)
            items = []
            if small:
                items.append((f"🔍 Check {' & '.join(small)} by content (recommended) — catches every edit; their "
                              "files are downloaded at each check (small folders)", lambda: save(keys & CHECKSUM_FOLDERS)))
            items += [("🔍 Check every folder by content — catches every edit, but downloads Pictures, Videos… at "
                       "each check (a lot of data)", lambda: save(keys)),
                      ("📏 Size only — fastest; an edit that keeps a file's exact size isn't noticed", lambda: save(set()))]
            self._menu_fns(f"🔍 {hub} can't tell when a file was changed (it doesn't keep modification times), so "
                           "edits are noticed by size alone — and 'the newer one wins' can't apply (when both "
                           "computers change a file, both copies are kept). Checking by content catches every edit.",
                           items)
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
                 "in its web page and apps." if own else f" {hub}'s provider can read them."))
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
                         machine: str = "", checksum: set[str] | None = None) -> None:
        """Step 4: one two-way sync job per folder (each checked like any job you add), then the backup question."""
        jobs = folders_everywhere_jobs(self.state, hub, base, chosen, machine or socket.gethostname(), trigger,
                                       checksum)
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

    # ----- 📁 the page: which folders are kept the same everywhere, and how they're doing -----
    def _ev_jobs(self) -> list[dict]:
        return [j for j in self.state.get("syncs", []) if j.get("everywhere")]

    def _ev_refresh(self) -> None:
        jobs = self._ev_jobs()

        def w() -> None:
            rows = [(j, sync_job_status(j), ("⏸ everything deleted " + ("here" if sync_emptied(j) == 1 else "there") +
                                             " — Enter to decide") if sync_emptied(j) else sync_last_run(j))
                    for j in jobs]
            self.call_from_thread(self._ev_show, rows)
        self.run_worker(w, thread=True, exclusive=True, group="everywhere")

    def _ev_show(self, rows: list) -> None:
        self.ev_rows = [j for j, _s, _l in rows]
        try:
            t = self.query_one("#ev-table", DataTable)
        except Exception:  # noqa: BLE001
            return
        t.clear()
        for j, status, last in rows:
            bad = status.startswith("○") or "fail" in last.lower() or "error" in last.lower()
            mark = "⏸" if j.get("paused") or last.startswith("⏸") else ("⚠️" if bad else "✅")
            t.add_row(mark, (j.get("label") or j["id"]).replace(" everywhere", "")
                      + ("  🔍" if j.get("download_hash") else ""), j["source"], j["dest"], status, last)
        places = sorted({j["dest"].split(":", 1)[0] for j, _s, _l in rows})
        self.query_one("#ev-summary", Label).update(
            f"{len(rows)} folder(s) kept the same everywhere, through {', '.join(places)}. Enter on one: sync it now, "
            "pause it, see it on the sync jobs page." if rows else
            "Nothing set up yet. 📁 Set Up picks the place (a cloud account or your own server) and the folders; run "
            "it on each computer — the first fills the place, the next ones join it.")

    def _ev_row_menu(self) -> list:
        j = self._table_row("ev-table", getattr(self, "ev_rows", []))
        if not j:
            return []

        def now() -> None:
            if j.get("trigger") == "cron-root" and not self._prime_sudo():
                return
            self.trigger_manual_sync(j, force_resync=False)

        def on_syncs() -> None:
            self._switch_to_view("view-syncs")
            try:
                i = self.state.get("syncs", []).index(j)
                self.query_one("#syncs-table", DataTable).move_cursor(row=i)
            except Exception:  # noqa: BLE001
                pass
        def checksum() -> None:
            self._save_sync_job({**json.loads(json.dumps(j)), "download_hash": not j.get("download_hash")}, j)
            self.set_timer(1.5, self._ev_refresh)
        gone = sync_emptied(j)
        held = ([("🗑 Everything was deleted " + ("on this computer" if gone == 1 else f"on {j['dest'].split(':')[0]}")
                  + " — delete it on the other side too (moved aside there, not destroyed)…",
                  lambda: self._sync_emptied_apply(j)),
                 ("↩ Bring the files back from the other side", lambda: self._sync_emptied_back(j))] if gone else [])
        return held + [("▶ Sync it now", now),
                ("🔍 Stop checking it by content (back to size + file times)" if j.get("download_hash") else
                 "🔍 Check it by content (checksums) — catches every edit where the place can't tell file times; "
                 "downloads its files at each check", checksum),
                ("▶ Resume it (its watcher / schedule comes back)" if j.get("paused") else
                 "⏸ Pause it (stays set up; runs only when you start it)", lambda: self._sync_pause_toggle(j)),
                ("📋 Open it on the sync jobs page (edit, skip list, logs)", on_syncs),
                ("📁 Add more folders / join another computer…", self._everywhere)]

